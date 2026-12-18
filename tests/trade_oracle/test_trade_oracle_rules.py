"""구형 simple_project_graph에서 사용하던 순수 업무 규칙 시험의 보존 파일이다.

모듈 시작의 pytest.skip 때문에 현재 TCA_ 시험 수집에서는 전체가 비활성화된다. 비활성화 전
본문은 합성 입력으로 세율 표시·답변 검사·HS 추출·RRF 순위를 확인했으며 DB나 API는 필요하지 않았다.
"""

from decimal import Decimal                                                                                                              # 세율 값 비교에서 소수 정밀도를 보존

import pytest                                                                                                                            # 구형 시험 파일 전체를 수집 대상에서 제외

# 현재 구현과 데이터 구조가 달라졌으므로 현행 시험이 아니라는 점을 모듈 수준에서 명시한다.
pytest.skip("옛 TC_ 기반 simple_project_graph 의 규칙 시험. 2026-12-16 TCA_ 구조로 교체해 더 이상 맞지 않는다 (test_trade_tca_simple_project_graph.py)",
            allow_module_level=True)                                                                                                     # 현재 수집에서 구형 규칙 테스트를 제외하고 기록은 유지

# 다음 import와 테스트 함수는 구형 계약의 기록이며 위에서 모듈 skip이 발생하면 실행되지 않는다.
from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import codes_in_question       # 구형 질문에서 HS 번호를 추출하던 순수 함수
from trade_compliance_assistant.simple_project_graph.service.trade_answer_service import build_notices, check_answer  # 구형 답변 주의 문구·코드 검사 함수
from trade_compliance_assistant.simple_project_graph.repository.trade_repository import format_rate, number           # 구형 관세 행의 원문 표시·숫자 변환 함수
from trade_compliance_assistant.simple_project_graph.service.trade_search_service import rrf_fusion                   # 구형 검색 결과 순위 결합 함수

AGREEMENTS = {"RCEP": "RCEP", "KORVN": "한-베트남 FTA"}                                                                                      # 구형 표시 함수가 코드값을 협정명으로 바꿀 때 쓰는 입력 자료


# ==============================================================
# 정책 규칙 테스트용 관세 행을 기본값 위에 선택 필드로 덮어써 구성
# ==============================================================
def rate_row(**changes) -> dict:
    # dict의 | 연산은 기본 필드를 보존하고 changes의 같은 키만 새 값으로 교체한다.
    # 입력: 변경할 행 값; 반환: Repository 세율 표시 함수가 읽는 딕셔너리
    row = {"importer_country_code": "VNM", "rate_type": "MFN", "fta_agreement_code": None, "origin_country_code": None,                  # 공통 세율 행의 기본 국가·협정·원산지 필드
           "rate_raw": "10%", "rate_percent": Decimal("10.0000"), "parse_note": None}
    return row | changes                                                                                                                 # 기본 딕셔너리는 유지하고 시험별 같은 이름의 키만 병합 값으로 교체


# ==============================================================
# 국가·협정·세율 행을 실제 답변 검증기가 받는 관세 근거 문서 모양으로 조립
# ==============================================================
def tariff_document(country: str = "VNM", percent: float | None = 0.0, agreement: str | None = "KORVN") -> dict:
    text = format_rate(rate_row(importer_country_code=country, rate_type="FTA", fta_agreement_code=agreement,                            # 기존 표시 함수를 사용해 업무 입력을 실제 화면 형식으로 변환
                                origin_country_code="KOR", rate_raw="0%", rate_percent=Decimal("0")), AGREEMENTS)
    return {"id": f"TARIFF:{country}:330499", "kind": "tariff", "country": country, "text": text,                                        # 검색기가 읽는 Tariff 근거 문서 형식 반환
            "rates": [{"agreement": agreement, "percent": percent}]}


# ==============================================================
# 복합·조건부 세율의 수치 부분이 없어도 무관세 0%로 표시하지 않는지 확인
# ==============================================================
def test_null_rate_is_never_shown_as_zero():
    line = format_rate(rate_row(rate_raw="5% or 160 yen/kg, whichever is the greater", rate_percent=None,                                # 단위 기준이 복합이라 단일 숫자로 파싱되지 않는 원문 입력
                                parse_note="복합/조건부 표기 - 원문 확인"), AGREEMENTS)
    assert "숫자 세율 없음" in line and "무관세라는 뜻이 아님" in line                                                                                  # 숫자 파싱 실패를 0% 면세로 오해하지 않도록 안내 확인
    assert "whichever is the greater" in line                                                                                            # 조건이 담긴 원문을 그대로 보여 준다
    assert "0%" not in line                                                                                                              # 원천에 없는 무관세 수치가 추가되지 않았는지 확인


# ==============================================================
# RCEP 안내가 원산지 구분 열의 존재 여부에 따라 달라지는지 확인
# ==============================================================
def test_rcep_note_only_for_countries_without_origin_column():
    row = {"rate_type": "FTA", "fta_agreement_code": "RCEP", "origin_country_code": "KOR"}                                               # 협정·원산지 기본 필드를 두 수입국 사례에 재사용
    assert "원산지 구분이 없는 열" in format_rate(rate_row(importer_country_code="AUS", **row), AGREEMENTS)                                       # 딕셔너리 언패킹으로 행 값을 전달하고 호주 안내를 확인
    assert "원산지 구분이 없는 열" not in format_rate(rate_row(importer_country_code="VNM", **row), AGREEMENTS)                                   # 베트남은 같은 표기 규칙에 해당하지 않는지 확인


# ==============================================================
# Decimal 세율에서 불필요한 소수점 0만 제거하고 값은 유지하는지 확인
# ==============================================================
def test_number_trims_trailing_zeros():
    assert number(Decimal("8.0000")) == "8"                                                                                              # 유효 소수 자릿수가 없는 값은 정수 문자열로 표시
    assert number(Decimal("6.5000")) == "6.5"                                                                                            # 소수부의 끝 0만 제거해 값은 보존
    assert number(Decimal("10")) == "10"                                                                                                 # 정수형 입력도 동일한 문자열 변환 적용
    assert number(Decimal("0.0000")) == "0"                                                                                              # Decimal 0은 0 문자열로 유지


# ==============================================================
# 근거 문서에 인용한 관세율이 있으면 답변 검사를 통과하는지 확인
# ==============================================================
def test_check_answer_accepts_cited_rates():
    document = tariff_document()                                                                                                         # 검증에 사용할 베트남 관세 근거 문서를 준비
    assert check_answer("협정 세율은 0% 입니다. [TARIFF:VNM:330499]", "관세율은?", [document]) == []                                                 # 허용 인용과 근거 세율이 맞으면 오류가 없음을 확인


# ==============================================================
# 인용 누락·미지원 ID·근거 밖 숫자 세율을 각각 문제로 돌려주는지 확인
# ==============================================================
def test_check_answer_rejects_missing_unknown_citation_and_invented_rate():
    document = tariff_document()                                                                                                         # 허용 문서 하나로 인용 누락과 근거 밖 주장을 검사
    assert check_answer("협정 세율은 0% 입니다.", "관세율은?", [document]) == ["답변에 근거 ID 인용이 없습니다."]                                                # 인용이 없을 때 누락 사유를 반환하는지 확인
    problems = check_answer("세율은 8% 입니다. [TARIFF:USA:330499]", "관세율은?", [document])                                                      # 다른 국가의 ID와 검색 근거 밖 수치를 함께 제출
    assert any("TARIFF:USA:330499" in problem for problem in problems)                                                                   # 검색하지 않은 국가의 문서 ID가 지적되는지 확인
    assert any("8%" in problem for problem in problems)                                                                                  # 근거에 없는 8% 주장이 지적되는지 확인


# ==============================================================
# 원천 및 정책 조건에 따른 주의 문구가 답변에 포함되는지 확인
# ==============================================================
def test_notices_state_conditions_from_evidence():
    notices = " ".join(build_notices([tariff_document("AUS", None, "RCEP")], ["330499"], "product_name"))                                # 품명 추정·원산지·세율 원문 공지를 한 문자열로 합침
    assert "품명으로 추정" in notices                                                                                                          # 품명 검색 결과가 HS 확정이 아님을 알리는지 확인
    assert "원산지결정기준" in notices                                                                                                          # 협정 세율 적용에 필요한 별도 기준을 고지
    assert "호주·말레이시아" in notices                                                                                                         # 해당 국가 범위 안내가 포함되는지 확인
    assert "숫자 값이 없습니다" in notices                                                                                                       # 숫자로 변환되지 않은 원문 세율을 표시하는지 확인
    assert "법적 효력이 없습니다" in notices                                                                                                      # 검색 안내가 확정 법률 판단으로 읽히지 않게 고지


# ==============================================================
# HS 코드 정규식이 연도를 배제하고 점이 있는 코드와 긴 코드를 추출하는지 확인
# ==============================================================
def test_codes_in_question_ignores_years():
    assert codes_in_question("2026년 베트남 HS 3304.99 관세율") == ["330499"]                                                                   # 점 표기 코드는 정규화하되 연도를 세번으로 취급하지 않음
    assert codes_in_question("HS 8507 전지와 8517620000") == ["8507", "8517620000"]                                                         # 4자리와 긴 HS 번호를 모두 찾는지 확인
    assert codes_in_question("2026년에 적용되는 세율") == []                                                                                     # 연도만 포함된 문장에서 HS 후보가 나오지 않음


# ==============================================================
# 여러 검색 목록에 공통으로 나타난 문서가 Reciprocal Rank Fusion에서 높은 순위를 얻는지 확인
# ==============================================================
def test_rrf_prefers_documents_found_by_several_methods():
    assert rrf_fusion([["a", "b"], ["b", "c"], []], 2) == ["b", "a"]                                                                     # 여러 검색 목록에서 반복된 문서가 상위 RRF 순위에 놓이는지 확인
