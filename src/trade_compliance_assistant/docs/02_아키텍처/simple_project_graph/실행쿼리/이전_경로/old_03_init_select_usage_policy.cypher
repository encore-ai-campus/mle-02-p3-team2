// simple_project_graph · select_usage_policy · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:52)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(u:TCA_USAGE)
MATCH (a)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
RETURN a.source_artifact_id AS source_artifact_id, u.data_kind_cd AS data_kind_cd, u.usage_no AS usage_no,
       u.load_state_cd AS load_state_cd, u.data_usage_cd AS data_usage_cd, a.release_key AS release_key,
       a.source_as_of AS source_as_of, s.sql_allowed AS sql_allowed, s.rag_allowed AS rag_allowed,
       s.embedding_allowed AS embedding_allowed, s.graph_allowed AS graph_allowed
ORDER BY source_artifact_id, data_kind_cd, usage_no
;
