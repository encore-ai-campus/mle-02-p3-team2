"""무역규제 Oracle Project 두 패키지의 C-0(Guardrails 성능 계측)을 외부 접속 없이 확인한다.

Oracle·Neo4j·OpenAI·Langfuse 에는 연결하지 않는다. 실제 `PerformanceRecord`·`finish_performance`·NeMo 의 `LLMStats`·`TradeGuardService.run_rails`
(입력이 너무 길어 모델 호출 전에 끝나는 경로)를 그대로 쓰며 Mock·Stub 은 없다. 기록 파일 위치만 임시 폴더로 바꾼다.
C-1 자원 정리 중 대역이 필요한 시험은 이 파일에 없다(`test_trade_c1_close_stub_PENDING.py`, 승인 전 미커밋).
Guardrails 의 실제 통과·차단 판정과 NeMo 가 실제 모델 호출을 센 값은 실제 API 호출이 필요해 검증하지 않는다.
"""

import asyncio
import importlib
import json
import logging
import threading

import pytest
from nemoguardrails.context import llm_stats_var
from nemoguardrails.logging.stats import LLMStats
from nemoguardrails.rails.llm.options import RailType

from common.query_log_config import CYPHER_FILE_LOGGER_NAME, detach_query_log_handlers

BASE = "trade_compliance_assistant"
PROJECTS = ["simple_project", "simple_project_graph"]
CONTROLLERS = {"simple_project": ("controller.trade_controller", "TradeController"),
               "simple_project_graph": ("controller.trade_graph_controller", "TradeGraphController")}


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.{module}")


# ==============================================================
# 기록 파일 위치를 임시 폴더로 옮기는 Fixture (실제 logs 폴더 보호)
# ==============================================================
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


# ==============================================================
# C-0: 성능 줄의 Guardrails 항목과 workflow 시간 분해
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
def test_guardrails_checks_and_workflow_breakdown_are_written(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("guard0000001", "check")
    performance.add_guard("input", 3.0, "PASSED", 2, 2.5, 400, 4)                                     # 입력 검사: 모델 호출 2회(self check + topic safety)
    performance.add_guard("documents", 1.0, "PASSED", 1, 0.9, 900, 1)                                 # answer_agent 안에서 실행
    performance.add_guard("output", 1.0, "BLOCKED", 1, 0.8, 300, 1)
    performance.add_stage("compile", 0.3)
    performance.add_stage("workflow", 20.0)
    record.agents = [{"agent": "planner", "seconds": 3.0}, {"agent": "answer_agent", "seconds": 6.0}]
    performance.finish_performance(record, "BLOCKED", None)

    line = last_line(config)
    guard = line["guardrails"]
    assert (guard["calls"], guard["seconds"], guard["blocked"], guard["failed"]) == (3, 5.0, 1, 0)
    assert guard["by_check"]["input"] == {"calls": 1, "seconds": 3.0, "blocked": 0, "failed": 0}
    assert guard["by_check"]["output"]["blocked"] == 1
    assert (guard["llm_calls"], guard["llm_input_tokens"], guard["llm_output_tokens"]) == (4, 1600, 6)
    # 입력 3.0 + 출력 1.0 은 workflow 안에서 Agent 밖에 있다. documents 는 Agent 안이라 빼지 않는다.
    assert line["workflow_breakdown"] == {"agents": 9.0, "compile": 0.3, "input_guard": 3.0, "output_guard": 1.0, "unexplained": 6.7}
    assert line["stages"]["compile"] == 0.3 and "question" not in line


@pytest.mark.parametrize("package", PROJECTS)
def test_unmeasured_guardrails_values_are_null_not_zero(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("guard0000002", "check")
    performance.add_guard("input", 1.0, "PASSED", 2, 1.0, None, None)                                 # 토큰은 API 가 주지 않은 경우
    performance.add_guard("output", 1.0, "ERROR", None, None, None, None)                             # 모델 호출을 확인하지 못한 경우
    performance.finish_performance(record, None, RuntimeError("guard_unavailable"))

    line = last_line(config)
    guard = line["guardrails"]
    assert guard["failed"] == 1 and guard["calls"] == 2
    assert guard["llm_calls"] is None and guard["llm_seconds"] is None                                # 하나라도 미측정이면 합계를 만들지 않음
    assert guard["llm_input_tokens"] is None and guard["llm_output_tokens"] is None
    assert line["status"] == "ERROR" and line["workflow_breakdown"] is None                           # workflow 단계가 없으면 분해하지 않음


@pytest.mark.parametrize("package", PROJECTS)
def test_request_without_guardrails_has_zero_calls_and_null_llm_totals(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    record = performance.start_performance("guard0000003", "check")
    performance.finish_performance(record, "ANSWERED", None)

    guard = last_line(config)["guardrails"]
    assert guard["calls"] == 0 and guard["seconds"] == 0 and guard["by_check"] == {}
    assert guard["llm_calls"] is None                                                                  # 검사가 없으면 모델 호출 합계를 0 으로 위장하지 않음


@pytest.mark.parametrize("package", PROJECTS)
def test_concurrent_requests_keep_guardrails_records_separate(package, temp_logs):
    config = temp_logs(package)
    performance = load(package, "performance")
    barrier = threading.Barrier(2)

    def work(request_id: str, checks: int) -> None:
        record = performance.start_performance(request_id, "check")
        barrier.wait()

        for _ in range(checks):
            performance.add_guard("input", 0.5, "PASSED", 1, 0.4, None, None)
        barrier.wait()
        performance.finish_performance(record, "ANSWERED", None)

    threads = [threading.Thread(target=work, args=("req-a", 1)), threading.Thread(target=work, args=("req-b", 4))]

    for thread in threads:
        thread.start()

    for thread in threads:
        thread.join()
    rows = {json.loads(row)["request_id"]: json.loads(row) for row in config.performance_log_path().read_text(encoding="utf-8").splitlines()}
    assert rows["req-a"]["guardrails"]["calls"] == 1 and rows["req-b"]["guardrails"]["calls"] == 4


@pytest.mark.parametrize("package", PROJECTS)
def test_guardrails_outside_a_request_is_ignored(package):
    performance = load(package, "performance")
    performance.current_record.set(None)
    performance.add_guard("input", 1.0, "PASSED", None, None, None, None)                             # 요청 밖 호출은 아무 일도 하지 않음


# ==============================================================
# C-0: NeMo 통계를 읽는 감싸기 함수 (NeMo 의 실제 LLMStats 클래스 사용)
#   실제 NeMo 는 검사 안에서 llm_stats_var 에 LLMStats 를 만들고 모델 호출마다 증가시킨다. 같은 방식을 코루틴으로 재현한다.
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
def test_measure_rails_reads_nemo_call_stats_and_returns_the_result(package):
    guard = load(package, "service.trade_guard_service")

    async def check_that_calls_the_model():
        stats = LLMStats()
        llm_stats_var.set(stats)
        stats.inc("total_calls", 2)
        stats.inc("total_time", 1.25)
        stats.inc("total_prompt_tokens", 700)
        stats.inc("total_completion_tokens", 3)
        return "검사 결과"

    measure = guard.GuardMeasure()
    assert asyncio.run(guard.measure_rails(check_that_calls_the_model(), measure)) == "검사 결과"
    assert (measure.llm_calls, measure.llm_seconds, measure.input_tokens, measure.output_tokens) == (2, 1.25, 700, 3)


@pytest.mark.parametrize("package", PROJECTS)
def test_measure_rails_leaves_none_when_tokens_or_calls_are_not_known(package):
    guard = load(package, "service.trade_guard_service")

    async def calls_without_token_usage():
        stats = LLMStats()
        llm_stats_var.set(stats)
        stats.inc("total_calls")                                                                       # 호출은 셌지만 API 토큰 정보가 없는 경우
        stats.inc("total_time", 0.5)

    async def no_model_call():
        return None

    first = guard.GuardMeasure()
    asyncio.run(guard.measure_rails(calls_without_token_usage(), first))
    assert first.llm_calls == 1 and first.input_tokens is None and first.output_tokens is None

    second = guard.GuardMeasure()
    asyncio.run(guard.measure_rails(no_model_call(), second))
    assert (second.llm_calls, second.llm_seconds, second.input_tokens) == (None, None, None)          # 통계가 없으면 0 이 아니라 미측정


@pytest.mark.parametrize("package", PROJECTS)
def test_measure_rails_does_not_hide_the_check_exception(package):
    guard = load(package, "service.trade_guard_service")

    async def failing_check():
        raise TimeoutError("검사 시간 초과")

    with pytest.raises(TimeoutError):
        asyncio.run(guard.measure_rails(failing_check(), guard.GuardMeasure()))


@pytest.mark.parametrize("package", PROJECTS)
def test_run_rails_records_error_status_and_keeps_the_fail_closed_error(package, temp_logs):
    temp_logs(package)
    performance = load(package, "performance")
    guard = load(package, "service.trade_guard_service")
    record = performance.start_performance("guard0000004", "check")
    too_long = [{"role": "user", "content": "가" * (guard.MAX_CHECK_CHARS + 1)}]                     # 모델을 부르기 전에 거절되는 실제 경로

    with pytest.raises(RuntimeError, match="guard_unavailable"):
        guard.TradeGuardService().run_rails("chat", too_long, RailType.INPUT)

    assert len(record.guard_checks) == 1
    check = record.guard_checks[0]
    assert (check["check"], check["status"], check["llm_calls"]) == ("input", "ERROR", None)
    performance.current_record.set(None)


def test_guard_service_files_stay_identical_between_the_two_packages():
    first = load("simple_project", "service.trade_guard_service").__file__
    second = load("simple_project_graph", "service.trade_guard_service").__file__
    assert open(first, "rb").read() == open(second, "rb").read()


def controller_of(package: str):
    module, name = CONTROLLERS[package]
    return load(package, module), getattr(load(package, module), name)()


@pytest.mark.parametrize("package", PROJECTS)
def test_close_resources_skips_resources_that_were_never_created(package):
    _, controller = controller_of(package)
    controller.close_resources(*([None] * 2))
