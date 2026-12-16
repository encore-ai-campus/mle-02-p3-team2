-- 128 [ADMIN 이 실행] 채번 함수 실행 권한 부여
-- 2026-12-15 작성. 이번 단계에서는 실행하지 않았고 ADMIN 사용도 승인되지 않았다. 별도 승인 후 관리자가 실행한다.
-- 사유: 함수 소유자 TRADE_COMPLIANCE_ASSISTANT 는 접속할 수 없는 계정(NO AUTHENTICATION)이라 ACADEMY_USER 가 EXECUTE 를
--       스스로 부여할 수 없다. 스키마 한정 권한을 쓴다 (01_create_schema_admin.sql 의 방식과 같다).
GRANT EXECUTE ANY PROCEDURE ON SCHEMA TRADE_COMPLIANCE_ASSISTANT TO ACADEMY_USER;

-- 선택 (권장): 전역 CREATE ANY PROCEDURE 는 다른 프로젝트 스키마에도 객체를 만들 수 있어 넓다. 함수 생성이 끝나면 스키마 한정으로 바꾼다.
-- GRANT CREATE ANY PROCEDURE ON SCHEMA TRADE_COMPLIANCE_ASSISTANT TO ACADEMY_USER;
-- REVOKE CREATE ANY PROCEDURE FROM ACADEMY_USER;

-- Private Synonym 은 만들지 않는다. 호출은 TRADE_COMPLIANCE_ASSISTANT.FN_GET_BIZ_ID('<테이블>') 로 스키마를 붙인다.
-- (FN_GET_BIZ_ID 라는 이름은 다른 프로젝트 스키마에도 생길 수 있어 ACADEMY_USER 의 동의어가 충돌할 수 있다.)
