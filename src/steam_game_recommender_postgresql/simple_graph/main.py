"""질문 한 건으로 Simple Graph 게임 추천 RAG(Neo4j Cypher)를 실행하는 CLI입니다 (기본: 검색 전용).

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
  uv run python -m steam_game_recommender_postgresql.simple_graph.main "질문"
  uv run python -m steam_game_recommender_postgresql.simple_graph.main --sample-id SG001
  uv run python -m steam_game_recommender_postgresql.simple_graph.main --sample-id SG001 --answer
BM25·Vector·개념 검색, RRF, 재순위화, 개념 근거 조회를 쓰는 GraphRAG 로 실행합니다.
--answer 를 주면 검색 뒤 AI 답변까지 생성합니다 (질문 임베딩·재순위화는 OpenAI API 로 실행).
"""

import argparse                                                                                    # CLI 인자 해석
import logging                                                                                     # 업무 로그 출력

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment  # 로그 형식과 .env 로딩

from .game_graph_controller import recommend_graph_games                                           # 질문 한 건 GraphRAG 실행
from .golden_dataset_repository import load_golden_questions                                       # 골든 질문 한 건 선택


# ==============================================================
# CLI 인자로 질문 한 건을 정하고 검색(또는 답변 생성)을 실행해 결과 출력
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="Simple Graph 단일 질문 게임 추천 RAG (기본: 검색 전용)")
    question_group = parser.add_mutually_exclusive_group(required=True)                            # 직접 질문과 골든 문항 중 하나만
    question_group.add_argument("question", nargs="?", help="직접 입력할 질문")
    question_group.add_argument("--sample-id", help="골든 질문 문항 ID (예: SG001)")
    parser.add_argument("--answer", action="store_true", help="검색 뒤 LLM 답변까지 생성")
    parser.add_argument("--scope", choices=["evaluation", "service"],
                        help="검색 범위 (기본: 직접 질문은 service, 골든 문항은 evaluation)")
    args = parser.parse_args()

    load_project_environment()                                                                     # 저장소 .env (이미 있는 환경변수는 유지)
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)

    question = args.question
    if args.sample_id:
        golden_questions = load_golden_questions()
        if args.sample_id not in golden_questions:
            parser.error(f"골든 문항 ID가 없습니다: {args.sample_id}")
        question = golden_questions[args.sample_id]

    scope = args.scope or ("evaluation" if args.sample_id else "service")                          # 골든 문항은 평가 범위, 직접 질문은 서비스 범위
    result = recommend_graph_games(question, search_only=not args.answer, search_scope=scope)
    for name, game_ids in result["rankings"].items():                                              # 검색 방식별 게임 ID 순위
        print(f"{name}: {game_ids}")
    for game_id, concepts in result.get("evidence", {}).items():                                   # GraphRAG 답변 근거 요약 (게임 ID -> 개념 근거)
        print(f"근거 {game_id}: 개념 {len(concepts)}건")
    if "answer" in result:
        print("\nAI 답변:\n" + result["answer"])


if __name__ == "__main__":
    main()
