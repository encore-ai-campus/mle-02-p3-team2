"""관세율 원문 문자열을 세율 형태·결합 방식·구성 요소로 나눕니다.

확실한 표기만 해석합니다. 연도별 일정, 원산지 조건 나열, 가격 구간 같은 표기는
구성 요소를 만들지 않고 UNVERIFIED 로 두며 원문(RATE_EXPRESSION)을 그대로 씁니다.
해석하지 못한 것을 0% 로 만들지 않습니다.
"""

import re

NUMBER = r"(\d+(?:,\d{3})*(?:\.\d+)?)"
PERCENT_ONLY = re.compile(rf"^\(?\s*{NUMBER}\s*%\s*\)?$")
FREE_ONLY = re.compile(r"^\(?\s*(?:free|exemption)\s*\)?$", re.IGNORECASE)
INDIA_ALL_GOODS = re.compile(rf"^{NUMBER}\s*%\s*-\s*all goods$", re.IGNORECASE)
EU_SINGLE_DUTY = re.compile(rf"^{NUMBER}\s*%\s*-\s*(?:Third country duty|Tariff preference)\s*(\([^)]*\))?$")
USA_GROUP = re.compile(rf"(Free|{NUMBER}\s*%)\s*\(([^)]*)\)")
# (정규식, 통화, 수량 단위, 금액 배율). 첫 그룹이 금액, 단위가 두 번째 그룹이면 단위 자리에 None.
SPECIFIC_PATTERNS = [
    (re.compile(rf"^{NUMBER}\s*¢\s*/\s*([A-Za-z]+\.?)$"), "USD", None, 0.01),
    (re.compile(rf"^{NUMBER}\s*yen\s*/\s*(\S+)$"), "JPY", None, 1),
    (re.compile(rf"^{NUMBER}\s*yuan\s*/\s*(kg|liter|square meter)$"), "CNY", None, 1),
    (re.compile(rf"^NT\$\s*{NUMBER}\s*/\s*([A-Z]{{3}})$"), "TWD", None, 1),
    (re.compile(rf"^{NUMBER}\s*USD\s*/\s*(kg|piece)$"), "USD", None, 1),
]
HIGHER = re.compile(r",?\s*whichever is (?:the )?(?:higher|greater)\.?$", re.IGNORECASE)


def to_number(text: str) -> float:
    return float(text.replace(",", ""))


def ad_valorem(percent: float, condition: str | None = None) -> dict:
    return {"COMPONENT_KIND": "AD_VALOREM", "RATE_PERCENT": percent, "UNIT_AMOUNT": None, "CURRENCY_CODE": None,
            "QUANTITY_UNIT": None, "BASE_QUANTITY": None, "UNIT_BASIS_CODE": None, "COMPONENT_EXPRESSION": None,
            "CONDITION_TEXT": condition}


def specific(amount: float, currency: str | None, unit: str | None, basis: str) -> dict:
    stated = basis == "STATED"
    return {"COMPONENT_KIND": "SPECIFIC", "RATE_PERCENT": None, "UNIT_AMOUNT": amount, "CURRENCY_CODE": currency,
            "QUANTITY_UNIT": unit, "BASE_QUANTITY": 1 if stated else None, "UNIT_BASIS_CODE": basis,
            "COMPONENT_EXPRESSION": None, "CONDITION_TEXT": None}


def parse_term(text: str) -> dict | None:
    """'6.3%', 'Free', '13.5¢/kg' 처럼 항 하나."""
    text = text.strip()

    if FREE_ONLY.match(text):
        return ad_valorem(0)

    if match := PERCENT_ONLY.match(text):
        return ad_valorem(to_number(match[1]))

    for pattern, currency, _, scale in SPECIFIC_PATTERNS:

        if match := pattern.match(text):
            return specific(round(to_number(match[1]) * scale, 8), currency, match[2].rstrip("."), "STATED")
    return None


def result(form: str, combine: str, components: list[dict]) -> dict:
    return {"RATE_FORM_CODE": form, "COMBINE_RULE_CODE": combine, "components": components}


def unverified() -> dict:
    return result("UNVERIFIED", "UNVERIFIED", [])


def parse_rate(country: str, raw: str) -> dict:
    """반환: {RATE_FORM_CODE, COMBINE_RULE_CODE, components}."""
    text = raw.strip()
    term = parse_term(text)

    if term:
        form = "AD_VALOREM" if term["COMPONENT_KIND"] == "AD_VALOREM" else "SPECIFIC"
        return result(form, "SINGLE", [term])

    if country == "IND" and (match := INDIA_ALL_GOODS.match(text)):
        return result("AD_VALOREM", "SINGLE", [ad_valorem(to_number(match[1]))])

    if country == "EU" and (match := EU_SINGLE_DUTY.match(text)):
        return result("AD_VALOREM", "SINGLE", [ad_valorem(to_number(match[1]), match[2])])

    # 미국 특혜 열: "Free (A+,...,KR,...) 3.2% (JP)" 중 KR 이 적힌 묶음만 한국산에 해당한다
    if country == "USA":
        groups = list(USA_GROUP.finditer(text))

        if groups and not USA_GROUP.sub("", text).strip():
            for group in groups:
                codes = [code.strip().rstrip("+*") for code in group[3].split(",")]

                if "KR" in codes:
                    percent = 0 if group[1] == "Free" else to_number(group[2])
                    return result("CONDITIONAL", "CONDITIONAL", [ad_valorem(percent, f"특혜 코드 KR: {group[0]}"[:2000])])
        if groups:
            return unverified()

    if match := HIGHER.search(text):
        terms = [parse_term(part) for part in text[:match.start()].split(" or ")]

        if len(terms) == 2 and all(terms):
            return result("CONDITIONAL", "HIGHER_OF", terms)
        return result("CONDITIONAL", "HIGHER_OF", [])

    if "+" in text:
        terms = [parse_term(part) for part in text.split("+")]

        if len(terms) > 1 and all(terms):
            return result("COMPOUND", "SUM", terms)
    return unverified()


def parse_korean_rate(percent: str, unit_tax: str, base_price: str) -> dict:
    """한국 세율표의 세 값. 통화·수량 단위와 결합 방식은 원천에 없다."""
    components = []

    if percent:
        components.append(ad_valorem(float(percent)))

    if unit_tax:
        components.append(specific(float(unit_tax), None, None, "UNSTATED"))

    if percent and unit_tax:
        return result("COMPOUND", "UNVERIFIED", components)

    if unit_tax:
        return result("SPECIFIC", "SINGLE", components)

    if percent:
        return result("AD_VALOREM", "UNVERIFIED" if base_price else "SINGLE", components)
    return unverified()
