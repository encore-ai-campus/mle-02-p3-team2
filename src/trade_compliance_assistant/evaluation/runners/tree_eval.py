"""트리 상담 평가 실행기: 첫 질문 → 후보 트리 → (모르는 사용자 / 사실을 아는 사용자) → 가지 질문·고른 번호 검토 → RAGAS.

실행 위치: 프로젝트 루트. 대상은 simple_project_graph 하나입니다.
  uv run python -m trade_compliance_assistant.evaluation.runners.tree_eval --group 조정용
      -> 미리보기만 (모델·DB 를 부르지 않음)
  ... --execute --note "바꾼 점" [--steps tree] [--llm local] [--budget 1.0]      실제 실행
  uv run python -m ...evaluation.scoring.tree_score <원본 기록.jsonl>             실행 뒤 채점 (무료)

실행기는 문항 파일만 읽고, 실행 중에는 정답 파일을 여는 것을 막습니다. 답변·채점이 로컬 LLM 이어도 안전 검사와 임베딩은 OpenAI 를 씁니다.
"""

import argparse                                                        # 실행 인자
import asyncio                                                         # RAGAS 비동기 호출
import json                                                            # 문항·원본 기록
import os                                                              # 트리 설정, 평가 로그 분리
import re                                                              # 정답 파일 이름 판별
import sys                                                             # 출력 인코딩
import time                                                            # 차례별 시간
from datetime import datetime                                          # 원본 기록 이름
from pathlib import Path                                               # 파일 경로

ROOT = next(path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").exists())
GOLD_FILE = re.compile(r"_정답\.json|_검토서\.md|골든셋_v2_.*\.csv|GOLDEN_[A-Z0-9_]*\.jsonl?")

DATA = Path(__file__).resolve().parents[2] / "docs" / "05_평가" / "골든셋" / "트리상담_골든셋"
RAW = ROOT / "logs" / "trade_compliance_assistant" / "tree_eval"       # 원본 기록 (Git 제외)
UNKNOWN_SAID = "재질이나 성분 같은 자세한 건 하나도 모르겠어요."       # 모르는 사용자의 말
STEPS = ("tree", "unknown", "facts", "ask", "dialog", "review", "ragas")         # 실행 단계


# ==============================================================
# 실행 중에는 정답 파일을 열지 못하게 막음
# ==============================================================
def block_gold_files() -> None:
    def hook(event: str, args: tuple) -> None:
        if event == "open" and isinstance(args[0], (str, os.PathLike)) and GOLD_FILE.search(os.path.basename(args[0])):
            raise RuntimeError(f"실행 중에는 정답 파일을 열 수 없어요: {os.path.basename(args[0])}")

    sys.addaudithook(hook)


# ==============================================================
# 문항 고르기 (묶음 이름이나 ID)
# ==============================================================
def load_cases(version: str, group: str | None, ids: str | None) -> list[dict]:
    cases: list[dict] = json.loads((DATA / f"트리상담_{version}_문항.json").read_text(encoding="utf-8"))["items"]

    if ids:
        wanted: list[str] = ids.split(",")
        if missing := sorted(set(wanted) - {case["id"] for case in cases}):
            raise ValueError(f"없는 문항이에요: {missing}")
        return [case for case in cases if case["id"] in wanted]
    return [case for case in cases if group in (None, case["group"])]


# ==============================================================
# 결과에서 채점에 쓸 것만 남김. 트리가 없으면 화면에 나온 후보 번호만
# ==============================================================
def summary(result: dict, seconds: float) -> dict:
    case: dict = result.get("classification") or {}
    tree: dict = case.get("tree") or {}
    path: dict = result.get("rule_path") or {}
    return {"seconds": round(seconds, 1), "status": result.get("status"), "answer": result.get("answer") or "",
            "has_tree": bool(tree), "items": [{key: item.get(key) for key in ("item_id", "name", "stage", "status")} for item in case.get("items") or []],
            "nodes": [{key: node[key] for key in ("code", "name", "component")} for node in tree.get("nodes") or []],
            "questions": [{"text": row["text"], "options": row["options"]} for row in tree.get("questions") or []],
            "candidates": [row["hs6"] for row in result.get("hs_candidates") or []],
            "chapters": [f"{row['chapter']}:{row['status']}" for row in path.get("chapters") or []],
            "review": tree.get("review") or []}


# ==============================================================
# 이어 말하기 입력: 화면(candidate_tree_view)의 '다시 찾기'·'최종 검토' 버튼이 만드는 것과 같음
# ==============================================================
def next_choices(result: dict, said: str = "", selected: dict | None = None) -> dict:
    previous: dict = result.get("choices") or {}
    choices: dict = {key: value for key, value in previous.items() if key not in ("said", "turn_answers", "case")}
    case: dict | None = result.get("classification")

    if case:
        plain: dict = {key: value for key, value in (case.get("tree") or {}).items() if key not in ("selected", "review")}
        choices["case"] = case | ({"tree": plain | ({"selected": selected} if selected else {})} if plain else {})
    choices["turn_answers"] = [{"question": "추가 사실", "answer": said}] if said else []
    return choices | ({"said": said} if said else {})


# ==============================================================
# OpenAI 추정 비용(USD): 계량기 합계 + 안전 검사. NeMo 는 다른 HTTP 경로를 써서 계량기에 안 잡히므로 성능 로그의 토큰으로 더함
# ==============================================================
def spent(meter, log_root: Path, price: tuple[float, float]) -> float:
    total: float = meter.since()["cost_usd"]

    for path in log_root.rglob("performance.log"):

        for line in path.read_text(encoding="utf-8").splitlines():
            guard: dict = json.loads(line).get("guardrails") or {}
            total += ((guard.get("llm_input_tokens") or 0) * price[0] + (guard.get("llm_output_tokens") or 0) * price[1]) / 1_000_000
    return round(total, 5)


# ==============================================================
# 고를 번호: 문항의 번호마다 트리에서 그 아래 첫 번호. 고를 것이 하나뿐이면 문항에 없는 호의 번호를 더해 틀린 선택을 만듦
#   반환: [(문항에 적힌 번호 또는 "", {item_id: 고른 번호})]
# ==============================================================
def selections(tree: dict, items: list[dict], picks: list[str]) -> list[tuple[str, dict]]:
    leaves: dict[str, list[str]] = {}

    for item in items:
        codes: list[str] = [node["code"] for node in tree["nodes"] if node["component"] == item["item_id"] and len(node["code"]) > 4]
        leaves[item["item_id"]] = [code for code in codes if not any(other != code and other.startswith(code) for other in codes)]

    if not all(leaves.values()):
        return []
    first: dict[str, str] = {item_id: codes[0] for item_id, codes in leaves.items()}
    found: list[tuple[str, dict]] = []

    for pick in picks:
        hit = next(((item_id, code) for item_id, codes in leaves.items() for code in codes if code.startswith(pick)), None)
        if hit:
            found.append((pick, first | {hit[0]: hit[1]}))
    heads: set[str] = {pick[:4] for pick in picks}
    extra = next(((item_id, code) for item_id, codes in leaves.items() for code in codes if code[:4] not in heads), None)
    return found + ([("", first | {extra[0]: extra[1]})] if extra and len(found) < 2 else [])


# ==============================================================
# 문항 하나 실행. 단계 하나가 실패하면 이유를 남기고 다음 문항으로
# ==============================================================
def run_case(case: dict, steps: list[str], llm: str, judge: str, meter) -> dict:
    from trade_compliance_assistant.simple_project_graph.controller.trade_graph_controller import (
        answer_trade_graph_question, answer_tree_question)
    from trade_compliance_assistant.simple_project_graph.service.ragas_score_service import score
    from trade_compliance_assistant.simple_project_graph.service.trade_candidate_tree_service import branch_context

    question: str = case["first_question"]
    record: dict = {"id": case["id"], "group": case["group"], "question": question, "turns": {}, "asks": [], "dialogs": [], "reviews": [], "error": ""}

    def turn(name: str, before: dict | None = None, said: str = "", selected: dict | None = None) -> dict:
        started: float = time.perf_counter()
        choices: dict | None = next_choices(before, said, selected) if before is not None else None
        reuse = (before or {}).get("search_reuse")
        result: dict = dict(answer_trade_graph_question(question, choices=choices, reuse=reuse))
        result.setdefault("choices", choices or {})
        record["turns"][name] = summary(result, time.perf_counter() - started)
        return result

    def ask(name: str, result: dict, text: str, selected: dict) -> None:
        state: dict = result["classification"]
        key: str = f"item:{state['items'][0]['item_id']}"
        started: float = time.perf_counter()
        reply: str = answer_tree_question(text, state, selected, key, question)
        record["asks"].append({"name": name, "question": text, "answer": reply, "seconds": round(time.perf_counter() - started, 1),
                               "context": branch_context(state, state["tree"], selected, key)})

    # 같은 트리에서 앞 대화를 주지 않은 상담과 준 상담을 나란히 실행. 첫 질문은 조건이 같으므로 한 번만 물음
    def talk(result: dict) -> None:
        state: dict = result["classification"]
        key: str = f"item:{state['items'][0]['item_id']}"
        context: str = branch_context(state, state["tree"], {}, key)
        opening: list[dict] = []

        for mode in ("앞 대화 없음", "앞 대화 있음"):
            rows: list[dict] = [dict(row, mode=mode) for row in opening]

            for step in case["dialog"][len(rows):]:
                before: list[dict] = [{"question": row["question"], "answer": row["answer"]} for row in rows]
                started: float = time.perf_counter()
                reply: str = answer_tree_question(step["ask"], state, {}, key, question, before if mode == "앞 대화 있음" else None)
                rows.append({"mode": mode, "stage": step["stage"], "question": step["ask"], "answer": reply, "before": before,
                             "seconds": round(time.perf_counter() - started, 1), "context": context})
                opening = opening or rows[:1]
            record["dialogs"] += rows

    def options(result: dict, picks: list[str]) -> list[tuple[str, dict]]:
        state: dict = result.get("classification") or {}
        return selections(state["tree"], state["items"], picks) if state.get("tree") else []

    mark: int = len(meter.calls)

    try:
        first: dict = turn("first")
        ready: bool = record["turns"]["first"]["has_tree"]

        if ready and "ask" in steps:
            ask("모르는 사용자", first, case["ask_unknown"], {})
        if ready and "dialog" in steps and case.get("dialog"):
            talk(first)
        if "unknown" in steps:
            turn("unknown", first, UNKNOWN_SAID)
        if "facts" in steps:
            known: dict = turn("facts", first, case["facts"])

            if record["turns"]["facts"]["has_tree"]:
                if "ask" in steps:
                    ask("비교", known, case["ask_compare"], {})
        if "review" in steps:                                              # 첫 트리에서 고르면서 사실도 적음. 첫 트리에 없는 번호만 다시 찾은 트리에서
            chosen: list[tuple] = [(first, case["facts"], *row) for row in options(first, case["picks"])]
            missing: list[str] = [pick for pick in case["picks"] if pick not in {row[2] for row in chosen}]
            chosen += [(known, "", *row) for row in options(known, missing) if row[0]] if "facts" in steps else []

            for before, said, pick, selected in chosen:
                turn("review", before, said, selected)
                done: dict = record["turns"].pop("review")
                record["reviews"].append({"pick": pick, "selected": selected, "tree": "facts" if before is not first else "first",
                                          "review": done["review"], "seconds": done["seconds"], "status": done["status"]})
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {str(error)[:200]}"

    if "ragas" in steps:
        for row in record["asks"]:
            try:
                row["ragas"] = asyncio.run(score(row["question"], row["answer"], [row["context"]], judge))
            except Exception as error:                                     # 채점 실패는 점수와 따로 셈
                row["ragas_error"] = f"{type(error).__name__}: {str(error)[:120]}"
    return record | {"answer_llm": llm, "usage": meter.since(mark)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="트리 상담 평가 (기본은 미리보기)")
    parser.add_argument("--execute", action="store_true", help="실제 모델·DB 를 불러 실행")
    parser.add_argument("--version", default="v3", help="골든셋 버전")
    parser.add_argument("--group", choices=("조정용", "확인용", "전체"), help="문항 묶음 (없으면 90문항)")
    parser.add_argument("--ids", help="문항 ID (쉼표로 여러 개)")
    parser.add_argument("--steps", default=",".join(STEPS), help=f"실행 단계 (tree 는 항상 실행): {','.join(STEPS)}")
    parser.add_argument("--llm", choices=("local", "openai"), default="local", help="답변 LLM")
    parser.add_argument("--judge", choices=("local", "openai"), default="local", help="RAGAS 채점 LLM")
    parser.add_argument("--budget", type=float, default=1.0, help="OpenAI 추정 비용 상한(USD)")
    parser.add_argument("--note", default="", help="이 회차에서 바꾼 점")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    steps: list[str] = args.steps.split(",")

    if unknown := set(steps) - set(STEPS):
        parser.error(f"모르는 단계예요: {sorted(unknown)}")
    cases: list[dict] = load_cases(args.version, args.group, args.ids)

    if not args.execute:
        print(f"{len(cases)}문항 · 단계 {steps} · 답변 {args.llm} · 채점 {args.judge}. 실제로 돌리려면 --execute 를 붙이세요.")
        return
    from common.query_log_config import load_project_environment
    from trade_compliance_assistant.simple_project_graph.llm_provider import answer_llm
    from .evaluate import LLM_PRICE, UsageMeter                        # 토큰 단가, 호출 수·토큰 계측

    load_project_environment()
    os.environ["TRADE_CANDIDATE_TREE"] = "1"                           # .env 와 상관없이 트리 상담을 시험
    run: str = f"{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}"
    os.environ["TRADE_LOG_SUBDIR"] = f"tree_eval/{run}"                # 운영 로그·다른 회차와 섞지 않음
    logs: Path = RAW.parent / "simple_project_graph" / "tree_eval" / run
    answer_llm.set(args.llm)
    block_gold_files()
    raw: Path = RAW / f"{run}.jsonl"
    raw.parent.mkdir(parents=True, exist_ok=True)
    settings: dict = {"version": args.version, "group": args.group or args.ids or "90문항", "steps": steps, "llm": args.llm,
                      "judge": args.judge, "note": args.note}

    with UsageMeter() as meter, raw.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps({"settings": settings}, ensure_ascii=False) + "\n")

        for case in cases:
            if spent(meter, logs, LLM_PRICE) >= args.budget:
                print(f"비용 상한 ${args.budget} 에 닿아 멈춰요.")
                break
            record: dict = run_case(case, steps, args.llm, args.judge, meter)
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            handle.flush()                                             # 중간에 끊겨도 앞 문항은 남음
            print(json.dumps({"id": case["id"], "error": record["error"], "seconds": {name: row["seconds"] for name, row in record["turns"].items()},
                              "spent_usd": spent(meter, logs, LLM_PRICE)}, ensure_ascii=False), flush=True)
        handle.write(json.dumps({"spent_usd": spent(meter, logs, LLM_PRICE)}) + "\n")
    print(f"원본 기록: {raw.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
