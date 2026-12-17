"""그래프 Repository: 고정 Cypher 를 읽기 전용 트랜잭션으로 실행합니다.

실행한 Cypher 와 파라미터는 logs/trade_compliance_assistant/simple_graph/cypher.log 에 REQUEST_ID 와 함께 남습니다.
"""

import os                                                                                                          # 공통 또는 무역 전용 Neo4j 설정을 환경 변수에서 읽음
from pathlib import Path                                                                                           # Repository와 같은 폴더의 Cypher Mapper 탐색 위치 계산
from time import perf_counter                                                                                      # 읽기 트랜잭션 실행과 결과 수집 시간 측정

from neo4j import READ_ACCESS, Driver, GraphDatabase                                                               # Python 드라이버 진입점과 읽기 접근 모드

from common.neo4j_connection import driver_arguments                                                               # URI 옵션을 드라이버가 받는 연결 인자로 정규화
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result                           # Mapper 래퍼와 Cypher 재현 로그·결과 로그
from common.query_log_config import attach_cypher_file_handler, load_project_environment                           # 프로젝트 환경 로드와 요청별 Cypher 파일 핸들러 설정
from common.query_logger import QueryLogger                                                                        # 로그에 출력할 때 가릴 민감 파라미터 키 목록

from ..config import CYPHER_LOG_PATH, NEO4J_KEYS, NEO4J_TIMEOUT                                                    # Cypher 로그 위치와 접속 설정 키·대기 제한


# ==============================================================
# 접속 설정: 무역 전용 값(TRADE_NEO4J_*)을 하나라도 지정하면 넷 다 전용 값이어야 한다
# 전용 접속 정보 또는 기본 접속 정보 중 한 세트를 골라 누락을 검사
# ==============================================================
def neo4j_settings() -> dict[str, str]:
    load_project_environment()                                                                                     # 저장소 루트와 공통 설정에 정의된 환경 변수를 먼저 읽음
    trade = any((os.getenv(f"TRADE_NEO4J_{key}") or "").strip() for key in NEO4J_KEYS)                             # 전용 값이 하나라도 있으면 전용 세트 전체를 사용
    prefix = "TRADE_NEO4J_" if trade else "NEO4J_"                                                                 # 전용 설정 여부에 따라 이후 조회할 환경 변수 접두어 선택
    settings = {key: (os.getenv(prefix + key) or "").strip() for key in NEO4J_KEYS}                                # 선택한 접두어의 값을 필요한 설정 키별로 수집
    missing = [prefix + key for key, value in settings.items() if not value]                                       # 값이 비어 있는 환경 변수의 이름만 모음

    if missing:                                                                                                    # 공유 DB 를 암묵적으로 고르지 않는다
        raise ValueError("Neo4j 설정이 필요합니다: " + ", ".join(missing))                                                 # 비어 있는 설정 키를 한 번에 알려 접속 전 구성 오류를 드러냄
    return settings                                                                                                # 이후 Driver 생성에 필요한 네 접속 값을 전달


# ==============================================================
# 접속 설정을 Neo4j 연결 풀의 Driver와 대상 DB 이름으로 변환
# Driver는 연결을 관리하는 장수명 객체이며, 실제 작업은 select에서 Session을 열 때 수행한다.
# 반환값은 Repository가 이번 질문에서 공유하고 마지막에 닫을 Driver와 Database 이름이다.
# ==============================================================
def create_driver() -> tuple[Driver, str]:
    """반환: (드라이버, 데이터베이스 이름). 장애 때 오래 기다리지 않게 대기 시간을 제한한다."""
    settings = neo4j_settings()                                                                                    # 전용 또는 공통 접속 설정을 검증한 뒤 읽음
    uri, options = driver_arguments(settings["URI"])                                                               # 드라이버가 받는 URI와 추가 옵션을 튜플에서 분리
    driver = GraphDatabase.driver(uri, auth=(settings["USERNAME"], settings["PASSWORD"]),                          # 연결 풀을 한 번 생성하고 Neo4j 인증·시간 제한·선택 옵션을 전달
                                  notifications_min_severity="OFF", connection_timeout=NEO4J_TIMEOUT,
                                  connection_acquisition_timeout=NEO4J_TIMEOUT,
                                  max_transaction_retry_time=NEO4J_TIMEOUT, **options)                             # 연결 관련 선택 옵션을 키워드 인자로 펼쳐 전달
    return driver, settings["DATABASE"]                                                                            # Driver와 질의 대상 DB를 분리해 보관 가능하게 함


# ==============================================================
# 질문 하나에서 사용하는 Neo4j Driver와 고정 Cypher Mapper를 관리
# Graph Agent에 배정되지 않으면 이 Repository 객체만 생기고 Driver는 열리지 않는다.
# Mapper의 조회 결과는 Graph 검색 Service에 행 목록으로 전달한다.
# ==============================================================
class TradeGraphRepository:
    """객체 하나가 요청 하나의 Neo4j 드라이버를 가진다. 처음 조회할 때 만들고 close() 로 닫는다."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
    # ==============================================================
    _session: Neo4jDbSession | None                                                                                # 첫 Graph 조회에서 만든 Mapper와 요청 단위 Driver를 보관하는 래퍼

    # ==============================================================
    # 세션 래퍼가 아직 만들어지지 않은 상태로 Repository를 초기화
    # ==============================================================
    def __init__(self) -> None:
        self._session: Neo4jDbSession | None = None                                                                # 아직 Driver와 Mapper를 준비하지 않은 값

    # ==============================================================
    # 첫 Cypher 조회 시 Driver·DB·Mapper를 준비하고 같은 질문에서 재사용
    # @property로 조회 메서드에서 접속 초기화 세부를 감춘다.
    # Mapper 생성 실패 시 이미 만든 Driver를 닫고 예외를 다시 전달한다.
    # region 첫 Cypher 조회 시 Driver·DB·Mapper를 준비하고 같은 질문에서 재사용
    # 여기서 보관하는 Neo4jDbSession은 Common의 Mapper 래퍼다. 드라이버 SDK의 Session은 select마다 따로 연다.
    # endregion
    # ==============================================================
    @property
    def session(self) -> Neo4jDbSession:

        if self._session is None:                                                                                  # 요청 안에서 아직 최초 Graph 조회가 일어나지 않은 경우에만 초기화
            attach_cypher_file_handler(CYPHER_LOG_PATH)                                                            # 첫 접속 전에 SQL과 별도 파일로 Cypher 추적 연결
            driver, database = create_driver()                                                                     # 질문이 실제 탐색할 때 최초로 Driver와 대상 DB를 얻음

            try:                                                                                                   # Mapper 래퍼 초기화 실패 시 Driver 자원까지 정리할 수 있게 보호
                self._session = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=driver,         # 현재 폴더의 Cypher Mapper와 이미 만든 Driver를 래퍼에 전달
                                               database=database, cypher_log_mode="none",
                                               sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS)
            except Exception:                                                                                      # 래퍼 생성 중 오류가 나도 연결 풀은 남기지 않음
                driver.close()                                                                                     # Mapper 등록에서 실패해도 새 Driver를 남겨 두지 않음
                raise                                                                                              # 원래 초기화 예외를 호출자에게 그대로 다시 전달
        return self._session                                                                                       # 첫 조회에서 만든 요청 단위 래퍼를 반환

    # ==============================================================
    # 질문 종료 시 이 Repository가 소유한 Driver를 닫고 래퍼 참조를 해제
    # ==============================================================
    def close(self) -> None:

        if self._session is not None:                                                                              # Driver가 실제 생성된 경우에만 닫기 수행
            self._session.driver.close()                                                                           # 질문에서 사용한 연결 풀을 종료
            self._session = None                                                                                   # 닫힌 연결을 다시 사용하지 않도록 멤버 참조 해제

    # Mapper 문장 하나를 읽기 전용 트랜잭션으로 실행

    # ==============================================================
    # Mapper 문장 ID와 값 바인딩으로 고정 Cypher 하나를 읽기 트랜잭션에서 실행
    # 입력은 reclassification 같은 문장 이름과 entries·sources·limit 등의 파라미터 dict다.
    # 반환은 노드 객체가 아닌 Cypher RETURN의 별칭으로 구성된 레코드 dict 목록이다.
    # region Mapper 문장 ID와 값 바인딩으로 고정 Cypher 하나를 읽기 트랜잭션에서 실행
    # 파일명 trade_graph_repository가 namespace이고 파일의 // name: 선언이 문장 이름이다.
    # 파라미터는 $entries 같은 자리로 드라이버에 전달한다. 질문 값은 Cypher 문자열에 붙이지 않는다.
    # endregion
    # ==============================================================
    def select(self, name: str, parameters: dict) -> list[dict]:
        session = self.session                                                                                     # 첫 select라면 Driver·Mapper를 준비하고 아니면 기존 래퍼 재사용
        statement_id = f"trade_graph_repository.{name}"                                                            # 파일 namespace와 개별 문장 이름을 결합
        query = session.mappers[statement_id]                                                                      # Common이 로드한 고정 Cypher 문자열을 ID로 조회
        log_cypher_replay(session.query_logger, statement_id, query, parameters)                                   # 요청 로그를 대조할 수 있도록 문장과 파라미터를 기록
        started = perf_counter()                                                                                   # Cypher 실행과 결과 수집에 걸린 시간을 측정하기 시작

        # --------------------------------------------------------------
        # Driver는 질문 동안 공유하지만 Session과 그 안의 읽기 트랜잭션은 문장 실행 범위에 한정한다.
        # execute_read가 트랜잭션 객체를 콜백에 전달한다. tx.run은 Cypher와 값 dict를 따로 받는다.
        # RETURN 별칭으로 이름 붙인 행을 콜백 안에서 전부 읽어 결과 커서의 수명과 분리한다.
        # region Driver는 질문 동안 공유하지만 Session과 그 안의 읽기 트랜잭션은 문장 실행 범위에 한정한다.
        # 트랜잭션·접속 오류는 상위 Graph 검색 Service가 처리한다.
        # endregion
        # --------------------------------------------------------------
        with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:  # 읽기 모드의 SDK Session을 열고 블록 종료 시 반환
            rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, parameters)])   # 콜백 안에서 모든 레코드를 dict로 읽어 트랜잭션 종료 뒤에도 사용
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)                              # 문장 ID에 결과 수와 밀리초 단위 경과 시간을 남김
        return rows                                                                                                # 커서 생명주기와 분리된 일반 딕셔너리 행 목록을 전달
