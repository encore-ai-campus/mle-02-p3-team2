# Simple Project GraphRAG 개발 가이드

공통 규칙은 [공통 가이드](SIMPLE_PROJECT_COMMON_GUIDE.md), RAG 구조는 [RAG 가이드](SIMPLE_PROJECT_RAG_GUIDE.md). 이 문서는 `simple_project_graph` 가 **다른 부분만** 정한다.

## 1. RAG 클래스를 상속해 바꾸는 곳

| 파일 | 클래스 | 부모 | 바꾸는 것 |
|---|---|---|---|
| `game_graph_controller.py` | `GameGraphController` | `RequestController` | 그래프 객체 조립, 검색 범위, 결과에 `evidence`·`strategy`·`supervisor` |
| `game_graph_workflow_service.py` | `GameGraphWorkflowService` | `GameWorkflowService` | Supervisor 중심의 그래프, `graph_worker` 노드 |
| `game_graph_search_service.py` | `GameGraphSearchService` | `GameSearchService` | BM25·벡터·개념 검색, Multi-hop, 개념 근거 |
| `game_graph_answer_service.py` | `GameGraphAnswerService` | `GameAnswerService` | 개념 근거·관계 경로가 들어간 프롬프트 |

패키지끼리 import 하지 않으므로 부모 클래스 파일은 `simple_project` 와 같은 내용의 복사본을 이 패키지에 둔다 (테스트가 바이트 동일을 확인한다).

새로 더하는 것은 `game_supervisor_service.py` 의 `GameSupervisorService` 와, Neo4j 용 `game_repository.py` / `.cypher` 다.
검증·안전 검사·고급 RAG·추적·화면 파일은 RAG 패키지와 같은 내용이다.

## 2. 실행 흐름

```text
START → input_guard ─→ supervisor ─┬→ search_worker      (전략에 따라 Multi-hop)
             │             ▲       ├→ graph_worker       (개념 근거)
             │             │       ├→ answer_generation
             │             │       ├→ verification
             │             └───────┘
             │                     └→ output_guard → END
             └→ END
```

- Supervisor 는 검색 전략(`hybrid`·`multihop`)을 LLM 으로 요청당 1회 고르고, 다음 작업은 코드가 정한다. 실패하면 `hybrid`. 방문 상한 12회.
- Multi-hop 은 질문에 이름이 나온 게임에서 개념을 거쳐 연결된 게임을 찾는다. 없으면 `hybrid` 로 대체하고 기록한다.
- 그래프는 읽기만 한다. 노드·관계·인덱스를 만들지 않는다.
- 부모의 노드를 그래프에 등록할 때는 `input_schema=GraphRecommendState` 를 지정한다. 지정하지 않으면 LangGraph 가 부모의 타입 주석에 없는 `evidence` 를 노드에 넘기지 않는다.
