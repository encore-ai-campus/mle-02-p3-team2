"""번호를 고른 뒤의 이어 묻기: 물은 것에는 답하고, 새 사실이 고른 번호와 맞지 않으면 트리를 다시 만드는지 확인합니다.

모델과 DB 를 부르지 않습니다. 실제 모델 확인은 test_trade_live_flow.py 에 있습니다.
"""

from importlib import import_module

import pytest

from test_trade_candidate_tree import group_case, review_plan, SOURCE, tree_service

PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
BASE = "trade_compliance_assistant"


def reviewed(verdict: str = "맞음") -> dict:
    tree, case = group_case()
    selected = {"I1": "6912001020"}
    review = tree_service.checked_review(review_plan(verdict=verdict), tree | {"selected": selected}, selected, SOURCE)
    return tree_service.apply_selection(case, tree | {"selected": selected}, review)


def load(package: str, name: str):
    return import_module(f"{BASE}.{package}.service.{name}")


@pytest.mark.parametrize("package", PACKAGES)
def test_a_question_keeps_the_card_and_a_fact_is_reviewed_again(package):
    follow = load(package, "trade_followup_service")
    case = reviewed()

    assert follow.only_asks({"case": case, "turn_questions": ["한미 FTA 세율은요?"]}) and follow.follow_questions({"case": case, "turn_questions": ["세율은요?"]}) == ["세율은요?"]
    assert not follow.only_asks({"case": case, "turn_questions": ["세율은요?"], "turn_facts": ["플라스틱이에요"]})
    assert not follow.is_follow_up({"case": group_case()[1]}) and follow.follow_questions({"turn_questions": ["세율은요?"]}) == []
    told = {"case": case, "turn_facts": ["플라스틱이에요"]}
    assert not follow.needs_new_tree(told, case)
    clash = case | {"tree": case["tree"] | {"review": [case["tree"]["review"][0] | {"verdict": "불일치"}]}}
    assert not follow.needs_new_tree({"case": clash, "turn_questions": ["세율은요?"]}, clash)    # 불일치여도 묻기만 하면 번호를 그대로 둠
    assert follow.needs_new_tree(told, clash) and "6912.00-1020" in follow.new_tree_note(clash, {"turn_facts": ["플라스틱이에요"]})


@pytest.mark.parametrize("package", PACKAGES)
def test_supervisor_answers_the_question_before_finishing(package):
    routing = load(package, "trade_supervisor_service")
    case = reviewed()
    state = {"analysis": {"in_scope": True, "procedure": False}, "search_only": False, "classification": case, "evidence": [],
             "plan": {"search": False, "graph": [], "rule_navigation": False, "tariff": False, "data": False}, "choices": {"case": case, "turn_questions": ["세율은요?"]}}
    assert routing.decide(state)["next_agent"] == "answer_agent"
    done = routing.decide(state | {"answer": "한미 FTA 세율은 0%예요."})
    assert (done["next_agent"], done["status"], done["answer"]) == ("finish", "ANSWERED", "한미 FTA 세율은 0%예요.")
    assert routing.decide(state | {"choices": {"case": case}})["answer"] == tree_service.review_answer(case)      # 묻지 않았으면 검토 결과만


def test_context_holds_the_chosen_number_and_only_known_rates_pass(without_db):
    follow = load("simple_project_graph", "trade_followup_service")
    case = follow.remember_answer(reviewed(), ["관세율은요?"], "기본세율은 8%예요.")
    rates = [{"national_code": "6912001020", "rate_kind": kind, "rate_kind_name": name, "value": value} for kind, name, value in (("A", "기본세율", "종가 8%"), ("FUS1", "한미 FTA 협정세율", "종가 0%"))]
    text = follow.follow_context(case, ["도자기로 만들었어요"], [{"id": "TARIFF:KOR:691200", "kind": "tariff", "rates": rates}],
                                 {"691200": {"checked": 1, "total": 1, "items": [{"hs_cd": "6912001020", "law_nm": "식품위생법", "doc_nm": "수입신고확인증", "agency_nm": "식약처"}]}})

    assert all(word in text for word in ("6912.00-1020", "종가 0%", "식품위생법", "도자기로 만들었어요", "기본세율은 8%예요."))
    assert follow.unknown_rates("한미 FTA 는 0%이고 기본은 8.0%예요", text) == [] and follow.unknown_rates("5.5%예요", text) == ["5.5%"]


@pytest.mark.parametrize("package", PACKAGES)
def test_questions_after_the_choice_do_not_use_up_the_consultation(package, monkeypatch):
    import streamlit as st
    view = import_module(f"{BASE}.{package}.view.result_view")
    state = {"turns": [{"role": "user", "text": "그릇"}, {"role": "assistant", "text": "트리"}]}
    monkeypatch.setattr(st, "session_state", state)
    case = reviewed()
    result = {"question": "그릇", "status": "ANSWERED", "answer": "0%예요.", "classification": case, "choices": {"case": case, "turn_questions": ["세율은요?"]}, "hs_candidates": []}
    request = view.QuestionRequest(question="그릇", search_only=False, started=0.0, choices={"case": case}, note="세율은요?", answers=[])

    view.add_turns(request, result)
    assert view.followups_used() == 0 and state["turns"][-1]["text"] == "0%예요."
    view.add_turns(request, result | {"choices": {"case": case, "turn_facts": ["플라스틱이에요"]}})
    assert view.followups_used() == 1


@pytest.mark.parametrize("package", ["simple_project", "simple_project_graph"])
def test_the_answer_step_may_keep_the_question_and_answer(package):
    reads, writes = load(package, "trade_workflow_service").AGENT_STATE["answer_agent"]
    assert "choices" in reads and "classification" in writes                   # 빠지면 번호를 고른 뒤 묻는 순간 멈춤
