"""그래프 Repository: 고정 Cypher 를 읽기 전용 트랜잭션으로 실행합니다.

실행한 Cypher 와 파라미터는 logs/trade_compliance_assistant/simple_project_graph/cypher.log 에 REQUEST_ID 와 함께 남습니다.
"""

import os
from pathlib import Path
from time import perf_counter

from neo4j import READ_ACCESS, GraphDatabase

from common.neo4j_connection import driver_arguments
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result
from common.query_log_config import attach_cypher_file_handler, load_project_environment
from common.query_logger import QueryLogger

from .config import CYPHER_LOG_PATH, NEO4J_KEYS, NEO4J_TIMEOUT
from .tracing import get_client, traced


# ==============================================================
# 접속 설정: 무역 전용 값(TRADE_NEO4J_*)을 하나라도 지정하면 넷 다 전용 값이어야 한다
# ==============================================================
def neo4j_settings() -> dict[str, str]:
    load_project_environment()
    trade = any((os.getenv(f"TRADE_NEO4J_{key}") or "").strip() for key in NEO4J_KEYS)
    prefix = "TRADE_NEO4J_" if trade else "NEO4J_"
    settings = {key: (os.getenv(prefix + key) or "").strip() for key in NEO4J_KEYS}
    missing = [prefix + key for key, value in settings.items() if not value]

    if missing:                                                        # 공유 DB 를 암묵적으로 고르지 않는다
        raise ValueError("Neo4j 설정이 필요합니다: " + ", ".join(missing))
    return settings


def create_driver():
    """반환: (드라이버, 데이터베이스 이름). 장애 때 오래 기다리지 않게 대기 시간을 제한한다."""
    settings = neo4j_settings()
    uri, options = driver_arguments(settings["URI"])
    driver = GraphDatabase.driver(uri, auth=(settings["USERNAME"], settings["PASSWORD"]),
                                  notifications_min_severity="OFF", connection_timeout=NEO4J_TIMEOUT,
                                  connection_acquisition_timeout=NEO4J_TIMEOUT,
                                  max_transaction_retry_time=NEO4J_TIMEOUT, **options)
    return driver, settings["DATABASE"]


class TradeGraphRepository:
    """객체 하나가 요청 하나의 Neo4j 드라이버를 가진다. 처음 조회할 때 만들고 close() 로 닫는다."""

    def __init__(self) -> None:
        self._session: Neo4jDbSession | None = None

    @property
    def session(self) -> Neo4jDbSession:

        if self._session is None:
            attach_cypher_file_handler(CYPHER_LOG_PATH)
            driver, database = create_driver()

            try:
                self._session = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=driver,
                                               database=database, cypher_log_mode="none",
                                               sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS)
            except Exception:
                driver.close()
                raise
        return self._session

    def close(self) -> None:

        if self._session is not None:
            self._session.driver.close()
            self._session = None

    # Mapper 문장 하나를 읽기 전용 트랜잭션으로 실행
    @traced("graph_query", as_type="retriever")                         # Langfuse 에는 탐색 종류와 건수만 남는다
    def select(self, name: str, parameters: dict) -> list[dict]:
        get_client().update_current_span(metadata={"traversal": name})
        session = self.session
        statement_id = f"trade_graph_repository.{name}"
        query = session.mappers[statement_id]
        log_cypher_replay(session.query_logger, statement_id, query, parameters)
        started = perf_counter()

        with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:
            rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, parameters)])
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)
        return rows
