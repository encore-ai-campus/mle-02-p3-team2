# Simple Project RAG 구조 (PostgreSQL)

전체 구조는 [Simple Project 구조](SIMPLE_PROJECT_ARCHITECTURE.md). 이 문서는 `simple_project` 를 설명한다.

## 1. 파일과 클래스

| 파일 | 클래스·함수 | 책임 |
|---|---|---|
| `config.py` | 상수 | 모델, 검색 개수, 로그 경로, 접속 정책 |
| `game_controller.py` | `GameController`, `recommend_games` | RAG 객체 조립, 진입점 |
| `request_controller.py` | `RequestController` | 요청 공통 처리: 입력 확인, 자원 정리, 결과 구조 (RAG·GraphRAG Controller 의 부모) |
| `game_workflow_service.py` | `GameWorkflowService`, `RecommendState` | LangGraph 노드와 분기 |
| `game_search_service.py` | `GameSearchService` | 임베딩 → 검색 → RRF → 재순위화, 재검색 |
| `advanced_search_service.py` | `AdvancedSearchService` | Query Rewriting·Decomposition·HyDE·Corrective RAG |
| `game_answer_service.py` | `GameAnswerService` | 프롬프트와 답변 |
| `game_verification_service.py` | `GameVerificationService` | Verification Agent: 검증·재생성·재검색·보류 결정 |
| `game_guard_service.py` | `GameGuardService` | NeMo Guardrails |
| `game_repository.py` / `.sql` | `GameRepository` | 읽기 전용 세션과 SQL |
| `golden_dataset_repository.py` | 함수 | 평가 검색 범위와 골든 질문 |
| `tracing.py` | `traced` | Langfuse 추적과 원문 차단 |
| `result_view.py`, `streamlit_app.py`, `main.py` | 함수 | 화면과 CLI |

## 2. 실행 흐름

Supervisor 는 두지 않는다. 일반 RAG 는 검색 전략이 하나라 순서를 LangGraph 의 조건 분기로 정한다.

```text
START → input_guard ──(위험·무관)──→ END
            └→ search_worker ──(검색 전용·생성 전 보류)──→ output_guard → END
                   ▲   └→ answer_generation ──(자료 차단)──→ output_guard
                   │           ▲      └→ verification ──(통과·보류)──→ output_guard
                   │           └──(답변 재생성)──┘ │
                   └──────────(재검색)──────────────┘
```

복구(재생성 또는 재검색)는 요청당 최대 1회다.

## 3. 객체 조립

`GameController.create_repository`·`build_workflow` 에서 조립한다.

```python
repository = GameRepository()                       # 필요할 때 접속
search = GameSearchService(client, repository, game_ids)
workflow = GameWorkflowService(
    search, AdvancedSearchService(client, search), GameAnswerService(client),
    GameVerificationService(client), GameGuardService())
```
