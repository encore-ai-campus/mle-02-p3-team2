"""Langfuse 실행 추적 설정: 요청 한 건을 하나의 Trace 로 남기고 원문 전송을 제한합니다.

이 파일은 네 패키지(Oracle·PostgreSQL × RAG·GraphRAG)에서 내용이 같고, 업무 구분은 패키지 이름에서 얻는다.
Langfuse 설정이 없거나 꺼져 있으면 추적만 건너뛰고 검색·답변은 그대로 실행한다.
"""

import functools
import inspect
import logging
import os
import re

from dotenv import load_dotenv                                                                               # 프로젝트 환경변수 로딩
from langfuse import Langfuse, get_client                                                                    # 공식 SDK: client 생성·조회
from langfuse.types import MaskOtelSpansResult, OtelSpanPatch                                                # 전송 직전 span 마스킹 결과

from common.query_logger import QueryLogger                                               # 쿼리 로그와 같은 민감 키 목록

from .config import PROJECT_ROOT                                                                             # .env 위치 계산

logger = logging.getLogger(__name__)                                                                         # 추적 설정 문제를 알리는 로거

load_dotenv(PROJECT_ROOT / ".env")                                                                           # 기존 값을 유지하면서 환경변수 로딩

# 패키지 이름이 곧 업무 구분: <steam_game_recommender[_postgresql]>.<simple_project[_graph]>.tracing
BASE, PACKAGE = __name__.split(".")[-3:-1]                                                                    # 업무 패키지, 모듈 패키지
DATABASE = "postgresql" if BASE.endswith("postgresql") else "oracle"                                         # RDB 구분 (그래프는 Neo4j 를 공유)
MODE = "graphrag" if PACKAGE.endswith("graph") else "rag"                                                    # RAG 또는 GraphRAG 구분
TRACE_NAME = f"steam-{DATABASE}-{PACKAGE.replace('_graph', '-graph')}"                                       # 요청 Trace 이름
TRACE_INFO = {"package": f"{BASE}.{PACKAGE}", "database": DATABASE, "mode": MODE}                            # 요청 Trace 메타데이터

KEYS = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")                                   # 추적에 필요한 접속 설정 이름
CAPTURE_TEXT = os.getenv("TRACE_CAPTURE_TEXT", "").lower() in ("1", "true", "yes", "on")                     # 질문·답변 원문 전송 (평가·시연에서만 켠다)
TRACING_ON = (all(os.getenv(name) for name in KEYS)
              and os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() not in ("0", "false", "no", "off"))  # 설정이 있고 꺼져 있지 않은 경우


# ==============================================================
# 전송 직전에 모든 span 에서 입력·출력 원문과 예외 메시지를 제거
# 입력: params.spans(span 별 속성) / 반환: span 별 수정 내용
# region 마스킹 규칙
# 질문·답변은 요청 최상위 span 에만, 평가·시연 설정을 켠 경우에만 남긴다.
# 시스템 프롬프트·검색 문서·질문 벡터는 LLM·임베딩 호출의 입출력에 있어 항상 제거한다.
# SDK 가 오류 메시지로 보낸 값이 예외 종류 이름이 아니면 "error" 로 바꾼다 (메시지에 접속 정보가 섞일 수 있다).
# 이 함수가 실패하면 SDK 는 해당 묶음을 전송하지 않으므로 원문이 새지 않는다.
# endregion
# ==============================================================
def mask_spans(*, params) -> MaskOtelSpansResult:
    patches = {}

    for identifier, span in params.spans.items():
        keep_text = CAPTURE_TEXT and span.name == TRACE_NAME                                                 # 원문을 남길 수 있는 span 인지
        drop = [key for key in span.attributes
                if key.endswith((".input", ".output")) and not keep_text]                                    # 제거할 입력·출력 속성
        change = {}                                                                                          # 값을 바꿀 속성
        message = span.attributes.get("langfuse.observation.status_message")                                 # 오류 메시지

        if isinstance(message, str) and message and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,79}", message):
            change["langfuse.observation.status_message"] = "error"                                          # 예외 종류가 아닌 문장은 버림

        if drop or change:
            patches[identifier] = OtelSpanPatch(delete_attributes=drop, set_attributes=change)
    return MaskOtelSpansResult(span_patches=patches)


# ==============================================================
# Langfuse client 를 한 번 만들고, 추적이 켜져 있을 때만 공식 OpenAI 연동 client 를 사용
# 설정이 없거나 초기화가 실패하면 추적을 끄고 기존 OpenAI client 로 실행한다.
# ==============================================================
if TRACING_ON:
    try:
        Langfuse(mask_otel_spans=mask_spans, timeout=10)
    except Exception as error:
        TRACING_ON = False
        logger.warning("Langfuse 초기화 실패, 추적을 끕니다: %s", type(error).__name__)

if TRACING_ON:
    from langfuse.openai import OpenAI                                                                       # 임베딩·재순위화·답변 호출의 모델·토큰·비용을 자동 기록
else:
    Langfuse(tracing_enabled=False)                                                                          # 추적 함수가 아무 일도 하지 않게 함
    from openai import OpenAI                                                                                # 추적 없이 기존 client 사용
    logger.info("Langfuse 추적 꺼짐: %s 설정이 없거나 비활성입니다.", ", ".join(KEYS))


# ==============================================================
# 함수 실행을 Langfuse Observation 으로 기록하는 decorator (요청 전체와 단계 모두에 사용)
# 입력: Observation 이름과 종류 / 반환: 원래 함수와 같은 입력·반환을 가진 함수
# 기록: 정수 인자(검색 개수 등), 게임 목록이면 건수와 게임 ID. 질문·벡터·본문은 기록하지 않는다.
# 예외는 SDK 안으로 흘려보내지 않고 종류만 기록한 뒤 밖에서 다시 던진다 (SDK 는 예외 메시지 전체를 서버로 보낸다).
# ==============================================================
def traced(name: str, as_type: str = "span"):
    def decorate(function):
        signature = inspect.signature(function)                                                              # 인자 이름을 알기 위한 함수 서명

        @functools.wraps(function)
        def run(*args, **kwargs):
            failure = None                                                                                   # 함수에서 발생한 예외

            with get_client().start_as_current_observation(name=name, as_type=as_type) as span:

                try:
                    result = function(*args, **kwargs)
                except Exception as error:
                    failure = error
                    span.update(level="ERROR", status_message=type(error).__name__)                          # 메시지 없이 종류만 기록
                else:
                    info = {key: value for key, value in signature.bind(*args, **kwargs).arguments.items()
                            if type(value) is int}                                                           # 정수 인자만 파라미터로 기록

                    if isinstance(result, list) and result and all(isinstance(item, dict) for item in result):
                        info["result_count"] = len(result)
                        info["game_ids"] = [item["id"] for item in result if "id" in item]
                    span.update(metadata=info)

            if failure is not None:
                raise failure                                                                                # RAG 실행 오류는 그대로 호출자에게 전달
            return result
        return run
    return decorate


trace_request = traced(TRACE_NAME)                                                                           # 질문 한 건을 하나의 Trace 로 묶는 decorator


# ==============================================================
# 현재 요청 Trace 에 실행 정보를 붙이고 Trace ID 를 로그에 남김
# 입력: 쿼리 로그의 request_id, 그 밖의 실행 구분(search_only 등) / 반환: 없음
# ==============================================================
def describe_request(request_id: str, **info) -> None:
    client = get_client()                                                                                    # 현재 요청의 Trace 를 가진 client
    client.update_current_span(metadata={**TRACE_INFO, "request_id": request_id, **info})
    trace_id = client.get_current_trace_id()                                                                 # 추적이 꺼져 있으면 None

    if trace_id:
        logger.info("Langfuse Trace ID: %s (request_id=%s)", trace_id, request_id)


# ==============================================================
# 평가·시연 설정이 켜진 경우에만 질문·답변 원문을 요청 Trace 에 남김
# 입력: 질문 또는 답변 / 반환: 없음
# 키·비밀번호처럼 보이는 문장은 통째로 생략한다 (쿼리 로그와 같은 기준).
# ==============================================================
def record_text(question: str | None = None, answer: str | None = None) -> None:

    if not CAPTURE_TEXT:
        return                                                                                               # 서비스 기본값은 원문을 보내지 않는다
    safe = {}                                                                                                # 민감 문장을 걸러낸 값

    for key, text in {"input": question, "output": answer}.items():

        if text is None:
            continue
        lowered = text.lower()                                                                               # 대소문자 구분 없는 민감 키 검사용

        if (any(word in lowered for word in QueryLogger.DEFAULT_SENSITIVE_KEYS) or "bearer " in lowered
                or re.search(r"sk-[A-Za-z0-9_-]{16,}|[A-Za-z0-9+/=_-]{32,}", text)):
            text = "<OMITTED: possible sensitive content>"
        safe[key] = text
    get_client().update_current_span(**safe)
