# simple_project 데이터 조회 설계 (Oracle 통합 SQL 실전형)

`simple_project` 패키지의 데이터 조회를 **한눈에** 보는 문서예요. 호출 구조, 실행 순서 전체 표, 초기화와 캐시, 조회 흐름 그림, 사용하는 테이블·그래프 모형을 담았어요. 쿼리마다 언제·목적·입력 값·원문은 [simple_project 데이터 조회 상세설계](simple_project_데이터_조회_상세설계.md)에 있어요.

문서 목차: [쿼리 상세 (상세설계)](simple_project_데이터_조회_상세설계.md) · [종합 안내](../데이터_조회_상세설계.md) · [simple_project LangGraph 요약 흐름도](simple_project_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_project_LangGraph_상세흐름도.md) · [실제 값 실행 쿼리 파일](실행쿼리/) · [실행 결과 파일](실행결과/) · [README](../../README.md) · [Oracle RAG 설계](../Oracle_RAG_설계.md) · [Multi-Agent 설계](../Multi-Agent_설계.md) · [Guardrails·Verification 설계](../Guardrails_Verification_설계.md) · [Oracle 테이블 정의서](../../03_데이터베이스/Oracle_테이블_정의서.md) · [통합 쿼리 전후 비교](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)

## 목차

- [1. 한눈에 보기](#1-한눈에-보기)
- [2. 패키지 개요와 사용 테이블](#2-패키지-개요와-사용-테이블)
- 쿼리 상세 이후: [simple_project 데이터 조회 상세설계](simple_project_데이터_조회_상세설계.md)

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
- 쿼리 원문과 호출 지점은 [상세설계](simple_project_데이터_조회_상세설계.md)에 있어요. 아래 1.1절부터의 호출 수·실측은 후보 트리 도입 전(2026-12-19~22) 기록이에요.

### 1.1 대표 실행 흐름

분류와 관세율을 함께 묻는 질문(예: "마이크 달린 블루투스 이어폰을 한국으로 수입할 때 HS 코드와 관세율")을 기준으로 한 처리 순서예요. **모든 쿼리가 질문마다 도는 것은 아니에요.** 단계 4·7·9의 Python·LLM 처리는 DB 조회가 아니라서 쿼리 사이를 더 합칠 수 없어요. 질문 유형별로 실제 도는 쿼리는 1.2절에 있어요.

| 단계 | 하는 일 | 어디서 | DB 쿼리 | 상세 |
|---:|---|---|---|---|
| 1 | 초기화·검색 데이터 준비: 테이블 확인, 관세 영역·출처 캐시, BM25 색인용 청크·HS 품명 읽기 | Oracle → Python 캐시 (프로세스에서 한 번) | `select_schema_check`, `select_territories`, `select_sources`, `select_chunks`, `select_hs_headings` | [3.1절](simple_project_데이터_조회_상세설계.md#31-초기화-쿼리) |
| 2 | 질문 분석: 수입국, 고시 연번, 검색 문장, 비교 대상, 관세 주제 여부 | LLM (`QuestionAnalysisService`). "HS 번호 + 품명" 직접 관세율 질문은 규칙(`direct_analysis`) | 없음. 직접 관세율 질문만 품명 확인 전에 묶음 A를 `["KOR"]`로 먼저 읽어요 | [1.2절](#12-질문-유형별-분기) |
| 3 | 묶음 A: 사용 판정 행 + 요청 관세 영역의 관세율 원천 파일 | Oracle | `select_plan_bundle` | [3.2.1](simple_project_데이터_조회_상세설계.md#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| 4 | 정책 판정: 허용 원천 파일 ID, 영역별 제한 사유, 실행 계획 | Python (`DataUsagePolicy`, `restrictions`, `make_plan`) | 없음 | [5.1절](simple_project_데이터_조회_상세설계.md#51-이용-정책-필터와-실제-바인드-값) |
| 5 | 질문 임베딩과 Kiwi+BM25 키워드 순위(청크 ID 목록) | 임베딩 API(`text-embedding-3-small`) · Python | 없음 | [5.2절](simple_project_데이터_조회_상세설계.md#52-키워드-bm25-소스) |
| 6 | 묶음 B: 통합 검색 + 근거 결정 고르기 + 결정 원문·번호 항목 | Oracle | `select_search_bundle` (검색어 1개·비교 대상 없음·넓힌 재검색 아님) | [3.2.2](simple_project_데이터_조회_상세설계.md#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| 7 | 근거 문서 조립(`CASE:`·`RULE:`), HS 후보 풀, 세율 조회 대상 HS 선택 | Python · LLM(후보 풀 안에서만 선택) | 없음 | [5.4절](simple_project_데이터_조회_상세설계.md#54-hs-후보-풀과-관세율-대상) |
| 8 | 관세율 조회 (필요할 때만) | Oracle | `select_rates` | [3.2.3](simple_project_데이터_조회_상세설계.md#323-select_rates-관세율) |
| 9 | 답변 작성과 검증 | LLM (`answer_agent`, `verification_agent`) | 없음 | [Guardrails·Verification 설계](../Guardrails_Verification_설계.md) |
| 10 | 요청 끝 정책 재확인: 처리 중 사용 판정이 바뀌었는지 서명 비교 | Oracle → Python | `select_usage_policy` | [3.2.4](simple_project_데이터_조회_상세설계.md#324-select_usage_policy-원천-파일별-사용-판정) |

- 단계 1은 화면 앱이면 시작할 때 `warm_up()`이 미리 하고, CLI면 첫 질문 중 처음 필요할 때 끼어들어요(1.5절).
- 검증 결과가 근거 부족(`insufficient`)이면 Supervisor가 한 번(`MAX_RECOVERY = 1`) 다시 찾아요. 이때는 묶음 B를 쓰지 않고 단계 6을 넓힌 범위의 조건부 쿼리로 바꿔 실행해요(1.2절 "넓힌 재검색").

### 1.2 질문 유형별 분기

초기화가 끝난 뒤 질문 하나에서 실행되는 쿼리예요. 호출 수는 `tests/trade_oracle/test_trade_bundle_queries.py`가 `TradeRepository.select`의 문장 이름을 센 값이고 [소스] 분기와 같아요. **쿼리 수와 DB 왕복 수는 같아요**(묶음 쿼리도 왕복 1회예요).

| 유형 | 조건 | 실행 순서 | 호출 수 (2차 전 → 지금) |
|---|---|---|---:|
| 정형 관세율 | "HS 330499를 한국으로 수입할 때 관세율"처럼 HS 번호와 수입국만 있고 검색이 필요 없어요 | `select_plan_bundle` → `select_rates` → `select_usage_policy` | 5 → **3** |
| 일반 품목분류 | 분류·사례만 묻고 검색어가 1개예요. 질문에 고시 연번이 있어도 같아요 | `select_plan_bundle` → `select_search_bundle` → `select_usage_policy` | 4~5 → **3** |
| 분류 + 관세율 | 분류와 관세율을 함께 물어요(1.1절의 흐름) | `select_plan_bundle` → `select_search_bundle` → `select_rates` → `select_usage_policy` | 7 → **4** |
| 품목 비교 | 비교 대상(`plan.targets`)이 둘 이상이에요 | `select_plan_bundle` → `select_fused_chunks` × (일반 검색어 + 대상 수) → `select_decisions`(대상마다 후보 확인) → (연번이 있으면 `select_decision_ids_by_entry`) → `select_decisions` → (관세가 함께면 `select_rates`) → `select_usage_policy` | 분류만 비교하는 시험 질문 8 → 8. 관세가 함께면 원천 확인 2회가 줄어요 |
| 넓힌 재검색 | 검증이 근거 부족으로 판정해 한 번 다시 찾아요(`wider=True`) | 첫 검색은 위 유형 그대로. 재검색은 `select_fused_chunks`(후보 24) → (연번이 있으면 `select_decision_ids_by_entry`) → `select_decisions`(사례 `MAX_CASES + 3`) → (필요하면 `select_rates`) | 첫 검색 뒤 +2 정도 |
| 정보 부족·정책 제한 | 업무 범위 밖이면 계획 없이 보류. 요청 관세 영역의 사용이 제한되면 그 영역은 세율 조회를 하지 않고 제한 안내를 넣어요. 근거가 하나도 없으면 보류(`policy_restricted` 또는 `insufficient_evidence`) | 범위 밖: `select_plan_bundle`(빈 영역) → `select_usage_policy`. 제한: `select_plan_bundle` → (검색이 있으면 `select_search_bundle`) → `select_usage_policy`. 제한 판정은 묶음 A가 읽은 원천과 Python 정책으로 하며 쿼리가 없어요 | 범위 밖 2. 제한은 검색 여부에 따라 2~3 |

- 질문이 "HS 번호 + 품명" 직접 관세율 형식이면 `direct_analysis`가 품명 확인을 위해 묶음 A를 `["KOR"]`로 먼저 읽고, `select_rates`도 그 자리에서 한 번 실행해요. 이어서 같은 조건의 세율 조회는 `_last_rates`를 재사용해 다시 실행하지 않아요.
- 묶음 A에 없는 관세 영역의 세율을 물을 때만 `select_tariff_artifacts`로 그 영역의 원천을 보충해요. 요청 영역은 계획 단계에서 묶음 A에 넣으므로 보통은 실행되지 않아요.
- 비교 질문과 넓힌 재검색이 묶음 B를 쓰지 않는 이유: 검색어별 순위를 Python `merge_hits`가 다시 합치거나 `matching_hits`가 비교 대상 품명을 결정 원문과 대조해야 해서, 검색과 결정 고르기를 SQL 한 문장에 넣을 수 없어요.
- 규정 단계 `rule_agent` 는 **후보 트리를 만들 때 `select_code_tree` 를 한 번** 부르고, 세트·비교 물품의 단계 판단에서는 `select_heading_sixes`·`select_national_codes` 를 불러요. 호 이름과 부·류의 주 원문은 초기화 때 읽어 둔 품명 행·규정 청크를 써요. `TRADE_RULE_NAVIGATION=0` 이면 끔. 아래 1.4절의 순서·횟수 표는 이 조회들이 더해지기 전의 기준이에요.
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않아요. 출처 표시와 영역 이름은 초기화 쿼리의 캐시를 써요.

### 1.3 호출 구조

```mermaid
flowchart TD
    UI["streamlit_app.py · main.py<br/>answer_trade_question() · warm_up()"]:::ctrl
    CT["TradeController.answer<br/>shared_resources() · build_result 정책 재확인"]:::ctrl
    GI["input_guard · output_guard<br/>DB 조회 없음"]:::guard
    SV["supervisor.decide<br/>다음 Agent 선택 · 재검색 판단 (규칙)"]:::sup
    PL["planner<br/>TradePlannerService.plan · replan"]:::sup
    RA["retrieval_agent<br/>TradeSearchService.find_evidence"]:::agent
    RU["rule_agent<br/>후보 트리·분류 단계<br/>분류 계층 조회"]:::agent
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · verification_agent<br/>이어 묻기 때만 수입 요건 조회"]:::agent
    RP["TradeRepository<br/>select(name, 바인드)"]:::search
    DB[("Oracle<br/>TRADE_COMPLIANCE_ASSISTANT")]:::db
    UI --> CT
    CT -->|"warm_up · 요청 끝 정책 재확인"| RP
    CT --> GI
    GI --> SV
    SV --> PL
    SV --> RA
    SV --> RU
    SV --> DA
    SV --> AN
    PL -->|"select_plan_bundle (묶음 A)<br/>정책 + 관세율 원천"| RP
    RA -->|"select_search_bundle (묶음 B)<br/>(비교·재검색) select_fused_chunks · select_decision_ids_by_entry · select_decisions"| RP
    RU -->|"select_code_tree (후보 트리)<br/>select_heading_sixes · select_national_codes (세트·비교)"| RP
DA -->|"select_rates"| RP
    RP --> DB
    classDef ctrl fill:#e4d7f5,stroke:#7e57c2,color:#2a1052
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#f8d0d0,stroke:#d9534f,color:#4a1010
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 1.4 실행 순서 전체 표

[소스] 기준의 호출 순서예요. **구분**은 요청별(질문마다 항상)과 조건부(질문 내용에 따라)로 나눴어요. 각 쿼리의 상세는 3.2절(주 경로)·3.3절(조건부)에 있어요.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| R-1 | 요청별 | `select_plan_bundle` (묶음 A) | 질문마다 1회. 요청의 첫 DB 조회이며 정책 판정 행과 요청 관세 영역(관세 주제일 때 수입국, 최대 3개)의 관세율 원천을 함께 읽어요. 직접 관세율 질문(R-2)은 `["KOR"]`로 먼저 읽어요 | [3.2.1](simple_project_데이터_조회_상세설계.md#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| R-2 | 조건부 | `select_rates` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때. 원천은 R-1이 읽은 값(`select_tariff_artifacts` 없음) | [3.2.3](simple_project_데이터_조회_상세설계.md#323-select_rates-관세율) |
| R-3 | 조건부 | (쿼리 없음) | 업무 범위 안이고 분석 주제에 관세가 있으며 수입국이 있을 때의 제한 확인은 R-1이 읽은 원천 목록과 정책으로 판정해요 | [3.3.4](simple_project_데이터_조회_상세설계.md#334-select_tariff_artifacts-관세-영역별-관세율-원천-파일) |
| R-4 | 조건부 | `select_search_bundle` (묶음 B) | `plan.search`가 참이고 **검색어가 1개이며 비교 대상이 없고 넓힌 재검색이 아닐 때**. 검색 + 근거 결정 고르기(질문 연번 → 상위 사례 청크의 결정, 최대 `MAX_CASES = 5`) + 결정 원문을 한 번에 읽어요. R-6·R-7은 이 경로에서 실행되지 않아요 | [3.2.2](simple_project_데이터_조회_상세설계.md#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| R-5 | 조건부 | `select_fused_chunks` × 검색어 수 → `select_decisions` (후보 일괄) | 비교 대상(`plan.targets`)이 둘 이상이거나 검색어가 여럿이거나 넓힌 재검색일 때(묶음 B를 쓰지 않는 경로). 검색어는 `plan.queries`. 비교 대상마다 후보 결정 확인 `select_decisions` 1회 | [3.3.1](simple_project_데이터_조회_상세설계.md#331-select_fused_chunks-벡터-검색rrf상위-후보-통합-sql), [3.3.3](simple_project_데이터_조회_상세설계.md#333-select_decisions-결정-원문과-번호-항목-통합-sql) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | R-5 경로(묶음 B를 쓰지 않을 때)에서 질문에 고시 연번이 있을 때 | [3.3.2](simple_project_데이터_조회_상세설계.md#332-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | R-5 경로에서 결정 ID가 하나 이상일 때(연번 + 대상 확인 결정 + 검색 청크의 결정, 최대 `MAX_CASES = 5` + 대상 수) | [3.3.3](simple_project_데이터_조회_상세설계.md#333-select_decisions-결정-원문과-번호-항목-통합-sql) |
| R-8 | 조건부 | `select_rates` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때. 같은 조건이면 `_last_rates`를 재사용. 원천은 R-1이 읽은 값 | [3.2.3](simple_project_데이터_조회_상세설계.md#323-select_rates-관세율) |
| R-9 | 조건부 | R-5~R-8 다시 실행 | 복구 한 번(`MAX_RECOVERY`)만. 넓힌 검색은 후보 24개(`FUSED_TOP_K × 2`), 사례 `MAX_CASES + 3`, 규정 `MAX_RULES + 2`이며 **묶음 B를 쓰지 않고** R-5 경로로 찾아요 | 3.3.1~3.3.4, 3.2.3 |
| R-10 | 요청별 | `select_usage_policy` | 질문마다 1회 (처리 중 정책이 바뀌었는지 서명 비교). 서명·날짜가 바뀌었으면 I-2·I-3 캐시를 지워요 | [3.2.4](simple_project_데이터_조회_상세설계.md#324-select_usage_policy-원천-파일별-사용-판정) |

- 요청의 시작 정책은 R-1(`select_plan_bundle`)이 읽고 요청 끝 재확인(R-10)만 `select_usage_policy`로 읽어요. 두 정책의 서명은 같은 컬럼으로 만들어 비교해요(`USAGE_COLUMNS`). [로그 12-17](1차 통합 전)에는 한 질문에 `select_usage_policy` 2회였어요.
- 질문 하나의 청크 검색+근거 결정 조회는 묶음 B **1회**예요. 비교 질문·넓힌 재검색에서는 `select_fused_chunks`와 `select_decisions`가 따로 실행돼요. 2026-12-20 44문항 비교에서 질문당 DB 호출 평균은 3.59 → 2.11회였어요(1.7절).
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않아요. 출처 표시(`repository.source()`)와 영역 이름(`repository.territories`)은 초기화 쿼리의 캐시를 써요.
- 계획에 따라 거치는 Agent가 달라요. 관세율만 묻는 HS 번호 질문은 R-4~R-7이 없고, 분류만 묻는 질문은 R-2·R-8이 없어요.

### 1.5 초기화 쿼리와 캐시

프로세스에서 한 번 실행하고 결과를 캐시에 둬요. 질문 처리 중에는 캐시를 쓰며, 정책 서명이나 조회 날짜가 바뀔 때만 다시 실행해요. 각 쿼리의 상세는 3.1절에 있어요.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| I-1 | 초기화 | `select_schema_check` | 세션을 처음 열 때 | [3.1.1](simple_project_데이터_조회_상세설계.md#311-select_schema_check-업무-테이블-접근-확인) |
| I-2 | 초기화 | `select_territories` | 처음 접근할 때, 또는 R-10이 캐시를 지운 뒤 다시 접근할 때 | [3.1.2](simple_project_데이터_조회_상세설계.md#312-select_territories-관세-영역-이름) |
| I-3 | 초기화 | `select_sources` | I-2와 같음 | [3.1.3](simple_project_데이터_조회_상세설계.md#313-select_sources-출처-표시-정보) |
| I-4 | 초기화 | `select_plan_bundle` (빈 영역 `[]`) | 화면 앱 시작 때 코퍼스를 만들 정책을 얻으려고 한 번 (CLI는 R-1이 대신함) | [3.2.1](simple_project_데이터_조회_상세설계.md#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| I-5 | 초기화 | `select_chunks` | 코퍼스 캐시가 없거나 키가 다를 때 | [3.1.4](simple_project_데이터_조회_상세설계.md#314-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-6 | 초기화 | `select_hs_headings` | I-5와 같음 | [3.1.5](simple_project_데이터_조회_상세설계.md#315-select_hs_headings-hs6-품명과-상위-호-품명) |

- 화면 앱은 `warm_up()`(`@lru_cache`, 프로세스에서 한 번)이 백그라운드 스레드에서 I-1~I-6을 미리 해요. 이때 코퍼스를 만들 정책을 `select_plan_bundle`(빈 영역)로 한 번 읽어요(I-4). CLI는 `shared_resources()`가 Repository와 Client만 만들고, 각 조회는 첫 질문 중 처음 필요할 때 실행돼요.
- `simple`과 달리 `shared_resources()`가 코퍼스 키를 확인하지 않아요. 키 확인은 요청 중 `corpus`에 처음 접근할 때 요청의 정책 서명으로 해요.

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Oracle 세션 | `TradeRepository._session` | `select_schema_check`(확인용) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | 묶음 A(`plan_bundle`)나 `load_policy()`가 읽은 (정책 서명, 조회 당일)이 이전과 다르면 지우고 다음 접근에서 다시 조회 |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 위와 같음 |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS["oracle"]` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만들어요. 요청의 서비스 객체는 `_corpus`에 잡아 두고 같은 요청 안에서 재사용 |
| 이용 정책 | `TradeSearchService._policy` | `select_plan_bundle`(묶음 A) | 요청 하나(서비스 객체 수명). 요청 끝 `select_usage_policy`는 비교에만 써요 |
| 관세율 원천 | `TradeSearchService._plan_artifacts` | `select_plan_bundle`(묶음 A). 없는 영역만 `select_tariff_artifacts`로 보충 | 요청 하나 |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_rates` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

### 1.6 조회 흐름 그림

질문 하나에서 **검색·근거 결정 조회는 묶음 B 한 번**이에요. Python은 Kiwi+BM25로 사례·규정의 **순위(청크 ID 목록)만** 계산해 JSON 바인드로 넘기고, `select_search_bundle`이 코사인 거리 계산, 두 순위의 RRF 결합, 종류별 상위 12건 선정, 근거 결정 고르기, 결정 원문·번호 항목 조회를 한 번에 해요. 정책과 관세율 원천은 요청 시작의 묶음 A가 한 번에 읽어요.

```mermaid
flowchart LR
    subgraph sgS["Oracle SQL: 읽기 전용 SELECT"]
        QA["select_plan_bundle (묶음 A)<br/>사용 판정 행 + 관세율 원천"]:::search
        Q1["select_chunks<br/>검색 대상 청크 887행<br/>프로세스 시작 시 1회"]:::search
        Q2["select_hs_headings<br/>HS6 품명 5,613행"]:::search
        QB["select_search_bundle (묶음 B)<br/>벡터 검색 · RRF · 상위 12건<br/>근거 결정 고르기 · 결정 원문"]:::search
        Q5["select_rates<br/>관세율 JOIN"]:::search
        QE["select_usage_policy<br/>요청 끝 정책 재확인"]:::search
    end
    subgraph sgP["Python 메모리: Oracle이 아님"]
        P0["DataUsagePolicy<br/>허용 원천 판정 · 영역 제한"]:::search
        P1["Corpus.search_chunks<br/>Kiwi + BM25Okapi<br/>순위(청크 ID 목록)만 계산"]:::search
        P2["Corpus.search_headings<br/>품명 BM25 → HS 후보 풀"]:::search
        P3["decision_cases<br/>CASE: 근거 문서 조립"]:::search
        P4["tariff_document<br/>세번 접두 필터·표 구성"]:::search
    end
    DB[("Oracle<br/>TCA_ 테이블")]:::db
    QA -->|"USAGE 행"| P0
    QA -.->|"TARIFF_ARTIFACT 행 (영역별 원천)"| Q5
    P0 -.->|"허용 원천 ID 바인드"| QB
    P0 -.->|"허용 원천 ID 바인드"| Q5
    Q1 --> P1
    Q2 --> P2
    P1 -->|"BM25 순위 (청크 ID JSON)"| QB
    QB -->|"DECISION 행 (PICK_ORDER 순)"| P3
    P3 -.->|"결정 HS6"| P2
    P2 -.->|"LLM이 고른 HS6"| Q5
    Q5 --> P4
    P0 -.->|"정책 서명 비교"| QE
    QA --- DB
    QB --- DB
    Q5 --- DB
    QE --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

| 처리 | `simple`(기본형) | `simple_project` 1차 후 (12-19) | `simple_project` 지금 (2차 후, 12-20) |
|---|---|---|---|
| 정책·관세율 원천 | `select_usage_policy` + `select_tariff_artifacts` 따로 | 같음(원천 확인이 계획·세율 조회에서 두 번) | 묶음 A `select_plan_bundle` **1회** |
| 청크 검색(벡터·RRF·상위 후보) | `select_chunks_by_vector` 종류별 2회 + Python RRF | `select_fused_chunks` 1회 | 묶음 B에 포함 |
| 근거 결정 고르기 | Python `case_documents` | Python `case_documents` + `select_decision_ids_by_entry` | 묶음 B의 `CASE_PICK` |
| 결정 원문·번호 항목 | `select_decisions` + `select_decision_items` 2회 | `select_decisions` 1회 | 묶음 B에 포함 |
| 비교 대상 품명 확인(`matching_hits`) | 해당 없음 | 후보 전체를 `select_decisions` 1회 | 같음(묶음 B를 쓰지 않는 경로) |

#### 그림 색상 범례

그림의 색상 의미는 프로젝트 문서 공통이에요([README 범례](../../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스(테이블) / 회색 외부 서비스·도구. 점선은 조건부·선택이에요.

### 1.7 최적화 이력과 실측 성능

두 단계는 측정 날짜와 비교 기준이 달라요. **두 표를 합쳐 누적 개선율로 계산하지 않아요.**

**1차 통합 (2026-12-19, `c8d054b`).** 분리 검색 → `select_fused_chunks`, 원문·항목 2회 → `select_decisions` 1회. 44문항 × warm 5회, 임베딩·LLM 제외([전후 비교 2~4절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#3-성능-측정-문항-44건--warm-5회-프록시-벡터-하나를-사례규정에-공통-사용)).

| 항목 | 이전 | 1차 후 |
|---|---:|---:|
| 질문당 DB 호출(청크 검색+결정 조회, 중앙값/평균) | 4 / 4.25 | 2 / 2.25 |
| 문항 합계 시간 중앙값 | 764 ms | 409 ms |
| 비교 질문 `matching_hits` 대상당 호출 평균 · 시간 중앙값 | 7.35회 · 1,110 ms | 1회 · 158 ms |
| 동등성 | | 청크 순위·결정 상세·선택 결정 불일치 0 |

**2차 묶음 (2026-12-20, `12f5fe6`).** 1차 후 `main`의 분리 계획·검색·결정 조회 경로를 개선 전, 묶음 A·B 경로를 개선 후로 삼았어요. 44문항 × 개선 전후 번갈아 3회, 저장 프록시 임베딩, 실제 질문 임베딩·LLM 제외([전후 비교 10.1절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#101-44문항-공통-검색-경로)).

| 항목 | 개선 전 | 개선 후 | 개선율 |
|---|---:|---:|---:|
| DB 호출 평균(회/질문) | 3.59 | 2.11 | 41.2% |
| DB 조회 시간 중앙값 | 489 ms | 309 ms | 36.8% |
| 전체 검색 시간 중앙값 | 499 ms | 318 ms | 36.3% |
| 전체 검색 시간 P95 | 1,650 ms | 1,130 ms | 31.5% |
| 결과 일치 | | 정책·관세 원천, 청크 순서, 선택 결정·원문, 관세율 요약 44/44 | |

- 묶음 전용 실제 DB 통합 테스트 21건 통과, 직접 관세율(L1) 세율 재사용 테스트 144건 통과, 일반 테스트 1,939건 통과·303건 건너뜀·2건 실패(`runsql` 의존, 묶음 이전부터 있던 실패)였어요([전후 비교 9절](../../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#9-2026-12-20-묶음-쿼리-후속-검증)).
- 실제 질문 임베딩과 LLM을 포함한 종단 간 지연, 비교 질문·넓힌 재검색 분기의 성능은 이 집계에 없어요(10.3절).

## 2. 패키지 개요와 사용 테이블

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Oracle **통합 SQL** 기반 RAG(실전형) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../../simple_project/view/streamlit_app.py), CLI [`main.py`](../../../simple_project/main.py) → `answer_trade_question()` → `TradeController.answer` |
| Agent 순서 | `input_guard` → `supervisor` ⇄ `planner` → `retrieval_agent` → `rule_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard`. 질문에 따라 일부만 실행하며(`rule_agent`는 HS 번호 없는 분류·관세 질문에서만, 다시 검색 뒤에는 앞의 경로를 재사용), 근거가 부족하면 `planner`부터 한 번 다시 찾아요(1.4절 R-9) |
| DB 세션 | `TradeRepository` 하나를 프로세스가 공유해요(`create_resources()`의 `lru_cache`). Common `OracleDbSession`, `read_only=True`, `ADMIN` 거부, 접속 계정 확인 |
| 키워드 검색(BM25) | **Python 메모리**(`Corpus`, Kiwi + `BM25Okapi`). 순위(청크 ID 목록)만 만들어 JSON 바인드로 통합 SQL에 넘겨요 |
| 벡터 검색·RRF·상위 후보 | **Oracle SQL 한 문장** `select_fused_chunks`(검색어마다 1회, 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)·해석 규정을 함께 처리) |
| 결정 원문·품목 | **Oracle SQL 한 문장** `select_decisions`(번호 항목을 `JSON_ARRAYAGG`로 같은 행에 반환). 비교 질문의 후보 확인(`matching_hits`)도 이 문장을 대상당 1회 써요 |
| 관세율 | SQL `select_rates`(JOIN, 날짜·협정 조건은 `WHERE`). FTA는 조회 뒤 한미 FTA만 남김 |
| 결정 사이 관계 탐색 | **없음** |
| 검증 | `verification_agent`와 입출력 Guardrails는 DB를 조회하지 않아요 |
| LLM 역할 | 질문 분석, 재검색 검색어 작성, 규정 단계(류 고르기, 주·호·갈림 질문), HS 후보 선택(후보 풀 안에서만), 답변 작성·검증, 이어서 답할 때 입력창 말 나누기(입력이 있을 때만). **LLM은 SQL을 만들지 않고** 고정 문장에 값만 바인드해요 |
| 연결되지 않은 코드 | `advanced_search_service.py`는 질문 처리 경로에 연결되지 않았어요(`technique` 인자를 주면 `NotImplementedError`) |

### 2.1 사용 테이블과 역할

실행 경로의 SQL 11개가 읽는 업무 테이블 17개와 데이터 사전 1개(`ALL_TABLES`)예요. 업무 테이블은 모두 스키마 `TRADE_COMPLIANCE_ASSISTANT` 소유이며 앱은 읽기 전용으로 접근해요. PK는 현행 스키마 기준이에요.

| 테이블 | 한글 역할 | PK | 이 조회에서 쓰는 주요 컬럼 |
|---|---|---|---|
| `TCA_DOC` | 문서(결정 고시 전문, 관세율표 해석 규정) | `DOC_ID` | `DOC_KIND`(`CLASSIFICATION_DECISION`·`CLASSIFICATION_RULE`), `DATA_SOURCE_ID`, `CANONICAL_URL`, `EXTRACTED_BODY`(CLOB) |
| `TCA_DOC_LOC` | 문서 안의 위치(연번·조문 단위) | `DOC_ID, LOC_NO` | `LOC_KIND`, `PARENT_LOC_NO`, `START_OFFSET`, `END_OFFSET`, `SOURCE_LOCATOR`, `SOURCE_ARTIFACT_ID` |
| `TCA_DOC_SEM_CHUNK` | **검색 단위 청크와 임베딩** | `DOC_ID, SEM_CHUNK_NO` | `FIRST_LOC_NO`, `LAST_LOC_NO`, `START_OFFSET`, `CHUNK_BODY`, `EMBEDDING`(VECTOR 1536, FLOAT32) |
| `TCA_CLSF_DCSN` | 관세청 품목분류 고시 | `CLSF_DCSN_ID` | `NOTICE_ENTRY_NO`(고시 연번), `ITEM_NM`, `DCSN_REF_NO`, `PUBLISHED_ON`, `DCSN_STATUS_CD`, `SUCCESSOR_ENTRY_RAW`, `GOODS_DESC`, `DCSN_REASON`, `REVIEW_STATE` |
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

**문서·결정 조회(`select_chunks`, `select_fused_chunks`, `select_decisions`)**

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

- `TCA_DOC_LOC`은 `select_chunks`에서 세 번 쓰여요. 청크의 **첫 위치**(`FIRST_LOC_NO`), **끝 위치**(`LAST_LOC_NO`), 청크가 속한 **최상위 단위**(`LOC_KIND`가 `SECTION`·`ARTICLE`이고 `PARENT_LOC_NO`가 없으며 청크 `START_OFFSET`을 포함하는 위치)예요. 최상위 위치가 결정 연번 단위이면 `TCA_CLSF_DCSN_EVD`(`EVD_ROLE = 'DECISION_TEXT'`)로 결정 ID를 얻어요(점선).
- `select_fused_chunks`는 청크·문서·첫 위치만 이어요(문서 종류와 허용 원천 확인용). `select_decisions`는 결정·근거 위치·문서를 잇고 `TCA_CLSF_DCSN_ITEM`을 스칼라 서브쿼리로 읽어요.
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

다음 문서: [simple_project 데이터 조회 상세설계 (쿼리 상세)](simple_project_데이터_조회_상세설계.md) · 같은 패키지의 [LangGraph 요약 흐름도](simple_project_LangGraph_요약흐름도.md) · [LangGraph 상세 흐름도](simple_project_LangGraph_상세흐름도.md)
