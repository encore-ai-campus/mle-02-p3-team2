"""무역 업무 규칙 중 API·DB 없이 확인할 수 있는 것: 세율 표기, 답변 검사, 코드 추출, 순위 결합."""

from decimal import Decimal

from trade_compliance_assistant_postgresql.simple.question_analysis_service import codes_in_question
from trade_compliance_assistant_postgresql.simple.trade_answer_service import build_notices, check_answer
from trade_compliance_assistant_postgresql.simple.trade_repository import format_rate, number
from trade_compliance_assistant_postgresql.simple.trade_search_service import rrf_fusion

AGREEMENTS = {"RCEP": "RCEP", "KORVN": "한-베트남 FTA"}


def rate_row(**changes) -> dict:
    row = {"importer_country_code": "VNM", "rate_type": "MFN", "fta_agreement_code": None, "origin_country_code": None,
           "rate_raw": "10%", "rate_percent": Decimal("10.0000"), "parse_note": None}
    return row | changes


def tariff_document(country: str = "VNM", percent: float | None = 0.0, agreement: str | None = "KORVN") -> dict:
    text = format_rate(rate_row(importer_country_code=country, rate_type="FTA", fta_agreement_code=agreement,
                                origin_country_code="KOR", rate_raw="0%", rate_percent=Decimal("0")), AGREEMENTS)
    return {"id": f"TARIFF:{country}:330499", "kind": "tariff", "country": country, "text": text,
            "rates": [{"agreement": agreement, "percent": percent}]}


def test_null_rate_is_never_shown_as_zero():
    line = format_rate(rate_row(rate_raw="5% or 160 yen/kg, whichever is the greater", rate_percent=None,
                                parse_note="복합/조건부 표기 - 원문 확인"), AGREEMENTS)
    assert "숫자 세율 없음" in line and "무관세라는 뜻이 아님" in line
    assert "whichever is the greater" in line                       # 조건이 담긴 원문을 그대로 보여 준다
    assert "0%" not in line


def test_rcep_note_only_for_countries_without_origin_column():
    row = {"rate_type": "FTA", "fta_agreement_code": "RCEP", "origin_country_code": "KOR"}
    assert "원산지 구분이 없는 열" in format_rate(rate_row(importer_country_code="AUS", **row), AGREEMENTS)
    assert "원산지 구분이 없는 열" not in format_rate(rate_row(importer_country_code="VNM", **row), AGREEMENTS)


def test_number_trims_trailing_zeros():
    assert number(Decimal("8.0000")) == "8"
    assert number(Decimal("6.5000")) == "6.5"
    assert number(Decimal("10")) == "10"
    assert number(Decimal("0.0000")) == "0"


def test_check_answer_accepts_cited_rates():
    document = tariff_document()
    assert check_answer("협정 세율은 0% 입니다. [TARIFF:VNM:330499]", "관세율은?", [document]) == []


def test_check_answer_rejects_missing_unknown_citation_and_invented_rate():
    document = tariff_document()
    assert check_answer("협정 세율은 0% 입니다.", "관세율은?", [document]) == ["답변에 근거 ID 인용이 없습니다."]
    problems = check_answer("세율은 8% 입니다. [TARIFF:USA:330499]", "관세율은?", [document])
    assert any("TARIFF:USA:330499" in problem for problem in problems)
    assert any("8%" in problem for problem in problems)


def test_notices_state_conditions_from_evidence():
    notices = " ".join(build_notices([tariff_document("AUS", None, "RCEP")], ["330499"], "product_name"))
    assert "품명으로 추정" in notices
    assert "원산지결정기준" in notices
    assert "호주·말레이시아" in notices
    assert "숫자 값이 없습니다" in notices
    assert "법적 효력이 없습니다" in notices


def test_codes_in_question_ignores_years():
    assert codes_in_question("2026년 베트남 HS 3304.99 관세율") == ["330499"]
    assert codes_in_question("HS 8507 전지와 8517620000") == ["8507", "8517620000"]
    assert codes_in_question("2026년에 적용되는 세율") == []


def test_rrf_prefers_documents_found_by_several_methods():
    assert rrf_fusion([["a", "b"], ["b", "c"], []], 2) == ["b", "a"]
