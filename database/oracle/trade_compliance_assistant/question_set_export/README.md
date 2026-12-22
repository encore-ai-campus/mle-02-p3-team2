# 질문 세트 원천 데이터 추출

질문 세트 평가와 분류 규정 데이터 점검에 필요한 Oracle 원천 테이블을 CSV로 내보내는 도구다. 행 내용은 이 문서에 포함하지 않는다.

## 실행

저장소 루트에서 실행한다.

```powershell
uv run python database/oracle/trade_compliance_assistant/question_set_export/export_question_set_data.py
```

기존 환경의 `oracledb`와 `python-dotenv`를 사용한다. `database/oracle/tools/oracle_connect.py`의 `connect_app()`으로 접속하며, 접속 직후 첫 SQL 문장으로 `SET TRANSACTION READ ONLY`를 실행한다. 이후 실행 SQL은 스크립트가 SELECT 또는 WITH 단일 문장인지 검사한다. 모든 조회를 한 트랜잭션에서 마친 뒤 rollback하고 연결을 닫는다. DDL·적재·복구 스크립트는 실행하지 않는다.

## 출력 파일

CSV는 UTF-8 BOM, 쉼표 구분, `csv` 모듈의 최소 인용 규칙으로 쓴다. 줄바꿈을 포함한 본문은 CSV 인용 필드 안에 그대로 보존된다. NULL은 빈 칸이다. 결정·위치 본문은 문서 전문의 0 기준 시작·끝 오프셋으로 자르며 Oracle CLOB 앞부분과 대조한 뒤 내보낸다.

| 파일 | 원천·행 단위·키 | 주요 내용 |
|---|---|---|
| `01_clsf_dcsn.csv` | `TCA_CLSF_DCSN`, 결정 1건, `CLSF_DCSN_ID` | 결정 유형·상태·연번·품명·설명·결정 이유·적용 규정·유효기간 |
| `02_clsf_dcsn_item.csv` | `TCA_CLSF_DCSN_ITEM`, 결정 품목 1건, `(CLSF_DCSN_ID, ITEM_NO)` | 구성품·조건·근거·HS 코드·역할·범위·현행 일치 상태 |
| `03_clsf_dcsn_evd.csv` | `TCA_CLSF_DCSN_EVD`와 `TCA_DOC_LOC`, 결정 근거 위치 1건 | 결정 근거 역할과 문서·위치 키, 원천 위치·오프셋·위치 본문 |
| `04_doc.csv` | `TCA_DOC`, 문서 1건, `DOC_ID` | 문서 메타데이터와 `BODY_LENGTH`; 전문은 CSV에서 제외 |
| `docs_full/<DOC_ID>.txt` | `TCA_DOC.EXTRACTED_BODY`, 문서 전문 | UTF-8, BOM 없음 |
| `05_doc_loc.csv` | `TCA_DOC_LOC`와 `TCA_DOC`, 위치 1건, `(DOC_ID, LOC_NO)` | 문서 종류·위치·원천·오프셋·유효기간·잘라낸 위치 본문 |
| `06_rule_units.csv` | 해석 규정 문서의 최상위 부·류 주 단위, `(DOC_ID, LOC_NO)` | 단위 원문과 포함 의미 청크 수·번호·청크 본문 연결 |
| `07_sem_chunks.csv` | `TCA_DOC_SEM_CHUNK`, 의미 청크 1건, `(DOC_ID, SEM_CHUNK_NO)` | 결정·규정 청크, 문서 종류·위치·단위·결정·원천 연결 및 본문 |
| `08_hs_edition.csv` | `TCA_HS_EDITION`, 판본 1건, 영역·판본 복합키 | 체계 코드·판본명·유효기간 |
| `09_hs_cd.csv` | 한국 HSK·국제 HS 체계의 `TCA_HS_CD`, HS 코드 1건 | 판본·코드·품명·유효기간·현재 HSK 표시·원천 파일 ID 목록 |
| `10_cmn_cd.csv` | `TCA_CMN_CD`와 `TCA_CMN_CD_GRP`, 코드 1건 | 그룹명·코드명·설명·정렬·유효기간 |
| `11_data_usage.csv` | `TCA_DATA_USAGE`, 원천별 이용 판정 1건 | 이용 판정 이력·원천 파일·릴리스 정보·최신 사용 조건 |

결정과 품목은 `CLSF_DCSN_ID`, 결정과 근거는 `CLSF_DCSN_ID`, 문서와 위치·청크는 `DOC_ID`, 위치는 `LOC_NO`, 판본과 HS 코드는 `(TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD)`로 연결한다. 파일별 행 수·컬럼·SHA-256, 연결·오프셋 검증, 요청된 값 분포는 `output/manifest.json`에 기록한다.

`output/`은 `.gitignore` 대상이며 CSV, manifest, 전문 파일은 Git 추적 대상이 아니다. 스크립트를 다시 실행하면 같은 이름의 출력 파일을 덮어쓴다.

`data/20261221/`은 2026-12-21 13:44 KST에 추출한 질문 세트 원천 데이터 스냅샷이다. 다시 추출하면 결과는 `output/`에 생성되며, 보존할 때는 필요에 따라 새 날짜 폴더로 복사한다.
