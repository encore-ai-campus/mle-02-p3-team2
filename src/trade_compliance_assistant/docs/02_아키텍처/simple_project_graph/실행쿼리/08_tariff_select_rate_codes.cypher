// simple_project_graph · select_rate_codes · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:07)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 관세율: 영역별 관세율 묶음의 HS6 세번 노드(세율 JSON 속성)와 묶음 상수, 출처·품명
MATCH (s:TCA_TARIFF_SET)
WHERE s.territory_cd IN ['KOR'] AND s.source_artifact_id IN ['20261211_000005']
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})-[:TCA_IN_HS6]->(h:TCA_HS6)
WHERE h.hs6_code IN ['330499']
MATCH (a:TCA_ARTIFACT {source_artifact_id: s.source_artifact_id})-[:TCA_FROM_SOURCE]->(src:TCA_SOURCE)
OPTIONAL MATCH (t)-[:TCA_RATE_FOR]->(c:TCA_HS_CODE)
WHERE c.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
RETURN s.territory_cd AS territory_code, h.hs6_code AS hs6_code, t.hs_cd AS hs_code, t.rates_json AS rates_json,
       s.code_names_json AS code_names_json, s.entry_constants_json AS entry_constants_json,
       s.component_constants_json AS component_constants_json, s.source_artifact_id AS source_artifact_id,
       a.file_nm AS file_name, a.source_as_of AS source_as_of, src.source_key AS source_key,
       c.nm_ko AS name_ko, c.nm_en AS name_en
ORDER BY hs_code
;
