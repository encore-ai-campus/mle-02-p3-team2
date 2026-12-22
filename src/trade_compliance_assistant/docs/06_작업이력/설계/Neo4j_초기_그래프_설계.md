# 무역 Oracle → Neo4j 그래프 설계 (2026-12-16)

> **현재 구현의 설계예요(2026-12-16).** "세율·원문·벡터를 싣지 않고 Oracle 을 다시 조회"하는 1절의 원칙은 2026-12-18 에 확정한 목표 아키텍처(Neo4j 독립 GraphRAG, 실행 중 Oracle 접속 없음)와 다르며 재설계 대상이에요(미구현).

상태: 적재·대조 완료 (12절). Oracle 에는 쓰지 않아요. 건수는 2026-12-16 Oracle 읽기 전용 조회로 이 문서의 SQL 을 실행한 값이에요.
2026-12-11 설계(라벨 접두어 `TCA_`, 선별 적재)를 현재 테이블·복합키·데이터 사용 정책에 맞춰 다시 쓴 것이에요.

## 1. 원칙

- Oracle 이 정본이에요. 그래프는 다시 만들 수 있어야 하며 Neo4j 에만 있는 사실을 만들지 않아요.
- 탐색에 필요한 것만 실어요. **세율, 원문 본문, 벡터는 싣지 않고** 키로 Oracle SQL 을 다시 조회해요.
- 모든 노드에 `TCA_NODE` 와 종류 라벨을 붙여요.

## 2. 노드

| Label | Oracle 원천 | 식별키 (Oracle 키 대응) | 주요 속성 (원천 컬럼) | 예상 건수 |
|---|---|---|---|---:|
| `TCA_DECISION` | TCA_CLSF_DCSN, TCA_CLSF_DCSN_EVD, TCA_DOC_LOC | `decision_id` = CLSF_DCSN_ID | entry_no(NOTICE_ENTRY_NO), item_name(ITEM_NM), decision_ref_no(DCSN_REF_NO), published_on, decision_status(DCSN_STATUS_CD), review_state, territory_key(CUSTOMS_TERRITORY_KIND_CD:ID), doc_id, loc_no, source_artifact_id | 685 |
| `TCA_DECISION_ITEM` | TCA_CLSF_DCSN_ITEM | `item_key` = CLSF_DCSN_ID:ITEM_NO | code_role(CD_ROLE_CD), item_scope, component_no, alternative_no, hs_code_raw, hs6_code, current_match | 1,586 |
| `TCA_HS_CODE` | TCA_HS_CD, TCA_HS_EDITION, TCA_HS_CD_EVD | `hs_code_key` = TERRITORY_KIND_CD:TERRITORY_ID:HS_EDITION_ID:HS_CD | hs_code, name_ko, name_en, scheme(SCHEME_CD), edition_key, source_artifact_id | 4,936 |
| `TCA_HS6` | 항목·품목 코드의 앞 6자리 | `hs6_code` | 연결용. 원천 없음 | 693 |
| `TCA_RULE` | TCA_DOC_LOC (DOC_KIND=CLASSIFICATION_RULE) | `location_key` = DOC_ID:LOC_NO | location_kind, source_locator, source_artifact_id | 602 |
| `TCA_PRIOR_REF` | TCA_CLSF_DCSN.PRIOR_REF_NO (문자열 분해) | `ref_key` = 공백·'호' 를 뺀 종전공문 번호 | - | 1,638 |

합계 **10,140 노드**.

## 3. 관계

| Type | 방향 | 원천 | 예상 건수 |
|---|---|---|---:|
| `TCA_HAS_ITEM` | DECISION → DECISION_ITEM | ITEM 의 PK 승계 | 1,586 |
| `TCA_DECIDED_AS` | DECISION_ITEM → HS_CODE | CD_ROLE_CD=DECIDED, CURRENT_MATCH_CD=EXACT | 619 |
| `TCA_PREVIOUSLY_AS` | DECISION_ITEM → HS_CODE | PREVIOUS, EXACT | 634 |
| `TCA_IN_HS6` | DECISION_ITEM → HS6 | ITEM.HS6_CD | 1,586 |
| `TCA_IN_HS6` | HS_CODE → HS6 | HS_CD 앞 6자리 | 3,678 |
| `TCA_PARENT_OF` | HS_CODE(상위) → HS_CODE(하위) | HS_CD.PARENT_HS_CD (같은 판본) | 4,788 |
| `TCA_PART_OF` | RULE(주) → RULE(부·류 주) | DOC_LOC.PARENT_LOC_NO | 493 |
| `TCA_REPLACED_BY` | DECISION → DECISION | SUCCESSOR_ENTRY_RAW 의 연번 (원천 컬럼) | 5 |
| `TCA_CITES_RULE` | DECISION → RULE | 결정 원문이 인용한 통칙·주 (**파생**: `cited_rules`) | 29 |
| `TCA_CITES_PRIOR` | DECISION → PRIOR_REF | PRIOR_REF_NO (**파생**) | 1,761 |

합계 **15,179 관계**.

- 파생 관계는 원천 텍스트에서 코드 규칙으로 만들어요. 같은 Oracle 상태면 같은 결과이고 `derived_by` 속성으로 구분해요. Oracle 에는 쓰지 않아요.
- `TCA_CITES_PRIOR` 로 이어진 두 결정은 **재변경 후보**예요. 한 공문이 여러 물품을 다루기도 해 확정이 아니에요. 둘 이상 결정이 공유하는 공문은 103건이에요. 고시 번호와 형식 불명 조각은 제외해요({'고시 번호': 679}).
- 통칙·주를 원문에서 인용한 결정은 23건뿐이라 규정 경유 탐색의 범위는 좁아요.
- `EXACT` 인데 대상 코드가 없는 항목: 0건.

## 4. 데이터 사용 정책

- 적재 대상은 원천 파일·데이터 종류별 **최신 `TCA_DATA_USAGE`** 가 `VERIFIED` 이고 `USE`(또는 조건을 구현한 `CONDITIONAL`: RULE_DOC, HS_CODE)이며 최신 `TCA_SOURCE_TERMS.GRAPH_ALLOWED = 1` 인 것이에요. 아래 SQL 의 `ALLOWED` 가 이 규칙이에요.
- 노드에 `source_artifact_id` 를 남겨요. **적재 뒤 정책이 바뀔 수 있으므로** 검색 때도 현재 허용 ID 를 `$allowed` 로 넘겨 걸러요. 정책을 읽지 못하면 검색하지 않아요.

| 대상 | 판정 | 이유 |
|---|---|---|
| 결정·항목 (CLSF_DECISION) | 적재 | USE |
| 해석 규정 (RULE_DOC) | 적재 | CONDITIONAL, 개정 기준일 고지 유지 |
| 한국 HSK·국제 HS 품목 코드 | 결정과 연결되는 부분만 | 결정 항목의 6자리와 그 상위 코드 |
| 외국 국가 세번 11개 영역 | 제외 | 결정 탐색에 쓰지 않음. 필요하면 SQL |
| 관세율 (TCA_TARIFF_*) | 제외 | 정확한 값은 SQL. 외국은 NOT_USE |
| 전략물자 (1,336 통제번호) | **제외** | 원천 이용 조건 `GRAPH_ALLOWED = 0` |
| 한국에 대한 수입규제 | 제외 | REVIEW |
| 덤핑방지관세 | 보류 | CONDITIONAL 이며 조건 확인 기능이 없음 |
| 표준품명, 원문 본문, 청크, 벡터 | 제외 | 탐색에 불필요 |

품목 코드를 전부(28,393개) 싣지 않는 이유: 상품명으로 코드를 찾는 일은 SQL·BM25 가 이미 하고, 그래프는 결정에서 이어지는 탐색이 목적이에요.

## 5. 기존 Neo4j 와의 분리와 적재 전 정리

- 공유 Aura(5.27)에는 Steam 그래프(`SG_*`)와 무역 그래프(`TCA_*`)만 둬요. 2026-12-16 에 이전 프로젝트·실습 데이터를 백업한 뒤 삭제했다 (`tools/data_pipeline/neo4j_cleanup.py`). 제약조건과 인덱스는 삭제하지 않았어요.
- 이전 버전 무역 그래프(`TC_*`)를 읽는 코드는 더 이상 동작하지 않아요.
- `TCA_NODE` 와 다른 노드를 잇는 관계를 만들지 않아요. 라벨·관계·제약 이름은 모두 `TCA_` 로 시작해요.
- 적재는 `MERGE` 라 반복 실행해도 늘지 않아요. 처음 만든 노드·관계에는 `load_batch` 를 남겨요.
- 적재분만 되돌리려면 아래 문장을 써요. 삭제이므로 실행 전에 승인을 받아요.

```cypher
MATCH (n:TCA_NODE {load_batch: $batch}) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 1000 ROWS
```

- Oracle 사용 정책이 바뀌면: 검색은 현재 허용 원천 ID(`$allowed`)로 거르고, `load_tca_graph --verify` 가 허용되지 않는 원천의 노드 수를 실패로 보고해요. 해당 노드의 삭제는 별도 승인 후에 해요. `TCA_HS6`·`TCA_PRIOR_REF` 는 원천 속성이 없으므로 허용된 결정·코드를 거친 경로로만 조회해요.

## 6. 제약조건과 인덱스

```cypher
CREATE CONSTRAINT TCA_DECISION_KEY IF NOT EXISTS FOR (n:TCA_DECISION) REQUIRE n.decision_id IS NODE KEY;
CREATE CONSTRAINT TCA_DECISION_ITEM_KEY IF NOT EXISTS FOR (n:TCA_DECISION_ITEM) REQUIRE n.item_key IS NODE KEY;
CREATE CONSTRAINT TCA_HS_CODE_KEY IF NOT EXISTS FOR (n:TCA_HS_CODE) REQUIRE n.hs_code_key IS NODE KEY;
CREATE CONSTRAINT TCA_HS6_KEY IF NOT EXISTS FOR (n:TCA_HS6) REQUIRE n.hs6_code IS NODE KEY;
CREATE CONSTRAINT TCA_RULE_KEY IF NOT EXISTS FOR (n:TCA_RULE) REQUIRE n.location_key IS NODE KEY;
CREATE CONSTRAINT TCA_PRIOR_REF_KEY IF NOT EXISTS FOR (n:TCA_PRIOR_REF) REQUIRE n.ref_key IS NODE KEY;
CREATE INDEX TCA_DECISION_ENTRY IF NOT EXISTS FOR (n:TCA_DECISION) ON (n.entry_no);
CREATE INDEX TCA_HS_CODE_CODE IF NOT EXISTS FOR (n:TCA_HS_CODE) ON (n.hs_code);
```

## 7. Oracle 추출 SQL

DBeaver 에서 그대로 실행할 수 있어요. 바인드가 없어요.

### 7.1 결정

```sql
WITH ALLOWED AS (
    SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
     AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
    WHERE U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE V
                        WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID AND V.DATA_KIND_CD = U.DATA_KIND_CD)
      AND U.LOAD_STATE_CD = 'VERIFIED' AND T.GRAPH_ALLOWED = 1
      AND (U.DATA_USAGE_CD = 'USE' OR (U.DATA_USAGE_CD = 'CONDITIONAL' AND U.DATA_KIND_CD IN ('RULE_DOC', 'HS_CODE')))
)
SELECT D.CLSF_DCSN_ID AS DECISION_ID, D.NOTICE_ENTRY_NO AS ENTRY_NO, D.ITEM_NM AS ITEM_NAME, D.DCSN_REF_NO AS DECISION_REF_NO,
       D.PRIOR_REF_NO, D.PUBLISHED_ON, D.DCSN_STATUS_CD AS DECISION_STATUS, D.REVIEW_STATE,
       D.CUSTOMS_TERRITORY_KIND_CD || ':' || D.CUSTOMS_TERRITORY_ID AS TERRITORY_KEY,
       E.DOC_ID, E.LOC_NO, L.SOURCE_LOCATOR, L.SOURCE_ARTIFACT_ID
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN ALLOWED W ON W.SOURCE_ARTIFACT_ID = L.SOURCE_ARTIFACT_ID AND W.DATA_KIND_CD = 'CLSF_DECISION'
ORDER BY D.NOTICE_ENTRY_NO
```

### 7.2 결정 항목

```sql
WITH ALLOWED AS (
    SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
     AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
    WHERE U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE V
                        WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID AND V.DATA_KIND_CD = U.DATA_KIND_CD)
      AND U.LOAD_STATE_CD = 'VERIFIED' AND T.GRAPH_ALLOWED = 1
      AND (U.DATA_USAGE_CD = 'USE' OR (U.DATA_USAGE_CD = 'CONDITIONAL' AND U.DATA_KIND_CD IN ('RULE_DOC', 'HS_CODE')))
)
SELECT I.CLSF_DCSN_ID || ':' || I.ITEM_NO AS ITEM_KEY, I.CLSF_DCSN_ID AS DECISION_ID, I.ITEM_NO, I.CD_ROLE_CD AS CODE_ROLE,
       I.ITEM_SCOPE_CD AS ITEM_SCOPE, I.COMPONENT_NO, I.ALTERNATIVE_NO, I.HS_CD_RAW AS HS_CODE_RAW, I.HS6_CD AS HS6_CODE,
       I.CURRENT_MATCH_CD AS CURRENT_MATCH,
       CASE WHEN I.HS_CD IS NOT NULL THEN I.TERRITORY_KIND_CD || ':' || I.TERRITORY_ID || ':' || I.HS_EDITION_ID || ':' || I.HS_CD END AS HS_CODE_KEY
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I
WHERE I.CLSF_DCSN_ID IN (SELECT D.CLSF_DCSN_ID FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN ALLOWED W ON W.SOURCE_ARTIFACT_ID = L.SOURCE_ARTIFACT_ID AND W.DATA_KIND_CD = 'CLSF_DECISION')
ORDER BY I.CLSF_DCSN_ID, I.ITEM_NO
```

### 7.3 품목 코드 (결정과 연결되는 부분)

```sql
WITH ALLOWED AS (
    SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
     AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
    WHERE U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE V
                        WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID AND V.DATA_KIND_CD = U.DATA_KIND_CD)
      AND U.LOAD_STATE_CD = 'VERIFIED' AND T.GRAPH_ALLOWED = 1
      AND (U.DATA_USAGE_CD = 'USE' OR (U.DATA_USAGE_CD = 'CONDITIONAL' AND U.DATA_KIND_CD IN ('RULE_DOC', 'HS_CODE')))
)
, BASE AS (
    SELECT H.TERRITORY_KIND_CD || ':' || H.TERRITORY_ID || ':' || H.HS_EDITION_ID AS EDITION_REF, H.HS_CD, H.PARENT_HS_CD,
           H.NM_KO, H.NM_EN, D.SCHEME_CD, D.EDITION_KEY, V.SOURCE_ARTIFACT_ID
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION D ON D.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD AND D.TERRITORY_ID = H.TERRITORY_ID
     AND D.HS_EDITION_ID = H.HS_EDITION_ID AND D.SCHEME_CD IN ('KOREAN_HSK', 'INTERNATIONAL_HS')
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V ON V.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD AND V.TERRITORY_ID = H.TERRITORY_ID
     AND V.HS_EDITION_ID = H.HS_EDITION_ID AND V.HS_CD = H.HS_CD
    JOIN ALLOWED W ON W.SOURCE_ARTIFACT_ID = V.SOURCE_ARTIFACT_ID AND W.DATA_KIND_CD = 'HS_CODE'
)
SELECT DISTINCT EDITION_REF || ':' || HS_CD AS HS_CODE_KEY, HS_CD AS HS_CODE, NM_KO AS NAME_KO, NM_EN AS NAME_EN,
       SCHEME_CD AS SCHEME, EDITION_KEY, SOURCE_ARTIFACT_ID,
       CASE WHEN PARENT_HS_CD IS NOT NULL THEN EDITION_REF || ':' || PARENT_HS_CD END AS PARENT_KEY,
       CASE WHEN LENGTH(HS_CD) >= 6 THEN SUBSTR(HS_CD, 1, 6) END AS HS6_CODE
FROM BASE
START WITH LENGTH(HS_CD) >= 6 AND SUBSTR(HS_CD, 1, 6) IN
      (SELECT I.HS6_CD FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I WHERE I.HS6_CD IS NOT NULL)
CONNECT BY NOCYCLE HS_CD = PRIOR PARENT_HS_CD AND EDITION_REF = PRIOR EDITION_REF
```

### 7.4 해석 규정

```sql
WITH ALLOWED AS (
    SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
     AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
    WHERE U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE V
                        WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID AND V.DATA_KIND_CD = U.DATA_KIND_CD)
      AND U.LOAD_STATE_CD = 'VERIFIED' AND T.GRAPH_ALLOWED = 1
      AND (U.DATA_USAGE_CD = 'USE' OR (U.DATA_USAGE_CD = 'CONDITIONAL' AND U.DATA_KIND_CD IN ('RULE_DOC', 'HS_CODE')))
)
SELECT L.DOC_ID || ':' || L.LOC_NO AS LOCATION_KEY, L.LOC_KIND AS LOCATION_KIND, L.SOURCE_LOCATOR,
       CASE WHEN L.PARENT_LOC_NO IS NOT NULL THEN L.DOC_ID || ':' || L.PARENT_LOC_NO END AS PARENT_KEY, L.SOURCE_ARTIFACT_ID
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D ON D.DOC_ID = L.DOC_ID AND D.DOC_KIND = 'CLASSIFICATION_RULE'
JOIN ALLOWED W ON W.SOURCE_ARTIFACT_ID = L.SOURCE_ARTIFACT_ID AND W.DATA_KIND_CD = 'RULE_DOC'
ORDER BY L.LOC_NO
```

### 7.5 후속 결정

```sql
WITH ALLOWED AS (
    SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
     AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
    WHERE U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE V
                        WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID AND V.DATA_KIND_CD = U.DATA_KIND_CD)
      AND U.LOAD_STATE_CD = 'VERIFIED' AND T.GRAPH_ALLOWED = 1
      AND (U.DATA_USAGE_CD = 'USE' OR (U.DATA_USAGE_CD = 'CONDITIONAL' AND U.DATA_KIND_CD IN ('RULE_DOC', 'HS_CODE')))
)
SELECT D.CLSF_DCSN_ID AS DECISION_ID, N.CLSF_DCSN_ID AS SUCCESSOR_ID, D.NOTICE_ENTRY_NO, N.NOTICE_ENTRY_NO AS SUCCESSOR_ENTRY_NO
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN ALLOWED W ON W.SOURCE_ARTIFACT_ID = L.SOURCE_ARTIFACT_ID AND W.DATA_KIND_CD = 'CLSF_DECISION'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN N ON INSTR(',' || REPLACE(D.SUCCESSOR_ENTRY_RAW, ' ') || ',', ',' || N.NOTICE_ENTRY_NO || ',') > 0
```

### 7.6 인용 추출용 결정 원문 (파생 입력)

```sql
WITH ALLOWED AS (
    SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID
     AND T.TERMS_NO = (SELECT MAX(X.TERMS_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X WHERE X.DATA_SOURCE_ID = A.DATA_SOURCE_ID)
    WHERE U.USAGE_NO = (SELECT MAX(V.USAGE_NO) FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE V
                        WHERE V.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID AND V.DATA_KIND_CD = U.DATA_KIND_CD)
      AND U.LOAD_STATE_CD = 'VERIFIED' AND T.GRAPH_ALLOWED = 1
      AND (U.DATA_USAGE_CD = 'USE' OR (U.DATA_USAGE_CD = 'CONDITIONAL' AND U.DATA_KIND_CD IN ('RULE_DOC', 'HS_CODE')))
)
SELECT D.CLSF_DCSN_ID AS DECISION_ID,
       DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 8000), L.START_OFFSET + 1) AS BODY
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN ALLOWED W ON W.SOURCE_ARTIFACT_ID = L.SOURCE_ARTIFACT_ID AND W.DATA_KIND_CD = 'CLSF_DECISION'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC X ON X.DOC_ID = E.DOC_ID
```

`TCA_CITES_RULE` 은 7.6 의 본문에 `cited_rules()` 를 적용해 상위 규정 단위(부·류의 주, 통칙)에 연결해요.
`TCA_CITES_PRIOR` 는 7.1 의 `PRIOR_REF_NO` 를 쉼표로 나눠 공백과 끝의 '호' 를 빼고, '고시' 가 든 조각을 제외한 `^[가-힣]+\d*[가-힣]*\d*-\d+$` 만 써요.

## 8. Neo4j 적재 Cypher

`$rows` 는 7절 결과(1,000행 단위)예요. 위에서 아래 순서로 실행해요. 아래는 핵심 문장이며, 실행 문장(`ON CREATE SET load_batch` 포함)은 `tools/data_pipeline/load_tca_graph.cypher` 가 기준이에요.

**TCA_DECISION**

```cypher
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_DECISION {decision_id: row.decision_id})
SET n += row
```

**TCA_DECISION_ITEM + TCA_HAS_ITEM**

```cypher
UNWIND $rows AS row
MATCH (d:TCA_DECISION {decision_id: row.decision_id})
MERGE (i:TCA_NODE:TCA_DECISION_ITEM {item_key: row.item_key})
SET i += row
MERGE (d)-[:TCA_HAS_ITEM]->(i)
```

**TCA_HS_CODE**

```cypher
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_HS_CODE {hs_code_key: row.hs_code_key})
SET n += row
```

**TCA_PARENT_OF**

```cypher
UNWIND $rows AS row
MATCH (p:TCA_HS_CODE {hs_code_key: row.parent_key}), (n:TCA_HS_CODE {hs_code_key: row.hs_code_key})
MERGE (p)-[:TCA_PARENT_OF]->(n)
```

**TCA_HS6 (품목코드)**

```cypher
UNWIND $rows AS row
MATCH (n:TCA_HS_CODE {hs_code_key: row.hs_code_key})
MERGE (h:TCA_NODE:TCA_HS6 {hs6_code: row.hs6_code})
MERGE (n)-[:TCA_IN_HS6]->(h)
```

**TCA_HS6 (항목)**

```cypher
UNWIND $rows AS row
MATCH (i:TCA_DECISION_ITEM {item_key: row.item_key})
MERGE (h:TCA_NODE:TCA_HS6 {hs6_code: row.hs6_code})
MERGE (i)-[:TCA_IN_HS6]->(h)
```

**TCA_DECIDED_AS**

```cypher
UNWIND $rows AS row
MATCH (i:TCA_DECISION_ITEM {item_key: row.item_key}), (n:TCA_HS_CODE {hs_code_key: row.hs_code_key})
MERGE (i)-[:TCA_DECIDED_AS]->(n)
```

**TCA_PREVIOUSLY_AS**

```cypher
UNWIND $rows AS row
MATCH (i:TCA_DECISION_ITEM {item_key: row.item_key}), (n:TCA_HS_CODE {hs_code_key: row.hs_code_key})
MERGE (i)-[:TCA_PREVIOUSLY_AS]->(n)
```

**TCA_RULE**

```cypher
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_RULE {location_key: row.location_key})
SET n += row
```

**TCA_PART_OF**

```cypher
UNWIND $rows AS row
MATCH (n:TCA_RULE {location_key: row.location_key}), (p:TCA_RULE {location_key: row.parent_key})
MERGE (n)-[:TCA_PART_OF]->(p)
```

**TCA_REPLACED_BY**

```cypher
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.decision_id}), (b:TCA_DECISION {decision_id: row.successor_id})
MERGE (a)-[:TCA_REPLACED_BY]->(b)
```

**TCA_CITES_RULE**

```cypher
UNWIND $rows AS row
MATCH (d:TCA_DECISION {decision_id: row.decision_id}), (r:TCA_RULE {location_key: row.location_key})
MERGE (d)-[c:TCA_CITES_RULE]->(r)
SET c.derived_by = 'cited_rules'
```

**TCA_CITES_PRIOR**

```cypher
UNWIND $rows AS row
MATCH (d:TCA_DECISION {decision_id: row.decision_id})
MERGE (p:TCA_NODE:TCA_PRIOR_REF {ref_key: row.ref_key})
MERGE (d)-[c:TCA_CITES_PRIOR]->(p)
SET c.derived_by = 'prior_ref_no'
```

## 9. Multi-hop 탐색 예시

`$allowed` 는 현재 정책이 허용한 원천 파일 ID 목록이에요. Neo4j Browser 에서 직접 볼 때는 `:param allowed => ['20261211_000017','20261211_000018','20261211_000001']` 처럼 지정해요.

**재변경 후보: 같은 종전공문을 다룬 뒤의 결정 (연번 473 → 660)**

```cypher
MATCH (a:TCA_DECISION {entry_no: 473})-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
WHERE b.published_on > a.published_on AND a.source_artifact_id IN $allowed AND b.source_artifact_id IN $allowed
MATCH (b)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {code_role: 'DECIDED'})
RETURN b.entry_no, b.item_name, collect(DISTINCT p.ref_key) AS shared_refs, collect(DISTINCT i.hs_code_raw) AS decided
```

**같은 6자리로 결정된 다른 물품과 그 변경 전 번호**

```cypher
MATCH (a:TCA_DECISION {entry_no: 57})-[:TCA_HAS_ITEM]->(:TCA_DECISION_ITEM {code_role: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
      <-[:TCA_IN_HS6]-(:TCA_DECISION_ITEM {code_role: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
WHERE a <> b AND b.source_artifact_id IN $allowed
MATCH (b)-[:TCA_HAS_ITEM]->(p:TCA_DECISION_ITEM {code_role: 'PREVIOUS'})
RETURN h.hs6_code, b.entry_no, b.item_name, collect(DISTINCT p.hs_code_raw) AS previous
ORDER BY b.entry_no LIMIT 20
```

**같은 통칙·주를 인용한 결정**

```cypher
MATCH (r:TCA_RULE)<-[:TCA_CITES_RULE]-(d:TCA_DECISION)
WHERE r.source_artifact_id IN $allowed AND d.source_artifact_id IN $allowed
RETURN r.source_locator, count(d) AS decisions, collect(d.entry_no)[..10] AS entries
ORDER BY decisions DESC
```

**HS 호에서 내려가 관련 결정 찾기**

```cypher
MATCH (top:TCA_HS_CODE {hs_code: '8473', scheme: 'KOREAN_HSK'})-[:TCA_PARENT_OF*1..5]->(c:TCA_HS_CODE)
      <-[:TCA_DECIDED_AS]-(:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(d:TCA_DECISION)
WHERE d.source_artifact_id IN $allowed
RETURN c.hs_code, c.name_ko, d.entry_no, d.item_name ORDER BY c.hs_code, d.entry_no
```

## 10. 직접 검증

적재 뒤 Cypher (2·3절 건수와 비교, 다른 그래프와의 연결 0, 원천 없는 노드 0):

```cypher
MATCH (n:TCA_NODE) RETURN [l IN labels(n) WHERE l <> 'TCA_NODE'][0] AS label, count(*) AS nodes ORDER BY label;
MATCH (:TCA_NODE)-[r]->(:TCA_NODE) RETURN type(r) AS type, count(*) AS relationships ORDER BY type;
MATCH (a:TCA_NODE)-[r]-(b) WHERE NOT b:TCA_NODE RETURN count(r) AS crossing_other_graphs;
MATCH (n:TCA_NODE) WHERE NOT n:TCA_HS6 AND NOT n:TCA_PRIOR_REF AND NOT n:TCA_DECISION_ITEM AND n.source_artifact_id IS NULL RETURN count(n) AS nodes_without_source;
```

Oracle 원천 대조:

```sql
-- 연번 473·660 이 공유하는 종전공문
SELECT NOTICE_ENTRY_NO, DCSN_REF_NO, PUBLISHED_ON, PRIOR_REF_NO FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN WHERE NOTICE_ENTRY_NO IN (473, 660);
-- 결정 한 건의 항목과 번호
SELECT D.NOTICE_ENTRY_NO, I.ITEM_NO, I.CD_ROLE_CD, I.HS_CD_RAW, I.HS6_CD, I.CURRENT_MATCH_CD
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I ON I.CLSF_DCSN_ID = D.CLSF_DCSN_ID
WHERE D.NOTICE_ENTRY_NO = 549 ORDER BY I.ITEM_NO;
-- 후속 결정 연번
SELECT NOTICE_ENTRY_NO, SUCCESSOR_ENTRY_RAW FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN WHERE SUCCESSOR_ENTRY_RAW IS NOT NULL ORDER BY 1;
```

## 11. 구현 위치

| 파일 (`trade_compliance_assistant/tools/data_pipeline/`) | 내용 |
|---|---|
| `load_tca_graph.py` | dry-run(기본) · `--execute --confirm-database` 적재 · `--verify` 대조, 파생 관계 규칙, 사전 점검 |
| `load_tca_graph.sql` | 7절의 Oracle 추출 SQL (바인드 변수 없음) |
| `load_tca_graph.cypher` | 8절의 제약·인덱스·적재 문장(바인드 `$rows`, `$batch`)과 대조 조회 |
| `neo4j_cleanup.py` | 정리 계획 · 백업 · 삭제 · 복구 |

네 업무 패키지는 이 스크립트를 import 하지 않고 Neo4j 만 읽어요.

## 12. 적재 결과 (2026-12-16)

| 항목 | 노드 | 관계 |
|---|---:|---:|
| 정리 전 | 145,190 | 303,371 |
| 삭제 (이전 프로젝트·실습 데이터) | 140,470 | 298,505 |
| 보존 (`SG_*`) | 4,720 | 4,866 |
| 신규 적재 (`TCA_*`, `load_batch=tca_20261216_145234`) | 10,140 | 15,179 |
| 적재 후 | 14,860 | 20,045 |

- Oracle 대조: 라벨 6종의 키와 관계 15,179건의 (종류, 시작 키, 끝 키)가 일치해요. 다른 그래프와 연결된 관계 0, 정책 위반 원천 노드 0.
- 다시 실행해도 건수가 늘지 않았어요.
- `SG_*` 는 라벨별 노드 속성 해시와 관계 종류별 해시가 삭제 전·적재 후에 같아요. 기존 제약·인덱스는 모두 남아 있고 `TCA_` 것만 추가됐어요.
- 삭제 데이터 백업: `data/trade_compliance_assistant/neo4j_backup/20261216_144741/` (Git 제외, 노드 140,470·관계 298,505). 파일 전체를 읽어 건수·값 복원·관계 양끝을 확인했어요. `neo4j_cleanup --restore` 는 **실제 DB 에 실행해 보지 않았어요.** 삭제한 데이터의 벡터·전문 인덱스 정의는 DB 에 남아 있어요.
- Aura 요금제 상한은 콘솔에서 확인하지 않았어요. 적재 후 규모는 14,860 노드·20,045 관계예요.
