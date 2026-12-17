// 무역 GraphRAG 의 고정 탐색 4종과 대조용 문장 (호출 ID: trade_graph_repository.<name>)
// 조회만 있다. LLM 은 Cypher 를 만들지 않고 아래 문장에 파라미터만 넣는다.
// $decision_sources / $rule_sources / $code_sources: 현재 데이터 사용 정책이 그래프에 허용한 원천 파일 ID.
// 경로의 시작·중간·끝 노드 가운데 원천이 있는 노드는 모두 허용 목록에 있어야 한다 (TCA_HS6·TCA_PRIOR_REF 는 원천이 없다).

// 1. 재변경 후보: 같은 종전공문을 인용한 결정(후보), 또는 원천에 후속 결정으로 기록된 결정
// name: reclassification
MATCH (a:TCA_DECISION)
WHERE a.entry_no IN $entries AND a.source_artifact_id IN $decision_sources
CALL (a) {
    MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
    WHERE b <> a AND b.source_artifact_id IN $decision_sources
    RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT p.ref_key) AS shared
    UNION
    MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
    WHERE b.source_artifact_id IN $decision_sources
    RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
}
RETURN a.entry_no AS start_entry, toString(a.published_on) AS start_date, via, shared,
       b.decision_id AS decision_id, b.entry_no AS entry_no, toString(b.published_on) AS published_on,
       [a.source_artifact_id, b.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// 2. 동일 HS6 로 결정된 다른 사례
// name: same_hs6
MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {code_role: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
      <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {code_role: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
WHERE a.entry_no IN $entries AND b <> a
  AND all(n IN [a, i, j, b] WHERE n.source_artifact_id IN $decision_sources)
RETURN a.entry_no AS start_entry, h.hs6_code AS hs6, i.item_key AS start_item, j.item_key AS item,
       b.decision_id AS decision_id, b.entry_no AS entry_no, toString(b.published_on) AS published_on,
       [a.source_artifact_id, i.source_artifact_id, j.source_artifact_id, b.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// 3. 같은 통칙·주를 인용한 결정. 규정은 질문에 적힌 것($locators) 또는 시작 결정이 인용한 것
// name: same_rule
MATCH (r:TCA_RULE)
WHERE r.source_artifact_id IN $rule_sources
  AND (r.source_locator IN $locators
       OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r)
                   WHERE s.entry_no IN $entries AND s.source_artifact_id IN $decision_sources })
MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)
WHERE b.source_artifact_id IN $decision_sources AND NOT b.entry_no IN $entries
RETURN r.location_key AS rule_key, r.source_locator AS rule, b.decision_id AS decision_id, b.entry_no AS entry_no,
       toString(b.published_on) AS published_on, [r.source_artifact_id, b.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// 4. HS 계층: 적힌 코드에서 하위 코드로 내려가 그 코드로 결정한 사례를 찾는다
// name: hs_hierarchy
MATCH (top:TCA_HS_CODE {scheme: 'KOREAN_HSK'})
WHERE top.hs_code IN $codes AND top.source_artifact_id IN $code_sources
MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
WHERE all(n IN nodes(path) WHERE n.source_artifact_id IN $code_sources)
MATCH (c)<-[:TCA_DECIDED_AS]-(i:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
WHERE i.source_artifact_id IN $decision_sources AND b.source_artifact_id IN $decision_sources
RETURN [n IN nodes(path) | n.hs_code] AS codes, c.name_ko AS name, i.item_key AS item,
       b.decision_id AS decision_id, b.entry_no AS entry_no, toString(b.published_on) AS published_on,
       [n IN nodes(path) | n.source_artifact_id] + [i.source_artifact_id, b.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit
