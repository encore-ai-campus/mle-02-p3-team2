"""Oracle 에 무역 테이블을 만듭니다. 기본은 계획만 출력합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.apply_ddl              # 실행할 문장과 현재 상태 (읽기)
  uv run python -m trade_compliance_assistant.tools.data_pipeline.apply_ddl --execute    # 생성

DDL 위치: 환경 변수 TCA_DDL_DIR 로 지정합니다.
선행 조건: ADMIN 이 01_create_schema_admin.sql 을 실행해야 합니다.
생성 문장은 IF NOT EXISTS 이며 삭제 문장은 없습니다. 모든 객체 이름에 스키마를 명시합니다.
"""

import argparse                                                                                                         # 계획 출력과 실제 생성 실행의 CLI 옵션
import re                                                                                                               # 파일의 줄 끝 문장 구분을 처리

import oracledb                                                                                                         # Oracle 연결·커서 타입 표기

from ...simple.config import DB_SCHEMA                                                                                  # 무역 Oracle 스키마 이름
from .ddl_dir import ddl_file                                                                                           # 환경 변수로 지정한 DDL 위치
from .oracle_connection import connect                                                                                  # 대상 스키마 관리에 사용할 Oracle 연결

DDL_NAME = "02_create_tables.sql"                                                                                       # 적용 대상 DDL 파일은 경로로만 읽고 Python에 SQL을 복제하지 않음
ALLOWED = ("CREATE SEQUENCE IF NOT EXISTS", "CREATE TABLE IF NOT EXISTS", "CREATE INDEX IF NOT EXISTS",                 # 미리 승인된 생성·설명 문장 시작부만 허용
           "COMMENT ON TABLE", "COMMENT ON COLUMN")
REQUIRED_PRIVILEGES = {"CREATE ANY TABLE", "CREATE ANY INDEX", "CREATE ANY SEQUENCE", "SELECT ANY SEQUENCE",            # 실행 계정에서 선행 확인할 객체 생성·조회 권한 목록
                       "COMMENT ANY TABLE", "SELECT ANY TABLE", "INSERT ANY TABLE", "UPDATE ANY TABLE"}


# ==============================================================
# 파일에서 줄 단위 SQL 주석을 덜어내고 문장 경계를 분리
# 허용된 생성·코멘트 접두사와 대상 스키마 표기가 있는지 실행 전에 확인한다.
# ==============================================================
def statements(text: str) -> list[str]:
    """주석 줄을 빼고 줄 끝 세미콜론으로 나눈다. 만들기·코멘트 문장만, 스키마를 명시한 것만 허용한다."""
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))                          # SQL의 -- 주석 행만 제거하고 나머지 원문은 유지
    found = [part.strip() for part in re.split(r";[ \t]*(?:\n|$)", body) if part.strip()]                               # 줄 끝 세미콜론 기준으로 빈 조각을 빼고 문장 분리

    for statement in found:                                                                                             # 각 SQL 문장을 실행 전 허용 규칙과 대조

        if not statement.startswith(ALLOWED) or f"{DB_SCHEMA}." not in statement:                                       # 비승인 SQL 종류 또는 무스키마 객체명 차단
            raise ValueError(f"허용하지 않는 문장입니다: {statement[:80]}")                                                        # 실패 내용을 80자만 노출해 오류 문구를 제한
    return found                                                                                                        # 검사를 통과한 순서 그대로 DDL 실행 계획으로 반환


# ==============================================================
# ALL_USERS·USER_SCHEMA_PRIVS·ALL_OBJECTS를 읽어 스키마와 권한·객체 수를 확인
# OWNER 바인드는 같은 대상 스키마를 데이터 값으로 전달한다.
# ==============================================================
def schema_state(cursor: oracledb.Cursor) -> dict:
    cursor.execute("SELECT COUNT(*) FROM ALL_USERS WHERE USERNAME = :OWNER", OWNER=DB_SCHEMA)                           # 대상 스키마 이름을 바인드해 존재 여부 조회
    exists = cursor.fetchone()[0] == 1                                                                                  # COUNT 결과가 한 건이면 스키마가 존재
    cursor.execute("SELECT PRIVILEGE FROM USER_SCHEMA_PRIVS WHERE SCHEMA = :OWNER", OWNER=DB_SCHEMA)                    # 실행 계정에 부여된 해당 스키마 작업 권한 확인
    privileges = {row[0] for row in cursor.fetchall()}                                                                  # 집합으로 변환해 필요한 권한과 차집합 비교
    cursor.execute("SELECT OBJECT_TYPE, COUNT(*) FROM ALL_OBJECTS WHERE OWNER = :OWNER GROUP BY OBJECT_TYPE",           # 데이터 사전에서 대상 스키마의 객체 종류별 개수 조회
                   OWNER=DB_SCHEMA)
    return {"exists": exists, "missing_privileges": sorted(REQUIRED_PRIVILEGES - privileges),                           # 대상 스키마 상태와 부족 권한을 정렬된 목록으로 반환
            "objects": dict(cursor.fetchall())}


# ==============================================================
# DDL 계획과 현재 스키마를 대조하고 --execute에서만 문장을 순서대로 실행
# 기본 실행에도 Oracle 조회가 필요하다.
# Oracle DDL은 암시적 커밋이 수반되므로 중간 실패가 앞서 성공한 객체 변경까지 되돌리지는 않는다.
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="무역 Oracle 테이블 생성 (기본: 계획만)")                                          # 기본 동작이 계획 출력임을 CLI 도움말에 표시
    parser.add_argument("--execute", action="store_true", help="DDL 실행")                                                # 명시적으로 선택해야 Oracle 객체 생성 문장을 실행
    args = parser.parse_args()                                                                                          # --execute 플래그를 argparse가 Boolean으로 파싱
    planned = statements(ddl_file(DDL_NAME).read_text(encoding="utf-8"))                                                          # SQL 파일을 UTF-8로 읽어 안전 검사를 거친 문장 목록 구성
    counts = {prefix: sum(item.startswith(prefix) for item in planned) for prefix in ALLOWED}                           # 문장 종류별로 실행 예정 건수를 먼저 계산

    with connect() as connection, connection.cursor() as cursor:                                                        # 연결과 cursor를 함께 관리하고 블록 종료 시 모두 닫음
        state = schema_state(cursor)                                                                                    # 기본 모드에서도 실제 스키마·권한·객체 정보를 읽음
        print(f"대상 스키마 {DB_SCHEMA}: {'있음' if state['exists'] else '없음'} · 현재 객체 {state['objects'] or '없음'}")            # DDL 대상 스키마의 현재 상태를 출력
        print("실행할 문장:", ", ".join(f"{name.replace(' IF NOT EXISTS', '')} {count}" for name, count in counts.items()))  # 종류별 예정 문장 건수 표시

        if not state["exists"] or state["missing_privileges"]:                                                          # 스키마 미생성 또는 권한 부족이면 DDL 실행 불가
            print(f"선행 조건 미충족. 부족한 권한: {state['missing_privileges']}")                                                  # 필요한 조치만 출력하고 접속 비밀은 노출하지 않음
            print("ADMIN 이 01_create_schema_admin.sql 을 실행해야 합니다.")          # 스키마 준비를 위한 별도 사전 절차 안내
            raise SystemExit(1 if args.execute else 0)                                                                  # 계획 모드는 정상 종료, 실제 실행 모드는 오류 코드 반환

        if not args.execute:                                                                                            # 권한 확인과 계획 출력 뒤 실제 DDL 실행을 건너뜀
            print("계획만 출력했습니다. DB 에 아무것도 만들지 않았습니다.")                                                                   # 읽기만 수행하고 스키마 변경은 없음을 안내
            return                                                                                                      # --execute 없이 DDL 반복문에 진입하지 않음

        for number, statement in enumerate(planned, start=1):                                                           # SQL 파일의 선언 순서를 유지하면서 표시용 번호 부여
            try:                                                                                                        # DDL은 암시적 커밋이므로 문장별 오류 위치를 기록
                cursor.execute(statement)                                                                               # 검토된 파일 순서를 유지해 DDL과 코멘트 문장을 한 건씩 실행
            except Exception:                                                                                           # 실패한 문장 위치를 알린 후 같은 예외를 호출자에 전파
                print(f"{number}/{len(planned)} 번째 문장에서 실패: {statement.splitlines()[0]}")                               # 실패 번호와 첫 줄만 보여 실행 위치 확인
                raise                                                                                                   # 원래 Oracle 예외를 상위 호출자에게 전파
        print(f"{len(planned)}개 문장 실행 완료 · 객체 {schema_state(cursor)['objects']}")                                       # 완료 후 데이터가 아닌 생성 객체 목록을 다시 조회해 출력


if __name__ == "__main__":
    main()                                                                                                              # python -m 실행 시에만 CLI와 Oracle 조회·DDL 분기 시작
