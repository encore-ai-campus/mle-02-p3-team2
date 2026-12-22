# Oracle 공통코드 등록 결과

2026-12-15, `ACADEMY_USER` 로 `TRADE_COMPLIANCE_ASSISTANT` 에 공통코드 그룹 29개와 상세 306건을 등록했어요. 사용자가 이번 작업에 한해 `ADMIN` 사용을 승인했으나 `INSERT ANY TABLE` 로 충분해 `ADMIN` 은 쓰지 않았어요. 프로젝트 지침의 `ADMIN` 제한은 그대로예요.

설계 근거는 [설계 제안서 8.7·16절](../../../../../../research/trade_compliance_assistant/COMMON_CODE_DESIGN_PROPOSAL.md), 적용 SQL 은 `database/oracle/trade_compliance_assistant/` 의 `113`(등록)·`114`(사전 점검)·`115`(사후 검증)·`116`(원복, 미실행)이에요.

## 결과

| 항목 | 등록 전 | 등록 후 |
|---|---:|---:|
| 공통코드 그룹 | 2 | **31** |
| 공통코드 상세 | 6 | **312** |
| 업무 테이블 전체 행 | 1,727,555 | **1,727,890** |
| 공통코드를 뺀 업무 행 | 1,727,547 | 1,727,547 (불변) |
| 관세율 `TCA_TARIFF_ENTRY` | 674,545 | 674,545 (불변) |
| `RATE_KIND_RAW`≠`RATE_KIND_CD` 행 | 0 | 0 |
| 업무 테이블·컬럼 | 31·475 | 31·475 (구조 변경 없음) |

자동 커밋 없이 기존 8행 스냅샷(`database/BACKUP/20261215_TCA_CMN_CD_LOAD_PRE.json`) → 113(INSERT 335행) → 같은 세션의 115 검증 7개 통과 → COMMIT 순서로 실행했어요. COMMIT 후 별도 세션에서 건수, 무효 객체 0, 동명 테이블 부재를 다시 확인했고 113 을 다시 실행하면 INSERT 0행임을 확인한 뒤 롤백했어요.

## 그룹 목록

기존 `TERRITORY_KIND`(영역 유형, 3건, 정렬 10)와 `HS_SCHEME`(품목분류 체계, 3건, 정렬 20)은 변경하지 않았어요. 시작일은 자식 컬럼 행의 최초 적재일에서 읽은 시스템 사용 시작일이며 종료일은 모두 `99991231` 이에요.

| 번호 | 그룹 ID | 그룹명 | `SORT_NO` | 시작일 | 상세 |
|---|---|---|---:|---|---:|
| 1 | `HS_EVD_KIND` | HS 근거 유형 | 30 | 20261211 | 2 |
| 2 | `CLSF_DCSN_KIND` | 품목분류 결정 유형 | 40 | 20261211 | 1 |
| 3 | `CLSF_DCSN_STATUS` | 품목분류 결정 상태 | 50 | 20261211 | 3 |
| 4 | `GOODS_UNIT` | 물품 분리 단위 | 60 | 20261211 | 2 |
| 5 | `GOODS_FORM` | 물품 형태 | 70 | 20261211 | 1 |
| 6 | `HEADING_RESULT` | 단일·복수 세번 결과 | 80 | 20261211 | 3 |
| 7 | `CLSF_REVIEW_STATE` | 결정 검토 상태 | 90 | 20261211 | 4 |
| 8 | `CLSF_EVD_ROLE` | 결정 근거 역할 | 100 | 20261211 | 1 |
| 9 | `ITEM_SCOPE` | 결정 대상 범위 | 110 | 20261211 | 2 |
| 10 | `HS_CD_ROLE` | 세번 역할 | 120 | 20261211 | 2 |
| 11 | `HS_MATCH_RESULT` | 현행 세번 대조 결과 | 140 | 20261211 | 4 |
| 12 | `DOC_KIND` | 문서 유형 | 150 | 20261211 | 2 |
| 13 | `DOC_PROCESS_STATE` | 문서 처리 상태 | 160 | 20261211 | 4 |
| 14 | `DOC_ARTIFACT_ROLE` | 문서 원본 역할 | 170 | 20261211 | 1 |
| 15 | `DOC_LOC_KIND` | 문서 위치 유형 | 180 | 20261211 | 5 |
| 16 | `FILE_FORMAT` | 원본 파일 형식 | 190 | 20261211 | 5 |
| 17 | `COLLECTION_METHOD` | 수집 방법 | 200 | 20261211 | 1 |
| 18 | `SOURCE_REVIEW_STATE` | 원천 파일 검토 상태 | 210 | 20261211 | 3 |
| 19 | `TERMS_DCSN` | 이용 조건 판정 | 220 | 20261211 | 4 |
| 20 | `TARIFF_COMP_KIND` | 세율 구성 요소 유형 | 230 | 20261211 | 2 |
| 21 | `UNIT_BASIS` | 단위 명시 여부 | 240 | 20261211 | 2 |
| 22 | `RATE_FORM` | 세율 표현 형식 | 250 | 20261211 | 5 |
| 23 | `COMBINE_RULE` | 세율 결합 방식 | 260 | 20261211 | 6 |
| 24 | `TARIFF_RATE_KIND` | 관세율 구분 | 270 | 20261211 | 228 |
| 25 | `TRADE_DIRECTION` | 무역규제 방향 | 280 | 20261213 | 2 |
| 26 | `MEASURE_TYPE` | 무역규제 유형 | 290 | 20261213 | 4 |
| 27 | `CONTROL_SCHEME` | 통제번호 부여 체계 | 300 | 20261213 | 1 |
| 28 | `CURRENCY` | 통화 | 310 | 20261211 | 4 |
| 29 | `KR_USAGE_RATE` | 한국 용도세율 구분 | 330 | 20261211 | 2 |

`TARIFF_RATE_KIND` 는 한국 관세청 부호 224종과 외국 적재 분류 4종이에요. 한국 부호는 공식 명칭을 쓰고 외국 4종은 프로젝트가 분류한 코드라고 설명에 적었어요. `KR_USAGE_RATE` 는 품목별 적용 조건이 미확인이라고 적었어요.

## 논리 참조 관계

신규 31개(C01~C31)를 기존 57개와 합쳐 **88개**예요. 기존 관계의 고아는 0, 신규 관계의 참조 존재 고아는 0, 오늘 사용할 수 없는 코드를 쓰는 행은 0이에요. 기존 57개와 신규 31개는 자식 컬럼이 겹치지 않고, 기존 관계 중 `TCA_CMN_CD` 를 부모로 하는 것은 상세→그룹 1건뿐이에요.

| ID | 자식 테이블.컬럼 | 부모 그룹 | 검사 행 | 고아 | 사용 불가 |
|---|---|---|---:|---:|---:|
| C01 | `TCA_TERRITORY.TERRITORY_KIND_CD` | `TERRITORY_KIND` | 13 | 0 | 0 |
| C02 | `TCA_HS_EDITION.SCHEME_CD` | `HS_SCHEME` | 13 | 0 | 0 |
| C03 | `TCA_HS_CD_EVD.EVD_KIND` | `HS_EVD_KIND` | 168,104 | 0 | 0 |
| C04 | `TCA_CLSF_DCSN.DCSN_KIND_CD` | `CLSF_DCSN_KIND` | 685 | 0 | 0 |
| C05 | `TCA_CLSF_DCSN.DCSN_STATUS_CD` | `CLSF_DCSN_STATUS` | 685 | 0 | 0 |
| C06 | `TCA_CLSF_DCSN.GOODS_UNIT_CD` | `GOODS_UNIT` | 685 | 0 | 0 |
| C07 | `TCA_CLSF_DCSN.GOODS_FORM_CD` | `GOODS_FORM` | 685 | 0 | 0 |
| C08 | `TCA_CLSF_DCSN.HEADING_RESULT_CD` | `HEADING_RESULT` | 685 | 0 | 0 |
| C09 | `TCA_CLSF_DCSN.REVIEW_STATE` | `CLSF_REVIEW_STATE` | 685 | 0 | 0 |
| C10 | `TCA_CLSF_DCSN_EVD.EVD_ROLE` | `CLSF_EVD_ROLE` | 685 | 0 | 0 |
| C11 | `TCA_CLSF_DCSN_ITEM.ITEM_SCOPE_CD` | `ITEM_SCOPE` | 1,586 | 0 | 0 |
| C12 | `TCA_CLSF_DCSN_ITEM.CD_ROLE_CD` | `HS_CD_ROLE` | 1,586 | 0 | 0 |
| C13 | `TCA_CLSF_DCSN_ITEM.CURRENT_MATCH_CD` | `HS_MATCH_RESULT` | 1,586 | 0 | 0 |
| C14 | `TCA_DOC.DOC_KIND` | `DOC_KIND` | 2 | 0 | 0 |
| C15 | `TCA_DOC.PROCESS_STATE` | `DOC_PROCESS_STATE` | 2 | 0 | 0 |
| C16 | `TCA_DOC_ARTIFACT.ARTIFACT_ROLE` | `DOC_ARTIFACT_ROLE` | 2 | 0 | 0 |
| C17 | `TCA_DOC_LOC.LOC_KIND` | `DOC_LOC_KIND` | 2,469 | 0 | 0 |
| C18 | `TCA_SOURCE_ARTIFACT.FILE_FORMAT` | `FILE_FORMAT` | 22 | 0 | 0 |
| C19 | `TCA_SOURCE_ARTIFACT.COLLECTION_METHOD` | `COLLECTION_METHOD` | 22 | 0 | 0 |
| C20 | `TCA_SOURCE_ARTIFACT.REVIEW_STATE` | `SOURCE_REVIEW_STATE` | 22 | 0 | 0 |
| C21 | `TCA_SOURCE_TERMS.DCSN_CD` | `TERMS_DCSN` | 11 | 0 | 0 |
| C22 | `TCA_TARIFF_COMPONENT.COMPONENT_KIND` | `TARIFF_COMP_KIND` | 655,326 | 0 | 0 |
| C23 | `TCA_TARIFF_COMPONENT.UNIT_BASIS_CD` | `UNIT_BASIS` | 3,765 | 0 | 0 |
| C24 | `TCA_TARIFF_ENTRY.RATE_FORM_CD` | `RATE_FORM` | 674,545 | 0 | 0 |
| C25 | `TCA_TARIFF_ENTRY.COMBINE_RULE_CD` | `COMBINE_RULE` | 674,545 | 0 | 0 |
| C26 | `TCA_TARIFF_ENTRY.RATE_KIND_CD` | `TARIFF_RATE_KIND` | 674,545 | 0 | 0 |
| C27 | `TCA_TRADE_MEASURE.DIRECTION_CD` | `TRADE_DIRECTION` | 395 | 0 | 0 |
| C28 | `TCA_TRADE_MEASURE.MEASURE_TYPE_CD` | `MEASURE_TYPE` | 395 | 0 | 0 |
| C29 | `TCA_STRATEGIC_CONTROL.CONTROL_SCHEME` | `CONTROL_SCHEME` | 1,336 | 0 | 0 |
| C30 | `TCA_TARIFF_COMPONENT.CURRENCY_CD` | `CURRENCY` | 2,823 | 0 | 0 |
| C31 | `TCA_TARIFF_ENTRY.USAGE_CD` | `KR_USAGE_RATE` | 1,054 | 0 | 0 |

고아는 코드가 존재하는지(기간 무관), 사용 불가는 시스템 기준일에 쓸 수 있는지를 세요. 종료된 코드가 과거 행에 남아도 오류가 아니에요.

## 남은 일

- `116` 원복은 실행하지 않았어요. `ACADEMY_USER` 에 DELETE 권한이 없으므로 COMMIT 후 원복에는 별도 승인과 권한이 필요해요.
- 종료된 코드를 신규 입력에서만 막는 "현재 사용 가능" 검사는 적재 프로그램에 아직 없어요.
- 용도세율 품목별 조건, 부호의 공식 신설·폐지일, `E1A`·`E1B` 구분은 미확인이에요.
- 신규 환경 구축용 시드 `91`·`99`·`100` 은 이전 테이블 이름을 참조해 실행되지 않는다 (미해결, [SQL README](../../../../../../database/oracle/trade_compliance_assistant/README.md)).
