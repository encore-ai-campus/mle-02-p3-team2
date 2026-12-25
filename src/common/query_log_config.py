"""프로젝트가 함께 쓰는 ``.env`` 로딩과 SQL/Cypher 터미널 로그 설정.

어떤 값을 켤지는 각 프로젝트가 정하고, 이 모듈은 환경변수 판정과 표준 ``logging`` 설정만 맡는다.
로그 형식과 DB 실행은 바꾸지 않는다.
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import logging
import os
import re
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from logging.handlers import RotatingFileHandler

QUERY_LOG_ON_VALUES = frozenset({"1", "true", "yes", "on"})
# common 세션이 쓰는 logger 이름. 다른 프로젝트 이름을 하드코딩하지 않고 이 패키지 이름을 기준으로 만든다
# (아카이브 개선 2026-11-28, 예: common.sql / common.neo4j).
# PostgresDbSession 은 <root>.sql, OracleDbSession 은 그 하위 <root>.sql.oracle, Neo4jDbSession 은 <root>.neo4j 를 쓴다.
COMMON_LOGGER_ROOT = __name__.rpartition(".")[0] or "common"
SQL_LOGGER_NAME = f"{COMMON_LOGGER_ROOT}.sql"
NEO4J_LOGGER_NAME = f"{COMMON_LOGGER_ROOT}.neo4j"
QUERY_LOGGER_NAMES = (SQL_LOGGER_NAME, NEO4J_LOGGER_NAME)
QUERY_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"
_HANDLER_MARK = "common_query_log"                                                                                                                               # 이 모듈이 붙인 handler 표시
_FILE_HANDLER_MARK = "common_sql_file_log"
CYPHER_FILE_LOGGER_NAME = f"{COMMON_LOGGER_ROOT}.cypher_file"
_CYPHER_FILE_HANDLER_MARK = "common_cypher_file_log"


REPLAY_EXTENSIONS = frozenset({".sql", ".cypher"})                                                                                                                  # 회전 뒤에도 확장자를 유지할 재실행 파일 확장자


def keep_extension_namer(default_name: str) -> str:
    """회전 파일 이름을 ``replay.sql.1`` 대신 ``replay.1.sql`` 로 만든다(SQL Developer·Neo4j Browser 에서 바로 열기 위함).

    ``RotatingFileHandler`` 가 만든 기본 이름의 마지막 ``.<번호>`` 를 확장자 앞으로 옮긴다. 번호 꼬리가 없으면 그대로 둔다.
    """
    path = Path(default_name)
    number = path.suffix[1:]
    inner = Path(path.stem)
    if number.isdigit() and inner.suffix.lower() in REPLAY_EXTENSIONS:
        return str(path.with_name(f"{inner.stem}.{number}{inner.suffix}"))
    return default_name


def make_rotating_handler(path: Path, max_bytes: int, backup_count: int) -> RotatingFileHandler:
    """UTF-8 회전 파일 handler. ``.sql``·``.cypher`` 파일만 회전 후에도 확장자를 유지하고 그 밖의 이름(``.log`` 등)은 기존 방식 그대로다."""
    handler = RotatingFileHandler(path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
    if path.suffix.lower() in REPLAY_EXTENSIONS:
        handler.namer = keep_extension_namer
    return handler


def attach_cypher_file_handler(file_path: str | Path, *, max_bytes: int = 10 * 1024 * 1024,
                               backup_count: int = 5) -> None:
    """Cypher 재실행 파일을 터미널 로그와 독립적으로 설정한다."""
    target = logging.getLogger(CYPHER_FILE_LOGGER_NAME)
    target.setLevel(logging.INFO)
    target.propagate = False
    if any(getattr(handler, _CYPHER_FILE_HANDLER_MARK, False) for handler in target.handlers):
        return
    path = Path(file_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = make_rotating_handler(path, max_bytes, backup_count)
    handler.setFormatter(CypherFileFormatter("// %(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    setattr(handler, _CYPHER_FILE_HANDLER_MARK, True)
    target.addHandler(handler)
    _start_current_request("cypher")


class CypherFileFormatter(logging.Formatter):
    """요청 시작·종료 블록은 이미 만든 ``//`` 주석 그대로 쓰고, 나머지는 기존 ``// 시각 메시지`` 형식을 쓴다."""

    def format(self, record: logging.LogRecord) -> str:
        if getattr(record, "request_block", False):
            return record.getMessage()
        return super().format(record)


class SqlFileFormatter(logging.Formatter):
    """SQL 본문은 그대로 두고 실행 정보는 SQL 주석으로 기록한다."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if getattr(record, "request_block", False):                                                                                                              # 요청 시작·종료 블록은 이미 ``--`` 주석이다
            return message
        timestamp = self.formatTime(record, "%Y-%m-%d %H:%M:%S")
        if getattr(record, "sql_file_replay", False):
            return f"-- {timestamp} QUERY [{record.sql_statement_id}]{getattr(record, 'sql_request_suffix', '')}\n-- {'=' * 72}\n{message}\n;\n-- {'=' * 72}\n"
        return f"-- {timestamp} " + message.replace("\n", "\n-- ")


# region 1. 저장소 환경변수
def project_root() -> Path:
    """현재 작업 디렉터리와 무관하게 .git 또는 .env가 있는 저장소 루트를 찾는다."""
    package_dir = Path(__file__).resolve().parent
    for candidate in package_dir.parents:
        if (candidate / ".git").exists() or (candidate / ".env").is_file():
            return candidate
    return package_dir.parent


def load_project_environment() -> None:
    """저장소의 .env를 읽되 이미 설정된 프로세스 환경변수는 덮어쓰지 않는다."""
    from dotenv import load_dotenv

    env_file = project_root() / ".env"
    if env_file.is_file():
        load_dotenv(env_file, override=False)


def is_local_dev() -> bool:
    """저장소 루트에 ``.env`` 가 있으면 로컬 개발 환경으로 본다(``.env`` 는 커밋하지 않으므로 Cloud에는 없다)."""
    return (project_root() / ".env").is_file()


# endregion
# region 2. 쿼리 로그 스위치와 handler
def query_log_switch(env_names: tuple[str, ...], default: bool = False) -> bool:
    """환경변수를 순서대로 보고 처음 값이 있는 변수로 판정한다. 모두 비어 있으면 ``default``.

    Args:
        env_names (tuple[str, ...]): 우선순위가 높은 순서의 환경변수 이름.
        default (bool): 모든 환경변수가 비어 있을 때의 값.

    Returns:
        bool: ``1``·``true``·``yes``·``on`` 이면 True, 그 밖의 값이면 False.
    """
    for name in env_names:
        raw = os.getenv(name, "").strip().lower()
        if raw:
            return raw in QUERY_LOG_ON_VALUES
    return default


def attach_query_log_handlers(*, terminal: bool = True, file: bool = True,
                              file_path: str | Path | None = None,
                              max_bytes: int = 10 * 1024 * 1024, backup_count: int = 5) -> None:
    """공통 SQL/Cypher logger를 INFO 레벨로 터미널(stderr)에 출력한다.

    Streamlit은 위젯 조작마다 스크립트를 다시 실행하므로 handler는 logger마다 한 번만 붙인다.
    상위 logger로 전파하지 않아 같은 줄이 두 번 찍히지 않게 한다.
    """
    for name in QUERY_LOGGER_NAMES:
        logger = logging.getLogger(name)
        existing = [handler for handler in logger.handlers if getattr(handler, _HANDLER_MARK, False)]
        if not terminal:
            for handler in existing:
                logger.removeHandler(handler)
                handler.close()
            if name == NEO4J_LOGGER_NAME:
                if existing:
                    logger.setLevel(logging.NOTSET)
                    logger.propagate = True
                continue
        logger.setLevel(logging.INFO)
        if terminal and not existing:
            handler = logging.StreamHandler(sys.stderr)
            handler.setFormatter(logging.Formatter(QUERY_LOG_FORMAT))
            handler.addFilter(lambda record: not getattr(record, "sql_file_replay", False) and not getattr(record, "request_block", False))
            setattr(handler, _HANDLER_MARK, True)
            logger.addHandler(handler)
        logger.propagate = False
    logger = logging.getLogger(SQL_LOGGER_NAME)
    file_handlers = [handler for handler in logger.handlers if getattr(handler, _FILE_HANDLER_MARK, False)]
    if not file:
        for handler in file_handlers:
            logger.removeHandler(handler)
            handler.close()
    elif not file_handlers:
        path = Path(file_path) if file_path is not None else project_root() / "logs" / "sql.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = make_rotating_handler(path, max_bytes, backup_count)
        handler.setFormatter(SqlFileFormatter())
        handler.addFilter(lambda record: getattr(record, "sql_file_replay", False) or not record.getMessage().startswith("QUERY ["))
        setattr(handler, _FILE_HANDLER_MARK, True)
        logger.addHandler(handler)
    if file:
        _start_current_request("sql")


def detach_query_log_handlers() -> None:
    """``attach_query_log_handlers`` 가 켠 logger만 표준 기본값으로 되돌린다.

    붙인 적이 없는 최초 실행에서는 아무것도 바꾸지 않아, CLI가 직접 정한 logger 레벨을 건드리지 않는다.
    """
    for name in QUERY_LOGGER_NAMES:
        logger = logging.getLogger(name)
        handlers = [handler for handler in logger.handlers if getattr(handler, _HANDLER_MARK, False) or getattr(handler, _FILE_HANDLER_MARK, False)]
        if not handlers:
            continue
        for handler in handlers:
            logger.removeHandler(handler)
            handler.close()
        logger.setLevel(logging.NOTSET)
        logger.propagate = True

# endregion
# region 2-1. 터미널 로그 설정 (CLI·Streamlit 공통, 업무 패키지가 명시적으로 호출)
TERMINAL_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
TERMINAL_LOG_DATE_FORMAT = "%H:%M:%S"
_TERMINAL_HANDLER_MARK = "common_terminal_log"
NOISY_LIBRARY_LOGGERS = ("httpx", "httpcore", "openai", "nemoguardrails", "langfuse", "neo4j", "langchain", "langchain_core",
                         "langchain_openai", "langgraph", "urllib3", "asyncio", "opentelemetry", "fastembed", "hpack")        # 기본에서 WARNING 이상만 보일 외부 라이브러리 logger


def terminal_log_level(env_name: str = "LOG_LEVEL", default: str = "INFO") -> int:
    """환경변수의 로그 수준 이름(DEBUG·INFO·WARNING·ERROR)을 숫자로 바꾼다. 비었거나 알 수 없는 값은 ``default`` 를 쓴다."""
    for text in (os.getenv(env_name, "").strip().upper(), default.upper()):
        level = logging.getLevelName(text)
        if isinstance(level, int):
            return level
    return logging.INFO


def configure_terminal_logging(app_logger_names: tuple[str, ...], *, env_name: str = "LOG_LEVEL", default: str = "INFO") -> int:
    """업무 패키지의 진행 로그만 터미널에 읽기 쉽게 보이도록 logging 을 설정하고 적용한 수준을 반환한다.

    - ``app_logger_names`` 의 logger 는 설정한 수준(기본 INFO)으로 출력한다.
    - 환경변수 ``env_name``(기본 ``LOG_LEVEL``)이 ``DEBUG`` 이면 외부 라이브러리 INFO·DEBUG 로그도 모두 출력한다.
    - 그 밖의 수준에서는 ``NOISY_LIBRARY_LOGGERS`` 를 WARNING 으로 올려 HTTP 요청·NeMo 내부 이벤트를 숨긴다. 경고와 오류는 숨기지 않는다.
    - 같은 프로세스에서 여러 번 불러도(Streamlit 재실행) handler 는 하나만 둔다. 명시적으로 호출한 곳에서만 적용되고
      Common 의 다른 사용처(Steam·카드·PostgreSQL)에는 영향이 없다.
    """
    level = terminal_log_level(env_name, default)
    debug = level <= logging.DEBUG
    root = logging.getLogger()
    handler = next((item for item in root.handlers if getattr(item, _TERMINAL_HANDLER_MARK, False)), None)
    if handler is None:
        handler = logging.StreamHandler(sys.stderr)
        setattr(handler, _TERMINAL_HANDLER_MARK, True)
        root.addHandler(handler)
    handler.setFormatter(logging.Formatter(TERMINAL_LOG_FORMAT, datefmt=TERMINAL_LOG_DATE_FORMAT))
    handler.setLevel(logging.DEBUG if debug else logging.INFO)
    root.setLevel(level if debug else logging.WARNING)                                                                         # 앱 밖 logger 는 WARNING 이상만(DEBUG 설정 때는 모두)
    for name in app_logger_names:
        logging.getLogger(name).setLevel(level)
    for name in NOISY_LIBRARY_LOGGERS:
        logging.getLogger(name).setLevel(logging.NOTSET if debug else logging.WARNING)
    return level


def format_request_start(request_id: str, mode: str, question: str | None = None) -> str:
    """터미널에 보여 줄 요청 시작 한 줄. 질문은 ``safe_question_text`` 규칙으로 40자까지만 보인다."""
    text = _safe_question(question)
    if text and len(text) > 40:
        text = text[:40] + "…"
    return f"요청 시작 REQUEST_ID={request_id} 모드={mode}" + (f" 질문: {text}" if text else "")


def format_request_summary(*, request_id: str, status: str, total_seconds: float, agents: list[dict] | tuple = (),
                           guard_checks: list[dict] | tuple = (), verification: list[dict] | tuple = (),
                           recovery: str | None = None, query_kind: str = "", query_calls: int = 0,
                           query_seconds: float = 0.0, log_dir: str | Path | None = None, log_files: tuple[str, ...] = (),
                           trace_id: str | None = None, trace_tool: str = "Langfuse") -> str:
    """터미널에 보여 줄 요청 종료 요약(여러 줄). 값이 없는 항목은 줄을 만들지 않는다.

    Supervisor 의 Agent 배정 순서와 Agent별 시간, Guardrails·Verification 결과와 복구, SQL·Cypher 실행 건수와 시간,
    전체 응답 시간, 상세 로그 파일 위치를 한 번에 보여 준다. 질문·답변·근거 원문은 넣지 않는다.
    """
    lines = [f"요청 종료 REQUEST_ID={request_id} 상태={status} 전체 {total_seconds:.1f}s"]
    if agents:
        lines.append("  Agent 배정·시간: " + " → ".join(f"{item['agent']} {float(item['seconds']):.1f}s" for item in agents))
    if guard_checks:
        lines.append("  Guardrails: " + " · ".join(f"{item['check']} {item['status']} {float(item['seconds']):.1f}s" for item in guard_checks))
    if verification:
        lines.append("  Verification: " + " → ".join(str(item.get("verdict")) for item in verification)
                     + (f" (복구: {recovery})" if recovery else " (복구 없음)"))
    if query_kind:
        lines.append(f"  {query_kind}: {query_calls}건 {query_seconds:.1f}s")
    if log_dir:
        lines.append(f"  상세 로그: {log_dir}" + (f" ({', '.join(log_files)})" if log_files else ""))
    if trace_id:
        lines.append(f"  {trace_tool} Trace: {trace_id}")
    return "\n".join(lines)


def safe_question_text(question: str | None) -> str | None:
    """터미널·파일 로그에 한 줄로 보여 줄 질문(민감 정보 가능성이 있으면 생략 문구). ``log_request`` 의 QUESTION 과 같은 규칙이다."""
    return _safe_question(question)


# endregion


# region 3. 요청 단위 로그 구분 (REQUEST START / END)
@dataclass
class RequestLog:
    """질문(검색) 요청 한 건의 로그 정보. 요청마다 새로 만들어지며 쿼리 순번은 SQL·Cypher 파일별로 센다."""

    request_id: str                                                                                                                                              # 요청 구분자 (같은 파일에 여러 요청이 섞여도 이 값으로 구분)
    project: str
    module: str
    mode: str
    question: str | None                                                                                                                                         # None 이면 기록하지 않는다
    started_at: datetime = field(default_factory=datetime.now)
    started: float = field(default_factory=perf_counter)
    counts: dict[str, int] = field(default_factory=lambda: {"sql": 0, "cypher": 0})                                                                              # 파일별 쿼리 실행 순번 마지막 값
    started_kinds: set[str] = field(default_factory=set)                                                                                                         # START 를 이미 기록한 파일 종류
    error_type: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


_current_request: contextvars.ContextVar[RequestLog | None] = contextvars.ContextVar("common_query_request", default=None)
_REQUEST_RULE = "=" * 72
_COMMENT = {"sql": "--", "cypher": "//"}                                                                                                                         # 파일 종류별 주석 기호


def _file_logger(kind: str) -> logging.Logger | None:
    """요청 블록을 쓸 파일 handler 가 붙은 logger. 붙어 있지 않으면 None (그 파일에는 아무것도 쓰지 않는다)."""
    if kind == "sql":
        logger = logging.getLogger(SQL_LOGGER_NAME)
        marked = any(getattr(handler, _FILE_HANDLER_MARK, False) for handler in logger.handlers)
    else:
        logger = logging.getLogger(CYPHER_FILE_LOGGER_NAME)
        marked = any(getattr(handler, _CYPHER_FILE_HANDLER_MARK, False) for handler in logger.handlers)
    return logger if marked else None


def _write_block(kind: str, lines: list[str]) -> None:
    logger = _file_logger(kind)
    if logger is None:
        return
    mark = _COMMENT[kind]
    text = "\n".join(f"{mark} {line}" if line else mark for line in lines) + "\n"
    logger.info("%s", text, extra={"request_block": True})


def _safe_question(question: str | None) -> str | None:
    """민감 정보 가능성이 없는 질문만 한 줄로 돌려준다. 가능성이 있으면 생략 안내 문구를 돌려준다."""
    if not question:
        return None
    from .query_logger import DEFAULT_SENSITIVE_KEYS

    text = " ".join(question.split())
    lowered = text.lower()
    if (any(key in lowered for key in DEFAULT_SENSITIVE_KEYS) or re.search(r"sk-[A-Za-z0-9_-]{16,}", text)
            or re.search(r"[A-Za-z0-9+/=_-]{32,}", text) or "bearer " in lowered):
        return "<OMITTED: possible sensitive content>"
    return text if len(text) <= 200 else text[:200] + "..."


def _start_block(request: RequestLog, kind: str) -> None:
    """이 요청의 START 블록을 파일 종류별로 한 번만 쓴다. 파일 handler 가 나중에 붙어도 그때 쓴다."""
    if kind in request.started_kinds or _file_logger(kind) is None:
        return
    request.started_kinds.add(kind)
    lines = [_REQUEST_RULE, "REQUEST START", f"TIME        : {request.started_at:%Y-%m-%d %H:%M:%S}",
             f"REQUEST_ID  : {request.request_id}", f"PROJECT     : {request.project}",
             f"MODULE      : {request.module}", f"MODE        : {request.mode}"]
    question = _safe_question(request.question)
    if question:
        lines.append(f"QUESTION    : {question}")
    lines.append(_REQUEST_RULE)
    _write_block(kind, lines)


def _start_current_request(kind: str) -> None:
    """요청 중 파일 handler를 붙였으면 다음 DB 작업 전에 START를 기록한다."""
    request = _current_request.get()
    if request is not None:
        with request.lock:
            _start_block(request, kind)


def mark_request_failed(error: BaseException) -> None:
    """호출자가 예외를 오류 결과로 변환할 때 END에 기록할 예외 종류만 보관한다."""
    request = _current_request.get()
    if request is not None:
        request.error_type = type(error).__name__


def _end_block(request: RequestLog) -> None:
    elapsed = perf_counter() - request.started
    for kind in sorted(request.started_kinds):
        lines = [_REQUEST_RULE, "REQUEST END", f"TIME        : {datetime.now():%Y-%m-%d %H:%M:%S}",
                 f"REQUEST_ID  : {request.request_id}", f"QUERY_COUNT : {request.counts[kind]}",
                 f"TOTAL_ELAPSED: {elapsed:.3f}s", f"STATUS      : {'ERROR' if request.error_type else 'SUCCESS'}"]
        if request.error_type:
            lines.append(f"ERROR_TYPE  : {request.error_type}")                                                                                                  # 예외 메시지에는 비밀값이 섞일 수 있어 기록하지 않는다
        lines.append(_REQUEST_RULE)
        _write_block(kind, lines)
    request.started_kinds.clear()


@contextmanager
def log_request(project: str, module: str, mode: str, question: str | None = None) -> Iterator[RequestLog]:
    """질문(검색) 요청 한 건을 SQL·Cypher 파일 로그에서 구분한다. 예외가 나도 REQUEST END 를 남기고 예외는 그대로 전달한다.

    이미 요청 안이면 새로 시작하지 않고 바깥 요청을 그대로 쓴다. 파일 handler 가 없는 쪽에는 아무것도 쓰지 않는다.
    """
    outer = _current_request.get()
    if outer is not None:
        yield outer
        return
    request = RequestLog(uuid.uuid4().hex[:12], project, module, mode, question)
    token = _current_request.set(request)
    try:
        for kind in _COMMENT:
            _start_block(request, kind)
        yield request
    except BaseException as exc:
        mark_request_failed(exc)
        raise
    finally:
        try:
            _end_block(request)
        finally:
            _current_request.reset(token)


def logged_request(
    project: str, module: str, mode: str | Callable[[dict], str] = "", *,
    question_param: str = "question",
    sql_file: str | Path | None = None,
    cypher_file: str | Path | None = None,
):
    """함수 하나를 ``log_request`` 로 감싸는 데코레이터. 본문을 들여쓰기 없이 요청 단위로 구분할 때 쓴다.

    ``question_param`` 이름의 인자가 문자열이면 QUESTION 으로 기록한다 (민감 정보 가능성이 있으면 생략).
    ``search_only`` 인자가 있으면 MODE 뒤에 SEARCH_ONLY / ANSWER 를 붙인다.
    파일 경로를 지정하면 첫 요청이 DB에 도달하기 전 실패해도 시작과 종료를 남긴다.
    """
    def decorate(function):
        signature = inspect.signature(function)

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            try:
                bound = signature.bind_partial(*args, **kwargs)
                bound.apply_defaults()
                arguments = bound.arguments
            except TypeError:
                arguments = {}
            mode_text = mode(arguments) if callable(mode) else mode
            if "search_only" in arguments:
                mode_text = f"{mode_text} / {'SEARCH_ONLY' if arguments['search_only'] else 'ANSWER'}"
            question = arguments.get(question_param)
            with log_request(project, module, mode_text, question if isinstance(question, str) else None):
                if sql_file is not None and _file_logger("sql") is None:
                    attach_query_log_handlers(terminal=False, file_path=sql_file)
                if cypher_file is not None:
                    attach_cypher_file_handler(cypher_file)
                return function(*args, **kwargs)
        return wrapper
    return decorate


def request_query_suffix(kind: str, *, advance: bool) -> str:
    """쿼리 로그 한 건 뒤에 붙일 `` SEQ=n REQUEST_ID=...``. 요청 밖이거나 파일 로그가 꺼져 있으면 빈 문자열.

    ``advance=True`` 는 새 쿼리 실행(순번 1 증가), ``False`` 는 방금 실행한 쿼리의 결과(같은 순번)에 쓴다.
    """
    request = _current_request.get()
    if request is None or _file_logger(kind) is None:
        return ""
    with request.lock:
        _start_block(request, kind)
        if advance:
            request.counts[kind] += 1
        sequence = request.counts[kind]
    return f" SEQ={sequence} REQUEST_ID={request.request_id}" if sequence else ""


# endregion
