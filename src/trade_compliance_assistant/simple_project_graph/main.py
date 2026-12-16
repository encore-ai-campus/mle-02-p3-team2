"""질문 한 건으로 품목분류·관세 Multi-Agent GraphRAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.simple_project_graph.main "질문"
  uv run python -m trade_compliance_assistant.simple_project_graph.main "질문" --search-only
검색 전용에서도 안전성 검사·질문 분석·임베딩은 OpenAI API 로 실행합니다.
"""

import argparse
import logging

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment

from .trade_graph_controller import answer_trade_graph_question


def main() -> None:
    parser = argparse.ArgumentParser(description="품목분류·관세 Multi-Agent GraphRAG")
    parser.add_argument("question", help="질문")
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")
    args = parser.parse_args()
    load_project_environment()
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)
    result = answer_trade_graph_question(args.question, search_only=args.search_only)
    print(f"상태: {result['status']} · 실행 순서: {' → '.join(result['steps'])}")

    for doc in result["documents"]:
        print(f"  [{doc['id']}] {doc['title']} - {doc['source']['title']}")

    if result.get("graph"):
        print(f"[그래프 탐색] 상태 {result['graph']['status']} · 시작 연번 {result['graph']['start_entries']}")

        for step in result["graph"]["traversals"]:
            print(f"  {step['label']}: {len(step['paths'])}건 {step.get('skipped', '')}")

            for path in step["paths"][:5]:
                print(f"    {path['text']}  [{path['evidence_id'] or '근거로 읽지 않음'}]")

    for item in result["restrictions"]:
        print(f"사용 제한: {item['message']}")

    for gap in result["gaps"]:
        print(f"확인하지 못함: {gap}")

    if result.get("answer"):
        print("\n" + result["answer"])

    for notice in result["notices"]:
        print(f"※ {notice}")
    print(f"REQUEST_ID: {result['request_id']}")


if __name__ == "__main__":
    main()
