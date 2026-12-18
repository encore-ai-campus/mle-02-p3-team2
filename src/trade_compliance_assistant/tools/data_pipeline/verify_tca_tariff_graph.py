"""관세율 그래프(세번별 JSON 노드)의 정합성을 Oracle 원본과 독립적으로 검증한다 (읽기 전용).

변환 도구(build_tca_tariff_graph)의 SQL·변환·복원 함수를 쓰지 않는다. 노드 속성에서 값을 직접 꺼내고,
Oracle 이 직접 센 건수·합계와 이 파일의 SQL(verify_tca_tariff_graph.sql)로 다시 읽은 원본 행과 비교한다.
복원은 이 파일의 `read_back` 이 따로 한다. 그래서 변환 쪽 오류가 공통 함수에 가려지지 않는다.
"""

import json                                                                                            # 노드 속성의 JSON 문자열 해석
import re                                                                                              # SQL Mapper 파일의 호출 ID 구분
from decimal import Decimal                                                                            # 문자열 숫자를 정확하게 더하기 위한 형식
from pathlib import Path                                                                               # SQL Mapper 파일 경로 구성

HERE = Path(__file__).parent                                                                           # 이 파일과 같은 폴더의 SQL Mapper 사용


# ==============================================================
# 이 파일 전용 SQL Mapper 읽기와 조회 (변환 도구 코드는 쓰지 않는다)
# ==============================================================
def _mapper() -> dict[str, str]:
    text = (HERE / "verify_tca_tariff_graph.sql").read_text(encoding="utf-8")                          # 검증용 SQL 파일 전체
    parts = re.split(r"^-- name: ", text, flags=re.M)[1:]                                              # 호출 ID 별 블록
    return {block.partition("\n")[0].strip(): "\n".join(line for line in block.partition("\n")[2].splitlines()
                                                        if not line.startswith("--")).strip() for block in parts}


def _rows(cursor, sql: str, binds: dict) -> list[dict]:
    cursor.execute(sql, binds)                                                                         # 바인드 변수로 실행
    names = [column[0] for column in cursor.description]                                               # 열 이름
    return [dict(zip(names, row)) for row in cursor.fetchall()]                                        # 열 이름 키 사전 목록


def _counts(row: dict) -> dict:
    return {key: int(value) if key.endswith(("COUNT", "DISTINCT_PK", "NOT_NULL", "TOTAL")) else value  # 건수 열은 정수로 (숫자는 문자열로 읽히므로)
            for key, value in row.items()}


# ==============================================================
# 노드 속성 -> 원본 컬럼 이름·값 복원 (검증 전용 구현)
# ==============================================================
def read_back(set_node: dict, code_nodes: list[dict]) -> tuple[dict, dict]:
    entry_base = {name: None for name in set_node["entry_columns"]}                                    # 세율 컬럼 전체를 None 으로 둔 바탕
    entry_base.update(json.loads(set_node["entry_constants_json"]))                                    # 영역 공통 값
    component_base = {name: None for name in ["TARIFF_ENTRY_ID"] + set_node["component_columns"]}      # 구성 컬럼 전체 바탕
    component_base.update(json.loads(set_node["component_constants_json"]))
    entries, components = {}, {}                                                                       # PK -> 행

    for node in code_nodes:

        for rate in json.loads(node["rates_json"]):
            row = dict(entry_base, HS_CD=node["hs_cd"])                                                # 세번은 노드 속성에서 읽음
            row.update({key.upper(): value for key, value in rate.items() if key != "components"})
            entries[row["TARIFF_ENTRY_ID"]] = row

            for part in rate.get("components", []):
                component = dict(component_base, TARIFF_ENTRY_ID=row["TARIFF_ENTRY_ID"])               # 부모 PK 는 세율에서 읽음
                component.update({key.upper(): value for key, value in part.items()})
                components[(component["TARIFF_ENTRY_ID"], component["COMPONENT_NO"])] = component
    return entries, components                                                                         # PK 로 찾을 수 있는 복원 행


# ==============================================================
# 영역 하나를 Oracle 과 대조: 항목별 (이름, 일치 여부, 상세) 목록 반환
# ==============================================================
def verify_territory(cursor, set_node: dict, code_nodes: list[dict], binds: dict) -> list[tuple[str, bool, str]]:
    sql = _mapper()                                                                                    # 검증용 SQL 문장 사전
    results = []                                                                                       # (항목, 일치, 상세)

    def check(item: str, ok: bool, detail: str = "") -> None:
        results.append((item, bool(ok), detail))                                                       # 항목 결과 기록

    entries, components = read_back(set_node, code_nodes)                                              # 노드에서 읽은 행 (검증 전용 복원)
    raw_entries = {row["TARIFF_ENTRY_ID"]: row for row in _rows(cursor, sql["raw_entry"], binds)}      # Oracle 원본 세율 (PK 로 색인)
    raw_components = {(row["TARIFF_ENTRY_ID"], row["COMPONENT_NO"]): row                               # Oracle 원본 구성 요소
                      for row in _rows(cursor, sql["raw_component"], binds)}
    totals = _counts(_rows(cursor, sql["entry_totals"], binds)[0])                                     # Oracle 이 센 세율 집계
    comp_totals = _counts(_rows(cursor, sql["component_totals"], binds)[0])                            # Oracle 이 센 구성 요소 집계

    # ---------- X1. 건수: Oracle 집계 = 원본 행 수 = 복원 행 수 = 노드 속성 합 ----------
    check("X1 세율 건수", totals["ENTRY_COUNT"] == len(raw_entries) == len(entries) == set_node["entry_count"]
          == sum(node["entry_count"] for node in code_nodes),
          f"Oracle {totals['ENTRY_COUNT']:,} · 복원 {len(entries):,}")
    check("X1 구성 요소 건수", comp_totals["COMPONENT_COUNT"] == len(raw_components) == len(components)
          == set_node["component_count"] == sum(node["component_count"] for node in code_nodes),
          f"Oracle {comp_totals['COMPONENT_COUNT']:,} · 복원 {len(components):,}")
    check("X1 세번 노드 수", totals["CODE_COUNT"] == len(code_nodes) == len({node["tariff_code_key"] for node in code_nodes}),
          f"Oracle 세번 {totals['CODE_COUNT']:,} · 노드 {len(code_nodes):,}")

    # ---------- X2. PK: 중복 없음, 집합 일치, 노드의 entry_ids 와 일치 ----------
    check("X2 세율 PK 고유", totals["ENTRY_COUNT"] == totals["DISTINCT_PK"] and len(raw_entries) == totals["DISTINCT_PK"])
    check("X2 세율 PK 집합", set(raw_entries) == set(entries), f"누락 {len(set(raw_entries) - set(entries))} · 초과 {len(set(entries) - set(raw_entries))}")
    check("X2 구성 PK 집합", set(raw_components) == set(components),
          f"누락 {len(set(raw_components) - set(components))} · 초과 {len(set(components) - set(raw_components))}")
    node_ids = [entry_id for node in code_nodes for entry_id in node["entry_ids"]]                     # 노드 속성에 적힌 세율 PK 전체
    check("X2 노드 entry_ids", len(node_ids) == len(set(node_ids)) and set(node_ids) == set(raw_entries))

    # ---------- X3. 모든 컬럼 값: 원본 행 = 복원 행 (세율) ----------
    bad_entry = [key for key, raw in raw_entries.items() if entries.get(key) != raw]                   # 컬럼 하나라도 다른 세율 PK
    check("X3 세율 전 컬럼 값", not bad_entry, f"불일치 {len(bad_entry)}건" + (f" 예: {bad_entry[:3]}" if bad_entry else ""))

    # ---------- X4. 구성 요소 전 컬럼 값 (구성 번호·세율 요소 포함) ----------
    bad_component = [key for key, raw in raw_components.items() if components.get(key) != raw]
    check("X4 구성 요소 전 컬럼 값", not bad_component, f"불일치 {len(bad_component)}건" + (f" 예: {bad_component[:3]}" if bad_component else ""))

    # ---------- X5. 세율·구성 수치: Oracle 이 합한 값 = 복원 값 합 (정확한 Decimal) ----------
    def total(rows, column) -> Decimal:
        return sum((Decimal(row[column]) for row in rows if row[column] is not None), Decimal(0))      # NULL 제외 합

    check("X5 기본가격 합계", total(entries.values(), "BASE_PRICE_AMT") == Decimal(totals["BASE_PRICE_SUM"] or 0))
    check("X5 행번호 합계", total(entries.values(), "ROW_NO") == Decimal(totals["ROW_NO_SUM"] or 0))
    check("X5 세율(%) 합계", total(components.values(), "RATE_PERCENT") == Decimal(comp_totals["RATE_PERCENT_SUM"] or 0))
    check("X5 단위금액 합계", total(components.values(), "UNIT_AMT") == Decimal(comp_totals["UNIT_AMT_SUM"] or 0))
    check("X5 기준수량 합계", total(components.values(), "BASE_QTY") == Decimal(comp_totals["BASE_QTY_SUM"] or 0))

    # ---------- X6. 유효기간·값 있음 건수: Oracle COUNT(col) = 복원 행의 값 있음 건수 ----------
    count = lambda rows, column: sum(1 for row in rows if row[column] is not None)                     # 값이 있는 행 수
    pairs = [("VALID_START_DATE", "VALID_START_NOT_NULL"), ("VALID_END_DATE", "VALID_END_NOT_NULL"), ("HS6_CD", "HS6_NOT_NULL"),
             ("BASE_PRICE_AMT", "BASE_PRICE_NOT_NULL"), ("RATE_EXPRESSION", "EXPRESSION_NOT_NULL")]    # (컬럼, Oracle 집계 이름)
    check("X6 세율 값 있음 건수", all(count(entries.values(), column) == totals[name] for column, name in pairs),
          ", ".join(f"{column} {totals[name]:,}" for column, name in pairs))
    check("X6 구성 값 있음 건수", count(components.values(), "RATE_PERCENT") == comp_totals["RATE_PERCENT_NOT_NULL"]
          and count(components.values(), "UNIT_AMT") == comp_totals["UNIT_AMT_NOT_NULL"]
          and count(components.values(), "CONDITION_TEXT") == comp_totals["CONDITION_NOT_NULL"])

    # ---------- X7. 세율 종류별 건수와 노드의 rate_kind_cds ----------
    oracle_kinds = {row["RATE_KIND_CD"]: row["TOTAL"] for row in map(_counts, _rows(cursor, sql["rate_kind_counts"], binds))}  # Oracle 종류별 건수
    restored_kinds = {}                                                                                # 복원 행의 종류별 건수

    for row in entries.values():
        restored_kinds[row["RATE_KIND_CD"]] = restored_kinds.get(row["RATE_KIND_CD"], 0) + 1
    node_kinds = {kind for node in code_nodes for kind in node["rate_kind_cds"]}                       # 노드 속성에 적힌 종류 합집합
    check("X7 세율 종류별 건수", oracle_kinds == restored_kinds and node_kinds == {k for k in oracle_kinds if k},
          f"종류 {len(oracle_kinds)}개")

    # ---------- X8. 세번·HS6 검색 속성: 노드 속성 = 원본 행 ----------
    expected_hs6 = {}                                                                                  # 세번 -> 원본의 HS6 집합

    for row in raw_entries.values():
        expected_hs6.setdefault(row["HS_CD"], set())

        if row["HS6_CD"]:
            expected_hs6[row["HS_CD"]].add(row["HS6_CD"])
    check("X8 세번·HS6 속성", all(set(node["hs6_cds"]) == expected_hs6.get(node["hs_cd"]) for node in code_nodes)
          and set(expected_hs6) == {node["hs_cd"] for node in code_nodes})

    # ---------- X9. 감사 컬럼 제외 확인 ----------
    check("X9 감사 컬럼 없음", not any(name.startswith(("CREATE_", "UPDATE_")) for name in set_node["entry_columns"] + set_node["component_columns"]))
    return results                                                                                     # 항목별 검증 결과
