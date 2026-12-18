# 시스템 아키텍처

무역규제 프로젝트(`trade_compliance_assistant`)가 어떤 구성 요소로 이루어지고, 질문 한 건이 화면에서 DB·외부 서비스까지 어떻게 이어지는지 설명한다. 기준은 `main` 커밋 `960ada7`(2026-12-18)에 포함된 소스다([제한과 미구현](#7-제한과-미구현) 참고).

문서 목차: [README](README.md) · [Multi-Agent 설계](multi_agent_design.md) · [RAG 설계](rag_design.md) · [GraphRAG 설계](graphrag_design.md) · [Guardrails 설계](guardrails_design.md) · [평가](evaluation.md)

**범례** (모든 문서의 색상 의미는 같다): 보라 Controller·Workflow·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·GraphRAG·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스 / 회색 외부 서비스·관측·도구. 실선은 호출·데이터 흐름, 점선은 조건부·선택·미구현, 마름모는 분기, 원통은 DB, 둥근 양끝은 START/END다.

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


## 1. 목적과 설계 배경

- **해결하려는 업무:** 물품의 품목분류(HS 번호 찾기)와 관세율, 관련 해석 규정·결정 사례를 공식 근거와 함께 답한다.
- **비교 평가:** 같은 업무를 두 가지 저장 방식(Oracle 관계형 DB, Neo4j 그래프 DB)과 두 가지 실행 수준(기본, 실전)으로 구현해 비교할 수 있게 **독립된 패키지 네 개**를 둔다.
- **정확한 값은 코드가 조회한다:** HS 번호, 관세율, 기준일·유효기간은 SQL·Cypher·Python이 정확히 조회·판정한다. LLM(대규모 언어 모델)은 질문 분석, HS 후보 선택, 답변 작성, 설명 검증에만 쓴다. LLM이 Cypher나 관세율 숫자를 만들지 않는다.

## 2. 네 패키지 비교

네 패키지는 서로 import하지 않는다(소스 전체에서 다른 패키지를 import하는 구문이 없음을 확인했다). 소스는 모두 이 폴더의 상위(`../`)에 있다.

| 패키지 | 실행 DB | 구조 | Guardrails·Langfuse | 답변 검사 | 복구 | 관계 탐색 |
|---|---|---|---|---|---|---|
| [`simple`](../simple/) | Oracle | 경량 Multi-Agent(LangGraph) | 없음 | 코드 검사 `code_check` | 없음(실패 시 보류) | 없음 |
| [`simple_graph`](../simple_graph/) | Neo4j | 경량 Multi-Agent + Graph Agent | 없음 | 코드 검사 `code_check` | 없음(실패 시 보류) | 있음(고정 Cypher 4종) |
| [`simple_project`](../simple_project/) | Oracle | 실전 Multi-Agent(Supervisor, Verification) | 있음 | Verification Agent(코드 + LLM) | 1회(재검색 또는 재생성) | 없음 |
| [`simple_project_graph`](../simple_project_graph/) | Neo4j | 실전 Multi-Agent + Graph Agent | 있음 | Verification Agent(코드 + LLM) | 1회(재검색 또는 재생성) | 있음(고정 Cypher 4종) |

- 두 그래프 패키지(`*_graph`)는 실행 중 Oracle에 접속하지 않는다. Neo4j에 접속할 수 없을 때 Oracle로 자동 전환하지도 않는다.
- 두 Oracle 패키지는 Neo4j를 쓰지 않는다.
- 현재 관세율을 지원하는 나라는 한국뿐이다(데이터 사용 정책, [GraphRAG 설계 5절](graphrag_design.md#5-관세율-조회와-검증)과 [ORACLE_GUIDE 1.1절](ORACLE_GUIDE.md) 참고).

## 3. 시스템 구성도

그림은 한 관점만 담는다. 실행 흐름(Agent 순서)은 [Multi-Agent 설계](multi_agent_design.md), 검색 흐름은 [RAG 설계](rag_design.md)와 [GraphRAG 설계](graphrag_design.md)에 있다.

### 3.1 Oracle 실전 패키지 (`simple_project`)

```mermaid
flowchart TD
    subgraph sg0["화면·제어"]
        UI["streamlit_app.py · main.py<br/>화면·터미널에서 질문 입력"]
        C["TradeController<br/>요청 확인·공유 자원·결과 조립"]
        W["TradeWorkflowService<br/>LangGraph 워크플로 실행"]
    end
    subgraph sg1["업무 서비스 (Service)"]
        GD["TradeGuardService<br/>NeMo Guardrails 안전 검사"]
        PL["TradePlannerService<br/>질문 분석·검색 계획"]
        SE["TradeSearchService<br/>문서 검색·HS 후보·관세율 조회"]
        AN["TradeAnswerService<br/>근거 프롬프트·답변 생성"]
        VE["TradeVerificationService<br/>답변과 근거 대조"]
    end
    subgraph sg2["데이터 접근 (Repository)"]
        RP["TradeRepository<br/>Oracle SQL 조회"]
    end
    subgraph sg3["데이터베이스"]
        DB[("Oracle<br/>TRADE_COMPLIANCE_ASSISTANT")]
    end
    subgraph sg4["외부 서비스·관측"]
        AI["OpenAI API<br/>질문 분석·답변·검증·임베딩"]
        LF["Langfuse<br/>실행 추적"]
    end

    UI -->|"호출"| C
    C -->|"호출"| W
    W --> GD
    W --> PL
    W --> SE
    W --> AN
    W --> VE
    PL -->|"정책·품명 확인"| SE
    SE --> RP
    RP -->|"읽기 전용 SQL"| DB
    PL --> AI
    SE --> AI
    AN --> AI
    VE --> AI
    GD --> AI
    W -.->|"실행 기록"| LF
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class UI,C,W ctrl
    class PL sup
    class AN agent
    class SE,RP search
    class GD,VE guard
    class DB db
    class AI,LF ext
```

### 3.2 Neo4j 실전 패키지 (`simple_project_graph`)

Oracle 판과 달리 Repository가 Neo4j를 읽고, 관계 탐색을 맡는 `TradeGraphSearchService`가 추가된다.

```mermaid
flowchart TD
    subgraph sg0["화면·제어"]
        UI["streamlit_app.py · main.py<br/>화면·터미널에서 질문 입력"]
        C["TradeGraphController<br/>요청 확인·공유 자원·결과 조립"]
        W["TradeWorkflowService<br/>LangGraph 워크플로 실행"]
    end
    subgraph sg1["업무 서비스 (Service)"]
        GD["TradeGuardService<br/>NeMo Guardrails 안전 검사"]
        PL["TradePlannerService<br/>질문 분석·검색 계획"]
        SE["TradeSearchService<br/>문서 검색·HS 후보·관세율 조회"]
        GS["TradeGraphSearchService<br/>고정 Cypher 관계 탐색"]
        AN["TradeAnswerService<br/>근거 프롬프트·답변 생성"]
        VE["TradeVerificationService<br/>답변과 근거 대조"]
    end
    subgraph sg2["데이터 접근 (Repository)"]
        RP["TradeRepository<br/>Neo4j 고정 Cypher 조회"]
    end
    subgraph sg3["데이터베이스"]
        DB[("Neo4j<br/>M3 그래프 m3_20261218")]
    end
    subgraph sg4["외부 서비스·관측"]
        AI["OpenAI API<br/>질문 분석·답변·검증·임베딩"]
        LF["Langfuse<br/>실행 추적"]
    end

    UI -->|"호출"| C
    C -->|"호출"| W
    W --> GD
    W --> PL
    W --> SE
    W --> GS
    W --> AN
    W --> VE
    PL -->|"정책·품명 확인"| SE
    SE --> RP
    GS --> RP
    RP -->|"읽기 전용 Cypher"| DB
    PL --> AI
    SE --> AI
    AN --> AI
    VE --> AI
    GD --> AI
    W -.->|"실행 기록"| LF
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class UI,C,W ctrl
    class PL sup
    class AN agent
    class SE,GS,RP search
    class GD,VE guard
    class DB db
    class AI,LF ext
```

`simple`·`simple_graph`는 위 그림에서 `TradeGuardService`, `TradeVerificationService`, Langfuse가 없고 `TradeWorkflowService.check_work`(`code_check`)가 코드로 답변을 검사한다. 두 패키지의 Controller는 각각 `TradeController`(`simple`), `TradeGraphController`(`simple_graph`)다.

### 3.3 그래프 데이터 구축 경로 (질의 실행과 별개)

Neo4j 그래프는 질문에 답하는 동안 Oracle에서 읽어 오지 않는다. 미리 Oracle 원본에서 만들어 적재하고, 읽기 전용으로 대조한다. 아래는 **데이터 구축·검증 도구**의 경로이며 질의 실행 경로가 아니다.

```mermaid
flowchart TD
    subgraph sg0["원본"]
        OR[("Oracle 원본 업무 DB<br/>읽기 전용")]
    end
    subgraph sg1["구축·검증 도구 (tools/data_pipeline)"]
        BU["build_tca_graph.py<br/>노드·관계·세율 JSON 변환과 적재"]
        VE["verify_tca_graph.py<br/>Oracle과 Neo4j 정합성 대조 X1~X12"]
        SN["snapshot_tca_graph.py<br/>적재된 그래프 읽기와 비TCA 데이터 지문"]
    end
    subgraph sg2["그래프"]
        NE[("Neo4j M3 그래프")]
    end

    OR -->|"읽기 전용 SQL"| BU
    BU -->|"MERGE 적재(확인 값 필요)"| NE
    OR --> VE
    NE --> SN
    SN --> VE
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class OR,NE db
    class BU,VE,SN ext
```

- 도구는 모두 [`tools/data_pipeline/`](../tools/data_pipeline/)에 있다. `build_tca_graph.py`는 기본이 dry-run(쓰기 없음)이고, 실제 적재에는 `--execute`와 `--confirm-database` 확인 값이 필요하다.
- 2026-12-18에 M3 모델(`m3_20261218`)을 적재하고 대조했다는 결과는 [GraphRAG 설계 7절](graphrag_design.md#7-oracle-원본-대조와-구축-경로)과 [평가](evaluation.md)에 실측과 기록 출처를 구분해 적었다. 이 문서 작성 중에는 Neo4j·Oracle에 접속하지 않았으므로 현재 DB 상태를 새로 확인한 것은 아니다.

### 3.4 검색 기술 지도 (기술 사이의 결합)

검색·조회 기술을 한 그림에 모았다. 어떤 패키지에서 어떻게 실행되는지는 각 설계 문서가 정본이다. 하이브리드 검색은 벡터 검색과 BM25 결과를 RRF로 합치는 것을 가리키는 설명용 이름이며, 소스에는 `rrf_fusion`으로 구현되어 있다. HS·HSK 정확 조회는 순위 검색이 아니라 번호·기준일 조건으로 읽는 SQL(Oracle) 또는 고정 Cypher(Neo4j)이고, 세율은 이 방식으로만 가져온다.

```mermaid
flowchart TD
    Q["질문 분석 결과<br/>analysis · plan"]
    subgraph SEM["의미 검색: 표현이 달라도 뜻이 비슷한 청크"]
        VEC["벡터 검색<br/>Cosine Similarity (임베딩 1536차원)"]
    end
    subgraph LEX["단어 검색: 정확한 단어·품명"]
        BM["BM25 키워드 검색<br/>Kiwi 형태소 + rank_bm25 (파이썬 메모리)"]
    end
    HYB["Hybrid Search 결합<br/>RRF 순위 결합 rrf_fusion"]
    subgraph EXA["정확 조회: 번호·기준일로 정확히 읽기"]
        EXC["HS·HSK 번호 · 연번 정확 조회<br/>세율·결정 원문"]
    end
    subgraph REL["관계 탐색: 연결을 따라가기 (Neo4j만)"]
        MH["Cypher 관계 탐색<br/>Multi-hop 4종"]
    end
    EV["근거 문서 evidence · tariffs · graph"]
    Q --> VEC
    Q --> BM
    VEC --> HYB
    BM --> HYB
    Q -->|"코드·연번이 있을 때"| EXC
    Q -.->|"관계 표현이 있을 때만"| MH
    HYB --> EV
    EXC --> EV
    MH -.-> EV
    class Q sup
    class EV agent
    class VEC,BM,HYB,EXC,MH search
```

| 기술 | 실제 구현 | 실행 조건 | 사용 패키지 | 상세 |
|---|---|---|---|---|
| 벡터 의미 검색(코사인) | Oracle `VECTOR_DISTANCE(..., COSINE)` / Neo4j 벡터 인덱스 `TCA_CHUNK_EMBEDDING`(코사인) | `plan.search`가 참일 때 | 네 패키지 | [RAG 3절](rag_design.md#3-검색-처리-흐름-find_evidence), [GraphRAG 3절](graphrag_design.md#3-검색-neo4j-벡터--python-bm25--rrf) |
| BM25 키워드·단어 검색 | `Corpus.search_chunks`, `search_headings`(HS 품명 검색)의 `rank_bm25.BM25Okapi`. DB가 아닌 파이썬 메모리 | 위와 같음(품명 검색은 HS 후보 선택 때) | 네 패키지 | 위와 같음 |
| RRF 순위 결합(Hybrid) | `rrf_fusion`(`RRF_C = 60`), 검색문이 여럿이면 `merge_hits`가 다시 결합 | 벡터·BM25가 모두 실행될 때 | 네 패키지(`merge_hits`는 project 계열) | 위와 같음 |
| HS·HSK·연번 정확 조회 | Oracle SQL JOIN(`select_rates` 등) / Neo4j 고정 Cypher(`select_rate_codes`, `select_decision_ids_by_entry` 등) | 질문에 HS·HSK 코드나 연번이 있고 정책이 허용할 때 | 네 패키지 | [RAG 4절](rag_design.md#4-정형-조회와-sql-join), [GraphRAG 4~5절](graphrag_design.md#4-고정-cypher와-관계-탐색) |
| Cypher 관계 탐색(Multi-hop) | `reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy` | `plan.graph`에 탐색 이름이 있을 때(질문의 관계 표현) | `simple_graph`, `simple_project_graph`만 | [GraphRAG 4.1절](graphrag_design.md#41-관계-탐색-4종-multi-hop) |

### 3.5 Oracle RAG와 Neo4j GraphRAG의 기술 차이

두 방식은 **같은 BM25·RRF 코드(복사본)**를 쓰고, 벡터 검색과 정형 조회가 서로 다른 DB에서 실행되며, 관계 탐색은 Neo4j에만 있다. 질의 실행에서 서로를 호출하지 않는다.

```mermaid
flowchart TD
    subgraph ORA["Oracle RAG (simple · simple_project)"]
        O1["벡터 검색<br/>Oracle VECTOR_DISTANCE 코사인"]
        O2["BM25 · RRF<br/>파이썬 메모리"]
        O3["SQL JOIN 정형 조회<br/>결정 원문 · 관세율"]
        O4["관계 탐색 없음"]
    end
    subgraph NEO["Neo4j GraphRAG (simple_graph · simple_project_graph)"]
        N1["벡터 검색<br/>Neo4j 벡터 인덱스 코사인"]
        N2["BM25 · RRF<br/>파이썬 메모리"]
        N3["고정 Cypher 정확 조회<br/>결정 원문 · rates_json 세율"]
        N4["Cypher 관계 탐색 Multi-hop<br/>reclassification · same_hs6 · same_rule · hs_hierarchy"]
    end
    ODB[("Oracle")]
    NDB[("Neo4j")]
    O1 --> ODB
    O3 --> ODB
    N1 --> NDB
    N3 --> NDB
    N4 --> NDB
    class O1,O2,O3,N1,N2,N3,N4 search
    class ODB,NDB db
    class O4 ext
```

- 비교 대상은 같은 질문에 대한 **기술 구성**이며 정확도·속도의 우열이 아니다. 같은 조건의 비교 평가는 하지 않았다([평가 5절](evaluation.md#5-미검증-항목과-측정하지-않은-것)).
- `simple`·`simple_graph`(기본판)는 검색문이 하나라 `merge_hits` 단계가 없다.

## 4. 계층과 구성 요소

호출 방향은 View → Controller → Workflow → Service → Repository → DB 순이다. 아래 표는 `simple_project`·`simple_project_graph`를 기준으로 하고, 패키지마다 파일명이 다르면 함께 적었다.

| 기술명 / 실제 구현 | 한글 역할 | 주요 입력·출력 | 소스 경로 |
|---|---|---|---|
| `answer_trade_question`, `answer_trade_graph_question` | 화면·CLI·평가가 부르는 진입 함수 | 질문 → `TradeResult` | [simple_project](../simple_project/controller/trade_controller.py), [simple_project_graph](../simple_project_graph/controller/trade_graph_controller.py), [simple](../simple/controller/trade_controller.py), [simple_graph](../simple_graph/controller/trade_graph_controller.py) |
| `TradeController`, `TradeGraphController` | 입력 확인, 공유 자원(Repository·OpenAI Client) 확보, Workflow 실행, 결과 조립 | 질문 → `TradeResult` | 위와 같음 |
| `TradeWorkflowService` | LangGraph `StateGraph`의 노드·Edge 등록과 실행 | 질문 → 최종 `TradeState` | [project](../simple_project/service/trade_workflow_service.py), [project_graph](../simple_project_graph/service/trade_workflow_service.py), [simple](../simple/service/trade_workflow_service.py), [simple_graph](../simple_graph/service/trade_workflow_service.py) |
| `trade_supervisor_service.decide` | 규칙 기반 다음 Agent·종료 판단(클래스 없음, 함수) | `TradeState` → 다음 Agent와 이유 | [project](../simple_project/service/trade_supervisor_service.py), [project_graph](../simple_project_graph/service/trade_supervisor_service.py) |
| `TradePlannerService` | 질문 분석과 검색 계획, 근거 부족 시 검색문 재작성 | 질문 → 분석·기준일·`SearchPlan` | [project](../simple_project/service/trade_planner_service.py), [project_graph](../simple_project_graph/service/trade_planner_service.py) |
| `TradeSearchService` | 결정 사례·규정 검색, HS 후보 선택, 관세율 조회 | 분석 → 근거 문서·HS 후보·관세율 문서 | [project](../simple_project/service/trade_search_service.py), [project_graph](../simple_project_graph/service/trade_search_service.py) |
| `TradeGraphSearchService` | 고정 Cypher 4종 관계 탐색(그래프 패키지만) | 질문·분석·사례 → 경로·추가 결정 문서 | [project_graph](../simple_project_graph/service/trade_graph_search_service.py), [simple_graph](../simple_graph/service/trade_graph_search_service.py) |
| `TradeAnswerService` | 근거 프롬프트 구성, 답변 생성, 인용·세율·번호 코드 검사, 안내 문구 | 근거 → 답변 텍스트 | [project](../simple_project/service/trade_answer_service.py), [project_graph](../simple_project_graph/service/trade_answer_service.py) |
| `TradeVerificationService` | 답변과 근거 대조(코드 검사 + LLM), 판정만 하고 복구는 Supervisor가 결정 | 답변·근거 → `VerificationReport` | [project](../simple_project/service/trade_verification_service.py), [project_graph](../simple_project_graph/service/trade_verification_service.py) |
| `TradeGuardService` | 질문·검색 자료·답변 안전 검사(NeMo Guardrails) | 텍스트 → 통과 또는 차단·보류 결과 | [project](../simple_project/service/trade_guard_service.py), [project_graph](../simple_project_graph/service/trade_guard_service.py) |
| `DataUsagePolicy` | 어떤 원천 파일을 어떤 용도로 써도 되는지 판정 | 정책 행 → 허용 원천 파일 ID | [project](../simple_project/service/data_usage_service.py), [project_graph](../simple_project_graph/service/data_usage_service.py) |
| `TradeRepository`(Oracle) | `trade_repository.sql`의 SQL을 바인드로 실행 | 조건 → 행·근거 문서 | [simple_project](../simple_project/repository/trade_repository.py)·[SQL](../simple_project/repository/trade_repository.sql) |
| `TradeRepository`(Neo4j) | `trade_repository.cypher`의 고정 Cypher를 읽기 전용으로 실행 | 조건 → 행·근거 문서 | [simple_project_graph](../simple_project_graph/repository/trade_repository.py)·[Cypher](../simple_project_graph/repository/trade_repository.cypher) |
| `tracing.py` | Langfuse 추적 설정, 원문 전송 제한(project 계열) | 실행 → Trace | [project](../simple_project/tracing.py), [project_graph](../simple_project_graph/tracing.py) |
| `performance.py` | 요청별 시간·호출 수 기록(`REQUEST_ID`) | 단계 시간 → `performance.log` | [project](../simple_project/performance.py), [project_graph](../simple_project_graph/performance.py) |

### 4.1 클래스 관계 (`simple_project_graph`)

```mermaid
classDiagram
    class TradeGraphController {
        요청 확인 · 공유 자원 · 결과 조립
        answer()
        create_workflow()
        build_result()
    }
    class TradeWorkflowService {
        StateGraph 구성과 실행
        run()
        build()
    }
    class TradePlannerService {
        질문 분석 · 검색 계획
        plan()
        replan()
    }
    class TradeSearchService {
        문서 검색 · HS 후보 · 관세율
        find_evidence()
        hs_candidates()
        tariffs()
    }
    class TradeGraphSearchService {
        고정 Cypher 관계 탐색
        explore()
    }
    class TradeAnswerService {
        근거 프롬프트 · 답변 생성
        build_prompt()
        generate()
    }
    class TradeVerificationService {
        답변 판정
        review()
    }
    class TradeGuardService {
        입력 · 문서 · 출력 안전 검사
        check_input()
        check_documents()
        check_output()
    }
    class TradeRepository {
        Neo4j 고정 Cypher 조회
        select()
        traverse()
        rates_for()
    }
    TradeGraphController --> TradeWorkflowService : 만들어 실행
    TradeWorkflowService --> TradePlannerService
    TradeWorkflowService --> TradeSearchService
    TradeWorkflowService --> TradeGraphSearchService
    TradeWorkflowService --> TradeAnswerService
    TradeWorkflowService --> TradeVerificationService
    TradeWorkflowService --> TradeGuardService
    TradePlannerService --> TradeSearchService
    TradeSearchService --> TradeRepository
    TradeGraphSearchService --> TradeRepository
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    cssClass "TradeGraphController,TradeWorkflowService" ctrl
    cssClass "TradePlannerService" sup
    cssClass "TradeSearchService,TradeGraphSearchService,TradeRepository" search
    cssClass "TradeAnswerService" agent
    cssClass "TradeVerificationService,TradeGuardService" guard
```

`TradeSearchService`와 `TradeGraphSearchService`는 `TradeController` 쪽에서 같은 `TradeRepository` 하나를 받는다(`TradeSearchService(client, repository)`, `TradeGraphSearchService(repository)`). Supervisor는 클래스가 아니라 `trade_supervisor_service.decide` 함수이므로 위 그림에 클래스로 그리지 않았다.

## 5. 공유 자원과 관측

- project 계열 Controller는 `shared_resources()`(`lru_cache`)로 Repository와 OpenAI Client를 프로세스에서 하나만 만들어 공유하고, 프로세스 종료 때 `close_shared_resources`로 정리한다. `warm_up()`은 화면 시작 때 검색용 `Corpus`(BM25 색인)를 미리 만든다. 데이터 사용 정책이 요청 처리 중에 바뀌면 이전 정책으로 만든 결과를 버린다(`POLICY_CHANGED_ANSWER`).
- 요청마다 `REQUEST_ID` 하나로 `logs/trade_compliance_assistant/<패키지>/<날짜>/`의 `replay.sql`(Oracle 패키지)·`replay.cypher`(Neo4j 패키지)·`performance.log`와 `trace.jsonl`을 연결한다. `replay.*` 한 파일에 쿼리 기록과 복사 실행용 본문이 함께 들어 있고, 프로젝트 계열의 `performance.log`·`trace.jsonl` 에는 Langfuse `trace_id` 가 남는다. pytest 실행의 쿼리 로그는 `<패키지>/pytest/<날짜>/` 로 분리된다. 로그 폴더는 Git에서 제외된다.
- Langfuse 추적은 project 계열만 쓰며, 설정이 없으면 추적만 건너뛰고 실행은 계속한다. 상세는 [Guardrails 설계](guardrails_design.md).

## 6. 현재 구현과 목표 설계

| 항목 | 현재 구현(`960ada7`) | 목표 설계 / 미구현 |
|---|---|---|
| Oracle RAG 두 패키지 | 구현됨. 벡터·키워드·RRF + SQL JOIN 정형 조회 | RDB 구조를 더 활용하는 보완은 향후 과제 |
| Neo4j GraphRAG 두 패키지 | **전환 완료.** 실행 중 Oracle 접속 0건(시험이 감시), 세율은 `rates_json`을 Python으로 검증 | — |
| Oracle 보조 조회 | **미구현 향후 선택 기능.** 기본 실행·장애 대응·비교 평가 경로에서 쓰지 않음 | 세율 조건 전체 품목 검색, 집계·통계에 한해 선택 도입 가능 |
| 고급 RAG 기법(`advanced_search_service.py`: Query Rewriting, Query Decomposition, HyDE, Corrective RAG) | 코드 파일은 있으나 **어떤 Workflow에도 연결되지 않음.** Controller는 `technique`를 받으면 `NotImplementedError`를 낸다 | 새 검색 계층에 연결하는 작업은 하지 않았다 |
| RAG와 GraphRAG의 직접 비교 평가 | 같은 질문 세트의 동시 비교 실행은 하지 않았다 | [평가](evaluation.md) 참고 |

## 7. 제한과 미구현

- 이 문서는 커밋된 소스(`960ada7`)를 기준으로 한다. 이 커밋에는 관세 직접 질의 정형 답변(내부 명칭 L2, [Multi-Agent 설계 8절](multi_agent_design.md#8-l2-정형-답변-관세-직접-질의))이 `simple_project`·`simple_project_graph`에 들어 있다. 문서를 쓰기 시작한 `602dc4d`에는 이 변경이 없었고, 작업 중 `960ada7`이 반영되어 기준을 옮겼다. 정형 답변은 한 건의 시험(`test_trade_e2_direct_answer.py`)이 추가되었지만 실제 API로 이 커밋을 검증한 기록은 확인하지 못했다([평가 5절](evaluation.md#5-미검증-항목과-측정하지-않은-것)).
- 소스 일부 주석과 `tracing.py`에는 Oracle 시절 표기(예: Langfuse Trace 이름의 `oracle`)가 남아 있다. `tracing.py`는 두 project 패키지가 같은 내용을 유지해야 하는 파일이라 이번에 바꾸지 않았다.
- `ORACLE_GUIDE.md` 7.2·7.5절은 삭제된 `trade_graph_repository.*`를 가리키고, `database/09_NEO4J_GRAPH_DESIGN.md`는 세율을 싣지 않던 2026-12-16 설계다. 현재 소스는 `repository/trade_repository.py`와 `.cypher`, M3 모델이다. 기존 문서는 고치지 않았으므로 두 문서와 이 문서가 다르면 이 문서와 소스를 따른다.

## 8. 장단점

| 장점 | 단점·현재 한계 |
|---|---|
| 네 패키지가 서로 import하지 않아 구조를 독립적으로 비교할 수 있다 | 같은 로직이 패키지마다 복사되어 수정이 중복된다 |
| Controller·Service·Repository 계층이 분리되어 DB 교체(Oracle/Neo4j)가 Repository에 갇힌다 | 공유 자원(`shared_resources`)의 수명과 정리 규칙을 알아야 한다 |
| 질의 실행과 데이터 구축 도구가 분리되어 있다 | 구축·대조 경로는 평가용 DB 접근이 필요해 문서만으로 재현하기 어렵다 |

## 9. 관련 문서

[README](README.md)(디렉터리 구조와 권장 분석 순서 포함) · [Multi-Agent 설계](multi_agent_design.md) · [RAG 설계](rag_design.md) · [GraphRAG 설계](graphrag_design.md) · [Guardrails 설계](guardrails_design.md) · [평가](evaluation.md) · [개발 이력](development_history.md)
