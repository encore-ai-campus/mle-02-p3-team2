# 원본: simple_project_graph, sync_packages.py 로 복사
"""한국 관세율 여러 행을 예상 적용 세율과 참고 세율로 나누는 안내.

관세법 제50조와 FTA 관세특례법 제5·6·8조의 적용 순서와 요건을 따릅니다 (국가법령정보센터, 2026-12-26 확인). 가장 낮은 세율을 고르지 않고, 조건을 알 수 없으면 정하지 않습니다.
DB 의 세율 값은 그대로 보이고 계산하거나 합치지 않습니다.
"""

import re                                                         # 세율 숫자와 선택 번호 읽기
from typing import NamedTuple                                     # 화면에 넘기는 값

# (부호 앞글자, 적용 조건, 원산지에 따라 신청하는 세율인지) 앞에서부터 맞는 것 하나
KINDS: list[tuple[str, str, bool]] = [
    ("FUS", "원산지가 미국이고 원산지증빙서류를 갖추어, 수입신고 수리 전까지 협정관세를 신청한 경우. 관세법에 따른 세율보다 높으면 적용하지 않음", True),
    ("A", "먼저 적용할 다른 세율이 없는 경우", False),
    ("C", "WTO 회원국 등 대상 원산지이고, 기본세율보다 낮은 경우", False),
    ("W1", "정해진 물량 안에서 수입 추천을 받은 경우. 기본세율보다 높아도 먼저 적용될 수 있음", False),
    ("W2", "수입 추천을 받지 않은 경우. 기본세율보다 높아도 먼저 적용될 수 있음", False),
    ("P", "정해진 기간·물량과 추천 등 할당관세 조건에 맞는 경우", False),
    ("L", "조정관세를 매기는 기간과 대상 물품에 해당하는 경우", False),
    ("T", "수입 물량이나 가격이 특별긴급관세 발동 기준에 이른 경우", False),
    ("I", "덤핑방지관세 대상 공급자·물품인 경우. 다른 관세에 더해 따로 매김", False),
    ("U", "북한이 원산지인 물품", True),
    ("R", "대상 최빈국이 원산지이고 증명을 갖춘 경우", True),
    ("E", "FTA가 아닌 관세법상 협정세율. 해당 협정 나라가 원산지이고 증명을 갖춘 경우", True),
    ("G", "대상 개발도상국이 원산지이고 증명을 갖춘 경우", True),
    ("D", "대상 개발도상국이 원산지이고 증명을 갖춘 경우", True),
]
FTA_CHOICE = ". 협정세율이 여러 개라 어느 선택에 해당하는지 관세청에서 확인 필요"
OTHER_FTA_NOTE = "FTA는 **한미 FTA만** 지원해요. 다른 나라·지역의 FTA는 세율 조회, 추천, 비교, 적용 판단을 하지 않아요. 관세청에서 확인해 주세요."
PARTNERS = ("EU|유럽|영국|중국|일본|호주|뉴질랜드|캐나다|칠레|페루|콜롬비아|베트남|아세안|ASEAN|인도네시아|인도|싱가포르|터키|튀르키예|이스라엘|캄보디아|필리핀"
            "|EFTA|에프타|중미|독일|프랑스|이탈리아|스페인|태국|말레이시아")
OTHER_FTA = re.compile(rf"RCEP|CPTPP|CEPA|역내\s*포괄적|(?:다른|기타)\s*(?:나라|국가|지역)?의?\s*FTA|한(?:국)?\s*[-·ㆍ–]\s*(?:중|일|영|{PARTNERS})|한(?:중|일|영)\s*FTA"
                       rf"|(?:{PARTNERS})[^.?!\n]{{0,30}}(?:FTA|자유무역협정|(?<!WTO)(?<!WTO )협정\s*(?:세율|관세))", re.IGNORECASE)
FROM_PARTNER = re.compile(rf"(?:{PARTNERS})(?:산|에서)?|만든|생산한", re.IGNORECASE)
UNKNOWN_CONDITION = "적용 대상과 조건을 관세청에서 확인해야 하는 세율"
NO_SUM = "세율끼리 서로 더하지 않아요. 수입할 때 조건에 맞는 세율 하나를 적용해요."
GENERAL = "원산지 특혜를 신청하지 않는 일반 수입 기준이에요. 덤핑방지관세 같은 추가 관세 대상인지는 이 자료로 알 수 없어 확인이 필요해요."
PRIORITY = """**어떤 세율이 먼저인가요?** (관세법 제50조)
1. 덤핑방지관세·상계관세·긴급관세·농림축산물 특별긴급관세 등
2. WTO협정세율 같은 국제협력관세, 편익관세: 아래 3~5번 세율보다 **낮을 때만** 먼저 적용
3. 할당관세·계절관세·조정관세 (할당관세는 4번보다 낮을 때만, 조정관세 일부는 1번)
4. 일반특혜관세
5. 잠정세율, 그다음 기본세율

- 예외: 국내외 가격차만큼 양허했거나 시장을 열면서 기본세율보다 높게 양허한 농림축산물 가운데 대통령령으로 정한 물품은, 양허세율이 기본세율보다 높아도 먼저 적용돼요.
- FTA 협정세율은 위 순서로 정한 세율보다 낮을 때 써요. 세율이 같으면 신청한 경우에 쓸 수 있어요. 다만 1번 세율은 FTA 협정세율보다 먼저 적용돼요.
- FTA 협정세율을 쓰려면 협정 대상 물품이고, 원산지가 협정 상대국이며, 원산지증빙서류를 갖추어 수입신고 수리 전까지 신청해야 해요. 놓쳤다면 수리일부터 1년 안에 신청할 수 있어요.
- 덤핑방지관세·상계관세처럼 다른 관세에 더해 따로 매기는 관세가 있을 수 있어요. 이 화면의 세율만으로 전체 세금을 계산하지 마세요.

출처: 국가법령정보센터 [관세법 제50조](https://www.law.go.kr/법령/관세법/제50조) (2026-10-02 시행), [FTA 관세특례법 제5조](https://www.law.go.kr/법령/자유무역협정의이행을위한관세법의특례에관한법률/제5조)·제6조·제8조·제9조 (2026-01-02 시행)"""


# 화면에 보일 세율 한 줄
# 한미 FTA 가 아닌 FTA 를 말했는지. DB 에는 다른 FTA 세율도 있지만 지원 범위가 아니라 조회 단계에서 뺌
def asks_other_fta(text: str) -> bool:
    return bool(OTHER_FTA.search(text or ""))


class RateLine(NamedTuple):
    code: str                                                     # 10자리 번호
    kind: str                                                     # 세율 부호
    name: str                                                     # 세율 이름
    value: str                                                    # DB 값 그대로 ('종가 '만 뺌)
    condition: str                                                # 적용 조건
    special: bool                                                 # 원산지에 따라 신청하는 세율


# 예상 적용 세율과 이유, 전체 세율
class RateGuide(NamedTuple):
    expected: RateLine | None                                     # 조건을 알 수 없으면 None
    reason: str                                                   # 그렇게 본 이유, 또는 정하지 못한 이유
    lines: list[RateLine]                                         # 예상 적용 세율을 포함한 전체

    def others(self) -> list[RateLine]:
        return [line for line in self.lines if line != self.expected]


def percent(value: str) -> float | None:
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*%\s*", value)      # 종량세·조건이 붙은 세율은 None
    return float(found.group(1)) if found else None


def rate_line(rate: dict) -> RateLine:
    kind: str = rate["rate_kind"] or ""
    condition, special = next(((text, origin) for prefix, text, origin in KINDS if kind.startswith(prefix)), (UNKNOWN_CONDITION, False))
    return RateLine(rate["national_code"], kind, rate.get("rate_kind_name") or {"A": "기본세율", "C": "WTO협정세율"}.get(kind, kind) or "종류 확인 필요", (rate["value"] or "확인 필요").removeprefix("종가 "),
                    condition, special)


# ==============================================================
# 예상 적용 세율. 기본세율과 WTO협정세율만 견주면 되는 번호에서만 정하고, 나머지는 이유를 알려 줌
#   할당·조정·양허·특별긴급관세나 모르는 부호가 하나라도 있으면 추천·물량·기간을 알아야 해서 정하지 않음
# ==============================================================
def rate_guide(rates: list[dict]) -> RateGuide:
    lines: list[RateLine] = list(dict.fromkeys(rate_line(rate) for rate in rates))
    several: bool = len({line.kind for line in lines if line.kind.startswith("FUS")}) > 1
    lines = [line._replace(condition=line.condition + FTA_CHOICE) if several and line.kind.startswith("FUS") else line for line in lines]
    general: list[RateLine] = [line for line in lines if not line.special]
    special_terms: list[RateLine] = [line for line in general if line.kind not in ("A", "C")]
    basic: list[RateLine] = [line for line in general if line.kind == "A"]
    wto: list[RateLine] = [line for line in general if line.kind == "C"]

    if not lines:
        return RateGuide(None, "조회한 세율 자료가 없어요.", lines)
    if len({line.code for line in lines}) > 1:
        return RateGuide(None, "10자리 번호마다 세율이 다를 수 있어요. 번호를 10자리까지 정하면 알려 드려요.", lines)
    if special_terms:
        names: str = "·".join(dict.fromkeys(line.name for line in special_terms))
        return RateGuide(None, f"{names} 자료가 있어 추천 여부, 물량, 기간 같은 조건에 따라 달라져요.", lines)
    if any(rate.get("validity") == "START_UNKNOWN" for rate in rates if rate["rate_kind"] in ("A", "C")):
        return RateGuide(None, "세율이 언제부터 적용되는지 자료에서 확인하지 못했어요.", lines)
    if len(basic) != 1 or len(wto) > 1 or any(percent(line.value) is None for line in [*basic, *wto]):
        return RateGuide(None, "기본세율과 WTO협정세율을 퍼센트로 견줄 수 없어요.", lines)
    if wto and percent(wto[0].value) < percent(basic[0].value):
        return RateGuide(wto[0], f"WTO협정세율이 기본세율({basic[0].value})보다 낮아 먼저 적용돼요. WTO 회원국 등 대상 원산지일 때예요. {GENERAL}", lines)
    if wto and percent(wto[0].value) > percent(basic[0].value):
        return RateGuide(basic[0], f"WTO협정세율({wto[0].value})은 기본세율보다 높아 적용하지 않아요. {GENERAL}", lines)
    return RateGuide(basic[0], f"{'WTO협정세율이 기본세율과 같아요.' if wto else '견줄 WTO협정세율 자료가 없어 기본세율로 봤어요.'} {GENERAL}", lines)
