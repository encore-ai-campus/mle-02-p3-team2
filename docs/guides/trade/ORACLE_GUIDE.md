# 무역 업무 Oracle 판 가이드

PostgreSQL 판(`src/trade_compliance_assistant_postgresql/`)과 같은 기능의 Oracle 구현이다: `src/trade_compliance_assistant/`.
패키지 구성·클래스·실행 흐름·검색 방식은 [구조와 실행 가이드](TRADE_GUIDE.md)와 같고, 이 문서는 다른 점만 설명한다.
두 구현은 서로 import 하지 않는다.

> **현재 상태:** 코드, DDL, 이관 도구를 작성했고 Oracle 서버에서 SQL 을 검증했다. **스키마 생성과 데이터 적재는 아직 하지 않았다.**
> 적재 전에는 Oracle 판 애플리케이션이 "무역 테이블이 없다"고 알리고 실행되지 않는다.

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

- DDL: [`database/oracle/trade_compliance_assistant/`](../../../database/oracle/trade_compliance_assistant/)
  - `01_create_schema_admin.sql`: ADMIN 이 한 번 실행. 접속할 수 없는 소유자 스키마를 만들고 `ACADEMY_USER` 에 이 스키마 한정 권한을 준다 (DROP·DELETE 권한 없음).
  - `02_create_tables.sql`: 16개 테이블, 시퀀스 4개, 인덱스, 한글 코멘트. 원본의 PK·UNIQUE·CHECK 를 옮겼고 물리 FK 는 원본처럼 없다.
- 논리 모델은 PostgreSQL 과 같다. 추가한 것은 사례·원산지기준·규제 테이블의 `EMBEDDING`, `SEARCH_TEXT_HASH`, `EMBEDDING_UPDATED_AT` 뿐이다.

## 3. 설치와 이관 순서

`.env` 에 `ORACLE_*`, `OPENAI_API_KEY`, `NEO4J_*` 를 넣는다. 이관과 대조에는 원본 PostgreSQL 접속 설정도 필요하다.
각 명령은 `--execute` 없이 실행하면 계획만 출력한다.

```bash
# 1) ADMIN: database/oracle/trade_compliance_assistant/01_create_schema_admin.sql 실행
# 2) 테이블 생성
uv run python -m trade_compliance_assistant.data_pipeline.apply_ddl --execute
# 3) 데이터 이관 (755,933행. PK 가 없는 행만 넣으므로 끊기면 다시 실행)
uv run python -m trade_compliance_assistant.data_pipeline.migrate_from_postgres --execute
# 4) 전수 대조 (읽기)
uv run python -m trade_compliance_assistant.data_pipeline.verify_migration
# 5) 벡터 저장 (PostgreSQL 판의 색인 파일을 재사용, API 호출 없음)
uv run python -m trade_compliance_assistant.data_pipeline.build_vector_index --execute
# 6) 공유 그래프와 키·관계 대조 (읽기)
uv run python -m trade_compliance_assistant.data_pipeline.verify_graph
```

색인 파일이 없는 환경에서는 5)에 `--allow-api` 를 붙여 임베딩을 만든다 (유료, 약 730건).

## 4. 실행

```bash
uv run streamlit run src/trade_compliance_assistant/<패키지>/streamlit_app.py
uv run python -m trade_compliance_assistant.<패키지>.main "베트남에 HS 330499 를 수출할 때 관세율은?"
uv run python -m trade_compliance_assistant.tools.evaluate --packages simple_project --ragas   # 유료
TRADE_ORACLE_INTEGRATION=1 uv run pytest tests/trade_oracle -q                                  # 적재 후, 읽기 전용
```

`<패키지>`는 `simple`, `simple_graph`, `simple_project`, `simple_project_graph`.

## 5. 검증 상태 (2026-12-10)

적재 전 검증: PostgreSQL 의 실제 행을 바인드로 보내 임시 결과 집합을 만들고, Oracle 판의 SQL 을 Oracle 26ai 서버에서 실행해 PostgreSQL 판 결과와 비교했다 (객체를 만들지 않음).

| 비교 대상 | 결과 |
|---|---|
| 국가·출처·협정 기준 정보 | 일치 |
| 근거 문서 전체: 사례 146, 원산지기준 188, 규제 395, HS 품명 20,431 | 일치 |
| 관세율 문서와 세율 원문 (5개 국가·품목 조합, 데이터 없는 조합 1개) | 일치 |
| 한국 수입 관세율, 전략물자, 협정, 하위 세번 | 일치 |
| 키워드 검색 순위 5종, 벡터 검색 순위 20종 | 일치 |

아직 확인하지 않은 것: DDL 실행, 데이터 이관과 전수 대조, 실제 테이블에서의 성능, 공유 그래프 대조, CLI·Streamlit·평가의 실제 실행.
