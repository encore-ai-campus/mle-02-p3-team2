# simple_project 데이터 조회 상세설계 (Oracle 통합 SQL 실전형)

`simple_project` 패키지가 질문 하나를 처리할 때 **어떤 SQL을, 어떤 순서로, 어떤 조건과 값으로 실행하는지**를 최종 소스 기준으로 설명한다. 이 패키지는 Oracle 23ai 위에서 검색·근거 결정·정책 조회를 묶음 SQL로 처리하는 **실전형**이다. 질문 하나에서 데이터를 많이 읽는 큰 쿼리는 묶음 A `select_plan_bundle`(정책 + 관세율 원천), 묶음 B `select_search_bundle`(검색 + 근거 결정 고르기 + 결정 원문), 관세율 `select_rates` 세 개이고, 요청 끝에 정책 확인 `select_usage_policy`가 한 번 더 돈다. 질문 유형에 따라 필요 없는 쿼리는 건너뛴다(1.2절). 네 패키지의 간략한 비교는 [데이터 조회 상세설계 종합 안내](데이터_조회_상세설계.md)에 있다.

문서 목차: [종합 안내](데이터_조회_상세설계.md) · [실제 값 실행 쿼리 파일](실행쿼리/simple_project/) · [실행 결과 파일](실행결과/simple_project/) · [README](../README.md) · [Oracle RAG 설계](Oracle_RAG_설계.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [Oracle 테이블 정의서](../03_데이터베이스/Oracle_테이블_정의서.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)

> **최적화 이력.** 1차(2026-12-19, `c8d054b`)에서 벡터 검색·RRF·상위 후보 선정을 SQL 한 문장(`select_fused_chunks`)으로, 결정 원문과 번호 항목을 한 문장(`select_decisions`)으로 합쳤다. 2차(2026-12-20, `12f5fe6`)에서 요청 시작의 정책·관세율 원천을 묶음 A로, 검색·근거 결정 고르기·결정 원문을 묶음 B로 합쳤다. 두 단계의 실측은 따로 쟀으며 합산하지 않는다(1.7절).

> 쿼리마다 **실행 순서 → 실행 시점·조건 → 호출 클래스·메서드 → 조회 목적 → 입력 파라미터 → 파라미터 SQL 원문 → 복사 실행용 쿼리 → 반환 구조 → 실제 실행 결과 → 다음 단계로 넘기는 값** 순서로 적었다. 파라미터 SQL 원문은 `simple_project/repository/trade_repository.sql`의 해당 문장을 주석까지 그대로 옮겼다. 복사 실행용 쿼리는 [실행쿼리/simple_project](실행쿼리/simple_project/)의 파일이며, 값을 줄인 문장은 복사 실행용이라고 부르지 않는다.

## 목차

- [1. 한눈에 보기](#1-한눈에-보기)
- [2. 패키지 개요와 사용 테이블](#2-패키지-개요와-사용-테이블)
- [3. 쿼리 상세](#3-쿼리-상세)
- [4. 실제 값을 넣은 실행 쿼리](#4-실제-값을-넣은-실행-쿼리)
- [5. Python 처리와 데이터 전달](#5-python-처리와-데이터-전달)
- [6. 대표 질문으로 보는 조회 흐름](#6-대표-질문으로-보는-조회-흐름)
- [7. 현재 구현의 한계](#7-현재-구현의-한계)
- [8. 근거 표기와 검증](#8-근거-표기와-검증)
- [9. 관련 문서](#9-관련-문서)

## 1. 한눈에 보기

### 1.1 대표 실행 흐름

분류와 관세율을 함께 묻는 질문(예: "마이크 달린 블루투스 이어폰을 한국으로 수입할 때 HS 코드와 관세율")을 기준으로 한 처리 순서다. **모든 쿼리가 질문마다 도는 것은 아니다.** 단계 4·7·9의 Python·LLM 처리는 DB 조회가 아니라서 쿼리 사이를 더 합칠 수 없다. 질문 유형별로 실제 도는 쿼리는 1.2절에 있다.

| 단계 | 하는 일 | 어디서 | DB 쿼리 | 상세 |
|---:|---|---|---|---|
| 1 | 초기화·검색 데이터 준비: 테이블 확인, 관세 영역·출처 캐시, BM25 색인용 청크·HS 품명 읽기 | Oracle → Python 캐시 (프로세스에서 한 번) | `select_schema_check`, `select_territories`, `select_sources`, `select_chunks`, `select_hs_headings` | [3.1절](#31-초기화-쿼리) |
| 2 | 질문 분석: 수입국, 고시 연번, 검색 문장, 비교 대상, 관세 주제 여부 | LLM (`QuestionAnalysisService`). "HS 번호 + 품명" 직접 관세율 질문은 규칙(`direct_analysis`) | 없음. 직접 관세율 질문만 품명 확인 전에 묶음 A를 `["KOR"]`로 먼저 읽는다 | [1.2절](#12-질문-유형별-분기) |
| 3 | 묶음 A: 사용 판정 행 + 요청 관세 영역의 관세율 원천 파일 | Oracle | `select_plan_bundle` | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| 4 | 정책 판정: 허용 원천 파일 ID, 영역별 제한 사유, 실행 계획 | Python (`DataUsagePolicy`, `restrictions`, `make_plan`) | 없음 | [5.1절](#51-이용-정책-필터와-실제-바인드-값) |
| 5 | 질문 임베딩과 Kiwi+BM25 키워드 순위(청크 ID 목록) | 임베딩 API(`text-embedding-3-small`) · Python | 없음 | [5.2절](#52-키워드-bm25-소스) |
| 6 | 묶음 B: 통합 검색 + 근거 결정 고르기 + 결정 원문·번호 항목 | Oracle | `select_search_bundle` (검색어 1개·비교 대상 없음·넓힌 재검색 아님) | [3.2.2](#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| 7 | 근거 문서 조립(`CASE:`·`RULE:`), HS 후보 풀, 세율 조회 대상 HS 선택 | Python · LLM(후보 풀 안에서만 선택) | 없음 | [5.4절](#54-hs-후보-풀과-관세율-대상) |
| 8 | 관세율 조회 (필요할 때만) | Oracle | `select_rates` | [3.2.3](#323-select_rates-관세율) |
| 9 | 답변 작성과 검증 | LLM (`answer_agent`, `verification_agent`) | 없음 | [Guardrails·Verification 설계](Guardrails_Verification_설계.md) |
| 10 | 요청 끝 정책 재확인: 처리 중 사용 판정이 바뀌었는지 서명 비교 | Oracle → Python | `select_usage_policy` | [3.2.4](#324-select_usage_policy-원천-파일별-사용-판정) |

- 단계 1은 화면 앱이면 시작할 때 `warm_up()`이 미리 하고, CLI면 첫 질문 중 처음 필요할 때 끼어든다(1.5절).
- 검증 결과가 근거 부족(`insufficient`)이면 Supervisor가 한 번(`MAX_RECOVERY = 1`) 다시 찾는다. 이때는 묶음 B를 쓰지 않고 단계 6을 넓힌 범위의 조건부 쿼리로 바꿔 실행한다(1.2절 "넓힌 재검색").

### 1.2 질문 유형별 분기

초기화가 끝난 뒤 질문 하나에서 실행되는 쿼리다. 호출 수는 `tests/trade_oracle/test_trade_bundle_queries.py`가 `TradeRepository.select`의 문장 이름을 센 값이고 [소스] 분기와 같다. **쿼리 수와 DB 왕복 수는 같다**(묶음 쿼리도 왕복 1회다).

| 유형 | 조건 | 실행 순서 | 호출 수 (2차 전 → 지금) |
|---|---|---|---:|
| 정형 관세율 | "HS 330499를 한국으로 수입할 때 관세율"처럼 HS 번호와 수입국만 있고 검색이 필요 없다 | `select_plan_bundle` → `select_rates` → `select_usage_policy` | 5 → **3** |
| 일반 품목분류 | 분류·사례만 묻고 검색어가 1개다. 질문에 고시 연번이 있어도 같다 | `select_plan_bundle` → `select_search_bundle` → `select_usage_policy` | 4~5 → **3** |
| 분류 + 관세율 | 분류와 관세율을 함께 묻는다(1.1절의 흐름) | `select_plan_bundle` → `select_search_bundle` → `select_rates` → `select_usage_policy` | 7 → **4** |
| 품목 비교 | 비교 대상(`plan.targets`)이 둘 이상이다 | `select_plan_bundle` → `select_fused_chunks` × (일반 검색어 + 대상 수) → `select_decisions`(대상마다 후보 확인) → (연번이 있으면 `select_decision_ids_by_entry`) → `select_decisions` → (관세가 함께면 `select_rates`) → `select_usage_policy` | 분류만 비교하는 시험 질문 8 → 8. 관세가 함께면 원천 확인 2회가 준다 |
| 넓힌 재검색 | 검증이 근거 부족으로 판정해 한 번 다시 찾는다(`wider=True`) | 첫 검색은 위 유형 그대로. 재검색은 `select_fused_chunks`(후보 24) → (연번이 있으면 `select_decision_ids_by_entry`) → `select_decisions`(사례 `MAX_CASES + 3`) → (필요하면 `select_rates`) | 첫 검색 뒤 +2 정도 |
| 정보 부족·정책 제한 | 업무 범위 밖이면 계획 없이 보류. 요청 관세 영역의 사용이 제한되면 그 영역은 세율 조회를 하지 않고 제한 안내를 넣는다. 근거가 하나도 없으면 보류(`policy_restricted` 또는 `insufficient_evidence`) | 범위 밖: `select_plan_bundle`(빈 영역) → `select_usage_policy`. 제한: `select_plan_bundle` → (검색이 있으면 `select_search_bundle`) → `select_usage_policy`. 제한 판정은 묶음 A가 읽은 원천과 Python 정책으로 하며 쿼리가 없다 | 범위 밖 2. 제한은 검색 여부에 따라 2~3 |

- 질문이 "HS 번호 + 품명" 직접 관세율 형식이면 `direct_analysis`가 품명 확인을 위해 묶음 A를 `["KOR"]`로 먼저 읽고, `select_rates`도 그 자리에서 한 번 실행한다. 이어서 같은 조건의 세율 조회는 `_last_rates`를 재사용해 다시 실행하지 않는다.
- 묶음 A에 없는 관세 영역의 세율을 물을 때만 `select_tariff_artifacts`로 그 영역의 원천을 보충한다. 요청 영역은 계획 단계에서 묶음 A에 넣으므로 보통은 실행되지 않는다.
- 비교 질문과 넓힌 재검색이 묶음 B를 쓰지 않는 이유: 검색어별 순위를 Python `merge_hits`가 다시 합치거나 `matching_hits`가 비교 대상 품명을 결정 원문과 대조해야 해서, 검색과 결정 고르기를 SQL 한 문장에 넣을 수 없다.
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않는다. 출처 표시와 영역 이름은 초기화 쿼리의 캐시를 쓴다.

### 1.3 호출 구조

```mermaid
flowchart TD
    UI["streamlit_app.py · main.py<br/>answer_trade_question() · warm_up()"]:::ctrl
    CT["TradeController.answer<br/>shared_resources() · build_result 정책 재확인"]:::ctrl
    GI["input_guard · output_guard<br/>DB 조회 없음"]:::guard
    SV["supervisor.decide<br/>다음 Agent 선택 · 재검색 판단 (규칙)"]:::sup
    PL["planner<br/>TradePlannerService.plan · replan"]:::sup
    RA["retrieval_agent<br/>TradeSearchService.find_evidence"]:::agent
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · verification_agent<br/>DB 조회 없음"]:::agent
    RP["TradeRepository<br/>select(name, 바인드)"]:::search
    DB[("Oracle<br/>TRADE_COMPLIANCE_ASSISTANT")]:::db
    UI --> CT
    CT -->|"warm_up · 요청 끝 정책 재확인"| RP
    CT --> GI
    GI --> SV
    SV --> PL
    SV --> RA
    SV --> DA
    SV --> AN
    PL -->|"select_plan_bundle (묶음 A)<br/>정책 + 관세율 원천"| RP
    RA -->|"select_search_bundle (묶음 B)<br/>(비교·재검색) select_fused_chunks · select_decision_ids_by_entry · select_decisions"| RP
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

[소스] 기준의 호출 순서다. **구분**은 요청별(질문마다 항상)과 조건부(질문 내용에 따라)로 나눴다. 각 쿼리의 상세는 3.2절(주 경로)·3.3절(조건부)에 있다.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| R-1 | 요청별 | `select_plan_bundle` (묶음 A) | 질문마다 1회. 요청의 첫 DB 조회이며 정책 판정 행과 요청 관세 영역(관세 주제일 때 수입국, 최대 3개)의 관세율 원천을 함께 읽는다. 직접 관세율 질문(R-2)은 `["KOR"]`로 먼저 읽는다 | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| R-2 | 조건부 | `select_rates` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때. 원천은 R-1이 읽은 값(`select_tariff_artifacts` 없음) | [3.2.3](#323-select_rates-관세율) |
| R-3 | 조건부 | (쿼리 없음) | 업무 범위 안이고 분석 주제에 관세가 있으며 수입국이 있을 때의 제한 확인은 R-1이 읽은 원천 목록과 정책으로 판정한다 | [3.3.4](#334-select_tariff_artifacts-관세-영역별-관세율-원천-파일) |
| R-4 | 조건부 | `select_search_bundle` (묶음 B) | `plan.search`가 참이고 **검색어가 1개이며 비교 대상이 없고 넓힌 재검색이 아닐 때**. 검색 + 근거 결정 고르기(질문 연번 → 상위 사례 청크의 결정, 최대 `MAX_CASES = 5`) + 결정 원문을 한 번에 읽는다. R-6·R-7은 이 경로에서 실행되지 않는다 | [3.2.2](#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| R-5 | 조건부 | `select_fused_chunks` × 검색어 수 → `select_decisions` (후보 일괄) | 비교 대상(`plan.targets`)이 둘 이상이거나 검색어가 여럿이거나 넓힌 재검색일 때(묶음 B를 쓰지 않는 경로). 검색어는 `plan.queries`. 비교 대상마다 후보 결정 확인 `select_decisions` 1회 | [3.3.1](#331-select_fused_chunks-벡터-검색rrf상위-후보-통합-sql), [3.3.3](#333-select_decisions-결정-원문과-번호-항목-통합-sql) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | R-5 경로(묶음 B를 쓰지 않을 때)에서 질문에 고시 연번이 있을 때 | [3.3.2](#332-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | R-5 경로에서 결정 ID가 하나 이상일 때(연번 + 대상 확인 결정 + 검색 청크의 결정, 최대 `MAX_CASES = 5` + 대상 수) | [3.3.3](#333-select_decisions-결정-원문과-번호-항목-통합-sql) |
| R-8 | 조건부 | `select_rates` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때. 같은 조건이면 `_last_rates`를 재사용. 원천은 R-1이 읽은 값 | [3.2.3](#323-select_rates-관세율) |
| R-9 | 조건부 | R-5~R-8 다시 실행 | 복구 한 번(`MAX_RECOVERY`)만. 넓힌 검색은 후보 24개(`FUSED_TOP_K × 2`), 사례 `MAX_CASES + 3`, 규정 `MAX_RULES + 2`이며 **묶음 B를 쓰지 않고** R-5 경로로 찾는다 | 3.3.1~3.3.4, 3.2.3 |
| R-10 | 요청별 | `select_usage_policy` | 질문마다 1회 (처리 중 정책이 바뀌었는지 서명 비교). 서명·날짜가 바뀌었으면 I-2·I-3 캐시를 지운다 | [3.2.4](#324-select_usage_policy-원천-파일별-사용-판정) |

- 요청의 시작 정책은 R-1(`select_plan_bundle`)이 읽고 요청 끝 재확인(R-10)만 `select_usage_policy`로 읽는다. 두 정책의 서명은 같은 컬럼으로 만들어 비교한다(`USAGE_COLUMNS`). [로그 12-17](1차 통합 전)에는 한 질문에 `select_usage_policy` 2회였다.
- 질문 하나의 청크 검색+근거 결정 조회는 묶음 B **1회**다. 비교 질문·넓힌 재검색에서는 `select_fused_chunks`와 `select_decisions`가 따로 실행된다. 2026-12-20 44문항 비교에서 질문당 DB 호출 평균은 3.59 → 2.11회였다(1.7절).
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않는다. 출처 표시(`repository.source()`)와 영역 이름(`repository.territories`)은 초기화 쿼리의 캐시를 쓴다.
- 계획에 따라 거치는 Agent가 다르다. 관세율만 묻는 HS 번호 질문은 R-4~R-7이 없고, 분류만 묻는 질문은 R-2·R-8이 없다.

### 1.5 초기화 쿼리와 캐시

프로세스에서 한 번 실행하고 결과를 캐시에 둔다. 질문 처리 중에는 캐시를 쓰며, 정책 서명이나 조회 날짜가 바뀔 때만 다시 실행한다. 각 쿼리의 상세는 3.1절에 있다.

| 순서 | 구분 | 쿼리 | 실행 조건 | 상세 |
| --- | --- | --- | --- | --- |
| I-1 | 초기화 | `select_schema_check` | 세션을 처음 열 때 | [3.1.1](#311-select_schema_check-업무-테이블-접근-확인) |
| I-2 | 초기화 | `select_territories` | 처음 접근할 때, 또는 R-10이 캐시를 지운 뒤 다시 접근할 때 | [3.1.2](#312-select_territories-관세-영역-이름) |
| I-3 | 초기화 | `select_sources` | I-2와 같음 | [3.1.3](#313-select_sources-출처-표시-정보) |
| I-4 | 초기화 | `select_plan_bundle` (빈 영역 `[]`) | 화면 앱 시작 때 코퍼스를 만들 정책을 얻으려고 한 번 (CLI는 R-1이 대신함) | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| I-5 | 초기화 | `select_chunks` | 코퍼스 캐시가 없거나 키가 다를 때 | [3.1.4](#314-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-6 | 초기화 | `select_hs_headings` | I-5와 같음 | [3.1.5](#315-select_hs_headings-hs6-품명과-상위-호-품명) |

- 화면 앱은 `warm_up()`(`@lru_cache`, 프로세스에서 한 번)이 백그라운드 스레드에서 I-1~I-6을 미리 한다. 이때 코퍼스를 만들 정책을 `select_plan_bundle`(빈 영역)로 한 번 읽는다(I-4). CLI는 `shared_resources()`가 Repository와 Client만 만들고, 각 조회는 첫 질문 중 처음 필요할 때 실행된다.
- `simple`과 달리 `shared_resources()`가 코퍼스 키를 확인하지 않는다. 키 확인은 요청 중 `corpus`에 처음 접근할 때 요청의 정책 서명으로 한다.

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Oracle 세션 | `TradeRepository._session` | `select_schema_check`(확인용) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | 묶음 A(`plan_bundle`)나 `load_policy()`가 읽은 (정책 서명, 조회 당일)이 이전과 다르면 지우고 다음 접근에서 다시 조회 |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 위와 같음 |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS["oracle"]` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만든다. 요청의 서비스 객체는 `_corpus`에 잡아 두고 같은 요청 안에서 재사용 |
| 이용 정책 | `TradeSearchService._policy` | `select_plan_bundle`(묶음 A) | 요청 하나(서비스 객체 수명). 요청 끝 `select_usage_policy`는 비교에만 쓴다 |
| 관세율 원천 | `TradeSearchService._plan_artifacts` | `select_plan_bundle`(묶음 A). 없는 영역만 `select_tariff_artifacts`로 보충 | 요청 하나 |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_rates` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

### 1.6 조회 흐름 그림

질문 하나에서 **검색·근거 결정 조회는 묶음 B 한 번**이다. Python은 Kiwi+BM25로 사례·규정의 **순위(청크 ID 목록)만** 계산해 JSON 바인드로 넘기고, `select_search_bundle`이 코사인 거리 계산, 두 순위의 RRF 결합, 종류별 상위 12건 선정, 근거 결정 고르기, 결정 원문·번호 항목 조회를 한 번에 한다. 정책과 관세율 원천은 요청 시작의 묶음 A가 한 번에 읽는다.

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

그림의 색상 의미는 프로젝트 문서 공통이다([README 범례](../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스(테이블) / 회색 외부 서비스·도구. 점선은 조건부·선택이다.

### 1.7 최적화 이력과 실측 성능

두 단계는 측정 날짜와 비교 기준이 다르다. **두 표를 합쳐 누적 개선율로 계산하지 않는다.**

**1차 통합 (2026-12-19, `c8d054b`).** 분리 검색 → `select_fused_chunks`, 원문·항목 2회 → `select_decisions` 1회. 44문항 × warm 5회, 임베딩·LLM 제외([전후 비교 2~4절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#3-성능-측정-문항-44건--warm-5회-프록시-벡터-하나를-사례규정에-공통-사용)).

| 항목 | 이전 | 1차 후 |
|---|---:|---:|
| 질문당 DB 호출(청크 검색+결정 조회, 중앙값/평균) | 4 / 4.25 | 2 / 2.25 |
| 문항 합계 시간 중앙값 | 764 ms | 409 ms |
| 비교 질문 `matching_hits` 대상당 호출 평균 · 시간 중앙값 | 7.35회 · 1,110 ms | 1회 · 158 ms |
| 동등성 | | 청크 순위·결정 상세·선택 결정 불일치 0 |

**2차 묶음 (2026-12-20, `12f5fe6`).** 1차 후 `main`의 분리 계획·검색·결정 조회 경로를 개선 전, 묶음 A·B 경로를 개선 후로 삼았다. 44문항 × 개선 전후 번갈아 3회, 저장 프록시 임베딩, 실제 질문 임베딩·LLM 제외([전후 비교 10.1절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#101-44문항-공통-검색-경로)).

| 항목 | 개선 전 | 개선 후 | 개선율 |
|---|---:|---:|---:|
| DB 호출 평균(회/질문) | 3.59 | 2.11 | 41.2% |
| DB 조회 시간 중앙값 | 489 ms | 309 ms | 36.8% |
| 전체 검색 시간 중앙값 | 499 ms | 318 ms | 36.3% |
| 전체 검색 시간 P95 | 1,650 ms | 1,130 ms | 31.5% |
| 결과 일치 | | 정책·관세 원천, 청크 순서, 선택 결정·원문, 관세율 요약 44/44 | |

- 묶음 전용 실제 DB 통합 테스트 21건 통과, 직접 관세율(L1) 세율 재사용 테스트 144건 통과, 일반 테스트 1,939건 통과·303건 건너뜀·2건 실패(`runsql` 의존, 묶음 이전부터 있던 실패)였다([전후 비교 9절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#9-2026-12-20-묶음-쿼리-후속-검증)).
- 실제 질문 임베딩과 LLM을 포함한 종단 간 지연, 비교 질문·넓힌 재검색 분기의 성능은 이 집계에 없다(10.3절).

## 2. 패키지 개요와 사용 테이블

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Oracle **통합 SQL** 기반 RAG(실전형) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../simple_project/view/streamlit_app.py), CLI [`main.py`](../../simple_project/main.py) → `answer_trade_question()` → `TradeController.answer` |
| Agent 순서 | `input_guard` → `supervisor` ⇄ `planner` → `retrieval_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard`. 질문에 따라 일부만 실행하며, 근거가 부족하면 `planner`부터 한 번 다시 찾는다(1.4절 R-9) |
| DB 세션 | `TradeRepository` 하나를 프로세스가 공유한다(`create_resources()`의 `lru_cache`). Common `OracleDbSession`, `read_only=True`, `ADMIN` 거부, 접속 계정 확인 |
| 키워드 검색(BM25) | **Python 메모리**(`Corpus`, Kiwi + `BM25Okapi`). 순위(청크 ID 목록)만 만들어 JSON 바인드로 통합 SQL에 넘긴다 |
| 벡터 검색·RRF·상위 후보 | **Oracle SQL 한 문장** `select_fused_chunks`(검색어마다 1회, 결정 사례·해석 규정을 함께 처리) |
| 결정 원문·품목 | **Oracle SQL 한 문장** `select_decisions`(번호 항목을 `JSON_ARRAYAGG`로 같은 행에 반환). 비교 질문의 후보 확인(`matching_hits`)도 이 문장을 대상당 1회 쓴다 |
| 관세율 | SQL `select_rates`(JOIN, 날짜·협정 조건은 `WHERE`) |
| 결정 사이 관계 탐색 | **없음** |
| 검증 | `verification_agent`와 입출력 Guardrails는 DB를 조회하지 않는다 |
| LLM 역할 | 질문 분석, 재검색 검색어 작성, HS 후보 선택(후보 풀 안에서만), 답변 작성·검증. **LLM은 SQL을 만들지 않고** 고정 문장에 값만 바인드한다 |
| 연결되지 않은 코드 | `advanced_search_service.py`는 질문 처리 경로에 연결되지 않았다(`technique` 인자를 주면 `NotImplementedError`) |

### 2.1 사용 테이블과 역할

실행 경로의 SQL 11개가 읽는 업무 테이블 17개와 데이터 사전 1개(`ALL_TABLES`)다. 업무 테이블은 모두 스키마 `TRADE_COMPLIANCE_ASSISTANT` 소유이며 앱은 읽기 전용으로 접근한다. PK는 현행 스키마 기준이다.

| 테이블 | 한글 역할 | PK | 이 조회에서 쓰는 주요 컬럼 |
|---|---|---|---|
| `TCA_DOC` | 문서(결정 고시 전문, 관세율표 해석 규정) | `DOC_ID` | `DOC_KIND`(`CLASSIFICATION_DECISION`·`CLASSIFICATION_RULE`), `DATA_SOURCE_ID`, `CANONICAL_URL`, `EXTRACTED_BODY`(CLOB) |
| `TCA_DOC_LOC` | 문서 안의 위치(연번·조문 단위) | `DOC_ID, LOC_NO` | `LOC_KIND`, `PARENT_LOC_NO`, `START_OFFSET`, `END_OFFSET`, `SOURCE_LOCATOR`, `SOURCE_ARTIFACT_ID` |
| `TCA_DOC_SEM_CHUNK` | **검색 단위 청크와 임베딩** | `DOC_ID, SEM_CHUNK_NO` | `FIRST_LOC_NO`, `LAST_LOC_NO`, `START_OFFSET`, `CHUNK_BODY`, `EMBEDDING`(VECTOR 1536, FLOAT32) |
| `TCA_CLSF_DCSN` | 품목분류 결정 사례 | `CLSF_DCSN_ID` | `NOTICE_ENTRY_NO`(고시 연번), `ITEM_NM`, `DCSN_REF_NO`, `PUBLISHED_ON`, `DCSN_STATUS_CD`, `SUCCESSOR_ENTRY_RAW`, `GOODS_DESC`, `DCSN_REASON`, `REVIEW_STATE` |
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

- `TCA_DATA_USAGE`는 [현행 스키마](../03_데이터베이스/Oracle_현행_스키마.md)의 업무 테이블 31개 표에 없다. DDL(`139_proposed_data_usage_ddl.sql`)로 만든 사용 정책 이력 테이블이며 [로그 12-17]에서 32행을 읽었다.
- 규모(2026-12-15 현행 스키마 기록): `TCA_DOC_SEM_CHUNK` 887행, `TCA_CLSF_DCSN` 685행, `TCA_TARIFF_ENTRY` 674,545행. 이후 외국 관세율 정리로 `TCA_TARIFF_ENTRY`는 [실측 12-19]에 425,049행이었다(종합 안내 5절).
- 물리 FK는 **0개**이며 아래 그림의 컬럼 일치로 잇는 논리 관계다([논리관계 정의서](../03_데이터베이스/Oracle_논리관계_정의서.md)).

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

- `TCA_DOC_LOC`은 `select_chunks`에서 세 번 쓰인다. 청크의 **첫 위치**(`FIRST_LOC_NO`), **끝 위치**(`LAST_LOC_NO`), 청크가 속한 **최상위 단위**(`LOC_KIND`가 `SECTION`·`ARTICLE`이고 `PARENT_LOC_NO`가 없으며 청크 `START_OFFSET`을 포함하는 위치)다. 최상위 위치가 결정 연번 단위이면 `TCA_CLSF_DCSN_EVD`(`EVD_ROLE = 'DECISION_TEXT'`)로 결정 ID를 얻는다(점선).
- `select_fused_chunks`는 청크·문서·첫 위치만 잇는다(문서 종류와 허용 원천 확인용). `select_decisions`는 결정·근거 위치·문서를 잇고 `TCA_CLSF_DCSN_ITEM`을 스칼라 서브쿼리로 읽는다.
- 허용 원천 필터는 `TCA_DOC_LOC.SOURCE_ARTIFACT_ID IN (...)` 한 곳이다(5.1절).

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

- 실선은 필수 JOIN, 점선은 `LEFT JOIN` 또는 `EXISTS`(없어도 세율 행은 나온다)이다.
- 품명 조회(`select_hs_headings`)는 `TCA_HS_CD_EVD`(허용 원천) → `TCA_HS_EDITION`(`SCHEME_CD = 'KOREAN_HSK'`, 기준일을 포함하는 판본 하나, 없으면 가장 최근 판본) → `TCA_HS_CD`(6자리)로 이어지고, 같은 테이블의 앞 4자리 코드(`SUBSTR(C.HS_CD, 1, 4)`)를 **상위 호 품명**으로 `LEFT JOIN`한다.

## 3. 쿼리 상세

쿼리를 실행 시점별로 나눠 실제 실행 순서대로 적었다. 실행 순서 번호 I-·R-는 [1.4절](#14-실행-순서-전체-표)·[1.5절](#15-초기화-쿼리와-캐시) 표와 같다.

### 3.1 초기화 쿼리

프로세스에서 한 번 실행하고 캐시에 둔다(1.5절, 1.1절의 단계 1). 화면 앱 시작 때 코퍼스를 만들 정책은 `select_plan_bundle`을 빈 영역(`[]`)으로 읽어 얻는다(I-4, 3.2.1절).

#### 3.1.1 `select_schema_check`: 업무 테이블 접근 확인

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-1 (초기화, 모든 조회보다 먼저) |
| 실행 시점·조건 | 세션을 처음 만들 때 한 번. 결과가 2 미만이면 세션을 닫고 `PermissionError`를 낸다. 세션은 인스턴스에 보관되어 이후 조회는 이 확인을 다시 하지 않는다(캐시: 세션 객체) |
| 호출 클래스·메서드 | `TradeRepository.select()` → `TradeRepository.session` (프로퍼티, 세션이 없을 때) → `OracleDbSession.select_one("trade_repository.select_schema_check")` |
| 조회 목적 | 접속 계정이 업무 스키마의 필수 테이블(`TCA_DOC_SEM_CHUNK`, `TCA_TARIFF_ENTRY`)을 볼 수 있는지 확인한다. 권한이 없는 계정으로 이후 조회를 하지 않게 막는다 |

**입력 파라미터.** 없음.

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_schema_check -->
```sql
-- ============================================================================
-- 조회명 : select_schema_check (업무 테이블 접근 확인)
-- 목적   : 접속 계정이 TRADE_COMPLIANCE_ASSISTANT 스키마의 필수 테이블 2개를 볼 수 있는지 센다
-- 입력   : 없음
-- 반환   : TABLE_COUNT (보이는 필수 테이블 수. 2 미만이면 Repository 가 세션을 닫고 오류를 낸다)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_schema_check)
-- ============================================================================
SELECT COUNT(*) AS TABLE_COUNT                                                  -- 보이는 필수 테이블 수
FROM   ALL_TABLES                                                               -- 접속 계정이 볼 수 있는 테이블 목록 (Oracle 데이터 사전)
WHERE  OWNER = 'TRADE_COMPLIANCE_ASSISTANT'                                     -- 업무 스키마 소유
  AND  TABLE_NAME IN ('TCA_DOC_SEM_CHUNK', 'TCA_TARIFF_ENTRY')                  -- 의미 청크 테이블, 관세율 한 줄 테이블
```

처리 순서: 데이터 사전 `ALL_TABLES`에서 소유자와 테이블 이름이 일치하는 행 수를 센다.

**복사 실행용 쿼리.** [01_init_select_schema_check.sql](실행쿼리/simple_project/01_init_select_schema_check.sql).

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `TABLE_COUNT` | 보이는 필수 테이블 수. 정상이면 2 |

**실제 실행 결과.** [로그 12-17] 1행 반환(값은 로그에 없음, 이후 조회가 진행되었으므로 2로 판단).

**다음 단계로 넘기는 값.** 값은 전달하지 않는다. 확인을 통과한 세션(`TradeRepository._session`)이 이후 모든 조회에 쓰인다.

#### 3.1.2 `select_territories`: 관세 영역 이름

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-2 (초기화) |
| 실행 시점·조건 | 처음 접근할 때 한 번(화면은 `warm_up`, CLI는 첫 질문의 질문 분석). 이후는 캐시. R-10의 정책 서명·조회 당일이 이전과 다르면 캐시를 지워 다음 접근에서 다시 조회한다 |
| 호출 클래스·메서드 | 화면: `warm_up()` → `shared_resources()` → `TradeRepository.territories` (`@cached_property`) → `select("select_territories")`. CLI: `planner` → `TradePlannerService.plan` → `QuestionAnalysisService(client, repository.territories)` → 같은 프로퍼티 |
| 조회 목적 | 수입국이 될 수 있는 관세 영역 코드와 이름을 읽는다. 질문 분석이 국가 이름을 영역 코드로 바꾸고, 관세율 근거 문서·안내 문구가 영역 이름을 표시한다 |

**입력 파라미터.** 없음. 업무 데이터 값을 내지 않는 기준 정보라 이용 정책으로 거르지 않는다([소스] SQL 파일 머리 주석).

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_territories -->
```sql
-- ============================================================================
-- 조회명 : select_territories (수입국이 될 수 있는 관세 영역)
-- 목적   : 관세 영역 코드와 국문·영문 이름을 읽는다. 국제 공통 품목분류 영역(GLOBAL)은 수입국이 아니라 뺀다
-- 입력   : 없음
-- 반환   : TERRITORY_CODE (영역 코드), NAME_KO (국문 이름), NAME_EN (영문 이름)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_territories)
-- ============================================================================
SELECT TERRITORY_CD AS TERRITORY_CODE, NM_KO AS NAME_KO, NM_EN AS NAME_EN       -- 영역 코드, 국문 이름, 영문 이름
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY                                 -- 관세 영역
WHERE  TERRITORY_KIND_CD <> 'GLOBAL'                                            -- 국제 공통 영역 제외
ORDER BY TERRITORY_CD                                                           -- 영역 코드 순
```

처리 순서: `GLOBAL` 종류를 뺀 관세 영역을 영역 코드 순으로 읽는다.

**복사 실행용 쿼리.** [02_init_select_territories.sql](실행쿼리/simple_project/02_init_select_territories.sql).

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `TERRITORY_CODE` | 관세 영역 코드(예: `KOR`, `VNM`) |
| `NAME_KO` | 국문 이름 |
| `NAME_EN` | 영문 이름 |

**실제 실행 결과.** [로그 12-17] **12행**.

**다음 단계로 넘기는 값.** `{영역 코드: 국문 이름(없으면 영문)}` 사전. `QuestionAnalysisService`(질문 속 국가 → 영역 코드), `restrictions()`(정책 제한 안내 문구), `tariff_document()`(근거 문서 제목)가 쓴다.

#### 3.1.3 `select_sources`: 출처 표시 정보

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-3 (초기화) |
| 실행 시점·조건 | 처음 접근할 때 한 번. 이후는 캐시. R-10이 캐시를 지우면 다시 조회한다 |
| 호출 클래스·메서드 | 화면: `warm_up()` → `TradeRepository.sources` (`@cached_property`) → `select("select_sources")`. CLI: 첫 근거 문서를 만들 때 `repository.source(key, url)` → 같은 프로퍼티 |
| 조회 목적 | 근거 문서마다 붙일 출처 제목·제공 기관·URL·화면 안내 문구를 읽는다 |

**입력 파라미터.** 없음(기준 정보라 이용 정책으로 거르지 않는다).

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_sources -->
```sql
-- ============================================================================
-- 조회명 : select_sources (출처 표시 정보)
-- 목적   : RAG 또는 SQL 사용이 허용된 출처의 제목·제공 기관·URL·표시 문구를 최신 이용 조건 기준으로 읽는다
-- 입력   : 없음
-- 반환   : 출처 키, 제목, 제공 기관, URL, 출처 표기 문구, 화면 안내 문구
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_sources)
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

처리 순서: (1) 출처마다 최신 순번의 이용 조건을 `JOIN`한다. (2) RAG 또는 SQL 사용이 허용된 출처만 남긴다.

**복사 실행용 쿼리.** [03_init_select_sources.sql](실행쿼리/simple_project/03_init_select_sources.sql).

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `SOURCE_KEY` | 출처 키(근거 행의 `SOURCE_KEY`와 잇는 값) |
| `SOURCE_TITLE` | 출처 제목 |
| `PROVIDER_NAME` | 제공 기관 |
| `SOURCE_URL` | 출처 URL |
| `ATTRIBUTION_TEXT` | 출처 표기 문구 |
| `DISPLAY_NOTICE` | 화면 안내 문구 |

**실제 실행 결과.** [로그 12-17](묶음 전) **11행**(결정 조회 뒤 첫 근거 문서를 만들 때 호출됨).

**다음 단계로 넘기는 값.** `{출처 키: {title, provider, url, notice}}` 사전. `repository.source(key, url)`이 결정 사례(`CASE:`)·해석 규정(`RULE:`)·관세율(`TARIFF:`) 근거 문서의 `source` 항목을 만든다.

#### 3.1.4 `select_chunks`: BM25 색인용 청크 전체 읽기

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-5 (초기화) |
| 실행 시점·조건 | 코퍼스 캐시 `CORPUS["oracle"]`이 없거나 키(정책 서명, 조회 당일)가 다를 때만. 보통 프로세스 시작(화면 `warm_up`) 또는 첫 질문의 첫 검색에서 한 번이고, 날짜가 바뀌거나 정책이 바뀌면 다시 실행된다. 이후 요청은 캐시를 쓴다 |
| 호출 클래스·메서드 | 화면 `warm_up()` 또는 요청 중 첫 접근(`search_fused`, `hs_candidates` 등) → `TradeSearchService.corpus` → `TradeRepository.load_chunks(policy)` → `select("select_chunks")` |
| 조회 목적 | 정책이 허용한 결정 사례·해석 규정 청크를 **전부** 읽어 Python이 BM25 색인을 만들게 한다. 순위를 매기지 않고 색인 재료만 준다. 청크가 속한 최상위 단위(연번·통칙·주)와 그 결정 ID를 함께 읽는다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:CASE_IDS_JSON` | 이용 정책이 허용한 **결정 사례** 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 배열 문자열(예: `["20261211_000017"]`) |
| `:RULE_IDS_JSON` | 이용 정책이 허용한 **해석 규정** 원천 파일 ID | `id_list(policy.allowed(RULE_DOC, RAG_PATH))` | JSON 배열 문자열(예: `["20261211_000018"]`) |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_chunks -->
```sql
-- ============================================================================
-- 조회명 : select_chunks (BM25 색인용 청크 전체 읽기)
-- 목적   : 허용 원천의 결정 사례·해석 규정 청크와 청크가 속한 연번·통칙 단위를 읽는다
-- 입력   : :CASE_IDS_JSON (허용 결정 사례 원천 ID 배열), :RULE_IDS_JSON (허용 규정 원천 ID 배열)
-- 반환   : 청크 ID·번호·문서 종류·출처·URL·본문·첫/끝/단위 위치·결정 ID·원천 파일 ID (887행)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_chunks)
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
WHERE  (D.DOC_KIND = 'CLASSIFICATION_DECISION'                                  -- 결정 사례 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 결정 사례 원천 파일일 때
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

처리 순서: (1) 청크에 문서·출처·첫 위치·끝 위치를 `JOIN`한다. (2) 청크 시작 위치를 포함하는 최상위 단위(`U`)를 `LEFT JOIN`한다(없어도 청크는 나온다). (3) 그 단위가 결정 연번이면 `TCA_CLSF_DCSN_EVD`로 결정 ID를 얻는다. (4) 문서 종류별로 허용된 원천 파일의 청크만 남기고 문서·청크 번호 순으로 정렬한다. 순위·유사도 계산은 없다.

**복사 실행용 쿼리.** [04_init_select_chunks.sql](실행쿼리/simple_project/04_init_select_chunks.sql).

**반환 구조.** 청크 한 건당 한 행.

| 컬럼 | 한글 설명 |
|---|---|
| `CHUNK_ID` | 청크 ID(`DOC_ID:SEM_CHUNK_NO`). 이후 BM25·벡터·RRF가 공통으로 쓰는 키 |
| `CHUNK_NO` | 청크 번호(해석 규정 근거 ID `RULE:<번호>`에 쓰임) |
| `DOCUMENT_KIND` | 문서 종류(`CLASSIFICATION_DECISION` 결정 사례, `CLASSIFICATION_RULE` 해석 규정) |
| `SOURCE_KEY` | 출처 키 |
| `CANONICAL_URL` | 원문 URL |
| `CHUNK_BODY` | 청크 본문 |
| `FIRST_LOCATOR`, `LAST_LOCATOR` | 청크의 첫·끝 위치 표기 |
| `UNIT_LOCATOR` | 청크가 속한 최상위 단위(연번·통칙·주) 위치 표기 |
| `CLASSIFICATION_DECISION_ID` | 결정 ID(결정 청크에서만 값이 있음) |
| `SOURCE_ARTIFACT_ID` | 원천 파일 ID |

**실제 실행 결과.** [로그 12-17](같은 문장) 첫 요청에서 **887행**. 같은 프로세스의 두 번째 이후 요청에서는 다시 호출되지 않았다. [실측 12-19] 약 0.9~1.2초. 행 내용은 로그에 없다.

**다음 단계로 넘기는 값.** `Corpus(chunks, headings)`가 `unit_locator + chunk_body`를 Kiwi로 토큰화해 BM25 색인을 만들고 `by_id`(청크 ID → 행) 사전을 보관한다. 키워드 순위 계산(`keyword_ids` → 묶음 B·`select_fused_chunks`의 `:CASE_KEYWORD_JSON`·`:RULE_KEYWORD_JSON`), 검색 결과의 청크 행 복원(`chunk_hits`), 해석 규정 근거 찾기(`find_rule`)가 이 데이터를 쓴다.

#### 3.1.5 `select_hs_headings`: HS6 품명과 상위 호 품명

| 항목 | 내용 |
|---|---|
| 실행 순서 | I-6 (초기화, I-5 바로 뒤) |
| 실행 시점·조건 | I-5와 같은 코퍼스 캐시를 만들 때만. 기준일은 **조회 당일**이다(코퍼스를 만드는 시점의 `today_text()`, 질문의 기준일이 아님) |
| 호출 클래스·메서드 | `TradeSearchService.corpus` → `TradeRepository.load_hs_headings(policy)` → `select("select_hs_headings")` |
| 조회 목적 | 기준일에 유효한 한국 HSK 판본 **하나**를 골라, 허용 원천에 근거가 있는 6자리 소호의 품명과 4자리 상위 호 품명을 모두 읽는다. 품명 BM25의 색인 재료다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ARTIFACT_IDS_JSON` | 허용된 HS 품명 원천 파일 ID | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:AS_OF_DATE` | 판본을 고를 기준일 | `as_of or today_text()` (코퍼스는 `as_of` 없이 호출) | `YYYYMMDD` 문자열(예: `'20261217'`) |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_hs_headings -->
```sql
-- ============================================================================
-- 조회명 : select_hs_headings (HS 6자리 품명 + 4자리 상위 호 품명)
-- 목적   : 기준일에 유효한 한국 HSK 판본 하나의 6자리 소호 품명과 상위 호 품명을 읽는다
--          (신규·기존 판본을 섞지 않는다)
-- 입력   : :ARTIFACT_IDS_JSON (허용 원천 ID 배열), :AS_OF_DATE (판본 선택 기준일)
-- 반환   : HS 코드, 국문·영문 품명, 호 품명, 판본 표기, 판본 종료일 (5,613행)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_hs_headings)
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

처리 순서: (1) `USABLE`: 허용 원천 파일에 근거가 있는 코드 집합. (2) `EDITION`: `KOREAN_HSK` 판본 중 (1)에 걸리는 것을 기준일 포함 우선·최신 순으로 정렬해 **하나**만 고른다. (3) 그 판본의 6자리 코드(`C`)와 앞 4자리 상위 호(`H`)를 이어 반환한다.

**복사 실행용 쿼리.** [05_init_select_hs_headings.sql](실행쿼리/simple_project/05_init_select_hs_headings.sql).

**반환 구조.** 6자리 코드 한 건당 한 행.

| 컬럼 | 한글 설명 |
|---|---|
| `HS_CODE` | HS 6자리 코드 |
| `NAME_KO`, `NAME_EN` | 소호 품명(국문·영문) |
| `HEADING_NAME_KO` | 상위 호(4자리) 품명 |
| `EDITION_LABEL` | 사용한 판본 표기 |
| `EDITION_END_DATE` | 판본 유효 종료일(요청 기준일이 이 날짜 뒤이면 판본 안내 문구를 붙임) |

**실제 실행 결과.** [로그 12-17](같은 문장) **5,613행**. [실측 12-19] 약 2.2~2.7초. 결정 품목 번호와 품명 번호를 이어 줄 때 **판본을 하나만 쓴다**(신규·기존 판본을 섞지 않는다).

**다음 단계로 넘기는 값.** `Corpus`가 `heading_name_ko + name_ko + name_en`으로 품명 BM25 색인과 `heading_by_code`(코드 → 행)를 만든다. `data_agent`의 `hs_candidates`(구성품 이름으로 BM25 상위 8개 품명 → HS 후보 풀), `retrieval_agent`의 `code_names`(결정 HS6의 품명 표시), `edition_notices`(판본 기간 안내)가 쓴다.

### 3.2 주 경로 쿼리 (실행 순서대로)

일반 질문에서 실제로 도는 쿼리다. 묶음 A는 모든 질문에서, 묶음 B는 검색이 필요할 때, `select_rates`는 관세율이 필요할 때, `select_usage_policy`는 모든 질문의 끝에서 실행된다(1.2절).

#### 3.2.1 `select_plan_bundle`: 정책 판정 행과 관세율 원천 (묶음 A)

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-1(요청마다 1회, 요청의 첫 DB 조회). 화면 앱 시작 때 `warm_up()`이 코퍼스를 만들려고 빈 영역으로 한 번 읽는다(I-4) |
| 실행 시점·조건 | 요청마다 항상. `TradePlannerService.plan`이 분석 결과로 `self.search.prepare(수입국 목록)`을 부를 때(관세 주제가 아니면 빈 목록). 직접 관세율 질문의 `direct_analysis`는 품명 확인을 위해 `prepare(["KOR"])`를 먼저 부른다. 정책이 이미 주입된 요청이면 이 쿼리를 건너뛴다 |
| 호출 클래스·메서드 | `TradePlannerService.plan` → `TradeSearchService.prepare` → `TradeRepository.plan_bundle(territories)` → `select("select_plan_bundle")` |
| 조회 목적 | 3.2.4의 사용 판정 행과 3.3.4의 관세율 원천 파일을 **한 번의 왕복**으로 읽는다. 판정은 SQL로 옮기지 않고 Python `DataUsagePolicy`가 한다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 원천을 찾을 관세 영역 코드 | `json.dumps(list(territories))` (`analysis.importers[:3]`, 관세 주제가 아니면 `[]`, 직접 관세율 질문은 `["KOR"]`) | JSON 배열 문자열(예: `["KOR"]`) |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_plan_bundle -->
```sql
-- ============================================================================
-- 조회명 : select_plan_bundle (묶음 A: 정책 판정 행 + 관세율 원천)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_plan_bundle)
-- ============================================================================
-- 묶음 A: 정책 판정에 쓸 사용 판정 행(select_usage_policy 와 같은 컬럼)과 요청 관세 영역의 관세율 원천 파일(select_tariff_artifacts 와 같은 값)을 한 번에 읽는다.
-- 입력: :TERRITORIES_JSON 관세 영역 코드 JSON 배열 (관세 주제가 아니면 '[]' 이라 원천 행이 0행)
-- ROW_TYPE = 'USAGE' 는 정책 객체를, 'TARIFF_ARTIFACT' 는 영역별 원천 목록을 만든다. 정책 판정은 SQL 로 옮기지 않고 data_usage_service 가 한다.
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
WHERE T.TERRITORY_CD IN (SELECT X.CODE FROM JSON_TABLE(:TERRITORIES_JSON, '$[*]' COLUMNS (CODE VARCHAR2(10) PATH '$')) X)
  AND EXISTS (SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E
              WHERE E.IMPORT_CUSTOMS_TERRITORY_KIND_CD = T.TERRITORY_KIND_CD
                AND E.IMPORT_CUSTOMS_TERRITORY_ID = T.TERRITORY_ID AND E.SOURCE_ARTIFACT_ID = A.SOURCE_ARTIFACT_ID)
```

처리 순서: (1) 사용 판정 이력에 원천 파일·출처 이용 조건을 붙여 `USAGE` 행으로 읽는다(3.2.4와 같은 `FROM`·`JOIN`). (2) 요청 관세 영역에 관세율이 적재된 원천 파일을 `TARIFF_ARTIFACT` 행으로 읽는다(3.3.4와 같은 `FROM`·`WHERE`). (3) 두 결과를 `UNION ALL`로 합치고 `ROW_TYPE` 열로 구분한다. 한쪽 행에 없는 열은 `NULL`이다.

**복사 실행용 쿼리.** [06_plan_select_plan_bundle.sql](실행쿼리/simple_project/06_plan_select_plan_bundle.sql). `TERRITORIES_JSON = '["KOR"]'`(분류 + 관세율 질문에서 한국 수입을 물은 경우)를 넣은 문장이며, 2026-12-20 사용자가 읽기 전용으로 실행해 아래 결과를 얻은 문장과 같다(파일 끝의 `;`만 다르다).

<details><summary>복사 실행용 쿼리 펼치기</summary>

```sql
-- ============================================================================
-- 조회명 : select_plan_bundle (복사 실행용)
-- 값     : TERRITORIES_JSON = '["KOR"]'  (분류 + 관세율 질문에서 한국 수입을 물은 경우)
--          근거: 질문 분석의 수입국 값 체계. 기대: 원천 행에 [실측 12-19] 의 한국 관세율 원천 20261211_000005 포함
-- 구분   : 복사 실행용. [실행 12-20] 사용자가 읽기 전용으로 실행 (결과는 아래 '실제 실행 결과')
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
```

</details>

**반환 구조.** 한 결과 집합에 두 종류 행이 섞여 나온다. `ROW_TYPE`으로 나누며, 한쪽 행에 없는 열은 `NULL`이다.

| 컬럼 | 한글 설명 | `USAGE` 행 | `TARIFF_ARTIFACT` 행 |
|---|---|:---:|:---:|
| `ROW_TYPE` | 행 종류 | `USAGE` | `TARIFF_ARTIFACT` |
| `SOURCE_ARTIFACT_ID` | 원천 파일 ID | 판정 대상 원천 | 그 영역에 관세율이 적재된 원천 |
| `DATA_KIND_CD` | 데이터 종류(결정 사례, 해석 규정, HS 코드, 관세율 등) | 값 | `NULL` |
| `USAGE_NO` | 판정 순번(클수록 최신) | 값 | `NULL` |
| `LOAD_STATE_CD` | 적재 상태 | 값 | `NULL` |
| `DATA_USAGE_CD` | 사용 판정(`ALLOWED`·`CONDITIONAL`·`REVIEW` 등) | 값 | `NULL` |
| `RELEASE_KEY` | 배포 키 | 값 | `NULL` |
| `SOURCE_AS_OF` | 원천 기준일(법적 시행일이 아님) | 값 | `NULL` |
| `SQL_ALLOWED`, `RAG_ALLOWED`, `EMBEDDING_ALLOWED` | 출처 최신 이용 조건의 SQL·RAG·임베딩 허용 여부 | 값 | `NULL` |
| `TERRITORY_CODE` | 관세 영역 코드 | `NULL` | 값 |

Python 분리 방식: `TradeRepository.plan_bundle`이 `row_type`을 보고 `USAGE` 행은 `USAGE_COLUMNS`(= `select_usage_policy`의 컬럼)만 남겨 `DataUsagePolicy`를 만들고, `TARIFF_ARTIFACT` 행은 `{영역: [원천 파일 ID]}`에 모은다. 요청 영역은 원천이 없어도 빈 목록으로 키를 둔다. 반환은 `(정책 객체, 영역별 원천)`이다.

**실제 실행 결과.** **[실행 12-20]** 2026-12-20 사용자가 위 복사 실행용 쿼리를 읽기 전용으로 실행해 내보낸 결과다. **15행**(`USAGE` 14행 + `TARIFF_ARTIFACT` 1행). 결과 표의 둘째 머리글은 한글 컬럼명이며 [Oracle 테이블 정의서](../03_데이터베이스/Oracle_테이블_정의서.md)를 따랐고, †는 정의서에 없는 컬럼(쿼리 계산값, 정의서에 없는 `TCA_DATA_USAGE`)이라 쿼리 의미로 붙인 이름이다.

<div style="overflow:auto; max-height:420px; border:1px solid #d0d7de;">
<table style="border-collapse:collapse; font-size:12px; white-space:nowrap;">
<thead><tr><th style="position:sticky; top:0; background:#f6f8fa;">#</th><th style="position:sticky; top:0; background:#f6f8fa;">ROW_TYPE</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_ARTIFACT_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">DATA_KIND_CD</th><th style="position:sticky; top:0; background:#f6f8fa;">USAGE_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">LOAD_STATE_CD</th><th style="position:sticky; top:0; background:#f6f8fa;">DATA_USAGE_CD</th><th style="position:sticky; top:0; background:#f6f8fa;">RELEASE_KEY</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_AS_OF</th><th style="position:sticky; top:0; background:#f6f8fa;">SQL_ALLOWED</th><th style="position:sticky; top:0; background:#f6f8fa;">RAG_ALLOWED</th><th style="position:sticky; top:0; background:#f6f8fa;">EMBEDDING_ALLOWED</th><th style="position:sticky; top:0; background:#f6f8fa;">TERRITORY_CODE</th></tr><tr><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;"></th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">행 종류†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 파일 ID</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">데이터 종류 코드†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">판정 순번†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">적재 상태 코드†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">사용 판정 코드†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">공개본 식별 키</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 기준일</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">정형 조회 허용 여부</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">문서 검색 허용 여부</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">임베딩 허용 여부</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">관세 영역 코드</th></tr></thead>
<tbody>
<tr valign="top"><td>1</td><td>USAGE</td><td>20261211_000001</td><td>HS_CODE</td><td>1</td><td>VERIFIED</td><td>USE</td><td>20260101</td><td>20260101</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>2</td><td>USAGE</td><td>20261211_000002</td><td>HS_CODE</td><td>1</td><td>VERIFIED</td><td>USE</td><td>20260101</td><td>20260101</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>3</td><td>USAGE</td><td>20261211_000005</td><td>TARIFF_RATE</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>2026</td><td></td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>4</td><td>USAGE</td><td>20261211_000011</td><td>TARIFF_RATE</td><td>1</td><td>VERIFIED</td><td>NOT_USE</td><td>20251231</td><td>20251231</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>5</td><td>USAGE</td><td>20261211_000011</td><td>HS_CODE</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>20251231</td><td>20251231</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>6</td><td>USAGE</td><td>20261211_000008</td><td>TARIFF_RATE</td><td>1</td><td>VERIFIED</td><td>NOT_USE</td><td>20251231</td><td>20251231</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>7</td><td>USAGE</td><td>20261211_000008</td><td>HS_CODE</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>20251231</td><td>20251231</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>8</td><td>USAGE</td><td>20261211_000017</td><td>CLSF_DECISION</td><td>1</td><td>VERIFIED</td><td>USE</td><td>2026-55</td><td>20260914</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>9</td><td>USAGE</td><td>20261211_000017</td><td>FIXED_CHUNK</td><td>1</td><td>VERIFIED</td><td>NOT_USE</td><td>2026-55</td><td>20260914</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>10</td><td>USAGE</td><td>20261211_000018</td><td>RULE_DOC</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>20221231</td><td>20221231</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>11</td><td>USAGE</td><td>20261213_000019</td><td>STANDARD_ITEM</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>20260101</td><td>20260101</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>12</td><td>USAGE</td><td>20261213_000021</td><td>STRATEGIC</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>20260901</td><td>20260901</td><td>1</td><td>0</td><td>0</td><td></td></tr>
<tr valign="top"><td>13</td><td>USAGE</td><td>20261213_000023</td><td>TRADE_MEASURE</td><td>1</td><td>VERIFIED</td><td>CONDITIONAL</td><td>PORTAL_157b4bb12882638d</td><td>20251231</td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>14</td><td>USAGE</td><td>20261213_000022</td><td>TRADE_MEASURE</td><td>1</td><td>VERIFIED</td><td>REVIEW</td><td>PORTAL_10f0f30b7489e8bc</td><td></td><td>1</td><td>1</td><td>1</td><td></td></tr>
<tr valign="top"><td>15</td><td>TARIFF_ARTIFACT</td><td>20261211_000005</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td>KOR</td></tr>
</tbody>
</table>
</div>

[전체 15행 CSV](실행결과/simple_project/1_정책과_관세율원천.csv) (GitHub에서 열면 스크롤되는 표로 보인다)

- `USAGE` 14행은 원천 파일·데이터 종류별 사용 판정이다. Python 정책 객체가 이 행으로 허용 원천을 정한다. 한국 관세율 원천 20261211_000005는 `CONDITIONAL`(배포 키 2026)이라 기준일 연도가 맞을 때 허용된다.
- `TARIFF_ARTIFACT` 1행은 한국(`KOR`)에 관세율이 적재된 원천 파일이다. 묶음 전에는 이 값을 `select_tariff_artifacts`로 계획 단계와 세율 조회 직전에 두 번 읽었다.

**다음 단계로 넘기는 값.** `TradeSearchService.prepare`가 `(정책, 원천)`을 `_policy`·`_plan_artifacts`에 둔다. 정책은 이 요청의 모든 검색·조회 바인드(`policy.allowed(...)`)와 코퍼스 키(`policy.signature`)를 만든다([5.1절](#51-이용-정책-필터와-실제-바인드-값)). 영역별 원천은 `restrictions`(영역 제한 판정)와 `read_rates` → `rates_for`의 `artifacts` 인자가 `artifacts_for`로 꺼내 쓰며, 여기에 없는 영역만 3.3.4 `select_tariff_artifacts`로 보충한다. `plan_bundle`은 `refresh_reference`로 정책 서명·날짜가 바뀌었으면 영역·출처 캐시를 지운다.

#### 3.2.2 `select_search_bundle`: 검색·근거 결정 고르기·결정 원문 (묶음 B)

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-4(조건부, 검색어 1개 + 비교 대상 없음 + 넓힌 재검색 아님) |
| 실행 시점·조건 | `plan.search`가 참이고 `find_evidence`가 검색어 1개·비교 대상 없음·`wider=False`로 판단할 때. 질문 임베딩과 Kiwi+BM25 순위를 먼저 만든 뒤 이 SQL을 1회 실행한다. 비교 질문·검색어 여럿·근거 부족 재검색은 이 쿼리 대신 3.3.1~3.3.3을 지금처럼 따로 부른다. 캐시 없음 |
| 호출 클래스·메서드 | `retrieval_agent` → `TradeSearchService.find_evidence` → `search_bundle(analysis, query, vector, top)` → `TradeRepository.search_bundle` → `select("select_search_bundle")` |
| 조회 목적 | 3.3.1의 통합 검색(벡터 + RRF + 상위 후보), Python `case_documents`가 하던 **근거 결정 고르기**(질문 연번의 결정 → 상위 사례 청크의 결정 순, 중복 제거 후 앞 `MAX_CASES = 5`건), 3.3.3의 결정 원문·번호 항목 조회를 한 번에 한다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:QUERY_VECTOR` | 질문 임베딩 | `array("f", vector)` (`text-embedding-3-small`, 1,536차원) | `VECTOR` 바인드 |
| `:CASE_KEYWORD_JSON`, `:RULE_KEYWORD_JSON` | Kiwi+BM25 순위(청크 ID, 순위 순) | `json.dumps(keyword_ids[...])` (종류별 최대 20) | JSON 배열 문자열 |
| `:CASE_ARTIFACT_IDS_JSON`, `:RULE_ARTIFACT_IDS_JSON` | 사례·규정 검색에 허용된 원천 파일 | `policy.allowed(CLSF_DECISION / RULE_DOC, RAG_PATH, EMBEDDING_PATH)` | JSON 배열 문자열 |
| `:SEARCH_COUNT` · `:RRF_C` · `:FUSED_COUNT` | 종류별 순위 길이 20 · RRF 상수 60 · 상위 후보 수 12 | `SEARCH_TOP_K` · `RRF_C` · `FUSED_TOP_K` | 정수 |
| `:ENTRIES_JSON` | 질문에 적힌 고시 연번 | `json.dumps(analysis.entry_numbers)` | JSON 배열 문자열(없으면 `[]`) |
| `:ARTIFACT_IDS_JSON` | 결정 본문 조회에 허용된 원천 파일 | `policy.allowed(CLSF_DECISION, RAG_PATH)` | JSON 배열 문자열 |
| `:MAX_CASES` | 근거 결정 상한 | `MAX_CASES = 5` | 정수 |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_search_bundle -->
```sql
-- ============================================================================
-- 조회명 : select_search_bundle (묶음 B: 검색 + 근거 결정 고르기 + 결정 원문)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_search_bundle)
-- ============================================================================
-- 묶음 B: 통합 검색(select_fused_chunks 와 같은 계산) + 근거 결정 고르기(Python case_documents 의 순서·중복 제거·상한) + 결정 원문·번호 항목(select_decisions 와 같은 컬럼).
-- 검색어 1개·비교 대상 없음·넓힌 재검색 아님일 때만 쓴다. 그 밖(비교·재검색)은 select_fused_chunks × 검색어 → select_decisions 를 쓴다.
-- 입력: select_fused_chunks 의 바인드 + :ENTRIES_JSON 질문에 적힌 연번, :ARTIFACT_IDS_JSON 결정 원문 허용 원천, :MAX_CASES 근거 결정 상한
-- ROW_TYPE = 'CHUNK' 는 select_fused_chunks 와 같은 순위 컬럼, 'DECISION' 은 select_decisions 컬럼 + PICK_ORDER(고른 순서).
WITH KEYWORD_SEARCH AS (
    -- 사례·규정별 BM25 순위 (바인드 JSON 배열의 순서가 순위, 1부터)
    SELECT 'CLASSIFICATION_DECISION' AS DOCUMENT_KIND, K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE(:CASE_KEYWORD_JSON, '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
    UNION ALL
    SELECT 'CLASSIFICATION_RULE', K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE(:RULE_KEYWORD_JSON, '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
), VECTOR_SEARCH AS (
    -- 허용 원천 청크의 코사인 거리 순위, 종류별 상위 :SEARCH_COUNT 건
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE, VECTOR_RANK
    FROM (
        SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE,
               ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY DISTANCE, CHUNK_ID) AS VECTOR_RANK
        FROM (
            SELECT D.DOC_KIND AS DOCUMENT_KIND, C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,
                   VECTOR_DISTANCE(C.EMBEDDING, :QUERY_VECTOR, COSINE) AS DISTANCE
            FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D ON D.DOC_ID = C.DOC_ID
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F ON F.DOC_ID = C.DOC_ID AND F.LOC_NO = C.FIRST_LOC_NO
            WHERE C.EMBEDDING IS NOT NULL
              AND ((D.DOC_KIND = 'CLASSIFICATION_DECISION'
                    AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:CASE_ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
                OR (D.DOC_KIND = 'CLASSIFICATION_RULE'
                    AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:RULE_ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)))
        )
    )
    WHERE VECTOR_RANK <= :SEARCH_COUNT
), PICKED AS (
    -- RRF 점수, 종류별 최종 순위, 상위 :FUSED_COUNT 건. 마지막 CHUNK 행과 CASE_PICK 이 함께 쓴다
    SELECT *
    FROM (
        SELECT R.*, ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY RRF_SCORE DESC, CHUNK_ID) AS FINAL_RANK
        FROM (
            SELECT NVL(V.DOCUMENT_KIND, K.DOCUMENT_KIND) AS DOCUMENT_KIND, NVL(V.CHUNK_ID, K.CHUNK_ID) AS CHUNK_ID,
                   V.VECTOR_RANK, K.KEYWORD_RANK, 1 - V.DISTANCE AS SIMILARITY,
                   NVL(1d / (:RRF_C + V.VECTOR_RANK), 0d) + NVL(1d / (:RRF_C + K.KEYWORD_RANK), 0d) AS RRF_SCORE
            FROM VECTOR_SEARCH V
            FULL OUTER JOIN KEYWORD_SEARCH K ON K.DOCUMENT_KIND = V.DOCUMENT_KIND AND K.CHUNK_ID = V.CHUNK_ID
        ) R
    )
    WHERE FINAL_RANK <= :FUSED_COUNT
), CASE_PICK AS (
    -- 근거 결정 고르기: 질문에 적힌 연번의 결정(1그룹)을 먼저, 상위 사례 청크가 속한 결정(2그룹)을 순위대로.
    -- 같은 결정은 GROUP BY 로 하나만 남기고 앞 그룹의 순서를 쓴다. 앞에서 :MAX_CASES 건
    SELECT CLSF_DCSN_ID, PICK_ORDER
    FROM (
        SELECT CLSF_DCSN_ID,
               ROW_NUMBER() OVER (ORDER BY MIN(PICK_GROUP),
                                           MIN(PICK_KEY) KEEP (DENSE_RANK FIRST ORDER BY PICK_GROUP),
                                           CLSF_DCSN_ID) AS PICK_ORDER
        FROM (
            -- 1그룹: select_decision_ids_by_entry 와 같은 조건
            SELECT D.CLSF_DCSN_ID, 1 AS PICK_GROUP, D.NOTICE_ENTRY_NO AS PICK_KEY
            FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
            WHERE D.NOTICE_ENTRY_NO IN (SELECT X.NO FROM JSON_TABLE(:ENTRIES_JSON, '$[*]' COLUMNS (NO NUMBER PATH '$')) X)
              AND EXISTS (SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
                          JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
                          WHERE E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
                            AND L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
            UNION ALL
            -- 2그룹: select_chunks 의 최상위 단위 U · 결정 근거 E 연결과 같은 조건
            SELECT E.CLSF_DCSN_ID, 2, P.FINAL_RANK
            FROM PICKED P
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
              ON C.DOC_ID = SUBSTR(P.CHUNK_ID, 1, INSTR(P.CHUNK_ID, ':') - 1)
             AND C.SEM_CHUNK_NO = TO_NUMBER(SUBSTR(P.CHUNK_ID, INSTR(P.CHUNK_ID, ':') + 1))
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC U
              ON U.DOC_ID = C.DOC_ID AND U.LOC_KIND IN ('SECTION', 'ARTICLE') AND U.PARENT_LOC_NO IS NULL
             AND C.START_OFFSET >= U.START_OFFSET AND C.START_OFFSET < U.END_OFFSET
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
              ON E.DOC_ID = U.DOC_ID AND E.LOC_NO = U.LOC_NO AND E.EVD_ROLE = 'DECISION_TEXT'
            WHERE P.DOCUMENT_KIND = 'CLASSIFICATION_DECISION'
        )
        GROUP BY CLSF_DCSN_ID
    )
    WHERE PICK_ORDER <= :MAX_CASES
)
SELECT 'CHUNK' AS ROW_TYPE,                                            -- 행 종류: 검색 순위
       P.DOCUMENT_KIND, P.CHUNK_ID, P.VECTOR_RANK, P.KEYWORD_RANK, P.SIMILARITY, P.RRF_SCORE, P.FINAL_RANK,
       NULL AS PICK_ORDER, NULL AS CLASSIFICATION_DECISION_ID, NULL AS NOTICE_ENTRY_NO, NULL AS ITEM_NAME,
       NULL AS DECISION_REF_NO, NULL AS PUBLISHED_ON, NULL AS MEETING_LABEL, NULL AS AGENCY_NAME,
       NULL AS DECISION_STATUS_CODE, NULL AS STATUS_CHANGED_ON, NULL AS SUCCESSOR_ENTRY_RAW,
       NULL AS HEADING_RESULT_CODE, NULL AS REVIEW_STATE, NULL AS GOODS_DESCRIPTION, NULL AS DECISION_REASON,
       NULL AS SOURCE_LOCATOR, NULL AS LOCATION_BODY, NULL AS SOURCE_KEY, NULL AS CANONICAL_URL, NULL AS ITEMS_JSON
FROM PICKED P
UNION ALL
SELECT 'DECISION',                                                     -- 행 종류: 근거 결정 (컬럼·JOIN·조건은 select_decisions 와 같다)
       NULL, NULL, NULL, NULL, NULL, NULL, NULL,
       K.PICK_ORDER,                                                   -- 고른 순서 (Python 이 이 순서로 근거 문서를 만든다)
       D.CLSF_DCSN_ID, D.NOTICE_ENTRY_NO, D.ITEM_NM,
       D.DCSN_REF_NO, D.PUBLISHED_ON, D.MEETING_LABEL, D.AGENCY_NM,
       D.DCSN_STATUS_CD, D.STATUS_CHANGED_ON, D.SUCCESSOR_ENTRY_RAW,
       D.HEADING_RESULT_CD, D.REVIEW_STATE, D.GOODS_DESC, D.DCSN_REASON,
       L.SOURCE_LOCATOR,
       DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1),
       S.SOURCE_KEY, X.CANONICAL_URL,
       (SELECT JSON_ARRAYAGG(JSON_OBJECT('CODE_ROLE_CODE' VALUE I.CD_ROLE_CD, 'HS_CODE_RAW' VALUE I.HS_CD_RAW,
                                         'HS6_CODE' VALUE I.HS6_CD, 'CURRENT_MATCH_CODE' VALUE I.CURRENT_MATCH_CD
                                         NULL ON NULL) ORDER BY I.ITEM_NO RETURNING CLOB)
          FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I
         WHERE I.CLSF_DCSN_ID = D.CLSF_DCSN_ID)
FROM CASE_PICK K
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D ON D.CLSF_DCSN_ID = K.CLSF_DCSN_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
  ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC X ON X.DOC_ID = E.DOC_ID
WHERE L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
ORDER BY 1, 2, 8, 9
```

처리 순서: 3.3.1과 같은 `KEYWORD_SEARCH`·`VECTOR_SEARCH`·`RRF_RANKING`·`TOP_CANDIDATES`로 `CHUNK` 행을 만든다. 이어서 `PICKED`가 질문 연번의 결정(1그룹)과 상위 사례 청크의 결정(2그룹)을 모아 중복을 지우고 `CASE_PICK`이 앞 `MAX_CASES`건에 `PICK_ORDER`를 붙이며, 마지막에 그 결정의 원문·번호 항목 `DECISION` 행을 읽는다. 순위·고른 순서가 결과 열에 남아 중간 결과를 추적할 수 있다.

**복사 실행용 쿼리.** [07_retrieval_select_search_bundle.sql](실행쿼리/simple_project/07_retrieval_select_search_bundle.sql). 질문 벡터는 1,536개 실수라 문장에 넣지 않고 **저장 청크 `20261211_000001:1`의 임베딩을 서브쿼리로 읽어** 대신 쓴다. 키워드 순위는 `["20261211_000001:1", "20261211_000001:3"]`(사례)·`[]`(규정) 예시 값, 허용 원천은 사례 `["20261211_000017"]`·규정 `["20261211_000018"]`, `ENTRIES_JSON = '[563]'`, `SEARCH_COUNT = 20`, `RRF_C = 60`, `FUSED_COUNT = 12`, `MAX_CASES = 5`다. 2026-12-20 사용자가 읽기 전용으로 실행한 문장과 같다(파일 끝의 `;`만 다르다).

<details><summary>복사 실행용 쿼리 펼치기</summary>

```sql
-- ============================================================================
-- 조회명 : select_search_bundle (복사 실행용)
-- 값     : QUERY_VECTOR = 저장 청크 20261211_000001:1 의 임베딩 (질문 벡터 대신. 질문 벡터는 1,536개 실수라 문장에 넣기 어렵다)
--          CASE_KEYWORD_JSON = '["20261211_000001:1", "20261211_000001:3"]', RULE_KEYWORD_JSON = '[]' (BM25 순위 예시)
--          CASE_ARTIFACT_IDS_JSON = '["20261211_000017"]', RULE_ARTIFACT_IDS_JSON = '["20261211_000018"]'
--          ENTRIES_JSON = '[563]', ARTIFACT_IDS_JSON = '["20261211_000017"]'
--          SEARCH_COUNT = 20, RRF_C = 60, FUSED_COUNT = 12, MAX_CASES = 5 (설정 상수)
--          근거: 저장 청크 임베딩·예시 키워드 순위·질문 연번 563 (실제 질문 벡터 대신)
-- 구분   : 복사 실행용. [실행 12-20] 사용자가 읽기 전용으로 실행 (결과는 아래 '실제 실행 결과')
-- ============================================================================
WITH KEYWORD_SEARCH AS (
    -- [select_fused_chunks 와 같은 계산] 사례·규정별 BM25 순위 (바인드 배열 순서가 순위)
    SELECT 'CLASSIFICATION_DECISION' AS DOCUMENT_KIND, K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE('["20261211_000001:1", "20261211_000001:3"]', '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
    UNION ALL
    SELECT 'CLASSIFICATION_RULE', K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE('[]', '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
), VECTOR_SEARCH AS (
    -- [VECTOR_DISTANCES + VECTOR_SEARCH 와 같은 계산] 허용 원천 청크의 코사인 거리 순위, 종류별 상위 20 건
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE, VECTOR_RANK
    FROM (
        SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE,
               ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY DISTANCE, CHUNK_ID) AS VECTOR_RANK
        FROM (
            SELECT D.DOC_KIND AS DOCUMENT_KIND, C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,
                   VECTOR_DISTANCE(C.EMBEDDING, (SELECT Q.EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK Q WHERE Q.DOC_ID = '20261211_000001' AND Q.SEM_CHUNK_NO = 1), COSINE) AS DISTANCE
            FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D ON D.DOC_ID = C.DOC_ID
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F ON F.DOC_ID = C.DOC_ID AND F.LOC_NO = C.FIRST_LOC_NO
            WHERE C.EMBEDDING IS NOT NULL
              AND ((D.DOC_KIND = 'CLASSIFICATION_DECISION'
                    AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000017"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
                OR (D.DOC_KIND = 'CLASSIFICATION_RULE'
                    AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000018"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)))
        )
    )
    WHERE VECTOR_RANK <= 20
), PICKED AS (
    -- [select_fused_chunks 의 RRF_RANKING + TOP_CANDIDATES + 최종 WHERE 와 같은 계산] RRF 점수, 종류별 최종 순위, 상위 12 건
    -- 아래 두 곳(CASE_PICK, 마지막 CHUNK 행)에서 쓰므로 WITH 로 둔다
    SELECT *
    FROM (
        SELECT R.*, ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY RRF_SCORE DESC, CHUNK_ID) AS FINAL_RANK
        FROM (
            SELECT NVL(V.DOCUMENT_KIND, K.DOCUMENT_KIND) AS DOCUMENT_KIND, NVL(V.CHUNK_ID, K.CHUNK_ID) AS CHUNK_ID,
                   V.VECTOR_RANK, K.KEYWORD_RANK, 1 - V.DISTANCE AS SIMILARITY,
                   NVL(1d / (60 + V.VECTOR_RANK), 0d) + NVL(1d / (60 + K.KEYWORD_RANK), 0d) AS RRF_SCORE
            FROM VECTOR_SEARCH V
            FULL OUTER JOIN KEYWORD_SEARCH K ON K.DOCUMENT_KIND = V.DOCUMENT_KIND AND K.CHUNK_ID = V.CHUNK_ID
        ) R
    )
    WHERE FINAL_RANK <= 12
), CASE_PICK AS (
    -- [묶음에서 SQL 로 옮김] 근거 결정 고르기 (묶음 전 Python case_documents 의 순서·중복 제거·상한)
    -- 연번 결정(1그룹)을 먼저, 검색 결정(2그룹)을 순위대로. 같은 결정은 GROUP BY 로 하나만 남기고 앞 그룹의 순서를 쓴다
    SELECT CLSF_DCSN_ID, PICK_ORDER
    FROM (
        SELECT CLSF_DCSN_ID,
               ROW_NUMBER() OVER (ORDER BY MIN(PICK_GROUP),
                                           MIN(PICK_KEY) KEEP (DENSE_RANK FIRST ORDER BY PICK_GROUP),
                                           CLSF_DCSN_ID) AS PICK_ORDER
        FROM (
            -- 1그룹: 질문에 적힌 연번의 결정 (조건은 select_decision_ids_by_entry 와 같음)
            SELECT D.CLSF_DCSN_ID, 1 AS PICK_GROUP, D.NOTICE_ENTRY_NO AS PICK_KEY
            FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
            WHERE D.NOTICE_ENTRY_NO IN (SELECT X.NO FROM JSON_TABLE('[563]', '$[*]' COLUMNS (NO NUMBER PATH '$')) X)
              AND EXISTS (SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
                          JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
                          WHERE E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
                            AND L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000017"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
            UNION ALL
            -- 2그룹: 상위 사례 청크가 속한 결정 (select_chunks 의 최상위 단위 U · 결정 근거 E 연결과 같은 조건)
            SELECT E.CLSF_DCSN_ID, 2, P.FINAL_RANK
            FROM PICKED P
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
              ON C.DOC_ID = SUBSTR(P.CHUNK_ID, 1, INSTR(P.CHUNK_ID, ':') - 1)
             AND C.SEM_CHUNK_NO = TO_NUMBER(SUBSTR(P.CHUNK_ID, INSTR(P.CHUNK_ID, ':') + 1))
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC U
              ON U.DOC_ID = C.DOC_ID AND U.LOC_KIND IN ('SECTION', 'ARTICLE') AND U.PARENT_LOC_NO IS NULL
             AND C.START_OFFSET >= U.START_OFFSET AND C.START_OFFSET < U.END_OFFSET
            JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
              ON E.DOC_ID = U.DOC_ID AND E.LOC_NO = U.LOC_NO AND E.EVD_ROLE = 'DECISION_TEXT'
            WHERE P.DOCUMENT_KIND = 'CLASSIFICATION_DECISION'
        )
        GROUP BY CLSF_DCSN_ID
    )
    WHERE PICK_ORDER <= 5
)
SELECT 'CHUNK' AS ROW_TYPE,                                            -- 행 종류: 검색 순위
       P.DOCUMENT_KIND, P.CHUNK_ID, P.VECTOR_RANK, P.KEYWORD_RANK, P.SIMILARITY, P.RRF_SCORE, P.FINAL_RANK,
       NULL AS PICK_ORDER, NULL AS CLASSIFICATION_DECISION_ID, NULL AS NOTICE_ENTRY_NO, NULL AS ITEM_NAME,
       NULL AS DECISION_REF_NO, NULL AS PUBLISHED_ON, NULL AS MEETING_LABEL, NULL AS AGENCY_NAME,
       NULL AS DECISION_STATUS_CODE, NULL AS STATUS_CHANGED_ON, NULL AS SUCCESSOR_ENTRY_RAW,
       NULL AS HEADING_RESULT_CODE, NULL AS REVIEW_STATE, NULL AS GOODS_DESCRIPTION, NULL AS DECISION_REASON,
       NULL AS SOURCE_LOCATOR, NULL AS LOCATION_BODY, NULL AS SOURCE_KEY, NULL AS CANONICAL_URL, NULL AS ITEMS_JSON
FROM PICKED P
UNION ALL
SELECT 'DECISION',                                                     -- 행 종류: 근거 결정 (컬럼·JOIN·조건은 select_decisions 와 같음)
       NULL, NULL, NULL, NULL, NULL, NULL, NULL,
       K.PICK_ORDER,                                                   -- 고른 순서 (Python 이 이 순서로 근거 문서를 만든다)
       D.CLSF_DCSN_ID, D.NOTICE_ENTRY_NO, D.ITEM_NM,
       D.DCSN_REF_NO, D.PUBLISHED_ON, D.MEETING_LABEL, D.AGENCY_NM,
       D.DCSN_STATUS_CD, D.STATUS_CHANGED_ON, D.SUCCESSOR_ENTRY_RAW,
       D.HEADING_RESULT_CD, D.REVIEW_STATE, D.GOODS_DESC, D.DCSN_REASON,
       L.SOURCE_LOCATOR,
       DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1),
       S.SOURCE_KEY, X.CANONICAL_URL,
       (SELECT JSON_ARRAYAGG(JSON_OBJECT('CODE_ROLE_CODE' VALUE I.CD_ROLE_CD, 'HS_CODE_RAW' VALUE I.HS_CD_RAW,
                                         'HS6_CODE' VALUE I.HS6_CD, 'CURRENT_MATCH_CODE' VALUE I.CURRENT_MATCH_CD
                                         NULL ON NULL) ORDER BY I.ITEM_NO RETURNING CLOB)
          FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I
         WHERE I.CLSF_DCSN_ID = D.CLSF_DCSN_ID)
FROM CASE_PICK K
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D ON D.CLSF_DCSN_ID = K.CLSF_DCSN_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
  ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC X ON X.DOC_ID = E.DOC_ID
WHERE L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000017"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
ORDER BY 1, 2, 8, 9
```

</details>

**반환 구조.** 한 결과 집합(28개 컬럼)에 두 종류 행이 섞여 나온다.

| 행 종류 | 값이 있는 컬럼 (한글 설명) | 행 수 |
|---|---|---|
| `CHUNK` | `DOCUMENT_KIND` 문서 종류(`CLASSIFICATION_DECISION` 결정 사례·`CLASSIFICATION_RULE` 해석 규정), `CHUNK_ID` 청크 ID(`문서ID:청크번호`), `VECTOR_RANK` 벡터 순위(상위 20 밖이면 `NULL`), `KEYWORD_RANK` 키워드 순위(없으면 `NULL`), `SIMILARITY` `1 - 코사인 거리`, `RRF_SCORE` RRF 점수, `FINAL_RANK` 종류별 최종 순위 | 종류별 최대 `FUSED_COUNT`(12)행 |
| `DECISION` | `PICK_ORDER` 고른 순서, 그리고 3.3.3 `select_decisions`와 같은 결정 컬럼: `CLASSIFICATION_DECISION_ID` 결정 ID, `NOTICE_ENTRY_NO` 고시 연번, `ITEM_NAME` 품목명, `DECISION_REF_NO` 결정 고시 번호, `PUBLISHED_ON` 공표일, `MEETING_LABEL` 회의 표기, `AGENCY_NAME` 기관명, `DECISION_STATUS_CODE` 결정 상태, `STATUS_CHANGED_ON` 상태 변경일, `SUCCESSOR_ENTRY_RAW` 후속 연번 원문, `HEADING_RESULT_CODE` 호 결과 코드, `REVIEW_STATE` 검토 상태, `GOODS_DESCRIPTION` 물품 설명, `DECISION_REASON` 결정 이유, `SOURCE_LOCATOR` 원문 위치 표기, `LOCATION_BODY` 결정 원문(최대 32,000자), `SOURCE_KEY` 출처 키, `CANONICAL_URL` 원문 URL, `ITEMS_JSON` 번호 항목 배열(CLOB JSON, 키 `CODE_ROLE_CODE`·`HS_CODE_RAW`·`HS6_CODE`·`CURRENT_MATCH_CODE`) | 최대 `MAX_CASES`(5)행 |

근거 결정을 고르는 규칙(`CASE_PICK`): 질문에 적힌 연번의 결정을 1그룹, 상위 사례 청크가 속한 결정을 순위대로 2그룹으로 놓고, 같은 결정은 앞의 것 하나만 남긴 뒤 앞에서 `MAX_CASES`건에 `PICK_ORDER`를 붙인다. 묶음 전 Python `case_documents`가 하던 것과 같은 순서다.

Python 분리 방식: `TradeRepository.search_bundle`이 `row_type = 'CHUNK'` 행은 `fused_rows`로 `{종류: [순위 행]}`을 만들고, `'DECISION'` 행은 `pick_order` 순으로 정렬해 돌려준다.

**실제 실행 결과.** **[실행 12-20]** 2026-12-20 사용자가 위 복사 실행용 쿼리를 읽기 전용으로 실행한 결과다. **29행**(`CHUNK` 24행 = 결정 사례 12 + 해석 규정 12, `DECISION` 5행). 종류별 12행, 결정 5건으로 기대와 같았고 연번 563의 결정이 `PICK_ORDER` 1이었다.

> [!IMPORTANT]
> **아래 두 표는 원래 하나의 결과다.** 묶음 B는 `UNION ALL`로 **한 번에 29행(컬럼 28개)** 을 돌려준다.
> `CHUNK` 행(24행)은 검색 순위 컬럼 8개에만 값이 있고, `DECISION` 행(5행)은 결정 컬럼에만 값이 있다. 나머지 컬럼은 비어 있다.
> 문서에서는 보기 쉽게 **`ROW_TYPE`별로 표를 나누고 빈 컬럼을 뺐다.** 실제 결과 모양 그대로는 [전체 29행 CSV](실행결과/simple_project/2_검색과_근거결정_전체.csv)에 있다.
> Python도 같은 방식으로 `ROW_TYPE`을 보고 두 묶음으로 나눠 쓴다. 긴 값은 눌러서 펼친다.

**`CHUNK` 행 (24행)**

<div style="overflow:auto; max-height:420px; border:1px solid #d0d7de;">
<table style="border-collapse:collapse; font-size:12px; white-space:nowrap;">
<thead><tr><th style="position:sticky; top:0; background:#f6f8fa;">#</th><th style="position:sticky; top:0; background:#f6f8fa;">ROW_TYPE</th><th style="position:sticky; top:0; background:#f6f8fa;">DOCUMENT_KIND</th><th style="position:sticky; top:0; background:#f6f8fa;">CHUNK_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">VECTOR_RANK</th><th style="position:sticky; top:0; background:#f6f8fa;">KEYWORD_RANK</th><th style="position:sticky; top:0; background:#f6f8fa;">SIMILARITY</th><th style="position:sticky; top:0; background:#f6f8fa;">RRF_SCORE</th><th style="position:sticky; top:0; background:#f6f8fa;">FINAL_RANK</th></tr><tr><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;"></th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">행 종류†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">문서 유형</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">청크 ID(문서 ID:청크 번호)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">벡터 순위†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">키워드(BM25) 순위†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유사도(1 - 코사인 거리)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">RRF 점수†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">최종 순위†</th></tr></thead>
<tbody>
<tr valign="top"><td>1</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:1</td><td>1</td><td>1</td><td>1.0</td><td>0.03278688524590164</td><td>1</td></tr>
<tr valign="top"><td>2</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:3</td><td>2</td><td>2</td><td>0.794906099330001</td><td>0.03225806451612903</td><td>2</td></tr>
<tr valign="top"><td>3</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:6</td><td>3</td><td></td><td>0.791074591764929</td><td>0.015873015873015872</td><td>3</td></tr>
<tr valign="top"><td>4</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:12</td><td>4</td><td></td><td>0.7879836348071024</td><td>0.015625</td><td>4</td></tr>
<tr valign="top"><td>5</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:509</td><td>5</td><td></td><td>0.7816709062861386</td><td>0.015384615384615385</td><td>5</td></tr>
<tr valign="top"><td>6</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:526</td><td>6</td><td></td><td>0.7761286914428881</td><td>0.015151515151515152</td><td>6</td></tr>
<tr valign="top"><td>7</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:23</td><td>7</td><td></td><td>0.774480279389522</td><td>0.014925373134328358</td><td>7</td></tr>
<tr valign="top"><td>8</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:39</td><td>8</td><td></td><td>0.7742125764160753</td><td>0.014705882352941176</td><td>8</td></tr>
<tr valign="top"><td>9</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:30</td><td>9</td><td></td><td>0.7730724497377696</td><td>0.014492753623188406</td><td>9</td></tr>
<tr valign="top"><td>10</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:15</td><td>10</td><td></td><td>0.7693977182069928</td><td>0.014285714285714285</td><td>10</td></tr>
<tr valign="top"><td>11</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:145</td><td>11</td><td></td><td>0.7672629267377823</td><td>0.014084507042253521</td><td>11</td></tr>
<tr valign="top"><td>12</td><td>CHUNK</td><td>CLASSIFICATION_DECISION</td><td>20261211_000001:29</td><td>12</td><td></td><td>0.7663198631095568</td><td>0.013888888888888888</td><td>12</td></tr>
</tbody>
</table>
</div>

<details><summary>나머지 12행 펼치기 (13~24행)</summary>

<div style="overflow:auto; max-height:420px; border:1px solid #d0d7de;">
<table style="border-collapse:collapse; font-size:12px; white-space:nowrap;">
<thead><tr><th style="position:sticky; top:0; background:#f6f8fa;">#</th><th style="position:sticky; top:0; background:#f6f8fa;">ROW_TYPE</th><th style="position:sticky; top:0; background:#f6f8fa;">DOCUMENT_KIND</th><th style="position:sticky; top:0; background:#f6f8fa;">CHUNK_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">VECTOR_RANK</th><th style="position:sticky; top:0; background:#f6f8fa;">KEYWORD_RANK</th><th style="position:sticky; top:0; background:#f6f8fa;">SIMILARITY</th><th style="position:sticky; top:0; background:#f6f8fa;">RRF_SCORE</th><th style="position:sticky; top:0; background:#f6f8fa;">FINAL_RANK</th></tr><tr><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;"></th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">행 종류†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">문서 유형</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">청크 ID(문서 ID:청크 번호)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">벡터 순위†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">키워드(BM25) 순위†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유사도(1 - 코사인 거리)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">RRF 점수†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">최종 순위†</th></tr></thead>
<tbody>
<tr valign="top"><td>13</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:171</td><td>1</td><td></td><td>0.5435358638805862</td><td>0.01639344262295082</td><td>1</td></tr>
<tr valign="top"><td>14</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:164</td><td>2</td><td></td><td>0.5404181052643573</td><td>0.016129032258064516</td><td>2</td></tr>
<tr valign="top"><td>15</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:166</td><td>3</td><td></td><td>0.5266733562590074</td><td>0.015873015873015872</td><td>3</td></tr>
<tr valign="top"><td>16</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:128</td><td>4</td><td></td><td>0.5210062291850331</td><td>0.015625</td><td>4</td></tr>
<tr valign="top"><td>17</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:152</td><td>5</td><td></td><td>0.5180742656216953</td><td>0.015384615384615385</td><td>5</td></tr>
<tr valign="top"><td>18</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:32</td><td>6</td><td></td><td>0.5151829735911821</td><td>0.015151515151515152</td><td>6</td></tr>
<tr valign="top"><td>19</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:46</td><td>7</td><td></td><td>0.5139740979156241</td><td>0.014925373134328358</td><td>7</td></tr>
<tr valign="top"><td>20</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:149</td><td>8</td><td></td><td>0.5129137320839088</td><td>0.014705882352941176</td><td>8</td></tr>
<tr valign="top"><td>21</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:154</td><td>9</td><td></td><td>0.5100539004313238</td><td>0.014492753623188406</td><td>9</td></tr>
<tr valign="top"><td>22</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:170</td><td>10</td><td></td><td>0.5074640149025768</td><td>0.014285714285714285</td><td>10</td></tr>
<tr valign="top"><td>23</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:51</td><td>11</td><td></td><td>0.5030447803835284</td><td>0.014084507042253521</td><td>11</td></tr>
<tr valign="top"><td>24</td><td>CHUNK</td><td>CLASSIFICATION_RULE</td><td>20261211_000002:118</td><td>12</td><td></td><td>0.5016630683088599</td><td>0.013888888888888888</td><td>12</td></tr>
</tbody>
</table>
</div>

</details>

[전체 24행 CSV](실행결과/simple_project/2a_CHUNK행.csv) (GitHub에서 열면 스크롤되는 표로 보인다)

**`DECISION` 행 (5행)**

<div style="overflow:auto; max-height:300px; border:1px solid #d0d7de;">
<table style="border-collapse:collapse; font-size:12px; white-space:nowrap;">
<thead><tr><th style="position:sticky; top:0; background:#f6f8fa;">#</th><th style="position:sticky; top:0; background:#f6f8fa;">ROW_TYPE</th><th style="position:sticky; top:0; background:#f6f8fa;">PICK_ORDER</th><th style="position:sticky; top:0; background:#f6f8fa;">CLASSIFICATION_DECISION_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">NOTICE_ENTRY_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">ITEM_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">DECISION_REF_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">PUBLISHED_ON</th><th style="position:sticky; top:0; background:#f6f8fa;">MEETING_LABEL</th><th style="position:sticky; top:0; background:#f6f8fa;">AGENCY_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">DECISION_STATUS_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">STATUS_CHANGED_ON</th><th style="position:sticky; top:0; background:#f6f8fa;">SUCCESSOR_ENTRY_RAW</th><th style="position:sticky; top:0; background:#f6f8fa;">HEADING_RESULT_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">REVIEW_STATE</th><th style="position:sticky; top:0; background:#f6f8fa;">GOODS_DESCRIPTION</th><th style="position:sticky; top:0; background:#f6f8fa;">DECISION_REASON</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_LOCATOR</th><th style="position:sticky; top:0; background:#f6f8fa;">LOCATION_BODY</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_KEY</th><th style="position:sticky; top:0; background:#f6f8fa;">CANONICAL_URL</th><th style="position:sticky; top:0; background:#f6f8fa;">ITEMS_JSON</th></tr><tr><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;"></th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">행 종류†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">고른 순서†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">품목분류 결정 ID</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">고시 별표 연번</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">물품명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">고시·결정 번호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">고시일</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">위원회 회차 표기</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">결정 기관명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">결정 상태 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">삭제·재변경 일자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">재변경 대상 연번 원문</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">단일·복수 세번 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">검토 상태 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">물품 설명 원문</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">결정 사유 원문</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">파일 위치 또는 원천 경로</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">결정 원문(문서 전문에서 잘라 냄)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">제공 채널 키</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">정식 원문 확인 주소</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">번호 항목 목록(JSON)†</th></tr></thead>
<tbody>
<tr valign="top"><td>1</td><td>DECISION</td><td>1</td><td>20261211_000563</td><td>563</td><td>스마트폰용 Window Glass 2건</td><td>제2024-17호</td><td>20240411</td><td>2024년제1회품목분류위원회</td><td>관세청</td><td>ACTIVE</td><td></td><td></td><td>UNVERIFIED</td><td>AUTO_EXTRACTED</td><td><details><summary>스마트폰의전면부에부착되는윈도우글라스로, 투명…</summary><div style="white-space:normal; min-width:420px;">스마트폰의전면부에부착되는윈도우글라스로, 투명한강화유리원판을제품 형상에 맞게 절단, 홀가공한 후 화면이 표시되는 영역은 지문방지 (Anti-Fingerprint) 코팅하고, 테두리는비전도성차폐잉크(Black Matrix)로인쇄 한물품(전기전도성잉크로는인쇄되지않음) ※ 상세물품설명은종전공문각각참조</div></details></td><td><details><summary>안전유리로보아제7007.19-1000호에분류…</summary><div style="white-space:normal; min-width:420px;">안전유리로보아제7007.19-1000호에분류(WCO 제72차HS위원회승인된HS분류의견서 (’23.9월) 및제2024년제1회품목분류위원회결정사항)</div></details></td><td>연번 563 (651쪽)</td><td><details><summary>563. 스마트폰용Window Glass 2…</summary><div style="white-space:normal; min-width:420px;">563. 스마트폰용Window Glass 2건에대한품목분류변경고시 제2024-17호 (2024.04.11.) 관세법제87조에따라품목분류를변경한물품에대하여다음과같이고시합니다. ㅇ 품명및종전공문 번호 품 명 종전공문 1 Window Glasss ;A40300-10036A ; A40300-10036A ; 65.53mm X 127.96mm X 0.6mm ; 중국 품목분류3과-2093 (2014.9.26.) 2 WINDOW GLASS ; V120 ; 118.09-59.59-0.7MM ; CN 품목분류3과-1711 (2015.6.25.) ㅇ 물품설명 - 스마트폰의전면부에부착되는윈도우글라스로, 투명한강화유리원판을제품 형상에 맞게 절단, 홀가공한 후 화면이 표시되는 영역은 지문방지 (Anti-Fingerprint) 코팅하고, 테두리는비전도성차폐잉크(Black Matrix)로인쇄 한물품(전기전도성잉크로는인쇄되지않음) ※ 상세물품설명은종전공문각각참조 ㅇ 변경전HS 품목번호: 제8517.70-1029호 ㅇ 변경후HS 품목번호: 제7007.19-1000호 ㅇ 변경사유 - 안전유리로보아제7007.19-1000호에분류(WCO 제72차HS위원회승인된HS분류의견서 (’23.9월) 및제2024년제1회품목분류위원회결정사항) (적용일) 본고시는변경내용을통지받은날과고시또는공표일중빠른날 (변경일)부터변경된품목분류를적용하되, 변경일부터30일이지나기전에우 리나라에수출하기위하여선적된물품에대하여변경전의품목분류를적 용하는것이수입신고인에게유리한경우에는변경전의품목분류를적용할 수있다.</div></details></td><td>SRC_CLASS_NOTICE</td><td><details><summary>https://www.law.go.kr/LS…</summary><div style="white-space:normal; min-width:420px;">https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593</div></details></td><td>oracle.sql.CLOB@24558e3e</td></tr>
<tr valign="top"><td>2</td><td>DECISION</td><td>2</td><td>20261211_000001</td><td>1</td><td>Air Leak Tester</td><td>제2002-07호</td><td>20020226</td><td>2002년제1회품목분류실무위원회</td><td>관세청</td><td>ACTIVE</td><td></td><td></td><td>UNVERIFIED</td><td>NEEDS_REVIEW</td><td><details><summary>변경사유 9026.20-900 0 9026.…</summary><div style="white-space:normal; min-width:420px;">변경사유 9026.20-900 0 9026.80-900 0 평가분류47281- 523(2000.6.24) 9031.80-907 0 9031.80-907 0 Air Leak Tester ATEQF Series (F, FP, F2P, F2PP, F500, F510, F520, F530~F580) ATEQG Series (G, GP, G500, G510, G520, G53 0～G580) 시험압, 차압 감지센서를구 비한물품으로 차압센서의동 작원리를 이 용, 시험시료 와비교시료에 채워진압력을 이용하여안정 화되었을때의 압력을비교하 는 기기로 시 험결과는누설 여부에 따라 합격, 불합격 으로표시 2002년제1회품목 분류실무위원회결 정(ATEQ F Series와ATEQ G Series는누설여부 에따른양․불량 판정을할수있는 기기로이는기체 의유량및압력측 정용기기가아닌 본기기의원리를 이용한 흠․균열장 치이므로 HSK 9031. 80-9070호에 분류함 (시행일) 본고시는2002년3월4일부터시행하되, 관세법제87조제3항에따라변경 일로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여</div></details></td><td></td><td>연번 1 (27쪽)</td><td><details><summary>1. Air Leak Tester ATEQF…</summary><div style="white-space:normal; min-width:420px;">1. Air Leak Tester ATEQF Series 및ATEQG Series품목분류 변경고시 기존고시번호제2002-7 호 ( 2 0 0 2 . 2 . 2 6 ) 관세법제87조제1항및제2항의규정에의거품목분류를변경한물품에대하여 다음과같이고시합니다. 변경전 HS품목번호 변경후 HS품목번호 품 명 물품설명 변경사유 9026.20-900 0 9026.80-900 0 평가분류47281- 523(2000.6.24) 9031.80-907 0 9031.80-907 0 Air Leak Tester ATEQF Series (F, FP, F2P, F2PP, F500, F510, F520, F530~F580) ATEQG Series (G, GP, G500, G510, G520, G53 0～G580) 시험압, 차압 감지센서를구 비한물품으로 차압센서의동 작원리를 이 용, 시험시료 와비교시료에 채워진압력을 이용하여안정 화되었을때의 압력을비교하 는 기기로 시 험결과는누설 여부에 따라 합격, 불합격 으로표시 2002년제1회품목 분류실무위원회결 정(ATEQ F Series와ATEQ G Series는누설여부 에따른양․불량 판정을할수있는 기기로이는기체 의유량및압력측 정용기기가아닌 본기기의원리를 이용한 흠․균열장 치이므로 HSK 9031. 80-9070호에 분류함 (시행일) 본고시는2002년3월4일부터시행하되, 관세법제87조제3항에따라변경 일로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여 변경전의품목분류를적용하는것이수입신고인에게유리한때에는변경전의품목 분류를적용할수있다.</div></details></td><td>SRC_CLASS_NOTICE</td><td><details><summary>https://www.law.go.kr/LS…</summary><div style="white-space:normal; min-width:420px;">https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593</div></details></td><td></td></tr>
<tr valign="top"><td>3</td><td>DECISION</td><td>3</td><td>20261211_000003</td><td>3</td><td>Gas Panel</td><td>제2002-12호</td><td>20020318</td><td>2001년제1회품목분류실무위원회</td><td>관세청</td><td>ACTIVE</td><td></td><td></td><td>UNVERIFIED</td><td>NEEDS_REVIEW</td><td><details><summary>변경사유 9032.81-209 1 (2001…</summary><div style="white-space:normal; min-width:420px;">변경사유 9032.81-209 1 (2001년제1 회품목분류 실무위원회) 9032.89-909 0 Gas Panels ; IGS Gas System with air operate valve 14, manul valve 13, needle valve 4, mass f l o w controller 4, filter 1, presure transdure 1, hea ting line 밸브등으로 조합된 판넬 형태의 물품 으로 반도체 제조 장비중 A L D 장비의 막성장 공정 상에서 특정 의 반응가스 의 적정량을 장비 전체의 중앙제어에 의해 공급할 수있도록제 작된장비 2002년제2회품 목분류실무위원 회결정(제9032.81 소호및제9032.89소 호의분류와관련, 유량센서에의해질 량유량에비례한온 도변화를 포착하여 전기신호로 변환하 고, 변환된유량신호 는 비교제어회로에 서설정출력신호의 차로밸브를구동시 키는방식의기기로 액압식또는공기식 이아니므로HSK 9032.89-9090호에분 류함) (시행일) 본고시는2002년3월25일부터시행하되, 관세법제87조제3항에따라변경 일로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여</div></details></td><td></td><td>연번 3 (29쪽)</td><td><details><summary>3. Gas Panels ; IGS Gas …</summary><div style="white-space:normal; min-width:420px;">3. Gas Panels ; IGS Gas System 품목분류변경고시 기존고시번호제2002-12 호 ( 2 0 0 2 . 3 . 1 8 ) 관세법제87조제1항및제2항의규정에의거품목분류를변경한물품에대하여 다음과같이고시합니다. 변경전 HS품목번호 변경후 HS품목번호 품 명 물품설명 변경사유 9032.81-209 1 (2001년제1 회품목분류 실무위원회) 9032.89-909 0 Gas Panels ; IGS Gas System with air operate valve 14, manul valve 13, needle valve 4, mass f l o w controller 4, filter 1, presure transdure 1, hea ting line 밸브등으로 조합된 판넬 형태의 물품 으로 반도체 제조 장비중 A L D 장비의 막성장 공정 상에서 특정 의 반응가스 의 적정량을 장비 전체의 중앙제어에 의해 공급할 수있도록제 작된장비 2002년제2회품 목분류실무위원 회결정(제9032.81 소호및제9032.89소 호의분류와관련, 유량센서에의해질 량유량에비례한온 도변화를 포착하여 전기신호로 변환하 고, 변환된유량신호 는 비교제어회로에 서설정출력신호의 차로밸브를구동시 키는방식의기기로 액압식또는공기식 이아니므로HSK 9032.89-9090호에분 류함) (시행일) 본고시는2002년3월25일부터시행하되, 관세법제87조제3항에따라변경 일로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여 변경전의품목분류를적용하는것이수입신고인에게유리한때에는변경전의품목 분류를적용할수있다.</div></details></td><td>SRC_CLASS_NOTICE</td><td><details><summary>https://www.law.go.kr/LS…</summary><div style="white-space:normal; min-width:420px;">https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593</div></details></td><td></td></tr>
<tr valign="top"><td>4</td><td>DECISION</td><td>4</td><td>20261211_000006</td><td>6</td><td>Network Analyzer</td><td>제2002-25호</td><td>20020823</td><td>2002년제6회품목분류실무위원회</td><td>관세청</td><td>ACTIVE</td><td></td><td></td><td>UNVERIFIED</td><td>NEEDS_REVIEW</td><td><details><summary>변 경 사 유 9030.40-9000 1. …</summary><div style="white-space:normal; min-width:420px;">변 경 사 유 9030.40-9000 1. 99년 제6 회 품목분류 실무위원회 ( 검사분류 47281- 468, ‘99.6.30) 2. 품목분류사 전회시 ( 검사분류 47281- 471, ‘99. 6.30) 9030.83-0000 (기록장치를 갖춘것) 9030.89-0000 (기록장치를 갖추지 않은 것) 300Khz～3Ghz의주 파수영역에서RF 통신, 우주항공, 국 방및이동통신, 가 전산업등의R&amp;D 또는 제조부분에 서사용되는기기 로 제조부품들의 성능테스트, 케이 블에대한손실과 속도계수를 특성 화하여케이블손 상의영향을점검 및멀티포트부품 의 Throughput 향상 기능 등을 갖고있음. 2002년제6회품목 분류실무위원회 결 정[Network Analyzer 8714ES의 기능은 주파수특성, 반사계 수, 임피던스, 위상 등의 전기적 특성 에대한측정기능 과 데이터 전송신 호측정기능등전 기통신 및 전기적 특성 테스트 기능 을수행하는기기이 므로 HSK 9030.83(89)-0000호 에분류함] (시행일) 본고시는관보게재일로부터시행하되, 관세법제87조제3항에따라변경일 로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여</div></details></td><td></td><td>연번 6 (32쪽)</td><td><details><summary>6. Network Analyzer 8714…</summary><div style="white-space:normal; min-width:420px;">6. Network Analyzer 8714ES 품목분류변경고시 기존고시번호제2002-25 호 ( 2 0 0 2 . 8 . 2 3 ) 관세법제87조제1항및제2항의규정에의거품목분류를변경한물품에대하여 다음과같이고시합니다. 변경전 HS품목번호 변경후 HS품목번호 물 품 설 명 변 경 사 유 9030.40-9000 1. 99년 제6 회 품목분류 실무위원회 ( 검사분류 47281- 468, ‘99.6.30) 2. 품목분류사 전회시 ( 검사분류 47281- 471, ‘99. 6.30) 9030.83-0000 (기록장치를 갖춘것) 9030.89-0000 (기록장치를 갖추지 않은 것) 300Khz～3Ghz의주 파수영역에서RF 통신, 우주항공, 국 방및이동통신, 가 전산업등의R&amp;D 또는 제조부분에 서사용되는기기 로 제조부품들의 성능테스트, 케이 블에대한손실과 속도계수를 특성 화하여케이블손 상의영향을점검 및멀티포트부품 의 Throughput 향상 기능 등을 갖고있음. 2002년제6회품목 분류실무위원회 결 정[Network Analyzer 8714ES의 기능은 주파수특성, 반사계 수, 임피던스, 위상 등의 전기적 특성 에대한측정기능 과 데이터 전송신 호측정기능등전 기통신 및 전기적 특성 테스트 기능 을수행하는기기이 므로 HSK 9030.83(89)-0000호 에분류함] (시행일) 본고시는관보게재일로부터시행하되, 관세법제87조제3항에따라변경일 로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여변 경전의품목분류를적용하는것이수입신고인에게유리한때에는변경전의품목분 류를적용할수있다.</div></details></td><td>SRC_CLASS_NOTICE</td><td><details><summary>https://www.law.go.kr/LS…</summary><div style="white-space:normal; min-width:420px;">https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593</div></details></td><td></td></tr>
<tr valign="top"><td>5</td><td>DECISION</td><td>5</td><td>20261211_000012</td><td>12</td><td>Electro Static Chuck</td><td>제2003-06호</td><td>20030307</td><td>2003년제1회품목분류실무위원회</td><td>관세청</td><td>ACTIVE</td><td></td><td></td><td>UNVERIFIED</td><td>NEEDS_REVIEW</td><td><details><summary>변 경 사 유 8505.90-0000 평가분…</summary><div style="white-space:normal; min-width:420px;">변 경 사 유 8505.90-0000 평가분류47281 -84(2001. 1.20) 평가분류47281 -737(2001. 8. 6) 평가분류47281 -751(2001.8.7) 평가분류 47281 -748(2001. 8. 7) 8466.93-1000 고충처리 47520 -1316(2001. 9.13) 고충처리47520 -2(2002. 1. 6) 8466.20-9000 반도체웨이퍼가 공장비인플라즈 마식각기내에서 정전력으로웨이 퍼를고정시키는 물품으로알루미 늄바탕재질에세 라믹(또는 폴리 아미드 등)으로 도포되어 있고 뒷면에는 쿨링장 치가 부착되어 있음 2003년제1회품목 분류실무위원회결 정[WCO HSC 30 차품목분류결정 (Annex H/13 to Doc. NCO0655E2) 을국내수용] 결정근거 : 관세 율표의해석에관 한 통칙1(제16부 주2나) 및통칙6 (시행일) 본고시는2003년3월7일부터시행하되, 관세법제87조제3항에따라변경 일로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여</div></details></td><td></td><td>연번 12 (38쪽)</td><td><details><summary>12. Electro Static Chuck…</summary><div style="white-space:normal; min-width:420px;">12. Electro Static Chuck 품목분류변경고시 기존고시번호제2003-6호(2003. 3. 7 ) 관세법제87조제1항및제2항의규정에의거품목분류를변경한물품에대하여 다음과같이고시합니다. 변경전 HS품목번호 변경후 HS품목번호 물 품 설 명 변 경 사 유 8505.90-0000 평가분류47281 -84(2001. 1.20) 평가분류47281 -737(2001. 8. 6) 평가분류47281 -751(2001.8.7) 평가분류 47281 -748(2001. 8. 7) 8466.93-1000 고충처리 47520 -1316(2001. 9.13) 고충처리47520 -2(2002. 1. 6) 8466.20-9000 반도체웨이퍼가 공장비인플라즈 마식각기내에서 정전력으로웨이 퍼를고정시키는 물품으로알루미 늄바탕재질에세 라믹(또는 폴리 아미드 등)으로 도포되어 있고 뒷면에는 쿨링장 치가 부착되어 있음 2003년제1회품목 분류실무위원회결 정[WCO HSC 30 차품목분류결정 (Annex H/13 to Doc. NCO0655E2) 을국내수용] 결정근거 : 관세 율표의해석에관 한 통칙1(제16부 주2나) 및통칙6 (시행일) 본고시는2003년3월7일부터시행하되, 관세법제87조제3항에따라변경 일로부터30일이경과하기전에우리나라에수출하기위하여선적된물품에대하여 변경전의품목분류를적용하는것이수입신고인에게유리한때에는변경전의품목 분류를적용할수있다.</div></details></td><td>SRC_CLASS_NOTICE</td><td><details><summary>https://www.law.go.kr/LS…</summary><div style="white-space:normal; min-width:420px;">https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593</div></details></td><td></td></tr>
</tbody>
</table>
</div>

[전체 5행 CSV](실행결과/simple_project/2b_DECISION행.csv) (GitHub에서 열면 스크롤되는 표로 보인다)

- `CHUNK` 행: 사례(`CLASSIFICATION_DECISION`)와 해석 규정(`CLASSIFICATION_RULE`)이 12행씩이다. 질문 벡터로 저장 청크 20261211_000001:1의 임베딩을 썼기 때문에 그 청크가 유사도 1.0, 1위로 나온다. 키워드 순위를 준 두 청크(:1, :3)만 `KEYWORD_RANK`가 있다.
- `DECISION` 행: `PICK_ORDER` 1은 질문 연번 563의 결정이고, 2~5는 상위 사례 청크 1~4위(:1, :3, :6, :12)가 속한 결정(연번 1, 3, 6, 12)이다. 5건 상한에 걸려 5위 이하 청크의 결정은 읽지 않았다.
- `ITEMS_JSON`은 조회 도구가 CLOB을 `oracle.sql.CLOB@...`로 표시하거나 빈칸으로 내보낸 것이라 실제 번호 항목 값이 아니다. 값을 보려면 조회 도구에서 CLOB 표시를 켜거나 `DBMS_LOB.SUBSTR(ITEMS_JSON, 4000, 1)`처럼 감싸 확인한다(Python에서는 CLOB으로 읽힌다).

**다음 단계로 넘기는 값.** `TradeSearchService.search_bundle`이 순위 행을 `chunk_hits`로 코퍼스의 청크 행(`by_id`)과 합쳐 `ChunkHit` 목록을 만들고, 결정 행은 `repository.decision_cases`가 `CASE:<연번>` 근거 문서로 조립한다(고시 원문 앞 `CASE_TEXT_LIMIT = 3000`자, 변경 전·후 번호 줄, 원문 품명 번호와 결정 번호의 짝, 고른 순서 유지). 해석 규정 청크는 `rule_documents`가 `RULE:` 근거로 만든다. 근거 문서는 `evidence`가 되어 `answer_agent`의 재료가 되고, 결정의 `DECIDED` HS6는 `data_agent`의 HS 후보 풀로 간다([5.4절](#54-hs-후보-풀과-관세율-대상)).

#### 3.2.3 `select_rates`: 관세율

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-2(조건부, 직접 관세율 질문의 품명 확인), R-8(조건부, `data_agent`). R-9 재검색 뒤 `data_agent`가 다시 실행되면 같은 인자일 때 `_last_rates`를 재사용 |
| 실행 시점·조건 | `plan.tariff`이고 수입국과 HS 대상(질문의 HS 번호 또는 선택된 후보, 최대 4개)이 있으며 정책 제한이 없는 영역이 있을 때. 묶음 A가 읽은 원천(없는 영역은 3.3.4로 보충)을 정책이 거른 허용 원천이 없으면 실행하지 않는다. 캐시: 요청 안의 `_last_rates`(같은 정책 서명·영역·HS·기준일이면 재사용) |
| 호출 클래스·메서드 | R-8: `data_agent` → `TradeWorkflowService.data_work` → `TradeSearchService.tariffs` → `read_rates` → `TradeRepository.rates_for(…, artifacts)` → `select("select_rates")` (원천 목록은 R-1이 읽은 값을 `artifacts_for`로 넘김). R-2: `TradePlannerService.direct_analysis` → `TradeSearchService.is_official_name` → `read_rates` → 같은 경로 |
| 조회 목적 | 요청한 수입 관세 영역과 HS 6자리의 **세율 행 전체**를 한 번에 읽는다(관세 영역 목록 × HS6 목록). 세율 한 줄에 구성 요소(종가·종량 등)가 붙어 여러 행이 된다. 순위·추정 없이 `WHERE` 조건으로만 거른다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 수입 관세 영역 코드 | `json.dumps(list(territories))` (제한되지 않은 요청 영역) | `["KOR"]` |
| `:HS6_JSON` | HS 6자리 | `json.dumps(list(dict.fromkeys(hs6_codes)))` | `["330499"]`(HSK 10자리도 앞 6자리만 바인드) |
| `:ARTIFACT_IDS_JSON` | 정책이 기준일에 허용한 관세율 원천 파일 | 묶음 A의 `TARIFF_ARTIFACT` 원천(없는 영역은 3.3.4로 보충) → `policy.tariff_sources(원천, 기준일)[0]` | `["20261211_000005"]` |
| `:NAME_IDS_JSON` | 허용된 HS 품명 원천 파일(세율 정책과 별개) | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:AS_OF_DATE` | 평가 기준일 | `reference.evaluated_date` (질문의 날짜, 없으면 조회 당일) | `YYYYMMDD` |
| `:CONFIRMED_ONLY` | 시작일이 확인된 세율만 쓸지 | `int(date_value < today_text())` | `0` 또는 `1`(기준일이 과거이면 1) |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_rates -->
```sql
-- ============================================================================
-- 조회명 : select_rates (관세율 + 구성 요소)
-- 목적   : 수입 관세 영역 × HS 6자리의 세율 행을 기준일·정책·협정 조건으로 걸러 읽는다
-- 입력   : :TERRITORIES_JSON, :HS6_JSON, :ARTIFACT_IDS_JSON, :NAME_IDS_JSON (모두 JSON 배열),
--          :AS_OF_DATE (기준일 YYYYMMDD), :CONFIRMED_ONLY (0/1)
-- 반환   : 세율 한 줄 × 구성 요소 단위의 행 (세번, 세율 구분, 협정, 세율 표현, 유효기간, 출처 등)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_rates)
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

처리 순서: (1) 세율 행(`E`)을 수입 관세 영역·원천 파일·출처와 `JOIN`한다. (2) 품명·세율 구분 이름·용도 이름·구성 요소를 `LEFT JOIN`한다(없어도 세율 행은 나온다). (3) `WHERE`로 영역·HS6·허용 원천·유효기간·협정 조건을 적용한다. (4) 세번·협정·세율 구분·세율 행·구성 요소 순으로 정렬한다.

**복사 실행용 쿼리.** 아래 펼침 문장은 HS 330499, 한국, 기준일 `20261218`, `CONFIRMED_ONLY = 1`(과거 기준일이라 시작일이 확인된 세율만), 허용 원천 `["20261211_000005"]`, 품명 원천 4개를 넣은 문장으로, [실측 12-19]와 같은 바인드이며 2026-12-20 사용자가 실행해 아래 결과를 얻었다. 파일 [08_tariff_select_rates.sql](실행쿼리/simple_project/08_tariff_select_rates.sql)은 같은 문장을 재현 실행 당일 기준일(`20261220`, `CONFIRMED_ONLY = 0`)로 기록한 것이다.

<details><summary>복사 실행용 쿼리 펼치기</summary>

```sql
-- ============================================================================
-- 조회명 : select_rates (복사 실행용)
-- 값     : :TERRITORIES_JSON = '["KOR"]', :HS6_JSON = '["330499"]', :ARTIFACT_IDS_JSON = '["20261211_000005"]'
--          :NAME_IDS_JSON = '["20261211_000001", "20261211_000002", "20261211_000008", "20261211_000011"]'
--          :AS_OF_DATE = '20261218', :CONFIRMED_ONLY = 1
--          근거: [실측 12-19] 실제 바인드 값 (결과 124행)
--          ARTIFACT_IDS_JSON 은 묶음 A(select_plan_bundle)의 원천 행을 Python 정책이 거른 값에 해당한다
-- 구분   : 복사 실행용. [실행 12-20] 사용자가 읽기 전용으로 실행 (결과는 아래 '실제 실행 결과')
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
                         FROM   JSON_TABLE('["20261211_000001", "20261211_000002", "20261211_000008", "20261211_000011"]', '$[*]'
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
           FROM   JSON_TABLE('["KOR"]', '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  E.HS6_CD IN (                                                            -- 요청한 HS 6자리
           SELECT Y.CODE
           FROM   JSON_TABLE('["330499"]', '$[*]'
                             COLUMNS (CODE VARCHAR2(6) PATH '$')) Y
       )
  AND  E.SOURCE_ARTIFACT_ID IN (                                                -- 정책이 기준일에 허용한 관세율 원천만
           SELECT Z.ID
           FROM   JSON_TABLE('["20261211_000005"]', '$[*]'
                             COLUMNS (ID VARCHAR2(20) PATH '$')) Z
       )
  AND  (1 = 0 OR E.VALID_START_DATE IS NOT NULL)                                -- 과거 기준일이면 시작일 확인된 세율만
  AND  (E.VALID_START_DATE IS NULL OR E.VALID_START_DATE <= '20261218')         -- 시작일 불명이거나 기준일 이전 시작
  AND  (E.VALID_END_DATE IS NULL OR E.VALID_END_DATE = '99991231'               -- 종료일 없음·미확정(99991231)
        OR E.VALID_END_DATE >= '20261218')                                      -- 또는 기준일 이후 종료
  AND  (E.AGREEMENT_LABEL IS NULL OR E.ORIGIN_COUNTRY_CD = 'KOR'                -- 협정 세율은 원산지가 한국이거나
        OR E.ORIGIN_COUNTRY_CD IS NULL)                                         -- 원산지 구분이 없는 행만
ORDER BY E.NATIONAL_CD_RAW, E.AGREEMENT_LABEL NULLS FIRST,                      -- 세번, 협정(없는 행 먼저),
         E.RATE_KIND_CD, E.TARIFF_ENTRY_ID, C.COMPONENT_NO                      -- 세율 구분, 세율 행, 구성 요소 순
```

</details>

**반환 구조.** 세율 행 × 구성 요소 단위의 행이다.

| 컬럼 | 한글 설명 |
|---|---|
| `TERRITORY_CODE`, `HS6_CODE` | 관세 영역 코드, HS 6자리 |
| `TARIFF_ENTRY_ID` | 세율 행 ID |
| `NATIONAL_CODE_RAW` | 국가 세번 원문(예: `3304991000`) |
| `NAME_KO`, `NAME_EN` | 품명(품명 원천이 허용될 때만) |
| `RATE_KIND_CODE`, `RATE_KIND_NAME` | 세율 구분 부호와 공식 명칭(예: `A` 기본세율, `C` WTO협정세율) |
| `AGREEMENT_LABEL` | 협정 명칭 |
| `ORIGIN_COUNTRY_CODE`, `ORIGIN_CONDITION` | 원산지 국가, 원산지 조건 |
| `USAGE_CODE`, `USAGE_NAME` | 용도 부호와 이름 |
| `RATE_FORM_CODE`, `COMBINE_RULE_CODE` | 세율 형태, 구성 요소 결합 규칙(`SUM`, `HIGHER_OF`, `LOWER_OF` 등) |
| `RATE_EXPRESSION` | 세율 표현 원문 |
| `VALID_START_DATE`, `VALID_END_DATE` | 세율 유효 시작일·종료일 |
| `SOURCE_AS_OF` | 원천 자료 기준일(법적 시행일이 아님) |
| `VALIDITY_STATUS` | `CONFIRMED` 또는 `START_UNKNOWN` |
| `BASIS_RAW`, `NOTE_TEXT` | 근거 원문, 비고 |
| `SOURCE_KEY`, `SOURCE_ARTIFACT_ID`, `FILE_NAME`, `SHEET_NO`, `ROW_NO` | 출처 키, 원천 파일 ID·파일명·시트·행 번호 |
| `COMPONENT_NO`, `COMPONENT_KIND` | 구성 요소 번호·종류(`AD_VALOREM` 종가 등) |
| `RATE_PERCENT`, `UNIT_AMOUNT`, `CURRENCY_CODE`, `QUANTITY_UNIT` | 종가 세율(%), 종량 단위 금액·통화·수량 단위 |
| `CONDITION_TEXT` | 구성 요소 조건 문구 |

**실제 실행 결과.** **[실행 12-20]** 2026-12-20 사용자가 위 복사 실행용 쿼리를 읽기 전용으로 실행한 결과다. **124행**(세번 3304991000 29행, 3304992000 31행, 3304993000 32행, 3304999000 32행). [실측 12-19]의 같은 조건 결과(124행, 같은 세번별 분포, 약 1.3초)와 같다. 같은 시각 Neo4j도 124행으로 행 수·세번별 분포가 같았다.

<div style="overflow:auto; max-height:420px; border:1px solid #d0d7de;">
<table style="border-collapse:collapse; font-size:12px; white-space:nowrap;">
<thead><tr><th style="position:sticky; top:0; background:#f6f8fa;">#</th><th style="position:sticky; top:0; background:#f6f8fa;">TERRITORY_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">HS6_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">TARIFF_ENTRY_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">NATIONAL_CODE_RAW</th><th style="position:sticky; top:0; background:#f6f8fa;">NAME_KO</th><th style="position:sticky; top:0; background:#f6f8fa;">NAME_EN</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_KIND_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_KIND_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">AGREEMENT_LABEL</th><th style="position:sticky; top:0; background:#f6f8fa;">ORIGIN_COUNTRY_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">ORIGIN_CONDITION</th><th style="position:sticky; top:0; background:#f6f8fa;">USAGE_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">USAGE_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_FORM_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">COMBINE_RULE_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_EXPRESSION</th><th style="position:sticky; top:0; background:#f6f8fa;">VALID_START_DATE</th><th style="position:sticky; top:0; background:#f6f8fa;">VALID_END_DATE</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_AS_OF</th><th style="position:sticky; top:0; background:#f6f8fa;">VALIDITY_STATUS</th><th style="position:sticky; top:0; background:#f6f8fa;">BASIS_RAW</th><th style="position:sticky; top:0; background:#f6f8fa;">NOTE_TEXT</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_KEY</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_ARTIFACT_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">FILE_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">SHEET_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">ROW_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">COMPONENT_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">COMPONENT_KIND</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_PERCENT</th><th style="position:sticky; top:0; background:#f6f8fa;">UNIT_AMOUNT</th><th style="position:sticky; top:0; background:#f6f8fa;">CURRENCY_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">QUANTITY_UNIT</th><th style="position:sticky; top:0; background:#f6f8fa;">CONDITION_TEXT</th></tr><tr><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;"></th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">관세 영역 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">HS 6자리 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">관세율 항목 식별자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 관세 세번 표기</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">대표 한글 품목분류명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">대표 영문 품목분류명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 세율 구분 값</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 구분명(공통코드명)</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 협정 표기</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">확인된 단일 원산지 국가</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원산지 적용 조건</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">검증된 용도세율 부호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">용도명(공통코드명)</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 표현 형식</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 결합 방식 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 표현</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유효 시작일자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유효 종료일자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 기준일</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유효 상태(시작일 확인 여부)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 기준 시점 원문</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 비고</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">제공 채널 키</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 파일 ID</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원본 파일명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 시트 번호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 행 번호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 항목 내 구성 순번</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 구성 요소 유형</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">종가 세율(%)</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">단위당 세액</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세액 통화 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세액 적용 수량 단위</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">적용 조건 원문</th></tr></thead>
<tbody>
<tr valign="top"><td>1</td><td>KOR</td><td>330499</td><td>20261211_298237</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>A</td><td>기본세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 8</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>3909</td><td>1</td><td>AD_VALOREM</td><td>8</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>2</td><td>KOR</td><td>330499</td><td>20261211_308790</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>C</td><td>WTO협정세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 6.5</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>14462</td><td>1</td><td>AD_VALOREM</td><td>6.5</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>3</td><td>KOR</td><td>330499</td><td>20261211_324500</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FAS1</td><td>한ㆍ아세안 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>30172</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>4</td><td>KOR</td><td>330499</td><td>20261211_336070</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FAU1</td><td>한ㆍ호주 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>41742</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>5</td><td>KOR</td><td>330499</td><td>20261211_347444</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCA1</td><td>한ㆍ캐나다 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>53116</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>6</td><td>KOR</td><td>330499</td><td>20261211_358292</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCECR1</td><td>한ㆍ중미 FTA협정세율_코스타리카(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>63964</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>7</td><td>KOR</td><td>330499</td><td>20261211_369118</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCEHN1</td><td>한ㆍ중미 FTA협정세율_온두라스(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>74790</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>8</td><td>KOR</td><td>330499</td><td>20261211_379989</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCENI1</td><td>한ㆍ중미 FTA협정세율_니카라과(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>85661</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>9</td><td>KOR</td><td>330499</td><td>20261211_390835</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCEPA1</td><td>한ㆍ중미 FTA협정세율_파나마(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>96507</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>10</td><td>KOR</td><td>330499</td><td>20261211_401666</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCESV1</td><td>한ㆍ중미 FTA협정세율_엘살바도르(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>107338</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
</tbody>
</table>
</div>

<details><summary>나머지 114행 펼치기 (11~124행)</summary>

<div style="overflow:auto; max-height:420px; border:1px solid #d0d7de;">
<table style="border-collapse:collapse; font-size:12px; white-space:nowrap;">
<thead><tr><th style="position:sticky; top:0; background:#f6f8fa;">#</th><th style="position:sticky; top:0; background:#f6f8fa;">TERRITORY_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">HS6_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">TARIFF_ENTRY_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">NATIONAL_CODE_RAW</th><th style="position:sticky; top:0; background:#f6f8fa;">NAME_KO</th><th style="position:sticky; top:0; background:#f6f8fa;">NAME_EN</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_KIND_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_KIND_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">AGREEMENT_LABEL</th><th style="position:sticky; top:0; background:#f6f8fa;">ORIGIN_COUNTRY_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">ORIGIN_CONDITION</th><th style="position:sticky; top:0; background:#f6f8fa;">USAGE_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">USAGE_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_FORM_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">COMBINE_RULE_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_EXPRESSION</th><th style="position:sticky; top:0; background:#f6f8fa;">VALID_START_DATE</th><th style="position:sticky; top:0; background:#f6f8fa;">VALID_END_DATE</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_AS_OF</th><th style="position:sticky; top:0; background:#f6f8fa;">VALIDITY_STATUS</th><th style="position:sticky; top:0; background:#f6f8fa;">BASIS_RAW</th><th style="position:sticky; top:0; background:#f6f8fa;">NOTE_TEXT</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_KEY</th><th style="position:sticky; top:0; background:#f6f8fa;">SOURCE_ARTIFACT_ID</th><th style="position:sticky; top:0; background:#f6f8fa;">FILE_NAME</th><th style="position:sticky; top:0; background:#f6f8fa;">SHEET_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">ROW_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">COMPONENT_NO</th><th style="position:sticky; top:0; background:#f6f8fa;">COMPONENT_KIND</th><th style="position:sticky; top:0; background:#f6f8fa;">RATE_PERCENT</th><th style="position:sticky; top:0; background:#f6f8fa;">UNIT_AMOUNT</th><th style="position:sticky; top:0; background:#f6f8fa;">CURRENCY_CODE</th><th style="position:sticky; top:0; background:#f6f8fa;">QUANTITY_UNIT</th><th style="position:sticky; top:0; background:#f6f8fa;">CONDITION_TEXT</th></tr><tr><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;"></th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">관세 영역 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">HS 6자리 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">관세율 항목 식별자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 관세 세번 표기</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">대표 한글 품목분류명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">대표 영문 품목분류명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 세율 구분 값</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 구분명(공통코드명)</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 협정 표기</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">확인된 단일 원산지 국가</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원산지 적용 조건</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">검증된 용도세율 부호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">용도명(공통코드명)</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 표현 형식</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 결합 방식 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 표현</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유효 시작일자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유효 종료일자</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 기준일</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">유효 상태(시작일 확인 여부)†</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 기준 시점 원문</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 비고</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">제공 채널 키</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 파일 ID</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원본 파일명</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 시트 번호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">원천 행 번호</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 항목 내 구성 순번</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세율 구성 요소 유형</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">종가 세율(%)</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">단위당 세액</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세액 통화 코드</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">세액 적용 수량 단위</th><th style="position:sticky; top:24px; background:#f6f8fa; font-weight:normal;">적용 조건 원문</th></tr></thead>
<tbody>
<tr valign="top"><td>11</td><td>KOR</td><td>330499</td><td>20261211_412534</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCL1</td><td>한ㆍ칠레FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>118206</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>12</td><td>KOR</td><td>330499</td><td>20261211_423852</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCN1</td><td>한ㆍ중국 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>129524</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>13</td><td>KOR</td><td>330499</td><td>20261211_435386</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FCO1</td><td>한ㆍ콜롬비아FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>141058</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>14</td><td>KOR</td><td>330499</td><td>20261211_445415</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FEF1</td><td>한ㆍEFTA FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>151087</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>15</td><td>KOR</td><td>330499</td><td>20261211_479988</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FID1</td><td>한ㆍ인도네시아 CEPA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>185660</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>16</td><td>KOR</td><td>330499</td><td>20261211_491255</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FIL1</td><td>한ㆍ이스라엘 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>196927</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>17</td><td>KOR</td><td>330499</td><td>20261211_501655</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FIN1</td><td>한ㆍ인도 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>207327</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>18</td><td>KOR</td><td>330499</td><td>20261211_512956</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FKH1</td><td>한ㆍ캄보디아 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>218628</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>19</td><td>KOR</td><td>330499</td><td>20261211_524354</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FNZ1</td><td>한ㆍ뉴질랜드 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>230026</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>20</td><td>KOR</td><td>330499</td><td>20261211_535727</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FPE1</td><td>한ㆍ페루 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>241399</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>21</td><td>KOR</td><td>330499</td><td>20261211_547063</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FPH1</td><td>한ㆍ필리핀 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>252735</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>22</td><td>KOR</td><td>330499</td><td>20261211_558077</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FRCAS1</td><td>RCEP협정세율_아세안(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 3.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>263749</td><td>1</td><td>AD_VALOREM</td><td>3.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>23</td><td>KOR</td><td>330499</td><td>20261211_569275</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FRCAU1</td><td>RCEP협정세율_호주(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 3.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>274947</td><td>1</td><td>AD_VALOREM</td><td>3.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>24</td><td>KOR</td><td>330499</td><td>20261211_600188</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FRCNZ1</td><td>RCEP협정세율_뉴질랜드(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 3.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>305860</td><td>1</td><td>AD_VALOREM</td><td>3.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>25</td><td>KOR</td><td>330499</td><td>20261211_621885</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FTR1</td><td>한ㆍ터키 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>327557</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>26</td><td>KOR</td><td>330499</td><td>20261211_633315</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FUS1</td><td>한ㆍ미 FTA 협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>338987</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>27</td><td>KOR</td><td>330499</td><td>20261211_644746</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>FVN1</td><td>한ㆍ베트남 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>350418</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>28</td><td>KOR</td><td>330499</td><td>20261211_655300</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>R</td><td>최빈국특혜관세</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>360972</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>29</td><td>KOR</td><td>330499</td><td>20261211_666615</td><td>3304991000</td><td>기초화장용 제품류</td><td>Skin care cosmetics</td><td>U</td><td>북한산</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>372287</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>30</td><td>KOR</td><td>330499</td><td>20261211_298238</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>A</td><td>기본세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 8</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>3910</td><td>1</td><td>AD_VALOREM</td><td>8</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>31</td><td>KOR</td><td>330499</td><td>20261211_308791</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>C</td><td>WTO협정세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 6.5</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>14463</td><td>1</td><td>AD_VALOREM</td><td>6.5</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>32</td><td>KOR</td><td>330499</td><td>20261211_324501</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FAS1</td><td>한ㆍ아세안 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>30173</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>33</td><td>KOR</td><td>330499</td><td>20261211_336071</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FAU1</td><td>한ㆍ호주 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>41743</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>34</td><td>KOR</td><td>330499</td><td>20261211_347445</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCA1</td><td>한ㆍ캐나다 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>53117</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>35</td><td>KOR</td><td>330499</td><td>20261211_358293</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCECR1</td><td>한ㆍ중미 FTA협정세율_코스타리카(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>63965</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>36</td><td>KOR</td><td>330499</td><td>20261211_369119</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCEHN1</td><td>한ㆍ중미 FTA협정세율_온두라스(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>74791</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>37</td><td>KOR</td><td>330499</td><td>20261211_379990</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCENI1</td><td>한ㆍ중미 FTA협정세율_니카라과(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>85662</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>38</td><td>KOR</td><td>330499</td><td>20261211_390836</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCEPA1</td><td>한ㆍ중미 FTA협정세율_파나마(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>96508</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>39</td><td>KOR</td><td>330499</td><td>20261211_401667</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCESV1</td><td>한ㆍ중미 FTA협정세율_엘살바도르(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>107339</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>40</td><td>KOR</td><td>330499</td><td>20261211_412535</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCL1</td><td>한ㆍ칠레FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>118207</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>41</td><td>KOR</td><td>330499</td><td>20261211_423853</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCN1</td><td>한ㆍ중국 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>129525</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>42</td><td>KOR</td><td>330499</td><td>20261211_435387</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FCO1</td><td>한ㆍ콜롬비아FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>141059</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>43</td><td>KOR</td><td>330499</td><td>20261211_445416</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FEF1</td><td>한ㆍEFTA FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>151088</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>44</td><td>KOR</td><td>330499</td><td>20261211_479989</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FID1</td><td>한ㆍ인도네시아 CEPA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>185661</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>45</td><td>KOR</td><td>330499</td><td>20261211_491256</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FIL1</td><td>한ㆍ이스라엘 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>196928</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>46</td><td>KOR</td><td>330499</td><td>20261211_501656</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FIN1</td><td>한ㆍ인도 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>207328</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>47</td><td>KOR</td><td>330499</td><td>20261211_512957</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FKH1</td><td>한ㆍ캄보디아 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>218629</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>48</td><td>KOR</td><td>330499</td><td>20261211_524355</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FNZ1</td><td>한ㆍ뉴질랜드 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>230027</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>49</td><td>KOR</td><td>330499</td><td>20261211_535728</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FPE1</td><td>한ㆍ페루 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>241400</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>50</td><td>KOR</td><td>330499</td><td>20261211_547064</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FPH1</td><td>한ㆍ필리핀 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>252736</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>51</td><td>KOR</td><td>330499</td><td>20261211_558078</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FRCAS1</td><td>RCEP협정세율_아세안(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>263750</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>52</td><td>KOR</td><td>330499</td><td>20261211_569276</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FRCAU1</td><td>RCEP협정세율_호주(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>274948</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>53</td><td>KOR</td><td>330499</td><td>20261211_580002</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FRCCN1</td><td>RCEP협정세율_중국(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>285674</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>54</td><td>KOR</td><td>330499</td><td>20261211_589697</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FRCJP1</td><td>RCEP협정세율_일본(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>295369</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>55</td><td>KOR</td><td>330499</td><td>20261211_600189</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FRCNZ1</td><td>RCEP협정세율_뉴질랜드(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>305861</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>56</td><td>KOR</td><td>330499</td><td>20261211_621886</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FTR1</td><td>한ㆍ터키 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>327558</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>57</td><td>KOR</td><td>330499</td><td>20261211_633316</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FUS1</td><td>한ㆍ미 FTA 협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>338988</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>58</td><td>KOR</td><td>330499</td><td>20261211_644747</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>FVN1</td><td>한ㆍ베트남 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>350419</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>59</td><td>KOR</td><td>330499</td><td>20261211_655301</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>R</td><td>최빈국특혜관세</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>360973</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>60</td><td>KOR</td><td>330499</td><td>20261211_666616</td><td>3304992000</td><td>메이크업용 제품류</td><td>Make-up cosmetics</td><td>U</td><td>북한산</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>372288</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>61</td><td>KOR</td><td>330499</td><td>20261211_298239</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>A</td><td>기본세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 8</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>3911</td><td>1</td><td>AD_VALOREM</td><td>8</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>62</td><td>KOR</td><td>330499</td><td>20261211_308792</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>C</td><td>WTO협정세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 6.5</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>14464</td><td>1</td><td>AD_VALOREM</td><td>6.5</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>63</td><td>KOR</td><td>330499</td><td>20261211_324502</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FAS1</td><td>한ㆍ아세안 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>30174</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>64</td><td>KOR</td><td>330499</td><td>20261211_336072</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FAU1</td><td>한ㆍ호주 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>41744</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>65</td><td>KOR</td><td>330499</td><td>20261211_347446</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCA1</td><td>한ㆍ캐나다 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>53118</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>66</td><td>KOR</td><td>330499</td><td>20261211_358294</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCECR1</td><td>한ㆍ중미 FTA협정세율_코스타리카(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>63966</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>67</td><td>KOR</td><td>330499</td><td>20261211_369120</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCEHN1</td><td>한ㆍ중미 FTA협정세율_온두라스(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>74792</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>68</td><td>KOR</td><td>330499</td><td>20261211_379991</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCENI1</td><td>한ㆍ중미 FTA협정세율_니카라과(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>85663</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>69</td><td>KOR</td><td>330499</td><td>20261211_390837</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCEPA1</td><td>한ㆍ중미 FTA협정세율_파나마(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>96509</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>70</td><td>KOR</td><td>330499</td><td>20261211_401668</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCESV1</td><td>한ㆍ중미 FTA협정세율_엘살바도르(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>107340</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>71</td><td>KOR</td><td>330499</td><td>20261211_412536</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCL1</td><td>한ㆍ칠레FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>118208</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>72</td><td>KOR</td><td>330499</td><td>20261211_423854</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCN1</td><td>한ㆍ중국 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>129526</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>73</td><td>KOR</td><td>330499</td><td>20261211_435388</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FCO1</td><td>한ㆍ콜롬비아FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>141060</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>74</td><td>KOR</td><td>330499</td><td>20261211_445417</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FEF1</td><td>한ㆍEFTA FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>151089</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>75</td><td>KOR</td><td>330499</td><td>20261211_479990</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FID1</td><td>한ㆍ인도네시아 CEPA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>185662</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>76</td><td>KOR</td><td>330499</td><td>20261211_491257</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FIL1</td><td>한ㆍ이스라엘 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>196929</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>77</td><td>KOR</td><td>330499</td><td>20261211_501657</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FIN1</td><td>한ㆍ인도 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>207329</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>78</td><td>KOR</td><td>330499</td><td>20261211_512958</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FKH1</td><td>한ㆍ캄보디아 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>218630</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>79</td><td>KOR</td><td>330499</td><td>20261211_524356</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FNZ1</td><td>한ㆍ뉴질랜드 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>230028</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>80</td><td>KOR</td><td>330499</td><td>20261211_535729</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FPE1</td><td>한ㆍ페루 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>241401</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>81</td><td>KOR</td><td>330499</td><td>20261211_547065</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FPH1</td><td>한ㆍ필리핀 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>252737</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>82</td><td>KOR</td><td>330499</td><td>20261211_558079</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FRCAS1</td><td>RCEP협정세율_아세안(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>263751</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>83</td><td>KOR</td><td>330499</td><td>20261211_569277</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FRCAU1</td><td>RCEP협정세율_호주(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>274949</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>84</td><td>KOR</td><td>330499</td><td>20261211_580003</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FRCCN1</td><td>RCEP협정세율_중국(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>285675</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>85</td><td>KOR</td><td>330499</td><td>20261211_589698</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FRCJP1</td><td>RCEP협정세율_일본(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>295370</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>86</td><td>KOR</td><td>330499</td><td>20261211_600190</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FRCNZ1</td><td>RCEP협정세율_뉴질랜드(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>305862</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>87</td><td>KOR</td><td>330499</td><td>20261211_610775</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FSG1</td><td>한ㆍ싱가포르FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>316447</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>88</td><td>KOR</td><td>330499</td><td>20261211_621887</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FTR1</td><td>한ㆍ터키 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>327559</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>89</td><td>KOR</td><td>330499</td><td>20261211_633317</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FUS1</td><td>한ㆍ미 FTA 협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>338989</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>90</td><td>KOR</td><td>330499</td><td>20261211_644748</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>FVN1</td><td>한ㆍ베트남 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>350420</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>91</td><td>KOR</td><td>330499</td><td>20261211_655302</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>R</td><td>최빈국특혜관세</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>360974</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>92</td><td>KOR</td><td>330499</td><td>20261211_666617</td><td>3304993000</td><td>어린이용 제품류</td><td>Baby cosmetics</td><td>U</td><td>북한산</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>372289</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>93</td><td>KOR</td><td>330499</td><td>20261211_298240</td><td>3304999000</td><td>기타</td><td>Other</td><td>A</td><td>기본세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 8</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>3912</td><td>1</td><td>AD_VALOREM</td><td>8</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>94</td><td>KOR</td><td>330499</td><td>20261211_308793</td><td>3304999000</td><td>기타</td><td>Other</td><td>C</td><td>WTO협정세율</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 6.5</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>14465</td><td>1</td><td>AD_VALOREM</td><td>6.5</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>95</td><td>KOR</td><td>330499</td><td>20261211_324503</td><td>3304999000</td><td>기타</td><td>Other</td><td>FAS1</td><td>한ㆍ아세안 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>30175</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>96</td><td>KOR</td><td>330499</td><td>20261211_336073</td><td>3304999000</td><td>기타</td><td>Other</td><td>FAU1</td><td>한ㆍ호주 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>41745</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>97</td><td>KOR</td><td>330499</td><td>20261211_347447</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCA1</td><td>한ㆍ캐나다 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>53119</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>98</td><td>KOR</td><td>330499</td><td>20261211_358295</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCECR1</td><td>한ㆍ중미 FTA협정세율_코스타리카(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>63967</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>99</td><td>KOR</td><td>330499</td><td>20261211_369121</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCEHN1</td><td>한ㆍ중미 FTA협정세율_온두라스(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>74793</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>100</td><td>KOR</td><td>330499</td><td>20261211_379992</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCENI1</td><td>한ㆍ중미 FTA협정세율_니카라과(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>85664</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>101</td><td>KOR</td><td>330499</td><td>20261211_390838</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCEPA1</td><td>한ㆍ중미 FTA협정세율_파나마(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>96510</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>102</td><td>KOR</td><td>330499</td><td>20261211_401669</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCESV1</td><td>한ㆍ중미 FTA협정세율_엘살바도르(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>107341</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>103</td><td>KOR</td><td>330499</td><td>20261211_412537</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCL1</td><td>한ㆍ칠레FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>118209</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>104</td><td>KOR</td><td>330499</td><td>20261211_423855</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCN1</td><td>한ㆍ중국 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>129527</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>105</td><td>KOR</td><td>330499</td><td>20261211_435389</td><td>3304999000</td><td>기타</td><td>Other</td><td>FCO1</td><td>한ㆍ콜롬비아FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>141061</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>106</td><td>KOR</td><td>330499</td><td>20261211_445418</td><td>3304999000</td><td>기타</td><td>Other</td><td>FEF1</td><td>한ㆍEFTA FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>151090</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>107</td><td>KOR</td><td>330499</td><td>20261211_479991</td><td>3304999000</td><td>기타</td><td>Other</td><td>FID1</td><td>한ㆍ인도네시아 CEPA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>185663</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>108</td><td>KOR</td><td>330499</td><td>20261211_491258</td><td>3304999000</td><td>기타</td><td>Other</td><td>FIL1</td><td>한ㆍ이스라엘 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>196930</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>109</td><td>KOR</td><td>330499</td><td>20261211_501658</td><td>3304999000</td><td>기타</td><td>Other</td><td>FIN1</td><td>한ㆍ인도 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>207330</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>110</td><td>KOR</td><td>330499</td><td>20261211_512959</td><td>3304999000</td><td>기타</td><td>Other</td><td>FKH1</td><td>한ㆍ캄보디아 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>218631</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>111</td><td>KOR</td><td>330499</td><td>20261211_524357</td><td>3304999000</td><td>기타</td><td>Other</td><td>FNZ1</td><td>한ㆍ뉴질랜드 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>230029</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>112</td><td>KOR</td><td>330499</td><td>20261211_535730</td><td>3304999000</td><td>기타</td><td>Other</td><td>FPE1</td><td>한ㆍ페루 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>241402</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>113</td><td>KOR</td><td>330499</td><td>20261211_547066</td><td>3304999000</td><td>기타</td><td>Other</td><td>FPH1</td><td>한ㆍ필리핀 FTA(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>252738</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>114</td><td>KOR</td><td>330499</td><td>20261211_558080</td><td>3304999000</td><td>기타</td><td>Other</td><td>FRCAS1</td><td>RCEP협정세율_아세안(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>263752</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>115</td><td>KOR</td><td>330499</td><td>20261211_569278</td><td>3304999000</td><td>기타</td><td>Other</td><td>FRCAU1</td><td>RCEP협정세율_호주(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>274950</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>116</td><td>KOR</td><td>330499</td><td>20261211_580004</td><td>3304999000</td><td>기타</td><td>Other</td><td>FRCCN1</td><td>RCEP협정세율_중국(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>285676</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>117</td><td>KOR</td><td>330499</td><td>20261211_589699</td><td>3304999000</td><td>기타</td><td>Other</td><td>FRCJP1</td><td>RCEP협정세율_일본(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>295371</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>118</td><td>KOR</td><td>330499</td><td>20261211_600191</td><td>3304999000</td><td>기타</td><td>Other</td><td>FRCNZ1</td><td>RCEP협정세율_뉴질랜드(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 4.3</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>305863</td><td>1</td><td>AD_VALOREM</td><td>4.3</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>119</td><td>KOR</td><td>330499</td><td>20261211_610776</td><td>3304999000</td><td>기타</td><td>Other</td><td>FSG1</td><td>한ㆍ싱가포르FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>316448</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>120</td><td>KOR</td><td>330499</td><td>20261211_621888</td><td>3304999000</td><td>기타</td><td>Other</td><td>FTR1</td><td>한ㆍ터키 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>327560</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>121</td><td>KOR</td><td>330499</td><td>20261211_633318</td><td>3304999000</td><td>기타</td><td>Other</td><td>FUS1</td><td>한ㆍ미 FTA 협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>338990</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>122</td><td>KOR</td><td>330499</td><td>20261211_644749</td><td>3304999000</td><td>기타</td><td>Other</td><td>FVN1</td><td>한ㆍ베트남 FTA협정세율(선택1)</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>350421</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>123</td><td>KOR</td><td>330499</td><td>20261211_655303</td><td>3304999000</td><td>기타</td><td>Other</td><td>R</td><td>최빈국특혜관세</td><td></td><td></td><td>적용국가구분 2</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>360975</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
<tr valign="top"><td>124</td><td>KOR</td><td>330499</td><td>20261211_666618</td><td>3304999000</td><td>기타</td><td>Other</td><td>U</td><td>북한산</td><td></td><td></td><td>적용국가구분 1</td><td></td><td></td><td>AD_VALOREM</td><td>SINGLE</td><td>관세율(%) 0</td><td>20260101</td><td>20261231</td><td></td><td>CONFIRMED</td><td>2026-01-01~2026-12-31</td><td></td><td>SRC_KR_TARIFF</td><td>20261211_000005</td><td>kr_tariff_by_item.xlsx</td><td>2</td><td>372290</td><td>1</td><td>AD_VALOREM</td><td>0</td><td></td><td></td><td></td><td></td></tr>
</tbody>
</table>
</div>

</details>

[전체 124행 CSV](실행결과/simple_project/3_관세율.csv) (GitHub에서 열면 스크롤되는 표로 보인다)

- HS 330499 아래 한국 세번 4개의 기본세율·협정세율 등 124행이다. 세율 구성 요소(`TCA_TARIFF_COMPONENT`)가 행마다 붙는다.
- 이 문장은 묶음 전후로 바뀌지 않았다. 바뀐 것은 원천 파일 ID를 묶음 A에서 받는다는 점이다.

**다음 단계로 넘기는 값.** `rates_for`가 행을 `TARIFF_ENTRY_ID`별로 묶어 구성 요소를 `components`에 모으고 `{(영역, HS6): [세율 행]}`을 돌려준다(한국 행의 원천 기준일이 비면 정책에서 보충). `tariff_document`가 `TARIFF:KOR:330499` 형식의 근거 문서를 만들고([5.5절](#55-관세율-근거-문서-구성)), 같은 정책 서명·영역·HS·기준일이면 `_last_rates`로 재사용한다. 답변 본문에는 세율 숫자를 쓰지 않고 화면이 표를 그대로 보여 주며, 이를 `verification_agent`가 검사한다.

#### 3.2.4 `select_usage_policy`: 원천 파일별 사용 판정

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-10(요청 끝, 요청마다 1회). 요청 시작의 정책과 화면 앱 시작 때의 정책(I-4)은 `select_plan_bundle`이 읽는다 |
| 실행 시점·조건 | 요청마다 항상, 응답을 만들기 직전. 결과는 서명 비교에만 쓰고 보관하지 않는다. R-1의 서명이 코퍼스 키와 다르면 요청 중 첫 `corpus` 접근에서 I-5·I-6을 다시 실행하고, R-10의 서명이 R-1과 다르면 결과를 모두 버린다(`POLICY_CHANGED`). `load_policy()`는 (서명, 조회 당일)이 바뀌면 I-2·I-3 캐시도 지운다 |
| 호출 클래스·메서드 | 공통: `TradeRepository.load_policy()` → `select("select_usage_policy")` → `DataUsagePolicy(rows)`. 호출자: R-10 `TradeController.build_result` |
| 조회 목적 | 원천 파일마다 사용 판정 이력과 출처의 **최신 이용 조건**을 읽어, Python `DataUsagePolicy`가 다른 모든 조회의 허용 원천 목록을 만들게 한다. 최신 판정 선택은 SQL이 아니라 Python이 한다 |

**입력 파라미터.** 없음(전체 이력을 읽는다).

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_usage_policy -->
```sql
-- ============================================================================
-- 조회명 : select_usage_policy (원천 파일별 사용 판정 + 최신 이용 조건)
-- 목적   : 사용 판정 이력 전체와 원천 파일, 그 출처의 최신 이용 조건을 읽는다
-- 입력   : 없음
-- 반환   : 원천 파일 ID, 데이터 종류, 판정 순번, 적재 상태, 사용 판정, 배포 키, 기준일, 허용 여부 3종 (32행)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_usage_policy)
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

처리 순서: (1) 사용 판정 이력에 원천 파일을 `JOIN`한다. (2) 출처별 최신 순번의 이용 조건을 `LEFT JOIN`한다. (3) 이력 전체를 돌려주면 Python이 데이터 종류별 최신 판정을 골라 기준일에 허용되는 원천 파일 ID 목록을 만든다.

**복사 실행용 쿼리.** [09_post_select_usage_policy.sql](실행쿼리/simple_project/09_post_select_usage_policy.sql)(요청 끝 재확인). 바인드가 없어 소스 문장과 같다. 묶음 전 화면 앱 시작 때 기록한 같은 문장은 [이전_경로/old_03](실행쿼리/simple_project/이전_경로/old_03_init_select_usage_policy.sql)에 있다.

**반환 구조.** 판정 이력 한 건당 한 행.

| 컬럼 | 한글 설명 |
|---|---|
| `SOURCE_ARTIFACT_ID` | 원천 파일 ID(예: `20261211_000017`) |
| `DATA_KIND_CD` | 데이터 종류(결정 사례, 해석 규정, HS 코드, 관세율 등) |
| `USAGE_NO` | 판정 순번(클수록 최신) |
| `LOAD_STATE_CD` | 적재 상태 |
| `DATA_USAGE_CD` | 사용 판정 |
| `RELEASE_KEY` | 배포 키 |
| `SOURCE_AS_OF` | 원천 기준일(법적 시행일이 아님) |
| `SQL_ALLOWED`, `RAG_ALLOWED`, `EMBEDDING_ALLOWED` | 출처 최신 이용 조건의 SQL·RAG·임베딩 허용 여부 |

**실제 실행 결과.** [실행 12-20] 묶음 A의 `USAGE` 행이 14행이었다(3.2.1). 이 쿼리는 같은 `FROM`·`JOIN`이라 같은 시점이면 같은 행을 돌려준다. [로그 12-17](묶음 전)에는 한 질문에서 요청 시작과 끝 두 번 모두 32행이었다. 판정 이력이 정리되면서 행 수가 달라졌으며, 요청 안에서 두 결과가 같은지가 중요하다.

**다음 단계로 넘기는 값.** `TradeController.build_result`가 `repository.load_policy().signature`를 요청 시작 정책(묶음 A로 만든 `search.policy`)의 서명과 비교한다. 다르면 모은 근거·답변을 비우고 `WITHHELD`(`POLICY_CHANGED`)로 바꾼다. `load_policy`는 서명·날짜가 바뀌었으면 영역·출처 캐시도 지운다. 

### 3.3 조건부 쿼리 (묶음을 쓰지 않는 분기와 보충)

비교 질문과 넓힌 재검색은 묶음 B 대신 아래 세 쿼리를 따로 부른다. `select_tariff_artifacts`는 묶음 A에 없는 관세 영역을 보충할 때만 실행된다.

#### 3.3.1 `select_fused_chunks`: 벡터 검색·RRF·상위 후보 통합 SQL

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-5 (조건부, 검색어마다 1회. **비교 질문·검색어 여럿·넓힌 재검색일 때만**. 일반 질문은 묶음 B(R-4)가 같은 검색을 한다). R-9 넓힌 재검색에서 다시 실행 |
| 실행 시점·조건 | `plan.search`가 참일 때. 검색어(`plan.queries`)마다 임베딩(`text-embedding-3-small`, 1,536차원)을 한 번 만들고, 같은 검색어의 Kiwi+BM25 순위(사례·규정 각 최대 20)를 먼저 계산한 뒤 이 SQL을 1회 실행한다. 캐시 없음 |
| 호출 클래스·메서드 | `retrieval_agent` → `TradeWorkflowService.retrieval_work` → `TradeSearchService.find_evidence` → `search_fused(query, vector, top)` → `TradeRepository.fused_chunks` → `select("select_fused_chunks")` |
| 조회 목적 | 결정 사례와 해석 규정 두 종류의 **벡터 순위**와 Python이 전달한 **키워드(BM25) 순위**를 RRF로 합치고, 종류별 상위 후보를 **한 번의 호출**로 고른다. 순위·점수를 결과 열로 남겨 중간 검색 결과를 추적할 수 있다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:QUERY_VECTOR` | 질문(검색어) 임베딩 | `array("f", embed(query))` | 1,536차원 실수 벡터 |
| `:CASE_KEYWORD_JSON` | 결정 사례 BM25 순위. **배열 순서가 순위**(1부터) | `json.dumps(corpus.search_chunks(query, CASE_KIND, SEARCH_TOP_K))` | 청크 ID(`문서ID:청크번호`) JSON 문자열 배열, 최대 20 |
| `:RULE_KEYWORD_JSON` | 해석 규정 BM25 순위 | `json.dumps(corpus.search_chunks(query, RULE_KIND, SEARCH_TOP_K))` | 위와 같음 |
| `:CASE_ARTIFACT_IDS_JSON` | 결정 사례 허용 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH))` | JSON 문자열 배열 |
| `:RULE_ARTIFACT_IDS_JSON` | 해석 규정 허용 원천 파일 ID | `id_list(policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH))` | JSON 문자열 배열 |
| `:SEARCH_COUNT` | 종류별 벡터 상위 개수 | `SEARCH_TOP_K` | 20 |
| `:RRF_C` | RRF 상수 | `RRF_C` | 60 |
| `:FUSED_COUNT` | 종류별 최종 후보 개수 | `FUSED_TOP_K`, 넓힌 재검색은 `FUSED_TOP_K * 2` | 12 또는 24 |

**파라미터 SQL 원문**

<!-- query-verbatim: sql simple_project select_fused_chunks -->
```sql
-- name: select_fused_chunks
-- 통합 검색: 키워드(BM25 순위, Python 전달) + 벡터(코사인) 순위를 RRF 로 합쳐 종류별 상위 후보를 한 번에 낸다.
-- 단계: KEYWORD_SEARCH -> VECTOR_SEARCH -> RRF_RANKING -> TOP_CANDIDATES. 결정 사례와 해석 규정을 한 문장으로 처리한다.
-- RRF 점수 = 1 / (:RRF_C + 순위) 의 합 (BINARY_DOUBLE 로 Python 과 같은 배정밀도 계산). 동점은 청크 ID 순서다.
-- 허용 원천은 거리 계산 전에 거른다. 키워드 순위는 Python 이 이미 허용 코퍼스에서 만든 목록이다.
WITH KEYWORD_SEARCH AS (
    -- 사례·규정별 BM25 순위 (바인드 JSON 배열의 순서가 순위, 1부터)
    SELECT 'CLASSIFICATION_DECISION' AS DOCUMENT_KIND, K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE(:CASE_KEYWORD_JSON, '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
    UNION ALL
    SELECT 'CLASSIFICATION_RULE', K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE(:RULE_KEYWORD_JSON, '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
), VECTOR_DISTANCES AS (
    -- 허용된 원천의 청크만 질문 벡터와의 코사인 거리를 계산하고 종류별 순위를 매김
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE,
           ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY DISTANCE, CHUNK_ID) AS VECTOR_RANK
    FROM (
    SELECT D.DOC_KIND AS DOCUMENT_KIND, C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,
           VECTOR_DISTANCE(C.EMBEDDING, :QUERY_VECTOR, COSINE) AS DISTANCE
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D ON D.DOC_ID = C.DOC_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F ON F.DOC_ID = C.DOC_ID AND F.LOC_NO = C.FIRST_LOC_NO
    WHERE C.EMBEDDING IS NOT NULL
      AND ((D.DOC_KIND = 'CLASSIFICATION_DECISION'
            AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:CASE_ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
        OR (D.DOC_KIND = 'CLASSIFICATION_RULE'
            AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:RULE_ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)))
    )
), VECTOR_SEARCH AS (
    -- 종류별 거리 순위 상위 :SEARCH_COUNT 건
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE, VECTOR_RANK
    FROM VECTOR_DISTANCES
    WHERE VECTOR_RANK <= :SEARCH_COUNT
), RRF_RANKING AS (
    -- 두 순위의 합집합에 순위 역수를 더한 RRF 점수와 종류별 최종 순위
    SELECT NVL(V.DOCUMENT_KIND, K.DOCUMENT_KIND) AS DOCUMENT_KIND, NVL(V.CHUNK_ID, K.CHUNK_ID) AS CHUNK_ID,
           V.VECTOR_RANK, K.KEYWORD_RANK, 1 - V.DISTANCE AS SIMILARITY,
           NVL(1d / (:RRF_C + V.VECTOR_RANK), 0d) + NVL(1d / (:RRF_C + K.KEYWORD_RANK), 0d) AS RRF_SCORE
    FROM VECTOR_SEARCH V
    FULL OUTER JOIN KEYWORD_SEARCH K ON K.DOCUMENT_KIND = V.DOCUMENT_KIND AND K.CHUNK_ID = V.CHUNK_ID
), TOP_CANDIDATES AS (
    SELECT R.*, ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY RRF_SCORE DESC, CHUNK_ID) AS FINAL_RANK
    FROM RRF_RANKING R
)
SELECT DOCUMENT_KIND, CHUNK_ID, VECTOR_RANK, KEYWORD_RANK, SIMILARITY, RRF_SCORE, FINAL_RANK
FROM TOP_CANDIDATES
WHERE FINAL_RANK <= :FUSED_COUNT
ORDER BY DOCUMENT_KIND, FINAL_RANK
```

처리 순서: (1) `KEYWORD_SEARCH`: 두 JSON 배열을 `JSON_TABLE ... FOR ORDINALITY`로 펼쳐 순서를 키워드 순위로 쓴다. (2) `VECTOR_DISTANCES`: 종류별 허용 원천의 청크만 질문 벡터와 코사인 거리를 계산하고 종류별로 거리순(동점은 청크 ID순) 순위를 매긴다. (3) `VECTOR_SEARCH`: 종류별 순위 `:SEARCH_COUNT` 이하만 남긴다. (4) `RRF_RANKING`: 벡터 상위와 키워드 순위를 `FULL OUTER JOIN`(종류·청크 ID)으로 합쳐 한쪽에만 있는 청크도 포함하고, 점수 = `NVL(1d/(:RRF_C+벡터순위),0d) + NVL(1d/(:RRF_C+키워드순위),0d)`를 `BINARY_DOUBLE`로 구한다. 유사도는 `1 - 거리`다. (5) `TOP_CANDIDATES`: 종류별로 점수 내림차순(동점은 청크 ID순) `FINAL_RANK`를 매기고 `:FUSED_COUNT` 이하만 반환한다.

**복사 실행용 쿼리.** [조건부/10_retrieval_select_fused_chunks.sql](실행쿼리/simple_project/조건부/10_retrieval_select_fused_chunks.sql). 2026-12-20 읽기 전용 재현 실행에서 기록한 실제 질문 벡터(1,536개 실수)를 그대로 넣어 파일이 길다. 문서에는 싣지 않는다.

**반환 구조.** 청크 한 건당 한 행, 종류별 최대 12행(두 종류 합 최대 24행, 넓힌 재검색은 종류별 최대 24행).

| 컬럼 | 한글 설명 |
|---|---|
| `DOCUMENT_KIND` | 문서 종류(`CLASSIFICATION_DECISION`·`CLASSIFICATION_RULE`) |
| `CHUNK_ID` | 청크 ID(`문서ID:청크번호`) |
| `VECTOR_RANK` | 벡터 순위(벡터 상위 20에 없으면 `NULL`) |
| `KEYWORD_RANK` | 키워드 순위(없으면 `NULL`) |
| `SIMILARITY` | `1 - 코사인 거리`(벡터 상위가 아니면 `NULL`) |
| `RRF_SCORE` | RRF 점수 |
| `FINAL_RANK` | 종류별 최종 순위 |

**실제 실행 결과.** [실측 12-19 통합 후] 44문항 × 종류 2, 고정 프록시 벡터로 1차 통합 전 분리 방식(`search()`)과 비교해 **청크 순서·벡터 순위·키워드 순위·유사도(1e-12)·최종 순위 불일치 0**이었다([전후 비교 2절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#2-동등성-측정)). 묶음 B의 `CHUNK` 행은 이 문장과 같은 계산이며, 2026-12-20 44문항 비교에서 fused 청크 순서가 44/44 일치했다. 이 문장 단독의 행 단위 결과는 문서에 싣지 않는다.

**다음 단계로 넘기는 값.** Python `fused_rows`가 `Decimal`·`NULL`을 정수·실수·`None`으로 바꿔 `{종류: [순위 행]}`을 돌려주고, `search_fused`가 코퍼스의 청크 행과 합쳐 `ChunkHit` 목록을 만든다. 검색어가 여럿이면 `merge_hits`가 검색어별 순위를 다시 RRF로 합친다(비교 대상 전용 검색어는 제외, [5.3절](#53-rrf-결합-소스통합)). 비교 대상 검색 결과는 `matching_hits`가, 결정 사례 청크의 결정 ID는 3.3.3 `select_decisions`가 쓴다.

#### 3.3.2 `select_decision_ids_by_entry`: 질문 연번 → 결정 ID

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-6 (조건부, R-5 경로에서 연번이 있을 때. 묶음 B는 같은 조건을 안에서 처리한다) |
| 실행 시점·조건 | 질문 분석 결과에 연번(`entry_numbers`)이 있을 때만. 없으면 쿼리 없이 빈 목록. 캐시 없음 |
| 호출 클래스·메서드 | `find_evidence` → `TradeSearchService.case_documents` → `TradeRepository.decision_ids_by_entry(policy, analysis.entry_numbers)` → `select("select_decision_ids_by_entry")` |
| 조회 목적 | 질문에 적힌 고시 연번을 결정 ID로 바꾼다. 허용 원천에 결정 본문이 있는 결정만 돌려준다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ENTRIES_JSON` | 질문이 지정한 고시 연번 | `json.dumps(entries)` | JSON 숫자 배열(예: `[563]`) |
| `:ARTIFACT_IDS_JSON` | 허용된 결정 사례 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 문자열 배열 |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_decision_ids_by_entry -->
```sql
-- ============================================================================
-- 조회명 : select_decision_ids_by_entry (고시 연번 → 결정 ID)
-- 목적   : 질문이 지정한 연번의 결정 ID를 구한다 (허용 원천에 본문이 있는 결정만)
-- 입력   : :ENTRIES_JSON (고시 연번 배열), :ARTIFACT_IDS_JSON (허용 원천 ID 배열)
-- 반환   : CLASSIFICATION_DECISION_ID (결정 ID), NOTICE_ENTRY_NO (고시 연번)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_decision_ids_by_entry)
-- ============================================================================
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO          -- 결정 ID, 고시 연번
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 품목분류 결정 사례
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

처리 순서: (1) 연번이 일치하는 결정을 찾는다. (2) 결정 본문 근거 위치의 원천 파일이 허용 목록에 있는 결정만 남긴다(`EXISTS`). (3) 연번 순으로 정렬한다.

**복사 실행용 쿼리.** [조건부/11_entry_select_decision_ids_by_entry.sql](실행쿼리/simple_project/조건부/11_entry_select_decision_ids_by_entry.sql)(`ENTRIES_JSON = '[617]'`, 허용 원천 `["20261211_000017"]`).

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `CLASSIFICATION_DECISION_ID` | 결정 ID |
| `NOTICE_ENTRY_NO` | 고시 연번 |

**실제 실행 결과.** 이 문장 단독의 실행 기록은 없다. 같은 연번 563은 묶음 B 실행 결과([실행 12-20])에서 `PICK_ORDER` 1의 결정으로 나왔다(3.2.2). [로그 12-17] 질문에는 연번이 없어 호출되지 않았다.

**다음 단계로 넘기는 값.** 결정 ID 목록. `case_documents`가 이 ID를 **검색 결과보다 앞에** 두고 대상 확인 결정과 검색 청크의 결정 ID를 뒤에 붙여 중복을 지운 뒤 상한(`MAX_CASES = 5`, 넓힌 재검색 8, 비교 대상 수만큼 추가)까지 3.3.3 `select_decisions`로 넘긴다.

#### 3.3.3 `select_decisions`: 결정 원문과 번호 항목 통합 SQL

| 항목 | 내용 |
|---|---|
| 실행 순서 | R-5(비교 질문의 후보 일괄 확인, 대상마다), R-7(비교·재검색의 근거 결정 조회. 일반 질문의 근거 결정은 묶음 B가 읽는다). R-9에서 다시 실행 |
| 실행 시점·조건 | R-7: 결정 ID가 하나 이상일 때(없으면 쿼리 없이 빈 목록). R-5: 비교 대상이 둘 이상인 질문에서 대상마다, 그 대상의 검색 순위가 가리키는 후보 결정 전체로 1회. 캐시 없음 |
| 호출 클래스·메서드 | R-7: `find_evidence` → `case_documents` → `TradeRepository.decision_documents` → `decision_document_map(policy, ids)` → `select("select_decisions")`. R-5: `find_evidence` → `matching_hits(analysis, target, hits)` → `decision_document_map` → 같은 조회 |
| 조회 목적 | 결정 ID마다 결정 메타데이터(연번, 품명, 고시 번호, 공표일, 상태 등), **결정 원문**(문서 전문에서 위치 범위를 잘라 온 본문), **결정에 딸린 번호 항목(HS 번호)** 을 한 번에 읽는다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:IDS_JSON` | 읽을 결정 ID | R-7: `case_documents`가 연번 결정 → 대상 확인 결정 → 검색 청크 결정 순으로 모아 중복 제거·상한 적용한 목록. R-5: 대상 검색 순위의 결정 ID(중복 제거) | JSON 문자열 배열(예: `["20261211_000376", …]`) |
| `:ARTIFACT_IDS_JSON` | 허용된 결정 사례 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 문자열 배열 |

**파라미터 SQL 원문**

<!-- query-verbatim: sql simple_project select_decisions -->
```sql
-- name: select_decisions
-- 결정 원문(LOCATION_BODY)은 위치 테이블에 본문이 없어 문서 전문(EXTRACTED_BODY)의 위치 범위에서 잘라 온다 (START_OFFSET 은 0 기준).
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO, D.ITEM_NM AS ITEM_NAME,
       D.DCSN_REF_NO AS DECISION_REF_NO, D.PUBLISHED_ON, D.MEETING_LABEL, D.AGENCY_NM AS AGENCY_NAME,
       D.DCSN_STATUS_CD AS DECISION_STATUS_CODE, D.STATUS_CHANGED_ON, D.SUCCESSOR_ENTRY_RAW,
       D.HEADING_RESULT_CD AS HEADING_RESULT_CODE, D.REVIEW_STATE, D.GOODS_DESC AS GOODS_DESCRIPTION,
       D.DCSN_REASON AS DECISION_REASON, L.SOURCE_LOCATOR,
       DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1) AS LOCATION_BODY,
       S.SOURCE_KEY, X.CANONICAL_URL,
       -- 결정에 딸린 추출 번호 항목을 같은 행의 JSON 배열로 묶는다 (별도 항목 조회 없음, 항목 순서 유지)
       (SELECT JSON_ARRAYAGG(JSON_OBJECT('CODE_ROLE_CODE' VALUE I.CD_ROLE_CD, 'HS_CODE_RAW' VALUE I.HS_CD_RAW,
                                         'HS6_CODE' VALUE I.HS6_CD, 'CURRENT_MATCH_CODE' VALUE I.CURRENT_MATCH_CD
                                         NULL ON NULL) ORDER BY I.ITEM_NO RETURNING CLOB)
          FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I
         WHERE I.CLSF_DCSN_ID = D.CLSF_DCSN_ID) AS ITEMS_JSON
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

처리 순서: (1) 요청한 결정 ID로 결정·출처를 읽는다. (2) 결정 본문 근거 위치(`EVD_ROLE = 'DECISION_TEXT'`)와 문서를 이어 원문의 시작·끝 오프셋을 얻는다. (3) 허용 원천 파일의 위치만 남긴다. (4) `DBMS_LOB.SUBSTR`로 문서 전문에서 그 범위(최대 32,000자)를 잘라 `LOCATION_BODY`로 돌려준다. (5) 각 결정 행마다 스칼라 서브쿼리가 그 결정의 항목을 `ITEM_NO` 순서로 `JSON_ARRAYAGG`(`RETURNING CLOB`, `NULL ON NULL`)해 `ITEMS_JSON` 한 열로 돌려준다. 항목이 없으면 `NULL`이다. 정렬 지정은 없고 Python이 요청한 ID 순서로 다시 놓는다.

**복사 실행용 쿼리.** [조건부/12_retrieval_select_decisions.sql](실행쿼리/simple_project/조건부/12_retrieval_select_decisions.sql).

**반환 구조.** 결정 한 건당 한 행. 컬럼은 묶음 B의 `DECISION` 행에서 `PICK_ORDER`를 뺀 것과 같다.

| 컬럼 | 한글 설명 |
|---|---|
| `CLASSIFICATION_DECISION_ID` | 결정 ID |
| `NOTICE_ENTRY_NO` | 고시 연번 |
| `ITEM_NAME` | 품목명 |
| `DECISION_REF_NO` | 결정 고시 번호 |
| `PUBLISHED_ON` | 공표일 |
| `MEETING_LABEL` | 회의 표기 |
| `AGENCY_NAME` | 기관명 |
| `DECISION_STATUS_CODE` | 결정 상태 코드(`ACTIVE` 유효, `REPLACED` 삭제 후 재변경, `DELETED` 삭제) |
| `STATUS_CHANGED_ON` | 상태 변경일 |
| `SUCCESSOR_ENTRY_RAW` | 후속 연번 원문 |
| `HEADING_RESULT_CODE` | 호 결과 코드 |
| `REVIEW_STATE` | 검토 상태 |
| `GOODS_DESCRIPTION` | 물품 설명 |
| `DECISION_REASON` | 결정 이유 |
| `SOURCE_LOCATOR` | 원문 위치 표기 |
| `LOCATION_BODY` | 결정 원문(최대 32,000자) |
| `SOURCE_KEY` | 출처 키 |
| `CANONICAL_URL` | 원문 URL |
| `ITEMS_JSON` | 번호 항목 배열(CLOB JSON). 항목 키: `CODE_ROLE_CODE`(`PREVIOUS` 변경 전·`DECIDED` 결정), `HS_CODE_RAW`(HS 번호 원문), `HS6_CODE`(HS 6자리), `CURRENT_MATCH_CODE`(현행 HSK 대응 결과) |

**실제 실행 결과.** [실측 12-19 통합 후] 44문항의 후보 결정으로 1차 통합 전 방식(원문 조회 + 항목 조회)과 비교해 **결정 상세 불일치 0**이었다. 비교 질문 10건(대상 물품 20개)의 `matching_hits`는 대상당 DB 호출 평균 7.35(최대 12) → **1**, 대상당 시간 중앙값 1,110 → 158 ms, **선택된 결정 20/20 일치**였다. 일괄 조회는 후보를 한꺼번에 읽어 읽은 행이 늘 수 있다(20대상 합계 147 → 236행, 전송량 약 408 → 663 KB)([전후 비교 4절](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md#4-matching_hits-경로-측정-비교-질문)).

**다음 단계로 넘기는 값.** `decision_document_map`이 `ITEMS_JSON`을 풀어 소문자 항목 키로 되돌리고, 결정 ID → `CASE:<연번>` 근거 문서(묶음 B와 같은 `case_document`)를 만든다. 비교 대상 확인 호출에서는 `matching_hits`가 원문에 대상 품명이 있는 결정만 고른다. 결과는 `evidence`가 되어 `answer_agent`의 답변 재료가 되고 `verification_agent`가 인용 ID를 대조한다.

#### 3.3.4 `select_tariff_artifacts`: 관세 영역별 관세율 원천 파일

| 항목 | 내용 |
|---|---|
| 실행 순서 | 보충(조건부). 요청 영역은 계획 단계에서 R-1이 함께 읽으므로, 계획에 없던 영역(예: 재계획으로 늘어난 영역)의 원천이 필요할 때만 실행 |
| 실행 시점·조건 | `TradeSearchService.artifacts_for`가 묶음 A에 없는 영역을 만났을 때 한 번(결과는 요청 안에 보관). 정상 경로의 질문(관세 영역이 계획에 있음)에서는 실행되지 않는다. 묶음 A 이전에는 R-3(제한 확인)과 세율 조회 직전마다 실행되었다 |
| 호출 클래스·메서드 | 공통: `TradeRepository.tariff_artifacts(territories)` → `select("select_tariff_artifacts")`. 호출자: `TradeSearchService.artifacts_for`(보충), `TradeRepository.rates_for`(원천을 넘기지 않은 호출) |
| 조회 목적 | 요청한 관세 영역에 관세율 행이 적재된 원천 파일 ID를 찾는다. 세율 값은 읽지 않는다. 결과를 이용 정책과 맞춰 "자료 없음"과 "정책 제한"을 구분하고, 세율 조회에 쓸 허용 원천을 정한다 |

**입력 파라미터**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 원천을 찾을 관세 영역 코드 | `json.dumps(list(territories))` (보충 대상 영역) | JSON 배열 문자열(예: `["VNM"]`) |

**파라미터 SQL 원문**

<!-- query-source: sql simple_project select_tariff_artifacts -->
```sql
-- ============================================================================
-- 조회명 : select_tariff_artifacts (관세 영역별 관세율 원천 파일)
-- 목적   : 요청한 관세 영역에 관세율 행이 적재된 원천 파일 ID 를 찾는다 (세율 값은 읽지 않는다)
--          "자료 없음"과 "이용 정책 제한"을 구분하는 재료다
-- 입력   : :TERRITORIES_JSON (관세 영역 코드 배열)
-- 반환   : TERRITORY_CODE (영역 코드), SOURCE_ARTIFACT_ID (관세율 원천 파일 ID)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_tariff_artifacts)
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

처리 순서: (1) 요청한 영역과 모든 원천 파일을 `CROSS JOIN`으로 짝짓는다. (2) 그 영역·원천 파일 조합의 관세율 행이 실제로 있는 짝만 `EXISTS`로 남긴다.

**복사 실행용 쿼리.** [조건부/13_tariff_select_tariff_artifacts.sql](실행쿼리/simple_project/조건부/13_tariff_select_tariff_artifacts.sql)(`TERRITORIES_JSON = '["KOR"]'`). 같은 문장을 계획 단계 값으로 넣은 [이전_경로/old_06_plan_select_tariff_artifacts.sql](실행쿼리/simple_project/이전_경로/old_06_plan_select_tariff_artifacts.sql)은 묶음 전 경로의 기록이다.

**반환 구조.** | 컬럼 | 한글 설명 |
|---|---|
| `TERRITORY_CODE` | 관세 영역 코드 |
| `SOURCE_ARTIFACT_ID` | 그 영역의 관세율이 적재된 원천 파일 ID |

**실제 실행 결과.** 묶음 A의 `TARIFF_ARTIFACT` 행과 같은 값이다. [실행 12-20] 묶음 A에서 `KOR` → `20261211_000005` 1행이었다(3.2.1). [로그 12-17](묶음 전, 같은 문장) 바인드 `["VNM"]`에 1행이었다.

**다음 단계로 넘기는 값.** `artifacts_for`가 묶음 A의 원천에 없는 영역 값을 이 결과로 채운다. `policy.tariff_sources(원천, 기준일)`이 (허용 원천, 제한 사유, 기간)을 돌려주고, 허용 원천은 3.2.3 `select_rates`의 `:ARTIFACT_IDS_JSON`이 된다. 허용 원천이 없으면 세율 조회를 하지 않는다. 시험 화면의 지원 영역 목록(`supported_territories`)도 이 문장을 쓴다.

### 3.4 실행 경로에 없는 비교용 문장

SQL 파일에는 분리 방식 문장 두 개가 남아 있으나 **질문 처리 경로에서 실행되지 않는다** [소스].

| 문장 | 남아 있는 이유 | 호출하는 코드 |
|---|---|---|
| `select_chunks_by_vector` | 1차 통합 전후 동등성 비교용. 종류별 코사인 거리 상위 N개 | `TradeSearchService.search()` → `search_chunks_by_vector` (질문 처리 경로의 `find_evidence`는 `search_fused`만 호출) |
| `select_decision_items` | 1차 통합 전 번호 항목 조회 | 저장소의 조회 메서드가 이 문장을 호출하지 않는다(`decision_document_map`은 `ITEMS_JSON`을 쓴다) |

두 문장의 전체 SQL·바인드·반환 컬럼은 같은 문장을 실제로 실행하는 기본형 [simple 상세설계 3.8절](simple_데이터_조회_상세설계.md#38-select_chunks_by_vector-코사인-벡터-검색)·[3.11절](simple_데이터_조회_상세설계.md#311-select_decision_items-결정-품목hs-번호)에 있다.

## 4. 실제 값을 넣은 실행 쿼리

바인드 자리에 실제 값을 넣은 쿼리 파일이다. 그대로 복사해 읽기 전용 세션에서 실행할 수 있다. 파일 이름 앞 번호는 1.1절의 실행 순서이고, 실행 경로에 따라 폴더를 나눴다. 질문 벡터가 들어가는 문장은 실제 벡터를 넣은 것(조건부 10번)과 저장 청크 임베딩을 서브쿼리로 읽는 것(주 경로 07번)이 있으며, 어느 쪽인지 파일 머리 주석과 3장의 **복사 실행용 쿼리** 항목에 적었다.

| 구분 | 번호 | 쿼리 | 파일 | 상세 |
|---|---|---|---|---|
| 초기화 | 01 | `select_schema_check` | [01_init_select_schema_check.sql](실행쿼리/simple_project/01_init_select_schema_check.sql) | [3.1.1](#311-select_schema_check-업무-테이블-접근-확인) |
| 초기화 | 02 | `select_territories` | [02_init_select_territories.sql](실행쿼리/simple_project/02_init_select_territories.sql) | [3.1.2](#312-select_territories-관세-영역-이름) |
| 초기화 | 03 | `select_sources` | [03_init_select_sources.sql](실행쿼리/simple_project/03_init_select_sources.sql) | [3.1.3](#313-select_sources-출처-표시-정보) |
| 초기화 | 04 | `select_chunks` | [04_init_select_chunks.sql](실행쿼리/simple_project/04_init_select_chunks.sql) | [3.1.4](#314-select_chunks-bm25-색인용-청크-전체-읽기) |
| 초기화 | 05 | `select_hs_headings` | [05_init_select_hs_headings.sql](실행쿼리/simple_project/05_init_select_hs_headings.sql) | [3.1.5](#315-select_hs_headings-hs6-품명과-상위-호-품명) |
| 주 경로 | 06 | `select_plan_bundle` (묶음 A) | [06_plan_select_plan_bundle.sql](실행쿼리/simple_project/06_plan_select_plan_bundle.sql) | [3.2.1](#321-select_plan_bundle-정책-판정-행과-관세율-원천-묶음-a) |
| 주 경로 | 07 | `select_search_bundle` (묶음 B) | [07_retrieval_select_search_bundle.sql](실행쿼리/simple_project/07_retrieval_select_search_bundle.sql) | [3.2.2](#322-select_search_bundle-검색근거-결정-고르기결정-원문-묶음-b) |
| 주 경로 | 08 | `select_rates` | [08_tariff_select_rates.sql](실행쿼리/simple_project/08_tariff_select_rates.sql) | [3.2.3](#323-select_rates-관세율) |
| 주 경로 | 09 | `select_usage_policy` (요청 끝) | [09_post_select_usage_policy.sql](실행쿼리/simple_project/09_post_select_usage_policy.sql) | [3.2.4](#324-select_usage_policy-원천-파일별-사용-판정) |
| 조건부 | 10 | `select_fused_chunks` | [조건부/10_retrieval_select_fused_chunks.sql](실행쿼리/simple_project/조건부/10_retrieval_select_fused_chunks.sql) | [3.3.1](#331-select_fused_chunks-벡터-검색rrf상위-후보-통합-sql) |
| 조건부 | 11 | `select_decision_ids_by_entry` | [조건부/11_entry_select_decision_ids_by_entry.sql](실행쿼리/simple_project/조건부/11_entry_select_decision_ids_by_entry.sql) | [3.3.2](#332-select_decision_ids_by_entry-질문-연번--결정-id) |
| 조건부 | 12 | `select_decisions` | [조건부/12_retrieval_select_decisions.sql](실행쿼리/simple_project/조건부/12_retrieval_select_decisions.sql) | [3.3.3](#333-select_decisions-결정-원문과-번호-항목-통합-sql) |
| 조건부 | 13 | `select_tariff_artifacts` (보충) | [조건부/13_tariff_select_tariff_artifacts.sql](실행쿼리/simple_project/조건부/13_tariff_select_tariff_artifacts.sql) | [3.3.4](#334-select_tariff_artifacts-관세-영역별-관세율-원천-파일) |
| 비교용 | 21·22 | `select_chunks_by_vector` (사례·규정) | [비교용/21](실행쿼리/simple_project/비교용/21_appendix_select_chunks_by_vector.sql) · [비교용/22](실행쿼리/simple_project/비교용/22_appendix_select_chunks_by_vector.sql) | [3.4](#34-실행-경로에-없는-비교용-문장) |
| 비교용 | 23 | `select_decision_items` | [비교용/23_appendix_select_decision_items.sql](실행쿼리/simple_project/비교용/23_appendix_select_decision_items.sql) | [3.4](#34-실행-경로에-없는-비교용-문장) |
| 이전 경로 | old_03 | `select_usage_policy` (묶음 전 화면 앱 시작 때) | [이전_경로/old_03_init_select_usage_policy.sql](실행쿼리/simple_project/이전_경로/old_03_init_select_usage_policy.sql) | 지금은 묶음 A가 대신한다 |
| 이전 경로 | old_06 | `select_tariff_artifacts` (묶음 전 계획 단계, `["VNM"]`) | [이전_경로/old_06_plan_select_tariff_artifacts.sql](실행쿼리/simple_project/이전_경로/old_06_plan_select_tariff_artifacts.sql) | 지금은 묶음 A가 대신한다 |

- 01~05, 08, 09와 조건부·비교용·이전 경로 파일은 2026-12-20 읽기 전용 재현 실행에서 바인드 값을 기록한 것이다. 문장은 지금 소스와 같다(이전 경로 파일은 문장은 같고 호출 시점만 바뀌었다).
- 06·07은 2026-12-20 사용자가 직접 실행한 문장이고, 결과는 [실행결과/simple_project](실행결과/simple_project/)의 CSV에 있다(3.2.1·3.2.2절). 사용자가 관세율 결과를 낸 문장은 08과 기준일만 다르며 3.2.3절에 펼쳐 두었다.
- 결과 CSV: [1_정책과_관세율원천.csv](실행결과/simple_project/1_정책과_관세율원천.csv)(묶음 A 15행), [2_검색과_근거결정_전체.csv](실행결과/simple_project/2_검색과_근거결정_전체.csv)(묶음 B 29행, `UNION ALL` 결과 모양 그대로), [2a_CHUNK행.csv](실행결과/simple_project/2a_CHUNK행.csv)·[2b_DECISION행.csv](실행결과/simple_project/2b_DECISION행.csv)(같은 결과를 행 종류별로 나눈 것), [3_관세율.csv](실행결과/simple_project/3_관세율.csv)(관세율 124행).

## 5. Python 처리와 데이터 전달

### 5.1 이용 정책 필터와 실제 바인드 값

정책은 묶음 A가 읽은 `USAGE` 행으로 만든다. 모든 검색·조회 SQL은 `DataUsagePolicy`가 허용한 **원천 파일 ID 목록**을 JSON 배열 문자열로 받아 `JSON_TABLE`로 펼쳐 `SOURCE_ARTIFACT_ID IN (...)`으로 거른다. 기준 정보(`select_territories`, `select_sources`, `select_tariff_artifacts`와 묶음 A의 원천 행)는 업무 데이터 값을 내지 않아 거르지 않는다.

| 바인드 | 문장 | 값 |
|---|---|---|
| `QUERY_VECTOR` | `select_search_bundle`, `select_fused_chunks` | 검색어 임베딩 1,536개 실수. [로그 12-17](1차 통합 전 `select_chunks_by_vector`)의 앞부분 예 `[0.00725555419921875, -0.00846099853515625, -0.05401611328125, ...]` |
| `CASE_ARTIFACT_IDS_JSON`, `RULE_ARTIFACT_IDS_JSON` | 〃 | 결정 사례 `["20261211_000017"]`, 해석 규정 `["20261211_000018"]` ([로그 12-17]의 종류별 `ARTIFACT_IDS_JSON` 값) |
| `CASE_KEYWORD_JSON`, `RULE_KEYWORD_JSON` | 〃 | Python BM25 순위(청크 ID 목록). 질문별 값은 기록하지 않았다(묶음 B 실행 예시 값은 3.2.2절) |
| `SEARCH_COUNT`, `RRF_C`, `FUSED_COUNT` | 〃 | `20`, `60`, `12`(넓힌 재검색 `24`) [소스] |
| `ENTRIES_JSON`, `MAX_CASES` | `select_search_bundle` | 질문의 고시 연번 배열(없으면 `[]`), `5` [소스] |
| `IDS_JSON` | `select_decisions` | [로그 12-17](1차 통합 전) `["20261211_000376", "20261211_000024", "20261211_000178", "20261211_000187", "20261211_000409"]` |
| `ARTIFACT_IDS_JSON` | `select_search_bundle`, `select_decisions`, `select_decision_ids_by_entry` | `["20261211_000017"]` |
| `TERRITORIES_JSON` | `select_plan_bundle`, `select_tariff_artifacts` | [실행 12-20] `["KOR"]`(묶음 A), [로그 12-17] `["VNM"]` |
| `TERRITORIES_JSON`, `HS6_JSON`, `ARTIFACT_IDS_JSON` | `select_rates` | [로그 12-17] `["KOR"]`, `["940180", "854231"]`, `["20261211_000005"]`(한국 관세율 원천 파일) |
| `AS_OF_DATE`, `CONFIRMED_ONLY` | 〃 | `'20261217'`, `0` |
| `NAME_IDS_JSON` | 〃 | HS 품명 원천 ID 목록. [실측 12-19] `["20261211_000001","20261211_000002","20261211_000008","20261211_000011"]` |

`select_rates`의 [로그 12-17] 값은 같은 날 21:53의 별도 실행이며 질문 머리글이 로그에 없다. 반환 행은 193행과 124행이었다.

### 5.2 키워드 BM25 [소스]

| 항목 | 내용 |
|---|---|
| 실행 위치 | **Python 메모리**(`Corpus`, [소스](../../simple_project/service/trade_search_service.py)). Oracle은 색인 입력만 주고, Python이 만든 순위를 통합 SQL이 받는다 |
| 대상 1: 청크 | `select_chunks`가 읽은 청크 887행. 문서 한 건은 `unit_locator`(예: 연번·통칙 위치) + `chunk_body`를 이어 붙인 문자열이다. 결정 사례와 해석 규정을 `document_kind`로 나눠 검색한다 |
| 대상 2: 품명 | `select_hs_headings`가 읽은 HS6 5,613행. 한 건은 `heading_name_ko`(상위 호 품명) + `name_ko` + `name_en`이다 |
| 형태소 | Kiwi. 명사(`N*`)·동사(`V*`)와 외래어·숫자·한자·어근(`SL`,`SN`,`SH`,`XR`) 토큰의 표면형만 남기고, 질문에서는 일반어 불용어(관세, 세율, 수입, 품목, 번호 등)를 뺀다 |
| 점수 | `rank_bm25`의 `BM25Okapi`. 매개변수를 지정하지 않아 라이브러리 기본값(k1 1.5, b 0.75, epsilon 0.25)이다. 점수가 0 이하이면 결과에서 뺀다 |
| 결과 | 청크: 문서 종류별 상위 `SEARCH_TOP_K = 20`의 청크 ID 목록 → 묶음 B(`select_search_bundle`)·`select_fused_chunks`의 JSON 바인드. 품명: 구성품당 상위 `HS_NAME_TOP_K = 8`의 HS6 |

원리 요약: 질문 단어가 청크에 **자주 나오면서 전체 청크에서는 드문 단어**일수록 점수가 높다. 연번 번호나 "립스틱" 같은 정확한 단어를 놓치지 않는다. 뜻이 같아도 단어가 다르면 찾지 못한다(그래서 벡터 검색을 함께 쓴다).

### 5.3 RRF 결합 [소스·통합]

`simple_project`에서 RRF는 **두 곳**에서 계산한다.

| 위치 | 계산 | 대상 |
|---|---|---|
| **Oracle SQL** 묶음 B·`select_fused_chunks`의 `RRF_RANKING` | 한 검색어의 벡터 순위와 BM25 순위를 `1/(RRF_C + 순위)`로 더한다(`RRF_C = 60`, `BINARY_DOUBLE`) | 검색어마다, 종류별 |
| **Python** `merge_hits` | 검색어가 둘 이상일 때 검색어별 최종 순위 목록을 다시 RRF로 합쳐 상위 `FUSED_TOP_K`(넓힌 재검색 24)를 고른다 | 결정 사례(비교 대상 전용 검색어 제외), 해석 규정(모든 검색어) |

- 비교 대상 전용 검색어는 짧아 벡터 순위가 흔들리므로 합친 순위에 섞지 않고, `matching_hits`가 원문에 대상 품명이 있는 결정만 따로 고른다(3.3.3절).
- 결정 사례는 최대 `MAX_CASES = 5`(넓힌 재검색 8) + 비교 대상 수, 해석 규정은 `MAX_RULES = 3`(규정 우선 질문이나 넓힌 재검색은 5)까지 근거로 쓴다. 해석 규정은 질문·결정 원문이 인용한 통칙·주를 코퍼스에서 먼저 찾고(`find_rule`, DB 조회 없음) 검색 결과를 뒤에 붙인다.

**[계산] RRF 산술 예.** [기록 12-11]의 블루투스 이어폰 질문에서 청크별 (벡터 순위, 키워드 순위)는 연번 592 (1, 1), 연번 480 (2, 14), 연번 406 (3, 4), 연번 405 (4, 11)이었다. 묶음 B와 `select_fused_chunks`의 `RRF_RANKING`은 같은 식으로 계산한다.

| 연번 | 벡터 순위 | 키워드 순위 | RRF 점수 = 1/(60+벡터) + 1/(60+키워드) |
|---:|---:|---:|---:|
| 592 | 1 | 1 | 0.016393 + 0.016393 = **0.032787** |
| 406 | 3 | 4 | 0.015873 + 0.015625 = 0.031498 |
| 405 | 4 | 11 | 0.015625 + 0.014085 = 0.029710 |
| 480 | 2 | 14 | 0.016129 + 0.013514 = 0.029643 |

순수 RRF 순서는 592 → 406 → 405 → 480이다. 당시 기록의 최종 순위(592, 480, 406, 405)와 다른 것은 12-11 실행이 LLM 재순위화를 쓰던 시기라서다. 재순위화는 같은 날 `e312b98`에서 제거되었고 현재 코드는 RRF 순서를 그대로 쓴다.

### 5.4 HS 후보 풀과 관세율 대상

질문에 HS·HSK 번호가 있으면 검색 없이 그 번호로 관세율을 바로 조회한다. 번호가 없으면 아래 후보 풀에서 HS6를 얻는다.

| 경우 | 데이터 | 실행 위치 |
|---|---|---|
| 질문에 적힌 6자리 이상 번호 | 앞 6자리를 `:HS6_JSON`에 바인드. 10자리(HSK)이면 **SQL은 6자리로 읽고**, Python `tariff_document`가 `NATIONAL_CD_RAW`가 입력 번호로 시작하는 세번만 남긴다. 일치하는 세번이 없으면 6자리 전체를 보인다 | SQL + Python |
| 번호가 없고 물품만 있는 질문 | 후보 풀 = ① 근거 결정 사례의 `DECIDED` HS6(묶음 B 또는 `select_decisions`의 `ITEMS_JSON`) + ② 구성품 이름 BM25 상위 8개 품명(`select_hs_headings`의 6자리). 후보에 현행 HS 품명이 있어야 한다 | SQL 결과 + Python BM25 |
| 후보에서 최종 선택 | LLM이 **후보 풀 안에서만** 최대 8개를 고른다. 풀 밖 번호는 버린다(자유 생성 아님). 관세율 조회는 HS6 최대 4개(`MAX_HS_CODES`) | LLM(선택만) |

### 5.5 관세율 근거 문서 구성

세율 수치는 `select_rates`가 가져온 행에서만 나온다. Python `tariff_document`는 같은 세번(`NATIONAL_CD_RAW`)끼리 묶어 `TARIFF:KOR:330499` 형식의 근거 문서를 만들고, 세번 최대 6개(`MAX_TARIFF_LINES`), 세번당 세율 행 최대 14개(`MAX_RATE_ROWS`)를 표시한다. 기본·MFN 세율과 `A`·`C`를 앞에 둔다. 구성 요소(숫자)가 없는 행은 0%로 보지 않고 "숫자 해석 없음"으로 표시하며, 시작일이 없는 세율은 `START_UNKNOWN`으로 구분한다.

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
    OUT["결과 행 (UNION ALL)<br/>CHUNK 행: 종류 · 청크 ID · 순위 · 점수<br/>DECISION 행: PICK_ORDER · 결정 원문 · 번호 항목"]:::agent
    DB[("Oracle<br/>TCA_ 데이터")]:::db
    PY -->|"청크 ID 순서 = 순위"| IN
    IN --> KW
    IN --> VS
    KW -->|"순위 목록"| RR
    VS -->|"순위 목록 (최대 20)"| RR
    RR -->|"점수순 청크 목록"| TC
    TC -->|"CHUNK 행"| OUT
    TC -->|"상위 사례 청크"| CP
    IN -->|"질문 연번"| CP
    CP -->|"DECISION 행"| OUT
    VS --- DB
    CP --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

- 순위·점수가 **결과 열에 남으므로** 중간 검색 결과를 추적할 수 있다([프로젝트 개발 가이드 6.2절](../01_프로젝트/프로젝트_개발_가이드.md)). 한쪽 검색에만 있는 청크도 그쪽 점수로 결과에 들어오며, 없는 순위는 `NULL`이다.
- 1차 통합(12-19)에서는 검색(`select_fused_chunks`)과 결정 원문(`select_decisions`)이 두 문장이었고, 2차 묶음(12-20)에서 근거 결정 고르기(`CASE_PICK`)까지 한 문장으로 합쳤다. 비교 질문·넓힌 재검색은 지금도 두 문장을 따로 쓴다.
- BM25(Python `rank_bm25`)는 DB의 Oracle Text 점수와 같은 값이 아니다. 키워드를 DB로 옮기지 않았으므로 기존 BM25 순위가 그대로 쓰인다.
- 1차 통합 설계 단계의 예시와 분석은 [통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md)(지난 기록), 구현 결과와 수치는 [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)에 있다.

## 6. 대표 질문으로 보는 조회 흐름

질문 하나가 어떤 쿼리를 거쳐 답변 근거가 되는지 대표 질문 3개로 보인다. 쿼리별 실제 결과는 3장의 **실제 실행 결과** 항목에 있다.

### 6.1 대표 질문 1: 정형 관세율 (HS 330499, 한국 수입)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "2026년 12월 18일 기준으로 HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?" (E1-K-T01) |
| 조회 목적 | 한국 수입, HS6 330499에 속한 국가 세번별 세율(기본·WTO·협정)을 **정확 조회**한다. 사례·규정 검색은 필요 없다(실행 Agent: planner, data_agent, answer_agent, verification_agent) |
| 실행 쿼리 | R-1 `select_plan_bundle`(`["KOR"]`), R-8 `select_rates`, R-10 `select_usage_policy` [소스 기준 순서, 3회]. 질문이 "HS 번호 + 품명" 형식이면 R-1을 `prepare(["KOR"])`로 먼저 읽고 R-2에서 같은 조회를 하며 R-8은 `_last_rates`를 재사용한다 |
| 조건·바인드 | 관세 영역 `["KOR"]`, HS6 `["330499"]`, 평가 기준일 `20261218`(질문의 날짜), 허용 원천은 정책 판정 결과(한국 관세율 원천 `["20261211_000005"]`) |

**답변 근거로 쓰이는 방식:** 읽은 세율 행이 근거 문서 `TARIFF:KOR:330499`가 되어 답변이 이 ID를 인용하고, 화면은 표를 그대로 보여 준다. 답변 본문에는 세율 숫자를 쓰지 않으며 이를 `verification_agent`가 검사한다.

### 6.2 대표 질문 2: 관계 질문 (연번 563과 같은 번호로 결정된 다른 사례)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 결정 사례가 있나요?" (E1-G-02) |
| 조회 목적 | 연번 563이 결정된 HS6와 **같은 HS6로 결정된 다른 사례**를 찾는다(관계 탐색) |
| `simple_project`의 처리 | 묶음 B(`ENTRIES_JSON = [563]`)가 **연번 563 자신**을 `PICK_ORDER` 1로 읽는다([실행 12-20], 3.2.2절). 같은 HS6의 다른 결정은 벡터·BM25 검색에 우연히 올라온 청크일 때만 근거가 되며 보장이 없다. 관계를 따라가는 SQL이 없다 |

**참고 SQL (현재 구현 아님, [실측 12-19]로 실행·검증).** `TCA_CLSF_DCSN_ITEM`의 인덱스(`HS6_CD, CD_ROLE_CD, CLSF_DCSN_ID`)를 쓴다.

- 조회 목적: 연번 563이 결정된 HS6와 같은 HS6로 결정된 다른 결정을 JOIN 한 번으로 찾는다.
- 사용 테이블: `TCA_CLSF_DCSN_ITEM`(결정 품목, 자기 조인 `A`·`B`), `TCA_CLSF_DCSN`(결정, 시작 결정 `C`와 도착 결정 `D`).
- 입력 바인드: `:ENTRY`(시작 고시 연번, 실측에서 563).

<!-- query-example: sql simple_project ref_same_hs6 -->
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
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 품목분류 결정 사례 (도착 결정)
       ON D.CLSF_DCSN_ID = B.CLSF_DCSN_ID                                       -- 도착 품목의 결정
WHERE  A.CLSF_DCSN_ID IN (                                                      -- 시작 연번의 결정
           SELECT C.CLSF_DCSN_ID
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN C                    -- 품목분류 결정 사례 (시작 결정)
           WHERE  C.NOTICE_ENTRY_NO = :ENTRY
       )
  AND  A.CD_ROLE_CD = 'DECIDED'                                                 -- 시작 결정도 결정된 번호만
ORDER BY D.PUBLISHED_ON DESC, D.NOTICE_ENTRY_NO                                 -- 최신 공표일, 연번 순
```

- 처리 순서: (1) 연번으로 시작 결정의 `DECIDED` 품목을 찾는다. (2) 같은 `HS6_CD`를 가진 다른 결정의 `DECIDED` 품목을 이어 붙인다. (3) 도착 결정의 연번·공표일을 읽어 최신순으로 정렬한다.
- 반환: 도착 결정 한 건당 한 행(결정 ID, 연번, 공표일). 현재 어떤 Agent도 쓰지 않는다.

### 6.3 대표 질문 3: 사례 검색과 분류 (마이크 달린 블루투스 이어폰)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "마이크 달린 블루투스 이어폰을 미국과 인도에 수출할 때 관세율을 비교해 주세요." [기록 12-11] |
| 조회 목적 | 같은 물품의 **분류 근거 사례**(결정 사례·해석 규정)를 검색한다 |
| 실행 쿼리 | 당시(12-11)는 분리 조회였다. 현재 `simple_project`는 검색어 1개이면 3.2.2 `select_search_bundle`(결정 사례·해석 규정, `SEARCH_COUNT = 20`, `FUSED_COUNT = 12`, 근거 결정 고르기와 결정 원문 포함)을, 비교 질문이면 3.3.1 `select_fused_chunks`와 3.3.2·3.3.3 결정 조회를 쓴다. BM25는 Python |
| 조회 대상 | `TCA_DOC_SEM_CHUNK`(+ `TCA_DOC`, `TCA_DOC_LOC`, `TCA_CLSF_DCSN_EVD`, `TCA_CLSF_DCSN`, `TCA_CLSF_DCSN_ITEM`) |

**답변 근거로 쓰이는 방식:** 결정 사례의 `DECIDED` HS6(연번 592의 8518.30 계열)와 품명 BM25 결과가 HS 후보 풀이 되고, LLM이 풀 안에서만 고른다. 근거 ID(`CASE:592` 등)를 답변이 인용하며 인용 ID가 근거에 있는지는 `verification_agent`가 검사한다. 분류는 후보이며 확정 분류가 아니라는 안내가 함께 나온다.

## 7. 현재 구현의 한계

- **결정 사이의 관계를 따라가는 SQL이 없다.** "같은 번호로 결정된 다른 사례", "같은 종전공문을 인용한 결정" 같은 질문은 검색 순위에 우연히 들어온 사례로만 답한다(6.2절). 자기 조인 SQL은 가능하나(6.2절 실측) **구현하지 않았다.** 관계 탐색은 `simple_project_graph`의 묶음 D가 맡는다.
- 키워드 검색의 DB 이관(Oracle Text)은 시험했으나 품질이 기준에 못 미쳐(청크 상위 20 적중 24/37 대 Kiwi+BM25 34/37) **Kiwi+BM25(Python) 유지**로 결정했다([전문 검색 시험 결과](../05_평가/검색_성능_비교/전문검색_시험_결과.md)). HS 품명 BM25도 Python에 둔다.
- 묶음 B는 검색어 1개·비교 대상 없음·넓힌 재검색 아님일 때만 쓴다. 비교 질문과 넓힌 재검색은 검색어별 순위를 Python이 다시 합치거나 비교 대상 품명을 대조해야 해서 3.3절의 쿼리를 따로 부른다(1.2절).
- `matching_hits` 일괄 조회는 후보를 항상 한꺼번에 읽어 읽은 행이 늘 수 있다(3.3.3절).
- 정책 판정(조건부 적용 연도 선택 등)은 Python `DataUsagePolicy`에 있어 SQL로 옮기지 않았다. 두 곳에 규칙을 두면 어긋날 수 있기 때문이다.
- 한국 외 관세율은 지원하지 않는다. BM25는 형태소 분석 결과에 의존한다.
- 같은 쿼리를 다시 바꿀 때의 문서 갱신 절차는 [종합 안내 4절](데이터_조회_상세설계.md#4-실전형-두-패키지의-갱신-절차)에 있다.

## 8. 근거 표기와 검증

### 8.1 근거 표기

| 표기 | 뜻 |
|---|---|
| **[소스]** | 현재 `.sql`·`.py` 소스에서 확인 |
| **[소스·통합]** | 2026-12-19 1차 통합 구현(`c8d054b`)의 소스. 통합 쿼리 원문은 주석까지 글자 그대로 옮겼다 |
| **[실행 12-20]** | 2026-12-20 사용자가 Oracle에서 읽기 전용으로 직접 실행하고 내보낸 결과(묶음 A·B와 관세율). 결과 CSV는 [실행결과/simple_project](실행결과/simple_project/)에 있다 |
| **[로그 12-17]** | 2026-12-17 Oracle 실제 실행 로그 `sql.log`. **1차 통합 전** `simple_project`(분리 SQL)의 실행 기록이다. 바인드 값과 반환 행 수만 있고 행 내용은 없다. Git에서 제외된 내부 기록이다 |
| **[기록 12-11]** | 2026-12-11 Oracle 최종 질문 실행 검증. 당시 스키마·코드 기준이라 결과 값(검색 순위, 세율)만 인용한다 |
| **[실측 12-19]** | 2026-12-19에 읽기 전용(`SET TRANSACTION READ ONLY`)으로 직접 실행한 결과(1차 통합 전 기준값). 시간은 한 번 실행한 왕복 시간이다 |
| **[실측 12-19 통합 후]** | 1차 통합 뒤 44문항 전후 비교 결과([통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) 2~4절) |
| **[계산]** | 기록된 순위·값으로 이 문서가 산술한 결과 |
| **예시** | 실행 기록이 아닌 설명용 값 |

### 8.2 검증 결과와 남은 확인 항목

| 항목 | 상태 |
|---|---|
| 문서의 파라미터 SQL 원문 | 2026-12-20 현재 `trade_repository.sql`의 같은 이름 문장과 주석 제외 토큰 단위로 대조해 모두 일치 |
| 호출 순서와 분기 | [소스]의 `TradePlannerService.plan`·`direct_analysis`, `TradeSearchService.prepare`·`find_evidence`·`artifacts_for`, `TradeController.build_result`로 확인. 호출 수는 단위 시험이 문장 이름을 센 값(1.2절) |
| 묶음 A·B의 결과 보존 | 묶음 전 저장 기준값과 정책·청크 순위·결정 ID·결정 원문·관세율을 비교하는 실제 DB 통합 테스트 21건 통과(2026-12-20) |
| 묶음 전후 44문항 | 정책·관세 원천, 청크 순서, 선택 결정·원문, 관세율 요약 44/44 일치. DB 호출 평균 3.59 → 2.11, 전체 검색 시간 중앙값 499 → 318 ms(1.7절) |
| 1차 통합 동등성 | 청크 순위·결정 상세·`matching_hits` 선택 결정 불일치 0([실측 12-19 통합 후]) |
| 실제 질문 임베딩·LLM을 포함한 종단 간 지연 | **미측정** |
| 비교 질문·넓힌 재검색 분기의 묶음 후 성능 | 44문항 집계에 포함하지 않음(동작은 기존 통합 테스트에서 확인) |
| 실제 DB 통합 테스트 전체 요약 | 확보하지 못함. Oracle 사전 점검은 계정 권한(`CREATE ANY VIEW`, `DELETE ANY TABLE` 없음) 때문에 일부만 실행 |
| Oracle 벡터 SQL 실행 계획 | 확인하지 않음. 이 계정은 `V$SESSION` 조회 권한이 없어 `DBMS_XPLAN.DISPLAY_CURSOR`가 거부되었다([통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md), 지난 기록) |

## 9. 관련 문서

[종합 안내](데이터_조회_상세설계.md) · [simple 상세설계](simple_데이터_조회_상세설계.md) · [simple_graph 상세설계](simple_graph_데이터_조회_상세설계.md) · [simple_project_graph 상세설계](simple_project_graph_데이터_조회_상세설계.md) · [README](../README.md) · [프로젝트 개발 가이드](../01_프로젝트/프로젝트_개발_가이드.md) · [Oracle RAG 설계](Oracle_RAG_설계.md) · [시스템 아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [Oracle 테이블 정의서](../03_데이터베이스/Oracle_테이블_정의서.md) · [통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) · [평가 검증결과](../05_평가/평가_검증결과.md)
