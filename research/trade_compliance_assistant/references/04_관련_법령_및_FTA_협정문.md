# 04. 관련 법령 및 FTA 협정문

[목차](00_자료_검토_목차.md) · 링크는 2026-12-08 접속(HTTP 200)을 확인했다. **조항 본문·페이지 번호는 이번에 검토하지 않았다(미확인).** 법령과 데이터 사이의 관계를 추정해 연결하지 않았다.

## 법령·고시

| 자료 | 링크 | 활용 목적 |
|---|---|---|
| 관세법 (별표 관세율표) | [law.go.kr](https://www.law.go.kr/법령/관세법) | HS 분류 근거. HS 데이터 페이지가 보유근거로 제84조를 표기 |
| FTA 관세특례법 | [law.go.kr](https://www.law.go.kr/법령/자유무역협정의이행을위한관세법의특례에관한법률) | 협정관세 적용 절차 |
| 품목분류 적용기준에 관한 고시 | [law.go.kr](https://www.law.go.kr/행정규칙/품목분류적용기준에관한고시) | 분류 적용 기준 |
| 품목분류 사전심사 안내 | [CLIP](https://unipass.customs.go.kr/clip/ctensrch/openULS0404009Q.do) | 제도 설명 (검색 결과로 확인) |
| 통칙·부/류 주·HS 해설서 | 사례 결정사유에 인용된 것만 사용. 해설서 전문은 수집하지 않음(WCO 저작물) | `LegalReference` 노드 |

## FTA 협정문 (관세청 FTA 포털, PDF)

| 협정 | 발효 | PSR HS 버전 | 원문 |
|---|---|---|---|
| 한-미 | 2012-03-15 (개정 2019-01-01) | 2012 | [협정문](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=2412) |
| 한-EU | 2011-07-01 잠정, 2015-12-13 전체 | 2007 | [협정문](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=2428) |
| 한-중 | 2015-12-20 | 2012 | [협정문](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=2424) |
| 한-베트남 | 2015-12-20 | 2017 | [협정문](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=2416) |
| 한-아세안 | 2007-06 (상품) | 2022 | [협정문](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=2434) |
| 한-인도 CEPA | 2010-01 | 2007 | [협정문](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=2420) |
| RCEP | 2022-02-01 | 2022 | [페이지](https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3314&cntntsId=6000) (PDF 링크는 확인되지 않음) |

- PSR 부속서와 관세 양허표는 위 협정문 페이지에서 찾아야 한다. **PDF 를 내려받아 포털 값과 대조하지는 않았다.**
- HS 연계표: [UNSD](https://unstats.un.org/unsd/classifications/Econ), [WCO 2017–2022](https://www.wcoomd.org/en/topics/nomenclature/instrument-and-tools/hs-nomenclature-2022-edition/correlation-tables-hs-2017-2022.aspx)

## 기준 용어 (데이터의 `rule_tags_derived`)

CC = 2단위(류) 변경, CTH = 4단위(호) 변경, CTSH = 6단위(소호) 변경, RVC = 부가가치 기준, WO = 완전생산. 태그는 PSR 문장에 키워드 규칙을 적용해 파생한 값이며 공식 분류가 아니다. 정확한 조건은 `rule_text_ko` 원문을 본다.
