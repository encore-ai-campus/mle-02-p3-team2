"""네 업무 패키지의 실행 결과를 evaluation 패키지의 입력 레코드로 만들어 평가합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.evaluate --packages simple_project
TC_ 모델용 도구입니다. TCA_ 모델로 다시 만든 simple 은 대상이 아닙니다 (평가 질문: docs/trade_oracle/QUESTION_SET.md).
  ... --ragas                # 정상 답변에 RAGAS Faithfulness·Answer Relevancy (유료 호출 추가)
  ... --questions Q01 Q03    # 일부 문항만

질문은 docs/reports/trade/evaluation_questions.jsonl 입니다 (정답은 근거 문서 ID).
결과에는 원천 자료의 본문이 들어가므로 logs/ 아래 실행마다 새 폴더에 저장합니다 (Git 제외).
"""

import argparse
import asyncio
import importlib
import json
from datetime import datetime
from pathlib import Path
from time import perf_counter

from common.query_log_config import load_project_environment

from ..evaluation import EvaluationConfig, EvaluationController, RagasEvaluator

BASE = __package__.rsplit(".", 1)[0]
ROOT = Path(__file__).resolve().parents[3]
QUESTIONS = ROOT / "docs" / "reports" / "trade" / "evaluation_questions.jsonl"
OUTPUT = ROOT / "logs" / BASE / "evaluation"
# 패키지 -> (모듈, 진입 함수)
ENTRY_POINTS = {
    "simple_graph": ("simple_graph.trade_graph_controller", "answer_trade_graph_question"),
    "simple_project": ("simple_project.trade_controller", "answer_trade_question"),
    "simple_project_graph": ("simple_project_graph.trade_graph_controller", "answer_trade_graph_question"),
}
RAGAS_METRICS = ("faithfulness", "answer_relevancy")                # 기준 정답(원천 인용)이 필요 없는 지표


def to_record(question: dict, package: str, result: dict, seconds: float) -> dict:
    """실행 결과 → 평가 레코드. 보류·차단의 안내 문구는 답변으로 채점하지 않는다."""
    paths = "\n".join(path["text"] for path in result.get("graph_paths", []))
    retrieved = [{"id": doc["id"], "text": doc["text"]} for doc in result["documents"]]

    if paths:
        retrieved.append({"id": "GRAPH_PATHS", "text": paths})      # GraphRAG 는 프롬프트에 넣은 관계 근거까지 포함
    rankings = {name: ids for name, ids in result["rankings"].items() if name != "Lookup"}
    rankings["Evidence"] = [doc["id"] for doc in result["documents"]]  # 답변에 실제로 전달한 근거 순서
    record = {**question, "sample_id": f"{question['sample_id']}:{package}", "pipeline": package,
              "rankings": rankings, "retrieved": retrieved, "status": result["status"], "seconds": round(seconds, 1)}

    if result["status"] == "ANSWERED":
        record["answer"] = result["answer"]
    return record


def collect(questions: list[dict], packages: list[str]) -> list[dict]:
    records = []

    for package in packages:
        module, function = ENTRY_POINTS[package]
        run = getattr(importlib.import_module(f"{BASE}.{module}"), function)

        for question in questions:
            started = perf_counter()
            result = run(question["question"])
            record = to_record(question, package, result, perf_counter() - started)
            expected = "ANSWERED" if question["answerable"] else "WITHHELD"
            print(f"{record['sample_id']:<28} {record['status']:<10} 기대 {expected:<9} {record['seconds']}s", flush=True)
            records.append(record)
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 업무 평가")
    parser.add_argument("--packages", nargs="+", default=["simple_project"], choices=ENTRY_POINTS)
    parser.add_argument("--questions", nargs="+", help="문항 ID (생략하면 전체)")
    parser.add_argument("--ragas", action="store_true", help="RAGAS 채점 (유료)")
    args = parser.parse_args()
    load_project_environment()
    questions = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]

    if args.questions:
        questions = [question for question in questions if question["sample_id"] in args.questions]
    records = collect(questions, args.packages)
    run_directory = OUTPUT / f"{datetime.now():%Y%m%d_%H%M%S}"
    controller = EvaluationController(EvaluationConfig())
    summary = asyncio.run(controller.run_evaluation(records, run_directory))

    print("\n[검색 지표: 근거 순서 기준]")

    for method, metrics in summary["retrieval_summary"].items():

        if method.endswith(":Evidence"):
            print(f"  {method}: " + ", ".join(f"{name}={value:.2f}" if isinstance(value, float) else f"{name}={value}"
                                              for name, value in metrics.items()))
    citations = [row["citations"] for row in summary["answers"] if row["citations"]]
    print(f"[인용] 답변 {len(citations)}건 중 인용이 모두 근거에 있는 답변 "
          f"{sum(item['all_citations_retrieved'] for item in citations)}건")

    if args.ragas:
        answered = [record for record in records if "answer" in record]
        ragas = RagasEvaluator()
        ragas.metric_needs = {name: RagasEvaluator.DEFAULT_NEEDS[name] for name in RAGAS_METRICS}
        print(f"[RAGAS] 답변 {len(answered)}건")

        def save(record, name, score) -> None:
            print(f"  {record['sample_id']} {name}={score:.3f}", flush=True)

            with (run_directory / "ragas.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps({"sample_id": record["sample_id"], "metric": name, "score": score}) + "\n")

        asyncio.run(ragas.evaluate(answered, on_metric_result=save))
    print(f"저장: {run_directory}")


if __name__ == "__main__":
    main()
