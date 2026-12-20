// simple_project_graph · same_rule · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:10)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 3. 같은 통칙·주를 인용한 결정. 규정은 질문에 적힌 것($locators) 또는 시작 결정이 인용한 것
MATCH (r:TCA_RULE)
WHERE r.source_artifact_id IN ['20261211_000018']
  AND (r.source_locator IN ['해석에 관한 통칙 제3호']
       OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r) WHERE s.notice_entry_no IN [] })
MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN ['20261211_000017'] AND NOT b.notice_entry_no IN []
RETURN r.location_key AS rule_key, r.source_locator AS rule, b.decision_id AS decision_id, b.notice_entry_no AS entry_no,
       b.published_on AS published_on, [r.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT 10
;
