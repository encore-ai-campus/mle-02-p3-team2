"""DDL 스크립트를 ACADEMY_USER 로 업무 스키마에 적용한다 (재실행 안전).

- 실행 전 SELECT USER 로 실제 접속 계정이 ORACLE_USER 와 같은지 확인한다.
- 스크립트에 DROP / TRUNCATE / DELETE 가 있으면 아무것도 실행하지 않는다.
- CREATE / ALTER 대상이 --schema 로 명시되지 않은 문장이 있으면 실행하지 않는다
  (스키마 생략 시 ACADEMY_USER 스키마에 객체가 생기는 것을 막는다).
- 이미 존재하는 객체 오류(ORA-00955, ORA-02275, ORA-02261, ORA-01408)는 건너뛰고 보고한다.
  그 밖의 오류는 즉시 멈춘다.
- 실행 후 생성된 객체의 OWNER 를 ALL_OBJECTS 로 출력한다.

사용법
    uv run python database/oracle/tools/apply_ddl.py --schema STEAM_GAME_RECOMMENDER \
        database/oracle/steam_game_recommender/01_create_tables.sql
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import oracledb

from oracle_connect import connect_app, expected_app_user, session_identity

FORBIDDEN = re.compile(r"\b(DROP|TRUNCATE|DELETE)\b", re.IGNORECASE)
TARGET = re.compile(
    r"^\s*(?:CREATE\s+(?:SEARCH\s+INDEX|INDEX|TABLE|SEQUENCE|VIEW)(?:\s+IF\s+NOT\s+EXISTS)?|ALTER\s+TABLE)\s+([A-Z0-9_$#.]+)",
    re.IGNORECASE)
ALREADY_EXISTS = {955, 2275, 2261, 1408}


def split_statements(sql_text: str) -> list[str]:
    """'--' 주석을 지우고 줄 끝 ';' 기준으로 문장을 나눈다. (문자열 안에 '--' 를 쓰지 않는다)"""
    body = "\n".join(line.split("--", 1)[0].rstrip() for line in sql_text.splitlines())
    return [part.strip() for part in re.split(r";\s*(?:\n|$)", body) if part.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+")
    parser.add_argument("--schema", required=True)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    schema = args.schema.upper()

    plans = []
    for file in args.files:
        statements = split_statements(Path(file).read_text(encoding="utf-8"))
        for statement in statements:
            if FORBIDDEN.search(statement):
                print(f"중단: {file} 에 파괴적 문장이 있습니다 -> {statement[:80]}")
                return 1
            match = TARGET.match(statement)
            if not match or not match.group(1).upper().startswith(schema + "."):
                print(f"중단: {file} 에 스키마({schema})가 명시되지 않은 문장 -> {statement[:80]}")
                return 1
        plans.append((file, statements))

    with connect_app() as connection:
        identity = session_identity(connection)
        print("접속:", identity)
        if identity["user"] != expected_app_user():
            print("중단: 실제 접속 계정이 ORACLE_USER 와 다릅니다.")
            return 1
        with connection.cursor() as cursor:
            for file, statements in plans:
                print(f"== {file} ({len(statements)} 문장)")
                for statement in statements:
                    head = " ".join(statement.split())[:100]
                    try:
                        cursor.execute(statement)
                        print("  OK  ", head)
                    except oracledb.DatabaseError as error:
                        code = error.args[0].code
                        if code in ALREADY_EXISTS:
                            print(f"  SKIP ORA-{code:05d} (이미 존재)", head)
                        else:
                            print(f"  FAIL ORA-{code:05d}", head)
                            print("      ", str(error).splitlines()[0])
                            return 1
            cursor.execute("""SELECT OWNER, OBJECT_TYPE, COUNT(*) FROM ALL_OBJECTS
                              WHERE OWNER IN (:s, USER) AND OBJECT_NAME IN (
                                  SELECT OBJECT_NAME FROM ALL_OBJECTS WHERE OWNER = :s)
                              GROUP BY OWNER, OBJECT_TYPE ORDER BY 1, 2""", s=schema)
            print("객체 OWNER 확인 (같은 이름이 ACADEMY_USER 에 있으면 함께 표시):", cursor.fetchall())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
