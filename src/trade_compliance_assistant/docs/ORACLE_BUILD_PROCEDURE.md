# Oracle 신규 환경 구축 절차 (현행)

2026-12-15 기준으로 **현행 스키마에서 실제로 쓸 수 있는** 절차만 적는다. 91·99·100번 SQL 은 이전 테이블 이름을 참조해 실행되지 않으므로 이 절차에 넣지 않았다 (파일은 이력으로 보존). SQL 은 `database/oracle/trade_compliance_assistant/` 에 있다.

| 단계 | 작업 | 도구·파일 | 현재 상태 |
|---|---|---|---|
| 1 | 스키마 생성과 접속 계정 권한 부여 | `01_create_schema_admin.sql`, `128_proposed_id_standard_admin_grant.sql` (관리자 계정) | 사용 가능 |
| 2 | 사전 점검: 접속 계정, 대상 DB, 권한, VECTOR 지원 | `database/oracle/tools/preflight.py` | 사용 가능 |
| 3 | 업무 테이블 31개, 인덱스, 시퀀스, 채번 함수 생성 | `90_oracle_standard_current_schema_create.sql` (PL/SQL 이 있어 SQL Developer 스크립트 실행 F5) | 빈 스키마용 (`MAX_STRING_SIZE=EXTENDED`, `DATA` 테이블스페이스, VECTOR·HNSW 필요). 빈 DB 에서 실행해 보지 않았다 |
| 4 | Private Synonym 등록 | `database/oracle/tools/register_private_synonyms.py --owner TRADE_COMPLIANCE_ASSISTANT` | 사용 가능 |
| 5 | 원천 파일 등록, 국가·관세 영역·HS 판본·코드 적재 | `tools/data_pipeline/load_reference_data.py` | **사용 불가.** 이전 컬럼 이름을 써서 현행 스키마에서 실행되지 않는다. 재개발 후 사용 |
| 6 | 관세율 적재 | `tools/data_pipeline/load_tariff_data.py` | 현행 컬럼에 맞췄다(2026-12-16, 읽기 전용 대조만 확인). 5단계 결과가 있어야 하므로 빈 스키마에서는 아직 쓸 수 없다 |
| 7 | 문서·청크·벡터 적재 | `load_documents.py`, `build_chunks.py`, `build_vector_index.py` | `load_documents.py` 는 **사용 불가**(같은 사유). 청크·벡터는 5~6 이후 점검 |
| 8 | 공통코드 등록 (그룹 29·상세 306 + 기존 8행) | `113_oracle_common_code_load.sql` → 같은 세션에서 `115` 통과 후 COMMIT | 사용 가능. 단 115 의 일부 점검은 5~6 단계 적재 후에 의미가 있다 |
| 9 | 국가·관세 영역 관계 시드 (39행) | `117_oracle_territory_country_relation_seed.sql` | 사용 가능. 5단계의 국가·영역 마스터가 있어야 한다 |
| 10 | 검증 | `123_oracle_logical_relationship_audit.sql`, `115` | 사용 가능 |
| 11 | 데이터 사용 정책 테이블과 초기 정책 | `139` → `140` → `141` 통과 후 COMMIT (`142` 는 전후 비교 조회) | 초기 정책 32건은 5~7단계의 원천 파일이 있어야 의미가 있다 |

## 지금 신규 환경을 만들 수 있는 범위

**현재는 전체 DB 를 새로 구축할 수 없다.** 구조와 공통코드까지만 만들 수 있고, 데이터·임베딩을 채우는 적재 프로그램이 현행 스키마와 맞지 않는다. 신규 DDL 작성, 변경 이력 정리, 복구 시험은 하지 않았다.

- 단계 1~4, 8, 9 는 현행 SQL 로 실행할 수 있다. 결과는 빈 구조와 공통코드·관계 시드까지다.
- **데이터(5~7단계)는 적재 프로그램을 현행 스키마에 맞게 다시 만든 뒤에만 채울 수 있다.** 현재는 운영 DB 의 데이터를 읽어 옮기는 방법밖에 없다 (읽기 전용 원본, 별도 승인).
- 이 저장소에는 위 표의 SQL 만 옮겼다. 변경 이력·백업·복구용 SQL 은 옮기지 않았다.

재개발 대상과 재사용 후보 코드는 [재개발 대상 목록](REDEVELOPMENT_INVENTORY.md)에 있다. 90번 DDL 은 2026-12-15 `RATE_KIND_RAW` 제거를 반영했다(업무 컬럼 474개).

## 미해결 과제

- 데이터 적재 프로그램 5개가 현행 스키마와 맞지 않는다 (재개발 범위).

## 채번 함수와 시퀀스 (2026-12-15)

- 90번 DDL 이 업무 시퀀스 9개와 `FN_GET_BIZ_ID` 를 만든다. 함수는 PL/SQL 이므로 90 번 전체를 SQL Developer 스크립트 실행(F5)으로 실행한다. 컬럼에 채번 DEFAULT 는 없다.
- 호출 계정(ACADEMY_USER)에는 관리자가 스키마 한정 `EXECUTE ANY PROCEDURE ON SCHEMA TRADE_COMPLIANCE_ASSISTANT` 를 부여해야 한다 (`128_proposed_id_standard_admin_grant.sql`).
- 적재 프로그램은 ID 를 INSERT 전에 `FN_GET_BIZ_ID('<TABLE>')` 로 받아 넣는다. 대량은 `SELECT FN_GET_BIZ_ID(:t) FROM DUAL CONNECT BY LEVEL <= :n`.
- 같은 날 한 테이블에서 999,999 번을 넘기지 않는다 (CYCLE). TCA_TARIFF_ENTRY 는 하루 1회 전체 적재를 원칙으로 한다.
