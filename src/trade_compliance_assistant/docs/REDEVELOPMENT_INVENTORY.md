# 재개발 대상과 재사용 가능 코드 (현행 DB 구조 대비)

2026-12-15. 소스에 쓰인 대문자 식별자(테이블·컬럼 이름)를 현행 Oracle 카탈로그와 비교한 **정적 점검**이다. 실행·동작 검증은 하지 않았다. 구형 프로그램은 전면 재개발 예정이므로 이번에 수정하지 않았다.

## 재개발이 필요한 코드 (현행 스키마와 이름이 다름)

| 파일 | 불일치 | 비고 |
|---|---|---|
| `tools/data_pipeline/load_reference_data.py` | `TCA_HS_CODE`, `TCA_HS_CODE_EVIDENCE`, `TCA_CUSTOMS_TERRITORY`, `HS_CODE`, `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL`, `COUNTRY_CODE` 등 | 현행은 `TCA_HS_CD`, `TCA_HS_CD_EVD`, `TCA_TERRITORY`, `HS_CD`, `VALID_START_DATE`, `VALID_END_DATE`, `COUNTRY_CD` |
| `tools/data_pipeline/load_tariff_data.py` | 2026-12-16 현행 컬럼 이름으로 수정 | 읽기 전용 대조에서 674,545행·구성 요소 일치. `--execute` 는 실행하지 않았다. 관세 영역·HS 판본·원천 파일은 DB 에 등록돼 있어야 한다 |
| `tools/data_pipeline/load_documents.py` | `TCA_DOCUMENT*`, `TCA_CLASSIFICATION_DECISION*`, `TCA_DOC_VERSION_ARTIFACT`, `TCA_HS_CODE` 등 | 현행은 `TCA_DOC`, `TCA_DOC_*`, `TCA_CLSF_DCSN*` |
| `tools/data_pipeline/build_chunks.py` | `TCA_DOCUMENT`, `TCA_DOCUMENT_CHUNK`, `TCA_DOCUMENT_VERSION` | 현행 청크는 `TCA_DOC_CHUNK`, `TCA_DOC_SEM_CHUNK` |
| `tools/data_pipeline/verify_load.py`, `verify_graph.sql` | 위와 같은 이전 테이블·컬럼 | |
| `tools/data_pipeline/tariff_rate_parser.py`, `source_catalog.py` | 반환 키가 `RATE_FORM_CODE`, `COMBINE_RULE_CODE`, `UNIT_BASIS_CODE`, `DECISION_CODE` 등 이전 이름 | 파서 로직은 재사용 가능, 키 이름만 변경 |
| `tools/data_pipeline/build_vector_index.py` | `CLASSIFICATION_CASE_ID`, `ORIGIN_RULE_ID`, `ROW_ID` | 이전 구조 가정 |
| `simple/trade_repository.sql`, `simple_graph/...`, `simple_project/...`, `simple_project_graph/...` 의 `trade_repository.sql` | `TCA_CLASSIFICATION_DECISION*`, `TCA_DOCUMENT*`, `CLASSIFICATION_CASE_ID`, `DECISION_CODE`, `EFFECTIVE_FROM`, `BASIS_RAW` 등 | 조회 SQL 전면 재작성. simple 3계열 SQL 은 서로 거의 같은 이전 구조 |
| 위 4곳의 `trade_repository.py`, `trade_answer_service.py` | 결과 키 `HS_CODE`, `COUNTRY_CODE`, `AGREEMENT_CODE` | SQL 과 함께 변경 |
| `tools/data_pipeline/apply_ddl.py` | 읽는 파일이 이전 `02_create_tables.sql` | 공통 `database/oracle/tools/apply_ddl.py` 와 90번 사용 |

## 재사용 후보 (이름 불일치 없음, 단 동작은 재검증 필요)

| 구분 | 파일 |
|---|---|
| 접속·공통 | `tools/data_pipeline/oracle_connection.py`, `tca_support.py` |
| 원천 읽기 | `document_parsers.py`(문서 파서), `hwp_reader.py`, `postgres_source.py`, `migrate_from_postgres.py` |
| 검증 | `verify_migration.py`, `verify_schema_isolation.py`, `verify_graph.py`, `verify_graph.cypher` |
| 애플리케이션 | `simple*/config.py`, `main.py`, `*_controller.py`, `question_analysis_service.py`, `trade_search_service.py`, `result_view.py`, `streamlit_app.py`, Neo4j 계열 `trade_graph_*`, `tracing.py`, `trade_guard_service.py`, `trade_verification_service.py`, `trade_workflow_service.py`, `trade_supervisor_service.py` |
| 평가 | `evaluation/*`, `tools/evaluate.py` |

이 목록은 DB 이름 기준이다. 이전 구조 가정이 로직(예: 값 의미, 날짜 기준)에 섞여 있을 수 있으므로 재사용 전에 실제 DB 로 확인한다.

## 신규 DB 이름 기준 (재개발 참고)

- 현행 테이블 31개와 컬럼은 `database/08_ORACLE_A2_LIVE_SCHEMA.md` 에 있다.
- 유효기간은 `VALID_START_DATE`·`VALID_END_DATE`(YYYYMMDD, 양끝 포함, 종료일 기본 `99991231`)다.
- 관세율 구분은 `RATE_KIND_CD` 하나다 (`RATE_KIND_RAW` 없음). 공통코드는 `TCA_CMN_CD_GRP`·`TCA_CMN_CD` 그룹 31개 상세 312건이며 코드 컬럼은 해당 그룹을 논리 참조한다.
- 원천 위치는 `SOURCE_ARTIFACT_ID`, `SHEET_NO`, `ROW_NO`, `RATE_COL_NO` 이고 같은 셀을 두 번 적재하지 못한다.
- 업무 ID 는 `TRADE_COMPLIANCE_ASSISTANT.FN_GET_BIZ_ID('<TABLE>')` 로 INSERT 전에 받아 넣는다. 9개 대리키 컬럼에 DEFAULT 채번이 없다. 사용법과 예제는 `local_docs/guides/DEVELOPMENT_GUIDE.md` 13.1절, 표준은 `DATABASE_DESIGN_GUIDE.md` 3.3~3.9절.

## 채번 방식 변경으로 추가된 재개발 항목 (2026-12-15)

| 파일 | 영향 | 조치 |
|---|---|---|
| `tools/data_pipeline/tca_support.py` 의 `allocate_ids()` | `SEQ_<테이블>.NEXTVAL` 을 직접 호출한다. 현행 시퀀스 이름 규칙과는 맞지만 함수 표준을 쓰지 않는다 | `FN_GET_BIZ_ID('<TABLE>')` 호출로 교체 (재사용 후보에서 수정 필요로 이동) |
| `tca_support.py` 의 `insert_rows()`, 각 `load_*.py` 의 INSERT | 9개 대리키 테이블(TCA_CLSF_DCSN, TCA_DATA_SOURCE, TCA_DOC, TCA_HS_EDITION, TCA_SOURCE_ARTIFACT, TCA_STRATEGIC_CONTROL, TCA_TARIFF_ENTRY, TCA_TERRITORY, TCA_TRADE_MEASURE)에 ID 를 생략하면 DEFAULT 가 없어 ORA-01400 | INSERT 에 ID 를 항상 포함 |
| 위 테이블을 INSERT 하는 모든 신규 SQL | 같음 | 13.1절 예제 참고 |

