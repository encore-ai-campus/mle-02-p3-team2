# 전략물자 연계 및 무역규제 공식 자료 적재 결과

ACADEMY_USER로 TRADE_COMPLIANCE_ASSISTANT에 반영했어요. 업무 테이블 29개와 기존 스키마 구조를 유지했어요.

## 수집·비교 및 원천 보존

| 자료 | 기존 확보 | 신규 수집·적재 판단 |
|---|---|---|
| 무역안보관리원 HSK 연계 포털 CSV | 원본 2,161행, 가공 10,104쌍 | 공식 재다운로드 SHA-256 동일. 원본의 쉼표별 번호에서 끝 구두점만 제거한 집합이 기존 가공 10,104쌍과 일치 |
| YesTrade 제38차 연계표 | 기존 적재 없음 | 2026-09-01 공개 본문과 공식 첨부 확인. 2,151행에서 9,530쌍. 포털 CSV 대비 추가 723·제외 1,297쌍. 제38차 XLSX만 Oracle에 적재하여 구판과 혼합 방지 |
| 산업통상부 대한국 수입규제 | 235행 | 공식 재다운로드 해시 동일. 관리번호별 관측 235건 적재 |
| 산업통상부 덤핑방지관세 | 160행 | 공식 재다운로드 해시 동일. 원천 레코드 160건 적재 |
| 기존 가공 무역규제 | 395행 | 집계 참고. 원천 물리행을 직접 추적하기 위해 공식 CSV 두 건에서 다시 정제 |

파일과 첨부 URL·수집시각·해시 메타데이터는 research/trade_compliance_assistant/data/raw/open에 별도 저장했어요. 포털 전략 CSV 재다운로드본의 해시는 c7bb0a19e7a58150a30d562c1c07c7d5eabb40a8f8e4f6d20ee84b953ffa4005예요.

| Oracle 아티팩트 | 파일 | SHA-256 |
|---|---|---|
| 20261213_000021 | yestrade_hsk_20260901_6896f6ad9200.xlsx | 6896f6ad92005831ed0db4b1d995b6930202e475832bc471fa511e32dc4ff065 |
| 20261213_000022 | import_restrictions_on_korea_official_10f0f30b7489.csv | 10f0f30b7489e8bc535d6aa2727d55d52f03614b41a35aecb8f7235eb5472bce |
| 20261213_000023 | kr_antidumping_duties_official_157b4bb12882.csv | 157b4bb12882638dfe781b122843aa7a21f4e8aa8c148863b69131207c040918 |

[YesTrade 제38차 연계표](https://www.yestrade.go.kr/user/boards/69/posts/23249) · [무역안보관리원 포털 CSV](https://www.data.go.kr/data/15034135/fileData.do) · [수입규제 현황](https://www.data.go.kr/data/3039436/fileData.do) · [덤핑방지관세](https://www.data.go.kr/data/3038723/fileData.do)

## 정제와 보류

- 전략물자 통제번호 1,336개를 제38차 별표 2 연계표의 후보 번호로 등록했어요. 쉼표를 분리하고 끝 마침표만 정규화했어요. 10자리 HSK를 HSK2026의 기존 코드와 정확히 대조했어요. 매핑 보류 0행. 통제번호 전체 문자열이 근거 컬럼 한도를 넘겨 최초 트랜잭션을 되돌렸어요. 재실행에서는 연결별 개별 원문 번호를 자르지 않고 저장했고, 전체 목록은 파일·시트·행으로 복원돼요. 공식 연계표는 확인 후보이며 법적 판정은 아니에요.
- 대한국 규제 235행은 조사개시일과 갱신일을 근거 필드에 유지했어요. 시행 시작일 235건은 미확인으로 NULL, 종료일 미확정은 99991231. ‘조사중’과 ‘규제중’은 원천 관측 상태이며 현재 확인된 유효 상태로 소급 판정하지 않아요. 한국 덤핑방지관세 160행은 원천 부과 시작일과 제공된 종료일 및 법령 문구를 보존했어요.
- 조치·원천 행의 적재 보류는 0건이에요. 단, GCC 부과 관할 2행은 마스터에 없어 원천명만 남겼고, 구분자가 빠진 ‘미국캐나다’ 대상 표기 2행은 추정 분리하지 않았어요. 두 행에 함께 등장한 다른 명확한 대상은 적재했어요. 이 부분의 대상/관할 연결은 보류예요.
- 두 적재 CSV에는 HS 코드 필드가 없어요. 별도 KOTRA 공식 공개 자료에 수입국 HS 필드가 있으나, 해당 자료는 공공누리 제3유형 변경금지 표기가 있고 산업통상부 관리번호와의 동일 조치·판본 매핑이 확인되지 않았어요. 현행 업무 구조에도 조치–HS 관계 슬롯이 없어요. 해당 자료의 변환 적재를 보류했고 HS 연결을 생성하지 않았어요. 조치별 법령·공고의 품목코드 원문과 판본 근거를 먼저 확보해야 해요. [KOTRA 공개 데이터와 이용조건](https://www.data.go.kr/data/15128187/fileData.do)
- 이번 파일은 무료 공개 다운로드로 계정·API 키가 필요하지 않았어요. YesTrade에서 판정 결과 등록·출력에만 기업 계정이 필요해요. 공개 연계표의 데이터베이스 재배포·AI 이용 권한은 확인 범위 밖이므로 이번 출처 약관은 내부 SQL 후보 조회로 한정했어요. [YesTrade 이용 안내](https://www.yestrade.go.kr/judgements/self/guide)

## 변경 전후 전체 건수

| 업무 테이블 | 이전 | 이후 |
|---|---:|---:|
| TCA_CLSF_DCSN | 685 | 685 |
| TCA_CLSF_DCSN_EVD | 685 | 685 |
| TCA_CLSF_DCSN_ITEM | 1,586 | 1,586 |
| TCA_COUNTRY | 229 | 229 |
| TCA_CUSTOMS_TERRITORY | 12 | 12 |
| TCA_DATA_SOURCE | 8 | 11 |
| TCA_DOC | 2 | 2 |
| TCA_DOC_ARTIFACT | 2 | 2 |
| TCA_DOC_CHUNK | 0 | 0 |
| TCA_DOC_LOC | 2,469 | 2,469 |
| TCA_DOC_PAGE | 779 | 779 |
| TCA_DOC_SEM_CHUNK | 887 | 887 |
| TCA_HS_CD | 168,104 | 168,104 |
| TCA_HS_CD_EVD | 168,104 | 168,104 |
| TCA_HS_EDITION | 13 | 13 |
| TCA_REL_CUSTOMS_TERRITORY_COUNTRY | 39 | 39 |
| TCA_REL_DOC_SEM_CHUNK_PAGE | 865 | 865 |
| TCA_SOURCE_ARTIFACT | 19 | 22 |
| TCA_SOURCE_TERMS | 8 | 11 |
| TCA_STANDARD_ITEM_NM | 3,750 | 3,750 |
| TCA_STANDARD_ITEM_SPEC | 26,873 | 26,873 |
| TCA_STRATEGIC_CONTROL | 0 | 1,336 |
| TCA_STRATEGIC_LINK | 0 | 9,530 |
| TCA_STRATEGIC_LINK_EVD | 0 | 9,530 |
| TCA_TARIFF_COMPONENT | 655,326 | 655,326 |
| TCA_TARIFF_ENTRY | 674,545 | 674,545 |
| TCA_TRADE_MEASURE | 0 | 395 |
| TCA_TRADE_MEASURE_EVD | 0 | 395 |
| TCA_TRADE_MEASURE_TARGET | 0 | 508 |


적재 전 0행은 전략물자 3개·규제 3개와 고전적 청크였어요. 이제 0행은 TCA_DOC_CHUNK 하나이며 기존 지시에 따라 고정 길이 청크 생성은 별도 단계예요. 행이 존재하더라도 전략 후보는 제38차 연계표 범위, 규제는 두 공식 스냅샷 범위이며 모든 법령·시점·HS 연결을 포괄하지 않아요. 관계·판본·원천 정보의 보강이 필요한 범위는 위 보류와 같아요.

## 검증과 실제 업무 조회

PK 및 기존 업무 유일 제약이 적용된 상태에서 업무별 동일 MERGE를 재실행해 추가 행 0건을 확인했어요. 기존 논리 참조 50개 감사에서 고아 0건. 원천 HSK 문자열 불일치, 양쪽 대상 키가 없는 행, 시작일 역전 0건. 조치와 근거 행 수 395:395예요. 두 검색에서 파일과 물리 행을 확인했어요.

```sql
SELECT k.CONTROL_SCHEME, k.CONTROL_NO, a.FILE_NM, e.SHEET_NO, e.ROW_NO
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_STRATEGIC_LINK_EVD e
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_STRATEGIC_CONTROL k
  ON k.STRATEGIC_CONTROL_ID=e.STRATEGIC_CONTROL_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT a
  ON a.SOURCE_ARTIFACT_ID=e.SOURCE_ARTIFACT_ID
WHERE e.HS_CD='2504900000'
ORDER BY k.CONTROL_NO FETCH FIRST 1 ROWS ONLY;

SELECT m.SOURCE_MEASURE_KEY,e.STATUS_RAW,e.INVESTIGATION_DATE,m.START_DATE,
       a.FILE_NM,e.ROW_NO
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_TRADE_MEASURE m
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_TRADE_MEASURE_EVD e
  ON e.TRADE_MEASURE_ID=m.TRADE_MEASURE_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT a
  ON a.SOURCE_ARTIFACT_ID=e.SOURCE_ARTIFACT_ID
WHERE m.SOURCE_MEASURE_KEY='2389';
```

첫 조회는 통제 후보 0C004와 제38차 XLSX 1번 시트 2행을, 두 번째는 조사중 상태·조사일 20260408·시작일 NULL과 원천 CSV 2행을 반환했어요. 업무 테이블 구조·RAG·애플리케이션 및 임베딩은 변경하지 않았어요. Git에 반영하지 않았어요.
