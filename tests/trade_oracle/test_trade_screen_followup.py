"""이어서 답하기 화면의 약속: 모름 기록 유지, 입력창 제출, 세율 칸 문구, 사이드바를 그리는 순서,
수입국 기본값(한국), 모름뿐인 상담의 후보 표시, 무관한 말에도 앞 후보 유지.

화면 함수는 실제 Streamlit 실행기(AppTest)에서 부른다. DB·모델은 부르지 않고 저장된 결과 값을 입력으로 준다.
"""

import os
from importlib import import_module
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from classification_case import done_item, stage_case, stage_item

BASE = "trade_compliance_assistant"
ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")


# ==============================================================
# 저장된 결과가 있는 상담에서 입력창을 그리고, 제출한 말로 만든 요청을 session_state 에 남기는 화면
# ==============================================================
def followup_app(module: str):
    from importlib import import_module

    import streamlit as st

    view = import_module(module)
    st.session_state.setdefault("result", {
        "question": "민트 맛 초콜릿", "status": "ANSWERED", "seconds": 1.0,
        "choices": {"facts": [], "unknown_facts": [{"question": "이 물품이 제18류에 해당하는지", "yes_fact": "", "no_fact": "",
                                                    "headings": [], "axes": []}]}})
    request = view.followup_request()

    if request is not None:
        st.session_state["sent"] = request.choices

    view.render_followup_input()


@pytest.mark.parametrize("package", PACKAGES)
def test_typed_followup_keeps_unknown_answers(package, monkeypatch):
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")                                  # 공통 설정이 끈 규정 단계를 켜야 입력창이 그려짐
    app = AppTest.from_function(followup_app, args=(f"{BASE}.{package}.view.result_view",), default_timeout=60).run()
    assert len(app.chat_input) == 1 and "sent" not in app.session_state

    app.chat_input[0].set_value("그건 잘 모르겠어요").run()

    sent: dict = app.session_state["sent"]
    assert sent["said"] == "그건 잘 모르겠어요"
    assert [row["question"] for row in sent["unknown_facts"]] == ["이 물품이 제18류에 해당하는지"]


MUSHROOM = done_item("버섯", "0712391090", "기타")


def card_result(**values) -> dict:
    return {"status": "ANSWERED", "badge": "C", "gaps": [], "classification": stage_case(MUSHROOM),
            "hs_candidates": [{"hs6": "071239", "name": "건조한 채소", "component": "버섯", "grade": "C"}],
            "national_codes": {"071239": [{"code": "0712391090", "name": "기타"}]}} | values


def asked(importers: list | None = None, unsupported: list | None = None) -> dict:
    return {"topics": ["classification", "tariff"], "importers": importers or [], "unsupported_countries": unsupported or []}


NO_COUNTRY_GAP = "수입국이 지정되지 않아 관세율을 조회하지 않았습니다."
VNM_DOCUMENT = {"id": "TARIFF:VNM:071239", "kind": "tariff", "territory_name": "베트남", "rates": []}


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("values", "expected"), [
    ({"analysis": asked(), "gaps": [NO_COUNTRY_GAP]}, "수입국이 적혀 있지 않아요"),
    ({"analysis": asked(), "gaps": [NO_COUNTRY_GAP], "question": "수출할 때 관세율은?"}, "이 서비스는 한국 수입 세율만 다뤄요"),
    ({"analysis": asked(unsupported=["태국"])}, "태국 세율은 다루지 않아요. 이 서비스는 한국 수입 세율만 다뤄요."),
    ({"analysis": asked(["KOR"]), "restrictions": [{"territory": "KOR", "message": "x"}]}, "사용 제한이 있어요"),
    ({"analysis": asked(["KOR"]), "gaps": ["품목의 HS 코드를 특정하지 못해 관세율을 조회하지 않았습니다."]}, "품목번호가 확정되지 않았어요"),
    ({"analysis": asked(["VNM"]), "documents": [VNM_DOCUMENT]}, "베트남 세율은 다루지 않아요. 이 서비스는 한국 수입 세율만 다뤄요"),
    ({"analysis": asked(["KOR"]), "gaps": ["한국의 HS 071239 현재 관세율 자료가 없습니다."]}, "현재 관세율 자료가 없어요"),
    ({"analysis": asked(["KOR"])}, "확인하지 못한 것을 살펴봐"),
])
def test_final_card_says_why_an_asked_rate_is_missing(package, values, expected):
    view = import_module(f"{BASE}.{package}.view.result_view")
    line: str = next(line for line in view.final_lines(card_result(**values), MUSHROOM) if line.startswith("세율"))

    assert expected in line and view.RATE_NOT_ASKED not in line


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("values", [
    {},
    {"analysis": {"topics": ["classification"], "importers": ["KOR"]}},
    {"analysis": {"topics": ["classification"], "importers": []}, "gaps": [NO_COUNTRY_GAP], "question": "수출할 때 번호는?"},
])
def test_final_card_keeps_the_notice_when_rate_was_not_asked(package, values):
    view = import_module(f"{BASE}.{package}.view.result_view")

    assert f"세율: {view.RATE_NOT_ASKED}" in view.final_lines(card_result(**values), MUSHROOM)


@pytest.mark.parametrize("package", PACKAGES)
def test_sidebar_and_input_are_drawn_after_the_answer(package):
    source: str = (ROOT / package / "view" / "streamlit_app.py").read_text(encoding="utf-8")
    answered: int = source.index("save_result(request, result)")

    for call in ("\nrender_fact_sidebar(facts_box)", "render_followup_input()"):
        assert source.rindex(call) > answered, call


# ==============================================================
# ① 수입국을 적지 않으면 한국, 적었거나 수출·미지원 국가면 그대로
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("importers", "unsupported", "question", "expected"), [
    ([], [], "말린 버섯의 HS 코드와 관세율은?", ["KOR"]),
    (["VNM"], [], "베트남으로 보내면 관세율은?", ["VNM"]),
    ([], ["태국"], "태국으로 보내면 관세율은?", []),
    ([], [], "한국에서 만든 화장품을 수출할 때 관세율은?", []),
])
def test_missing_import_country_becomes_korea(package, importers, unsupported, question, expected):
    service = import_module(f"{BASE}.{package}.service.question_analysis_service")

    assert service.default_importers(importers, unsupported, question) == expected


def rated_result(**choices) -> dict:
    rate = lambda kind: {"territory": "KOR", "hs6": "071239", "national_code": "0712391090", "national_name": "", "rate_kind": kind,
                         "raw": "", "value": "종가 30%", "form": "AD_VALOREM", "agreement": None, "rate_kind_name": "",
                         "validity": "CONFIRMED", "valid_start": "20260101", "valid_end": "20261231", "source_as_of": None, "row": ""}
    return {"status": "ANSWERED", "badge": "C", "gaps": [], "choices": choices, "classification": stage_case(MUSHROOM), "reference": {"evaluated_date": "20261223"},
            "hs_candidates": [{"hs6": "071239", "name": "건조한 채소", "component": "버섯", "grade": "C"}],
            "national_codes": {"071239": [{"code": "0712391090", "name": "기타"}]},
            "documents": [{"id": "TARIFF:KOR:071239", "kind": "tariff", "title": "", "text": "", "rates": [rate("A"), rate("C")]}]}


@pytest.mark.parametrize("package", PACKAGES)
def test_screen_says_rates_are_for_korean_import(package):
    view = import_module(f"{BASE}.{package}.view.result_view")

    assert any(line.startswith("세율(한국 수입 기준): 기본세율 30%") for line in view.final_lines(rated_result(), MUSHROOM))
    assert view.conclusion_rate_line(rated_result()).startswith("관세율(한국 수입 기준, 조회일 2026-12-23)")


# ==============================================================
# ② 모르는 조건이 남으면 ✓ 카드 대신 보류 카드
# ==============================================================
UNKNOWN_ONLY = [{"question": "짠 직물인가요?", "yes_fact": "", "no_fact": "", "headings": [], "axes": []}]


def card_app(module: str, result: dict):
    from importlib import import_module

    import_module(module).render_final_card(result)


# ==============================================================
# 모른다고 답한 조건이 남으면 번호가 하나여도 ✓ 카드 대신 보류 카드. 확인할 사실과 자료, 지금까지 좁힌 번호를 보인다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_unknown_condition_shows_hold_card_not_final_card(package):
    view = import_module(f"{BASE}.{package}.view.result_view")
    condition = {"stage": "SUBHEADING", "text": UNKNOWN_ONLY[0]["question"], "status": "UNKNOWN", "codes": ["071239", "071290"]}
    item = stage_item("버섯", "SUBHEADING", "HELD", [("07", "채소"), ("0712", "건조한 채소")], [("071239", "건조한 채소")], conditions=[condition],
                      hold_reason="UNKNOWN_FACT", hold_text="모른다고 답한 사실에 따라 번호가 달라질 수 있어 여기서 판단을 보류했어요.")
    app = AppTest.from_function(card_app, args=(f"{BASE}.{package}.view.result_view", rated_result() | {"classification": stage_case(item)}),
                                default_timeout=60).run()
    shown = "\n".join(line.value for line in app.markdown)
    assert not app.exception and "최종 제안:" not in shown
    assert "지금까지 좁힌 번호: 0712.□□-□□□□" in shown and "- 짠 직물인가요?" in shown and "사전심사" in shown


# ==============================================================
# 카드는 상태가 최종 제안인 물품에만 나온다. 물품이 여럿이면 물품마다 따로다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_final_card_is_drawn_only_for_proposed_items(package):
    waiting = stage_item("보관 상자", "HEADING", codes=[("39", "플라스틱")], candidates=[("3923", "운반용기"), ("3924", "주방용품")])
    app = AppTest.from_function(card_app, args=(f"{BASE}.{package}.view.result_view", rated_result() | {"classification": stage_case(MUSHROOM, waiting)}),
                                default_timeout=60).run()
    assert not app.exception and [line.value.split("  \n")[0] for line in app.markdown] == ["✓ **최종 제안: 0712.39-1090 기타**"]


# ==============================================================
# ③ 무관한 말은 앞 후보·카드를 지우지 않고 안내만 덧붙임
# ==============================================================
def off_topic_app(module: str):
    from importlib import import_module
    from time import perf_counter

    import streamlit as st

    view = import_module(module)

    if "result" not in st.session_state:
        st.session_state["result"] = {
            "question": "말린 버섯", "status": "ANSWERED", "seconds": 1.0, "answer": "후보는 0712.39입니다.", "choices": {"facts": []},
            "documents": [], "gaps": [], "notices": [], "problems": [], "restrictions": [], "steps": [],
            "hs_candidates": [{"hs6": "071239", "name": "건조한 채소", "component": "버섯", "grade": "C", "basis": "", "reason": ""}]}
        st.session_state["turns"] = [{"role": "user", "text": "말린 버섯"}, {"role": "assistant", "text": "후보는 0712.39입니다."}]
        st.session_state["free_abc"] = "오늘 서울 날씨 어때?"
        request = view.QuestionRequest(question="말린 버섯", search_only=False, started=perf_counter(), choices={"facts": []},
                                       note="오늘 서울 날씨 어때?")
        view.save_result(request, {"status": "WITHHELD", "withheld_reason": "out_of_scope", "answer": "답하지 않습니다."})
        st.session_state["used"] = view.followups_used()
    view.show_saved_result()


@pytest.mark.parametrize("package", PACKAGES)
def test_off_topic_keeps_previous_candidates(package):
    app = AppTest.from_function(off_topic_app, args=(f"{BASE}.{package}.view.result_view",), default_timeout=60).run()

    assert not app.exception
    assert app.session_state["result"]["hs_candidates"][0]["hs6"] == "071239"
    assert app.session_state["used"] == 0 and app.session_state["free_abc"] == ""
    assert app.session_state["turns"][-2]["text"] == "오늘 서울 날씨 어때?"
    assert any("관련 없는 말" in item.value for item in app.warning)
    assert any("후보는 0712.39-□□□□입니다." in item.value for item in app.info)


# ==============================================================
# 세율 행: 표시 번호 수 제한 밖의 번호를 골라도 그 번호의 값을 쓰고, 없으면 다른 번호 값으로 대신하지 않음
# ==============================================================
def rate_row(code: str, kind: str, value: str) -> dict:
    return {"territory": "KOR", "hs6": "850440", "national_code": code, "national_name": "", "rate_kind": kind, "raw": "",
            "value": value, "form": "AD_VALOREM", "agreement": None, "rate_kind_name": "", "validity": "CONFIRMED",
            "valid_start": "20260101", "valid_end": "20261231", "source_as_of": None, "row": ""}


def picked_result(picked: str, hidden: list) -> dict:
    return {"status": "ANSWERED", "badge": "C", "gaps": [], "choices": {}, "classification": stage_case(done_item("충전기", picked, "나")),
            "reference": {"evaluated_date": "20261223"},
            "hs_candidates": [{"hs6": "850440", "name": "정지형 변환기", "component": "충전기", "grade": "C"}],
            "national_codes": {"850440": [{"code": "8504401010", "name": "가"}, {"code": "8504403090", "name": "나"}]},
            "documents": [{"id": "TARIFF:KOR:850440", "kind": "tariff", "title": "", "text": "",
                           "rates": [rate_row("8504401010", "A", "종가 8%"), rate_row("8504401010", "C", "종가 1%")],
                           "hidden_rates": hidden}]}


@pytest.mark.parametrize("package", PACKAGES)
def test_picked_code_beyond_the_shown_limit_uses_its_own_rates(package):
    view = import_module(f"{BASE}.{package}.view.result_view")
    result = picked_result("8504403090", [rate_row("8504403090", "A", "종가 5%"), rate_row("8504403090", "C", "종가 0%")])

    assert "세율(한국 수입 기준): 기본세율 5% · WTO협정세율 0%" in view.final_lines(result, result["classification"]["items"][0])
    assert "기본세율 5% · WTO협정세율 0%" in view.conclusion_rate_line(result)


@pytest.mark.parametrize("package", PACKAGES)
def test_picked_code_without_rates_does_not_borrow_another_code(package):
    view = import_module(f"{BASE}.{package}.view.result_view")
    result = picked_result("8504403090", [])

    assert f"세율: {view.NO_CODE_RATE}" in view.final_lines(result, result["classification"]["items"][0])
    line: str = view.conclusion_rate_line(result)
    assert view.NO_CODE_RATE in line and "8%" not in line


# ==============================================================
# 실제 관세율 자료(읽기 전용): 8504.40 은 10자리가 여럿이라 8504.40-3090 이 표시 제한 밖에 있음
# ==============================================================
@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1"
                    or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1", reason="실제 Oracle·Neo4j 읽기 전용 시험")
@pytest.mark.parametrize("package", PACKAGES)
def test_korean_tariff_document_keeps_rates_beyond_the_shown_limit(package):
    repository = import_module(f"{BASE}.{package}.repository.trade_repository").TradeRepository()
    search = import_module(f"{BASE}.{package}.service.trade_search_service").TradeSearchService(None, repository)
    view = import_module(f"{BASE}.{package}.view.result_view")
    try:
        found = search.read_rates(["KOR"], ["850440"], "20261223")[("KOR", "850440")]
        document = repository.tariff_document("KOR", "850440", "850440", found)
    finally:
        repository.close()

    assert "8504403090" not in {rate["national_code"] for rate in document["rates"]}
    mine = view.korean_rates({"documents": [document], "classification": stage_case(done_item("충전기", "8504403090", "나"))}, "850440")
    assert {rate["national_code"] for rate in mine} == {"8504403090"}
    assert (view.plain_rate(mine, "A"), view.plain_rate(mine, "C")) == ("8%", "0%")
