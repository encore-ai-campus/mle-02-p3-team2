"""외부 공식 관세율 조회의 결과 모델입니다. 국가(Provider)와 무관한 공통 형태이며 원천 표현식을 그대로 보존합니다."""

from dataclasses import asdict, dataclass, field

# 조회 상태
OK = "OK"                                                                   # 요청한 HS 코드의 세율을 찾았다
NOT_FOUND = "NOT_FOUND"                                                     # 공식 서비스에 해당 코드가 없다
AMBIGUOUS = "AMBIGUOUS"                                                     # 코드가 짧아 하위 품목이 여럿이다 (하나로 정하지 않는다)
AS_OF_UNSUPPORTED = "AS_OF_UNSUPPORTED"                                     # 과거 기준일을 이 서비스가 지원하지 않는다 (호출하지 않음)
UNAVAILABLE = "UNAVAILABLE"                                                 # 시간 초과·오류·해석 실패
RATE_LIMITED = "RATE_LIMITED"                                               # 프로그램의 호출 제한에 걸려 호출하지 않았다

# 원천 세율 분류. 기존 Oracle 의 MFN·FTA·BASE 와 1:1 로 대응시키지 않고 원천 이름 그대로 둔다
KIND_GENERAL = "GENERAL"                                                    # 원천 general 열
KIND_SPECIAL = "SPECIAL"                                                    # 원천 special 열 (협정·특혜 기호가 붙는다)
KIND_OTHER = "OTHER"                                                        # 원천 other 열 (미국 HTS 의 Column 2)

# Oracle 비교 판정
CONSISTENT = "CONSISTENT"
DIFFERENT = "DIFFERENT"
ORACLE_ONLY = "ORACLE_ONLY"
EXTERNAL_ONLY = "EXTERNAL_ONLY"
NOT_COMPARABLE = "NOT_COMPARABLE"                                           # 한쪽이 단순 종가율이 아니어서 숫자로 비교할 수 없다


# ==============================================================
# 외부 세율 한 줄
# 원천 열 이름과 원문을 보존한다. percent 는 "Free", "5%" 처럼 단순 종가율일 때만 채운다.
# ==============================================================
@dataclass
class ExternalRate:
    kind: str                                                               # GENERAL, SPECIAL, OTHER
    source_column: str                                                      # 원천 열 이름 (general, special, other)
    raw: str                                                                # 원천 세율 표현식 (원문 그대로)
    percent: float | None = None                                            # 단순 종가율이면 숫자, 아니면 None
    agreement_codes: list[str] = field(default_factory=list)               # special 원문 괄호 안의 협정·특혜 기호 (해석하지 않음)


# ==============================================================
# 외부 세번 한 건 (예: 미국 HTS 10자리 한 줄)
# ==============================================================
@dataclass
class ExternalItem:
    code: str                                                               # 숫자만 (점 제거)
    display_code: str                                                       # 원천 표기 (예: 8518.30.10.00)
    description: str
    units: list[str] = field(default_factory=list)
    rates: list[ExternalRate] = field(default_factory=list)
    additional_duties: str | None = None                                    # 원천 additionalDuties 원문
    effective_period: str | None = None                                     # 원천 effectivePeriod 원문 (없으면 None, 만들어 넣지 않음)
    footnotes: list[str] = field(default_factory=list)


# ==============================================================
# 외부 조회 결과
# source 에는 제공 기관·URL·조회 시각·판본을 담는다. edition 은 원천이 알려 줄 때만 채운다.
# ==============================================================
@dataclass
class ExternalLookup:
    provider: str                                                           # 예: USITC HTS
    territory: str                                                          # Oracle 관세 영역 코드 (예: USA)
    query_code: str                                                         # 조회한 HS 코드 (숫자)
    status: str
    items: list[ExternalItem] = field(default_factory=list)
    match_kind: str | None = None                                           # EXACT 또는 DESCENDANTS
    truncated: bool = False                                                 # 하위 품목이 많아 일부만 담았다
    source_url: str | None = None
    retrieved_at: str | None = None                                         # 조회 시각 (KST ISO)
    edition: str | None = None                                              # 원천 판본 (알 수 없으면 None)
    license_note: str = ""
    caveats: list[str] = field(default_factory=list)                        # 확정하지 못한 조건 (추가관세·원산지 등)
    error: str | None = None                                                # 오류 종류 이름만 (메시지·URL 의 비밀값은 담지 않는다)

    def to_dict(self) -> dict:
        return asdict(self)
