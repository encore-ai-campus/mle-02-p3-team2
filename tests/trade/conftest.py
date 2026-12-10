"""무역 테스트 중 의도하지 않은 유료 API 호출과 Langfuse 전송을 막는다 (가짜 응답은 만들지 않는다)."""

import os

import httpx
import httpx2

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
