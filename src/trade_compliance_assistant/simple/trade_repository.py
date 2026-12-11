"""Oracle(TCA_ 테이블)에서 청크·결정 사례·품명·관세율을 읽는 Repository. SQL 은 trade_repository.sql 에 있습니다.

테이블·컬럼 이름과 값의 해석은 이 파일에만 둔다.
근거 문서 모양: {"id", "kind", "title", "text", "locator", "source": {"title", "provider", "url", "notice"}}
  id 예: CASE:193 · RULE:42 · TARIFF:VNM:330499
"""

import json                                                             # 목록 바인드를 JSON 배열 문자열로 전달
from array import array                                                 # Oracle VECTOR 바인드
from datetime import datetime, time                                     # Oracle DATE 를 날짜로 변환
from decimal import Decimal                                             # 세율 숫자의 정확한 표기
from functools import cached_property                                   # 요청 안에서 한 번만 읽는 기준 정보
from pathlib import Path                                                # SQL Mapper 폴더 위치

from common.oracle_db_session import OracleDbSession                    # SQL 실행·SQL 로그를 맡는 Common 세션
from common.query_log_config import attach_query_log_handlers, load_project_environment
from common.query_logger import QueryLogger                             # 비밀번호·키 바인드 마스킹 기본 목록

from .config import (CASE_TEXT_LIMIT, CHUNK_POLICY_KEY, DB_SCHEMA, DENIED_DB_USERS, MAX_RATE_ROWS, MAX_TARIFF_LINES,
                     SQL_LOG_PATH)

STATUS_NAMES = {"ACTIVE": "유효", "REPLACED": "삭제 후 재변경", "DELETED": "삭제"}
MATCH_NAMES = {"EXACT": "현행 HSK 에 있음", "HS6_ONLY": "현행 HSK 에는 6자리만 있음", "NOT_FOUND": "현행 HSK 에 없음",
               "UNCHECKED": "확인 안 함"}
RATE_KIND_NAMES = {"MFN": "MFN(일반) 세율", "BASE": "기본 세율", "PROVISIONAL": "잠정 세율", "FTA": "협정 세율"}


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


def format_rate(rate: dict) -> str:
    kind = rate["rate_kind_code"]

    if rate["territory"] == "KOR":
        name = f"세율 구분 부호 {kind}" + (f", 용도 부호 {rate['usage_code']}" if rate["usage_code"] else "")
    elif rate["agreement_label"]:
        origin = rate["origin_country_code"] or "원산지 구분 없는 열"
        name = f"{rate['agreement_label']} 협정 세율 (원산지 {origin})"
    else:
        name = RATE_KIND_NAMES.get(kind, kind)
    return f'  · {name}: 원문 "{one_line(rate["rate_expression"])[:200]}" → {rate_value(rate)}'


def rate_priority(rate: dict) -> tuple:
    """기본·MFN 세율과 한국 관련 협정을 앞에 둔다."""
    first = ("MFN", "BASE", "A", "C")
    kind = rate["rate_kind_code"] or ""
    return (first.index(kind) if kind in first else len(first), rate["agreement_label"] or "", kind)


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

    # ---------------------------------------------------------------- 검색 대상
    def load_chunks(self) -> list[dict]:
        return self.select("select_chunks", {"POLICY_KEY": CHUNK_POLICY_KEY})

    def load_hs_headings(self) -> list[dict]:
        return self.select("select_hs_headings")

    def search_chunks_by_vector(self, vector: list[float], document_kind: str, limit: int) -> list[tuple[str, float]]:
        """[(청크 ID, 코사인 유사도)]. 유사도 = 1 - 코사인 거리."""
        rows = self.select("select_chunks_by_vector",
                           {"QUERY_VECTOR": array("f", vector), "DOCUMENT_KIND": document_kind,
                            "POLICY_KEY": CHUNK_POLICY_KEY, "LIMIT_COUNT": limit})
        return [(row["chunk_id"], 1.0 - float(row["distance"])) for row in rows]

    # ---------------------------------------------------------------- 결정 사례
    def decision_ids_by_entry(self, entries: list[int]) -> list[str]:

        if not entries:
            return []
        rows = self.select("select_decision_ids_by_entry", {"ENTRIES_JSON": json.dumps(entries)})
        return [row["classification_decision_id"] for row in rows]

    def decision_documents(self, ids: list[str]) -> list[dict]:
        """결정 ID 순서대로의 근거 문서. 번호는 자동 추출 값이라 그렇게 표시한다."""

        if not ids:
            return []
        parameters = {"IDS_JSON": json.dumps(ids)}
        rows = {row["classification_decision_id"]: row for row in self.select("select_decisions", parameters)}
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
            lines.append(f"[고시 원문]\n{row['location_body'][:CASE_TEXT_LIMIT]}")
            documents.append({
                "id": f"CASE:{row['notice_entry_no']}", "kind": "case",
                "title": f"연번 {row['notice_entry_no']} {one_line(row['item_name'])[:60]}", "text": "\n".join(lines),
                "locator": row["source_locator"], "source": self.source(row["source_key"], row["canonical_url"]),
                "decision": {"entry_no": row["notice_entry_no"], "item_name": row["item_name"], "status": status,
                             "published_on": str(row["published_on"] or ""),
                             "decided_codes": [c["hs_code_raw"] for c in codes if c["code_role_code"] == "DECIDED"],
                             "decided_hs6": [c["hs6_code"] for c in codes if c["code_role_code"] == "DECIDED"],
                             "review_state": row["review_state"]},
            })
        return documents

    # ---------------------------------------------------------------- 관세율 (SQL 정확 조회)
    def rates_for(self, territories: list[str], hs6_codes: list[str]) -> dict[tuple[str, str], list[dict]]:
        """{(관세 영역, HS 6자리): 세율 행 목록} 을 SQL 한 번으로 읽는다. 구성 요소는 각 행의 components 에 모은다."""
        entries: dict[str, dict] = {}
        parameters = {"TERRITORIES_JSON": json.dumps(list(territories)),
                      "HS6_JSON": json.dumps(list(dict.fromkeys(hs6_codes)))}

        for row in self.select("select_rates", parameters):
            entry = entries.get(row["tariff_entry_id"])

            if entry is None:
                entry = entries[row["tariff_entry_id"]] = {**row, "territory": row["territory_code"],
                                                           "hs6": row["hs6_code"], "components": []}

            if row["component_no"] is not None:
                entry["components"].append(row)
        grouped: dict[tuple[str, str], list[dict]] = {}

        for entry in entries.values():
            grouped.setdefault((entry["territory"], entry["hs6"]), []).append(entry)
        return grouped

    def rates(self, territory: str, hs6: str) -> list[dict]:
        return self.rates_for([territory], [hs6]).get((territory, hs6), [])

    def tariff_document(self, territory: str, hs6: str, prefix: str = "", rates: list[dict] | None = None) -> dict | None:
        """한 관세 영역·HS 6자리의 관세율 근거. prefix 를 주면 그 세번만 (없으면 6자리 전체)."""
        rates = self.rates(territory, hs6) if rates is None else rates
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

        if territory == "KOR":
            lines.append("세율 구분 부호의 뜻은 확인되지 않았다. 부호만 보고 일반세율·특정 협정세율이라고 단정할 수 없다.")
        else:
            lines.append(f"관세율표 기준 {first['basis_raw']}. 법적 효력이 없는 참고자료다.")
        shown = []

        for code, items in list(by_code.items())[:MAX_TARIFF_LINES]:
            items = sorted(items, key=rate_priority)
            lines.append(f"세번 {code} {one_line(items[0]['name_ko'] or items[0]['name_en'])[:120]}")
            lines += [format_rate(rate) for rate in items[:MAX_RATE_ROWS]]
            shown += items[:MAX_RATE_ROWS]

            if len(items) > MAX_RATE_ROWS:
                lines.append(f"  · 그 밖의 세율 {len(items) - MAX_RATE_ROWS}행 생략")
        return {
            "id": f"TARIFF:{territory}:{hs6}", "kind": "tariff", "title": f"{name} 관세율 HS {hs6}",
            "text": "\n".join(lines), "locator": f"{first['file_name']} 시트 {first['sheet_no']} {first['row_no']}행 부터",
            "source": self.source(first["source_key"]),
            "territory_name": name, "hs6": hs6, "national_count": len(by_code),
            "shown_count": min(len(by_code), MAX_TARIFF_LINES), "basis": one_line(first["basis_raw"]),
            "rates": [{"territory": territory, "hs6": hs6, "national_code": rate["national_code_raw"],
                       "national_name": one_line(rate["name_ko"] or rate["name_en"]),
                       "rate_kind": rate["agreement_label"] or rate["rate_kind_code"],
                       "raw": one_line(rate["rate_expression"]), "value": rate_value(rate),
                       "form": rate["rate_form_code"], "agreement": rate["agreement_label"],
                       "row": f"{rate['file_name']} {rate['row_no']}행"} for rate in shown],
        }
