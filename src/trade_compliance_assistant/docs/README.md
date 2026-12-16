# 무역 업무 지원 (Oracle) 문서

현재 물리 구조는 [Oracle 표준 적용 결과](ORACLE_DB_STANDARD_REFACTORING_RESULT.md), [ERD](database/03_ERD_PHYSICAL_DESIGN.md), [테이블 정의서](database/05_TABLE_SPECIFICATION.md)를 참조한다. 신규 환경은 저장소의 `database/oracle/trade_compliance_assistant/90_oracle_standard_current_schema_create.sql`을 사용한다. 앞 번호 SQL은 이전 모델 및 마이그레이션 이력이다.

| 문서 | 내용 |
|---|---|
| [Oracle 유효시간 컬럼 표준 전환 결과](ORACLE_VALID_TIME_STANDARD_RESULT.md) | 26개 컬럼 이름 변경, 공통코드 시작일, 검증·원복 |
| [RAW 컬럼 정리 결과](ORACLE_RAW_COLUMN_CLEANUP_RESULT.md) | `RATE_KIND_RAW` 제거 (컬럼 475→474), 검증과 생략 항목 |
| [재개발 대상 목록](REDEVELOPMENT_INVENTORY.md) | 현행 DB 와 이름이 다른 코드, 재사용 후보 |
| [Oracle 신규 환경 구축 절차](ORACLE_BUILD_PROCEDURE.md) | 현행 SQL 로 실행할 수 있는 단계와 이전 SQL 의 대체 |
| [Oracle 공통코드 등록 결과](ORACLE_COMMON_CODE_LOAD_RESULT.md) | 그룹 31·상세 312, 논리 관계 88개, 검증·원복 |
| [Oracle 공통코드 정렬 순번·유효기간 추가 결과](ORACLE_COMMON_CODE_PERIOD_RESULT.md) | 그룹·상세 구조 변경, 검증 결과, 보존 테이블 |
| [Oracle 공통코드 명명 정비 결과](ORACLE_COMMON_CODE_STANDARDIZATION_RESULT.md) | 그룹·상세 PK 승계, 코멘트 및 업무 테이블 31개 현황 |
| [Oracle 청크 PK 단순화 결과](ORACLE_DOC_CHUNK_PK_SIMPLIFICATION_RESULT.md) | 정책 키 제거, 기존 임베딩 생성 정책 및 데이터 보존 검증 |
| [Oracle 업무 일자 표준 적용 결과](ORACLE_DATE_STANDARD_REFACTORING_RESULT.md) | 업무 일자와 기간 변경 및 검증 |
| [Oracle Simple RAG 가이드](ORACLE_GUIDE.md) | **현재 구현**: 처리 흐름, 실행, 원천 자료, 적재 방법, 검증 결과, 한계 |
| [Simple 기준 모델](SIMPLE_BASELINE.md) | RAG 비교 평가의 Baseline: 기능, 검색 방식, 지원 데이터, 검증 결과, 제한 |
| [데이터 출처와 수집 방법](DATA_SOURCES.md) | 원천 7개 파일의 제공 기관·이용 조건·받은 방법·가공 |
| [발표용 대표 질문](PRESENTATION_QUESTIONS.md) | 대표 질문 11개, 기대 답변·원문 위치·관세율 |
| [최종 발표 질문 5개의 실행 검증](FINAL_QUESTIONS_RUN.md) | 답변, 검색 근거, 관세율 SQL 결과 |
| [화면 예시 19문항의 실행 검증](SCREEN_EXAMPLES_RUN.md) ([JSON](SCREEN_EXAMPLES.json)) | 질문·답변 전문, 기대 답변, 근거, 제외 사유 |
| [대표 질문의 실제 답변](PRESENTATION_ANSWERS.md) | 대표 11개의 답변 전문과 질문별 판정 |
| [평가용 질문 세트](QUESTION_SET.md) ([JSON](QUESTION_SET.json)) | 질문 40개, 예상 탐색 경로, 검증 상태 |
| [이전 실행 결과](PRESENTATION_RESULTS_BEFORE.md) | 질문·답변 개선 전 코드의 실제 답변 |
| [복합상품·세트상품 품목분류 및 관세율 판단 지원 — 개발 범위](trade_classification_development_scope.md) | 개발 방향과 업무 범위의 기준 |
| [원천 데이터 분석](database/01_SOURCE_DATA_ANALYSIS.md) | 보유 자료, 품목분류 결정 원천의 이용 조건·추출 가능성·세율 연결, 통칙·주 확보 |
| [업무 개체 및 테이블 설계](database/02_ENTITY_TABLE_DESIGN.md) | 27개 테이블 구성, 품목분류 결정·관세율 모델 |
| [논리 ERD 및 물리 구조](database/03_ERD_PHYSICAL_DESIGN.md) | 업무 테이블 31개, 문서·공통코드·코드 참조 논리 ERD, 물리 FK 0개 |
| [RAG·GraphRAG 검색 및 근거 설계](database/04_RAG_GRAPHRAG_DESIGN.md) | 원문 저장 구조, SQL·RAG·GraphRAG 처리 경로, 근거 추적 |
| [Neo4j 그래프 설계](database/09_NEO4J_GRAPH_DESIGN.md) | 노드·관계·키, Oracle 추출 SQL, 적재 Cypher, Multi-hop 예시, 검증 쿼리 (설계안, 적재 전) |
| [Oracle 논리 관계 정의서](database/06_LOGICAL_RELATIONSHIPS.md) | 물리 FK 제거 이력과 현행 논리 관계 88개(테이블 간 57 + 공통코드 참조 31), 고아 검사 및 PK 승계 |
| [물리 FK 제거 및 DB 표준 준수 결과](ORACLE_PHYSICAL_FK_REMOVAL_RESULT.md) | 운영 DB 변경 범위와 전체 업무 테이블 검증 |
| [제약조건 정의서](database/07_CONSTRAINTS.md) | 현행 PK·UNIQUE·NOT NULL과 제거된 업무용 CHECK 58개의 기존 조건식 |
| [Oracle 제약조건 단순화 결과](ORACLE_CONSTRAINT_SIMPLIFICATION_RESULT.md) | 운영 변경, 데이터 보존 및 논리 관계 검증 |
| [전체 테이블 명세](database/05_TABLE_SPECIFICATION.md) | 컬럼·타입·PK·UNIQUE·CHECK·인덱스·시퀀스 |
| [문서 판본 제거 및 유효기간 이력 마이그레이션 계획](DOCUMENT_VERSION_REMOVAL_MIGRATION_PLAN.md) | 실DB 구조 재확인, TO-BE 물리 모델, 승인 대기 SQL·백업·검증·복구 절차 |
| [문서 버전 관리 제거 사전 조사](DOCUMENT_VERSION_REMOVAL_IMPACT_ANALYSIS.md) | Oracle 실측 데이터·기간 품질·기존 소스 영향 조사 |
| [과거 기록: TC_ 모델 구현](ORACLE_TC_RECORD.md) | 2026-12-10 구현 기록. 그 DB 모델은 제거돼 지금은 실행할 수 없음 |

`database/` 의 설계는 2026-12-11 에 Oracle 에 적용했습니다 (`database/oracle/trade_compliance_assistant/10 → 11 → 09`).
설계 문서의 "설계안", "아직 실행하지 않았다"는 표현은 적용 전 시점의 것입니다. 적용 결과는 [가이드 4절](ORACLE_GUIDE.md)에 있습니다.
그래프 전용 Oracle 테이블 5개는 2026-12-11 에 삭제했습니다. 그래프(GraphRAG)는 Neo4j 적재 때 Oracle 업무 테이블에서 만들며 아직 구현하지 않았습니다.

이중 청킹 적용 결과는 [Oracle 이관 결과](ORACLE_DOC_DUAL_CHUNK_MIGRATION_RESULT.md)를 참조한다.

문서 위치 테이블의 유지 근거와 중복 제거 후보는 [Oracle 문서 위치 단순화 검토](ORACLE_DOC_LOC_SIMPLIFICATION_RESULT.md)에 기록했다.

문서 위치 카탈로그의 적용 구조와 검증은 [Oracle 경량화 결과](ORACLE_DOC_LOC_COLUMN_SIMPLIFICATION_RESULT.md)를 참조한다.

관세 영역 구성 관계의 공식 근거와 적재는 [Oracle 적용 결과](ORACLE_CUSTOMS_TERRITORY_COUNTRY_MAPPING_RESULT.md)를 참조한다.

관세 영역 관계의 기간과 이력 키 분리는 [Oracle 적용 결과](ORACLE_CUSTOMS_TERRITORY_RELATION_PERIOD_RESULT.md)를 참조한다.

## 미해결 과제 (2026-12-15)

- **신규 환경 시드 91·99·100번 (대체 SQL 작성, 미실행):** 현행 절차는 [구축 절차](ORACLE_BUILD_PROCEDURE.md) 에 정리했고 99번의 대체인 117번과 60번의 대체인 123번을 만들었다. 데이터 적재 프로그램이 현행 스키마와 맞지 않는 문제는 남아 있다.
- (원래 기록) `database/oracle/trade_compliance_assistant/` 의 91·99·100번 SQL 은 이전 테이블 이름(`TCA_CUSTOMS_TERRITORY_COUNTRY` 등)을 참조해 현행 스키마에서 실행되지 않는다(ORA-00942). 같은 폴더 README 는 신규 환경에서 99번을 쓰라고 안내하지만 지금은 맞지 않는다. 현행 이름의 시드와 안내 정정이 필요하다. 과제 Q5(이 저장소에는 없음)
- 그 밖의 유효기간 데이터 품질 과제 Q1~Q4 도 같은 문서에 있다.

- [ORACLE_ID_STANDARDIZATION_PLAN.md](ORACLE_ID_STANDARDIZATION_PLAN.md): PK·공통 채번 함수 표준화 조사, 실행 결과, DB 구조 동결 (2026-12-15)
