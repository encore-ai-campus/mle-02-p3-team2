"""PostgreSQL 의 무역 데이터를 Oracle 로 옮깁니다. 기본은 계획만 출력합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.migrate_from_postgres                  # 건수 비교 (읽기)
  uv run python -m trade_compliance_assistant.data_pipeline.migrate_from_postgres --execute        # 적재

- PK 가 Oracle 에 없는 행만 넣습니다. 중간에 끊기면 같은 명령을 다시 실행합니다.
- 기존 행은 수정·삭제하지 않습니다. 값이 다른지는 verify_migration 으로 확인합니다.
- 업무 ID 와 일시는 원본 값을 그대로 넣습니다. 계산 컬럼은 Oracle 가상 컬럼이 만듭니다.
"""

import argparse
from datetime import timezone

import oracledb

from ..simple.config import DB_SCHEMA
from . import postgres_source
from .oracle_connection import connect

BATCH_SIZE = 5000
BIND_TYPES = {"date": oracledb.DB_TYPE_DATE, "numeric": oracledb.DB_TYPE_NUMBER, "integer": oracledb.DB_TYPE_NUMBER,
              "smallint": oracledb.DB_TYPE_NUMBER, "timestamp with time zone": oracledb.DB_TYPE_TIMESTAMP}


def target_name(table: str) -> str:
    return f"{DB_SCHEMA}.TC_{table.upper()}"


def target_count(cursor, table: str) -> int | None:
    cursor.execute("SELECT COUNT(*) FROM ALL_TABLES WHERE OWNER = :OWNER AND TABLE_NAME = :NAME",
                   OWNER=DB_SCHEMA, NAME=f"TC_{table.upper()}")

    if not cursor.fetchone()[0]:
        return None
    cursor.execute(f"SELECT COUNT(*) FROM {target_name(table)}")
    return cursor.fetchone()[0]


def insert_statement(table: str, columns: list[dict]) -> str:
    # 시각은 UTC 값을 바인드하고 FROM_TZ 로 시간대를 붙인다 (그대로 넣으면 접속 세션의 시간대로 해석된다)
    values = [f"FROM_TZ(:{number}, '+00:00')" if column["type"] == "timestamp with time zone" else f":{number}"
              for number, column in enumerate(columns, start=1)]
    names = ", ".join(column["name"].upper() for column in columns)
    return f"INSERT INTO {target_name(table)} ({names}) VALUES ({', '.join(values)})"


def utc_naive(value):
    return None if value is None else value.astimezone(timezone.utc).replace(tzinfo=None)


def migrate_table(source, target, table: str) -> int:
    columns = [column for column in postgres_source.columns_of(source, table) if not column["generated"]]
    key = postgres_source.primary_key_of(source, table)
    key_positions = [[column["name"] for column in columns].index(name) for name in key]
    key_types = [columns[position]["type"] for position in key_positions]

    with target.cursor() as cursor:
        cursor.execute(f"SELECT {', '.join(name.upper() for name in key)} FROM {target_name(table)}")
        existing = {tuple(postgres_source.comparable(value, kind) for value, kind in zip(row, key_types))
                    for row in cursor}
    statement = insert_statement(table, columns)
    sizes = [BIND_TYPES.get(column["type"], 4000) for column in columns]  # 문자열은 최대 4000자
    times = [number for number, column in enumerate(columns) if column["type"] == "timestamp with time zone"]
    inserted = 0
    names = ", ".join(column["name"] for column in columns)

    with source.cursor(name=f"read_{table}") as reader, target.cursor() as writer:
        reader.execute(f"SELECT {names} FROM {postgres_source.SOURCE_SCHEMA}.{table} ORDER BY {', '.join(key)}")

        while rows := reader.fetchmany(BATCH_SIZE):
            batch = []

            for row in rows:
                identity = tuple(postgres_source.comparable(row[position], kind)
                                 for position, kind in zip(key_positions, key_types))

                if identity in existing:
                    continue
                values = list(row)

                for number in times:
                    values[number] = utc_naive(values[number])
                batch.append(values)

            if batch:
                writer.setinputsizes(*sizes)
                writer.executemany(statement, batch)
                target.commit()                                      # 배치마다 확정 (다시 실행하면 이어서)
                inserted += len(batch)
    return inserted


def main() -> None:
    parser = argparse.ArgumentParser(description="PostgreSQL → Oracle 무역 데이터 이관 (기본: 계획만)")
    parser.add_argument("--execute", action="store_true", help="Oracle 에 적재")
    parser.add_argument("--tables", nargs="*", choices=postgres_source.TABLES, help="일부 테이블만")
    args = parser.parse_args()
    tables = args.tables or postgres_source.TABLES

    with postgres_source.connect() as source, connect() as target:
        counts = {table: source.execute(f"SELECT count(*) FROM {postgres_source.SOURCE_SCHEMA}.{table}").fetchone()[0]
                  for table in tables}

        with target.cursor() as cursor:
            existing = {table: target_count(cursor, table) for table in tables}
        print(f"{'테이블':<34}{'PostgreSQL':>12}{'Oracle':>12}")

        for table in tables:
            current = "없음" if existing[table] is None else f"{existing[table]:,}"
            print(f"{table:<34}{counts[table]:>12,}{current:>12}")
        print(f"{'합계':<34}{sum(counts.values()):>12,}{sum(value or 0 for value in existing.values()):>12,}")

        if not args.execute:
            print("계획만 출력했습니다. Oracle 에 아무것도 쓰지 않았습니다.")
            return

        if any(value is None for value in existing.values()):
            raise SystemExit("없는 테이블이 있습니다. apply_ddl --execute 를 먼저 실행하세요.")

        for table in tables:
            inserted = migrate_table(source, target, table)
            print(f"{table:<34} 신규 {inserted:>8,}", flush=True)
    print("적재가 끝났습니다. verify_migration 으로 대조하세요.")


if __name__ == "__main__":
    main()
