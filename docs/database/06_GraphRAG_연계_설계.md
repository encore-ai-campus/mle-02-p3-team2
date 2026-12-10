# 06. GraphRAG 연계 설계

> **2026-12-10 갱신:** 구현한 그래프는 [무역 업무 가이드 5절](../guides/trade/TRADE_GUIDE.md#5-데이터)을 따른다. 라벨에 `TC_` 접두어를 붙이고, 관세율은 노드로 만들지 않고 PostgreSQL 에서 읽는다. 적재 도구는 `data_pipeline/load_graph.py` 이며 2026-12-10 에 적재했다. 아래는 설계 시점의 검토 기록이다.

그래프 DB 는 이번에 구축하지 않는다. PoC(NetworkX, 노드 3,080 / 관계 7,869)의 모델을 RDB 기준으로 다시 대응시켰다.

## 1. 노드

| 노드 | RDB 테이블 | 노드 식별자 (속성) | 비고 |
|---|---|---|---|
| `HSCode` | hs_code | (`hs_version`,`hs_code`) | 버전이 다르면 다른 노드 |
| `FTAAgreement` | fta_agreement | `fta_agreement_code` | |
| `Country` | country | `country_code` | |
| `OriginRule` | origin_rule | (`fta_agreement_code`,`psr_hs_code`,`rule_division_no`) | 업무 ID 는 재적재 시 바뀔 수 있어 자연 키 권장 |
| `TariffRate` | tariff_rate | (수입국, 파일, 행, 컬럼) | 같은 이유. 파일 판이 바뀌면 키도 바뀜 |
| `ClassificationCase` | classification_case | `source_case_no` | |
| `LegalReference` | legal_reference | `legal_reference_code` | |

`data_source` 는 노드로 만들지 않고 관계·노드의 속성으로 둔다 (허브 노드 방지, PoC 와 같음). `origin_rule_tag` 는 `OriginRule.tags` 배열 속성, `hs_code_correlation` 은 과거 버전 코드 노드를 만들 필요가 생기기 전에는 RDB 에만 둔다.

## 2. 관계

| 그래프 관계 | RDB 근거 (논리 참조) | 관계 속성 | 건수(전체 데이터) | 구현 |
|---|---|---|---:|---|
| `(HSCode)-[:PARENT_OF]->(HSCode)` | hs_code.(hs_version, parent_hs_code) | | 20,334 | 가능 |
| `(HSCode)-[:HAS_ORIGIN_RULE]->(OriginRule)` | origin_rule.(linked_hs_version, linked_hs_code) | 연결 상태, HS 버전 | 145 | 가능 (43건 제외) |
| `(OriginRule)-[:BELONGS_TO]->(FTAAgreement)` | origin_rule.fta_agreement_code | | 188 | 가능 |
| `(HSCode)-[:HAS_TARIFF_RATE]->(TariffRate)` | tariff_rate.(hs_version, hs_code) | 세번 | 2,511 | 가능 (HS6 28개) |
| `(TariffRate)-[:APPLIES_TO_IMPORTER]->(Country)` | tariff_rate.importer_country_code | 기준 연월 | 2,511 | 가능 (6개국) |
| `(TariffRate)-[:UNDER_AGREEMENT]->(FTAAgreement)` | tariff_rate.fta_agreement_code | | 1,393 | 가능 |
| `(FTAAgreement)-[:HAS_PARTY]->(Country)` | fta_agreement_country | | 16 | 제한적 (대상국만, 원천 파일 없음) |
| `(HSCode)-[:HAS_CLASSIFICATION_CASE]->(ClassificationCase)` | classification_case.(hs_version, subheading_hs_code) | 결정 10단위 | 146 | 가능 |
| `(ClassificationCase)-[:REFERENCES]->(LegalReference)` | classification_case_reference | 발췌, 추출 방식 | 844 | 가능 (검수 전) |
| `(LegalReference)-[:ABOUT]->(HSCode)` | legal_reference.(related_hs_version, related_hs_code) | | 근거 89종 중 호·해설서·류 주 | 가능 (**신규**, PoC 에 없음) |

## 3. 탐색 시나리오

| Hop | 질문 | 경로 | SQL (04_validate) | 데이터 |
|---|---|---|---|---|
| 1 | 850790 으로 분류된 사례는? | HS → 사례 | 7 | 확보 |
| 2 | 330499 협정별 원산지기준은? | HS → 기준 → 협정 | 8 | 확보 (버전 확인분) |
| 2 | 850790 사례의 판단 근거는? | HS → 사례 → 근거 | 9 | 확보 |
| 2 | 330499 의 수입국별 세율은? | HS → 세율 → 국가 | 10 | 확보 (대상 28개) |
| 2 | 제16부 주2 를 근거로 든 품목은? | 근거 ← 사례 ← HS | 11 | 확보 |
| 2 | 이 사례가 함께 검토한 다른 호는? | 사례 → 근거(HEADING) → HS | - | 확보 (자기 호가 아닌 호 인용 205건) |

이전 구조의 샘플 데이터로 1~2 Hop 이 조회됐다 (850790·851771·851779 가 제16부 주2 를 공유).

```cypher
// 2-hop 예 (참고, 미실행)
MATCH (h:HSCode {hs_version:'HS2022', hs_code:'330499'})-[:HAS_ORIGIN_RULE]->(r:OriginRule)-[:BELONGS_TO]->(a:FTAAgreement)
RETURN a.fta_agreement_code, r.rule_text_ko
```

## 4. 추가 데이터가 필요한 관계

| 관계 | 필요한 데이터 |
|---|---|
| 근거 → 법령 조문 | 법령 데이터와 연결 근거 (현재 0건) |
| 류·부 → 주 원문 | 관세율표 부·류 주 원문, 부 체계 |
| 현행 HS ↔ 미연결 원산지기준 43건 | 전문가 판정 또는 구버전 코드 조회 |
| 원산지 누적, 협정 전체 당사국 | 협정문 |
| 제품 → HS, 원재료 → 원산지 판정 | 업무 입력 데이터 |
| 한국 수입 시 세율 | 한국 협정세율 자료 |

## 5. 판단

- 시나리오 A·B·C 는 SQL JOIN 결과와 그래프 결과가 같다(PoC 확인). **1~2 Hop 만으로는 RDB 로 충분하다.**
- 그래프의 이점이 기대되는 것은 근거 역추적, 공통 근거 품목 찾기, 여러 관계를 한 질문에 결합하는 경우다. 이는 예상이며 PoC 에서 필터 Vector 와의 차이는 18문항 중 1문항이었다.
- 물리 FK 가 없으므로 그래프 생성 전에 `04_validate.sql` 4절 고아 검사를 통과해야 한다.
- 연계 방식(제안): RDB 가 정본, 그래프는 RDB 에서 재생성하는 파생 저장소. 노드 키는 위 표의 자연 키를 쓴다.
