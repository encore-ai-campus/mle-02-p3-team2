"""변경고시 파서 수정 결과를 Oracle 과 Neo4j 에 바뀐 행만 반영하는 정정 도구.

실행 위치: 프로젝트 루트. 접두어: uv run python -m trade_compliance_assistant.tools.data_pipeline.reload_notice_entries
  plan    --dir <폴더>                                       # 읽기 전용. 변경 대상·백업·예상 건수를 plan.json 에 남긴다
  embed   --dir <폴더> --execute                             # 유료(OpenAI). 바뀌는 청크의 벡터를 embeddings.json 에 만든다
  apply   --dir <폴더> --target oracle|neo4j --execute       # 쓰기. 현재 값이 계획의 변경 전과 다르면 전부 되돌린다
  verify  --dir <폴더> --target oracle|neo4j                 # 읽기 전용. 현재 값이 계획의 변경 후와 같은지 확인
  restore --dir <폴더> --target oracle|neo4j --execute       # 쓰기. 같은 계획을 거꾸로 적용한다
neo4j 의 쓰기에는 --confirm-database <이름> 이 더 필요하다. 순서는 embed → apply oracle → apply neo4j 이고,
복구도 restore oracle → restore neo4j 다 (Neo4j 청크의 본문·벡터를 Oracle 에서 읽는다).

계획의 근거: 원천 PDF 를 현재 파서로 다시 읽은 결과와 DB 행의 차이. DB 는 정정 전 파서(plan 실행 시점의 값)를 그대로
담고 있어야 하며, 전문(EXTRACTED_BODY)이 다르면 계획을 만들지 않는다. 노드·관계 정의는 build_tca_graph 를 그대로 쓴다.
"""

import argparse
import array
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

import oracledb

from common.neo4j_connection import create_neo4j_driver

from . import source_catalog as catalog
from .build_chunks import USD_PER_MILLION_TOKENS, notice_chunks
from .build_tca_graph import MODEL_VERSION, NODE_KEYS, RELATIONSHIPS, build_graph, expected_cypher, open_cursor
from .build_tca_tariff_graph import load_mapper
from .document_parsers import parse_notice
from .load_documents import build_decisions, build_items
from .oracle_connection import connect
from .tca_support import PIPELINE_USER, sha256_text
from ...simple.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL

HERE = Path(__file__).parent
SCHEMA = "TRADE_COMPLIANCE_ASSISTANT"
DOC_KEY = "class-change-notice"
# 테이블 -> (키 컬럼, build_tca_graph 의 원천 조회 이름)
TABLES = {
    "TCA_DOC_LOC": (("DOC_ID", "LOC_NO"), "loc"),
    "TCA_CLSF_DCSN": (("CLSF_DCSN_ID",), "decision"),
    "TCA_CLSF_DCSN_ITEM": (("CLSF_DCSN_ID", "ITEM_NO"), "item"),
    "TCA_CLSF_DCSN_EVD": (("CLSF_DCSN_ID", "EVD_NO"), "evidence"),
    "TCA_DOC_SEM_CHUNK": (("DOC_ID", "SEM_CHUNK_NO"), "chunk"),
    "TCA_REL_DOC_SEM_CHUNK_PAGE": (("DOC_ID", "SEM_CHUNK_NO", "PAGE_NO"), "chunk_page"),
}
# 결정 행의 파서 필드 -> 컬럼
DECISION_COLUMNS = {
    "PRIOR_REF_NO": "PRIOR_REF_NO", "MEETING_LABEL": "MEETING_LABEL", "APPLY_RULE_TEXT": "APPLY_RULE_TEXT",
    "GOODS_DESCRIPTION": "GOODS_DESC", "DECISION_REASON": "DCSN_REASON", "REVIEW_STATE": "REVIEW_STATE",
    "DECISION_STATUS_CODE": "DCSN_STATUS_CD",
}
# 정정 대상이 아닌 라벨(세율)은 비교하지 않는다. 종전공문은 실제 그래프를 변경 전으로 삼아 따로 계산한다.
SKIPPED_LABELS = {"TCA_TARIFF_SET", "TCA_TARIFF_CODE", "TCA_PRIOR_REF"}
TARIFF_RELATIONS = {"tariff_from_artifact", "tariff_in_hs6", "in_tariff_set", "rate_for", "import_into", "cites_prior"}
VOLATILE = {"load_batch", "model_version", "embedding", "embedding_model", "embedding_created_at", "embedding_updated_at"}


# ==============================================================
# 원천 PDF 의 재파싱 결과와 현재 Oracle 행을 비교해 변경 작업 목록을 만든다
# 작업: {table, key, before, after}. 갱신은 바뀐 컬럼만, 추가는 before=None, 삭제는 after=None.
# ==============================================================
def oracle_plan(cursor: oracledb.Cursor, notice: dict) -> tuple[list[dict], dict]:
    sql = load_mapper("reload_notice_entries.sql")

    def rows(name: str, **binds) -> list[dict]:
        cursor.execute(sql[name], binds)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    document = rows("doc", doc_key=DOC_KEY)[0]
    doc_id, body = document["DOC_ID"], document["EXTRACTED_BODY"]

    if body != notice["body"]:
        raise ValueError("DB 전문과 원천 PDF 의 추출 전문이 다릅니다. 판본을 확인하세요.")
    operations: list[dict] = []
    decisions = {row["NOTICE_ENTRY_NO"]: row for row in rows("decision")}
    parsed = {item["entry_no"]: item for item in build_decisions(notice)}

    def change(table: str, current: dict | None, wanted: dict | None) -> None:
        keys = TABLES[table][0]
        source = current or wanted

        if current and wanted:
            columns = [name for name in wanted if name in current and current[name] != wanted[name]]

            if not columns:
                return
            before = {name: current[name] for name in columns}
            after = {name: wanted[name] for name in columns}
        else:
            before, after = (dict(current) if current else None), (dict(wanted) if wanted else None)
        operations.append({"table": table, "key": {name: source[name] for name in keys}, "before": before, "after": after})

    # 1) 원문 위치: (종류, 연번 표기) 가 같으면 같은 위치다. 기존 LOC_NO 는 그대로 두고 새 위치만 뒤 번호를 받는다.
    locations = rows("loc", doc_id=doc_id)
    by_identity = {(row["LOC_KIND"], row["SOURCE_LOCATOR"].split(" (")[0]): row for row in locations}
    next_loc = max(row["LOC_NO"] for row in locations) + 1
    artifact = locations[0]["SOURCE_ARTIFACT_ID"]
    loc_of_parser, loc_of_entry, seen = {}, {}, set()

    for item in notice["locations"]:
        identity = (item["kind"], item["locator"].split(" (")[0])
        current = by_identity.get(identity)
        loc_no = current["LOC_NO"] if current else next_loc
        next_loc += 0 if current else 1
        loc_of_parser[item["no"]] = loc_no
        seen.add(identity)

        if item["kind"] == "SECTION":
            loc_of_entry[int(identity[1].split()[1])] = loc_no
        wanted = {"DOC_ID": doc_id, "LOC_NO": loc_no, "PARENT_LOC_NO": loc_of_parser.get(item["parent"]),
                  "SOURCE_ARTIFACT_ID": artifact, "PAGE_NO": item["page"], "LOC_KIND": item["kind"],
                  "SOURCE_LOCATOR": item["locator"], "START_OFFSET": item["start"], "END_OFFSET": item["end"],
                  "LOC_BODY_HASH": sha256_text(body[item["start"]:item["end"]])}
        change("TCA_DOC_LOC", current, wanted)

    for identity, current in by_identity.items():

        if identity not in seen:
            change("TCA_DOC_LOC", current, None)

    # 2) 결정 행
    for entry_no, current in decisions.items():
        wanted = {column: parsed[entry_no]["row"][field] for field, column in DECISION_COLUMNS.items()}
        change("TCA_CLSF_DCSN", current, {"CLSF_DCSN_ID": current["CLSF_DCSN_ID"], **wanted})

    # 3) 근거 위치: 원문을 새로 나눈 연번은 쪽(목차) 대신 연번 위치를 가리킨다
    evidence = {row["CLSF_DCSN_ID"]: row for row in rows("evidence", doc_id=doc_id) if row["EVD_ROLE"] == "DECISION_TEXT"}

    for entry_no, current in decisions.items():

        if entry_no in loc_of_entry:
            linked = evidence[current["CLSF_DCSN_ID"]]
            change("TCA_CLSF_DCSN_EVD", linked, {**linked, "LOC_NO": loc_of_entry[entry_no]})

    # 4) 결정 번호: 현행 HSK 에 있는 번호만 판본에 잇는다 (load_documents.build_items 와 같은 규칙)
    codes = rows("hsk_codes")
    edition = {(row["TERRITORY_KIND_CD"], row["TERRITORY_ID"], row["HS_EDITION_ID"]) for row in codes}.pop()
    hsk = {row["HS_CD"] for row in codes}
    items: dict[str, list[dict]] = {}

    for row in rows("item"):
        items.setdefault(row["CLSF_DCSN_ID"], []).append(row)

    for entry_no, current in decisions.items():
        decision_id = current["CLSF_DCSN_ID"]
        wanted = [{"CLSF_DCSN_ID": decision_id, "ITEM_NO": item["ITEM_NO"],
                   "TERRITORY_KIND_CD": edition[0] if item["HS_CODE"] else None,
                   "TERRITORY_ID": edition[1] if item["HS_CODE"] else None,
                   "HS_EDITION_ID": edition[2] if item["HS_CODE"] else None, "HS_CD": item["HS_CODE"],
                   "ITEM_SCOPE_CD": item["ITEM_SCOPE_CODE"], "COMPONENT_NO": item["COMPONENT_NO"],
                   "ALTERNATIVE_NO": item["ALTERNATIVE_NO"], "CD_ROLE_CD": item["CODE_ROLE_CODE"],
                   "COMPONENT_NM": None, "ROLE_CD": None, "HS_CD_RAW": item["HS_CODE_RAW"], "CD_BASIS_RAW": None,
                   "HS6_CD": item["HS6_CODE"], "CURRENT_MATCH_CD": item["CURRENT_MATCH_CODE"], "COMPONENT_DESC": None,
                   "CONDITION_TEXT": item["CONDITION_TEXT"], "BASIS_TEXT": None}
                  for item in build_items(parsed[entry_no], hsk, edition[2])]
        existing = {row["ITEM_NO"]: row for row in items.get(decision_id, [])}

        for row in wanted:
            change("TCA_CLSF_DCSN_ITEM", existing.pop(row["ITEM_NO"], None), row)

        for row in existing.values():
            change("TCA_CLSF_DCSN_ITEM", row, None)

    # 5) 의미 청크: 연번 안의 순서로 짝짓는다. 남는 번호는 지우고 모자라면 뒤 번호를 새로 쓴다.
    chunks = rows("chunk", doc_id=doc_id)
    sections = sorted((row["START_OFFSET"], int(identity[1].split()[1]))
                      for identity, row in by_identity.items() if identity[0] == "SECTION")
    existing_chunks: dict[int, list[dict]] = {}

    for row in chunks:
        entry_no = [number for start, number in sections if start <= row["START_OFFSET"]][-1]
        existing_chunks.setdefault(entry_no, []).append(row)
    wanted_chunks: dict[int, list[dict]] = {}

    for chunk in notice_chunks(notice):
        entry_no = max((number for number, entry in notice["entries"].items() if entry["start"] <= chunk["START_OFFSET"]),
                       key=lambda number: notice["entries"][number]["start"])
        wanted_chunks.setdefault(entry_no, []).append(chunk)
    pages = {}

    for row in rows("chunk_page", doc_id=doc_id):
        pages.setdefault(row["SEM_CHUNK_NO"], []).append(row)
    next_chunk = max(row["SEM_CHUNK_NO"] for row in chunks) + 1
    embed_inputs: dict[str, dict] = {}

    for entry_no in sorted(set(existing_chunks) | set(wanted_chunks)):
        olds, news = existing_chunks.get(entry_no, []), wanted_chunks.get(entry_no, [])

        for position in range(max(len(olds), len(news))):
            current = olds[position] if position < len(olds) else None
            new = news[position] if position < len(news) else None
            number = current["SEM_CHUNK_NO"] if current else next_chunk
            next_chunk += 0 if current else 1
            wanted = None

            if new:
                wanted = {"DOC_ID": doc_id, "SEM_CHUNK_NO": number, "START_OFFSET": new["START_OFFSET"],
                          "END_OFFSET": new["END_OFFSET"], "CHUNK_BODY": new["CHUNK_BODY"],
                          "CHUNK_BODY_HASH": new["CHUNK_BODY_HASH"], "TOKEN_COUNT": new["TOKEN_COUNT"],
                          "SEARCH_TEXT_HASH": sha256_text(new["search_text"]),
                          "FIRST_LOC_NO": new["FIRST_LOCATION_NO"], "LAST_LOC_NO": new["LAST_LOCATION_NO"]}

                if not current or current["SEARCH_TEXT_HASH"] != wanted["SEARCH_TEXT_HASH"]:
                    embed_inputs[str(number)] = {"entry_no": entry_no, "text": new["search_text"], "tokens": new["TOKEN_COUNT"]}
            change("TCA_DOC_SEM_CHUNK", current, wanted)
            linked = {row["PAGE_NO"]: row for row in pages.get(number, [])}
            covered = range(wanted["FIRST_LOC_NO"], wanted["LAST_LOC_NO"] + 1) if wanted else []

            for page_no in covered:

                if linked.pop(page_no, None) is None:
                    change("TCA_REL_DOC_SEM_CHUNK_PAGE", None, {"DOC_ID": doc_id, "SEM_CHUNK_NO": number, "PAGE_NO": page_no})

            for row in linked.values():
                change("TCA_REL_DOC_SEM_CHUNK_PAGE", row, None)

    # 바뀌거나 지워지는 청크의 기존 벡터를 백업한다
    for operation in operations:

        if operation["table"] == "TCA_DOC_SEM_CHUNK" and operation["before"] is not None:
            cursor.execute(f"SELECT EMBEDDING FROM {SCHEMA}.TCA_DOC_SEM_CHUNK WHERE DOC_ID = :DOC_ID "
                           "AND SEM_CHUNK_NO = :SEM_CHUNK_NO", operation["key"])
            vector = cursor.fetchone()[0]

            if str(operation["key"]["SEM_CHUNK_NO"]) in embed_inputs or operation["after"] is None:
                operation["before"]["EMBEDDING"] = None if vector is None else list(vector)
    return operations, embed_inputs


# ==============================================================
# 원천 조회 행에 변경 작업을 덮어써 정정 후의 행을 만든다 (Oracle 은 바꾸지 않는다)
# build_tca_graph.build_graph 의 overlay 로 넘겨 정정 후 그래프를 계산한다.
# ==============================================================
def overlay_of(operations: list[dict]):
    def overlay(name: str, rows: list[dict]) -> list[dict]:
        if name == "chunk_embedding":
            changed = {(op["key"]["DOC_ID"], op["key"]["SEM_CHUNK_NO"]) for op in operations
                       if op["table"] == "TCA_DOC_SEM_CHUNK" and (op["after"] is None or "SEARCH_TEXT_HASH" in op["after"])}
            return [row for row in rows if (row["DOC_ID"], row["SEM_CHUNK_NO"]) not in changed]

        for table, (keys, source) in TABLES.items():

            if source != name:
                continue
            found = {tuple(row[key] for key in keys): row for row in rows}

            for op in (op for op in operations if op["table"] == table):
                identity = tuple(op["key"][key] for key in keys)

                if op["after"] is None:
                    found.pop(identity, None)
                else:
                    # 새 행의 유효기간은 Oracle 컬럼 기본값과 같게 둔다
                    added = ({"VALID_START_DATE": None, "VALID_END_DATE": "99991231"}
                             if op["before"] is None and table == "TCA_DOC_LOC" else {})
                    found[identity] = {**found.get(identity, {}), **added, **op["after"]}
            return [found[identity] for identity in sorted(found)]
        return rows

    return overlay


def node_map(graph: dict, label: str) -> dict:
    return {row[NODE_KEYS[label]]: row for row in graph["nodes"][label]}


def relation_set(rows: list[dict]) -> set[str]:
    return {json.dumps([row["start"], row["end"], row["props"]], ensure_ascii=False, sort_keys=True) for row in rows}


# ==============================================================
# 정정 전후 그래프의 차이를 노드·관계 작업으로 만든다
# 종전공문은 실제 그래프를 변경 전으로 삼고, 인용 결정이 그대로인 노드는 관계를 두고 속성만 바꾼다(rename).
# ==============================================================
def neo4j_plan(before: dict, after: dict, live: dict) -> dict:
    plan = {"rename": [], "node_upsert": [], "node_delete": [], "rel_delete": [], "rel_create": []}

    for label in NODE_KEYS:

        if label in SKIPPED_LABELS:
            continue
        old, new = node_map(before, label), node_map(after, label)

        for key, props in new.items():
            previous = old.get(key)
            comparable = lambda row: {name: value for name, value in row.items() if name not in VOLATILE}

            if previous is None or comparable(previous) != comparable(props):
                plan["node_upsert"].append({"label": label, "key": key, "before": previous and
                                            {n: v for n, v in previous.items() if n != "embedding"},
                                            "after": {n: v for n, v in props.items() if n != "embedding"}})
        plan["node_delete"] += [{"label": label, "key": key, "before": {n: v for n, v in row.items() if n != "embedding"}}
                                for key, row in old.items() if key not in new]

    for name in RELATIONSHIPS:

        if name in TARIFF_RELATIONS:
            continue
        old, new = relation_set(before["relationships"][name]), relation_set(after["relationships"][name])

        for bucket, difference in (("rel_delete", old - new), ("rel_create", new - old)):

            for text in sorted(difference):
                start, end, props = json.loads(text)
                plan[bucket].append({"name": name, "start": start, "end": end, "props": props})

    # 종전공문
    wanted = node_map(after, "TCA_PRIOR_REF")
    citing_old: dict[str, set] = {key: set() for key in live["nodes"]}
    citing_new: dict[str, set] = {key: set() for key in wanted}

    for start, end in live["relations"]:
        citing_old[end].add(start)

    for row in after["relationships"]["cites_prior"]:
        citing_new[row["end"]].add(row["start"])
    by_members: dict[tuple, list[str]] = {}

    for key, members in citing_new.items():
        by_members.setdefault((wanted[key]["ref_no"], frozenset(members)), []).append(key)
    renamed: dict[str, str] = {}

    for key, members in citing_old.items():
        candidates = by_members.get((key, frozenset(members)), [])

        if key not in wanted and len(candidates) == 1:
            renamed[key] = candidates[0]
            plan["rename"].append({"old_key": key, "new_key": candidates[0], "before": live["nodes"][key],
                                   "after": wanted[candidates[0]]})
    reached = set(renamed.values())
    plan["node_upsert"] += [{"label": "TCA_PRIOR_REF", "key": key, "before": None, "after": props}
                            for key, props in wanted.items() if key not in reached and key not in live["nodes"]]
    plan["node_delete"] += [{"label": "TCA_PRIOR_REF", "key": key, "before": props}
                            for key, props in live["nodes"].items() if key not in renamed and key not in wanted]
    moved = {(start, renamed.get(end, end)) for start, end in live["relations"]}
    target = {(row["start"], row["end"]) for row in after["relationships"]["cites_prior"]}
    plan["rel_delete"] += [{"name": "cites_prior", "start": start, "end": end, "props": live["relations"][(start, original)]}
                           for start, original in live["relations"] for end in [renamed.get(original, original)]
                           if (start, end) not in target]
    plan["rel_create"] += [{"name": "cites_prior", "start": start, "end": end, "props": {}}
                           for start, end in sorted(target - moved)]
    return plan


def live_prior(driver, database: str) -> dict:
    nodes = {record["key"]: record["props"] for record in driver.execute_query(
        "MATCH (p:TCA_PRIOR_REF) RETURN p.ref_key AS key, properties(p) AS props", database_=database).records}
    relations = {(record["start"], record["end"]): record["props"] for record in driver.execute_query(
        "MATCH (d:TCA_DECISION)-[r:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF) "
        "RETURN d.decision_id AS start, p.ref_key AS end, properties(r) AS props", database_=database).records}
    return {"nodes": nodes, "relations": relations}


def database_name(driver) -> str:
    return driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]


def missing_delete_privileges(cursor: oracledb.Cursor, operations: list[dict]) -> list[str]:
    """삭제가 필요한데 권한이 없는 테이블. 구문 분석만 하므로 아무것도 지우지 않는다."""
    missing = []

    for table in sorted({op["table"] for op in operations if op["after"] is None}):
        try:
            cursor.parse(f"DELETE FROM {SCHEMA}.{table} WHERE 1 = 0")
        except oracledb.DatabaseError as error:

            if "ORA-41900" not in str(error) and "ORA-01031" not in str(error):
                raise
            missing.append(table)
    return missing


def summarize(plan: dict) -> dict:
    oracle = Counter((op["table"], "insert" if op["before"] is None else "delete" if op["after"] is None else "update")
                     for op in plan["oracle"])
    graph = plan["neo4j"]
    tokens = sum(item["tokens"] for item in plan["embed_inputs"].values())
    return {
        "oracle_rows": {f"{table}.{kind}": count for (table, kind), count in sorted(oracle.items())},
        "neo4j": {"rename": len(graph["rename"]),
                  **{name: dict(Counter(item.get("label", item.get("name")) for item in graph[name]))
                     for name in ("node_upsert", "node_delete", "rel_delete", "rel_create")}},
        "embedding": {"chunks": len(plan["embed_inputs"]), "tokens": tokens,
                      "usd": round(tokens / 1_000_000 * USD_PER_MILLION_TOKENS, 6), "model": EMBEDDING_MODEL},
    }


def make_plan(folder: Path) -> None:
    notice = parse_notice(catalog.NOTICE_FILE)
    connection = connect()
    cursor = connection.cursor()
    cursor.execute("SET TRANSACTION READ ONLY")
    oracledb.defaults.fetch_lobs = False
    operations, embed_inputs = oracle_plan(cursor, notice)
    missing = {"apply": missing_delete_privileges(cursor, operations),
               "restore": missing_delete_privileges(cursor, reverse_oracle(operations))}
    connection.rollback()
    before = build_graph(open_cursor())
    after = build_graph(open_cursor(), overlay_of(operations))

    with create_neo4j_driver() as driver:
        database = database_name(driver)
        live = live_prior(driver, database)
    graph = neo4j_plan(before, after, live)
    plan = {"created_at": datetime.now(catalog.KST).isoformat(), "neo4j_database": database, "oracle": operations,
            "neo4j": graph, "embed_inputs": embed_inputs,
            "totals": {"live_prior_nodes": len(live["nodes"]), "live_prior_relations": len(live["relations"]),
                       "after_prior_nodes": len(after["nodes"]["TCA_PRIOR_REF"]),
                       "after_prior_relations": len(after["relationships"]["cites_prior"])}}
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "plan.json"

    if target.exists():
        raise SystemExit(f"{target} 가 이미 있습니다. 백업을 덮어쓰지 않으니 새 폴더를 지정하세요.")
    target.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({**summarize(plan), "totals": plan["totals"]}, ensure_ascii=False, indent=2))
    print("삭제 권한이 없는 테이블(157번 SQL 승인·실행 필요):", missing)
    print("읽기 전용 미리보기입니다. 변경 전 값(백업)과 작업 목록:", target)


def embed(folder: Path, plan: dict) -> None:
    from openai import OpenAI

    from common.query_log_config import load_project_environment

    load_project_environment()

    client = OpenAI(timeout=60.0, max_retries=2)
    numbers = sorted(plan["embed_inputs"], key=int)
    response = client.embeddings.create(model=EMBEDDING_MODEL, input=[plan["embed_inputs"][n]["text"] for n in numbers])
    vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]

    if len(vectors) != len(numbers) or any(len(vector) != EMBEDDING_DIMENSION for vector in vectors):
        raise ValueError("임베딩 응답의 개수 또는 차원이 다릅니다.")
    (folder / "embeddings.json").write_text(json.dumps(dict(zip(numbers, vectors))), encoding="utf-8")
    usage = {"model": response.model, "chunks": len(numbers), "tokens": response.usage.total_tokens,
             "usd": round(response.usage.total_tokens / 1_000_000 * USD_PER_MILLION_TOKENS, 6)}
    (folder / "embedding_usage.json").write_text(json.dumps(usage), encoding="utf-8")
    print(f"임베딩 {len(numbers)}건을 저장했습니다.", usage)


def reverse_oracle(operations: list[dict]) -> list[dict]:
    return [{**op, "before": op["after"], "after": op["before"]} for op in reversed(operations)]


def values_for_write(op: dict, vectors: dict, restoring: bool) -> dict:
    """쓸 컬럼과 값. 벡터는 array 로 바꾼다. 새 벡터는 embeddings.json, 복구 벡터는 계획의 백업에서 온다."""
    values = dict(op["after"])

    if op["table"] != "TCA_DOC_SEM_CHUNK":
        return values
    number = str(op["key"]["SEM_CHUNK_NO"])

    if restoring:
        if "EMBEDDING" in values and values["EMBEDDING"] is not None:
            values["EMBEDDING"] = array.array("f", values["EMBEDDING"])
    elif number in vectors:
        values["EMBEDDING"] = array.array("f", vectors[number])
    return values


def insert_statement(table: str, values: dict) -> str:
    columns = [*values, "CREATE_USER_ID", "UPDATE_USER_ID"]
    stamps = ["EMBEDDING_CREATED_AT", "EMBEDDING_UPDATED_AT"] if "EMBEDDING" in values else []
    return (f"INSERT INTO {SCHEMA}.{table} ({', '.join(columns + stamps)}) "
            f"VALUES ({', '.join([':' + name for name in columns] + ['SYSTIMESTAMP'] * len(stamps))})")


def write_oracle(plan: dict, vectors: dict, restoring: bool) -> None:
    """한 트랜잭션으로 적용한다. 현재 값이 작업의 before 와 하나라도 다르면 전부 되돌린다."""
    operations = reverse_oracle(plan["oracle"]) if restoring else plan["oracle"]
    oracledb.defaults.fetch_lobs = False

    with connect() as connection:
        cursor = connection.cursor()
        # 적용 뒤 복구까지 할 수 있을 때만 시작한다
        needed = operations if restoring else operations + reverse_oracle(operations)

        if missing := missing_delete_privileges(cursor, needed):
            raise SystemExit(f"삭제 권한이 없어 시작하지 않습니다: {missing} (157_proposed_notice_reload_delete_grant.sql)")

        try:
            for op in operations:
                table = op["table"]

                if table not in TABLES:
                    raise ValueError(f"대상이 아닌 테이블입니다: {table}")
                where = " AND ".join(f"{name} = :{name}" for name in op["key"])
                checked = [name for name in (op["before"] or {}) if name != "EMBEDDING"] or list(op["key"])
                cursor.execute(f"SELECT {', '.join(checked)} FROM {SCHEMA}.{table} WHERE {where} FOR UPDATE", op["key"])
                found = cursor.fetchone()
                expected = None if op["before"] is None else tuple((op["before"] or {}).get(n, op["key"].get(n)) for n in checked)

                if (found is None) != (expected is None) or (found is not None and tuple(found) != expected):
                    raise ValueError(f"계획의 변경 전 값과 다릅니다: {table} {op['key']}")

                if op["after"] is None:
                    cursor.execute(f"DELETE FROM {SCHEMA}.{table} WHERE {where}", op["key"])
                elif op["before"] is None:
                    values = {**op["key"], **values_for_write(op, vectors, restoring)}
                    cursor.execute(insert_statement(table, values), values | {"CREATE_USER_ID": PIPELINE_USER,
                                                                             "UPDATE_USER_ID": PIPELINE_USER})
                else:
                    values = values_for_write(op, vectors, restoring)
                    assignments = ", ".join(f"{name} = :{name}" for name in values)
                    assignments += ", EMBEDDING_UPDATED_AT = SYSTIMESTAMP" if "EMBEDDING" in values else ""
                    cursor.execute(f"UPDATE {SCHEMA}.{table} SET {assignments}, UPDATE_DATE = SYSTIMESTAMP, "
                                   f"UPDATE_USER_ID = :UPDATE_USER_ID WHERE {where}",
                                   {**values, **op["key"], "UPDATE_USER_ID": PIPELINE_USER})

                if cursor.rowcount != 1:
                    raise ValueError(f"한 행이 바뀌어야 합니다: {table} {op['key']} ({cursor.rowcount})")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    print(f"Oracle {len(operations):,}행을 {'복구' if restoring else '반영'}했습니다.")


def verify_oracle(plan: dict) -> int:
    oracledb.defaults.fetch_lobs = False
    wrong = []

    with connect() as connection:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")

        for op in plan["oracle"]:
            where = " AND ".join(f"{name} = :{name}" for name in op["key"])
            columns = [name for name in (op["after"] or {}) if name != "EMBEDDING"] or list(op["key"])
            cursor.execute(f"SELECT {', '.join(columns)} FROM {SCHEMA}.{op['table']} WHERE {where}", op["key"])
            found = cursor.fetchone()
            expected = None if op["after"] is None else tuple(op["after"].get(n, op["key"].get(n)) for n in columns)

            if (None if found is None else tuple(found)) != expected:
                wrong.append((op["table"], op["key"]))
    print(f"Oracle 작업 {len(plan['oracle']):,}건 중 변경 후와 다른 것 {len(wrong)}건", wrong[:10])
    return len(wrong)


# ==============================================================
# Neo4j: 한 쓰기 트랜잭션으로 관계 삭제 → rename → 노드 → 관계 생성 → 노드 삭제 순서로 적용한다
# ==============================================================
def reverse_neo4j(graph: dict) -> dict:
    return {
        "rename": [{"old_key": r["new_key"], "new_key": r["old_key"], "before": r["after"], "after": r["before"]}
                   for r in graph["rename"]],
        "node_upsert": [{**item, "before": item["after"], "after": item["before"]}
                        for item in graph["node_upsert"] if item["before"] is not None]
                       + [{**item, "before": None, "after": item["before"]} for item in graph["node_delete"]],
        "node_delete": [{**item, "before": item["after"]} for item in graph["node_upsert"] if item["before"] is None],
        "rel_delete": graph["rel_create"],
        "rel_create": graph["rel_delete"],
    }


def relation_pattern(name: str) -> tuple[str, str]:
    type_, start, end, discriminator = RELATIONSHIPS[name]
    inner = f"[r:{type_} {{{discriminator}: $props.{discriminator}}}]" if discriminator else f"[r:{type_}]"
    return (f"(a:{start} {{{NODE_KEYS[start]}: $start}})-{inner}->(b:{end} {{{NODE_KEYS[end]}: $end}})", inner)


def node_statements() -> dict[str, str]:
    blocks = expected_cypher().split("// name: ")[1:]
    return {block.split("\n", 1)[0].strip(): block.split("\n", 1)[1].strip() for block in blocks}


RENAME = "MATCH (n:TCA_PRIOR_REF {ref_key: $old}) SET n += $props RETURN count(n) AS total"


def apply_neo4j(transaction, graph: dict, current: dict) -> None:
    statements = node_statements()
    batch = datetime.now(catalog.KST).strftime("%Y%m%d%H%M%S")

    def run(query: str, expected: int | None = 1, **parameters) -> None:
        counted = transaction.run(query, parameters).single()

        if expected is not None and counted["total"] != expected:
            raise ValueError(f"대상 수가 다릅니다({counted['total']}): {parameters}")

    for item in graph["rel_delete"]:
        pattern, _ = relation_pattern(item["name"])
        run(f"MATCH {pattern} DELETE r RETURN count(*) AS total", start=item["start"], end=item["end"], props=item["props"])

    for item in graph["rename"]:   # 관계는 그대로 두고 속성만 바꾼다. 적재 이력 속성은 남긴다
        removed = {name: None for name in item["before"] if name not in item["after"] and name not in VOLATILE}
        run(RENAME, old=item["old_key"], props=item["after"] | removed | {"ref_key": item["new_key"]})

    for item in graph["node_upsert"]:
        label, props = item["label"], dict(item["after"])

        if label == "TCA_CHUNK":   # 벡터는 정정(또는 복구)한 Oracle 에서 읽는다
            stored = current.get(item["key"])

            if stored is None or stored["chunk_body_hash"] != props["chunk_body_hash"]:
                raise ValueError(f"Oracle 청크가 계획과 다릅니다. Oracle 을 먼저 적용하세요: {item['key']}")
            props = stored
        removed = {name: None for name in (item["before"] or {}) if name not in props and name not in VOLATILE}
        transaction.run(statements[f"node_{label.lower()}"], rows=[props | removed], model_version=MODEL_VERSION,
                        batch=batch).consume()

    for item in graph["rel_create"]:
        transaction.run(statements[f"rel_{item['name']}"],
                        rows=[{"start": item["start"], "end": item["end"], "props": item["props"]}], batch=batch).consume()
        pattern, _ = relation_pattern(item["name"])
        run(f"MATCH {pattern} RETURN count(r) AS total", start=item["start"], end=item["end"], props=item["props"])

    for item in graph["node_delete"]:
        label = item["label"]
        run(f"MATCH (n:{label} {{{NODE_KEYS[label]}: $key}}) WHERE NOT (n)--() DELETE n RETURN count(*) AS total",
            expected=None, key=item["key"])
        run(f"MATCH (n:{label} {{{NODE_KEYS[label]}: $key}}) RETURN count(n) AS total", expected=0, key=item["key"])

    # 관계가 남아 지우지 못한 노드가 있거나 TCA_DECIDED_* 가 빠지면 위 검사에서 되돌아간다


def write_neo4j(plan: dict, restoring: bool, confirm: str | None) -> None:
    graph = reverse_neo4j(plan["neo4j"]) if restoring else plan["neo4j"]
    current = node_map(build_graph(open_cursor()), "TCA_CHUNK")

    with create_neo4j_driver() as driver:
        database = database_name(driver)

        if confirm != database or database != plan["neo4j_database"]:
            raise SystemExit(f"--confirm-database {plan['neo4j_database']} 를 지정해야 합니다 (접속: {database}).")

        with driver.session(database=database) as session:
            session.execute_write(apply_neo4j, graph, current)
    print(f"Neo4j 를 {'복구' if restoring else '반영'}했습니다.")


def verify_neo4j(plan: dict) -> int:
    graph, wrong = plan["neo4j"], []

    with create_neo4j_driver() as driver:
        database = database_name(driver)

        def total(query: str, **parameters) -> int:
            return driver.execute_query(query, parameters, database_=database).records[0]["total"]

        for item in graph["node_upsert"] + [{"label": "TCA_PRIOR_REF", "key": r["new_key"]} for r in graph["rename"]]:
            key = NODE_KEYS[item["label"]]

            if total(f"MATCH (n:{item['label']} {{{key}: $key}}) RETURN count(n) AS total", key=item["key"]) != 1:
                wrong.append(("node", item["key"]))

        for item in graph["node_delete"]:
            key = NODE_KEYS[item["label"]]

            if total(f"MATCH (n:{item['label']} {{{key}: $key}}) RETURN count(n) AS total", key=item["key"]):
                wrong.append(("deleted_node", item["key"]))

        for bucket, expected in (("rel_create", 1), ("rel_delete", 0)):

            for item in graph[bucket]:
                pattern, _ = relation_pattern(item["name"])

                if total(f"MATCH {pattern} RETURN count(r) AS total", start=item["start"], end=item["end"],
                         props=item["props"]) != expected:
                    wrong.append((bucket, item["name"], item["start"], item["end"]))
        counts = (total("MATCH (p:TCA_PRIOR_REF) RETURN count(p) AS total"),
                  total("MATCH ()-[r:TCA_CITES_PRIOR]->() RETURN count(r) AS total"))
    print(f"Neo4j 계획과 다른 것 {len(wrong)}건, 종전공문 노드·관계 {counts}", wrong[:10])
    return len(wrong)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("plan", "embed", "apply", "verify", "restore"))
    parser.add_argument("--dir", type=Path, required=True, help="계획·백업을 두는 폴더 (Git 제외 위치)")
    parser.add_argument("--target", choices=("oracle", "neo4j"))
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-database")
    args = parser.parse_args()

    if args.command == "plan":
        make_plan(args.dir)
        return
    plan = json.loads((args.dir / "plan.json").read_text(encoding="utf-8"))

    if args.command in ("apply", "restore", "embed") and not args.execute:
        print(json.dumps(summarize(plan), ensure_ascii=False, indent=2))
        print("dry-run: --execute 가 없어 아무것도 바꾸지 않았습니다.")
        return

    if args.command == "embed":
        embed(args.dir, plan)
        return

    if args.target is None:
        raise SystemExit("--target oracle|neo4j 를 지정하세요.")

    if args.command == "verify":
        raise SystemExit(1 if (verify_oracle if args.target == "oracle" else verify_neo4j)(plan) else 0)
    restoring = args.command == "restore"

    if args.target == "neo4j":
        write_neo4j(plan, restoring, args.confirm_database)
        return
    vectors = {}

    if not restoring and plan["embed_inputs"]:
        path = args.dir / "embeddings.json"
        vectors = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

        if missing := set(plan["embed_inputs"]) - set(vectors):
            raise SystemExit(f"임베딩이 없는 청크 {len(missing)}건: 먼저 embed 를 실행하세요 (유료).")
    write_oracle(plan, vectors, restoring)


if __name__ == "__main__":
    main()
