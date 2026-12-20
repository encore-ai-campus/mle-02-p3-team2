-- simple_project · select_plan_bundle · 실제 값을 넣은 실행 쿼리 (2026-12-20 사용자가 읽기 전용으로 실행한 복사 실행용 문장. 결과는 simple_project 상세설계 3.2.1절)
-- 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT)이며 데이터를 바꾸지 않는다.
-- 접속 정보는 포함하지 않는다. SQL Developer 등 읽기 전용 세션에서 실행한다.

-- ============================================================================
-- 조회명 : select_plan_bundle (복사 실행용)
-- 값     : TERRITORIES_JSON = '["KOR"]'  (분류 + 관세율 질문에서 한국 수입을 물은 경우)
--          근거: 질문 분석의 수입국 값 체계. 기대: 원천 행에 [실측 12-19] 의 한국 관세율 원천 20261211_000005 포함
-- 구분   : 복사 실행용. [실행 12-20] 사용자가 읽기 전용으로 실행 (결과는 바로 아래 표)
-- ============================================================================
SELECT 'USAGE'                     AS ROW_TYPE,                        -- 행 종류: 사용 판정
       U.SOURCE_ARTIFACT_ID        AS SOURCE_ARTIFACT_ID,              -- 원천 파일 ID
       U.DATA_KIND_CD              AS DATA_KIND_CD,                    -- 데이터 종류
       U.USAGE_NO                  AS USAGE_NO,                        -- 판정 순번
       U.LOAD_STATE_CD             AS LOAD_STATE_CD,                   -- 적재 상태
       U.DATA_USAGE_CD             AS DATA_USAGE_CD,                   -- 사용 판정
       A.RELEASE_KEY               AS RELEASE_KEY,                     -- 배포 키
       A.SOURCE_AS_OF              AS SOURCE_AS_OF,                    -- 원천 기준일
       T.SQL_ALLOWED               AS SQL_ALLOWED,                     -- SQL 허용
       T.RAG_ALLOWED               AS RAG_ALLOWED,                     -- RAG 허용
       T.EMBEDDING_ALLOWED         AS EMBEDDING_ALLOWED,               -- 임베딩 허용
       CAST(NULL AS VARCHAR2(10))  AS TERRITORY_CODE                   -- (원천 행에서만 사용)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T
  ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
 AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X
                   WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
UNION ALL
SELECT 'TARIFF_ARTIFACT',                                              -- 행 종류: 영역별 관세율 원천
       A.SOURCE_ARTIFACT_ID,
       NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
       T.TERRITORY_CD                                                  -- 관세 영역 코드
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T
CROSS JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A
WHERE T.TERRITORY_CD IN (SELECT X.CODE FROM JSON_TABLE('["KOR"]', '$[*]' COLUMNS (CODE VARCHAR2(10) PATH '$')) X)
  AND EXISTS (SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E
              WHERE E.IMPORT_CUSTOMS_TERRITORY_KIND_CD = T.TERRITORY_KIND_CD
                AND E.IMPORT_CUSTOMS_TERRITORY_ID = T.TERRITORY_ID AND E.SOURCE_ARTIFACT_ID = A.SOURCE_ARTIFACT_ID)
;
