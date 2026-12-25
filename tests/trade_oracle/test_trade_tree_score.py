"""트리 상담 채점: 정답이 여럿인 문항(구성품별·정보 부족)과 골든셋 v4 의 짜임을 확인한다."""

import json
from collections import Counter

import pytest

from trade_compliance_assistant.evaluation.scoring import tree_score

ITEMS = json.loads((tree_score.DATA / "트리상담_v4_정답.json").read_text(encoding="utf-8"))["items"]
QUESTIONS = json.loads((tree_score.DATA / "트리상담_v4_문항.json").read_text(encoding="utf-8"))["items"]
GOLD = {item["id"]: item for item in ITEMS}


def tree(*codes: str) -> dict:
    return {"nodes": [{"code": code, "component": "물품"} for code in codes], "items": [], "questions": [], "error": ""}


# ==============================================================
# 구성품별 문항은 구성품마다의 정답이 모두 있어야 찾은 것
# ==============================================================
@pytest.mark.parametrize("codes, found", [(("7323930000",), False), (("8523511000",), False), (("7323930000", "8523511000"), True)])
def test_every_part_must_be_found(codes, found):
    result = tree_score.coverage(tree(*codes), GOLD["P04"])
    assert (result["heading"], result["hs10"]) == (found, found)


def test_single_answer_is_scored_as_before():
    assert tree_score.coverage(tree("7323930000"), GOLD["G03"])["hs10"]
    assert not tree_score.coverage(tree("3924100000"), GOLD["G03"])["heading"]


def test_answer_text_shows_parts_and_hold():
    assert tree_score.gold_text(GOLD["G03"]) == "7323930000"
    assert tree_score.gold_text(GOLD["P04"]) == "7323930000 + 8523511000"
    assert tree_score.gold_text(GOLD["W07"]) == "보류 (7323930000 + 3924100000)"


# ==============================================================
# 정보 부족 문항은 확정하지 않고 되물어야 합격. 근거 부족으로 보류만 한 것은 되물은 것이 아님
# ==============================================================
@pytest.mark.parametrize("statuses, held", [(("ASKING",), True), (("READY",), False), (("ASKING", "READY"), False), (("HELD",), False)])
def test_missing_information_must_be_asked_back(statuses, held):
    turn = tree("7323930000", "3924100000") | {"items": [{"status": status} for status in statuses]}
    record = {"id": "W07", "group": "정보 부족", "question": "그릇", "turns": {"first": turn, "facts": turn}, "error": ""}
    assert tree_score.score_record(record, GOLD["W07"])["held"] is held


# ==============================================================
# 골든셋 v4: 90문항, 문항과 정답의 짝, 정보 부족은 정답 번호를 두지 않음
# ==============================================================
def test_golden_v4_shape():
    assert len(ITEMS) == len(QUESTIONS) == len(GOLD) == 90
    assert [item["id"] for item in ITEMS] == [item["id"] for item in QUESTIONS]
    groups = {item["id"]: item["group"] for item in QUESTIONS}
    assert Counter(groups.values()) == {"단일": 30, "세트": 15, "복합": 15, "세트+복합": 10, "구성품별": 10, "정보 부족": 10}

    for item in ITEMS:
        assert ("needed" in item) == (groups[item["id"]] == "정보 부족")
        assert bool(item["hs10"]) != ("needed" in item)
        assert (len(item.get("parts", [])) >= 2) == (groups[item["id"]] in ("구성품별", "정보 부족")), item["id"]
