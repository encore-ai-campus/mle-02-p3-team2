"""무역규제 Oracle 4개 패키지의 요청 성능 기록·날짜별 로그 폴더·외부 접속 차단을 외부 접속 없이 확인한다.

실제 LangChain 응답 객체와 실제 로그 파일 처리기를 쓰며 Oracle·Neo4j·OpenAI 에는 연결하지 않는다.
기록 파일 위치만 임시 폴더로 바꿔 실제 logs 폴더를 건드리지 않는다.
"""

import importlib
import json
import logging
import os
import socket
import threading
import uuid
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from openai import OpenAI

from common.query_log_config import (CYPHER_FILE_LOGGER_NAME, SQL_LOGGER_NAME, detach_query_log_handlers,
                                                       log_request)

BASE = "trade_compliance_assistant"                                                          # 4개 패키지의 공통 import 경로
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]                                  # 서로 독립인 4개 실행 패키지
GRAPH_PACKAGES = ["simple_graph", "simple_project_graph"]                                                       # Neo4j Cypher 로그를 쓰는 패키지


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.{module}")                                               # 패키지 안의 모듈을 이름으로 읽는다


# ==============================================================
# 기록 파일 위치를 임시 폴더로 옮기는 Fixture (실제 logs 폴더 보호)
# ==============================================================
@pytest.fixture
def temp_logs(tmp_path, monkeypatch):
    def apply(package: str):
        config = load(package, "config")
        monkeypatch.setattr(config, "LOG_DIR", tmp_path / package)                                              # 날짜 폴더 계산의 기준 폴더
        return config
    yield apply
    detach_query_log_handlers()                                                                                  # 시험이 붙인 SQL 파일 처리기를 정리
    cypher_logger = logging.getLogger(CYPHER_FILE_LOGGER_NAME)

    for handler in list(cypher_logger.handlers):
        cypher_logger.removeHandler(handler)
        handler.close()


@pytest.mark.parametrize("package", PACKAGES)
def test_log_paths_use_the_date_folder_and_only_needed_files(package, temp_logs):
    config = temp_logs(package)
    day = date(2026, 12, 17)
    assert config.log_base_dir() == config.LOG_DIR / "pytest"                                                    # pytest 실행은 운영 로그와 분리된 하위 폴더를 쓴다
    folder = config.log_base_dir() / "2026-12-17"                                                                # 패키지별 날짜 폴더
    assert hasattr(config, "sql_log_path") == (package not in GRAPH_PACKAGES)                                    # SQL 로그는 Oracle 패키지에만 있다(GraphRAG 는 만들지 않음)
    if package not in GRAPH_PACKAGES:
        assert config.sql_log_path(day) == folder / "replay.sql"
    assert config.performance_log_path(day) == folder / "performance.log"
    assert config.error_log_path(day) == folder / "error.log"
    assert hasattr(config, "cypher_log_path") == (package in GRAPH_PACKAGES)                                     # Cypher 로그는 그래프 패키지에만 있다
    if package in GRAPH_PACKAGES:
        assert config.cypher_log_path(day) == folder / "replay.cypher"
    assert not folder.exists()                                                                                   # 경로를 계산해도 파일·폴더를 만들지 않는다


@pytest.mark.parametrize("package", PACKAGES)
def test_performance_line_has_measured_values_without_text_or_secrets(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("abc123def456", "check")
    performance.add_sql(0.25)
    performance.add_sql(0.5)
    performance.add_embedding(0.1, 7)
    performance.add_stage("setup", 0.2)
    performance.finish_performance(record, "ANSWERED", None)

    line = json.loads(config.performance_log_path().read_text(encoding="utf-8").splitlines()[-1])             # 오늘 날짜 폴더의 마지막 줄
    assert line["request_id"] == "abc123def456" and line["project"] == package and line["status"] == "SUCCESS"
    assert line["sql"] == {"calls": 2, "seconds": 0.75} and line["embedding"]["input_tokens"] == 7
    assert line["llm"]["input_tokens"] is None and line["llm"]["calls"] == 0                                     # 측정하지 않은 토큰은 만들지 않고 None
    assert "question" not in line and "answer" not in line and "prompt" not in line                              # 질문·답변·프롬프트 원문은 담지 않는다
    assert not config.error_log_path().exists()                                                                  # 성공한 요청은 error.log 를 만들지 않는다


@pytest.mark.parametrize("package", PACKAGES)
def test_failed_request_keeps_performance_and_writes_only_the_error_type(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("fail00000001", "check")
    performance.finish_performance(record, None, ValueError("password=secret-value 가 섞인 문구"))

    line = json.loads(config.performance_log_path().read_text(encoding="utf-8").splitlines()[-1])
    assert line["status"] == "ERROR" and line["error_type"] == "ValueError"
    error_text = config.error_log_path().read_text(encoding="utf-8")
    assert "ValueError" in error_text and "secret-value" not in error_text                                       # 오류 문구가 아닌 종류만 남는다


@pytest.mark.parametrize("package", PACKAGES)
def test_pytest_runs_are_marked_as_test_and_not_written(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("test00000001")                                                       # 기본 종류는 pytest 안에서 test 로 바뀐다
    performance.finish_performance(record, "ANSWERED", None)
    assert record.kind == "test" and not config.performance_log_path().exists()                                  # 시험 실행은 실제 사용 기록과 섞이지 않는다


@pytest.mark.parametrize("package", PACKAGES)
def test_concurrent_requests_keep_separate_measurements(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    barrier = threading.Barrier(2)                                                                               # 두 요청이 동시에 실행되게 맞춘다

    def work(request_id: str, calls: int) -> None:
        record = performance.start_performance(request_id, "check")
        barrier.wait()

        for _ in range(calls):
            performance.add_sql(0.1)
        barrier.wait()
        performance.finish_performance(record, "ANSWERED", None)

    threads = [threading.Thread(target=work, args=("req-a", 3)), threading.Thread(target=work, args=("req-b", 5))]

    for thread in threads:
        thread.start()

    for thread in threads:
        thread.join()
    lines = {json.loads(row)["request_id"]: json.loads(row) for row in config.performance_log_path().read_text(encoding="utf-8").splitlines()}
    assert lines["req-a"]["sql"]["calls"] == 3 and lines["req-b"]["sql"]["calls"] == 5                           # 요청 사이에 호출 수가 섞이지 않는다


@pytest.mark.parametrize("package", PACKAGES)
def test_calls_outside_a_request_are_ignored(package):
    performance = load(package, "performance")
    performance.current_record.set(None)
    performance.add_sql(1.0)                                                                                     # 기록이 없는 흐름(미리 준비 등)에서는 오류 없이 무시
    performance.add_embedding(1.0, 3)
    performance.add_stage("setup", 1.0)


@pytest.mark.parametrize("package", PACKAGES)
def test_llm_callback_measures_time_and_api_tokens(package, temp_logs):
    temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("llm000000001", "check")
    callback = performance.PerformanceCallback()
    message = AIMessage(content="답", usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
                        response_metadata={"model_name": "gpt-6-luna"})                                          # API 가 알려 준 사용량이 든 실제 응답 객체
    run_id = uuid.uuid4()
    callback.on_chat_model_start({}, [[]], run_id=run_id)
    callback.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=run_id)
    no_usage = uuid.uuid4()
    callback.on_chat_model_start({}, [[]], run_id=no_usage)
    callback.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(content="x"))]]), run_id=no_usage)
    failed = uuid.uuid4()
    callback.on_chat_model_start({}, [[]], run_id=failed)
    callback.on_llm_error(TimeoutError("t"), run_id=failed)
    assert (record.llm_calls, record.llm_failed) == (3, 1)
    assert (record.llm_input_tokens, record.llm_output_tokens) == (120, 30)                                      # 사용량이 없는 응답은 토큰을 더하지 않는다
    assert record.llm_models == {"gpt-6-luna"} and record.llm_seconds >= 0 and not callback.starts


@pytest.mark.parametrize("package", PACKAGES)
def test_chat_model_factory_attaches_the_performance_callback(package):
    analysis = load(package, "service.question_analysis_service")
    performance = load(package, "performance")
    model = analysis.create_chat_model(OpenAI(api_key="not-used", max_retries=0))                                # 객체만 만들고 호출하지 않는다
    assert any(isinstance(handler, performance.PerformanceCallback) for handler in model.callbacks)


@pytest.mark.parametrize("package", PACKAGES)
def test_date_change_moves_the_file_handlers_without_duplicates(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    graph = package in GRAPH_PACKAGES
    first, second = date(2026, 12, 17), date(2026, 12, 18)

    def sql_files() -> list[Path]:
        return [Path(handler.baseFilename) for handler in logging.getLogger(SQL_LOGGER_NAME).handlers
                if isinstance(handler, RotatingFileHandler)]

    with log_request("trade_compliance_assistant", package, "RAG", "질문") as request:
        performance.prepare_log_files(request, today=first)
        performance.prepare_log_files(request, today=first)                                                      # 같은 날 반복 호출은 처리기를 늘리지 않는다
        assert sql_files() == ([] if graph else [config.sql_log_path(first).resolve()])                          # GraphRAG 는 SQL 파일 처리기를 붙이지 않는다

    with log_request("trade_compliance_assistant", package, "RAG", "질문") as request:                           # 다음 날 첫 요청
        performance.prepare_log_files(request, today=second)
        assert sql_files() == ([] if graph else [config.sql_log_path(second).resolve()])                         # 전날 처리기는 닫히고 새 날짜 파일 하나만 남는다
        if not graph:
            assert request.request_id in config.sql_log_path(second).read_text(encoding="utf-8")                 # 새 파일에도 이 요청의 START 블록이 남는다

        if graph:
            cypher_files = [Path(handler.baseFilename) for handler in logging.getLogger(CYPHER_FILE_LOGGER_NAME).handlers
                            if isinstance(handler, RotatingFileHandler)]
            assert cypher_files == [config.cypher_log_path(second).resolve()]
    assert (config.cypher_log_path(first) if graph else config.sql_log_path(first)).exists()                     # 전날 로그는 삭제하거나 옮기지 않는다
    if graph:
        assert not (config.log_base_dir() / "2026-12-17" / "replay.sql").exists()                                # GraphRAG 는 SQL 로그 파일을 만들지 않는다


@pytest.mark.skipif(any(os.environ.get(flag) == "1" for flag in ("TRADE_TCA_INTEGRATION", "TRADE_NEO4J_INTEGRATION", "TRADE_ORACLE_INTEGRATION")),# 통합 모드는 차단 Fixture 를 끄므로 이 시험은 안전 시험에서만 실행
                    reason="외부 접속 시험 모드에서는 소켓 차단 Fixture 가 꺼져 있어 안전 시험에서만 실행")                                   # 통합 모드 제외 사유를 시험 결과에 표시
def test_external_socket_connections_are_blocked_and_detected(block_external_connections):
    with pytest.raises(RuntimeError, match="외부 네트워크 연결을 차단"):
        socket.create_connection(("203.0.113.10", 1521), timeout=1)                                              # 문서화용 예약 주소(실제 서버 없음)로의 연결 시도
    assert block_external_connections == ["1521"]                                                                # 호스트가 아닌 포트만 기록해 접속 정보를 노출하지 않는다
    block_external_connections.clear()                                                                           # 의도한 시도이므로 종료 시 검사에서 제외
