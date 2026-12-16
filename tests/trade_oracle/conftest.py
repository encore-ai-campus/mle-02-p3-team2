"""무역 테스트 중 의도하지 않은 유료 API 호출과 Langfuse 전송을 막는다 (가짜 응답은 만들지 않는다)."""

import os
import sys
from pathlib import Path

import httpx
import httpx2
import pytest

os.environ.setdefault("LANGFUSE_TRACING_ENABLED", "false")       # .env 에 키가 있어도 테스트 기록은 보내지 않는다


def block_openai(library) -> None:
    send = library.HTTPTransport.handle_request

    def blocked(transport, request):

        if request.url.host == "api.openai.com":
            raise RuntimeError("테스트에서 유료 OpenAI 요청을 차단했습니다.")
        return send(transport, request)

    library.HTTPTransport.handle_request = blocked


for library in (httpx, httpx2):
    block_openai(library)


@pytest.fixture(scope="session")
def stored_vector() -> list[float]:
    """DB 에 저장돼 있는 청크 임베딩 하나 (읽기 전용)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "database" / "oracle" / "tools"))
    from oracle_connect import connect_app

    with connect_app() as connection:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK "
                       "WHERE EMBEDDING IS NOT NULL ORDER BY DOC_ID, SEM_CHUNK_NO FETCH FIRST 1 ROWS ONLY")
        return list(cursor.fetchone()[0])


@pytest.fixture
def mock_llm(stored_vector, monkeypatch):
    from simple_project_mocks import MockLLM

    mock = MockLLM(stored_vector)
    mock.install(monkeypatch)
    return mock
