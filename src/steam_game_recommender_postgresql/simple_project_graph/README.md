# Steam Simple Project GraphRAG (PostgreSQL 쪽, Neo4j)

`simple_project` 에 Supervisor, Multi-hop 검색, 개념 근거를 더한 GraphRAG 팀 참조 코드입니다. 먼저 `../simple_project/README.md` 를 읽으면 공통 구조를 알 수 있습니다.

## 실행

프로젝트 루트에서 실행합니다. `.env` 에 `OPENAI_API_KEY` 와 `NEO4J_*` 설정이 필요합니다. 그래프는 읽기만 합니다.

```bash
uv run streamlit run src/steam_game_recommender_postgresql/simple_project_graph/streamlit_app.py
uv run python -m steam_game_recommender_postgresql.simple_project_graph.main "Slay the Spire와 비슷한 게임을 추천해줘" --answer
```

```python
from steam_game_recommender_postgresql.simple_project_graph.game_graph_controller import recommend_graph_games

result = recommend_graph_games("Slay the Spire와 비슷한 게임", search_only=False, search_scope="evaluation", technique=None)
```

## 상속으로 바꾼 부분

| 이 패키지의 클래스 | 부모 | 바꾼 것 |
|---|---|---|
| `GameGraphController` | `RequestController` | 그래프 객체 조립, 검색 범위, 결과 항목 |
| `GameGraphWorkflowService` | `GameWorkflowService` | Supervisor 중심 그래프, `graph_worker` |
| `GameGraphSearchService` | `GameSearchService` | BM25·벡터·개념 검색, Multi-hop, 개념 근거 |
| `GameGraphAnswerService` | `GameAnswerService` | 개념 근거·관계 경로 프롬프트 |

새로 더한 것: `GameSupervisorService`(전략 선택과 작업 위임), Neo4j 용 `GameRepository`.

부모 클래스 파일(`request_controller.py`, `game_search_service.py` 등)은 `simple_project` 와 **같은 내용의 복사본**입니다.
패키지끼리 import 하지 않기 위해서이며, 테스트가 두 파일이 같은지 확인합니다. 한쪽을 고치면 다른 쪽도 고치세요.

## 읽는 순서

1. `game_graph_controller.py`
2. `game_graph_workflow_service.py` → `game_supervisor_service.py`
3. `game_graph_search_service.py` → `game_repository.py` / `.cypher`
4. `game_graph_answer_service.py`
