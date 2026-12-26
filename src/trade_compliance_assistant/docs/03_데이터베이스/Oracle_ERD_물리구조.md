# 한국 수입 품목분류·관세율 Oracle 논리 ERD 및 물리 구조

> **2026-12-26 실물 대조:** 업무 테이블 36개, PK 36개, UNIQUE 15개, 물리 FK·업무 CHECK 0개예요. 관계는 모두 논리 관계예요. 아래 그림에는 35개가 있고 `TCA_DATA_USAGE` 는 없어요. 빠진 관계는 [추가 관계](#2026-12-26-추가-논리-관계)에 적었어요.

> **현행 ERD**: 아래 그림이 현행 Oracle 구조예요(수입요건 `TCA_CSTM_CFRM` 계열 4개 포함). `ERD/` 의 다른 PNG(예전 그림 `2026-12-15_현행_논리_ERD.png` 포함)와 아래 전환 전 그림은 이력이며, 현행 구조는 [테이블 정의서](Oracle_테이블_정의서.md)·[실제 스키마](Oracle_현행_스키마.md)가 기준이에요.

![한국 수입 품목분류·관세율 Oracle 현행 ERD](ERD/2026-12-15_관세·FTA%20품목분류.png)

> Oracle의 업무 테이블 22개에서 PK 승계 순서와 실제 COLUMN_ID를 일치시켰어요. 관계는 유지했어요. [물리 컬럼 비교](../06_작업이력/DB_백업_검증/20261214_Oracle_컬럼순서_계획.md)

> 논리 관계는 기존 57개와 공통코드 참조 31개를 합쳐 88개예요 (아래 공통코드 참조 논리 ERD).

> A-2 전환 이후 전체 57개 참조 관계의 [현행 ERD](Oracle_현행_스키마.md#erd)를 참조해요. 아래 그림은 전환 전 구조를 보존한 이력이에요.

[이중 청킹 이관 결과](../06_작업이력/마이그레이션/Oracle_이중청킹_이관결과.md)

`TCA_DOC_CHUNK`의 PK는 `(DOC_ID, PAGE_NO, CHUNK_NO)`이며 기존 의미 청크는 `TCA_DOC_SEM_CHUNK`의 `(DOC_ID, SEM_CHUNK_NO)`를 사용해요. [청크 PK 이관 결과](../06_작업이력/구조개선/Oracle_청크PK_단순화_결과.md)

Oracle 실물 기준 업무 테이블 31개, 컬럼 447개. [테이블별 적재 현황](../06_작업이력/DB표준화/Oracle_공통코드_명명정비_결과.md)

| 이관 전 | 현재 업무 테이블 | 이관 전 행 수 | 현재 행 수 |
| --- | --- | --- | --- |
| TCA_CLASSIFICATION_DECISION | TCA_CLSF_DCSN | 685 | 685 |
| TCA_CLASSIFICATION_DECISION_EVIDENCE | TCA_CLSF_DCSN_EVD | 685 | 685 |
| TCA_CLASSIFICATION_DECISION_ITEM | TCA_CLSF_DCSN_ITEM | 1586 | 1586 |
| TCA_COMMON_CD | TCA_CMN_CD | 0 | 0 |
| TCA_COMMON_CODE_GRP | TCA_CMN_CD_GRP | 0 | 0 |
| TCA_COUNTRY | TCA_COUNTRY | 229 | 229 |
| TCA_CUSTOMS_TERRITORY | TCA_TERRITORY | 12 | 12 |
| TCA_CUSTOMS_TERRITORY_COUNTRY | TCA_REL_TERRITORY_COUNTRY | 0 | 39 |
| TCA_DATA_SOURCE | TCA_DATA_SOURCE | 7 | 11 |
| TCA_DOCUMENT | TCA_DOC | 2 | 2 |
| TCA_DOCUMENT_ARTIFACT | TCA_DOC_ARTIFACT | 2 | 2 |
| TCA_DOC_CHUNK | TCA_DOC_SEM_CHUNK | 887 | 887 |
| 신규 | TCA_DOC_CHUNK | 0 | 853 |
| 신규 | TCA_DOC_PAGE | 0 | 779 |
| 신규 | TCA_REL_DOC_SEM_CHUNK_PAGE | 0 | 865 |
| TCA_DOCUMENT_LOCATION | TCA_DOC_LOC | 2469 | 2469 |
| TCA_HS_CODE | TCA_HS_CD | 168104 | 168104 |
| TCA_HS_CODE_EVIDENCE | TCA_HS_CD_EVD | 168104 | 168104 |
| TCA_HS_EDITION | TCA_HS_EDITION | 13 | 13 |
| TCA_SOURCE_ARTIFACT | TCA_SOURCE_ARTIFACT | 18 | 22 |
| TCA_SOURCE_TERMS | TCA_SOURCE_TERMS | 7 | 11 |
| TCA_STANDARD_ITEM_NAME | TCA_STANDARD_ITEM_NM | 0 | 3750 |
| TCA_STANDARD_ITEM_SPEC | TCA_STANDARD_ITEM_SPEC | 0 | 26873 |
| TCA_STRATEGIC_CONTROL | TCA_STRATEGIC_CONTROL | 0 | 1336 |
| TCA_STRATEGIC_LINK | TCA_STRATEGIC_LINK | 0 | 9530 |
| TCA_STRATEGIC_LINK_EVIDENCE | TCA_STRATEGIC_LINK_EVD | 0 | 9530 |
| TCA_TARIFF_COMPONENT | TCA_TARIFF_COMPONENT | 655326 | 655326 |
| TCA_TARIFF_ENTRY | TCA_TARIFF_ENTRY | 674545 | 674545 |
| TCA_TRADE_MEASURE | TCA_TRADE_MEASURE | 0 | 395 |
| TCA_TRADE_MEASURE_EVIDENCE | TCA_TRADE_MEASURE_EVD | 0 | 395 |
| TCA_TRADE_MEASURE_TARGET | TCA_TRADE_MEASURE_TARGET | 0 | 508 |

## 공통코드 논리 ERD

> 2026-12-15 업무 유효기간 컬럼 26개를 `VALID_START_DATE`·`VALID_END_DATE` 로 바꿨고, 공통코드 두 테이블의 `VALID_START_DATE` 는 NOT NULL 이에요. [변경 결과](../06_작업이력/DB표준화/Oracle_유효시간_컬럼표준_결과.md)

2026-12-15 현행 컬럼이에요. 관계는 바뀌지 않았어요. 업무 컬럼은 전체 474개(2026-12-15 `RATE_KIND_RAW` 제거)이며 이 문서의 다른 수치와 `ERD/` 그림은 작성 당시 기록이에요. [변경 결과](../06_작업이력/구조개선/Oracle_공통코드_정렬순번_유효기간_결과.md)

```mermaid
erDiagram
    TCA_CMN_CD_GRP ||--o{ TCA_CMN_CD : "CMN_CD_GRP_ID"
    TCA_CMN_CD_GRP {
        varchar CMN_CD_GRP_ID PK
        varchar CMN_CD_GRP_NM
        varchar CMN_CD_GRP_DESC
        number SORT_NO
        varchar VALID_START_DATE
        varchar VALID_END_DATE
        timestamp CREATE_DATE
        varchar CREATE_USER_ID
        timestamp UPDATE_DATE
        varchar UPDATE_USER_ID
    }
    TCA_CMN_CD {
        varchar CMN_CD_GRP_ID PK
        varchar CMN_CD PK
        varchar CMN_CD_NM
        varchar CMN_CD_DESC
        number SORT_NO
        varchar VALID_START_DATE
        varchar VALID_END_DATE
        timestamp CREATE_DATE
        varchar CREATE_USER_ID
        timestamp UPDATE_DATE
        varchar UPDATE_USER_ID
    }
```

## 공통코드 참조 논리 ERD (2026-12-15)

공통코드 그룹 31개·상세 312건 등록 후의 코드 참조 관계 31개예요. 선 위 문구는 부모 그룹(관계 번호)이고 자식 컬럼은 [논리 관계 정의서](Oracle_논리관계_정의서.md)에 있어요. `ERD/` 의 그림 파일은 다시 만들지 않았어요. [공통코드 등록 결과](../06_작업이력/데이터적재/Oracle_공통코드_등록결과.md)

```mermaid
erDiagram
    TCA_CMN_CD ||--o{ TCA_TERRITORY : "TERRITORY_KIND (C01)"
    TCA_CMN_CD ||--o{ TCA_HS_EDITION : "HS_SCHEME (C02)"
    TCA_CMN_CD ||--o{ TCA_HS_CD_EVD : "HS_EVD_KIND (C03)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN : "CLSF_DCSN_KIND (C04)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN : "CLSF_DCSN_STATUS (C05)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN : "GOODS_UNIT (C06)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN : "GOODS_FORM (C07)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN : "HEADING_RESULT (C08)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN : "CLSF_REVIEW_STATE (C09)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN_EVD : "CLSF_EVD_ROLE (C10)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN_ITEM : "ITEM_SCOPE (C11)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN_ITEM : "HS_CD_ROLE (C12)"
    TCA_CMN_CD ||--o{ TCA_CLSF_DCSN_ITEM : "HS_MATCH_RESULT (C13)"
    TCA_CMN_CD ||--o{ TCA_DOC : "DOC_KIND (C14)"
    TCA_CMN_CD ||--o{ TCA_DOC : "DOC_PROCESS_STATE (C15)"
    TCA_CMN_CD ||--o{ TCA_DOC_ARTIFACT : "DOC_ARTIFACT_ROLE (C16)"
    TCA_CMN_CD ||--o{ TCA_DOC_LOC : "DOC_LOC_KIND (C17)"
    TCA_CMN_CD ||--o{ TCA_SOURCE_ARTIFACT : "FILE_FORMAT (C18)"
    TCA_CMN_CD ||--o{ TCA_SOURCE_ARTIFACT : "COLLECTION_METHOD (C19)"
    TCA_CMN_CD ||--o{ TCA_SOURCE_ARTIFACT : "SOURCE_REVIEW_STATE (C20)"
    TCA_CMN_CD ||--o{ TCA_SOURCE_TERMS : "TERMS_DCSN (C21)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_COMPONENT : "TARIFF_COMP_KIND (C22)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_COMPONENT : "UNIT_BASIS (C23)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_ENTRY : "RATE_FORM (C24)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_ENTRY : "COMBINE_RULE (C25)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_ENTRY : "TARIFF_RATE_KIND (C26)"
    TCA_CMN_CD ||--o{ TCA_TRADE_MEASURE : "TRADE_DIRECTION (C27)"
    TCA_CMN_CD ||--o{ TCA_TRADE_MEASURE : "MEASURE_TYPE (C28)"
    TCA_CMN_CD ||--o{ TCA_STRATEGIC_CONTROL : "CONTROL_SCHEME (C29)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_COMPONENT : "CURRENCY (C30)"
    TCA_CMN_CD ||--o{ TCA_TARIFF_ENTRY : "KR_USAGE_RATE (C31)"
```

## 문서 및 근거의 논리 ERD

```mermaid
erDiagram
    TCA_COUNTRY ||--o{ TCA_REL_TERRITORY_COUNTRY : "COUNTRY_CD"
    TCA_TERRITORY ||--o{ TCA_REL_TERRITORY_COUNTRY : "TERRITORY_KIND_CD, TERRITORY_ID"
    TCA_CLSF_DCSN ||--o{ TCA_CLSF_DCSN_EVD : "CLSF_DCSN_ID"
    TCA_CLSF_DCSN_ITEM |o--o{ TCA_CLSF_DCSN_EVD : "CLSF_DCSN_ID, ITEM_NO"
    TCA_DOC_LOC ||--o{ TCA_CLSF_DCSN_EVD : "DOC_ID, LOC_NO"
    TCA_DATA_SOURCE ||--o{ TCA_DOC : "DATA_SOURCE_ID"
    TCA_DOC ||--o{ TCA_DOC_ARTIFACT : "DOC_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOC_ARTIFACT : "SOURCE_ARTIFACT_ID"
    TCA_DOC_LOC ||--o{ TCA_DOC_SEM_CHUNK : "DOC_ID, FIRST_LOC_NO"
    TCA_DOC_LOC ||--o{ TCA_DOC_SEM_CHUNK : "DOC_ID, LAST_LOC_NO"
    TCA_DOC_PAGE |o--o{ TCA_DOC_LOC : "DOC_ID, PAGE_NO"
    TCA_DOC_ARTIFACT ||--o{ TCA_DOC_LOC : "DOC_ID, SOURCE_ARTIFACT_ID"
    TCA_DOC ||--o{ TCA_DOC_PAGE : "DOC_ID"
    TCA_DOC_PAGE ||--o{ TCA_DOC_CHUNK : "DOC_ID, PAGE_NO"
    TCA_DOC ||--o{ TCA_DOC_SEM_CHUNK : "DOC_ID"
    TCA_DOC_SEM_CHUNK ||--o{ TCA_REL_DOC_SEM_CHUNK_PAGE : "DOC_ID, SEM_CHUNK_NO"
    TCA_DOC_PAGE ||--o{ TCA_REL_DOC_SEM_CHUNK_PAGE : "DOC_ID, PAGE_NO"
    TCA_DOC_LOC |o--o{ TCA_DOC_LOC : "DOC_ID, PARENT_LOC_NO"
```

이 ERD의 연결은 논리 관계예요. 업무 테이블 36개의 물리 FK는 0개예요. [논리 관계 정의서](Oracle_논리관계_정의서.md)에서 컬럼 순서와 업무 의미를 확인할 수 있어요.

## 물리 구조

PK 31개, UNIQUE 15개, NOT NULL 304개와 인덱스 76개가 있어요. 업무용 CHECK와 물리 FK는 0개예요. 기존 규칙은 [제약조건 정의서](Oracle_제약조건_정의서.md)에 보존했어요. 세부 물리 객체는 [테이블 정의서](Oracle_테이블_정의서.md)에 있어요.

## 기간 및 원문

현행 기간 컬럼은 `VALID_START_DATE`·`VALID_END_DATE`이며 `YYYYMMDD` 문자열로 양쪽 경계를 포함해요. 종료일 기본값은 `99991231`이에요. 시작일 미확인은 NULL이며, 기존 관세 원천에서 의미가 불명확한 종료일 NULL은 보존해요.

일반 본문과 설명에는 `VARCHAR2(32767 BYTE)`를 적용했어요. `TCA_DOC.EXTRACTED_BODY`는 문서 전문 2건이 한도를 초과하고 한 문서의 위치 정보가 전문 전체를 덮지 못하므로 CLOB으로 보존했어요. `EMBEDDING`은 1,536차원 FLOAT32이며 코사인 HNSW 검색을 사용해요.

## 검색 인덱스

의미 청크와 고전 청크는 각각 코사인 HNSW 인덱스를 사용해요. 고전 청크는 현재 비어 있어요.

`TCA_REL_TERRITORY_COUNTRY`의 PK는 `(TERRITORY_KIND_CD, TERRITORY_ID, COUNTRY_CD, REL_SEQ)`다. `VALID_START_DATE`는 미확인을 NULL로 저장하고 `CONFIRM_DATE`는 공식 확인일을 기록해요.

> 2026-12-15: PK 채번은 컬럼 DEFAULT 가 아니라 `FN_GET_BIZ_ID('<TABLE>')` 명시 호출이에요. 업무 시퀀스 9개와 함수는 `Oracle_현행_스키마.md` 에 있어요. 현행 ERD 이미지는 문서 맨 위 그림이에요(이전 PNG 는 `ERD/` 에 이력으로 남김).

## 2026-12-26 추가 논리 관계

기존 논리 관계 88개 목록을 만든 뒤 늘어난 수입 요건·사용 정책 테이블의 관계예요. 컬럼 구성으로 확인했고, 실제 데이터에 부모 없는 행이 없는지 조회했어요.

```mermaid
erDiagram
    TCA_DATA_SOURCE ||--o{ TCA_CSTM_CFRM : "DATA_SOURCE_ID"
    TCA_CSTM_CFRM ||--o{ TCA_CSTM_CFRM_LINK : "CSTM_CFRM_ID"
    TCA_HS_CD ||--o{ TCA_CSTM_CFRM_LINK : "HS 복합키"
    TCA_CSTM_CFRM_LINK ||--o{ TCA_CSTM_CFRM_EVD : "요건 연결 복합키"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_CSTM_CFRM_EVD : "SOURCE_ARTIFACT_ID"
    TCA_HS_CD ||--o{ TCA_CSTM_CFRM_CHK : "HS 복합키"
    TCA_DATA_SOURCE ||--o{ TCA_CSTM_CFRM_CHK : "DATA_SOURCE_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DATA_USAGE : "SOURCE_ARTIFACT_ID"
```

| 자식 | 자식 컬럼 | 부모 | 짝 없는 행 |
|---|---|---|---:|
| `TCA_CSTM_CFRM` | DATA_SOURCE_ID | `TCA_DATA_SOURCE` | 0 |
| `TCA_CSTM_CFRM_LINK` | CSTM_CFRM_ID | `TCA_CSTM_CFRM` | 0 |
| `TCA_CSTM_CFRM_LINK` | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | `TCA_HS_CD` | 0 |
| `TCA_CSTM_CFRM_EVD` | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE | `TCA_CSTM_CFRM_LINK` | 0 |
| `TCA_CSTM_CFRM_EVD` | SOURCE_ARTIFACT_ID | `TCA_SOURCE_ARTIFACT` | 0 |
| `TCA_CSTM_CFRM_CHK` | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | `TCA_HS_CD` | 0 |
| `TCA_CSTM_CFRM_CHK` | DATA_SOURCE_ID | `TCA_DATA_SOURCE` | 0 |
| `TCA_DATA_USAGE` | SOURCE_ARTIFACT_ID | `TCA_SOURCE_ARTIFACT` | 0 |
