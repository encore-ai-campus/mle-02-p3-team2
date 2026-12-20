// simple_project_graph · select_sources · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:52)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 출처 표시 정보
MATCH (s:TCA_SOURCE)
WHERE s.rag_allowed = 1 OR s.sql_allowed = 1
RETURN s.source_key AS source_key, s.source_title AS source_title, s.provider_nm AS provider_name,
       s.source_url AS source_url, s.attribution_text AS attribution_text, s.display_notice AS display_notice
;
