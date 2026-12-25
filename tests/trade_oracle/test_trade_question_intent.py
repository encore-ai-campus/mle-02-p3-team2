"""질문 의도 정리 규칙 시험: 물품 질문이 후보 검색을 건너뛰지 않는지, 모르면 되묻는지 (모델·DB 호출 없음)."""

from importlib import import_module

import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
BASE = "trade_compliance_assistant"


@pytest.fixture(params=PACKAGES)
def intent(request):
    return import_module(f"{BASE}.{request.param}.service.question_intent_service")


@pytest.mark.parametrize(("chosen", "named", "has_code", "procedure", "expected"), [
    (["classify"], True, False, False, ["classify"]),
    (["concept", "classify"], True, False, False, ["classify", "concept"]),        # 복합 질문은 하나로 줄이지 않음
    (["tariff", "classify"], True, False, False, ["classify", "tariff"]),
    (["unclear"], True, False, False, ["classify"]),                               # 물품을 찾았으면 검색
    (["classify", "compare", "tariff"], True, False, False, ["tariff", "compare"]),   # 비교는 번호 찾기를 포함
    (["classify", "unclear"], True, False, False, ["classify"]),
    (["classify"], False, False, False, ["unclear"]),                              # 물품을 못 찾았으면 되물음
    (["concept"], True, False, False, ["concept"]),                                # 설명 요청은 물품 이름이 있어도 설명
    (["concept"], True, True, False, ["classify", "concept"]),                     # 번호를 적었으면 그 번호를 찾음
    (["other"], True, False, False, ["other"]),                                    # 요리법처럼 업무 밖인 부탁
    (["classify"], False, False, True, ["concept"]),                               # 물품 없는 절차 질문
    ([], True, False, False, []),                                                  # 모델 실패면 기존 흐름
])
def test_settle_intents(intent, chosen, named, has_code, procedure, expected):
    assert intent.settle_intents(chosen, named, has_code, procedure) == expected


def test_topics_follow_intents(intent):
    assert intent.topics_for(["concept"], ["classification", "tariff"]) == ["rule"]
    assert intent.topics_for(["classify", "tariff"], []) == ["classification", "tariff"]
    assert intent.topics_for(["compare", "concept"], ["classification"]) == ["classification", "rule"]


def test_names_are_looked_up_only_when_ambiguous(intent):
    assert intent.needs_names(["unclear"]) and intent.needs_names(["other"])
    assert not intent.needs_names(["classify"]) and not intent.needs_names([])
    assert intent.words_to_find("이 물건 책 좀", ["물건", "책"]) == ["물건"]
    assert intent.words_to_find("책?", ["책"]) == ["책"]


def test_unclear_state(intent):
    assert intent.is_unclear({"intents": ["unclear"]})
    assert not intent.is_unclear({"intents": ["classify"]}) and not intent.is_unclear(None)
