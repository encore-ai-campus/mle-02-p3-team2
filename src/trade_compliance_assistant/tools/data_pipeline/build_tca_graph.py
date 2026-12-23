"""Oracle 업무 데이터를 Neo4j TCA_ 노드·관계로 변환하고 적재 계획을 점검한다 (기본 dry-run, 쓰기 없음).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_tca_graph
      -> dry-run (기본): Oracle 을 읽기 전용으로 읽어 변환하고, 노드·관계 예상 건수, 예상 저장 용량, Steam 격리 상태,
         정합성 검증(X1~X12)을 출력한다. Neo4j 는 조회만 한다
  ... build_tca_graph --write-cypher
      -> 이 파일의 문장 정의로 build_tca_graph.cypher 를 다시 쓴다 (Neo4j·Oracle 접속 없음)
  ... build_tca_graph --execute --confirm-database <Neo4j 데이터베이스 이름>
      -> 사전 점검(검증 통과, 옛 TCA_ 그래프 없음, Steam 영향 없음)을 통과한 경우에만 배치로 MERGE 한다.  [아직 승인되지 않음]

관세율 상세·구성 요소만 세번별 JSON(M3) 속성이고 나머지 업무 데이터는 노드와 관계다.
Oracle 은 읽기 전용 트랜잭션만 쓰며, TCA_ 가 아닌 노드·관계는 읽기만 하고 만들지도 바꾸지도 지우지도 않는다.
설계: local_docs/design/TRADE_GRAPHRAG_REDESIGN_20261218.md 3~4절·14절
"""

import argparse                                                                                              # 실행 모드와 확인 값 인자 해석
import datetime                                                                                              # 적재 배치 식별자 생성과 시각 값 변환
import json                                                                                                  # 속성 바이트 계산과 결과 저장
import math                                                                                                  # 저장 용량 추정의 올림 계산
import re                                                                                                    # 종전공문 번호 형식 확인
from collections import Counter                                                                              # 관계 이름별 건수 집계
from pathlib import Path                                                                                     # Cypher Mapper 파일 경로

import oracledb                                                                                              # CLOB 을 문자열로 읽는 출력 형식 핸들러

from common.neo4j_connection import create_neo4j_driver                                   # 공통 Neo4j 접속 설정으로 Driver 생성
from common.neo4j_db_session import Neo4jDbSession                                        # Cypher Mapper 조회·실행

from ...simple.service.trade_search_service import cited_rules                                               # 결정 원문이 인용한 통칙·주를 찾는 규칙
from .build_tca_tariff_graph import build_nodes as build_tariff_nodes                                        # 관세율 세번별 JSON(M3) 변환
from .build_tca_tariff_graph import fetch_rows, load_mapper                                                  # SQL Mapper 읽기와 조회
from .build_tca_tariff_graph import open_cursor as open_tariff_cursor                                        # 숫자를 문자열로 읽는 읽기 전용 커서
from .oracle_connection import connect                                                                       # ADMIN 차단이 적용된 공통 Oracle 연결
from .tca_graph_relations import CODE_COLUMNS                                                                # 공통코드 컬럼 표

HERE = Path(__file__).parent                                                                                 # SQL·Cypher Mapper 파일이 있는 폴더
NAMESPACE = "build_tca_graph"                                                                                # Cypher Mapper 이름 (파일 이름과 같음)
MODEL_VERSION = "m3_20261218"                                                                                # 이 모델로 만든 노드 표지 (옛 TCA_ 그래프와 구분)
BATCH_SIZE = 1000                                                                                            # 적재 트랜잭션 하나의 행 수
CHUNK_BATCH_SIZE = 100                                                                                       # 임베딩 노드는 행이 커서 작게 나눈다
AUDIT_PREFIXES = ("CREATE_", "UPDATE_")                                                                      # 그래프에 싣지 않는 감사 컬럼 접두사
DROP_COLUMNS = {"STORAGE_URI"}                                                                               # 로컬 파일 경로라 싣지 않는 컬럼 (Oracle 에 보존)
FREE_LIMITS = {"nodes": 200_000, "relationships": 400_000}                                                   # AuraDB Free 한도 가정 (콘솔 확인 필요)
PRIOR_REF = re.compile(r"^[가-힣]+\d*[가-힣]*\d*-\d+$")                                                          # 종전공문 번호 조각의 보수적 형식

# 노드 라벨 -> 식별키 속성
NODE_KEYS = {
    "TCA_SOURCE": "data_source_id", "TCA_ARTIFACT": "source_artifact_id", "TCA_USAGE": "usage_key",
    "TCA_TERRITORY": "territory_key", "TCA_COUNTRY": "country_cd", "TCA_HS_EDITION": "edition_ref",
    "TCA_HS_CODE": "hs_code_key", "TCA_HS6": "hs6_code", "TCA_DECISION": "decision_id", "TCA_DECISION_ITEM": "item_key",
    "TCA_DOC": "doc_id", "TCA_PAGE": "page_key", "TCA_LOC": "location_key", "TCA_CHUNK": "chunk_id",
    "TCA_PRIOR_REF": "ref_key", "TCA_TARIFF_SET": "tariff_set_key", "TCA_TARIFF_CODE": "tariff_code_key",
}
# 관계 이름 -> (관계 타입, 시작 라벨, 끝 라벨, 같은 양끝 사이를 구분하는 관계 속성 또는 None)
RELATIONSHIPS = {
    "artifact_from_source": ("TCA_FROM_SOURCE", "TCA_ARTIFACT", "TCA_SOURCE", None),
    "doc_from_source": ("TCA_FROM_SOURCE", "TCA_DOC", "TCA_SOURCE", None),
    "decision_from_source": ("TCA_FROM_SOURCE", "TCA_DECISION", "TCA_SOURCE", None),
    "has_usage": ("TCA_HAS_USAGE", "TCA_ARTIFACT", "TCA_USAGE", None),
    "contained_in": ("TCA_CONTAINED_IN", "TCA_ARTIFACT", "TCA_ARTIFACT", None),
    "has_country": ("TCA_HAS_COUNTRY", "TCA_TERRITORY", "TCA_COUNTRY", "rel_seq"),
    "edition_of": ("TCA_EDITION_OF", "TCA_HS_EDITION", "TCA_TERRITORY", None),
    "in_edition": ("TCA_IN_EDITION", "TCA_HS_CODE", "TCA_HS_EDITION", None),
    "parent_of": ("TCA_PARENT_OF", "TCA_HS_CODE", "TCA_HS_CODE", None),
    "hs_from_artifact": ("TCA_FROM_ARTIFACT", "TCA_HS_CODE", "TCA_ARTIFACT", None),
    "doc_from_artifact": ("TCA_FROM_ARTIFACT", "TCA_DOC", "TCA_ARTIFACT", None),
    "loc_from_artifact": ("TCA_FROM_ARTIFACT", "TCA_LOC", "TCA_ARTIFACT", None),
    "tariff_from_artifact": ("TCA_FROM_ARTIFACT", "TCA_TARIFF_SET", "TCA_ARTIFACT", None),
    "hs_code_in_hs6": ("TCA_IN_HS6", "TCA_HS_CODE", "TCA_HS6", None),
    "item_in_hs6": ("TCA_IN_HS6", "TCA_DECISION_ITEM", "TCA_HS6", None),
    "tariff_in_hs6": ("TCA_IN_HS6", "TCA_TARIFF_CODE", "TCA_HS6", None),
    "in_tariff_set": ("TCA_IN_TARIFF_SET", "TCA_TARIFF_CODE", "TCA_TARIFF_SET", None),
    "rate_for": ("TCA_RATE_FOR", "TCA_TARIFF_CODE", "TCA_HS_CODE", None),
    "import_into": ("TCA_IMPORT_INTO", "TCA_TARIFF_SET", "TCA_TERRITORY", None),
    "has_item": ("TCA_HAS_ITEM", "TCA_DECISION", "TCA_DECISION_ITEM", None),
    "decided_as": ("TCA_DECIDED_AS", "TCA_DECISION_ITEM", "TCA_HS_CODE", None),
    "previously_as": ("TCA_PREVIOUSLY_AS", "TCA_DECISION_ITEM", "TCA_HS_CODE", None),
    "decided_in": ("TCA_DECIDED_IN", "TCA_DECISION", "TCA_TERRITORY", None),
    "evidenced_by": ("TCA_EVIDENCED_BY", "TCA_DECISION", "TCA_LOC", "evd_no"),
    "replaced_by": ("TCA_REPLACED_BY", "TCA_DECISION", "TCA_DECISION", None),
    "cites_rule": ("TCA_CITES_RULE", "TCA_DECISION", "TCA_LOC", None),
    "cites_prior": ("TCA_CITES_PRIOR", "TCA_DECISION", "TCA_PRIOR_REF", None),
    "loc_of_doc": ("TCA_OF_DOC", "TCA_LOC", "TCA_DOC", None),
    "page_of_doc": ("TCA_OF_DOC", "TCA_PAGE", "TCA_DOC", None),
    "chunk_of_doc": ("TCA_OF_DOC", "TCA_CHUNK", "TCA_DOC", None),
    "loc_on_page": ("TCA_ON_PAGE", "TCA_LOC", "TCA_PAGE", None),
    "chunk_on_page": ("TCA_ON_PAGE", "TCA_CHUNK", "TCA_PAGE", None),
    "part_of": ("TCA_PART_OF", "TCA_LOC", "TCA_LOC", None),
    "chunk_starts_at": ("TCA_CHUNK_STARTS_AT", "TCA_CHUNK", "TCA_LOC", None),
    "chunk_ends_at": ("TCA_CHUNK_ENDS_AT", "TCA_CHUNK", "TCA_LOC", None),
}


# ==============================================================
# Cypher 문장 정의: 이 정의로 build_tca_graph.cypher 가 만들어진다 (파일과 다르면 dry-run 이 알린다)
# ==============================================================
def expected_cypher() -> str:
    lines = ["// Oracle -> Neo4j TCA_ 그래프 적재·점검 Cypher (호출 ID: build_tca_graph.<name>)",
             "// 이 파일은 build_tca_graph.py 의 expected_cypher() 가 만든다. 직접 고치지 말고 --write-cypher 로 다시 쓴다.",
             "// TCA_ 라벨·관계만 만든다. 삭제 문장은 없다. 모두 MERGE 라 다시 실행해도 늘지 않는다.", ""]

    for label, key in NODE_KEYS.items():                                                                     # 라벨마다 키 제약 문장
        lines += [f"// name: constraint_{label.lower()}",
                  f"CREATE CONSTRAINT {label}_KEY IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS NODE KEY", ""]
    lines += ["// name: index_decision_entry",
              "CREATE INDEX TCA_DECISION_NOTICE_ENTRY IF NOT EXISTS FOR (n:TCA_DECISION) ON (n.notice_entry_no)", "",
              "// name: index_hs_code", "CREATE INDEX TCA_HS_CODE_CODE IF NOT EXISTS FOR (n:TCA_HS_CODE) ON (n.hs_code)", "",
              "// name: index_tariff_code", "CREATE INDEX TCA_TARIFF_CODE_CODE IF NOT EXISTS FOR (n:TCA_TARIFF_CODE) ON (n.hs_cd)", "",
              "// name: index_usage_latest", "CREATE INDEX TCA_USAGE_LATEST IF NOT EXISTS FOR (n:TCA_USAGE) ON (n.is_latest)", "",
              "// name: index_chunk_vector",
              "CREATE VECTOR INDEX TCA_CHUNK_EMBEDDING IF NOT EXISTS FOR (n:TCA_CHUNK) ON n.embedding",
              "OPTIONS {indexConfig: {`vector.dimensions`: 1536, `vector.similarity_function`: 'cosine'}}", ""]

    for label, key in NODE_KEYS.items():                                                                     # 라벨마다 노드 MERGE 문장
        lines += [f"// name: node_{label.lower()}", "UNWIND $rows AS row", f"MERGE (n:{label} {{{key}: row.{key}}})",
                  "SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)", ""]
    lines += ["// name: label_tca_rule", "UNWIND $rows AS row", "MATCH (n:TCA_LOC {location_key: row.key})", "SET n:TCA_RULE", ""]

    for name, (type_, start, end, discriminator) in RELATIONSHIPS.items():                                   # 관계마다 MERGE 문장
        pattern = f"[r:{type_} {{{discriminator}: row.props.{discriminator}}}]" if discriminator else f"[r:{type_}]"
        lines += [f"// name: rel_{name}", "UNWIND $rows AS row", f"MATCH (a:{start} {{{NODE_KEYS[start]}: row.start}})",
                  f"MATCH (b:{end} {{{NODE_KEYS[end]}: row.end}})", f"MERGE (a)-{pattern}->(b)",
                  "SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)", ""]
    lines += ["// name: snapshot_rule_keys", "MATCH (n:TCA_RULE) WHERE n.model_version = $model_version RETURN n.location_key AS key", ""]

    for label in NODE_KEYS:                                                                                  # 적재 후 읽기 대조: 라벨마다 현재 모델 노드 속성 전체
        lines += [f"// name: snapshot_node_{label.lower()}",
                  f"MATCH (n:{label}) WHERE n.model_version = $model_version RETURN properties(n) AS props", ""]

    for name, (type_, start, end, _) in RELATIONSHIPS.items():                                               # 관계마다 양끝 키와 관계 속성 전체
        lines += [f"// name: snapshot_rel_{name}", f"MATCH (a:{start})-[r:{type_}]->(b:{end})",
                  "WHERE a.model_version = $model_version AND b.model_version = $model_version",
                  f"RETURN a.{NODE_KEYS[start]} AS start, b.{NODE_KEYS[end]} AS end, properties(r) AS props", ""]
    lines += ["// name: live_totals",
              "// 수입 요건(load_customs_confirm_graph)의 라벨·관계는 이 모델이 아니라서 총 건수에서 뺀다",
              "MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'TCA_') AND NOT n:TCA_CSTM_CFRM WITH count(n) AS nodes",
              "OPTIONAL MATCH (a)-[r]->(b) WHERE (any(l IN labels(a) WHERE l STARTS WITH 'TCA_') OR any(l IN labels(b) WHERE l STARTS WITH 'TCA_'))"
              " AND type(r) <> 'TCA_REQUIRES_CONFIRM'",
              "RETURN nodes, count(r) AS relationships", "",
              "// name: live_indexes", "SHOW INDEXES YIELD name, type, state, populationPercent RETURN name, type, state, populationPercent", "",
              "// name: live_constraints", "SHOW CONSTRAINTS YIELD name RETURN name", "",
              "// name: steam_nodes",
              "MATCH (n) WHERE NOT any(l IN labels(n) WHERE l STARTS WITH 'TCA_')",
              "RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props", "",
              "// name: steam_relationships",
              "MATCH (a)-[r]->(b) WHERE NOT any(l IN labels(a) WHERE l STARTS WITH 'TCA_') AND NOT any(l IN labels(b) WHERE l STARTS WITH 'TCA_')",
              "RETURN elementId(r) AS id, type(r) AS type, elementId(a) AS start, elementId(b) AS end, properties(r) AS props", "",
              "// name: database_totals", "MATCH (n) WITH count(n) AS nodes OPTIONAL MATCH ()-[r]->() RETURN nodes, count(r) AS relationships", "",
              "// name: non_tca_totals",
              "MATCH (n) WHERE NOT any(l IN labels(n) WHERE l STARTS WITH 'TCA_') WITH count(n) AS nodes",
              "OPTIONAL MATCH (a)-[r]->(b) WHERE NOT any(l IN labels(a) WHERE l STARTS WITH 'TCA_')"
              " AND NOT any(l IN labels(b) WHERE l STARTS WITH 'TCA_')",
              "RETURN nodes, count(r) AS relationships", "",
              "// name: steam_totals",
              "MATCH (n:SG_NODE) WITH count(n) AS nodes",
              "OPTIONAL MATCH (:SG_NODE)-[r]->(:SG_NODE)",
              "RETURN nodes, count(r) AS relationships", "",
              "// name: tca_totals",
              "MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'TCA_')",
              "RETURN count(n) AS nodes, count(CASE WHEN n.model_version = $model_version THEN 1 END) AS current_model_nodes,",
              "       count(CASE WHEN NOT 'TCA_NODE' IN labels(n) THEN 1 END) AS foreign_nodes", "",
              "// name: crossing",
              "MATCH (a)-[r]-(b) WHERE any(l IN labels(a) WHERE l STARTS WITH 'TCA_') <> any(l IN labels(b) WHERE l STARTS WITH 'TCA_')",
              "RETURN count(r) AS total", "",
              "// name: schema_names", "SHOW CONSTRAINTS YIELD name, labelsOrTypes RETURN name, labelsOrTypes", ""]
    return "\n".join(lines)


# ==============================================================
# 읽기 전용 Oracle 커서: 정수는 정수로, CLOB 은 문자열로 읽는다
# ==============================================================
def open_cursor() -> oracledb.Cursor:
    connection = connect()                                                                                   # ACADEMY_USER 연결 (ADMIN 은 거절)

    def clob_as_text(cursor, metadata):
        if metadata.type_code is oracledb.DB_TYPE_CLOB:
            return cursor.var(oracledb.DB_TYPE_LONG, arraysize=cursor.arraysize)                             # CLOB 전문을 문자열로 받음
    connection.outputtypehandler = clob_as_text                                                              # 이 연결의 모든 조회에 적용
    cursor = connection.cursor()                                                                             # 조회 커서
    cursor.arraysize = 2000                                                                                  # 한 번에 가져올 행 수
    cursor.execute("SET TRANSACTION READ ONLY")                                                              # 이후 쓰기 문장은 Oracle 이 거절
    return cursor


# ==============================================================
# 행 사전 -> 그래프 속성: 감사 컬럼·제외 컬럼과 NULL 을 버리고 이름을 소문자로, 값은 그래프 속성 형식으로
# ==============================================================
def properties(row: dict, drop: tuple = ()) -> dict:
    result = {}                                                                                              # 소문자 속성 이름 -> 값

    for name, value in row.items():

        if value is None or name.startswith(AUDIT_PREFIXES) or name in DROP_COLUMNS or name in drop:
            continue

        if isinstance(value, datetime.datetime):
            value = value.isoformat()                                                                        # 시각은 ISO 문자열로 보관
        elif hasattr(value, "typecode"):
            value = [float(item) for item in value]                                                          # 임베딩(array('f'))은 실수 목록으로
        result[name.lower()] = value
    return result                                                                                            # 값이 있는 업무 컬럼만


# ==============================================================
# 공통코드 이름 속성: 원본 테이블의 코드 컬럼마다 '<컬럼>_name' 을 붙인다
# ==============================================================
def add_code_names(table: str, props: dict, names: dict) -> dict:

    for code_table, column, group in CODE_COLUMNS.values():

        if code_table == table and column.lower() in props:
            props[f"{column.lower()}_name"] = names.get((group, props[column.lower()]))                      # 이름이 없으면 None (검증이 잡음)
    return {key: value for key, value in props.items() if value is not None}


# ==============================================================
# 현재 정책이 그래프 적재를 허용하는 (원천 파일, 데이터 종류) 집합
# ==============================================================
def allowed_pairs(usage_rows: list[dict], terms_rows: list[dict], artifacts: list[dict]) -> set[tuple]:
    source_of = {row["SOURCE_ARTIFACT_ID"]: row["DATA_SOURCE_ID"] for row in artifacts}                      # 원천 파일 -> 출처
    latest_terms = {row["DATA_SOURCE_ID"]: row for row in terms_rows}                                        # 출처 -> 최신 약관 (정렬되어 마지막이 최신)
    latest_usage = {(row["SOURCE_ARTIFACT_ID"], row["DATA_KIND_CD"]): row for row in usage_rows}             # (원천 파일, 종류) -> 최신 이용 판정
    allowed = set()                                                                                          # 허용 (원천 파일, 종류)

    for (artifact, kind), row in latest_usage.items():
        graph_ok = latest_terms.get(source_of.get(artifact), {}).get("GRAPH_ALLOWED") == 1                   # 약관이 그래프 사용을 허용하는가
        usable = row["DATA_USAGE_CD"] == "USE" or (row["DATA_USAGE_CD"] == "CONDITIONAL"
                                                    and kind in ("RULE_DOC", "HS_CODE", "TARIFF_RATE"))      # 사용 판정

        if graph_ok and usable and row["LOAD_STATE_CD"] == "VERIFIED":
            allowed.add((artifact, kind))
    return allowed                                                                                           # 정책 허용 집합


# ==============================================================
# Oracle 읽기 -> 노드 속성 목록과 관계 행 목록
# ==============================================================
def build_graph(cursor: oracledb.Cursor) -> dict:
    """Oracle 의 업무 데이터를 라벨별 노드 속성과 관계별 (시작 키, 끝 키, 속성) 행으로 바꾼다.

    관세율은 build_tca_tariff_graph 의 세번별 JSON 노드(M3)를 쓰고, 나머지는 노드·관계로 만든다.
    메모리에서만 처리하며 Neo4j 쓰기는 load() 에서만 한다.
    """
    sql = load_mapper("build_tca_graph.sql")                                                                 # 변환용 SQL 문장 사전
    get = lambda name: fetch_rows(cursor, sql[name])                                                         # Mapper ID 로 전체 행 조회
    sources, terms, artifacts, usages = get("source"), get("terms"), get("artifact"), get("usage")           # 출처·약관·원천 파일·이용 판정
    names = {(row["CMN_CD_GRP_ID"], row["CMN_CD"]): row["CMN_CD_NM"] for row in get("common_code")}          # (그룹, 코드) -> 공통코드 이름
    allowed = allowed_pairs(usages, terms, artifacts)                                                        # 정책 허용 (원천 파일, 종류)
    nodes = {label: [] for label in NODE_KEYS}                                                               # 라벨 -> 노드 속성 목록
    rels = {name: [] for name in RELATIONSHIPS}                                                              # 관계 이름 -> 행 목록

    def node(label: str, table: str, row: dict, key: str, extra: dict | None = None, drop: tuple = ()) -> dict:
        props = add_code_names(table, properties(row, drop), names)                                          # 업무 컬럼 + 코드명 속성
        props[NODE_KEYS[label]] = key                                                                        # 식별키 속성
        props.update(extra or {})                                                                            # 파생 속성
        nodes[label].append(props)
        return props

    def rel(name: str, start, end, **props) -> None:
        rels[name].append({"start": start, "end": end, "props": props})                                      # 관계 행 (양끝 키와 관계 속성)

    # ---------- 1. 출처·원천 파일·이용 정책 (모든 행: 정책 판정 자체가 데이터다) ----------
    latest_terms = {row["DATA_SOURCE_ID"]: row for row in terms}                                             # 출처 -> 최신 약관 행

    for row in sources:
        merged = {**row, **{key: value for key, value in latest_terms[row["DATA_SOURCE_ID"]].items() if key != "DATA_SOURCE_ID"}}
        node("TCA_SOURCE", "SOURCE_TERMS", merged, row["DATA_SOURCE_ID"])                                    # 출처 + 최신 이용 조건 (L26·L27 흡수)

    for row in artifacts:
        node("TCA_ARTIFACT", "SOURCE_ARTIFACT", row, row["SOURCE_ARTIFACT_ID"])
        rel("artifact_from_source", row["SOURCE_ARTIFACT_ID"], row["DATA_SOURCE_ID"])

        if row["CONTAINER_SOURCE_ARTIFACT_ID"]:
            rel("contained_in", row["SOURCE_ARTIFACT_ID"], row["CONTAINER_SOURCE_ARTIFACT_ID"])
    newest = {(row["SOURCE_ARTIFACT_ID"], row["DATA_KIND_CD"]): row["USAGE_NO"] for row in usages}           # (원천 파일, 종류) -> 최신 이용 번호

    for row in usages:
        key = f"{row['SOURCE_ARTIFACT_ID']}:{row['DATA_KIND_CD']}:{row['USAGE_NO']}"                         # 이용 판정 식별키
        node("TCA_USAGE", "DATA_USAGE", row, key,
             {"is_latest": row["USAGE_NO"] == newest[(row["SOURCE_ARTIFACT_ID"], row["DATA_KIND_CD"])]})
        rel("has_usage", row["SOURCE_ARTIFACT_ID"], key)

    # ---------- 2. 영역·국가 ----------
    for row in get("territory"):
        node("TCA_TERRITORY", "TERRITORY", row, f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}")

    for row in get("country"):
        node("TCA_COUNTRY", "COUNTRY", row, row["COUNTRY_CD"])

    for row in get("territory_country"):
        rel("has_country", f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}", row["COUNTRY_CD"],
            **properties(row, ("TERRITORY_KIND_CD", "TERRITORY_ID", "COUNTRY_CD")))                          # 유효기간·범위 메모·rel_seq 를 관계 속성으로

    # ---------- 3. HS 판본·코드 (정책이 허용한 원천의 코드만) ----------
    editions = {}                                                                                            # 판본 복합 키 -> 판본 행

    for row in get("hs_edition"):
        ref = f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}:{row['HS_EDITION_ID']}"                     # 판본 식별키
        editions[(row["TERRITORY_KIND_CD"], row["TERRITORY_ID"], row["HS_EDITION_ID"])] = row
        node("TCA_HS_EDITION", "HS_EDITION", row, ref)
        rel("edition_of", ref, f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}")
    evidence = {}                                                                                            # HS 코드 복합 PK -> 원천 증빙 행 목록

    for row in get("hs_code_evd"):
        evidence.setdefault((row["TERRITORY_KIND_CD"], row["TERRITORY_ID"], row["HS_EDITION_ID"], row["HS_CD"]), []).append(row)
    hs_keys = set()                                                                                          # 적재한 HS 코드 노드 키
    hs_drop = ("TERRITORY_KIND_CD", "TERRITORY_ID", "HS_EDITION_ID", "HS_CD", "PARENT_HS_CD")                # 키 속성으로 따로 만드는 컬럼

    for row in get("hs_code"):
        code_id = (row["TERRITORY_KIND_CD"], row["TERRITORY_ID"], row["HS_EDITION_ID"], row["HS_CD"])        # 복합 PK
        evd = evidence.get(code_id, [])                                                                      # 원천 증빙 (코드당 1건이 정상)

        if len(evd) != 1 or (evd[0]["SOURCE_ARTIFACT_ID"], "HS_CODE") not in allowed:
            continue                                                                                         # 증빙이 없거나 정책이 허용하지 않는 코드는 싣지 않는다
        edition = editions[code_id[:3]]                                                                      # 소속 판본
        ref = ":".join(code_id[:3])                                                                          # 판본 식별키
        key = f"{ref}:{row['HS_CD']}"                                                                        # HS 코드 노드 식별키
        extra = {"edition_ref": ref, "scheme_cd": edition["SCHEME_CD"], "edition_key": edition["EDITION_KEY"],
                 "level": len(row["HS_CD"]), "hs_code": row["HS_CD"], "source_artifact_id": evd[0]["SOURCE_ARTIFACT_ID"],
                 "sheet_no": evd[0]["SHEET_NO"], "row_no": evd[0]["ROW_NO"], "evd_kind": evd[0]["EVD_KIND"],
                 "derivation_version": evd[0]["DERIVATION_VERSION"]}                                         # 판본·증빙에서 가져오는 속성

        for name in ("NM_KO", "NM_EN", "VALID_START_DATE", "VALID_END_DATE"):

            if evd[0][name] is not None and evd[0][name] != row[name]:
                extra[f"evd_{name.lower()}"] = evd[0][name]                                                  # 증빙 값이 코드 값과 다를 때만 별도 보존
        extra = add_code_names("HS_CD_EVD", {k: v for k, v in extra.items() if v is not None}, names)        # 증빙 종류 코드명 추가
        node("TCA_HS_CODE", "HS_CD", row, key, extra, drop=hs_drop)
        hs_keys.add(key)
        rel("in_edition", key, ref)
        rel("hs_from_artifact", key, evd[0]["SOURCE_ARTIFACT_ID"])

        if len(row["HS_CD"]) >= 6:
            rel("hs_code_in_hs6", key, row["HS_CD"][:6])                                                     # 앞 6자리 국제 HS 연결 (번호 접두 파생)

        if row["PARENT_HS_CD"]:
            rel("parent_of", f"{ref}:{row['PARENT_HS_CD']}", key)                                            # 부모 -> 자식
    rels["parent_of"] = [r for r in rels["parent_of"] if r["start"] in hs_keys]                              # 부모가 적재 대상이 아니면 관계도 만들지 않는다

    # ---------- 4. 문서·위치·청크 (정책이 허용한 문서만) ----------
    doc_artifacts = get("doc_artifact")                                                                      # 문서-원천 파일 연결
    doc_kinds = {"CLASSIFICATION_DECISION": "CLSF_DECISION", "CLASSIFICATION_RULE": "RULE_DOC"}              # 문서 종류 -> 데이터 종류
    bodies = {row["DOC_ID"]: row["EXTRACTED_BODY"] or "" for row in get("doc_body")}                         # 문서 전문 (위치 본문을 자르는 입력, 그래프에는 싣지 않음)
    docs = {}                                                                                                # 허용된 문서 ID -> 문서 행

    for row in get("doc"):
        linked = [link for link in doc_artifacts if link["DOC_ID"] == row["DOC_ID"]]                         # 이 문서의 원천 파일 연결

        if any((link["SOURCE_ARTIFACT_ID"], doc_kinds.get(row["DOC_KIND"])) in allowed for link in linked):
            docs[row["DOC_ID"]] = row
            node("TCA_DOC", "DOC", row, row["DOC_ID"])
            rel("doc_from_source", row["DOC_ID"], row["DATA_SOURCE_ID"])

            for link in linked:
                rel("doc_from_artifact", row["DOC_ID"], link["SOURCE_ARTIFACT_ID"],
                    **add_code_names("DOC_ARTIFACT", {"artifact_role": link["ARTIFACT_ROLE"]}, names))       # 연결 역할과 코드명
    page_keys = set()                                                                                        # 적재한 페이지 키

    for row in get("page"):

        if row["DOC_ID"] in docs:
            key = f"{row['DOC_ID']}:{row['PAGE_NO']}"                                                        # 페이지 식별키
            node("TCA_PAGE", "DOC_PAGE", row, key)
            page_keys.add(key)
            rel("page_of_doc", key, row["DOC_ID"])
    rule_keys = []                                                                                           # 규정 문서의 위치 노드 키 (TCA_RULE 라벨 추가 대상)
    loc_rows = {}                                                                                            # (문서, 위치 번호) -> 위치 행과 키
    loc_body = {}                                                                                            # 위치 키 -> 잘라 만든 본문

    for row in get("loc"):

        if row["DOC_ID"] not in docs:
            continue
        key = f"{row['DOC_ID']}:{row['LOC_NO']}"                                                             # 위치 식별키
        extra = {}                                                                                           # 파생 속성

        if row["LOC_KIND"] != "PAGE":
            extra["body"] = bodies[row["DOC_ID"]][row["START_OFFSET"]:row["END_OFFSET"]]                     # 문서 전문의 위치 범위를 잘라 본문으로 (0 기준, 끝 제외)
            loc_body[key] = extra["body"]
        loc_rows[(row["DOC_ID"], row["LOC_NO"])] = {**row, "KEY": key}
        node("TCA_LOC", "DOC_LOC", row, key, extra)
        rel("loc_of_doc", key, row["DOC_ID"])
        rel("loc_from_artifact", key, row["SOURCE_ARTIFACT_ID"])

        if docs[row["DOC_ID"]]["DOC_KIND"] == "CLASSIFICATION_RULE":
            rule_keys.append(key)

        if row["PARENT_LOC_NO"] is not None:
            rel("part_of", key, f"{row['DOC_ID']}:{row['PARENT_LOC_NO']}")

        if row["PAGE_NO"] is not None and f"{row['DOC_ID']}:{row['PAGE_NO']}" in page_keys:
            rel("loc_on_page", key, f"{row['DOC_ID']}:{row['PAGE_NO']}")
    vectors = {(row["DOC_ID"], row["SEM_CHUNK_NO"]): row["EMBEDDING"] for row in get("chunk_embedding")}     # 청크 임베딩 (float32 배열)
    chunk_keys = set()                                                                                       # 적재한 청크 키

    for row in get("chunk"):

        if row["DOC_ID"] not in docs:
            continue
        key = f"{row['DOC_ID']}:{row['SEM_CHUNK_NO']}"                                                       # 청크 식별키
        extra = {"doc_kind": docs[row["DOC_ID"]]["DOC_KIND"]}                                                # 검색 필터용 문서 종류

        if (row["DOC_ID"], row["SEM_CHUNK_NO"]) in vectors:
            extra["embedding"] = [float(value) for value in vectors[(row["DOC_ID"], row["SEM_CHUNK_NO"])]]   # 기존 임베딩 벡터를 그대로 (1536차원)
            extra["embedding_model"] = "text-embedding-3-small"                                              # 임베딩 모델 (프로젝트 고정 정책)
        chunk_keys.add(key)
        node("TCA_CHUNK", "DOC_SEM_CHUNK", row, key, extra)
        rel("chunk_of_doc", key, row["DOC_ID"])

        if row["FIRST_LOC_NO"] is not None:
            rel("chunk_starts_at", key, f"{row['DOC_ID']}:{row['FIRST_LOC_NO']}")

        if row["LAST_LOC_NO"] is not None:
            rel("chunk_ends_at", key, f"{row['DOC_ID']}:{row['LAST_LOC_NO']}")

    for row in get("chunk_page"):
        key = f"{row['DOC_ID']}:{row['SEM_CHUNK_NO']}"                                                       # 청크 식별키

        if key in chunk_keys and f"{row['DOC_ID']}:{row['PAGE_NO']}" in page_keys:
            rel("chunk_on_page", key, f"{row['DOC_ID']}:{row['PAGE_NO']}")

    # ---------- 5. 품목분류 결정·품목·근거 (결정 원문 위치가 정책 허용 원천인 결정만) ----------
    evidence_rows = get("evidence")                                                                          # 결정 근거 행
    text_of = {row["CLSF_DCSN_ID"]: loc_rows.get((row["DOC_ID"], row["LOC_NO"]))
               for row in evidence_rows if row["EVD_ROLE"] == "DECISION_TEXT"}                               # 결정 -> 결정 원문 위치
    decisions = {}                                                                                           # 허용된 결정 ID -> 결정 행

    for row in get("decision"):
        loc = text_of.get(row["CLSF_DCSN_ID"])                                                               # 결정 원문 위치

        if loc is None or (loc["SOURCE_ARTIFACT_ID"], "CLSF_DECISION") not in allowed:
            continue
        decisions[row["CLSF_DCSN_ID"]] = row
        node("TCA_DECISION", "CLSF_DCSN", row, row["CLSF_DCSN_ID"], {"decision_id": row["CLSF_DCSN_ID"]},
             drop=("CUSTOMS_TERRITORY_KIND_CD", "CUSTOMS_TERRITORY_ID"))
        rel("decision_from_source", row["CLSF_DCSN_ID"], row["DATA_SOURCE_ID"])

        if row["CUSTOMS_TERRITORY_KIND_CD"]:
            rel("decided_in", row["CLSF_DCSN_ID"], f"{row['CUSTOMS_TERRITORY_KIND_CD']}:{row['CUSTOMS_TERRITORY_ID']}")

    for row in get("item"):

        if row["CLSF_DCSN_ID"] not in decisions:
            continue
        key = f"{row['CLSF_DCSN_ID']}:{row['ITEM_NO']}"                                                      # 결정 항목 식별키
        code_key = (f"{row['TERRITORY_KIND_CD']}:{row['TERRITORY_ID']}:{row['HS_EDITION_ID']}:{row['HS_CD']}"
                    if row["HS_CD"] else None)                                                               # 대응 HS 코드 노드 키
        extra = {"decision_id": row["CLSF_DCSN_ID"]}                                                         # 결정 ID 속성
        extra.update({"hs_code_key": code_key} if code_key else {})                                          # 대응 코드가 있을 때만
        node("TCA_DECISION_ITEM", "CLSF_DCSN_ITEM", row, key, extra)
        rel("has_item", row["CLSF_DCSN_ID"], key)

        if row["HS6_CD"]:
            rel("item_in_hs6", key, row["HS6_CD"])

        if row["CURRENT_MATCH_CD"] == "EXACT" and code_key in hs_keys and row["CD_ROLE_CD"] in ("DECIDED", "PREVIOUS"):
            rel("decided_as" if row["CD_ROLE_CD"] == "DECIDED" else "previously_as", key, code_key)          # 현행 코드 완전 일치만 관계로

    for row in evidence_rows:
        loc = loc_rows.get((row["DOC_ID"], row["LOC_NO"]))                                                   # 근거가 가리키는 위치

        if row["CLSF_DCSN_ID"] in decisions and loc is not None:
            props = {"evd_no": row["EVD_NO"], "evd_role": row["EVD_ROLE"]}                                   # 관계 속성
            props.update({"item_no": row["ITEM_NO"]} if row["ITEM_NO"] is not None else {})
            rel("evidenced_by", row["CLSF_DCSN_ID"], loc["KEY"], **add_code_names("CLSF_DCSN_EVD", props, names))

    # ---------- 6. 결정 파생 관계 (후속 결정·규정 인용·종전공문) ----------
    by_entry = {row["NOTICE_ENTRY_NO"]: row["CLSF_DCSN_ID"] for row in decisions.values()}                   # 공고 연번 -> 결정 ID

    for row in decisions.values():

        for part in (row["SUCCESSOR_ENTRY_RAW"] or "").replace(" ", "").split(","):

            if part.isdigit() and int(part) in by_entry:
                rel("replaced_by", row["CLSF_DCSN_ID"], by_entry[int(part)])                                 # 원천에 적힌 후속 결정 연번
    rule_set = set(rule_keys)                                                                                # 규정 위치 키 집합
    units = {}                                                                                               # 규정 최상위 위치의 출처 표기 -> 위치 키

    for loc in loc_rows.values():

        if loc["KEY"] in rule_set and loc["PARENT_LOC_NO"] is None:
            units.setdefault(loc["SOURCE_LOCATOR"], loc["KEY"])
    cites, refs = set(), set()                                                                               # (결정, 인용 규정 위치), (결정, 종전공문 번호)

    for row in decisions.values():
        body = loc_body.get(text_of[row["CLSF_DCSN_ID"]]["KEY"], "")                                         # 결정 원문 본문

        for unit, _ in cited_rules(body):

            if unit in units:
                cites.add((row["CLSF_DCSN_ID"], units[unit]))

        for part in (row["PRIOR_REF_NO"] or "").split(","):
            token = part.replace(" ", "").removesuffix("호")                                                  # 공백과 마지막 호 표지를 정리

            if token and "고시" not in token and PRIOR_REF.match(token):
                refs.add((row["CLSF_DCSN_ID"], token))
    rels["cites_rule"] = [{"start": s, "end": e, "props": {}} for s, e in sorted(cites)]
    rels["cites_prior"] = [{"start": s, "end": e, "props": {}} for s, e in sorted(refs)]
    nodes["TCA_PRIOR_REF"] = [{"ref_key": token} for token in sorted({token for _, token in refs})]

    # ---------- 7. 관세율 (정책이 허용하는 영역만, 세번별 JSON) ----------
    tariff_cursor = open_tariff_cursor()                                                                     # 숫자를 문자열로 읽는 읽기 전용 커서
    tariff_sql = load_mapper("build_tca_tariff_graph.sql")                                                   # 관세율 조회 SQL

    for territory in fetch_rows(tariff_cursor, tariff_sql["allowed_territories"]):
        binds = {"territory_kind_cd": territory["TERRITORY_KIND_CD"], "territory_id": territory["TERRITORY_ID"],
                 "source_artifact_id": territory["SOURCE_ARTIFACT_ID"]}                                      # 영역 조회 바인드
        entries = fetch_rows(tariff_cursor, tariff_sql["entry"], binds)
        components = fetch_rows(tariff_cursor, tariff_sql["component"], binds)
        set_node, code_nodes = build_tariff_nodes(entries, components, territory, names)                     # 영역 노드와 세번 노드
        nodes["TCA_TARIFF_SET"].append(set_node)
        nodes["TCA_TARIFF_CODE"].extend(code_nodes)
        rel("tariff_from_artifact", set_node["tariff_set_key"], set_node["source_artifact_id"])
        constants = json.loads(set_node["entry_constants_json"])                                             # 영역 안에서 값이 하나뿐인 세율 컬럼

        if constants.get("IMPORT_CUSTOMS_TERRITORY_KIND_CD") and constants.get("IMPORT_CUSTOMS_TERRITORY_ID"):
            rel("import_into", set_node["tariff_set_key"],
                f"{constants['IMPORT_CUSTOMS_TERRITORY_KIND_CD']}:{constants['IMPORT_CUSTOMS_TERRITORY_ID']}")

        for code_node in code_nodes:
            rel("in_tariff_set", code_node["tariff_code_key"], set_node["tariff_set_key"])

            for hs6 in code_node["hs6_cds"]:
                rel("tariff_in_hs6", code_node["tariff_code_key"], hs6)

            for code_key in code_node["hs_code_keys"]:

                if code_key in hs_keys:
                    rel("rate_for", code_node["tariff_code_key"], code_key)

    # ---------- 8. 국제 HS 6자리 연결 노드 (원천이 없는 파생 노드) ----------
    hs6_codes = {r["end"] for name in ("hs_code_in_hs6", "item_in_hs6", "tariff_in_hs6") for r in rels[name]}
    nodes["TCA_HS6"] = [{"hs6_code": code} for code in sorted(hs6_codes)]
    return {"nodes": nodes, "relationships": rels, "rule_keys": rule_keys, "allowed": sorted(allowed), "names": names}


# ==============================================================
# 예상 저장 용량 (근사값, 콘솔 확인 전 추정)
# ==============================================================
def estimate_storage(graph: dict) -> dict:
    dyn = lambda size: math.ceil(size / 120) * 128 if size > 24 else 0                                       # 24바이트 초과 값은 동적 저장소 128바이트 레코드에 120바이트씩
    per_label, store = {}, 0                                                                                 # 라벨별 바이트, 전체 저장소 바이트

    for label, rows in graph["nodes"].items():
        size = 15 * len(rows)                                                                                # 노드 레코드 15바이트

        for props in rows:

            for value in props.values():
                is_floats = isinstance(value, list) and value and isinstance(value[0], float)                # 임베딩 같은 실수 배열
                payload = len(value) * 8 if is_floats else len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
                size += 41 + dyn(payload)                                                                    # 속성 레코드 41바이트 + 큰 값의 동적 저장소
        per_label[label] = size / 1048576
        store += size
    rel_count = sum(len(rows) for rows in graph["relationships"].values())                                   # 전체 관계 수
    rel_props = sum(41 * len(row["props"]) for rows in graph["relationships"].values() for row in rows)      # 관계 속성 레코드
    embeddings = sum(1 for row in graph["nodes"]["TCA_CHUNK"] if "embedding" in row)                         # 임베딩이 있는 청크 수
    index_bytes = sum(len(rows) * 80 for rows in graph["nodes"].values()) + embeddings * (1536 * 4 + 100)    # 키 제약 인덱스(노드당 약 80B) + 벡터 인덱스
    store += 34 * rel_count + rel_props                                                                      # 관계 레코드 34바이트 + 속성
    return {"store_mb": store / 1048576, "index_mb": index_bytes / 1048576, "per_label_mb": per_label}


# ==============================================================
# Neo4j 현재 상태 (읽기 전용 조회): 전체·비 TCA(Steam)·기존 TCA_ 건수와 이름 충돌
# ==============================================================
def neo4j_state(graph: Neo4jDbSession) -> dict:
    totals = graph.select_one(f"{NAMESPACE}.database_totals")                                                # 전체 노드·관계
    outside = graph.select_one(f"{NAMESPACE}.non_tca_totals")                                                # TCA_ 가 아닌 노드·관계 (Steam 등)
    tca = graph.select_one(f"{NAMESPACE}.tca_totals", {"model_version": MODEL_VERSION})                      # TCA_ 노드와 현재 모델 노드 수
    crossing = graph.select_one(f"{NAMESPACE}.crossing")["total"]                                            # TCA_ 와 다른 그래프를 잇는 관계
    clashes = [row["name"] for row in graph.select_list(f"{NAMESPACE}.schema_names")
               if row["name"].startswith("TCA_") != any(label.startswith("TCA_") for label in row["labelsOrTypes"] or [])]
    return {**totals, "outside_nodes": outside["nodes"], "outside_relationships": outside["relationships"], "tca_nodes": tca["nodes"],
            "current_model_nodes": tca["current_model_nodes"], "foreign_nodes": tca["foreign_nodes"], "crossing": crossing, "clashes": clashes}


# ==============================================================
# 적재: 제약·인덱스 -> 노드 -> 관계 (MERGE, 배치 단위). --execute 에서만 호출된다
# ==============================================================
def load(graph: Neo4jDbSession, data: dict, batch: str) -> None:
    """제약·인덱스, 노드, 관계 순서로 Mapper 를 호출한다. 삭제 문장은 없다."""

    for label in NODE_KEYS:
        graph.execute(f"{NAMESPACE}.constraint_{label.lower()}")                                             # 노드 키 제약 보장

    for name in ("index_decision_entry", "index_hs_code", "index_tariff_code", "index_usage_latest", "index_chunk_vector"):
        graph.execute(f"{NAMESPACE}.{name}")                                                                 # 범위·벡터 인덱스 보장
    binds = {"batch": batch, "model_version": MODEL_VERSION}                                                 # 모든 문장이 받는 공통 바인드

    for label, rows in data["nodes"].items():
        size = CHUNK_BATCH_SIZE if label == "TCA_CHUNK" else BATCH_SIZE                                      # 임베딩 노드는 작은 배치

        for start in range(0, len(rows), size):
            graph.execute(f"{NAMESPACE}.node_{label.lower()}", {**binds, "rows": rows[start:start + size]})
        print(f"  node_{label.lower()}: {len(rows):,}")

    for start in range(0, len(data["rule_keys"]), BATCH_SIZE):
        graph.execute(f"{NAMESPACE}.label_tca_rule", {"rows": [{"key": key} for key in data["rule_keys"][start:start + BATCH_SIZE]]})

    for name, rows in data["relationships"].items():

        for start in range(0, len(rows), BATCH_SIZE):
            graph.execute(f"{NAMESPACE}.rel_{name}", {**binds, "rows": rows[start:start + BATCH_SIZE]})
        print(f"  rel_{name}: {len(rows):,}")


def main() -> None:
    """기본은 dry-run: 변환·건수·용량·Steam 격리·정합성 검증을 출력한다. --execute 는 사전 점검 통과 시에만 쓴다."""
    from .snapshot_tca_graph import compare_steam, live_checks, read_graph, steam_snapshot                   # 적재 후 읽기 대조 도구 (순환 import 를 피하려고 지연 import)
    from .verify_tca_graph import verify_graph                                                               # 독립 정합성 검증

    parser = argparse.ArgumentParser()
    parser.add_argument("--write-cypher", action="store_true", help="build_tca_graph.cypher 를 다시 쓴다 (DB 접속 없음)")
    parser.add_argument("--execute", action="store_true", help="Neo4j 에 적재한다 (사전 점검 통과 시에만)")
    parser.add_argument("--confirm-database", help="--execute 에 필요한 Neo4j 데이터베이스 이름")
    parser.add_argument("--report", help="결과를 JSON 으로 남길 파일 경로")
    args = parser.parse_args()
    cypher_path = HERE / f"{NAMESPACE}.cypher"                                                               # 생성된 Cypher Mapper 파일

    if args.write_cypher:
        cypher_path.write_text(expected_cypher(), encoding="utf-8")                                          # 문장 정의에서 Mapper 파일 생성
        print("Cypher Mapper 를 다시 썼습니다:", cypher_path.name)
        return
    stale = (not cypher_path.exists()
             or cypher_path.read_text(encoding="utf-8").replace("\r\n", "\n").strip() != expected_cypher().strip())
    cursor = open_cursor()                                                                                   # 읽기 전용 Oracle 커서
    data = build_graph(cursor)                                                                               # 변환 (메모리)
    node_counts = {label: len(rows) for label, rows in data["nodes"].items()}                                # 라벨별 노드 수
    rel_counts = Counter({name: len(rows) for name, rows in data["relationships"].items()})                  # 관계 이름별 수
    node_total, rel_total = sum(node_counts.values()), sum(rel_counts.values())                              # 전체 노드·관계 수
    print("[적재 대상: 노드]")

    for label, count in node_counts.items():
        print(f"  {label}: {count:,}")
    print("[적재 대상: 관계]")

    for name, count in rel_counts.items():
        print(f"  {RELATIONSHIPS[name][0]} ({RELATIONSHIPS[name][1]} -> {RELATIONSHIPS[name][2]}) [{name}]: {count:,}")
    size = estimate_storage(data)                                                                            # 예상 저장 용량
    print("[Cypher Mapper]", "build_tca_graph.cypher 가 문장 정의와 다릅니다. --write-cypher 로 다시 쓰세요" if stale else "문장 정의와 일치")
    failed = verify_graph(cursor, data, "메모리 변환 결과 검증")                                                      # 독립 정합성 검증 (X1~X12, 적재 전 변환 결과)
    driver = create_neo4j_driver()                                                                           # Neo4j 드라이버 (조회 전용으로만 쓴다)

    try:
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]          # 서버가 알려 주는 실제 데이터베이스 이름
        graph = Neo4jDbSession(mapper_root=HERE, driver=driver, database=database, cypher_log_mode="none")
        state = neo4j_state(graph)                                                                           # 현재 상태 (읽기)
        print(f"[Neo4j {database}] 노드 {state['nodes']:,} · 관계 {state['relationships']:,} · 비 TCA_(Steam 등) 노드 {state['outside_nodes']:,}"
              f" · 관계 {state['outside_relationships']:,} · 기존 TCA_ 노드 {state['tca_nodes']:,} (현재 모델 {state['current_model_nodes']:,})")
        total_nodes, total_rels = node_total + state["outside_nodes"], rel_total + state["outside_relationships"]  # 지금 있는 비 TCA_ 그래프 포함 예상 합계
        print(f"  합계: 노드 {node_total:,} · 관계 {rel_total:,} (비 TCA_ 포함 노드 {total_nodes:,} · 관계 {total_rels:,})")
        print(f"[Free 한도 대비(가정 20만/40만)] 노드 {total_nodes / FREE_LIMITS['nodes']:.0%} · 관계 {total_rels / FREE_LIMITS['relationships']:.0%}")
        print(f"[예상 저장 용량(추정, ±30% 이상 오차 가능)] 저장소 {size['store_mb']:.0f} MB + 인덱스 {size['index_mb']:.0f} MB"
              f" (Steam 약 170 MB 별도, 콘솔 확인 필요)")
        source = fetch_rows(cursor, load_mapper("build_tca_graph.sql")["steam_counts"])[0]                   # Oracle 원천에서 지금 센 SG_* 기대 건수
        steam = graph.select_one(f"{NAMESPACE}.steam_totals")                                                # Neo4j 의 SG_* 노드·관계
        steam_ok = (steam["nodes"], steam["relationships"]) == (source["NODES"], source["RELATIONSHIPS"])
        print(f"  Steam 격리: SG_ 노드 {steam['nodes']:,}(Oracle {source['NODES']:,}) · 관계 {steam['relationships']:,}(Oracle {source['RELATIONSHIPS']:,})"
              f" {'일치' if steam_ok else '불일치(확인 필요)'} · TCA_ 와 다른 그래프를 잇는 관계 {state['crossing']} · 이름 충돌 {state['clashes']}")
        conflicts = state["foreign_nodes"] + len(state["clashes"]) + state["crossing"]                       # 쓰기를 막는 충돌
        legacy = state["tca_nodes"] - state["current_model_nodes"]                                           # 옛 모델 TCA_ 노드 (삭제는 별도 승인)

        if args.execute:

            if args.confirm_database != database:
                raise SystemExit(f"--confirm-database {database} 를 함께 지정해야 적재합니다.")

            if failed or stale or conflicts or legacy or not steam_ok:
                raise SystemExit(f"사전 점검 실패로 적재하지 않습니다 (검증 실패 {failed} · Cypher 불일치 {stale} · 충돌 {conflicts}"
                                 f" · 옛 TCA_ 노드 {legacy} · Steam 일치 {steam_ok}).")
            batch = datetime.datetime.now().strftime("tca_%Y%m%d_%H%M%S")                                    # 이번 적재 식별자
            steam_before = steam_snapshot(graph)                                                             # 적재 전 Steam 지문 (건수·내용 해시)
            print(f"[적재] load_batch={batch}")
            load(graph, data, batch)
            differences = compare_steam(steam_before, steam_snapshot(graph))                                 # 적재 후 Steam 지문 비교

            if differences:
                raise SystemExit(f"적재 후 Steam 그래프가 달라졌습니다 {differences}. 즉시 확인이 필요합니다.")
            print("Steam 불변 확인: 일치")
            live = read_graph(graph)                                                                         # Neo4j 에서 읽은 실제 적재 결과
            live_failed = verify_graph(cursor, live, "Neo4j 실제 적재 결과 검증")                                    # 메모리 검증과 구분해 출력되는 실제 DB 검증
            print("[Neo4j 전용 점검]")

            for item, ok, detail in live_checks(graph, live):
                print(f"  {'OK  ' if ok else 'FAIL'} {item}: {detail}")
                live_failed += 0 if ok else 1

            if live_failed:
                raise SystemExit(f"실제 적재 결과 검증 불일치 {live_failed}건. 삭제는 자동으로 하지 않으니 확인이 필요합니다.")
        else:
            print(f"dry-run: Oracle·Neo4j 에 아무것도 쓰지 않았습니다. 옛 모델 TCA_ 노드 {legacy:,}개는 적재 전에 별도 승인된 삭제가 필요합니다.")
    finally:
        driver.close()

    if args.report:
        Path(args.report).write_text(json.dumps({"nodes": node_counts, "relationships": dict(rel_counts), "storage": size},
                                                ensure_ascii=False, indent=1), encoding="utf-8")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
