"""Oracle 의 무역 데이터와 공유 Neo4j 그래프(TC_)가 같은 키·관계를 가지는지 확인합니다 (둘 다 읽기만).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.verify_graph

그래프는 PostgreSQL 판의 적재 도구가 한 번 만들고 두 구현이 함께 씁니다. 여기에는 쓰기 기능이 없습니다.
"""

from pathlib import Path

from neo4j import READ_ACCESS

from common.neo4j_db_session import Neo4jDbSession

from ..simple_project.trade_repository import create_session
from ..simple_graph.trade_graph_repository import create_driver

NODE_QUERIES = {"TC_HS": "node_hs", "TC_CASE": "node_case", "TC_LEGAL": "node_legal",
                "TC_ORIGIN_RULE": "node_origin_rule", "TC_AGREEMENT": "node_agreement", "TC_COUNTRY": "node_country",
                "TC_MEASURE": "node_measure", "TC_CONTROL": "node_control"}
RELATIONSHIP_QUERIES = {"TC_PARENT_OF": "rel_parent_of", "TC_HAS_CASE": "rel_has_case",
                        "TC_REFERENCES": "rel_references", "TC_HAS_ORIGIN_RULE": "rel_has_origin_rule",
                        "TC_BELONGS_TO": "rel_belongs_to", "TC_HAS_PARTY": "rel_has_party",
                        "TC_MAY_BE_CONTROLLED_AS": "rel_may_be_controlled_as", "TC_IMPOSES": "rel_imposes"}


# ==============================================================
# Oracle → 라벨별 노드 키, 타입별 (시작 키, 끝 키). 양끝 노드가 있는 관계만 (그래프 적재와 같은 규칙)
# ==============================================================
def build_expected() -> tuple[dict[str, set], dict[str, set]]:
    session = create_session(Path(__file__).resolve().parent, sql_log_mode="none")

    try:
        nodes = {label: {row["NODE_KEY"] for row in session.select_list(f"verify_graph.{name}", {})}
                 for label, name in NODE_QUERIES.items()}
        keys = set().union(*nodes.values())
        relationships = {
            kind: {(row["SOURCE_KEY"], row["TARGET_KEY"]) for row in session.select_list(f"verify_graph.{name}", {})
                   if row["SOURCE_KEY"] in keys and row["TARGET_KEY"] in keys}
            for kind, name in RELATIONSHIP_QUERIES.items()}
    finally:
        session.close()
    return nodes, relationships


def read_graph() -> tuple[dict[str, list], dict[str, list]]:
    driver, database = create_driver()
    mappers = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=driver, database=database,
                             cypher_log_mode="none").mappers

    def read(name: str, label: str) -> list:
        query = mappers[f"verify_graph.{name}"].replace("__LABEL__", label).replace("__TYPE__", label)

        with driver.session(database=database, default_access_mode=READ_ACCESS) as session:
            return session.execute_read(lambda tx: [dict(record) for record in tx.run(query)])

    try:
        nodes = {label: [row["KEY"] for row in read("select_node_keys", label)] for label in NODE_QUERIES}
        relationships = {kind: [(row["SOURCE"], row["TARGET"]) for row in read("select_relationship_pairs", kind)]
                         for kind in RELATIONSHIP_QUERIES}
    finally:
        driver.close()
    return nodes, relationships


def verify() -> bool:
    expected_nodes, expected_relationships = build_expected()
    graph_nodes, graph_relationships = read_graph()
    passed = True

    for expected, stored in ((expected_nodes, graph_nodes), (expected_relationships, graph_relationships)):

        for name, wanted in expected.items():
            actual = set(stored[name])
            missing, extra, duplicated = len(wanted - actual), len(actual - wanted), len(stored[name]) - len(actual)
            passed &= not (missing or extra or duplicated)
            print(f"  {name:<24} Oracle {len(wanted):>7,} · Neo4j {len(stored[name]):>7,} · 누락 {missing:,} · "
                  f"초과 {extra:,} · 중복 {duplicated:,}")
    print("결과: 일치" if passed else "결과: 불일치")
    return passed


if __name__ == "__main__":
    raise SystemExit(0 if verify() else 1)
