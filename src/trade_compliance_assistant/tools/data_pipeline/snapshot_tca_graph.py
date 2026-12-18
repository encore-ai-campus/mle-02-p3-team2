"""Neo4j 에 실제로 적재된 TCA_ 그래프를 읽어 메모리 변환 결과와 같은 모양으로 돌려주고, Steam 그래프의 불변 여부를 지문으로 확인한다.

이 파일은 Neo4j 를 읽기만 한다 (MATCH·SHOW 문장만 호출). 읽은 결과는 verify_tca_graph.verify_graph 가 메모리 변환 결과와 같은 기준으로
Oracle 원본과 대조한다. 메모리 변환 검증과 실제 DB 검증은 출력 제목으로 구분한다.

  read_graph      현재 모델(model_version) 노드·관계 전체 -> {"nodes", "relationships", "rule_keys"}
  steam_snapshot  비 TCA_ 노드·관계의 건수와 내용 해시 (적재 전후 비교용)
  live_checks     DB 에만 있는 점검 (총 건수, 인덱스·제약 상태, 모델 표지 없는 TCA_ 노드)
"""

import hashlib                                                                                       # 노드·관계 내용의 지문(SHA-256) 계산
import json                                                                                          # 속성을 정렬된 JSON 으로 만들어 해시 입력으로 사용

from common.neo4j_db_session import Neo4jDbSession                                # Cypher Mapper 조회 세션

from .build_tca_graph import MODEL_VERSION, NAMESPACE, NODE_KEYS, RELATIONSHIPS                      # 라벨·관계 정의와 모델 표지

SYSTEM_PROPERTIES = ("model_version", "load_batch")                                                  # 적재 도구가 붙이는 표지 (원본 컬럼이 아니라 비교에서 제외)


# ==============================================================
# 현재 모델의 노드·관계를 읽어 verify_graph 입력 형태로 되돌린다
# ==============================================================
def read_graph(graph: Neo4jDbSession) -> dict:
    binds = {"model_version": MODEL_VERSION}                                                         # 모든 snapshot 문장이 받는 바인드
    nodes, relationships = {}, {}                                                                    # 라벨 -> 노드 속성 목록, 관계 이름 -> 행 목록

    for label in NODE_KEYS:
        rows = graph.select_list(f"{NAMESPACE}.snapshot_node_{label.lower()}", binds)                # 라벨 하나의 노드 속성 전체
        nodes[label] = [{key: value for key, value in row["props"].items() if key not in SYSTEM_PROPERTIES} for row in rows]

    for name in RELATIONSHIPS:
        rows = graph.select_list(f"{NAMESPACE}.snapshot_rel_{name}", binds)                          # 관계 종류 하나의 양끝 키와 속성
        relationships[name] = [{"start": row["start"], "end": row["end"],
                                "props": {key: value for key, value in row["props"].items() if key not in SYSTEM_PROPERTIES}}
                               for row in rows]
    rule_keys = [row["key"] for row in graph.select_list(f"{NAMESPACE}.snapshot_rule_keys", binds)]  # TCA_RULE 라벨이 붙은 위치 키
    return {"nodes": nodes, "relationships": relationships, "rule_keys": rule_keys, "allowed": [], "names": {}}


def _digest(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)                        # 정렬 키 JSON (Neo4j 시간 형식은 문자열로)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()                                          # 내용 지문


# ==============================================================
# Steam 등 비 TCA_ 그래프의 지문: 건수 + 노드·관계 내용 해시 (적재 전후에 같아야 한다)
# ==============================================================
def steam_snapshot(graph: Neo4jDbSession) -> dict:
    node_hashes, per_label = [], {}                                                                  # 노드 지문 목록, 라벨 조합별 지문 목록

    for row in graph.select_list(f"{NAMESPACE}.steam_nodes"):
        digest = _digest([row["id"], sorted(row["labels"]), row["props"]])                           # 식별자·라벨·속성 전체를 한 지문으로
        node_hashes.append(digest)
        per_label.setdefault("+".join(sorted(row["labels"])), []).append(digest)
    relationship_hashes, per_type = [], {}                                                           # 관계 지문 목록, 관계 종류별 지문 목록

    for row in graph.select_list(f"{NAMESPACE}.steam_relationships"):
        digest = _digest([row["id"], row["type"], row["start"], row["end"], row["props"]])           # 식별자·종류·양끝·속성 전체
        relationship_hashes.append(digest)
        per_type.setdefault(row["type"], []).append(digest)
    combine = lambda items: hashlib.sha256("".join(sorted(items)).encode("ascii")).hexdigest()       # 순서와 무관한 집합 지문
    return {"nodes": len(node_hashes), "relationships": len(relationship_hashes), "node_hash": combine(node_hashes),
            "relationship_hash": combine(relationship_hashes),
            "node_hash_by_label": {key: [len(items), combine(items)] for key, items in sorted(per_label.items())},
            "relationship_hash_by_type": {key: [len(items), combine(items)] for key, items in sorted(per_type.items())}}


# ==============================================================
# 두 Steam 지문 비교: 같으면 빈 목록, 다르면 달라진 항목 이름 목록
# ==============================================================
def compare_steam(before: dict, after: dict) -> list[str]:
    differences = [name for name in ("nodes", "relationships", "node_hash", "relationship_hash") if before[name] != after[name]]
    differences += [f"라벨 {key}" for key in set(before["node_hash_by_label"]) | set(after["node_hash_by_label"])
                    if before["node_hash_by_label"].get(key) != after["node_hash_by_label"].get(key)]
    differences += [f"관계 {key}" for key in set(before["relationship_hash_by_type"]) | set(after["relationship_hash_by_type"])
                    if before["relationship_hash_by_type"].get(key) != after["relationship_hash_by_type"].get(key)]
    return differences


# ==============================================================
# DB 에서만 확인되는 점검: 총 건수, 모델 표지 없는 TCA_ 노드, 인덱스·제약 상태
# ==============================================================
def live_checks(graph: Neo4jDbSession, data: dict) -> list[tuple[str, bool, str]]:
    results = []                                                                                     # (항목, 일치, 상세)
    totals = graph.select_one(f"{NAMESPACE}.live_totals")                                            # TCA_ 노드 수, TCA_ 가 닿는 관계 수
    node_total = sum(len(rows) for rows in data["nodes"].values())                                   # 읽은 현재 모델 노드 수
    rel_total = sum(len(rows) for rows in data["relationships"].values())                            # 읽은 현재 모델 관계 수
    results.append(("DB 총 TCA_ 노드 = 읽은 현재 모델 노드", totals["nodes"] == node_total, f"DB {totals['nodes']:,} · 읽음 {node_total:,}"))
    results.append(("DB 총 TCA_ 관계 = 읽은 현재 모델 관계", totals["relationships"] == rel_total, f"DB {totals['relationships']:,} · 읽음 {rel_total:,}"))
    state = graph.select_one(f"{NAMESPACE}.tca_totals", {"model_version": MODEL_VERSION})            # 모델 표지·보조 라벨 점검
    results.append(("모델 표지 없는 TCA_ 노드 없음", state["nodes"] == state["current_model_nodes"] and state["foreign_nodes"] == 0,
                    f"전체 {state['nodes']:,} · 현재 모델 {state['current_model_nodes']:,} · TCA_NODE 없음 {state['foreign_nodes']}"))
    constraints = {row["name"] for row in graph.select_list(f"{NAMESPACE}.live_constraints")}        # 존재하는 제약 이름
    missing = [f"{label}_KEY" for label in NODE_KEYS if f"{label}_KEY" not in constraints]
    results.append(("노드 키 제약 존재", not missing, f"{len(NODE_KEYS) - len(missing)}/{len(NODE_KEYS)} {missing}"))
    indexes = {row["name"]: row for row in graph.select_list(f"{NAMESPACE}.live_indexes")}           # 인덱스 이름 -> 상태 행
    wanted = ["TCA_DECISION_NOTICE_ENTRY", "TCA_HS_CODE_CODE", "TCA_TARIFF_CODE_CODE", "TCA_USAGE_LATEST", "TCA_CHUNK_EMBEDDING"]
    bad = [name for name in wanted if name not in indexes or indexes[name]["state"] != "ONLINE" or indexes[name]["populationPercent"] != 100.0]
    results.append(("인덱스 ONLINE·100% (범위 4 + 벡터 1)", not bad, f"문제 {bad}" if bad else "모두 ONLINE"))
    return results
