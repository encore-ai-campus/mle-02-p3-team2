# 무역 업무 Oracle SQL

**팀이 함께 쓰는 Oracle DB 에는 이미 구조와 데이터가 있다. 아래 DDL 을 다시 실행하지 않는다.**
다른 DB 에 처음부터 만들 때만 사용한다.

## 관리자(ADMIN) 실행

| 파일 | 내용 |
|---|---|
| `01_create_schema_admin.sql` | 업무 스키마 생성, `ACADEMY_USER` 에 이 스키마에 한정한 권한 부여 |

## 일반 사용자(ACADEMY_USER) 실행

| 순서 | 파일 | 내용 | 쓰기 |
|---:|---|---|---|
| 1 | `06_proposed_final_sequences.sql` | 시퀀스 12개 | DDL |
| 2 | `07_proposed_final_tables.sql` | `TCA_` 테이블 32개 | DDL |
| 3 | `08_proposed_final_indexes.sql` | 조회 인덱스 31개 | DDL |
| 4 | `09_proposed_final_comments.sql` | 한글 코멘트 | DDL |
| - | `12_verify_final_model.sql` | 구조 검증 | 읽기만 |

파일 이름의 `proposed` 는 설계 단계에서 붙인 이름이며 지금의 최종 모델이다.

`02_create_tables.sql` 은 이전 `TC_` 모델용이며 현재 구현(`simple`)은 쓰지 않는다.

데이터 적재 순서는 [Oracle Simple RAG 가이드](../../../docs/trade_oracle/ORACLE_GUIDE.md) 3절에 있다.
