"""RAGAS 채점에 쓰는 로컬 LLM(개인 GPU 서버의 OpenAI 호환 API)을 만듭니다.

일괄 평가의 채점 LLM 은 환경변수 TRADE_JUDGE_LLM(local 기본, openai)으로 고릅니다. 서비스 답변 모델과 임베딩은 여기서 바꾸지 않습니다.
설정은 환경변수 HYEMI_API_KEY·HYEMI_BASE_URL·HYEMI_MODEL 이며 값은 출력하거나 기록하지 않습니다.
"""

import asyncio                                                                                                 # 다시 보내기 전 대기
import json                                                                                                    # 채점 응답에서 잘림 여부 확인
import os                                                                                                      # HYEMI_* 환경변수 읽기
from typing import Any                                                                                         # RAGAS LLM 객체 형식

import httpx2                                                                                                  # openai 3.x 가 쓰는 HTTP 라이브러리

from common.query_log_config import load_project_environment                                # 저장소 .env 읽기 (있는 값은 유지)

TIMEOUT = 180                                                                                                  # 요청 하나의 제한 시간(초)
MAX_RETRY = 2                                                                                                  # 429·503·연결 끊김에서 다시 보내는 최대 횟수
RETRY_STATUS = (429, 503)                                                                                      # 서버가 바쁠 때의 상태 코드
DROPPED = (httpx2.ConnectError, httpx2.ReadError, httpx2.WriteError, httpx2.RemoteProtocolError)               # 연결 끊김 (시간 초과는 제외)
MAX_CONCURRENT = 2                                                                                             # 로컬 서버에 동시에 보내는 요청 수 상한
BACKENDS = ("local", "openai")                                                                                 # TRADE_JUDGE_LLM 값. 비우면 local


# ==============================================================
# 로컬 채점의 출력 한도. 환경변수가 비면 4096(지금 서버가 받는 상한). 서버 상한을 올리면 8192 처럼 바꿈
# ==============================================================
def local_max_tokens() -> int:
    value = (os.getenv("TRADE_LOCAL_JUDGE_MAX_TOKENS") or "4096").strip()

    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"TRADE_LOCAL_JUDGE_MAX_TOKENS 는 1 이상의 정수여야 해요: {value}")
    return int(value)


# ==============================================================
# 채점 응답 본문이 출력 한도에서 잘렸는지 (finish_reason=length). 읽을 수 없는 본문은 잘림으로 세지 않음
# ==============================================================
def is_truncated(body: bytes) -> bool:
    try:
        return any(choice.get("finish_reason") == "length" for choice in json.loads(body)["choices"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


# 잘린 로컬 채점 응답 수. 실행기는 문항 앞뒤의 차이를 기록
truncated_responses = 0


# ==============================================================
# 일괄 평가의 채점 LLM 선택. 모르는 값은 ValueError (다른 모델로 조용히 채점하지 않음)
# ==============================================================
def judge_backend() -> str:
    value = (os.getenv("TRADE_JUDGE_LLM") or "local").strip().lower()                                          # 환경변수 선택 값

    if value not in BACKENDS:                                                                                  # 오타 등
        raise ValueError(f"TRADE_JUDGE_LLM 은 {BACKENDS} 중 하나예요: {value}")
    return value


# ==============================================================
# 기록용 (결과 폴더 이름표, 실제 채점 모델 이름). openai_model 은 OpenAI 를 고른 경우의 모델
# ==============================================================
def judge_info(openai_model: str) -> tuple[str, str]:
    if judge_backend() == "openai":
        return "openai", openai_model
    load_project_environment()                                                                                 # HYEMI_MODEL 읽기
    model = (os.getenv("HYEMI_MODEL") or "").strip()
    return ("gemma" if "gemma" in model.lower() else "local"), model                                           # 모델을 바꾸면 이름표도 바뀜


# ==============================================================
# 429·503·연결 끊김만 정해 둔 횟수까지 다시 보내는 전송 계층. 400 등 다른 응답은 그대로 반환
# ==============================================================
class RetryTransport(httpx2.AsyncBaseTransport):
    """openai SDK 의 자동 재시도를 끄고 재시도 대상을 여기서만 정합니다."""

    # ==============================================================
    # 멤버 변수
    # ==============================================================
    inner: httpx2.AsyncHTTPTransport                                                                           # 실제 네트워크 전송
    slots: asyncio.Semaphore                                                                                   # 동시 요청 자리

    # ==============================================================
    # 기본 전송 객체 준비
    # ==============================================================
    def __init__(self) -> None:
        self.inner = httpx2.AsyncHTTPTransport()                                                               # 연결 풀을 가진 기본 전송
        self.slots = asyncio.Semaphore(MAX_CONCURRENT)                                                         # 재시도 대기 중에는 자리를 비움

    # ==============================================================
    # 요청 하나를 보내고 응답을 반환. 마지막 시도의 오류는 그대로 올림
    # ==============================================================
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        for attempt in range(MAX_RETRY + 1):                                                                   # 첫 요청 + 재시도

            try:

                async with self.slots:                                                                         # 동시 요청 상한
                    response = await self.inner.handle_async_request(request)                                  # 전송
            except DROPPED:

                if attempt == MAX_RETRY:                                                                       # 다시 보낼 수 없으면
                    raise
            else:

                if response.status_code not in RETRY_STATUS or attempt == MAX_RETRY:                           # 재시도 대상이 아니거나 마지막이면
                    global truncated_responses
                    await response.aread()                                                                     # 본문을 읽어 두어도 SDK 가 그대로 씀
                    truncated_responses += is_truncated(response.content)
                    return response
                await response.aclose()                                                                        # 버리는 응답의 연결 반납
            await asyncio.sleep(5 * (attempt + 1))                                                             # 5초, 10초

    # ==============================================================
    # 기본 전송의 연결 종료
    # ==============================================================
    async def aclose(self) -> None:
        await self.inner.aclose()


# ==============================================================
# 로컬 채점 LLM(RAGAS InstructorLLM)을 만들어 반환
#   응답 형식은 Mode.JSON_SCHEMA(구조화 출력). 추론은 끔
#   반환: RAGAS 지표의 llm 인자에 넣는 객체. 환경변수가 비면 ValueError
# ==============================================================
def create_local_judge(max_tokens: int | None = None) -> Any:
    from openai import AsyncOpenAI                                                                             # OpenAI 호환 비동기 client
    from ragas.llms import base as ragas_llm_base                                                              # llm_factory 와 RAGAS 가 불러 둔 instructor

    load_project_environment()                                                                                 # 이미 설정된 환경변수는 덮어쓰지 않음
    names = ("HYEMI_API_KEY", "HYEMI_BASE_URL", "HYEMI_MODEL")                                                 # 필요한 환경변수
    values = {name: (os.getenv(name) or "").strip() for name in names}                                         # 이름 -> 값

    if missing := [name for name, value in values.items() if not value]:                                       # 비어 있는 이름
        raise ValueError(f"로컬 채점 LLM 환경변수가 없어요: {missing}")                                                    # 값은 문구에 넣지 않음
    client = AsyncOpenAI(api_key=values["HYEMI_API_KEY"], base_url=values["HYEMI_BASE_URL"], timeout=TIMEOUT,
                         max_retries=0,                                                                        # SDK 재시도는 끄고 RetryTransport 만 사용
                         http_client=httpx2.AsyncClient(transport=RetryTransport(), timeout=TIMEOUT))

    # instructor 는 pyproject 직접 선언이 아니라서 RAGAS 모듈을 거쳐 Mode 를 가져옴
    return ragas_llm_base.llm_factory(values["HYEMI_MODEL"], client=client,
                                      mode=ragas_llm_base.instructor.Mode.JSON_SCHEMA,
                                      temperature=0, max_tokens=max_tokens or local_max_tokens(), max_retries=0,                     # max_retries 는 재질문 횟수
                                      extra_body={"chat_template_kwargs": {"enable_thinking": False}, "schema_descriptions": True})
