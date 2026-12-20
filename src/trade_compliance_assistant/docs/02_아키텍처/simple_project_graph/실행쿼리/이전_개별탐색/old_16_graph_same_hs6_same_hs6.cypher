// simple_project_graph · same_hs6 · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:10)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 2. 동일 HS6 로 결정된 다른 사례
MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
      <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
WHERE a.notice_entry_no IN [617] AND b <> a
MATCH (a)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE la.source_artifact_id IN ['20261211_000017'] AND lb.source_artifact_id IN ['20261211_000017']
RETURN a.notice_entry_no AS start_entry, h.hs6_code AS hs6, i.item_key AS start_item, j.item_key AS item,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [la.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT 10
;
