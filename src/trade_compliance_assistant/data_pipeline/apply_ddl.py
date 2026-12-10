"""Oracle 에 무역 테이블을 만듭니다. 기본은 계획만 출력합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.apply_ddl              # 실행할 문장과 현재 상태 (읽기)
  uv run python -m trade_compliance_assistant.data_pipeline.apply_ddl --execute    # 생성

선행 조건: ADMIN 이 database/oracle/trade_compliance_assistant/01_create_schema_admin.sql 을 실행해야 합니다.
생성 문장은 IF NOT EXISTS 이며 삭제 문장은 없습니다. 모든 객체 이름에 스키마를 명시합니다.
"""

import argparse
import re

from ..simple.config import DB_SCHEMA, PROJECT_ROOT
from .oracle_connection import connect

DDL_PATH = PROJECT_ROOT / "database" / "oracle" / "trade_compliance_assistant" / "02_create_tables.sql"
ALLOWED = ("CREATE SEQUENCE IF NOT EXISTS", "CREATE TABLE IF NOT EXISTS", "CREATE INDEX IF NOT EXISTS",
           "COMMENT ON TABLE", "COMMENT ON COLUMN")
REQUIRED_PRIVILEGES = {"CREATE ANY TABLE", "CREATE ANY INDEX", "CREATE ANY SEQUENCE", "SELECT ANY SEQUENCE",
                       "COMMENT ANY TABLE", "SELECT ANY TABLE", "INSERT ANY TABLE", "UPDATE ANY TABLE"}


def statements(text: str) -> list[str]:
    """주석 줄을 빼고 줄 끝 세미콜론으로 나눈다. 만들기·코멘트 문장만, 스키마를 명시한 것만 허용한다."""
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    found = [part.strip() for part in re.split(r";[ \t]*(?:\n|$)", body) if part.strip()]

    for statement in found:

        if not statement.startswith(ALLOWED) or f"{DB_SCHEMA}." not in statement:
            raise ValueError(f"허용하지 않는 문장입니다: {statement[:80]}")
    return found


def schema_state(cursor) -> dict:
    cursor.execute("SELECT COUNT(*) FROM ALL_USERS WHERE USERNAME = :OWNER", OWNER=DB_SCHEMA)
    exists = cursor.fetchone()[0] == 1
    cursor.execute("SELECT PRIVILEGE FROM USER_SCHEMA_PRIVS WHERE SCHEMA = :OWNER", OWNER=DB_SCHEMA)
    privileges = {row[0] for row in cursor.fetchall()}
    cursor.execute("SELECT OBJECT_TYPE, COUNT(*) FROM ALL_OBJECTS WHERE OWNER = :OWNER GROUP BY OBJECT_TYPE",
                   OWNER=DB_SCHEMA)
    return {"exists": exists, "missing_privileges": sorted(REQUIRED_PRIVILEGES - privileges),
            "objects": dict(cursor.fetchall())}


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 Oracle 테이블 생성 (기본: 계획만)")
    parser.add_argument("--execute", action="store_true", help="DDL 실행")
    args = parser.parse_args()
    planned = statements(DDL_PATH.read_text(encoding="utf-8"))
    counts = {prefix: sum(item.startswith(prefix) for item in planned) for prefix in ALLOWED}

    with connect() as connection, connection.cursor() as cursor:
        state = schema_state(cursor)
        print(f"대상 스키마 {DB_SCHEMA}: {'있음' if state['exists'] else '없음'} · 현재 객체 {state['objects'] or '없음'}")
        print("실행할 문장:", ", ".join(f"{name.replace(' IF NOT EXISTS', '')} {count}" for name, count in counts.items()))

        if not state["exists"] or state["missing_privileges"]:
            print(f"선행 조건 미충족. 부족한 권한: {state['missing_privileges']}")
            print("ADMIN 이 database/oracle/trade_compliance_assistant/01_create_schema_admin.sql 을 실행해야 합니다.")
            raise SystemExit(1 if args.execute else 0)

        if not args.execute:
            print("계획만 출력했습니다. DB 에 아무것도 만들지 않았습니다.")
            return

        for number, statement in enumerate(planned, start=1):
            try:
                cursor.execute(statement)
            except Exception:
                print(f"{number}/{len(planned)} 번째 문장에서 실패: {statement.splitlines()[0]}")
                raise
        print(f"{len(planned)}개 문장 실행 완료 · 객체 {schema_state(cursor)['objects']}")


if __name__ == "__main__":
    main()
