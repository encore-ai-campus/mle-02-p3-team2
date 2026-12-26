# 한국 수입 품목분류·관세율 Oracle 전체 테이블 정의서

> **2026-12-26 실물 대조:** 업무 테이블은 36개예요. 아래 본문의 31개 기준 안내는 2026-12-15 기록이고, 빠져 있던 5개는 [맨 아래](#2026-12-26-추가-테이블-5개)에 넣었어요. 31개의 컬럼 이름·순서·NULL 허용은 실물과 같고, `NUMBER(p,0)` 으로 적은 것은 `NUMBER(p)` 와 같은 타입이에요.

> 2026-12-15 업무 유효기간 컬럼 26개를 `VALID_START_DATE`·`VALID_END_DATE` 로 바꿨고, 공통코드 두 테이블의 `VALID_START_DATE` 는 NOT NULL 이에요. [변경 결과](../06_작업이력/DB표준화/Oracle_유효시간_컬럼표준_결과.md)

> 2026-12-15 공통코드 두 테이블에 정렬 순번·유효기간을 더해 현재 업무 테이블 31개, 컬럼 474개예요 (`TCA_TARIFF_ENTRY.RATE_KIND_RAW` 제거, [결과](../06_작업이력/구조개선/Oracle_RAW컬럼_정리결과.md)). `TCA_CMN_CD_GRP`·`TCA_CMN_CD` 절은 현행 정의예요. [변경 결과](../06_작업이력/구조개선/Oracle_공통코드_정렬순번_유효기간_결과.md)

> 2026-12-15 공통코드 그룹 31개·상세 312건을 등록했어요. 컬럼 정의는 그대로이고 업무 테이블 전체는 1,727,890행이에요. [공통코드 등록 결과](../06_작업이력/데이터적재/Oracle_공통코드_등록결과.md)

> [현행 474개 컬럼](Oracle_현행_스키마.md#columns) · [테이블별 변경 전후 컬럼 순서](../06_작업이력/DB_백업_검증/20261214_Oracle_컬럼순서_계획.md)

> 2026-12-14 A-2 전환 후 당시 469개 컬럼과 이후 추가분을 합한 현행 정의는 [실물 스키마](Oracle_현행_스키마.md#columns)에 있어요. 아래의 영역 및 판본 정의는 전환 전 이력이에요.

2026-12-14 실물 카탈로그에서 업무 테이블 31개와 컬럼 447개를 다시 확인했어요. [DDL 스냅샷](../06_작업이력/DB_백업_검증/20261214_Oracle_DDL_스냅샷.md) · [보존 테이블 정리 결과](../06_작업이력/구조개선/Oracle_보존테이블_정리결과_20261214.md)

Oracle 실물 기준 업무 테이블 31개, 컬럼 474개 (2026-12-15 최종, 실제 카탈로그에서 재생성). 물리 FK 및 업무용 CHECK 0개. [제약조건 정의서](Oracle_제약조건_정의서.md) · [전체 ERD](Oracle_ERD_물리구조.md) · [논리 관계 정의서](Oracle_논리관계_정의서.md)

현행 기간 컬럼은 `VALID_START_DATE`·`VALID_END_DATE`이며 `YYYYMMDD` 문자열로 양쪽 경계를 포함해요. 종료일 기본값은 `99991231`이에요. 시작일 미확인은 NULL이며, 기존 관세 원천에서 의미가 불명확한 종료일 NULL은 보존해요.

일반 본문과 설명에는 `VARCHAR2(32767 BYTE)`를 적용했어요. `TCA_DOC.EXTRACTED_BODY`는 문서 전문 2건이 한도를 초과하고 한 문서의 위치 정보가 전문 전체를 덮지 못하므로 CLOB으로 보존했어요. `EMBEDDING`은 1,536차원 FLOAT32이며 코사인 HNSW 검색을 사용해요.

> 2026-12-15 이 문서의 테이블별 컬럼·제약조건·인덱스 표는 실제 Oracle 카탈로그(ACADEMY_USER 읽기 전용 조회)에서 재생성해 `TCA_TERRITORY`, `TCA_REL_TERRITORY_COUNTRY` 와 현행 컬럼명(`TERRITORY_KIND_CD`, `TERRITORY_ID` 등)으로 맞췄어요. 위의 이력 문장의 옛 이름은 당시 기록이에요. 채번 DEFAULT 는 없어요 ([채번 함수](Oracle_현행_스키마.md)).

### `TCA_CMN_CD_GRP`

공통코드 그룹

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| CMN_CD_GRP_ID | VARCHAR2(20 CHAR) | N |  | 공통코드 그룹 식별자 |
| CMN_CD_GRP_NM | VARCHAR2(100 CHAR) | N |  | 공통코드 그룹명 |
| CMN_CD_GRP_DESC | VARCHAR2(1000 CHAR) | Y |  | 공통코드 그룹 설명 |
| SORT_NO | NUMBER(5) | N |  | 정렬 순번 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | N |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | N | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_CMN_CD_GRP | P | CMN_CD_GRP_ID | PK_TCA_CMN_CD_GRP |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_CMN_CD_GRP | NORMAL | UNIQUE | VALID | CMN_CD_GRP_ID |

### `TCA_CMN_CD`

공통코드

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| CMN_CD_GRP_ID | VARCHAR2(20 CHAR) | N |  | 공통코드 그룹 식별자 |
| CMN_CD | VARCHAR2(40 CHAR) | N |  | 공통코드 |
| CMN_CD_NM | VARCHAR2(100 CHAR) | N |  | 공통코드명 |
| CMN_CD_DESC | VARCHAR2(1000 CHAR) | Y |  | 공통코드 설명 |
| SORT_NO | NUMBER(5) | N |  | 정렬 순번 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | N |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | N | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_CMN_CD | P | CMN_CD_GRP_ID, CMN_CD | PK_TCA_CMN_CD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_CMN_CD | NORMAL | UNIQUE | VALID | CMN_CD_GRP_ID, CMN_CD |

### `TCA_CLSF_DCSN`

관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」 별표)

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| CLSF_DCSN_ID | VARCHAR2(20 CHAR) | N |  | 품목분류 결정 ID |
| CUSTOMS_TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 결정 관할 관세 영역 유형 코드 |
| CUSTOMS_TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 결정 관할 영역 ID |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 식별자 |
| DCSN_KEY | VARCHAR2(160 CHAR) | N |  | 원천 결정 식별 키 |
| DCSN_KIND_CD | VARCHAR2(40 CHAR) | N |  | 결정 유형 코드 |
| NOTICE_ENTRY_NO | NUMBER(10,0) | Y |  | 관세청 품목분류 고시 별표 연번 |
| GOODS_NO | NUMBER(5,0) | N |  | 연번 내 물품 순번 |
| GOODS_UNIT_CD | VARCHAR2(20 CHAR) | N |  | 물품 분리 단위 코드 |
| DCSN_REF_NO | VARCHAR2(160 CHAR) | Y |  | 관세청 품목분류 고시·결정 번호 |
| PRIOR_REF_NO | VARCHAR2(500 CHAR) | Y |  | 종전 결정 문서 번호 |
| MEETING_LABEL | VARCHAR2(160 CHAR) | Y |  | 위원회 회차 표기 |
| AGENCY_NM | VARCHAR2(160 CHAR) | N |  | 결정 기관명 |
| DECIDED_ON | VARCHAR2(8 BYTE) | Y |  | 결정일 |
| DCSN_STATUS_CD | VARCHAR2(20 CHAR) | N |  | 결정 상태 코드 |
| SUCCESSOR_ENTRY_RAW | VARCHAR2(200 CHAR) | Y |  | 재변경 대상 연번 원문 |
| ITEM_NM | VARCHAR2(1000 CHAR) | N |  | 물품명 |
| GOODS_FORM_CD | VARCHAR2(20 CHAR) | N |  | 물품 형태 코드 |
| HEADING_RESULT_CD | VARCHAR2(20 CHAR) | N |  | 단일·복수 세번 코드 |
| REVIEW_STATE | VARCHAR2(20 CHAR) | N |  | 검토 상태 코드 |
| APPLY_RULE_TEXT | VARCHAR2(32767 BYTE) | Y |  | 적용일 규정 원문 |
| GOODS_DESC | VARCHAR2(32767 BYTE) | Y |  | 물품 설명 원문 |
| DCSN_REASON | VARCHAR2(32767 BYTE) | Y |  | 결정 사유 원문 |
| PUBLISHED_ON | VARCHAR2(8 BYTE) | Y |  | 관세청 품목분류 고시일 |
| STATUS_CHANGED_ON | VARCHAR2(8 BYTE) | Y |  | 삭제·재변경 일자 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_CLSF_DCSN_KEY | U | DATA_SOURCE_ID, DCSN_KEY | UK_TCA_CLSF_DCSN_KEY |
| PK_TCA_CLSF_DCSN | P | CLSF_DCSN_ID | PK_TCA_CLSF_DCSN |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CLSF_DCSN_A2_TERRITORY | NORMAL | NONUNIQUE | VALID | CUSTOMS_TERRITORY_KIND_CD, CUSTOMS_TERRITORY_ID |
| IDX_TCA_CLSF_DCSN_ENTRY_NO | NORMAL | NONUNIQUE | VALID | DATA_SOURCE_ID, NOTICE_ENTRY_NO |
| IDX_TCA_CLSF_DCSN_TERRITORY | NORMAL | NONUNIQUE | VALID | CUSTOMS_TERRITORY_ID |
| PK_TCA_CLSF_DCSN | NORMAL | UNIQUE | VALID | CLSF_DCSN_ID |
| UK_TCA_CLSF_DCSN_KEY | NORMAL | UNIQUE | VALID | DATA_SOURCE_ID, DCSN_KEY |

### `TCA_CLSF_DCSN_EVD`

결정 원문 근거

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| CLSF_DCSN_ID | VARCHAR2(20 CHAR) | N |  | 품목분류 결정 ID |
| EVD_NO | NUMBER(5,0) | N |  | 근거 순번 |
| ITEM_NO | NUMBER(5,0) | Y |  | 결정 상세 순번 |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| LOC_NO | NUMBER(10,0) | N |  | 문서 내 위치 번호 |
| EVD_ROLE | VARCHAR2(40 CHAR) | N |  | 근거 역할 코드 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_DOC_ID_LOC_NO_EVD_ROLE_ITEM_NO | U | CLSF_DCSN_ID, DOC_ID, LOC_NO, EVD_ROLE, ITEM_NO | UK_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_DOC_ID_LOC_NO_EVD_ROLE_ITEM_NO |
| PK_TCA_CLSF_DCSN_EVD | P | CLSF_DCSN_ID, EVD_NO | PK_TCA_CLSF_DCSN_EVD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_ITEM_NO | NORMAL | NONUNIQUE | VALID | CLSF_DCSN_ID, ITEM_NO |
| IDX_TCA_CLSF_DCSN_EVD_DOC_ID_LOC_NO | NORMAL | NONUNIQUE | VALID | DOC_ID, LOC_NO |
| PK_TCA_CLSF_DCSN_EVD | NORMAL | UNIQUE | VALID | CLSF_DCSN_ID, EVD_NO |
| UK_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_DOC_ID_LOC_NO_EVD_ROLE_ITEM_NO | NORMAL | UNIQUE | VALID | CLSF_DCSN_ID, DOC_ID, LOC_NO, EVD_ROLE, ITEM_NO |

### `TCA_CLSF_DCSN_ITEM`

결정 구성품별 세번

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| CLSF_DCSN_ID | VARCHAR2(20 CHAR) | N |  | 품목분류 결정 ID |
| ITEM_NO | NUMBER(5,0) | N |  | 결정 상세 순번 |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | Y |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | Y |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | Y |  | 현행 품목표 판본 ID |
| HS_CD | VARCHAR2(20 CHAR) | Y |  | 현행 품목 코드 |
| ITEM_SCOPE_CD | VARCHAR2(20 CHAR) | N |  | 전체·구성품 구분 코드 |
| COMPONENT_NO | NUMBER(5,0) | N |  | 구성품 순번(전체 0) |
| ALTERNATIVE_NO | NUMBER(3,0) | N |  | 대안 세번 순번 |
| CD_ROLE_CD | VARCHAR2(20 CHAR) | N |  | 변경 전·결정 구분 코드 |
| COMPONENT_NM | VARCHAR2(1000 CHAR) | Y |  | 구성품명 |
| ROLE_CD | VARCHAR2(40 CHAR) | Y |  | 구성품 역할 코드 |
| HS_CD_RAW | VARCHAR2(80 CHAR) | N |  | 원문 세번 |
| CD_BASIS_RAW | VARCHAR2(80 CHAR) | Y |  | 세번 기준 품목표 원문 |
| HS6_CD | VARCHAR2(6 CHAR) | Y |  | HS 6자리 코드 |
| CURRENT_MATCH_CD | VARCHAR2(20 CHAR) | N |  | 현행 세번 대조 결과 코드 |
| COMPONENT_DESC | VARCHAR2(32767 BYTE) | Y |  | 구성품 설명 원문 |
| CONDITION_TEXT | VARCHAR2(32767 BYTE) | Y |  | 대안 세번 조건 원문 |
| BASIS_TEXT | VARCHAR2(32767 BYTE) | Y |  | 구성품 판단 근거 원문 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_CLSF_DCSN_ITEM_PART | U | CLSF_DCSN_ID, CD_ROLE_CD, COMPONENT_NO, ALTERNATIVE_NO | UK_TCA_CLSF_DCSN_ITEM_PART |
| PK_TCA_CLSF_DCSN_ITEM | P | CLSF_DCSN_ID, ITEM_NO | PK_TCA_CLSF_DCSN_ITEM |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CLSF_DCSN_ITEM_A2_HS | NORMAL | NONUNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD |
| IDX_TCA_CLSF_DCSN_ITEM_HS6 | NORMAL | NONUNIQUE | VALID | HS6_CD, CD_ROLE_CD, CLSF_DCSN_ID |
| IDX_TCA_CLSF_DCSN_ITEM_HS_CD | NORMAL | NONUNIQUE | VALID | HS_EDITION_ID, HS_CD |
| PK_TCA_CLSF_DCSN_ITEM | NORMAL | UNIQUE | VALID | CLSF_DCSN_ID, ITEM_NO |
| UK_TCA_CLSF_DCSN_ITEM_PART | NORMAL | UNIQUE | VALID | CLSF_DCSN_ID, CD_ROLE_CD, COMPONENT_NO, ALTERNATIVE_NO |

### `TCA_COUNTRY`

국가 및 ISO 코드 단위

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| COUNTRY_CD | VARCHAR2(3 CHAR) | N |  | ISO 3166-1 알파 3 국가 코드 |
| COUNTRY_ALPHA2_CD | VARCHAR2(2 CHAR) | N |  | ISO 3166-1 알파 2 국가 코드 |
| COUNTRY_NUMERIC_CD | VARCHAR2(3 CHAR) | Y |  | ISO 3166-1 숫자 3자리 코드 |
| NM_KO | VARCHAR2(200 CHAR) | Y |  | 한글 국가명 |
| NM_EN | VARCHAR2(200 CHAR) | N |  | 영문 국가명 |
| OFFICIAL_REF_URL | VARCHAR2(1000 CHAR) | N |  | 공식 국가 코드 근거 주소 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_COUNTRY_COUNTRY_ALPHA2_CD | U | COUNTRY_ALPHA2_CD | UK_TCA_COUNTRY_COUNTRY_ALPHA2_CD |
| UK_TCA_COUNTRY_COUNTRY_NUMERIC_CD | U | COUNTRY_NUMERIC_CD | UK_TCA_COUNTRY_COUNTRY_NUMERIC_CD |
| PK_TCA_COUNTRY | P | COUNTRY_CD | PK_TCA_COUNTRY |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_COUNTRY | NORMAL | UNIQUE | VALID | COUNTRY_CD |
| UK_TCA_COUNTRY_COUNTRY_ALPHA2_CD | NORMAL | UNIQUE | VALID | COUNTRY_ALPHA2_CD |
| UK_TCA_COUNTRY_COUNTRY_NUMERIC_CD | NORMAL | UNIQUE | VALID | COUNTRY_NUMERIC_CD |

### `TCA_TERRITORY`

업무 적용 영역

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| TERRITORY_CD | VARCHAR2(40 CHAR) | N |  | 체계 내 관세 영역 코드 |
| NM_KO | VARCHAR2(200 CHAR) | Y |  | 한글 관세 영역명 |
| NM_EN | VARCHAR2(200 CHAR) | N |  | 영문 관세 영역명 |
| OFFICIAL_REF_URL | VARCHAR2(1000 CHAR) | N |  | 공식 관세 영역 근거 주소 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_CUSTOMS_TERRITORY_TERRITORY_SCHEME_TERRITORY_CD | U | TERRITORY_KIND_CD, TERRITORY_CD | UK_TCA_CUSTOMS_TERRITORY_TERRITORY_SCHEME_TERRITORY_CD |
| PK_TCA_TERRITORY | P | TERRITORY_KIND_CD, TERRITORY_ID | PK_TCA_TERRITORY |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_TERRITORY | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID |
| UK_TCA_CUSTOMS_TERRITORY_TERRITORY_SCHEME_TERRITORY_CD | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_CD |

### `TCA_REL_TERRITORY_COUNTRY`

국가 및 영역의 기간별 구성 관계

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| COUNTRY_CD | VARCHAR2(3 CHAR) | N |  | ISO 3166-1 알파 3 국가 코드 |
| REL_SEQ | NUMBER(10,0) | N |  | 국가와 관세 영역 쌍별 관계 이력 순번 |
| OFFICIAL_REF_URL | VARCHAR2(1000 CHAR) | N |  | 구성 관계의 공식 근거 주소 |
| SCOPE_NOTE | VARCHAR2(32767 BYTE) | Y |  | 구성 범위와 예외 |
| CONFIRM_DATE | VARCHAR2(8 BYTE) | N |  | 공식 근거의 관계 확인 기준일 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_REL_TERRITORY_COUNTRY | P | TERRITORY_KIND_CD, TERRITORY_ID, COUNTRY_CD, REL_SEQ | PK_TCA_REL_TERRITORY_COUNTRY |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_REL_CUSTOMS_TERRITORY_COUNTRY_COUNTRY_CD_CUSTOMS_TERRITORY_ID | NORMAL | NONUNIQUE | VALID | COUNTRY_CD, TERRITORY_ID |
| IDX_TCA_REL_TERRITORY_COUNTRY_COUNTRY | NORMAL | NONUNIQUE | VALID | COUNTRY_CD, TERRITORY_KIND_CD, TERRITORY_ID |
| PK_TCA_REL_TERRITORY_COUNTRY | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, COUNTRY_CD, REL_SEQ |

### `TCA_DATA_SOURCE`

원천 데이터 제공 채널

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 식별자 |
| SOURCE_KEY | VARCHAR2(160 CHAR) | N |  | 제공 채널 키 |
| SOURCE_TITLE | VARCHAR2(300 CHAR) | N |  | 출처명 |
| PROVIDER_NM | VARCHAR2(160 CHAR) | N |  | 제공 기관명 |
| SOURCE_URL | VARCHAR2(1000 CHAR) | N |  | 공식 제공 주소 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_DATA_SOURCE_SOURCE_KEY | U | SOURCE_KEY | UK_TCA_DATA_SOURCE_SOURCE_KEY |
| PK_TCA_DATA_SOURCE | P | DATA_SOURCE_ID | PK_TCA_DATA_SOURCE |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_DATA_SOURCE | NORMAL | UNIQUE | VALID | DATA_SOURCE_ID |
| UK_TCA_DATA_SOURCE_SOURCE_KEY | NORMAL | UNIQUE | VALID | SOURCE_KEY |

### `TCA_DOC`

문서 본문과 유효기간 이력

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 식별자 |
| DOC_KEY | VARCHAR2(64 CHAR) | N |  | 출처 내 문서 이력 그룹 키 |
| DOC_KIND | VARCHAR2(40 CHAR) | N |  | 문서 유형 |
| TITLE | VARCHAR2(500 CHAR) | N |  | 판본 제목 |
| ISSUER_NM | VARCHAR2(160 CHAR) | Y |  | 원자료 기관명 |
| CANONICAL_URL | VARCHAR2(1000 CHAR) | Y |  | 정식 원문 확인 주소 |
| SOURCE_REVISION_REF | VARCHAR2(500 CHAR) | Y |  | 원천 기관의 공식 판본 표기 |
| EVENT_DATE | VARCHAR2(8 BYTE) | Y |  | 해석 또는 선고 일자 |
| SOURCE_UPDATED_AT | TIMESTAMP(6) WITH TIME ZONE | Y |  | 원천 갱신 일시 |
| EXTRACTED_BODY | CLOB | Y |  | 추출한 전체 문서 본문 |
| BODY_HASH | VARCHAR2(64 CHAR) | Y |  | 추출 전체 본문 해시 |
| EXTRACTION_VERSION | VARCHAR2(120 CHAR) | Y |  | 추출기 및 추출 정책 버전 |
| PROCESS_STATE | VARCHAR2(20 CHAR) | N |  | 본문 처리 및 검토 상태 |
| PROMULGATED_DATE | VARCHAR2(8 BYTE) | Y |  | 공포 또는 발령일 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_DOC | P | DOC_ID | PK_TCA_DOC |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_DOC_DATA_SOURCE_ID_DOC_KEY_EFFECTIVE_FROM_EFFECTIVE_TO_EXCL | NORMAL | NONUNIQUE | VALID | DATA_SOURCE_ID, DOC_KEY, VALID_START_DATE, VALID_END_DATE |
| PK_TCA_DOC | NORMAL | UNIQUE | VALID | DOC_ID |

### `TCA_DOC_ARTIFACT`

문서와 원문 파일의 연결

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| ARTIFACT_ROLE | VARCHAR2(30 CHAR) | N |  | 본문 및 첨부 등 원본 역할 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_DOC_ARTIFACT | P | DOC_ID, SOURCE_ARTIFACT_ID | PK_TCA_DOC_ARTIFACT |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_DOC_ARTIFACT_SOURCE_ARTIFACT_ID_DOC_ID | NORMAL | NONUNIQUE | VALID | SOURCE_ARTIFACT_ID, DOC_ID |
| PK_TCA_DOC_ARTIFACT | NORMAL | UNIQUE | VALID | DOC_ID, SOURCE_ARTIFACT_ID |

### `TCA_DOC_CHUNK`

페이지 내부 고정 길이 청크

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| PAGE_NO | NUMBER(10,0) | N |  | 부모 페이지 번호 |
| CHUNK_NO | NUMBER(10,0) | N |  | 페이지 내 고정 청크 번호 |
| START_OFFSET | NUMBER(19,0) | N |  | 전체 추출 본문 기준 시작 문자 위치 |
| END_OFFSET | NUMBER(19,0) | N |  | 전체 추출 본문 기준 종료 문자 위치 |
| CHUNK_BODY_HASH | VARCHAR2(64 CHAR) | N |  | 청크 인용 본문 해시 |
| TOKEN_COUNT | NUMBER(10,0) | Y |  | 임베딩 입력 토큰 수 |
| EMBEDDING | VECTOR | Y |  | 청크 검색 벡터 |
| SEARCH_TEXT_HASH | VARCHAR2(64 CHAR) | Y |  | 벡터 생성 당시 실제 입력 해시 |
| EMBEDDING_CREATED_AT | TIMESTAMP(6) WITH TIME ZONE | Y |  | 청크 벡터 최초 생성 일시 |
| EMBEDDING_UPDATED_AT | TIMESTAMP(6) WITH TIME ZONE | Y |  | 청크 벡터 최근 생성 일시 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |
| CHUNK_BODY | VARCHAR2(32767 BYTE) | N |  | 청크 인용 본문 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_DOC_CHUNK | P | DOC_ID, PAGE_NO, CHUNK_NO | PK_TCA_DOC_CHUNK |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_DOC_CHUNK_EMBEDDING_COSINE | VECTOR | NONUNIQUE | VALID | EMBEDDING |
| PK_TCA_DOC_CHUNK | NORMAL | UNIQUE | VALID | DOC_ID, PAGE_NO, CHUNK_NO |

### `TCA_DOC_PAGE`

문서 페이지 원문

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| PAGE_NO | NUMBER(10,0) | N |  | 문서 내 페이지 번호 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 식별자 |
| FILE_PAGE_NO | NUMBER(10,0) | N |  | 파일 내 실제 페이지 번호 |
| PRINTED_PAGE_LABEL | VARCHAR2(40 CHAR) | Y |  | 인쇄 쪽번호 |
| PAGE_BODY | VARCHAR2(32767 BYTE) | N |  | 페이지 전체 추출 본문 |
| PAGE_BODY_HASH | VARCHAR2(64 CHAR) | N |  | 페이지 본문 해시 |
| START_OFFSET | NUMBER(19,0) | N |  | 전문 기준 시작 문자 위치 포함 |
| END_OFFSET | NUMBER(19,0) | N |  | 전문 기준 종료 문자 위치 미포함 |
| OCR_USED | NUMBER(1,0) | Y |  | OCR 사용 여부 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_DOC_PAGE_FILE_PAGE | U | DOC_ID, SOURCE_ARTIFACT_ID, FILE_PAGE_NO | UK_TCA_DOC_PAGE_FILE_PAGE |
| PK_TCA_DOC_PAGE | P | DOC_ID, PAGE_NO | PK_TCA_DOC_PAGE |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_DOC_PAGE | NORMAL | UNIQUE | VALID | DOC_ID, PAGE_NO |
| UK_TCA_DOC_PAGE_FILE_PAGE | NORMAL | UNIQUE | VALID | DOC_ID, SOURCE_ARTIFACT_ID, FILE_PAGE_NO |

### `TCA_DOC_SEM_CHUNK`

문서 의미 단위 청크

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| SEM_CHUNK_NO | NUMBER(10,0) | N |  | 문서 내 의미 청크 번호 |
| START_OFFSET | NUMBER(19,0) | N |  | 전체 추출 본문 기준 시작 문자 위치 |
| END_OFFSET | NUMBER(19,0) | N |  | 전체 추출 본문 기준 종료 문자 위치 |
| CHUNK_BODY_HASH | VARCHAR2(64 CHAR) | N |  | 청크 인용 본문 해시 |
| TOKEN_COUNT | NUMBER(10,0) | Y |  | 임베딩 입력 토큰 수 |
| EMBEDDING | VECTOR | Y |  | 청크 검색 벡터 |
| SEARCH_TEXT_HASH | VARCHAR2(64 CHAR) | Y |  | 벡터 생성 당시 실제 입력 해시 |
| EMBEDDING_CREATED_AT | TIMESTAMP(6) WITH TIME ZONE | Y |  | 청크 벡터 최초 생성 일시 |
| EMBEDDING_UPDATED_AT | TIMESTAMP(6) WITH TIME ZONE | Y |  | 청크 벡터 최근 생성 일시 |
| FIRST_LOC_NO | NUMBER(10,0) | N |  | 시작 근거 위치 식별 값 |
| LAST_LOC_NO | NUMBER(10,0) | N |  | 종료 근거 위치 식별 값 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |
| CHUNK_BODY | VARCHAR2(32767 BYTE) | N |  | 청크 인용 본문 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_DOC_SEM_CHUNK | P | DOC_ID, SEM_CHUNK_NO | PK_TCA_DOC_SEM_CHUNK |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_DOC_SEM_CHUNK_DOC_ID_FIRST_LOC_NO | NORMAL | NONUNIQUE | VALID | DOC_ID, FIRST_LOC_NO |
| IDX_TCA_DOC_SEM_CHUNK_DOC_ID_LAST_LOC_NO | NORMAL | NONUNIQUE | VALID | DOC_ID, LAST_LOC_NO |
| IDX_TCA_DOC_SEM_CHUNK_EMBEDDING_VECTOR | VECTOR | NONUNIQUE | VALID | EMBEDDING |
| PK_TCA_DOC_SEM_CHUNK | NORMAL | UNIQUE | VALID | DOC_ID, SEM_CHUNK_NO |

### `TCA_REL_DOC_SEM_CHUNK_PAGE`

의미 청크와 원문 페이지 관계

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| SEM_CHUNK_NO | NUMBER(10,0) | N |  | 문서 내 의미 청크 번호 |
| PAGE_NO | NUMBER(10,0) | N |  | 문서 내 페이지 번호 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_REL_DOC_SEM_CHUNK_PAGE | P | DOC_ID, SEM_CHUNK_NO, PAGE_NO | PK_TCA_REL_DOC_SEM_CHUNK_PAGE |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_REL_DOC_SEM_CHUNK_PAGE_REVERSE | NORMAL | NONUNIQUE | VALID | DOC_ID, PAGE_NO, SEM_CHUNK_NO |
| PK_TCA_REL_DOC_SEM_CHUNK_PAGE | NORMAL | UNIQUE | VALID | DOC_ID, SEM_CHUNK_NO, PAGE_NO |

### `TCA_DOC_LOC`

원문 페이지 및 조문 위치와 본문

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DOC_ID | VARCHAR2(20 CHAR) | N |  | 문서 식별자 |
| LOC_NO | NUMBER(10,0) | N |  | 문서 내 위치 번호 |
| PARENT_LOC_NO | NUMBER(10,0) | Y |  | 같은 문서의 상위 위치 번호 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| PAGE_NO | NUMBER(10,0) | Y |  | 문서 내 원문 페이지 번호 |
| LOC_KIND | VARCHAR2(20 CHAR) | N |  | 페이지 및 절 등 위치 유형 |
| SOURCE_LOCATOR | VARCHAR2(1000 CHAR) | N |  | 파일 위치 또는 원천 경로 |
| START_OFFSET | NUMBER(19,0) | N |  | 전체 추출 본문 기준 시작 문자 위치 |
| END_OFFSET | NUMBER(19,0) | N |  | 전체 추출 본문 기준 종료 문자 위치 |
| LOC_BODY_HASH | VARCHAR2(64 CHAR) | N |  | 해당 위치 추출 본문 해시 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_DOC_LOC | P | DOC_ID, LOC_NO | PK_TCA_DOC_LOC |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_DOC_LOC_DOC_ID_PAGE_NO | NORMAL | NONUNIQUE | VALID | DOC_ID, PAGE_NO |
| IDX_TCA_DOC_LOC_DOC_ID_PARENT_LOC_NO | NORMAL | NONUNIQUE | VALID | DOC_ID, PARENT_LOC_NO |
| IDX_TCA_DOC_LOC_DOC_ID_SOURCE_ARTIFACT_ID | NORMAL | NONUNIQUE | VALID | DOC_ID, SOURCE_ARTIFACT_ID |
| PK_TCA_DOC_LOC | NORMAL | UNIQUE | VALID | DOC_ID, LOC_NO |

### `TCA_HS_CD`

판본별 품목 코드

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 |
| PARENT_HS_CD | VARCHAR2(20 CHAR) | Y |  | 같은 판본 내 상위 품목 코드 식별 값 |
| NM_KO | VARCHAR2(1000 CHAR) | Y |  | 대표 한글 품목분류명 |
| NM_EN | VARCHAR2(1000 CHAR) | Y |  | 대표 영문 품목분류명 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_HS_CD | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | PK_TCA_HS_CD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_HS_CD_A2_PARENT | NORMAL | NONUNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, PARENT_HS_CD |
| IDX_TCA_HS_CD_HS_EDITION_ID_PARENT_HS_CD | NORMAL | NONUNIQUE | VALID | HS_EDITION_ID, PARENT_HS_CD |
| PK_TCA_HS_CD | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD |

### `TCA_HS_CD_EVD`

품목 코드 원천 표기 및 파생 근거

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| SHEET_NO | NUMBER(5,0) | N |  | 원천 표 번호 |
| ROW_NO | NUMBER(10,0) | N |  | 원천 행 번호 |
| EVD_KIND | VARCHAR2(20 CHAR) | N |  | 원천 표기 및 파생 유형 |
| NM_KO | VARCHAR2(1000 CHAR) | Y |  | 원천 한글 품목분류명 |
| NM_EN | VARCHAR2(1000 CHAR) | Y |  | 원천 영문 품목분류명 |
| DERIVATION_VERSION | VARCHAR2(40 CHAR) | Y |  | 품목 코드 파생 규칙 버전 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_HS_CD_EVD | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO | PK_TCA_HS_CD_EVD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_HS_CD_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | NORMAL | NONUNIQUE | VALID | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| PK_TCA_HS_CD_EVD | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |

### `TCA_HS_EDITION`

품목 분류 체계 판본

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| SCHEME_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 체계 |
| EDITION_KEY | VARCHAR2(80 CHAR) | N |  | 관할 내 판본 키 |
| EDITION_LABEL | VARCHAR2(160 CHAR) | N |  | 판본 표기 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_HS_EDITION_SCOPE | U | TERRITORY_KIND_CD, TERRITORY_ID, SCHEME_CD, EDITION_KEY | UK_TCA_HS_EDITION_SCOPE |
| PK_TCA_HS_EDITION | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID | PK_TCA_HS_EDITION |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_HS_EDITION_CUSTOMS_TERRITORY_ID | NORMAL | NONUNIQUE | VALID | TERRITORY_ID |
| PK_TCA_HS_EDITION | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID |
| UK_TCA_HS_EDITION_SCOPE | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, SCHEME_CD, EDITION_KEY |

### `TCA_SOURCE_ARTIFACT`

원천 공개본의 파일 및 응답

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| CONTAINER_SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | Y |  | ZIP 보관 컨테이너 식별 값 |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 식별자 |
| TERMS_NO | NUMBER(10,0) | N |  | 적용 이용 조건 순번 |
| ARTIFACT_SLOT | VARCHAR2(64 CHAR) | N |  | 공개본 내 원본 위치 키 |
| FILE_NM | VARCHAR2(500 CHAR) | N |  | 원본 파일명 |
| MEMBER_PATH | VARCHAR2(1000 CHAR) | Y |  | 압축 내부 상대 경로 |
| FILE_FORMAT | VARCHAR2(20 CHAR) | N |  | 원본 내용 형식 |
| ORIGINAL_URL | VARCHAR2(1000 CHAR) | N |  | 원본 확인 주소 |
| STORAGE_URI | VARCHAR2(1000 CHAR) | N |  | 원본 보관 주소 |
| CONTENT_HASH | VARCHAR2(64 CHAR) | N |  | 원본 바이트 해시 |
| BYTE_SIZE | NUMBER(19,0) | N |  | 원본 크기(바이트) |
| COLLECTED_AT | TIMESTAMP(6) WITH TIME ZONE | N |  | 원본 수집 일시 |
| CHARACTER_ENCODING | VARCHAR2(40 CHAR) | Y |  | 원천 문자 인코딩 |
| RELEASE_KEY | VARCHAR2(64 CHAR) | N |  | 공개본 식별 키 |
| RELEASE_LABEL | VARCHAR2(200 CHAR) | Y |  | 공개본 표기 |
| BASIS_RAW | VARCHAR2(120 CHAR) | Y |  | 원천 기준 시점 원문 |
| COLLECTION_METHOD | VARCHAR2(40 CHAR) | N |  | 수집 방법 |
| REVIEW_STATE | VARCHAR2(20 CHAR) | N |  | 검토 상태 코드 |
| REQUEST_CONTEXT | VARCHAR2(32767 BYTE) | Y |  | 인증 정보를 제외한 요청 조건 |
| SOURCE_AS_OF | VARCHAR2(8 BYTE) | Y |  | 원천 기준일 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_SOURCE_ARTIFACT_RELEASE_SLOT | U | DATA_SOURCE_ID, RELEASE_KEY, ARTIFACT_SLOT | UK_TCA_SOURCE_ARTIFACT_RELEASE_SLOT |
| PK_TCA_SOURCE_ARTIFACT | P | SOURCE_ARTIFACT_ID | PK_TCA_SOURCE_ARTIFACT |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_SOURCE_ARTIFACT_CONTAINER_SOURCE_ARTIFACT_ID | NORMAL | NONUNIQUE | VALID | CONTAINER_SOURCE_ARTIFACT_ID |
| IDX_TCA_SOURCE_ARTIFACT_TERMS | NORMAL | NONUNIQUE | VALID | DATA_SOURCE_ID, TERMS_NO |
| PK_TCA_SOURCE_ARTIFACT | NORMAL | UNIQUE | VALID | SOURCE_ARTIFACT_ID |
| UK_TCA_SOURCE_ARTIFACT_RELEASE_SLOT | NORMAL | UNIQUE | VALID | DATA_SOURCE_ID, RELEASE_KEY, ARTIFACT_SLOT |

### `TCA_SOURCE_TERMS`

원천 이용 조건 판정 이력

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 식별자 |
| TERMS_NO | NUMBER(10,0) | N |  | 출처 내 판정 순번 |
| DCSN_CD | VARCHAR2(20 CHAR) | N |  | 이용 조건 판정 |
| REVIEWED_AT | TIMESTAMP(6) WITH TIME ZONE | N |  | 판정 일시 |
| EFFECTIVE_AT | TIMESTAMP(6) WITH TIME ZONE | N |  | 판정 적용 일시 |
| TERMS_URL | VARCHAR2(1000 CHAR) | N |  | 이용 조건 확인 주소 |
| ATTRIBUTION_TEXT | VARCHAR2(1000 CHAR) | Y |  | 출처 표시 문구 |
| DISPLAY_NOTICE | VARCHAR2(1000 CHAR) | Y |  | 답변 표시 고지 |
| SQL_ALLOWED | NUMBER(1,0) | N |  | 정형 조회 허용 여부 |
| RAG_ALLOWED | NUMBER(1,0) | N |  | 문서 검색 허용 여부 |
| EMBEDDING_ALLOWED | NUMBER(1,0) | N |  | 임베딩 허용 여부 |
| GRAPH_ALLOWED | NUMBER(1,0) | N |  | 그래프 가공 허용 여부 |
| EVALUATION_ALLOWED | NUMBER(1,0) | N |  | 평가 허용 여부 |
| REDISTRIBUTION_ALLOWED | NUMBER(1,0) | N |  | 재배포 허용 여부 |
| TERMS_EVD | VARCHAR2(32767 BYTE) | N |  | 판정 근거 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_SOURCE_TERMS | P | DATA_SOURCE_ID, TERMS_NO | PK_TCA_SOURCE_TERMS |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_SOURCE_TERMS | NORMAL | UNIQUE | VALID | DATA_SOURCE_ID, TERMS_NO |

### `TCA_STANDARD_ITEM_NM`

품목 코드별 표준품명

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 |
| ITEM_NM_NO | VARCHAR2(40 CHAR) | N |  | 품목 코드 내 원천 품명 번호 |
| ITEM_NM | VARCHAR2(1000 CHAR) | Y |  | 원천 일반 품명 |
| NM_KO | VARCHAR2(1000 CHAR) | Y |  | 표준 한글 품명 |
| NM_EN | VARCHAR2(1000 CHAR) | Y |  | 표준 영문 품명 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_STANDARD_ITEM_NM | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, ITEM_NM_NO | PK_TCA_STANDARD_ITEM_NM |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_STANDARD_ITEM_NM | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, ITEM_NM_NO |

### `TCA_STANDARD_ITEM_SPEC`

표준품명 및 규격의 원천 관측

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 |
| ITEM_NM_NO | VARCHAR2(40 CHAR) | N |  | 품목 코드 내 원천 품명 번호 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| SHEET_NO | NUMBER(5,0) | N |  | 원천 표 번호 |
| ROW_NO | NUMBER(10,0) | N |  | 원천 행 번호 |
| SOURCE_SPEC_NO | VARCHAR2(40 CHAR) | Y |  | 원천 규격 번호 |
| SOURCE_SPEC_ORDER | VARCHAR2(40 CHAR) | Y |  | 원천 규격 순번 |
| SPEC_NM_KO | VARCHAR2(1000 CHAR) | Y |  | 필수 한글 규격명 |
| SPEC_NM_EN | VARCHAR2(1000 CHAR) | Y |  | 필수 영문 규격명 |
| USAGE_RAW | VARCHAR2(200 CHAR) | Y |  | 용도 구분 원문 |
| SPEC_VALUE | VARCHAR2(32767 BYTE) | Y |  | 원천 규격 값 |
| DETAIL_TEXT | VARCHAR2(32767 BYTE) | Y |  | 세부 분류 원문 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_STANDARD_ITEM_SPEC | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, ITEM_NM_NO, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO | PK_TCA_STANDARD_ITEM_SPEC |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_STANDARD_ITEM_SPEC_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | NORMAL | NONUNIQUE | VALID | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| PK_TCA_STANDARD_ITEM_SPEC | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, ITEM_NM_NO, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |

### `TCA_STRATEGIC_CONTROL`

전략물자 통제번호 기준

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| STRATEGIC_CONTROL_ID | VARCHAR2(20 CHAR) | N |  | 전략물자 통제 분류 식별자 |
| CONTROL_SCHEME | VARCHAR2(40 CHAR) | N |  | 통제번호 부여 체계 |
| CONTROL_NO | VARCHAR2(100 CHAR) | N |  | 체계 내 전략물자 통제번호 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_STRATEGIC_CONTROL_CONTROL_SCHEME_CONTROL_NO | U | CONTROL_SCHEME, CONTROL_NO | UK_TCA_STRATEGIC_CONTROL_CONTROL_SCHEME_CONTROL_NO |
| PK_TCA_STRATEGIC_CONTROL | P | STRATEGIC_CONTROL_ID | PK_TCA_STRATEGIC_CONTROL |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_STRATEGIC_CONTROL | NORMAL | UNIQUE | VALID | STRATEGIC_CONTROL_ID |
| UK_TCA_STRATEGIC_CONTROL_CONTROL_SCHEME_CONTROL_NO | NORMAL | UNIQUE | VALID | CONTROL_SCHEME, CONTROL_NO |

### `TCA_STRATEGIC_LINK`

품목 코드와 전략물자 통제번호의 연계

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 |
| STRATEGIC_CONTROL_ID | VARCHAR2(20 CHAR) | N |  | 전략물자 통제 분류 식별자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_STRATEGIC_LINK | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID | PK_TCA_STRATEGIC_LINK |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_STRATEGIC_LINK_A2_CONTROL | NORMAL | NONUNIQUE | VALID | STRATEGIC_CONTROL_ID, TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD |
| IDX_TCA_STRATEGIC_LINK_STRATEGIC_CONTROL_ID_HS_EDITION_ID_HS_CD | NORMAL | NONUNIQUE | VALID | STRATEGIC_CONTROL_ID, HS_EDITION_ID, HS_CD |
| PK_TCA_STRATEGIC_LINK | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID |

### `TCA_STRATEGIC_LINK_EVD`

품목 코드와 통제번호 연계의 원천 근거

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | N |  | 품목 코드 |
| STRATEGIC_CONTROL_ID | VARCHAR2(20 CHAR) | N |  | 전략물자 통제 분류 식별자 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| SHEET_NO | NUMBER(5,0) | N |  | 원천 표 번호 |
| ROW_NO | NUMBER(10,0) | N |  | 원천 행 번호 |
| SOURCE_HSK_RAW | VARCHAR2(60 CHAR) | N |  | 원천 품목 번호 |
| CONTROL_NO_RAW | VARCHAR2(100 CHAR) | N |  | 원천 셀에서 확인한 통제번호 |
| NM_KO | VARCHAR2(1000 CHAR) | Y |  | 원천 한글 연계품명 |
| NM_EN | VARCHAR2(1000 CHAR) | Y |  | 원천 영문 연계품명 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_STRATEGIC_LINK_EVD | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO | PK_TCA_STRATEGIC_LINK_EVD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_STRATEGIC_LINK_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | NORMAL | NONUNIQUE | VALID | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| PK_TCA_STRATEGIC_LINK_EVD | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |

### `TCA_TARIFF_COMPONENT`

관세율의 검증된 수치 구성 요소

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TARIFF_ENTRY_ID | VARCHAR2(20 CHAR) | N |  | 관세율 항목 식별자 |
| COMPONENT_NO | NUMBER(5,0) | N |  | 세율 항목 내 구성 순번 |
| COMPONENT_KIND | VARCHAR2(20 CHAR) | N |  | 세율 구성 요소 유형 |
| RATE_PERCENT | NUMBER(18,8) | Y |  | 종가 세율(%) |
| UNIT_AMT | NUMBER(22,8) | Y |  | 단위당 세액 |
| CURRENCY_CD | VARCHAR2(3 CHAR) | Y |  | 세액 통화 코드 |
| QTY_UNIT | VARCHAR2(40 CHAR) | Y |  | 세액 적용 수량 단위 |
| BASE_QTY | NUMBER(22,8) | Y |  | 세액 적용 기준 수량 |
| COMPONENT_EXPRESSION | VARCHAR2(500 CHAR) | Y |  | 구성 요소 계산식 표기 |
| UNIT_BASIS_CD | VARCHAR2(20 CHAR) | Y |  | 단위 명시 여부 코드 |
| CONDITION_TEXT | VARCHAR2(32767 BYTE) | Y |  | 적용 조건 원문 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| PK_TCA_TARIFF_COMPONENT | P | TARIFF_ENTRY_ID, COMPONENT_NO | PK_TCA_TARIFF_COMPONENT |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_TARIFF_COMPONENT | NORMAL | UNIQUE | VALID | TARIFF_ENTRY_ID, COMPONENT_NO |

### `TCA_TARIFF_ENTRY`

조건과 적용기간별 관세율 업무 항목

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TARIFF_ENTRY_ID | VARCHAR2(20 CHAR) | N |  | 관세율 항목 식별자 |
| EXPORT_COUNTRY_CD | VARCHAR2(3 CHAR) | Y |  | 원천에 명시된 수출국 식별 값 |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | Y |  | 업무 적용 영역 유형 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | Y |  | 유형 내 업무 적용 영역 식별자 |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | Y |  | 품목 코드 판본 식별자 |
| HS_CD | VARCHAR2(20 CHAR) | Y |  | 품목 코드 |
| IMPORT_COUNTRY_CD | VARCHAR2(3 CHAR) | Y |  | 원천에 명시된 수입국 식별 값 |
| IMPORT_CUSTOMS_TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 수입 관세 영역 유형 코드 |
| IMPORT_CUSTOMS_TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 수입 관세 영역 식별 값 |
| ORIGIN_COUNTRY_CD | VARCHAR2(3 CHAR) | Y |  | 확인된 단일 원산지 국가 식별 값 |
| ORIGIN_CUSTOMS_TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | Y |  | 원산지 관세 영역 유형 코드 |
| ORIGIN_CUSTOMS_TERRITORY_ID | VARCHAR2(20 CHAR) | Y |  | 확인된 단일 원산지 관세 영역 식별 값 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 ID |
| NATIONAL_CD_RAW | VARCHAR2(80 CHAR) | N |  | 원천 관세 세번 표기 |
| RATE_KIND_CD | VARCHAR2(40 CHAR) | Y |  | 원천 세율 구분 값. 공통코드 그룹 TARIFF_RATE_KIND 를 논리 참조하며 미등록 값은 적재하지 않고 공통코드를 먼저 검토해요 |
| RATE_FORM_CD | VARCHAR2(20 CHAR) | N |  | 세율 표현 형식 |
| AGREEMENT_LABEL | VARCHAR2(500 CHAR) | Y |  | 원천 협정 표기 |
| USAGE_CD | VARCHAR2(80 CHAR) | Y |  | 검증된 용도세율 부호 |
| HS6_CD | VARCHAR2(6 CHAR) | N |  | HS 6자리 코드 |
| COMBINE_RULE_CD | VARCHAR2(20 CHAR) | N |  | 세율 결합 방식 코드 |
| BASE_PRICE_AMT | NUMBER(22,8) | Y |  | 기준 가격 |
| SHEET_NO | NUMBER(5,0) | N |  | 원천 시트 번호 |
| ROW_NO | NUMBER(10,0) | N |  | 원천 행 번호 |
| RATE_COL_NO | NUMBER(5,0) | N |  | 원천 세율 열 번호 |
| RATE_COL_LABEL | VARCHAR2(200 CHAR) | Y |  | 원천 세율 열 제목 |
| USAGE_RAW | VARCHAR2(200 CHAR) | Y |  | 용도 원문 |
| UNIT_TAX_RAW | VARCHAR2(160 CHAR) | Y |  | 단위당 세액 원문 |
| BASE_PRICE_RAW | VARCHAR2(160 CHAR) | Y |  | 기준 가격 원문 |
| BASIS_RAW | VARCHAR2(120 CHAR) | Y |  | 원천 기준 시점 원문 |
| ORIGIN_CONDITION | VARCHAR2(32767 BYTE) | Y |  | 원산지 적용 조건 |
| OTHER_CONDITIONS | VARCHAR2(32767 BYTE) | Y |  | 쿼터 등 세율 적용 조건 |
| RATE_EXPRESSION | VARCHAR2(32767 BYTE) | N |  | 세율 표현 원문 또는 정규 표기 |
| NOTE_TEXT | VARCHAR2(32767 BYTE) | Y |  | 원천 비고 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_TARIFF_ENTRY_SOURCE_CELL | U | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO, RATE_COL_NO | UK_TCA_TARIFF_ENTRY_SOURCE_CELL |
| PK_TCA_TARIFF_ENTRY | P | TARIFF_ENTRY_ID | PK_TCA_TARIFF_ENTRY |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_TARIFF_ENTRY_A2_HS | NORMAL | NONUNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, VALID_START_DATE |
| IDX_TCA_TARIFF_ENTRY_A2_IMPORT_HS6 | NORMAL | NONUNIQUE | VALID | IMPORT_CUSTOMS_TERRITORY_KIND_CD, IMPORT_CUSTOMS_TERRITORY_ID, HS6_CD |
| IDX_TCA_TARIFF_ENTRY_A2_IMPORT_RAW | NORMAL | NONUNIQUE | VALID | IMPORT_CUSTOMS_TERRITORY_KIND_CD, IMPORT_CUSTOMS_TERRITORY_ID, NATIONAL_CD_RAW, VALID_START_DATE |
| IDX_TCA_TARIFF_ENTRY_HS6 | NORMAL | NONUNIQUE | VALID | IMPORT_CUSTOMS_TERRITORY_ID, HS6_CD |
| IDX_TCA_TARIFF_ENTRY_HS_EDITION_ID_HS_CD_EFFECTIVE_FROM | NORMAL | NONUNIQUE | VALID | HS_EDITION_ID, HS_CD, VALID_START_DATE |
| IDX_TCA_TARIFF_ENTRY_IMPORT_CUSTOMS_TERRITORY_ID_NATIONAL_CD_RAW_EFFECTIVE_FROM | NORMAL | NONUNIQUE | VALID | IMPORT_CUSTOMS_TERRITORY_ID, NATIONAL_CD_RAW, VALID_START_DATE |
| PK_TCA_TARIFF_ENTRY | NORMAL | UNIQUE | VALID | TARIFF_ENTRY_ID |
| UK_TCA_TARIFF_ENTRY_SOURCE_CELL | NORMAL | UNIQUE | VALID | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO, RATE_COL_NO |

### `TCA_TRADE_MEASURE`

원천 범위 안에서 식별한 무역규제 조치

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TRADE_MEASURE_ID | VARCHAR2(20 CHAR) | N |  | 무역규제 조치 식별자 |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 식별자 |
| IMPOSING_COUNTRY_CD | VARCHAR2(3 CHAR) | Y |  | 부과 국가 식별 값 |
| IMPOSING_CUSTOMS_TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | Y |  | 규제 부과 관세 영역 유형 코드 |
| IMPOSING_CUSTOMS_TERRITORY_ID | VARCHAR2(20 CHAR) | Y |  | 부과 관세 영역 식별 값 |
| MEASURE_KEY | VARCHAR2(64 CHAR) | N |  | 원천 내 무역규제 조치 식별 해시 |
| SOURCE_MEASURE_KEY | VARCHAR2(160 CHAR) | Y |  | 원천에서 부여한 조치 번호 |
| DIRECTION_CD | VARCHAR2(20 CHAR) | N |  | 대한국 및 한국 부과 구분 |
| ITEM_NM | VARCHAR2(1000 CHAR) | Y |  | 규제 대상 품목명 |
| MEASURE_TYPE_CD | VARCHAR2(40 CHAR) | Y |  | 확인된 규제 유형 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_TRADE_MEASURE_DATA_SOURCE_ID_MEASURE_KEY | U | DATA_SOURCE_ID, MEASURE_KEY | UK_TCA_TRADE_MEASURE_DATA_SOURCE_ID_MEASURE_KEY |
| PK_TCA_TRADE_MEASURE | P | TRADE_MEASURE_ID | PK_TCA_TRADE_MEASURE |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_TRADE_MEASURE_A2_IMPOSING | NORMAL | NONUNIQUE | VALID | IMPOSING_CUSTOMS_TERRITORY_KIND_CD, IMPOSING_CUSTOMS_TERRITORY_ID, VALID_START_DATE |
| IDX_TCA_TRADE_MEASURE_DATA_SOURCE_ID_SOURCE_MEASURE_KEY | NORMAL | NONUNIQUE | VALID | DATA_SOURCE_ID, SOURCE_MEASURE_KEY |
| IDX_TCA_TRADE_MEASURE_IMPOSING_CUSTOMS_TERRITORY_ID_EFFECTIVE_FROM | NORMAL | NONUNIQUE | VALID | IMPOSING_CUSTOMS_TERRITORY_ID, VALID_START_DATE |
| PK_TCA_TRADE_MEASURE | NORMAL | UNIQUE | VALID | TRADE_MEASURE_ID |
| UK_TCA_TRADE_MEASURE_DATA_SOURCE_ID_MEASURE_KEY | NORMAL | UNIQUE | VALID | DATA_SOURCE_ID, MEASURE_KEY |

### `TCA_TRADE_MEASURE_EVD`

무역규제 조치의 원천 관측과 법령 표기

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TRADE_MEASURE_ID | VARCHAR2(20 CHAR) | N |  | 무역규제 조치 식별자 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 및 응답 식별자 |
| SHEET_NO | NUMBER(5,0) | N |  | 원천 표 번호 |
| ROW_NO | NUMBER(10,0) | N |  | 원천 행 번호 |
| IMPOSING_AREA_RAW | VARCHAR2(200 CHAR) | Y |  | 부과 주체 원문 |
| ITEM_NM_RAW | VARCHAR2(1000 CHAR) | Y |  | 규제 품목명 원문 |
| MEASURE_TYPE_RAW | VARCHAR2(200 CHAR) | Y |  | 규제 유형 원문 |
| STATUS_RAW | VARCHAR2(200 CHAR) | Y |  | 조치 상태 원문 |
| INVESTIGATION_DATE | VARCHAR2(8 BYTE) | Y |  | 원천 조사 개시일 |
| SOURCE_UPDATED_ON | VARCHAR2(8 BYTE) | Y |  | 원천 조치 갱신일 |
| TARGET_AREA_RAW | VARCHAR2(32767 BYTE) | Y |  | 규제 대상 범위 원문 |
| MEASURE_SCOPE_RAW | VARCHAR2(32767 BYTE) | Y |  | 조치 및 부과세율 원문 |
| LEGAL_BASIS_RAW | VARCHAR2(32767 BYTE) | Y |  | 원천 법령 참조 표기 |
| VALID_START_DATE | VARCHAR2(8 BYTE) | Y |  | 유효 시작일자 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | Y | '99991231' | 유효 종료일자 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_TRADE_MEASURE_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | U | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO | UK_TCA_TRADE_MEASURE_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO |
| PK_TCA_TRADE_MEASURE_EVD | P | TRADE_MEASURE_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO | PK_TCA_TRADE_MEASURE_EVD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_TRADE_MEASURE_EVD | NORMAL | UNIQUE | VALID | TRADE_MEASURE_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| UK_TCA_TRADE_MEASURE_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | NORMAL | UNIQUE | VALID | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |

### `TCA_TRADE_MEASURE_TARGET`

무역규제 조치의 확인된 적용 대상

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TRADE_MEASURE_ID | VARCHAR2(20 CHAR) | N |  | 무역규제 조치 식별자 |
| TARGET_NO | NUMBER(10,0) | N |  | 조치 내 대상 순번 |
| TARGET_COUNTRY_CD | VARCHAR2(3 CHAR) | Y |  | 규제 대상 국가 식별 값 |
| TARGET_CUSTOMS_TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | Y |  | 규제 대상 관세 영역 유형 코드 |
| TARGET_CUSTOMS_TERRITORY_ID | VARCHAR2(20 CHAR) | Y |  | 규제 대상 관세 영역 식별 값 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록 주체 식별자 |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정 주체 식별자 |

| 제약조건 | 유형 | 컬럼 | 조건 또는 참조 |
| --- | --- | --- | --- |
| UK_TCA_TRADE_MEASURE_TARGET_SCOPE | U | TRADE_MEASURE_ID, TARGET_COUNTRY_CD, TARGET_CUSTOMS_TERRITORY_KIND_CD, TARGET_CUSTOMS_TERRITORY_ID | UK_TCA_TRADE_MEASURE_TARGET_SCOPE |
| PK_TCA_TRADE_MEASURE_TARGET | P | TRADE_MEASURE_ID, TARGET_NO | PK_TCA_TRADE_MEASURE_TARGET |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_TRADE_MEASURE_TARGET | NORMAL | UNIQUE | VALID | TRADE_MEASURE_ID, TARGET_NO |
| UK_TCA_TRADE_MEASURE_TARGET_SCOPE | NORMAL | UNIQUE | VALID | TRADE_MEASURE_ID, TARGET_COUNTRY_CD, TARGET_CUSTOMS_TERRITORY_KIND_CD, TARGET_CUSTOMS_TERRITORY_ID |

## 2026-12-26 추가 테이블 5개

수입 요건(세관장확인) 4개와 데이터 사용 정책 이력 1개예요. 실제 카탈로그를 읽기 전용으로 조회해 만들었어요.

### `TCA_CSTM_CFRM`

세관장확인 요건(수입요건) - 법령·승인기관별 (조회 시점 135행)

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| CSTM_CFRM_ID | VARCHAR2(20 CHAR) | N |  | 세관장 확인 요건 ID |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 ID |
| IMEX_CD | VARCHAR2(20 CHAR) | N |  | 수출입 구분 코드 |
| CFRM_LAW_CD | VARCHAR2(20 CHAR) | N |  | 세관장 확인 법령 코드 |
| APRV_AGNC_CD | VARCHAR2(20 CHAR) | N |  | 요건 승인 기관 코드 |
| CFRM_DOC_NM | VARCHAR2(200 CHAR) | N |  | 확인 서류명 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 순서 |
| --- | --- | --- |
| PK_TCA_CSTM_CFRM | P | CSTM_CFRM_ID |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CSTM_CFRM_CSTM_CFRM_ID | NORMAL | NONUNIQUE | VALID | CSTM_CFRM_ID |
| IDX_TCA_CSTM_CFRM_LAW_AGNC_DOC | NORMAL | NONUNIQUE | VALID | IMEX_CD, CFRM_LAW_CD, APRV_AGNC_CD, CFRM_DOC_NM |

### `TCA_CSTM_CFRM_LINK`

품목별 세관장확인 요건(수입요건) (조회 시점 12,554행)

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 관세 영역 종류 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 관세 영역 ID |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | HS 판본 ID |
| HS_CD | VARCHAR2(20 CHAR) | N |  | HS 부호 |
| CSTM_CFRM_ID | VARCHAR2(20 CHAR) | N |  | 세관장 확인 요건 ID |
| VALID_START_DATE | VARCHAR2(8 BYTE) | N |  | 적용 시작일 |
| HS6_CD | VARCHAR2(6 CHAR) | N |  | HS 6단위 부호 |
| VALID_END_DATE | VARCHAR2(8 BYTE) | N | '99991231' | 적용 종료일 |
| COLLECTED_AT | TIMESTAMP(6) WITH TIME ZONE | N |  | 수집 일시 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 순서 |
| --- | --- | --- |
| PK_TCA_CSTM_CFRM_LINK | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CSTM_CFRM_LINK_CSTM_CFRM_ID | NORMAL | NONUNIQUE | VALID | CSTM_CFRM_ID |
| IDX_TCA_CSTM_CFRM_LINK_HS6_CD | NORMAL | NONUNIQUE | VALID | HS6_CD |
| IDX_TCA_CSTM_CFRM_LINK_HS_CD | NORMAL | NONUNIQUE | VALID | TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE |
| PK_TCA_CSTM_CFRM_LINK | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE |

### `TCA_CSTM_CFRM_EVD`

품목별 세관장확인 요건 근거(수입요건) (조회 시점 12,554행)

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 관세 영역 종류 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 관세 영역 ID |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | HS 판본 ID |
| HS_CD | VARCHAR2(20 CHAR) | N |  | HS 부호 |
| CSTM_CFRM_ID | VARCHAR2(20 CHAR) | N |  | 세관장 확인 요건 ID |
| VALID_START_DATE | VARCHAR2(8 BYTE) | N |  | 적용 시작일 |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 ID |
| SHEET_NO | NUMBER(5) | N |  | 시트 번호 |
| ROW_NO | NUMBER(10) | N |  | 행 번호 |
| HS_CD_RAW | VARCHAR2(20 CHAR) | Y |  | 원천 HS 부호 |
| VALID_START_DATE_RAW | VARCHAR2(20 CHAR) | Y |  | 원천 적용 시작일 |
| CFRM_LAW_CD_RAW | VARCHAR2(20 CHAR) | Y |  | 원천 확인 법령 코드 |
| CFRM_LAW_NM_RAW | VARCHAR2(200 CHAR) | Y |  | 원천 확인 법령명 |
| APRV_AGNC_CD_RAW | VARCHAR2(20 CHAR) | Y |  | 원천 요건 승인 기관 코드 |
| APRV_AGNC_NM_RAW | VARCHAR2(200 CHAR) | Y |  | 원천 요건 승인 기관명 |
| CFRM_DOC_NM_RAW | VARCHAR2(400 CHAR) | Y |  | 원천 확인 서류명 |
| SRC_KIND_CD_RAW | VARCHAR2(20 CHAR) | Y |  | 원천 구분 코드 |
| COLLECTED_AT | TIMESTAMP(6) WITH TIME ZONE | N |  | 수집 일시 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 순서 |
| --- | --- | --- |
| PK_TCA_CSTM_CFRM_EVD | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CSTM_CFRM_EVD_HS_CD | NORMAL | NONUNIQUE | VALID | TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE |
| IDX_TCA_CSTM_CFRM_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | NORMAL | NONUNIQUE | VALID | SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |
| PK_TCA_CSTM_CFRM_EVD | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, CSTM_CFRM_ID, VALID_START_DATE, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO |

### `TCA_CSTM_CFRM_CHK`

품목별 세관장확인 조회 결과(수입요건) (조회 시점 11,326행)

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| TERRITORY_KIND_CD | VARCHAR2(40 CHAR) | N |  | 관세 영역 종류 코드 |
| TERRITORY_ID | VARCHAR2(20 CHAR) | N |  | 관세 영역 ID |
| HS_EDITION_ID | VARCHAR2(20 CHAR) | N |  | HS 판본 ID |
| HS_CD | VARCHAR2(20 CHAR) | N |  | HS 부호 |
| IMEX_CD | VARCHAR2(20 CHAR) | N |  | 수출입 구분 코드 |
| HS6_CD | VARCHAR2(6 CHAR) | N |  | HS 6단위 부호 |
| DATA_SOURCE_ID | VARCHAR2(20 CHAR) | N |  | 출처 ID |
| CFRM_ROW_CNT | NUMBER(5) | N |  | 요건 줄 수 |
| RESULT_CD | VARCHAR2(20 CHAR) | N |  | 조회 결과 코드 |
| CHECKED_AT | TIMESTAMP(6) WITH TIME ZONE | N |  | 조회 일시 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 순서 |
| --- | --- | --- |
| PK_TCA_CSTM_CFRM_CHK | P | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, IMEX_CD |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| IDX_TCA_CSTM_CFRM_CHK_HS6_CD | NORMAL | NONUNIQUE | VALID | HS6_CD, IMEX_CD |
| IDX_TCA_CSTM_CFRM_CHK_HS_CD | NORMAL | NONUNIQUE | VALID | TERRITORY_ID, HS_EDITION_ID, HS_CD, IMEX_CD |
| PK_TCA_CSTM_CFRM_CHK | NORMAL | UNIQUE | VALID | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, IMEX_CD |

### `TCA_DATA_USAGE`

데이터 사용 정책 이력 (조회 시점 14행)

| 컬럼 | 타입 | NULL 허용 | 기본값 | 설명 |
| --- | --- | --- | --- | --- |
| SOURCE_ARTIFACT_ID | VARCHAR2(20 CHAR) | N |  | 원천 파일 ID |
| DATA_KIND_CD | VARCHAR2(20 CHAR) | N |  | 데이터 종류 코드 |
| USAGE_NO | NUMBER(10) | N |  | 판정 순번 |
| LOAD_STATE_CD | VARCHAR2(20 CHAR) | N |  | 적재 검증 상태 코드 |
| DATA_USAGE_CD | VARCHAR2(20 CHAR) | N |  | 서비스 사용 상태 코드 |
| USAGE_REASON | VARCHAR2(1000 CHAR) | N |  | 사용 결정 사유 |
| USAGE_COND | VARCHAR2(1000 CHAR) | Y |  | 사용 적용 조건 |
| VERIFIED_ON | VARCHAR2(8 BYTE) | Y |  | 적재 검증 일자 |
| VERIFIED_ROW_COUNT | NUMBER(19) | Y |  | 검증 행 수 |
| VERIFY_EVD | VARCHAR2(1000 CHAR) | Y |  | 적재 검증 근거 |
| CREATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 등록 일시 |
| CREATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 등록자 ID |
| UPDATE_DATE | TIMESTAMP(6) WITH TIME ZONE | N | SYSTIMESTAMP | 수정 일시 |
| UPDATE_USER_ID | VARCHAR2(50 CHAR) | N |  | 수정자 ID |

| 제약조건 | 유형 | 컬럼 순서 |
| --- | --- | --- |
| PK_TCA_DATA_USAGE | P | SOURCE_ARTIFACT_ID, DATA_KIND_CD, USAGE_NO |

| 인덱스 | 유형 | 유일성 | 상태 | 컬럼 순서 |
| --- | --- | --- | --- | --- |
| PK_TCA_DATA_USAGE | NORMAL | UNIQUE | VALID | SOURCE_ARTIFACT_ID, DATA_KIND_CD, USAGE_NO |
