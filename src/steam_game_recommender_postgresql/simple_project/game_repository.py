"""PostgreSQL 에서 게임을 읽는 Repository. SQL 은 game_repository.sql 에 있습니다."""

import json                                                                                   # 질문 벡터를 pgvector 입력 문자열로 전달
import os                                                                                     # 접속 URL 환경변수 확인
from pathlib import Path                                                                      # SQL Mapper 폴더 위치

from common.database_manager import DatabaseManager                        # PostgreSQL 연결 pool 관리
from common.postgres_db_session import PostgresDbSession                   # SQL 실행·SQL 로그를 맡는 Common 세션
from common.query_log_config import attach_query_log_handlers              # SQL 로그 파일 handler 등록
from common.query_logger import QueryLogger                                # 비밀번호·키 바인드 마스킹 기본 목록

from .config import DB_URL_ENV, SQL_LOG_PATH                                                  # 접속 환경변수 이름과 SQL 로그 위치
from .tracing import traced                                                                   # 검색 쿼리를 Langfuse Observation 으로 기록


# ==============================================================
# 게임 조회 Repository
# 객체 하나가 요청 하나의 DB 세션을 가진다. 세션은 처음 조회할 때 만들고 close() 로 닫는다.
# 따라서 입력 검사에서 차단된 요청은 DB 에 접속하지 않는다.
# 반환 게임 모양: {"id": 게임 ID, "text": 검색 본문, ...점수}
# ==============================================================
class GameRepository:

    def __init__(self) -> None:
        self._session: PostgresDbSession | None = None                                        # 첫 조회 전에는 없음

    # ==============================================================
    # 읽기 전용 세션 (처음 접근할 때 한 번 생성)
    # DatabaseManager(read_only=True): 연결마다 서버 세션을 읽기 전용으로 만들고 모든 트랜잭션을 READ ONLY 로 시작한다.
    # sql_log_mode="replay": 바인드를 채운 재실행용 SQL 전문을 sql.log 에 기록한다.
    # ==============================================================
    @property
    def session(self) -> PostgresDbSession:

        if self._session is None:
            manager = DatabaseManager(read_only=True)                                         # 생성 시 .env 를 읽음 (아직 접속하지 않음)

            if not (os.getenv(DB_URL_ENV) or "").strip():
                raise PermissionError(f"Simple Project PostgreSQL 접속에는 {DB_URL_ENV} 환경변수가 필요합니다.")
            attach_query_log_handlers(terminal=False, file_path=SQL_LOG_PATH)                 # 터미널에는 업무 로그만, SQL은 파일에
            self._session = PostgresDbSession(
                mapper_root=Path(__file__).resolve().parent,                                  # 이 폴더의 *.sql 을 Mapper로 등록
                camel_case_keys=False,                                                        # 결과 key를 game_id처럼 컬럼명 그대로 사용
                database_manager=manager,
                sql_log_mode="replay",
                sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS,
            )
        return self._session

    def close(self) -> None:

        if self._session is not None:
            self._session.database_manager.close()
            self._session = None

    # 검색 대상 게임의 ID와 본문 (BM25 검색 재료)
    def load_games(self, game_ids: list[str]) -> list[dict]:
        rows = self.session.select_list("game_repository.select_games", {"game_ids": list(game_ids)})
        return [{"id": row["game_id"], "text": row["search_text"]} for row in rows]

    # 질문 키워드가 많이 포함된 게임 순 (SQL 키워드 검색)
    @traced("sql_keyword_search", as_type="retriever")
    def search_by_keywords(self, keywords: list[str], game_ids: list[str], limit: int) -> list[dict]:
        rows = self.session.select_list("game_repository.select_games_by_keywords", {
            "keywords": list(keywords),
            "game_ids": list(game_ids),
            "limit_count": limit,
        })
        return [{"id": row["game_id"], "text": row["search_text"], "keyword_score": row["keyword_score"]}
                for row in rows]

    # 질문 벡터와 저장 벡터의 코사인 거리가 가까운 순 (SQL 벡터 검색)
    @traced("vector_search", as_type="retriever")
    def search_by_vector(self, query_vector: list[float], game_ids: list[str], limit: int) -> list[dict]:
        rows = self.session.select_list("game_repository.select_games_by_vector", {
            "query_vector_json": json.dumps(query_vector),
            "game_ids": list(game_ids),
            "limit_count": limit,
        })
        return [{"id": row["game_id"], "text": row["search_text"], "vector_distance": row["distance"]}
                for row in rows]
