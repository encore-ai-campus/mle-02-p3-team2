# 한국 수입 품목분류·관세율 Oracle SQL

**팀이 함께 쓰는 Oracle DB 에는 이미 구조와 데이터가 있다. 아래 DDL·등록 SQL 을 다시 실행하지 않는다.**

## DDL 위치

DDL·권한 SQL 은 이 저장소에 두지 않는다. DB 구조는 ERD 를 참고한다.
DDL 이 필요한 도구와 시험은 DDL 위치를 환경 변수 `TCA_DDL_DIR` 로 지정한다. 지정하지 않으면 해당 시험은 건너뛴다.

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

## 150~154 세관장 확인 요건 (2026-12-22 작성, 2차 키 승계 구조, 2026-12-23 적재·PK 적용)

전략물자(`TCA_STRATEGIC_CONTROL` → `TCA_STRATEGIC_LINK` → `TCA_STRATEGIC_LINK_EVD`)와 같은 구조다. 150 은 `TCA_CSTM_CFRM`(요건 기준, 시퀀스 `SEQ_TCA_CSTM_CFRM` 하나)·`TCA_CSTM_CFRM_LINK`(TCA_HS_CD 키 + 기준 ID + 적용 시작일)·`TCA_CSTM_CFRM_CHK`(TCA_HS_CD 키 + 수출입 구분)·`TCA_CSTM_CFRM_EVD`(연결 키 + 원천 파일·시트·행 번호, 응답 8항목 원문)와 일반 인덱스 9개·PK 4개(`PK_<테이블명>`)·코멘트를 만든다. 물리 PK 는 두고 FK·CHECK 는 두지 않는다(2026-12-23 사용자 결정). 자식 테이블 PK 는 부모 키를 승계한다. 153 은 출처 행·이용 조건 1번·공통코드 그룹 4개(`IMEX`·`CFRM_LAW`·`CFRM_AGNC`·`CFRM_SRC_KIND`)·원천 파일 코드(`JSONL`·`OPEN_API`)를 넣는다(COMMIT 없음). 154 는 1차 구조(옛 표 2개·시퀀스 2개)를 지우며 `load_customs_confirm.py --drop-old --execute` 로만 돌린다(1차 표인지 칸으로 확인). 적재는 `tools/data_pipeline/load_customs_confirm.py --execute`, 검증은 151, 되돌리기는 152(별도 승인). 절차는 [수입 요건 수집·적재 안내](../../../src/trade_compliance_assistant/docs/04_실행가이드/수입요건_수집_PC_실행.md).

## 155 고시 이름 코멘트 (2026-12-22 실행 완료)

`TCA_CLSF_DCSN` 테이블 코멘트와 `PUBLISHED_ON`·`NOTICE_ENTRY_NO`·`DCSN_REF_NO` 컬럼 코멘트 4건을 화면·문서와 같은 "관세청 품목분류 고시"로 바꾼다. 코멘트만 바꾸며 구조·데이터·컬럼 이름은 그대로다. 90번 생성 DDL 에도 같은 문구를 반영했다. `apply_ddl.py` 는 COMMENT ON 을 받지 않으므로 SQL 도구에서 ACADEMY_USER 로 실행한다. 다시 돌려도 안전하고, 원복 문구는 파일 주석에 있다. 2026-12-22 에 운영 DB 에 실행하고 다시 조회해 4건만 바뀐 것을 확인했다.

## 156 현행 스키마 스냅샷 (2026-12-23)

`156_schema_snapshot_20261223.sql` 은 그날 DB 의 시퀀스·테이블(38개, 백업 테이블 2개 포함)·PK/UNIQUE·인덱스·코멘트·채번 함수를 사전 뷰에서 뽑은 기록용 DDL 이에요(뷰 0개, 물리 FK 0건). 실행해 검증하지 않았으니 새로 구축할 때는 기존 절차를 따라 주세요.
