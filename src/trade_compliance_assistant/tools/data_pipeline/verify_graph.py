"""Oracle 의 무역 데이터와 공유 Neo4j 그래프(TC_)가 같은 키·관계를 가지는지 확인합니다 (둘 다 읽기만).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.verify_graph

그래프는 PostgreSQL 판의 적재 도구가 한 번 만들고 두 구현이 함께 씁니다. 여기에는 쓰기 기능이 없습니다.
"""

from pathlib import Path                                                                                               # Mapper 경로 계산에 현재 파일의 부모 디렉터리 사용

from neo4j import READ_ACCESS                                                                                          # Neo4j 세션을 읽기 모드로 강제

from common.neo4j_db_session import Neo4jDbSession                                                                     # Cypher Mapper 로딩 및 Neo4j 세션 관리

from ...simple_project.repository.trade_repository import create_session
from ...simple_graph.repository.trade_graph_repository import create_driver

# Neo4j 읽기 모드와 공유 세션을 사용하고, 기존 패키지의 연결 설정을 이용해 그래프를 읽는다.
# SQL·Cypher 본문은 이 폴더의 Mapper에 두며 문장 ID로 호출한다.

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
    session = create_session(Path(__file__).resolve().parent, sql_log_mode="none")                                     # 로컬 SQL Mapper가 있는 위치를 지정해 Oracle Repository 세션 구성

    try:
        nodes = {label: {row["NODE_KEY"] for row in session.select_list(f"verify_graph.{name}", {})}
                 for label, name in NODE_QUERIES.items()}                                                              # 라벨별 Oracle 기대 노드 키를 집합으로 읽음
        keys = set().union(*nodes.values())                                                                            # 관계 양끝이 Oracle에 존재하는지 검사할 전체 노드 키 집합
        relationships = {
            kind: {(row["SOURCE_KEY"], row["TARGET_KEY"]) for row in session.select_list(f"verify_graph.{name}", {})
                   if row["SOURCE_KEY"] in keys and row["TARGET_KEY"] in keys}
            for kind, name in RELATIONSHIP_QUERIES.items()}                                                            # 양쪽 키가 모두 존재하는 관계만 기대 관계 집합에 포함
    finally:
        session.close()                                                                                                # Oracle 조회 성공·실패와 관계없이 세션 자원 해제
    return nodes, relationships                                                                                        # 라벨별 노드 키 및 관계 타입별 끝점 키 쌍 반환


# ==============================================================
# Neo4j의 구형 TC_ 라벨 노드와 관계를 읽어 키 목록 구성
# ==============================================================
def read_graph() -> tuple[dict[str, list], dict[str, list]]:
    driver, database = create_driver()                                                                                 # 기존 graph 프로젝트의 연결 설정으로 Driver와 대상 DB 이름을 얻음
    mappers = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=driver, database=database,
                             cypher_log_mode="none").mappers                                                           # 로컬 Cypher 파일을 로드하되 이 도구가 직접 읽기 쿼리로 실행

    def read(name: str, label: str) -> list:
        query = mappers[f"verify_graph.{name}"].replace("__LABEL__", label).replace("__TYPE__", label)                 # 제한된 고정 라벨·관계 이름만 Mapper 자리표시자에 대입

        with driver.session(database=database, default_access_mode=READ_ACCESS) as session:                            # 읽기 전용 세션을 사용해 그래프 상태 변경 방지
            return session.execute_read(lambda tx: [dict(record) for record in tx.run(query)])                         # 트랜잭션에서 조회 결과를 일반 dict 목록으로 변환

    try:
        nodes = {label: [row["KEY"] for row in read("select_node_keys", label)] for label in NODE_QUERIES}             # TC_ 라벨별 그래프 노드 키 목록
        relationships = {kind: [(row["SOURCE"], row["TARGET"]) for row in read("select_relationship_pairs", kind)]
                         for kind in RELATIONSHIP_QUERIES}                                                             # 관계 유형별 시작·끝 키 쌍을 그래프에서 읽음
    finally:
        driver.close()                                                                                                 # Neo4j 조회가 실패해도 드라이버 연결 자원 해제
    return nodes, relationships                                                                                        # 대조기에 넘길 실제 노드 및 관계 키 반환


# ==============================================================
# Oracle 기대 키와 Neo4j 실제 키·관계를 비교
# ==============================================================
def verify() -> bool:
    """Oracle에서 다시 계산한 구형 TC_ 키·관계와 Neo4j 현재 상태를 읽어 대조한다.

    양쪽 DB에서 조회만 수행하고 누락·초과 및 총계가 일치하는지 반환한다. 이 도구는 과거
    PostgreSQL 적재 체계의 TC_ 모델을 대상으로 하므로 TCA_ 그래프 검증과 혼동하지 않는다.
    """
    expected_nodes, expected_relationships = build_expected()                                                          # Oracle SQL에서 계산한 기대 상태
    graph_nodes, graph_relationships = read_graph()                                                                    # Neo4j 읽기 전용 조회로 얻은 실제 상태
    passed = True                                                                                                      # 모든 라벨·관계 비교가 일치하는지 누적 판정

    for expected, stored in ((expected_nodes, graph_nodes), (expected_relationships, graph_relationships)):            # 노드 집합과 관계 집합을 같은 비교 절차로 처리

        for name, wanted in expected.items():                                                                          # 각 라벨 또는 관계 종류에 대한 실제·기대 항목 비교
            actual = set(stored[name])                                                                                 # 집합 차이 계산에 사용할 실제 값 고유 집합
            missing, extra, duplicated = len(wanted - actual), len(actual - wanted), len(stored[name]) - len(actual)   # 누락·초과·중복 수 산출
            passed &= not (missing or extra or duplicated)                                                             # 하나라도 불일치하면 전체 결과를 실패로 유지
            print(f"  {name:<24} Oracle {len(wanted):>7,} · Neo4j {len(stored[name]):>7,} · 누락 {missing:,} · "
                  f"초과 {extra:,} · 중복 {duplicated:,}")
    print("결과: 일치" if passed else "결과: 불일치")
    return passed                                                                                                      # 호출자가 CLI 종료 코드를 결정할 수 있도록 종합 결과 반환


if __name__ == "__main__":
    raise SystemExit(0 if verify() else 1)                                                                             # 대조 성공은 종료 코드 0, 불일치는 1로 프로세스 결과에 반영
