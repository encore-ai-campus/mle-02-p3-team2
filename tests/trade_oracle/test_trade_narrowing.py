"""화면 시험 M03(공기 주입식 매트리스)에서 나온 범위 좁히기 문제의 시험.

순수 함수와 화면 함수를 저장된 값으로 부른다. 실제 관세율 자료를 쓰는 시험은 환경변수를 켰을 때만 실행한다.
"""

import os
from importlib import import_module

import pytest
from streamlit.testing.v1 import AppTest

from classification_case import done_item, stage_case, stage_item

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


# ==============================================================
# 어떤 질문이든 보기는 예·아니요가 아니라 물품 사실 문장이다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_question_offers_the_two_facts(package):
    view = module(package, "view.result_view")
    for question in (SPLIT["question"], "매트리스가 플라스틱으로 된 완제품인가요?"):
        labels = view.fact_labels({}, SPLIT | {"question": question})
        assert [labels["0"].split(" → ")[0], labels["1"].split(" → ")[0]] == ["플라스틱이 주된 구조예요.", "섬유가 주된 구조예요."]
        assert view.UNKNOWN in labels and view.DIRECT_INPUT in labels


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


HSK_392690 = [("3926909000", "기타"), ("3926901000", "기계용품"), ("3926902000", "사무용품")]


# ==============================================================
# 세번 후보 표는 '기타' 를 마지막에 둔다. 근거 고시가 있는 번호는 맨 앞에 온다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_other_comes_last_unless_a_notice_backs_it(package):
    view = module(package, "view.result_view")
    item = stage_item("매트리스", "NATIONAL", candidates=HSK_392690)
    assert [row["code"] for row in view.ordered({}, item["candidates"])] == ["3926901000", "3926902000", "3926909000"]
    six = stage_item("매트리스", "SUBHEADING", candidates=[("392610", "사무용품"), ("392690", "기타")])
    notice = {"kind": "case", "id": "CASE:1", "decision": {"entry_no": 1, "status": "유효", "decided_hs6": ["392690"]}}
    assert [row["code"] for row in view.ordered({"documents": [notice]}, six["candidates"])] == ["392690", "392610"]


# ==============================================================
# 선정한 세번은 상태에 남아 다음 차례로 넘어가고, 관세율 조회도 그 번호를 쓴다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_selected_national_code_is_kept_for_the_next_answer(package):
    stage = module(package, "service.trade_classification_stage_service")
    case = stage_case(done_item("충전기", "8504403090", "나"), stage_item("케이블", "HEADING"))
    choices = stage.answer_choices(case, {"facts": ["교류를 직류로 바꾼다"]}, said="세율도 알려 주세요")
    assert stage.national_picks(choices["case"]) == {"850440": "8504403090"} and choices["facts"] == ["교류를 직류로 바꾼다"]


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


def picked_followup_app(module_name: str, case: dict):
    from importlib import import_module

    import streamlit as st

    view = import_module(module_name)
    st.session_state.setdefault("result", {"question": "공기 매트리스", "status": "ANSWERED", "seconds": 1.0, "choices": {}, "classification": case})
    request = view.said_request("세율도 알려 주세요")
    if request is not None:
        st.session_state["sent"] = request.choices


@pytest.mark.parametrize("package", PACKAGES)
def test_selected_national_code_goes_with_the_next_question(package):
    case = stage_case(done_item("공기 매트리스", "3926909000", "기타"))
    app = AppTest.from_function(picked_followup_app, args=(f"{BASE}.{package}.view.result_view", case), default_timeout=60).run()

    assert app.session_state["sent"]["case"] == case and app.session_state["sent"]["said"] == "세율도 알려 주세요"
