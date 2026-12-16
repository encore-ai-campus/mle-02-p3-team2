"""Oracle(TCA_ 테이블)에서 청크·결정 사례·품명·관세율을 읽는 Repository. SQL 은 trade_repository.sql 에 있습니다.

테이블·컬럼 이름과 값의 해석은 이 파일에만 둔다.
근거 문서 모양: {"id", "kind", "title", "text", "locator", "source": {"title", "provider", "url", "notice"}}
  id 예: CASE:193 · RULE:42 · TARIFF:VNM:330499
"""

import json                                                             # 목록 바인드를 JSON 배열 문자열로 전달
import re                                                               # 고시 원문의 ①·② 품목과 번호 대응 읽기
from array import array                                                 # Oracle VECTOR 바인드
from datetime import datetime, time, timedelta, timezone                # Oracle DATE 를 날짜로 변환, 한국 시간 기준 당일
from decimal import Decimal                                             # 세율 숫자의 정확한 표기
from functools import cached_property                                   # 요청 안에서 한 번만 읽는 기준 정보
from pathlib import Path                                                # SQL Mapper 폴더 위치

from common.oracle_db_session import OracleDbSession                    # SQL 실행·SQL 로그를 맡는 Common 세션
from common.query_log_config import attach_query_log_handlers, load_project_environment
from common.query_logger import QueryLogger                             # 비밀번호·키 바인드 마스킹 기본 목록

from .config import (CASE_TEXT_LIMIT, DB_SCHEMA, DENIED_DB_USERS, MAX_RATE_ROWS, MAX_TARIFF_LINES,
                     SQL_LOG_PATH)
from .data_usage_service import (CLSF_DECISION, EMBEDDING_PATH, HS_CODE, RAG_PATH, RULE_DOC, SQL_PATH,
                                 DataUsagePolicy)                        # 데이터 사용 정책 판정

STATUS_NAMES = {"ACTIVE": "유효", "REPLACED": "삭제 후 재변경", "DELETED": "삭제"}
MATCH_NAMES = {"EXACT": "현행 HSK 에 있음", "HS6_ONLY": "현행 HSK 에는 6자리만 있음", "NOT_FOUND": "현행 HSK 에 없음",
               "UNCHECKED": "확인 안 함"}
START_UNKNOWN = "START_UNKNOWN"                                         # 유효 시작일이 원천에 없는 세율 (현재 적용 여부를 단정하지 않는다)
OPEN_END_DATE = "99991231"                                              # 종료일 미확정


def create_session(mapper_root: Path, **options) -> OracleDbSession:
    """읽기 전용 Oracle 세션. ADMIN 계정은 거부하고 실제 접속 계정을 확인한다."""
    load_project_environment()
    settings = {"mapper_root": mapper_root, "camel_case_keys": False, "sql_log_mode": "replay",
                "sensitive_log_keys": QueryLogger.DEFAULT_SENSITIVE_KEYS, "read_only": True,
                "denied_users": DENIED_DB_USERS, "verify_session_user": True,
                "max_string_size": "EXTENDED"}                          # SQL 로그의 긴 문자열 표기 기준
    return OracleDbSession(**{**settings, **options})


def python_value(value):
    """Oracle 드라이버의 값을 다루기 쉬운 형으로: 소수는 Decimal, 시각 없는 DATE 는 date."""

    if isinstance(value, float):
        return Decimal(repr(value))

    if isinstance(value, datetime) and value.tzinfo is None and value.time() == time.min:
        return value.date()
    return value


def number(value) -> str:
    """Decimal('8.0000') -> '8', Decimal('6.5000') -> '6.5'."""
    text = f"{Decimal(str(value)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def id_list(ids: list[str]) -> str:
    """허용 원천 파일 ID 바인드. 비어 있으면 어떤 행도 일치하지 않는다."""
    return json.dumps(list(ids))


def one_line(text: str | None) -> str:
    return " ".join((text or "").split())


# ==============================================================
# 세율 한 행의 표시
# 원문을 항상 보여 주고, DB 에 구성 요소(숫자)가 없으면 없다고 적는다. 숫자가 없는 것은 0% 가 아니다.
# ==============================================================
def component_text(part: dict) -> str:

    if part["component_kind"] == "AD_VALOREM":
        return f"종가 {number(part['rate_percent'])}%"

    if part["unit_amount"] is not None:
        unit = f" {part['currency_code']}/{part['quantity_unit']}" if part["currency_code"] else " (통화·단위 원천에 없음)"
        return f"종량 {number(part['unit_amount'])}{unit}"
    return "기타 구성"


def rate_value(rate: dict) -> str:
    parts = [component_text(part) for part in rate["components"]]

    if not parts:
        return "숫자 해석 없음 (무관세라는 뜻이 아님, 원문 확인)"
    joiner = {"SUM": " + ", "HIGHER_OF": " 와 비교해 큰 쪽 ", "LOWER_OF": " 와 비교해 작은 쪽 "}.get(rate["combine_rule_code"], " / ")
    value = joiner.join(parts)

    if rate["combine_rule_code"] in ("CONDITIONAL", "UNVERIFIED"):
        value += " (적용 조건·결합 방식 확인 필요)"
    return value


def date_text(value: str | None) -> str:
    """YYYYMMDD 를 YYYY-MM-DD 로. 값이 없으면 "확인되지 않음"."""
    return f"{value[:4]}-{value[4:6]}-{value[6:]}" if value and len(value) == 8 else "확인되지 않음"


def today_text() -> str:
    """조회 당일(한국 시간)의 YYYYMMDD. 사용자가 기준일을 말하지 않았을 때 세율의 유효기간을 평가하는 날짜다."""
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")


def validity_text(rate: dict) -> str:
    """세율 유효기간 표시 (원천 자료 기준일과 다른 의미). 양쪽 경계를 포함하며 종료일 99991231 은 종료일 미확정이다."""

    if rate["validity_status"] == START_UNKNOWN:
        return "유효 시작일 확인되지 않음"
    end = rate["valid_end_date"]
    return f"유효 {date_text(rate['valid_start_date'])} ~ " + ("종료일 미확정" if not end or end == OPEN_END_DATE else date_text(end))


def format_rate(rate: dict, mark_validity: bool = False) -> str:
    kind = rate["rate_kind_code"]
    kind_name = f" {rate['rate_kind_name']}" if rate["rate_kind_name"] else ""

    if rate["territory"] == "KOR":
        usage = f", 용도 부호 {rate['usage_code']}" + (f" {rate['usage_name']}" if rate["usage_name"] else "") if rate["usage_code"] else ""
        name = f"세율 구분 부호 {kind}{kind_name}{usage}"
    elif rate["agreement_label"]:
        origin = rate["origin_country_code"] or "원산지 구분 없는 열"
        name = f"{rate['agreement_label']} 협정 세율 (원산지 {origin})"
    else:
        name = rate["rate_kind_name"] or kind
    # 유효기간은 확인된 세율과 아닌 세율이 섞였을 때만 확인된 쪽에 적는다. 미확인 안내는 답변마다 한 번만 하므로 행마다 반복하지 않는다.
    note = f" [{validity_text(rate)}]" if mark_validity and rate["validity_status"] != START_UNKNOWN else ""
    return f'  · {name}: 원문 "{one_line(rate["rate_expression"])[:200]}" → {rate_value(rate)}{note}'


def rate_priority(rate: dict) -> tuple:
    """기본·MFN 세율과 한국 관련 협정을 앞에 둔다."""
    first = ("MFN", "BASE", "A", "C")
    kind = rate["rate_kind_code"] or ""
    return (first.index(kind) if kind in first else len(first), rate["agreement_label"] or "", kind)


# ==============================================================
# 고시 원문의 번호로 품목과 "변경후" HS 번호를 짝짓는다. 조금이라도 불명확하면 빈 목록 (원문만 전달)
# ==============================================================
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
MARK = f"[{CIRCLED}]"
CODE_BLOCK = re.compile(r"변\s*경\s*후\s*HS\s*품목\s*번호\s*:(.*?)(?=ㅇ|\(시행일\)|\(적용일\)|$)", re.S)
CODE_ENTRY = re.compile(rf"\s*({MARK})(?:\s*[~～〜\-]\s*({MARK}))?\s*(?:([^①-⑳:]{{1,40}}?)\s*:)?\s*"
                        r"제\s*(\d{4}\.\d{2}-\d{4})\s*호\s*[,、]?")
REFERENCE_LINE = re.compile(r"^(?:[가-힣]+\d*(?:과|실|원|센터)|감정|분석)\S*-\d+호?")    # 종전공문 번호 줄
DATE_LINE = re.compile(r"^\(?\d{4}\.")


def table_names(body: str) -> list[str]:
    """"번호 / 품명 / 종전공문" 표의 품명을 1번부터. 행 구조를 끝까지 읽지 못하면 빈 목록."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    header = next((i for i, line in enumerate(lines) if line.replace(" ", "") == "종전공문"), None)

    if header is None:
        return []
    names: list[str] = []
    position = header + 1

    while position < len(lines) and lines[position] == str(len(names) + 1):
        end = next((i for i in range(position + 1, len(lines))
                    if REFERENCE_LINE.match(lines[i].replace(" ", ""))), None)
        name = " ".join(lines[position + 1:end]) if end else ""

        if not name or re.search(MARK, name):                          # 행 안에 또 ①이 있으면 어느 번호인지 모른다
            return []
        names.append(name)
        position = end + 1

        while position < len(lines) and DATE_LINE.match(lines[position].replace(" ", "")):
            position += 1
    return [] if str(len(names) + 1) in lines[position:] else names


def numbered_goods(body: str, decided_codes: list[str]) -> list[dict]:
    """[{"mark": "①", "item": 품명, "hs_code": "4202.92-2000"}]."""
    blocks = CODE_BLOCK.findall(body)

    if len(blocks) != 1:
        return []
    codes: dict[int, str] = {}
    labels: dict[int, str] = {}
    rest = blocks[0].strip()

    while rest:
        entry = CODE_ENTRY.match(rest)

        if not entry:                                                  # 번호·코드 말고 다른 말이 섞여 있다
            return []
        first, last, label, code = entry.groups()

        for index in range(CIRCLED.index(first), CIRCLED.index(last or first) + 1):
            if index in codes:
                return []
            codes[index], labels[index] = code, (label or "").strip()
        rest = rest[entry.end():].strip()

    if len(codes) < 2 or sorted(codes) != list(range(len(codes))) or set(codes.values()) != set(decided_codes):
        return []
    names = [labels[i] for i in sorted(codes)]

    if not all(names):
        names = table_names(body)

    if len(names) != len(codes):
        return []

    if len({(name, codes[i]) for i, name in enumerate(names)}) != len(set(names)):
        return []                                                      # 같은 품명에 다른 번호: 품명으로 구분 불가
    return [{"mark": CIRCLED[i], "item": name, "hs_code": codes[i]} for i, name in enumerate(names)]


class TradeRepository:
    """객체 하나가 요청 하나의 DB 세션을 가진다. 세션은 처음 조회할 때 만들고 close() 로 닫는다."""

    def __init__(self) -> None:
        self._session: OracleDbSession | None = None

    @property
    def session(self) -> OracleDbSession:

        if self._session is None:
            attach_query_log_handlers(terminal=False, file_path=SQL_LOG_PATH)
            session = create_session(Path(__file__).resolve().parent)

            if session.select_one("trade_repository.select_schema_check", {})["TABLE_COUNT"] < 2:
                session.close()
                raise PermissionError(f"접속한 DB 에 {DB_SCHEMA} 스키마의 TCA_ 테이블이 없거나 조회 권한이 없습니다.")
            self._session = session
        return self._session

    def close(self) -> None:

        if self._session is not None:
            self._session.close()
            self._session = None

    def select(self, name: str, parameters: dict | None = None) -> list[dict]:
        rows = self.session.select_list(f"trade_repository.{name}", parameters or {})
        return [{key.lower(): python_value(value) for key, value in row.items()} for row in rows]

    # ---------------------------------------------------------------- 기준 정보
    @cached_property
    def territories(self) -> dict[str, str]:
        return {row["territory_code"]: row["name_ko"] or row["name_en"] for row in self.select("select_territories")}

    @cached_property
    def sources(self) -> dict[str, dict]:
        return {row["source_key"]: {"title": row["source_title"], "provider": row["provider_name"],
                                    "url": row["source_url"], "notice": row["display_notice"]}
                for row in self.select("select_sources")}

    def source(self, key: str, url: str | None = None) -> dict:
        source = self.sources.get(key, {"title": key, "provider": None, "url": None, "notice": None})
        return {**source, "url": url or source["url"]}

    # ---------------------------------------------------------------- 데이터 사용 정책
    # 요청마다 새로 읽는다. 읽지 못하면 예외가 그대로 올라가 요청이 실패한다 (허용으로 우회하지 않는다).
    def load_policy(self) -> DataUsagePolicy:
        return DataUsagePolicy(self.select("select_usage_policy"))

    def tariff_artifacts(self, territories: list[str]) -> dict[str, list[str]]:
        """{관세 영역: 관세율이 적재된 원천 파일 ID}. 적재가 없는 영역은 빈 목록이다."""
        found: dict[str, list[str]] = {code: [] for code in territories}

        for row in self.select("select_tariff_artifacts", {"TERRITORIES_JSON": json.dumps(list(territories))}):
            found[row["territory_code"]].append(row["source_artifact_id"])
        return found

    def supported_territories(self, policy: DataUsagePolicy, as_of: str | None = None) -> set[str]:
        """기준일에 관세율을 쓸 수 있는 관세 영역 코드."""
        date_value = as_of or today_text()
        return {code for code, artifacts in self.tariff_artifacts(list(self.territories)).items()
                if policy.tariff_sources(artifacts, date_value)[0]}

    # ---------------------------------------------------------------- 검색 대상
    def load_chunks(self, policy: DataUsagePolicy) -> list[dict]:
        return self.select("select_chunks", {"CASE_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH)),
                                             "RULE_IDS_JSON": id_list(policy.allowed(RULE_DOC, RAG_PATH))})

    def load_hs_headings(self, policy: DataUsagePolicy, as_of: str | None = None) -> list[dict]:
        return self.select("select_hs_headings", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)),
                                                  "AS_OF_DATE": as_of or today_text()})

    def search_chunks_by_vector(self, policy: DataUsagePolicy, vector: list[float], document_kind: str,
                                limit: int) -> list[tuple[str, float]]:
        """[(청크 ID, 코사인 유사도)]. 유사도 = 1 - 코사인 거리. 허용 파일만 거리 계산 대상이다."""
        data_kind = CLSF_DECISION if document_kind == "CLASSIFICATION_DECISION" else RULE_DOC
        rows = self.select("select_chunks_by_vector",
                           {"QUERY_VECTOR": array("f", vector), "DOCUMENT_KIND": document_kind, "LIMIT_COUNT": limit,
                            "ARTIFACT_IDS_JSON": id_list(policy.allowed(data_kind, RAG_PATH, EMBEDDING_PATH))})
        return [(row["chunk_id"], 1.0 - float(row["distance"])) for row in rows]

    # ---------------------------------------------------------------- 결정 사례
    def decision_ids_by_entry(self, policy: DataUsagePolicy, entries: list[int]) -> list[str]:

        if not entries:
            return []
        rows = self.select("select_decision_ids_by_entry",
                           {"ENTRIES_JSON": json.dumps(entries),
                            "ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH))})
        return [row["classification_decision_id"] for row in rows]

    def decision_documents(self, policy: DataUsagePolicy, ids: list[str]) -> list[dict]:
        """결정 ID 순서대로의 근거 문서. 번호는 자동 추출 값이라 그렇게 표시한다."""

        if not ids:
            return []
        rows = {row["classification_decision_id"]: row for row in self.select(
            "select_decisions", {"IDS_JSON": json.dumps(ids),
                                 "ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH))})}
        parameters = {"IDS_JSON": json.dumps(list(rows))}                 # 허용된 결정의 번호만 읽는다
        items: dict[str, list[dict]] = {}

        for item in self.select("select_decision_items", parameters):
            items.setdefault(item["classification_decision_id"], []).append(item)
        documents = []

        for decision_id in ids:
            row = rows.get(decision_id)

            if row is None:
                continue
            codes = items.get(decision_id, [])
            status = STATUS_NAMES.get(row["decision_status_code"], row["decision_status_code"])
            lines = [f"품목분류 변경고시 연번 {row['notice_entry_no']}: {row['item_name']}",
                     f"고시 {row['decision_ref_no'] or '번호 미확인'} · 공표일 {row['published_on'] or '미확인'} · {row['agency_name']}"
                     f" · 상태 {status}"]

            if row["successor_entry_raw"]:
                lines.append(f"이 결정은 연번 {row['successor_entry_raw']} 로 다시 변경되었다.")

            for role, label in (("PREVIOUS", "변경 전"), ("DECIDED", "변경 후(결정)")):
                found = [f"{code['hs_code_raw']}({MATCH_NAMES[code['current_match_code']]})"
                         for code in codes if code["code_role_code"] == role]

                if found:
                    lines.append(f"{label} 번호(자동 추출, 구성품·대안 구분은 원문 확인): {', '.join(found)}")
            body = row["location_body"][:CASE_TEXT_LIMIT]
            decided = [c["hs_code_raw"] for c in codes if c["code_role_code"] == "DECIDED"]
            goods = numbered_goods(body, decided)

            if goods:
                lines.append("[품목별 변경 후 번호 (아래 원문의 품명 번호와 ①·② 를 짝지음)]\n"
                             + "\n".join(f"{g['mark']} {g['item']} → {g['hs_code']}" for g in goods))
            lines.append(f"[고시 원문]\n{body}")
            documents.append({
                "id": f"CASE:{row['notice_entry_no']}", "kind": "case",
                "title": f"연번 {row['notice_entry_no']} {one_line(row['item_name'])[:60]}", "text": "\n".join(lines),
                "locator": row["source_locator"], "source": self.source(row["source_key"], row["canonical_url"]),
                "decision": {"entry_no": row["notice_entry_no"], "item_name": row["item_name"], "status": status,
                             "published_on": str(row["published_on"] or ""),
                             "decided_codes": decided, "goods": goods,
                             "decided_hs6": [c["hs6_code"] for c in codes if c["code_role_code"] == "DECIDED"],
                             "review_state": row["review_state"]},
            })
        return documents

    # ---------------------------------------------------------------- 관세율 (SQL 정확 조회)
    def rates_for(self, policy: DataUsagePolicy, territories: list[str], hs6_codes: list[str],
                  as_of: str | None = None) -> dict[tuple[str, str], list[dict]]:
        """{(관세 영역, HS 6자리): 세율 행 목록} 을 SQL 한 번으로 읽는다. 구성 요소는 각 행의 components 에 모은다.
        as_of(YYYYMMDD)는 유효기간을 평가할 날짜이며 없으면 조회 당일이다. 원천 자료 기준일과 다른 의미다."""
        entries: dict[str, dict] = {}
        date_value = as_of or today_text()
        allowed = [artifact for artifacts in self.tariff_artifacts(territories).values()
                   for artifact in policy.tariff_sources(artifacts, date_value)[0]]

        if not allowed:
            return {}
        parameters = {"TERRITORIES_JSON": json.dumps(list(territories)),
                      "HS6_JSON": json.dumps(list(dict.fromkeys(hs6_codes))), "AS_OF_DATE": date_value,
                      "ARTIFACT_IDS_JSON": id_list(allowed), "CONFIRMED_ONLY": int(date_value < today_text()),
                      "NAME_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))}

        for row in self.select("select_rates", parameters):
            entry = entries.get(row["tariff_entry_id"])

            if entry is None:
                entry = entries[row["tariff_entry_id"]] = {**row, "territory": row["territory_code"],
                                                           "hs6": row["hs6_code"], "components": []}

                if entry["territory"] == "KOR" and not entry["source_as_of"]:
                    entry["source_as_of"] = policy.korean_tariff_as_of(entry["source_artifact_id"])

            if row["component_no"] is not None:
                entry["components"].append(row)
        grouped: dict[tuple[str, str], list[dict]] = {}

        for entry in entries.values():
            grouped.setdefault((entry["territory"], entry["hs6"]), []).append(entry)
        return grouped

    def rates(self, policy: DataUsagePolicy, territory: str, hs6: str) -> list[dict]:
        return self.rates_for(policy, [territory], [hs6]).get((territory, hs6), [])

    def tariff_document(self, territory: str, hs6: str, prefix: str, rates: list[dict]) -> dict | None:
        """한 관세 영역·HS 6자리의 관세율 근거. prefix 를 주면 그 세번만 (없으면 6자리 전체)."""
        narrowed = [rate for rate in rates if rate["national_code_raw"].startswith(prefix)]
        rates = narrowed or rates

        if not rates:
            return None
        by_code: dict[str, list[dict]] = {}

        for rate in rates:
            by_code.setdefault(rate["national_code_raw"], []).append(rate)
        name = self.territories[territory]
        first = rates[0]
        lines = [f"{name}({territory}) 수입 관세율, HS {hs6} (DB 정형 조회값)",
                 f"국가 세번 {len(by_code)}개" + (f" 중 {MAX_TARIFF_LINES}개 표시" if len(by_code) > MAX_TARIFF_LINES else "")]

        as_of = first["source_as_of"]                               # 원천 자료 기준일 (법적 시행일이 아님)
        lines.append(f"원천 자료 기준일 {date_text(as_of)} (법적 시행일이 아님)")

        if territory == "KOR":
            lines.append("세율 구분 부호의 명칭은 관세청 관세율구분코드의 공식 명칭이다. 거래에 실제로 적용되는 세율은 법령·협정·원산지·용도 조건으로 확인해야 한다.")
        else:
            lines.append(f"관세율표 표기 {first['basis_raw']}. 법적 효력이 없는 참고자료다. 외국 세율 구분은 프로젝트 분류이며 한국 부호와 같은 뜻이 아니다.")
        mixed = any(rate["validity_status"] == START_UNKNOWN for rate in rates) and \
            any(rate["validity_status"] != START_UNKNOWN for rate in rates)
        shown = []

        for code, items in list(by_code.items())[:MAX_TARIFF_LINES]:
            items = sorted(items, key=rate_priority)
            lines.append(f"세번 {code} {one_line(items[0]['name_ko'] or items[0]['name_en'])[:120]}")
            lines += [format_rate(rate, mixed) for rate in items[:MAX_RATE_ROWS]]
            shown += items                                             # 화면 표와 상세 보기는 조회한 세율을 모두 쓴다

            if len(items) > MAX_RATE_ROWS:
                lines.append(f"  · 그 밖의 세율 {len(items) - MAX_RATE_ROWS}행 생략")
        return {
            "id": f"TARIFF:{territory}:{hs6}", "kind": "tariff", "title": f"{name} 관세율 HS {hs6}",
            "text": "\n".join(lines), "locator": f"{first['file_name']} 시트 {first['sheet_no']} {first['row_no']}행 부터",
            "source": self.source(first["source_key"]),
            "territory_name": name, "hs6": hs6, "national_count": len(by_code),
            "shown_count": min(len(by_code), MAX_TARIFF_LINES), "basis": one_line(first["basis_raw"]),
            "source_artifact_ids": sorted({rate["source_artifact_id"] for rate in rates}),
            "source_as_of": as_of, "start_unknown_count": sum(rate["validity_status"] == START_UNKNOWN for rate in rates),
            "rates": [{"territory": territory, "hs6": hs6, "national_code": rate["national_code_raw"],
                       "national_name": one_line(rate["name_ko"] or rate["name_en"]),
                       "rate_kind": rate["agreement_label"] or rate["rate_kind_code"],
                       "raw": one_line(rate["rate_expression"]), "value": rate_value(rate),
                       "form": rate["rate_form_code"], "agreement": rate["agreement_label"],
                       "rate_kind_name": rate["rate_kind_name"], "validity": rate["validity_status"],
                       "valid_start": rate["valid_start_date"], "valid_end": rate["valid_end_date"],
                       "source_as_of": rate["source_as_of"],
                       "row": f"{rate['file_name']} {rate['row_no']}행"} for rate in shown],
        }
