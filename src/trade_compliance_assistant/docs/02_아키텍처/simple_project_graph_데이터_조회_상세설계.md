# simple_project_graph 데이터 조회 상세설계 (Neo4j 통합 Cypher 실전형)

`simple_project_graph` 패키지가 질문 하나를 처리할 때 **어떤 Cypher를, 어떤 순서로, 어떤 조건과 값으로 실행하는지**를 실제 소스 기준으로 설명한다. 이 패키지는 벡터 검색·RRF 결합·상위 후보 선정을 Cypher 한 문장(`select_fused_chunks`)으로, 결정 원문과 번호 항목을 Cypher 한 문장(`select_decisions`)으로 처리하고, 결정 사이의 관계는 고정 Cypher 4종으로 탐색하는 **실전형 GraphRAG**다. 이 문서만 읽어도 `simple_project_graph`의 데이터 조회 과정 전체를 이해할 수 있게 썼다. 네 패키지의 간략한 비교는 [데이터 조회 상세설계 종합 안내](데이터_조회_상세설계.md)에 있다.

문서 목차: [종합 안내](데이터_조회_상세설계.md) · [README](../README.md) · [Neo4j GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)

## 목차

- [0. 문서 기준과 읽는 방법](#0-문서-기준과-읽는-방법)
- [1. 패키지 개요와 그래프 모형](#1-패키지-개요와-그래프-모형)
- [2. 실행 경로와 쿼리 호출 순서](#2-실행-경로와-쿼리-호출-순서)
- [3. 쿼리 상세 (실행 순서)](#3-쿼리-상세-실행-순서)
  - [3.1 `select_territories`](#31-select_territories-관세-영역-이름) · [3.2 `select_sources`](#32-select_sources-출처-표시-정보) · [3.3 `select_usage_policy`](#33-select_usage_policy-원천-파일별-사용-판정) · [3.4 `select_chunks`](#34-select_chunks-bm25-색인용-청크-전체-읽기) · [3.5 `select_hs_headings`](#35-select_hs_headings-hs6-품명과-상위-호-품명)
  - [3.6 `select_tariff_artifacts`](#36-select_tariff_artifacts-영역별-관세율-원천-파일) · [3.7 `select_fused_chunks`](#37-select_fused_chunks-벡터-검색rrf상위-후보-통합-cypher) · [3.8 `select_decision_ids_by_entry`](#38-select_decision_ids_by_entry-질문-연번--결정-id) · [3.9 `select_decisions`](#39-select_decisions-결정-원문과-번호-항목-통합-cypher)
  - [3.10 `reclassification`](#310-reclassification-재변경-후보-1-hop-2-hop) · [3.11 `same_hs6`](#311-same_hs6-같은-hs-6자리로-결정된-다른-사례-4-hop) · [3.12 `same_rule`](#312-same_rule-같은-통칙주를-인용한-결정-1-hop-또는-2-hop) · [3.13 `hs_hierarchy`](#313-hs_hierarchy-hs-계층-아래에서-결정된-사례-가변--2-최대-8-hop) · [3.14 `select_rate_codes`](#314-select_rate_codes-관세율-json-읽기) · [3.15 실행 경로에 없는 비교용 문장](#315-실행-경로에-없는-비교용-문장)
- [4. Python 처리와 데이터 전달](#4-python-처리와-데이터-전달)
- [5. 실제 실행 기록과 성능](#5-실제-실행-기록과-성능)
- [6. 현재 구현의 한계](#6-현재-구현의-한계)
- [7. 검증과 미확인](#7-검증과-미확인)
- [8. 관련 문서](#8-관련-문서)

## 0. 문서 기준과 읽는 방법

### 0.1 작성 기준

| 항목 | 내용 |
|---|---|
| 작성일 | 2026-12-20 (기존 통합 문서 `데이터_조회_상세설계.md`의 `simple_project_graph` 내용과 6.2절 통합 쿼리를 옮기고 실행 경로를 소스로 다시 확인) |
| 기준 소스 | 개인 아카이브 `main` `5060eb6`, 팀 저장소 `main` `34d76c2`. 두 저장소의 `simple_project_graph` 소스는 import 경로만 다르고 Cypher·호출 경로는 같다. 통합 쿼리는 아카이브 `c8d054b`(2026-12-19)에서 적용되었다 |
| Cypher 파일 | [`simple_project_graph/repository/trade_repository.cypher`](../../simple_project_graph/repository/trade_repository.cypher) (조회 문장 16개, 모두 읽기 전용. 그중 14개가 질문 처리 경로에서 실행되고 2개는 비교용으로만 남아 있다, 3.15절) |
| 호출 경로 | [`trade_graph_controller.py`](../../simple_project_graph/controller/trade_graph_controller.py) → [`trade_workflow_service.py`](../../simple_project_graph/service/trade_workflow_service.py) → [`trade_supervisor_service.py`](../../simple_project_graph/service/trade_supervisor_service.py)·[`trade_planner_service.py`](../../simple_project_graph/service/trade_planner_service.py)·[`trade_search_service.py`](../../simple_project_graph/service/trade_search_service.py)·[`trade_graph_search_service.py`](../../simple_project_graph/service/trade_graph_search_service.py) → [`trade_repository.py`](../../simple_project_graph/repository/trade_repository.py) |
| DB 접속·API | 이 문서 작업에서는 DB에 접속하지 않았고 유료 API를 호출하지 않았다. 실행 결과는 기존 기록을 근거 표시와 함께 옮겼다 |

`simple_project_graph`는 기준 모델 `simple_graph`를 바탕으로 정확도·성능을 개선하는 **실전형**이다. 키워드 검색(Kiwi+BM25)과 HS 품명 BM25는 Python에 그대로 두고, 벡터 검색·RRF·상위 후보 선정과 결정 번호 항목 조회만 Cypher로 합쳤다. 관계 탐색 고정 4종은 통합하지 않았다. 실행 중 **Neo4j만** 읽는다(Oracle 접속 0건, 대체 경로 없음). 그래프는 모델 표지 `m3_20261218`이며 2026-12-18 적재 기록은 노드 86,064개, 관계 258,915개, 청크 임베딩 887건이다. 기본형 분리 Cypher의 상세는 [simple_graph 상세설계](simple_graph_데이터_조회_상세설계.md)에 있으며, 이 문서는 `simple_project_graph`가 실제로 실행하는 문장만 설명한다.

### 0.2 근거 표기

| 표기 | 뜻 |
|---|---|
| **[소스]** | 현재 `.cypher`·`.py` 소스에서 확인 |
| **[소스·통합]** | 2026-12-19 통합 구현(`c8d054b`)의 소스. 통합 쿼리 원문은 주석까지 글자 그대로 옮겼다 |
| **[기록 12-18]** | 2026-12-18 `simple_project_graph` 유료 검증 원시 결과(질문 10개, 커밋 `abd8b50` + 당시 미커밋 작업본). **통합 전** 실행이지만 관계 탐색 Cypher 4종·관세율 Cypher는 현재와 같은 문장이다. 경로·세율 표가 남아 있다 |
| **[실측 12-19]** | 2026-12-19에 읽기 전용(`READ` 접근 모드 `execute_read`)으로 직접 실행한 결과(통합 전 기준값). 시간은 한 번 실행한 왕복 시간이다 |
| **[실측 12-19 통합 후]** | 통합 구현 뒤 44문항 전후 비교 결과([통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)) |
| **[기록 12-11]** | 2026-12-11 Oracle 최종 질문 실행 검증. RRF 산술 예(4.3절)에만 인용한다 |
| **[계산]** | 기록된 순위·값으로 이 문서가 산술한 결과 |
| **예시** | 실행 기록이 아닌 설명용 값 |
| **미확인** | 소스로는 정해지나 실행 기록이 없어 확인하지 않은 내용 |

### 0.3 쿼리별 설명 항목

3절의 모든 쿼리는 아래 ①~⑨ 순서로 설명한다.

| 번호 | 항목 | 내용 |
|---|---|---|
| ① | 실행 순서 | 2.2절 표의 순서 번호와 단계 |
| ② | 호출 클래스 및 메서드 | Controller부터 Repository `select()`까지 |
| ③ | 조회 목적 | 이 쿼리가 업무에서 푸는 문제 |
| ④ | 실행 조건 및 시점 | 초기화·요청별·조건부 구분, 캐시 사용 여부 |
| ⑤ | 입력 파라미터 | 바인드 이름, 한글 설명, 값을 만드는 코드 |
| ⑥ | 원본 Cypher | 파라미터가 남은 전체 문장(한글 주석 포함)과 처리 순서 |
| ⑦ | 복사 실행용 Cypher | 파라미터를 실제 값으로 바꾼 전체 문장 |
| ⑧ | 조회 결과와 반환 컬럼 | 반환 키 설명과 기록된 실제 결과 |
| ⑨ | 다음 단계에 전달되는 데이터 | 결과를 받아 쓰는 코드와 Agent |

### 0.4 쿼리 표기 규칙

- **원본 Cypher**는 소스 문장의 공백·개행·주석만 바꿨다(통합 Cypher 두 개 `select_fused_chunks`·`select_decisions`는 주석까지 소스 원문 그대로 두었다). Label, 관계 Type, 변수, 파라미터, 조건, 반환 키(토큰)는 소스와 같다(7.1절에서 토큰 단위로 대조). 맨 위 머리글에 조회명·목적·시작점·탐색 관계·입력·반환·구분을 적는다. 규칙의 정본은 [프로젝트 개발 가이드 6.3절](../01_프로젝트/프로젝트_개발_가이드.md#63-sqlcypher-문서-작성-표준)이다.
- **복사 실행용 Cypher**는 원본의 `$파라미터` 자리에 값을 넣은 것이다(Neo4j Browser 등에 붙여 실행). 값마다 근거를 머리글에 적었다. 질문 임베딩은 문서에 실을 수 없어 [실측 12-19]과 같이 **저장된 청크 `20261211_000001:1`의 임베딩**을 앞의 `MATCH … WITH q.embedding AS query_vector`로 읽어 대신 쓴다. 이 문서 작업에서는 복사 실행용 Cypher를 실행하지 않았다.
- Cypher 주석은 `//`를 쓰고 한 쿼리 안에서 주석 시작 열을 맞춘다.

### 0.5 색상 범례와 hop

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
| **BM25·RRF 실행 위치** | **Python 메모리**. Cypher가 BM25·RRF를 계산하지 않는다 |

## 1. 패키지 개요와 그래프 모형

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Neo4j **통합 Cypher** 기반 GraphRAG(실전형) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../simple_project_graph/view/streamlit_app.py), CLI [`main.py`](../../simple_project_graph/main.py) → `answer_trade_graph_question()` → `TradeGraphController.answer` |
| Agent 순서 | `input_guard` → `supervisor` ⇄ `planner` → `retrieval_agent` → `graph_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard`. 질문에 따라 일부만 실행하며, 근거가 부족하면 `planner`부터 한 번 다시 찾는다(2.2절 R-11) |
| DB 연결 | `TradeRepository` 하나를 프로세스가 공유한다(`create_resources()`의 `lru_cache`). Neo4j Driver(연결 풀), 모든 조회는 `READ` 접근 모드의 `execute_read` |
| 키워드 검색(BM25) | **Python 메모리**. 순위(청크 ID 목록)만 만들어 목록 바인드로 통합 Cypher에 넘긴다 |
| 벡터 검색·RRF·상위 후보 | **Neo4j Cypher 한 문장** `select_fused_chunks`(검색어마다 1회, 벡터 인덱스 `TCA_CHUNK_EMBEDDING`, 결정 사례·해석 규정을 함께 처리) |
| 결정 원문·품목 | **Cypher 한 문장** `select_decisions`(번호 항목을 `collect`로 같은 행에 반환). 비교 질문의 후보 확인(`matching_hits`)과 관계 탐색 결과의 원문 조회도 이 문장을 쓴다 |
| 관계 탐색 | **고정 Cypher 4종**(`reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy`), 질문 표현에 맞는 것만 각각 따로 호출(`TradeRepository.traverse`). 통합하지 않았다 |
| 관세율 | Cypher `select_rate_codes`가 JSON 속성을 읽고 **Python**이 날짜·협정 조건을 판정 |
| 검증 | `verification_agent`와 입출력 Guardrails는 DB를 조회하지 않는다 |
| LLM 역할 | 질문 분석, 재검색 검색어 작성, HS 후보 선택(후보 풀 안에서만), 답변 작성·검증. **LLM은 Cypher를 만들지 않고** 고정 문장에 값만 넣는다. 관계 탐색의 시작 노드도 코드 규칙이 정한다 |
| 연결되지 않은 코드 | `advanced_search_service.py`는 질문 처리 경로에 연결되지 않았다 |

### 1.1 노드 Label과 역할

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

### 1.2 관계 Type과 방향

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

**건수 기록:** 2026-12-18 적재·점검 기록 기준 `TCA_CITES_PRIOR` 1,761건, `TCA_REPLACED_BY` 5건, `TCA_CITES_RULE` 29건이다. 연결이 적다는 것이 탐색 결과의 한계로 나타난다(5.1절).

### 1.3 데이터 모형 그림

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

### 1.4 인덱스

| 항목 | 내용 |
|---|---|
| 벡터 인덱스 | `TCA_CHUNK_EMBEDDING`: `TCA_CHUNK.embedding`, 1536차원, 유사도 함수 `cosine`. `select_fused_chunks`가 `db.index.vector.queryNodes`로 쓴다 |
| 일반 인덱스 | `TCA_DECISION_NOTICE_ENTRY`(`TCA_DECISION.notice_entry_no`), `TCA_HS_CODE_CODE`(`TCA_HS_CODE.hs_code`), `TCA_TARIFF_CODE_CODE`(`TCA_TARIFF_CODE.hs_cd`), `TCA_USAGE_LATEST`(`TCA_USAGE.is_latest`) |

## 2. 실행 경로와 쿼리 호출 순서

### 2.1 호출 구조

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
    RP["TradeRepository<br/>select · traverse · execute_read"]:::search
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
    PL -->|"select_usage_policy · select_tariff_artifacts<br/>(조건) select_rate_codes"| RP
    RA -->|"select_fused_chunks (검색어마다)<br/>(조건) select_decisions 일괄 · select_decision_ids_by_entry<br/>select_decisions"| RP
    GA -->|"고정 탐색 4종 중 해당 Cypher<br/>select_decisions"| RP
    DA -->|"select_tariff_artifacts · select_rate_codes"| RP
    RP --> DB
    classDef ctrl fill:#e4d7f5,stroke:#7e57c2,color:#2a1052
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#f8d0d0,stroke:#d9534f,color:#4a1010
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 2.2 실행 순서 전체 표

[소스] 기준의 호출 순서다. **구분**은 초기화(프로세스에서 한 번 또는 캐시가 무효일 때), 요청별(질문마다 항상), 조건부(질문 내용에 따라)로 나눴다. Neo4j는 세션을 열 때 확인 쿼리가 없고, 화면이 그려질 때마다 실행하는 조회도 없다.

| 순서 | 구분 | 쿼리 | 호출 경로 | 실행 조건 | 캐시 | 상세 |
|---|---|---|---|---|---|---|
| I-1 | 초기화 | `select_territories` | 화면 `warm_up()` → `repository.territories`, CLI는 첫 질문의 `planner`(질문 분석에 영역 전달) | 처음 접근할 때, 또는 R-12가 캐시를 지운 뒤 다시 접근할 때 | `@cached_property` | [3.1](#31-select_territories-관세-영역-이름) |
| I-2 | 초기화 | `select_sources` | 화면 `warm_up()` → `repository.sources`, CLI는 첫 근거 문서를 만들 때 | I-1과 같음 | `@cached_property` | [3.2](#32-select_sources-출처-표시-정보) |
| I-3 | 초기화 | `select_usage_policy` | 화면 `warm_up()` → `TradeSearchService.corpus` → `policy` | 화면 앱 시작 때 한 번 (CLI는 R-1이 대신함) | 없음 | [3.3](#33-select_usage_policy-원천-파일별-사용-판정) |
| I-4 | 초기화 | `select_chunks` | `TradeSearchService.corpus` → `load_chunks` (화면 `warm_up()` 또는 요청 중 첫 `corpus` 접근) | 코퍼스 캐시가 없거나 키가 다를 때 | `CORPUS`, 키 = (정책 서명, 조회 당일) | [3.4](#34-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-5 | 초기화 | `select_hs_headings` | `TradeSearchService.corpus` → `load_hs_headings` | I-4와 같음 | I-4와 같은 코퍼스 캐시 | [3.5](#35-select_hs_headings-hs6-품명과-상위-호-품명) |
| R-1 | 요청별 | `select_usage_policy` | `planner` → `TradePlannerService.plan` → `search.policy` (R-2가 먼저 실행되면 그 안에서) | 질문마다 1회 | 요청의 `TradeSearchService._policy` | [3.3](#33-select_usage_policy-원천-파일별-사용-판정) |
| R-2 | 조건부 | `select_tariff_artifacts` → `select_rate_codes` | `plan` → `direct_analysis` → `is_official_name` → `read_rates` → `rates_for` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때 | 요청의 `_last_rates` | [3.6](#36-select_tariff_artifacts-영역별-관세율-원천-파일), [3.14](#314-select_rate_codes-관세율-json-읽기) |
| R-3 | 조건부 | `select_tariff_artifacts` | `plan` → `restrictions(수입국, 기준일)` | 업무 범위 안이고 분석 주제에 관세가 있으며 수입국이 있을 때 | 없음 | [3.6](#36-select_tariff_artifacts-영역별-관세율-원천-파일) |
| R-4 | 조건부 | `select_fused_chunks` × 검색어 수 | `retrieval_agent` → `find_evidence` → 검색어마다 `embed` → `search_fused` → `fused_chunks` | `plan.search`가 참일 때(관계 탐색 질문도 대부분 참) | 없음 | [3.7](#37-select_fused_chunks-벡터-검색rrf상위-후보-통합-cypher) |
| R-5 | 조건부 | `select_decisions` (후보 일괄) | `find_evidence` → `matching_hits` → `decision_document_map` | 비교 대상이 둘 이상인 질문. 대상마다 1회 | 없음 | [3.9](#39-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | `find_evidence` → `case_documents` → `decision_ids_by_entry` | 질문에 고시 연번이 있을 때 | 없음 | [3.8](#38-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | `case_documents` → `decision_documents` | 결정 ID가 하나 이상일 때(최대 `MAX_CASES = 5` + 대상 수) | 없음 | [3.9](#39-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-8 | 조건부 | `reclassification` → `same_hs6` → `same_rule` → `hs_hierarchy` (해당하는 것만) | `graph_agent` → `TradeGraphSearchService.explore` → `repository.traverse(탐색 이름)` | `plan.graph`에 탐색 이름이 있고, 시작값이 있으며, 허용된 결정 원천이 있을 때 | 없음 | [3.10](#310-reclassification-재변경-후보-1-hop-2-hop)~[3.13](#313-hs_hierarchy-hs-계층-아래에서-결정된-사례-가변--2-최대-8-hop) |
| R-9 | 조건부 | `select_decisions` | `explore` → `documents` → `decision_documents` | 탐색 경로의 도착 결정 중 아직 근거에 없는 결정이 있을 때(최대 `MAX_GRAPH_CASES = 4`) | 없음 | [3.9](#39-select_decisions-결정-원문과-번호-항목-통합-cypher) |
| R-10 | 조건부 | `select_tariff_artifacts` → `select_rate_codes` | `data_agent` → `tariffs` → `read_rates` → `rates_for` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때 | `_last_rates` (R-2와 같은 인자면 다시 조회하지 않음) | [3.6](#36-select_tariff_artifacts-영역별-관세율-원천-파일), [3.14](#314-select_rate_codes-관세율-json-읽기) |
| R-11 | 조건부 | R-4~R-10 다시 실행 | `supervisor`가 근거 부족·근거 없음·비교 대상 근거 없음을 판단 → `planner.replan`(LLM 검색어 재작성, DB 조회 없음) → `retrieval_agent`(넓힌 검색) → `graph_agent` → `data_agent` | 복구 한 번만. 검증 판정이 근거 부족이어도 관계 탐색이 정책으로 제한(`RESTRICTED`)되었으면 다시 찾지 않고 끝낸다 | 관세율은 `_last_rates`가 맞으면 다시 조회하지 않음 | 3.7~3.14 |
| R-12 | 요청별 | `select_usage_policy` | `TradeGraphController.build_result` → `repository.load_policy()` | 질문마다 (정책 서명 비교). 서명·날짜가 바뀌었으면 I-1·I-2 캐시를 지운다 | 없음 | [3.3](#33-select_usage_policy-원천-파일별-사용-판정) |

- **요청당 `select_usage_policy`는 2회**(R-1, R-12)다 [소스].
- 질문 하나의 청크 검색+결정 조회는 보통 **2회**(`select_fused_chunks` 1회 + `select_decisions` 1회)다. [실측 12-19 통합 후] 44문항 warm 중앙값이 이전 4회에서 2회로 줄었다(5.2절). 관계 탐색이 있으면 탐색 Cypher와 도착 결정 원문 조회(R-8·R-9)가 더해진다. [기록 12-18](통합 전)은 질문당 Cypher 5~11회였고 호출 이름별 내역은 없다.
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않는다. 관계 탐색 경로 텍스트·관계 설명은 Python이 Cypher 결과로 만든다(4.4절).

### 2.3 초기화와 캐시

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Neo4j Driver·Mapper | `TradeRepository._session` (`Neo4jDbSession`) | 없음(Driver 생성) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | `load_policy()`가 읽은 (정책 서명, 조회 당일)이 이전과 다르면 지우고 다음 접근에서 다시 조회 |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 위와 같음 |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만든다 |
| 이용 정책 | `TradeSearchService._policy` | `select_usage_policy` | 요청 하나 |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_tariff_artifacts` + `select_rate_codes` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

- 화면 앱은 `warm_up()`(프로세스에서 한 번)이 백그라운드 스레드에서 I-1~I-5를 미리 한다. CLI는 `shared_resources()`가 Repository와 Client만 만들고, 각 조회는 요청 중 처음 필요할 때 실행된다.
- `graph_agent`는 `retrieval_agent`가 만든 결정 사례(`evidence`)와 요청의 정책 객체를 그대로 쓴다. 탐색 결과 결정의 원문은 같은 Neo4j에서 현재 정책으로 다시 읽는다(R-9).

### 2.4 조회 흐름 그림

질문 하나에서 **청크 검색은 한 번의 Cypher**다. Python이 Kiwi+BM25로 사례·규정의 순위(청크 ID 목록)를 계산해 목록 바인드로 넘기고, `select_fused_chunks`가 벡터 인덱스 호출, 두 순위의 RRF 결합, 종류별 상위 12건 선정을 한 번에 한다. 이어서 `select_decisions`를 **한 번** 호출해 결정 원문과 번호 항목을 함께 읽는다. 관계 탐색 고정 4종과 관세율 조회는 기본형과 같은 문장이다.

```mermaid
flowchart LR
    subgraph sgC["Neo4j Cypher: 읽기 전용"]
        Q0["select_usage_policy<br/>이용 판정·약관"]:::search
        Q1["select_chunks<br/>검색 대상 청크 887행<br/>프로세스 시작 시 1회"]:::search
        Q2["select_hs_headings<br/>HS6 품명"]:::search
        QF["select_fused_chunks<br/>벡터 인덱스 · RRF 결합 · 상위 12건<br/>사례·규정을 1회로 처리"]:::search
        Q4["select_decision_ids_by_entry<br/>질문 연번 → 결정 ID"]:::search
        QD["select_decisions<br/>결정 원문 + 번호 항목(목록) 1회"]:::search
        QR["관계 탐색 고정 4종<br/>reclassification · same_hs6<br/>same_rule · hs_hierarchy"]:::search
        Q5["select_rate_codes<br/>관세율 JSON 속성"]:::search
    end
    subgraph sgP["Python 메모리: Neo4j가 아님"]
        P0["DataUsagePolicy<br/>허용 원천 파일 ID 판정"]:::search
        P1["Corpus.search_chunks<br/>Kiwi + BM25Okapi<br/>순위(청크 ID 목록)만 계산"]:::search
        P4["tariff_document<br/>JSON 해석·날짜·조건 판정"]:::search
    end
    DB[("Neo4j<br/>TCA_ 노드·관계")]:::db
    Q0 --> P0
    P0 -.->|"허용 원천 ID 바인드"| QF
    P0 -.->|"허용 원천 ID 바인드"| QD
    Q1 --> P1
    P1 -->|"BM25 순위 (청크 ID 목록)"| QF
    QF -->|"결정 ID"| QD
    Q4 -->|"결정 ID"| QD
    QD -->|"결정 ID"| QR
    Q5 --> P4
    QF --- DB
    QD --- DB
    QR --- DB
    Q5 --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

| 처리 | `simple_graph`(기본형) | `simple_project_graph`(통합 후) |
|---|---|---|
| 청크 검색(벡터·RRF·상위 후보) | `select_chunks_by_vector` 종류별 2회 + Python RRF | `select_fused_chunks` **1회** |
| 결정 원문·번호 항목 | `select_decisions` + `select_decision_items` 2회 | `select_decisions` **1회** |
| 비교 대상 품명 확인(`matching_hits`) | 해당 없음(통합 전 `simple_project_graph`는 후보 결정마다 `select_decisions`, 대상당 평균 7.35회) | 후보 전체를 `select_decisions` **1회** |
| 관계 탐색 | 고정 4종 각각 별도 호출 | **그대로**(통합하지 않음. 44문항 중 4문항만 사용, 절감 1회라서 분석만 남김) |
| 관계 탐색 결과의 원문 | `select_decisions` + `select_decision_items` | `select_decisions` **1회** |
| 질문당 DB 호출(청크 검색+결정 조회, 44문항 warm 중앙값) | 4 | **2** |

## 3. 쿼리 상세 (실행 순서)

### 3.1 `select_territories`: 관세 영역 이름

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-1 (초기화) |
| ② 호출 클래스·메서드 | 화면: `warm_up()` → `shared_resources()` → `TradeRepository.territories` (`@cached_property`) → `select("select_territories")`. CLI: `planner` → `TradePlannerService.plan` → 질문 분석에 `repository.territories` 전달 → 같은 프로퍼티 |
| ③ 조회 목적 | 관세 영역 코드와 이름을 읽는다. 질문 분석이 국가 이름을 영역 코드로 바꾸고, 관세율 근거 문서·안내 문구가 영역 이름을 표시한다 |
| ④ 실행 조건·시점 | 처음 접근할 때 한 번(화면은 `warm_up`, CLI는 첫 질문의 질문 분석). Neo4j Driver도 첫 조회 때 만들어진다. 이후는 캐시. R-12의 정책 서명·조회 당일이 이전과 다르면 캐시를 지워 다음 접근에서 다시 조회한다 |

⑤ **입력 파라미터.** 없음. 업무 데이터 값을 내지 않는 기준 정보라 이용 정책으로 거르지 않는다.

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_territories none -->
```cypher
// ============================================================================
// 조회명 : select_territories (복사 실행용)
// 값     : 바인드 없음 (원본 문장 그대로 실행)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (t:TCA_TERRITORY)                                                         // 관세 영역
WHERE t.territory_kind_cd <> 'GLOBAL'                                           // 국제 공통 영역 제외
RETURN t.territory_cd AS territory_code, t.nm_ko AS name_ko,                    // 영역 코드, 국문 이름
       t.nm_en AS name_en                                                       // 영문 이름
ORDER BY territory_code                                                         // 영역 코드 순
```

⑧ **조회 결과와 반환 컬럼.**

| 키 | 설명 |
|---|---|
| `territory_code` | 관세 영역 코드(예: `KOR`) |
| `name_ko` | 국문 이름 |
| `name_en` | 영문 이름 |

실제 결과: 반환 행 수 기록 없음(**미확인**). Oracle 같은 문장은 [로그 12-17]에서 12행이었다.

⑨ **다음 단계에 전달되는 데이터.** `{영역 코드: 국문 이름(없으면 영문)}` 사전. 질문 분석(국가 → 영역 코드), 제한 안내 문구, 관세율 근거 문서 제목에 쓰인다.

### 3.2 `select_sources`: 출처 표시 정보

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-2 (초기화) |
| ② 호출 클래스·메서드 | 화면: `warm_up()` → `TradeRepository.sources` (`@cached_property`) → `select("select_sources")`. CLI: 첫 근거 문서를 만들 때 `repository.source(key, url)` → 같은 프로퍼티 |
| ③ 조회 목적 | 근거 문서마다 붙일 출처 제목·제공 기관·URL·화면 안내 문구를 읽는다 |
| ④ 실행 조건·시점 | 처음 접근할 때 한 번. 이후는 캐시. R-12가 캐시를 지우면 다시 조회한다 |

⑤ **입력 파라미터.** 없음(기준 정보).

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_sources none -->
```cypher
// ============================================================================
// 조회명 : select_sources (복사 실행용)
// 값     : 바인드 없음 (원본 문장 그대로 실행)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (s:TCA_SOURCE)                                                            // 데이터 출처·이용 조건
WHERE s.rag_allowed = 1 OR s.sql_allowed = 1                                    // RAG 또는 SQL 사용이 허용된 출처만
RETURN s.source_key AS source_key, s.source_title AS source_title,              // 출처 키, 출처 제목
       s.provider_nm AS provider_name, s.source_url AS source_url,              // 제공 기관, 출처 URL
       s.attribution_text AS attribution_text,                                  // 출처 표기 문구
       s.display_notice AS display_notice                                       // 화면 안내 문구
```

⑧ **조회 결과와 반환 컬럼.**

| 키 | 설명 |
|---|---|
| `source_key` | 출처 키 |
| `source_title` | 출처 제목 |
| `provider_name` | 제공 기관 |
| `source_url` | 출처 URL |
| `attribution_text` | 출처 표기 문구 |
| `display_notice` | 화면 안내 문구 |

실제 결과: 기록 없음(**미확인**).

⑨ **다음 단계에 전달되는 데이터.** `{출처 키: {title, provider, url, notice}}` 사전. `repository.source(key, url)`이 `CASE:`·`RULE:`·`TARIFF:` 근거 문서의 `source` 항목을 만든다.

### 3.3 `select_usage_policy`: 원천 파일별 사용 판정

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-3(초기화, 화면 앱), R-1·R-12(요청마다 2회) |
| ② 호출 클래스·메서드 | 공통: `TradeRepository.load_policy()` → `select("select_usage_policy")` → `DataUsagePolicy(rows)`. 호출자: I-3 `warm_up()` → `TradeSearchService.corpus` → `policy`, R-1 `TradePlannerService.plan` → `search.policy`, R-12 `TradeGraphController.build_result` |
| ③ 조회 목적 | 원천 파일마다 사용 판정과 출처의 이용 조건(`sql_allowed`·`rag_allowed`·`embedding_allowed`·`graph_allowed`)을 읽어 Python `DataUsagePolicy`가 허용 원천 목록을 만들게 한다 |
| ④ 실행 조건·시점 | 요청마다 항상. 결과는 요청의 서비스 객체에만 보관한다. R-1의 서명이 코퍼스 키와 다르면 요청 중 첫 `corpus` 접근에서 I-4·I-5를 다시 실행하고, R-12의 서명이 R-1과 다르면 결과를 모두 버린다(`POLICY_CHANGED`). `load_policy()`는 (서명, 조회 당일)이 바뀌면 I-1·I-2 캐시도 지운다 |

⑤ **입력 파라미터.** 없음(전체를 읽는다).

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_usage_policy none -->
```cypher
// ============================================================================
// 조회명 : select_usage_policy (복사 실행용)
// 값     : 바인드 없음 (원본 문장 그대로 실행)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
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

⑧ **조회 결과와 반환 컬럼.** 판정 이력 한 건당 한 행.

| 키 | 설명 |
|---|---|
| `source_artifact_id` | 원천 파일 ID(Oracle과 같은 체계, 예: `20261211_000005`) |
| `data_kind_cd` | 데이터 종류 |
| `usage_no` | 판정 순번 |
| `load_state_cd` | 적재 상태 |
| `data_usage_cd` | 사용 판정 |
| `release_key` | 배포 키 |
| `source_as_of` | 원천 기준일 |
| `sql_allowed`, `rag_allowed`, `embedding_allowed`, `graph_allowed` | 출처 이용 조건의 SQL·RAG·임베딩·그래프 허용 여부(Oracle과 달리 그래프 허용이 있다) |

실제 결과: 반환 행 수 기록 없음(Oracle 같은 조회는 32행, [로그 12-17]). 실측하지 않았다(**미확인**).

⑨ **다음 단계에 전달되는 데이터.** `DataUsagePolicy` 객체. `policy.allowed(...)`가 3.4~3.14의 허용 원천 파라미터(`$case_ids`, `$case_artifact_ids`, `$artifact_ids`, `$decision_sources`, `$name_ids` 등)를, `policy.tariff_sources(...)`가 관세율 원천과 제한 사유를, `policy.signature`가 코퍼스 키와 정책 재확인 값을 만든다. 모든 검색·조회 Agent(`retrieval_agent`, `graph_agent`, `data_agent`)가 쓴다.

### 3.4 `select_chunks`: BM25 색인용 청크 전체 읽기

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-4 (초기화) |
| ② 호출 클래스·메서드 | 화면 `warm_up()` 또는 요청 중 첫 접근(`search_fused`, `hs_candidates` 등) → `TradeSearchService.corpus` → `TradeRepository.load_chunks(policy)` → `select("select_chunks")` |
| ③ 조회 목적 | 정책이 허용한 결정 사례·해석 규정 청크를 **전부** 읽어 Python이 BM25 색인을 만들게 한다. 청크 시작 위치를 포함하는 최상위 단위(결정·규정)와 그 결정 ID를 함께 읽는다. 순위 계산은 없다 |
| ④ 실행 조건·시점 | 코퍼스 캐시가 없거나 키(정책 서명, 조회 당일)가 다를 때만. 보통 프로세스 시작(화면 `warm_up`) 또는 첫 질문의 첫 검색에서 한 번 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$case_ids` | 허용 결정 사례 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |
| `$rule_ids` | 허용 해석 규정 원천 파일 ID | `policy.allowed(RULE_DOC, RAG_PATH)` | 문자열 목록 |

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_chunks chunks -->
```cypher
// ============================================================================
// 조회명 : select_chunks (복사 실행용)
// 값     : $case_ids = ['20261211_000017'], $rule_ids = ['20261211_000018']
//          근거: 예시 (Oracle [로그 12-17] 과 같은 원천 ID 체계)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (c:TCA_CHUNK)                                                             // 검색 청크 (임베딩 보유)
      -[:TCA_OF_DOC]->                                                          // 청크 → 문서
      (d:TCA_DOC)                                                               // 청크가 속한 문서
MATCH (c)                                                                       // 같은 청크
      -[:TCA_CHUNK_STARTS_AT]->                                                 // 청크 → 첫 위치
      (f:TCA_LOC)                                                               // 문서 위치 (청크의 첫 위치)
WHERE (d.doc_kind = 'CLASSIFICATION_DECISION'                                   // 결정 사례 문서이면서
       AND f.source_artifact_id IN ['20261211_000017'])                         // 허용된 결정 사례 원천일 때
   OR (d.doc_kind = 'CLASSIFICATION_RULE'                                       // 또는 해석 규정 문서이면서
       AND f.source_artifact_id IN ['20261211_000018'])                         // 허용된 해석 규정 원천일 때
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

⑧ **조회 결과와 반환 컬럼.** 청크 한 건당 한 행. Oracle `select_chunks`와 같은 키 이름을 쓰므로 같은 Python 코드가 BM25 색인을 만든다.

| 키 | 설명 |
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

실제 결과: 887행(2026-12-18 적재 기록의 청크 임베딩 887건과 같은 규모). [실측 12-19] 약 2.5~3.0초(5.2절). 행 내용은 기록이 없다.

⑨ **다음 단계에 전달되는 데이터.** `Corpus`가 BM25 색인과 `by_id` 사전을 만든다. R-4의 키워드 순위 계산(결과를 `select_fused_chunks`의 `$case_keyword_ids`·`$rule_keyword_ids`로 전달), 통합 검색 결과의 청크 행 복원, 해석 규정 근거 찾기(`find_rule`), 결정 ID 수집이 쓴다.

### 3.5 `select_hs_headings`: HS6 품명과 상위 호 품명

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-5 (초기화, I-4 바로 뒤) |
| ② 호출 클래스·메서드 | `TradeSearchService.corpus` → `TradeRepository.load_hs_headings(policy)` → `select("select_hs_headings")` |
| ③ 조회 목적 | 기준일에 유효한 한국 HSK 판본 하나의 6자리 품명과 4자리 호 품명을 읽는다. 품명 BM25의 색인 재료다 |
| ④ 실행 조건·시점 | I-4와 같은 코퍼스 캐시를 만들 때만. 기준일은 코퍼스를 만드는 시점의 조회 당일 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$as_of_date` | 판본을 고를 기준일 | `as_of or today_text()` | `YYYYMMDD` 문자열 |
| `$artifact_ids` | 허용된 HS 품명 원천 파일 ID | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_hs_headings hs_headings -->
```cypher
// ============================================================================
// 조회명 : select_hs_headings (복사 실행용)
// 값     : $as_of_date = '20261218'
//          $artifact_ids = ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
//          근거: [실측 12-19] 의 code_sources 값과 기준일 (예시)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})                              // HS 판본 (한국 HSK 체계)
WHERE EXISTS {                                                                  // 허용 원천에 코드가 있는 판본만
       MATCH (x:TCA_HS_CODE)                                                    // HS 코드
             -[:TCA_IN_EDITION]->                                               // 코드 → 판본
             (e)
       WHERE x.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] }
WITH e                                                                          // 판본만 다음 단계로 전달
ORDER BY CASE WHEN '20261218' >= e.valid_start_date
               AND '20261218' <= e.valid_end_date
              THEN 0 ELSE 1 END,                                                // 기준일을 포함하는 판본을 먼저
         e.valid_start_date DESC                                                // 없으면 가장 최근 판본
LIMIT 1                                                                         // 판본은 하나만 사용
MATCH (c:TCA_HS_CODE)                                                           // HS 코드 (6자리 소호)
      -[:TCA_IN_EDITION]->                                                      // [1-hop] 코드 → 판본
      (e)                                                                       // 위에서 고른 판본
WHERE c.level = 6                                                               // 6자리 소호만
  AND c.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] // 허용된 원천 파일만
OPTIONAL MATCH (h:TCA_HS_CODE {hs_code: substring(c.hs_code, 0, 4)})            // 상위 호 코드 (앞 4자리)
               -[:TCA_IN_EDITION]->                                             // [1-hop] 코드 → 판본
               (e)                                                              // 같은 판본
WHERE h.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] // 허용된 원천 파일만
RETURN c.hs_code AS hs_code, c.nm_ko AS name_ko, c.nm_en AS name_en,            // HS 코드, 국문 품명, 영문 품명
       h.nm_ko AS heading_name_ko,                                              // 상위 호 품명
       e.edition_label AS edition_label, e.valid_end_date AS edition_end_date   // 판본 표기, 판본 유효 종료일
ORDER BY hs_code                                                                // 코드 순
```

⑧ **조회 결과와 반환 컬럼.** 6자리 코드 한 건당 한 행. Oracle `select_hs_headings`와 같은 의미의 키다.

| 키 | 설명 |
|---|---|
| `hs_code` | HS 6자리 코드 |
| `name_ko`, `name_en` | 소호 품명 |
| `heading_name_ko` | 상위 호(4자리) 품명 |
| `edition_label`, `edition_end_date` | 사용한 판본 표기와 유효 종료일 |

실제 결과: [실측 12-19] 5,613행, 약 2.0~2.4초(5.2절).

⑨ **다음 단계에 전달되는 데이터.** 품명 BM25 색인과 `heading_by_code`. `data_agent`의 `hs_candidates`(구성품 이름으로 BM25 상위 8개 품명 → HS 후보 풀), `code_names`, `edition_notices`가 쓴다.

### 3.6 `select_tariff_artifacts`: 영역별 관세율 원천 파일

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-2·R-3·R-10(조건부) |
| ② 호출 클래스·메서드 | 공통: `TradeRepository.tariff_artifacts(territories)` → `select("select_tariff_artifacts")`. 호출자: R-3 `TradeSearchService.restrictions`, R-2·R-10 `TradeRepository.rates_for`(세율 조회 직전) |
| ③ 조회 목적 | 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)의 원천 파일 ID를 찾는다. "자료 없음"과 "정책 제한"을 구분하고 세율 조회에 쓸 허용 원천을 정한다 |
| ④ 실행 조건·시점 | R-3: 관세 주제 + 수입국. R-2·R-10: 세율 조회를 할 때마다 먼저. 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 원천을 찾을 관세 영역 코드 | `list(territories)` (R-3 `importers[:3]`, R-2 `["KOR"]`) | 문자열 목록 |

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_tariff_artifacts tariff_artifacts -->
```cypher
// ============================================================================
// 조회명 : select_tariff_artifacts (복사 실행용)
// 값     : $territories = ['KOR']
//          근거: 예시
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
UNWIND ['KOR'] AS code                                                          // 요청한 관세 영역 코드를 한 행씩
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

⑧ **조회 결과와 반환 컬럼.**

| 키 | 설명 |
|---|---|
| `territory_code` | 관세 영역 코드 |
| `source_artifact_id` | 관세율 원천 파일 ID |

실제 결과: 기록 없음(**미확인**).

⑨ **다음 단계에 전달되는 데이터.** `{영역: [원천 파일 ID]}`. `policy.tariff_sources(원천, 기준일)`이 허용 원천과 제한 사유를 정하고, R-3에서는 제한 안내를, R-2·R-10에서는 `select_rate_codes`의 `$artifact_ids`를 만든다. 허용 원천이 없으면 세율 조회를 하지 않는다.

### 3.7 `select_fused_chunks`: 벡터 검색·RRF·상위 후보 통합 Cypher

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-4 (조건부, 검색어마다 1회). R-11 넓힌 재검색에서 다시 실행 |
| ② 호출 클래스·메서드 | `retrieval_agent` → `TradeWorkflowService.retrieval_work` → `TradeSearchService.find_evidence` → `search_fused(query, vector, top)` → `TradeRepository.fused_chunks` → `select("select_fused_chunks")` |
| ③ 조회 목적 | 결정 사례와 해석 규정 두 종류의 **벡터 순위**와 Python이 전달한 **키워드(BM25) 순위**를 RRF로 합쳐 종류별 상위 후보를 **한 번의 호출**로 고른다. 순위·점수를 결과 열로 남긴다 |
| ④ 실행 조건·시점 | `plan.search`가 참일 때. 검색어(`plan.queries`)마다 임베딩을 한 번 만들고, 같은 검색어의 Kiwi+BM25 순위(사례·규정 각 최대 20)를 먼저 계산한 뒤 이 Cypher를 1회 실행한다. 캐시 없음 |

| 단계 | 한글 제목 | Cypher 구간 | 입력 | 출력 |
|---|---|---|---|---|
| 벡터 | 벡터 검색 | `CALL () { … }` 안의 `db.index.vector.queryNodes`: 후보 1,000개 중 허용 원천만 남겨 종류별 상위 `$search_count` | 질문 임베딩, 종류별 허용 원천 파일 ID | 종류, 청크 ID, 벡터 순위, 유사도 |
| 키워드 | 키워드 순위 부여 | `UNION ALL`의 `UNWIND range(...)` 두 구간: 목록 순서를 순위(1부터)로 쓴다 | Python이 만든 청크 ID 순위 목록(사례·규정) | 종류, 청크 ID, 키워드 순위 |
| 결합 | 검색 순위 결합 | `max()`로 같은 청크의 두 순위를 한 행에 합치고 `CASE`로 점수 계산 | 두 순위 목록, `$rrf_c`(60) | 종류, 청크 ID, 두 순위, 유사도, RRF 점수 |
| 후보 | 상위 후보 선정 | `collect(...)[0..$fused_count]` 후 `UNWIND` | RRF 점수 목록, 개수 상수(12) | 종류별 상위 12건과 최종 순위 |

⑤ **입력 파라미터.**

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

⑥ **원본 Cypher.** 소스 문장을 **주석까지 글자 그대로** 옮겼다(7.1절에서 문자열 대조).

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

⑦ **복사 실행용 Cypher.** 질문 임베딩은 저장 청크의 임베딩으로, BM25 순위는 예시 값으로 넣었다(`CALL () {`를 `CALL (query_vector) {`로 바꿔 앞에서 읽은 벡터를 하위 쿼리에 넘긴다).

<!-- query-copy: cypher simple_project_graph select_fused_chunks fused -->
```cypher
// ============================================================================
// 조회명 : select_fused_chunks (복사 실행용)
// 값     : $vector = 저장 청크 20261211_000001:1 의 임베딩 (질문 벡터 대신)
//          $case_keyword_ids = ['20261211_000001:1', '20261211_000001:3'], $rule_keyword_ids = [] (BM25 순위 예시)
//          $case_artifact_ids = ['20261211_000017'], $rule_artifact_ids = ['20261211_000018']
//          $candidate_count = 1000, $search_count = 20, $rrf_c = 60, $fused_count = 12 (설정 상수)
//          근거: 예시 (통합 쿼리의 질문별 바인드 값은 문서에 기록하지 않았다)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (q:TCA_CHUNK {chunk_id: '20261211_000001:1'})                             // 질문 벡터 대신 쓸 저장 청크 (실측과 같은 방식)
WITH q.embedding AS query_vector                                                // 그 청크의 임베딩을 질문 벡터로 사용
// name: select_fused_chunks
// 통합 검색: 키워드(BM25 순위, Python 전달) + 벡터(코사인) 순위를 RRF 로 합쳐 종류별 상위 후보를 한 번에 낸다.
// 단계: VECTOR_SEARCH -> KEYWORD_SEARCH -> RRF_RANKING -> TOP_CANDIDATES. 결정 사례와 해석 규정을 한 문장으로 처리한다.
// RRF 점수 = 1 / ($rrf_c + 순위) 의 합이며 동점은 청크 ID 순서다. 벡터 점수는 (1 + 코사인) / 2 라서 2 * 점수 - 1 로 코사인 유사도를 되돌린다.
// 허용 원천은 벡터 후보에서 거른다. 키워드 순위는 Python 이 이미 허용 코퍼스에서 만든 목록이다.
CALL (query_vector) {
    // VECTOR_SEARCH: 인덱스 후보를 받아 허용 원천만 남기고 종류별 점수 순위를 매긴다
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
    // KEYWORD_SEARCH: 결정 사례의 BM25 순위 (목록의 순서가 순위, 1부터)
    UNWIND range(0, size(['20261211_000001:1', '20261211_000001:3']) - 1) AS i
    RETURN 'CLASSIFICATION_DECISION' AS document_kind, ['20261211_000001:1', '20261211_000001:3'][i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: 해석 규정의 BM25 순위
    UNWIND range(0, size([]) - 1) AS i
    RETURN 'CLASSIFICATION_RULE' AS document_kind, [][i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
}
// RRF_RANKING: 같은 청크의 벡터·키워드 순위를 합치고 순위 역수를 더한다
WITH document_kind, chunk_id, max(vector_rank) AS vector_rank, max(keyword_rank) AS keyword_rank, max(similarity) AS similarity
WITH document_kind, chunk_id, vector_rank, keyword_rank, similarity,
     CASE WHEN vector_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat(60) + vector_rank) END
   + CASE WHEN keyword_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat(60) + keyword_rank) END AS rrf_score
ORDER BY document_kind, rrf_score DESC, chunk_id
// TOP_CANDIDATES: 종류별 상위 $fused_count 건과 최종 순위
WITH document_kind, collect({chunk_id: chunk_id, vector_rank: vector_rank, keyword_rank: keyword_rank,
                             similarity: similarity, rrf_score: rrf_score})[0..12] AS top
UNWIND range(0, size(top) - 1) AS i
RETURN document_kind, top[i].chunk_id AS chunk_id, top[i].vector_rank AS vector_rank, top[i].keyword_rank AS keyword_rank,
       top[i].similarity AS similarity, top[i].rrf_score AS rrf_score, i + 1 AS final_rank
ORDER BY document_kind, final_rank
```

⑧ **조회 결과와 반환 컬럼.** 청크 한 건당 한 행, 종류별 최대 12행(넓힌 재검색은 최대 24행).

| 키 | 설명 |
|---|---|
| `document_kind` | 문서 종류 |
| `chunk_id` | 청크 ID |
| `vector_rank` | 벡터 순위(없으면 `null`) |
| `keyword_rank` | 키워드 순위(없으면 `null`) |
| `similarity` | 코사인 유사도(`2 × 점수 − 1`, 벡터 상위가 아니면 `null`) |
| `rrf_score` | RRF 점수 |
| `final_rank` | 종류별 최종 순위 |

실제 결과: [실측 12-19 통합 후] 44문항 × 종류 2로 기존 분리 방식(`search()`)과 비교해 **불일치 0**이다. 질문당 DB 호출 중앙값 4 → 2, 문항 합계 시간 중앙값 1,423 → 718 ms(임베딩 API·LLM 제외)([전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) 2·3절). 행 단위 결과는 문서에 싣지 않았다.

⑨ **다음 단계에 전달되는 데이터.** `fused_chunks`가 `{종류: [청크 순위 행]}`을 돌려주고 `search_fused`가 코퍼스의 청크 행과 합쳐 `ChunkHit` 목록을 만든다. 검색어가 여럿이면 Python `merge_hits`가 다시 RRF로 합친다(4.3절). 결정 사례 청크의 결정 ID는 R-5·R-7로, 앞 3건의 결정은 관계 탐색의 기본 시작 연번(4.4절)이 된다.

### 3.8 `select_decision_ids_by_entry`: 질문 연번 → 결정 ID

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-6 (조건부, R-4·R-5 뒤) |
| ② 호출 클래스·메서드 | `find_evidence` → `case_documents` → `TradeRepository.decision_ids_by_entry(policy, analysis.entry_numbers)` → `select("select_decision_ids_by_entry")` |
| ③ 조회 목적 | 질문에 적힌 고시 연번을 결정 ID로 바꾼다. 허용 원천에 결정 원문 위치가 있는 결정만 돌려준다 |
| ④ 실행 조건·시점 | 질문에 연번이 있을 때만. 없으면 쿼리 없이 빈 목록. 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 질문이 지정한 고시 연번 | `analysis.entry_numbers` | 정수 목록(예: `[563]`) |
| `$artifact_ids` | 허용된 결정 사례 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_decision_ids_by_entry ids_by_entry -->
```cypher
// ============================================================================
// 조회명 : select_decision_ids_by_entry (복사 실행용)
// 값     : $entries = [563], $artifact_ids = ['20261211_000017']
//          근거: 예시 ([기록 12-18] 질문의 연번)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (d:TCA_DECISION)                                                          // 품목분류 결정 사례
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치
      (l:TCA_LOC)                                                               // 결정 원문 위치 (문서 위치)
WHERE d.notice_entry_no IN [563]                                                // 질문이 지정한 연번
  AND l.source_artifact_id IN ['20261211_000017']                               // 허용된 원천 파일만
RETURN d.decision_id AS classification_decision_id,                             // 결정 ID
       d.notice_entry_no AS notice_entry_no                                     // 고시 연번
ORDER BY notice_entry_no                                                        // 연번 순
```

⑧ **조회 결과와 반환 컬럼.**

| 키 | 설명 |
|---|---|
| `classification_decision_id` | 결정 ID |
| `notice_entry_no` | 고시 연번 |

실제 결과: 기록 없음. [기록 12-18] 질문 "연번 563 …"이 같은 조회를 사용했으나 결과 행은 기록에 없다.

⑨ **다음 단계에 전달되는 데이터.** 결정 ID 목록. 검색 결과보다 앞에 두어 상한(`MAX_CASES = 5`, 넓힌 재검색 8, 비교 대상 수만큼 추가)까지 R-7로 넘긴다. 질문의 연번 자체(`analysis.entry_numbers`)는 관계 탐색의 시작 연번으로도 쓰인다.

### 3.9 `select_decisions`: 결정 원문과 번호 항목 통합 Cypher

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-5(비교 질문의 후보 일괄 확인), R-7(검색 근거), R-9(관계 탐색 근거). R-11에서 다시 실행 |
| ② 호출 클래스·메서드 | R-7: `find_evidence` → `case_documents` → `TradeRepository.decision_documents` → `decision_document_map` → `select("select_decisions")`. R-5: `find_evidence` → `matching_hits` → `decision_document_map`. R-9: `graph_agent` → `TradeGraphSearchService.explore` → `documents` → `decision_documents` |
| ③ 조회 목적 | 결정 ID마다 결정 메타데이터, **결정 원문**(문서 위치 노드의 `body`), **결정에 딸린 번호 항목(HS 번호)** 을 한 번에 읽는다 |
| ④ 실행 조건·시점 | R-7: 결정 ID가 하나 이상. R-5: 비교 대상이 둘 이상인 질문에서 대상마다 후보 결정 전체로 1회. R-9: 탐색 경로의 도착 결정 중 아직 근거에 없는 결정이 있을 때(탐색 종류별로 번갈아 골라 최대 `MAX_GRAPH_CASES = 4`). 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$ids` | 읽을 결정 ID | R-7 `case_documents`의 ID, R-5 대상 검색 순위의 결정 ID, R-9 탐색으로 고른 결정 ID | 문자열 목록 |
| `$artifact_ids` | 허용된 결정 사례 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH)` | 문자열 목록 |

⑥ **원본 Cypher.** 소스 문장을 **주석까지 글자 그대로** 옮겼다(7.1절에서 문자열 대조).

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_decisions decisions -->
```cypher
// ============================================================================
// 조회명 : select_decisions (복사 실행용)
// 값     : $ids = ['20261211_000376', '20261211_000024', '20261211_000178', '20261211_000187', '20261211_000409']
//          $artifact_ids = ['20261211_000017']
//          근거: 예시 (Oracle [로그 12-17] 의 결정 ID, 같은 ID 체계)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
// name: select_decisions
// 결정 사례 본문과 원천
MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
WHERE d.decision_id IN ['20261211_000376', '20261211_000024', '20261211_000178', '20261211_000187', '20261211_000409'] AND l.source_artifact_id IN ['20261211_000017']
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

⑧ **조회 결과와 반환 컬럼.** 결정 한 건당 한 행.

| 키 | 설명 |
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

실제 결과: [실측 12-19 통합 후] 44문항의 후보 결정으로 이전 방식과 비교해 **결정 상세 불일치 0**이다. 비교 질문 10건(대상 물품 20개)의 `matching_hits`는 대상당 DB 호출 평균 7.35 → **1**, 대상당 시간 중앙값 2,353 → 309 ms, **선택된 결정 20/20 일치**였다([전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) 4절). [기록 12-18](통합 전) 경로로 찾은 결정 5건(577·578·579·564·418)의 원문을 다시 읽어 `CASE:` 근거 문서가 되었다(5.4절).

⑨ **다음 단계에 전달되는 데이터.** `decision_document_map`이 결정 ID → `CASE:<연번>` 근거 문서를 만든다. R-7 결과는 `evidence`, R-9 결과는 `graph_documents`가 되어 `answer_agent`가 근거로 쓰고 `verification_agent`가 인용 ID를 대조한다. `decision.decided_hs6`는 `data_agent`의 HS 후보 풀·관세율 조회 입력과 `hs_hierarchy`의 기본 시작 코드(앞 3건 결정 HS6의 앞 4자리)가 된다. R-5에서는 Python이 원문에 대상 품명이 있는 결정을 대상당 `TARGET_TOP_K = 2`건까지 고른다.

### 3.10 `reclassification`: 재변경 후보 (1-hop, 2-hop)

관계 탐색 4종은 모두 `LIMIT $limit`(`GRAPH_PATH_LIMIT = 10`)과 `ORDER BY published_on DESC, entry_no`를 가진다. 각 행은 경로 노드가 속한 원천 파일 ID 목록 `sources`를 반환하고, Python이 허용 목록의 부분집합인지 한 번 더 확인한다. 이 확인을 위한 `TCA_EVIDENCED_BY` 통과는 **원천 파일 필터**이며 hop 수에 넣지 않는다(그림의 회색 점선). 시작 노드 선정 규칙은 4.4절에 있다.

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

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-8의 첫 번째 탐색 (조건부) |
| ② 호출 클래스·메서드 | `graph_agent` → `TradeWorkflowService.graph_work` → `TradeGraphSearchService.explore` → `parameters("reclassification", …)` → `TradeRepository.traverse("reclassification")` → `select` |
| ③ 조회 목적 | 시작 결정과 관련된 **재변경 후보 결정**을 찾는다. 같은 종전공문을 인용한 다른 결정(후보)과 원천에 기록된 후속·선행 결정(확정)을 합친다 |
| ④ 실행 조건·시점 | 질문에 "재변경, 다시 변경·바뀌, 변경 이력·후보, 바뀌·바뀐, 종전" 표현이 있고(`plan.graph`), 시작 연번이 있을 때(질문 연번, 없으면 검색 사례 앞 3건). 허용 결정 원천이 없으면 탐색 전체가 `RESTRICTED`. 관세율만 묻는 질문에서는 실행하지 않는다. 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 시작 연번 | `analysis.entry_numbers` 또는 `cases[:3]`의 연번 | 정수 목록 |
| `$decision_sources` | 허용된 결정 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

⑥ **원본 Cypher.**

<!-- query-source: cypher simple_project_graph reclassification -->
```cypher
// ============================================================================
// 조회명   : reclassification (재변경 후보 탐색)
// 목적     : 같은 종전공문을 인용한 다른 결정(후보)과 원천에 기록된 후속·선행 결정(확정)을 찾는다
// 시작점   : TCA_DECISION (notice_entry_no IN $entries)
// 탐색 관계 : TCA_CITES_PRIOR 2-hop(후보), TCA_REPLACED_BY 1-hop(확정, 방향 무관)
// 입력     : $entries, $decision_sources, $limit
// 반환     : 시작 연번·공표일, 연결 경로 이름, 공통 종전공문, 도착 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: reclassification)
// ============================================================================
MATCH (a:TCA_DECISION)                                                          // 시작 결정 (품목분류 결정 사례)
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (la:TCA_LOC)                                                              // 시작 결정의 원문 위치 (문서 위치)
WHERE a.notice_entry_no IN $entries                                             // 시작 연번
  AND la.source_artifact_id IN $decision_sources                                // 허용된 결정 원천 파일만
CALL (a) {                                                                      // 시작 결정마다 관련 결정을 찾는 서브쿼리
    MATCH (a)                                                                   // 시작 결정
          -[:TCA_CITES_PRIOR]->                                                 // [1-hop] 결정 → 종전공문 (인용)
          (p:TCA_PRIOR_REF)                                                     // 종전공문 번호
          <-[:TCA_CITES_PRIOR]-                                                 // [2-hop] 종전공문 ← 다른 결정 (같은 종전공문 인용)
          (b:TCA_DECISION)                                                      // 같은 종전공문을 인용한 결정 (재변경 후보)
    WHERE b <> a                                                                // 시작 결정 자신은 제외
    RETURN b,                                                                   // 도착 결정
           'TCA_CITES_PRIOR' AS via,                                            // 연결 경로 이름 (후보)
           collect(DISTINCT p.ref_key) AS shared                                // 공통 종전공문 번호 목록
    UNION
    MATCH (a)                                                                   // 시작 결정
          -[r:TCA_REPLACED_BY]-                                                 // [1-hop] 결정 ↔ 결정 (원천에 기록된 후속·선행, 방향 무관)
          (b:TCA_DECISION)                                                      // 후속 또는 선행 결정 (확정)
    RETURN b,                                                                   // 도착 결정
           CASE WHEN startNode(r) = a
                THEN 'TCA_REPLACED_BY'                                          // 시작 결정이 이전 결정이면 후속 결정
                ELSE 'TCA_REPLACES' END AS via,                                 // 반대 방향이면 선행 결정
           [] AS shared                                                         // 공통 종전공문 없음
}
MATCH (b)                                                                       // 도착 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 도착 결정의 원문 위치
WHERE lb.source_artifact_id IN $decision_sources                                // 허용된 결정 원천 파일만
RETURN a.notice_entry_no AS start_entry, a.published_on AS start_date, via,     // 시작 연번, 시작 공표일, 경로 이름
       shared, b.decision_id AS decision_id, b.notice_entry_no AS entry_no,     // 공통 종전공문, 도착 결정 ID, 도착 연번
       b.published_on AS published_on,                                          // 도착 공표일
       [la.source_artifact_id, lb.source_artifact_id] AS sources                // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT $limit                                                                    // 최대 경로 수 (10)
```

처리 순서: (1) 시작 연번의 결정을 찾고 원천 파일이 허용된 것만 남긴다. (2) `CALL` 서브쿼리에서 두 경로를 `UNION`한다: 종전공문을 거쳐(2-hop) 같은 종전공문을 인용한 결정, 또는 `TCA_REPLACED_BY`로 직접(1-hop) 이어진 결정. (3) 도착 결정의 원천 파일도 허용 목록인지 확인한다. (4) 공표일 최신순, 최대 10경로만 돌려준다.

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph reclassification reclassification -->
```cypher
// ============================================================================
// 조회명 : reclassification (복사 실행용)
// 값     : $entries = [617], $decision_sources = ['20261211_000017'], $limit = 10
//          근거: 연번은 [기록 12-18] 질문, 원천은 [실측 12-19] 값
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (a:TCA_DECISION)                                                          // 시작 결정 (품목분류 결정 사례)
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (la:TCA_LOC)                                                              // 시작 결정의 원문 위치 (문서 위치)
WHERE a.notice_entry_no IN [617]                                                // 시작 연번
  AND la.source_artifact_id IN ['20261211_000017']                              // 허용된 결정 원천 파일만
CALL (a) {                                                                      // 시작 결정마다 관련 결정을 찾는 서브쿼리
    MATCH (a)                                                                   // 시작 결정
          -[:TCA_CITES_PRIOR]->                                                 // [1-hop] 결정 → 종전공문 (인용)
          (p:TCA_PRIOR_REF)                                                     // 종전공문 번호
          <-[:TCA_CITES_PRIOR]-                                                 // [2-hop] 종전공문 ← 다른 결정 (같은 종전공문 인용)
          (b:TCA_DECISION)                                                      // 같은 종전공문을 인용한 결정 (재변경 후보)
    WHERE b <> a                                                                // 시작 결정 자신은 제외
    RETURN b,                                                                   // 도착 결정
           'TCA_CITES_PRIOR' AS via,                                            // 연결 경로 이름 (후보)
           collect(DISTINCT p.ref_key) AS shared                                // 공통 종전공문 번호 목록
    UNION
    MATCH (a)                                                                   // 시작 결정
          -[r:TCA_REPLACED_BY]-                                                 // [1-hop] 결정 ↔ 결정 (원천에 기록된 후속·선행, 방향 무관)
          (b:TCA_DECISION)                                                      // 후속 또는 선행 결정 (확정)
    RETURN b,                                                                   // 도착 결정
           CASE WHEN startNode(r) = a
                THEN 'TCA_REPLACED_BY'                                          // 시작 결정이 이전 결정이면 후속 결정
                ELSE 'TCA_REPLACES' END AS via,                                 // 반대 방향이면 선행 결정
           [] AS shared                                                         // 공통 종전공문 없음
}
MATCH (b)                                                                       // 도착 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 도착 결정의 원문 위치
WHERE lb.source_artifact_id IN ['20261211_000017']                              // 허용된 결정 원천 파일만
RETURN a.notice_entry_no AS start_entry, a.published_on AS start_date, via,     // 시작 연번, 시작 공표일, 경로 이름
       shared, b.decision_id AS decision_id, b.notice_entry_no AS entry_no,     // 공통 종전공문, 도착 결정 ID, 도착 연번
       b.published_on AS published_on,                                          // 도착 공표일
       [la.source_artifact_id, lb.source_artifact_id] AS sources                // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT 10                                                                        // 최대 경로 수 (10)
```

⑧ **조회 결과와 반환 컬럼.** 경로 한 건당 한 행.

| 키 | 설명 |
|---|---|
| `start_entry`, `start_date` | 시작 연번, 시작 공표일 |
| `via` | 연결 경로 이름. `TCA_CITES_PRIOR`이면 **재변경 후보**(`confirmed = False`, 확정된 법적 변경 이력이 아님), `TCA_REPLACED_BY`·`TCA_REPLACES`이면 원천에 기록된 후속·선행 결정으로 **확정** |
| `shared` | 공통 종전공문 번호 목록 |
| `decision_id`, `entry_no`, `published_on` | 도착 결정 ID·연번·공표일 |
| `sources` | 경로가 닿은 원천 파일 ID(Python이 허용 목록의 부분집합인지 재확인) |

실제 결과: [기록 12-18] 질문 "연번 617 캐러멜 팝콘 결정과 같은 종전 고시를 인용한 다른 결정 사례가 있나요?"(시작 `[617]`)에서 **0건**이었다. 617이 인용한 종전공문(`품목분류2과-14925`, `-7296`)을 인용한 다른 결정과 후속 결정 기록이 없었기 때문이다(5.1절, 7.3절).

⑨ **다음 단계에 전달되는 데이터.** `TradeGraphSearchService.path()`가 경로 텍스트(`(결정 617)-[TCA_CITES_PRIOR]->(종전공문 …)<-…`)와 관계 설명, 확정 여부를 만든다. 도착 결정은 R-9로 원문을 다시 읽어 `CASE:` 근거가 되고, 근거가 된 경로의 관계 설명이 답변 프롬프트에 함께 들어간다. 후보 경로는 확정처럼 답하지 않도록 답변 지시와 `verification_agent`가 제한한다.

### 3.11 `same_hs6`: 같은 HS 6자리로 결정된 다른 사례 (4-hop)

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
| ① 실행 순서 | R-8의 두 번째 탐색 (조건부) |
| ② 호출 클래스·메서드 | `graph_agent` → `TradeGraphSearchService.explore` → `parameters("same_hs6", …)` → `TradeRepository.traverse("same_hs6")` → `select` |
| ③ 조회 목적 | 시작 결정과 **같은 HS 6자리로 결정된 다른 결정**을 찾는다 |
| ④ 실행 조건·시점 | 질문에 "같은·동일한 번호·코드·HS·세번·소호, 비슷한·유사한·다른 결정·사례" 표현이 있고 시작 연번이 있을 때. 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$entries` | 시작 연번 | `analysis.entry_numbers` 또는 `cases[:3]`의 연번 | 정수 목록 |
| `$decision_sources` | 허용된 결정 원천 파일 ID | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

역할 `cd_role_cd = 'DECIDED'`(결정된 번호)인 품목만 잇고 변경 전(`PREVIOUS`) 번호는 잇지 않는다.

⑥ **원본 Cypher.**

<!-- query-source: cypher simple_project_graph same_hs6 -->
```cypher
// ============================================================================
// 조회명   : same_hs6 (같은 HS 6자리로 결정된 다른 사례)
// 목적     : 시작 결정이 결정된 HS6와 같은 HS6로 결정된 다른 결정을 찾는다
// 시작점   : TCA_DECISION (notice_entry_no IN $entries)
// 탐색 관계 : TCA_HAS_ITEM → TCA_IN_HS6 → (HS6) ← TCA_IN_HS6 ← TCA_HAS_ITEM, 4-hop
// 입력     : $entries, $decision_sources, $limit
// 반환     : 시작 연번, HS6, 시작·도착 품목 키, 도착 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: same_hs6)
// ============================================================================
MATCH (a:TCA_DECISION)                                                          // 시작 결정 (품목분류 결정 사례)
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

처리 순서: (1) 시작 결정에서 `DECIDED` 품목 → HS6까지 두 관계를 따라간다. (2) 같은 HS6에서 거꾸로 다른 결정의 `DECIDED` 품목 → 결정까지 두 관계를 따라간다(합계 **4-hop**). (3) 시작·도착 결정의 원천 파일이 허용 목록인지 확인한다. (4) 공표일 최신순, 최대 10경로만 돌려준다.

⑦ **복사 실행용 Cypher.** [실측 12-19]의 실제 값이다.

<!-- query-copy: cypher simple_project_graph same_hs6 same_hs6 -->
```cypher
// ============================================================================
// 조회명 : same_hs6 (복사 실행용)
// 값     : $entries = [563], $decision_sources = ['20261211_000017'], $limit = 10
//          근거: [실측 12-19] 실제 바인드 값 (결과 5행)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (a:TCA_DECISION)                                                          // 시작 결정 (품목분류 결정 사례)
      -[:TCA_HAS_ITEM]->                                                        // [1-hop] 결정 → 결정 품목
      (i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})                             // 시작 결정의 결정 품목 (DECIDED만)
      -[:TCA_IN_HS6]->                                                          // [2-hop] 품목 → HS 6자리
      (h:TCA_HS6)                                                               // HS 6자리 (두 결정이 만나는 노드)
      <-[:TCA_IN_HS6]-                                                          // [3-hop] HS 6자리 ← 다른 결정의 품목
      (j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})                             // 다른 결정의 결정 품목 (DECIDED만)
      <-[:TCA_HAS_ITEM]-                                                        // [4-hop] 품목 ← 그 결정
      (b:TCA_DECISION)                                                          // 같은 HS6로 결정된 다른 결정
WHERE a.notice_entry_no IN [563]                                                // 시작 연번
  AND b <> a                                                                    // 시작 결정 자신은 제외
MATCH (a)                                                                       // 시작 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (la:TCA_LOC)                                                              // 시작 결정의 원문 위치
MATCH (b)                                                                       // 도착 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 도착 결정의 원문 위치
WHERE la.source_artifact_id IN ['20261211_000017']                              // 허용된 결정 원천 파일만
  AND lb.source_artifact_id IN ['20261211_000017']
RETURN a.notice_entry_no AS start_entry, h.hs6_code AS hs6,                     // 시작 연번, 공통 HS6
       i.item_key AS start_item, j.item_key AS item,                            // 시작 품목 키, 도착 품목 키
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no,             // 도착 결정 ID, 도착 연번
       b.published_on AS published_on,                                          // 도착 공표일
       [la.source_artifact_id, lb.source_artifact_id] AS sources                // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT 10                                                                        // 최대 경로 수 (10)
```

⑧ **조회 결과와 반환 컬럼.** 경로 한 건당 한 행. 모두 확정 관계다.

| 키 | 설명 |
|---|---|
| `start_entry` | 시작 연번 |
| `hs6` | 두 결정이 공유한 HS 6자리 |
| `start_item`, `item` | 시작·도착 품목 키(`연번:품목순번`) |
| `decision_id`, `entry_no`, `published_on` | 도착 결정 ID·연번·공표일 |
| `sources` | 경로가 닿은 원천 파일 ID |

실제 결과: [기록 12-18] "연번 563 … 같은 번호로 결정된 다른 결정 사례가 있나요?"(시작 `[563]`, 그 질문의 Cypher 호출 10회): 경로 5개 — 연번 577·578·579(2024-05-29), 564(2024-04-11), 418(2020-12-30), 모두 HS6 700719. [실측 12-19] 같은 5건, 약 0.3~0.5초(5.2절, 5.4절).

⑨ **다음 단계에 전달되는 데이터.** 경로 텍스트(`(결정 563)-[TCA_HAS_ITEM]->(563:2)-[TCA_IN_HS6]->(HS6 700719)<-…`)와 관계 설명("연번 577 도 연번 563 와 같은 HS 700719 로 결정됐다"). 도착 결정은 R-9로 원문을 다시 읽어 `CASE:` 근거가 된다.

### 3.12 `same_rule`: 같은 통칙·주를 인용한 결정 (1-hop 또는 2-hop)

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
| ① 실행 순서 | R-8의 세 번째 탐색 (조건부) |
| ② 호출 클래스·메서드 | `graph_agent` → `TradeGraphSearchService.explore` → `parameters("same_rule", …)` → `TradeRepository.traverse("same_rule")` → `select` |
| ③ 조회 목적 | 같은 통칙·주(해석 규정)를 **인용한 결정**을 찾는다 |
| ④ 실행 조건·시점 | 질문에 "같은·동일한 통칙·주, 통칙·주를 인용·적용·근거로 한 결정·사례" 표현이 있고, 허용된 규정 원천이 있으며, 질문에 적힌 규정 위치나 시작 연번 중 하나가 있을 때. 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$rule_sources` | 허용된 규정 원천 파일 ID | `policy.allowed(RULE_DOC, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$locators` | 질문에 적힌 규정 위치 | `cited_rules(question)`의 단위 이름 | 문자열 목록(예: `["해석에 관한 통칙 제3호"]`) |
| `$entries` | 시작 연번 | 질문에 규정이 있으면 빈 목록, 없으면 시작 연번 | 정수 목록 |
| `$decision_sources` | 허용된 결정 원천 | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

⑥ **원본 Cypher.**

<!-- query-source: cypher simple_project_graph same_rule -->
```cypher
// ============================================================================
// 조회명   : same_rule (같은 통칙·주를 인용한 결정)
// 목적     : 질문이 지정한 규정, 또는 시작 결정이 인용한 규정을 인용한 다른 결정을 찾는다
// 시작점   : TCA_RULE (질문의 규정 위치) 또는 TCA_DECISION이 인용한 TCA_RULE
// 탐색 관계 : TCA_CITES_RULE (규정 시작 1-hop, 결정 시작 2-hop)
// 입력     : $rule_sources, $locators, $entries, $decision_sources, $limit
// 반환     : 규정 키·위치 표기, 도착 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: same_rule)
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

처리 순서: (1) 허용 원천의 규정 위치 중 질문이 적은 위치이거나 시작 결정이 인용한 규정을 시작 노드로 정한다. (2) 그 규정을 인용한 결정(`TCA_CITES_RULE`)을 찾는다. (3) 도착 결정의 원천 파일이 허용 목록인지 확인하고 시작 결정은 뺀다. (4) 공표일 최신순, 최대 10경로만 돌려준다. 그림의 실선은 질문이 규정을 직접 적은 경우(시작이 규정이라 **1-hop**), 점선은 규정을 적지 않아 시작 결정의 인용에서 규정을 찾는 경우(`EXISTS` 조건에서 1개, 결과 결정까지 1개로 **2-hop**)다.

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph same_rule same_rule -->
```cypher
// ============================================================================
// 조회명 : same_rule (복사 실행용)
// 값     : $rule_sources = ['20261211_000018'] (예시), $locators = ['해석에 관한 통칙 제3호'], $entries = []
//          $decision_sources = ['20261211_000017'], $limit = 10
//          근거: locators·entries 는 [기록 12-18] 값
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (r:TCA_RULE)                                                              // 해석 규정 위치 (통칙·주)
WHERE r.source_artifact_id IN ['20261211_000018']                               // 허용된 규정 원천 파일만
  AND (r.source_locator IN ['해석에 관한 통칙 제3호']                                    // 질문에 적힌 규정 위치이거나
       OR EXISTS {                                                              // 또는 시작 결정이 인용한 규정
              MATCH (s:TCA_DECISION)                                            // 시작 결정
                    -[:TCA_CITES_RULE]->                                        // 결정 → 규정 (인용)
                    (r)                                                         // 같은 규정
              WHERE s.notice_entry_no IN [] })                                  // 시작 연번
MATCH (r)                                                                       // 같은 규정
      <-[:TCA_CITES_RULE]-                                                      // 규정 ← 다른 결정 (인용)
      (b:TCA_DECISION)                                                          // 그 규정을 인용한 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 도착 결정의 원문 위치
WHERE lb.source_artifact_id IN ['20261211_000017']                              // 허용된 결정 원천 파일만
  AND NOT b.notice_entry_no IN []                                               // 시작 결정 자신은 제외
RETURN r.location_key AS rule_key, r.source_locator AS rule,                    // 규정 위치 키, 규정 위치 표기
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no,             // 도착 결정 ID, 도착 연번
       b.published_on AS published_on,                                          // 도착 공표일
       [r.source_artifact_id, lb.source_artifact_id] AS sources                 // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT 10                                                                        // 최대 경로 수 (10)
```

⑧ **조회 결과와 반환 컬럼.** 규정 한 건 × 결정 한 건당 한 행. 모두 확정 관계다.

| 키 | 설명 |
|---|---|
| `rule_key`, `rule` | 규정 위치 키, 규정 위치 표기 |
| `decision_id`, `entry_no`, `published_on` | 도착 결정 ID·연번·공표일 |
| `sources` | 규정·결정의 원천 파일 ID |

실제 결과: [기록 12-18] "해석에 관한 통칙 제3호를 인용한 결정 사례에는 어떤 것이 있나요?"(`locators = ["해석에 관한 통칙 제3호"]`, `entries = []`): 경로 6개 — 연번 634(2025-08-13), 585(2024-07-29), 565(2024-04-11), 548(2023-12-05), 467(2022-02-24), 15(2003-10-07). 규정 위치 키는 `20261211_000002:3`이다(5.1절).

⑨ **다음 단계에 전달되는 데이터.** 경로 텍스트(`(규정 … 20261211_000002:3)<-[TCA_CITES_RULE]-(결정 634)`)와 관계 설명. 도착 결정은 R-9로 원문을 다시 읽어 근거가 된다.

### 3.13 `hs_hierarchy`: HS 계층 아래에서 결정된 사례 (가변 + 2, 최대 8-hop)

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

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-8의 네 번째 탐색 (조건부) |
| ② 호출 클래스·메서드 | `graph_agent` → `TradeGraphSearchService.explore` → `parameters("hs_hierarchy", …)` → `TradeRepository.traverse("hs_hierarchy")` → `select` |
| ③ 조회 목적 | 시작 HS 코드 **아래 하위 코드**(호 → 소호 → 세번)로 결정된 사례를 찾는다 |
| ④ 실행 조건·시점 | 질문에 "하위, 상위 호·번호·코드, 계층, 호에 속, 아래의 번호·세번·코드, 세분" 표현이 있고 시작 코드와 허용 코드 원천이 있을 때. 관세율만 묻는 질문은 HS 코드가 질문에 있을 때만 이 탐색을 허용한다. 캐시 없음 |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$codes` | 시작 코드 | 질문의 `analysis.hs_codes`, 없으면 앞 3건 결정 HS6의 앞 4자리 | 문자열 목록(예: `["7007"]`) |
| `$code_sources` | 허용된 코드 원천 파일 ID | `policy.allowed(HS_CODE, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$decision_sources` | 허용된 결정 원천 | `policy.allowed(CLSF_DECISION, RAG_PATH, GRAPH_PATH)` | 문자열 목록 |
| `$limit` | 최대 경로 수 | `GRAPH_PATH_LIMIT` | 10 |

⑥ **원본 Cypher.**

<!-- query-source: cypher simple_project_graph hs_hierarchy -->
```cypher
// ============================================================================
// 조회명   : hs_hierarchy (HS 계층 아래에서 결정된 사례)
// 목적     : 시작 HS 코드와 그 하위 코드(최대 6단계)로 결정된 결정 사례를 찾는다
// 시작점   : TCA_HS_CODE (scheme_cd = 'KOREAN_HSK', hs_code IN $codes)
// 탐색 관계 : TCA_PARENT_OF*0..6 (가변 길이), TCA_DECIDED_AS, TCA_HAS_ITEM — 2~8-hop
// 입력     : $codes, $code_sources, $decision_sources, $limit
// 반환     : 코드 경로, 도착 코드 품명, 결정 품목 키, 결정 ID·연번·공표일, 원천 파일 목록
// 구분     : 현재 구현 [소스] simple_project_graph/repository/trade_repository.cypher (name: hs_hierarchy)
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

처리 순서: (1) 질문의 HS 코드와 같은 시작 코드를 찾는다. (2) `TCA_PARENT_OF*0..6`으로 하위 코드까지 내려가며 경로의 **모든 노드**가 허용 원천인지 확인한다. (3) 도착 코드로 결정된 품목(`TCA_DECIDED_AS`)과 그 결정(`TCA_HAS_ITEM`)을 찾는다. (4) 결정의 원천 파일이 허용 목록인지 확인하고 공표일 최신순 최대 10경로만 돌려준다.

- `TCA_PARENT_OF*0..6`은 **가변 길이** 관계 탐색이다. 0이면 시작 코드 자신에서 바로 결정을 찾고, 최대 6단계까지 하위 코드로 내려간다. 실제 hop 수는 `(내려간 단계 수) + 2`(`TCA_DECIDED_AS`, `TCA_HAS_ITEM`)이며 이 문장이 가질 수 있는 최대는 8이다.
- 그림은 [기록 12-18]의 연번 646 경로다. 코드 `7007`(4자리) → `70071`(5자리) → `700711`(6자리) → `7007111000`(10자리)로 3단계를 내려간 뒤 2단계로 결정에 닿으므로 **5-hop**이다.

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph hs_hierarchy hs_hierarchy -->
```cypher
// ============================================================================
// 조회명 : hs_hierarchy (복사 실행용)
// 값     : $codes = ['7007'], $code_sources = ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
//          $decision_sources = ['20261211_000017'], $limit = 10
//          근거: 시작 코드는 [기록 12-18] 질문, 원천은 [실측 12-19] 값
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})                               // 시작 코드 (한국 HSK 체계의 HS 코드)
WHERE top.hs_code IN ['7007']                                                   // 질문의 HS 코드
  AND top.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] // 허용된 코드 원천 파일만
MATCH path = (top)                                                              // 시작 코드에서 출발하는 경로
             -[:TCA_PARENT_OF*0..6]->                                           // 상위 → 하위 코드, 0~6단계 (가변 길이)
             (c:TCA_HS_CODE)                                                    // 도착 코드 (0단계이면 시작 코드 자신)
WHERE all(n IN nodes(path)
          WHERE n.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']) // 경로의 모든 코드가 허용 원천이어야 함
MATCH (c)                                                                       // 도착 코드
      <-[:TCA_DECIDED_AS]-                                                      // 코드 ← 결정 품목 (결정된 코드)
      (i:TCA_DECISION_ITEM)                                                     // 그 코드로 결정된 품목
      <-[:TCA_HAS_ITEM]-                                                        // 품목 ← 결정
      (b:TCA_DECISION)                                                          // 그 품목을 가진 결정
      -[:TCA_EVIDENCED_BY]->                                                    // 결정 → 결정 원문 위치 (원천 파일 확인용, hop 아님)
      (lb:TCA_LOC)                                                              // 결정의 원문 위치
WHERE lb.source_artifact_id IN ['20261211_000017']                              // 허용된 결정 원천 파일만
RETURN [n IN nodes(path) | n.hs_code] AS codes,                                 // 내려간 코드 경로 (예: 7007 → 70071 → …)
       c.nm_ko AS name, i.item_key AS item,                                     // 도착 코드 품명, 결정 품목 키
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no,             // 결정 ID, 연번
       b.published_on AS published_on,                                          // 공표일
       [n IN nodes(path) | n.source_artifact_id]
           + [lb.source_artifact_id] AS sources                                 // 경로가 닿은 원천 파일 ID (정책 재확인용)
ORDER BY published_on DESC, entry_no                                            // 최신 공표일, 연번 순
LIMIT 10                                                                        // 최대 경로 수 (10)
```

⑧ **조회 결과와 반환 컬럼.** 경로 한 건당 한 행. 모두 확정 관계다.

| 키 | 설명 |
|---|---|
| `codes` | 시작 코드부터 도착 코드까지의 계층 경로(예: `7007 → 70071 → …`) |
| `name` | 도착 코드 품명 |
| `item` | 결정 품목 키 |
| `decision_id`, `entry_no`, `published_on` | 결정 ID·연번·공표일 |
| `sources` | 경로의 모든 코드와 결정 위치의 원천 파일 ID |

실제 결과: [기록 12-18] "HS 7007 아래 하위 번호로 결정된 사례를 알려 주세요."(시작 `7007`): 결정 8건이 근거가 되었고 기대 집합과 일치했다(563·564·577·578·579·620·646·418). 연번 646·620은 `7007 → 70071 → 700711 → 7007111000`, 577·578·579·563·564는 `7007 → 70071 → 700719 → 7007191000`을 거친 **5-hop**이다(5.1절).

⑨ **다음 단계에 전달되는 데이터.** 경로 텍스트(`(HS 7007)-[TCA_PARENT_OF]->…<-[TCA_DECIDED_AS]-(품목)<-[TCA_HAS_ITEM]-(결정 646)`)와 관계 설명. 도착 결정은 R-9로 원문을 다시 읽어 근거가 된다.

### 3.14 `select_rate_codes`: 관세율 JSON 읽기

관세율은 **Cypher가 JSON 문자열을 읽고, Python이 JSON을 풀어 날짜·조건을 판정**한다. Cypher 안에서 날짜·협정 조건을 거르지 않는다(Oracle `select_rates`와 역할이 다르다).

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-2(조건부, 직접 관세율 질문의 품명 확인), R-10(조건부, `data_agent`) |
| ② 호출 클래스·메서드 | R-10: `data_agent` → `TradeWorkflowService.data_work` → `TradeSearchService.tariffs` → `read_rates` → `TradeRepository.rates_for` → (`tariff_artifacts` 뒤) `select("select_rate_codes")`. R-2: `direct_analysis` → `is_official_name` → `read_rates` → 같은 경로 |
| ③ 조회 목적 | 요청한 관세 영역·HS 6자리의 세율 묶음을 **JSON 속성 그대로** 읽어 온다 |
| ④ 실행 조건·시점 | `plan.tariff`이고 수입국·HS 대상(최대 4개)이 있으며 제한되지 않은 영역이 있을 때. 허용 원천이 없으면 쿼리를 실행하지 않고 빈 결과. 캐시: 요청 안의 `_last_rates` |

⑤ **입력 파라미터.**

| 파라미터 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `$territories` | 수입 관세 영역 | `list(territories)` | `["KOR"]` |
| `$hs6_codes` | HS 6자리 | `list(dict.fromkeys(hs6_codes))` | 예: `["330499"]` |
| `$artifact_ids` | 정책이 기준일에 허용한 세율 원천 | 3.6 결과 → `policy.tariff_sources(원천, 기준일)[0]` | 문자열 목록 |
| `$name_ids` | 품명 허용 원천 | `policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)` | 문자열 목록 |

⑥ **원본 Cypher.**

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

⑦ **복사 실행용 Cypher.**

<!-- query-copy: cypher simple_project_graph select_rate_codes rate_codes -->
```cypher
// ============================================================================
// 조회명 : select_rate_codes (복사 실행용)
// 값     : $territories = ['KOR'], $hs6_codes = ['330499']
//          $artifact_ids = ['20261211_000005'] (Oracle [로그 12-17] 의 한국 관세율 원천, Neo4j 값은 기록 없음)
//          $name_ids = ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] ([실측 12-19] code_sources 값)
//          근거: 예시 (실측 124행과 같은 조건)
// 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
// ============================================================================
MATCH (s:TCA_TARIFF_SET)                                                        // 영역별 관세율 묶음
WHERE s.territory_cd IN ['KOR']                                                 // 요청한 수입 관세 영역
  AND s.source_artifact_id IN ['20261211_000005']                               // 정책이 기준일에 허용한 세율 원천만
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})                    // 그 묶음의 국가 세번 (속성으로 매칭)
      -[:TCA_IN_HS6]->                                                          // [1-hop] 세번 → HS 6자리
      (h:TCA_HS6)                                                               // HS 6자리
WHERE h.hs6_code IN ['330499']                                                  // 요청한 HS 6자리
MATCH (a:TCA_ARTIFACT {source_artifact_id: s.source_artifact_id})               // 원천 파일
      -[:TCA_FROM_SOURCE]->                                                     // [1-hop] 원천 파일 → 출처
      (src:TCA_SOURCE)                                                          // 데이터 출처·이용 조건
OPTIONAL MATCH (t)                                                              // 세번
               -[:TCA_RATE_FOR]->                                               // [1-hop, 선택] 세번 → 품명 노드
               (c:TCA_HS_CODE)                                                  // HS 코드와 품명
WHERE c.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'] // 허용된 품명 원천만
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

아래는 기존 문서 5.1절에 있던 **발췌 예시**(처음 두 `MATCH`와 반환 속성 일부)를 그대로 보존한 것이다.

<!-- query-example: cypher simple_project_graph select_rate_codes_excerpt -->
```cypher
// ============================================================================
// 조회명   : select_rate_codes (발췌: 처음 두 MATCH와 반환 속성 일부)
// 목적     : 한국 수입, HS6 330499의 세번 노드와 세율 JSON을 읽는다
// 시작점   : TCA_TARIFF_SET (territory_cd = 'KOR')
// 탐색 관계 : TCA_IN_HS6 (1-hop, 값을 읽는 매칭)
// 입력     : $territories = ["KOR"], $hs6_codes = ["330499"], $artifact_ids (정책 판정 결과)
// 반환     : (발췌이므로 전체는 4.7절 참조)
// 구분     : 예시 [미실행 기록 아님]
// ============================================================================
MATCH (s:TCA_TARIFF_SET)                                                        // 영역별 관세율 묶음
WHERE s.territory_cd IN ["KOR"]                                                 // 수입 관세 영역: 한국
  AND s.source_artifact_id IN $artifact_ids                                     // 정책이 기준일에 허용한 세율 원천
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})                    // 그 묶음의 국가 세번
      -[:TCA_IN_HS6]->                                                          // [1-hop] 세번 → HS 6자리
      (h:TCA_HS6)                                                               // HS 6자리
WHERE h.hs6_code IN ["330499"]                                                  // 요청한 HS 6자리
// ... (원천·품명 MATCH 생략)
RETURN t.rates_json AS rates_json                                               // 세번 노드의 세율 항목 JSON (그 밖의 반환 속성 생략)
```

⑧ **조회 결과와 반환 컬럼.** 세번 한 건당 한 행.

| 키 | 설명 |
|---|---|
| `territory_code`, `hs6_code` | 관세 영역 코드, HS 6자리 |
| `hs_code` | 국가 세번 |
| `rates_json` | 세번 노드의 세율 항목 배열(JSON 문자열). 항목 키: `tariff_entry_id`, `hs6_cd`, `national_cd_raw`, `rate_kind_cd`, `agreement_label`, `origin_country_cd`, `origin_condition`, `usage_cd`, `rate_form_cd`, `combine_rule_cd`, `rate_expression`, `valid_start_date`, `valid_end_date`, `basis_raw`, `note_text`, `sheet_no`, `row_no`와 구성 요소 배열 `components`(`component_no`, `component_kind`, `rate_percent`, `unit_amt`, `currency_cd`, `qty_unit`, `condition_text`) |
| `code_names_json` | 세율 구분·용도 부호의 이름표 JSON |
| `entry_constants_json`, `component_constants_json` | 모든 항목·구성 요소에 같은 값을 한 번만 저장한 상수 JSON |
| `source_artifact_id`, `file_name`, `source_as_of`, `source_key` | 원천 파일 ID·파일명·기준일, 출처 키 |
| `name_ko`, `name_en` | 품명(품명 원천이 허용될 때만) |

실제 결과: [기록 12-18] HS 330499 한국 수입: 세번 4개(3304991000·3304992000·3304993000·3304999000)를 읽어 표시 행 124(29 + 31 + 32 + 32). [실측 12-19] 124행, 약 1.2초이며 Oracle `select_rates`와 행 수·세번별 분포가 같다(5.3절).

⑨ **다음 단계에 전달되는 데이터.** `rates_for`가 JSON을 풀어 유효기간·협정 조건을 판정한 세율 행 `{(영역, HS6): [세율 행]}`을 만들고(4.5절), `tariff_document()`가 `TARIFF:KOR:<HS6>` 근거 문서를 만든다. `answer_agent`가 표로 보여 준다.

### 3.15 실행 경로에 없는 비교용 문장

Cypher 파일에는 분리 방식 문장 두 개가 남아 있으나 **질문 처리 경로에서 실행되지 않는다** [소스].

| 문장 | 남아 있는 이유 | 호출하는 코드 |
|---|---|---|
| `select_chunks_by_vector` | 통합 전후 동등성 비교용. 종류별 벡터 인덱스 상위 N개 | `TradeSearchService.search()` → `search_chunks_by_vector` (질문 처리 경로의 `find_evidence`는 `search_fused`만 호출) |
| `select_decision_items` | 통합 전 번호 항목 조회 | 저장소의 조회 메서드가 이 문장을 호출하지 않는다(`decision_document_map`은 `items`를 쓴다) |

두 문장의 전체 Cypher·파라미터·반환 키는 같은 문장을 실제로 실행하는 기본형 [simple_graph 상세설계 3.7절](simple_graph_데이터_조회_상세설계.md#37-select_chunks_by_vector-코사인-벡터-검색)·[3.10절](simple_graph_데이터_조회_상세설계.md#310-select_decision_items-결정-품목hs-번호)에 있다.

## 4. Python 처리와 데이터 전달

### 4.1 이용 정책 필터와 파라미터

| Cypher | 파라미터 | 의미 |
|---|---|---|
| `select_usage_policy` | (없음) | `TCA_ARTIFACT -HAS_USAGE→ TCA_USAGE`와 `-FROM_SOURCE→ TCA_SOURCE`로 원천 파일별 사용 판정과 허용 여부 4종을 읽고, Python `DataUsagePolicy`가 허용 원천 목록을 만든다 |
| `select_tariff_artifacts` | `$territories` | 영역별 세율 원천 |
| `select_chunks` | `$case_ids`, `$rule_ids` | 검색 허용 청크(BM25 입력) |
| `select_fused_chunks` | `$vector`, `$candidate_count` 1000, `$case_artifact_ids`, `$rule_artifact_ids`, `$case_keyword_ids`, `$rule_keyword_ids`, `$search_count` 20, `$rrf_c` 60, `$fused_count` 12 | 벡터 검색·RRF·상위 후보 |
| `select_decision_ids_by_entry` | `$entries`, `$artifact_ids` | 질문의 연번 → 결정 ID |
| `select_decisions` | `$ids`, `$artifact_ids` | 결정 원문·번호 항목(`substring(l.body, 0, 32000)`, `collect`) |
| `select_hs_headings` | `$as_of_date`, `$artifact_ids` | 기준일에 유효한 한국 HSK 판본의 6자리·4자리 품명 |
| `select_rate_codes` | `$territories`, `$hs6_codes`, `$artifact_ids`, `$name_ids` | 관세율 JSON |
| 관계 탐색 4종 | `$entries`·`$codes`·`$locators`, `$decision_sources`·`$rule_sources`·`$code_sources`, `$limit` | 관계 탐색 |

원천 파일 ID는 Oracle과 같은 체계다(예: `20261211_000005`). 관계 탐색의 허용 원천은 `RAG_PATH`와 `GRAPH_PATH`가 모두 허용된 원천이다(`allowed_sources`). [실측 12-19]에서 `decision_sources`는 `["20261211_000017"]`, `code_sources`는 `["20261211_000001","20261211_000002","20261211_000008","20261211_000011"]`이었다.

### 4.2 키워드 BM25 [소스]

| 항목 | 내용 |
|---|---|
| 실행 위치 | **Python 메모리**(`Corpus`, [소스](../../simple_project_graph/service/trade_search_service.py)). Neo4j는 색인 입력만 주고, Python이 만든 순위를 통합 Cypher가 받는다 |
| 대상 1: 청크 | `select_chunks`가 읽은 청크 887행. `unit_locator` + `chunk_body`를 이어 붙여 한 건으로 쓴다. 결정 사례와 해석 규정을 `document_kind`로 나눠 검색한다 |
| 대상 2: 품명 | `select_hs_headings`가 읽은 HS6. 한 건은 `heading_name_ko` + `name_ko` + `name_en` |
| 형태소 | Kiwi. 명사(`N*`)·동사(`V*`)와 외래어·숫자·한자·어근(`SL`,`SN`,`SH`,`XR`) 토큰의 표면형만 남기고 질문에서는 일반어 불용어를 뺀다 |
| 점수 | `rank_bm25`의 `BM25Okapi` 기본값(k1 1.5, b 0.75, epsilon 0.25). 점수가 0 이하이면 뺀다 |
| 결과 | 청크: 문서 종류별 상위 `SEARCH_TOP_K = 20`의 청크 ID 목록 → `select_fused_chunks`의 목록 파라미터. 품명: 구성품당 상위 `HS_NAME_TOP_K = 8` |

### 4.3 RRF 결합 [소스·통합]

`simple_project_graph`에서 RRF는 **두 곳**에서 계산한다.

| 위치 | 계산 | 대상 |
|---|---|---|
| **Neo4j Cypher** `select_fused_chunks`의 결합 구간 | 한 검색어의 벡터 순위와 BM25 순위를 `1/($rrf_c + 순위)`로 더한다(`RRF_C = 60`) | 검색어마다, 종류별 |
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

### 4.4 관계 탐색의 시작 노드 선정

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
- 탐색 결과의 도착 결정은 탐색 종류별 큐에서 번갈아 하나씩 골라 이미 근거에 있는 연번을 빼고 최대 `MAX_GRAPH_CASES = 4`개를 R-9로 다시 읽는다.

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
- 단순 JOIN으로 되는 관계에서 GraphRAG가 더 낫다고 가정하지 않는다([개발범위 7절](../01_프로젝트/품목분류_개발범위.md#7-비교-평가와-개발-착수-조건)). 같은 HS6 관계는 Oracle 자기 조인으로도 같은 결과가 나왔다(5.4절).

### 4.5 관세율 JSON 해석과 날짜·조건 판정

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

### 4.6 통합 조회의 단계와 데이터 전달 [소스·통합]

```mermaid
flowchart LR
    PY["Python Kiwi+BM25<br/>사례·규정 순위(청크 ID 목록) 계산"]:::search
    IN["입력 바인드<br/>질문 임베딩 · 허용 원천 파일 ID<br/>BM25 순위 · 개수 상수"]:::ext
    KW["KEYWORD_SEARCH<br/>키워드 순위 부여<br/>청크 ID + 키워드 순위"]:::search
    VS["VECTOR_SEARCH<br/>벡터 검색<br/>청크 ID + 벡터 순위"]:::search
    RR["RRF_RANKING<br/>검색 순위 결합<br/>청크 ID + RRF 점수"]:::search
    TC["TOP_CANDIDATES<br/>상위 후보 선정<br/>종류별 상위 12건 + 최종 순위"]:::search
    OUT["결과 행<br/>종류 · 청크 ID · 순위 · 점수"]:::agent
    DC["select_decisions<br/>결정 원문 + 번호 항목 1회"]:::search
    DB[("Oracle / Neo4j<br/>TCA_ 데이터")]:::db
    PY -->|"청크 ID 순서 = 순위"| IN
    IN --> KW
    IN --> VS
    KW -->|"순위 목록"| RR
    VS -->|"순위 목록 (최대 20)"| RR
    RR -->|"점수순 청크 목록"| TC
    TC --> OUT
    OUT -->|"결정 ID"| DC
    VS --- DB
    DC --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

- 순위·점수가 **결과 열에 남으므로** 중간 검색 결과를 추적할 수 있다. 한쪽 검색에만 있는 청크도 그쪽 점수로 결과에 들어오며, 없는 순위는 `null`이다.
- 허용 원천 파일 필터는 **순위 계산 전에** 적용한다(벡터 후보 단계). 키워드 순위는 Python이 이미 허용 코퍼스에서 만든 목록이다.
- BM25(Python `rank_bm25`)는 Neo4j Lucene 점수와 같은 값이 아니다. 키워드를 DB로 옮기지 않았으므로 기존 BM25 순위가 그대로 쓰인다.
- 관계 탐색(`graph_agent`의 고정 Cypher 4종)은 이 통합과 별개로 그대로 실행된다.

## 5. 실제 실행 기록과 성능

### 5.1 [기록 12-18] 관계 탐색 경로와 관세율

이 패키지(`simple_project_graph`, 커밋 `abd8b50` + 당시 미커밋 L2 작업본, 실제 Neo4j·OpenAI)의 **통합 전** 질문 10개 결과 중 관계 탐색 경로다. 탐색 Cypher 4종과 관세율 Cypher는 현재와 같은 문장이다. 이 실행에서 SQL 호출은 0이었고 Cypher 호출 수는 질문당 5~11회였다. 호출 이름별 내역은 기록에 없다.

**`same_hs6`: "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 결정 사례가 있나요?"**

시작 연번 `[563]`, Cypher 호출 10회. 반환 경로 5개(모두 확정):

| 도착 결정 | 공표일 | 경로 (시작 품목 → HS6 → 도착 품목) |
|---:|---|---|
| 연번 577 | 2024-05-29 | `563:2` → HS6 700719 → `577:2` |
| 연번 578 | 2024-05-29 | `563:2` → HS6 700719 → `578:2` |
| 연번 579 | 2024-05-29 | `563:2` → HS6 700719 → `579:2` |
| 연번 564 | 2024-04-11 | `563:2` → HS6 700719 → `564:2` |
| 연번 418 | 2020-12-30 | `563:2` → HS6 700719 → `418:2` |

**`same_rule`: "해석에 관한 통칙 제3호를 인용한 결정 사례에는 어떤 것이 있나요?"**

`locators = ["해석에 관한 통칙 제3호"]`, `entries = []`. 경로 6개: 연번 634(2025-08-13), 585(2024-07-29), 565(2024-04-11), 548(2023-12-05), 467(2022-02-24), 15(2003-10-07). 규정 위치 키는 `20261211_000002:3`이다. 결정 원문을 다시 읽어 `CASE:` 근거로 오른 것은 634·585·565·548·15이다(연번 467은 근거 연결 없음).

**`hs_hierarchy`: "HS 7007 아래 하위 번호로 결정된 사례를 알려 주세요."**

시작 코드 `7007`. 결정 8건이 근거가 되었고 기대 집합과 일치했다(563·564·577·578·579·620·646·418).

| 결정 | 경로 (코드 계층) | hop |
|---|---|---:|
| 연번 646, 620 | 7007 → 70071 → 700711 → 7007111000 ← 품목 ← 결정 | 5 |
| 연번 577, 578, 579, 563, 564 | 7007 → 70071 → 700719 → 7007191000 ← 품목 ← 결정 | 5 |

**`reclassification`: "연번 617 캐러멜 팝콘 결정과 같은 종전 고시를 인용한 다른 결정 사례가 있나요?"**

시작 연번 `[617]`. `reclassification` 경로는 **0건**이었다. 연번 617이 인용한 종전공문(`품목분류2과-14925`, `-7296`)을 다른 결정이 인용하지 않았고 후속 결정 기록도 없었다. 같은 실행의 `same_hs6`가 4건(616, 598, 372, 173)을 반환했으나 질문이 원한 "종전 고시 인용" 관계가 아니어서 답변은 검증에서 걸려 **보류**되었다. 평가 기대("변경고시를 인용한 연번 606~620")는 같은 고시 번호(`제2025-15호`)로 묶이는 결정 15건 사이의 관계를 가정한 것인데, 이 묶음은 `dcsn_ref_no` 속성으로만 있고 관계·탐색은 없다(7.3절 [실측 12-19]). 이것은 **현재 모형의 한계**다.

**관세율 JSON**

| 질문 | 읽은 세번 | 표시 행 |
|---|---|---:|
| HS 330499 한국 수입 | 3304991000, 3304992000, 3304993000, 3304999000 (세번 4개 모두 표시) | 124 (29 + 31 + 32 + 32) |
| HSK 3304992000 한국 수입 | 3304992000 한 개만 표시(접두 필터) | 31 |
| 블루투스 이어폰 한국 수입(HS6 851830) | 세번 2개(8518304000 포함) | (기록 생략) |
| 컴퓨터 CPU·냉각팬 세트 한국 수입 | HS6 854231 세번 4개, 841459 세번 3개 | (기록 생략) |
| HS 330499 영국 수출 | 영국 자료 미확보로 세율 문서 없음, `gaps`에 "영국(GBR)의 관세율은 아직 자료를 확보하지 못해 조회하지 않았습니다. 관세가 없다는 뜻이 아닙니다." | 0 |

### 5.2 [실측 12-19] Neo4j 조회 시간과 DB 규모

2026-12-19에 읽기 전용(`READ` 접근 모드 `execute_read`)으로 실행했다. 유료 API는 호출하지 않았고 질문 벡터는 DB에 저장된 청크 임베딩을 썼다. 시간은 한 번 실행한 왕복 시간이며 통합 최적화 전 기준값이다. 통합 후 질문 단위 수치는 표 아래에 있다.

| 조회 | Neo4j |
|---|---|
| DB 버전 | Neo4j Kernel 5.27-aura Enterprise (Cypher 5·25 지원) |
| 관세율 HS 330499, 한국, 기준일 20261218 (`select_rate_codes` + Python 판정) | 124행, 약 1.2초 (세번별 29/31/32/32) |
| 연번 563과 같은 HS6로 결정된 결정 (`same_hs6`) | 5행, 약 0.3~0.5초 (577, 578, 579, 564, 418, HS6 700719) |
| 벡터 검색 (저장 청크 `20261211_000001:1`을 질의로, 결정 사례 상위 20) | 약 0.3초, 1위 유사도 1.0, 2위 `…:3` 유사도 0.7949 |
| 검색용 전체 청크 적재 `select_chunks` (887행) | 약 2.5~3.0초 |
| HS 품명 적재 `select_hs_headings` (5,613행) | 약 2.0~2.4초 |
| 최소 질의 왕복 (단순 `COUNT`·`SELECT`) | 약 0.31초 |

- 시험에 쓴 파라미터: `limit = 10`, `decision_sources = ["20261211_000017"]`, `entries = [563]`.
- **DB 규모 [실측 12-19].** 노드 90,784, 관계 263,781, 임베딩 있는 청크 887, `TCA_PRIOR_REF` 1,638, `TCA_CITES_PRIOR` 1,761, `TCA_REPLACED_BY` 5, `TCA_CITES_RULE` 29. 0.1절의 2026-12-18 적재 기록(노드 86,064, 관계 258,915)은 `TCA_` 그래프만의 값이고, 위 90,784·263,781은 같은 Neo4j DB에 있는 다른 프로젝트 데이터(Steam, 노드 4,720·관계 4,866)를 포함한 전체 값이다. 읽기 전용으로 `TCA_NODE`만 세면 노드 86,064·관계 258,915로 기록과 **일치**한다.
- **[실측 12-19 통합 후]** 44문항 warm 기준 질문당 DB 호출(청크 검색+결정 조회) 중앙값 4 → **2**, 문항 합계 시간 중앙값 1,423 → **718 ms**(임베딩 API·LLM 제외), 청크·결정·품질 지표 차이 0이다. 비교 질문의 `matching_hits`는 대상당 호출 7.35 → 1, 시간 중앙값 2,353 → 309 ms다([통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)).
- 같은 조건의 Oracle 값과 비교는 [종합 안내](데이터_조회_상세설계.md#5-읽기-전용-실측-비교-실측-12-19)에 있다.

### 5.3 대표 질문 1: 정형 관세율 (HS 330499, 한국 수입)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "2026년 12월 18일 기준으로 HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?" (E1-K-T01) |
| 조회 목적 | 한국 수입, HS6 330499에 속한 국가 세번별 세율을 **정확 조회**한다. 사례·규정 검색과 관계 탐색은 필요 없다 |
| 실행 쿼리 | R-1 `select_usage_policy`, R-3 `select_tariff_artifacts`, R-10 `select_tariff_artifacts` → `select_rate_codes`, R-12 `select_usage_policy` [소스 기준 순서] |
| 조회 대상 | `TCA_TARIFF_SET` → `TCA_TARIFF_CODE` → `TCA_HS6`(+ `TCA_HS_CODE`) |
| 조건 | `$territories = ["KOR"]`, `$hs6_codes = ["330499"]`, 평가 기준일 `20261218`. 원천 파일 ID는 [기록 12-18]에 값이 남아 있지 않다 |

이 뒤에 Python이 `rates_json`을 풀어 기준일 `20261218`로 유효기간을 판정한다(4.5절).

**조회된 데이터** [기록 12-18]: Neo4j에서 읽어 Python 판정을 통과한 세율 표다. 세번 4개의 표시 행은 124행이며, 세번 `3304991000`의 29행 중 일부는 다음과 같다.

| 세율 구분 부호 | 이름 | 값 |
|---|---|---|
| `A` | 기본세율 | 종가 8% |
| `C` | WTO협정세율 | 종가 6.5% |
| `FAS1` | 한ㆍ아세안 FTA협정세율(선택1) | 종가 0% |
| `FCN1` | 한ㆍ중국 FTA협정세율(선택1) | 종가 0% |
| `FUS1` | 한ㆍ미 FTA 협정세율(선택1) | 종가 0% |
| `FVN1` | 한ㆍ베트남 FTA협정세율(선택1) | 종가 0% |
| `FRCAS1` | RCEP협정세율_아세안(선택1) | 종가 3.3% |
| `R` | 최빈국특혜관세 | 종가 0% |
| `U` | 북한산 | 종가 0% |

[실측 12-19]에서 같은 조건의 Neo4j `rates_for`는 124행(세번별 29/31/32/32), 약 1.2초였고 Oracle `select_rates`와 **행 수·세번별 분포가 같다**. 행 값 단위의 대조는 이전 기록(HS6 5,613개 전수, 기준일 2개, 2026-12-18, [평가 3절](../05_평가/평가_검증결과.md#3-oracle과-neo4j-일치-대조-실측))에 의존한다.

**답변 근거로 쓰이는 방식:** 읽은 세율 행이 근거 문서 `TARIFF:KOR:330499`가 되어 답변이 이 ID를 인용하고, 화면은 표를 그대로 보여 준다. 답변 본문에는 세율 숫자를 쓰지 않는다.

### 5.4 대표 질문 2: 관계 질문 (연번 563과 같은 번호로 결정된 다른 사례)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 결정 사례가 있나요?" (E1-G-02) |
| 조회 목적 | 연번 563이 결정된 HS6와 **같은 HS6로 결정된 다른 사례**를 찾는다(관계 탐색) |
| 실행 쿼리 | R-4 `select_fused_chunks`, R-6 `select_decision_ids_by_entry`(`$entries = [563]`), R-7 연번 563 자체의 원문, R-8 `same_hs6`(`$entries = [563]`, `$limit = 10`), R-9 경로 결정의 원문 [현재 소스 기준. 12-18 실행은 통합 전이라 벡터 검색과 결정 조회가 분리되어 있었다] |
| 조회 대상 | `TCA_DECISION`·`TCA_DECISION_ITEM`·`TCA_HS6` |

**조회된 데이터** [기록 12-18]: 5.1절 표의 5개 경로(577·578·579·564·418, 모두 HS6 700719). 각 경로는 `(결정 563)-[TCA_HAS_ITEM]->(563:2)-[TCA_IN_HS6]->(HS6 700719)<-[TCA_IN_HS6]-(577:2)<-[TCA_HAS_ITEM]-(결정 577)` 형태의 **4-hop**이다.

**답변 근거로 쓰이는 방식:** 경로로 찾은 결정의 원문을 `select_decisions`(번호 항목 포함)로 다시 읽어 `CASE:` 근거 문서가 되고, 경로 텍스트와 관계 설명("연번 577 도 연번 563 와 같은 HS 700719 로 결정됐다")이 근거로 함께 전달된다. 답변은 `CASE:563`, `577`, `564`, `578`, `418`, `579`를 인용했다.

같은 관계는 Oracle 자기 조인 SQL로도 같은 5건이 나왔다([실측 12-19], [simple 상세설계 5.4절](simple_데이터_조회_상세설계.md#54-대표-질문-2-관계-질문-연번-563과-같은-번호로-결정된-다른-사례)). GraphRAG의 이점은 관계가 더 길거나 가변인 경로(`hs_hierarchy`의 `*0..6`)나 후보·확정 구분을 경로 단위로 다루는 데서 나오며, 이 비교는 같은 조건으로 측정하지 않았다(미검증).

### 5.5 대표 질문 3: 사례 검색과 분류 (마이크 달린 블루투스 이어폰)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "마이크가 달린 블루투스 이어폰을 한국으로 수입하려고 합니다. 2026년 12월 18일 기준으로 어떤 품목으로 분류되고 관세율은 얼마인가요?" [기록 12-18] |
| 조회 목적 | 같은 물품의 **분류 근거 사례**(결정 사례·해석 규정)를 검색하고 관세율을 조회한다 |
| 실행 쿼리 | 현재 소스: R-4 `select_fused_chunks`(`$candidate_count = 1000`, `$search_count = 20`, `$fused_count = 12`), R-7 결정 조회, R-10 관세율. 12-18 실행(통합 전)은 `select_chunks_by_vector`와 분리 결정 조회였다. 관계 탐색은 계획에 들어가지 않았다(질문에 관계 표현이 없음, `graph: null`) |
| 조회 대상 | `TCA_CHUNK` → `TCA_DOC`·`TCA_LOC` → `TCA_DECISION`·`TCA_DECISION_ITEM`, 관세율 묶음 |

| 항목 | 결과 [기록 12-18] |
|---|---|
| 상위 결정 사례 | 근거 문서 `CASE:406`, `480`, `592`, `405`, `71` |
| 해석 규정 | `RULE:1`, `157`, `171` |
| 최종 분류 후보 | 8518.30. 답변은 `CASE:592`를 인용 |
| 관세율 근거 | `TARIFF:KOR:851830`(세번 2개, 8518304000 기본세율 종가 8%, WTO협정세율 종가 0% 등) |

Oracle [기록 12-11]에서도 연번 592·480·406·405가 상위 근거였다. 실행 시점·코드·수입국이 달라 순위의 우열은 비교하지 않는다. 이 질문에서는 관계 탐색이 없어 Oracle 실전형과 조회 구조(통합 검색 + 결정 조회 + 정형 조회)가 같고, 차이는 SQL과 Cypher로 읽는 저장소뿐이다.

## 6. 현재 구현의 한계

- 같은 고시 번호로 묶이는 결정처럼 **관계로 만들지 않은 연결은 따라가지 못한다**(5.1절 `reclassification` 사례). `TCA_CITES_RULE`은 29건뿐이라 규정 탐색이 시작 결정의 인용에서 출발하면 결과가 적다.
- 같은 종전공문 인용은 확정 이력이 아닌 **후보**이며 답변이 확정처럼 쓰면 `verification_agent`가 걸러낸다.
- 키워드 검색의 DB 이관(Neo4j `cjk` Full-text)은 시험했으나 품질이 기준에 못 미쳐(청크 상위 20 적중 32/37 대 Kiwi+BM25 34/37) **Kiwi+BM25(Python) 유지**로 결정했다([전문 검색 시험 결과](../05_평가/검색_성능_비교/전문검색_시험_결과.md)).
- 관계 탐색 고정 4종은 통합하지 않았다(44문항 중 4문항만 사용, 절감 1회).
- 한국 외 관세율은 지원하지 않는다. 미국·대만은 이용 정책으로, 영국은 자료 미확보로 조회하지 않는다.
- Neo4j Aura 원격 왕복 지연이 응답 시간의 큰 부분이다(최소 왕복 약 0.31초). 날짜·조건 판정이 Python에 있어 세율 조건으로 전체 품목을 찾거나 집계하는 질의에는 맞지 않는다(Oracle 보조 조회는 **미구현**).
- 같은 쿼리를 다시 바꿀 때의 문서 갱신 절차는 [종합 안내 4절](데이터_조회_상세설계.md#4-실전형-두-패키지의-갱신-절차)에 있다.

## 7. 검증과 미확인

### 7.1 이 문서의 검증 (2026-12-20)

DB 접속과 API 호출 없이 문서와 소스만으로 확인했다.

| 확인 | 방법 | 결과 |
|---|---|---|
| 원본 Cypher와 소스의 일치 | 3절의 원본 Cypher 중 서식을 정리한 12개를 [`simple_project_graph/repository/trade_repository.cypher`](../../simple_project_graph/repository/trade_repository.cypher)의 같은 이름 문장과 **토큰 단위로 대조**(주석 제거, 공백·개행 무시) | 12개 일치, 불일치 0 |
| 통합 Cypher 원문 | `select_fused_chunks`, `select_decisions`를 소스의 해당 문장(`// name:` 줄부터 다음 문장 앞까지)과 **문자열 그대로** 비교 | 2개 일치 |
| 복사 실행용 Cypher | 원본의 파라미터 자리만 값으로 바꾼 것인지 다시 대조(값을 파라미터로 되돌려 토큰 비교, 질문 벡터 대체 두 줄 제외) | 일치 |
| 실행 순서 | Controller·Workflow·Supervisor·Planner·Search Service·Graph Search Service·Repository 소스를 읽어 2.2절 표를 작성 | 통합 후 질문 단위 호출 기록은 없음(**미확인**) |
| 링크·앵커, Mermaid | 링크 대상 파일·`#앵커` 존재, Mermaid 문법 | 결과는 [종합 안내 6절](데이터_조회_상세설계.md#6-문서-분리와-검증) |

### 7.2 근거 구분과 미확인

| 항목 | 상태 |
|---|---|
| Cypher 문장과 파라미터 이름 | 소스에서 확인했다 |
| Neo4j 경로·세율 표 | [기록 12-18](통합 전, 같은 탐색·세율 Cypher)과 [실측 12-19]의 일치 부분만 확정으로 쓴다 |
| 통합 후 동등성·호출 수·시간 | [실측 12-19 통합 후] 44문항 전후 비교([전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)) |
| Neo4j Cypher 실행 로그(`cypher.log`) | 2026-12-17 로그에는 질의 기록이 0건이다. 기존 `replay.cypher` 기록 파일도 남아 있지 않다. 실측 12-19의 파라미터는 5.2절에 직접 기록했다 |
| 통합 후 질문 하나의 실제 호출 순서 | 소스 분석 결과이며 호출 로그로 확인하지 않았다(**미확인**) |
| Cypher `PROFILE` | 확인하지 않음 |
| 같은 질문·같은 날의 Oracle·Neo4j 질문 전체 비교(LLM 포함) | **미실시** |

### 7.3 연번 617 관계 데이터 검증

| 확인 내용 | 근거 수준 | 결과 |
|---|---|---|
| 연번 617의 종전공문 | [실측 12-19] Oracle 원문 정규식, Neo4j 노드 | 원문에 `품목분류2과-14925`, `품목분류2과-7296` 두 건이 있고, Neo4j에는 `TCA_PRIOR_REF` 두 노드와 617→두 노드의 `TCA_CITES_PRIOR` 관계가 **적재되어 있다** |
| 같은 종전공문을 인용한 다른 결정 | [실측 12-19] Neo4j | `품목분류2과-14925`를 인용한 결정은 **617 하나뿐**이다. 따라서 `reclassification`은 617, 606 모두 **0건**이다 |
| 같은 고시 번호 | [실측 12-19] Oracle·Neo4j | `제2025-15호`로 묶이는 결정이 **15건**(연번 606~620)이며 두 DB 모두 `DCSN_REF_NO`·`dcsn_ref_no` 속성으로 가진다. 617은 `ACTIVE`이고 후속 결정 정보가 없다 |
| 그래프에서 변경고시 관계를 따라가는 경로 | 소스 확인 | 같은 고시 번호를 관계로 만든 적이 없고 `reclassification`도 이를 쓰지 않는다. 속성 비교로는 가능하나 **구현하지 않았다** |

결론: "617의 종전공문 관계가 적재되지 않았다"는 틀리다. **종전공문 관계는 적재되어 있고, 이를 함께 인용한 다른 결정이 없어 탐색 결과가 0건**이다. 평가가 기대한 "변경고시 606~620" 관계는 같은 고시 번호 속성으로만 존재하며 별도 관계·탐색이 없다.

## 8. 관련 문서

[종합 안내](데이터_조회_상세설계.md) · [simple 상세설계](simple_데이터_조회_상세설계.md) · [simple_graph 상세설계](simple_graph_데이터_조회_상세설계.md) · [simple_project 상세설계](simple_project_데이터_조회_상세설계.md) · [README](../README.md) · [프로젝트 개발 가이드](../01_프로젝트/프로젝트_개발_가이드.md) · [Neo4j GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [시스템 아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [품목분류 개발범위](../01_프로젝트/품목분류_개발범위.md) · [통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) · [평가 검증결과](../05_평가/평가_검증결과.md)
