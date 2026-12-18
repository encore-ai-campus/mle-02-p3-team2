"""무역규제 Oracle Project 두 패키지의 C-2 공유 자원(연결 풀·Driver·OpenAI Client)과 요청 상태 분리를 확인한다.

실제 Repository·OpenAI Client·Workflow 객체만 쓰고 Mock·Stub 은 없다. 객체 생성은 DB·API 에 접속하지 않는다(지연 연결).
Oracle 동시 조회 시험은 TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 읽기 전용으로 조회하며 유료 API 는 호출하지 않는다.
"""

import importlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from common.query_log_config import load_project_environment

BASE = "trade_compliance_assistant"
PROJECTS = ["simple_project", "simple_project_graph"]
CONTROLLER = {"simple_project": "controller.trade_controller", "simple_project_graph": "controller.trade_graph_controller"}


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.{module}")


@pytest.fixture
def controller_module(request, monkeypatch):
    """캐시를 비운 Controller 모듈. 시험이 끝나면 만든 자원을 실제로 닫고 캐시를 비운다."""
    load_project_environment()

    if not os.environ.get("OPENAI_API_KEY"):                                                     # 객체 생성에만 필요하며 시험은 호출하지 않는다
        monkeypatch.setenv("OPENAI_API_KEY", "not-used-in-tests")
    module = load(request.param, CONTROLLER[request.param])
    module.create_resources.cache_clear()
    yield module
    module.close_shared_resources()


# ==============================================================
# 동시에 들어온 첫 요청들이 같은 공유 자원을 받고 자원은 한 번만 만들어진다
# ==============================================================
@pytest.mark.parametrize("controller_module", PROJECTS, indirect=True)
def test_concurrent_first_requests_get_the_same_shared_resources(controller_module):
    barrier = threading.Barrier(16)

    def first_request(_):
        barrier.wait()                                                                           # 16개 요청이 동시에 자원을 요청
        return tuple(id(resource) for resource in controller_module.shared_resources())

    with ThreadPoolExecutor(max_workers=16) as pool:
        identities = set(pool.map(first_request, range(16)))
    assert len(identities) == 1
    assert controller_module.create_resources.cache_info().currsize == 1


@pytest.mark.parametrize("controller_module", PROJECTS, indirect=True)
def test_closing_shared_resources_empties_the_cache_and_a_new_request_recreates_them(controller_module):
    first = controller_module.shared_resources()
    controller_module.close_shared_resources()
    assert controller_module.create_resources.cache_info().currsize == 0
    second = controller_module.shared_resources()
    assert all(a is not b for a, b in zip(first, second))
    controller_module.close_shared_resources()
    controller_module.close_shared_resources()                                                   # 이미 닫은 뒤 다시 호출해도 오류 없음


# ==============================================================
# 요청마다 만드는 Workflow 는 서로 다른 State 와 토큰 계량기를 갖고 Client 만 공유한다
# ==============================================================
@pytest.mark.parametrize("controller_module", PROJECTS, indirect=True)
def test_each_request_gets_its_own_workflow_state_while_sharing_the_client(controller_module, request):
    package = request.node.callspec.params["controller_module"]
    search_module = load(package, "service.trade_search_service")
    resources = controller_module.shared_resources()
    repository, client = resources[0], resources[-1]
    controller = getattr(controller_module, "TradeGraphController" if package.endswith("graph") else "TradeController")()
    workflows = []

    for _ in range(2):
        search = search_module.TradeSearchService(client, repository)
        workflows.append(controller.create_workflow(client, repository, search) if package.endswith("graph")
                         else controller.create_workflow(client, search))
    first, second = workflows
    assert first is not second and first.usage is not second.usage and first.search is not second.search
    assert first.planner.client is second.planner.client is client                              # HTTP 연결 풀(Client)은 공유
    first.stage = "answer_agent"
    assert second.stage == "input_guard"                                                         # 한 요청의 진행 단계가 다른 요청에 보이지 않음


@pytest.mark.parametrize("package", PROJECTS)
def test_performance_records_of_concurrent_requests_do_not_mix(package):
    performance = load(package, "performance")
    barrier = threading.Barrier(8)

    def request(index: int) -> tuple[str, int]:
        record = performance.start_performance(f"req-{index}")
        barrier.wait()
        for _ in range(index + 1):
            performance.add_sql(0.001)
        return record.request_id, record.sql_calls

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = dict(pool.map(request, range(8)))
    assert results == {f"req-{index}": index + 1 for index in range(8)}


# ==============================================================
# 실제 DB(simple_project 는 Oracle, simple_project_graph 는 Neo4j): 공유 Repository 하나를 여러 요청 스레드가 동시에 읽어도 세션은 하나만 만들어지고 결과가 같다(읽기 전용)
# ==============================================================
@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")
@pytest.mark.parametrize("package", PROJECTS)
def test_one_shared_oracle_repository_serves_concurrent_requests(package):
    repository = load(package, "repository.trade_repository").TradeRepository()
    barrier = threading.Barrier(6)

    def request(_):
        barrier.wait()                                                                           # 첫 조회를 동시에 시도해 지연 연결 생성 경쟁을 만든다
        return repository.select("select_sources"), id(repository.session)

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(request, range(6)))
        assert len({session_id for _, session_id in results}) == 1                               # 연결 풀 세션은 하나
        assert all(rows == results[0][0] for rows, _ in results) and results[0][0]               # 같은 요청 결과
    finally:
        repository.close()


# ==============================================================
# 실제 DB(simple_project 는 Oracle, simple_project_graph 는 Neo4j): 정책 서명이나 날짜가 바뀌면 공유 Repository 의 기준정보를 다시 읽고, 같으면 유지한다(읽기 전용)
# ==============================================================
@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")
@pytest.mark.parametrize("package", PROJECTS)
def test_reference_data_is_reread_only_when_the_policy_signature_or_date_changes(package):
    repository = load(package, "repository.trade_repository").TradeRepository()

    try:
        repository.load_policy()
        territories = repository.territories
        repository.load_policy()
        assert repository.territories is territories                                              # 같은 정책·같은 날짜면 같은 객체를 재사용

        repository._reference_key = ((("이전 정책 서명",),), "19990101")                          # 정책이 바뀐 상황: 마지막 확인 기준을 과거 값으로 돌림
        repository.load_policy()
        assert repository.territories is not territories and repository.territories == territories   # 새로 읽었고 값은 같음
    finally:
        repository.close()


# ==============================================================
# 실제 Oracle: warm_up 은 여러 번 불러도(Streamlit 재실행) 준비 작업을 한 번만 시작한다
# ==============================================================
@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")
@pytest.mark.parametrize("controller_module", PROJECTS, indirect=True)
def test_warm_up_starts_once_even_when_called_on_every_streamlit_rerun(controller_module):
    controller_module.warm_up.cache_clear()
    before = {thread.ident for thread in threading.enumerate()}

    for _ in range(5):
        controller_module.warm_up()
    started = [thread for thread in threading.enumerate() if thread.ident not in before and thread.daemon]
    assert len(started) <= 1 and controller_module.warm_up.cache_info().hits == 4                 # 준비 스레드 1개, 나머지 4번은 즉시 반환

    for thread in started:
        thread.join(timeout=60)                                                                   # 시험이 끝나기 전에 준비 작업이 자원을 쓰지 않게 기다림
    controller_module.warm_up.cache_clear()
