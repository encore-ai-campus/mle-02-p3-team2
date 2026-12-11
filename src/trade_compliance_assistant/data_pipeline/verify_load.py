"""적재 결과를 원천 파일과 대조하고 관계·벡터를 읽기 전용으로 검사합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.verify_load
모든 검사가 통과하면 종료 코드 0.
"""

import sys

from . import source_catalog as catalog
from .build_chunks import CHUNK_POLICY_KEY, all_chunks
from .document_parsers import parse_notice, parse_schedule
from .load_documents import build_decisions
from .load_reference_data import build_hs_rows, read_countries, read_hs_codes
from .load_tariff_data import read_country_rates, read_gzip
from .tariff_rate_parser import parse_korean_rate, parse_rate
from .tca_support import SCHEMA, open_connection, sha256_text

S = SCHEMA


def expected_counts() -> dict[str, int]:
    """원천 파일에서 다시 계산한 기대 행 수."""
    code_rows, evidence_rows, _ = build_hs_rows(read_hs_codes())
    rates, _ = read_country_rates()
    korean = list(read_gzip("kr_import_tariff_rates.csv.gz"))
    national = {(row["importer"], row["national_code"]) for row in rates}
    components = sum(len(parse_rate(r["importer"], r["rate_raw"])["components"]) for r in rates)
    components += sum(len(parse_korean_rate(r["rate_percent"], r["unit_tax_amount"], r["base_price_amount"])
                          ["components"]) for r in korean)
    notice, schedule = parse_notice(catalog.NOTICE_FILE), parse_schedule(catalog.SCHEDULE_FILE)
    decisions = build_decisions(notice)
    return {
        "TCA_COUNTRY": len(read_countries()),
        "TCA_CUSTOMS_TERRITORY": 12,
        "TCA_HS_CODE": len(code_rows) + len(national),
        "TCA_HS_CODE_EVIDENCE": len(evidence_rows) + len(national),
        "TCA_TARIFF_ENTRY": len(rates) + len(korean),
        "TCA_TARIFF_COMPONENT": components,
        "TCA_DOCUMENT": 2,
        "TCA_DOCUMENT_VERSION": 2,
        "TCA_DOCUMENT_LOCATION": len(notice["locations"]) + len(schedule["locations"]),
        "TCA_CLASSIFICATION_DECISION": len(decisions),
        "TCA_CLASSIFICATION_DECISION_ITEM": sum(len(d["previous"]) + len(d["decided"]) for d in decisions),
        "TCA_CLASSIFICATION_DECISION_EVIDENCE": len(decisions),
        "TCA_DOCUMENT_CHUNK": sum(len(chunks) for chunks in all_chunks().values()),
    }


# 이름 -> 결과가 0 이어야 하는 조회
ZERO_QUERIES = {
    "임베딩 없는 청크": f"SELECT COUNT(*) FROM {S}.TCA_DOCUMENT_CHUNK WHERE EMBEDDING IS NULL",
    "차원이 1536 이 아닌 벡터": f"SELECT COUNT(*) FROM {S}.TCA_DOCUMENT_CHUNK WHERE VECTOR_DIMENSION_COUNT(EMBEDDING) <> 1536",
    "근거 없는 결정": f"SELECT COUNT(*) FROM {S}.TCA_CLASSIFICATION_DECISION d WHERE NOT EXISTS "
                f"(SELECT 1 FROM {S}.TCA_CLASSIFICATION_DECISION_EVIDENCE e "
                "WHERE e.CLASSIFICATION_DECISION_ID = d.CLASSIFICATION_DECISION_ID)",
    "사람 검증 없이 단일·복수를 확정한 결정":
        f"SELECT COUNT(*) FROM {S}.TCA_CLASSIFICATION_DECISION WHERE HEADING_RESULT_CODE <> 'UNVERIFIED'",
    "근거 없는 HS 코드": f"SELECT COUNT(*) FROM {S}.TCA_HS_CODE c WHERE NOT EXISTS (SELECT 1 FROM {S}.TCA_HS_CODE_EVIDENCE e "
                   "WHERE e.HS_EDITION_ID = c.HS_EDITION_ID AND e.HS_CODE = c.HS_CODE)",
    "HS 코드에 연결되지 않는 세율": f"SELECT COUNT(*) FROM {S}.TCA_TARIFF_ENTRY t WHERE t.HS_CODE IS NOT NULL AND NOT EXISTS "
                        f"(SELECT 1 FROM {S}.TCA_HS_CODE c WHERE c.HS_EDITION_ID = t.HS_EDITION_ID AND c.HS_CODE = t.HS_CODE)",
    "구성 요소가 있어야 하는데 없는 세율":
        f"SELECT COUNT(*) FROM {S}.TCA_TARIFF_ENTRY t WHERE t.RATE_FORM_CODE IN ('AD_VALOREM','SPECIFIC','COMPOUND') "
        f"AND NOT EXISTS (SELECT 1 FROM {S}.TCA_TARIFF_COMPONENT c WHERE c.TARIFF_ENTRY_ID = t.TARIFF_ENTRY_ID)",
    "부모 세율이 없는 구성 요소":
        f"SELECT COUNT(*) FROM {S}.TCA_TARIFF_COMPONENT c WHERE NOT EXISTS "
        f"(SELECT 1 FROM {S}.TCA_TARIFF_ENTRY t WHERE t.TARIFF_ENTRY_ID = c.TARIFF_ENTRY_ID)",
    "문서 전문과 다른 청크":
        f"SELECT COUNT(*) FROM {S}.TCA_DOCUMENT_CHUNK c JOIN {S}.TCA_DOCUMENT_VERSION v "
        "ON v.DOCUMENT_ID = c.DOCUMENT_ID AND v.VERSION_NO = c.VERSION_NO "
        "WHERE DBMS_LOB.COMPARE(c.CHUNK_BODY, SUBSTR(v.EXTRACTED_BODY, c.START_OFFSET + 1, c.END_OFFSET - c.START_OFFSET)) <> 0",
    "위치를 찾을 수 없는 청크":
        f"SELECT COUNT(*) FROM {S}.TCA_DOCUMENT_CHUNK c WHERE NOT EXISTS (SELECT 1 FROM {S}.TCA_DOCUMENT_LOCATION l "
        "WHERE l.DOCUMENT_ID = c.DOCUMENT_ID AND l.VERSION_NO = c.VERSION_NO AND l.LOCATION_NO = c.FIRST_LOCATION_NO)",
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    failures = 0

    def report(ok: bool, text: str) -> None:
        nonlocal failures
        failures += not ok
        print(f"{'통과' if ok else '실패'}  {text}")

    expected = expected_counts()

    with open_connection() as connection:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")

        def one(sql: str, **binds):
            cursor.execute(sql, binds)
            return cursor.fetchone()

        print("[원천 대비 행 수]")

        for table, count in expected.items():
            actual = one(f"SELECT COUNT(*) FROM {S}.{table}")[0]
            report(actual == count, f"{table}: DB {actual:,} / 원천 {count:,}")
        print("[관계·벡터]")

        for name, sql in ZERO_QUERIES.items():
            actual = one(sql)[0]
            report(actual == 0, f"{name}: {actual}")

        # 저장한 벡터로 검색하면 자기 자신이 1위여야 한다 (API 호출 없음)
        cursor.execute(f"SELECT DOCUMENT_ID, VERSION_NO, CHUNK_NO FROM {S}.TCA_DOCUMENT_CHUNK "
                       "WHERE CHUNK_POLICY_KEY = :p ORDER BY DBMS_RANDOM.VALUE FETCH FIRST 10 ROWS ONLY",
                       p=CHUNK_POLICY_KEY)
        samples, hits = cursor.fetchall(), 0

        for document, version, chunk in samples:
            distance = one(
                f"WITH q AS (SELECT EMBEDDING FROM {S}.TCA_DOCUMENT_CHUNK WHERE DOCUMENT_ID = :d AND VERSION_NO = :v "
                "AND CHUNK_POLICY_KEY = :p AND CHUNK_NO = :c) "
                f"SELECT x.DOCUMENT_ID, x.CHUNK_NO FROM {S}.TCA_DOCUMENT_CHUNK x, q "
                "ORDER BY VECTOR_DISTANCE(x.EMBEDDING, q.EMBEDDING, COSINE) FETCH FIRST 1 ROWS ONLY",
                d=document, v=version, p=CHUNK_POLICY_KEY, c=chunk)
            hits += distance == (document, chunk)
        report(hits == len(samples) == 10, f"벡터 자기 검색 1위: {hits}/{len(samples)}")

        print("[원천 추적]")
        row = one(f"SELECT LOCATION_BODY, LOCATION_BODY_HASH FROM {S}.TCA_DOCUMENT_LOCATION l WHERE SOURCE_LOCATOR = :s",
                  s="연번 193 (233쪽)")
        body = row[0].read() if row else ""
        report(bool(row) and sha256_text(body) == row[1] and "8708.99-9000" in body, "연번 193 원문 → 위치·해시 일치")
        cursor.execute(
            f"SELECT NVL(t.AGREEMENT_LABEL, t.RATE_KIND_CODE), t.RATE_EXPRESSION FROM {S}.TCA_TARIFF_ENTRY t "
            f"JOIN {S}.TCA_CUSTOMS_TERRITORY x ON x.CUSTOMS_TERRITORY_ID = t.IMPORT_CUSTOMS_TERRITORY_ID "
            "WHERE x.TERRITORY_CODE = 'VNM' AND t.NATIONAL_CODE_RAW = '33049990' AND t.ROW_NO = 4498")
        rates = {kind: str(expression) for kind, expression in
                 ((kind, value.read() if hasattr(value, "read") else value) for kind, value in cursor.fetchall())}
        report("18%" in rates.values() and "12%" in rates.values(), f"베트남 33049990 (원천 4498행): {rates}")
        connection.rollback()
    print("전체 통과" if not failures else f"실패 {failures}건")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
