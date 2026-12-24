"""분류 화면 전체에서 HS 번호가 □ 자리표시 규칙을 따르는지 네 패키지로 확인한다 (외부 접속·모델 호출 없음).

화면이 그린 글·보기·표·칸 이름을 모두 모아, 자리표시가 빠진 번호가 하나라도 있으면 실패한다. 새 화면을 더하다가 공통 함수를 빠뜨려도 여기서 걸린다.
모델이 쓴 글에는 일부러 점만 찍은 번호(3924.10)를 넣어 둔다. 고시·규정의 원문은 바뀌지 않아야 한다.
"""

import re
from importlib import import_module

import pytest
from streamlit.testing.v1 import AppTest

from classification_case import done_item, fact_question, stage_case, stage_item

BASE = "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
SOURCE_TEXT = "고시 원문: 3924.10-0000호로 분류한다. 소호 3924.10 참조"
NOTE_TEXT = "제39류 주 원문 3926.90 제외"
BARE = re.compile(r"(?<![\d.])\d{4}\.\d{2}(?!\d|-[\d□])|(?<![\d.:])\d{6}(?!\d)")      # 3924.10, 392410
CELL = re.compile(r"\d{2}|\d{4}|\d{6}|\d{10}")                                          # 표 칸에 번호만 덩그러니
CODES = [("39", "플라스틱"), ("3924", "식탁용품"), ("392410", "식탁용품과 주방용품")]
NOTICE_CODES = [{"entry_no": number, "name": "그릇", "code": code}                              # DB 의 고시 번호는 원문 표기 두 꼴
                for number, code in ((7, "3507.90-9000"), (8, "3924.10"))]
STEPS = {"류": ("39□□.□□-□□□□", stage_item("밥그릇", "HEADING", codes=CODES[:1], candidates=[("3924", "식탁용품"), ("3926", "그 밖의 제품")])),
         "호": ("3924.□□-□□□□", stage_item("밥그릇", "SUBHEADING", codes=CODES[:2], candidates=[("392410", "식탁용품과 주방용품"), ("392490", "기타")])),
         "소호": ("3924.10-□□□□", stage_item("밥그릇", "NATIONAL", codes=CODES, candidates=[("3924100000", "식탁용품"), ("3924109000", "기타")])),
         "세번": ("3924.10-0000", done_item("밥그릇", "3924100000", "식탁용품"))}


# ==============================================================
# 저장된 결과로 대화 화면(지난 답변·내 답·최신 답변·자세히 보기)과 사이드바를 그리는 화면
# ==============================================================
def screen(module: str, result: dict, turns: list):
    from importlib import import_module

    import streamlit as st

    view = import_module(module)
    st.session_state.setdefault("result", result)
    st.session_state.setdefault("turns", turns)
    view.show_saved_result()
    view.render_fact_sidebar()


# ==============================================================
# 화면에 나올 수 있는 칸을 모두 채운 결과. 글 칸에는 자리표시 없는 번호를 섞어 둔다
# ==============================================================
def full_result(step: str, status: str = "ANSWERED") -> dict:
    item = STEPS[step][1]
    digits = {"류": 4, "호": 6, "소호": 10}.get(step)
    questions = []

    if digits:
        pair = {4: ("3924", "3926"), 6: ("392410", "392490"), 10: ("3924100000", "3924109000")}[digits]
        questions = [fact_question(1, "음식을 담나요? (3924.10 참고)", ("음식을 담는다", pair[0]), ("장식용이다", pair[1]), stage=item["stage"])]

        if status == "WITHHELD":
            item = item | {"status": "HELD", "hold_reason": "UNKNOWN_FACT", "hold_text": "3924.10 인지 정하지 못했어요.",
                           "conditions": [{"stage": item["stage"], "text": "3924.10 용도인가요?", "status": "UNKNOWN", "codes": list(pair)}]}
            questions = []
    item = item | {"candidates": [row | {"reason": "3924.10 쪽에 가까워요."} for row in item["candidates"]],
                   "reference_candidates": [{"code": "392410", "name": "식탁용품", "reason": ""}] if step == "류" else []}
    part = stage_item("뚜껑", "SUBHEADING", "HELD", codes=CODES[:2]) | {"role": "PART", "reference_only": True}
    rate = {"national_code": "3924100000", "rate_kind": "A", "raw": "6.5%", "value": "종가 6.5%", "valid_start": "20260101", "valid_end": "20261231",
            "source_as_of": "20260101"}
    source = {"title": "출처", "provider": "관세청", "url": "https://example.com", "notice": ""}
    decision = {"entry_no": 7, "decided_hs6": ["392410"], "status": "유효", "item_name": "그릇"}
    return {"question": "밥그릇", "seconds": 1.0, "status": status, "badge": "C", "withheld_reason": "unsupported_claims" if status == "WITHHELD" else None,
            "answer": "후보는 3924.10 입니다.\n\n고시 연번 7은 3924.10 으로 정했고 3926.90 도 봤습니다. [CASE:7] [TARIFF:KOR:392410]",
            "classification": stage_case(item, part, questions=questions, evidence_codes=NOTICE_CODES),
            "choices": {"facts": ["밥그릇이다"], "turn_unknowns": ["3924.10 용도인가요?"]},
            "hs_candidates": [{"hs6": "392410", "name": "식탁용품", "component": "밥그릇", "grade": "C", "basis": "3924.10 이름", "reason": "3924.10 에 맞음",
                               "grade_reason": "3924.10 문구", "entries": [7]}],
            "code_names": {"392410": "식탁용품", "392690": "기타"}, "gaps": ["한국의 HS 392410 현재 관세율 자료가 없습니다."],
            "branch_points": ["밥그릇: 소호(6자리)에서 3924.10 / 3924.90로 갈립니다."], "verification": {"verdict": "unsupported", "attempts": 1, "recovery": None,
                                                                                         "problems": ["3924.10 은 근거에 없음"]},
            "national_codes": {"392410": [{"code": "3924100000", "name": "식탁용품"}]}, "requirements": {},
            "analysis": {"topics": ["classification", "tariff"], "importers": ["KOR"]}, "reference": {"evaluated_date": "20261224"},
            "rule_path": {"chapters": [{"chapter": "39", "name": "플라스틱", "status": "kept", "reason": "3924.10 때문", "note_quote": NOTE_TEXT}],
                          "headings": [{"heading": "3924", "name": "식탁용품", "component": "밥그릇", "reason": "3924.10 때문", "quote_found": True}],
                          "questions": [], "notes_used": [], "fallback": ""},
            "documents": [{"id": "CASE:7", "kind": "case", "title": "그릇", "text": SOURCE_TEXT, "decision": decision, "source": source},
                          {"id": "TARIFF:KOR:392410", "kind": "tariff", "title": "한국 관세율표 3924.10", "text": "세율", "territory_name": "한국", "hs6": "392410",
                           "rates": [rate, rate | {"rate_kind": "C"}], "source": source}]}


# ==============================================================
# 화면이 그린 글을 모두 모음. 반환: (글, 원문 칸의 글, 표 칸 {열 이름: 값들})
# ==============================================================
def drawn(app: AppTest) -> tuple[list[str], list[str], dict[str, list[str]]]:
    texts: list[str] = [part.value for kind in ("markdown", "info", "warning", "error", "caption", "subheader") for part in app.get(kind)]
    texts += [text for radio in app.radio for text in (radio.label, radio.help or "", *radio.options)]
    texts += [part.label for part in (*app.expander, *app.button, *app.toggle)]
    cells: dict[str, list[str]] = {}

    for frame in app.dataframe:
        for name in frame.value.columns:
            cells.setdefault(name, []).extend(str(value) for value in frame.value[name])
    return texts, [part.value for part in app.text], cells


def leaks(texts: list[str]) -> list[str]:
    return [text for text in texts if BARE.search(re.sub(r"\[?(?:TARIFF:[A-Z]+:\d+)\]?|title=\"[^\"]*\"", "", text))]


@pytest.fixture(autouse=True)
def navigation_on(monkeypatch):
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")


# ==============================================================
# 류·호·소호·세번 단계와 보류 화면: 질문·보기·결론·후보 표·근거·자세히 보기·지난 답변까지 자리표시 없는 번호가 없어야 함
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("step", list(STEPS))
@pytest.mark.parametrize("status", ["ANSWERED", "WITHHELD"])
def test_every_code_on_the_classification_screen_is_masked(package, step, status):
    module = f"{BASE}.{package}.view.result_view"
    view, result = import_module(module), full_result(step, status)
    labels = list(view.fact_labels(result, result["classification"]["questions"][0]).values()) if result["classification"]["questions"] else ["예"]
    turns = [{"role": "user", "text": "밥그릇"}, {"role": "assistant", "text": view.turn_summary(result), "line": view.turn_line(result, 1)},
             {"role": "user", "text": "고른 답", "answers": [view.answer_row("음식을 담는다", "음식을 담나요?", "", labels, labels[0], "green")]},
             {"role": "assistant", "text": "", "line": ""}]
    app = AppTest.from_function(screen, args=(module, result, turns), default_timeout=60).run()
    app.toggle[0].set_value(True).run()
    assert not app.exception
    texts, originals, cells = drawn(app)
    joined = "\n".join(texts)
    assert STEPS[step][0] in joined and leaks(texts) == []

    for name, values in cells.items():
        if name != "판단에 쓴 주 조항":
            assert leaks(values) == [] and not (name in ("HS", "HS 번호", "번호", "류", "호", "고시가 결정한 번호") and any(CELL.fullmatch(value) for value in values)), name
    assert {"3507.90-9000", "3924.10-□□□□"} <= set(cells["고시가 결정한 번호"])
    assert SOURCE_TEXT in originals and NOTE_TEXT in cells["판단에 쓴 주 조항"]                      # 원문은 그대로

    if step == "류" and status == "ANSWERED":                                               # 결론은 지금 단계보다 아래 번호를 말하지 않음
        assert "3924.10" not in "".join(part.value for part in app.info).split("관세율")[0]


# ==============================================================
# 번호를 직접 물은 결과(분류 상태 없음)도 같은 표기를 씀. 번호를 줄이지는 않음
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_direct_lookup_screen_uses_the_same_marks(package):
    result = full_result("소호") | {"classification": None, "rule_path": None, "choices": None}
    app = AppTest.from_function(screen, args=(f"{BASE}.{package}.view.result_view", result, []), default_timeout=60).run()
    app.toggle[0].set_value(True).run()
    texts, originals, cells = drawn(app)
    assert not app.exception and leaks(texts) == [] and all(leaks(values) == [] for values in cells.values())
    assert "3924.10-□□□□" in "\n".join(texts) and SOURCE_TEXT in originals


# ==============================================================
# 번호 입력 형식: 점·하이픈·공백·□ 가 있어도 같은 번호로 읽고 앞자리 0 을 지킴. 다시 넣어도 결과가 같음
# ==============================================================
FORMS = [("07", "07", "07□□.□□-□□□□"), ("0712", "0712", "0712.□□-□□□□"), ("0712.20", "071220", "0712.20-□□□□"),
         ("350790", "350790", "3507.90-□□□□"), ("3507909000", "3507909000", "3507.90-9000"), ("3507.90-9000", "3507909000", "3507.90-9000"),
         ("3507 90 9000", "3507909000", "3507.90-9000"), ("3507.90-□□□□", "350790", "3507.90-□□□□"), (" 0712.20-0000 ", "0712200000", "0712.20-0000"),
         ("07□□.□□-□□□□", "07", "07□□.□□-□□□□"), ("", "", "□□□□.□□-□□□□"), (None, "", "□□□□.□□-□□□□"), ("□□□□.□□-□□□□", "", "□□□□.□□-□□□□")]
WRONG = ["392", "39241", "3507.90-90", "abcd", "3507..90", "35□□.90-9000", "제3507호", "3507.90-90001", 712, "３５０７"]


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("value", "digits", "shown"), FORMS)
def test_every_normal_code_form_is_read(package, value, digits, shown):
    util = import_module(f"{BASE}.{package}.service.hs_code_util")
    assert (util.normalize_code(value), util.masked_code(value), util.masked_code(shown)) == (digits, shown, shown)
    assert util.full_code(value) == (shown if len(digits) == 10 else value or "")


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("value", WRONG)
def test_a_wrong_code_is_marked_instead_of_raising(package, value):
    util = import_module(f"{BASE}.{package}.service.hs_code_util")
    assert util.normalize_code(value) is None and util.masked_code(value) == f"번호 확인 필요({value})"
    assert util.full_code(value) == str(value)


# ==============================================================
# 잘못된 번호가 섞여 들어와도 화면은 끝까지 그려지고 그 칸만 확인 필요로 보임
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_a_wrong_code_does_not_stop_the_screen(package):
    result = full_result("호")
    result["classification"]["evidence_codes"] = [{"entry_no": 9, "name": "그릇", "code": "3507.9"}, *NOTICE_CODES]
    result["classification"]["items"][0]["candidates"].append({"code": "39241", "name": "잘못된 후보", "reason": ""})
    app = AppTest.from_function(screen, args=(f"{BASE}.{package}.view.result_view", result, []), default_timeout=60).run()
    app.toggle[0].set_value(True).run()
    cells = drawn(app)[2]
    assert not app.exception and "번호 확인 필요(3507.9)" in cells["고시가 결정한 번호"] and "번호 확인 필요(39241)" in cells["번호"]


# ==============================================================
# 진행 칸: 규정·후보 단계 줄도 지금 단계의 자리까지만 보임
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES[2:])
@pytest.mark.parametrize("step", ["류", "호", "소호"])
def test_progress_lines_show_the_current_stage_only(package, step):
    workflow = import_module(f"{BASE}.{package}.service.trade_workflow_service")
    result = full_result(step)
    state = {"rule_path": result["rule_path"], "classification": result["classification"], "hs_candidates": result["hs_candidates"]}

    for line in (workflow.step_result("rule_agent", state, {})[0], workflow.step_result("data_agent", {}, state)[0]):
        assert STEPS[step][0] in line and leaks([line]) == []


# ==============================================================
# 번호를 직접 고르는 예전 질문 칸이 소스에 남아 있지 않음
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_number_picking_widgets_are_gone(package):
    view = import_module(f"{BASE}.{package}.view.result_view")
    assert [name for name in ("chapter_question", "split_box", "six_box", "six_heading", "six_choices", "final_code", "national_box") if hasattr(view, name)] == []
