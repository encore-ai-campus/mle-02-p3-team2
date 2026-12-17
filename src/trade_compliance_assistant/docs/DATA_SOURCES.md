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

| 원천 | 가공 | 코드 (`tools/data_pipeline/`) |
|---|---|---|
| 엑셀·CSV | 행 단위로 읽어 코드·품목명·세율 저장. 세율 원문을 보존하고, 해석할 수 있는 표기만 구성요소로 나눔 | `load_reference_data.py`, `load_tariff_data.py`, `tariff_rate_parser.py` |
| 고시 PDF | 텍스트 추출 → 연번 단위 분리, 쪽 위치 기록, 결정 번호 자동 추출 | `document_parsers.py`, `load_documents.py` |
| 관세율표 HWP | 문단 추출 → 통칙 호, 부·류의 주 단위 분리 | `hwp_reader.py`, `document_parsers.py` |
| 결정·규정 본문 | 청크 분할 후 `text-embedding-3-small` 임베딩 (887건) | `build_chunks.py` |

적재 명령은 [가이드 3.3](ORACLE_GUIDE.md)에 있다.

## 4. 쓰지 않은 자료

- CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표와 그 파생 자료: 이용 조건 문제로 쓰지 않는다.
- 국가 마스터의 나미비아(원천의 2자리 코드 빈칸)와 유럽연합(3자리 코드 빈칸) 행은 값을 지어내지 않고 제외했다. 유럽연합은 관세 영역으로는 등록했다.

## 5. 공식 파일 기반 관세율 지원 후보 (2026-12-16)

2026-12-16 공식 기관 데이터 목록과 이용 조건을 웹에서 확인했다. 아래는 **추가 확보·갱신 후보**이며 1절의 기존 적재 목록과 구분한다. 이번 조사에서는 파일 자체를 새로 다운로드하거나 Oracle에 적재하지 않았다. 국가별 공식 관세율은 HS 코드 외에도 특혜 세율, 원산지, 추가 조치와 예외 조건의 해석이 필요하며 판본 발행일이 모든 행의 시행일을 뜻하지 않는다.

### 5.1 1차 개발 대상

| 관세 영역 | 공식 제공처 및 파일 형식 | 확인한 판본·갱신 | 이용 권한 및 주의 사항 | 상태 |
|---|---|---|---|---|
| 한국 | 관세청 [품목번호별 관세율표](https://www.data.go.kr/data/15051179/fileData.do), XLSX | 기존 2026년 적용분 | 공공누리 제1유형(출처 표시). 관세율 224종의 적용 규칙은 별도 업무 연구 | 기존 데이터 유지 |
| 미국 | USITC [HTS Archive](https://www.usitc.gov/harmonized_tariff_information/hts/archive/list), CSV/XLSX/JSON | 2026 HTS Revision 24, 2026-12-07. 개정별 아카이브 | [Data.gov 메타데이터](https://catalog.data.gov/dataset/harmonized-tariff-schedule-of-the-united-states-2025)의 파일별 Public Domain 표기 및 미국 내 저작권 보호 제외 명시. 미국 외 재배포·제3자 권리, API 서비스 약관은 별개 | 판본 파일 브라우저 수동 확보·검증 우선 |
| 영국 | [공식 UK Global Tariff 데이터 목록](https://www.data.gov.uk/dataset/2af878bc-f302-49fd-98ef-9d1f4a63a318/tariffs-to-trade-with-the-uk-from-1-january-20211), CSV(ODS 호환 표 포함), SQLite | v4.0.1683, 목록 갱신 2026-12-15(판본 메타데이터 발행 2026-12-14); 일 단위 판본 제공 | [판본 메타데이터](https://data.api.trade.gov.uk/v1/datasets/uk-tariff-2021-01-01/versions/v4.0.1683/metadata?format=html): [OGL v3](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) 참조, 출처 표시 조건으로 가공·상업 이용 가능. VAT·할당 물량 등 범위 제외, 북아일랜드 적용 체계 별도 확인 | 신규 관세 영역 후보, 실제 파일·적재 및 용량 검증 필요 |
| 대만 | 재정부 관무서 [공공데이터 80871](https://data.gov.tw/dataset/80871), CSV; [Tariff Database Download](https://portal.sw.nat.gov.tw/APGQ/GC453)는 추가 확보 경로 | 비정기 갱신, 메타데이터 수정 2026-03-11. 실제 파일 기준일·최신 여부 별도 확인 | [Open Government Data License v1.0](https://data.gov.tw/license): 목적·기간·지역 제한 없이 무상 저장·가공·제품/서비스 개발 허용, 지정 방식으로 출처 표시 필요 | 파일·3개 세율 열의 의미 및 최신성 검증 필요 |

영국 공식 판본 메타데이터는 품목 유효기간 외에 `measure__effective_start_date`, `measure__effective_end_date`, 세율식, 지역, 제외 지역, 조건, 주석, 법령 ID/URL을 명시한다. 종료일 결측 표시는 `#NA`이며 이를 무조건 영구 적용으로 해석하지 않는다. 전체 SQLite(약 2.6 GB)나 신고용 세번별 확장 CSV(약 362.9 MB)를 무조건 적재하지 않는다. 품목 CSV(약 3.4 MB)와 상위 계층에서 정의된 조치 CSV(약 32.5 MB)의 조합을 먼저 확인하고, 실제 상속 규칙·Oracle 저장 공간·중복 여부를 검토한다. 단순 세율만 비교할 수 있도록 임의로 지역·조치 조건을 버리지 않는다.

미국은 일반세율·특혜세율·Column 2·제98/99장·추가관세/각주를 확인해야 한다. 금번 판본 파일에 행 단위 시행일이 없을 수 있으며, 기존 미국 비교 연구는 `US_HTS_FILE_UPDATE_RESEARCH.md`에 기록되어 있다. 기존 다운로드 차단은 우회하지 않는다.

### 5.2 조건부 확대 후보

| 관세 영역 | 공식 제공처 | 파일·확인한 갱신 | 보류 사유 / 승인 조건 |
|---|---|---|---|
| EU | [European Commission TARIC](https://taxation-customs.ec.europa.eu/online-services/online-services-and-databases-customs/eu-customs-tariff-taric_en), [공식 원천 파일 안내](https://circabc.europa.eu/w/browse/0e5f18c2-4b2f-42e9-aed4-dfe50ae1263b) | Excel 무료 제공 명시, 회원국 당국에는 매일 데이터 전달. 조치별 유효기간 확인 가능 | 공개 파일 실제 접근·다운로드 미검증; 일반 [EU 재사용 정책](https://commission.europa.eu/legal-notice_en)은 별도 표시가 없으면 CC BY 4.0이나 TARIC 파일별 조건 확인 필요 |
| 캐나다 | CBSA [Customs Tariff 2026](https://cbsa.gc.ca/trade-commerce/tariff-tarif/2026/menu-eng.html) | T2026-3, 2026-12-01 시행, 전체 Excel 약 3.8 MB. 이전 Access 판본도 제공 | 파일별 Open Government Licence 적용 확인 필요. [Crown Copyright 일반 규정](https://www.canada.ca/en/canadian-heritage/services/crown-copyright-request.html)은 가공·상업 배포 허가 요구 가능성을 명시하므로 무단 재사용 금지 |
| 뉴질랜드 | [Customs Tariff and Concession Data](https://www.customs.govt.nz/business/tariffs/tariff-classifications-and-rates) | tar.gz DB 파일 2종(관세율·감면), 24시간마다 갱신 | [세관 저작권 안내](https://www.customs.govt.nz/about-us/about-this-website/copyright)는 뉴질랜드법상 관세율 분류·세율의 지재권 제한 없음을 명시. 한국 내 이용·재배포 범위 및 파일 구조 확인 필요 |
| 브라질 | [MDIC Tarifas Vigentes](https://www.gov.br/mdic/pt-br/assuntos/camex/se-camex/strat/tarifas/vigentes/tarifas-vigentes) | TEC 및 예외 규정 부속서 I~XI XLSX, 2026-12-10 갱신 | 파일별 이용 조건·협정별 특혜범위·적재 가능성 미검증 |

### 5.3 참고/보류 영역

- 일본: [세관 실행관세율표](https://www.customs.go.jp/english/tariff/)는 2026-12-03 판까지 날짜별 제공. 전체 기계 판독 파일 미확인.
- 중국: [2026년 관세세칙 공식 공고](https://gss.mof.gov.cn/gzdt/zhengcefabu/202512/t20251231_3981044.htm)는 2026-01-01 시행 PDF 제공. 구조화 전체 파일은 미확인.
- 멕시코: [SNICE TIGIE 2026 개정](https://www.snice.gob.mx/cs/avi/snice/ligie.info22.mod26.html)은 일부 개정 Excel 제공. 전체 최신 관세율 파일과 재사용 조건 미확인.
- 호주: [ABF Working Tariff](https://www.abf.gov.au/importing-exporting-and-manufacturing/tariff-classification/current-tariff) 온라인 관세율표 제공. 일괄 구조화 파일 및 이용 조건 미확인.
- 인도, 싱가포르, 베트남, 말레이시아 등 나머지는 현재 정식 지원 조건을 충족하는 확보 경로가 검증되지 않았다. 기존 관세청 제공 자료는 기준일 2025-12-31 참고 자료로 보존한다([공공데이터 15051176](https://www.data.go.kr/data/15051176/fileData.do)).
- 트레이드내비는 별도 이용 허가 전 자동 수집·저장·AI Tool 연동에서 제외한다.

### 5.4 신규 판본 승인·검증 체크리스트

1. 제공 기관·공식 URL·파일 단위 라이선스·출처 표시 문구·확인 날짜 기록.
2. 브라우저에서 공식 원천 파일을 수동 다운로드하고 원본, 파일명, SHA-256, 판본, 수집일, 자료 기준일을 보존. 원천 파일은 Git에 넣지 않는다.
3. HS 세번, 세율 종류/원문, 원산지·조치 조건, 유효기간, 예외·추가 관세, 누락 범위를 기존 Oracle 물리 구조와 비교.
4. 실제 파일과 대표 품목 검증, 적재예상 행 수·저장공간·중복·이력 보존 계획 제출. 기존 구조로 의미를 유지할 수 없으면 범위 제한 또는 후속 과제로 보류.
5. 사용자 승인 후 기존 적재 체계로 반영하고 검증. 적재가 끝나고 최신 판본/근거가 확인된 영역만 정식 비교 대상으로 활성화. 유효기간 미확인 또는 업무 조건 불충족이면 실제 적용 판정 불가를 명시.

공식 공개 파일 여부와 라이선스 확인은 데이터의 완전성·법적 적용 가능성이나 실제 다운로드 성공을 보증하지 않는다. 상세 개발 정책은 [ORACLE_GUIDE.md 6절](ORACLE_GUIDE.md#6-외국-관세율-데이터-확보관리-원칙-2026-12-15-확정)을 따른다.

