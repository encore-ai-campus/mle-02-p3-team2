-- =====================================================================
-- [제안·미실행] 전문 검색(Oracle Text) 시험 인덱스용 권한 부여
-- 실행 계정: ADMIN (SQL Developer 등에서 "스크립트 실행"). 사용자 승인 전에는 실행하지 않는다.

-- 배경: ACADEMY_USER 는 TRADE_COMPLIANCE_ASSISTANT 스키마에 CREATE ANY INDEX·DROP ANY INDEX·ALTER ANY INDEX(ON SCHEMA)가
--       이미 있다(2026-12-19 USER_SCHEMA_PRIVS 확인). 한국어 렉서(CTXSYS.JSONREST_KOREAN_LEXER, KOREAN_MORPH_LEXER)는 시스템 선호라
--       별도 권한 없이 쓸 수 있을 가능성이 있다. 따라서 권한은 단계별로 최소만 준다.

-- 단계 0 (권장 시작점): 이 스크립트를 실행하지 않고 145 의 인덱스 생성을 먼저 시도한다.
--                        성공하면 권한 부여는 필요 없다. 실패(ORA-01031, ORA-20000, ORA-29855 등)할 때만 아래를 실행한다.
-- 단계 1: CTXAPP 역할 (Oracle Text 사용자용 역할. CTX_DDL 로 선호 생성, CTX_DOC·CTX_QUERY 등 실행 권한 묶음)
-- 단계 2 (선택): 자체 렉서 선호를 만들 때만 필요하며 단계 1 에 포함된다.

-- 부여하지 않는 것: DBA, SELECT ANY DICTIONARY, SELECT_CATALOG_ROLE 추가 부여(이미 기본이 아닌 역할로 부여되어 있음), CREATE ANY INDEX 전역 권한,
--                   CTXSYS 소유 객체 변경 권한.
-- 되돌리기: 144_proposed_text_index_admin_revoke.sql
-- =====================================================================

GRANT CTXAPP TO ACADEMY_USER;

-- 확인
SELECT GRANTEE, GRANTED_ROLE, ADMIN_OPTION FROM DBA_ROLE_PRIVS WHERE GRANTEE = 'ACADEMY_USER' AND GRANTED_ROLE = 'CTXAPP';
