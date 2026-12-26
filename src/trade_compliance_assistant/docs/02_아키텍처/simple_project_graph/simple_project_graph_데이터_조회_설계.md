# simple_project_graph 데이터 조회 설계 (Neo4j 통합 Cypher 실전형)

`simple_project_graph` 패키지의 데이터 조회를 **한눈에** 보는 문서예요. 호출 구조, 실행 순서 전체 표, 초기화와 캐시, 조회 흐름 그림, 사용하는 테이블·그래프 모형을 담았어요. 쿼리마다 언제·목적·입력 값·원문은 [simple_project_graph 데이터 조회 상세설계](simple_project_graph_데이터_조회_상세설계.md)에 있어요.

문서 목차: [쿼리 상세 (상세설계)](simple_project_graph_데이터_조회_상세설계.md) · [종합 안내](../데이터_조회_상세설계.md) · [simple_project_graph LangGraph 요약 흐름도](simple_project_graph_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md) · [실제 값 실행 쿼리 파일](실행쿼리/) · [README](../../README.md) · [Neo4j GraphRAG 설계](../Neo4j_GraphRAG_설계.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [Guardrails·Verification 설계](../Guardrails_Verification_설계.md) · [통합 쿼리 전후 비교](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)

## 목차

- [1. 한눈에 보기](#1-한눈에-보기)
- [2. 패키지 개요와 그래프 모형](#2-패키지-개요와-그래프-모형)
- 쿼리 상세 이후: [simple_project_graph 데이터 조회 상세설계](simple_project_graph_데이터_조회_상세설계.md)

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
- 쿼리 원문과 호출 지점은 [상세설계](simple_project_graph_데이터_조회_상세설계.md)에 있어요. 아래 1.1절부터의 호출 수·실측은 후보 트리 도입 전(2026-12-19~22) 기록이에요.

### 1.1 대표 실행 흐름

분류와 관세율을 함께 묻고 관계 탐색도 필요한 질문을 기준으로 한 처리 순서예요. **모든 쿼리가 질문마다 도는 것은 아니에요.** 묶음 D는 계획에 관계 탐색이 있을 때만, 관세율 조회는 관세율이 필요할 때만 실행돼요. 질문 유형별로 실제 도는 쿼리는 1.2절에 있어요.

| 단계 | 하는 일 | 어디서 | DB 쿼리 | 상세 |
|---:|---|---|---|---|
| 1 | 초기화·검색 데이터 준비: 관세 영역·출처 캐시, BM25 색인용 청크·HS 품명 읽기 | Neo4j → Python 캐시 (프로세스에서 한 번) | `select_territories`, `select_sources`, `select_chunks`, `select_hs_headings` | [3.1절](simple_project_graph_데이터_조회_상세설계.md#31-초기화-쿼리) |
| 2 | 질문 분석: 수입국, 고시 연번, 검색 문장, 비교 대상, 관계 탐색 종류 | LLM. "HS 번호 + 품명" 직접 관세율 질문은 규칙(`direct_analysis`) | 없음. 직접 관세율 질문만 묶음 A를 `["KOR"]`로 먼저 읽어요 | [1.2절](#12-질문-유형별-분기) |
| 3 | 묶음 A: 사용 판정 행 + 요청 관세 영역의 관세율 원천 | Neo4j | `select_plan_bundle` | [3.2.1](simple_project_graph_데이터_조회_상세설계.md#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| 4 | 정책 판정: 허용 원천, 영역별 제한, 실행 계획(`plan.graph` 포함) | Python | 없음 | [5.1절](simple_project_graph_데이터_조회_상세설계.md#51-이용-정책-필터와-파라미터) |
| 5 | 질문 임베딩과 Kiwi+BM25 키워드 순위 | 임베딩 API · Python | 없음 | [5.2절](simple_project_graph_데이터_조회_상세설계.md#52-키워드-bm25-소스) |
| 6 | 묶음 B: 통합 검색 + 근거 결정 고르기 + 결정 원문 | Neo4j | `select_search_bundle` (검색어 1개·비교 대상 없음·넓힌 재검색 아님) | [3.2.2](simple_project_graph_데이터_조회_상세설계.md#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| 7 | 근거 문서 조립과 관계 탐색 시작 노드 선정(질문 연번, 없으면 앞 사례 3건의 연번·HS, 질문의 규정·HS 코드) | Python | 없음 | [5.4절](simple_project_graph_데이터_조회_상세설계.md#54-관계-탐색의-시작-노드-선정) |
| 8 | 묶음 D: 관계 탐색 4종 + 허용 경로만 남기기 + 새 결정 고르기 + 결정 원문 (필요할 때만) | Neo4j | `select_graph_bundle` | [3.2.3](simple_project_graph_데이터_조회_상세설계.md#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| 9 | HS 후보 선택 뒤 관세율 JSON 조회 (필요할 때만) | LLM(후보 풀 안에서만) · Neo4j | `select_rate_codes` | [3.2.4](simple_project_graph_데이터_조회_상세설계.md#324-select_rate_codes-관세율-json-읽기) |
| 10 | 관세율 JSON 해석: 유효기간·협정·원산지 조건 판정, 세율 행 풀기 | Python | 없음 | [5.5절](simple_project_graph_데이터_조회_상세설계.md#55-관세율-json-해석과-날짜조건-판정) |
| 11 | 답변 작성과 검증 | LLM | 없음 | [Guardrails·Verification 설계](../Guardrails_Verification_설계.md) |
| 12 | 요청 끝 정책 재확인 | Neo4j → Python | `select_usage_policy` | [3.2.5](simple_project_graph_데이터_조회_상세설계.md#325-select_usage_policy-원천-파일별-사용-판정) |

- 단계 1은 화면 앱이면 시작할 때 `warm_up()`이 미리 하고, CLI면 첫 질문 중 처음 필요할 때 끼어들어요(1.5절). Neo4j는 세션을 열 때 확인 쿼리가 없어요.
- 검증이 근거 부족이면 한 번(`MAX_RECOVERY = 1`) 다시 찾아요. 넓힌 재검색은 묶음 B 대신 3.3절의 쿼리를 쓰고, 관계 탐색은 묶음 D를 다시 불러요. 관계 탐색이 정책으로 제한(`RESTRICTED`)되었으면 다시 찾지 않아요.

### 1.2 질문 유형별 분기

초기화가 끝난 뒤 질문 하나에서 실행되는 Cypher예요. 호출 수는 `tests/trade_oracle/test_trade_graph_bundle_queries.py` 등 단위 시험이 `TradeRepository.select`의 문장 이름을 센 값이에요. **쿼리 수와 DB 왕복 수는 같아요.**

| 유형 | 조건 | 실행 순서 | 호출 수 (2차 전 → 지금) |
|---|---|---|---:|
| 정형 관세율 | HS 번호와 수입국만 있고 검색이 필요 없어요 | `select_plan_bundle` → `select_rate_codes` → `select_usage_policy` | 5 → **3** |
| 일반 품목분류 | 분류·사례만 묻고 검색어가 1개예요 | `select_plan_bundle` → `select_search_bundle` → `select_usage_policy` | 4~5 → **3** |
| 분류 + 관세율 | 분류와 관세율을 함께 물어요 | `select_plan_bundle` → `select_search_bundle` → `select_rate_codes` → `select_usage_policy` | 7 → **4** |
| 그래프 관계 탐색 | `plan.graph`에 탐색 이름이 있어요(예: "연번 563과 같은 번호로 결정된 다른 사례") | `select_plan_bundle` → `select_search_bundle` → `select_graph_bundle` → (관세가 함께면 `select_rate_codes`) → `select_usage_policy` | 탐색 부분 평균 2.55 → **1** (4문항 × 5회) |
| 품목 비교 | 비교 대상이 둘 이상이에요 | `select_plan_bundle` → `select_fused_chunks` × (일반 검색어 + 대상 수) → `select_decisions`(대상마다 후보 확인) → (연번이 있으면 `select_decision_ids_by_entry`) → `select_decisions` → (관세가 함께면 `select_rate_codes`) → `select_usage_policy` | 분류만 비교하는 시험 질문 8 → 8 |
| 넓힌 재검색 | 검증이 근거 부족으로 판정해 한 번 다시 찾아요 | 재검색은 `select_fused_chunks`(후보 24) → (연번) `select_decision_ids_by_entry` → `select_decisions`, 관계 탐색이 있으면 `select_graph_bundle` 다시 | 첫 검색 뒤 +2 정도 |
| 정보 부족·정책 제한 | 업무 범위 밖이면 계획 없이 보류. 관세 영역이 제한되면 세율 조회 없이 제한 안내. 결정 원천이 허용되지 않으면 관계 탐색은 호출하지 않고 `RESTRICTED` | 범위 밖: `select_plan_bundle`(빈 영역) → `select_usage_policy`. 제한: 묶음 A가 읽은 원천과 Python 정책으로 판정하며 쿼리가 없어요 | 범위 밖 2 |

- 질문이 "HS 번호 + 품명" 직접 관세율 형식이면 `direct_analysis`가 묶음 A를 `["KOR"]`로 먼저 읽고 `select_rate_codes`도 그 자리에서 한 번 실행해요. 이어서 같은 조건의 세율 조회는 `_last_rates`를 재사용해요.
- 묶음 A에 없는 관세 영역만 `select_tariff_artifacts`로 보충해요.
- 비교 질문과 넓힌 재검색이 묶음 B를 쓰지 않는 이유는 `simple_project`와 같아요(검색어별 순위 재결합과 비교 대상 품명 대조가 Python에 있어요).
- 규정 단계 `rule_agent` 는 **후보 트리를 만들 때 `select_code_tree` 를 한 번** 부르고, 세트·비교 물품의 단계 판단에서는 `select_heading_sixes`·`select_national_codes` 를 불러요. 호 이름과 부·류의 주 원문은 초기화 때 읽어 둔 품명 행·규정 청크를 써요. `TRADE_RULE_NAVIGATION=0` 이면 끔. 아래 1.4절의 순서·횟수 표는 이 조회들이 더해지기 전의 기준이에요.
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않아요. 관계 탐색 경로 텍스트와 관계 설명은 Python이 묶음 D 결과로 만들어요(5.4절).

### 1.3 호출 구조

```mermaid
flowchart TD
    UI["streamlit_app.py · main.py<br/>answer_trade_graph_question() · warm_up()"]:::ctrl
    CT["TradeGraphController.answer<br/>shared_resources() · build_result 정책 재확인"]:::ctrl
    GI["input_guard · output_guard<br/>DB 조회 없음"]:::guard
    SV["supervisor.decide<br/>다음 Agent 선택 · 재검색 판단 (규칙)"]:::sup
    PL["planner<br/>TradePlannerService.plan · graph_traversals · replan"]:::sup
    RA["retrieval_agent<br/>TradeSearchService.find_evidence"]:::agent
    GA["graph_agent<br/>TradeGraphSearchService.explore"]:::agent
    RU["rule_agent<br/>후보 트리·분류 단계<br/>분류 계층 조회"]:::agent
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · verification_agent<br/>이어 묻기 때만 수입 요건 조회"]:::agent
    RP["TradeRepository<br/>select · graph_bundle · execute_read"]:::search
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    UI --> CT
    CT -->|"warm_up · 요청 끝 정책 재확인"| RP
    CT --> GI
    GI --> SV
    SV --> PL
    SV --> RA
    SV --> GA
    SV --> RU
    SV --> DA
    SV --> AN
    PL -->|"select_plan_bundle (묶음 A)<br/>정책 + 관세율 원천"| RP
    RA -->|"select_search_bundle (묶음 B)<br/>(비교·재검색) select_fused_chunks · select_decision_ids_by_entry · select_decisions"| RP
    GA -->|"select_graph_bundle (묶음 D)<br/>관계 탐색 4종 + 도착 결정 원문"| RP
    RU -->|"select_code_tree (후보 트리)<br/>select_heading_sixes · select_national_codes (세트·비교)"| RP
DA -->|"select_rate_codes"| RP
    RP --> DB
    classDef ctrl fill:#e4d7f5,stroke:#7e57c2,color:#2a1052
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#f8d0d0,stroke:#d9534f,color:#4a1010
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 1.4 실행 순서 전체 표

[소스] 기준의 호출 순서예요. **구분**은 초기화(프로세스에서 한 번 또는 캐시가 무효일 때), 요청별(질문마다 항상), 조건부(질문 내용에 따라)로 나눴어요. Neo4j는 세션을 열 때 확인 쿼리가 없고, 화면이 그려질 때마다 실행하는 조회도 없어요.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| I-1 | 초기화 | `select_territories` | 처음 접근할 때, 또는 R-12가 캐시를 지운 뒤 다시 접근할 때 | [3.1.1](simple_project_graph_데이터_조회_상세설계.md#311-select_territories-관세-영역-이름) |
| I-2 | 초기화 | `select_sources` | I-1과 같음 | [3.1.2](simple_project_graph_데이터_조회_상세설계.md#312-select_sources-출처-표시-정보) |
| I-3 | 초기화 | `select_plan_bundle` (빈 영역 `[]`) | 화면 앱 시작 때 코퍼스를 만들 정책을 얻으려고 한 번 (CLI는 R-1이 대신함) | [3.2.1](simple_project_graph_데이터_조회_상세설계.md#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| I-4 | 초기화 | `select_chunks` | 코퍼스 캐시가 없거나 키가 다를 때 | [3.1.3](simple_project_graph_데이터_조회_상세설계.md#313-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-5 | 초기화 | `select_hs_headings` | I-4와 같음 | [3.1.4](simple_project_graph_데이터_조회_상세설계.md#314-select_hs_headings-hs6-품명과-상위-호-품명) |
| R-1 | 요청별 | `select_plan_bundle` (묶음 A) | 질문마다 1회. 요청의 첫 DB 조회이며 정책 판정 행과 요청 관세 영역(관세 주제일 때 수입국, 최대 3개)의 관세율 원천을 함께 읽어요. 직접 관세율 질문(R-2)은 `["KOR"]`로 먼저 읽어요 | [3.2.1](simple_project_graph_데이터_조회_상세설계.md#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| R-2 | 조건부 | `select_rate_codes` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때. 원천은 R-1이 읽은 값(`select_tariff_artifacts` 없음) | [3.2.4](simple_project_graph_데이터_조회_상세설계.md#324-select_rate_codes-관세율-json-읽기) |
| R-3 | 조건부 | (쿼리 없음) | 업무 범위 안이고 분석 주제에 관세가 있으며 수입국이 있을 때의 제한 확인은 R-1이 읽은 원천 목록과 정책으로 판정해요 | [3.3.4](simple_project_graph_데이터_조회_상세설계.md#334-select_tariff_artifacts-영역별-관세율-원천-파일) |
| R-4 | 조건부 | `select_search_bundle` (묶음 B) | `plan.search`가 참이고(관계 탐색 질문도 대부분 참) **검색어가 1개이며 비교 대상이 없고 넓힌 재검색이 아닐 때**. 검색 + 근거 결정 고르기(질문 연번 → 상위 사례 청크의 결정, 최대 `MAX_CASES = 5`) + 결정 원문을 한 번에 읽어요. R-6·R-7은 이 경로에서 실행되지 않아요 | [3.2.2](simple_project_graph_데이터_조회_상세설계.md#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| R-5 | 조건부 | `select_fused_chunks` × 검색어 수 → `select_decisions` (후보 일괄) | 비교 대상이 둘 이상이거나 검색어가 여럿이거나 넓힌 재검색일 때(묶음 B를 쓰지 않는 경로). 비교 대상마다 후보 결정 확인 `select_decisions` 1회 | [3.3.1](simple_project_graph_데이터_조회_상세설계.md#331-select_fused_chunks-벡터-검색rrf상위-후보-통합-cypher), [3.3.3](simple_project_graph_데이터_조회_상세설계.md#333-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | R-5 경로(묶음 B를 쓰지 않을 때)에서 질문에 고시 연번이 있을 때 | [3.3.2](simple_project_graph_데이터_조회_상세설계.md#332-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | R-5 경로에서 결정 ID가 하나 이상일 때(최대 `MAX_CASES = 5` + 대상 수) | [3.3.3](simple_project_graph_데이터_조회_상세설계.md#333-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-8 | 조건부 | `select_graph_bundle` (묶음 D) | `plan.graph`에 탐색 이름이 있고, 허용된 결정 원천이 있을 때. 탐색 종류가 몇 개든 **1회**이며 새 결정(최대 `MAX_GRAPH_CASES = 4`) 고르기와 원문 조회까지 이 안에서 해요. 시작값이 없는 탐색은 빈 시작값으로 보내 0행이 되고 추적에 "건너뜀"으로 남아요 | [3.2.3](simple_project_graph_데이터_조회_상세설계.md#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| R-9 | (R-8에 포함) | — | 이전에는 탐색 경로의 도착 결정을 `select_decisions`로 따로 읽었으나 묶음 D가 같은 호출 안에서 읽어요 | [3.2.3](simple_project_graph_데이터_조회_상세설계.md#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| R-10 | 조건부 | `select_rate_codes` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때. 같은 조건이면 `_last_rates`를 재사용. 원천은 R-1이 읽은 값 | [3.2.4](simple_project_graph_데이터_조회_상세설계.md#324-select_rate_codes-관세율-json-읽기) |
| R-11 | 조건부 | R-5~R-10 다시 실행 | 복구 한 번만. 넓힌 재검색은 묶음 B가 아니라 R-5 경로로 찾고, 관계 탐색은 묶음 D를 다시 불러요. 검증 판정이 근거 부족이어도 관계 탐색이 정책으로 제한(`RESTRICTED`)되었으면 다시 찾지 않고 끝내요 | 3.3.1~3.3.4, 3.2.3·3.2.4 |
| R-12 | 요청별 | `select_usage_policy` | 질문마다 (정책 서명 비교). 서명·날짜가 바뀌었으면 I-1·I-2 캐시를 지워요 | [3.2.5](simple_project_graph_데이터_조회_상세설계.md#325-select_usage_policy-원천-파일별-사용-판정) |

- 요청의 시작 정책은 R-1(`select_plan_bundle`)이 읽고 요청 끝 재확인(R-12)만 `select_usage_policy`로 읽어요. 두 정책의 서명은 같은 키로 만들어 비교해요. 1차 통합 전 기록에서는 한 질문에 2회였어요.
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않아요. 관계 탐색 경로 텍스트·관계 설명은 Python이 Cypher 결과로 만들어요(5.4절).

### 1.5 초기화와 캐시

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Neo4j Driver·Mapper | `TradeRepository._session` (`Neo4jDbSession`) | 없음(Driver 생성) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | 묶음 A(`plan_bundle`)나 `load_policy()`가 읽은 (정책 서명, 조회 당일)이 이전과 다르면 지우고 다음 접근에서 다시 조회 |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 위와 같음 |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만들어요 |
| 이용 정책 | `TradeSearchService._policy` | `select_plan_bundle`(묶음 A) | 요청 하나. 요청 끝 `select_usage_policy`는 비교에만 써요 |
| 관세율 원천 파일 | `TradeSearchService._plan_artifacts` | `select_plan_bundle`(요청 영역), 없는 영역만 `select_tariff_artifacts` | 요청 하나 |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_rate_codes` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

- 화면 앱은 `warm_up()`(프로세스에서 한 번)이 백그라운드 스레드에서 I-1~I-5를 미리 해요. 이때 코퍼스를 만들 정책을 `select_plan_bundle`(빈 영역)로 한 번 읽어요(I-3). CLI는 `shared_resources()`가 Repository와 Client만 만들고, 각 조회는 요청 중 처음 필요할 때 실행돼요.
- `graph_agent`는 `retrieval_agent`가 만든 관세청 품목분류 고시(`evidence`)와 요청의 정책 객체를 그대로 써요. 탐색 결과 결정의 원문은 같은 Neo4j에서 현재 정책으로 묶음 D 안에서 함께 읽어요(R-8).

### 1.6 조회 흐름 그림

질문 하나에서 **검색·근거 결정 조회는 묶음 B 한 번, 관계 탐색은 묶음 D 한 번**이에요. Python은 Kiwi+BM25로 사례·규정의 순위(청크 ID 목록)만 계산해 목록 파라미터로 넘기고, 벡터 인덱스 검색·RRF·상위 후보·근거 결정 고르기·결정 원문은 묶음 B가 해요. 관계 탐색 4종과 새 결정 고르기·원문은 묶음 D가 해요.

```mermaid
flowchart LR
    subgraph sgC["Neo4j Cypher: 읽기 전용"]
        QA["select_plan_bundle (묶음 A)<br/>사용 판정 행 + 관세율 원천"]:::search
        Q1["select_chunks<br/>검색 대상 청크 887행<br/>프로세스 시작 시 1회"]:::search
        Q2["select_hs_headings<br/>HS6 품명"]:::search
        QB["select_search_bundle (묶음 B)<br/>벡터 인덱스 · RRF · 상위 12건<br/>근거 결정 고르기 · 결정 원문"]:::search
        QD["select_graph_bundle (묶음 D)<br/>관계 탐색 4종 · 허용 경로<br/>새 결정 고르기 · 결정 원문"]:::search
        Q5["select_rate_codes<br/>관세율 JSON 속성"]:::search
        QE["select_usage_policy<br/>요청 끝 정책 재확인"]:::search
    end
    subgraph sgP["Python 메모리: Neo4j가 아님"]
        P0["DataUsagePolicy<br/>허용 원천 판정 · 영역 제한"]:::search
        P1["Corpus.search_chunks<br/>Kiwi + BM25Okapi<br/>순위(청크 ID 목록)만 계산"]:::search
        P3["시작 노드 선정<br/>질문 연번 · 앞 사례 3건 · 규정 · HS"]:::search
        P5["path() · link_evidence<br/>경로 텍스트 · 관계 설명"]:::search
        P4["tariff_document<br/>JSON 해석·날짜·조건 판정"]:::search
    end
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    QA -->|"USAGE 행"| P0
    QA -.->|"TARIFF_ARTIFACT (영역별 원천)"| Q5
    P0 -.->|"허용 원천 ID"| QB
    P0 -.->|"허용 원천 ID"| QD
    P0 -.->|"허용 원천 ID"| Q5
    Q1 --> P1
    P1 -->|"BM25 순위 (청크 ID 목록)"| QB
    QB -->|"decisions (pick_order 순)"| P3
    P3 -.->|"시작값 · 이미 읽은 연번"| QD
    QD -->|"traces · decisions"| P5
    Q2 -.->|"HS 후보 풀"| Q5
    Q5 --> P4
    P0 -.->|"정책 서명 비교"| QE
    QA --- DB
    QB --- DB
    QD --- DB
    Q5 --- DB
    QE --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

| 처리 | `simple_graph`(기본형) | `simple_project_graph` 1차 후 (12-19) | `simple_project_graph` 지금 (2차 후, 12-20) |
|---|---|---|---|
| 정책·관세율 원천 | `select_usage_policy` + `select_tariff_artifacts` 따로 | 같음 | 묶음 A `select_plan_bundle` **1회** |
| 청크 검색(벡터·RRF·상위 후보) | `select_chunks_by_vector` 종류별 2회 + Python RRF | `select_fused_chunks` 1회 | 묶음 B에 포함 |
| 근거 결정 고르기·결정 원문 | Python + `select_decisions` + `select_decision_items` | Python + `select_decision_ids_by_entry` + `select_decisions` | 묶음 B에 포함 |
| 관계 탐색 | 고정 4종 각각 별도 호출 | 고정 4종 각각 별도 호출 + 도착 결정 `select_decisions` | 묶음 D **1회**(4종 갈래 + 새 결정 원문) |
| 비교 대상 품명 확인(`matching_hits`) | 해당 없음 | 후보 전체를 `select_decisions` 1회 | 같음(묶음 B를 쓰지 않는 경로) |

#### 그림 색상 범례와 hop

그림의 색상 의미는 프로젝트 문서 공통이에요([README 범례](../../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스(노드) / 회색 외부 서비스·도구. 점선은 조건부·선택이에요. 관계 탐색 그림(3.11~3.14)에는 **hop 거리 색상**을 추가로 써요.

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
| **BM25·RRF 실행 위치** | BM25는 **Python 메모리**(Kiwi+BM25)예요. 한 검색어의 RRF는 Cypher(묶음 B·`select_fused_chunks`의 `RRF_RANKING`)가, 검색어가 여럿일 때의 재결합은 Python `merge_hits`가 계산해요 |

### 1.7 최적화 이력과 실측 성능

두 단계는 측정 날짜와 비교 기준이 달라요. **두 표를 합쳐 누적 개선율로 계산하지 않아요.**

**1차 통합 (2026-12-19, `c8d054b`).** 44문항 × warm 5회, 임베딩·LLM 제외([전후 비교 3절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#3-성능-측정-문항-44건--warm-5회-프록시-벡터-하나를-사례규정에-공통-사용)).

| 항목 | 이전 | 1차 후 |
|---|---:|---:|
| 질문당 DB 호출(청크 검색+결정 조회, 중앙값/평균) | 4 / 4.34 | 2 / 2.34 |
| 문항 합계 시간 중앙값 | 1,423 ms | 718 ms |
| 비교 질문 `matching_hits` 대상당 호출 평균 · 시간 중앙값 | 7.35회 · 2,353 ms | 1회 · 309 ms |

**2차 묶음 (2026-12-20, `a4c9d2d`).** 1차 후 `main`의 분리 경로를 개선 전, 묶음 A·B 경로를 개선 후로 삼아 44문항 × 번갈아 3회, 저장 프록시 임베딩으로 쟀어요([전후 비교 10.1절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#101-44문항-공통-검색-경로)).

| 항목 | 개선 전 | 개선 후 | 개선율 |
|---|---:|---:|---:|
| DB 호출 평균(회/질문) | 3.59 | 2.11 | 41.2% |
| DB 조회 시간 중앙값 | 915 ms | 607 ms | 33.6% |
| 전체 검색 시간 중앙값 | 922 ms | 616 ms | 33.2% |
| 전체 검색 시간 P95 | 1,938 ms | 1,021 ms | 47.3% |
| 결과 일치 | | 정책·관세 원천, 청크 순서, 선택 결정·원문, 관세율 요약 44/44 | |

**묶음 D (2026-12-20, 보조 측정).** 그래프 탐색 유형이 있는 4문항(`E1-G-01`~`E1-G-04`) × 5회([전후 비교 10.2절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#102-그래프-관계-탐색-경로)).

| 항목 | 묶음 전 | 묶음 후 |
|---|---:|---:|
| 탐색 Neo4j 호출 평균 | 2.55 | 1 |
| 시간 평균 / 중앙값 / P95 | 935.53 / 1,011.68 / 1,527.60 ms (2026-12-19 저장 기준값) | DB 434.80 / 306.58 / 1,125.33 ms, 전체 436.09 / 308.12 / 1,126.13 ms |
| 경로·도착 결정 일치 | | 20/20 |

- 묶음 D의 묶음 전 시간은 저장된 2026-12-19 기준값이라 같은 시각의 교대 비교가 아니에요. 개선율로 단정하지 않고 참고 값으로만 봐요.
- 묶음 전용 실제 DB 통합 테스트 21건 통과, 직접 관세율(L1) 세율 재사용 테스트 144건 통과, 일반 테스트 1,939건 통과·303건 건너뜀·2건 실패(`runsql` 의존, 묶음 이전부터 있던 실패)였어요([전후 비교 9절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#9-2026-12-20-묶음-쿼리-후속-검증)).
- 실제 질문 임베딩과 LLM을 포함한 종단 간 지연, 비교 질문·넓힌 재검색 분기의 성능은 이 집계에 없어요.

## 2. 패키지 개요와 그래프 모형

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Neo4j **통합 Cypher** 기반 GraphRAG(실전형) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../../simple_project_graph/view/streamlit_app.py), CLI [`main.py`](../../../simple_project_graph/main.py) → `answer_trade_graph_question()` → `TradeGraphController.answer` |
| Agent 순서 | `input_guard` → `supervisor` ⇄ `planner` → `retrieval_agent` → `graph_agent` → `rule_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard`. 질문에 따라 일부만 실행하며(`rule_agent`는 HS 번호 없는 분류·관세 질문에서만, 다시 검색 뒤에는 앞의 경로를 재사용), 근거가 부족하면 `planner`부터 한 번 다시 찾아요(1.4절 R-11) |
| DB 연결 | `TradeRepository` 하나를 프로세스가 공유해요(`create_resources()`의 `lru_cache`). Neo4j Driver(연결 풀), 모든 조회는 `READ` 접근 모드의 `execute_read` |
| 키워드 검색(BM25) | **Python 메모리**. 순위(청크 ID 목록)만 만들어 목록 바인드로 통합 Cypher에 넘겨요 |
| 벡터 검색·RRF·상위 후보 | **Neo4j Cypher 한 문장** `select_fused_chunks`(검색어마다 1회, 벡터 인덱스 `TCA_CHUNK_EMBEDDING`, 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)·해석 규정을 함께 처리) |
| 결정 원문·품목 | **Cypher 한 문장** `select_decisions`(번호 항목을 `collect`로 같은 행에 반환). 비교 질문의 후보 확인(`matching_hits`)과 관계 탐색 결과의 원문 조회도 이 문장을 써요 |
| 관계 탐색 | **고정 관계 탐색 4종**(`reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy`)을 `select_graph_bundle` 한 문장의 `UNION ALL` 갈래로 묶었어요(`TradeRepository.graph_bundle`). 계획에 없는 탐색은 0행이에요 |
| 관세율 | Cypher `select_rate_codes`가 JSON 속성을 읽고 **Python**이 날짜·협정 조건을 판정. FTA는 조회 뒤 한미 FTA만 남김 |
| 검증 | `verification_agent`와 입출력 Guardrails는 DB를 조회하지 않아요 |
| LLM 역할 | 질문 분석, 재검색 검색어 작성, 규정 단계(류 고르기, 주·호·갈림 질문), HS 후보 선택(후보 풀 안에서만), 답변 작성·검증, 이어서 답할 때 입력창 말 나누기(입력이 있을 때만). **LLM은 Cypher를 만들지 않고** 고정 문장에 값만 넣어요. 관계 탐색의 시작 노드도 코드 규칙이 정해요 |
| 연결되지 않은 코드 | `advanced_search_service.py`는 질문 처리 경로에 연결되지 않았어요 |

### 2.1 노드 Label과 역할

Label 19개와 보조 Label이 있어요(수입 요건 `TCA_CSTM_CFRM`, 표준품명 `TCA_STANDARD_ITEM` 은 아래 표 뒤에 더해졌어요. 관계는 `TCA_REQUIRES_CONFIRM`, `TCA_HAS_STANDARD_ITEM` 이에요. [현행 DB 구조](../../03_데이터베이스/현행_DB_구조.md)). 각 Label에는 키 속성의 `NODE KEY` 제약이 있어요([`build_tca_graph.py`](../../../tools/data_pipeline/build_tca_graph.py)의 `NODE_KEYS`). Oracle 컬럼은 소문자 속성이 되고(예: `NOTICE_ENTRY_NO` → `notice_entry_no`) 감사 컬럼은 싣지 않아요.

| Label | 한글 역할 | 키 속성 | 질의가 쓰는 주요 속성 |
|---|---|---|---|
| `TCA_DECISION` | 관세청 품목분류 고시 | `decision_id` | `notice_entry_no`, `item_nm`, `dcsn_ref_no`, `published_on`, `meeting_label`, `agency_nm`, `dcsn_status_cd`, `status_changed_on`, `successor_entry_raw`, `heading_result_cd`, `review_state`, `goods_desc`, `dcsn_reason` |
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
| `TCA_HAS_ITEM` | `TCA_DECISION` → `TCA_DECISION_ITEM` | 결정이 가진 품목 | `same_hs6`, `hs_hierarchy`, `select_decisions` |
| `TCA_IN_HS6` | `TCA_DECISION_ITEM` → `TCA_HS6` | 품목의 HS6 | `same_hs6` |
| `TCA_IN_HS6` | `TCA_TARIFF_CODE` → `TCA_HS6` | 세번 노드의 HS6 | `select_rate_codes` |
| `TCA_DECIDED_AS` | `TCA_DECISION_ITEM` → `TCA_HS_CODE` | 결정된 HS·HSK 코드 | `hs_hierarchy` |
| `TCA_PARENT_OF` | `TCA_HS_CODE` → `TCA_HS_CODE` | 상위 코드 → 하위 코드 | `hs_hierarchy` |
| `TCA_CITES_PRIOR` | `TCA_DECISION` → `TCA_PRIOR_REF` | 결정이 인용한 종전공문 | `reclassification` |
| `TCA_REPLACED_BY` | `TCA_DECISION` → `TCA_DECISION` | 원천에 기록된 후속 결정 | `reclassification` |
| `TCA_CITES_RULE` | `TCA_DECISION` → `TCA_LOC`(`TCA_RULE`) | 결정이 인용한 통칙·주 | `same_rule` |
| `TCA_EVIDENCED_BY` | `TCA_DECISION` → `TCA_LOC` | 결정 원문 위치. 원천 파일 확인에 써요 | 대부분의 결정 조회·탐색 |
| `TCA_OF_DOC` | `TCA_CHUNK` → `TCA_DOC` (`TCA_LOC`·`TCA_PAGE`도 같은 Type) | 청크가 속한 문서 | `select_chunks`, `select_fused_chunks` |
| `TCA_CHUNK_STARTS_AT`, `TCA_CHUNK_ENDS_AT` | `TCA_CHUNK` → `TCA_LOC` | 청크의 첫·끝 위치 | `select_chunks`, `select_fused_chunks`(첫 위치) |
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
| 벡터 인덱스 | `TCA_CHUNK_EMBEDDING`: `TCA_CHUNK.embedding`, 1536차원, 유사도 함수 `cosine`. `select_fused_chunks`가 `db.index.vector.queryNodes`로 써요 |
| 일반 인덱스 | `TCA_DECISION_NOTICE_ENTRY`(`TCA_DECISION.notice_entry_no`), `TCA_HS_CODE_CODE`(`TCA_HS_CODE.hs_code`), `TCA_TARIFF_CODE_CODE`(`TCA_TARIFF_CODE.hs_cd`), `TCA_USAGE_LATEST`(`TCA_USAGE.is_latest`) |

---

다음 문서: [simple_project_graph 데이터 조회 상세설계 (쿼리 상세)](simple_project_graph_데이터_조회_상세설계.md) · 같은 패키지의 [LangGraph 요약 흐름도](simple_project_graph_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md)
