# Simple Project 실행·학습 가이드

Steam 게임 추천 RAG·GraphRAG 를 **객체지향으로** 읽는 안내서다. 전체 구조는 [Simple Project 구조](SIMPLE_PROJECT_ARCHITECTURE.md).

## 1. 실행

프로젝트 루트에서 실행한다.

```bash
uv sync --extra evaluation          # 처음 한 번 (평가를 하지 않으면 uv sync)
```

`.env`: `OPENAI_API_KEY`, `DB_URL`(Steam PostgreSQL), `NEO4J_URI`·`NEO4J_USERNAME`·`NEO4J_PASSWORD`·`NEO4J_DATABASE`, 선택 `LANGFUSE_PUBLIC_KEY`·`LANGFUSE_SECRET_KEY`·`LANGFUSE_BASE_URL`.
Steam 데이터가 들어 있는 DB 가 있어야 한다. 데이터는 저장소에 포함하지 않는다.

```bash
# 화면
uv run streamlit run src/steam_game_recommender_postgresql/simple_project/streamlit_app.py
uv run streamlit run src/steam_game_recommender_postgresql/simple_project_graph/streamlit_app.py

# CLI (유료 API)
uv run python -m steam_game_recommender_postgresql.simple_project.main "《Celeste》에서 매들린이 오르려는 산의 이름은 무엇인가요?" --answer
uv run python -m steam_game_recommender_postgresql.simple_project_graph.main "Slay the Spire와 비슷한 게임을 추천해줘" --answer

# 평가 (유료 API, 호출 상한 지정)
uv run python -m steam_game_recommender_postgresql.tools.evaluate_simple_project retrieval --max-calls 1
uv run python -m steam_game_recommender_postgresql.tools.evaluate_simple_project answers --questions E01 --max-calls 30

# 테스트 (유료 API 없음. 실제 DB 비교는 환경변수를 켠다)
uv run pytest tests/steam_simple_project -q
STEAM_PG_INTEGRATION=1 RUN_NEO4J_INTEGRATION=1 uv run pytest tests/steam_simple_project -q
```

골든 데이터셋(`notebooks/59-8-2_steam_golden_dataset.jsonl`)은 저장소에 없다. 없으면 화면은 직접 입력만 쓰고, CLI 의 `--sample-id` 는 쓸 수 없다. 평가는 `docs/reports/simple_project/evaluation_questions.jsonl` 의 질문만 사용한다.

## 2. 학습 순서

| 순서 | 읽을 파일 | 배우는 것 |
|---|---|---|
| 1 | `game_controller.py` | 객체를 **누가 만들어 누구에게 넘기는가** |
| 2 | `request_controller.py` | 요청마다 만들고 `finally` 에서 닫기, 하위 클래스가 채우는 메서드 |
| 3 | `game_workflow_service.py` | 객체의 메서드가 LangGraph 노드가 된다 |
| 4 | `game_search_service.py` → `game_repository.py` | 상태를 가진 객체와 상태 없는 함수의 구분 |
| 5 | `game_answer_service.py` → `game_verification_service.py` | 생성과 검증의 책임 분리 |
| 6 | `game_guard_service.py` | 외부 라이브러리를 한 객체 안에 두기 |
| 7 | `advanced_search_service.py` | 상속이 아니라 **조합**으로 기능 더하기 |
| 8 | `simple_project_graph/` | **상속**으로 일부 동작만 바꾸기 |

## 3. 객체 관계

```text
GameController ─────────(상속)──▶ RequestController
   │ 만든다
   ▼
GameWorkflowService ◇── GameSearchService ◇── GameRepository
                    ◇── AdvancedSearchService ◇── (같은 GameSearchService)
                    ◇── GameAnswerService
                    ◇── GameVerificationService
                    ◇── GameGuardService
(◇ = 생성자로 받아 가지고 있음)

GraphRAG:  GameGraphController      ▷ RequestController
           GameGraphWorkflowService ▷ GameWorkflowService   + GameSupervisorService
           GameGraphSearchService   ▷ GameSearchService
           GameGraphAnswerService   ▷ GameAnswerService
```

## 4. 파일·클래스별 책임

### 공통 (두 패키지)

| 파일 | 클래스·함수 | 책임 | 객체가 가진 것 |
|---|---|---|---|
| `request_controller.py` | `RequestController` | 입력 확인, 요청 로그·Trace, 자원 정리, 결과 구조 | 없음 |
| `game_workflow_service.py` | `GameWorkflowService`, `RecommendState` | 실행 순서와 분기 | Service 5개, 실패 로그용 `stage` |
| `game_search_service.py` | `GameSearchService`; `search_bm25`, `rrf_fusion` | 임베딩·검색·재순위화·재검색 | client, Repository, 검색 범위, 읽은 게임 |
| `advanced_search_service.py` | `AdvancedSearchService` | Rewriting·Decomposition·HyDE·CRAG | client, SearchService |
| `game_answer_service.py` | `GameAnswerService`; `create_chat_model` | 프롬프트, 답변 | client |
| `game_verification_service.py` | `GameVerificationService`; `check_citations` | 인용 검사, LLM 검증, 복구 결정 | client |
| `game_guard_service.py` | `GameGuardService` | 질문·자료·답변 안전 검사 | 설정 폴더 |
| `golden_dataset_repository.py` | 함수 | 평가 검색 범위, 골든 질문 | - |
| `tracing.py` | `traced` | Langfuse 추적, 원문 제거 | - |
| `result_view.py`, `streamlit_app.py`, `main.py` | 함수 | 화면, CLI | - |

### RAG 전용 (`simple_project`)

| 파일 | 클래스 | 책임 |
|---|---|---|
| `game_controller.py` | `GameController`, `recommend_games` | RAG 객체 조립, 진입점 |
| `game_repository.py` / `.sql` | `GameRepository` | 읽기 전용 SQL (PostgreSQL) |

### GraphRAG 전용 (`simple_project_graph`)

| 파일 | 클래스 | 책임 |
|---|---|---|
| `game_graph_controller.py` | `GameGraphController`, `recommend_graph_games` | 그래프 객체 조립, 검색 범위, 결과 항목 |
| `game_graph_workflow_service.py` | `GameGraphWorkflowService` | Supervisor 중심 그래프, `graph_worker` |
| `game_supervisor_service.py` | `GameSupervisorService`; `next_action` | 검색 전략 선택, 작업 위임 |
| `game_graph_search_service.py` | `GameGraphSearchService`; `match_game_names` | 그래프 검색, Multi-hop, 개념 근거 |
| `game_graph_answer_service.py` | `GameGraphAnswerService` | 개념 근거·관계 경로 프롬프트 |
| `game_repository.py` / `.cypher` | `GameRepository` | 읽기 전용 Cypher |

## 5. 스스로 확인해 볼 것

1. 위험한 질문은 왜 DB 에 접속하지 않는가? (`GameRepository.session` 이 처음 쓸 때 접속한다)
2. 두 사람이 동시에 질문하면 왜 결과가 섞이지 않는가? (객체를 요청마다 새로 만든다)
3. `AdvancedSearchService` 는 왜 `GameSearchService` 를 상속하지 않고 받아서 쓰는가? (검색 방법을 **바꾸는** 것이 아니라 검색을 **여러 번 다르게 부르는** 것이다. 그래서 GraphRAG 검색에도 그대로 붙는다)
4. 상속한 LangGraph 노드에서 `input_schema` 를 지정하지 않으면 무슨 일이 생기는가? ([GraphRAG 구조](SIMPLE_PROJECT_GRAPH_GUIDE.md) 2절)
