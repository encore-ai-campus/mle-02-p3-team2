// 골든셋 구축 도구 전용 Cypher Mapper (Neo4j, 호출 ID: golden_dataset_repository.<name>) — 읽기(MATCH/RETURN)만 있고 그래프를 바꾸지 않는다.
// 정답은 Oracle 에서 계산하고, 이 파일의 조회는 그 관계가 그래프에도 있는지 확인하는 용도다.

// name: count_nodes
// 결정 사례 노드와 관계 종류별 건수 (적재 상태 확인)
MATCH (d:TCA_DECISION)
RETURN count(d) AS decisions

// name: select_prior_links
// 결정과 인용 종전공문 키 (재변경 후보 탐색의 입력 관계)
MATCH (d:TCA_DECISION)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)
RETURN d.notice_entry_no AS entry_no, coalesce(p.ref_no, p.ref_key) AS ref_key
ORDER BY entry_no, ref_key

// name: select_replaced
// 원천에 후속 결정으로 기록된 결정 쌍
MATCH (a:TCA_DECISION)-[:TCA_REPLACED_BY]->(b:TCA_DECISION)
RETURN a.notice_entry_no AS from_entry, b.notice_entry_no AS to_entry
ORDER BY from_entry, to_entry

// name: select_decided_hs6
// 판정(DECIDED) 품목의 HS6 와 결정 연번 (같은 HS6 결정 탐색의 입력 관계)
MATCH (d:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
RETURN d.notice_entry_no AS entry_no, h.hs6_code AS hs6
ORDER BY entry_no, hs6

// name: select_rule_cites
// 결정이 인용한 통칙·주 (같은 규정 인용 결정 탐색의 입력 관계)
MATCH (d:TCA_DECISION)-[:TCA_CITES_RULE]->(r:TCA_RULE)
RETURN d.notice_entry_no AS entry_no, r.source_locator AS rule
ORDER BY entry_no, rule

// name: select_hs_descendants
// 한국 HSK 코드에서 하위 코드로 내려가 그 코드로 판정한 결정 (HS 계층 탐색의 입력 관계)
MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})
WHERE top.hs_code IN $codes
MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
MATCH (c)<-[:TCA_DECIDED_AS]-(:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
RETURN top.hs_code AS top_code, c.hs_code AS code, b.notice_entry_no AS entry_no
ORDER BY top_code, entry_no

// name: select_tariff_rates
// 한국 관세율 묶음의 HS6 별 세번 노드와 세율 JSON (그래프 패키지가 읽는 값과 Oracle 값을 대조한다)
MATCH (s:TCA_TARIFF_SET {territory_cd: 'KOR'})
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})-[:TCA_IN_HS6]->(h:TCA_HS6)
WHERE h.hs6_code IN $hs6_list
RETURN h.hs6_code AS hs6, t.hs_cd AS national_code, t.rates_json AS rates_json
ORDER BY hs6, national_code

// name: select_rule_entries
// 특정 통칙·주를 인용한 결정 연번 (같은 규정 인용 결정 탐색의 정답 대조)
MATCH (d:TCA_DECISION)-[:TCA_CITES_RULE]->(r:TCA_RULE {source_locator: $rule})
RETURN d.notice_entry_no AS entry_no
ORDER BY entry_no
