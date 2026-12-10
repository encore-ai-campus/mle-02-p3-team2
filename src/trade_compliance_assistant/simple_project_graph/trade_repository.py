"""Oracle 에서 무역 데이터를 읽어 "근거 문서"로 만드는 Repository. SQL 은 trade_repository.sql 에 있습니다.

테이블·컬럼 이름과 값의 해석은 이 파일에만 둔다. DB 설계가 바뀌면 여기와 SQL 을 고친다.
근거 문서 모양: {"id", "kind", "title", "text", "source": {"title", "provider", "url", "license"}, "hs_code"?}
  id 예: HS:330499 · TARIFF:VNM:330499 · KRRATE:3304991000 · PSR:KORUS:<id> · CASE:<id> · MEASURE:<id>
         CONTROL:<HS10> · FTA:KORUS

이 파일은 네 패키지에서 내용이 같다.
"""

import json                                                             # 목록·벡터 바인드를 JSON 배열 문자열로 전달
from datetime import datetime, time                                     # Oracle DATE 를 날짜로 변환
from decimal import Decimal                                             # 세율 숫자의 정확한 표기
from functools import cached_property                                   # 요청 안에서 한 번만 읽는 기준 정보
from pathlib import Path                                                # SQL Mapper 폴더 위치

from common.oracle_db_session import OracleDbSession                    # SQL 실행·SQL 로그를 맡는 Common 세션
from common.query_log_config import attach_query_log_handlers, load_project_environment
from common.query_logger import QueryLogger                             # 비밀번호·키 바인드 마스킹 기본 목록

from .config import DB_SCHEMA, DENIED_DB_USERS, MAX_TARIFF_LINES, SQL_LOG_PATH

# RCEP 세율 열에 원산지 구분이 없는 수입국 (원천 관세율표의 열이 하나뿐이다)
RCEP_ORIGIN_UNSPECIFIED = ("AUS", "MYS")
RATE_TYPE_NAMES = {"MFN": "MFN(일반) 세율", "BASE": "기본 세율", "PROVISIONAL": "잠정 세율", "FTA": "협정 세율"}


def create_session(mapper_root: Path, **options) -> OracleDbSession:
    """읽기 전용 Oracle 세션. ADMIN 계정은 거부하고 실제 접속 계정을 확인한다."""
    load_project_environment()
    settings = {"mapper_root": mapper_root, "camel_case_keys": False, "sql_log_mode": "replay",
                "sensitive_log_keys": QueryLogger.DEFAULT_SENSITIVE_KEYS, "read_only": True,
                "denied_users": DENIED_DB_USERS, "verify_session_user": True,
                "max_string_size": "EXTENDED"}                          # SQL 로그의 긴 문자열 표기 기준
    return OracleDbSession(**{**settings, **options})


def python_value(value):
    """Oracle 드라이버의 값을 PostgreSQL 판과 같은 형으로: 소수는 Decimal, 시각 없는 DATE 는 date."""

    if isinstance(value, float):
        return Decimal(repr(value))

    if isinstance(value, datetime) and value.tzinfo is None and value.time() == time.min:
        return value.date()
    return value


def number(value) -> str:
    """Decimal('8.0000') -> '8', Decimal('6.5000') -> '6.5'."""
    text = f"{value:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def one_line(text: str | None) -> str:
    return " ".join((text or "").split())


# ==============================================================
# 관세율 행들을 근거 글로 변환
# 원문(rate_raw)을 항상 보여 주고, 숫자 값이 없으면(NULL) 없다고 적는다. NULL 은 0% 가 아니다.
# ==============================================================
def format_rate(row: dict, agreement_names: dict[str, str]) -> str:
    name = RATE_TYPE_NAMES.get(row["rate_type"], row["rate_type"])

    if row["fta_agreement_code"]:
        code = row["fta_agreement_code"]
        name = f"{agreement_names.get(code, code)}({code}) 협정 세율, 원산지 {row['origin_country_code']}"

        if code == "RCEP" and row["importer_country_code"] in RCEP_ORIGIN_UNSPECIFIED:
            name += " [원천 표에 원산지 구분이 없는 열이라 한국산 적용 여부는 원문 확인 필요]"
    raw = one_line(row["rate_raw"])[:300]

    if row["rate_percent"] is None:
        value = f"숫자 세율 없음({row['parse_note'] or '해석하지 못함'}). 무관세라는 뜻이 아님"
    else:
        value = f"파생 숫자 {number(row['rate_percent'])}%"
    return f'  · {name}: 원문 "{raw}" ({value})'


class TradeRepository:
    """객체 하나가 요청 하나의 DB 세션을 가진다. 세션은 처음 조회할 때 만들고 close() 로 닫는다."""

    def __init__(self) -> None:
        self._session: OracleDbSession | None = None                    # 첫 조회 전에는 없음 (차단된 요청은 접속하지 않음)

    @property
    def session(self) -> OracleDbSession:

        if self._session is None:
            attach_query_log_handlers(terminal=False, file_path=SQL_LOG_PATH)
            session = create_session(Path(__file__).resolve().parent)

            if session.select_one("trade_repository.select_schema_check", {})["TABLE_COUNT"] < 2:
                session.close()
                raise PermissionError(f"접속한 DB 에 {DB_SCHEMA} 스키마의 무역 테이블이 없거나 조회 권한이 없습니다.")
            self._session = session
        return self._session

    def close(self) -> None:

        if self._session is not None:
            self._session.close()
            self._session = None

    # 결과 key 는 소문자로 바꿔 PostgreSQL 판과 같은 모양으로 쓴다
    def select(self, name: str, parameters: dict | None = None) -> list[dict]:
        rows = self.session.select_list(f"trade_repository.{name}", parameters or {})
        return [{key.lower(): python_value(value) for key, value in row.items()} for row in rows]

    # ---------------------------------------------------------------- 기준 정보
    @cached_property
    def countries(self) -> dict[str, str]:
        return {row["country_code"]: row["name_ko"] for row in self.select("select_countries")}

    @cached_property
    def sources(self) -> dict[str, dict]:
        return {row["data_source_code"]: {"title": row["title"], "provider": row["provider"], "url": row["url"],
                                          "license": row["license_note"]}
                for row in self.select("select_data_sources")}

    @cached_property
    def agreements(self) -> dict[str, dict]:
        return {row["fta_agreement_code"]: {**row, "party_codes": (row["party_codes"] or "").split(",")}
                for row in self.select("select_agreements")}

    def document(self, doc_id: str, kind: str, title: str, text: str, source_code: str, url: str | None = None,
                 **extra) -> dict:
        source = self.sources.get(source_code, {"title": source_code, "provider": None, "url": None, "license": None})
        return {"id": doc_id, "kind": kind, "title": title, "text": text,
                "source": {**source, "url": url or source["url"]}, **extra}

    # ---------------------------------------------------------------- 검색 대상 문서 (품명·사례·원산지기준·규제)
    def load_corpus(self) -> list[dict]:
        return [*self.load_hs_documents(), *self.load_case_documents(), *self.load_origin_rule_documents(),
                *self.load_measure_documents()]

    def load_hs_documents(self) -> list[dict]:
        documents = []

        for row in self.select("select_hs_codes"):
            names = [one_line(row["name_ko"]), one_line(row["name_en"])]
            context = [one_line(row[key]) for key in ("heading_name_ko", "parent_name_ko") if row[key]]
            text = f"HS {row['hs_code']} 품명: {' / '.join(name for name in names if name)}"

            if context and len(row["hs_code"]) > 4:
                text += f"\n상위 분류: {' > '.join(dict.fromkeys(context))}"
            documents.append(self.document(f"HS:{row['hs_code']}", "hs", f"HS {row['hs_code']} {names[0]}"[:80],
                                           text, row["data_source_code"], hs_code=row["hs_code"]))
        return documents

    def load_case_documents(self) -> list[dict]:
        documents = []

        for row in self.select("select_cases"):
            text = (f"품목분류 사례: {one_line(row['item_name'])}\n"
                    f"결정 HS {row['decided_hs_code']} · {row['agency']} · 결정일 {row['decision_date']} · 문서번호 {row['reference_no']}\n"
                    f"물품 설명: {one_line(row['description'])}\n결정 사유: {one_line(row['decision_reason'])}")

            if row["reference_labels"]:
                text += f"\n판단 근거: {row['reference_labels']}"
            documents.append(self.document(
                f"CASE:{row['classification_case_id']}", "case",
                f"분류 사례 {one_line(row['item_name'])[:50]}", text, row["data_source_code"], row["source_url"],
                hs_code=row["subheading_hs_code"]))
        return documents

    def load_origin_rule_documents(self) -> list[dict]:
        documents = []

        for row in self.select("select_origin_rules"):
            linked = row["linked_hs_code"]
            link = (f"현행 HS2022 {linked} 에 연결됨" if linked
                    else "HS 버전이 달라 현행 HS 코드에 연결하지 못함 (현행 품목 적용 여부 불명확)")
            text = (f"원산지결정기준: {row['agreement_name']}({row['fta_agreement_code']})\n"
                    f"협정 품목번호 {row['psr_hs_code']} ({row['psr_hs_version']} 기준) · 구분 {row['rule_division_no']} · {link}\n"
                    f"품명: {one_line(row['item_name_ko'])}\n기준: {one_line(row['rule_text_ko'])}")
            documents.append(self.document(
                f"PSR:{row['fta_agreement_code']}:{row['origin_rule_id']}", "origin_rule",
                f"{row['agreement_name']} 원산지기준 {row['psr_hs_code']}", text, row["data_source_code"],
                hs_code=linked, agreement=row["fta_agreement_code"]))
        return documents

    def load_measure_documents(self) -> list[dict]:
        documents = []

        for row in self.select("select_measures"):
            on_korea = row["direction_code"] == "ON_KOREA"
            heading = "해외 국가가 한국산에 대해 취한 수입규제" if on_korea else "한국이 해외 물품에 부과한 덤핑방지관세"
            lines = [f"무역규제 조치({heading})",
                     f"조치국: {row['imposing_country_name']} · 대상: {one_line(row['target_country_raw'])}",
                     f"품목: {one_line(row['item_name'])} (원천에 HS 코드 없음)"]
            details = {"유형": row["measure_type_raw"], "범위": row["measure_scope_raw"], "상태": row["status_raw"],
                       "조사개시": row["investigation_start_date"], "적용시작": row["apply_start_date"],
                       "적용종료": row["apply_end_date"], "자료 갱신일": row["source_updated_date"],
                       "근거": row["legal_basis_raw"]}
            lines.append(" · ".join(f"{key}: {one_line(str(value))}" for key, value in details.items() if value))
            documents.append(self.document(
                f"MEASURE:{row['trade_measure_id']}", "measure",
                f"{row['imposing_country_name']} {row['measure_type_raw']} {one_line(row['item_name'])[:40]}",
                "\n".join(lines), row["data_source_code"], country=row["imposing_country_code"],
                country_name=row["imposing_country_name"], direction=row["direction_code"],
                target=one_line(row["target_country_raw"]), item=one_line(row["item_name"])))
        return documents

    def search_ids_by_keywords(self, keywords: list[str], kinds: list[str], limit: int) -> list[str]:

        if not keywords:
            return []
        rows = self.select("select_document_ids_by_keywords",
                           {"KEYWORDS_JSON": json.dumps(list(keywords), ensure_ascii=False),
                            "KINDS_JSON": json.dumps(list(kinds)), "LIMIT_COUNT": limit})
        return [row["id"] for row in rows]

    # ---------------------------------------------------------------- 벡터 검색 (Oracle VECTOR)
    def embedded_kinds(self) -> set[str]:
        return {row["kind"] for row in self.select("select_embedded_kinds")}

    def search_ids_by_vector(self, vector: list[float], kinds: list[str], limit: int) -> list[str]:
        rows = self.select("select_document_ids_by_vector",
                           {"QUERY_VECTOR_JSON": json.dumps(list(vector)), "KINDS_JSON": json.dumps(list(kinds)),
                            "LIMIT_COUNT": limit})
        return [row["id"] for row in rows]

    # ---------------------------------------------------------------- 정확 조회
    def subheadings(self, prefix: str) -> list[str]:
        return [row["hs_code"] for row in self.select("select_subheadings", {"PREFIX": prefix})]

    # 수입국 하나, HS 6자리 하나의 관세율. national_prefix 를 주면 그 세번만 (없으면 6자리 전체). 자료가 없으면 None.
    def tariff_document(self, country_code: str, hs_code: str, national_prefix: str = "") -> dict | None:
        rows = self.select("select_tariff_rates", {"HS_CODE": hs_code, "COUNTRY_CODE": country_code})
        narrowed = [row for row in rows if row["national_tariff_code"].startswith(national_prefix)]
        rows = narrowed or rows                                          # 국가마다 7자리 이후 체계가 달라 없으면 6자리 전체

        if not rows:
            return None
        agreement_names = {code: item["name_ko"] for code, item in self.agreements.items()}
        by_line: dict[str, list[dict]] = {}

        for row in rows:
            by_line.setdefault(row["national_tariff_code"], []).append(row)
        country = self.countries[country_code]
        first = rows[0]
        lines = [f"수입국 {country}({country_code}) 의 HS {hs_code} 수입 관세율 "
                 f"(관세율표 기준 {first['tariff_period_raw']}, {first['hs_version']})",
                 f"국가 세번 {len(by_line)}개" + (f" 중 {MAX_TARIFF_LINES}개 표시" if len(by_line) > MAX_TARIFF_LINES else "")]

        for national_code, rates in list(by_line.items())[:MAX_TARIFF_LINES]:
            lines.append(f"세번 {national_code} {one_line(rates[0]['item_name_en'])[:150]}")
            lines += [format_rate(row, agreement_names) for row in rates]
        return self.document(
            f"TARIFF:{country_code}:{hs_code}", "tariff", f"{country} 관세율 HS {hs_code}", "\n".join(lines),
            first["data_source_code"], hs_code=hs_code, country=country_code,
            rates=[{"national_code": row["national_tariff_code"], "rate_type": row["rate_type"],
                    "agreement": row["fta_agreement_code"], "raw": one_line(row["rate_raw"]),
                    "percent": None if row["rate_percent"] is None else float(row["rate_percent"])}
                   for national_code, items in list(by_line.items())[:MAX_TARIFF_LINES] for row in items])

    # 한국이 수입할 때의 품목번호(10자리)별 관세율. 세율 구분 부호의 뜻은 확인되지 않았다.
    def kr_import_documents(self, prefix: str, limit: int = 3) -> list[dict]:
        by_code: dict[str, list[dict]] = {}

        for row in self.select("select_kr_import_rates", {"PREFIX": prefix}):
            by_code.setdefault(row["hs_code"], []).append(row)
        documents = []

        for hs_code, rows in list(by_code.items())[:limit]:
            lines = [f"한국이 수입할 때의 HS {hs_code} 품목번호별 관세율 (현재 적용 기간의 값)",
                     "세율 구분 부호의 뜻은 확인되지 않았다. 부호만 보고 일반세율·특정 협정세율이라고 단정할 수 없다."]

            for row in rows[:30]:
                value = (f"{number(row['rate_percent'])}%" if row["rate_percent"] is not None else "숫자 세율 없음")

                if row["unit_tax_amount"] is not None:
                    value += f", 단위당 세액 {number(row['unit_tax_amount'])}"
                lines.append(f"  · 구분 부호 {row['rate_code']}: {value} (적용 {row['apply_start_date']} ~ {row['apply_end_date']})")

            if len(rows) > 30:
                lines.append(f"  · 그 밖의 구분 부호 {len(rows) - 30}개 생략")
            documents.append(self.document(f"KRRATE:{hs_code}", "kr_tariff", f"한국 수입 관세율 HS {hs_code}",
                                           "\n".join(lines), rows[0]["data_source_code"], hs_code=hs_code[:6]))
        return documents

    def control_documents(self, prefix: str, limit: int = 3) -> list[dict]:
        by_code: dict[str, list[dict]] = {}

        for row in self.select("select_strategic_links", {"PREFIX": prefix}):
            by_code.setdefault(row["hs_code"], []).append(row)
        documents = []

        for hs_code, rows in list(by_code.items())[:limit]:
            lines = [f"전략물자 HSK 연계표: HS {hs_code} 는 다음 통제번호에 해당할 가능성이 있는 품목이다.",
                     "연계표는 판정 결과가 아니며 전략물자 해당 여부는 전문 판정이 필요하다.",
                     "통제번호: " + ", ".join(row["control_number"] for row in rows[:30])
                     + (f" 외 {len(rows) - 30}개" if len(rows) > 30 else "")]
            documents.append(self.document(f"CONTROL:{hs_code}", "control", f"전략물자 연계 HS {hs_code}",
                                           "\n".join(lines), rows[0]["data_source_code"], hs_code=hs_code[:6]))
        return documents

    def agreement_document(self, code: str) -> dict | None:
        row = self.agreements.get(code)

        if row is None:
            return None
        parties = ", ".join(self.countries.get(country, country) for country in row["party_codes"] if country)
        effective = row["effective_date"] or one_line(row["effective_date_raw"]) or "확인되지 않음"
        text = (f"FTA 협정: {row['name_ko']}({code})\n발효일: {effective}\n"
                f"원산지결정기준의 HS 버전: {row['psr_hs_version']}\n"
                f"데이터에 있는 당사국: {parties} (이 데이터가 다루는 나라만이며 전체 당사국 목록이 아니다)")
        return self.document(f"FTA:{code}", "agreement", row["name_ko"], text, row["data_source_code"], agreement=code)
