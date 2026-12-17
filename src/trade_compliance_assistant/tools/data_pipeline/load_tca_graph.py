"""Oracle 의 품목분류 결정 주변 데이터를 공유 Neo4j 에 TCA_ 그래프로 싣고 대조합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_tca_graph
      -> dry-run (기본): Oracle·Neo4j 를 읽기만 하고 적재 대상 건수와 사전 점검 결과를 출력한다
  ... load_tca_graph --execute --confirm-database <Neo4j 데이터베이스 이름>
      -> 사전 점검을 통과한 경우에만 TCA_ 노드·관계를 MERGE 한 뒤 대조한다
  ... load_tca_graph --verify
      -> 적재된 그래프를 Oracle 과 키 단위로 대조한다 (읽기만)

Oracle 은 읽기 전용 세션만 쓴다. TCA_ 가 아닌 노드·관계는 만들지도 바꾸지도 지우지도 않는다.
"""

import argparse                                                                                                       # dry-run·적재·대조 실행 모드와 확인 데이터베이스 이름 파싱
import datetime                                                                                                       # 그래프 적재 배치 식별자에 현재 시각 사용
import re                                                                                                             # 종전 문서 참조 번호의 보수적 형식 확인
from collections import Counter                                                                                       # 대조 불일치 관계 종류의 건수 집계
from pathlib import Path                                                                                              # Cypher Mapper 파일이 있는 현재 디렉터리 경로 구성

from common.neo4j_connection import create_neo4j_driver                                                               # 공통 Neo4j 접속 설정으로 Driver 생성
from common.neo4j_db_session import Neo4jDbSession                                                                    # Cypher Mapper 조회·실행과 DB 세션 연결
from common.oracle_db_session import OracleDbSession                                                                  # Oracle 읽기 전용 세션으로 TCA 입력 조회

from ...simple.service.trade_search_service import cited_rules                                                        # 결정 원문이 인용한 통칙·주를 찾는 규칙 (simple 과 동일)

# argparse·datetime·re·Counter는 CLI, 날짜/문자열 변환과 중복 집계에 쓰인다.
# 공통 DB 클래스는 Oracle 읽기 세션과 Neo4j Mapper 세션을 제공하고 cited_rules는 결정 인용 규정을 찾는다.

HERE = Path(__file__).parent                                                                                          # 실행 파일 위치를 기준으로 SQL·Cypher Mapper 경로 지정
NAMESPACE = "load_tca_graph"                                                                                          # .sql · .cypher mapper 이름
BATCH_SIZE = 1000                                                                                                     # 적재 트랜잭션 하나의 행 수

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
def property_value(value: object) -> object:

    if isinstance(value, datetime.datetime) and value.time() == datetime.time.min:
        return value.date()                                                                                           # 자정 시각으로 반환된 Oracle DATE를 Neo4j의 날짜 속성으로 저장

    if isinstance(value, float) and value.is_integer():
        return int(value)                                                                                             # 소수 부분이 없는 숫자는 그래프 정수 속성으로 변환
    return value                                                                                                      # 날짜·정수 조건이 아니면 Neo4j가 지원하는 원래 스칼라 값 유지


# ==============================================================
# Oracle 읽기 -> 라벨별 노드 행, 관계별 (시작 키, 끝 키) 행
# ==============================================================
def read_oracle() -> dict:
    """Oracle 행을 라벨별 노드 속성과 관계 양끝 키로 변환한다.

    결정, HS 코드, 규정, 선행 참조 정보를 원천 키로 구성해 반환한다. 이 단계는 메모리에서
    그래프 입력을 준비할 뿐이며 실제 Neo4j 쓰기는 load()에서만 실행한다.
    """
    session = OracleDbSession(mapper_root=HERE, camel_case_keys=False, sql_log_mode="none", read_only=True,           # Oracle Mapper를 읽기 전용 세션으로 구성
                              denied_users=("ADMIN",), verify_session_user=True, max_string_size="EXTENDED")

    def rows(name: str) -> list[dict]:
        return [{key.lower(): property_value(value) for key, value in row.items()}
                for row in session.select_list(f"{NAMESPACE}.{name}")]                                                # Mapper ID로 조회하고 열 이름·값을 그래프 속성 규약에 맞춰 정규화

    decisions, items, codes, rules = rows("decision"), rows("item"), rows("hs"), rows("rule")                         # 결정·번호·HS·규정 노드 후보 조회
    successors, texts, allowed = rows("successor"), rows("rule_text"), rows("allowed_artifacts")                      # 후속 결정·규정 원문·허용 출처 추가 조회

                                                                                                                      # 파생 1: 인용 규정은 호 단위가 아니라 상위 단위(부·류의 주, 통칙 한 호)에 연결한다
    units = {}                                                                                                        # 부모가 없는 최상위 규정 위치의 출처 표기와 그래프 위치 키 맵

    for rule in rules:                                                                                                # Oracle 위치 계층 중 상위 단위 규정만 인용 연결 대상으로 선정

        if not rule["parent_key"]:
            units.setdefault(rule["source_locator"], rule["location_key"])                                            # 먼저 만난 위치 키를 인용 검색의 상위 규정 키로 보존
    cites = {(row["decision_id"], units[unit]) for row in texts
             for unit, _ in cited_rules(row["body"] or "") if unit in units}                                          # 원문에서 인용한 규정 중 Oracle 상위 위치와 연결되는 쌍만 구성
                                                                                                                      # 파생 2: 종전공문 번호
    refs = set()                                                                                                      # 분류 결정과 검증된 종전공문 토큰의 유일한 쌍 집합

    for decision in decisions:                                                                                        # 각 결정의 콤마 구분 종전 참조를 별도로 판별

        for part in (decision["prior_ref_no"] or "").split(","):                                                      # 종전 참조 원문을 각 항목으로 분리
            token = part.replace(" ", "").removesuffix("호")                                                           # 공백과 마지막 호 표지만 정리해 번호 대조

            if token and "고시" not in token and PRIOR_REF.match(token):
                refs.add((decision["decision_id"], token))                                                            # 고시 표기가 아닌 정규 참조만 그래프 관계 입력으로 추가

    hs6 = sorted({row["hs6_code"] for row in items + codes if row["hs6_code"]})                                       # 상세 번호와 HS 코드의 고유 6자리 상위 노드 후보 정렬
    nodes = {"TCA_DECISION": decisions, "TCA_DECISION_ITEM": items, "TCA_HS_CODE": codes,
             "TCA_HS6": [{"hs6_code": code} for code in hs6], "TCA_RULE": rules,
             "TCA_PRIOR_REF": [{"ref_key": token} for token in sorted({token for _, token in refs})]}

    def pairs(values) -> list[dict]:
        return [{"start": start, "end": end} for start, end in sorted(values)]                                        # 중복 제거 집합을 정렬해 Neo4j 관계 Mapper 입력 형태로 변환

    def mapped(role: str) -> list[dict]:
        return pairs({(row["item_key"], row["hs_code_key"]) for row in items
                      if row["code_role"] == role and row["current_match"] == "EXACT" and row["hs_code_key"]})        # 역할과 현행 코드 완전 일치가 확인된 상세만 연결

    relationships = {                                                                                                 # Oracle 키를 사용해 노드 종류별 시작·끝 쌍을 만들고 Mapper 이름으로 분류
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
    return {"nodes": nodes, "relationships": relationships, "allowed": allowed}                                       # 노드·관계 적재 입력과 출처 정책 허용 목록 반환


# ==============================================================
# 적재 전 점검: 키 중복, 연결 대상 누락, 상위 계층 누락, 정책 위반
# ==============================================================
def precheck(data: dict) -> dict[str, int]:
    nodes, relationships = data["nodes"], data["relationships"]                                                       # 그래프 입력 후보의 노드 및 관계 분리
    keys = {label: [row[NODE_KEYS[label]] for row in rows] for label, rows in nodes.items()}                          # 라벨별 식별 키를 목록으로 추출
    sets = {label: set(values) for label, values in keys.items()}                                                     # 관계 양끝 검사용으로 키 목록을 집합화
    problems = {"노드 식별키 중복": sum(len(keys[label]) - len(sets[label]) for label in keys), "관계 연결 대상 누락": 0}            # 중복 키와 관계 누락 건수 초기화

    for name, rows in relationships.items():                                                                          # 각 관계 매퍼가 기대하는 시작·끝 노드 라벨의 키 집합으로 연결 대상을 검사
        _, start, end = RELATIONSHIPS[name]                                                                           # 관계 타입과 양쪽 노드 라벨 설정 분해

        for row in rows:                                                                                              # 관계 한 건씩 시작·끝 키가 적재 대상 노드에 있는지 확인
            if row["start"] not in sets[start] or row["end"] not in sets[end]:                                        # 둘 중 하나라도 없으면 연결 대상이 없는 관계
                problems["관계 연결 대상 누락"] += 1                                                                          # 누락 관계를 한 건씩 누적

    codes = nodes["TCA_HS_CODE"]                                                                                      # 상위 HS 연결 점검을 위한 코드 노드 후보
    missing_parent = 0                                                                                                # 상위 코드가 지정됐지만 적재 대상 HS 코드에 없는 행 수
    orphan_child = 0                                                                                                  # 상위 코드가 없는데 2자리를 넘는 하위 코드 행 수

    for row in codes:                                                                                                 # HS 코드 노드를 한 건씩 상위 코드가 대상 집합에 있는지 확인
        if row["parent_key"] and row["parent_key"] not in sets["TCA_HS_CODE"]:                                        # 상위 코드를 지정했지만 대상 집합에 없음
            missing_parent += 1                                                                                       # 상위 코드 누락 누적

    for row in codes:                                                                                                 # 상위 코드 없이 2자리를 넘는 하위 코드를 별도로 확인(기존 점검 순서 유지)
        if not row["parent_key"] and len(row["hs_code"]) > 2:                                                         # 상위 코드 없이 2자리를 넘는 코드는 하위 코드이므로 연결 누락
            orphan_child += 1                                                                                         # 상위 연결 없는 하위 코드 누적
    problems["상위 HS 코드 누락"] = missing_parent                                                                          # 기존 점검 항목 순서와 이름을 유지해 결과에 기록
    problems["상위 연결 없는 하위 코드"] = orphan_child                                                                         # 기존 점검 항목 이름 유지

    exact_without_code = 0                                                                                            # EXACT 판정인데 대상 HS 코드 노드가 없는 판단 항목 수

    for row in nodes["TCA_DECISION_ITEM"]:                                                                            # 판단 항목마다 EXACT 일치의 대상 코드 존재 여부 확인
        if row["current_match"] == "EXACT" and row["hs_code_key"] not in sets["TCA_HS_CODE"]:                         # EXACT 인데 코드 노드에 없는 항목
            exact_without_code += 1                                                                                   # EXACT 대상 누락 누적
    problems["EXACT 인데 대상 코드 없음"] = exact_without_code                                                                # 기존 점검 항목 이름 유지

    allowed = {(row["source_artifact_id"], row["data_kind_cd"]) for row in data["allowed"]}                           # 허용 출처와 데이터 종류 조합을 정책 대조 집합으로 구성
    kinds = {"TCA_DECISION": "CLSF_DECISION", "TCA_DECISION_ITEM": "CLSF_DECISION", "TCA_HS_CODE": "HS_CODE",
             "TCA_RULE": "RULE_DOC"}
    violations = 0                                                                                                    # 허용 목록에 없는 (원천 파일, 데이터 종류) 조합을 가진 노드 수

    for label, kind in kinds.items():                                                                                 # 노드 라벨마다 대응하는 데이터 종류로 사용 정책 확인
        for row in nodes[label]:                                                                                      # 해당 라벨의 노드를 한 건씩 확인
            if (row["source_artifact_id"], kind) not in allowed:                                                      # 허용된 출처·종류 조합이 아니면 정책 위반
                violations += 1                                                                                       # 정책 위반 노드 누적
    problems["데이터 사용 정책 위반"] = violations                                                                             # 기존 점검 항목 이름 유지
    return problems                                                                                                   # 문제 유형별 건수를 적재 진입 조건에 전달


# ==============================================================
# Neo4j 현재 상태: 전체 건수, TCA_ 건수, 이름 충돌
# ==============================================================
def neo4j_state(graph: Neo4jDbSession) -> dict:
    totals = graph.select_one(f"{NAMESPACE}.database_totals")                                                         # 데이터베이스 전체 노드·관계 건수 조회
    tca = graph.select_one(f"{NAMESPACE}.tca_totals")                                                                 # TCA_ 소유 및 다른 그래프와 연결된 노드 현황 조회
                                                                                                                      # TCA_ 이름의 제약이 다른 라벨에 걸려 있거나, 다른 이름의 제약이 TCA_ 라벨에 걸려 있으면 충돌
    clashes = [row["name"] for row in graph.select_list(f"{NAMESPACE}.schema_names")                                  # TCA_ 네임스페이스와 이름 충돌하는 제약·인덱스 조사
               if row["name"].startswith("TCA_")
               != any(label.startswith("TCA_") for label in row["labelsOrTypes"] or [])]
    return {**totals, "tca_nodes": tca["nodes"], "foreign_tca_nodes": tca["foreign_nodes"], "clashes": clashes}       # 사전 점검과 영향 상한 계산용 상태 반환


# ==============================================================
# 적재: 제약·인덱스 -> 노드 -> 관계 (모두 MERGE)
# ==============================================================
def load(graph: Neo4jDbSession, data: dict, batch: str) -> None:
    """제약·인덱스 생성, 노드 저장, 관계 저장 순서로 Mapper를 호출한다.

    각 Mapper 문장은 rows와 batch를 바인드로 받고 최대 BATCH_SIZE 행씩 실행한다. MERGE는
    식별 키 기준 중복 생성을 막으며 SET +=는 같은 키 노드의 기존 속성을 입력 값으로 갱신한다.
    이 절차에는 Oracle에서 사라진 노드를 찾아 삭제하는 정리 단계가 없다.
    """

    for label in NODE_KEYS:                                                                                           # 각 식별 라벨에 고유 제약 매퍼를 실행
        graph.execute(f"{NAMESPACE}.constraint_{label.lower()}")                                                      # 반복 적재 중 동일 키 노드가 중복 생성되지 않도록 제약 적용
    graph.execute(f"{NAMESPACE}.index_decision_entry")                                                                # 결정 연번 조회 인덱스 보장
    graph.execute(f"{NAMESPACE}.index_hs_code")                                                                       # HS 코드 조회 인덱스 보장
    steps = [(NODE_STATEMENTS[label], rows) for label, rows in data["nodes"].items()]                                 # 설정 순서의 라벨 노드 적재 단계 생성
    steps += [(name, data["relationships"][name]) for name in RELATIONSHIPS]                                          # 노드 뒤에 관계 적재 단계를 이어 붙임

    for statement, rows in steps:                                                                                     # 구성된 노드·관계 매퍼를 순서대로 처리

        for start in range(0, len(rows), BATCH_SIZE):                                                                 # 한번에 전달하는 rows 크기를 상수로 제한
            graph.execute(f"{NAMESPACE}.{statement}", {"rows": rows[start:start + BATCH_SIZE], "batch": batch})       # 행 배치와 실행 이력을 바인드해 Cypher 실행
        print(f"  {statement}: {len(rows):,}")                                                                        # 매퍼별 처리 대상 건수를 출력


# ==============================================================
# 대조: 라벨별 키 집합, 관계별 (타입, 시작 키, 끝 키) 집합. 반환값은 불일치 건수
# ==============================================================
def verify(graph: Neo4jDbSession, data: dict) -> int:
    """Oracle 입력으로 만든 키·관계 집합과 Neo4j 현재 상태의 차이 수를 반환한다."""
    failures = 0                                                                                                      # 누락·초과 키 및 관계 수 누적
    allowed_ids = {row["source_artifact_id"] for row in data["allowed"]}                                              # 현재 정책에서 허용한 원천 파일 ID 집합
    restricted = 0                                                                                                    # 허용되지 않은 원천 ID를 가진 그래프 노드 수

    for label, key in NODE_KEYS.items():                                                                              # 라벨별 Oracle 입력 키와 Neo4j 현재 키를 대조
        actual = graph.select_list(f"{NAMESPACE}.keys_{label.lower()}")                                               # 현재 Neo4j에 있는 해당 라벨 식별 키 조회
        expected_keys = {row[key] for row in data["nodes"][label]}                                                    # Oracle에서 만든 예상 식별 키 집합
        actual_keys = {row["key"] for row in actual}                                                                  # 그래프 조회 응답의 실제 키 집합
        missing, extra = len(expected_keys - actual_keys), len(actual_keys - expected_keys)                           # 입력 대비 누락과 그래프에만 있는 키 수 계산
        failures += missing + extra                                                                                   # 노드 키 불일치를 총 실패 건수에 합산
        restricted += sum(1 for row in actual
                          if row["source_artifact_id"] and row["source_artifact_id"] not in allowed_ids)              # 정책 허용 목록에 없는 출처 노드 집계
        print(f"  {label}: Oracle {len(expected_keys):,} · Neo4j {len(actual_keys):,} · 누락 {missing} · 초과 {extra}")

    def key_of(labels: list[str], properties: dict) -> tuple[str, object]:
        label = next(label for label in labels if label != "TCA_NODE")                                                # 공통 보조 라벨을 제외한 실제 TCA_ 라벨 식별
        return label, properties[NODE_KEYS[label]]                                                                    # 라벨별 업무 키를 관계 끝점 표준 형태로 반환

    actual_relationships: set[tuple] = set()                                                                          # Neo4j 에 실제로 있는 (관계 타입, 시작 노드 키, 끝 노드 키) 집합

    for row in graph.select_list(f"{NAMESPACE}.relationship_keys"):                                                   # 그래프의 관계를 한 건씩 읽어 양 끝점을 표준 형태로 변환
        start_key = key_of(row["start_labels"], row["start"])                                                         # 시작 노드의 (라벨, 업무 키)
        end_key = key_of(row["end_labels"], row["end"])                                                               # 끝 노드의 (라벨, 업무 키)
        actual_relationships.add((row["type"], start_key, end_key))                                                   # 집합이므로 같은 관계는 한 번만 보관

    expected_relationships: set[tuple] = set()                                                                        # Oracle 입력으로 만든 기대 관계를 같은 튜플 형태로 모을 집합

    for name, (type_, start, end) in RELATIONSHIPS.items():                                                           # 관계 매퍼마다 관계 타입과 양쪽 노드 라벨 설정을 읽음
        for row in data["relationships"][name]:                                                                       # 해당 관계의 Oracle 입력 행을 한 건씩 기대 집합에 추가
            expected_relationships.add((type_, (start, row["start"]), (end, row["end"])))                             # (타입, (시작 라벨, 시작 키), (끝 라벨, 끝 키))

    missing = expected_relationships - actual_relationships                                                           # Oracle에는 있지만 그래프에서 찾지 못한 관계 집합
    extra = actual_relationships - expected_relationships                                                             # 그래프에만 존재하는 관계 집합
    crossing = graph.select_one(f"{NAMESPACE}.crossing")["total"]                                                     # 다른 그래프 네임스페이스 노드와 닿은 관계 건수
    print(f"  관계: Oracle {len(expected_relationships):,} · Neo4j {len(actual_relationships):,}"
          f" · 누락 {len(missing)} · 초과 {len(extra)} {dict(Counter(item[0] for item in missing | extra))}")
    print(f"  다른 그래프와 연결된 관계: {crossing} · 현재 정책이 허용하지 않는 원천의 노드: {restricted}")
    return failures + len(missing) + len(extra) + crossing + restricted                                               # 모든 대조 항목을 합한 불일치 수 반환


def main() -> None:
    """기본 및 --verify 실행은 조회하고, 확인 조건을 갖춘 --execute만 TCA_ 그래프를 쓴다.

    실제 Neo4j DB 이름과 --confirm-database 값이 같고 사전 점검 실패 및 TCA 외부 이름 충돌이
    없을 때만 적재한다. 적재 뒤에는 키·관계 대조를 다시 수행해 결과를 출력한다.
    """
    parser = argparse.ArgumentParser()                                                                                # 명시적 실행·검증 플래그와 DB 확인 값을 받는 CLI 설정
    parser.add_argument("--execute", action="store_true", help="Neo4j 에 TCA_ 그래프를 적재한다")                              # 기본은 읽기 전용이고 이 옵션이 쓰기 경로를 엶
    parser.add_argument("--verify", action="store_true", help="적재된 그래프를 Oracle 과 대조한다")                               # 이미 적재한 그래프의 키·관계 대조 요청
    parser.add_argument("--confirm-database", help="--execute 에 필요한 Neo4j 데이터베이스 이름")                                 # 쓰기 전에 사용자가 DB 이름을 명시 확인
    args = parser.parse_args()                                                                                        # 현재 명령행 인자를 파싱

    data = read_oracle()                                                                                              # Oracle 원천 키와 데이터 정책 허용 목록을 읽어 그래프 입력 후보 생성
    print("[적재 대상]")

    for label, rows in data["nodes"].items():
        print(f"  {label}: {len(rows):,}")

    for name, (type_, start, _) in RELATIONSHIPS.items():
        print(f"  {type_} ({start} 에서): {len(data['relationships'][name]):,}")
    node_total = sum(len(rows) for rows in data["nodes"].values())                                                    # 적재 대상 전체 노드 수 집계
    relationship_total = sum(len(rows) for rows in data["relationships"].values())                                    # 관계 배치 수를 미리 집계
    print(f"  합계: 노드 {node_total:,} · 관계 {relationship_total:,}")

    problems = precheck(data)                                                                                         # 중복 키·고아 관계·정책 위반을 Neo4j 접속 전 확인
    print("[사전 점검]", problems)

    driver = create_neo4j_driver()                                                                                    # 확인된 Neo4j 설정으로 드라이버를 열어 현재 DB 정보를 조회

    try:
                                                                                                                      # 연결한 데이터베이스 이름을 서버에서 받는다 (실행 확인과 세션 고정에 쓴다)
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]                   # 서버가 알려 준 실제 데이터베이스 이름
        graph = Neo4jDbSession(mapper_root=HERE, driver=driver, database=database, cypher_log_mode="none")            # 이후 Mapper 호출을 같은 DB 세션에 고정
        state = neo4j_state(graph)                                                                                    # 전체 노드·관계와 TCA 소유 현황 및 충돌 조사
        print(f"[Neo4j {database}] 현재 노드 {state['nodes']:,} · 관계 {state['relationships']:,}"
              f" · 기존 TCA_ 노드 {state['tca_nodes']:,}")
                                                                                                                      # 다시 실행하면 이미 있는 TCA_ 만큼은 늘지 않는다 (최초 적재 기준의 상한)
        print(f"  적재 후 예상(상한): 노드 {state['nodes'] - state['tca_nodes'] + node_total:,}"
              f" · 관계 {state['relationships'] + (0 if state['tca_nodes'] else relationship_total):,}")
        conflicts = state["foreign_tca_nodes"] + len(state["clashes"])                                                # 사전 점검에서 쓰기를 막을 외부 소유 및 이름 충돌 수
        print(f"  충돌: TCA_NODE 없는 TCA_ 노드 {state['foreign_tca_nodes']} · 제약 이름 {state['clashes']}")

        if args.execute:

            if args.confirm_database != database:
                raise SystemExit(f"--confirm-database {database} 를 함께 지정해야 적재합니다.")

            if any(problems.values()) or conflicts:
                raise SystemExit("사전 점검에 실패해 적재하지 않습니다.")
            batch = datetime.datetime.now().strftime("tca_%Y%m%d_%H%M%S")                                             # 이번 적재 실행에만 쓰는 시간 기반 추적 값
            print(f"[적재] load_batch={batch}")
            load(graph, data, batch)                                                                                  # 사전 조건을 통과한 경우에만 TCA 노드·관계를 MERGE로 적재

        if args.execute or args.verify:
            print("[대조]")
            failures = verify(graph, data)                                                                            # 쓰기 직후 또는 --verify 요청에서 현재 그래프와 Oracle 입력 대조
            print("결과:", "일치" if not failures else f"불일치 {failures}건")

            if failures:
                raise SystemExit(1)                                                                                   # 불일치가 있으면 성공 종료 코드 대신 실패 코드 반환
        else:
            print("dry-run: Neo4j 에 아무것도 쓰지 않았습니다.")
    finally:
        driver.close()                                                                                                # 조회·적재·검증 어느 경로에서든 드라이버 자원 해제


if __name__ == "__main__":
    main()
