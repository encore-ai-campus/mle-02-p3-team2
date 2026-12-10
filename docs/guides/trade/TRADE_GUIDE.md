# 무역 업무 RAG·GraphRAG 구조와 실행 가이드

수출입 담당자의 질문에 관세율, FTA·원산지결정기준, 품목분류 사례, 수입규제, 전략물자 자료를 근거로 답한다.
참고용 정보이며 법적 효력이 없고, FTA 적용 여부나 품목분류를 확정하지 않는다.

코드 위치: `src/trade_compliance_assistant_postgresql/` (PostgreSQL 판). Oracle 판 `src/trade_compliance_assistant/` 은 [Oracle 판 가이드](ORACLE_GUIDE.md)를 본다.

## 1. 패키지

| 패키지 | 구성 | 먼저 읽을 파일 |
|---|---|---|
| `simple` | 질문 분석 → 정확 조회 + 하이브리드 검색 → 답변 → 코드 검사 | `trade_controller.py` |
| `simple_graph` | `simple` + Neo4j 관계 탐색 | `trade_graph_controller.py` |
| `simple_project` | `simple` + LangGraph, Guardrails, Verification Agent, 고급 RAG, Langfuse | `trade_workflow_service.py` |
| `simple_project_graph` | `simple_project` + Supervisor, Multi-hop | `trade_graph_workflow_service.py` |
| `data_pipeline` | 벡터 색인 생성, Neo4j 적재·대조 | `build_vector_index.py`, `load_graph.py` |
| `evaluation` | 전달받은 레코드 평가 (검색 지표, 인용, RAGAS, Judge) | [README](../../../src/trade_compliance_assistant_postgresql/evaluation/README.md) |
| `tools` | 네 패키지의 실행 결과를 평가 레코드로 연결 | `evaluate.py` |

네 업무 패키지는 서로 import 하지 않고 각각 독립해서 실행한다. 역할이 같은 파일은 내용이 같으며 `tests/trade/test_trade_packages.py` 가 확인한다.

## 2. 클래스

| 클래스 | 파일 | 하는 일 |
|---|---|---|
| `TradeRepository` | `trade_repository.py/.sql` | PostgreSQL 읽기. 행을 "근거 문서"(ID, 본문, 출처)로 만든다 |
| `QuestionAnalysisService` | `question_analysis_service.py` | 질문에서 HS 코드, 품목, 수입국, 협정, 주제를 뽑고 코드로 검증 |
| `TradeSearchService` | `trade_search_service.py` | HS 코드 확정, 정확 조회, SQL 키워드 + BM25 + 벡터 → RRF → 재순위화 |
| `TradeAnswerService` | `trade_answer_service.py` | 근거 기반 답변, 인용 ID·세율 숫자 검사, 적용 조건 안내 |
| `TradeGraphRepository` | `trade_graph_repository.py/.cypher` | Neo4j 읽기 |
| `TradeGraphSearchService` | `trade_graph_search_service.py` | 검색 결과에서 출발해 관계 경로와 관련 근거를 더함 |
| `TradeWorkflowService` | `trade_workflow_service.py` | LangGraph 실행 순서 |
| `TradeSupervisorService` | `trade_supervisor_service.py` | 검색 전략 선택(hybrid / multihop)과 작업 위임 |
| `TradeVerificationService` | `trade_verification_service.py` | 답변을 근거와 대조, 실패하면 재검색 또는 재생성 1회 |
| `TradeGuardService` | `trade_guard_service.py` | NeMo Guardrails 로 질문·검색 자료·답변 검사 |
| `AdvancedSearchService` | `advanced_search_service.py` | Query Rewriting, Decomposition, HyDE, Corrective RAG |
| `RequestController` | `request_controller.py` | 요청 한 건의 공통 처리(자원 생성·정리, 로그, Trace) |

## 3. 실행 흐름

```text
simple_project
  입력 검사 → 검색 → 답변 생성 → 검증 → 출력 검사
                 ▲        ▲          │
                 └────────┴──────────┘  근거 부족이면 재검색, 근거에 없는 주장이면 재생성 (최대 1회)

simple_project_graph
  입력 검사 → Supervisor ⇄ (검색 / 관계 탐색 / 답변 생성 / 검증) → 출력 검사
```

결과 상태: `ANSWERED`, `WITHHELD`(근거 부족·검증 실패·무역과 무관), `BLOCKED`(안전 정책), `SEARCH_ONLY`.

## 4. 검색 방식

- 관세율·원산지결정기준·분류 사례·규제·전략물자는 품목·국가·협정을 확정한 뒤 **SQL 조건으로 조회**한다. 검색 점수로 고르지 않는다.
- 서술형 자료(사례, 원산지기준, 규제)와 품명은 SQL 키워드, BM25, 벡터 검색을 RRF 로 합치고 LLM 이 재순위화한다.
- 근거 문서 ID: `HS:`, `TARIFF:<국가>:<HS6>`, `KRRATE:<HS10>`, `PSR:<협정>:<번호>`, `CASE:`, `MEASURE:`, `CONTROL:<HS10>`, `FTA:`

정확성을 위해 코드가 보장하는 것:

- 세율은 원문(`rate_raw`)과 함께 보여 준다. 숫자 값이 없는(NULL) 세율은 0% 로 표시하지 않는다.
- 답변이 인용한 ID 가 근거에 없거나, 근거에 없는 % 숫자가 있으면 답변을 반환하지 않는다.
- FTA 적용 조건, RCEP 원산지 구분, 품명 추정 HS 코드 같은 안내 문구는 LLM 이 아니라 코드가 붙인다.
- 데이터에 없는 나라·품목은 비슷한 자료로 채우지 않고 "확인하지 못함"으로 알린다.

## 5. 데이터

- PostgreSQL 스키마 `trade_compliance_assistant` (16개 테이블)를 읽기 전용으로 쓴다.
- 벡터 색인은 DB 가 아니라 로컬 파일 `data/trade_compliance_assistant_postgresql/vector_index.npz` (Git 제외).
- 그래프는 관계만 담는다. 세율과 본문은 PostgreSQL 에 있다.

| 노드 | 관계 |
|---|---|
| `TC_HS`, `TC_CASE`, `TC_LEGAL`, `TC_ORIGIN_RULE`, `TC_AGREEMENT`, `TC_COUNTRY`, `TC_MEASURE`, `TC_CONTROL` (모두 `TC_NODE`) | `TC_PARENT_OF`(품목 계층), `TC_HAS_CASE`, `TC_REFERENCES`(사례→분류 근거), `TC_HAS_ORIGIN_RULE`, `TC_BELONGS_TO`(원산지기준→협정), `TC_HAS_PARTY`, `TC_MAY_BE_CONTROLLED_AS`, `TC_IMPOSES`(나라→조치) |

원천에서 연결이 확인된 것만 관계로 만든다. 관계 탐색은 직접 관계(품목 계층, 품목→원산지기준→협정→당사국, 나라→협정·규제)와
Multi-hop(사례→같은 분류 근거→다른 사례→다른 품목, 품목→통제번호→다른 품목)이다.

## 6. 설치와 설정

```bash
uv sync                          # 평가까지 쓰면 uv sync --extra evaluation
cp .env.example .env             # 값 입력. .env 는 Git 에 넣지 않는다
```

| 변수 | 용도 |
|---|---|
| `OPENAI_API_KEY` | 분석·임베딩·재순위화·답변·검증 |
| `TRADE_DB_URL` (없으면 `DB_URL`) | 무역 스키마가 있는 PostgreSQL |
| `TRADE_NEO4J_URI`·`USERNAME`·`PASSWORD`·`DATABASE` (넷 다 비우면 `NEO4J_*`) | 그래프 패키지 |
| `LANGFUSE_PUBLIC_KEY`·`SECRET_KEY`·`BASE_URL` | 선택. 없으면 추적 없이 실행. 질문·문서 원문은 보내지 않는다 |

## 7. 실행

프로젝트 루트에서 실행한다. `<패키지>`는 `simple`, `simple_graph`, `simple_project`, `simple_project_graph`.

```bash
# 화면
uv run streamlit run src/trade_compliance_assistant_postgresql/<패키지>/streamlit_app.py
# CLI
uv run python -m trade_compliance_assistant_postgresql.<패키지>.main "베트남에 HS 330499 를 수출할 때 관세율은?"
uv run python -m trade_compliance_assistant_postgresql.simple_project.main "질문" --technique crag   # rewrite, decompose, hyde, crag
```

데이터 준비:

```bash
# 벡터 색인: 먼저 대상·예상 비용 확인, --execute 로 생성 (유료)
uv run python -m trade_compliance_assistant_postgresql.data_pipeline.build_vector_index [--execute] [--include-hs]
# 그래프: 기본은 계획만 출력. 적재는 DB 에 쓰므로 팀 합의 후 실행 (현재 DB 에는 적재돼 있다)
uv run python -m trade_compliance_assistant_postgresql.data_pipeline.load_graph
uv run python -m trade_compliance_assistant_postgresql.data_pipeline.load_graph --execute --confirm-database <DB 이름>
uv run python -m trade_compliance_assistant_postgresql.data_pipeline.load_graph --verify
```

평가와 테스트:

```bash
uv run python -m trade_compliance_assistant_postgresql.tools.evaluate --packages simple_project --ragas   # 유료
uv run pytest -q                                     # 유료 API 를 호출하지 않는다
TRADE_DB_INTEGRATION=1 uv run pytest tests/trade -q  # 실제 PostgreSQL 읽기 전용 확인
TRADE_NEO4J_INTEGRATION=1 uv run pytest tests/trade -q  # 적재된 그래프와 PostgreSQL 대조, 관계 탐색 (읽기)
```

## 8. 알려진 제약

- 그래프가 적재되지 않은 DB 에서는 그래프 패키지가 관계 탐색 없이 답하고 그 사실을 알린다.
- 그래프 적재는 추가·갱신만 하므로 PostgreSQL 에서 없어진 데이터는 그래프에 남는다.
- 품명만 있는 질문은 HS 코드를 추정한다. 품명 임베딩이 없어 키워드·BM25 로 후보를 찾는다.
- 한국 수입 관세율의 세율 구분 부호는 뜻이 확인되지 않았다.
- 무역규제 조치에는 HS 코드가 없어 품목 이름으로만 좁힌다.
- 첫 요청은 검색 대상 문서 약 2만 건을 읽고 색인을 만드느라 10초 이상 더 걸린다.
- 원천 자료 일부는 재배포 조건이 확인되지 않아 저장소에 본문을 넣지 않는다 ([데이터 이용 조건](../../../research/trade_compliance_assistant/DATA_LICENSE.md)).
