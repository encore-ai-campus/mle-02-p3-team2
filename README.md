# mle-02-p3-team2
중소 수출입 기업이 상품별 관세율, FTA 적용 조건 및 품목분류 사례를 자연어로 검색하고, 관련 규정과 판단 근거를 확인할 수 있는 GraphRAG 기반 무역 업무 지원 AI 서비스.

## 프로젝트명

Trade Compliance Assistant (패키지명: PostgreSQL 판 `trade_compliance_assistant_postgresql`, Oracle 판 `trade_compliance_assistant`)

## Oracle 판 (품목분류·관세, RAG·GraphRAG)

HS 코드를 몰라도 상품과 나라를 평소 말로 물으면, 공식 품목분류 결정 사례를 찾아 HS 코드 후보와 관세율을 출처와 함께 답한다.
`.env` 의 `ORACLE_*` 와 `OPENAI_API_KEY` 가 필요하다.

```bash
uv sync --locked
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run python -m trade_compliance_assistant.simple.main "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 관세율은?"
```

네 패키지(`simple`, `simple_graph`, `simple_project`, `simple_project_graph`)는 서로 import 하지 않는 독립 구현이다. `_graph` 두 패키지는 Neo4j `TCA_` 그래프를 함께 쓰며 `.env` 의 `NEO4J_*` 가 필요하다.
문서: [패키지 문서](src/trade_compliance_assistant/docs/README.md), [실행 가이드](src/trade_compliance_assistant/docs/ORACLE_GUIDE.md).

### 목표 시스템 아키텍처 (2026-12-18 재설계 방향)

**아직 팀 소스에 반영되지 않은 목표 설계이다.** 현재 GraphRAG는 Oracle 검색·원문 및 관세율 조회에 Neo4j 관계 탐색을 추가한 구조이며, 개인 저장소에서 아래 독립 실행 구조로의 재설계를 진행할 예정이다.

데이터 구축은 두 시스템의 질의 실행과 별개다. Oracle은 원본 업무 DB이며, Neo4j는 변환·적재로 구축한다.

```mermaid
flowchart TD
    A[(Oracle 원본 업무 DB)] --> B[업무 그래프 변환 및 관세율 JSON 생성]
    B --> C[(Neo4j 업무 그래프와 세율 JSON)]
```

아래 RAG와 GraphRAG는 기본 실행 경로에서 각각 독립적으로 실행한다. 두 패키지 사이의 분기·합류 또는 상호 호출은 없다.

| 패키지 | 목표 실행 DB | 역할 |
|---|---|---|
| `simple` | Oracle | 기본 RDB 기반 RAG |
| `simple_project` | Oracle | 실전 RDB 기반 RAG |
| `simple_graph` | Neo4j | 기본 독립 GraphRAG |
| `simple_project_graph` | Neo4j | 실전 독립 GraphRAG |

- Oracle RAG는 단순 벡터 검색에 그치지 않고 관계형 업무 모델, SQL JOIN, Oracle Vector Search, BM25·RRF 및 정형 데이터 조회를 활용한다.
- Neo4j GraphRAG는 Oracle 원본에서 변환·적재한 업무 그래프를 기반으로 검색, 관계 탐색, 근거 및 관세율 조회와 데이터 사용 정책 검증을 수행하도록 재설계한다. 기본 실행 경로는 Neo4j만 사용한다.
- **관세율 저장 모델(M3):** 국가별 세부 품목 코드 노드에 관세율 상세 및 구성 요소를 JSON 속성으로 저장한다. HS 계층, 품목분류 결정, 규정, 문서·청크, 데이터 이용 정책 등 나머지 업무 데이터는 그래프 노드·관계 및 필요한 속성으로 구성한다. 관세율은 Cypher로 정확 조회하고 Python에서 기준일·유효기간·이용 정책 및 세율 조건을 검증한다.
- **Oracle 보조 조회(향후 확장, 미구현):** 세율 조건 기반 전체 품목 검색, 집계·통계 등 JSON 조회에 비효율적인 업무에 한해 선택적으로 SQL 조회 기능을 추가할 수 있다. 기본 GraphRAG 실행 경로, Neo4j 장애 시 대체 경로 및 RAG·GraphRAG 비교 평가에는 사용하지 않는다.
- 네 패키지는 서로 직접 import하지 않는다. 정확한 정형 데이터 조회 및 정책 검증은 프로그램이 담당하고, LLM은 필요한 자연어 분석·해석·답변 생성에 활용한다.

실전판은 기존 LangGraph Multi-Agent, OpenAI LLM, NeMo Guardrails 및 Langfuse 구성을 유지한다.

### 목표 처리 흐름 (실전판)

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

#### 독립 GraphRAG — Neo4j 기본, Oracle 보조 조회는 향후 선택 기능 (`simple_project_graph`, 목표)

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

실전판의 대표 처리 흐름(목표)이다. RAG와 GraphRAG는 별도 패키지로 실행되며, 질문에 따라 문서 검색·관계 탐색·관세율 조회를 생략할 수 있다. 기존 안전성 검사와 검증 기준을 유지하며, 검증 실패 시 최대 한 번 복구를 시도하고 실패하면 답변을 보류한다. 관세율 표는 각 데이터베이스의 실제 조회 결과를 프로그램에서 구성하며 LLM이 세율을 임의로 생성하지 않는다.

## 프로젝트 목적

위 소개와 같이, 무역 업무 담당자가 관련 정보와 판단 근거를 자연어로 확인할 수 있도록 지원한다.

## 디렉터리 구조

```text
mle-02-p3-team2/
├── src/
│   ├── common/                        # 공통 기능
│   ├── steam_game_recommender_postgresql/  # 참고용 RAG·GraphRAG 구현 사례
│   │   ├── simple/
│   │   ├── simple_graph/
│   │   ├── simple_project/            # 객체지향 실전 참조: RAG
│   │   ├── simple_project_graph/      # 객체지향 실전 참조: GraphRAG
│   │   ├── evaluation/
│   │   └── tools/                     # 그래프 적재, 개선 루프, Simple Project 평가
│   ├── trade_compliance_assistant/    # Oracle RAG·GraphRAG 4개 독립 패키지
│   │   ├── simple{,_graph,_project,_project_graph}/
│   │   ├── tools/data_pipeline/        # 적재·검증 도구
│   │   └── evaluation/                 # 평가 지표
│   └── trade_compliance_assistant_postgresql/
│       ├── data_pipeline/             # 벡터 색인, Neo4j 적재 도구
│       ├── simple/                    # RAG
│       ├── simple_graph/              # GraphRAG
│       ├── simple_project/            # 실전판 RAG (LangGraph·Agent·Guardrails)
│       ├── simple_project_graph/      # 실전판 GraphRAG (Supervisor·Multi-hop)
│       ├── evaluation/                # 평가
│       └── tools/                     # 평가 연동
├── data/
├── docs/                              # 팀 공유 문서 (docs/INDEX.md)
├── notebooks/
├── tests/
├── logs/
├── .env.example
├── .gitignore
├── pyproject.toml
└── README.md
```

## Steam 참고 구현

`steam_game_recommender_postgresql` 은 팀원이 RAG·GraphRAG 구현을 참고할 수 있는 사례다.
실행에는 별도의 PostgreSQL·Neo4j 데이터와 `.env` 설정이 필요하다. 검색 범위를 정하는 manifest
(`notebooks/59-8-2_steam_golden_manifest.json`, 게임 ID와 해시)는 저장소에 포함된다. 골든 문항 파일
(`notebooks/59-8-2_steam_golden_dataset.jsonl`)은 게임 소개 원문의 재배포 조건이 확인되지 않아 포함하지 않으며,
없으면 화면에서 질문을 직접 입력한다(CLI `--sample-id` 와 골든 평가는 파일이 있어야 한다). 평가 모듈 사용법은 [Steam 평가 README](src/steam_game_recommender_postgresql/evaluation/README.md) 를 본다.

### 객체지향 실전 참조 구현 (Simple Project)

`simple_project`(PostgreSQL RAG)와 `simple_project_graph`(Neo4j GraphRAG)는 LangGraph 워크플로, Supervisor·Verification Agent,
NeMo Guardrails, 고급 RAG(Query Rewriting·Decomposition·HyDE·Corrective RAG), Langfuse 추적을 객체지향으로 구현한 참고용 코드다.
DB 는 읽기만 한다.

```bash
uv run streamlit run src/steam_game_recommender_postgresql/simple_project/streamlit_app.py
uv run streamlit run src/steam_game_recommender_postgresql/simple_project_graph/streamlit_app.py
```

필요한 설정, CLI·평가 명령, 읽는 순서는 [실행·학습 가이드](docs/guides/simple_project/SIMPLE_PROJECT_STUDY_GUIDE.md),
구조는 [Simple Project 구조](docs/guides/simple_project/SIMPLE_PROJECT_ARCHITECTURE.md),
검증 결과와 한계는 [검증 보고서](docs/reports/simple_project/VERIFICATION_REPORT.md)를 본다.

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
