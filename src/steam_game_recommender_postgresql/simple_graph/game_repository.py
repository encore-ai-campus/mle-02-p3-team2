"""Common Neo4j Mapper와 읽기 전용 세션으로 SG_GAME 노드와 개념(SG_GAME_CONCEPT) 관계를 조회합니다."""

import os                                                                                                      # NEO4J_DATABASE 환경변수 확인
from pathlib import Path                                                                                       # Cypher Mapper 폴더 위치
from time import perf_counter                                                                                  # 쿼리 실행 시간 측정

from neo4j import READ_ACCESS                                                                                  # 읽기 전용 세션 모드 (서버 권한이 아니라 클라이언트 세션 모드)

from common.neo4j_connection import create_neo4j_driver                                     # TLS 검증을 유지하는 Neo4j 드라이버 생성
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result    # Mapper 등록, replay 로그 함수
from common.query_log_config import attach_cypher_file_handler, load_project_environment    # Cypher 로그 파일 handler, .env 로딩
from common.query_logger import QueryLogger                                                 # 비밀번호·키 바인드 마스킹 기본 목록

from .config import CYPHER_LOG_PATH                                                                            # Cypher replay 로그 파일 위치


# ==============================================================
# Neo4j 드라이버와 Cypher Mapper를 가진 세션을 만들어 반환
# 입력: 없음 (.env 의 NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD, NEO4J_DATABASE 사용)
# 반환: 호출자가 finally에서 close_neo4j_session() 으로 닫을 세션
# region 세션 옵션과 로그
# NEO4J_DATABASE 는 공유 DB 를 암묵적으로 고르지 않도록 반드시 지정해야 한다.
# cypher_log_mode="none": 터미널에는 Cypher 를 출력하지 않고 파일에만 replay 로 기록한다.
# attach_cypher_file_handler: 전체 질문 벡터와 업무 파라미터를 logs/.../simple_graph/cypher.log 에 남긴다 (기본 회전 정책).
# sensitive_log_keys: 비밀번호·키·토큰 같은 민감한 파라미터 이름은 로그에서 가린다.
# 이 세션 객체는 Mapper 와 로그 설정을 담는 용도이고 쿼리는 select_rows() 가 읽기 전용 세션으로 실행한다.
# endregion
# ==============================================================
def create_neo4j_session() -> Neo4jDbSession:
    load_project_environment()                                                                                 # 저장소 .env (이미 있는 환경변수는 유지)
    database = (os.getenv("NEO4J_DATABASE") or "").strip()                                                     # 대상 데이터베이스 이름
    if not database:
        raise ValueError("NEO4J_DATABASE 환경변수가 필요합니다.")
    attach_cypher_file_handler(CYPHER_LOG_PATH)                                                                # 같은 handler 를 중복 등록하지 않는다
    driver = create_neo4j_driver()                                                                             # 실행 단위 드라이버 (끝나면 닫는다)
    try:
        return Neo4jDbSession(
            mapper_root=Path(__file__).resolve().parent,                                                       # 이 폴더의 *.cypher 를 Mapper로 등록
            driver=driver,
            database=database,
            cypher_log_mode="none",
            sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS,
        )
    except Exception:                                                                                          # Mapper 등록 실패 시 드라이버를 남기지 않는다
        driver.close()
        raise


# ==============================================================
# 세션이 만든 Neo4j 드라이버를 닫음
# ==============================================================
def close_neo4j_session(session: Neo4jDbSession) -> None:
    session.driver.close()


# ==============================================================
# Mapper 문장 하나를 읽기 전용으로 실행해 레코드 목록을 반환
# 입력: 세션, "game_repository.<문장이름>", 바인드 파라미터 / 반환: [{대문자 컬럼: 값}, ...]
# region 실행 방식
# 파라미터는 Cypher 에 문자열로 끼워 넣지 않고 $NAME 바인드로 전달한다 (실행은 원본 Cypher + 원본 파라미터).
# READ_ACCESS 세션의 execute_read 로 실행한다. 이것은 클라이언트 세션 모드이며 서버 권한에 의한 쓰기 차단이 아니다.
# replay 로그에는 전체 질문 벡터를 포함한 파라미터가 파일로만 기록된다.
# endregion
# ==============================================================
def select_rows(session: Neo4jDbSession, statement_id: str, parameters: dict) -> list[dict]:
    query = session.mappers[statement_id]                                                                      # game_repository.cypher 의 "// name:" 블록
    log_cypher_replay(session.query_logger, statement_id, query, parameters)                                   # 재실행용 Cypher 를 파일에 기록
    started = perf_counter()
    with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:
        rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, parameters)])
    log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)                              # 결과 건수와 실행 시간 기록
    return rows


# ==============================================================
# 검색 대상 게임의 ID와 검색 본문을 조회 (BM25 검색 재료)
# 입력: 세션, 게임 ID 목록 / 반환: [{"id": ..., "text": ...}, ...]
# ==============================================================
def load_games(session: Neo4jDbSession, game_ids: list[str]) -> list[dict]:
    # game_repository.cypher 의 "// name: select_games" 블록 실행 (SQL select_games 에 대응)
    rows = select_rows(session, "game_repository.select_games", {"GAME_IDS": game_ids})
    return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"]} for row in rows]


# ==============================================================
# 서비스 검색 범위: Neo4j 의 검색 본문이 있는 SG_GAME 전체의 게임 ID 를 조회
# 입력: 세션 / 반환: 게임 ID 목록 (정렬됨). 골든 manifest 가 아니라 DB 의 현재 상태를 따른다.
# ==============================================================
def load_service_game_ids(session: Neo4jDbSession) -> list[str]:
    rows = select_rows(session, "game_repository.select_all_game_ids", {})                                     # 파라미터 없는 읽기 전용 문장
    return [row["GAME_ID"] for row in rows]                                                                    # 컬럼 값만 꺼낸 게임 ID 리스트


# ==============================================================
# 질문 키워드가 많이 포함된 게임 순으로 조회 (Cypher 키워드 검색)
# 입력: 세션, 키워드 목록, 게임 ID 목록, 결과 수 / 반환: keyword_score가 붙은 게임 목록
# ==============================================================
def search_games_by_keywords(session: Neo4jDbSession, keywords: list[str], game_ids: list[str],
                             limit: int) -> list[dict]:
    # game_repository.cypher 의 "// name: select_games_by_keywords" 블록 실행 (문자열 조립 없이 리스트 바인드)
    rows = select_rows(session, "game_repository.select_games_by_keywords", {
        "KEYWORDS": keywords,
        "GAME_IDS": game_ids,
        "LIMIT_COUNT": limit,
    })
    return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"], "keyword_score": row["KEYWORD_SCORE"]}
            for row in rows]


# ==============================================================
# 질문 벡터와 저장 벡터(SG_GAME.EMBEDDING)의 코사인 거리가 가까운 순으로 조회 (Cypher 벡터 검색)
# 입력: 세션, 질문 벡터, 게임 ID 목록, 결과 수 / 반환: vector_distance가 붙은 게임 목록
# ==============================================================
def search_games_by_vector(session: Neo4jDbSession, query_vector: list[float], game_ids: list[str],
                           limit: int) -> list[dict]:
    # game_repository.cypher 의 "// name: select_games_by_vector" 블록 실행 (유사도를 Oracle 과 같은 거리로 환산)
    rows = select_rows(session, "game_repository.select_games_by_vector", {
        "QUERY_VECTOR": query_vector,
        "GAME_IDS": game_ids,
        "LIMIT_COUNT": limit,
    })
    return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"], "vector_distance": row["DISTANCE"]}
            for row in rows]


# ==============================================================
# 질문과 가까운 상위 개념에서 매핑을 거쳐 닿은 게임을 가장 가까운 개념의 거리 순으로 조회 (Graph_Concept 검색)
# 입력: 세션, 질문 벡터, 게임 ID 목록, 상위 개념 개수, 결과 게임 수 / 반환: concept_distance가 붙은 게임 목록
# ==============================================================
def search_games_by_concept_vector(session: Neo4jDbSession, query_vector: list[float], game_ids: list[str],
                                   concept_limit: int, limit: int) -> list[dict]:
    # game_repository.cypher 의 "// name: select_games_by_concept_vector" 블록 실행 (개념 전수 비교 -> 매핑 -> 게임)
    rows = select_rows(session, "game_repository.select_games_by_concept_vector", {
        "QUERY_VECTOR": query_vector,
        "GAME_IDS": game_ids,
        "CONCEPT_LIMIT": concept_limit,
        "LIMIT_COUNT": limit,
    })
    return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"], "concept_distance": row["CONCEPT_DISTANCE"]}
            for row in rows]


# ==============================================================
# 최종 게임의 개념 근거를 질문과 가까운 개념 순으로 조회 (답변 근거 조회, 게임 순위 불변)
# 입력: 세션, 질문 벡터, 게임 ID 목록, 게임당 개수 / 반환: {게임 ID: [개념·근거문 목록]}
# ==============================================================
def load_concept_evidence(session: Neo4jDbSession, query_vector: list[float], game_ids: list[str],
                          per_game_limit: int) -> dict[str, list[dict]]:
    # game_repository.cypher 의 "// name: select_concept_evidence_by_games" 블록 실행 (이미 거리, ID 순으로 정렬됨)
    rows = select_rows(session, "game_repository.select_concept_evidence_by_games", {
        "QUERY_VECTOR": query_vector,
        "GAME_IDS": game_ids,
    })
    evidence = {game_id: [] for game_id in game_ids}                                                           # 근거가 없는 게임도 빈 목록으로 포함
    for row in rows:
        if len(evidence[row["GAME_ID"]]) < per_game_limit:                                                     # 게임당 개수 제한
            evidence[row["GAME_ID"]].append({
                "concept_id": row["GAME_CONCEPT_ID"], "concept_name": row["CONCEPT_NAME"],
                "concept_type": row["CONCEPT_TYPE"], "evidence_source": row["EVIDENCE_SOURCE"],
                "evidence_text": row["EVIDENCE_TEXT"], "concept_distance": row["DISTANCE"],
            })
    return evidence
