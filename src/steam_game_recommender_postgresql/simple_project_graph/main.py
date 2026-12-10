"""질문 한 건으로 Simple Project 게임 추천 GraphRAG 를 실행하는 CLI 입니다 (기본: 검색 전용).

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
  uv run python -m steam_game_recommender_postgresql.simple_project_graph.main "질문"
  uv run python -m steam_game_recommender_postgresql.simple_project_graph.main --sample-id SG001 --answer
  uv run python -m steam_game_recommender_postgresql.simple_project_graph.main "질문" --answer --technique crag
검색 전용에서도 안전성 검사·임베딩·재순위화는 OpenAI API 로 실행합니다.
"""

import argparse                                                                                      # CLI 인자 해석
import logging                                                                                       # 업무 로그 출력

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment    # 로그 형식과 .env 로딩

from .advanced_search_service import TECHNIQUES                                                      # 고급 RAG 기법
from .game_graph_controller import SEARCH_SCOPES, recommend_graph_games                              # 질문 한 건 실행
from .golden_dataset_repository import load_golden_questions                                         # 골든 질문


def main() -> None:
    parser = argparse.ArgumentParser(description="Simple Project 게임 추천 GraphRAG (기본: 검색 전용)")
    question_group = parser.add_mutually_exclusive_group(required=True)                              # 직접 질문과 골든 문항 중 하나만
    question_group.add_argument("question", nargs="?", help="직접 입력할 질문")
    question_group.add_argument("--sample-id", help="골든 질문 문항 ID (예: SG001)")
    parser.add_argument("--answer", action="store_true", help="검색 뒤 답변 생성과 근거 검증까지")
    parser.add_argument("--technique", choices=TECHNIQUES, help="고급 RAG 기법 (생략하면 기본 검색)")
    parser.add_argument("--scope", choices=SEARCH_SCOPES, default="evaluation", help="검색 범위")
    args = parser.parse_args()
    load_project_environment()
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)
    question = args.question

    if args.sample_id:
        golden_questions = load_golden_questions()

        if args.sample_id not in golden_questions:
            parser.error(f"골든 문항 ID가 없습니다: {args.sample_id}")
        question = golden_questions[args.sample_id]
    result = recommend_graph_games(question, search_only=not args.answer, search_scope=args.scope, technique=args.technique)

    for name, game_ids in result["rankings"].items():                                                # 검색 방식별 게임 ID 순위
        print(f"{name}: {game_ids}")
    print(f"검색 전략: {result['strategy']}")
    print(f"상태: {result['status']} · 실행 순서: {' → '.join(result['steps'])}")

    if result.get("answer"):
        print("\n" + result["answer"])


if __name__ == "__main__":
    main()
