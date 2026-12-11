"""TCA_ 모델 적재 도구가 함께 쓰는 접속·저장 함수입니다.

저장 원칙
- 업무 키가 DB 에 없는 행만 넣습니다. 기존 행은 수정·삭제하지 않으므로 같은 명령을 다시 실행해도 중복이 생기지 않습니다.
- 모든 로더는 기본이 dry-run 이며 --execute 를 줄 때만 씁니다.
"""

import argparse                                                     # 로더 공통 명령행 옵션
import hashlib                                                      # 원천 파일·본문 해시
import sys
from pathlib import Path

import oracledb

from .oracle_connection import connect                              # ADMIN 을 거부하는 쓰기 연결

PROJECT_ROOT = Path(__file__).resolve().parents[3]
RESEARCH_DATA = PROJECT_ROOT / "research" / "trade_compliance_assistant" / "data"
RAW_DATA = PROJECT_ROOT / "data" / "trade_compliance_assistant" / "raw"      # 새로 받은 원문 (Git 제외)
SCHEMA = "TRADE_COMPLIANCE_ASSISTANT"
PIPELINE_USER = "TCA_PIPELINE"                                      # CREATE_USER_ID·UPDATE_USER_ID 값
BATCH_SIZE = 5000
SEOUL_DATE = "TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD')"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_arguments(description: str) -> argparse.Namespace:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--execute", action="store_true", help="Oracle 에 실제로 저장 (없으면 건수만 출력)")
    return parser.parse_args()


def open_connection() -> oracledb.Connection:
    connection = connect()

    with connection.cursor() as cursor:
        cursor.execute("SELECT USER FROM DUAL")

        if cursor.fetchone()[0] != "ACADEMY_USER":
            connection.close()
            raise PermissionError("적재는 ACADEMY_USER 로만 실행합니다.")
    return connection


def select_map(connection, table: str, key_columns: list[str], value_column: str | None = None) -> dict:
    """{업무 키 튜플: 값} 으로 읽는다. value_column 이 없으면 값은 True."""
    columns = ", ".join(key_columns + ([value_column] if value_column else []))

    with connection.cursor() as cursor:
        cursor.arraysize = 10000
        cursor.execute(f"SELECT {columns} FROM {SCHEMA}.{table}")
        width = len(key_columns)
        return {tuple(row[:width]): (row[width] if value_column else True) for row in cursor}


def allocate_ids(cursor, table: str, count: int) -> list[str]:
    """DDL 의 기본값과 같은 형식(YYYYMMDD_000001)의 ID 를 한 번에 받는다.

    상세 행(구성 요소 등)이 부모 ID 를 바로 알아야 해서 INSERT 전에 받는다.
    """
    sequence = f"{SCHEMA}.SEQ_{table}"
    cursor.arraysize = max(count, 100)
    cursor.execute(f"SELECT {SEOUL_DATE} || '_' || LPAD(TO_CHAR({sequence}.NEXTVAL), 6, '0') "
                   "FROM DUAL CONNECT BY LEVEL <= :n", n=count)
    return [row[0] for row in cursor.fetchall()]


def insert_rows(cursor, table: str, rows: list[dict]) -> None:
    """같은 key 를 가진 dict 목록을 한 테이블에 넣는다 (commit 은 호출자가 한다)."""

    if not table.startswith("TCA_"):
        raise ValueError(f"적재 대상은 {SCHEMA} 의 TCA_ 테이블뿐입니다: {table}")

    if not rows:
        return
    columns = list(rows[0]) + ["CREATE_USER_ID", "UPDATE_USER_ID"]
    statement = (f"INSERT INTO {SCHEMA}.{table} ({', '.join(columns)}) "
                 f"VALUES ({', '.join(':' + column for column in columns)})")
    bound = [{**row, "CREATE_USER_ID": PIPELINE_USER, "UPDATE_USER_ID": PIPELINE_USER} for row in rows]
    cursor.executemany(statement, bound)


def add_missing(connection, table: str, key_columns: list[str], rows: list[dict],
                id_column: str | None = None) -> tuple[dict, int]:
    """업무 키가 없는 행만 넣고 ({업무 키: ID 또는 True}, 새로 넣은 건수) 를 돌려준다."""
    known = select_map(connection, table, key_columns, id_column)
    new_rows = {}

    for row in rows:
        key = tuple(row[column] for column in key_columns)

        if key not in known:
            new_rows.setdefault(key, row)
    pending = list(new_rows.items())

    with connection.cursor() as cursor:

        for start in range(0, len(pending), BATCH_SIZE):
            batch = pending[start:start + BATCH_SIZE]
            values = [dict(row) for _, row in batch]

            if id_column:
                for (key, _), row, new_id in zip(batch, values, allocate_ids(cursor, table, len(batch))):
                    row[id_column] = new_id
                    known[key] = new_id
            else:
                known.update({key: True for key, _ in batch})
            insert_rows(cursor, table, values)
            connection.commit()
    print(f"  {table}: 대상 {len(rows):,} / 신규 {len(pending):,}")
    return known, len(pending)
