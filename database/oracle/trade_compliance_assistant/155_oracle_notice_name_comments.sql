-- 155 고시 이름 코멘트 맞춤 (2026-12-22 사용자 지시): 화면·문서와 같은 "관세청 품목분류 고시"로 바꾼다.
-- 대상 4개: TCA_CLSF_DCSN 테이블 코멘트와 PUBLISHED_ON·NOTICE_ENTRY_NO·DCSN_REF_NO 컬럼 코멘트.
-- 코멘트만 바꾼다. 테이블 구조·데이터·컬럼 이름은 건드리지 않는다.
-- 고시 번호는 바뀔 수 있어 테이블 코멘트에 넣지 않는다.
-- 실행: ACADEMY_USER (COMMENT ANY TABLE 스키마 권한). COMMENT 는 DDL 이라 암묵적으로 커밋한다. 다시 돌려도 안전하다.
--   apply_ddl.py 는 CREATE·ALTER 문만 받으므로 SQL 도구에서 직접 실행한다.
-- 원복: 차례로 '품목분류 결정 정보(관세청 분류 고시)', '고시일', '고시 별표 연번', '고시·결정 번호' 로 바꿔 다시 실행한다.

COMMENT ON TABLE TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN IS '관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」 별표)';
COMMENT ON COLUMN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN.PUBLISHED_ON IS '관세청 품목분류 고시일';
COMMENT ON COLUMN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN.NOTICE_ENTRY_NO IS '관세청 품목분류 고시 별표 연번';
COMMENT ON COLUMN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN.DCSN_REF_NO IS '관세청 품목분류 고시·결정 번호';
