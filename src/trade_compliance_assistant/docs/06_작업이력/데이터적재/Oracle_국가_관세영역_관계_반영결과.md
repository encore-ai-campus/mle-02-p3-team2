# Oracle 국가·관세 영역 관계 반영 결과

ACADEMY_USER로 TRADE_COMPLIANCE_ASSISTANT에 적용했어요. TCA_CUSTOMS_TERRITORY_COUNTRY를 TCA_REL_CUSTOMS_TERRITORY_COUNTRY로 바꾸고 기존 PK·양방향 인덱스를 이름 변경으로 보존했어요. 복합 PK는 (CUSTOMS_TERRITORY_ID, COUNTRY_CD, START_DATE)예요. 관리·기간·범위 컬럼과 기존 참조 키를 유지했어요.

## 공식 근거와 기간

적재한 것은 등록 영역 EU(20261211_000003)에 대한 현 회원국 27개의 법령 범위 28행이에요. 20160501은 회원국 가입일이나 관세동맹 최초 시작일이 아니라 검증한 UCC 제4조 적용 시작일이에요. 제288조의 5월 1일은 원 공보의 오기를 바로잡은 정오표에서 확인했어요. 이전 연혁은 적재하지 않았어요. ITA는 2019/474에 따라 20200101의 영토 변경을 별도 구간으로 분리했어요. 종료가 확인되지 않은 관계는 99991231을 썼어요. 후속 EU 법령은 적용 시점과 경과조항을 기준으로 범위 개정 여부를 계속 검토해야 해요.

- [UCC 제4조·제288조 통합본](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12)
- [UCC 정오표](https://eur-lex.europa.eu/eli/reg/2013/952/corrigendum/2013-10-29/oj/eng)
- [이탈리아 범위 변경 2019/474](https://eur-lex.europa.eu/eli/reg/2019/474/oj/eng)
- [EU 회원국 목록](https://european-union.europa.eu/principles-countries-history/facts-and-figures-european-union_en)
- [후속 EU 관세법](https://eur-lex.europa.eu/eli/reg/2026/2108/oj)

| 국가 | 영역 | 시작 | 종료 | 범위 | 공식 근거 |
|---|---|---|---|---|---|
| AUT | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| BEL | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| BGR | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| HRV | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| CYP | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 2003년 가입법 적용 범위 및 의정서 10의 적용 정지 지역 확인 필요. 영국 주권기지 적용은 별도 범위 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| CZE | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| DNK | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 페로 제도 및 그린란드 제외 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| EST | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| FIN | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| FRA | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. TFEU 제4부 적용 해외 국가·영토 제외. 모나코는 별도 협약 범위로 FR에 합산하지 않음 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| DEU | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 헬골란트 및 뷔징겐 제외 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| GRC | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| HUN | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| IRL | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| ITA | EU | 20160501 | 20191231 | UCC 제4조·제288조 적용 기준. 리비뇨·캄피오네 디탈리아 및 법령이 정한 루가노호 이탈리아 수역 제외 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| LVA | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| LTU | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| LUX | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| MLT | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| NLD | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 네덜란드 왕국의 유럽 영토에 한함 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| POL | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| PRT | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| ROU | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| SVK | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| SVN | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| ESP | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 세우타 및 멜리야 제외 | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| SWE | EU | 20160501 | 99991231 | UCC 제4조·제288조 적용 기준. 제4조의 해당 회원국 영토 범위. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2013/952/2022-12-12) |
| ITA | EU | 20200101 | 99991231 | 캄피오네 디탈리아 및 지정 루가노호 수역 포함. 리비뇨 제외. | [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2019/474/oj/eng) |


## 보류 목록

| 관계 | 보류 사유 |
|---|---|
| KOR→KOR | [국가법령정보센터 관세법](https://www.law.go.kr/LSW/lsInfoP.do?ancYnChk=0&lsId=001556)의 수입 범위는 확인했으나 이 매핑의 공식 시작 경계는 확정하지 못함 |
| USA→USA | [19 CFR 101.1](https://www.govinfo.gov/content/pkg/CFR-2025-title19-vol1/pdf/CFR-2025-title19-vol1-part101.pdf)의 주·DC·푸에르토리코 범위를 확인. 규정 공표일을 시작일로 대입하지 않음 |
| JPN→JPN | [일본 세관 관세 안내](https://www.customs.go.jp/english/summary/tariff.htm)의 관세 체계는 확인. 영역 대응의 시작일은 미확정 |
| VNM→VNM | [WTO 공개 베트남 법령 자료](https://www.wto.org/english/thewto_e/acc_e/vnm_e/wtaccvnm43_leg_19.pdf)의 범위 정의는 참고 가능. 당시·현행 법령의 유효 관계 시작일 대조 보류 |
| CHN→CHN, IND→IND, TWN→TWN, MEX→MEX, SGP→SGP, AUS→AUS, MYS→MYS | 현재 코드 대응은 있으나 영토 예외와 이 관계의 공식 시작일을 함께 확정한 근거 미확보 |
| EU의 이전 시기, GBR 및 별도 영토 | 이전 법령과 탈퇴·경과조치·특수영토를 동일한 국가 단위로 대표할 수 있는지 검증 보류 |

## 실측 검증

- 업무 테이블 29개, 업무 컬럼 430개. 국가 229, 관세 영역 12, 판본 13, 품목코드 168,104, 관세율 674,545개 전후 동일. HS2022의 GLOBAL 범위는 유지했어요.
- 적재 SQL 첫 실행 28행, 재실행 0행. 포함 기간 겹침 및 PK 중복 0건. 기존 논리 관계 50개 감사에서 고아 0건. 관계 행은 공식 근거·기간·범위 입력과 전수 일치했어요.
- 업무 인덱스 74개 VALID. PK 29개, UNIQUE 15개, NOT NULL 290개, 물리 FK·업무 CHECK 0개. 기존 의미 벡터 SHA-256은 이관 기록과 동일해요.
- 2026-12-13 기준 EU 27개국, 독일 경유 EU 코드 후보 16,481개, 2025-12-13 기준 영역 관세율 후보 31,802개. 영역 후보 조회는 개별 관세율 적용 판정과 구분해요. 영토 예외, HS 판본·품목, 원산지 및 세율 적용기간을 별도 필터링해요.

## 무료 공개 자료 및 등록형 데이터

| 사이트 | 자료와 이용 방법 | 한도·저장 및 RAG 활용 |
|---|---|---|
| [WTO API Developer Portal](https://apiportal.wto.org/) | 무료 Sign up 후 로그인. Products에서 Timeseries를 구독하고 프로필 구독 키로 JSON/CSV 조회. 이메일 확인이 표시되면 계정 소유자가 완료 | Timeseries data/data_count 공개 안내는 초당 1회. 추가 일일 한도는 미확인으로 구독 화면에서 확인. 관세 지표 검증에는 유용. 가입 자체는 상업적 이용이나 재배포 허가를 부여하지 않으며 데이터별 조건 확인 필요 |
| [WTO Tariff and Trade Data](https://data.wto.org/) | 공개 관세·무역 데이터 및 제공되는 다운로드. Timeseries API와 별도 상품 | 비상업 다운로드 가능. TTD 약관 12–19항에 따라 출처 및 이용일 명시, 재배포는 사전 승인, 상업 이용과 상업 배포 모델용 체계적 추출은 별도 조건 적용. 원본 질의 복원이나 대량 제공이 가능한 RAG·GraphRAG는 재배포 범위를 먼저 확인 |
| [EU 집행위 TARIC](https://taxation-customs.ec.europa.eu/online-services/online-services-and-databases-customs/eu-customs-tariff-taric_en) | 공개 조회 및 무료 Excel 원천 데이터. EU 품목·조치 교차 확인에 활용 | Excel 자체에 API 호출 한도 없음. 별도 API·재사용 조건은 해당 배포물에서 확인. Access2Markets의 제3자 관세 데이터는 별도 저장·재배포 제한이 있어 대량 적재 대상으로 사용하지 않음 |

[WTO API 상품·호출 제한](https://apiportal.wto.org/products?api=tfad) · [WTO 일반 저작권 정책](https://www.wto.org/english/info_e/copyrights_permissions_e.htm) · [TTD 이용약관](https://ttd.wto.org/download-static/terms-of-use) · [Access2Markets 출처와 저작권](https://webgate.acceptance.ec.europa.eu/portal9/en/content/sources-and-copyright)

이번 관계 적재에는 공개 법령만으로 충분해 계정 인증·API 호출·유료 구독을 사용하지 않았어요. 후속 통계 수집 시 등록형 API는 사용자 계정으로 진행하며, 원천별 허용 범위가 확인된 데이터만 내부 검색에 사용해요. WTO 통계는 관계의 법적 시작일을 대신할 수 없어요.

SQL 95는 이름 전환, 96은 재실행 가능한 적재, 97은 읽기 전용 조회예요. 현행 90은 빈 스키마 구조를 생성해요.
