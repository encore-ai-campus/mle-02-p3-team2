# PK·공통 채번 함수 표준화 조사 결과와 실행 계획

작성일 2026-12-15. 1~8절은 승인 전 조사·설계 기록이고, 승인 후 실행 결과는 9절, 동결은 10절이에요. (1~8절의 '미실행' 표기는 조사 시점 기준)
표준 본문은 `local_docs/guides/DATABASE_DESIGN_GUIDE.md` 3.3~3.9절, 실행 SQL 은 `database/oracle/trade_compliance_assistant/124~133_*.sql`.

## 1. 권한 확인 (ACADEMY_USER, 실제 조회)

| 항목 | 결과 |
|---|---|
| CREATE PROCEDURE, CREATE ANY PROCEDURE (세션 권한) | 있음 |
| CREATE SEQUENCE (세션), 스키마 한정 CREATE ANY SEQUENCE | 있음 |
| 스키마 한정 ALTER/DROP ANY SEQUENCE | **없음** → 시퀀스 RENAME 불가, 새 시퀀스 생성으로 대체 |
| 스키마 한정 EXECUTE ANY PROCEDURE | **없음** |
| 대상 스키마 함수·프로시저·패키지·트리거 | 없음 (FN_GET_BIZ_ID 미존재) |
| ACADEMY_USER 의 Private Synonym | 0개 (이 프로젝트 객체 대상) |

해석: `CREATE ANY PROCEDURE` 로 다른 스키마에 함수를 **만들 수는 있어요**. 그러나 소유 스키마 TRADE_COMPLIANCE_ASSISTANT 는 접속할 수 없는 계정이라 소유자가 EXECUTE 를 부여할 수 없고, ACADEMY_USER 는 `EXECUTE ANY PROCEDURE` 가 없으면 함수를 호출하지 못하아요.
→ 관리자가 한 번 실행할 `128_proposed_id_standard_admin_grant.sql` (스키마 한정 `GRANT EXECUTE ANY PROCEDURE ON SCHEMA ...`)이 필요해요. 이번에는 실행하지 않았어요. 함수 생성 전에 이 부여를 요청하는 편이 좋다 (생성 자체에는 불필요).
함수는 `AUTHID DEFINER` 로 소유 스키마의 시퀀스를 쓰므로 ACADEMY_USER 에 시퀀스 NEXTVAL 권한은 따로 필요 없어요. 시노님은 FN_GET_BIZ_ID 이름이 다른 프로젝트와 겹칠 수 있어 만들지 않고 스키마를 붙여 호출해요.

## 2. PostgreSQL 원본 분석 (fn_get_biz_id)

- trade: `fn_get_biz_id(p_table_name text)`, SQL 함수, 스키마 고정, `format('%I.%I', ...)::regclass` 로 안전하게 시퀀스를 찾고 `to_char(now() AT TIME ZONE 'Asia/Seoul','YYYYMMDD') || '_' || lpad(nextval(...),6,'0')` 반환. 컬럼 `DEFAULT fn_get_biz_id('<table>')` 로 자동 채번.
- card_benefit(db_pipeline): plpgsql, 이름 정규식 검증, `to_regclass` + relkind='S' 확인, 오류 코드 22023/42P01. 같은 의도를 더 엄격하게 구현.
- 계승한 의도: 함수 한 개, 인자는 테이블 이름, `seq_<table>` 규칙, Asia/Seoul 날짜, 6자리 일련번호, 입력 검증과 존재 확인. 차이: Oracle 은 DEFAULT 호출 대신 명시 호출.

## 3. 31개 테이블의 PK 구조

| 구분 | 테이블 | 채번 |
|---|---|---|
| 대리키 업무 ID (9) | TCA_CLSF_DCSN, TCA_DATA_SOURCE, TCA_DOC, TCA_HS_EDITION, TCA_SOURCE_ARTIFACT, TCA_STRATEGIC_CONTROL, TCA_TARIFF_ENTRY, TCA_TERRITORY, TCA_TRADE_MEASURE | 공통 채번 함수 대상 |
| 자연키·코드 | TCA_COUNTRY(COUNTRY_CD), TCA_CMN_CD_GRP, TCA_CMN_CD 등 | 채번 없음 |
| 부모 PK 승계 + 업무 순번 | 나머지 (ITEM_NO, EVD_NO, PAGE_NO, CHUNK_NO, SEM_CHUNK_NO, LOC_NO, COMPONENT_NO, TARGET_NO, TERMS_NO, REL_SEQ, 증거 시트·행 번호 등) | 업무 규칙 순번, 시퀀스 없음 |

불필요한 대리키는 발견되지 않았어요. 9개 대리키는 모두 원천 자연키에 UNIQUE 가 있고(TCA_DOC 만 자연키 UNIQUE 없음 — 확인 필요 항목), 자식 테이블 PK 로 승계된다 (TARIFF_ENTRY 는 TCA_TARIFF_COMPONENT 가 승계, TERRITORY 는 8개 테이블 승계). 대리키를 자연키로 되돌리는 변경은 이번 범위가 아니에요.
**TCA_DOC**: 자연키 UNIQUE 가 없어요. 재적재 시 중복 방지 수단이 ID 뿐이에요. 구조 변경 없이 보고만 한다 (문서 적재가 시작될 때 업무 키 UNIQUE 필요 여부를 결정).

## 4. 시퀀스 현황 (실제 카탈로그 11개, GitHub DDL 9개와 다름)

| 시퀀스 | 다음 값 | 판정 |
|---|---|---|
| SEQ_TCA_CLSF_DCSN | 686 | 표준 |
| SEQ_TCA_CLASSIFICATION_DECISION | 686 | 폐기된 옛 이름. 사용처 없음(의존 객체 0). 삭제하지 않고 보존 |
| SEQ_TCA_CUSTOMS_TERRITORY | 14 | **이름 불일치.** 대상 테이블은 TCA_TERRITORY. 표준 이름 SEQ_TCA_TERRITORY 로 이어서 사용 |
| SEQ_TCA_DATA_SOURCE | 13 | 표준 |
| SEQ_TCA_DOC | 3 | 표준 |
| SEQ_TCA_DOCUMENT | 3 | 폐기된 옛 이름. 보존 |
| SEQ_TCA_HS_EDITION | 14 | 표준 |
| SEQ_TCA_SOURCE_ARTIFACT | 24 | 표준 |
| SEQ_TCA_STRATEGIC_CONTROL | 5345 | 표준 (실제 사용 번호 최대 4008, 번호 간격은 재적재로 소모된 결번) |
| SEQ_TCA_TARIFF_ENTRY | 674546 | 표준 |
| SEQ_TCA_TRADE_MEASURE | 791 | 표준 (최대 사용 630) |

설정은 11개 모두 MIN 1, MAX 999999, 증가 1, CYCLE, NOORDER, NOCACHE 로 표준과 같다 (124 의 4번 문장 0행).
**SEQ_TCA_TERRITORY 이행 방식**: ALTER ANY SEQUENCE 가 없어 RENAME 을 못 써요. 새 시퀀스를 기존 `LAST_NUMBER`(=14)에서 시작하게 만들고 기존 시퀀스는 보존한다 (126). DEFAULT 제거(130) 전에는 기존 시퀀스를 그대로 써야 하므로 126 과 130 사이에 TCA_TERRITORY 에 새 ID 를 만들지 않아요. (126→127→128→129→130 을 연속으로 진행해요.)
ADMIN 으로 `ALTER ANY SEQUENCE` 를 받으면 정확한 RENAME 도 가능하다 (126 머리 주석의 대안).

## 5. 기존 PK 값 검증 (읽기 전용 실측)

9개 테이블 모두 NULL 0, 형식(`^[0-9]{8}_[0-9]{6}$`) 위반 0, 날짜 값 무효 0.

| 테이블 | 행 수 | 날짜 | 최대 번호 | 시퀀스 다음 값 |
|---|---|---|---|---|
| TCA_TARIFF_ENTRY | 674,545 | 20261211 하루 | 674,545 | 674,546 |
| TCA_STRATEGIC_CONTROL | 1,336 | 20261213 | 4,008 | 5,345 |
| TCA_TRADE_MEASURE | 395 | 20261213 | 630 | 791 |
| TCA_CLSF_DCSN | 685 | 20261211 | 685 | 686 |
| TCA_SOURCE_ARTIFACT | 22 | 1211~1213 | 23 | 24 |
| 그 외 4개 | 2~13 | | | 다음 값 > 최대 번호 |

모든 시퀀스의 다음 값이 해당 테이블 최대 번호보다 크다 → 새 발급 값이 기존 ID 와 같은 번호가 되는 충돌은 없어요. 중복 PK 는 PK 제약이 보장해요.

## 6. 위험과 권고 (표준 변경은 하지 않고 보고만)

1. **TCA_TARIFF_ENTRY 용량**: 6자리(999,999) 상한에 대해 현재 674,546 에서 약 325,000건 남았어요. 같은 날 재적재(약 674,545건)를 하면 순환 때문에 번호가 앞선 번호와 겹쳐 PK 중복 오류가 나요. 날짜가 다르면 충돌하지 않아요. 적재 프로그램은 `오늘 접두 ID 개수 + 건수 < 999,999` 를 확인해야 하고 하루에 한 번의 전체 적재만 해야 해요. 자릿수 확대(7자리, VARCHAR2(21)) 또는 NOCYCLE 은 PK 길이 변경(자식 PK 승계 포함)이라 이번에는 변경하지 않아요. 대안: ①하루 1회 전체 적재 원칙 유지(권장), ②TARIFF_ENTRY 만 일 단위로 나눠 적재, ③7자리 확대(별도 승인).
2. **명시 ID 적재**: `load_tariff_data.py` 가 `allocate_ids()`(`tca_support.py`)로 NEXTVAL 을 직접 호출해요. 재개발 시 `FN_GET_BIZ_ID` 호출로 바꾼다 (배치는 `CONNECT BY LEVEL <= :n` 한 번 조회). 지금은 수정하지 않는다 (재개발 대상으로 재개발_대상_목록.md 에 기록).
3. **자정 경계**: 날짜와 NEXTVAL 이 별도 시점이라 날짜가 하루 어긋날 수 있으나 유일성에는 영향이 없어요.
4. **DEFAULT 제거 시점**: 130 은 재개발된 프로그램이 FN_GET_BIZ_ID 를 호출하게 된 뒤에 실행해요. 기존 프로그램은 DEFAULT 에 의존한다 (SG 처럼 INSERT 에서 ID 를 생략하는 코드가 있으면 130 이후 ORA-01400).
5. **성능**: 함수는 호출당 딕셔너리 조회와 동적 SQL 이 들어요. 1,000건 규모 측정은 129 에서 해요. 수십만 건은 배치 조회를 써요.

## 7. 실행 SQL (모두 미실행, 승인 후 순서대로)

| 번호 | 내용 | 실행 계정 | 성격 |
|---|---|---|---|
| 124 | 사전 점검 | ACADEMY_USER | 읽기 전용. **이번에 실행해 통과** |
| 125 | 시퀀스 설정·상태, DEFAULT 식 백업 테이블 생성 | ACADEMY_USER | 신규 테이블 1개 (BACKUP_TCA_ID_STANDARD_20261215) |
| 126 | SEQ_TCA_TERRITORY 생성(기존 값에서 이어서) | ACADEMY_USER | 신규 시퀀스 1개 |
| 127 | FN_GET_BIZ_ID 생성 | ACADEMY_USER | 신규 함수 1개 |
| 128 | EXECUTE ANY PROCEDURE ON SCHEMA 부여 | **ADMIN (미승인)** | 권한 |
| 129 | 함수 검증 (테스트 시퀀스·테이블 사용) | ACADEMY_USER | 테스트 객체 2개 |
| 130 | 9개 컬럼 DEFAULT 제거 | ACADEMY_USER | ALTER 9건 |
| 131 | 사후 검증 | ACADEMY_USER | 읽기 전용 |
| 132 | 복구 | ACADEMY_USER | 필요 시만 |
| 133 | 테스트 객체 정리 | ACADEMY_USER | DROP, 별도 승인 |

실행 후 객체 변화: 시퀀스 11→12(SEQ_TCA_TERRITORY), 함수 0→1, 백업 테이블 +1, 업무 테이블 31·컬럼 474 변화 없음, 채번 DEFAULT 9→0. 129 가 끝나기 전에는 테스트 테이블 때문에 TCA_ 테이블이 32개로 보여요.
NEXTVAL 은 ROLLBACK 되지 않아요. 129 는 실제 업무 시퀀스를 소모하지 않도록 테스트 시퀀스(SEQ_TCA_FN_TEST)만 호출해요. 업무 시퀀스 호출은 승인 후 재개발 적재에서만 일어나요. 이번에 확인하지 못한 항목(검증 생략): 함수 실제 컴파일·실행, 상한 순환 동작, 두 세션 동시 호출, 128 부여 후 ACADEMY_USER 호출 가능 여부.

## 8. DB 구조 동결 준비 상태

- 동결 전 남은 일: 126~131 실행(승인 필요), 128 의 ADMIN 부여 승인 또는 대안 결정, TCA_DOC 자연키 UNIQUE 필요 여부 결정, 90번 DDL 에 채번 DEFAULT 제거·SEQ_TCA_TERRITORY·함수 반영(실행 후 반영, 현재 90 은 실행 전 상태 유지), ERD·05·06·08 문서 갱신(실행 후).
- 조사로 확인된 구조 불일치: SEQ_TCA_CUSTOMS_TERRITORY 이름, 90 DDL 의 시퀀스 9개 대 실제 11개(옛 이름 2개 잔존), 채번 DEFAULT 방식.

## 9. 실행 결과 (2026-12-15, 최종)

사용자 승인 후 ACADEMY_USER 로 실행했어요. 128 은 사용자가 ADMIN 에서 직접 부여했고 `EXECUTE ANY PROCEDURE` 적용을 확인했어요. 기존 프로그램·적재 작업 실행 여부는 확인했다 (이 PC 의 python·java 프로세스는 Jupyter·SQL Developer 확장뿐). 데이터 변경과 업무 시퀀스 NEXTVAL 호출은 없었어요.

| SQL | 결과 |
|---|---|
| 124 | 통과. 시퀀스 11개 표준 설정, 기존 PK 9개 테이블 형식 위반 0, DEFAULT 9 |
| 125 | 백업 BACKUP_TCA_ID_STANDARD_20261215 (시퀀스 77행, DEFAULT 9행) |
| 126 | SEQ_TCA_TERRITORY 생성, 다음 값 14 (기존과 같음) |
| 127 | FN_GET_BIZ_ID VALID, 오류 0 |
| 129 | 형식 정상, 1000건 유일, 오류 -20801/-20802/-20803 정상, CYCLE(MAX 3) 1 2 3 1 2 3 1, 4세션x500 동시 호출 2000건 유일(7.2초), 함수가 COMMIT 하지 않음 확인 |
| 130 | 9개 컬럼 DEFAULT 제거. 값은 DEFAULT NULL(문자열 NULL)로 남음. `MODIFY ... DROP DEFAULT` 는 ORA-02000 이라 쓰지 않음. NEXTVAL DEFAULT 0 |
| 131 | 함수 VALID(DEFINER), 오류 0, 기존 시퀀스 값 백업과 동일, ID 컬럼 NOT NULL 유지(NULLABLE 0), PK 31, 업무 테이블 31, 컬럼 474, INVALID 0, TARIFF_ENTRY 674,545·TERRITORY 13·DOC 2 변경 없음, 트리거 0 |
| 133 | 테스트 테이블 2개 DROP. 테스트 시퀀스 2개는 DROP ANY SEQUENCE 권한 없음(ORA-01031)으로 남음 |
| 132 | 복구 불필요, 실행하지 않음 |

변경 후 객체: 시퀀스 14개(운영 9 + 보존 3 + 검증용 2), 함수 1개. 신규 환경 DDL(90)에는 업무 시퀀스 9개와 함수가 들어 있어요. DROP 한 테스트 테이블은 휴지통에 남아요.
검증 생략: 전체 업무 테이블 데이터 지문, 전체 행 수 재집계, 논리 관계 88개 검사 (지시에 따라 범위 밖).
알려진 한계: 05 문서의 일부 절이 옛 이름(TCA_CUSTOMS_TERRITORY 등)을 쓴다 (기존 불일치, 이번 변경 범위 밖). ERD PNG 는 재생성하지 않았어요. 기존 프로그램(`allocate_ids`, 옛 SQL)은 FN_GET_BIZ_ID 호출로 재개발해야 해요.

## 10. DB 구조 동결

이번 작업으로 DB 구조를 동결해요. 추가 구조 개선·연구는 하지 않아요. 동결 시점 구성: 업무 테이블 31, 컬럼 474, 업무 시퀀스 9, 채번 함수 1, 채번 DEFAULT 0, INVALID 0. TCA_TARIFF_ENTRY 6자리 용량(남은 약 325,000)과 TCA_DOC 자연키 UNIQUE 부재는 운영 주의사항으로만 남겨요.
