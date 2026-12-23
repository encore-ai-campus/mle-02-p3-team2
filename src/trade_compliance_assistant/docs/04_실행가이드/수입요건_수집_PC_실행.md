# 수입 요건(세관장 확인 대상) 수집·적재 PC 실행 안내

화면(simple_project, simple_project_graph)의 후보 표 아래 "수입 요건" 줄과 자세히 보기의 "수입 요건 (세관장 확인 대상)" 표가 읽는 자료를 모으고 Oracle 에 넣어요.
자료가 없으면 화면은 "확인 필요"로 보이고, 값을 지어내지 않아요. 그래프 두 패키지(`simple_graph`, `simple_project_graph`)는 Neo4j 를 읽으므로 Oracle 적재를 확인한 뒤 `tools/data_pipeline/load_customs_confirm_graph.py` 를 실행해요(기본은 미리보기, 쓰기는 `--execute --confirm-database <이름>`). [그래프 설계](../03_데이터베이스/Neo4j_수입요건_그래프_설계.md)

## 1. 원천

| 항목 | 내용 |
| --- | --- |
| 이름 | 관세청_세관장확인대상물품(GW), 공공데이터포털 15101589 |
| 주소 | https://www.data.go.kr/data/15101589/openapi.do |
| 이용 조건 | 이용허락범위 제한 없음, 무료 |
| 트래픽 | 개발 계정 하루 10,000건 |
| 요청 | `hsSgn`(HS 10자리, 필수), `imexTpcd`(1 수출 · 2 수입, 필수). 목록형·앞자리 조회는 안 됨(2026-12-22 확인) |
| 응답 항목 | `aplyStrtDt`, `bfhnAffcRtmTpcd`(뜻 미확인, 모두 2), `dcerCfrmLworCd`·`Nm`, `hsSgn`, `reqApreIttCd`·`Nm`, `reqCfrmIstmNm`. totalCount 없음 |

## 2. 인증키

- 저장소 맨 위 폴더의 `.env` 에 `KCS_CONFIRM_ITEM_API_KEY=<포털의 인증키>` 를 넣어요. `.env` 는 커밋되지 않아요.
- 스크립트는 키를 화면·로그·파일에 쓰지 않고, 오류 문장 속 주소의 키도 `***` 로 가려요.

## 3. 수집 (파일로만)

```
uv run python -m trade_compliance_assistant.tools.data_pipeline.collect_customs_confirm --territory KOR
```

- 저장 폴더 `research/trade_compliance_assistant/data/raw/open/kr_customs_confirm/`: `items.jsonl`(요건 줄, 응답 항목 그대로)·`items.csv`(검토용)·`checks.csv`(번호별 조회 기록, 0건 포함)·`manifest.json`·`samples/`·`probe/`
- 하루 9,500번에서 멈추고, 다음 날 같은 명령이면 `checks.csv` 에 정상으로 남은 번호는 건너뛰고 이어서 받아요.
- 연결이 끊기면 5·15·30·60초 쉬고 다시 시도하고, 그래도 안 되면 그 번호를 ERROR 로 남기고 다음으로 가요(다음 실행에 다시 부름).
- `--plan` 은 호출 없이 남은 번호 수만 보여 줘요.

## 4. Oracle 테이블·적재 (2차, 키 승계 구조)

| 순서 | 파일·명령 | 내용 |
| --- | --- | --- |
| 0 | `... load_customs_confirm --drop-old` → `--drop-old --execute` (154 파일) | 1차 구조(옛 `TCA_CSTM_CFRM`·`TCA_CSTM_CFRM_CHK`·`SEQ_TCA_CSTM_CFRM`·`SEQ_TCA_CSTM_CFRM_CHK`)가 있으면 지움. 1차 표인지 칸으로 확인한 것만, 2차 표는 건너뜀 |
| 1 | `... load_customs_confirm --apply-ddl` (150 파일) | 시퀀스 1개, 테이블 4개, 일반 인덱스 9개, PK 4개, 코멘트 (물리 PK 있음·FK 없음, CHECK 없음: 2026-12-23 사용자 결정). 이미 있으면 건너뜀 |
| 2 | `... load_customs_confirm --apply-codes` (153 파일, 끝에 COMMIT) | 출처 행 `SRC_KR_CUSTOMS_CONFIRM`, 이용 조건 1번, 공통코드 그룹 `IMEX`·`CFRM_LAW`·`CFRM_AGNC`·`CFRM_SRC_KIND`, 원천 파일 코드 `JSONL`·`OPEN_API` |
| 3 | `uv run python -m trade_compliance_assistant.tools.data_pipeline.load_customs_confirm` | 계획만 (판본, 판본에 없는 번호 수, 넣을 기준·연결·조회 기록·근거 수, 새 코드 수) |
| 4 | `... load_customs_confirm --execute` | 새 법령·기관 코드 추가 + 기준·원천 파일 등록 + 조회 기록·연결·근거 MERGE + COMMIT. 다시 돌려도 중복 없음 |
| 5 | `... load_customs_confirm --verify` (151 파일) | 건수, 논리 키·업무 키 중복, 연결↔기준·근거↔연결·조회 기록↔연결·HS·코드·출처 고아 0행 확인 |
| 되돌리기 | `152_proposed_customs_confirm_drop.sql` | 별도 승인 후에만 |

시퀀스 DROP 권한: `DROP SEQUENCE` 는 ACADEMY_USER 권한으로 안 돼요(2026-12-22 PC 실행에서 ORA-01031). 0번에서 테이블은 지워지고 시퀀스에서 멈추면, 도구가 남은 객체를 알려 줘요. 그때 스키마 주인 계정(TRADE_COMPLIANCE_ASSISTANT)으로 `SEQ_TCA_CSTM_CFRM`·`SEQ_TCA_CSTM_CFRM_CHK` 를 지운 뒤 `--drop-old` 로 남은 것이 없는지 보고 1번부터 이어 가요. 152(되돌리기)의 `DROP SEQUENCE` 도 같은 계정으로 실행해요.

남은 번호를 더 받은 뒤에는 3번(계획)과 4번(`--execute`), 5번(검증)만 다시 돌리면 새 번호만 더해지고, 이미 있는 줄은 갱신돼요. 원천 파일 행은 같은 행(공개본 키 = 수집 시작일)의 해시·크기를 갱신해요.

## 5. 테이블

| 테이블 | 논리 키 (앞부분은 부모에서 이어받음) | 채번 | 내용 |
| --- | --- | --- | --- |
| `TCA_CSTM_CFRM` 세관장확인 요건(수입요건) - 법령·승인기관별 | CSTM_CFRM_ID | `SEQ_TCA_CSTM_CFRM` + `FN_GET_BIZ_ID` | 수출입 구분·확인 법령·요건 승인 기관 코드·확인 서류명 한 벌 (업무 유일, 일반 인덱스) |
| `TCA_CSTM_CFRM_LINK` 품목별 세관장확인 요건(수입요건) | TCA_HS_CD 키(TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD) + CSTM_CFRM_ID + VALID_START_DATE | 없음 | HS 6단위, 적용 종료일, 수집 일시 |
| `TCA_CSTM_CFRM_CHK` 품목별 세관장확인 조회 결과(수입요건) | TCA_HS_CD 키 + IMEX_CD | 없음 | HS 6단위, 출처, 요건 줄 수, 결과 코드, 조회 일시 (요건 0건 번호도 남김) |
| `TCA_CSTM_CFRM_EVD` 품목별 세관장확인 요건 근거(수입요건) | 연결 키 + SOURCE_ARTIFACT_ID + SHEET_NO(1) + ROW_NO(items.jsonl 줄 번호) | 없음 | 응답 8항목 원문(*_RAW), 수집 일시 |

논리 관계: TCA_HS_CD 키 → `TCA_HS_CD`(한국 HSK 판본, 기본 `HSK2026`), CSTM_CFRM_ID → `TCA_CSTM_CFRM`, 출처 → `TCA_DATA_SOURCE`, 원천 파일 → `TCA_SOURCE_ARTIFACT`(items.jsonl 한 행), 코드 → `TCA_CMN_CD`.
새 약어(사전 추가 대상): CSTM(CUSTOMS), CFRM(CONFIRM), CHK(CHECK), IMEX(IMPORT·EXPORT), APRV(APPROVE), AGNC(AGENCY), CNT(COUNT), SRC(SOURCE).
