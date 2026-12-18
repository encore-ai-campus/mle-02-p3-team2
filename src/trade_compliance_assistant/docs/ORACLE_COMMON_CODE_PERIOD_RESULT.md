# Oracle 공통코드 정렬 순번·유효기간 추가 결과

2026-12-15, `ACADEMY_USER` 로 `TRADE_COMPLIANCE_ASSISTANT` 의 `TCA_CMN_CD_GRP`, `TCA_CMN_CD` 를 재생성 방식으로 변경했다. 적용 SQL 은 저장소의 `database/oracle/trade_compliance_assistant/104_oracle_common_code_period_apply.sql`, 검증 SQL 은 같은 폴더의 `105_oracle_common_code_period_verify.sql` 이다. 신규 공통코드는 적재하지 않았다.

## 구조

| 테이블 | 변경 전 | 변경 후 (COLUMN_ID 순서) |
|---|---|---|
| `TCA_CMN_CD_GRP` | 7개 | `CMN_CD_GRP_ID`, `CMN_CD_GRP_NM`, `CMN_CD_GRP_DESC`, **`SORT_NO`**, **`START_DATE`**, **`END_DATE`**, `CREATE_DATE`, `CREATE_USER_ID`, `UPDATE_DATE`, `UPDATE_USER_ID` (10개) |
| `TCA_CMN_CD` | 8개 | `CMN_CD_GRP_ID`, `CMN_CD`, `CMN_CD_NM`, `CMN_CD_DESC`, **`SORT_NO`**, **`START_DATE`**, **`END_DATE`**, `CREATE_DATE`, `CREATE_USER_ID`, `UPDATE_DATE`, `UPDATE_USER_ID` (11개) |

| 추가 컬럼 | 코멘트 | 타입 | NULL | 기본값 |
|---|---|---|---|---|
| `SORT_NO` | 정렬 순번 | `NUMBER(5)` | NOT NULL | 없음 |
| `START_DATE` | 유효 시작일자 | `VARCHAR2(8 BYTE)` | 허용 | 없음 |
| `END_DATE` | 유효 종료일자 | `VARCHAR2(8 BYTE)` | NOT NULL | `'99991231'` |

## 초기값과 조회 규칙

- 그룹: `TERRITORY_KIND` 10, `HS_SCHEME` 20.
- 상세: `COUNTRY`·`CUSTOMS_UNION`·`GLOBAL` 10·20·30, `INTERNATIONAL_HS`·`KOREAN_HSK`·`TERRITORY_TARIFF` 10·20·30.
- 8행 모두 `START_DATE` NULL, `END_DATE` `99991231`.
- **공통코드 전용 규칙:** `START_DATE` 가 NULL 인 코드는 현재 사용 가능 코드 조회에서 제외하지 않는다. 과거 유효 시작일은 미확인으로 구분한다. 일반 업무 데이터의 유효기간 규칙에는 적용하지 않는다.
- 그룹과 상세의 유효기간을 함께 검사한다. 사용 종료는 행을 지우지 않고 `END_DATE` 를 닫는다.

## 검증 결과

| 항목 | 결과 |
|---|---|
| 업무 테이블·컬럼 | 31개 / 469 → 475개 |
| 업무 행 합계 | 1,727,555행, 변경 전과 동일 |
| 기존 8행 | 업무 값과 등록·수정 관리 컬럼 4개가 보존 원본과 양방향 차이 0 |
| 다른 29개 테이블 | 행 수, 최대 `ORA_ROWSCN`, 최종 DDL 시각, 컬럼·코멘트·제약·인덱스 동일 |
| PK | `PK_TCA_CMN_CD_GRP`, `PK_TCA_CMN_CD` 이름·컬럼 동일, ENABLED·VALIDATED |
| 전체 제약 | PK 31, UNIQUE 15, NOT NULL 320 → 324, FK 0, 업무 CHECK 0 |
| 인덱스 | 85개 모두 VALID |
| 코멘트 | 두 테이블의 컬럼 21개 모두 있음, 기존 코멘트 동일 |
| 권한·시노님·트리거·의존 객체 | 두 테이블 변경 전후 0건 |
| INVALID 객체 | 0개 |
| 논리 관계 57개 | 고아 0. 영역 참조의 부분 NULL·GLOBAL 금지 위반 0 |
| 정렬 순번·날짜 형식·그룹 누락·기간 | 위반 0행, 기준일 사용 가능 코드 6행 |

## 백업·보존 테이블

| 테이블 | 행 | 내용 |
|---|---:|---|
| `TEMP_CMN_20261215_GRP_BAK` | 2 | 변경 전 데이터 사본 |
| `TEMP_CMN_20261215_CD_BAK` | 6 | 변경 전 데이터 사본 |
| `TEMP_CMN_20261215_GRP_ORIG` | 2 | 이름을 바꾼 원본 (PK `PK_TEMP_CMN_20261215_GRP_ORIG`) |
| `TEMP_CMN_20261215_CD_ORIG` | 6 | 이름을 바꾼 원본 (PK `PK_TEMP_CMN_20261215_CD_ORIG`) |

네 테이블은 보존한다. 정리 SQL `107_proposed_common_code_period_cleanup.sql` 은 별도 승인 전 실행하지 않는다. 원복 SQL `106_oracle_common_code_period_restore.sql` 은 공통코드 값이 바뀌기 전까지만 쓸 수 있고 실행하지 않았다.

## 한계

- 새 테이블은 옵티마이저 통계를 수집하지 않았다.
- 백업 공간 잔여량과 DDL 원문(`DBMS_METADATA`)은 실행 계정에 권한이 없어 확인하지 못했다.
- `database/ERD/` 의 PNG 그림은 다시 만들지 않았다.

## 기록

- [변경 전 카탈로그](database/BACKUP/20261215_TCA_CMN_CD_PERIOD_PRE_CATALOG.json)
- [변경 후 카탈로그](database/BACKUP/20261215_TCA_CMN_CD_PERIOD_POST_CATALOG.json)
- [105번 실행 결과](database/BACKUP/20261215_TCA_CMN_CD_PERIOD_VERIFY_RESULT.json)
