-- 154 세관장 확인 요건 1차 구조 지우기 (2026-12-22 사용자 지시: 승계 규칙 구조로 다시 만들기 전에 옛 객체만 지움)
-- 대상 4개만: 옛 TCA_CSTM_CFRM(HS_CD 칸이 있는 1차 표), 옛 TCA_CSTM_CFRM_CHK(CSTM_CFRM_CHK_ID 칸이 있는 1차 표), SEQ_TCA_CSTM_CFRM, SEQ_TCA_CSTM_CFRM_CHK
-- 2차 구조가 같은 이름(TCA_CSTM_CFRM, TCA_CSTM_CFRM_CHK, SEQ_TCA_CSTM_CFRM)을 다시 쓰므로, 손으로 돌리지 말고 적재 도구의 --drop-old 로 실행한다.
--   도구는 USER_TAB_COLUMNS 로 1차 표인지 확인한 객체만 지우고, 2차 표면 건너뛴다(다시 돌려도 안전).
-- 지우는 데이터는 수집 파일에서 다시 만들 수 있다. 출처 행·공통코드·다른 테이블·Neo4j 는 건드리지 않는다.
-- 권한: DROP SEQUENCE 는 ACADEMY_USER 권한으로 안 된다 (2026-12-22 PC 실행에서 ORA-01031). 시퀀스는 스키마 주인 계정(TRADE_COMPLIANCE_ASSISTANT)으로 지운다.
DROP TABLE TRADE_COMPLIANCE_ASSISTANT.TCA_CSTM_CFRM PURGE;
DROP TABLE TRADE_COMPLIANCE_ASSISTANT.TCA_CSTM_CFRM_CHK PURGE;
DROP SEQUENCE TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_CSTM_CFRM;
DROP SEQUENCE TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_CSTM_CFRM_CHK;
