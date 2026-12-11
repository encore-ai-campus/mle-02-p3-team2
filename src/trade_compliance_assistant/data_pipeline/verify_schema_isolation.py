"""무역 TCA_ 객체 밖의 DB 객체·데이터가 작업 전후에 달라지지 않았는지 읽기 전용으로 비교합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.verify_schema_isolation capture <이름>
  uv run python -m trade_compliance_assistant.data_pipeline.verify_schema_isolation compare <전> <후>

대상: Oracle 이 관리하지 않는 모든 계정의 객체 중, ACADEMY_USER 가 볼 수 있고
      TRADE_COMPLIANCE_ASSISTANT 의 TCA_ 객체(그 테이블의 인덱스·LOB 포함)가 아닌 것.
기록: 객체(종류·상태·마지막 DDL 시각), 시노님의 대상, 시퀀스의 LAST_NUMBER, 테이블의 행 수와 MAX(ORA_ROWSCN).
"""

import json
import sys

from .tca_support import PROJECT_ROOT, SCHEMA, open_connection

SNAPSHOT_DIR = PROJECT_ROOT / "logs" / "trade_compliance_assistant" / "schema_isolation"
OWNERS = "SELECT USERNAME FROM ALL_USERS WHERE ORACLE_MAINTAINED = 'N'"


def rows_of(cursor, sql: str) -> list[tuple]:
    cursor.execute(sql)
    return cursor.fetchall()


def in_scope_names(cursor) -> set[str]:
    """작업 대상 객체 이름: TCA_ 테이블·시퀀스·뷰와 그 테이블에 딸린 인덱스·LOB 세그먼트."""
    names = set()

    for sql in (f"SELECT OBJECT_NAME FROM ALL_OBJECTS WHERE OWNER = '{SCHEMA}' AND "
                "(OBJECT_NAME LIKE 'TCA\\_%' ESCAPE '\\' OR OBJECT_NAME LIKE 'SEQ\\_TCA\\_%' ESCAPE '\\')",
                f"SELECT INDEX_NAME FROM ALL_INDEXES WHERE TABLE_OWNER = '{SCHEMA}' AND TABLE_NAME LIKE 'TCA\\_%' ESCAPE '\\'",
                f"SELECT SEGMENT_NAME FROM ALL_LOBS WHERE OWNER = '{SCHEMA}' AND TABLE_NAME LIKE 'TCA\\_%' ESCAPE '\\'",
                f"SELECT INDEX_NAME FROM ALL_LOBS WHERE OWNER = '{SCHEMA}' AND TABLE_NAME LIKE 'TCA\\_%' ESCAPE '\\'"):
        names.update(row[0] for row in rows_of(cursor, sql))
    return names


def capture(connection) -> dict:
    snapshot = {"objects": {}, "synonyms": {}, "sequences": {}, "tables": {}}

    with connection.cursor() as cursor:
        cursor.arraysize = 5000
        scope = in_scope_names(cursor)

        def outside(owner: str, name: str) -> bool:
            return not (owner == SCHEMA and name in scope)

        for owner, name, kind, status, changed in rows_of(
                cursor, "SELECT OWNER, OBJECT_NAME, OBJECT_TYPE, STATUS, TO_CHAR(LAST_DDL_TIME, 'YYYY-MM-DD HH24:MI:SS') "
                        f"FROM ALL_OBJECTS WHERE OWNER IN ({OWNERS}) AND SUBOBJECT_NAME IS NULL"):
            if outside(owner, name):
                snapshot["objects"][f"{owner}.{name} ({kind})"] = [status, changed]

        for owner, name, target_owner, target in rows_of(
                cursor, "SELECT OWNER, SYNONYM_NAME, TABLE_OWNER, TABLE_NAME FROM ALL_SYNONYMS "
                        f"WHERE OWNER IN ({OWNERS})"):
            snapshot["synonyms"][f"{owner}.{name}"] = f"{target_owner}.{target}"

        for owner, name, last in rows_of(
                cursor, f"SELECT SEQUENCE_OWNER, SEQUENCE_NAME, LAST_NUMBER FROM ALL_SEQUENCES WHERE SEQUENCE_OWNER IN ({OWNERS})"):
            if outside(owner, name):
                snapshot["sequences"][f"{owner}.{name}"] = int(last)
        tables = rows_of(cursor, f"SELECT OWNER, TABLE_NAME FROM ALL_TABLES WHERE OWNER IN ({OWNERS})")

        for owner, name in sorted(tables):

            if not outside(owner, name):
                continue

            try:
                count, scn = rows_of(cursor, f'SELECT COUNT(*), MAX(ORA_ROWSCN) FROM "{owner}"."{name}"')[0]
                snapshot["tables"][f"{owner}.{name}"] = [int(count), int(scn) if scn is not None else None]
            except Exception as error:                              # 내부 객체 등 조회할 수 없는 것은 사유만 남긴다
                snapshot["tables"][f"{owner}.{name}"] = ["조회 불가", type(error).__name__]
    return snapshot


def compare(before: dict, after: dict) -> int:
    total = 0

    for section in ("objects", "synonyms", "sequences", "tables"):
        old, new = before[section], after[section]
        changes = [f"  추가 {key}: {new[key]}" for key in sorted(new.keys() - old.keys())]
        changes += [f"  삭제 {key}: {old[key]}" for key in sorted(old.keys() - new.keys())]
        changes += [f"  변경 {key}: {old[key]} -> {new[key]}" for key in sorted(old.keys() & new.keys())
                    if old[key] != new[key]]
        print(f"{section}: 전 {len(old):,} / 후 {len(new):,} / 차이 {len(changes)}")
        print("\n".join(changes[:50]), end="\n" if changes else "")
        total += len(changes)
    return total


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    action, *names = sys.argv[1:] or [""]

    if action == "capture" and len(names) == 1:
        path = SNAPSHOT_DIR / f"{names[0]}.json"

        if path.exists():
            raise SystemExit(f"이미 있는 스냅샷은 덮어쓰지 않습니다: {path}")

        with open_connection() as connection:

            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
            snapshot = capture(connection)
            connection.rollback()
        SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
        owners = sorted({key.split(".")[0] for key in snapshot["objects"]})
        print(f"저장: {path}\n계정 {owners}\n객체 {len(snapshot['objects']):,} / 시노님 {len(snapshot['synonyms']):,} / "
              f"시퀀스 {len(snapshot['sequences']):,} / 테이블 {len(snapshot['tables']):,}")
    elif action == "compare" and len(names) == 2:
        before, after = (json.loads((SNAPSHOT_DIR / f"{name}.json").read_text(encoding="utf-8")) for name in names)
        total = compare(before, after)
        print("작업 대상 밖의 변경 없음" if total == 0 else f"차이 {total}건 - 원인을 확인하세요.")
        raise SystemExit(1 if total else 0)
    else:
        raise SystemExit("사용법: capture <이름> | compare <전> <후>")


if __name__ == "__main__":
    main()
