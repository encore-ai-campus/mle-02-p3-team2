"""질문 한 건으로 품목분류·관세 GraphRAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.simple_graph.main "HS 330499 를 베트남에 수출할 때 관세율은?"
  uv run python -m trade_compliance_assistant.simple_graph.main "질문" --search-only
검색 전용에서도 질문 분석·임베딩·HS 후보 선택(관세율 질문)은 OpenAI API 로 실행합니다.
"""

import argparse
import logging
import sys

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment

from .trade_answer_service import readable_answer, source_label
from .trade_graph_controller import answer_trade_graph_question


def print_result(result: dict) -> None:
    print(f"상태: {result['status']}")

    if result.get("answer"):
        print("\n" + readable_answer(result["answer"], result["documents"]))

    if result.get("withheld_reason"):
        print(f"보류 분류: {result['withheld_reason']}")

    for item in result["restrictions"]:
        print(f"지원하지 않는 자료: {item['message']}")

    for problem in result["problems"]:
        print(f"보류 사유: {problem}")

    if result["hs_candidates"]:
        print("\n[구성품별 HS 후보 - 확정 아님]")

        for item in result["hs_candidates"]:
            print(f"  {item['component']}: {item['hs6']} {item['name']} ({item['basis']})")
    tariffs = [doc for doc in result["documents"] if doc["kind"] == "tariff"]

    if tariffs:
        print("\n[관세율 - SQL 조회 결과]")

        for doc in tariffs:
            print(doc["text"])
    searched = [doc for doc in result["documents"] if doc["kind"] != "tariff"]

    if searched:
        print("\n[RAG 근거]")

        for doc in searched:
            print(f"  {source_label(doc)} [{doc['id']}] {doc['title']} - {doc['locator']}")

    if result["chunk_hits"]:
        print("\n[검색 청크 - 상위 5개]")

        for hit in [hit for hit in result["chunk_hits"] if hit["final_rank"] <= 5]:
            similarity = "-" if hit["similarity"] is None else f"{hit['similarity']:.4f}"
            print(f"  {hit['group']} {hit['final_rank']}위 유사도 {similarity} (벡터 {hit['vector_rank']}, "
                  f"키워드 {hit['keyword_rank']}) {hit['unit_locator']}")

    if result["graph"]:
        print(f"\n[그래프 탐색] 상태 {result['graph']['status']} · 시작 연번 {result['graph']['start_entries']}")

        for step in result["graph"]["traversals"]:
            print(f"  {step['label']}: {len(step['paths'])}건 {step.get('skipped', '')}")

            for path in step["paths"][:5]:
                print(f"    {path['text']}  [{path['evidence_id'] or '근거로 읽지 않음'}]")

    for gap in result["gaps"]:
        print(f"확인하지 못함: {gap}")

    for notice in result["notices"]:
        print(f"※ {notice}")

    if result["agent_log"]:
        print("\n[처리 경로] " + " → ".join(entry["agent"] for entry in result["agent_log"]))
    print(f"REQUEST_ID: {result['request_id']}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="품목분류·관세 GraphRAG")
    parser.add_argument("question", help="질문")
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")
    parser.add_argument("--verbose", action="store_true", help="SQL·실행 로그 출력")
    args = parser.parse_args()
    load_project_environment()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format=QUERY_LOG_FORMAT)
    print_result(answer_trade_graph_question(args.question, search_only=args.search_only))


if __name__ == "__main__":
    main()
