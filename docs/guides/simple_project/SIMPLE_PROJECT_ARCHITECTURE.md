# Simple Project 구조

Steam 참조 구현 `steam_game_recommender_postgresql` 의 `simple_project`·`simple_project_graph` 가 어떻게 구성되고 동작하는지 설명한다.
LangGraph 워크플로, Supervisor·Verification Agent, NeMo Guardrails(0.25.0), 고급 RAG, Langfuse 추적을 객체지향으로 구현했다.
코드 주석의 "Lite Project" 는 원본 저장소에만 있는 함수 중심 구현을 가리킨다.

## 1. 패키지

| 패키지 | 데이터 | 상세 |
|---|---|---|
| `steam_game_recommender_postgresql/simple_project` | PostgreSQL | [RAG 구조](SIMPLE_PROJECT_RAG_GUIDE.md) |
| `steam_game_recommender_postgresql/simple_project_graph` | Neo4j | [GraphRAG 구조](SIMPLE_PROJECT_GRAPH_GUIDE.md) |

두 패키지는 서로, 그리고 `simple`·`simple_graph`·`evaluation` 을 import 하지 않으며 `common` 을 사용한다.
그래서 두 패키지에 같은 내용의 파일이 있고, 테스트가 두 파일이 같은지 확인한다. DB 와 그래프는 읽기만 한다.

## 2. 계층과 책임

```text
Controller          요청 하나의 자원 생성·정리, 결과 구조
  └ WorkflowService  LangGraph 로 실행 순서 정의, 노드는 Service 를 호출
       ├ SearchService      임베딩·검색·RRF·재순위화
       ├ AdvancedSearchService   고급 RAG (SearchService 를 사용)
       ├ AnswerService      프롬프트·답변
       ├ VerificationService     답변 검증·복구 결정
       ├ GuardService       NeMo Guardrails
       └ (Graph) SupervisorService   검색 전략·다음 작업
Repository           Common DB 세션 + SQL/Cypher Mapper
```

객체는 Controller 가 요청마다 새로 조립하고 요청이 끝나면 닫는다. 필요한 객체는 생성자로 받으며, BM25·RRF·인용 검사처럼 상태가 없는 계산은 함수다.

## 3. 실행 함수와 결과

```python
recommend_games(question, *, search_only=False, technique=None) -> dict
recommend_graph_games(question, *, search_only=False, search_scope="evaluation", technique=None) -> dict
```

결과 key: `rankings`, `ranked_games`, `reranking_skipped`, `status`(`SEARCH_ONLY`·`ANSWERED`·`WITHHELD`·`BLOCKED`), `answer`, `verification`, `withheld_reason`, `blocked_reason`, `advanced`, `request_id`, `trace_id`. GraphRAG 는 `evidence`, `strategy`, `supervisor` 가 더 있다. 일반 RAG 는 Supervisor 가 없어 `supervisor` 대신 실행한 노드 이름 목록 `steps` 를 준다.

## 4. 안전·추적

- 질문 검사 → 검색 자료 검사 → 근거 검증 → 답변 검사 순서이며, 고급 RAG 를 써도 건너뛰지 않는다. 검사를 하지 못하면 답하지 않는다.
- Langfuse 에는 질문·답변·본문 원문을 보내지 않는다 (`TRACE_CAPTURE_TEXT` 를 켠 경우의 질문·답변만 예외).
- OpenAI 요청은 재시도 없이 timeout 30초다.

### Guardrails 동시성

- 검사는 `common/background_loop.py` 의 **전용 이벤트 루프 하나**에서 `check_async` 로 실행한다. 동기 `check()` 를 쓰지 않는다.
  NeMo 0.25.0 은 비동기 HTTP 클라이언트 하나를 프로세스 전체가 공유해서, 이벤트 루프가 둘 이상이면 한쪽 검사가 타임아웃된다.
- NeMo 객체는 설정 폴더마다 전용 루프에서 한 번만 만들어 재사용한다. 설정 YAML 을 고치면 프로세스를 다시 시작한다.
- 검사끼리는 루프 안에서 동시에 진행된다. 요청이나 검사를 lock 으로 직렬화하지 않고, 요청마다 루프·스레드를 만들지 않는다.
- 검사 후 `events_history_cache` 를 비운다 (객체를 재사용하면 NeMo 가 대화 원문을 계속 쌓는다).
- 검사 1회의 상한은 `CHECK_TIMEOUT_SECONDS`(75초)다. 넘으면 작업을 취소하고 `guard_unavailable` 로 중단한다 (fail-closed).
