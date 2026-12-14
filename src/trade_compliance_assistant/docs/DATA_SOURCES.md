# 데이터 출처와 수집 방법

Oracle `TCA_` 테이블에 적재한 자료는 아래 7개 파일이 전부다. 이용 조건은 2026-12-11 에 확인했고, 같은 내용을 DB 의 `TCA_DATA_SOURCE`, `TCA_SOURCE_TERMS`, `TCA_SOURCE_ARTIFACT` 에 저장한다.

## 1. 출처

| # | 자료 | 제공 | 이용 조건 | 기준 | 적재 결과 |
|---|---|---|---|---|---|
| 1 | [HS부호](https://www.data.go.kr/data/15049722/fileData.do) | 관세청 | 공공누리 제1유형 (출처표시) | 2026-01-01 | 2·3 으로 HS 6자리와 HSK 코드 28,393건 |
| 2 | [HS부호 단위별 품목명](https://www.data.go.kr/data/15130660/fileData.do) | 관세청 | 공공누리 제1유형 | 2026-01-01 | 위에 포함 |
| 3 | [국가별 관세율표](https://www.data.go.kr/data/15051176/fileData.do) | 관세청 | 공공누리 제1유형. 법적 효력 없는 참고자료 | 2025-12-31 | 11개 관세 영역의 세율 294,329건 |
| 4 | [품목번호별 관세율표](https://www.data.go.kr/data/15051179/fileData.do) (한국) | 관세청 | 공공누리 제1유형. 세율 구분 부호의 뜻 미확인 | 2026년 적용분 | 세율 380,216건 |
| 5 | [국가·지역별 표준코드](https://www.data.go.kr/data/15076566/fileData.do) | 외교부 | 이용허락범위 제한 없음 | 2026-07-28 수정본 | 국가 229건 |
| 6 | [품목분류 변경고시 제2026-55호 별표](https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593) | 관세청 | 저작권법 제7조 (국가의 고시) | 2026-09-14 | 결정 685건 |
| 7 | [관세법 별표 관세율표](http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp) | 대한민국 | 저작권법 제7조 (법령) | 2022-12-31 개정 | 통칙, 부·류의 주 (청크 183개) |

3·4 의 국가별 세번에서 국가 HS 코드 139,711건을 함께 만든다.

## 2. 수집 방법

모두 로그인·API 인증키 없이 내려받은 파일이다. 웹 화면을 긁어 모은 자료는 없다.

| # | 받은 방법 | 받은 날 | 저장 경로 (프로젝트 루트 기준) |
|---|---|---|---|
| 1~3 | 공공데이터포털 파일 다운로드 (`research/trade_compliance_assistant/scripts/collect_data.py` 또는 상세 페이지의 다운로드) | 2026-12-09 | `research/trade_compliance_assistant/data/raw/` 의 `hs_code_kr.xlsx`, `hs_unit_names.xlsx`, `country_tariffs.zip` |
| 4 | 공공데이터포털 파일 다운로드 (`.../scripts/collect_open_data.py`) | 2026-12-10 | `research/trade_compliance_assistant/data/raw/open/kr_tariff_by_item.xlsx` |
| 5 | 공공데이터포털 파일 다운로드 | 2026-12-11 | `data/trade_compliance_assistant/raw/country_codes/mofa_country_codes.csv` |
| 6 | 국가법령정보센터의 별표 파일 링크 | 2026-12-11 | `data/trade_compliance_assistant/raw/notice/classification_change_notice_2026-55.pdf` |
| 7 | 국가법령정보센터의 별표 파일 링크 | 2026-12-11 | `data/trade_compliance_assistant/raw/tariff_schedule/customs_act_tariff_schedule_20221231.hwp` |

원천 파일은 Git 에 넣지 않는다. 다른 PC 에서는 위 링크에서 받아 같은 경로에 둔 뒤 아래 SHA-256 으로 같은 파일인지 확인한다.
제공 기관이 파일을 갱신하면 값이 달라지고 적재 건수도 달라질 수 있다.

| 파일 | SHA-256 |
|---|---|
| `hs_code_kr.xlsx` | `020661f75ac044be0eec049013b074be77ca8fb6d13f8283666f1f3e594054e5` |
| `hs_unit_names.xlsx` | `9a5a942b5e44a817bf3fb9ef6145fa23ef110a9692e4f3e0b84eb33672409ba2` |
| `country_tariffs.zip` | `d62547d76386182eb98988feb8fa2d3a46a62fe4007c18d5f16bdbf798245e9a` |
| `kr_tariff_by_item.xlsx` | `be4450bab5dad09a6b8278371f3c078e54ac899aa098212bd09124bfd46407c4` |
| `mofa_country_codes.csv` | `4e638dda505ecb49eda415ee80c402d6ba9b481423097eedaff9fa276af46e4e` |
| `classification_change_notice_2026-55.pdf` | `b9f9e92f1a7401883eeda1015c956782b9ed390b17280e412844337270af9cdc` |
| `customs_act_tariff_schedule_20221231.hwp` | `3b14a5f9b99e29279cc6990e26a618bd422098a40912e585889f66ef5ff54eb3` |

## 3. 가공

| 원천 | 가공 | 코드 (`data_pipeline/`) |
|---|---|---|
| 엑셀·CSV | 행 단위로 읽어 코드·품목명·세율 저장. 세율 원문을 보존하고, 해석할 수 있는 표기만 구성요소로 나눔 | `load_reference_data.py`, `load_tariff_data.py`, `tariff_rate_parser.py` |
| 고시 PDF | 텍스트 추출 → 연번 단위 분리, 쪽 위치 기록, 결정 번호 자동 추출 | `document_parsers.py`, `load_documents.py` |
| 관세율표 HWP | 문단 추출 → 통칙 호, 부·류의 주 단위 분리 | `hwp_reader.py`, `document_parsers.py` |
| 결정·규정 본문 | 청크 분할 후 `text-embedding-3-small` 임베딩 (887건) | `build_chunks.py` |

적재 명령은 [가이드 3.3](ORACLE_GUIDE.md)에 있다.

## 4. 쓰지 않은 자료

- CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표와 그 파생 자료: 이용 조건 문제로 쓰지 않는다.
- 국가 마스터의 나미비아(원천의 2자리 코드 빈칸)와 유럽연합(3자리 코드 빈칸) 행은 값을 지어내지 않고 제외했다. 유럽연합은 관세 영역으로는 등록했다.
