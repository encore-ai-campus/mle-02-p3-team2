// simple_project_graph · select_territories · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:51)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 관세 영역 이름
MATCH (t:TCA_TERRITORY)
WHERE t.territory_kind_cd <> 'GLOBAL'
RETURN t.territory_cd AS territory_code, t.nm_ko AS name_ko, t.nm_en AS name_en
ORDER BY territory_code
;
