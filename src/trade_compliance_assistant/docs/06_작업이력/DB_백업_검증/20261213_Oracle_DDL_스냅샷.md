# 무역규제 Oracle DDL 스냅샷 20261213

Oracle 서버 조회 시각 2026-12-13 19:37:49 +09:00. 조회 계정 ACADEMY_USER. 대상 스키마 TRADE_COMPLIANCE_ASSISTANT. Oracle 버전 23.26.4.1.0. 한 읽기 전용 트랜잭션에서 카탈로그와 논리 참조를 조회했어요.

대상 문서 디렉터리의 기존 BACKUP 폴더에 날짜 접두어로 저장했어요. 기존 신규 구축용 90번 SQL과 설계 문서는 대조 자료로 사용했어요.

| 객체 | 업무 | TEMP·ARCH |
|---|---:|---:|
| 테이블 | 29 | 7 |
| 컬럼 | 432 | 105 |
| 제약조건 합계 | 335 | 98 |
| PK | 29 | 7 |
| UNIQUE | 15 | 3 |
| NOT NULL 제약조건 | 291 | 75 |
| 기타 CHECK | 0 | 13 |
| 물리 FK | 0 | 0 |
| 일반 인덱스 | 72 | 19 |
| 벡터 인덱스 | 2 | 1 |
| 자동 LOB 인덱스 카탈로그 행 | 0 | 0 |
| 테이블 COMMENT | 29 | 7 |
| 컬럼 COMMENT | 432 | 105 |
| 시퀀스 | 9 | 2 |

ALL_OBJECTS에서 보인 전체 객체 유형별 건수는 INDEX 100, INDEX PARTITION 6, SEQUENCE 11, TABLE 45, TABLE PARTITION 3이에요. Oracle 벡터 보조 테이블 9개와 자동 생성 인덱스·파티션은 재생성 SQL에서 제외했어요. 조회 가능한 트리거·뷰·패키지·스키마 시노님은 없었어요.

## 실물 일치 검증

- 업무 테이블과 보존 테이블의 컬럼명 및 순서, 제약조건 포함 여부, 인덱스 집합, COMMENT 건수를 카탈로그와 대조했어요. 업무 테이블의 명시적 물리 FK 및 업무용 CHECK는 각각 0개와 0개예요.
- 논리 관계 정의서의 56개를 실제 쿼리로 확인했어요. 고아 행 합계 0건, 참조 짝의 타입 불일치 관계 0개. 관계별 결과는 JSON에 있어요.
- ACADEMY_USER에서 보이는 객체 권한에는 사용자 객체 자체에 대한 PUBLIC INHERIT PRIVILEGES 행만 있었어요. 다른 수신자에 대한 전체 권한 목록의 완전성은 확인하지 못했어요. 이 사용자 수준 권한은 테이블·인덱스 재생성 DDL에 넣지 않았어요.

### 90번 신규 구축 DDL 대비

- 업무 테이블 29개와 컬럼 정의 432개가 일치해요. 5개 테이블의 컬럼 물리 순서가 달라요. TCA_CLSF_DCSN, TCA_DOC, TCA_HS_EDITION, TCA_SOURCE_ARTIFACT, TCA_TARIFF_ENTRY.
- 인덱스 74개에 대응하는 정의가 양쪽에 있어요. 90번에서 PK·UNIQUE로 암묵 생성되는 인덱스 5개를 이번 스냅샷에서는 명시적으로 생성해 실제 이름을 보존했어요.
- 신규 구축용 시퀀스 초기값 대신 읽기 전용 조회로 확인한 LAST_NUMBER를 기록했어요. NEXTVAL을 호출하지 않았어요.
- 실물 테이블과 일반 인덱스의 DATA 테이블스페이스, LOGGING 및 조회 가능한 CLOB 저장 속성을 복원용 SQL에 포함했어요.

### 테이블 정의서 대조

- 업무 테이블 29개와 컬럼 432개가 일치해요. 표 형식 25개에서 컬럼 타입, NULL 허용, 기본값과 COMMENT를 확인했어요. 내장 DDL 형식 4개에서 컬럼 타입, NULL 허용 및 기본값을 확인했어요. 전체 29개 PK의 컬럼과 순서가 일치해요.

## 재생성 조건과 확인 한계

- 업무 SQL에서 시퀀스를 먼저 생성하고, 테이블·일반 인덱스·제약조건·COMMENT·벡터 인덱스 순서로 실행해요. 필요할 때 별도 보존 SQL을 적용해요. 기존 스키마에는 실행하지 않았어요. 데이터, 임베딩 행 값, 원본 파일은 이 스냅샷 범위 밖이에요.
- Oracle VECTOR와 확장 문자열을 지원하는 대상 환경을 사용하고 MAX_STRING_SIZE, 한글 문자셋, DATA 테이블스페이스, 생성 권한 및 할당량을 대상 환경에서 확인해요. 데이터 복원이 필요한 경우 시퀀스 시작값을 적재한 기존 키와 대조해요.
- DBMS_METADATA.GET_DDL은 ORA-31603을 반환했어요. 이 스냅샷은 라이브 카탈로그에서 재구성했으며 물리 스토리지의 전체 옵션과 시스템 생성 제약조건 이름이 동일하다고 보증할 수 없어요. Oracle 원본 DDL 및 전체 부여 권한이 필요한 복원은 스키마 소유자 또는 권한 있는 계정으로 재추출해요.
- 세 벡터 인덱스의 대상 컬럼과 HNSW 구조는 카탈로그에서 확인했어요. V$VECTOR_INDEX의 ORA-00942와 VECSYS.VECTOR$INDEX의 ORA-41900으로 거리·목표 정확도·튜닝 값을 직접 읽지 못했어요. SQL의 COSINE·95는 마이그레이션 54번·93번의 실행 기록에 따른 복원 후보 값이에요. 대상 환경 적용 전 실제 벡터 속성과 비교해요. [Oracle 벡터 인덱스 카탈로그](https://docs.oracle.com/en/database/oracle/oracle-database/26/vecse/vecsys-vectorindex.html)
- 이 작업에서 SQL 파싱과 카탈로그 대조를 수행했어요. 재생성 DDL은 실행 검증하지 않았어요.

## 파일과 SHA-256

- 20261213_TCA_ORACLE_BUSINESS_DDL.sql — 1cc563152861b2ba77fb43104cf813851741ed92d3b8656502a3105b97a5acc6
- 20261213_TCA_ORACLE_PRESERVED_DDL.sql — b0f90069defd42d647e55554a4dbd02faa872aa6ec4a2c1413f5de98a4f501f3
- 20261213_TCA_ORACLE_CATALOG.json — 3588d704a1736eb14495708a5a97d16914ca929724a7b3cc97f03125f949f830

## 업무 및 보존 테이블 목록

| 분류 | 테이블 | 컬럼 | PK |
|---|---|---:|---|
| 업무 | TCA_CLSF_DCSN | 30 | CLSF_DCSN_ID |
| 업무 | TCA_CLSF_DCSN_EVD | 10 | CLSF_DCSN_ID, EVD_NO |
| 업무 | TCA_CLSF_DCSN_ITEM | 21 | CLSF_DCSN_ID, ITEM_NO |
| 업무 | TCA_COUNTRY | 10 | COUNTRY_CD |
| 업무 | TCA_CUSTOMS_TERRITORY | 10 | CUSTOMS_TERRITORY_ID |
| 업무 | TCA_DATA_SOURCE | 9 | DATA_SOURCE_ID |
| 업무 | TCA_DOC | 21 | DOC_ID |
| 업무 | TCA_DOC_ARTIFACT | 7 | DOC_ID, SOURCE_ARTIFACT_ID |
| 업무 | TCA_DOC_CHUNK | 16 | DOC_ID, PAGE_NO, CHUNK_NO |
| 업무 | TCA_DOC_LOC | 16 | DOC_ID, LOC_NO |
| 업무 | TCA_DOC_PAGE | 14 | DOC_ID, PAGE_NO |
| 업무 | TCA_DOC_SEM_CHUNK | 17 | DOC_ID, SEM_CHUNK_NO |
| 업무 | TCA_HS_CD | 11 | HS_EDITION_ID, HS_CD |
| 업무 | TCA_HS_CD_EVD | 15 | HS_EDITION_ID, HS_CD, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| 업무 | TCA_HS_EDITION | 12 | HS_EDITION_ID |
| 업무 | TCA_REL_CUSTOMS_TERRITORY_COUNTRY | 12 | CUSTOMS_TERRITORY_ID, COUNTRY_CD, REL_SEQ |
| 업무 | TCA_REL_DOC_SEM_CHUNK_PAGE | 7 | DOC_ID, SEM_CHUNK_NO, PAGE_NO |
| 업무 | TCA_SOURCE_ARTIFACT | 25 | SOURCE_ARTIFACT_ID |
| 업무 | TCA_SOURCE_TERMS | 19 | DATA_SOURCE_ID, TERMS_NO |
| 업무 | TCA_STANDARD_ITEM_NM | 10 | HS_EDITION_ID, HS_CD, ITEM_NM_NO |
| 업무 | TCA_STANDARD_ITEM_SPEC | 19 | HS_EDITION_ID, HS_CD, ITEM_NM_NO, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| 업무 | TCA_STRATEGIC_CONTROL | 7 | STRATEGIC_CONTROL_ID |
| 업무 | TCA_STRATEGIC_LINK | 7 | HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID |
| 업무 | TCA_STRATEGIC_LINK_EVD | 14 | HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| 업무 | TCA_TARIFF_COMPONENT | 15 | TARIFF_ENTRY_ID, COMPONENT_NO |
| 업무 | TCA_TARIFF_ENTRY | 36 | TARIFF_ENTRY_ID |
| 업무 | TCA_TRADE_MEASURE | 15 | TRADE_MEASURE_ID |
| 업무 | TCA_TRADE_MEASURE_EVD | 19 | TRADE_MEASURE_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| 업무 | TCA_TRADE_MEASURE_TARGET | 8 | TRADE_MEASURE_ID, TARGET_NO |
| 보존 | ARCH_TCA_DOC_CHUNK_DUAL | 17 | DOC_ID, CHUNK_NO |
| 보존 | TEMP_TCA_CLASSIFICATION_DECISION_EVIDENCE | 11 | CLASSIFICATION_DECISION_ID, EVIDENCE_NO |
| 보존 | TEMP_TCA_DOCUMENT | 9 | DOCUMENT_ID |
| 보존 | TEMP_TCA_DOCUMENT_CHUNK | 19 | DOCUMENT_ID, VERSION_NO, CHUNK_POLICY_KEY, CHUNK_NO |
| 보존 | TEMP_TCA_DOCUMENT_LOCATION | 20 | DOCUMENT_ID, VERSION_NO, LOCATION_NO |
| 보존 | TEMP_TCA_DOCUMENT_VERSION | 21 | DOCUMENT_ID, VERSION_NO |
| 보존 | TEMP_TCA_DOC_VERSION_ARTIFACT | 8 | DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID |
