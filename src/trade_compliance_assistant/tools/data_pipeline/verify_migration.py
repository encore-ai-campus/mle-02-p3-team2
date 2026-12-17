"""PostgreSQL 과 Oracle 의 무역 데이터를 모든 행·모든 컬럼에서 대조합니다 (둘 다 읽기만).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.verify_migration

PK 로 행을 짝지어 비교하므로 건수, PK, NULL, 세율 숫자와 rate_raw 원문, 한글, 날짜, 일시(마이크로초)가 함께 확인됩니다.
"""

import argparse                                                                                                          # 전체 또는 일부 테이블 검증 선택 옵션 처리
from collections.abc import Iterable                                                                                     # 행 반복 입력 타입 표기

import oracledb
import psycopg                                                                                                           # PostgreSQL 연결 타입 표기

from . import postgres_source
from .migrate_from_postgres import BATCH_SIZE, target_name
from .oracle_connection import connect

# PostgreSQL 원천과 Oracle 대상을 각 전용 연결 함수로 조회한다.
# 배치 크기와 Oracle 테이블 이름 변환은 기존 이관 코드의 설정을 재사용한다.


# ==============================================================
# 읽은 행을 기본 키와 컬럼 해시로 정규화
# ==============================================================
def read_rows(rows: Iterable[tuple], columns: list[dict], key: list[str]) -> dict[tuple, tuple]:
    """행을 공통 비교 형식으로 정규화하고 PK에서 컬럼별 해시 튜플로 연결한다.

    원본 값을 계속 들고 있지 않아 메모리를 절약한다. 내장 hash 값은 같은 프로세스에서
    양쪽 조회 결과를 비교하는 용도이며 영구 체크섬이나 암호학적 무결성 값은 아니다.
    """
    names = [column["name"] for column in columns]                                                                       # 컬럼 메타데이터에서 원본 이름 순서 구성
    positions = [names.index(name) for name in key]                                                                      # 각 PK 컬럼이 행 안에서 차지하는 위치 계산
    found = {}                                                                                                           # 정규화한 PK 튜플을 컬럼별 비교용 해시 튜플에 연결

    for row in rows:                                                                                                     # 커서가 제공하는 모든 행을 컬럼 메타데이터 순서에 맞춰 처리
        values = [postgres_source.comparable(value, column["type"]) for value, column in zip(row, columns)]              # DB별 시각·숫자 표현을 비교 공통 형식으로 정규화
        found[tuple(values[position] for position in positions)] = tuple(hash(value) for value in values)                # PK로 행을 대응하고 각 컬럼의 프로세스 내 비교 해시 저장
    return found                                                                                                         # DB 원본값을 다시 보관하지 않는 비교 색인 반환


# ==============================================================
# 한 테이블의 원천·대상 행을 키 단위로 대조
# ==============================================================
def compare_table(source: psycopg.Connection, target: oracledb.Connection, table: str) -> dict:
    """한 테이블을 양쪽에서 읽어 행 수, PK 누락·초과와 컬럼 값 차이를 집계한다."""
    columns = postgres_source.columns_of(source, table)                                                                  # PostgreSQL 원본 컬럼 이름·형식·순서 확인
    key = postgres_source.primary_key_of(source, table)                                                                  # 양쪽 DB 행을 짝지을 원본 PK 컬럼 순서
    names = ", ".join(column["name"] for column in columns)                                                              # 원본 SELECT에 사용할 컬럼 목록

    with source.cursor(name=f"verify_{table}") as reader:
        reader.itersize = BATCH_SIZE                                                                                     # 서버 커서가 가져오는 행 수를 배치 설정과 맞춤
        reader.execute(f"SELECT {names} FROM {postgres_source.SOURCE_SCHEMA}.{table}")                                   # 원본 테이블의 모든 비교 컬럼 읽기
        expected = read_rows(reader, columns, key)                                                                       # PK별 정규화 해시만 메모리에 구성
    selected = ", ".join(
        f"SYS_EXTRACT_UTC({column['name'].upper()})" if column["type"] == "timestamp with time zone"
        else column["name"].upper() for column in columns)

    with target.cursor() as cursor:                                                                                      # Oracle 테이블에서 동일 컬럼 집합을 조회
        cursor.arraysize = cursor.prefetchrows = BATCH_SIZE                                                              # fetch 단위와 사전 가져오기 행 수 지정
        cursor.execute(f"SELECT {selected} FROM {target_name(table)}")                                                   # 시간대 컬럼은 UTC 추출식으로 읽도록 구성된 SELECT 실행
        actual = read_rows(cursor, columns, key)                                                                         # Oracle 행을 PostgreSQL과 같은 비교 형식으로 색인
    differences: dict[str, int] = {}                                                                                     # 컬럼별 값 불일치 행 수 누적

    for identity in expected.keys() & actual.keys():                                                                     # 양쪽에 모두 존재하는 PK에 대해서만 값 비교

        for column, before, after in zip(columns, expected[identity], actual[identity]):                                 # 같은 순서의 컬럼 이름과 해시를 짝지음

            if before != after:
                differences[column["name"]] = differences.get(column["name"], 0) + 1                                     # 불일치 컬럼의 건수 누적
    return {"postgres": len(expected), "oracle": len(actual), "missing": len(expected.keys() - actual.keys()),           # 양쪽 행 수와 PK 누락·초과 및 컬럼 차이 요약
            "extra": len(actual.keys() - expected.keys()), "differences": differences}


# ==============================================================
# 선택 테이블 또는 전체 마이그레이션 대조를 실행
# ==============================================================
def main() -> None:
    """선택 테이블 또는 전체 테이블을 대조하고 차이가 있으면 실패 종료 코드를 반환한다.

    PostgreSQL·Oracle 모두 조회만 하며 DML을 수행하지 않는다. 시간대 시각은 UTC로 정규화하고
    Decimal은 정밀도를 유지해 데이터 표현 차이와 실제 값 차이를 구분한다.
    """
    parser = argparse.ArgumentParser(description="PostgreSQL ↔ Oracle 무역 데이터 전수 대조")                                     # 비교 대상 안내
    parser.add_argument("--tables", nargs="*", choices=postgres_source.TABLES, help="일부 테이블만")                           # 지정된 일부 테이블만 또는 전체 대상 선택
    args = parser.parse_args()                                                                                           # CLI 선택값을 파싱
    oracledb.defaults.fetch_decimals = True                                                                              # 숫자를 float 로 바꾸지 않고 비교
    passed, total = True, 0                                                                                              # 전체 일치 여부와 Oracle 행 수 합계

    with postgres_source.connect() as source, connect() as target:

        for table in args.tables or postgres_source.TABLES:                                                              # 명시 목록 또는 지원 테이블 전체를 순서대로 검사
            result = compare_table(source, target, table)                                                                # 원본·대상 내용을 PK 및 컬럼별로 대조
            same = not (result["missing"] or result["extra"] or result["differences"])                                   # 행 누락·초과 및 값 차이가 모두 없어야 일치
            passed &= same                                                                                               # 어느 테이블이든 불일치하면 전체 실패 상태 보존
            total += result["oracle"]                                                                                    # 비교 완료한 대상의 Oracle 행 수 누적
            print(f"{table:<34} PostgreSQL {result['postgres']:>8,} · Oracle {result['oracle']:>8,} · "
                  f"누락 {result['missing']:,} · 초과 {result['extra']:,} · 값 다름 {result['differences'] or 0}", flush=True)
    print(f"Oracle 합계 {total:,}행 · 결과: {'일치' if passed else '불일치'}")
    raise SystemExit(0 if passed else 1)                                                                                 # 전체 비교 결과를 프로세스 종료 코드에 반영


if __name__ == "__main__":
    main()
