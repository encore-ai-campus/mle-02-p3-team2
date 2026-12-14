# 무역규제 Oracle 문서 판본 테이블 통합 및 유효기간 이력 마이그레이션 계획

> **상태:** 물리 설계 및 실행용 SQL 초안 · Oracle 변경 미실행  
> **작성 기준일:** 2026-12-12  
> **대상:** Oracle 23ai, TRADE_COMPLIANCE_ASSISTANT  
> **기준 조사:** [문서 버전 관리 제거 사전 조사 및 영향도 분석](DOCUMENT_VERSION_REMOVAL_IMPACT_ANALYSIS.md)

## 1. 목적과 범위

문서 판본 번호를 업무 식별자로 쓰는 구조를 없애고, 문서 행의 유효기간으로 현재·과거·시행 예정 정보를 구분하는 물리 모델과 마이그레이션 SQL을 제안한다. 이 문서는 검토용이며 SQL은 실행하지 않았다. 실제 DDL/DML은 별도 사용자 승인 후에만 실행할 수 있다.

최신 작업 기준에 따라 기존 애플리케이션의 호환성은 고려하지 않으며 Python, Java, SQL Mapper, Notebook, 테스트 코드는 수정하지 않았다. 프로그램이 마이그레이션 후 실행되지 않을 수 있고, 전면 재개발 때 새 DB 구조를 적용한다. 이전 조사에서 영향 소스 9개와 통합 검증 파일 1개가 확인되었지만 이번 산출물 범위는 DB 설계·SQL이다.

## 2. 실DB 재확인 및 제한

읽기 전용으로 ACADEMY_USER에 접속해 다시 확인했다.

| 항목 | 재확인 결과 |
|---|---|
| DB / 컨테이너 | fceqe06e / GF29771DC392AA5_NYANGVECTOR |
| Oracle 버전 | 23.26.4.1.0 |
| 기존 활성 테이블 / 컬럼 | 27 / 410 |
| 핵심 데이터 | 문서 2, 판본 2, 위치 2,469, 청크 887, 1,536차원 임베딩 887 |
| 판본 매핑 | 문서당 판본 1개, 복수 판본 문서 0개. 기존 DOCUMENT_ID를 그대로 유지 가능 |
| SOURCE_DOC_REF 대 SOURCE_REVISION_REF | 불일치 0건. 기존 SOURCE_DOC_REF를 SOURCE_REVISION_REF로 이름만 바꿔 중복 컬럼을 정리 가능 |
| 본문 파일 연결 | BODY 역할 2건. 위치의 SOURCE_ARTIFACT_ID와 원문 파일 연결은 보존 |
| 문서 유효기간 | 두 문서 모두 EFFECTIVE_FROM / EFFECTIVE_TO_EXCL NULL. 시행일 미확인 |
| 벡터 인덱스 | 0개. 기존 벡터 저장과 SQL VECTOR_DISTANCE 검색에는 영향 없음 |
| 물리 FK | 기존 0개. 전환 후에도 물리 FK를 만들지 않음 |

2026-12-12 기준 문서 기간 상태는 UNKNOWN 2건, CURRENT 0건, PAST 0건, FUTURE 0건이다. 날짜를 확인할 원천 자료가 확보되기 전까지 이 상태를 유지한다.

사전 점검상 CREATE ANY TABLE, ALTER ANY TABLE, CREATE ANY INDEX, INSERT ANY TABLE, UPDATE ANY TABLE 등은 확인됐다. CREATE ANY VIEW와 DELETE ANY TABLE은 확인되지 않았으며 본 전환은 이를 요구하지 않는다. DROP ANY TABLE, DROP ANY INDEX, COMMENT ANY TABLE 권한은 현재 점검 출력에서 확인되지 않았다. DDL 적용 전에 실행 계정의 해당 전역 또는 동등한 대상 객체 권한을 DBA가 별도 확인해야 한다.

DBMS_METADATA.GET_DDL은 ORA-31603, ALL_RECYCLEBIN은 ORA-00942로 사용할 수 없었다. ALL_* 데이터 사전에서 현재 컬럼, 기본값, NULL, 코멘트, 제약조건, 인덱스는 확인했지만 저장 영역·LOB 저장 옵션을 포함한 CREATE DDL 원문과 휴지통 상태는 미확인이다. 완전한 물리 DDL 백업이 필요하면 DBA가 읽기 전용으로 DDL/Data Pump 메타데이터를 제공해야 한다. 필요한 항목은 17절에 적었다.

기준 조사 보고서에서는 전체 스키마의 트리거·뷰·머티리얼라이즈드 뷰·프로시저·함수·패키지가 모두 0개로 확인됐다. 새 26번 사전 점검 SQL에는 변경 대상 테이블을 참조하는 ALL_DEPENDENCIES 확인도 추가했다. 이 종속 객체 조회 결과는 이번 재확인에서 별도로 실행하지 않았으므로 실제 DDL 직전에 확인해야 한다.

## 3. 기존 제안 SQL과 이번 기준의 충돌

기존 2026-12-11 설계 문서의 22~25 SQL은 이번 승인 방향과 다르므로 실행 대상이 아니다. 해당 SQL은 문서뿐 아니라 다른 기간 테이블의 EFFECTIVE_TO_EXCL을 EFFECTIVE_TO 포함형으로 바꾸고, 일부 테이블의 기간 컬럼을 제거하며, 위치의 파일 연결 컬럼을 삭제하고, 문서 파일 연결을 TCA_DOCUMENT에 직접 합친다.

이번 모델은 EFFECTIVE_TO_EXCL 반개구간을 유지한다. TCA_TARIFF_ENTRY, TCA_HS_EDITION, TCA_CLASSIFICATION_DECISION 등 다른 테이블의 기간 값은 수정하지 않는다. TCA_DOCUMENT_LOCATION의 기간 및 SOURCE_ARTIFACT_ID도 그대로 둔다. TCA_DOC_VERSION_ARTIFACT는 사용자 지시대로 TCA_DOCUMENT_ARTIFACT로 이름을 바꾸고 별도 다중 파일 관계로 유지한다. 07~09 신규 구축 DDL도 REVISION_KEY, 직접 파일 컬럼, 종료일 포함 방식을 포함해 이번 확정 모델에 그대로 사용할 수 없다.

## 4. TO-BE 구조 및 테이블 수

문서 행은 한 문서 내용과 그 내용에 대해 확인된 유효기간 하나를 뜻한다. 동일 출처 내 같은 문서 이력 그룹은 (DATA_SOURCE_ID, DOCUMENT_KEY)로 찾고, 각 기간 행은 고유한 DOCUMENT_ID를 가진다.

현재 27개 업무 테이블 중 TCA_DOCUMENT_VERSION을 제거하고 TCA_DOC_VERSION_ARTIFACT를 이름 변경하므로 최종 업무 테이블은 **26개**다. 백업·매핑·검증 스냅샷 테이블은 별도 보존용이며 이 26개 업무 테이블 수에 포함하지 않는다.

### AS-IS ERD

다음 선은 실제 FK가 아니라 현재 키 컬럼을 바탕으로 한 논리 관계다.

~~~mermaid
erDiagram
    TCA_DATA_SOURCE ||--o{ TCA_DOCUMENT : "DATA_SOURCE_ID"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_VERSION : "DOCUMENT_ID"
    TCA_DOCUMENT_VERSION ||--o{ TCA_DOCUMENT_LOCATION : "DOCUMENT_ID, VERSION_NO"
    TCA_DOCUMENT_VERSION ||--o{ TCA_DOCUMENT_CHUNK : "DOCUMENT_ID, VERSION_NO"
    TCA_DOCUMENT_VERSION ||--o{ TCA_DOC_VERSION_ARTIFACT : "DOCUMENT_ID, VERSION_NO"
    TCA_DOCUMENT_VERSION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "DOCUMENT_ID, VERSION_NO"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOC_VERSION_ARTIFACT : "SOURCE_ARTIFACT_ID"
    TCA_DOC_VERSION_ARTIFACT ||--o{ TCA_DOCUMENT_LOCATION : "DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_CHUNK : "FIRST/LAST_LOCATION_NO"
    TCA_CLASSIFICATION_DECISION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "CLASSIFICATION_DECISION_ID"
    TCA_DOCUMENT {
        varchar DOCUMENT_ID PK
        varchar DATA_SOURCE_ID
        varchar DOCUMENT_KEY
        varchar DOCUMENT_KIND
        varchar SOURCE_DOC_REF
    }
    TCA_DOCUMENT_VERSION {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        varchar VERSION_KEY
        number PRIOR_VERSION_NO
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
        clob EXTRACTED_BODY
        varchar BODY_HASH
        varchar EXTRACTION_VERSION
    }
    TCA_DOCUMENT_LOCATION {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        number LOCATION_NO PK
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
        varchar SOURCE_ARTIFACT_ID
    }
    TCA_DOCUMENT_CHUNK {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        varchar CHUNK_POLICY_KEY PK
        number CHUNK_NO PK
        vector EMBEDDING
    }
    TCA_DOC_VERSION_ARTIFACT {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        varchar SOURCE_ARTIFACT_ID PK
    }
    TCA_CLASSIFICATION_DECISION_EVIDENCE {
        varchar CLASSIFICATION_DECISION_ID PK
        number EVIDENCE_NO PK
        varchar DOCUMENT_ID
        number VERSION_NO
        number LOCATION_NO
    }
~~~

### TO-BE ERD

~~~mermaid
erDiagram
    TCA_DATA_SOURCE ||--o{ TCA_DOCUMENT : "DATA_SOURCE_ID 논리 참조"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_LOCATION : "DOCUMENT_ID"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_CHUNK : "DOCUMENT_ID"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_ARTIFACT : "DOCUMENT_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOCUMENT_ARTIFACT : "SOURCE_ARTIFACT_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOCUMENT_LOCATION : "SOURCE_ARTIFACT_ID"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_LOCATION : "DOCUMENT_ID, PARENT_LOCATION_NO"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_CHUNK : "DOCUMENT_ID, FIRST/LAST_LOCATION_NO"
    TCA_CLASSIFICATION_DECISION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "CLASSIFICATION_DECISION_ID"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "DOCUMENT_ID, LOCATION_NO"

    TCA_DOCUMENT {
        varchar DOCUMENT_ID PK
        varchar DOCUMENT_KEY
        varchar DATA_SOURCE_ID
        varchar DOCUMENT_KIND
        varchar SOURCE_REVISION_REF
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
        clob EXTRACTED_BODY
        varchar BODY_HASH
        varchar EXTRACTION_VERSION
    }
    TCA_DOCUMENT_LOCATION {
        varchar DOCUMENT_ID PK
        number LOCATION_NO PK
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
        number PARENT_LOCATION_NO
        varchar SOURCE_ARTIFACT_ID
    }
    TCA_DOCUMENT_CHUNK {
        varchar DOCUMENT_ID PK
        varchar CHUNK_POLICY_KEY PK
        number CHUNK_NO PK
        vector EMBEDDING
        number FIRST_LOCATION_NO
        number LAST_LOCATION_NO
    }
    TCA_DOCUMENT_ARTIFACT {
        varchar DOCUMENT_ID PK
        varchar SOURCE_ARTIFACT_ID PK
        varchar ARTIFACT_ROLE
    }
    TCA_CLASSIFICATION_DECISION_EVIDENCE {
        varchar CLASSIFICATION_DECISION_ID PK
        number EVIDENCE_NO PK
        varchar DOCUMENT_ID
        number LOCATION_NO
    }
~~~

ERD 선은 논리 참조다. 실제 모델에는 물리 FK가 없다. 기존 변경 대상 외 21개 테이블은 구조와 행을 그대로 유지한다: TCA_CLASSIFICATION_DECISION, TCA_CLASSIFICATION_DECISION_ITEM, TCA_COUNTRY, TCA_CUSTOMS_TERRITORY, TCA_CUSTOMS_TERRITORY_COUNTRY, TCA_DATA_SOURCE, TCA_HS_CODE, TCA_HS_CODE_EVIDENCE, TCA_HS_EDITION, TCA_SOURCE_ARTIFACT, TCA_SOURCE_TERMS, TCA_STANDARD_ITEM_NAME, TCA_STANDARD_ITEM_SPEC, TCA_STRATEGIC_CONTROL, TCA_STRATEGIC_LINK, TCA_STRATEGIC_LINK_EVIDENCE, TCA_TARIFF_COMPONENT, TCA_TARIFF_ENTRY, TCA_TRADE_MEASURE, TCA_TRADE_MEASURE_EVIDENCE, TCA_TRADE_MEASURE_TARGET. 해당 정의는 [현재 전체 테이블 명세](database/05_TABLE_SPECIFICATION.md)와 조사 보고서 부록을 기준으로 한다.

## 5. TO-BE 테이블 정의

타입·길이는 실제 Oracle 데이터 사전에서 확인한 컬럼 정의 또는 기존 VERSION 컬럼 정의를 승계한다. 새 업무 테이블을 만드는 것이 아니라 기존 컬럼을 통합·정리한다.

### 5.1 TCA_DOCUMENT — 문서 내용 및 기간 행

PK: DOCUMENT_ID. DOCUMENT_ID는 기존 2개 값을 유지하며 기존 SEQ_TCA_DOCUMENT도 그대로 둔다. DOCUMENT_KEY는 출처 내 이력 그룹 키라 중복을 허용한다. (DATA_SOURCE_ID, DOCUMENT_KEY)에 UK를 두지 않고 이력 조회용 일반 인덱스를 둔다.

| 컬럼 | 타입 | NULL | 기본값 / 출처 | 설명 |
|---|---|:---:|---|---|
| DOCUMENT_ID | VARCHAR2(20 CHAR) | N | 기존 SEQ_TCA_DOCUMENT 식 | 개별 기간 행 식별자 |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N | 기존 | 출처 식별자 |
| DOCUMENT_KEY | VARCHAR2(64 CHAR) | N | 기존 | 출처 내 문서 이력 그룹 키 |
| DOCUMENT_KIND | VARCHAR2(40 CHAR) | N | 기존 | 문서 유형 |
| SOURCE_REVISION_REF | VARCHAR2(500 CHAR) | Y | 기존 SOURCE_DOC_REF에서 이름 변경; 기존 판본 SOURCE_REVISION_REF와 값 일치 | 공식 고시·개정 표기 |
| TITLE | VARCHAR2(500 CHAR) | N | VERSION에서 이관 | 문서 제목 |
| ISSUER_NAME | VARCHAR2(160 CHAR) | Y | VERSION에서 이관 | 발행 기관명 |
| CANONICAL_URL | VARCHAR2(1000 CHAR) | Y | VERSION에서 이관 | 공식 원문 확인 주소 |
| PROMULGATED_ON | DATE | Y | VERSION에서 이관 | 공포 또는 발령일; 시행일 대체값으로 사용하지 않음 |
| EVENT_ON | DATE | Y | VERSION에서 이관 | 해석 또는 선고 일자 |
| EFFECTIVE_FROM | DATE | Y | VERSION에서 원값 이관 | 시행 시작일 포함 |
| EFFECTIVE_TO_EXCL | DATE | Y | VERSION에서 원값 이관 | 종료 경계일 미포함; NULL은 미확정 |
| SOURCE_UPDATED_AT | TIMESTAMP(6) WITH TIME ZONE | Y | VERSION에서 이관 | 원천 갱신 일시 |
| EXTRACTED_BODY | CLOB | Y | VERSION에서 이관 | 추출 전체 본문 |
| BODY_HASH | VARCHAR2(64 CHAR) | Y | VERSION에서 이관 | 본문 해시 |
| EXTRACTION_VERSION | VARCHAR2(120 CHAR) | Y | VERSION에서 이관 | 추출 프로그램·정책 버전 |
| PROCESS_STATE | VARCHAR2(20 CHAR) | N | VERSION에서 이관 | 처리 상태 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | 기존 SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N | 기존 | 등록 주체 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | 기존 SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N | 기존 | 수정 주체 |

기존 SOURCE_DOC_REF와 판본 SOURCE_REVISION_REF의 실측 값은 2행 모두 일치한다. SOURCE_DOC_REF를 SOURCE_REVISION_REF로 이름 바꾸고 공식 표기를 유지한다. VERSION_KEY의 값은 해당 컬럼으로 옮기지 않는다. 현재 값은 해시가 아닌 출처 표기처럼 보이는 값이며, 문서 키로 사용하지 않는다.

### 5.2 하위 테이블

| 테이블 | TO-BE 전체 컬럼 구성 | PK 및 유지 규칙 |
|---|---|---|
| TCA_DOCUMENT_LOCATION | DOCUMENT_ID VARCHAR2(20 CHAR) N; LOCATION_NO NUMBER(10) N; LOCATION_KIND VARCHAR2(20 CHAR) N; SOURCE_LOCATOR VARCHAR2(1000 CHAR) N; FILE_PAGE_NO NUMBER(10); PRINTED_PAGE_LABEL VARCHAR2(40 CHAR); OCR_USED NUMBER(1); START_OFFSET NUMBER(19) N; END_OFFSET NUMBER(19) N; LOCATION_BODY CLOB N; LOCATION_BODY_HASH VARCHAR2(64 CHAR) N; EFFECTIVE_FROM DATE; EFFECTIVE_TO_EXCL DATE; SOURCE_ARTIFACT_ID VARCHAR2(20 CHAR) N; PARENT_LOCATION_NO NUMBER(10); CREATE_DATE TIMESTAMP(6) WITH TIME ZONE N; CREATE_USER_ID VARCHAR2(50 CHAR) N; UPDATE_DATE TIMESTAMP(6) WITH TIME ZONE N; UPDATE_USER_ID VARCHAR2(50 CHAR) N | PK (DOCUMENT_ID, LOCATION_NO). 기간, 본문, 해시, 파일 ID, 페이지·조문 번호, 부모, 오프셋 전부 보존 |
| TCA_DOCUMENT_CHUNK | DOCUMENT_ID VARCHAR2(20 CHAR) N; CHUNK_POLICY_KEY VARCHAR2(80 CHAR) N; CHUNK_NO NUMBER(10) N; START_OFFSET NUMBER(19) N; END_OFFSET NUMBER(19) N; CHUNK_BODY CLOB N; CHUNK_BODY_HASH VARCHAR2(64 CHAR) N; TOKEN_COUNT NUMBER(10); EMBEDDING VECTOR(1536, FLOAT32); SEARCH_TEXT_HASH VARCHAR2(64 CHAR); EMBEDDING_CREATED_AT TIMESTAMP(6) WITH TIME ZONE; EMBEDDING_UPDATED_AT TIMESTAMP(6) WITH TIME ZONE; FIRST_LOCATION_NO NUMBER(10) N; LAST_LOCATION_NO NUMBER(10) N; CREATE_DATE TIMESTAMP(6) WITH TIME ZONE N; CREATE_USER_ID VARCHAR2(50 CHAR) N; UPDATE_DATE TIMESTAMP(6) WITH TIME ZONE N; UPDATE_USER_ID VARCHAR2(50 CHAR) N | PK (DOCUMENT_ID, CHUNK_POLICY_KEY, CHUNK_NO). 기존 벡터와 해시·정책 키·위치 범위를 수정하지 않음 |
| TCA_DOCUMENT_ARTIFACT | DOCUMENT_ID VARCHAR2(20 CHAR) N; SOURCE_ARTIFACT_ID VARCHAR2(20 CHAR) N; ARTIFACT_ROLE VARCHAR2(30 CHAR) N; CREATE_DATE TIMESTAMP(6) WITH TIME ZONE N; CREATE_USER_ID VARCHAR2(50 CHAR) N; UPDATE_DATE TIMESTAMP(6) WITH TIME ZONE N; UPDATE_USER_ID VARCHAR2(50 CHAR) N | PK (DOCUMENT_ID, SOURCE_ARTIFACT_ID). 기존 링크 행을 테이블 이름 변경으로 보존 |
| TCA_CLASSIFICATION_DECISION_EVIDENCE | CLASSIFICATION_DECISION_ID VARCHAR2(20 CHAR) N; EVIDENCE_NO NUMBER(5) N; ITEM_NO NUMBER(5); DOCUMENT_ID VARCHAR2(20 CHAR) N; LOCATION_NO NUMBER(10) N; EVIDENCE_ROLE VARCHAR2(40 CHAR) N; CREATE_DATE TIMESTAMP(6) WITH TIME ZONE N; CREATE_USER_ID VARCHAR2(50 CHAR) N; UPDATE_DATE TIMESTAMP(6) WITH TIME ZONE N; UPDATE_USER_ID VARCHAR2(50 CHAR) N | PK (CLASSIFICATION_DECISION_ID, EVIDENCE_NO). VERSION_NO만 제거하고 문서·위치 식별을 유지 |

TCA_DOCUMENT_CHUNK의 실제 임베딩 정의는 VECTOR 1,536차원이다. 대상 키에 매핑된 기존 임베딩을 그대로 둔다. 현재 Oracle 데이터 사전은 세부 요소형을 주지 않았지만 기존 설계 DDL과 887행 실측은 FLOAT32, 1,536차원이다. 위치의 기존 CHECK 제약과 EFFECTIVE_FROM/EFFECTIVE_TO_EXCL은 그대로 보존한다.

## 6. 컬럼 매핑

| AS-IS | TO-BE | 처리 |
|---|---|---|
| TCA_DOCUMENT.DOCUMENT_ID | 동일 | 두 값을 그대로 유지. 현 데이터의 판본 DOCUMENT_ID도 문서 ID와 1:1 일치 |
| TCA_DOCUMENT.DOCUMENT_KEY | 동일 | (DATA_SOURCE_ID, DOCUMENT_KEY) UK 제거; 같은 계열의 여러 기간 행 허용 |
| TCA_DOCUMENT.SOURCE_DOC_REF | TCA_DOCUMENT.SOURCE_REVISION_REF | 값 확인 후 컬럼 이름 변경. 중복 표기 제거 |
| VERSION.TITLE, ISSUER_NAME, CANONICAL_URL, PROMULGATED_ON, EVENT_ON, EFFECTIVE_FROM, EFFECTIVE_TO_EXCL, SOURCE_UPDATED_AT, EXTRACTED_BODY, BODY_HASH, EXTRACTION_VERSION, PROCESS_STATE | 같은 이름의 TCA_DOCUMENT 컬럼 | 기존 판본 행에서 DOCUMENT_ID로 복사 |
| VERSION.SOURCE_REVISION_REF | TCA_DOCUMENT.SOURCE_REVISION_REF | 기존 중복 값 일치가 깨지면 이관 중단 |
| VERSION.VERSION_NO, VERSION.VERSION_KEY, VERSION.PRIOR_VERSION_NO | 없음 | 내부 문서 판본 관리 값 제거. 공식 출처 표기와 처리 버전은 별도 유지 |
| LOCATION.VERSION_NO | 없음 | PK에서 제거. 다른 컬럼·행값은 유지 |
| CHUNK.VERSION_NO | 없음 | PK에서 제거. 청크 정책 키와 벡터를 유지 |
| DOC_VERSION_ARTIFACT 테이블 및 VERSION_NO | TCA_DOCUMENT_ARTIFACT, VERSION_NO 없음 | 테이블 rename, PK 변경. 파일 연결과 역할은 유지 |
| CLASSIFICATION_DECISION_EVIDENCE.VERSION_NO | 없음 | UK·검색 인덱스에서 제거. DOCUMENT_ID + LOCATION_NO 유지 |

문서가 각 1판본이므로 ID 매핑은 기존 DOCUMENT_ID → 같은 DOCUMENT_ID의 항등 매핑이다. LOCATION, CHUNK, ARTIFACT, 근거 행의 DOCUMENT_ID에는 실제 UPDATE가 필요하지 않다. VERSION_NO는 각 자식의 PK/UK/인덱스에서만 제거한다.

## 7. PK·FK·UK·CHECK 변경 목록

| 테이블 | AS-IS | TO-BE |
|---|---|---|
| TCA_DOCUMENT | PK(DOCUMENT_ID); UK(DATA_SOURCE_ID, DOCUMENT_KEY) | PK 유지; 해당 UK 제거하고 일반 이력 인덱스로 교체 |
| TCA_DOCUMENT_VERSION | PK(DOCUMENT_ID, VERSION_NO); UK(DOCUMENT_ID, VERSION_KEY); CK 기간·처리상태·버전순서 | 테이블 제거. 기간·처리상태 CHECK를 TCA_DOCUMENT에 이동; VERSION_NO 순서 CHECK 제거 |
| TCA_DOCUMENT_LOCATION | PK(DOCUMENT_ID, VERSION_NO, LOCATION_NO); 페이지·오프셋·위치기간 CHECK | PK(DOCUMENT_ID, LOCATION_NO); 기존 유효 CHECK와 기간 CHECK 유지 |
| TCA_DOCUMENT_CHUNK | PK(DOCUMENT_ID, VERSION_NO, CHUNK_POLICY_KEY, CHUNK_NO); 청크 번호·오프셋·임베딩 메타 CHECK | PK(DOCUMENT_ID, CHUNK_POLICY_KEY, CHUNK_NO); 기존 CHECK 유지 |
| TCA_DOC_VERSION_ARTIFACT | PK(DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID) | TCA_DOCUMENT_ARTIFACT PK(DOCUMENT_ID, SOURCE_ARTIFACT_ID) |
| TCA_CLASSIFICATION_DECISION_EVIDENCE | PK(CLASSIFICATION_DECISION_ID, EVIDENCE_NO); UK(...DOCUMENT_ID, VERSION_NO, LOCATION_NO, EVIDENCE_ROLE, ITEM_NO) | PK 유지; UK에서 VERSION_NO 제거 |

물리 FK는 AS-IS 0개, TO-BE 0개다. 문서·위치·파일 관계는 데이터 검증 SQL과 적재 트랜잭션으로 관리한다.

TCA_DOCUMENT에는 다음 CHECK를 추가하고 LOCATION에는 날짜 단위 검사 CHECK를 추가한다.

- CK_TCA_DOCUMENT_PERIOD: EFFECTIVE_TO_EXCL이 있고 EFFECTIVE_FROM도 있으면 종료 경계일이 시작일보다 늦어야 한다.
- CK_TCA_DOCUMENT_PERIOD_DAY 및 CK_TCA_DOCUMENT_LOCATION_PERIOD_DAY: Oracle DATE의 시각 부분이 TRUNC 결과와 같아야 한다. 사전 점검에서 시각이 00:00:00이 아닌 기존 값이 나오면 값을 자동 변환하지 않고 적용을 중단한다.
- CK_TCA_DOCUMENT_STATE: PROCESS_STATE는 PENDING, EXTRACTED, VERIFIED, EXCLUDED 중 하나이며 EXTRACTED/VERIFIED면 본문·본문 해시·EXTRACTION_VERSION이 있어야 한다.

DOCUMENT_KEY 이력 구간의 행 간 겹침은 Oracle UNIQUE/CHECK만으로 표현할 수 없다. 같은 출처의 같은 문서 행을 쓰기 전 TCA_DATA_SOURCE 행을 SELECT FOR UPDATE로 잠그고 해당 (DATA_SOURCE_ID, DOCUMENT_KEY)의 기간 겹침을 검사한 뒤 저장·커밋하는 직렬 쓰기 계약을 권고한다. 문서 키 그룹이 없는 첫 INSERT도 출처 행 잠금으로 직렬화된다. 모든 작성 경로가 이 계약을 따라야 하며 이를 지키지 않는 동시 작성자는 중복 기간을 만들 수 있다. 현재 구간이 없는 문서나 EFFECTIVE_FROM NULL인 문서는 겹침 확정 대상이 아니라 별도 미확인으로 남긴다.

향후 쓰기 트랜잭션의 검사 순서는 다음과 같다. 먼저 출처 행을 잠근 뒤, 결과가 0행일 때만 문서 기간을 추가·수정하고 커밋한다. 이 문장은 검토용 예시이며 이번 작업에서는 실행하지 않았다.

~~~sql
SELECT DATA_SOURCE_ID
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE
WHERE DATA_SOURCE_ID = :DATA_SOURCE_ID
FOR UPDATE;

SELECT A.DOCUMENT_ID, B.DOCUMENT_ID
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT A
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT B
  ON B.DATA_SOURCE_ID = A.DATA_SOURCE_ID
 AND B.DOCUMENT_KEY = A.DOCUMENT_KEY
 AND B.DOCUMENT_ID <> A.DOCUMENT_ID
WHERE A.DATA_SOURCE_ID = :DATA_SOURCE_ID
  AND A.DOCUMENT_KEY = :DOCUMENT_KEY
  AND A.EFFECTIVE_FROM IS NOT NULL
  AND B.EFFECTIVE_FROM IS NOT NULL
  AND (B.EFFECTIVE_TO_EXCL IS NULL OR A.EFFECTIVE_FROM < B.EFFECTIVE_TO_EXCL)
  AND (A.EFFECTIVE_TO_EXCL IS NULL OR B.EFFECTIVE_FROM < A.EFFECTIVE_TO_EXCL);
~~~

## 8. 인덱스 및 벡터 검색 구조

| AS-IS 인덱스 | 처리 |
|---|---|
| TCA_DOCUMENT의 UK 인덱스 (DATA_SOURCE_ID, DOCUMENT_KEY) | UK를 제거하고 IDX_TCA_DOCUMENT_DATA_SOURCE_ID_DOCUMENT_KEY_EFFECTIVE_FROM (DATA_SOURCE_ID, DOCUMENT_KEY, EFFECTIVE_FROM, EFFECTIVE_TO_EXCL)로 교체 |
| TCA_DOCUMENT_VERSION의 PK·UK·PRIOR_VERSION_NO 3개 | 판본 테이블 제거와 함께 제거 |
| LOCATION의 PK 및 부모·파일 인덱스 3개 | VERSION_NO 없는 PK(DOCUMENT_ID, LOCATION_NO), (DOCUMENT_ID, PARENT_LOCATION_NO), (DOCUMENT_ID, SOURCE_ARTIFACT_ID)로 재작성 |
| CHUNK의 PK 및 FIRST/LAST 위치 인덱스 3개 | VERSION_NO 없는 PK와 (DOCUMENT_ID, FIRST_LOCATION_NO), (DOCUMENT_ID, LAST_LOCATION_NO)로 재작성 |
| DOC_VERSION_ARTIFACT의 PK·SOURCE_ARTIFACT 역방향 인덱스 2개 | 테이블 rename 후 새 PK 및 (SOURCE_ARTIFACT_ID, DOCUMENT_ID) 인덱스 |
| 분류 근거의 UK·위치 인덱스 2개 | VERSION_NO를 뺀 UK 및 (DOCUMENT_ID, LOCATION_NO) 인덱스로 재작성 |

기존 일반 인덱스 68개 중 판본 테이블의 3개가 제거되고 나머지는 동일 개수로 재작성 또는 교체하므로 백업 테이블 제외 예상 일반 인덱스 수는 65개다. VECTOR 인덱스는 AS-IS 0개, TO-BE도 0개다. 현재 887행 규모에 벡터 검색 SQL은 가능하며 인덱스 추가는 하지 않는다. 데이터 증가 후 실행 계획·성능을 확인한 별도 설계 단계에서 검토한다.

## 9. 유효기간과 날짜 의미

기간은 시각이 없는 날짜 경계 기준의 시작 포함·종료 미포함이다. 현재 기준일 T에 대해 시작이 NULL이면 기간 미확인, 시작이 T보다 크면 시행 예정, 시작이 T 이하이고 종료 경계가 T 이하이면 과거, 시작이 T 이하이고 종료 경계가 NULL 또는 T보다 크면 현재 유효다. 종료 경계 NULL은 아직 종료 경계를 모르는 개방 구간으로 계산하되, 보고·검색 결과에는 미확정 종료임을 표시할 수 있다. 별도의 현재 여부 컬럼은 없다. 문서 및 위치 CHECK가 값의 시간 부분이 00:00:00인지 확인한다.

실제 두 문서의 시작·종료 날짜는 모두 NULL이다. 공포일·수집일·등록일을 시행일로 대체하지 않고, 이번 SQL도 기간 값을 채우지 않는다. TCA_DOCUMENT_LOCATION 기간은 유지한다. 위치의 두 기간 값이 모두 NULL이면 상위 문서 기간을 상속하는 검색 규칙을 사용한다. 조문별 별도 기간이 입력되면 그 조문 조건도 동시에 적용한다. 문서 시작일이 미확인인 경우 위치 날짜만으로 문서가 현재 유효하다고 단정하지 않는다.

다른 테이블의 기존 EFFECTIVE_TO_EXCL 값은 모두 그대로 둔다. 기존 inclusive EFFECTIVE_TO로 변환하거나 경계일에서 하루를 더하거나 빼는 작업은 이 계획에 없다.

같은 DOCUMENT_KEY의 확정 기간은 서로 겹치지 않아야 한다. 경계가 같은 연속 구간은 종료 미포함 규칙으로 중복이 아니다. 31번 SQL은 기간 중첩을 오류로 검출하고 기간 사이 공백을 별도 조회한다. 공백은 법령 개정 공백일 수 있으므로 오류로 자동 보정하지 않고 검토 대상으로 보고한다. 시작일 NULL 행은 임의 시작일을 넣지 않으며 overlap 검사에서 확정 구간과 분리한다.

## 10. 동일 시행일 본문 정정과 기술 처리 이력

- 같은 공식 파일을 다시 수집했고 본문 해시가 같으면 새 문서 기간 행을 만들지 않는다.
- 공식 개정으로 효력 시작일이 확인된 새 내용이면 기존 구간이 새 시작일 전에 끝나도록 원천 근거를 확인하고 별도 DOCUMENT_ID 행을 추가한다. 기존 행의 종료일은 검증된 경계일만 반영한다.
- 파서 오류나 추출 정정처럼 법적 효력이 바뀌지 않은 재처리는 새 법령 구간으로 만들지 않는다. 같은 기간 행을 갱신하면 이전 추출 본문 자체는 TCA_DOCUMENT에서 이력 보존되지 않으므로 원본 파일 보존과 변경 전 백업 정책을 유지해야 한다.
- 동일한 시행 시작일에 서로 다른 공식 본문이 확인되면 유효기간만으로 두 본문을 구분할 수 없다. 이를 임의로 같은 키 기간으로 두면 중복 규칙을 깨고, 임의로 날짜를 조정하면 근거가 없는 법적 효력을 만든다. 실제 적용 전 공식 정오표/개정의 독립 문서 키 처리 또는 기술 추출 이력 보존 범위를 결정해야 한다.
- SOURCE_REVISION_REF는 공식 원천 표기만 보존한다. VERSION_KEY, PRIOR_VERSION_NO는 만들지 않는다. EXTRACTION_VERSION과 CHUNK_POLICY_KEY는 기술 처리 식별자로 유지한다.

## 11. 백업 및 복구

27번 스크립트는 변경 대상 6개 테이블의 전체 행을 이름이 붙은 CTAS 백업으로 보관하고, 기존 판본 → 신규 문서 ID 매핑과 변경 대상 외 21개 테이블 행 수 스냅샷을 생성한다. 청크 백업에는 CLOB과 벡터가 포함된다. 백업 생성 후 원본 데이터·본문 해시·청크 해시·벡터 차원을 대조해 0건 차이일 때만 다음 단계로 간다. 벡터/LOB 복제나 저장량 검증이 실패하면 중단한다.

CTAS는 데이터 스냅샷이며 원본 CREATE DDL, 제약조건, 인덱스, 권한, 트리거, 코멘트, 테이블스페이스·LOB 저장 옵션을 보존하지 않는다. 32번은 확인 가능한 논리 구조를 되돌리는 복구 초안이지, 원본의 모든 물리 속성을 자동 복원하는 완전 복구본은 아니다. 조사 계정에서 DBMS_METADATA.GET_DDL을 사용할 수 없었으므로 실제 변경 전 DBA가 Data Pump 전체 메타데이터/데이터 내보내기와 원본 DDL·권한 정보를 제공해야 한다. 그 백업이 준비되지 않으면 운영 DB 구조 변경을 시작하지 않는다. 31번 검증이 완료되고 재개발 DB 확인이 끝날 때까지 CTAS 백업 및 DBA 백업을 모두 보존한다.

Oracle DDL은 암묵적 COMMIT을 일으킨다. 그러므로 29번 데이터 이관은 비교 검증 후 명시적으로 COMMIT하고 30번 DDL을 시작한다. DDL 도중 실패하면 일반 ROLLBACK으로 원복된다고 보지 말고, 실패한 객체의 ALL_* 상태를 확인해 단계별로 복구한다. 전체 전환 후 원복은 31번의 백업 대 현재 본문·메타데이터·벡터 비교가 모두 0건임을 먼저 확인한 뒤 32번을 진행한다. 32번의 자동 선행 검사는 대상 행 수와 식별 키 집합을 비교하므로, 값 검증은 31번 결과를 사람이 확인해야 한다. 중간에 새 업무 데이터가 쓰였으면 자동 복구를 중단하고 별도 매핑을 만든다. 백업은 DROP/DELETE하지 않는다.

## 12. SQL 실행 순서

실행은 검토 및 별도 승인 후의 절차다. 이번 작업 중 어떤 SQL도 실행하지 않았다.

| 순서 | 파일 | 용도 | 상태 |
|---:|---|---|---|
| 1 | [26_document_history_preflight.sql](../../../../database/oracle/trade_compliance_assistant/26_document_history_preflight.sql) | 실DB 상태·권한·이관 전제 확인, 읽기 전용 | 작성 |
| 2 | [27_document_history_backup.sql](../../../../database/oracle/trade_compliance_assistant/27_document_history_backup.sql) | 6개 테이블 CTAS, 항등 ID 매핑, 변경 외 테이블 행 수 보존 | 작성 |
| 3 | [28_document_history_add_columns.sql](../../../../database/oracle/trade_compliance_assistant/28_document_history_add_columns.sql) | TCA_DOCUMENT 통합 컬럼 추가 및 SOURCE_DOC_REF 이름 변경 | 작성 |
| 4 | [29_document_history_copy_data.sql](../../../../database/oracle/trade_compliance_assistant/29_document_history_copy_data.sql) | 판본 값을 TCA_DOCUMENT에 복사. 검증 전 자동 COMMIT 없음 | 작성 |
| 5 | [31_document_history_verify.sql](../../../../database/oracle/trade_compliance_assistant/31_document_history_verify.sql) | DML 체크포인트 실행, 모든 차이 0건 확인 후 명시적 COMMIT | 작성 |
| 6 | [30_document_history_apply_structure.sql](../../../../database/oracle/trade_compliance_assistant/30_document_history_apply_structure.sql) | 승인 후 VERSION_NO 구조 및 판본 테이블 제거 | 작성 |
| 7 | [31_document_history_verify.sql](../../../../database/oracle/trade_compliance_assistant/31_document_history_verify.sql) | DDL 후 최종 DB 검증 재실행 | 작성 |
| 8 | [32_document_history_restore.sql](../../../../database/oracle/trade_compliance_assistant/32_document_history_restore.sql) | 승인된 롤백 시 논리 구조·값 복구 초안 | 작성 |
| 9 | [33_document_history_rag_queries.sql](../../../../database/oracle/trade_compliance_assistant/33_document_history_rag_queries.sql) | 현재·기준일·예정·미확인·전체 이력 SQL 설계 전용 | 작성 |

26과 31의 SELECT는 조회용이다. 27~30과 32는 실제 승인 전까지 실행하지 않는다. 31번은 29번의 미커밋 DML을 확인하는 단계와 30번 뒤 최종 검증 단계에서 각각 실행한다. 29번 DML 체크포인트 결과가 모두 정상인 경우에만 COMMIT하고 30번을 시작한다. DDL IF EXISTS/IF NOT EXISTS 구문은 Oracle 23ai에서 지원되는 범위에만 사용하며, 컬럼·제약·이름 변경은 데이터 사전 사전검사와 상태별 절차를 둔다. 적용 전 DBA의 DROP 권한 확인, 전체 복구 가능한 백업, 테이블스페이스 공간 확보가 필요하다.

## 13. 데이터 이관 및 보존

1. 판본 수가 각 문서 1개인지, SOURCE_DOC_REF와 SOURCE_REVISION_REF가 일치하는지, 참조 고아가 0건인지 확인한다. 하나라도 다르면 중단한다.
2. 6개 대상 전체를 CTAS 백업한다. 백업 청크의 VECTOR_DIMENSION_COUNT가 1,536이고 본문/해시/벡터 비교가 완전 일치하는지 확인한다.
3. TCA_DOCUMENT에 판본 컬럼을 추가하고 SOURCE_DOC_REF를 SOURCE_REVISION_REF로 이름 변경한다.
4. VERSION_NO를 기준으로 제목, 발행자, URL, 공식 출처 표기, 공포일·사건일, 기존 EFFECTIVE_FROM/EXCL, 원천 갱신일, CLOB 본문, 해시, 추출 버전, 상태를 복사한다. 공포일·수집일·등록일을 시행일로 사용하지 않는다.
5. DML의 UPDATE 건수 2, 누락·중복·LOB 차이 0건을 확인한 뒤에만 COMMIT한다.
6. LOCATION, CHUNK, ARTIFACT, 분류 근거의 VERSION_NO를 제거한다. 기존 DOCUMENT_ID는 바뀌지 않으며 원문 파일·위치·청크·임베딩·결정 근거의 참조도 동일한 DOCUMENT_ID/LOCATION_NO를 유지한다.
7. 30번 DDL로 TCA_DOCUMENT_VERSION을 제거하고 검증을 수행한다. TCA_DOCUMENT_ARTIFACT는 기존 연결 테이블 rename이므로 파일 연결 행을 재적재하지 않는다.

현재 청크 887개와 임베딩 887개를 재생성할 필요가 없다. 본문/청크 내용을 다시 계산하거나 임베딩 API를 부르지 않고, 판본 조인 키를 걷어내기만 한다.

## 14. 변경 전후 데이터 검증 SQL

31번 SQL에 실행 가능한 조회를 포함한다.

| 검증 | 기대값 |
|---|---:|
| 문서 | 2 |
| 판본 테이블 | TO-BE에 없음 |
| 위치 | 2,469 |
| 청크 | 887 |
| 임베딩 존재·차원 1,536 | 887 |
| BODY 파일 연결 | 2 |
| 품목분류 근거 | 685 |
| LOB 본문/위치/청크 비교 차이 | 0 |
| VECTOR_DISTANCE(EUCLIDEAN) 백업 대 현재 값 | 0건, 거리 0 |
| 파일·문서·위치·청크·결정 근거 고아 참조 | 0 |
| PK·UK 중복 및 유효기간 오류·중복 | 0 |
| 문서 및 위치 날짜의 시각 부분 검사 | 0 |
| 변경 대상 외 21개 테이블 행 수 차이 | 0 |
| 벡터 검색 | VECTOR_DISTANCE SQL 실행 가능; 벡터 인덱스 요구 없음 |

문서 기간이 NULL인 2건은 오류로 날짜를 채우지 않는다. 이들은 유효기간 미확인으로 별도 표시된다. 위치 날짜 NULL은 상위 문서 기간을 상속하는 규칙을 사용한다. 검증 전에 다른 서비스/작성자가 대상 표에 데이터를 추가하면 스냅샷과 달라지므로 작업을 중단한다.

변경 대상 외 21개 테이블은 백업 시점 행 수와 사후 행 수를 비교한다. 이 검사는 같은 행 수의 값 변경까지 증명하지는 않는다. 설계 SQL은 이 테이블에 DML/DDL을 하지 않도록 구성했으며, 변경 외 전체 행의 완전한 전후 대조가 필요하면 DBA Data Pump 또는 별도 승인된 스냅샷 검증이 필요하다.

## 15. RAG 기준일 검색

33번 SQL은 검색 모드 CURRENT, AS_OF, FUTURE, UNKNOWN, HISTORY, DEFAULT를 받는다. AS_OF는 바인드 기준일 당시 유효했던 문서를 검색한다. FUTURE는 기준일 이후 시작하는 문서, UNKNOWN은 시작일 NULL 문서를 찾는다. HISTORY는 전부 반환하며 행별 상태를 함께 낸다. DEFAULT는 현재 유효와 기간 미확인을 함께 검색하되 미확인 결과를 별도 상태로 표시하고 현재 규정으로 단정하지 않는다. 이렇게 하면 시행일이 아직 확인되지 않은 기존 두 문서가 기본 검색 후보에서 사라지지 않는다.

문서 기간이 먼저 제한을 정하고, 청크 오프셋과 겹치는 모든 위치의 기간 조건을 확인한다. LOCATION의 시작/종료가 모두 NULL이면 문서 기간을 상속한다. 명시된 조문 기간이 있으면 문서와 조문 기간을 동시에 만족하는 결과만 현재/기준일 유효로 분류한다. 문서 시작일이 NULL이면 해당 조문 시작일이 있어도 유효 문서로 단정하지 않는다. 바인드 기준일은 해당 일자의 날짜 경계(시각 00:00:00)로 정규화한다. 문서-위치-청크 join은 DOCUMENT_ID, LOCATION_NO와 오프셋으로 하고 분류 근거 join은 동일한 두 키를 사용한다. 파일 링크는 위치의 SOURCE_ARTIFACT_ID와 TCA_DOCUMENT_ARTIFACT를 유지한다.

현재 두 문서는 UNKNOWN이다. 기본 검색에서는 결과의 PERIOD_STATUS를 미확인으로 표시하며 법적 현재성 주장을 금지한다. CURRENT 전용 검색에서는 제외하고 UNKNOWN 모드로 별도 반환한다. 현재 VECTOR 인덱스가 없으므로 쿼리는 VECTOR_DISTANCE 정렬을 수행한다.

## 16. 애플리케이션 및 그래프 영향

이번 작업에서 애플리케이션 소스나 통합 테스트 파일을 변경하지 않았다. 이전 영향 분석의 9개 실행 파일과 1개 DB 통합 테스트는 기존 VERSION_NO를 조회하므로 향후 DB 구조를 적용하면 호환되지 않을 수 있다. 사용자가 기존 프로그램 전면 재개발을 지시했으므로 여기서 호환 뷰·임시 컬럼·Mapper 수정은 추가하지 않는다.

GraphRAG는 아직 미구현이다. 향후 그래프 적재 시 유효기간을 문서와 위치에서 함께 읽고 기준일로 필터링해야 한다. 문서 위치와 품목분류 근거는 DOCUMENT_ID + LOCATION_NO로 추적한다. VERSION_NO는 그래프 키에 싣지 않는다.

## 17. 실제 변경 전 확인·결정 사항

1. DROP ANY TABLE, DROP ANY INDEX, COMMENT ANY TABLE 또는 동등한 대상 객체 권한을 실행 계정에서 확인한다. 전역 권한을 임의로 부여하지 않는다.
2. DBMS_METADATA 또는 DBA 제공 DDL/Data Pump로 LOB/vector 실제 물리 옵션을 확보할지 결정한다.
3. 백업 CTAS 후 CLOB·VECTOR 요소형과 벡터 거리 0 비교를 실행해 저장본의 정확성을 확인한다.
4. TCA_DOCUMENT_ARTIFACT의 역할별 다중 파일 규칙과 같은 SOURCE_ARTIFACT_ID의 중복 역할 허용 여부를 확정한다. 현재 PK는 같은 문서·파일 쌍 1행을 보장한다.
5. 같은 효력 시작일에 공식 정오표·수정 본문이 발생했을 때 별도 문서 키, 단일 정본 대체, 별도 추출 스냅샷 중 어느 방식을 쓸지 결정한다.
6. 같은 출처·문서키의 기간 중복 검사 및 출처 행 잠금을 모든 신규 쓰기 경로가 지키도록 재개발 요구사항에 반영한다.
7. LOCATION 날짜 두 값이 NULL이면 문서 기간 상속으로 본다는 의미를 데이터 적재 규칙에 명문화한다.
8. 두 현재 문서가 실제로 기간 미확인임을 사용자 검색에 어떤 상태명/경고로 보여 줄지 재개발 단계에서 정한다.
9. 테이블스페이스 여유, 백업 스냅샷 보존 위치와 보존기간, 작업 중 다른 작성자 차단 방식을 정한다.
10. 새 모델의 전체 테이블 명세와 DBeaver 논리 관계를 적용 승인 뒤 업데이트한다.

## 18. 위험 및 복구 판단

| 위험 | 대책 |
|---|---|
| 백업에서 VECTOR나 CLOB가 동일하게 복제되지 않음 | 백업 비교 실패 시 중단. 실제 적용 전 비운영 검증 또는 DBA Data Pump/DDL 백업 |
| DDL 도중 실패 및 암묵적 COMMIT | 단계별 실행·ALL_* 확인. 29번 DML 검증/COMMIT 전에 구조 DDL 시작 금지 |
| 두 판본 이상이 생긴 뒤 이관 | preflight가 중단. 임의 ID 발급·판본 병합을 하지 말고 매핑 승인 필요 |
| 같은 기간 중첩 | CHECK는 행 내부만 검증. 쓰기 전 시리즈 잠금과 겹침 검사 필수 |
| 미확인 문서가 현재 규정으로 인용됨 | DEFAULT 검색은 PERIOD_STATUS=UNKNOWN 표기; current-only에서는 제외 |
| 분류 페이지 근거/파일 URL 단절 | DOCUMENT_ID·LOCATION_NO·SOURCE_ARTIFACT_ID를 보존하고 31번 고아 검사 |
| 백업/롤백 스크립트를 새 데이터 유입 후 실행 | 자동 선행 검사는 건수·키 차이를 중단한다. 31번의 모든 값·LOB·벡터 대조도 0건이어야 하며, 차이가 있으면 수동 매핑 |

Oracle 23ai의 DDL IF EXISTS/IF NOT EXISTS 지원 범위는 [Oracle SQL features guide](https://docs.oracle.com/en/learn/db23ai-sql-features/index.html)와 [SQL Language Reference](https://docs.oracle.com/cd/G47991_01/sqlrf/sql-language-reference.pdf)에 따라 확인했다. 객체 존재를 처리하는 구문이 DDL 암묵적 COMMIT이나 데이터 복구를 대체하지는 않는다.

## 19. 산출물과 실행 여부

이번에 만든 SQL 파일은 26~33의 8개다. 저장 경로는 저장소의 database/oracle/trade_compliance_assistant/이며 12절 링크를 따른다. 보고서는 이 파일 목록, 전체 TO-BE ERD, 변경 대상별 컬럼·키·인덱스, 백업·이관·검증·복구·검색 SQL을 포함한다.

실제 Oracle DDL/DML, 데이터 업데이트, 소스 변경, 임베딩 생성, 수집·적재, 배포, 테스트, Git commit/push는 모두 수행하지 않았다. 작업 완료 시에도 데이터 및 기존 프로그램 변경은 0건이다.

## 20. 결론

현 데이터에서는 각 문서가 단일 판본이어서 기존 DOCUMENT_ID를 유지한 채 판본 필드를 TCA_DOCUMENT에 옮길 수 있다. 추천 구조는 26개 업무 테이블이며 TCA_DOCUMENT의 행을 유효기간 단위로 정의하고 TCA_DOCUMENT_ARTIFACT를 별도 파일 연결로 보존한다. LOCATION/CHUNK/분류 근거에서 VERSION_NO를 없애고 위치 기간, 본문·해시·원본 파일·1,536차원 벡터는 그대로 남긴다.

두 문서의 EFFECTIVE_FROM과 EFFECTIVE_TO_EXCL은 확인되지 않았으므로 NULL로 둔다. EFFECTIVE_TO_EXCL을 포함 종료일로 바꾸거나 다른 업무 테이블 날짜를 변환하지 않는다. 벡터 재생성은 필요하지 않다. 백업 데이터·벡터 값 비교와 미확인 기간 표시를 통과해야만 실제 변경을 승인할 수 있으며, DROP 권한 및 원본 물리 DDL 확인은 선행 조건이다.
