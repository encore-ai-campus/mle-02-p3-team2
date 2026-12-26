# M3 경로 판단·Multi-hop 검증

- 검증일: 2026-12-24
- 대상 코드: 커밋 `fe5e2a0`
- 방법: 실제 Oracle(`ACADEMY_USER`, 읽기 전용)과 실제 Neo4j 를 네 패키지의 `TradeRepository`·`TradeGraphSearchService`·Planner 코드로 읽었어요. 가짜 객체는 쓰지 않았고, **LLM 호출은 0번**, 데이터·스키마 변경은 없어요.
- 원시 결과와 검증 스크립트: `logs/trade_compliance_assistant/m3_verification_20261224/` (Git 제외)

## 1. 결과 요약

| 항목 | 결과 |
|---|---|
| `select_national_codes`(6자리 아래 10자리 세번), `select_heading_sixes`(호 아래 6자리) 실제 Neo4j 실행 | 정상 |
| Oracle 조회와의 동등성 (전수) | 같아요 |
| Planner 의 그래프 탐색 조건과 관계 탐색 실행 | 정상 |
| 검증 중 찾은 결함 | 2건 ([6절](#6-검증에서-찾은-결함-검증-당시-수정하지-않음)). 두 신규 조회와는 다른 기능이에요 |
| 실행하지 않은 것 | LLM 질문 분석·답변을 포함한 종단 실행, 브라우저 화면 확인 |

2026-12-20 의 "대표 그래프 질문 4개 × 5회 = 20/20 동등"은 **묶음 쿼리 `select_graph_bundle` 이 이전의 개별 쿼리와 같은지** 본 것이에요. 이번 검증(신규 화면 조회 두 개의 Oracle·Neo4j 동등성)과는 대상이 달라요.

## 2. Oracle·Neo4j 동등성

비교한 쌍은 `simple` ↔ `simple_graph`, `simple_project` ↔ `simple_project_graph` 이고 두 쌍의 결과가 같아요.

| 항목 | `select_national_codes` | `select_heading_sixes` |
|---|---:|---:|
| 조회한 입력 | 6자리 5,614개 | 호 1,230개 |
| 결과가 있는 입력 | 5,613 | 1,229 |
| 결과 행 (Oracle / Neo4j) | 11,327 / 11,327 | 5,613 / 5,613 |
| 코드·품명이 다른 입력 | 0 | 0 |
| 중복 (Oracle / Neo4j) | 0 / 0 | 0 / 0 |
| 정렬이 어긋난 입력 | 0 | 0 |
| 하위가 가장 많은 입력 | `271020` 48개 | `0304` 48개 |

- 입력은 두 DB 의 한국 HSK 번호 전체(각 20,431개, 서로 빠진 번호 없음)에서 만들었고, 결과가 없어야 하는 가짜 번호 `999999`·`9999` 를 하나씩 넣었어요.
- 기준일 5개(지정 안 함, 2022-01-01, 2024-06-30, 2026-12-24, 2030-01-01)에서 모두 같아요. 다만 **HSK 판본이 하나**(2026-01-01~12-31)라서 기준일에 맞는 판본이 없으면 최신 판본을 쓰는 규칙만 확인됐고, 여러 판본 중 고르는 동작은 확인할 수 없었어요.
- 데이터 사용 정책: HS 코드에 허용된 원천 파일이 두 DB 모두 4개로 같아요. 정책 서명 문자열은 달라요. 그래프 판정 행에만 `graph_allowed` 열이 있어서이고, 공통 열의 값은 같아요.
- 조회 조건은 양쪽 모두 ① 허용 원천만 ② 기준일을 포함하는 한국 HSK 판본 하나(없으면 최신) ③ 코드 순서예요.
- 대표 사례(Controller 가 쓰는 입력): `848210`, `851830`, `630622`, 하위가 많은 `271020`·`030490` 에서 같았어요.

### 화면 정렬 (고시 번호 먼저, "기타" 뒤)

DB 결과는 코드 순서이고, `view/result_view.py` 의 `national_options` 가 **관세청 고시가 그 물품에 결정한 번호를 맨 앞**, 품명이 "기타/그 밖의"인 번호를 맨 뒤로 다시 정렬해요. 10자리 번호가 2개 이상인 6자리 2,265개에서 두 DB 결과로 만든 선택지 순서가 모두 같았고, 규칙 위반은 0건이에요(고시 번호가 맨 앞으로 온 경우 241개). 함수 반환값을 비교한 것이고 브라우저 화면은 보지 않았어요.

### 결정 원문 조회 (`decision_documents`)

본문이 없는 5건([6.1](#61-본문이-없는-결정-5건에서-저장소-호출이-실패)) 을 뺀 680건은 `simple` ↔ `simple_graph` 가 완전히 같아요. `simple_project_graph` 는 반환 `decision` 에 `ref_no` 키가 없어 실전판 쌍은 그 키만 달라요. 화면은 본문 둘째 줄에서 고시 번호를 읽어 680건 모두 같은 번호가 보여요.

## 3. 호출 경로

```mermaid
flowchart TD
    C["TradeController / TradeGraphController<br/>답변 뒤 screen_lookups"]:::ctrl
    R["TradeRepository<br/>national_codes · heading_sixes"]:::search
    O[("Oracle<br/>trade_repository.sql")]:::db
    N[("Neo4j<br/>trade_repository.cypher")]:::db
    V["result_view.national_options<br/>화면 선택지 정렬"]:::ctrl
    C --> R
    R -->|"simple · simple_project"| O
    R -->|"simple_graph · simple_project_graph"| N
    C --> V
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

Multi-hop 탐색은 LangGraph 노드 안에서 실행해요.

```mermaid
flowchart TD
    P["TradePlannerService<br/>질문 분석(LLM) + make_plan(코드)"]:::sup
    W["TradeWorkflowService.graph_work<br/>그래프 작업 노드"]:::agent
    S["TradeGraphSearchService.explore<br/>시작점·바인드 값 결정"]:::search
    R["TradeRepository.graph_bundle<br/>select_graph_bundle 1회"]:::search
    N[("Neo4j")]:::db
    P --> W --> S --> R --> N
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- LLM 은 질문 분석(연번·HS 번호 추출 등)만 하고, **어떤 관계를 탐색할지는 코드의 정규식 `GRAPH_WORDS`** 가 정해요. Cypher 는 저장된 고정 문장이에요.
- `simple_graph` 는 묶음 조회 대신 탐색 종류별 고정 Cypher 를 따로 실행해요.

### 앱 로그로 본 신규 조회 실행 (2026-12-23~24, pytest 제외)

| 패키지 | `select_national_codes` | `select_heading_sixes` | 결과 0행 |
|---|---:|---:|---:|
| `simple_graph` | 313 | 312 | 0 |
| `simple_project_graph` | 91 | 89 | 0 |

여러 작업 폴더의 로그(교체된 파일 포함)를 합친 실행 횟수예요. 정확성의 근거가 아니라 앱에서 실제로 호출됐다는 확인이에요.

## 4. 두 가지 "Multi-hop"은 달라요

| | 규정 기반 단계별 품목분류 | Neo4j 관계 기반 GraphRAG Multi-hop 탐색 |
|---|---|---|
| 하는 일 | 류 → 주 → 호 → 6자리 → 10자리로 좁히고 갈림 질문에 답을 받음 | 결정·종전공문·규정·HS 코드 사이의 관계를 따라 다른 결정을 찾음 |
| 실행 | `rule_agent` (네 패키지) | `graph_agent` (그래프 두 패키지) |
| 시작 조건 | 번호를 모르는 물품의 분류·관세 질문 | 질문에 재변경·같은 번호·같은 통칙·하위 같은 표현 |
| 평가 | 단계별 골든셋 v2 (대화 여러 차례) | 골든셋에 없음. 아래 시연 질문 |

**골든셋 v2 90문항의 첫 질문은 그래프 탐색 조건에 하나도 걸리지 않아요**(일반 0/36, Multi-hop 0/36, 근거부족 0/18, `GRAPH_WORDS` 를 실제로 적용해 확인). 골든셋의 "Multi-hop"은 여러 단계로 분류를 좁히는 문항이라는 뜻이며, **골든셋 점수를 GraphRAG 관계 탐색의 성능으로 말하면 안 돼요.** 골든셋과 평가 기준은 바꾸지 않았어요.

## 5. GraphRAG 시연 질문 3개

`simple_project_graph` 의 Planner 규칙(`make_plan`)과 `TradeGraphSearchService.explore` 를 실제 Neo4j 에 대해 실행한 결과예요. **질문 분석 결과(연번)는 손으로 넣은 가정값**이고, LLM 분석과 답변 생성은 실행하지 않았어요. 실제 앱에서는 검색으로 먼저 찾은 결정이 "새 근거"에서 빠지므로 아래 근거 목록과 조금 다를 수 있어요. 세 질문 모두 골든셋에 없는 문장이에요.

### 5.0. 실행한 Cypher 와 바인드

문장은 [`select_graph_bundle`](../../simple_project_graph/repository/trade_repository.cypher) 하나예요. `$traversals` 에 이름이 있는 갈래만 행을 내요. 공통 바인드는 `limit = 10`, `max_graph_cases = 4`, `decision_sources`·`rule_sources`·`code_sources`·`allowed_ids`(데이터 사용 정책이 허용한 원천 파일 ID)예요.

| 질문 | Planner 가 정한 `$traversals` | 그 밖의 바인드 |
|---|---|---|
| ① 재변경 후보 | `['reclassification']` | `entries = [666]` |
| ② 같은 HS6 | `['same_hs6']` | `entries = [634]` |
| ③ 같은 통칙 | `['same_rule']` | `locators = []`, `rule_entries = [634]` |

각 갈래의 핵심 부분이에요(원천 확인·정렬·반환 절은 원문 참고).

```cypher
// ① reclassification
MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION) WHERE b <> a
// ② same_hs6
MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
      <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
// ③ same_rule
MATCH (r:TCA_RULE)
WHERE r.source_locator IN $locators
   OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r) WHERE s.notice_entry_no IN $rule_entries }
MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)
```

### 5.1. 재변경 후보: "고시 연번 666과 같은 종전공문을 인용한 재변경 후보가 있나요?" (2홉)

- **선정 이유:** 공유하는 종전공문 2개의 번호와 **날짜가 원문에서 모두 일치**하고 두 물품이 같은 종류(부직포)예요. 번호만 같은 다른 공문이 섞이지 않은 예예요([6.2](#62-재변경-후보에-해가-다른-같은-번호의-공문이-섞임)).
- **Planner 조건:** "재변경"·"종전" 표현.

```mermaid
flowchart LR
    A["결정 666<br/>2026-03-04<br/>5603.13-9000"]:::db -->|TCA_CITES_PRIOR| P1["종전공문<br/>품목분류2과-8324"]:::db
    A -->|TCA_CITES_PRIOR| P2["종전공문<br/>품목분류4과-3637"]:::db
    B["결정 440<br/>2021-09-28<br/>5603.14-9000"]:::db -->|TCA_CITES_PRIOR| P1
    B -->|TCA_CITES_PRIOR| P2
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- **조회 결과:** 경로 1개, 결정 440(`CASE:440`, 인조필라멘트 적층 부직포, 고시 제2021-57호).
- **원문 근거:** 두 결정의 종전공문 표에 `품목분류2과-8324`(2014-12-11), `품목분류4과-3637`(2017-05-11)이 있어요.
- **발표에서:** "원천에 연결이 적혀 있지 않아도, 같은 종전공문을 인용한 결정을 두 번 건너 찾아요. 확정된 변경 이력이 아니라 **후보**라고 표시해요."

확정 관계를 보여 줄 때는 "고시 연번 46은 이후에 어떻게 다시 변경됐나요?"를 덧붙일 수 있어요. `TCA_REPLACED_BY` 1홉으로 연번 61·65 가 나오고, 원문에 "연번 61번·65번으로 재변경 고시됨에 따라 삭제"라고 적혀 있어요.

### 5.2. 같은 HS6: "고시 연번 634와 같은 HS 번호로 결정된 다른 사례를 알려 주세요." (4홉)

- **선정 이유:** 시작 결정(MI BAND 3, 손목 웨어러블)과 품목이 달라 보이는 결정들이 같은 `851762` 로 모여, 관계 탐색의 쓸모가 눈에 보여요.
- **Planner 조건:** "같은 HS 번호" 표현.

```mermaid
flowchart LR
    A["결정 634<br/>8517.62-1090"]:::db -->|TCA_HAS_ITEM| I["품목 634:2"]:::db
    I -->|TCA_IN_HS6| H(["HS6 851762"]):::db
    J1["품목 464:2"]:::db -->|TCA_IN_HS6| H
    J2["품목 232:2"]:::db -->|TCA_IN_HS6| H
    J3["품목 207:2"]:::db -->|TCA_IN_HS6| H
    J4["품목 54:6·7·8"]:::db -->|TCA_IN_HS6| H
    D1["결정 464"]:::db -->|TCA_HAS_ITEM| J1
    D2["결정 232"]:::db -->|TCA_HAS_ITEM| J2
    D3["결정 207"]:::db -->|TCA_HAS_ITEM| J3
    D4["결정 54"]:::db -->|TCA_HAS_ITEM| J4
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- **조회 결과:** 경로 6개, 결정 4건.

| 결정 | 공표일 | 물품 | 원문의 변경 후 번호 |
|---|---|---|---|
| 464 | 2022-02-24 | VHF RECEIVER (관제용 무선수신장치) | 8517.62-9030 |
| 232 | 2016-04-22 | Ethernet 어댑터 | 8517.62-3900 |
| 207 | 2015-09-01 | Smart watch | 8517.62-6090 |
| 54 | 2010-01-25 | 부호기·다중화기 등 | 8517.62-3430 외 |

- **발표에서:** "번호는 결정 당시 것이라 지금 HSK 에는 6자리까지만 있는 것도 있어요." 시작 결정 → 품목 → HS6 → 품목 → 결정의 네 관계를 건너요. 뒤 두 관계는 역방향으로 탐색해요. 같은 결과는 Oracle 자기 조인으로도 낼 수 있어 **우위를 주장하지는 않아요.**

### 5.3. 같은 통칙: "고시 연번 634와 같은 통칙을 적용한 결정이 있나요?" (2홉)

- **선정 이유:** 결정 → 규정 → 결정으로 "같은 분류 원칙을 쓴 사례"를 보여 줘요. 물품이 서로 다른데 같은 원칙으로 묶여요.
- **Planner 조건:** "같은 통칙" 표현. "다른 결정/사례"라는 말을 함께 쓰면 `same_hs6` 도 켜져요.

```mermaid
flowchart LR
    A["결정 634"]:::db -->|TCA_CITES_RULE| R["해석에 관한 통칙 제3호"]:::db
    D1["결정 585 시크릿 폰"]:::db -->|TCA_CITES_RULE| R
    D2["결정 565 Smart Watch"]:::db -->|TCA_CITES_RULE| R
    D3["결정 548 Backing Plate"]:::db -->|TCA_CITES_RULE| R
    D4["결정 467 BUMPER STOOL MAT"]:::db -->|TCA_CITES_RULE| R
    D5["결정 15"]:::db -->|TCA_CITES_RULE| R
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- **조회 결과:** 경로 5개. 새 근거는 상한(`MAX_GRAPH_CASES = 4`)에 따라 585·565·548·467 의 원문이고, 15 는 경로에만 남아요.
- **발표에서:** 규정 인용 관계는 원문에서 뽑은 것이라 **29건으로 제한적**이에요. 모든 결정의 적용 통칙을 담고 있지 않아요.

## 6. 검증에서 찾은 결함 (검증 당시 수정하지 않음)

> 아래 두 결함은 2026-12-24 에 데이터까지 정정했어요 → [적용 결과](../03_데이터베이스/변경고시_원문_정정_재적재_계획.md#10-적용-결과-2026-12-24). 아래 설명과 수치는 정정 전 상태예요.

> 이 절은 검증 시점의 기록이에요. 이후 처리는 [M3 후속 결함 개선](M3_후속_결함개선.md)을 봐요.

### 6.1. 본문이 없는 결정 5건에서 저장소 호출이 실패

- **대상:** 연번 538, 546(삭제), 567, 601, 658. `simple_graph`·`simple_project_graph`.
- **현상:** `decision_documents` 가 `TypeError` 를 내요(`row["location_body"][:CASE_TEXT_LIMIT]`). Oracle 패키지는 오류가 없지만 목차 쪽 글을 돌려줘요.
- **원인:** 원문을 연번으로 나누지 못한 5건이라 Neo4j 위치 노드 `TCA_LOC` 에 `body` 가 없어요. Oracle 이 위치 범위로 잘라 돌려주는 1,220~1,457자는 결정 본문이 아니라 목차 쪽이에요.
- **영향:** 저장소 호출로 재현했어요. 질문에 이 연번을 직접 적으면 이 호출을 거치는데, 화면 종단 실행은 하지 않았어요. 5건은 품목·규정·종전공문 관계가 없어 관계 탐색의 도착점으로는 나오지 않아요.

### 6.2. 재변경 후보에 해가 다른 같은 번호의 공문이 섞임

- **원인:** `TCA_PRIOR_REF` 의 키가 `품목분류2과-5172` 처럼 **부서와 일련번호뿐**이고 연도·날짜가 없어요.
- **확인:** 두 결정이 같은 키를 공유하는 쌍 149개 중 원문 날짜를 읽은 137쌍에서, **54쌍은 날짜가 달라 서로 다른 공문**이에요(83쌍은 같음, 12쌍은 날짜를 읽지 못함).
- **예:** 연번 681(합성섬유 바지, 2016-05-20 공문)과 235·346(니켈 화합물, 2011-11-18 공문)이 재변경 후보로 나와요.
- **영향:** 그래프 두 패키지의 `reclassification` 탐색이에요. 답변에는 "후보"로 표시하지만 무관한 결정이 근거에 들어갈 수 있어요. 고치려면 적재 키에 날짜를 더해 다시 적재해야 해요.
- **발표에서:** 후보 탐색을 시연할 때는 날짜를 확인한 [5.1](#51-재변경-후보-고시-연번-666과-같은-종전공문을-인용한-재변경-후보가-있나요-2홉)의 예를 써요.

## 7. 남은 확인

- LLM 질문 분석·답변까지 포함한 시연 질문 3개의 종단 실행 (유료 API).
- 브라우저에서 10자리·6자리 선택지 화면 확인.
- 여러 HSK 판본이 적재된 뒤의 판본 선택 동작.
