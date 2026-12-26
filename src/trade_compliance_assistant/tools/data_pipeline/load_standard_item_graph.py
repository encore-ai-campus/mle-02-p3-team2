"""Oracle 의 관세청 표준품명과 규격을 Neo4j 의 HS 번호 노드에 붙입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_standard_item_graph
      -> 미리보기 (기본): 읽기만 하고 넣을 건수, 이미 있는 건수, 적재 뒤 노드·관계 수와 한도를 출력한다
  ... load_standard_item_graph --execute --confirm-database <Neo4j 데이터베이스 이름>
      -> MERGE 로 넣고, 다른 노드·관계의 수와 TCA_ 가 아닌 그래프가 그대로인지 확인한 뒤 Oracle 과 대조한다
  ... load_standard_item_graph --verify
      -> 적재된 그래프를 Oracle 과 키·값 단위로 대조한다 (읽기만)
  ... load_standard_item_graph --rollback-batch <적재 배치> --confirm-database <이름>
      -> 복구: 그 배치로 만든 표준품명 노드와 그 관계만 지운다. HS 번호 노드와 다른 자료는 건드리지 않는다

모양: (:TCA_HS_CODE)-[:TCA_HAS_STANDARD_ITEM]->(:TCA_STANDARD_ITEM {item_key, hs_code, 품명, spec_columns, specs_json})
specs_json 은 원천 파일의 규격 줄을 줄 순서대로 담은 목록이며 spec_columns 가 열 이름이다. 출처는 source_artifact_id 로 TCA_ARTIFACT 와 맞춘다.
설계: docs/03_데이터베이스/Neo4j_표준품명_그래프_설계.md
Oracle 은 읽기 전용 트랜잭션만 쓴다. 접속 정보는 출력하지 않는다.
"""

import argparse  # 실행 모드와 확인 값 인자
import datetime  # 적재 배치 식별자
import json  # 규격 줄 묶음과 결과 출력
from pathlib import Path  # Mapper 파일이 있는 폴더

from common.neo4j_connection import create_neo4j_driver  # 공통 Neo4j 접속 설정
from common.neo4j_db_session import Neo4jDbSession  # Cypher Mapper 조회·실행

from .build_tca_graph import MODEL_VERSION  # 기존 그래프와 같은 모델 표지
from .build_tca_tariff_graph import fetch_rows, load_mapper  # SQL Mapper 읽기와 조회
from .load_customs_confirm_graph import hs_key, log  # HS 번호 노드 키, 결과 한 줄 출력
from .oracle_connection import connect  # ADMIN 차단이 적용된 Oracle 연결
from .snapshot_tca_graph import compare_steam, steam_snapshot  # TCA_ 가 아닌 그래프의 지문 비교

HERE = Path(__file__).parent  # SQL·Cypher Mapper 폴더
NAMESPACE = "load_standard_item_graph"  # Cypher Mapper 이름 (파일 이름과 같음)
LABEL, RELATION = "TCA_STANDARD_ITEM", "TCA_HAS_STANDARD_ITEM"  # 이 도구가 만드는 것
BATCH_SIZE = 500  # 적재 트랜잭션 하나의 행 수
NODE_LIMIT, RELATION_LIMIT = 200_000, 400_000  # AuraDB Free 한도
# 규격 줄에서 보존하는 열. 판본·번호 열은 노드 키에 있음
SPEC_COLUMNS = ("SHEET_NO", "ROW_NO", "SOURCE_SPEC_NO", "SOURCE_SPEC_ORDER", "SPEC_NM_KO", "SPEC_NM_EN", "USAGE_RAW", "SPEC_VALUE",
                "DETAIL_TEXT", "VALID_START_DATE", "VALID_END_DATE")


# ==============================================================
# Oracle 읽기 -> 표준품명마다 노드 하나. 반환 [{hs_code_key, props}]
# ==============================================================
def read_oracle() -> list[dict]:
    sql = load_mapper(f"{NAMESPACE}.sql")  # 호출 ID -> SQL

    with connect() as connection, connection.cursor() as cursor:
        cursor.arraysize = 5000  # 왕복 횟수를 줄임
        cursor.execute("SET TRANSACTION READ ONLY")  # 두 조회가 같은 시점을 읽고, 쓰기는 거절
        items = fetch_rows(cursor, sql["item"])
        specs = fetch_rows(cursor, sql["spec"])
    lines: dict[str, list[list]] = {}  # 품명 키 -> 규격 줄
    sources: dict[str, set[str]] = {}  # 품명 키 -> 원천 파일

    for row in specs:
        key = f"{hs_key(row)}:{row['ITEM_NM_NO']}"
        lines.setdefault(key, []).append([row[name] for name in SPEC_COLUMNS])
        sources.setdefault(key, set()).add(row["SOURCE_ARTIFACT_ID"])
    rows: list[dict] = []

    for item in items:
        key = f"{hs_key(item)}:{item['ITEM_NM_NO']}"

        if len(sources.get(key, ())) != 1:  # 출처가 없거나 섞이면 노드 하나에 담을 수 없음
            raise SystemExit(f"표준품명 {key} 의 원천 파일이 하나가 아니에요.")
        props = {"item_key": key, "hs_code": item["HS_CD"], "item_nm_no": item["ITEM_NM_NO"], "item_nm": item["ITEM_NM"],
                 "nm_ko": item["NM_KO"], "nm_en": item["NM_EN"], "source_artifact_id": next(iter(sources[key])),
                 "spec_row_count": len(lines[key]), "spec_columns": [name.lower() for name in SPEC_COLUMNS],
                 "specs_json": json.dumps(lines[key], ensure_ascii=False, separators=(",", ":"))}
        rows.append({"hs_code_key": hs_key(item), "props": {name: value for name, value in props.items() if value is not None}})

    if (used := sum(row["props"]["spec_row_count"] for row in rows)) != len(specs):  # 품명이 없는 규격 줄
        raise SystemExit(f"품명에 붙지 않는 규격 줄이 있어요: {len(specs) - used}")
    return rows


# ==============================================================
# 적재된 그래프와 Oracle 을 품명마다 대조. 규격은 줄 단위로 다시 풀어 비교
# ==============================================================
def compare(graph: Neo4jDbSession, rows: list[dict]) -> dict:
    drop = ("model_version", "load_batch")  # 적재 도구가 붙인 표지는 비교에서 제외
    unpack = lambda props: {name: json.loads(value) if name == "specs_json" else value for name, value in props.items() if name not in drop}
    live = {row["props"]["item_key"]: (unpack(row["props"]), row["hs_keys"]) for row in graph.select_list(f"{NAMESPACE}.live_items")}
    want = {row["props"]["item_key"]: (unpack(row["props"]), [row["hs_code_key"]]) for row in rows}
    lines = lambda found: sum(len(props["specs_json"]) for props, _ in found.values())
    return {"items": {"oracle": len(want), "neo4j": len(live), "different": sum(want.get(key) != live.get(key) for key in want.keys() | live.keys())},
            "spec_rows": {"oracle": lines(want), "neo4j": lines(live)},
            "hs_codes": {"oracle": len({keys[0] for _, keys in want.values()}), "neo4j": len({key for _, keys in live.values() for key in keys})}}


# ==============================================================
# 라벨 조합·관계 종류마다의 건수
# ==============================================================
def counts(graph: Neo4jDbSession) -> tuple[dict, dict]:
    nodes = {"+".join(sorted(row["labels"])): row["n"] for row in graph.select_list(f"{NAMESPACE}.node_counts")}
    relations = {row["type"]: row["n"] for row in graph.select_list(f"{NAMESPACE}.relationship_counts")}
    return nodes, relations


def others(found: tuple[dict, dict]) -> tuple[dict, dict]:
    return ({name: n for name, n in found[0].items() if LABEL not in name.split("+")}, {name: n for name, n in found[1].items() if name != RELATION})


# ==============================================================
# 적재: 제약 -> 품명 노드 -> HS 번호와의 관계
# ==============================================================
def load(graph: Neo4jDbSession, rows: list[dict], batch: str) -> dict:
    created = {"nodes": 0, "relationships": 0}
    graph.execute(f"{NAMESPACE}.constraint_item")

    for name in ("node_item", "rel_item"):

        for start in range(0, len(rows), BATCH_SIZE):
            counters = graph.execute(f"{NAMESPACE}.{name}", {"batch": batch, "model_version": MODEL_VERSION, "rows": rows[start:start + BATCH_SIZE]}).counters
            created["nodes"] += counters.nodes_created
            created["relationships"] += counters.relationships_created
        log(step=name, rows=len(rows))
    return created


# ==============================================================
# 쓰기 작업의 앞뒤로 다른 자료가 그대로인지 확인
# ==============================================================
def guarded(graph: Neo4jDbSession, work) -> dict:
    before, steam = counts(graph), steam_snapshot(graph)
    result = work()
    after = counts(graph)
    changed = [name for old, new in zip(others(before), others(after)) for name in old.keys() | new.keys() if old.get(name) != new.get(name)]
    changed += compare_steam(steam, steam_snapshot(graph))
    log(step="counts", nodes=[sum(before[0].values()), sum(after[0].values())], relationships=[sum(before[1].values()), sum(after[1].values())],
        other_data_changed=changed)

    if changed:
        raise SystemExit("다른 자료의 수나 내용이 달라졌어요. 자동으로 되돌리지 않으니 확인해 주세요.")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="관세청 표준품명·규격을 Neo4j HS 번호 노드에 붙이기")
    parser.add_argument("--execute", action="store_true", help="실제로 넣기 (없으면 미리보기)")
    parser.add_argument("--confirm-database", help="쓰기에 필요한 Neo4j 데이터베이스 이름")
    parser.add_argument("--verify", action="store_true", help="적재 결과를 Oracle 과 대조 (읽기만)")
    parser.add_argument("--rollback-batch", help="복구: 이 적재 배치가 만든 표준품명 노드만 지우기")
    args = parser.parse_args()
    driver = create_neo4j_driver()

    try:
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]  # 서버가 알려 주는 실제 이름
        graph = Neo4jDbSession(mapper_root=HERE, driver=driver, database=database, cypher_log_mode="none")

        if (args.execute or args.rollback_batch) and args.confirm_database != database:
            raise SystemExit(f"--confirm-database {database} 를 함께 지정해야 바꿔요.")

        if args.rollback_batch:
            found = graph.select_list(f"{NAMESPACE}.batch_nodes", {"batch": args.rollback_batch})[0]["n"]
            log(step="rollback_plan", batch=args.rollback_batch, nodes=found)

            if found:
                guarded(graph, lambda: graph.execute(f"{NAMESPACE}.rollback", {"batch": args.rollback_batch}))
            return
        rows = read_oracle()

        if args.verify:
            log(step="verify", **compare(graph, rows))
            return
        keys = sorted({row["hs_code_key"] for row in rows})
        missing = sorted(set(keys) - {row["key"] for row in graph.select_list(f"{NAMESPACE}.found_hs", {"keys": keys})})
        state = compare(graph, rows)
        nodes, relations = counts(graph)
        new = len(rows) - state["items"]["neo4j"]
        total = (sum(nodes.values()) + new, sum(relations.values()) + new)
        log(step="plan", database=database, items=len(rows), hs_codes=len(keys), missing_hs=missing, already=state["items"]["neo4j"],
            text_kb=sum(len(row["props"]["specs_json"].encode()) for row in rows) // 1024,
            after={"nodes": f"{total[0]:,}/{NODE_LIMIT:,}", "relationships": f"{total[1]:,}/{RELATION_LIMIT:,}"})

        if missing or total[0] > NODE_LIMIT or total[1] > RELATION_LIMIT:
            raise SystemExit("HS 번호 노드가 없는 번호가 있거나 한도를 넘어 넣지 않아요.")

        if not args.execute:
            log(step="preview", note="Neo4j 에 아무것도 쓰지 않았어요")
            return
        batch = datetime.datetime.now().strftime("stditem_%Y%m%d_%H%M%S")
        log(step="done", load_batch=batch, created=guarded(graph, lambda: load(graph, rows, batch)))
        result = compare(graph, rows)
        log(step="verify", **result)

        if result["items"]["different"]:
            raise SystemExit("대조가 맞지 않아요. 삭제는 자동으로 하지 않으니 확인해 주세요.")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
