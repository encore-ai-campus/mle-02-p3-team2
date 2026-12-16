"""데이터 사용 정책 Service: TCA_DATA_USAGE 의 판정을 읽어 "이 파일의 이 종류를 이 경로에 써도 되는가" 를 정합니다.

판정 규칙은 이 파일 한 곳에만 둡니다. Repository 는 여기서 받은 허용 원천 파일 ID 를 SQL 바인드로 넘겨
조회·검색 단계에서 거릅니다. 나라 이름이나 관세 영역 코드로 사용 여부를 정하지 않습니다.

    원천 파일·데이터 종류마다 USAGE_NO 가 가장 큰 판정을 먼저 고르고
      → 적재 검증(VERIFIED) → 사용 상태(USE / 조건을 구현한 CONDITIONAL) → 최신 이용 조건(TCA_SOURCE_TERMS)
    순서로 확인한다. 하나라도 확인되지 않으면 쓰지 않는다 (정책이 없는 것도 비사용).
"""

import re                                                           # 조건부 관세율의 적용 연도 형식 확인

# 데이터 종류 (공통코드 DATA_KIND)
TARIFF_RATE = "TARIFF_RATE"
HS_CODE = "HS_CODE"
CLSF_DECISION = "CLSF_DECISION"
RULE_DOC = "RULE_DOC"
# 공공데이터포털 15051179 의 제공 파일명 '관세청_품목번호별 관세율표_20260211' (2026-12-16 확인). 법적 시행일이 아니다.
KR_TARIFF_PUBLISHED_AS_OF = {"2026": "20260211"}

# 사용 경로 = TCA_SOURCE_TERMS 의 허용 컬럼
SQL_PATH = "sql_allowed"
RAG_PATH = "rag_allowed"
EMBEDDING_PATH = "embedding_allowed"
GRAPH_PATH = "graph_allowed"

# --------------------------------------------------------------
# region 조건부 사용 종류별 구현 현황
# 조건부 사용(CONDITIONAL) 중 조건을 프로그램에 구현한 종류. 여기에 없는 종류의 CONDITIONAL 은 노출하지 않는다.
#   TARIFF_RATE  평가 기준일의 연도에 해당하는 적용 연도 파일만 쓰고, 행의 유효기간은 SQL 이 거른다
#   HS_CODE      품명·분류 참고에만 쓰고 세율을 붙이지 않는다
#   RULE_DOC     개정 기준일을 함께 알린다
# 표준품명·전략물자·무역규제는 Simple 에 조회 기능이 없어 구현하지 않았다.
# endregion
# --------------------------------------------------------------
IMPLEMENTED_CONDITIONS = frozenset({TARIFF_RATE, HS_CODE, RULE_DOC})
APPLIED_YEAR = re.compile(r"\d{4}")

NO_DATA = "NO_DATA"                                                 # 적재된 자료가 없음 (정책 제한이 아님)
NOT_SECURED = "NOT_SECURED"                                         # 요청 연도의 자료를 아직 확보하지 못함
UNREGISTERED = "UNREGISTERED"
# 여러 파일이 서로 다른 이유로 막혔을 때 앞의 것을 알린다
REASON_PRIORITY = ("REVIEW", "NOT_USE", "TERMS", "NOT_VERIFIED", "CONDITION_NOT_IMPLEMENTED", UNREGISTERED)
REASON_TEXT = {"REVIEW": "이용 검토가 필요해 사용을 보류한 자료", "NOT_USE": "현재 지원 범위에서 제외한 자료",
               "TERMS": "원천 이용 조건상 이 방식으로 쓸 수 없는 자료", "NOT_VERIFIED": "적재 검증이 끝나지 않은 자료",
               "CONDITION_NOT_IMPLEMENTED": "조건부 사용 조건을 확인하는 기능이 없는 자료",
               UNREGISTERED: "데이터 사용 정책이 등록되지 않은 자료"}


# ==============================================================
# 요청 하나에서 쓰는 데이터 사용 정책 (읽은 뒤 바뀌지 않는다)
# ==============================================================
class DataUsagePolicy:

    # rows: trade_repository.select_usage_policy 의 결과 (판정 이력 전체 + 원천 파일 + 최신 이용 조건)
    def __init__(self, rows: list[dict]) -> None:
        latest: dict[tuple[str, str], dict] = {}

        for row in sorted(rows, key=lambda item: item["usage_no"]):
            latest[(row["source_artifact_id"], row["data_kind_cd"])] = row    # 상태를 보기 전에 최신 판정부터 고른다
        self.entries = latest
        # 판정이나 이용 조건이 하나라도 달라지면 값이 바뀐다. 검색 대상 캐시를 다시 만드는 기준.
        self.signature = tuple(tuple(sorted((key, str(value)) for key, value in latest[entry].items()))
                               for entry in sorted(latest))

    def block_reason(self, artifact_id: str, data_kind: str, *paths: str) -> str | None:
        """쓸 수 있으면 None, 아니면 막힌 이유 코드."""
        row = self.entries.get((artifact_id, data_kind))

        if row is None:
            return UNREGISTERED

        if row["data_usage_cd"] in ("NOT_USE", "REVIEW"):
            return row["data_usage_cd"]

        if row["load_state_cd"] != "VERIFIED":
            return "NOT_VERIFIED"

        if row["data_usage_cd"] == "CONDITIONAL":

            if data_kind not in IMPLEMENTED_CONDITIONS:
                return "CONDITION_NOT_IMPLEMENTED"

            # 조건부 관세율은 파일의 적용 연도를 알아야 조건을 확인할 수 있다
            if data_kind == TARIFF_RATE and not APPLIED_YEAR.fullmatch(row["release_key"] or ""):
                return "CONDITION_NOT_IMPLEMENTED"

        elif row["data_usage_cd"] != "USE":
            return "NOT_USE"                                        # 모르는 상태 값은 비사용

        if any(row.get(path) != 1 for path in paths):
            return "TERMS"
        return None

    def allowed(self, data_kind: str, *paths: str) -> list[str]:
        """이 종류를 주어진 경로에 모두 쓸 수 있는 원천 파일 ID."""
        return sorted(artifact for artifact, kind in self.entries
                      if kind == data_kind and self.block_reason(artifact, kind, *paths) is None)

    # ==============================================================
    # 관세율: 한 관세 영역에 적재된 파일들 중 평가 기준일에 쓸 파일
    # 반환: (허용 파일 ID, 막힌 이유 코드 또는 None, 보유한 적용 연도)
    # 조건부 파일은 기준일의 연도 이상인 가장 이른 적용 연도 하나만 골라 신규·기존 판본이 섞이지 않게 한다.
    # ==============================================================
    def tariff_sources(self, artifact_ids: list[str], as_of: str) -> tuple[list[str], str | None, list[str]]:

        if not artifact_ids:
            return [], NO_DATA, []
        reasons = {artifact: self.block_reason(artifact, TARIFF_RATE, SQL_PATH) for artifact in artifact_ids}
        usable = [artifact for artifact, reason in reasons.items() if reason is None]

        if not usable:
            return [], min(reasons.values(), key=REASON_PRIORITY.index), []
        conditional = {artifact: self.entries[(artifact, TARIFF_RATE)]["release_key"] for artifact in usable
                       if self.entries[(artifact, TARIFF_RATE)]["data_usage_cd"] == "CONDITIONAL"}
        chosen = [artifact for artifact in usable if artifact not in conditional]
        years = sorted({year for year in conditional.values() if year >= as_of[:4]})

        if years:
            chosen += [artifact for artifact, year in conditional.items() if year == years[0]]

        if not chosen:
            return [], NOT_SECURED, sorted(set(conditional.values()))
        return sorted(chosen), None, sorted(set(conditional.values()))

    # DB 에 원천 기준일이 없는 한국 관세율의 기준일. 2026 공개본만 확인했다.
    def korean_tariff_as_of(self, artifact: str) -> str | None:
        row = self.entries.get((artifact, TARIFF_RATE))
        return KR_TARIFF_PUBLISHED_AS_OF.get(row["release_key"]) if row else None

    # 근거 문서에 붙여야 하는 조건부 사용 고지
    def usage_notices(self, documents: list[dict]) -> list[str]:
        notices = []

        for document in documents:

            for artifact in document.get("source_artifact_ids", []):
                kind = {"tariff": TARIFF_RATE, "rule": RULE_DOC}.get(document["kind"])
                row = self.entries.get((artifact, kind))

                if row is None or row["data_usage_cd"] != "CONDITIONAL":
                    continue

                if kind == TARIFF_RATE:
                    notices.append(f"{document['territory_name']} 관세율은 {row['release_key']}년 적용 자료입니다. "
                                   "용도·원산지 등 거래별 적용 조건은 판정하지 않습니다.")
                elif (as_of := row["source_as_of"]) and len(as_of) == 8:
                    notices.append(f"해석 규정은 {as_of[:4]}-{as_of[4:6]}-{as_of[6:]} 개정 별표 기준입니다. "
                                   "이후 개정 여부를 확인해야 합니다.")
        return list(dict.fromkeys(notices))


def tariff_restriction(name: str, territory: str, reason: str, as_of: str, years: list[str]) -> dict:
    """관세율을 내지 못한 이유. 자료가 없는 것(NO_DATA)과 정책에 의한 제한을 구분한다."""

    if reason == NOT_SECURED:
        message = (f"{name}의 {as_of[:4]}년 관세율은 자료 미확보입니다 (보유: {', '.join(years)}년 적용분). "
                   "유효기간이 남은 일부 행이 있어도 전체 결과로 보여 주지 않습니다.")
    else:
        message = (f"{name}의 관세율은 지원하지 않는 자료입니다: {REASON_TEXT[reason]}입니다. "
                   "조회 결과가 없는 것이 아니라 서비스에서 사용하지 않습니다.")
    return {"territory": territory, "reason": reason, "message": message}
