# 무역규제 Oracle 문서 버전 관리 제거 사전 조사 및 영향도 분석

> **상태:** 조사 보고서 · 실DB·소스 변경 없음  
> **조사 기준일:** 2026-12-12  
> **대상 DB:** Oracle 23ai, 스키마 `TRADE_COMPLIANCE_ASSISTANT`  
> **표기:** **실측**은 이번 읽기 전용 조사 결과, **문서 확인**은 저장소 문서·소스에서 확인한 사실, **제안**은 향후 설계 권고다.

## 1. 조사 개요

무역규제 시스템의 기존 문서 판본 테이블과 그 참조 구조를 조사했다. 대상은 `TCA_DOCUMENT`, `TCA_DOCUMENT_VERSION`, `TCA_DOCUMENT_LOCATION`, `TCA_DOCUMENT_CHUNK`, `TCA_DOC_VERSION_ARTIFACT`이며, `TCA_CLASSIFICATION_DECISION_EVIDENCE`와 기간 컬럼을 가진 전체 스키마로 범위를 넓혔다.

Oracle 접속은 저장소의 공통 `oracle_connect.connect_app()`을 통해 `ACADEMY_USER`로 했다. 연결된 DB 식별값은 `fceqe06e` / `GF29771DC392AA5_NYANGVECTOR`이고, VECTOR 조회 기능을 확인했다. 상세 데이터 조회는 매 연결에서 `SET TRANSACTION READ ONLY`를 실행하고 `SELECT`만 수행했다. 실제 접속 정보, 비밀번호, Wallet 경로와 API 키는 읽거나 출력하지 않았다.

문서 위치는 `local_docs/INDEX.md`, `DOCUMENT_MANAGEMENT_POLICY.md`, `PROJECT_DOCUMENTATION_GUIDE.md`의 분류를 따랐다. 이 보고서는 프로젝트 설계·운영 사실을 설명하는 공개 프로젝트 문서이므로 `src/my_project_archive/trade_compliance_assistant/docs/`에 만들었다.

사전 점검 스크립트는 스키마 권한 확인에서 `CREATE ANY VIEW`, `DELETE ANY TABLE`이 없어 실패를 표시했다. 두 권한은 이번 조회에 필요하지 않았다. 읽기 전용 조회는 완료했다. 활성 테이블·컬럼 메타데이터는 조회됐지만 `DBMS_METADATA.GET_DDL`은 `ORA-31603`으로 사용할 수 없었다. 따라서 아래 물리 구조는 Oracle 데이터 사전(`ALL_*`)에서 확인한 값이며, DB가 생성한 전체 DDL 원문은 미확인이다. `ALL_RECYCLEBIN` 뷰도 `ORA-00942`로 조회할 수 없어 휴지통 객체 상태는 미확인이다.

## 2. 실제 Oracle DB 구조

| 항목 | 실측 |
|---|---:|
| 활성 테이블 / 컬럼 | 27 / 410 |
| 전체 행 | 1,672,683 |
| 테이블 코멘트 / 컬럼 코멘트 누락 | 0 / 0 |
| PK / UK / 물리 FK | 27 / 16 / 0 |
| CHECK 제약조건 | 330 (일반 업무 규칙 및 NOT NULL을 표현하는 시스템 생성 제약 포함) |
| 일반 인덱스 | 68 (UNIQUE 43, NONUNIQUE 25) |
| VECTOR 인덱스 | 0 |
| 시퀀스 | 9 |
| 트리거 / 뷰 / 머티리얼라이즈드 뷰 | 0 / 0 / 0 |
| 프로시저 / 함수 / 패키지 | 0 / 0 / 0 |

일반 인덱스 68개 중 43개는 PK·UK를 지원하는 UNIQUE 인덱스이고, 나머지 25개는 조회용 인덱스다. `ORACLE_GUIDE.md`의 “조회 인덱스 25개”는 전체 인덱스 수와 모순되지 않는다. 현재 전체 인덱스 유형은 모두 `NORMAL`이며, `TCA_DOCUMENT_CHUNK.EMBEDDING`에 VECTOR 인덱스는 없다.

현재 문서 모델은 물리 FK 대신 복합 PK, UK, 일반 인덱스와 애플리케이션 검증으로 관계를 유지한다. 이 관계는 제3절 ERD에서 논리 관계로 표시했다.

## 3. 기존 문서 관련 ERD (AS-IS)

```mermaid
erDiagram
    TCA_DATA_SOURCE ||--o{ TCA_DOCUMENT : "DATA_SOURCE_ID 논리 참조"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_VERSION : "DOCUMENT_ID"
    TCA_DOCUMENT_VERSION ||--o{ TCA_DOCUMENT_LOCATION : "DOCUMENT_ID, VERSION_NO"
    TCA_DOCUMENT_VERSION ||--o{ TCA_DOCUMENT_CHUNK : "DOCUMENT_ID, VERSION_NO"
    TCA_DOCUMENT_VERSION ||--o{ TCA_DOC_VERSION_ARTIFACT : "DOCUMENT_ID, VERSION_NO"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOC_VERSION_ARTIFACT : "SOURCE_ARTIFACT_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOCUMENT_LOCATION : "SOURCE_ARTIFACT_ID"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_LOCATION : "PARENT_LOCATION_NO"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_CHUNK : "FIRST/LAST_LOCATION_NO"
    TCA_CLASSIFICATION_DECISION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "CLASSIFICATION_DECISION_ID"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "DOCUMENT_ID, VERSION_NO, LOCATION_NO"

    TCA_DATA_SOURCE {
        varchar DATA_SOURCE_ID PK
    }
    TCA_DOCUMENT {
        varchar DOCUMENT_ID PK
        varchar DOCUMENT_KEY UK
        varchar DATA_SOURCE_ID
    }
    TCA_DOCUMENT_VERSION {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        varchar VERSION_KEY UK
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
        clob EXTRACTED_BODY
        varchar BODY_HASH
    }
    TCA_DOCUMENT_LOCATION {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        number LOCATION_NO PK
        varchar SOURCE_ARTIFACT_ID
        number PARENT_LOCATION_NO
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
    }
    TCA_DOCUMENT_CHUNK {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        varchar CHUNK_POLICY_KEY PK
        number CHUNK_NO PK
        vector EMBEDDING
        number FIRST_LOCATION_NO
        number LAST_LOCATION_NO
    }
    TCA_DOC_VERSION_ARTIFACT {
        varchar DOCUMENT_ID PK
        number VERSION_NO PK
        varchar SOURCE_ARTIFACT_ID PK
        varchar ARTIFACT_ROLE
    }
    TCA_CLASSIFICATION_DECISION_EVIDENCE {
        varchar CLASSIFICATION_DECISION_ID PK
        number EVIDENCE_NO PK
        varchar DOCUMENT_ID UK
        number VERSION_NO UK
        number LOCATION_NO UK
    }
```

ERD의 선은 논리 참조를 나타낸다. 실DB에는 물리 FK가 없다. `TCA_DOCUMENT_VERSION`과 그 자식은 `VERSION_NO`를 공동 식별자와 조인 키로 사용한다.

## 4. 전체 테이블별 데이터 건수

| 테이블 | 행 수 | 컬럼 수 | 테이블 설명 |
|---|---:|---:|---|
| `TCA_CLASSIFICATION_DECISION` | 685 | 30 | 품목분류 결정 정보 |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | 685 | 11 | 결정 원문 근거 |
| `TCA_CLASSIFICATION_DECISION_ITEM` | 1,586 | 21 | 결정 구성품별 세번 |
| `TCA_COUNTRY` | 229 | 10 | 국가 및 ISO 코드 단위 |
| `TCA_CUSTOMS_TERRITORY` | 12 | 10 | 관세 영역 |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | 0 | 10 | 관세 영역의 구성 국가 및 적용기간 |
| `TCA_DATA_SOURCE` | 7 | 9 | 원천 데이터 제공 채널 |
| `TCA_DOCUMENT` | 2 | 9 | 공식 원천의 원문 문서 |
| `TCA_DOCUMENT_CHUNK` | 887 | 19 | 문서 검색 청크와 임베딩 |
| `TCA_DOCUMENT_LOCATION` | 2,469 | 20 | 원문 페이지 및 조문 위치와 본문 |
| `TCA_DOCUMENT_VERSION` | 2 | 21 | 원천 문서 판본 및 전체 추출 본문 |
| `TCA_DOC_VERSION_ARTIFACT` | 2 | 8 | 원문 판본과 원본 파일의 연결 |
| `TCA_HS_CODE` | 168,104 | 11 | 판본별 품목 코드 |
| `TCA_HS_CODE_EVIDENCE` | 168,104 | 15 | 품목 코드 원천 표기 및 파생 근거 |
| `TCA_HS_EDITION` | 13 | 12 | 품목 분류 체계 판본 |
| `TCA_SOURCE_ARTIFACT` | 18 | 25 | 원천 공개본의 파일 및 응답 |
| `TCA_SOURCE_TERMS` | 7 | 19 | 원천 이용 조건 판정 이력 |
| `TCA_STANDARD_ITEM_NAME` | 0 | 10 | 품목 코드별 표준품명 |
| `TCA_STANDARD_ITEM_SPEC` | 0 | 19 | 표준품명 및 규격의 원천 관측 |
| `TCA_STRATEGIC_CONTROL` | 0 | 7 | 전략물자 통제번호 기준 |
| `TCA_STRATEGIC_LINK` | 0 | 7 | 품목 코드와 전략물자 통제번호의 연계 |
| `TCA_STRATEGIC_LINK_EVIDENCE` | 0 | 14 | 품목 코드와 통제번호 연계의 원천 근거 |
| `TCA_TARIFF_COMPONENT` | 655,326 | 15 | 관세율의 검증된 수치 구성 요소 |
| `TCA_TARIFF_ENTRY` | 674,545 | 36 | 조건과 적용기간별 관세율 업무 항목 |
| `TCA_TRADE_MEASURE` | 0 | 15 | 원천 범위 안에서 식별한 무역규제 조치 |
| `TCA_TRADE_MEASURE_EVIDENCE` | 0 | 19 | 무역규제 조치의 원천 관측과 법령 표기 |
| `TCA_TRADE_MEASURE_TARGET` | 0 | 8 | 무역규제 조치의 확인된 적용 대상 |

테이블·컬럼별 데이터 타입, 길이, NULL 허용 여부, 기본값과 코멘트는 부록 A에 기록했다. 활성 객체 기준 PK·UK·CHECK 제약조건과 인덱스는 부록 B·C에 있다.

## 5. 문서 및 버전별 데이터 현황

| 항목 | 실측 |
|---|---:|
| 문서 | 2 |
| 문서 버전 행 | 2 |
| 버전 1개인 문서 | 2 |
| 복수 버전 문서 | 0 |
| 버전 행 없는 문서 | 0 |
| `TCA_DOC_VERSION_ARTIFACT` 파일 연결 | 2 |
| 연결된 원문 출처 파일 | 2 (PDF 1, HWP 1) |
| 문서 본문 해시 누락 / 중복 해시 그룹 | 0 / 0 |
| 문서 키 중복 (`DATA_SOURCE_ID`, `DOCUMENT_KEY`) | 0 |

| 문서 키 | 종류 | `VERSION_NO` | 원천 판본 표기 | 공포·발령일 | 유효 시작·종료 | 본문 문자 수 | 위치 | 청크 |
|---|---|---:|---|---|---|---:|---:|---:|
| `class-change-notice` | `CLASSIFICATION_DECISION` | 1 | 관세청고시 제2026-55호 | 2026-09-14 | 둘 다 NULL | 507,733 | 1,867 | 704 |
| `customs-act-tariff-schedule` | `CLASSIFICATION_RULE` | 1 | 개정 2022.12.31 | 2022-12-31 | 둘 다 NULL | 472,483 | 602 | 183 |

두 행 모두 `SOURCE_DOC_REF`와 `SOURCE_REVISION_REF`가 일치한다. `VERSION_KEY` 실제 값은 각각 `2026-55`, `20221231`이며 SHA-256 형식이 아니다. 컬럼 코멘트는 이를 “판본 및 추출 표현 식별 해시”라고 설명하고 있어 실제 사용 의미와 불일치한다. 본문 SHA-256은 별도 `BODY_HASH`에 있다.

## 6. 원문 위치·청크·임베딩 현황

| 항목 | 실측 |
|---|---:|
| 원문 위치 행 | 2,469 |
| 위치 유형 | `PAGE` 779, `SECTION` 782, `TABLE` 408, `NOTE` 493, `ARTICLE` 7 |
| 실제 파일 페이지 번호가 있는 위치 | 779 |
| 인쇄 쪽번호 누락 | 2,469 |
| 위치의 유효 시작·종료일 NULL | 2,469 / 2,469 |
| 위치 본문 해시 중복 그룹 | 505 (동일 해시 행 1,016, 추가 중복 행 511) |
| 문서 검색 청크 | 887 |
| `EMBEDDING` 존재 / NULL | 887 / 0 |
| 벡터 차원 | 887개 전부 1,536 |
| 청크 본문 해시 중복 그룹 | 0 |
| `SEARCH_TEXT_HASH` 중복 또는 누락 | 중복 0, 누락 0 |
| 청크 정책 | `unit-1200-100-v1` |

위치 본문 해시가 반복되는 505개 그룹은 동일 텍스트가 서로 다른 위치에서 반복된다는 뜻이다. PK 중복이나 데이터 오류로 보지 않았다. 법령·표·주석의 반복 문구일 수 있으므로 위치 키를 기준으로 보존하고, 실제 중복 제거는 별도 업무 판단이 필요하다.

현재 원문 파일 연결은 각 문서 버전당 `BODY` 역할 한 건이다. 위치 2,469행의 `SOURCE_ARTIFACT_ID`는 각각 해당 문서 버전의 원문 파일을 가리킨다. 위치별 파일 연결 누락과 버전-파일 연결 누락은 0건이다. 이 실측은 현재 문서 두 건에만 해당하며 미래 첨부 구조가 1:1이라는 보장은 아니다.

### 6.1 참조 및 위치 무결성

| 검사 | 오류 건수 |
|---|---:|
| 문서 버전 → 문서 | 0 |
| 위치·청크·파일 연결 → 문서 버전 | 0 |
| 판본 파일 연결 → `TCA_SOURCE_ARTIFACT` | 0 |
| 위치 → 출처 파일 | 0 |
| 상위 위치 → 위치 | 0 |
| 청크의 첫 위치·끝 위치 → 위치 | 각각 0 |
| 품목분류 근거 → 문서 위치 | 0 |
| 위치 시작·끝 오프셋 역전 또는 본문 범위 초과 | 0 |
| 청크 오프셋 역전·본문 범위 초과·첫/끝 위치 범위 불일치 | 0 |

`TCA_CLASSIFICATION_DECISION_EVIDENCE` 685행은 모두 문서 `class-change-notice`의 `VERSION_NO=1` 위치를 참조한다. 현재 데이터에서는 `VERSION_NO`를 없애고 `DOCUMENT_ID, LOCATION_NO`로 옮길 수 있는 전수 매핑이 있다.

## 7. 유효기간 데이터 품질

기준일은 2026-12-12다. 구간은 `[EFFECTIVE_FROM, EFFECTIVE_TO_EXCL)`로 계산했다. 시작일이 없으면 임의 날짜를 채우지 않고 “판단 불가”로 분류했다. 종료 NULL은 종료일이 미확정/열린 구간으로 보되 시작일이 확인된 경우에만 기준일 유효 여부를 판정했다.

| 테이블 | 전체 | 시작 NULL | 종료 NULL | 잘못된 구간 | 기준일 유효 | 과거 | 예정 | 시작일 미확인 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `TCA_CLASSIFICATION_DECISION` | 685 | 685 | 685 | 0 | 0 | 0 | 0 | 685 |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `TCA_DOCUMENT_LOCATION` | 2,469 | 2,469 | 2,469 | 0 | 0 | 0 | 0 | 2,469 |
| `TCA_DOCUMENT_VERSION` | 2 | 2 | 2 | 0 | 0 | 0 | 0 | 2 |
| `TCA_HS_CODE` | 168,104 | 168,104 | 168,104 | 0 | 0 | 0 | 0 | 168,104 |
| `TCA_HS_CODE_EVIDENCE` | 168,104 | 168,104 | 168,104 | 0 | 0 | 0 | 0 | 168,104 |
| `TCA_HS_EDITION` | 13 | 11 | 12 | 0 | 2 | 0 | 0 | 11 |
| `TCA_STANDARD_ITEM_SPEC` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `TCA_TARIFF_ENTRY` | 674,545 | 294,329 | 294,329 | 0 | 357,439 | 22,777 | 0 | 294,329 |
| `TCA_TRADE_MEASURE` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `TCA_TRADE_MEASURE_EVIDENCE` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

문서별 유효기간은 기준일 현재 유효 0, 과거 0, 예정 0, 판단 불가 2건이다. 같은 문서의 기간 겹침 쌍은 0이지만, 문서마다 버전이 하나이고 시작일이 모두 NULL이므로 겹침·공백·동일 시작일 중복 여부를 실제 이력 데이터로 판정할 수 없다. 문서와 하위 위치의 기간 불일치도 두 수준 모두 기간이 NULL이라 판정 불가다.

두 문서에 공포·개정 일자는 있으나 `EFFECTIVE_FROM`은 없다. 공포일, 수집일, 파일 공개일은 시행일과 다른 사실이므로 이를 시작일로 대체하면 안 된다. 품목분류 결정 사례·참고자료처럼 규정의 시행기간 자체가 없는 유형은 `EVENT_ON` 또는 별도 날짜 성격으로 분류하고 유효기간 NULL과 의미를 구분해야 한다.

문서 외 기간 컬럼은 `TCA_TARIFF_ENTRY`, `TCA_HS_EDITION` 등 11개 테이블에 있다. 관세율 중 날짜가 확인된 380,216행과 HS 판본 2행은 현재 기존 `EFFECTIVE_TO_EXCL` 의미를 사용한다. 사용자 방향대로 종료일 미포함을 유지하면 이전 계획의 `EFFECTIVE_TO` 변환을 적용할 이유가 없다.

## 8. 버전 관련 전체 컬럼 및 제약조건

| 컬럼·구조 | 현재 위치 | 사용 목적 및 조사 결과 | 1차 판단 |
|---|---|---|---|
| `DOCUMENT_ID` | `TCA_DOCUMENT`, `TCA_DOCUMENT_VERSION`, `TCA_DOCUMENT_LOCATION`, `TCA_DOCUMENT_CHUNK`, `TCA_DOC_VERSION_ARTIFACT`, `TCA_CLASSIFICATION_DECISION_EVIDENCE` | 부모·판본·자식 문서 참조 키 | 유지. 평탄화 후 문서 유효기간 행 단위 키로 사용 |
| `DOCUMENT_KEY` | `TCA_DOCUMENT` | 출처 안의 안정 문서 계열 키. 현재 `(DATA_SOURCE_ID, DOCUMENT_KEY)` UK | 유지. 여러 판본 행을 허용하도록 유일성 설계 변경 |
| `VERSION_NO` | 버전, 위치, 청크, 파일 연결, 결정 근거 테이블 (5개) | 버전 PK/UK/인덱스와 조인 키 | 문서 업무 판본 구분 용도로 제거 검토 |
| `VERSION_KEY` | `TCA_DOCUMENT_VERSION` | 실제 값은 고시 번호/개정일 기반 짧은 키 | 컬럼 삭제 후보. 공식 개정 식별값으로 필요한 정보는 원천 표기에서 보존 |
| `PRIOR_VERSION_NO` | `TCA_DOCUMENT_VERSION` | 같은 문서 내부 판본 연결 | 컬럼·인덱스 삭제 후보. 법적 관계를 대체할 사실 데이터가 있는지 결정 필요 |
| `SOURCE_REVISION_REF` | `TCA_DOCUMENT_VERSION` | 원천에 명시된 고시·개정 표기 | 기술 버전 번호가 아니므로 이동·유지 권고 |
| `EXTRACTION_VERSION` | `TCA_DOCUMENT_VERSION` | 추출기 및 추출 정책 버전 | 기술 처리 버전. 유지 |
| `CHUNK_POLICY_KEY` | `TCA_DOCUMENT_CHUNK` | 청킹 정책 및 입력 정책 식별 | 기술 처리 버전. 유지하며 복합 PK에 포함 |
| `DERIVATION_VERSION` | `TCA_HS_CODE_EVIDENCE` | 품목 코드 파생 규칙 버전 | 기술 처리 이력. 문서 판본과 분리해 유지 |
| `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 11개 테이블 | 업무 유효 구간. 문서 버전 2행과 위치 2,469행은 전부 NULL | 반개구간으로 사용. NULL 시작은 미확정 |

관련 제약은 부록 B에 전체 목록을 넣었다. 핵심은 `PK_TCA_DOCUMENT_VERSION(DOCUMENT_ID, VERSION_NO)`, `UK_TCA_DOCUMENT_VERSION_DOCUMENT_ID_VERSION_KEY`, `CK_TCA_DOCUMENT_VERSION_VERSION_NO`, 위치·청크의 `VERSION_NO` 포함 복합 PK, 파일 연결 PK, 결정 근거의 UK·인덱스다. 실제 제약에는 사용자 정의 물리 FK가 없다.

이름에 VERSION이 포함된 모든 값을 삭제 대상으로 보지 않는다. 특히 `EXTRACTION_VERSION`, `CHUNK_POLICY_KEY`, `DERIVATION_VERSION`, 공식 품목분류 `EDITION_KEY`는 문서의 법적 유효기간과 역할이 다르다.

## 9. 테이블별 논리 참조 관계

| 부모 | 자식 | 현재 키·용도 | 실측 고아 |
|---|---|---|---:|
| `TCA_DATA_SOURCE` | `TCA_DOCUMENT` | `DATA_SOURCE_ID` | 0 |
| `TCA_DOCUMENT` | `TCA_DOCUMENT_VERSION` | `DOCUMENT_ID` | 0 |
| `TCA_DOCUMENT_VERSION` | `TCA_DOCUMENT_LOCATION` | `DOCUMENT_ID, VERSION_NO` | 0 |
| `TCA_DOCUMENT_VERSION` | `TCA_DOCUMENT_CHUNK` | `DOCUMENT_ID, VERSION_NO` | 0 |
| `TCA_DOCUMENT_VERSION` | `TCA_DOC_VERSION_ARTIFACT` | `DOCUMENT_ID, VERSION_NO` | 0 |
| `TCA_SOURCE_ARTIFACT` | `TCA_DOC_VERSION_ARTIFACT` | `SOURCE_ARTIFACT_ID` | 0 |
| `TCA_SOURCE_ARTIFACT` | `TCA_DOCUMENT_LOCATION` | 각 위치가 참조하는 원문 파일 | 0 |
| `TCA_DOCUMENT_LOCATION` | `TCA_DOCUMENT_LOCATION` | 같은 판본의 `PARENT_LOCATION_NO` | 0 |
| `TCA_DOCUMENT_LOCATION` | `TCA_DOCUMENT_CHUNK` | 시작·끝 위치 번호 | 0 |
| `TCA_DOCUMENT_LOCATION` | `TCA_CLASSIFICATION_DECISION_EVIDENCE` | 문서·버전·위치 근거 | 0 |
| `TCA_CLASSIFICATION_DECISION` | `TCA_CLASSIFICATION_DECISION_EVIDENCE` | 결정별 원문 근거 행 | 0 |

분류 근거 테이블은 최초 5개 대상에는 없지만 문서 판본 참조 때문에 반드시 변경 범위에 포함해야 한다. Oracle 그래프 전용 `TCA_GRAPH_*` 테이블 5개는 2026-12-11에 0행 상태로 삭제된 것으로 프로젝트 문서에 기록되어 있으며 활성 스키마 목록에는 없다. Neo4j 적재는 현재 문서상 미구현이다.

## 10. 소스코드 영향도 분석

유효기간 기반 RAG와 특정 기준일 검색까지 포함한 예상 영향은 **현재 실행 코드 9개 파일**이다. 그중 스키마 이름과 버전 키를 직접 참조하는 파일은 4개다. 검색 SQL 수정만으로 역사 기준일 조회가 완성되지 않으므로 검색 결과 캐시와 사용자 입력까지 추적했다.

| 파일 | 함수·구간 | 현재 용도 | 변경 영향·예상 방향 | 난이도 / 위험 |
|---|---|---|---|---|
| `../data_pipeline/load_documents.py` | `save_document()` 76행, `main()` 133행 | 문서, 버전, 원문 연결, 위치를 각각 적재. `VERSION_KEY`로 `VERSION_NO` 계산 | 판본별 `TCA_DOCUMENT` 행과 기간·사실 표기를 적재. 두 문서 모두 시행 시작 NULL 유지. 위치의 문서 ID를 판본 행 ID로 매핑 | 높음 / 이력 중복 또는 데이터 덮어쓰기 |
| `../data_pipeline/build_chunks.py` | `save_chunks()` 147행, `pending_embeddings()` 179행, `embed()` 190행 | 전문 조회와 청크 PK·벡터 갱신 키에 `VERSION_NO` 포함 | 문서 ID·청크 정책·청크 번호로 조회·저장하고 기존 벡터 키 매핑 | 중간 / 벡터를 다시 만들 필요는 없으나 키를 잘못 옮기면 검색 누락 |
| `../data_pipeline/verify_load.py` | `expected_counts()` 22행, `ZERO_QUERIES` 52행 이후 | 구버전 테이블별 건수·조인·벡터 검증 | 통합 후 기대 행 수, 문서 기간 범위, 새 논리 참조와 벡터 동일성 검증으로 변경 | 중간 / 낡은 검증이 새 모델을 거짓 실패 처리 |
| `../simple/trade_repository.sql` | `select_chunks` 23행, `select_chunks_by_vector` 48행, `select_decisions` 56행, 관세 기간 조건 113행 | 버전·위치·근거 조인, 문서 URL은 버전 테이블에서 가져옴. 문서 검색에는 유효일 필터가 없음 | 버전 조인 제거, `DOCUMENT_ID, LOCATION_NO` 조인, 동일 기준일 조건을 키워드/벡터 검색에 적용. 관세율 검색도 기준일 bind 사용 검토 | 높음 / BM25·벡터의 날짜 기준이 달라지면 결과 일관성 저하 |
| `../simple/trade_repository.py` | `load_chunks()` 152행, `search_chunks_by_vector()` 158행, `decision_documents()` 173행, `rates_for()` 220행 | Mapper SQL 실행·검색 레코드 변환 | `as_of_date`를 SQL bind로 전달하고 결과 ID를 새 복합키에 맞춰 관리 | 중간 / 날짜 누락·잘못된 기본값 |
| `../simple/trade_search_service.py` | `Corpus`, `search()`, `retrieve()` 96·171·320행 | 전체 청크를 메모리 Corpus에 올리고 키워드·벡터 검색 | 기준일이 달라질 때 캐시를 분리하거나 날짜 필터가 반영된 Corpus 생성. 최신/과거 검색 동일 조건 적용 | 높음 / 캐시된 전체 청크가 기간 필터를 우회할 수 있음 |
| `../simple/trade_controller.py` | `TradeController.run()` 61행, `answer_trade_question()` 100행 | 화면·CLI 공통 실행 진입점 | 기준일을 선택값으로 받아 검색·답변·출처 경로에 전달 | 낮음~중간 / 호출 계약 누락 |
| `../simple/main.py` | CLI `main()` 63행 | 질문 및 검색 전용 옵션 처리 | 선택적 `--as-of-date` 인자와 ISO 날짜 검증 추가 검토 | 낮음 / 날짜 형식과 기본 기준일 |
| `../simple/result_view.py` | `run_app()` 181행, 실행 호출 208행 | Streamlit 질문 제출과 결과 표시 | 현재 기준일 기본값, 과거 기준일 선택, 미확정 문서의 표시 정책 적용 | 중간 / 불확정 문서를 현행 규정처럼 보일 위험 |

**별도 테스트 영향:** `tests/trade_oracle/test_trade_tca_database.py`는 Oracle 통합 테스트에서 704/183 청크, 검색·근거·세율 결과를 확인한다. 새 모델에 맞춰 조인과 기간 경계 검증을 갱신해야 한다. 실DB 통합 스위치는 이번 조사에서 실행하지 않았다. `tests/trade_oracle/test_trade_tca_simple.py`의 청킹 구간 검사는 본문·정책이 그대로면 유지할 수 있다.

**문서·DDL 영향:** 프로젝트 `docs/database/02_ENTITY_TABLE_DESIGN.md`, `03_ERD_PHYSICAL_DESIGN.md`, `04_RAG_GRAPHRAG_DESIGN.md`, `05_TABLE_SPECIFICATION.md`, `ORACLE_GUIDE.md`는 변경 적용 후 새 구조에 맞춰 갱신 대상이다. `database/oracle/trade_compliance_assistant/21_verify_history_redesign.sql`부터 `25_restore_history_redesign.sql`까지의 제안 SQL과 `06~09` 구축 DDL은 기존 제안 설계의 종료일 의미를 포함해 재검토해야 한다. `03_create_tca_review_model.sql`은 이전 그래프 포함 모델을 정의하므로 현재 27개 테이블의 정본으로 사용하면 안 된다.

현재 `load_reference_data.py`와 `load_tariff_data.py`는 `EFFECTIVE_TO_EXCL`에 맞춰 경계일을 저장한다. 이번 요청대로 반개구간을 유지하면 종료일 포함 변환을 위해 수정할 필요가 없다. 2026-12-11 미적용 계획은 이 두 파일을 포함해 `EFFECTIVE_TO`로 바꾸도록 했다. 그 부분은 이번 설계 방향과 충돌한다.

GraphRAG는 Oracle `TCA_GRAPH_*` 테이블 없이 Neo4j 적재 때 원천 업무 행에서 만들도록 설계되어 있으나 적재기는 미구현이다. 기존 실제 GraphRAG 소스에서 이 다섯 테이블에 의존하는 코드는 이번 검색에서 찾지 못했다. 향후 그래프 노드 키를 문서 위치 번호만큼 바꾸고, 문서·관계 속성에 같은 유효기간을 싣고, 기준일 필터를 Neo4j 조회에도 적용해야 한다.

## 11. 삭제·유지·통합·변경 검토 대상

| 구분 | 대상 | 판단 |
|---|---|---|
| 통합 후보 | `TCA_DOCUMENT_VERSION`의 제목·발행자·URL·판본 표기·본문·본문 해시·상태·유효기간 | 판본별 한 행으로 `TCA_DOCUMENT`에 통합. 이 테이블 행을 “문서 계열”이 아닌 “특정 원문·유효기간 행”으로 정의 |
| 통합 후보 | `TCA_DOC_VERSION_ARTIFACT` | 별도 교차 테이블로 없애기 전에 첨부 다중성·역할을 검토. 현재 2건만으로는 향후 여러 파일 첨부를 배제할 수 없음. 기본 제안은 `TCA_DOCUMENT_ARTIFACT(DOCUMENT_ID,SOURCE_ARTIFACT_ID,ARTIFACT_ROLE)`로 유지 |
| 삭제 후보 | `VERSION_NO`, `VERSION_KEY`, `PRIOR_VERSION_NO`와 관련 PK·UK·CHECK·인덱스 | 문서 업무 판본 번호·내부 판본 해시 제거 범위. 기존 키를 쓰는 하위 4개 테이블과 근거 테이블을 함께 바꿔야 함 |
| 유지 | `SOURCE_REVISION_REF` | 고시번호·개정 표기라는 원천 사실. `TCA_DOCUMENT`로 이동 권고 |
| 유지 | `EXTRACTION_VERSION`, `CHUNK_POLICY_KEY`, `DERIVATION_VERSION` | 추출·청킹·파생 처리의 기술 버전으로 문서의 법적 이력과 분리 |
| 유지·역할 변경 | `DOCUMENT_ID`, `DOCUMENT_KEY` | `DOCUMENT_ID`는 판본/유효기간 행 PK, `DOCUMENT_KEY`는 동일 문서 계열을 묶는 안정 키 |
| 유지 검토 | 위치의 `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 현재 2,469행 모두 NULL. 하위 조항의 개별 시행일이 문서 기간과 다를 수 있어 제거보다 상속/override 의미 정의 권고 |
| 유지 검토 | 위치의 `SOURCE_ARTIFACT_ID` | 현재 2,469건 모두 판본 파일과 맞음. 위치별 PDF·부속파일의 페이지를 보존하려면 필요 |
| 유지 | `CHUNK_BODY`, 해시, 벡터, 오프셋, 위치 번호 | 이관 대상. 문서 키 재구성 외에는 값 재생성하지 않음 |
| 변경 | `UK_TCA_DOCUMENT_DATA_SOURCE_ID_DOCUMENT_KEY` | 계열 키 단독 UK는 개정 행 여러 개와 충돌. 공식 개정 식별 방식 결정 뒤 유일 키를 설계 |
| 변경 | 관세·HS 포함 전 스키마 기간 쿼리 | 사용자 지정 `[from,to)` 의미로 정규화. 기존 `EFFECTIVE_TO_EXCL`은 유지 권고 |

## 12. 변경 후 ERD 제안 (TO-BE)

**제안:** `TCA_DOCUMENT` 한 행을 하나의 원문 내용과 그 원문에 확인된 유효기간으로 정의한다. 같은 법령·고시 계열의 현재/과거 행은 동일 `DOCUMENT_KEY`로 묶고 행마다 다른 `DOCUMENT_ID`를 갖는다. 날짜가 없으면 NULL로 둔다.

```mermaid
erDiagram
    TCA_DATA_SOURCE ||--o{ TCA_DOCUMENT : "DATA_SOURCE_ID 논리 참조"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_LOCATION : "DOCUMENT_ID"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_CHUNK : "DOCUMENT_ID"
    TCA_DOCUMENT ||--o{ TCA_DOCUMENT_ARTIFACT : "DOCUMENT_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOCUMENT_ARTIFACT : "SOURCE_ARTIFACT_ID"
    TCA_SOURCE_ARTIFACT ||--o{ TCA_DOCUMENT_LOCATION : "위치별 파일 참조"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_LOCATION : "PARENT_LOCATION_NO"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_DOCUMENT_CHUNK : "FIRST/LAST_LOCATION_NO"
    TCA_CLASSIFICATION_DECISION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "CLASSIFICATION_DECISION_ID"
    TCA_DOCUMENT_LOCATION ||--o{ TCA_CLASSIFICATION_DECISION_EVIDENCE : "DOCUMENT_ID, LOCATION_NO"

    TCA_DOCUMENT {
        varchar DOCUMENT_ID PK
        varchar DOCUMENT_KEY
        varchar REVISION_REF
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
        clob EXTRACTED_BODY
        varchar BODY_HASH
        varchar EXTRACTION_VERSION
    }
    TCA_DOCUMENT_LOCATION {
        varchar DOCUMENT_ID PK
        number LOCATION_NO PK
        varchar SOURCE_ARTIFACT_ID
        number PARENT_LOCATION_NO
        date EFFECTIVE_FROM
        date EFFECTIVE_TO_EXCL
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
```

`REVISION_REF`는 공식 원천 판본 표기를 뜻하는 개념 표기다. 실제 컬럼명과 유일성은 미확정이며, 기존 `VERSION_KEY`를 이름만 바꿔 남긴다는 결정이 아니다. `SOURCE_REVISION_REF`를 보존하거나 공식 문서 번호를 정규화하는 방식을 먼저 정해야 한다. `BODY_HASH`는 콘텐츠 동일성·재수집 확인에 쓰고 법적 판본 식별자로 단독 사용하지 않는다.

시작일 포함·종료일 미포함 기준일 조건은 아래 형태다. 시작일을 알 수 없는 행은 현행 유효 문서로 계산하지 않는다.

```sql
EFFECTIVE_FROM IS NOT NULL
AND EFFECTIVE_FROM <= :AS_OF_DATE
AND (EFFECTIVE_TO_EXCL IS NULL OR :AS_OF_DATE < EFFECTIVE_TO_EXCL)
```

날짜 개념이 없는 판례·분류사례·참고자료는 유효기간과 분리한다. 그런 자료를 기본 검색에 포함할지, 별도 `DATE_BASIS`/적용 유형으로 표시할지, 또는 기준일 검색에서 제외할지 업무 규칙이 필요하다.

## 13. 변경 전후 PK·FK 비교

| 테이블 | AS-IS PK | TO-BE 제안 PK | 관계 변경 |
|---|---|---|---|
| `TCA_DOCUMENT` | `DOCUMENT_ID` | `DOCUMENT_ID` (판본 행별 발급) | `(DATA_SOURCE_ID,DOCUMENT_KEY)` UK를 다중 판본과 양립하도록 재설계 |
| `TCA_DOCUMENT_VERSION` | `(DOCUMENT_ID,VERSION_NO)` | 테이블 통합으로 제거 | 본문·메타데이터·기간을 문서 행으로 이동 |
| `TCA_DOCUMENT_LOCATION` | `(DOCUMENT_ID,VERSION_NO,LOCATION_NO)` | `(DOCUMENT_ID,LOCATION_NO)` | 문서가 직접 부모가 됨 |
| `TCA_DOCUMENT_CHUNK` | `(DOCUMENT_ID,VERSION_NO,CHUNK_POLICY_KEY,CHUNK_NO)` | `(DOCUMENT_ID,CHUNK_POLICY_KEY,CHUNK_NO)` | 정책 버전은 청크 PK에 유지 |
| `TCA_DOC_VERSION_ARTIFACT` | `(DOCUMENT_ID,VERSION_NO,SOURCE_ARTIFACT_ID)` | 권고: `TCA_DOCUMENT_ARTIFACT(DOCUMENT_ID,SOURCE_ARTIFACT_ID)` | 다중 첨부 역할·행 유지 |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `(CLASSIFICATION_DECISION_ID,EVIDENCE_NO)` | 유지 | UK·검색 인덱스에서 `VERSION_NO` 제거, 위치 참조는 `(DOCUMENT_ID,LOCATION_NO)` |
| 물리 FK | 0 | 0 권고 | 논리 관계·고아 검사로 관리. 승인 없이 신규 FK 추가하지 않음 |

TO-BE의 UK는 공식 판본 식별 정보에 대한 결정 뒤 확정한다. `EFFECTIVE_FROM`만 UK에 넣으면 같은 날 효력이 시작되는 정정/재수집을 구분할 수 없다.

## 14. 기존 데이터 보존 및 이관 방안

1. 현재 자료의 일관된 읽기 전용 기준 스냅샷, 테이블 행 수, 문서·위치·청크 키, 본문/청크 해시, 벡터 차원, 논리 참조 결과를 보존한다.
2. `(OLD_DOCUMENT_ID, OLD_VERSION_NO) → NEW_DOCUMENT_ID` 매핑을 준비한다. 현재는 문서별 버전 하나라 기존 `DOCUMENT_ID`를 그대로 유지할 수 있다. 향후 복수 판본에서는 기존 `DOCUMENT_ID`만으로 여러 새 행을 만들 수 없으므로 각 판본에 새 ID를 발급하고 매핑을 남긴다.
3. `EXTRACTED_BODY`, `BODY_HASH`, `EXTRACTION_VERSION`, 모든 위치의 원문 본문·오프셋·파일 페이지, 청크 본문·해시·정책·오프셋, 벡터와 벡터 생성 메타데이터를 SQL 행 복사로 보존한다.
4. `TCA_DOCUMENT_ARTIFACT`로 옮길 때 원본 `SOURCE_ARTIFACT_ID`, 파일 역할, 수집·해시 메타데이터를 보존한다. 위치별 파일 식별은 현행 위치 행에서 함께 옮긴다.
5. 685개 분류 결정 근거를 새 `(DOCUMENT_ID, LOCATION_NO)` 위치로 매핑하고, 청크의 첫/끝 위치와 부모 위치를 검증한다.
6. 원문·위치·청크·벡터 값과 기존 행 수를 비교한다. 벡터 차원 1,536, 해시, 자체 검색 1위, 대표 current/as-of 날짜 경계, 키워드·벡터 동일 필터를 확인한다.
7. 새 모델 검증과 검색 비교가 끝나도 기존 테이블을 즉시 삭제하지 않는다. 애플리케이션을 이전 구조로 되돌릴 수 있는 기간 동안 원본을 보존하고, 구조 제거는 별도 승인 뒤 실행한다.

현재 887개 벡터는 청크 내용·검색 입력·임베딩 모델·차원이 변하지 않으면 그대로 이전할 수 있다. 문서 키 변경은 벡터 생성과 별개다. 임베딩 API 호출이나 청크 재생성은 이관에 필요하지 않다.

## 15. 임베딩 재생성 필요 여부

**현재 자료를 구조만 이관할 때 재생성 불필요.** `TCA_DOCUMENT_CHUNK`의 887개 벡터를 값 그대로 복사하고 `DOCUMENT_ID`, `VERSION_NO`의 키 매핑만 반영하면 된다. 현재 모든 청크에 1,536차원 벡터, 본문 해시, 검색 입력 해시가 존재한다.

`CHUNK_POLICY_KEY`, `EXTRACTION_VERSION`, `BODY_HASH`, `SEARCH_TEXT_HASH`, 임베딩 모델·차원 정보는 판본 식별과 별개로 보존한다. 본문 또는 실제 임베딩 입력을 바꾸거나 청킹 정책·모델을 바꾸는 경우에만 별도 영향 검토와 승인을 거친다.

## 16. 예상 작업 순서

1. 미확정 사항(유효기간 적용 유형, 공식 판본 식별, 정정 처리, 조항별 override)을 결정한다.
2. Oracle DDL·문서·수집 매핑·RAG 조회·Neo4j 속성의 TO-BE 설계를 함께 확정한다.
3. 기존 데이터를 보존할 이관 키와 데이터 검증 SQL을 승인받아 작성한다.
4. 별도 승인 뒤 비파괴 백업/매핑과 새 구조를 준비하고 본문·위치·청크·벡터를 복사한다.
5. 고아·중복·기간·해시·벡터 결과와 current/as-of 경계 검색을 검증한다.
6. 애플리케이션과 데이터 검증 코드를 전환하고 RAG 결과를 비교한다.
7. GraphRAG 적재가 구현되는 시점에 같은 유효기간을 노드·관계 및 조회 기준일에 반영한다.
8. 되돌리기 보존 기간을 지난 뒤 별도 승인으로 옛 구조 제거 여부를 결정한다.

기존 `TRADE_ORACLE_HISTORY_REDESIGN.md` 계획에 작성된 SQL은 이 단계의 승인이나 실행 근거가 아니다. 해당 계획은 `EFFECTIVE_TO`를 종료일 포함 값으로 사용하고 기존 `EFFECTIVE_TO_EXCL`을 변환·삭제하도록 제안한다. 이번 요청에서 지정한 반개구간과 맞지 않으므로 이 SQL을 그대로 적용할 수 없다.

## 17. 위험 요소 및 롤백 방안

| 위험 | 결과 | 권고 |
|---|---|---|
| 판본 ID를 `DOCUMENT_KEY`와 혼동 | 여러 유효기간 행이 충돌하거나 자식이 잘못된 원문을 참조 | `DOCUMENT_ID`는 행 키, `DOCUMENT_KEY`는 계열 키로 정의하고 모든 구버전 복합키를 매핑 |
| 종료일 경계를 inclusive로 변경 | 1일의 검색 누락·중복, 기존 관세율 기간과 날짜 조건 불일치 | `EFFECTIVE_TO_EXCL`을 유지하고 `[from,to)` 조건을 전 테이블에서 통일 |
| NULL 시작일을 생성일·공포일로 보정 | 근거 없는 현행 규정 판정 | NULL 보존, 미확정 상태 표현, 날짜 없는 유형별 검색 정책 결정 |
| 문서 전체 기간이 조항별 기간 차이를 덮음 | 일부 조항의 과거 검색 오류 | 위치별 override 또는 별도 기간 관계를 유지·정의 |
| 동일 시작일 재수집을 새 유효판본으로 취급 | 중복 현행 행과 검색 불확실성 | 법적 개정과 파일/추출 정정을 구분하고 원천 참조·본문 해시·수집 시점을 함께 판단 |
| 위치 파일 연결 테이블을 단일 ID 컬럼으로 단순화 | 여러 첨부·부속 파일의 관계 손실 | 역할을 가진 연결 테이블 유지 권고, 위치별 `SOURCE_ARTIFACT_ID` 유지 검토 |
| 키워드·벡터 검색의 기간 조건 차이 | 기준일에 따라 검색 결과가 달라짐 | 같은 기준일 조건을 SQL 두 경로와 Corpus 캐시에 적용 |
| Oracle DDL의 자동 커밋 | 중간 실패 시 단순 ROLLBACK 불가 | 신규/백업 테이블 유지, 검증 단계별 실행, 이전 테이블 제거는 별도 승인 후 처리 |

롤백은 기존 테이블·코드를 검증 기간 동안 유지하고 앱을 구 SQL로 되돌리는 방식이 안전하다. `DROP`, `TRUNCATE`, 전체 `DELETE`를 전제로 한 복구 계획은 사용하지 않는다. 데이터 교체는 새 ID 맵과 행 복사 결과를 보존한 상태에서 진행한다.

## 18. 추가로 결정해야 할 설계 사항

1. 날짜가 없는 `CLASSIFICATION_DECISION`, 판례, 참고자료를 현행 규정 검색에 포함할지, 별도 참고자료로 포함할지.
2. `EFFECTIVE_TO_EXCL IS NULL`을 종료 미확정으로 표시할 UX와 유효 검색 조건.
3. `DOCUMENT_KEY` 안정성 범위와 `DATA_SOURCE_ID` 변경 시 계열 동일성 처리.
4. 공식 개정 식별자를 `SOURCE_REVISION_REF` 원문으로 둘지, 정규화된 별도 업무 키로 둘지.
5. 같은 시행 시작일에 공식 본문 정정·재수집이 생길 때 법적 유효행과 관측/추출 이력을 어떻게 분리할지. `SOURCE_ARTIFACT`는 파일 관측을 보존하지만 이전 추출 CLOB까지 보존하지는 않는다.
6. 서로 다른 공식 개정의 시행 시작일이 같거나 기간이 겹칠 때 적용 우선순위.
7. 하위 조문에만 적용되는 시행일을 `TCA_DOCUMENT_LOCATION` override로 둘지 별도 관계로 분리할지.
8. 한 판본당 여러 첨부 원문을 허용하고 위치가 각 파일을 계속 가리키게 할지.
9. Oracle 사용자 문서·세율까지 하나의 `:AS_OF_DATE`로 묶을지, 관세·규정·사례별 기준일을 구분할지.
10. 기간 중복 검사를 동시 적재까지 안전하게 보장할 방법. 단순 사전 SELECT만으로 동시 실행은 막지 못한다.
11. 신규 revision 행에 기존 `DOCUMENT_ID`를 유지할 범위와 외부 참조 변경을 추적할 매핑 보존 기간.
12. 내재 기간을 GraphRAG로 복제할 때 과거 시점 그래프 조회 성능과 재생성 범위.

## 19. 조사 중 실행한 조회 SQL 목록

모든 DB 조사는 조회 전용이다. 메타데이터 SQL은 Oracle `ALL_*` 딕셔너리에서 스키마 소유자 `TRADE_COMPLIANCE_ASSISTANT`로 제한했다. 전체 행 수는 조회된 테이블 목록의 각 이름에 대해 아래 `COUNT(*)`를 반복했다.

### 19.1 접속·권한·기능 확인

```sql
SELECT USER,
       SYS_CONTEXT('USERENV', 'DB_UNIQUE_NAME'),
       SYS_CONTEXT('USERENV', 'CON_NAME')
FROM DUAL;

SELECT COUNT(*) FROM ALL_USERS WHERE USERNAME = :SCHEMA;
SELECT PRIVILEGE FROM SESSION_SCHEMA_PRIVS WHERE SCHEMA = :SCHEMA;
SELECT PRIVILEGE FROM SESSION_PRIVS;
SELECT VECTOR_DIMENSION_COUNT(TO_VECTOR('[1,2,3]', 3, FLOAT32)) FROM DUAL;
SELECT VECTOR_DISTANCE(TO_VECTOR('[1,0]'), TO_VECTOR('[0,1]'), COSINE) FROM DUAL;
SELECT CASE WHEN TRUE THEN 1 END FROM DUAL;
SELECT JSON_SERIALIZE(JSON('[]')) FROM DUAL;
```

후속 접속별 트랜잭션은 `SET TRANSACTION READ ONLY`로 시작했다.

### 19.2 Oracle 객체·컬럼 메타데이터

```sql
SELECT T.TABLE_NAME, C.COMMENTS
FROM ALL_TABLES T
LEFT JOIN ALL_TAB_COMMENTS C ON C.OWNER=T.OWNER AND C.TABLE_NAME=T.TABLE_NAME
WHERE T.OWNER=:SCHEMA ORDER BY T.TABLE_NAME;

SELECT C.TABLE_NAME,C.COLUMN_ID,C.COLUMN_NAME,C.DATA_TYPE,C.DATA_LENGTH,C.CHAR_LENGTH,
       C.CHAR_USED,C.DATA_PRECISION,C.DATA_SCALE,C.NULLABLE,C.DATA_DEFAULT,CC.COMMENTS
FROM ALL_TAB_COLUMNS C
LEFT JOIN ALL_COL_COMMENTS CC ON CC.OWNER=C.OWNER AND CC.TABLE_NAME=C.TABLE_NAME
                            AND CC.COLUMN_NAME=C.COLUMN_NAME
WHERE C.OWNER=:SCHEMA ORDER BY C.TABLE_NAME,C.COLUMN_ID;

SELECT C.TABLE_NAME,C.CONSTRAINT_NAME,C.CONSTRAINT_TYPE,C.STATUS,C.VALIDATED,
       C.SEARCH_CONDITION,C.R_OWNER,C.R_CONSTRAINT_NAME,CC.COLUMN_NAME,CC.POSITION
FROM ALL_CONSTRAINTS C
LEFT JOIN ALL_CONS_COLUMNS CC ON CC.OWNER=C.OWNER AND CC.CONSTRAINT_NAME=C.CONSTRAINT_NAME
WHERE C.OWNER=:SCHEMA ORDER BY C.TABLE_NAME,C.CONSTRAINT_NAME,CC.POSITION;

SELECT I.TABLE_NAME,I.INDEX_NAME,I.INDEX_TYPE,I.UNIQUENESS,I.STATUS,I.VISIBILITY,
       I.ITYP_OWNER,I.ITYP_NAME,I.PARAMETERS,IC.COLUMN_POSITION,IC.COLUMN_NAME,IC.DESCEND,
       IE.COLUMN_EXPRESSION
FROM ALL_INDEXES I
LEFT JOIN ALL_IND_COLUMNS IC ON IC.INDEX_OWNER=I.OWNER AND IC.INDEX_NAME=I.INDEX_NAME
LEFT JOIN ALL_IND_EXPRESSIONS IE ON IE.INDEX_OWNER=I.OWNER AND IE.INDEX_NAME=I.INDEX_NAME
                                AND IE.COLUMN_POSITION=IC.COLUMN_POSITION
WHERE I.OWNER=:SCHEMA ORDER BY I.TABLE_NAME,I.INDEX_NAME,IC.COLUMN_POSITION;

SELECT SEQUENCE_NAME,MIN_VALUE,MAX_VALUE,INCREMENT_BY,CYCLE_FLAG,ORDER_FLAG,CACHE_SIZE,LAST_NUMBER
FROM ALL_SEQUENCES WHERE SEQUENCE_OWNER=:SCHEMA ORDER BY SEQUENCE_NAME;
SELECT TRIGGER_NAME,TABLE_NAME,STATUS,TRIGGER_TYPE,TRIGGERING_EVENT,WHEN_CLAUSE
FROM ALL_TRIGGERS WHERE OWNER=:SCHEMA ORDER BY TRIGGER_NAME;
SELECT VIEW_NAME,TEXT_LENGTH FROM ALL_VIEWS WHERE OWNER=:SCHEMA ORDER BY VIEW_NAME;
SELECT MVIEW_NAME,CONTAINER_NAME,REFRESH_MODE,REFRESH_METHOD,BUILD_MODE,STALENESS
FROM ALL_MVIEWS WHERE OWNER=:SCHEMA ORDER BY MVIEW_NAME;
SELECT OBJECT_NAME,OBJECT_TYPE,STATUS FROM ALL_OBJECTS
WHERE OWNER=:SCHEMA AND OBJECT_TYPE IN ('PROCEDURE','FUNCTION','PACKAGE','PACKAGE BODY');
```

추가로 `ALL_TAB_COLUMNS`에서 문서/판본/기간/청킹/추출 관련 컬럼 이름을 검색했다. `TCA_DOCUMENT_CHUNK.EMBEDDING` 메타데이터는 `VECTOR`, 1,536 차원으로 확인했다.

### 19.3 테이블 수·문서·청크·참조 데이터

```sql
SELECT COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.<ALL_TABLES에서 확인한 테이블명>;

SELECT D.DOCUMENT_ID,D.DOCUMENT_KEY,D.DOCUMENT_KIND,D.SOURCE_DOC_REF,
       V.VERSION_NO,V.VERSION_KEY,V.SOURCE_REVISION_REF,V.PROMULGATED_ON,V.EVENT_ON,
       V.EFFECTIVE_FROM,V.EFFECTIVE_TO_EXCL,V.BODY_HASH,DBMS_LOB.GETLENGTH(V.EXTRACTED_BODY),
       V.EXTRACTION_VERSION,V.PROCESS_STATE,V.PRIOR_VERSION_NO
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION V ON V.DOCUMENT_ID=D.DOCUMENT_ID;

SELECT DOCUMENT_ID,VERSION_NO,COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_LOCATION
GROUP BY DOCUMENT_ID,VERSION_NO;
SELECT DOCUMENT_ID,VERSION_NO,CHUNK_POLICY_KEY,COUNT(*),COUNT(EMBEDDING)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_CHUNK
GROUP BY DOCUMENT_ID,VERSION_NO,CHUNK_POLICY_KEY;
SELECT VECTOR_DIMENSION_COUNT(EMBEDDING),COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_CHUNK
WHERE EMBEDDING IS NOT NULL GROUP BY VECTOR_DIMENSION_COUNT(EMBEDDING);
SELECT ARTIFACT_ROLE,COUNT(*) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_VERSION_ARTIFACT
GROUP BY ARTIFACT_ROLE;
SELECT DOCUMENT_ID,VERSION_NO,COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLASSIFICATION_DECISION_EVIDENCE
GROUP BY DOCUMENT_ID,VERSION_NO;
```

문서/버전 수·중복 해시·키, 아티팩트 링크, 부모 위치, 첫/끝 청크 위치, 근거 위치, 본문 오프셋 및 파일 링크 누락은 `GROUP BY`, `NOT EXISTS`, 해시 중복 조회로 각각 검사했다. 결과값은 제5·6절에 적었다.

### 19.4 기간 품질 조회

```sql
SELECT COUNT(*) ROW_COUNT,
       SUM(CASE WHEN EFFECTIVE_FROM IS NULL THEN 1 ELSE 0 END) NO_FROM,
       SUM(CASE WHEN EFFECTIVE_TO_EXCL IS NULL THEN 1 ELSE 0 END) NO_TO,
       SUM(CASE WHEN EFFECTIVE_FROM IS NOT NULL AND EFFECTIVE_TO_EXCL IS NOT NULL
                     AND EFFECTIVE_TO_EXCL<=EFFECTIVE_FROM THEN 1 ELSE 0 END) INVALID_PERIOD,
       SUM(CASE WHEN EFFECTIVE_FROM>DATE '2026-12-12' THEN 1 ELSE 0 END) FUTURE_COUNT,
       SUM(CASE WHEN EFFECTIVE_FROM<=DATE '2026-12-12'
                     AND (EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_TO_EXCL>DATE '2026-12-12')
                THEN 1 ELSE 0 END) ACTIVE_COUNT,
       SUM(CASE WHEN EFFECTIVE_FROM IS NULL THEN 1 ELSE 0 END) UNDETERMINED_COUNT
FROM TRADE_COMPLIANCE_ASSISTANT.<기간 컬럼을 가진 테이블>;
```

위 집계는 `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` 두 컬럼이 모두 있는 11개 테이블에 각각 실행했다. 문서 내부 중복 기간은 동일 `DOCUMENT_ID`의 버전 쌍을 비교했고, 날짜가 모두 NULL인 결과와 기간 표는 제7절에 기록했다.

## 20. 최종 조사 결론

**실측:** 현재 Oracle에는 문서 2건·버전 2건, 위치 2,469건, 청크와 1,536차원 임베딩 각각 887건, 판본-파일 연결 2건이 있다. 문서별 버전은 각각 1개라 모두 같은 기간 행으로 1:1 매핑 가능하다. 문서·파일·위치·청크·분류 근거 참조에서 고아 0건, 오프셋 오류 0건, 본문/청크 중복 해시 0건이다. 기간은 문서 2건과 위치 2,469건 모두 시작·종료일을 알 수 없어 현재/과거/예정 판단이 불가하다.

**제안:** `TCA_DOCUMENT`를 유효기간 행 기준으로 평탄화하고 `DOCUMENT_ID`는 행 PK, `DOCUMENT_KEY`는 계열 키로 쓴다. 위치·청크·분류 근거에서 `VERSION_NO`를 제거하고 새 ID 매핑을 통해 기존 벡터를 그대로 보존한다. `TCA_DOCUMENT_ARTIFACT` 연결은 첨부 다중성을 보존하도록 유지하고, `SOURCE_REVISION_REF`, 추출·청킹 정책 버전은 문서 판본 번호와 분리한다. 모든 조회는 `[EFFECTIVE_FROM, EFFECTIVE_TO_EXCL)`의 같은 기준일 필터를 사용한다.

현재 변경 영향은 실행 코드 9개 파일과 DB 통합 검증 1개 파일 이상이다. 다만 먼저 공식 판본 식별, 같은 시작일의 정정·재수집, 날짜 없는 자료의 검색 정책, 조항별 기간 override를 결정해야 한다. 기존에 작성된 종료일 포함형 `EFFECTIVE_TO` 재설계 SQL은 이번 종료일 미포함 요청에 맞지 않으며, 그대로 사용하지 않아야 한다.

이번 조사에서는 Oracle DDL/DML, 데이터, 기존 소스, 임베딩. 외부 AI API 호출, 데이터 수집·적재, 서비스 배포, 테스트 실행, commit/push도 하지 않았다.


## Appendix A. Complete Oracle table and column metadata

All 27 active tables and 410 columns are listed below. `VECTOR(1536)` reflects the VECTOR type and dimension in the data dictionary; all 887 stored vectors were also measured at 1,536 dimensions. Full element format could not be independently confirmed because `DBMS_METADATA.GET_DDL` was unavailable.

### `TCA_CLASSIFICATION_DECISION` (rows: 685; columns: 30)

Table comment: 품목분류 결정 정보

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `CLASSIFICATION_DECISION_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_CLASSIFICATION_DECISION.NEXTVAL), 6, '0'))` | 품목분류 결정 ID |
| 2 | `DATA_SOURCE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 출처 식별자 |
| 3 | `DECISION_KEY` | `VARCHAR2(160 CHAR)` | N | NULL | 원천 결정 식별 키 |
| 4 | `DECISION_KIND_CODE` | `VARCHAR2(40 CHAR)` | N | NULL | 결정 유형 코드 |
| 5 | `NOTICE_ENTRY_NO` | `NUMBER(10)` | Y | NULL | 고시 별표 연번 |
| 6 | `GOODS_NO` | `NUMBER(5)` | N | NULL | 연번 내 물품 순번 |
| 7 | `GOODS_UNIT_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 물품 분리 단위 코드 |
| 8 | `DECISION_REF_NO` | `VARCHAR2(160 CHAR)` | Y | NULL | 고시·결정 번호 |
| 9 | `PRIOR_REF_NO` | `VARCHAR2(500 CHAR)` | Y | NULL | 종전 결정 문서 번호 |
| 10 | `MEETING_LABEL` | `VARCHAR2(160 CHAR)` | Y | NULL | 위원회 회차 표기 |
| 11 | `AGENCY_NAME` | `VARCHAR2(160 CHAR)` | N | NULL | 결정 기관명 |
| 12 | `CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 결정 관할 영역 ID |
| 13 | `DECIDED_ON` | `DATE` | Y | NULL | 결정일 |
| 14 | `PUBLISHED_ON` | `DATE` | Y | NULL | 고시일 |
| 15 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 시행 시작일 |
| 16 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 시행 종료 경계일 |
| 17 | `APPLY_RULE_TEXT` | `CLOB` | Y | NULL | 적용일 규정 원문 |
| 18 | `DECISION_STATUS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 결정 상태 코드 |
| 19 | `STATUS_CHANGED_ON` | `DATE` | Y | NULL | 삭제·재변경 일자 |
| 20 | `SUCCESSOR_ENTRY_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 재변경 대상 연번 원문 |
| 21 | `ITEM_NAME` | `VARCHAR2(1000 CHAR)` | N | NULL | 물품명 |
| 22 | `GOODS_DESCRIPTION` | `CLOB` | Y | NULL | 물품 설명 원문 |
| 23 | `DECISION_REASON` | `CLOB` | Y | NULL | 결정 사유 원문 |
| 24 | `GOODS_FORM_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 물품 형태 코드 |
| 25 | `HEADING_RESULT_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 단일·복수 세번 코드 |
| 26 | `REVIEW_STATE` | `VARCHAR2(20 CHAR)` | N | NULL | 검토 상태 코드 |
| 27 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 28 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 29 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 30 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_CLASSIFICATION_DECISION_EVIDENCE` (rows: 685; columns: 11)

Table comment: 결정 원문 근거

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `CLASSIFICATION_DECISION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목분류 결정 ID |
| 2 | `EVIDENCE_NO` | `NUMBER(5)` | N | NULL | 근거 순번 |
| 3 | `ITEM_NO` | `NUMBER(5)` | Y | NULL | 결정 상세 순번 |
| 4 | `DOCUMENT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 문서 식별자 |
| 5 | `VERSION_NO` | `NUMBER(10)` | N | NULL | 문서 판본 순번 |
| 6 | `LOCATION_NO` | `NUMBER(10)` | N | NULL | 원문 위치 순번 |
| 7 | `EVIDENCE_ROLE` | `VARCHAR2(40 CHAR)` | N | NULL | 근거 역할 코드 |
| 8 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 9 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 10 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 11 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_CLASSIFICATION_DECISION_ITEM` (rows: 1,586; columns: 21)

Table comment: 결정 구성품별 세번

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `CLASSIFICATION_DECISION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목분류 결정 ID |
| 2 | `ITEM_NO` | `NUMBER(5)` | N | NULL | 결정 상세 순번 |
| 3 | `ITEM_SCOPE_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 전체·구성품 구분 코드 |
| 4 | `COMPONENT_NO` | `NUMBER(5)` | N | NULL | 구성품 순번(전체 0) |
| 5 | `ALTERNATIVE_NO` | `NUMBER(3)` | N | NULL | 대안 세번 순번 |
| 6 | `CODE_ROLE_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 변경 전·결정 구분 코드 |
| 7 | `COMPONENT_NAME` | `VARCHAR2(1000 CHAR)` | Y | NULL | 구성품명 |
| 8 | `COMPONENT_DESCRIPTION` | `CLOB` | Y | NULL | 구성품 설명 원문 |
| 9 | `ROLE_CODE` | `VARCHAR2(40 CHAR)` | Y | NULL | 구성품 역할 코드 |
| 10 | `HS_CODE_RAW` | `VARCHAR2(80 CHAR)` | N | NULL | 원문 세번 |
| 11 | `CODE_BASIS_RAW` | `VARCHAR2(80 CHAR)` | Y | NULL | 세번 기준 품목표 원문 |
| 12 | `CONDITION_TEXT` | `CLOB` | Y | NULL | 대안 세번 조건 원문 |
| 13 | `HS6_CODE` | `VARCHAR2(6 CHAR)` | Y | NULL | HS 6자리 코드 |
| 14 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | 현행 품목표 판본 ID |
| 15 | `HS_CODE` | `VARCHAR2(20 CHAR)` | Y | NULL | 현행 품목 코드 |
| 16 | `CURRENT_MATCH_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 현행 세번 대조 결과 코드 |
| 17 | `BASIS_TEXT` | `CLOB` | Y | NULL | 구성품 판단 근거 원문 |
| 18 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 19 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 20 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 21 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_COUNTRY` (rows: 229; columns: 10)

Table comment: 국가 및 ISO 코드 단위

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | N | NULL | ISO 3166-1 알파 3 국가 코드 |
| 2 | `COUNTRY_ALPHA2_CODE` | `VARCHAR2(2 CHAR)` | N | NULL | ISO 3166-1 알파 2 국가 코드 |
| 3 | `COUNTRY_NUMERIC_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | ISO 3166-1 숫자 3자리 코드 |
| 4 | `NAME_KO` | `VARCHAR2(200 CHAR)` | Y | NULL | 한글 국가명 |
| 5 | `NAME_EN` | `VARCHAR2(200 CHAR)` | N | NULL | 영문 국가명 |
| 6 | `OFFICIAL_REFERENCE_URL` | `VARCHAR2(1000 CHAR)` | N | NULL | 공식 국가 코드 근거 주소 |
| 7 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 8 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 9 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 10 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_CUSTOMS_TERRITORY` (rows: 12; columns: 10)

Table comment: 관세 영역

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_CUSTOMS_TERRITORY.NEXTVAL), 6, '0'))` | 관세 영역 식별자 |
| 2 | `TERRITORY_SCHEME` | `VARCHAR2(40 CHAR)` | N | NULL | 관세 영역 코드 체계 |
| 3 | `TERRITORY_CODE` | `VARCHAR2(40 CHAR)` | N | NULL | 체계 내 관세 영역 코드 |
| 4 | `NAME_KO` | `VARCHAR2(200 CHAR)` | Y | NULL | 한글 관세 영역명 |
| 5 | `NAME_EN` | `VARCHAR2(200 CHAR)` | N | NULL | 영문 관세 영역명 |
| 6 | `OFFICIAL_REFERENCE_URL` | `VARCHAR2(1000 CHAR)` | N | NULL | 공식 관세 영역 근거 주소 |
| 7 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 8 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 9 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 10 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_CUSTOMS_TERRITORY_COUNTRY` (rows: 0; columns: 10)

Table comment: 관세 영역의 구성 국가 및 적용기간

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 관세 영역 식별자 |
| 2 | `COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | N | NULL | ISO 3166-1 알파 3 국가 코드 |
| 3 | `EFFECTIVE_FROM` | `DATE` | N | NULL | 구성 적용 시작일 |
| 4 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 구성 적용 종료 경계일 |
| 5 | `SCOPE_NOTE` | `CLOB` | Y | NULL | 구성 범위와 예외 |
| 6 | `OFFICIAL_REFERENCE_URL` | `VARCHAR2(1000 CHAR)` | N | NULL | 구성 관계의 공식 근거 주소 |
| 7 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 8 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 9 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 10 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_DATA_SOURCE` (rows: 7; columns: 9)

Table comment: 원천 데이터 제공 채널

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DATA_SOURCE_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_DATA_SOURCE.NEXTVAL), 6, '0'))` | 출처 식별자 |
| 2 | `SOURCE_KEY` | `VARCHAR2(160 CHAR)` | N | NULL | 제공 채널 키 |
| 3 | `SOURCE_TITLE` | `VARCHAR2(300 CHAR)` | N | NULL | 출처명 |
| 4 | `PROVIDER_NAME` | `VARCHAR2(160 CHAR)` | N | NULL | 제공 기관명 |
| 5 | `SOURCE_URL` | `VARCHAR2(1000 CHAR)` | N | NULL | 공식 제공 주소 |
| 6 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 7 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 8 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 9 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_DOCUMENT` (rows: 2; columns: 9)

Table comment: 공식 원천의 원문 문서

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DOCUMENT_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_DOCUMENT.NEXTVAL), 6, '0'))` | 문서 식별자 |
| 2 | `DOCUMENT_KEY` | `VARCHAR2(64 CHAR)` | N | NULL | 출처 내 문서 안정 키 |
| 3 | `DOCUMENT_KIND` | `VARCHAR2(40 CHAR)` | N | NULL | 문서 유형 |
| 4 | `SOURCE_DOC_REF` | `VARCHAR2(500 CHAR)` | Y | NULL | 원천 문서 식별 표기 |
| 5 | `DATA_SOURCE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 출처 식별자 |
| 6 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 7 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 8 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 9 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_DOCUMENT_CHUNK` (rows: 887; columns: 19)

Table comment: 문서 검색 청크와 임베딩

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DOCUMENT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 문서 식별자 |
| 2 | `VERSION_NO` | `NUMBER(10)` | N | NULL | 문서 내 판본 기록 순번 |
| 3 | `CHUNK_POLICY_KEY` | `VARCHAR2(80 CHAR)` | N | NULL | 청킹 및 임베딩 입력 정책 버전 |
| 4 | `CHUNK_NO` | `NUMBER(10)` | N | NULL | 판본과 정책 내 청크 순번 |
| 5 | `START_OFFSET` | `NUMBER(19)` | N | NULL | 전체 추출 본문 기준 시작 문자 위치 |
| 6 | `END_OFFSET` | `NUMBER(19)` | N | NULL | 전체 추출 본문 기준 종료 문자 위치 |
| 7 | `CHUNK_BODY` | `CLOB` | N | NULL | 청크 인용 본문 |
| 8 | `CHUNK_BODY_HASH` | `VARCHAR2(64 CHAR)` | N | NULL | 청크 인용 본문 해시 |
| 9 | `TOKEN_COUNT` | `NUMBER(10)` | Y | NULL | 임베딩 입력 토큰 수 |
| 10 | `EMBEDDING` | `VECTOR(1536)` | Y | NULL | 청크 검색 벡터 |
| 11 | `SEARCH_TEXT_HASH` | `VARCHAR2(64 CHAR)` | Y | NULL | 벡터 생성 당시 실제 입력 해시 |
| 12 | `EMBEDDING_CREATED_AT` | `TIMESTAMP(6) WITH TIME ZONE` | Y | NULL | 청크 벡터 최초 생성 일시 |
| 13 | `EMBEDDING_UPDATED_AT` | `TIMESTAMP(6) WITH TIME ZONE` | Y | NULL | 청크 벡터 최근 생성 일시 |
| 14 | `FIRST_LOCATION_NO` | `NUMBER(10)` | N | NULL | 시작 근거 위치 식별 값 |
| 15 | `LAST_LOCATION_NO` | `NUMBER(10)` | N | NULL | 종료 근거 위치 식별 값 |
| 16 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 17 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 18 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 19 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_DOCUMENT_LOCATION` (rows: 2,469; columns: 20)

Table comment: 원문 페이지 및 조문 위치와 본문

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DOCUMENT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 문서 식별자 |
| 2 | `VERSION_NO` | `NUMBER(10)` | N | NULL | 문서 내 판본 기록 순번 |
| 3 | `LOCATION_NO` | `NUMBER(10)` | N | NULL | 판본 내 위치 순번 |
| 4 | `LOCATION_KIND` | `VARCHAR2(20 CHAR)` | N | NULL | 페이지 및 절 등 위치 유형 |
| 5 | `SOURCE_LOCATOR` | `VARCHAR2(1000 CHAR)` | N | NULL | 파일 위치 또는 원천 경로 |
| 6 | `FILE_PAGE_NO` | `NUMBER(10)` | Y | NULL | PDF 파일 내 실제 페이지 번호 |
| 7 | `PRINTED_PAGE_LABEL` | `VARCHAR2(40 CHAR)` | Y | NULL | PDF 원문 인쇄 쪽번호 |
| 8 | `OCR_USED` | `NUMBER(1)` | Y | NULL | PDF 페이지 OCR 사용 여부 |
| 9 | `START_OFFSET` | `NUMBER(19)` | N | NULL | 전체 추출 본문 기준 시작 문자 위치 |
| 10 | `END_OFFSET` | `NUMBER(19)` | N | NULL | 전체 추출 본문 기준 종료 문자 위치 |
| 11 | `LOCATION_BODY` | `CLOB` | N | NULL | 페이지 조문 또는 섹션의 추출 본문 |
| 12 | `LOCATION_BODY_HASH` | `VARCHAR2(64 CHAR)` | N | NULL | 해당 위치 추출 본문 해시 |
| 13 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 해당 위치 시행 시작일 |
| 14 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 해당 위치 시행 종료 경계일 |
| 15 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 및 응답 식별자 |
| 16 | `PARENT_LOCATION_NO` | `NUMBER(10)` | Y | NULL | 같은 판본의 상위 구조 식별 값 |
| 17 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 18 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 19 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 20 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_DOCUMENT_VERSION` (rows: 2; columns: 21)

Table comment: 원천 문서 판본 및 전체 추출 본문

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DOCUMENT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 문서 식별자 |
| 2 | `VERSION_NO` | `NUMBER(10)` | N | NULL | 문서 내 판본 기록 순번 |
| 3 | `VERSION_KEY` | `VARCHAR2(64 CHAR)` | N | NULL | 판본 및 추출 표현 식별 해시 |
| 4 | `TITLE` | `VARCHAR2(500 CHAR)` | N | NULL | 판본 제목 |
| 5 | `ISSUER_NAME` | `VARCHAR2(160 CHAR)` | Y | NULL | 원자료 기관명 |
| 6 | `CANONICAL_URL` | `VARCHAR2(1000 CHAR)` | Y | NULL | 정식 원문 확인 주소 |
| 7 | `SOURCE_REVISION_REF` | `VARCHAR2(500 CHAR)` | Y | NULL | 원천 판본 표기 |
| 8 | `PROMULGATED_ON` | `DATE` | Y | NULL | 공포 또는 발령일 |
| 9 | `EVENT_ON` | `DATE` | Y | NULL | 해석 또는 선고 일자 |
| 10 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 판본 시행 시작일 |
| 11 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 판본 시행 종료 경계일 |
| 12 | `SOURCE_UPDATED_AT` | `TIMESTAMP(6) WITH TIME ZONE` | Y | NULL | 원천 갱신 일시 |
| 13 | `EXTRACTED_BODY` | `CLOB` | Y | NULL | 추출 전체 본문 |
| 14 | `BODY_HASH` | `VARCHAR2(64 CHAR)` | Y | NULL | 추출 전체 본문 해시 |
| 15 | `EXTRACTION_VERSION` | `VARCHAR2(120 CHAR)` | Y | NULL | 추출기 및 추출 정책 버전 |
| 16 | `PROCESS_STATE` | `VARCHAR2(20 CHAR)` | N | NULL | 본문 처리 및 검토 상태 |
| 17 | `PRIOR_VERSION_NO` | `NUMBER(10)` | Y | NULL | 같은 문서의 이전 판본 기록 식별 값 |
| 18 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 19 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 20 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 21 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_DOC_VERSION_ARTIFACT` (rows: 2; columns: 8)

Table comment: 원문 판본과 원본 파일의 연결

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DOCUMENT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 문서 식별자 |
| 2 | `VERSION_NO` | `NUMBER(10)` | N | NULL | 문서 내 판본 기록 순번 |
| 3 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 및 응답 식별자 |
| 4 | `ARTIFACT_ROLE` | `VARCHAR2(30 CHAR)` | N | NULL | 본문 및 첨부 등 원본 역할 |
| 5 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 6 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 7 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 8 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_HS_CODE` (rows: 168,104; columns: 11)

Table comment: 판본별 품목 코드

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 판본 식별자 |
| 2 | `HS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 |
| 3 | `NAME_KO` | `VARCHAR2(1000 CHAR)` | Y | NULL | 대표 한글 품목분류명 |
| 4 | `NAME_EN` | `VARCHAR2(1000 CHAR)` | Y | NULL | 대표 영문 품목분류명 |
| 5 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 품목 코드 적용 시작일 |
| 6 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 품목 코드 적용 종료 경계일 |
| 7 | `PARENT_HS_CODE` | `VARCHAR2(20 CHAR)` | Y | NULL | 같은 판본 내 상위 품목 코드 식별 값 |
| 8 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 9 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 10 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 11 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_HS_CODE_EVIDENCE` (rows: 168,104; columns: 15)

Table comment: 품목 코드 원천 표기 및 파생 근거

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 판본 식별자 |
| 2 | `HS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 |
| 3 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 및 응답 식별자 |
| 4 | `SHEET_NO` | `NUMBER(5)` | N | NULL | 원천 표 번호 |
| 5 | `ROW_NO` | `NUMBER(10)` | N | NULL | 원천 행 번호 |
| 6 | `EVIDENCE_KIND` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 표기 및 파생 유형 |
| 7 | `NAME_KO` | `VARCHAR2(1000 CHAR)` | Y | NULL | 원천 한글 품목분류명 |
| 8 | `NAME_EN` | `VARCHAR2(1000 CHAR)` | Y | NULL | 원천 영문 품목분류명 |
| 9 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 원천 품목 표기 시작일 |
| 10 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 원천 품목 표기 종료 경계일 |
| 11 | `DERIVATION_VERSION` | `VARCHAR2(40 CHAR)` | Y | NULL | 품목 코드 파생 규칙 버전 |
| 12 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 13 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 14 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 15 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_HS_EDITION` (rows: 13; columns: 12)

Table comment: 품목 분류 체계 판본

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_HS_EDITION.NEXTVAL), 6, '0'))` | 품목 코드 판본 식별자 |
| 2 | `SCHEME_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 체계 |
| 3 | `EDITION_SCOPE_KEY` | `VARCHAR2(60 CHAR)` | N | NULL | 품목 분류 적용 관할 키 |
| 4 | `EDITION_KEY` | `VARCHAR2(80 CHAR)` | N | NULL | 관할 내 판본 키 |
| 5 | `EDITION_LABEL` | `VARCHAR2(160 CHAR)` | N | NULL | 판본 표기 |
| 6 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 판본 적용 시작일 |
| 7 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 판본 적용 종료 경계일 |
| 8 | `CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | 관세 영역 식별자 |
| 9 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 10 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 11 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 12 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_SOURCE_ARTIFACT` (rows: 18; columns: 25)

Table comment: 원천 공개본의 파일 및 응답

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_SOURCE_ARTIFACT.NEXTVAL), 6, '0'))` | 원천 파일 및 응답 식별자 |
| 2 | `ARTIFACT_SLOT` | `VARCHAR2(64 CHAR)` | N | NULL | 공개본 내 원본 위치 키 |
| 3 | `FILE_NAME` | `VARCHAR2(500 CHAR)` | N | NULL | 원본 파일명 |
| 4 | `MEMBER_PATH` | `VARCHAR2(1000 CHAR)` | Y | NULL | 압축 내부 상대 경로 |
| 5 | `FILE_FORMAT` | `VARCHAR2(20 CHAR)` | N | NULL | 원본 내용 형식 |
| 6 | `ORIGINAL_URL` | `VARCHAR2(1000 CHAR)` | N | NULL | 원본 확인 주소 |
| 7 | `STORAGE_URI` | `VARCHAR2(1000 CHAR)` | N | NULL | 원본 보관 주소 |
| 8 | `CONTENT_HASH` | `VARCHAR2(64 CHAR)` | N | NULL | 원본 바이트 해시 |
| 9 | `BYTE_SIZE` | `NUMBER(19)` | N | NULL | 원본 크기(바이트) |
| 10 | `COLLECTED_AT` | `TIMESTAMP(6) WITH TIME ZONE` | N | NULL | 원본 수집 일시 |
| 11 | `REQUEST_CONTEXT` | `CLOB` | Y | NULL | 인증 정보를 제외한 요청 조건 |
| 12 | `CHARACTER_ENCODING` | `VARCHAR2(40 CHAR)` | Y | NULL | 원천 문자 인코딩 |
| 13 | `DATA_SOURCE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 출처 식별자 |
| 14 | `CONTAINER_SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | ZIP 보관 컨테이너 식별 값 |
| 15 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 16 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 17 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 18 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |
| 19 | `RELEASE_KEY` | `VARCHAR2(64 CHAR)` | N | NULL | 공개본 식별 키 |
| 20 | `RELEASE_LABEL` | `VARCHAR2(200 CHAR)` | Y | NULL | 공개본 표기 |
| 21 | `SOURCE_AS_OF` | `DATE` | Y | NULL | 원천 기준일 |
| 22 | `BASIS_RAW` | `VARCHAR2(120 CHAR)` | Y | NULL | 원천 기준 시점 원문 |
| 23 | `COLLECTION_METHOD` | `VARCHAR2(40 CHAR)` | N | NULL | 수집 방법 |
| 24 | `REVIEW_STATE` | `VARCHAR2(20 CHAR)` | N | NULL | 검토 상태 코드 |
| 25 | `TERMS_NO` | `NUMBER(10)` | N | NULL | 적용 이용 조건 순번 |

### `TCA_SOURCE_TERMS` (rows: 7; columns: 19)

Table comment: 원천 이용 조건 판정 이력

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `DATA_SOURCE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 출처 식별자 |
| 2 | `TERMS_NO` | `NUMBER(10)` | N | NULL | 출처 내 판정 순번 |
| 3 | `DECISION_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 이용 조건 판정 |
| 4 | `REVIEWED_AT` | `TIMESTAMP(6) WITH TIME ZONE` | N | NULL | 판정 일시 |
| 5 | `EFFECTIVE_AT` | `TIMESTAMP(6) WITH TIME ZONE` | N | NULL | 판정 적용 일시 |
| 6 | `TERMS_URL` | `VARCHAR2(1000 CHAR)` | N | NULL | 이용 조건 확인 주소 |
| 7 | `TERMS_EVIDENCE` | `CLOB` | N | NULL | 판정 근거 |
| 8 | `ATTRIBUTION_TEXT` | `VARCHAR2(1000 CHAR)` | Y | NULL | 출처 표시 문구 |
| 9 | `DISPLAY_NOTICE` | `VARCHAR2(1000 CHAR)` | Y | NULL | 답변 표시 고지 |
| 10 | `SQL_ALLOWED` | `NUMBER(1)` | N | NULL | 정형 조회 허용 여부 |
| 11 | `RAG_ALLOWED` | `NUMBER(1)` | N | NULL | 문서 검색 허용 여부 |
| 12 | `EMBEDDING_ALLOWED` | `NUMBER(1)` | N | NULL | 임베딩 허용 여부 |
| 13 | `GRAPH_ALLOWED` | `NUMBER(1)` | N | NULL | 그래프 가공 허용 여부 |
| 14 | `EVALUATION_ALLOWED` | `NUMBER(1)` | N | NULL | 평가 허용 여부 |
| 15 | `REDISTRIBUTION_ALLOWED` | `NUMBER(1)` | N | NULL | 재배포 허용 여부 |
| 16 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 17 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 18 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 19 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_STANDARD_ITEM_NAME` (rows: 0; columns: 10)

Table comment: 품목 코드별 표준품명

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 판본 식별자 |
| 2 | `HS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 |
| 3 | `ITEM_NAME_NO` | `VARCHAR2(40 CHAR)` | N | NULL | 품목 코드 내 원천 품명 번호 |
| 4 | `ITEM_NAME` | `VARCHAR2(1000 CHAR)` | Y | NULL | 원천 일반 품명 |
| 5 | `NAME_KO` | `VARCHAR2(1000 CHAR)` | Y | NULL | 표준 한글 품명 |
| 6 | `NAME_EN` | `VARCHAR2(1000 CHAR)` | Y | NULL | 표준 영문 품명 |
| 7 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 8 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 9 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 10 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_STANDARD_ITEM_SPEC` (rows: 0; columns: 19)

Table comment: 표준품명 및 규격의 원천 관측

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 판본 식별자 |
| 2 | `HS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 |
| 3 | `ITEM_NAME_NO` | `VARCHAR2(40 CHAR)` | N | NULL | 품목 코드 내 원천 품명 번호 |
| 4 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 및 응답 식별자 |
| 5 | `SHEET_NO` | `NUMBER(5)` | N | NULL | 원천 표 번호 |
| 6 | `ROW_NO` | `NUMBER(10)` | N | NULL | 원천 행 번호 |
| 7 | `SOURCE_SPEC_NO` | `VARCHAR2(40 CHAR)` | Y | NULL | 원천 규격 번호 |
| 8 | `SOURCE_SPEC_ORDER` | `VARCHAR2(40 CHAR)` | Y | NULL | 원천 규격 순번 |
| 9 | `SPEC_NAME_KO` | `VARCHAR2(1000 CHAR)` | Y | NULL | 필수 한글 규격명 |
| 10 | `SPEC_NAME_EN` | `VARCHAR2(1000 CHAR)` | Y | NULL | 필수 영문 규격명 |
| 11 | `SPEC_VALUE` | `CLOB` | Y | NULL | 원천 규격 값 |
| 12 | `DETAIL_TEXT` | `CLOB` | Y | NULL | 세부 분류 원문 |
| 13 | `USAGE_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 용도 구분 원문 |
| 14 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 품명 및 규격 적용 시작일 |
| 15 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 품명 및 규격 적용 종료 경계일 |
| 16 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 17 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 18 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 19 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_STRATEGIC_CONTROL` (rows: 0; columns: 7)

Table comment: 전략물자 통제번호 기준

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `STRATEGIC_CONTROL_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_STRATEGIC_CONTROL.NEXTVAL), 6, '0'))` | 전략물자 통제 분류 식별자 |
| 2 | `CONTROL_SCHEME` | `VARCHAR2(40 CHAR)` | N | NULL | 통제번호 부여 체계 |
| 3 | `CONTROL_NUMBER` | `VARCHAR2(100 CHAR)` | N | NULL | 체계 내 전략물자 통제번호 |
| 4 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 5 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 6 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 7 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_STRATEGIC_LINK` (rows: 0; columns: 7)

Table comment: 품목 코드와 전략물자 통제번호의 연계

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 판본 식별자 |
| 2 | `HS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 |
| 3 | `STRATEGIC_CONTROL_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 전략물자 통제 분류 식별자 |
| 4 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 5 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 6 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 7 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_STRATEGIC_LINK_EVIDENCE` (rows: 0; columns: 14)

Table comment: 품목 코드와 통제번호 연계의 원천 근거

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 판본 식별자 |
| 2 | `HS_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 품목 코드 |
| 3 | `STRATEGIC_CONTROL_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 전략물자 통제 분류 식별자 |
| 4 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 및 응답 식별자 |
| 5 | `SHEET_NO` | `NUMBER(5)` | N | NULL | 원천 표 번호 |
| 6 | `ROW_NO` | `NUMBER(10)` | N | NULL | 원천 행 번호 |
| 7 | `SOURCE_HSK_RAW` | `VARCHAR2(60 CHAR)` | N | NULL | 원천 품목 번호 |
| 8 | `CONTROL_NUMBER_RAW` | `VARCHAR2(100 CHAR)` | N | NULL | 원천 셀에서 확인한 통제번호 |
| 9 | `NAME_KO` | `VARCHAR2(1000 CHAR)` | Y | NULL | 원천 한글 연계품명 |
| 10 | `NAME_EN` | `VARCHAR2(1000 CHAR)` | Y | NULL | 원천 영문 연계품명 |
| 11 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 12 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 13 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 14 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_TARIFF_COMPONENT` (rows: 655,326; columns: 15)

Table comment: 관세율의 검증된 수치 구성 요소

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `TARIFF_ENTRY_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 관세율 항목 식별자 |
| 2 | `COMPONENT_NO` | `NUMBER(5)` | N | NULL | 세율 항목 내 구성 순번 |
| 3 | `COMPONENT_KIND` | `VARCHAR2(20 CHAR)` | N | NULL | 세율 구성 요소 유형 |
| 4 | `RATE_PERCENT` | `NUMBER(18,8)` | Y | NULL | 종가 세율(%) |
| 5 | `UNIT_AMOUNT` | `NUMBER(22,8)` | Y | NULL | 단위당 세액 |
| 6 | `CURRENCY_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | 세액 통화 코드 |
| 7 | `QUANTITY_UNIT` | `VARCHAR2(40 CHAR)` | Y | NULL | 세액 적용 수량 단위 |
| 8 | `BASE_QUANTITY` | `NUMBER(22,8)` | Y | NULL | 세액 적용 기준 수량 |
| 9 | `COMPONENT_EXPRESSION` | `VARCHAR2(500 CHAR)` | Y | NULL | 구성 요소 계산식 표기 |
| 10 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 11 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 12 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 13 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |
| 14 | `UNIT_BASIS_CODE` | `VARCHAR2(20 CHAR)` | Y | NULL | 단위 명시 여부 코드 |
| 15 | `CONDITION_TEXT` | `CLOB` | Y | NULL | 적용 조건 원문 |

### `TCA_TARIFF_ENTRY` (rows: 674,545; columns: 36)

Table comment: 조건과 적용기간별 관세율 업무 항목

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `TARIFF_ENTRY_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_TARIFF_ENTRY.NEXTVAL), 6, '0'))` | 관세율 항목 식별자 |
| 2 | `NATIONAL_CODE_RAW` | `VARCHAR2(80 CHAR)` | N | NULL | 원천 관세 세번 표기 |
| 3 | `RATE_KIND_CODE` | `VARCHAR2(40 CHAR)` | Y | NULL | 검증된 세율 구분 코드 |
| 4 | `RATE_FORM_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 세율 표현 형식 |
| 5 | `ORIGIN_CONDITION` | `CLOB` | Y | NULL | 원산지 적용 조건 |
| 6 | `AGREEMENT_LABEL` | `VARCHAR2(500 CHAR)` | Y | NULL | 원천 협정 표기 |
| 7 | `USAGE_CODE` | `VARCHAR2(80 CHAR)` | Y | NULL | 검증된 용도세율 부호 |
| 8 | `OTHER_CONDITIONS` | `CLOB` | Y | NULL | 쿼터 등 세율 적용 조건 |
| 9 | `RATE_EXPRESSION` | `CLOB` | N | NULL | 세율 표현 원문 또는 정규 표기 |
| 10 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 세율 적용 시작일 |
| 11 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 세율 적용 종료 경계일 |
| 12 | `IMPORT_CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 수입 관세 영역 식별 값 |
| 13 | `IMPORT_COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | 원천에 명시된 수입국 식별 값 |
| 14 | `EXPORT_COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | 원천에 명시된 수출국 식별 값 |
| 15 | `ORIGIN_COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | 확인된 단일 원산지 국가 식별 값 |
| 16 | `ORIGIN_CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | 확인된 단일 원산지 관세 영역 식별 값 |
| 17 | `HS_EDITION_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | 품목 코드 판본 식별자 |
| 18 | `HS_CODE` | `VARCHAR2(20 CHAR)` | Y | NULL | 품목 코드 |
| 19 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 20 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 21 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 22 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |
| 23 | `HS6_CODE` | `VARCHAR2(6 CHAR)` | N | NULL | HS 6자리 코드 |
| 24 | `COMBINE_RULE_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 세율 결합 방식 코드 |
| 25 | `BASE_PRICE_AMOUNT` | `NUMBER(22,8)` | Y | NULL | 기준 가격 |
| 26 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 ID |
| 27 | `SHEET_NO` | `NUMBER(5)` | N | NULL | 원천 시트 번호 |
| 28 | `ROW_NO` | `NUMBER(10)` | N | NULL | 원천 행 번호 |
| 29 | `RATE_COL_NO` | `NUMBER(5)` | N | NULL | 원천 세율 열 번호 |
| 30 | `RATE_COL_LABEL` | `VARCHAR2(200 CHAR)` | Y | NULL | 원천 세율 열 제목 |
| 31 | `RATE_KIND_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 세율 구분 원문 |
| 32 | `USAGE_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 용도 원문 |
| 33 | `UNIT_TAX_RAW` | `VARCHAR2(160 CHAR)` | Y | NULL | 단위당 세액 원문 |
| 34 | `BASE_PRICE_RAW` | `VARCHAR2(160 CHAR)` | Y | NULL | 기준 가격 원문 |
| 35 | `BASIS_RAW` | `VARCHAR2(120 CHAR)` | Y | NULL | 원천 기준 시점 원문 |
| 36 | `NOTE_TEXT` | `CLOB` | Y | NULL | 원천 비고 |

### `TCA_TRADE_MEASURE` (rows: 0; columns: 15)

Table comment: 원천 범위 안에서 식별한 무역규제 조치

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `TRADE_MEASURE_ID` | `VARCHAR2(20 CHAR)` | N | `(TO_CHAR(CAST(SYSTIMESTAMP AT TIME ZONE 'Asia/Seoul' AS DATE), 'YYYYMMDD') \|\| '_' \|\| LPAD(TO_CHAR(TRADE_COMPLIANCE_ASSISTANT.SEQ_TCA_TRADE_MEASURE.NEXTVAL), 6, '0'))` | 무역규제 조치 식별자 |
| 2 | `MEASURE_KEY` | `VARCHAR2(64 CHAR)` | N | NULL | 원천 내 무역규제 조치 식별 해시 |
| 3 | `SOURCE_MEASURE_KEY` | `VARCHAR2(160 CHAR)` | Y | NULL | 원천에서 부여한 조치 번호 |
| 4 | `DIRECTION_CODE` | `VARCHAR2(20 CHAR)` | N | NULL | 대한국 및 한국 부과 구분 |
| 5 | `ITEM_NAME` | `VARCHAR2(1000 CHAR)` | Y | NULL | 규제 대상 품목명 |
| 6 | `MEASURE_TYPE_CODE` | `VARCHAR2(40 CHAR)` | Y | NULL | 확인된 규제 유형 |
| 7 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 조치 적용 시작일 |
| 8 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 조치 적용 종료 경계일 |
| 9 | `DATA_SOURCE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 출처 식별자 |
| 10 | `IMPOSING_COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | 부과 국가 식별 값 |
| 11 | `IMPOSING_CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | 부과 관세 영역 식별 값 |
| 12 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 13 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 14 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 15 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_TRADE_MEASURE_EVIDENCE` (rows: 0; columns: 19)

Table comment: 무역규제 조치의 원천 관측과 법령 표기

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `TRADE_MEASURE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 무역규제 조치 식별자 |
| 2 | `SOURCE_ARTIFACT_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 원천 파일 및 응답 식별자 |
| 3 | `SHEET_NO` | `NUMBER(5)` | N | NULL | 원천 표 번호 |
| 4 | `ROW_NO` | `NUMBER(10)` | N | NULL | 원천 행 번호 |
| 5 | `IMPOSING_AREA_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 부과 주체 원문 |
| 6 | `TARGET_AREA_RAW` | `CLOB` | Y | NULL | 규제 대상 범위 원문 |
| 7 | `ITEM_NAME_RAW` | `VARCHAR2(1000 CHAR)` | Y | NULL | 규제 품목명 원문 |
| 8 | `MEASURE_TYPE_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 규제 유형 원문 |
| 9 | `STATUS_RAW` | `VARCHAR2(200 CHAR)` | Y | NULL | 조치 상태 원문 |
| 10 | `MEASURE_SCOPE_RAW` | `CLOB` | Y | NULL | 조치 및 부과세율 원문 |
| 11 | `LEGAL_BASIS_RAW` | `CLOB` | Y | NULL | 원천 법령 참조 표기 |
| 12 | `INVESTIGATION_DATE` | `DATE` | Y | NULL | 원천 조사 개시일 |
| 13 | `EFFECTIVE_FROM` | `DATE` | Y | NULL | 원천 조치 시작일 |
| 14 | `EFFECTIVE_TO_EXCL` | `DATE` | Y | NULL | 원천 조치 종료 경계일 |
| 15 | `SOURCE_UPDATED_ON` | `DATE` | Y | NULL | 원천 조치 갱신일 |
| 16 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 17 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 18 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 19 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

### `TCA_TRADE_MEASURE_TARGET` (rows: 0; columns: 8)

Table comment: 무역규제 조치의 확인된 적용 대상

| Position | Column | Data type | Nullable | Default | Column comment |
|---:|---|---|:---:|---|---|
| 1 | `TRADE_MEASURE_ID` | `VARCHAR2(20 CHAR)` | N | NULL | 무역규제 조치 식별자 |
| 2 | `TARGET_NO` | `NUMBER(10)` | N | NULL | 조치 내 대상 순번 |
| 3 | `TARGET_COUNTRY_CODE` | `VARCHAR2(3 CHAR)` | Y | NULL | 규제 대상 국가 식별 값 |
| 4 | `TARGET_CUSTOMS_TERRITORY_ID` | `VARCHAR2(20 CHAR)` | Y | NULL | 규제 대상 관세 영역 식별 값 |
| 5 | `CREATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 등록 일시 |
| 6 | `CREATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 등록 주체 식별자 |
| 7 | `UPDATE_DATE` | `TIMESTAMP(6) WITH TIME ZONE` | N | `SYSTIMESTAMP` | 수정 일시 |
| 8 | `UPDATE_USER_ID` | `VARCHAR2(50 CHAR)` | N | NULL | 수정 주체 식별자 |

## Appendix B. All active constraints

Constraint types: P=PK, U=UK, R=FK, C=CHECK/NOT NULL. System-generated NOT NULL checks are included. Recycle-bin names outside active tables are excluded. No physical FK is present.

| Table | Constraint | Type | Ordered columns | Condition or reference | Status | Validated |
|---|---|---|---|---|---|---|
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_FORM` | CHECK/NOT NULL | `GOODS_FORM_CODE` | `GOODS_FORM_CODE IN ('SINGLE_GOODS', 'COMPOSITE', 'SET', 'UNVERIFIED')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_GOODS_UNIT` | CHECK/NOT NULL | `GOODS_NO, GOODS_UNIT_CODE, HEADING_RESULT_CODE` | `(GOODS_UNIT_CODE = 'GOODS' AND GOODS_NO > 0) OR (GOODS_UNIT_CODE = 'ENTRY_UNSPLIT' AND GOODS_NO = 0 AND HEADING_RESULT_CODE = 'UNVERIFIED')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_HEADING` | CHECK/NOT NULL | `HEADING_RESULT_CODE` | `HEADING_RESULT_CODE IN ('SINGLE', 'MULTIPLE', 'UNVERIFIED')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_KIND` | CHECK/NOT NULL | `DECISION_KIND_CODE` | `DECISION_KIND_CODE IN ('CHANGE_NOTICE', 'COMMITTEE', 'COUNCIL')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_REVIEW` | CHECK/NOT NULL | `HEADING_RESULT_CODE, REVIEW_STATE` | `REVIEW_STATE IN ('AUTO_EXTRACTED', 'NEEDS_REVIEW', 'VERIFIED', 'EXCLUDED') AND (HEADING_RESULT_CODE = 'UNVERIFIED' OR REVIEW_STATE = 'VERIFIED')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `CK_TCA_CLASSIFICATION_DECISION_STATUS` | CHECK/NOT NULL | `DECISION_STATUS_CODE` | `DECISION_STATUS_CODE IN ('ACTIVE', 'REPLACED', 'DELETED')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `PK_TCA_CLASSIFICATION_DECISION` | PK | `CLASSIFICATION_DECISION_ID` | `—` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039634` | CHECK/NOT NULL | `CLASSIFICATION_DECISION_ID` | `"CLASSIFICATION_DECISION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039635` | CHECK/NOT NULL | `DATA_SOURCE_ID` | `"DATA_SOURCE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039636` | CHECK/NOT NULL | `DECISION_KEY` | `"DECISION_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039637` | CHECK/NOT NULL | `DECISION_KIND_CODE` | `"DECISION_KIND_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039638` | CHECK/NOT NULL | `GOODS_NO` | `"GOODS_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039639` | CHECK/NOT NULL | `GOODS_UNIT_CODE` | `"GOODS_UNIT_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039640` | CHECK/NOT NULL | `AGENCY_NAME` | `"AGENCY_NAME" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039641` | CHECK/NOT NULL | `CUSTOMS_TERRITORY_ID` | `"CUSTOMS_TERRITORY_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039642` | CHECK/NOT NULL | `DECISION_STATUS_CODE` | `"DECISION_STATUS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039643` | CHECK/NOT NULL | `ITEM_NAME` | `"ITEM_NAME" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039644` | CHECK/NOT NULL | `GOODS_FORM_CODE` | `"GOODS_FORM_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039645` | CHECK/NOT NULL | `HEADING_RESULT_CODE` | `"HEADING_RESULT_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039646` | CHECK/NOT NULL | `REVIEW_STATE` | `"REVIEW_STATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039647` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039648` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039649` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `SYS_C0039650` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION` | `UK_TCA_CLASSIFICATION_DECISION_KEY` | UK | `DATA_SOURCE_ID, DECISION_KEY` | `—` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `CK_TCA_CLASSIFICATION_DECISION_EVIDENCE_ROLE` | CHECK/NOT NULL | `EVIDENCE_ROLE` | `EVIDENCE_ROLE IN ('DECISION_TEXT', 'APPLIED_RULE')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `CK_TCA_CLASSIFICATION_DECISION_EVIDENCE_SEQ` | CHECK/NOT NULL | `EVIDENCE_NO` | `EVIDENCE_NO > 0` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `PK_TCA_CLASSIFICATION_DECISION_EVIDENCE` | PK | `CLASSIFICATION_DECISION_ID, EVIDENCE_NO` | `—` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039679` | CHECK/NOT NULL | `CLASSIFICATION_DECISION_ID` | `"CLASSIFICATION_DECISION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039680` | CHECK/NOT NULL | `EVIDENCE_NO` | `"EVIDENCE_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039681` | CHECK/NOT NULL | `DOCUMENT_ID` | `"DOCUMENT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039682` | CHECK/NOT NULL | `VERSION_NO` | `"VERSION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039683` | CHECK/NOT NULL | `LOCATION_NO` | `"LOCATION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039684` | CHECK/NOT NULL | `EVIDENCE_ROLE` | `"EVIDENCE_ROLE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039685` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039686` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039687` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `SYS_C0039688` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `UK_TCA_CLASSIFICATION_DECISION_EVIDENCE_LOCATION` | UK | `CLASSIFICATION_DECISION_ID, DOCUMENT_ID, VERSION_NO, LOCATION_NO, EVIDENCE_ROLE, ITEM_NO` | `—` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `CK_TCA_CLASSIFICATION_DECISION_ITEM_CODE_ROLE` | CHECK/NOT NULL | `CODE_ROLE_CODE` | `CODE_ROLE_CODE IN ('PREVIOUS', 'DECIDED')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `CK_TCA_CLASSIFICATION_DECISION_ITEM_MATCH` | CHECK/NOT NULL | `CURRENT_MATCH_CODE, HS_CODE, HS_EDITION_ID` | `(CURRENT_MATCH_CODE = 'EXACT' AND HS_EDITION_ID IS NOT NULL AND HS_CODE IS NOT NULL) OR (CURRENT_MATCH_CODE IN ('HS6_ONLY', 'NOT_FOUND', 'UNCHECKED') AND HS_EDITION_ID IS NULL AND HS_CODE IS NULL)` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `CK_TCA_CLASSIFICATION_DECISION_ITEM_ROLE` | CHECK/NOT NULL | `ROLE_CODE` | `ROLE_CODE IS NULL OR ROLE_CODE IN ('ESSENTIAL_CHARACTER', 'OTHER')` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `CK_TCA_CLASSIFICATION_DECISION_ITEM_SCOPE` | CHECK/NOT NULL | `COMPONENT_NO, ITEM_SCOPE_CODE` | `(ITEM_SCOPE_CODE = 'WHOLE' AND COMPONENT_NO = 0) OR (ITEM_SCOPE_CODE = 'COMPONENT' AND COMPONENT_NO > 0)` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `CK_TCA_CLASSIFICATION_DECISION_ITEM_SEQ` | CHECK/NOT NULL | `ALTERNATIVE_NO, ITEM_NO` | `ITEM_NO > 0 AND ALTERNATIVE_NO > 0` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `PK_TCA_CLASSIFICATION_DECISION_ITEM` | PK | `CLASSIFICATION_DECISION_ID, ITEM_NO` | `—` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039660` | CHECK/NOT NULL | `CLASSIFICATION_DECISION_ID` | `"CLASSIFICATION_DECISION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039661` | CHECK/NOT NULL | `ITEM_NO` | `"ITEM_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039662` | CHECK/NOT NULL | `ITEM_SCOPE_CODE` | `"ITEM_SCOPE_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039663` | CHECK/NOT NULL | `COMPONENT_NO` | `"COMPONENT_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039664` | CHECK/NOT NULL | `ALTERNATIVE_NO` | `"ALTERNATIVE_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039665` | CHECK/NOT NULL | `CODE_ROLE_CODE` | `"CODE_ROLE_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039666` | CHECK/NOT NULL | `HS_CODE_RAW` | `"HS_CODE_RAW" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039667` | CHECK/NOT NULL | `CURRENT_MATCH_CODE` | `"CURRENT_MATCH_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039668` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039669` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039670` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `SYS_C0039671` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `UK_TCA_CLASSIFICATION_DECISION_ITEM_PART` | UK | `CLASSIFICATION_DECISION_ID, CODE_ROLE_CODE, COMPONENT_NO, ALTERNATIVE_NO` | `—` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `CK_TCA_COUNTRY_CODE` | CHECK/NOT NULL | `COUNTRY_ALPHA2_CODE, COUNTRY_CODE, COUNTRY_NUMERIC_CODE` | `REGEXP_LIKE(COUNTRY_CODE, '^[A-Z]{3}$', 'c') AND REGEXP_LIKE(COUNTRY_ALPHA2_CODE, '^[A-Z]{2}$', 'c') AND (COUNTRY_NUMERIC_CODE IS NULL OR REGEXP_LIKE(COUNTRY_NUMERIC_CODE, '^[0-9]{3}$', 'c'))` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `PK_TCA_COUNTRY` | PK | `COUNTRY_CODE` | `—` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039301` | CHECK/NOT NULL | `COUNTRY_CODE` | `"COUNTRY_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039302` | CHECK/NOT NULL | `COUNTRY_ALPHA2_CODE` | `"COUNTRY_ALPHA2_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039303` | CHECK/NOT NULL | `NAME_EN` | `"NAME_EN" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039304` | CHECK/NOT NULL | `OFFICIAL_REFERENCE_URL` | `"OFFICIAL_REFERENCE_URL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039305` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039306` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039307` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `SYS_C0039308` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `UK_TCA_COUNTRY_COUNTRY_ALPHA2_CODE` | UK | `COUNTRY_ALPHA2_CODE` | `—` | ENABLED | VALIDATED |
| `TCA_COUNTRY` | `UK_TCA_COUNTRY_COUNTRY_NUMERIC_CODE` | UK | `COUNTRY_NUMERIC_CODE` | `—` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `PK_TCA_CUSTOMS_TERRITORY` | PK | `CUSTOMS_TERRITORY_ID` | `—` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039313` | CHECK/NOT NULL | `CUSTOMS_TERRITORY_ID` | `"CUSTOMS_TERRITORY_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039314` | CHECK/NOT NULL | `TERRITORY_SCHEME` | `"TERRITORY_SCHEME" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039315` | CHECK/NOT NULL | `TERRITORY_CODE` | `"TERRITORY_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039316` | CHECK/NOT NULL | `NAME_EN` | `"NAME_EN" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039317` | CHECK/NOT NULL | `OFFICIAL_REFERENCE_URL` | `"OFFICIAL_REFERENCE_URL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039318` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039319` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039320` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `SYS_C0039321` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY` | `UK_TCA_CUSTOMS_TERRITORY_TERRITORY_SCHEME_TERRITORY_CODE` | UK | `TERRITORY_SCHEME, TERRITORY_CODE` | `—` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `CK_TCA_CUSTOMS_TERRITORY_COUNTRY_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `PK_TCA_CUSTOMS_TERRITORY_COUNTRY` | PK | `CUSTOMS_TERRITORY_ID, COUNTRY_CODE, EFFECTIVE_FROM` | `—` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039324` | CHECK/NOT NULL | `CUSTOMS_TERRITORY_ID` | `"CUSTOMS_TERRITORY_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039325` | CHECK/NOT NULL | `COUNTRY_CODE` | `"COUNTRY_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039326` | CHECK/NOT NULL | `EFFECTIVE_FROM` | `"EFFECTIVE_FROM" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039327` | CHECK/NOT NULL | `OFFICIAL_REFERENCE_URL` | `"OFFICIAL_REFERENCE_URL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039328` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039329` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039330` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `SYS_C0039331` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `PK_TCA_DATA_SOURCE` | PK | `DATA_SOURCE_ID` | `—` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039236` | CHECK/NOT NULL | `DATA_SOURCE_ID` | `"DATA_SOURCE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039237` | CHECK/NOT NULL | `SOURCE_KEY` | `"SOURCE_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039238` | CHECK/NOT NULL | `SOURCE_TITLE` | `"SOURCE_TITLE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039239` | CHECK/NOT NULL | `PROVIDER_NAME` | `"PROVIDER_NAME" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039240` | CHECK/NOT NULL | `SOURCE_URL` | `"SOURCE_URL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039241` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039242` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039243` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `SYS_C0039244` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DATA_SOURCE` | `UK_TCA_DATA_SOURCE_SOURCE_KEY` | UK | `SOURCE_KEY` | `—` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `PK_TCA_DOCUMENT` | PK | `DOCUMENT_ID` | `—` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039497` | CHECK/NOT NULL | `DOCUMENT_ID` | `"DOCUMENT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039498` | CHECK/NOT NULL | `DOCUMENT_KEY` | `"DOCUMENT_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039499` | CHECK/NOT NULL | `DOCUMENT_KIND` | `"DOCUMENT_KIND" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039500` | CHECK/NOT NULL | `DATA_SOURCE_ID` | `"DATA_SOURCE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039501` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039502` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039503` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `SYS_C0039504` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT` | `UK_TCA_DOCUMENT_DATA_SOURCE_ID_DOCUMENT_KEY` | UK | `DATA_SOURCE_ID, DOCUMENT_KEY` | `—` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `CK_TCA_DOCUMENT_CHUNK_CHUNK_NO` | CHECK/NOT NULL | `CHUNK_NO, TOKEN_COUNT` | `CHUNK_NO > 0 AND (TOKEN_COUNT IS NULL OR TOKEN_COUNT > 0)` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `CK_TCA_DOCUMENT_CHUNK_EMBEDDING_META` | CHECK/NOT NULL | `EMBEDDING_CREATED_AT, EMBEDDING_UPDATED_AT, SEARCH_TEXT_HASH, TOKEN_COUNT` | `(SEARCH_TEXT_HASH IS NULL AND EMBEDDING_CREATED_AT IS NULL AND EMBEDDING_UPDATED_AT IS NULL) OR (SEARCH_TEXT_HASH IS NOT NULL AND TOKEN_COUNT IS NOT NULL AND EMBEDDING_CREATED_AT IS NOT NULL AND EMBEDDING_UPDATED_AT IS NOT NULL AND EMBEDDING_UPDATED_AT >= EMBEDDING_CREATED_AT)` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `CK_TCA_DOCUMENT_CHUNK_OFFSETS` | CHECK/NOT NULL | `END_OFFSET, START_OFFSET` | `START_OFFSET >= 0 AND END_OFFSET > START_OFFSET` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `PK_TCA_DOCUMENT_CHUNK` | PK | `DOCUMENT_ID, VERSION_NO, CHUNK_POLICY_KEY, CHUNK_NO` | `—` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039550` | CHECK/NOT NULL | `DOCUMENT_ID` | `"DOCUMENT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039551` | CHECK/NOT NULL | `VERSION_NO` | `"VERSION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039552` | CHECK/NOT NULL | `CHUNK_POLICY_KEY` | `"CHUNK_POLICY_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039553` | CHECK/NOT NULL | `CHUNK_NO` | `"CHUNK_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039554` | CHECK/NOT NULL | `START_OFFSET` | `"START_OFFSET" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039555` | CHECK/NOT NULL | `END_OFFSET` | `"END_OFFSET" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039556` | CHECK/NOT NULL | `CHUNK_BODY` | `"CHUNK_BODY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039557` | CHECK/NOT NULL | `CHUNK_BODY_HASH` | `"CHUNK_BODY_HASH" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039558` | CHECK/NOT NULL | `FIRST_LOCATION_NO` | `"FIRST_LOCATION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039559` | CHECK/NOT NULL | `LAST_LOCATION_NO` | `"LAST_LOCATION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039560` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039561` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039562` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_CHUNK` | `SYS_C0039563` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `CK_TCA_DOCUMENT_LOCATION_KIND` | CHECK/NOT NULL | `LOCATION_KIND` | `LOCATION_KIND IN ('PAGE', 'SECTION', 'ARTICLE', 'PARAGRAPH', 'ITEM', 'SUBITEM', 'ADDENDUM', 'TABLE', 'TABLE_ROW', 'NOTE')` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `CK_TCA_DOCUMENT_LOCATION_LOCATION_NO` | CHECK/NOT NULL | `LOCATION_NO, PARENT_LOCATION_NO` | `LOCATION_NO > 0 AND (PARENT_LOCATION_NO IS NULL OR PARENT_LOCATION_NO <> LOCATION_NO)` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `CK_TCA_DOCUMENT_LOCATION_OFFSETS` | CHECK/NOT NULL | `END_OFFSET, START_OFFSET` | `START_OFFSET >= 0 AND END_OFFSET > START_OFFSET` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `CK_TCA_DOCUMENT_LOCATION_PAGE` | CHECK/NOT NULL | `FILE_PAGE_NO, LOCATION_KIND, OCR_USED, PRINTED_PAGE_LABEL` | `(LOCATION_KIND = 'PAGE' AND FILE_PAGE_NO IS NOT NULL AND FILE_PAGE_NO > 0 AND (OCR_USED IS NULL OR OCR_USED IN (0,1))) OR (LOCATION_KIND <> 'PAGE' AND FILE_PAGE_NO IS NULL AND PRINTED_PAGE_LABEL IS NULL AND OCR_USED IS NULL)` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `CK_TCA_DOCUMENT_LOCATION_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `PK_TCA_DOCUMENT_LOCATION` | PK | `DOCUMENT_ID, VERSION_NO, LOCATION_NO` | `—` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039530` | CHECK/NOT NULL | `DOCUMENT_ID` | `"DOCUMENT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039531` | CHECK/NOT NULL | `VERSION_NO` | `"VERSION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039532` | CHECK/NOT NULL | `LOCATION_NO` | `"LOCATION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039533` | CHECK/NOT NULL | `LOCATION_KIND` | `"LOCATION_KIND" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039534` | CHECK/NOT NULL | `SOURCE_LOCATOR` | `"SOURCE_LOCATOR" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039535` | CHECK/NOT NULL | `START_OFFSET` | `"START_OFFSET" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039536` | CHECK/NOT NULL | `END_OFFSET` | `"END_OFFSET" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039537` | CHECK/NOT NULL | `LOCATION_BODY` | `"LOCATION_BODY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039538` | CHECK/NOT NULL | `LOCATION_BODY_HASH` | `"LOCATION_BODY_HASH" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039539` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039540` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039541` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039542` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_LOCATION` | `SYS_C0039543` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `CK_TCA_DOCUMENT_VERSION_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `CK_TCA_DOCUMENT_VERSION_STATE` | CHECK/NOT NULL | `BODY_HASH, EXTRACTED_BODY, EXTRACTION_VERSION, PROCESS_STATE` | `PROCESS_STATE IN ('PENDING', 'EXTRACTED', 'VERIFIED', 'EXCLUDED') AND (PROCESS_STATE NOT IN ('EXTRACTED','VERIFIED') OR (EXTRACTED_BODY IS NOT NULL AND BODY_HASH IS NOT NULL AND EXTRACTION_VERSION IS NOT NULL))` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `CK_TCA_DOCUMENT_VERSION_VERSION_NO` | CHECK/NOT NULL | `PRIOR_VERSION_NO, VERSION_NO` | `VERSION_NO > 0 AND (PRIOR_VERSION_NO IS NULL OR PRIOR_VERSION_NO < VERSION_NO)` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `PK_TCA_DOCUMENT_VERSION` | PK | `DOCUMENT_ID, VERSION_NO` | `—` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039507` | CHECK/NOT NULL | `DOCUMENT_ID` | `"DOCUMENT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039508` | CHECK/NOT NULL | `VERSION_NO` | `"VERSION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039509` | CHECK/NOT NULL | `VERSION_KEY` | `"VERSION_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039510` | CHECK/NOT NULL | `TITLE` | `"TITLE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039511` | CHECK/NOT NULL | `PROCESS_STATE` | `"PROCESS_STATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039512` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039513` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039514` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `SYS_C0039515` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOCUMENT_VERSION` | `UK_TCA_DOCUMENT_VERSION_DOCUMENT_ID_VERSION_KEY` | UK | `DOCUMENT_ID, VERSION_KEY` | `—` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `PK_TCA_DOC_VERSION_ARTIFACT` | PK | `DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID` | `—` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039521` | CHECK/NOT NULL | `DOCUMENT_ID` | `"DOCUMENT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039522` | CHECK/NOT NULL | `VERSION_NO` | `"VERSION_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039523` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039524` | CHECK/NOT NULL | `ARTIFACT_ROLE` | `"ARTIFACT_ROLE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039525` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039526` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039527` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_DOC_VERSION_ARTIFACT` | `SYS_C0039528` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `CK_TCA_HS_CODE_PARENT` | CHECK/NOT NULL | `HS_CODE, PARENT_HS_CODE` | `PARENT_HS_CODE IS NULL OR PARENT_HS_CODE <> HS_CODE` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `CK_TCA_HS_CODE_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `PK_TCA_HS_CODE` | PK | `HS_EDITION_ID, HS_CODE` | `—` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `SYS_C0039348` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `SYS_C0039349` | CHECK/NOT NULL | `HS_CODE` | `"HS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `SYS_C0039350` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `SYS_C0039351` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `SYS_C0039352` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE` | `SYS_C0039353` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `CK_TCA_HS_CODE_EVIDENCE_EVIDENCE_KIND` | CHECK/NOT NULL | `DERIVATION_VERSION, EVIDENCE_KIND` | `(EVIDENCE_KIND = 'DIRECT' AND DERIVATION_VERSION IS NULL) OR (EVIDENCE_KIND = 'DERIVED' AND DERIVATION_VERSION IS NOT NULL)` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `CK_TCA_HS_CODE_EVIDENCE_LOCATION` | CHECK/NOT NULL | `ROW_NO, SHEET_NO` | `SHEET_NO > 0 AND ROW_NO > 0` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `CK_TCA_HS_CODE_EVIDENCE_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `PK_TCA_HS_CODE_EVIDENCE` | PK | `HS_EDITION_ID, HS_CODE, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `—` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039357` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039358` | CHECK/NOT NULL | `HS_CODE` | `"HS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039359` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039360` | CHECK/NOT NULL | `SHEET_NO` | `"SHEET_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039361` | CHECK/NOT NULL | `ROW_NO` | `"ROW_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039362` | CHECK/NOT NULL | `EVIDENCE_KIND` | `"EVIDENCE_KIND" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039363` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039364` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039365` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_CODE_EVIDENCE` | `SYS_C0039366` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `CK_TCA_HS_EDITION_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `CK_TCA_HS_EDITION_SCHEME` | CHECK/NOT NULL | `SCHEME_CODE` | `SCHEME_CODE IN ('INTERNATIONAL_HS', 'KOREAN_HSK', 'TERRITORY_TARIFF')` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `CK_TCA_HS_EDITION_SCOPE` | CHECK/NOT NULL | `CUSTOMS_TERRITORY_ID, SCHEME_CODE` | `(SCHEME_CODE = 'INTERNATIONAL_HS' AND CUSTOMS_TERRITORY_ID IS NULL) OR (SCHEME_CODE <> 'INTERNATIONAL_HS' AND CUSTOMS_TERRITORY_ID IS NOT NULL)` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `PK_TCA_HS_EDITION` | PK | `HS_EDITION_ID` | `—` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039334` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039335` | CHECK/NOT NULL | `SCHEME_CODE` | `"SCHEME_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039336` | CHECK/NOT NULL | `EDITION_SCOPE_KEY` | `"EDITION_SCOPE_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039337` | CHECK/NOT NULL | `EDITION_KEY` | `"EDITION_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039338` | CHECK/NOT NULL | `EDITION_LABEL` | `"EDITION_LABEL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039339` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039340` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039341` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `SYS_C0039342` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_HS_EDITION` | `UK_TCA_HS_EDITION_SCHEME_CODE_EDITION_SCOPE_KEY_EDITION_KEY` | UK | `SCHEME_CODE, EDITION_SCOPE_KEY, EDITION_KEY` | `—` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `CK_TCA_SOURCE_ARTIFACT_BYTE_SIZE` | CHECK/NOT NULL | `BYTE_SIZE` | `BYTE_SIZE >= 0` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `CK_TCA_SOURCE_ARTIFACT_CONTAINER` | CHECK/NOT NULL | `CONTAINER_SOURCE_ARTIFACT_ID, MEMBER_PATH, SOURCE_ARTIFACT_ID` | `(CONTAINER_SOURCE_ARTIFACT_ID IS NULL AND MEMBER_PATH IS NULL) OR (CONTAINER_SOURCE_ARTIFACT_ID IS NOT NULL AND MEMBER_PATH IS NOT NULL AND CONTAINER_SOURCE_ARTIFACT_ID <> SOURCE_ARTIFACT_ID)` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `CK_TCA_SOURCE_ARTIFACT_REVIEW_STATE` | CHECK/NOT NULL | `REVIEW_STATE` | `REVIEW_STATE IN ('PENDING', 'VERIFIED', 'EXCLUDED')` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `PK_TCA_SOURCE_ARTIFACT` | PK | `SOURCE_ARTIFACT_ID` | `—` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039282` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039283` | CHECK/NOT NULL | `ARTIFACT_SLOT` | `"ARTIFACT_SLOT" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039284` | CHECK/NOT NULL | `FILE_NAME` | `"FILE_NAME" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039285` | CHECK/NOT NULL | `FILE_FORMAT` | `"FILE_FORMAT" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039286` | CHECK/NOT NULL | `ORIGINAL_URL` | `"ORIGINAL_URL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039287` | CHECK/NOT NULL | `STORAGE_URI` | `"STORAGE_URI" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039288` | CHECK/NOT NULL | `CONTENT_HASH` | `"CONTENT_HASH" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039289` | CHECK/NOT NULL | `BYTE_SIZE` | `"BYTE_SIZE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039290` | CHECK/NOT NULL | `COLLECTED_AT` | `"COLLECTED_AT" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039291` | CHECK/NOT NULL | `DATA_SOURCE_ID` | `"DATA_SOURCE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039293` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039294` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039295` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039296` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039693` | CHECK/NOT NULL | `RELEASE_KEY` | `"RELEASE_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039694` | CHECK/NOT NULL | `COLLECTION_METHOD` | `"COLLECTION_METHOD" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039695` | CHECK/NOT NULL | `REVIEW_STATE` | `"REVIEW_STATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `SYS_C0039696` | CHECK/NOT NULL | `TERMS_NO` | `"TERMS_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_ARTIFACT` | `UK_TCA_SOURCE_ARTIFACT_RELEASE_SLOT` | UK | `DATA_SOURCE_ID, RELEASE_KEY, ARTIFACT_SLOT` | `—` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `CK_TCA_SOURCE_TERMS_DECISION_CODE` | CHECK/NOT NULL | `DECISION_CODE` | `DECISION_CODE IN ('ALLOWED', 'CONDITIONAL', 'PENDING', 'EXCLUDED')` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `CK_TCA_SOURCE_TERMS_FLAGS` | CHECK/NOT NULL | `EMBEDDING_ALLOWED, EVALUATION_ALLOWED, GRAPH_ALLOWED, RAG_ALLOWED, REDISTRIBUTION_ALLOWED, SQL_ALLOWED` | `SQL_ALLOWED IN (0, 1) AND RAG_ALLOWED IN (0, 1) AND EMBEDDING_ALLOWED IN (0, 1) AND GRAPH_ALLOWED IN (0, 1) AND EVALUATION_ALLOWED IN (0, 1) AND REDISTRIBUTION_ALLOWED IN (0, 1)` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `PK_TCA_SOURCE_TERMS` | PK | `DATA_SOURCE_ID, TERMS_NO` | `—` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039247` | CHECK/NOT NULL | `DATA_SOURCE_ID` | `"DATA_SOURCE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039248` | CHECK/NOT NULL | `TERMS_NO` | `"TERMS_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039249` | CHECK/NOT NULL | `DECISION_CODE` | `"DECISION_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039250` | CHECK/NOT NULL | `REVIEWED_AT` | `"REVIEWED_AT" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039251` | CHECK/NOT NULL | `EFFECTIVE_AT` | `"EFFECTIVE_AT" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039252` | CHECK/NOT NULL | `TERMS_URL` | `"TERMS_URL" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039253` | CHECK/NOT NULL | `TERMS_EVIDENCE` | `"TERMS_EVIDENCE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039254` | CHECK/NOT NULL | `SQL_ALLOWED` | `"SQL_ALLOWED" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039255` | CHECK/NOT NULL | `RAG_ALLOWED` | `"RAG_ALLOWED" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039256` | CHECK/NOT NULL | `EMBEDDING_ALLOWED` | `"EMBEDDING_ALLOWED" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039257` | CHECK/NOT NULL | `GRAPH_ALLOWED` | `"GRAPH_ALLOWED" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039258` | CHECK/NOT NULL | `EVALUATION_ALLOWED` | `"EVALUATION_ALLOWED" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039259` | CHECK/NOT NULL | `REDISTRIBUTION_ALLOWED` | `"REDISTRIBUTION_ALLOWED" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039260` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039261` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039262` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_SOURCE_TERMS` | `SYS_C0039263` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `PK_TCA_STANDARD_ITEM_NAME` | PK | `HS_EDITION_ID, HS_CODE, ITEM_NAME_NO` | `—` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039371` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039372` | CHECK/NOT NULL | `HS_CODE` | `"HS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039373` | CHECK/NOT NULL | `ITEM_NAME_NO` | `"ITEM_NAME_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039374` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039375` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039376` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_NAME` | `SYS_C0039377` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `CK_TCA_STANDARD_ITEM_SPEC_LOCATION` | CHECK/NOT NULL | `ROW_NO, SHEET_NO` | `SHEET_NO > 0 AND ROW_NO > 0` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `CK_TCA_STANDARD_ITEM_SPEC_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `PK_TCA_STANDARD_ITEM_SPEC` | PK | `HS_EDITION_ID, HS_CODE, ITEM_NAME_NO, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `—` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039379` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039380` | CHECK/NOT NULL | `HS_CODE` | `"HS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039381` | CHECK/NOT NULL | `ITEM_NAME_NO` | `"ITEM_NAME_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039382` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039383` | CHECK/NOT NULL | `SHEET_NO` | `"SHEET_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039384` | CHECK/NOT NULL | `ROW_NO` | `"ROW_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039385` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039386` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039387` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STANDARD_ITEM_SPEC` | `SYS_C0039388` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `PK_TCA_STRATEGIC_CONTROL` | PK | `STRATEGIC_CONTROL_ID` | `—` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039432` | CHECK/NOT NULL | `STRATEGIC_CONTROL_ID` | `"STRATEGIC_CONTROL_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039433` | CHECK/NOT NULL | `CONTROL_SCHEME` | `"CONTROL_SCHEME" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039434` | CHECK/NOT NULL | `CONTROL_NUMBER` | `"CONTROL_NUMBER" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039435` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039436` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039437` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `SYS_C0039438` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_CONTROL` | `UK_TCA_STRATEGIC_CONTROL_CONTROL_SCHEME_CONTROL_NUMBER` | UK | `CONTROL_SCHEME, CONTROL_NUMBER` | `—` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `PK_TCA_STRATEGIC_LINK` | PK | `HS_EDITION_ID, HS_CODE, STRATEGIC_CONTROL_ID` | `—` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039441` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039442` | CHECK/NOT NULL | `HS_CODE` | `"HS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039443` | CHECK/NOT NULL | `STRATEGIC_CONTROL_ID` | `"STRATEGIC_CONTROL_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039444` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039445` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039446` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK` | `SYS_C0039447` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `CK_TCA_STRATEGIC_LINK_EVIDENCE_LOCATION` | CHECK/NOT NULL | `ROW_NO, SHEET_NO` | `SHEET_NO > 0 AND ROW_NO > 0` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `PK_TCA_STRATEGIC_LINK_EVIDENCE` | PK | `HS_EDITION_ID, HS_CODE, STRATEGIC_CONTROL_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `—` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039449` | CHECK/NOT NULL | `HS_EDITION_ID` | `"HS_EDITION_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039450` | CHECK/NOT NULL | `HS_CODE` | `"HS_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039451` | CHECK/NOT NULL | `STRATEGIC_CONTROL_ID` | `"STRATEGIC_CONTROL_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039452` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039453` | CHECK/NOT NULL | `SHEET_NO` | `"SHEET_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039454` | CHECK/NOT NULL | `ROW_NO` | `"ROW_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039455` | CHECK/NOT NULL | `SOURCE_HSK_RAW` | `"SOURCE_HSK_RAW" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039456` | CHECK/NOT NULL | `CONTROL_NUMBER_RAW` | `"CONTROL_NUMBER_RAW" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039457` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039458` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039459` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `SYS_C0039460` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `CK_TCA_TARIFF_COMPONENT_SEQ` | CHECK/NOT NULL | `COMPONENT_NO` | `COMPONENT_NO > 0` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `CK_TCA_TARIFF_COMPONENT_VALUES` | CHECK/NOT NULL | `BASE_QUANTITY, COMPONENT_EXPRESSION, COMPONENT_KIND, CURRENCY_CODE, QUANTITY_UNIT, RATE_PERCENT, UNIT_AMOUNT, UNIT_BASIS_CODE` | `(COMPONENT_KIND = 'AD_VALOREM' AND RATE_PERCENT IS NOT NULL AND UNIT_AMOUNT IS NULL AND CURRENCY_CODE IS NULL AND QUANTITY_UNIT IS NULL AND BASE_QUANTITY IS NULL AND UNIT_BASIS_CODE IS NULL) OR (COMPONENT_KIND = 'SPECIFIC' AND RATE_PERCENT IS NULL AND UNIT_AMOUNT IS NOT NULL AND UNIT_BASIS_CODE IS NOT NULL AND (BASE_QUANTITY IS NULL OR BASE_QUANTITY > 0) AND (UNIT_BASIS_CODE = 'UNSTATED' OR (UNIT_BASIS_CODE = 'STATED' AND CURRENCY_CODE IS NOT NULL AND QUANTITY_UNIT IS NOT NULL AND BASE_QUANTITY IS NOT NULL))) OR (COMPONENT_KIND = 'OTHER' AND COMPONENT_EXPRESSION IS NOT NULL AND RATE_PERCENT IS NULL AND UNIT_AMOUNT IS NULL AND CURRENCY_CODE IS NULL AND QUANTITY_UNIT IS NULL AND BASE_QUANTITY IS NULL AND UNIT_BASIS_CODE IS NULL)` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `PK_TCA_TARIFF_COMPONENT` | PK | `TARIFF_ENTRY_ID, COMPONENT_NO` | `—` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039409` | CHECK/NOT NULL | `TARIFF_ENTRY_ID` | `"TARIFF_ENTRY_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039410` | CHECK/NOT NULL | `COMPONENT_NO` | `"COMPONENT_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039411` | CHECK/NOT NULL | `COMPONENT_KIND` | `"COMPONENT_KIND" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039412` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039413` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039414` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_COMPONENT` | `SYS_C0039415` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `CK_TCA_TARIFF_ENTRY_COMBINE_RULE` | CHECK/NOT NULL | `COMBINE_RULE_CODE` | `COMBINE_RULE_CODE IN ('SINGLE', 'SUM', 'HIGHER_OF', 'LOWER_OF', 'CONDITIONAL', 'UNVERIFIED')` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `CK_TCA_TARIFF_ENTRY_HS6` | CHECK/NOT NULL | `HS6_CODE` | `REGEXP_LIKE(HS6_CODE, '^[0-9]{6}$')` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `CK_TCA_TARIFF_ENTRY_PAIR_HS_EDITION_ID` | CHECK/NOT NULL | `HS_CODE, HS_EDITION_ID` | `(HS_EDITION_ID IS NULL AND HS_CODE IS NULL) OR (HS_EDITION_ID IS NOT NULL AND HS_CODE IS NOT NULL)` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `CK_TCA_TARIFF_ENTRY_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `CK_TCA_TARIFF_ENTRY_RATE_FORM` | CHECK/NOT NULL | `RATE_FORM_CODE` | `RATE_FORM_CODE IN ('AD_VALOREM', 'SPECIFIC', 'COMPOUND', 'CONDITIONAL', 'OTHER', 'UNVERIFIED')` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `CK_TCA_TARIFF_ENTRY_SOURCE_CELL` | CHECK/NOT NULL | `RATE_COL_NO, ROW_NO, SHEET_NO` | `SHEET_NO > 0 AND ROW_NO > 0 AND RATE_COL_NO > 0` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `PK_TCA_TARIFF_ENTRY` | PK | `TARIFF_ENTRY_ID` | `—` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039392` | CHECK/NOT NULL | `TARIFF_ENTRY_ID` | `"TARIFF_ENTRY_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039395` | CHECK/NOT NULL | `NATIONAL_CODE_RAW` | `"NATIONAL_CODE_RAW" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039396` | CHECK/NOT NULL | `RATE_FORM_CODE` | `"RATE_FORM_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039397` | CHECK/NOT NULL | `RATE_EXPRESSION` | `"RATE_EXPRESSION" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039398` | CHECK/NOT NULL | `IMPORT_CUSTOMS_TERRITORY_ID` | `"IMPORT_CUSTOMS_TERRITORY_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039399` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039400` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039401` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039402` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039697` | CHECK/NOT NULL | `HS6_CODE` | `"HS6_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039698` | CHECK/NOT NULL | `COMBINE_RULE_CODE` | `"COMBINE_RULE_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039699` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039700` | CHECK/NOT NULL | `SHEET_NO` | `"SHEET_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039701` | CHECK/NOT NULL | `ROW_NO` | `"ROW_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `SYS_C0039702` | CHECK/NOT NULL | `RATE_COL_NO` | `"RATE_COL_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TARIFF_ENTRY` | `UK_TCA_TARIFF_ENTRY_SOURCE_CELL` | UK | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO, RATE_COL_NO` | `—` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `CK_TCA_TRADE_MEASURE_DIRECTION` | CHECK/NOT NULL | `DIRECTION_CODE` | `DIRECTION_CODE IN ('ON_KOREA', 'BY_KOREA')` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `CK_TCA_TRADE_MEASURE_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `PK_TCA_TRADE_MEASURE` | PK | `TRADE_MEASURE_ID` | `—` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039463` | CHECK/NOT NULL | `TRADE_MEASURE_ID` | `"TRADE_MEASURE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039464` | CHECK/NOT NULL | `MEASURE_KEY` | `"MEASURE_KEY" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039465` | CHECK/NOT NULL | `DIRECTION_CODE` | `"DIRECTION_CODE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039466` | CHECK/NOT NULL | `DATA_SOURCE_ID` | `"DATA_SOURCE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039467` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039468` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039469` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `SYS_C0039470` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE` | `UK_TCA_TRADE_MEASURE_DATA_SOURCE_ID_MEASURE_KEY` | UK | `DATA_SOURCE_ID, MEASURE_KEY` | `—` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `CK_TCA_TRADE_MEASURE_EVIDENCE_LOCATION` | CHECK/NOT NULL | `ROW_NO, SHEET_NO` | `SHEET_NO > 0 AND ROW_NO > 0` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `CK_TCA_TRADE_MEASURE_EVIDENCE_PERIOD` | CHECK/NOT NULL | `EFFECTIVE_FROM, EFFECTIVE_TO_EXCL` | `EFFECTIVE_TO_EXCL IS NULL OR EFFECTIVE_FROM IS NULL OR EFFECTIVE_TO_EXCL > EFFECTIVE_FROM` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `PK_TCA_TRADE_MEASURE_EVIDENCE` | PK | `TRADE_MEASURE_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `—` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039485` | CHECK/NOT NULL | `TRADE_MEASURE_ID` | `"TRADE_MEASURE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039486` | CHECK/NOT NULL | `SOURCE_ARTIFACT_ID` | `"SOURCE_ARTIFACT_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039487` | CHECK/NOT NULL | `SHEET_NO` | `"SHEET_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039488` | CHECK/NOT NULL | `ROW_NO` | `"ROW_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039489` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039490` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039491` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `SYS_C0039492` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_EVIDENCE` | `UK_TCA_TRADE_MEASURE_EVIDENCE_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO` | UK | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `—` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `CK_TCA_TRADE_MEASURE_TARGET_TARGET_KIND` | CHECK/NOT NULL | `TARGET_COUNTRY_CODE, TARGET_CUSTOMS_TERRITORY_ID` | `(TARGET_COUNTRY_CODE IS NOT NULL AND TARGET_CUSTOMS_TERRITORY_ID IS NULL) OR (TARGET_COUNTRY_CODE IS NULL AND TARGET_CUSTOMS_TERRITORY_ID IS NOT NULL)` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `CK_TCA_TRADE_MEASURE_TARGET_TARGET_NO` | CHECK/NOT NULL | `TARGET_NO` | `TARGET_NO > 0` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `PK_TCA_TRADE_MEASURE_TARGET` | PK | `TRADE_MEASURE_ID, TARGET_NO` | `—` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `SYS_C0039475` | CHECK/NOT NULL | `TRADE_MEASURE_ID` | `"TRADE_MEASURE_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `SYS_C0039476` | CHECK/NOT NULL | `TARGET_NO` | `"TARGET_NO" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `SYS_C0039477` | CHECK/NOT NULL | `CREATE_DATE` | `"CREATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `SYS_C0039478` | CHECK/NOT NULL | `CREATE_USER_ID` | `"CREATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `SYS_C0039479` | CHECK/NOT NULL | `UPDATE_DATE` | `"UPDATE_DATE" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `SYS_C0039480` | CHECK/NOT NULL | `UPDATE_USER_ID` | `"UPDATE_USER_ID" IS NOT NULL` | ENABLED | VALIDATED |
| `TCA_TRADE_MEASURE_TARGET` | `UK_TCA_TRADE_MEASURE_TARGET_TRADE_MEASURE_ID_TARGET_COUNTRY_CODE_TARGET_CUSTOMS_TERRITORY_ID` | UK | `TRADE_MEASURE_ID, TARGET_COUNTRY_CODE, TARGET_CUSTOMS_TERRITORY_ID` | `—` | ENABLED | VALIDATED |

## Appendix C. All active indexes

All 68 active indexes are NORMAL and VALID. VECTOR index count is zero.

| Table | Index | Type | Unique | Status | Visibility | Ordered columns |
|---|---|---|---|---|---|---|
| `TCA_CLASSIFICATION_DECISION` | `IDX_TCA_CLASSIFICATION_DECISION_ENTRY_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, NOTICE_ENTRY_NO` |
| `TCA_CLASSIFICATION_DECISION` | `IDX_TCA_CLASSIFICATION_DECISION_TERRITORY` | NORMAL | NONUNIQUE | VALID | VISIBLE | `CUSTOMS_TERRITORY_ID` |
| `TCA_CLASSIFICATION_DECISION` | `PK_TCA_CLASSIFICATION_DECISION` | NORMAL | UNIQUE | VALID | VISIBLE | `CLASSIFICATION_DECISION_ID` |
| `TCA_CLASSIFICATION_DECISION` | `UK_TCA_CLASSIFICATION_DECISION_KEY` | NORMAL | UNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, DECISION_KEY` |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `IDX_TCA_CLASSIFICATION_DECISION_EVIDENCE_LOCATION` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, LOCATION_NO` |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `PK_TCA_CLASSIFICATION_DECISION_EVIDENCE` | NORMAL | UNIQUE | VALID | VISIBLE | `CLASSIFICATION_DECISION_ID, EVIDENCE_NO` |
| `TCA_CLASSIFICATION_DECISION_EVIDENCE` | `UK_TCA_CLASSIFICATION_DECISION_EVIDENCE_LOCATION` | NORMAL | UNIQUE | VALID | VISIBLE | `CLASSIFICATION_DECISION_ID, DOCUMENT_ID, VERSION_NO, LOCATION_NO, EVIDENCE_ROLE, ITEM_NO` |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `IDX_TCA_CLASSIFICATION_DECISION_ITEM_HS6` | NORMAL | NONUNIQUE | VALID | VISIBLE | `HS6_CODE, CODE_ROLE_CODE, CLASSIFICATION_DECISION_ID` |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `IDX_TCA_CLASSIFICATION_DECISION_ITEM_HS_CODE` | NORMAL | NONUNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE` |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `PK_TCA_CLASSIFICATION_DECISION_ITEM` | NORMAL | UNIQUE | VALID | VISIBLE | `CLASSIFICATION_DECISION_ID, ITEM_NO` |
| `TCA_CLASSIFICATION_DECISION_ITEM` | `UK_TCA_CLASSIFICATION_DECISION_ITEM_PART` | NORMAL | UNIQUE | VALID | VISIBLE | `CLASSIFICATION_DECISION_ID, CODE_ROLE_CODE, COMPONENT_NO, ALTERNATIVE_NO` |
| `TCA_COUNTRY` | `PK_TCA_COUNTRY` | NORMAL | UNIQUE | VALID | VISIBLE | `COUNTRY_CODE` |
| `TCA_COUNTRY` | `UK_TCA_COUNTRY_COUNTRY_ALPHA2_CODE` | NORMAL | UNIQUE | VALID | VISIBLE | `COUNTRY_ALPHA2_CODE` |
| `TCA_COUNTRY` | `UK_TCA_COUNTRY_COUNTRY_NUMERIC_CODE` | NORMAL | UNIQUE | VALID | VISIBLE | `COUNTRY_NUMERIC_CODE` |
| `TCA_CUSTOMS_TERRITORY` | `PK_TCA_CUSTOMS_TERRITORY` | NORMAL | UNIQUE | VALID | VISIBLE | `CUSTOMS_TERRITORY_ID` |
| `TCA_CUSTOMS_TERRITORY` | `UK_TCA_CUSTOMS_TERRITORY_TERRITORY_SCHEME_TERRITORY_CODE` | NORMAL | UNIQUE | VALID | VISIBLE | `TERRITORY_SCHEME, TERRITORY_CODE` |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `IDX_TCA_CUSTOMS_TERRITORY_COUNTRY_COUNTRY_CODE_CUSTOMS_TERRITORY_ID` | NORMAL | NONUNIQUE | VALID | VISIBLE | `COUNTRY_CODE, CUSTOMS_TERRITORY_ID` |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `PK_TCA_CUSTOMS_TERRITORY_COUNTRY` | NORMAL | UNIQUE | VALID | VISIBLE | `CUSTOMS_TERRITORY_ID, COUNTRY_CODE, EFFECTIVE_FROM` |
| `TCA_DATA_SOURCE` | `PK_TCA_DATA_SOURCE` | NORMAL | UNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID` |
| `TCA_DATA_SOURCE` | `UK_TCA_DATA_SOURCE_SOURCE_KEY` | NORMAL | UNIQUE | VALID | VISIBLE | `SOURCE_KEY` |
| `TCA_DOCUMENT` | `PK_TCA_DOCUMENT` | NORMAL | UNIQUE | VALID | VISIBLE | `DOCUMENT_ID` |
| `TCA_DOCUMENT` | `UK_TCA_DOCUMENT_DATA_SOURCE_ID_DOCUMENT_KEY` | NORMAL | UNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, DOCUMENT_KEY` |
| `TCA_DOCUMENT_CHUNK` | `IDX_TCA_DOCUMENT_CHUNK_DOCUMENT_ID_VERSION_NO_FIRST_LOCATION_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, FIRST_LOCATION_NO` |
| `TCA_DOCUMENT_CHUNK` | `IDX_TCA_DOCUMENT_CHUNK_DOCUMENT_ID_VERSION_NO_LAST_LOCATION_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, LAST_LOCATION_NO` |
| `TCA_DOCUMENT_CHUNK` | `PK_TCA_DOCUMENT_CHUNK` | NORMAL | UNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, CHUNK_POLICY_KEY, CHUNK_NO` |
| `TCA_DOCUMENT_LOCATION` | `IDX_TCA_DOCUMENT_LOCATION_DOCUMENT_ID_VERSION_NO_PARENT_LOCATION_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, PARENT_LOCATION_NO` |
| `TCA_DOCUMENT_LOCATION` | `IDX_TCA_DOCUMENT_LOCATION_DOCUMENT_ID_VERSION_NO_SOURCE_ARTIFACT_ID` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID` |
| `TCA_DOCUMENT_LOCATION` | `PK_TCA_DOCUMENT_LOCATION` | NORMAL | UNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, LOCATION_NO` |
| `TCA_DOCUMENT_VERSION` | `IDX_TCA_DOCUMENT_VERSION_DOCUMENT_ID_PRIOR_VERSION_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DOCUMENT_ID, PRIOR_VERSION_NO` |
| `TCA_DOCUMENT_VERSION` | `PK_TCA_DOCUMENT_VERSION` | NORMAL | UNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO` |
| `TCA_DOCUMENT_VERSION` | `UK_TCA_DOCUMENT_VERSION_DOCUMENT_ID_VERSION_KEY` | NORMAL | UNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_KEY` |
| `TCA_DOC_VERSION_ARTIFACT` | `IDX_TCA_DOC_VERSION_ARTIFACT_SOURCE_ARTIFACT_ID_DOCUMENT_ID_VERSION_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID, DOCUMENT_ID, VERSION_NO` |
| `TCA_DOC_VERSION_ARTIFACT` | `PK_TCA_DOC_VERSION_ARTIFACT` | NORMAL | UNIQUE | VALID | VISIBLE | `DOCUMENT_ID, VERSION_NO, SOURCE_ARTIFACT_ID` |
| `TCA_HS_CODE` | `IDX_TCA_HS_CODE_HS_EDITION_ID_PARENT_HS_CODE` | NORMAL | NONUNIQUE | VALID | VISIBLE | `HS_EDITION_ID, PARENT_HS_CODE` |
| `TCA_HS_CODE` | `PK_TCA_HS_CODE` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE` |
| `TCA_HS_CODE_EVIDENCE` | `IDX_TCA_HS_CODE_EVIDENCE_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_HS_CODE_EVIDENCE` | `PK_TCA_HS_CODE_EVIDENCE` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_HS_EDITION` | `IDX_TCA_HS_EDITION_CUSTOMS_TERRITORY_ID` | NORMAL | NONUNIQUE | VALID | VISIBLE | `CUSTOMS_TERRITORY_ID` |
| `TCA_HS_EDITION` | `PK_TCA_HS_EDITION` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID` |
| `TCA_HS_EDITION` | `UK_TCA_HS_EDITION_SCHEME_CODE_EDITION_SCOPE_KEY_EDITION_KEY` | NORMAL | UNIQUE | VALID | VISIBLE | `SCHEME_CODE, EDITION_SCOPE_KEY, EDITION_KEY` |
| `TCA_SOURCE_ARTIFACT` | `IDX_TCA_SOURCE_ARTIFACT_CONTAINER_SOURCE_ARTIFACT_ID` | NORMAL | NONUNIQUE | VALID | VISIBLE | `CONTAINER_SOURCE_ARTIFACT_ID` |
| `TCA_SOURCE_ARTIFACT` | `IDX_TCA_SOURCE_ARTIFACT_TERMS` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, TERMS_NO` |
| `TCA_SOURCE_ARTIFACT` | `PK_TCA_SOURCE_ARTIFACT` | NORMAL | UNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID` |
| `TCA_SOURCE_ARTIFACT` | `UK_TCA_SOURCE_ARTIFACT_RELEASE_SLOT` | NORMAL | UNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, RELEASE_KEY, ARTIFACT_SLOT` |
| `TCA_SOURCE_TERMS` | `PK_TCA_SOURCE_TERMS` | NORMAL | UNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, TERMS_NO` |
| `TCA_STANDARD_ITEM_NAME` | `PK_TCA_STANDARD_ITEM_NAME` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE, ITEM_NAME_NO` |
| `TCA_STANDARD_ITEM_SPEC` | `IDX_TCA_STANDARD_ITEM_SPEC_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_STANDARD_ITEM_SPEC` | `PK_TCA_STANDARD_ITEM_SPEC` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE, ITEM_NAME_NO, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_STRATEGIC_CONTROL` | `PK_TCA_STRATEGIC_CONTROL` | NORMAL | UNIQUE | VALID | VISIBLE | `STRATEGIC_CONTROL_ID` |
| `TCA_STRATEGIC_CONTROL` | `UK_TCA_STRATEGIC_CONTROL_CONTROL_SCHEME_CONTROL_NUMBER` | NORMAL | UNIQUE | VALID | VISIBLE | `CONTROL_SCHEME, CONTROL_NUMBER` |
| `TCA_STRATEGIC_LINK` | `IDX_TCA_STRATEGIC_LINK_STRATEGIC_CONTROL_ID_HS_EDITION_ID_HS_CODE` | NORMAL | NONUNIQUE | VALID | VISIBLE | `STRATEGIC_CONTROL_ID, HS_EDITION_ID, HS_CODE` |
| `TCA_STRATEGIC_LINK` | `PK_TCA_STRATEGIC_LINK` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE, STRATEGIC_CONTROL_ID` |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `IDX_TCA_STRATEGIC_LINK_EVIDENCE_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO` | NORMAL | NONUNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_STRATEGIC_LINK_EVIDENCE` | `PK_TCA_STRATEGIC_LINK_EVIDENCE` | NORMAL | UNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE, STRATEGIC_CONTROL_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_TARIFF_COMPONENT` | `PK_TCA_TARIFF_COMPONENT` | NORMAL | UNIQUE | VALID | VISIBLE | `TARIFF_ENTRY_ID, COMPONENT_NO` |
| `TCA_TARIFF_ENTRY` | `IDX_TCA_TARIFF_ENTRY_HS6` | NORMAL | NONUNIQUE | VALID | VISIBLE | `IMPORT_CUSTOMS_TERRITORY_ID, HS6_CODE` |
| `TCA_TARIFF_ENTRY` | `IDX_TCA_TARIFF_ENTRY_HS_EDITION_ID_HS_CODE_EFFECTIVE_FROM` | NORMAL | NONUNIQUE | VALID | VISIBLE | `HS_EDITION_ID, HS_CODE, EFFECTIVE_FROM` |
| `TCA_TARIFF_ENTRY` | `IDX_TCA_TARIFF_ENTRY_IMPORT_CUSTOMS_TERRITORY_ID_NATIONAL_CODE_RAW_EFFECTIVE_FROM` | NORMAL | NONUNIQUE | VALID | VISIBLE | `IMPORT_CUSTOMS_TERRITORY_ID, NATIONAL_CODE_RAW, EFFECTIVE_FROM` |
| `TCA_TARIFF_ENTRY` | `PK_TCA_TARIFF_ENTRY` | NORMAL | UNIQUE | VALID | VISIBLE | `TARIFF_ENTRY_ID` |
| `TCA_TARIFF_ENTRY` | `UK_TCA_TARIFF_ENTRY_SOURCE_CELL` | NORMAL | UNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO, RATE_COL_NO` |
| `TCA_TRADE_MEASURE` | `IDX_TCA_TRADE_MEASURE_DATA_SOURCE_ID_SOURCE_MEASURE_KEY` | NORMAL | NONUNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, SOURCE_MEASURE_KEY` |
| `TCA_TRADE_MEASURE` | `IDX_TCA_TRADE_MEASURE_IMPOSING_CUSTOMS_TERRITORY_ID_EFFECTIVE_FROM` | NORMAL | NONUNIQUE | VALID | VISIBLE | `IMPOSING_CUSTOMS_TERRITORY_ID, EFFECTIVE_FROM` |
| `TCA_TRADE_MEASURE` | `PK_TCA_TRADE_MEASURE` | NORMAL | UNIQUE | VALID | VISIBLE | `TRADE_MEASURE_ID` |
| `TCA_TRADE_MEASURE` | `UK_TCA_TRADE_MEASURE_DATA_SOURCE_ID_MEASURE_KEY` | NORMAL | UNIQUE | VALID | VISIBLE | `DATA_SOURCE_ID, MEASURE_KEY` |
| `TCA_TRADE_MEASURE_EVIDENCE` | `PK_TCA_TRADE_MEASURE_EVIDENCE` | NORMAL | UNIQUE | VALID | VISIBLE | `TRADE_MEASURE_ID, SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_TRADE_MEASURE_EVIDENCE` | `UK_TCA_TRADE_MEASURE_EVIDENCE_SOURCE_ARTIFACT_ID_SHEET_NO_ROW_NO` | NORMAL | UNIQUE | VALID | VISIBLE | `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` |
| `TCA_TRADE_MEASURE_TARGET` | `PK_TCA_TRADE_MEASURE_TARGET` | NORMAL | UNIQUE | VALID | VISIBLE | `TRADE_MEASURE_ID, TARGET_NO` |
| `TCA_TRADE_MEASURE_TARGET` | `UK_TCA_TRADE_MEASURE_TARGET_TRADE_MEASURE_ID_TARGET_COUNTRY_CODE_TARGET_CUSTOMS_TERRITORY_ID` | NORMAL | UNIQUE | VALID | VISIBLE | `TRADE_MEASURE_ID, TARGET_COUNTRY_CODE, TARGET_CUSTOMS_TERRITORY_ID` |

## Appendix D. All sequences

`LAST_NUMBER` is the data-dictionary value and is not treated as a sequence issuance history.

| Sequence | Minimum | Maximum | Increment | Cycle | Order | Cache | LAST_NUMBER |
|---|---:|---:|---:|:---:|:---:|---:|---:|
| `SEQ_TCA_CLASSIFICATION_DECISION` | 1 | 999999 | 1 | Y | N | 0 | 686 |
| `SEQ_TCA_CUSTOMS_TERRITORY` | 1 | 999999 | 1 | Y | N | 0 | 13 |
| `SEQ_TCA_DATA_SOURCE` | 1 | 999999 | 1 | Y | N | 0 | 8 |
| `SEQ_TCA_DOCUMENT` | 1 | 999999 | 1 | Y | N | 0 | 3 |
| `SEQ_TCA_HS_EDITION` | 1 | 999999 | 1 | Y | N | 0 | 14 |
| `SEQ_TCA_SOURCE_ARTIFACT` | 1 | 999999 | 1 | Y | N | 0 | 19 |
| `SEQ_TCA_STRATEGIC_CONTROL` | 1 | 999999 | 1 | Y | N | 0 | 1 |
| `SEQ_TCA_TARIFF_ENTRY` | 1 | 999999 | 1 | Y | N | 0 | 674546 |
| `SEQ_TCA_TRADE_MEASURE` | 1 | 999999 | 1 | Y | N | 0 | 1 |

## Appendix E. Tables with effective-period columns

| Table | Period columns | Rows | Start NULL | End NULL | Invalid | Active | Past | Future | Start unknown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `TCA_CLASSIFICATION_DECISION` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 685 | 685 | 685 | 0 | 0 | 0 | 0 | 685 |
| `TCA_CUSTOMS_TERRITORY_COUNTRY` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `TCA_DOCUMENT_LOCATION` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 2,469 | 2,469 | 2,469 | 0 | 0 | 0 | 0 | 2,469 |
| `TCA_DOCUMENT_VERSION` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 2 | 2 | 2 | 0 | 0 | 0 | 0 | 2 |
| `TCA_HS_CODE` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 168,104 | 168,104 | 168,104 | 0 | 0 | 0 | 0 | 168,104 |
| `TCA_HS_CODE_EVIDENCE` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 168,104 | 168,104 | 168,104 | 0 | 0 | 0 | 0 | 168,104 |
| `TCA_HS_EDITION` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 13 | 11 | 12 | 0 | 2 | 0 | 0 | 11 |
| `TCA_STANDARD_ITEM_SPEC` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `TCA_TARIFF_ENTRY` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 674,545 | 294,329 | 294,329 | 0 | 357,439 | 22,777 | 0 | 294,329 |
| `TCA_TRADE_MEASURE` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `TCA_TRADE_MEASURE_EVIDENCE` | `EFFECTIVE_FROM`, `EFFECTIVE_TO_EXCL` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## 부록 F. 추가 데이터 검증 SELECT

아래 패턴은 제5~7절의 건수를 산출하고 데이터 무결성을 검사할 때 사용했다. 모든 식별자는 Oracle 데이터 사전에서 확인한 대상 스키마 테이블명이다.

### 문서별 판본 개수·중복 식별값·본문 해시

```sql
SELECT D.DOCUMENT_ID,D.DOCUMENT_KEY,D.DOCUMENT_KIND,COUNT(V.VERSION_NO) AS VERSION_COUNT,
       COUNT(DISTINCT V.BODY_HASH) AS DISTINCT_BODY_HASHES
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT D
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION V
  ON V.DOCUMENT_ID=D.DOCUMENT_ID
GROUP BY D.DOCUMENT_ID,D.DOCUMENT_KEY,D.DOCUMENT_KIND;

SELECT DATA_SOURCE_ID,DOCUMENT_KEY,COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT
GROUP BY DATA_SOURCE_ID,DOCUMENT_KEY HAVING COUNT(*)>1;

SELECT BODY_HASH,COUNT(*),COUNT(DISTINCT DOCUMENT_ID)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION
WHERE BODY_HASH IS NOT NULL
GROUP BY BODY_HASH HAVING COUNT(*)>1;

SELECT DOCUMENT_ID,VERSION_NO,CHUNK_POLICY_KEY,CHUNK_BODY_HASH,COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_CHUNK
GROUP BY DOCUMENT_ID,VERSION_NO,CHUNK_POLICY_KEY,CHUNK_BODY_HASH HAVING COUNT(*)>1;
```

### 문서·파일·위치·청크 참조 무결성

각 관계에서 자식 행에 대응하는 부모를 `NOT EXISTS`로 찾고 `COUNT(*)`를 셌다. 예:

```sql
SELECT COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_LOCATION L
WHERE NOT EXISTS (
  SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION V
  WHERE V.DOCUMENT_ID=L.DOCUMENT_ID AND V.VERSION_NO=L.VERSION_NO
);

SELECT COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_CHUNK C
WHERE NOT EXISTS (
  SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_LOCATION L
  WHERE L.DOCUMENT_ID=C.DOCUMENT_ID AND L.VERSION_NO=C.VERSION_NO
    AND L.LOCATION_NO=C.FIRST_LOCATION_NO
);

SELECT COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLASSIFICATION_DECISION_EVIDENCE E
WHERE NOT EXISTS (
  SELECT 1 FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_LOCATION L
  WHERE L.DOCUMENT_ID=E.DOCUMENT_ID AND L.VERSION_NO=E.VERSION_NO
    AND L.LOCATION_NO=E.LOCATION_NO
);
```

동일한 `NOT EXISTS` 검사를 `TCA_DOCUMENT_VERSION→TCA_DOCUMENT`, `TCA_DOCUMENT_CHUNK→TCA_DOCUMENT_VERSION`, `TCA_DOC_VERSION_ARTIFACT→TCA_DOCUMENT_VERSION`, `TCA_DOC_VERSION_ARTIFACT→TCA_SOURCE_ARTIFACT`, `TCA_DOCUMENT_LOCATION→TCA_SOURCE_ARTIFACT`, `PARENT_LOCATION_NO→TCA_DOCUMENT_LOCATION`, 청크 끝 위치에도 적용했다. 모든 결과는 0이었다. 위치의 `SOURCE_ARTIFACT_ID`가 같은 문서 버전의 파일 연결에도 존재하는지 별도로 검사했다.

### 위치·청크 오프셋 및 기준일 기간

```sql
SELECT COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_LOCATION L
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION V
  ON V.DOCUMENT_ID=L.DOCUMENT_ID AND V.VERSION_NO=L.VERSION_NO
WHERE L.START_OFFSET<0 OR L.END_OFFSET<=L.START_OFFSET
   OR L.END_OFFSET>DBMS_LOB.GETLENGTH(V.EXTRACTED_BODY);

SELECT COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION A
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_VERSION B
  ON A.DOCUMENT_ID=B.DOCUMENT_ID AND B.VERSION_NO>A.VERSION_NO
WHERE A.EFFECTIVE_FROM IS NOT NULL AND B.EFFECTIVE_FROM IS NOT NULL
  AND A.EFFECTIVE_FROM<NVL(B.EFFECTIVE_TO_EXCL,DATE '9999-12-31')
  AND B.EFFECTIVE_FROM<NVL(A.EFFECTIVE_TO_EXCL,DATE '9999-12-31');

SELECT VECTOR_DIMENSION_COUNT(EMBEDDING),COUNT(*)
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOCUMENT_CHUNK
WHERE EMBEDDING IS NOT NULL
GROUP BY VECTOR_DIMENSION_COUNT(EMBEDDING);
```

위치·청크 범위는 `EXTRACTED_BODY` 문자 길이, 첫/끝 위치의 존재 및 범위까지 포함해 비교했다. 구간 집계는 11개 기간 테이블 각각에 `DATE '2026-12-12'`를 기준으로 실행했다.
