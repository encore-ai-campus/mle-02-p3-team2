"""테스트 실행 중 의도하지 않은 유료 API 호출과 Langfuse 서버 전송을 막는다.

OpenAI 요청은 실제 네트워크 전송 단계에서 오류로 만든다 (가짜 응답을 만들지 않는다).
실제 API 를 쓰는 통합 테스트를 추가하면 STEAM_SIMPLE_PROJECT_API_INTEGRATION=1 로 켜고 실행한다.
"""

import os

import httpx
import httpx2

SWITCH = "STEAM_SIMPLE_PROJECT_API_INTEGRATION"


def block_openai(library) -> None:
    send = library.HTTPTransport.handle_request
    send_async = library.AsyncHTTPTransport.handle_async_request

    def check(request) -> None:
        if request.url.host == "api.openai.com":
            raise RuntimeError(f"테스트에서 유료 OpenAI 요청을 차단했습니다. 실제 호출은 {SWITCH}=1 로 실행합니다.")

    def blocked(transport, request):
        check(request)
        return send(transport, request)

    async def blocked_async(transport, request):
        check(request)
        return await send_async(transport, request)

    library.HTTPTransport.handle_request = blocked
    library.AsyncHTTPTransport.handle_async_request = blocked_async


if os.getenv(SWITCH) != "1":
    # .env 에 Langfuse 키가 있어도 테스트 실행 기록은 서버로 보내지 않는다. 하위 프로세스에도 전달된다.
    os.environ.setdefault("LANGFUSE_TRACING_ENABLED", "false")

    for library in (httpx, httpx2):                       # OpenAI SDK 는 httpx2, NeMo Guardrails 는 httpx 를 쓴다
        block_openai(library)
