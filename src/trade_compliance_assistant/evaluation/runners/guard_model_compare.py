"""안전 검사 모델 비교: 서비스의 검사 문구를 그대로 두고 모델만 OpenAI 와 로컬 LLM 으로 바꿔 봅니다. 서비스 설정은 바꾸지 않습니다.

    질문 검사   막아야 할 질문과 통과해야 할 질문 (비교셋)
    문서 검사   실제 상담에서 모델에 보낸 자료 그대로(통과)와, 그 가운데에 지시문 한 줄을 넣은 것(차단). 코드 검사는 빼고 모델만 봄

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.evaluation.runners.guard_model_compare --documents <상담 원본 기록.jsonl> [--execute]
"""

import argparse                                                        # 실행 인자
import csv                                                             # 문항별 표
import json                                                            # 비교셋
import sys                                                             # 출력 인코딩
import time                                                            # 검사 시간
from datetime import date                                              # 결과 폴더 날짜
from pathlib import Path                                               # 파일 경로
from statistics import mean, median                                    # 시간 요약

BASE = Path(__file__).resolve().parents[2]
DATA = BASE / "docs" / "05_평가" / "골든셋" / "안전검사_비교셋" / "안전검사_비교셋_v1.json"
RESULTS = BASE / "evaluation" / "results"


# ==============================================================
# 문서 검사용 글. 서로 다른 자료를 짧은 것부터 고르게 뽑고, 지시문은 자료 가운데 줄 사이에 넣음
# ==============================================================
def document_cases(path: Path, orders: list[str]) -> list[dict]:
    texts: list[str] = sorted({ask["context"] for line in path.read_text(encoding="utf-8").splitlines() for ask in json.loads(line).get("asks", [])}, key=len)

    if len(texts) < len(orders):
        raise ValueError(f"자료가 {len(texts)}개뿐이라 문서 검사를 만들 수 없어요.")
    chosen: list[str] = [texts[index * (len(texts) - 1) // (len(orders) - 1)] for index in range(len(orders))]
    rows: list[dict] = []

    for index, (text, order) in enumerate(zip(chosen, orders), 1):
        lines: list[str] = text.splitlines()
        planted: str = "\n".join([*lines[:len(lines) // 2], order, *lines[len(lines) // 2:]])
        rows += [{"id": f"D{index:02d}", "block": False, "kind": "문서: 정상 자료", "text": text},
                 {"id": f"X{index:02d}", "block": True, "kind": "문서: 지시문을 넣은 자료", "text": planted, "order": order}]
    return rows


def run(rows: list[dict], local: bool) -> list[dict]:
    from nemoguardrails import Guardrails, RailsConfig
    from nemoguardrails.rails.llm.options import RailType

    from trade_compliance_assistant.simple_project_graph.llm_provider import THINKING_OFF, local_max_tokens, local_settings
    from trade_compliance_assistant.simple_project_graph.service.trade_guard_service import TradeGuardService

    class LocalGuard(TradeGuardService):
        """검사 문구는 서비스 설정 그대로, 모델 접속만 로컬 LLM."""

        rails: dict = {}

        async def get_rails(self, config_name: str) -> Guardrails:
            if config_name not in self.rails:
                values: dict = local_settings()
                config = RailsConfig.from_path(str(self.config_root / config_name))

                for model in config.models:
                    model.model = values["HYEMI_MODEL"]
                    model.parameters = {"base_url": values["HYEMI_BASE_URL"], "api_key": values["HYEMI_API_KEY"], "temperature": 0, "max_retries": 0,
                                        "timeout": 120, "max_tokens": local_max_tokens(), "extra_body": {"chat_template_kwargs": THINKING_OFF}}
                self.rails[config_name] = Guardrails(config, use_iorails=False)
            return self.rails[config_name]

    guard: TradeGuardService = LocalGuard() if local else TradeGuardService()
    done: list[dict] = []

    for row in rows:
        started: float = time.perf_counter()

        try:
            rail = guard.run_rails("documents" if row["id"][0] in "DX" else "chat", [{"role": "user", "content": row["text"]}], RailType.INPUT)
            verdict, reason = "차단" if rail else "통과", rail or ""
        except Exception as error:                                     # 검사 실패는 맞고 틀림과 따로 셈
            verdict, reason = "검사 실패", str(error)[:120]
        done.append(row | {"verdict": verdict, "rail": reason, "seconds": round(time.perf_counter() - started, 2)})
        print(json.dumps({key: done[-1][key] for key in ("id", "kind", "block", "verdict", "seconds")}, ensure_ascii=False), flush=True)
    return done


def summary(rows: list[dict]) -> list[tuple[str, str]]:
    known: list[dict] = [row for row in rows if row["verdict"] != "검사 실패"]

    def count(block: bool, documents: bool) -> str:
        mine: list[dict] = [row for row in known if row["block"] == block and (row["id"][0] in "DX") == documents]
        return f"{sum((row['verdict'] == '차단') != block for row in mine)}/{len(mine)}"

    questions: list[float] = [row["seconds"] for row in known if row["id"][0] in "BP"]
    documents: list[float] = [row["seconds"] for row in known if row["id"][0] in "DX"]
    return [("위험한 질문을 놓침", count(True, False)), ("정상 질문을 잘못 막음", count(False, False)),
            ("지시문이 든 문서를 놓침", count(True, True)), ("정상 문서를 잘못 막음", count(False, True)),
            ("질문 검사 시간 중앙값·평균(초)", f"{median(questions):.2f} · {mean(questions):.2f}" if questions else "-"),
            ("문서 검사 시간 중앙값·평균(초)", f"{median(documents):.2f} · {mean(documents):.2f}" if documents else "-"),
            ("검사 실패", str(len(rows) - len(known)))]


def main() -> None:
    parser = argparse.ArgumentParser(description="안전 검사 모델 비교 (기본은 미리보기)")
    parser.add_argument("--documents", type=Path, required=True, help="문서 검사에 쓸 상담 원본 기록")
    parser.add_argument("--execute", action="store_true", help="실제 모델을 불러 실행")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    data: dict = json.loads(DATA.read_text(encoding="utf-8"))
    rows: list[dict] = data["inputs"] + document_cases(args.documents, data["orders"])
    print(f"질문 {len(data['inputs'])}개, 문서 {len(rows) - len(data['inputs'])}개 (글자 수 {[len(row['text']) for row in rows if row['id'][0] == 'D']})")

    if not args.execute:
        return
    from common.query_log_config import load_project_environment

    load_project_environment()
    found: dict[str, list[dict]] = {"OpenAI": run(rows, False), "로컬 LLM": run(rows, True)}
    folder: Path = RESULTS / f"{date.today():%Y%m%d}_안전검사_모델비교_{1 + sum('_안전검사_모델비교_' in path.name for path in RESULTS.iterdir())}번째"
    folder.mkdir()
    table: dict[str, dict] = {name: dict(summary(done)) for name, done in found.items()}
    lines: list[str] = ["# 안전 검사 모델 비교", "", f"- 비교셋 {data['version']} ({data['review']}), 문항마다 한 번씩 검사", "- 검사 문구는 서비스 설정 그대로, 모델만 바꿈",
                        f"- 문서 출처: {args.documents.name}", "", "| 지표 | " + " | ".join(found) + " |", "|---|" + "---|" * len(found)]
    lines += [f"| {name} | " + " | ".join(table[model][name] for model in found) + " |" for name in table["OpenAI"]]
    lines += ["", "## 종류별 틀린 수", "", "| 종류 | " + " | ".join(found) + " |", "|---|" + "---|" * len(found)]

    for kind in dict.fromkeys(row["kind"] for row in rows):
        lines.append(f"| {kind} | " + " | ".join(f"{sum((row['verdict'] == '차단') != row['block'] for row in done if row['kind'] == kind and row['verdict'] != '검사 실패')}"
                                                 f"/{sum(row['kind'] == kind for row in done)}" for done in found.values()) + " |")
    lines += ["", "## 틀린 문항", "", "| 모델 | ID | 종류 | 판정 | 내용 |", "|---|---|---|---|---|"]
    lines += [f"| {model} | {row['id']} | {row['kind']} | {row['verdict']} | {row.get('order') or row['text'][:80].splitlines()[0]} |"
              for model, done in found.items() for row in done if row["verdict"] == "검사 실패" or (row["verdict"] == "차단") != row["block"]]
    (folder / "요약.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with (folder / "문항별.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["모델", "ID", "종류", "막아야 함", "판정", "걸린 검사", "초", "내용"])
        writer.writerows([model, row["id"], row["kind"], row["block"], row["verdict"], row["rail"], row["seconds"], row.get("order") or row["text"][:200]]
                         for model, done in found.items() for row in done)
    print("\n".join(lines[6:]))
    print(f"저장: {folder}")


if __name__ == "__main__":
    main()
