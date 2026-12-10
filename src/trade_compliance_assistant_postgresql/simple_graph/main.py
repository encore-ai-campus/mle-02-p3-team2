"""질문 한 건으로 무역 업무 GraphRAG 를 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant_postgresql.simple_graph.main "베트남에 HS 330499 를 수출할 때 관세율은?"
  uv run python -m trade_compliance_assistant_postgresql.simple_graph.main "질문" --search-only
검색 전용에서도 질문 분석·재순위화는 OpenAI API 로 실행합니다.
"""

import argparse
import logging

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment

from .trade_graph_controller import answer_trade_graph_question


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 업무 GraphRAG")
    parser.add_argument("question", help="질문")
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")
    args = parser.parse_args()
    load_project_environment()
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)
    result = answer_trade_graph_question(args.question, search_only=args.search_only)
    print(f"상태: {result['status']} · HS: {result['hs_codes']}")

    for doc in result["documents"]:
        print(f"  [{doc['id']}] {doc['title']} - {doc['source']['title']}")

    for path in result["graph_paths"]:
        print(f"경로: {path['text']}")

    for gap in result["gaps"]:
        print(f"확인하지 못함: {gap}")

    if result.get("answer"):
        print("\n" + result["answer"])

    for notice in result["notices"]:
        print(f"※ {notice}")


if __name__ == "__main__":
    main()
