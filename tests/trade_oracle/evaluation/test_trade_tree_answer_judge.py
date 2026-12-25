"""가지 질문 답변 채점의 코드 부분을 실제 값으로 확인합니다 (모델 호출 없음)."""

import pytest

from trade_compliance_assistant.evaluation.scoring.tree_answer_judge import CHECKS, PROMPTS, invented_numbers, rate

CONTEXT = "3924.□□-□□□□: 플라스틱제의 식탁용품\n  3924.10-0000: 주방용품\n[제39류 주]\n제9403호의 가구는 제외한다. 2킬로그램 1,000볼트"


@pytest.mark.parametrize(("answer", "wrong"), [
    ("3924호나 3924.10-0000을 살펴보세요", []), ("제9403호의 가구는 빠져요", []), ("7323호도 있어요", ["7323"]),
    ("3924.90-9000이 맞아 보여요", ["3924.90-9000"]), ("3924.90도 보세요", ["3924.90"]), ("2026년 기준 1000원", []),
    ("질문의 8413호는 펌프예요", [])])
def test_only_numbers_missing_from_the_material_are_reported(answer, wrong):
    assert invented_numbers(answer, CONTEXT, "8413호는 뭐예요?") == wrong


def test_failed_scoring_is_not_counted_as_fail():
    assert rate(["통과", "실패", ""]) == "1/2 (50%)" and rate([""]) == "-"
    assert {check for checks in CHECKS.values() for check in checks} == set(PROMPTS)
