"""의사결정 트리 시험: 트리 검사·좁히기·복구·화면 데이터를 실제 값으로 확인합니다 (모델·DB 호출 없음)."""

import importlib
import shutil
import subprocess

import pytest

from trade_compliance_assistant.simple_project_graph.service import trade_candidate_tree_service as tree_service
from trade_compliance_assistant.simple_project_graph.service import trade_supervisor_service as supervisor
from trade_compliance_assistant.simple_project_graph.service.trade_verification_service import check_required
from trade_compliance_assistant.simple_project_graph.view import candidate_tree_view as tree_view_module
from trade_compliance_assistant.simple_project_graph.service import trade_supervisor_service as supervisor

SOURCE = "효소가 들어 있는 고양이 소변 냄새 제거 스프레이. 소매용으로 포장되어 있습니다."
ITEMS = [{"item_id": "I1", "name": "냄새 제거 스프레이", "role": "SINGLE", "reference_only": False, "stage": "ITEM", "status": "HELD", "rules": [],
          "candidates": [], "options": [], "reference_candidates": [], "selected": {}, "excluded": [], "conditions": [], "hold_reason": "",
          "hold_text": "", "proposal": None, "grade": "", "verified": False}]
NAMES = {"3402": "유기계면활성제와 조제 세제", "3808": "살충제와 소독제"}
SIXES = {"3402": [{"code": "340242", "name": "비이온성"}, {"code": "340250", "name": "소매용 조제품"}],
         "3808": [{"code": "380894", "name": "소독제"}, {"code": "380899", "name": "기타"}]}
NATIONALS = {"340250": [{"code": "3402501000", "name": "조제 세제"}, {"code": "3402502000", "name": "조제 청정제"}],
             "380894": [{"code": "3808940000", "name": "소독제"}], "380899": [{"code": "3808999000", "name": "기타"}]}


def question(number: int, text: str, options: list, parent: tuple = (0, 0)) -> dict:
    return {"number": number, "question": text, "parent_question": parent[0], "parent_option": parent[1],
            "options": [{"fact": fact, "codes": codes, "quote": quote} for fact, codes, quote in options]}


def plan() -> "tree_service.TreeStep":
    return tree_service.TreeStep.model_validate({"candidates": [
        {"code": "340250", "fact_quote": "소매용으로 포장되어 있습니다", "quote": "소매용 조제품"},
        {"code": "380894", "fact_quote": "소매용으로 포장되어 있습니다", "quote": "소매용 조제품"}],              # 다른 번호의 조건: 인정 안 함
        "split_questions": [
            question(1, "살균·소독 효능을 표시해 파나요?", [("살균·소독 효능을 표시해 판다", ["3808"], "살충제와 소독제"),
                                                     ("세정만 표시해 판다", ["340250"], "소매용 조제품")]),
            question(2, "소독 성분이 들어 있나요?", [("소독 성분이 들어 있다", ["380894"], "소독제"),
                                               ("소독 성분이 없다", ["380899"], "기타")], (1, 1)),
            question(3, "콘크리트에 넣나요?", [("넣는다", ["3808"], "소매용 조제품"), ("안 넣는다", ["3402"], "조제 세제")]),   # 관련 없는 근거
            question(4, "제3808호에 해당하나요?", [("해당한다", ["3808"], "살충제와 소독제"), ("아니다", ["3402"], "조제 세제")])]})


def built() -> tuple:
    nodes = tree_service.build_nodes({"I1": ["3402", "3808"]}, NAMES, SIXES, NATIONALS)
    tree = tree_service.checked_tree(plan(), ITEMS, nodes, {}, SOURCE)
    case = {"turn": 1, "kind": "single", "items": [dict(row) for row in ITEMS], "history": [], "changes": [], "carry": {}}
    return tree, case


def test_unrelated_grounds_and_legal_questions_are_dropped():
    tree, _ = built()

    assert [row["id"] for row in tree["questions"]] == ["Q1", "Q2"]
    assert [row["code"] for row in tree["base"]] == ["340250", "3808"]           # 관련 있는 조건만 시작 후보를 좁힘


def test_one_fact_passes_several_levels_and_next_question_comes_from_official_names():
    tree, case = built()
    first, research = tree_service.apply_picks(case, tree, {}, True)
    assert first["items"][0]["status"] == "ASKING" and not research

    narrowed, _ = tree_service.apply_picks(first, tree, {"Q1": [1]}, True)
    assert narrowed["items"][0]["selected"]["SUBHEADING"]["code"] == "340250"     # 호 질문을 따로 거치지 않음
    shown, live, _, _ = tree_service.follow(tree, {"Q1": [1]})
    assert [row["id"] for row in shown] == ["Q1", "C|I1|3402501000|3402502000"] and live["I1"] == ["340250"]

    done, research = tree_service.apply_picks(narrowed, tree, {"Q1": [1], shown[1]["id"]: [0]}, True)
    assert done["items"][0]["status"] == "READY" and done["items"][0]["selected"]["NATIONAL"]["code"] == "3402501000" and not research


def test_child_opens_only_under_its_option_and_changing_answers_restores():
    tree, case = built()

    assert [row["id"] for row in tree_service.follow(tree, {})[0]] == ["Q1"]
    assert [row["id"] for row in tree_service.follow(tree, {"Q1": [0]})[0]] == ["Q1", "Q2"]
    done, _ = tree_service.apply_picks(case, tree, {"Q1": [0], "Q2": [0]}, True)
    assert done["items"][0]["selected"]["NATIONAL"]["code"] == "3808940000"
    assert "340250" in {row["code"] for row in done["items"][0]["excluded"]}

    changed, _ = tree_service.apply_picks(done, tree, {"Q1": [1]}, True)
    assert "340250" not in {row["code"] for row in changed["items"][0]["excluded"]}


def test_unknown_holds_and_none_of_these_asks_for_research():
    tree, case = built()
    held, research = tree_service.apply_picks(case, tree, {"Q1": "모름"}, True)
    assert held["items"][0]["status"] != "READY" and not research

    _, research = tree_service.apply_picks(case, tree, {"Q1": "없음"}, True)
    assert research


def test_no_model_question_still_asks_between_remaining_candidates():
    nodes = tree_service.build_nodes({"I1": ["3402", "3808"]}, NAMES, SIXES, NATIONALS)
    tree = tree_service.checked_tree(None, ITEMS, nodes, {}, SOURCE)

    assert [row["id"] for row in tree_service.follow(tree, {})[0]] == ["C|I1|3402|3808"]
    shown, live, _, _ = tree_service.follow(tree, {"C|I1|3402|3808": [1]})
    assert shown[-1]["id"] == "C|I1|380894|380899" and live["I1"] == ["3808"]


def test_required_code_follows_confirmed_digits():
    rows = [{"component": "냄새 제거 스프레이", "hs6": "380894"}]
    item = ITEMS[0] | {"status": "HELD", "selected": {"HEADING": {"code": "3808"}}}

    assert check_required("3808.□□ 까지 좁혔어요", rows, {"items": [item]}) == []
    assert check_required("번호를 더 확인해야 해요", rows, {"items": [item | {"selected": {}}]}) == []
    assert check_required("3808 까지", rows, {"items": [item | {"status": "READY", "selected": {"SUBHEADING": {"code": "380894"}}}]})


def test_supervisor_skips_answer_and_verification_while_asking():
    tree, case = built()
    first, _ = tree_service.apply_picks(case, tree, {}, True)
    state = {"analysis": {"in_scope": True}, "plan": {}, "classification": first, "search_only": False, "evidence": []}

    update = supervisor.decide(state)
    assert update["next_agent"] == "finish" and update["status"] == "ANSWERED" and "아래 질문에 답해" in update["answer"]


def group_case() -> tuple:
    group = ["식탁용품과 주방용품"]
    nodes = tree_service.build_nodes({"I1": ["6912", "3924"]}, {"6912": "도자제 식탁용품(자기제의 것은 제외한다)", "3924": "플라스틱 식탁용품"},
                                     {"6912": [{"code": "691200", "name": "도자제 식탁용품"}], "3924": [{"code": "392410", "name": "식탁용품과 주방용품"}]},
                                     {"691200": [{"code": "6912001020", "name": "공기, 대접과 접시", "groups": group},
                                                 {"code": "6912002000", "name": "가정용품"}],
                                      "392410": [{"code": "3924100000", "name": "식탁용품과 주방용품"}]})
    tree = tree_service.checked_tree(None, ITEMS, nodes, {}, SOURCE)
    return tree, {"turn": 1, "kind": "single", "items": [dict(row) for row in ITEMS], "history": [], "changes": [], "carry": {}}


def test_hierarchy_keeps_groups_and_every_branch_stays_selectable():
    tree, case = group_case()
    item = tree_service.hierarchy(case, tree, {"I1": "6912001020"}, {})["items"][0]
    heading, other = item["nodes"]
    six = heading["children"][0]

    assert heading["pick"] == "" and other["code"] == "3924.□□-□□□□" and item["shown"] == "6912.00-1020"
    assert [row["label"] for row in six["children"]] == ["식탁용품과 주방용품", "가정용품"]
    assert six["children"][0]["children"][0]["pick"] == "6912001020" and six["pick"] == "691200"
    assert other["children"][0]["pick"] == "3924100000" and other["children"][0]["code"] == "3924.10-0000"   # 하나뿐이면 10자리 한 줄
    context = tree_service.branch_context(case, tree, {"I1": "6912001020"}, "item:I1")
    assert "내가 고른 번호: 6912.00-1020" in context and "플라스틱 식탁용품" in context


def review_plan(**values) -> "tree_service.SelectionReview":
    return tree_service.SelectionReview.model_validate({"items": [{"code": "6912001020", "verdict": "불일치", "reason": "재질이 달라요.",
                                                                  "fact_quote": "소매용으로 포장되어 있습니다", "quote": "자기제의 것은 제외한다",
                                                                  "alternatives": ["3924100000", "9999999999"], **values}]})


def test_mismatch_needs_both_grounds_and_selected_code_stays_first():
    tree, case = group_case()
    selected = {"I1": "6912001020"}
    proven = tree_service.checked_review(review_plan(), tree, selected, SOURCE)
    unproven = tree_service.checked_review(review_plan(quote="원문에 없는 조건"), tree, selected, SOURCE)

    assert proven[0]["verdict"] == "불일치" and proven[0]["alternatives"] == ["3924100000"]
    assert unproven[0]["verdict"] == "확인 필요" and unproven[0]["alternatives"] == []

    done = tree_service.apply_selection(case, tree, proven)
    assert done["items"][0]["status"] == "HELD" and done["items"][0]["selected"]["NATIONAL"]["code"] == "6912001020"
    assert [row["hs6"] for row in tree_service.review_rows(done)] == ["691200", "392410"]
    assert not tree_service.is_asking(done)

    kept = tree_service.apply_selection(case, tree, tree_service.checked_review(review_plan(verdict="맞음"), tree, selected, SOURCE))
    assert kept["items"][0]["status"] == "READY" and [row["hs6"] for row in tree_service.review_rows(kept)] == ["691200"]

    unsure = tree_service.apply_selection(case, tree, tree_service.checked_review(review_plan(verdict="확인 필요"), tree, selected, SOURCE))
    assert unsure["items"][0]["status"] == "HELD" and unsure["items"][0]["hold_reason"] == "REVIEW_NEEDED"
    record = tree_service.selection_record(tree_service.apply_selection(case, tree | {"selected": selected}, tree_service.checked_review(
        review_plan(verdict="확인 필요"), tree, selected, SOURCE)))[0]
    assert [row[1] for row in record["rows"] if row[3]] == ["6912.□□-□□□□", "6912.00-□□□□", "6912.00-1020"]
    assert any(not row[3] and row[1] == "6912.00-2000" for row in record["rows"]) and record["others"][0][0] == "3924.□□-□□□□"
    assert "검토 결과는 '확인 필요'" in tree_service.review_answer(unsure) and "### 더 확인할 것" in tree_service.review_answer(unsure)

    routed = supervisor.decide({"analysis": {"in_scope": True, "procedure": False}, "plan": {"search": False, "graph": [], "rule_navigation": False,
                                "data": False}, "classification": unsure, "search_only": False, "evidence": [],
                                "hs_candidates": [], "code_names": {}})
    assert routed["next_agent"] == "finish" and routed["status"] == "ANSWERED"      # 설명문 작성·검증으로 가지 않음
    assert tree_service.checked_review(None, tree, selected, SOURCE)[0]["verdict"] == "확인 필요"


def test_tree_screen_script_is_valid_javascript(tmp_path):
    node = shutil.which("node")

    if not node:
        pytest.skip("node 가 없어 화면 스크립트 문법을 확인하지 못함")
    script = tmp_path / "tree.mjs"
    script.write_text(tree_view_module.TREE_JS, encoding="utf-8")

    assert subprocess.run([node, "--check", str(script)], capture_output=True).returncode == 0


def asking_case() -> dict:
    tree, case = built()
    return tree_service.apply_picks(case, tree, {}, True)[0]


# 기준 패키지: 설정이 켜졌을 때만 트리를 쓰고, 질문 중·검토 뒤에는 답변을 만들지 않음
@pytest.mark.parametrize("package", ["simple", "simple_graph"])
def test_baseline_supervisor_shows_tree_without_generating_an_answer(package):
    routing = importlib.import_module(f"trade_compliance_assistant.{package}.service.trade_supervisor_service")
    state = {"analysis": {"in_scope": True, "procedure": False}, "search_only": False, "classification": asking_case(),
             "plan": {"search": False, "graph": [], "rule_navigation": False, "tariff": False}}
    update = routing.decide(state)
    assert (update["next_agent"], update["status"]) == ("finish", "ANSWERED")


@pytest.mark.parametrize("package", ["simple", "simple_graph"])
def test_baseline_tree_is_off_by_default(package, monkeypatch):
    config = importlib.import_module(f"trade_compliance_assistant.{package}.config")
    monkeypatch.delenv("TRADE_CANDIDATE_TREE", raising=False)
    assert not config.candidate_tree_enabled()
