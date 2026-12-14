# Oracle 업무 제약조건 단순화 결과

`ACADEMY_USER`로 `TRADE_COMPLIANCE_ASSISTANT`에 접속해 업무 테이블 26개의 업무용 CHECK 58개를 제거했다. 물리 FK는 이미 0개여서 이 단계에서 제거할 객체가 없었다.

| 항목 | 변경 전 | 변경 후 |
| --- | ---: | ---: |
| 업무 테이블 | 26 | 26 |
| 물리 FK | 0 | 0 |
| 업무용 CHECK | 58 | 0 |
| NOT NULL | 262 | 262 |
| PK | 26 | 26 |
| UNIQUE | 14 | 14 |
| 유효한 인덱스 | 67 | 67 |
| CLOB 컬럼 | 1 | 1 |
| 1,536차원 FLOAT32 임베딩 | 887 | 887 |
| TEMP_ 원본 테이블 | 6 | 6 |

제거 대상을 Oracle 카탈로그의 실제 조건식과 컬럼의 NULLABLE 속성으로 구분했다. 단일 컬럼의 `IS NOT NULL` 식과 `NULLABLE=N`이 일치하는 262개를 모두 보존했다. 이름이 지정된 NOT NULL에도 같은 판별 기준을 적용했다. 제거한 58개 이름과 기존 `SEARCH_CONDITION` 원문은 [제약조건 정의서](database/07_CONSTRAINTS.md)에 있다.

업무 테이블별 전후 행 수, 컬럼 정의 및 DEFAULT, 보존 제약조건의 이름과 상태, 테이블 및 인덱스의 객체 ID와 데이터 객체 ID가 일치했다. `TCA_DOC.EXTRACTED_BODY`와 핵심 업무 데이터 및 임베딩 값의 전후 검증값이 일치했고 정확 벡터 검색과 HNSW 근사 검색을 실행했다. 적용 SQL은 지정된 업무 CHECK를 제거하는 DDL로 제한했다.

논리 관계 50개에서 고아 참조 0건을 확인했다. 기간 컬럼이 있는 11개 업무 테이블에서 종료 경계 역전과 날짜에 시각이 섞인 경우는 0건이었다. 문서의 확정 유효기간 중복도 0건이었다. 향후 새 데이터의 코드·상태·범위 및 복합 업무 규칙은 애플리케이션과 공통 코드 체계에서 관리한다.

- 61번 SQL은 제거 이력이다. 62번 SQL은 별도 승인용 복구 정의이며 이번에 실행하지 않았다.
- 기존 60번 SQL로 논리 관계를 다시 검사했다. 63번 SQL에는 적용 후 실행한 유효기간 조회를 기록했다.
- 90번 신규 구축 DDL에서 업무 CHECK 58개의 생성문을 제거했다. 물리 FK 생성문도 없으며, PK 26개, UNIQUE 14개와 NOT NULL 컬럼 정의 262개를 유지했다.
- [논리 ERD와 물리 구조](database/03_ERD_PHYSICAL_DESIGN.md), [테이블 정의서](database/05_TABLE_SPECIFICATION.md), [논리 관계 정의서](database/06_LOGICAL_RELATIONSHIPS.md), [기존 DB 표준 적용 결과](ORACLE_DB_STANDARD_REFACTORING_RESULT.md)를 갱신했다.

애플리케이션 소스 변경, 임베딩 재생성, 외부 AI API 호출, Git 커밋 및 푸시는 0건이다.
