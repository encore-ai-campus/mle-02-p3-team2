"""업무 스키마의 테이블·시퀀스에 대해 애플리케이션 계정(ACADEMY_USER)의 Private Synonym 을 등록한다.

신규 업무 스키마에서도 그대로 재사용한다.
    uv run python database/oracle/tools/register_private_synonyms.py --owner STEAM_GAME_RECOMMENDER
    uv run python database/oracle/tools/register_private_synonyms.py --owner STEAM_GAME_RECOMMENDER --execute

동작
- ORACLE_USER(애플리케이션 계정)로 접속해 ALL_OBJECTS 에서 대상 스키마의 TABLE / SEQUENCE 를 찾는다.
- 같은 이름의 객체가 애플리케이션 계정에 이미 있으면:
    * 같은 대상을 가리키는 시노님 -> 건너뜀 (이미 등록됨)
    * 그 밖의 객체/다른 대상 시노님 -> 충돌로 보고하고 손대지 않음 (덮어쓰기·삭제 없음)
- 기본은 계획만 출력(dry-run). --execute 일 때만 CREATE SYNONYM 을 실행한다.
- --sql-out 으로 실행할 SQL 을 파일로 남길 수 있다.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from oracle_connect import connect_app, session_identity

VALID_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--owner", required=True, help="업무 스키마 (예: STEAM_GAME_RECOMMENDER)")
    parser.add_argument("--types", default="TABLE,SEQUENCE")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--sql-out")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    owner = args.owner.upper()
    types = [t.strip().upper() for t in args.types.split(",")]

    with connect_app() as connection, connection.cursor() as cursor:
        print("접속:", session_identity(connection))
        binds = {f"t{i}": t for i, t in enumerate(types)}
        cursor.execute(
            f"SELECT OBJECT_NAME, OBJECT_TYPE FROM ALL_OBJECTS WHERE OWNER = :owner "
            f"AND OBJECT_TYPE IN ({', '.join(':' + k for k in binds)}) ORDER BY OBJECT_TYPE, OBJECT_NAME",
            owner=owner, **binds)
        # DR$ 등 시스템 보조 객체는 대상에서 제외
        targets = [(name, kind) for name, kind in cursor.fetchall() if VALID_NAME.match(name)]
        cursor.execute("SELECT OBJECT_NAME, OBJECT_TYPE FROM USER_OBJECTS")
        existing = dict(cursor.fetchall())
        cursor.execute("SELECT SYNONYM_NAME, TABLE_OWNER, TABLE_NAME FROM USER_SYNONYMS")
        synonyms = {row[0]: (row[1], row[2]) for row in cursor}

        to_create, already, conflicts = [], [], []
        for name, kind in targets:
            if name not in existing:
                to_create.append(f"CREATE SYNONYM {name} FOR {owner}.{name}")
            elif synonyms.get(name) == (owner, name):
                already.append(name)
            else:
                conflicts.append((name, existing[name], synonyms.get(name)))

        print(f"대상 {len(targets)}개 | 신규 {len(to_create)} | 이미 등록 {len(already)} | 충돌 {len(conflicts)}")
        for item in conflicts:
            print("  충돌(변경하지 않음):", item)
        for sql in to_create:
            print("  ", sql + ";")
        if args.sql_out:
            Path(args.sql_out).write_text(
                "".join(sql + ";\n" for sql in to_create), encoding="utf-8")

        if args.execute:
            for sql in to_create:
                cursor.execute(sql)
            print("생성 완료:", len(to_create))
        else:
            print("(dry-run) --execute 를 붙이면 생성합니다.")
    return 1 if conflicts else 0


if __name__ == "__main__":
    raise SystemExit(main())
