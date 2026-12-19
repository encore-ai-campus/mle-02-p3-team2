-- =====================================================================
-- [제안·미실행] 148 로 부여한 스키마 소유자 권한 회수
-- 실행 계정: ADMIN. 시험 인덱스를 147 로 지운 뒤 실행한다.
-- =====================================================================

REVOKE CREATE TABLE FROM TRADE_COMPLIANCE_ASSISTANT;

-- 확인 (조회 결과가 없어야 한다)
SELECT GRANTEE, PRIVILEGE FROM DBA_SYS_PRIVS WHERE GRANTEE = 'TRADE_COMPLIANCE_ASSISTANT';
