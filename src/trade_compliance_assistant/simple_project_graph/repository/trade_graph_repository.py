"""그래프 Repository: 고정 Cypher 를 읽기 전용 트랜잭션으로 실행합니다.

실행한 Cypher 와 파라미터는 logs/trade_compliance_assistant/simple_project_graph/cypher.log 에 REQUEST_ID 와 함께 남습니다.
"""

import os                                                                                                           # 접속 값이 구성된 환경변수 묶음을 확인
from pathlib import Path                                                                                            # Repository와 같은 폴더의 Cypher Mapper 경로 계산
from time import perf_counter                                                                                       # 그래프 조회·결과 읽기의 경과 시간을 측정

from neo4j import READ_ACCESS, Driver, GraphDatabase                                                                # 공식 Driver 생성과 읽기 접근 모드 지정

from common.neo4j_connection import driver_arguments                                                                # URI 해석과 Driver 연결 옵션 도출
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result                            # Mapper 로딩·Cypher 재현 로그·조회 건수 로그
from common.query_log_config import attach_cypher_file_handler, load_project_environment                            # 접속 환경 로딩과 요청 Cypher 로그 파일 연결
from common.query_logger import QueryLogger                                                                         # 바인드 로그의 민감 키 목록

from ..config import CYPHER_LOG_PATH, NEO4J_KEYS, NEO4J_TIMEOUT                                                     # Cypher 로그 경로, 접속 설정 키와 Driver 제한 시간
from ..tracing import get_client, traced                                                                            # 조회 메타데이터를 현재 Langfuse 관측에 연결


# ==============================================================
# 접속 설정: 무역 전용 값(TRADE_NEO4J_*)을 하나라도 지정하면 넷 다 전용 값이어야 한다
# 무역 전용 접속 설정과 공통 설정 중 한 묶음을 선택
# 전용 키가 하나라도 있으면 네 항목 모두 전용 값이어야 한다. 누락 시 값 대신 필요한 환경변수 이름만 알린다.
# ==============================================================
def neo4j_settings() -> dict[str, str]:
    load_project_environment()                                                                                      # 저장소 루트의 환경 파일을 읽어 다음 환경변수 조회를 준비
    trade = any((os.getenv(f"TRADE_NEO4J_{key}") or "").strip() for key in NEO4J_KEYS)                              # 전용 네 설정 중 값이 하나라도 있으면 전용 구성으로 선택
    prefix = "TRADE_NEO4J_" if trade else "NEO4J_"                                                                  # 전용 구성이 시작됐으면 공통 키와 섞지 않도록 접두사 고정
    settings = {key: (os.getenv(prefix + key) or "").strip() for key in NEO4J_KEYS}                                 # 선택한 한 묶음에서 URI·계정·비밀번호·DB 이름을 읽음
    missing = [prefix + key for key, value in settings.items() if not value]                                        # 누락된 키의 이름만 모아 오류 메시지에 사용

    if missing:                                                                                                     # 공유 DB 를 암묵적으로 고르지 않는다
        raise ValueError("Neo4j 설정이 필요합니다: " + ", ".join(missing))                                                  # 비밀번호 값은 숨기고 누락된 환경변수 이름만 오류로 반환
    return settings                                                                                                 # Driver 생성에 필요한 네 항목만 반환


# ==============================================================
# 설정에서 Neo4j Driver와 명시적으로 사용할 DB 이름을 조립
# Driver는 연결 풀과 트랜잭션 실행 설정을 관리하고 Session은 개별 조회를 수행한다.
# ==============================================================
def create_driver() -> tuple[Driver, str]:
    """반환: (드라이버, 데이터베이스 이름). 장애 때 오래 기다리지 않게 대기 시간을 제한한다."""
    settings = neo4j_settings()                                                                                     # 전용 또는 공통 환경변수를 모두 검증한 설정 사전
    uri, options = driver_arguments(settings["URI"])                                                                # URI와 별도 연결 옵션 dict를 튜플 언패킹
    driver = GraphDatabase.driver(uri, auth=(settings["USERNAME"], settings["PASSWORD"]),                           # 인증 정보는 Neo4j Driver에 직접 전달하고 로컬 로그에는 값 자체를 쓰지 않음
                                  notifications_min_severity="OFF", connection_timeout=NEO4J_TIMEOUT,
                                  connection_acquisition_timeout=NEO4J_TIMEOUT,
                                  max_transaction_retry_time=NEO4J_TIMEOUT, **options)                              # **는 URI에서 분리한 추가 연결 옵션을 키워드 인자로 전달
    return driver, settings["DATABASE"]                                                                             # Driver와 DB 이름을 돌려주되 실제 읽기 트랜잭션은 select에서 엶


# ==============================================================
# 고정 Cypher Mapper를 읽어 Neo4j 조회를 수행하는 요청 단위 Repository
# 처음 조회할 때 Driver와 Common 래퍼를 만들고 개별 조회의 Session은 with 블록에서 닫는다.
# ==============================================================
class TradeGraphRepository:
    """객체 하나가 요청 하나의 Neo4j 드라이버를 가진다. 처음 조회할 때 만들고 close() 로 닫는다."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    _session: Neo4jDbSession | None                                                                                 # 요청에서 재사용하는 Driver·Mapper 래퍼. 첫 조회 전과 close 후에는 None

    # ==============================================================
    # 요청에서 재사용할 Neo4jDbSession의 초기 상태를 설정
    # 처음에는 None이므로 그래프 검색 계획이 없는 요청에서 Driver를 만들지 않는다.
    # ==============================================================
    def __init__(self) -> None:
        self._session: Neo4jDbSession | None = None                                                                 # Driver·Mapper 래퍼는 최초 그래프 조회 시 지연 생성

    # ==============================================================
    # 아직 준비되지 않았으면 Driver와 Mapper를 가진 세션 래퍼를 생성
    # 이 래퍼는 Driver와 Mapper를 요청 동안 보존한다. select에서 여는 실제 Neo4j Session의 수명은 조회 한 번이다.
    # ==============================================================
    @property
    def session(self) -> Neo4jDbSession:

        if self._session is None:                                                                                   # 첫 접근에만 Mapper 등록과 Driver 생성을 실행
            attach_cypher_file_handler(CYPHER_LOG_PATH)                                                             # 이후 재현 가능한 Cypher 실행 기록을 요청 로그 파일에 연결
            driver, database = create_driver()                                                                      # 연결을 생성해 사용할 Neo4j DB 이름과 함께 받음

            try:
                self._session = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=driver,
                                               database=database, cypher_log_mode="none",
                                               sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS)               # Repository 폴더의 고정 Mapper와 민감 바인드 키를 Common 래퍼에 등록
            except Exception:                                                                                       # 래퍼 초기화 중 예외가 나도 이미 생성된 Driver는 정리
                driver.close()                                                                                      # Common 래퍼 생성 중 실패하면 먼저 만든 Driver를 닫음
                raise                                                                                               # 원래 예외를 보존해 Controller의 실패 처리가 수행되게 함
        return self._session                                                                                        # 이미 존재하면 같은 요청 래퍼를 그대로 재사용

    # ==============================================================
    # 요청 종료 시 재사용 Driver를 닫고 래퍼 참조를 지움
    # ==============================================================
    def close(self) -> None:

        if self._session is not None:
            self._session.driver.close()                                                                            # 요청에 재사용된 Driver 연결 풀을 종료
            self._session = None                                                                                    # 닫힌 객체를 다시 쓰지 않도록 초기 상태로 복귀

    # Mapper 문장 하나를 읽기 전용 트랜잭션으로 실행

    # ==============================================================
    # 문장 이름과 파라미터를 받아 읽기 트랜잭션을 실행하고 행 dict 목록을 반환
    # 문장 ID는 trade_graph_repository와 Mapper의 name 표기를 점으로 연결한다.
    # 인자는 tx.run의 parameters로 넘겨 정적 Cypher의 $entries·$limit 같은 바인드에 대응한다.
    # ==============================================================
    @traced("graph_query", as_type="retriever")                                                                     # Langfuse 에는 탐색 종류와 건수만 남는다
    def select(self, name: str, parameters: dict) -> list[dict]:
        get_client().update_current_span(metadata={"traversal": name})                                              # 현재 추적 Span에 고정 탐색 종류만 기록
        session = self.session                                                                                      # 지연 생성된 Driver·Mapper 래퍼를 요청에 사용

        # --------------------------------------------------------------
        # Cypher 실행과 추적
        # Mapper를 고르는 것은 코드에서 정한 탐색 이름이다.
        # 질문이나 모델의 문장이 Cypher가 되지 않는다. 선택된 경로의 시작 ID·원천 제한·행 상한을 파라미터로 전달한다.
        # region Cypher 실행과 추적
        # 로컬 Cypher 로그에는 재현용 문장과 바인드를 남기고 Langfuse 관측에는 탐색 종류·건수 같은 실행 정보가 들어간다.
        # endregion
        # --------------------------------------------------------------
        statement_id = f"trade_graph_repository.{name}"                                                             # Mapper Namespace와 메서드 이름을 결합한 문장 ID
        query = session.mappers[statement_id]                                                                       # 세션 래퍼를 구성할 때 로딩한 고정 문장을 ID로 조회
        log_cypher_replay(session.query_logger, statement_id, query, parameters)                                    # 로컬 재현 로그에 문장과 바인드를 요청 ID와 연결
        started = perf_counter()                                                                                    # DB 조회와 결과 소비의 경과 시간을 재기 시작

        with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:   # 지정 DB의 조회용 Session을 열고 결과를 소비한 뒤 블록에서 정리
            rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, parameters)])    # lambda는 읽기 트랜잭션에서 실행할 콜백이며 레코드는 세션이 열려 있을 때 dict로 변환
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)                               # Statement ID와 반환 행 수·경과 시간으로 실행 결과를 대조
        return rows                                                                                                 # Cypher 반환 레코드를 일반 dict 목록으로 반환
