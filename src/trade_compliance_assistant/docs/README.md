# 무역 업무 지원 (`trade_compliance_assistant`)

물품의 **품목분류(HS 번호)와 관세율**을 공식 품목분류 결정 사례, 관세율표 해석 규정, HS 품명, 관세율표에서 찾아 출처가 붙은 답으로 알려 주는 질의응답 프로젝트다. 같은 업무를 **Oracle 관계형 DB 기반 RAG**와 **Neo4j 그래프 DB 기반 GraphRAG**로, 각각 기본판과 실전판(Multi-Agent·Guardrails·Verification)으로 구현한 **독립 패키지 네 개**를 비교할 수 있다. 기준은 `main` 커밋 `960ada7`(2026-12-18)이며, 관세율은 한국만 지원한다.

- **RAG**(Retrieval-Augmented Generation, 검색 증강 생성): 질문에 답하기 전에 공식 자료에서 근거를 먼저 찾고 그 근거로만 답하게 하는 방식이다.
- **GraphRAG**: 결정 사례·HS 번호·규정을 노드와 관계로 저장하고 연결을 따라가 관련 근거를 찾는 RAG다.
- **Multi-Agent**: 질문 분석, 검색, 정형 조회, 답변, 검증을 역할별 단계(Agent)로 나누고 규칙 기반 Supervisor가 질문에 맞게 배정하는 구조다.

정확해야 하는 값(HS 번호, 관세율, 기준일·유효기간, 사용 정책)은 SQL·Cypher·Python이 조회·판정하고, LLM은 질문 분석, HS 후보 선택, 답변 작성, 설명 검증에만 쓴다. LLM이 Cypher나 세율 숫자를 만들지 않는다.

## 주요 기능과 기술 스택

| 기능 | 설명 |
|---|---|
| 품목분류 | 결정 사례·해석 규정(통칙·주)·HS 품명에서 후보와 근거를 찾아 출처와 함께 제시. 최종 분류를 단정하지 않음 |
| 관세율 조회 | 한국 수입 관세율을 HS 번호·기준일로 정확히 조회해 표로 표시(LLM이 세율을 만들지 않음) |
| 결정 사이의 관계(그래프 패키지) | 재변경 후보, 같은 HS 번호·같은 통칙 결정, HS 계층을 고정 Cypher로 탐색 |
| 안전·검증(실전판) | 입력·문서·출력 안전 검사, 답변과 근거 대조, 보류·복구 |

기술 스택: Python 3.12+, LangGraph/LangChain, OpenAI API(`gpt-6-luna`, `text-embedding-3-small`), Oracle(SQL·Vector Search), Neo4j(Cypher·벡터 인덱스), Kiwi + `rank_bm25`, NeMo Guardrails, Langfuse, Streamlit, RAGAS. 자세한 내용은 [프로젝트 개요](project_overview.md)에 있다.

## 네 패키지 비교

| 패키지 | 실행 DB | 구조 | Guardrails·Langfuse | 답변 검사·복구 | 관계 탐색 |
|---|---|---|---|---|---|
| [`simple`](../simple/) | Oracle | 경량 Multi-Agent | 없음 | 코드 검사, 복구 없음 | 없음 |
| [`simple_project`](../simple_project/) | Oracle | 실전 Multi-Agent | 있음 | Verification Agent, 복구 1회 | 없음 |
| [`simple_graph`](../simple_graph/) | Neo4j | 경량 Multi-Agent | 없음 | 코드 검사, 복구 없음 | 고정 Cypher 4종 |
| [`simple_project_graph`](../simple_project_graph/) | Neo4j | 실전 Multi-Agent | 있음 | Verification Agent, 복구 1회 | 고정 Cypher 4종 |

네 패키지는 서로 import하지 않는다. 두 그래프 패키지는 실행 중 Oracle에 접속하지 않으며, Oracle 보조 조회는 **미구현인 향후 선택 기능**이다.

## 핵심 구성도

간략한 전체 구성도다. 세부 구성도는 [아키텍처](architecture.md), Multi-Agent 흐름은 [Multi-Agent 설계](multi_agent_design.md), 검색 흐름은 [RAG 설계](rag_design.md)·[GraphRAG 설계](graphrag_design.md)에 있다.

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


```mermaid
flowchart TD
    subgraph sg0["입력"]
        U["사용자 질문<br/>Streamlit 화면 · CLI"]
    end
    subgraph sg1["Oracle RAG 패키지"]
        P1["simple · simple_project<br/>Oracle RAG 패키지"]
    end
    subgraph sg2["Neo4j GraphRAG 패키지"]
        P2["simple_graph · simple_project_graph<br/>Neo4j GraphRAG 패키지"]
    end
    subgraph sg3["데이터베이스"]
        OR[("Oracle<br/>관계형 업무 DB")]
        NE[("Neo4j<br/>M3 그래프")]
    end
    subgraph sg4["외부 서비스·도구"]
        AI["OpenAI API<br/>분석 · 답변 · 검증 · 임베딩"]
        BU["tools/data_pipeline<br/>그래프 구축·대조 도구(질의 경로 아님)"]
    end

    U --> P1
    U --> P2
    P1 -->|"SQL 읽기 전용"| OR
    P2 -->|"Cypher 읽기 전용"| NE
    P1 --> AI
    P2 --> AI
    OR -->|"읽기 전용"| BU
    BU -.->|"적재·대조"| NE
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class P1,P2 ctrl
    class OR,NE db
    class U,AI,BU ext
```

## 디렉터리 구조

네 패키지는 같은 계층 구조(MVC에 가까운 Controller·Service·Repository)를 갖고 서로 import하지 않는다. 아래는 현재 소스에서 확인한 구조다.

```text
src/trade_compliance_assistant/
├─ simple/                  Oracle 기본 RAG        (client/ 외부 관세 조회 포함)
├─ simple_project/          Oracle 실전 RAG        (+ Guardrails, Verification, tracing.py)
├─ simple_graph/            Neo4j 기본 GraphRAG    (+ trade_graph_search_service.py)
├─ simple_project_graph/    Neo4j 실전 GraphRAG
│    ├─ main.py             CLI 진입점
│    ├─ config.py           상수·모델·접속 설정
│    ├─ controller/         trade_graph_controller.py   요청 처리·자원 관리
│    ├─ service/            trade_workflow_service.py   LangGraph 워크플로
│    │                      trade_supervisor_service.py 규칙 기반 Supervisor
│    │                      trade_planner / search / graph_search / answer / verification / guard
│    │                      guardrails_config/          NeMo Guardrails 설정(YAML)
│    ├─ repository/         trade_repository.py + trade_repository.cypher (Oracle 패키지는 .sql)
│    ├─ model/              State·근거·검색·세율 모델
│    └─ view/               streamlit_app.py, result_view.py
├─ evaluation/              검색·답변 평가 모듈 (구현과 독립)
├─ tools/                   evaluate.py, data_pipeline/ (적재·그래프 구축·대조)
└─ docs/                    이 문서들
```

패키지별 파일 목록의 차이는 [아키텍처 2절](architecture.md#2-네-패키지-비교)을 본다. `simple`·`simple_graph`에는 `client/`(외부 관세 조회 클라이언트)가 있고 `simple_project*`에는 `tracing.py`와 `guardrails_config/`가 있다.

## 상세 문서

| 문서 | 내용 |
|---|---|
| [프로젝트 개요](project_overview.md) | 목적, 지원 범위, 구현 버전별 특징, 기술 스택, 한계 |
| [시스템 아키텍처](architecture.md) | 네 패키지의 역할과 실행 DB, Controller·Service·Repository·DB·외부 서비스 연결, 현재 구현과 목표 설계 |
| [Multi-Agent 설계](multi_agent_design.md) | LangGraph `StateGraph`·공유 State, 규칙 기반 Supervisor의 배정·종료·복구, 각 Agent의 실제 구현 |
| [Oracle RDB RAG 설계](rag_design.md) | SQL JOIN·정형 조회, 벡터·키워드(BM25)·RRF, 검색 결과와 관세율 조회의 연결 |
| [Neo4j GraphRAG 설계](graphrag_design.md) | 독립 Neo4j 검색, 고정 Cypher, 관계 탐색(Multi-hop), M3 `rates_json` 관세율 검증, Oracle 대조 경로 |
| [Guardrails·Verification 설계](guardrails_design.md) | 입력·문서·출력 안전 검사, 답변 근거 검증, 보류·차단·복구 정책 |
| [평가와 검증 결과](evaluation.md) | 실측·계산값·추정·미검증 구분, Oracle 대조 결과, 실제 API 검증 기록 |
| [개발 이력](development_history.md) | 주요 기술 변화와 이전·현재 구조의 차이 |
| [Oracle Simple RAG 가이드](ORACLE_GUIDE.md) | 적재·실행·정책·한계 등 기존 상세 안내(일부는 아래 안내 참고) |
| [Simple 기준 모델](SIMPLE_BASELINE.md) | 기본판 `simple`의 기능·검색·검증·제한 |
| [평가용 질문 세트](QUESTION_SET.md) | 질문 40개와 예상 탐색 경로 |
| [데이터 출처와 수집 방법](DATA_SOURCES.md) | 원천 파일의 제공 기관·이용 조건·가공 |
| [DB 설계 문서](database/) | 원천 분석, 엔티티·테이블 설계, ERD, 테이블 명세, 논리 관계, 제약, Neo4j 설계(이전 시점) |

## 권장 읽기와 소스 분석 순서

문서는 위에서 아래로 읽으면 전체에서 세부로 내려가도록 이어져 있다.

1. [프로젝트 개요](project_overview.md) → [아키텍처](architecture.md): 무엇을 하는지, 어떤 계층으로 이어지는지.
2. [Multi-Agent 설계](multi_agent_design.md): 질문 한 건이 Agent를 거쳐 가는 과정.
3. [RAG 설계](rag_design.md) → [GraphRAG 설계](graphrag_design.md): 검색 알고리즘과 데이터 조회의 차이.
4. [Guardrails 설계](guardrails_design.md) → [평가](evaluation.md) → [개발 이력](development_history.md): 안전·검증, 측정 결과와 한계, 변천.

소스는 기능이 가장 많은 `simple_project_graph`부터 같은 순서로 읽는 것을 권한다(대응하는 `simple_project`와 비교하면 Oracle 쪽 차이를 알 수 있다).

| 순서 | 소스 | 볼 것 |
|---|---|---|
| 1 | [`main.py`](../simple_project_graph/main.py) → [`trade_graph_controller.py`](../simple_project_graph/controller/trade_graph_controller.py) | 진입점, 자원 생성, 질문 실행 |
| 2 | [`trade_workflow_service.py`](../simple_project_graph/service/trade_workflow_service.py) | `StateGraph` 구성과 Agent 노드 |
| 3 | [`trade_supervisor_service.py`](../simple_project_graph/service/trade_supervisor_service.py) | `decide`, `after_verification`의 규칙 |
| 4 | [`agent_state_model.py`](../simple_project_graph/model/agent_state_model.py) | 공유 State(`TradeState`) 키 |
| 5 | [`trade_planner_service.py`](../simple_project_graph/service/trade_planner_service.py), [`question_analysis_service.py`](../simple_project_graph/service/question_analysis_service.py) | 질문 분석과 실행 계획 |
| 6 | [`trade_search_service.py`](../simple_project_graph/service/trade_search_service.py), [`trade_graph_search_service.py`](../simple_project_graph/service/trade_graph_search_service.py) | 벡터·BM25·RRF, 그래프 탐색 |
| 7 | [`trade_repository.py`](../simple_project_graph/repository/trade_repository.py), [`trade_repository.cypher`](../simple_project_graph/repository/trade_repository.cypher) | 고정 Cypher, 관세율 `rates_for` |
| 8 | [`trade_answer_service.py`](../simple_project_graph/service/trade_answer_service.py), [`trade_verification_service.py`](../simple_project_graph/service/trade_verification_service.py), [`trade_guard_service.py`](../simple_project_graph/service/trade_guard_service.py) | 답변 생성, 근거 검증, 안전 검사 |

> **기존 문서와 현재 구조가 다른 곳.** [ORACLE_GUIDE.md](ORACLE_GUIDE.md) 1.2·1.3절 일부와 7.2·7.5절의 `trade_graph_repository.*` 경로, 그리고 [database/09_NEO4J_GRAPH_DESIGN.md](database/09_NEO4J_GRAPH_DESIGN.md)(세율·원문·벡터를 싣지 않던 2026-12-16 설계)는 그래프 패키지를 Neo4j 단독으로 전환하기 전(2026-12-18 이전)의 설명이다. 현재 구조는 위 [GraphRAG 설계](graphrag_design.md)와 소스(`repository/trade_repository.py`·`trade_repository.cypher`)를 따른다. 기존 문서는 바꾸지 않았다.

## 실행

공통 준비: 프로젝트 루트에서 `uv sync --locked`로 환경을 만든다. `.env`와 Oracle Wallet은 Git에 넣지 않으며 프로젝트 안으로 복사하지 않는다. 접속 설정은 `.env`에 둔다.

| 패키지 | 필요한 설정 |
|---|---|
| `simple`, `simple_project` | `ORACLE_*`(Wallet, `ACADEMY_USER` 읽기 전용), `OPENAI_API_KEY` |
| `simple_graph`, `simple_project_graph` | `NEO4J_*` 또는 `TRADE_NEO4J_*`(`URI`·`USERNAME`·`PASSWORD`·`DATABASE`), `OPENAI_API_KEY` (Oracle 불필요) |
| `simple_project`, `simple_project_graph`(선택) | Langfuse 설정. 없으면 추적만 건너뛴다 |

```bash
# 질문 한 건 실행 (<패키지>: simple, simple_project, simple_graph, simple_project_graph)
uv run python -m trade_compliance_assistant.<패키지>.main "330499 를 한국으로 수입하면 관세율은?"
uv run python -m trade_compliance_assistant.<패키지>.main "질문" --search-only   # 답변 생성 없이 검색만

# 화면
uv run streamlit run src/trade_compliance_assistant/<패키지>/view/streamlit_app.py
```

- 질문 한 건마다 OpenAI API 호출 비용이 든다(검색 전용에서도 질문 분석·안전 검사·임베딩은 호출한다). 평가·검증의 유료 호출 규모는 [평가](evaluation.md)를 본다.
- `--verbose`(SQL 로그 출력)는 `simple`·`simple_graph`에 있다. 요청 로그는 `logs/trade_compliance_assistant/<패키지>/<날짜>/`에 `REQUEST_ID`로 연결되어 쌓이며 Git에서 제외된다.
- 위 실행 명령과 필요 설정은 각 패키지 `main.py`·`config.py`와 [ORACLE_GUIDE 7.1절](ORACLE_GUIDE.md)의 안내를 확인한 것이며, 이 문서를 쓰면서 실행하지는 않았다.

문서 기준: 소스는 `main` 커밋 `960ada7`이다. 작업 트리에서 진행 중인 로그·접속 설정 개선(`common/`, 각 `config.py`)은 커밋·확인 전이라 반영하지 않았고, 완료 후 반영한다.

## 현재 상태 요약

- 구현됨: 네 패키지의 Multi-Agent 실행, Oracle RAG, 독립 Neo4j GraphRAG(`simple_graph`, `simple_project_graph`), 한국 관세율 정형 조회, Guardrails·Verification(실전판).
- 실제 확인: Oracle와 Neo4j의 읽기 전용 일치 대조, 그래프 두 패키지의 실제 API 실행 기록([평가](evaluation.md)).
- 미구현 또는 미검증: Oracle 보조 조회와 고급 RAG 기법(`advanced_search_service.py`)은 미구현·미연결, 외국 관세율 미지원, 같은 조건의 RAG 대 GraphRAG 비교 평가·응답 시간 반복 측정·Guardrails 정확도는 미검증이다.
- 관세 직접 질의 정형 답변(L2)은 `960ada7`에서 실전판 두 패키지에 반영되었다. 이 커밋 기준의 실제 API 재검증은 하지 않았다.

## 기존 상세 자료와 기록

현재 물리 구조는 [Oracle 표준 적용 결과](ORACLE_DB_STANDARD_REFACTORING_RESULT.md), [ERD](database/03_ERD_PHYSICAL_DESIGN.md), [테이블 정의서](database/05_TABLE_SPECIFICATION.md)를 참조한다. 신규 환경은 저장소의 `database/oracle/trade_compliance_assistant/90_oracle_standard_current_schema_create.sql`을 사용한다. 앞 번호 SQL은 이전 모델 및 마이그레이션 이력이다.

| 문서 | 내용 |
|---|---|
| [Oracle 유효시간 컬럼 표준 전환 결과](ORACLE_VALID_TIME_STANDARD_RESULT.md) | 26개 컬럼 이름 변경, 공통코드 시작일, 검증·원복 |
| [RAW 컬럼 정리 결과](ORACLE_RAW_COLUMN_CLEANUP_RESULT.md) | `RATE_KIND_RAW` 제거 (컬럼 475→474), 검증과 생략 항목 |
| [재개발 대상 목록](REDEVELOPMENT_INVENTORY.md) | 현행 DB 와 이름이 다른 코드, 재사용 후보 |
| [Oracle 신규 환경 구축 절차](ORACLE_BUILD_PROCEDURE.md) | 현행 SQL 로 실행할 수 있는 단계와 이전 SQL 의 대체 |
| [Oracle 공통코드 등록 결과](ORACLE_COMMON_CODE_LOAD_RESULT.md) | 그룹 31·상세 312, 논리 관계 88개, 검증·원복 |
| [Oracle 공통코드 정렬 순번·유효기간 추가 결과](ORACLE_COMMON_CODE_PERIOD_RESULT.md) | 그룹·상세 구조 변경, 검증 결과, 보존 테이블 |
| [Oracle 공통코드 명명 정비 결과](ORACLE_COMMON_CODE_STANDARDIZATION_RESULT.md) | 그룹·상세 PK 승계, 코멘트 및 업무 테이블 31개 현황 |
| [Oracle 청크 PK 단순화 결과](ORACLE_DOC_CHUNK_PK_SIMPLIFICATION_RESULT.md) | 정책 키 제거, 기존 임베딩 생성 정책 및 데이터 보존 검증 |
| [Oracle 업무 일자 표준 적용 결과](ORACLE_DATE_STANDARD_REFACTORING_RESULT.md) | 업무 일자와 기간 변경 및 검증 |
| [Oracle Simple RAG 가이드](ORACLE_GUIDE.md) | **현재 구현**: 처리 흐름, 실행, 원천 자료, 적재 방법, 검증 결과, 한계 |
| [Simple 기준 모델](SIMPLE_BASELINE.md) | RAG 비교 평가의 Baseline: 기능, 검색 방식, 지원 데이터, 검증 결과, 제한 |
| [데이터 출처와 수집 방법](DATA_SOURCES.md) | 원천 7개 파일의 제공 기관·이용 조건·받은 방법·가공 |
| [발표용 대표 질문](PRESENTATION_QUESTIONS.md) | 대표 질문 11개, 기대 답변·원문 위치·관세율 |
| [최종 발표 질문 5개의 실행 검증](FINAL_QUESTIONS_RUN.md) | 답변, 검색 근거, 관세율 SQL 결과 |
| [화면 예시 19문항의 실행 검증](SCREEN_EXAMPLES_RUN.md) ([JSON](SCREEN_EXAMPLES.json)) | 질문·답변 전문, 기대 답변, 근거, 제외 사유 |
| [대표 질문의 실제 답변](PRESENTATION_ANSWERS.md) | 대표 11개의 답변 전문과 질문별 판정 |
| [평가용 질문 세트](QUESTION_SET.md) ([JSON](QUESTION_SET.json)) | 질문 40개, 예상 탐색 경로, 검증 상태 |
| [이전 실행 결과](PRESENTATION_RESULTS_BEFORE.md) | 질문·답변 개선 전 코드의 실제 답변 |
| [복합상품·세트상품 품목분류 및 관세율 판단 지원 — 개발 범위](trade_classification_development_scope.md) | 개발 방향과 업무 범위의 기준 |
| [원천 데이터 분석](database/01_SOURCE_DATA_ANALYSIS.md) | 보유 자료, 품목분류 결정 원천의 이용 조건·추출 가능성·세율 연결, 통칙·주 확보 |
| [업무 개체 및 테이블 설계](database/02_ENTITY_TABLE_DESIGN.md) | 27개 테이블 구성, 품목분류 결정·관세율 모델 |
| [논리 ERD 및 물리 구조](database/03_ERD_PHYSICAL_DESIGN.md) | 업무 테이블 31개, 문서·공통코드·코드 참조 논리 ERD, 물리 FK 0개 |
| [RAG·GraphRAG 검색 및 근거 설계](database/04_RAG_GRAPHRAG_DESIGN.md) | 원문 저장 구조, SQL·RAG·GraphRAG 처리 경로, 근거 추적 |
| [Neo4j 그래프 설계](database/09_NEO4J_GRAPH_DESIGN.md) | 노드·관계·키, Oracle 추출 SQL, 적재 Cypher, Multi-hop 예시, 검증 쿼리 (설계안, 적재 전) |
| [Oracle 논리 관계 정의서](database/06_LOGICAL_RELATIONSHIPS.md) | 물리 FK 제거 이력과 현행 논리 관계 88개(테이블 간 57 + 공통코드 참조 31), 고아 검사 및 PK 승계 |
| [물리 FK 제거 및 DB 표준 준수 결과](ORACLE_PHYSICAL_FK_REMOVAL_RESULT.md) | 운영 DB 변경 범위와 전체 업무 테이블 검증 |
| [제약조건 정의서](database/07_CONSTRAINTS.md) | 현행 PK·UNIQUE·NOT NULL과 제거된 업무용 CHECK 58개의 기존 조건식 |
| [Oracle 제약조건 단순화 결과](ORACLE_CONSTRAINT_SIMPLIFICATION_RESULT.md) | 운영 변경, 데이터 보존 및 논리 관계 검증 |
| [전체 테이블 명세](database/05_TABLE_SPECIFICATION.md) | 컬럼·타입·PK·UNIQUE·CHECK·인덱스·시퀀스 |
| [문서 판본 제거 및 유효기간 이력 마이그레이션 계획](DOCUMENT_VERSION_REMOVAL_MIGRATION_PLAN.md) | 실DB 구조 재확인, TO-BE 물리 모델, 승인 대기 SQL·백업·검증·복구 절차 |
| [문서 버전 관리 제거 사전 조사](DOCUMENT_VERSION_REMOVAL_IMPACT_ANALYSIS.md) | Oracle 실측 데이터·기간 품질·기존 소스 영향 조사 |
| [과거 기록: TC_ 모델 구현](ORACLE_TC_RECORD.md) | 2026-12-10 구현 기록. 그 DB 모델은 제거돼 지금은 실행할 수 없음 |
| Oracle 표준 적용 매핑(내부 작업 계획 문서, 이 폴더에 포함되지 않음) | 업무 테이블 26개와 전체 컬럼·제약·인덱스의 변경 계획 |
| Oracle 표준 적용 실행 지시문(내부 작업 계획 문서, 이 폴더에 포함되지 않음) | 후속 사용자 승인 후 수행할 이관 및 검증 절차 |

`database/` 의 설계는 2026-12-11 에 Oracle 에 적용했습니다 (`database/oracle/trade_compliance_assistant/10 → 11 → 09`).
설계 문서의 "설계안", "아직 실행하지 않았다"는 표현은 적용 전 시점의 것입니다. 적용 결과는 [가이드 4절](ORACLE_GUIDE.md)에 있습니다.
그래프 전용 Oracle 테이블 5개는 2026-12-11 에 삭제했습니다. 그래프(GraphRAG)는 Neo4j 적재 때 Oracle 업무 테이블에서 만들며 아직 구현하지 않았습니다. **(2026-12-18 갱신: 이후 Neo4j M3 그래프로 구현·적재했다. 현재 구조는 [GraphRAG 설계](graphrag_design.md)를 따른다.)**

이중 청킹 적용 결과는 [Oracle 이관 결과](ORACLE_DOC_DUAL_CHUNK_MIGRATION_RESULT.md)를 참조한다.

문서 위치 테이블의 유지 근거와 중복 제거 후보는 [Oracle 문서 위치 단순화 검토](ORACLE_DOC_LOC_SIMPLIFICATION_RESULT.md)에 기록했다.

문서 위치 카탈로그의 적용 구조와 검증은 [Oracle 경량화 결과](ORACLE_DOC_LOC_COLUMN_SIMPLIFICATION_RESULT.md)를 참조한다.

관세 영역 구성 관계의 공식 근거와 적재는 [Oracle 적용 결과](ORACLE_CUSTOMS_TERRITORY_COUNTRY_MAPPING_RESULT.md)를 참조한다.

관세 영역 관계의 기간과 이력 키 분리는 [Oracle 적용 결과](ORACLE_CUSTOMS_TERRITORY_RELATION_PERIOD_RESULT.md)를 참조한다.

## 미해결 과제 (2026-12-15)

- **신규 환경 시드 91·99·100번 (대체 SQL 작성, 미실행):** 현행 절차는 [구축 절차](ORACLE_BUILD_PROCEDURE.md) 에 정리했고 99번의 대체인 117번과 60번의 대체인 123번을 만들었다. 데이터 적재 프로그램이 현행 스키마와 맞지 않는 문제는 남아 있다.
- (원래 기록) `database/oracle/trade_compliance_assistant/` 의 91·99·100번 SQL 은 이전 테이블 이름(`TCA_CUSTOMS_TERRITORY_COUNTRY` 등)을 참조해 현행 스키마에서 실행되지 않는다(ORA-00942). 같은 폴더 README 는 신규 환경에서 99번을 쓰라고 안내하지만 지금은 맞지 않는다. 현행 이름의 시드와 안내 정정이 필요하다. [과제 Q5](../../../research/trade_compliance_assistant/VALID_TIME_DATA_QUALITY_TASKS.md)
- 그 밖의 유효기간 데이터 품질 과제 Q1~Q4 도 같은 문서에 있다.

- [ORACLE_ID_STANDARDIZATION_PLAN.md](ORACLE_ID_STANDARDIZATION_PLAN.md): PK·공통 채번 함수 표준화 조사, 실행 결과, DB 구조 동결 (2026-12-15)
