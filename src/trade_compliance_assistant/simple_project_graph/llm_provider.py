# 원본: simple_project_graph, sync_packages.py 로 복사
"""RAGAS 채점 LLM 을 OpenAI API 와 로컬 LLM 중에서 고를 때 쓰는 선택지와 로컬 접속 설정입니다. 서비스 답변과 임베딩은 항상 OpenAI API 입니다.

로컬 LLM 은 OpenAI 호환 API(.env 의 HYEMI_API_KEY·HYEMI_BASE_URL·HYEMI_MODEL)이며 모델은 HYEMI_MODEL 로 바꿉니다. 추론(Thinking)을 끄고 부릅니다.
"""

import json                                                                                        # 채점 응답에서 잘림 여부 확인
import os                                                                                          # HYEMI_* 환경변수 읽기

OPENAI = "openai"                                                                                  # 기본값: OpenAI API
LOCAL = "local"                                                                                    # 로컬 LLM
LLM_LABELS = {OPENAI: "OpenAI API", LOCAL: "LOCAL LLM"}                                               # 화면 선택지 이름
LOCAL_TIMEOUT = 180                                                                                # 로컬 채점 요청 하나의 제한 시간(초). 대기열에서 기다리는 시간 포함
THINKING_OFF = {"enable_thinking": False}                                                          # 추론 끄기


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
