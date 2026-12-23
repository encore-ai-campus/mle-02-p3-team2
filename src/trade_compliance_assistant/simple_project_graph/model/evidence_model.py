# 원본: simple_project_graph, sync_packages.py 로 복사
"""근거 문서 자료형: 검색·조회가 만드는 결정 사례, 해석 규정, 관세율 문서의 키 구조."""

from typing import Literal, NotRequired, TypedDict               # TypedDict 선언과 고정 문자열(Literal)


# ==============================================================
# 공식 출처 한 건
# Repository.source 가 원천 키로 조회해 문서마다 붙인다.
# ==============================================================
class SourceInfo(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    title: str                                                   # 출처 이름
    provider: str | None                                         # 제공 기관 이름. 없으면 None
    url: str | None                                              # 원문 URL. 문서별 URL 이 있으면 그 값
    notice: str | None                                           # 화면에 표시할 이용 조건 안내


# ==============================================================
# 고시 원문 표에서 품명 번호와 변경 후 HS 번호를 짝지은 한 줄
# 짝지음이 불확실하면 이 목록 전체가 비어 원문만 전달된다.
# ==============================================================
class NumberedGood(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    mark: str                                                    # 품명 번호 기호(① 등)
    item: str                                                    # 품명
    hs_code: str                                                 # 변경 후 HS 번호(예: 4202.92-2000)


# ==============================================================
# 품목분류 결정 사례의 구조화 값
# CaseDocument 의 decision 키에 들어가며 비교·검증이 읽는다.
# ==============================================================
class CaseDecision(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    entry_no: int                                                # 품목분류 변경고시 연번
    item_name: str                                               # 고시 품명
    status: str                                                  # 결정 상태 이름
    published_on: str                                            # 공표일 문자열. 없으면 빈 문자열
    decided_codes: list[str]                                     # 변경 후 HS 번호 원문 목록(자동 추출)
    goods: list[NumberedGood]                                    # 품명 번호와 변경 후 번호의 짝. 불확실하면 빈 목록
    decided_hs6: list[str]                                       # 변경 후 HS 6자리 목록
    review_state: str | None                                     # 검토 상태. 없으면 None
    ref_no: NotRequired[str | None]                              # 고시 문서 번호(TCA_CLSF_DCSN.DCSN_REF_NO). 없으면 None


# ==============================================================
# DB 에서 읽은 품목분류 결정 사례 근거 문서
# id 는 CASE:<연번> 이며 답변 인용과 그래프 근거 연결의 기준이다.
# ==============================================================
class CaseDocument(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    id: str                                                      # 근거 ID(CASE:연번)
    kind: Literal["case"]                                        # 문서 종류 구분값
    title: str                                                   # 화면에 표시하는 제목
    text: str                                                    # 답변·검증 모델에 전달하는 근거 본문
    locator: str | None                                          # 원천 파일 안의 위치
    source: SourceInfo                                           # 공식 출처
    decision: CaseDecision                                       # 구조화된 결정 값


# ==============================================================
# 관세율표 해석 규정(통칙·부·류의 주) 근거 문서
# id 는 RULE:<청크 번호> 이다.
# ==============================================================
class RuleDocument(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    id: str                                                      # 근거 ID(RULE:청크번호)
    kind: Literal["rule"]                                        # 문서 종류 구분값
    title: str                                                   # 화면에 표시하는 제목
    text: str                                                    # 근거 본문
    locator: str                                                 # 원천 안의 위치 범위
    source_artifact_ids: list[str]                               # 사용 정책 판정에 쓰는 원천 파일 ID
    source: SourceInfo                                           # 공식 출처


# ==============================================================
# 관세율 문서에 표시하는 세율 한 행
# TariffDocument 의 rates 에 담기며 화면 표와 검증이 읽는다.
# ==============================================================
class TariffRateLine(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    territory: str                                               # 관세 영역 코드
    hs6: str                                                     # HS 6자리
    national_code: str                                           # 국가 세번 원문
    national_name: str                                           # 국가 세번 품명
    rate_kind: str | None                                        # 협정 이름 또는 세율 구분 부호
    raw: str                                                     # 세율 원문 표현
    value: str                                                   # 원문을 해석한 세율 문장
    form: str | None                                             # 세율 형태 코드
    agreement: str | None                                        # 협정 이름
    rate_kind_name: str | None                                   # 세율 구분 이름
    validity: str                                                # 유효기간 상태(START_UNKNOWN 또는 CONFIRMED)
    valid_start: str | None                                      # 유효 시작일(YYYYMMDD)
    valid_end: str | None                                        # 유효 종료일(YYYYMMDD)
    source_as_of: str | None                                     # 원천 자료 기준일
    row: str                                                     # 원천 파일 이름과 행 번호


# ==============================================================
# 한 관세 영역·HS 6자리의 관세율 근거 문서
# DB 정형 조회값이며 id 는 TARIFF:<영역>:<HS6> 이다.
# ==============================================================
class TariffDocument(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    id: str                                                      # 근거 ID
    kind: Literal["tariff"]                                      # 문서 종류 구분값
    title: str                                                   # 화면에 표시하는 제목
    text: str                                                    # 답변·검증 모델에 전달하는 근거 본문
    locator: str                                                 # 원천 파일 시트와 시작 행
    source: SourceInfo                                           # 공식 출처
    territory_name: str                                          # 관세 영역 이름
    hs6: str                                                     # HS 6자리
    national_count: int                                          # 찾은 국가 세번 수
    shown_count: int                                             # 표시에 포함한 국가 세번 수
    basis: str                                                   # 관세율표 표기 기준 원문
    source_artifact_ids: list[str]                               # 사용 정책 판정에 쓰는 원천 파일 ID
    source_as_of: str | None                                     # 원천 자료 기준일(법적 시행일이 아님)
    start_unknown_count: int                                     # 유효 시작일을 확인하지 못한 행 수
    rates: list[TariffRateLine]                                  # 표시할 세율 행
    hidden_rates: NotRequired[list[TariffRateLine]]              # 한국: 표시 번호 수 제한 밖의 세율 행 (카드·번호 고르기에서만 씀)


RagDocument = CaseDocument | RuleDocument                        # 검색 Agent 가 모은 근거(결정 사례 또는 해석 규정)
EvidenceDocument = CaseDocument | RuleDocument | TariffDocument  # 답변 근거로 쓰는 모든 문서. kind 값으로 구분한다
