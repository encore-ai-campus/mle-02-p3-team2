"""Oracle 관세율을 Neo4j 용 세번별 JSON 노드(M3 모델)로 바꾸고 원본 행으로 되돌려 검증한다 (dry-run 전용).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_tca_tariff_graph
      -> 정책이 허용하는 영역의 관세율을 변환하고, 원본 행 복원·독립 검증을 한 뒤 결과만 출력한다
  ... build_tca_tariff_graph --territory KOR --report <결과 JSON 경로>
      -> 영역 하나만 변환하고 결과를 JSON 파일에도 남긴다

Oracle 은 읽기 전용 트랜잭션으로만 읽고, Neo4j 에는 접속하지 않는다. 적재(쓰기)는 이 도구에 없다.
모델 설계: local_docs/design/TRADE_GRAPHRAG_REDESIGN_20261218.md 14절 (세번별 JSON 속성, 감사 컬럼 제외)
"""

import argparse                                                                                                         # 영역 선택과 결과 파일 경로 인자 해석
import json                                                                                                             # 세율 목록의 JSON 직렬화와 노드 왕복 시험
import re                                                                                                               # SQL Mapper 파일의 호출 ID 구분
import time                                                                                                             # 영역별 처리 시간 측정
from collections import defaultdict                                                                                     # 세번·세율별 구성 요소 묶음
from pathlib import Path                                                                                                # SQL Mapper 파일 경로 구성

import oracledb                                                                                                         # 숫자를 문자열로 읽는 출력 형식 핸들러 지정

from .oracle_connection import connect                                                                                  # ADMIN 차단이 적용된 공통 Oracle 연결
from .tca_graph_relations import CODE_COLUMNS                                                                           # 공통코드 컬럼 표 (코드명 속성 생성용)

HERE = Path(__file__).parent                                                                                            # SQL Mapper 파일이 있는 폴더

ENTRY_KEY = "TARIFF_ENTRY_ID"                                                                                           # 세율 한 건의 PK 컬럼
COMPONENT_KEY = ("TARIFF_ENTRY_ID", "COMPONENT_NO")                                                                     # 구성 요소의 PK 컬럼 (세율 ID, 구성 번호)
RATES_PROPERTY = "rates_json"                                                                                           # 세번 노드에서 세율 목록을 담는 속성 이름


# ==============================================================
# SQL Mapper 파일 읽기: '-- name: <ID>' 다음 문장을 ID 별로 묶는다
# ==============================================================
def load_mapper(file_name: str) -> dict[str, str]:
    text = (HERE / file_name).read_text(encoding="utf-8")                                                               # Mapper 파일 전체 문장
    statements = {}                                                                                                     # 호출 ID -> SQL 문장

    for block in re.split(r"^-- name: ", text, flags=re.M)[1:]:                                                         # 호출 ID 표지 기준으로 블록 분리
        name, _, sql = block.partition("\n")                                                                            # 첫 줄은 ID, 나머지는 SQL
        statements[name.strip()] = "\n".join(line for line in sql.splitlines() if not line.startswith("--")).strip()
    return statements                                                                                                   # 호출 ID 별 SQL 문장 사전


# ==============================================================
# 읽기 전용 Oracle 커서: 숫자는 값이 바뀌지 않게 문자열로 읽는다
# ==============================================================
def open_cursor() -> oracledb.Cursor:
    connection = connect()                                                                                              # ACADEMY_USER 로 Oracle 연결 (ADMIN 은 거절)

    def number_as_text(cursor, metadata):
        if metadata.type_code is oracledb.DB_TYPE_NUMBER:
            return cursor.var(str, arraysize=cursor.arraysize)                                                          # NUMBER 를 부동소수점 대신 문자열로 받음
    connection.outputtypehandler = number_as_text                                                                       # 이 연결의 모든 조회에 숫자 문자열 읽기 적용
    cursor = connection.cursor()                                                                                        # 조회 커서
    cursor.arraysize = 5000                                                                                             # 한 번에 가져올 행 수
    cursor.execute("SET TRANSACTION READ ONLY")                                                                         # 이후 쓰기 문장은 Oracle 이 거절하도록 보호
    return cursor                                                                                                       # 읽기 전용 커서 반환


# ==============================================================
# SQL 한 건 실행 -> 열 이름(대문자)을 키로 하는 행 사전 목록
# ==============================================================
def fetch_rows(cursor: oracledb.Cursor, sql: str, binds: dict | None = None) -> list[dict]:
    cursor.execute(sql, binds or {})                                                                                    # 바인드 변수로 실행 (문자열 조립 없음)
    names = [column[0] for column in cursor.description]                                                                # 결과 열 이름 목록
    return [dict(zip(names, row)) for row in cursor.fetchall()]                                                         # 열 이름 키 사전으로 변환


# ==============================================================
# 영역 하나의 세율·구성 요소를 읽어 세번 노드(M3)와 영역 노드로 변환
# ==============================================================
def build_nodes(entries: list[dict], components: list[dict], territory: dict,
                code_names: dict | None = None) -> tuple[dict, list[dict]]:
    """세율 목록을 세번별 JSON 속성 노드로 만든다.

    영역 안에서 값이 하나뿐인 컬럼은 영역 노드에 한 번만 두고, 세번 JSON 에는 값이 있는 컬럼만 둔다.
    세율 값은 문자열 그대로 보관해 숫자 표현이 바뀌지 않는다. 감사 컬럼은 읽지 않았으므로 없다.
    """
    entry_columns = list(entries[0])                                                                                    # 세율 컬럼 목록 (SQL 의 SELECT 순서)
    component_columns = [name for name in components[0] if name != ENTRY_KEY]                                           # 구성 요소 컬럼 (부모 PK 는 부모에서 복원)
    entry_constants = {name: entries[0][name] for name in entry_columns                                                 # 영역 안에서 모든 행이 같은 값인 세율 컬럼
                       if name != "HS_CD" and len({row[name] for row in entries}) == 1}
    component_constants = {name: components[0][name] for name in component_columns                                      # 영역 안에서 모든 행이 같은 값인 구성 컬럼
                           if len({row[name] for row in components}) == 1}
    by_entry = defaultdict(list)                                                                                        # 세율 ID -> 구성 요소 목록

    for component in components:
        by_entry[component[ENTRY_KEY]].append(component)
    by_code = defaultdict(list)                                                                                         # 세번 -> 세율 목록 (PK 순서 유지)

    for entry in entries:
        by_code[entry["HS_CD"]].append(entry)
    names = {}                                                                                                          # 컬럼 -> {코드: 공통코드 이름} (세율 JSON 에 쓰인 코드만)

    for table, column, group in CODE_COLUMNS.values():
        rows = entries if table == "TARIFF_ENTRY" else components if table == "TARIFF_COMPONENT" else []                # 이 테이블의 행 (세율 또는 구성)

        if rows and column in rows[0]:
            names[column.lower()] = {code: (code_names or {}).get((group, code))                                        # 코드 값마다 이름 조회 (없으면 None 으로 검증이 잡음)
                                     for code in sorted({row[column] for row in rows if row[column]})}
    set_key = f"{territory['TERRITORY_CD']}:{territory['SOURCE_ARTIFACT_ID']}"                                          # 영역 노드 식별키 (영역 코드:원천 파일)
    code_nodes = []                                                                                                     # 세번 노드 목록

    for hs_cd, rows in by_code.items():
        rates = []                                                                                                      # 이 세번의 세율 객체 목록

        for entry in rows:
            rate = {name.lower(): value for name, value in entry.items()                                                # 값이 있고 영역 상수가 아닌 세율 컬럼만
                    if name != "HS_CD" and value is not None and name not in entry_constants}
            parts = [{name.lower(): component[name] for name in component_columns                                       # 값이 있고 상수가 아닌 구성 컬럼만
                      if component[name] is not None and name not in component_constants}
                     for component in by_entry.get(entry[ENTRY_KEY], [])]

            if parts:
                rate["components"] = parts                                                                              # 구성 요소가 있는 세율에만 목록 추가
            rates.append(rate)
        code_nodes.append({
            "tariff_code_key": f"{set_key}:{hs_cd}",                                                                    # 세번 노드 식별키
            "tariff_set_key": set_key,                                                                                  # 소속 영역 노드 식별키
            "hs_cd": hs_cd,                                                                                             # 국내 세번 (검색 조건)
            "hs6_cds": sorted({row["HS6_CD"] for row in rows if row["HS6_CD"]}),                                        # 6자리 HS 목록 (국제 HS 노드 연결용)
            "rate_kind_cds": sorted({row["RATE_KIND_CD"] for row in rows if row["RATE_KIND_CD"]}),                      # 세율 종류 목록 (검색 조건)
            "hs_code_keys": sorted({f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}:{row['HS_EDITION_ID']}:{hs_cd}"  # HS 코드 노드 키 (TCA_RATE_FOR 관계용)
                                    for row in rows}),
            "entry_ids": [row[ENTRY_KEY] for row in rows],                                                              # 원본 세율 PK 목록 (Oracle 대조용)
            "entry_count": len(rows),                                                                                   # 이 세번의 세율 건수
            "component_count": sum(len(by_entry.get(row[ENTRY_KEY], [])) for row in rows),                              # 이 세번의 구성 요소 건수
            RATES_PROPERTY: json.dumps(rates, ensure_ascii=False, separators=(",", ":")),                               # 세율·구성 요소 전체 (의미 있는 이름 유지)
        })
    set_node = {
        "tariff_set_key": set_key,                                                                                      # 영역 노드 식별키
        "territory_cd": territory["TERRITORY_CD"],                                                                      # 영역 코드 (KOR 등)
        "territory_kind_cd": territory["TERRITORY_KIND_CD"],                                                            # 영역 종류
        "territory_id": territory["TERRITORY_ID"],                                                                      # 영역 ID
        "source_artifact_id": territory["SOURCE_ARTIFACT_ID"],                                                          # 원천 파일 ID
        "data_usage_cd": territory["DATA_USAGE_CD"],                                                                    # 적재 시점의 이용 판정
        "entry_columns": entry_columns,                                                                                 # 세율 컬럼 전체 목록 (복원 시 NULL 채움)
        "component_columns": component_columns,                                                                         # 구성 요소 컬럼 전체 목록
        "entry_constants_json": json.dumps(entry_constants, ensure_ascii=False),                                        # 세율의 영역 공통 값
        "component_constants_json": json.dumps(component_constants, ensure_ascii=False),                                # 구성 요소의 영역 공통 값
        "code_names_json": json.dumps(names, ensure_ascii=False),                                                       # 세율·구성 코드의 공통코드 이름
        "entry_count": len(entries),                                                                                    # 영역 세율 건수
        "component_count": len(components),                                                                             # 영역 구성 요소 건수
    }
    return set_node, code_nodes                                                                                         # 영역 노드 1개와 세번 노드 목록


# ==============================================================
# 노드 -> 원본 행 복원 (모든 컬럼, 값 없음은 None)
# ==============================================================
def restore_rows(set_node: dict, code_nodes: list[dict]) -> tuple[list[dict], list[dict]]:
    entry_constants = json.loads(set_node["entry_constants_json"])                                                      # 세율 영역 공통 값
    component_constants = json.loads(set_node["component_constants_json"])                                              # 구성 요소 영역 공통 값
    entries, components = [], []                                                                                        # 복원된 세율·구성 요소 행

    for node in code_nodes:

        for rate in json.loads(node[RATES_PROPERTY]):
            row = {name: None for name in set_node["entry_columns"]}                                                    # 모든 컬럼을 None 으로 시작
            row.update(entry_constants)                                                                                 # 영역 공통 값 복원
            row.update({name.upper(): value for name, value in rate.items() if name != "components"})                   # 세율 고유 값 복원
            row["HS_CD"] = node["hs_cd"]                                                                                # 세번은 노드 속성에서 복원
            entries.append(row)

            for part in rate.get("components", []):
                component = {name: None for name in [ENTRY_KEY] + set_node["component_columns"]}                        # 구성 요소 전체 컬럼
                component.update(component_constants)                                                                   # 영역 공통 구성 값 복원
                component.update({name.upper(): value for name, value in part.items()})                                 # 구성 고유 값 복원
                component[ENTRY_KEY] = row[ENTRY_KEY]                                                                   # 부모 세율 PK 복원
                components.append(component)
    return entries, components                                                                                          # 복원된 원본 형태 행


# ==============================================================
# 그래프 규모 계산 (노드·관계 건수와 속성 바이트)
# ==============================================================
def graph_size(set_node: dict, code_nodes: list[dict]) -> dict:
    hs6_links = sum(len(node["hs6_cds"]) for node in code_nodes)                                                        # 세번 -> 국제 HS6 관계 수
    bytes_of = lambda node: len(json.dumps(node, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))            # 노드 속성의 UTF-8 직렬화 바이트
    return {
        "nodes": 1 + len(code_nodes),                                                                                   # 영역 노드 + 세번 노드
        "relationships": len(code_nodes) + hs6_links,                                                                   # 세번->영역 관계 + 세번->HS6 관계
        "property_bytes": bytes_of(set_node) + sum(bytes_of(node) for node in code_nodes),                              # 속성 직렬화 총 바이트 (저장 추정이 아닌 원시 크기)
        "max_code_node_bytes": max(bytes_of(node) for node in code_nodes),                                              # 가장 큰 세번 노드 바이트
    }


def main() -> None:
    """정책이 허용하는 영역마다 변환 -> 노드 왕복 -> 복원 -> 독립 검증을 수행하고 결과를 출력한다."""
    from .verify_tca_tariff_graph import verify_territory                                                               # 순환 import 를 피하기 위해 실행 시점에 가져옴

    parser = argparse.ArgumentParser()                                                                                  # 영역 선택과 결과 파일 인자
    parser.add_argument("--territory", help="변환할 영역 코드 (생략하면 정책 허용 영역 전체)")                                             # 예: KOR
    parser.add_argument("--report", help="결과를 JSON 으로 남길 파일 경로")                                                        # 생략하면 화면 출력만
    args = parser.parse_args()                                                                                          # 명령행 인자 해석
    cursor = open_cursor()                                                                                              # 읽기 전용 Oracle 커서
    mapper = load_mapper("build_tca_tariff_graph.sql")                                                                  # 변환용 SQL 문장 사전
    allowed = fetch_rows(cursor, mapper["allowed_territories"])                                                         # 정책이 허용하는 영역·원천 파일 목록
    print("[정책 허용 영역]", [(row["TERRITORY_CD"], row["DATA_USAGE_CD"]) for row in allowed])
    report, failed = {}, 0                                                                                              # 영역별 결과와 전체 실패 항목 수

    for territory in allowed:

        if args.territory and territory["TERRITORY_CD"] != args.territory:
            continue
        started = time.time()                                                                                           # 영역 처리 시작 시각
        binds = {"territory_kind_cd": territory["TERRITORY_KIND_CD"], "territory_id": territory["TERRITORY_ID"],
                 "source_artifact_id": territory["SOURCE_ARTIFACT_ID"]}                                                 # 영역 조회 바인드
        entries = fetch_rows(cursor, mapper["entry"], binds)                                                            # 세율 전체
        components = fetch_rows(cursor, mapper["component"], binds)                                                     # 구성 요소 전체
        set_node, code_nodes = build_nodes(entries, components, territory)                                              # M3 노드로 변환
        stored = json.loads(json.dumps([set_node] + code_nodes, ensure_ascii=False))                                    # Neo4j 에 저장했다 읽은 것과 같게 JSON 왕복
        results = verify_territory(cursor, stored[0], stored[1:], binds)                                                # 복원·독립 검증 (변환 함수와 별도 경로)
        size = graph_size(set_node, code_nodes)                                                                         # 노드·관계 규모
        print(f"\n[{territory['TERRITORY_CD']}] 세율 {len(entries):,} · 구성 {len(components):,} · 세번 노드 {len(code_nodes):,}"
              f" · 노드 {size['nodes']:,} · 관계 {size['relationships']:,} · 속성 {size['property_bytes'] / 1048576:.1f} MB"
              f" · 최대 노드 {size['max_code_node_bytes'] / 1024:.1f} KB · {time.time() - started:.0f}초")

        for item, ok, detail in results:
            print(f"  {'OK  ' if ok else 'FAIL'} {item}: {detail}")
        failed += sum(1 for _, ok, _ in results if not ok)                                                              # 실패 항목 누적
        report[territory["TERRITORY_CD"]] = {"size": size, "checks": [{"item": i, "ok": o, "detail": d} for i, o, d in results]}
    print("\n결과:", "모든 검증 일치" if not failed else f"불일치 {failed}건", "(dry-run: Oracle·Neo4j 에 아무것도 쓰지 않았습니다)")

    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")                # 요청 시 결과 JSON 저장
    raise SystemExit(1 if failed else 0)                                                                                # 불일치가 있으면 실패 종료 코드


if __name__ == "__main__":
    main()
