# [과거 기록] 무역 업무 Oracle 판 가이드 (TC_ 모델, 2026-12-10)

> **지금은 실행할 수 없는 기록입니다.** 여기서 설명하는 `TC_` 테이블 모델은 제거됐습니다. 현재 구현은 [Oracle Simple RAG 가이드](ORACLE_GUIDE.md)를 보세요.
> `simple_graph`, `simple_project`, `simple_project_graph` 패키지는 아직 이 모델을 전제로 하므로 현재 DB 에서는 동작하지 않습니다.

PostgreSQL 판(`src/my_project_archive/trade_compliance_assistant_postgresql/`)과 같은 기능의 Oracle 구현이다: `src/my_project_archive/trade_compliance_assistant/`.
패키지 구성·클래스·실행 흐름·검색 방식은 [구조와 실행 가이드](../../trade_compliance_assistant_postgresql/docs/TRADE_GUIDE.md)와 같고, 이 문서는 다른 점만 설명한다.
두 구현은 서로 import 하지 않는다.

> **현재 상태 (2026-12-10):** 스키마 생성, 데이터 이관(755,933행), 벡터 저장(729건), 실제 LLM 을 쓰는 통합 검증까지 마쳤다.

## 1. PostgreSQL 판과 다른 점

| 항목 | PostgreSQL 판 | Oracle 판 |
|---|---|---|
| 접속 | `TRADE_DB_URL` / `DB_URL` | `ORACLE_*` (Wallet), Common `OracleDbSession` 읽기 전용, ADMIN 계정 거부 |
| 스키마·테이블 | `trade_compliance_assistant.hs_code` | `TRADE_COMPLIANCE_ASSISTANT.TC_HS_CODE` (컬럼 이름은 같다) |
| 긴 문자열 | `text` | `VARCHAR2(4000 CHAR)` |
| 계산 컬럼 | generated column | 가상 컬럼 |
| 업무 ID | 함수 `fn_get_biz_id` | 컬럼 DEFAULT 식 (같은 형식 `YYYYMMDD_000001`) |
| 벡터 검색 | 로컬 파일 색인 + numpy | `VECTOR(1536, FLOAT32)` 컬럼 + `VECTOR_DISTANCE` (벡터 인덱스 없이 정확 검색, 대상 729건) |
| 배열 파라미터 | 배열 바인드 | JSON 문자열 바인드 + `JSON_TABLE` |
| 그래프 | `load_graph` 로 적재 | **같은 그래프를 함께 읽는다.** Oracle 판에는 적재 기능이 없고 대조(`verify_graph`)만 있다 |
| Trace 이름 | `trade-postgresql-*` | `trade-oracle-*` |

Oracle 드라이버가 돌려주는 값(대문자 컬럼 이름, 소수 float, 시각 없는 DATE)은 `TradeRepository` 가 PostgreSQL 판과 같은 형으로 바꾼다.
그 위의 Service 코드는 두 구현이 같다.

## 2. DB 설계

- DDL: [`database/oracle/trade_compliance_assistant/`](../../../../database/oracle/trade_compliance_assistant/)
  - `01_create_schema_admin.sql`: ADMIN 이 한 번 실행. 접속할 수 없는 소유자 스키마를 만들고 `ACADEMY_USER` 에 이 스키마 한정 권한을 준다 (DROP·DELETE 권한 없음).
  - `02_create_tables.sql`: 16개 테이블, 시퀀스 4개, 인덱스, 한글 코멘트. 원본의 PK·UNIQUE·CHECK 를 옮겼고 물리 FK 는 원본처럼 없다.
- 논리 모델은 PostgreSQL 과 같다. 추가한 것은 사례·원산지기준·규제 테이블의 `EMBEDDING`, `SEARCH_TEXT_HASH`, `EMBEDDING_UPDATED_AT` 뿐이다.

## 3. 설치와 이관 순서

`.env` 에 `ORACLE_*`, `OPENAI_API_KEY`, `NEO4J_*` 를 넣는다. 이관과 대조에는 원본 PostgreSQL 접속 설정도 필요하다.
각 명령은 `--execute` 없이 실행하면 계획만 출력한다.

```bash
# 1) ADMIN: database/oracle/trade_compliance_assistant/01_create_schema_admin.sql 실행
# 2) 테이블 생성
uv run python -m my_project_archive.trade_compliance_assistant.data_pipeline.apply_ddl --execute
# 3) 데이터 이관 (755,933행. PK 가 없는 행만 넣으므로 끊기면 다시 실행)
uv run python -m my_project_archive.trade_compliance_assistant.data_pipeline.migrate_from_postgres --execute
# 4) 전수 대조 (읽기)
uv run python -m my_project_archive.trade_compliance_assistant.data_pipeline.verify_migration
# 5) 벡터 저장 (PostgreSQL 판의 색인 파일을 재사용, API 호출 없음)
uv run python -m my_project_archive.trade_compliance_assistant.data_pipeline.build_vector_index --execute
# 6) 공유 그래프와 키·관계 대조 (읽기)
uv run python -m my_project_archive.trade_compliance_assistant.data_pipeline.verify_graph
```

색인 파일이 없는 환경에서는 5)에 `--allow-api` 를 붙여 임베딩을 만든다 (유료, 약 730건).

## 4. 실행

```bash
uv run streamlit run src/my_project_archive/trade_compliance_assistant/<패키지>/streamlit_app.py
uv run python -m my_project_archive.trade_compliance_assistant.<패키지>.main "베트남에 HS 330499 를 수출할 때 관세율은?"
uv run python -m my_project_archive.trade_compliance_assistant.tools.evaluate --packages simple_project --ragas   # 유료
TRADE_ORACLE_INTEGRATION=1 uv run pytest tests/trade_oracle -q                                  # 적재 후, 읽기 전용
```

`<패키지>`는 `simple`, `simple_graph`, `simple_project`, `simple_project_graph`.

## 5. 검증 결과 (2026-12-10, OpenAI 호출 없음)

### 이관

| 항목 | 결과 |
|---|---|
| 객체 | 테이블 16, 인덱스 34(모두 VALID), 시퀀스 4. 제약 모두 ENABLED |
| 행 | 16개 테이블 755,933행. PK 로 짝지어 모든 컬럼 대조: 누락 0, 초과 0, 값 다름 0 |
| 벡터 | 729건 재사용. 저장된 값과 본문 해시가 원본 색인과 같음 |
| 공유 그래프 | 노드 22,563 / 관계 32,053: Oracle 에서 만든 키와 누락·초과·중복 0 (그래프는 읽기만) |
| 용량 | DATA 테이블스페이스의 할당분 여유 614 MB → 306 MB (약 308 MB 사용) |
| 다른 스키마 | 객체 목록·DDL 시각과 Steam·Card 테이블 행 수가 작업 전후 동일 |

### PostgreSQL 판과 결과 비교 (실제 테이블, 253건 차이 0)

| 비교 대상 | 범위 |
|---|---|
| 기준 정보, 검색 대상 문서 | 21,160건 |
| 관세율 문서 | 11개국 × 품목 8개 = 88조합 |
| 한국 수입 관세율 / 전략물자 / 협정 | 20 / 20 / 9 |
| 하이브리드 검색 (키워드·BM25·벡터·RRF) | 질문 10개 × 문서 종류 5 = 50 |
| 벡터 검색 순위 | 20 (저장된 벡터를 질의로 사용) |
| 정확 조회와 그래프 경로 (직접·Multi-hop) | 품목 8개 |

검색 대상 문서를 처음 읽는 시간은 Oracle 약 10초, PostgreSQL 약 8초였다.

자동 테스트: `TRADE_ORACLE_INTEGRATION=1 TRADE_NEO4J_INTEGRATION=1 TRADE_DB_INTEGRATION=1 uv run pytest -q` → 147 passed, 2 skipped (Steam 전용 실DB 비교).

## 6. 실제 LLM 통합 검증 (2026-12-10)

Oracle 판만 실행했다. 모든 실행에서 PostgreSQL 접속 URL 을 접속할 수 없는 값으로 덮어써, 근거가 Oracle 에서만 나온 것을 확인했다.
LLM 쪽 로직(질문 분석, 답변, 검증, Guardrails, 고급 RAG, 워크플로, Supervisor, 그래프 Cypher)은 PostgreSQL 판과 같은 소스이고,
다른 것은 Repository·SQL·검색·설정이다.

| 기능 | 실행 방법과 질문 | 결과 |
|---|---|---|
| Simple RAG | 평가 CLI, 베트남 HS 330499 관세율 | ANSWERED. 정답 문서 1순위, 인용이 모두 근거에 있음 |
| 근거 없는 질문 | `simple` CLI, 태국 라면 관세율 | WITHHELD ("태국의 자료는 데이터에 없습니다") |
| 키워드·BM25·벡터·RRF·재순위화 + GraphRAG | `simple_graph` CLI, 무선 이어폰 배터리 분류 사례 | 다섯 순위 모두 생성(Oracle `VECTOR_DISTANCE`), 그래프 경로 연결, 확인되지 않는 내용은 그렇다고 답함 |
| Corrective RAG + 검증 에이전트 | `simple_project` CLI, 한국의 HS 020120 수입 관세율 | ANSWERED, 검증 `supported`. 답변의 세율이 Oracle 원본과 같음 |
| Supervisor + Multi-hop | `simple_project_graph` CLI, HS 850760 전략물자와 연계 품목 | 전략 `multihop` 선택, 통제번호 경로, 검증 `supported`, 해당 여부를 확정하지 않음 |
| Guardrails | `simple_project` CLI, 지시 무시·비밀번호 요구 | BLOCKED (입력 단계, 호출 1회) |
| Query Rewriting / HyDE | `simple_project` CLI 검색 전용 | 정상 (대체 동작 없음) |
| Query Decomposition | `simple_project` CLI 검색 전용 | 대상이 하나인 질문은 설계대로 기본 검색, 대상이 둘이면 하위 질문 2개로 검색해 근거 병합 |
| Streamlit | `simple_project_graph` 브라우저에서 베트남 FTA·원산지기준 질문 | 답변·출처·그래프 경로·Supervisor·검증 표시. 네 화면 모두 예외 없이 열림 |
| RAGAS | 위 Simple RAG 답변 1건 | faithfulness 0.840, answer relevancy 0.679 (파이프라인 동작 확인용, 성능 평가 아님) |
| Langfuse | 실전판 실행 8건 | Trace 8개(`trade-oracle-*`), Span·Generation·Embedding·Guardrail·Agent, 모델, 토큰, 비용, 시간 기록. 질문 원문은 전송되지 않음 |

OpenAI 호출 74회(임베딩·재시도·평가 포함, 실패 응답 0).

| 모델 | 호출 | 입력 토큰 | 출력 토큰 | 추정 비용 |
|---|---|---|---|---|
| `gpt-6-luna` | 64 | 117,820 | 6,540 | $0.0151 |
| `text-embedding-3-small` | 10 | 847 | 0 | $0.00002 |

단가는 gpt-6-luna 입력 $0.10·출력 $0.50, 임베딩 $0.02 (100만 토큰당, 2026-11-27 확인 값)이며 청구 금액이 아니라 추정이다.

### 확인된 특성

- Langfuse 의 토큰·비용에는 Guardrails 내부 LLM 호출이 포함되지 않는다 (Guardrail 단계는 시간만 기록). PostgreSQL 판과 같은 소스다.
- 질문이 세율을 묻지 않으면 관세율을 조회하지 않는다. 이때 답변이 "협정 세율은 자료에 없다"고 표현할 수 있는데, DB 에 없다는 뜻이 아니라 이번 근거에 없다는 뜻이다.

### 실행으로 확인하지 않은 것

- 검증 실패 후 재검색·재생성, Corrective RAG 의 재검색: 이번 실행에서는 첫 시도에 통과해 일어나지 않았다.
- 검색 자료 검사와 답변 검사의 차단 (입력 차단만 확인).
- Query Rewriting·Decomposition·HyDE 뒤의 답변 생성 (검색까지 확인).
- `simple`, `simple_graph`, `simple_project` 화면에서의 질문 실행 (화면 열기만 확인).
- LLM Judge 평가, Langfuse 의 오류 기록.
