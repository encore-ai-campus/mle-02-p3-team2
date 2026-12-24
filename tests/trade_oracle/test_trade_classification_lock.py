"""분류 계층 잠금 시험: 순수 함수와 단계 판단에 실제 상태 값을 넣어 확인합니다 (모델·DB 호출 없음)."""

import importlib

import pytest

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]


def module(package: str, name: str):
    return importlib.import_module(f"{BASE}.{package}.{name}")


def decision(code: str, facts: list[str] | None = None) -> dict:
    return {"code": code, "name": code, "reason": "", "grounds": [], "facts": facts or []}


def item(selected: dict) -> dict:
    return {"item_id": "I1", "name": "세정 스프레이", "role": "SINGLE", "reference_only": False, "selected": selected, "excluded": []}


def answered(selected: dict, facts: list[str], now: list[str] | None = None) -> dict:
    case = {"turn": 1, "facts": facts, "unknowns": [], "history": [], "items": [item(selected)], "carry": {"path": {"fallback": ""}}}
    return {"case": case, "facts": facts if now is None else now}


HEADING = {"CHAPTER": decision("38"), "NOTE": decision("38"), "HEADING": decision("3808", ["효소와 박테리아가 들어 있다"])}


@pytest.mark.parametrize("package", PACKAGES)
def test_new_fact_keeps_locks_and_does_not_restart_from_chapter(package: str) -> None:
    lock = module(package, "service.trade_classification_lock_service")
    navigation = module(package, "service.trade_rule_navigation_service")
    choices = answered(HEADING, [], ["살균 성분이 없다"])

    locks, changes = lock.locks_of(choices)
    assert locks["I1"]["HEADING"]["code"] == "3808" and changes == []
    assert lock.shared_codes(choices, "HEADING") == {"3808"}
    assert navigation.resume_stage(choices) == "SUBHEADING"


@pytest.mark.parametrize("package", PACKAGES)
def test_corrected_ground_reopens_from_chapter(package: str) -> None:
    lock = module(package, "service.trade_classification_lock_service")
    navigation = module(package, "service.trade_rule_navigation_service")
    choices = answered(HEADING, ["효소와 박테리아가 들어 있다"], ["효소만 들어 있다"])

    locks, changes = lock.locks_of(choices)
    assert locks == {} and [row["stage"] for row in changes] == ["CHAPTER", "HEADING"]
    assert navigation.resume_stage(choices) == "CHAPTER"


@pytest.mark.parametrize("package", PACKAGES)
def test_corrected_lower_fact_keeps_heading(package: str) -> None:
    lock = module(package, "service.trade_classification_lock_service")
    selected = HEADING | {"SUBHEADING": decision("380894", ["살균 성분이 있다"])}
    choices = answered(selected, ["살균 성분이 있다"], ["살균 성분이 없다"])

    locks, changes = lock.locks_of(choices)
    assert set(locks["I1"]) == {"CHAPTER", "NOTE", "HEADING"} and [row["stage"] for row in changes] == ["SUBHEADING"]


@pytest.mark.parametrize("package", PACKAGES)
def test_answered_question_is_not_asked_again(package: str) -> None:
    lock = module(package, "service.trade_classification_lock_service")
    history = [{"question": "살균 또는 소독 성분이 들어 있나요?", "answer": "아니요"}]

    assert lock.asked_before("살균 또는 소독 성분이 들어있나요", history)
    assert not lock.asked_before("소매용으로 포장했나요?", history)


@pytest.mark.parametrize("package", PACKAGES)
def test_locked_heading_survives_a_different_model_pick(package: str) -> None:
    stage = module(package, "service.trade_classification_stage_service")
    names = {"380891": "살충제", "380894": "소독제", "340250": "조제 세제"}
    service = type("Names", (), {})()
    service.six_names, service.heading_names = names, {"3808": "살충제 등", "3402": "계면활성제"}
    # 모델은 이번에 다른 류(3402)와 그 아래 소호를 골랐다
    path = {"headings": [{"heading": "3402", "component": "", "reason": "", "chapter": "34"}], "questions": [], "dropped_questions": [],
            "chapters": [], "notes_used": [], "fallback": "", "whole": None}
    six = stage.SixStep([{"component": "", "hs6": "340250", "name": "조제 세제", "reason": "", "quote": "", "entries": [], "grade": "C"}], [])
    judge = stage.StageJudge(service, "질문", None, {"kind": "single", "questions": []}, {}, path, six,
                             {"I1": {key: HEADING[key] for key in HEADING}})
    target = item({}) | {"stage": "ITEM", "status": "HELD", "options": [], "candidates": [], "reference_candidates": [], "conditions": [],
                         "grade": "", "hold_reason": "", "hold_text": "", "proposal": None}
    judge.items = [target]

    judge.judge_heading(target)
    judge.judge_subheading(target)

    assert target["selected"]["HEADING"]["code"] == "3808" and target["selected"]["CHAPTER"]["code"] == "38"
    assert [row["code"] for row in target["options"]] == ["380891", "380894"]                      # 잠긴 호의 하위만
    assert all(row["code"].startswith("3808") for row in target["candidates"])
