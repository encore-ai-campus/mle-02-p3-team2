"""Common 의 재실행 파일 회전 이름, 터미널 로그 설정, 요청 요약 형식을 실제 logging 객체로 확인한다.

외부 DB·API 에는 접속하지 않으며 Mock 도 쓰지 않는다. 시험이 바꾼 logger 설정은 종료 때 되돌린다.
"""

import io
import logging
from pathlib import Path

import pytest

from common.query_log_config import (NOISY_LIBRARY_LOGGERS, REPLAY_EXTENSIONS, attach_cypher_file_handler,
                                                        attach_query_log_handlers, configure_terminal_logging,
                                                        detach_query_log_handlers, format_request_start,
                                                        format_request_summary, keep_extension_namer,
                                                        make_rotating_handler, terminal_log_level)
from common.query_log_config import CYPHER_FILE_LOGGER_NAME, SQL_LOGGER_NAME

APP = "trade_compliance_assistant.test_terminal_app"


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    saved_root = (root.level, list(root.handlers))
    saved = {name: logging.getLogger(name).level for name in (*NOISY_LIBRARY_LOGGERS, APP)}
    yield
    root.setLevel(saved_root[0])
    for handler in list(root.handlers):
        if handler not in saved_root[1]:
            root.removeHandler(handler)
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


def test_rotation_name_keeps_the_replay_extension():
    assert keep_extension_namer(str(Path("logs") / "replay.sql.1")) == str(Path("logs") / "replay.1.sql")
    assert keep_extension_namer(str(Path("logs") / "replay.cypher.12")) == str(Path("logs") / "replay.12.cypher")
    assert keep_extension_namer(str(Path("logs") / "sql.log.1")) == str(Path("logs") / "sql.log.1")             # 기존 .log 파일은 그대로
    assert keep_extension_namer(str(Path("logs") / "replay.sql")) == str(Path("logs") / "replay.sql")           # 번호 꼬리가 없으면 그대로
    assert REPLAY_EXTENSIONS == {".sql", ".cypher"}


@pytest.mark.parametrize("name,rotated", [("replay.cypher", "replay.1.cypher"), ("replay.sql", "replay.1.sql"), ("sql.log", "sql.log.1")])
def test_real_rotation_creates_the_expected_file_names(tmp_path, name, rotated):
    handler = make_rotating_handler(tmp_path / name, 120, 2)
    logger = logging.getLogger(f"test_rotation_{name}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(handler)
    try:
        for index in range(12):
            logger.info("line %02d %s", index, "x" * 30)
    finally:
        logger.removeHandler(handler)
        handler.close()
    assert (tmp_path / rotated).is_file()
    assert not (tmp_path / f"{name}.1").exists() or name == "sql.log"


def test_attach_handlers_use_the_replay_extension_for_new_files(tmp_path):
    sql_path, cypher_path = tmp_path / "replay.sql", tmp_path / "replay.cypher"
    detach_query_log_handlers()                                                                                 # 앞선 시험이 남긴 처리기가 있으면 먼저 정리
    cypher_logger = logging.getLogger(CYPHER_FILE_LOGGER_NAME)
    for handler in list(cypher_logger.handlers):
        cypher_logger.removeHandler(handler)
        handler.close()
    try:
        attach_query_log_handlers(terminal=False, file_path=sql_path, max_bytes=100, backup_count=1)
        attach_cypher_file_handler(cypher_path, max_bytes=100, backup_count=1)
        sql_handler = next(item for item in logging.getLogger(SQL_LOGGER_NAME).handlers
                           if Path(getattr(item, "baseFilename", "")) == sql_path.resolve())
        cypher_handler = next(item for item in logging.getLogger(CYPHER_FILE_LOGGER_NAME).handlers
                              if Path(getattr(item, "baseFilename", "")) == cypher_path.resolve())
        assert sql_handler.namer is keep_extension_namer and cypher_handler.namer is keep_extension_namer
    finally:
        detach_query_log_handlers()
        cypher_logger = logging.getLogger(CYPHER_FILE_LOGGER_NAME)
        for handler in list(cypher_logger.handlers):
            cypher_logger.removeHandler(handler)
            handler.close()


def test_terminal_logging_hides_library_info_but_not_warnings(restore_logging, monkeypatch):
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    configure_terminal_logging((APP,))
    handlers = [item for item in logging.getLogger().handlers if getattr(item, "common_terminal_log", False)]
    assert len(handlers) == 1
    stream = handlers[0].stream = io.StringIO()
    logging.getLogger(APP).info("앱 진행 INFO")
    logging.getLogger("httpx").info("HTTP Request INFO")
    logging.getLogger("nemoguardrails.actions").info("NeMo 내부 INFO")
    logging.getLogger("httpx").warning("라이브러리 경고")
    logging.getLogger("openai").error("라이브러리 오류")
    text = stream.getvalue()
    assert "앱 진행 INFO" in text and "라이브러리 경고" in text and "라이브러리 오류" in text
    assert "HTTP Request INFO" not in text and "NeMo 내부 INFO" not in text


def test_debug_level_shows_library_logs_and_repeat_calls_keep_one_handler(restore_logging, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "debug")
    assert configure_terminal_logging((APP,)) == logging.DEBUG
    configure_terminal_logging((APP,))                                                                          # Streamlit 재실행처럼 반복 호출
    handlers = [item for item in logging.getLogger().handlers if getattr(item, "common_terminal_log", False)]
    assert len(handlers) == 1
    stream = handlers[0].stream = io.StringIO()
    logging.getLogger("httpx").info("HTTP Request INFO")
    logging.getLogger("nemoguardrails.actions").debug("NeMo 내부 DEBUG")
    assert "HTTP Request INFO" in stream.getvalue() and "NeMo 내부 DEBUG" in stream.getvalue()


def test_terminal_log_level_ignores_unknown_values(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "loud")
    assert terminal_log_level() == logging.INFO
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    assert terminal_log_level() == logging.WARNING


def test_request_summary_shows_the_main_flow_without_text_content():
    text = format_request_summary(
        request_id="abc123def456", status="ANSWERED", total_seconds=15.6,
        agents=[{"agent": "planner", "seconds": 1.9}, {"agent": "answer_agent", "seconds": 4.2}],
        guard_checks=[{"check": "input", "status": "PASSED", "seconds": 1.9}],
        verification=[{"verdict": "unsupported"}, {"verdict": "supported"}], recovery="regenerate",
        query_kind="Cypher", query_calls=9, query_seconds=2.3, log_dir="logs/x/2026-12-18",
        log_files=("replay.cypher", "performance.log"), trace_id="trace123")
    assert "REQUEST_ID=abc123def456" in text and "전체 15.6s" in text
    assert "planner 1.9s → answer_agent 4.2s" in text
    assert "Guardrails: input PASSED 1.9s" in text
    assert "unsupported → supported (복구: regenerate)" in text
    assert "Cypher: 9건 2.3s" in text and "replay.cypher" in text and "trace123" in text
    short = format_request_summary(request_id="r", status="BLOCKED", total_seconds=2.5)
    assert short.count("\n") == 0                                                                                # 값이 없는 항목은 줄을 만들지 않는다


def test_request_start_hides_sensitive_question_text():
    assert "REQUEST_ID=r1 모드=RAG 질문: HS 330499" in format_request_start("r1", "RAG", "HS 330499")
    assert "OMITTED" in format_request_start("r2", "RAG", "api_key 는 sk-" + "a" * 20)
    assert format_request_start("r3", "RAG", None) == "요청 시작 REQUEST_ID=r3 모드=RAG"
