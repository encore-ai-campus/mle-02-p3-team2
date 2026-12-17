"""미국 USITC HTS(Harmonized Tariff Schedule) 공식 REST API Client 입니다.

명세: USITC "HTS System User Guide (External)" — 기본 URL https://hts.usitc.gov/reststop, 검색 GET /search?keyword=.
이용 조건(호출 한도 등)이 서면으로 확인되기 전에는 서비스가 이 Client 를 호출하지 않도록 기본 비활성이다.
"""

import json                                                                                                                              # HTTP 응답 본문 파싱과 구조화 원천값 표시
import re                                                                                                                                # 번호에서 숫자를 추출하고 세율·각주 텍스트를 정리
import urllib.error                                                                                                                      # HTTP 오류에서 상태 코드만 가져오기 위해 사용
import urllib.parse                                                                                                                      # 검색 API의 keyword 값 URL 인코딩
import urllib.request                                                                                                                    # GET 요청 객체 구성과 응답 본문 읽기
from collections.abc import Callable                                                                                                     # 조회 함수를 인자로 받기 위한 함수 형
from datetime import datetime, timedelta, timezone                                                                                       # 조회 시각을 한국 시간 ISO 문자열로 기록

from .external_tariff_client import ExternalTariffClient                                                                                 # 외부 관세 조회 Client가 따르는 공통 계약
from ..model.external_tariff_model import (AMBIGUOUS, KIND_GENERAL, KIND_OTHER, KIND_SPECIAL, NOT_FOUND, OK, UNAVAILABLE,
                                    ExternalItem, ExternalLookup, ExternalRate)                                                          # 응답 상태 상수와 품목·세율·출처 자료형

BASE_URL = "https://hts.usitc.gov/reststop"                                                                                              # 보존용 초안이 참조하는 USITC 공식 REST 기본 경로
MAX_ITEMS = 10                                                                                                                           # 짧은 코드로 조회했을 때 담는 하위 품목 수
LICENSE_NOTE = "미국 정부 저작물(공공 도메인 표기, data.gov). API 호출 한도·약관은 별도 확인 필요"                                                                  # 이용 조건을 추가 확인해야 한다는 점을 결과에 전달
KST = timezone(timedelta(hours=9))                                                                                                       # 조회 시각을 한국 시간 기준으로 기록
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%")                                                                                             # 단순 퍼센트 표기만 수치 변환 후보로 식별


# ==============================================================
# 보존용 Client의 JSON GET을 실행해 HTTP 상태 코드와 본문을 반환
# HTTPError만 상태 코드로 바꾸고, 요청·디코딩 예외는 상위 조회 함수가 처리한다.
# ==============================================================
def http_fetch(url: str, timeout: float) -> tuple[int, str]:
    """실제 HTTP GET. 사용자 정보 없이 일반 클라이언트 이름만 보낸다. (상태 코드, 본문)"""
    request = urllib.request.Request(url, headers={"User-Agent": "trade-compliance-assistant-client", "Accept": "application/json"})     # 사용자 식별정보 없이 JSON을 요청하는 표준 HTTP 요청 객체

    try:                                                                                                                                 # HTTP 오류는 아래 예외 분기에서 상태 코드로 다룸

        with urllib.request.urlopen(request, timeout=timeout) as response:                                                               # 블록 종료 시 응답 연결을 닫는 Context Manager
            return response.status, response.read().decode("utf-8")                                                                      # Context Manager가 응답 자원을 닫고 상태 코드·UTF-8 본문 반환
    except urllib.error.HTTPError as error:                                                                                              # 4xx·5xx 도 상태 코드로 돌려준다
        return error.code, ""                                                                                                            # HTTP 본문은 버리고 상태 코드만 호출자에게 반환


# ==============================================================
# Free와 단순 백분율 표기만 숫자로 변환해 원문과 함께 보관
# ==============================================================
def percent_of(raw: str) -> float | None:
    """단순 종가율("Free", "5%")만 숫자로 읽는다. 복합·종량세·조건부는 None (원문으로만 보인다)."""
    text = raw.strip()                                                                                                                   # 앞뒤 공백을 제거해 허용한 세율 표기와 정확히 비교

    if text.lower() == "free":                                                                                                           # 대소문자와 무관한 단순 Free를 0으로 처리
        return 0.0                                                                                                                       # Free는 단순 면세 표현이므로 비교용 숫자 0으로 변환

    if match := PERCENT.fullmatch(text):                                                                                                 # 전체 문자열이 단일 퍼센트 형식인지 확인하며 매치 객체 저장
        return float(match.group(1))                                                                                                     # 퍼센트 기호를 제외한 숫자 부분만 부동소수점으로 반환
    return None                                                                                                                          # 복합·종량·조건부 세율을 임의 숫자로 해석하지 않음


# ==============================================================
# 특혜 세율 원문 괄호의 기호를 추출하고 협정 적용 여부는 해석하지 않음
# ==============================================================
def agreement_codes(special: str) -> list[str]:
    """special 원문의 괄호 안 기호를 그대로 모은다. 기호의 뜻(협정)은 General Note 로 확인해야 하며 여기서 해석하지 않는다."""
    codes: list[str] = []                                                                                                                # 원문에서 발견한 특혜 기호를 입력 순서대로 보관

    for group in re.findall(r"\(([^)]*)\)", special):                                                                                    # 괄호 안 원문을 모두 찾으며 기호의 법적 의미는 여기서 판단하지 않음
        codes += [code.strip() for code in group.split(",") if code.strip()]                                                             # 쉼표 단위의 빈 항목을 버리고 앞뒤 공백 제거 후 누적
    return codes                                                                                                                         # 해석은 하지 않고 원문에 실제 기재된 괄호 기호만 반환


# ==============================================================
# 원천 객체에서 읽을 문자열을 골라 태그를 지우고 공백을 정리
# ==============================================================
def plain_text(value: object) -> str:
    """각주 같은 원천 값을 사람이 읽을 문자열로 (HTML 태그 제거)."""

    if isinstance(value, dict):                                                                                                          # 원천 응답 값이 구조화 사전인 경우 대표 텍스트 우선 선택
        value = value.get("value") or json.dumps(value, ensure_ascii=False)                                                              # 단일 value가 있으면 우선 사용하고 아니면 전체 객체를 JSON으로 보존
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(value))).strip()                                                              # 태그를 공백으로 치환하고 연속 공백을 하나로 정리


# ==============================================================
# API의 미제공 값은 None으로 유지하고 값이 있으면 표시용 문자열로 변환
# ==============================================================
def text_or_none(value: object) -> str | None:
    """빈 값·"None" 이 아닌 원천 값만 문자열로 남긴다 (없는 값을 만들어 넣지 않는다)."""

    if value in (None, "", [], {}):
        return None                                                                                                                      # None과 빈 문자열·목록·사전은 원천 미제공으로 유지
    return plain_text(json.dumps(value, ensure_ascii=False)) if isinstance(value, (list, dict)) else plain_text(value)                   # 복합 값은 JSON 문자열로 보존하고 단일 값은 읽을 수 있게 정리


# ==============================================================
# 미국 USITC HTS Client
# search API 한 번으로 HS 코드(숫자) 일치·하위 품목을 가져와 ExternalItem 으로 바꾼다.
# fetch 는 (url, timeout) -> (상태 코드, 본문) 함수이며 기본은 실제 HTTP 이다.
# ==============================================================
class UsHtsClient(ExternalTariffClient):
    """USITC HTS REST API 로 미국 관세율을 조회한다."""

                                                                                                                                         # ==============================================================
                                                                                                                                         # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
                                                                                                                                         # ==============================================================
    timeout: float                                                                                                                       # 외부 GET에 전달할 최대 대기 초

    territory = "USA"                                                                                                                    # 이 Client 전체에서 쓰는 미국 관세 영역 코드
    provider_name = "USITC HTS"                                                                                                          # 결과의 출처 기관을 표시하는 클래스 값

                                                                                                                                         # ==============================================================
                                                                                                                                         # HTTP 제한 시간과 실제 요청을 수행하는 기본 함수 또는 주입 함수를 보관
                                                                                                                                         # ==============================================================
    def __init__(self, timeout: float = 10.0, fetch: Callable[[str, float], tuple[int, str]] = http_fetch) -> None:
        self.timeout = timeout                                                                                                           # 호출 제한 시간 (초)
        self.fetch = fetch                                                                                                               # 조회 시 사용할 실제 HTTP 함수 또는 호출자 제공 함수

                                                                                                                                         # ==============================================================
                                                                                                                                         # 숫자 품목번호로 외부 응답을 받아 조회 결과 객체로 구성
                                                                                                                                         # 코드 길이가 유효할 때만 요청하고 HTTP·JSON 형태 오류는 UNAVAILABLE 상태로 반환한다.
                                                                                                                                         # 정상 목록에서 품목 행만 추출해 정확 일치 또는 하위 품목 선택 단계에 넘긴다.
                                                                                                                                         # ==============================================================
    def lookup(self, hs_code: str, origin: str | None = None) -> ExternalLookup:
        code = re.sub(r"\D", "", hs_code)                                                                                                # 입력에서 숫자만 남겨 API 검색어와 검증에 동일하게 사용
        url = f"{BASE_URL}/search?{urllib.parse.urlencode({'keyword': code})}"                                                           # 코드 검증을 거친 숫자만 URL 에 넣는다
        result: ExternalLookup = ExternalLookup(                                                                                         # 이후 실패 시에도 출처와 요청 기본 정보를 결과에 유지
            provider=self.provider_name, territory=self.territory, query_code=code, status=UNAVAILABLE,
            source_url=url, retrieved_at=datetime.now(KST).isoformat(timespec="seconds"),
            license_note=LICENSE_NOTE, caveats=self.caveats(origin)
        )

        if not 4 <= len(code) <= 10:                                                                                                     # API가 받는 4~10자리 범위가 아니면 조회 전에 결과 상태로 반환
            result.error = "InvalidCode"                                                                                                 # 실패 유형 이름만 보관해 예외 메시지를 결과로 노출하지 않음
            return result                                                                                                                # 형식 오류를 API 요청 없이 UNAVAILABLE 결과로 반환

        try:                                                                                                                             # 네트워크·JSON 오류를 서비스 계약상 UNAVAILABLE 결과로 변환
            status, body = self.fetch(url, self.timeout)                                                                                 # 함수가 반환한 튜플을 HTTP 상태와 본문으로 분리

            if status != 200:                                                                                                            # 성공 응답 코드가 아니면 본문을 품목 데이터로 처리하지 않음
                result.error = f"HTTP{status}"                                                                                           # 실패 유형 이름만 보관해 예외 메시지를 결과로 노출하지 않음
                return result                                                                                                            # 비정상 응답 코드를 기록하고 품목 변환을 중단
            records = json.loads(body)                                                                                                   # HTTP 본문 텍스트를 Python 목록·사전 구조로 해석

            if not isinstance(records, list):                                                                                            # 예상한 최상위 목록 계약과 다르면 구조화 결과로 수용하지 않음
                result.error = "UnexpectedResponse"                                                                                      # 실패 유형 이름만 보관해 예외 메시지를 결과로 노출하지 않음
                return result                                                                                                            # 응답의 최상위 타입이 목록이 아니면 계약 불일치로 처리
            items = [item for record in records if (item := self.item_of(record)) is not None]                                           # Walrus 연산자로 변환 결과를 한 번 받아 유효한 세율 행만 남김
        except Exception as error:                                                                                                       # 시간 초과·연결·해석 오류를 모두 상태로 알린다 (메시지는 담지 않음)
            result.error = type(error).__name__                                                                                          # 실패 유형 이름만 보관해 예외 메시지를 결과로 노출하지 않음
            return result                                                                                                                # 예외 객체 전문 대신 예외 클래스 이름만 결과에 기록
        return self.select(result, code, items)                                                                                          # 정상 행 목록에서 정확 일치·하위 번호를 판정해 최종 상태 구성

                                                                                                                                         # ==============================================================
                                                                                                                                         # 원천 목록의 한 행에서 비어 있지 않은 세율 열과 품목 설명·각주를 추출
                                                                                                                                         # ==============================================================
    def item_of(self, record: dict) -> ExternalItem | None:
        """원천 한 줄을 ExternalItem 으로. 세율 열이 모두 비면 제목·구분 줄이므로 건너뛴다."""
        columns = [(KIND_GENERAL, "general"), (KIND_SPECIAL, "special"), (KIND_OTHER, "other")]                                          # API 열과 내부 세율 종류를 명시적으로 대응
        rates = []                                                                                                                       # 값이 존재하는 일반·특혜·기타 세율만 누적

        for kind, column in columns:                                                                                                     # 응답에서 읽을 세율 열을 정해진 순서로 검사
            raw = (record.get(column) or "").strip()                                                                                     # 누락 값은 빈 문자열로 보고 실제 세율 표현이 있는 열만 사용

            if raw:                                                                                                                      # 빈 세율 칸은 값이 없는 것으로 두고 실제 표현만 변환
                rates.append(ExternalRate(kind, column, raw, percent_of(raw),                                                            # 원문 세율은 보존하고 단순 숫자 변환값은 비교용으로 분리
                                          agreement_codes(raw) if kind == KIND_SPECIAL else []))                                         # 괄호 기호는 특혜 세율 열에서만 수집
        htsno = record.get("htsno") or ""                                                                                                # 누락 번호는 빈 값으로 정규화

        if not rates or not htsno:                                                                                                       # 표시 행에 필요한 세율 또는 HTS 번호가 없으면 제외
            return None                                                                                                                  # 세율 또는 품목번호가 없는 제목·구분용 행은 조회 결과에서 제외
        footnotes = record.get("footnotes") or []                                                                                        # 각주가 없거나 null이면 빈 목록으로 후속 변환
        return ExternalItem(code=re.sub(r"\D", "", htsno), display_code=htsno, description=plain_text(record.get("description") or ""),  # 검색 비교용 숫자 코드와 표시용 원문 번호를 함께 보존
                            units=[plain_text(unit) for unit in (record.get("units") or [])], rates=rates,
                            additional_duties=text_or_none(record.get("additionalDuties")),
                            effective_period=text_or_none(record.get("effectivePeriod")),
                            footnotes=[plain_text(note) for note in footnotes])

                                                                                                                                         # ==============================================================
                                                                                                                                         # 요청 번호와 일치한 품목을 우선하고 하위 품목만 있으면 개수에 맞춰 상태 설정
                                                                                                                                         # ==============================================================
    def select(self, result: ExternalLookup, code: str, items: list[ExternalItem]) -> ExternalLookup:
        """검색 결과 중 요청 코드와 정확히 같은 세번, 없으면 그 코드로 시작하는 하위 세번을 고른다."""
        exact = [item for item in items if item.code == code]                                                                            # 요청한 숫자 코드와 완전히 일치하는 품목을 먼저 분리
        below = [item for item in items if item.code.startswith(code) and item.code != code]                                             # 요청 코드를 접두어로 가진 별도 하위 번호를 선택

        if exact:                                                                                                                        # 요청 번호와 완전히 같은 결과가 있으면 최우선 사용
            result.status = OK                                                                                                           # 정확 일치가 있으면 하위 품목보다 우선하는 성공 상태
            result.match_kind = "EXACT"                                                                                                  # 요청 번호와 같은 결과임을 기록
            result.items = exact                                                                                                         # 정확히 일치한 품목만 결과로 사용
        elif below:                                                                                                                      # 정확 일치는 없고 요청 코드의 하위 번호가 발견된 경우
            result.match_kind = "DESCENDANTS"                                                                                            # 상위 코드에 대한 하위 결과임을 상태로 기록
            result.truncated = len(below) > MAX_ITEMS                                                                                    # 화면 상한 초과 여부를 결과에 보존
            result.items = below[:MAX_ITEMS]                                                                                             # 목록 앞에서 최대 건수까지만 표시용 결과에 담음
            result.status = OK if len(below) == 1 else AMBIGUOUS                                                                         # 하위 품목이 여럿이면 하나로 정하지 않는다
        else:
            result.status = NOT_FOUND                                                                                                    # 정확 일치와 하위 번호가 모두 없음을 구분해 표시
        return result                                                                                                                    # 조회 시각·출처·주의사항을 포함한 결과 객체 반환

                                                                                                                                         # ==============================================================
                                                                                                                                         # 추가관세·협정 특혜 및 원산지 등에 대한 확인 한계를 안내하는 목록 생성
                                                                                                                                         # ==============================================================
    def caveats(self, origin: str | None) -> list[str]:
        """이 조회만으로 확정할 수 없는 조건. 항상 붙인다."""
        notes = ["제99장 추가관세(additionalDuties 포함)와 예외 규정은 이 조회로 확인하지 않았습니다. 실제 적용 세율을 확정하지 않습니다.",                                        # 조회 범위의 한계를 항상 결과에 포함
                 "special 열의 괄호 기호는 협정·특혜 적용 대상 표시이며 원산지 요건 충족이 필요합니다 (General Note 확인)."]
        notes.append("원산지가 질문에서 확인되지 않아 special 세율의 적용 여부를 판단하지 않았습니다." if not origin                                                    # 원산지 미제공과 특혜 코드 적용 미해석 상황을 구분해 알림
                     else f"원산지 {origin} 와 special 기호의 대응은 확인하지 않았습니다.")
        return notes                                                                                                                     # 실제 조회로 확인하지 않은 조건을 호출자에게 반환
