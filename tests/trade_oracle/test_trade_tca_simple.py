"""실제 입력 파일과 순수 처리 함수로 TCA_ 파서·Simple 검색 및 답변 표시 규칙을 확인한다.

Oracle·유료 API를 호출하는 테스트는 없으며, 원문 파일 기반 파서 시험은 해당 파일이 있을 때만
실행 표식으로 활성화된다. Streamlit AppTest는 서버나 Controller 실행 없이 화면 상호작용을 확인한다.
"""

import json                                                                                                                                  # 평가·화면 예시 JSON 입력을 읽는다
import re                                                                                                                                    # 품목번호·기대 데이터 문자열을 분석한다
from decimal import Decimal                                                                                                                  # 세율 계산에서 부동소수점 오차를 피하는 입력을 만든다
from pathlib import Path                                                                                                                     # QUESTION_SET.json의 저장소 내 경로를 구성한다

import pytest                                                                                                                                # 입력별 반복 시험과 원문 파일 조건부 skip에 사용

from trade_compliance_assistant.tools.data_pipeline import source_catalog as catalog                                                         # 실제 원천 파일 위치를 확인하는 경로 카탈로그
from trade_compliance_assistant.tools.data_pipeline.tariff_rate_parser import (parse_korean_rate,
                                                                                            parse_rate)                                      # 원문 세율을 보수적으로 구조화하는 파서 함수
from trade_compliance_assistant.simple.service.question_analysis_service import codes_in_question                                            # 질문에서 HS 코드를 추출하는 규칙 함수
from trade_compliance_assistant.simple.view.result_view import (EXAMPLE_GROUPS, PRESENTATION_QUESTIONS, rate_comparison,
                                                                           rate_summary, short_rate)                                         # Streamlit 예시·화면 표시 세율 요약 함수
from trade_compliance_assistant.simple.service.trade_answer_service import (TradeAnswerService, build_notices,
                                                                                     check_answer, readable_answer)                          # 프롬프트·답변 검사·출처 이름 변환 대상
from trade_compliance_assistant.simple.repository.trade_repository import rate_value                                                         # 구성 요소가 있는 관세율을 표시하는 Repository 함수
from trade_compliance_assistant.simple.service.trade_search_service import (cited_rules, heading_label,
                                                                                     rrf_fusion)                                             # 법령 인용 추출·품명 보충·검색 순위 결합 함수

needs_documents = pytest.mark.skipif(not (catalog.NOTICE_FILE.exists() and catalog.SCHEDULE_FILE.exists()),
                                     reason="원문 파일 없음 (data/trade_compliance_assistant/raw)")                                                # 두 원문이 모두 있을 때만 파서 통합 시험 허용


# ==============================================================
# 원문 세율 표기를 보수적으로 분류하고 확인되지 않은 합산 규칙을 만들지 않는지 확인
# ==============================================================
@pytest.mark.parametrize(("country", "raw", "form", "combine", "count"), [
    ("VNM", "18%", "AD_VALOREM", "SINGLE", 1),
    ("USA", "Free", "AD_VALOREM", "SINGLE", 1),
    ("USA", "13.5¢/kg + 6.3%", "COMPOUND", "SUM", 2),
    ("TWN", "NT$11.3/KGM or 15% whichever is higher", "CONDITIONAL", "HIGHER_OF", 2),
    ("USA", "Free (A,AU) 3.2% (JP)", "UNVERIFIED", "UNVERIFIED", 0),                                                                         # 한국이 없는 특혜 묶음
    ("AUS", "5%\nFrom 1 January 2032: 4%", "UNVERIFIED", "UNVERIFIED", 0),
])
def test_rate_strings_are_parsed_conservatively(country, raw, form, combine, count):
    # 각 매개변수 행은 국가·원문 문자열·형태·결합 코드·구성 요소 수의 기대값이다.
    parsed = parse_rate(country, raw)                                                                                                        # 국가와 원문 조합에 적용되는 보수적 세율 파싱 결과
    assert (parsed["RATE_FORM_CODE"], parsed["COMBINE_RULE_CODE"], len(parsed["components"])) == (form, combine, count)                      # 세율 형태·결합 여부·구성 요소 수를 매개변수 기대값과 비교


# ==============================================================
# 한국 혼합 세율에서 신고된 단위가 없으면 임의 단위를 만들어내지 않는지 확인
# ==============================================================
def test_korean_rate_with_percent_and_unit_tax_is_compound_without_invented_unit():
    parsed = parse_korean_rate("24", "1526", "")                                                                                             # 종가와 단위 종량 혼합 원문에 빈 단위 설명을 입력
    assert parsed["RATE_FORM_CODE"] == "COMPOUND" and parsed["COMBINE_RULE_CODE"] == "UNVERIFIED"                                            # 혼합 세율은 확인 전 합산 방식으로 단정하지 않음
    specific = parsed["components"][1]                                                                                                       # 단위 종량 구성 요소의 필드만 분리
    assert specific["CURRENCY_CODE"] is None and specific["UNIT_BASIS_CODE"] == "UNSTATED"                                                   # 원문에 없는 통화·단위를 추측해 채우지 않음


# ==============================================================
# 수치 구성 요소가 없을 때 문자열을 0%로 오해하지 않는지 확인
# ==============================================================
def test_rate_without_components_is_never_shown_as_zero():
    text = rate_value({"components": [], "combine_rule_code": "UNVERIFIED"})                                                                 # 숫자 구성 요소가 없는 세율의 표시 결과
    assert "숫자 해석 없음" in text and "0%" not in text                                                                                           # 파싱되지 않은 값이 무관세로 보이지 않는지 확인


# ==============================================================
# 조건부 세율의 조건을 안내하면서 확정 세율처럼 축약하지 않는지 확인
# ==============================================================
def test_conditional_rate_says_conditions_need_checking():
    part = {"component_kind": "AD_VALOREM", "rate_percent": Decimal("5"), "unit_amount": None}                                               # 조건부 세율의 종가 구성 요소를 소수 정밀도로 표현
    assert rate_value({"components": [part], "combine_rule_code": "CONDITIONAL"}).startswith("종가 5% ")                                       # 단일 수치로 축약하지 않고 조건 안내 접두부를 유지


# ==============================================================
# 실제 근거 ID는 허용하고 누락·미등록 인용·근거 밖 세율·코드는 차단하는지 확인
# ==============================================================
def test_check_answer_rejects_unknown_citation_invented_rate_and_invented_code():
    documents = [{"id": "TARIFF:VNM:330499", "text": "세번 33049990 원문 \"18%\" HS 330499"}]                                                    # 허용되는 관세 문서 한 건과 그 원문에 있는 코드·세율
    assert check_answer("MFN 18% 입니다. [TARIFF:VNM:330499]", "HS 330499 세율은?", documents) == []                                               # 일치하는 인용·코드·세율은 문제로 취급하지 않음
    assert check_answer("MFN 18% 입니다.", "세율은?", documents) == ["답변에 근거 ID 인용이 없습니다."]                                                        # 근거 인용이 빠지면 그 사유를 반환
    problems = check_answer("세율은 7% 이고 번호는 8517.62 입니다. [CASE:1]", "세율은?", documents)                                                        # 미지원 사례 인용과 근거 밖 세율·번호를 한 번에 입력
    assert len(problems) == 3                                                                                                                # 세 종류의 문제를 각각 보고하는지 확인


# ==============================================================
# 줄바꿈으로 분리된 원문 세번도 동일한 번호로 인식하는지 확인
# ==============================================================
def test_check_answer_finds_code_split_by_line_break_in_source():
    documents = [{"id": "CASE:475", "text": "제6104.62-\n0000호(하의)"}]                                                                         # 줄바꿈 때문에 둘로 나뉜 원문 세번을 근거로 제공
    assert check_answer("하의는 6104.62-0000 후보입니다. [CASE:475]", "질문", documents) == []                                                         # 원문과 같은 번호로 정규화되어 인용 허용되는지 확인


# ==============================================================
# 답변 주의 문구가 품목 후보·미검증 사례·협정 조건 근거와 일치하는지 확인
# ==============================================================
def test_notices_follow_evidence():
    tariff = {"kind": "tariff", "rates": [{"agreement": "RCEP", "form": "AD_VALOREM", "territory": "VNM"}]}                                  # 협정 세율 근거에서 필요한 원산지 안내 조건을 구성
    notices = " ".join(build_notices([{"kind": "case"}, tariff], [{"hs6": "330499"}]))                                                       # 품목 후보와 관세 자료에 맞는 주의 문구를 결합
    assert "확정 품목분류가 아닙니다" in notices                                                                                                        # 검색 후보가 법적 확정 분류가 아님을 고지
    assert "사람이 검증하지 않았" in notices                                                                                                          # 사람 확인이 없다는 문구를 유지
    assert "다시 바뀌었을 수 있습니다" in notices                                                                                                       # 후속 변경 가능성을 안내
    assert "원산지결정기준" in notices                                                                                                              # 협정 적용에 필요한 기준을 안내
    assert "법적 효력이 없습니다" in notices                                                                                                          # 시스템 안내가 법률 판단을 대신하지 않음을 고지


# ==============================================================
# 공백 없이 붙은 법령 인용을 본문에서 식별하는지 확인
# ==============================================================
def test_cited_rules_are_found_in_text_without_spaces():
    found = cited_rules("관세율표제11부주제14호에서 ... 통칙제3호나목에따라")                                                                                    # 띄어쓰기 없이 붙은 법령 인용 문자열 전달
    assert ("제11부 주", "14") in found and ("해석에 관한 통칙 제3호", None) in found                                                                    # 주석 번호와 통칙 번호가 각각 추출되는지 확인


# ==============================================================
# 연도 숫자는 HS 코드에서 제외하고 동일 문서가 여러 검색법에 잡히면 RRF로 앞서는지 확인
# ==============================================================
def test_codes_in_question_and_rrf():
    assert codes_in_question("2026년 베트남 HS 3304.99 관세율") == ["330499"]                                                                       # 연도는 빼고 점 표기 HS 번호를 정규화
    assert rrf_fusion([["a", "b"], ["b", "c"], []], 2) == ["b", "a"]                                                                         # 두 검색 방법에 공통으로 등장한 문서가 우선되는지 확인


# ==============================================================
# 원문 고시의 복수 결정 번호·삭제 및 대체 상태를 파싱하고 미검증 분류를 보존하는지 확인
# ==============================================================
@needs_documents
def test_notice_parser_keeps_multiple_headings_and_deletion_marks():
    from trade_compliance_assistant.tools.data_pipeline.document_parsers import parse_notice                                                 # 원천 고시 파일을 실제 규칙 데이터로 파싱하는 함수
    from trade_compliance_assistant.tools.data_pipeline.load_documents import build_decisions                                                # 파싱된 고시 행을 결정 단위 데이터로 구성하는 함수

    notice = parse_notice(catalog.NOTICE_FILE)                                                                                               # 승인된 원천 고시 파일을 실제 parser에 전달
    assert len(notice["index"]) == 685 and len(notice["entries"]) == 680                                                                     # 색인과 결정 행 개수가 기준 데이터와 일치하는지 확인
    assert notice["entries"][193]["decided_codes"] == ["8704.31-1020", "8708.99-9000"]                                                       # 사례 193번의 복수 결정 세번을 보존하는지 확인
    decisions = {item["entry_no"]: item["row"] for item in build_decisions(notice)}                                                          # 연번으로 바로 조회하도록 파싱 결과를 사전화
    assert decisions[2]["DECISION_STATUS_CODE"] == "REPLACED" and decisions[2]["SUCCESSOR_ENTRY_RAW"] == "231"                               # 대체된 결정과 후속 연번이 연결되는지 확인
    assert decisions[546]["DECISION_STATUS_CODE"] == "DELETED"                                                                               # 삭제 표기가 상태 코드로 유지되는지 확인
    # 사람이 확인하기 전에는 단일·복수를 확정하지 않는다
    assert {row["HEADING_RESULT_CODE"] for row in decisions.values()} == {"UNVERIFIED"}                                                      # 사람이 확인하기 전 분류 결과를 미검증 상태로 보존


# ==============================================================
# 청크 구간이 각 원문 단위를 시작부터 끝까지 빠짐없이 덮는지 확인
# ==============================================================
@needs_documents
def test_chunks_cover_every_unit_without_gaps():
    from trade_compliance_assistant.tools.data_pipeline.build_chunks import schedule_chunks                                                  # 실행 시 토크나이저를 초기화하는 청크 생성 모듈의 일정 청크 함수
    from trade_compliance_assistant.tools.data_pipeline.document_parsers import parse_schedule                                               # 원천 일정 파일을 행 데이터로 파싱하는 함수

    parsed = parse_schedule(catalog.SCHEDULE_FILE)                                                                                           # 원천 일정 파일을 행·위치 구조로 파싱
    chunks = schedule_chunks(parsed)                                                                                                         # 각 원문 단위의 청크 구간 산출
    locations = {item["no"]: item for item in parsed["locations"]}                                                                           # 단위 번호로 시작·끝 오프셋을 찾는 색인 구성

    for unit in parsed["units"]:                                                                                                             # 청크가 있어야 하는 원문 단위별로 검사
        start, end = locations[unit["no"]]["start"], locations[unit["no"]]["end"]                                                            # 단위 본문이 차지하는 원문 오프셋 범위
        covered = start                                                                                                                      # 지금까지 끊김 없이 덮인 마지막 위치

        for chunk in sorted((c for c in chunks if start <= c["START_OFFSET"] < end), key=lambda c: c["START_OFFSET"]):                       # 단위 안 청크를 시작 오프셋 기준으로 정렬해 순차 확인
            assert chunk["START_OFFSET"] <= covered                                                                                          # 이전 청크와 다음 청크 사이에 공백이 없는지 확인
            covered = max(covered, chunk["END_OFFSET"])                                                                                      # 지금까지 덮인 끝 위치를 더 긴 청크의 끝으로 갱신
        assert covered >= end, unit["title"]                                                                                                 # 단위의 마지막 문자까지 청크 범위에 포함되어야 함


# ---------------------------------------------------------------- 질문·답변 화면
# ==============================================================
# 테스트용 관세 근거 문서를 입력 행 목록으로부터 구성
# ==============================================================
def tariff(territory: str, name: str, rates: list[tuple]) -> dict:
    """(국가 번호, 세율 종류, 협정, 원문, 해석, 형태) 목록으로 만든 관세율 근거."""
    return {"id": f"TARIFF:{territory}:871500", "kind": "tariff", "territory_name": name,                                                    # 화면 계약 검증용 세율 근거의 국가·종류·표시 이름
            "rates": [{"national_code": code, "rate_kind": kind, "agreement": agreement, "raw": raw, "value": value,
                       "form": form, "national_name": "유모차"} for code, kind, agreement, raw, value, form in rates]}


# ==============================================================
# 답변의 원천 ID를 화면에서 사람이 읽는 출처 이름으로 바꾸는지 확인
# ==============================================================
def test_citations_are_shown_as_readable_source_names():
    documents = [{"id": "CASE:376", "kind": "case", "decision": {"entry_no": 376}},                                                          # 출처 이름 변환 대상인 고시·통칙·세율 근거 세 건
                 {"id": "RULE:3", "kind": "rule", "title": "관세율표 해석에 관한 통칙 제3호"},
                 {"id": "TARIFF:VNM:871500", "kind": "tariff", "territory_name": "베트남"}]
    shown = readable_answer("가 [CASE:376] 나 [RULE:3] 다 [TARIFF:VNM:871500] 라 [CASE:999]", documents)                                         # 검색 근거 ID를 본문 문장 속에 섞어 표시 이름 변환
    assert shown == "가 [고시 연번 376] 나 [통칙 제3호] 다 [베트남 관세율표 8715.00] 라 [CASE:999]"                                                             # 알려진 세 ID는 읽기 쉽게 바꾸고 미등록 ID는 원형 유지


# ==============================================================
# 협정 식별 코드를 화면용 정식 이름으로 한 번씩 바꾸는지 확인
# ==============================================================
def test_agreement_codes_are_shown_as_names_once():
    shown = readable_answer("KORAS 0%, KORVN(한-베트남) 0%, KORIN 한-인도 0%, 한-중(KORCN) 5%, RCEP 18%", [])                                         # 응답의 여러 협정 코드 표기를 화면용 문자열로 정리
    assert shown == "한-아세안 0%, 한-베트남 0%, 한-인도 0%, 한-중 5%, RCEP 18%"                                                                          # 동의어와 중복 괄호 표기가 한 번씩 공식 이름으로 치환


# ==============================================================
# 일반 세율·협정 세율을 국가별로 나란히 표시하고 자료 공백은 하이픈으로 두는지 확인
# ==============================================================
def test_rate_comparison_puts_general_and_agreement_rates_side_by_side():
    documents = [tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM"),                                             # 일반세율과 협정세율을 함께 둔 베트남 자료
                                       ("87150000", "KORVN", "KORVN", "0%", "종가 0%", "AD_VALOREM")]),
                 tariff("EU", "유럽연합", [("8715001000", "MFN", None, "2.700 %", "종가 2.7%", "AD_VALOREM")])]
    rows = rate_comparison(documents, [{"hs6": "871500", "component": "세트 전체"}])                                                             # 국가별 원문 자료와 분류 후보를 표 행으로 변환
    assert rows[0] == {"품목": "세트 전체", "나라": "베트남", "그 나라 번호": "87150000", "번호의 품목명": "유모차",                                                  # 첫 행의 국가별 번호·품명·세율 열 연결 검증
                       "일반 세율": "30%", "한-베트남": "0%"}
    assert rows[1]["한-베트남"] == "-"                                                                                                           # 자료가 없는 칸을 0% 로 채우지 않는다


# ==============================================================
# 구조화 세율 표와 맞지 않는 생성 문장 주장을 인용 여부와 무관하게 검출하는지 확인
# ==============================================================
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
    document = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM"),                                               # 세율 주장 검사의 입력이 될 구조화 근거
                                        ("87150000", "KORVN", "KORVN", "0%", "종가 0%", "AD_VALOREM")])
    document["text"] = "일반 30%, 한-베트남 0%, 87150000"                                                                                          # 구조화 세율과 맞는 원문 요약만 근거 본문에 제공
    assert check_answer(f"{claim} [TARIFF:VNM:871500]", "질문", [document])                                                                    # 매개변수 주장마다 표와 모순된 내용이 감지되는지 확인


# ==============================================================
# 조건 설명은 허용하지만 근거와 모순된 세율 주장은 답변 검사에서 거부하는지 확인
# ==============================================================
def test_structured_tariff_answer_can_explain_conditions_without_making_rate_claims():
    document = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM")])                                              # 답변과 대조할 일반 관세 근거만 구성
    document["text"] = "일반 30%"                                                                                                              # 협정 조건은 원문 근거에 없도록 제한
    answer = "관세율은 협정과 원산지 조건에 따라 달라질 수 있습니다. [TARIFF:VNM:871500]"                                                                           # 근거를 단정하지 않는 일반 설명
    assert check_answer(answer, "질문", [document]) == []                                                                                      # 원천과 모순하지 않는 조건 설명은 허용
    negated = "협정 세율은 자동으로 적용되는 것은 아닙니다. [TARIFF:VNM:871500]"                                                                                # 협정의 자동 적용을 부정하는 문장
    assert check_answer(negated, "질문", [document]) == []                                                                                     # 제한을 분명히 하는 부정 서술을 문제 삼지 않음
    contradicted = negated + " 협정 세율은 무조건 적용됩니다."                                                                                            # 같은 답변에 반대 주장을 덧붙인 경우
    assert check_answer(contradicted, "질문", [document])                                                                                      # 뒤의 단정 표현은 근거 검사에 걸려야 함


# ==============================================================
# 국가 코드·세부 세번·구성 요소·협정 연결이 비교 표에서 보존되는지 확인
# ==============================================================
def test_rate_table_preserves_country_code_component_and_agreement_connections():
    vietnam = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM"),                                                # 베트남은 8자리 국가 세번과 세 종류 세율을 사용
                                         ("87150000", "KORVN", "KORVN", "0%", "종가 0%", "AD_VALOREM"),
                                         ("87150000", "RCEP", "RCEP", "18%", "종가 18%", "AD_VALOREM")])
    usa = tariff("USA", "미국", [("8715000000", "MFN", None, "5%", "종가 5%", "AD_VALOREM")])                                                    # 미국의 10자리 국가 세번 자료
    rows = rate_comparison([vietnam, usa], [{"hs6": "871500", "component": "세트 전체"}])                                                        # 국내 번호가 다른 두 국가 자료를 품목 단위로 비교
    assert rows[0]["나라"] == "베트남" and rows[0]["그 나라 번호"] == "87150000"                                                                       # 국가별 번호는 원산국의 긴 번호로 유지
    assert rows[0]["품목"] == "세트 전체" and rows[0]["일반 세율"] == "30%"                                                                            # 일반 세율과 구성품 이름이 베트남 행에 연결
    assert rows[0]["한-베트남"] == "0%" and rows[0]["RCEP"] == "18%"                                                                             # 서로 다른 협정률 열이 뒤섞이지 않음
    assert rows[1]["나라"] == "미국" and rows[1]["일반 세율"] == "5%"                                                                                # 미국 행에는 미국 원천의 일반 세율 유지
    assert rows[1]["한-베트남"] == "-" and rows[1]["RCEP"] == "-"                                                                                # 해당 협정 자료 없음은 0%가 아닌 빈 값 기호


# ==============================================================
# 한국 관세율구분 부호와 숫자 해석이 안 된 원문을 일반 세율로 오인하지 않는지 확인
# ==============================================================
def test_korean_rate_codes_are_not_called_general_rate_and_unparsed_rate_keeps_source_text():
    korea = tariff("KOR", "대한민국", [("8715000000", "A", None, "관세율(%) 5", "종가 5%", "AD_VALOREM")])                                            # 한국 고유 관세율 구분 부호와 원문 행 입력
    row = rate_comparison([korea], [])[0]                                                                                                    # 비교 표에서 생성한 한국 표시 행
    assert "일반 세율" not in row and row["한국 관세율구분 부호별"] == "A 5%"                                                                              # 한국 부호를 임의로 MFN 일반 세율로 재분류하지 않음
    unparsed = {"value": "숫자 해석 없음 (무관세라는 뜻이 아님, 원문 확인)", "form": "UNVERIFIED", "raw": "See note 3"}                                         # 숫자로 검증되지 않은 관세 원문 행
    assert short_rate(unparsed) == "See note 3"                                                                                              # 축약 표시는 해석 값 대신 원문을 보존


# ==============================================================
# 불명확한 세부 품목명에 HS 상위 번호의 품명을 보충하되 같은 이름은 중복하지 않는지 확인
# ==============================================================
def test_heading_label_adds_parent_name_to_vague_subheading():
    assert heading_label({"name_ko": "기타", "name_en": None, "heading_name_ko": "부분품과 부속품"}) == "부분품과 부속품 > 기타"                               # 모호한 기타에 상위 호의 품명을 붙여 문맥을 보충
    assert heading_label({"name_ko": "유모차", "name_en": None, "heading_name_ko": "유모차"}) == "유모차"                                             # 상위·하위 이름이 같으면 중복 표시하지 않음


# ==============================================================
# 확정된 번호의 품명을 답변 프롬프트에 포함시키는지 확인
# ==============================================================
def test_prompt_gives_item_names_for_decided_codes():
    documents = [{"id": "CASE:376", "title": "연번 376", "locator": "443쪽", "text": "본문", "source": {"title": "고시"}}]                          # 결정 문서 ID·원문 위치를 가진 근거 입력
    messages = TradeAnswerService(client=None).build_prompt("질문", documents, [], [], {"871500": "유모차와 그 부분품"})                               # 번호별 품목명을 모델 메시지 문맥에 넣음
    assert "[번호의 품목명]\n- 8715.00: 유모차와 그 부분품" in messages[1].content                                                                         # 입력 품명이 사용자 질문 다음 메시지에 전달되는지 확인


# ---------------------------------------------------------------- 평가용 질문 세트
QUESTION_SET = Path(__file__).resolve().parents[2] / "src/trade_compliance_assistant/docs/QUESTION_SET.json"                                 # 업무 문서에 저장된 Golden Set의 경로


# ==============================================================
# 평가 질문의 ID·발표 순서·기대 코드·원문 참조 관계가 일관되는지 검사
# ==============================================================
def test_question_set_is_consistent_with_its_sources():
    # 입력: 저장된 질문 세트 JSON
    questions = json.loads(QUESTION_SET.read_text(encoding="utf-8"))["questions"]                                                            # 저장된 Golden Set JSON에서 문항 배열 로딩
    assert 30 <= len(questions) <= 40 and len({item["id"] for item in questions}) == len(questions)                                          # 문항 규모와 중복 없는 질문 ID를 함께 확인
    order = sorted(item["presentation_order"] for item in questions if item["presentation_order"])                                           # 발표 순서가 지정된 문항 번호만 정렬
    assert order == list(range(1, len(order) + 1)) and 8 <= len(order) <= 12                                                                 # 순서가 연속이며 승인된 수량 범위인지 확인

    # 각 질문의 기대 세번은 연결된 결정 원문에 있어야 하며 2-hop 문항은 출처와 관세 근거를 가져야 한다.
    for item in questions:                                                                                                                   # 각 Golden 문항의 기대값을 출처와 대조
        decided = {re.sub(r"\D", "", code)[:6] for source in item["sources"] for code in source["decided_codes"]}                            # 연결된 결정 코드에서 숫자만 뽑아 6자리로 정규화

        if item["sources"] and item["expected_codes"]:                                                                                       # 원문과 예상 코드가 모두 지정된 문항에 한해 비교
            assert set(item["expected_codes"]) <= decided, item["id"]                                                                        # 예상 번호는 결정 원문에 있어야 한다

        if item["hops"] == 2:                                                                                                                # 두 단계 검색 문항은 추가 원문·관세 근거가 필요
            assert item["sources"] and item["expected_tariffs"], item["id"]                                                                  # 문항 ID와 함께 근거 입력의 존재를 검증


# ==============================================================
# 화면 예시가 승인된 실행 질문 목록과 일치하고 실패 문항은 예시에서 제외되는지 확인
# ==============================================================
def test_screen_examples_are_the_verified_ones():
    record = json.loads(QUESTION_SET.with_name("SCREEN_EXAMPLES.json").read_text(encoding="utf-8"))                                          # 화면에 노출할 예시와 제외 항목을 저장 파일에서 로드
    examples = [question for group in EXAMPLE_GROUPS.values() for question in group]                                                         # 예시 그룹별 질문을 한 목록으로 펼침
    # 화면에는 실제 실행에서 통과한 질문만, 같은 유형 이름으로 올린다
    assert {name: group for name, group in EXAMPLE_GROUPS.items()} == {                                                                      # 화면 예시 그룹을 저장된 실행 확인 자료의 그룹과 비교
        name: [item["question"] for item in record["examples"] if item["group"] == name] for name in EXAMPLE_GROUPS}
    assert len(examples) == len(record["examples"])                                                                                          # 화면 예시 수와 실행 확인 파일의 레코드 수 비교
    assert all(item["statuses"] and set(item["statuses"]) == {"ANSWERED"} for item in record["examples"])                                    # 모든 공개 예시가 확인된 응답 상태인지 확인
    assert not [item for item in record["excluded"] if item["question"] in examples]                                                         # 제외 목록의 실패 질문이 예시에 섞이지 않았는지 확인
    # HS 번호를 직접 적는 예시는 직접 조회 유형에만 둔다
    assert not [q for name, group in EXAMPLE_GROUPS.items() if name != "HS 코드 직접 조회" for q in group                                          # 질문 내 HS 코드 직접 입력은 해당 유형 외에서 배제
                if codes_in_question(q)]
    failure = next(item for item in json.loads(QUESTION_SET.read_text(encoding="utf-8"))["questions"]                                        # 평가 JSON에서 지정된 실패 문항을 선택
                   if item["id"] == "F01")
    assert failure["question"] not in examples                                                                                               # 실패 문항은 사용자가 실행 가능한 화면 목록에서 제외
    assert "실패" in failure["answer_accuracy"]                                                                                                # 평가 자료에는 실패 결과 설명을 보존


# ==============================================================
# 질문 실행기(Controller)를 호출하지 않고 소개 화면만 렌더링할 수 있도록 AppTest 대상 함수를 제공
# ==============================================================
def intro_only_app():
    from trade_compliance_assistant.simple.view.result_view import render_question_form                                                      # 실제 View 렌더링 함수만 가져오며 Controller 는 호출하지 않음

    render_question_form("소개 확인", territories=set())                                                                                         # 화면 초기화만 검증하도록 지원 영역을 빈 집합으로 전달


# ==============================================================
# AppTest에서 소개·출처 영역과 예시 위젯의 정적 표시 및 선택 동작을 확인
# ==============================================================
def test_intro_is_collapsed_static_and_matches_the_example_cases():
    from streamlit.testing.v1 import AppTest                                                                                                 # Streamlit 함수형 화면의 위젯과 표시 결과를 점검할 테스트 도구

    app = AppTest.from_function(intro_only_app, default_timeout=60).run()                                                                    # 질문 실행기가 연결되지 않은 소개 화면만 렌더링
    assert not app.exception                                                                                                                 # 화면 구성이 예외 없이 끝났는지 확인
    intro = app.expander[0]                                                                                                                  # 첫 번째 소개 영역 위젯 참조
    assert intro.label == "이 프로그램은 왜 필요한가요?"                                                                                                 # 화면 목적 설명 영역의 제목 확인
    assert not intro.proto.expanded                                                                                                          # 소개 영역은 기본 상태에서 접혀 있어야 함
    text = " ".join([*(element.value for element in intro.markdown), *(element.value for element in intro.info),                             # 여러 Streamlit 표시 요소를 한 문자열로 모아 안내 문구 검사
                     *(element.value for element in intro.caption)])

    # 문구가 화면 안내에 모두 나타나고 기존에 제외된 코드 예시는 노출되지 않는지 검사한다.
    for expected in ("연번 57", "연번 475", "하나로 분류", "각각 따로 분류", "HS 코드를 몰라도", "중소기업",
                     "대신하지 않는", "상품 질문 → 분류 사례 찾기 → 관세율 확인 → 쉬운 답변"):
        assert expected in text                                                                                                              # 소개 영역에 필요한 사용자 안내 문구가 빠지지 않음
    assert "8542.31" not in text and "6109.10" not in text                                                                                   # 과거에 제외한 오답 코드 예시가 다시 노출되지 않음
    sources = app.expander[1]                                                                                                                # 다음 확장 영역의 출처 정보 위젯 참조
    assert sources.label == "사용 데이터 및 공식 출처" and not sources.proto.expanded                                                                  # 출처 영역 제목과 기본 접힘 상태를 확인
    source_text = " ".join([*(element.value for element in sources.markdown), *(element.value for element in sources.warning)])              # 출처·경고 영역에서 실제로 렌더링된 텍스트만 합침
    for expected in ("685개", "674,545건", "12곳", "8542.31", "6109.10", "2025년", "2026년", "원산지", "기준일"):                                       # 데이터 범위·출처·기간 안내 필수 값 순회
        assert expected in source_text                                                                                                       # 각 안내 항목이 실제 화면의 출처 영역에 표시되는지 확인
    assert len(app.selectbox) == 2 and len(app.text_area) == 1                                                                               # 예시 선택 두 개와 질문 입력 위젯 하나의 구조 확인
    app.selectbox[1].select(EXAMPLE_GROUPS["일상적인 세트상품 분류"][0]).run()                                                                         # 선택한 예시가 질문 입력란에 반영되는 상호작용
    assert not app.exception and app.text_area[0].value == EXAMPLE_GROUPS["일상적인 세트상품 분류"][0]                                                 # 예시 선택 후 오류 없이 같은 질문을 입력란에 표시
    assert "GraphRAG" not in text and "그래프" not in text                                                                                      # simple 소개 화면이 그래프 기능을 내세우지 않음


# ---------------------------------------------------------------- 관세율 한눈에 보기
# ==============================================================
# 협정세율이 일반세율보다 낮지 않을 때 불리한 결과를 요약에 드러내는지 확인
# ==============================================================
def test_rate_summary_says_when_agreement_rate_is_not_lower():
    china = tariff("CHN", "중국", [("6402991000", "MFN", None, "10%", "종가 10%", "AD_VALOREM"),                                                 # 일반세율보다 협정률이 높은 중국 사례
                                  ("6402991000", "KORCN", "KORCN", "10.8%", "종가 10.8%", "AD_VALOREM"),
                                  ("6402991000", "RCEP", "RCEP", "19.2%", "종가 19.2%", "AD_VALOREM")])
    line = rate_summary([china], [])[0]                                                                                                      # 일반 세율보다 높은 협정 결과의 한 줄 요약
    assert "협정을 이용해도 일반 세율(10%)보다 낮아지지 않습니다" in line and "가장 낮습니다" not in line                                                               # 불리한 협정률을 최저 세율로 안내하지 않음


# ==============================================================
# 미국 원문에서 한국이 무관세 국가에 포함될 때만 무관세 비교에 반영하는지 확인
# ==============================================================
def test_rate_summary_reads_us_free_list_only_when_it_includes_korea():
    korea_free = tariff("USA", "미국", [("6304920000", "MFN", None, "6.3%", "종가 6.3%", "AD_VALOREM"),                                          # 원문에 한국이 무관세 목록에 포함된 미국 세율
                                       ("6304920000", "KORUS", "KORUS", "Free (AU,BH, KR, MA)", "조건", "CONDITIONAL")])
    assert "한-미(0%)가 가장 낮습니다" in rate_summary([korea_free], [])[0]                                                                           # 한국이 무관세 목록에 포함될 때만 0% 비교 허용
    # 무관세 목록에 한국이 없고 한국산에 별도 세율이 붙은 표기 (미국 8704.31)
    korea_taxed = tariff("USA", "미국", [("8704310120", "MFN", None, "25%", "종가 25%", "AD_VALOREM"),                                           # 무관세 목록에 한국이 없고 별도 세율을 표시한 사례
                                        ("8704310120", "KORUS", "KORUS", "Free (A+,AU,SG)25% (KR)", "조건", "CONDITIONAL")])
    line = rate_summary([korea_taxed], [])[0]                                                                                                # 무관세 목록에 한국이 없고 별도 과세 표기가 있는 사례
    assert "0%" not in line and "비교에서 뺐으니" in line                                                                                           # 실제 세율을 0%로 오해하지 않고 비교 제외 안내


# ==============================================================
# 국가별 세번이 다르거나 해석되지 않은 세율이면 임의 비교·정렬을 하지 않는지 확인
# ==============================================================
def test_rate_summary_does_not_pick_one_value_when_national_codes_differ_or_rate_is_unclear():
    differing = tariff("CHN", "중국", [("4202121000", "MFN", None, "10%", "종가 10%", "AD_VALOREM"),                                             # 세부 국가 번호마다 세율이 다른 비교 불가 자료
                                      ("4202129000", "MFN", None, "6%", "종가 6%", "AD_VALOREM")])
    assert "세부 번호에 따라 세율이 다릅니다" in rate_summary([differing], [])[0]                                                                          # 국가 세번이 다르면 단일 숫자 세율로 합치지 않음
    unclear = tariff("AUS", "호주", [("2105000052", "BASE", None, "4% DCS:Free", "숫자 해석 없음", "UNVERIFIED")])                                   # 원문 세율 구조를 수치 하나로 해석할 수 없는 자료
    assert "자동으로 비교하지 않았습니다" in rate_summary([unclear], [])[0]                                                                               # 해석 불확정 세율의 자동 비교를 중단
    truncated = {**differing, "national_count": 21, "shown_count": 6}                                                                        # 조회 총 건수보다 화면 표시 건수가 적은 상태 추가
    assert "일부만 조회" in rate_summary([truncated], [])[0]                                                                                      # 일부 결과만 표시됨을 요약에 알리는지 확인


# ==============================================================
# 모든 일반 세율이 비교 가능할 때만 국가 순위를 만들고 한국은 부호 원문을 유지하는지 확인
# ==============================================================
def test_rate_summary_orders_countries_only_when_every_general_rate_is_known():
    china = tariff("CHN", "중국", [("8423100000", "MFN", None, "6%", "종가 6%", "AD_VALOREM")])                                                  # 비교 가능한 중국 종가 세율 한 건
    mexico = tariff("MEX", "멕시코", [("8423100201", "BASE", None, "15%", "종가 15%", "AD_VALOREM")])                                             # 국가 번호가 다른 멕시코 기준 세율
    assert rate_summary([mexico, china], [])[0].endswith("일반 세율이 낮은 순서: 중국 6%, 멕시코 15%")                                                     # 알려진 모든 값은 숫자 오름차순으로 요약
    unknown = tariff("AUS", "호주", [("8423100000", "BASE", None, "x", "숫자 해석 없음", "UNVERIFIED")])                                             # 숫자 해석이 안 되는 세율 자료
    assert not any("낮은 순서" in line for line in rate_summary([china, unknown], []))                                                           # 일부 값을 모르면 국가 순위 전체를 만들지 않음
    korea = rate_summary([tariff("KOR", "대한민국", [("8715000000", "A", None, "5", "종가 5%", "AD_VALOREM")])], [])                               # 한국은 코드 부호 기준 표시를 따로 계산
    assert korea == ["대한민국 · 품목(8715.00): A 5%."]                                                                                            # 한국은 부호 그대로 보여 주고 순서를 매기지 않는다


# ==============================================================
# 근거 없는 국가 간 저율 순위 주장을 답변 검증에서 차단하는지 확인
# ==============================================================
@pytest.mark.parametrize("claim", [
    "일반 세율만 비교하면 중국보다 베트남, 베트남보다 인도의 세율이 낮은 순서입니다.",                                                                                         # 실제 응답에서 나온 반대 서술
    "협정 세율 자료에서는 중국과 베트남이 인도보다 낮게 표시되어 있습니다.",
    "미국은 인도보다 관세가 저렴합니다.",
])
def test_generated_country_ranking_is_withheld(claim):
    document = tariff("CHN", "중국", [("2105000000", "MFN", None, "12%", "종가 12%", "AD_VALOREM")])                                             # 국가 순위 주장의 근거가 아닌 중국 세율 한 건
    document["text"] = "일반 12%"                                                                                                              # 검증기가 읽을 최소 원문 표현
    problems = check_answer(f"{claim} [TARIFF:CHN:871500]", "질문", [document])                                                                # 관세 근거 하나만으로 국가 간 순위 주장을 검증
    assert any("높낮이" in problem for problem in problems)                                                                                     # 매개변수로 바뀌는 주장마다 순위 단정 문제를 찾음


# ==============================================================
# 일반적인 조건 안내와 표 요약으로 안내하는 문장은 과도하게 차단하지 않는지 확인
# ==============================================================
@pytest.mark.parametrize("sentence", [
    "아니요. 협정에 따른 세율이 일반 세율보다 항상 유리한 것은 아닙니다.",
    "조건이 맞으면 더 낮은 협정 세율을 적용받을 가능성이 있습니다.",
    "중국과 인도 중 어느 쪽이 낮은지는 위의 관세율 요약에서 확인하세요.",
])
def test_conditions_and_pointers_to_the_summary_are_not_withheld(sentence):
    document = tariff("CHN", "중국", [("2105000000", "MFN", None, "12%", "종가 12%", "AD_VALOREM")])                                             # 표현 검사에 사용할 일반 세율 근거
    document["text"] = "일반 12%"                                                                                                              # 해당 원문에서 확인 가능한 수치만 보존
    assert check_answer(f"{sentence} [TARIFF:CHN:871500]", "질문", [document]) == []                                                           # 조건부 설명과 표 안내는 근거를 왜곡하지 않아 허용


# ---------------------------------------------------------------- 6자리를 넘는 품목번호
# ==============================================================
# 긴 세번 검증에 쓸 결정 사례와 외국 관세율 근거를 구성
# ==============================================================
def stroller_documents() -> list[dict]:
    # 반환: 한국 결정 번호와 베트남 관세번호를 분리한 문서 두 건
    case = {"id": "CASE:376", "kind": "case", "text": "변경 전 번호 6307.90-9000, 변경 후 번호 8715.00-0000 (2019.11.25)",                             # 결정 번호 검증의 국내 원문 문서
            "decision": {"decided_codes": ["8715.00-0000"]}}
    vietnam = tariff("VNM", "베트남", [("87150000", "MFN", None, "30%", "종가 30%", "AD_VALOREM")])                                               # 국가별 번호 체계를 별도 근거로 제공
    return [case, {**vietnam, "text": "세번 87150000, 일반 30%"}]                                                                                # 결정번호와 베트남 세번을 서로 다른 문서로 반환


# ==============================================================
# 긴 세번이 실제 원문에 있고 해당 국가가 맞으면 답변 검사를 통과하는지 확인
# ==============================================================
@pytest.mark.parametrize("sentence", [
    "관세청 결정 사례에서는 8715.00-0000(유모차의 부분품)으로 분류했습니다.",
    "한국 번호는 8715.00-0000입니다.",
    "베트남에서 조회한 번호는 87150000입니다.",
    "한국 결정 번호는 8715.00-0000이고, 베트남 번호는 87150000입니다.",
    "관세율 자료는 2025.12.31 기준입니다.",
])
def test_long_code_found_in_evidence_with_the_right_country_is_allowed(sentence):
    assert check_answer(f"{sentence} [TARIFF:VNM:871500]", "질문", stroller_documents()) == []                                                 # 매개변수 문장 중 근거에 있고 국가 소유가 분명한 번호는 허용


# ==============================================================
# 근거가 없거나 국가별 번호 소유가 불명확한 긴 세번 주장을 보류하는지 확인
# ==============================================================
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
    problems = check_answer(f"[TARIFF:VNM:871500]\n{sentence}", "질문", stroller_documents())                                                  # 인용을 먼저 배치해 코드 내용과 원천 ID의 영향 분리
    assert any(reason in problem for problem in problems), problems                                                                          # 기대한 번호 근거 또는 국가 소유 문제를 보고


# ---------------------------------------------------------------- 발표용 대표 질문
# ==============================================================
# 발표용 질문이 기존 예시에서 고르고 HS 코드를 미리 제시하지 않는지 확인
# ==============================================================
def test_presentation_questions_are_existing_examples_without_codes():
    assert [label.split("(")[1] for label, _, _ in PRESENTATION_QUESTIONS] == ["1홉)", "2홉)", "2홉)"]                                          # 화면 레이블에 표시된 검색 단계 수가 승인된 질문과 일치
    assert all(question in EXAMPLE_GROUPS[group] for _, group, question in PRESENTATION_QUESTIONS)                                           # 발표 질문이 기존 유형별 예시 목록에서 선택됐는지 확인


# ==============================================================
# AppTest로 발표 질문 버튼이 입력을 채우고 이전 결과를 지우되 검색은 실행하지 않는지 확인
# ==============================================================
def test_presentation_question_click_fills_the_form_and_clears_the_result_without_running():
    from streamlit.testing.v1 import AppTest                                                                                                 # Streamlit 위젯 입력 및 재실행 뒤 상태를 점검할 테스트 도구

    app = AppTest.from_function(intro_only_app, default_timeout=60).run()                                                                    # Controller 를 호출하지 않으므로 질문 실행 시 결과 없음

    # 선택·재선택 순서를 반복해 위젯 상태가 질문 선택과 함께 일관되게 갱신되는지 본다.
    for number in (2, 0, 1, 1):                                                                                                              # 재선택까지 포함해 같은 위젯 키의 반복 동작 검사
        _, group, question = PRESENTATION_QUESTIONS[number]                                                                                  # 선택한 발표 질문의 분류·문구를 언패킹
        app.session_state["result"] = {"error": "이전 결과"}                                                                                     # 클릭 때 과거 실행 결과가 지워지는지 보려고 상태 주입
        app.button(key=f"presentation_{number}").click().run()                                                                               # 버튼 클릭과 Streamlit 재실행을 수행
        assert not app.exception and not app.error                                                                                           # 화면 상호작용 중 예외·오류가 없음을 확인
        assert (app.selectbox[0].value, app.selectbox[1].value, app.text_area[0].value) == (group, question, question)                       # 질문 그룹, 예시, 입력란이 같은 문항으로 갱신
        assert "result" not in app.session_state                                                                                             # 새 질문 선택 후 이전 응답 표시 상태가 제거

    app.text_area[0].input("직접 고쳐 쓴 질문").run()                                                                                               # 사용자가 예시 문구를 직접 편집하고 재실행
    assert app.text_area[0].value == "직접 고쳐 쓴 질문"                                                                                            # 편집한 질문을 그대로 유지하는지 확인
    app.selectbox[0].select("나라·협정별 관세율 비교").run()                                                                                           # 유형을 바꾸면 기존처럼 직접 입력으로
    assert not app.exception and app.selectbox[1].value == "직접 입력" and app.text_area[0].value == ""                                          # 새 질문 유형에 예시가 없으면 입력란을 비우고 직접 입력으로 설정
    example = EXAMPLE_GROUPS["나라·협정별 관세율 비교"][0]                                                                                             # 해당 유형의 첫 화면 예시를 선택
    app.selectbox[1].select(example).run()                                                                                                   # 예시 선택 결과를 질문 입력 위젯에 반영
    assert not app.exception and app.text_area[0].value == example                                                                           # 선택된 예시 문구가 질문 입력란에 표시


# ==============================================================
# 모범 답변 표시 전환이 현재 질문을 보존하고 대상별 안내를 바꾸는지 확인
# ==============================================================
def test_model_answer_toggles_without_running_and_keeps_the_question():
    from streamlit.testing.v1 import AppTest                                                                                                 # 소개 화면의 표시 상태를 점검할 Streamlit 테스트 도구

    app = AppTest.from_function(intro_only_app, default_timeout=60).run()                                                                    # Controller 를 호출하지 않으므로 질문 실행 시 결과 없음
    app.text_area[0].input("입력해 둔 질문").run()                                                                                                 # 질문 입력 상태를 만든 뒤 모범 답변 표시 버튼을 시험

    for number in range(len(PRESENTATION_QUESTIONS)):                                                                                        # 세 발표 문항별 모범 답변 토글 동작 반복
        app.button(key=f"model_answer_{number}").click().run()                                                                               # 해당 문항의 표시 버튼을 누르고 화면 상태 갱신
        assert not app.exception and app.text_area[0].value == "입력해 둔 질문"                                                                    # 토글이 질문 입력값을 지우거나 오류를 내지 않음
        shown = any("사전에 작성한 모범답변" in box.value for box in app.info)                                                                         # 정상 범위 문항의 안내 박스 표시 여부
        hidden = any("지원하지 않는 나라의 관세율" in box.value for box in app.warning)                                                                  # 지원하지 않는 관세 질문의 경고 여부
        assert (shown, hidden) == ((True, False) if number == 0 else (False, True))                                                          # ②③ 은 외국 관세율 질문
        app.button(key=f"model_answer_{number}").click().run()                                                                               # 같은 버튼을 다시 눌러 예시 답변 안내를 닫음
        assert not any("사전에 작성한 모범답변" in box.value for box in app.info)                                                                      # 닫힌 후에도 모범답변 안내가 남지 않음
