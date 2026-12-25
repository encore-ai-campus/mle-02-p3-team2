# 원본: simple_project_graph, sync_packages.py 로 복사
"""상세 디버그 로그: 요청 한 건을 소스 위치·차단 원인·LLM 입출력까지 처음부터 끝까지 추적합니다.

Langfuse 는 시간·토큰·구조만 보고(원문은 tracing.py 가 전송 전에 제거), performance.log·trace.jsonl 은 판정·근거 ID 만 담습니다.
이 파일이 그 빈칸(실행 위치, 차단 원인, 실제 프롬프트·원본 응답, 예외 Stack Trace)을 같은 request_id 로 이어 줍니다.

날짜 폴더(config.log_day_dir) 아래 파일 (사람이 읽는 .log 와 자동 분석용 .jsonl 을 함께 쓴다)
  execution.log / .jsonl   실행 경계(LangGraph 노드·Agent·검사 함수)의 시작·끝·시간·결과·예외 위치
  guardrails.log / .jsonl  검사·차단 원인(REGEX·LLM_JUDGE·CONTEXT_OVERFLOW 등)과 차단을 결정한 소스 위치
  prompt.log / .jsonl      LLM 에 실제로 보낸 메시지와 원본·구조화 응답, 토큰, 시간
  error.log                예외 종류·메시지·Stack Trace (기존 JSON 줄 형식 그대로 줄을 추가)
  performance.log·replay.cypher 는 기존 파일이며 이 모듈이 건드리지 않는다.

운영 규칙
- 기본은 꺼짐. 개발·디버그에서만 TRADE_DETAIL_LOG=1 로 켠다. 질문·근거 원문이 남으므로 운영에서는 켜지 않는다.
- 쓰기 전에 API 키·Bearer 토큰·이메일·전화번호·접속 문자열 비밀번호를 가린다(HS 10자리 번호는 가리지 않는다).
- 기록이 실패해도 서비스 흐름에는 영향이 없다(예외 종류만 경고로 남긴다). 꺼져 있으면 환경변수 한 번 읽는 비용뿐이다.
- 파일 하나가 TRADE_DETAIL_LOG_MAX_MB(기본 20)를 넘으면 .1 ~ .3 으로 밀어 최대 4개까지만 둔다.
- TRADE_DETAIL_LOG_KEEP_DAYS(기본 30)일이 지난 날짜 폴더에서 이 모듈이 만든 파일만 지운다(0 이면 지우지 않음). 기존 로그는 건드리지 않는다.
- TRADE_DETAIL_LOG_DIR 로 폴더를 바꿀 수 있다. 모든 파일은 UTF-8.

이 파일은 네 패키지에서 내용이 같다. 실행 경계 기록은 tracing.traced 를 쓰는 실전 패키지에서만 나온다.
"""

import contextvars
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

from .config import PROJECT_ROOT, error_log_path, log_day_dir
from .performance import append_line, call_purpose, current_record

logger = logging.getLogger(__name__)

WRITE_LOCK = threading.Lock()                                                                                           # 여러 요청이 같은 파일에 줄을 섞어 쓰지 않도록 직렬화
HAS_TRACING = importlib.util.find_spec(f"{__package__}.tracing") is not None                                            # simple·simple_graph 는 추적 모듈이 없다
OWN_FILES = ("execution.log", "execution.jsonl", "guardrails.log", "guardrails.jsonl", "prompt.log", "prompt.jsonl")   # 이 모듈이 만드는 파일(보관 정책은 이것만 지운다)
BACKUPS = 3                                                                                                             # 용량 초과 시 남기는 이전 파일 수(.1 ~ .3)
SKIP_FILES = {"detail_log.py", "tracing.py"}                                                                            # 호출 경로·위치에서 건너뛸 도우미 파일
purged_days: set[date] = set()                                                                                          # 오늘 보관 정책을 이미 실행했는지(프로세스당 하루 한 번)

current_agent: contextvars.ContextVar[str | None] = contextvars.ContextVar("trade_detail_agent", default=None)         # 지금 실행 중인 Agent 이름
current_node: contextvars.ContextVar[str | None] = contextvars.ContextVar("trade_detail_node", default=None)           # 지금 실행 중인 LangGraph 노드·검사 이름

# 가림 규칙. 순서대로 적용한다. HS 번호(10자리 이하, 점 구분)는 어느 규칙에도 걸리지 않게 만들었다.
MASK_RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{16,}"), "[API_KEY]"),                                                               # OpenAI 형식 키
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"), "Bearer [TOKEN]"),                                               # Authorization 헤더 토큰
    (re.compile(r"(?i)\b(api[_-]?key|secret|password|passwd|token)\b(\s*[=:]\s*)\S+"), r"\1\2[SECRET]"),                # 키=값 형태의 비밀
    (re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+@"), "[CREDENTIAL]@"),                                                     # URL·DSN 안의 사용자:비밀번호@
    (re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+"), "[EMAIL]"),                                                        # 이메일
    (re.compile(r"(?<!\d)01[016-9][-.\s]\d{3,4}[-.\s]\d{4}(?!\d)"), "[PHONE]"),                                         # 구분자가 있는 휴대전화
    (re.compile(r"(?<!\d)01[016-9]\d{8}(?!\d)"), "[PHONE]"),                                                            # 구분자 없는 11자리 휴대전화(HS 는 최대 10자리라 겹치지 않음)
    (re.compile(r"(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)"), "[PHONE]"),                                                    # 지역번호 전화
]


# ==============================================================
# 상세 로그를 켠 상태인지 매번 환경변수에서 읽는다 (실행 중 설정 변경과 시험을 단순하게 하기 위해 캐시하지 않음)
# ==============================================================
def enabled() -> bool:
    return os.getenv("TRADE_DETAIL_LOG", "").lower() in ("1", "true", "yes", "on")


# ==============================================================
# 문자열·목록·사전 안의 비밀·개인정보 패턴을 가린다. 문자열이 아닌 값은 그대로 둔다.
# ==============================================================
def mask(text: str) -> str:
    for pattern, replacement in MASK_RULES:
        text = pattern.sub(replacement, text)
    return text


def mask_value(value: object) -> object:
    if isinstance(value, str):
        return mask(value)

    if isinstance(value, dict):
        return {key: mask_value(item) for key, item in value.items()}

    if isinstance(value, (list, tuple)):
        return [mask_value(item) for item in value]
    return value


# ==============================================================
# 소스 위치: 프로젝트 루트 기준 상대 경로, 클래스를 포함한 함수 이름, 줄 번호
# ==============================================================
def relative_path(filename: str) -> str:
    try:
        return Path(filename).resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return filename                                                                                                 # 프로젝트 밖(라이브러리) 파일은 경로 그대로


def is_project_file(filename: str) -> bool:
    return relative_path(filename).startswith("src/") and Path(filename).name not in SKIP_FILES


def location(depth: int = 1) -> dict:
    """이 함수를 부른 코드(depth=1) 또는 그 위(depth=2...)의 소스 위치."""
    frame = sys._getframe(depth)
    return {"file": relative_path(frame.f_code.co_filename), "function": frame.f_code.co_qualname, "line": frame.f_lineno,
            "module": frame.f_globals.get("__name__")}


def call_path(depth: int = 2, limit: int = 10) -> list[str]:
    """호출한 곳에서 바깥쪽으로 프로젝트 소스 프레임만 모은 호출 경로(가까운 순)."""
    path: list[str] = []
    frame = sys._getframe(depth)

    while frame is not None and len(path) < limit:

        if is_project_file(frame.f_code.co_filename):
            path.append(f"{relative_path(frame.f_code.co_filename)}:{frame.f_lineno} {frame.f_code.co_qualname}")
        frame = frame.f_back
    return path


# ==============================================================
# 오류를 원인 유형으로 분류한다. 정상적인 규칙 차단과 달리 프로그램·외부 API 문제만 여기로 온다.
#   API_ERROR(외부 API·시간 초과), CONTEXT_OVERFLOW(입력 길이 초과), STRUCTURED_OUTPUT(구조화 응답 해석 실패), EXCEPTION(그 밖의 코드 예외)
# ==============================================================
def classify_error(error: BaseException) -> str:
    names = {cls.__name__ for cls in type(error).__mro__}
    text = str(error).lower()

    if "context_length" in text or "maximum context" in text or "too long" in text:
        return "CONTEXT_OVERFLOW"

    if names & {"ValidationError", "OutputParserException", "JSONDecodeError"}:
        return "STRUCTURED_OUTPUT"

    if names & {"APIError", "APIConnectionError", "APITimeoutError", "RateLimitError", "AuthenticationError", "TimeoutError",
                "HTTPError", "ConnectError", "ReadTimeout", "BadRequestError", "InternalServerError"}:
        return "API_ERROR"
    return "EXCEPTION"


# ==============================================================
# 현재 요청의 Langfuse Trace ID. 기록에 있으면 그것을, 없고 추적 모듈이 있으면 Langfuse client 에서 읽는다.
# ==============================================================
def current_trace_id() -> str | None:
    record = current_record.get()

    if record is not None and getattr(record, "trace_id", None):                                            # simple·simple_graph 기록에는 trace_id 가 없음
        return record.trace_id

    if not HAS_TRACING:
        return None

    try:
        return importlib.import_module(f"{__package__}.tracing").current_trace_id()                           # 추적 모듈이 있는 패키지만 조회
    except Exception:
        return None


# ==============================================================
# 사람이 읽는 .log 블록 만들기: 머리 한 줄(시각·요청·Trace·순번·종류·Agent·위치) + 들여쓴 항목
#   여러 줄 문자열은 항목 이름 아래에 들여써 VS Code 에서 그대로 읽는다.
# ==============================================================
def render(line: dict) -> str:
    where = line.get("location") or {}
    head = (f"[{line['time']}] req={line.get('request_id')} trace={line.get('trace_id')} seq={line['seq']} {line['kind']}"
            f" agent={line.get('agent')} node={line.get('node')}")

    if where:
        head += f" @ {where.get('file')}:{where.get('line')} {where.get('function')}"
    rows: list[str] = [head]

    for key, value in line.items():

        if key in ("time", "request_id", "trace_id", "seq", "kind", "agent", "node", "location"):
            continue

        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, indent=2, default=str)

        text = str(value)

        if "\n" in text:
            rows.append(f"  {key}:")
            rows.extend(f"    {part}" for part in text.splitlines())
        else:
            rows.append(f"  {key}: {text}")
    return "\n".join(rows) + "\n\n"


# ==============================================================
# 파일 하나가 용량 한도를 넘었으면 .1 ~ .3 으로 밀어 낸다 (가장 오래된 것부터 덮어씀)
# ==============================================================
def rotate_if_big(path: Path) -> None:
    limit = int(float(os.getenv("TRADE_DETAIL_LOG_MAX_MB", "20")) * 1024 * 1024)

    if not path.exists() or path.stat().st_size < limit:
        return

    for number in range(BACKUPS, 0, -1):
        older = path.with_name(f"{path.name}.{number}")
        newer = path if number == 1 else path.with_name(f"{path.name}.{number - 1}")

        if newer.exists():
            newer.replace(older)


# ==============================================================
# 보관 정책: 기준 일수가 지난 날짜 폴더에서 이 모듈이 만든 파일(OWN_FILES 와 그 백업)만 지운다. 하루에 한 번만 실행.
# ==============================================================
def purge_old(base: Path) -> None:
    keep = int(os.getenv("TRADE_DETAIL_LOG_KEEP_DAYS", "30"))
    today = date.today()

    if keep <= 0 or today in purged_days or not base.parent.exists():
        return
    purged_days.add(today)
    limit = today - timedelta(days=keep)

    for folder in base.parent.iterdir():

        try:
            old = folder.is_dir() and date.fromisoformat(folder.name) < limit
        except ValueError:
            continue                                                                                                    # 날짜 폴더가 아니면 건드리지 않음

        if old:
            for item in folder.iterdir():

                if item.name.split(".log")[0] + ".log" in OWN_FILES or item.name.split(".jsonl")[0] + ".jsonl" in OWN_FILES:
                    item.unlink(missing_ok=True)


# ==============================================================
# 상세 로그 한 건을 .log(사람용)와 .jsonl(분석용)에 쓴다. 꺼져 있으면 아무것도 하지 않고, 실패해도 예외를 밖으로 내보내지 않는다.
#   kind 가 execution / guardrails / prompt 중 어느 파일로 갈지 정하는 이름이다. payload 안의 location 이 소스 위치다.
# 요청 ID·Trace ID·시각·Agent·노드·요청 안 순번(seq)을 자동으로 붙여 한 요청을 처음부터 끝까지 이을 수 있게 한다.
# ==============================================================
def write(file_kind: str, event: str, payload: dict) -> None:
    if not enabled():
        return

    try:
        record = current_record.get()
        seq = 0

        if record is not None:
            with record.lock:
                seq = getattr(record, "detail_seq", 0) + 1                                                              # 요청 안에서 상세 로그 줄의 순서
                record.detail_seq = seq
        line = {"time": datetime.now().isoformat(sep=" ", timespec="milliseconds"),
                "request_id": record.request_id if record else None, "trace_id": current_trace_id(), "seq": seq,
                "kind": event, "agent": current_agent.get(), "node": current_node.get()} | payload
        line = mask_value(line)
        folder = Path(os.environ["TRADE_DETAIL_LOG_DIR"]) if os.getenv("TRADE_DETAIL_LOG_DIR") else log_day_dir()
        text_path, json_path = folder / f"{file_kind}.log", folder / f"{file_kind}.jsonl"

        with WRITE_LOCK:
            folder.mkdir(parents=True, exist_ok=True)
            purge_old(folder)

            for path, content in ((text_path, render(line)), (json_path, json.dumps(line, ensure_ascii=False, default=str) + "\n")):
                rotate_if_big(path)

                with open(path, "a", encoding="utf-8") as file:
                    file.write(content)
    except Exception as error:
        logger.warning("상세 로그 기록 실패: %s", type(error).__name__)                                                     # 내용은 남기지 않고 종류만


# ==============================================================
# 예외를 한 번만 자세히 기록한다 (error.log 에 Stack Trace, execution 에 위치 요약).
#   최초 발생 위치: 트레이스백에서 가장 안쪽의 프로젝트 소스 프레임. 상위 호출 경로: 그보다 바깥 프레임.
#   같은 예외가 여러 실행 경계를 지나가며 중복 기록되지 않도록 표시한다.
# ==============================================================
def log_exception(error: BaseException, where: str, **info: object) -> None:
    if not enabled() or getattr(error, "_detail_logged", False):
        return

    try:
        error._detail_logged = True                                                                                     # 상위 경계에서 다시 자세히 쓰지 않음
        frames = traceback.extract_tb(error.__traceback__)
        mine = [frame for frame in frames if is_project_file(frame.filename)] or list(frames)
        origin = mine[-1] if mine else None
        stack = traceback.format_exception(type(error), error, error.__traceback__)
        detail = {"decision": "ERROR", "cause": classify_error(error), "error_type": type(error).__name__,
                  "message": str(error), "stage": where,
                  "origin": {"file": relative_path(origin.filename), "function": origin.name, "line": origin.lineno,
                             "code": origin.line} if origin else None,
                  "call_path": [f"{relative_path(frame.filename)}:{frame.lineno} {frame.name}" for frame in reversed(mine[:-1])]} | info
        write("execution", "exception", detail | {"stack_trace": "".join(stack)})
        record = current_record.get()
        folder = os.getenv("TRADE_DETAIL_LOG_DIR")
        append_line(Path(folder) / "error.log" if folder else error_log_path(), mask_value({"time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "kind": "detail_exception",
                                                 "request_id": record.request_id if record else None, "trace_id": current_trace_id(),
                                                 "stage": where, "cause": detail["cause"], "error_type": type(error).__name__,
                                                 "message": str(error), "origin": detail["origin"], "stack_trace": stack}))
    except Exception as failure:
        logger.warning("상세 예외 기록 실패: %s", type(failure).__name__)


# ==============================================================
# 실행 경계(tracing.traced)의 시작·끝 기록. begin 은 켜져 있을 때만 상태를 돌려주고, end 가 소요 시간·결과·예외를 쓴다.
#   Agent 종류의 경계는 이후 같은 흐름의 LLM·검사 기록에 agent 이름을 붙인다.
# ==============================================================
def begin(name: str, as_type: str, function: object) -> dict | None:
    if not enabled():
        return None
    code = getattr(function, "__code__", None)
    state = {"name": name, "as_type": as_type, "started": perf_counter(), "node_token": current_node.set(name),
             "agent_token": current_agent.set(name) if as_type == "agent" else None,
             "defined": {"file": relative_path(code.co_filename), "function": getattr(function, "__qualname__", name),
                         "line": code.co_firstlineno, "module": getattr(function, "__module__", None)} if code else None,
             "called_from": call_path(depth=3, limit=6)}
    write("execution", "start", {"stage": name, "as_type": as_type, "location": state["defined"], "called_from": state["called_from"]})
    return state


def end(state: dict | None, result: object, failure: BaseException | None) -> None:
    if state is None:
        return
    seconds = round(perf_counter() - state["started"], 3)
    summary: dict = {"type": type(result).__name__}

    if isinstance(result, dict):
        summary |= {key: result[key] for key in ("status", "blocked_reason", "withheld_reason") if key in result}   # 판정 상태만 요약(본문은 넣지 않음)

    if failure is not None:
        log_exception(failure, state["name"])                                                                           # 최초 경계에서만 자세히
    write("execution", "end", {"stage": state["name"], "as_type": state["as_type"], "seconds": seconds,
                               "location": state["defined"],
                               "outcome": "EXCEPTION" if failure else "OK",
                               "error_type": type(failure).__name__ if failure else None,
                               "result": None if failure else summary})
    current_node.reset(state["node_token"])

    if state["agent_token"] is not None:
        current_agent.reset(state["agent_token"])


# ==============================================================
# Guardrails 판정·차단 원인 한 건. 호출한 코드(실제 결정 지점)의 소스 위치가 자동으로 붙는다.
#   decision: PASSED(통과) / BLOCKED(정상적인 규칙·판정 차단) / ERROR(검사를 실행하지 못한 프로그램·외부 문제)
#   cause: REGEX / KEYWORD / RULE / LLM_JUDGE / VALIDATION / STRUCTURED_OUTPUT / CONTEXT_OVERFLOW / API_ERROR / EXCEPTION / UNKNOWN
# ==============================================================
def guard_event(check: str, decision: str, cause: str | None, **info: object) -> None:
    if enabled():
        write("guardrails", "guard", {"check": check, "decision": decision, "cause": cause, "location": location(2),
                                       "call_path": call_path(3, 6)} | info)


# ==============================================================
# LangChain 채팅 모델 호출마다 실제 전달 메시지와 원본 응답(구조화 응답 포함)을 prompt.log 에 남기는 callback
#   시간·토큰은 PerformanceCallback 과 같은 값이며, 요청과 호출을 잇는 purpose·model·agent 와 함께 한 건에 담는다.
#   답변 재생성·검증 재시도는 같은 purpose 의 기록이 seq 순서로 여러 개 나타난다.
# ==============================================================
class DetailLogCallback(BaseCallbackHandler):

    def __init__(self) -> None:
        self.calls: dict[UUID, dict] = {}                                                                               # 진행 중인 호출의 시작 정보(run_id 기준)

    def on_chat_model_start(self, serialized: dict, messages: list[list[BaseMessage]], *, run_id: UUID, **kwargs: object) -> None:
        if not enabled():
            return
        invocation: dict = kwargs.get("invocation_params") or {}
        self.calls[run_id] = {"started": perf_counter(), "purpose": call_purpose(invocation),
                              "model": invocation.get("model") or invocation.get("model_name"),
                              "messages": [{"role": message.type, "content": message.content} for message in messages[0]],
                              "called_from": call_path(depth=2, limit=6)}

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: object) -> None:
        call = self.calls.pop(run_id, None)

        if call is None:
            return
        message = getattr(response.generations[0][0], "message", None)
        usage: dict = getattr(message, "usage_metadata", None) or {}
        write("prompt", "llm", {"purpose": call["purpose"], "model": call["model"], "status": "SUCCESS",
                                "seconds": round(perf_counter() - call["started"], 3),
                                "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
                                "called_from": call["called_from"], "messages": call["messages"],
                                "response_text": getattr(message, "content", None),                                     # 모델 원본 문장(구조화 출력이면 보통 빈 문자열)
                                "response_structured": getattr(message, "tool_calls", None) or None})                   # 구조화 응답: 함수 호출 이름과 인자

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: object) -> None:
        call = self.calls.pop(run_id, None)

        if call is None:
            return
        write("prompt", "llm", {"purpose": call["purpose"], "model": call["model"], "status": "ERROR",
                                "cause": classify_error(error), "error_type": type(error).__name__, "message": str(error),
                                "seconds": round(perf_counter() - call["started"], 3), "called_from": call["called_from"],
                                "messages": call["messages"]})
