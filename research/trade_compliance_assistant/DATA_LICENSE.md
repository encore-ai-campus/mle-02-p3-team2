# 데이터 출처 및 이용 조건

작성 2026-12-08. 출처 대장: [source_registry.csv](data/processed/source_registry.csv) · 상세: [공식 데이터 출처](references/01_공식_데이터_출처.md)

이 문서는 **데이터**의 이용 조건이다. 프로젝트 소스코드의 라이선스와는 별개이며, 아래 공공누리 조건은 스크립트와 문서에 적용되지 않는다 (저장소에 소스코드 라이선스는 지정되어 있지 않다).

## 1. 공공누리 제1유형 (출처표시) — 공유

라이선스: <https://www.kogl.or.kr/info/licenseType1.do> · 각 데이터 페이지의 "공공저작물: 출처표시(제1유형)" 표기를 2026-12-08 에 확인했다.

| 항목 | HS부호 | HS부호 단위별 품목명 | 국가별 관세율표 |
|---|---|---|---|
| 자료명 | 관세청_HS부호_20260101 | 관세청_HS부호 단위별 품목명_20260101 | 관세청_국가별 관세율표_20251231 |
| 제공기관 | 관세청 | 관세청 | 관세청 |
| 원본 URL | <https://www.data.go.kr/data/15049722/fileData.do> | <https://www.data.go.kr/data/15130660/fileData.do> | <https://www.data.go.kr/data/15051176/fileData.do> |
| 기준일 | 2026-01-01 | 2026-01-01 | 2025-12-31 |
| 수집일 | 2026-12-08 | 2026-12-08 | 2026-12-08 |
| 원본 파일 (`data/raw/`) | hs_code_kr.xlsx | hs_unit_names.xlsx | country_tariffs.zip |
| 가공 파일 (`data/processed/`) | hs_codes.csv, hs_hierarchy.csv | hs_codes.csv, hs_hierarchy.csv | tariff_rates.csv, tariff_coverage.csv |
| Git 공유 | 가능 | 가능 | 가능 |

원본 파일 3개는 공유 대상이지만 **현재 저장소에 없다** (작업 환경 미확보). `country_tariffs.zip` 은 약 78MB 로, 추가하면 GitHub 권장 크기(50MB) 경고가 나온다 (차단 기준 100MB 미만).

### 가공 방법 (`scripts/preprocess_data.py`)

- `hs_codes.csv`: 두 XLSX 를 코드 기준으로 병합. 10단위 앞 6자리로 누락 소호를 보완(`source_id=SRC_HS_KR_PREFIX`). 자릿수·체계·상위 코드·HS 버전 컬럼 추가.
- `hs_hierarchy.csv`: `hs_codes.csv` 의 상위-하위 관계.
- `tariff_rates.csv`: 6개국(미국·EU·중국·베트남·일본·인도) 파일에서 대상 HS6 28개만 추출해 세율 컬럼을 행으로 변환. `rate_pct_derived`, `note` 는 이 프로젝트가 파생한 값이다.
- `tariff_coverage.csv`: 파일별 행 수·HS6 연결 집계.

### 출처 표시

> 본 저작물은 관세청에서 작성하여 공공누리 제1유형으로 개방한 "관세청_HS부호", "관세청_HS부호 단위별 품목명", "관세청_국가별 관세율표"를 이용·가공하였으며, 해당 저작물은 공공데이터포털(<https://www.data.go.kr>)에서 무료로 내려받을 수 있습니다.

### 이용 시 주의사항

- **국가별 관세율표는 법적 효력이 없는 참고자료다** (제공 페이지 안내). 원문과 영문 등의 뜻이 다르면 원문이 우선하며, 해당 국가의 규정을 확인해야 한다. 제공 페이지는 해외 관세율표를 위·변조하거나 증빙으로 제출하면 처벌받을 수 있다고 안내한다.
- 가공본은 관세청의 공식 자료가 아니며, 관세청의 후원이나 특수한 관계를 뜻하지 않는다.
- 협정 원문과 값을 대조하지 않았다. 정확성과 최신성은 보장하지 않는다. HS부호는 2026-12-31 까지의 적용기간 자료다.

## 2. 자체 작성 정보 — 공유

| 파일 | 내용 | 근거 |
|---|---|---|
| countries.csv | 국가 코드·국가명 7건 | 스크립트에 직접 적은 값 |
| source_registry.csv | 출처 대장 | 직접 작성 |
| target_hs6.csv | 대상 HS6 코드와 사례 건수 | CLIP 목록의 집계값 (원문 없음) |
| psr_labels_seen.csv | 조회 화면의 협정·국가 표기와 건수 | FTA 포털 조회 결과의 집계값 (원문 없음) |

`scripts/`, 조사 문서, 보고서, 테스트 결과(코드·건수·점수)는 직접 작성했다.

## 3. 이용허락 미확인 — Git 제외 (로컬 보관, 삭제하지 않음)

| 자료 | 제공기관 · URL | 원본 / 가공 파일 |
|---|---|---|
| 협정별 원산지결정기준 | 관세청 FTA 포털 <https://www.customs.go.kr/ftaportalkor/ad/ftaTrtyPsr/psr.do> (공공누리 표시 미확인) | `data/raw/psr/` / origin_rules.csv |
| FTA 발효현황 | 관세청 FTA 포털 (공공누리 표시 미확인) | `data/raw/fta_status.html` / fta_agreements.csv (발효일 원문 문장 포함) |
| 품목분류 국내사례 | 관세청 CLIP <https://unipass.customs.go.kr/clip/index.do> (재배포 조건 미확인) | `data/raw/clip/` / classification_cases.csv, legal_references.csv, case_list_all.csv, target_cases.csv |
| HS 연계표 | UN Statistics Division <https://unstats.un.org/unsd/classifications/Econ> (재배포 조건 미확인) | `data/raw/un_hs*.xlsx` |
| 파생물 | 위 원문에서 생성 | `data/graph/`, `data/cache/`, tests/rag_answers.jsonl |

원문이나 발췌가 들어 있어 함께 제외한 문서·결과: `references/03`, `references/05`, `reports/04`, `reports/07`, `reports/08`, `tests/graph_2hop_samples.csv`. 공유 문서에서는 해당 파일을 링크 없이 `(Git 미포함)` 으로 표시한다.

`.env`, API 키, DB 접속 정보, 원문이 든 SQL, `local_docs/` 도 공유하지 않는다.
