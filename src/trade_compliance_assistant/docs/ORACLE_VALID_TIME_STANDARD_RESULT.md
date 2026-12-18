# Oracle 유효시간(Valid Time) 컬럼 표준 전환 결과

2026-12-15, `ACADEMY_USER` 로 `TRADE_COMPLIANCE_ASSISTANT` 에 적용했다. 적용 SQL 은 `database/oracle/trade_compliance_assistant/` 의 `108`(이름 변경), `111`(공통코드 시작일)이고 검증 SQL 은 `109` 다. 테이블 재생성과 데이터 복사는 하지 않았다.

## 변경 대상

`START_DATE` → `VALID_START_DATE`, `END_DATE` → `VALID_END_DATE`. 13개 테이블, 26개 컬럼:
`TCA_CMN_CD_GRP`, `TCA_CMN_CD`, `TCA_REL_TERRITORY_COUNTRY`, `TCA_HS_EDITION`, `TCA_HS_CD`, `TCA_HS_CD_EVD`, `TCA_CLSF_DCSN`, `TCA_STANDARD_ITEM_SPEC`, `TCA_TARIFF_ENTRY`, `TCA_TRADE_MEASURE`, `TCA_TRADE_MEASURE_EVD`, `TCA_DOC`, `TCA_DOC_LOC`.

## 공통코드 시작일

`VALID_START_DATE` 는 `VARCHAR2(8 BYTE)` NOT NULL, 기본값 없음. `VALID_END_DATE` 는 NOT NULL, 기본값 `'99991231'`.

| 그룹 | 코드 | 시작일 | 근거 (업무 데이터의 가장 이른 등록, Asia/Seoul) |
|---|---|---|---|
| `TERRITORY_KIND` | (그룹) | 20261211 | 소속 코드의 가장 이른 사용 |
| `TERRITORY_KIND` | `COUNTRY`, `CUSTOMS_UNION` | 20261211 | 이관 전 영역 구분 값을 가진 행 |
| `TERRITORY_KIND` | `GLOBAL` | 20261214 | `GLOBAL` 영역과 `TERRITORY_KIND_CD` 컬럼을 추가한 이관일. 12-11 등록 행의 `GLOBAL` 값은 그 이관이 채운 것 |
| `HS_SCHEME` | (그룹) | 20261211 | 소속 코드의 가장 이른 사용 |
| `HS_SCHEME` | `INTERNATIONAL_HS`, `KOREAN_HSK`, `TERRITORY_TARIFF` | 20261211 | `TCA_HS_EDITION` 판본 행 |

이 날짜는 **확인 가능한 업무 데이터에 근거해 정한 시스템 관리 시작일**이다. 실제 최초 사용일이 확정된 것은 아니며 코드의 법적 효력일도 아니다. 12월 11~13일 기준일로 조회하면 `GLOBAL` 은 유효 전으로 판정된다.

111번은 8행의 `UPDATE_DATE`·`UPDATE_USER_ID`(`TCA_VALID_TIME`)도 갱신했다. 일반 업무 테이블의 NULL 정책과 값은 바꾸지 않았다.

## 검증 결과

| 항목 | 결과 |
|---|---|
| 업무 테이블·컬럼·행 | 31개, 475개, 1,727,555행 유지 |
| 이름 변경 전후 값 지문 | 13개 테이블 동일 |
| 데이터 변경 | 공통코드 두 테이블만. 8행에서 시작일과 수정 관리 컬럼 2개 외의 값 동일. 다른 29개 테이블은 최대 `ORA_ROWSCN` 동일 |
| 컬럼 정의·코멘트 | 이름과 공통코드 시작일 NULL 허용 외 차이 없음. 컬럼 순서 유지 |
| NOT NULL | 324 → 326 |
| PK·UNIQUE·FK·업무 CHECK | 31, 15, 0, 0 |
| 인덱스 | 85개 VALID. 유효기간 컬럼을 쓰는 7개 포함 |
| INVALID 객체 | 0개 |
| 논리 관계 57개 | 위반 0건 |
| 날짜 형식·기간 역전 | 13개 테이블 0행 |
| 공통코드 그룹·상세 | 고아 0, 상세 기간이 그룹 기간을 벗어난 행 0, 기준일 사용 가능 6행 |
| 기간 중복 | **3개 테이블만 검사**(`TCA_HS_EDITION`, `TCA_REL_TERRITORY_COUNTRY`, `TCA_DOC`), 0쌍. 나머지 10개는 계열 키 미확정으로 완료하지 않음 |

## 백업과 원복

| 테이블 | 행 | 내용 |
|---|---:|---|
| `BACKUP_TCA_CMN_CD_GRP_20261215` | 2 | 111번 직전 |
| `BACKUP_TCA_CMN_CD_20261215` | 6 | 111번 직전 |
| `TEMP_CMN_20261215_{GRP,CD}_BAK`, `_ORIG` | 2, 6 | 104번 때의 백업·보존 원본. 변경 없음 |

원복 순서는 **112 → 110 → 106** 이다. 111번이 관리 컬럼을 갱신했으므로 112번 없이 106번을 실행하면 중단한다. 112번은 111번 이후 다시 수정되지 않은 행만 복원한다. 원복 SQL 은 파싱과 값 대조만 했고 실행하지 않았다.

## 한계

- 일부 인덱스 이름에 더 오래된 `EFFECTIVE_FROM` 이 남아 있다. 컬럼 참조는 새 이름이다.
- `database/ERD/` 의 PNG 그림은 다시 만들지 않았다.
- 데이터 품질 과제(관세율 기간 미확인, `20991231`, 기간 중복 기준, 옛 이름을 쓰는 소스)는 남아 있다.

## 기록

- [변경 전 카탈로그](database/BACKUP/20261215_TCA_VALID_TIME_PRE_CATALOG.json) · [변경 후 카탈로그](database/BACKUP/20261215_TCA_VALID_TIME_POST_CATALOG.json)
- [변경 전 값 지문](database/BACKUP/20261215_TCA_VALID_TIME_PRE_FINGERPRINT.json) · [이름 변경 직후 검증](database/BACKUP/20261215_TCA_VALID_TIME_RENAME_VERIFY.json) · [최종 검증](database/BACKUP/20261215_TCA_VALID_TIME_FINAL_VERIFY.json)
