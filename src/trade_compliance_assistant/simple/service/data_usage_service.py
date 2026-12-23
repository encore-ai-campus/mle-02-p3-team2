"""데이터 사용 정책 Service: TCA_DATA_USAGE 의 판정을 읽어 "이 파일의 이 종류를 이 경로에 써도 되는가" 를 정합니다.

판정 규칙은 이 파일 한 곳에만 둡니다. Repository 는 여기서 받은 허용 원천 파일 ID 를 SQL 바인드로 넘겨
조회·검색 단계에서 거릅니다. 나라 이름이나 관세 영역 코드로 사용 여부를 정하지 않습니다.

    원천 파일·데이터 종류마다 USAGE_NO 가 가장 큰 판정을 먼저 고르고
      → 적재 검증(VERIFIED) → 사용 상태(USE / 조건을 구현한 CONDITIONAL) → 최신 이용 조건(TCA_SOURCE_TERMS)
    순서로 확인한다. 하나라도 확인되지 않으면 쓰지 않는다 (정책이 없는 것도 비사용).
"""

import re                                                                                                      # 조건부 관세율의 적용 연도 형식 확인
from ..model.agent_state_model import DataRestriction                                                          # 데이터 사용 제한 자료형
from ..model.evidence_model import EvidenceDocument                                                            # 근거 문서 자료형

# 데이터 종류 (공통코드 DATA_KIND)
TARIFF_RATE = "TARIFF_RATE"                                                                                    # 데이터 사용 정책에서 관세율 자료를 식별하는 공통 코드
HS_CODE = "HS_CODE"                                                                                            # HS 품명 자료의 정책 판정을 찾는 공통 코드
CLSF_DECISION = "CLSF_DECISION"                                                                                # 품목분류 결정 사례 원천을 식별하는 코드
RULE_DOC = "RULE_DOC"                                                                                          # 해석 규정 원천을 식별하는 코드
# 공공데이터포털 15051179 의 제공 파일명 '관세청_품목번호별 관세율표_20260211' (2026-12-16 확인). 법적 시행일이 아니다.
KR_TARIFF_PUBLISHED_AS_OF = {"2026": "20260211"}                                                               # 제공 파일명에서 확인한 공개본 날짜로 실제 법적 시행일과는 구별

# 사용 경로 = TCA_SOURCE_TERMS 의 허용 컬럼
SQL_PATH = "sql_allowed"                                                                                       # 정형 SQL 조회에 허용되었는지 확인하는 정책 필드 이름
RAG_PATH = "rag_allowed"                                                                                       # 검색 근거로 사용할 수 있는지 확인하는 정책 필드 이름
EMBEDDING_PATH = "embedding_allowed"                                                                           # 임베딩 생성·사용이 허용되었는지 확인하는 정책 필드 이름

# --------------------------------------------------------------
# 조건부 사용(CONDITIONAL) 중 조건을 프로그램에 구현한 종류. 여기에 없는 종류의 CONDITIONAL 은 노출하지 않는다.
#   TARIFF_RATE  평가 기준일의 연도에 해당하는 적용 연도 파일만 쓰고, 행의 유효기간은 SQL 이 거른다
#   HS_CODE      품명·분류 참고에만 쓰고 세율을 붙이지 않는다
# region 해석 규정과 미구현 종류
#   RULE_DOC     개정 기준일을 함께 알린다
# 표준품명·전략물자·무역규제는 Simple 에 조회 기능이 없어 구현하지 않았다.
# endregion
# --------------------------------------------------------------
IMPLEMENTED_CONDITIONS = frozenset({TARIFF_RATE, HS_CODE, RULE_DOC})                                           # 조건 판정 코드가 구현된 데이터 종류만 모은 변경 불가 집합
APPLIED_YEAR = re.compile(r"\d{4}")                                                                            # 관세율 적용 연도 값이 4자리 숫자인지 검사

NO_DATA = "NO_DATA"                                                                                            # 적재된 자료가 없음 (정책 제한이 아님)
NOT_SECURED = "NOT_SECURED"                                                                                    # 요청 연도의 자료를 아직 확보하지 못함
KOREA_ONLY_NOTICE = "이 서비스는 한국 수입 세율만 다뤄요. 수출 물품은 HS 6자리까지만 참고해 주세요."                                          # 수출·다른 나라 세율 질문의 공통 안내
UNREGISTERED = "UNREGISTERED"                                                                                  # 판정 행 자체가 없는 원천의 차단 사유 코드
# 여러 파일이 서로 다른 이유로 막혔을 때 앞의 것을 알린다
REASON_PRIORITY = ("REVIEW", "NOT_USE", "TERMS", "NOT_VERIFIED", "CONDITION_NOT_IMPLEMENTED", UNREGISTERED)    # 여러 차단 사유 중 사용자에게 우선 표시할 순서
REASON_TEXT = {"REVIEW": "이용 검토가 필요해 사용을 보류한 자료", "NOT_USE": "현재 지원 범위에서 제외한 자료",
               "TERMS": "원천 이용 조건상 이 방식으로 쓸 수 없는 자료", "NOT_VERIFIED": "적재 검증이 끝나지 않은 자료",
               "CONDITION_NOT_IMPLEMENTED": "조건부 사용 조건을 확인하는 기능이 없는 자료",
               UNREGISTERED: "데이터 사용 정책이 등록되지 않은 자료"}                                                          # 차단 코드별 사람이 읽을 수 있는 안내문 매핑


# ==============================================================
# 요청 하나에서 쓰는 데이터 사용 정책 (읽은 뒤 바뀌지 않는다)
# ==============================================================
class DataUsagePolicy:

                                                                                                               # ==============================================================
                                                                                                               # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
                                                                                                               # ==============================================================
    entries: dict[tuple[str, str], dict]                                                                       # 원천 ID와 자료 종류별 최신 판정 및 약관 플래그
    signature: tuple[tuple[tuple[str, str], ...], ...]                                                         # 검색 캐시 키와 응답 직전 정책 재확인에 쓰는 비교값

                                                                                                               # rows: trade_repository.select_usage_policy 의 결과 (판정 이력 전체 + 원천 파일 + 최신 이용 조건)

                                                                                                               # ==============================================================
                                                                                                               # Oracle 조회 행을 원천·종류별 최신 판정 및 캐시 비교용 서명으로 바꿈
                                                                                                               # ==============================================================
    def __init__(self, rows: list[dict]) -> None:
        latest: dict[tuple[str, str], dict] = {}                                                               # 원천 파일과 데이터 종류를 튜플 키로 쓴 대표 판정 표

        for row in sorted(rows, key=lambda item: item["usage_no"]):                                            # 오름차순으로 처리하므로 동일 키에 마지막으로 저장한 판정이 최신
            latest[(row["source_artifact_id"], row["data_kind_cd"])] = row                                     # 상태를 보기 전에 최신 판정부터 고른다
        self.entries = latest                                                                                  # 요청 안에서 조회·검색 경로를 검사할 판정 스냅샷
                                                                                                               # 판정이나 이용 조건이 하나라도 달라지면 값이 바뀐다. 검색 대상 캐시를 다시 만드는 기준.

                                                                                                               # --------------------------------------------------------------
                                                                                                               # 최신 판정의 키와 값을 정렬해 조회 결과 순서가 달라도 같은 비교값을 생성
                                                                                                               # Corpus 캐시의 키 일부로 쓰고 응답을 반환할 때 최신 정책과도 대조한다.
                                                                                                               # --------------------------------------------------------------
        self.signature = tuple(tuple(sorted((key, str(value)) for key, value in latest[entry].items()))
                               for entry in sorted(latest))

                                                                                                               # ==============================================================
                                                                                                               # 원천과 데이터 종류가 요청된 모든 경로에 사용 가능한지 판정
                                                                                                               # 입력은 원천 ID, 데이터 종류, SQL·RAG·임베딩 같은 이용 경로다.
                                                                                                               # 반환값 None은 허용이며 문자열은 등록·검증·조건·이용 약관 중 막힌 이유다.
                                                                                                               # region 원천과 데이터 종류가 요청된 모든 경로에 사용 가능한지 판정
                                                                                                               # *paths는 여러 경로를 튜플로 받는다. 하나라도 허용 플래그가 1이 아니면 TERMS를 반환한다.
                                                                                                               # endregion
                                                                                                               # ==============================================================
    def block_reason(self, artifact_id: str, data_kind: str, *paths: str) -> str | None:
        """쓸 수 있으면 None, 아니면 막힌 이유 코드."""
        row = self.entries.get((artifact_id, data_kind))                                                       # 최신 판정 하나만 찾고 없으면 None으로 구분

        if row is None:                                                                                        # 정책이 등록되지 않은 원천을 허용하지 않음
            return UNREGISTERED                                                                                # 차단 사유를 호출자에게 전달해 안전한 기본 거부를 적용

        if row["data_usage_cd"] in ("NOT_USE", "REVIEW"):                                                      # 검토 중이거나 사용 금지로 등록된 상태를 즉시 차단
            return row["data_usage_cd"]                                                                        # 세부 사유를 추가 판정하기 전에 정책상 차단 코드 반환

        if row["load_state_cd"] != "VERIFIED":                                                                 # 적재 검증이 끝나지 않은 원천은 사용 경로와 무관하게 제외
            return "NOT_VERIFIED"                                                                              # 미검증 데이터를 검색·답변 경로로 전달하지 않음

        if row["data_usage_cd"] == "CONDITIONAL":                                                              # 코드에 구현된 조건부 규칙만 별도로 검사

            if data_kind not in IMPLEMENTED_CONDITIONS:                                                        # 구현 목록에 없는 조건은 안전하게 사용 불가 처리
                return "CONDITION_NOT_IMPLEMENTED"                                                             # 확인 로직이 없는 조건부 원천을 허용하지 않음

                                                                                                               # 조건부 관세율은 파일의 적용 연도를 알아야 조건을 확인할 수 있다
            if data_kind == TARIFF_RATE and not APPLIED_YEAR.fullmatch(row["release_key"] or ""):              # 조건부 세율의 적용 연도가 네 자리 숫자인지 확인
                return "CONDITION_NOT_IMPLEMENTED"                                                             # 연도를 판별할 수 없으면 조건 충족 여부를 추측하지 않음

        elif row["data_usage_cd"] != "USE":                                                                    # 조건부가 아닌 상태도 명시적 USE만 허용
            return "NOT_USE"                                                                                   # 모르는 상태 값은 비사용

        if any(row.get(path) != 1 for path in paths):                                                          # 경로 하나라도 명시적으로 허용되지 않으면 조건을 충족하지 못함
            return "TERMS"                                                                                     # SQL·RAG 등 요청 경로가 약관 허용을 받지 못했음을 구분
        return None                                                                                            # 모든 판정을 통과했음을 호출자가 None으로 확인

                                                                                                               # ==============================================================
                                                                                                               # 주어진 데이터 종류와 모든 이용 경로를 만족하는 원천 ID를 정렬해 반환
                                                                                                               # ==============================================================
    def allowed(self, data_kind: str, *paths: str) -> list[str]:
        """이 종류를 주어진 경로에 모두 쓸 수 있는 원천 파일 ID."""
        return sorted(artifact for artifact, kind in self.entries
                      if kind == data_kind and self.block_reason(artifact, kind, *paths) is None)              # 자료 종류와 모든 경로 허용을 통과한 원천 ID를 정렬해 반환

                                                                                                               # ==============================================================
                                                                                                               # 관세율: 한 관세 영역에 적재된 파일들 중 평가 기준일에 쓸 파일
                                                                                                               # 반환: (허용 파일 ID, 막힌 이유 코드 또는 None, 보유한 적용 연도)
                                                                                                               # 조건부 파일은 기준일의 연도 이상인 가장 이른 적용 연도 하나만 골라 신규·기존 판본이 섞이지 않게 한다.
                                                                                                               # ==============================================================
    def tariff_sources(self, artifact_ids: list[str], as_of: str) -> tuple[list[str], str | None, list[str]]:

        if not artifact_ids:                                                                                   # 관세 영역에 연결된 원천 파일 자체가 없는 상태
            return [], NO_DATA, []                                                                             # 정책 제한이 아니라 원천 파일이 없다는 결과로 구분
        reasons = {artifact: self.block_reason(artifact, TARIFF_RATE, SQL_PATH) for artifact in artifact_ids}  # 원천마다 SQL 이용 가능 여부를 기록한 dict
        usable = [artifact for artifact, reason in reasons.items() if reason is None]                          # 차단 사유가 None인 원천만 다음 연도 조건으로 전달

        if not usable:                                                                                         # 등록된 모든 관세 원천이 하나 이상의 정책 검사에서 차단됨
            return [], min(reasons.values(), key=REASON_PRIORITY.index), []                                    # 우선순위 표의 첫 차단 사유를 관세 영역의 대표 사유로 반환
        conditional = {artifact: self.entries[(artifact, TARIFF_RATE)]["release_key"] for artifact in usable   # 허용된 원천 가운데 조건부 자료의 적용 연도만 별도 수집
                       if self.entries[(artifact, TARIFF_RATE)]["data_usage_cd"] == "CONDITIONAL"}
        chosen = [artifact for artifact in usable if artifact not in conditional]                              # 조건이 없는 일반 사용 자료는 우선 결과에 포함
        years = sorted({year for year in conditional.values() if year >= as_of[:4]})                           # 요청 연도보다 오래된 조건부 판본을 제외하고 적용 연도를 정렬

        if years:                                                                                              # 기준 연도 이상에서 가장 이른 조건부 판본이 있을 때
            chosen += [artifact for artifact, year in conditional.items() if year == years[0]]                 # 가장 이른 유효 적용 연도의 파일만 추가해 판본 혼합 방지

        if not chosen:                                                                                         # 요청 기준일에 쓸 수 있는 일반·조건부 파일이 하나도 없음
            return [], NOT_SECURED, sorted(set(conditional.values()))                                          # 정책상 보유했지만 기준일 조건을 만족한 파일은 없음을 전달
        return sorted(chosen), None, sorted(set(conditional.values()))                                         # 허용 파일과 확인한 조건부 적용 연도 목록 반환

                                                                                                               # DB 에 원천 기준일이 없는 한국 관세율의 기준일. 2026 공개본만 확인했다.

                                                                                                               # ==============================================================
                                                                                                               # 정책 행의 적용 연도로 확인된 공개본 기준일을 찾아 보조 표시
                                                                                                               # ==============================================================
    def korean_tariff_as_of(self, artifact: str) -> str | None:
        row = self.entries.get((artifact, TARIFF_RATE))                                                        # 해당 파일의 관세율 정책에서 적용 연도를 찾음
        return KR_TARIFF_PUBLISHED_AS_OF.get(row["release_key"]) if row else None                              # 확인된 연도 매핑만 반환하고 다른 판본 날짜를 임의 생성하지 않음

                                                                                                               # 근거 문서에 붙여야 하는 조건부 사용 고지

                                                                                                               # ==============================================================
                                                                                                               # 답변 근거에 실제로 연결된 조건부 원천의 안내를 만들고 중복 제거
                                                                                                               # ==============================================================
    def usage_notices(self, documents: list[EvidenceDocument]) -> list[str]:
        notices: list[str] = []                                                                                # 근거에 실제 연결된 조건부 사용 고지만 모음

        for document in documents:                                                                             # 답변에 채택된 근거 문서만 대상으로 정책 고지를 탐색

            for artifact in document.get("source_artifact_ids", []):                                           # 한 문서가 연결하는 원천 파일 ID를 각각 확인
                kind = {"tariff": TARIFF_RATE, "rule": RULE_DOC}.get(document["kind"])                         # 검색 결과 문서 종류를 정책 테이블 데이터 종류로 변환
                row = self.entries.get((artifact, kind))                                                       # 문서 종류와 원천 ID를 함께 사용해 정책을 조회

                if row is None or row["data_usage_cd"] != "CONDITIONAL":                                       # 정책 행이 없거나 조건부가 아니면 별도 고지 대상이 아님
                    continue                                                                                   # 다음 원천 ID로 이동

                if kind == TARIFF_RATE:                                                                        # 세율 자료의 적용 연도와 판단 범위를 고지
                    notices.append(f"{document['territory_name']} 관세율은 {row['release_key']}년 적용 자료입니다. "
                                   "용도·원산지 등 거래별 적용 조건은 판정하지 않습니다.")                                           # 조건부 관세 자료의 적용 연도와 미판정 거래 조건을 함께 알림
                elif (as_of := row["source_as_of"]) and len(as_of) == 8:                                       # 원천 기준일을 walrus로 보관하고 YYYYMMDD 형식일 때 규정 개정일 표시
                    notices.append(f"해석 규정은 {as_of[:4]}-{as_of[4:6]}-{as_of[6:]} 개정 별표 기준입니다. "
                                   "이후 개정 여부를 확인해야 합니다.")                                                      # 원천 기준일 이후 개정 여부를 확인하라는 조건부 이용 안내
        return list(dict.fromkeys(notices))                                                                    # dict 키의 삽입 순서를 활용해 동일 안내를 한 번만 반환


# ==============================================================
# 한국이 아닌 나라의 세율을 물었을 때의 안내. 나라 이름을 모르면 공통 안내 두 문장만 (화면·누락 안내·사용 제한이 함께 씀)
# ==============================================================
def foreign_rate_notice(names: list[str]) -> str:
    return f"{', '.join(names)} 세율은 다루지 않아요. {KOREA_ONLY_NOTICE}" if names else KOREA_ONLY_NOTICE


# ==============================================================
# 평가 연도 미확보와 정책상 사용 제한을 구분한 관세 영역별 결과를 구성
# ==============================================================
def tariff_restriction(name: str, territory: str, reason: str, as_of: str, years: list[str]) -> DataRestriction:
    """관세율을 내지 못한 이유. 자료가 없는 것(NO_DATA)과 정책에 의한 제한을 구분한다."""

    if territory != "KOR":                                                                                     # 한국 수입 관세율만 다룸 (연도·사유와 관계없이 같은 안내)
        message = foreign_rate_notice([name])
    elif reason == NOT_SECURED:                                                                                # 기준 연도에 맞는 자료가 확보되지 않은 상황을 별도 안내
        message = (f"{name}의 {as_of[:4]}년 관세율은 자료 미확보입니다 (보유: {', '.join(years)}년 적용분). "
                   "유효기간이 남은 일부 행이 있어도 전체 결과로 보여 주지 않습니다.")                                                    # 기준 연도 자료 전체가 없다는 점과 부분 행을 섞지 않는 이유를 함께 설명
    else:                                                                                                      # 그 밖의 사유는 사용 정책상 제한으로 설명
        message = (f"{name}의 관세율은 지원하지 않는 자료입니다: {REASON_TEXT[reason]}입니다. "
                   "조회 결과가 없는 것이 아니라 서비스에서 사용하지 않습니다.")                                                        # 정책 차단과 단순 검색 결과 없음이 다름을 구분
    return {"territory": territory, "reason": reason, "message": message}                                      # 화면이 영역·사유 코드·안내문을 같은 구조로 처리하게 반환
