"""평가 실행에서 임베딩이 아닌 OpenAI 호출을 막고, 모델 호출 수·토큰·오류를 셉니다.

install() 은 이 프로세스의 HTTP 전송(httpx, httpx2, aiohttp)만 감쌉니다. 서비스 코드와 설정은 바꾸지 않습니다.
허용: 혜미 GPU 서버(HYEMI_BASE_URL)의 모든 요청, 그 밖의 곳은 모델 생성 요청이 아닌 것과 OpenAI 임베딩.
"""

import json                                                            # 요청·응답 본문
import os                                                              # 서버 주소
import threading                                                       # 동시 실행의 계수 보호
from urllib.parse import urlsplit                                      # 주소의 호스트

GENERATIVE = ("/chat/completions", "/responses", "/completions")       # 모델 생성 요청 경로
STATS: dict = {"models": {}, "blocked": [], "errors": [], "retried": 0}
LOCK = threading.Lock()


class ForbiddenCall(BaseException):
    """except Exception 에 잡혀 조용히 넘어가지 않도록 BaseException 을 물려받습니다."""


# ==============================================================
# 허용하지 않는 호출이면 중단. 반환: 혜미 GPU 서버 요청인지
# ==============================================================
def check(url: str) -> bool:
    parts = urlsplit(url)
    local: bool = parts.netloc == urlsplit(os.environ["HYEMI_BASE_URL"]).netloc
    path: str = parts.path.rstrip("/")
    openai: bool = "openai" in (parts.hostname or "")

    if not local and ((openai and not path.endswith("/embeddings")) or path.endswith(GENERATIVE)):
        with LOCK:
            STATS["blocked"].append(path)
        raise ForbiddenCall(f"임베딩이 아닌 외부 모델 호출을 막았어요: {path}")
    return local


# ==============================================================
# 끝난 요청의 모델별 호출 수와 토큰. 서버가 바쁜 응답(429·503)은 SDK 가 다시 보내므로 오류와 따로 셈
# ==============================================================
def count(local: bool, url: str, sent: bytes, status: int, received: bytes) -> None:
    path: str = urlsplit(url).path.rstrip("/")

    if not path.endswith((*GENERATIVE, "/embeddings")):
        return
    with LOCK:
        if status in (429, 503):
            STATS["retried"] += 1
        elif status >= 400:
            STATS["errors"].append(f"HTTP {status} {path}")
        else:
            body, reply = json.loads(sent or b"{}"), json.loads(received or b"{}")
            usage: dict = reply.get("usage") or {}
            name: str = f"{'gemma' if local else 'openai'}|{body.get('model')}|{path.rsplit('/', 1)[-1]}"
            row: dict = STATS["models"].setdefault(name, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
            row["calls"] += 1
            row["input_tokens"] += usage.get("prompt_tokens") or usage.get("total_tokens") or 0
            row["output_tokens"] += usage.get("completion_tokens") or 0


def failed(local: bool, url: str, error: Exception) -> None:
    with LOCK:
        STATS["errors"].append(f"{type(error).__name__} {'gemma' if local else 'external'} {urlsplit(url).path}")


# ==============================================================
# httpx 계열의 동기·비동기 send 를 감쌈
# ==============================================================
def wrap_httpx(module) -> None:
    send, send_async = module.Client.send, module.AsyncClient.send

    def guarded(self, request, *args, **kwargs):
        url: str = str(request.url)
        local: bool = check(url)

        try:
            response = send(self, request, *args, **kwargs)
        except Exception as error:
            failed(local, url, error)
            raise
        if not kwargs.get("stream") or urlsplit(url).path.endswith((*GENERATIVE, "/embeddings")):
            response.read()
            count(local, url, request.content, response.status_code, response.content)
        return response

    async def guarded_async(self, request, *args, **kwargs):
        url: str = str(request.url)
        local: bool = check(url)

        try:
            response = await send_async(self, request, *args, **kwargs)
        except Exception as error:
            failed(local, url, error)
            raise
        if not kwargs.get("stream") or urlsplit(url).path.endswith((*GENERATIVE, "/embeddings")):
            await response.aread()
            count(local, url, request.content, response.status_code, response.content)
        return response

    module.Client.send, module.AsyncClient.send = guarded, guarded_async


def install() -> None:
    import aiohttp
    import httpx
    import httpx2

    wrap_httpx(httpx)
    wrap_httpx(httpx2)
    request = aiohttp.ClientSession._request

    async def guarded(self, method, url, *args, **kwargs):             # aiohttp 는 차단만 확인
        check(str(url))
        return await request(self, method, url, *args, **kwargs)

    aiohttp.ClientSession._request = guarded
