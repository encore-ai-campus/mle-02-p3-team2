"""종류별 질문 세트(스냅샷 정답)와 네 패키지 화면의 종류별 예시·자동 답을 확인합니다.

빌더는 저장소의 Oracle 스냅샷 CSV 만 읽습니다. 화면은 Streamlit AppTest 로 질문 칸·사이드바만 그리며 Controller·DB·API 를 호출하지 않습니다.
"""

import json
from importlib import import_module

import pytest

ROOT = "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
KINDS = ("SINGLE_SHOT", "CONVERSATION", "NO_CASE_HEADING", "CHAPTER_SPLIT", "CONCEPT", "TARIFF", "DIALOGUE")


@pytest.fixture(scope="module")
def builder():
    return import_module(f"{ROOT}.tools.kind_question_set")


@pytest.fixture(scope="module")
def built(builder):
    return builder.build_outputs()


@pytest.fixture(scope="module")
def snapshot(builder):
    return builder.Snapshot()


# ==============================================================
# 초안 전부가 검증을 통과하고, 저장된 산출물이 다시 만든 내용과 같은지 (build 를 다시 돌릴 필요가 없는지)
# ==============================================================
def test_builder_passes_and_saved_files_are_current(built):
    outputs, problems = built
    assert problems == []

    for path, text in outputs.items():
        assert path.read_text(encoding="utf-8") == text, f"{path.name} 를 build 로 다시 만들어야 합니다"


# ==============================================================
# 7종이 모두 있고 초안 수만큼 만들어졌는지, ID 가 겹치지 않는지
# ==============================================================
def test_every_kind_is_built(builder):
    manifest = json.loads(builder.MANIFEST.read_text(encoding="utf-8"))
    assert tuple(manifest["counts"]) == KINDS

    for row in manifest["counts"].values():
        assert row["draft"] == row["built"] and row["built"] >= 6

    questions = json.loads(builder.QUESTION_SET.read_text(encoding="utf-8"))["questions"]
    scenarios = json.loads(builder.SCENARIOS.read_text(encoding="utf-8"))["scenarios"]
    ids = [item["id"] for item in questions + scenarios]
    assert len(ids) == len(set(ids))
    assert {item["kind"] for item in questions} == set(builder.SINGLE_TURN_KINDS)
    assert {item["kind"] for item in scenarios} == set(builder.SCENARIO_KINDS)


# ==============================================================
# 정답은 스냅샷에서 온다: 결정 문항의 HS6 가 확정 품목과 같고, 근거 위치가 그 결정의 원문이다
# ==============================================================
def test_case_answers_come_from_snapshot(builder, snapshot):
    questions = json.loads(builder.QUESTION_SET.read_text(encoding="utf-8"))["questions"]
    scenarios = json.loads(builder.SCENARIOS.read_text(encoding="utf-8"))["scenarios"]

    for item in questions + scenarios:
        for entry in item["decision_entries"]:
            decision = snapshot.decisions[entry]
            assert decision["DCSN_STATUS_CD"] == "ACTIVE"
            decided = {row["HS6_CD"] for row in snapshot.roles(decision)[0]}
            codes = item.get("expected_codes") if "expected_codes" in item else item["expected_final"]["codes"]

            if item["kind"] != "CONCEPT":
                assert set(codes) == decided
                assert all(place["locator"].startswith(f"연번 {entry} ") for place in item["evidence"])


# ==============================================================
# 삭제·재변경 결정과 현행 표에 없는 번호는 정답 원천에서 빠진다
# ==============================================================
def test_inactive_and_missing_codes_are_rejected(builder, snapshot):
    policy = builder.decision_policy(snapshot)
    replaced = [row["entry"] for row in policy["inactive_decisions"]["REPLACED"]]
    deleted = [row["entry"] for row in policy["inactive_decisions"]["DELETED"]]
    assert replaced == [2, 14, 46, 176] and deleted == [546]

    for entry in replaced + deleted:
        problems = []
        assert builder.decision_facts(snapshot, entry, "TEST", problems) is None
        assert problems and "S2" in problems[0]

    missing = next(entry for entry, decision in sorted(snapshot.decisions.items())
                   if decision["DCSN_STATUS_CD"] == "ACTIVE" and any(row["CURRENT_MATCH_CD"] == "NOT_FOUND" for row in snapshot.roles(decision)[0]))
    problems = []
    assert builder.decision_facts(snapshot, missing, "TEST", problems) is None
    assert "S3" in problems[0]


# ==============================================================
# 원문에 없는 사실을 쓰면 S5, 사례가 있는 호를 '사례 없는 호'로 쓰면 S6, 원문에 없는 요점은 S7 로 막는다
# ==============================================================
def test_grounding_and_no_case_checks_fail_closed(builder, snapshot):
    facts = builder.decision_facts(snapshot, 406, "TEST", [])
    problems = []
    builder.check_grounding(facts, ["마이크로폰이내장된스피커", "방수기능"], "TEST", problems)
    assert len(problems) == 1 and "방수기능" in problems[0]

    kinds = {"NO_CASE_HEADING": {"label": "사례 없는 호"}, "CONCEPT": {"label": "개념"}}
    problems = []
    assert builder.no_case_question(snapshot, {"id": "T", "kind": "NO_CASE_HEADING", "target_hs6": "851830", "question": "?"}, kinds, problems) is None
    assert "S6" in problems[0]

    problems = []
    assert builder.concept_question(snapshot, {"id": "T", "kind": "CONCEPT", "rule_unit": "해석에 관한 통칙 제1호", "question": "?",
                                               "key_points": ["지어낸 문장"]}, kinds, problems) is None
    assert "S7" in problems[0]


# ==============================================================
# 사례 없는 호 문항의 호에는 정말 결정 품목이 없고, 정답 소호가 그 호 아래에 있다
# ==============================================================
def test_no_case_headings_have_no_decisions(builder, snapshot):
    questions = json.loads(builder.QUESTION_SET.read_text(encoding="utf-8"))["questions"]
    no_case = [item for item in questions if item["kind"] == "NO_CASE_HEADING"]
    assert len(no_case) >= 10

    for item in no_case:
        heading = item["expected_headings"][0]
        assert not snapshot.heading_has_case(heading)
        assert item["expected_codes"][0] in item["allowed_codes"] and item["decision_entries"] == []


# ==============================================================
# 관세율 문항은 골든셋 V2 의 세율을 그대로 옮기고, V2 파일은 바뀌지 않았다
# ==============================================================
def test_tariff_items_copy_golden_v2(builder):
    v2 = {item["id"]: item for item in json.loads(builder.V2_QUESTION_SET.read_text(encoding="utf-8"))["questions"]}
    questions = json.loads(builder.QUESTION_SET.read_text(encoding="utf-8"))["questions"]
    manifest = json.loads(builder.MANIFEST.read_text(encoding="utf-8"))

    for item in (row for row in questions if row["kind"] == "TARIFF"):
        reference = v2[item["source"].split("GOLDEN_V2:")[1]]
        assert item["expected_tariffs"] == reference["expected_tariffs"] and item["countries"] == ["KOR"]

    assert manifest["golden_v2_question_set_sha256"] == builder.stable_sha(builder.V2_QUESTION_SET)


# ==============================================================
# 평가기(evaluate.py --question-file)가 한 차례 문항 파일을 그대로 읽는다
# ==============================================================
def test_question_set_loads_in_evaluator(builder):
    evaluate = import_module(f"{ROOT}.evaluation.runners.evaluate")
    version, questions = evaluate.load_questions(path=builder.QUESTION_SET)
    assert version == "kind-1.0-draft" and len(questions) >= 40

    for item in questions:
        for key in ("question", "expected_answer", "hold_expected", "estimated_calls_per_run", "support_scope"):
            assert key in item


# ==============================================================
# 시나리오: 자동 답이 있고, 마지막 차례 CLI 사실은 원문에 근거한 말만 담는다
# ==============================================================
def test_scenarios_have_auto_answers(builder):
    scenarios = json.loads(builder.SCENARIOS.read_text(encoding="utf-8"))["scenarios"]

    for item in scenarios:
        assert item["turns"] and item["expected_final"]["codes"]
        grounded = [turn["text"] for turn in item["turns"] if turn["action"] == "say" and turn["grounded"] and "FACT" in turn["expect"]]
        assert item["cli_final"]["facts"] == grounded

    themes = " ".join(item["theme"] for item in scenarios)
    for word in ("섞인", "애매한", "숫자", "말 바꾸기", "주제 바꾸기", "5번", "모름"):
        assert word in themes


# ==============================================================
# 네 패키지가 같은 화면 모듈을 쓰고, 7종 묶음과 관세율 지원 범위 표시용 나라를 돌려준다
# ==============================================================
def test_four_packages_share_kind_view():
    sources = {import_module(f"{ROOT}.{package}.view.question_kind_view").__file__ for package in PACKAGES}
    assert len({open(path, encoding="utf-8").read() for path in sources}) == 1

    view = import_module(f"{ROOT}.simple.view.question_kind_view")
    groups = view.kind_groups()
    assert len(groups) == 7 and all(groups.values())
    countries = view.kind_countries()
    tariff = next(items for label, items in groups.items() if "관세율" in label)
    assert all(countries[question] == ["KOR"] for question in tariff)


# ==============================================================
# AppTest: 질문 칸 (종류 고르기 → 예시 고르기 → 종류 설명·평가용 정답)
# ==============================================================
def form_app(package: str) -> None:
    from importlib import import_module

    view = import_module(f"trade_compliance_assistant.{package}.view.result_view")

    view.render_question_form("종류 확인")                                                                       # 네 패키지 모두 같은 질문 칸 (2026-12-22)


GOLDEN_PACKAGES = PACKAGES                                                                                      # 예시 질문을 골든셋 초안에서 읽는 패키지 (아래 시험, 2026-12-22 네 패키지 모두)


# ==============================================================
# AppTest: 시나리오 첫 답 뒤 사이드바 자동 답 버튼이 '이어서 답하기' 요청을 만든다 (상한·끄기도 확인)
# ==============================================================
def auto_app(package: str, followups: int) -> None:
    from importlib import import_module

    import streamlit as st

    view = import_module(f"trade_compliance_assistant.{package}.view.result_view")
    kinds = import_module(f"trade_compliance_assistant.{package}.view.question_kind_view")
    scenario = next(item for kind in kinds.kind_catalog()["kinds"] for item in kind["items"] if item["id"] == "KQ-CONV-001")
    st.session_state.setdefault("result", {"question": scenario["question"], "choices": {"facts": ["앞에서 쌓인 사실"]}})
    st.session_state.setdefault("turns", [{"role": "user", "text": "q"}] + [{"role": "assistant", "text": "a"}] * (followups + 1))
    request = view.auto_answer_request()

    if request is not None:
        st.session_state["made"] = {"question": request.question, "note": request.note, "said": request.choices.get("said"),
                                    "facts": request.choices.get("facts")}


@pytest.mark.parametrize("package", PACKAGES)
def test_auto_answer_button_makes_followup(package, monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")
    app = AppTest.from_function(auto_app, args=(package, 0), default_timeout=60).run()
    assert not app.exception
    buttons = [button for button in app.sidebar.button if button.label.startswith("▶ 1.")]
    assert len(buttons) == 1 and not buttons[0].disabled
    buttons[0].click().run()
    made = app.session_state["made"]
    assert made["said"] == made["note"] == "메리야스 편물(니트)로 만든 옷이에요."
    assert made["facts"] == ["앞에서 쌓인 사실"] and made["question"].startswith("후드 달린")
    assert app.session_state["auto_sent"]["KQ-CONV-001"] == [1]

    limited = AppTest.from_function(auto_app, args=(package, 5), default_timeout=60).run()
    assert all(button.disabled for button in limited.sidebar.button if button.label[:1] in "▶✓")

    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "0")
    off = AppTest.from_function(auto_app, args=(package, 0), default_timeout=60).run()
    assert all(button.disabled for button in off.sidebar.button if button.label[:1] in "▶✓")


# ==============================================================
# (네 패키지, 2026-12-22 사용자 요청) 질문 칸 예시는 단계별 골든셋 v2 90건: 종류 3묶음(일반·Multi-hop·근거부족),
# 예시를 고르면 질문 칸에 채워지고 평가용 기대 답이 접힌 칸에 보인다. 기존 예시 질문은 보이지 않는다
# ==============================================================
@pytest.mark.parametrize("package", GOLDEN_PACKAGES)
def test_examples_come_from_golden_draft(package):
    from streamlit.testing.v1 import AppTest

    golden = import_module(f"{ROOT}.{package}.view.golden_example_view")
    groups = golden.golden_groups()
    assert list(groups) == ["일반 (36문항)", "Multi-hop (36문항)", "근거부족 (18문항)"] and sum(map(len, groups.values())) == 90
    assert golden.GOLDEN_PATH.read_text(encoding="utf-8-sig").startswith("# Contains public sector information licensed under the Open Government Licence v3.0")  # 출처 줄이 파일에 남아 있음
    app = AppTest.from_function(form_app, args=(package,), default_timeout=60).run()
    assert not app.exception
    kind_box = next(box for box in app.selectbox if box.label in ("질문 종류", "질문 유형"))
    assert kind_box.options[:len(groups)] == list(groups)                                                      # simple·simple_graph 는 뒤에 발표용 대표 질문 묶음
    assert any(caption.value == golden.GOLDEN_SOURCE for caption in app.caption)                               # 예시 질문 출처 한 줄
    kind_box.select("Multi-hop (36문항)").run()
    example_box = next(box for box in app.selectbox if box.label.startswith("예시 질문"))
    assert "립스틱은 어떤 HS 코드로 분류하나요?" not in example_box.options                                   # 기존 예시는 없음
    question = groups["Multi-hop (36문항)"][6]                                                                  # M07 망고 처트니
    example_box.select(question).run()
    assert not app.exception and app.text_area[0].value == question
    hints = [item for item in app.expander if item.label == "평가용 기대 답 보기"]
    assert len(hints) == 1 and any("2008.99-9000" in element.value for element in hints[0].markdown)
