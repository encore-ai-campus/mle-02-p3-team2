"""Oracle 원본과 Neo4j 변환 결과(dry-run 에서는 메모리의 그래프)의 정합성을 독립적으로 검증한다 (읽기 전용, X1~X12).

변환 도구(build_tca_graph)의 SQL 과 Python 선별·키 생성 코드를 쓰지 않는다. 이 파일의 SQL(verify_tca_graph.sql)로 정책 허용 목록,
식별키, 원본 행, 위치 본문, 임베딩, 건수를 따로 읽어 그래프의 노드·관계와 집합 단위로 비교한다.
관세율 노드는 verify_tca_tariff_graph 의 독립 검증(세율·구성 요소 전 컬럼)을 영역마다 호출한다.

  X1 노드 건수·식별키(누락·중복·Null)      X7  관계 집합(양끝 키) 일치
  X2 노드 속성 값(원본 컬럼 전부)          X8  관계 끝점 존재
  X3 문서 원문·위치 본문·청크 본문         X9  Oracle 논리 관계 88개 처리표와 원본 고아 0
  X4 임베딩 차원·값                        X10 데이터 이용 정책 일치
  X5 공통코드 이름 속성                    X11 관세율 세번 노드 전 컬럼·합계 (영역별)
  X6 허용되지 않은 원천 데이터 미적재       X12 Steam 등 비 TCA_ 데이터는 이 도구가 읽지 않음 (build 도구가 별도 점검)
"""

import datetime                                                                                                  # 시각 값을 ISO 문자열로 비교
import json                                                                                                      # 관세율 영역 노드의 JSON 속성 해석
import re                                                                                                        # 감사 SQL 에서 관계 ID 추출과 종전공문 형식 확인
from collections import Counter                                                                                  # 식별키 중복 집계
from pathlib import Path                                                                                         # SQL Mapper·감사 스크립트 경로

from .tca_graph_relations import CODE_COLUMNS, RELATIONS                                                         # 논리 관계 처리표
from .verify_tca_tariff_graph import verify_territory                                                            # 관세율 독립 검증 (세율·구성 요소 전 컬럼)

HERE = Path(__file__).parent                                                                                     # 이 파일과 같은 폴더의 SQL Mapper
AUDIT_SQL = HERE.parents[3] / "database" / "oracle" / "trade_compliance_assistant" / "123_oracle_logical_relationship_audit.sql"  # 논리 관계 88개 고아 검사 스크립트
AUDIT_PREFIXES = ("CREATE_", "UPDATE_")                                                                          # 그래프에 싣지 않는 감사 컬럼 접두사
DOC_KINDS = {"CLASSIFICATION_DECISION": "CLSF_DECISION", "CLASSIFICATION_RULE": "RULE_DOC"}                      # 문서 종류 -> 데이터 종류
PRIOR_REF = re.compile(r"^[가-힣]+\d*[가-힣]*\d*-\d+$")                                                              # 종전공문 번호 조각 형식

# 원본 테이블 -> 그래프 라벨 (공통코드 이름 속성 검증용)
TABLE_LABEL = {"TERRITORY": "TCA_TERRITORY", "HS_EDITION": "TCA_HS_EDITION", "HS_CD_EVD": "TCA_HS_CODE", "CLSF_DCSN": "TCA_DECISION",
               "CLSF_DCSN_ITEM": "TCA_DECISION_ITEM", "DOC": "TCA_DOC", "DOC_LOC": "TCA_LOC", "SOURCE_ARTIFACT": "TCA_ARTIFACT",
               "SOURCE_TERMS": "TCA_SOURCE"}
# 라벨별 원본 행 조회와 비교에서 제외할 원본 컬럼 (관계·키 속성으로 바뀌었거나 그래프에 싣지 않는 컬럼)
ROW_CHECKS = {
    "TCA_SOURCE": ("r_source", set()), "TCA_ARTIFACT": ("r_artifact", {"STORAGE_URI"}),
    "TCA_USAGE": ("r_usage", {"IS_LATEST_NUM"}), "TCA_TERRITORY": ("r_territory", set()), "TCA_COUNTRY": ("r_country", set()),
    "TCA_HS_EDITION": ("r_edition", set()), "TCA_HS_CODE": ("r_hs_code", set()),
    "TCA_DECISION": ("r_decision", {"CUSTOMS_TERRITORY_KIND_CD", "CUSTOMS_TERRITORY_ID"}), "TCA_DECISION_ITEM": ("r_item", set()),
    "TCA_DOC": ("r_doc", set()), "TCA_PAGE": ("r_page", set()), "TCA_LOC": ("r_loc", set()), "TCA_CHUNK": ("r_chunk", {"CHUNK_BODY"}),
}


def _mapper() -> dict[str, str]:
    text = (HERE / "verify_tca_graph.sql").read_text(encoding="utf-8")                                           # 검증용 SQL 파일 전체
    parts = re.split(r"^-- name: ", text, flags=re.M)[1:]                                                        # 호출 ID 별 블록
    return {block.partition("\n")[0].strip(): "\n".join(line for line in block.partition("\n")[2].splitlines()
                                                        if not line.startswith("--")).strip() for block in parts}


def _rows(cursor, sql: str, binds: dict | None = None) -> list[dict]:
    cursor.execute(sql, binds or {})
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]                                                  # 열 이름 키 사전 목록


def _norm(value):
    if isinstance(value, datetime.datetime):
        return value.isoformat()                                                                                 # 시각은 ISO 문자열
    return value


# ==============================================================
# 그래프에서 관계 이름별 (시작 키, 끝 키[, 구분 값]) 집합 만들기
# ==============================================================
def _graph_rel_sets(graph: dict) -> dict[str, set]:
    from .build_tca_graph import RELATIONSHIPS                                                                   # 관계 이름 -> 구분 속성 (지연 import)
    result = {}

    for name, rows in graph["relationships"].items():
        discriminator = RELATIONSHIPS[name][3]                                                                   # 같은 양끝을 구분하는 관계 속성
        result[name] = {(r["start"], r["end"]) + ((r["props"][discriminator],) if discriminator else ()) for r in rows}
    return result


def verify_graph(cursor, graph: dict, title: str = "메모리 변환 결과 검증") -> int:
    """그래프(노드·관계)를 Oracle 원본과 대조해 항목별 결과를 출력하고 실패 항목 수를 돌려준다.

    graph 가 메모리 변환 결과인지 Neo4j 에서 읽은 실제 적재 결과인지는 title 로 구분해 출력한다.
    """
    sql = _mapper()                                                                                              # 검증용 SQL 문장 사전
    nodes, rel_rows = graph["nodes"], graph["relationships"]                                                     # 라벨별 노드, 관계별 행
    results = []                                                                                                 # (항목, 일치 여부, 상세)

    def check(item: str, ok: bool, detail: str = "") -> None:
        results.append((item, bool(ok), detail))

    allowed = {(row["SOURCE_ARTIFACT_ID"], row["DATA_KIND_CD"]) for row in _rows(cursor, sql["allowed_pairs"])}  # Oracle 이 판정한 정책 허용 집합
    keys = {label: [row[key] for row in rows] for label, rows in nodes.items()
            for key in [next(k for k in _node_keys() if k[0] == label)[1]]}                                      # 라벨별 그래프 식별키 목록
    graph_keys = {label: set(values) for label, values in keys.items()}                                          # 라벨별 그래프 식별키 집합

    # ---------- 독립 기대값: Oracle 에서 식별키와 정책 허용 여부를 따로 읽어 만든다 ----------
    expected = {}                                                                                                # 라벨 -> 기대 식별키 집합
    plain = {"TCA_SOURCE": "k_source", "TCA_ARTIFACT": "k_artifact", "TCA_USAGE": "k_usage", "TCA_TERRITORY": "k_territory",
             "TCA_COUNTRY": "k_country", "TCA_HS_EDITION": "k_edition"}                                          # 정책과 무관하게 전부 싣는 라벨

    for label, name in plain.items():
        expected[label] = {row["KEY_"] for row in _rows(cursor, sql[name])}
    hs_rows = [row for row in _rows(cursor, sql["k_hs_code"]) if (row["ARTIFACT_ID"], "HS_CODE") in allowed]     # 정책 허용 HS 코드 행
    expected["TCA_HS_CODE"] = {row["KEY_"] for row in hs_rows}
    decision_rows = {row["KEY_"]: row for row in _rows(cursor, sql["k_decision"]) if (row["ARTIFACT_ID"], "CLSF_DECISION") in allowed}
    expected["TCA_DECISION"] = set(decision_rows)
    item_rows = [row for row in _rows(cursor, sql["k_item"]) if row["DECISION_ID"] in decision_rows]             # 허용 결정의 품목
    expected["TCA_DECISION_ITEM"] = {row["KEY_"] for row in item_rows}
    doc_links = _rows(cursor, sql["k_doc"])                                                                      # 문서-원천 파일 연결
    docs = {row["KEY_"] for row in doc_links if (row["ARTIFACT_ID"], DOC_KINDS.get(row["DOC_KIND"])) in allowed}
    expected["TCA_DOC"] = docs
    page_rows = [row for row in _rows(cursor, sql["k_page"]) if row["DOC_ID"] in docs]
    loc_rows = [row for row in _rows(cursor, sql["k_loc"]) if row["DOC_ID"] in docs]
    chunk_rows = [row for row in _rows(cursor, sql["k_chunk"]) if row["DOC_ID"] in docs]
    expected["TCA_PAGE"] = {row["KEY_"] for row in page_rows}
    expected["TCA_LOC"] = {row["KEY_"] for row in loc_rows}
    expected["TCA_CHUNK"] = {row["KEY_"] for row in chunk_rows}
    tariff_sets = [row for row in _rows(cursor, sql["k_tariff_sets"]) if (row["SOURCE_ARTIFACT_ID"], "TARIFF_RATE") in allowed]  # 정책 허용 영역
    expected["TCA_TARIFF_SET"] = {f"{row['TERRITORY_CD']}:{row['SOURCE_ARTIFACT_ID']}" for row in tariff_sets}
    tariff_links = {}                                                                                            # 영역 키 -> [(HS 코드 키, 세번, HS6)]

    for row in tariff_sets:
        binds = {"territory_kind_cd": row["TERRITORY_KIND_CD"], "territory_id": row["TERRITORY_ID"], "source_artifact_id": row["SOURCE_ARTIFACT_ID"]}
        tariff_links[f"{row['TERRITORY_CD']}:{row['SOURCE_ARTIFACT_ID']}"] = _rows(cursor, sql["tariff_code_links"], binds)
    expected["TCA_TARIFF_CODE"] = {f"{set_key}:{link['HS_CD']}" for set_key, links in tariff_links.items() for link in links}
    hs6 = {row["HS_CD"][:6] for row in hs_rows if len(row["HS_CD"]) >= 6} | {row["HS6_CD"] for row in item_rows if row["HS6_CD"]}
    hs6 |= {link["HS6_CD"] for links in tariff_links.values() for link in links if link["HS6_CD"]}
    expected["TCA_HS6"] = hs6
    prior = set()                                                                                                # 종전공문 번호 (독립 파싱)

    for row in decision_rows.values():

        for part in (row["PRIOR_REF_NO"] or "").split(","):
            token = part.replace(" ", "").removesuffix("호")

            if token and "고시" not in token and PRIOR_REF.match(token):
                prior.add(token)
    expected["TCA_PRIOR_REF"] = prior

    # ---------- X1. 노드 건수·식별키 누락·중복·Null ----------
    for label in nodes:
        duplicates = [key for key, count in Counter(keys[label]).items() if count > 1]
        nulls = sum(1 for key in keys[label] if key in (None, ""))
        check(f"X1 {label} 식별키", graph_keys[label] == expected[label] and not duplicates and not nulls,
              f"Oracle 기대 {len(expected[label]):,} · 그래프 {len(keys[label]):,} · 누락 {len(expected[label] - graph_keys[label])}"
              f" · 초과 {len(graph_keys[label] - expected[label])} · 중복 {len(duplicates)} · Null {nulls}")

    # ---------- X2. 노드 속성 값: 원본의 비어 있지 않은 컬럼이 그래프 속성에 같은 값으로 있다 ----------
    for label, (query, ignore) in ROW_CHECKS.items():
        by_key = {row[next(k for k in _node_keys() if k[0] == label)[1]]: row for row in nodes[label]}           # 그래프 노드 (키 -> 속성)
        bad, checked = [], 0                                                                                     # 불일치 키, 비교한 값 수

        for raw in _rows(cursor, sql[query]):
            props = by_key.get(raw["KEY_"])

            if props is None:
                continue                                                                                         # 정책상 적재하지 않은 행 (X1 이 키 집합으로 확인)

            for column, value in raw.items():

                if column == "KEY_" or value is None or column.startswith(AUDIT_PREFIXES) or column in ignore or column == "EMBEDDING":
                    continue
                checked += 1

                if props.get(column.lower()) != _norm(value):
                    bad.append((raw["KEY_"], column))
        check(f"X2 {label} 속성 값", not bad, f"비교 {checked:,}건 · 불일치 {len(bad)}건" + (f" 예: {bad[:3]}" if bad else ""))

    # ---------- X3. 문서 원문: 위치 본문·청크 본문은 Oracle 이 직접 자른 값과 같다 ----------
    loc_body = {row["KEY_"]: row["BODY"] for row in _rows(cursor, sql["r_loc_body"])}                            # Oracle 이 SUBSTR 로 자른 위치 본문
    loc_nodes = {row["location_key"]: row for row in nodes["TCA_LOC"]}
    wrong = [key for key, body in loc_body.items() if key in loc_nodes and loc_nodes[key].get("body") != body]
    missing_body = [key for key in loc_nodes if key in loc_body and "body" not in loc_nodes[key] and loc_body[key]]
    check("X3 위치 본문", not wrong and not missing_body and all(("body" in row) == (row["loc_kind"] != "PAGE") or not row.get("body") for row in loc_nodes.values()),
          f"비교 {sum(1 for key in loc_body if key in loc_nodes):,}건 · 불일치 {len(wrong)} · 누락 {len(missing_body)}")
    chunk_nodes = {row["chunk_id"]: row for row in nodes["TCA_CHUNK"]}
    raw_chunks = {row["KEY_"]: row for row in _rows(cursor, sql["r_chunk"])}
    wrong = [key for key, node in chunk_nodes.items() if node.get("chunk_body") != raw_chunks[key]["CHUNK_BODY"]]
    check("X3 청크 본문", not wrong, f"비교 {len(chunk_nodes):,}건 · 불일치 {len(wrong)}")
    doc_nodes = {row["doc_id"]: row for row in nodes["TCA_DOC"]}
    check("X3 문서 출처 연결", all(doc_nodes[row["KEY_"]]["data_source_id"] == row["DATA_SOURCE_ID"] for row in doc_links if row["KEY_"] in doc_nodes))

    # ---------- X4. 임베딩: 차원 1536, 값(float32)이 Oracle 과 같고 건수가 같다 ----------
    raw_vectors = {row["KEY_"]: row for row in _rows(cursor, sql["r_embedding"]) if row["KEY_"] in chunk_nodes}
    graph_vectors = {key: node["embedding"] for key, node in chunk_nodes.items() if "embedding" in node}
    same = sum(1 for key, row in raw_vectors.items() if key in graph_vectors and [float(v) for v in row["EMBEDDING"]] == graph_vectors[key])
    check("X4 임베딩 건수", set(raw_vectors) == set(graph_vectors), f"Oracle {len(raw_vectors):,} · 그래프 {len(graph_vectors):,}")
    check("X4 임베딩 차원", all(len(vector) == 1536 and raw_vectors[key]["DIMS"] == 1536 for key, vector in graph_vectors.items()
                              if key in raw_vectors), "1536")
    check("X4 임베딩 값", same == len(raw_vectors), f"일치 {same:,}/{len(raw_vectors):,}")

    # ---------- X5. 공통코드 이름 속성: 모든 코드 값에 Oracle 공통코드 이름이 붙어 있다 ----------
    names = {(row["CMN_CD_GRP_ID"], row["CMN_CD"]): row["CMN_CD_NM"] for row in _rows(cursor, sql["common_codes"])}
    bad, total = [], 0                                                                                           # 불일치, 점검한 값 수

    for relation_id, (table, column, group) in CODE_COLUMNS.items():
        label = TABLE_LABEL.get(table)

        for props in nodes.get(label, []) if label else []:

            if column.lower() in props:
                total += 1

                if props.get(f"{column.lower()}_name") != names.get((group, props[column.lower()])):
                    bad.append((relation_id, props[NODE_KEY_OF[label]]))
    for set_node in nodes["TCA_TARIFF_SET"]:
        tariff_names = json.loads(set_node["code_names_json"])                                                   # 세율 JSON 코드의 이름 표

        for relation_id, (table, column, group) in CODE_COLUMNS.items():

            if table in ("TARIFF_ENTRY", "TARIFF_COMPONENT") and column.lower() in tariff_names:

                for code, name in tariff_names[column.lower()].items():
                    total += 1

                    if name != names.get((group, code)):
                        bad.append((relation_id, code))
    check("X5 공통코드 이름", not bad, f"점검 {total:,}건 · 불일치 {len(bad)}건" + (f" 예: {bad[:3]}" if bad else ""))

    # ---------- X6. 정책이 허용하지 않은 원천 데이터가 노드에 없다 ----------
    forbidden = 0                                                                                                # 허용되지 않은 원천을 가진 노드 수

    for label, kind in (("TCA_HS_CODE", "HS_CODE"), ("TCA_DECISION", "CLSF_DECISION"), ("TCA_TARIFF_SET", "TARIFF_RATE")):

        for props in nodes[label]:

            if (props.get("source_artifact_id") or _decision_artifact(props, decision_rows), kind) not in allowed:
                forbidden += 1
    check("X6 정책 외 원천 노드 없음", forbidden == 0, f"위반 {forbidden}건 (허용 {len(allowed)}종)")

    # ---------- X7. 관계: Oracle 에서 독립적으로 만든 기대 집합과 그래프 관계 집합이 같다 ----------
    exp = _expected_relations(cursor, sql, allowed, hs_rows, decision_rows, item_rows, doc_links, docs, page_rows, loc_rows, chunk_rows,
                              tariff_links, tariff_sets, expected)                                               # 관계 이름 -> 기대 집합
    actual = _graph_rel_sets(graph)
    derived = {"cites_rule"}                                                                                     # 코드 규칙으로 만든 파생 관계 (집합 일치 대신 끝점 검증)

    for name in sorted(actual):

        if name in derived or name == "import_into":
            continue
        check(f"X7 관계 {name}", actual[name] == exp.get(name, set()) and len(actual[name]) == len(rel_rows[name]),
              f"기대 {len(exp.get(name, set())):,} · 그래프 {len(actual[name]):,} · 누락 {len(exp.get(name, set()) - actual[name])}"
              f" · 초과 {len(actual[name] - exp.get(name, set()))}")
    rule_locs = {row["KEY_"] for row in loc_rows if row["DOC_ID"] in docs and any(
        link["KEY_"] == row["DOC_ID"] and link["DOC_KIND"] == "CLASSIFICATION_RULE" for link in doc_links)}      # 규정 문서의 위치
    check("X7 관계 cites_rule(파생)", all(s in decision_rows and e in rule_locs for s, e in actual["cites_rule"]),
          f"{len(actual['cites_rule']):,}건, 끝점은 허용 결정·규정 위치")
    tariff_set_ok = all((s in graph_keys["TCA_TARIFF_SET"]) for s, _ in actual["import_into"])                   # 영역 공통 수입 영역
    check("X7 관계 import_into", tariff_set_ok and {e for _, e in actual["import_into"]} <= graph_keys["TCA_TERRITORY"],
          f"{len(actual['import_into']):,}건")

    # ---------- X8. 관계 끝점이 모두 존재한다 ----------
    from .build_tca_graph import NODE_KEYS, RELATIONSHIPS                                                        # 라벨·관계 정의 (지연 import)
    dangling = 0                                                                                                 # 끝점이 없는 관계 수

    for name, rows in rel_rows.items():
        _, start_label, end_label, _ = RELATIONSHIPS[name]
        dangling += sum(1 for row in rows if row["start"] not in graph_keys[start_label] or row["end"] not in graph_keys[end_label])
    check("X8 관계 끝점 존재", dangling == 0, f"끝점 없는 관계 {dangling}건 / 전체 {sum(len(r) for r in rel_rows.values()):,}")
    check("X8 라벨·관계 정의 일치", set(NODE_KEYS) == set(nodes) and set(RELATIONSHIPS) == set(rel_rows))

    # ---------- X9. Oracle 논리 관계 88개: 처리표 완전성, 관계 생성 항목의 관계 존재, 원본 고아 0 ----------
    audit_text = AUDIT_SQL.read_text(encoding="utf-8")                                                           # 읽기 전용 고아 검사 스크립트
    audit_ids = re.findall(r"SELECT '(\w+)' AS RELATION_NAME", audit_text)                                       # 감사 대상 관계 ID
    table_ids = set(RELATIONS) | set(CODE_COLUMNS)                                                               # 처리표의 관계 ID
    check("X9 논리 관계 처리표 완전성", set(audit_ids) == table_ids and len(audit_ids) == 88,
          f"감사 {len(audit_ids)}개 · 처리표 {len(table_ids)}개 · 누락 {sorted(set(audit_ids) - table_ids)} · 초과 {sorted(table_ids - set(audit_ids))}")
    unknown = [rid for rid, (treat, _, _, rel_name) in RELATIONS.items() if treat == "관계 생성" and rel_name not in rel_rows]
    check("X9 '관계 생성' 항목의 그래프 관계 존재", not unknown, f"{len(unknown)}건 누락 {unknown}")
    check("X9 모든 항목에 처리 방식·사유", all(item[0] and item[2] for item in RELATIONS.values()))
    orphan_total = 0                                                                                             # 원본 고아 합계

    for statement in [part.strip() for part in audit_text.split(";") if "RELATION_NAME" in part]:
        orphan_total += int(_rows(cursor, statement)[0]["ORPHANS"])                                              # 각 관계의 고아 건수
    check("X9 Oracle 논리 관계 고아", orphan_total == 0, f"고아 합계 {orphan_total} (88개 관계)")

    # ---------- X10. 데이터 이용 정책: 사용 판정·약관 플래그가 같고 최신 표시가 맞다 ----------
    latest_nodes = {row["usage_key"] for row in nodes["TCA_USAGE"] if row["is_latest"]}
    latest_raw = {row["KEY_"] for row in _rows(cursor, sql["r_usage"]) if row["IS_LATEST_NUM"] == 1}
    check("X10 최신 이용 판정 표시", latest_nodes == latest_raw, f"{len(latest_raw)}건")
    check("X10 약관 그래프 허용 플래그", all(row.get("graph_allowed") in (0, 1) and "terms_no" in row for row in nodes["TCA_SOURCE"]))
    check("X10 NOT_USE 원천은 업무 데이터 없음", not any(
        (set_node["source_artifact_id"], "TARIFF_RATE") not in allowed for set_node in nodes["TCA_TARIFF_SET"]),
        f"관세율 영역 {len(nodes['TCA_TARIFF_SET'])}개: " + ", ".join(sorted(row["territory_cd"] for row in nodes["TCA_TARIFF_SET"])))

    # ---------- X11. 관세율: 영역마다 세번 노드 전 컬럼·합계 독립 검증 ----------
    for set_node in nodes["TCA_TARIFF_SET"]:
        binds = {"territory_kind_cd": set_node["territory_kind_cd"], "territory_id": set_node["territory_id"],
                 "source_artifact_id": set_node["source_artifact_id"]}
        code_nodes = [row for row in nodes["TCA_TARIFF_CODE"] if row["tariff_set_key"] == set_node["tariff_set_key"]]
        stored = json.loads(json.dumps([set_node] + code_nodes, ensure_ascii=False))                             # 저장했다 읽은 것과 같게 JSON 왕복

        tariff_cursor = cursor.connection.cursor()                                                               # 숫자를 문자열로 읽는 별도 커서
        tariff_cursor.outputtypehandler = _number_as_text
        tariff_cursor.arraysize = 5000

        for item, ok, detail in verify_territory(tariff_cursor, stored[0], stored[1:], binds):
            check(f"X11 {set_node['territory_cd']} {item}", ok, detail)
    check("X11 영역·세번 노드 수", len(nodes["TCA_TARIFF_CODE"]) == len(expected["TCA_TARIFF_CODE"]))

    # ---------- X12. 이 도구는 Steam 등 비 TCA_ 데이터를 만들지도 읽지도 않는다 ----------
    check("X12 비 TCA_ 라벨 없음", all(label.startswith("TCA_") for label in nodes) and all(
        t.startswith("TCA_") for t, *_ in RELATIONSHIPS.values()))

    print(f"[{title} - Oracle 독립 대조]")

    for item, ok, detail in results:
        print(f"  {'OK  ' if ok else 'FAIL'} {item}: {detail}")
    failed = sum(1 for _, ok, _ in results if not ok)                                                            # 실패 항목 수
    print(f"  결과: {'모든 항목 일치' if not failed else f'불일치 {failed}건'} (항목 {len(results)}개)")
    return failed


# ==============================================================
# 보조: 노드 식별키 표, 숫자 문자열 핸들러, 결정 원천, 기대 관계 집합
# ==============================================================
def _node_keys() -> list[tuple[str, str]]:
    from .build_tca_graph import NODE_KEYS                                                                       # 라벨 -> 식별키 속성 (지연 import)
    return list(NODE_KEYS.items())


def _number_as_text(cursor, metadata):
    import oracledb                                                                                              # 숫자를 문자열로 받는 핸들러용
    if metadata.type_code is oracledb.DB_TYPE_NUMBER:
        return cursor.var(str, arraysize=cursor.arraysize)


NODE_KEY_OF = {"TCA_TERRITORY": "territory_key", "TCA_HS_EDITION": "edition_ref", "TCA_HS_CODE": "hs_code_key", "TCA_DECISION": "decision_id",
               "TCA_DECISION_ITEM": "item_key", "TCA_DOC": "doc_id", "TCA_LOC": "location_key", "TCA_ARTIFACT": "source_artifact_id",
               "TCA_SOURCE": "data_source_id"}                                                                   # 라벨 -> 식별키 속성


def _decision_artifact(props: dict, decision_rows: dict) -> str | None:
    row = decision_rows.get(props.get("decision_id"))                                                            # Oracle 이 읽은 결정의 원문 위치 원천
    return row["ARTIFACT_ID"] if row else None


def _expected_relations(cursor, sql, allowed, hs_rows, decision_rows, item_rows, doc_links, docs, page_rows, loc_rows, chunk_rows,
                        tariff_links, tariff_sets, expected) -> dict[str, set]:
    exp = {}                                                                                                     # 관계 이름 -> 기대 (시작, 끝[, 구분]) 집합
    artifacts = _rows(cursor, sql["k_artifact_container"])
    exp["artifact_from_source"] = {(row["SOURCE_ARTIFACT_ID"], row["DATA_SOURCE_ID"]) for row in artifacts}
    exp["contained_in"] = {(row["SOURCE_ARTIFACT_ID"], row["CONTAINER_SOURCE_ARTIFACT_ID"]) for row in artifacts if row["CONTAINER_SOURCE_ARTIFACT_ID"]}
    exp["doc_from_source"] = {(row["KEY_"], row["DATA_SOURCE_ID"]) for row in doc_links if row["KEY_"] in docs}
    exp["decision_from_source"] = {(key, row["DATA_SOURCE_ID"]) for key, row in decision_rows.items()}
    exp["has_usage"] = {(key.split(":")[0], key) for key in expected["TCA_USAGE"]}
    exp["has_country"] = {(row["START_KEY"], row["END_KEY"], row["REL_SEQ"]) for row in _rows(cursor, sql["k_territory_country"])}
    exp["edition_of"] = {(row["KEY_"], row["TERRITORY_KEY"]) for row in _rows(cursor, sql["k_edition_territory"])}
    hs_keys = {row["KEY_"] for row in hs_rows}
    exp["in_edition"] = {(row["KEY_"], row["KEY_"].rsplit(":", 1)[0]) for row in hs_rows}
    exp["parent_of"] = {(f"{row['KEY_'].rsplit(':', 1)[0]}:{row['PARENT_HS_CD']}", row["KEY_"]) for row in hs_rows
                        if row["PARENT_HS_CD"] and f"{row['KEY_'].rsplit(':', 1)[0]}:{row['PARENT_HS_CD']}" in hs_keys}
    exp["hs_from_artifact"] = {(row["KEY_"], row["ARTIFACT_ID"]) for row in hs_rows}
    exp["doc_from_artifact"] = {(row["KEY_"], row["ARTIFACT_ID"]) for row in doc_links if row["KEY_"] in docs}
    exp["loc_from_artifact"] = {(row["KEY_"], row["SOURCE_ARTIFACT_ID"]) for row in loc_rows}
    exp["hs_code_in_hs6"] = {(row["KEY_"], row["HS_CD"][:6]) for row in hs_rows if len(row["HS_CD"]) >= 6}
    exp["item_in_hs6"] = {(row["KEY_"], row["HS6_CD"]) for row in item_rows if row["HS6_CD"]}
    exp["has_item"] = {(row["DECISION_ID"], row["KEY_"]) for row in item_rows}
    exact = [row for row in item_rows if row["CURRENT_MATCH_CD"] == "EXACT" and row["CODE_KEY"] in hs_keys]      # 현행 코드 완전 일치 품목
    exp["decided_as"] = {(row["KEY_"], row["CODE_KEY"]) for row in exact if row["CD_ROLE_CD"] == "DECIDED"}
    exp["previously_as"] = {(row["KEY_"], row["CODE_KEY"]) for row in exact if row["CD_ROLE_CD"] == "PREVIOUS"}
    exp["decided_in"] = {(key, f"{row['CUSTOMS_TERRITORY_KIND_CD']}:{row['CUSTOMS_TERRITORY_ID']}") for key, row in decision_rows.items()
                         if row["CUSTOMS_TERRITORY_KIND_CD"]}
    loc_keys = {row["KEY_"] for row in loc_rows}
    exp["evidenced_by"] = {(row["CLSF_DCSN_ID"], row["LOC_KEY"], row["EVD_NO"]) for row in _rows(cursor, sql["k_evidence"])
                           if row["CLSF_DCSN_ID"] in decision_rows and row["LOC_KEY"] in loc_keys}
    exp["loc_of_doc"] = {(row["KEY_"], row["DOC_ID"]) for row in loc_rows}
    exp["page_of_doc"] = {(row["KEY_"], row["DOC_ID"]) for row in page_rows}
    exp["chunk_of_doc"] = {(row["KEY_"], row["DOC_ID"]) for row in chunk_rows}
    page_keys = {row["KEY_"] for row in page_rows}
    chunk_keys = {row["KEY_"] for row in chunk_rows}
    exp["loc_on_page"] = {(row["KEY_"], row["PAGE_KEY"]) for row in loc_rows if row["PAGE_KEY"] in page_keys}
    exp["chunk_on_page"] = {(row["CHUNK_KEY"], row["PAGE_KEY"]) for row in _rows(cursor, sql["k_chunk_page"])
                            if row["CHUNK_KEY"] in chunk_keys and row["PAGE_KEY"] in page_keys}
    exp["part_of"] = {(row["KEY_"], row["PARENT_KEY"]) for row in loc_rows if row["PARENT_KEY"]}
    exp["chunk_starts_at"] = {(row["KEY_"], row["FIRST_KEY"]) for row in chunk_rows if row["FIRST_KEY"]}
    exp["chunk_ends_at"] = {(row["KEY_"], row["LAST_KEY"]) for row in chunk_rows if row["LAST_KEY"]}
    by_entry = {row["NOTICE_ENTRY_NO"]: key for key, row in decision_rows.items()}                               # 공고 연번 -> 결정 ID
    exp["replaced_by"] = {(key, by_entry[int(part)]) for key, row in decision_rows.items()
                          for part in (row["SUCCESSOR_ENTRY_RAW"] or "").replace(" ", "").split(",") if part.isdigit() and int(part) in by_entry}
    exp["cites_prior"] = {(key, token) for key, row in decision_rows.items() for token in
                          (part.replace(" ", "").removesuffix("호") for part in (row["PRIOR_REF_NO"] or "").split(","))
                          if token and "고시" not in token and PRIOR_REF.match(token)}
    exp["in_tariff_set"] = {(f"{set_key}:{link['HS_CD']}", set_key) for set_key, links in tariff_links.items() for link in links}
    exp["tariff_in_hs6"] = {(f"{set_key}:{link['HS_CD']}", link["HS6_CD"]) for set_key, links in tariff_links.items() for link in links if link["HS6_CD"]}
    exp["rate_for"] = {(f"{set_key}:{link['HS_CD']}", link["HS_CODE_KEY"]) for set_key, links in tariff_links.items() for link in links
                       if link["HS_CODE_KEY"] in hs_keys}
    exp["tariff_from_artifact"] = {(f"{row['TERRITORY_CD']}:{row['SOURCE_ARTIFACT_ID']}", row["SOURCE_ARTIFACT_ID"]) for row in tariff_sets}
    return exp                                                                                                   # 관계별 기대 집합


# ==============================================================
# CLI: 실제 Neo4j 적재 결과 검증, Steam 지문 저장·비교 (모두 읽기 전용)
# ==============================================================
def main() -> None:
    """  uv run python -m trade_compliance_assistant.tools.data_pipeline.verify_tca_graph --neo4j
           -> Neo4j 에 적재된 TCA_ 그래프를 읽어 Oracle 원본과 X1~X12 로 전수 대조 (적재 후 실행)
         ... --steam-save <파일>     비 TCA_(Steam) 그래프 지문을 파일로 저장 (적재·삭제 전에 실행)
         ... --steam-compare <파일>  저장한 지문과 현재 Steam 그래프가 같은지 비교
    """
    import argparse                                                                                              # 실행 모드 인자 해석
    from common.neo4j_connection import create_neo4j_driver                                   # 공통 Neo4j 접속 설정으로 Driver 생성
    from common.neo4j_db_session import Neo4jDbSession                                        # Cypher Mapper 조회 세션
    from .build_tca_graph import HERE as BUILD_HERE, open_cursor                                                 # 읽기 전용 Oracle 커서와 Mapper 폴더
    from .snapshot_tca_graph import compare_steam, live_checks, read_graph, steam_snapshot                       # Neo4j 읽기 도구

    parser = argparse.ArgumentParser()
    parser.add_argument("--neo4j", action="store_true", help="적재된 TCA_ 그래프를 읽어 Oracle 과 전수 대조한다")
    parser.add_argument("--steam-save", type=Path, help="Steam 그래프 지문을 이 파일에 저장한다")
    parser.add_argument("--steam-compare", type=Path, help="저장한 Steam 지문과 현재 상태를 비교한다")
    args = parser.parse_args()
    driver = create_neo4j_driver()                                                                               # Neo4j 드라이버 (읽기 문장만 호출)
    failed = 0                                                                                                   # 전체 실패 항목 수

    try:
        database = driver.execute_query("CALL db.info() YIELD name RETURN name").records[0]["name"]              # 서버가 알려 주는 실제 DB 이름
        graph = Neo4jDbSession(mapper_root=BUILD_HERE, driver=driver, database=database, cypher_log_mode="none")

        if args.steam_save:
            snapshot = steam_snapshot(graph)
            args.steam_save.parent.mkdir(parents=True, exist_ok=True)
            args.steam_save.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"Steam 지문 저장: 노드 {snapshot['nodes']:,} · 관계 {snapshot['relationships']:,} -> {args.steam_save}")

        if args.steam_compare:
            differences = compare_steam(json.loads(args.steam_compare.read_text(encoding="utf-8")), steam_snapshot(graph))
            print("Steam 불변 확인:", "일치 (건수·노드·관계 내용 해시)" if not differences else f"달라진 항목 {differences}")
            failed += len(differences)

        if args.neo4j:
            data = read_graph(graph)                                                                             # Neo4j 에서 읽은 실제 적재 결과
            failed += verify_graph(open_cursor(), data, "Neo4j 실제 적재 결과 검증")
            print("[Neo4j 전용 점검]")

            for item, ok, detail in live_checks(graph, data):
                print(f"  {'OK  ' if ok else 'FAIL'} {item}: {detail}")
                failed += 0 if ok else 1
    finally:
        driver.close()
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
