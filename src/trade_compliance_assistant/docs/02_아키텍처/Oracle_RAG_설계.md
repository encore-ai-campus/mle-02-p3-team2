# Oracle RDB 기반 RAG 설계

Oracle 관계형 DB(RDB)를 쓰는 두 패키지 `simple`(기본)과 `simple_project`(실전)의 검색·정형 조회 방식을 설명해요. 기준은 `3a8215ab` 소스예요.

> **최종 갱신 2026-12-26.** 후보 트리 상담의 조회(5.1절)와 대표 실행 예시(6절)를 현재 소스에 맞췄어요. Neo4j를 쓰는 GraphRAG는 [GraphRAG 설계](Neo4j_GraphRAG_설계.md)에 있어요.

> **실전형 `simple_project`의 최종 조회 방식 (2026-12-20).** 아래 검색 구조(벡터 + BM25 + RRF)는 두 패키지에 공통이지만, `simple_project`는 벡터 거리·RRF·상위 후보·근거 결정 고르기·결정 원문을 묶음 SQL `select_search_bundle` 한 번으로, 정책과 관세율 원천을 `select_plan_bundle` 한 번으로 읽어요. 비교 질문과 넓힌 재검색은 1차 통합 SQL `select_fused_chunks`·`select_decisions`를 써요. 쿼리별 실행 순서·반환 구조·실제 결과와 실측 성능은 [simple_project 데이터 조회 상세설계](simple_project/simple_project_데이터_조회_상세설계.md)에 있어요. BM25(Kiwi)와 정책 판정은 두 패키지 모두 Python이에요.

문서 목차: [README](../README.md) · [아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [평가](../05_평가/평가_검증결과.md)

**범례** (모든 문서의 색상 의미는 같아요): 보라 Controller·Workflow·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·GraphRAG·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스 / 회색 외부 서비스·관측·도구. 실선은 호출·데이터 흐름, 점선은 조건부·선택·미구현, 마름모는 분기, 원통은 DB, 둥근 양끝은 START/END예요.

```mermaid
flowchart LR
    L1["Controller·Workflow·화면"]:::ctrl ~~~ L2["Supervisor·Planner"]:::sup ~~~ L3["업무 Agent"]:::agent
    L4["검색 기술·GraphRAG·Repository"]:::search ~~~ L5["Guardrails·Verification"]:::guard
    L6[("데이터베이스")]:::db ~~~ L7["외부 서비스·관측·도구"]:::ext
    L1 ~~~ L4 ~~~ L6
    L2 ~~~ L5 ~~~ L7
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```


기존 자료와의 관계: Oracle 테이블 정의는 [Oracle_테이블_정의서.md](../03_데이터베이스/Oracle_테이블_정의서.md), 논리 ERD는 [Oracle_ERD_물리구조.md](../03_데이터베이스/Oracle_ERD_물리구조.md), 적재·실행 방법은 [Oracle_RAG_가이드.md](../04_실행가이드/Oracle_RAG_가이드.md), 기본판 기능 요약은 [Simple_기준모델.md](../05_평가/Simple_기준모델.md)에 있어요. 이 문서는 그 내용을 복제하지 않고 **검색 방식이 코드의 어디서 어떻게 쓰이는지**를 정리해요.

## 1. 목적과 용어

- **RAG(Retrieval-Augmented Generation, 검색 증강 생성):** 질문에 답하기 전에 공식 자료에서 근거를 먼저 찾고, 그 근거만으로 답을 쓰게 하는 방식이에요. 이 프로젝트의 근거는 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건), 관세율표 해석 규정(통칙·주), HS 품명, 관세율이에요.
- **임베딩(embedding):** 문장을 의미가 비슷하면 가까워지는 숫자 벡터(여기서는 1536개 숫자)로 바꾼 것이에요. 모델은 `text-embedding-3-small`이에요(`config.py`의 `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION`).
- **벡터 검색(vector search):** 질문 임베딩과 가장 가까운 청크(문서 조각)를 찾아요. 거리는 **코사인 거리**(두 벡터의 방향 차이, 작을수록 비슷함)이며 Oracle의 `VECTOR_DISTANCE(..., COSINE)`로 계산해요.
- **키워드 검색과 BM25:** 질문에 나온 단어가 청크에 얼마나 중요하게 들어 있는지를 단어 빈도와 문서 길이로 점수 매기는 방식이에요. 한국어 형태소 분석기 Kiwi로 명사·동사 등을 뽑고 `rank_bm25`의 `BM25Okapi`로 계산해요.
- **RRF(Reciprocal Rank Fusion, 순위 역수 합산):** 여러 검색 결과의 순위를 점수 대신 `1 / (RRF_C + 순위)`로 바꿔 합산해 하나의 순위로 만들어요. 여기서 `RRF_C = 60`이에요. 벡터와 키워드의 점수 척도가 달라도 섞을 수 있어요.
- **SQL JOIN과 정형 조회:** 순위·추정 없이 키(HS 6자리, 관세 영역, 결정 번호)와 기준일 조건으로 테이블을 이어 붙여 정확히 읽는 방식이에요. 관세율은 이 방식으로만 가져와요.

### 1.1 도입한 이유

- 관세·품목분류 답변은 공식 근거가 없으면 쓸 수 없어요. LLM이 기억으로 답하면 번호·세율이 틀려도 알아채기 어려우므로, 공식 자료 청크를 먼저 찾아 근거로 주는 RAG를 기본 구조로 삼았어요.
- 벡터 검색은 표현이 달라도 뜻이 비슷한 관세청 품목분류 고시를 찾고, BM25는 `HS 3304`나 "립스틱" 같은 정확한 단어를 놓치지 않아요. 한쪽만 쓰면 놓치는 근거를 다른 쪽이 보완하므로 둘을 RRF로 합쳐요.
- 번호·기준일·관세 영역이 정해진 값(세율, 결정 원문)은 검색 순위로 찾지 않고 SQL JOIN으로 정확히 읽어요. 순위 기반 검색과 정확 조회를 나눈 것이 이 설계의 핵심이에요.

## 2. 검색 방식별 사용 현황

| 방식 | 실제 구현 | `simple` | `simple_project` | 소스 |
|---|---|---|---|---|
| 벡터 검색 | `TradeRepository.search_chunks_by_vector` → SQL `select_chunks_by_vector`(`VECTOR_DISTANCE` 코사인, 상위 `SEARCH_TOP_K = 20`) | 사용 | 같은 거리 계산을 묶음 B `select_search_bundle`(비교·재검색은 `select_fused_chunks`) 안에서 해요. `select_chunks_by_vector`는 비교용 | [SQL](../../simple_project/repository/trade_repository.sql) |
| 키워드·BM25 | `Corpus.search_chunks`(Kiwi + `BM25Okapi`, 메모리에서 계산, 상위 20) | 사용 | 사용 | [search](../../simple_project/service/trade_search_service.py) |
| RRF | `rrf_fusion`(청크 순위 결합, 결과 `FUSED_TOP_K = 12`) | 사용 | 한 검색문의 RRF는 SQL(묶음 B·`select_fused_chunks`의 `RRF_RANKING`)이 계산. 검색문이 여러 개이면 `merge_hits`가 검색문별 결과를 다시 RRF로 합침 | 위와 같음 |
| 품명 검색 | `Corpus.search_headings`(HS 품명 BM25, 구성품당 상위 `HS_NAME_TOP_K = 8`) | 사용 | 사용 | 위와 같음 |
| 사례 번호 직접 조회 | `decision_ids_by_entry`(질문에 적힌 고시 연번 → SQL `select_decision_ids_by_entry`) | 사용 | 묶음 B의 `CASE_PICK`이 질문 연번의 결정을 먼저 골라요(비교·재검색은 `select_decision_ids_by_entry`) | [repository](../../simple_project/repository/trade_repository.py) |
| 해석 규정 따라가기 | `rule_documents`·`find_rule`: 질문·상위 2개 사례가 인용한 통칙·주를 정규식(`cited_rules`)으로 찾아 청크를 직접 가져옴 | 사용 | 사용(`rule_first`이면 질문이 지정한 규정을 앞에 배치) | search |
| 결정 원문·품목 조회 | `decision_documents` → SQL `select_decisions`·`select_decision_items`(JOIN) | 사용 | 묶음 B 안에서 원문과 번호 항목(`ITEMS_JSON`)을 함께 읽어요(비교·재검색은 번호 항목을 합친 `select_decisions` 1회) | repository |
| 관세율 정형 조회 | `rates_for` → SQL `select_rates`(JOIN, 기준일·유효기간·정책 조건) | 사용 | 사용. 관세율 원천은 묶음 A가 읽은 값 | repository, SQL |
| HS 6자리 후보 선택 | `hs_candidates`: 후보를 SQL·BM25로 모은 뒤 **LLM이 후보 안에서만** 선택(`HsSelection`) | 사용 | 사용(비교 질문이면 대상별 참고 사례 연번도 받음) | search |
| LLM 재순위화(re-ranking) | 없음. 2026-12-11 커밋 `e312b98`에서 제거했어요. `reranking_skipped` 필드는 결과 모델에 남은 흔적이에요 | 없음 | 없음 | — |
| 고급 RAG(Query Rewriting, Query Decomposition, HyDE, Corrective RAG) | `advanced_search_service.py` 코드는 있으나 어떤 Workflow·Controller에도 연결되지 않음. `technique` 인자를 주면 `NotImplementedError` | **미연결** | **미연결** | [advanced](../../simple_project/service/advanced_search_service.py) |
| 후보 트리 계층 조회 | `code_tree` → SQL `select_code_tree`(`CONNECT BY NOCYCLE`) | 사용 | 사용 | repository |
| 세트·비교 물품의 번호 조회, 10자리 표시 | `heading_sixes`·`national_codes` → SQL `select_heading_sixes`·`select_national_codes` | 사용 | 사용 | repository |
| 품목 이름 확인 · 수입 요건 · 표준품명 | `select_item_names`, `select_customs_confirm_checks`·`select_customs_confirm_items`, `select_standard_items` | 사용 | 사용 | repository |
| 그래프 관계 탐색 | 없음 | 없음 | 없음 | — |

두 Neo4j 패키지(`simple_graph`, `simple_project_graph`)도 같은 검색 코드(`Corpus`, `rrf_fusion`)를 별도 파일로 복사해 쓰며, 다른 점은 벡터 검색과 정형 조회를 Oracle SQL 대신 Neo4j 벡터 인덱스와 Cypher로 한다는 것뿐이에요([GraphRAG 설계 3절](Neo4j_GraphRAG_설계.md#3-검색-neo4j-벡터--python-bm25--rrf)).

## 3. 검색 처리 흐름 (`find_evidence`)

`TradeSearchService.find_evidence`가 Retrieval Agent의 실제 일이에요. 아래는 `simple_project`의 흐름이며 `simple`은 검색문이 하나라 `merge_hits` 단계가 없어요.

```mermaid
flowchart TD
    Q["analysis · plan.queries<br/>Planner가 만든 검색문"]
    subgraph sg1["벡터 의미 검색 (코사인 거리)"]
        EM["TradeSearchService.embed<br/>질문 임베딩 1536차원"]
        VC["search_chunks_by_vector<br/>Oracle VECTOR_DISTANCE 코사인 거리 상위 20"]
    end
    subgraph sg0["키워드 검색 (BM25)"]
        KW["Corpus.search_chunks<br/>BM25 키워드·단어 검색 상위 20"]
    end
    subgraph sg2["순위 결합 (RRF, 하이브리드)"]
        RR["rrf_fusion<br/>RRF 순위 결합 상위 12"]
        MG["merge_hits<br/>검색문별 결과를 다시 RRF로 합침"]
    end
    subgraph sg3["정확 조회 (SQL JOIN)"]
        CS["case_documents<br/>질문 연번 + 검색 결과 결정 ID"]
        RU["rule_documents<br/>검색 결과 + 인용된 통칙·주"]
    end
    DB[("Oracle<br/>TCA_DOC_SEM_CHUNK 등")]
    EV["evidence<br/>CASE:… 관세청 품목분류 고시 · RULE:… 해석 규정"]

    Q --> EM
    EM --> VC
    Q --> KW
    VC --> RR
    KW --> RR
    RR --> MG
    MG --> CS
    MG --> RU
    VC -.->|"VECTOR_DISTANCE"| DB
    CS -->|"decision_documents (JOIN)"| DB
    CS --> EV
    RU --> EV
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class Q sup
    class EM,VC,KW,RR,MG,CS,RU,EV search
    class DB db
```

- 벡터 검색은 Oracle 안에서, BM25는 파이썬 메모리(`Corpus`)에서 실행돼요. 같은 요청에서 두 검색은 병렬로 시작해요(`ThreadPoolExecutor`).
- `Corpus`는 `select_chunks`로 읽은 청크 전체와 HS 품명 목록으로 BM25 색인을 만들고, 정책·날짜가 바뀌면 다시 만들어요. 첫 요청의 준비 시간을 줄이려고 `warm_up()`이 화면 시작 때 미리 만들어요.
- 관세청 품목분류 고시(`CLASSIFICATION_DECISION`)와 해석 규정(`CLASSIFICATION_RULE`)은 문서 종류별로 따로 검색해요. 결과 상한은 사례 `MAX_CASES = 5`, 규정 `MAX_RULES = 3`이에요.
- 재검색 복구(`wider=True`)에서는 결합 후 상위 수를 두 배(24)로 넓혀요.
- **데이터 사용 정책 필터:** 모든 검색 SQL은 `DataUsagePolicy`가 허용한 원천 파일 ID(`ARTIFACT_IDS_JSON`)만 대상으로 하며 **거리 계산·정렬 전에** 걸러요. 정책이 허용하지 않는 자료는 검색 후보에 오르지 않아요.

## 4. 정형 조회와 SQL JOIN

관세율·결정 원문 같은 정확한 값은 검색 순위에 의존하지 않고 키로 이어서 읽어요. 아래는 SQL의 JOIN에서 확인한 **논리 관계**이며 물리 FK는 없어요(DB 표준, [Oracle_논리관계_정의서.md](../03_데이터베이스/Oracle_논리관계_정의서.md)).

```mermaid
erDiagram
    TCA_DATA_SOURCE ||--o{ TCA_CLSF_DCSN : "출처"
    TCA_CLSF_DCSN ||--o{ TCA_CLSF_DCSN_EVD : "결정 근거 위치"
    TCA_CLSF_DCSN ||--o{ TCA_CLSF_DCSN_ITEM : "결정 품목·HS 번호"
    TCA_CLSF_DCSN_EVD }o--|| TCA_DOC_LOC : "DOC_ID + LOC_NO"
    TCA_DOC ||--o{ TCA_DOC_LOC : "문서 위치"
    TCA_DOC ||--o{ TCA_DOC_SEM_CHUNK : "의미 청크와 임베딩"
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class TCA_DATA_SOURCE,TCA_CLSF_DCSN,TCA_CLSF_DCSN_EVD,TCA_CLSF_DCSN_ITEM,TCA_DOC_LOC,TCA_DOC,TCA_DOC_SEM_CHUNK db
```

위 그림은 `select_decisions`(결정 원문)와 `select_chunks`·`select_chunks_by_vector`(청크)의 JOIN 관계예요. 관세율 조회(`select_rates`)의 JOIN 관계는 다음과 같아요.

```mermaid
erDiagram
    TCA_TARIFF_ENTRY }o--|| TCA_TERRITORY : "수입 관세 영역"
    TCA_TARIFF_ENTRY }o--|| TCA_SOURCE_ARTIFACT : "원천 파일"
    TCA_SOURCE_ARTIFACT }o--|| TCA_DATA_SOURCE : "제공 출처"
    TCA_TARIFF_ENTRY ||--o{ TCA_TARIFF_COMPONENT : "세율 구성 요소"
    TCA_TARIFF_ENTRY }o--o| TCA_HS_CD : "HS 품명(영역·판본·코드)"
    TCA_HS_CD ||--o{ TCA_HS_CD_EVD : "품명 근거 원천(정책 확인)"
    TCA_TARIFF_ENTRY }o--o| TCA_CMN_CD : "세율 구분 이름(공통코드)"
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class TCA_TARIFF_ENTRY,TCA_TERRITORY,TCA_SOURCE_ARTIFACT,TCA_DATA_SOURCE,TCA_TARIFF_COMPONENT,TCA_HS_CD,TCA_HS_CD_EVD,TCA_CMN_CD db
```

- 조건: 관세 영역 목록 × HS 6자리 목록 × 허용 원천 파일 × **평가 기준일**(`AS_OF_DATE`)이에요. 유효 시작일이 기준일 이후거나 종료일이 기준일 이전이면 제외하고(`99991231`은 종료일 미확정), 시작일이 없는 세율은 `START_UNKNOWN`으로 표시해 현재 유효하다고 단정하지 않아요. 오늘 이전 기준일은 시작일이 확인된 세율만 써요(`CONFIRMED_ONLY`).
- 협정 세율은 원산지가 한국이거나 원산지 구분이 없는 행만 가져와요. 그 가운데 FTA 협정세율은 한미 FTA(부호 `FUS`)만 남겨요(`SHOWN_FTA_PREFIXES`). 다른 FTA 행은 DB에 그대로 있고 화면과 답변에 쓰지 않아요.
- 읽은 행은 `tariff_document`가 세번(국가 세번 표기)별 `TARIFF:KOR:330499` 형식의 근거 문서로 묶어요.

## 5. 검색 결과와 공식 근거·정형 관세율의 연결

```mermaid
flowchart TD
    EV["evidence<br/>관세청 품목분류 고시 · 해석 규정"]
    DEC["결정의 decided_hs6<br/>사례가 결정한 HS 번호"]
    NM["Corpus.search_headings<br/>구성품 품명 BM25"]
    PO["후보 풀<br/>사례 번호 + 품명 검색 번호"]
    LLM["hs_candidates (LLM)<br/>후보 풀 안에서만 HS 6자리 선택"]
    HC["hs_candidates<br/>구성품별 HS 6자리 후보"]
    CODE["질문에 적힌 HS 코드<br/>analysis.hs_codes"]
    TF["TradeSearchService.tariffs<br/>영역·HS6·기준일·정책 확인"]
    RT["TradeRepository.rates_for<br/>SQL select_rates"]
    TD["TARIFF 문서<br/>TARIFF:KOR:330499 · 세율 표"]
    ANS["Answer · Verification<br/>인용 ID·세율·번호 코드 검사"]

    EV --> DEC
    DEC --> PO
    NM --> PO
    PO --> LLM
    LLM --> HC
    HC --> TF
    CODE --> TF
    TF --> RT
    RT --> TD
    EV --> ANS
    TD --> ANS
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    class CODE sup
    class LLM,ANS agent
    class EV,DEC,NM,PO,HC,TF,RT,TD search
```

1. 질문에 HS 코드가 있으면 그 코드로 곧바로 `tariffs`를 호출해요(검색·후보 선택 생략 가능, 질문이 한국 수입 관세율의 HS/HSK 코드 직접 질의면 분석 LLM도 생략).
2. 코드가 없고 물품만 있으면 검색한 관세청 품목분류 고시의 결정 번호와 품명 BM25 결과로 후보 풀을 만든 뒤, LLM이 **풀 안에서만** HS 6자리를 골라요(풀 밖 코드는 버려요). 선택은 최대 8개, 관세율 조회는 HS 6자리 최대 4개(`MAX_HS_CODES`)·관세 영역 최대 3개(`MAX_COUNTRIES`)예요.
3. 관세 영역은 데이터 사용 정책으로 제한해요. 사용하지 않는 영역은 조회하지 않고 사유(`restrictions`)를 안내하며, 조회 결과가 없으면 `gaps`에 이유를 남겨요.
4. 관세율 **수치는 SQL이 가져온 표에서만** 나와요. 답변 본문에 세율 숫자를 쓰지 않는 것이 규칙이며(`TradeVerificationService`의 `CLAIM_PROMPT`와 `check_answer`가 확인), 화면은 조회한 표를 그대로 보여 줘요.
5. 근거 문서의 ID(`CASE:`, `RULE:`, `TARIFF:`)를 답변이 인용하고, 인용 ID·HS 번호·날짜가 근거에 있는지 코드가 검사해요([Guardrails 설계 4절](Guardrails_Verification_설계.md#4-verification-답변과-근거-대조)).

### 5.1 후보 트리와의 연결 (HS 번호 없이 물품 하나를 물을 때)

위 그림의 `hs_candidates (LLM)` 단계는 세트·결합·비교 물품의 경로예요. 물품 하나는 `rule_agent`가 후보 트리를 만들고 **사용자가 번호를 골라요.**

```mermaid
flowchart TD
    EV["evidence<br/>고시 · 해석 규정"] --> RU["rule_agent<br/>류 → 주 → 호 좁히기"]
    RU -->|"select_code_tree"| S6["호 아래 계층 전체<br/>PARENT_HS_CD"]
    S6 --> TR["화면: 후보 트리"]
    TR -->|"이 번호로 정리하기"| RV["rule_agent<br/>고른 번호 검토"]
    RV --> RES["검토 결과 · 요약"]
    RES -->|"관세율 (select_rates)<br/>수입 요건 · 표준품명"| DT["상세 정보 · 공식 서식"]
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    class RU,RV agent
    class EV,S6 search
    class TR,RES,DT ctrl
```

## 6. 대표 질문과 실행 예시

**질문: "립스틱을 한국으로 수입하려는데 어떤 HS 코드로 분류되나요? 관세율도 알려 주세요."** (`simple_project`). 소스 규칙에서 도출한 예시 흐름이며 실제 실행 기록이 아니에요. Agent의 호출·복귀는 [Multi-Agent 설계](Multi-Agent_설계.md)가 정본이고, 여기서는 검색과 정형 조회의 연결만 봐요.

```mermaid
sequenceDiagram
    box rgba(212,167,44,0.20) Supervisor·Planner
    participant SU as supervisor (decide)
    participant PL as TradePlannerService
    end
    box rgba(74,165,106,0.20) 검색 기술
    participant RE as TradeSearchService.find_evidence
    participant DA as rule_agent · data_agent
    end
    box rgba(123,131,145,0.20) 외부·사용자
    participant OA as OpenAI
    end
    box rgba(63,81,168,0.20) 데이터베이스
    participant OR as Oracle (TradeRepository)
    end
    SU->>PL: 질문 분석·계획
    PL->>OA: 질문 분석 (품목·국가·기준일)
    PL-->>SU: analysis, plan (search, hs_selection, tariff)
    SU->>RE: 사례·규정 근거 필요
    RE->>OA: 검색문 임베딩
    RE->>OR: 벡터 검색 (VECTOR_DISTANCE 코사인, 정책 허용 원천만)
    RE->>RE: BM25 (메모리) 후 RRF 결합
    RE->>OR: 관세청 품목분류 고시·규정 원문 JOIN 조회
    RE-->>SU: evidence (CASE, RULE)
    SU->>DA: rule_agent: 류·호 좁히기 (LLM)
    DA->>OR: 호 아래 6자리·10자리 조회
    DA-->>SU: 후보 트리
    Note over SU: 첫 차례는 트리를 보여 주고 끝 (관세율 조회·답변 생성 없음)
    Note over SU: 번호를 골라 보내면 검색 결과를 재사용하고, 검토 뒤 data_agent 가 관세율 JOIN 조회
```

- 선택 조건: 질문에 연번이 있으면 해당 결정을 직접 읽고, 규칙으로 분석되는 코드+관세율 질문은 검색을 생략해요(`plan.search`가 비어 있음).
- 같은 질문을 Neo4j 패키지에서 처리하는 흐름은 [GraphRAG 설계 10절](Neo4j_GraphRAG_설계.md#10-대표-질문과-실행-예시)에 있어요.

실제 질문·답변·근거·SQL 결과는 기존 문서를 참고해요. 새로 복제하지 않아요.

- 평가용 질문 40개와 예상 탐색 경로: [평가_질문세트.md](../05_평가/평가_질문세트.md)
- 발표용 대표 질문: [발표_대표질문.md](../05_평가/발표_대표질문.md), 답변 전문: [발표_대표답변_검증.md](../05_평가/발표_대표답변_검증.md)
- 최종 질문 5개의 근거와 관세율 SQL 결과: [발표_최종질문_실행검증.md](../05_평가/발표_최종질문_실행검증.md)
- 청크별 벡터·키워드·최종 순위는 Streamlit 화면의 검색 순위 표(결과의 `chunk_hits`)에서 확인해요.

## 7. 제한

- BM25는 형태소 분석 결과에 의존해요. 형태소 분석 개선은 보류 상태예요.
- 벡터 검색은 정책으로 허용된 원천에 대해서만 이루어지며, 청크가 없는 자료(예: 정책상 사용하지 않는 원천)는 검색되지 않아요.
- 현재 관세율은 한국만 지원해요. 외국 관세율 지원은 [데이터 사용 정책](../04_실행가이드/Oracle_RAG_가이드.md)과 [데이터_출처_수집방법.md](../01_프로젝트/데이터_출처_수집방법.md)를 따라요.
- `advanced_search_service.py`(고급 RAG 기법)는 연결하지 않았어요. 연결하려면 Workflow와 Controller의 `technique` 처리를 새로 설계해야 해요.
- RDB 구조를 더 깊이 활용하는 보완(예: 관계형 조인으로 근거 확장)은 향후 과제이며 현재 구현이 아니에요.

## 8. 장단점

| 장점 | 단점 |
|---|---|
| 관계형 구조에서 SQL JOIN으로 세율·결정 원문을 정확히 읽어요 | 결정 사이의 관계(재변경·같은 통칙)를 따라가는 기능이 없어요 |
| 벡터와 키워드를 합쳐 한쪽만 쓸 때의 누락을 줄여요 | BM25가 형태소 분석에 의존하고 개선은 보류 상태예요 |
| 데이터 사용 정책을 검색 SQL에서 먼저 적용해요 | 질의 실행에 Oracle과 Wallet이 필요해요 |
| 구현이 단순하고 기본판(`simple`)이 기준 모델이 돼요 | 현재 코드로 다시 측정한 품질·응답 시간 기록이 없어요([평가](../05_평가/평가_검증결과.md#5-미검증-항목과-측정하지-않은-것)) |

## 9. 관련 문서

[README](../README.md) · [아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [평가](../05_평가/평가_검증결과.md) · [Oracle_RAG_가이드](../04_실행가이드/Oracle_RAG_가이드.md) · [Simple_기준모델](../05_평가/Simple_기준모델.md) · [simple 데이터 조회 상세설계](simple/simple_데이터_조회_상세설계.md) · [simple_project 데이터 조회 상세설계](simple_project/simple_project_데이터_조회_상세설계.md)
