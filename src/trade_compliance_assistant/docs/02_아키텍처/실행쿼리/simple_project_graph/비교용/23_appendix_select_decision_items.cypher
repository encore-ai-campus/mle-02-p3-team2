// simple_project_graph · select_decision_items · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:13)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

MATCH (d:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
WHERE d.decision_id IN ['20261211_000376', '20261211_000187', '20261211_000183', '20261211_000646', '20261211_000620']
RETURN d.decision_id AS classification_decision_id, i.cd_role_cd AS code_role_code, i.hs_cd_raw AS hs_code_raw,
       i.hs6_cd AS hs6_code, i.current_match_cd AS current_match_code
ORDER BY classification_decision_id, i.item_no
;
