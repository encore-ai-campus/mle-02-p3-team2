"""PostgreSQL 의 무역 데이터를 Oracle 로 옮깁니다. 기본은 계획만 출력합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.migrate_from_postgres                  # 건수 비교 (읽기)
  uv run python -m trade_compliance_assistant.tools.data_pipeline.migrate_from_postgres --execute        # 적재

- PK 가 Oracle 에 없는 행만 넣습니다. 중간에 끊기면 같은 명령을 다시 실행합니다.
- 기존 행은 수정·삭제하지 않습니다. 값이 다른지는 verify_migration 으로 확인합니다.
- 업무 ID 와 일시는 원본 값을 그대로 넣습니다. 계산 컬럼은 Oracle 가상 컬럼이 만듭니다.
"""

import argparse                                                                                                         # 이관 여부와 이관 테이블 목록 지정
from datetime import datetime, timezone                                                                                       # 시간대 포함 원본 시각을 UTC로 정규화

import oracledb                                                                                                         # 컬럼별 날짜·숫자 등 Oracle 바인드 타입 지정
import psycopg                                                                                                          # PostgreSQL 연결 타입 표기

from ...simple.config import DB_SCHEMA                                                                                  # 대상 Oracle 스키마 이름
from . import postgres_source                                                                                           # PostgreSQL 원본 연결과 컬럼·키 메타데이터
from .oracle_connection import connect                                                                                  # Oracle 대상 연결

BATCH_SIZE = 5000                                                                                                       # 원본에서 한 번에 가져와 Oracle에 쓰는 행 수
BIND_TYPES = {"date": oracledb.DB_TYPE_DATE, "numeric": oracledb.DB_TYPE_NUMBER, "integer": oracledb.DB_TYPE_NUMBER,
              "smallint": oracledb.DB_TYPE_NUMBER, "timestamp with time zone": oracledb.DB_TYPE_TIMESTAMP}


# ==============================================================
# 원본 테이블을 구형 Oracle TC_ 스키마 이름으로 대응
# 현행 TCA_ 적재 계열과 별개의 이관 경로다.
# ==============================================================
def target_name(table: str) -> str:
    return f"{DB_SCHEMA}.TC_{table.upper()}"                                                                            # 원본 테이블명을 기존 TC_ 업무 테이블 이름으로 변환


# ==============================================================
# Oracle 데이터 사전에서 구형 대상의 존재를 확인한 다음 행 수 조회
# None은 테이블 없음, 0은 빈 테이블을 뜻한다.
# ==============================================================
def target_count(cursor: oracledb.Cursor, table: str) -> int | None:
    cursor.execute("SELECT COUNT(*) FROM ALL_TABLES WHERE OWNER = :OWNER AND TABLE_NAME = :NAME",
                   OWNER=DB_SCHEMA, NAME=f"TC_{table.upper()}")                                                         # 바인드 변수로 대상 계정 및 테이블명을 전달해 데이터 사전에서 존재 확인

    if not cursor.fetchone()[0]:
        return None                                                                                                     # 데이터 사전에 없으면 미생성 테이블과 빈 테이블을 구분해 표시
    cursor.execute(f"SELECT COUNT(*) FROM {target_name(table)}")                                                        # 존재가 확인된 대상의 실제 행 수 조회
    return cursor.fetchone()[0]                                                                                         # COUNT 결과 한 건의 정수 반환


# ==============================================================
# 원본 컬럼 순서로 위치 바인드 INSERT를 조립
# 시간대 컬럼은 UTC 시각에 FROM_TZ로 시간대를 복원한다.
# ==============================================================
def insert_statement(table: str, columns: list[dict]) -> str:
                                                                                                                        # 시각은 UTC 값을 바인드하고 FROM_TZ 로 시간대를 붙인다 (그대로 넣으면 접속 세션의 시간대로 해석된다)
    values = [f"FROM_TZ(:{number}, '+00:00')" if column["type"] == "timestamp with time zone" else f":{number}"
              for number, column in enumerate(columns, start=1)]                                                        # 컬럼 순번에 맞는 위치 바인드를 만들고 시각 값에 UTC 시간대 부여
    names = ", ".join(column["name"].upper() for column in columns)                                                     # 원본에서 선택한 실제 컬럼만 Oracle 이름으로 나열
    return f"INSERT INTO {target_name(table)} ({names}) VALUES ({', '.join(values)})"                                   # 대상 테이블과 바인드 위치가 일치하는 INSERT 반환


# ==============================================================
# 시간대가 있는 원본 시각을 UTC로 바꾸고 바인드용 시간대 없는 객체로 반환
# ==============================================================
def utc_naive(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(timezone.utc).replace(tzinfo=None)                               # NULL은 유지하고 aware 시각은 UTC의 tzinfo 없는 바인드 값으로 변환


# ==============================================================
# 원본에서 생성 컬럼을 제외하고 Oracle에 아직 없는 PK만 배치 INSERT
# 원본 서버 커서에서 읽으며 배치마다 커밋하므로 재실행은 기존 PK를 건너뛴다.
# 기존 행 값 불일치는 이관 도구가 갱신하지 않으며 별도 대조로 확인한다.
# ==============================================================
def migrate_table(source: psycopg.Connection, target: oracledb.Connection, table: str) -> int:
    columns = [column for column in postgres_source.columns_of(source, table) if not column["generated"]]               # PostgreSQL 계산 컬럼을 제외한 실제 INSERT 대상 컬럼
    key = postgres_source.primary_key_of(source, table)                                                                 # 원본 테이블의 PK 컬럼 이름과 순서
    key_positions = [[column["name"] for column in columns].index(name) for name in key]                                # PK 각 컬럼의 행 튜플 내 위치 계산
    key_types = [columns[position]["type"] for position in key_positions]                                               # 비교 시 타입별 정규화에 사용할 PK 데이터형

    with target.cursor() as cursor:
        cursor.execute(f"SELECT {', '.join(name.upper() for name in key)} FROM {target_name(table)}")                   # 대상에 이미 있는 PK 조합만 조회
        existing = {tuple(postgres_source.comparable(value, kind) for value, kind in zip(row, key_types))               # Oracle PK를 원본과 비교할 형식의 튜플 집합으로 구성
                    for row in cursor}                                                                                  # 타입별 값을 정규화한 튜플 집합으로 적재 여부 판단 준비
    statement = insert_statement(table, columns)                                                                        # 원본 컬럼 순서에 대응하는 Oracle INSERT 문장
    sizes = [BIND_TYPES.get(column["type"], 4000) for column in columns]                                                # 문자열은 최대 4000자
    times = [number for number, column in enumerate(columns) if column["type"] == "timestamp with time zone"]           # UTC 변환이 필요한 timestamp 컬럼 위치
    inserted = 0                                                                                                        # 실제 커밋한 신규 행 누적 수
    names = ", ".join(column["name"] for column in columns)                                                             # PostgreSQL 원본 SELECT에 사용할 컬럼 이름

    with source.cursor(name=f"read_{table}") as reader, target.cursor() as writer:
        reader.execute(f"SELECT {names} FROM {postgres_source.SOURCE_SCHEMA}.{table} ORDER BY {', '.join(key)}")        # 원본 서버 커서에서 PK 순서로 안정적으로 조회

        while rows := reader.fetchmany(BATCH_SIZE):                                                                     # :=로 한 배치를 읽어 저장하고 빈 결과면 반복 종료
            batch = []                                                                                                  # 기존 PK를 제외하고 이번 커밋 단위로 넣을 행 목록

            for row in rows:
                identity = tuple(postgres_source.comparable(row[position], kind)
                                 for position, kind in zip(key_positions, key_types))                                   # 양 DB의 표현 차이를 정규화한 PK 식별 튜플 생성

                if identity in existing:                                                                                # 기존 대상 값이 다르더라도 이관에서는 덮어쓰지 않음
                    continue                                                                                            # 기존 PK는 값이 달라도 덮어쓰지 않고 이관 대상에서 제외
                values = list(row)                                                                                      # 원본 행 튜플을 timestamp 변환이 가능한 리스트로 복사

                for number in times:
                    values[number] = utc_naive(values[number])                                                          # 해당 컬럼만 UTC 시각으로 변환
                batch.append(values)                                                                                    # 신규 행의 원본 컬럼 순서를 유지해 배치에 추가

            if batch:
                writer.setinputsizes(*sizes)                                                                            # 컬럼 타입 목록을 위치 인자로 펼쳐 바인드 형식 지정
                writer.executemany(statement, batch)                                                                    # 배치의 신규 행을 한 번의 executemany 호출로 삽입
                target.commit()                                                                                         # 배치마다 확정 (다시 실행하면 이어서)
                inserted += len(batch)                                                                                  # 확정한 행 수를 반환용 누적값에 더함
    return inserted                                                                                                     # 해당 테이블에서 이번 실행으로 삽입한 행 수 반환


# ==============================================================
# 원본과 구형 대상의 건수를 읽고 --execute에서만 PK 누락분을 이관
# 기본 계획도 두 DB에 연결한다. 누락된 TC_ 테이블이 있으면 이관을 중단한다.
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="PostgreSQL → Oracle 무역 데이터 이관 (기본: 계획만)")                             # 기본 출력만 수행함을 명령 도움말에 표시
    parser.add_argument("--execute", action="store_true", help="Oracle 에 적재")                                           # 이 옵션이 있을 때만 PK 누락분 INSERT 허용
    parser.add_argument("--tables", nargs="*", choices=postgres_source.TABLES, help="일부 테이블만")                          # 지정 가능한 원본 테이블 이름을 제한
    args = parser.parse_args()                                                                                          # CLI 인자를 Namespace 객체로 읽음
    tables = args.tables or postgres_source.TABLES                                                                      # 미지정이면 전체 선언 테이블, 지정하면 선택한 일부만 사용

    with postgres_source.connect() as source, connect() as target:
        counts = {table: source.execute(f"SELECT count(*) FROM {postgres_source.SOURCE_SCHEMA}.{table}").fetchone()[0]
                  for table in tables}                                                                                  # 각 PostgreSQL 원본 테이블의 읽기 전용 행 수 집계

        with target.cursor() as cursor:
            existing = {table: target_count(cursor, table) for table in tables}                                         # Oracle 대상의 행 수 또는 테이블 없음 상태 조회
        print(f"{'테이블':<34}{'PostgreSQL':>12}{'Oracle':>12}")

        for table in tables:
            current = "없음" if existing[table] is None else f"{existing[table]:,}"                                       # 미생성 대상과 숫자 행 수를 출력 형태로 구분
            print(f"{table:<34}{counts[table]:>12,}{current:>12}")
        print(f"{'합계':<34}{sum(counts.values()):>12,}{sum(value or 0 for value in existing.values()):>12,}")

        if not args.execute:
            print("계획만 출력했습니다. Oracle 에 아무것도 쓰지 않았습니다.")
            return                                                                                                      # 실행 옵션이 없으면 두 DB의 건수만 비교하고 쓰기 전에 종료

        if any(value is None for value in existing.values()):
            raise SystemExit("없는 테이블이 있습니다. apply_ddl --execute 를 먼저 실행하세요.")                                           # 대상 DDL이 준비되지 않으면 이관 진입 차단

        for table in tables:
            inserted = migrate_table(source, target, table)                                                             # 현재 테이블의 PK 누락분만 배치 이관
            print(f"{table:<34} 신규 {inserted:>8,}", flush=True)
    print("적재가 끝났습니다. verify_migration 으로 대조하세요.")


if __name__ == "__main__":
    main()
