"""화면 시험 M03(공기 주입식 매트리스)에서 나온 범위 좁히기 문제의 시험.

순수 함수와 화면 함수를 저장된 값으로 부른다. 실제 관세율 자료를 쓰는 시험은 환경변수를 켰을 때만 실행한다.
"""

import os
from importlib import import_module

import pytest
from streamlit.testing.v1 import AppTest

BASE = "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
QUESTION = ("TPU로 만든 공기 주입식 매트리스입니다. 운반용 천 조임끈 보관 가방과 수리 패치가 함께 제공됩니다. "
            "이 물품의 HS 코드는 무엇인가요?")
SPLIT = {"id": "Q1", "question": "이 매트리스는 플라스틱이 주된 구조인가요, 섬유가 주된 구조인가요?",
         "yes_fact": "플라스틱이 주된 구조예요.", "no_fact": "섬유가 주된 구조예요.",
         "yes_heading": "3926", "no_heading": "6307", "axis": "재질"}
ROWS = [{"component": "공기 주입식 매트리스", "hs6": "392690", "name": "기타", "reason": "", "basis": "", "entries": []},
        {"component": "보관 가방", "hs6": "600192", "name": "파일 편물", "reason": "", "basis": "", "entries": []}]


def module(package: str, name: str):
    return import_module(f"{BASE}.{package}.{name}")


@pytest.mark.parametrize("package", PACKAGES)
def test_either_or_question_offers_the_two_facts(package):
    view = module(package, "view.result_view")
    labels = view.fact_labels(SPLIT, {})

    assert (labels["예"], labels["아니요"]) == ("플라스틱이 주된 구조예요.", "섬유가 주된 구조예요.")
    assert view.UNKNOWN in labels
    plain = SPLIT | {"question": "매트리스가 플라스틱으로 된 완제품인가요?"}
    assert (view.fact_labels(plain, {})["예"], view.fact_labels(plain, {})["아니요"]) == ("예", "아니요")


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("question", "expected"), [
    ("플라스틱인가요, 고무인가요?", True), ("주로 통신용인가요 아니면 저장용인가요?", True),
    ("플라스틱과 섬유 중 어느 것이 주된 재질인가요?", True), ("면 또는 마로 만들었나요?", False),
    ("이 물품은 캠핑용품인가요?", False),
])
def test_either_or_detection(package, question, expected):
    assert module(package, "model.rule_model").either_or(question) is expected


@pytest.mark.parametrize("package", PACKAGES)
def test_candidates_against_the_picked_answer_are_dropped(package):
    search = module(package, "service.trade_search_service")
    rows = [ROWS[0], ROWS[1] | {"component": "니트 원단"}]
    choices = {"facts": [SPLIT["yes_fact"]], "fact_headings": {SPLIT["yes_fact"]: "3926"},
               "fact_against": {SPLIT["yes_fact"]: "6307"}}

    for headings in (["3926"], ["3926", "6001"]):                  # 반대 답의 부(섬유)는 규정 단계가 골랐어도 뺌
        path = {"headings": [{"heading": code} for code in headings]}
        assert [row["hs6"] for row in search.drop_contradicted(rows, choices, path)] == ["392690"]
    assert search.drop_contradicted(rows, {}, {"headings": []}) == rows
    assert search.drop_contradicted(rows[1:], choices, {"headings": []}) == rows[1:]        # 다 빠지면 그대로


@pytest.mark.parametrize("package", PACKAGES)
def test_accessories_are_not_separate_goods(package):
    model = module(package, "model.rule_model")
    goods = ["공기 주입식 매트리스", "천 조임끈 보관 가방", "수리 패치", "사용 설명서"]

    assert model.drop_accessories(goods, QUESTION) == ["공기 주입식 매트리스"]
    assert [row["hs6"] for row in model.drop_accessories(ROWS, QUESTION, lambda row: row["component"])] == ["392690"]
    assert model.drop_accessories(goods, "매트리스와 보관 가방을 따로 판매합니다.") == goods       # 따로 파는 물품
    assert model.drop_accessories(["보관 가방"], QUESTION) == ["보관 가방"]                       # 그 물품이 본품
    mixed = ["전동 드릴", "손전등", "여행 가방"]                                                  # 부속품이 아닌 세트는 그대로
    assert model.drop_accessories(mixed, "드릴, 손전등, 여행 가방 세트입니다.") == mixed


def mattress_result(candidates: list) -> dict:
    return {"status": "ANSWERED", "badge": "B", "gaps": [], "hs_candidates": candidates,
            "national_codes": {"392690": [{"code": "3926901000", "name": "기계용품"}, {"code": "3926902000", "name": "사무용품"},
                                          {"code": "3926909000", "name": "기타"}]}}


@pytest.mark.parametrize("package", PACKAGES)
def test_single_six_asks_the_ten_digit_with_other_last(package):
    view = module(package, "view.result_view")
    result = mattress_result([{"component": "매트리스", "hs6": "392690", "name": "기타", "grade": "B"}])

    assert view.single_six(result) == "392690"
    assert list(view.national_options(result, "392690"))[:3] == ["3926901000", "3926902000", "3926909000"]


@pytest.mark.parametrize("package", PACKAGES)
def test_without_a_notice_other_comes_last(package):
    view = module(package, "view.result_view")
    result = mattress_result([{"component": "매트리스", "hs6": "392690", "name": "기타", "grade": "C"}])
    result["national_codes"]["392690"].insert(0, result["national_codes"]["392690"].pop())      # "기타"를 목록 맨 앞에 둠

    assert view.notice_national(result, "392690") is None
    assert list(view.national_options(result, "392690"))[:3] == ["3926901000", "3926902000", "3926909000"]


@pytest.mark.parametrize("package", PACKAGES)
def test_picked_ten_digit_is_kept_for_the_next_answer(package):
    navigation = module(package, "service.trade_rule_navigation_service")

    kept = navigation.tidy_choices({"national_picks": {"850440": "8504403090", "392690": "8504403090", "1": "x"}})
    assert kept["national_picks"] == {"850440": "8504403090"}


@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1"
                    or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1", reason="실제 Oracle·Neo4j 읽기 전용 시험")
@pytest.mark.parametrize("package", PACKAGES)
def test_answer_text_includes_the_picked_code_beyond_the_limit(package):
    repository = module(package, "repository.trade_repository").TradeRepository()
    search = module(package, "service.trade_search_service").TradeSearchService(None, repository)
    try:
        rows = search.read_rates(["KOR"], ["850440"], "20261223")[("KOR", "850440")]
        plain = repository.tariff_document("KOR", "850440", "850440", rows)
        picked = repository.tariff_document("KOR", "850440", "850440", rows, "8504403090")
        missing = repository.tariff_document("KOR", "850440", "850440", rows, "8504409999")
    finally:
        repository.close()

    assert "8504403090" not in plain["text"]
    assert "세번 8504403090" in picked["text"] and "(사용자가 고른 번호)" in picked["text"]
    assert "8504403090" in {rate["national_code"] for rate in picked["rates"]}
    assert "세번 8504409999 (사용자가 고른 번호): 이 번호의 세율 자료 없음" in missing["text"]


def picked_followup_app(module_name: str):
    from importlib import import_module

    import streamlit as st

    view = import_module(module_name)
    st.session_state.setdefault("result", {"question": "공기 매트리스", "status": "ANSWERED", "seconds": 1.0, "choices": {}})
    st.session_state.setdefault(view.NATIONAL_PICKS, {"392690": "3926909000"})
    request = view.said_request("세율도 알려 주세요")

    if request is not None:
        st.session_state["sent"] = request.choices


@pytest.mark.parametrize("package", PACKAGES)
def test_picked_ten_digit_goes_with_the_next_question(package):
    app = AppTest.from_function(picked_followup_app, args=(f"{BASE}.{package}.view.result_view",), default_timeout=60).run()

    assert app.session_state["sent"]["national_picks"] == {"392690": "3926909000"}
