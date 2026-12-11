"""TCA_ 적재 파서와 새 Simple 의 규칙 중 API·DB 없이 확인할 수 있는 것.

문서 파서 시험은 data/ 의 실제 원문 파일이 있을 때만 실행한다.
"""

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from trade_compliance_assistant.data_pipeline import source_catalog as catalog
from trade_compliance_assistant.data_pipeline.tariff_rate_parser import (parse_korean_rate,
                                                                                            parse_rate)
from trade_compliance_assistant.simple.question_analysis_service import codes_in_question
from trade_compliance_assistant.simple.result_view import EXAMPLE_GROUPS, rate_comparison, short_rate
from trade_compliance_assistant.simple.trade_answer_service import (TradeAnswerService, build_notices,
                                                                                     check_answer, readable_answer)
from trade_compliance_assistant.simple.trade_repository import rate_value
from trade_compliance_assistant.simple.trade_search_service import (cited_rules, heading_label,
                                                                                     rrf_fusion)

needs_documents = pytest.mark.skipif(not (catalog.NOTICE_FILE.exists() and catalog.SCHEDULE_FILE.exists()),
                                     reason="원문 파일 없음 (data/trade_compliance_assistant/raw)")


@pytest.mark.parametrize(("country", "raw", "form", "combine", "count"), [
    ("VNM", "18%", "AD_VALOREM", "SINGLE", 1),
    ("USA", "Free", "AD_VALOREM", "SINGLE", 1),
    ("USA", "13.5¢/kg + 6.3%", "COMPOUND", "SUM", 2),
    ("TWN", "NT$11.3/KGM or 15% whichever is higher", "CONDITIONAL", "HIGHER_OF", 2),
    ("USA", "Free (A,AU) 3.2% (JP)", "UNVERIFIED", "UNVERIFIED", 0),   # 한국이 없는 특혜 묶음
    ("AUS", "5%\nFrom 1 January 2032: 4%", "UNVERIFIED", "UNVERIFIED", 0),
])
def test_rate_strings_are_parsed_conservatively(country, raw, form, combine, count):
    parsed = parse_rate(country, raw)
    assert (parsed["RATE_FORM_CODE"], parsed["COMBINE_RULE_CODE"], len(parsed["components"])) == (form, combine, count)


def test_korean_rate_with_percent_and_unit_tax_is_compound_without_invented_unit():
    parsed = parse_korean_rate("24", "1526", "")
    assert parsed["RATE_FORM_CODE"] == "COMPOUND" and parsed["COMBINE_RULE_CODE"] == "UNVERIFIED"
    specific = parsed["components"][1]
    assert specific["CURRENCY_CODE"] is None and specific["UNIT_BASIS_CODE"] == "UNSTATED"


def test_rate_without_components_is_never_shown_as_zero():
    text = rate_value({"components": [], "combine_rule_code": "UNVERIFIED"})
    assert "숫자 해석 없음" in text and "0%" not in text


def test_conditional_rate_says_conditions_need_checking():
    part = {"component_kind": "AD_VALOREM", "rate_percent": Decimal("5"), "unit_amount": None}
    assert rate_value({"components": [part], "combine_rule_code": "CONDITIONAL"}).startswith("종가 5% ")


def test_check_answer_rejects_unknown_citation_invented_rate_and_invented_code():
    documents = [{"id": "TARIFF:VNM:330499", "text": "세번 33049990 원문 \"18%\" HS 330499"}]
    assert check_answer("MFN 18% 입니다. [TARIFF:VNM:330499]", "HS 330499 세율은?", documents) == []
    assert check_answer("MFN 18% 입니다.", "세율은?", documents) == ["답변에 근거 ID 인용이 없습니다."]
    problems = check_answer("세율은 7% 이고 번호는 8517.62 입니다. [CASE:1]", "세율은?", documents)
    assert len(problems) == 3


def test_check_answer_finds_code_split_by_line_break_in_source():
    documents = [{"id": "CASE:475", "text": "제6104.62-\n0000호(하의)"}]
    assert check_answer("하의는 6104.62-0000 후보입니다. [CASE:475]", "질문", documents) == []


def test_notices_follow_evidence():
    tariff = {"kind": "tariff", "rates": [{"agreement": "RCEP", "form": "AD_VALOREM", "territory": "VNM"}]}
    notices = " ".join(build_notices([{"kind": "case"}, tariff], [{"hs6": "330499"}]))
    assert "확정 품목분류가 아닙니다" in notices
    assert "사람이 검증하지 않았" in notices
    assert "다시 바뀌었을 수 있습니다" in notices
    assert "원산지결정기준" in notices
    assert "법적 효력이 없습니다" in notices


def test_cited_rules_are_found_in_text_without_spaces():
    found = cited_rules("관세율표제11부주제14호에서 ... 통칙제3호나목에따라")
    assert ("제11부 주", "14") in found and ("해석에 관한 통칙 제3호", None) in found


def test_codes_in_question_and_rrf():
    assert codes_in_question("2026년 베트남 HS 3304.99 관세율") == ["330499"]
    assert rrf_fusion([["a", "b"], ["b", "c"], []], 2) == ["b", "a"]


@needs_documents
def test_notice_parser_keeps_multiple_headings_and_deletion_marks():
    from trade_compliance_assistant.data_pipeline.document_parsers import parse_notice
    from trade_compliance_assistant.data_pipeline.load_documents import build_decisions

    notice = parse_notice(catalog.NOTICE_FILE)
    assert len(notice["index"]) == 685 and len(notice["entries"]) == 680
    assert notice["entries"][193]["decided_codes"] == ["8704.31-1020", "8708.99-9000"]
    decisions = {item["entry_no"]: item["row"] for item in build_decisions(notice)}
    assert decisions[2]["DECISION_STATUS_CODE"] == "REPLACED" and decisions[2]["SUCCESSOR_ENTRY_RAW"] == "231"
    assert decisions[546]["DECISION_STATUS_CODE"] == "DELETED"
    # 사람이 확인하기 전에는 단일·복수를 확정하지 않는다
    assert {row["HEADING_RESULT_CODE"] for row in decisions.values()} == {"UNVERIFIED"}


@needs_documents
def test_chunks_cover_every_unit_without_gaps():
    from trade_compliance_assistant.data_pipeline.build_chunks import schedule_chunks
    from trade_compliance_assistant.data_pipeline.document_parsers import parse_schedule

    parsed = parse_schedule(catalog.SCHEDULE_FILE)
    chunks = schedule_chunks(parsed)
    locations = {item["no"]: item for item in parsed["locations"]}

    for unit in parsed["units"]:
        start, end = locations[unit["no"]]["start"], locations[unit["no"]]["end"]
        covered = start

        for chunk in sorted((c for c in chunks if start <= c["START_OFFSET"] < end), key=lambda c: c["START_OFFSET"]):
            assert chunk["START_OFFSET"] <= covered
            covered = max(covered, chunk["END_OFFSET"])
        assert covered >= end, unit["title"]


# ---------------------------------------------------------------- 질문·답변 화면
def tariff(territory: str, name: str, rates: list[tuple]) -> dict:
    """(국가 번호, 세율 종류, 협정, 원문, 해석, 형태) 목록으로 만든 관세율 근거."""
    return {"id": f"TARIFF:{territory}:871500", "kind": "tariff", "territory_name": name,
            "rates": [{"national_code": code, "rate_kind": kind, "agreement": agreement, "raw": raw, "value": value,
                       "form": form, "national_name": "유모차"} for code, kind, agreement, raw, value, form in rates]}


def test_citations_are_shown_as_readable_source_names():
    documents = [{"id": "CASE:376", "kind": "case", "decision": {"entry_no": 376}},
                 {"id": "RULE:3", "kind": "rule", "title": "관세율표 해석에 관한 통칙 제3호"},
                 {"id": "TARIFF:VNM:871500", "kind": "tariff", "territory_name": "베트남"}]
    shown = readable_answer("가 [CASE:376] 나 [RULE:3] 다 [TARIFF:VNM:871500] 라 [CASE:999]", documents)
    assert shown == "가 [고시 연번 376] 나 [통칙 제3호] 다 [베트남 관세율표 8715.00] 라 [CASE:999]"


def test_agreement_codes_are_shown_as_names_once():
    shown = readable_answer("KORAS 0%, KORVN(한-베트남) 0%, KORIN 한-인도 0%, 한-중(KORCN) 5%, RCEP 18%", [])
    assert shown == "한-아세안 0%, 한-베트남 0%, 한-인도 0%, 한-중 5%, RCEP 18%"


def test_rate_comparison_puts_general_and_agreement_rates_side_by_side():
    documents = [tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM"),
                                       ("87150000", "KORVN", "KORVN", "0%", "종가 0%", "AD_VALOREM")]),
                 tariff("EU", "유럽연합", [("8715001000", "MFN", None, "2.700 %", "종가 2.7%", "AD_VALOREM")])]
    rows = rate_comparison(documents, [{"hs6": "871500", "component": "세트 전체"}])
    assert rows[0] == {"품목": "세트 전체", "나라": "베트남", "그 나라 번호": "87150000", "번호의 품목명": "유모차",
                       "일반 세율": "30%", "한-베트남": "0%"}
    assert rows[1]["한-베트남"] == "-"                                  # 자료가 없는 칸을 0% 로 채우지 않는다


def test_korean_rate_codes_are_not_called_general_rate_and_unparsed_rate_keeps_source_text():
    korea = tariff("KOR", "대한민국", [("8715000000", "A", None, "관세율(%) 5", "종가 5%", "AD_VALOREM")])
    row = rate_comparison([korea], [])[0]
    assert "일반 세율" not in row and row["한국 부호별 (뜻 미확인)"] == "A 5%"
    unparsed = {"value": "숫자 해석 없음 (무관세라는 뜻이 아님, 원문 확인)", "form": "UNVERIFIED", "raw": "See note 3"}
    assert short_rate(unparsed) == "See note 3"


def test_heading_label_adds_parent_name_to_vague_subheading():
    assert heading_label({"name_ko": "기타", "name_en": None, "heading_name_ko": "부분품과 부속품"}) == "부분품과 부속품 > 기타"
    assert heading_label({"name_ko": "유모차", "name_en": None, "heading_name_ko": "유모차"}) == "유모차"


def test_prompt_gives_item_names_for_decided_codes():
    documents = [{"id": "CASE:376", "title": "연번 376", "locator": "443쪽", "text": "본문", "source": {"title": "고시"}}]
    messages = TradeAnswerService(client=None).build_prompt("질문", documents, [], [], {"871500": "유모차와 그 부분품"})
    assert "[번호의 품목명]\n- 8715.00: 유모차와 그 부분품" in messages[1].content


# ---------------------------------------------------------------- 평가용 질문 세트
QUESTION_SET = Path(__file__).resolve().parents[2] / "docs/trade_oracle/QUESTION_SET.json"


def test_question_set_is_consistent_with_its_sources():
    questions = json.loads(QUESTION_SET.read_text(encoding="utf-8"))["questions"]
    assert 30 <= len(questions) <= 40 and len({item["id"] for item in questions}) == len(questions)
    order = sorted(item["presentation_order"] for item in questions if item["presentation_order"])
    assert order == list(range(1, len(order) + 1)) and 8 <= len(order) <= 12

    for item in questions:
        decided = {re.sub(r"\D", "", code)[:6] for source in item["sources"] for code in source["decided_codes"]}

        if item["sources"] and item["expected_codes"]:
            assert set(item["expected_codes"]) <= decided, item["id"]    # 예상 번호는 결정 원문에 있어야 한다

        if item["hops"] == 2:
            assert item["sources"] and item["expected_tariffs"], item["id"]


def test_screen_examples_are_in_the_question_set():
    questions = {item["question"] for item in json.loads(QUESTION_SET.read_text(encoding="utf-8"))["questions"]}
    examples = [question for group in EXAMPLE_GROUPS.values() for question in group]
    assert not [question for question in examples if question not in questions]
    # HS 번호를 직접 적는 예시는 직접 조회 유형에만 둔다
    assert not [q for name, group in EXAMPLE_GROUPS.items() if name != "HS 코드 직접 조회" for q in group
                if codes_in_question(q)]


def intro_only_app():
    from trade_compliance_assistant.simple.result_view import run_app

    run_app("소개 확인", run=None)                                     # 화면을 여는 것만으로 실행 함수를 부르면 오류가 난다


def test_intro_is_collapsed_static_and_matches_the_example_cases():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_function(intro_only_app, default_timeout=60).run()
    assert not app.exception
    intro = app.expander[0]
    assert intro.label == "이 프로그램은 왜 필요한가요?"
    assert not intro.proto.expanded
    text = " ".join([*(element.value for element in intro.markdown), *(element.value for element in intro.warning),
                     *(element.value for element in intro.caption)])

    for expected in ("8542.31", "연번 57", "6109.10", "6104.62", "6108.91", "연번 475", "HS 코드를 몰라도", "중소기업",
                     "685건", "대신하지 않습니다"):
        assert expected in text
    assert "GraphRAG" not in text and "그래프" not in text
