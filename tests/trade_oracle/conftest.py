"""pytest가 자동으로 읽는 무역 테스트 공통 설정과 재사용 Fixture를 제공한다.

테스트 중 OpenAI 실제 전송은 막고 Langfuse 전송은 끈다. Oracle 임베딩 Fixture는
실제 DB에서 읽기 전용으로 가져오며, 테스트별 모의 응답이 필요한 경우에만 명시적으로 요청한다.
"""

import os                                                                                                    # 테스트 실행 환경의 tracing 설정을 제어한다
import socket                                                                                               # 외부 네트워크 연결 시도를 차단하고 탐지
import sys                                                                                                   # Oracle 접속 헬퍼가 있는 경로를 Fixture에서 등록한다
from pathlib import Path                                                                                     # 저장소 기준 경로 계산에 사용한다

import httpx                                                                                                 # OpenAI SDK의 동기 HTTP 전송 계층을 보호한다
import httpx2                                                                                                # OpenAI SDK의 현재 HTTP 전송 계층을 보호한다
import pytest                                                                                                # Fixture 선언과 테스트 건너뛰기 기능을 제공한다

from mlflow_report import pytest_runtest_logreport, pytest_sessionfinish                                     # noqa: F401  시험 결과를 MLflow 에 남기는 pytest 훅

os.environ.setdefault("LANGFUSE_TRACING_ENABLED", "false")                                                   # 사용자 환경 설정은 보존하면서 테스트 전송만 기본 비활성화
# 시험 결과는 모두 Run 으로 남기고(mlflow_report), 단계별 기록(Trace)은 실제 모델 시험(TRADE_LIVE_LLM)만 남김
os.environ["TRADE_MLFLOW_ENABLED"] = "true" if os.environ.get("TRADE_LIVE_LLM") in ("local", "openai") else "false"
os.environ["MLFLOW_EXPERIMENT_NAME"] = "trade-graphrag-test"
os.environ["TRADE_CANDIDATE_TREE"] = "0"                                                                     # 트리 상담이 기본이지만, 기존 질문 칸 흐름의 시험이 그대로 돌게 끔 (트리 시험은 스스로 켬)


# ==============================================================
# 지정한 HTTP 라이브러리에서 OpenAI 실제 요청을 차단
# ==============================================================
def block_openai(library) -> None:
    # 입력: httpx 또는 httpx2 모듈
    # 반환: 없음; 원래 전송 메서드를 차단 검사 래퍼로 교체
    send = library.HTTPTransport.handle_request                                                              # OpenAI가 아닌 요청은 기존 전송으로 넘길 원본 메서드

    # ==============================================================
    # OpenAI 호스트면 실패시키고, 다른 호스트면 기존 전송을 유지
    # ==============================================================
    def blocked(transport, request):
        if request.url.host == "api.openai.com":                                                             # 호스트 이름으로 유료 모델 API 전송 여부를 구분
            raise RuntimeError("테스트에서 유료 OpenAI 요청을 차단했습니다.")                                                # 실제 외부 호출 대신 테스트를 즉시 실패시킴
        return send(transport, request)                                                                      # 허용된 호스트만 원래 네트워크 동작 수행

    library.HTTPTransport.handle_request = blocked                                                           # 해당 라이브러리의 실제 전송 진입점에 차단 규칙 적용


# 두 SDK 전송 모듈을 모두 보호해 동기·비동기 OpenAI 호출이 실제 네트워크로 나가지 않게 한다.
if os.environ.get("TRADE_LIVE_LLM") not in ("local", "openai"):                                             # 실제 모델 시험을 켠 실행은 막지 않음

    for library in (httpx, httpx2):
        block_openai(library)                                                                                    # 기존 전송 구현에 같은 도메인 차단 규칙 설치


# ==============================================================
# 외부 접속 시험(TRADE_TCA_INTEGRATION·TRADE_NEO4J_INTEGRATION·TRADE_ORACLE_INTEGRATION=1)을 명시하지 않으면
# 루프백이 아닌 모든 소켓 연결(Oracle·Neo4j·OpenAI·Langfuse 포함)을 막고, 시도 자체를 시험 실패로 알리는 Fixture
# 환경변수를 비우는 것만으로는 접속 경로를 보장할 수 없어 연결 시도 지점에서 직접 차단한다. 접속 정보는 출력하지 않는다.
# ==============================================================
INTEGRATION_FLAGS = ("TRADE_TCA_INTEGRATION", "TRADE_NEO4J_INTEGRATION", "TRADE_ORACLE_INTEGRATION")                # 실제 외부 접속을 허용하는 명시적 승인 표식
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")                                                           # 같은 PC 안의 연결은 허용


# ==============================================================
# simple·simple_graph 의 규정 단계(TRADE_RULE_NAVIGATION, 기본 켬)는 기존 시험에서 끈다
# 기존 시험은 기준 모델의 Agent 경로(planner → retrieval_agent → …)를 확인하므로 규정 단계 전용 시험 파일에서만 켠다.
# ==============================================================
@pytest.fixture(autouse=True)
def baseline_classification_path(request, monkeypatch):
    if not request.node.module.__name__.endswith("test_trade_rule_navigation"):                              # 규정 단계 시험 파일만 사용자 환경값을 그대로 둔다
        monkeypatch.setenv("TRADE_RULE_NAVIGATION", "0")                                                     # 나머지 시험은 기준 모델 경로로 실행


@pytest.fixture(autouse=True)
def block_external_connections(monkeypatch):
    attempts: list[str] = []                                                                                 # 막은 연결 시도(포트 번호만 기록)

    if os.environ.get("TRADE_LIVE_LLM") in ("local", "openai") or any(os.environ.get(flag) == "1" for flag in INTEGRATION_FLAGS):                                       # 외부 접속 시험을 명시한 실행은 그대로 둔다
        yield attempts
        return
    real_connect = socket.socket.connect                                                                     # 허용할 루프백 연결에 쓸 원래 함수
    real_connect_ex = socket.socket.connect_ex

    def is_external(address: object) -> bool:
        return isinstance(address, tuple) and str(address[0]) not in LOOPBACK_HOSTS                          # 튜플 주소의 호스트가 루프백이 아니면 외부

    def guarded_connect(self, address):
        if is_external(address):
            attempts.append(str(address[1]))                                                                 # 호스트 대신 포트만 남겨 접속 정보를 노출하지 않는다
            raise RuntimeError(f"테스트에서 외부 네트워크 연결을 차단했습니다 (포트 {address[1]}).")
        return real_connect(self, address)

    def guarded_connect_ex(self, address):
        if is_external(address):
            attempts.append(str(address[1]))
            return 1                                                                                         # connect_ex 는 예외 대신 오류 코드를 돌려주는 규약
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    yield attempts
    assert not attempts, f"외부 연결 시도가 있었습니다(포트 {attempts}). 외부 접속 시험은 TRADE_TCA_INTEGRATION=1 등으로 명시하세요."


# ==============================================================
# DB 설정이 없는 PC 의 화면을 시험함. 빈 값으로 두면 .env 가 다시 채우지 않아 접속을 시도하지 않음
# ==============================================================
@pytest.fixture
def without_db(monkeypatch):
    for name in ("ORACLE_USER", "ORACLE_PASSWORD", "ORACLE_DSN", "ORACLE_WALLET_LOCATION", "ORACLE_WALLET_PASSWORD"):
        monkeypatch.setenv(name, "")

    for name in ("URI", "USERNAME", "PASSWORD", "DATABASE"):
        monkeypatch.setenv(f"NEO4J_{name}", "")
        monkeypatch.setenv(f"TRADE_NEO4J_{name}", "")


# ==============================================================
# 세션 동안 한 번만 실제 Oracle에서 읽기 전용 임베딩 벡터를 조회하는 Fixture
# ==============================================================
@pytest.fixture(scope="session")
def stored_vector() -> list[float]:
    """모의 LLM이 임베딩 응답으로 돌려줄 실제 저장 벡터 한 건을 읽기 전용으로 가져온다.

    세션 범위 Fixture이므로 pytest 세션 동안 한 번만 Oracle에서 조회한다. DB에 접근하는 테스트가
    이 Fixture를 요청할 때에만 연결되며, 임베딩 생성이나 저장은 하지 않는다.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "database" / "oracle" / "tools"))           # 공통 접속 도구를 Python 검색 경로에 등록
    from oracle_connect import connect_app                                                                   # ACADEMY_USER Oracle 연결 함수를 저장소 Fixture에 등록

    # 연결 컨텍스트를 벗어나면 세션을 닫고, 조회 트랜잭션은 읽기 전용으로 고정한다.
    with connect_app() as connection:                                                                        # Fixture를 실제 요청한 테스트에만 읽기 전용 DB 연결을 열고 종료 시 닫음
        cursor = connection.cursor()                                                                         # Oracle SQL 실행과 조회 결과 수신을 위한 커서
        cursor.execute("SET TRANSACTION READ ONLY")                                                          # 이후 조회가 변경 트랜잭션으로 동작하지 않게 고정
        cursor.execute("SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK "
                       "WHERE EMBEDDING IS NOT NULL ORDER BY DOC_ID, SEM_CHUNK_NO FETCH FIRST 1 ROWS ONLY")  # 저장된 비어 있지 않은 벡터 한 건만 읽고 새 벡터는 만들지 않음
        return list(cursor.fetchone()[0])                                                                    # Oracle 벡터 객체를 모의 응답에서 쓰는 Python 실수 목록으로 변환


# ==============================================================
# 요청한 테스트에만 MockLLM을 monkeypatch로 설치하는 함수 범위 Fixture
# ==============================================================
@pytest.fixture
def mock_llm(stored_vector, monkeypatch):
    """요청한 테스트에만 모의 응답기를 설치하고 Fixture 종료 때 monkeypatch가 패치를 되돌린다."""
    from simple_project_mocks import MockLLM                                                                 # Project 통합 시험에서 OpenAI와 Guardrails 경계를 대체할 공통 모의 객체
    from trade_compliance_assistant.simple_project.controller import trade_controller     # 공유 자원 캐시를 시험마다 비우기 위한 Controller 모듈

    trade_controller.close_shared_resources()                                                                # 앞선 시험의 모의 클라이언트가 공유 자원에 남지 않도록 기존 자원을 닫고 캐시를 비움
    mock = MockLLM(stored_vector)                                                                            # 기존 임베딩 한 건을 모의 SDK 응답에 제공
    mock.install(monkeypatch)                                                                                # OpenAI 전송과 Guardrails 판정 지점을 테스트 객체에 연결
    yield mock                                                                                              # 호출·프롬프트·응답 이력을 테스트가 검사할 수 있게 반환
    trade_controller.close_shared_resources()                                                                # 이 시험의 모의 클라이언트가 다음 시험에 남지 않도록 자원을 닫고 캐시를 비움
