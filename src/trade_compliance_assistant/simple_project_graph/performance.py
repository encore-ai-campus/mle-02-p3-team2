"""요청 한 건의 성능 기록: 단계별 시간과 Neo4j·LLM·임베딩 호출 수·누적 시간을 performance.log 에 남깁니다.

기록은 요청 안의 값만 모읍니다(질문·프롬프트·답변 원문과 접속 정보는 담지 않음). 측정하지 못한 값은 만들지 않고 None 으로 둡니다.
호출 시간 합계는 병렬로 겹친 구간을 따로 줄이지 않으므로 total_seconds 보다 클 수 있습니다.
스트리밍은 쓰지 않아 최초 토큰 시간은 기록하지 않습니다. 날짜별 폴더는 config.py 의 log_day_dir 이 정합니다.
"""

import contextvars
import json
import logging
import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import perf_counter
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

from common.query_log_config import (CYPHER_FILE_LOGGER_NAME, RequestLog,
                                                        attach_cypher_file_handler, format_request_start,
                                                        format_request_summary)

from . import mlflow_trace                                              # 잰 시간을 MLflow 에도 기록 (꺼져 있으면 아무 일도 안 함)
from .config import LOG_MODULE, cypher_log_path, error_log_path, log_day_dir, performance_log_path

logger = logging.getLogger(__name__)

WRITE_LOCK = threading.Lock()                                                                                           # 여러 요청이 같은 파일에 줄을 섞어 쓰지 않도록 직렬화


# ==============================================================
# 요청 한 건의 측정값 (요청마다 새로 만들고 다른 요청과 공유하지 않는다)
# ==============================================================
@dataclass
class PerformanceRecord:
    kind: str                                                                                                           # request(사용자 질문), warm_up(앱 시작 준비), test(pytest 실행)
    request_id: str                                                                                                     # SQL·Cypher 로그의 REQUEST_ID 와 같은 값
    started_at: datetime = field(default_factory=datetime.now)                                                          # 사람이 읽는 시작 시각
    started: float = field(default_factory=perf_counter)                                                                # 전체 시간 계산용 단조 증가 타이머 시작점
    lock: threading.Lock = field(default_factory=threading.Lock)                                                        # 병렬 검색 스레드가 같은 기록을 갱신할 때 보호
    stages: dict[str, float] = field(default_factory=dict)                                                              # Controller 단계별 경과 시간(초)
    agents: list[dict] = field(default_factory=list)                                                                    # Agent 노드별 실행 시간(초)
    verification: list[dict] = field(default_factory=list)                                                              # Verification 판정 이력(터미널 요약용, 파일에는 trace.jsonl 이 기록)
    recovery: str | None = None                                                                                         # 복구 방식(없으면 None, 터미널 요약용)
    trace_id: str | None = None                                                                                         # Langfuse Trace ID(추적을 쓰지 않으면 None)
    sql_calls: int = 0                                                                                                  # Neo4j Mapper 실행 횟수
    sql_seconds: float = 0.0                                                                                            # Neo4j 호출 누적 시간(초)
    cypher_calls: int = 0                                                                                               # Neo4j Cypher 실행 횟수
    cypher_seconds: float = 0.0                                                                                         # Neo4j 호출 누적 시간(초)
    llm_calls: int = 0                                                                                                  # 채팅 모델 호출 횟수(성공·실패 포함)
    llm_seconds: float = 0.0                                                                                            # 채팅 모델 호출 누적 시간(초)
    llm_failed: int = 0                                                                                                 # 오류로 끝난 채팅 모델 호출 수
    llm_input_tokens: int | None = None                                                                                 # API 가 알려 준 입력 토큰 합계(없으면 None)
    llm_output_tokens: int | None = None                                                                                # API 가 알려 준 출력 토큰 합계(없으면 None)
    llm_models: set[str] = field(default_factory=set)                                                                   # 응답에 적힌 모델 이름
    llm_detail: list[dict] = field(default_factory=list)                                                                # 업무용 LLM 호출 한 건마다 목적·모델·시간·토큰·상태(Guardrails 내부 호출은 guard_checks)
    embedding_calls: int = 0                                                                                            # 임베딩 호출 횟수
    embedding_seconds: float = 0.0                                                                                      # 임베딩 호출 누적 시간(초)
    embedding_tokens: int | None = None                                                                                 # API 가 알려 준 임베딩 입력 토큰 합계
    guard_checks: list[dict] = field(default_factory=list)                                                              # Guardrails 검사 한 건마다 기록(입력·문서·출력 구분, 시간·상태·내부 LLM 호출 수)


current_record: contextvars.ContextVar[PerformanceRecord | None] = contextvars.ContextVar("trade_performance", default=None)

last_request_id: str | None = None                                                                                      # 가장 최근에 시작한 요청 ID. 실패한 요청의 ID를 평가 도구가 읽는 용도(요청 안의 값은 current_record 가 담당)


# ==============================================================
# 날짜가 바뀌면 오늘 폴더의 replay.cypher 로 파일 처리기를 옮긴다 (Neo4j 전용이라 SQL 로그 파일은 만들지 않는다)
#   입력: 현재 요청 로그(START 블록을 새 파일에도 남기기 위해 사용), 시험용 날짜
#   Common 의 공개 함수만 쓰며 같은 날에는 아무것도 바꾸지 않는다.
# ==============================================================
def prepare_log_files(request: RequestLog, *, today: date | None = None) -> None:
    cypher_path: Path = cypher_log_path(today).resolve()                                                                # 오늘 날짜 폴더의 Cypher 재실행 로그
    cypher_logger = logging.getLogger(CYPHER_FILE_LOGGER_NAME)
    old = [handler for handler in cypher_logger.handlers
           if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) != cypher_path]                   # 날짜가 지난 Cypher 파일 처리기

    for handler in old:
        cypher_logger.removeHandler(handler)                                                                            # 전날 파일에는 더 쓰지 않는다
        handler.close()

    if old:
        request.started_kinds.discard("cypher")                                                                         # 날짜가 바뀐 경우에만 START 를 새 파일에 다시 남긴다

    attach_cypher_file_handler(cypher_path)                                                                             # 이미 오늘 파일이면 그대로 둔다


# ==============================================================
# 요청 측정을 시작하고 현재 실행 흐름(스레드·컨텍스트)에 연결
# ==============================================================
def start_performance(request_id: str, kind: str = "request") -> PerformanceRecord:
    record = PerformanceRecord("test" if "PYTEST_CURRENT_TEST" in os.environ and kind == "request" else kind, request_id)
    global last_request_id                                                                                              # 요청 시작 때 최근 요청 ID를 갱신
    current_record.set(record)                                                                                          # 이후 SQL·LLM 호출이 이 기록에 쌓인다
    last_request_id = request_id                                                                                        # 실패한 요청도 이 ID로 error.log·performance.log 와 이어 볼 수 있다
    return record


# ==============================================================
# 앱 시작 준비처럼 요청 ID 가 없는 작업에 쓸 식별자 생성
# ==============================================================
def new_work_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"                                                                           # 요청 ID(12자리)와 겹치지 않는 접두사 형식


# ==============================================================
# 측정을 끝내고 performance.log 에 한 줄(JSON)을 쓴다. 실패한 요청은 error.log 에도 오류 종류만 남긴다.
#   기록 쓰기가 실패해도 요청 결과에는 영향을 주지 않는다.
# ==============================================================
def finish_performance(record: PerformanceRecord, result_status: str | None, error: BaseException | None) -> None:
    current_record.set(None)                                                                                            # 다음 작업에 이 기록이 섞이지 않게 분리

    if record.kind == "test":                                                                                           # pytest 실행은 실제 사용 기록과 섞이지 않게 파일에 쓰지 않는다
        return

    try:
        with record.lock:
            line: dict = {
                "kind": record.kind, "request_id": record.request_id, "project": LOG_MODULE,
                "started_at": f"{record.started_at:%Y-%m-%d %H:%M:%S}", "ended_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
                "total_seconds": round(perf_counter() - record.started, 3),
                "status": "ERROR" if error else "SUCCESS", "error_type": type(error).__name__ if error else None,
                "result_status": result_status, "trace_id": record.trace_id,
                "stages": {name: round(seconds, 3) for name, seconds in record.stages.items()}, "agents": record.agents,
                "sql": {"calls": record.sql_calls, "seconds": round(record.sql_seconds, 3)},
                "cypher": {"calls": record.cypher_calls, "seconds": round(record.cypher_seconds, 3)},
                "llm": {"calls": record.llm_calls, "failed": record.llm_failed, "seconds": round(record.llm_seconds, 3),
                        "input_tokens": record.llm_input_tokens, "output_tokens": record.llm_output_tokens,
                        "models": sorted(record.llm_models), "cached_input_tokens": cached_total(record.llm_detail)},
                # 호출 한 건마다의 목록(업무용 LLM). 합계 llm 항목과 같은 호출을 가리키므로 서로 더하지 않는다
                "llm_detail": record.llm_detail,
                "embedding": {"calls": record.embedding_calls, "seconds": round(record.embedding_seconds, 3),
                              "input_tokens": record.embedding_tokens},
                "guardrails": guard_summary(record.guard_checks), "guardrails_detail": record.guard_checks, "workflow_breakdown": workflow_breakdown(record)}
        append_line(performance_log_path(), line)                                                                       # 요청 성능 한 줄

        if error:
            append_line(error_log_path(), {"time": f"{datetime.now():%Y-%m-%d %H:%M:%S}", "kind": record.kind,
                                           "request_id": record.request_id, "project": LOG_MODULE,
                                           "error_type": type(error).__name__})                                         # 오류 문구는 비밀값이 섞일 수 있어 종류만 남긴다

        if record.kind == "request":                                                                                    # 앱 시작 준비 같은 작업은 요약하지 않는다
            logger.info("%s", request_summary(record, result_status, error))
    except Exception as write_error:
        logger.warning("성능 기록 쓰기 실패: %s", type(write_error).__name__)                                                   # 기록 실패가 사용자 요청을 깨뜨리지 않게 한다


# ==============================================================
# 요청 시작을 터미널에 한 줄로 알린다 (REQUEST_ID 로 파일 로그와 Langfuse Trace 를 이어 볼 수 있다)
# ==============================================================
def log_request_start(request_id: str, mode: str, question: str | None) -> None:
    logger.info("%s", format_request_start(request_id, mode, question))


# ==============================================================
# 요청 종료 요약(Agent 배정·시간, Guardrails, Verification·복구, Cypher 실행, 전체 시간, 상세 로그 위치)
#   질문·답변·근거 원문은 넣지 않으며 Common 의 format_request_summary 가 형식을 만든다.
# ==============================================================
def request_summary(record: PerformanceRecord, result_status: str | None, error: BaseException | None) -> str:
    return format_request_summary(
        request_id=record.request_id, status=result_status or (f"오류({type(error).__name__})" if error else "-"),
        total_seconds=perf_counter() - record.started, agents=record.agents, guard_checks=record.guard_checks,
        verification=record.verification, recovery=record.recovery, query_kind="Cypher",
        query_calls=record.cypher_calls, query_seconds=record.cypher_seconds, log_dir=log_day_dir(),
        log_files=("replay.cypher", "performance.log", "trace.jsonl"),
        trace_id=record.trace_id, trace_tool="MLflow" if (record.trace_id or "").startswith(mlflow_trace.TRACE_PREFIX) else "Langfuse")


# ==============================================================
# 지정한 로그 파일 끝에 JSON 한 줄을 추가(폴더는 처음 쓸 때 만든다)
# ==============================================================
def append_line(path: Path, content: dict) -> None:
    with WRITE_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)

        with open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(content, ensure_ascii=False) + "\n")


# ==============================================================
# 호출 시간 누적: 요청 밖(기록이 없는 흐름)에서는 아무 일도 하지 않는다
# ==============================================================
def add_stage(name: str, seconds: float) -> None:
    if (record := current_record.get()) is not None:
        with record.lock:
            record.stages[name] = record.stages.get(name, 0.0) + seconds                                                # 같은 단계가 반복되면 합산


def add_sql(seconds: float) -> None:
    if (record := current_record.get()) is not None:
        with record.lock:
            record.sql_calls += 1
            record.sql_seconds += seconds


def add_cypher(seconds: float, name: str = "query", rows: int | None = None) -> None:
    mlflow_trace.done(f"neo4j.{name}", "retriever", seconds, result_count=rows)

    if (record := current_record.get()) is not None:
        with record.lock:
            record.cypher_calls += 1
            record.cypher_seconds += seconds


def add_embedding(seconds: float, tokens: int | None) -> None:
    mlflow_trace.done("embedding", "embedding", seconds, input_tokens=tokens)

    if (record := current_record.get()) is not None:
        with record.lock:
            record.embedding_calls += 1
            record.embedding_seconds += seconds

            if tokens is not None:
                record.embedding_tokens = (record.embedding_tokens or 0) + tokens


# ==============================================================
# Guardrails 검사 한 건의 시간·상태·내부 LLM 사용량을 요청 기록에 추가
#   check: input(질문 입력 검사) / documents(근거 자료 검사, answer_agent 안에서 실행) / output(답변 출력 검사)
#   status: PASSED(통과) / BLOCKED(정책 차단) / ERROR(검사를 실행하지 못함)
#   llm_*: NeMo 가 센 이 검사 안의 모델 호출. 확인하지 못했으면 None(추정값을 넣지 않는다).
#   seconds 는 검사 전체 시간이고 llm_seconds 는 그 안의 모델 호출 시간이라 서로 더하지 않는다. llm 항목(PerformanceCallback)과도 겹치지 않는다.
# ==============================================================
def add_guard(check: str, seconds: float, status: str, llm_calls: int | None, llm_seconds: float | None,
              input_tokens: int | None, output_tokens: int | None) -> None:
    mlflow_trace.note(check=check, check_status=status, llm_calls=llm_calls, llm_seconds=llm_seconds, input_tokens=input_tokens, output_tokens=output_tokens)

    if (record := current_record.get()) is not None:                                                                    # 요청 밖(기록이 없는 흐름)에서는 아무 일도 하지 않음
        with record.lock:
            record.guard_checks.append({"check": check, "seconds": round(seconds, 3), "status": status,                 # 검사 한 건의 값
                                        "llm_calls": llm_calls, "llm_seconds": llm_seconds, "source": "guardrails", "cached_input_tokens": None,
                                        "input_tokens": input_tokens, "output_tokens": output_tokens})


# ==============================================================
# 검사 목록을 종류별 호출 수·시간·차단·실패 건수와 내부 LLM 합계로 요약
#   내부 LLM 합계는 모든 검사에서 값을 확인했을 때만 채우고, 하나라도 확인하지 못했으면 None
# ==============================================================
def guard_summary(checks: list[dict]) -> dict:
    by_check: dict[str, dict] = {}

    for item in checks:
        entry = by_check.setdefault(item["check"], {"calls": 0, "seconds": 0.0, "blocked": 0, "failed": 0})
        entry["calls"] += 1
        entry["seconds"] = round(entry["seconds"] + item["seconds"], 3)
        entry["blocked"] += item["status"] == "BLOCKED"                                                                 # bool 은 0·1 로 더해진다
        entry["failed"] += item["status"] == "ERROR"

    def total(key: str) -> float | int | None:
        values = [item[key] for item in checks]

        if not values or any(value is None for value in values):                                                        # 검사가 없거나 하나라도 미측정이면 합계를 만들지 않음
            return None
        return round(sum(values), 3)

    return {"calls": len(checks), "seconds": round(sum(item["seconds"] for item in checks), 3),
            "blocked": sum(item["status"] == "BLOCKED" for item in checks), "failed": sum(item["status"] == "ERROR" for item in checks),
            "by_check": by_check, "llm_calls": total("llm_calls"), "llm_seconds": total("llm_seconds"),
            "llm_input_tokens": total("input_tokens"), "llm_output_tokens": total("output_tokens")}


# ==============================================================
# workflow 단계 시간을 Agent·compile·입력/출력 Guardrails 와 설명되지 않은 나머지로 나눈다
#   documents 검사는 answer_agent 안에서 실행되므로 Agent 시간에 포함되어 따로 빼지 않는다.
#   unexplained 에는 Supervisor 배정·근거 합치기·LangGraph 노드 전환이 들어간다. workflow 가 없으면(실패) None
# ==============================================================
def workflow_breakdown(record: PerformanceRecord) -> dict | None:
    if "workflow" not in record.stages:
        return None
    seconds: dict[str, float] = {"input": 0.0, "output": 0.0}

    for item in record.guard_checks:

        if item["check"] in seconds:
            seconds[item["check"]] += item["seconds"]
    agents = sum(entry["seconds"] for entry in record.agents)
    compile_seconds = record.stages.get("compile", 0.0)
    unexplained = record.stages["workflow"] - agents - compile_seconds - seconds["input"] - seconds["output"]
    return {"agents": round(agents, 3), "compile": round(compile_seconds, 3), "input_guard": round(seconds["input"], 3),
            "output_guard": round(seconds["output"], 3), "unexplained": round(unexplained, 3)}


# ==============================================================
# 호출 목적 이름: 구조화 출력 스키마 이름(도구 이름)을 업무 목적으로 바꾼다. 도구가 없으면 답변 생성이다.
# ==============================================================
PURPOSE_BY_SCHEMA = {"QuestionAnalysis": "question_analysis", "HsSelection": "hs_selection", "QueryRewrite": "query_rewrite",
                     "Verdict": "verification", "ClaimVerdict": "claim_verification"}


def call_purpose(invocation_params: dict) -> str:
    tools: list = invocation_params.get("tools") or []                                                                  # 구조화 출력은 스키마를 도구 한 개로 전달한다

    if not tools:                                                                                                       # 도구가 없는 호출은 자유 문장 답변 생성이다
        return "answer_generation"                                                                                      # 구조화 스키마가 없는 호출의 목적
    name: str = (tools[0].get("function") or {}).get("name") or "unknown"                                               # 도구 정의의 함수 이름 = Pydantic 스키마 이름
    return PURPOSE_BY_SCHEMA.get(name, name)                                                                            # 알려진 스키마는 업무 목적 이름으로, 그 밖은 스키마 이름 그대로


# ==============================================================
# 성공한 호출의 캐시된 입력 토큰 합계. 성공 호출이 없거나 하나라도 값을 알 수 없으면 None(추정하지 않는다)
# ==============================================================
def cached_total(details: list[dict]) -> int | None:
    values: list = [item["cached_input_tokens"] for item in details if item["status"] == "SUCCESS"]                     # 성공한 호출만 대상(실패 호출은 응답이 없음)

    if not values or any(value is None for value in values):                                                            # 값이 하나라도 없으면 합계를 만들지 않음
        return None                                                                                                     # 확인할 수 없는 값은 None
    return sum(values)                                                                                                  # 모든 성공 호출의 캐시 토큰 합


# ==============================================================
# LangChain 채팅 모델 호출 한 건마다 시작·종료 시간과 API 가 준 토큰 수를 기록하는 callback
#   create_chat_model 이 모델에 직접 붙이므로 Workflow 설정과 상관없이 모든 LLM 호출이 측정된다.
# ==============================================================
class PerformanceCallback(BaseCallbackHandler):

    def __init__(self) -> None:
        self.starts: dict[UUID, float] = {}                                                                             # 진행 중인 호출의 시작 시각(run_id 기준)
        self.targets: dict[UUID, tuple[str, str | None]] = {}                                                           # 진행 중인 호출의 (목적, 요청 모델 이름)(run_id 기준)

    def on_chat_model_start(self, serialized: dict, messages: list[list[BaseMessage]], *, run_id: UUID, **kwargs: object) -> None:
        invocation: dict = kwargs.get("invocation_params") or {}                                                        # LangChain 이 모델 호출 직전에 알려 주는 호출 설정
        self.starts[run_id] = perf_counter()                                                                            # 호출 직전 시각
        self.targets[run_id] = (call_purpose(invocation), invocation.get("model") or invocation.get("model_name"))      # 호출 목적과 요청한 모델 이름 보관

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: object) -> None:
        started = self.starts.pop(run_id, None)
        purpose, requested_model = self.targets.pop(run_id, ("unknown", None))
        generation = response.generations[0][0]
        message: object | None = getattr(generation, "message", None)                                                   # 채팅 응답 메시지
        usage: dict = getattr(message, "usage_metadata", None) or {}                                                    # API 가 알려 준 토큰 수
        metadata: dict = getattr(message, "response_metadata", None) or {}                                              # 응답에 적힌 모델 이름 등

        if started is not None:
            mlflow_trace.done(purpose, "llm", perf_counter() - started, (usage.get("input_tokens"), usage.get("output_tokens")),
                              model=metadata.get("model_name") or requested_model)
        input_details: dict = usage.get("input_token_details") or {}                                                    # 입력 토큰 세부(캐시 사용량 등), 없으면 빈 dict

        if (record := current_record.get()) is not None and started is not None:
            with record.lock:
                elapsed: float = perf_counter() - started                                                               # 이 호출의 소요 시간(초)
                record.llm_calls += 1
                record.llm_seconds += elapsed

                if "input_tokens" in usage:
                    record.llm_input_tokens = (record.llm_input_tokens or 0) + usage["input_tokens"]

                if "output_tokens" in usage:
                    record.llm_output_tokens = (record.llm_output_tokens or 0) + usage["output_tokens"]

                if metadata.get("model_name"):
                    record.llm_models.add(metadata["model_name"])
                record.llm_detail.append({"seq": len(record.llm_detail) + 1, "source": "business", "purpose": purpose,
                                          "model": metadata.get("model_name") or requested_model, "status": "SUCCESS", "error_type": None,
                                          "started_offset_seconds": round(started - record.started, 3), "seconds": round(elapsed, 3),
                                          "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
                                          "cached_input_tokens": input_details.get("cache_read")})                      # 호출 한 건의 값. API 가 주지 않은 값은 None

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: object) -> None:
        started = self.starts.pop(run_id, None)
        purpose, requested_model = self.targets.pop(run_id, ("unknown", None))

        if started is not None:
            mlflow_trace.done(purpose, "llm", perf_counter() - started, error=type(error).__name__, model=requested_model)

        if (record := current_record.get()) is not None and started is not None:
            with record.lock:
                elapsed: float = perf_counter() - started                                                               # 실패한 호출이 끝날 때까지의 시간(초)
                record.llm_calls += 1
                record.llm_failed += 1
                record.llm_seconds += elapsed
                record.llm_detail.append({"seq": len(record.llm_detail) + 1, "source": "business", "purpose": purpose,
                                          "model": requested_model, "status": "ERROR", "error_type": type(error).__name__,
                                          "started_offset_seconds": round(started - record.started, 3), "seconds": round(elapsed, 3),
                                          "input_tokens": None, "output_tokens": None, "cached_input_tokens": None})    # 실패 호출은 토큰을 알 수 없어 None, 오류는 종류만 기록
