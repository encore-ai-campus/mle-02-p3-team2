"""화면이 질문 뒤에 붙인 답 묶음의 번호를 '질문에 적힌 HS 코드'로 읽지 않는지 확인한다 (API·DB 없이).

2026-12-22 실제 DB 점검: 6자리 질문에 답하면 "(0712.39)" 가 든 사실이 붙어 코드 조회 질문이 되었고,
후보와 규정 단계가 사라져 결과가 비거나 보류되었다.
"""

import importlib

import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
BASE = "trade_compliance_assistant"
FACT = "이 물품은 제0712호 안에서 「버섯 중 기타」(0712.39)에 해당한다"


def modules(package: str) -> tuple:
    analysis = importlib.import_module(f"{BASE}.{package}.service.question_analysis_service")
    navigation = importlib.import_module(f"{BASE}.{package}.service.trade_rule_navigation_service")
    return analysis, navigation


@pytest.mark.parametrize("package", PACKAGES)
def test_codes_in_attached_answers_are_not_question_codes(package: str) -> None:
    analysis, navigation = modules(package)
    question = navigation.question_with_facts("말린 버섯 가루의 HS 코드가 뭔가요?", {"facts": [FACT], "turn_facts": [FACT]})
    assert "(0712.39)" in question                                   # 답 사실은 질문에 그대로 붙어 있다
    assert analysis.codes_in_question(analysis.user_written(question)) == []
    assert analysis.QuestionAnalysisService(None, {}).analyze_by_rules(question).hs_codes == []


@pytest.mark.parametrize("package", PACKAGES)
def test_codes_the_user_typed_are_still_read(package: str) -> None:
    analysis, navigation = modules(package)
    question = navigation.question_with_facts("HS 0712.39 관세율을 알려 주세요", {"facts": [FACT], "turn_facts": [FACT]})
    assert analysis.codes_in_question(analysis.user_written(question)) == ["071239"]
    assert analysis.QuestionAnalysisService(None, {}).analyze_by_rules(question).hs_codes == ["071239"]


# 2026-12-22 화면 확인: 말풍선 줄은 번호별인데 '자세히 보기'의 등급 줄에는 하나만 보였다
RULE_PATH_APP = '''
from trade_compliance_assistant.{package}.view import result_view as rv
rv.render_rule_path({{"badge": "B", "status": "ANSWERED", "rule_path": {{"chapters": [], "headings": [], "questions": [], "fallback": "", "notes_used": []}},
                     "hs_candidates": [{{"hs6": "630790", "name": "그 밖의 제품", "grade": "C"}}, {{"hs6": "950300", "name": "완구", "grade": "B"}}]}})
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_detail_grade_line_lists_each_candidate(package: str, tmp_path) -> None:
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "rule_path.py"
    script.write_text(RULE_PATH_APP.format(package=package), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    lines = [line.value for line in app.markdown if line.value.startswith("근거 등급")]
    assert not app.exception and len(lines) == 1 and "6307.90" in lines[0] and "9503.00" in lines[0]
