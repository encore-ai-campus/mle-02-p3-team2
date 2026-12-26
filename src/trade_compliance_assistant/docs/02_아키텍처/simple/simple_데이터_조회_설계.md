# simple 데이터 조회 설계 (Oracle 기본형 RAG)

`simple` 패키지의 데이터 조회를 **한눈에** 보는 문서예요. 호출 구조, 실행 순서 전체 표, 초기화와 캐시, 조회 흐름 그림, 사용하는 테이블·그래프 모형을 담았어요. 쿼리마다 언제·목적·입력 값·원문은 [simple 데이터 조회 상세설계](simple_데이터_조회_상세설계.md)에 있어요.

문서 목차: [쿼리 상세 (상세설계)](simple_데이터_조회_상세설계.md) · [종합 안내](../데이터_조회_상세설계.md) · [simple LangGraph 요약 흐름도](simple_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_LangGraph_상세흐름도.md) · [실제 값 실행 쿼리 파일](실행쿼리/) · [README](../../README.md) · [Oracle RAG 설계](../Oracle_RAG_설계.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [Oracle 테이블 정의서](../../03_데이터베이스/Oracle_테이블_정의서.md) · [평가 검증결과](../../05_평가/평가_검증결과.md)

## 목차

- [1. 한눈에 보기](#1-한눈에-보기)
- [2. 패키지 개요와 사용 테이블](#2-패키지-개요와-사용-테이블)
- 쿼리 상세 이후: [simple 데이터 조회 상세설계](simple_데이터_조회_상세설계.md)

## 1. 한눈에 보기

### 1.0 지금 상담에서 조회가 일어나는 때 (2026-12-26)

```mermaid
flowchart LR
    Q["질문"] --> P["planner<br/>검색 계획 · 품목 이름 확인"]
    P --> S["retrieval_agent<br/>근거 검색"]
    S --> R["rule_agent<br/>select_code_tree"]
    R --> T["후보 트리 표시<br/>펼치고 고를 때는 조회 없음"]
    T -->|"이 번호로 정리하기"| V["같은 그래프를 다시 실행<br/>앞 차례 검색 결과 재사용 · 고른 번호 검토"]
    V --> C["결과 정리<br/>수입 요건 · 10자리 세번 · 정책 재확인"]
    C --> D["상세 정보·서식<br/>주·결정·세율 · 표준품명"]
    D -->|"이어 묻기"| V
    P -.-> DB[("Oracle")]
    S -.-> DB
    R -.-> DB
    C -.-> DB
    D -.-> DB
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class P sup
    class S,R,V agent
    class Q,T,C,D ctrl
    class DB db
```

- 앞 차례의 근거 검색 결과는 물품·검색 계획·사용 정책이 같으면 다시 조회하지 않아요(`search_reuse`).
- 상세 정보·서식의 주·결정 원문은 별도 Repository 로 한 번 읽어 프로세스 캐시에 둬요(`load_reference`).
- 쿼리 원문과 호출 지점은 [상세설계](simple_데이터_조회_상세설계.md)에 있어요. 아래 1.1절부터의 호출 수·실측은 후보 트리 도입 전(2026-12-19~22) 기록이에요.

### 1.1 호출 구조

```mermaid
flowchart TD
    UI["streamlit_app.py · main.py<br/>answer_trade_question()"]:::ctrl
    CT["TradeController.run<br/>shared_resources() · 정책 재확인"]:::ctrl
    SV["supervisor.decide<br/>다음 Agent 선택 (규칙)"]:::sup
    PL["planner<br/>TradePlannerService.plan"]:::sup
    RA["retrieval_agent<br/>TradeSearchService.find_evidence"]:::agent
    RU["rule_agent<br/>후보 트리·분류 단계<br/>분류 계층 조회"]:::agent
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · code_check<br/>이어 묻기 때만 수입 요건 조회"]:::agent
    RP["TradeRepository<br/>select(name, 바인드)"]:::search
    DB[("Oracle<br/>TRADE_COMPLIANCE_ASSISTANT")]:::db
    UI --> CT
    CT -->|"초기화·요청별"| RP
    CT --> SV
    SV --> PL
    SV --> RA
    SV --> RU
    SV --> DA
    SV --> AN
    PL -->|"select_usage_policy · select_tariff_artifacts<br/>(조건) select_rates"| RP
    RA -->|"select_chunks_by_vector ×2<br/>select_decision_ids_by_entry · select_decisions · select_decision_items"| RP
    RU -->|"select_code_tree (후보 트리)<br/>select_heading_sixes · select_national_codes (세트·비교)"| RP
DA -->|"select_tariff_artifacts · select_rates"| RP
    RP --> DB
    classDef ctrl fill:#e4d7f5,stroke:#7e57c2,color:#2a1052
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 1.2 실행 순서 전체 표

[소스] 기준의 호출 순서예요. **구분**은 초기화(프로세스에서 한 번 또는 캐시가 무효일 때), 화면(Streamlit 화면을 그릴 때), 요청별(질문마다 항상), 조건부(질문 내용에 따라)로 나눴어요.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| I-1 | 초기화 | `select_schema_check` | 세션을 처음 열 때 | [3.1](simple_데이터_조회_상세설계.md#31-select_schema_check-업무-테이블-접근-확인) |
| I-2 | 초기화 | `select_territories` | 프로세스 첫 준비 | [3.2](simple_데이터_조회_상세설계.md#32-select_territories-관세-영역-이름) |
| I-3 | 초기화 | `select_sources` | 프로세스 첫 준비 | [3.3](simple_데이터_조회_상세설계.md#33-select_sources-출처-표시-정보) |
| I-4 | 초기화 | `select_usage_policy` | 프로세스 첫 준비 (첫 요청에서는 R-1과 같은 호출) | [3.4](simple_데이터_조회_상세설계.md#34-select_usage_policy-원천-파일별-사용-판정) |
| I-5 | 초기화 | `select_chunks` | 코퍼스 캐시가 없거나 키가 다를 때 | [3.5](simple_데이터_조회_상세설계.md#35-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-6 | 초기화 | `select_hs_headings` | I-5와 같음 | [3.6](simple_데이터_조회_상세설계.md#36-select_hs_headings-hs6-품명과-상위-호-품명) |
| S-1 | 화면 | `select_usage_policy` | Streamlit이 화면을 다시 그릴 때마다 (CLI 없음) | [3.4](simple_데이터_조회_상세설계.md#34-select_usage_policy-원천-파일별-사용-판정) |
| S-2 | 화면 | `select_tariff_artifacts` | S-1과 같음 | [3.7](simple_데이터_조회_상세설계.md#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일) |
| R-1 | 요청별 | `select_usage_policy` | 질문마다. 정책 서명·날짜가 바뀌었으면 I-5·I-6을 다시 실행 | [3.4](simple_데이터_조회_상세설계.md#34-select_usage_policy-원천-파일별-사용-판정) |
| R-2 | 요청별 | `select_usage_policy` | 질문마다 1회 (R-3이 먼저 실행되면 그 안에서) | [3.4](simple_데이터_조회_상세설계.md#34-select_usage_policy-원천-파일별-사용-판정) |
| R-3 | 조건부 | `select_tariff_artifacts` → `select_rates` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때 | [3.7](simple_데이터_조회_상세설계.md#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일), [3.12](simple_데이터_조회_상세설계.md#312-select_rates-관세율) |
| R-4 | 조건부 | `select_tariff_artifacts` | 분석 주제에 관세가 있고 수입국이 있을 때 | [3.7](simple_데이터_조회_상세설계.md#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일) |
| R-5 | 조건부 | `select_chunks_by_vector` ×2 | 계획 `plan.search`가 참일 때 (코퍼스는 캐시 확인만) | [3.8](simple_데이터_조회_상세설계.md#38-select_chunks_by_vector-코사인-벡터-검색) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | 질문에 고시 연번이 있을 때 | [3.9](simple_데이터_조회_상세설계.md#39-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | 결정 ID가 하나 이상일 때(연번 + 검색 청크의 결정, 최대 5) | [3.10](simple_데이터_조회_상세설계.md#310-select_decisions-결정-메타데이터와-원문) |
| R-8 | 조건부 | `select_decision_items` | R-7을 실행했을 때 항상 | [3.11](simple_데이터_조회_상세설계.md#311-select_decision_items-결정-품목hs-번호) |
| R-9 | 조건부 | `select_tariff_artifacts` → `select_rates` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때 | [3.7](simple_데이터_조회_상세설계.md#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일), [3.12](simple_데이터_조회_상세설계.md#312-select_rates-관세율) |
| R-10 | 요청별 | `select_usage_policy` | 질문마다 (처리 중 정책이 바뀌었는지 서명 비교) | [3.4](simple_데이터_조회_상세설계.md#34-select_usage_policy-원천-파일별-사용-판정) |

- **요청당 `select_usage_policy`는 3회**(R-1, R-2, R-10)다 [소스]. 같은 요청을 실행한 `simple`의 기록은 없어요(**미확인**). [로그 12-17]은 당시 `simple_project`의 Controller라 2회였어요.
- 규정 단계 `rule_agent` 는 **후보 트리를 만들 때 `select_code_tree` 를 한 번** 부르고, 세트·비교 물품의 단계 판단에서는 `select_heading_sixes`·`select_national_codes` 를 불러요. 호 이름과 부·류의 주 원문은 초기화 때 읽어 둔 품명 행·규정 청크를 써요. `TRADE_RULE_NAVIGATION=0` 이면 끔. 아래 1.4절의 순서·횟수 표는 이 조회들이 더해지기 전의 기준이에요.
- `answer_agent`·`code_check`는 DB를 조회하지 않아요. 출처 표시(`repository.source()`)와 영역 이름(`repository.territories`)은 I-2·I-3 캐시를 써요.
- 계획에 따라 거치는 Agent가 달라요. 관세율만 묻는 HS 번호 질문은 R-5~R-8이 없고, 분류만 묻는 질문은 R-4·R-9가 없어요.

### 1.3 초기화와 캐시

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Oracle 세션 | `TradeRepository._session` | `select_schema_check`(확인용) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | 프로세스 수명(무효화 없음) |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 프로세스 수명(무효화 없음) |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS["oracle"]` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만들어요 |
| 이용 정책 | `TradeSearchService._policy` | `select_usage_policy` | 요청 하나(서비스 객체 수명) |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_tariff_artifacts` + `select_rates` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

- 화면 앱은 시작할 때 `warm_up()`이 백그라운드 스레드에서 `shared_resources()`를 실행해 I-1~I-6을 미리 해요. CLI는 첫 질문의 `shared_resources()`에서 해요.
- `shared_resources()`는 `RESOURCE_LOCK` 안에서 실행되고 질문마다 호출돼요. 캐시가 있으면 I-2·I-3·I-5·I-6은 다시 실행되지 않지만, 코퍼스 키를 확인하려고 임시 서비스가 정책을 읽어 R-1이 생겨요.

### 1.4 조회 흐름 그림

```mermaid
flowchart LR
    subgraph sgS["Oracle SQL: 읽기 전용 SELECT"]
        Q0["select_usage_policy<br/>이용 판정·약관"]:::search
        Q1["select_chunks<br/>검색 대상 청크 887행"]:::search
        Q2["select_hs_headings<br/>HS6 품명 5,613행"]:::search
        Q3["select_chunks_by_vector<br/>VECTOR_DISTANCE 코사인"]:::search
        Q4["select_decisions · select_decision_items<br/>select_decision_ids_by_entry"]:::search
        Q5["select_rates<br/>관세율 JOIN"]:::search
    end
    subgraph sgP["Python 메모리: Oracle이 아님"]
        P0["DataUsagePolicy<br/>허용 원천 파일 ID 판정"]:::search
        P1["Corpus.search_chunks<br/>Kiwi + BM25Okapi"]:::search
        P2["Corpus.search_headings<br/>품명 BM25"]:::search
        P3["rrf_fusion<br/>RRF 순위 결합"]:::search
        P4["tariff_document<br/>세번 접두 필터·표 구성"]:::search
    end
    DB[("Oracle<br/>TCA_ 테이블")]:::db
    Q0 --> P0
    P0 -.->|"허용 원천 ID 바인드"| Q1
    P0 -.->|"허용 원천 ID 바인드"| Q3
    P0 -.->|"허용 원천 ID 바인드"| Q5
    Q1 --> P1
    Q2 --> P2
    Q3 --> P3
    P1 --> P3
    P3 -->|"결정 ID"| Q4
    Q5 --> P4
    Q0 --- DB
    Q1 --- DB
    Q3 --- DB
    Q4 --- DB
    Q5 --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

#### 그림 색상 범례

그림의 색상 의미는 프로젝트 문서 공통이에요([README 범례](../../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스(테이블) / 회색 외부 서비스·도구. 점선은 조건부·선택이에요.

## 2. 패키지 개요와 사용 테이블

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Oracle **분리 SQL** 기반 RAG(기준 모델) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../../simple/view/streamlit_app.py), CLI [`main.py`](../../../simple/main.py) → `answer_trade_question()` → `TradeController.run` |
| Agent 순서 | `supervisor` ⇄ `planner` → `retrieval_agent` → `rule_agent` → `data_agent` → `answer_agent` → `code_check` (질문에 따라 일부만 실행, 각 Agent는 요청당 많아야 1회. `rule_agent`는 HS 번호 없는 분류·관세 질문에서만) |
| DB 세션 | `TradeRepository` 하나를 프로세스가 공유해요(`create_resources()`의 `lru_cache`). Common `OracleDbSession`, `read_only=True`, `ADMIN` 거부, 접속 계정 확인 |
| 키워드 검색(BM25) | **Python 메모리**(`Corpus`, Kiwi + `BM25Okapi`). SQL은 색인 재료(`select_chunks`, `select_hs_headings`)만 읽어요 |
| 벡터 검색 | **Oracle SQL** `VECTOR_DISTANCE(..., COSINE)` (`select_chunks_by_vector`, 문서 종류마다 1회) |
| 순위 결합(RRF) | **Python 메모리**(`rrf_fusion`) |
| 결정 원문·품목 | SQL 2회(`select_decisions`, `select_decision_items`) |
| 관세율 | SQL `select_rates`(JOIN, 날짜·협정 조건은 `WHERE`). FTA는 조회 뒤 한미 FTA만 남김 |
| 결정 사이 관계 탐색 | **없음** |
| LLM 역할 | 질문 분석, 규정 단계(류 고르기, 주·호·갈림 질문), HS 후보 선택(후보 풀 안에서만), 답변 작성, 이어서 답할 때 입력창 말 나누기(입력이 있을 때만). **LLM은 SQL을 만들지 않고** 고정 문장에 값만 바인드해요 |

### 2.1 사용 테이블과 역할

조회 SQL 12개가 읽는 업무 테이블 17개와 데이터 사전 1개(`ALL_TABLES`)예요. 업무 테이블은 모두 스키마 `TRADE_COMPLIANCE_ASSISTANT` 소유이며 앱은 읽기 전용으로 접근해요. PK는 현행 스키마 기준이에요.

| 테이블 | 한글 역할 | PK | 이 조회에서 쓰는 주요 컬럼 |
|---|---|---|---|
| `TCA_DOC` | 문서(결정 고시 전문, 관세율표 해석 규정) | `DOC_ID` | `DOC_KIND`(`CLASSIFICATION_DECISION`·`CLASSIFICATION_RULE`), `DATA_SOURCE_ID`, `CANONICAL_URL`, `EXTRACTED_BODY`(CLOB) |
| `TCA_DOC_LOC` | 문서 안의 위치(연번·조문 단위) | `DOC_ID, LOC_NO` | `LOC_KIND`, `PARENT_LOC_NO`, `START_OFFSET`, `END_OFFSET`, `SOURCE_LOCATOR`, `SOURCE_ARTIFACT_ID` |
| `TCA_DOC_SEM_CHUNK` | **검색 단위 청크와 임베딩** | `DOC_ID, SEM_CHUNK_NO` | `FIRST_LOC_NO`, `LAST_LOC_NO`, `START_OFFSET`, `CHUNK_BODY`, `EMBEDDING`(VECTOR 1536, FLOAT32) |
| `TCA_CLSF_DCSN` | 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건) | `CLSF_DCSN_ID` | `NOTICE_ENTRY_NO`(고시 연번), `ITEM_NM`, `DCSN_REF_NO`, `PUBLISHED_ON`, `DCSN_STATUS_CD`, `SUCCESSOR_ENTRY_RAW`, `GOODS_DESC`, `DCSN_REASON`, `REVIEW_STATE` |
| `TCA_CLSF_DCSN_EVD` | 결정과 근거 위치의 연결 | `CLSF_DCSN_ID, EVD_NO` | `DOC_ID`, `LOC_NO`, `EVD_ROLE`(`DECISION_TEXT`) |
| `TCA_CLSF_DCSN_ITEM` | 결정 품목과 HS 번호 | `CLSF_DCSN_ID, ITEM_NO` | `CD_ROLE_CD`(`PREVIOUS`·`DECIDED`), `HS_CD_RAW`, `HS6_CD`, `CURRENT_MATCH_CD` |
| `TCA_DATA_SOURCE` | 데이터 제공 출처 | `DATA_SOURCE_ID` | `SOURCE_KEY`, `SOURCE_TITLE`, `PROVIDER_NM`, `SOURCE_URL` |
| `TCA_SOURCE_TERMS` | 출처의 이용 조건 이력 | `DATA_SOURCE_ID, TERMS_NO` | `SQL_ALLOWED`, `RAG_ALLOWED`, `EMBEDDING_ALLOWED`, `ATTRIBUTION_TEXT`, `DISPLAY_NOTICE` |
| `TCA_SOURCE_ARTIFACT` | 원천 파일 | `SOURCE_ARTIFACT_ID` | `DATA_SOURCE_ID`, `RELEASE_KEY`, `SOURCE_AS_OF`(원천 기준일), `FILE_NM` |
| `TCA_DATA_USAGE` | 원천 파일별 사용 판정 이력 | `SOURCE_ARTIFACT_ID, DATA_KIND_CD, USAGE_NO` | `LOAD_STATE_CD`, `DATA_USAGE_CD` |
| `TCA_TERRITORY` | 관세 영역(수입국) | `TERRITORY_KIND_CD, TERRITORY_ID` | `TERRITORY_CD`(예: `KOR`), `NM_KO`, `NM_EN` |
| `TCA_HS_EDITION` | HS 판본 | `TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID` | `SCHEME_CD`(`KOREAN_HSK`), `EDITION_LABEL`, `VALID_START_DATE`, `VALID_END_DATE` |
| `TCA_HS_CD` | HS·HSK 코드와 품명 | `TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD` | `NM_KO`, `NM_EN` |
| `TCA_HS_CD_EVD` | 코드·품명의 원천 파일 위치 | 위 4개 + `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `SOURCE_ARTIFACT_ID`(정책 확인용) |
| `TCA_TARIFF_ENTRY` | **관세율 한 줄**(국가 세번·세율 구분·협정) | `TARIFF_ENTRY_ID` | `IMPORT_CUSTOMS_TERRITORY_KIND_CD/ID`, `HS6_CD`, `NATIONAL_CD_RAW`, `RATE_KIND_CD`, `AGREEMENT_LABEL`, `ORIGIN_COUNTRY_CD`, `RATE_EXPRESSION`, `VALID_START_DATE`, `VALID_END_DATE` |
| `TCA_TARIFF_COMPONENT` | 세율의 구성 요소(종가·종량 등) | `TARIFF_ENTRY_ID, COMPONENT_NO` | `COMPONENT_KIND`, `RATE_PERCENT`, `UNIT_AMT`, `CURRENCY_CD`, `QTY_UNIT` |
| `TCA_CMN_CD` | 공통코드 이름(세율 구분·용도 부호) | `CMN_CD_GRP_ID, CMN_CD` | 그룹 `TARIFF_RATE_KIND`, `KR_USAGE_RATE`의 `CMN_CD_NM` |

- `TCA_DATA_USAGE`는 [현행 스키마](../../03_데이터베이스/Oracle_현행_스키마.md)의 업무 테이블 31개 표에 없어요. DDL(`139_proposed_data_usage_ddl.sql`)로 만든 사용 정책 이력 테이블이며 [로그 12-17]에서 32행을 읽었어요.
- 규모(2026-12-15 현행 스키마 기록): `TCA_DOC_SEM_CHUNK` 887행, `TCA_CLSF_DCSN` 685행, `TCA_TARIFF_ENTRY` 674,545행. 이후 외국 관세율 정리로 `TCA_TARIFF_ENTRY`는 [실측 12-19]에 425,049행이었어요(종합 안내 5절).
- 물리 FK는 **0개**이며 아래 그림의 컬럼 일치로 잇는 논리 관계예요([논리관계 정의서](../../03_데이터베이스/Oracle_논리관계_정의서.md)).

### 2.2 테이블 연결 조건

**문서·결정 조회(`select_chunks`, `select_chunks_by_vector`, `select_decisions`, `select_decision_items`)**

```mermaid
flowchart LR
    CH["TCA_DOC_SEM_CHUNK<br/>의미 청크·임베딩"]:::db
    DO["TCA_DOC<br/>문서"]:::db
    LO["TCA_DOC_LOC<br/>문서 위치"]:::db
    EV["TCA_CLSF_DCSN_EVD<br/>결정 근거 위치"]:::db
    DC["TCA_CLSF_DCSN<br/>품목분류 결정"]:::db
    IT["TCA_CLSF_DCSN_ITEM<br/>결정 품목·HS 번호"]:::db
    DS["TCA_DATA_SOURCE<br/>데이터 출처"]:::db
    CH -->|"DOC_ID"| DO
    CH -->|"DOC_ID + FIRST_LOC_NO / LAST_LOC_NO = LOC_NO"| LO
    CH -.->|"청크 START_OFFSET이 위치의 OFFSET 범위 안<br/>(최상위 연번·조문 위치)"| LO
    LO -.->|"DOC_ID + LOC_NO"| EV
    EV -->|"CLSF_DCSN_ID"| DC
    IT -->|"CLSF_DCSN_ID"| DC
    DC -->|"DATA_SOURCE_ID"| DS
    DO -->|"DATA_SOURCE_ID"| DS
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- `TCA_DOC_LOC`은 같은 SQL에서 세 번 쓰여요. 청크의 **첫 위치**(`FIRST_LOC_NO`), **끝 위치**(`LAST_LOC_NO`), 청크가 속한 **최상위 단위**(`LOC_KIND`가 `SECTION`·`ARTICLE`이고 `PARENT_LOC_NO`가 없으며 청크 `START_OFFSET`을 포함하는 위치)예요. 최상위 위치가 결정 연번 단위이면 `TCA_CLSF_DCSN_EVD`(`EVD_ROLE = 'DECISION_TEXT'`)로 결정 ID를 얻어요(점선).
- 허용 원천 필터는 `TCA_DOC_LOC.SOURCE_ARTIFACT_ID IN (...)` 한 곳이에요(5.1절).

**관세율 조회(`select_rates`)**

```mermaid
flowchart LR
    TE["TCA_TARIFF_ENTRY<br/>관세율 한 줄"]:::db
    TT["TCA_TERRITORY<br/>관세 영역"]:::db
    SA["TCA_SOURCE_ARTIFACT<br/>원천 파일"]:::db
    DS["TCA_DATA_SOURCE<br/>데이터 출처"]:::db
    TC["TCA_TARIFF_COMPONENT<br/>세율 구성 요소"]:::db
    HC["TCA_HS_CD<br/>HS 코드·품명"]:::db
    HE["TCA_HS_CD_EVD<br/>품명 원천 위치"]:::db
    CM["TCA_CMN_CD<br/>세율 구분·용도 이름"]:::db
    TE -->|"IMPORT_CUSTOMS_TERRITORY_KIND_CD + ID<br/>= TERRITORY_KIND_CD + ID"| TT
    TE -->|"SOURCE_ARTIFACT_ID"| SA
    SA -->|"DATA_SOURCE_ID"| DS
    TE -.->|"LEFT: TARIFF_ENTRY_ID"| TC
    TE -.->|"LEFT: TERRITORY_KIND_CD + TERRITORY_ID<br/>+ HS_EDITION_ID + HS_CD"| HC
    HC -.->|"EXISTS: 같은 4개 컬럼<br/>+ SOURCE_ARTIFACT_ID IN 허용 목록"| HE
    TE -.->|"LEFT: RATE_KIND_CD / USAGE_CD<br/>= CMN_CD (그룹 TARIFF_RATE_KIND / KR_USAGE_RATE)"| CM
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- 실선은 필수 JOIN, 점선은 `LEFT JOIN` 또는 `EXISTS`(없어도 세율 행은 나와요)예요.
- 품명 조회(`select_hs_headings`)는 `TCA_HS_CD_EVD`(허용 원천) → `TCA_HS_EDITION`(`SCHEME_CD = 'KOREAN_HSK'`, 기준일을 포함하는 판본 하나, 없으면 가장 최근 판본) → `TCA_HS_CD`(6자리)로 이어지고, 같은 테이블의 앞 4자리 코드(`SUBSTR(C.HS_CD, 1, 4)`)를 **상위 호 품명**으로 `LEFT JOIN`해요.

---

다음 문서: [simple 데이터 조회 상세설계 (쿼리 상세)](simple_데이터_조회_상세설계.md) · 같은 패키지의 [LangGraph 요약 흐름도](simple_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_LangGraph_상세흐름도.md)
