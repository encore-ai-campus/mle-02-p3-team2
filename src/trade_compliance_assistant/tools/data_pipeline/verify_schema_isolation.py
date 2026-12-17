"""무역 TCA_ 객체 밖의 DB 객체·데이터가 작업 전후에 달라지지 않았는지 읽기 전용으로 비교합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.verify_schema_isolation capture <이름>
  uv run python -m trade_compliance_assistant.tools.data_pipeline.verify_schema_isolation compare <전> <후>

대상: Oracle 이 관리하지 않는 모든 계정의 객체 중, ACADEMY_USER 가 볼 수 있고
      TRADE_COMPLIANCE_ASSISTANT 의 TCA_ 객체(그 테이블의 인덱스·LOB 포함)가 아닌 것.
기록: 객체(종류·상태·마지막 DDL 시각), 시노님의 대상, 시퀀스의 LAST_NUMBER, 테이블의 행 수와 MAX(ORA_ROWSCN).
"""

import json                                                                                                                           # snapshot JSON 파일 직렬화와 파일 간 상태 비교
import sys                                                                                                                            # 하위 명령 인자와 종료 코드를 처리

import oracledb                                                                                                                       # Oracle 연결·커서 타입 표기

from .tca_support import PROJECT_ROOT, SCHEMA, open_connection

# JSON은 스냅샷을 파일로 저장하고 sys.argv는 capture/compare 하위 명령을 읽는다.
# Oracle 연결은 capture에만 필요하고 compare는 저장된 JSON 두 개만 다룬다.

SNAPSHOT_DIR = PROJECT_ROOT / "logs" / "trade_compliance_assistant" / "schema_isolation"                                              # DB 객체 스냅샷을 보관할 로컬 로그 경로
OWNERS = "SELECT USERNAME FROM ALL_USERS WHERE ORACLE_MAINTAINED = 'N'"                                                               # Oracle 관리 계정을 제외할 조회 조건


# ==============================================================
# SELECT 결과 행을 가져오는 작은 조회 보조 함수
# ==============================================================
def rows_of(cursor: oracledb.Cursor, sql: str) -> list[tuple]:
    cursor.execute(sql)                                                                                                               # 읽기 전용 cursor에 메타데이터 또는 행 수 조회 SQL 실행
    return cursor.fetchall()                                                                                                          # 결과 행을 튜플 목록으로 반환


# ==============================================================
# 비교에서 제외할 TCA_ 관리 대상 객체 이름 계산
# ==============================================================
def in_scope_names(cursor: oracledb.Cursor) -> set[str]:
    """TCA_ 테이블·시퀀스·뷰와 그 테이블의 인덱스·LOB 세그먼트 이름을 모은다."""
    names = set()                                                                                                                     # TCA_ 테이블과 그 부속 인덱스·LOB 등 제외할 객체명

    for sql in (f"SELECT OBJECT_NAME FROM ALL_OBJECTS WHERE OWNER = '{SCHEMA}' AND "
                "(OBJECT_NAME LIKE 'TCA\\_%' ESCAPE '\\' OR OBJECT_NAME LIKE 'SEQ\\_TCA\\_%' ESCAPE '\\')",
                f"SELECT INDEX_NAME FROM ALL_INDEXES WHERE TABLE_OWNER = '{SCHEMA}' AND TABLE_NAME LIKE 'TCA\\_%' ESCAPE '\\'",
                f"SELECT SEGMENT_NAME FROM ALL_LOBS WHERE OWNER = '{SCHEMA}' AND TABLE_NAME LIKE 'TCA\\_%' ESCAPE '\\'",
                f"SELECT INDEX_NAME FROM ALL_LOBS WHERE OWNER = '{SCHEMA}' AND TABLE_NAME LIKE 'TCA\\_%' ESCAPE '\\'"):
        names.update(row[0] for row in rows_of(cursor, sql))                                                                          # 네 데이터 사전 조회에서 확인된 관리 대상 이름을 하나의 집합에 누적
    return names                                                                                                                      # 비교에서 제외할 TCA 소유 객체명 반환


# ==============================================================
# 관리 대상 밖 객체·테이블의 기준 상태를 수집
# ==============================================================
def capture(connection: oracledb.Connection) -> dict:
    """TCA_ 관리 대상 밖의 객체·시노님·시퀀스 및 테이블 행 수·ORA_ROWSCN을 수집한다.

    조회 권한이 없는 테이블은 예외 유형을 기록하고 나머지 대상은 계속 조사한다. 결과는
    변경 전후의 범위 확인용이며 테이블 행 내용 전체를 보관하는 백업은 아니다.
    """
    snapshot = {"objects": {}, "synonyms": {}, "sequences": {}, "tables": {}}                                                         # 객체 종류별 스냅샷 저장소

    with connection.cursor() as cursor:
        cursor.arraysize = 5000                                                                                                       # 데이터 사전 대량 조회를 위한 fetch 크기
        scope = in_scope_names(cursor)                                                                                                # 프로젝트가 관리하는 TCA_ 객체 이름을 미리 계산

        def outside(owner: str, name: str) -> bool:
            return not (owner == SCHEMA and name in scope)                                                                            # TCA 스키마의 명시적 관리 객체만 비교 대상에서 제외

        for owner, name, kind, status, changed in rows_of(
                cursor, "SELECT OWNER, OBJECT_NAME, OBJECT_TYPE, STATUS, TO_CHAR(LAST_DDL_TIME, 'YYYY-MM-DD HH24:MI:SS') "
                        f"FROM ALL_OBJECTS WHERE OWNER IN ({OWNERS}) AND SUBOBJECT_NAME IS NULL"):
            if outside(owner, name):                                                                                                  # 관리 대상이 아닌 객체 상태만 변경 전후 비교용으로 기록
                snapshot["objects"][f"{owner}.{name} ({kind})"] = [status, changed]                                                   # 상태와 마지막 DDL 시각 보관

        for owner, name, target_owner, target in rows_of(
                cursor, "SELECT OWNER, SYNONYM_NAME, TABLE_OWNER, TABLE_NAME FROM ALL_SYNONYMS "
                        f"WHERE OWNER IN ({OWNERS})"):
            snapshot["synonyms"][f"{owner}.{name}"] = f"{target_owner}.{target}"                                                      # 시노님이 가리키는 소유자·객체명 기록

        for owner, name, last in rows_of(
                cursor, f"SELECT SEQUENCE_OWNER, SEQUENCE_NAME, LAST_NUMBER FROM ALL_SEQUENCES WHERE SEQUENCE_OWNER IN ({OWNERS})"):
            if outside(owner, name):                                                                                                  # 관리 대상이 아닌 시퀀스의 현재 다음 값 기록
                snapshot["sequences"][f"{owner}.{name}"] = int(last)                                                                  # Oracle 숫자 타입을 JSON 정수로 보관
        tables = rows_of(cursor, f"SELECT OWNER, TABLE_NAME FROM ALL_TABLES WHERE OWNER IN ({OWNERS})")                               # 검사 가능한 사용자 테이블 목록 조회

        for owner, name in sorted(tables):                                                                                            # 반복 결과를 재현 가능하도록 소유자·테이블 이름순으로 처리

            if not outside(owner, name):
                continue                                                                                                              # 현재 작업 대상 TCA 객체는 행 수 스냅샷에서 제외

            try:
                count, scn = rows_of(cursor, f'SELECT COUNT(*), MAX(ORA_ROWSCN) FROM "{owner}"."{name}"')[0]                          # 테이블 건수와 최대 변경 SCN 조회
                snapshot["tables"][f"{owner}.{name}"] = [int(count), int(scn) if scn is not None else None]                           # NULL 가능 SCN을 보존 가능한 정수로 변환
            except Exception as error:                                                                                                # 내부 객체 등 조회할 수 없는 것은 사유만 남긴다
                snapshot["tables"][f"{owner}.{name}"] = ["조회 불가", type(error).__name__]                                               # 실패 원문 대신 예외 유형만 안전하게 저장
    return snapshot                                                                                                                   # 네 종류의 DB 상태를 직렬화 가능한 구조로 반환


# ==============================================================
# 두 스냅샷의 구역별 추가·삭제·변경을 집계
# ==============================================================
def compare(before: dict, after: dict) -> int:
    """네 스냅샷 섹션의 추가·삭제·변경을 표시하고 차이 건수 합계를 반환한다."""
    total = 0                                                                                                                         # 섹션별 추가·삭제·변경 수 누적

    for section in ("objects", "synonyms", "sequences", "tables"):
        old, new = before[section], after[section]                                                                                    # 현재 객체 분류의 전·후 스냅샷 맵
        changes = [f"  추가 {key}: {new[key]}" for key in sorted(new.keys() - old.keys())]                                              # 후에만 나타난 키 목록 생성
        changes += [f"  삭제 {key}: {old[key]}" for key in sorted(old.keys() - new.keys())]                                             # 전에만 있었던 키를 추가해 삭제 상태 표시
        changes += [f"  변경 {key}: {old[key]} -> {new[key]}" for key in sorted(old.keys() & new.keys())
                    if old[key] != new[key]]
        print(f"{section}: 전 {len(old):,} / 후 {len(new):,} / 차이 {len(changes)}")
        print("\n".join(changes[:50]), end="\n" if changes else "")
        total += len(changes)                                                                                                         # 현재 섹션의 변동 항목 수 누적
    return total                                                                                                                      # 모든 상태 범주의 차이 건수 반환


# ==============================================================
# capture 또는 파일 전용 compare 명령 선택
# ==============================================================
def main() -> None:
    """capture는 Oracle 읽기 전용 스냅샷을 새 파일로 저장하고 compare는 DB 없이 파일을 비교한다.

    capture는 기존 파일을 덮어쓰지 않으며 실행 시 DB 메타데이터와 행 수를 조회한다. 오프라인
    비교만 필요하면 compare 하위 명령을 선택한다.
    """
    sys.stdout.reconfigure(encoding="utf-8")                                                                                          # 터미널에서 한글 객체명을 표시할 UTF-8 출력 설정
    action, *names = sys.argv[1:] or [""]                                                                                             # 첫 인자를 하위 명령으로, 나머지를 파일명 식별자로 분리

    if action == "capture" and len(names) == 1:
        path = SNAPSHOT_DIR / f"{names[0]}.json"                                                                                      # 사용자 이름의 신규 스냅샷 파일 경로

        if path.exists():
            raise SystemExit(f"이미 있는 스냅샷은 덮어쓰지 않습니다: {path}")                                                                         # 기존 기준 파일을 보존하고 재사용 이름 충돌 차단

        with open_connection() as connection:

            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")                                                                           # 스냅샷 수집 트랜잭션에서 DB 변경 방지
            snapshot = capture(connection)                                                                                            # 허용된 데이터 사전과 테이블 행 수 정보 수집
            connection.rollback()                                                                                                     # 읽기 전용 트랜잭션 종료
        SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)                                                                               # 로컬 로그 폴더가 없으면 생성
        path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")                                         # 새 JSON 파일에 현재 기준 상태 기록
        owners = sorted({key.split(".")[0] for key in snapshot["objects"]})                                                           # 저장된 객체명에서 고유 소유자 목록 구성
        print(f"저장: {path}\n계정 {owners}\n객체 {len(snapshot['objects']):,} / 시노님 {len(snapshot['synonyms']):,} / "
              f"시퀀스 {len(snapshot['sequences']):,} / 테이블 {len(snapshot['tables']):,}")
    elif action == "compare" and len(names) == 2:
        before, after = (json.loads((SNAPSHOT_DIR / f"{name}.json").read_text(encoding="utf-8")) for name in names)                   # 지정한 두 로컬 스냅샷만 로드
        total = compare(before, after)                                                                                                # DB 연결 없이 저장된 구조별 차이 집계
        print("작업 대상 밖의 변경 없음" if total == 0 else f"차이 {total}건 - 원인을 확인하세요.")
        raise SystemExit(1 if total else 0)                                                                                           # 차이가 있으면 비정상 종료 상태로 전달
    else:
        raise SystemExit("사용법: capture <이름> | compare <전> <후>")


if __name__ == "__main__":
    main()
