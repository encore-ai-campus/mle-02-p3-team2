# 원본: simple_project_graph, sync_packages.py 로 복사
"""Langfuse 실행 추적 설정: 요청 한 건을 하나의 Trace 로 남기고 원문 전송을 제한합니다.

이 파일은 네 패키지에서 내용이 같고, 모듈 구분은 패키지 이름에서 얻는다.
Langfuse 설정이 없거나 꺼져 있으면 추적만 건너뛰고 검색·답변은 그대로 실행한다.
"""

import functools                                                                                                  # 래핑 후 원 함수의 이름과 메타데이터를 유지
import inspect                                                                                                    # 실제 호출 인자를 선언된 파라미터 이름과 매핑
import logging                                                                                                    # 초기화 장애와 요청 Trace 식별 정보를 로컬에 기록
import os                                                                                                         # 키·URL의 존재와 원문 기록 여부를 환경 설정에서 확인
import re                                                                                                         # 예외 메타데이터와 요청 원문의 단순 민감 패턴 검사
from collections.abc import Callable                                                                              # traced 가 감싸는 함수의 형
from typing import TypeVar                                                                                        # traced 가 원래 함수의 반환 형을 유지하기 위한 타입 변수

from dotenv import load_dotenv                                                                                    # 프로젝트 환경변수 로딩
from langfuse import Langfuse, get_client                                                                         # 공식 SDK: client 생성·조회
from langfuse.types import MaskOtelSpansParams, MaskOtelSpansResult, OtelSpanPatch                                # 전송 직전 span 마스킹 결과

from common.query_logger import QueryLogger                                                    # 쿼리 로그와 같은 민감 키 목록

from . import mlflow_trace                                              # MLflow 에도 같은 구간을 기록 (따로 켜고 끔)
from .detail_log import begin as detail_begin, end as detail_end                                                    # 상세 로그의 실행 경계 기록
from .config import PROJECT_ROOT                                                                                  # .env 위치 계산

logger = logging.getLogger(__name__)                                                                              # 추적 설정 문제를 알리는 로거
TracedResult = TypeVar("TracedResult")                                                                            # 추적 대상 함수의 반환 타입(decorator 가 바꾸지 않는다)

load_dotenv(PROJECT_ROOT / ".env")                                                                                # 기존 값을 유지하면서 환경변수 로딩

# 패키지 이름이 곧 모듈 구분: trade_compliance_assistant.<패키지>.tracing
BASE, PACKAGE = __name__.split(".")[-3:-1]                                                                        # 업무 패키지, 모듈 패키지
MODE = "graphrag" if PACKAGE.endswith("graph") else "rag"                                                         # RAG 또는 GraphRAG 구분
TRACE_NAME = f"trade-oracle-{PACKAGE.replace('_graph', '-graph')}"                                                # 요청 Trace 이름
TRACE_INFO = {"package": f"{BASE}.{PACKAGE}", "database": "oracle", "mode": MODE}                                 # 요청 Trace 메타데이터

KEYS = ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")                                        # 추적에 필요한 접속 설정 이름
CAPTURE_TEXT = os.getenv("TRACE_CAPTURE_TEXT", "").lower() in ("1", "true", "yes", "on")                          # 질문·답변 원문 전송 (평가·시연에서만 켠다)
TRACING_ON = (all(os.getenv(name) for name in KEYS)
              and os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() not in ("0", "false", "no", "off"))       # 설정이 있고 꺼져 있지 않은 경우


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
def mask_spans(*, params: MaskOtelSpansParams) -> MaskOtelSpansResult:
    patches = {}                                                                                                  # Span ID별로 삭제·교체할 속성 변경 객체를 모음

    for identifier, span in params.spans.items():                                                                 # SDK가 내보내기 직전 제공한 관측 ID와 속성을 순회
        keep_text = CAPTURE_TEXT and span.name == TRACE_NAME                                                      # 원문을 남길 수 있는 span 인지
        drop = [key for key in span.attributes
                if key.endswith((".input", ".output")) and not keep_text]                                         # 제거할 입력·출력 속성
        change = {}                                                                                               # 값을 바꿀 속성
        message = span.attributes.get("langfuse.observation.status_message")                                      # 오류 메시지

        if isinstance(message, str) and message and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,79}", message):
            change["langfuse.observation.status_message"] = "error"                                               # 예외 종류가 아닌 문장은 버림

        if drop or change:
            patches[identifier] = OtelSpanPatch(delete_attributes=drop, set_attributes=change)                    # 수정이 필요한 Span만 SDK에 적용할 patch로 등록
    return MaskOtelSpansResult(span_patches=patches)                                                              # 모든 patch를 전송 전 마스킹 결과로 반환


# ==============================================================
# Langfuse client 를 한 번 만들고, 추적이 켜져 있을 때만 공식 OpenAI 연동 client 를 사용
# 설정이 없거나 초기화가 실패하면 추적을 끄고 기존 OpenAI client 로 실행한다.
# ==============================================================
if TRACING_ON:                                                                                                    # 키와 주소가 구성되고 추적 플래그가 켜진 경우만 연결형 SDK 사용
    try:
        Langfuse(mask_otel_spans=mask_spans, timeout=10)                                                          # 공식 OpenAI 연동 관측과 내보내기 전 마스킹을 등록
    except Exception as error:
        TRACING_ON = False                                                                                        # 초기화 실패 시 추적 전용 OpenAI 래퍼 사용을 중단
        logger.warning("Langfuse 초기화 실패, 추적을 끕니다: %s", type(error).__name__)                                      # 인증값·예외 메시지는 남기지 않고 예외 종류만 알림

if TRACING_ON:                                                                                                    # 키와 주소가 구성되고 추적 플래그가 켜진 경우만 연결형 SDK 사용
    from langfuse.openai import OpenAI                                                                            # 연동 Client를 거친 임베딩·채팅 호출을 SDK가 자동 관측
else:
    Langfuse(tracing_enabled=False)                                                                               # 추적 함수가 아무 일도 하지 않게 함
    from openai import OpenAI                                                                                     # 추적 없이 기존 client 사용
    logger.info("Langfuse 추적 꺼짐: %s 설정이 없거나 비활성입니다.", ", ".join(KEYS))                                            # 필요한 환경변수 이름만 출력해 설정 상태를 확인


# ==============================================================
# 상세 로그가 요청을 이을 때 쓰는 현재 Trace ID (추적이 꺼져 있으면 None)
# ==============================================================
def current_trace_id() -> str | None:
    return get_client().get_current_trace_id()


# ==============================================================
# 함수 실행을 Langfuse Observation 으로 기록하는 decorator (요청 전체와 단계 모두에 사용)
# 입력: Observation 이름과 종류 / 반환: 원래 함수와 같은 입력·반환을 가진 함수
# 기록: 정수 인자(검색 개수 등), 문서 목록이면 건수와 근거 ID. 질문·벡터·본문은 기록하지 않는다.
# region 함수 실행을 Langfuse Observation 으로 기록하는 decorator (요청 전체와 단계 모두에 사용)
# 예외는 SDK 안으로 흘려보내지 않고 종류만 기록한 뒤 밖에서 다시 던진다 (SDK 는 예외 메시지 전체를 서버로 보낸다).
# endregion
# ==============================================================
def traced(name: str, as_type: str = "span") -> Callable[[Callable[..., TracedResult]], Callable[..., TracedResult]]:

    # ==============================================================
    # 데코레이터 설정의 이름과 종류를 기억하는 래퍼 생성 함수
    # 클로저가 원래 함수와 signature를 보관해 각 호출에서 같은 메타데이터 규칙을 적용한다.
    # ==============================================================
    def decorate(function: Callable[..., TracedResult]) -> Callable[..., TracedResult]:
        signature = inspect.signature(function)                                                                   # 인자 이름을 알기 위한 함수 서명

        # ==============================================================
        # 현재 Trace 안에서 함수 호출을 관측하고 결과 또는 예외를 기존 호출자에게 전달
        # *args와 **kwargs를 펼쳐 기존 인자 전달을 유지하며 wraps로 이름·문서·서명 탐색 정보를 보존한다.
        # ==============================================================
        @functools.wraps(function)
        def run(*args: object, **kwargs: object) -> TracedResult:
            failure = None                                                                                        # 함수에서 발생한 예외
            result = None
            detail = detail_begin(name, as_type, function)                                                        # 상세 로그를 켠 경우에만 상태 반환

            with mlflow_trace.span(name, as_type), get_client().start_as_current_observation(name=name, as_type=as_type) as span:                   # 컨텍스트에 관측을 등록해 하위 호출을 연결하고 블록을 나갈 때 종료

                try:
                    result = function(*args, **kwargs)                                                            # 기존 함수를 같은 위치·키워드 인자로 호출
                except Exception as error:
                    failure = error                                                                               # 원래 예외 객체는 지역 변수에만 보관해 추적 SDK에 넘기지 않음
                    span.update(level="ERROR", status_message=type(error).__name__)                               # 메시지 없이 종류만 기록
                    mlflow_trace.fail(type(error).__name__)
                else:
                    info = {key: value for key, value in signature.bind(*args, **kwargs).arguments.items()        # 실제 전달값 중 이름이 붙은 정수 인자만 추적 대상으로 선택
                            if type(value) is int}                                                                # 정수 인자만 파라미터로 기록

                    if isinstance(result, list) and result and all(isinstance(item, dict) for item in result):
                        info["result_count"] = len(result)                                                        # 문서형 목록은 원문 대신 결과 건수만 요약
                        info["document_ids"] = [item["id"] for item in result if "id" in item]                    # 실제 근거 식별자만 필요한 추적 메타데이터에 추가
                    span.update(metadata=info)                                                                    # 호출 입력 본문 대신 허용된 집계 메타데이터를 기록
                    mlflow_trace.note(**info)

            detail_end(detail, result, failure)                                                                   # 시간·결과·예외 위치 기록

            if failure is not None:                                                                               # 관측을 닫은 뒤 예외를 던져 SDK가 원문 예외를 자동 수집하지 않게 함
                raise failure                                                                                     # RAG 실행 오류는 그대로 호출자에게 전달
            return result                                                                                         # 원 함수의 반환 객체를 감싸거나 변환하지 않고 그대로 반환
        return run                                                                                                # 래핑된 실행 함수를 데코레이터에 반환
    return decorate                                                                                               # 이름·종류 설정을 기억하는 데코레이터를 반환


# --------------------------------------------------------------
# 추적 계층과 관측 종료
# Controller 진입점의 관측이 한 요청을 묶는 Trace의 시작점이다.
# 각 Workflow 노드·검색·Guardrails 검사의 관측은 현재 컨텍스트에 연결된다. OpenAI 연동 Client가 수집하는 모델 호출 관측은 모델과 사용량을 담는 Generation이며 Workflow 콜백 합계와 범위가 다르다.
# --------------------------------------------------------------
trace_request = traced(TRACE_NAME)                                                                                # 질문 한 건을 하나의 Trace 로 묶는 decorator
trace_branch = traced("trade-branch-question")                       # 가지 질문 한 건의 Trace


# ==============================================================
# 지금 단계의 판정·개수·ID 를 Langfuse 와 MLflow 에 함께 적음 (MLflow 는 짧은 값만 받음)
# ==============================================================
def note_span(metadata: dict) -> None:
    get_client().update_current_span(metadata=metadata)
    mlflow_trace.note(**metadata)


# ==============================================================
# 지금 요청의 (Trace ID, 화면 주소). MLflow 를 켰으면 MLflow, 아니면 Langfuse. 둘 다 꺼져 있으면 (None, None)
# ==============================================================
def request_trace() -> tuple[str | None, str | None]:
    if found := mlflow_trace.current_trace():
        return found
    trace_id: str | None = get_client().get_current_trace_id()

    try:
        return trace_id, get_client().get_trace_url(trace_id=trace_id) if trace_id else None
    except Exception as error:                                        # 주소를 못 찾아도 답변은 그대로 보냄
        logger.warning("Trace 주소를 찾지 못했어요: %s", type(error).__name__)
        return trace_id, None


# ==============================================================
# 답변 결과의 상태·보류 사유·후보 번호를 MLflow 요청 기록에 남김 (답변 원문은 넣지 않음)
# ==============================================================
def note_result(result: dict, answer_llm: str) -> None:
    mlflow_trace.describe(result_status=result.get("status"), answer_llm=answer_llm)
    mlflow_trace.note(result_status=result.get("status"), withheld_reason=result.get("withheld_reason"), blocked_reason=result.get("blocked_reason"),
                      has_tree=bool((result.get("classification") or {}).get("tree")), recovery=result.get("recovery"),
                      candidates=[row["hs6"] for row in result.get("hs_candidates") or []])


def trace_tool(trace_id: str | None) -> str:
    return "MLflow" if (trace_id or "").startswith(mlflow_trace.TRACE_PREFIX) else "Langfuse"


# ==============================================================
# 현재 요청 Trace 에 실행 정보를 붙이고 Trace ID 를 로그에 남김
# 입력: 쿼리 로그의 request_id, 그 밖의 실행 구분(search_only 등) / 반환: 없음
# technique 는 Controller 가 넘기면 Trace 메타데이터에만 기록한다(고급 RAG 기법이 검색에 연결되지 않아 동작을 바꾸지 않는다).
# ==============================================================
def describe_request(request_id: str, **info) -> None:
    client = get_client()                                                                                         # 현재 요청의 Trace 를 가진 client
    client.update_current_span(metadata={**TRACE_INFO, "request_id": request_id, **info})                         # 패키지 구분과 로컬 요청 ID를 묶어 DB 로그와 추적 기록을 대조
    mlflow_trace.describe(**TRACE_INFO, request_id=request_id, **info)
    found = mlflow_trace.current_trace()
    trace_id: str | None = found[0] if found else client.get_current_trace_id()    # 추적이 꺼져 있으면 None. 주소는 서버에 물어야 해서 여기서 찾지 않음

    if trace_id:
        logger.info("%s Trace ID: %s (request_id=%s)", trace_tool(trace_id), trace_id, request_id)


# ==============================================================
# 평가·시연 설정이 켜진 경우에만 질문·답변 원문을 요청 Trace 에 남김
# 입력: 질문 또는 답변 / 반환: 없음
# 키·비밀번호처럼 보이는 문장은 통째로 생략한다 (쿼리 로그와 같은 기준).
# ==============================================================
def record_text(question: str | None = None, answer: str | None = None) -> None:

    if not CAPTURE_TEXT:
        return                                                                                                    # 서비스 기본값은 원문을 보내지 않는다
    safe = {}                                                                                                     # 민감 문장을 걸러낸 값

    for key, text in {"input": question, "output": answer}.items():                                               # 질문·답변을 구분해 각각 민감정보 검사

        if text is None:
            continue                                                                                              # 기록할 원문이 없는 항목은 검사와 메타데이터 저장에서 제외
        lowered = text.lower()                                                                                    # 대소문자 구분 없는 민감 키 검사용

        if (any(word in lowered for word in QueryLogger.DEFAULT_SENSITIVE_KEYS) or "bearer " in lowered
                or re.search(r"sk-[A-Za-z0-9_-]{16,}|[A-Za-z0-9+/=_-]{32,}", text)):
            text = "<OMITTED: possible sensitive content>"                                                        # 인증정보 가능성이 있으면 원문 대신 생략 표식을 기록
        safe[key] = text                                                                                          # 민감 패턴을 통과한 원문 또는 생략 표식을 안전 사전에 누적
    get_client().update_current_span(**safe)                                                                      # 기록 승인 및 마스킹을 거친 input/output만 이름 있는 인자로 전달
