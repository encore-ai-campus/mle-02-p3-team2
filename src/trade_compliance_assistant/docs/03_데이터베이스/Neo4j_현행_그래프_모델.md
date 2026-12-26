# Neo4j 현행 그래프 모델 (전체)

2026-12-26 에 실제 DB 를 읽기 전용으로 조회해 만들었어요. 개발자용 상세 문서예요. 발표에는 [현행 DB 구조](현행_DB_구조.md)의 요약 관계도를 써요. 조회 문장과 검색 방식은 [GraphRAG 설계](../02_아키텍처/Neo4j_GraphRAG_설계.md)에 있어요.

- 무역 프로젝트(`TCA_`): 노드 90,281개, 관계 275,537개. 노드 라벨 21개(공통 라벨 `TCA_NODE` 포함), 관계 종류 27개.
- 같은 DB 에는 다른 프로젝트의 노드·관계도 있어요. 다른 문서의 96,787 / 283,818 은 DB 전체 수예요.

## 1. 전체 관계도

```mermaid
flowchart LR
    TCA_CHUNK -->|"CHUNK_ENDS_AT"| TCA_LOC
    TCA_CHUNK -->|"CHUNK_ENDS_AT"| TCA_RULE
    TCA_CHUNK -->|"CHUNK_STARTS_AT"| TCA_LOC
    TCA_CHUNK -->|"CHUNK_STARTS_AT"| TCA_RULE
    TCA_DECISION -->|"CITES_PRIOR"| TCA_PRIOR_REF
    TCA_DECISION -->|"CITES_RULE"| TCA_RULE
    TCA_ARTIFACT -->|"CONTAINED_IN"| TCA_ARTIFACT
    TCA_DECISION_ITEM -->|"DECIDED_AS"| TCA_HS_CODE
    TCA_DECISION -->|"DECIDED_IN"| TCA_TERRITORY
    TCA_HS_EDITION -->|"EDITION_OF"| TCA_TERRITORY
    TCA_DECISION -->|"EVIDENCED_BY"| TCA_LOC
    TCA_HS_CODE -->|"FROM_ARTIFACT"| TCA_ARTIFACT
    TCA_RULE -->|"FROM_ARTIFACT"| TCA_ARTIFACT
    TCA_TARIFF_SET -->|"FROM_ARTIFACT"| TCA_ARTIFACT
    TCA_LOC -->|"FROM_ARTIFACT"| TCA_ARTIFACT
    TCA_DOC -->|"FROM_ARTIFACT"| TCA_ARTIFACT
    TCA_ARTIFACT -->|"FROM_SOURCE"| TCA_SOURCE
    TCA_DECISION -->|"FROM_SOURCE"| TCA_SOURCE
    TCA_DOC -->|"FROM_SOURCE"| TCA_SOURCE
    TCA_TERRITORY -->|"HAS_COUNTRY"| TCA_COUNTRY
    TCA_DECISION -->|"HAS_ITEM"| TCA_DECISION_ITEM
    TCA_HS_CODE -->|"HAS_STANDARD_ITEM"| TCA_STANDARD_ITEM
    TCA_ARTIFACT -->|"HAS_USAGE"| TCA_USAGE
    TCA_TARIFF_SET -->|"IMPORT_INTO"| TCA_TERRITORY
    TCA_HS_CODE -->|"IN_EDITION"| TCA_HS_EDITION
    TCA_HS_CODE -->|"IN_HS6"| TCA_HS6
    TCA_TARIFF_CODE -->|"IN_HS6"| TCA_HS6
    TCA_DECISION_ITEM -->|"IN_HS6"| TCA_HS6
    TCA_TARIFF_CODE -->|"IN_TARIFF_SET"| TCA_TARIFF_SET
    TCA_RULE -->|"OF_DOC"| TCA_DOC
    TCA_CHUNK -->|"OF_DOC"| TCA_DOC
    TCA_LOC -->|"OF_DOC"| TCA_DOC
    TCA_PAGE -->|"OF_DOC"| TCA_DOC
    TCA_CHUNK -->|"ON_PAGE"| TCA_PAGE
    TCA_LOC -->|"ON_PAGE"| TCA_PAGE
    TCA_HS_CODE -->|"PARENT_OF"| TCA_HS_CODE
    TCA_RULE -->|"PART_OF"| TCA_RULE
    TCA_LOC -->|"PART_OF"| TCA_LOC
    TCA_DECISION_ITEM -->|"PREVIOUSLY_AS"| TCA_HS_CODE
    TCA_TARIFF_CODE -->|"RATE_FOR"| TCA_HS_CODE
    TCA_DECISION -->|"REPLACED_BY"| TCA_DECISION
    TCA_HS_CODE -->|"REQUIRES_CONFIRM"| TCA_CSTM_CFRM
```

## 2. 노드

모든 노드는 공통 라벨 `TCA_NODE` 를 가져요. `TCA_RULE` 노드는 `TCA_LOC` 라벨도 가져요. 속성 중 `load_batch`·`model_version`·코드명(`*_name`)은 생략했어요.

| 라벨 | 노드 수 | 키 제약 | Oracle 원천 (`TCA_` 생략) | 주요 속성 |
|---|---:|---|---|---|
| `TCA_HS_CODE` | 60,720 | hs_code_key | HS_CD + HS_CD_EVD (수입 요건 조회 결과 속성은 CSTM_CFRM_CHK) | cfrm_import_checked_at, cfrm_import_result_cd, cfrm_import_row_cnt, derivation_version, edition_key, edition_ref, evd_kind, hs_code, hs_code_key, level, nm_en, nm_ko 외 5개 |
| `TCA_HS6` | 5,689 | hs6_code | HS6_CD 에서 파생 | hs6_code |
| `TCA_HS_EDITION` | 4 | edition_ref | HS_EDITION | edition_key, edition_label, edition_ref, hs_edition_id, scheme_cd, territory_id, territory_kind_cd, valid_end_date, valid_start_date |
| `TCA_TARIFF_CODE` | 11,326 | tariff_code_key | TARIFF_ENTRY + TARIFF_COMPONENT (세율을 JSON 으로 묶음) | component_count, entry_count, entry_ids, hs6_cds, hs_cd, hs_code_keys, rate_kind_cds, rates_json, tariff_code_key, tariff_set_key |
| `TCA_TARIFF_SET` | 1 | tariff_set_key | 세율의 공통 값 (파생) | code_names_json, component_columns, component_constants_json, component_count, data_usage_cd, entry_columns, entry_constants_json, entry_count, source_artifact_id, tariff_set_key, territory_cd, territory_id 외 1개 |
| `TCA_DECISION` | 685 | decision_id | CLSF_DCSN | agency_nm, apply_rule_text, clsf_dcsn_id, data_source_id, dcsn_key, dcsn_kind_cd, dcsn_reason, dcsn_ref_no, dcsn_status_cd, decision_id, goods_desc, goods_form_cd 외 12개 |
| `TCA_DECISION_ITEM` | 1,595 | item_key | CLSF_DCSN_ITEM | alternative_no, cd_role_cd, clsf_dcsn_id, component_no, condition_text, current_match_cd, decision_id, hs6_cd, hs_cd, hs_cd_raw, hs_code_key, hs_edition_id 외 5개 |
| `TCA_PRIOR_REF` | 1,950 | ref_key | CLSF_DCSN 의 종전 공문 표기에서 파생 | issued_on, issuer_dept, ref_key, ref_label, ref_no |
| `TCA_RULE` | 602 | location_key | DOC_LOC 중 분류 규정 (TCA_LOC 라벨도 가짐) | body, doc_id, end_offset, loc_body_hash, loc_kind, loc_no, location_key, parent_loc_no, source_artifact_id, source_locator, start_offset, valid_end_date |
| `TCA_LOC` | 2,475 | location_key | DOC_LOC | body, doc_id, end_offset, loc_body_hash, loc_kind, loc_no, location_key, page_no, parent_loc_no, source_artifact_id, source_locator, start_offset 외 1개 |
| `TCA_CHUNK` | 890 | chunk_id | DOC_SEM_CHUNK (임베딩 포함) | chunk_body, chunk_body_hash, chunk_id, doc_id, doc_kind, embedding, embedding_created_at, embedding_model, embedding_updated_at, end_offset, first_loc_no, last_loc_no 외 4개 |
| `TCA_PAGE` | 779 | page_key | DOC_PAGE (본문은 옮기지 않고 위치·해시) | doc_id, end_offset, file_page_no, ocr_used, page_body_hash, page_key, page_no, source_artifact_id, start_offset |
| `TCA_DOC` | 2 | doc_id | DOC | body_hash, canonical_url, data_source_id, doc_id, doc_key, doc_kind, extraction_version, issuer_nm, process_state, promulgated_date, source_revision_ref, title 외 1개 |
| `TCA_ARTIFACT` | 13 | source_artifact_id | SOURCE_ARTIFACT | artifact_slot, byte_size, collected_at, collection_method, container_source_artifact_id, content_hash, data_source_id, file_format, file_nm, member_path, original_url, release_key 외 6개 |
| `TCA_SOURCE` | 11 | data_source_id | DATA_SOURCE + SOURCE_TERMS | attribution_text, data_source_id, dcsn_cd, display_notice, effective_at, embedding_allowed, evaluation_allowed, graph_allowed, provider_nm, rag_allowed, redistribution_allowed, reviewed_at 외 7개 |
| `TCA_USAGE` | 14 | usage_key | DATA_USAGE | data_kind_cd, data_usage_cd, is_latest, load_state_cd, source_artifact_id, usage_cond, usage_key, usage_no, usage_reason, verified_on, verified_row_count, verify_evd |
| `TCA_TERRITORY` | 13 | territory_key | TERRITORY | nm_en, nm_ko, official_ref_url, territory_cd, territory_id, territory_key, territory_kind_cd |
| `TCA_COUNTRY` | 229 | country_cd | COUNTRY | country_alpha2_cd, country_cd, country_numeric_cd, nm_en, nm_ko, official_ref_url |
| `TCA_CSTM_CFRM` | 135 | cstm_cfrm_id | CSTM_CFRM | aprv_agnc_cd, aprv_agnc_nm, cfrm_doc_nm, cfrm_law_cd, cfrm_law_nm, cstm_cfrm_id, data_source_id, imex_cd |
| `TCA_STANDARD_ITEM` | 3,750 | item_key | STANDARD_ITEM_NM + STANDARD_ITEM_SPEC | hs_code, item_key, item_nm, item_nm_no, nm_en, nm_ko, source_artifact_id, spec_columns, spec_row_count, specs_json |

## 3. 관계

"서비스 조회"는 `simple_graph`·`simple_project_graph` 의 Cypher·Python 에 관계 이름이 나오는지로 나눴어요. "보관"은 지금 상담 조회에서 쓰지 않는 관계예요(적재·대조·출처 추적용).

| 관계 | 시작 → 끝 (건수) | 의미 | Oracle 원천 | 관계 속성 | 구분 |
|---|---|---|---|---|---|
| `TCA_CHUNK_ENDS_AT` | CHUNK → LOC (707)<br>CHUNK → RULE (183) | 청크가 끝나는 원문 위치 | DOC_SEM_CHUNK.LAST_LOC_NO | - | 서비스 조회 |
| `TCA_CHUNK_STARTS_AT` | CHUNK → LOC (707)<br>CHUNK → RULE (183) | 청크가 시작하는 원문 위치 | DOC_SEM_CHUNK.FIRST_LOC_NO | - | 서비스 조회 |
| `TCA_CITES_PRIOR` | DECISION → PRIOR_REF (2,035) | 결정이 적은 종전 공문 | CLSF_DCSN.PRIOR_REF_NO | - | 서비스 조회 |
| `TCA_CITES_RULE` | DECISION → RULE (29) | 결정이 인용한 분류 규정 | 적용 규정 원문 | - | 서비스 조회 |
| `TCA_CONTAINED_IN` | ARTIFACT → ARTIFACT (2) | 압축 파일 안의 파일 | SOURCE_ARTIFACT.CONTAINER_SOURCE_ARTIFACT_ID | - | 보관 |
| `TCA_DECIDED_AS` | DECISION_ITEM → HS_CODE (620) | 구성품의 결정 번호 | CLSF_DCSN_ITEM.HS_CD (현행 일치만) | - | 서비스 조회 |
| `TCA_DECIDED_IN` | DECISION → TERRITORY (685) | 결정의 관세 영역 | CLSF_DCSN → TERRITORY | - | 보관 |
| `TCA_EDITION_OF` | HS_EDITION → TERRITORY (4) | 판본이 속한 영역 | HS_EDITION → TERRITORY | - | 보관 |
| `TCA_EVIDENCED_BY` | DECISION → LOC (685) | 결정의 원문 근거 위치 | CLSF_DCSN_EVD | evd_no, evd_role, evd_role_name | 서비스 조회 |
| `TCA_FROM_ARTIFACT` | HS_CODE → ARTIFACT (60,720)<br>RULE → ARTIFACT (602)<br>TARIFF_SET → ARTIFACT (1)<br>LOC → ARTIFACT (1,873)<br>DOC → ARTIFACT (2) | 원천 파일 | DOC_ARTIFACT·SOURCE_ARTIFACT_ID | artifact_role, artifact_role_name | 보관 |
| `TCA_FROM_SOURCE` | ARTIFACT → SOURCE (13)<br>DECISION → SOURCE (685)<br>DOC → SOURCE (2) | 제공 출처 | DATA_SOURCE·SOURCE_TERMS | - | 서비스 조회 |
| `TCA_HAS_COUNTRY` | TERRITORY → COUNTRY (39) | 영역에 속한 국가 | REL_TERRITORY_COUNTRY | confirm_date, official_ref_url, rel_seq, scope_note, valid_end_date, valid_start_date | 보관 |
| `TCA_HAS_ITEM` | DECISION → DECISION_ITEM (1,595) | 결정의 구성품 | CLSF_DCSN_ITEM | - | 서비스 조회 |
| `TCA_HAS_STANDARD_ITEM` | HS_CODE → STANDARD_ITEM (3,750) | 번호의 표준품명·규격 | STANDARD_ITEM_NM·SPEC | - | 서비스 조회 |
| `TCA_HAS_USAGE` | ARTIFACT → USAGE (14) | 원천 파일의 사용 정책 | DATA_USAGE | - | 서비스 조회 |
| `TCA_IMPORT_INTO` | TARIFF_SET → TERRITORY (1) | 세율 묶음의 수입 영역 | TARIFF_ENTRY 수입 영역 | - | 보관 |
| `TCA_IN_EDITION` | HS_CODE → HS_EDITION (60,720) | 번호가 속한 HS 판본 | HS_CD → HS_EDITION | - | 서비스 조회 |
| `TCA_IN_HS6` | HS_CODE → HS6 (56,022)<br>TARIFF_CODE → HS6 (11,326)<br>DECISION_ITEM → HS6 (1,595) | 6자리 번호 묶음 | HS6_CD (파생) | - | 서비스 조회 |
| `TCA_IN_TARIFF_SET` | TARIFF_CODE → TARIFF_SET (11,326) | 세번이 속한 세율 묶음 | TARIFF_ENTRY (파생) | - | 보관 |
| `TCA_OF_DOC` | RULE → DOC (602)<br>CHUNK → DOC (890)<br>LOC → DOC (1,873)<br>PAGE → DOC (779) | 청크·위치·쪽이 속한 문서 | DOC_SEM_CHUNK·DOC_LOC·DOC_PAGE | - | 서비스 조회 |
| `TCA_ON_PAGE` | CHUNK → PAGE (864)<br>LOC → PAGE (779) | 청크·위치가 있는 쪽 | REL_DOC_SEM_CHUNK_PAGE·DOC_LOC.PAGE_NO | - | 보관 |
| `TCA_PARENT_OF` | HS_CODE → HS_CODE (28,199) | HS 번호의 부모 → 자식 | HS_CD.PARENT_HS_CD | - | 서비스 조회 |
| `TCA_PART_OF` | RULE → RULE (493)<br>LOC → LOC (409) | 원문 위치의 자식 → 부모 | DOC_LOC.PARENT_LOC_NO | - | 보관 |
| `TCA_PREVIOUSLY_AS` | DECISION_ITEM → HS_CODE (638) | 구성품의 변경 전 번호 | CLSF_DCSN_ITEM (CD_ROLE_CD) | - | 보관 |
| `TCA_RATE_FOR` | TARIFF_CODE → HS_CODE (11,326) | 세번(세율 묶음)이 가리키는 번호 | TARIFF_ENTRY | - | 서비스 조회 |
| `TCA_REPLACED_BY` | DECISION → DECISION (5) | 결정이 다른 결정으로 대체됨 | CLSF_DCSN 재변경 정보 | - | 서비스 조회 |
| `TCA_REQUIRES_CONFIRM` | HS_CODE → CSTM_CFRM (12,554) | 번호의 수입 요건 | CSTM_CFRM_LINK·EVD | collected_at, imex_cd, row_no, sheet_no, source_artifact_id, valid_end_date, valid_start_date | 서비스 조회 |

시작 라벨이 여럿인 관계는 한 칸 안에서 줄을 나눠 적었어요.

## 4. 색인

| 유형 | 라벨 | 속성 |
|---|---|---|
| VECTOR | TCA_CHUNK | embedding |
| RANGE | TCA_DECISION | entry_no |
| RANGE | TCA_DECISION | notice_entry_no |
| RANGE | TCA_HS_CODE | hs_code |
| RANGE | TCA_TARIFF_CODE | hs_cd |
| RANGE | TCA_USAGE | is_latest |

## 5. Oracle 에만 있는 자료

전략물자 3개(`STRATEGIC_*`), 무역규제 3개(`TRADE_MEASURE*`), 고정 길이 청크(`DOC_CHUNK`)는 그래프로 옮기지 않았어요. 공통코드 2개는 노드 없이 코드명 속성으로만 들어가요.
