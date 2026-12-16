# 업무 개체 및 테이블 설계

> 2026-12-15 주의: 이 문서의 테이블·컬럼 이름은 설계 당시 이름이 섞여 있다 (예: `TCA_CUSTOMS_TERRITORY`→`TCA_TERRITORY`, `TCA_DOCUMENT`→`TCA_DOC`, `TCA_HS_CODE`→`TCA_HS_CD`, `TCA_CLASSIFICATION_DECISION*`→`TCA_CLSF_DCSN*`). 현행 이름은 [테이블 정의서](05_TABLE_SPECIFICATION.md)와 [실제 스키마](08_ORACLE_A2_LIVE_SCHEMA.md)를 따른다. 설계 의도 기록이라 본문 이름은 바꾸지 않았다.

> 본문의 문서 판본 설계 및 SQL 예시는 이관 전 기록이다. 현재 문서 구조와 조회 기준은 [Oracle ERD](03_ERD_PHYSICAL_DESIGN.md)와 [테이블 정의서](05_TABLE_SPECIFICATION.md)를 참조한다.

상태: **2026-12-11 Oracle 적용 완료** (1절의 조회 결과는 적용 전 상태) · 확인일 2026-12-11 · [원천 데이터](01_SOURCE_DATA_ANALYSIS.md) · [ERD·논리 관계](03_ERD_PHYSICAL_DESIGN.md) · [검색·근거 설계](04_RAG_GRAPHRAG_DESIGN.md) · [전체 테이블 명세](05_TABLE_SPECIFICATION.md)

## 1. 현재 Oracle 상태

`TRADE_COMPLIANCE_ASSISTANT` 스키마를 2026-12-11에 읽기 전용으로 조회했다 (Oracle 23.26.4.1.0).

| 항목 | 실제 DB | DDL 대조 |
|---|---|---|
| 테이블 | `TCA_` 31개, 모두 0행 | 일치 |
| 컬럼 | 431개 | 이름·NULL 여부 일치 |
| 제약 | PK 31, UNIQUE 21, CHECK 54, 물리 FK 0 | 일치, 모두 활성 |
| 인덱스 | 77개 모두 VALID | DDL의 조회 인덱스 누락 없음 |
| 시퀀스 | `SEQ_TCA_` 11개, 미사용 | 일치 |
| 한글 코멘트 | 테이블 31, 컬럼 431, 누락 0 | 코멘트 DDL과 일치 |
| 공통 관리 컬럼 | 31개 테이블 모두 4개, NOT NULL | 일치 |
| 원문·벡터 | CLOB 17개, `TCA_DOCUMENT_CHUNK.EMBEDDING VECTOR(1536, FLOAT32)` | 일치 |
| 이전 `TC_` 객체 | 활성 테이블·시퀀스·객체 0개 | 휴지통 잔여 추정: 삭제된 테이블 16개의 `BIN$` 제약 정보가 남아 있다 (휴지통 뷰 조회 권한이 없어 데이터 잔존은 미확인) |

참고: 현재 Oracle `simple` 소스는 삭제된 `TC_` 테이블을 조회하므로 실행할 수 없다.

같은 날 설계 확정 전에 다시 조회해 31개 테이블이 모두 0행이고 DDL과 차이가 없음을 확인했다.

## 2. 최종 구성

전체 **27개** = 기존 31 − 통합 제거 2 + 신규 3 − 그래프 전용 삭제 5 (2026-12-11).

| 구분 | 수 | 대상 |
|---|---:|---|
| Simple 핵심 | 18 | DATA_SOURCE, SOURCE_TERMS, SOURCE_ARTIFACT, COUNTRY, CUSTOMS_TERRITORY, HS_EDITION, HS_CODE, HS_CODE_EVIDENCE, TARIFF_ENTRY, TARIFF_COMPONENT, CLASSIFICATION_DECISION·ITEM·EVIDENCE, DOCUMENT, DOCUMENT_VERSION, DOC_VERSION_ARTIFACT, DOCUMENT_LOCATION, DOCUMENT_CHUNK |
| 전략물자·규제 후속 | 6 | STRATEGIC 3개, TRADE_MEASURE 3개 |
| 보류 | 3 | CUSTOMS_TERRITORY_COUNTRY, STANDARD_ITEM_NAME, STANDARD_ITEM_SPEC |
| 통합으로 제거 | 2 | SOURCE_RELEASE, TARIFF_EVIDENCE |
| 그래프 전용으로 삭제 | 5 | GRAPH 5개. 2026-12-11 삭제 (그래프는 Neo4j 적재 때 업무 테이블에서 만든다) |

후속·보류 테이블은 구조를 바꾸지 않는다. 설계 대상은 보유한 모든 국가·관세 영역이며, 검증은 한국 수입과 베트남 수출부터 한다.

### 기존 구조에 적용하는 방법

| 대상 | 방법 | 재생성 필요 |
|---|---|---|
| 신규 3개 테이블, 시퀀스 1개 | 생성 | - |
| SOURCE_ARTIFACT | 컬럼 7개 추가, `RELEASE_NO`와 기존 UNIQUE 제거, 새 UNIQUE·CHECK·인덱스 | 불필요 (ALTER) |
| TARIFF_ENTRY | 컬럼 14개 추가, `ENTRY_KEY`·`IDENTITY_STATE`와 관련 제약 제거, 세율 형태 CHECK 교체 | 불필요 (ALTER) |
| TARIFF_COMPONENT | 컬럼 2개 추가, 값 CHECK 교체 | 불필요 (ALTER) |
| SOURCE_RELEASE, TARIFF_EVIDENCE | 테이블 제거 | - |

추가만 하는 SQL(`10_proposed_migrate_add.sql`)과 삭제가 있는 SQL(`11_proposed_migrate_remove.sql`)을 나눴다. 10만 적용한 상태에서는 남아 있는 NOT NULL 컬럼 때문에 적재할 수 없으므로 둘을 이어서 적용한다.

### 통합 판단과 원천 추적 확인

| 통합 후보 | 확인한 것 | 결정 |
|---|---|---|
| SOURCE_TERMS → DATA_SOURCE | 같은 출처의 판정이 바뀔 수 있고 수집 당시 조건을 남겨야 한다 | 분리 유지 |
| TARIFF_COMPONENT → TARIFF_ENTRY | 구성 요소가 3개인 세율이 있다 | 분리 유지 |
| DOC_VERSION_ARTIFACT → DOCUMENT_VERSION | 한 판본에 HWP와 PDF가 함께 있다 | 분리 유지 |
| SOURCE_RELEASE → SOURCE_ARTIFACT | 공개본 컬럼을 파일에 옮긴다. `RELEASE_KEY`로 같은 공개본의 파일을 계속 묶고, `TERMS_NO`로 수집 당시 이용 조건을 가리킨다 | 통합 |
| TARIFF_EVIDENCE → TARIFF_ENTRY | 원천 셀 하나가 세율 한 행이다 (한국·11개 영역 모두 중복 0건) | 통합 |

통합 때 값이 가는 곳:

| 없어지는 컬럼 | 옮긴 곳 |
|---|---|
| SOURCE_RELEASE.RELEASE_NO | 없앰. 공개본은 (`DATA_SOURCE_ID`, `RELEASE_KEY`)로 식별 |
| SOURCE_RELEASE.FIRST_COLLECTED_AT | 같은 공개본 파일의 `COLLECTED_AT` 최솟값 |
| SOURCE_RELEASE.MANIFEST_HASH | 같은 공개본 파일의 `CONTENT_HASH`에서 계산 |
| TARIFF_EVIDENCE.RATE_RAW, ORIGIN_RAW, AGREEMENT_RAW | TARIFF_ENTRY.RATE_EXPRESSION, ORIGIN_CONDITION, AGREEMENT_LABEL |
| 그 밖의 TARIFF_EVIDENCE 컬럼 | TARIFF_ENTRY의 같은 이름 컬럼 (`USAGE_RAW` 포함) |

이력: 공개본이 새로 나오면 새 파일 행과 새 세율 행을 추가하고 이전 행을 지우지 않는다. 공개본 속성이 파일마다 어긋나지 않는지는 검증 SQL 10번으로 확인한다.

## 3. 기존 31개 테이블 비교표

모든 이름 앞에 `TCA_`가 붙는다. 기능 약어: 구성(구성품 분석), 판단(단일·복수 세번), 사례(결정 사례 검색), 코드(HS 후보), 세율(관세율), 근거(근거 제시·보류).

| # | 테이블 | 업무명 · 역할 | PK | 주요 관계 | 원천 | 사용 기능 | 분류 · 사유 |
|---|---|---|---|---|---|---|---|
| 1 | DATA_SOURCE | 데이터 출처 | DATA_SOURCE_ID | 파일·문서·결정의 부모 | 전체 | 근거 | **유지** |
| 2 | SOURCE_TERMS | 이용 조건 판정 이력 | DATA_SOURCE_ID, TERMS_NO | 출처 1:N | 직접 검토 | 근거 | **유지**. 판정 이력과 수집 당시 조건을 보존 |
| 3 | SOURCE_RELEASE | 공개본 묶음 | DATA_SOURCE_ID, RELEASE_NO | 출처 1:N, 파일의 부모 | 전체 | 근거 | **통합** → 4. 이용 조건 순번을 함께 옮김 |
| 4 | SOURCE_ARTIFACT | 원천 파일·응답 | SOURCE_ARTIFACT_ID | 출처 N:1, ZIP 자기 참조 | 전체 | 근거 | **변경**. 공개본 속성과 이용 조건 순번을 흡수 |
| 5 | COUNTRY | 국가 | COUNTRY_CODE | 세율의 원산지·수입국 | D04 | 세율 | **유지** |
| 6 | CUSTOMS_TERRITORY | 관세 영역(관할) | CUSTOMS_TERRITORY_ID | 판본·세율·결정의 관할 | D03·D04 | 세율·사례 | **유지**. 한국과 해외 분류를 구분하는 축 |
| 7 | CUSTOMS_TERRITORY_COUNTRY | 영역 구성국·기간 | CUSTOMS_TERRITORY_ID, COUNTRY_CODE, EFFECTIVE_FROM | 영역 N:M 국가 | 미확보 | 세율(EU) | **보류**. 구성국 공식 원천 확보 후 |
| 8 | HS_EDITION | 품목표 판본 | HS_EDITION_ID | 영역 N:1, 코드의 부모 | D01·D04 | 코드·세율 | **유지** |
| 9 | HS_CODE | 판본별 품목 코드 | HS_EDITION_ID, HS_CODE | 판본 식별, 상위 코드 | D01·D02·D07 | 코드 | **유지** |
| 10 | HS_CODE_EVIDENCE | 코드 원천 위치 | 코드 PK, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO | 코드 1:N | D01·D02·D07 | 코드·근거 | **유지**. 한 코드의 품명이 여러 원천에 있고 파생(D07)을 구분해야 함 |
| 11 | STANDARD_ITEM_NAME | 표준품명 | HS_EDITION_ID, HS_CODE, ITEM_NAME_NO | 코드 1:N | D05 | 코드 보강 | **보류**. D01·D02 품명 검색의 부족이 확인되면 적재 |
| 12 | STANDARD_ITEM_SPEC | 표준품명 규격 | 11의 PK, 파일 위치 | 11의 1:N | D05 | 코드 보강 | **보류** |
| 13 | TARIFF_ENTRY | 관세율 | TARIFF_ENTRY_ID | 영역·국가·코드 참조 | D03·D04 | 세율 | **변경**. 원천 셀 위치와 원문 값을 흡수하고 HS6·결합 방식·기준 가격 추가 |
| 14 | TARIFF_COMPONENT | 세율 구성 요소 | TARIFF_ENTRY_ID, COMPONENT_NO | 13의 1:N | D03·D04 | 세율 | **변경**. 단위·통화가 없는 원천을 담도록 종량 제약 완화 |
| 15 | TARIFF_EVIDENCE | 세율 원천 셀 | 13의 PK, 파일·시트·행·열 | 13의 1:N | D03·D04 | 근거 | **통합** → 13. 원천 셀 하나가 세율 한 행 |
| 16 | STRATEGIC_CONTROL | 전략물자 통제번호 | STRATEGIC_CONTROL_ID | 17의 부모 | D09 | 보조 | **후속** |
| 17 | STRATEGIC_LINK | 코드–통제번호 | 코드 PK, STRATEGIC_CONTROL_ID | N:M | D09 | 보조 | **후속** |
| 18 | STRATEGIC_LINK_EVIDENCE | 연계 원천 행 | 17의 PK, 파일 위치 | 17의 1:N | D09 | 보조 | **후속** |
| 19 | TRADE_MEASURE | 무역규제 조치 | TRADE_MEASURE_ID | 출처 N:1 | D10·D11 | 보조 | **후속** |
| 20 | TRADE_MEASURE_TARGET | 조치 대상 | TRADE_MEASURE_ID, TARGET_NO | 19의 1:N | D10·D11 | 보조 | **후속** |
| 21 | TRADE_MEASURE_EVIDENCE | 조치 원천 행 | 19의 PK, 파일 위치 | 19의 1:N | D10·D11 | 보조 | **후속** |
| 22 | DOCUMENT | 원문 문서 | DOCUMENT_ID | 출처 N:1 | 고시·법령 | 사례·근거 | **유지** |
| 23 | DOCUMENT_VERSION | 문서 판본·전문 | DOCUMENT_ID, VERSION_NO | 문서 식별 | 고시·법령 | 사례·근거 | **유지** |
| 24 | DOC_VERSION_ARTIFACT | 판본–파일 매핑 | DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID | N:M | 고시·법령 | 근거 | **유지**. 한 판본에 첨부가 여러 개 |
| 25 | DOCUMENT_LOCATION | 페이지·조문·섹션 | DOCUMENT_ID, VERSION_NO, LOCATION_NO | 판본 식별 | 고시·법령 | 근거 | **유지** |
| 26 | DOCUMENT_CHUNK | 청크·임베딩 | DOCUMENT_ID, VERSION_NO, CHUNK_POLICY_KEY, CHUNK_NO | 판본 식별, 위치 참조 | 고시·법령 | 사례·근거 | **유지** |
| 27 | GRAPH_ENTITY | 그래프 개체 | GRAPH_ENTITY_ID | 업무 개체 참조 | 파생 | GraphRAG | **삭제** (2026-12-11) |
| 28 | GRAPH_RELATION | 그래프 관계 | GRAPH_RELATION_ID | 개체 2개 참조 | 파생 | GraphRAG | **삭제** (2026-12-11) |
| 29 | GRAPH_EVIDENCE_SOURCE | 그래프 근거 위치 | GRAPH_EVIDENCE_SOURCE_ID | 청크 또는 파일 | 파생 | GraphRAG | **삭제** (2026-12-11) |
| 30 | GRAPH_ENTITY_EVIDENCE | 개체 근거 | GRAPH_ENTITY_ID, GRAPH_EVIDENCE_SOURCE_ID | N:M | 파생 | GraphRAG | **삭제** (2026-12-11) |
| 31 | GRAPH_RELATION_EVIDENCE | 관계 근거 | GRAPH_RELATION_ID, GRAPH_EVIDENCE_SOURCE_ID | N:M | 파생 | GraphRAG | **삭제** (2026-12-11) |

## 4. 신규 개체: 품목분류 결정

| 테이블 | 업무명 | 한 행의 의미 | PK |
|---|---|---|---|
| TCA_CLASSIFICATION_DECISION | 품목분류 결정 정보 | 결정 대상 물품 1개 (분리 전이면 연번 1개) | CLASSIFICATION_DECISION_ID |
| TCA_CLASSIFICATION_DECISION_ITEM | 결정 구성품별 세번 | 물품 전체 또는 구성품의 번호 1개 | CLASSIFICATION_DECISION_ID, ITEM_NO |
| TCA_CLASSIFICATION_DECISION_EVIDENCE | 결정 원문 근거 | 결정(또는 상세 1행)과 원문 위치의 연결 | CLASSIFICATION_DECISION_ID, EVIDENCE_NO |

전체 컬럼·제약은 [명세](05_TABLE_SPECIFICATION.md)에 있다.

### 4.1 식별 단위: 고시 연번과 대상 물품

| 상황 | NOTICE_ENTRY_NO | GOODS_NO | GOODS_UNIT_CODE |
|---|---|---|---|
| 연번에 물품이 1개 | 연번 | 1 | GOODS |
| 연번에 물품이 여러 개 (예: 연번 681의 13건) | 같은 연번 | 1, 2, … | GOODS |
| 물품 분리를 아직 확인하지 않음 | 연번 | 0 | ENTRY_UNSPLIT |

`DECISION_KEY`는 원천 안의 식별 문자열이며 (`DATA_SOURCE_ID`, `DECISION_KEY`)가 UNIQUE다. 고시번호는 여러 연번이 공유하므로 식별자로 쓰지 않는다.

### 4.2 상세 행: 전체·구성품·대안·변경 전후

- `CODE_ROLE_CODE`: `PREVIOUS`(변경 전) / `DECIDED`(결정). 두 번호를 섞어 세지 않는다.
- `COMPONENT_NO`: 0은 물품 전체(`WHOLE`), 1 이상은 구성품(`COMPONENT`).
- `ALTERNATIVE_NO`: 같은 구성품의 조건별 대안 번호. 대안을 복수 구성품으로 세지 않는다.

| 원문 상황 | HEADING_RESULT_CODE | 상세 행 |
|---|---|---|
| 세트 전체를 한 호로 분류 | SINGLE | 전체 1행. 원문이 본질적 특성 구성품을 밝히면 구성품 행과 `ROLE_CODE` 추가 |
| 구성품마다 다른 호로 분류 | MULTIPLE | 구성품마다 1행 |
| 확인하지 않음 | UNVERIFIED | 원문 번호만 보존 |

`SINGLE`·`MULTIPLE`은 `REVIEW_STATE = VERIFIED`일 때만 저장할 수 있다 (CHECK 제약). 번호 개수로 추정한 값이 확정처럼 저장되지 않게 한다.

### 4.3 과거·현행 세번과 결정 이력

- `HS_CODE_RAW`·`CODE_BASIS_RAW`는 결정 당시의 표기다.
- `HS_EDITION_ID`·`HS_CODE`는 현행 품목표에 같은 번호가 있을 때(`CURRENT_MATCH_CODE = EXACT`)만 채운다.
- 삭제·재변경된 결정은 `DECISION_STATUS_CODE`(`REPLACED`/`DELETED`), `STATUS_CHANGED_ON`, `SUCCESSOR_ENTRY_RAW`로 남긴다. 후속이 둘인 사례(연번 46 → 61·65)가 있어 후속 결정 ID 컬럼 하나로 만들지 않았다.

### 4.4 근거

`ITEM_NO`가 NULL이면 결정 전체의 근거, 값이 있으면 그 구성품의 근거다. 근거는 문서 판본의 위치를 가리키므로 파일과 쪽까지 되짚을 수 있다. 적용한 통칙·주는 `EVIDENCE_ROLE = APPLIED_RULE`로 연결한다.

### 4.5 실제 데이터 매핑 (연번 193)

| 별표의 값 | 저장 위치 |
|---|---|
| 연번 193, 물품 1개 | DECISION.NOTICE_ENTRY_NO=193, GOODS_NO=1 |
| 제2015-14호 (2015.4.21) | DECISION.DECISION_REF_NO, PUBLISHED_ON·EFFECTIVE_FROM |
| Used Homecar | DECISION.ITEM_NAME |
| 중고 픽업트럭 위에 트럭캠퍼를 적재·고정한 형태 | DECISION.GOODS_DESCRIPTION |
| 2015년 제3회 관세품목분류위원회 결정사항 | DECISION.MEETING_LABEL (회의 날짜가 없어 DECIDED_ON은 NULL) |
| 변경사유, 적용일 단서 | DECISION.DECISION_REASON, APPLY_RULE_TEXT |
| 변경 전 8703.24-1020 | ITEM 1: PREVIOUS, WHOLE, COMPONENT_NO 0 |
| 변경 후 ① 픽업트럭 8704.31-1020 | ITEM 2: DECIDED, COMPONENT, COMPONENT_NO 1 |
| 변경 후 ② 트럭캠퍼 8708.99-9000 | ITEM 3: DECIDED, COMPONENT, COMPONENT_NO 2 |
| 결론 | GOODS_FORM_CODE=COMPOSITE, HEADING_RESULT_CODE=MULTIPLE, REVIEW_STATE=VERIFIED |
| 별표 PDF의 해당 위치 | EVIDENCE → DOCUMENT_LOCATION |

연번 475의 하의처럼 "6104.62 또는 6108.91"이면 `COMPONENT_NO`가 같은 두 행(`ALTERNATIVE_NO` 1, 2)에 `CONDITION_TEXT`를 둔다.

성분·재질·용도·포장은 채워진 비율이 낮아 별도 컬럼을 만들지 않고 설명 원문에 둔다.

## 5. 관세율 모델

| 구분 | 저장 |
|---|---|
| HS 6자리 | `TARIFF_ENTRY.HS6_CODE` (필수, 6자리 숫자) |
| 국가별 세번 | `NATIONAL_CODE_RAW` (필수, 원문). 판본이 확인되면 `HS_EDITION_ID`·`HS_CODE` |
| 관세 영역·원산지·적용기간 | 수입 관세 영역(필수), 원산지 국가·영역, `EFFECTIVE_FROM`·`EFFECTIVE_TO_EXCL`, 원문 `BASIS_RAW` |
| 원문 | `RATE_EXPRESSION` (필수) |
| 세율 형태 | `RATE_FORM_CODE`: AD_VALOREM, SPECIFIC, COMPOUND, CONDITIONAL, OTHER, UNVERIFIED |
| 결합 방식 | `COMBINE_RULE_CODE`: SINGLE, SUM, HIGHER_OF, LOWER_OF, CONDITIONAL, UNVERIFIED |
| 구성 요소 | `TARIFF_COMPONENT`, `COMPONENT_NO`로 개수 제한 없음. 조건은 `CONDITION_TEXT` |
| 원천 근거 | 파일·시트·행·열 (UNIQUE) |

구성 요소의 필수 값:

| COMPONENT_KIND | 필수 | 비워야 하는 값 |
|---|---|---|
| AD_VALOREM | 세율(%) | 금액, 통화, 단위, 기준 수량, 단위 명시 여부 |
| SPECIFIC, `UNIT_BASIS_CODE = STATED` | 금액, 통화, 수량 단위, 기준 수량 | 세율(%) |
| SPECIFIC, `UNIT_BASIS_CODE = UNSTATED` | 금액 | 세율(%). 통화·단위는 원천에 있을 때만 |
| OTHER | 원문 표현 | 수치 전부 |

기존 제약은 종량 요소에 통화·단위·기준 수량을 항상 요구해, 단위 열이 없는 한국 혼합 세율 942행을 저장할 수 없었다.

| 실제 값 | 저장 |
|---|---|
| 한국: 종가율 + 단위당 세액 (942행) | COMPOUND, 결합 UNVERIFIED, 요소 2개 (AD_VALOREM + SPECIFIC·UNSTATED) |
| 한국: 종가율 + 기준 가격 (40행) | 종가 요소 + `BASE_PRICE_AMOUNT` |
| 미국 `13.5¢/kg + 6.3% + 1.9¢/article` | COMPOUND, SUM, 요소 3개 |
| 대만 `NT$11.3/KGM or 15% whichever is higher` | CONDITIONAL, HIGHER_OF, 요소 2개 |
| 해석하지 못한 문자열 | UNVERIFIED 또는 OTHER, 원문만 |

새 CHECK 식은 위 사례를 포함한 24개 값으로 Oracle에서 `SELECT ... FROM DUAL`로 평가해 허용·거부가 의도와 같음을 확인했다. 테이블에 적용한 것은 아니다.
