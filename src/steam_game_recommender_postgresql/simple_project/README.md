# Steam Simple Project (PostgreSQL RAG)

LangGraph 워크플로, 근거 검증 Agent, Guardrails, 고급 RAG 를 갖춘 RAG 를 객체지향으로 구현한 팀 참조 코드입니다. 구조와 규칙은 `docs/guides/simple_project/`. 원본 저장소에서 이관했으며 코드 주석의 "Lite Project" 는 원본 저장소에만 있는 함수 중심 구현을 가리킵니다.

## 실행

프로젝트 루트에서 실행합니다. `.env` 에 `OPENAI_API_KEY` 와 `DB_URL` (PostgreSQL)이 필요합니다 (`LANGFUSE_*` 는 선택). DB 는 읽기만 합니다.

```bash
uv run streamlit run src/steam_game_recommender_postgresql/simple_project/streamlit_app.py
uv run python -m steam_game_recommender_postgresql.simple_project.main --sample-id SG001 --answer
uv run python -m steam_game_recommender_postgresql.simple_project.main "질문" --answer --technique crag
```

```python
from steam_game_recommender_postgresql.simple_project.game_controller import recommend_games

result = recommend_games("협동 퍼즐 게임 추천해줘", search_only=False, technique=None)
```

## 읽는 순서

1. `game_controller.py` → `request_controller.py` — 객체를 어떻게 조립하고 언제 닫는가
2. `game_workflow_service.py` — 실행 순서 (LangGraph)
3. `game_search_service.py` → `game_repository.py` — 검색
4. `game_answer_service.py` → `game_verification_service.py` — 답변과 근거 검증
5. `game_guard_service.py` — 안전성 검사
6. `advanced_search_service.py` — 고급 RAG

## 클래스와 책임

| 클래스 | 파일 | 책임 | 가지고 있는 것 |
|---|---|---|---|
| `GameController` | `game_controller.py` | 객체 조립 | - |
| `RequestController` | `request_controller.py` | 요청 실행·자원 정리·결과 변환 (부모 클래스) | - |
| `GameWorkflowService` | `game_workflow_service.py` | LangGraph 노드와 분기 | 아래 다섯 Service |
| `GameSearchService` | `game_search_service.py` | 임베딩·검색·RRF·재순위화 | API client, Repository, 검색 범위 |
| `AdvancedSearchService` | `advanced_search_service.py` | 고급 RAG 4가지 | API client, SearchService |
| `GameAnswerService` | `game_answer_service.py` | 프롬프트·답변 | API client |
| `GameVerificationService` | `game_verification_service.py` | 검증·복구 결정 | API client |
| `GameGuardService` | `game_guard_service.py` | 안전성 검사 | 설정 폴더 |
| `GameRepository` | `game_repository.py` | 읽기 전용 SQL | DB 세션 |

## 상태

`SEARCH_ONLY` · `ANSWERED`(근거 검증 통과) · `WITHHELD`(근거 부족·검증 실패·범위 밖) · `BLOCKED`(안전 정책 차단).
실행 오류는 예외로 전달합니다.
