"""B단계 표현 풀어쓰기의 동치성 확인 (외부 DB·API·네트워크 없이 실제 객체와 입력만 사용)."""

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, Generation, LLMResult

from trade_compliance_assistant.simple_project.service.trade_workflow_service import UsageMeter as ProjectMeter
from trade_compliance_assistant.simple_project_graph.service.trade_workflow_service import UsageMeter as GraphMeter


def measure(meter_class, generations: list[list]) -> dict[str, int]:
    meter = meter_class()
    for generation in generations:
        meter.on_llm_end(LLMResult(generations=[[generation]]))
    return meter.totals


@pytest.mark.parametrize("meter_class", [ProjectMeter, GraphMeter])
def test_usage_meter_totals_follow_usage_metadata(meter_class):
    with_usage = ChatGeneration(message=AIMessage(content="a", usage_metadata={"input_tokens": 10, "output_tokens": 4, "total_tokens": 14}))
    without_usage = ChatGeneration(message=AIMessage(content="b"))
    without_message = Generation(text="c")
    totals = measure(meter_class, [with_usage, without_usage, without_message, with_usage])
    assert totals == {"calls": 4, "input_tokens": 20, "output_tokens": 8}


# ==============================================================
# 용도 표기 중첩 삼항을 if 문으로 풀어쓴 format_rate 가 이전 표현식과 같은 문자열을 만드는지 확인
# ==============================================================
import importlib
import itertools

REPOSITORIES = [
    "trade_compliance_assistant.simple.repository.trade_repository",
    "trade_compliance_assistant.simple_graph.repository.trade_repository",
    "trade_compliance_assistant.simple_project.repository.trade_repository",
    "trade_compliance_assistant.simple_project_graph.repository.trade_repository",
]


def previous_usage(rate: dict) -> str:
    """12단계까지의 한 줄 중첩 삼항 표현식(기준 구현)."""
    return f", 용도 부호 {rate['usage_code']}" + (f" {rate['usage_name']}" if rate["usage_name"] else "") if rate["usage_code"] else ""


@pytest.mark.parametrize("module_name", REPOSITORIES)
def test_format_rate_usage_text_matches_previous_expression(module_name):
    module = importlib.import_module(module_name)
    for usage_code, usage_name in itertools.product([None, "", "A1"], [None, "", "가공용"]):
        rate = {"rate_kind_code": "C", "rate_kind_name": "기본", "territory": "KOR", "usage_code": usage_code, "usage_name": usage_name,
                "agreement_label": None, "origin_country_code": None, "validity_status": "CONFIRMED", "rate_expression": "8%",
                "components": [], "combine_rule_code": None}
        expected_name = f"세율 구분 부호 C 기본{previous_usage(rate)}"
        assert module.format_rate(rate).startswith(f"  · {expected_name}: 원문")


# ==============================================================
# build_result 의 검색 필드 선택(숨김이면 빈 값, 아니면 State 값 또는 빈 값)을 이전 comprehension 과 432개 입력 조합으로 비교
# 컨트롤러의 반복문과 같은 규칙을 SEARCH_RESULT_EMPTY 실제 상수로 확인한다(Repository 조회가 필요한 build_result 전체는 호출하지 않는다).
# ==============================================================
CONTROLLERS = [
    ("simple_project", "trade_controller"),
    ("simple_project_graph", "trade_graph_controller"),
]


def select_with_loop(empties: dict, state: dict, hidden: bool) -> dict:
    fields: dict = {}
    for key, empty in empties.items():
        if hidden:
            fields[key] = empty
        else:
            fields[key] = state.get(key) or empty
    return fields


@pytest.mark.parametrize("package,module", CONTROLLERS)
def test_search_field_selection_matches_previous_comprehension(package, module):
    empties = importlib.import_module(f"trade_compliance_assistant.{package}.controller.{module}").SEARCH_RESULT_EMPTY
    values = [None, [], [1], {}, {"a": 1}, 0]
    checked = 0
    for hidden in (True, False):
        for combo in itertools.product(values, repeat=3):
            state = {key: combo[index % 3] for index, key in enumerate(empties)}
            before = {key: empty if hidden else state.get(key) or empty for key, empty in empties.items()}
            after = select_with_loop(empties, state, hidden)
            assert list(before) == list(after)
            assert all(before[key] is after[key] for key in before)
            checked += 1
    assert checked == 432
