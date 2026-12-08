"""질문 한 건의 GraphRAG 흐름(BM25·Vector·개념 검색 → RRF → 재순위화 → 개념 근거 조회 → 답변)을 실행합니다."""

import logging                                                                                                         # 실행 단계·순위 터미널 로그
from time import perf_counter                                                                                          # 실행 단계별 경과 시간 측정

from kiwipiepy import Kiwi                                                                                             # 한국어 형태소 분석기
from openai import OpenAI                                                                                              # 임베딩·재순위화·답변에 재사용하는 OpenAI client

from common.query_log_config import logged_request                                                  # 질문 한 건을 SQL·Cypher 파일 로그에서 구분하는 데코레이터

from .config import (
    ANSWER_MODEL, EMBEDDING_DIMENSION, EMBEDDING_MODEL, SEARCH_TOP_K, CYPHER_LOG_PATH,
)                                                                                                                      # 모델 설정과 재순위화 결과 수
from .game_answer_service import create_chat_model, generate_answer                                                    # 기존 LLM 답변 호출
from .game_repository import (
    close_neo4j_session, create_neo4j_session, load_games, load_service_game_ids,
)                                                                                                                      # Neo4j 세션 생성·종료, 검색 대상 게임 조회, 서비스 범위 게임 ID 조회
from .game_graph_answer_service import build_graph_prompt                                                              # 근거를 구분한 GraphRAG 프롬프트
from .game_graph_search_service import expand_graph_evidence, search_graph_hybrid                                      # 그래프 검색·RRF 결합과 개념 근거 조회
from .game_search_service import embed_question, rerank_games                                                          # 기존 질문 임베딩·재순위화
from .golden_dataset_repository import load_search_scope_game_ids                                                      # 검색을 허용할 게임 ID 범위

logger = logging.getLogger(__name__)                                                                                   # 이 모듈의 업무 logger

SCOPE_EVALUATION = "evaluation"                                                                                        # 평가용 범위: 골든 manifest 의 200개 게임 (재현성 유지)
SCOPE_SERVICE = "service"                                                                                              # 서비스용 범위: Neo4j 의 SG_GAME 전체 (신규 등록 게임 포함)


# ==============================================================
# 질문 한 건으로 GraphRAG 검색을 하고, 검색 전용이 아니면 LLM 추천 답변까지 생성
# 입력: 질문, 검색 전용 여부, 검색 범위(search_scope: evaluation 기본 | service)
# 반환: {"rankings": 방식별 게임 ID 순위, "ranked_games": 답변 근거 게임, "evidence": {게임 ID: [개념 근거]}, "reranking_skipped": 재순위화 미수행 여부, "answer": 답변}
# region 실행 순서와 자원 관리
# 질문 임베딩은 캐시 없이 매 실행마다 API 로 직접 생성하고, search_only=True 면 답변을 만들지 않는다.
# 검색 범위: evaluation 은 골든 manifest 의 200게임(기본값이라 기존 호출과 평가 결과가 그대로이다), service 는 Neo4j 의 SG_GAME 전체이다.
# 일반 서비스 진입점(CLI·화면)은 service 를, 골든 평가 실행은 evaluation 을 명시해 호출한다. 점수·정렬 로직은 범위와 관계없이 같다.
# 흐름: 질문 임베딩 → 게임 본문 조회 → BM25·Vector·개념 검색 → RRF → 재순위화(API 한 번) → 개념 근거 조회 → 프롬프트·답변.
# Neo4j 조회는 게임 본문, 벡터 검색, 개념 -> 게임 탐색, 개념 근거 조회로 질문당 4회이다.
# 답변 근거 게임은 Graph_Hybrid_Rerank 결과이며, 근거 조회는 그 게임 순위를 바꾸지 않는다.
# 근거 조회는 Neo4j 읽기만 하므로 검색 전용 실행에서도 수행해 화면에서 근거를 볼 수 있다.
# 재순위화 API 가 실패하면 로컬 모델 없이 RRF 순위를 유지하고 reranking_skipped=True 로 표시한다.
# endregion
# ==============================================================
@logged_request("steam_game_recommender_postgresql", "simple_graph", "GraphRAG", cypher_file=CYPHER_LOG_PATH)
def recommend_graph_games(question: str, *, search_only: bool = False, search_scope: str = SCOPE_EVALUATION) -> dict:
    question = question.strip()
    if not question:
        raise ValueError("질문을 입력하세요.")
    if search_scope not in (SCOPE_EVALUATION, SCOPE_SERVICE):                                                          # 잘못된 범위는 접속하기 전에 거부
        raise ValueError(f"검색 범위는 {SCOPE_EVALUATION} 또는 {SCOPE_SERVICE} 여야 합니다: {search_scope}")                       # 허용 값 두 가지(evaluation, service) 밖이면 중단
    request_started = perf_counter()                                                                                   # 전체 요청 경과 시간 측정
    game_ids = load_search_scope_game_ids() if search_scope == SCOPE_EVALUATION else []                                # 평가 범위: 골든 manifest 200개 (service 는 DB 연결 뒤 조회)

    client = None                                                                                                      # OpenAI client (try 안에서 생성, finally에서 닫음)
    session = None                                                                                                     # Neo4j 세션 (finally에서 드라이버를 닫음)
    stage = "question_embedding"                                                                                       # 실패 로그에 남길 현재 단계
    try:
        client = OpenAI(max_retries=0, timeout=30.0)                                                                   # 인증은 OPENAI_API_KEY 환경변수

        # 1. 질문 임베딩: 캐시 없이 매 실행마다 API로 직접 생성
        started = perf_counter()
        query_vector = embed_question(client, question)
        logger.info("단계 소요: question_embedding=%.3fs", perf_counter() - started)
        logger.info("질문 임베딩: model=%s, dimension=%s", EMBEDDING_MODEL, EMBEDDING_DIMENSION)

        # 2. Neo4j에서 검색 대상 게임 본문 조회
        stage = "game_read"
        started = perf_counter()
        session = create_neo4j_session()
        if search_scope == SCOPE_SERVICE:                                                                              # 서비스 범위: DB 에 있는 SG_GAME 전체
            game_ids = load_service_game_ids(session)                                                                  # DB 의 SG_GAME 전체 게임 ID (신규 등록 게임 포함)
            logger.info("검색 범위: service, 게임 %d건", len(game_ids))                                                       # 서비스 범위의 게임 수 로그
        games = load_games(session, game_ids)
        logger.info("단계 소요: db_connect_and_game_read=%.3fs", perf_counter() - started)
        if not games:
            raise ValueError("검색 범위에 게임이 없습니다.")

        # 3. BM25·Vector·개념 검색과 RRF 결합 (키워드 Cypher 검색은 하지 않음)
        stage = "search"
        started = perf_counter()
        rankings = search_graph_hybrid(session, question, query_vector, game_ids, games, Kiwi())
        logger.info("단계 소요: search_total=%.3fs", perf_counter() - started)

        # 4. RRF 후보 전체를 한 번의 API 요청으로 재순위화 (답변 근거)
        stage = "rerank"
        started = perf_counter()
        reranking_skipped = False                                                                                      # 장애 시 RRF 대체 여부
        try:
            ranked_games = rerank_games(client, question, rankings["Graph_Hybrid_RRF"], SEARCH_TOP_K)
        except Exception as error:                                                                                     # API 장애나 잘못된 응답은 RRF 순서 유지
            logger.warning("재순위화 미수행: type=%s, RRF 순위 유지", type(error).__name__)
            ranked_games = rankings["Graph_Hybrid_RRF"][:SEARCH_TOP_K]
            reranking_skipped = True
        logger.info("단계 소요: rerank=%.3fs", perf_counter() - started)
        rankings["Graph_Hybrid_Rerank"] = ranked_games
        ranking_ids = {name: [game["id"] for game in ranked] for name, ranked in rankings.items()}                     # 방식별 게임 ID 순서
        logger.info("검색 순위: %s", ranking_ids)

        # 5. 답변 근거 조회: 최종 게임의 개념 근거를 읽음 (순위 불변)
        stage = "evidence"
        evidence = expand_graph_evidence(session, query_vector, ranked_games)
        result = {"rankings": ranking_ids, "ranked_games": ranked_games, "evidence": evidence,
                  "reranking_skipped": reranking_skipped}

        # 6. 프롬프트 생성과 LLM 답변 (검색 전용이면 생략)
        if not search_only:
            stage = "answer_generation"
            started = perf_counter()
            messages = build_graph_prompt(question, ranked_games, evidence)
            logger.info("프롬프트: model=%s, 근거 수=%s, 길이=%s자",
                        ANSWER_MODEL, len(ranked_games), len(messages[1].content))
            result["answer"] = generate_answer(create_chat_model(client), messages)
            logger.info("단계 소요: answer_generation=%.3fs", perf_counter() - started)

        return result
    except Exception as error:
        logger.error("Simple Graph GraphRAG 실행 실패: stage=%s, type=%s", stage, type(error).__name__)                    # 오류 문구에 섞일 수 있는 비밀값 제외
        raise
    finally:
        logger.info("단계 소요: request_total=%.3fs", perf_counter() - request_started)
        if session is not None:
            close_neo4j_session(session)
        if client is not None:
            client.close()
