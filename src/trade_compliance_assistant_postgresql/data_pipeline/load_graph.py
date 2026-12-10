"""PostgreSQL 의 무역 데이터에서 관계만 뽑아 Neo4j 에 적재하고 확인합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant_postgresql.data_pipeline.load_graph                 # 계획 (읽기만)
  uv run python -m trade_compliance_assistant_postgresql.data_pipeline.load_graph --execute --confirm-database <DB 이름>
  uv run python -m trade_compliance_assistant_postgresql.data_pipeline.load_graph --verify        # PostgreSQL 과 대조 (읽기)

--execute 는 Neo4j 에 쓰기를 하므로 승인을 받은 뒤에만 실행합니다.

설계
- 다른 업무와 같은 DB 를 쓰므로 모든 노드에 TC_NODE 라벨, 모든 라벨·관계에 TC_ 접두어를 붙인다. 다른 노드는 건드리지 않는다.
- 노드의 고유 값은 KEY (PostgreSQL 에서 만든 근거 문서 ID 와 같은 모양). 유일성 제약 하나가 인덱스를 겸한다.
- 세율·본문은 옮기지 않는다. 그래프에서 KEY 를 찾고 내용은 PostgreSQL 에서 읽는다.
- 양쪽 노드가 모두 있는 관계만 만든다. 빠진 것은 건수를 보고한다.
- MERGE 만 사용하므로 중간에 끊기면 같은 명령을 다시 실행한다. 삭제는 하지 않는다.
- 적재 후 전체 건수가 AuraDB Free 한도를 넘으면 시작하지 않는다.
- 단계별 상태와 새로 만든 건수를 logs/…/graph_load/ 에 기록한다 (실패한 단계도 남는다).
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from neo4j import READ_ACCESS

from common.database_manager import DatabaseManager
from common.neo4j_db_session import Neo4jDbSession
from common.postgres_db_session import PostgresDbSession
from common.query_log_config import load_project_environment

from ..simple.config import PROJECT_ROOT
from ..simple.trade_repository import database_url
from ..simple_graph.trade_graph_repository import create_driver

NODE_QUERIES = {"TC_HS": "node_hs", "TC_CASE": "node_case", "TC_LEGAL": "node_legal",
                "TC_ORIGIN_RULE": "node_origin_rule", "TC_AGREEMENT": "node_agreement", "TC_COUNTRY": "node_country",
                "TC_MEASURE": "node_measure", "TC_CONTROL": "node_control"}
RELATIONSHIP_QUERIES = {"TC_PARENT_OF": "rel_parent_of", "TC_HAS_CASE": "rel_has_case",
                        "TC_REFERENCES": "rel_references", "TC_HAS_ORIGIN_RULE": "rel_has_origin_rule",
                        "TC_BELONGS_TO": "rel_belongs_to", "TC_HAS_PARTY": "rel_has_party",
                        "TC_MAY_BE_CONTROLLED_AS": "rel_may_be_controlled_as", "TC_IMPOSES": "rel_imposes"}
BATCH_SIZE = 1000                                                   # 트랜잭션 하나에 담는 노드·관계 수
# 예상 용량 계산용 Neo4j 레코드 크기 근사 (바이트): 노드, 관계, 속성 하나, 인덱스 항목 하나
NODE_BYTES, RELATIONSHIP_BYTES, PROPERTY_BYTES, INDEX_BYTES = 15, 34, 41, 64
NODE_LIMIT, RELATIONSHIP_LIMIT = 200_000, 400_000                   # AuraDB Free 한도
LOG_DIR = PROJECT_ROOT / "logs" / "trade_compliance_assistant_postgresql" / "graph_load"


# ==============================================================
# PostgreSQL → 노드·관계
# 반환: (라벨별 노드, 타입별 관계, 타입별 "끝 노드가 없어 제외한 관계 수")
# ==============================================================
def build_graph() -> tuple[dict, dict, dict]:
    session = PostgresDbSession(mapper_root=Path(__file__).resolve().parent, camel_case_keys=False,
                                database_manager=DatabaseManager(read_only=True, db_url=database_url()),
                                sql_log_mode="none")

    try:
        nodes = {label: session.select_list(f"load_graph.{name}", {}) for label, name in NODE_QUERIES.items()}
        keys = {row["key"] for rows in nodes.values() for row in rows}
        relationships, skipped = {}, {}

        for kind, name in RELATIONSHIP_QUERIES.items():
            rows = session.select_list(f"load_graph.{name}", {})
            relationships[kind] = [row for row in rows if row["source"] in keys and row["target"] in keys]
            skipped[kind] = len(rows) - len(relationships[kind])
    finally:
        session.database_manager.close()
    return nodes, relationships, skipped


def estimate_bytes(nodes: dict, relationships: dict) -> int:
    total = 0

    for rows in nodes.values():

        for row in rows:
            text = sum(len(str(value).encode("utf-8")) for value in row.values() if value is not None)
            total += NODE_BYTES + INDEX_BYTES + PROPERTY_BYTES * len(row) + text
    return total + RELATIONSHIP_BYTES * sum(len(rows) for rows in relationships.values())


class GraphDatabaseAccess:
    """적재 대상 Neo4j. 문장은 load_graph.cypher 에서 읽는다."""

    def __init__(self) -> None:
        self.driver, self.database = create_driver()
        self.mappers = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=self.driver,
                                      database=self.database, cypher_log_mode="none").mappers

    def statement(self, name: str, label: str = "") -> str:
        return self.mappers[f"load_graph.{name}"].replace("__LABEL__", label).replace("__TYPE__", label)

    def read(self, name: str, label: str = "") -> list[dict]:
        query = self.statement(name, label)

        with self.driver.session(database=self.database, default_access_mode=READ_ACCESS) as session:
            return session.execute_read(lambda tx: [dict(record) for record in tx.run(query)])

    def write(self, name: str, label: str, rows: list[dict]) -> int:
        """배치마다 트랜잭션 하나. 반환: 새로 만든 노드 + 관계 수."""
        query = self.statement(name, label)
        created = 0

        with self.driver.session(database=self.database) as session:

            for start in range(0, len(rows), BATCH_SIZE):
                batch = rows[start:start + BATCH_SIZE]
                counters = session.execute_write(lambda tx: tx.run(query, {"ROWS": batch}).consume()).counters
                created += counters.nodes_created + counters.relationships_created
        return created

    def create_constraint(self) -> None:

        with self.driver.session(database=self.database) as session:
            session.run(self.statement("create_key_constraint")).consume()
            session.run("CALL db.awaitIndexes(120)").consume()

    def close(self) -> None:
        self.driver.close()


def print_plan(nodes: dict, relationships: dict, skipped: dict, graph: GraphDatabaseAccess) -> bool:
    """반환: 적재 후 전체 건수가 한도 안이면 True."""
    node_total = sum(len(rows) for rows in nodes.values())
    relationship_total = sum(len(rows) for rows in relationships.values())
    current = graph.read("select_database_size")[0]
    print(f"대상 Neo4j 데이터베이스: {graph.database}")
    print(f"현재 노드 {current['NODES']:,} (무역 TC_NODE {current['TRADE_NODES']:,}), 관계 {current['RELATIONSHIPS']:,}")
    print("\n[노드]")

    for label, rows in nodes.items():
        print(f"  {label:<24}{len(rows):>8,}")
    print(f"  {'합계':<22}{node_total:>8,}")
    print("[관계]")

    for kind, rows in relationships.items():
        note = f"   (끝 노드가 없어 제외 {skipped[kind]:,})" if skipped[kind] else ""
        print(f"  {kind:<24}{len(rows):>8,}{note}")
    print(f"  {'합계':<22}{relationship_total:>8,}")
    nodes_after = current["NODES"] + node_total - current["TRADE_NODES"]
    relationships_after = current["RELATIONSHIPS"] + relationship_total - current["TRADE_RELATIONSHIPS"]
    print(f"\n적재 후 전체: 노드 {nodes_after:,} / 한도 {NODE_LIMIT:,}, "
          f"관계 {relationships_after:,} / 한도 {RELATIONSHIP_LIMIT:,}")
    print(f"예상 추가 저장 용량: 약 {estimate_bytes(nodes, relationships) / 1_048_576:.0f} MiB (레코드 크기 근사)")
    batches = sum((len(rows) + BATCH_SIZE - 1) // BATCH_SIZE for rows in [*nodes.values(), *relationships.values()])
    print(f"쓰기 트랜잭션 {batches}개 ({BATCH_SIZE:,}건 단위), 유일성 제약 TC_NODE_KEY 1개")
    return nodes_after <= NODE_LIMIT and relationships_after <= RELATIONSHIP_LIMIT


def load(nodes: dict, relationships: dict, graph: GraphDatabaseAccess) -> int:
    """반환: 새로 만든 노드 + 관계 수 (다시 실행하면 0)."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOG_DIR / f"{datetime.now():%Y%m%d_%H%M%S_%f}.jsonl"

    def record(**entry) -> None:

        with log_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), **entry}) + "\n")

    steps = [("merge_nodes", label, rows) for label, rows in nodes.items()]
    steps += [("merge_relationships", kind, rows) for kind, rows in relationships.items()]
    total = 0
    record(step="start", database=graph.database)

    try:
        current = "constraint"
        graph.create_constraint()                                   # MERGE 가 인덱스를 쓰도록 먼저 만든다
        record(step=current, status="ok")

        for statement, current, rows in steps:                      # 노드를 모두 만든 뒤 관계
            created = graph.write(statement, current, rows)
            total += created
            record(step=current, status="ok", rows=len(rows), created=created)
            print(f"{current:<24} 대상 {len(rows):>7,} · 신규 {created:>7,}")
    except Exception as error:
        record(step=current, status="failed", error=type(error).__name__, created_before_failure=total)
        print(f"{current} 에서 실패했습니다. 같은 명령을 다시 실행하면 이어서 적재합니다. 기록: {log_path}")
        raise
    record(step="done", created=total)
    print(f"신규 생성 합계 {total:,} · 기록: {log_path}")
    return total


# ==============================================================
# 적재 결과 확인: PostgreSQL 에서 만든 KEY·관계 쌍과 Neo4j 의 것이 같은 집합인지, Neo4j 에 중복이 없는지 비교
# ==============================================================
def verify(nodes: dict, relationships: dict, graph: GraphDatabaseAccess) -> bool:
    passed = True

    def report(name: str, expected: set, stored: list) -> None:
        nonlocal passed
        actual = set(stored)
        missing, extra, duplicated = len(expected - actual), len(actual - expected), len(stored) - len(actual)
        passed &= not (missing or extra or duplicated)
        print(f"  {name:<24} PostgreSQL {len(expected):>7,} · Neo4j {len(stored):>7,} · 누락 {missing:,} · 초과 {extra:,} "
              f"· 중복 {duplicated:,}")

    for label, rows in nodes.items():
        report(label, {row["key"] for row in rows}, [row["KEY"] for row in graph.read("select_node_keys", label)])

    for kind, rows in relationships.items():
        report(kind, {(row["source"], row["target"]) for row in rows},
               [(row["SOURCE"], row["TARGET"]) for row in graph.read("select_relationship_pairs", kind)])
    print("결과: 일치" if passed else "결과: 불일치")
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 그래프 적재 (기본: 계획만)")
    parser.add_argument("--execute", action="store_true", help="Neo4j 에 적재 (쓰기, 승인 필요)")
    parser.add_argument("--confirm-database", help="--execute 때 대상 데이터베이스 이름을 그대로 입력")
    parser.add_argument("--verify", action="store_true", help="적재 결과를 PostgreSQL 과 대조")
    args = parser.parse_args()
    load_project_environment()
    nodes, relationships, skipped = build_graph()
    graph = GraphDatabaseAccess()

    try:

        if args.verify:
            raise SystemExit(0 if verify(nodes, relationships, graph) else 1)
        fits = print_plan(nodes, relationships, skipped, graph)

        if not args.execute:
            print("\n계획만 출력했습니다. Neo4j 에 아무것도 쓰지 않았습니다.")
            return

        if not fits:
            raise SystemExit("적재 후 건수가 한도를 넘어 중단합니다.")

        if args.confirm_database != graph.database:
            raise SystemExit("--confirm-database 에 위의 대상 데이터베이스 이름을 정확히 입력하세요.")
        load(nodes, relationships, graph)
        verify(nodes, relationships, graph)
    finally:
        graph.close()


if __name__ == "__main__":
    main()
