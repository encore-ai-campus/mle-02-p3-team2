// simple_project_graph · select_hs_headings · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:56)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 기준일에 유효한 한국 HSK 판본의 HS 6자리 품명과 4자리 호 품명
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] }
WITH e
ORDER BY CASE WHEN '20261220' >= e.valid_start_date AND '20261220' <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (c:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE c.level = 6 AND c.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
OPTIONAL MATCH (h:TCA_HS_CODE {hs_code: substring(c.hs_code, 0, 4)})-[:TCA_IN_EDITION]->(e)
WHERE h.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
RETURN c.hs_code AS hs_code, c.nm_ko AS name_ko, c.nm_en AS name_en, h.nm_ko AS heading_name_ko,
       e.edition_label AS edition_label, e.valid_end_date AS edition_end_date
ORDER BY hs_code
;
