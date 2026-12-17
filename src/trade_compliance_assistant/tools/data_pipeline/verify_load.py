"""적재 결과를 원천 파일과 대조하고 관계·벡터를 읽기 전용으로 검사합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.verify_load
모든 검사가 통과하면 종료 코드 0.
"""

import sys                                                                                                                         # 최종 검사 결과를 표준 출력과 프로세스 종료 코드로 전달

from . import source_catalog as catalog
from .build_chunks import CHUNK_POLICY_KEY, all_chunks
from .document_parsers import parse_notice, parse_schedule
from .load_documents import build_decisions
from .load_reference_data import build_hs_rows, read_countries, read_hs_codes
from .load_tariff_data import read_country_rates, read_gzip
from .tariff_rate_parser import parse_korean_rate, parse_rate
from .tca_support import SCHEMA, open_connection, sha256_text

# 원천 파서와 적재기의 변환 함수를 재사용해 기대치를 계산한 후 Oracle 적재값과 대조한다.
# build_chunks는 import 때 토크나이저를 초기화할 수 있으므로 정적 검증에서는 이 모듈을 가져오지 않는다.

S = SCHEMA                                                                                                                         # 검증 SQL에 사용할 TCA 업무 스키마 별칭


# ==============================================================
# 원천 파일에서 DB 테이블별 기대 행 수 구성
# ==============================================================
def expected_counts() -> dict[str, int]:
    """로컬 원천 파일을 기존 파서·청크 빌더로 처리해 테이블별 기대 행 수를 계산한다."""
    code_rows, evidence_rows, _ = build_hs_rows(read_hs_codes())                                                                   # HS 코드·근거 예상 행을 기존 원천 파서로 계산
    rates, _ = read_country_rates()                                                                                                # 국가별 관세율 원천 레코드 로딩
    korean = list(read_gzip("kr_import_tariff_rates.csv.gz"))                                                                      # 국내 관세 CSV 압축본의 레코드를 메모리 목록으로 읽음
    national = {(row["importer"], row["national_code"]) for row in rates}                                                          # 국가별 관세 자료에서 별도 국가 코드 집합 구성
    components = sum(len(parse_rate(r["importer"], r["rate_raw"])["components"]) for r in rates)                                   # 국가별 세율 해석 결과의 구성요소 수 합산
    components += sum(len(parse_korean_rate(r["rate_percent"], r["unit_tax_amount"], r["base_price_amount"])
                          ["components"]) for r in korean)
    notice, schedule = parse_notice(catalog.NOTICE_FILE), parse_schedule(catalog.SCHEDULE_FILE)                                    # PDF·HWP 문서 파싱 결과 생성
    decisions = build_decisions(notice)                                                                                            # 목차 기반 분류 결정 예상 목록 작성
    return {                                                                                                                       # 원천 처리 결과를 Oracle 테이블별 예상 건수로 변환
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


# ==============================================================
# 읽기 전용 적재 결과 검증을 실행
# ==============================================================
def main() -> None:
    """행 수, 부모·자식 관계, 벡터 차원·자기 검색 및 대표 원문 추적을 검사한다.

    접속 후 트랜잭션을 READ ONLY로 설정하고 SELECT만 실행한다. 저장된 임베딩으로 자기 자신을
    검색하므로 임베딩 API 호출은 없다. 마지막 rollback은 조회 트랜잭션을 닫는 정리 동작이다.
    """
    sys.stdout.reconfigure(encoding="utf-8")                                                                                       # Windows 콘솔에서도 한글 검사 결과가 깨지지 않도록 출력 인코딩 지정
    failures = 0                                                                                                                   # 통과하지 못한 검사 수 누적

                                                                                                                                   # 내부 함수는 각 검사 결과를 같은 형식으로 출력하고 바깥 함수의 실패 누계를 갱신한다.
    def report(ok: bool, text: str) -> None:
        nonlocal failures                                                                                                          # 내부 함수가 외부 main의 실패 누계를 갱신하도록 선언
        failures += not ok                                                                                                         # bool은 정수로 취급되어 실패일 때 1 증가
        print(f"{'통과' if ok else '실패'}  {text}")                                                                                   # 검사별 상태와 설명을 한 줄로 출력

    expected = expected_counts()                                                                                                   # 로컬 원천 파일 기반 기대 행 수 계산

    with open_connection() as connection:
        cursor = connection.cursor()                                                                                               # Oracle 읽기 전용 검증 쿼리에 사용할 Cursor
        cursor.execute("SET TRANSACTION READ ONLY")                                                                                # 이후 조회 트랜잭션에서 데이터 변경을 차단

        def one(sql: str, **binds) -> tuple | None:
            cursor.execute(sql, binds)                                                                                             # SQL과 바인드를 실행
            return cursor.fetchone()                                                                                               # 단일 행 결과를 호출부로 반환

        print("[원천 대비 행 수]")

        for table, count in expected.items():                                                                                      # 각 테이블의 원천 기반 기대 행 수와 DB 값 비교
            actual = one(f"SELECT COUNT(*) FROM {S}.{table}")[0]                                                                   # Oracle 대상 테이블의 현재 행 수 조회
            report(actual == count, f"{table}: DB {actual:,} / 원천 {count:,}")                                                      # 일치 여부를 검사 누계에 반영
        print("[관계·벡터]")

        for name, sql in ZERO_QUERIES.items():                                                                                     # 0건이어야 하는 데이터 무결성 조회를 차례로 실행
            actual = one(sql)[0]                                                                                                   # 해당 정책 위반·연결 누락 건수 조회
            report(actual == 0, f"{name}: {actual}")                                                                               # 위반 건수가 없을 때만 통과

                                                                                                                                   # 저장한 벡터로 검색하면 자기 자신이 1위여야 한다 (API 호출 없음)
        cursor.execute(f"SELECT DOCUMENT_ID, VERSION_NO, CHUNK_NO FROM {S}.TCA_DOCUMENT_CHUNK "
                       "WHERE CHUNK_POLICY_KEY = :p ORDER BY DBMS_RANDOM.VALUE FETCH FIRST 10 ROWS ONLY",
                       p=CHUNK_POLICY_KEY)
        samples, hits = cursor.fetchall(), 0                                                                                       # 임의 10개 청크 식별자와 자기 자신 검색 성공 수

        for document, version, chunk in samples:                                                                                   # 선택된 청크를 임베딩 입력 없이 저장 벡터끼리 비교
            distance = one(
                f"WITH q AS (SELECT EMBEDDING FROM {S}.TCA_DOCUMENT_CHUNK WHERE DOCUMENT_ID = :d AND VERSION_NO = :v "
                "AND CHUNK_POLICY_KEY = :p AND CHUNK_NO = :c) "
                f"SELECT x.DOCUMENT_ID, x.CHUNK_NO FROM {S}.TCA_DOCUMENT_CHUNK x, q "
                "ORDER BY VECTOR_DISTANCE(x.EMBEDDING, q.EMBEDDING, COSINE) FETCH FIRST 1 ROWS ONLY",
                d=document, v=version, p=CHUNK_POLICY_KEY, c=chunk)
            hits += distance == (document, chunk)                                                                                  # 최근접 결과의 문서·청크가 검색 대상과 같은지 집계
        report(hits == len(samples) == 10, f"벡터 자기 검색 1위: {hits}/{len(samples)}")

        print("[원천 추적]")
        row = one(f"SELECT LOCATION_BODY, LOCATION_BODY_HASH FROM {S}.TCA_DOCUMENT_LOCATION l WHERE SOURCE_LOCATOR = :s",
                  s="연번 193 (233쪽)")
        body = row[0].read() if row else ""                                                                                        # CLOB 객체는 문자열로 읽고 행이 없으면 빈 문자열로 검사 준비
        report(bool(row) and sha256_text(body) == row[1] and "8708.99-9000" in body, "연번 193 원문 → 위치·해시 일치")
        cursor.execute(
            f"SELECT NVL(t.AGREEMENT_LABEL, t.RATE_KIND_CODE), t.RATE_EXPRESSION FROM {S}.TCA_TARIFF_ENTRY t "
            f"JOIN {S}.TCA_CUSTOMS_TERRITORY x ON x.CUSTOMS_TERRITORY_ID = t.IMPORT_CUSTOMS_TERRITORY_ID "
            "WHERE x.TERRITORY_CODE = 'VNM' AND t.NATIONAL_CODE_RAW = '33049990' AND t.ROW_NO = 4498")                             # 베트남 특정 원천 코드·행의 관세율 표현 조회
        rates = {kind: str(expression) for kind, expression in
                 ((kind, value.read() if hasattr(value, "read") else value) for kind, value in cursor.fetchall())}
        report("18%" in rates.values() and "12%" in rates.values(), f"베트남 33049990 (원천 4498행): {rates}")                           # 두 대표 세율 값이 저장 데이터에서 보이는지 검사
        connection.rollback()                                                                                                      # 읽기 전용 조회 트랜잭션을 종료
    print("전체 통과" if not failures else f"실패 {failures}건")
    raise SystemExit(1 if failures else 0)                                                                                         # 검사 실패가 있으면 비정상 종료 코드를 반환


if __name__ == "__main__":
    main()
