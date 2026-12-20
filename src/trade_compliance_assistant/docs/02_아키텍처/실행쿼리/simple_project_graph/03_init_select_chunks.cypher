// simple_project_graph · select_chunks · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:53)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 검색 대상 청크 (정책이 허용한 원천만). 첫 위치·끝 위치, 청크 시작 오프셋을 포함하는 최상위 단위(결정·규정)와 그 결정
MATCH (c:TCA_CHUNK)-[:TCA_OF_DOC]->(d:TCA_DOC)
MATCH (c)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
WHERE (d.doc_kind = 'CLASSIFICATION_DECISION' AND f.source_artifact_id IN ['20261211_000017'])
   OR (d.doc_kind = 'CLASSIFICATION_RULE' AND f.source_artifact_id IN ['20261211_000018'])
MATCH (c)-[:TCA_CHUNK_ENDS_AT]->(l:TCA_LOC)
MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
OPTIONAL MATCH (u:TCA_LOC {doc_id: c.doc_id})
WHERE u.loc_kind IN ['SECTION', 'ARTICLE'] AND u.parent_loc_no IS NULL
  AND c.start_offset >= u.start_offset AND c.start_offset < u.end_offset
OPTIONAL MATCH (e:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(u) WHERE d.doc_kind = 'CLASSIFICATION_DECISION'
RETURN c.chunk_id AS chunk_id, c.sem_chunk_no AS chunk_no, d.doc_kind AS document_kind, s.source_key AS source_key,
       d.canonical_url AS canonical_url, c.chunk_body AS chunk_body, f.source_locator AS first_locator,
       l.source_locator AS last_locator, u.source_locator AS unit_locator, e.decision_id AS classification_decision_id,
       f.source_artifact_id AS source_artifact_id
ORDER BY d.doc_id, c.sem_chunk_no
;
