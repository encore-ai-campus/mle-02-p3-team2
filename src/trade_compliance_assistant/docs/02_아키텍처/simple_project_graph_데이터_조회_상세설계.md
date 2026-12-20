# simple_project_graph 데이터 조회 상세설계 (Neo4j 통합 Cypher 실전형)

`simple_project_graph` 패키지가 질문 하나를 처리할 때 **어떤 Cypher를, 어떤 순서로, 어떤 조건과 값으로 실행하는지**를 최종 소스 기준으로 설명한다. 이 패키지는 Neo4j 위에서 검색·근거 결정·관계 탐색을 묶음 Cypher로 처리하는 **실전형 GraphRAG**다. 질문 하나에서 데이터를 많이 읽는 큰 쿼리는 묶음 A `select_plan_bundle`(정책 + 관세율 원천), 묶음 B `select_search_bundle`(검색 + 근거 결정 고르기 + 결정 원문), 묶음 D `select_graph_bundle`(관계 탐색 4종 + 새 결정 고르기 + 결정 원문), 관세율 `select_rate_codes`이고, 요청 끝에 정책 확인 `select_usage_policy`가 한 번 더 돈다. 질문 유형에 따라 필요 없는 쿼리는 건너뛴다(1.2절). 네 패키지의 간략한 비교는 [데이터 조회 상세설계 종합 안내](데이터_조회_상세설계.md)에 있다.

문서 목차: [종합 안내](데이터_조회_상세설계.md) · [실제 값 실행 쿼리 파일](실행쿼리/simple_project_graph/) · [README](../README.md) · [Neo4j GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)

> **최적화 이력.** 1차(2026-12-19, `c8d054b`)에서 벡터 인덱스 검색·RRF·상위 후보 선정을 Cypher 한 문장(`select_fused_chunks`)으로, 결정 원문과 번호 항목을 한 문장(`select_decisions`)으로 합쳤다. 2차(2026-12-20, `a4c9d2d`)에서 정책·관세율 원천을 묶음 A로, 검색·근거 결정 고르기·결정 원문을 묶음 B로, 관계 탐색 4종과 도착 결정 원문을 묶음 D로 합쳤다. 두 단계의 실측은 따로 쟀으며 합산하지 않는다(1.7절).

> 쿼리마다 **실행 순서 → 실행 시점·조건 → 호출 클래스·메서드 → 조회 목적 → 입력 파라미터 → 파라미터 Cypher 원문 → 복사 실행용 쿼리 → 반환 구조 → 실제 실행 결과 → 다음 단계로 넘기는 값** 순서로 적었다. 파라미터 Cypher 원문은 `simple_project_graph/repository/trade_repository.cypher`의 해당 문장을 주석까지 그대로 옮겼다. 복사 실행용 쿼리는 [실행쿼리/simple_project_graph](실행쿼리/simple_project_graph/)의 파일이다.

## 목차

- [1. 한눈에 보기](#1-한눈에-보기)
- [2. 패키지 개요와 그래프 모형](#2-패키지-개요와-그래프-모형)
- [3. 쿼리 상세](#3-쿼리-상세)
- [4. 실제 값을 넣은 실행 쿼리](#4-실제-값을-넣은-실행-쿼리)
- [5. Python 처리와 데이터 전달](#5-python-처리와-데이터-전달)
- [6. 대표 질문으로 보는 조회 흐름](#6-대표-질문으로-보는-조회-흐름)
- [7. 현재 구현의 한계](#7-현재-구현의-한계)
- [8. 근거 표기와 검증](#8-근거-표기와-검증)
- [9. 관련 문서](#9-관련-문서)

## 1. 한눈에 보기

### 1.1 대표 실행 흐름

분류와 관세율을 함께 묻고 관계 탐색도 필요한 질문을 기준으로 한 처리 순서다. **모든 쿼리가 질문마다 도는 것은 아니다.** 묶음 D는 계획에 관계 탐색이 있을 때만, 관세율 조회는 관세율이 필요할 때만 실행된다. 질문 유형별로 실제 도는 쿼리는 1.2절에 있다.

| 단계 | 하는 일 | 어디서 | DB 쿼리 | 상세 |
|---:|---|---|---|---|
| 1 | 초기화·검색 데이터 준비: 관세 영역·출처 캐시, BM25 색인용 청크·HS 품명 읽기 | Neo4j → Python 캐시 (프로세스에서 한 번) | `select_territories`, `select_sources`, `select_chunks`, `select_hs_headings` | [3.1절](#31-초기화-쿼리) |
| 2 | 질문 분석: 수입국, 고시 연번, 검색 문장, 비교 대상, 관계 탐색 종류 | LLM. "HS 번호 + 품명" 직접 관세율 질문은 규칙(`direct_analysis`) | 없음. 직접 관세율 질문만 묶음 A를 `["KOR"]`로 먼저 읽는다 | [1.2절](#12-질문-유형별-분기) |
| 3 | 묶음 A: 사용 판정 행 + 요청 관세 영역의 관세율 원천 | Neo4j | `select_plan_bundle` | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| 4 | 정책 판정: 허용 원천, 영역별 제한, 실행 계획(`plan.graph` 포함) | Python | 없음 | [5.1절](#51-이용-정책-필터와-파라미터) |
| 5 | 질문 임베딩과 Kiwi+BM25 키워드 순위 | 임베딩 API · Python | 없음 | [5.2절](#52-키워드-bm25-소스) |
| 6 | 묶음 B: 통합 검색 + 근거 결정 고르기 + 결정 원문 | Neo4j | `select_search_bundle` (검색어 1개·비교 대상 없음·넓힌 재검색 아님) | [3.2.2](#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| 7 | 근거 문서 조립과 관계 탐색 시작 노드 선정(질문 연번, 없으면 앞 사례 3건의 연번·HS, 질문의 규정·HS 코드) | Python | 없음 | [5.4절](#54-관계-탐색의-시작-노드-선정) |
| 8 | 묶음 D: 관계 탐색 4종 + 허용 경로만 남기기 + 새 결정 고르기 + 결정 원문 (필요할 때만) | Neo4j | `select_graph_bundle` | [3.2.3](#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| 9 | HS 후보 선택 뒤 관세율 JSON 조회 (필요할 때만) | LLM(후보 풀 안에서만) · Neo4j | `select_rate_codes` | [3.2.4](#324-select_rate_codes-관세율-json-읽기) |
| 10 | 관세율 JSON 해석: 유효기간·협정·원산지 조건 판정, 세율 행 풀기 | Python | 없음 | [5.5절](#55-관세율-json-해석과-날짜조건-판정) |
| 11 | 답변 작성과 검증 | LLM | 없음 | [Guardrails·Verification 설계](Guardrails_Verification_설계.md) |
| 12 | 요청 끝 정책 재확인 | Neo4j → Python | `select_usage_policy` | [3.2.5](#325-select_usage_policy-원천-파일별-사용-판정) |

- 단계 1은 화면 앱이면 시작할 때 `warm_up()`이 미리 하고, CLI면 첫 질문 중 처음 필요할 때 끼어든다(1.5절). Neo4j는 세션을 열 때 확인 쿼리가 없다.
- 검증이 근거 부족이면 한 번(`MAX_RECOVERY = 1`) 다시 찾는다. 넓힌 재검색은 묶음 B 대신 3.3절의 쿼리를 쓰고, 관계 탐색은 묶음 D를 다시 부른다. 관계 탐색이 정책으로 제한(`RESTRICTED`)되었으면 다시 찾지 않는다.

### 1.2 질문 유형별 분기

초기화가 끝난 뒤 질문 하나에서 실행되는 Cypher다. 호출 수는 `tests/trade_oracle/test_trade_graph_bundle_queries.py` 등 단위 시험이 `TradeRepository.select`의 문장 이름을 센 값이다. **쿼리 수와 DB 왕복 수는 같다.**

| 유형 | 조건 | 실행 순서 | 호출 수 (2차 전 → 지금) |
|---|---|---|---:|
| 정형 관세율 | HS 번호와 수입국만 있고 검색이 필요 없다 | `select_plan_bundle` → `select_rate_codes` → `select_usage_policy` | 5 → **3** |
| 일반 품목분류 | 분류·사례만 묻고 검색어가 1개다 | `select_plan_bundle` → `select_search_bundle` → `select_usage_policy` | 4~5 → **3** |
| 분류 + 관세율 | 분류와 관세율을 함께 묻는다 | `select_plan_bundle` → `select_search_bundle` → `select_rate_codes` → `select_usage_policy` | 7 → **4** |
| 그래프 관계 탐색 | `plan.graph`에 탐색 이름이 있다(예: "연번 563과 같은 번호로 결정된 다른 사례") | `select_plan_bundle` → `select_search_bundle` → `select_graph_bundle` → (관세가 함께면 `select_rate_codes`) → `select_usage_policy` | 탐색 부분 평균 2.55 → **1** (4문항 × 5회) |
| 품목 비교 | 비교 대상이 둘 이상이다 | `select_plan_bundle` → `select_fused_chunks` × (일반 검색어 + 대상 수) → `select_decisions`(대상마다 후보 확인) → (연번이 있으면 `select_decision_ids_by_entry`) → `select_decisions` → (관세가 함께면 `select_rate_codes`) → `select_usage_policy` | 분류만 비교하는 시험 질문 8 → 8 |
| 넓힌 재검색 | 검증이 근거 부족으로 판정해 한 번 다시 찾는다 | 재검색은 `select_fused_chunks`(후보 24) → (연번) `select_decision_ids_by_entry` → `select_decisions`, 관계 탐색이 있으면 `select_graph_bundle` 다시 | 첫 검색 뒤 +2 정도 |
| 정보 부족·정책 제한 | 업무 범위 밖이면 계획 없이 보류. 관세 영역이 제한되면 세율 조회 없이 제한 안내. 결정 원천이 허용되지 않으면 관계 탐색은 호출하지 않고 `RESTRICTED` | 범위 밖: `select_plan_bundle`(빈 영역) → `select_usage_policy`. 제한: 묶음 A가 읽은 원천과 Python 정책으로 판정하며 쿼리가 없다 | 범위 밖 2 |

- 질문이 "HS 번호 + 품명" 직접 관세율 형식이면 `direct_analysis`가 묶음 A를 `["KOR"]`로 먼저 읽고 `select_rate_codes`도 그 자리에서 한 번 실행한다. 이어서 같은 조건의 세율 조회는 `_last_rates`를 재사용한다.
- 묶음 A에 없는 관세 영역만 `select_tariff_artifacts`로 보충한다.
- 비교 질문과 넓힌 재검색이 묶음 B를 쓰지 않는 이유는 `simple_project`와 같다(검색어별 순위 재결합과 비교 대상 품명 대조가 Python에 있다).
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않는다. 관계 탐색 경로 텍스트와 관계 설명은 Python이 묶음 D 결과로 만든다(5.4절).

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
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · verification_agent<br/>DB 조회 없음"]:::agent
    RP["TradeRepository<br/>select · graph_bundle · execute_read"]:::search
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    UI --> CT
    CT -->|"warm_up · 요청 끝 정책 재확인"| RP
    CT --> GI
    GI --> SV
    SV --> PL
    SV --> RA
    SV --> GA
    SV --> DA
    SV --> AN
    PL -->|"select_plan_bundle (묶음 A)<br/>정책 + 관세율 원천"| RP
    RA -->|"select_search_bundle (묶음 B)<br/>(비교·재검색) select_fused_chunks · select_decision_ids_by_entry · select_decisions"| RP
    GA -->|"select_graph_bundle (묶음 D)<br/>관계 탐색 4종 + 도착 결정 원문"| RP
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

[소스] 기준의 호출 순서다. **구분**은 초기화(프로세스에서 한 번 또는 캐시가 무효일 때), 요청별(질문마다 항상), 조건부(질문 내용에 따라)로 나눴다. Neo4j는 세션을 열 때 확인 쿼리가 없고, 화면이 그려질 때마다 실행하는 조회도 없다.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| I-1 | 초기화 | `select_territories` | 처음 접근할 때, 또는 R-12가 캐시를 지운 뒤 다시 접근할 때 | [3.1.1](#311-select_territories-관세-영역-이름) |
| I-2 | 초기화 | `select_sources` | I-1과 같음 | [3.1.2](#312-select_sources-출처-표시-정보) |
| I-3 | 초기화 | `select_plan_bundle` (빈 영역 `[]`) | 화면 앱 시작 때 코퍼스를 만들 정책을 얻으려고 한 번 (CLI는 R-1이 대신함) | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| I-4 | 초기화 | `select_chunks` | 코퍼스 캐시가 없거나 키가 다를 때 | [3.1.3](#313-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-5 | 초기화 | `select_hs_headings` | I-4와 같음 | [3.1.4](#314-select_hs_headings-hs6-품명과-상위-호-품명) |
| R-1 | 요청별 | `select_plan_bundle` (묶음 A) | 질문마다 1회. 요청의 첫 DB 조회이며 정책 판정 행과 요청 관세 영역(관세 주제일 때 수입국, 최대 3개)의 관세율 원천을 함께 읽는다. 직접 관세율 질문(R-2)은 `["KOR"]`로 먼저 읽는다 | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| R-2 | 조건부 | `select_rate_codes` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때. 원천은 R-1이 읽은 값(`select_tariff_artifacts` 없음) | [3.2.4](#324-select_rate_codes-관세율-json-읽기) |
| R-3 | 조건부 | (쿼리 없음) | 업무 범위 안이고 분석 주제에 관세가 있으며 수입국이 있을 때의 제한 확인은 R-1이 읽은 원천 목록과 정책으로 판정한다 | [3.3.4](#334-select_tariff_artifacts-영역별-관세율-원천-파일) |
| R-4 | 조건부 | `select_search_bundle` (묶음 B) | `plan.search`가 참이고(관계 탐색 질문도 대부분 참) **검색어가 1개이며 비교 대상이 없고 넓힌 재검색이 아닐 때**. 검색 + 근거 결정 고르기(질문 연번 → 상위 사례 청크의 결정, 최대 `MAX_CASES = 5`) + 결정 원문을 한 번에 읽는다. R-6·R-7은 이 경로에서 실행되지 않는다 | [3.2.2](#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| R-5 | 조건부 | `select_fused_chunks` × 검색어 수 → `select_decisions` (후보 일괄) | 비교 대상이 둘 이상이거나 검색어가 여럿이거나 넓힌 재검색일 때(묶음 B를 쓰지 않는 경로). 비교 대상마다 후보 결정 확인 `select_decisions` 1회 | [3.3.1](#331-select_fused_chunks-벡터-검색rrf상위-후보-통합-cypher), [3.3.3](#333-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | R-5 경로(묶음 B를 쓰지 않을 때)에서 질문에 고시 연번이 있을 때 | [3.3.2](#332-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | R-5 경로에서 결정 ID가 하나 이상일 때(최대 `MAX_CASES = 5` + 대상 수) | [3.3.3](#333-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-8 | 조건부 | `select_graph_bundle` (묶음 D) | `plan.graph`에 탐색 이름이 있고, 허용된 결정 원천이 있을 때. 탐색 종류가 몇 개든 **1회**이며 새 결정(최대 `MAX_GRAPH_CASES = 4`) 고르기와 원문 조회까지 이 안에서 한다. 시작값이 없는 탐색은 빈 시작값으로 보내 0행이 되고 추적에 "건너뜀"으로 남는다 | [3.2.3](#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| R-9 | (R-8에 포함) | — | 이전에는 탐색 경로의 도착 결정을 `select_decisions`로 따로 읽었으나 묶음 D가 같은 호출 안에서 읽는다 | [3.2.3](#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| R-10 | 조건부 | `select_rate_codes` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때. 같은 조건이면 `_last_rates`를 재사용. 원천은 R-1이 읽은 값 | [3.2.4](#324-select_rate_codes-관세율-json-읽기) |
| R-11 | 조건부 | R-5~R-10 다시 실행 | 복구 한 번만. 넓힌 재검색은 묶음 B가 아니라 R-5 경로로 찾고, 관계 탐색은 묶음 D를 다시 부른다. 검증 판정이 근거 부족이어도 관계 탐색이 정책으로 제한(`RESTRICTED`)되었으면 다시 찾지 않고 끝낸다 | 3.3.1~3.3.4, 3.2.3·3.2.4 |
| R-12 | 요청별 | `select_usage_policy` | 질문마다 (정책 서명 비교). 서명·날짜가 바뀌었으면 I-1·I-2 캐시를 지운다 | [3.2.5](#325-select_usage_policy-원천-파일별-사용-판정) |

- 요청의 시작 정책은 R-1(`select_plan_bundle`)이 읽고 요청 끝 재확인(R-12)만 `select_usage_policy`로 읽는다. 두 정책의 서명은 같은 키로 만들어 비교한다. 1차 통합 전 기록에서는 한 질문에 2회였다.
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않는다. 관계 탐색 경로 텍스트·관계 설명은 Python이 Cypher 결과로 만든다(5.4절).

### 1.5 초기화와 캐시

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Neo4j Driver·Mapper | `TradeRepository._session` (`Neo4jDbSession`) | 없음(Driver 생성) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | 묶음 A(`plan_bundle`)나 `load_policy()`가 읽은 (정책 서명, 조회 당일)이 이전과 다르면 지우고 다음 접근에서 다시 조회 |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 위와 같음 |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만든다 |
| 이용 정책 | `TradeSearchService._policy` | `select_plan_bundle`(묶음 A) | 요청 하나. 요청 끝 `select_usage_policy`는 비교에만 쓴다 |
| 관세율 원천 파일 | `TradeSearchService._plan_artifacts` | `select_plan_bundle`(요청 영역), 없는 영역만 `select_tariff_artifacts` | 요청 하나 |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_rate_codes` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

- 화면 앱은 `warm_up()`(프로세스에서 한 번)이 백그라운드 스레드에서 I-1~I-5를 미리 한다. 이때 코퍼스를 만들 정책을 `select_plan_bundle`(빈 영역)로 한 번 읽는다(I-3). CLI는 `shared_resources()`가 Repository와 Client만 만들고, 각 조회는 요청 중 처음 필요할 때 실행된다.
- `graph_agent`는 `retrieval_agent`가 만든 결정 사례(`evidence`)와 요청의 정책 객체를 그대로 쓴다. 탐색 결과 결정의 원문은 같은 Neo4j에서 현재 정책으로 묶음 D 안에서 함께 읽는다(R-8).

### 1.6 조회 흐름 그림

질문 하나에서 **검색·근거 결정 조회는 묶음 B 한 번, 관계 탐색은 묶음 D 한 번**이다. Python은 Kiwi+BM25로 사례·규정의 순위(청크 ID 목록)만 계산해 목록 파라미터로 넘기고, 벡터 인덱스 검색·RRF·상위 후보·근거 결정 고르기·결정 원문은 묶음 B가 한다. 관계 탐색 4종과 새 결정 고르기·원문은 묶음 D가 한다.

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

그림의 색상 의미는 프로젝트 문서 공통이다([README 범례](../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스(노드) / 회색 외부 서비스·도구. 점선은 조건부·선택이다. 관계 탐색 그림(3.11~3.14)에는 **hop 거리 색상**을 추가로 쓴다.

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
| **hop** | **관계(relationship) 하나를 통과하는 것**. `(A)-[:R1]->(B)`는 1-hop, `(A)-[:R1]->(B)<-[:R1]-(C)`는 2-hop이다. 실제 구현된 Cypher의 관계 경로로만 센다 |
| **검색 단계** | 질문 처리의 순서(임베딩, 벡터 검색, BM25, RRF, 원문 조회, 세율 조회 등). 벡터 인덱스 조회(`db.index.vector.queryNodes`)와 BM25, RRF는 관계를 따라가지 않으므로 hop이 아니다 |
| **BM25·RRF 실행 위치** | BM25는 **Python 메모리**(Kiwi+BM25)다. 한 검색어의 RRF는 Cypher(묶음 B·`select_fused_chunks`의 `RRF_RANKING`)가, 검색어가 여럿일 때의 재결합은 Python `merge_hits`가 계산한다 |

### 1.7 최적화 이력과 실측 성능

두 단계는 측정 날짜와 비교 기준이 다르다. **두 표를 합쳐 누적 개선율로 계산하지 않는다.**

**1차 통합 (2026-12-19, `c8d054b`).** 44문항 × warm 5회, 임베딩·LLM 제외([전후 비교 3절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#3-성능-측정-문항-44건--warm-5회-프록시-벡터-하나를-사례규정에-공통-사용)).

| 항목 | 이전 | 1차 후 |
|---|---:|---:|
| 질문당 DB 호출(청크 검색+결정 조회, 중앙값/평균) | 4 / 4.34 | 2 / 2.34 |
| 문항 합계 시간 중앙값 | 1,423 ms | 718 ms |
| 비교 질문 `matching_hits` 대상당 호출 평균 · 시간 중앙값 | 7.35회 · 2,353 ms | 1회 · 309 ms |

**2차 묶음 (2026-12-20, `a4c9d2d`).** 1차 후 `main`의 분리 경로를 개선 전, 묶음 A·B 경로를 개선 후로 삼아 44문항 × 번갈아 3회, 저장 프록시 임베딩으로 쟀다([전후 비교 10.1절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#101-44문항-공통-검색-경로)).

| 항목 | 개선 전 | 개선 후 | 개선율 |
|---|---:|---:|---:|
| DB 호출 평균(회/질문) | 3.59 | 2.11 | 41.2% |
| DB 조회 시간 중앙값 | 915 ms | 607 ms | 33.6% |
| 전체 검색 시간 중앙값 | 922 ms | 616 ms | 33.2% |
| 전체 검색 시간 P95 | 1,938 ms | 1,021 ms | 47.3% |
| 결과 일치 | | 정책·관세 원천, 청크 순서, 선택 결정·원문, 관세율 요약 44/44 | |

**묶음 D (2026-12-20, 보조 측정).** 그래프 탐색 유형이 있는 4문항(`E1-G-01`~`E1-G-04`) × 5회([전후 비교 10.2절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#102-그래프-관계-탐색-경로)).

| 항목 | 묶음 전 | 묶음 후 |
|---|---:|---:|
| 탐색 Neo4j 호출 평균 | 2.55 | 1 |
| 시간 평균 / 중앙값 / P95 | 935.53 / 1,011.68 / 1,527.60 ms (2026-12-19 저장 기준값) | DB 434.80 / 306.58 / 1,125.33 ms, 전체 436.09 / 308.12 / 1,126.13 ms |
| 경로·도착 결정 일치 | | 20/20 |

- 묶음 D의 묶음 전 시간은 저장된 2026-12-19 기준값이라 같은 시각의 교대 비교가 아니다. 개선율로 단정하지 않고 참고 값으로만 본다.
- 묶음 전용 실제 DB 통합 테스트 21건 통과, 직접 관세율(L1) 세율 재사용 테스트 144건 통과, 일반 테스트 1,939건 통과·303건 건너뜀·2건 실패(`runsql` 의존, 묶음 이전부터 있던 실패)였다([전후 비교 9절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#9-2026-12-20-묶음-쿼리-후속-검증)).
- 실제 질문 임베딩과 LLM을 포함한 종단 간 지연, 비교 질문·넓힌 재검색 분기의 성능은 이 집계에 없다.

## 2. 패키지 개요와 그래프 모형

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Neo4j **통합 Cypher** 기반 GraphRAG(실전형) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../simple_project_graph/view/streamlit_app.py), CLI [`main.py`](../../simple_project_graph/main.py) → `answer_trade_graph_question()` → `TradeGraphController.answer` |
| Agent 순서 | `input_guard` → `supervisor` ⇄ `planner` → `retrieval_agent` → `graph_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard`. 질문에 따라 일부만 실행하며, 근거가 부족하면 `planner`부터 한 번 다시 찾는다(1.4절 R-11) |
| DB 연결 | `TradeRepository` 하나를 프로세스가 공유한다(`create_resources()`의 `lru_cache`). Neo4j Driver(연결 풀), 모든 조회는 `READ` 접근 모드의 `execute_read` |
| 키워드 검색(BM25) | **Python 메모리**. 순위(청크 ID 목록)만 만들어 목록 바인드로 통합 Cypher에 넘긴다 |
| 벡터 검색·RRF·상위 후보 | **Neo4j Cypher 한 문장** `select_fused_chunks`(검색어마다 1회, 벡터 인덱스 `TCA_CHUNK_EMBEDDING`, 결정 사례·해석 규정을 함께 처리) |
| 결정 원문·품목 | **Cypher 한 문장** `select_decisions`(번호 항목을 `collect`로 같은 행에 반환). 비교 질문의 후보 확인(`matching_hits`)과 관계 탐색 결과의 원문 조회도 이 문장을 쓴다 |
| 관계 탐색 | **고정 관계 탐색 4종**(`reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy`)을 `select_graph_bundle` 한 문장의 `UNION ALL` 갈래로 묶었다(`TradeRepository.graph_bundle`). 계획에 없는 탐색은 0행이다 |
| 관세율 | Cypher `select_rate_codes`가 JSON 속성을 읽고 **Python**이 날짜·협정 조건을 판정 |
| 검증 | `verification_agent`와 입출력 Guardrails는 DB를 조회하지 않는다 |
| LLM 역할 | 질문 분석, 재검색 검색어 작성, HS 후보 선택(후보 풀 안에서만), 답변 작성·검증. **LLM은 Cypher를 만들지 않고** 고정 문장에 값만 넣는다. 관계 탐색의 시작 노드도 코드 규칙이 정한다 |
| 연결되지 않은 코드 | `advanced_search_service.py`는 질문 처리 경로에 연결되지 않았다 |

### 2.1 노드 Label과 역할

Label 17개와 보조 Label이 있다. 각 Label에는 키 속성의 `NODE KEY` 제약이 있다([`build_tca_graph.py`](../../tools/data_pipeline/build_tca_graph.py)의 `NODE_KEYS`). Oracle 컬럼은 소문자 속성이 되고(예: `NOTICE_ENTRY_NO` → `notice_entry_no`) 감사 컬럼은 싣지 않는다.

| Label | 한글 역할 | 키 속성 | 질의가 쓰는 주요 속성 |
|---|---|---|---|
| `TCA_DECISION` | 품목분류 결정 사례 | `decision_id` | `notice_entry_no`, `item_nm`, `dcsn_ref_no`, `published_on`, `meeting_label`, `agency_nm`, `dcsn_status_cd`, `status_changed_on`, `successor_entry_raw`, `heading_result_cd`, `review_state`, `goods_desc`, `dcsn_reason` |
| `TCA_DECISION_ITEM` | 결정 품목·HS 번호 | `item_key` | `item_no`, `cd_role_cd`(`PREVIOUS`·`DECIDED`), `hs_cd_raw`, `hs6_cd`, `current_match_cd` |
| `TCA_HS6` | HS 6자리 | `hs6_code` | `hs6_code` |
| `TCA_HS_CODE` | HS·HSK 코드(4·5·6·10자리 계층) | `hs_code_key` | `hs_code`, `level`, `scheme_cd`, `nm_ko`, `nm_en`, `source_artifact_id` |
| `TCA_HS_EDITION` | HS 판본 | `edition_ref` | `scheme_cd`, `edition_label`, `valid_start_date`, `valid_end_date` |
| `TCA_PRIOR_REF` | 종전공문 번호 | `ref_key` | `ref_key` |
| `TCA_LOC` (+ `TCA_RULE`) | 문서 위치. 해석 규정 위치에는 보조 Label `TCA_RULE`이 붙는다 | `location_key` | `doc_id`, `loc_kind`, `parent_loc_no`, `start_offset`, `end_offset`, `source_locator`, `source_artifact_id`, `body` |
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

모든 노드에는 공통 Label `TCA_NODE`와 `model_version`·`load_batch` 속성이 있다. 세율은 세율 한 줄마다 노드를 만들지 않고 `TCA_TARIFF_CODE.rates_json`(JSON 문자열)에 모았다.

### 2.2 관계 Type과 방향

관계 Type 25종 중 **질의가 쓰는 것은 15종**이다. 방향은 `(시작)-[관계]->(끝)`이다.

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
| `TCA_EVIDENCED_BY` | `TCA_DECISION` → `TCA_LOC` | 결정 원문 위치. 원천 파일 확인에 쓴다 | 대부분의 결정 조회·탐색 |
| `TCA_OF_DOC` | `TCA_CHUNK` → `TCA_DOC` (`TCA_LOC`·`TCA_PAGE`도 같은 Type) | 청크가 속한 문서 | `select_chunks`, `select_fused_chunks` |
| `TCA_CHUNK_STARTS_AT`, `TCA_CHUNK_ENDS_AT` | `TCA_CHUNK` → `TCA_LOC` | 청크의 첫·끝 위치 | `select_chunks`, `select_fused_chunks`(첫 위치) |
| `TCA_IN_EDITION` | `TCA_HS_CODE` → `TCA_HS_EDITION` | 코드가 속한 판본 | `select_hs_headings` |
| `TCA_RATE_FOR` | `TCA_TARIFF_CODE` → `TCA_HS_CODE` | 세번의 품명 노드 | `select_rate_codes` |
| `TCA_HAS_USAGE` | `TCA_ARTIFACT` → `TCA_USAGE` | 원천 파일의 사용 판정 | `select_usage_policy`, `select_tariff_artifacts` |
| `TCA_FROM_SOURCE` | `TCA_ARTIFACT`·`TCA_DOC`·`TCA_DECISION` → `TCA_SOURCE` | 제공 출처 | 여러 문장 |

**적재만 하고 현재 질의가 쓰지 않는 관계 10종:** `TCA_CONTAINED_IN`, `TCA_HAS_COUNTRY`, `TCA_EDITION_OF`, `TCA_FROM_ARTIFACT`, `TCA_IN_TARIFF_SET`, `TCA_IMPORT_INTO`, `TCA_PREVIOUSLY_AS`, `TCA_DECIDED_IN`, `TCA_ON_PAGE`, `TCA_PART_OF`. 예를 들어 세율 조회는 `TCA_IN_TARIFF_SET` 관계를 따라가지 않고 `tariff_set_key` 속성으로 `TCA_TARIFF_CODE`를 매칭한다.

**건수 기록:** 2026-12-18 적재·점검 기록 기준 `TCA_CITES_PRIOR` 1,761건, `TCA_REPLACED_BY` 5건, `TCA_CITES_RULE` 29건이다. 연결이 적다는 것이 탐색 결과의 한계로 나타난다.

### 2.3 데이터 모형 그림

**결정·문서·HS (관계 탐색과 검색의 대상)**

```mermaid
flowchart TD
    DE["TCA_DECISION<br/>품목분류 결정 사례"]:::db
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
| 벡터 인덱스 | `TCA_CHUNK_EMBEDDING`: `TCA_CHUNK.embedding`, 1536차원, 유사도 함수 `cosine`. `select_fused_chunks`가 `db.index.vector.queryNodes`로 쓴다 |
| 일반 인덱스 | `TCA_DECISION_NOTICE_ENTRY`(`TCA_DECISION.notice_entry_no`), `TCA_HS_CODE_CODE`(`TCA_HS_CODE.hs_code`), `TCA_TARIFF_CODE_CODE`(`TCA_TARIFF_CODE.hs_cd`), `TCA_USAGE_LATEST`(`TCA_USAGE.is_latest`) |

## 3. 쿼리 상세

쿼리를 실행 시점별로 나눠 실제 실행 순서대로 적었다. 실행 순서 번호 I-·R-는 [1.4절](#14-실행-순서-전체-표) 표와 같다.

### 3.1 초기화 쿼리

프로세스에서 한 번 실행하고 캐시에 둔다(1.5절, 1.1절의 단계 1). 화면 앱 시작 때 코퍼스를 만들 정책은 `select_plan_bundle`을 빈 영역(`[]`)으로 읽어 얻는다(I-3, 3.2.1절).

#### 3.1.1 `select_territories`: 관세 영역 이름

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-1 (초기화) |
| 실행 시점·조건 | 처음 접근할 때 한 번(화면은 `warm_up`, CLI는 첫 질문의 질문 분석). Neo4j Driver도 첫 조회 때 만들어진다. 이후는 캐시. R-12의 정책 서명·조회 당일이 이전과 다르면 캐시를 지워 다음 접근에서 다시 조회한다 |
| 호출 클래스·메서드 | 화면: `warm_up()` → `shared_resources()` → `TradeRepository.territories` (`@cached_property`) → `select("select_territories")`. CLI: `planner` → `TradePlannerService.plan` → 질문 분석에 `repository.territories` 전달 → 같은 프로퍼티 |
| 조회 목적 | 관세 영역 코드와 이름을 읽는다. 질문 분석이 국가 이름을 영역 코드로 바꾸고, 관세율 근거 문서·안내 문구가 영역 이름을 표시한다 |

**입력 파라미터.** 없음. 업무 데이터 값을 내지 않는 기준 정보라 이용 정책으로 거르지 않는다.

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_territories -->
```cypher
// ============================================================================
// 조회명    : select_territories (관세 영역 이름)
// 목적      : 관세 영역 코드와 국문·영문 이름을 읽는다. 국제 공통 영역(GLOBAL)은 뺀다
// 시작점    : TCA_TERRITORY (전체)
// 탐색 관계 : 없음
// 입력      : 없음
// 반환      : territory_code (영역 코드), name_ko (국문 이름), name_en (영문 이름)
// 구분      : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_territories)
// ============================================================================
MATCH (t:TCA_TERRITORY)                                                         // 관세 영역
WHERE t.territory_kind_cd <> 'GLOBAL'                                           // 국제 공통 영역 제외
RETURN t.territory_cd AS territory_code, t.nm_ko AS name_ko,                    // 영역 코드, 국문 이름
       t.nm_en AS name_en                                                       // 영문 이름
ORDER BY territory_code                                                         // 영역 코드 순
```

처리 순서: `GLOBAL` 종류를 뺀 관세 영역 노드를 영역 코드 순으로 읽는다.

**복사 실행용 쿼리.** [01_init_select_territories.cypher](실행쿼리/simple_project_graph/01_init_select_territories.cypher).

**반환 구조.** | 키 | 한글 설명 |
|---|---|
| `territory_code` | 관세 영역 코드(예: `KOR`) |
| `name_ko` | 국문 이름 |
| `name_en` | 영문 이름 |

**실제 실행 결과.** 행 수 기록이 없다. Oracle의 같은 문장은 [로그 12-17]에서 12행이었다.

**다음 단계로 넘기는 값.** `{영역 코드: 국문 이름(없으면 영문)}` 사전. 질문 분석(국가 → 영역 코드), 제한 안내 문구, 관세율 근거 문서 제목에 쓰인다.

#### 3.1.2 `select_sources`: 출처 표시 정보

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-2 (초기화) |
| 실행 시점·조건 | 처음 접근할 때 한 번. 이후는 캐시. R-12가 캐시를 지우면 다시 조회한다 |
| 호출 클래스·메서드 | 화면: `warm_up()` → `TradeRepository.sources` (`@cached_property`) → `select("select_sources")`. CLI: 첫 근거 문서를 만들 때 `repository.source(key, url)` → 같은 프로퍼티 |
| 조회 목적 | 근거 문서마다 붙일 출처 제목·제공 기관·URL·화면 안내 문구를 읽는다 |

**입력 파라미터.** 없음(기준 정보).

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_sources -->
```cypher
// ============================================================================
// 조회명    : select_sources (출처 표시 정보)
// 목적      : RAG 또는 SQL 사용이 허용된 출처의 제목·제공 기관·URL·표시 문구를 읽는다
// 시작점    : TCA_SOURCE (전체)
// 탐색 관계 : 없음
// 입력      : 없음
// 반환      : 출처 키, 제목, 제공 기관, URL, 출처 표기 문구, 화면 안내 문구
// 구분      : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_sources)
// ============================================================================
MATCH (s:TCA_SOURCE)                                                            // 데이터 출처·이용 조건
WHERE s.rag_allowed = 1 OR s.sql_allowed = 1                                    // RAG 또는 SQL 사용이 허용된 출처만
RETURN s.source_key AS source_key, s.source_title AS source_title,              // 출처 키, 출처 제목
       s.provider_nm AS provider_name, s.source_url AS source_url,              // 제공 기관, 출처 URL
       s.attribution_text AS attribution_text,                                  // 출처 표기 문구
       s.display_notice AS display_notice                                       // 화면 안내 문구
```

처리 순서: RAG 또는 SQL 사용이 허용된 출처 노드만 읽는다. Neo4j의 `TCA_SOURCE`는 이용 조건을 속성으로 이미 가지고 있어 Oracle처럼 최신 이용 조건을 따로 고르지 않는다.

**복사 실행용 쿼리.** [02_init_select_sources.cypher](실행쿼리/simple_project_graph/02_init_select_sources.cypher).

**반환 구조.** | 키 | 한글 설명 |
|---|---|
| `source_key` | 출처 키 |
| `source_title` | 출처 제목 |
| `provider_name` | 제공 기관 |
| `source_url` | 출처 URL |
| `attribution_text` | 출처 표기 문구 |
| `display_notice` | 화면 안내 문구 |

**실제 실행 결과.** 행 수 기록이 없다. Oracle의 같은 조회는 [로그 12-17]에서 11행이었다.

**다음 단계로 넘기는 값.** `{출처 키: {title, provider, url, notice}}` 사전. `repository.source(key, url)`이 `CASE:`·`RULE:`·`TARIFF:` 근거 문서의 `source` 항목을 만든다.

#### 3.1.3 `select_chunks`: BM25 색인용 청크 전체 읽기

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-4 (초기화) |
| 실행 시점·조건 | 코퍼스 캐시가 없거나 키(정책 서명, 조회 당일)가 다를 때만. 보통 프로세스 시작(화면 `warm_up`) 또는 첫 질문의 첫 검색에서 한 번 |
| 호출 클래스·메서드 | 화면 `warm_up()` 또는 요청 중 첫 접근(`search_fused`, `hs_candidates` 등) → `TradeSearchService.corpus` → `TradeRepository.load_chunks(policy)` → `select("select_chunks")` |
| 조회 목적 | 정책이 허용한 결정 사례·해석 규정 청크를 **전부** 읽어 Python이 BM25 색인을 만들게 한다. 청크 시작 위치를 포함하는 최상위 단위(결정·규정)와 그 결정 ID를 함께 읽는다. 순위 계산은 없다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$case_ids` | 허용 결정 사례 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |
| `$rule_ids` | 허용 해석 규정 원천 파일 ID | `policy.allowed(RULE_DOC, RAG_PATH)` | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_chunks -->
```cypher
// ============================================================================
// 조회명   : select_chunks (BM25 색인용 청크 전체 읽기)
// 목적     : 허용 원천의 결정 사례·해석 규정 청크와 청크가 속한 연번·통칙 단위를 읽는다
// 시작점   : TCA_CHUNK (모든 청크에서 허용 원천만 남김)
// 탐색 관계 : TCA_OF_DOC, TCA_CHUNK_STARTS_AT, TCA_CHUNK_ENDS_AT, TCA_FROM_SOURCE (모두 값을 읽는 매칭)
// 입력     : $case_ids, $rule_ids
// 반환     : 청크 ID·번호·문서 종류·출처·URL·본문·첫/끝/단위 위치·결정 ID·원천 파일 ID (887행)
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_chunks)
// ============================================================================
MATCH (c:TCA_CHUNK)                                                             // 검색 청크 (임베딩 보유)
      -[:TCA_OF_DOC]->                                                          // 청크 → 문서
      (d:TCA_DOC)                                                               // 청크가 속한 문서
MATCH (c)                                                                       // 같은 청크
      -[:TCA_CHUNK_STARTS_AT]->                                                 // 청크 → 첫 위치
      (f:TCA_LOC)                                                               // 문서 위치 (청크의 첫 위치)
WHERE (d.doc_kind = 'CLASSIFICATION_DECISION'                                   // 결정 사례 문서이면서
       AND f.source_artifact_id IN $case_ids)                                   // 허용된 결정 사례 원천일 때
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
WHERE d.doc_kind = 'CLASSIFICATION_DECISION'                                    // 결정 사례 문서일 때만
RETURN c.chunk_id AS chunk_id, c.sem_chunk_no AS chunk_no,                      // 청크 ID, 청크 번호
       d.doc_kind AS document_kind, s.source_key AS source_key,                 // 문서 종류, 출처 키
       d.canonical_url AS canonical_url, c.chunk_body AS chunk_body,            // 원문 URL, 청크 본문
       f.source_locator AS first_locator, l.source_locator AS last_locator,     // 첫 위치, 끝 위치
       u.source_locator AS unit_locator,                                        // 청크가 속한 단위(연번·통칙) 위치
       e.decision_id AS classification_decision_id,                             // 결정 ID (결정 청크만)
       f.source_artifact_id AS source_artifact_id                               // 원천 파일 ID
ORDER BY d.doc_id, c.sem_chunk_no                                               // 문서 ID, 청크 번호 순
```

처리 순서: (1) 청크마다 문서·첫 위치를 찾고 문서 종류별 허용 원천만 남긴다. (2) 끝 위치·출처를 잇는다. (3) 청크 시작 위치를 포함하는 최상위 단위와 그 결정을 `OPTIONAL MATCH`로 찾는다. (4) 문서·청크 번호 순으로 돌려준다.

**복사 실행용 쿼리.** [03_init_select_chunks.cypher](실행쿼리/simple_project_graph/03_init_select_chunks.cypher).

**반환 구조.** 청크 한 건당 한 행. Oracle `select_chunks`와 같은 키 이름을 쓰므로 같은 Python 코드가 BM25 색인을 만든다.

| 키 | 한글 설명 |
|---|---|
| `chunk_id` | 청크 ID(`문서ID:청크번호`) |
| `chunk_no` | 청크 번호(`RULE:<번호>` 근거 ID) |
| `document_kind` | 문서 종류(결정 사례·해석 규정) |
| `source_key`, `canonical_url` | 출처 키, 원문 URL |
| `chunk_body` | 청크 본문 |
| `first_locator`, `last_locator` | 청크의 첫·끝 위치 표기 |
| `unit_locator` | 청크가 속한 단위(연번·통칙) 위치 표기 |
| `classification_decision_id` | 결정 ID(결정 청크만) |
| `source_artifact_id` | 원천 파일 ID |

**실제 실행 결과.** 887행(2026-12-18 적재 기록의 청크 임베딩 887건과 같은 규모). [실측 12-19] 약 2.5~3.0초. 행 내용은 기록이 없다.

**다음 단계로 넘기는 값.** `Corpus`가 BM25 색인과 `by_id` 사전을 만든다. 키워드 순위 계산(묶음 B·`select_fused_chunks`의 `$case_keyword_ids`·`$rule_keyword_ids`), 검색 결과의 청크 행 복원, 해석 규정 근거 찾기(`find_rule`)가 쓴다.

#### 3.1.4 `select_hs_headings`: HS6 품명과 상위 호 품명

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-5 (초기화, I-4 바로 뒤) |
| 실행 시점·조건 | I-4와 같은 코퍼스 캐시를 만들 때만. 기준일은 코퍼스를 만드는 시점의 조회 당일 |
| 호출 클래스·메서드 | `TradeSearchService.corpus` → `TradeRepository.load_hs_headings(policy)` → `select("select_hs_headings")` |
| 조회 목적 | 기준일에 유효한 한국 HSK 판본 하나의 6자리 품명과 4자리 호 품명을 읽는다. 품명 BM25의 색인 재료다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$as_of_date` | 판본을 고를 기준일 | `as_of or today_text()` | `YYYYMMDD` 문자열 |
| `$artifact_ids` | 허용된 HS 품명 원천 파일 ID | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_hs_headings -->
```cypher
// ============================================================================
// 조회명   : select_hs_headings (HS 6자리 품명 + 4자리 호 품명)
// 목적     : 기준일에 유효한 한국 HSK 판본 하나의 6자리 품명과 4자리 호 품명을 읽는다
// 시작점   : TCA_HS_EDITION (scheme_cd = 'KOREAN_HSK', 기준일에 맞는 판본 하나)
// 탐색 관계 : TCA_IN_EDITION (각 1-hop, 판본 소속 확인)
// 입력     : $as_of_date, $artifact_ids
// 반환     : HS 코드, 국문·영문 품명, 호 품명, 판본 표기, 판본 종료일 (5,613행)
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_hs_headings)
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

처리 순서: (1) 허용 원천에 코드가 있는 `KOREAN_HSK` 판본을 기준일 포함 우선·최신 순으로 정렬해 **하나**만 고른다. (2) 그 판본의 6자리 코드와, 앞 4자리 코드를 상위 호로 붙인다. (3) 코드 순으로 돌려준다.

**복사 실행용 쿼리.** [04_init_select_hs_headings.cypher](실행쿼리/simple_project_graph/04_init_select_hs_headings.cypher).

**반환 구조.** 6자리 코드 한 건당 한 행. Oracle `select_hs_headings`와 같은 의미의 키다.

| 키 | 한글 설명 |
|---|---|
| `hs_code` | HS 6자리 코드 |
| `name_ko`, `name_en` | 소호 품명 |
| `heading_name_ko` | 상위 호(4자리) 품명 |
| `edition_label`, `edition_end_date` | 사용한 판본 표기와 유효 종료일 |

**실제 실행 결과.** [실측 12-19] 5,613행, 약 2.0~2.4초.

**다음 단계로 넘기는 값.** 품명 BM25 색인과 `heading_by_code`. `data_agent`의 `hs_candidates`(구성품 이름으로 BM25 상위 8개 품명 → HS 후보 풀), `code_names`, `edition_notices`가 쓴다.

### 3.2 주 경로 쿼리 (실행 순서대로)

일반 질문에서 실제로 도는 Cypher다. 묶음 A는 모든 질문에서, 묶음 B는 검색이 필요할 때, 묶음 D는 계획에 관계 탐색이 있을 때, `select_rate_codes`는 관세율이 필요할 때, `select_usage_policy`는 모든 질문의 끝에서 실행된다(1.2절).

#### 3.2.1 `select_plan_bundle`: 정책 판정 행과 관세율 원천 (묶음 A)

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-1(요청마다 1회, 요청의 첫 DB 조회). 화면 앱 시작 때 `warm_up()`이 코퍼스를 만들려고 빈 영역으로 한 번 읽는다(I-3) |
| 실행 시점·조건 | 요청마다 항상. `TradePlannerService.plan`이 분석 결과로 `self.search.prepare(수입국 목록)`을 부를 때(관세 주제가 아니면 빈 목록). 직접 관세율 질문의 `direct_analysis`는 품명 확인을 위해 `prepare(["KOR"])`를 먼저 부른다. 정책이 이미 주입된 요청이면 이 쿼리를 건너뛴다 |
| 호출 클래스·메서드 | `TradePlannerService.plan` → `TradeSearchService.prepare` → `TradeRepository.plan_bundle(territories)` → `select("select_plan_bundle")` |
| 조회 목적 | 3.2.5의 사용 판정 행(`USAGE`)과 3.3.4의 관세율 원천 파일(`TARIFF_ARTIFACT`)을 **한 번의 왕복**으로 읽는다. 판정은 Cypher로 옮기지 않고 Python `DataUsagePolicy`가 한다. `CALL () { … UNION ALL … }` 안에서 행 종류(`row_type`)와 map 하나(`row`)로 돌려주므로 빈 컬럼이 없다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 원천을 찾을 관세 영역 코드 | `analysis.importers[:3]`(관세 주제가 아니면 `[]`, 직접 관세율 질문은 `["KOR"]`) | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_plan_bundle -->
```cypher
// ============================================================================
// 조회명 : select_plan_bundle (묶음 A: 정책 판정 행 + 관세율 원천)
// 구분   : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_plan_bundle)
// ============================================================================
// 묶음 A: 사용 판정 행(USAGE)과 요청 관세 영역의 관세율 원천 파일(TARIFF_ARTIFACT)을 한 번에. 관세 주제가 아니면 $territories = []
CALL () {
    // USAGE: 현재 select_usage_policy 와 같음
    MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(u:TCA_USAGE)
    MATCH (a)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    RETURN 'USAGE' AS row_type,
           {source_artifact_id: a.source_artifact_id, data_kind_cd: u.data_kind_cd, usage_no: u.usage_no,
            load_state_cd: u.load_state_cd, data_usage_cd: u.data_usage_cd, release_key: a.release_key,
            source_as_of: a.source_as_of, sql_allowed: s.sql_allowed, rag_allowed: s.rag_allowed,
            embedding_allowed: s.embedding_allowed, graph_allowed: s.graph_allowed} AS row
    UNION ALL
    // TARIFF_ARTIFACT: 현재 select_tariff_artifacts 와 같음
    UNWIND $territories AS code
    MATCH (t:TCA_TERRITORY {territory_cd: code})
    CALL (t) {
        MATCH (s:TCA_TARIFF_SET {territory_cd: t.territory_cd})
        RETURN s.source_artifact_id AS artifact_id
        UNION
        MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(:TCA_USAGE {data_kind_cd: 'TARIFF_RATE'})
        WHERE a.artifact_slot ENDS WITH (':' + t.territory_cd)
        RETURN a.source_artifact_id AS artifact_id
    }
    RETURN 'TARIFF_ARTIFACT' AS row_type, {territory_code: t.territory_cd, source_artifact_id: artifact_id} AS row
}
RETURN row_type, row
ORDER BY row_type DESC, row.source_artifact_id, row.data_kind_cd, row.usage_no   // USAGE 먼저 (현재 정렬과 같음)
```

처리 순서: (1) `USAGE`: 사용 판정(`TCA_HAS_USAGE`)과 출처(`TCA_FROM_SOURCE`)를 붙여 한 행씩 읽는다(3.2.5와 같은 `MATCH`). (2) `TARIFF_ARTIFACT`: 요청 영역마다 관세율 묶음이 있는 영역 또는 관세율 파일이 영역 이름으로 등록된 영역의 원천을 읽는다(3.3.4와 같은 조건). (3) `ORDER BY`는 `USAGE`가 먼저이고 `USAGE` 안은 3.2.5와 같은 정렬이다.

**복사 실행용 쿼리.** [05_plan_select_plan_bundle.cypher](실행쿼리/simple_project_graph/05_plan_select_plan_bundle.cypher)(`$territories = ['KOR']`). 2026-12-20 읽기 전용 재현 실행에서 실행한 문장이다.

<details><summary>복사 실행용 쿼리 펼치기</summary>

```cypher
// ============================================================================
// 조회명 : select_plan_bundle (복사 실행용)
// 값     : $territories = ['KOR'] (한국 수입을 물은 관세 질문)
// 구분   : 복사 실행용. 2026-12-20 읽기 전용 재현 실행에서 실행했다(결과 요약은 첫 줄). 읽기 전용 세션에서 실행할 것
// ============================================================================
CALL () {
    // USAGE: select_usage_policy 와 같음
    MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(u:TCA_USAGE)
    MATCH (a)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    RETURN 'USAGE' AS row_type,
           {source_artifact_id: a.source_artifact_id, data_kind_cd: u.data_kind_cd, usage_no: u.usage_no,
            load_state_cd: u.load_state_cd, data_usage_cd: u.data_usage_cd, release_key: a.release_key,
            source_as_of: a.source_as_of, sql_allowed: s.sql_allowed, rag_allowed: s.rag_allowed,
            embedding_allowed: s.embedding_allowed, graph_allowed: s.graph_allowed} AS row
    UNION ALL
    // TARIFF_ARTIFACT: select_tariff_artifacts 와 같음
    UNWIND ['KOR'] AS code
    MATCH (t:TCA_TERRITORY {territory_cd: code})
    CALL (t) {
        MATCH (s:TCA_TARIFF_SET {territory_cd: t.territory_cd})
        RETURN s.source_artifact_id AS artifact_id
        UNION
        MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(:TCA_USAGE {data_kind_cd: 'TARIFF_RATE'})
        WHERE a.artifact_slot ENDS WITH (':' + t.territory_cd)
        RETURN a.source_artifact_id AS artifact_id
    }
    RETURN 'TARIFF_ARTIFACT' AS row_type, {territory_code: t.territory_cd, source_artifact_id: artifact_id} AS row
}
RETURN row_type, row
ORDER BY row_type DESC, row.source_artifact_id, row.data_kind_cd, row.usage_no   // USAGE 먼저 (현재 정렬과 같음)
```

</details>

**반환 구조.** 여러 행이 나오며, 각 행은 행 종류 `row_type`과 map 하나 `row`다.

| `row_type` | `row`의 키 (한글 설명) |
|---|---|
| `USAGE` | `select_usage_policy`와 같은 키: `source_artifact_id` 원천 파일 ID, `data_kind_cd` 데이터 종류, `usage_no` 판정 순번, `load_state_cd` 적재 상태, `data_usage_cd` 사용 판정, `release_key` 배포 키, `source_as_of` 원천 기준일, `sql_allowed`·`rag_allowed`·`embedding_allowed` 이용 조건 허용 여부 |
| `TARIFF_ARTIFACT` | `territory_code` 관세 영역 코드, `source_artifact_id` 그 영역에 관세율이 적재된 원천 파일 ID |

Python 분리 방식: `TradeRepository.plan_bundle`이 `USAGE` 행의 `row`를 그대로 `DataUsagePolicy`에 넣고(키가 같아 요청 끝 서명 비교와 같다), `TARIFF_ARTIFACT` 행은 `{영역: [원천 파일 ID]}`에 모은다.

**실제 실행 결과.** **[실행 12-20 재현]** 2026-12-20 읽기 전용 재현 실행에서 **15행**(`USAGE` 14 + `TARIFF_ARTIFACT` 1, `KOR` → `20261211_000005`). 묶음 전 `select_usage_policy`가 돌려주던 같은 14행이며, 정책 서명이 같다는 것은 시험으로 확인했다. Oracle 묶음 A의 사용자 실행 결과(15행)와 행 구성이 같다.

**다음 단계로 넘기는 값.** `TradeSearchService.prepare`가 정책과 영역별 원천을 `_policy`·`_plan_artifacts`에 둔다. 정책은 모든 검색·조회 파라미터(`policy.allowed(...)`)와 코퍼스 키를 만들고, 영역별 원천은 `restrictions`와 `rates_for`의 `artifacts`가 쓴다. 없는 영역만 3.3.4 `select_tariff_artifacts`로 보충한다.

#### 3.2.2 `select_search_bundle`: 검색·근거 결정 고르기·결정 원문 (묶음 B)

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-4(조건부, 검색어 1개 + 비교 대상 없음 + 넓힌 재검색 아님) |
| 실행 시점·조건 | `plan.search`가 참이고 `find_evidence`가 검색어 1개·비교 대상 없음·`wider=False`로 판단할 때. 질문 임베딩과 Kiwi+BM25 순위를 먼저 만든 뒤 이 Cypher를 1회 실행한다. 비교 질문·검색어 여럿·근거 부족 재검색은 3.3.1~3.3.3의 문장을 지금처럼 따로 부른다. 캐시 없음 |
| 호출 클래스·메서드 | `retrieval_agent` → `TradeSearchService.find_evidence` → `search_bundle(analysis, query, vector, top)` → `TradeRepository.search_bundle` → `select("select_search_bundle")` |
| 조회 목적 | 3.3.1의 통합 검색(벡터 + RRF + 상위 후보), Python `case_documents`가 하던 **근거 결정 고르기**(질문 연번의 결정 → 상위 사례 청크의 결정 순, 중복 제거 후 앞 `MAX_CASES = 5`건), 3.3.3의 결정 원문·번호 항목 조회를 한 번에 한다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$vector`, `$candidate_count` | 질문 임베딩, 벡터 인덱스 후보 수 | `embed(query)`(1,536차원), 1000 | 실수 목록, 정수 |
| `$case_keyword_ids`, `$rule_keyword_ids` | Kiwi+BM25 순위(청크 ID, 순위 순) | `corpus.search_chunks(query, kind, 20)` | 문자열 목록 |
| `$case_artifact_ids`, `$rule_artifact_ids` | 사례·규정 검색에 허용된 원천 파일 | `policy.allowed(…, RAG_PATH, EMBEDDING_PATH)` | 문자열 목록 |
| `$search_count`, `$rrf_c`, `$fused_count` | 종류별 순위 길이 20, RRF 상수 60, 상위 후보 수 12 | `SEARCH_TOP_K`, `RRF_C`, `FUSED_TOP_K` | 정수 |
| `$entries`, `$artifact_ids`, `$max_cases` | 질문에 적힌 연번, 결정 본문 허용 원천, 근거 결정 상한 5 | `analysis.entry_numbers`, `policy.allowed(CLSF_DECISION, RAG_PATH)`, `MAX_CASES` | 정수 목록, 문자열 목록, 정수 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_search_bundle -->
```cypher
// ============================================================================
// 조회명 : select_search_bundle (묶음 B: 검색 + 근거 결정 고르기 + 결정 원문)
// 구분   : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_search_bundle)
// ============================================================================
// 묶음 B: 통합 검색 + 근거 결정 고르기(질문 연번 먼저, 상위 사례 청크의 결정) + 결정 원문·번호 항목. 검색어 1개·비교 대상 없음일 때만 쓴다
CALL () {
    // VECTOR_SEARCH: [현재 select_fused_chunks 와 같음] 인덱스 후보 중 허용 원천만, 종류별 점수 순위
    CALL db.index.vector.queryNodes('TCA_CHUNK_EMBEDDING', $candidate_count, $vector) YIELD node, score
    MATCH (node)-[:TCA_OF_DOC]->(d:TCA_DOC)
    MATCH (node)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
    WHERE (d.doc_kind = 'CLASSIFICATION_DECISION' AND f.source_artifact_id IN $case_artifact_ids)
       OR (d.doc_kind = 'CLASSIFICATION_RULE' AND f.source_artifact_id IN $rule_artifact_ids)
    WITH d.doc_kind AS document_kind, node.chunk_id AS chunk_id, score
    ORDER BY document_kind, score DESC, chunk_id
    WITH document_kind, collect({chunk_id: chunk_id, score: score})[0..$search_count] AS ranked
    UNWIND range(0, size(ranked) - 1) AS i
    RETURN document_kind, ranked[i].chunk_id AS chunk_id, i + 1 AS vector_rank, 2.0 * ranked[i].score - 1.0 AS similarity, null AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: [현재와 같음] 결정 사례의 BM25 순위
    UNWIND range(0, size($case_keyword_ids) - 1) AS i
    RETURN 'CLASSIFICATION_DECISION' AS document_kind, $case_keyword_ids[i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: [현재와 같음] 해석 규정의 BM25 순위
    UNWIND range(0, size($rule_keyword_ids) - 1) AS i
    RETURN 'CLASSIFICATION_RULE' AS document_kind, $rule_keyword_ids[i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
}
// RRF_RANKING: [현재와 같음]
WITH document_kind, chunk_id, max(vector_rank) AS vector_rank, max(keyword_rank) AS keyword_rank, max(similarity) AS similarity
WITH document_kind, chunk_id, vector_rank, keyword_rank, similarity,
     CASE WHEN vector_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat($rrf_c) + vector_rank) END
   + CASE WHEN keyword_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat($rrf_c) + keyword_rank) END AS rrf_score
ORDER BY document_kind, rrf_score DESC, chunk_id
// TOP_CANDIDATES: [현재와 같음] 종류별 상위 $fused_count 건과 최종 순위. 여기서 한 행의 목록(chunks)으로 모은다
WITH document_kind, collect({chunk_id: chunk_id, vector_rank: vector_rank, keyword_rank: keyword_rank,
                             similarity: similarity, rrf_score: rrf_score})[0..$fused_count] AS top
UNWIND range(0, size(top) - 1) AS i
WITH document_kind, top[i] AS h, i + 1 AS final_rank
ORDER BY document_kind, final_rank
WITH collect({document_kind: document_kind, chunk_id: h.chunk_id, vector_rank: h.vector_rank, keyword_rank: h.keyword_rank,
              similarity: h.similarity, rrf_score: h.rrf_score, final_rank: final_rank}) AS chunks
// CASE_PICK: [새 단계] 연번 결정(1그룹) 다음 검색 결정(2그룹), 중복 제거, 앞에서 $max_cases 건 (현재 Python case_documents)
CALL (chunks) {
    CALL (chunks) {
        // 1그룹: 질문에 적힌 연번의 결정 (조건은 현재 select_decision_ids_by_entry 와 같음)
        MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
        WHERE d.notice_entry_no IN $entries AND l.source_artifact_id IN $artifact_ids
        RETURN d.decision_id AS decision_id, 1 AS pick_group, d.notice_entry_no AS pick_key
        UNION ALL
        // 2그룹: 상위 사례 청크가 속한 결정 (현재 select_chunks 의 최상위 단위 u · 결정 e 연결과 같은 조건)
        UNWIND chunks AS h
        WITH h WHERE h.document_kind = 'CLASSIFICATION_DECISION'
        MATCH (c:TCA_CHUNK {chunk_id: h.chunk_id})
        MATCH (u:TCA_LOC {doc_id: c.doc_id})
        WHERE u.loc_kind IN ['SECTION', 'ARTICLE'] AND u.parent_loc_no IS NULL
          AND c.start_offset >= u.start_offset AND c.start_offset < u.end_offset
        MATCH (e:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(u)
        RETURN e.decision_id AS decision_id, 2 AS pick_group, h.final_rank AS pick_key
    }
    WITH decision_id, min(pick_group * 100000 + pick_key) AS pick_sort          // 같은 결정은 앞 그룹·앞 순서 하나만
    ORDER BY pick_sort, decision_id
    RETURN collect(decision_id)[0..$max_cases] AS picked                         // 결과가 없어도 빈 목록 한 행
}
// DECISION_READ: [새 단계, 키·조건은 현재 select_decisions 와 같음] 고른 결정의 원문과 번호 항목
CALL (picked) {
    UNWIND range(0, size(picked) - 1) AS k
    MATCH (d:TCA_DECISION {decision_id: picked[k]})-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
    WHERE l.source_artifact_id IN $artifact_ids
    MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    MATCH (doc:TCA_DOC {doc_id: l.doc_id})
    CALL (d) {
        MATCH (d)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
        WITH i ORDER BY i.item_no
        RETURN collect({code_role_code: i.cd_role_cd, hs_code_raw: i.hs_cd_raw, hs6_code: i.hs6_cd, current_match_code: i.current_match_cd}) AS items
    }
    WITH k, d, l, s, doc, items ORDER BY k
    RETURN collect({pick_order: k + 1, classification_decision_id: d.decision_id, notice_entry_no: d.notice_entry_no,
                    item_name: d.item_nm, decision_ref_no: d.dcsn_ref_no, published_on: d.published_on,
                    meeting_label: d.meeting_label, agency_name: d.agency_nm, decision_status_code: d.dcsn_status_cd,
                    status_changed_on: d.status_changed_on, successor_entry_raw: d.successor_entry_raw,
                    heading_result_code: d.heading_result_cd, review_state: d.review_state,
                    goods_description: d.goods_desc, decision_reason: d.dcsn_reason,
                    source_locator: l.source_locator, location_body: substring(l.body, 0, 32000),
                    source_key: s.source_key, canonical_url: doc.canonical_url, items: items}) AS decisions
}
RETURN chunks, decisions
```

처리 순서: `VECTOR_SEARCH`·`KEYWORD_SEARCH`·`RRF_RANKING`·`TOP_CANDIDATES`로 3.3.1과 같은 순위 행을 만들어 `chunks` 목록 하나로 모은다. `CASE_PICK`이 질문 연번의 결정(1그룹)과 상위 사례 청크가 속한 결정(2그룹)을 모아 중복을 지우고 앞 `$max_cases`건을 고른다. `DECISION_READ`가 고른 결정의 원문·번호 항목을 3.3.3과 같은 키로 읽어 `decisions`로 돌려준다. 결과가 없어도 빈 목록으로 한 행이 나온다.

**복사 실행용 쿼리.** [06_retrieval_select_search_bundle.cypher](실행쿼리/simple_project_graph/06_retrieval_select_search_bundle.cypher). 질문 벡터 대신 저장 청크 `20261211_000001:1`의 임베딩을 `MATCH`로 읽어 쓰고, 키워드 순위 `['20261211_000001:1', '20261211_000001:3']`(사례)·`[]`(규정), `$entries = [563]`, 설정 상수(`$candidate_count = 1000`, `$search_count = 20`, `$rrf_c = 60`, `$fused_count = 12`, `$max_cases = 5`)를 넣었다.

<details><summary>복사 실행용 쿼리 펼치기</summary>

```cypher
// ============================================================================
// 조회명 : select_search_bundle (복사 실행용)
// 값     : $vector = 저장 청크 20261211_000001:1 의 임베딩 (질문 벡터 대신)
//          $case_keyword_ids = ['20261211_000001:1', '20261211_000001:3'], $rule_keyword_ids = [] (BM25 순위 예시)
//          $case_artifact_ids = ['20261211_000017'], $rule_artifact_ids = ['20261211_000018']
//          $entries = [563], $artifact_ids = ['20261211_000017']
//          $candidate_count = 1000, $search_count = 20, $rrf_c = 60, $fused_count = 12, $max_cases = 5 (설정 상수)
// 구분   : 복사 실행용. 2026-12-20 읽기 전용 재현 실행에서 실행했다(결과 요약은 첫 줄). 읽기 전용 세션에서 실행할 것
// ============================================================================
MATCH (q:TCA_CHUNK {chunk_id: '20261211_000001:1'})                             // 질문 벡터 대신 쓸 저장 청크
WITH q.embedding AS query_vector
CALL (query_vector) {
    // VECTOR_SEARCH: [select_fused_chunks 와 같은 계산] 인덱스 후보 중 허용 원천만, 종류별 점수 순위
    CALL db.index.vector.queryNodes('TCA_CHUNK_EMBEDDING', 1000, query_vector) YIELD node, score
    MATCH (node)-[:TCA_OF_DOC]->(d:TCA_DOC)
    MATCH (node)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
    WHERE (d.doc_kind = 'CLASSIFICATION_DECISION' AND f.source_artifact_id IN ['20261211_000017'])
       OR (d.doc_kind = 'CLASSIFICATION_RULE' AND f.source_artifact_id IN ['20261211_000018'])
    WITH d.doc_kind AS document_kind, node.chunk_id AS chunk_id, score
    ORDER BY document_kind, score DESC, chunk_id
    WITH document_kind, collect({chunk_id: chunk_id, score: score})[0..20] AS ranked
    UNWIND range(0, size(ranked) - 1) AS i
    RETURN document_kind, ranked[i].chunk_id AS chunk_id, i + 1 AS vector_rank, 2.0 * ranked[i].score - 1.0 AS similarity, null AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: [개별 문장과 같은 계산] 결정 사례의 BM25 순위
    UNWIND range(0, size(['20261211_000001:1', '20261211_000001:3']) - 1) AS i
    RETURN 'CLASSIFICATION_DECISION' AS document_kind, ['20261211_000001:1', '20261211_000001:3'][i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: [개별 문장과 같은 계산] 해석 규정의 BM25 순위
    UNWIND range(0, size([]) - 1) AS i
    RETURN 'CLASSIFICATION_RULE' AS document_kind, [][i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
}
// RRF_RANKING: [개별 문장과 같은 계산]
WITH document_kind, chunk_id, max(vector_rank) AS vector_rank, max(keyword_rank) AS keyword_rank, max(similarity) AS similarity
WITH document_kind, chunk_id, vector_rank, keyword_rank, similarity,
     CASE WHEN vector_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat(60) + vector_rank) END
   + CASE WHEN keyword_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat(60) + keyword_rank) END AS rrf_score
ORDER BY document_kind, rrf_score DESC, chunk_id
// TOP_CANDIDATES: [개별 문장과 같은 계산] 종류별 상위 12 건과 최종 순위. 여기서 한 행의 목록(chunks)으로 모은다
WITH document_kind, collect({chunk_id: chunk_id, vector_rank: vector_rank, keyword_rank: keyword_rank,
                             similarity: similarity, rrf_score: rrf_score})[0..12] AS top
UNWIND range(0, size(top) - 1) AS i
WITH document_kind, top[i] AS h, i + 1 AS final_rank
ORDER BY document_kind, final_rank
WITH collect({document_kind: document_kind, chunk_id: h.chunk_id, vector_rank: h.vector_rank, keyword_rank: h.keyword_rank,
              similarity: h.similarity, rrf_score: h.rrf_score, final_rank: final_rank}) AS chunks
// CASE_PICK: [묶음에서 DB 로 옮김] 연번 결정(1그룹) 다음 검색 결정(2그룹), 중복 제거, 앞에서 5 건 (현재 Python case_documents)
CALL (chunks) {
    CALL (chunks) {
        // 1그룹: 질문에 적힌 연번의 결정 (조건은 select_decision_ids_by_entry 와 같음)
        MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
        WHERE d.notice_entry_no IN [563] AND l.source_artifact_id IN ['20261211_000017']
        RETURN d.decision_id AS decision_id, 1 AS pick_group, d.notice_entry_no AS pick_key
        UNION ALL
        // 2그룹: 상위 사례 청크가 속한 결정 (select_chunks 의 최상위 단위 u · 결정 e 연결과 같은 조건)
        UNWIND chunks AS h
        WITH h WHERE h.document_kind = 'CLASSIFICATION_DECISION'
        MATCH (c:TCA_CHUNK {chunk_id: h.chunk_id})
        MATCH (u:TCA_LOC {doc_id: c.doc_id})
        WHERE u.loc_kind IN ['SECTION', 'ARTICLE'] AND u.parent_loc_no IS NULL
          AND c.start_offset >= u.start_offset AND c.start_offset < u.end_offset
        MATCH (e:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(u)
        RETURN e.decision_id AS decision_id, 2 AS pick_group, h.final_rank AS pick_key
    }
    WITH decision_id, min(pick_group * 100000 + pick_key) AS pick_sort          // 같은 결정은 앞 그룹·앞 순서 하나만
    ORDER BY pick_sort, decision_id
    RETURN collect(decision_id)[0..5] AS picked                         // 결과가 없어도 빈 목록 한 행
}
// DECISION_READ: [키·조건은 select_decisions 와 같음] 고른 결정의 원문과 번호 항목
CALL (picked) {
    UNWIND range(0, size(picked) - 1) AS k
    MATCH (d:TCA_DECISION {decision_id: picked[k]})-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
    WHERE l.source_artifact_id IN ['20261211_000017']
    MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    MATCH (doc:TCA_DOC {doc_id: l.doc_id})
    CALL (d) {
        MATCH (d)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
        WITH i ORDER BY i.item_no
        RETURN collect({code_role_code: i.cd_role_cd, hs_code_raw: i.hs_cd_raw, hs6_code: i.hs6_cd, current_match_code: i.current_match_cd}) AS items
    }
    WITH k, d, l, s, doc, items ORDER BY k
    RETURN collect({pick_order: k + 1, classification_decision_id: d.decision_id, notice_entry_no: d.notice_entry_no,
                    item_name: d.item_nm, decision_ref_no: d.dcsn_ref_no, published_on: d.published_on,
                    meeting_label: d.meeting_label, agency_name: d.agency_nm, decision_status_code: d.dcsn_status_cd,
                    status_changed_on: d.status_changed_on, successor_entry_raw: d.successor_entry_raw,
                    heading_result_code: d.heading_result_cd, review_state: d.review_state,
                    goods_description: d.goods_desc, decision_reason: d.dcsn_reason,
                    source_locator: l.source_locator, location_body: substring(l.body, 0, 32000),
                    source_key: s.source_key, canonical_url: doc.canonical_url, items: items}) AS decisions
}
RETURN chunks, decisions
```

</details>

**반환 구조.** **한 행**이 나온다. 키는 두 목록이다.

| 키 | 한글 설명 |
|---|---|
| `chunks` | 순위 목록. 항목 키는 3.3.1과 같다: `document_kind` 문서 종류, `chunk_id` 청크 ID, `vector_rank` 벡터 순위, `keyword_rank` 키워드 순위, `similarity` 유사도, `rrf_score` RRF 점수, `final_rank` 종류별 최종 순위. 종류별 최대 `$fused_count`건 |
| `decisions` | 고른 근거 결정 목록. 항목 키는 3.3.3과 같은 결정 키(`classification_decision_id`, `notice_entry_no`, `item_name`, … `location_body`, `items`)에 `pick_order`(고른 순서)를 더했다. 최대 `$max_cases`건 |

Python 분리 방식: `TradeRepository.search_bundle`이 `chunks`를 `fused_rows`로 `{종류: [순위 행]}`으로 정리하고 `decisions`를 `pick_order` 순으로 돌려준다.

**실제 실행 결과.** **[실행 12-20 재현]** 한 행. `chunks` 24건(종류별 12건), `decisions` 연번 563·1·3·6·12의 5건. 묶음 전 코드의 같은 입력 결과와 청크·결정 ID·원문 다이제스트가 같았다(저장 청크 `20261211_000001:1`의 임베딩으로 비교). Oracle 묶음 B의 사용자 실행 결과(같은 입력, 결정 563·1·3·6·12)와 같은 결정이 같은 순서로 골라졌다.

**다음 단계로 넘기는 값.** `chunk_hits`가 코퍼스 청크 행과 합쳐 `ChunkHit` 목록을 만들고, `decision_cases`가 `CASE:<연번>` 근거 문서를 고른 순서대로 조립한다. 앞 3건(`MAX_GRAPH_START`)의 결정 연번·HS는 질문에 연번이 없을 때 관계 탐색의 기본 시작값이 된다([5.4절](#54-관계-탐색의-시작-노드-선정)).

#### 3.2.3 `select_graph_bundle`: 관계 탐색 4종·새 결정 고르기·결정 원문 (묶음 D)

관계 탐색 4종(`reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy`)은 이 한 문장의 `UNION ALL` 갈래다. 계획(`plan.graph`)에 없는 탐색은 `$traversals`에 이름이 없어 0행이다. 이전에는 탐색마다 Cypher를 따로 부르고 도착 결정 원문을 `select_decisions`로 한 번 더 읽었다(4종 개별 문장과 `TradeRepository.traverse`는 삭제).

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-8(조건부, 탐색 종류가 몇 개든 1회. 이전의 R-9 도착 결정 원문 조회도 이 안에서 한다) |
| 실행 시점·조건 | `plan.graph`에 탐색 이름이 있고 허용된 결정 원천이 있을 때. 시작값(질문 연번, 없으면 검색 사례 앞 3건·질문의 규정·HS 코드)을 못 정한 탐색은 Python이 해당 목록 파라미터를 `[]`로 두고 추적에 "건너뜀"으로 남긴다. 허용 결정 원천이 없으면 호출하지 않고 `RESTRICTED`. 캐시 없음 |
| 호출 클래스·메서드 | `graph_agent` → `TradeWorkflowService.graph_work` → `TradeGraphSearchService.explore` → `parameters(name, …)`로 시작값 구성 → `TradeRepository.graph_bundle(parameters)` → `select("select_graph_bundle")` |
| 조회 목적 | 탐색 갈래를 실행하고, 경로의 원천이 모두 허용 원천인 것만 남기고(`TRACE`), 이미 근거에 있는 연번을 뺀 새 결정을 탐색 종류를 번갈아 `MAX_GRAPH_CASES = 4`건 고르고(`GRAPH_PICK`), 그 결정의 원문을 읽는다(`DECISION_READ`) |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$traversals` | 계획에 든 탐색 이름(계획 순서) | `plan.graph` | 문자열 목록 |
| `$limit` | 탐색 갈래마다 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |
| `$entries` | `reclassification`·`same_hs6`의 시작 연번 | `analysis.entry_numbers` 또는 `cases[:3]`의 연번(없으면 `[]`) | 정수 목록 |
| `$locators`, `$rule_entries` | `same_rule`의 시작: 질문에 적힌 규정 위치 키, 없으면 시작 결정 연번 | `cited_rules(question)`, 규정을 적었으면 `[]` | 문자열 목록, 정수 목록 |
| `$codes` | `hs_hierarchy`의 시작 HS 코드 | `analysis.hs_codes`, 없으면 앞 사례의 결정 HS6 앞 4자리 | 문자열 목록 |
| `$decision_sources`, `$rule_sources`, `$code_sources` | 결정·규정·HS 코드의 그래프 허용 원천 | `policy.allowed(…, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$allowed_ids` | 위 세 목록의 합집합(경로 원천 확인용) | `allowed_sources` 합집합 | 문자열 목록 |
| `$have_entries` | 이미 근거로 읽은 결정의 연번 | `cases`의 연번 | 정수 목록 |
| `$artifact_ids`, `$max_graph_cases` | 결정 원문 허용 원천, 새 결정 상한 4 | `policy.allowed(CLSF_DECISION, RAG_PATH)`, `MAX_GRAPH_CASES` | 문자열 목록, 정수 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_graph_bundle -->
```cypher
// ============================================================================
// 조회명 : select_graph_bundle (묶음 D: 관계 탐색 4종 + 새 결정 고르기 + 결정 원문)
// 구분   : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_graph_bundle)
// ============================================================================
// 묶음 D: 관계 탐색 4종 + 허용 원천 걸러내기 + 새 결정 고르기(탐색 종류 번갈아) + 결정 원문. 계획에 없는 탐색은 $traversals 에 이름이 없어 0행
// TRAVERSE: 계획에 없는 탐색은 $traversals 에 이름이 없어 0행
CALL () {
    // 1. reclassification: [현재와 같음] 같은 종전공문을 인용한 결정(후보) 또는 원천에 기록된 후속 결정
    MATCH (a:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
    WHERE 'reclassification' IN $traversals AND a.notice_entry_no IN $entries AND la.source_artifact_id IN $decision_sources
    CALL (a) {
        MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
        WHERE b <> a
        RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT p.ref_key) AS shared
        UNION
        MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
        RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
    }
    MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN $decision_sources
    WITH {start_entry: a.notice_entry_no, start_date: a.published_on, via: via, shared: shared,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [la.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT $limit
    RETURN 'reclassification' AS name, row
    UNION ALL
    // 2. same_hs6: [현재와 같음] 같은 HS6 로 결정된 다른 사례
    MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
          <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
    WHERE 'same_hs6' IN $traversals AND a.notice_entry_no IN $entries AND b <> a
    MATCH (a)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
    MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE la.source_artifact_id IN $decision_sources AND lb.source_artifact_id IN $decision_sources
    WITH {start_entry: a.notice_entry_no, hs6: h.hs6_code, start_item: i.item_key, item: j.item_key,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [la.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT $limit
    RETURN 'same_hs6' AS name, row
    UNION ALL
    // 3. same_rule: [현재와 같음] 같은 통칙·주를 인용한 결정
    MATCH (r:TCA_RULE)
    WHERE 'same_rule' IN $traversals AND r.source_artifact_id IN $rule_sources
      AND (r.source_locator IN $locators
           OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r) WHERE s.notice_entry_no IN $rule_entries })
    MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN $decision_sources AND NOT b.notice_entry_no IN $rule_entries
    WITH {rule_key: r.location_key, rule: r.source_locator, decision_id: b.decision_id, entry_no: b.notice_entry_no,
          published_on: b.published_on, sources: [r.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT $limit
    RETURN 'same_rule' AS name, row
    UNION ALL
    // 4. hs_hierarchy: [현재와 같음] 적힌 코드에서 하위 코드로 내려가 그 코드로 결정한 사례
    MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})
    WHERE 'hs_hierarchy' IN $traversals AND top.hs_code IN $codes AND top.source_artifact_id IN $code_sources
    MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
    WHERE all(n IN nodes(path) WHERE n.source_artifact_id IN $code_sources)
    MATCH (c)<-[:TCA_DECIDED_AS]-(i:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN $decision_sources
    WITH {codes: [n IN nodes(path) | n.hs_code], name: c.nm_ko, item: i.item_key,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [n IN nodes(path) | n.source_artifact_id] + [lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT $limit
    RETURN 'hs_hierarchy' AS name, row
}
// TRACE: [현재 Python explore 와 같음] 경로의 원천이 모두 허용 원천인 것만, 탐색별 순서 유지
WITH name, row
ORDER BY name, row.published_on DESC, row.entry_no
WITH name, [r IN collect(row) WHERE all(x IN r.sources WHERE x IN $allowed_ids)] AS paths
WITH collect({name: name, paths: paths}) AS traces
// GRAPH_PICK: [새 단계] 이미 근거에 있는 연번을 빼고, 탐색 종류를 번갈아(라운드 k, 계획 순서 t) 새 결정 $max_graph_cases 건 (현재 Python documents)
CALL (traces) {
    UNWIND traces AS x
    WITH [i IN range(0, size($traversals) - 1) WHERE $traversals[i] = x.name][0] AS t,
         [p IN x.paths WHERE NOT p.entry_no IN $have_entries] AS queue
    UNWIND range(0, size(queue) - 1) AS k
    WITH queue[k].decision_id AS decision_id, min(k * 10 + t) AS first_turn          // 같은 결정은 처음 꺼낸 차례 하나만
    ORDER BY first_turn
    RETURN collect(decision_id)[0..$max_graph_cases] AS picked
}
// DECISION_READ: [쿼리 2 와 같음] 고른 결정의 원문과 번호 항목
CALL (picked) {
    UNWIND range(0, size(picked) - 1) AS k
    MATCH (d:TCA_DECISION {decision_id: picked[k]})-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
    WHERE l.source_artifact_id IN $artifact_ids
    MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    MATCH (doc:TCA_DOC {doc_id: l.doc_id})
    CALL (d) {
        MATCH (d)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
        WITH i ORDER BY i.item_no
        RETURN collect({code_role_code: i.cd_role_cd, hs_code_raw: i.hs_cd_raw, hs6_code: i.hs6_cd, current_match_code: i.current_match_cd}) AS items
    }
    WITH k, d, l, s, doc, items ORDER BY k
    RETURN collect({pick_order: k + 1, classification_decision_id: d.decision_id, notice_entry_no: d.notice_entry_no,
                    item_name: d.item_nm, decision_ref_no: d.dcsn_ref_no, published_on: d.published_on,
                    meeting_label: d.meeting_label, agency_name: d.agency_nm, decision_status_code: d.dcsn_status_cd,
                    status_changed_on: d.status_changed_on, successor_entry_raw: d.successor_entry_raw,
                    heading_result_code: d.heading_result_cd, review_state: d.review_state,
                    goods_description: d.goods_desc, decision_reason: d.dcsn_reason,
                    source_locator: l.source_locator, location_body: substring(l.body, 0, 32000),
                    source_key: s.source_key, canonical_url: doc.canonical_url, items: items}) AS decisions
}
RETURN traces, decisions
```

처리 순서: (1) `TRAVERSE`: 네 갈래를 `UNION ALL`로 묶는다. 갈래마다 `ORDER BY published_on DESC, entry_no`와 `LIMIT $limit`을 가진다. 각 행은 경로 노드가 속한 원천 파일 ID 목록 `sources`를 갖는다. (2) `TRACE`: `sources`가 모두 `$allowed_ids`에 든 경로만 탐색별로 모은다. (3) `GRAPH_PICK`: `$have_entries`의 연번을 뺀 뒤 탐색 종류를 번갈아 하나씩 꺼내(라운드 `k`, 계획 순서 `t`) 같은 결정은 처음 꺼낸 차례만 남기고 앞 `$max_graph_cases`건을 고른다. 이전 `documents()`의 선택 순서와 같다. (4) `DECISION_READ`: 고른 결정의 원문과 번호 항목을 3.3.3과 같은 키로 읽는다. `TCA_EVIDENCED_BY` 통과는 원천 파일 필터이며 hop 수에 넣지 않는다(그림의 회색 점선). 시작 노드 선정 규칙은 5.4절에 있다.


##### 갈래별 경로 모양

###### 3.2.3.1 `reclassification` 갈래: 재변경 후보

관계 탐색 4종은 모두 `LIMIT $limit`(`GRAPH_PATH_LIMIT = 10`)과 `ORDER BY published_on DESC, entry_no`를 가진다. 각 행은 경로 노드가 속한 원천 파일 ID 목록 `sources`를 반환하고, 묶음의 `TRACE` 단계가 허용 목록의 부분집합인지 확인한다. 이 확인을 위한 `TCA_EVIDENCED_BY` 통과는 **원천 파일 필터**이며 hop 수에 넣지 않는다(그림의 회색 점선). 시작 노드 선정 규칙은 5.4절에 있다.

두 경로를 합친다. 하나는 **같은 종전공문을 인용한 다른 결정**(2-hop, 확정이 아닌 **후보**), 다른 하나는 원천에 기록된 **후속 결정**(1-hop, 방향 무관, 확정)이다.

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

###### 3.2.3.2 `same_hs6` 갈래: 같은 HS 6자리로 결정된 다른 사례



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

###### 3.2.3.3 `same_rule` 갈래: 같은 통칙·주를 인용한 결정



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

###### 3.2.3.4 `hs_hierarchy` 갈래: HS 계층 아래에서 결정된 사례



```mermaid
flowchart LR
    T["TCA_HS_CODE<br/>시작 코드 HS 7007"]:::db
    C1["TCA_HS_CODE<br/>HS 70071"]:::hop1
    C2["TCA_HS_CODE<br/>HS 700711"]:::hop2
    C3["TCA_HS_CODE<br/>HS 7007111000"]:::hop3
    I["TCA_DECISION_ITEM<br/>결정 품목"]:::hop3
    B["TCA_DECISION<br/>결정 사례 (연번 646)"]:::hop3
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

**복사 실행용 쿼리.** [07_graph_select_graph_bundle.cypher](실행쿼리/simple_project_graph/07_graph_select_graph_bundle.cypher). 대표 질문 2(연번 563과 같은 HS6로 결정된 다른 사례)의 값이다: `$traversals = ['same_hs6']`, `$entries = [563]`, `$rule_entries = [563]`, `$locators = []`, `$codes = []`, 결정·규정·HS 코드 허용 원천, `$have_entries = [563]`(묶음 B에서 이미 읽은 연번), `$limit = 10`, `$max_graph_cases = 4`. 이전 개별 탐색 문장의 값 쿼리는 [이전_개별탐색](실행쿼리/simple_project_graph/이전_개별탐색/) 폴더에 남겼다.

<details><summary>복사 실행용 쿼리 펼치기</summary>

```cypher
// ============================================================================
// 조회명 : select_graph_bundle (복사 실행용)
// 값     : $traversals = ['same_hs6'] (대표 질문 2: 연번 563 과 같은 HS6 로 결정된 다른 사례)
//          $entries = [563], $rule_entries = [563], $locators = [], $codes = [] (same_hs6 만 실행)
//          $decision_sources = ['20261211_000017'], $rule_sources = ['20261211_000018'], $code_sources = HS 코드 원천 4개
//          $allowed_ids = 위 원천 합집합, $have_entries = [563] (연번 563 은 묶음 B 에서 이미 읽음)
//          $artifact_ids = ['20261211_000017'], $limit = 10, $max_graph_cases = 4 (설정 상수)
// 구분   : 복사 실행용. 2026-12-20 읽기 전용 재현 실행에서 실행했다(결과 요약은 첫 줄). 읽기 전용 세션에서 실행할 것
// ============================================================================
// TRAVERSE: 계획에 없는 탐색은 ['same_hs6'] 에 이름이 없어 0행
CALL () {
    // 1. reclassification: [개별 문장과 같은 계산] 같은 종전공문을 인용한 결정(후보) 또는 원천에 기록된 후속 결정
    MATCH (a:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
    WHERE 'reclassification' IN ['same_hs6'] AND a.notice_entry_no IN [563] AND la.source_artifact_id IN ['20261211_000017']
    CALL (a) {
        MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
        WHERE b <> a
        RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT p.ref_key) AS shared
        UNION
        MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
        RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
    }
    MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN ['20261211_000017']
    WITH {start_entry: a.notice_entry_no, start_date: a.published_on, via: via, shared: shared,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [la.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'reclassification' AS name, row
    UNION ALL
    // 2. same_hs6: [개별 문장과 같은 계산] 같은 HS6 로 결정된 다른 사례
    MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
          <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
    WHERE 'same_hs6' IN ['same_hs6'] AND a.notice_entry_no IN [563] AND b <> a
    MATCH (a)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
    MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE la.source_artifact_id IN ['20261211_000017'] AND lb.source_artifact_id IN ['20261211_000017']
    WITH {start_entry: a.notice_entry_no, hs6: h.hs6_code, start_item: i.item_key, item: j.item_key,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [la.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'same_hs6' AS name, row
    UNION ALL
    // 3. same_rule: [개별 문장과 같은 계산] 같은 통칙·주를 인용한 결정
    MATCH (r:TCA_RULE)
    WHERE 'same_rule' IN ['same_hs6'] AND r.source_artifact_id IN ['20261211_000018']
      AND (r.source_locator IN []
           OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r) WHERE s.notice_entry_no IN [563] })
    MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN ['20261211_000017'] AND NOT b.notice_entry_no IN [563]
    WITH {rule_key: r.location_key, rule: r.source_locator, decision_id: b.decision_id, entry_no: b.notice_entry_no,
          published_on: b.published_on, sources: [r.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'same_rule' AS name, row
    UNION ALL
    // 4. hs_hierarchy: [개별 문장과 같은 계산] 적힌 코드에서 하위 코드로 내려가 그 코드로 결정한 사례
    MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})
    WHERE 'hs_hierarchy' IN ['same_hs6'] AND top.hs_code IN [] AND top.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
    MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
    WHERE all(n IN nodes(path) WHERE n.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'])
    MATCH (c)<-[:TCA_DECIDED_AS]-(i:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN ['20261211_000017']
    WITH {codes: [n IN nodes(path) | n.hs_code], name: c.nm_ko, item: i.item_key,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [n IN nodes(path) | n.source_artifact_id] + [lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'hs_hierarchy' AS name, row
}
// TRACE: [묶음 전 Python explore 와 같은 판정] 경로의 원천이 모두 허용 원천인 것만, 탐색별 순서 유지
WITH name, row
ORDER BY name, row.published_on DESC, row.entry_no
WITH name, [r IN collect(row) WHERE all(x IN r.sources WHERE x IN ['20261211_000017', '20261211_000018', '20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'])] AS paths
WITH collect({name: name, paths: paths}) AS traces
// GRAPH_PICK: [묶음에서 DB 로 옮김] 이미 근거에 있는 연번을 빼고, 탐색 종류를 번갈아(라운드 k, 계획 순서 t) 새 결정 4 건 (현재 Python documents)
CALL (traces) {
    UNWIND traces AS x
    WITH [i IN range(0, size(['same_hs6']) - 1) WHERE ['same_hs6'][i] = x.name][0] AS t,
         [p IN x.paths WHERE NOT p.entry_no IN [563]] AS queue
    UNWIND range(0, size(queue) - 1) AS k
    WITH queue[k].decision_id AS decision_id, min(k * 10 + t) AS first_turn          // 같은 결정은 처음 꺼낸 차례 하나만
    ORDER BY first_turn
    RETURN collect(decision_id)[0..4] AS picked
}
// DECISION_READ: [묶음 B 와 같음] 고른 결정의 원문과 번호 항목
CALL (picked) {
    UNWIND range(0, size(picked) - 1) AS k
    MATCH (d:TCA_DECISION {decision_id: picked[k]})-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
    WHERE l.source_artifact_id IN ['20261211_000017']
    MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    MATCH (doc:TCA_DOC {doc_id: l.doc_id})
    CALL (d) {
        MATCH (d)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
        WITH i ORDER BY i.item_no
        RETURN collect({code_role_code: i.cd_role_cd, hs_code_raw: i.hs_cd_raw, hs6_code: i.hs6_cd, current_match_code: i.current_match_cd}) AS items
    }
    WITH k, d, l, s, doc, items ORDER BY k
    RETURN collect({pick_order: k + 1, classification_decision_id: d.decision_id, notice_entry_no: d.notice_entry_no,
                    item_name: d.item_nm, decision_ref_no: d.dcsn_ref_no, published_on: d.published_on,
                    meeting_label: d.meeting_label, agency_name: d.agency_nm, decision_status_code: d.dcsn_status_cd,
                    status_changed_on: d.status_changed_on, successor_entry_raw: d.successor_entry_raw,
                    heading_result_code: d.heading_result_cd, review_state: d.review_state,
                    goods_description: d.goods_desc, decision_reason: d.dcsn_reason,
                    source_locator: l.source_locator, location_body: substring(l.body, 0, 32000),
                    source_key: s.source_key, canonical_url: doc.canonical_url, items: items}) AS decisions
}
RETURN traces, decisions
```

</details>

**반환 구조.** **한 행**이 나온다.

| 키 | 한글 설명 |
|---|---|
| `traces` | 탐색별 `{name, paths}` 목록. `paths`는 허용 원천만 지난 경로이며 갈래마다 아래 키를 갖는다 |
| `decisions` | 새로 고른 결정 목록(최대 `$max_graph_cases`건). 항목 키는 3.3.3과 같은 결정 키에 `pick_order`를 더했다 |

갈래별 경로 키:

`reclassification` (경로 한 건당 한 행)

| 키 | 한글 설명 |
|---|---|
| `start_entry`, `start_date` | 시작 연번, 시작 공표일 |
| `via` | 연결 경로 이름. `TCA_CITES_PRIOR`이면 **재변경 후보**(`confirmed = False`, 확정된 법적 변경 이력이 아님), `TCA_REPLACED_BY`·`TCA_REPLACES`이면 원천에 기록된 후속·선행 결정으로 **확정** |
| `shared` | 공통 종전공문 번호 목록 |
| `decision_id`, `entry_no`, `published_on` | 도착 결정 ID·연번·공표일 |
| `sources` | 경로가 닿은 원천 파일 ID(Python이 허용 목록의 부분집합인지 재확인) |

`same_hs6` (경로 한 건당 한 행. 모두 확정 관계다)

| 키 | 한글 설명 |
|---|---|
| `start_entry` | 시작 연번 |
| `hs6` | 두 결정이 공유한 HS 6자리 |
| `start_item`, `item` | 시작·도착 품목 키(`연번:품목순번`) |
| `decision_id`, `entry_no`, `published_on` | 도착 결정 ID·연번·공표일 |
| `sources` | 경로가 닿은 원천 파일 ID |

`same_rule` (규정 한 건 × 결정 한 건당 한 행. 모두 확정 관계다)

| 키 | 한글 설명 |
|---|---|
| `rule_key`, `rule` | 규정 위치 키, 규정 위치 표기 |
| `decision_id`, `entry_no`, `published_on` | 도착 결정 ID·연번·공표일 |
| `sources` | 규정·결정의 원천 파일 ID |

`hs_hierarchy` (경로 한 건당 한 행. 모두 확정 관계다)

| 키 | 한글 설명 |
|---|---|
| `codes` | 시작 코드부터 도착 코드까지의 계층 경로(예: `7007 → 70071 → …`) |
| `name` | 도착 코드 품명 |
| `item` | 결정 품목 키 |
| `decision_id`, `entry_no`, `published_on` | 결정 ID·연번·공표일 |
| `sources` | 경로의 모든 코드와 결정 위치의 원천 파일 ID |

**실제 실행 결과.** **[실행 12-20 재현]** 위 복사 실행용 쿼리로 한 행. `same_hs6` 경로 5건(연번 577·578·579·564·418, 모두 HS6 700719), 새 결정으로 577·578·579·564가 골라졌다(418은 `MAX_GRAPH_CASES = 4` 상한 밖). 묶음 전 코드와 경로 순서·고른 결정·원문 다이제스트가 같았다(7개 시나리오).

**갈래별 이전 기록 (묶음 전 개별 문장, 같은 `MATCH`·조건).**

| 갈래 | 질문과 시작값 | 결과 |
|---|---|---|
| `reclassification` | [기록 12-18] "연번 617 캐러멜 팝콘 결정과 같은 종전 고시를 인용한 다른 결정 사례가 있나요?"(시작 `[617]`) | 0건. 617이 인용한 종전공문을 인용한 다른 결정과 후속 결정 기록이 없었다 |
| `same_hs6` | [기록 12-18] "연번 563 … 같은 번호로 결정된 다른 결정 사례가 있나요?"(시작 `[563]`) | 경로 5개: 연번 577·578·579(2024-05-29), 564(2024-04-11), 418(2020-12-30). [실측 12-19] 같은 5건, 약 0.3~0.5초 |
| `same_rule` | [기록 12-18] "해석에 관한 통칙 제3호를 인용한 결정 사례에는 어떤 것이 있나요?"(`locators = ["해석에 관한 통칙 제3호"]`) | 경로 6개: 연번 634, 585, 565, 548, 467, 15 |
| `hs_hierarchy` | [기록 12-18] "HS 7007 아래 하위 번호로 결정된 사례를 알려 주세요."(시작 `7007`) | 결정 8건(563·564·577·578·579·620·646·418)이 기대 집합과 일치. 646·620은 `7007 → 70071 → 700711 → 7007111000`, 나머지는 `→ 700719 → 7007191000`을 거친 5-hop |

**묶음 D 성능.** 그래프 탐색 유형이 있는 4문항(`E1-G-01`~`E1-G-04`) × 5회에서 경로와 도착 결정이 20/20 일치했고, Neo4j 호출은 매번 1회였다(묶음 전 평균 2.55회). 묶음 전 시간(2026-12-19 저장 기준값, 평균/중앙값/P95 935.53 / 1,011.68 / 1,527.60 ms)과 묶음 후 DB 시간(434.80 / 306.58 / 1,125.33 ms)은 측정 날짜가 달라 같은 시각의 교대 비교가 아니므로 참고 값이다([전후 비교 10.2절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#102-그래프-관계-탐색-경로)).

**다음 단계로 넘기는 값.** `TradeGraphSearchService.explore`가 `traces`를 `path()`로 경로 텍스트·관계 설명·확정 여부로 바꾸고, `decision_cases`가 새 결정을 `CASE:` 근거 문서(`graph_documents`)로 조립하며, `link_evidence`가 읽은 원문과 기존 근거에 있는 결정에만 경로의 `evidence_id`를 잇는다. 시작값이 없어 건너뛴 탐색과 실행 실패(`FAILED`)는 추적(`graph_trace`)에 남는다. 후보 경로는 확정처럼 답하지 않도록 답변 지시와 `verification_agent`가 제한한다.

#### 3.2.4 `select_rate_codes`: 관세율 JSON 읽기

관세율은 **Cypher가 JSON 문자열을 읽고, Python이 JSON을 풀어 날짜·조건을 판정**한다. Cypher 안에서 날짜·협정 조건을 거르지 않는다(Oracle `select_rates`와 역할이 다르다).

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-2(조건부, 직접 관세율 질문의 품명 확인), R-10(조건부, `data_agent`). 원천은 R-1이 읽은 값 |
| 실행 시점·조건 | `plan.tariff`이고 수입국·HS 대상(최대 4개)이 있으며 제한되지 않은 영역이 있을 때. 허용 원천이 없으면 쿼리를 실행하지 않고 빈 결과. 캐시: 요청 안의 `_last_rates` |
| 호출 클래스·메서드 | R-10: `data_agent` → `TradeWorkflowService.data_work` → `TradeSearchService.tariffs` → `read_rates` → `TradeRepository.rates_for(…, artifacts)` → `select("select_rate_codes")` (원천 목록은 R-1이 읽은 값을 `artifacts_for`로 넘김). R-2: `direct_analysis` → `is_official_name` → `read_rates` → 같은 경로 |
| 조회 목적 | 요청한 관세 영역·HS 6자리의 세율 묶음을 **JSON 속성 그대로** 읽어 온다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 수입 관세 영역 | `list(territories)` | `["KOR"]` |
| `$hs6_codes` | HS 6자리 | `list(dict.fromkeys(hs6_codes))` | 예: `["330499"]` |
| `$artifact_ids` | 정책이 기준일에 허용한 세율 원천 | 3.3.4 결과 → `policy.tariff_sources(원천, 기준일)[0]` | 문자열 목록 |
| `$name_ids` | 품명 허용 원천 | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_rate_codes -->
```cypher
// ============================================================================
// 조회명   : select_rate_codes (관세율 JSON 읽기)
// 목적     : 관세 영역·HS6의 세번 노드와 세율 JSON, 묶음 상수 JSON, 품명을 읽는다
// 시작점   : TCA_TARIFF_SET (territory_cd IN $territories)
// 탐색 관계 : TCA_IN_HS6, TCA_FROM_SOURCE, TCA_RATE_FOR (각 1-hop, 값을 읽는 매칭이며 탐색 경로 아님)
// 입력     : $territories, $hs6_codes, $artifact_ids, $name_ids
// 반환     : 영역·HS6·세번, 세율 JSON, 묶음 상수 JSON 3종, 원천 파일, 출처, 품명
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_rate_codes)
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

처리 순서: (1) 허용된 세율 묶음을 영역으로 고른다. (2) 묶음의 세번 노드 중 요청한 HS6에 속하는 것을 찾는다. (3) 원천 파일의 출처를 잇고, 있으면 품명을 `OPTIONAL MATCH`로 붙인다. (4) 세번 순으로 돌려준다. 관계 통과는 `TCA_TARIFF_CODE -IN_HS6→ TCA_HS6`(1-hop), `TCA_ARTIFACT -FROM_SOURCE→ TCA_SOURCE`(1-hop), `TCA_TARIFF_CODE -RATE_FOR→ TCA_HS_CODE`(1-hop, 선택)이며 모두 **값을 읽기 위한 매칭**이다.

**복사 실행용 쿼리.** [08_tariff_select_rate_codes.cypher](실행쿼리/simple_project_graph/08_tariff_select_rate_codes.cypher)(`$territories = ['KOR']`, `$hs6_codes = ['330499']`, `$artifact_ids = ['20261211_000005']`, 품명 원천 4개, [실측 12-19]와 같은 값).

<details><summary>복사 실행용 쿼리 펼치기</summary>

```cypher
// 관세율: 영역별 관세율 묶음의 HS6 세번 노드(세율 JSON 속성)와 묶음 상수, 출처·품명
MATCH (s:TCA_TARIFF_SET)
WHERE s.territory_cd IN ['KOR'] AND s.source_artifact_id IN ['20261211_000005']
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})-[:TCA_IN_HS6]->(h:TCA_HS6)
WHERE h.hs6_code IN ['330499']
MATCH (a:TCA_ARTIFACT {source_artifact_id: s.source_artifact_id})-[:TCA_FROM_SOURCE]->(src:TCA_SOURCE)
OPTIONAL MATCH (t)-[:TCA_RATE_FOR]->(c:TCA_HS_CODE)
WHERE c.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
RETURN s.territory_cd AS territory_code, h.hs6_code AS hs6_code, t.hs_cd AS hs_code, t.rates_json AS rates_json,
       s.code_names_json AS code_names_json, s.entry_constants_json AS entry_constants_json,
       s.component_constants_json AS component_constants_json, s.source_artifact_id AS source_artifact_id,
       a.file_nm AS file_name, a.source_as_of AS source_as_of, src.source_key AS source_key,
       c.nm_ko AS name_ko, c.nm_en AS name_en
ORDER BY hs_code

```

</details>

**반환 구조.** 세번 한 건당 한 행.

| 키 | 한글 설명 |
|---|---|
| `territory_code`, `hs6_code` | 관세 영역 코드, HS 6자리 |
| `hs_code` | 국가 세번 |
| `rates_json` | 세번 노드의 세율 항목 배열(JSON 문자열). 항목 키: `tariff_entry_id`, `hs6_cd`, `national_cd_raw`, `rate_kind_cd`, `agreement_label`, `origin_country_cd`, `origin_condition`, `usage_cd`, `rate_form_cd`, `combine_rule_cd`, `rate_expression`, `valid_start_date`, `valid_end_date`, `basis_raw`, `note_text`, `sheet_no`, `row_no`와 구성 요소 배열 `components`(`component_no`, `component_kind`, `rate_percent`, `unit_amt`, `currency_cd`, `qty_unit`, `condition_text`) |
| `code_names_json` | 세율 구분·용도 부호의 이름표 JSON |
| `entry_constants_json`, `component_constants_json` | 모든 항목·구성 요소에 같은 값을 한 번만 저장한 상수 JSON |
| `source_artifact_id`, `file_name`, `source_as_of`, `source_key` | 원천 파일 ID·파일명·기준일, 출처 키 |
| `name_ko`, `name_en` | 품명(품명 원천이 허용될 때만) |

**실제 실행 결과.** **[실행 12-20 재현]** 4행(세번 3304991000·3304992000·3304993000·3304999000). [기록 12-18]·[실측 12-19] 같은 값에서 세번 4개를 풀어 표시 행 124행(29 + 31 + 32 + 32), 약 1.2초였고, Oracle `select_rates`의 사용자 실행 결과(124행, 같은 세번별 분포)와 같다.

**다음 단계로 넘기는 값.** `rates_for`가 JSON을 풀어 유효기간·협정 조건을 판정한 세율 행 `{(영역, HS6): [세율 행]}`을 만들고([5.5절](#55-관세율-json-해석과-날짜조건-판정)), `tariff_document()`가 `TARIFF:KOR:<HS6>` 근거 문서를 만든다. 같은 정책 서명·영역·HS·기준일이면 `_last_rates`로 재사용한다.

#### 3.2.5 `select_usage_policy`: 원천 파일별 사용 판정

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-12(요청 끝, 요청마다 1회). 요청 시작의 정책과 화면 앱 시작 때의 정책(I-3)은 `select_plan_bundle`이 읽는다 |
| 실행 시점·조건 | 요청마다 항상, 응답을 만들기 직전. 결과는 서명 비교에만 쓰고 보관하지 않는다. R-1의 서명이 코퍼스 키와 다르면 요청 중 첫 `corpus` 접근에서 I-4·I-5를 다시 실행하고, R-12의 서명이 R-1과 다르면 결과를 모두 버린다(`POLICY_CHANGED`). `load_policy()`는 (서명, 조회 당일)이 바뀌면 I-1·I-2 캐시도 지운다 |
| 호출 클래스·메서드 | 공통: `TradeRepository.load_policy()` → `select("select_usage_policy")` → `DataUsagePolicy(rows)`. 호출자: R-12 `TradeGraphController.build_result` |
| 조회 목적 | 원천 파일마다 사용 판정과 출처의 이용 조건(`sql_allowed`·`rag_allowed`·`embedding_allowed`·`graph_allowed`)을 읽어 Python `DataUsagePolicy`가 허용 원천 목록을 만들게 한다 |

**입력 파라미터.** 없음(전체를 읽는다).

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_usage_policy -->
```cypher
// ============================================================================
// 조회명   : select_usage_policy (원천 파일별 사용 판정 + 이용 조건)
// 목적     : 원천 파일별 사용 판정과 출처의 이용 조건을 읽어 허용 원천 목록의 재료로 쓴다
// 시작점   : TCA_ARTIFACT (전체)
// 탐색 관계 : TCA_HAS_USAGE, TCA_FROM_SOURCE (각 1-hop, 값을 읽는 매칭)
// 입력     : 없음
// 반환     : 원천 파일 ID, 데이터 종류, 판정 순번, 적재 상태, 사용 판정, 배포 키, 기준일, 허용 여부 4종
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_usage_policy)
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

처리 순서: (1) 원천 파일마다 사용 판정을 잇는다. (2) 출처의 이용 조건을 잇는다. (3) 정렬해 돌려주면 Python이 데이터 종류별 최신 판정을 골라 기준일에 허용되는 원천 목록을 만든다.

**복사 실행용 쿼리.** [09_post_select_usage_policy.cypher](실행쿼리/simple_project_graph/09_post_select_usage_policy.cypher)(요청 끝 재확인). 묶음 전 화면 앱 시작 때 기록한 같은 문장은 [이전_경로/old_03](실행쿼리/simple_project_graph/이전_경로/old_03_init_select_usage_policy.cypher)에 있다.

**반환 구조.** 판정 이력 한 건당 한 행.

| 키 | 한글 설명 |
|---|---|
| `source_artifact_id` | 원천 파일 ID(Oracle과 같은 체계, 예: `20261211_000005`) |
| `data_kind_cd` | 데이터 종류 |
| `usage_no` | 판정 순번 |
| `load_state_cd` | 적재 상태 |
| `data_usage_cd` | 사용 판정 |
| `release_key` | 배포 키 |
| `source_as_of` | 원천 기준일 |
| `sql_allowed`, `rag_allowed`, `embedding_allowed`, `graph_allowed` | 출처 이용 조건의 SQL·RAG·임베딩·그래프 허용 여부(Oracle과 달리 그래프 허용이 있다) |

**실제 실행 결과.** [실행 12-20 재현] 묶음 A의 `USAGE` 행이 14행이었다. 이 문장은 같은 `MATCH`라 같은 시점이면 같은 행을 돌려주며, 요청 안에서 두 결과가 같은지가 중요하다.

**다음 단계로 넘기는 값.** `build_result`가 요청 시작 정책의 서명과 비교해 다르면 결과를 버리고 `WITHHELD`(`POLICY_CHANGED`)로 바꾼다. `load_policy`는 서명·날짜가 바뀌었으면 영역·출처 캐시도 지운다.

### 3.3 조건부 쿼리 (묶음을 쓰지 않는 분기와 보충)

비교 질문과 넓힌 재검색은 묶음 B 대신 아래 세 쿼리를 따로 부른다. `select_tariff_artifacts`는 묶음 A에 없는 관세 영역을 보충할 때만 실행된다.

#### 3.3.1 `select_fused_chunks`: 벡터 검색·RRF·상위 후보 통합 Cypher

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-5 (조건부, 검색어마다 1회. **비교 질문·검색어 여럿·넓힌 재검색일 때만**. 일반 질문은 묶음 B(R-4)가 같은 검색을 한다). R-11 넓힌 재검색에서 다시 실행 |
| 실행 시점·조건 | `plan.search`가 참일 때. 검색어(`plan.queries`)마다 임베딩을 한 번 만들고, 같은 검색어의 Kiwi+BM25 순위(사례·규정 각 최대 20)를 먼저 계산한 뒤 이 Cypher를 1회 실행한다. 캐시 없음 |
| 호출 클래스·메서드 | `retrieval_agent` → `TradeWorkflowService.retrieval_work` → `TradeSearchService.find_evidence` → `search_fused(query, vector, top)` → `TradeRepository.fused_chunks` → `select("select_fused_chunks")` |
| 조회 목적 | 결정 사례와 해석 규정 두 종류의 **벡터 순위**와 Python이 전달한 **키워드(BM25) 순위**를 RRF로 합쳐 종류별 상위 후보를 **한 번의 호출**로 고른다. 순위·점수를 결과 열로 남긴다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$vector` | 질문(검색어) 임베딩 | `embed(query)` | 1,536차원 실수 목록 |
| `$candidate_count` | 벡터 인덱스에서 먼저 받는 후보 수 | 고정 `1000` | 1000 |
| `$case_keyword_ids` | 결정 사례 BM25 순위. **목록 순서가 순위**(1부터) | `corpus.search_chunks(query, CASE_KIND, SEARCH_TOP_K)` | 청크 ID 문자열 목록, 최대 20 |
| `$rule_keyword_ids` | 해석 규정 BM25 순위 | `corpus.search_chunks(query, RULE_KIND, SEARCH_TOP_K)` | 위와 같음 |
| `$case_artifact_ids` | 결정 사례 허용 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH)` | 문자열 목록 |
| `$rule_artifact_ids` | 해석 규정 허용 원천 파일 ID | `policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH)` | 문자열 목록 |
| `$search_count` | 종류별 벡터 상위 개수 | `SEARCH_TOP_K` | 20 |
| `$rrf_c` | RRF 상수 | `RRF_C` | 60 |
| `$fused_count` | 종류별 최종 후보 개수 | `FUSED_TOP_K`, 넓힌 재검색은 `FUSED_TOP_K * 2` | 12 또는 24 |

**파라미터 Cypher 원문**

<!-- query-verbatim: cypher simple_project_graph select_fused_chunks -->
```cypher
// name: select_fused_chunks
// 통합 검색: 키워드(BM25 순위, Python 전달) + 벡터(코사인) 순위를 RRF 로 합쳐 종류별 상위 후보를 한 번에 낸다.
// 단계: VECTOR_SEARCH -> KEYWORD_SEARCH -> RRF_RANKING -> TOP_CANDIDATES. 결정 사례와 해석 규정을 한 문장으로 처리한다.
// RRF 점수 = 1 / ($rrf_c + 순위) 의 합이며 동점은 청크 ID 순서다. 벡터 점수는 (1 + 코사인) / 2 라서 2 * 점수 - 1 로 코사인 유사도를 되돌린다.
// 허용 원천은 벡터 후보에서 거른다. 키워드 순위는 Python 이 이미 허용 코퍼스에서 만든 목록이다.
CALL () {
    // VECTOR_SEARCH: 인덱스 후보를 받아 허용 원천만 남기고 종류별 점수 순위를 매긴다
    CALL db.index.vector.queryNodes('TCA_CHUNK_EMBEDDING', $candidate_count, $vector) YIELD node, score
    MATCH (node)-[:TCA_OF_DOC]->(d:TCA_DOC)
    MATCH (node)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
    WHERE (d.doc_kind = 'CLASSIFICATION_DECISION' AND f.source_artifact_id IN $case_artifact_ids)
       OR (d.doc_kind = 'CLASSIFICATION_RULE' AND f.source_artifact_id IN $rule_artifact_ids)
    WITH d.doc_kind AS document_kind, node.chunk_id AS chunk_id, score
    ORDER BY document_kind, score DESC, chunk_id
    WITH document_kind, collect({chunk_id: chunk_id, score: score})[0..$search_count] AS ranked
    UNWIND range(0, size(ranked) - 1) AS i
    RETURN document_kind, ranked[i].chunk_id AS chunk_id, i + 1 AS vector_rank, 2.0 * ranked[i].score - 1.0 AS similarity, null AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: 결정 사례의 BM25 순위 (목록의 순서가 순위, 1부터)
    UNWIND range(0, size($case_keyword_ids) - 1) AS i
    RETURN 'CLASSIFICATION_DECISION' AS document_kind, $case_keyword_ids[i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: 해석 규정의 BM25 순위
    UNWIND range(0, size($rule_keyword_ids) - 1) AS i
    RETURN 'CLASSIFICATION_RULE' AS document_kind, $rule_keyword_ids[i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
}
// RRF_RANKING: 같은 청크의 벡터·키워드 순위를 합치고 순위 역수를 더한다
WITH document_kind, chunk_id, max(vector_rank) AS vector_rank, max(keyword_rank) AS keyword_rank, max(similarity) AS similarity
WITH document_kind, chunk_id, vector_rank, keyword_rank, similarity,
     CASE WHEN vector_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat($rrf_c) + vector_rank) END
   + CASE WHEN keyword_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat($rrf_c) + keyword_rank) END AS rrf_score
ORDER BY document_kind, rrf_score DESC, chunk_id
// TOP_CANDIDATES: 종류별 상위 $fused_count 건과 최종 순위
WITH document_kind, collect({chunk_id: chunk_id, vector_rank: vector_rank, keyword_rank: keyword_rank,
                             similarity: similarity, rrf_score: rrf_score})[0..$fused_count] AS top
UNWIND range(0, size(top) - 1) AS i
RETURN document_kind, top[i].chunk_id AS chunk_id, top[i].vector_rank AS vector_rank, top[i].keyword_rank AS keyword_rank,
       top[i].similarity AS similarity, top[i].rrf_score AS rrf_score, i + 1 AS final_rank
ORDER BY document_kind, final_rank
```

처리 순서: (1) 벡터 검색(`CALL () { … }` 안): 벡터 인덱스에서 후보 `$candidate_count`개를 받아 문서·위치 노드를 잇고, 종류별 허용 원천 파일만 남긴 뒤 종류별로 점수순(동점은 청크 ID순)으로 정렬해 상위 `$search_count`개에 벡터 순위(1부터)를 매긴다. 유사도는 `2.0 * 점수 - 1.0`(Neo4j 점수 = `(1 + 코사인) / 2`)이다. (2) 키워드(`UNION ALL` 두 구간): 사례·규정의 순위 목록을 `UNWIND range(...)`로 펼쳐 목록 순서를 키워드 순위로 쓴다. (3) 결합: 같은 청크의 벡터·키워드 순위를 `max()`로 한 행에 합치고 `CASE`로 `1/($rrf_c+순위)`를 더한다(순위가 없으면 0). (4) 후보: 종류별로 점수 내림차순(동점은 청크 ID순) 정렬해 `collect(...)[0..$fused_count]`로 자르고 `UNWIND`로 최종 순위를 붙인다. 이 Cypher의 `TCA_OF_DOC`, `TCA_CHUNK_STARTS_AT`는 문서 종류와 원천 파일을 **확인**하는 관계이며 hop 수에 넣지 않는다.

**복사 실행용 쿼리.** [조건부/10_retrieval_select_fused_chunks.cypher](실행쿼리/simple_project_graph/조건부/10_retrieval_select_fused_chunks.cypher). 실제 질문 벡터(1,536개 실수)를 그대로 넣어 파일이 길다. 문서에는 싣지 않는다.

**반환 구조.** 청크 한 건당 한 행, 종류별 최대 12행(넓힌 재검색은 최대 24행).

| 키 | 한글 설명 |
|---|---|
| `document_kind` | 문서 종류 |
| `chunk_id` | 청크 ID |
| `vector_rank` | 벡터 순위(없으면 `null`) |
| `keyword_rank` | 키워드 순위(없으면 `null`) |
| `similarity` | 코사인 유사도(`2 × 점수 − 1`, 벡터 상위가 아니면 `null`) |
| `rrf_score` | RRF 점수 |
| `final_rank` | 종류별 최종 순위 |

**실제 실행 결과.** [실측 12-19 통합 후] 44문항 × 종류 2로 1차 통합 전 분리 방식(`search()`)과 비교해 **불일치 0**이었다([전후 비교 2절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#2-동등성-측정)). 묶음 B의 `chunks`는 같은 계산이며 2026-12-20 44문항 비교에서 fused 청크 순서가 44/44 일치했다.

**다음 단계로 넘기는 값.** `fused_rows`가 `{종류: [순위 행]}`을 돌려주고 `search_fused`가 `ChunkHit` 목록을 만든다. 검색어가 여럿이면 `merge_hits`가 다시 RRF로 합친다([5.3절](#53-rrf-결합-소스통합)). 결정 사례 청크의 결정 ID는 3.3.3 `select_decisions`로 간다.

#### 3.3.2 `select_decision_ids_by_entry`: 질문 연번 → 결정 ID

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-6 (조건부, R-5 경로에서 연번이 있을 때. 묶음 B는 같은 조건을 안에서 처리한다) |
| 실행 시점·조건 | 질문에 연번이 있을 때만. 없으면 쿼리 없이 빈 목록. 캐시 없음 |
| 호출 클래스·메서드 | `find_evidence` → `case_documents` → `TradeRepository.decision_ids_by_entry(policy, analysis.entry_numbers)` → `select("select_decision_ids_by_entry")` |
| 조회 목적 | 질문에 적힌 고시 연번을 결정 ID로 바꾼다. 허용 원천에 결정 원문 위치가 있는 결정만 돌려준다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 질문이 지정한 고시 연번 | `analysis.entry_numbers` | 정수 목록(예: `[563]`) |
| `$artifact_ids` | 허용된 결정 사례 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_decision_ids_by_entry -->
```cypher
// ============================================================================
// 조회명   : select_decision_ids_by_entry (고시 연번 → 결정 ID)
// 목적     : 질문이 지정한 연번의 결정 ID를 구한다 (허용 원천에 원문이 있는 결정만)
// 시작점   : TCA_DECISION (notice_entry_no IN $entries)
// 탐색 관계 : TCA_EVIDENCED_BY (원천 파일 확인용, hop 아님)
// 입력     : $entries, $artifact_ids
// 반환     : classification_decision_id (결정 ID), notice_entry_no (고시 연번)
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_decision_ids_by_entry)
// ============================================================================
MATCH (d:TCA_DECISION)                                                          // 품목분류 결정 사례
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치
      (l:TCA_LOC)                                                               // 결정 원문 위치 (문서 위치)
WHERE d.notice_entry_no IN $entries                                             // 질문이 지정한 연번
  AND l.source_artifact_id IN $artifact_ids                                     // 허용된 원천 파일만
RETURN d.decision_id AS classification_decision_id,                             // 결정 ID
       d.notice_entry_no AS notice_entry_no                                     // 고시 연번
ORDER BY notice_entry_no                                                        // 연번 순
```

처리 순서: 연번이 일치하는 결정의 원문 위치를 잇고 원천 파일이 허용된 것만 남겨 연번 순으로 돌려준다.

**복사 실행용 쿼리.** [조건부/11_entry_select_decision_ids_by_entry.cypher](실행쿼리/simple_project_graph/조건부/11_entry_select_decision_ids_by_entry.cypher)(`[617]`, 허용 원천 `['20261211_000017']`).

**반환 구조.** | 키 | 한글 설명 |
|---|---|
| `classification_decision_id` | 결정 ID |
| `notice_entry_no` | 고시 연번 |

**실제 실행 결과.** 이 문장 단독의 행 기록은 없다. [기록 12-18] 질문 "연번 563 …"이 같은 조회를 사용했고, 같은 연번은 묶음 B 재현 실행에서 `pick_order` 1의 결정으로 나왔다(3.2.2).

**다음 단계로 넘기는 값.** 결정 ID 목록. 검색 결과보다 앞에 두어 상한(`MAX_CASES = 5`, 넓힌 재검색 8, 비교 대상 수만큼 추가)까지 3.3.3 `select_decisions`로 넘긴다. 질문의 연번 자체(`analysis.entry_numbers`)는 관계 탐색의 시작 연번으로도 쓰인다.

#### 3.3.3 `select_decisions`: 결정 원문과 번호 항목 통합 Cypher

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-5(비교 질문의 후보 일괄 확인), R-7(비교·재검색의 근거 결정 조회. 일반 질문의 근거 결정은 묶음 B, 관계 탐색의 도착 결정은 묶음 D가 읽는다). R-11에서 다시 실행 |
| 실행 시점·조건 | R-7: 결정 ID가 하나 이상. R-5: 비교 대상이 둘 이상인 질문에서 대상마다 후보 결정 전체로 1회. 캐시 없음 |
| 호출 클래스·메서드 | R-7: `find_evidence` → `case_documents` → `TradeRepository.decision_documents` → `decision_document_map` → `select("select_decisions")`. R-5: `find_evidence` → `matching_hits` → `decision_document_map` |
| 조회 목적 | 결정 ID마다 결정 메타데이터, **결정 원문**(문서 위치 노드의 `body`), **결정에 딸린 번호 항목(HS 번호)** 을 한 번에 읽는다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$ids` | 읽을 결정 ID | R-7 `case_documents`의 ID, R-5 대상 검색 순위의 결정 ID | 문자열 목록 |
| `$artifact_ids` | 허용된 결정 사례 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-verbatim: cypher simple_project_graph select_decisions -->
```cypher
// name: select_decisions
// 결정 사례 본문과 원천
MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
WHERE d.decision_id IN $ids AND l.source_artifact_id IN $artifact_ids
MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
MATCH (doc:TCA_DOC {doc_id: l.doc_id})
// 결정에 딸린 추출 번호 항목을 같은 행의 목록으로 묶는다 (별도 항목 조회 없음, 항목 순서 유지)
CALL (d) {
    MATCH (d)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
    WITH i ORDER BY i.item_no
    RETURN collect({code_role_code: i.cd_role_cd, hs_code_raw: i.hs_cd_raw, hs6_code: i.hs6_cd, current_match_code: i.current_match_cd}) AS items
}
RETURN d.decision_id AS classification_decision_id, d.notice_entry_no AS notice_entry_no, d.item_nm AS item_name,
       d.dcsn_ref_no AS decision_ref_no, d.published_on AS published_on, d.meeting_label AS meeting_label,
       d.agency_nm AS agency_name, d.dcsn_status_cd AS decision_status_code, d.status_changed_on AS status_changed_on,
       d.successor_entry_raw AS successor_entry_raw, d.heading_result_cd AS heading_result_code,
       d.review_state AS review_state, d.goods_desc AS goods_description, d.dcsn_reason AS decision_reason,
       l.source_locator AS source_locator, substring(l.body, 0, 32000) AS location_body,
       s.source_key AS source_key, doc.canonical_url AS canonical_url, items
```

처리 순서: (1) 요청한 결정 ID의 원문 위치를 잇고 허용 원천만 남긴다. (2) 출처와 문서를 잇는다. (3) 결정마다 `CALL (d) { … }`가 그 결정의 항목을 `item_no` 순서로 `collect({...})`해 `items` 한 열(맵 목록)로 만든다. 항목이 없으면 빈 목록이다. (4) 메타데이터와 원문(앞 32,000자), 항목 목록을 한 행으로 돌려준다. 정렬 지정은 없다.

**복사 실행용 쿼리.** [조건부/12_retrieval_select_decisions.cypher](실행쿼리/simple_project_graph/조건부/12_retrieval_select_decisions.cypher).

**반환 구조.** 결정 한 건당 한 행.

| 키 | 한글 설명 |
|---|---|
| `classification_decision_id`, `notice_entry_no` | 결정 ID, 고시 연번 |
| `item_name`, `decision_ref_no` | 품목명, 결정 고시 번호 |
| `published_on`, `meeting_label`, `agency_name` | 공표일, 회의 표기, 기관명 |
| `decision_status_code`, `status_changed_on` | 결정 상태 코드, 상태 변경일 |
| `successor_entry_raw`, `heading_result_code` | 후속 연번 원문, 호 결과 코드 |
| `review_state`, `goods_description`, `decision_reason` | 검토 상태, 물품 설명, 결정 이유 |
| `source_locator`, `location_body` | 원문 위치 표기, 결정 원문(최대 32,000자) |
| `source_key`, `canonical_url` | 출처 키, 원문 URL |
| `items` | 번호 항목 맵 목록: `code_role_code`(`PREVIOUS`·`DECIDED`), `hs_code_raw`, `hs6_code`, `current_match_code` |

**실제 실행 결과.** [실측 12-19 통합 후] 44문항의 후보 결정으로 1차 통합 전 방식과 비교해 **결정 상세 불일치 0**이었다. 비교 질문 10건(대상 물품 20개)의 `matching_hits`는 대상당 DB 호출 평균 7.35 → **1**, 대상당 시간 중앙값 2,353 → 309 ms, **선택된 결정 20/20 일치**였다([전후 비교 4절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#4-matching_hits-경로-측정-비교-질문)).

**다음 단계로 넘기는 값.** `decision_document_map`이 결정 ID → `CASE:<연번>` 근거 문서를 만든다. 결과는 `evidence`가 되어 `answer_agent`가 근거로 쓰고 `verification_agent`가 인용 ID를 대조한다. 비교 대상 확인 호출에서는 Python이 원문에 대상 품명이 있는 결정을 대상당 `TARGET_TOP_K = 2`건까지 고른다.

#### 3.3.4 `select_tariff_artifacts`: 영역별 관세율 원천 파일

| 항목 | 내용 |
|---|---|
| 실행 순서 | 보충(조건부). 요청 영역은 계획 단계에서 R-1이 함께 읽으므로, 계획에 없던 영역의 원천이 필요할 때만 실행 |
| 실행 시점·조건 | `TradeSearchService.artifacts_for`가 묶음 A에 없는 영역을 만났을 때 한 번(결과는 요청 안에 보관). 정상 경로의 질문에서는 실행되지 않는다. 묶음 A 이전에는 R-3(제한 확인)과 세율 조회 직전마다 실행되었다 |
| 호출 클래스·메서드 | 공통: `TradeRepository.tariff_artifacts(territories)` → `select("select_tariff_artifacts")`. 호출자: `TradeSearchService.artifacts_for`(보충), `TradeRepository.rates_for`(원천을 넘기지 않은 호출) |
| 조회 목적 | 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)의 원천 파일 ID를 찾는다. "자료 없음"과 "정책 제한"을 구분하고 세율 조회에 쓸 허용 원천을 정한다 |

**입력 파라미터**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 원천을 찾을 관세 영역 코드 | `list(territories)` (보충 대상 영역) | 문자열 목록 |

**파라미터 Cypher 원문**

<!-- query-source: cypher simple_project_graph select_tariff_artifacts -->
```cypher
// ============================================================================
// 조회명    : select_tariff_artifacts (영역별 관세율 원천 파일)
// 목적      : 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)의 원천 파일 ID 를 찾는다
// 시작점    : TCA_TERRITORY (territory_cd IN $territories)
// 탐색 관계 : TCA_HAS_USAGE (1-hop, 값을 읽는 매칭)
// 입력      : $territories (관세 영역 코드 목록)
// 반환      : territory_code (영역 코드), source_artifact_id (관세율 원천 파일 ID)
// 구분      : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: select_tariff_artifacts)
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

처리 순서: (1) 요청 영역 코드를 한 행씩 펼쳐 영역 노드를 찾는다. (2) 영역마다 그 영역의 관세율 묶음 원천과, 슬롯 이름이 `:<영역>`으로 끝나고 `TARIFF_RATE` 사용 판정이 있는 원천을 `UNION`으로 합친다.

**복사 실행용 쿼리.** [조건부/13_tariff_select_tariff_artifacts.cypher](실행쿼리/simple_project_graph/조건부/13_tariff_select_tariff_artifacts.cypher)(`['KOR']`). 계획 단계 값으로 기록한 [이전_경로/old_06](실행쿼리/simple_project_graph/이전_경로/old_06_plan_select_tariff_artifacts.cypher)은 묶음 전 경로의 기록이다.

**반환 구조.** | 키 | 한글 설명 |
|---|---|
| `territory_code` | 관세 영역 코드 |
| `source_artifact_id` | 관세율 원천 파일 ID |

**실제 실행 결과.** 묶음 A의 `TARIFF_ARTIFACT` 행과 같은 값이다. [실행 12-20 재현] 묶음 A에서 `KOR` → `20261211_000005` 1행이었다.

**다음 단계로 넘기는 값.** `artifacts_for`가 묶음 A의 원천에 없는 영역을 채운다. `policy.tariff_sources(원천, 기준일)`이 허용 원천과 제한 사유를 정하고 허용 원천은 `select_rate_codes`의 `$artifact_ids`가 된다.

### 3.4 실행 경로에 없는 비교용 문장

Cypher 파일에는 분리 방식 문장 두 개가 남아 있으나 **질문 처리 경로에서 실행되지 않는다** [소스].

| 문장 | 남아 있는 이유 | 호출하는 코드 |
|---|---|---|
| `select_chunks_by_vector` | 1차 통합 전후 동등성 비교용. 종류별 벡터 인덱스 상위 N개 | `TradeSearchService.search()` → `search_chunks_by_vector` (질문 처리 경로의 `find_evidence`는 `search_fused`만 호출) |
| `select_decision_items` | 1차 통합 전 번호 항목 조회 | 저장소의 조회 메서드가 이 문장을 호출하지 않는다(`decision_document_map`은 `items`를 쓴다) |

두 문장의 전체 Cypher·파라미터·반환 키는 같은 문장을 실제로 실행하는 기본형 [simple_graph 상세설계 3.3.1절](simple_graph_데이터_조회_상세설계.md#37-select_chunks_by_vector-코사인-벡터-검색)·[3.2.1절](simple_graph_데이터_조회_상세설계.md#310-select_decision_items-결정-품목hs-번호)에 있다.

## 4. 실제 값을 넣은 실행 쿼리

파라미터 자리에 실제 값을 넣은 Cypher 파일이다. Neo4j Browser·cypher-shell 같은 읽기 전용 세션에서 그대로 실행할 수 있다. 파일 이름 앞 번호는 1.1절의 실행 순서이고, 실행 경로에 따라 폴더를 나눴다. 질문 벡터는 실제 벡터를 넣은 것(조건부 10번)과 저장 청크 임베딩을 `MATCH`로 읽는 것(주 경로 06번)이 있다.

| 구분 | 번호 | 쿼리 | 파일 | 상세 |
|---|---|---|---|---|
| 초기화 | 01 | `select_territories` | [01_init_select_territories.cypher](실행쿼리/simple_project_graph/01_init_select_territories.cypher) | [3.1.1](#311-select_territories-관세-영역-이름) |
| 초기화 | 02 | `select_sources` | [02_init_select_sources.cypher](실행쿼리/simple_project_graph/02_init_select_sources.cypher) | [3.1.2](#312-select_sources-출처-표시-정보) |
| 초기화 | 03 | `select_chunks` | [03_init_select_chunks.cypher](실행쿼리/simple_project_graph/03_init_select_chunks.cypher) | [3.1.3](#313-select_chunks-bm25-색인용-청크-전체-읽기) |
| 초기화 | 04 | `select_hs_headings` | [04_init_select_hs_headings.cypher](실행쿼리/simple_project_graph/04_init_select_hs_headings.cypher) | [3.1.4](#314-select_hs_headings-hs6-품명과-상위-호-품명) |
| 주 경로 | 05 | `select_plan_bundle` (묶음 A) | [05_plan_select_plan_bundle.cypher](실행쿼리/simple_project_graph/05_plan_select_plan_bundle.cypher) | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| 주 경로 | 06 | `select_search_bundle` (묶음 B) | [06_retrieval_select_search_bundle.cypher](실행쿼리/simple_project_graph/06_retrieval_select_search_bundle.cypher) | [3.2.2](#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| 주 경로 | 07 | `select_graph_bundle` (묶음 D) | [07_graph_select_graph_bundle.cypher](실행쿼리/simple_project_graph/07_graph_select_graph_bundle.cypher) | [3.2.3](#323-select_graph_bundle-관계-탐색-4종새-결정-고르기결정-원문-묶음-d) |
| 주 경로 | 08 | `select_rate_codes` | [08_tariff_select_rate_codes.cypher](실행쿼리/simple_project_graph/08_tariff_select_rate_codes.cypher) | [3.2.4](#324-select_rate_codes-관세율-json-읽기) |
| 주 경로 | 09 | `select_usage_policy` (요청 끝) | [09_post_select_usage_policy.cypher](실행쿼리/simple_project_graph/09_post_select_usage_policy.cypher) | [3.2.5](#325-select_usage_policy-원천-파일별-사용-판정) |
| 조건부 | 10 | `select_fused_chunks` | [조건부/10_retrieval_select_fused_chunks.cypher](실행쿼리/simple_project_graph/조건부/10_retrieval_select_fused_chunks.cypher) | [3.3.1](#331-select_fused_chunks-벡터-검색rrf상위-후보-통합-cypher) |
| 조건부 | 11 | `select_decision_ids_by_entry` | [조건부/11_entry_select_decision_ids_by_entry.cypher](실행쿼리/simple_project_graph/조건부/11_entry_select_decision_ids_by_entry.cypher) | [3.3.2](#332-select_decision_ids_by_entry-질문-연번--결정-id) |
| 조건부 | 12 | `select_decisions` | [조건부/12_retrieval_select_decisions.cypher](실행쿼리/simple_project_graph/조건부/12_retrieval_select_decisions.cypher) | [3.3.3](#333-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| 조건부 | 13 | `select_tariff_artifacts` (보충) | [조건부/13_tariff_select_tariff_artifacts.cypher](실행쿼리/simple_project_graph/조건부/13_tariff_select_tariff_artifacts.cypher) | [3.3.4](#334-select_tariff_artifacts-영역별-관세율-원천-파일) |
| 비교용 | 21·22 | `select_chunks_by_vector` (사례·규정) | [비교용/21](실행쿼리/simple_project_graph/비교용/21_appendix_select_chunks_by_vector.cypher) · [비교용/22](실행쿼리/simple_project_graph/비교용/22_appendix_select_chunks_by_vector.cypher) | [3.4](#34-실행-경로에-없는-비교용-문장) |
| 비교용 | 23 | `select_decision_items` | [비교용/23_appendix_select_decision_items.cypher](실행쿼리/simple_project_graph/비교용/23_appendix_select_decision_items.cypher) | [3.4](#34-실행-경로에-없는-비교용-문장) |
| 이전 경로 | old_03 | `select_usage_policy` (묶음 전 화면 앱 시작 때) | [이전_경로/old_03_init_select_usage_policy.cypher](실행쿼리/simple_project_graph/이전_경로/old_03_init_select_usage_policy.cypher) | 지금은 묶음 A가 대신한다 |
| 이전 경로 | old_06 | `select_tariff_artifacts` (묶음 전 계획 단계) | [이전_경로/old_06_plan_select_tariff_artifacts.cypher](실행쿼리/simple_project_graph/이전_경로/old_06_plan_select_tariff_artifacts.cypher) | 지금은 묶음 A가 대신한다 |
| 이전 개별 탐색 | old_12~old_21 | 관계 탐색 4종 개별 문장과 도착 결정 `select_decisions` (묶음 D 전) | [이전_개별탐색](실행쿼리/simple_project_graph/이전_개별탐색/) 폴더 | 지금은 묶음 D가 대신한다. 소스에서는 삭제했다 |

- 05~07은 2026-12-20 읽기 전용 재현 실행에서 실행했고 결과 요약을 파일 첫 줄과 3.2절의 **실제 실행 결과**에 적었다. 나머지 파일도 같은 날 재현 실행에서 바인드 값을 기록한 것이다.
- 이전 경로·이전 개별 탐색 파일은 지난 실행 경로의 기록이다. 문장 비교나 성능 기준값을 다시 확인할 때만 쓴다.

## 5. Python 처리와 데이터 전달

### 5.1 이용 정책 필터와 파라미터

| Cypher | 파라미터 | 의미 |
|---|---|---|
| `select_plan_bundle` | `$territories` | 사용 판정 행(`USAGE`)과 영역별 관세율 원천(`TARIFF_ARTIFACT`)을 한 번에 읽는다. Python `DataUsagePolicy`가 `USAGE` 행으로 허용 원천 목록을 만든다 |
| `select_search_bundle` | `select_fused_chunks`의 파라미터 + `$entries`, `$artifact_ids`, `$max_cases` 5 | 검색·근거 결정 고르기·결정 원문 |
| `select_graph_bundle` | `$traversals`, `$entries`·`$rule_entries`·`$codes`·`$locators`, `$decision_sources`·`$rule_sources`·`$code_sources`, `$allowed_ids`, `$have_entries`, `$artifact_ids`, `$limit` 10, `$max_graph_cases` 4 | 관계 탐색 4종·허용 경로·새 결정 고르기·결정 원문 |
| `select_usage_policy` | (없음) | `TCA_ARTIFACT -HAS_USAGE→ TCA_USAGE`와 `-FROM_SOURCE→ TCA_SOURCE`로 원천 파일별 사용 판정과 허용 여부 4종을 읽고, Python `DataUsagePolicy`가 허용 원천 목록을 만든다 |
| `select_tariff_artifacts` | `$territories` | 영역별 세율 원천 |
| `select_chunks` | `$case_ids`, `$rule_ids` | 검색 허용 청크(BM25 입력) |
| `select_fused_chunks` | `$vector`, `$candidate_count` 1000, `$case_artifact_ids`, `$rule_artifact_ids`, `$case_keyword_ids`, `$rule_keyword_ids`, `$search_count` 20, `$rrf_c` 60, `$fused_count` 12 | 벡터 검색·RRF·상위 후보 |
| `select_decision_ids_by_entry` | `$entries`, `$artifact_ids` | 질문의 연번 → 결정 ID |
| `select_decisions` | `$ids`, `$artifact_ids` | 결정 원문·번호 항목(`substring(l.body, 0, 32000)`, `collect`) |
| `select_hs_headings` | `$as_of_date`, `$artifact_ids` | 기준일에 유효한 한국 HSK 판본의 6자리·4자리 품명 |
| `select_rate_codes` | `$territories`, `$hs6_codes`, `$artifact_ids`, `$name_ids` | 관세율 JSON |

원천 파일 ID는 Oracle과 같은 체계다(예: `20261211_000005`). 관계 탐색의 허용 원천은 `RAG_PATH`와 `GRAPH_PATH`가 모두 허용된 원천이다(`allowed_sources`). [실측 12-19]에서 `decision_sources`는 `["20261211_000017"]`, `code_sources`는 `["20261211_000001","20261211_000002","20261211_000008","20261211_000011"]`이었다.

### 5.2 키워드 BM25 [소스]

| 항목 | 내용 |
|---|---|
| 실행 위치 | **Python 메모리**(`Corpus`, [소스](../../simple_project_graph/service/trade_search_service.py)). Neo4j는 색인 입력만 주고, Python이 만든 순위를 통합 Cypher가 받는다 |
| 대상 1: 청크 | `select_chunks`가 읽은 청크 887행. `unit_locator` + `chunk_body`를 이어 붙여 한 건으로 쓴다. 결정 사례와 해석 규정을 `document_kind`로 나눠 검색한다 |
| 대상 2: 품명 | `select_hs_headings`가 읽은 HS6. 한 건은 `heading_name_ko` + `name_ko` + `name_en` |
| 형태소 | Kiwi. 명사(`N*`)·동사(`V*`)와 외래어·숫자·한자·어근(`SL`,`SN`,`SH`,`XR`) 토큰의 표면형만 남기고 질문에서는 일반어 불용어를 뺀다 |
| 점수 | `rank_bm25`의 `BM25Okapi` 기본값(k1 1.5, b 0.75, epsilon 0.25). 점수가 0 이하이면 뺀다 |
| 결과 | 청크: 문서 종류별 상위 `SEARCH_TOP_K = 20`의 청크 ID 목록 → 묶음 B·`select_fused_chunks`의 목록 파라미터. 품명: 구성품당 상위 `HS_NAME_TOP_K = 8` |

### 5.3 RRF 결합 [소스·통합]

`simple_project_graph`에서 RRF는 **두 곳**에서 계산한다.

| 위치 | 계산 | 대상 |
|---|---|---|
| **Neo4j Cypher** 묶음 B·`select_fused_chunks`의 결합 구간 | 한 검색어의 벡터 순위와 BM25 순위를 `1/($rrf_c + 순위)`로 더한다(`RRF_C = 60`) | 검색어마다, 종류별 |
| **Python** `merge_hits` | 검색어가 둘 이상일 때 검색어별 최종 순위 목록을 다시 RRF로 합쳐 상위 `FUSED_TOP_K`(넓힌 재검색 24)를 고른다 | 결정 사례(비교 대상 전용 검색어 제외), 해석 규정(모든 검색어) |

- 결정 사례는 최대 `MAX_CASES = 5`(넓힌 재검색 8) + 비교 대상 수, 해석 규정은 `MAX_RULES = 3`(규정 우선 질문이나 넓힌 재검색은 5)까지 근거로 쓴다.

**[계산] RRF 산술 예.** [기록 12-11]의 블루투스 이어폰 질문(Oracle)에서 청크별 (벡터 순위, 키워드 순위)는 연번 592 (1, 1), 480 (2, 14), 406 (3, 4), 405 (4, 11)이었다. 통합 Cypher도 같은 식으로 계산한다.

| 연번 | 벡터 순위 | 키워드 순위 | RRF 점수 = 1/(60+벡터) + 1/(60+키워드) |
|---:|---:|---:|---:|
| 592 | 1 | 1 | 0.016393 + 0.016393 = **0.032787** |
| 406 | 3 | 4 | 0.015873 + 0.015625 = 0.031498 |
| 405 | 4 | 11 | 0.015625 + 0.014085 = 0.029710 |
| 480 | 2 | 14 | 0.016129 + 0.013514 = 0.029643 |

순수 RRF 순서는 592 → 406 → 405 → 480이다(당시 최종 순위가 다른 것은 12-11 실행이 LLM 재순위화를 쓰던 시기라서이며, 재순위화는 `e312b98`에서 제거되었다).

### 5.4 관계 탐색의 시작 노드 선정

관계 탐색은 **시작 노드를 먼저 정한 뒤** 그 노드에서 관계를 따라간다. 시작 노드는 LLM이 정하지 않고 아래 규칙(Python)이 정한다.

```mermaid
flowchart TD
    Q["질문·분석 결과<br/>analysis"]:::sup
    PL["graph_traversals<br/>질문 표현 정규식으로 탐색 이름 선택"]:::sup
    E1["질문에 고시 연번이 있음<br/>entry_numbers"]:::search
    E2["질문에 연번 없음<br/>검색된 결정 사례 앞 3건의 연번"]:::search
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

- 관세율만 묻는 질문(`topics == {"tariff"}`)은 `hs_hierarchy`만 허용하며 그것도 HS 코드가 질문에 있을 때뿐이다. "바뀌었나" 같은 표현을 결정 이력 탐색으로 오해하지 않기 위해서다.
- 관계 탐색이 있으면(질문에 HS 코드가 있는 `hs_hierarchy`만 있는 경우를 빼고) 계획이 검색(`plan.search`)도 켠다.
- 허용된 결정 원천이 하나도 없으면 탐색 상태가 `RESTRICTED`가 되고 Cypher를 실행하지 않는다. 탐색 중 오류가 나면 상태를 `FAILED`로 남기고 탐색 근거 없이 계속한다.
- 같은 요청에서 시작 연번이 먼저 있으면 검색 사례보다 우선한다. 예: [기록 12-18] 질문 "연번 563 …"의 시작 연번은 `[563]`이다.
- 탐색 결과의 도착 결정은 탐색 종류별로 번갈아 하나씩 골라 이미 근거에 있는 연번을 빼고 최대 `MAX_GRAPH_CASES = 4`개를 묶음 D의 `GRAPH_PICK`이 고르고 같은 호출 안에서 읽는다(R-8).

**hop 요약**

| 탐색 | 실제 관계 경로 | hop | 확정 여부 |
|---|---|---|---|
| `reclassification` (공통 종전공문) | 결정 -CITES_PRIOR→ 종전공문 ←CITES_PRIOR- 결정 | **2** | 후보 |
| `reclassification` (후속 결정) | 결정 -REPLACED_BY- 결정 | **1** | 확정(원천 기록) |
| `same_hs6` | 결정 →HAS_ITEM→ 품목 →IN_HS6→ HS6 ←IN_HS6← 품목 ←HAS_ITEM← 결정 | **4** | 확정 |
| `same_rule` (질문에 규정) | 규정 ←CITES_RULE- 결정 | **1** | 확정 |
| `same_rule` (시작 결정의 인용) | 결정 →CITES_RULE→ 규정 ←CITES_RULE← 결정 | **2** | 확정 |
| `hs_hierarchy` | 코드 →PARENT_OF*0..6→ 코드 ←DECIDED_AS← 품목 ←HAS_ITEM← 결정 | **2 ~ 8** (예: 5) | 확정 |

- **검색 단계와 구분:** 임베딩, 벡터 검색, BM25, RRF, 결정 원문 조회, 관세율 조회는 관계를 따라가는 탐색이 아니므로 hop에 넣지 않는다.
- **결정 사례 → 관세율은 그래프 hop이 아니다.** 모형에는 `TCA_DECISION_ITEM -IN_HS6→ TCA_HS6 ←IN_HS6- TCA_TARIFF_CODE` 경로가 있으나 구현된 Cypher는 이를 따라가지 않는다. Python이 결정의 `decided_hs6`를 읽어 `select_rate_codes`에 HS6로 넘기는 **별도 정형 조회**다.
- 단순 JOIN으로 되는 관계에서 GraphRAG가 더 낫다고 가정하지 않는다([개발범위 7절](../01_프로젝트/품목분류_개발범위.md#7-비교-평가와-개발-착수-조건)). 같은 HS6 관계는 Oracle 자기 조인으로도 같은 결과가 나왔다(6.2절).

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
| 시작일 불명 | **Python** | 제외하지 않고 `START_UNKNOWN`으로 표시. 기준일이 오늘보다 과거(`date_value < today_text()`)이면 시작일이 확인된 세율만 쓴다 |
| 협정·원산지 | **Python** | `agreement_label`이 없거나 `origin_country_cd`가 없음 또는 `KOR`인 항목만 |
| 세번 접두 | **Python** | `national_cd_raw`가 질문의 HS·HSK 번호로 시작하는 세번만. 일치가 없으면 HS6 전체 |

`tariff_document`는 같은 세번끼리 묶어 세번 최대 6개, 세번당 세율 행 최대 14개를 표시한다.

### 5.6 묶음 B의 단계와 데이터 전달 [소스]

```mermaid
flowchart LR
    PY["Python Kiwi+BM25<br/>사례·규정 순위(청크 ID 목록) 계산"]:::search
    IN["입력 바인드<br/>질문 임베딩 · 허용 원천 파일 ID<br/>BM25 순위 · 개수 상수"]:::ext
    KW["KEYWORD_SEARCH<br/>키워드 순위 부여<br/>청크 ID + 키워드 순위"]:::search
    VS["VECTOR_SEARCH<br/>벡터 검색<br/>청크 ID + 벡터 순위"]:::search
    RR["RRF_RANKING<br/>검색 순위 결합<br/>청크 ID + RRF 점수"]:::search
    TC["TOP_CANDIDATES<br/>상위 후보 선정<br/>종류별 상위 12건 + 최종 순위"]:::search
    CP["CASE_PICK<br/>근거 결정 고르기<br/>질문 연번 → 상위 사례 청크의 결정 · 최대 5건"]:::search
    OUT["결과 한 행<br/>chunks: 종류 · 청크 ID · 순위 · 점수<br/>decisions: pick_order · 결정 원문 · 번호 항목"]:::agent
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    PY -->|"청크 ID 순서 = 순위"| IN
    IN --> KW
    IN --> VS
    KW -->|"순위 목록"| RR
    VS -->|"순위 목록 (최대 20)"| RR
    RR -->|"점수순 청크 목록"| TC
    TC -->|"chunks"| OUT
    TC -->|"상위 사례 청크"| CP
    IN -->|"질문 연번"| CP
    CP -->|"decisions"| OUT
    VS --- DB
    CP --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

- 순위·점수가 **결과 열에 남으므로** 중간 검색 결과를 추적할 수 있다. 한쪽 검색에만 있는 청크도 그쪽 점수로 결과에 들어오며, 없는 순위는 `null`이다.
- 허용 원천 파일 필터는 **순위 계산 전에** 적용한다(벡터 후보 단계). 키워드 순위는 Python이 이미 허용 코퍼스에서 만든 목록이다.
- BM25(Python `rank_bm25`)는 Neo4j Lucene 점수와 같은 값이 아니다. 키워드를 DB로 옮기지 않았으므로 기존 BM25 순위가 그대로 쓰인다.
- 관계 탐색 4종은 묶음 B 다음에 `graph_agent`가 묶음 D(3.2.3절) 한 문장으로 실행한다. 시작값을 묶음 B 결과에서 Python이 만들기 때문에 두 묶음을 하나로 합치지 않았다(7절).

## 6. 대표 질문으로 보는 조회 흐름

질문 하나가 어떤 쿼리를 거쳐 답변 근거가 되는지 대표 질문 3개로 보인다. 쿼리별 실제 결과는 3장의 **실제 실행 결과** 항목에 있다.

### 6.1 대표 질문 1: 정형 관세율 (HS 330499, 한국 수입)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "2026년 12월 18일 기준으로 HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?" (E1-K-T01) |
| 조회 목적 | 한국 수입, HS6 330499에 속한 국가 세번별 세율을 **정확 조회**한다. 사례·규정 검색과 관계 탐색은 필요 없다 |
| 실행 쿼리 | R-1 `select_plan_bundle`(`$territories = ["KOR"]`), R-10 `select_rate_codes`, R-12 `select_usage_policy` [소스 기준 순서, 3회] |
| 조회 대상 | `TCA_TARIFF_SET` → `TCA_TARIFF_CODE` → `TCA_HS6`(+ `TCA_HS_CODE`) |
| 조건 | `$territories = ["KOR"]`, `$hs6_codes = ["330499"]`, 평가 기준일 `20261218`. 원천 파일 ID는 [기록 12-18]에 값이 남아 있지 않다 |

이 뒤에 Python이 `rates_json`을 풀어 기준일 `20261218`로 유효기간을 판정한다(5.5절).

[실측 12-19]에서 같은 조건의 Neo4j `rates_for`는 124행(세번별 29/31/32/32), 약 1.2초였고 Oracle `select_rates`와 **행 수·세번별 분포가 같다**. 행 값 단위의 대조는 이전 기록(HS6 5,613개 전수, 기준일 2개, 2026-12-18, [평가 3절](../05_평가/평가_검증결과.md#3-oracle과-neo4j-일치-대조-실측))에 의존한다.

**답변 근거로 쓰이는 방식:** 읽은 세율 행이 근거 문서 `TARIFF:KOR:330499`가 되어 답변이 이 ID를 인용하고, 화면은 표를 그대로 보여 준다. 답변 본문에는 세율 숫자를 쓰지 않는다.

### 6.2 대표 질문 2: 관계 질문 (연번 563과 같은 번호로 결정된 다른 사례)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 결정 사례가 있나요?" (E1-G-02) |
| 조회 목적 | 연번 563이 결정된 HS6와 **같은 HS6로 결정된 다른 사례**를 찾는다(관계 탐색) |
| 실행 쿼리 | R-1 `select_plan_bundle`, R-4 `select_search_bundle`(`$entries = [563]`로 연번 563 자체의 원문까지 읽음), R-8 `select_graph_bundle`(`$traversals = ["same_hs6"]`, `$entries = [563]`, `$limit = 10`, `$have_entries = [563]`), R-12 `select_usage_policy` [현재 소스 기준, 4회. 12-18 실행은 통합 전이라 벡터 검색·결정 조회·탐색이 분리되어 있었다] |
| 조회 대상 | `TCA_DECISION`·`TCA_DECISION_ITEM`·`TCA_HS6` |

**답변 근거로 쓰이는 방식:** 경로로 찾은 결정의 원문을 `select_graph_bundle`의 `DECISION_READ`(번호 항목 포함)가 같은 호출에서 읽어 `CASE:` 근거 문서가 되고, 경로 텍스트와 관계 설명("연번 577 도 연번 563 와 같은 HS 700719 로 결정됐다")이 근거로 함께 전달된다. 답변은 `CASE:563`, `577`, `564`, `578`, `418`, `579`를 인용했다.

같은 관계는 Oracle 자기 조인 SQL로도 같은 5건이 나왔다([실측 12-19], [simple 상세설계 6.2절](simple_데이터_조회_상세설계.md#62-대표-질문-2-관계-질문-연번-563과-같은-번호로-결정된-다른-사례)). GraphRAG의 이점은 관계가 더 길거나 가변인 경로(`hs_hierarchy`의 `*0..6`)나 후보·확정 구분을 경로 단위로 다루는 데서 나오며, 이 비교는 같은 조건으로 측정하지 않았다(미검증).

### 6.3 대표 질문 3: 사례 검색과 분류 (마이크 달린 블루투스 이어폰)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "마이크가 달린 블루투스 이어폰을 한국으로 수입하려고 합니다. 2026년 12월 18일 기준으로 어떤 품목으로 분류되고 관세율은 얼마인가요?" [기록 12-18] |
| 조회 목적 | 같은 물품의 **분류 근거 사례**(결정 사례·해석 규정)를 검색하고 관세율을 조회한다 |
| 실행 쿼리 | 현재 소스: R-4 `select_search_bundle`(`$candidate_count = 1000`, `$search_count = 20`, `$fused_count = 12`, 결정 조회 포함), R-10 관세율. 12-18 실행(통합 전)은 `select_chunks_by_vector`와 분리 결정 조회였다. 관계 탐색은 계획에 들어가지 않았다(질문에 관계 표현이 없음, `graph: null`) |
| 조회 대상 | `TCA_CHUNK` → `TCA_DOC`·`TCA_LOC` → `TCA_DECISION`·`TCA_DECISION_ITEM`, 관세율 묶음 |

Oracle [기록 12-11]에서도 연번 592·480·406·405가 상위 근거였다. 실행 시점·코드·수입국이 달라 순위의 우열은 비교하지 않는다. 이 질문에서는 관계 탐색이 없어 Oracle 실전형과 조회 구조(통합 검색 + 결정 조회 + 정형 조회)가 같고, 차이는 SQL과 Cypher로 읽는 저장소뿐이다.

## 7. 현재 구현의 한계

- 같은 고시 번호로 묶이는 결정처럼 **관계로 만들지 않은 연결은 따라가지 못한다**(`reclassification` 사례). `TCA_CITES_RULE`은 29건뿐이라 규정 탐색이 시작 결정의 인용에서 출발하면 결과가 적다.
- 같은 종전공문 인용은 확정 이력이 아닌 **후보**이며 답변이 확정처럼 쓰면 `verification_agent`가 걸러낸다.
- 키워드 검색의 DB 이관(Neo4j `cjk` Full-text)은 시험했으나 품질이 기준에 못 미쳐(청크 상위 20 적중 32/37 대 Kiwi+BM25 34/37) **Kiwi+BM25(Python) 유지**로 결정했다([전문 검색 시험 결과](../05_평가/검색_성능_비교/전문검색_시험_결과.md)).
- 묶음 B는 검색어 1개·비교 대상 없음·넓힌 재검색 아님일 때만 쓴다. 묶음 B와 D를 하나로 합치지 않은 이유는 관계 탐색의 시작값(앞 사례 3건의 연번·HS)을 묶음 B 결과에서 Python이 만들고, `retrieval_agent` 다음에 `graph_agent`가 도는 Agent 순서가 있기 때문이다.
- 묶음 D 안의 결정 원문 읽기가 실패해도 탐색 전체가 실패(`FAILED`)로 기록된다. 묶음 전에는 원문 조회가 별도 호출이었다.
- 한국 외 관세율은 지원하지 않는다. 미국·대만은 이용 정책으로, 영국은 자료 미확보로 조회하지 않는다.
- Neo4j Aura 원격 왕복 지연이 응답 시간의 큰 부분이다(최소 왕복 약 0.31초). 날짜·조건 판정이 Python에 있어 세율 조건으로 전체 품목을 찾거나 집계하는 질의에는 맞지 않는다(Oracle 보조 조회는 **미구현**).
- 같은 쿼리를 다시 바꿀 때의 문서 갱신 절차는 [종합 안내 4절](데이터_조회_상세설계.md#4-실전형-두-패키지의-갱신-절차)에 있다.

## 8. 근거 표기와 검증

### 8.1 근거 표기

| 표기 | 뜻 |
|---|---|
| **[소스]** | 현재 `.cypher`·`.py` 소스에서 확인 |
| **[소스·통합]** | 2026-12-19 1차 통합 구현(`c8d054b`)의 소스. 통합 쿼리 원문은 주석까지 글자 그대로 옮겼다 |
| **[실행 12-20 재현]** | 2026-12-20 묶음 Cypher 적용 뒤 읽기 전용 재현 실행 결과(묶음 A·B·D와 관세율). 묶음 전 코드와 같은 입력으로 결과를 비교했다 |
| **[기록 12-18]** | 2026-12-18 `simple_project_graph` 유료 검증 원시 결과(질문 10개, 커밋 `abd8b50` + 당시 미커밋 작업본). **1차 통합 전** 실행이지만 관계 탐색 갈래 4종·관세율 Cypher는 지금과 같은 `MATCH`·조건이다. 경로·세율 표가 남아 있다 |
| **[실측 12-19]** | 2026-12-19에 읽기 전용(`READ` 접근 모드 `execute_read`)으로 직접 실행한 결과(1차 통합 전 기준값). 시간은 한 번 실행한 왕복 시간이다 |
| **[실측 12-19 통합 후]** | 1차 통합 뒤 44문항 전후 비교 결과([통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) 2~4절) |
| **[기록 12-11]** | 2026-12-11 Oracle 최종 질문 실행 검증. RRF 산술 예(5.3절)에만 인용한다 |
| **[계산]** | 기록된 순위·값으로 이 문서가 산술한 결과 |
| **예시** | 실행 기록이 아닌 설명용 값 |

### 8.2 검증 결과와 남은 확인 항목

| 항목 | 상태 |
|---|---|
| 문서의 파라미터 Cypher 원문 | 2026-12-20 현재 `trade_repository.cypher`의 같은 이름 문장과 주석 제외 토큰 단위로 대조해 모두 일치 |
| 호출 순서와 분기 | [소스]의 `TradePlannerService.plan`, `TradeSearchService.prepare`·`find_evidence`, `TradeGraphSearchService.explore`, Controller의 결과 조립으로 확인. 호출 수는 단위 시험이 문장 이름을 센 값 |
| 묶음 A·B·D의 결과 보존 | 묶음 전 저장 기준값과 정책·청크 순위·결정 ID·결정 원문·관세율·그래프 시나리오를 비교하는 실제 DB 통합 테스트 21건 통과(Oracle 묶음 포함, 2026-12-20) |
| 묶음 전후 44문항 | 정책·관세 원천, 청크 순서, 선택 결정·원문, 관세율 요약 44/44 일치(1.7절) |
| 관계 탐색 4문항 × 5회 | 경로·도착 결정 20/20 일치, 호출 매번 1회(1.7절) |
| 실제 질문 임베딩·LLM을 포함한 종단 간 지연 | **미측정** |
| 비교 질문·넓힌 재검색 분기의 묶음 후 성능 | 44문항 집계에 포함하지 않음 |
| 실제 DB 통합 테스트 전체 요약 | 확보하지 못함 |
| Neo4j Cypher 실행 로그(`cypher.log`) | 2026-12-17 로그에는 질의 기록이 0건이다. 실측 12-19의 파라미터는 종합 안내에 직접 기록했다 |
| Cypher `PROFILE` | 확인하지 않음 |

## 9. 관련 문서

[종합 안내](데이터_조회_상세설계.md) · [simple 상세설계](simple_데이터_조회_상세설계.md) · [simple_graph 상세설계](simple_graph_데이터_조회_상세설계.md) · [simple_project 상세설계](simple_project_데이터_조회_상세설계.md) · [README](../README.md) · [프로젝트 개발 가이드](../01_프로젝트/프로젝트_개발_가이드.md) · [Neo4j GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [시스템 아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [품목분류 개발범위](../01_프로젝트/품목분류_개발범위.md) · [통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) · [평가 검증결과](../05_평가/평가_검증결과.md)
