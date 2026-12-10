"""Neo4j 에서 무역 데이터의 관계를 읽는 Repository. Cypher 는 trade_graph_repository.cypher 에 있습니다.

접속 설정: TRADE_NEO4J_URI·USERNAME·PASSWORD·DATABASE. 하나도 없으면 저장소 공통 NEO4J_* 를 씁니다.

이 파일은 그래프 두 패키지에서 내용이 같다.
"""

import os
from pathlib import Path
from time import perf_counter

from neo4j import READ_ACCESS, GraphDatabase

from common.neo4j_connection import driver_arguments                   # TLS 인증서 검증을 유지하는 접속 설정
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result
from common.query_log_config import attach_cypher_file_handler, load_project_environment
from common.query_logger import QueryLogger

from .config import CYPHER_LOG_PATH, NEO4J_KEYS

NOT_LOADED = "그래프에 무역 데이터가 적재되어 있지 않아 관계 탐색을 하지 못했습니다."


def neo4j_settings() -> dict[str, str]:
    """{"URI", "USERNAME", "PASSWORD", "DATABASE"}. 무역 전용 값을 하나라도 지정하면 넷 다 전용 값이어야 한다."""
    load_project_environment()
    trade = any((os.getenv(f"TRADE_NEO4J_{key}") or "").strip() for key in NEO4J_KEYS)
    prefix = "TRADE_NEO4J_" if trade else "NEO4J_"
    settings = {key: (os.getenv(prefix + key) or "").strip() for key in NEO4J_KEYS}
    missing = [prefix + key for key, value in settings.items() if not value]

    if missing:                                                        # 공유 DB 를 암묵적으로 고르지 않는다
        raise ValueError("Neo4j 설정이 필요합니다: " + ", ".join(missing))
    return settings


def create_driver():
    """반환: (드라이버, 데이터베이스 이름)"""
    settings = neo4j_settings()
    uri, options = driver_arguments(settings["URI"])
    driver = GraphDatabase.driver(uri, auth=(settings["USERNAME"], settings["PASSWORD"]),
                                  notifications_min_severity="OFF", **options)   # 적재 전의 "라벨 없음" 경고 끄기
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
                self._session = Neo4jDbSession(
                    mapper_root=Path(__file__).resolve().parent, driver=driver, database=database,
                    cypher_log_mode="none", sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS)
            except Exception:
                driver.close()
                raise
        return self._session

    def close(self) -> None:

        if self._session is not None:
            self._session.driver.close()
            self._session = None

    # Mapper 문장 하나를 읽기 전용 트랜잭션으로 실행
    def select(self, name: str, parameters: dict | None = None) -> list[dict]:
        session = self.session
        statement_id = f"trade_graph_repository.{name}"
        query, parameters = session.mappers[statement_id], parameters or {}
        log_cypher_replay(session.query_logger, statement_id, query, parameters)
        started = perf_counter()

        with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:
            rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, parameters)])
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)
        return rows

    def is_loaded(self) -> bool:
        return self.select("select_loaded_count")[0]["HS_NODES"] > 0

    def hierarchy_paths(self, hs_keys: list[str], child_limit: int) -> list[dict]:
        return self.select("select_hierarchy_paths", {"HS_KEYS": hs_keys, "LIMIT_COUNT": child_limit})

    def agreement_paths(self, hs_keys: list[str], country_keys: list[str], agreement_keys: list[str],
                        limit: int) -> list[dict]:
        return self.select("select_agreement_paths", {"HS_KEYS": hs_keys, "COUNTRY_KEYS": country_keys,
                                                      "AGREEMENT_KEYS": agreement_keys, "LIMIT_COUNT": limit})

    def related_cases(self, hs_keys: list[str], case_keys: list[str], limit: int) -> list[dict]:
        return self.select("select_related_cases", {"HS_KEYS": hs_keys, "CASE_KEYS": case_keys, "LIMIT_COUNT": limit})

    def control_paths(self, hs_keys: list[str], limit: int) -> list[dict]:
        return self.select("select_control_paths", {"HS_KEYS": hs_keys, "LIMIT_COUNT": limit})

    def country_paths(self, country_keys: list[str]) -> list[dict]:
        return self.select("select_country_paths", {"COUNTRY_KEYS": country_keys})
