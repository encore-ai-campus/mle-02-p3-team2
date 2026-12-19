-- =====================================================================
-- [제안·미실행] Oracle Text 시험 인덱스 생성 (한국어 렉서)
-- 실행 계정: ACADEMY_USER (사용자 승인 후). 대상 스키마: TRADE_COMPLIANCE_ASSISTANT

-- * 새 인덱스만 만든다. 기존 테이블 데이터·컬럼·기존 인덱스(벡터 인덱스 포함)는 바꾸지 않는다.
-- * 인덱스 이름은 기존 IDX_TCA_* 와 겹치지 않는다(2026-12-19 확인). IF NOT EXISTS 로 재실행해도 안전하다.
-- * 동기화는 MANUAL 이다: 시험 중 원본이 바뀌지 않으며 백그라운드 동기화가 필요 없다.
-- * CONTEXT 인덱스는 같은 스키마에 DR$<인덱스명>$I 등 보조 테이블을 자동으로 만든다(시스템 객체, 삭제하면 함께 사라진다).
-- * 되돌리기: 147_proposed_text_index_test_drop.sql
-- * 렉서는 시스템 선호 CTXSYS.JSONREST_KOREAN_LEXER(KOREAN_MORPH_LEXER) 를 사용한다. 이 이름이 거부되면
--   (ORA-20000 등) CTXAPP 를 받은 뒤 아래 [대안]으로 자체 선호를 만든다.
-- * 비교 범위: 청크는 CHUNK_BODY 만, HS 품명은 NM_KO 만 색인한다(규정 위치·상위 호 품명·영문명은 색인하지 않음).
-- =====================================================================

-- (1) 청크 본문
CREATE INDEX IF NOT EXISTS TRADE_COMPLIANCE_ASSISTANT.IDX_TCA_DOC_SEM_CHUNK_BODY_TXT
    ON TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK (CHUNK_BODY)
    INDEXTYPE IS CTXSYS.CONTEXT
    PARAMETERS ('LEXER CTXSYS.JSONREST_KOREAN_LEXER SYNC (MANUAL)');

-- (2) HS 품명 (한글명)
CREATE INDEX IF NOT EXISTS TRADE_COMPLIANCE_ASSISTANT.IDX_TCA_HS_CD_NM_KO_TXT
    ON TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD (NM_KO)
    INDEXTYPE IS CTXSYS.CONTEXT
    PARAMETERS ('LEXER CTXSYS.JSONREST_KOREAN_LEXER SYNC (MANUAL)');

-- [대안] 시스템 선호가 거부될 때만 (CTXAPP 필요). 선호는 ACADEMY_USER 소유로 만들어진다.
-- BEGIN
--     CTX_DDL.CREATE_PREFERENCE('TCA_KO_LEXER', 'KOREAN_MORPH_LEXER');
-- END;
-- /
-- 위 선호를 만든 뒤 PARAMETERS 의 렉서 이름을 TCA_KO_LEXER 로 바꿔 (1)(2)를 다시 실행한다.
-- 되돌릴 때는 BEGIN CTX_DDL.DROP_PREFERENCE('TCA_KO_LEXER'); END; / 도 함께 실행한다.
