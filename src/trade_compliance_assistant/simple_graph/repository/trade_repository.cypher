// 무역 GraphRAG 의 Neo4j 조회 문장 (M3 그래프 m3_20261218, 호출 ID: trade_repository.<name>)
// 조회만 있다. Oracle 에는 접속하지 않는다. LLM 은 Cypher 를 만들지 않고 이 문장에 값만 넣는다.
// 이용 정책 판정(어떤 원천 파일을 쓸 수 있는가)은 select_usage_policy 결과로 Service 가 하고, 허용 원천 목록을 아래 $…_ids 로 받는다.

// 이용 판정과 원천 약관 (DataUsagePolicy 입력)
// name: select_usage_policy
MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(u:TCA_USAGE)
MATCH (a)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
RETURN a.source_artifact_id AS source_artifact_id, u.data_kind_cd AS data_kind_cd, u.usage_no AS usage_no,
       u.load_state_cd AS load_state_cd, u.data_usage_cd AS data_usage_cd, a.release_key AS release_key,
       a.source_as_of AS source_as_of, s.sql_allowed AS sql_allowed, s.rag_allowed AS rag_allowed,
       s.embedding_allowed AS embedding_allowed, s.graph_allowed AS graph_allowed
ORDER BY source_artifact_id, data_kind_cd, usage_no

// name: select_territories
// 관세 영역 이름
MATCH (t:TCA_TERRITORY)
WHERE t.territory_kind_cd <> 'GLOBAL'
RETURN t.territory_cd AS territory_code, t.nm_ko AS name_ko, t.nm_en AS name_en
ORDER BY territory_code

// name: select_sources
// 출처 표시 정보
MATCH (s:TCA_SOURCE)
WHERE s.rag_allowed = 1 OR s.sql_allowed = 1
RETURN s.source_key AS source_key, s.source_title AS source_title, s.provider_nm AS provider_name,
       s.source_url AS source_url, s.attribution_text AS attribution_text, s.display_notice AS display_notice

// name: select_tariff_artifacts
// 영역별 관세율 원천 파일: 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)
UNWIND $territories AS code
MATCH (t:TCA_TERRITORY {territory_cd: code})
CALL (t) {
    MATCH (s:TCA_TARIFF_SET {territory_cd: t.territory_cd})
    RETURN s.source_artifact_id AS artifact_id
    UNION
    MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(:TCA_USAGE {data_kind_cd: 'TARIFF_RATE'})
    WHERE a.artifact_slot ENDS WITH (':' + t.territory_cd)
    RETURN a.source_artifact_id AS artifact_id
}
RETURN t.territory_cd AS territory_code, artifact_id AS source_artifact_id

// name: select_chunks
// 검색 대상 청크 (정책이 허용한 원천만). 첫 위치·끝 위치, 청크 시작 오프셋을 포함하는 최상위 단위(결정·규정)와 그 결정
MATCH (c:TCA_CHUNK)-[:TCA_OF_DOC]->(d:TCA_DOC)
MATCH (c)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
WHERE (d.doc_kind = 'CLASSIFICATION_DECISION' AND f.source_artifact_id IN $case_ids)
   OR (d.doc_kind = 'CLASSIFICATION_RULE' AND f.source_artifact_id IN $rule_ids)
MATCH (c)-[:TCA_CHUNK_ENDS_AT]->(l:TCA_LOC)
MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
OPTIONAL MATCH (u:TCA_LOC {doc_id: c.doc_id})
WHERE u.loc_kind IN ['SECTION', 'ARTICLE'] AND u.parent_loc_no IS NULL
  AND c.start_offset >= u.start_offset AND c.start_offset < u.end_offset
OPTIONAL MATCH (e:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(u) WHERE d.doc_kind = 'CLASSIFICATION_DECISION'
RETURN c.chunk_id AS chunk_id, c.sem_chunk_no AS chunk_no, d.doc_kind AS document_kind, s.source_key AS source_key,
       d.canonical_url AS canonical_url, c.chunk_body AS chunk_body, f.source_locator AS first_locator,
       l.source_locator AS last_locator, u.source_locator AS unit_locator, e.decision_id AS classification_decision_id,
       f.source_artifact_id AS source_artifact_id
ORDER BY d.doc_id, c.sem_chunk_no

// name: select_chunks_by_vector
// 벡터 검색: 질문 임베딩과 가까운 청크 ID와 점수. Neo4j 코사인 점수는 (1 + 코사인 유사도) / 2 이다
CALL db.index.vector.queryNodes('TCA_CHUNK_EMBEDDING', $candidate_count, $vector) YIELD node, score
MATCH (node)-[:TCA_OF_DOC]->(d:TCA_DOC {doc_kind: $document_kind})
MATCH (node)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
WHERE f.source_artifact_id IN $artifact_ids
RETURN node.chunk_id AS chunk_id, score
ORDER BY score DESC, chunk_id
LIMIT $limit_count

// name: select_decision_ids_by_entry
// 질문이 지정한 연번의 결정 ID
MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
WHERE d.notice_entry_no IN $entries AND l.source_artifact_id IN $artifact_ids
RETURN d.decision_id AS classification_decision_id, d.notice_entry_no AS notice_entry_no
ORDER BY notice_entry_no

// name: select_decisions
// 결정 사례 본문과 원천
MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
WHERE d.decision_id IN $ids AND l.source_artifact_id IN $artifact_ids
MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
MATCH (doc:TCA_DOC {doc_id: l.doc_id})
RETURN d.decision_id AS classification_decision_id, d.notice_entry_no AS notice_entry_no, d.item_nm AS item_name,
       d.dcsn_ref_no AS decision_ref_no, d.published_on AS published_on, d.meeting_label AS meeting_label,
       d.agency_nm AS agency_name, d.dcsn_status_cd AS decision_status_code, d.status_changed_on AS status_changed_on,
       d.successor_entry_raw AS successor_entry_raw, d.heading_result_cd AS heading_result_code,
       d.review_state AS review_state, d.goods_desc AS goods_description, d.dcsn_reason AS decision_reason,
       l.source_locator AS source_locator, substring(l.body, 0, 32000) AS location_body,
       s.source_key AS source_key, doc.canonical_url AS canonical_url

// name: select_decision_items
MATCH (d:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
WHERE d.decision_id IN $ids
RETURN d.decision_id AS classification_decision_id, i.cd_role_cd AS code_role_code, i.hs_cd_raw AS hs_code_raw,
       i.hs6_cd AS hs6_code, i.current_match_cd AS current_match_code
ORDER BY classification_decision_id, i.item_no

// name: select_item_names
// 질문 속 말이 들어 있는 품목분류명 (의도가 불분명한 질문에서 물품 이름인지 볼 때만 사용). 짧은 이름부터
MATCH (c:TCA_HS_CODE)
WHERE c.source_artifact_id IN $artifact_ids AND any(word IN $words WHERE c.nm_ko CONTAINS word)
RETURN DISTINCT c.nm_ko AS name, size(c.nm_ko) AS name_length
ORDER BY name_length, name
LIMIT 8

// name: select_hs_headings
// 기준일에 유효한 한국 HSK 판본의 HS 6자리 품명과 4자리 호 품명
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (c:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE c.level = 6 AND c.source_artifact_id IN $artifact_ids
OPTIONAL MATCH (h:TCA_HS_CODE {hs_code: substring(c.hs_code, 0, 4)})-[:TCA_IN_EDITION]->(e)
WHERE h.source_artifact_id IN $artifact_ids
RETURN c.hs_code AS hs_code, c.nm_ko AS name_ko, c.nm_en AS name_en, h.nm_ko AS heading_name_ko,
       e.edition_label AS edition_label, e.valid_end_date AS edition_end_date
ORDER BY hs_code

// name: select_rate_codes
// 관세율: 영역별 관세율 묶음의 HS6 세번 노드(세율 JSON 속성)와 묶음 상수, 출처·품명
MATCH (s:TCA_TARIFF_SET)
WHERE s.territory_cd IN $territories AND s.source_artifact_id IN $artifact_ids
MATCH (t:TCA_TARIFF_CODE {tariff_set_key: s.tariff_set_key})-[:TCA_IN_HS6]->(h:TCA_HS6)
WHERE h.hs6_code IN $hs6_codes
MATCH (a:TCA_ARTIFACT {source_artifact_id: s.source_artifact_id})-[:TCA_FROM_SOURCE]->(src:TCA_SOURCE)
OPTIONAL MATCH (t)-[:TCA_RATE_FOR]->(c:TCA_HS_CODE)
WHERE c.source_artifact_id IN $name_ids
RETURN s.territory_cd AS territory_code, h.hs6_code AS hs6_code, t.hs_cd AS hs_code, t.rates_json AS rates_json,
       s.code_names_json AS code_names_json, s.entry_constants_json AS entry_constants_json,
       s.component_constants_json AS component_constants_json, s.source_artifact_id AS source_artifact_id,
       a.file_nm AS file_name, a.source_as_of AS source_as_of, src.source_key AS source_key,
       c.nm_ko AS name_ko, c.nm_en AS name_en
ORDER BY hs_code

// ===== 고정 관계 탐색 4종 (호출 ID 는 Planner 의 탐색 이름과 같다) =====
// 각 행의 sources 는 경로의 모든 노드가 속한 원천 파일 ID 이고, Service 가 허용 목록의 부분집합인지 확인한다.

// name: reclassification
// 1. 재변경 후보: 같은 종전공문을 인용한 결정(후보), 또는 원천에 후속 결정으로 기록된 결정
MATCH (a:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
WHERE a.notice_entry_no IN $entries AND la.source_artifact_id IN $decision_sources
CALL (a) {
    MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
    WHERE b <> a
    RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT coalesce(p.ref_label, p.ref_key)) AS shared
    UNION
    MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
    RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
}
MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN $decision_sources
RETURN a.notice_entry_no AS start_entry, a.published_on AS start_date, via, shared,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [la.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// name: same_hs6
// 2. 동일 HS6 로 결정된 다른 사례
MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
      <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
WHERE a.notice_entry_no IN $entries AND b <> a
MATCH (a)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE la.source_artifact_id IN $decision_sources AND lb.source_artifact_id IN $decision_sources
RETURN a.notice_entry_no AS start_entry, h.hs6_code AS hs6, i.item_key AS start_item, j.item_key AS item,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [la.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// name: same_rule
// 3. 같은 통칙·주를 인용한 결정. 규정은 질문에 적힌 것($locators) 또는 시작 결정이 인용한 것
MATCH (r:TCA_RULE)
WHERE r.source_artifact_id IN $rule_sources
  AND (r.source_locator IN $locators
       OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r) WHERE s.notice_entry_no IN $entries })
MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN $decision_sources AND NOT b.notice_entry_no IN $entries
RETURN r.location_key AS rule_key, r.source_locator AS rule, b.decision_id AS decision_id, b.notice_entry_no AS entry_no,
       b.published_on AS published_on, [r.source_artifact_id, lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// name: hs_hierarchy
// 4. HS 계층: 적힌 코드에서 하위 코드로 내려가 그 코드로 결정한 사례를 찾는다
MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})
WHERE top.hs_code IN $codes AND top.source_artifact_id IN $code_sources
MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
WHERE all(n IN nodes(path) WHERE n.source_artifact_id IN $code_sources)
MATCH (c)<-[:TCA_DECIDED_AS]-(i:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
WHERE lb.source_artifact_id IN $decision_sources
RETURN [n IN nodes(path) | n.hs_code] AS codes, c.nm_ko AS name, i.item_key AS item,
       b.decision_id AS decision_id, b.notice_entry_no AS entry_no, b.published_on AS published_on,
       [n IN nodes(path) | n.source_artifact_id] + [lb.source_artifact_id] AS sources
ORDER BY published_on DESC, entry_no
LIMIT $limit

// name: select_customs_confirm
// 세관장 확인 대상(수입 요건)을 HS 6자리로 읽는다. HS 10자리 노드의 조회 속성 cfrm_import_* 와 관계 TCA_REQUIRES_CONFIRM → TCA_CSTM_CFRM
// (적재: tools/data_pipeline/load_customs_confirm_graph.py, 설계: docs/03_데이터베이스/Neo4j_수입요건_그래프_설계.md).
// Oracle 조회와 같은 기준: 기준일에 유효한 한국 HSK 판본과 연결, 같은 번호의 같은 법령·기관은 시작일이 가장 늦은 줄만, 번호·법령·기관 순.
// total 은 그 6자리 아래 10자리 번호 수, checked 는 그중 정상 조회한 번호 수(0 이면 화면은 "확인 필요")
UNWIND $hs6_codes AS hs6
OPTIONAL MATCH (:TCA_HS6 {hs6_code: hs6})<-[:TCA_IN_HS6]-(h:TCA_HS_CODE {level: 10})-[:TCA_IN_EDITION]->(e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE coalesce(e.valid_start_date, '00000101') <= $as_of_date AND coalesce(e.valid_end_date, '99991231') >= $as_of_date
WITH hs6, collect(h) AS all_codes
WITH hs6, size(all_codes) AS total, [x IN all_codes WHERE $imex = '2' AND x.cfrm_import_result_cd = 'OK'] AS codes
CALL (codes) {
  UNWIND codes AS h
  MATCH (h)-[q:TCA_REQUIRES_CONFIRM {imex_cd: $imex}]->(r:TCA_CSTM_CFRM)
  WHERE q.valid_start_date <= $as_of_date AND q.valid_end_date >= $as_of_date
  WITH h, q, r ORDER BY q.valid_start_date DESC
  WITH h, r.cfrm_law_cd AS law_cd, r.aprv_agnc_cd AS agency_cd,
       head(collect({hs_cd: h.hs_code, law_cd: r.cfrm_law_cd, law_nm: r.cfrm_law_nm, agency_cd: r.aprv_agnc_cd,
                     agency_nm: r.aprv_agnc_nm, doc_nm: r.cfrm_doc_nm, start_date: q.valid_start_date})) AS item
  WITH item ORDER BY item.hs_cd, item.law_nm, item.agency_nm
  RETURN collect(item) AS items
}
RETURN hs6, size(codes) AS checked, total, items

// name: select_standard_items
// 관세청 표준품명과 규격 줄 (HSK 10자리 정확 조회). 규격 줄은 품명 노드의 specs_json 에 원천 파일의 줄 순서대로 있고 spec_columns 가 열 이름
// (적재: tools/data_pipeline/load_standard_item_graph.py, 설계: docs/03_데이터베이스/Neo4j_표준품명_그래프_설계.md)
MATCH (:TCA_HS_CODE {hs_code: $hs_code})-[:TCA_HAS_STANDARD_ITEM]->(n:TCA_STANDARD_ITEM)
WHERE n.source_artifact_id IN $artifact_ids
RETURN n.item_nm_no AS item_no, n.item_nm AS item_name, n.nm_ko AS name_ko, n.nm_en AS name_en, n.spec_columns AS spec_columns, n.specs_json AS specs_json
ORDER BY item_no

// name: select_code_tree
// 호(4자리) 아래 한국 HSK 번호 전체를 부모 관계(TCA_PARENT_OF)로 한 번에 읽음. 5·7~9자리 중간 묶음도 함께 (화면의 후보 트리, 물품 설명, 고른 번호 검토용)
// 판본은 select_national_codes 와 같게 하나만 쓴다. 고를 수 있는 6·10자리는 HS_CODE 정책이 허용한 원천 파일의 행만, 중간 묶음은 그 이름만 씀
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (:TCA_HS_CODE {level: 2})-[:TCA_PARENT_OF]->(h:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE substring(h.hs_code, 0, 4) IN $headings              // 류 바로 아래 번호부터 (호, 호 없이 류에 달린 242400)
MATCH (h)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
WHERE c.source_artifact_id IN $artifact_ids OR NOT c.level IN [6, 10]
OPTIONAL MATCH (p:TCA_HS_CODE)-[:TCA_PARENT_OF]->(c)
RETURN c.hs_code AS hs_code, p.hs_code AS parent_code, c.nm_ko AS name_ko
ORDER BY hs_code

// name: select_national_codes
// HS 6자리 아래 한국 10자리 세번과 품명 (화면의 "8482.10-□□□□ · 세번 3개" 표기와 10자리 질문용). 판본은 select_hs_headings 와 같게 하나만
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (c:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE c.level = 10 AND c.source_artifact_id IN $artifact_ids AND substring(c.hs_code, 0, 6) IN $hs6_codes
RETURN substring(c.hs_code, 0, 6) AS hs6, c.hs_code AS hs_code, c.nm_ko AS name_ko
ORDER BY hs_code

// name: select_heading_sixes
// 호(4자리) 아래 한국 HSK 6자리와 품명, 바로 위 5자리 묶음 이름 (화면의 6자리 질문 보기용). 판본은 select_hs_headings 와 같게 하나만
MATCH (e:TCA_HS_EDITION {scheme_cd: 'KOREAN_HSK'})
WHERE EXISTS { MATCH (x:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e) WHERE x.source_artifact_id IN $artifact_ids }
WITH e
ORDER BY CASE WHEN $as_of_date >= e.valid_start_date AND $as_of_date <= e.valid_end_date THEN 0 ELSE 1 END,
         e.valid_start_date DESC
LIMIT 1
MATCH (c:TCA_HS_CODE)-[:TCA_IN_EDITION]->(e)
WHERE c.level = 6 AND c.source_artifact_id IN $artifact_ids AND substring(c.hs_code, 0, 4) IN $headings
OPTIONAL MATCH (p:TCA_HS_CODE)-[:TCA_PARENT_OF]->(c)
WHERE p.level = 5
RETURN substring(c.hs_code, 0, 4) AS heading, c.hs_code AS hs6, c.nm_ko AS name_ko, p.nm_ko AS group_name_ko
ORDER BY hs6
