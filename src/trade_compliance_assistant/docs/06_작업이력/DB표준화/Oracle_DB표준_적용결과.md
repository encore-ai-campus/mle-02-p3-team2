# 무역규제 Oracle DB 표준 적용 결과

> 아래 수치는 당시 이관 기록이에요. 후속 작업에서 업무 물리 FK 10개와 업무 CHECK 58개를 제거했어요. 현재는 두 유형 모두 0개예요. [제약조건 단순화 결과](Oracle_제약조건_단순화_결과.md) [현재 논리 관계](../../03_데이터베이스/Oracle_논리관계_정의서.md) · [물리 FK 제거 및 표준 준수 결과](Oracle_물리FK_제거_결과.md)

2026-12-12 `ACADEMY_USER`로 `TRADE_COMPLIANCE_ASSISTANT`에 적용했어요. 업무 테이블·컬럼·제약조건과 문자열 타입 전환을 완료했어요. 인덱스와 업무 시퀀스 표준도 적용했어요.

## 테이블 및 데이터

업무 테이블 26개, 컬럼 397개, 명시적 제약조건 108개, 인덱스 67개를 유지했어요. 테이블명 12개, 컬럼명 104개, 제약조건명 69개를 변경했어요. 기존 원본 보존 테이블 6개와 업무 테이블의 전후 Oracle 오브젝트 ID가 같아요. 앱 소스 변경과 외부 AI API 호출은 0건이에요.

| 이관 전 | 현재 업무 테이블 | 이관 전 행 수 | 현재 행 수 |
| --- | --- | --- | --- |
| TCA_CLASSIFICATION_DECISION | TCA_CLSF_DCSN | 685 | 685 |
| TCA_CLASSIFICATION_DECISION_EVIDENCE | TCA_CLSF_DCSN_EVD | 685 | 685 |
| TCA_CLASSIFICATION_DECISION_ITEM | TCA_CLSF_DCSN_ITEM | 1586 | 1586 |
| TCA_COUNTRY | TCA_COUNTRY | 229 | 229 |
| TCA_CUSTOMS_TERRITORY | TCA_CUSTOMS_TERRITORY | 12 | 12 |
| TCA_CUSTOMS_TERRITORY_COUNTRY | TCA_CUSTOMS_TERRITORY_COUNTRY | 0 | 0 |
| TCA_DATA_SOURCE | TCA_DATA_SOURCE | 7 | 7 |
| TCA_DOCUMENT | TCA_DOC | 2 | 2 |
| TCA_DOCUMENT_ARTIFACT | TCA_DOC_ARTIFACT | 2 | 2 |
| TCA_DOCUMENT_CHUNK | TCA_DOC_CHUNK | 887 | 887 |
| TCA_DOCUMENT_LOCATION | TCA_DOC_LOC | 2469 | 2469 |
| TCA_HS_CODE | TCA_HS_CD | 168104 | 168104 |
| TCA_HS_CODE_EVIDENCE | TCA_HS_CD_EVD | 168104 | 168104 |
| TCA_HS_EDITION | TCA_HS_EDITION | 13 | 13 |
| TCA_SOURCE_ARTIFACT | TCA_SOURCE_ARTIFACT | 18 | 18 |
| TCA_SOURCE_TERMS | TCA_SOURCE_TERMS | 7 | 7 |
| TCA_STANDARD_ITEM_NAME | TCA_STANDARD_ITEM_NM | 0 | 0 |
| TCA_STANDARD_ITEM_SPEC | TCA_STANDARD_ITEM_SPEC | 0 | 0 |
| TCA_STRATEGIC_CONTROL | TCA_STRATEGIC_CONTROL | 0 | 0 |
| TCA_STRATEGIC_LINK | TCA_STRATEGIC_LINK | 0 | 0 |
| TCA_STRATEGIC_LINK_EVIDENCE | TCA_STRATEGIC_LINK_EVD | 0 | 0 |
| TCA_TARIFF_COMPONENT | TCA_TARIFF_COMPONENT | 655326 | 655326 |
| TCA_TARIFF_ENTRY | TCA_TARIFF_ENTRY | 674545 | 674545 |
| TCA_TRADE_MEASURE | TCA_TRADE_MEASURE | 0 | 0 |
| TCA_TRADE_MEASURE_EVIDENCE | TCA_TRADE_MEASURE_EVD | 0 | 0 |
| TCA_TRADE_MEASURE_TARGET | TCA_TRADE_MEASURE_TARGET | 0 | 0 |

## 문자열 데이터 타입

CLOB은 22개에서 1개로 줄었어요. 다음 21개 컬럼은 `VARCHAR2(32767 BYTE)`로 전환했어요. 초기 후보 11개 외에 값이 없던 10개 컬럼도 저장 상한을 적용했어요. 요청 문맥은 원천 문자열의 보존을 위해 VARCHAR2를 적용했어요. 기존 ID·코드·키·상태 길이를 유지했어요. 기존 값과 변환 값을 전 행에서 NULL 상태와 `DBMS_LOB.COMPARE`로 대조한 결과는 각각 0건 불일치였어요. 최종 이름으로 한 번 더 일치 여부를 확인한 뒤 임시 CLOB 컬럼을 정리했어요.

| 기존 테이블 | 기존 컬럼 | 현재 테이블 | 현재 컬럼 |
| --- | --- | --- | --- |
| TCA_CLASSIFICATION_DECISION | APPLY_RULE_TEXT | TCA_CLSF_DCSN | APPLY_RULE_TEXT |
| TCA_CLASSIFICATION_DECISION | GOODS_DESCRIPTION | TCA_CLSF_DCSN | GOODS_DESC |
| TCA_CLASSIFICATION_DECISION | DECISION_REASON | TCA_CLSF_DCSN | DCSN_REASON |
| TCA_CLASSIFICATION_DECISION_ITEM | COMPONENT_DESCRIPTION | TCA_CLSF_DCSN_ITEM | COMPONENT_DESC |
| TCA_CLASSIFICATION_DECISION_ITEM | CONDITION_TEXT | TCA_CLSF_DCSN_ITEM | CONDITION_TEXT |
| TCA_CLASSIFICATION_DECISION_ITEM | BASIS_TEXT | TCA_CLSF_DCSN_ITEM | BASIS_TEXT |
| TCA_CUSTOMS_TERRITORY_COUNTRY | SCOPE_NOTE | TCA_CUSTOMS_TERRITORY_COUNTRY | SCOPE_NOTE |
| TCA_DOCUMENT_CHUNK | CHUNK_BODY | TCA_DOC_CHUNK | CHUNK_BODY |
| TCA_DOCUMENT_LOCATION | LOCATION_BODY | TCA_DOC_LOC | LOC_BODY |
| TCA_SOURCE_ARTIFACT | REQUEST_CONTEXT | TCA_SOURCE_ARTIFACT | REQUEST_CONTEXT |
| TCA_SOURCE_TERMS | TERMS_EVIDENCE | TCA_SOURCE_TERMS | TERMS_EVD |
| TCA_STANDARD_ITEM_SPEC | SPEC_VALUE | TCA_STANDARD_ITEM_SPEC | SPEC_VALUE |
| TCA_STANDARD_ITEM_SPEC | DETAIL_TEXT | TCA_STANDARD_ITEM_SPEC | DETAIL_TEXT |
| TCA_TARIFF_COMPONENT | CONDITION_TEXT | TCA_TARIFF_COMPONENT | CONDITION_TEXT |
| TCA_TARIFF_ENTRY | ORIGIN_CONDITION | TCA_TARIFF_ENTRY | ORIGIN_CONDITION |
| TCA_TARIFF_ENTRY | OTHER_CONDITIONS | TCA_TARIFF_ENTRY | OTHER_CONDITIONS |
| TCA_TARIFF_ENTRY | RATE_EXPRESSION | TCA_TARIFF_ENTRY | RATE_EXPRESSION |
| TCA_TARIFF_ENTRY | NOTE_TEXT | TCA_TARIFF_ENTRY | NOTE_TEXT |
| TCA_TRADE_MEASURE_EVIDENCE | TARGET_AREA_RAW | TCA_TRADE_MEASURE_EVD | TARGET_AREA_RAW |
| TCA_TRADE_MEASURE_EVIDENCE | MEASURE_SCOPE_RAW | TCA_TRADE_MEASURE_EVD | MEASURE_SCOPE_RAW |
| TCA_TRADE_MEASURE_EVIDENCE | LEGAL_BASIS_RAW | TCA_TRADE_MEASURE_EVD | LEGAL_BASIS_RAW |

문서 전문 중복 컬럼 제거는 0개예요. `TCA_DOC.EXTRACTED_BODY`는 CLOB 예외로 유지해요. 위치 오프셋으로 원문을 복원했을 때 두 문서 모두 위치가 덮는 구간의 문자가 일치했어요. 507,733자 문서는 누락 0자로 전문과 SHA-256 해시가 일치했어요. 472,483자 문서는 누락 333,909자로 전문을 복원할 수 없었어요. 원본 전문 자체는 두 문서 모두 기존 SHA-256과 일치했어요. 별도 분할 저장을 추가하지 않았어요.

## 제약조건, 인덱스, 시퀀스

물리 FK는 10개이며 업무 테이블에서 TEMP_ 보존본을 참조하는 FK는 0개예요. PK·FK·UK·CHECK는 ENABLED 및 VALIDATED예요. 일반 인덱스 41개는 Oracle 오브젝트 ID를 유지하며 이름을 바꿨어요. HNSW 1개는 `ORA-51926`으로 이름 변경이 불가능해 같은 코사인 거리와 목표 정확도 95로 재구성했어요. 벡터를 저장한 테이블이나 벡터 값은 다시 만들지 않았어요. 업무 인덱스 67개가 모두 `VALID`이며, 이름 적용이 남은 인덱스는 없어요.

Oracle이 관리하는 HNSW 보조 객체는 Oracle이 자동으로 생성했어요.

실제 ID 기본값에 연결된 시퀀스 9개는 [테이블 정의서](../../03_데이터베이스/Oracle_테이블_정의서.md)의 기본값과 신규 DB 생성 SQL을 참조해요. 새 시퀀스를 사용하도록 기본값을 변경한 경우 기존 시퀀스는 보존했으며, TEMP_ 원본의 기존 기본값은 유지했어요.

## 검증과 실행 SQL

기존 텍스트, 해시, 기간, 벡터 배열값의 전후 검증을 통과했어요. 벡터는 1,536차원 FLOAT32 887건이며 기존 값이 일치했어요. Oracle SQL의 정확 거리 및 코사인 HNSW 근사 검색을 실행했어요. TEMP_ 보존 테이블 6개의 오브젝트 ID가 일치했어요. 물리 FK 10개 모두 고아 참조 0건을 확인했어요.

`database/oracle/trade_compliance_assistant/`에는 43번 컬럼 준비, 44번 전량 복사, 45번 텍스트 비교, 46번 컬럼 교체, 47번 이름 변경, 48번 인덱스 이름 변경, 50번 검증 후 정리, 51번 교체 후 비교, 52번 시퀀스 적용 SQL이 있어요. 49·53번은 복구용이에요. 48번으로 일반 인덱스 이름을 변경했어요. 54번은 HNSW 인덱스 재구성, 55번은 생성 실패 시의 복구, 56번은 최종 상태 및 고아 참조 확인용이에요. 90번은 최종 Oracle 실물 기준 신규 스키마 구축 전용이에요. 기존 마이그레이션 SQL은 이력으로 분리해요.

검증 쿼리가 이름 변경 전 해시 컬럼을 참조해 ORA-00904가 발생해 이름을 역순으로 복원했어요. 재시도 과정의 ORA-01442는 이미 적용된 NOT NULL을 다시 적용해서 발생했어요. 현재 NULL 속성을 확인해 재적용을 건너뛴 뒤 전환 및 값 검증을 마쳤어요. 인덱스 변경은 ORA-01031 이후 관리자가 스키마 범위 권한을 부여해 재개했어요. HNSW의 ORA-51926은 Oracle에서 지원하는 삭제 후 재생성으로 해결했어요. [Oracle ORA-51926 문서](https://docs.oracle.com/en/error-help/db/ora-51926/)

[최종 ERD](../../03_데이터베이스/Oracle_ERD_물리구조.md) · [최종 전체 테이블 정의서](../../03_데이터베이스/Oracle_테이블_정의서.md)
