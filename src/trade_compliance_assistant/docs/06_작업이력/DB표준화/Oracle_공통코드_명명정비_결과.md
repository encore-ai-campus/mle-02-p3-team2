# Oracle 공통코드 테이블 명명 정비 결과

사용자가 생성한 공통코드 테이블 두 개를 Oracle에서 직접 변경했어요. 테이블과 PK 지원 인덱스의 객체 ID 및 데이터 객체 ID가 변경 전후 일치했어요. 21개 문장을 실행했어요. [실행 DDL](../../../../../../database/oracle/trade_compliance_assistant/101_oracle_common_code_standard_names.sql)

| 기존 테이블 | 변경 후 | PK 및 지원 인덱스 | PK 컬럼 | 변경 전후 행 수 |
|---|---|---|---|---:|
| TCA_COMMON_CODE_GRP | TCA_CMN_CD_GRP | PK_TCA_CMN_CD_GRP | CMN_CD_GRP_ID | 0 → 0 |
| TCA_COMMON_CD | TCA_CMN_CD | PK_TCA_CMN_CD | CMN_CD_GRP_ID, CMN_CD | 0 → 0 |

- `COMMON → CMN`, `GROUP → GRP`를 약어 사전에 추가하고 기존 `CODE → CD`를 적용했어요. 컬럼명은 그룹 3개, 상세 4개를 변경했어요.
- 부모 `CMN_CD_GRP_ID`는 상세 PK의 첫 컬럼으로 승계해요. 양쪽 타입은 `VARCHAR2(20 CHAR) NOT NULL`이에요. 기존 PK 2개와 NOT NULL 13개를 보존했고 지원 인덱스 2개는 유효해요. 공통코드 논리 관계의 고아 참조는 0건이에요.
- 기존 테이블·업무 컬럼 코멘트는 보존했어요. 양쪽에 `CREATE_DATE`, `CREATE_USER_ID`, `UPDATE_DATE`, `UPDATE_USER_ID` 한글 코멘트 8개를 채웠어요. 두 테이블 및 15개 컬럼의 COMMENT 누락은 0개예요.
- 키와 명칭은 앞에 배치되어 있고 설명 컬럼은 공통 관리 컬럼 뒤에 있어요. 현재 컬럼 순서와 데이터 타입, NULL 조건, 기본값을 보존했어요. 신규 구축 DDL에도 실물 순서를 반영했어요.
- 사전 집계 쿼리의 `ORA-00937`을 DDL 실행 전에 수정했어요. 기존 29개 테이블의 행 수와 해당 테이블·인덱스 등 비교한 카탈로그 객체 137개의 식별자, 상태, 최종 DDL 시각이 일치했어요. 공통코드 데이터 적재, 물리 FK·업무 CHECK 추가, Git commit·push는 수행하지 않았어요.

## 전체 업무 테이블 현황

업무 테이블 **31개**, 컬럼 **447개**, PK **31개**, UNIQUE **15개**, NOT NULL **304개**, 인덱스 **76개**예요. 물리 FK 및 업무용 CHECK는 각각 **0개**예요. 다음 집계는 실제 Oracle에서 조회했어요. 벡터는 고전적 청크 853개, 의미 단위 청크 887개예요.

| 테이블 | 행 수 |
|---|---:|
| TCA_CLSF_DCSN | 685 |
| TCA_CLSF_DCSN_EVD | 685 |
| TCA_CLSF_DCSN_ITEM | 1,586 |
| TCA_CMN_CD | 0 |
| TCA_CMN_CD_GRP | 0 |
| TCA_COUNTRY | 229 |
| TCA_CUSTOMS_TERRITORY | 12 |
| TCA_DATA_SOURCE | 11 |
| TCA_DOC | 2 |
| TCA_DOC_ARTIFACT | 2 |
| TCA_DOC_CHUNK | 853 |
| TCA_DOC_LOC | 2,469 |
| TCA_DOC_PAGE | 779 |
| TCA_DOC_SEM_CHUNK | 887 |
| TCA_HS_CD | 168,104 |
| TCA_HS_CD_EVD | 168,104 |
| TCA_HS_EDITION | 13 |
| TCA_REL_CUSTOMS_TERRITORY_COUNTRY | 39 |
| TCA_REL_DOC_SEM_CHUNK_PAGE | 865 |
| TCA_SOURCE_ARTIFACT | 22 |
| TCA_SOURCE_TERMS | 11 |
| TCA_STANDARD_ITEM_NM | 3,750 |
| TCA_STANDARD_ITEM_SPEC | 26,873 |
| TCA_STRATEGIC_CONTROL | 1,336 |
| TCA_STRATEGIC_LINK | 9,530 |
| TCA_STRATEGIC_LINK_EVD | 9,530 |
| TCA_TARIFF_COMPONENT | 655,326 |
| TCA_TARIFF_ENTRY | 674,545 |
| TCA_TRADE_MEASURE | 395 |
| TCA_TRADE_MEASURE_EVD | 395 |
| TCA_TRADE_MEASURE_TARGET | 508 |
| **합계** | **1,727,546** |
