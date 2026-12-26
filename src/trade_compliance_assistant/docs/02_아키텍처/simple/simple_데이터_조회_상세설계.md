# simple 데이터 조회 상세설계 (Oracle 기본형 RAG)

> **최종 갱신 2026-12-26 (`3a8215ab`).** 파라미터 원문 블록을 현재 소스와 대조했어요. 실행 결과·건수·시간은 문서를 처음 쓸 때(2026-12-19~24)의 기록이에요. 뒤에 더해진 조회와 호출 지점은 [3.90](#390-2026-12-26-기준-추가변경-조회)과 [3.91](#391-select_code_tree-후보-트리의-계층을-db-관계로-한-번에-읽기-2026-12-26-3a8215ab)에 있어요.

`simple` 패키지가 질문 하나를 처리할 때 **어떤 SQL을, 어떤 순서로, 어떤 조건과 값으로 실행하는지**를 실제 소스 기준으로 설명해요. 이 문서만 읽어도 `simple`의 데이터 조회 과정 전체를 이해할 수 있게 썼어요. 네 패키지의 간략한 비교는 [데이터 조회 상세설계 종합 안내](../데이터_조회_상세설계.md)에 있어요.

문서 목차: [한눈에 보기 (데이터 조회 설계)](simple_데이터_조회_설계.md) · [종합 안내](../데이터_조회_상세설계.md) · [simple LangGraph 요약 흐름도](simple_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_LangGraph_상세흐름도.md) · [실제 값 실행 쿼리 파일](실행쿼리/) · [README](../../README.md) · [Oracle RAG 설계](../Oracle_RAG_설계.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [Oracle 테이블 정의서](../../03_데이터베이스/Oracle_테이블_정의서.md) · [평가 검증결과](../../05_평가/평가_검증결과.md)

> 쿼리마다 **언제·목적·입력 값·원문**만 남겼어요. 실제 값을 넣은 쿼리는 [실행쿼리](실행쿼리/) 파일로 연결했고, 조회 결과와 실행 기록·실측 수치는 이 문서에 싣지 않아요(실측은 [종합 안내 5절](../데이터_조회_상세설계.md#5-읽기-전용-실측-비교-실측-12-19)).

## 목차

- [1. 한눈에 보기](simple_데이터_조회_설계.md#1-한눈에-보기) (데이터 조회 설계 문서)
- [2. 패키지 개요와 사용 테이블](simple_데이터_조회_설계.md#2-패키지-개요와-사용-테이블) (데이터 조회 설계 문서)
- [3. 쿼리 상세 (실행 순서)](#3-쿼리-상세-실행-순서)
- [4. 실제 값을 넣은 실행 쿼리](#4-실제-값을-넣은-실행-쿼리)
- [5. Python 처리와 데이터 전달](#5-python-처리와-데이터-전달)
- [6. 대표 질문으로 보는 조회 흐름](#6-대표-질문으로-보는-조회-흐름)
- [7. 현재 구현의 한계](#7-현재-구현의-한계)
- [8. 근거 표기와 미확인](#8-근거-표기와-미확인)
- [9. 관련 문서](#9-관련-문서)

> 1절 한눈에 보기와 2절 패키지 개요는 [simple 데이터 조회 설계](simple_데이터_조회_설계.md)로 옮겼어요(2026-12-20). 이 문서는 3절 쿼리 상세부터예요.

## 3. 쿼리 상세 (실행 순서)

### 3.1 `select_schema_check`: 업무 테이블 접근 확인

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-1 (초기화, 모든 조회보다 먼저) |
| 언제 | 세션을 처음 만들 때 한 번. 결과가 2 미만이면 세션을 닫고 `PermissionError`를 내요. 세션은 인스턴스에 보관되어 이후 조회는 이 확인을 다시 하지 않아요(캐시: 세션 객체) |
| 목적 | 접속 계정이 업무 스키마의 필수 테이블(`TCA_DOC_SEM_CHUNK`, `TCA_TARIFF_ENTRY`)을 볼 수 있는지 확인해요. 권한이 없는 계정으로 이후 조회를 하지 않게 막아요 |
| 호출 경로 | `TradeRepository.select()` → `TradeRepository.session` (프로퍼티, 세션이 없을 때) → `OracleDbSession.select_one("trade_repository.select_schema_check")` |
| 결과를 쓰는 곳 | 값은 전달하지 않아요. 확인을 통과한 세션(`TradeRepository._session`)이 이후 모든 조회에 쓰여요. |

**입력 값.** 없음.

**원문 SQL**

<!-- query-source: sql simple select_schema_check -->
```sql
-- ============================================================================
-- 조회명 : select_schema_check (업무 테이블 접근 확인)
-- 목적   : 접속 계정이 TRADE_COMPLIANCE_ASSISTANT 스키마의 필수 테이블 2개를 볼 수 있는지 센다
-- 입력   : 없음
-- 반환   : TABLE_COUNT (보이는 필수 테이블 수. 2 미만이면 Repository 가 세션을 닫고 오류를 낸다)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_schema_check)
-- ============================================================================
SELECT COUNT(*) AS TABLE_COUNT                                                  -- 보이는 필수 테이블 수
FROM   ALL_TABLES                                                               -- 접속 계정이 볼 수 있는 테이블 목록 (Oracle 데이터 사전)
WHERE  OWNER = 'TRADE_COMPLIANCE_ASSISTANT'                                     -- 업무 스키마 소유
  AND  TABLE_NAME IN ('TCA_DOC_SEM_CHUNK', 'TCA_TARIFF_ENTRY')                  -- 의미 청크 테이블, 관세율 한 줄 테이블
```

처리 순서: 데이터 사전 `ALL_TABLES`에서 소유자와 테이블 이름이 일치하는 행 수를 세요.

**실제 값 넣은 쿼리:** [00 초기화](실행쿼리/00_init_select_schema_check.sql)

### 3.2 `select_territories`: 관세 영역 이름

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-2 (초기화). S-2의 영역 목록 재료이기도 해요 |
| 언제 | 프로세스에서 처음 접근할 때 한 번(화면은 `warm_up`, CLI는 첫 질문). 이후는 캐시(프로세스 수명) |
| 목적 | 수입국이 될 수 있는 관세 영역 코드와 이름을 읽어요. 질문 분석이 국가 이름을 영역 코드로 바꾸고, 관세율 근거 문서·안내 문구가 영역 이름을 표시해요 |
| 호출 경로 | `TradeController.run` → `shared_resources()` → `TradeRepository.territories` (`@cached_property`) → `select("select_territories")` |
| 결과를 쓰는 곳 | `{영역 코드: 국문 이름(없으면 영문)}` 사전. `QuestionAnalysisService`(질문 속 국가 → 영역 코드), `restrictions()`(정책 제한 안내 문구), `tariff_document()`(근거 문서 제목), `supported_territories()`(S-2의 영역 목록)가 써요. |

**입력 값.** 없음. 업무 데이터 값을 내지 않는 기준 정보라 이용 정책으로 거르지 않아요([소스] SQL 파일 머리 주석).

**원문 SQL**

<!-- query-source: sql simple select_territories -->
```sql
-- ============================================================================
-- 조회명 : select_territories (수입국이 될 수 있는 관세 영역)
-- 목적   : 관세 영역 코드와 국문·영문 이름을 읽는다. 국제 공통 품목분류 영역(GLOBAL)은 수입국이 아니라 뺀다
-- 입력   : 없음
-- 반환   : TERRITORY_CODE (영역 코드), NAME_KO (국문 이름), NAME_EN (영문 이름)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_territories)
-- ============================================================================
SELECT TERRITORY_CD AS TERRITORY_CODE, NM_KO AS NAME_KO, NM_EN AS NAME_EN       -- 영역 코드, 국문 이름, 영문 이름
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY                                 -- 관세 영역
WHERE  TERRITORY_KIND_CD <> 'GLOBAL'                                            -- 국제 공통 영역 제외
ORDER BY TERRITORY_CD                                                           -- 영역 코드 순
```

처리 순서: `GLOBAL` 종류를 뺀 관세 영역을 영역 코드 순으로 읽어요.

**실제 값 넣은 쿼리:** [01 초기화](실행쿼리/01_init_select_territories.sql)

### 3.3 `select_sources`: 출처 표시 정보

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-3 (초기화) |
| 언제 | 프로세스에서 처음 접근할 때 한 번. 이후는 캐시(프로세스 수명) |
| 목적 | 근거 문서마다 붙일 출처 제목·제공 기관·URL·화면 안내 문구를 읽어요 |
| 호출 경로 | `TradeController.run` → `shared_resources()` → `TradeRepository.sources` (`@cached_property`) → `select("select_sources")` |
| 결과를 쓰는 곳 | `{출처 키: {title, provider, url, notice}}` 사전. `repository.source(key, url)`이 관세청 품목분류 고시(`CASE:`)·해석 규정(`RULE:`)·관세율(`TARIFF:`) 근거 문서의 `source` 항목을 만들어요. |

**입력 값.** 없음(기준 정보라 이용 정책으로 거르지 않아요).

**원문 SQL**

<!-- query-source: sql simple select_sources -->
```sql
-- ============================================================================
-- 조회명 : select_sources (출처 표시 정보)
-- 목적   : RAG 또는 SQL 사용이 허용된 출처의 제목·제공 기관·URL·표시 문구를 최신 이용 조건 기준으로 읽는다
-- 입력   : 없음
-- 반환   : 출처 키, 제목, 제공 기관, URL, 출처 표기 문구, 화면 안내 문구
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_sources)
-- ============================================================================
SELECT S.SOURCE_KEY, S.SOURCE_TITLE, S.PROVIDER_NM AS PROVIDER_NAME,            -- 출처 키, 출처 제목, 제공 기관
       S.SOURCE_URL, T.ATTRIBUTION_TEXT, T.DISPLAY_NOTICE                       -- 출처 URL, 출처 표기 문구, 화면 안내 문구
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T                            -- 출처 이용 조건 이력
       ON T.DATA_SOURCE_ID = S.DATA_SOURCE_ID                                   -- 같은 출처
      AND T.TERMS_NO = (                                                        -- 가장 최신 이용 조건 한 건
              SELECT MAX(X.TERMS_NO)
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X              -- 출처 이용 조건 이력
              WHERE  X.DATA_SOURCE_ID = S.DATA_SOURCE_ID
          )
WHERE  T.RAG_ALLOWED = 1 OR T.SQL_ALLOWED = 1                                   -- RAG 또는 SQL 사용이 허용된 출처만
```

처리 순서: (1) 출처마다 최신 순번의 이용 조건을 `JOIN`해요. (2) RAG 또는 SQL 사용이 허용된 출처만 남겨요.

**실제 값 넣은 쿼리:** [02 초기화](실행쿼리/02_init_select_sources.sql)

### 3.4 `select_usage_policy`: 원천 파일별 사용 판정

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-4(초기화), S-1(화면), R-1·R-2·R-10(요청마다 3회) |
| 언제 | 요청마다 항상. 결과는 요청의 서비스 객체(`_policy`)에만 보관하고 프로세스 캐시는 없어요. R-1의 결과로 만든 서명이 코퍼스 키와 다르면 I-5·I-6을 다시 실행하고, R-10의 서명이 R-2와 다르면 결과를 모두 버려요(`POLICY_CHANGED`) |
| 목적 | 원천 파일마다 사용 판정 이력과 출처의 **최신 이용 조건**을 읽어, Python `DataUsagePolicy`가 다른 모든 조회의 허용 원천 목록을 만들게 해요. 최신 판정 선택은 SQL이 아니라 Python이 해요 |
| 호출 경로 | 공통: `TradeRepository.load_policy()` → `select("select_usage_policy")` → `DataUsagePolicy(rows)`. 호출자: I-4·R-1 `shared_resources()` → `TradeSearchService.corpus` → `policy`, R-2 `TradePlannerService.plan` → `search.policy`, S-1 `supported_territories()`, R-10 `TradeController.run` 끝 |
| 결과를 쓰는 곳 | `DataUsagePolicy` 객체. `policy.allowed(데이터 종류, 경로…)`가 3.5~3.12의 허용 원천 바인드(`CASE_IDS_JSON`, `ARTIFACT_IDS_JSON`, `NAME_IDS_JSON` 등)를, `policy.tariff_sources(원천, 기준일)`이 관세율 원천과 제한 사유를, `policy.signature`가 코퍼스 키와 정책 재확인 값을 만들어요. 5.1절에 실제 바인드 값이 있어요. |

**입력 값.** 없음(전체 이력을 읽어요).

**원문 SQL**

<!-- query-source: sql simple select_usage_policy -->
```sql
-- ============================================================================
-- 조회명 : select_usage_policy (원천 파일별 사용 판정 + 최신 이용 조건)
-- 목적   : 사용 판정 이력 전체와 원천 파일, 그 출처의 최신 이용 조건을 읽는다
-- 입력   : 없음
-- 반환   : 원천 파일 ID, 데이터 종류, 판정 순번, 적재 상태, 사용 판정, 배포 키, 기준일, 허용 여부 3종 (32행)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_usage_policy)
-- ============================================================================
SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD, U.USAGE_NO,                        -- 원천 파일 ID, 데이터 종류, 판정 순번
       U.LOAD_STATE_CD, U.DATA_USAGE_CD, A.RELEASE_KEY,                         -- 적재 상태, 사용 판정, 배포 키
       A.SOURCE_AS_OF, T.SQL_ALLOWED, T.RAG_ALLOWED,                            -- 원천 기준일, SQL 허용, RAG 허용
       T.EMBEDDING_ALLOWED                                                      -- 임베딩 허용
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U                              -- 원천 파일별 사용 판정 이력
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                         -- 원천 파일
       ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID                           -- 같은 원천 파일
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T                         -- 출처 이용 조건 이력
       ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID                                   -- 같은 출처
      AND T.TERMS_NO = (                                                        -- 가장 최신 이용 조건 한 건
              SELECT MAX(X.TERMS_NO)
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X              -- 출처 이용 조건 이력
              WHERE  X.DATA_SOURCE_ID = A.DATA_SOURCE_ID
          )
```

처리 순서: (1) 사용 판정 이력에 원천 파일을 `JOIN`해요. (2) 출처별 최신 순번의 이용 조건을 `LEFT JOIN`해요. (3) 이력 전체를 돌려주면 Python이 데이터 종류별 최신 판정을 골라 기준일에 허용되는 원천 파일 ID 목록을 만들어요.

**실제 값 넣은 쿼리:** [03 초기화](실행쿼리/03_init_select_usage_policy.sql) · [14 요청 끝](실행쿼리/14_post_select_usage_policy.sql)

### 3.5 `select_chunks`: BM25 색인용 청크 전체 읽기

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-5 (초기화) |
| 언제 | 코퍼스 캐시 `CORPUS["oracle"]`이 없거나 키(정책 서명, 조회 당일)가 다를 때만. 보통 프로세스 시작(화면 `warm_up`) 또는 첫 질문에 한 번이고, 날짜가 바뀌거나 정책이 바뀌면 다시 실행돼요. 이후 요청은 캐시를 써요 |
| 목적 | 정책이 허용한 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)·해석 규정 청크를 **전부** 읽어 Python이 BM25 색인을 만들게 해요. 순위를 매기지 않고 색인 재료만 줘요. 청크가 속한 최상위 단위(연번·통칙·주)와 그 결정 ID를 함께 읽어요 |
| 호출 경로 | `shared_resources()` → `TradeSearchService.corpus` → `TradeRepository.load_chunks(policy)` → `select("select_chunks")` |
| 결과를 쓰는 곳 | `Corpus(chunks, headings)`가 `unit_locator + chunk_body`를 Kiwi로 토큰화해 BM25 색인을 만들고 `by_id`(청크 ID → 행) 사전을 보관해요. R-5의 키워드 검색(`search_chunks`), 벡터 결과의 청크 행 복원, 해석 규정 근거 찾기(`find_rule`), 결정 ID 수집(`case_documents`)이 이 데이터를 써요. `retrieval_agent`가 사용해요. 규정 단계 `rule_agent`도 여기서 부·류의 주 청크(`CLASSIFICATION_RULE`)를 단위 이름으로 골라 모델 입력과 답변 근거(`RULE:`)로 써요(새 SQL 없음). |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:CASE_IDS_JSON` | 이용 정책이 허용한 **관세청 품목분류 고시** 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 배열 문자열(예: `["20261211_000017"]`) |
| `:RULE_IDS_JSON` | 이용 정책이 허용한 **해석 규정** 원천 파일 ID | `id_list(policy.allowed(RULE_DOC, RAG_PATH))` | JSON 배열 문자열(예: `["20261211_000018"]`) |

**원문 SQL**

<!-- query-source: sql simple select_chunks -->
```sql
-- ============================================================================
-- 조회명 : select_chunks (BM25 색인용 청크 전체 읽기)
-- 목적   : 허용 원천의 관세청 품목분류 고시·해석 규정 청크와 청크가 속한 연번·통칙 단위를 읽는다
-- 입력   : :CASE_IDS_JSON (허용 관세청 품목분류 고시 원천 ID 배열), :RULE_IDS_JSON (허용 규정 원천 ID 배열)
-- 반환   : 청크 ID·번호·문서 종류·출처·URL·본문·첫/끝/단위 위치·결정 ID·원천 파일 ID (887행)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_chunks)
-- ============================================================================
SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,                           -- 청크 ID (문서 ID:청크 번호)
       C.SEM_CHUNK_NO AS CHUNK_NO, D.DOC_KIND AS DOCUMENT_KIND,                 -- 청크 번호, 문서 종류
       S.SOURCE_KEY, D.CANONICAL_URL, C.CHUNK_BODY,                             -- 출처 키, 원문 URL, 청크 본문
       F.SOURCE_LOCATOR AS FIRST_LOCATOR,                                       -- 청크 첫 위치
       L.SOURCE_LOCATOR AS LAST_LOCATOR,                                        -- 청크 끝 위치
       U.SOURCE_LOCATOR AS UNIT_LOCATOR,                                        -- 청크가 속한 최상위 단위(연번·통칙) 위치
       E.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID,                            -- 결정 ID (결정 청크만)
       F.SOURCE_ARTIFACT_ID                                                     -- 원천 파일 ID
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C                           -- 의미 청크·임베딩
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D                                     -- 문서
       ON D.DOC_ID = C.DOC_ID                                                   -- 청크가 속한 문서
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
       ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID                                   -- 문서의 출처
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F                                 -- 문서 위치 (청크의 첫 위치)
       ON F.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND F.LOC_NO = C.FIRST_LOC_NO                                             -- 청크의 첫 위치 번호
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L                                 -- 문서 위치 (청크의 끝 위치)
       ON L.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND L.LOC_NO = C.LAST_LOC_NO                                              -- 청크의 끝 위치 번호
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC U                              -- 문서 위치 (청크가 속한 최상위 단위)
       ON U.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND U.LOC_KIND IN ('SECTION', 'ARTICLE')                                  -- 절·조 단위 위치
      AND U.PARENT_LOC_NO IS NULL                                               -- 상위 위치가 없는 최상위 단위
      AND C.START_OFFSET >= U.START_OFFSET                                      -- 청크 시작이 단위 범위 안
      AND C.START_OFFSET < U.END_OFFSET                                         -- (끝 경계는 제외)
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E                        -- 결정과 근거 위치의 연결
       ON E.DOC_ID = U.DOC_ID                                                   -- 최상위 단위와 같은 문서
      AND E.LOC_NO = U.LOC_NO                                                   -- 같은 위치
      AND E.EVD_ROLE = 'DECISION_TEXT'                                          -- 결정 본문 근거만
WHERE  (D.DOC_KIND = 'CLASSIFICATION_DECISION'                                  -- 관세청 품목분류 고시 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 관세청 품목분류 고시 원천 파일일 때
              SELECT Z.ID
              FROM   JSON_TABLE(:CASE_IDS_JSON, '$[*]'
                                COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
   OR  (D.DOC_KIND = 'CLASSIFICATION_RULE'                                      -- 또는 해석 규정 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 해석 규정 원천 파일일 때
              SELECT Z.ID
              FROM   JSON_TABLE(:RULE_IDS_JSON, '$[*]'
                                COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
ORDER BY C.DOC_ID, C.SEM_CHUNK_NO                                               -- 문서 ID, 청크 번호 순
```

처리 순서: (1) 청크에 문서·출처·첫 위치·끝 위치를 `JOIN`해요. (2) 청크 시작 위치를 포함하는 최상위 단위(`U`)를 `LEFT JOIN`해요(없어도 청크는 나와요). (3) 그 단위가 결정 연번이면 `TCA_CLSF_DCSN_EVD`로 결정 ID를 얻어요. (4) 문서 종류별로 허용된 원천 파일의 청크만 남기고 문서·청크 번호 순으로 정렬해요. 순위·유사도 계산은 없어요.

**실제 값 넣은 쿼리:** [04 초기화](실행쿼리/04_init_select_chunks.sql)

### 3.6 `select_hs_headings`: HS6 품명과 상위 호 품명

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-6 (초기화, I-5 바로 뒤) |
| 언제 | I-5와 같은 코퍼스 캐시를 만들 때만. 기준일은 **조회 당일**이에요(코퍼스를 만드는 시점의 `today_text()`, 질문의 기준일이 아님) |
| 목적 | 기준일에 유효한 한국 HSK 판본 **하나**를 골라, 허용 원천에 근거가 있는 6자리 소호의 품명과 4자리 상위 호 품명을 모두 읽어요. 품명 BM25의 색인 재료예요 |
| 호출 경로 | `TradeSearchService.corpus` → `TradeRepository.load_hs_headings(policy)` → `select("select_hs_headings")` |
| 결과를 쓰는 곳 | `Corpus`가 `heading_name_ko + name_ko + name_en`으로 품명 BM25 색인과 `heading_by_code`(코드 → 행)를 만들어요. `data_agent`의 `hs_candidates`(구성품 이름으로 BM25 상위 8개 품명 → HS 후보 풀), 규정 단계 `rule_agent`의 호 이름 목록(4자리 호 이름)과 고른 호 아래 6자리 후보 풀(5.4절), `retrieval_agent`의 `code_names`(결정 HS6의 품명 표시), `edition_notices`(판본 기간 안내)가 써요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ARTIFACT_IDS_JSON` | 허용된 HS 품명 원천 파일 ID | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:AS_OF_DATE` | 판본을 고를 기준일 | `as_of or today_text()` (코퍼스는 `as_of` 없이 호출) | `YYYYMMDD` 문자열(예: `'20261217'`) |

**원문 SQL**

<!-- query-source: sql simple select_hs_headings -->
```sql
-- ============================================================================
-- 조회명 : select_hs_headings (HS 6자리 품명 + 4자리 상위 호 품명)
-- 목적   : 기준일에 유효한 한국 HSK 판본 하나의 6자리 소호 품명과 상위 호 품명을 읽는다
--          (신규·기존 판본을 섞지 않는다)
-- 입력   : :ARTIFACT_IDS_JSON (허용 원천 ID 배열), :AS_OF_DATE (판본 선택 기준일)
-- 반환   : HS 코드, 국문·영문 품명, 호 품명, 판본 표기, 판본 종료일 (5,613행)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_hs_headings)
-- ============================================================================
WITH USABLE AS (                                                                -- [1] 허용 원천 파일에 근거가 있는 HS 코드
    SELECT DISTINCT V.TERRITORY_KIND_CD, V.TERRITORY_ID, V.HS_EDITION_ID,       -- 관세 영역 종류, 영역 ID, 판본 ID
           V.HS_CD                                                              -- HS 코드
    FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V                           -- 코드·품명의 원천 파일 위치
    WHERE  V.SOURCE_ARTIFACT_ID IN (                                            -- 허용된 원천 파일만
               SELECT Z.ID
               FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                                 COLUMNS (ID VARCHAR2(20) PATH '$')) Z
           )
), EDITION AS (                                                                 -- [2] 기준일에 맞는 한국 HSK 판본 하나
    SELECT X.TERRITORY_KIND_CD, X.TERRITORY_ID, X.HS_EDITION_ID,                -- 관세 영역 종류, 영역 ID, 판본 ID
           X.EDITION_LABEL, X.VALID_END_DATE                                    -- 판본 표기, 판본 유효 종료일
    FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION X                          -- HS 판본
    WHERE  X.SCHEME_CD = 'KOREAN_HSK'                                           -- 한국 HSK 체계
      AND  EXISTS (                                                             -- 허용 원천에 근거가 있는 판본만
               SELECT 1
               FROM   USABLE U
               WHERE  U.TERRITORY_KIND_CD = X.TERRITORY_KIND_CD
                 AND  U.TERRITORY_ID = X.TERRITORY_ID
                 AND  U.HS_EDITION_ID = X.HS_EDITION_ID
           )
    ORDER BY CASE WHEN :AS_OF_DATE BETWEEN X.VALID_START_DATE AND X.VALID_END_DATE
                  THEN 0 ELSE 1 END,                                            -- 기준일을 포함하는 판본을 먼저
             X.VALID_START_DATE DESC                                            -- 없으면 가장 최근 판본
    FETCH FIRST 1 ROWS ONLY                                                     -- 판본은 하나만 사용
)
SELECT C.HS_CD AS HS_CODE, C.NM_KO AS NAME_KO, C.NM_EN AS NAME_EN,              -- HS 코드, 국문 품명, 영문 품명
       H.NM_KO AS HEADING_NAME_KO, E.EDITION_LABEL,                             -- 상위 호 품명, 판본 표기
       E.VALID_END_DATE AS EDITION_END_DATE                                     -- 판본 유효 종료일
FROM   EDITION E                                                                -- [2]에서 고른 판본
JOIN   USABLE U                                                                 -- [1]의 허용 코드
       ON U.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND U.TERRITORY_ID = E.TERRITORY_ID                                       -- 같은 관세 영역
      AND U.HS_EDITION_ID = E.HS_EDITION_ID                                     -- 같은 판본
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C                                   -- HS 코드와 품명 (6자리)
       ON C.TERRITORY_KIND_CD = U.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND C.TERRITORY_ID = U.TERRITORY_ID                                       -- 같은 관세 영역
      AND C.HS_EDITION_ID = U.HS_EDITION_ID                                     -- 같은 판본
      AND C.HS_CD = U.HS_CD                                                     -- 같은 코드
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H                                -- HS 코드와 품명 (상위 호 4자리)
       ON H.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND H.TERRITORY_ID = C.TERRITORY_ID                                       -- 같은 관세 영역
      AND H.HS_EDITION_ID = C.HS_EDITION_ID                                     -- 같은 판본
      AND H.HS_CD = SUBSTR(C.HS_CD, 1, 4)                                       -- 6자리 코드의 앞 4자리 = 호
      AND EXISTS (                                                              -- 상위 호도 허용 원천에 근거가 있어야 함
              SELECT 1
              FROM   USABLE P
              WHERE  P.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD
                AND  P.TERRITORY_ID = H.TERRITORY_ID
                AND  P.HS_EDITION_ID = H.HS_EDITION_ID
                AND  P.HS_CD = H.HS_CD
          )
WHERE  LENGTH(C.HS_CD) = 6                                                      -- 6자리 소호만
ORDER BY C.HS_CD                                                                -- 코드 순
```

처리 순서: (1) `USABLE`: 허용 원천 파일에 근거가 있는 코드 집합. (2) `EDITION`: `KOREAN_HSK` 판본 중 (1)에 걸리는 것을 기준일 포함 우선·최신 순으로 정렬해 **하나**만 골라요. (3) 그 판본의 6자리 코드(`C`)와 앞 4자리 상위 호(`H`)를 이어 반환해요.

**실제 값 넣은 쿼리:** [05 초기화](실행쿼리/05_init_select_hs_headings.sql)

### 3.7 `select_tariff_artifacts`: 관세 영역별 관세율 원천 파일

| 항목 | 내용 |
|---|---|
| 실행 순서 | S-2(화면), R-3·R-4·R-9(조건부, 요청 중 여러 번 가능) |
| 언제 | S-2: Streamlit이 화면을 다시 그릴 때마다(전체 영역). R-4: 분석 주제에 관세가 있고 수입국이 있을 때(요청 수입국, 최대 3개). R-3·R-9: 세율 조회(`rates_for`)를 할 때마다 먼저. 캐시 없음(단 R-9는 `_last_rates`가 맞으면 `rates_for` 자체를 건너뜀) |
| 목적 | 요청한 관세 영역에 관세율 행이 적재된 원천 파일 ID를 찾아요. 세율 값은 읽지 않아요. 결과를 이용 정책과 맞춰 "자료 없음"과 "정책 제한"을 구분하고, 세율 조회에 쓸 허용 원천을 정해요 |
| 호출 경로 | 공통: `TradeRepository.tariff_artifacts(territories)` → `select("select_tariff_artifacts")`. 호출자: S-2 `supported_territories()`, R-4 `TradeSearchService.restrictions`, R-3·R-9 `TradeRepository.rates_for`(세율 조회 직전) |
| 결과를 쓰는 곳 | `{영역: [원천 파일 ID]}`(적재가 없는 영역은 빈 목록). `policy.tariff_sources(원천, 기준일)`이 (허용 원천, 제한 사유, 기간)을 돌려주며, R-4에서는 제한 사유가 있는 영역을 `restrictions`(제한 안내)로 State에 넣고, R-3·R-9에서는 허용 원천을 `select_rates`의 `:ARTIFACT_IDS_JSON`으로 넘겨요. 허용 원천이 없으면 세율 조회를 하지 않고 빈 결과를 돌려줘요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 원천을 찾을 관세 영역 코드 | `json.dumps(list(territories))` (S-2는 `list(self.territories)` 전체, R-4는 `analysis.importers[:3]`, R-3은 `["KOR"]`) | JSON 배열 문자열(예: `["VNM"]`) |

**원문 SQL**

<!-- query-source: sql simple select_tariff_artifacts -->
```sql
-- ============================================================================
-- 조회명 : select_tariff_artifacts (관세 영역별 관세율 원천 파일)
-- 목적   : 요청한 관세 영역에 관세율 행이 적재된 원천 파일 ID 를 찾는다 (세율 값은 읽지 않는다)
--          "자료 없음"과 "이용 정책 제한"을 구분하는 재료다
-- 입력   : :TERRITORIES_JSON (관세 영역 코드 배열)
-- 반환   : TERRITORY_CODE (영역 코드), SOURCE_ARTIFACT_ID (관세율 원천 파일 ID)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_tariff_artifacts)
-- ============================================================================
SELECT T.TERRITORY_CD AS TERRITORY_CODE, A.SOURCE_ARTIFACT_ID                   -- 영역 코드, 원천 파일 ID
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T                               -- 관세 영역
CROSS JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                     -- 원천 파일 (모든 조합을 만든 뒤 EXISTS 로 거름)
WHERE  T.TERRITORY_CD IN (                                                      -- 요청한 관세 영역
           SELECT X.CODE
           FROM   JSON_TABLE(:TERRITORIES_JSON, '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  EXISTS (                                                                 -- 그 영역·원천 파일 조합의 관세율 행이 있어야 함
           SELECT 1
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E                 -- 관세율 한 줄
           WHERE  E.IMPORT_CUSTOMS_TERRITORY_KIND_CD = T.TERRITORY_KIND_CD      -- 같은 수입 관세 영역 종류
             AND  E.IMPORT_CUSTOMS_TERRITORY_ID = T.TERRITORY_ID                -- 같은 수입 관세 영역
             AND  E.SOURCE_ARTIFACT_ID = A.SOURCE_ARTIFACT_ID                   -- 같은 원천 파일
       )
```

처리 순서: (1) 요청한 영역과 모든 원천 파일을 `CROSS JOIN`으로 짝지어요. (2) 그 영역·원천 파일 조합의 관세율 행이 실제로 있는 짝만 `EXISTS`로 남겨요.

**실제 값 넣은 쿼리:** [06 계획](실행쿼리/06_plan_select_tariff_artifacts.sql) · [11 관세율](실행쿼리/11_tariff_select_tariff_artifacts.sql)

### 3.8 `select_chunks_by_vector`: 코사인 벡터 검색

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-5 (조건부, 한 요청에 2회: 관세청 품목분류 고시 → 해석 규정) |
| 언제 | 계획 `plan.search`가 참일 때(분류·규정 주제이거나 HS 번호가 없을 때). 질문 임베딩(`text-embedding-3-small`, 1,536차원)을 한 번 만든 뒤 종류마다 1회씩. 캐시 없음 |
| 목적 | 질문 임베딩과 **가까운** 청크 상위 N개를 DB가 직접 골라 `(청크 ID, 거리)`를 돌려줘요 |
| 호출 경로 | `retrieval_agent` → `TradeWorkflowService.retrieval_work` → `TradeSearchService.find_evidence` → `search(query, vector, 종류)` (스레드 1개에서 BM25와 동시에) → `TradeRepository.search_chunks_by_vector` → `select("select_chunks_by_vector")` |
| 결과를 쓰는 곳 | `[(청크 ID, 1 − 거리)]`. Python `search()`가 코퍼스에 있는 청크만 남겨 **벡터 순위 목록**을 만들고, 같은 종류의 BM25 순위 목록과 `rrf_fusion`으로 합쳐 상위 12개 청크(`ChunkHit`, 유사도·벡터 순위·키워드 순위·최종 순위 포함)를 만들어요(5.3절). 관세청 품목분류 고시 청크의 결정 ID는 R-6·R-7로, 해석 규정 청크는 `rule_documents`의 `RULE:` 근거로 가요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:QUERY_VECTOR` | 질문 임베딩 | `array("f", embed(analysis.search_query))` | 1,536차원 실수 벡터 |
| `:DOCUMENT_KIND` | 검색할 문서 종류 | `CASE_KIND` 또는 `RULE_KIND` | `'CLASSIFICATION_DECISION'` 또는 `'CLASSIFICATION_RULE'` |
| `:ARTIFACT_IDS_JSON` | 허용된 원천 파일 ID(종류별) | `id_list(policy.allowed(종류, RAG_PATH, EMBEDDING_PATH))` | JSON 배열 문자열 |
| `:LIMIT_COUNT` | 가져올 청크 수 | `SEARCH_TOP_K` | 20 |

**원문 SQL**

<!-- query-source: sql simple select_chunks_by_vector -->
```sql
-- ============================================================================
-- 조회명 : select_chunks_by_vector (코사인 벡터 검색)
-- 목적   : 질문 임베딩과 가장 가까운 청크 상위 N개의 ID와 거리를 구한다
-- 입력   : :QUERY_VECTOR (질문 임베딩), :DOCUMENT_KIND (문서 종류),
--          :ARTIFACT_IDS_JSON (허용 원천 ID 배열), :LIMIT_COUNT (상위 개수)
-- 반환   : CHUNK_ID (청크 ID), DISTANCE (코사인 거리, 작을수록 가까움)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_chunks_by_vector)
-- ============================================================================
SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,                           -- 청크 ID (문서 ID:청크 번호)
       VECTOR_DISTANCE(C.EMBEDDING, :QUERY_VECTOR, COSINE) AS DISTANCE          -- 질문과의 코사인 거리
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C                           -- 의미 청크·임베딩
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D                                     -- 문서
       ON D.DOC_ID = C.DOC_ID                                                   -- 청크가 속한 문서
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F                                 -- 문서 위치 (청크의 첫 위치)
       ON F.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND F.LOC_NO = C.FIRST_LOC_NO                                             -- 청크의 첫 위치 번호
WHERE  D.DOC_KIND = :DOCUMENT_KIND                                              -- 문서 종류 (관세청 품목분류 고시 또는 해석 규정)
  AND  C.EMBEDDING IS NOT NULL                                                  -- 임베딩이 있는 청크만
  AND  F.SOURCE_ARTIFACT_ID IN (                                                -- 허용된 원천 파일만 (거리 계산·정렬 전에 적용)
           SELECT Z.ID
           FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                             COLUMNS (ID VARCHAR2(20) PATH '$')) Z
       )
ORDER BY DISTANCE, CHUNK_ID                                                     -- 가까운 순, 같으면 청크 ID 순
FETCH FIRST :LIMIT_COUNT ROWS ONLY                                              -- 상위 N개 (기본 20)
```

처리 순서: (1) 청크에 문서·첫 위치를 `JOIN`해요. (2) `WHERE`로 문서 종류·임베딩 존재·허용 원천을 **먼저** 걸러요. (3) 남은 청크마다 코사인 거리를 계산해요. (4) 거리·청크 ID 순으로 정렬해 상위 N개만 남겨요.

**실제 값 넣은 쿼리:** [07 검색](실행쿼리/07_retrieval_select_chunks_by_vector.sql) · [08 검색](실행쿼리/08_retrieval_select_chunks_by_vector.sql)

### 3.9 `select_decision_ids_by_entry`: 질문 연번 → 결정 ID

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-6 (조건부, R-5 뒤) |
| 언제 | 질문 분석 결과에 연번(`entry_numbers`)이 있을 때만. 없으면 쿼리 없이 빈 목록. 캐시 없음 |
| 목적 | 질문에 적힌 고시 연번을 결정 ID로 바꿔요. 허용 원천에 결정 본문이 있는 결정만 돌려줘요 |
| 호출 경로 | `find_evidence` → `TradeSearchService.case_documents` → `TradeRepository.decision_ids_by_entry(policy, analysis.entry_numbers)` → `select("select_decision_ids_by_entry")` |
| 결과를 쓰는 곳 | 결정 ID 목록. `case_documents`가 이 ID를 **검색 결과보다 앞에** 두고 검색 청크의 결정 ID를 뒤에 붙여 중복을 지운 뒤 최대 `MAX_CASES = 5`개를 R-7로 넘겨요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ENTRIES_JSON` | 질문이 지정한 고시 연번 | `json.dumps(entries)` | JSON 숫자 배열(예: `[563]`) |
| `:ARTIFACT_IDS_JSON` | 허용된 관세청 품목분류 고시 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 문자열 배열 |

**원문 SQL**

<!-- query-source: sql simple select_decision_ids_by_entry -->
```sql
-- ============================================================================
-- 조회명 : select_decision_ids_by_entry (고시 연번 → 결정 ID)
-- 목적   : 질문이 지정한 연번의 결정 ID를 구한다 (허용 원천에 본문이 있는 결정만)
-- 입력   : :ENTRIES_JSON (고시 연번 배열), :ARTIFACT_IDS_JSON (허용 원천 ID 배열)
-- 반환   : CLASSIFICATION_DECISION_ID (결정 ID), NOTICE_ENTRY_NO (고시 연번)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_decision_ids_by_entry)
-- ============================================================================
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO          -- 결정 ID, 고시 연번
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 관세청 품목분류 고시
WHERE  D.NOTICE_ENTRY_NO IN (                                                   -- 질문이 지정한 연번
           SELECT X.NO
           FROM   JSON_TABLE(:ENTRIES_JSON, '$[*]'
                             COLUMNS (NO NUMBER PATH '$')) X
       )
  AND  EXISTS (                                                                 -- 허용 원천에 결정 본문 근거가 있어야 함
           SELECT 1
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E                -- 결정과 근거 위치의 연결
           JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L                      -- 문서 위치
                  ON L.DOC_ID = E.DOC_ID                                        -- 근거가 있는 문서
                 AND L.LOC_NO = E.LOC_NO                                        -- 근거가 있는 위치
           WHERE  E.CLSF_DCSN_ID = D.CLSF_DCSN_ID                               -- 같은 결정
             AND  E.EVD_ROLE = 'DECISION_TEXT'                                  -- 결정 본문 근거
             AND  L.SOURCE_ARTIFACT_ID IN (                                     -- 허용된 원천 파일만
                      SELECT Z.ID
                      FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                                        COLUMNS (ID VARCHAR2(20) PATH '$')) Z
                  )
       )
ORDER BY D.NOTICE_ENTRY_NO                                                      -- 연번 순
```

처리 순서: (1) 연번이 일치하는 결정을 찾아요. (2) 결정 본문 근거 위치의 원천 파일이 허용 목록에 있는 결정만 남겨요(`EXISTS`). (3) 연번 순으로 정렬해요.

**실제 값 넣은 쿼리:** [13 연번](실행쿼리/13_entry_select_decision_ids_by_entry.sql)

### 3.10 `select_decisions`: 결정 메타데이터와 원문

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-7 (조건부, R-6 뒤) |
| 언제 | 결정 ID가 하나 이상일 때(질문 연번 + 검색된 관세청 품목분류 고시 청크의 결정). 없으면 쿼리 없이 빈 목록. 캐시 없음. 번호 항목은 이 쿼리에 없고 바로 뒤 R-8에서 따로 읽어요 |
| 목적 | 결정 ID마다 결정 메타데이터(연번, 품명, 고시 번호, 공표일, 상태 등)와 **결정 원문**(문서 전문에서 해당 위치 범위를 잘라 온 본문)을 읽어요 |
| 호출 경로 | `find_evidence` → `case_documents` → `TradeRepository.decision_documents(policy, ids)` → `select("select_decisions")` |
| 결과를 쓰는 곳 | 결정 ID → 행 사전. 이 사전의 키 목록이 바로 R-8의 바인드가 되고, 두 결과를 결정 ID로 묶어 `CASE:<연번>` 근거 문서(고시 원문은 앞 `CASE_TEXT_LIMIT = 3000`자)를 만들어요. 이 근거가 `answer_agent`의 답변 재료이고 `code_check`가 인용 ID를 대조해요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:IDS_JSON` | 읽을 결정 ID(최대 5) | `json.dumps(ids)` | JSON 문자열 배열(예: `["20261211_000376", …]`) |
| `:ARTIFACT_IDS_JSON` | 허용된 관세청 품목분류 고시 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 문자열 배열 |

**원문 SQL**

<!-- query-source: sql simple select_decisions -->
```sql
-- name: select_decisions
-- 결정 원문(LOCATION_BODY)은 위치 테이블에 본문이 없어 문서 전문(EXTRACTED_BODY)의 위치 범위에서 잘라 온다 (START_OFFSET 은 0 기준).
-- 원문을 연번으로 나누지 못한 결정은 근거 위치가 쪽(PAGE, 목차)이라 본문을 NULL 로 돌려준다. 목차 글은 결정 원문이 아니다.
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO, D.ITEM_NM AS ITEM_NAME,
       D.DCSN_REF_NO AS DECISION_REF_NO, D.PUBLISHED_ON, D.MEETING_LABEL, D.AGENCY_NM AS AGENCY_NAME,
       D.DCSN_STATUS_CD AS DECISION_STATUS_CODE, D.STATUS_CHANGED_ON, D.SUCCESSOR_ENTRY_RAW,
       D.HEADING_RESULT_CD AS HEADING_RESULT_CODE, D.REVIEW_STATE, D.GOODS_DESC AS GOODS_DESCRIPTION,
       D.DCSN_REASON AS DECISION_REASON, L.SOURCE_LOCATOR,
       CASE WHEN L.LOC_KIND <> 'PAGE' THEN
            DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1) END AS LOCATION_BODY,
       S.SOURCE_KEY, X.CANONICAL_URL
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
  ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC X ON X.DOC_ID = E.DOC_ID
WHERE D.CLSF_DCSN_ID IN
      (SELECT Y.ID FROM JSON_TABLE(:IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Y)
  AND L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
```

처리 순서: (1) 요청한 결정 ID로 결정·출처를 읽어요. (2) 결정 본문 근거 위치와 문서 위치를 이어 원문의 시작·끝 오프셋을 얻어요. (3) 허용 원천 파일의 위치만 남겨요. (4) `DBMS_LOB.SUBSTR`로 문서 전문에서 그 범위(최대 32,000자)를 잘라 `LOCATION_BODY`로 돌려줘요. 정렬 지정은 없고 Python이 요청한 ID 순서로 다시 놓아요.

**실제 값 넣은 쿼리:** [09 검색](실행쿼리/09_retrieval_select_decisions.sql)

### 3.11 `select_decision_items`: 결정 품목·HS 번호

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-8 (조건부, R-7 바로 뒤) |
| 언제 | R-7을 실행하면 항상 바로 뒤에 실행해요(R-7이 0행이어도 빈 목록으로 실행). 캐시 없음 |
| 목적 | 결정이 낸 HS 번호를 읽어요. 변경 전(`PREVIOUS`)과 결정(`DECIDED`) 번호가 함께 와요 |
| 호출 경로 | `TradeRepository.decision_documents` (R-7과 같은 메서드 안) → `select("select_decision_items")` |
| 결과를 쓰는 곳 | 결정별 품목 목록이 `CASE:` 근거 문서의 "변경 전/변경 후 번호" 줄과 `decision.decided_hs6`(역할이 `DECIDED`인 HS6)가 돼요. `decided_hs6`은 `rule_agent` 또는 `data_agent`의 HS 후보 풀(`hs_candidates`)과 근거 등급(사례 결정 번호면 B), `code_names`, 이후 관세율 조회(R-9)의 HS6 입력이 돼요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:IDS_JSON` | R-7에서 실제로 읽힌 결정 ID | `json.dumps(list(rows))` (R-7 결과의 키) | JSON 문자열 배열 |

**원문 SQL**

<!-- query-source: sql simple select_decision_items -->
```sql
-- ============================================================================
-- 조회명 : select_decision_items (결정 품목·HS 번호)
-- 목적   : 결정이 낸 HS 번호를 읽는다 (변경 전 PREVIOUS, 결정 DECIDED)
-- 입력   : :IDS_JSON (결정 ID 배열)
-- 반환   : 결정 ID, 번호 역할, HS 번호 원문, HS6, 현행 대응 코드
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_decision_items)
-- ============================================================================
SELECT I.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID,                            -- 결정 ID
       I.CD_ROLE_CD AS CODE_ROLE_CODE, I.HS_CD_RAW AS HS_CODE_RAW,              -- 번호 역할(PREVIOUS·DECIDED), HS 번호 원문
       I.HS6_CD AS HS6_CODE, I.CURRENT_MATCH_CD AS CURRENT_MATCH_CODE           -- HS 6자리, 현행 판본 대응 코드
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I                          -- 결정 품목·HS 번호
WHERE  I.CLSF_DCSN_ID IN (                                                      -- 요청한 결정 ID
           SELECT X.ID
           FROM   JSON_TABLE(:IDS_JSON, '$[*]'
                             COLUMNS (ID VARCHAR2(20) PATH '$')) X
       )
ORDER BY I.CLSF_DCSN_ID, I.ITEM_NO                                              -- 결정 ID, 품목 순번 순
```

처리 순서: 결정 ID로 품목을 읽어 결정·품목 순번 순으로 정렬해요. 원천 파일 필터는 없어요(결정 ID가 이미 허용된 결정이에요).

**실제 값 넣은 쿼리:** [10 검색](실행쿼리/10_retrieval_select_decision_items.sql)

### 3.12 `select_rates`: 관세율

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-3(조건부, 직접 관세율 질문의 품명 확인), R-9(조건부, `data_agent`) |
| 언제 | `plan.tariff`이고 수입국과 HS 대상(질문의 HS 번호 또는 선택된 후보, 최대 4개)이 있으며 정책 제한이 없는 영역이 있을 때. 3.7의 허용 원천이 없으면 실행하지 않아요. 캐시: 요청 안의 `_last_rates`(같은 정책 서명·영역·HS·기준일이면 재사용) |
| 목적 | 요청한 수입 관세 영역과 HS 6자리의 **세율 행 전체**를 한 번에 읽어요(관세 영역 목록 × HS6 목록). 세율 한 줄에 구성 요소(종가·종량 등)가 붙어 여러 행이 돼요. 순위·추정 없이 `WHERE` 조건으로만 걸러요 |
| 호출 경로 | R-9: `data_agent` → `TradeWorkflowService.data_work` → `TradeSearchService.tariffs` → `read_rates` → `TradeRepository.rates_for` → (`tariff_artifacts` 뒤) `select("select_rates")`. R-3: `TradePlannerService.direct_analysis` → `TradeSearchService.is_official_name` → `read_rates` → 같은 경로 |
| 결과를 쓰는 곳 | `rates_for`가 행을 `TARIFF_ENTRY_ID`별로 묶어 구성 요소를 `components`에 모으고 `{(영역, HS6): [세율 행]}`을 돌려줘요(한국 행의 원천 기준일이 비면 정책에서 보충). `tariffs()`가 `tariff_document()`로 같은 세번끼리 묶어 `TARIFF:KOR:<HS6>` 근거 문서를 만들고(5.5절), `answer_agent`가 표로 보여 줘요. R-3에서는 `is_official_name`이 품명 일치 여부만 판단해요. 답변 본문에는 세율 숫자를 쓰지 않고 `code_check`가 세율·번호 인용을 검사해요. |

**입력 값**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 수입 관세 영역 코드 | `json.dumps(list(territories))` (제한되지 않은 요청 영역) | `["KOR"]` |
| `:HS6_JSON` | HS 6자리 | `json.dumps(list(dict.fromkeys(hs6_codes)))` | `["330499"]`(HSK 10자리도 앞 6자리만 바인드) |
| `:ARTIFACT_IDS_JSON` | 정책이 기준일에 허용한 관세율 원천 파일 | 3.7 결과 → `policy.tariff_sources(원천, 기준일)[0]` | `["20261211_000005"]` |
| `:NAME_IDS_JSON` | 허용된 HS 품명 원천 파일(세율 정책과 별개) | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:AS_OF_DATE` | 평가 기준일 | `reference.evaluated_date` (질문의 날짜, 없으면 조회 당일) | `YYYYMMDD` |
| `:CONFIRMED_ONLY` | 시작일이 확인된 세율만 쓸지 | `int(date_value < today_text())` | `0` 또는 `1`(기준일이 과거이면 1) |

**원문 SQL**

<!-- query-source: sql simple select_rates -->
```sql
-- ============================================================================
-- 조회명 : select_rates (관세율 + 구성 요소)
-- 목적   : 수입 관세 영역 × HS 6자리의 세율 행을 기준일·정책·협정 조건으로 걸러 읽는다
-- 입력   : :TERRITORIES_JSON, :HS6_JSON, :ARTIFACT_IDS_JSON, :NAME_IDS_JSON (모두 JSON 배열),
--          :AS_OF_DATE (기준일 YYYYMMDD), :CONFIRMED_ONLY (0/1)
-- 반환   : 세율 한 줄 × 구성 요소 단위의 행 (세번, 세율 구분, 협정, 세율 표현, 유효기간, 출처 등)
-- 구분   : 현재 구현 [소스] simple/repository/trade_repository.sql (name: select_rates)
-- ============================================================================
SELECT T.TERRITORY_CD AS TERRITORY_CODE, E.HS6_CD AS HS6_CODE,                  -- 관세 영역 코드, HS 6자리
       E.TARIFF_ENTRY_ID, E.NATIONAL_CD_RAW AS NATIONAL_CODE_RAW,               -- 세율 행 ID, 국가 세번 원문
       H.NM_KO AS NAME_KO, H.NM_EN AS NAME_EN,                                  -- 품명(국문), 품명(영문)
       E.RATE_KIND_CD AS RATE_KIND_CODE, K.CMN_CD_NM AS RATE_KIND_NAME,         -- 세율 구분 코드, 세율 구분 이름
       E.AGREEMENT_LABEL, E.ORIGIN_COUNTRY_CD AS ORIGIN_COUNTRY_CODE,           -- 협정 명칭, 원산지 국가
       E.ORIGIN_CONDITION, E.USAGE_CD AS USAGE_CODE,                            -- 원산지 조건, 용도 부호
       UR.CMN_CD_NM AS USAGE_NAME, E.RATE_FORM_CD AS RATE_FORM_CODE,            -- 용도 이름, 세율 형태 코드
       E.COMBINE_RULE_CD AS COMBINE_RULE_CODE, E.RATE_EXPRESSION,               -- 결합 규칙 코드, 세율 표현
       E.VALID_START_DATE, E.VALID_END_DATE, A.SOURCE_AS_OF,                    -- 유효 시작일, 유효 종료일, 원천 기준일
       CASE WHEN E.VALID_START_DATE IS NULL THEN 'START_UNKNOWN' ELSE 'CONFIRMED' END
           AS VALIDITY_STATUS,                                                  -- 유효 상태 (시작일 불명 또는 확인)
       E.BASIS_RAW, E.NOTE_TEXT, S.SOURCE_KEY,                                  -- 근거 원문, 비고, 출처 키
       E.SOURCE_ARTIFACT_ID, A.FILE_NM AS FILE_NAME, E.SHEET_NO,                -- 원천 파일 ID, 파일명, 시트 번호
       E.ROW_NO, C.COMPONENT_NO, C.COMPONENT_KIND,                              -- 행 번호, 구성 요소 번호, 구성 요소 종류
       C.RATE_PERCENT, C.UNIT_AMT AS UNIT_AMOUNT,                               -- 세율(%), 단위 금액
       C.CURRENCY_CD AS CURRENCY_CODE, C.QTY_UNIT AS QUANTITY_UNIT,             -- 통화 코드, 수량 단위
       C.CONDITION_TEXT                                                         -- 구성 요소 조건 문구
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E                            -- 관세율 한 줄
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T                               -- 관세 영역 (수입국)
       ON T.TERRITORY_KIND_CD = E.IMPORT_CUSTOMS_TERRITORY_KIND_CD              -- 수입 관세 영역 종류
      AND T.TERRITORY_ID = E.IMPORT_CUSTOMS_TERRITORY_ID                        -- 수입 관세 영역 ID
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                         -- 원천 파일
       ON A.SOURCE_ARTIFACT_ID = E.SOURCE_ARTIFACT_ID                           -- 세율의 원천 파일
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
       ON S.DATA_SOURCE_ID = A.DATA_SOURCE_ID                                   -- 원천 파일의 출처
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H                                -- HS 코드와 품명
       ON H.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND H.TERRITORY_ID = E.TERRITORY_ID                                       -- 같은 관세 영역
      AND H.HS_EDITION_ID = E.HS_EDITION_ID                                     -- 같은 HS 판본
      AND H.HS_CD = E.HS_CD                                                     -- 같은 HS 코드
      AND EXISTS (                                                              -- 품명은 세율과 별개의 HS_CODE 정책을 따른다
              SELECT 1
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V                 -- 코드·품명의 원천 파일 위치
              WHERE  V.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD
                AND  V.TERRITORY_ID = H.TERRITORY_ID
                AND  V.HS_EDITION_ID = H.HS_EDITION_ID
                AND  V.HS_CD = H.HS_CD
                AND  V.SOURCE_ARTIFACT_ID IN (                                  -- 허용된 품명 원천 파일만
                         SELECT Z.ID
                         FROM   JSON_TABLE(:NAME_IDS_JSON, '$[*]'
                                           COLUMNS (ID VARCHAR2(20) PATH '$')) Z
                     )
          )
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD K                               -- 공통코드 (세율 구분 이름)
       ON K.CMN_CD_GRP_ID = 'TARIFF_RATE_KIND'                                  -- 세율 구분 코드 그룹
      AND K.CMN_CD = E.RATE_KIND_CD                                             -- 세율 구분 코드
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD UR                              -- 공통코드 (용도 이름)
       ON UR.CMN_CD_GRP_ID = 'KR_USAGE_RATE'                                    -- 한국 용도별 세율 코드 그룹
      AND UR.CMN_CD = E.USAGE_CD                                                -- 용도 부호
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_COMPONENT C                     -- 세율 구성 요소 (종가·종량 등)
       ON C.TARIFF_ENTRY_ID = E.TARIFF_ENTRY_ID                                 -- 같은 세율 행
WHERE  T.TERRITORY_CD IN (                                                      -- 요청한 수입 관세 영역
           SELECT X.CODE
           FROM   JSON_TABLE(:TERRITORIES_JSON, '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  E.HS6_CD IN (                                                            -- 요청한 HS 6자리
           SELECT Y.CODE
           FROM   JSON_TABLE(:HS6_JSON, '$[*]'
                             COLUMNS (CODE VARCHAR2(6) PATH '$')) Y
       )
  AND  E.SOURCE_ARTIFACT_ID IN (                                                -- 정책이 기준일에 허용한 관세율 원천만
           SELECT Z.ID
           FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                             COLUMNS (ID VARCHAR2(20) PATH '$')) Z
       )
  AND  (:CONFIRMED_ONLY = 0 OR E.VALID_START_DATE IS NOT NULL)                  -- 과거 기준일이면 시작일 확인된 세율만
  AND  (E.VALID_START_DATE IS NULL OR E.VALID_START_DATE <= :AS_OF_DATE)        -- 시작일 불명이거나 기준일 이전 시작
  AND  (E.VALID_END_DATE IS NULL OR E.VALID_END_DATE = '99991231'               -- 종료일 없음·미확정(99991231)
        OR E.VALID_END_DATE >= :AS_OF_DATE)                                     -- 또는 기준일 이후 종료
  AND  (E.AGREEMENT_LABEL IS NULL OR E.ORIGIN_COUNTRY_CD = 'KOR'                -- 협정 세율은 원산지가 한국이거나
        OR E.ORIGIN_COUNTRY_CD IS NULL)                                         -- 원산지 구분이 없는 행만
ORDER BY E.NATIONAL_CD_RAW, E.AGREEMENT_LABEL NULLS FIRST,                      -- 세번, 협정(없는 행 먼저),
         E.RATE_KIND_CD, E.TARIFF_ENTRY_ID, C.COMPONENT_NO                      -- 세율 구분, 세율 행, 구성 요소 순
```

처리 순서: (1) 세율 행(`E`)을 수입 관세 영역·원천 파일·출처와 `JOIN`해요. (2) 품명·세율 구분 이름·용도 이름·구성 요소를 `LEFT JOIN`해요(없어도 세율 행은 나와요). (3) `WHERE`로 영역·HS6·허용 원천·유효기간·협정 조건을 적용해요. (4) 세번·협정·세율 구분·세율 행·구성 요소 순으로 정렬해요.

**실제 값 넣은 쿼리:** [12 관세율](실행쿼리/12_tariff_select_rates.sql)

> **2026-12-24 변경.** `select_heading_sixes`와 `select_national_codes`는 이제 규정 단계(`rule_agent`) 안에서 호와 소호가 선정됐을 때 읽어요([품목분류 단계·상태 설계](../품목분류_단계_상태_설계.md)). 쿼리는 그대로예요. 규정 단계에서 읽지 않은 6자리의 세번만 컨트롤러가 화면용으로 더 읽어요. 실제 Oracle에서 읽기 전용으로 실행해 확인했어요. 아래 문장은 처음 추가했을 때의 기록이에요.
>
> **2026-12-22 추가.** 답변이 끝난 뒤 컨트롤러가 화면에 보일 값을 따로 읽는 조회예요. LangGraph 노드 밖에서 돌고, 실패해도 답변은 그대로 둬요(빈 값 → 화면은 6자리 표기 유지·6자리 질문 없음·수입 요건 `확인 필요`). 네 패키지가 같은 화면을 쓰게 되면서 네 패키지에 모두 들어갔어요. 이 환경에서는 실제 DB 실행 기록이 없고 시험은 가짜 저장소로만 했어요.

### 3.13 `select_national_codes`: HS 6자리 아래 한국 10자리 세번

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | 결과 조립 때 후보 HS6 또는 답변·질문 칸에 이름이 나온 6자리가 있을 때만. 차단·업무 범위 밖이면 건너뜀. 캐시 없음 |
| 호출 클래스·메서드 | `TradeController.respond` → `screen_lookups` → `national_codes` → `TradeRepository.national_codes` → `select("select_national_codes")` |
| 조회 목적 | 후보 6자리 아래 한국 HSK 10자리 세번과 품명을 읽어요. 화면의 `8482.10-□□□□ · 세번 N개` 표기, 6자리가 하나로 정해졌을 때의 10자리 보기 질문, 세율 칸의 `번호: 세율` 에 써요 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ARTIFACT_IDS_JSON` | HS_CODE 정책이 허용한 원천 파일 ID | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:HS6_JSON` | 조회할 HS 6자리 | `json.dumps(codes)` (6자리만, 중복 제거) | JSON 문자열 배열(예: `["848210"]`) |
| `:AS_OF_DATE` | 질문 기준일 | `result.reference.evaluated_date`, 없으면 오늘 | `YYYYMMDD` |

**파라미터 SQL 원문**

<!-- query-source: sql simple select_national_codes -->
```sql
-- name: select_national_codes
-- HS 6자리 아래 한국 10자리 세번과 품명 (화면에서 6자리까지만 좁혀진 후보를 "8482.10-□□□□ · 세번 3개"로 보이고, 하나뿐이면 10자리로 쓰려고).
-- 판본은 select_hs_headings 와 같게 하나만 쓴다: 기준일을 포함하는 판본, 없으면 가장 최근 판본. HS_CODE 정책이 허용한 원천 파일의 행만.
WITH USABLE AS (
    SELECT DISTINCT V.TERRITORY_KIND_CD, V.TERRITORY_ID, V.HS_EDITION_ID, V.HS_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V
    WHERE V.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
), EDITION AS (
    SELECT X.TERRITORY_KIND_CD, X.TERRITORY_ID, X.HS_EDITION_ID
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION X
    WHERE X.SCHEME_CD = 'KOREAN_HSK'
      AND EXISTS (SELECT 1 FROM USABLE U WHERE U.TERRITORY_KIND_CD = X.TERRITORY_KIND_CD
                  AND U.TERRITORY_ID = X.TERRITORY_ID AND U.HS_EDITION_ID = X.HS_EDITION_ID)
    ORDER BY CASE WHEN :AS_OF_DATE BETWEEN X.VALID_START_DATE AND X.VALID_END_DATE THEN 0 ELSE 1 END,
             X.VALID_START_DATE DESC
    FETCH FIRST 1 ROWS ONLY
)
SELECT SUBSTR(C.HS_CD, 1, 6) AS HS6, C.HS_CD AS HS_CODE, C.NM_KO AS NAME_KO
FROM EDITION E
JOIN USABLE U
  ON U.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD AND U.TERRITORY_ID = E.TERRITORY_ID AND U.HS_EDITION_ID = E.HS_EDITION_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C
  ON C.TERRITORY_KIND_CD = U.TERRITORY_KIND_CD AND C.TERRITORY_ID = U.TERRITORY_ID
 AND C.HS_EDITION_ID = U.HS_EDITION_ID AND C.HS_CD = U.HS_CD
WHERE LENGTH(C.HS_CD) = 10
  AND SUBSTR(C.HS_CD, 1, 6) IN (SELECT Y.CODE FROM JSON_TABLE(:HS6_JSON, '$[*]' COLUMNS (CODE VARCHAR2(6) PATH '$')) Y)
ORDER BY C.HS_CD
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `HS6` | HS 6자리 |
| `HS_CODE` | 10자리 세번 |
| `NAME_KO` | 한국어 품명 |

**실제 실행 결과.** 이 환경에서 실행한 기록은 없어요(시험은 가짜 저장소).

**다음 단계로 넘기는 값.** `{6자리: [{code, name}]}`. 표에 없는 6자리는 빈 목록이고, 화면은 6자리 표기를 그대로 둬요. 조회가 실패하면 빈 dict 로 두고 답변은 막지 않아요.

### 3.14 `select_heading_sixes`: 호(4자리) 아래 6자리와 5자리 묶음 이름

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | 결과 조립 때 후보 HS6 가 있을 때만(호 = 앞 4자리). 차단·업무 범위 밖이면 건너뜀. 캐시 없음 |
| 호출 클래스·메서드 | `TradeWorkflowService` 규정 단계 → `ClassificationStageService.lookup` → `TradeRepository.heading_sixes` → `select("select_heading_sixes")` |
| 조회 목적 | 후보 호 아래 한국 HSK 6자리 소호, 품명, 바로 위 5자리 묶음 이름을 읽어요. 소호 단계에서 고를 수 있는 번호를 정하고, 소호가 하나뿐인지 확인하는 데 써요 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ARTIFACT_IDS_JSON` | HS_CODE 정책이 허용한 원천 파일 ID | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:HEADINGS_JSON` | 조회할 호 4자리 | `json.dumps(codes)` (4자리만, 중복 제거) | JSON 문자열 배열(예: `["8482"]`) |
| `:AS_OF_DATE` | 질문 기준일 | `result.reference.evaluated_date`, 없으면 오늘 | `YYYYMMDD` |

**파라미터 SQL 원문**

<!-- query-source: sql simple select_heading_sixes -->
```sql
-- name: select_heading_sixes
-- 호(4자리) 아래 한국 HSK 6자리 소호와 품명, 바로 위 5자리 묶음 이름 (화면의 6자리 질문 보기용. "기타"만으로는 어느 묶음인지 몰라서 묶음 이름을 함께 읽는다).
-- 판본은 select_national_codes 와 같게 하나만 쓴다: 기준일을 포함하는 판본, 없으면 가장 최근 판본. HS_CODE 정책이 허용한 원천 파일의 행만.
WITH USABLE AS (
    SELECT DISTINCT V.TERRITORY_KIND_CD, V.TERRITORY_ID, V.HS_EDITION_ID, V.HS_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V
    WHERE V.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
), EDITION AS (
    SELECT X.TERRITORY_KIND_CD, X.TERRITORY_ID, X.HS_EDITION_ID
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION X
    WHERE X.SCHEME_CD = 'KOREAN_HSK'
      AND EXISTS (SELECT 1 FROM USABLE U WHERE U.TERRITORY_KIND_CD = X.TERRITORY_KIND_CD
                  AND U.TERRITORY_ID = X.TERRITORY_ID AND U.HS_EDITION_ID = X.HS_EDITION_ID)
    ORDER BY CASE WHEN :AS_OF_DATE BETWEEN X.VALID_START_DATE AND X.VALID_END_DATE THEN 0 ELSE 1 END,
             X.VALID_START_DATE DESC
    FETCH FIRST 1 ROWS ONLY
)
SELECT SUBSTR(C.HS_CD, 1, 4) AS HEADING, C.HS_CD AS HS6, C.NM_KO AS NAME_KO,
       CASE WHEN LENGTH(P.HS_CD) = 5 THEN P.NM_KO END AS GROUP_NAME_KO                    -- 5자리 묶음 이름 (바로 위가 호면 비움)
FROM EDITION E
JOIN USABLE U
  ON U.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD AND U.TERRITORY_ID = E.TERRITORY_ID AND U.HS_EDITION_ID = E.HS_EDITION_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C
  ON C.TERRITORY_KIND_CD = U.TERRITORY_KIND_CD AND C.TERRITORY_ID = U.TERRITORY_ID
 AND C.HS_EDITION_ID = U.HS_EDITION_ID AND C.HS_CD = U.HS_CD
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD P
  ON P.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD AND P.TERRITORY_ID = C.TERRITORY_ID
 AND P.HS_EDITION_ID = C.HS_EDITION_ID AND P.HS_CD = C.PARENT_HS_CD
WHERE LENGTH(C.HS_CD) = 6
  AND SUBSTR(C.HS_CD, 1, 4) IN (SELECT Y.CODE FROM JSON_TABLE(:HEADINGS_JSON, '$[*]' COLUMNS (CODE VARCHAR2(4) PATH '$')) Y)
ORDER BY C.HS_CD
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `HEADING` | 호 4자리 |
| `HS6` | 6자리 소호 |
| `NAME_KO` | 한국어 품명 |
| `GROUP_NAME_KO` | 바로 위 5자리 묶음 이름(바로 위가 호면 비움) |

**실제 실행 결과.** 이 환경에서 실행한 기록은 없어요(시험은 가짜 저장소).

**다음 단계로 넘기는 값.** `{호: [{code, name, group}]}`. 소호 단계(`judge_subheading`)가 이 목록 안에서만 번호를 선정해요. 조회가 실패하면 이미 읽어 둔 품명 행으로 대신해요.

### 3.15 `select_customs_confirm_checks`: 수입 요건 조회 기록 수

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | 결과 조립 때 후보 HS6 가 있을 때만. 차단·업무 범위 밖이면 건너뜀. 캐시 없음 |
| 호출 클래스·메서드 | `TradeController.respond` → `screen_lookups` → `customs_requirements` → `TradeRepository.customs_confirm` → `select("select_customs_confirm_checks")` |
| 조회 목적 | HS 6자리마다 수입 요건(세관장 확인 대상)을 정상 조회한 10자리 번호 수와, 같은 판본 품목 코드 표의 10자리 번호 수를 세요. 일부만 조회됐으면 화면은 `확인 필요(10자리 N개 중 M개)` 로 보여요 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:HS6_JSON` | 조회할 HS 6자리 | `json.dumps(list(dict.fromkeys(hs6_codes)))` | JSON 문자열 배열 |
| `:IMEX_CD` | 수출입 구분 | 기본값 `"2"`(수입) | 문자 1자리 |
| `:AS_OF_DATE` | 판본 기준일 | 오늘(`today_text()`) | `YYYYMMDD` |

**파라미터 SQL 원문**

<!-- query-source: sql simple select_customs_confirm_checks -->
```sql
-- name: select_customs_confirm_checks
-- 세관장 확인 대상(수입 요건) 조회 기록: HS 6자리마다 정상 조회한 10자리 번호 수 (요건 0건 번호 포함). 한국 관세 영역·기준일에 유효한 한국 HSK 판본만.
-- TOTAL 은 같은 판본 품목 코드 표(TCA_HS_CD)에 있는 그 6자리 아래 10자리 번호 수. CHECKED 가 TOTAL 보다 적으면 수집이 덜 된 번호다.
-- 테이블: TCA_CSTM_CFRM_CHK (DDL 150, 적재 tools/data_pipeline/load_customs_confirm.py). 0건이면 화면은 "확인 필요"
SELECT C.HS6_CD AS HS6, COUNT(*) AS CHECKED,
       (SELECT COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H
         WHERE H.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD AND H.TERRITORY_ID = C.TERRITORY_ID AND H.HS_EDITION_ID = C.HS_EDITION_ID
           AND LENGTH(H.HS_CD) = 10 AND H.HS_CD LIKE C.HS6_CD || '%') AS TOTAL
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CSTM_CFRM_CHK C
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T
  ON T.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD AND T.TERRITORY_ID = C.TERRITORY_ID AND T.TERRITORY_CD = 'KOR'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION E
  ON E.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD AND E.TERRITORY_ID = C.TERRITORY_ID AND E.HS_EDITION_ID = C.HS_EDITION_ID
 AND E.SCHEME_CD = 'KOREAN_HSK' AND NVL(E.VALID_START_DATE, '00000101') <= :AS_OF_DATE AND NVL(E.VALID_END_DATE, '99991231') >= :AS_OF_DATE
WHERE C.IMEX_CD = :IMEX_CD AND C.RESULT_CD = 'OK'
  AND C.HS6_CD IN (SELECT X.CODE FROM JSON_TABLE(:HS6_JSON, '$[*]' COLUMNS (CODE VARCHAR2(6) PATH '$')) X)
GROUP BY C.TERRITORY_KIND_CD, C.TERRITORY_ID, C.HS_EDITION_ID, C.HS6_CD
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `HS6` | HS 6자리 |
| `CHECKED` | 정상 조회한 10자리 번호 수(요건 0건 번호 포함) |
| `TOTAL` | 같은 판본 품목 코드 표의 10자리 번호 수 |

**실제 실행 결과.** 이 환경에서 실행한 기록은 없어요(시험은 가짜 저장소).

**다음 단계로 넘기는 값.** `{6자리: {checked, total, items}}` 의 `checked`·`total`. 테이블이 아직 없거나 조회가 실패하면 `None` 이고 화면은 `확인 필요`.

### 3.16 `select_customs_confirm_items`: 수입 요건 줄

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | `select_customs_confirm_checks` 바로 뒤에 같은 입력으로 |
| 호출 클래스·메서드 | `TradeController.respond` → `screen_lookups` → `customs_requirements` → `TradeRepository.customs_confirm` → `select("select_customs_confirm_items")` |
| 조회 목적 | 10자리 번호와 요건 기준의 연결(`TCA_CSTM_CFRM_LINK`)에서 확인 법령·요건 승인 기관(공통코드 이름)·확인 서류·적용 시작일을 읽어요. 같은 번호·법령·기관이 시작일만 다르면 가장 늦은 줄만 써요 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:HS6_JSON` | 조회할 HS 6자리 | `json.dumps(list(dict.fromkeys(hs6_codes)))` | JSON 문자열 배열 |
| `:IMEX_CD` | 수출입 구분 | 기본값 `"2"`(수입) | 문자 1자리 |
| `:AS_OF_DATE` | 기준일 | 오늘(`today_text()`) | `YYYYMMDD` |

**파라미터 SQL 원문**

<!-- query-source: sql simple select_customs_confirm_items -->
```sql
-- name: select_customs_confirm_items
-- 세관장 확인 요건: 10자리 번호와 요건 기준의 연결(TCA_CSTM_CFRM_LINK) → 기준(TCA_CSTM_CFRM)의 확인 법령·요건 승인 기관
-- (이름은 공통코드 CFRM_LAW·CFRM_AGNC)·확인 서류, 연결의 적용 시작일. 기준일에 유효한 연결만.
-- 같은 번호에 법령·기관이 같은 요건이 시작일만 달리 여러 줄이면 시작일이 가장 늦은 줄만 쓴다.
SELECT HS6, HS_CD, LAW_CD, LAW_NM, AGENCY_CD, AGENCY_NM, DOC_NM, START_DATE
FROM (
    SELECT L.HS6_CD AS HS6, L.HS_CD, C.CFRM_LAW_CD AS LAW_CD, N.CMN_CD_NM AS LAW_NM, C.APRV_AGNC_CD AS AGENCY_CD,
           A.CMN_CD_NM AS AGENCY_NM, C.CFRM_DOC_NM AS DOC_NM, L.VALID_START_DATE AS START_DATE,
           ROW_NUMBER() OVER (PARTITION BY L.HS_CD, C.CFRM_LAW_CD, C.APRV_AGNC_CD ORDER BY L.VALID_START_DATE DESC) AS RN
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CSTM_CFRM_LINK L
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CSTM_CFRM C ON C.CSTM_CFRM_ID = L.CSTM_CFRM_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T
      ON T.TERRITORY_KIND_CD = L.TERRITORY_KIND_CD AND T.TERRITORY_ID = L.TERRITORY_ID AND T.TERRITORY_CD = 'KOR'
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION E
      ON E.TERRITORY_KIND_CD = L.TERRITORY_KIND_CD AND E.TERRITORY_ID = L.TERRITORY_ID AND E.HS_EDITION_ID = L.HS_EDITION_ID
     AND E.SCHEME_CD = 'KOREAN_HSK' AND NVL(E.VALID_START_DATE, '00000101') <= :AS_OF_DATE AND NVL(E.VALID_END_DATE, '99991231') >= :AS_OF_DATE
    LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD N ON N.CMN_CD_GRP_ID = 'CFRM_LAW' AND N.CMN_CD = C.CFRM_LAW_CD
    LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD A ON A.CMN_CD_GRP_ID = 'CFRM_AGNC' AND A.CMN_CD = C.APRV_AGNC_CD
    WHERE C.IMEX_CD = :IMEX_CD AND L.VALID_START_DATE <= :AS_OF_DATE AND L.VALID_END_DATE >= :AS_OF_DATE
      AND L.HS6_CD IN (SELECT X.CODE FROM JSON_TABLE(:HS6_JSON, '$[*]' COLUMNS (CODE VARCHAR2(6) PATH '$')) X)
)
WHERE RN = 1
ORDER BY HS_CD, LAW_NM, AGENCY_NM
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `HS6` | HS 6자리 |
| `HS_CD` | 10자리 번호 |
| `LAW_CD·LAW_NM` | 확인 법령 코드·이름 |
| `AGENCY_CD·AGENCY_NM` | 요건 승인 기관 코드·이름 |
| `DOC_NM` | 확인 서류 |
| `START_DATE` | 연결의 적용 시작일 |

**실제 실행 결과.** 이 환경에서 실행한 기록은 없어요(시험은 가짜 저장소).

**다음 단계로 넘기는 값.** `{6자리: {..., items: [{hs_cd, law_cd, law_nm, agency_cd, agency_nm, doc_nm, start_date}]}}`. 화면의 수입 요건 줄과 자세히 보기가 써요.

### 3.90 2026-12-26 기준 추가·변경 조회

아래 두 문장은 2026-12-25~26에 더해졌어요. 모두 읽기 전용이고 `simple/repository/trade_repository.sql` 가 원문이에요. 이 절의 쿼리는 문서를 쓰며 실행하지 않아 실측 결과가 없어요.

#### 3.90.1 `select_item_names`: 질문 낱말이 품목 이름에 있는지 확인

| 항목 | 내용 |
|---|---|
| 실행 시점·조건 | `planner` 의 질문 분석에서 의도가 불분명할 때만 (`needs_names`) |
| 호출 | `TradePlannerService.analyze` → `TradeRepository.item_names` |
| 다음 단계 | 이름이 있으면 그 이름을 알려 주고 질문 분석을 한 번 더 해요. 없다고 의도를 바꾸지는 않아요 |

<!-- query-source: sql simple select_item_names -->
```sql
-- name: select_item_names
-- 질문 속 말이 들어 있는 품목분류명 (의도가 불분명한 질문에서 물품 이름인지 볼 때만 사용). 짧은 이름부터
SELECT DISTINCT C.NM_KO AS NAME, LENGTH(C.NM_KO) AS NAME_LENGTH
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C
JOIN JSON_TABLE(:WORDS_JSON, '$[*]' COLUMNS (WORD VARCHAR2(200 CHAR) PATH '$')) W
  ON INSTR(C.NM_KO, W.WORD) > 0
WHERE EXISTS (SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V
              WHERE V.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD AND V.TERRITORY_ID = C.TERRITORY_ID
                AND V.HS_EDITION_ID = C.HS_EDITION_ID AND V.HS_CD = C.HS_CD
                AND V.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
ORDER BY NAME_LENGTH, NAME
FETCH FIRST 8 ROWS ONLY
```

#### 3.90.2 `select_standard_items`: 관세청 표준품명과 규격 항목

| 항목 | 내용 |
|---|---|
| 실행 시점·조건 | 고른 10자리 번호의 상세 정보·서식을 화면에서 만들 때. 번호별로 프로세스 캐시 |
| 호출 | `standard_items` (`trade_form_reference_service.py`) → `TradeRepository.standard_item_lines` |
| 다음 단계 | 신고할 때 적는 항목을 알려 주는 참고 자료예요. 번호를 정하는 근거나 이 물품의 사실로 쓰지 않아요 |

<!-- query-source: sql simple select_standard_items -->
```sql
-- name: select_standard_items
-- 관세청 표준품명과 규격 줄 (HSK 10자리 정확 조회). 테이블: TCA_STANDARD_ITEM_NM, TCA_STANDARD_ITEM_SPEC (관세청 표준품명 파일)
-- 정책이 허용한 원천 파일과 기준일에 유효한 줄만. 규격이 없는 품명은 규격 열이 빈 한 줄. 순서는 원천 파일의 줄 순서
SELECT N.ITEM_NM_NO AS ITEM_NO, N.ITEM_NM AS ITEM_NAME, N.NM_KO AS NAME_KO, N.NM_EN AS NAME_EN,
       S.SOURCE_SPEC_NO AS SPEC_NO, S.SOURCE_SPEC_ORDER AS SPEC_ORDER, S.SPEC_NM_KO AS SPEC_NAME, S.SPEC_VALUE AS SPEC_VALUE,
       S.DETAIL_TEXT AS DETAIL, S.USAGE_RAW AS USAGE_NOTE
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_STANDARD_ITEM_NM N
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_STANDARD_ITEM_SPEC S
  ON S.TERRITORY_KIND_CD = N.TERRITORY_KIND_CD AND S.TERRITORY_ID = N.TERRITORY_ID AND S.HS_EDITION_ID = N.HS_EDITION_ID
 AND S.HS_CD = N.HS_CD AND S.ITEM_NM_NO = N.ITEM_NM_NO
WHERE N.HS_CD = :HS_CODE
  AND S.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
  AND :AS_OF_DATE BETWEEN S.VALID_START_DATE AND S.VALID_END_DATE
ORDER BY N.ITEM_NM_NO, S.SHEET_NO, S.ROW_NO
```

#### 3.90.3 기존 조회의 호출 지점 변화

- `select_heading_sixes`·`select_national_codes`: 화면 표시와 **세트·비교 물품의 단계 판단**에서 불러요. 후보 트리 구성은 2026-12-26부터 3.91절의 `select_code_tree` 를 써요.
- 수입 요건 조회(`select_customs_confirm_checks`·`select_customs_confirm_items`): 결과 정리(Controller) 외에, 번호를 고른 뒤 **이어 묻는 차례의 `answer_agent`** 도 불러요.
- `[실행쿼리](실행쿼리/)` 의 파일과 앞 절의 실행 결과 가운데 `select_decisions` 은 원문이 바뀌기 전 값이에요.

### 3.91 `select_code_tree`: 후보 트리의 계층을 DB 관계로 한 번에 읽기 (2026-12-26, `3a8215ab`)

| 항목 | 내용 |
|---|---|
| 실행 시점 | `rule_agent` 가 후보 트리를 만들 때 한 번 (`TradeWorkflowService.tree_work`). 화면에서 펼치고 고를 때는 조회하지 않아요 |
| 호출 | `TradeRepository.code_tree(policy, headings, as_of)` |
| 따라가는 것 | `PARENT_HS_CD` 를 `CONNECT BY NOCYCLE` 로. 5자리와 7~9자리 중간 묶음도 함께 |
| 반환 | `code`, `parent`(DB 의 부모 번호), `name` |
| 다음 처리 | `build_nodes(owners, heading_names, rows)` 가 화면용 트리로 바꿔요. 중간 묶음은 번호 없는 이름(`groups`)이 되고, 고를 수 있는 것은 6·10자리뿐이에요 |

```mermaid
flowchart LR
    R["rule_agent<br/>좁힌 4자리 호"] -->|"code_tree()"| Q["select_code_tree<br/>호 아래 전체를 한 번에"]
    Q -->|"code · parent · name"| B["build_nodes<br/>중간 묶음은 groups 로"]
    B --> T["후보 트리 · 번호 검토 · 물품 설명"]
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    class R,B agent
    class Q search
    class T ctrl
```

<!-- query-source: sql simple select_code_tree -->
```sql
-- name: select_code_tree
-- 호(4자리) 아래 한국 HSK 번호 전체를 부모 관계(PARENT_HS_CD)로 한 번에 읽음. 5·7~9자리 중간 묶음도 함께 (화면의 후보 트리, 물품 설명, 고른 번호 검토용)
-- 판본은 select_national_codes 와 같게 하나만 쓴다. 고를 수 있는 6·10자리는 HS_CODE 정책이 허용한 원천 파일의 행만, 중간 묶음은 그 이름만 씀
WITH USABLE AS (
    SELECT DISTINCT V.TERRITORY_KIND_CD, V.TERRITORY_ID, V.HS_EDITION_ID, V.HS_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V
    WHERE V.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
), EDITION AS (
    SELECT X.TERRITORY_KIND_CD, X.TERRITORY_ID, X.HS_EDITION_ID
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION X
    WHERE X.SCHEME_CD = 'KOREAN_HSK'
      AND EXISTS (SELECT 1 FROM USABLE U WHERE U.TERRITORY_KIND_CD = X.TERRITORY_KIND_CD
                  AND U.TERRITORY_ID = X.TERRITORY_ID AND U.HS_EDITION_ID = X.HS_EDITION_ID)
    ORDER BY CASE WHEN :AS_OF_DATE BETWEEN X.VALID_START_DATE AND X.VALID_END_DATE THEN 0 ELSE 1 END,
             X.VALID_START_DATE DESC
    FETCH FIRST 1 ROWS ONLY
), CODES AS (
    SELECT C.TERRITORY_KIND_CD, C.TERRITORY_ID, C.HS_EDITION_ID, C.HS_CD, C.PARENT_HS_CD, C.NM_KO
    FROM EDITION E
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C
      ON C.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD AND C.TERRITORY_ID = E.TERRITORY_ID AND C.HS_EDITION_ID = E.HS_EDITION_ID
), TREE AS (
    SELECT T.*
    FROM CODES T
    START WITH LENGTH(T.PARENT_HS_CD) = 2                                                -- 류 바로 아래 번호부터 (호, 호 없이 류에 달린 242400)
           AND SUBSTR(T.HS_CD, 1, 4) IN (SELECT Y.CODE FROM JSON_TABLE(:HEADINGS_JSON, '$[*]' COLUMNS (CODE VARCHAR2(4) PATH '$')) Y)
    CONNECT BY NOCYCLE PRIOR T.HS_CD = T.PARENT_HS_CD
)
SELECT T.HS_CD AS HS_CODE, T.PARENT_HS_CD AS PARENT_CODE, T.NM_KO AS NAME_KO
FROM TREE T
LEFT JOIN USABLE U
  ON U.TERRITORY_KIND_CD = T.TERRITORY_KIND_CD AND U.TERRITORY_ID = T.TERRITORY_ID
 AND U.HS_EDITION_ID = T.HS_EDITION_ID AND U.HS_CD = T.HS_CD
WHERE U.HS_CD IS NOT NULL OR LENGTH(T.HS_CD) NOT IN (6, 10)
ORDER BY T.HS_CD
```

- `select_heading_sixes`·`select_national_codes` 는 **없애지 않았어요.** 후보 트리 구성에서만 빠졌고, 세트·비교 물품의 단계 판단과 화면 표시(10자리 세번)에는 계속 써요.
- 측정(개발 시 읽기 전용, 호 5개 9회 중앙값): 조회 두 번 329ms → 한 번 209ms. 이 문서를 쓰며 다시 실행하지 않았어요. 설명은 [후보 트리 설계 10차 개선](../품목분류_후보트리_설계.md#10차-개선-db-관계로-계층-한-번에-조회-결과-위쪽의-분류-경로-2026-12-26)에 있어요.

## 4. 실제 값을 넣은 실행 쿼리

바인드 자리에 실제 값을 넣은 쿼리 파일이에요. 2026-12-20 읽기 전용 재현 실행에서 기록했고, 파일 이름 앞 번호가 실행 순서예요. 그대로 복사해 읽기 전용 세션에서 실행할 수 있어요.

| 번호 | 단계 | 파일 |
|---|---|---|
| 00 | 초기화 | [00_init_select_schema_check.sql](실행쿼리/00_init_select_schema_check.sql) |
| 01 | 초기화 | [01_init_select_territories.sql](실행쿼리/01_init_select_territories.sql) |
| 02 | 초기화 | [02_init_select_sources.sql](실행쿼리/02_init_select_sources.sql) |
| 03 | 초기화 | [03_init_select_usage_policy.sql](실행쿼리/03_init_select_usage_policy.sql) |
| 04 | 초기화 | [04_init_select_chunks.sql](실행쿼리/04_init_select_chunks.sql) |
| 05 | 초기화 | [05_init_select_hs_headings.sql](실행쿼리/05_init_select_hs_headings.sql) |
| 06 | 계획 | [06_plan_select_tariff_artifacts.sql](실행쿼리/06_plan_select_tariff_artifacts.sql) |
| 07 | 검색 | [07_retrieval_select_chunks_by_vector.sql](실행쿼리/07_retrieval_select_chunks_by_vector.sql) |
| 08 | 검색 | [08_retrieval_select_chunks_by_vector.sql](실행쿼리/08_retrieval_select_chunks_by_vector.sql) |
| 09 | 검색 | [09_retrieval_select_decisions.sql](실행쿼리/09_retrieval_select_decisions.sql) |
| 10 | 검색 | [10_retrieval_select_decision_items.sql](실행쿼리/10_retrieval_select_decision_items.sql) |
| 11 | 관세율 | [11_tariff_select_tariff_artifacts.sql](실행쿼리/11_tariff_select_tariff_artifacts.sql) |
| 12 | 관세율 | [12_tariff_select_rates.sql](실행쿼리/12_tariff_select_rates.sql) |
| 13 | 연번 | [13_entry_select_decision_ids_by_entry.sql](실행쿼리/13_entry_select_decision_ids_by_entry.sql) |
| 14 | 요청 끝 | [14_post_select_usage_policy.sql](실행쿼리/14_post_select_usage_policy.sql) |

## 5. Python 처리와 데이터 전달

### 5.1 이용 정책 필터와 실제 바인드 값

모든 검색·조회 SQL은 `DataUsagePolicy`가 허용한 **원천 파일 ID 목록**을 JSON 배열 문자열로 받아 `JSON_TABLE`로 펼쳐 `SOURCE_ARTIFACT_ID IN (...)`으로 걸러요. 기준 정보(`select_territories`, `select_sources`, `select_tariff_artifacts`)는 업무 데이터 값을 내지 않아 거르지 않아요. 아래는 [로그 12-17]에서 확인한 실제 바인드 값이에요(당시 `simple_project`의 분리 SQL, `simple`과 같은 문장).

| 바인드 | 문장 | 실제 값 [로그 12-17] |
|---|---|---|
| `QUERY_VECTOR` | `select_chunks_by_vector` | 질문 임베딩 1,536개 실수(앞부분 `[0.00725555419921875, -0.00846099853515625, -0.05401611328125, ...]`) |
| `DOCUMENT_KIND` | 〃 | `'CLASSIFICATION_DECISION'` 또는 `'CLASSIFICATION_RULE'` |
| `ARTIFACT_IDS_JSON` | 〃 | 관세청 품목분류 고시 `["20261211_000017"]`, 해석 규정 `["20261211_000018"]` |
| `LIMIT_COUNT` | 〃 | `20` |
| `IDS_JSON` | `select_decisions` | `["20261211_000376", "20261211_000024", "20261211_000178", "20261211_000187", "20261211_000409"]` |
| `IDS_JSON` | `select_decision_items` | 허용된 결정 ID 5개(`..._000024`, `_000178`, `_000187`, `_000376`, `_000409`) |
| `TERRITORIES_JSON` | `select_tariff_artifacts` | `["VNM"]` |
| `TERRITORIES_JSON`, `HS6_JSON`, `ARTIFACT_IDS_JSON` | `select_rates` | `["KOR"]`, `["940180", "854231"]`, `["20261211_000005"]`(한국 관세율 원천 파일) |
| `AS_OF_DATE`, `CONFIRMED_ONLY` | 〃 | `'20261217'`, `0` |
| `NAME_IDS_JSON` | 〃 | HS 품명 원천 ID 목록(`20261211_000001`, `_000002`, `_000006`, `_000007` 등 여러 개) |

`select_rates`의 위 값은 같은 날 21:53의 별도 실행이며 질문 머리글이 로그에 없어요. 반환 행은 193행과 124행이었어요. [실측 12-19]에서는 `NAME_IDS_JSON = ["20261211_000001","20261211_000002","20261211_000008","20261211_000011"]`이었어요.

### 5.2 키워드 BM25 [소스]

| 항목 | 내용 |
|---|---|
| 실행 위치 | **Python 메모리**(`Corpus`, [소스](../../../simple/service/trade_search_service.py)). Oracle은 색인 입력만 줘요 |
| 대상 1: 청크 | `select_chunks`가 읽은 청크 887행. 문서 한 건은 `unit_locator`(예: 연번·통칙 위치) + `chunk_body`를 이어 붙인 문자열이에요. 관세청 품목분류 고시와 해석 규정을 `document_kind`로 나눠 검색해요 |
| 대상 2: 품명 | `select_hs_headings`가 읽은 HS6 5,613행. 한 건은 `heading_name_ko`(상위 호 품명) + `name_ko` + `name_en`이에요 |
| 형태소 | Kiwi. 명사(`N*`)·동사(`V*`)와 외래어·숫자·한자·어근(`SL`,`SN`,`SH`,`XR`) 토큰의 표면형만 남기고, 질문에서는 일반어 불용어(관세, 세율, 수입, 품목, 번호 등)를 빼요 |
| 점수 | `rank_bm25`의 `BM25Okapi`. 매개변수를 지정하지 않아 라이브러리 기본값(k1 1.5, b 0.75, epsilon 0.25)이에요. 점수가 0 이하이면 결과에서 빼요 |
| 결과 | 청크: 문서 종류별 상위 `SEARCH_TOP_K = 20`의 청크 ID. 품명: 구성품당 상위 `HS_NAME_TOP_K = 8`의 HS6 |

원리 요약: 질문 단어가 청크에 **자주 나오면서 전체 청크에서는 드문 단어**일수록 점수가 높아요. 연번 번호나 "립스틱" 같은 정확한 단어를 놓치지 않아요. 뜻이 같아도 단어가 다르면 찾지 못하아요(그래서 벡터 검색을 함께 써요).

### 5.3 RRF 결합 [소스]

실행 위치는 **Python 메모리**(`rrf_fusion`)예요. Oracle SQL이 순위를 합치지 않아요.

- 벡터 순위 목록과 BM25 순위 목록에서, `r`위인 청크 ID에 `1 / (RRF_C + r)`을 더해요(`RRF_C = 60`). 점수는 합이 큰 순, 같으면 ID 순이며 상위 `FUSED_TOP_K = 12`를 써요. 한쪽에만 있는 청크도 그 한쪽 점수로 올라요.
- `simple`은 검색어가 하나예요(`analysis.search_query`).
- 관세청 품목분류 고시는 최대 `MAX_CASES = 5`, 해석 규정은 `MAX_RULES = 3`까지 근거로 써요. 해석 규정은 질문·결정 원문이 인용한 통칙·주를 코퍼스에서 먼저 찾고(`find_rule`, DB 조회 없음) 검색 결과를 뒤에 붙여요.

**[계산] RRF 산술 예.** [기록 12-11]의 블루투스 이어폰 질문에서 청크별 (벡터 순위, 키워드 순위)는 연번 592 (1, 1), 연번 480 (2, 14), 연번 406 (3, 4), 연번 405 (4, 11)이었어요. 이 순위로 RRF를 계산하면 다음과 같아요.

| 연번 | 벡터 순위 | 키워드 순위 | RRF 점수 = 1/(60+벡터) + 1/(60+키워드) |
|---:|---:|---:|---:|
| 592 | 1 | 1 | 0.016393 + 0.016393 = **0.032787** |
| 406 | 3 | 4 | 0.015873 + 0.015625 = 0.031498 |
| 405 | 4 | 11 | 0.015625 + 0.014085 = 0.029710 |
| 480 | 2 | 14 | 0.016129 + 0.013514 = 0.029643 |

순수 RRF 순서는 592 → 406 → 405 → 480이에요. 당시 기록의 최종 순위(592, 480, 406, 405)와 다른 것은 12-11 실행이 LLM 재순위화를 쓰던 시기라서예요. 재순위화는 같은 날 `e312b98`에서 제거되었고 현재 코드는 RRF 순서를 그대로 써요.

### 5.4 HS 후보 풀과 관세율 대상

질문에 HS·HSK 번호가 있으면 검색 없이 그 번호로 관세율을 바로 조회해요. 번호가 없으면 아래 후보 풀에서 HS6를 얻어요.

| 경우 | 데이터 | 실행 위치 |
|---|---|---|
| 질문에 적힌 6자리 이상 번호 | 앞 6자리를 `:HS6_JSON`에 바인드. 10자리(HSK)이면 **SQL은 6자리로 읽고**, Python `tariff_document`가 `NATIONAL_CD_RAW`가 입력 번호로 시작하는 세번만 남겨요. 일치하는 세번이 없으면 6자리 전체를 보여요 | SQL + Python |
| 번호가 없고 물품만 있는 질문 | 후보 풀 = ① 근거 관세청 품목분류 고시의 `DECIDED` HS6(`select_decision_items`) + ② 구성품 이름 BM25 상위 8개 품명(`select_hs_headings`의 6자리). 후보에 현행 HS 품명이 있어야 해요 | SQL 결과 + Python BM25 |
| 규정 단계를 쓴 질문 (2026-12-21 `e900485`, 기본 켬) | 후보 풀 = ① 근거 관세청 품목분류 고시의 `DECIDED` HS6 + ② `rule_agent`가 고른 4자리 호 아래의 6자리 전부(`select_hs_headings` 행 중 앞 4자리가 같은 것). 품명 BM25는 규정 단계가 호를 하나도 못 골랐을 때만 써요. 이 후보를 `rule_agent`가 만들고 `data_agent`는 다시 고르지 않아요. 사용자가 답한 사실은 질문 뒤에 붙어 후보 고르기 입력에 들어가요 | SQL 결과 + Python |
| 후보에서 최종 선택 | LLM이 **후보 풀 안에서만** 최대 8개를 골라요. 풀 밖 번호는 버려요(자유 생성 아님). 관세율 조회는 HS6 최대 4개(`MAX_HS_CODES`) | LLM(선택만) |
| 근거 등급 (규정 단계를 쓴 질문만) | 사례 결정 번호에 있는 후보는 B, 규정 단계·품명 검색으로만 나온 후보는 C, 사실이 부족하거나 후보가 없으면 보류. 이 패키지는 후보와 사례를 잇는 연번과 검증 Agent가 없어 A는 붙지 않아요([근거 등급 설계](../품목분류_근거등급_설계.md)) | Python |

### 5.5 관세율 근거 문서 구성

세율 수치는 `select_rates`가 가져온 행에서만 나와요. Python `tariff_document`는 같은 세번(`NATIONAL_CD_RAW`)끼리 묶어 `TARIFF:KOR:330499` 형식의 근거 문서를 만들고, 세번 최대 6개(`MAX_TARIFF_LINES`), 세번당 세율 행 최대 14개(`MAX_RATE_ROWS`)를 표시해요. 기본·MFN 세율과 `A`·`C`를 앞에 둬요. 구성 요소(숫자)가 없는 행은 0%로 보지 않고 "숫자 해석 없음"으로 표시하며, 시작일이 없는 세율은 `START_UNKNOWN`으로 구분해요.

## 6. 대표 질문으로 보는 조회 흐름

질문 하나가 어떤 쿼리를 거쳐 답변 근거가 되는지 대표 질문 3개로 보여요. 조회 결과 데이터는 싣지 않아요.

### 6.1 대표 질문 1: 정형 관세율 (HS 330499, 한국 수입)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "2026년 12월 18일 기준으로 HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?" (E1-K-T01) |
| 조회 목적 | 한국 수입, HS6 330499에 속한 국가 세번별 세율(기본·WTO·협정)을 **정확 조회**해요. 사례·규정 검색은 필요 없어요(실행 Agent: planner, data_agent, answer_agent, code_check) |
| 실행 쿼리 | R-2 `select_usage_policy`, R-4 `select_tariff_artifacts`(`["KOR"]`), R-9 `select_tariff_artifacts` → `select_rates`, R-10 `select_usage_policy` [소스 기준 순서] |
| 조건·바인드 | 관세 영역 `["KOR"]`, HS6 `["330499"]`, 평가 기준일 `20261218`(질문의 날짜), 허용 원천은 정책 판정 결과(한국 관세율 원천 `["20261211_000005"]`) |

**답변 근거로 쓰이는 방식:** 읽은 세율 행이 근거 문서 `TARIFF:KOR:330499`가 되어 답변이 이 ID를 인용하고, 화면은 표를 그대로 보여 줘요. 답변 본문에는 세율 숫자를 쓰지 않으며 이를 `code_check`가 검사해요.

### 6.2 대표 질문 2: 관계 질문 (연번 563과 같은 번호로 결정된 다른 사례)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 관세청 품목분류 고시가 있나요?" (E1-G-02) |
| 조회 목적 | 연번 563이 결정된 HS6와 **같은 HS6로 결정된 다른 사례**를 찾아요(관계 탐색) |
| `simple`의 처리 | `select_decision_ids_by_entry`(`ENTRIES_JSON = [563]`)와 `select_decisions`로 **연번 563 자신**은 읽어요. 같은 HS6의 다른 결정은 벡터·BM25 검색에 우연히 올라온 청크일 때만 근거가 되며 보장이 없어요. 관계를 따라가는 SQL이 없어요 |

**참고 SQL (현재 구현 아님, [실측 12-19]로 실행·검증).** `TCA_CLSF_DCSN_ITEM`의 인덱스(`HS6_CD, CD_ROLE_CD, CLSF_DCSN_ID`)를 써요.

- 조회 목적: 연번 563이 결정된 HS6와 같은 HS6로 결정된 다른 결정을 JOIN 한 번으로 찾아요.
- 사용 테이블: `TCA_CLSF_DCSN_ITEM`(결정 품목, 자기 조인 `A`·`B`), `TCA_CLSF_DCSN`(결정, 시작 결정 `C`와 도착 결정 `D`).
- 입력 바인드: `:ENTRY`(시작 고시 연번, 실측에서 563).

<!-- query-example: sql simple ref_same_hs6 -->
```sql
-- ============================================================================
-- 조회명 : (참고) 같은 HS6로 결정된 다른 결정 — 자기 조인 한 번
-- 목적   : 시작 연번의 DECIDED HS6와 같은 HS6로 결정된 다른 결정을 찾는다
-- 입력   : :ENTRY (시작 고시 연번)
-- 반환   : 도착 결정 ID, 고시 연번, 공표일
-- 구분   : 참고 SQL — 현재 구현에 없음 (읽기 전용으로 1회 실행·검증, 소스에 없음)
-- ============================================================================
SELECT B.CLSF_DCSN_ID, D.NOTICE_ENTRY_NO, D.PUBLISHED_ON                        -- 도착 결정 ID, 고시 연번, 공표일
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM A                          -- 결정 품목 (시작 결정의 품목)
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM B                          -- 결정 품목 (다른 결정의 품목)
       ON B.HS6_CD = A.HS6_CD                                                   -- 같은 HS 6자리
      AND B.CD_ROLE_CD = 'DECIDED'                                              -- 결정된 번호만
      AND B.CLSF_DCSN_ID <> A.CLSF_DCSN_ID                                      -- 시작 결정 자신은 제외
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 관세청 품목분류 고시 (도착 결정)
       ON D.CLSF_DCSN_ID = B.CLSF_DCSN_ID                                       -- 도착 품목의 결정
WHERE  A.CLSF_DCSN_ID IN (                                                      -- 시작 연번의 결정
           SELECT C.CLSF_DCSN_ID
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN C                    -- 관세청 품목분류 고시 (시작 결정)
           WHERE  C.NOTICE_ENTRY_NO = :ENTRY
       )
  AND  A.CD_ROLE_CD = 'DECIDED'                                                 -- 시작 결정도 결정된 번호만
ORDER BY D.PUBLISHED_ON DESC, D.NOTICE_ENTRY_NO                                 -- 최신 공표일, 연번 순
```

- 처리 순서: (1) 연번으로 시작 결정의 `DECIDED` 품목을 찾아요. (2) 같은 `HS6_CD`를 가진 다른 결정의 `DECIDED` 품목을 이어 붙여요. (3) 도착 결정의 연번·공표일을 읽어 최신순으로 정렬해요.
- 반환: 도착 결정 한 건당 한 행(결정 ID, 연번, 공표일). 현재 어떤 Agent도 쓰지 않아요.

### 6.3 대표 질문 3: 사례 검색과 분류 (마이크 달린 블루투스 이어폰)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "마이크 달린 블루투스 이어폰을 미국과 인도에 수출할 때 관세율을 비교해 주세요." [기록 12-11] |
| 조회 목적 | 같은 물품의 **분류 근거 사례**(관세청 품목분류 고시·해석 규정)를 검색해요 |
| 실행 쿼리 | 3.8 `select_chunks_by_vector`(관세청 품목분류 고시·해석 규정, `LIMIT_COUNT = 20`), 3.9~3.11 결정 조회. BM25·RRF는 Python |
| 조회 대상 | `TCA_DOC_SEM_CHUNK`(+ `TCA_DOC`, `TCA_DOC_LOC`, `TCA_CLSF_DCSN_EVD`, `TCA_CLSF_DCSN`, `TCA_CLSF_DCSN_ITEM`) |

**답변 근거로 쓰이는 방식:** 관세청 품목분류 고시의 `DECIDED` HS6(연번 592의 8518.30 계열)와 품명 BM25 결과가 HS 후보 풀이 되고(기록 당시. 지금은 규정 단계가 켜져 있으면 품명 BM25 대신 고른 호 아래 6자리가 들어간다, 5.4절), LLM이 풀 안에서만 골라요. 근거 ID(`CASE:592` 등)를 답변이 인용하며 인용 ID가 근거에 있는지는 코드가 검사해요. 분류는 후보이며 확정 분류가 아니라는 안내가 함께 나와요.

## 7. 현재 구현의 한계

- Oracle RAG에는 **결정 사이의 관계를 따라가는 SQL이 없어요.** "같은 번호로 결정된 다른 사례", "같은 종전공문을 인용한 결정" 같은 질문은 검색 순위에 우연히 들어온 사례로만 답해요(6.2절).
- `TCA_CLSF_DCSN_ITEM`에는 `HS6_CD` 인덱스(`IDX_TCA_CLSF_DCSN_ITEM_HS6`)가 있어 자기 조인으로 같은 HS6 결정을 찾는 SQL은 가능하나(6.2절 실측) **구현하지 않았어요.**
- 한국 외 관세율은 지원하지 않아요. BM25는 형태소 분석 결과에 의존해요.
- 질문 하나에 `select_usage_policy`를 3회 읽어요(1.2절). 매번 32행 수준의 작은 조회지만 같은 내용을 반복해 읽는 구조예요. 기준 모델이라 바꾸지 않아요.

## 8. 근거 표기와 미확인

### 8.1 근거 표기

| 표기 | 뜻 |
|---|---|
| **[소스]** | 현재 `.sql`·`.py` 소스에서 확인 |
| **[로그 12-17]** | 2026-12-17 Oracle 실제 실행 로그 `sql.log`. `simple_project`가 통합 전(이 문서의 분리 SQL과 같은 문장)으로 실행한 기록이에요. 바인드 값과 반환 행 수만 있고 행 내용은 없어요. Git에서 제외된 내부 기록이에요 |
| **[기록 12-11]** | 2026-12-11 Oracle 최종 질문 실행 검증. 당시 스키마·코드 기준이라 SQL 텍스트와 테이블 이름은 현재와 다르며 결과 값(검색 순위, 세율)만 인용해요 |
| **[실측 12-19]** | 2026-12-19에 읽기 전용(`SET TRANSACTION READ ONLY`)으로 직접 실행한 결과. 시간은 한 번 실행한 왕복 시간이에요 |
| **[계산]** | 기록된 순위·값으로 이 문서가 산술한 결과 |
| **예시** | 실행 기록이 아닌 설명용 값 |
| **미확인** | 소스로는 정해지나 실행 기록이 없어 확인하지 않은 내용 |

### 8.2 근거 구분과 미확인

| 항목 | 상태 |
|---|---|
| SQL 문장과 바인드 이름 | 소스에서 확인했어요 |
| Oracle 바인드 값, 호출 순서, 반환 행 수 | [로그 12-17]에서 확인했어요(통합 전 `simple_project`, 같은 SQL). 행 내용은 로그에 없어요 |
| `simple`의 요청당 쿼리 수(`select_usage_policy` 3회 등) | 소스 분석 결과이며 실행 기록으로 확인하지 않았어요(**미확인**) |
| Oracle 벡터 SQL 실행 계획 | 확인하지 않음. 이 계정은 `V$SESSION` 조회 권한이 없어 `DBMS_XPLAN.DISPLAY_CURSOR`가 거부되었어요([통합 쿼리 최적화 사전 분석](../통합_쿼리_최적화_사전분석.md) 참고) |
| 기존 `replay.sql` 기록 | 저장소와 로그 폴더에서 찾지 못했어요(기록 기능은 코드에 있으나 파일이 남아 있지 않아요) |
| 같은 질문·같은 날의 Oracle·Neo4j 질문 전체 비교(LLM 호출 포함) | **미실시** |

## 9. 관련 문서

[종합 안내](../데이터_조회_상세설계.md) · [simple_graph 상세설계](../simple_graph/simple_graph_데이터_조회_상세설계.md) · [simple_project 상세설계](../simple_project/simple_project_데이터_조회_상세설계.md) · [simple_project_graph 상세설계](../simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) · [README](../../README.md) · [프로젝트 개발 가이드](../../01_프로젝트/프로젝트_개발_가이드.md) · [Oracle RAG 설계](../Oracle_RAG_설계.md) · [시스템 아키텍처](../시스템_아키텍처.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [Oracle 테이블 정의서](../../03_데이터베이스/Oracle_테이블_정의서.md) · [Oracle 논리관계 정의서](../../03_데이터베이스/Oracle_논리관계_정의서.md) · [평가 검증결과](../../05_평가/평가_검증결과.md)
