"""E-1 호출별 LLM 성능 계측 시험: 호출 목적·모델·시간·토큰·캐시·상태가 performance.log 에 호출 한 건씩 남는지 확인한다.

실제 LangChain 객체(`ChatOpenAI` 호출 설정, `AIMessage`, `LLMResult`)와 실제 `PerformanceCallback`·`finish_performance` 만 쓴다.
OpenAI·Oracle·Neo4j·NeMo 에는 연결하지 않고(모델을 호출하지 않는다) Mock 을 쓰지 않는다. 실제 API 의 캐시 토큰 값은 실행 전에는 확인하지 못했다.
"""

import importlib
import json
import logging
from uuid import uuid4

import pytest
from langchain.chat_models import init_chat_model
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from common.query_log_config import CYPHER_FILE_LOGGER_NAME, detach_query_log_handlers

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
PROJECTS = ["simple_project", "simple_project_graph"]


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.{module}")


@pytest.fixture
def temp_logs(tmp_path, monkeypatch):
    def apply(package: str):
        config = load(package, "config")
        monkeypatch.setattr(config, "LOG_DIR", tmp_path / package)
        return config
    yield apply
    detach_query_log_handlers()
    cypher_logger = logging.getLogger(CYPHER_FILE_LOGGER_NAME)

    for handler in list(cypher_logger.handlers):
        cypher_logger.removeHandler(handler)
        handler.close()


def last_line(config) -> dict:
    return json.loads(config.performance_log_path().read_text(encoding="utf-8").splitlines()[-1])


def invocation_params(package: str, schema_name: str | None) -> dict:
    """실제 소스가 쓰는 방식(function_calling 구조화 출력)으로 LangChain 이 callback 에 넘기는 호출 설정을 얻는다. 네트워크 호출은 없다."""
    model = init_chat_model("openai:gpt-6-luna", api_key="offline-key-never-sent", reasoning_effort="none", max_retries=0)

    if schema_name is None:
        return model._get_invocation_params()
    schema = {"QuestionAnalysis": ("question_analysis_service", "QuestionAnalysis"),
              "HsSelection": ("trade_search_service", "HsSelection"),
              "Verdict": ("trade_verification_service", "Verdict")}[schema_name]
    bound = model.with_structured_output(getattr(load(package, f"service.{schema[0]}"), schema[1]), method="function_calling").first
    return model._get_invocation_params(**bound.kwargs)


def finished_call(callback, params: dict, usage: dict | None, model_name: str | None = "gpt-6-luna-2026") -> None:
    run_id = uuid4()
    callback.on_chat_model_start({}, [[]], run_id=run_id, invocation_params=params)
    message = AIMessage(content="응답", usage_metadata=usage, response_metadata={"model_name": model_name} if model_name else {})
    callback.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=run_id)


@pytest.mark.parametrize("package", PACKAGES)
def test_each_call_is_recorded_with_purpose_model_tokens_and_cache(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("e1detail0001", "check")
    callback = performance.PerformanceCallback()
    cached = {"input_tokens": 1800, "output_tokens": 200, "total_tokens": 2000, "input_token_details": {"cache_read": 1024}}
    finished_call(callback, invocation_params(package, "QuestionAnalysis"), cached)
    finished_call(callback, invocation_params(package, "HsSelection"), {"input_tokens": 4200, "output_tokens": 100, "total_tokens": 4300,
                                                                         "input_token_details": {"cache_read": 0}})
    finished_call(callback, invocation_params(package, None), {"input_tokens": 6700, "output_tokens": 350, "total_tokens": 7050,
                                                                "input_token_details": {"cache_read": 2048}})
    performance.finish_performance(record, "ANSWERED", None)

    line = last_line(config)
    detail = line["llm_detail"]
    assert [item["purpose"] for item in detail] == ["question_analysis", "hs_selection", "answer_generation"]
    assert [item["seq"] for item in detail] == [1, 2, 3]
    assert all(item["source"] == "business" and item["status"] == "SUCCESS" and item["model"] == "gpt-6-luna-2026" for item in detail)
    assert [item["cached_input_tokens"] for item in detail] == [1024, 0, 2048]
    assert detail[0]["input_tokens"] == 1800 and detail[0]["output_tokens"] == 200
    assert detail[0]["started_offset_seconds"] >= 0 and detail[0]["seconds"] >= 0
    # 합계 항목은 호출 목록과 같은 호출의 합이다(이중 집계 없음)
    llm = line["llm"]
    assert llm["calls"] == len(detail) == 3
    assert llm["input_tokens"] == sum(item["input_tokens"] for item in detail) == 12700
    assert llm["output_tokens"] == sum(item["output_tokens"] for item in detail) == 650
    assert llm["cached_input_tokens"] == 3072


@pytest.mark.parametrize("package", PACKAGES)
def test_unknown_values_are_null_and_cache_total_is_not_guessed(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("e1detail0002", "check")
    callback = performance.PerformanceCallback()
    finished_call(callback, invocation_params(package, "QuestionAnalysis"), {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110,
                                                                              "input_token_details": {"cache_read": 64}})
    finished_call(callback, invocation_params(package, "HsSelection"), None, model_name=None)           # API 가 사용량·모델 이름을 주지 않은 응답
    performance.finish_performance(record, "ANSWERED", None)

    line = last_line(config)
    second = line["llm_detail"][1]
    assert (second["input_tokens"], second["output_tokens"], second["cached_input_tokens"]) == (None, None, None)
    assert second["model"] == "gpt-6-luna"                                                              # 응답에 이름이 없으면 요청한 모델 이름
    assert line["llm"]["cached_input_tokens"] is None                                                   # 하나라도 모르면 합계를 만들지 않는다
    assert line["llm"]["input_tokens"] == 100                                                           # 기존 합계 동작은 그대로(알려진 값만 합산)


@pytest.mark.parametrize("package", PACKAGES)
def test_failed_call_is_recorded_as_error_without_tokens(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("e1detail0003", "check")
    callback = performance.PerformanceCallback()
    run_id = uuid4()
    callback.on_chat_model_start({}, [[]], run_id=run_id, invocation_params=invocation_params(package, "HsSelection"))
    callback.on_llm_error(TimeoutError("내용은 기록하지 않는다"), run_id=run_id)
    performance.finish_performance(record, "ANSWERED", None)

    line = last_line(config)
    item = line["llm_detail"][0]
    assert (item["status"], item["error_type"], item["purpose"]) == ("ERROR", "TimeoutError", "hs_selection")
    assert (item["input_tokens"], item["output_tokens"], item["cached_input_tokens"]) == (None, None, None)
    assert line["llm"]["calls"] == 1 and line["llm"]["failed"] == 1 and line["llm"]["cached_input_tokens"] is None
    assert "내용은 기록하지 않는다" not in json.dumps(line, ensure_ascii=False)                           # 오류 문구는 남기지 않는다


@pytest.mark.parametrize("package", PACKAGES)
def test_request_without_llm_calls_has_empty_detail(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("e1detail0004", "check")
    performance.finish_performance(record, "ANSWERED", None)
    line = last_line(config)
    assert line["llm_detail"] == [] and line["llm"]["calls"] == 0 and line["llm"]["cached_input_tokens"] is None


@pytest.mark.parametrize("package", PROJECTS)
def test_guardrails_calls_are_listed_separately_and_not_in_business_detail(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("e1detail0005", "check")
    callback = performance.PerformanceCallback()
    finished_call(callback, invocation_params(package, "QuestionAnalysis"), {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110})
    performance.add_guard("input", 3.0, "PASSED", 2, 2.5, 400, 4)                                       # NeMo 가 센 입력 검사 안의 모델 호출 2회
    performance.add_guard("documents", 1.0, "PASSED", None, None, None, None)                           # 측정하지 못한 검사
    performance.finish_performance(record, "ANSWERED", None)

    line = last_line(config)
    assert [item["source"] for item in line["llm_detail"]] == ["business"] and line["llm"]["calls"] == 1
    guard = line["guardrails_detail"]
    assert [item["check"] for item in guard] == ["input", "documents"]
    assert all(item["source"] == "guardrails" and item["cached_input_tokens"] is None for item in guard)
    assert guard[0]["llm_calls"] == 2 and guard[1]["llm_calls"] is None
    assert line["guardrails"]["calls"] == 2                                                             # 기존 요약 항목은 그대로


def test_simple_packages_have_no_guardrails_detail(temp_logs):
    for package in ("simple", "simple_graph"):
        config = temp_logs(package)
        performance = load(package, "performance")
        performance.finish_performance(performance.start_performance("e1detail0006", "check"), "ANSWERED", None)
        assert "guardrails_detail" not in last_line(config)
