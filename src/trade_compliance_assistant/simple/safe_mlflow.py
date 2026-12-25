# 원본: simple_project_graph, sync_packages.py 로 복사
"""MLflow 3.18.1 클라이언트 기록 안전장치 (AI 프로젝트 공통).

사용법: 다른 코드가 mlflow 를 쓰기 전에 ``install()`` 을 한 번 호출한다.

    import safe_mlflow
    mlflow = safe_mlflow.install(project_root=Path(__file__).parent, project="trade")

처리 흐름
    1. Telemetry 끄기 환경변수를 mlflow import 전에 설정한다.
    2. 자동 수집 메타데이터(OS 계정, 실행 파일 절대 경로, Git remote)를 고정값으로 덮는다.
    3. 예외는 종류와 프로젝트 상대 경로·함수·줄 번호만 남긴다(메시지·소스 줄 제거).
    4. Span 입출력·속성·이벤트·상태, Trace 태그·메타데이터, Run 태그·파라미터,
       텍스트 artifact 를 마스킹한다.

한계
    - 3.18.1 의 비공개 속성에 의존한다. 다른 버전에서는 install() 이 실패한다.
    - 클라이언트 장치다. 이 모듈을 쓰지 않는 코드의 기록은 서버가 막지 못한다.
    - 정규식은 사람 이름·업체명 같은 자유 형식 개인정보를 모른다.
      ``extra_terms`` 로 넘기거나 애초에 기록하지 않는다.
    - 모델 로깅(log_model), 평가 데이터셋, 프롬프트 등록, assessment 의 value 는 다루지 않는다.
"""

import json
import logging
import os
import re
import shutil
import tempfile
import traceback
from pathlib import Path

_logger = logging.getLogger(__name__)
SUPPORTED_VERSION = "3.18.1"
_TEXT_SUFFIXES = {".json", ".jsonl", ".txt", ".md", ".csv", ".tsv", ".yaml", ".yml", ".log", ".html"}
_SENSITIVE_ENV = re.compile(r"(?i)(key|secret|token|passw|pwd|dsn|conn|database_url|_uri$)")

_PATTERNS = [
    (r"sk-[A-Za-z0-9_\-]{8,}|hk-[A-Za-z0-9_\-]{20,}|hf_[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}", "[SECRET]"),
    (r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+", "[SECRET]"),
    (r"(?i)bearer\s+[A-Za-z0-9._\-]{10,}", "[SECRET]"),
    (r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token)(\s*[=:]\s*)[^\s'\",;}]+", r"\1\2[SECRET]"),
    (r"(?i)\b(jdbc:[\w:]+|postgres(?:ql)?|mysql|oracle(?:\+\w+)?|bolt|neo4j(?:\+s)?|mongodb(?:\+srv)?|redis):[^\s'\"]+", "[DB_URL]"),
    (r"(?:https?://|git@)(?:[^\s/'\"]*@)?github\.com[^\s'\"]*", "[GIT_URL]"),
    # 앞이 같은 종류의 글자면 시작하지 않는다(공백 없는 긴 문자열에서 시간이 길이의 제곱으로 늘지 않게).
    (r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[EMAIL]"),
    (r"(?<![0-9A-Za-z])01[016789][- ]?\d{3,4}[- ]?\d{4}(?![0-9A-Za-z])", "[PHONE]"),
    (r"(?<![0-9A-Za-z])\d{6}-[1-4]\d{6}(?![0-9A-Za-z])", "[RRN]"),
    # 따옴표 안의 경로는 공백을 포함할 수 있으므로 따옴표까지 지운다.
    (r"(?<=['\"])(?:[A-Za-z]:[\\/]|/(?:home|Users|mnt)/)[^'\"\r\n]*", "[PATH]"),
    (r"(?i)(?<![A-Za-z])(?:file:/{2,})?[A-Z]:[\\/][^\s'\",;)\]}]*", "[PATH]"),
    (r"(?<![\w.])/(?:home|Users|mnt)/[^\s'\",;)\]}]+", "[PATH]"),
]
_PATTERNS = [(re.compile(p), r) for p, r in _PATTERNS]

_state = {"root": None, "terms": [], "keep_message": False}


def mask_text(text: str) -> str:
    """문자열 하나를 마스킹한다. 프로젝트 루트 아래 경로는 상대 경로로 바꾼다."""
    root = _state["root"]
    if root:
        # 원본, 슬래시, JSON 이스케이프(\\) 세 가지 표기를 모두 처리한다.
        for form in (str(root).replace("\\", "\\\\"), str(root), root.as_posix()):
            text = re.sub(re.escape(form) + r"(?:\\\\|\\|/)?", "", text, flags=re.IGNORECASE)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    for term in _state["terms"]:
        text = re.sub(re.escape(term), "[REDACTED]", text, flags=re.IGNORECASE)
    return text


def mask(value):
    """dict·list 를 재귀로 따라가며 문자열을 마스킹한다. 알 수 없는 객체는 문자열로 바꿔 처리한다."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {mask_text(str(k)): "[SECRET]" if _SENSITIVE_ENV.search(str(k)) and isinstance(v, str) else mask(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [mask(v) for v in value]
    return mask_text(str(value))


def _relative_file(filename: str) -> str:
    """stack frame 의 파일 경로를 개인정보 없는 표기로 바꾼다."""
    path = filename.replace("\\", "/")
    root = _state["root"].as_posix() + "/"
    if "site-packages/" in path:
        return "<site-packages>/" + path.split("site-packages/", 1)[1]
    if path.lower().startswith(root.lower()):
        return path[len(root):]
    if path.startswith("<"):
        return path
    return "<external>/" + path.rsplit("/", 1)[-1]


def safe_stacktrace(error: BaseException) -> str:
    """예외 연쇄를 종류·상대 경로·줄 번호·함수명만으로 다시 만든다. 소스 줄은 넣지 않는다."""
    lines, seen = [], set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        lines.append(type(error).__name__ + (f": {mask_text(str(error))}" if _state["keep_message"] else ""))
        for frame in traceback.extract_tb(error.__traceback__):
            lines.append(f'  File "{_relative_file(frame.filename)}", line {frame.lineno}, in {frame.name}')
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return "\n".join(lines)


def _sanitize_span(span):
    """span 종료 직전에 호출된다. 루트 span 이면 Trace 태그·메타데이터도 정리한다."""
    from opentelemetry.trace import Status

    from mlflow.tracing.trace_manager import InMemoryTraceManager

    otel = span._span
    for key, value in list(span.attributes.items()):
        if key.startswith("mlflow.") and key not in ("mlflow.spanInputs", "mlflow.spanOutputs"):
            continue
        span.set_attribute(key, mask(value))
    otel._name = mask_text(otel._name)
    for event in otel._events:
        attributes = dict(event.attributes or {})
        event._attributes = {k: mask(v) for k, v in attributes.items()}
    status = otel._status
    if status.description:
        if _state["keep_message"]:
            description = mask_text(status.description)
        else:
            # 자동 추적은 접두어 없이 메시지만 넣기도 하므로 문자열을 자르지 않고 통째로 바꾼다.
            types = [e.attributes.get("exception.type") for e in otel._events if e.name == "exception"]
            description = str(types[-1]) if types and types[-1] else "[REMOVED]"
        otel._status = Status(status.status_code, description)
    if span.parent_id is None:
        with InMemoryTraceManager.get_instance().get_trace(span.trace_id) as trace:
            if trace is not None:
                for store in (trace.info.trace_metadata, trace.info.tags):
                    for key, value in list(store.items()):
                        if key.startswith("mlflow.trace.") and key not in ("mlflow.trace.user", "mlflow.trace.session"):
                            continue
                        if isinstance(value, str) and key not in ("mlflow.traceInputs", "mlflow.traceOutputs"):
                            store[key] = mask_text(value)


def _patch_span_pipeline():
    """span 처리 지점을 감싼다. 안전장치는 사용자 processor 뒤에 항상 마지막으로 실행된다.

    mlflow.tracing.configure() 로 등록하면 set_experiment()/set_tracking_uri() 가 설정을 초기화해
    마스킹이 조용히 사라지므로 설정 객체를 거치지 않는다. 마스킹이 실패하면 내용을 버린다.
    """
    from mlflow.entities import span as span_module

    original = span_module.apply_span_processors

    def apply_then_sanitize(span):
        original(span)
        try:
            _sanitize_span(span)
        except Exception as error:
            _logger.warning("safe_mlflow 마스킹 실패, span 내용을 버린다: %s", type(error).__name__)
            for key in list(span.attributes):
                if not key.startswith("mlflow.") or key in ("mlflow.spanInputs", "mlflow.spanOutputs"):
                    span.set_attribute(key, "[SANITIZE_FAILED]")
            span._span._events = []
            span._span._name = "[SANITIZE_FAILED]"
            span._span._status = type(span._span._status)(span._span._status.status_code)

    span_module.apply_span_processors = apply_then_sanitize


def _patch_client():
    """Run 태그·파라미터·artifact 가 지나가는 클라이언트 공통 지점을 감싼다."""
    from mlflow.entities import Param, RunTag
    from mlflow.tracking._tracking_service.client import TrackingServiceClient as C

    originals = {n: getattr(C, n) for n in
                 ("create_run", "log_batch", "log_param", "set_tag", "log_artifact", "log_artifacts")}

    def value_of(key, value):
        return "[SECRET]" if _SENSITIVE_ENV.search(key) else mask_text(str(value))

    def create_run(self, experiment_id, start_time=None, tags=None, run_name=None):
        tags = {k: value_of(k, v) for k, v in (tags or {}).items()}
        return originals["create_run"](self, experiment_id, start_time, tags,
                                       mask_text(run_name) if run_name else run_name)

    def log_batch(self, run_id, metrics=(), params=(), tags=(), *args, **kwargs):
        params = [Param(p.key, value_of(p.key, p.value)) for p in params]
        tags = [RunTag(t.key, value_of(t.key, t.value)) for t in tags]
        return originals["log_batch"](self, run_id, metrics, params, tags, *args, **kwargs)

    def log_param(self, run_id, key, value, *args, **kwargs):
        return originals["log_param"](self, run_id, key, value_of(key, value), *args, **kwargs)

    def set_tag(self, run_id, key, value, *args, **kwargs):
        return originals["set_tag"](self, run_id, key, value_of(key, value), *args, **kwargs)

    def clean_copy(source: Path, target: Path):
        if source.suffix.lower() not in _TEXT_SUFFIXES:
            raise ValueError(f"텍스트가 아닌 artifact 는 올리지 않는다: {source.name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        # utf-8 이 아니면 예외가 난다. 검사하지 못한 파일은 올리지 않는다.
        target.write_text(mask_text(source.read_text(encoding="utf-8")), encoding="utf-8")

    def log_artifact(self, run_id, local_path, artifact_path=None):
        temp = Path(tempfile.mkdtemp())
        try:
            source = Path(local_path)
            clean_copy(source, temp / mask_text(source.name))
            return originals["log_artifact"](self, run_id, str(temp / mask_text(source.name)), artifact_path)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    def log_artifacts(self, run_id, local_dir, artifact_path=None):
        temp = Path(tempfile.mkdtemp())
        try:
            base = Path(local_dir)
            for source in base.rglob("*"):
                if source.is_file():
                    clean_copy(source, temp / mask_text(source.relative_to(base).as_posix()))
            return originals["log_artifacts"](self, run_id, str(temp), artifact_path)
        finally:
            shutil.rmtree(temp, ignore_errors=True)

    for function in (create_run, log_batch, log_param, set_tag, log_artifact, log_artifacts):
        setattr(C, function.__name__, function)


def _patch_assessments():
    """assessment(평가 점수·scorer 오류)는 span 을 거치지 않으므로 직렬화 지점에서 정리한다.

    stack_trace 는 완성된 문자열이라 안전하게 다시 만들 수 없어 버린다. value 는 마스킹하지 않는다.
    """
    from mlflow.entities.assessment import Assessment
    from mlflow.entities.assessment_error import AssessmentError

    error_to_proto, error_to_dict = AssessmentError.to_proto, AssessmentError.to_dictionary
    assessment_to_proto = Assessment.to_proto

    def clean(error):
        message = error.error_message
        if message:
            message = mask_text(message) if _state["keep_message"] else "[REMOVED]"
        return AssessmentError(error.error_code, message, None)

    def to_proto(self):
        proto = assessment_to_proto(self)
        if proto.rationale:
            proto.rationale = mask_text(proto.rationale)
        for key in list(proto.metadata):
            proto.metadata[key] = mask_text(proto.metadata[key])
        return proto

    AssessmentError.to_proto = lambda self: error_to_proto(clean(self))
    AssessmentError.to_dictionary = lambda self: error_to_dict(clean(self))
    Assessment.to_proto = to_proto


def install(project_root, project: str, extra_terms=(), keep_exception_message: bool = False):
    """안전장치를 설치하고 mlflow 모듈을 돌려준다.

    project_root 아래 경로는 상대 경로로 남는다. project 는 사용자 이름 대신 기록할 라벨이다.
    keep_exception_message=True 면 마스킹한 예외 메시지를 남긴다(개인정보가 섞이지 않는 프로젝트만).
    버전이 다르면 RuntimeError 를 던진다. 안전장치 없이 조용히 기록하지 않기 위해서다.
    """
    os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
    os.environ["DO_NOT_TRACK"] = "true"
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    # MLflow 가 출력하는 이모지가 cp949 콘솔에서 예외를 내는 것을 막는다.
    os.environ["MLFLOW_SUPPRESS_PRINTING_URL_TO_STDOUT"] = "true"
    # 환경변수 컨텍스트는 기본 컨텍스트보다 뒤에 적용되어 계정명·실행 경로를 덮는다.
    os.environ["MLFLOW_RUN_CONTEXT"] = json.dumps({
        "mlflow.user": project,
        "mlflow.source.name": project,
        "mlflow.source.git.repoURL": "-",
    })

    import mlflow

    if mlflow.__version__ != SUPPORTED_VERSION:
        raise RuntimeError(f"safe_mlflow 는 {SUPPORTED_VERSION} 에서만 검증했다: {mlflow.__version__}")
    if _state["root"] is not None:
        return mlflow

    home = Path.home()
    terms = {t for t in (os.getenv("USERNAME"), os.getenv("USER"), os.getenv("COMPUTERNAME"), home.name,
                         *extra_terms) if t and len(t) >= 3}
    terms |= {v for k, v in os.environ.items()
              if _SENSITIVE_ENV.search(k) and len(v) >= 8 and k != "MLFLOW_TRACKING_URI"}
    _state.update(root=Path(project_root).resolve(), keep_message=keep_exception_message,
                  terms=sorted(terms, key=len, reverse=True))

    # Trace 의 Git 메타데이터는 작업 폴더에서 직접 읽어 환경변수 컨텍스트를 덮으므로 함수도 바꾼다.
    from mlflow.tracing.utils import environment

    original_git = environment._resolve_git_metadata

    def git_without_url():
        return {**original_git(), "mlflow.source.git.repoURL": "-"}

    environment._resolve_git_metadata = git_without_url

    from mlflow.entities.span_event import SpanEvent

    def from_exception(cls, exception):
        return cls(name="exception", attributes={
            "exception.type": type(exception).__name__,
            "exception.message": mask_text(str(exception)) if _state["keep_message"] else "[REMOVED]",
            "exception.stacktrace": safe_stacktrace(exception),
        })

    SpanEvent.from_exception = classmethod(from_exception)
    _patch_client()
    _patch_assessments()
    _patch_span_pipeline()
    return mlflow
