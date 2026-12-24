"""정정 도구의 계획이 되돌릴 수 있고 쓰기 문장이 현행 스키마에 맞는지 확인한다 (실제 Oracle·Neo4j 읽기 전용).

실행: TRADE_TCA_INTEGRATION=1 TRADE_NEO4J_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_notice_reload.py -q
쓰기 문장은 실행하지 않고 Oracle 은 구문 분석(parse), Neo4j 는 EXPLAIN 만 한다. 다시 적재한 뒤에는 계획이 비어 건너뛴다.
"""

import os                                                                                                         # 통합 시험 환경변수

import pytest                                                                                                     # Fixture·marker

from trade_compliance_assistant.tools.data_pipeline import document_parsers as parsers
from trade_compliance_assistant.tools.data_pipeline import reload_notice_entries as reload
from trade_compliance_assistant.tools.data_pipeline import source_catalog

pytestmark = pytest.mark.skipif(
    os.environ.get("TRADE_TCA_INTEGRATION") != "1" or not source_catalog.NOTICE_FILE.is_file(),
    reason="TRADE_TCA_INTEGRATION=1 이고 원천 PDF 가 있을 때만 실제 Oracle 을 조회")


@pytest.fixture(scope="module")
def planned():
    connection = reload.connect()
    reload.oracledb.defaults.fetch_lobs = False
    cursor = connection.cursor()
    cursor.execute("SET TRANSACTION READ ONLY")
    operations, inputs = reload.oracle_plan(cursor, parsers.parse_notice(source_catalog.NOTICE_FILE))
    connection.rollback()

    if not operations:
        pytest.skip("Oracle 이 이미 현재 파서 결과와 같다")
    yield connection, operations, inputs
    connection.close()


def test_plan_only_touches_known_rows(planned):
    _, operations, inputs = planned

    assert {op["table"] for op in operations} <= set(reload.TABLES)
    assert len({(op["table"], tuple(op["key"].values())) for op in operations}) == len(operations)
    assert not any(op["table"] == "TCA_CLSF_DCSN_ITEM" and op["before"] is not None for op in operations)          # 기존 번호 행은 그대로
    assert len(inputs) == 10


def test_applying_then_reversing_restores_the_rows(planned):
    _, operations, _ = planned

    for table, (keys, source) in reload.TABLES.items():
        rows = {}

        for op in (op for op in operations if op["table"] == table and op["before"] is not None):
            rows[tuple(op["key"][k] for k in keys)] = {**op["key"], **op["before"]}
        original = [rows[identity] for identity in sorted(rows)]
        forward = reload.overlay_of(operations)(source, original)
        back = reload.overlay_of(reload.reverse_oracle(operations))(source, forward)
        strip = lambda items: [{k: v for k, v in row.items() if not k.startswith("VALID_")} for row in items]
        assert strip(back) == original, table


def test_oracle_write_statements_parse_and_values_fit(planned):
    connection, operations, _ = planned
    cursor = connection.cursor()
    cursor.execute("SELECT table_name, column_name, data_type, char_length, data_length FROM all_tab_columns "
                   "WHERE owner = :o", o=reload.SCHEMA)
    columns = {(t, c): (kind, chars, size) for t, c, kind, chars, size in cursor}

    for op in operations + reload.reverse_oracle(operations):
        where = " AND ".join(f"{name} = :{name}" for name in op["key"])

        for name, value in (op["after"] or {}).items():
            kind, chars, _ = columns[(op["table"], name)]
            assert not (isinstance(value, str) and kind == "VARCHAR2" and len(value) > chars
                        and len(value.encode()) > 32767), (op["table"], name)
            assert not (isinstance(value, str) and kind == "VARCHAR2" and chars and len(value) > chars), (op["table"], name)

        if op["after"] is None:
            continue                                                                                              # 삭제 권한은 아래에서 따로 확인
        elif op["before"] is None:
            cursor.parse(reload.insert_statement(op["table"], {**op["key"], **op["after"]}))
        else:
            assignments = ", ".join(f"{name} = :{name}" for name in op["after"])
            cursor.parse(f"UPDATE {reload.SCHEMA}.{op['table']} SET {assignments} WHERE {where}")


def test_missing_delete_privileges_are_reported_before_writing(planned):
    connection, operations, _ = planned
    needed = operations + reload.reverse_oracle(operations)
    missing = reload.missing_delete_privileges(connection.cursor(), needed)

    assert set(missing) <= {op["table"] for op in needed if op["after"] is None}                                  # 권한이 있으면 빈 목록


@pytest.mark.skipif(os.environ.get("TRADE_NEO4J_INTEGRATION") != "1", reason="TRADE_NEO4J_INTEGRATION=1 일 때만")
def test_neo4j_write_statements_compile():
    statements = reload.node_statements()

    with reload.create_neo4j_driver() as driver:
        database = reload.database_name(driver)
        queries = [statements[f"node_{label.lower()}"] for label in reload.NODE_KEYS]
        queries += [statements[f"rel_{name}"] for name in reload.RELATIONSHIPS] + [reload.RENAME]

        for name in reload.RELATIONSHIPS:
            pattern, _ = reload.relation_pattern(name)
            queries.append(f"MATCH {pattern} DELETE r RETURN count(*) AS total")

        for query in queries:
            driver.execute_query("EXPLAIN " + query, database_=database, rows=[], props={}, start="", end="", old="",
                                 batch="", model_version="")
