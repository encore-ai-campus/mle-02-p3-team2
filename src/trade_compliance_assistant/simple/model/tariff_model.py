# 원본: simple_project_graph, sync_packages.py 로 복사
"""관세율 SQL 행 자료형: select_rates 한 행과 그 행을 항목별로 묶은 값."""

from decimal import Decimal          # 세율 숫자를 부동소수점 오차 없이 담는 형
from typing import TypedDict         # TypedDict 선언


# ==============================================================
# select_rates 한 행 (열 이름은 SQL 별칭과 같다)
# 세율 행과 구성 요소 열이 한 행에 함께 있다.
# ==============================================================
class RateSqlRow(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    territory_code: str              # 관세 영역 코드
    hs6_code: str                    # HS 6자리
    tariff_entry_id: str             # 세율 항목 ID
    national_code_raw: str           # 국가 세번 원문
    name_ko: str | None              # 한글 품명
    name_en: str | None              # 영문 품명
    rate_kind_code: str | None       # 세율 구분 부호
    rate_kind_name: str | None       # 세율 구분 이름
    agreement_label: str | None      # 협정 이름
    origin_country_code: str | None  # 원산지 국가 코드
    origin_condition: str | None     # 원산지 조건
    usage_code: str | None           # 용도 부호
    usage_name: str | None           # 용도 이름
    rate_form_code: str | None       # 세율 형태 코드
    combine_rule_code: str | None    # 구성 요소 결합 규칙
    rate_expression: str | None      # 세율 원문 표현
    valid_start_date: str | None     # 유효 시작일(YYYYMMDD)
    valid_end_date: str | None       # 유효 종료일(YYYYMMDD)
    source_as_of: str | None         # 원천 자료 기준일
    validity_status: str             # START_UNKNOWN(시작일 없음) 또는 CONFIRMED
    basis_raw: str | None            # 관세율표 표기 기준 원문
    note_text: str | None            # 원천 비고
    source_key: str                  # 공식 출처 키
    source_artifact_id: str          # 원천 파일 ID
    file_name: str                   # 원천 파일 이름
    sheet_no: int                    # 원천 시트 번호
    row_no: int                      # 원천 행 번호
    component_no: int | None         # 구성 요소 번호. 구성 요소가 없으면 None
    component_kind: str | None       # 구성 요소 종류(AD_VALOREM 등)
    rate_percent: Decimal | None     # 종가 세율(%)
    unit_amount: Decimal | None      # 종량 세율 금액
    currency_code: str | None        # 종량 세율 통화
    quantity_unit: str | None        # 종량 세율 수량 단위
    condition_text: str | None       # 구성 요소 적용 조건


# ==============================================================
# 세율 항목 한 건 (같은 항목의 구성 요소 행을 components 에 모은 값)
# ==============================================================
class TariffRateRow(RateSqlRow):

    # ==============================================================
    # 멤버 변수 (Repository 가 덧붙인 값)
    # ==============================================================
    territory: str                   # 관세 영역 코드(territory_code 와 같음)
    hs6: str                         # HS 6자리(hs6_code 와 같음)
    components: list[RateSqlRow]     # 이 세율 항목의 구성 요소 행
