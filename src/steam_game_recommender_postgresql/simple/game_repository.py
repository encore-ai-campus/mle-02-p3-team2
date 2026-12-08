"""Common PostgreSQL 세션과 SQL Mapper(game_repository.sql)로 게임을 조회합니다."""

import json                                                                                             # 질문 벡터를 pgvector 입력 문자열로 전달
import os                                                                                               # 접속 URL 환경변수 확인
from pathlib import Path                                                                                # SQL Mapper 폴더 위치

from common.database_manager import DatabaseManager                                  # PostgreSQL 연결 pool 관리
from common.postgres_db_session import PostgresDbSession                             # SQL 실행·SQL 로그를 맡는 Common 세션
from common.query_log_config import attach_query_log_handlers                        # SQL 로그 파일 handler 등록
from common.query_logger import QueryLogger                                          # 비밀번호·키 바인드 마스킹 기본 목록

from .config import DB_URL_ENV, SQL_LOG_PATH                                                            # 접속 환경변수 이름과 SQL 로그 위치


# ==============================================================
# 읽기 전용 PostgreSQL 세션을 만들어 반환
# 입력: 없음 (.env 의 DB_URL 사용) / 반환: 호출자가 finally에서 database_manager.close()할 세션
# region 세션 보안 옵션
# DatabaseManager(read_only=True): 연결마다 서버 세션을 읽기 전용으로 만들고 모든 트랜잭션을 READ ONLY로 시작한다.
# 읽기 전용 manager 의 세션은 execute·execute_many·transaction 호출도 거부한다.
# sql_log_mode="replay": 바인드를 채운 재실행용 SQL 전문을 logs/.../simple/sql.log에 기록한다.
# endregion
# ==============================================================
def create_postgres_session() -> PostgresDbSession:
    manager = DatabaseManager(read_only=True)                                                           # 생성 시 .env 를 읽음 (아직 접속하지 않음)
    if not (os.getenv(DB_URL_ENV) or "").strip():                                                       # 접속 전에 URL 확인
        raise PermissionError(f"Simple PostgreSQL 접속에는 {DB_URL_ENV} 환경변수가 필요합니다.")
    attach_query_log_handlers(terminal=False, file_path=SQL_LOG_PATH)                                   # 터미널에는 업무 로그만, SQL은 파일에
    return PostgresDbSession(
        mapper_root=Path(__file__).resolve().parent,                                                    # 이 폴더의 *.sql 을 Mapper로 등록
        camel_case_keys=False,                                                                          # 결과 key를 game_id처럼 컬럼명 그대로 사용
        database_manager=manager,
        sql_log_mode="replay",
        sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS,
    )


# ==============================================================
# 검색 대상 게임의 ID와 검색 본문을 조회 (BM25 검색 재료)
# 입력: 세션, 게임 ID 목록 / 반환: [{"id": ..., "text": ...}, ...]
# ==============================================================
def load_games(session: PostgresDbSession, game_ids: list[str]) -> list[dict]:
    # game_repository.sql 의 "-- name: select_games" 블록 실행
    rows = session.select_list("game_repository.select_games", {"game_ids": list(game_ids)})
    return [{"id": row["game_id"], "text": row["search_text"]} for row in rows]


# ==============================================================
# 질문 키워드가 많이 포함된 게임 순으로 조회 (SQL 키워드 검색)
# 입력: 세션, 키워드 목록, 게임 ID 목록, 결과 수 / 반환: keyword_score가 붙은 게임 목록
# ==============================================================
def search_games_by_keywords(session: PostgresDbSession, keywords: list[str], game_ids: list[str],
                             limit: int) -> list[dict]:
    # game_repository.sql 의 "-- name: select_games_by_keywords" 블록 실행 (문자열 조립 없이 배열 바인드)
    rows = session.select_list("game_repository.select_games_by_keywords", {
        "keywords": list(keywords),
        "game_ids": list(game_ids),
        "limit_count": limit,
    })
    return [{"id": row["game_id"], "text": row["search_text"], "keyword_score": row["keyword_score"]}
            for row in rows]


# ==============================================================
# 질문 벡터와 저장 벡터(game.embedding)의 코사인 거리가 가까운 순으로 조회 (SQL 벡터 검색)
# 입력: 세션, 질문 벡터, 게임 ID 목록, 결과 수 / 반환: vector_distance가 붙은 게임 목록
# ==============================================================
def search_games_by_vector(session: PostgresDbSession, query_vector: list[float], game_ids: list[str],
                           limit: int) -> list[dict]:
    # game_repository.sql 의 "-- name: select_games_by_vector" 블록 실행 (JSON 문자열을 vector 로 CAST)
    rows = session.select_list("game_repository.select_games_by_vector", {
        "query_vector_json": json.dumps(query_vector),
        "game_ids": list(game_ids),
        "limit_count": limit,
    })
    return [{"id": row["game_id"], "text": row["search_text"], "vector_distance": row["distance"]}
            for row in rows]
