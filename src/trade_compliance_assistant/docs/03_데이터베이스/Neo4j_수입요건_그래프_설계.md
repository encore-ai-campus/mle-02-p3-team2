# Neo4j 수입 요건(세관장 확인 대상) 그래프 설계

> **상태: 2026-12-23 에 Neo4j 에 적재했고, 그래프 두 패키지의 조회도 이 구조로 고쳤어요.** 결과는 6절에 있어요.

Oracle 의 `TCA_CSTM_CFRM` 네 테이블을 기존 M3 그래프의 HS 번호 노드에 붙여요. M3 그래프의 구조는 [Neo4j GraphRAG 설계](../02_아키텍처/Neo4j_GraphRAG_설계.md)에 있어요.

## 1. 적재 전에 확인한 것 (2026-12-23, 읽기만)

| 항목 | 값 |
| --- | --- |
| 전체 노드 / 관계 | 92,570 / 267,196 (이 중 `TCA_` 노드 86,064) |
| 수입 요건 라벨·관계 | 없음 |
| 붙일 HS 노드 | `TCA_HS_CODE` 중 `scheme_cd='KOREAN_HSK'`, `edition_key='HSK2026'`, `level=10` 인 11,327개 |
| HS 노드 키 | `hs_code_key` = `영역 종류:영역 ID:판본 ID:HS 번호` (NODE KEY 제약) |
| HS 6자리 연결 | `(TCA_HS_CODE)-[:TCA_IN_HS6]->(TCA_HS6 {hs6_code})` |
| 조회 완료 번호 중 HS 노드가 없는 번호 | **0개** (11,326개 모두 있음) |

- HS 노드에는 `hs_code` 일반 인덱스가 있어요. 같은 10자리 번호가 다른 나라 관세율표 노드에도 있어서, 번호만으로 찾지 않고 `hs_code_key` 로 찾아요.
- 수입 요건 출처의 이용 조건은 그래프 사용을 허용해요(`TCA_SOURCE_TERMS.GRAPH_ALLOWED = 1`, 이용허락범위 제한 없음).

## 2. 노드·관계·속성

```mermaid
flowchart LR
    H6["TCA_HS6"]
    HS["TCA_HS_CODE (한국 10자리)<br/>cfrm_import_* = 조회 기록"]
    C["TCA_CSTM_CFRM<br/>법령 · 승인 기관 · 확인 서류"]
    HS -->|"TCA_IN_HS6 (기존)"| H6
    HS -->|"TCA_REQUIRES_CONFIRM<br/>수출입 · 적용 시작일 · 근거"| C
```

### 2.1 새 노드 `TCA_CSTM_CFRM` (135개)

보조 라벨 `TCA_NODE`, 제약 `TCA_CSTM_CFRM_KEY`(NODE KEY, `cstm_cfrm_id`).

| 속성 | Oracle | 내용 |
| --- | --- | --- |
| `cstm_cfrm_id` | `TCA_CSTM_CFRM.CSTM_CFRM_ID` | 키 |
| `imex_cd` | `IMEX_CD` | 수출입 구분 (지금은 모두 `2` 수입) |
| `cfrm_law_cd`, `cfrm_law_nm` | `CFRM_LAW_CD`, 공통코드 `CFRM_LAW` 이름 | 확인 법령 |
| `aprv_agnc_cd`, `aprv_agnc_nm` | `APRV_AGNC_CD`, 공통코드 `CFRM_AGNC` 이름 | 요건 승인 기관 |
| `cfrm_doc_nm` | `CFRM_DOC_NM` | 확인 서류 |
| `data_source_id` | `DATA_SOURCE_ID` | 출처 |
| `model_version`, `load_batch` | 없음 | 기존 그래프와 같은 적재 표지 |

### 2.2 새 관계 `(:TCA_HS_CODE)-[:TCA_REQUIRES_CONFIRM]->(:TCA_CSTM_CFRM)` (12,554개)

MERGE 키는 **양끝 + `valid_start_date`** 예요. 같은 번호·같은 기준이 시작일만 다르게 두 줄인 경우가 19건 있어요.

| 속성 | Oracle | 내용 |
| --- | --- | --- |
| `valid_start_date` | `..._LINK.VALID_START_DATE` | 적용 시작일 (키) |
| `valid_end_date` | `..._LINK.VALID_END_DATE` | 적용 종료일 |
| `imex_cd` | 기준의 `IMEX_CD` | 수출입 구분 |
| `collected_at` | `..._LINK.COLLECTED_AT` | 받은 시각 |
| `source_artifact_id`, `sheet_no`, `row_no` | `..._EVD` | **근거**: 원천 파일 행(`TCA_SOURCE_ARTIFACT`)과 `items.jsonl` 줄 번호 |

- 근거는 별도 노드 없이 관계 속성에 둬요. 지금 연결 하나에 근거가 정확히 한 줄이에요(12,554 = 12,554, 두 줄 이상 0건). 나중에 두 줄 이상이 생기면 적재 도구가 멈추고 알려요.
- 응답 원문 8항목(`*_RAW`)은 그래프에 복사하지 않아요. `source_artifact_id` + `row_no` 로 Oracle 근거 행과 원천 파일 줄을 찾아요.

### 2.3 HS 노드의 조회 기록 속성 (11,326개)

요건이 0건인 번호도 "조회했다"가 남아야 해서, `TCA_CSTM_CFRM_CHK` 는 HS 노드 속성으로 둬요. 수출을 나중에 받으면 `cfrm_export_*` 를 더해요.

| 속성 | Oracle (`..._CHK`, `IMEX_CD='2'`) |
| --- | --- |
| `cfrm_import_result_cd` | `RESULT_CD` |
| `cfrm_import_row_cnt` | `CFRM_ROW_CNT` |
| `cfrm_import_checked_at` | `CHECKED_AT` |

| 상태 | 그래프에서 | 번호 수 |
| --- | --- | --- |
| 요건 있음 | `cfrm_import_result_cd='OK'` 이고 `cfrm_import_row_cnt > 0` | 4,774 |
| 요건 없음 (조회함) | `cfrm_import_result_cd='OK'` 이고 `cfrm_import_row_cnt = 0` | 6,552 |
| 조회 안 함 | 속성이 없음 | 1 (`2424000000`) |

## 3. 적재 방법

- 파일: `tools/data_pipeline/load_customs_confirm_graph.py` 와 같은 이름의 `.cypher`·`.sql`.
- 기존 도구와 같은 방식이에요: Oracle 읽기 전용, `common/neo4j_connection.create_neo4j_driver`, `Neo4jDbSession`, `UNWIND` + `MERGE` 1,000행 묶음.
- 기본은 미리보기(건수만 출력)예요. 쓰기는 `--execute --confirm-database <이름>` 이 있어야 해요. 삭제 문장은 없어요.
- HS 노드는 `MATCH` 만 해요. 없는 번호는 만들지 않고 목록으로 알려요.
- 적재 전후에 `TCA_` 가 아닌 그래프의 지문(`steam_snapshot`)이 같은지 확인해요.

## 4. 같이 바꾼 것

### 4.1 기존 대조 도구

`build_tca_graph` 의 `live_totals` 는 `TCA_` 노드·관계를 전부 세서, `TCA_CSTM_CFRM` 라벨과 `TCA_REQUIRES_CONFIRM` 관계를 빼고 세게 고쳤어요. HS 노드에 더한 속성은 속성 대조(X2)에 영향이 없어요(원본 컬럼만 비교).

### 4.2 화면 조회

| 패키지 | 수입 요건을 읽는 곳 |
| --- | --- |
| `simple`, `simple_project` | Oracle (`TCA_CSTM_CFRM_CHK`·`_LINK`·`TCA_CSTM_CFRM`) |
| `simple_graph`, `simple_project_graph` | Neo4j (`select_customs_confirm`) |

그래프 두 패키지의 `select_customs_confirm` 을 이 구조에 맞게 고쳤어요. 기준일 판본·연결 필터, 10자리 전체 수(`total`), 같은 법령·기관의 최신 시작일, 정렬을 Oracle 조회와 같게 해요. 그래서 `TradeRepository.customs_confirm` 은 기준일(`as_of_date`)을 바인드하고 `total` 을 돌려줘요. LangGraph 노드·간선·종료 조건은 바꾸지 않았어요.

### 4.3 검토했던 다른 모양

Oracle 표를 그대로 노드로 옮기면(`_CHK` 11,326개·`_LINK` 12,554개 노드) 화면 Cypher 를 안 고쳐도 되지만, 노드가 약 2만 4천 개 늘고 HS 번호 노드와 이어지지 않아 그래프 탐색에 쓰기 어려워서 고르지 않았어요.

## 5. 검증 기준

| 항목 | 기대값 |
| --- | --- |
| `TCA_CSTM_CFRM` 노드 | 135 |
| `TCA_REQUIRES_CONFIRM` 관계 | 12,554 |
| 조회 완료 HS 노드 | 11,326 |
| 그중 요건 있음 | 4,774 |
| 다시 실행했을 때 새 노드·관계 | 0 |

## 6. 적재·검증 결과 (2026-12-23)

| 항목 | Oracle | Neo4j | 값이 다른 키 |
| --- | --- | --- | --- |
| 세관장확인 요건(수입요건) - 법령·승인기관별 (`TCA_CSTM_CFRM`) | 135 | 135 | 0 |
| 연결 (`TCA_REQUIRES_CONFIRM`) | 12,554 | 12,554 | 0 |
| 조회 완료 HS 번호 | 11,326 | 11,326 | 0 |
| 요건 있는 번호 | 4,774 | 4,774 | — |

- 첫 적재에서 노드 135개, 관계 12,554개가 생겼고, 다시 실행했을 때 새로 생긴 것은 0개예요. HS 노드가 없는 번호는 0개예요.
- `TCA_` 가 아닌 그래프의 지문은 적재 전후가 같아요. 기존 대조 도구의 DB 점검 5개도 통과해요.
- 화면 문구는 HS 6자리 5,613개 전체에서 `simple`(Oracle)과 두 그래프 패키지가 같았어요(문구·요건 줄·순서 차이 0). 조회·문구 함수를 직접 실행한 것이고 브라우저 화면은 열지 않았어요.

## 7. 해결한 문제: `build_tca_graph` 사전 점검 (2026-12-23)

`build_tca_graph --execute` 는 비 `TCA_` 그래프 전체 건수를 고정값(노드 4,720, 관계 4,866)과 비교했어요. 공유 Neo4j 에 다른 그래프(`Policy*`)가 늘어 6,506 / 8,281 이 되면서 사전 점검에서 멈췄어요.

고정값의 뜻은 Steam `SG_*` 그래프의 건수라서, 지금은 실행할 때 Oracle 원천 4개 테이블에서 같은 기준으로 센 값(`build_tca_graph.sql` 의 `steam_counts`)과 Neo4j 의 `SG_*` 건수를 비교해요. `Policy*` 처럼 이 원천이 없는 그래프는 건수를 비교하지 않고, 적재 전후 지문 비교로 바뀌지 않았는지 확인해요.

| 항목 | Oracle | Neo4j `SG_*` |
| --- | --- | --- |
| 노드 (게임 203 + 리뷰 4,060 + 개념 54 + 매핑 403) | 4,720 | 4,720 |
| 관계 (리뷰 4,060 + 매핑→게임 403 + 매핑→개념 403) | 4,866 | 4,866 |

미리보기(`--execute` 없이)에서 사전 점검 조건이 모두 통과했어요. `--execute` 는 실행하지 않았어요. 지금 실행하면 수입 요건 자료의 원천 노드 1개, 파일 노드 1개, 관계 1개가 새로 생겨요.
