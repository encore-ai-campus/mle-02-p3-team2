"""질문 한 건의 게임 추천 RAG 흐름(임베딩 → 검색 → 재순위화 → 프롬프트 → 답변)을 실행합니다."""

import logging                                                                                                    # 실행 단계·순위 터미널 로그
from time import perf_counter                                                                                     # 실행 단계별 경과 시간 측정

from kiwipiepy import Kiwi                                                                                        # 한국어 형태소 분석기
from openai import OpenAI                                                                                         # 임베딩·재순위화·답변에 재사용하는 OpenAI client

from common.query_log_config import logged_request                                             # 질문 한 건을 SQL·Cypher 파일 로그에서 구분하는 데코레이터

from .config import (
    ANSWER_MODEL, EMBEDDING_DIMENSION, EMBEDDING_MODEL, SEARCH_TOP_K, CYPHER_LOG_PATH,
)                                                                                                                 # 모델 설정과 재순위화 결과 수
from .game_answer_service import build_prompt, create_chat_model, generate_answer                                 # 프롬프트 생성과 LLM 답변
from .game_repository import close_neo4j_session, create_neo4j_session, load_games                                # Neo4j 세션 생성·종료와 검색 대상 게임 조회
from .game_search_service import embed_question, rerank_games, search_games                                       # 임베딩·검색·재순위화
from .golden_dataset_repository import load_search_scope_game_ids                                                 # 검색을 허용할 게임 ID 범위

logger = logging.getLogger(__name__)                                                                              # 이 모듈의 업무 logger


# ==============================================================
# 질문 한 건으로 게임을 검색하고, 검색 전용이 아니면 LLM 추천 답변까지 생성
# 입력: 질문, 검색 전용 여부
# 반환: {"rankings": 방식별 게임 ID 순위, "ranked_games": 답변 근거, "reranking_skipped": 재순위화 미수행 여부, "answer": 답변}
# region 자원 관리와 실패 처리
# 질문 임베딩은 캐시 없이 매 실행마다 API로 직접 생성한다. search_only=True면 답변을 만들지 않는다.
# OpenAI client는 재시도 없이 30초 timeout으로 만들어 임베딩·재순위화·답변에 재사용한다.
# 재순위화가 실패하면 로컬 모델 없이 RRF 순위를 유지하고 reranking_skipped=True로 표시한다.
# Neo4j 세션(드라이버)과 OpenAI client는 이 함수에서 만들고 finally에서 닫는다.
# endregion
# ==============================================================
@logged_request("steam_game_recommender_postgresql", "simple_graph", "RAG", cypher_file=CYPHER_LOG_PATH)
def recommend_games(question: str, *, search_only: bool = False) -> dict:
    question = question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    request_started = perf_counter()                                                                              # 전체 요청 경과 시간 측정
    game_ids = load_search_scope_game_ids()                                                                       # 골든 manifest가 정한 200개 게임 범위

    client = None                                                                                                 # OpenAI client (try 안에서 생성, finally에서 닫음)
    session = None                                                                                                # Neo4j 세션 (finally에서 드라이버를 닫음)
    stage = "question_embedding"                                                                                  # 실패 로그에 남길 현재 단계
    try:
        client = OpenAI(max_retries=0, timeout=30.0)                                                              # 인증은 OPENAI_API_KEY 환경변수

        # 1. 질문 임베딩: 캐시 없이 매 실행마다 API로 직접 생성
        started = perf_counter()
        query_vector = embed_question(client, question)
        logger.info("단계 소요: question_embedding=%.3fs", perf_counter() - started)
        logger.info("질문 임베딩: model=%s, dimension=%s", EMBEDDING_MODEL, EMBEDDING_DIMENSION)

        # 2. Neo4j에서 검색 대상 게임 본문 조회
        stage = "game_read"
        started = perf_counter()
        session = create_neo4j_session()
        games = load_games(session, game_ids)
        logger.info("단계 소요: db_connect_and_game_read=%.3fs", perf_counter() - started)
        if not games:
            raise ValueError("검색 범위에 게임이 없습니다.")

        # 3. Cypher 키워드·BM25·벡터 검색과 RRF 결합
        stage = "search"
        started = perf_counter()
        rankings = search_games(session, question, query_vector, game_ids, games, Kiwi())
        logger.info("단계 소요: search_total=%.3fs", perf_counter() - started)

        # 4. Hybrid_RRF 후보 전체를 한 번의 API 요청으로 재순위화 (답변 근거)
        stage = "rerank"
        started = perf_counter()
        reranking_skipped = False                                                                                 # 장애 시 RRF 대체 여부
        try:
            ranked_games = rerank_games(client, question, rankings["Hybrid_RRF"], SEARCH_TOP_K)
        except Exception as error:                                                                                # API 장애나 잘못된 응답은 RRF 순서 유지
            logger.warning("재순위화 미수행: type=%s, RRF 순위 유지", type(error).__name__)
            ranked_games = rankings["Hybrid_RRF"][:SEARCH_TOP_K]
            reranking_skipped = True
        logger.info("단계 소요: rerank=%.3fs", perf_counter() - started)
        rankings["Hybrid_Rerank"] = ranked_games
        ranking_ids = {name: [game["id"] for game in ranked] for name, ranked in rankings.items()}                # 방식별 게임 ID 순서
        logger.info("검색 순위: %s", ranking_ids)
        result = {"rankings": ranking_ids, "ranked_games": ranked_games, "reranking_skipped": reranking_skipped}

        # 5. 프롬프트 생성과 LLM 답변 (검색 전용이면 생략)
        if not search_only:
            stage = "answer_generation"
            started = perf_counter()
            messages = build_prompt(question, ranked_games)
            logger.info("프롬프트: model=%s, 근거 수=%s, 길이=%s자",
                        ANSWER_MODEL, len(ranked_games), len(messages[1].content))
            result["answer"] = generate_answer(create_chat_model(client), messages)
            logger.info("단계 소요: answer_generation=%.3fs", perf_counter() - started)

        return result
    except Exception as error:
        logger.error("Simple Graph 실행 실패: stage=%s, type=%s", stage, type(error).__name__)                        # 오류 문구에 섞일 수 있는 비밀값 제외
        raise
    finally:
        logger.info("단계 소요: request_total=%.3fs", perf_counter() - request_started)
        if session is not None:
            close_neo4j_session(session)
        if client is not None:
            client.close()
