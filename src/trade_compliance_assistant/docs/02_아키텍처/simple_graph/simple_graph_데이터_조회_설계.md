# simple_graph 데이터 조회 설계 (Neo4j 기본형 GraphRAG)

`simple_graph` 패키지의 데이터 조회를 **한눈에** 보는 문서예요. 호출 구조, 실행 순서 전체 표, 초기화와 캐시, 조회 흐름 그림, 사용하는 테이블·그래프 모형을 담았어요. 쿼리마다 언제·목적·입력 값·원문은 [simple_graph 데이터 조회 상세설계](simple_graph_데이터_조회_상세설계.md)에 있어요.

문서 목차: [쿼리 상세 (상세설계)](simple_graph_데이터_조회_상세설계.md) · [종합 안내](../데이터_조회_상세설계.md) · [simple_graph LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_graph_LangGraph_상세흐름도.md) · [실제 값 실행 쿼리 파일](실행쿼리/) · [README](../../README.md) · [Neo4j GraphRAG 설계](../Neo4j_GraphRAG_설계.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [평가 검증결과](../../05_평가/평가_검증결과.md)

## 목차

- [1. 한눈에 보기](#1-한눈에-보기)
- [2. 패키지 개요와 그래프 모형](#2-패키지-개요와-그래프-모형)
- 쿼리 상세 이후: [simple_graph 데이터 조회 상세설계](simple_graph_데이터_조회_상세설계.md)

## 1. 한눈에 보기

### 1.0 지금 상담에서 조회가 일어나는 때 (2026-12-26)

```mermaid
flowchart LR
    Q["질문"] --> P["planner<br/>검색 계획 · 품목 이름 확인"]
    P --> S["retrieval_agent · graph_agent<br/>근거 검색 · 관계 탐색"]
    S --> R["rule_agent<br/>select_code_tree"]
    R --> T["후보 트리 표시<br/>펼치고 고를 때는 조회 없음"]
    T -->|"이 번호로 정리하기"| V["같은 그래프를 다시 실행<br/>앞 차례 검색 결과 재사용 · 고른 번호 검토"]
    V --> C["결과 정리<br/>수입 요건 · 10자리 세번 · 정책 재확인"]
    C --> D["상세 정보·서식<br/>주·결정·세율 · 표준품명"]
    D -->|"이어 묻기"| V
    P -.-> DB[("Neo4j")]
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

- 앞 차례의 근거 검색·그래프 결과는 물품·검색 계획·사용 정책이 같으면 다시 조회하지 않아요(`search_reuse`).
- 상세 정보·서식의 주·결정 원문은 별도 Repository 로 한 번 읽어 프로세스 캐시에 둬요(`load_reference`).
- 쿼리 원문과 호출 지점은 [상세설계](simple_graph_데이터_조회_상세설계.md)에 있어요. 아래 1.1절부터의 호출 수·실측은 후보 트리 도입 전(2026-12-19~22) 기록이에요.

### 1.1 호출 구조

```mermaid
flowchart TD
    UI["streamlit_app.py · main.py<br/>answer_trade_graph_question()"]:::ctrl
    CT["TradeGraphController.run<br/>shared_resources() · 정책 재확인"]:::ctrl
    SV["supervisor.decide<br/>다음 Agent 선택 (규칙)"]:::sup
    PL["planner<br/>TradePlannerService.plan · graph_traversals"]:::sup
    RA["retrieval_agent<br/>TradeSearchService.find_evidence"]:::agent
    GA["graph_agent<br/>TradeGraphSearchService.explore"]:::agent
    RU["rule_agent<br/>후보 트리·분류 단계<br/>분류 계층 조회"]:::agent
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · code_check<br/>이어 묻기 때만 수입 요건 조회"]:::agent
    RP["TradeRepository<br/>select(name, 파라미터) · execute_read"]:::search
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    UI --> CT
    CT -->|"초기화·요청별"| RP
    CT --> SV
    SV --> PL
    SV --> RA
    SV --> GA
    SV --> RU
    SV --> DA
    SV --> AN
    PL -->|"select_usage_policy · select_tariff_artifacts<br/>(조건) select_rate_codes"| RP
    RA -->|"select_chunks_by_vector ×2<br/>select_decision_ids_by_entry · select_decisions · select_decision_items"| RP
    GA -->|"고정 탐색 4종 중 해당 Cypher<br/>select_decisions · select_decision_items"| RP
    RU -->|"select_code_tree (후보 트리)<br/>select_heading_sixes · select_national_codes (세트·비교)"| RP
DA -->|"select_tariff_artifacts · select_rate_codes"| RP
    RP --> DB
    classDef ctrl fill:#e4d7f5,stroke:#7e57c2,color:#2a1052
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 1.2 실행 순서 전체 표

[소스] 기준의 호출 순서예요. **구분**은 초기화(프로세스에서 한 번 또는 캐시가 무효일 때), 화면(Streamlit 화면을 그릴 때), 요청별(질문마다 항상), 조건부(질문 내용에 따라)로 나눴어요. Neo4j는 세션을 열 때 확인 쿼리가 없어요(Driver만 만들어요).

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| I-1 | 초기화 | `select_territories` | 프로세스 첫 준비 | [3.1](simple_graph_데이터_조회_상세설계.md#31-select_territories-관세-영역-이름) |
| I-2 | 초기화 | `select_sources` | 프로세스 첫 준비 | [3.2](simple_graph_데이터_조회_상세설계.md#32-select_sources-출처-표시-정보) |
| I-3 | 초기화 | `select_usage_policy` | 프로세스 첫 준비 (첫 요청에서는 R-1과 같은 호출) | [3.3](simple_graph_데이터_조회_상세설계.md#33-select_usage_policy-원천-파일별-사용-판정) |
| I-4 | 초기화 | `select_chunks` | 코퍼스 캐시가 없거나 키가 다를 때 | [3.4](simple_graph_데이터_조회_상세설계.md#34-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-5 | 초기화 | `select_hs_headings` | I-4와 같음 | [3.5](simple_graph_데이터_조회_상세설계.md#35-select_hs_headings-hs6-품명과-상위-호-품명) |
| S-1 | 화면 | `select_usage_policy` | Streamlit이 화면을 다시 그릴 때마다 (CLI 없음) | [3.3](simple_graph_데이터_조회_상세설계.md#33-select_usage_policy-원천-파일별-사용-판정) |
| S-2 | 화면 | `select_tariff_artifacts` | S-1과 같음 | [3.6](simple_graph_데이터_조회_상세설계.md#36-select_tariff_artifacts-영역별-관세율-원천-파일) |
| R-1 | 요청별 | `select_usage_policy` | 질문마다. 정책 서명·날짜가 바뀌었으면 I-4·I-5를 다시 실행 | [3.3](simple_graph_데이터_조회_상세설계.md#33-select_usage_policy-원천-파일별-사용-판정) |
| R-2 | 요청별 | `select_usage_policy` | 질문마다 1회 (R-3이 먼저 실행되면 그 안에서) | [3.3](simple_graph_데이터_조회_상세설계.md#33-select_usage_policy-원천-파일별-사용-판정) |
| R-3 | 조건부 | `select_tariff_artifacts` → `select_rate_codes` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때 | [3.6](simple_graph_데이터_조회_상세설계.md#36-select_tariff_artifacts-영역별-관세율-원천-파일), [3.15](simple_graph_데이터_조회_상세설계.md#315-select_rate_codes-관세율-json-읽기) |
| R-4 | 조건부 | `select_tariff_artifacts` | 분석 주제에 관세가 있고 수입국이 있을 때 | [3.6](simple_graph_데이터_조회_상세설계.md#36-select_tariff_artifacts-영역별-관세율-원천-파일) |
| R-5 | 조건부 | `select_chunks_by_vector` ×2 | `plan.search`가 참일 때 (관계 탐색 질문도 대부분 참) | [3.7](simple_graph_데이터_조회_상세설계.md#37-select_chunks_by_vector-코사인-벡터-검색) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | 질문에 고시 연번이 있을 때 | [3.8](simple_graph_데이터_조회_상세설계.md#38-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | 결정 ID가 하나 이상일 때(최대 5) | [3.9](simple_graph_데이터_조회_상세설계.md#39-select_decisions-결정-메타데이터와-원문) |
| R-8 | 조건부 | `select_decision_items` | R-7을 실행했을 때 항상 | [3.10](simple_graph_데이터_조회_상세설계.md#310-select_decision_items-결정-품목hs-번호) |
| R-9 | 조건부 | `reclassification` → `same_hs6` → `same_rule` → `hs_hierarchy` (해당하는 것만) | `plan.graph`에 탐색 이름이 있고, 시작값이 있으며, 허용된 결정 원천이 있을 때 | [3.11](simple_graph_데이터_조회_상세설계.md#311-reclassification-재변경-후보-1-hop-2-hop)~[3.14](simple_graph_데이터_조회_상세설계.md#314-hs_hierarchy-hs-계층-아래에서-결정된-사례-가변--2-최대-8-hop) |
| R-10 | 조건부 | `select_decisions` | 탐색 경로의 도착 결정 중 아직 근거에 없는 결정이 있을 때(최대 4) | [3.9](simple_graph_데이터_조회_상세설계.md#39-select_decisions-결정-메타데이터와-원문) |
| R-11 | 조건부 | `select_decision_items` | R-10을 실행했을 때 항상 | [3.10](simple_graph_데이터_조회_상세설계.md#310-select_decision_items-결정-품목hs-번호) |
| R-12 | 조건부 | `select_tariff_artifacts` → `select_rate_codes` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때 | [3.6](simple_graph_데이터_조회_상세설계.md#36-select_tariff_artifacts-영역별-관세율-원천-파일), [3.15](simple_graph_데이터_조회_상세설계.md#315-select_rate_codes-관세율-json-읽기) |
| R-13 | 요청별 | `select_usage_policy` | 질문마다 (정책 서명 비교) | [3.3](simple_graph_데이터_조회_상세설계.md#33-select_usage_policy-원천-파일별-사용-판정) |

- **요청당 `select_usage_policy`는 3회**(R-1, R-2, R-13)다 [소스]. `simple_graph`의 Cypher별 호출 기록은 없어요(**미확인**). [기록 12-18]의 `simple_project_graph`는 질문당 Cypher 호출 5~11회였으나 호출 이름별 내역은 없어요.
- 규정 단계 `rule_agent` 는 **후보 트리를 만들 때 `select_code_tree` 를 한 번** 부르고, 세트·비교 물품의 단계 판단에서는 `select_heading_sixes`·`select_national_codes` 를 불러요. 호 이름과 부·류의 주 원문은 초기화 때 읽어 둔 품명 행·규정 청크를 써요. `TRADE_RULE_NAVIGATION=0` 이면 끔. 아래 1.4절의 순서·횟수 표는 이 조회들이 더해지기 전의 기준이에요.
- `answer_agent`·`code_check`는 DB를 조회하지 않아요. 관계 탐색 경로 텍스트·관계 설명은 Python이 Cypher 결과로 만들어요(5.4절).

### 1.3 초기화와 캐시

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Neo4j Driver·Mapper | `TradeRepository._session` (`Neo4jDbSession`) | 없음(Driver 생성) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | 프로세스 수명(무효화 없음) |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 프로세스 수명(무효화 없음) |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS["oracle"]` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만들어요 |
| 이용 정책 | `TradeSearchService._policy` | `select_usage_policy` | 요청 하나 |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_tariff_artifacts` + `select_rate_codes` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

- 화면 앱은 시작할 때 `warm_up()`이 백그라운드 스레드에서 `shared_resources()`를 실행해 I-1~I-5를 미리 해요. CLI는 첫 질문의 `shared_resources()`에서 해요.
- `graph_agent`는 `retrieval_agent`가 만든 관세청 품목분류 고시(`evidence`)와 요청의 정책 객체를 그대로 써요. 탐색 결과 결정의 원문은 같은 Neo4j에서 현재 정책으로 다시 읽어요(R-10·R-11).

### 1.4 조회 흐름 그림

```mermaid
flowchart LR
    subgraph sgC["Neo4j Cypher: 읽기 전용"]
        Q0["select_usage_policy<br/>이용 판정·약관"]:::search
        Q1["select_chunks<br/>검색 대상 청크 887행"]:::search
        Q2["select_hs_headings<br/>HS6 품명 5,613행"]:::search
        Q3["select_chunks_by_vector<br/>벡터 인덱스 코사인"]:::search
        Q4["select_decisions · select_decision_items<br/>select_decision_ids_by_entry"]:::search
        QR["관계 탐색 고정 4종<br/>reclassification · same_hs6<br/>same_rule · hs_hierarchy"]:::search
        Q5["select_rate_codes<br/>관세율 JSON 속성"]:::search
    end
    subgraph sgP["Python 메모리: Neo4j가 아님"]
        P0["DataUsagePolicy<br/>허용 원천 파일 ID 판정"]:::search
        P1["Corpus.search_chunks<br/>Kiwi + BM25Okapi"]:::search
        P2["Corpus.search_headings<br/>품명 BM25"]:::search
        P3["rrf_fusion<br/>RRF 순위 결합"]:::search
        P4["rates_for · tariff_document<br/>JSON 해석·날짜·조건 판정"]:::search
    end
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    Q0 --> P0
    P0 -.->|"허용 원천 ID 바인드"| Q1
    P0 -.->|"허용 원천 ID 바인드"| Q3
    P0 -.->|"허용 원천 ID 바인드"| QR
    P0 -.->|"허용 원천 ID 바인드"| Q5
    Q1 --> P1
    Q2 --> P2
    Q3 --> P3
    P1 --> P3
    P3 -->|"결정 ID"| Q4
    Q4 -->|"시작 연번 · HS 코드"| QR
    QR -->|"도착 결정 ID"| Q4
    Q5 --> P4
    Q0 --- DB
    Q1 --- DB
    Q3 --- DB
    Q4 --- DB
    QR --- DB
    Q5 --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

#### 그림 색상 범례와 hop

그림의 색상 의미는 프로젝트 문서 공통이에요([README 범례](../../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 남색 데이터베이스(노드) / 회색 외부 서비스·도구. 점선은 조건부·선택이에요. 관계 탐색 그림(3.11~3.14)에는 **hop 거리 색상**을 추가로 써요.

```mermaid
flowchart LR
    L0["시작 노드<br/>(데이터베이스 색)"]:::db ~~~ L1["1-hop 노드<br/>관계 1개 통과"]:::hop1 ~~~ L2["2-hop 노드<br/>관계 2개 통과"]:::hop2 ~~~ L3["3-hop 이상 노드<br/>관계 3개 이상"]:::hop3
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef hop1 fill:#c8f1ec,stroke:#2a9d8f,color:#0b3a36
    classDef hop2 fill:#ffe2c6,stroke:#e08a2e,color:#4a2800
    classDef hop3 fill:#f6d3ea,stroke:#c2569a,color:#4a1236
```

| 용어 | 이 문서의 뜻 |
|---|---|
| **hop** | **관계(relationship) 하나를 통과하는 것**. `(A)-[:R1]->(B)`는 1-hop, `(A)-[:R1]->(B)<-[:R1]-(C)`는 2-hop이에요. 실제 구현된 Cypher의 관계 경로로만 세요 |
| **검색 단계** | 질문 처리의 순서(임베딩, 벡터 검색, BM25, RRF, 원문 조회, 세율 조회 등). 벡터 인덱스 조회(`db.index.vector.queryNodes`)와 BM25, RRF는 관계를 따라가지 않으므로 hop이 아니에요 |
| **BM25·RRF 실행 위치** | **Python 메모리**. Cypher가 BM25·RRF를 계산하지 않아요 |

## 2. 패키지 개요와 그래프 모형

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Neo4j **분리 Cypher** 기반 GraphRAG(기준 모델) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../../simple_graph/view/streamlit_app.py), CLI [`main.py`](../../../simple_graph/main.py) → `answer_trade_graph_question()` → `TradeGraphController.run` |
| Agent 순서 | `supervisor` ⇄ `planner` → `retrieval_agent` → `graph_agent` → `rule_agent` → `data_agent` → `answer_agent` → `code_check` (질문에 따라 일부만 실행, 각 Agent는 요청당 많아야 1회. `rule_agent`는 HS 번호 없는 분류·관세 질문에서만) |
| DB 연결 | `TradeRepository` 하나를 프로세스가 공유해요(`create_resources()`의 `lru_cache`). Neo4j Driver(연결 풀), 모든 조회는 `READ` 접근 모드의 `execute_read` |
| 키워드 검색(BM25) | **Python 메모리**. Cypher는 색인 재료(`select_chunks`, `select_hs_headings`)만 읽어요 |
| 벡터 검색 | **Neo4j** 벡터 인덱스 `TCA_CHUNK_EMBEDDING`(`select_chunks_by_vector`, 문서 종류마다 1회) |
| 순위 결합(RRF) | **Python 메모리**(`rrf_fusion`) |
| 결정 원문·품목 | Cypher 2회(`select_decisions`, `select_decision_items`) |
| 관계 탐색 | **고정 Cypher 4종**(`reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy`), 질문 표현에 맞는 것만 각각 따로 호출 |
| 관세율 | Cypher `select_rate_codes`가 JSON 속성을 읽고 **Python**이 날짜·협정 조건을 판정. FTA는 조회 뒤 한미 FTA만 남김 |
| LLM 역할 | 질문 분석, 규정 단계(류 고르기, 주·호·갈림 질문), HS 후보 선택(후보 풀 안에서만), 답변 작성, 이어서 답할 때 입력창 말 나누기(입력이 있을 때만). **LLM은 Cypher를 만들지 않고** 고정 문장에 값만 넣어요. 관계 탐색의 시작 노드도 코드 규칙이 정해요 |

### 2.1 노드 Label과 역할

Label 19개와 보조 Label이 있어요(수입 요건 `TCA_CSTM_CFRM`, 표준품명 `TCA_STANDARD_ITEM` 은 아래 표 뒤에 더해졌어요. 관계는 `TCA_REQUIRES_CONFIRM`, `TCA_HAS_STANDARD_ITEM` 이에요. [현행 DB 구조](../../03_데이터베이스/현행_DB_구조.md)). 각 Label에는 키 속성의 `NODE KEY` 제약이 있어요([`build_tca_graph.py`](../../../tools/data_pipeline/build_tca_graph.py)의 `NODE_KEYS`). Oracle 컬럼은 소문자 속성이 되고(예: `NOTICE_ENTRY_NO` → `notice_entry_no`) 감사 컬럼은 싣지 않아요.

| Label | 한글 역할 | 키 속성 | 질의가 쓰는 주요 속성 |
|---|---|---|---|
| `TCA_DECISION` | 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건) | `decision_id` | `notice_entry_no`, `item_nm`, `dcsn_ref_no`, `published_on`, `meeting_label`, `agency_nm`, `dcsn_status_cd`, `status_changed_on`, `successor_entry_raw`, `heading_result_cd`, `review_state`, `goods_desc`, `dcsn_reason` |
| `TCA_DECISION_ITEM` | 결정 품목·HS 번호 | `item_key` | `item_no`, `cd_role_cd`(`PREVIOUS`·`DECIDED`), `hs_cd_raw`, `hs6_cd`, `current_match_cd` |
| `TCA_HS6` | HS 6자리 | `hs6_code` | `hs6_code` |
| `TCA_HS_CODE` | HS·HSK 코드(4·5·6·10자리 계층) | `hs_code_key` | `hs_code`, `level`, `scheme_cd`, `nm_ko`, `nm_en`, `source_artifact_id` |
| `TCA_HS_EDITION` | HS 판본 | `edition_ref` | `scheme_cd`, `edition_label`, `valid_start_date`, `valid_end_date` |
| `TCA_PRIOR_REF` | 종전공문 번호 | `ref_key` | `ref_key` |
| `TCA_LOC` (+ `TCA_RULE`) | 문서 위치. 해석 규정 위치에는 보조 Label `TCA_RULE`이 붙어요 | `location_key` | `doc_id`, `loc_kind`, `parent_loc_no`, `start_offset`, `end_offset`, `source_locator`, `source_artifact_id`, `body` |
| `TCA_DOC` | 문서 | `doc_id` | `doc_kind`, `canonical_url` |
| `TCA_CHUNK` | **검색 청크와 임베딩** | `chunk_id` | `doc_id`, `sem_chunk_no`, `start_offset`, `chunk_body`, `embedding` |
| `TCA_PAGE` | 문서 쪽 | `page_key` | (질의 미사용) |
| `TCA_TARIFF_SET` | 영역별 관세율 묶음 | `tariff_set_key` | `territory_cd`, `source_artifact_id`, `code_names_json`, `entry_constants_json`, `component_constants_json` |
| `TCA_TARIFF_CODE` | 국가 세번(HS6 단위 노드) | `tariff_code_key` | `tariff_set_key`, `hs_cd`, **`rates_json`** |
| `TCA_TERRITORY` | 관세 영역 | `territory_key` | `territory_cd`, `territory_kind_cd`, `nm_ko`, `nm_en` |
| `TCA_COUNTRY` | 국가 | `country_cd` | (질의 미사용) |
| `TCA_ARTIFACT` | 원천 파일 | `source_artifact_id` | `release_key`, `source_as_of`, `file_nm`, `artifact_slot` |
| `TCA_USAGE` | 원천 파일 사용 판정 | `usage_key` | `data_kind_cd`, `usage_no`, `load_state_cd`, `data_usage_cd`, `is_latest` |
| `TCA_SOURCE` | 데이터 출처·이용 조건 | `data_source_id` | `source_key`, `source_title`, `provider_nm`, `source_url`, `sql_allowed`, `rag_allowed`, `embedding_allowed`, `graph_allowed`, `attribution_text`, `display_notice` |

모든 노드에는 공통 Label `TCA_NODE`와 `model_version`·`load_batch` 속성이 있어요. 세율은 세율 한 줄마다 노드를 만들지 않고 `TCA_TARIFF_CODE.rates_json`(JSON 문자열)에 모았어요.

### 2.2 관계 Type과 방향

관계 Type 25종 중 **질의가 쓰는 것은 15종**이에요. 방향은 `(시작)-[관계]->(끝)`이에요.

| 관계 | 시작 → 끝 | 의미 | 쓰는 Cypher |
|---|---|---|---|
| `TCA_HAS_ITEM` | `TCA_DECISION` → `TCA_DECISION_ITEM` | 결정이 가진 품목 | `same_hs6`, `hs_hierarchy`, `select_decision_items` |
| `TCA_IN_HS6` | `TCA_DECISION_ITEM` → `TCA_HS6` | 품목의 HS6 | `same_hs6` |
| `TCA_IN_HS6` | `TCA_TARIFF_CODE` → `TCA_HS6` | 세번 노드의 HS6 | `select_rate_codes` |
| `TCA_DECIDED_AS` | `TCA_DECISION_ITEM` → `TCA_HS_CODE` | 결정된 HS·HSK 코드 | `hs_hierarchy` |
| `TCA_PARENT_OF` | `TCA_HS_CODE` → `TCA_HS_CODE` | 상위 코드 → 하위 코드 | `hs_hierarchy` |
| `TCA_CITES_PRIOR` | `TCA_DECISION` → `TCA_PRIOR_REF` | 결정이 인용한 종전공문 | `reclassification` |
| `TCA_REPLACED_BY` | `TCA_DECISION` → `TCA_DECISION` | 원천에 기록된 후속 결정 | `reclassification` |
| `TCA_CITES_RULE` | `TCA_DECISION` → `TCA_LOC`(`TCA_RULE`) | 결정이 인용한 통칙·주 | `same_rule` |
| `TCA_EVIDENCED_BY` | `TCA_DECISION` → `TCA_LOC` | 결정 원문 위치. 원천 파일 확인에 써요 | 대부분의 결정 조회·탐색 |
| `TCA_OF_DOC` | `TCA_CHUNK` → `TCA_DOC` (`TCA_LOC`·`TCA_PAGE`도 같은 Type) | 청크가 속한 문서 | `select_chunks`, `select_chunks_by_vector` |
| `TCA_CHUNK_STARTS_AT`, `TCA_CHUNK_ENDS_AT` | `TCA_CHUNK` → `TCA_LOC` | 청크의 첫·끝 위치 | `select_chunks`, `select_chunks_by_vector` |
| `TCA_IN_EDITION` | `TCA_HS_CODE` → `TCA_HS_EDITION` | 코드가 속한 판본 | `select_hs_headings` |
| `TCA_RATE_FOR` | `TCA_TARIFF_CODE` → `TCA_HS_CODE` | 세번의 품명 노드 | `select_rate_codes` |
| `TCA_HAS_USAGE` | `TCA_ARTIFACT` → `TCA_USAGE` | 원천 파일의 사용 판정 | `select_usage_policy`, `select_tariff_artifacts` |
| `TCA_FROM_SOURCE` | `TCA_ARTIFACT`·`TCA_DOC`·`TCA_DECISION` → `TCA_SOURCE` | 제공 출처 | 여러 문장 |

**적재만 하고 현재 질의가 쓰지 않는 관계 10종:** `TCA_CONTAINED_IN`, `TCA_HAS_COUNTRY`, `TCA_EDITION_OF`, `TCA_FROM_ARTIFACT`, `TCA_IN_TARIFF_SET`, `TCA_IMPORT_INTO`, `TCA_PREVIOUSLY_AS`, `TCA_DECIDED_IN`, `TCA_ON_PAGE`, `TCA_PART_OF`. 예를 들어 세율 조회는 `TCA_IN_TARIFF_SET` 관계를 따라가지 않고 `tariff_set_key` 속성으로 `TCA_TARIFF_CODE`를 매칭해요.

**건수 기록:** 2026-12-18 적재·점검 기록 기준 `TCA_CITES_PRIOR` 1,761건, `TCA_REPLACED_BY` 5건, `TCA_CITES_RULE` 29건이에요. 연결이 적다는 것이 탐색 결과의 한계로 나타나요.

### 2.3 데이터 모형 그림

**결정·문서·HS (관계 탐색과 검색의 대상)**

```mermaid
flowchart TD
    DE["TCA_DECISION<br/>관세청 품목분류 고시"]:::db
    IT["TCA_DECISION_ITEM<br/>결정 품목"]:::db
    H6["TCA_HS6<br/>HS 6자리"]:::db
    HC["TCA_HS_CODE<br/>HS·HSK 코드 계층"]:::db
    PR["TCA_PRIOR_REF<br/>종전공문 번호"]:::db
    LO["TCA_LOC<br/>문서 위치 (규정은 TCA_RULE)"]:::db
    CH["TCA_CHUNK<br/>검색 청크·embedding"]:::db
    DO["TCA_DOC<br/>문서"]:::db
    DE -->|"TCA_HAS_ITEM"| IT
    IT -->|"TCA_IN_HS6"| H6
    IT -->|"TCA_DECIDED_AS"| HC
    HC -->|"TCA_PARENT_OF"| HC
    DE -->|"TCA_CITES_PRIOR"| PR
    DE -->|"TCA_REPLACED_BY"| DE
    DE -->|"TCA_EVIDENCED_BY"| LO
    DE -->|"TCA_CITES_RULE"| LO
    CH -->|"TCA_CHUNK_STARTS_AT / ENDS_AT"| LO
    CH -->|"TCA_OF_DOC"| DO
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

**세율·원천·정책 (정형 조회와 이용 정책의 대상)**

```mermaid
flowchart TD
    TS["TCA_TARIFF_SET<br/>영역별 세율 묶음·상수 JSON"]:::db
    TC["TCA_TARIFF_CODE<br/>국가 세번·rates_json"]:::db
    H6["TCA_HS6<br/>HS 6자리"]:::db
    HC["TCA_HS_CODE<br/>HS 품명"]:::db
    ED["TCA_HS_EDITION<br/>HS 판본"]:::db
    AR["TCA_ARTIFACT<br/>원천 파일"]:::db
    US["TCA_USAGE<br/>사용 판정"]:::db
    SO["TCA_SOURCE<br/>출처·이용 조건"]:::db
    TC -->|"TCA_IN_HS6"| H6
    TC -->|"TCA_RATE_FOR"| HC
    HC -->|"TCA_IN_EDITION"| ED
    AR -->|"TCA_HAS_USAGE"| US
    AR -->|"TCA_FROM_SOURCE"| SO
    TS -.->|"tariff_set_key 속성으로 매칭<br/>(TCA_IN_TARIFF_SET 관계는 질의가 쓰지 않음)"| TC
    TS -.->|"source_artifact_id 속성"| AR
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 2.4 인덱스

| 항목 | 내용 |
|---|---|
| 벡터 인덱스 | `TCA_CHUNK_EMBEDDING`: `TCA_CHUNK.embedding`, 1536차원, 유사도 함수 `cosine` |
| 일반 인덱스 | `TCA_DECISION_NOTICE_ENTRY`(`TCA_DECISION.notice_entry_no`), `TCA_HS_CODE_CODE`(`TCA_HS_CODE.hs_code`), `TCA_TARIFF_CODE_CODE`(`TCA_TARIFF_CODE.hs_cd`), `TCA_USAGE_LATEST`(`TCA_USAGE.is_latest`) |

---

다음 문서: [simple_graph 데이터 조회 상세설계 (쿼리 상세)](simple_graph_데이터_조회_상세설계.md) · 같은 패키지의 [LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_graph_LangGraph_상세흐름도.md)
