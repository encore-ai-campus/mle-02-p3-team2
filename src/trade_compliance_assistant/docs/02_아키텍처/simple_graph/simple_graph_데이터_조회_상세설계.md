# simple_graph 데이터 조회 상세설계 (Neo4j 기본형 GraphRAG)

> **최종 갱신 2026-12-26 (`3a8215ab`).** 파라미터 원문 블록을 현재 소스와 대조했어요. 실행 결과·건수·시간은 문서를 처음 쓸 때(2026-12-19~24)의 기록이에요. 뒤에 더해진 조회와 호출 지점은 [3.90](#390-2026-12-26-기준-추가변경-조회)과 [3.91](#391-select_code_tree-후보-트리의-계층을-db-관계로-한-번에-읽기-2026-12-26-3a8215ab)에 있어요.

`simple_graph` 패키지가 질문 하나를 처리할 때 **어떤 Cypher를, 어떤 순서로, 어떤 조건과 값으로 실행하는지**를 실제 소스 기준으로 설명해요. 이 문서만 읽어도 `simple_graph`의 데이터 조회 과정 전체를 이해할 수 있게 썼어요. 네 패키지의 간략한 비교는 [데이터 조회 상세설계 종합 안내](../데이터_조회_상세설계.md)에 있어요.

문서 목차: [한눈에 보기 (데이터 조회 설계)](simple_graph_데이터_조회_설계.md) · [종합 안내](../데이터_조회_상세설계.md) · [simple_graph LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_graph_LangGraph_상세흐름도.md) · [실제 값 실행 쿼리 파일](실행쿼리/) · [README](../../README.md) · [Neo4j GraphRAG 설계](../Neo4j_GraphRAG_설계.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [평가 검증결과](../../05_평가/평가_검증결과.md)

> 쿼리마다 **언제·목적·입력 값·원문**만 남겼어요. 실제 값을 넣은 쿼리는 [실행쿼리](실행쿼리/) 파일로 연결했고, 조회 결과와 실행 기록·실측 수치는 이 문서에 싣지 않아요(실측은 [종합 안내 5절](../데이터_조회_상세설계.md#5-읽기-전용-실측-비교-실측-12-19)).

## 목차

- [1. 한눈에 보기](simple_graph_데이터_조회_설계.md#1-한눈에-보기) (데이터 조회 설계 문서)
- [2. 패키지 개요와 그래프 모형](simple_graph_데이터_조회_설계.md#2-패키지-개요와-그래프-모형) (데이터 조회 설계 문서)
- [3. 쿼리 상세 (실행 순서)](#3-쿼리-상세-실행-순서)
- [4. 실제 값을 넣은 실행 쿼리](#4-실제-값을-넣은-실행-쿼리)
- [5. Python 처리와 데이터 전달](#5-python-처리와-데이터-전달)
- [6. 대표 질문으로 보는 조회 흐름](#6-대표-질문으로-보는-조회-흐름)
- [7. 현재 구현의 한계](#7-현재-구현의-한계)
- [8. 근거 표기와 미확인](#8-근거-표기와-미확인)
- [9. 관련 문서](#9-관련-문서)

> 1절 한눈에 보기와 2절 패키지 개요는 [simple_graph 데이터 조회 설계](simple_graph_데이터_조회_설계.md)로 옮겼어요(2026-12-20). 이 문서는 3절 쿼리 상세부터예요.

## 3. 쿼리 상세 (실행 순서)

### 3.1 `select_territories`: 관세 영역 이름

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-1 (초기화). S-2의 영역 목록 재료이기도 해요 |
| 언제 | 프로세스에서 처음 접근할 때 한 번(화면은 `warm_up`, CLI는 첫 질문). Neo4j Driver도 이 첫 조회 때 만들어져요. 이후는 캐시(프로세스 수명) |
| 목적 | 관세 영역 코드와 이름을 읽어요. 질문 분석이 국가 이름을 영역 코드로 바꾸고, 관세율 근거 문서·안내 문구가 영역 이름을 표시해요 |
| 호출 경로 | `TradeGraphController.run` → `shared_resources()` → `TradeRepository.territories` (`@cached_property`) → `select("select_territories")` |
| 결과를 쓰는 곳 | `{영역 코드: 국문 이름(없으면 영문)}` 사전. 질문 분석(국가 → 영역 코드), 제한 안내 문구, 관세율 근거 문서 제목, `supported_territories()`의 영역 목록에 쓰여요. |

**입력 값.** 없음. 업무 데이터 값을 내지 않는 기준 정보라 이용 정책으로 거르지 않아요.

**원문 Cypher**

<!-- query-source: cypher simple_graph select_territories -->
```cypher
// ============================================================================
// 조회명    : select_territories (관세 영역 이름)
// 목적      : 관세 영역 코드와 국문·영문 이름을 읽는다. 국제 공통 영역(GLOBAL)은 뺀다
// 시작점    : TCA_TERRITORY (전체)
// 탐색 관계 : 없음
// 입력      : 없음
// 반환      : territory_code (영역 코드), name_ko (국문 이름), name_en (영문 이름)
// 구분      : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_territories)
// ============================================================================
MATCH (t:TCA_TERRITORY)                                                         // 관세 영역
WHERE t.territory_kind_cd <> 'GLOBAL'                                           // 국제 공통 영역 제외
RETURN t.territory_cd AS territory_code, t.nm_ko AS name_ko,                    // 영역 코드, 국문 이름
       t.nm_en AS name_en                                                       // 영문 이름
ORDER BY territory_code                                                         // 영역 코드 순
```

처리 순서: `GLOBAL` 종류를 뺀 관세 영역 노드를 영역 코드 순으로 읽어요.

**실제 값 넣은 쿼리:** [01 초기화](실행쿼리/01_init_select_territories.cypher)

### 3.2 `select_sources`: 출처 표시 정보

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-2 (초기화) |
| 언제 | 프로세스에서 처음 접근할 때 한 번. 이후는 캐시(프로세스 수명) |
| 목적 | 근거 문서마다 붙일 출처 제목·제공 기관·URL·화면 안내 문구를 읽어요 |
| 호출 경로 | `shared_resources()` → `TradeRepository.sources` (`@cached_property`) → `select("select_sources")` |
| 결과를 쓰는 곳 | `{출처 키: {title, provider, url, notice}}` 사전. `repository.source(key, url)`이 `CASE:`·`RULE:`·`TARIFF:` 근거 문서의 `source` 항목을 만들어요. |

**입력 값.** 없음(기준 정보).

**원문 Cypher**

<!-- query-source: cypher simple_graph select_sources -->
```cypher
// ============================================================================
// 조회명    : select_sources (출처 표시 정보)
// 목적      : RAG 또는 SQL 사용이 허용된 출처의 제목·제공 기관·URL·표시 문구를 읽는다
// 시작점    : TCA_SOURCE (전체)
// 탐색 관계 : 없음
// 입력      : 없음
// 반환      : 출처 키, 제목, 제공 기관, URL, 출처 표기 문구, 화면 안내 문구
// 구분      : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_sources)
// ============================================================================
MATCH (s:TCA_SOURCE)                                                            // 데이터 출처·이용 조건
WHERE s.rag_allowed = 1 OR s.sql_allowed = 1                                    // RAG 또는 SQL 사용이 허용된 출처만
RETURN s.source_key AS source_key, s.source_title AS source_title,              // 출처 키, 출처 제목
       s.provider_nm AS provider_name, s.source_url AS source_url,              // 제공 기관, 출처 URL
       s.attribution_text AS attribution_text,                                  // 출처 표기 문구
       s.display_notice AS display_notice                                       // 화면 안내 문구
```

처리 순서: RAG 또는 SQL 사용이 허용된 출처 노드만 읽어요. Neo4j의 `TCA_SOURCE`는 이용 조건을 속성으로 이미 가지고 있어 Oracle처럼 최신 이용 조건을 따로 고르지 않아요.

**실제 값 넣은 쿼리:** [02 초기화](실행쿼리/02_init_select_sources.cypher)

### 3.3 `select_usage_policy`: 원천 파일별 사용 판정

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-3(초기화), S-1(화면), R-1·R-2·R-13(요청마다 3회) |
| 언제 | 요청마다 항상. 결과는 요청의 서비스 객체에만 보관해요. R-1의 서명이 코퍼스 키와 다르면 I-4·I-5를 다시 실행하고, R-13의 서명이 R-2와 다르면 결과를 모두 버려요(`POLICY_CHANGED`) |
| 목적 | 원천 파일마다 사용 판정과 출처의 이용 조건(`sql_allowed`·`rag_allowed`·`embedding_allowed`·`graph_allowed`)을 읽어 Python `DataUsagePolicy`가 허용 원천 목록을 만들게 해요 |
| 호출 경로 | 공통: `TradeRepository.load_policy()` → `select("select_usage_policy")` → `DataUsagePolicy(rows)`. 호출자: I-3·R-1 `shared_resources()` → `TradeSearchService.corpus`, R-2 `TradePlannerService.plan` → `search.policy`, S-1 `supported_territories()`, R-13 `TradeGraphController.run` 끝 |
| 결과를 쓰는 곳 | `DataUsagePolicy` 객체. `policy.allowed(...)`가 3.4~3.15의 허용 원천 파라미터(`$case_ids`, `$artifact_ids`, `$decision_sources`, `$name_ids` 등)를, `policy.tariff_sources(...)`가 관세율 원천과 제한 사유를, `policy.signature`가 코퍼스 키와 정책 재확인 값을 만들어요. 모든 검색·조회 Agent(`retrieval_agent`, `graph_agent`, `data_agent`)가 써요. |

**입력 값.** 없음(전체를 읽어요).

**원문 Cypher**

<!-- query-source: cypher simple_graph select_usage_policy -->
```cypher
// ============================================================================
// 조회명   : select_usage_policy (원천 파일별 사용 판정 + 이용 조건)
// 목적     : 원천 파일별 사용 판정과 출처의 이용 조건을 읽어 허용 원천 목록의 재료로 쓴다
// 시작점   : TCA_ARTIFACT (전체)
// 탐색 관계 : TCA_HAS_USAGE, TCA_FROM_SOURCE (각 1-hop, 값을 읽는 매칭)
// 입력     : 없음
// 반환     : 원천 파일 ID, 데이터 종류, 판정 순번, 적재 상태, 사용 판정, 배포 키, 기준일, 허용 여부 4종
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_usage_policy)
// ============================================================================
MATCH (a:TCA_ARTIFACT)                                                          // 원천 파일
      -[:TCA_HAS_USAGE]->                                                       // [1-hop] 원천 파일 → 사용 판정
      (u:TCA_USAGE)                                                             // 원천 파일별 사용 판정 이력
MATCH (a)                                                                       // 같은 원천 파일
      -[:TCA_FROM_SOURCE]->                                                     // [1-hop] 원천 파일 → 출처
      (s:TCA_SOURCE)                                                            // 데이터 출처·이용 조건
RETURN a.source_artifact_id AS source_artifact_id,                              // 원천 파일 ID
       u.data_kind_cd AS data_kind_cd,                                          // 데이터 종류
       u.usage_no AS usage_no, u.load_state_cd AS load_state_cd,                // 판정 순번, 적재 상태
       u.data_usage_cd AS data_usage_cd, a.release_key AS release_key,          // 사용 판정, 배포 키
       a.source_as_of AS source_as_of, s.sql_allowed AS sql_allowed,            // 원천 기준일, SQL 허용
       s.rag_allowed AS rag_allowed, s.embedding_allowed AS embedding_allowed,  // RAG 허용, 임베딩 허용
       s.graph_allowed AS graph_allowed                                         // 그래프 허용
ORDER BY source_artifact_id, data_kind_cd, usage_no                             // 원천 파일, 데이터 종류, 판정 순번 순
```

처리 순서: (1) 원천 파일마다 사용 판정을 이어요. (2) 출처의 이용 조건을 이어요. (3) 정렬해 돌려주면 Python이 데이터 종류별 최신 판정을 골라 기준일에 허용되는 원천 목록을 만들어요.

**실제 값 넣은 쿼리:** [03 초기화](실행쿼리/03_init_select_usage_policy.cypher) · [29 요청 끝](실행쿼리/29_post_select_usage_policy.cypher)

### 3.4 `select_chunks`: BM25 색인용 청크 전체 읽기

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-4 (초기화) |
| 언제 | 코퍼스 캐시가 없거나 키(정책 서명, 조회 당일)가 다를 때만. 보통 프로세스 시작 또는 첫 질문에 한 번 |
| 목적 | 정책이 허용한 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)·해석 규정 청크를 **전부** 읽어 Python이 BM25 색인을 만들게 해요. 청크 시작 위치를 포함하는 최상위 단위(결정·규정)와 그 결정 ID를 함께 읽어요. 순위 계산은 없어요 |
| 호출 경로 | `shared_resources()` → `TradeSearchService.corpus` → `TradeRepository.load_chunks(policy)` → `select("select_chunks")` |
| 결과를 쓰는 곳 | `Corpus`가 BM25 색인과 `by_id` 사전을 만들어요. R-5의 키워드 검색, 벡터 결과의 청크 행 복원, 해석 규정 근거 찾기(`find_rule`), 결정 ID 수집이 써요. 규정 단계 `rule_agent`도 여기서 부·류의 주 청크를 단위 이름으로 골라 모델 입력과 답변 근거(`RULE:`)로 써요(새 Cypher 없음). |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$case_ids` | 허용 관세청 품목분류 고시 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |
| `$rule_ids` | 허용 해석 규정 원천 파일 ID | `policy.allowed(RULE_DOC, RAG_PATH)` | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_chunks -->
```cypher
// ============================================================================
// 조회명   : select_chunks (BM25 색인용 청크 전체 읽기)
// 목적     : 허용 원천의 관세청 품목분류 고시·해석 규정 청크와 청크가 속한 연번·통칙 단위를 읽는다
// 시작점   : TCA_CHUNK (모든 청크에서 허용 원천만 남김)
// 탐색 관계 : TCA_OF_DOC, TCA_CHUNK_STARTS_AT, TCA_CHUNK_ENDS_AT, TCA_FROM_SOURCE (모두 값을 읽는 매칭)
// 입력     : $case_ids, $rule_ids
// 반환     : 청크 ID·번호·문서 종류·출처·URL·본문·첫/끝/단위 위치·결정 ID·원천 파일 ID (887행)
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_chunks)
// ============================================================================
MATCH (c:TCA_CHUNK)                                                             // 검색 청크 (임베딩 보유)
      -[:TCA_OF_DOC]->                                                          // 청크 → 문서
      (d:TCA_DOC)                                                               // 청크가 속한 문서
MATCH (c)                                                                       // 같은 청크
      -[:TCA_CHUNK_STARTS_AT]->                                                 // 청크 → 첫 위치
      (f:TCA_LOC)                                                               // 문서 위치 (청크의 첫 위치)
WHERE (d.doc_kind = 'CLASSIFICATION_DECISION'                                   // 관세청 품목분류 고시 문서이면서
       AND f.source_artifact_id IN $case_ids)                                   // 허용된 관세청 품목분류 고시 원천일 때
   OR (d.doc_kind = 'CLASSIFICATION_RULE'                                       // 또는 해석 규정 문서이면서
       AND f.source_artifact_id IN $rule_ids)                                   // 허용된 해석 규정 원천일 때
MATCH (c)                                                                       // 같은 청크
      -[:TCA_CHUNK_ENDS_AT]->                                                   // 청크 → 끝 위치
      (l:TCA_LOC)                                                               // 문서 위치 (청크의 끝 위치)
MATCH (d)                                                                       // 같은 문서
      -[:TCA_FROM_SOURCE]->                                                     // 문서 → 출처
      (s:TCA_SOURCE)                                                            // 데이터 출처·이용 조건
OPTIONAL MATCH (u:TCA_LOC {doc_id: c.doc_id})                                   // 청크가 속한 최상위 단위 위치 (없어도 청크는 나옴)
WHERE u.loc_kind IN ['SECTION', 'ARTICLE']                                      // 절·조 단위 위치
  AND u.parent_loc_no IS NULL                                                   // 상위 위치가 없는 최상위 단위
  AND c.start_offset >= u.start_offset                                          // 청크 시작이 단위 범위 안
  AND c.start_offset < u.end_offset                                             // (끝 경계는 제외)
OPTIONAL MATCH (e:TCA_DECISION)                                                 // 그 단위가 결정 연번이면 그 결정 (없어도 청크는 나옴)
               -[:TCA_EVIDENCED_BY]->                                           // 결정 → 결정 원문 위치
               (u)                                                              // 최상위 단위 위치
WHERE d.doc_kind = 'CLASSIFICATION_DECISION'                                    // 관세청 품목분류 고시 문서일 때만
RETURN c.chunk_id AS chunk_id, c.sem_chunk_no AS chunk_no,                      // 청크 ID, 청크 번호
       d.doc_kind AS document_kind, s.source_key AS source_key,                 // 문서 종류, 출처 키
       d.canonical_url AS canonical_url, c.chunk_body AS chunk_body,            // 원문 URL, 청크 본문
       f.source_locator AS first_locator, l.source_locator AS last_locator,     // 첫 위치, 끝 위치
       u.source_locator AS unit_locator,                                        // 청크가 속한 단위(연번·통칙) 위치
       e.decision_id AS classification_decision_id,                             // 결정 ID (결정 청크만)
       f.source_artifact_id AS source_artifact_id                               // 원천 파일 ID
ORDER BY d.doc_id, c.sem_chunk_no                                               // 문서 ID, 청크 번호 순
```

처리 순서: (1) 청크마다 문서·첫 위치를 찾고 문서 종류별 허용 원천만 남겨요. (2) 끝 위치·출처를 이어요. (3) 청크 시작 위치를 포함하는 최상위 단위와 그 결정을 `OPTIONAL MATCH`로 찾아요. (4) 문서·청크 번호 순으로 돌려줘요.

**실제 값 넣은 쿼리:** [04 초기화](실행쿼리/04_init_select_chunks.cypher)

### 3.5 `select_hs_headings`: HS6 품명과 상위 호 품명

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-5 (초기화, I-4 바로 뒤) |
| 언제 | I-4와 같은 코퍼스 캐시를 만들 때만. 기준일은 코퍼스를 만드는 시점의 조회 당일 |
| 목적 | 기준일에 유효한 한국 HSK 판본 하나의 6자리 품명과 4자리 호 품명을 읽어요. 품명 BM25의 색인 재료예요 |
| 호출 경로 | `TradeSearchService.corpus` → `TradeRepository.load_hs_headings(policy)` → `select("select_hs_headings")` |
| 결과를 쓰는 곳 | 품명 BM25 색인과 `heading_by_code`. `data_agent`의 `hs_candidates`(구성품 이름으로 BM25 상위 8개 품명 → HS 후보 풀), `code_names`, `edition_notices`가 써요. 규정 단계 `rule_agent`는 4자리 호 이름 목록과, 고른 호 아래 6자리 후보 풀(아래 '규정 단계의 후보 풀')을 여기서 만들어요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$as_of_date` | 판본을 고를 기준일 | `as_of or today_text()` | `YYYYMMDD` 문자열 |
| `$artifact_ids` | 허용된 HS 품명 원천 파일 ID | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_hs_headings -->
```cypher
// ============================================================================
// 조회명   : select_hs_headings (HS 6자리 품명 + 4자리 호 품명)
// 목적     : 기준일에 유효한 한국 HSK 판본 하나의 6자리 품명과 4자리 호 품명을 읽는다
// 시작점   : TCA_HS_EDITION (scheme_cd = 'KOREAN_HSK', 기준일에 맞는 판본 하나)
// 탐색 관계 : TCA_IN_EDITION (각 1-hop, 판본 소속 확인)
// 입력     : $as_of_date, $artifact_ids
// 반환     : HS 코드, 국문·영문 품명, 호 품명, 판본 표기, 판본 종료일 (5,613행)
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_hs_headings)
// ============================================================================
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})                              // HS 판본 (한국 HSK 체계)
WHERE EXISTS {                                                                  // 허용 원천에 코드가 있는 판본만
       MATCH (x:TCA_HS_CODE)                                                    // HS 코드
             -[:TCA_IN_EDITION]->                                               // 코드 → 판본
             (e)
       WHERE x.source_artifact_id IN $artifact_ids }
WITH e                                                                          // 판본만 다음 단계로 전달
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date
               AND $as_of_date <= e.valid_end_date
              THEN 0 ELSE 1 END,                                                // 기준일을 포함하는 판본을 먼저
         e.valid_start_date DESC                                                // 없으면 가장 최근 판본
LIMIT 1                                                                         // 판본은 하나만 사용
MATCH (c:TCA_HS_CODE)                                                           // HS 코드 (6자리 소호)
      -[:TCA_IN_EDITION]->                                                      // [1-hop] 코드 → 판본
      (e)                                                                       // 위에서 고른 판본
WHERE c.level = 6                                                               // 6자리 소호만
  AND c.source_artifact_id IN $artifact_ids                                     // 허용된 원천 파일만
OPTIONAL MATCH (h:TCA_HS_CODE {hs_code: substring(c.hs_code, 0, 4)})            // 상위 호 코드 (앞 4자리)
               -[:TCA_IN_EDITION]->                                             // [1-hop] 코드 → 판본
               (e)                                                              // 같은 판본
WHERE h.source_artifact_id IN $artifact_ids                                     // 허용된 원천 파일만
RETURN c.hs_code AS hs_code, c.nm_ko AS name_ko, c.nm_en AS name_en,            // HS 코드, 국문 품명, 영문 품명
       h.nm_ko AS heading_name_ko,                                              // 상위 호 품명
       e.edition_label AS edition_label, e.valid_end_date AS edition_end_date   // 판본 표기, 판본 유효 종료일
ORDER BY hs_code                                                                // 코드 순
```

처리 순서: (1) 허용 원천에 코드가 있는 `KOREAN_HSK` 판본을 기준일 포함 우선·최신 순으로 정렬해 **하나**만 골라요. (2) 그 판본의 6자리 코드와, 앞 4자리 코드를 상위 호로 붙여요. (3) 코드 순으로 돌려줘요.

**실제 값 넣은 쿼리:** [05 초기화](실행쿼리/05_init_select_hs_headings.cypher)

### 3.6 `select_tariff_artifacts`: 영역별 관세율 원천 파일

| 항목 | 내용 |
|---|---|
| 실행 순서 | S-2(화면), R-3·R-4·R-12(조건부) |
| 언제 | S-2: 화면을 다시 그릴 때마다(전체 영역). R-4: 관세 주제 + 수입국. R-3·R-12: 세율 조회를 할 때마다 먼저. 캐시 없음 |
| 목적 | 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)의 원천 파일 ID를 찾아요. "자료 없음"과 "정책 제한"을 구분하고 세율 조회에 쓸 허용 원천을 정해요 |
| 호출 경로 | 공통: `TradeRepository.tariff_artifacts(territories)` → `select("select_tariff_artifacts")`. 호출자: S-2 `supported_territories()`, R-4 `TradeSearchService.restrictions`, R-3·R-12 `TradeRepository.rates_for`(세율 조회 직전) |
| 결과를 쓰는 곳 | `{영역: [원천 파일 ID]}`. `policy.tariff_sources(원천, 기준일)`이 허용 원천과 제한 사유를 정하고, R-4에서는 제한 안내를, R-3·R-12에서는 `select_rate_codes`의 `$artifact_ids`를 만들어요. 허용 원천이 없으면 세율 조회를 하지 않아요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 원천을 찾을 관세 영역 코드 | `list(territories)` (S-2 전체, R-4 `importers[:3]`, R-3 `["KOR"]`) | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_tariff_artifacts -->
```cypher
// ============================================================================
// 조회명    : select_tariff_artifacts (영역별 관세율 원천 파일)
// 목적      : 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)의 원천 파일 ID 를 찾는다
// 시작점    : TCA_TERRITORY (territory_cd IN $territories)
// 탐색 관계 : TCA_HAS_USAGE (1-hop, 값을 읽는 매칭)
// 입력      : $territories (관세 영역 코드 목록)
// 반환      : territory_code (영역 코드), source_artifact_id (관세율 원천 파일 ID)
// 구분      : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_tariff_artifacts)
// ============================================================================
UNWIND $territories AS code                                                     // 요청한 관세 영역 코드를 한 행씩
MATCH (t:TCA_TERRITORY {territory_cd: code})                                    // 관세 영역
CALL (t) {                                                                      // 영역마다 원천 파일을 찾는 서브쿼리
    MATCH (s:TCA_TARIFF_SET {territory_cd: t.territory_cd})                     // 그 영역의 관세율 묶음
    RETURN s.source_artifact_id AS artifact_id                                  // 묶음의 원천 파일 ID
    UNION
    MATCH (a:TCA_ARTIFACT)                                                      // 원천 파일
          -[:TCA_HAS_USAGE]->                                                   // [1-hop] 원천 파일 → 사용 판정
          (:TCA_USAGE {data_kind_cd: 'TARIFF_RATE'})                            // 관세율 데이터 종류의 사용 판정
    WHERE a.artifact_slot ENDS WITH (':' + t.territory_cd)                      // 파일 슬롯 이름이 :<영역 코드> 로 끝남
    RETURN a.source_artifact_id AS artifact_id                                  // 원천 파일 ID
}
RETURN t.territory_cd AS territory_code,                                        // 영역 코드
       artifact_id AS source_artifact_id                                        // 원천 파일 ID
```

처리 순서: (1) 요청 영역 코드를 한 행씩 펼쳐 영역 노드를 찾아요. (2) 영역마다 그 영역의 관세율 묶음 원천과, 슬롯 이름이 `:<영역>`으로 끝나고 `TARIFF_RATE` 사용 판정이 있는 원천을 `UNION`으로 합쳐요.

**실제 값 넣은 쿼리:** [06 계획](실행쿼리/06_plan_select_tariff_artifacts.cypher) · [11 관세율](실행쿼리/11_tariff_select_tariff_artifacts.cypher)

### 3.7 `select_chunks_by_vector`: 코사인 벡터 검색

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-5 (조건부, 한 요청에 2회: 관세청 품목분류 고시 → 해석 규정) |
| 언제 | `plan.search`가 참일 때. 질문 임베딩을 한 번 만든 뒤 종류마다 1회씩. 캐시 없음 |
| 목적 | 질문 임베딩과 가까운 청크를 **벡터 인덱스**로 찾아, 문서 종류·허용 원천으로 거른 상위 N개의 `(청크 ID, 점수)`를 돌려줘요 |
| 호출 경로 | `retrieval_agent` → `TradeWorkflowService.retrieval_work` → `TradeSearchService.find_evidence` → `search(query, vector, 종류)` → `TradeRepository.search_chunks_by_vector` → `select("select_chunks_by_vector")` |
| 결과를 쓰는 곳 | `[(청크 ID, 코사인 유사도)]`. Python `search()`가 BM25 순위와 `rrf_fusion`으로 합쳐 상위 12개 청크를 만들어요(5.3절). 관세청 품목분류 고시 청크의 결정 ID는 R-6·R-7로, 앞 3건의 결정은 관계 탐색의 기본 시작 연번(5.4절)이 돼요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$vector` | 질문 임베딩 | `embed(analysis.search_query)` | 1,536차원 실수 목록 |
| `$candidate_count` | 인덱스에서 먼저 받을 후보 수 | 고정 `1000` | 1000 |
| `$document_kind` | 문서 종류 | `CASE_KIND` 또는 `RULE_KIND` | `'CLASSIFICATION_DECISION'` 또는 `'CLASSIFICATION_RULE'` |
| `$artifact_ids` | 허용된 원천 파일 ID(종류별) | `policy.allowed(종류, RAG_PATH, EMBEDDING_PATH)` | 문자열 목록 |
| `$limit_count` | 최종 개수 | `SEARCH_TOP_K` | 20 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_chunks_by_vector -->
```cypher
// ============================================================================
// 조회명   : select_chunks_by_vector (코사인 벡터 검색)
// 목적     : 질문 임베딩과 가까운 청크 상위 N개의 ID와 점수를 구한다
// 시작점   : 벡터 인덱스 TCA_CHUNK_EMBEDDING (후보 $candidate_count개)
// 탐색 관계 : TCA_OF_DOC, TCA_CHUNK_STARTS_AT (문서 종류·원천 파일 확인용 필터, hop 수에 넣지 않음)
// 입력     : $vector, $candidate_count, $document_kind, $artifact_ids, $limit_count
// 반환     : chunk_id (청크 ID), score (Neo4j 코사인 점수 = (1 + 코사인 유사도) / 2)
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_chunks_by_vector)
// ============================================================================
CALL db.index.vector.queryNodes(                                                // 벡터 인덱스 조회 (관계를 따라가지 않음)
         'TCA_CHUNK_EMBEDDING',                                                 // 인덱스 이름
         $candidate_count,                                                      // 먼저 받을 후보 수 (1000)
         $vector)                                                               // 질문 임베딩
YIELD node, score                                                               // 청크 노드, 유사도 점수
MATCH (node)                                                                    // 후보 청크
      -[:TCA_OF_DOC]->                                                          // 청크 → 문서
      (d:TCA_DOC {doc_kind: $document_kind})                                    // 문서 종류가 일치하는 문서
MATCH (node)                                                                    // 같은 청크
      -[:TCA_CHUNK_STARTS_AT]->                                                 // 청크 → 첫 위치
      (f:TCA_LOC)                                                               // 문서 위치 (청크의 첫 위치)
WHERE f.source_artifact_id IN $artifact_ids                                     // 허용된 원천 파일만
RETURN node.chunk_id AS chunk_id, score                                         // 청크 ID, 점수
ORDER BY score DESC, chunk_id                                                   // 높은 점수순, 같으면 청크 ID 순
LIMIT $limit_count                                                              // 상위 N개 (기본 20)
```

처리 순서: (1) 벡터 인덱스에서 후보 1,000개를 받아요. (2) 문서 종류와 허용 원천 파일로 걸러요(허용되지 않은 원천이 상위를 채워도 20개가 남도록 넉넉히 받아요). (3) 점수 순으로 정렬해 상위 N개만 남겨요. 이 Cypher의 `TCA_OF_DOC`, `TCA_CHUNK_STARTS_AT`는 문서 종류와 원천 파일을 **확인**하는 관계이며 hop 수에 넣지 않아요(탐색이 아니라 필터예요).

**실제 값 넣은 쿼리:** [07 검색](실행쿼리/07_retrieval_select_chunks_by_vector.cypher) · [08 검색](실행쿼리/08_retrieval_select_chunks_by_vector.cypher)

### 3.8 `select_decision_ids_by_entry`: 질문 연번 → 결정 ID

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-6 (조건부, R-5 뒤) |
| 언제 | 질문에 연번이 있을 때만. 없으면 쿼리 없이 빈 목록. 캐시 없음 |
| 목적 | 질문에 적힌 고시 연번을 결정 ID로 바꿔요. 허용 원천에 결정 원문 위치가 있는 결정만 돌려줘요 |
| 호출 경로 | `find_evidence` → `case_documents` → `TradeRepository.decision_ids_by_entry(policy, analysis.entry_numbers)` → `select("select_decision_ids_by_entry")` |
| 결과를 쓰는 곳 | 결정 ID 목록. 검색 결과보다 앞에 두어 최대 5개를 R-7로 넘겨요. 질문의 연번 자체(`analysis.entry_numbers`)는 관계 탐색의 시작 연번으로도 쓰여요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 질문이 지정한 고시 연번 | `analysis.entry_numbers` | 정수 목록(예: `[563]`) |
| `$artifact_ids` | 허용된 관세청 품목분류 고시 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_decision_ids_by_entry -->
```cypher
// ============================================================================
// 조회명   : select_decision_ids_by_entry (고시 연번 → 결정 ID)
// 목적     : 질문이 지정한 연번의 결정 ID를 구한다 (허용 원천에 원문이 있는 결정만)
// 시작점   : TCA_DECISION (notice_entry_no IN $entries)
// 탐색 관계 : TCA_EVIDENCED_BY (원천 파일 확인용, hop 아님)
// 입력     : $entries, $artifact_ids
// 반환     : classification_decision_id (결정 ID), notice_entry_no (고시 연번)
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_decision_ids_by_entry)
// ============================================================================
MATCH (d:TCA_DECISION)                                                          // 관세청 품목분류 고시
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치
      (l:TCA_LOC)                                                               // 결정 원문 위치 (문서 위치)
WHERE d.notice_entry_no IN $entries                                             // 질문이 지정한 연번
  AND l.source_artifact_id IN $artifact_ids                                     // 허용된 원천 파일만
RETURN d.decision_id AS classification_decision_id,                             // 결정 ID
       d.notice_entry_no AS notice_entry_no                                     // 고시 연번
ORDER BY notice_entry_no                                                        // 연번 순
```

처리 순서: 연번이 일치하는 결정의 원문 위치를 잇고 원천 파일이 허용된 것만 남겨 연번 순으로 돌려줘요.

**실제 값 넣은 쿼리:** [13 연번](실행쿼리/13_entry_select_decision_ids_by_entry.cypher)

### 3.9 `select_decisions`: 결정 메타데이터와 원문

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-7(검색 근거), R-10(관계 탐색 근거) |
| 언제 | R-7: 결정 ID가 하나 이상(최대 5). R-10: 탐색 경로의 도착 결정 중 아직 근거에 없는 결정이 있을 때(탐색 종류별로 번갈아 골라 최대 `MAX_GRAPH_CASES = 4`). 번호 항목은 바로 뒤 R-8·R-11에서 따로 읽어요. 캐시 없음 |
| 목적 | 결정 ID마다 결정 메타데이터와 **결정 원문**(문서 위치 노드의 `body`)을 읽어요 |
| 호출 경로 | R-7: `find_evidence` → `case_documents` → `TradeRepository.decision_documents` → `select("select_decisions")`. R-10: `graph_agent` → `TradeGraphSearchService.explore` → `documents` → `decision_documents` → 같은 조회 |
| 결과를 쓰는 곳 | 결정 ID → 행 사전. 키 목록이 R-8·R-11의 파라미터가 되고 두 결과를 묶어 `CASE:<연번>` 근거 문서를 만들어요. R-7 결과는 `evidence`, R-10 결과는 `graph_documents`가 되어 `answer_agent`가 근거로 써요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$ids` | 읽을 결정 ID | R-7 `case_documents`의 ID, R-10 탐색으로 고른 결정 ID | 문자열 목록 |
| `$artifact_ids` | 허용된 관세청 품목분류 고시 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_decisions -->
```cypher
// ============================================================================
// 조회명   : select_decisions (결정 메타데이터 + 원문)
// 목적     : 결정 ID의 메타데이터와 결정 원문(위치 노드의 body, 최대 32,000자)을 읽는다
// 시작점   : TCA_DECISION (decision_id IN $ids)
// 탐색 관계 : TCA_EVIDENCED_BY, TCA_FROM_SOURCE (각 1-hop, 값을 읽는 매칭)
// 입력     : $ids, $artifact_ids
// 반환     : 결정 메타데이터, 위치 표기, 원문, 출처 키, 원문 URL
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_decisions)
// ============================================================================
MATCH (d:TCA_DECISION)                                                          // 관세청 품목분류 고시
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치
      (l:TCA_LOC)                                                               // 결정 원문 위치 (문서 위치, body 보유)
WHERE d.decision_id IN $ids                                                     // 요청한 결정 ID
  AND l.source_artifact_id IN $artifact_ids                                     // 허용된 원천 파일만
MATCH (d)                                                                       // 같은 결정
      -[:TCA_FROM_SOURCE]->                                                     // 결정 → 출처
      (s:TCA_SOURCE)                                                            // 데이터 출처
MATCH (doc:TCA_DOC {doc_id: l.doc_id})                                          // 원문 위치가 속한 문서
RETURN d.decision_id AS classification_decision_id,                             // 결정 ID
       d.notice_entry_no AS notice_entry_no,                                    // 고시 연번
       d.item_nm AS item_name, d.dcsn_ref_no AS decision_ref_no,                // 품목명, 결정 고시 번호
       d.published_on AS published_on, d.meeting_label AS meeting_label,        // 공표일, 회의 표기
       d.agency_nm AS agency_name, d.dcsn_status_cd AS decision_status_code,    // 기관명, 결정 상태 코드
       d.status_changed_on AS status_changed_on,                                // 상태 변경일
       d.successor_entry_raw AS successor_entry_raw,                            // 후속 연번 원문
       d.heading_result_cd AS heading_result_code,                              // 호 결과 코드
       d.review_state AS review_state, d.goods_desc AS goods_description,       // 검토 상태, 물품 설명
       d.dcsn_reason AS decision_reason, l.source_locator AS source_locator,    // 결정 이유, 원문 위치 표기
       substring(l.body, 0, 32000) AS location_body,                            // 결정 원문 (최대 32,000자)
       s.source_key AS source_key, doc.canonical_url AS canonical_url           // 출처 키, 원문 URL
```

처리 순서: (1) 요청한 결정 ID의 원문 위치를 잇고 허용 원천만 남겨요. (2) 출처와 문서를 이어요. (3) 메타데이터와 원문(앞 32,000자)을 한 행으로 돌려줘요. 정렬 지정은 없어요.

**실제 값 넣은 쿼리:** [09 검색](실행쿼리/09_retrieval_select_decisions.cypher) · [15 관계 탐색](실행쿼리/15_graph_reclassification_prior_select_decisions.cypher) · [18 관계 탐색](실행쿼리/18_graph_reclassification_replaced_select_decisions.cypher) · [21 관계 탐색](실행쿼리/21_graph_same_hs6_select_decisions.cypher) · [24 관계 탐색](실행쿼리/24_graph_same_rule_select_decisions.cypher) · [27 관계 탐색](실행쿼리/27_graph_hs_hierarchy_select_decisions.cypher)

### 3.10 `select_decision_items`: 결정 품목·HS 번호

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-8(R-7 바로 뒤), R-11(R-10 바로 뒤) |
| 언제 | 3.9를 실행하면 항상 바로 뒤에(3.9가 0행이어도 빈 목록으로 실행). 캐시 없음 |
| 목적 | 결정이 낸 HS 번호(`PREVIOUS`·`DECIDED`)를 읽어요 |
| 호출 경로 | `TradeRepository.decision_documents` (3.9와 같은 메서드 안) → `select("select_decision_items")` |
| 결과를 쓰는 곳 | `decision.decided_hs6`(역할이 `DECIDED`인 HS6). `rule_agent` 또는 `data_agent`의 HS 후보 풀과 근거 등급(사례 결정 번호면 B), 관세율 조회 입력, `graph_agent`의 `hs_hierarchy` 기본 시작 코드(앞 3건 결정 HS6의 앞 4자리)가 돼요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$ids` | 3.9에서 실제로 읽힌 결정 ID | `list(rows)` | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_decision_items -->
```cypher
// ============================================================================
// 조회명   : select_decision_items (결정 품목·HS 번호)
// 목적     : 결정이 낸 HS 번호를 읽는다 (변경 전 PREVIOUS, 결정 DECIDED)
// 시작점   : TCA_DECISION (decision_id IN $ids)
// 탐색 관계 : TCA_HAS_ITEM (1-hop, 값을 읽는 매칭)
// 입력     : $ids
// 반환     : 결정 ID, 번호 역할, HS 번호 원문, HS6, 현행 대응 코드
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_decision_items)
// ============================================================================
MATCH (d:TCA_DECISION)                                                          // 관세청 품목분류 고시
      -[:TCA_HAS_ITEM]->                                                        // [1-hop] 결정 → 결정 품목
      (i:TCA_DECISION_ITEM)                                                     // 결정 품목·HS 번호
WHERE d.decision_id IN $ids                                                     // 요청한 결정 ID
RETURN d.decision_id AS classification_decision_id,                             // 결정 ID
       i.cd_role_cd AS code_role_code, i.hs_cd_raw AS hs_code_raw,              // 번호 역할(PREVIOUS·DECIDED), HS 번호 원문
       i.hs6_cd AS hs6_code, i.current_match_cd AS current_match_code           // HS 6자리, 현행 판본 대응 코드
ORDER BY classification_decision_id, i.item_no                                  // 결정 ID, 품목 순번 순
```

처리 순서: 결정 ID로 품목을 잇고 결정·품목 순번 순으로 정렬해요. 원천 파일 필터는 없어요.

**실제 값 넣은 쿼리:** [10 검색](실행쿼리/10_retrieval_select_decision_items.cypher) · [16 관계 탐색](실행쿼리/16_graph_reclassification_prior_select_decision_items.cypher) · [19 관계 탐색](실행쿼리/19_graph_reclassification_replaced_select_decision_items.cypher) · [22 관계 탐색](실행쿼리/22_graph_same_hs6_select_decision_items.cypher) · [25 관계 탐색](실행쿼리/25_graph_same_rule_select_decision_items.cypher) · [28 관계 탐색](실행쿼리/28_graph_hs_hierarchy_select_decision_items.cypher)

### 3.11 `reclassification`: 재변경 후보 (1-hop, 2-hop)

관계 탐색 4종은 모두 `LIMIT $limit`(`GRAPH_PATH_LIMIT = 10`)과 `ORDER BY published_on DESC, entry_no`를 가져요. 각 행은 경로 노드가 속한 원천 파일 ID 목록 `sources`를 반환하고, Python이 허용 목록의 부분집합인지 한 번 더 확인해요. 이 확인을 위한 `TCA_EVIDENCED_BY` 통과는 **원천 파일 필터**이며 hop 수에 넣지 않아요(그림의 회색 점선). 시작 노드 선정 규칙은 5.4절에 있어요.

두 경로를 합쳐요. 하나는 **같은 종전공문을 인용한 다른 결정**(2-hop, 확정이 아닌 **후보**), 다른 하나는 원천에 기록된 **후속 결정**(1-hop, 방향 무관, 확정)이에요.

```mermaid
flowchart LR
    A["TCA_DECISION<br/>시작 결정 (연번)"]:::db
    P["TCA_PRIOR_REF<br/>종전공문 번호"]:::hop1
    B["TCA_DECISION<br/>같은 종전공문을 인용한 결정<br/>(재변경 후보)"]:::hop2
    R["TCA_DECISION<br/>원천에 기록된 후속·선행 결정<br/>(확정)"]:::hop1
    V["TCA_LOC<br/>결정 원문 위치<br/>원천 파일 확인"]:::ext
    A -->|"TCA_CITES_PRIOR (1-hop)"| P
    B -->|"TCA_CITES_PRIOR (2-hop)"| P
    A -->|"TCA_REPLACED_BY (1-hop, 양방향 허용)"| R
    B -.->|"TCA_EVIDENCED_BY"| V
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef hop1 fill:#c8f1ec,stroke:#2a9d8f,color:#0b3a36
    classDef hop2 fill:#ffe2c6,stroke:#e08a2e,color:#4a2800
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-9의 첫 번째 탐색 (조건부) |
| 언제 | 질문에 "재변경, 다시 변경·바뀌, 변경 이력·후보, 바뀌·바뀐, 종전" 표현이 있고(`plan.graph`), 시작 연번이 있을 때(질문 연번, 없으면 검색 사례 앞 3건). 허용 결정 원천이 없으면 탐색 전체가 `RESTRICTED`. 관세율만 묻는 질문에서는 실행하지 않아요. 캐시 없음 |
| 목적 | 시작 결정과 관련된 **재변경 후보 결정**을 찾아요. 같은 종전공문을 인용한 다른 결정(후보)과 원천에 기록된 후속·선행 결정(확정)을 합쳐요 |
| 호출 경로 | `graph_agent` → `TradeWorkflowService.graph_work` → `TradeGraphSearchService.explore` → `parameters("reclassification", …)` → `TradeRepository.select("reclassification")` |
| 결과를 쓰는 곳 | `TradeGraphSearchService.path()`가 경로 텍스트(`(결정 617)-[TCA_CITES_PRIOR]->(종전공문 …)<-…`)와 관계 설명, 확정 여부를 만들어요. 도착 결정은 R-10·R-11로 원문을 다시 읽어 `CASE:` 근거가 되고, 근거가 된 경로의 관계 설명이 답변 프롬프트에 함께 들어가요. 후보 경로는 확정처럼 답하지 않도록 답변 지시와 `code_check`가 제한해요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 시작 연번 | `analysis.entry_numbers` 또는 `cases[:3]`의 연번 | 정수 목록 |
| `$decision_sources` | 허용된 결정 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

**원문 Cypher**

<!-- query-source: cypher simple_graph reclassification -->
```cypher
// name: reclassification
// 1. 재변경 후보: 같은 종전공문을 인용한 결정(후보), 또는 원천에 후속 결정으로 기록된 결정
MATCH (a:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
WHERE a.notice_entry_no IN $entries AND la.source_artifact_id IN $decision_sources
CALL (a) {
    MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
    WHERE b <> a
    RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT coalesce(p.ref_label, p.ref_key)) AS shared
    UNION
    MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
    RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
}
MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN $decision_sources
RETURN a.notice_entry_no AS start_entry, a.published_on AS start_date, via, shared,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [la.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit
```

처리 순서: (1) 시작 연번의 결정을 찾고 원천 파일이 허용된 것만 남겨요. (2) `CALL` 서브쿼리에서 두 경로를 `UNION`해요: 종전공문을 거쳐(2-hop) 같은 종전공문을 인용한 결정, 또는 `TCA_REPLACED_BY`로 직접(1-hop) 이어진 결정. (3) 도착 결정의 원천 파일도 허용 목록인지 확인해요. (4) 공표일 최신순, 최대 10경로만 돌려줘요.

**실제 값 넣은 쿼리:** [14 관계 탐색](실행쿼리/14_graph_reclassification_prior_reclassification.cypher) · [17 관계 탐색](실행쿼리/17_graph_reclassification_replaced_reclassification.cypher)

### 3.12 `same_hs6`: 같은 HS 6자리로 결정된 다른 사례 (4-hop)

```mermaid
flowchart LR
    A["TCA_DECISION<br/>시작 결정 (연번 563)"]:::db
    I1["TCA_DECISION_ITEM<br/>시작 결정의 DECIDED 품목"]:::hop1
    H["TCA_HS6<br/>HS6 700719"]:::hop2
    I2["TCA_DECISION_ITEM<br/>다른 결정의 DECIDED 품목"]:::hop3
    B["TCA_DECISION<br/>같은 HS6로 결정된 다른 결정"]:::hop3
    V["TCA_LOC<br/>결정 원문 위치<br/>원천 파일 확인"]:::ext
    A -->|"TCA_HAS_ITEM (1-hop)"| I1
    I1 -->|"TCA_IN_HS6 (2-hop)"| H
    I2 -->|"TCA_IN_HS6 (3-hop)"| H
    B -->|"TCA_HAS_ITEM (4-hop)"| I2
    B -.->|"TCA_EVIDENCED_BY"| V
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef hop1 fill:#c8f1ec,stroke:#2a9d8f,color:#0b3a36
    classDef hop2 fill:#ffe2c6,stroke:#e08a2e,color:#4a2800
    classDef hop3 fill:#f6d3ea,stroke:#c2569a,color:#4a1236
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-9의 두 번째 탐색 (조건부) |
| 언제 | 질문에 "같은·동일한 번호·코드·HS·세번·소호, 비슷한·유사한·다른 결정·사례" 표현이 있고 시작 연번이 있을 때. 캐시 없음 |
| 목적 | 시작 결정과 **같은 HS 6자리로 결정된 다른 결정**을 찾아요 |
| 호출 경로 | `graph_agent` → `TradeGraphSearchService.explore` → `parameters("same_hs6", …)` → `TradeRepository.select("same_hs6")` |
| 결과를 쓰는 곳 | 경로 텍스트(`(결정 563)-[TCA_HAS_ITEM]->(563:2)-[TCA_IN_HS6]->(HS6 700719)<-…`)와 관계 설명("연번 577 도 연번 563 와 같은 HS 700719 로 결정됐다"). 도착 결정은 R-10·R-11로 원문을 다시 읽어 `CASE:` 근거가 돼요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 시작 연번 | `analysis.entry_numbers` 또는 `cases[:3]`의 연번 | 정수 목록 |
| `$decision_sources` | 허용된 결정 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

역할 `cd_role_cd = 'DECIDED'`(결정된 번호)인 품목만 잇고 변경 전(`PREVIOUS`) 번호는 잇지 않아요.

**원문 Cypher**

<!-- query-source: cypher simple_graph same_hs6 -->
```cypher
// ============================================================================
// 조회명   : same_hs6 (같은 HS 6자리로 결정된 다른 사례)
// 목적     : 시작 결정이 결정된 HS6와 같은 HS6로 결정된 다른 결정을 찾는다
// 시작점   : TCA_DECISION (notice_entry_no IN $entries)
// 탐색 관계 : TCA_HAS_ITEM → TCA_IN_HS6 → (HS6) ← TCA_IN_HS6 ← TCA_HAS_ITEM, 4-hop
// 입력     : $entries, $decision_sources, $limit
// 반환     : 시작 연번, HS6, 시작·도착 품목 키, 도착 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: same_hs6)
// ============================================================================
MATCH (a:TCA_DECISION)                                                          // 시작 결정 (관세청 품목분류 고시)
      -[:TCA_HAS_ITEM]->                                                        // [1-hop] 결정 → 결정 품목
      (i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})                             // 시작 결정의 결정 품목 (DECIDED만)
      -[:TCA_IN_HS6]->                                                          // [2-hop] 품목 → HS 6자리
      (h:TCA_HS6)                                                               // HS 6자리 (두 결정이 만나는 노드)
      <-[:TCA_IN_HS6]-                                                          // [3-hop] HS 6자리 ← 다른 결정의 품목
      (j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})                             // 다른 결정의 결정 품목 (DECIDED만)
      <-[:TCA_HAS_ITEM]-                                                        // [4-hop] 품목 ← 그 결정
      (b:TCA_DECISION)                                                          // 같은 HS6로 결정된 다른 결정
WHERE a.notice_entry_no IN $entries                                             // 시작 연번
  AND b <> a                                                                    // 시작 결정 자신은 제외
MATCH (a)                                                                       // 시작 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (la:TCA_LOC)                                                              // 시작 결정의 원문 위치
MATCH (b)                                                                       // 도착 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 도착 결정의 원문 위치
WHERE la.source_artifact_id IN $decision_sources                                // 허용된 결정 원천 파일만
  AND lb.source_artifact_id IN $decision_sources
RETURN a.notice_entry_no AS start_entry, h.hs6_code AS hs6,                     // 시작 연번, 공통 HS6
       i.item_key AS start_item, j.item_key AS item,                            // 시작 품목 키, 도착 품목 키
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no,             // 도착 결정 ID, 도착 연번
       b.published_on AS published_on,                                          // 도착 공표일
       [la.source_artifact_id, lb.source_artifact_id] AS sources                // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT $limit                                                                    // 최대 경로 수 (10)
```

처리 순서: (1) 시작 결정에서 `DECIDED` 품목 → HS6까지 두 관계를 따라가요. (2) 같은 HS6에서 거꾸로 다른 결정의 `DECIDED` 품목 → 결정까지 두 관계를 따라가요(합계 **4-hop**). (3) 시작·도착 결정의 원천 파일이 허용 목록인지 확인해요. (4) 공표일 최신순, 최대 10경로만 돌려줘요.

**실제 값 넣은 쿼리:** [20 관계 탐색](실행쿼리/20_graph_same_hs6_same_hs6.cypher)

### 3.13 `same_rule`: 같은 통칙·주를 인용한 결정 (1-hop 또는 2-hop)

```mermaid
flowchart LR
    S["TCA_DECISION<br/>시작 결정 (규정을 질문에 적지 않은 경우)"]:::db
    R["TCA_RULE<br/>해석에 관한 통칙 제3호<br/>(질문에 적힌 규정이면 여기가 시작)"]:::db
    B["TCA_DECISION<br/>그 규정을 인용한 다른 결정"]:::hop1
    B2["TCA_DECISION<br/>시작 결정이 인용한 규정을 같이 인용한 결정"]:::hop2
    S -.->|"TCA_CITES_RULE (1-hop)"| R
    B -->|"TCA_CITES_RULE (규정 시작: 1-hop)"| R
    B2 -.->|"TCA_CITES_RULE (결정 시작: 2-hop)"| R
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef hop1 fill:#c8f1ec,stroke:#2a9d8f,color:#0b3a36
    classDef hop2 fill:#ffe2c6,stroke:#e08a2e,color:#4a2800
```

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-9의 세 번째 탐색 (조건부) |
| 언제 | 질문에 "같은·동일한 통칙·주, 통칙·주를 인용·적용·근거로 한 결정·사례" 표현이 있고, 허용된 규정 원천이 있으며, 질문에 적힌 규정 위치나 시작 연번 중 하나가 있을 때. 캐시 없음 |
| 목적 | 같은 통칙·주(해석 규정)를 **인용한 결정**을 찾아요 |
| 호출 경로 | `graph_agent` → `TradeGraphSearchService.explore` → `parameters("same_rule", …)` → `TradeRepository.select("same_rule")` |
| 결과를 쓰는 곳 | 경로 텍스트(`(규정 … 20261211_000002:3)<-[TCA_CITES_RULE]-(결정 634)`)와 관계 설명. 도착 결정은 R-10·R-11로 원문을 다시 읽어 근거가 돼요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$rule_sources` | 허용된 규정 원천 파일 ID | `policy.allowed(RULE_DOC, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$locators` | 질문에 적힌 규정 위치 | `cited_rules(question)`의 단위 이름 | 문자열 목록(예: `["해석에 관한 통칙 제3호"]`) |
| `$entries` | 시작 연번 | 질문에 규정이 있으면 빈 목록, 없으면 시작 연번 | 정수 목록 |
| `$decision_sources` | 허용된 결정 원천 | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

**원문 Cypher**

<!-- query-source: cypher simple_graph same_rule -->
```cypher
// ============================================================================
// 조회명   : same_rule (같은 통칙·주를 인용한 결정)
// 목적     : 질문이 지정한 규정, 또는 시작 결정이 인용한 규정을 인용한 다른 결정을 찾는다
// 시작점   : TCA_RULE (질문의 규정 위치) 또는 TCA_DECISION이 인용한 TCA_RULE
// 탐색 관계 : TCA_CITES_RULE (규정 시작 1-hop, 결정 시작 2-hop)
// 입력     : $rule_sources, $locators, $entries, $decision_sources, $limit
// 반환     : 규정 키·위치 표기, 도착 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: same_rule)
// ============================================================================
MATCH (r:TCA_RULE)                                                              // 해석 규정 위치 (통칙·주)
WHERE r.source_artifact_id IN $rule_sources                                     // 허용된 규정 원천 파일만
  AND (r.source_locator IN $locators                                            // 질문에 적힌 규정 위치이거나
       OR EXISTS {                                                              // 또는 시작 결정이 인용한 규정
              MATCH (s:TCA_DECISION)                                            // 시작 결정
                    -[:TCA_CITES_RULE]->                                        // 결정 → 규정 (인용)
                    (r)                                                         // 같은 규정
              WHERE s.notice_entry_no IN $entries })                            // 시작 연번
MATCH (r)                                                                       // 같은 규정
      <-[:TCA_CITES_RULE]-                                                      // 규정 ← 다른 결정 (인용)
      (b:TCA_DECISION)                                                          // 그 규정을 인용한 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 도착 결정의 원문 위치
WHERE lb.source_artifact_id IN $decision_sources                                // 허용된 결정 원천 파일만
  AND NOT b.notice_entry_no IN $entries                                         // 시작 결정 자신은 제외
RETURN r.location_key AS rule_key, r.source_locator AS rule,                    // 규정 위치 키, 규정 위치 표기
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no,             // 도착 결정 ID, 도착 연번
       b.published_on AS published_on,                                          // 도착 공표일
       [r.source_artifact_id, lb.source_artifact_id] AS sources                 // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT $limit                                                                    // 최대 경로 수 (10)
```

처리 순서: (1) 허용 원천의 규정 위치 중 질문이 적은 위치이거나 시작 결정이 인용한 규정을 시작 노드로 정해요. (2) 그 규정을 인용한 결정(`TCA_CITES_RULE`)을 찾아요. (3) 도착 결정의 원천 파일이 허용 목록인지 확인하고 시작 결정은 빼요. (4) 공표일 최신순, 최대 10경로만 돌려줘요. 그림의 실선은 질문이 규정을 직접 적은 경우(시작이 규정이라 **1-hop**), 점선은 규정을 적지 않아 시작 결정의 인용에서 규정을 찾는 경우(`EXISTS` 조건에서 1개, 결과 결정까지 1개로 **2-hop**)예요.

**실제 값 넣은 쿼리:** [23 관계 탐색](실행쿼리/23_graph_same_rule_same_rule.cypher)

### 3.14 `hs_hierarchy`: HS 계층 아래에서 결정된 사례 (가변 + 2, 최대 8-hop)

```mermaid
flowchart LR
    T["TCA_HS_CODE<br/>시작 코드 HS 7007"]:::db
    C1["TCA_HS_CODE<br/>HS 70071"]:::hop1
    C2["TCA_HS_CODE<br/>HS 700711"]:::hop2
    C3["TCA_HS_CODE<br/>HS 7007111000"]:::hop3
    I["TCA_DECISION_ITEM<br/>결정 품목"]:::hop3
    B["TCA_DECISION<br/>관세청 품목분류 고시 (연번 646)"]:::hop3
    V["TCA_LOC<br/>결정 원문 위치<br/>원천 파일 확인"]:::ext
    T -->|"TCA_PARENT_OF (1-hop)"| C1
    C1 -->|"TCA_PARENT_OF (2-hop)"| C2
    C2 -->|"TCA_PARENT_OF (3-hop)"| C3
    I -->|"TCA_DECIDED_AS (4-hop)"| C3
    B -->|"TCA_HAS_ITEM (5-hop)"| I
    B -.->|"TCA_EVIDENCED_BY"| V
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef hop1 fill:#c8f1ec,stroke:#2a9d8f,color:#0b3a36
    classDef hop2 fill:#ffe2c6,stroke:#e08a2e,color:#4a2800
    classDef hop3 fill:#f6d3ea,stroke:#c2569a,color:#4a1236
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-9의 네 번째 탐색 (조건부) |
| 언제 | 질문에 "하위, 상위 호·번호·코드, 계층, 호에 속, 아래의 번호·세번·코드, 세분" 표현이 있고 시작 코드와 허용 코드 원천이 있을 때. 관세율만 묻는 질문은 HS 코드가 질문에 있을 때만 이 탐색을 허용해요. 캐시 없음 |
| 목적 | 시작 HS 코드 **아래 하위 코드**(호 → 소호 → 세번)로 결정된 사례를 찾아요 |
| 호출 경로 | `graph_agent` → `TradeGraphSearchService.explore` → `parameters("hs_hierarchy", …)` → `TradeRepository.select("hs_hierarchy")` |
| 결과를 쓰는 곳 | 경로 텍스트(`(HS 7007)-[TCA_PARENT_OF]->…<-[TCA_DECIDED_AS]-(품목)<-[TCA_HAS_ITEM]-(결정 646)`)와 관계 설명. 도착 결정은 R-10·R-11로 원문을 다시 읽어 근거가 돼요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$codes` | 시작 코드 | 질문의 `analysis.hs_codes`, 없으면 앞 3건 결정 HS6의 앞 4자리 | 문자열 목록(예: `["7007"]`) |
| `$code_sources` | 허용된 코드 원천 파일 ID | `policy.allowed(HS_CODE, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$decision_sources` | 허용된 결정 원천 | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

**원문 Cypher**

<!-- query-source: cypher simple_graph hs_hierarchy -->
```cypher
// ============================================================================
// 조회명   : hs_hierarchy (HS 계층 아래에서 결정된 사례)
// 목적     : 시작 HS 코드와 그 하위 코드(최대 6단계)로 결정된 관세청 품목분류 고시를 찾는다
// 시작점   : TCA_HS_CODE (scheme_cd = 'KOREAN_HSK', hs_code IN $codes)
// 탐색 관계 : TCA_PARENT_OF*0..6 (가변 길이), TCA_DECIDED_AS, TCA_HAS_ITEM — 2~8-hop
// 입력     : $codes, $code_sources, $decision_sources, $limit
// 반환     : 코드 경로, 도착 코드 품명, 결정 품목 키, 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: hs_hierarchy)
// ============================================================================
MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})                               // 시작 코드 (한국 HSK 체계의 HS 코드)
WHERE top.hs_code IN $codes                                                     // 질문의 HS 코드
  AND top.source_artifact_id IN $code_sources                                   // 허용된 코드 원천 파일만
MATCH path = (top)                                                              // 시작 코드에서 출발하는 경로
             -[:TCA_PARENT_OF*0..6]->                                           // 상위 → 하위 코드, 0~6단계 (가변 길이)
             (c:TCA_HS_CODE)                                                    // 도착 코드 (0단계이면 시작 코드 자신)
WHERE all(n IN nodes(path)
          WHERE n.source_artifact_id IN $code_sources)                          // 경로의 모든 코드가 허용 원천이어야 함
MATCH (c)                                                                       // 도착 코드
      <-[:TCA_DECIDED_AS]-                                                      // 코드 ← 결정 품목 (결정된 코드)
      (i:TCA_DECISION_ITEM)                                                     // 그 코드로 결정된 품목
      <-[:TCA_HAS_ITEM]-                                                        // 품목 ← 결정
      (b:TCA_DECISION)                                                          // 그 품목을 가진 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 결정의 원문 위치
WHERE lb.source_artifact_id IN $decision_sources                                // 허용된 결정 원천 파일만
RETURN [n IN nodes(path) | n.hs_code] AS codes,                                 // 내려간 코드 경로 (예: 7007 → 70071 → …)
       c.nm_ko AS name, i.item_key AS item,                                     // 도착 코드 품명, 결정 품목 키
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no,             // 결정 ID, 연번
       b.published_on AS published_on,                                          // 공표일
       [n IN nodes(path) | n.source_artifact_id]
           + [lb.source_artifact_id] AS sources                                 // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT $limit                                                                    // 최대 경로 수 (10)
```

처리 순서: (1) 질문의 HS 코드와 같은 시작 코드를 찾아요. (2) `TCA_PARENT_OF*0..6`으로 하위 코드까지 내려가며 경로의 **모든 노드**가 허용 원천인지 확인해요. (3) 도착 코드로 결정된 품목(`TCA_DECIDED_AS`)과 그 결정(`TCA_HAS_ITEM`)을 찾아요. (4) 결정의 원천 파일이 허용 목록인지 확인하고 공표일 최신순 최대 10경로만 돌려줘요.

**실제 값 넣은 쿼리:** [26 관계 탐색](실행쿼리/26_graph_hs_hierarchy_hs_hierarchy.cypher)

### 3.15 `select_rate_codes`: 관세율 JSON 읽기

관세율은 **Cypher가 JSON 문자열을 읽고, Python이 JSON을 풀어 날짜·조건을 판정**해요. Cypher 안에서 날짜·협정 조건을 거르지 않아요(Oracle `select_rates`와 역할이 달라요).

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-3(조건부, 직접 관세율 질문의 품명 확인), R-12(조건부, `data_agent`) |
| 언제 | `plan.tariff`이고 수입국·HS 대상(최대 4개)이 있으며 제한되지 않은 영역이 있을 때. 허용 원천이 없으면 쿼리를 실행하지 않고 빈 결과. 캐시: 요청 안의 `_last_rates` |
| 목적 | 요청한 관세 영역·HS 6자리의 세율 묶음을 **JSON 속성 그대로** 읽어 와요 |
| 호출 경로 | R-12: `data_agent` → `TradeWorkflowService.data_work` → `TradeSearchService.tariffs` → `read_rates` → `TradeRepository.rates_for` → (`tariff_artifacts` 뒤) `select("select_rate_codes")`. R-3: `direct_analysis` → `is_official_name` → `read_rates` → 같은 경로 |
| 결과를 쓰는 곳 | `rates_for`가 JSON을 풀어 유효기간·협정 조건을 판정한 세율 행 `{(영역, HS6): [세율 행]}`을 만들고(5.5절), `tariff_document()`가 `TARIFF:KOR:<HS6>` 근거 문서를 만들어요. `answer_agent`가 표로 보여 줘요. |

**입력 값**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 수입 관세 영역 | `list(territories)` | `["KOR"]` |
| `$hs6_codes` | HS 6자리 | `list(dict.fromkeys(hs6_codes))` | 예: `["330499"]` |
| `$artifact_ids` | 정책이 기준일에 허용한 세율 원천 | 3.6 결과 → `policy.tariff_sources(원천, 기준일)[0]` | 문자열 목록 |
| `$name_ids` | 품명 허용 원천 | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |

**원문 Cypher**

<!-- query-source: cypher simple_graph select_rate_codes -->
```cypher
// ============================================================================
// 조회명   : select_rate_codes (관세율 JSON 읽기)
// 목적     : 관세 영역·HS6의 세번 노드와 세율 JSON, 묶음 상수 JSON, 품명을 읽는다
// 시작점   : TCA_TARIFF_SET (territory_cd IN $territories)
// 탐색 관계 : TCA_IN_HS6, TCA_FROM_SOURCE, TCA_RATE_FOR (각 1-hop, 값을 읽는 매칭이며 탐색 경로 아님)
// 입력     : $territories, $hs6_codes, $artifact_ids, $name_ids
// 반환     : 영역·HS6·세번, 세율 JSON, 묶음 상수 JSON 3종, 원천 파일, 출처, 품명
// 구분     : 현재 구현 [소스] simple_graph/repository/trade_repository.cypher (name: select_rate_codes)
// ============================================================================
MATCH (s:TCA_TARIFF_SET)                                                        // 영역별 관세율 묶음
WHERE s.territory_cd IN $territories                                            // 요청한 수입 관세 영역
  AND s.source_artifact_id IN $artifact_ids                                     // 정책이 기준일에 허용한 세율 원천만
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})                    // 그 묶음의 국가 세번 (속성으로 매칭)
      -[:TCA_IN_HS6]->                                                          // [1-hop] 세번 → HS 6자리
      (h:TCA_HS6)                                                               // HS 6자리
WHERE h.hs6_code IN $hs6_codes                                                  // 요청한 HS 6자리
MATCH (a:TCA_ARTIFACT {source_artifact_id: s.source_artifact_id})               // 원천 파일
      -[:TCA_FROM_SOURCE]->                                                     // [1-hop] 원천 파일 → 출처
      (src:TCA_SOURCE)                                                          // 데이터 출처·이용 조건
OPTIONAL MATCH (t)                                                              // 세번
               -[:TCA_RATE_FOR]->                                               // [1-hop, 선택] 세번 → 품명 노드
               (c:TCA_HS_CODE)                                                  // HS 코드와 품명
WHERE c.source_artifact_id IN $name_ids                                         // 허용된 품명 원천만
RETURN s.territory_cd AS territory_code, h.hs6_code AS hs6_code,                // 관세 영역 코드, HS 6자리
       t.hs_cd AS hs_code, t.rates_json AS rates_json,                          // 국가 세번, 세율 항목 JSON
       s.code_names_json AS code_names_json,                                    // 세율 구분·용도 이름표 JSON
       s.entry_constants_json AS entry_constants_json,                          // 모든 항목 공통 상수 JSON
       s.component_constants_json AS component_constants_json,                  // 모든 구성 요소 공통 상수 JSON
       s.source_artifact_id AS source_artifact_id, a.file_nm AS file_name,      // 원천 파일 ID, 파일명
       a.source_as_of AS source_as_of, src.source_key AS source_key,            // 원천 기준일, 출처 키
       c.nm_ko AS name_ko, c.nm_en AS name_en                                   // 품명(국문), 품명(영문)
ORDER BY hs_code                                                                // 세번 순
```

처리 순서: (1) 허용된 세율 묶음을 영역으로 골라요. (2) 묶음의 세번 노드 중 요청한 HS6에 속하는 것을 찾아요. (3) 원천 파일의 출처를 잇고, 있으면 품명을 `OPTIONAL MATCH`로 붙여요. (4) 세번 순으로 돌려줘요. 관계 통과는 `TCA_TARIFF_CODE -IN_HS6→ TCA_HS6`(1-hop), `TCA_ARTIFACT -FROM_SOURCE→ TCA_SOURCE`(1-hop), `TCA_TARIFF_CODE -RATE_FOR→ TCA_HS_CODE`(1-hop, 선택)이며 모두 **값을 읽기 위한 매칭**이에요.

**실제 값 넣은 쿼리:** [12 관세율](실행쿼리/12_tariff_select_rate_codes.cypher)

> **2026-12-24 변경.** `select_heading_sixes`와 `select_national_codes`는 이제 규정 단계(`rule_agent`) 안에서 호와 소호가 선정됐을 때 읽어요([품목분류 단계·상태 설계](../품목분류_단계_상태_설계.md)). 쿼리는 그대로예요. 규정 단계에서 읽지 않은 6자리의 세번만 컨트롤러가 화면용으로 더 읽어요. 실제 Neo4j에서 읽기 전용으로 실행해 확인했어요. 아래 문장은 처음 추가했을 때의 기록이에요.
>
> **2026-12-22 추가.** 답변이 끝난 뒤 컨트롤러가 화면에 보일 값을 따로 읽는 조회예요. LangGraph 노드 밖에서 돌고, 실패해도 답변은 그대로 둬요(빈 값 → 화면은 6자리 표기 유지·6자리 질문 없음·수입 요건 `확인 필요`). 네 패키지가 같은 화면을 쓰게 되면서 네 패키지에 모두 들어갔어요. 이 환경에서는 실제 DB 실행 기록이 없고 시험은 가짜 저장소로만 했어요. Neo4j 조회 문장 가운데 `select_customs_confirm` 만 2026-12-23 에 실제 그래프에서 확인했고, 나머지는 아직 확인하지 않았어요.

### 3.16 `select_national_codes`: HS 6자리 아래 한국 10자리 세번

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | 결과 조립 때 후보 HS6 또는 답변·질문 칸에 이름이 나온 6자리가 있을 때만. 차단·업무 범위 밖이면 건너뜀. 캐시 없음 |
| 호출 클래스·메서드 | `TradeGraphController.respond` → `screen_lookups` → `national_codes` → `TradeRepository.national_codes` → `select("select_national_codes")` |
| 조회 목적 | 후보 6자리 아래 한국 HSK 10자리 세번과 품명을 읽어요. 화면의 `8482.10-□□□□ · 세번 N개` 표기, 6자리가 하나로 정해졌을 때의 10자리 보기 질문, 세율 칸의 `번호: 세율` 에 써요 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$artifact_ids` | HS_CODE 정책이 허용한 원천 파일 ID | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |
| `$hs6_codes` | 조회할 HS 6자리 | 6자리만, 중복 제거 | 문자열 목록 |
| `$as_of_date` | 질문 기준일 | `result.reference.evaluated_date`, 없으면 오늘 | `YYYYMMDD` |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_graph select_national_codes -->
```cypher
// name: select_national_codes
// HS 6자리 아래 한국 10자리 세번과 품명 (화면의 "8482.10-□□□□ · 세번 3개" 표기와 10자리 질문용). 판본은 select_hs_headings 와 같게 하나만
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (c:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE c.level = 10 AND c.source_artifact_id IN $artifact_ids AND substring(c.hs_code, 0, 6) IN $hs6_codes
RETURN substring(c.hs_code, 0, 6) AS hs6, c.hs_code AS hs_code, c.nm_ko AS name_ko
ORDER BY hs_code
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `hs6` | HS 6자리 |
| `hs_code` | 10자리 세번(`TCA_HS_CODE` level 10) |
| `name_ko` | 한국어 품명 |

**실제 실행 결과.** 이 환경에서 실행한 기록은 없어요(시험은 가짜 저장소).

**다음 단계로 넘기는 값.** `{6자리: [{code, name}]}`. 표에 없는 6자리는 빈 목록이고, 화면은 6자리 표기를 그대로 둬요. 조회가 실패하면 빈 dict 로 두고 답변은 막지 않아요.

### 3.17 `select_heading_sixes`: 호(4자리) 아래 6자리와 5자리 묶음 이름

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | 결과 조립 때 후보 HS6 가 있을 때만(호 = 앞 4자리). 차단·업무 범위 밖이면 건너뜀. 캐시 없음 |
| 호출 클래스·메서드 | `TradeWorkflowService` 규정 단계 → `ClassificationStageService.lookup` → `TradeRepository.heading_sixes` → `select("select_heading_sixes")` |
| 조회 목적 | 후보 호 아래 한국 HSK 6자리 소호, 품명, 바로 위 5자리 묶음 이름을 읽어요. 소호 단계에서 고를 수 있는 번호를 정하고, 소호가 하나뿐인지 확인하는 데 써요 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$artifact_ids` | HS_CODE 정책이 허용한 원천 파일 ID | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |
| `$headings` | 조회할 호 4자리 | 4자리만, 중복 제거 | 문자열 목록 |
| `$as_of_date` | 질문 기준일 | `result.reference.evaluated_date`, 없으면 오늘 | `YYYYMMDD` |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_graph select_heading_sixes -->
```cypher
// name: select_heading_sixes
// 호(4자리) 아래 한국 HSK 6자리와 품명, 바로 위 5자리 묶음 이름 (화면의 6자리 질문 보기용). 판본은 select_hs_headings 와 같게 하나만
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (c:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE c.level = 6 AND c.source_artifact_id IN $artifact_ids AND substring(c.hs_code, 0, 4) IN $headings
OPTIONAL MATCH (p:TCA_HS_CODE)-[:TCA_PARENT_OF]->(c)
WHERE p.level = 5
RETURN substring(c.hs_code, 0, 4) AS heading, c.hs_code AS hs6, c.nm_ko AS name_ko, p.nm_ko AS group_name_ko
ORDER BY hs6
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `heading` | 호 4자리 |
| `hs6` | 6자리 소호(`TCA_HS_CODE` level 6) |
| `name_ko` | 한국어 품명 |
| `group_name_ko` | `TCA_PARENT_OF` 로 이어진 5자리 묶음 이름 |

**실제 실행 결과.** 이 환경에서 실행한 기록은 없어요(시험은 가짜 저장소).

**다음 단계로 넘기는 값.** `{호: [{code, name, group}]}`. 소호 단계(`judge_subheading`)가 이 목록 안에서만 번호를 선정해요. 조회가 실패하면 이미 읽어 둔 품명 행으로 대신해요.

### 3.18 `select_customs_confirm`: 수입 요건 조회 기록 수와 요건 줄

| 항목 | 내용 |
|---|---|
| 실행 순서 | 응답 조립 끝 (화면 보조, LangGraph 실행 뒤) |
| 실행 시점·조건 | 결과 조립 때 후보 HS6 가 있을 때만. 차단·업무 범위 밖이면 건너뜀. 캐시 없음 |
| 호출 클래스·메서드 | `TradeGraphController.respond` → `screen_lookups` → `customs_requirements` → `TradeRepository.customs_confirm` → `select("select_customs_confirm")` |
| 조회 목적 | Oracle 의 `select_customs_confirm_checks`·`select_customs_confirm_items` 와 같은 값을 한 문장으로 읽어요. HS 10자리 노드의 조회 속성 `cfrm_import_*` 와 관계 `TCA_REQUIRES_CONFIRM` → `TCA_CSTM_CFRM` ([그래프 설계](../../03_데이터베이스/Neo4j_수입요건_그래프_설계.md)) |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$hs6_codes` | 조회할 HS 6자리 | 중복 제거 | 문자열 목록 |
| `$imex` | 수출입 구분 | 기본값 `"2"`(수입) | 문자 1자리 |
| `$as_of_date` | 판본·연결의 유효 기준일 | `today_text()` | `YYYYMMDD` |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_graph select_customs_confirm -->
```cypher
// name: select_customs_confirm
// 세관장 확인 대상(수입 요건)을 HS 6자리로 읽는다. HS 10자리 노드의 조회 속성 cfrm_import_* 와 관계 TCA_REQUIRES_CONFIRM → TCA_CSTM_CFRM
// (적재: tools/data_pipeline/load_customs_confirm_graph.py, 설계: docs/03_데이터베이스/Neo4j_수입요건_그래프_설계.md).
// Oracle 조회와 같은 기준: 기준일에 유효한 한국 HSK 판본과 연결, 같은 번호의 같은 법령·기관은 시작일이 가장 늦은 줄만, 번호·법령·기관 순.
// total 은 그 6자리 아래 10자리 번호 수, checked 는 그중 정상 조회한 번호 수(0 이면 화면은 "확인 필요")
UNWIND $hs6_codes AS hs6
OPTIONAL MATCH (:TCA_HS6 {hs6_code: hs6})<-[:TCA_IN_HS6]-(h:TCA_HS_CODE {level: 10})-[:TCA_IN_EDITION]->(e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE coalesce(e.valid_start_date, '00000101') <= $as_of_date AND coalesce(e.valid_end_date, '99991231') >= $as_of_date
WITH hs6, collect(h) AS all_codes
WITH hs6, size(all_codes) AS total, [x IN all_codes WHERE $imex = '2' AND x.cfrm_import_result_cd = 'OK'] AS codes
CALL (codes) {
  UNWIND codes AS h
  MATCH (h)-[q:TCA_REQUIRES_CONFIRM {imex_cd: $imex}]->(r:TCA_CSTM_CFRM)
  WHERE q.valid_start_date <= $as_of_date AND q.valid_end_date >= $as_of_date
  WITH h, q, r ORDER BY q.valid_start_date DESC
  WITH h, r.cfrm_law_cd AS law_cd, r.aprv_agnc_cd AS agency_cd,
       head(collect({hs_cd: h.hs_code, law_cd: r.cfrm_law_cd, law_nm: r.cfrm_law_nm, agency_cd: r.aprv_agnc_cd,
                     agency_nm: r.aprv_agnc_nm, doc_nm: r.cfrm_doc_nm, start_date: q.valid_start_date})) AS item
  WITH item ORDER BY item.hs_cd, item.law_nm, item.agency_nm
  RETURN collect(item) AS items
}
RETURN hs6, size(codes) AS checked, total, items
```

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `hs6` | HS 6자리 |
| `checked` | 정상 조회한 10자리 번호 수 |
| `total` | 그 6자리 아래 10자리 번호 수 |
| `items` | 요건 줄 목록(`hs_cd, law_cd, law_nm, agency_cd, agency_nm, doc_nm, start_date`) |

**실제 실행 결과 (2026-12-23, 실제 Neo4j).** `851713` checked 1/1·요건 6줄, `854233` checked 4/4·0줄, `242400` checked 0/1(확인 필요). HS 6자리 5,613개 전체에서 `simple` 의 Oracle 조회와 화면 문구·요건 줄·순서가 같았어요.

**다음 단계로 넘기는 값.** `{6자리: {checked, total, items}}`. `checked` 가 0 이면 화면은 `확인 필요`예요.

### 3.90 2026-12-26 기준 추가·변경 조회

아래 두 문장은 2026-12-25~26에 더해졌어요. 모두 읽기 전용이고 `simple_graph/repository/trade_repository.cypher` 가 원문이에요. 이 절의 쿼리는 문서를 쓰며 실행하지 않아 실측 결과가 없어요.

#### 3.90.1 `select_item_names`: 질문 낱말이 품목 이름에 있는지 확인

| 항목 | 내용 |
|---|---|
| 실행 시점·조건 | `planner` 의 질문 분석에서 의도가 불분명할 때만 (`needs_names`) |
| 호출 | `TradePlannerService.analyze` → `TradeRepository.item_names` |
| 다음 단계 | 이름이 있으면 그 이름을 알려 주고 질문 분석을 한 번 더 해요. 없다고 의도를 바꾸지는 않아요 |

<!-- query-source: cypher simple_graph select_item_names -->
```cypher
// name: select_item_names
// 질문 속 말이 들어 있는 품목분류명 (의도가 불분명한 질문에서 물품 이름인지 볼 때만 사용). 짧은 이름부터
MATCH (c:TCA_HS_CODE)
WHERE c.source_artifact_id IN $artifact_ids AND any(word IN $words WHERE c.nm_ko CONTAINS word)
RETURN DISTINCT c.nm_ko AS name, size(c.nm_ko) AS name_length
ORDER BY name_length, name
LIMIT 8
```

#### 3.90.2 `select_standard_items`: 관세청 표준품명과 규격 항목

| 항목 | 내용 |
|---|---|
| 실행 시점·조건 | 고른 10자리 번호의 상세 정보·서식을 화면에서 만들 때. 번호별로 프로세스 캐시 |
| 호출 | `standard_items` (`trade_form_reference_service.py`) → `TradeRepository.standard_item_lines` |
| 다음 단계 | 신고할 때 적는 항목을 알려 주는 참고 자료예요. 번호를 정하는 근거나 이 물품의 사실로 쓰지 않아요 |

<!-- query-source: cypher simple_graph select_standard_items -->
```cypher
// name: select_standard_items
// 관세청 표준품명과 규격 줄 (HSK 10자리 정확 조회). 규격 줄은 품명 노드의 specs_json 에 원천 파일의 줄 순서대로 있고 spec_columns 가 열 이름
// (적재: tools/data_pipeline/load_standard_item_graph.py, 설계: docs/03_데이터베이스/Neo4j_표준품명_그래프_설계.md)
MATCH (:TCA_HS_CODE {hs_code: $hs_code})-[:TCA_HAS_STANDARD_ITEM]->(n:TCA_STANDARD_ITEM)
WHERE n.source_artifact_id IN $artifact_ids
RETURN n.item_nm_no AS item_no, n.item_nm AS item_name, n.nm_ko AS name_ko, n.nm_en AS name_en, n.spec_columns AS spec_columns, n.specs_json AS specs_json
ORDER BY item_no
```

#### 3.90.3 기존 조회의 호출 지점 변화

- `select_heading_sixes`·`select_national_codes`: 화면 표시와 **세트·비교 물품의 단계 판단**에서 불러요. 후보 트리 구성은 2026-12-26부터 3.91절의 `select_code_tree` 를 써요.
- 수입 요건 조회(`select_customs_confirm`): 결과 정리(Controller) 외에, 번호를 고른 뒤 **이어 묻는 차례의 `answer_agent`** 도 불러요.
- `[실행쿼리](실행쿼리/)` 의 파일과 앞 절의 실행 결과 가운데 `reclassification` 은 원문이 바뀌기 전 값이에요.

### 3.91 `select_code_tree`: 후보 트리의 계층을 DB 관계로 한 번에 읽기 (2026-12-26, `3a8215ab`)

| 항목 | 내용 |
|---|---|
| 실행 시점 | `rule_agent` 가 후보 트리를 만들 때 한 번 (`TradeWorkflowService.tree_work`). 화면에서 펼치고 고를 때는 조회하지 않아요 |
| 호출 | `TradeRepository.code_tree(policy, headings, as_of)` |
| 따라가는 것 | `TCA_PARENT_OF*0..6` 관계. 5자리와 7~9자리 중간 묶음도 함께 |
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

<!-- query-source: cypher simple_graph select_code_tree -->
```cypher
// name: select_code_tree
// 호(4자리) 아래 한국 HSK 번호 전체를 부모 관계(TCA_PARENT_OF)로 한 번에 읽음. 5·7~9자리 중간 묶음도 함께 (화면의 후보 트리, 물품 설명, 고른 번호 검토용)
// 판본은 select_national_codes 와 같게 하나만 쓴다. 고를 수 있는 6·10자리는 HS_CODE 정책이 허용한 원천 파일의 행만, 중간 묶음은 그 이름만 씀
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (:TCA_HS_CODE {level: 2})-[:TCA_PARENT_OF]->(h:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE substring(h.hs_code, 0, 4) IN $headings              // 류 바로 아래 번호부터 (호, 호 없이 류에 달린 242400)
MATCH (h)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
WHERE c.source_artifact_id IN $artifact_ids OR NOT c.level IN [6, 10]
OPTIONAL MATCH (p:TCA_HS_CODE)-[:TCA_PARENT_OF]->(c)
RETURN c.hs_code AS hs_code, p.hs_code AS parent_code, c.nm_ko AS name_ko
ORDER BY hs_code
```

- `select_heading_sixes`·`select_national_codes` 는 **없애지 않았어요.** 후보 트리 구성에서만 빠졌고, 세트·비교 물품의 단계 판단과 화면 표시(10자리 세번)에는 계속 써요.
- 측정(개발 시 읽기 전용, 호 5개 9회 중앙값): 조회 두 번 615ms → 한 번 307ms. 이 문서를 쓰며 다시 실행하지 않았어요. 설명은 [후보 트리 설계 10차 개선](../품목분류_후보트리_설계.md#10차-개선-db-관계로-계층-한-번에-조회-결과-위쪽의-분류-경로-2026-12-26)에 있어요.

## 4. 실제 값을 넣은 실행 쿼리

바인드 자리에 실제 값을 넣은 쿼리 파일이에요. 2026-12-20 읽기 전용 재현 실행에서 기록했고, 파일 이름 앞 번호가 실행 순서예요. 그대로 복사해 읽기 전용 세션에서 실행할 수 있어요.

| 번호 | 단계 | 파일 |
|---|---|---|
| 01 | 초기화 | [01_init_select_territories.cypher](실행쿼리/01_init_select_territories.cypher) |
| 02 | 초기화 | [02_init_select_sources.cypher](실행쿼리/02_init_select_sources.cypher) |
| 03 | 초기화 | [03_init_select_usage_policy.cypher](실행쿼리/03_init_select_usage_policy.cypher) |
| 04 | 초기화 | [04_init_select_chunks.cypher](실행쿼리/04_init_select_chunks.cypher) |
| 05 | 초기화 | [05_init_select_hs_headings.cypher](실행쿼리/05_init_select_hs_headings.cypher) |
| 06 | 계획 | [06_plan_select_tariff_artifacts.cypher](실행쿼리/06_plan_select_tariff_artifacts.cypher) |
| 07 | 검색 | [07_retrieval_select_chunks_by_vector.cypher](실행쿼리/07_retrieval_select_chunks_by_vector.cypher) |
| 08 | 검색 | [08_retrieval_select_chunks_by_vector.cypher](실행쿼리/08_retrieval_select_chunks_by_vector.cypher) |
| 09 | 검색 | [09_retrieval_select_decisions.cypher](실행쿼리/09_retrieval_select_decisions.cypher) |
| 10 | 검색 | [10_retrieval_select_decision_items.cypher](실행쿼리/10_retrieval_select_decision_items.cypher) |
| 11 | 관세율 | [11_tariff_select_tariff_artifacts.cypher](실행쿼리/11_tariff_select_tariff_artifacts.cypher) |
| 12 | 관세율 | [12_tariff_select_rate_codes.cypher](실행쿼리/12_tariff_select_rate_codes.cypher) |
| 13 | 연번 | [13_entry_select_decision_ids_by_entry.cypher](실행쿼리/13_entry_select_decision_ids_by_entry.cypher) |
| 14 | 관계 탐색 | [14_graph_reclassification_prior_reclassification.cypher](실행쿼리/14_graph_reclassification_prior_reclassification.cypher) |
| 15 | 관계 탐색 | [15_graph_reclassification_prior_select_decisions.cypher](실행쿼리/15_graph_reclassification_prior_select_decisions.cypher) |
| 16 | 관계 탐색 | [16_graph_reclassification_prior_select_decision_items.cypher](실행쿼리/16_graph_reclassification_prior_select_decision_items.cypher) |
| 17 | 관계 탐색 | [17_graph_reclassification_replaced_reclassification.cypher](실행쿼리/17_graph_reclassification_replaced_reclassification.cypher) |
| 18 | 관계 탐색 | [18_graph_reclassification_replaced_select_decisions.cypher](실행쿼리/18_graph_reclassification_replaced_select_decisions.cypher) |
| 19 | 관계 탐색 | [19_graph_reclassification_replaced_select_decision_items.cypher](실행쿼리/19_graph_reclassification_replaced_select_decision_items.cypher) |
| 20 | 관계 탐색 | [20_graph_same_hs6_same_hs6.cypher](실행쿼리/20_graph_same_hs6_same_hs6.cypher) |
| 21 | 관계 탐색 | [21_graph_same_hs6_select_decisions.cypher](실행쿼리/21_graph_same_hs6_select_decisions.cypher) |
| 22 | 관계 탐색 | [22_graph_same_hs6_select_decision_items.cypher](실행쿼리/22_graph_same_hs6_select_decision_items.cypher) |
| 23 | 관계 탐색 | [23_graph_same_rule_same_rule.cypher](실행쿼리/23_graph_same_rule_same_rule.cypher) |
| 24 | 관계 탐색 | [24_graph_same_rule_select_decisions.cypher](실행쿼리/24_graph_same_rule_select_decisions.cypher) |
| 25 | 관계 탐색 | [25_graph_same_rule_select_decision_items.cypher](실행쿼리/25_graph_same_rule_select_decision_items.cypher) |
| 26 | 관계 탐색 | [26_graph_hs_hierarchy_hs_hierarchy.cypher](실행쿼리/26_graph_hs_hierarchy_hs_hierarchy.cypher) |
| 27 | 관계 탐색 | [27_graph_hs_hierarchy_select_decisions.cypher](실행쿼리/27_graph_hs_hierarchy_select_decisions.cypher) |
| 28 | 관계 탐색 | [28_graph_hs_hierarchy_select_decision_items.cypher](실행쿼리/28_graph_hs_hierarchy_select_decision_items.cypher) |
| 29 | 요청 끝 | [29_post_select_usage_policy.cypher](실행쿼리/29_post_select_usage_policy.cypher) |

## 5. Python 처리와 데이터 전달

### 5.1 이용 정책 필터와 파라미터

| Cypher | 파라미터 | 의미 |
|---|---|---|
| `select_usage_policy` | (없음) | `TCA_ARTIFACT -HAS_USAGE→ TCA_USAGE`와 `-FROM_SOURCE→ TCA_SOURCE`로 원천 파일별 사용 판정과 허용 여부 4종을 읽고, Python `DataUsagePolicy`가 허용 원천 목록을 만들어요 |
| `select_tariff_artifacts` | `$territories` | 영역별 세율 원천 |
| `select_chunks` | `$case_ids`, `$rule_ids` | 검색 허용 청크(BM25 입력) |
| `select_chunks_by_vector` | `$candidate_count` 1000, `$vector`, `$document_kind`, `$artifact_ids`, `$limit_count` 20 | 벡터 검색 |
| `select_decision_ids_by_entry` | `$entries`, `$artifact_ids` | 질문의 연번 → 결정 ID |
| `select_decisions`, `select_decision_items` | `$ids`, `$artifact_ids` | 결정 원문·품목(`substring(l.body, 0, 32000)`) |
| `select_hs_headings` | `$as_of_date`, `$artifact_ids` | 기준일에 유효한 한국 HSK 판본의 6자리·4자리 품명 |
| `select_rate_codes` | `$territories`, `$hs6_codes`, `$artifact_ids`, `$name_ids` | 관세율 JSON |
| 관계 탐색 4종 | `$entries`·`$codes`·`$locators`, `$decision_sources`·`$rule_sources`·`$code_sources`, `$limit` | 관계 탐색 |

원천 파일 ID는 Oracle과 같은 체계예요(예: `20261211_000005`). 관계 탐색의 허용 원천은 `RAG_PATH`와 `GRAPH_PATH`가 모두 허용된 원천이에요(`allowed_sources`). [실측 12-19]에서 `decision_sources`는 `["20261211_000017"]`, `code_sources`는 `["20261211_000001","20261211_000002","20261211_000008","20261211_000011"]`이었어요.

### 5.2 키워드 BM25 [소스]

| 항목 | 내용 |
|---|---|
| 실행 위치 | **Python 메모리**(`Corpus`, [소스](../../../simple_graph/service/trade_search_service.py)). Neo4j는 색인 입력만 줘요 |
| 대상 1: 청크 | `select_chunks`가 읽은 청크 887행. `unit_locator` + `chunk_body`를 이어 붙여 한 건으로 써요. 관세청 품목분류 고시와 해석 규정을 `document_kind`로 나눠 검색해요 |
| 대상 2: 품명 | `select_hs_headings`가 읽은 HS6. 한 건은 `heading_name_ko` + `name_ko` + `name_en` |
| 형태소 | Kiwi. 명사(`N*`)·동사(`V*`)와 외래어·숫자·한자·어근(`SL`,`SN`,`SH`,`XR`) 토큰의 표면형만 남기고 질문에서는 일반어 불용어를 빼요 |
| 점수 | `rank_bm25`의 `BM25Okapi` 기본값(k1 1.5, b 0.75, epsilon 0.25). 점수가 0 이하이면 빼요 |
| 결과 | 청크: 문서 종류별 상위 `SEARCH_TOP_K = 20`. 품명: 구성품당 상위 `HS_NAME_TOP_K = 8` |

### 5.3 RRF 결합 [소스]

실행 위치는 **Python 메모리**(`rrf_fusion`)예요. Oracle 기준 패키지와 같은 코드를 복사한 별도 파일이에요.

- 벡터 순위 목록과 BM25 순위 목록에서 `r`위인 청크 ID에 `1 / (RRF_C + r)`을 더해요(`RRF_C = 60`). 합이 큰 순, 같으면 ID 순이며 상위 `FUSED_TOP_K = 12`를 써요. 한쪽에만 있는 청크도 그 한쪽 점수로 올라요.
- 관세청 품목분류 고시는 최대 `MAX_CASES = 5`, 해석 규정은 `MAX_RULES = 3`까지 근거로 써요.

**[계산] RRF 산술 예.** [기록 12-11]의 블루투스 이어폰 질문(Oracle)에서 청크별 (벡터 순위, 키워드 순위)는 연번 592 (1, 1), 480 (2, 14), 406 (3, 4), 405 (4, 11)이었어요.

| 연번 | 벡터 순위 | 키워드 순위 | RRF 점수 = 1/(60+벡터) + 1/(60+키워드) |
|---:|---:|---:|---:|
| 592 | 1 | 1 | 0.016393 + 0.016393 = **0.032787** |
| 406 | 3 | 4 | 0.015873 + 0.015625 = 0.031498 |
| 405 | 4 | 11 | 0.015625 + 0.014085 = 0.029710 |
| 480 | 2 | 14 | 0.016129 + 0.013514 = 0.029643 |

순수 RRF 순서는 592 → 406 → 405 → 480이에요(당시 최종 순위가 다른 것은 12-11 실행이 LLM 재순위화를 쓰던 시기라서이며, 재순위화는 `e312b98`에서 제거되었어요).

### 5.4 관계 탐색의 시작 노드 선정

관계 탐색은 **시작 노드를 먼저 정한 뒤** 그 노드에서 관계를 따라가요. 시작 노드는 LLM이 정하지 않고 아래 규칙(Python)이 정해요.

```mermaid
flowchart TD
    Q["질문·분석 결과<br/>analysis"]:::sup
    PL["graph_traversals<br/>질문 표현 정규식으로 탐색 이름 선택"]:::sup
    E1["질문에 고시 연번이 있음<br/>entry_numbers"]:::search
    E2["질문에 연번 없음<br/>검색된 관세청 품목분류 고시 앞 3건의 연번"]:::search
    R1["질문에 통칙·주가 적힘<br/>cited_rules → locators"]:::search
    C1["질문에 HS·HSK 코드가 있음<br/>analysis.hs_codes"]:::search
    C2["코드 없음<br/>앞선 사례의 결정 HS6 앞 4자리"]:::search
    N1["TCA_DECISION<br/>notice_entry_no 인덱스로 매칭"]:::db
    N2["TCA_RULE<br/>source_locator 매칭"]:::db
    N3["TCA_HS_CODE<br/>hs_code 인덱스로 매칭"]:::db
    Q --> PL
    PL --> E1
    PL --> E2
    PL --> R1
    PL --> C1
    PL --> C2
    E1 --> N1
    E2 --> N1
    R1 --> N2
    C1 --> N3
    C2 --> N3
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

| 탐색 | 질문 표현 조건(정규식) | 시작 노드 | 시작값이 없으면 |
|---|---|---|---|
| `reclassification` | 재변경, 다시 변경·바뀌, 변경 이력·후보·된, 바뀌·바뀐, 종전 | 질문의 연번 → 없으면 검색 사례 앞 `MAX_GRAPH_START = 3`개의 연번 | 실행하지 않음 |
| `same_hs6` | 같은·동일한 번호·코드·HS·세번·소호, 비슷한·유사한·다른 결정·사례 | 위와 같음 | 실행하지 않음 |
| `same_rule` | 같은·동일한 통칙·주, 통칙·주를 인용·적용·근거로 한 결정·사례 | 질문에 적힌 규정 위치(`locators`). 없으면 시작 결정이 인용한 규정 | 규정 원천이 없거나 규정·연번이 모두 없으면 실행하지 않음 |
| `hs_hierarchy` | 하위, 상위 호·번호·코드, 계층, 호에 속, 아래의 번호·세번·코드, 세분 | 질문에 적힌 HS 코드. 없으면 앞선 사례(앞 3건)의 결정 HS6 앞 4자리 | 코드나 코드 원천이 없으면 실행하지 않음 |

- 관세율만 묻는 질문(`topics == {"tariff"}`)은 `hs_hierarchy`만 허용하며 그것도 HS 코드가 질문에 있을 때뿐이에요. "바뀌었나" 같은 표현을 결정 이력 탐색으로 오해하지 않기 위해서예요.
- 관계 탐색이 있으면(질문에 HS 코드가 있는 `hs_hierarchy`만 있는 경우를 빼고) 계획이 검색(`plan.search`)도 켜요.
- 허용된 결정 원천이 하나도 없으면 탐색 상태가 `RESTRICTED`가 되고 Cypher를 실행하지 않아요. 탐색 중 오류가 나면 상태를 `FAILED`로 남기고 탐색 근거 없이 계속해요.
- 같은 요청에서 시작 연번이 먼저 있으면 검색 사례보다 우선해요. 예: [기록 12-18] 질문 "연번 563 …"의 시작 연번은 `[563]`이에요.
- 탐색 결과의 도착 결정은 탐색 종류별 큐에서 번갈아 하나씩 골라 이미 근거에 있는 연번을 빼고 최대 `MAX_GRAPH_CASES = 4`개를 R-10으로 다시 읽어요.

**hop 요약**

| 탐색 | 실제 관계 경로 | hop | 확정 여부 |
|---|---|---|---|
| `reclassification` (공통 종전공문) | 결정 -CITES_PRIOR→ 종전공문 ←CITES_PRIOR- 결정 | **2** | 후보 |
| `reclassification` (후속 결정) | 결정 -REPLACED_BY- 결정 | **1** | 확정(원천 기록) |
| `same_hs6` | 결정 →HAS_ITEM→ 품목 →IN_HS6→ HS6 ←IN_HS6← 품목 ←HAS_ITEM← 결정 | **4** | 확정 |
| `same_rule` (질문에 규정) | 규정 ←CITES_RULE- 결정 | **1** | 확정 |
| `same_rule` (시작 결정의 인용) | 결정 →CITES_RULE→ 규정 ←CITES_RULE← 결정 | **2** | 확정 |
| `hs_hierarchy` | 코드 →PARENT_OF*0..6→ 코드 ←DECIDED_AS← 품목 ←HAS_ITEM← 결정 | **2 ~ 8** (예: 5) | 확정 |

- **검색 단계와 구분:** 임베딩, 벡터 검색, BM25, RRF, 결정 원문 조회, 관세율 조회는 관계를 따라가는 탐색이 아니므로 hop에 넣지 않아요.
- **관세청 품목분류 고시 → 관세율은 그래프 hop이 아니에요.** 모형에는 `TCA_DECISION_ITEM -IN_HS6→ TCA_HS6 ←IN_HS6- TCA_TARIFF_CODE` 경로가 있으나 구현된 Cypher는 이를 따라가지 않아요. Python이 결정의 `decided_hs6`를 읽어 `select_rate_codes`에 HS6로 넘기는 **별도 정형 조회**예요.
- 단순 JOIN으로 되는 관계에서 GraphRAG가 더 낫다고 가정하지 않아요([개발범위 7절](../../01_프로젝트/품목분류_개발범위.md#7-비교-평가와-개발-착수-조건)). 같은 HS6 관계는 Oracle 자기 조인으로도 같은 결과가 나왔어요(6.2절).

### 5.5 관세율 JSON 해석과 날짜·조건 판정

```mermaid
flowchart TD
    CY["select_rate_codes (Cypher)<br/>세번 노드의 rates_json + 묶음 상수 JSON"]:::search
    JS["rates_for: JSON 해석<br/>상수와 항목을 합쳐 세율 행으로 복원"]:::search
    VA["기준일·유효기간 판정 (Python)<br/>시작일 ≤ 기준일 ≤ 종료일 · 99991231 · 시작일 없음은 START_UNKNOWN"]:::search
    CO["과거 기준일은 시작일이 확인된 세율만 (Python)<br/>기준일이 오늘보다 앞이면 적용"]:::search
    AG["협정·원산지 조건 판정 (Python)<br/>한국 원산지 또는 구분 없음만"]:::search
    PF["세번 접두 필터 (Python)<br/>HSK 10자리 질문이면 해당 세번만"]:::search
    TD["tariff_document<br/>TARIFF:KOR:330499 근거 문서"]:::search
    DB[("Neo4j<br/>M3 그래프")]:::db
    CY --- DB
    CY --> JS
    JS --> VA
    VA --> CO
    CO --> AG
    AG --> PF
    PF --> TD
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

| 조건 | 판정 위치 | 규칙 [소스] |
|---|---|---|
| 허용 원천 | Cypher + Python | `$artifact_ids`는 `policy.tariff_sources(..., 기준일)`이 허용한 파일만. 허용 원천이 없으면 쿼리를 실행하지 않고 빈 결과 |
| 유효기간 | **Python** | `시작일 없음 또는 시작일 ≤ 기준일`이고 `종료일 없음 또는 종료일 = 99991231 또는 종료일 ≥ 기준일`(양쪽 경계 포함) |
| 시작일 불명 | **Python** | 제외하지 않고 `START_UNKNOWN`으로 표시. 기준일이 오늘보다 과거(`date_value < today_text()`)이면 시작일이 확인된 세율만 써요 |
| 협정·원산지 | **Python** | `agreement_label`이 없거나 `origin_country_cd`가 없음 또는 `KOR`인 항목만 |
| 세번 접두 | **Python** | `national_cd_raw`가 질문의 HS·HSK 번호로 시작하는 세번만. 일치가 없으면 HS6 전체 |

`tariff_document`는 같은 세번끼리 묶어 세번 최대 6개, 세번당 세율 행 최대 14개를 표시해요.

## 6. 대표 질문으로 보는 조회 흐름

질문 하나가 어떤 쿼리를 거쳐 답변 근거가 되는지 대표 질문 3개로 보여요. 조회 결과 데이터는 싣지 않아요.

### 6.1 대표 질문 1: 정형 관세율 (HS 330499, 한국 수입)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "2026년 12월 18일 기준으로 HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?" (E1-K-T01) |
| 조회 목적 | 한국 수입, HS6 330499에 속한 국가 세번별 세율을 **정확 조회**해요. 사례·규정 검색과 관계 탐색은 필요 없어요 |
| 실행 쿼리 | R-2 `select_usage_policy`, R-4 `select_tariff_artifacts`, R-12 `select_tariff_artifacts` → `select_rate_codes`, R-13 `select_usage_policy` [소스 기준 순서] |
| 조회 대상 | `TCA_TARIFF_SET` → `TCA_TARIFF_CODE` → `TCA_HS6`(+ `TCA_HS_CODE`) |
| 조건 | `$territories = ["KOR"]`, `$hs6_codes = ["330499"]`, 평가 기준일 `20261218`. 원천 파일 ID는 [기록 12-18]에 값이 남아 있지 않아요 |

이 뒤에 Python이 `rates_json`을 풀어 기준일 `20261218`로 유효기간을 판정해요(5.5절).

[실측 12-19]에서 같은 조건의 Neo4j `rates_for`는 124행(세번별 29/31/32/32), 약 1.2초였고 Oracle `select_rates`와 **행 수·세번별 분포가 같아요**. 행 값 단위의 대조는 이전 기록(HS6 5,613개 전수, 기준일 2개, 2026-12-18, [평가 3절](../../05_평가/평가_검증결과.md#3-oracle과-neo4j-일치-대조-실측))에 의존해요.

**답변 근거로 쓰이는 방식:** 읽은 세율 행이 근거 문서 `TARIFF:KOR:330499`가 되어 답변이 이 ID를 인용하고, 화면은 표를 그대로 보여 줘요. 답변 본문에는 세율 숫자를 쓰지 않아요.

### 6.2 대표 질문 2: 관계 질문 (연번 563과 같은 번호로 결정된 다른 사례)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 관세청 품목분류 고시가 있나요?" (E1-G-02) |
| 조회 목적 | 연번 563이 결정된 HS6와 **같은 HS6로 결정된 다른 사례**를 찾아요(관계 탐색) |
| 실행 쿼리 | R-5 벡터 검색, R-6 `select_decision_ids_by_entry`(`$entries = [563]`), R-7·R-8 연번 563 자체의 원문, R-9 `same_hs6`(`$entries = [563]`, `$limit = 10`), R-10·R-11 경로 결정의 원문 |
| 조회 대상 | `TCA_DECISION`·`TCA_DECISION_ITEM`·`TCA_HS6` |

**답변 근거로 쓰이는 방식:** 경로로 찾은 결정의 원문을 `select_decisions`로 다시 읽어 `CASE:` 근거 문서가 되고, 경로 텍스트와 관계 설명("연번 577 도 연번 563 와 같은 HS 700719 로 결정됐다")이 근거로 함께 전달돼요. 답변은 `CASE:563`, `577`, `564`, `578`, `418`, `579`를 인용했어요.

같은 관계는 Oracle 자기 조인 SQL로도 같은 5건이 나왔어요([실측 12-19], [simple 상세설계 6.2절](../simple/simple_데이터_조회_상세설계.md#62-대표-질문-2-관계-질문-연번-563과-같은-번호로-결정된-다른-사례)). GraphRAG의 이점은 관계가 더 길거나 가변인 경로(`hs_hierarchy`의 `*0..6`)나 후보·확정 구분을 경로 단위로 다루는 데서 나오며, 이 비교는 같은 조건으로 측정하지 않았어요(미검증).

### 6.3 대표 질문 3: 사례 검색과 분류 (마이크 달린 블루투스 이어폰)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "마이크가 달린 블루투스 이어폰을 한국으로 수입하려고 합니다. 2026년 12월 18일 기준으로 어떤 품목으로 분류되고 관세율은 얼마인가요?" [기록 12-18] |
| 조회 목적 | 같은 물품의 **분류 근거 사례**(관세청 품목분류 고시·해석 규정)를 검색하고 관세율을 조회해요 |
| 실행 쿼리 | R-5 `select_chunks_by_vector`(`$candidate_count = 1000`, `$limit_count = 20`), R-7·R-8 결정 조회, R-12 관세율. 관계 탐색은 계획에 들어가지 않았어요(질문에 관계 표현이 없음, `graph: null`) |
| 조회 대상 | `TCA_CHUNK` → `TCA_DOC`·`TCA_LOC` → `TCA_DECISION`·`TCA_DECISION_ITEM`, 관세율 묶음 |

**규정 단계의 후보 풀 (2026-12-21 `e900485`, 기본 켬).** 이 질문처럼 HS 번호 없이 분류·관세를 물으면 지금은 관계 탐색 뒤에 `rule_agent`가 돌아요. 후보 풀은 ① 근거 관세청 품목분류 고시(관계 탐색으로 새로 찾은 결정 포함)의 `DECIDED` HS6 + ② 고른 4자리 호 아래의 6자리 전부(`select_hs_headings` 행)이고, 품명 BM25는 호를 하나도 못 골랐을 때만 써요. 후보에는 근거 등급(사례 번호 B, 규정·품명으로만 고른 번호 C, 사실 부족 보류)이 붙고 `data_agent`는 후보를 다시 고르지 않아요. 새 Cypher는 없어요. 위 [기록 12-18]은 규정 단계 전의 실행이에요.

Oracle [기록 12-11]에서도 연번 592·480·406·405가 상위 근거였어요. 실행 시점·코드·수입국이 달라 순위의 우열은 비교하지 않아요. 이 질문에서는 관계 탐색이 없어 두 방식의 조회가 사실상 같은 구조(벡터·BM25·RRF + 정형 조회)이고, 차이는 SQL과 Cypher로 읽는 저장소뿐이에요.

## 7. 현재 구현의 한계

- 같은 고시 번호로 묶이는 결정처럼 **관계로 만들지 않은 연결은 따라가지 못하아요**(`reclassification` 사례). `TCA_CITES_RULE`은 29건뿐이라 규정 탐색이 시작 결정의 인용에서 출발하면 결과가 적어요.
- 같은 종전공문 인용은 확정 이력이 아닌 **후보**이며 답변이 확정처럼 쓰지 않도록 제한해요.
- 한국 외 관세율은 지원하지 않아요. 미국·대만은 이용 정책으로, 영국은 자료 미확보로 조회하지 않아요.
- Neo4j Aura 원격 왕복 지연이 응답 시간의 큰 부분이에요(최소 왕복 약 0.31초). 날짜·조건 판정이 Python에 있어 세율 조건으로 전체 품목을 찾거나 집계하는 질의에는 맞지 않아요(Oracle 보조 조회는 **미구현**).
- 관계 탐색 4종은 각각 별도 호출이며, 질문 하나에 `select_usage_policy`를 3회 읽어요(1.2절). 기준 모델이라 바꾸지 않아요.

## 8. 근거 표기와 미확인

### 8.1 근거 표기

| 표기 | 뜻 |
|---|---|
| **[소스]** | 현재 `.cypher`·`.py` 소스에서 확인 |
| **[기록 12-18]** | 2026-12-18 `simple_project_graph` 유료 검증 원시 결과(질문 10개, 커밋 `abd8b50` + 당시 미커밋 작업본). 관계 탐색 Cypher 4종·관세율 Cypher는 `simple_graph`와 같은 문장이에요. 경로·세율 표가 남아 있어요 |
| **[실측 12-19]** | 2026-12-19에 읽기 전용(`READ` 접근 모드 `execute_read`)으로 직접 실행한 결과. 시간은 한 번 실행한 왕복 시간이에요 |
| **[기록 12-11]** | 2026-12-11 Oracle 최종 질문 실행 검증. RRF 산술 예(5.3절)에만 인용해요 |
| **[계산]** | 기록된 순위·값으로 이 문서가 산술한 결과 |
| **예시** | 실행 기록이 아닌 설명용 값 |
| **미확인** | 소스로는 정해지나 실행 기록이 없어 확인하지 않은 내용 |

### 8.2 근거 구분과 미확인

| 항목 | 상태 |
|---|---|
| Cypher 문장과 파라미터 이름 | 소스에서 확인했어요 |
| Neo4j 경로·세율 표 | [기록 12-18](`simple_project_graph`, 같은 Cypher)과 [실측 12-19]의 일치 부분만 확정으로 써요 |
| Neo4j Cypher 실행 로그(`cypher.log`) | 2026-12-17 로그에는 질의 기록이 0건이에요. 기존 `replay.cypher` 기록 파일도 남아 있지 않아요. 실측 12-19의 파라미터는 종합 안내 5절에 직접 기록했어요 |
| `simple_graph`의 요청당 Cypher 수 | 소스 분석 결과이며 실행 기록으로 확인하지 않았어요(**미확인**) |
| Cypher `PROFILE` | 확인하지 않음 |
| 같은 질문·같은 날의 Oracle·Neo4j 질문 전체 비교(LLM 포함) | **미실시** |

## 9. 관련 문서

[종합 안내](../데이터_조회_상세설계.md) · [simple 상세설계](../simple/simple_데이터_조회_상세설계.md) · [simple_project 상세설계](../simple_project/simple_project_데이터_조회_상세설계.md) · [simple_project_graph 상세설계](../simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) · [README](../../README.md) · [프로젝트 개발 가이드](../../01_프로젝트/프로젝트_개발_가이드.md) · [Neo4j GraphRAG 설계](../Neo4j_GraphRAG_설계.md) · [시스템 아키텍처](../시스템_아키텍처.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [품목분류 개발범위](../../01_프로젝트/품목분류_개발범위.md) · [평가 검증결과](../../05_평가/평가_검증결과.md)
