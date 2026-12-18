# mle-02-p3-team2
중소 수출입 기업이 상품별 관세율, FTA 적용 조건 및 품목분류 사례를 자연어로 검색하고, 관련 규정과 판단 근거를 확인할 수 있는 GraphRAG 기반 무역 업무 지원 AI 서비스.

## 프로젝트명

Trade Compliance Assistant (패키지명: PostgreSQL 판 `trade_compliance_assistant_postgresql`, Oracle 판 `trade_compliance_assistant`)

## Oracle 판 (품목분류·관세, RAG·GraphRAG)

HS 코드를 몰라도 상품과 나라를 평소 말로 물으면, 공식 품목분류 결정 사례를 찾아 HS 코드 후보와 관세율을 출처와 함께 답한다.
`.env` 의 `ORACLE_*`(Oracle 패키지), `NEO4J_*`(그래프 패키지), `OPENAI_API_KEY` 가 필요하다.

```bash
uv sync --locked
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run python -m trade_compliance_assistant.simple.main "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 관세율은?"
```

네 패키지(`simple`, `simple_graph`, `simple_project`, `simple_project_graph`)는 서로 import 하지 않는 독립 구현이다. `_graph` 두 패키지는 Neo4j `TCA_` 그래프를 함께 쓰며 `.env` 의 `NEO4J_*` 가 필요하다.
문서: [패키지 문서](src/trade_compliance_assistant/docs/README.md), [실행 가이드](src/trade_compliance_assistant/docs/ORACLE_GUIDE.md).

### 시스템 아키텍처 (2026-12-18, 개인 아카이브 `35669fc` 기준 반영)

아래 독립 실행 구조는 소스에 반영되어 있다. `simple_graph`·`simple_project_graph` 는 실행 중 Oracle 에 접속하지 않고 Neo4j 만 사용한다. 구현은 개인 아카이브(`darkping1980/my-project-archive`)에서 개발한 것을 옮겼고, 아래 평가·측정 결과는 그 저장소에서 측정한 것이며 이 저장소에서 다시 검증한 값이 아니다.

상세 설계는 패키지 문서를 본다: [프로젝트 개요](src/trade_compliance_assistant/docs/project_overview.md) · [아키텍처](src/trade_compliance_assistant/docs/architecture.md) · [Multi-Agent 설계](src/trade_compliance_assistant/docs/multi_agent_design.md) ([LangGraph 실행 그래프](src/trade_compliance_assistant/docs/multi_agent_design.md#a-실제-구현-그래프-langgraph에서-추출)) · [RAG 설계](src/trade_compliance_assistant/docs/rag_design.md) · [GraphRAG 설계](src/trade_compliance_assistant/docs/graphrag_design.md) · [Guardrails·Verification](src/trade_compliance_assistant/docs/guardrails_design.md) · [평가](src/trade_compliance_assistant/docs/evaluation.md) · [개발 이력](src/trade_compliance_assistant/docs/development_history.md)

실행 로그는 `logs/trade_compliance_assistant/<패키지>/<날짜>/` 의 `replay.sql`(Oracle 패키지)·`replay.cypher`(Neo4j 패키지)·`performance.log` 와 `trace.jsonl` 에 `REQUEST_ID` 로 남고(Git 제외), 터미널에는 요청 요약만 출력된다(`LOG_LEVEL=DEBUG` 로 라이브러리 로그 표시).

데이터 구축은 두 시스템의 질의 실행과 별개다. Oracle은 원본 업무 DB이며, Neo4j는 변환·적재로 구축한다.

```mermaid
flowchart TD
    A[(Oracle 원본 업무 DB)] --> B[업무 그래프 변환 및 관세율 JSON 생성]
    B --> C[(Neo4j 업무 그래프와 세율 JSON)]
```

아래 RAG와 GraphRAG는 기본 실행 경로에서 각각 독립적으로 실행한다. 두 패키지 사이의 분기·합류 또는 상호 호출은 없다.

| 패키지 | 실행 DB | 역할 |
|---|---|---|
| `simple` | Oracle | 기본 RDB 기반 RAG |
| `simple_project` | Oracle | 실전 RDB 기반 RAG |
| `simple_graph` | Neo4j | 기본 독립 GraphRAG |
| `simple_project_graph` | Neo4j | 실전 독립 GraphRAG |

- Oracle RAG는 단순 벡터 검색에 그치지 않고 관계형 업무 모델, SQL JOIN, Oracle Vector Search, BM25·RRF 및 정형 데이터 조회를 활용한다.
- Neo4j GraphRAG는 Oracle 원본에서 변환·적재한 업무 그래프를 기반으로 검색, 관계 탐색, 근거 및 관세율 조회와 데이터 사용 정책 검증을 수행하도록 수행한다. 기본 실행 경로는 Neo4j만 사용한다.
- **관세율 저장 모델(M3):** 국가별 세부 품목 코드 노드에 관세율 상세 및 구성 요소를 JSON 속성으로 저장한다. HS 계층, 품목분류 결정, 규정, 문서·청크, 데이터 이용 정책 등 나머지 업무 데이터는 그래프 노드·관계 및 필요한 속성으로 구성한다. 관세율은 Cypher로 정확 조회하고 Python에서 기준일·유효기간·이용 정책 및 세율 조건을 검증한다.
- **Oracle 보조 조회(향후 확장, 미구현):** 세율 조건 기반 전체 품목 검색, 집계·통계 등 JSON 조회에 비효율적인 업무에 한해 선택적으로 SQL 조회 기능을 추가할 수 있다. 기본 GraphRAG 실행 경로, Neo4j 장애 시 대체 경로 및 RAG·GraphRAG 비교 평가에는 사용하지 않는다.
- 네 패키지는 서로 직접 import하지 않는다. 정확한 정형 데이터 조회 및 정책 검증은 프로그램이 담당하고, LLM은 필요한 자연어 분석·해석·답변 생성에 활용한다.

실전판은 기존 LangGraph Multi-Agent, OpenAI LLM, NeMo Guardrails 및 Langfuse 구성을 유지한다.

### 처리 흐름 (실전판)

#### RDB 기반 RAG — Oracle 전용 (`simple_project`)

```mermaid
flowchart TD
    A[사용자 질문] --> B[입력 검사 및 질문 분석]
    B --> C[Oracle RAG]
    C --> D[문서 검색 및 SQL 관계 조회]
    D --> E[Oracle 근거·관세율 조회]
    E --> F[답변 생성]
    F --> G{답변 검증}
    G -->|통과| H[출력 검사 및 최종 답변]
    G -->|복구 가능·최대 1회| I[재검색 또는 재작성]
    I --> F
    G -->|복구 불가| J[답변 보류]
```

#### 독립 GraphRAG — Neo4j 기본, Oracle 보조 조회는 향후 선택 기능 (`simple_project_graph`)

```mermaid
flowchart TD
    A[사용자 질문] --> B[입력 검사 및 질문 분석]
    B --> C[Neo4j GraphRAG]
    C --> D[시작점 검색 및 Cypher 관계 탐색]
    D --> E[Neo4j 근거 및 세번별 세율 JSON 조회]
    E --> P[Python 기준일·세율 조건 검증]
    C -.->|향후 선택 기능| Q[복잡한 세율 검색 및 집계]
    Q -.-> O[(Oracle SQL 보조 조회)]
    O -.-> P
    P --> F[답변 생성]
    F --> G{답변 검증}
    G -->|통과| H[출력 검사 및 최종 답변]
    G -->|복구 가능·최대 1회| I[재검색 또는 재작성]
    I --> F
    G -->|복구 불가| J[답변 보류]
```

실선은 Neo4j만 사용하는 기본 실행 경로이며, 점선은 복잡한 정형 데이터 질의를 위한 향후 선택 기능(미구현)이다. 점선 경로는 기본적으로 비활성화하며 Neo4j 장애 시 대체 경로나 비교 평가에 사용하지 않는다.

실전판의 대표 처리 흐름이다. RAG와 GraphRAG는 별도 패키지로 실행되며, 질문에 따라 문서 검색·관계 탐색·관세율 조회를 생략할 수 있다. 기존 안전성 검사와 검증 기준을 유지하며, 검증 실패 시 최대 한 번 복구를 시도하고 실패하면 답변을 보류한다. 관세율 표는 각 데이터베이스의 실제 조회 결과를 프로그램에서 구성하며 LLM이 세율을 임의로 생성하지 않는다.

## 프로젝트 목적

위 소개와 같이, 무역 업무 담당자가 관련 정보와 판단 근거를 자연어로 확인할 수 있도록 지원한다.

## 디렉터리 구조

현재 저장소의 주요 디렉터리와 파일은 다음과 같다.

```text
mle-02-p3-team2/
├── src/
│   ├── common/                                  # 공통 기능
│   ├── trade_compliance_assistant/              # Oracle RAG·GraphRAG
│   │   ├── simple/
│   │   ├── simple_graph/
│   │   ├── simple_project/
│   │   ├── simple_project_graph/
│   │   ├── evaluation/
│   │   └── tools/data_pipeline/
│   └── trade_compliance_assistant_postgresql/   # PostgreSQL RAG·GraphRAG
│       ├── data_pipeline/
│       ├── simple/
│       ├── simple_graph/
│       ├── simple_project/
│       ├── simple_project_graph/
│       ├── evaluation/
│       └── tools/
├── tests/
│   ├── trade/
│   ├── trade_oracle/
│   ├── test_common_background_loop.py
│   └── test_trade_evaluation.py
├── database/oracle/                             # Oracle DDL·운영 도구
├── sql/postgresql/                              # PostgreSQL SQL
├── docs/
│   ├── database/
│   ├── guides/
│   ├── reports/
│   └── INDEX.md
├── research/trade_compliance_assistant/
├── notebooks/
├── data/
├── logs/
├── .env.example
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
└── README.md
```

## 무역 업무 서비스 (PostgreSQL 판)

| 패키지 | 내용 |
|---|---|
| `simple` | 관세율·원산지기준·분류 사례·수입규제·전략물자를 PostgreSQL 에서 조회·검색해 근거와 함께 답한다 |
| `simple_graph` | `simple` 에 Neo4j 관계 탐색을 더한다 |
| `simple_project` | LangGraph 워크플로, Verification Agent, NeMo Guardrails, 고급 RAG, Langfuse |
| `simple_project_graph` | `simple_project` 에 Supervisor 와 Multi-hop 관계 추론을 더한다 |

객체지향으로 Controller·Service·Repository 를 나누고 SQL·Cypher 는 코드와 분리한다.

```bash
uv run streamlit run src/trade_compliance_assistant_postgresql/simple_project/streamlit_app.py
```

설치·설정과 전체 명령은 [구조와 실행 가이드](docs/guides/trade/TRADE_GUIDE.md), 검증 결과는 [검증 보고서](docs/reports/trade/VERIFICATION_REPORT.md)를 본다.

## 문서

팀 문서 목록은 [docs/INDEX.md](docs/INDEX.md) 에 있다. 데이터 출처와 이용 조건은 [DATA_LICENSE.md](research/trade_compliance_assistant/DATA_LICENSE.md) 를 본다.

## 환경설정 관리 방법

- `.env.example` 을 복사해 `.env` 를 만들고 값을 채운다.
- `.env` 와 API Key, 접속 정보, 비밀번호는 Git에 커밋하지 않는다.
- 환경변수를 추가하면 `.env.example` 에 이름만 함께 추가한다.
- `data/`, `logs/` 의 파일은 기본적으로 Git에서 제외된다.

## 현재 상태

무역 업무의 네 패키지를 구현했다. RAG 두 패키지는 실제 DB·API 로 확인했다.
PostgreSQL 판 그래프 두 패키지는 `TC_` 그래프를 읽는데, 2026-12-16 공유 Neo4j 에서 그 데이터를 삭제해 **지금은 관계 탐색이 동작하지 않는다.** Oracle 판은 `TCA_` 그래프를 쓴다.

## 평가 모듈

`src/trade_compliance_assistant_postgresql/evaluation/` 은 검색·답변 구현과 독립적인 평가 전용 패키지다.
네 업무 패키지의 실행 결과는 `tools/evaluate.py` 가 평가 입력으로 연결한다. 사용 방법은
[평가 모듈 README](src/trade_compliance_assistant_postgresql/evaluation/README.md) 를 따른다.
