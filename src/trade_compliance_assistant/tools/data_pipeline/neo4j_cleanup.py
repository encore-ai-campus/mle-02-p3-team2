"""공유 Neo4j 에서 Steam(SG_)과 신규 무역(TCA_) 외의 데이터를 백업하고 삭제합니다 (2026-12-16 그래프 적재 전 정리).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.neo4j_cleanup
      -> 계획 (기본): 보존·삭제 대상 건수만 읽어 출력한다
  ... neo4j_cleanup --backup
      -> 삭제 대상의 노드·관계를 data/ 아래 파일로 내려받는다 (Neo4j 는 읽기만)
  ... neo4j_cleanup --execute --confirm-database <이름> --backup-dir <백업 폴더>
      -> 백업 건수가 현재 삭제 대상과 같을 때만 삭제한다
  ... neo4j_cleanup --restore <백업 폴더> --confirm-database <이름>
      -> 백업의 노드·관계를 다시 만든다 (제약·인덱스는 삭제하지 않으므로 복구 대상이 아니다)
  ... neo4j_cleanup --target tca [위 옵션]
      -> 삭제 대상을 'TCA_ 라벨이 붙은 노드와 그 관계'로 바꾼다 (신규 모델 적재 전 옛 TCA_ 그래프 정리용).
         보존 대상은 TCA_ 가 아닌 모든 노드(Steam SG_ 포함)이며, 계획·백업·삭제·복구 절차는 같다

보존 접두사(SG_·TCA_) 라벨이 하나라도 붙은 노드는 남기고 나머지 노드와 그 관계가 삭제 대상입니다.
"""

import argparse                                                                                                   # dry-run·백업·삭제·복구 모드와 경로 옵션 처리
import datetime                                                                                                   # 시간별 백업 폴더 이름 구성
import gzip                                                                                                       # 노드·관계 JSONL 백업을 gzip 압축
import json                                                                                                       # manifest와 속성 레코드 직렬화·역직렬화
from pathlib import Path                                                                                          # 백업 대상·복구 디렉터리를 경로 객체로 표현
from collections.abc import Iterator                                                                              # 제너레이터 반환 타입 표기

from neo4j.spatial import CartesianPoint, Point, WGS84Point                                                       # Neo4j 좌표 속성의 SRID를 보존하며 복원
from neo4j.time import Date, DateTime, Duration, Time                                                             # Neo4j 날짜·시각·기간 타입을 왕복 변환
from neo4j import Session                                                                                         # Neo4j 세션 타입 표기

from common.neo4j_connection import create_neo4j_driver

# argparse는 CLI 동작을 분기하고 gzip/json은 백업 파일을 압축·직렬화한다.
# Neo4j 자료형은 JSON에서 표현할 수 없는 날짜·기간·좌표 속성을 유형 정보를 포함해 왕복 변환한다.

BACKUP_ROOT = Path("data/trade_compliance_assistant/neo4j_backup")                                                # Git 제외 경로
KEEP_PREFIXES = ["SG_", "TCA_"]                                                                                   # Steam(공용 SG_NODE 포함), 신규 무역
# 삭제 대상 조건. 아래 Cypher 가 모두 이 조건 하나를 쓴다
TARGET = "none(l IN labels({n}) WHERE any(p IN $keep WHERE l STARTS WITH p))"
PARAMS = {"keep": KEEP_PREFIXES}
TCA_TARGET = "any(l IN labels({n}) WHERE l STARTS WITH 'TCA_')"                                                   # --target tca: TCA_ 라벨 노드가 삭제 대상



# ==============================================================
# 삭제 대상 조건(TARGET 형식)에 맞는 건수·삭제·내보내기 Cypher 묶음
# ==============================================================
def build_queries(target: str) -> dict[str, str]:
    return {
        "nodes": f"MATCH (n) WHERE {target.format(n='n')} RETURN count(n) AS total",
        "relationships": (f"MATCH (a)-[r]->(b) WHERE ({target.format(n='a')}) OR ({target.format(n='b')}) "
                          "RETURN count(r) AS total"),
        "crossing": (f"MATCH (a)-[r]-(b) WHERE ({target.format(n='a')}) AND NOT ({target.format(n='b')}) "
                     "RETURN count(r) AS total"),                                                                 # 삭제 대상과 보존 대상을 잇는 관계 (0 이 아니면 삭제하지 않음)
        "delete": (f"MATCH (n) WHERE {target.format(n='n')} "
                   "CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 1000 ROWS"),
        "export_nodes": (f"MATCH (n) WHERE {target.format(n='n')} "
                         "RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS properties"),
        "export_relationships": (f"MATCH (a)-[r]->(b) WHERE {target.format(n='a')} "
                                 "RETURN type(r) AS type, elementId(a) AS start, elementId(b) AS end, "
                                 "properties(r) AS properties"),
    }


TOTALS = ("CALL () { MATCH (n) RETURN count(n) AS nodes } "
          "CALL () { MATCH ()-[r]->() RETURN count(r) AS relationships } RETURN nodes, relationships")
TEMPORAL = {"date": Date, "datetime": DateTime, "time": Time}


# ==============================================================
# 속성 값 <-> JSON. 날짜·기간·좌표는 종류를 함께 적고, 모르는 형은 백업을 중단한다
# ==============================================================
# ==============================================================
# Neo4j 속성을 복구 가능한 JSON 값으로 직렬화
# ==============================================================
def encode(value: object) -> object:

    if value is None or isinstance(value, (bool, int, float, str)):
        return value                                                                                              # JSON에서 직접 표현할 수 있는 스칼라 값은 유형 표식 없이 보존

    if isinstance(value, Point):
        return {"__type": "point", "srid": value.srid, "value": list(value)}                                      # 좌표계 식별자와 좌표값을 함께 직렬화

    if isinstance(value, Duration):
        return {"__type": "duration", "value": [value.months, value.days, value.seconds, value.nanoseconds]}      # 월·일·초·나노초 단위를 각각 보존

    if isinstance(value, list):
        return [encode(item) for item in value]                                                                   # 리스트 요소도 재귀적으로 동일한 타입 규칙 적용

    for name, type_ in TEMPORAL.items():                                                                          # 등록된 Neo4j 시간 타입 중 실제 객체의 클래스를 찾음

        if isinstance(value, type_):
            return {"__type": name, "value": value.iso_format()}                                                  # 복원 가능한 ISO 표기와 타입 이름을 저장
    raise TypeError(f"백업할 수 없는 속성 형: {type(value).__name__}")


# ==============================================================
# 백업의 유형 표식을 Neo4j 드라이버 값으로 역직렬화
# ==============================================================
def decode(value: object) -> object:

    if isinstance(value, list):
        return [decode(item) for item in value]                                                                   # 리스트 안에 든 표식 객체까지 재귀 복원

    if not isinstance(value, dict):
        return value                                                                                              # 유형 표식 딕셔너리가 아닌 JSON 스칼라는 그대로 반환
    kind, raw = value["__type"], value["value"]                                                                   # 백업 시 저장한 속성 타입과 원시 값을 분해

    if kind == "point":
        point_type = WGS84Point if value["srid"] in (4326, 4979) else CartesianPoint                              # 지리 좌표 SRID는 WGS84, 그 밖에는 직교 좌표 타입 선택
        return point_type(raw)                                                                                    # 백업 좌표를 해당 Neo4j 드라이버 객체로 복원

    if kind == "duration":
        months, days, seconds, nanoseconds = raw                                                                  # 저장한 네 기간 구성 요소를 튜플 언패킹
        return Duration(months=months, days=days, seconds=seconds, nanoseconds=nanoseconds)                       # 같은 단위 값을 기간 객체로 복구
    return TEMPORAL[kind].from_iso_format(raw)                                                                    # 표식에 지정된 Neo4j 시간 클래스로 ISO 값 파싱


# ==============================================================
# 단일 건수 조회를 실행하고 정수 결과를 반환
# ==============================================================
def one(session: Session, query: str, params: dict | None = None) -> int:
    return session.run(query, PARAMS if params is None else params).single()["total"]                                                           # 공통 보존 접두사 파라미터로 단일 건수 조회 후 정수 반환


# ==============================================================
# 백업: 노드·관계를 한 줄에 하나씩 gzip JSON 으로 쓰고 건수를 manifest 에 남긴다
# ==============================================================
def backup(session: Session, queries: dict[str, str], params: dict, target_name: str) -> Path:
    """삭제 후보 노드·관계를 Gzip JSONL로 기록하고 건수를 manifest에 저장한다.

    지원되는 Neo4j 속성은 JSON 형태로 변환한다. 표현할 수 없는 속성은 손실 변환하지 않고
    중단한다. manifest 건수 대조는 백업 내용 전체의 동일성을 보증하는 검사는 아니다.
    """
    directory = BACKUP_ROOT / datetime.datetime.now().strftime("%Y%m%d_%H%M%S")                                   # 실행 시각별 새 백업 경로 구성
    directory.mkdir(parents=True)                                                                                 # 부모 경로를 만들며 같은 시각 폴더가 있으면 덮어쓰지 않고 실패
    counts = {}                                                                                                   # 노드 및 관계별로 실제 기록한 JSONL 행 수

    for name, query in (("nodes", queries["export_nodes"]), ("relationships", queries["export_relationships"])):                        # 삭제 후보 노드와 연결 관계를 각각 내보냄
        counts[name] = 0                                                                                          # 현재 백업 유형의 레코드 수 초기화

        with gzip.open(directory / f"{name}.jsonl.gz", "wt", encoding="utf-8") as file:

            for record in session.run(query, params):                                                             # 현재 삭제 대상에 해당하는 조회 결과를 순차적으로 읽음
                row = record.data()                                                                               # 시작·끝 ID, 라벨·관계 종류 및 속성을 딕셔너리화
                row["properties"] = {key: encode(value) for key, value in record["properties"].items()}           # 지원되는 Neo4j 전용 속성을 JSON 표식 값으로 변환
                file.write(json.dumps(row, ensure_ascii=False) + "\n")                                            # 유니코드를 보존한 JSON 레코드 한 줄 기록
                counts[name] += 1                                                                                 # 저장된 레코드 수를 manifest용으로 집계
    (directory / "manifest.json").write_text(json.dumps({**counts, "keep": KEEP_PREFIXES, "target": target_name}), encoding="utf-8")     # 백업 건수와 보존 접두사를 manifest로 기록
    return directory                                                                                              # 생성한 백업 폴더를 호출자에게 전달


# ==============================================================
# 압축 JSONL 파일에서 노드·관계 레코드를 순차 읽기
# ==============================================================
def read_rows(path: Path) -> Iterator[dict]:

    with gzip.open(path, "rt", encoding="utf-8") as file:

        for line in file:                                                                                         # 압축 JSONL을 한 줄씩 읽어 메모리 사용량을 제한
            row = json.loads(line)                                                                                # JSON 객체 한 건을 일반 dict로 파싱
            row["properties"] = {key: decode(value) for key, value in row["properties"].items()}                  # Neo4j 타입 표식 속성을 드라이버 타입으로 복원
            yield row                                                                                             # 제너레이터로 한 행씩 복구기에 전달


# ==============================================================
# 복구: 임시 속성 _restore_id 로 노드를 만들고 관계를 이은 뒤 임시 속성을 지운다
# ==============================================================
def restore(session: Session, directory: Path) -> None:
    """노드를 CREATE한 뒤 임시 복구 키로 관계를 연결하고 임시 표식·인덱스를 제거한다.

    기존 노드를 찾아 합치는 동작이 아니므로 같은 백업을 재실행하면 중복 노드가 생길 수 있다.
    복구 뒤 제약·업무 인덱스 생성은 수행하지 않는다.
    """
    session.run("CREATE INDEX neo4j_restore_id IF NOT EXISTS FOR (n:RestoreTmp) ON (n._restore_id)").consume()    # 임시 복구 키 조회용 인덱스를 생성
    session.run("CALL db.awaitIndexes(300)").consume()                                                            # 복구 전에 인덱스 사용 가능 상태까지 대기
    groups: dict[tuple, list] = {}                                                                                # 동일 라벨 구성을 가진 노드끼리 배치할 그룹

    for row in read_rows(directory / "nodes.jsonl.gz"):                                                           # 백업 노드를 순차 읽어 원래 라벨 조합별로 분류
        groups.setdefault(tuple(row["labels"]), []).append(row)                                                   # 같은 라벨 조합의 노드 목록 누적

    for labels, rows in groups.items():                                                                           # 라벨 조합마다 동일한 CREATE 구문으로 노드 배치 복구
        text = ":".join(f"`{label}`" for label in (*labels, "RestoreTmp"))                                        # 백업 라벨에 임시 추적 라벨을 더해 동적 라벨 부분 구성

        for start in range(0, len(rows), 1000):                                                                   # Neo4j에 넘기는 노드 수를 1,000개 단위로 제한
            session.run(f"UNWIND $rows AS row CREATE (n:{text}) SET n = row.properties, n._restore_id = row.id",
                        rows=rows[start:start + 1000]).consume()                                                  # 백업 노드를 CREATE하고 임시 키로 원본 element ID 연결
    types: dict[str, list] = {}                                                                                   # 관계 종류마다 복구할 관계 행을 모을 목록

    for row in read_rows(directory / "relationships.jsonl.gz"):                                                   # 관계 JSONL을 읽어 타입별로 그룹화
        types.setdefault(row["type"], []).append(row)                                                             # 시작·끝 임시 키 및 관계 속성을 목록에 추가

    for type_, rows in types.items():                                                                             # 각 타입의 관계를 임시 복구 키로 연결

        for start in range(0, len(rows), 1000):                                                                   # 관계도 1,000개씩 제한해 트랜잭션 호출
            session.run("UNWIND $rows AS row MATCH (a:RestoreTmp {_restore_id: row.start}), "
                        f"(b:RestoreTmp {{_restore_id: row.end}}) CREATE (a)-[r:`{type_}`]->(b) "
                        "SET r = row.properties", rows=rows[start:start + 1000]).consume()                        # 원래 관계 타입과 속성으로 관계를 생성
    session.run("MATCH (n:RestoreTmp) CALL (n) { REMOVE n:RestoreTmp, n._restore_id } "
                "IN TRANSACTIONS OF 1000 ROWS").consume()                                                         # 복구가 끝난 모든 노드에서 임시 라벨과 식별 속성 제거
    session.run("DROP INDEX neo4j_restore_id IF EXISTS").consume()                                                # 복구용 임시 인덱스만 제거


def main() -> None:
    """기본 상태 조회, 백업, 삭제, 복구 중 인자로 명시한 동작만 수행한다.

    --execute와 --restore는 현재 DB 이름 재확인이 필요하다. 삭제는 보존 대상과 교차 관계가
    없고 지정 백업의 manifest 건수가 대상과 일치할 때 시작한다. 기본 실행도 Neo4j에 접속해
    현재 건수를 조회하므로 DB 연결 없는 오프라인 계획 명령은 아니다.
    """
    parser = argparse.ArgumentParser()                                                                            # 사용자가 요청한 읽기·백업·삭제·복구 동작 선택 CLI
    parser.add_argument("--backup", action="store_true")                                                          # 삭제 후보를 백업 파일로 내보내는 읽기 작업 요청
    parser.add_argument("--execute", action="store_true")                                                         # 확인 조건 통과 시 비보존 그래프를 실제 삭제하는 옵션
    parser.add_argument("--restore", type=Path)                                                                   # 지정한 백업 폴더에서 노드·관계를 재생성
    parser.add_argument("--backup-dir", type=Path)                                                                # 삭제 전 manifest와 대조할 백업 경로
    parser.add_argument("--target", choices=("other", "tca"), default="other")                                    # other: SG_·TCA_ 외 데이터(기본), tca: TCA_ 그래프
    parser.add_argument("--confirm-database")                                                                     # 쓰기 동작 전에 서버가 알려 준 DB 이름 재확인
    args = parser.parse_args()                                                                                    # 명령행 옵션을 실행 모드로 구성
    queries = build_queries(TCA_TARGET if args.target == "tca" else TARGET)                                        # 선택한 삭제 대상 조건의 Cypher 묶음
    params = {} if args.target == "tca" else PARAMS                                                               # 대상 조건이 쓰는 바인드 (tca 는 없음)
    driver = create_neo4j_driver()                                                                                # 공유 Neo4j 설정으로 드라이버를 열어 현재 상태 조회

    try:
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]               # 실제 연결된 데이터베이스 이름 확인

        with driver.session(database=database) as session:                                                        # 모든 작업을 확인한 단일 대상 DB 세션으로 수행

            if (args.execute or args.restore) and args.confirm_database != database:
                raise SystemExit(f"--confirm-database {database} 를 함께 지정해야 합니다.")                                 # 삭제·복구 시 DB 확인 값이 일치하지 않으면 중단

            if args.restore:
                restore(session, args.restore)                                                                    # 선택된 백업 노드와 관계를 복구하며 같은 백업 재실행은 중복 생성 위험이 있음
                print("복구 완료:", session.run(TOTALS).data())                                                       # 복구 후 전체 건수를 출력해 상태 확인
                return                                                                                            # 복구 모드에서는 이후 삭제 계획 경로에 진입하지 않음
            totals = session.run(TOTALS).single().data()                                                          # DB 전체 노드 및 관계 건수 조회
            nodes, relationships, crossing = (one(session, query, params)
                                              for query in (queries["nodes"], queries["relationships"], queries["crossing"]))    # 삭제 후보와 보존 그래프 연결 관계 건수를 조회
            print(f"[{database}] 현재 노드 {totals['nodes']:,} · 관계 {totals['relationships']:,}")
            print(f"  삭제 대상 노드 {nodes:,} · 관계 {relationships:,} · 보존 대상과 잇는 관계 {crossing}")
            print(f"  삭제 후 예상 노드 {totals['nodes'] - nodes:,} · 관계 {totals['relationships'] - relationships:,}")

            if args.backup:
                print("백업:", backup(session, queries, params, args.target))                                                                     # 선택한 경우 삭제 실행 전에 후보 자료를 gzip JSONL로 내보냄

            if not args.execute:
                return                                                                                            # 기본 계획 또는 백업 전용 모드에서는 삭제하지 않고 종료

            if crossing:
                raise SystemExit("보존 대상과 이어진 관계가 있어 삭제하지 않습니다.")                                                  # 보존 대상의 연결을 끊을 위험이 있으면 삭제 차단

            if not args.backup_dir:
                raise SystemExit("--backup-dir 가 필요합니다.")                                                         # 삭제 대상 건수 확인에 사용할 백업 경로가 없으면 중단
            manifest = json.loads((args.backup_dir / "manifest.json").read_text(encoding="utf-8"))                # 백업 시점의 노드·관계 수를 읽음

            if (manifest["nodes"], manifest["relationships"]) != (nodes, relationships):
                raise SystemExit("백업 건수가 현재 삭제 대상과 달라 삭제하지 않습니다.")                                                # 백업과 현재 대상 수가 다르면 오래된 백업으로 삭제하지 않음
            session.run(queries["delete"], params).consume()                                                                 # 확인된 보존 접두사 밖 노드와 연결 관계를 배치 삭제
            print("삭제 후:", session.run(TOTALS).data())                                                            # 삭제 뒤 전체 잔여 건수를 조회
    finally:
        driver.close()                                                                                            # 계획·백업·복구·삭제 경로와 무관하게 드라이버 연결 해제


if __name__ == "__main__":
    main()
