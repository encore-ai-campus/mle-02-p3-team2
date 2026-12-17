"""TCA_ 모델 적재 도구가 함께 쓰는 접속·저장 함수입니다.

저장 원칙
- 업무 키가 DB 에 없는 행만 넣습니다. 기존 행은 수정·삭제하지 않으므로 같은 명령을 다시 실행해도 중복이 생기지 않습니다.
- 모든 로더는 기본이 dry-run 이며 --execute 를 줄 때만 씁니다.
"""

import argparse                                                                                            # 로더 공통 명령행 옵션
import hashlib                                                                                             # 원천 파일·본문 해시
import sys                                                                                                 # 터미널 출력 인코딩 설정
from pathlib import Path                                                                                   # 호출 디렉터리와 무관한 저장소·원천 파일 경로 계산

import oracledb                                                                                            # Oracle 연결의 반환 타입

from .oracle_connection import connect                                                                     # ADMIN 을 거부하는 쓰기 연결

PROJECT_ROOT = Path(__file__).resolve().parents[4]                                                         # 이동된 tools/data_pipeline 파일을 기준으로 저장소 루트까지 올라감
RESEARCH_DATA = PROJECT_ROOT / "research" / "trade_compliance_assistant" / "data"                          # 재배포 제한 원천과 파생 연구 데이터의 저장 위치
RAW_DATA = PROJECT_ROOT / "data" / "trade_compliance_assistant" / "raw"                                    # 새로 받은 원문 (Git 제외)
SCHEMA = "TRADE_COMPLIANCE_ASSISTANT"                                                                      # 모든 적재 SELECT·INSERT의 대상 업무 스키마
PIPELINE_USER = "TCA_PIPELINE"                                                                             # CREATE_USER_ID·UPDATE_USER_ID 값
BATCH_SIZE = 5000                                                                                          # Oracle executeMany와 커밋을 나눌 한 번의 최대 행 수
SEOUL_DATE = "TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD')"                   # SQL 안에서 ID 날짜 접두부를 서울 날짜로 계산하는 식


# ==============================================================
# 문자열을 UTF-8 바이트로 바꾸고 SHA-256 해시를 반환
# ==============================================================
def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()                                                # 문자를 UTF-8 바이트로 고정한 뒤 내용 지문 반환


# ==============================================================
# 원천 파일 바이트의 SHA-256을 비교 가능한 16진수 문자열로 반환
# ==============================================================
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()                                                                # 이미 읽은 원천 파일 바이트를 그대로 지문화


# ==============================================================
# 적재 도구의 stdout 인코딩을 맞추고 공통 --execute 플래그를 해석
# ==============================================================
def parse_arguments(description: str) -> argparse.Namespace:
    sys.stdout.reconfigure(encoding="utf-8")                                                               # Windows 터미널에서도 원천 이름·한글 결과를 출력
    parser = argparse.ArgumentParser(description=description)                                              # 개별 적재 도구 설명을 공유 파서에 전달
    parser.add_argument("--execute", action="store_true", help="Oracle 에 실제로 저장 (없으면 건수만 출력)")             # 기본 dry-run에서 벗어나 실제 INSERT를 허용하는 명시 플래그
    return parser.parse_args()                                                                             # 호출한 스크립트의 나머지 CLI 인자를 파싱


# ==============================================================
# Oracle 연결에서 실제 세션 사용자를 SELECT USER로 확인
# ACADEMY_USER가 아니면 즉시 닫고 오류로 중단한다.
# ==============================================================
def open_connection() -> oracledb.Connection:
    connection = connect()                                                                                 # 공통 Wallet 설정으로 적재용 Oracle 연결 생성

    with connection.cursor() as cursor:                                                                    # with 종료 시 커서를 정리하되 연결 수명은 호출자가 관리
        cursor.execute("SELECT USER FROM DUAL")                                                            # 실제 접속 세션 사용자명을 데이터베이스에서 조회

        if cursor.fetchone()[0] != "ACADEMY_USER":                                                         # 환경 설정과 무관하게 DB가 확인한 계정이 유일 허용 계정인지 판정
            connection.close()                                                                             # 허용 계정이 아니면 열린 연결을 먼저 닫음
            raise PermissionError("적재는 ACADEMY_USER 로만 실행합니다.")                                            # 쓰기 연결을 잘못된 사용자에게 제공하지 않음
    return connection                                                                                      # 검증된 연결 소유권을 호출자에게 넘김


# ==============================================================
# 선택한 업무 키 컬럼을 튜플로 만들고 DB 값 또는 존재 여부를 매핑
# 테이블·컬럼은 호출자가 정하는 SQL 식별자다. value_column이 없으면 각 키에 True를 붙인다.
# ==============================================================
def select_map(connection: oracledb.Connection, table: str, key_columns: list[str], value_column: str | None = None) -> dict:
    """{업무 키 튜플: 값} 으로 읽는다. value_column 이 없으면 값은 True."""
    columns = ", ".join(key_columns + ([value_column] if value_column else []))                            # 키 열 뒤에 선택적인 값 열을 붙여 SELECT 열 순서를 고정

    with connection.cursor() as cursor:                                                                    # with 종료 시 커서를 정리하되 연결 수명은 호출자가 관리
        cursor.arraysize = 10000                                                                           # 전체 키 목록을 읽을 때 왕복 횟수를 줄이는 fetch 묶음 크기
        cursor.execute(f"SELECT {columns} FROM {SCHEMA}.{table}")                                          # 테이블·열 이름은 내부 상수·호출자가 전달한 값으로 SQL에 구성
        width = len(key_columns)                                                                           # 각 결과 튜플에서 업무 키가 차지하는 앞 열 수
        return {tuple(row[:width]): (row[width] if value_column else True) for row in cursor}              # 업무 키 튜플을 존재 여부 또는 요청한 DB 값에 매핑


# ==============================================================
# 서울 기준 일자와 기존 Oracle 시퀀스 값으로 부모 행에 넣을 ID를 먼저 발급
# CONNECT BY의 행 수는 :n 바인드로 전달한다. 호출 시 NEXTVAL을 소비한다.
# 이 코드는 구형 일자_순번 형식의 채번을 직접 구현한다. 현행 업무 ID 표준과의 호환을 확인한 뒤 사용해야 한다.
# ==============================================================
def allocate_ids(cursor: oracledb.Cursor, table: str, count: int) -> list[str]:
    """DDL 의 기본값과 같은 형식(YYYYMMDD_000001)의 ID 를 한 번에 받는다.

    상세 행(구성 요소 등)이 부모 ID 를 바로 알아야 해서 INSERT 전에 받는다.
    """
    sequence = f"{SCHEMA}.SEQ_{table}"                                                                     # 테이블명과 일치하는 소유 스키마 시퀀스 참조 구성
    cursor.arraysize = max(count, 100)                                                                     # 요청 건수를 한 번에 가져오되 최소 fetch 크기 유지
    cursor.execute(f"SELECT {SEOUL_DATE} || '_' || LPAD(TO_CHAR({sequence}.NEXTVAL), 6, '0') "
                   "FROM DUAL CONNECT BY LEVEL <= :n", n=count)
    return [row[0] for row in cursor.fetchall()]                                                           # SQL이 발급한 구형 ID 형식의 값을 요청 건수 순으로 반환


# ==============================================================
# TCA_ 대상에 한 배치의 행 dict를 이름 있는 Oracle 바인드로 INSERT
# 감사 사용자 필드를 공통으로 채우며 커밋 범위는 호출자가 정한다.
# ==============================================================
def insert_rows(cursor: oracledb.Cursor, table: str, rows: list[dict]) -> None:
    """같은 key 를 가진 dict 목록을 한 테이블에 넣는다 (commit 은 호출자가 한다)."""

    if not table.startswith("TCA_"):                                                                       # 업무 데이터 외 테이블에 적재하는 경로를 차단
        raise ValueError(f"적재 대상은 {SCHEMA} 의 TCA_ 테이블뿐입니다: {table}")                                       # 이 공통 함수의 허용 범위를 호출자에게 알림

    if not rows:                                                                                           # 빈 배치에서는 SQL 문장 구성과 DML 실행을 생략
        return
    columns = list(rows[0]) + ["CREATE_USER_ID", "UPDATE_USER_ID"]                                         # 첫 행 키 순서를 SQL 열·바인드 순서로 사용
    statement = (f"INSERT INTO {SCHEMA}.{table} ({', '.join(columns)}) "
                 f"VALUES ({', '.join(':' + column for column in columns)})")
    bound = [{**row, "CREATE_USER_ID": PIPELINE_USER, "UPDATE_USER_ID": PIPELINE_USER} for row in rows]    # 행의 키·값을 펼쳐 공통 생성·수정 사용자 ID를 합침
    cursor.executemany(statement, bound)                                                                   # 같은 INSERT 문장에 다른 바인드 dict를 순서대로 적용


# ==============================================================
# DB에 없는 업무 키만 선택해 필요한 경우 ID를 발급하고 배치 단위로 커밋
# 입력 중 같은 신규 키는 처음 등장한 행을 채택한다. 기존 행과 값 비교 또는 UPDATE는 하지 않는다.
# ==============================================================
def add_missing(connection: oracledb.Connection, table: str, key_columns: list[str], rows: list[dict],
                id_column: str | None = None) -> tuple[dict, int]:
    """업무 키가 없는 행만 넣고 ({업무 키: ID 또는 True}, 새로 넣은 건수) 를 돌려준다."""
    known = select_map(connection, table, key_columns, id_column)
    new_rows = {}

    for row in rows:
        key = tuple(row[column] for column in key_columns)

        if key not in known:                                                                               # 기존 DB와 현재 입력에서 아직 보지 못한 업무 키만 후보로 채택
            new_rows.setdefault(key, row)                                                                  # 메모리 안의 중복 업무 키는 첫 행을 보존
    pending = list(new_rows.items())                                                                       # 중복 제거된 신규 업무 키·행 쌍을 배치 처리 가능한 목록으로 변환

    with connection.cursor() as cursor:                                                                    # with 종료 시 커서를 정리하되 연결 수명은 호출자가 관리

        for start in range(0, len(pending), BATCH_SIZE):                                                   # 신규 행을 고정 최대 크기의 단위로 나눠 저장
            batch = pending[start:start + BATCH_SIZE]                                                      # 이번 commit 경계에 포함할 업무 키·행 쌍 선택
            values = [dict(row) for _, row in batch]                                                       # 원 입력 행을 복사해 ID·감사 필드를 추가할 배치 구성

            if id_column:
                for (key, _), row, new_id in zip(batch, values, allocate_ids(cursor, table, len(batch))):
                    row[id_column] = new_id                                                                # 부모 행과 자식 세부 행에서 공유할 ID를 INSERT 바인드에 지정
                    known[key] = new_id                                                                    # 이후 같은 실행 안에서 동일 키가 재등장해도 기존 ID 사용
            else:
                known.update({key: True for key, _ in batch})
            insert_rows(cursor, table, values)
            connection.commit()                                                                            # 이 배치를 확정하며 이후 배치 실패로 이전 커밋이 취소되지는 않음
    print(f"  {table}: 대상 {len(rows):,} / 신규 {len(pending):,}")                                            # 입력 행 수와 실제 DB에 추가한 행 수를 구분해 표시
    return known, len(pending)                                                                             # 키-값 맵과 새로 저장한 행 수를 반환
