// simple_project_graph · select_decision_ids_by_entry · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:08)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 질문이 지정한 연번의 결정 ID
MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
WHERE d.notice_entry_no IN [617] AND l.source_artifact_id IN ['20261211_000017']
RETURN d.decision_id AS classification_decision_id, d.notice_entry_no AS notice_entry_no
ORDER BY notice_entry_no
;
