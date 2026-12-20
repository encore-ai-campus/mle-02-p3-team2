// simple_project_graph · hs_hierarchy · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:11)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 4. HS 계층: 적힌 코드에서 하위 코드로 내려가 그 코드로 결정한 사례를 찾는다
MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})
WHERE top.hs_code IN ['3304'] AND top.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
WHERE all(n IN nodes(path) WHERE n.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'])
MATCH (c)<-[:TCA_DECIDED_AS]-(i:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN ['20261211_000017']
RETURN [n IN nodes(path) | n.hs_code] AS codes, c.nm_ko AS name, i.item_key AS item,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [n IN nodes(path) | n.source_artifact_id] + [lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT 10
;
