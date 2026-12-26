# 한국 수입 품목분류·관세율 Oracle 논리 관계 정의서

> **2026-12-26:** 수입 요건·데이터 사용 정책 테이블의 관계 8개는 [ERD 문서의 추가 관계](Oracle_ERD_물리구조.md#2026-12-26-추가-논리-관계)에 있어요. 아래 88개에는 들어 있지 않아요.

> 컬럼 순서 표준화 후에도 현행 복합 참조 57개의 정의는 유지됐어요. [실물 검증 결과](../06_작업이력/DB_백업_검증/20261214_Oracle_컬럼순서_표준화_결과.md)

> A-2 전환 후의 복합 참조 57개와 검증 결과는 [현행 논리 관계](Oracle_현행_스키마.md#logical-relationships)를 참조해요. 아래 단일 영역 및 판본 키는 전환 전 이력이에요.

2026-12-14 현재 아래 기존 관계 56개와 공통코드 관계 1개의 고아 참조는 모두 0건이에요. [실물 카탈로그 및 관계별 결과](../06_작업이력/DB_백업_검증/20261214_TCA_ORACLE_CATALOG.json)

[이중 청킹 이관 결과](../06_작업이력/마이그레이션/Oracle_이중청킹_이관결과.md)

`TCA_DOC_CHUNK`의 PK는 `(DOC_ID, PAGE_NO, CHUNK_NO)`이며 기존 의미 청크는 `TCA_DOC_SEM_CHUNK`의 `(DOC_ID, SEM_CHUNK_NO)`를 사용해요. [청크 PK 이관 결과](../06_작업이력/구조개선/Oracle_청크PK_단순화_결과.md)

현행 기간 컬럼은 `VALID_START_DATE`·`VALID_END_DATE`이며 `YYYYMMDD` 문자열로 양쪽 경계를 포함해요. 종료일 기본값은 `99991231`이에요. 시작일 미확인은 NULL이며, 기존 관세 원천에서 의미가 불명확한 종료일 NULL은 보존해요.

현재 업무 스키마의 물리 FK는 0개예요. 아래 표는 Oracle의 전환 전 카탈로그를 보존한 기록이며, 컬럼은 POSITION 순서예요.

| 이전 제약조건명 | 자식 테이블 | 자식 컬럼 순서 | 부모 테이블 | 부모 컬럼 순서 | 업무 의미 | 제거 전 고아 |
| --- | --- | --- | --- | --- | --- | --- |
| FK_TCA_CLSF_DCSN_EVD_DCSN | TCA_CLSF_DCSN_EVD | CLSF_DCSN_ID | TCA_CLSF_DCSN | CLSF_DCSN_ID | 품목분류 결정의 근거 | 0 |
| FK_TCA_CLSF_DCSN_EVD_ITEM | TCA_CLSF_DCSN_EVD | CLSF_DCSN_ID, ITEM_NO | TCA_CLSF_DCSN_ITEM | CLSF_DCSN_ID, ITEM_NO | 품목분류 구성품 근거. ITEM_NO가 없으면 결정 전체 | 0 |
| FK_TCA_CLSF_DCSN_EVD_LOC | TCA_CLSF_DCSN_EVD | DOC_ID, LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 인용된 페이지 또는 조문 | 0 |
| FK_TCA_DOC_SOURCE | TCA_DOC | DATA_SOURCE_ID | TCA_DATA_SOURCE | DATA_SOURCE_ID | 문서를 제공한 출처 | 0 |
| FK_TCA_DOC_ARTIFACT_DOC | TCA_DOC_ARTIFACT | DOC_ID | TCA_DOC | DOC_ID | 문서에 연결된 원문 파일 | 0 |
| FK_TCA_DOC_ARTIFACT_SOURCE | TCA_DOC_ARTIFACT | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 연결에 사용된 원본 파일 또는 응답 | 0 |
| FK_TCA_DOC_CHUNK_FIRST | TCA_DOC_CHUNK | DOC_ID, FIRST_LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 청크 시작의 원문 위치 | 0 |
| FK_TCA_DOC_CHUNK_LAST | TCA_DOC_CHUNK | DOC_ID, LAST_LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 청크 끝의 원문 위치 | 0 |
| FK_TCA_DOC_LOC_ARTIFACT | TCA_DOC_LOC | DOC_ID, SOURCE_ARTIFACT_ID | TCA_DOC_ARTIFACT | DOC_ID, SOURCE_ARTIFACT_ID | 해당 문서에서 위치가 참조하는 원문 파일 | 0 |
| FK_TCA_DOC_LOC_PARENT | TCA_DOC_LOC | DOC_ID, PARENT_LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 동일 문서의 상위 페이지 또는 조문 | 0 |

## 현재 논리 관계

선택 참조는 구성 컬럼 중 NULL이 있으면 고아 검증에서 제외했어요. 식별 관계는 자식 PK에서 부모 키가 차지하는 위치를 표시해요. N:M의 두 번째 부모는 PK 뒤쪽에 있을 수 있어요. 참조 조건에 필요한 인덱스는 실제 조회량과 실행 계획을 확인한 뒤 결정해요.

| 관계 | 자식 | 자식 컬럼 | 부모 | 부모 PK | 유형 | 필수성 | 타입/길이 | 자식 선두 인덱스 | 고아 | 업무 의미 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| L01 | TCA_CLSF_DCSN | CUSTOMS_TERRITORY_KIND_CD, CUSTOMS_TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 비식별 | 필수 | 일치 | IDX_TCA_CLSF_DCSN_A2_TERRITORY | 0 | 결정 관할 |
| L02 | TCA_CLSF_DCSN | DATA_SOURCE_ID | TCA_DATA_SOURCE | DATA_SOURCE_ID | 비식별 | 필수 | 일치 | IDX_TCA_CLSF_DCSN_ENTRY_NO, UK_TCA_CLSF_DCSN_KEY | 0 | 결정의 출처 |
| L03 | TCA_CLSF_DCSN_EVD | CLSF_DCSN_ID | TCA_CLSF_DCSN | CLSF_DCSN_ID | 식별 · 선두 승계 | 필수 | 일치 | IDX_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_ITEM_NO, PK_TCA_CLSF_DCSN_EVD, UK_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_DOC_ID_LOC_NO_EVD_ROLE_ITEM_NO | 0 | 품목분류 결정의 근거 |
| L04 | TCA_CLSF_DCSN_EVD | CLSF_DCSN_ID, ITEM_NO | TCA_CLSF_DCSN_ITEM | CLSF_DCSN_ID, ITEM_NO | 비식별 | 선택 가능 | 일치 | IDX_TCA_CLSF_DCSN_EVD_CLSF_DCSN_ID_ITEM_NO | 0 | 품목분류 구성품 근거. ITEM_NO가 없으면 결정 전체 |
| L05 | TCA_CLSF_DCSN_EVD | DOC_ID, LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 비식별 | 필수 | 일치 | IDX_TCA_CLSF_DCSN_EVD_DOC_ID_LOC_NO | 0 | 인용된 페이지 또는 조문 |
| L06 | TCA_CLSF_DCSN_ITEM | CLSF_DCSN_ID | TCA_CLSF_DCSN | CLSF_DCSN_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_CLSF_DCSN_ITEM, UK_TCA_CLSF_DCSN_ITEM_PART | 0 | 결정의 상세 |
| L07 | TCA_CLSF_DCSN_ITEM | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | 비식별 | 선택 가능 | 일치 | IDX_TCA_CLSF_DCSN_ITEM_A2_HS | 0 | 현행에 같은 번호가 있을 때 |
| L08 | TCA_REL_TERRITORY_COUNTRY | COUNTRY_CD | TCA_COUNTRY | COUNTRY_CD | 식별 · PK 일부 | 필수 | 일치 | IDX_TCA_REL_CUSTOMS_TERRITORY_COUNTRY_COUNTRY_CD_CUSTOMS_TERRITORY_ID, IDX_TCA_REL_TERRITORY_COUNTRY_COUNTRY | 0 | 부모에 종속된 관측 또는 구성 |
| L09 | TCA_REL_TERRITORY_COUNTRY | TERRITORY_KIND_CD, TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_REL_TERRITORY_COUNTRY | 0 | 부모에 종속된 관측 또는 구성 |
| L10 | TCA_DOC | DATA_SOURCE_ID | TCA_DATA_SOURCE | DATA_SOURCE_ID | 비식별 | 필수 | 일치 | IDX_TCA_DOC_DATA_SOURCE_ID_DOC_KEY_EFFECTIVE_FROM_EFFECTIVE_TO_EXCL | 0 | 문서를 제공한 출처 |
| L11 | TCA_DOC_ARTIFACT | DOC_ID | TCA_DOC | DOC_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_DOC_ARTIFACT | 0 | 문서에 연결된 원문 파일 |
| L12 | TCA_DOC_ARTIFACT | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 식별 · PK 일부 | 필수 | 일치 | IDX_TCA_DOC_ARTIFACT_SOURCE_ARTIFACT_ID_DOC_ID | 0 | 연결에 사용된 원본 파일 또는 응답 |
| L13 | TCA_DOC_SEM_CHUNK | DOC_ID | TCA_DOC | DOC_ID | 식별 · 선두 승계 | 필수 | 일치 | IDX_TCA_DOC_SEM_CHUNK_DOC_ID_FIRST_LOC_NO, IDX_TCA_DOC_SEM_CHUNK_DOC_ID_LAST_LOC_NO, PK_TCA_DOC_SEM_CHUNK | 0 | 문서에 속한 검색 청크 |
| L14 | TCA_DOC_SEM_CHUNK | DOC_ID, FIRST_LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 비식별 | 필수 | 일치 | IDX_TCA_DOC_SEM_CHUNK_DOC_ID_FIRST_LOC_NO | 0 | 청크 시작의 원문 위치 |
| L15 | TCA_DOC_SEM_CHUNK | DOC_ID, LAST_LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 비식별 | 필수 | 일치 | IDX_TCA_DOC_SEM_CHUNK_DOC_ID_LAST_LOC_NO | 0 | 청크 끝의 원문 위치 |
| L16 | TCA_DOC_LOC | DOC_ID | TCA_DOC | DOC_ID | 식별 · 선두 승계 | 필수 | 일치 | IDX_TCA_DOC_LOC_DOC_ID_PARENT_LOC_NO, IDX_TCA_DOC_LOC_DOC_ID_SOURCE_ARTIFACT_ID, PK_TCA_DOC_LOC | 0 | 문서에 속한 페이지 또는 조문 |
| L17 | TCA_DOC_LOC | DOC_ID, PARENT_LOC_NO | TCA_DOC_LOC | DOC_ID, LOC_NO | 비식별 | 선택 가능 | 일치 | IDX_TCA_DOC_LOC_DOC_ID_PARENT_LOC_NO | 0 | 동일 문서의 상위 페이지 또는 조문 |
| L18 | TCA_DOC_LOC | DOC_ID, SOURCE_ARTIFACT_ID | TCA_DOC_ARTIFACT | DOC_ID, SOURCE_ARTIFACT_ID | 비식별 | 필수 | 일치 | IDX_TCA_DOC_LOC_DOC_ID_SOURCE_ARTIFACT_ID | 0 | 해당 문서에서 위치가 참조하는 원문 파일 |
| L19 | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID | TCA_HS_EDITION | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID | 식별 · 선두 승계 | 필수 | 일치 | IDX_TCA_HS_CD_A2_PARENT, PK_TCA_HS_CD | 0 | 부모에 종속된 관측 또는 구성 |
| L20 | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, PARENT_HS_CD | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | 비식별 | 선택 가능 | 일치 | IDX_TCA_HS_CD_A2_PARENT | 0 | 같은 판본 내 상위 품목 코드 |
| L21 | TCA_HS_CD_EVD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_HS_CD_EVD | 0 | 부모에 종속된 관측 또는 구성 |
| L22 | TCA_HS_CD_EVD | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 식별 · PK 일부 | 필수 | 일치 | IDX_TCA_HS_CD_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | 0 | 부모에 종속된 관측 또는 구성 |
| L23 | TCA_HS_EDITION | TERRITORY_KIND_CD, TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 비식별 | 선택 가능 | 일치 | PK_TCA_HS_EDITION, UK_TCA_HS_EDITION_SCOPE | 0 | 국가별 세번 또는 HSK 적용 관할 |
| L24 | TCA_SOURCE_ARTIFACT | CONTAINER_SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 비식별 | 선택 가능 | 일치 | IDX_TCA_SOURCE_ARTIFACT_CONTAINER_SOURCE_ARTIFACT_ID | 0 | ZIP 보관 컨테이너 |
| L25 | TCA_SOURCE_ARTIFACT | DATA_SOURCE_ID | TCA_DATA_SOURCE | DATA_SOURCE_ID | 비식별 | 필수 | 일치 | IDX_TCA_SOURCE_ARTIFACT_TERMS, UK_TCA_SOURCE_ARTIFACT_RELEASE_SLOT | 0 | 파일의 출처 |
| L26 | TCA_SOURCE_ARTIFACT | DATA_SOURCE_ID, TERMS_NO | TCA_SOURCE_TERMS | DATA_SOURCE_ID, TERMS_NO | 비식별 | 필수 | 일치 | IDX_TCA_SOURCE_ARTIFACT_TERMS | 0 | 수집 당시 이용 조건 |
| L27 | TCA_SOURCE_TERMS | DATA_SOURCE_ID | TCA_DATA_SOURCE | DATA_SOURCE_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_SOURCE_TERMS | 0 | 부모에 종속된 관측 또는 구성 |
| L28 | TCA_STANDARD_ITEM_NM | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_STANDARD_ITEM_NM | 0 | 부모에 종속된 관측 또는 구성 |
| L29 | TCA_STANDARD_ITEM_SPEC | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, ITEM_NM_NO | TCA_STANDARD_ITEM_NM | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, ITEM_NM_NO | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_STANDARD_ITEM_SPEC | 0 | 부모에 종속된 관측 또는 구성 |
| L30 | TCA_STANDARD_ITEM_SPEC | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 식별 · PK 일부 | 필수 | 일치 | IDX_TCA_STANDARD_ITEM_SPEC_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | 0 | 부모에 종속된 관측 또는 구성 |
| L31 | TCA_STRATEGIC_LINK | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_STRATEGIC_LINK | 0 | 부모에 종속된 관측 또는 구성 |
| L32 | TCA_STRATEGIC_LINK | STRATEGIC_CONTROL_ID | TCA_STRATEGIC_CONTROL | STRATEGIC_CONTROL_ID | 식별 · PK 일부 | 필수 | 일치 | IDX_TCA_STRATEGIC_LINK_STRATEGIC_CONTROL_ID_HS_EDITION_ID_HS_CD | 0 | 부모에 종속된 관측 또는 구성 |
| L33 | TCA_STRATEGIC_LINK_EVD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID | TCA_STRATEGIC_LINK | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_STRATEGIC_LINK_EVD | 0 | 부모에 종속된 관측 또는 구성 |
| L34 | TCA_STRATEGIC_LINK_EVD | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 식별 · PK 일부 | 필수 | 일치 | IDX_TCA_STRATEGIC_LINK_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | 0 | 부모에 종속된 관측 또는 구성 |
| L35 | TCA_TARIFF_COMPONENT | TARIFF_ENTRY_ID | TCA_TARIFF_ENTRY | TARIFF_ENTRY_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_TARIFF_COMPONENT | 0 | 부모에 종속된 관측 또는 구성 |
| L36 | TCA_TARIFF_ENTRY | EXPORT_COUNTRY_CD | TCA_COUNTRY | COUNTRY_CD | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 원천에 명시된 수출국 |
| L37 | TCA_TARIFF_ENTRY | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | TCA_HS_CD | TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD | 비식별 | 선택 가능 | 일치 | IDX_TCA_TARIFF_ENTRY_A2_HS | 0 | 판본 확인 후 국내외 코드 연결 |
| L38 | TCA_TARIFF_ENTRY | IMPORT_COUNTRY_CD | TCA_COUNTRY | COUNTRY_CD | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 원천에 명시된 수입국 |
| L39 | TCA_TARIFF_ENTRY | IMPORT_CUSTOMS_TERRITORY_KIND_CD, IMPORT_CUSTOMS_TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 비식별 | 필수 | 일치 | IDX_TCA_TARIFF_ENTRY_A2_IMPORT_HS6, IDX_TCA_TARIFF_ENTRY_A2_IMPORT_RAW | 0 | 수입 관세 영역 |
| L40 | TCA_TARIFF_ENTRY | ORIGIN_COUNTRY_CD | TCA_COUNTRY | COUNTRY_CD | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 확인된 단일 원산지 국가 |
| L41 | TCA_TARIFF_ENTRY | ORIGIN_CUSTOMS_TERRITORY_KIND_CD, ORIGIN_CUSTOMS_TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 확인된 단일 원산지 관세 영역 |
| L42 | TCA_TARIFF_ENTRY | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 비식별 | 필수 | 일치 | UK_TCA_TARIFF_ENTRY_SOURCE_CELL | 0 | 세율의 원천 셀 |
| L43 | TCA_TRADE_MEASURE | DATA_SOURCE_ID | TCA_DATA_SOURCE | DATA_SOURCE_ID | 비식별 | 필수 | 일치 | IDX_TCA_TRADE_MEASURE_DATA_SOURCE_ID_SOURCE_MEASURE_KEY, UK_TCA_TRADE_MEASURE_DATA_SOURCE_ID_MEASURE_KEY | 0 | 원천별 조치 동일성 범위 |
| L44 | TCA_TRADE_MEASURE | IMPOSING_COUNTRY_CD | TCA_COUNTRY | COUNTRY_CD | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 부과 국가 |
| L45 | TCA_TRADE_MEASURE | IMPOSING_CUSTOMS_TERRITORY_KIND_CD, IMPOSING_CUSTOMS_TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 비식별 | 선택 가능 | 일치 | IDX_TCA_TRADE_MEASURE_A2_IMPOSING | 0 | 부과 관세 영역 |
| L46 | TCA_TRADE_MEASURE_EVD | SOURCE_ARTIFACT_ID | TCA_SOURCE_ARTIFACT | SOURCE_ARTIFACT_ID | 식별 · PK 일부 | 필수 | 일치 | UK_TCA_TRADE_MEASURE_EVD_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO | 0 | 부모에 종속된 관측 또는 구성 |
| L47 | TCA_TRADE_MEASURE_EVD | TRADE_MEASURE_ID | TCA_TRADE_MEASURE | TRADE_MEASURE_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_TRADE_MEASURE_EVD | 0 | 부모에 종속된 관측 또는 구성 |
| L48 | TCA_TRADE_MEASURE_TARGET | TARGET_COUNTRY_CD | TCA_COUNTRY | COUNTRY_CD | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 규제 대상 국가 |
| L49 | TCA_TRADE_MEASURE_TARGET | TARGET_CUSTOMS_TERRITORY_KIND_CD, TARGET_CUSTOMS_TERRITORY_ID | TCA_TERRITORY | TERRITORY_KIND_CD, TERRITORY_ID | 비식별 | 선택 가능 | 일치 | 선두 인덱스 없음 | 0 | 규제 대상 관세 영역 |
| L50 | TCA_TRADE_MEASURE_TARGET | TRADE_MEASURE_ID | TCA_TRADE_MEASURE | TRADE_MEASURE_ID | 식별 · 선두 승계 | 필수 | 일치 | PK_TCA_TRADE_MEASURE_TARGET, UK_TCA_TRADE_MEASURE_TARGET_SCOPE | 0 | 부모에 종속된 관측 또는 구성 |

적재 전 부모 존재 확인, 부모부터 적재, 적재 후 고아 검증 순으로 관리해요. 문서 근거의 연결은 결정 → 결정 근거 → 페이지·조문 → 문서 및 원문 파일로 추적해요. 청크의 최초·최종 위치는 각각 같은 문서의 위치를 참조해요. 청크는 여러 페이지에 걸칠 수 있어 위치 키를 PK에 강제하지 않아요. GraphRAG의 노드·관계는 안정 업무 키와 출처를 유지하는 별도 설계 검토 대상으로 둬요.

업무 규칙 CHECK도 제거했어요. 기간·코드·상태 검증은 후속 적재 및 애플리케이션 설계에서 관리해요. 원래 조건식은 [제약조건 정의서](Oracle_제약조건_정의서.md)에 있어요.


### 이중 청킹 신규 논리 관계

| 자식 | 참조 열 | 부모 |
|---|---|---|
| TCA_DOC_PAGE | DOC_ID | TCA_DOC |
| TCA_DOC_PAGE | DOC_ID, SOURCE_ARTIFACT_ID | TCA_DOC_ARTIFACT |
| TCA_DOC_CHUNK | DOC_ID, PAGE_NO | TCA_DOC_PAGE |
| TCA_REL_DOC_SEM_CHUNK_PAGE | DOC_ID, SEM_CHUNK_NO | TCA_DOC_SEM_CHUNK |
| TCA_REL_DOC_SEM_CHUNK_PAGE | DOC_ID, PAGE_NO | TCA_DOC_PAGE |

DOC_LOC → DOC_PAGE는 (DOC_ID, PAGE_NO) → (DOC_ID, PAGE_NO)의 비식별 선택 관계예요. PAGE_NO는 PAGE 위치에만 부여했고, 파일도 같은 행을 가리킴을 검증했어요. 역방향 탐색 인덱스는 `IDX_TCA_DOC_LOC_DOC_ID_PAGE_NO`다.

관계 키는 양쪽 부모 PK에 쌍별 REL_SEQ를 더해요. 적용일이 확인되어도 REL_SEQ를 바꾸지 않아요. 등록은 쌍별로 직렬화하고, 확정 기간 겹침을 검사해요.

### 공통코드

| 자식 | 참조 열 | 부모 | 부모 열 | 관계 |
|---|---|---|---|---|
| TCA_CMN_CD | CMN_CD_GRP_ID | TCA_CMN_CD_GRP | CMN_CD_GRP_ID | 1:N 식별, PK 선두 승계 |

양쪽 열은 `VARCHAR2(20 CHAR) NOT NULL`이에요. 상세 PK의 선두 열을 그룹별 조회에 사용해요. 물리 FK 없이 적재 시 그룹 존재 여부를 확인해요.

### 현행 전체 논리 관계 88개 (2026-12-15)

| 구분 | 개수 | 위치 | 고아 |
|---|---:|---|---:|
| 테이블 간 관계 L01~L56 + COMMON_CODE | 57 | [현행 논리 관계](Oracle_현행_스키마.md#logical-relationships) | 0 |
| 공통코드 참조 C01~C31 | 31 | 아래 표 | 0 |
| **합계** | **88** | | **0** |

이 문서 위쪽의 L 표와 단일 영역 키는 전환 전 이력이에요. 기존 57개와 신규 31개의 중복 검증: 신규 31개의 자식 컬럼이 기존 관계의 자식 컬럼과 겹치는 경우는 없고, 기존 관계 가운데 `TCA_CMN_CD` 를 부모로 하는 것은 상세→그룹 1건뿐이에요. 31개 자식 컬럼과 부모 그룹은 서로 중복이 없어요.

부모는 `TCA_CMN_CD` PK `(CMN_CD_GRP_ID, CMN_CD)` 이고 그룹 ID 는 관계에 고정한 상수예요. 업무 테이블에 그룹 ID 컬럼은 없어요. NULL 은 검사하지 않아요 (C23·C30·C31). 물리 FK 와 업무 CHECK 는 만들지 않아요. 오늘 사용할 수 없는 코드를 쓰는 행은 0이에요.

| ID | 자식 테이블 | 자식 컬럼 | 부모 | 부모 컬럼 | 검사 행 | 고아 |
|---|---|---|---|---|---:|---:|
| C01 | TCA_TERRITORY | TERRITORY_KIND_CD | TCA_CMN_CD (그룹 `TERRITORY_KIND`) | CMN_CD | 13 | 0 |
| C02 | TCA_HS_EDITION | SCHEME_CD | TCA_CMN_CD (그룹 `HS_SCHEME`) | CMN_CD | 13 | 0 |
| C03 | TCA_HS_CD_EVD | EVD_KIND | TCA_CMN_CD (그룹 `HS_EVD_KIND`) | CMN_CD | 168,104 | 0 |
| C04 | TCA_CLSF_DCSN | DCSN_KIND_CD | TCA_CMN_CD (그룹 `CLSF_DCSN_KIND`) | CMN_CD | 685 | 0 |
| C05 | TCA_CLSF_DCSN | DCSN_STATUS_CD | TCA_CMN_CD (그룹 `CLSF_DCSN_STATUS`) | CMN_CD | 685 | 0 |
| C06 | TCA_CLSF_DCSN | GOODS_UNIT_CD | TCA_CMN_CD (그룹 `GOODS_UNIT`) | CMN_CD | 685 | 0 |
| C07 | TCA_CLSF_DCSN | GOODS_FORM_CD | TCA_CMN_CD (그룹 `GOODS_FORM`) | CMN_CD | 685 | 0 |
| C08 | TCA_CLSF_DCSN | HEADING_RESULT_CD | TCA_CMN_CD (그룹 `HEADING_RESULT`) | CMN_CD | 685 | 0 |
| C09 | TCA_CLSF_DCSN | REVIEW_STATE | TCA_CMN_CD (그룹 `CLSF_REVIEW_STATE`) | CMN_CD | 685 | 0 |
| C10 | TCA_CLSF_DCSN_EVD | EVD_ROLE | TCA_CMN_CD (그룹 `CLSF_EVD_ROLE`) | CMN_CD | 685 | 0 |
| C11 | TCA_CLSF_DCSN_ITEM | ITEM_SCOPE_CD | TCA_CMN_CD (그룹 `ITEM_SCOPE`) | CMN_CD | 1,586 | 0 |
| C12 | TCA_CLSF_DCSN_ITEM | CD_ROLE_CD | TCA_CMN_CD (그룹 `HS_CD_ROLE`) | CMN_CD | 1,586 | 0 |
| C13 | TCA_CLSF_DCSN_ITEM | CURRENT_MATCH_CD | TCA_CMN_CD (그룹 `HS_MATCH_RESULT`) | CMN_CD | 1,586 | 0 |
| C14 | TCA_DOC | DOC_KIND | TCA_CMN_CD (그룹 `DOC_KIND`) | CMN_CD | 2 | 0 |
| C15 | TCA_DOC | PROCESS_STATE | TCA_CMN_CD (그룹 `DOC_PROCESS_STATE`) | CMN_CD | 2 | 0 |
| C16 | TCA_DOC_ARTIFACT | ARTIFACT_ROLE | TCA_CMN_CD (그룹 `DOC_ARTIFACT_ROLE`) | CMN_CD | 2 | 0 |
| C17 | TCA_DOC_LOC | LOC_KIND | TCA_CMN_CD (그룹 `DOC_LOC_KIND`) | CMN_CD | 2,469 | 0 |
| C18 | TCA_SOURCE_ARTIFACT | FILE_FORMAT | TCA_CMN_CD (그룹 `FILE_FORMAT`) | CMN_CD | 22 | 0 |
| C19 | TCA_SOURCE_ARTIFACT | COLLECTION_METHOD | TCA_CMN_CD (그룹 `COLLECTION_METHOD`) | CMN_CD | 22 | 0 |
| C20 | TCA_SOURCE_ARTIFACT | REVIEW_STATE | TCA_CMN_CD (그룹 `SOURCE_REVIEW_STATE`) | CMN_CD | 22 | 0 |
| C21 | TCA_SOURCE_TERMS | DCSN_CD | TCA_CMN_CD (그룹 `TERMS_DCSN`) | CMN_CD | 11 | 0 |
| C22 | TCA_TARIFF_COMPONENT | COMPONENT_KIND | TCA_CMN_CD (그룹 `TARIFF_COMP_KIND`) | CMN_CD | 655,326 | 0 |
| C23 | TCA_TARIFF_COMPONENT | UNIT_BASIS_CD | TCA_CMN_CD (그룹 `UNIT_BASIS`) | CMN_CD | 3,765 | 0 |
| C24 | TCA_TARIFF_ENTRY | RATE_FORM_CD | TCA_CMN_CD (그룹 `RATE_FORM`) | CMN_CD | 674,545 | 0 |
| C25 | TCA_TARIFF_ENTRY | COMBINE_RULE_CD | TCA_CMN_CD (그룹 `COMBINE_RULE`) | CMN_CD | 674,545 | 0 |
| C26 | TCA_TARIFF_ENTRY | RATE_KIND_CD | TCA_CMN_CD (그룹 `TARIFF_RATE_KIND`) | CMN_CD | 674,545 | 0 |
| C27 | TCA_TRADE_MEASURE | DIRECTION_CD | TCA_CMN_CD (그룹 `TRADE_DIRECTION`) | CMN_CD | 395 | 0 |
| C28 | TCA_TRADE_MEASURE | MEASURE_TYPE_CD | TCA_CMN_CD (그룹 `MEASURE_TYPE`) | CMN_CD | 395 | 0 |
| C29 | TCA_STRATEGIC_CONTROL | CONTROL_SCHEME | TCA_CMN_CD (그룹 `CONTROL_SCHEME`) | CMN_CD | 1,336 | 0 |
| C30 | TCA_TARIFF_COMPONENT | CURRENCY_CD | TCA_CMN_CD (그룹 `CURRENCY`) | CMN_CD | 2,823 | 0 |
| C31 | TCA_TARIFF_ENTRY | USAGE_CD | TCA_CMN_CD (그룹 `KR_USAGE_RATE`) | CMN_CD | 1,054 | 0 |

[공통코드 등록 결과](../06_작업이력/데이터적재/Oracle_공통코드_등록결과.md)

`TCA_TARIFF_ENTRY.RATE_KIND_RAW` 제거(2026-12-15)는 논리 관계에 영향이 없어요. 현행 관계 88개의 고아는 `123_oracle_logical_relationship_audit.sql` 로 검사해요 (이번 제거 후에는 검증 범위를 줄여 재실행하지 않았어요. 검증 생략, [결과](../06_작업이력/구조개선/Oracle_RAW컬럼_정리결과.md)).
