# mle-02-p3-team2
중소 수출입 기업이 상품별 관세율, FTA 적용 조건 및 품목분류 사례를 자연어로 검색하고, 관련 규정과 판단 근거를 확인할 수 있는 GraphRAG 기반 무역 업무 지원 AI 서비스.

## 프로젝트명

Trade Compliance Assistant (패키지명: `trade_compliance_assistant_postgresql`. DB 별로 패키지를 나누며 `trade_compliance_assistant` 는 Oracle 버전용 이름이고 아직 없다)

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
│   └── trade_compliance_assistant_postgresql/
│       ├── data_pipeline/             # 데이터 수집·전처리
│       ├── simple/
│       ├── simple_graph/
│       └── evaluation/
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

## simple 과 simple_graph 의 역할

- `simple`: 관계형 DB 기반 검색 및 RAG
- `simple_graph`: 그래프 DB 기반 검색 및 GraphRAG

두 패키지는 함수 중심으로 개발하고 Controller, Service, Repository 계층을 분리하며, SQL·Cypher Mapper는 코드와 분리한다.

## 개발 예정 사항

- 업무 기능 및 세부 설계
- 데이터 수집·전처리
- DB 스키마 및 그래프 모델 설계
- RAG 및 GraphRAG 구현
- 사용자 화면 구현
- 무역 업무 개발 전에 DB 연결 설정 분리 방식 결정: 현재 `.env` 의 `DB_URL`·`NEO4J_URI`·`NEO4J_USERNAME`·`NEO4J_PASSWORD`·`NEO4J_DATABASE`
  는 한 벌이고 Common 과 Steam 참고 구현이 같은 이름을 읽는다. 두 업무가 서로 다른 DB 를 쓰면 한 `.env` 로 함께 실행할 수 없고,
  값을 바꾸면 다른 쪽이 잘못된 DB 에 접속할 수 있다.

## 문서

팀 문서 목록은 [docs/INDEX.md](docs/INDEX.md) 에 있다. 데이터 출처와 이용 조건은 [DATA_LICENSE.md](research/trade_compliance_assistant/DATA_LICENSE.md) 를 본다.

## 환경설정 관리 방법

- `.env.example` 을 복사해 `.env` 를 만들고 값을 채운다.
- `.env` 와 API Key, 접속 정보, 비밀번호는 Git에 커밋하지 않는다.
- 환경변수를 추가하면 `.env.example` 에 이름만 함께 추가한다.
- `data/`, `logs/` 의 파일은 기본적으로 Git에서 제외된다.

## 현재 상태

프로젝트 골격, 공통 모듈, 평가 모듈 구성 단계. 무역 `simple`·`simple_graph` 는 미구현이다.

## 평가 모듈

`src/trade_compliance_assistant_postgresql/evaluation/` 은 검색·답변 구현과 독립적인 평가 전용 패키지다. 전달받은 레코드만 평가한다.

| 단계 | 내용 | 상태 |
|---|---|---|
| 1 | 검색 지표(Hit Rate, MRR, Recall@K), 입력·인용 검증 (API 없음) | 구현 |
| 2 | RAGAS 평가 | 코드 구현, 실제 호출 미검증 |
| 3 | 무역 업무 LLM Judge | 코드 구현, 실제 호출 미검증 |
| 4 | Simple RAG ↔ GraphRAG 비교와 편향 평가 | 코드 구현, 실제 호출 미검증 |
| 5 | 결과 분석·Improvement Loop | 미구현 |

`simple`, `simple_graph` 는 아직 구현 전이라 실제 연동은 없다. 입력 형식, 채점 항목, GraphRAG 평가의 한계와 후속 과제는
[평가 모듈 README](src/trade_compliance_assistant_postgresql/evaluation/README.md) 를 따른다.
RAGAS 등 선택 의존성은 `uv sync --extra evaluation`, 테스트는 `uv run pytest` 로 실행한다.
