"""PostgreSQL 과 Oracle 의 무역 데이터를 모든 행·모든 컬럼에서 대조합니다 (둘 다 읽기만).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.verify_migration

PK 로 행을 짝지어 비교하므로 건수, PK, NULL, 세율 숫자와 rate_raw 원문, 한글, 날짜, 일시(마이크로초)가 함께 확인됩니다.
"""

import argparse

import oracledb

from . import postgres_source
from .migrate_from_postgres import BATCH_SIZE, target_name
from .oracle_connection import connect


def read_rows(rows, columns: list[dict], key: list[str]) -> dict[tuple, tuple]:
    """PK -> 컬럼별 값의 해시 (메모리를 줄이려고 값 대신 해시를 보관)."""
    names = [column["name"] for column in columns]
    positions = [names.index(name) for name in key]
    found = {}

    for row in rows:
        values = [postgres_source.comparable(value, column["type"]) for value, column in zip(row, columns)]
        found[tuple(values[position] for position in positions)] = tuple(hash(value) for value in values)
    return found


def compare_table(source, target, table: str) -> dict:
    columns = postgres_source.columns_of(source, table)
    key = postgres_source.primary_key_of(source, table)
    names = ", ".join(column["name"] for column in columns)

    with source.cursor(name=f"verify_{table}") as reader:
        reader.itersize = BATCH_SIZE
        reader.execute(f"SELECT {names} FROM {postgres_source.SOURCE_SCHEMA}.{table}")
        expected = read_rows(reader, columns, key)
    selected = ", ".join(
        f"SYS_EXTRACT_UTC({column['name'].upper()})" if column["type"] == "timestamp with time zone"
        else column["name"].upper() for column in columns)

    with target.cursor() as cursor:
        cursor.arraysize = cursor.prefetchrows = BATCH_SIZE
        cursor.execute(f"SELECT {selected} FROM {target_name(table)}")
        actual = read_rows(cursor, columns, key)
    differences: dict[str, int] = {}

    for identity in expected.keys() & actual.keys():

        for column, before, after in zip(columns, expected[identity], actual[identity]):

            if before != after:
                differences[column["name"]] = differences.get(column["name"], 0) + 1
    return {"postgres": len(expected), "oracle": len(actual), "missing": len(expected.keys() - actual.keys()),
            "extra": len(actual.keys() - expected.keys()), "differences": differences}


def main() -> None:
    parser = argparse.ArgumentParser(description="PostgreSQL ↔ Oracle 무역 데이터 전수 대조")
    parser.add_argument("--tables", nargs="*", choices=postgres_source.TABLES, help="일부 테이블만")
    args = parser.parse_args()
    oracledb.defaults.fetch_decimals = True                          # 숫자를 float 로 바꾸지 않고 비교
    passed, total = True, 0

    with postgres_source.connect() as source, connect() as target:

        for table in args.tables or postgres_source.TABLES:
            result = compare_table(source, target, table)
            same = not (result["missing"] or result["extra"] or result["differences"])
            passed &= same
            total += result["oracle"]
            print(f"{table:<34} PostgreSQL {result['postgres']:>8,} · Oracle {result['oracle']:>8,} · "
                  f"누락 {result['missing']:,} · 초과 {result['extra']:,} · 값 다름 {result['differences'] or 0}", flush=True)
    print(f"Oracle 합계 {total:,}행 · 결과: {'일치' if passed else '불일치'}")
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
