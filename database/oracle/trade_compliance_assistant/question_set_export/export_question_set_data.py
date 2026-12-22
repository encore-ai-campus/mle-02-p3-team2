"""질문 세트 평가용 무역 Oracle 원천 데이터를 읽기 전용으로 내보낸다."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import oracledb

REPO_ROOT = Path(__file__).resolve().parents[4]
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
SCHEMA = "TRADE_COMPLIANCE_ASSISTANT"
READ_ONLY_SQL = "SET TRANSACTION READ ONLY"
EXPECTED_ROWS = {
    "01_clsf_dcsn.csv": 685,
    "02_clsf_dcsn_item.csv": 1586,
    "03_clsf_dcsn_evd.csv": 685,
    "04_doc.csv": 2,
    "05_doc_loc.csv": 2469,
    "07_sem_chunks.csv": 887,
    "08_hs_edition.csv": 13,
    "10_cmn_cd.csv": 312,
}


class OffsetMismatchError(ValueError):
    """Oracle CLOB slice와 Python slice가 다른 위치 목록만 보관한다."""

    def __init__(self, mismatches: list[dict]):
        self.mismatches = mismatches
        super().__init__("CLOB 위치 오프셋 검증 불일치")


def select_rows(connection: oracledb.Connection, statement: str, binds: dict | None = None) -> list[dict]:
    """SELECT/WITH만 허용하고 컬럼명을 DB 그대로 반환한다."""
    sql = statement.strip()
    if not re.match(r"^(SELECT|WITH)\b", sql, re.IGNORECASE) or ";" in sql:
        raise ValueError("SELECT/WITH 단일 문장만 실행할 수 있습니다.")
    with connection.cursor() as cursor:
        cursor.execute(sql, binds or {})
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]


def scalar(connection: oracledb.Connection, statement: str, binds: dict | None = None) -> int:
    rows = select_rows(connection, statement, binds)
    return int(next(iter(rows[0].values())))


def count_query(connection: oracledb.Connection, from_where: str) -> int:
    return scalar(connection, f"SELECT COUNT(*) AS ROW_COUNT {from_where}")


def chars(value: str | None) -> int:
    return len(value or "")


def document_slice(bodies: dict[str, str], doc_id: str, start: int, end: int) -> str:
    return (bodies.get(doc_id) or "")[int(start):int(end)]


def count_values(rows: list[dict], column: str) -> dict[str, int]:
    counts = Counter("" if row.get(column) is None else str(row[column]) for row in rows)
    return dict(sorted(counts.items()))


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, quoting=csv.QUOTE_MINIMAL)
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row.get(column) is None else row.get(column) for column in columns])


def csv_row_count(path: Path) -> int:
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return sum(1 for _ in csv.reader(file)) - 1


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    sys.path.insert(0, str(REPO_ROOT / "database" / "oracle" / "tools"))
    from oracle_connect import connect_app  # noqa: PLC0415

    oracledb.defaults.fetch_lobs = False
    connection = connect_app()
    try:
        # 이 연결의 첫 SQL 문장은 반드시 읽기 전용 트랜잭션 설정이다.
        with connection.cursor() as cursor:
            cursor.execute(READ_ONLY_SQL)

        identity = select_rows(connection, """
            SELECT USER AS USER_NAME,
                   SYS_CONTEXT('USERENV', 'DB_UNIQUE_NAME') AS DB_UNIQUE_NAME
            FROM DUAL
        """)[0]
        if identity["USER_NAME"].strip().upper() != "ACADEMY_USER":
            raise PermissionError("예상한 ACADEMY_USER 접속이 아닙니다.")

        dcsn_from = f"FROM {SCHEMA}.TCA_CLSF_DCSN"
        item_from = f"FROM {SCHEMA}.TCA_CLSF_DCSN_ITEM"
        evd_from = f"FROM {SCHEMA}.TCA_CLSF_DCSN_EVD E JOIN {SCHEMA}.TCA_DOC_LOC L ON L.DOC_ID=E.DOC_ID AND L.LOC_NO=E.LOC_NO JOIN {SCHEMA}.TCA_DOC D ON D.DOC_ID=E.DOC_ID"
        doc_from = f"FROM {SCHEMA}.TCA_DOC"
        loc_from = f"FROM {SCHEMA}.TCA_DOC_LOC L JOIN {SCHEMA}.TCA_DOC D ON D.DOC_ID=L.DOC_ID"
        unit_from = (f"FROM {SCHEMA}.TCA_DOC D JOIN {SCHEMA}.TCA_DOC_LOC U ON U.DOC_ID=D.DOC_ID "
                     "WHERE D.DOC_KIND='CLASSIFICATION_RULE' AND U.LOC_KIND IN ('SECTION','ARTICLE') AND U.PARENT_LOC_NO IS NULL")
        chunk_from = (f"FROM {SCHEMA}.TCA_DOC_SEM_CHUNK C JOIN {SCHEMA}.TCA_DOC D ON D.DOC_ID=C.DOC_ID "
                      f"JOIN {SCHEMA}.TCA_DOC_LOC F ON F.DOC_ID=C.DOC_ID AND F.LOC_NO=C.FIRST_LOC_NO "
                      f"JOIN {SCHEMA}.TCA_DOC_LOC L ON L.DOC_ID=C.DOC_ID AND L.LOC_NO=C.LAST_LOC_NO "
                      f"LEFT JOIN {SCHEMA}.TCA_DOC_LOC U ON U.DOC_ID=C.DOC_ID AND U.LOC_KIND IN ('SECTION','ARTICLE') "
                      "AND U.PARENT_LOC_NO IS NULL AND C.START_OFFSET>=U.START_OFFSET AND C.START_OFFSET<U.END_OFFSET "
                      f"LEFT JOIN {SCHEMA}.TCA_CLSF_DCSN_EVD E ON E.DOC_ID=U.DOC_ID AND E.LOC_NO=U.LOC_NO AND E.EVD_ROLE='DECISION_TEXT'")
        edition_from = (f"FROM {SCHEMA}.TCA_HS_EDITION E JOIN {SCHEMA}.TCA_HS_CD H "
                        "ON H.TERRITORY_KIND_CD=E.TERRITORY_KIND_CD AND H.TERRITORY_ID=E.TERRITORY_ID "
                        "AND H.HS_EDITION_ID=E.HS_EDITION_ID WHERE E.SCHEME_CD IN ('KOREAN_HSK','INTERNATIONAL_HS')")
        common_from = f"FROM {SCHEMA}.TCA_CMN_CD C JOIN {SCHEMA}.TCA_CMN_CD_GRP G ON G.CMN_CD_GRP_ID=C.CMN_CD_GRP_ID"
        usage_from = (f"FROM {SCHEMA}.TCA_DATA_USAGE U JOIN {SCHEMA}.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID=U.SOURCE_ARTIFACT_ID "
                      f"LEFT JOIN {SCHEMA}.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID=A.DATA_SOURCE_ID "
                      f"AND T.TERMS_NO=(SELECT MAX(X.TERMS_NO) FROM {SCHEMA}.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID=A.DATA_SOURCE_ID)")

        decisions = select_rows(connection, f"""
            SELECT CLSF_DCSN_ID, CUSTOMS_TERRITORY_KIND_CD, CUSTOMS_TERRITORY_ID, DATA_SOURCE_ID,
                   DCSN_KEY, DCSN_KIND_CD, NOTICE_ENTRY_NO, GOODS_NO, GOODS_UNIT_CD, DCSN_REF_NO,
                   PRIOR_REF_NO, MEETING_LABEL, AGENCY_NM, DECIDED_ON, DCSN_STATUS_CD,
                   SUCCESSOR_ENTRY_RAW, ITEM_NM, GOODS_FORM_CD, HEADING_RESULT_CD, REVIEW_STATE,
                   APPLY_RULE_TEXT, GOODS_DESC, DCSN_REASON, PUBLISHED_ON, STATUS_CHANGED_ON,
                   VALID_START_DATE, VALID_END_DATE
            {dcsn_from} ORDER BY NOTICE_ENTRY_NO, CLSF_DCSN_ID
        """)
        items = select_rows(connection, f"""
            SELECT CLSF_DCSN_ID, ITEM_NO, TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD,
                   ITEM_SCOPE_CD, COMPONENT_NO, ALTERNATIVE_NO, CD_ROLE_CD, COMPONENT_NM, ROLE_CD,
                   HS_CD_RAW, CD_BASIS_RAW, HS6_CD, CURRENT_MATCH_CD, COMPONENT_DESC, CONDITION_TEXT, BASIS_TEXT
            {item_from} ORDER BY CLSF_DCSN_ID, ITEM_NO
        """)
        document_rows = select_rows(connection, f"""
            SELECT DOC_ID, DATA_SOURCE_ID, DOC_KEY, DOC_KIND, TITLE, ISSUER_NM, CANONICAL_URL,
                   SOURCE_REVISION_REF, EVENT_DATE, SOURCE_UPDATED_AT, EXTRACTED_BODY, BODY_HASH,
                   EXTRACTION_VERSION, PROCESS_STATE, PROMULGATED_DATE, VALID_START_DATE, VALID_END_DATE,
                   DBMS_LOB.GETLENGTH(EXTRACTED_BODY) AS BODY_LENGTH
            {doc_from} ORDER BY DOC_ID
        """)
        bodies = {row["DOC_ID"]: row.get("EXTRACTED_BODY") or "" for row in document_rows}
        documents = [{key: value for key, value in row.items() if key != "EXTRACTED_BODY"} for row in document_rows]

        locations_raw = select_rows(connection, f"""
            SELECT L.DOC_ID, L.LOC_NO, L.PARENT_LOC_NO, L.SOURCE_ARTIFACT_ID, L.PAGE_NO, L.LOC_KIND,
                   L.SOURCE_LOCATOR, L.START_OFFSET, L.END_OFFSET, L.VALID_START_DATE, L.VALID_END_DATE,
                   D.DOC_KIND,
                   CASE WHEN L.END_OFFSET > L.START_OFFSET
                        THEN DBMS_LOB.SUBSTR(D.EXTRACTED_BODY, LEAST(L.END_OFFSET-L.START_OFFSET, 200), L.START_OFFSET+1)
                        ELSE NULL END AS ORACLE_PREFIX
            {loc_from} ORDER BY L.DOC_ID, L.LOC_NO
        """)
        mismatches = []
        locations = []
        for row in locations_raw:
            body = document_slice(bodies, row["DOC_ID"], row["START_OFFSET"], row["END_OFFSET"])
            oracle_prefix = row.pop("ORACLE_PREFIX") or ""
            if body[:200] != oracle_prefix:
                mismatches.append({"DOC_ID": row["DOC_ID"], "LOC_NO": row["LOC_NO"]})
            row["LOC_BODY"] = body
            locations.append(row)
        if mismatches:
            raise OffsetMismatchError(mismatches)

        evd_rows = select_rows(connection, f"""
            SELECT E.CLSF_DCSN_ID, E.EVD_NO, E.ITEM_NO, E.DOC_ID, E.LOC_NO, E.EVD_ROLE,
                   L.SOURCE_ARTIFACT_ID, L.PAGE_NO, L.LOC_KIND, L.SOURCE_LOCATOR, L.START_OFFSET, L.END_OFFSET
            {evd_from} ORDER BY E.CLSF_DCSN_ID, E.EVD_NO
        """)
        evidence = []
        for row in evd_rows:
            row["LOCATION_BODY"] = document_slice(bodies, row["DOC_ID"], row["START_OFFSET"], row["END_OFFSET"])
            evidence.append(row)

        chunks = select_rows(connection, f"""
            SELECT C.DOC_ID, C.SEM_CHUNK_NO, D.DOC_KIND, C.START_OFFSET, C.END_OFFSET, C.TOKEN_COUNT,
                   C.FIRST_LOC_NO, C.LAST_LOC_NO, F.SOURCE_LOCATOR AS FIRST_LOCATOR,
                   L.SOURCE_LOCATOR AS LAST_LOCATOR, U.SOURCE_LOCATOR AS UNIT_LOCATOR,
                   E.CLSF_DCSN_ID, F.SOURCE_ARTIFACT_ID, C.CHUNK_BODY
            {chunk_from} ORDER BY C.DOC_ID, C.SEM_CHUNK_NO
        """)
        units = select_rows(connection, f"""
            SELECT D.DOC_ID, U.LOC_NO, U.LOC_KIND, U.SOURCE_LOCATOR AS UNIT_LOCATOR,
                   U.PAGE_NO, U.START_OFFSET, U.END_OFFSET, U.SOURCE_ARTIFACT_ID
            {unit_from} ORDER BY U.START_OFFSET
        """)
        chunks_by_doc = defaultdict(list)
        for chunk in chunks:
            if chunk["DOC_KIND"] == "CLASSIFICATION_RULE":
                chunks_by_doc[chunk["DOC_ID"]].append(chunk)
        unit_rows = []
        for unit in units:
            belonging = [chunk for chunk in chunks_by_doc[unit["DOC_ID"]]
                         if unit["START_OFFSET"] <= chunk["START_OFFSET"] < unit["END_OFFSET"]]
            unit_rows.append({
                **unit,
                "UNIT_BODY": document_slice(bodies, unit["DOC_ID"], unit["START_OFFSET"], unit["END_OFFSET"]),
                "CHUNK_COUNT": len(belonging),
                "CHUNK_NOS": ",".join(str(chunk["SEM_CHUNK_NO"]) for chunk in belonging),
                "UNIT_TEXT_FROM_CHUNKS": "\n\n".join(chunk["CHUNK_BODY"] for chunk in belonging),
            })

        editions = select_rows(connection, f"""
            SELECT TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, SCHEME_CD, EDITION_KEY, EDITION_LABEL,
                   VALID_START_DATE, VALID_END_DATE
            FROM {SCHEMA}.TCA_HS_EDITION ORDER BY HS_EDITION_ID
        """)
        hs_codes = select_rows(connection, f"""
            SELECT H.TERRITORY_KIND_CD, H.TERRITORY_ID, H.HS_EDITION_ID, E.SCHEME_CD, E.EDITION_LABEL,
                   E.VALID_START_DATE AS EDITION_START, E.VALID_END_DATE AS EDITION_END,
                   H.HS_CD, LENGTH(H.HS_CD) AS HS_CD_LENGTH, H.PARENT_HS_CD, H.NM_KO, H.NM_EN,
                   H.VALID_START_DATE, H.VALID_END_DATE
            {edition_from} ORDER BY H.HS_EDITION_ID, H.HS_CD
        """)
        korean_editions = [row for row in editions if row["SCHEME_CD"] == "KOREAN_HSK"]
        active = [row for row in korean_editions
                  if (row.get("VALID_START_DATE") or "") <= "20261221" <= (row.get("VALID_END_DATE") or "99999999")]
        current = max(active or korean_editions, key=lambda row: row.get("VALID_START_DATE") or "", default=None)
        current_key = ((current["TERRITORY_KIND_CD"], current["TERRITORY_ID"], current["HS_EDITION_ID"])
                       if current else None)
        evd_artifacts_rows = select_rows(connection, f"""
            SELECT DISTINCT TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, SOURCE_ARTIFACT_ID
            FROM {SCHEMA}.TCA_HS_CD_EVD
            ORDER BY TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, SOURCE_ARTIFACT_ID
        """)
        artifacts_by_code = defaultdict(list)
        for row in evd_artifacts_rows:
            artifacts_by_code[(row["TERRITORY_KIND_CD"], row["TERRITORY_ID"], row["HS_EDITION_ID"], row["HS_CD"])].append(row["SOURCE_ARTIFACT_ID"])
        for row in hs_codes:
            key = (row["TERRITORY_KIND_CD"], row["TERRITORY_ID"], row["HS_EDITION_ID"])
            row["CURRENT_EDITION_YN"] = "Y" if row["SCHEME_CD"] == "KOREAN_HSK" and key == current_key else "N"
            code_key = (*key, row["HS_CD"])
            row["EVD_ARTIFACT_IDS"] = ",".join(artifacts_by_code.get(code_key, []))

        common_codes = select_rows(connection, f"""
            SELECT C.CMN_CD_GRP_ID, G.CMN_CD_GRP_NM, C.CMN_CD, C.CMN_CD_NM, C.CMN_CD_DESC,
                   C.SORT_NO, C.VALID_START_DATE, C.VALID_END_DATE
            {common_from} ORDER BY C.CMN_CD_GRP_ID, C.SORT_NO, C.CMN_CD
        """)
        usage = select_rows(connection, f"""
            SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD, U.USAGE_NO, U.LOAD_STATE_CD, U.DATA_USAGE_CD,
                   A.RELEASE_KEY, A.SOURCE_AS_OF, T.SQL_ALLOWED, T.RAG_ALLOWED, T.EMBEDDING_ALLOWED,
                   A.FILE_NM, A.DATA_SOURCE_ID, U.USAGE_REASON, U.USAGE_COND
            {usage_from} ORDER BY U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD, U.USAGE_NO
        """)

        # 각 CSV와 같은 FROM/WHERE 조건을 가진 COUNT(*)를 같은 읽기 전용 트랜잭션에서 실행한다.
        sql_counts = {
            "01_clsf_dcsn.csv": count_query(connection, dcsn_from),
            "02_clsf_dcsn_item.csv": count_query(connection, item_from),
            "03_clsf_dcsn_evd.csv": count_query(connection, evd_from),
            "04_doc.csv": count_query(connection, doc_from),
            "05_doc_loc.csv": count_query(connection, loc_from),
            "06_rule_units.csv": count_query(connection, unit_from),
            "07_sem_chunks.csv": count_query(connection, chunk_from),
            "08_hs_edition.csv": count_query(connection, f"FROM {SCHEMA}.TCA_HS_EDITION"),
            "09_hs_cd.csv": count_query(connection, edition_from),
            "10_cmn_cd.csv": count_query(connection, common_from),
            "11_data_usage.csv": count_query(connection, usage_from),
        }
    finally:
        connection.rollback()
        connection.close()

    file_rows = {
        "01_clsf_dcsn.csv": decisions,
        "02_clsf_dcsn_item.csv": items,
        "03_clsf_dcsn_evd.csv": evidence,
        "04_doc.csv": documents,
        "05_doc_loc.csv": locations,
        "06_rule_units.csv": unit_rows,
        "07_sem_chunks.csv": chunks,
        "08_hs_edition.csv": editions,
        "09_hs_cd.csv": hs_codes,
        "10_cmn_cd.csv": common_codes,
        "11_data_usage.csv": usage,
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_manifest = {}
    for filename, rows in file_rows.items():
        columns = list(rows[0]) if rows else {
            "01_clsf_dcsn.csv": ["CLSF_DCSN_ID", "CUSTOMS_TERRITORY_KIND_CD", "CUSTOMS_TERRITORY_ID", "DATA_SOURCE_ID", "DCSN_KEY", "DCSN_KIND_CD", "NOTICE_ENTRY_NO", "GOODS_NO", "GOODS_UNIT_CD", "DCSN_REF_NO", "PRIOR_REF_NO", "MEETING_LABEL", "AGENCY_NM", "DECIDED_ON", "DCSN_STATUS_CD", "SUCCESSOR_ENTRY_RAW", "ITEM_NM", "GOODS_FORM_CD", "HEADING_RESULT_CD", "REVIEW_STATE", "APPLY_RULE_TEXT", "GOODS_DESC", "DCSN_REASON", "PUBLISHED_ON", "STATUS_CHANGED_ON", "VALID_START_DATE", "VALID_END_DATE"],
            "02_clsf_dcsn_item.csv": ["CLSF_DCSN_ID", "ITEM_NO", "TERRITORY_KIND_CD", "TERRITORY_ID", "HS_EDITION_ID", "HS_CD", "ITEM_SCOPE_CD", "COMPONENT_NO", "ALTERNATIVE_NO", "CD_ROLE_CD", "COMPONENT_NM", "ROLE_CD", "HS_CD_RAW", "CD_BASIS_RAW", "HS6_CD", "CURRENT_MATCH_CD", "COMPONENT_DESC", "CONDITION_TEXT", "BASIS_TEXT"],
            "03_clsf_dcsn_evd.csv": ["CLSF_DCSN_ID", "EVD_NO", "ITEM_NO", "DOC_ID", "LOC_NO", "EVD_ROLE", "SOURCE_ARTIFACT_ID", "PAGE_NO", "LOC_KIND", "SOURCE_LOCATOR", "START_OFFSET", "END_OFFSET", "LOCATION_BODY"],
            "04_doc.csv": ["DOC_ID", "DATA_SOURCE_ID", "DOC_KEY", "DOC_KIND", "TITLE", "ISSUER_NM", "CANONICAL_URL", "SOURCE_REVISION_REF", "EVENT_DATE", "SOURCE_UPDATED_AT", "BODY_HASH", "EXTRACTION_VERSION", "PROCESS_STATE", "PROMULGATED_DATE", "VALID_START_DATE", "VALID_END_DATE", "BODY_LENGTH"],
            "05_doc_loc.csv": ["DOC_ID", "LOC_NO", "PARENT_LOC_NO", "SOURCE_ARTIFACT_ID", "PAGE_NO", "LOC_KIND", "SOURCE_LOCATOR", "START_OFFSET", "END_OFFSET", "VALID_START_DATE", "VALID_END_DATE", "DOC_KIND", "LOC_BODY"],
            "06_rule_units.csv": ["DOC_ID", "LOC_NO", "LOC_KIND", "UNIT_LOCATOR", "PAGE_NO", "START_OFFSET", "END_OFFSET", "SOURCE_ARTIFACT_ID", "UNIT_BODY", "CHUNK_COUNT", "CHUNK_NOS", "UNIT_TEXT_FROM_CHUNKS"],
            "07_sem_chunks.csv": ["DOC_ID", "SEM_CHUNK_NO", "DOC_KIND", "START_OFFSET", "END_OFFSET", "TOKEN_COUNT", "FIRST_LOC_NO", "LAST_LOC_NO", "FIRST_LOCATOR", "LAST_LOCATOR", "UNIT_LOCATOR", "CLSF_DCSN_ID", "SOURCE_ARTIFACT_ID", "CHUNK_BODY"],
            "08_hs_edition.csv": ["TERRITORY_KIND_CD", "TERRITORY_ID", "HS_EDITION_ID", "SCHEME_CD", "EDITION_KEY", "EDITION_LABEL", "VALID_START_DATE", "VALID_END_DATE"],
            "09_hs_cd.csv": ["TERRITORY_KIND_CD", "TERRITORY_ID", "HS_EDITION_ID", "SCHEME_CD", "EDITION_LABEL", "EDITION_START", "EDITION_END", "HS_CD", "HS_CD_LENGTH", "PARENT_HS_CD", "NM_KO", "NM_EN", "VALID_START_DATE", "VALID_END_DATE", "CURRENT_EDITION_YN", "EVD_ARTIFACT_IDS"],
            "10_cmn_cd.csv": ["CMN_CD_GRP_ID", "CMN_CD_GRP_NM", "CMN_CD", "CMN_CD_NM", "CMN_CD_DESC", "SORT_NO", "VALID_START_DATE", "VALID_END_DATE"],
            "11_data_usage.csv": ["SOURCE_ARTIFACT_ID", "DATA_KIND_CD", "USAGE_NO", "LOAD_STATE_CD", "DATA_USAGE_CD", "RELEASE_KEY", "SOURCE_AS_OF", "SQL_ALLOWED", "RAG_ALLOWED", "EMBEDDING_ALLOWED", "FILE_NM", "DATA_SOURCE_ID", "USAGE_REASON", "USAGE_COND"],
        }[filename]
        path = OUTPUT_DIR / filename
        write_csv(path, rows, columns)
        csv_rows = csv_row_count(path)
        csv_manifest[filename] = {
            "row_count": csv_rows,
            "select_count": sql_counts[filename],
            "expected_row_count": EXPECTED_ROWS.get(filename),
            "expected_count_match": filename not in EXPECTED_ROWS or csv_rows == EXPECTED_ROWS[filename],
            "count_match": csv_rows == sql_counts[filename],
            "columns": columns,
            "sha256": file_hash(path),
        }

    full_dir = OUTPUT_DIR / "docs_full"
    full_dir.mkdir(parents=True, exist_ok=True)
    full_docs = {}
    for doc_id, body in bodies.items():
        path = full_dir / f"{doc_id}.txt"
        path.write_text(body, encoding="utf-8", newline="")
        full_docs[path.name] = {"char_count": len(body), "sha256": file_hash(path)}

    decision_ids = {str(row["CLSF_DCSN_ID"]) for row in decisions}
    item_ids = {str(row["CLSF_DCSN_ID"]) for row in items}
    evidence_ids = {str(row["CLSF_DCSN_ID"]) for row in evidence}
    evd_roles = Counter(str(row["CLSF_DCSN_ID"]) for row in evidence if row["EVD_ROLE"] == "DECISION_TEXT")
    rule_units_by_doc = defaultdict(list)
    for unit in unit_rows:
        rule_units_by_doc[unit["DOC_ID"]].append(unit)
    uncovered = 0
    multiply_covered = 0
    for chunk in chunks:
        if chunk["DOC_KIND"] != "CLASSIFICATION_RULE":
            continue
        owners = sum(unit["START_OFFSET"] <= chunk["START_OFFSET"] < unit["END_OFFSET"]
                     for unit in rule_units_by_doc[chunk["DOC_ID"]])
        uncovered += owners == 0
        multiply_covered += owners > 1

    prefix_lengths = [chars(row["LOCATION_BODY"]) for row in evidence]
    count_checks = {name: {"csv_rows": data["row_count"], "select_count": data["select_count"],
                           "passed": data["count_match"]} for name, data in csv_manifest.items()}
    manifest = {
        "extracted_at": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
        "database": {"user": identity["USER_NAME"], "db_unique_name": identity["DB_UNIQUE_NAME"]},
        "files": csv_manifest,
        "documents_full": full_docs,
        "validation": {
            "csv_count_equals_select_count": all(check["passed"] for check in count_checks.values()),
            "file_row_counts": count_checks,
            "item_decision_ids_all_in_decisions": len(item_ids - decision_ids) == 0,
            "item_decision_ids_missing_count": len(item_ids - decision_ids),
            "evidence_decision_ids_all_in_decisions": len(evidence_ids - decision_ids) == 0,
            "evidence_decision_ids_missing_count": len(evidence_ids - decision_ids),
            "decision_text_evidence_exactly_one_per_decision": sum(evd_roles.get(key, 0) == 1 for key in decision_ids) == len(decision_ids),
            "decision_text_evidence_zero_count": sum(evd_roles.get(key, 0) == 0 for key in decision_ids),
            "decision_text_evidence_multiple_count": sum(evd_roles.get(key, 0) > 1 for key in decision_ids),
            "rule_chunks_without_unit_count": uncovered,
            "rule_chunks_in_multiple_units_count": multiply_covered,
            "doc_loc_prefix_matches_oracle_count": len(locations),
            "doc_loc_prefix_mismatch_count": 0,
        },
        "distribution": {
            "01_dcsn_kind_cd": count_values(decisions, "DCSN_KIND_CD"),
            "01_dcsn_status_cd": count_values(decisions, "DCSN_STATUS_CD"),
            "01_heading_result_cd": count_values(decisions, "HEADING_RESULT_CD"),
            "01_goods_form_cd": count_values(decisions, "GOODS_FORM_CD"),
            "01_review_state": count_values(decisions, "REVIEW_STATE"),
            "02_cd_role_cd": count_values(items, "CD_ROLE_CD"),
            "02_item_scope_cd": count_values(items, "ITEM_SCOPE_CD"),
            "02_current_match_cd": count_values(items, "CURRENT_MATCH_CD"),
            "05_doc_kind_by_loc_kind": dict(sorted(Counter(f"{row['DOC_KIND']}×{row['LOC_KIND']}" for row in locations).items())),
            "06_rule_unit_count": len(unit_rows),
            "06_first_10_unit_locators": [row["UNIT_LOCATOR"] for row in unit_rows[:10]],
            "09_edition_counts": dict(sorted(Counter(row["HS_EDITION_ID"] for row in hs_codes).items())),
            "09_hs_cd_length_counts": dict(sorted(Counter(str(row["HS_CD_LENGTH"]) for row in hs_codes).items())),
            "03_location_body_length_min": min(prefix_lengths, default=0),
            "03_location_body_length_max": max(prefix_lengths, default=0),
        },
    }
    manifest_path = OUTPUT_DIR / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    failed_counts = [name for name, data in csv_manifest.items() if not data["count_match"]]
    if failed_counts:
        raise RuntimeError(f"CSV와 SELECT COUNT(*)가 다른 파일: {', '.join(failed_counts)}")
    warnings = [f"{name}: 예상 {EXPECTED_ROWS[name]}행, 실제 {data['row_count']}행"
                for name, data in csv_manifest.items() if name in EXPECTED_ROWS and not data["expected_count_match"]]
    print(json.dumps({"manifest": str(manifest_path), "rows": {name: data["row_count"] for name, data in csv_manifest.items()},
                      "expected_count_warnings": warnings, "validation": manifest["validation"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OffsetMismatchError as error:
        print(f"추출 중단: CLOB 위치 검증 불일치 {len(error.mismatches)}건; 예시 DOC_ID/LOC_NO={error.mismatches[:10]}",
              file=sys.stderr)
        raise SystemExit(1)
    except Exception as error:
        print(f"추출 실패: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(1)
