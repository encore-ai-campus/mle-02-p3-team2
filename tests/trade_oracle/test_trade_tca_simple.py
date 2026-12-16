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
from trade_compliance_assistant.simple.result_view import (EXAMPLE_GROUPS, PRESENTATION_QUESTIONS, rate_comparison,
                                                                           rate_summary, short_rate)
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


@pytest.mark.parametrize("claim", [
    "일반 관세율은 0%, 한-베트남 협정세율은 30%입니다.",
    "미국의 일반 관세율은 30%입니다.",
    "상의의 관세율은 30%, 하의는 0%입니다.",
    "한-베트남 협정세율은 30%입니다.",
    "베트남의 품목번호는 한국 번호 8715.00-0000으로 확정됩니다.",
    "FTA 세율은 무조건 적용됩니다.",
    "일반 관세율은 7%입니다.",
    "일반 관세는 무관세입니다.",
    "미국 일반 세율은 Free입니다.",
])
def test_structured_tariffs_reject_generated_rate_claims(claim):
    document = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM"),
                                        ("87150000", "KORVN", "KORVN", "0%", "종가 0%", "AD_VALOREM")])
    document["text"] = "일반 30%, 한-베트남 0%, 87150000"
    assert check_answer(f"{claim} [TARIFF:VNM:871500]", "질문", [document])


def test_structured_tariff_answer_can_explain_conditions_without_making_rate_claims():
    document = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM")])
    document["text"] = "일반 30%"
    answer = "관세율은 협정과 원산지 조건에 따라 달라질 수 있습니다. [TARIFF:VNM:871500]"
    assert check_answer(answer, "질문", [document]) == []
    negated = "협정 세율은 자동으로 적용되는 것은 아닙니다. [TARIFF:VNM:871500]"
    assert check_answer(negated, "질문", [document]) == []
    contradicted = negated + " 협정 세율은 무조건 적용됩니다."
    assert check_answer(contradicted, "질문", [document])


def test_rate_table_preserves_country_code_component_and_agreement_connections():
    vietnam = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM"),
                                         ("87150000", "KORVN", "KORVN", "0%", "종가 0%", "AD_VALOREM"),
                                         ("87150000", "RCEP", "RCEP", "18%", "종가 18%", "AD_VALOREM")])
    usa = tariff("USA", "미국", [("8715000000", "MFN", None, "5%", "종가 5%", "AD_VALOREM")])
    rows = rate_comparison([vietnam, usa], [{"hs6": "871500", "component": "세트 전체"}])
    assert rows[0]["나라"] == "베트남" and rows[0]["그 나라 번호"] == "87150000"
    assert rows[0]["품목"] == "세트 전체" and rows[0]["일반 세율"] == "30%"
    assert rows[0]["한-베트남"] == "0%" and rows[0]["RCEP"] == "18%"
    assert rows[1]["나라"] == "미국" and rows[1]["일반 세율"] == "5%"
    assert rows[1]["한-베트남"] == "-" and rows[1]["RCEP"] == "-"


def test_korean_rate_codes_are_not_called_general_rate_and_unparsed_rate_keeps_source_text():
    korea = tariff("KOR", "대한민국", [("8715000000", "A", None, "관세율(%) 5", "종가 5%", "AD_VALOREM")])
    row = rate_comparison([korea], [])[0]
    assert "일반 세율" not in row and row["한국 관세율구분 부호별"] == "A 5%"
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
QUESTION_SET = Path(__file__).resolve().parents[2] / "src/trade_compliance_assistant/docs/QUESTION_SET.json"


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


def test_screen_examples_are_the_verified_ones():
    record = json.loads(QUESTION_SET.with_name("SCREEN_EXAMPLES.json").read_text(encoding="utf-8"))
    examples = [question for group in EXAMPLE_GROUPS.values() for question in group]
    # 화면에는 실제 실행에서 통과한 질문만, 같은 유형 이름으로 올린다
    assert {name: group for name, group in EXAMPLE_GROUPS.items()} == {
        name: [item["question"] for item in record["examples"] if item["group"] == name] for name in EXAMPLE_GROUPS}
    assert len(examples) == len(record["examples"])
    assert all(item["statuses"] and set(item["statuses"]) == {"ANSWERED"} for item in record["examples"])
    assert not [item for item in record["excluded"] if item["question"] in examples]
    # HS 번호를 직접 적는 예시는 직접 조회 유형에만 둔다
    assert not [q for name, group in EXAMPLE_GROUPS.items() if name != "HS 코드 직접 조회" for q in group
                if codes_in_question(q)]
    failure = next(item for item in json.loads(QUESTION_SET.read_text(encoding="utf-8"))["questions"]
                   if item["id"] == "F01")
    assert failure["question"] not in examples
    assert "실패" in failure["answer_accuracy"]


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
    text = " ".join([*(element.value for element in intro.markdown), *(element.value for element in intro.info),
                     *(element.value for element in intro.caption)])

    for expected in ("연번 57", "연번 475", "하나로 분류", "각각 따로 분류", "HS 코드를 몰라도", "중소기업",
                     "대신하지 않는", "상품 질문 → 분류 사례 찾기 → 관세율 확인 → 쉬운 답변"):
        assert expected in text
    assert "8542.31" not in text and "6109.10" not in text
    sources = app.expander[1]
    assert sources.label == "사용 데이터 및 공식 출처" and not sources.proto.expanded
    source_text = " ".join([*(element.value for element in sources.markdown), *(element.value for element in sources.warning)])
    for expected in ("685개", "674,545건", "12곳", "8542.31", "6109.10", "2025년", "2026년", "원산지", "기준일"):
        assert expected in source_text
    assert len(app.selectbox) == 2 and len(app.text_area) == 1
    app.selectbox[1].select(EXAMPLE_GROUPS["일상적인 세트상품 분류"][0]).run()
    assert not app.exception and app.text_area[0].value == EXAMPLE_GROUPS["일상적인 세트상품 분류"][0]
    assert "GraphRAG" not in text and "그래프" not in text


# ---------------------------------------------------------------- 관세율 한눈에 보기
def test_rate_summary_says_when_agreement_rate_is_not_lower():
    china = tariff("CHN", "중국", [("6402991000", "MFN", None, "10%", "종가 10%", "AD_VALOREM"),
                                  ("6402991000", "KORCN", "KORCN", "10.8%", "종가 10.8%", "AD_VALOREM"),
                                  ("6402991000", "RCEP", "RCEP", "19.2%", "종가 19.2%", "AD_VALOREM")])
    line = rate_summary([china], [])[0]
    assert "협정을 이용해도 일반 세율(10%)보다 낮아지지 않습니다" in line and "가장 낮습니다" not in line


def test_rate_summary_reads_us_free_list_only_when_it_includes_korea():
    korea_free = tariff("USA", "미국", [("6304920000", "MFN", None, "6.3%", "종가 6.3%", "AD_VALOREM"),
                                       ("6304920000", "KORUS", "KORUS", "Free (AU,BH, KR, MA)", "조건", "CONDITIONAL")])
    assert "한-미(0%)가 가장 낮습니다" in rate_summary([korea_free], [])[0]
    # 무관세 목록에 한국이 없고 한국산에 별도 세율이 붙은 표기 (미국 8704.31)
    korea_taxed = tariff("USA", "미국", [("8704310120", "MFN", None, "25%", "종가 25%", "AD_VALOREM"),
                                        ("8704310120", "KORUS", "KORUS", "Free (A+,AU,SG)25% (KR)", "조건", "CONDITIONAL")])
    line = rate_summary([korea_taxed], [])[0]
    assert "0%" not in line and "비교에서 뺐으니" in line


def test_rate_summary_does_not_pick_one_value_when_national_codes_differ_or_rate_is_unclear():
    differing = tariff("CHN", "중국", [("4202121000", "MFN", None, "10%", "종가 10%", "AD_VALOREM"),
                                      ("4202129000", "MFN", None, "6%", "종가 6%", "AD_VALOREM")])
    assert "세부 번호에 따라 세율이 다릅니다" in rate_summary([differing], [])[0]
    unclear = tariff("AUS", "호주", [("2105000052", "BASE", None, "4% DCS:Free", "숫자 해석 없음", "UNVERIFIED")])
    assert "자동으로 비교하지 않았습니다" in rate_summary([unclear], [])[0]
    truncated = {**differing, "national_count": 21, "shown_count": 6}
    assert "일부만 조회" in rate_summary([truncated], [])[0]


def test_rate_summary_orders_countries_only_when_every_general_rate_is_known():
    china = tariff("CHN", "중국", [("8423100000", "MFN", None, "6%", "종가 6%", "AD_VALOREM")])
    mexico = tariff("MEX", "멕시코", [("8423100201", "BASE", None, "15%", "종가 15%", "AD_VALOREM")])
    assert rate_summary([mexico, china], [])[0].endswith("일반 세율이 낮은 순서: 중국 6%, 멕시코 15%")
    unknown = tariff("AUS", "호주", [("8423100000", "BASE", None, "x", "숫자 해석 없음", "UNVERIFIED")])
    assert not any("낮은 순서" in line for line in rate_summary([china, unknown], []))
    korea = rate_summary([tariff("KOR", "대한민국", [("8715000000", "A", None, "5", "종가 5%", "AD_VALOREM")])], [])
    assert korea == ["대한민국 · 품목(8715.00): A 5%."]                  # 한국은 부호 그대로 보여 주고 순서를 매기지 않는다


@pytest.mark.parametrize("claim", [
    "일반 세율만 비교하면 중국보다 베트남, 베트남보다 인도의 세율이 낮은 순서입니다.",       # 실제 응답에서 나온 반대 서술
    "협정 세율 자료에서는 중국과 베트남이 인도보다 낮게 표시되어 있습니다.",
    "미국은 인도보다 관세가 저렴합니다.",
])
def test_generated_country_ranking_is_withheld(claim):
    document = tariff("CHN", "중국", [("2105000000", "MFN", None, "12%", "종가 12%", "AD_VALOREM")])
    document["text"] = "일반 12%"
    problems = check_answer(f"{claim} [TARIFF:CHN:871500]", "질문", [document])
    assert any("높낮이" in problem for problem in problems)


@pytest.mark.parametrize("sentence", [
    "아니요. 협정에 따른 세율이 일반 세율보다 항상 유리한 것은 아닙니다.",
    "조건이 맞으면 더 낮은 협정 세율을 적용받을 가능성이 있습니다.",
    "중국과 인도 중 어느 쪽이 낮은지는 위의 관세율 요약에서 확인하세요.",
])
def test_conditions_and_pointers_to_the_summary_are_not_withheld(sentence):
    document = tariff("CHN", "중국", [("2105000000", "MFN", None, "12%", "종가 12%", "AD_VALOREM")])
    document["text"] = "일반 12%"
    assert check_answer(f"{sentence} [TARIFF:CHN:871500]", "질문", [document]) == []


# ---------------------------------------------------------------- 6자리를 넘는 품목번호
def stroller_documents() -> list[dict]:
    case = {"id": "CASE:376", "kind": "case", "text": "변경 전 번호 6307.90-9000, 변경 후 번호 8715.00-0000 (2019.11.25)",
            "decision": {"decided_codes": ["8715.00-0000"]}}
    vietnam = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM")])
    return [case, {**vietnam, "text": "세번 87150000, 일반 30%"}]


@pytest.mark.parametrize("sentence", [
    "관세청 결정 사례에서는 8715.00-0000(유모차의 부분품)으로 분류했습니다.",
    "한국 번호는 8715.00-0000입니다.",
    "베트남에서 조회한 번호는 87150000입니다.",
    "한국 결정 번호는 8715.00-0000이고, 베트남 번호는 87150000입니다.",
    "관세율 자료는 2025.12.31 기준입니다.",
])
def test_long_code_found_in_evidence_with_the_right_country_is_allowed(sentence):
    assert check_answer(f"{sentence} [TARIFF:VNM:871500]", "질문", stroller_documents()) == []


@pytest.mark.parametrize(("sentence", "reason"), [
    ("관세청은 8715.00-1234로 분류했습니다.", "근거에 없는 품목번호"),
    ("베트남 번호는 87150099입니다.", "근거에 없는 품목번호"),
    ("대만 번호는 87150000123입니다.", "근거에 없는 품목번호"),
    ("베트남의 품목번호는 한국 번호 8715.00-0000으로 확정됩니다.", "어느 나라 번호인지"),
    ("베트남에 수출할 때는 8715.00-0000을 씁니다.", "어느 나라 번호인지"),
    ("미국 번호는 87150000입니다.", "어느 나라 번호인지"),
    ("번호는 8715.00-0000입니다.", "어느 나라 번호인지"),
])
def test_long_code_without_evidence_or_with_wrong_country_is_withheld(sentence, reason):
    # 인용을 앞에 둬서, 문장에 "사례" 표시가 따로 없는 경우도 확인한다
    problems = check_answer(f"[TARIFF:VNM:871500]\n{sentence}", "질문", stroller_documents())
    assert any(reason in problem for problem in problems), problems


# ---------------------------------------------------------------- 발표용 대표 질문
def test_presentation_questions_are_existing_examples_without_codes():
    assert [label.split("(")[1] for label, _, _ in PRESENTATION_QUESTIONS] == ["1홉)", "2홉)", "2홉)"]
    assert all(question in EXAMPLE_GROUPS[group] for _, group, question in PRESENTATION_QUESTIONS)


def test_presentation_question_click_fills_the_form_and_clears_the_result_without_running():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_function(intro_only_app, default_timeout=60).run()      # run=None 이라 실행하면 오류가 난다

    for number in (2, 0, 1, 1):
        _, group, question = PRESENTATION_QUESTIONS[number]
        app.session_state["result"] = {"error": "이전 결과"}
        app.button(key=f"presentation_{number}").click().run()
        assert not app.exception and not app.error
        assert (app.selectbox[0].value, app.selectbox[1].value, app.text_area[0].value) == (group, question, question)
        assert "result" not in app.session_state

    app.text_area[0].input("직접 고쳐 쓴 질문").run()
    assert app.text_area[0].value == "직접 고쳐 쓴 질문"
    app.selectbox[0].select("나라·협정별 관세율 비교").run()                  # 유형을 바꾸면 기존처럼 직접 입력으로
    assert not app.exception and app.selectbox[1].value == "직접 입력" and app.text_area[0].value == ""
    example = EXAMPLE_GROUPS["나라·협정별 관세율 비교"][0]
    app.selectbox[1].select(example).run()
    assert not app.exception and app.text_area[0].value == example


def test_model_answer_toggles_without_running_and_keeps_the_question():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_function(intro_only_app, default_timeout=60).run()      # run=None 이라 실행하면 오류가 난다
    app.text_area[0].input("입력해 둔 질문").run()

    for number in range(len(PRESENTATION_QUESTIONS)):
        app.button(key=f"model_answer_{number}").click().run()
        assert not app.exception and app.text_area[0].value == "입력해 둔 질문"
        shown = any("사전에 작성한 모범답변" in box.value for box in app.info)
        hidden = any("지원하지 않는 나라의 관세율" in box.value for box in app.warning)
        assert (shown, hidden) == ((True, False) if number == 0 else (False, True))   # ②③ 은 외국 관세율 질문
        app.button(key=f"model_answer_{number}").click().run()
        assert not any("사전에 작성한 모범답변" in box.value for box in app.info)
