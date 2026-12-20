// simple_graph · select_decisions · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:11:31)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 결정 사례 본문과 원천
MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
WHERE d.decision_id IN ['20261211_000376', '20261211_000187', '20261211_000183', '20261211_000646', '20261211_000620'] AND l.source_artifact_id IN ['20261211_000017']
MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
MATCH (doc:TCA_DOC {doc_id: l.doc_id})
RETURN d.decision_id AS classification_decision_id, d.notice_entry_no AS notice_entry_no, d.item_nm AS item_name,
       d.dcsn_ref_no AS decision_ref_no, d.published_on AS published_on, d.meeting_label AS meeting_label,
       d.agency_nm AS agency_name, d.dcsn_status_cd AS decision_status_code, d.status_changed_on AS status_changed_on,
       d.successor_entry_raw AS successor_entry_raw, d.heading_result_cd AS heading_result_code,
       d.review_state AS review_state, d.goods_desc AS goods_description, d.dcsn_reason AS decision_reason,
       l.source_locator AS source_locator, substring(l.body, 0, 32000) AS location_body,
       s.source_key AS source_key, doc.canonical_url AS canonical_url
;
