# Neo4j 독립 GraphRAG 설계

> **전체 노드·관계**(라벨 21개, 관계 27종, 방향·건수·Oracle 원천)는 [Neo4j 현행 그래프 모델(전체)](../03_데이터베이스/Neo4j_현행_그래프_모델.md)에 있어요. 아래 2절의 그림은 검색에 필요한 부분만 그린 것이에요.

> **최종 갱신 2026-12-26 (`3a8215ab`).** 조회 문장, 노드·관계, 후보 트리 조회를 현재 소스에 맞췄어요. 규모 수치는 표시한 날짜의 기록값이에요.

Neo4j 그래프 DB를 쓰는 두 패키지 `simple_graph`(기본)와 `simple_project_graph`(실전)의 검색, 고정 Cypher, 관계 탐색, 관세율 JSON(M3) 조회를 설명해요. 기준은 `3a8215ab` 소스예요. Oracle RDB 기반 RAG는 [RAG 설계](Oracle_RAG_설계.md)에 있어요.

> **실전형 `simple_project_graph`의 최종 조회 방식 (2026-12-20).** 검색 구조(벡터 + BM25 + RRF)와 관계 탐색 4종의 경로 모양은 두 패키지에 공통이지만, `simple_project_graph`는 정책·관세율 원천을 묶음 A `select_plan_bundle`, 벡터 인덱스 검색·RRF·근거 결정 고르기·결정 원문을 묶음 B `select_search_bundle`, 관계 탐색 4종·새 결정 고르기·결정 원문을 묶음 D `select_graph_bundle` 한 번씩으로 읽어요. 비교 질문과 넓힌 재검색은 1차 통합 Cypher `select_fused_chunks`·`select_decisions`를 써요. 쿼리별 실행 순서·반환 구조·실제 결과와 실측 성능은 [simple_project_graph 데이터 조회 상세설계](simple_project_graph/simple_project_graph_데이터_조회_상세설계.md)에 있어요.

문서 목차: [README](../README.md) · [아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [RAG 설계](Oracle_RAG_설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [평가](../05_평가/평가_검증결과.md)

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


## 1. 목적과 용어

- **GraphRAG(그래프 기반 검색 증강 생성):** 문서 조각(청크)을 검색하는 일반 RAG에 더해, 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)·HS 번호·규정 같은 업무 개체를 **노드(점)와 관계(선)로 저장**하고 그 연결을 따라가 질문과 직접 관련은 없지만 연결된 근거까지 찾아요.
- **Cypher(사이퍼):** Neo4j의 조회 언어예요. 이 프로젝트의 Cypher는 [`trade_repository.cypher`](../../simple_project_graph/repository/trade_repository.cypher)에 **고정 문장 21개**(`simple_graph`도 21개)로 미리 적혀 있고, 코드는 그 문장에 값만 바인드해요. **LLM은 Cypher를 만들지 않아요.**
- **Multi-hop(여러 단계 관계 탐색):** 관계를 두 번 이상 연달아 따라가는 탐색이에요. 예: 결정 A → 인용한 종전공문 → 같은 종전공문을 인용한 결정 B.
- **M3 관세율 모델:** 관세율의 상세와 구성 요소를 국가별 세부 품목 코드 노드(`TCA_TARIFF_CODE`)의 `rates_json` 속성(JSON 문자열)으로 저장하는 방식이에요. 세율 한 줄마다 노드를 만들지 않아 규모가 작아요. 나머지 업무 데이터(결정, HS 계층, 규정, 문서·청크, 이용 정책)는 노드와 관계예요.
- **독립 GraphRAG:** 질문에 답하는 동안 Neo4j만 읽어요. 실행 중 Oracle에 접속하지 않고 Neo4j 장애 때 Oracle로 대체하지도 않아요.

### 1.1 도입한 이유

- 품목분류 결정은 서로 연결돼요. 한 결정이 인용한 종전공문을 다른 결정도 인용하거나, 같은 HS 번호·같은 통칙를 쓰는 결정이 있어요. 문서 조각 검색만으로는 이런 연결을 따라가기 어려워 노드와 관계로 저장하고 Cypher로 탐색해요.
- Oracle RAG와 같은 질문을 구조만 바꿔 비교하려고, Neo4j가 청크·벡터·결정 원문·세율·정책까지 모두 갖는 **독립 구조**로 만들었어요. 질의 실행에서 Oracle을 쓰지 않아 두 방식을 같은 조건으로 비교할 수 있어요.
- 관세율은 Neo4j에서 읽되 기준일·유효기간·정책 판정은 Python이 해요. 그래프에 넣었다고 값을 LLM이 해석하게 하지 않아요.

## 2. 데이터 모형

M3 그래프의 모델 표지는 `m3_20261218`이에요(`build_tca_graph.py`의 `MODEL_VERSION`). 기본 모델의 노드 라벨은 17개이고, 뒤에 수입 요건 `TCA_CSTM_CFRM`(2026-12-23)과 표준품명 `TCA_STANDARD_ITEM`(2026-12-26)이 더해졌어요. 기본 라벨 17개마다 키 제약(`NODE KEY`)이 하나씩 있고, 인덱스는 연번·HS 코드·세번 코드·이용 판정 최신 여부의 일반 인덱스 4개와 청크 벡터 인덱스 `TCA_CHUNK_EMBEDDING`(1536차원, 코사인) 1개예요. 라벨·관계 정의는 [`build_tca_graph.py`](../../tools/data_pipeline/build_tca_graph.py)의 `NODE_KEYS`·`RELATIONSHIPS`가 정본이에요.

질의가 쓰는 부분만 두 그림으로 나누었어요(`RELATIONSHIPS`의 관계 정의는 35개이고 관계 이름은 25종이에요).

### 2.1 결정·HS 코드·규정 (관계 탐색의 대상)

```mermaid
flowchart TD
    DE["TCA_DECISION<br/>관세청 품목분류 고시"]
    IT["TCA_DECISION_ITEM<br/>결정 품목(DECIDED 역할 등)"]
    H6["TCA_HS6<br/>HS 6자리"]
    HC["TCA_HS_CODE<br/>HS 코드(부모·자식 계층)"]
    PR["TCA_PRIOR_REF<br/>종전공문 번호"]
    LO["TCA_LOC<br/>문서 위치(결정 원문·규정)"]
    RU["TCA_RULE<br/>해석 규정(TCA_LOC에 붙은 보조 라벨)"]

    DE -->|"TCA_HAS_ITEM"| IT
    IT -->|"TCA_IN_HS6"| H6
    IT -->|"TCA_DECIDED_AS"| HC
    HC -->|"TCA_PARENT_OF"| HC
    DE -->|"TCA_CITES_PRIOR"| PR
    DE -->|"TCA_REPLACED_BY"| DE
    DE -->|"TCA_EVIDENCED_BY"| LO
    DE -->|"TCA_CITES_RULE"| RU
    CF["TCA_CSTM_CFRM<br/>수입 요건(세관장 확인)"]
    SI["TCA_STANDARD_ITEM<br/>표준품명·필수 규격"]
    HC -->|"TCA_REQUIRES_CONFIRM"| CF
    HC -->|"TCA_HAS_STANDARD_ITEM"| SI
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class DE,IT,H6,HC,PR,LO,RU,CF,SI db
```

### 2.2 세율·청크·이용 정책 (검색과 정형 조회의 대상)

```mermaid
flowchart TD
    TC["TCA_TARIFF_CODE<br/>국가 세부 품목 코드 · rates_json"]
    TS["TCA_TARIFF_SET<br/>영역별 세율 묶음 · 상수 JSON"]
    TE["TCA_TERRITORY<br/>관세 영역"]
    H6["TCA_HS6<br/>HS 6자리"]
    HC["TCA_HS_CODE<br/>HS 품명 노드"]
    CH["TCA_CHUNK<br/>문서 청크 · embedding"]
    DO["TCA_DOC<br/>문서"]
    AR["TCA_ARTIFACT<br/>원천 파일"]
    US["TCA_USAGE<br/>데이터 이용 판정"]
    SO["TCA_SOURCE<br/>제공 출처·이용 조건"]

    TC -->|"TCA_IN_HS6"| H6
    TC -->|"TCA_IN_TARIFF_SET"| TS
    TC -->|"TCA_RATE_FOR"| HC
    TS -->|"TCA_IMPORT_INTO"| TE
    TS -->|"TCA_FROM_ARTIFACT"| AR
    CH -->|"TCA_OF_DOC"| DO
    AR -->|"TCA_HAS_USAGE"| US
    AR -->|"TCA_FROM_SOURCE"| SO
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class TC,TS,TE,H6,HC,CH,DO,AR,US,SO db
```

- 결정·청크 노드는 근거 문서의 원천 파일(`source_artifact_id`)을 따라가며, 모든 조회는 이용 정책이 허용한 원천 파일 ID 목록으로 걸러요.
- 노드·관계 건수의 마지막 기록은 2026-12-26 표준품명 적재 뒤의 노드 96,787, 관계 283,818이에요(2026-12-18 기본 적재는 86,064 / 258,915, 청크 임베딩 887건). 이 문서를 쓰며 Neo4j에 접속하지 않았어요. 추가분의 설계는 [수입 요건](../03_데이터베이스/Neo4j_수입요건_그래프_설계.md)·[표준품명](../03_데이터베이스/Neo4j_표준품명_그래프_설계.md)에 있어요.

## 3. 검색: Neo4j 벡터 + Python BM25 + RRF

문서 검색은 RAG와 같은 구조이며 벡터 검색만 Neo4j에서 해요. Retrieval Agent의 구현(`TradeSearchService.find_evidence`)과 `Corpus`(BM25), `rrf_fusion`은 RAG 패키지의 코드를 복사한 별도 파일이며([search](../../simple_project_graph/service/trade_search_service.py)), 패키지 간 import는 없어요. 개념(임베딩, 코사인, BM25, RRF)은 [RAG 설계 1절](Oracle_RAG_설계.md#1-목적과-용어)을 봐요.

```mermaid
flowchart TD
    Q["analysis · plan.queries<br/>Planner가 만든 검색문"]
    subgraph sg1["벡터 의미 검색 (코사인 유사도)"]
        EM["TradeSearchService.embed<br/>질문 임베딩 1536차원"]
        VC["TradeRepository.search_chunks_by_vector<br/>Neo4j 벡터 인덱스 TCA_CHUNK_EMBEDDING"]
    end
    subgraph sg0["키워드 검색 (BM25)"]
        KW["Corpus.search_chunks<br/>BM25 키워드·단어 검색(파이썬 메모리)"]
    end
    subgraph sg2["순위 결합 (RRF, 하이브리드)"]
        RR["rrf_fusion<br/>RRF 순위 결합 상위 12"]
    end
    DB[("Neo4j<br/>M3 그래프")]
    EV["evidence<br/>CASE:… · RULE:…"]

    Q --> EM
    EM --> VC
    Q --> KW
    VC -->|"select_chunks_by_vector"| DB
    VC --> RR
    KW --> RR
    RR --> EV
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    class Q sup
    class EM,VC,KW,RR,EV search
    class DB db
```

- 벡터 검색: `db.index.vector.queryNodes('TCA_CHUNK_EMBEDDING', $candidate_count, $vector)`로 후보 1000개(`candidate_count`)를 받은 뒤 문서 종류와 허용 원천 파일로 거르고 상위 `SEARCH_TOP_K = 20`을 써요. Neo4j의 코사인 점수는 `(1 + 코사인 유사도) / 2`이므로 `Repository`가 `2 × 점수 − 1`로 코사인 유사도로 되돌려요.
- BM25: `select_chunks`로 읽은 청크를 Kiwi 형태소로 나눠 `BM25Okapi`로 파이썬 메모리에서 계산해요(Neo4j 안에서 키워드 검색을 하지 않아요).
- 결합: `simple_graph`는 `rrf_fusion`(`RRF_C = 60`, 결과 `FUSED_TOP_K = 12`)이고 관세청 품목분류 고시 원문은 `select_decisions`로 같은 Neo4j에서 읽어요. `simple_project_graph`는 같은 RRF를 묶음 B Cypher 안에서 계산하고 결정 원문도 같은 호출에서 읽어요.

## 4. 고정 Cypher와 관계 탐색

[`trade_repository.cypher`](../../simple_project_graph/repository/trade_repository.cypher)의 21개 문장은 모두 읽기 전용이에요(`READ_ACCESS`, `execute_read`). 2026-12-20 묶음 적용으로 관계 탐색 4종의 개별 문장은 묶음 D의 갈래가 되었어요.

| 호출 ID (`name:`) | 한글 역할 | 쓰는 곳 |
|---|---|---|
| `select_plan_bundle` | 묶음 A: 사용 판정 행 + 영역별 관세율 원천(요청 시작) | `DataUsagePolicy`·`TradeSearchService.prepare` |
| `select_search_bundle` | 묶음 B: 벡터 인덱스 검색·RRF·상위 후보·근거 결정 고르기·결정 원문 | `find_evidence`(검색어 1개·비교 대상 없음) |
| `select_graph_bundle` | 묶음 D: 관계 탐색 4종(`reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy`) + 허용 경로 + 새 결정 고르기 + 결정 원문 | `TradeGraphSearchService.explore` |
| `select_fused_chunks` | 벡터·RRF·상위 후보(비교 질문·넓힌 재검색) | `search_fused` |
| `select_usage_policy` | 원천 파일별 이용 판정·출처 약관(요청 끝 재확인) | `DataUsagePolicy` |
| `select_territories`, `select_sources`, `select_tariff_artifacts` | 관세 영역 이름, 출처 표시, 영역별 세율 원천 파일 | Planner·Search·정책 |
| `select_chunks` | 검색 대상 청크 전체(BM25 색인 입력) | `Corpus` |
| `select_chunks_by_vector` | 질문 벡터와 가까운 청크(질문 처리 경로 밖, 비교용) | `search_chunks_by_vector` |
| `select_decision_ids_by_entry`, `select_decisions`, `select_decision_items` | 질문의 연번으로 결정 ID, 결정 원문, 결정 품목 | `case_documents`·`decision_documents` |
| `select_hs_headings` | 기준일에 유효한 한국 HSK 판본의 HS 6자리·호 품명 | 품명 BM25 |
| `select_rate_codes` | HS6별 세번 노드의 `rates_json`과 묶음 상수 | `rates_for` |
| `select_code_tree` | 호 아래 한국 HSK 계층 전체(5·7~9자리 중간 묶음 포함) | `rule_agent`의 후보 트리 |
| `select_heading_sixes`, `select_national_codes` | 호 아래 6자리, 6자리 아래 한국 10자리 | 세트·비교 물품의 단계 판단, 결과 화면 |
| `select_item_names` | 질문 낱말이 품목 이름에 있는지 | 질문 분석(의도가 불분명할 때) |
| `select_customs_confirm` | 6자리의 수입 요건 조회 기록과 요건 줄 | 결과 정리, 번호를 고른 뒤 이어 묻기 |
| `select_standard_items` | 10자리의 관세청 표준품명과 규격 항목 | 상세 정보·공식 서식 화면 |

### 4.1 후보 트리 조회 (2026-12-26)

물품 하나를 묻는 상담에서는 `rule_agent`가 호를 좁힌 뒤 그 아래 번호를 그래프에서 읽어 트리를 만들어요. 화면에서 펼치고 고를 때는 다시 조회하지 않아요.

```mermaid
flowchart LR
    R["rule_agent<br/>좁힌 4자리 호"] -->|"select_code_tree"| S["TCA_PARENT_OF*0..6<br/>호 아래 계층 전체"]
    S --> T["후보 트리<br/>6·10자리만 선택, 중간 묶음은 이름"]
    T -->|"고른 10자리"| X["결과 화면<br/>select_customs_confirm · select_standard_items · 세율"]
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    class R agent
    class S search
    class T,X ctrl
```

5자리와 7~9자리 중간 분류는 2026-12-26(`3a8215ab`)부터 트리, 번호 검토, 물품 설명에 모두 나와요. 번호 없이 이름만 보이고 고를 수는 없어요. 전후 대조와 측정은 [후보 트리 설계 10차 개선](품목분류_후보트리_설계.md#10차-개선-db-관계로-계층-한-번에-조회-결과-위쪽의-분류-경로-2026-12-26)에 있어요. 상담 흐름은 [시스템 아키텍처 3.0](시스템_아키텍처.md#30-상담-흐름-후보-트리와-이어-묻기)에 있어요.

### 4.2 관계 탐색 4종 (Multi-hop)

| 탐색 | 따라가는 경로 | 단계 수 | 확정 여부 |
|---|---|---|---|
| `reclassification` (재변경 후보) | 결정 → `TCA_CITES_PRIOR` → 종전공문 ← `TCA_CITES_PRIOR` ← 결정, 또는 결정 ↔ `TCA_REPLACED_BY` ↔ 결정 | 2단계 또는 1단계 | 같은 종전공문 인용은 **후보**(`confirmed = False`). 원천 기록의 `TCA_REPLACED_BY`만 확정 |
| `same_hs6` (같은 HS 6자리 결정) | 결정 → `TCA_HAS_ITEM` → 품목(DECIDED) → `TCA_IN_HS6` → HS6 ← `TCA_IN_HS6` ← 품목 ← `TCA_HAS_ITEM` ← 결정 | 4단계 | 확정 |
| `same_rule` (같은 통칙·주를 인용한 결정) | 규정 ← `TCA_CITES_RULE` ← 결정 (규정은 질문이 적은 것 또는 시작 결정이 인용한 것) | 1~2단계 | 확정 |
| `hs_hierarchy` (HS 계층) | HS 코드 → `TCA_PARENT_OF*0..6` → 하위 코드 ← `TCA_DECIDED_AS` ← 품목 ← `TCA_HAS_ITEM` ← 결정 | 가변(최대 6) + 2단계 | 확정 |

- **탐색 시작:** Planner가 질문의 표현으로 탐색 이름을 정해요(`GRAPH_WORDS` 정규식: 재변경·바뀐·종전, 같은/동일한 번호, 같은 통칙, 하위·계층 등). 관세율만 묻는 질문은 `hs_hierarchy`만, 그것도 HS 코드가 있을 때만 허용해요. 시작 결정은 질문의 연번이며, 없으면 검색 결과의 앞 결정 `MAX_GRAPH_START = 3`개예요.
- **상한:** 탐색 하나가 가져오는 경로 `GRAPH_PATH_LIMIT = 10`, 그래프로 새로 찾아 근거에 더하는 결정 `MAX_GRAPH_CASES = 4`예요. 탐색마다 번갈아 가며 뽑아 한 탐색이 근거를 독점하지 않게 해요.
- **정책 확인:** 각 경로의 `sources`(경로의 모든 노드가 속한 원천 파일 ID)가 허용 목록의 부분집합일 때만 써요. 허용된 결정 원천이 없으면 탐색 상태가 `RESTRICTED`가 되고 Cypher를 실행하지 않아요.
- **근거 확장:** 경로로 찾은 결정의 원문은 같은 Neo4j에서 정책을 다시 적용해 읽어(`decision_documents`) `graph_documents`에 담아요. 답변은 경로 텍스트와 관계 설명(`relations_of`)을 근거로 받아요.
- **후보를 확정으로 쓰지 않아요:** 같은 종전공문을 인용했을 뿐인 결정은 "확정된 법적 변경 이력이 아닌 재변경 후보"로 표기해요. 답변이 후보를 확정 이력처럼 쓰면 Verification의 코드 검사(`check_candidate_history`)에서 걸려요.
- **장애:** 탐색 중 예외가 나면 상태를 `FAILED`로 하고 "그래프 탐색에 실패해 결정 사이의 관계는 확인하지 못했다"는 안내(`gaps`)만 남기며 같은 검색 근거로 계속해요. Neo4j에 접속할 수 없으면 예외로 끝나고 Oracle로 전환하지 않아요.

## 5. 관세율 조회와 검증

관세율은 LLM이 아니라 `TradeRepository.rates_for`가 Neo4j의 `rates_json`을 읽어 **Python으로 검증**해요.

```mermaid
flowchart TD
    PL["plan.tariff 와 HS6 · 관세 영역 · 기준일"]
    PO["DataUsagePolicy.tariff_sources<br/>정책이 허용한 원천 파일·제한 사유"]
    CY["select_rate_codes (Cypher)<br/>HS6별 rates_json + 묶음 상수 JSON"]
    JS["rates_for: JSON 해석<br/>묶음 상수와 세율 항목을 합침"]
    VA["기준일·유효기간 검사<br/>시작일·종료일·99991231·START_UNKNOWN"]
    AG["협정·원산지 조건 검사<br/>한국 원산지 또는 구분 없음만<br/>FTA는 한미 FTA만 남김"]
    TD["tariff_document<br/>TARIFF:KOR:330499 세율 문서"]
    VR["Verification: check_tariff_documents<br/>요청 영역·HS·기준일과 다시 대조"]

    PL --> PO
    PO --> CY
    CY --> JS
    JS --> VA
    VA --> AG
    AG --> TD
    TD --> VR
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class PL sup
    class PO,CY,JS,VA,AG,TD search
    class VR guard
```

- 조회 단위는 영역별 세율 묶음(`TCA_TARIFF_SET`)의 HS6 세번 노드예요. 한 세번 노드의 `rates_json`이 그 세번의 세율 항목 배열이고, 묶음의 `entry_constants_json`·`component_constants_json`은 항목마다 반복되는 값을 한 번만 저장한 것이에요. `rates_for`가 `{상수, 항목}`을 합쳐 원래 행과 같은 모양(`TariffRateRow`)으로 복원해요.
- **기준일·유효기간(Python):** 시작일이 평가 기준일 이후거나 종료일이 기준일 이전이면 제외해요(`99991231`은 종료일 미확정). 시작일이 없으면 `START_UNKNOWN`으로 표시하고 현재 유효하다고 단정하지 않으며, 오늘보다 과거 기준일을 묻는 경우에는 시작일이 확인된 세율만 써요. Oracle SQL(`select_rates`)이 하던 같은 판정을 Python이 하는 것이에요.
- **이용 정책:** `tariff_sources`가 영역·기준일에 쓸 수 있는 원천 파일을 골라요. 정책으로 사용하지 않는 영역(예: 미국·대만 `NOT_USE`)은 조회하지 않고 사유를 안내해요. 영국처럼 자료를 확보하지 못한 영역은 "관세가 없다는 뜻이 아니다"라는 문구로 구분해요.
- **검증 이중화:** 답변 뒤에 `check_tariff_documents`가 조회 결과가 요청한 관세 영역·HS6·기준일과 맞는지 다시 확인하고, 어긋나면 `invalid_data`로 보류해요.
- 한국 외 국가의 관세율은 현재 지원하지 않아요(데이터 사용 정책, [데이터_출처_수집방법.md](../01_프로젝트/데이터_출처_수집방법.md)).

## 6. Oracle 보조 조회 (미구현 향후 선택 기능)

아래는 **현재 실행 구조가 아니라 향후 선택 기능의 계획**이에요. 코드에 없어요.

```mermaid
flowchart TD
    GQ["Neo4j GraphRAG 기본 경로<br/>구현됨"]
    NJ[("Neo4j")]
    OPT["선택 기능: 세율 조건 전체 품목 검색·집계<br/>미구현"]
    OR[("Oracle SQL 보조 조회<br/>미구현")]

    GQ -->|"구현됨"| NJ
    GQ -.->|"향후 선택, 기본 비활성"| OPT
    OPT -.-> OR
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class GQ search
    class NJ,OR db
    class OPT ext
```

- 대상은 JSON 속성 조회가 비효율적인 업무(세율 조건으로 전체 품목 검색, 집계·통계)에 한정해요.
- 기본 실행 경로, Neo4j 장애 때의 대체 경로, RAG 대 GraphRAG 비교 평가의 실행 경로로 쓰지 않아요. 활성화하는 경우에도 별도 승인을 받아요.

## 7. Oracle 원본 대조와 구축 경로

그래프를 **만들고 맞추는 도구**와 질문에 답하는 **실행 경로**는 달라요.

| 구분 | 경로 | Oracle 접속 | 소스 |
|---|---|---|---|
| 질의 실행 | Controller → Workflow → `TradeRepository`(Neo4j) | 없음. 시험이 Oracle 세션 생성을 감시하고 즉시 실패하게 한 상태에서 0건을 확인 | [repository](../../simple_project_graph/repository/trade_repository.py) |
| 그래프 구축 | Oracle(읽기 전용) → `build_tca_graph.py` → Neo4j `MERGE` 적재 | 읽기 전용 | [build_tca_graph.py](../../tools/data_pipeline/build_tca_graph.py) |
| 정합성 대조 | Oracle 원본과 Neo4j 적재 결과를 집합 단위로 비교(X1~X12) | 읽기 전용 | [verify_tca_graph.py](../../tools/data_pipeline/verify_tca_graph.py), [snapshot_tca_graph.py](../../tools/data_pipeline/snapshot_tca_graph.py) |
| 질의 대조 시험 | 같은 입력에서 Neo4j Repository와 Oracle Repository의 결과 비교 | 읽기 전용(시험에서만) | [시험](../../../../tests/trade_oracle/test_trade_tca_project_graph_retrieval.py) |

- 대조 결과(실제 시험 통과)는 [평가 3절](../05_평가/평가_검증결과.md#3-oracle과-neo4j-일치-대조-실측)에 있어요.
- 구축 도구는 `build_tca_graph.py`가 기본 dry-run이고 `--execute`와 DB 이름 확인 값이 있어야 써요. TCA 외 노드·관계는 읽기만 해요.
- 이 설계의 이전 단계(2026-12-16, 세율·원문·벡터를 싣지 않고 Oracle을 다시 조회하는 모델)는 [Neo4j_초기_그래프_설계.md](../06_작업이력/설계/Neo4j_초기_그래프_설계.md)에 남아 있으며 **현재 구조와 달라요**. 현재 구조는 이 문서와 소스(`build_tca_graph.py`)를 따라요.

## 8. 구성 요소

| 기술명 / 실제 구현 | 한글 역할 | 주요 입력·출력 | 소스 경로 |
|---|---|---|---|
| `TradeRepository` (Neo4j) | 고정 Cypher 실행, 근거 문서·세율 행 구성 | 조건 → 행·문서 | [py](../../simple_project_graph/repository/trade_repository.py), [cypher](../../simple_project_graph/repository/trade_repository.cypher) |
| `TradeRepository.graph_bundle` | 묶음 D 실행(관계 탐색 4종과 새 결정 원문을 한 호출로, Langfuse에 탐색 이름 목록만 기록) | 탐색 이름 목록·시작값 → 탐색별 경로와 새 결정 | 위와 같음 |
| `TradeRepository.rates_for` | `rates_json` 해석, 기준일·유효기간·협정 조건 검증 | 영역·HS6·기준일 → `TariffRateRow` | 위와 같음 |
| `TradeGraphSearchService.explore` | 시작값을 정해 묶음 D를 부르고, 경로 텍스트·관계 설명을 만들어 근거와 이어요 | 질문·분석·사례 → `GraphSearchResult` | [service](../../simple_project_graph/service/trade_graph_search_service.py) |
| `make_plan` / `graph_traversals` | 질문 표현으로 탐색 이름을 정하는 코드 규칙 | 질문·분석 → `plan.graph` | [planner](../../simple_project_graph/service/trade_planner_service.py) |
| `DataUsagePolicy` | 어떤 원천 파일을 쓸 수 있는지, 영역·기간 제한 판정 | 정책 행 → 허용 원천 파일 ID | [policy](../../simple_project_graph/service/data_usage_service.py) |
| `check_candidate_history` | 후보를 확정 이력처럼 쓴 문장 검출 | 답변·그래프 → 문제 목록 | [verification](../../simple_project_graph/service/trade_verification_service.py) |
| `build_tca_graph.py`, `verify_tca_graph.py` | 그래프 구축, 정합성 대조 | Oracle → Neo4j, 대조 결과 | [tools/data_pipeline](../../tools/data_pipeline/) |

기본판 `simple_graph`는 같은 Repository·Cypher·`TradeGraphSearchService` 구조를 독립 파일로 가지며([repository](../../simple_graph/repository/trade_repository.py)), Verification·Guardrails 대신 `code_check`를 쓰고, 관계 탐색 4종을 묶지 않고 각각 호출해요.

## 9. 제한과 미확인

- 실행 중 Neo4j(Aura)와의 왕복 지연이 응답 시간의 큰 부분이에요(Cypher 호출 수회, 실측은 [평가](../05_평가/평가_검증결과.md)). 최적화는 하지 않았어요.
- Aura Free(1 GB)의 실제 저장 사용량은 **확인하지 않았어요.** 약 480 MB라는 기록은 계산에 의한 **추정치(오차 약 ±30%)**예요.
- 규정과 관세청 품목분류 고시를 잇는 관계(`TCA_CITES_RULE`)는 29건으로 제한적이에요(기록값).
- 평가 기대에 있던 "변경고시를 인용한 연번" 같은 관계는 그래프에 노드·관계로 적재되어 있지 않아 찾지 못하아요([평가 4절](../05_평가/평가_검증결과.md#4-실제-api-검증-기록)의 `G-01`).
- 재변경 **후보**는 같은 종전공문(번호와 일자가 모두 같음)을 인용한 결정이에요. 확정 이력이 아니에요. 일자가 없는 공문은 합치지 않아요.
- 결정 685건 모두 원문 본문이 있어요(2026-12-24 정정). 원천 목차와 본문이 어긋난 연번 93·94 등은 그대로예요.
- 두 항목의 처리: [M3 후속 결함 개선](../05_평가/M3_후속_결함개선.md) · [종전공문 식별 개선 설계](../03_데이터베이스/Neo4j_종전공문_식별_개선설계.md)
- Oracle 보조 조회는 미구현이에요.

## 10. 대표 질문과 실행 예시

**질문: "연번 473 결정이 나중에 재변경됐나요?"** (`simple_project_graph`). 소스 규칙에서 도출한 예시 흐름이며 실제 실행 기록이 아니에요. Agent 사이의 전체 순서는 [Multi-Agent 설계 7.2절](Multi-Agent_설계.md#72-연번-473-결정이-나중에-재변경됐나요-관계-질문-첫-답이-검증에서-걸리는-가정-simple_project_graph)에 있고, 여기서는 Neo4j 쪽 처리만 봐요.

```mermaid
sequenceDiagram
    box rgba(212,167,44,0.20) Supervisor·Planner
    participant PL as TradePlannerService
    end
    box rgba(74,165,106,0.20) 검색 기술
    participant RE as TradeSearchService.find_evidence
    participant GR as TradeGraphSearchService.explore
    participant RP as TradeRepository
    end
    box rgba(63,81,168,0.20) 데이터베이스
    participant NE as Neo4j
    end
    PL-->>RE: plan.search, plan.graph = reclassification
    RE->>RP: 묶음 B select_search_bundle (연번 473 결정 + 검색 사례 + 원문)
    RP->>NE: 고정 Cypher (읽기 전용)
    RE-->>GR: evidence (시작 결정)
    GR->>RP: 묶음 D select_graph_bundle (reclassification 갈래, 시작 결정 최대 3개, 경로 최대 10개)
    RP->>NE: TCA_CITES_PRIOR 또는 TCA_REPLACED_BY 경로 + 허용 경로의 새 결정 원문 (한 호출)
    GR-->>GR: 같은 종전공문 인용은 후보로 표기
    Note over GR: 경로가 없으면 gaps에 한계를 남기고 계속
```

- 선택·생략 조건: 질문에 "재변경·바뀐·종전" 같은 표현이 있을 때만 `reclassification`이 계획에 들어가요. 허용된 결정 원천이 없으면 `RESTRICTED`라 Cypher를 실행하지 않아요.
- 2026-12-18 실제 API 검증에서 연번 617의 종전 고시 질문(`E1-G-01`)은 탐색 결과가 0건이라 보류됐어요. 원천에 연결이 적재되지 않은 관계였고 평가 기대와 모델이 맞지 않았어요([평가 4.2절](../05_평가/평가_검증결과.md#42-simple_project_graph--2026-12-18-전환-후-종단-간-검증-질문-10개)). 이 한계는 숨기지 않고 평가에 그대로 적었어요.
- 관세율 질문(`330499`)의 처리는 5절의 흐름이며 같은 질문의 Oracle 처리와 비교하려면 [RAG 설계 6절](Oracle_RAG_설계.md#6-대표-질문과-실행-예시)을 봐요.

## 11. 장단점

| 장점 | 단점·현재 한계 |
|---|---|
| 결정 사이의 관계를 고정 Cypher로 탐색해요(LLM이 쿼리를 만들지 않음) | 그래프에 적재되지 않은 관계는 찾을 수 없어요(G-01) |
| 실행 중 Oracle이 필요 없고 Oracle과 일치 대조가 전수로 되어 있어요 | Neo4j Aura 원격 왕복 지연이 응답 시간의 큰 부분이에요 |
| 세율을 JSON으로 저장해 노드 수가 작고 Python으로 기준일·정책을 검증해요 | 세율 집계·통계 같은 조건 검색에는 SQL이 유리해요(Oracle 보조 조회는 미구현) |
| 후보와 확정을 구분해 표기해요 | 같은 질문 세트로 RAG와 비교한 평가는 하지 않았어요 |

## 12. 관련 문서

[README](../README.md) · [아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [RAG 설계](Oracle_RAG_설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [평가](../05_평가/평가_검증결과.md) · [Neo4j_초기_그래프_설계.md](../06_작업이력/설계/Neo4j_초기_그래프_설계.md)(이전 시점 설계) · [simple_graph 데이터 조회 상세설계](simple_graph/simple_graph_데이터_조회_상세설계.md) · [simple_project_graph 데이터 조회 상세설계](simple_project_graph/simple_project_graph_데이터_조회_상세설계.md)
