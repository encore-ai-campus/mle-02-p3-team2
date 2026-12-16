"""미국 USITC HTS(Harmonized Tariff Schedule) 공식 REST API Client 입니다.

명세: USITC "HTS System User Guide (External)" — 기본 URL https://hts.usitc.gov/reststop, 검색 GET /search?keyword=.
이용 조건(호출 한도 등)이 서면으로 확인되기 전에는 서비스가 이 Client 를 호출하지 않도록 기본 비활성이다.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from .external_tariff_client import ExternalTariffClient
from .external_tariff_model import (AMBIGUOUS, KIND_GENERAL, KIND_OTHER, KIND_SPECIAL, NOT_FOUND, OK, UNAVAILABLE,
                                    ExternalItem, ExternalLookup, ExternalRate)

BASE_URL = "https://hts.usitc.gov/reststop"
MAX_ITEMS = 10                                                              # 짧은 코드로 조회했을 때 담는 하위 품목 수
LICENSE_NOTE = "미국 정부 저작물(공공 도메인 표기, data.gov). API 호출 한도·약관은 별도 확인 필요"
KST = timezone(timedelta(hours=9))
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def http_fetch(url: str, timeout: float) -> tuple[int, str]:
    """실제 HTTP GET. 사용자 정보 없이 일반 클라이언트 이름만 보낸다. (상태 코드, 본문)"""
    request = urllib.request.Request(url, headers={"User-Agent": "trade-compliance-assistant-client", "Accept": "application/json"})

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:                                 # 4xx·5xx 도 상태 코드로 돌려준다
        return error.code, ""


def percent_of(raw: str) -> float | None:
    """단순 종가율("Free", "5%")만 숫자로 읽는다. 복합·종량세·조건부는 None (원문으로만 보인다)."""
    text = raw.strip()

    if text.lower() == "free":
        return 0.0

    if match := PERCENT.fullmatch(text):
        return float(match.group(1))
    return None


def agreement_codes(special: str) -> list[str]:
    """special 원문의 괄호 안 기호를 그대로 모은다. 기호의 뜻(협정)은 General Note 로 확인해야 하며 여기서 해석하지 않는다."""
    codes: list[str] = []

    for group in re.findall(r"\(([^)]*)\)", special):
        codes += [code.strip() for code in group.split(",") if code.strip()]
    return codes


def plain_text(value) -> str:
    """각주 같은 원천 값을 사람이 읽을 문자열로 (HTML 태그 제거)."""

    if isinstance(value, dict):
        value = value.get("value") or json.dumps(value, ensure_ascii=False)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(value))).strip()


def text_or_none(value) -> str | None:
    """빈 값·"None" 이 아닌 원천 값만 문자열로 남긴다 (없는 값을 만들어 넣지 않는다)."""

    if value in (None, "", [], {}):
        return None
    return plain_text(json.dumps(value, ensure_ascii=False)) if isinstance(value, (list, dict)) else plain_text(value)


# ==============================================================
# 미국 USITC HTS Client
# search API 한 번으로 HS 코드(숫자) 일치·하위 품목을 가져와 ExternalItem 으로 바꾼다.
# fetch 는 (url, timeout) -> (상태 코드, 본문) 함수이며 기본은 실제 HTTP 이다.
# ==============================================================
class UsHtsClient(ExternalTariffClient):
    """USITC HTS REST API 로 미국 관세율을 조회한다."""

    territory = "USA"
    provider_name = "USITC HTS"

    def __init__(self, timeout: float = 10.0, fetch=http_fetch) -> None:
        self.timeout = timeout                                              # 호출 제한 시간 (초)
        self.fetch = fetch                                                  # HTTP 함수 (기본 실제 호출)

    def lookup(self, hs_code: str, origin: str | None = None) -> ExternalLookup:
        code = re.sub(r"\D", "", hs_code)
        url = f"{BASE_URL}/search?{urllib.parse.urlencode({'keyword': code})}"   # 코드 검증을 거친 숫자만 URL 에 넣는다
        result = ExternalLookup(provider=self.provider_name, territory=self.territory, query_code=code, status=UNAVAILABLE,
                                source_url=url, retrieved_at=datetime.now(KST).isoformat(timespec="seconds"),
                                license_note=LICENSE_NOTE, caveats=self.caveats(origin))

        if not 4 <= len(code) <= 10:
            result.error = "InvalidCode"
            return result

        try:
            status, body = self.fetch(url, self.timeout)

            if status != 200:
                result.error = f"HTTP{status}"
                return result
            records = json.loads(body)

            if not isinstance(records, list):
                result.error = "UnexpectedResponse"
                return result
            items = [item for record in records if (item := self.item_of(record)) is not None]
        except Exception as error:                                          # 시간 초과·연결·해석 오류를 모두 상태로 알린다 (메시지는 담지 않음)
            result.error = type(error).__name__
            return result
        return self.select(result, code, items)

    def item_of(self, record: dict) -> ExternalItem | None:
        """원천 한 줄을 ExternalItem 으로. 세율 열이 모두 비면 제목·구분 줄이므로 건너뛴다."""
        columns = [(KIND_GENERAL, "general"), (KIND_SPECIAL, "special"), (KIND_OTHER, "other")]
        rates = []

        for kind, column in columns:
            raw = (record.get(column) or "").strip()

            if raw:
                rates.append(ExternalRate(kind, column, raw, percent_of(raw),
                                          agreement_codes(raw) if kind == KIND_SPECIAL else []))
        htsno = record.get("htsno") or ""

        if not rates or not htsno:
            return None
        footnotes = record.get("footnotes") or []
        return ExternalItem(code=re.sub(r"\D", "", htsno), display_code=htsno, description=plain_text(record.get("description") or ""),
                            units=[plain_text(unit) for unit in (record.get("units") or [])], rates=rates,
                            additional_duties=text_or_none(record.get("additionalDuties")),
                            effective_period=text_or_none(record.get("effectivePeriod")),
                            footnotes=[plain_text(note) for note in footnotes])

    def select(self, result: ExternalLookup, code: str, items: list[ExternalItem]) -> ExternalLookup:
        """검색 결과 중 요청 코드와 정확히 같은 세번, 없으면 그 코드로 시작하는 하위 세번을 고른다."""
        exact = [item for item in items if item.code == code]
        below = [item for item in items if item.code.startswith(code) and item.code != code]

        if exact:
            result.status, result.match_kind, result.items = OK, "EXACT", exact
        elif below:
            result.match_kind = "DESCENDANTS"
            result.truncated = len(below) > MAX_ITEMS
            result.items = below[:MAX_ITEMS]
            result.status = OK if len(below) == 1 else AMBIGUOUS            # 하위 품목이 여럿이면 하나로 정하지 않는다
        else:
            result.status = NOT_FOUND
        return result

    def caveats(self, origin: str | None) -> list[str]:
        """이 조회만으로 확정할 수 없는 조건. 항상 붙인다."""
        notes = ["제99장 추가관세(additionalDuties 포함)와 예외 규정은 이 조회로 확인하지 않았습니다. 실제 적용 세율을 확정하지 않습니다.",
                 "special 열의 괄호 기호는 협정·특혜 적용 대상 표시이며 원산지 요건 충족이 필요합니다 (General Note 확인)."]
        notes.append("원산지가 질문에서 확인되지 않아 special 세율의 적용 여부를 판단하지 않았습니다." if not origin
                     else f"원산지 {origin} 와 special 기호의 대응은 확인하지 않았습니다.")
        return notes
