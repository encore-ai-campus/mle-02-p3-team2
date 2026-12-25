"""트리 상담 평가를 문항마다 별도 프로세스로 실행하고, 끊긴 곳부터 이어서 합니다.

문항마다 상태·로그·Trace 가 따로라 섞이지 않습니다. 동시에 도는 수는 로컬 LLM 의 슬롯 수에 맞춰 최대 2개입니다.
같은 이름(--name)으로 다시 실행하면 끝난 문항은 건너뜁니다. 조건(골든셋·패키지·단계)이 다르면 이어 하지 않습니다.
"""

import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Lock

from .tree_eval import GROUPS, PACKAGES, RAW, ROOT, STEPS, load_cases

QUEUE = RAW / "queue"                                                  # 대기열 기록 (Git 제외, 덧붙이기만 함)
RUNNER = "trade_compliance_assistant.evaluation.runners.tree_eval"


# ==============================================================
# 문항 하나를 별도 프로세스로 실행. 시간이 넘으면 그 프로세스만 끝냄
# ==============================================================
def run_item(case_id: str, args: argparse.Namespace, attempt: int) -> dict:
    command: list[str] = [sys.executable, "-X", "utf8", "-m", RUNNER, "--execute", "--version", args.version, "--ids", case_id, "--steps", args.steps,
                          "--package", args.package, "--guard", args.guard, "--budget", str(args.item_budget), "--note", args.note]
    started: float = time.perf_counter()
    row: dict = {"id": case_id, "attempt": attempt, "started_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "status": "ok", "raw": "", "error": ""}

    try:
        done = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=args.timeout)
    except subprocess.TimeoutExpired:
        row |= {"status": "timeout", "error": f"{args.timeout}초 초과"}
    else:
        found = re.search(r"원본 기록: (\S+\.jsonl)", done.stdout)
        lines: list[dict] = [json.loads(line) for line in (ROOT / found[1]).read_text(encoding="utf-8").splitlines()] if found else []
        record: dict | None = next((line for line in lines if "id" in line), None)
        row["raw"] = found[1].replace("\\", "/") if found else ""
        row["spent_usd"] = sum(line["spent_usd"] for line in lines if "id" not in line and "spent_usd" in line)

        if record is None:
            row |= {"status": "failed", "error": f"종료 코드 {done.returncode}: {(done.stderr.strip().splitlines() or ['기록 없음'])[-1][:200]}"}
        elif record["error"]:
            row |= {"status": "failed", "error": str(record["error"])[:200]}
    return row | {"seconds": round(time.perf_counter() - started, 1)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="트리 상담 평가 대기열 (기본은 미리보기, 로컬 LLM 전용)")
    parser.add_argument("--execute", action="store_true", help="실제 모델·DB 를 불러 실행")
    parser.add_argument("--name", required=True, help="대기열 이름. 같은 이름이면 이어서 실행")
    parser.add_argument("--version", default="v4", help="골든셋 버전")
    parser.add_argument("--group", choices=GROUPS, help="문항 묶음")
    parser.add_argument("--ids", help="문항 ID (쉼표로 여러 개)")
    parser.add_argument("--steps", default=",".join(STEPS), help="실행 단계")
    parser.add_argument("--package", choices=PACKAGES, default="simple_project_graph", help="평가할 패키지")
    parser.add_argument("--guard", choices=("local", "openai"), default="local", help="안전 검사 LLM (openai 는 유료)")
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2, help="동시에 실행할 문항 수")
    parser.add_argument("--timeout", type=int, default=1200, help="문항 하나의 최대 시간(초)")
    parser.add_argument("--retries", type=int, default=1, help="실패한 문항을 다시 해 볼 횟수")
    parser.add_argument("--item-budget", type=float, default=0.02, help="문항 하나의 OpenAI 추정 비용 상한(USD)")
    parser.add_argument("--note", default="", help="이 회차에서 바꾼 점")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    ids: list[str] = [case["id"] for case in load_cases(args.version, args.group, args.ids)]
    path: Path = QUEUE / f"{args.name}.jsonl"
    settings: dict = {name: getattr(args, name) for name in ("version", "steps", "package", "guard")}
    old: list[dict] = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    if any(line["settings"] != settings for line in old if "settings" in line):
        parser.error("같은 이름의 대기열이 다른 조건으로 실행됐어요. 다른 이름을 쓰세요.")
    finished: set[str] = {line["id"] for line in old if line.get("status") == "ok"}
    todo: list[str] = [case_id for case_id in ids if case_id not in finished]
    print(f"{len(ids)}문항 가운데 남은 {len(todo)}문항 · {args.package} · 동시 {args.workers}개 · 안전 검사 {args.guard}", flush=True)

    if not args.execute:
        print("실제로 돌리려면 --execute 를 붙이세요.")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    lock, started = Lock(), time.perf_counter()

    def write(row: dict) -> None:
        with lock, path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def work(case_id: str) -> dict:
        for attempt in range(1, args.retries + 2):
            row: dict = run_item(case_id, args, attempt)
            write(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)

            if row["status"] == "ok":
                break
        return row

    write({"settings": settings, "workers": args.workers, "started_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}"})

    with ThreadPoolExecutor(args.workers) as pool:
        rows: list[dict] = list(pool.map(work, todo))
    failed: list[str] = [row["id"] for row in rows if row["status"] != "ok"]
    write({"finished_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "wall_seconds": round(time.perf_counter() - started, 1), "failed": failed})
    print(f"끝: {len(rows) - len(failed)}문항 성공, 실패 {failed}, 전체 {time.perf_counter() - started:.0f}초. 기록 {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
