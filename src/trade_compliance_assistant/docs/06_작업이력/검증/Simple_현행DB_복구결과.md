# Simple 프로그램 현행 Oracle 구조 복구 결과

작성일 2026-12-15 · 기준 DB 커밋 `32a2f1b` (DB 구조 동결) · 대상 `simple/` · DB 변경 없음(조회 전용, ACADEMY_USER)

## 원인

`trade_repository.sql` 이 A-2 이전 이름을 쓰고 있었어요. 첫 쿼리 `select_schema_check` 부터 `TCA_DOCUMENT_CHUNK` 가 없어 시작 단계에서 중단되었어요.

## SQL 변경 (10개 모두 실행 확인)

| 쿼리 | 변경 |
|---|---|
| select_schema_check | 확인 테이블을 `TCA_DOC_SEM_CHUNK`·`TCA_TARIFF_ENTRY` 로 변경 |
| select_territories | `TCA_TERRITORY`(`TERRITORY_CD`,`NM_KO`,`NM_EN`). 국제 공통 영역(GLOBAL)은 수입국이 아니라 제외 |
| select_sources | `PROVIDER_NM`. 최신 약관·RAG 허용 조건은 유지 |
| select_chunks | `TCA_DOC_SEM_CHUNK` + `TCA_DOC` + `TCA_DOC_LOC`. 문서 판본·청크 정책 컬럼이 없어졌어요. 청크 ID 는 `DOC_ID:SEM_CHUNK_NO`. 단위(연번·통칙·주) 위치는 최상위 SECTION·ARTICLE 위치에서 오프셋 포함 관계로 찾아요 |
| select_chunks_by_vector | 같은 테이블, `CHUNK_POLICY_KEY` 바인드 제거 |
| select_decisions | `TCA_CLSF_DCSN` (`ITEM_NM`,`AGENCY_NM`…). 위치 테이블에 본문이 없어 `TCA_DOC.EXTRACTED_BODY` 를 위치 오프셋(0 기준)으로 잘라 와요 |
| select_decision_items / ids_by_entry | `TCA_CLSF_DCSN_ITEM` (`CD_ROLE_CD`,`HS_CD_RAW`,`HS6_CD`,`CURRENT_MATCH_CD`) |
| select_hs_headings | `TCA_HS_CD` ↔ `TCA_HS_EDITION` 을 (영역 구분, 영역 ID, 판본 ID) 복합 키로 연결, `SCHEME_CD='KOREAN_HSK'` |
| select_rates | 수입 영역은 `IMPORT_CUSTOMS_TERRITORY_*` 복합 키, HS 행은 영역·판본·HS_CD 복합 키, `UNIT_AMT`·`CURRENCY_CD`·`QTY_UNIT`, 파일명은 `TCA_SOURCE_ARTIFACT.FILE_NM` |

## 업무 규칙 반영

- 유효기간은 `VALID_START_DATE`/`VALID_END_DATE`, 양쪽 경계 포함, 종료일 `99991231` 은 종료일 미확정. 끝났거나 시작 전인 세율은 제외해요.
- 시작일이 NULL(외국 관세율표 전체)이면 `VALIDITY_STATUS=START_UNKNOWN` 으로 구분하여 "유효 시작일 미확인"을 표시하고 현재 적용 세율이라고 단정하지 않는다 (표·안내 문구·답변 고지).
- 한국 부호 224종은 공통코드 `TARIFF_RATE_KIND` 공식 명칭을, 외국 4종(BASE·MFN·FTA·PROVISIONAL)은 프로젝트 분류명을 써요. 한국 부호와 외국 분류는 합쳐 비교하지 않아요(기존 동작 유지).
- 국가 세번(`NATIONAL_CD_RAW`)과 HS 코드(`HS_CD`)의 역할을 구분해요. 삭제된 `RATE_KIND_RAW` 는 참조하지 않아요. 출처·이용 조건 표시는 그대로예요.

## Python 변경

`trade_repository.py`(청크 정책 제거, 세율 유효 표시·구분 명칭), `config.py`(`CHUNK_POLICY_KEY` 제거), `trade_answer_service.py`(고지 문구), `result_view.py`(열 이름 "한국 관세율구분 부호별", 유효 시작일 고지). 기존 테스트 `test_trade_tca_simple.py` 는 열 이름 기대값 한 줄만 새 이름으로 맞췄어요.

## 검증

실제 Oracle 읽기 전용: 스키마 확인 2, 영역 12개, 청크 887(결정 사례 청크 704), HS 소호 5,613, 결정 원문, 세율(VNM·KOR 330499). 벡터 검색: 저장 벡터 자기 검색 유사도 1.0, 저장 청크 본문을 API 로 임베딩해 저장 벡터와 비교한 코사인 0.95 (text-embedding-3-small 과 일치). 대량 임베딩·적재 없음.
CLI 질문 D01·E01·A01 과 Streamlit(기동, 화면 렌더링 + 실제 질문 1건) 정상. 기존 `test_trade_tca_simple.py` 61건 통과.
