# 원본: simple_project_graph, sync_packages.py 로 복사
"""답변 LLM(기본 OpenAI API, 화면에서 로컬 LLM 선택)과 RAGAS 채점 LLM 의 선택지, 로컬 접속 설정입니다. 안전 검사(Guardrails)는 답변 LLM 을 따라가고, 임베딩은 항상 OpenAI API 입니다.

로컬 LLM 은 OpenAI 호환 API(.env 의 HYEMI_API_KEY·HYEMI_BASE_URL·HYEMI_MODEL)이며 모델은 HYEMI_MODEL 로 바꿉니다. 추론(Thinking)을 끄고 부릅니다.
"""

from contextvars import ContextVar                                                                  # 요청마다 다른 답변 LLM 선택
import json                                                                                        # 채점 응답에서 잘림 여부 확인
import os                                                                                          # HYEMI_* 환경변수 읽기
from functools import lru_cache                                                                    # 로컬 Client 를 프로세스에서 한 번만 생성

from langchain.chat_models import init_chat_model                                                  # 로컬 LLM 채팅 모델
from langchain_core.language_models import BaseChatModel                                           # 채팅 모델 자료형
from openai import OpenAI                                                                          # OpenAI 호환 Client

OPENAI = "openai"                                                                                  # 기본값: OpenAI API
LOCAL = "local"                                                                                    # 로컬 LLM
LLM_LABELS = {OPENAI: "OpenAI API", LOCAL: "Hyemi GPU Server"}                                               # 화면 선택지 이름
LOCAL_TIMEOUT = 180                                                                                # 로컬 LLM 요청 하나의 제한 시간(초). 대기열에서 기다리는 시간 포함
THINKING_OFF = {"enable_thinking": False}                                                          # 추론 끄기
LOCAL_ANSWER_TOKENS = 4096                                                                         # 로컬 답변의 출력 한도 (서버가 받는 상한)
answer_llm: ContextVar[str] = ContextVar("trade_answer_llm", default=OPENAI)                       # 이번 요청의 답변 LLM. 화면이 정하고, copy_context 로 도는 스레드에도 전달됨
guard_llm: ContextVar[str] = ContextVar("trade_guard_llm", default="")                             # 안전 검사만 따로 정할 때 씀 (평가). 비면 answer_llm 과 같음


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


# ==============================================================
# 로컬 LLM 환경변수 세 개를 읽음. 비어 있으면 ValueError (값은 문구에 넣지 않음)
# ==============================================================
def local_settings() -> dict[str, str]:                                                            # 이름 -> 값 dict 반환
    names = ("HYEMI_API_KEY", "HYEMI_BASE_URL", "HYEMI_MODEL")                                     # 필요한 환경변수 이름
    values = {name: (os.getenv(name) or "").strip() for name in names}                             # dict 컴프리헨션: 없으면 빈 문자열

    if missing := [name for name, value in values.items() if not value]:                           # 비어 있는 이름만 모아 있으면 참
        raise ValueError(f"로컬 LLM 환경변수가 없어요: {missing}")                                           # 이름만 알리고 값은 넣지 않음
    return values                                                                                  # 접속 값 세 개


# ==============================================================
# 이번 요청이 로컬 LLM 으로 답하는지
# ==============================================================
def is_local_answer() -> bool:
    return answer_llm.get() == LOCAL


# ==============================================================
# 이번 요청의 안전 검사를 로컬 LLM 으로 하는지. guard_llm 을 정하지 않으면 답변 LLM 을 따라감
# ==============================================================
def is_local_guard() -> bool:
    return (guard_llm.get() or answer_llm.get()) == LOCAL


# ==============================================================
# 로컬 LLM Client. 대기열이 찬 응답(429·503)은 SDK 가 두 번까지 다시 보냄
# ==============================================================
@lru_cache(maxsize=1)
def local_client() -> OpenAI:
    values = local_settings()
    return OpenAI(api_key=values["HYEMI_API_KEY"], base_url=values["HYEMI_BASE_URL"], timeout=LOCAL_TIMEOUT, max_retries=2)


# ==============================================================
# 로컬 LLM 으로 답하는 LangChain 채팅 모델
#   structured: 구조화 출력(json_schema) 요청이면 True. 필드 설명을 프롬프트에 넣는 서버 옵션은 이때만 받음
# ==============================================================
def create_local_chat_model(callbacks: list, structured: bool = False) -> BaseChatModel:
    body: dict = {"max_tokens": LOCAL_ANSWER_TOKENS, "chat_template_kwargs": THINKING_OFF}          # OpenAI 표준 밖 요청 값

    if structured:
        body["schema_descriptions"] = True
    client = local_client()
    return init_chat_model(f"openai:{local_settings()['HYEMI_MODEL']}", temperature=0, max_retries=2, use_responses_api=False,
                           client=client.chat.completions, root_client=client, extra_body=body, callbacks=callbacks)
