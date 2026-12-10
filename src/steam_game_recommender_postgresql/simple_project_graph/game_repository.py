"""Neo4j 에서 게임·개념·관계를 읽는 Repository. Cypher 는 game_repository.cypher 에 있습니다."""

import os                                                                                     # NEO4J_DATABASE 확인
from pathlib import Path                                                                      # Cypher Mapper 폴더 위치
from time import perf_counter                                                                 # 쿼리 실행 시간 측정

from neo4j import READ_ACCESS                                                                 # 읽기 전용 세션 모드

from common.neo4j_connection import create_neo4j_driver                    # TLS 검증을 유지하는 드라이버 생성
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result  # Mapper 와 replay 로그
from common.query_log_config import attach_cypher_file_handler, load_project_environment  # 로그 파일, .env
from common.query_logger import QueryLogger                                # 비밀번호·키 마스킹 기본 목록

from .config import CYPHER_LOG_PATH, MULTIHOP_PATH_LIMIT                                      # 로그 위치, 경로 수
from .tracing import traced                                                                   # 검색 쿼리를 Langfuse Observation 으로 기록


# ==============================================================
# 게임 그래프 Repository
# 객체 하나가 요청 하나의 Neo4j 드라이버를 가진다. 처음 조회할 때 만들고 close() 로 닫는다.
# 모든 쿼리는 READ_ACCESS 세션의 execute_read 로 실행하며 값은 $NAME 바인드로 전달한다.
# 반환 게임 모양: {"id": 게임 ID, "text": 검색 본문, ...점수}
# ==============================================================
class GameRepository:

    def __init__(self) -> None:
        self._session: Neo4jDbSession | None = None                                           # 첫 조회 전에는 없음

    @property
    def session(self) -> Neo4jDbSession:

        if self._session is None:
            load_project_environment()
            database = (os.getenv("NEO4J_DATABASE") or "").strip()

            if not database:                                                                  # 공유 DB 를 암묵적으로 고르지 않는다
                raise ValueError("NEO4J_DATABASE 환경변수가 필요합니다.")
            attach_cypher_file_handler(CYPHER_LOG_PATH)
            driver = create_neo4j_driver()

            try:
                self._session = Neo4jDbSession(
                    mapper_root=Path(__file__).resolve().parent,                              # 이 폴더의 *.cypher 를 Mapper로 등록
                    driver=driver,
                    database=database,
                    cypher_log_mode="none",                                                   # 터미널에는 Cypher 를 출력하지 않고 파일에만 기록
                    sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS,
                )
            except Exception:
                driver.close()                                                                # Mapper 등록에 실패해도 드라이버를 남기지 않는다
                raise
        return self._session

    def close(self) -> None:

        if self._session is not None:
            self._session.driver.close()
            self._session = None

    # Mapper 문장 하나를 읽기 전용으로 실행해 레코드 목록을 반환
    def select_rows(self, name: str, parameters: dict) -> list[dict]:
        session = self.session
        statement_id = f"game_repository.{name}"
        query = session.mappers[statement_id]
        log_cypher_replay(session.query_logger, statement_id, query, parameters)
        started = perf_counter()

        with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:
            rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, parameters)])
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)
        return rows

    # 검색 대상 게임의 ID와 본문 (BM25 검색 재료)
    def load_games(self, game_ids: list[str]) -> list[dict]:
        rows = self.select_rows("select_games", {"GAME_IDS": game_ids})
        return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"]} for row in rows]

    # 서비스 검색 범위: 검색 본문이 있는 전체 게임
    def load_service_game_ids(self) -> list[str]:
        return [row["GAME_ID"] for row in self.select_rows("select_all_game_ids", {})]

    # 질문 벡터와 게임 본문 벡터의 코사인 거리가 가까운 순
    @traced("vector_search", as_type="retriever")
    def search_by_vector(self, query_vector: list[float], game_ids: list[str], limit: int) -> list[dict]:
        rows = self.select_rows("select_games_by_vector",
                                {"QUERY_VECTOR": query_vector, "GAME_IDS": game_ids, "LIMIT_COUNT": limit})
        return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"], "vector_distance": row["DISTANCE"]}
                for row in rows]

    # 질문과 가까운 개념 → 매핑 → 게임 관계를 따라 찾은 게임
    @traced("graph_concept_search", as_type="retriever")
    def search_by_concept(self, query_vector: list[float], game_ids: list[str], concept_limit: int,
                          limit: int) -> list[dict]:
        rows = self.select_rows("select_games_by_concept_vector", {
            "QUERY_VECTOR": query_vector, "GAME_IDS": game_ids, "CONCEPT_LIMIT": concept_limit, "LIMIT_COUNT": limit})
        return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"], "concept_distance": row["CONCEPT_DISTANCE"]}
                for row in rows]

    # 최종 게임의 개념 근거를 질문과 가까운 개념 순으로 게임당 per_game 개
    @traced("graph_evidence", as_type="retriever")
    def load_evidence(self, query_vector: list[float], game_ids: list[str], per_game: int) -> dict[str, list[dict]]:
        rows = self.select_rows("select_concept_evidence_by_games", {"QUERY_VECTOR": query_vector, "GAME_IDS": game_ids})
        evidence = {game_id: [] for game_id in game_ids}                                      # 근거가 없는 게임도 빈 목록

        for row in rows:

            if len(evidence[row["GAME_ID"]]) < per_game:
                evidence[row["GAME_ID"]].append({
                    "concept_id": row["GAME_CONCEPT_ID"], "concept_name": row["CONCEPT_NAME"],
                    "concept_type": row["CONCEPT_TYPE"], "evidence_source": row["EVIDENCE_SOURCE"],
                    "evidence_text": row["EVIDENCE_TEXT"], "concept_distance": row["DISTANCE"]})
        return evidence

    # 검색 범위의 게임 이름 (질문 속 기준 게임을 찾는 데 쓴다)
    def load_game_names(self, game_ids: list[str]) -> list[dict]:
        rows = self.select_rows("select_game_names", {"GAME_IDS": game_ids})
        return [{"id": row["GAME_ID"], "name": row["NAME"], "kor_name": row["KOR_NAME"]} for row in rows]

    # 기준 게임과 개념을 공유하는 다른 게임을 연결 경로와 함께 검색
    @traced("graph_multihop_search", as_type="retriever")
    def search_by_multihop(self, seed_ids: list[str], game_ids: list[str], limit: int) -> list[dict]:
        rows = self.select_rows("select_games_by_multihop", {
            "SEED_IDS": seed_ids, "GAME_IDS": game_ids, "PATH_LIMIT": MULTIHOP_PATH_LIMIT, "LIMIT_COUNT": limit})
        return [{"id": row["GAME_ID"], "text": row["SEARCH_TEXT"], "shared_concepts": row["SHARED"],
                 "paths": [{**path, "evidence": " ".join((path["evidence"] or "").split())[:400]} for path in row["PATHS"]]}
                for row in rows]
