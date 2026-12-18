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

### 시스템 아키텍처

Oracle 기반 실전판 GraphRAG(`simple_project_graph`)의 전체 구성이다.

```mermaid
flowchart LR
    A[Streamlit] --> B[LangGraph Multi-Agent]
    B <--> C[(Oracle)]
    B <--> D[(Neo4j)]
    B <--> E[OpenAI LLM]
    B <--> F[NeMo Guardrails]
    B -.-> G[Langfuse]
```

### 처리 흐름

```mermaid
flowchart LR
    A[사용자 질문] --> B[입력 검사]
    B --> C[질문 분석]
    C --> D[Hybrid Search]
    D --> E[Graph Search]
    E --> F[HS 후보 및 관세율 조회]
    F --> G[답변 생성]
    G --> H{답변 검증}
    H -->|통과| I[출력 검사]
    H -->|재작성| G
    I --> J[최종 답변]
```

대표 실행 경로를 단순화한 흐름이다. 질문에 따라 문서 검색, 그래프 탐색, 관세율 조회를 생략할 수 있으며 검증 실패 시 최대 한 번 복구(재검색 또는 재작성)를 시도하고 복구할 수 없으면 답변을 보류한다. 최종 답변은 품목분류 및 근거 설명과 SQL 조회 결과 기반 관세율 표로 제공한다.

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

## 무역 업무 서비스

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
