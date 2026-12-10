# Simple Project 공통 개발 가이드

Steam 참조 구현 `steam_game_recommender_postgresql` 의 `simple_project`·`simple_project_graph` 에 적용한다.
기존 `simple`·`simple_graph`(함수 중심)는 바뀌지 않으며, 무역 업무 패키지(`trade_compliance_assistant`)의 규칙도 아니다.

## 1. 목적

**Full Features, Simple Code.** LangGraph, Agent, Guardrails, 고급 RAG 를 갖춘 RAG·GraphRAG 의 **객체지향 참조 구현**이다.

- 원본 저장소에서 검증한 구현을 옮겨 온 것이다. 알고리즘, 프롬프트, SQL·Cypher, 안전 정책, 상태값, 실행 결과 구조를 유지한다.
- 초심자가 "어떤 객체가 무엇을 책임지고, 누가 누구를 만들어 쓰는가"를 읽을 수 있어야 한다.
- 코드 주석의 "Lite Project" 는 원본 저장소에만 있는 함수 중심 구현을 가리킨다.

## 2. 패키지와 의존성

| 패키지 | 데이터 |
|---|---|
| `steam_game_recommender_postgresql/simple_project` | PostgreSQL |
| `steam_game_recommender_postgresql/simple_project_graph` | Neo4j |

- 서로 import 하지 않는다. `simple`·`simple_graph`·`evaluation` 도 import 하지 않는다. `common` 은 사용한다.
- 사용하는 것: LangGraph, Supervisor·Verification Agent, Langfuse, NeMo Guardrails(0.25.0), 고급 RAG.
- DB 는 읽기 전용이다. 적재·DDL·그래프 쓰기를 하지 않는다.

## 3. 계층과 책임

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

## 4. 객체지향 규칙

| 하는 것 | 하지 않는 것 |
|---|---|
| 필요한 객체를 **생성자로 받는다** | 자체 DI 컨테이너, Factory, 전역 객체 |
| 요청 상태(DB 세션, client, 조회한 게임)는 객체가 가진다 (캡슐화) | 요청 사이에 객체를 공유 |
| 객체는 Controller 가 **요청마다 새로 조립**하고 `finally` 에서 닫는다 | 닫는 책임이 여러 곳에 흩어짐 |
| 상태가 없는 계산(BM25, RRF, 인용 검사)은 **함수**로 둔다 | 함수를 억지로 클래스로 감싸기 |
| 상속은 GraphRAG 가 RAG 의 동작 일부를 바꿀 때만 | 인터페이스·추상 클래스, 깊은 상속 |
| 공식 라이브러리를 직접 쓴다 | 라이브러리 Wrapper, 자체 Agent·RAG 프레임워크 |

## 5. 파일 규칙

- 파일 이름은 `*_controller.py`, `*_service.py`, `*_repository.py` 이고 파일명과 핵심 클래스명을 맞춘다. `tracing.py`·`result_view.py` 는 기술 지원·화면 파일이다.
- 두 패키지에서 같은 내용인 파일은 **바이트까지 같게** 유지하고 테스트로 확인한다. 한쪽을 고치면 다른 쪽도 고친다.

## 6. 실행 계약

```python
recommend_games(question, *, search_only=False, technique=None) -> dict
recommend_graph_games(question, *, search_only=False, search_scope="evaluation", technique=None) -> dict
```

결과 key: `rankings`, `ranked_games`, `reranking_skipped`, `status`(`SEARCH_ONLY`·`ANSWERED`·`WITHHELD`·`BLOCKED`), `answer`, `verification`, `withheld_reason`, `blocked_reason`, `advanced`, `request_id`, `trace_id`. GraphRAG 는 `evidence`, `strategy`, `supervisor` 가 더 있다. 일반 RAG 는 Supervisor 가 없어 `supervisor` 대신 실행한 노드 이름 목록 `steps` 를 준다.

## 7. 안전·추적·API

- 질문 검사 → 검색 자료 검사 → 근거 검증 → 답변 검사. 어떤 경로(고급 RAG 포함)도 건너뛰지 않는다. 검사를 못 하면 답하지 않는다.
- Langfuse 에 질문·답변·본문 원문을 보내지 않는다 (`TRACE_CAPTURE_TEXT` 를 켠 경우의 질문·답변만 예외).
- OpenAI 요청은 재시도 없음, timeout 30초.
- Mock 금지. 실제 DB(읽기)·실제 API 로 대표 사례를 확인한다. `pytest` 기본 실행은 유료 호출을 하지 않는다 (`tests/steam_simple_project/conftest.py`).

### Guardrails 동시성

- 검사는 `common/background_loop.py` 의 **전용 이벤트 루프 하나**에서 `check_async` 로 실행한다. 동기 `check()` 를 쓰지 않는다.
  NeMo 0.25.0 은 비동기 HTTP 클라이언트 하나를 프로세스 전체가 공유해서, 이벤트 루프가 둘 이상이면 한쪽 검사가 타임아웃된다.
- NeMo 객체는 설정 폴더마다 전용 루프에서 한 번만 만들어 재사용한다. 설정 YAML 을 고치면 프로세스를 다시 시작한다.
- 검사끼리는 루프 안에서 동시에 진행된다. 요청이나 검사를 lock 으로 직렬화하지 않고, 요청마다 루프·스레드를 만들지 않는다.
- 검사 후 `events_history_cache` 를 비운다 (객체를 재사용하면 NeMo 가 대화 원문을 계속 쌓는다).
- 검사 1회의 상한은 `CHECK_TIMEOUT_SECONDS`(75초)다. 넘으면 작업을 취소하고 `guard_unavailable` 로 중단한다 (fail-closed).
