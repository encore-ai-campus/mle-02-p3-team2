// simple_graph · reclassification · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:11:35)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 1. 재변경 후보: 같은 종전공문을 인용한 결정(후보), 또는 원천에 후속 결정으로 기록된 결정
MATCH (a:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
WHERE a.notice_entry_no IN [176] AND la.source_artifact_id IN ['20261211_000017']
CALL (a) {
    MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
    WHERE b <> a
    RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT coalesce(p.ref_label, p.ref_key)) AS shared
    UNION
    MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
    RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
}
MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN ['20261211_000017']
RETURN a.notice_entry_no AS start_entry, a.published_on AS start_date, via, shared,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [la.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT 10
;
