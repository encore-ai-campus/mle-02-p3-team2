-- =====================================================================
-- [제안·미실행] Oracle Text 시험 인덱스용 스키마 소유자 권한 (CTXAPP 부여 뒤에도 ORA-01031 일 때)
-- 실행 계정: ADMIN (SQL Developer 등에서 "스크립트 실행"). 사용자 승인 후에만 실행한다.

-- 근거(2026-12-19 읽기 전용 조회):
--   * ACADEMY_USER 에 CTXAPP 가 부여된 뒤에도 145 의 청크 인덱스 생성이 같은 오류로 실패했다.
--       ORA-29855 / ORA-20000 / DRG-50857 (drvxtab.create_index_tables) / ORA-01031
--     DRG-50857 은 인덱스 보조 테이블(DR$<인덱스명>$I 등)을 만드는 단계다.
--   * 보조 테이블은 인덱스 소유 스키마(TRADE_COMPLIANCE_ASSISTANT)에 만들어진다.
--     ACADEMY_USER 는 CREATE ANY TABLE 을 가졌지만, 이 스키마 자체(NO AUTHENTICATION 사용자)에는
--     시스템 권한과 역할이 하나도 없다 (DBA_SYS_PRIVS·DBA_ROLE_PRIVS 조회 결과 0건). 테이블스페이스 DATA 쿼터는 무제한이다.
--   * 따라서 원인 후보는 소유 스키마의 CREATE TABLE 권한 부재다. 실제 원인은 부여 후 재시도로만 확인된다.
-- 부여하지 않는 것: DBA, CREATE ANY TABLE, 다른 스키마 권한, CTXSYS 소유 객체 권한. 로그인 가능 여부는 바꾸지 않는다.
-- 이 권한이 부족하다는 다른 오류(예: CREATE SEQUENCE)가 나오면 그 권한만 별도 승인으로 추가한다.
-- 되돌리기: 149_proposed_text_index_owner_revoke.sql (시험이 끝난 뒤 실행)
-- =====================================================================

GRANT CREATE TABLE TO TRADE_COMPLIANCE_ASSISTANT;

-- 확인
SELECT GRANTEE, PRIVILEGE FROM DBA_SYS_PRIVS WHERE GRANTEE = 'TRADE_COMPLIANCE_ASSISTANT';
