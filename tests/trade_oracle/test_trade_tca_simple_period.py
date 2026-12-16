"""외국 관세율 날짜 안내(원천 자료 기준일 · 세율 유효기간 · 요청 기준일) 시험.

Mock 없이 실제 입력과 반환값으로 확인한다. Oracle 조회 시험은 TRADE_TCA_INTEGRATION=1 일 때만 실행한다(읽기 전용).
"""

import os
from datetime import date

import pytest

from trade_compliance_assistant.simple.question_analysis_service import (codes_in_question,
                                                                                         reference_in_question)
from trade_compliance_assistant.simple.trade_answer_service import build_notices, period_notices
from trade_compliance_assistant.simple.trade_repository import date_text, format_rate

TODAY = date(2026, 12, 15)


def tariff_doc(name: str, as_of, unknown: int = 0) -> dict:
    return {"id": f"TARIFF:{name}:871500", "kind": "tariff", "territory_name": name, "source_as_of": as_of,
            "start_unknown_count": unknown,
            "rates": [{"territory": name, "national_code": "87150000", "rate_kind": "MFN", "agreement": None, "raw": "5%",
                       "value": "종가 5%", "form": "AD_VALOREM", "national_name": "유모차"}]}


# ---------------------------------------------------------------- 질문의 기준 시점
@pytest.mark.parametrize(("question", "mode", "requested"), [
    ("베트남 HS 330499 관세율은?", "GENERAL", None),
    ("2024년 5월 1일 기준 베트남 HS 330499 관세율은?", "AS_OF", "20240501"),
    ("2025-03-01 에 일본 유모차 관세율이 얼마였나요?", "AS_OF", "20250301"),
    ("2025/03/01 일본 관세율", "AS_OF", "20250301"),
    ("현재 베트남에 수출하면 어떤 관세율이 적용되나요?", "CURRENT", None),
    ("지금 일본 관세율 알려줘", "GENERAL", None),          # '적용·시행·유효' 가 없으면 현재 적용 여부를 묻는 질문으로 보지 않는다
    ("2025년 13월 40일 기준 관세율", "GENERAL", None),     # 없는 날짜는 기준일로 쓰지 않는다
])
def test_question_reference_mode(question, mode, requested):
    reference = reference_in_question(question, TODAY)
    assert (reference["mode"], reference["requested_date"]) == (mode, requested)


def test_hs_number_with_dots_is_not_read_as_date_and_date_is_not_read_as_hs_code():
    assert reference_in_question("HS 2008.10.20 관세율", TODAY)["mode"] == "GENERAL"
    assert codes_in_question("2025-03-01 기준으로 HS 330499 관세율") == ["330499"]
    assert codes_in_question("2025년 3월 1일 HS 330499") == ["330499"]


# ---------------------------------------------------------------- 날짜 안내 (한 번만, 의미 구분)
def test_same_as_of_is_announced_once_for_several_countries():
    docs = [tariff_doc("미국", "20251231"), tariff_doc("일본", "20251231"), tariff_doc("베트남", "20251231")]
    notices = period_notices(docs, {"mode": "GENERAL"})
    assert len(notices) == 1 and "2025-12-31" in notices[0] and "법적 시행일이 아닙니다" in notices[0]


def test_different_as_of_is_split_by_source():
    notices = period_notices([tariff_doc("미국", "20251231"), tariff_doc("일본", "20260401")], {"mode": "GENERAL"})
    assert len(notices) == 1 and "미국 2025-12-31" in notices[0] and "일본 2026-04-01" in notices[0]


def test_null_as_of_is_reported_as_unknown_not_replaced_by_other_date():
    notices = period_notices([tariff_doc("미국", None)], {"mode": "GENERAL"})
    assert len(notices) == 1 and notices[0].startswith("관세율의 원천 자료 기준일을 확인할 수 없습니다.")
    assert "연중 개정" in notices[0]
    assert date_text(None) == "확인되지 않음"


def test_unknown_start_is_announced_once_with_total_and_not_excluded():
    docs = [tariff_doc("미국", "20251231", 12), tariff_doc("일본", "20251231", 30), tariff_doc("한국", "20251231", 0)]
    notices = period_notices(docs, {"mode": "GENERAL"})
    unknown = [n for n in notices if "유효 시작일이 원천에 없어" in n]
    assert len(unknown) == 1 and "42건" in unknown[0] and "미국, 일본" in unknown[0] and "제외하지 않고" in unknown[0]


def test_requested_date_is_distinct_from_source_as_of():
    notices = period_notices([tariff_doc("미국", "20251231", 3)], {"mode": "AS_OF", "requested_date": "20240501"})
    text = "\n".join(notices)
    assert "2025-12-31" in text and "요청하신 기준일 2024-05-01" in text and "원천 자료 기준일과 다릅니다" in text
    assert "요청하신 기준일에 유효했는지" in text


def test_current_question_never_confirms_current_effect():
    notices = period_notices([tariff_doc("미국", "20251231", 0)], {"mode": "CURRENT"})
    assert any("현재 법적으로 적용되는 세율인지는 확정하지 않습니다" in n for n in notices)


def test_no_tariff_document_means_no_period_notice_and_other_notices_are_kept():
    case = {"id": "CASE:1", "kind": "case", "text": "x", "decision": {"decided_codes": []}}
    notices = build_notices([case], [], {"mode": "CURRENT"})
    assert period_notices([case], {"mode": "CURRENT"}) == []
    assert any("법적 효력이 없습니다" in n for n in notices)


def test_validity_mark_only_on_confirmed_rate_when_mixed():
    base = {"territory": "EU", "rate_kind_code": "MFN", "rate_kind_name": "MFN(일반) 세율", "agreement_label": None,
            "rate_expression": "5%", "usage_code": None, "usage_name": None, "origin_country_code": None,
            "rate_form_code": "AD_VALOREM", "combine_rule_code": "SINGLE", "components": []}
    known = {**base, "validity_status": "CONFIRMED", "valid_start_date": "20110701", "valid_end_date": "99991231"}
    unknown = {**base, "validity_status": "START_UNKNOWN", "valid_start_date": None, "valid_end_date": None}
    assert "[유효 2011-07-01 ~ 종료일 미확정]" in format_rate(known, mark_validity=True)
    assert "[" not in format_rate(unknown, mark_validity=True).split("→")[1]       # 미확인 행에는 반복 표시를 하지 않는다
    assert "[유효" not in format_rate(known)


# ---------------------------------------------------------------- 실제 Oracle (읽기 전용)
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


@pytest.fixture(scope="module")
def repository():
    from trade_compliance_assistant.simple.trade_controller import create_resources
    return create_resources()[0]


@pytest.fixture(scope="module")
def policy(repository):
    return repository.load_policy()


@needs_oracle
def test_validity_filter_uses_requested_date_for_korea(repository, policy):
    before = repository.rates_for(policy, ["KOR"], ["330499"], "20250101")
    after = repository.rates_for(policy, ["KOR"], ["330499"], "20260601")
    assert not before.get(("KOR", "330499"))                                       # 유효 시작일(2025-11-24 이후) 전에는 조회되지 않는다
    assert after[("KOR", "330499")] and {r["validity_status"] for r in after[("KOR", "330499")]} == {"CONFIRMED"}


@needs_oracle
def test_default_date_is_today_and_end_date_boundary_is_inclusive(repository, policy):
    first = repository.rates_for(policy, ["KOR"], ["330499"])[("KOR", "330499")][0]
    end = first["valid_end_date"]
    assert repository.rates_for(policy, ["KOR"], ["330499"], end)[("KOR", "330499")]        # 종료일 당일은 포함
