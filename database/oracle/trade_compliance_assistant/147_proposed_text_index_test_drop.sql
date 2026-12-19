-- =====================================================================
-- [제안·미실행] Oracle Text 시험 인덱스 삭제 (원상 복구)
-- 실행 계정: ACADEMY_USER (DROP ANY INDEX ON SCHEMA 사용). 사용자 승인 후 실행한다.

-- * 삭제 대상은 145 에서 만든 시험 인덱스 두 개뿐이다. 보조 테이블(DR$...)은 인덱스와 함께 삭제된다.
-- * 원본 테이블·벡터 인덱스·다른 인덱스는 건드리지 않는다. 인덱스는 파생 데이터라 같은 DDL 로 다시 만들 수 있다.
-- * 저장소의 DROP 승인 원칙에 따라 시험 종료를 보고하고 승인을 받은 뒤 실행한다.
-- =====================================================================

DROP INDEX IF EXISTS TRADE_COMPLIANCE_ASSISTANT.IDX_TCA_DOC_SEM_CHUNK_BODY_TXT;
DROP INDEX IF EXISTS TRADE_COMPLIANCE_ASSISTANT.IDX_TCA_HS_CD_NM_KO_TXT;

-- 자체 선호를 만들었다면 (CTXAPP 사용 시)
-- BEGIN CTX_DDL.DROP_PREFERENCE('TCA_KO_LEXER'); END;
-- /

-- 확인: 남은 시험 인덱스·보조 테이블이 0건이고 원본 행 수가 그대로여야 한다
SELECT COUNT(*) AS TEXT_INDEX_LEFT FROM ALL_INDEXES
WHERE OWNER = 'TRADE_COMPLIANCE_ASSISTANT' AND INDEX_NAME IN ('IDX_TCA_DOC_SEM_CHUNK_BODY_TXT', 'IDX_TCA_HS_CD_NM_KO_TXT');
SELECT COUNT(*) AS DR_TABLE_LEFT FROM ALL_TABLES WHERE OWNER = 'TRADE_COMPLIANCE_ASSISTANT' AND TABLE_NAME LIKE 'DR$IDX_TCA%';
SELECT (SELECT COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK) AS CHUNK_ROWS,
       (SELECT COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD) AS HS_ROWS FROM DUAL;
