"""Oracle 의 수입 요건(세관장 확인 대상)을 Neo4j 의 HS 번호 노드에 붙입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_customs_confirm_graph
      -> 미리보기 (기본): Oracle·Neo4j 를 읽기만 하고 넣을 건수, 이미 있는 건수, HS 노드가 없는 번호를 출력한다
  ... load_customs_confirm_graph --execute --confirm-database <Neo4j 데이터베이스 이름>
      -> MERGE 로 넣고, TCA_ 가 아닌 그래프가 그대로인지 확인한 뒤 Oracle 과 대조한다
  ... load_customs_confirm_graph --verify
      -> 적재된 그래프를 Oracle 과 키·속성 단위로 대조한다 (읽기만)

설계: docs/03_데이터베이스/Neo4j_수입요건_그래프_설계.md
Oracle 은 읽기 전용 트랜잭션만 쓴다. HS 번호 노드는 새로 만들지 않고, 삭제 문장은 없다. 접속 정보는 출력하지 않는다.
"""

import argparse                                                                                              # 실행 모드와 확인 값 인자
import datetime                                                                                              # 적재 배치 식별자
import json                                                                                                  # 결과 한 줄 출력
from pathlib import Path                                                                                     # Mapper 파일이 있는 폴더

from common.neo4j_connection import create_neo4j_driver                                   # 공통 Neo4j 접속 설정
from common.neo4j_db_session import Neo4jDbSession                                        # Cypher Mapper 조회·실행

from .build_tca_graph import MODEL_VERSION                                                                   # 기존 그래프와 같은 모델 표지
from .build_tca_tariff_graph import fetch_rows, load_mapper                                                  # SQL Mapper 읽기와 조회
from .oracle_connection import connect                                                                       # ADMIN 차단이 적용된 Oracle 연결
from .snapshot_tca_graph import compare_steam, steam_snapshot                                                # TCA_ 가 아닌 그래프의 지문 비교

HERE = Path(__file__).parent                                                                                 # SQL·Cypher Mapper 폴더
NAMESPACE = "load_customs_confirm_graph"                                                                     # Cypher Mapper 이름 (파일 이름과 같음)
BATCH_SIZE = 1000                                                                                            # 적재 트랜잭션 하나의 행 수
IMPORT_IMEX = "2"                                                                                            # HS 노드 속성 cfrm_import_* 에 담는 수출입 구분


# ==============================================================
# 결과 한 줄(JSON)
# ==============================================================
def log(**record) -> None:
    print(json.dumps(record, ensure_ascii=False, default=str), flush=True)


# ==============================================================
# HS 번호 노드 키: 기존 그래프의 "영역 종류:영역 ID:판본 ID:HS 번호"
# ==============================================================
def hs_key(row: dict) -> str:
    return f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}:{row['HS_EDITION_ID']}:{row['HS_CD']}"


# ==============================================================
# Oracle 읽기 -> 기준 노드, 조회 기록, 연결 행
# 반환 {"cfrm": [속성], "checks": [{hs_code_key, result_cd, row_cnt, checked_at}], "links": [{hs_code_key, cstm_cfrm_id, props}]}
# ==============================================================
def read_oracle() -> dict:
    sql = load_mapper(f"{NAMESPACE}.sql")                                                                    # 호출 ID -> SQL

    with connect() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")                                                          # 세 조회가 같은 시점을 읽고, 쓰기는 거절
        cfrm_rows = fetch_rows(cursor, sql["cfrm"])
        link_rows = fetch_rows(cursor, sql["link"])
        check_rows = fetch_rows(cursor, sql["chk"])

    cfrm = [{name.lower(): value for name, value in row.items() if value is not None} for row in cfrm_rows]  # 빈 값은 속성을 만들지 않음

    if any(row["IMEX_CD"] != IMPORT_IMEX for row in check_rows):                                             # 수출 기록은 속성 이름이 정해지지 않음
        raise SystemExit("수입(2)이 아닌 조회 기록이 있어요. cfrm_export_* 속성을 정한 뒤 적재해 주세요.")
    checks = [{"hs_code_key": hs_key(row), "result_cd": row["RESULT_CD"], "row_cnt": int(row["CFRM_ROW_CNT"]),
               "checked_at": row["CHECKED_AT"]} for row in check_rows]
    links = []

    for row in link_rows:
        props = {name.lower(): row[name] for name in ("VALID_START_DATE", "VALID_END_DATE", "IMEX_CD", "COLLECTED_AT",
                                                      "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO") if row[name] is not None}
        links.append({"hs_code_key": hs_key(row), "cstm_cfrm_id": row["CSTM_CFRM_ID"], "props": props})

    if len({(r["hs_code_key"], r["cstm_cfrm_id"], r["props"]["valid_start_date"]) for r in links}) != len(links):
        raise SystemExit("연결 하나에 근거가 두 줄 이상이에요. 근거를 담는 모양을 다시 정해 주세요.")       # 설계: 연결당 근거 한 줄
    return {"cfrm": cfrm, "checks": checks, "links": links}


# ==============================================================
# 적재된 그래프를 읽어 Oracle 과 대조: (기준, 조회 기록, 연결)의 건수와 값 차이
# ==============================================================
def compare(graph: Neo4jDbSession, data: dict) -> dict:
    drop = ("model_version", "load_batch")                                                                   # 적재 도구가 붙인 표지는 비교에서 제외
    clean = lambda props: {key: value for key, value in props.items() if key not in drop}
    live_cfrm = {row["props"]["cstm_cfrm_id"]: clean(row["props"]) for row in graph.select_list(f"{NAMESPACE}.live_cfrm")}
    live_checks = {row["key"]: (row["result_cd"], row["row_cnt"], row["checked_at"])
                   for row in graph.select_list(f"{NAMESPACE}.live_checks")}
    live_links = {(row["key"], row["cstm_cfrm_id"], row["props"]["valid_start_date"]): clean(row["props"])
                  for row in graph.select_list(f"{NAMESPACE}.live_links")}
    want_cfrm = {row["cstm_cfrm_id"]: row for row in data["cfrm"]}
    want_checks = {row["hs_code_key"]: (row["result_cd"], row["row_cnt"], row["checked_at"]) for row in data["checks"]}
    want_links = {(row["hs_code_key"], row["cstm_cfrm_id"], row["props"]["valid_start_date"]): row["props"] for row in data["links"]}
    result = {}

    for name, want, live in (("cfrm", want_cfrm, live_cfrm), ("checked_hs", want_checks, live_checks), ("links", want_links, live_links)):
        different = sum(1 for key in set(want) | set(live) if want.get(key) != live.get(key))               # 한쪽에만 있거나 값이 다른 키
        result[name] = {"oracle": len(want), "neo4j": len(live), "different": different}
    result["hs_with_items"] = {"oracle": sum(1 for v in want_checks.values() if v[1] > 0),
                               "neo4j": sum(1 for v in live_checks.values() if v[1] > 0)}
    return result


# ==============================================================
# 적재: 제약 -> 기준 노드 -> HS 조회 속성 -> 연결. 새로 만든 노드·관계 수를 돌려준다
# ==============================================================
def load(graph: Neo4jDbSession, data: dict, batch: str) -> dict:
    created = {"nodes": 0, "relationships": 0}
    graph.execute(f"{NAMESPACE}.constraint_cfrm")
    binds = {"batch": batch, "model_version": MODEL_VERSION}

    for name, rows in (("node_cfrm", data["cfrm"]), ("hs_check", data["checks"]), ("rel_confirm", data["links"])):

        for start in range(0, len(rows), BATCH_SIZE):
            counters = graph.execute(f"{NAMESPACE}.{name}", {**binds, "rows": rows[start:start + BATCH_SIZE]}).counters
            created["nodes"] += counters.nodes_created
            created["relationships"] += counters.relationships_created
        log(step=name, rows=len(rows))
    return created


def main() -> None:
    parser = argparse.ArgumentParser(description="수입 요건을 Neo4j HS 번호 노드에 붙이기")
    parser.add_argument("--execute", action="store_true", help="실제로 넣기 (없으면 미리보기)")
    parser.add_argument("--confirm-database", help="--execute 에 필요한 Neo4j 데이터베이스 이름")
    parser.add_argument("--verify", action="store_true", help="적재 결과를 Oracle 과 대조 (읽기만)")
    args = parser.parse_args()

    data = read_oracle()
    driver = create_neo4j_driver()

    try:
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]          # 서버가 알려 주는 실제 이름
        graph = Neo4jDbSession(mapper_root=HERE, driver=driver, database=database, cypher_log_mode="none")

        if args.verify:
            log(step="verify", **compare(graph, data))
            return
        keys = [row["hs_code_key"] for row in data["checks"]]
        found = {row["key"] for row in graph.select_list(f"{NAMESPACE}.found_hs", {"keys": keys})}
        missing = sorted({row["hs_code_key"] for row in data["checks"] + data["links"]} - found)             # HS 노드가 없는 번호는 만들지 않음
        data["checks"] = [row for row in data["checks"] if row["hs_code_key"] in found]
        data["links"] = [row for row in data["links"] if row["hs_code_key"] in found]
        state = compare(graph, data)
        log(step="plan", database=database, cfrm=len(data["cfrm"]), checked_hs=len(data["checks"]), links=len(data["links"]),
            already={name: state[name]["neo4j"] for name in ("cfrm", "checked_hs", "links")}, missing_hs=len(missing), missing=missing)

        if not args.execute:
            log(step="preview", note="Neo4j 에 아무것도 쓰지 않았어요")
            return

        if args.confirm_database != database:
            raise SystemExit(f"--confirm-database {database} 를 함께 지정해야 넣어요.")
        batch = datetime.datetime.now().strftime("cfrm_%Y%m%d_%H%M%S")
        before = steam_snapshot(graph)                                                                       # TCA_ 가 아닌 그래프의 지문
        created = load(graph, data, batch)
        differences = compare_steam(before, steam_snapshot(graph))
        log(step="done", load_batch=batch, created=created, other_graph_changed=differences)
        result = compare(graph, data)
        log(step="verify", **result)

        if differences or any(value.get("different") for value in result.values()):
            raise SystemExit("대조가 맞지 않아요. 삭제는 자동으로 하지 않으니 확인해 주세요.")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
