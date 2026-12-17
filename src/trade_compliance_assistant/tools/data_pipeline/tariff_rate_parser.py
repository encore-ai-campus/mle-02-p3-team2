"""관세율 원문 문자열을 세율 형태·결합 방식·구성 요소로 나눕니다.

확실한 표기만 해석합니다. 연도별 일정, 원산지 조건 나열, 가격 구간 같은 표기는
구성 요소를 만들지 않고 UNVERIFIED 로 두며 원문(RATE_EXPRESSION)을 그대로 씁니다.
해석하지 못한 것을 0% 로 만들지 않습니다.
"""

import re                                                                                                               # 허용된 세율 표기·조합 규칙만 정규식으로 인식

NUMBER = r"(\d+(?:,\d{3})*(?:\.\d+)?)"                                                                                  # 쉼표 구분 천 단위와 소수점을 허용하는 숫자 부분식
PERCENT_ONLY = re.compile(rf"^\(?\s*{NUMBER}\s*%\s*\)?$")                                                               # 괄호가 있을 수 있는 단일 퍼센트 세율
FREE_ONLY = re.compile(r"^\(?\s*(?:free|exemption)\s*\)?$", re.IGNORECASE)                                              # 영문 무관세 표기를 대소문자 구분 없이 인식
INDIA_ALL_GOODS = re.compile(rf"^{NUMBER}\s*%\s*-\s*all goods$", re.IGNORECASE)                                         # 인도 전 품목 세율 열 표기
EU_SINGLE_DUTY = re.compile(rf"^{NUMBER}\s*%\s*-\s*(?:Third country duty|Tariff preference)\s*(\([^)]*\))?$")           # EU 세율과 조건 괄호를 함께 인식
USA_GROUP = re.compile(rf"(Free|{NUMBER}\s*%)\s*\(([^)]*)\)")                                                           # 미국 특혜 코드 묶음의 세율·국가 코드 그룹
# (정규식, 통화, 수량 단위, 금액 배율). 첫 그룹이 금액, 단위가 두 번째 그룹이면 단위 자리에 None.
SPECIFIC_PATTERNS = [
    (re.compile(rf"^{NUMBER}\s*¢\s*/\s*([A-Za-z]+\.?)$"), "USD", None, 0.01),
    (re.compile(rf"^{NUMBER}\s*yen\s*/\s*(\S+)$"), "JPY", None, 1),
    (re.compile(rf"^{NUMBER}\s*yuan\s*/\s*(kg|liter|square meter)$"), "CNY", None, 1),
    (re.compile(rf"^NT\$\s*{NUMBER}\s*/\s*([A-Z]{{3}})$"), "TWD", None, 1),
    (re.compile(rf"^{NUMBER}\s*USD\s*/\s*(kg|piece)$"), "USD", None, 1),
]
HIGHER = re.compile(r",?\s*whichever is (?:the )?(?:higher|greater)\.?$", re.IGNORECASE)                                # 더 큰 세율 선택 문구의 끝부분 탐지


# ==============================================================
# 쉼표 구분자를 제거해 세율·금액을 실수로 변환
# ==============================================================
def to_number(text: str) -> float:
    return float(text.replace(",", ""))                                                                                 # 천 단위 구분 쉼표를 제거한 뒤 계산 가능한 숫자로 변환


# ==============================================================
# 퍼센트 종가세 구성 요소를 공통 컬럼 구조로 변환
# ==============================================================
def ad_valorem(percent: float, condition: str | None = None) -> dict:
    return {"COMPONENT_KIND": "AD_VALOREM", "RATE_PERCENT": percent, "UNIT_AMOUNT": None, "CURRENCY_CODE": None,        # 종가세 퍼센트 외에 원문에서 확인할 수 없는 종량 값은 None
            "QUANTITY_UNIT": None, "BASE_QUANTITY": None, "UNIT_BASIS_CODE": None, "COMPONENT_EXPRESSION": None,
            "CONDITION_TEXT": condition}


# ==============================================================
# 금액·통화·수량 단위가 있는 종량세 구성 요소를 구성
# 원문에 단위 기준이 확인된 경우만 기준 수량 1을 부여한다.
# ==============================================================
def specific(amount: float, currency: str | None, unit: str | None, basis: str) -> dict:
    stated = basis == "STATED"                                                                                          # 원문에 단위 분모가 쓰였을 때만 기준 수량 1을 기록
    return {"COMPONENT_KIND": "SPECIFIC", "RATE_PERCENT": None, "UNIT_AMOUNT": amount, "CURRENCY_CODE": currency,       # 단위 세액을 공통 저장 컬럼 형식으로 반환
            "QUANTITY_UNIT": unit, "BASE_QUANTITY": 1 if stated else None, "UNIT_BASIS_CODE": basis,
            "COMPONENT_EXPRESSION": None, "CONDITION_TEXT": None}


# ==============================================================
# 확인된 단일 무관세·퍼센트·종량 표기만 구성 요소로 반환
# 알 수 없는 표기는 None으로 반환해 미확인 원문과 0%를 구분한다.
# ==============================================================
def parse_term(text: str) -> dict | None:
    """'6.3%', 'Free', '13.5¢/kg' 처럼 항 하나."""
    text = text.strip()                                                                                                 # 표 셀 양끝 공백만 정리하고 원문 표현의 중간 조건은 보존

    if FREE_ONLY.match(text):                                                                                           # 원문에 무관세 표현이 명시된 경우만 0% 구성 요소 생성
        return ad_valorem(0)                                                                                            # 확인된 Free·Exemption만 명시적 0% 종가 구성 요소로 변환

    if match := PERCENT_ONLY.match(text):                                                                               # walrus로 정규식 결과를 저장하면서 매칭 여부 판정
        return ad_valorem(to_number(match[1]))                                                                          # 첫 포획 숫자를 퍼센트 값으로 바꿔 종가세 객체 구성

    for pattern, currency, _, scale in SPECIFIC_PATTERNS:                                                               # 허용된 종량 표기를 목록 순서대로 확인

        if match := pattern.match(text):                                                                                # 국가별 확인 패턴 중 최초 일치 항목 선택
            return specific(round(to_number(match[1]) * scale, 8), currency, match[2].rstrip("."), "STATED")            # 센트 등 금액 배율·단위 마침표를 정리해 종량세 구성
    return None                                                                                                         # 어떤 패턴도 확인되지 않으면 0%로 추정하지 않고 해석 실패 표시


# ==============================================================
# 세율 형태·결합 규칙과 구성 요소 목록을 로더가 읽는 dict로 정리
# ==============================================================
def result(form: str, combine: str, components: list[dict]) -> dict:
    return {"RATE_FORM_CODE": form, "COMBINE_RULE_CODE": combine, "components": components}                             # 상위 세율 형태·결합 규칙과 구성 요소를 DB 로더 형식으로 반환


# ==============================================================
# 해석할 수 없는 세율을 빈 구성 요소와 미검증 코드로 표현
# ==============================================================
def unverified() -> dict:
    return result("UNVERIFIED", "UNVERIFIED", [])                                                                       # 원문을 유지하면서 해석값은 미검증 상태로 표시


# ==============================================================
# 국가별 원문 세율 문자열을 한 항 또는 조건부·복합 관세로 해석
# 단일 값부터 검사하고 국가별 허용 패턴, 큰 값 선택, 합산 순서로 판별한다.
# ==============================================================
def parse_rate(country: str, raw: str) -> dict:
    """반환: {RATE_FORM_CODE, COMBINE_RULE_CODE, components}."""
    text = raw.strip()                                                                                                  # 셀 양끝 공백을 제거하고 원문 내용은 보존
    term = parse_term(text)                                                                                             # 국가 예외 규칙보다 먼저 공통 단일 세율 표기를 검사

    if term:                                                                                                            # 단일 종가·종량세로 확정 해석했는지 확인
        form = "AD_VALOREM" if term["COMPONENT_KIND"] == "AD_VALOREM" else "SPECIFIC"                                   # 구성 요소 종류에서 상위 세율 형태 결정
        return result(form, "SINGLE", [term])                                                                           # 단일 항 하나와 SINGLE 결합 규칙으로 반환

    if country == "IND" and (match := INDIA_ALL_GOODS.match(text)):                                                     # 인도 전 품목 표기가 완전히 일치할 때만 해석
        return result("AD_VALOREM", "SINGLE", [ad_valorem(to_number(match[1]))])                                        # 숫자 세율을 단일 종가세로 변환

    if country == "EU" and (match := EU_SINGLE_DUTY.match(text)):                                                       # EU에서 알려진 특정 문구 구조에 한해 파싱
        return result("AD_VALOREM", "SINGLE", [ad_valorem(to_number(match[1]), match[2])])                              # 괄호 조건이 있으면 조건 텍스트로 보존

                                                                                                                        # 미국 특혜 열: "Free (A+,...,KR,...) 3.2% (JP)" 중 KR 이 적힌 묶음만 한국산에 해당한다
    if country == "USA":                                                                                                # 미국 표기는 국가 특혜 묶음 구조를 별도로 판정
        groups = list(USA_GROUP.finditer(text))                                                                         # 전체 특혜 그룹을 원문 등장 순서로 수집

        if groups and not USA_GROUP.sub("", text).strip():                                                              # 남는 텍스트까지 확인해 일부만 인식된 특혜식을 임의 해석하지 않음
            for group in groups:                                                                                        # 각 괄호 안의 원산지 코드 그룹을 확인
                codes = [code.strip().rstrip("+*") for code in group[3].split(",")]                                     # 구분자로 나눈 뒤 바깥 공백과 특수 표식을 제거

                if "KR" in codes:                                                                                       # 한국이 포함된 특혜 코드 그룹만 국내 적용 가능 후보
                    percent = 0 if group[1] == "Free" else to_number(group[2])                                          # Free만 0으로 처리하고 그 밖에는 명시된 숫자 사용
                    return result("CONDITIONAL", "CONDITIONAL", [ad_valorem(percent, f"특혜 코드 KR: {group[0]}"[:2000])])  # 한국 코드가 있는 특혜 묶음만 조건부 항으로 반환
        if groups:                                                                                                      # 그룹은 발견했지만 KR 조건이 없으면 한국에 적용하지 않음
            return unverified()                                                                                         # 외국 특혜 묶음을 국내 적용 세율로 오인하지 않음

    if match := HIGHER.search(text):                                                                                    # 비교 표현을 제거한 앞부분에서 두 항을 분리
        terms = [parse_term(part) for part in text[:match.start()].split(" or ")]                                       # 비교 문구 앞의 각 대안 세율을 공통 단일 항 파서로 확인

        if len(terms) == 2 and all(terms):                                                                              # 대안이 정확히 둘이고 둘 다 해석된 경우
            return result("CONDITIONAL", "HIGHER_OF", terms)                                                            # 양쪽 값을 보존하고 더 높은 값 선택 조건 표시
        return result("CONDITIONAL", "HIGHER_OF", [])                                                                   # 조건은 알지만 항을 해석하지 못하면 빈 구성으로 미검증 유지

    if "+" in text:                                                                                                     # 더하기 표기가 있을 때만 복합 세율 후보로 해석
        terms = [parse_term(part) for part in text.split("+")]                                                          # 더하기로 나눈 각 항을 독립적으로 파싱

        if len(terms) > 1 and all(terms):                                                                               # 모든 항을 해석한 경우에만 합산 구성 요소 보존
            return result("COMPOUND", "SUM", terms)                                                                     # 모든 구성 항을 확인한 경우 합산 구조로 보존
    return unverified()                                                                                                 # 부분 해석이나 알 수 없는 표기는 추정하지 않고 미검증 반환


# ==============================================================
# 한국 자료의 퍼센트·단위 세액·기준가격을 해석
# 종가·종량 항을 각각 남기되 원천이 설명하지 않은 복합 결합 규칙과 수량 단위는 추정하지 않는다.
# ==============================================================
def parse_korean_rate(percent: str, unit_tax: str, base_price: str) -> dict:
    """한국 세율표의 세 값. 통화·수량 단위와 결합 방식은 원천에 없다."""
    components = []                                                                                                     # 원문에서 확인되는 종가·종량 요소를 각각 모을 목록

    if percent:
        components.append(ad_valorem(float(percent)))                                                                   # 명시된 종가 퍼센트만 종가세 구성요소로 변환

    if unit_tax:
        components.append(specific(float(unit_tax), None, None, "UNSTATED"))                                            # 통화·단위가 주어지지 않아 미명시 기준의 종량세로 기록

    if percent and unit_tax:
        return result("COMPOUND", "UNVERIFIED", components)                                                             # 두 요소 존재는 보존하되 원천 결합 방식은 단정하지 않음

    if unit_tax:
        return result("SPECIFIC", "SINGLE", components)                                                                 # 종량 항만 확인된 경우 단일 종량세로 분류

    if percent:
        return result("AD_VALOREM", "UNVERIFIED" if base_price else "SINGLE", components)                               # 기준가격 존재 시 결합 규칙을 미확인 상태로 유지
    return unverified()                                                                                                 # 세율 구성값이 모두 비어 있으면 미검증 표기 반환
