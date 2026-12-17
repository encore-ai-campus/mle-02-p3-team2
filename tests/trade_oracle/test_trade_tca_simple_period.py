"""관세 자료의 제공 기준일, 세율 유효기간, 사용자가 요청한 기준일을 구분하는지 확인한다.

앞부분은 날짜·안내 순수 함수에 실제 문자열과 사전 값을 넣는다. 마지막 두 시험은
TRADE_TCA_INTEGRATION=1일 때만 Oracle을 읽기 전용으로 조회하며 유료 API는 사용하지 않는다.
"""

import os                                                                                                                                # Oracle 통합 시험 실행 조건 확인
from datetime import date                                                                                                                # 고정된 오늘 날짜를 질문 분석 입력으로 제공

import pytest                                                                                                                            # 매개변수 시험·Fixture·환경 조건 skip에 사용

from trade_compliance_assistant.simple.service.question_analysis_service import (codes_in_question,
                                                                                         reference_in_question)                          # 질문에서 날짜 기준과 HS 코드를 추출하는 함수
from trade_compliance_assistant.simple.service.trade_answer_service import build_notices, period_notices                                 # 세율 문서별 기준일·유효기간 안내 구성
from trade_compliance_assistant.simple.repository.trade_repository import date_text, format_rate                                         # Oracle 날짜와 관세 원문 표시 함수

TODAY = date(2026, 12, 15)                                                                                                               # 날짜 해석 시험을 실행일에 좌우되지 않게 고정


# ==============================================================
# 실제 관세 문서 처리 함수가 받는 단일 관세율 문서 모양을 구성
# ==============================================================
def tariff_doc(name: str, as_of, unknown: int = 0) -> dict:
    # 입력: 국가 표시명·원천 제공일·시작일 미확인 건수
    return {"id": f"TARIFF:{name}:871500", "kind": "tariff", "territory_name": name, "source_as_of": as_of,                              # 원천 기준일과 시험 세율 행을 묶은 Repository 반환 형식
            "start_unknown_count": unknown,
            "rates": [{"territory": name, "national_code": "87150000", "rate_kind": "MFN", "agreement": None, "raw": "5%",
                       "value": "종가 5%", "form": "AD_VALOREM", "national_name": "유모차"}]}


# ---------------------------------------------------------------- 질문의 기준 시점
# ==============================================================
# 질문 문장에서 기준일을 일반·과거 특정일·현재 확인 요청으로 구분하는지 검사
# ==============================================================
@pytest.mark.parametrize(("question", "mode", "requested"), [
    ("베트남 HS 330499 관세율은?", "GENERAL", None),
    ("2024년 5월 1일 기준 베트남 HS 330499 관세율은?", "AS_OF", "20240501"),
    ("2025-03-01 에 일본 유모차 관세율이 얼마였나요?", "AS_OF", "20250301"),
    ("2025/03/01 일본 관세율", "AS_OF", "20250301"),
    ("현재 베트남에 수출하면 어떤 관세율이 적용되나요?", "CURRENT", None),
    ("지금 일본 관세율 알려줘", "GENERAL", None),                                                                                                  # '적용·시행·유효' 가 없으면 현재 적용 여부를 묻는 질문으로 보지 않는다
    ("2025년 13월 40일 기준 관세율", "GENERAL", None),                                                                                           # 없는 날짜는 기준일로 쓰지 않는다
])
def test_question_reference_mode(question, mode, requested):
    reference = reference_in_question(question, TODAY)                                                                                   # 같은 고정 오늘 날짜로 기준 시점 질문 해석
    assert (reference["mode"], reference["requested_date"]) == (mode, requested)                                                         # 분류 모드와 정규화 날짜가 표의 기대값과 같은지 확인


# ==============================================================
# 점으로 쓴 HS 번호를 날짜로 오인하지 않고 날짜 문자열을 HS 코드에서 제외하는지 확인
# ==============================================================
def test_hs_number_with_dots_is_not_read_as_date_and_date_is_not_read_as_hs_code():
    assert reference_in_question("HS 2008.10.20 관세율", TODAY)["mode"] == "GENERAL"                                                        # 점이 포함된 HS 번호를 날짜 요청으로 오해하지 않음
    assert codes_in_question("2025-03-01 기준으로 HS 330499 관세율") == ["330499"]                                                              # ISO 날짜 숫자는 제외하고 실제 HS만 추출
    assert codes_in_question("2025년 3월 1일 HS 330499") == ["330499"]                                                                      # 한글 날짜 표기에서도 HS 코드를 분리


# ---------------------------------------------------------------- 날짜 안내 (한 번만, 의미 구분)
# ==============================================================
# 여러 국가의 제공 기준일이 같으면 공통 안내 한 건으로 합치는지 확인
# ==============================================================
def test_same_as_of_is_announced_once_for_several_countries():
    docs = [tariff_doc("미국", "20251231"), tariff_doc("일본", "20251231"), tariff_doc("베트남", "20251231")]                                   # 서로 다른 국가에 같은 제공 기준일을 설정
    notices = period_notices(docs, {"mode": "GENERAL"})                                                                                  # 기준일을 묻지 않은 질문의 안내 문구 생성
    assert len(notices) == 1 and "2025-12-31" in notices[0] and "법적 시행일이 아닙니다" in notices[0]                                             # 같은 날짜가 중복 안내되지 않고 법적 시행일과 구별되는지 확인


# ==============================================================
# 국가별 제공 기준일이 다르면 각각의 원천과 날짜를 안내하는지 확인
# ==============================================================
def test_different_as_of_is_split_by_source():
    notices = period_notices([tariff_doc("미국", "20251231"), tariff_doc("일본", "20260401")], {"mode": "GENERAL"})                          # 원천별로 서로 다른 제공 기준일을 가진 자료 입력
    assert len(notices) == 1 and "미국 2025-12-31" in notices[0] and "일본 2026-04-01" in notices[0]                                         # 국가 이름과 각 날짜의 연결이 안내문에 보존되는지 확인


# ==============================================================
# 제공일 None을 다른 날짜로 채우지 않고 미확인 상태로 유지하는지 확인
# ==============================================================
def test_null_as_of_is_reported_as_unknown_not_replaced_by_other_date():
    notices = period_notices([tariff_doc("미국", None)], {"mode": "GENERAL"})                                                              # 기준일이 없는 원천 자료는 None으로 입력
    assert len(notices) == 1 and notices[0].startswith("관세율의 원천 자료 기준일을 확인할 수 없습니다.")                                                    # 임의 날짜 대신 기준일 미확인 안내를 반환하는지 확인
    assert "연중 개정" in notices[0]                                                                                                         # 원천이 갱신될 수 있다는 제한도 함께 표시
    assert date_text(None) == "확인되지 않음"                                                                                                  # None 날짜 표시를 별도 미확인 문자열로 변환


# ==============================================================
# 유효 시작일 미확인 관세율을 제외하지 않고 합산 건수와 국가를 한 번 안내하는지 확인
# ==============================================================
def test_unknown_start_is_announced_once_with_total_and_not_excluded():
    docs = [tariff_doc("미국", "20251231", 12), tariff_doc("일본", "20251231", 30), tariff_doc("한국", "20251231", 0)]                         # 시작일 미확인 행 수가 국가별로 다른 자료 구성
    notices = period_notices(docs, {"mode": "GENERAL"})                                                                                  # 국가 자료를 합쳐 날짜 관련 공지 계산
    unknown = [n for n in notices if "유효 시작일이 원천에 없어" in n]                                                                              # 시작일 미확인 상태를 설명하는 안내만 추림
    assert len(unknown) == 1 and "42건" in unknown[0] and "미국, 일본" in unknown[0] and "제외하지 않고" in unknown[0]                              # 합계와 국가가 중복 없이 집계되고 자료 제외로 오인되지 않는지 확인


# ==============================================================
# 사용자 요청 기준일과 원천 자료 제공 기준일이 다르다고 구분해 알리는지 확인
# ==============================================================
def test_requested_date_is_distinct_from_source_as_of():
    notices = period_notices([tariff_doc("미국", "20251231", 3)], {"mode": "AS_OF", "requested_date": "20240501"})                         # 요청 기준일과 원천 제공일이 다른 사례 구성
    text = "\n".join(notices)                                                                                                            # 여러 안내를 한 문자열로 합쳐 내용 검사
    assert "2025-12-31" in text and "요청하신 기준일 2024-05-01" in text and "원천 자료 기준일과 다릅니다" in text                                          # 두 날짜를 서로 구분해 알리는지 확인
    assert "요청하신 기준일에 유효했는지" in text                                                                                                     # 과거 요청일의 법적 유효성을 확정하지 않는 안내 확인


# ==============================================================
# 현재 적용 여부를 물어도 원천 데이터만으로 법적 효력을 확정하지 않는지 확인
# ==============================================================
def test_current_question_never_confirms_current_effect():
    notices = period_notices([tariff_doc("미국", "20251231", 0)], {"mode": "CURRENT"})                                                     # 현재 적용 여부를 묻는 유형으로 안내 생성
    assert any("현재 법적으로 적용되는 세율인지는 확정하지 않습니다" in n for n in notices)                                                                     # 원천 기준일만으로 법적 현재 효력을 단정하지 않음


# ==============================================================
# 관세 문서가 없으면 날짜 안내는 생략하고 다른 데이터 이용 주의는 유지하는지 확인
# ==============================================================
def test_no_tariff_document_means_no_period_notice_and_other_notices_are_kept():
    case = {"id": "CASE:1", "kind": "case", "text": "x", "decision": {"decided_codes": []}}                                              # 관세 문서가 아닌 품목분류 사례 문서 준비
    notices = build_notices([case], [], {"mode": "CURRENT"})                                                                             # 다른 정책 안내는 유지되는지 전체 공지 생성
    assert period_notices([case], {"mode": "CURRENT"}) == []                                                                             # 관세 근거가 없으면 세율 기간 공지는 생략
    assert any("법적 효력이 없습니다" in n for n in notices)                                                                                      # 사례 자료의 법적 효력 제한 안내는 유지


# ==============================================================
# 유효기간이 확인된 행만 기간을 표시하고 시작일 미확인 행은 표시에서 구분하는지 확인
# ==============================================================
def test_validity_mark_only_on_confirmed_rate_when_mixed():
    base = {"territory": "EU", "rate_kind_code": "MFN", "rate_kind_name": "MFN(일반) 세율", "agreement_label": None,                         # 기간 검증 전의 공통 세율 표시 필드
            "rate_expression": "5%", "usage_code": None, "usage_name": None, "origin_country_code": None,
            "rate_form_code": "AD_VALOREM", "combine_rule_code": "SINGLE", "components": []}
    known = {**base, "validity_status": "CONFIRMED", "valid_start_date": "20110701", "valid_end_date": "99991231"}                       # 딕셔너리 언패킹으로 공통 세율 행에 확인된 유효기간 필드 추가
    unknown = {**base, "validity_status": "START_UNKNOWN", "valid_start_date": None, "valid_end_date": None}                             # 시작일을 모르는 상태도 같은 기본 행에서 별도로 구성
    assert "[유효 2011-07-01 ~ 종료일 미확정]" in format_rate(known, mark_validity=True)                                                         # 유효기간 확인 행에만 범위 표기가 붙는지 확인
    assert "[" not in format_rate(unknown, mark_validity=True).split("→")[1]                                                             # 미확인 행에는 반복 표시를 하지 않는다
    assert "[유효" not in format_rate(known)                                                                                               # 기본 호출에서는 유효기간 표기가 활성화되지 않는지 확인


# ---------------------------------------------------------------- 실제 Oracle (읽기 전용)
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")  # 실제 세율 유효기간 Repository 시험 공통 조건


# ==============================================================
# 실제 Repository를 모듈 범위로 생성하는 Oracle Fixture
# ==============================================================
@pytest.fixture(scope="module")
def repository():
    from trade_compliance_assistant.simple.controller.trade_controller import create_resources                                           # 실제 Controller에서 기간 검색에 필요한 업무 객체를 조립
    return create_resources()[0]                                                                                                         # 실제 업무 Controller와 동일한 조립 경로에서 Repository를 반환


# ==============================================================
# Oracle에서 읽은 실제 사용 정책을 날짜 필터 시험에 공유
# ==============================================================
@pytest.fixture(scope="module")
def policy(repository):
    return repository.load_policy()                                                                                                      # 통합 검색이 적용할 Oracle 데이터 사용 정책을 읽기 전용으로 조회


# ==============================================================
# 요청 기준일이 세율 시작일 전·후일 때 Oracle 결과가 유효기간에 맞게 달라지는지 확인
# ==============================================================
@needs_oracle
def test_validity_filter_uses_requested_date_for_korea(repository, policy):
    before = repository.rates_for(policy, ["KOR"], ["330499"], "20250101")                                                               # 유효 시작 전의 과거 기준일로 읽기 조회
    after = repository.rates_for(policy, ["KOR"], ["330499"], "20260601")                                                                # 데이터 시작 후의 기준일 결과를 별도로 읽음
    assert not before.get(("KOR", "330499"))                                                                                             # 유효 시작일(2025-11-24 이후) 전에는 조회되지 않는다
    assert after[("KOR", "330499")] and {r["validity_status"] for r in after[("KOR", "330499")]} == {"CONFIRMED"}                        # 조회된 행이 모두 시작일 확인 상태인지 확인


# ==============================================================
# 기준일을 생략하면 오늘을 사용하고 유효 종료일 당일은 검색에 포함하는지 확인
# ==============================================================
@needs_oracle
def test_default_date_is_today_and_end_date_boundary_is_inclusive(repository, policy):
    first = repository.rates_for(policy, ["KOR"], ["330499"])[("KOR", "330499")][0]                                                      # 생략된 기준일의 기본 조회에서 첫 세율 행을 선택
    end = first["valid_end_date"]                                                                                                        # 당일 포함 여부를 확인할 종료일 경계값
    assert repository.rates_for(policy, ["KOR"], ["330499"], end)[("KOR", "330499")]                                                     # 종료일 당일은 포함
