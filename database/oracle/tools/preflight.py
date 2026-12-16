"""Oracle 작업 전 사전 점검 (읽기 전용 - DDL/DML 을 실행하지 않는다).

1. ORACLE_USER(ACADEMY_USER) 접속 - SELECT USER FROM DUAL, 대상 DB 식별 정보
2. 업무 스키마 사용자 존재 여부
3. 업무 스키마에 대한 스키마 단위 권한 (DDL + DML) 실제 부여 여부
4. CREATE SYNONYM 권한
5. VECTOR / BOOLEAN / JSON 지원 여부 (DUAL 에서 함수 호출만)

사용법
    uv run python database/oracle/tools/preflight.py --schema STEAM_GAME_RECOMMENDER
"""

from __future__ import annotations

import argparse
import sys

from oracle_connect import connect_app, expected_app_user, session_identity

SCHEMA_PRIVS = {
    # DDL
    "CREATE ANY TABLE", "CREATE ANY INDEX", "CREATE ANY SEQUENCE", "CREATE ANY VIEW", "ALTER ANY TABLE",
    # DML
    "SELECT ANY TABLE", "INSERT ANY TABLE", "UPDATE ANY TABLE", "DELETE ANY TABLE", "SELECT ANY SEQUENCE",
}
TYPE_PROBES = {
    "VECTOR": "SELECT VECTOR_DIMENSION_COUNT(TO_VECTOR('[1,2,3]', 3, FLOAT32)) FROM DUAL",
    "VECTOR_DISTANCE": "SELECT VECTOR_DISTANCE(TO_VECTOR('[1,0]'), TO_VECTOR('[0,1]'), COSINE) FROM DUAL",
    "BOOLEAN": "SELECT CASE WHEN TRUE THEN 1 END FROM DUAL",
    "JSON": "SELECT JSON_SERIALIZE(JSON('[]')) FROM DUAL",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", default="STEAM_GAME_RECOMMENDER")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    ok = True

    with connect_app() as connection, connection.cursor() as cursor:
        identity = session_identity(connection)
        print("[1] 접속:", identity)
        if identity["user"] != expected_app_user():
            ok = False
            print("    ! 실제 접속 계정이 ORACLE_USER 와 다릅니다.")

        cursor.execute("SELECT COUNT(*) FROM ALL_USERS WHERE USERNAME = :s", s=args.schema)
        exists = cursor.fetchone()[0] == 1
        print(f"[2] {args.schema} 사용자 존재:", exists)
        ok &= exists

        cursor.execute("SELECT PRIVILEGE FROM SESSION_SCHEMA_PRIVS WHERE SCHEMA = :s", s=args.schema)
        granted = {row[0] for row in cursor}
        missing = SCHEMA_PRIVS - granted
        print(f"[3] {args.schema} 스키마 권한:", sorted(granted))
        print("    누락:", sorted(missing) or "없음")
        ok &= not missing

        cursor.execute("SELECT COUNT(*) FROM SESSION_PRIVS WHERE PRIVILEGE = 'CREATE SYNONYM'")
        has_synonym = cursor.fetchone()[0] == 1
        print("[4] CREATE SYNONYM:", has_synonym)
        ok &= has_synonym

        for name, sql in TYPE_PROBES.items():
            try:
                cursor.execute(sql)
                print(f"[5] {name}: OK ({cursor.fetchone()[0]})")
            except Exception as error:                                                                      # noqa: BLE001 - 점검 결과로 보고
                ok = False
                print(f"[5] {name}: 불가 - {type(error).__name__}: {str(error).splitlines()[0]}")

    print("결과:", "통과" if ok else "실패")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
