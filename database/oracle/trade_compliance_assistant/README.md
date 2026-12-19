# 무역 업무 Oracle SQL

**팀이 함께 쓰는 Oracle DB 에는 이미 구조와 데이터가 있다. 아래 DDL·등록 SQL 을 다시 실행하지 않는다.**

## 현행 구조 (빈 DB 를 만들 때)

순서와 한계는 [구축 절차](../../../src/trade_compliance_assistant/docs/04_실행가이드/Oracle_신규환경_구축절차.md) 를 본다.
**지금은 전체 DB 를 재구축할 수 없다** (데이터 적재 프로그램이 현행 스키마와 맞지 않는다).

| 파일 | 내용 | 실행 계정 |
|---|---|---|
| `01_create_schema_admin.sql` | 업무 스키마 생성, 스키마 한정 권한 | 관리자 |
| `128_proposed_id_standard_admin_grant.sql` | 채번 함수 실행 권한 | 관리자 |
| `90_oracle_standard_current_schema_create.sql` | 업무 테이블 31개, 인덱스, 시퀀스, 채번 함수 | ACADEMY_USER |
| `113`, `115` | 공통코드 등록과 검증 | ACADEMY_USER |
| `117` | 국가·관세 영역 관계 시드 | ACADEMY_USER |
| `123` | 논리 관계 검사 (조회) | ACADEMY_USER |
| `139` → `140` → `141` | 데이터 사용 정책 테이블, 초기 정책, 검증 | ACADEMY_USER |
| `142` | 사용 정책 적용 전후 비교 (조회) | ACADEMY_USER |

도구: `database/oracle/tools/` (`preflight.py` 사전 점검, `register_private_synonyms.py` 시노님 등록).

## 이전 설계의 파일 (현행 구조에는 쓰지 않는다)

`02_create_tables.sql` 은 이전 `TC_` 모델용이고, `06`~`09`, `12` 는 그 다음 설계 단계(테이블 32개)의 것이다. 현행 구조는 `90` 이 정의한다.
