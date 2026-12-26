# 원본: simple_project_graph, sync_packages.py 로 복사
"""MLflow 실행 추적 (선택 기능, 기본 꺼짐). TRADE_MLFLOW_ENABLED=true 일 때만 mlflow 를 불러옵니다.

- Langfuse 는 LANGFUSE_TRACING_ENABLED, MLflow 는 TRADE_MLFLOW_ENABLED 로 따로 켜고 끕니다. 로컬 로그는 둘과 상관없이 남습니다.
- 자동 추적(autolog)은 쓰지 않습니다. 지금 쓰는 LangGraph·OpenAI 버전이 MLflow 3.18.1 의 지원 범위 밖입니다.
- 질문·답변·프롬프트·SQL·예외 메시지는 보내지 않고 이름, 시간, 토큰, 개수, 판정, 근거 ID 만 보냅니다.
- 기록은 safe_mlflow 를 거쳐 마스킹합니다. 서버 주소와 키는 .env(MLFLOW_TRACKING_URI·MLFLOW_TRACKING_TOKEN)만 따릅니다.
- 서버에 연결하지 못하면 이 프로세스에서 MLflow 만 끄고, 상담과 평가는 그대로 계속합니다.
"""

import functools                                                       # 감싼 함수의 이름과 설명 유지
import logging                                                         # 연결 실패 경고
import os                                                              # 켜기 설정과 서버 주소
import re                                                              # 보내도 되는 짧은 값 확인
import threading                                                       # 처음 연결은 한 번만
import time                                                            # 끝난 호출의 시작 시각 계산
from collections.abc import Iterator                                   # span 함수의 반환 타입
from contextlib import contextmanager                                  # 실행 구간을 감싸는 span
from contextvars import ContextVar                                     # 지금 상담 번호
from pathlib import Path                                               # 마스킹에 넘기는 저장소 위치
from types import ModuleType                                           # 늦게 불러오는 mlflow 타입

logger = logging.getLogger(__name__)
EXPERIMENT = "무역 - Agent 실행 및 오류 분석"
KINDS = {"agent": "AGENT", "retriever": "RETRIEVER", "guardrail": "GUARDRAIL", "chain": "CHAIN", "llm": "CHAT_MODEL",
         "embedding": "EMBEDDING"}
SAFE_TEXT = re.compile(r"[\w.\-:+/]{1,80}")                            # 이름·코드·ID. 띄어쓰기가 있는 문장은 보내지 않음
SECRET = re.compile(r"(?i)password|passwd|secret|token|api_?key|bearer|\bsk-|://|[A-Za-z0-9+/=_-]{40,}")
ANONYMOUS = {"mlflow.user": "trade", "mlflow.source.git.repoURL": "-", "mlflow.source.name": "trade"}
TRACE_PREFIX = "tr-"                                                   # MLflow Trace ID 의 앞 글자 (Langfuse 와 구분)
LOCK = threading.Lock()
session_id: ContextVar[str | None] = ContextVar("trade_session", default=None)  # 이어 묻는 상담을 묶는 번호 (화면·평가가 정함)
_client: ModuleType | None = None                                      # 연결된 mlflow 모듈
_failed: bool = False                                                  # 연결에 실패해 이 프로세스에서 끈 상태


def enabled() -> bool:
    return not _failed and os.getenv("TRADE_MLFLOW_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")


# ==============================================================
# mlflow 를 처음 쓸 때 한 번 불러와 서버와 Experiment 를 연결함. 꺼져 있거나 실패하면 None
# ==============================================================
def client() -> ModuleType | None:
    global _client, _failed

    if not enabled():
        return None
    if _client is not None:
        return _client

    with LOCK:
        if _client is None and not _failed:
            for name, value in {"MLFLOW_HTTP_REQUEST_TIMEOUT": "5", "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "1",
                                "MLFLOW_DISABLE_TELEMETRY": "true", "MLFLOW_DISABLE_AGENT_HINT": "1"}.items():
                os.environ.setdefault(name, value)
            try:
                if not os.getenv("MLFLOW_TRACKING_URI"):               # 주소가 없으면 PC 안 파일에 쓰지 않고 끔
                    raise LookupError("MLFLOW_TRACKING_URI")
                from . import safe_mlflow                              # 켰을 때만 불러옴

                mlflow = safe_mlflow.install(Path(__file__).resolve().parents[3], "trade")
                mlflow.set_experiment(os.getenv("MLFLOW_EXPERIMENT_NAME", EXPERIMENT))
                _client = mlflow
            except Exception as error:
                _failed = True
                logger.warning("MLflow 에 연결하지 못해 추적만 끕니다: %s", type(error).__name__)
    return _client


# ==============================================================
# 보내도 되는 값만 남김: 숫자, 참·거짓, 짧은 이름·코드·ID 와 그 목록. 문장과 비밀번호처럼 보이는 값은 버림
# ==============================================================
def safe(values: dict) -> dict:
    def keep(value: object) -> object | None:
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, str):
            return value if SAFE_TEXT.fullmatch(value) and not SECRET.search(value) else None
        if isinstance(value, dict):
            return safe(value) or None
        if isinstance(value, (list, tuple, set)):
            found = [kept for item in list(value)[:50] if (kept := keep(item)) is not None]
            return found or None
        return None

    return {str(key): kept for key, value in values.items() if SAFE_TEXT.fullmatch(str(key)) and (kept := keep(value)) is not None}


def quiet(work, *args, **kwargs) -> object | None:
    """추적 실패가 업무 실행을 멈추지 않게 함. 오류 메시지에는 원문이 섞일 수 있어 종류만 남김."""
    try:
        return work(*args, **kwargs)
    except Exception as error:
        logger.warning("MLflow 기록 실패: %s", type(error).__name__)
        return None


# ==============================================================
# 실행 구간 하나를 Span 으로 기록. 꺼져 있으면 아무 일도 하지 않음
#   감싼 코드의 예외는 MLflow 안으로 넘기지 않음 (메시지 전체가 저장되므로). 부르는 쪽이 fail 로 종류만 적음
# ==============================================================
@contextmanager
def span(name: str, kind: str = "span") -> Iterator[None]:
    mlflow = client()
    manager = quiet(mlflow.start_span, name, span_type=KINDS.get(kind, "UNKNOWN")) if mlflow else None

    if manager is None or (current := quiet(manager.__enter__)) is None:
        yield
        return
    if current.parent_id is None:                                      # MLflow 가 스스로 붙이는 PC 사용자 이름, 파일 경로, 저장소 주소를 지움
        quiet(mlflow.update_current_trace, metadata=ANONYMOUS)
    failure: BaseException | None = None

    try:
        yield
    except BaseException as error:
        failure = error
        fail(type(error).__name__)
    quiet(manager.__exit__, None, None, None)

    if failure is not None:
        raise failure


def note(**values: object) -> None:
    """지금 Span 에 판정·개수·ID 를 적음."""
    if (mlflow := client()) and (current := mlflow.get_current_active_span()):
        quiet(current.set_attributes, safe(values))


def fail(error_type: str) -> None:
    """지금 Span 을 실패로 표시하고 예외 종류만 적음."""
    if (mlflow := client()) and (current := mlflow.get_current_active_span()):
        quiet(current.set_status, "ERROR")
        quiet(current.set_attributes, safe({"error_type": error_type}))


# ==============================================================
# 이미 끝난 호출(DB·LLM·임베딩)을 지금 Span 아래에 붙임. 상위 Span 이 없으면 따로 떨어진 기록이 되므로 남기지 않음
#   seconds: 잰 시간 / usage: (입력 토큰, 출력 토큰) / error: 실패한 호출의 예외 종류
# ==============================================================
def done(name: str, kind: str, seconds: float, usage: tuple[int | None, int | None] | None = None, error: str | None = None, **values: object) -> None:
    mlflow = client()
    parent = mlflow.get_current_active_span() if mlflow else None

    if parent is None:
        return

    def write() -> None:
        end: int = time.time_ns()
        attributes: dict = safe(values | ({"error_type": error} if error else {}))

        if usage and None not in usage:
            attributes["mlflow.chat.tokenUsage"] = {"input_tokens": usage[0], "output_tokens": usage[1], "total_tokens": sum(usage)}
        child = mlflow.start_span_no_context(name, span_type=KINDS.get(kind, "UNKNOWN"), parent_span=parent, attributes=attributes,
                                             start_time_ns=end - int(seconds * 1_000_000_000))
        child.end(status="ERROR" if error else "OK", end_time_ns=end)

    quiet(write)


# ==============================================================
# 지금 요청의 Trace 전체에 붙는 정보. 이어 묻는 상담은 같은 session 으로 묶임
# ==============================================================
def describe(**values: object) -> None:
    session: str | None = session_id.get()

    if (mlflow := client()) and mlflow.get_current_active_span():
        tags: dict[str, str] = {key: str(value) for key, value in safe(values).items()}
        quiet(mlflow.update_current_trace, tags=tags, metadata={"mlflow.trace.session": session} if session else None)


def traced_request(name: str):
    """함수 전체를 요청 Trace 하나로 묶는 decorator. MLflow 에만 적용됨."""
    def decorate(function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            with span(name, "agent"):
                return function(*args, **kwargs)
        return run
    return decorate


def current_trace() -> tuple[str, str | None] | None:
    """지금 요청의 (Trace ID, 화면 주소). 꺼져 있거나 요청 밖이면 None. 화면 주소는 MLFLOW_UI_URL 이 있을 때만."""
    current = mlflow.get_current_active_span() if (mlflow := client()) else None

    if current is None or not current.trace_id.startswith(TRACE_PREFIX):
        return None
    server: str = os.getenv("MLFLOW_UI_URL", "").rstrip("/")           # 기록 주소는 키가 필요해 브라우저로 열 수 없음

    if not server:
        return current.trace_id, None
    found = quiet(mlflow.get_experiment_by_name, os.getenv("MLFLOW_EXPERIMENT_NAME", EXPERIMENT))
    return current.trace_id, f"{server}/#/experiments/{found.experiment_id}/traces?selectedEvaluationId={current.trace_id}" if found else server


def flush() -> None:
    """뒤에서 보내던 기록을 마저 보냄 (평가 끝, 시험)."""
    if mlflow := client():
        quiet(mlflow.flush_trace_async_logging)
