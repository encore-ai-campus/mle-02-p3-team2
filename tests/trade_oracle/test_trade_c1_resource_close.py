"""무역규제 Project 두 패키지(Oracle·Neo4j)의 C-1 자원 정리 안정성(종료 순서·예외 보존·부분 생성 정리)을 외부 접속 없이 확인한다.

[Mock·Stub 금지 정책의 제한적 예외 승인 — 2026-12-17 사용자 승인]
- 범위: 이 파일의 시험 10건에 한한다. 닫기 실패는 실제 Oracle·Neo4j·OpenAI 에서 만들 수 없어 `close()` 를 기록·실패시키는 최소 대역(`Resource`)을 쓴다.
- 허용: 자원 종료 순서, 예외 보존, 부분 생성 실패 정리 검증. 실제 자원에 장애를 일으키지 않는다.
- 불허: 업무 데이터·검색 결과·LLM 응답을 가짜로 대체하는 시험. 다른 파일로 확대하지 않는다.
- 기존 Mock·Stub 금지 정책 자체는 바뀌지 않았다.
- C-2(2026-12-17): `answer()` 가 요청마다 자원을 닫던 구조가 프로세스 공유 구조로 바뀌어 `answer()` 수준 시험 2건을 같은 목적(종료 순서·예외 보존)의 공유 자원 종료 경로 시험으로 다시 썼다. 시험 수와 승인 범위는 그대로다.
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


def controller_of(package: str):
    module, name = CONTROLLERS[package]
    return load(package, module), getattr(load(package, module), name)()


# ==============================================================
# C-1: 자원 정리 실패가 나머지 정리를 막지 않고 원래 예외를 가리지 않는다
# ==============================================================
class Resource:
    """close() 호출 순서를 기록하고 필요하면 실패하는 대역. 실제 자원은 닫기 실패를 만들 수 없어 쓴다."""

    def __init__(self, name: str, calls: list[str], fail: bool = False) -> None:
        self.name = name
        self.calls = calls
        self.fail = fail

    def close(self) -> None:
        self.calls.append(self.name)

        if self.fail:
            raise RuntimeError(f"{self.name} 닫기 실패")


def resources(package: str, calls: list[str], failing: set[str]) -> tuple:
    return tuple(Resource(name, calls, name in failing) for name in ["repository", "client"])           # 두 패키지 모두 자원은 Repository 와 Client 둘이다


@pytest.mark.parametrize("package", PROJECTS)
def test_close_resources_keeps_the_original_order_when_nothing_fails(package):
    _, controller = controller_of(package)
    calls: list[str] = []
    controller.close_resources(*resources(package, calls, set()))
    assert calls == ["repository", "client"]


@pytest.mark.parametrize("package", PROJECTS)
def test_close_resources_closes_the_rest_when_the_repository_fails(package):
    _, controller = controller_of(package)
    calls: list[str] = []

    with pytest.raises(RuntimeError, match="repository 닫기 실패"):                                    # 가장 먼저 생긴 예외를 호출자에게 전달
        controller.close_resources(*resources(package, calls, {"repository"}))
    assert calls == ["repository", "client"]


def test_close_resources_closes_the_repository_and_reports_the_first_error_when_both_fail():
    _, controller = controller_of("simple_project_graph")
    calls: list[str] = []

    with pytest.raises(RuntimeError, match="repository 닫기 실패"):                                    # 둘 다 실패하면 앞선 예외를 올림
        controller.close_resources(*resources("simple_project_graph", calls, {"repository", "client"}))
    assert calls == ["repository", "client"]

    calls.clear()

    with pytest.raises(RuntimeError, match="client 닫기 실패"):                                        # Repository 가 정상이면 Client 의 실패를 올림
        controller.close_resources(*resources("simple_project_graph", calls, {"client"}))
    assert calls == ["repository", "client"]


@pytest.mark.parametrize("package, module, attribute", [
    ("simple_project", "repository.trade_repository", "TradeRepository"),
    ("simple_project_graph", "repository.trade_repository", "TradeRepository")])
def test_repository_forgets_its_session_even_when_closing_fails(package, module, attribute):
    repository = getattr(load(package, module), attribute)()                                           # 생성자는 DB·Neo4j 에 접속하지 않는다
    session = type("Session", (), {"driver": Resource("driver", [], True), "close": lambda self: (_ for _ in ()).throw(RuntimeError("닫기 실패"))})()
    repository._session = session

    with pytest.raises(RuntimeError):
        repository.close()
    assert repository._session is None                                                                  # 닫기 실패 뒤 닫힌 세션을 다시 쓰지 않음


def test_create_resources_closes_the_repository_when_client_creation_fails(monkeypatch):
    module, _ = controller_of("simple_project_graph")
    calls: list[str] = []
    module.create_resources.cache_clear()
    monkeypatch.setattr(module, "TradeRepository", lambda: Resource("repository", calls))
    monkeypatch.setattr(module, "OpenAI", lambda **options: (_ for _ in ()).throw(ConnectionError("client 생성 실패")))

    with pytest.raises(ConnectionError, match="client 생성 실패"):                                      # 원래 생성 실패가 그대로 전달됨
        module.create_resources()
    assert calls == ["repository"]                                                                       # 만들던 Repository 는 닫힘
    assert module.create_resources.cache_info().currsize == 0                                            # 실패한 결과는 보관하지 않아 다음 요청이 다시 시도함


def test_create_resources_keeps_the_original_error_when_cleanup_also_fails(monkeypatch):
    module, _ = controller_of("simple_project_graph")
    calls: list[str] = []
    module.create_resources.cache_clear()
    monkeypatch.setattr(module, "TradeRepository", lambda: Resource("repository", calls, fail=True))
    monkeypatch.setattr(module, "OpenAI", lambda **options: (_ for _ in ()).throw(ConnectionError("client 생성 실패")))

    with pytest.raises(ConnectionError, match="client 생성 실패"):
        module.create_resources()
    assert calls == ["repository"]


@pytest.mark.parametrize("package", PROJECTS)
def test_answer_keeps_the_original_exception_and_does_not_close_shared_resources(package, temp_logs, monkeypatch):
    config = temp_logs(package)
    module, controller = controller_of(package)
    calls: list[str] = []
    module.create_resources.cache_clear()
    monkeypatch.setattr(module, "TradeRepository", lambda: Resource("repository", calls, fail=True))
    monkeypatch.setattr(module, "OpenAI", lambda **options: Resource("client", calls))
    monkeypatch.setattr(module, "TradeSearchService", lambda *args: object())

    def failing_workflow(*args):
        raise ValueError("원래 처리 오류")

    monkeypatch.setattr(controller, "create_workflow", failing_workflow, raising=False)
    written: list[tuple] = []
    original = module.finish_performance
    monkeypatch.setattr(module, "finish_performance",
                        lambda record, status, error: (written.append((status, error)), original(record, status, error))[1])

    try:
        with pytest.raises(ValueError, match="원래 처리 오류"):                                        # 처리 실패가 그대로 전달됨
            controller.answer("330499 를 한국으로 수입하면 관세율은?")
        assert calls == []                                                                           # 요청은 공유 자원을 닫지 않음(요청마다 풀·Client 를 만들고 닫던 구조 제거)
        assert len(written) == 1 and isinstance(written[0][1], ValueError)                            # 성능 기록에는 처리 실패가 남음

        with pytest.raises(RuntimeError, match="repository 닫기 실패"):                                # 프로세스 종료 정리에서 실패가 숨겨지지 않음
            module.close_shared_resources()
        assert set(calls) >= {"repository", "client"} and calls[-1] == "client"                      # 정리가 실패해도 Client 까지 닫음
        assert module.create_resources.cache_info().currsize == 0                                    # 닫은 자원은 다음 호출에서 다시 만들게 비워짐
    finally:
        module.create_resources.cache_clear()


@pytest.mark.parametrize("package", PROJECTS)
def test_answer_reuses_shared_resources_across_requests_and_creates_them_once(package, temp_logs, monkeypatch):
    temp_logs(package)
    module, controller = controller_of(package)
    calls: list[str] = []
    module.create_resources.cache_clear()
    monkeypatch.setattr(module, "TradeRepository", lambda: Resource("repository", calls))
    monkeypatch.setattr(module, "OpenAI", lambda **options: Resource("client", calls))
    monkeypatch.setattr(module, "TradeSearchService", lambda *args: object())

    class Workflow:
        stage = "done"

        def run(self, question, search_only, choices=None, **options):                             # 선택식 분류의 사용자 답(choices), simple_project_graph 의 reuse·progress 도 받음
            return {"agent_log": []}

    monkeypatch.setattr(controller, "create_workflow", lambda *args: Workflow(), raising=False)
    monkeypatch.setattr(controller, "build_result", lambda *args: {"status": "ANSWERED"}, raising=False)
    created: list[object] = []
    original = module.create_resources.__wrapped__
    monkeypatch.setattr(module, "create_resources", module.lru_cache(maxsize=1)(lambda: (created.append(1), original())[1]))

    try:
        for _ in range(3):
            assert controller.answer("330499 를 한국으로 수입하면 관세율은?")["status"] == "ANSWERED"
        assert len(created) == 1 and calls == []                                                     # 요청 3건에 자원 생성 1회, 요청 중 닫기 없음
        module.close_shared_resources()
        assert calls[-1] == "client" and module.create_resources.cache_info().currsize == 0           # 종료 정리는 Repository → Client 순서
    finally:
        module.create_resources.cache_clear()
