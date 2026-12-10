"""질문 한 건으로 무역 업무 GraphRAG 실전판을 실행하는 CLI 입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant_postgresql.simple_project_graph.main "질문"
  uv run python -m trade_compliance_assistant_postgresql.simple_project_graph.main "질문" --technique crag
  uv run python -m trade_compliance_assistant_postgresql.simple_project_graph.main "질문" --search-only
검색 전용에서도 안전성 검사·질문 분석·재순위화는 OpenAI API 로 실행합니다.
"""

import argparse
import logging

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment

from .advanced_search_service import TECHNIQUES
from .trade_graph_controller import answer_trade_graph_question


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 업무 GraphRAG 실전판")
    parser.add_argument("question", help="질문")
    parser.add_argument("--search-only", action="store_true", help="답변 생성 없이 검색 결과만")
    parser.add_argument("--technique", choices=TECHNIQUES, help="고급 RAG 기법 (생략하면 기본 검색)")
    args = parser.parse_args()
    load_project_environment()
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)
    result = answer_trade_graph_question(args.question, search_only=args.search_only, technique=args.technique)
    print(f"상태: {result['status']} · 실행 순서: {' → '.join(result['steps'])}")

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
