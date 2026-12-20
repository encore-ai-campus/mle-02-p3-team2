-- simple_project · select_schema_check · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:29)
-- 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
-- 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

SELECT COUNT(*) AS TABLE_COUNT
FROM ALL_TABLES
WHERE OWNER = 'TRADE_COMPLIANCE_ASSISTANT' AND TABLE_NAME IN ('TCA_DOC_SEM_CHUNK', 'TCA_TARIFF_ENTRY')
;
