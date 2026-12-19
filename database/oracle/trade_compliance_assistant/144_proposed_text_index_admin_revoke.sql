-- =====================================================================
-- [제안·미실행] 143 에서 부여한 전문 검색 시험 권한 회수
-- 실행 계정: ADMIN. 시험 인덱스를 먼저 삭제(147)한 뒤 회수한다.
-- 회수해도 이미 만든 인덱스·선호는 남으므로 삭제가 먼저다.
-- =====================================================================

REVOKE CTXAPP FROM ACADEMY_USER;

-- 확인: 0건이면 회수 완료
SELECT COUNT(*) AS CTXAPP_GRANT_COUNT FROM DBA_ROLE_PRIVS WHERE GRANTEE = 'ACADEMY_USER' AND GRANTED_ROLE = 'CTXAPP';
