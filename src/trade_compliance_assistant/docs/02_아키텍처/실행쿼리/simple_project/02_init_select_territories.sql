-- simple_project · select_territories · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:17:29)
-- 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
-- 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

-- 수입국이 될 수 있는 관세 영역. 국제 공통 품목분류 영역(GLOBAL)은 수입국이 아니라 제외한다.
SELECT TERRITORY_CD AS TERRITORY_CODE, NM_KO AS NAME_KO, NM_EN AS NAME_EN
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY
WHERE TERRITORY_KIND_CD <> 'GLOBAL'
ORDER BY TERRITORY_CD
;
