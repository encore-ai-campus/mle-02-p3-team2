"""Oracle 의 품목분류 결정 주변 데이터를 공유 Neo4j 에 TCA_ 그래프로 싣고 대조합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.load_tca_graph
      -> dry-run (기본): Oracle·Neo4j 를 읽기만 하고 적재 대상 건수와 사전 점검 결과를 출력한다
  ... load_tca_graph --execute --confirm-database <Neo4j 데이터베이스 이름>
      -> 사전 점검을 통과한 경우에만 TCA_ 노드·관계를 MERGE 한 뒤 대조한다
  ... load_tca_graph --verify
      -> 적재된 그래프를 Oracle 과 키 단위로 대조한다 (읽기만)

Oracle 은 읽기 전용 세션만 쓴다. TCA_ 가 아닌 노드·관계는 만들지도 바꾸지도 지우지도 않는다.
"""

import argparse
import datetime
import re
from collections import Counter
from pathlib import Path

from common.neo4j_connection import create_neo4j_driver
from common.neo4j_db_session import Neo4jDbSession
from common.oracle_db_session import OracleDbSession

from ..simple.trade_search_service import cited_rules             # 결정 원문이 인용한 통칙·주를 찾는 규칙 (simple 과 동일)

HERE = Path(__file__).parent
NAMESPACE = "load_tca_graph"                                       # .sql · .cypher mapper 이름
BATCH_SIZE = 1000                                                  # 적재 트랜잭션 하나의 행 수

# 노드 라벨 -> 식별키 속성 (Oracle 키와의 대응은 설계서 2절)
NODE_KEYS = {"TCA_DECISION": "decision_id", "TCA_DECISION_ITEM": "item_key", "TCA_HS_CODE": "hs_code_key",
             "TCA_HS6": "hs6_code", "TCA_RULE": "location_key", "TCA_PRIOR_REF": "ref_key"}
NODE_STATEMENTS = {"TCA_DECISION": "node_decision", "TCA_DECISION_ITEM": "node_item", "TCA_HS_CODE": "node_hs_code",
                   "TCA_HS6": "node_hs6", "TCA_RULE": "node_rule", "TCA_PRIOR_REF": "node_prior_ref"}
# 관계 statement -> (관계 타입, 시작 라벨, 끝 라벨)
RELATIONSHIPS = {
    "rel_has_item": ("TCA_HAS_ITEM", "TCA_DECISION", "TCA_DECISION_ITEM"),
    "rel_decided_as": ("TCA_DECIDED_AS", "TCA_DECISION_ITEM", "TCA_HS_CODE"),
    "rel_previously_as": ("TCA_PREVIOUSLY_AS", "TCA_DECISION_ITEM", "TCA_HS_CODE"),
    "rel_item_in_hs6": ("TCA_IN_HS6", "TCA_DECISION_ITEM", "TCA_HS6"),
    "rel_code_in_hs6": ("TCA_IN_HS6", "TCA_HS_CODE", "TCA_HS6"),
    "rel_parent_of": ("TCA_PARENT_OF", "TCA_HS_CODE", "TCA_HS_CODE"),
    "rel_part_of": ("TCA_PART_OF", "TCA_RULE", "TCA_RULE"),
    "rel_replaced_by": ("TCA_REPLACED_BY", "TCA_DECISION", "TCA_DECISION"),
    "rel_cites_rule": ("TCA_CITES_RULE", "TCA_DECISION", "TCA_RULE"),
    "rel_cites_prior": ("TCA_CITES_PRIOR", "TCA_DECISION", "TCA_PRIOR_REF"),
}
# 종전공문 번호 조각: 공백과 끝의 '호' 를 뺀 '품목분류4과-10561' 꼴. 고시 번호는 따로 제외한다
PRIOR_REF = re.compile(r"^[가-힣]+\d*[가-힣]*\d*-\d+$")


# ==============================================================
# Oracle·Neo4j 값을 Neo4j 속성으로 쓸 수 있게 바꾼다 (시각 없는 DATE -> date, 정수인 소수 -> int)
# ==============================================================
def property_value(value):

    if isinstance(value, datetime.datetime) and value.time() == datetime.time.min:
        return value.date()

    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


# ==============================================================
# Oracle 읽기 -> 라벨별 노드 행, 관계별 (시작 키, 끝 키) 행
# ==============================================================
def read_oracle() -> dict:
    session = OracleDbSession(mapper_root=HERE, camel_case_keys=False, sql_log_mode="none", read_only=True,
                              denied_users=("ADMIN",), verify_session_user=True, max_string_size="EXTENDED")

    def rows(name: str) -> list[dict]:
        return [{key.lower(): property_value(value) for key, value in row.items()}
                for row in session.select_list(f"{NAMESPACE}.{name}")]

    decisions, items, codes, rules = rows("decision"), rows("item"), rows("hs"), rows("rule")
    successors, texts, allowed = rows("successor"), rows("rule_text"), rows("allowed_artifacts")

    # 파생 1: 인용 규정은 호 단위가 아니라 상위 단위(부·류의 주, 통칙 한 호)에 연결한다
    units = {}

    for rule in rules:

        if not rule["parent_key"]:
            units.setdefault(rule["source_locator"], rule["location_key"])
    cites = {(row["decision_id"], units[unit]) for row in texts
             for unit, _ in cited_rules(row["body"] or "") if unit in units}
    # 파생 2: 종전공문 번호
    refs = set()

    for decision in decisions:

        for part in (decision["prior_ref_no"] or "").split(","):
            token = part.replace(" ", "").removesuffix("호")

            if token and "고시" not in token and PRIOR_REF.match(token):
                refs.add((decision["decision_id"], token))

    hs6 = sorted({row["hs6_code"] for row in items + codes if row["hs6_code"]})
    nodes = {"TCA_DECISION": decisions, "TCA_DECISION_ITEM": items, "TCA_HS_CODE": codes,
             "TCA_HS6": [{"hs6_code": code} for code in hs6], "TCA_RULE": rules,
             "TCA_PRIOR_REF": [{"ref_key": token} for token in sorted({token for _, token in refs})]}

    def pairs(values) -> list[dict]:
        return [{"start": start, "end": end} for start, end in sorted(values)]

    def mapped(role: str) -> list[dict]:
        return pairs({(row["item_key"], row["hs_code_key"]) for row in items
                      if row["code_role"] == role and row["current_match"] == "EXACT" and row["hs_code_key"]})

    relationships = {
        "rel_has_item": pairs({(row["decision_id"], row["item_key"]) for row in items}),
        "rel_decided_as": mapped("DECIDED"),
        "rel_previously_as": mapped("PREVIOUS"),
        "rel_item_in_hs6": pairs({(row["item_key"], row["hs6_code"]) for row in items if row["hs6_code"]}),
        "rel_code_in_hs6": pairs({(row["hs_code_key"], row["hs6_code"]) for row in codes if row["hs6_code"]}),
        "rel_parent_of": pairs({(row["parent_key"], row["hs_code_key"]) for row in codes if row["parent_key"]}),
        "rel_part_of": pairs({(row["location_key"], row["parent_key"]) for row in rules if row["parent_key"]}),
        "rel_replaced_by": pairs({(row["decision_id"], row["successor_id"]) for row in successors}),
        "rel_cites_rule": pairs(cites),
        "rel_cites_prior": pairs(refs),
    }
    return {"nodes": nodes, "relationships": relationships, "allowed": allowed}


# ==============================================================
# 적재 전 점검: 키 중복, 연결 대상 누락, 상위 계층 누락, 정책 위반
# ==============================================================
def precheck(data: dict) -> dict[str, int]:
    nodes, relationships = data["nodes"], data["relationships"]
    keys = {label: [row[NODE_KEYS[label]] for row in rows] for label, rows in nodes.items()}
    sets = {label: set(values) for label, values in keys.items()}
    problems = {"노드 식별키 중복": sum(len(keys[label]) - len(sets[label]) for label in keys), "관계 연결 대상 누락": 0}

    for name, rows in relationships.items():
        _, start, end = RELATIONSHIPS[name]
        problems["관계 연결 대상 누락"] += sum(1 for row in rows
                                       if row["start"] not in sets[start] or row["end"] not in sets[end])
    # 상위 코드가 있다고 되어 있는데 적재 대상에 없는 코드, 최상위(2자리)가 아닌데 상위 코드가 없는 코드
    codes = nodes["TCA_HS_CODE"]
    problems["상위 HS 코드 누락"] = sum(1 for row in codes
                                   if row["parent_key"] and row["parent_key"] not in sets["TCA_HS_CODE"])
    problems["상위 연결 없는 하위 코드"] = sum(1 for row in codes if not row["parent_key"] and len(row["hs_code"]) > 2)
    problems["EXACT 인데 대상 코드 없음"] = sum(
        1 for row in nodes["TCA_DECISION_ITEM"]
        if row["current_match"] == "EXACT" and row["hs_code_key"] not in sets["TCA_HS_CODE"])
    allowed = {(row["source_artifact_id"], row["data_kind_cd"]) for row in data["allowed"]}
    kinds = {"TCA_DECISION": "CLSF_DECISION", "TCA_DECISION_ITEM": "CLSF_DECISION", "TCA_HS_CODE": "HS_CODE",
             "TCA_RULE": "RULE_DOC"}
    problems["데이터 사용 정책 위반"] = sum(1 for label, kind in kinds.items() for row in nodes[label]
                                    if (row["source_artifact_id"], kind) not in allowed)
    return problems


# ==============================================================
# Neo4j 현재 상태: 전체 건수, TCA_ 건수, 이름 충돌
# ==============================================================
def neo4j_state(graph: Neo4jDbSession) -> dict:
    totals = graph.select_one(f"{NAMESPACE}.database_totals")
    tca = graph.select_one(f"{NAMESPACE}.tca_totals")
    # TCA_ 이름의 제약이 다른 라벨에 걸려 있거나, 다른 이름의 제약이 TCA_ 라벨에 걸려 있으면 충돌
    clashes = [row["name"] for row in graph.select_list(f"{NAMESPACE}.schema_names")
               if row["name"].startswith("TCA_")
               != any(label.startswith("TCA_") for label in row["labelsOrTypes"] or [])]
    return {**totals, "tca_nodes": tca["nodes"], "foreign_tca_nodes": tca["foreign_nodes"], "clashes": clashes}


# ==============================================================
# 적재: 제약·인덱스 -> 노드 -> 관계 (모두 MERGE)
# ==============================================================
def load(graph: Neo4jDbSession, data: dict, batch: str) -> None:

    for label in NODE_KEYS:
        graph.execute(f"{NAMESPACE}.constraint_{label.lower()}")
    graph.execute(f"{NAMESPACE}.index_decision_entry")
    graph.execute(f"{NAMESPACE}.index_hs_code")
    steps = [(NODE_STATEMENTS[label], rows) for label, rows in data["nodes"].items()]
    steps += [(name, data["relationships"][name]) for name in RELATIONSHIPS]

    for statement, rows in steps:

        for start in range(0, len(rows), BATCH_SIZE):
            graph.execute(f"{NAMESPACE}.{statement}", {"rows": rows[start:start + BATCH_SIZE], "batch": batch})
        print(f"  {statement}: {len(rows):,}")


# ==============================================================
# 대조: 라벨별 키 집합, 관계별 (타입, 시작 키, 끝 키) 집합. 반환값은 불일치 건수
# ==============================================================
def verify(graph: Neo4jDbSession, data: dict) -> int:
    failures = 0
    allowed_ids = {row["source_artifact_id"] for row in data["allowed"]}
    restricted = 0

    for label, key in NODE_KEYS.items():
        actual = graph.select_list(f"{NAMESPACE}.keys_{label.lower()}")
        expected_keys = {row[key] for row in data["nodes"][label]}
        actual_keys = {row["key"] for row in actual}
        missing, extra = len(expected_keys - actual_keys), len(actual_keys - expected_keys)
        failures += missing + extra
        restricted += sum(1 for row in actual
                          if row["source_artifact_id"] and row["source_artifact_id"] not in allowed_ids)
        print(f"  {label}: Oracle {len(expected_keys):,} · Neo4j {len(actual_keys):,} · 누락 {missing} · 초과 {extra}")

    def key_of(labels: list[str], properties: dict):
        label = next(label for label in labels if label != "TCA_NODE")
        return label, properties[NODE_KEYS[label]]

    actual_relationships = {(row["type"], key_of(row["start_labels"], row["start"]),
                             key_of(row["end_labels"], row["end"]))
                            for row in graph.select_list(f"{NAMESPACE}.relationship_keys")}
    expected_relationships = {(type_, (start, row["start"]), (end, row["end"]))
                              for name, (type_, start, end) in RELATIONSHIPS.items()
                              for row in data["relationships"][name]}
    missing = expected_relationships - actual_relationships
    extra = actual_relationships - expected_relationships
    crossing = graph.select_one(f"{NAMESPACE}.crossing")["total"]
    print(f"  관계: Oracle {len(expected_relationships):,} · Neo4j {len(actual_relationships):,}"
          f" · 누락 {len(missing)} · 초과 {len(extra)} {dict(Counter(item[0] for item in missing | extra))}")
    print(f"  다른 그래프와 연결된 관계: {crossing} · 현재 정책이 허용하지 않는 원천의 노드: {restricted}")
    return failures + len(missing) + len(extra) + crossing + restricted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true", help="Neo4j 에 TCA_ 그래프를 적재한다")
    parser.add_argument("--verify", action="store_true", help="적재된 그래프를 Oracle 과 대조한다")
    parser.add_argument("--confirm-database", help="--execute 에 필요한 Neo4j 데이터베이스 이름")
    args = parser.parse_args()

    data = read_oracle()
    print("[적재 대상]")

    for label, rows in data["nodes"].items():
        print(f"  {label}: {len(rows):,}")

    for name, (type_, start, _) in RELATIONSHIPS.items():
        print(f"  {type_} ({start} 에서): {len(data['relationships'][name]):,}")
    node_total = sum(len(rows) for rows in data["nodes"].values())
    relationship_total = sum(len(rows) for rows in data["relationships"].values())
    print(f"  합계: 노드 {node_total:,} · 관계 {relationship_total:,}")

    problems = precheck(data)
    print("[사전 점검]", problems)

    driver = create_neo4j_driver()

    try:
        # 연결한 데이터베이스 이름을 서버에서 받는다 (실행 확인과 세션 고정에 쓴다)
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]
        graph = Neo4jDbSession(mapper_root=HERE, driver=driver, database=database, cypher_log_mode="none")
        state = neo4j_state(graph)
        print(f"[Neo4j {database}] 현재 노드 {state['nodes']:,} · 관계 {state['relationships']:,}"
              f" · 기존 TCA_ 노드 {state['tca_nodes']:,}")
        # 다시 실행하면 이미 있는 TCA_ 만큼은 늘지 않는다 (최초 적재 기준의 상한)
        print(f"  적재 후 예상(상한): 노드 {state['nodes'] - state['tca_nodes'] + node_total:,}"
              f" · 관계 {state['relationships'] + (0 if state['tca_nodes'] else relationship_total):,}")
        conflicts = state["foreign_tca_nodes"] + len(state["clashes"])
        print(f"  충돌: TCA_NODE 없는 TCA_ 노드 {state['foreign_tca_nodes']} · 제약 이름 {state['clashes']}")

        if args.execute:

            if args.confirm_database != database:
                raise SystemExit(f"--confirm-database {database} 를 함께 지정해야 적재합니다.")

            if any(problems.values()) or conflicts:
                raise SystemExit("사전 점검에 실패해 적재하지 않습니다.")
            batch = datetime.datetime.now().strftime("tca_%Y%m%d_%H%M%S")
            print(f"[적재] load_batch={batch}")
            load(graph, data, batch)

        if args.execute or args.verify:
            print("[대조]")
            failures = verify(graph, data)
            print("결과:", "일치" if not failures else f"불일치 {failures}건")

            if failures:
                raise SystemExit(1)
        else:
            print("dry-run: Neo4j 에 아무것도 쓰지 않았습니다.")
    finally:
        driver.close()


if __name__ == "__main__":
    main()
