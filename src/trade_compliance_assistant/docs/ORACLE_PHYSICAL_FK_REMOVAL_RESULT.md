# Oracle 물리 FK 제거 및 DB 설계 표준 검증

`ACADEMY_USER`로 `TRADE_COMPLIANCE_ASSISTANT`의 업무 테이블 26개에 승인된 제약조건 변경을 적용했다. 물리 FK는 10개에서 0개가 됐다. `AGENTS.md`, `CLAUDE.md` 및 DB 설계 가이드 4·5·16절을 적용했다. 공통 가이드의 규칙은 개정하지 않았다.

## 변경 범위 및 검증

| 항목 | 결과 |
| --- | --- |
| 물리 FK | 10 → 0 |
| 제거한 관계의 전후 고아 | 10개 관계 각각 0건 |
| 전체 논리 관계의 고아 | 50개 관계에서 0건 |
| 업무 테이블 및 컬럼 | 26개 및 397개 유지. 테이블별 행 수 일치 |
| PK·UK·CHECK·NOT NULL | 전후 메타데이터 일치. PK 26개 유지 |
| 일반 및 벡터 인덱스 | 67개 모두 VALID. 객체 ID와 데이터 객체 ID 유지 |
| 보존용 원본 및 내부 객체 | TEMP_ 원본 6개와 Oracle 내부 객체의 식별자·상태 유지 |
| 문서 본문, 해시, 기간 및 벡터 | 핵심 데이터의 전후 SHA-256 검증값 일치 |
| 벡터 검색 | FLOAT32 1,536차원 887개. 정확 검색 및 HNSW 근사 검색 실행 성공 |

제거 전 Oracle FK 카탈로그에서 추출한 제약조건 이름과 복합 참조 순서, 관계별 의미는 [논리 관계 정의서](database/06_LOGICAL_RELATIONSHIPS.md)에 보존했다. 선택 참조의 구성 컬럼에 NULL이 있으면 미지정으로 취급했다. DDL은 확인된 대상의 `ALTER TABLE … DROP CONSTRAINT` 10개로 제한했다. 공통 사전 점검 도구가 이 작업에서 사용하지 않는 VIEW 생성 및 DELETE 권한을 누락으로 표시했으나, 대상 스키마의 ALTER 권한 및 실제 접속 계정을 확인했다.

## PK 승계와 참조 검토

26개 테이블의 PK 구성과 컬럼 순서를 카탈로그에서 확인했다. 논리 관계 50개의 부모·자식 키 타입과 길이가 일치한다. `FIRST_LOC_NO`, `LAST_LOC_NO`, `PARENT_LOC_NO`와 국가의 수출·수입 역할처럼 의미가 다른 참조는 역할 접두어를 사용한다.

- **1:N 식별 관계**는 `TCA_CLSF_DCSN_ITEM (CLSF_DCSN_ID, ITEM_NO)`, `TCA_DOC_LOC (DOC_ID, LOC_NO)`, `TCA_TARIFF_COMPONENT (TARIFF_ENTRY_ID, COMPONENT_NO)`에 부모 키를 선두로 승계한다. 복합 부모 키는 `TCA_HS_CD_EVD`, `TCA_STANDARD_ITEM_SPEC`, `TCA_STRATEGIC_LINK_EVD`에 해당 순서로 승계한다.
- **N:M 매핑**에서 `TCA_DOC_ARTIFACT`는 `(DOC_ID, SOURCE_ARTIFACT_ID)`, `TCA_STRATEGIC_LINK`는 `(HS_EDITION_ID, HS_CD, STRATEGIC_CONTROL_ID)`를 사용한다. `TCA_CUSTOMS_TERRITORY_COUNTRY`는 양쪽 부모 키 뒤에 이력 구분용 `EFFECTIVE_FROM`을 둔다. 두 번째 부모 키가 PK 뒤쪽에 있다는 이유로 순서를 변경할 필요는 없다.
- **비식별 관계**인 청크의 첫 위치·마지막 위치는 한 청크가 페이지를 걸칠 수 있으므로 PK에 넣지 않는다. 결정 근거의 선택 구성품 참조도 근거 자체의 PK에 넣지 않는다. 독립적인 업무 ID와 식별 관계의 복합 PK를 구분했다. 검토한 PK에서 동일 식별 목적의 별도 인조 PK는 발견되지 않았다.
- 기존 논리 참조 50개 중 43개는 자식 쪽 선두 인덱스로 조회할 수 있다. 나머지 7개는 관세의 수입·수출·원산지 국가 및 원산지 관세 영역, 무역조치의 부과 국가, 무역조치 대상의 국가·관세 영역이다. 모두 선택 참조다. 실제 조회 조건의 실행 계획에서 병목이 확인되는 관계만 인덱스 추가를 검토한다. 이 점검에서 PK나 인덱스를 추가·변경하지 않았다.

## 기타 표준 확인

| 검토 항목 | 결과 |
| --- | --- |
| 명명 및 표준 약어 | 테이블 26개, 컬럼 397개, 인덱스 67개가 승인된 매핑과 일치. PK 이름과 실제 PK 순서 확인 |
| 업무 식별자 | 업무 ID 생성 기본값 9개가 해당 표준 시퀀스를 참조. 하위 순번 및 코드 기반 PK는 업무 범위에 맞게 유지 |
| 공통 관리 컬럼 | 26개 테이블에 등록·수정 일시와 주체 4개씩 존재. NOT NULL, 일시 기본값, 문자 길이 및 타입 확인 |
| 한글 코멘트 | 테이블 26개와 컬럼 397개에 한글 코멘트 존재 |
| 타입 및 CLOB | 확장 문자열 전환 정의와 기존 타입 보존. 유일한 CLOB `TCA_DOC.EXTRACTED_BODY`는 원문 위치만으로 복원할 수 없는 문서 전문을 보존 |
| 업무 유효기간 | 기간 경계 컬럼이 있는 11개 테이블에서 역전 및 비자정 값 0건. 문서의 확정 기간 중복 0건. 쓰기 경로에서 교차 행 방지 절차를 적용하는지는 이번 DB 점검에서 검증하지 않음 |
| RAG·GraphRAG | 문서·파일·위치·청크와 분류 근거의 논리 추적 경로 유지. RAG의 Oracle 벡터 검색 확인. 그래프 적재 및 애플리케이션 실행 검증은 범위 밖 |

신규 적재에서는 부모 행을 먼저 적재하고, 적재 전 참조를 확인하며, 완료 후 고아 검사를 실행한다. 물리 FK 제거로 이후 참조 맞춤은 적재 경로와 정기 검증에서 관리한다.

## 갱신 문서와 SQL

- [논리 ERD와 물리 구조](database/03_ERD_PHYSICAL_DESIGN.md), [테이블 정의서](database/05_TABLE_SPECIFICATION.md), [논리 관계 정의서](database/06_LOGICAL_RELATIONSHIPS.md)
- 기존 문서 버전 제거 및 DB 표준 이관 결과에 현재 물리 FK 상태를 별도로 표시했다.
- `database/oracle/trade_compliance_assistant/`의 57번은 제거 이력, 58번은 별도 승인용 복구문, 59번은 제거한 10개 관계의 전후 검증, 60번은 전체 논리 관계 검증이다. 58번은 실행하지 않았다. `90_oracle_standard_current_schema_create.sql`에서 물리 FK 생성문 10개를 제거했다. 앞 번호 이관 SQL은 이전 작업 기록이다.

애플리케이션 소스 변경, 벡터 재생성, 외부 AI API 호출, Git 커밋 및 푸시는 0건이다.
