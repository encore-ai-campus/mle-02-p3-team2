"""'모름이면 다시 묻지 않기' 회귀 시험. 질문 문장은 2026-12-22 손난로 실DB 실행에서 실제로 나온 것 (API·DB 없이).

(가) 모름으로 답한 사실은 문장이 달라도 다시 묻지 않는다
(나) 두 호로 갈리고 사실 질문을 모두 모름으로 답하면 호 질문이 나온다
(다) 모두 모름이면 마무리 카드에 모른 사실이 보인다
"""

import importlib

import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
BASE = "trade_compliance_assistant"
ASKED = {"id": "Q1", "question": "곰인형 형태가 단순한 외형이고, 주된 쓰임이 몸을 따뜻하게 하는 손난로인가요?",
         "yes_fact": "곰인형 형태는 단순한 외형이고 주된 쓰임은 몸을 따뜻하게 하는 것이다",
         "no_fact": "곰인형 형태는 놀이용 인형의 특성이 있다", "yes_heading": "6307", "no_heading": "9503"}
REPHRASED = [("곰인형 모양은 단순한 외형이고, 주된 쓰임은 몸을 따뜻하게 하는 손난로인가요?", "9506", "9503"),
             ("곰인형은 단순한 외형이고, 주된 쓰임이 손을 따뜻하게 하는 것인가요?", "", "9503"),
             ("곰인형 모양은 주로 놀이·장난감 용도인가요, 아니면 실제 손을 따뜻하게 하는 용도인가요?", "9503", ""),
             ("이 물품은 손을 따뜻하게 하는 기능보다 곰인형 완구로 가지고 놀거나 안는 용도가 주된가요?", "9503", "")]
OTHER = "손난로의 겉감은 방직용 섬유로 된 제품인가요?"                              # 다른 사실(재질)


def load(package: str) -> tuple:
    return (importlib.import_module(f"{BASE}.{package}.service.trade_rule_navigation_service"),
            importlib.import_module(f"{BASE}.{package}.view.result_view"))


def asked_again(navigation, questions: list[tuple[str, str, str]], unknown: list) -> list[str]:
    step = navigation.RuleStep(questions=[navigation.QuestionPick(question=text, yes_fact=f"예: {text}", no_fact=f"아니요: {text}",
                                                                  yes_heading=yes, no_heading=no) for text, yes, no in questions])
    headings = [{"heading": code} for code in ("6307", "9503", "9506")]
    navigator = navigation.RuleNavigator(None, [], [], None)                        # 질문 거르기는 모델을 부르지 않음
    return [row["question"] for row in navigator.pick_questions(step, headings, [], [], unknown)]


@pytest.mark.parametrize("package", PACKAGES)
def test_unknown_fact_is_not_asked_again_in_other_words(package: str) -> None:
    navigation, _ = load(package)
    unknown = navigation.remember_unknowns({}, [ASKED])["unknown_facts"]
    assert asked_again(navigation, [(ASKED["question"], "6307", "9503"), *REPHRASED], unknown) == []
    assert asked_again(navigation, [(OTHER, "6307", ""), *REPHRASED], unknown) == [OTHER]    # 다른 사실 질문은 남음
    assert len(asked_again(navigation, REPHRASED[:1], [])) == 1                              # 모름이 없으면 묻던 대로


@pytest.mark.parametrize("package", PACKAGES)
def test_same_axis_about_other_headings_is_still_asked(package: str) -> None:
    navigation, _ = load(package)
    unknown = navigation.remember_unknowns({}, [ASKED])["unknown_facts"]
    assert not navigation.unknown_already("이 펌프의 주된 용도는 급유인가요?", "급유에 쓴다", "급유에 쓰지 않는다", {"8413", "7310"}, "", unknown)


@pytest.mark.parametrize("package", PACKAGES)
def test_unknown_facts_stay_through_later_answers(package: str) -> None:
    navigation, view = load(package)
    choices = navigation.remember_unknowns({}, [ASKED, "이 물품이 제95류에 해당하는지"])
    choices = navigation.tidy_choices(choices)
    assert [row["question"] for row in choices["unknown_facts"]] == [ASKED["question"], "이 물품이 제95류에 해당하는지"]
    for later in (navigation.merged_choices(choices, {"63": "예"}, [], {}),
                  navigation.without_choices(choices, set(), set(), set()),
                  view.split_choices(choices, {"9503": "완구", "6307": "그 밖의 제품"}, view.SIX_UNKNOWN),
                  view.six_choices(choices, "9503", view.SIX_UNKNOWN, "")):
        assert later["unknown_facts"] == choices["unknown_facts"]


def split_result(package: str, choices: dict, grade: str = "C") -> dict:
    navigation, _ = load(package)
    chapters = [{"chapter": code, "name": "", "status": "kept"} for code in ("63", "95")]
    settled = navigation.settled_after([], chapters, choices.get("unknown_facts") or [])
    return {"status": "ANSWERED", "choices": choices,
            "rule_path": {"chapters": chapters, "headings": [{"heading": "9503", "chapter": "95"}], "questions": [],
                          "settled_chapters": settled, "answered_facts": []},
            "hs_candidates": [{"component": "손난로", "hs6": "630790", "name": "그 밖의 제품 > 기타", "grade": grade},
                              {"component": "손난로", "hs6": "950300", "name": "완구 > 기타", "grade": grade}]}


@pytest.mark.parametrize("package", PACKAGES)
def test_heading_question_follows_when_every_fact_is_unknown(package: str) -> None:
    navigation, view = load(package)
    assert view.split_headings(split_result(package, {})) == {}                              # 모름 전에는 류 질문이 먼저
    choices = navigation.remember_unknowns({}, [ASKED])
    assert set(view.split_headings(split_result(package, choices))) == {"6307", "9503"}


CARD_APP = '''
from trade_compliance_assistant.{package}.view import result_view as rv
rv.render_final_card({result!r})
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_closing_card_lists_unknown_facts(package: str, tmp_path) -> None:
    from streamlit.testing.v1 import AppTest

    navigation, view = load(package)
    choices = navigation.remember_unknowns({}, [ASKED])
    choices = view.split_choices(choices, {"9503": "완구", "6307": "그 밖의 제품"}, view.SIX_UNKNOWN)   # 호 질문도 모름
    result = split_result(package, choices)
    assert view.split_headings(result) == {}                                                 # 더 물을 것이 없음
    script = tmp_path / "card.py"
    script.write_text(CARD_APP.format(package=package, result=result), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    shown = "\n".join(line.value for line in app.markdown)
    assert not app.exception and "모른다고 답한 사실" in shown and ASKED["question"] in shown and "사전심사" in shown
    assert view.unknown_closing_lines(split_result(package, {})) == []                       # 모름이 없으면 카드도 없음


# 2026-12-22 실DB 실행에서 새었던 재질문: "~로 사용"도 쓰임을 묻는 질문
@pytest.mark.parametrize("package", PACKAGES)
def test_unknown_use_asked_as_used_like_is_dropped(package: str) -> None:
    navigation, _ = load(package)
    first = {"question": "물품의 주된 기능은 채움재가 들어 있는 쿠션처럼 몸을 받치거나 침구로 쓰는 것인가요?",
             "yes_fact": "주된 기능은 침구이다", "no_fact": "주된 기능은 손난로이다", "yes_heading": "9404", "no_heading": "6307"}
    again = "손난로로 쓰는 경우, 몸을 받치거나 침구로 사용하는 쿠션처럼 속을 채운 제품인가요?"
    unknown = navigation.remember_unknowns({}, [first])["unknown_facts"]
    assert navigation.unknown_already(again, "침구로 쓰는 속을 채운 제품이다", "침구가 아니다", {"9404", "6307"}, "형태", unknown)
