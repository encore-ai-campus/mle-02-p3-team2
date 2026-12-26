// Oracle -> Neo4j TCA_ 그래프 적재·점검 Cypher (호출 ID: build_tca_graph.<name>)
// 이 파일은 build_tca_graph.py 의 expected_cypher() 가 만든다. 직접 고치지 말고 --write-cypher 로 다시 쓴다.
// TCA_ 라벨·관계만 만든다. 삭제 문장은 없다. 모두 MERGE 라 다시 실행해도 늘지 않는다.

// name: constraint_tca_source
CREATE CONSTRAINT TCA_SOURCE_KEY IF NOT EXISTS FOR (n:TCA_SOURCE) REQUIRE n.data_source_id IS NODE KEY

// name: constraint_tca_artifact
CREATE CONSTRAINT TCA_ARTIFACT_KEY IF NOT EXISTS FOR (n:TCA_ARTIFACT) REQUIRE n.source_artifact_id IS NODE KEY

// name: constraint_tca_usage
CREATE CONSTRAINT TCA_USAGE_KEY IF NOT EXISTS FOR (n:TCA_USAGE) REQUIRE n.usage_key IS NODE KEY

// name: constraint_tca_territory
CREATE CONSTRAINT TCA_TERRITORY_KEY IF NOT EXISTS FOR (n:TCA_TERRITORY) REQUIRE n.territory_key IS NODE KEY

// name: constraint_tca_country
CREATE CONSTRAINT TCA_COUNTRY_KEY IF NOT EXISTS FOR (n:TCA_COUNTRY) REQUIRE n.country_cd IS NODE KEY

// name: constraint_tca_hs_edition
CREATE CONSTRAINT TCA_HS_EDITION_KEY IF NOT EXISTS FOR (n:TCA_HS_EDITION) REQUIRE n.edition_ref IS NODE KEY

// name: constraint_tca_hs_code
CREATE CONSTRAINT TCA_HS_CODE_KEY IF NOT EXISTS FOR (n:TCA_HS_CODE) REQUIRE n.hs_code_key IS NODE KEY

// name: constraint_tca_hs6
CREATE CONSTRAINT TCA_HS6_KEY IF NOT EXISTS FOR (n:TCA_HS6) REQUIRE n.hs6_code IS NODE KEY

// name: constraint_tca_decision
CREATE CONSTRAINT TCA_DECISION_KEY IF NOT EXISTS FOR (n:TCA_DECISION) REQUIRE n.decision_id IS NODE KEY

// name: constraint_tca_decision_item
CREATE CONSTRAINT TCA_DECISION_ITEM_KEY IF NOT EXISTS FOR (n:TCA_DECISION_ITEM) REQUIRE n.item_key IS NODE KEY

// name: constraint_tca_doc
CREATE CONSTRAINT TCA_DOC_KEY IF NOT EXISTS FOR (n:TCA_DOC) REQUIRE n.doc_id IS NODE KEY

// name: constraint_tca_page
CREATE CONSTRAINT TCA_PAGE_KEY IF NOT EXISTS FOR (n:TCA_PAGE) REQUIRE n.page_key IS NODE KEY

// name: constraint_tca_loc
CREATE CONSTRAINT TCA_LOC_KEY IF NOT EXISTS FOR (n:TCA_LOC) REQUIRE n.location_key IS NODE KEY

// name: constraint_tca_chunk
CREATE CONSTRAINT TCA_CHUNK_KEY IF NOT EXISTS FOR (n:TCA_CHUNK) REQUIRE n.chunk_id IS NODE KEY

// name: constraint_tca_prior_ref
CREATE CONSTRAINT TCA_PRIOR_REF_KEY IF NOT EXISTS FOR (n:TCA_PRIOR_REF) REQUIRE n.ref_key IS NODE KEY

// name: constraint_tca_tariff_set
CREATE CONSTRAINT TCA_TARIFF_SET_KEY IF NOT EXISTS FOR (n:TCA_TARIFF_SET) REQUIRE n.tariff_set_key IS NODE KEY

// name: constraint_tca_tariff_code
CREATE CONSTRAINT TCA_TARIFF_CODE_KEY IF NOT EXISTS FOR (n:TCA_TARIFF_CODE) REQUIRE n.tariff_code_key IS NODE KEY

// name: index_decision_entry
CREATE INDEX TCA_DECISION_NOTICE_ENTRY IF NOT EXISTS FOR (n:TCA_DECISION) ON (n.notice_entry_no)

// name: index_hs_code
CREATE INDEX TCA_HS_CODE_CODE IF NOT EXISTS FOR (n:TCA_HS_CODE) ON (n.hs_code)

// name: index_tariff_code
CREATE INDEX TCA_TARIFF_CODE_CODE IF NOT EXISTS FOR (n:TCA_TARIFF_CODE) ON (n.hs_cd)

// name: index_usage_latest
CREATE INDEX TCA_USAGE_LATEST IF NOT EXISTS FOR (n:TCA_USAGE) ON (n.is_latest)

// name: index_chunk_vector
CREATE VECTOR INDEX TCA_CHUNK_EMBEDDING IF NOT EXISTS FOR (n:TCA_CHUNK) ON n.embedding
OPTIONS {indexConfig: {`vector.dimensions`: 1536, `vector.similarity_function`: 'cosine'}}

// name: node_tca_source
UNWIND $rows AS row
MERGE (n:TCA_SOURCE {data_source_id: row.data_source_id})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_artifact
UNWIND $rows AS row
MERGE (n:TCA_ARTIFACT {source_artifact_id: row.source_artifact_id})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_usage
UNWIND $rows AS row
MERGE (n:TCA_USAGE {usage_key: row.usage_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_territory
UNWIND $rows AS row
MERGE (n:TCA_TERRITORY {territory_key: row.territory_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_country
UNWIND $rows AS row
MERGE (n:TCA_COUNTRY {country_cd: row.country_cd})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_hs_edition
UNWIND $rows AS row
MERGE (n:TCA_HS_EDITION {edition_ref: row.edition_ref})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_hs_code
UNWIND $rows AS row
MERGE (n:TCA_HS_CODE {hs_code_key: row.hs_code_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_hs6
UNWIND $rows AS row
MERGE (n:TCA_HS6 {hs6_code: row.hs6_code})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_decision
UNWIND $rows AS row
MERGE (n:TCA_DECISION {decision_id: row.decision_id})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_decision_item
UNWIND $rows AS row
MERGE (n:TCA_DECISION_ITEM {item_key: row.item_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_doc
UNWIND $rows AS row
MERGE (n:TCA_DOC {doc_id: row.doc_id})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_page
UNWIND $rows AS row
MERGE (n:TCA_PAGE {page_key: row.page_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_loc
UNWIND $rows AS row
MERGE (n:TCA_LOC {location_key: row.location_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_chunk
UNWIND $rows AS row
MERGE (n:TCA_CHUNK {chunk_id: row.chunk_id})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_prior_ref
UNWIND $rows AS row
MERGE (n:TCA_PRIOR_REF {ref_key: row.ref_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_tariff_set
UNWIND $rows AS row
MERGE (n:TCA_TARIFF_SET {tariff_set_key: row.tariff_set_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: node_tca_tariff_code
UNWIND $rows AS row
MERGE (n:TCA_TARIFF_CODE {tariff_code_key: row.tariff_code_key})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: label_tca_rule
UNWIND $rows AS row
MATCH (n:TCA_LOC {location_key: row.key})
SET n:TCA_RULE

// name: rel_artifact_from_source
UNWIND $rows AS row
MATCH (a:TCA_ARTIFACT {source_artifact_id: row.start})
MATCH (b:TCA_SOURCE {data_source_id: row.end})
MERGE (a)-[r:TCA_FROM_SOURCE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_doc_from_source
UNWIND $rows AS row
MATCH (a:TCA_DOC {doc_id: row.start})
MATCH (b:TCA_SOURCE {data_source_id: row.end})
MERGE (a)-[r:TCA_FROM_SOURCE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_decision_from_source
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_SOURCE {data_source_id: row.end})
MERGE (a)-[r:TCA_FROM_SOURCE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_has_usage
UNWIND $rows AS row
MATCH (a:TCA_ARTIFACT {source_artifact_id: row.start})
MATCH (b:TCA_USAGE {usage_key: row.end})
MERGE (a)-[r:TCA_HAS_USAGE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_contained_in
UNWIND $rows AS row
MATCH (a:TCA_ARTIFACT {source_artifact_id: row.start})
MATCH (b:TCA_ARTIFACT {source_artifact_id: row.end})
MERGE (a)-[r:TCA_CONTAINED_IN]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_has_country
UNWIND $rows AS row
MATCH (a:TCA_TERRITORY {territory_key: row.start})
MATCH (b:TCA_COUNTRY {country_cd: row.end})
MERGE (a)-[r:TCA_HAS_COUNTRY {rel_seq: row.props.rel_seq}]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_edition_of
UNWIND $rows AS row
MATCH (a:TCA_HS_EDITION {edition_ref: row.start})
MATCH (b:TCA_TERRITORY {territory_key: row.end})
MERGE (a)-[r:TCA_EDITION_OF]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_in_edition
UNWIND $rows AS row
MATCH (a:TCA_HS_CODE {hs_code_key: row.start})
MATCH (b:TCA_HS_EDITION {edition_ref: row.end})
MERGE (a)-[r:TCA_IN_EDITION]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_parent_of
UNWIND $rows AS row
MATCH (a:TCA_HS_CODE {hs_code_key: row.start})
MATCH (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_PARENT_OF]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_hs_from_artifact
UNWIND $rows AS row
MATCH (a:TCA_HS_CODE {hs_code_key: row.start})
MATCH (b:TCA_ARTIFACT {source_artifact_id: row.end})
MERGE (a)-[r:TCA_FROM_ARTIFACT]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_doc_from_artifact
UNWIND $rows AS row
MATCH (a:TCA_DOC {doc_id: row.start})
MATCH (b:TCA_ARTIFACT {source_artifact_id: row.end})
MERGE (a)-[r:TCA_FROM_ARTIFACT]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_loc_from_artifact
UNWIND $rows AS row
MATCH (a:TCA_LOC {location_key: row.start})
MATCH (b:TCA_ARTIFACT {source_artifact_id: row.end})
MERGE (a)-[r:TCA_FROM_ARTIFACT]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_tariff_from_artifact
UNWIND $rows AS row
MATCH (a:TCA_TARIFF_SET {tariff_set_key: row.start})
MATCH (b:TCA_ARTIFACT {source_artifact_id: row.end})
MERGE (a)-[r:TCA_FROM_ARTIFACT]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_hs_code_in_hs6
UNWIND $rows AS row
MATCH (a:TCA_HS_CODE {hs_code_key: row.start})
MATCH (b:TCA_HS6 {hs6_code: row.end})
MERGE (a)-[r:TCA_IN_HS6]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_item_in_hs6
UNWIND $rows AS row
MATCH (a:TCA_DECISION_ITEM {item_key: row.start})
MATCH (b:TCA_HS6 {hs6_code: row.end})
MERGE (a)-[r:TCA_IN_HS6]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_tariff_in_hs6
UNWIND $rows AS row
MATCH (a:TCA_TARIFF_CODE {tariff_code_key: row.start})
MATCH (b:TCA_HS6 {hs6_code: row.end})
MERGE (a)-[r:TCA_IN_HS6]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_in_tariff_set
UNWIND $rows AS row
MATCH (a:TCA_TARIFF_CODE {tariff_code_key: row.start})
MATCH (b:TCA_TARIFF_SET {tariff_set_key: row.end})
MERGE (a)-[r:TCA_IN_TARIFF_SET]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_rate_for
UNWIND $rows AS row
MATCH (a:TCA_TARIFF_CODE {tariff_code_key: row.start})
MATCH (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_RATE_FOR]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_import_into
UNWIND $rows AS row
MATCH (a:TCA_TARIFF_SET {tariff_set_key: row.start})
MATCH (b:TCA_TERRITORY {territory_key: row.end})
MERGE (a)-[r:TCA_IMPORT_INTO]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_has_item
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_DECISION_ITEM {item_key: row.end})
MERGE (a)-[r:TCA_HAS_ITEM]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_decided_as
UNWIND $rows AS row
MATCH (a:TCA_DECISION_ITEM {item_key: row.start})
MATCH (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_DECIDED_AS]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_previously_as
UNWIND $rows AS row
MATCH (a:TCA_DECISION_ITEM {item_key: row.start})
MATCH (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_PREVIOUSLY_AS]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_decided_in
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_TERRITORY {territory_key: row.end})
MERGE (a)-[r:TCA_DECIDED_IN]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_evidenced_by
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_LOC {location_key: row.end})
MERGE (a)-[r:TCA_EVIDENCED_BY {evd_no: row.props.evd_no}]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_replaced_by
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_DECISION {decision_id: row.end})
MERGE (a)-[r:TCA_REPLACED_BY]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_cites_rule
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_LOC {location_key: row.end})
MERGE (a)-[r:TCA_CITES_RULE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_cites_prior
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start})
MATCH (b:TCA_PRIOR_REF {ref_key: row.end})
MERGE (a)-[r:TCA_CITES_PRIOR]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_loc_of_doc
UNWIND $rows AS row
MATCH (a:TCA_LOC {location_key: row.start})
MATCH (b:TCA_DOC {doc_id: row.end})
MERGE (a)-[r:TCA_OF_DOC]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_page_of_doc
UNWIND $rows AS row
MATCH (a:TCA_PAGE {page_key: row.start})
MATCH (b:TCA_DOC {doc_id: row.end})
MERGE (a)-[r:TCA_OF_DOC]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_chunk_of_doc
UNWIND $rows AS row
MATCH (a:TCA_CHUNK {chunk_id: row.start})
MATCH (b:TCA_DOC {doc_id: row.end})
MERGE (a)-[r:TCA_OF_DOC]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_loc_on_page
UNWIND $rows AS row
MATCH (a:TCA_LOC {location_key: row.start})
MATCH (b:TCA_PAGE {page_key: row.end})
MERGE (a)-[r:TCA_ON_PAGE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_chunk_on_page
UNWIND $rows AS row
MATCH (a:TCA_CHUNK {chunk_id: row.start})
MATCH (b:TCA_PAGE {page_key: row.end})
MERGE (a)-[r:TCA_ON_PAGE]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_part_of
UNWIND $rows AS row
MATCH (a:TCA_LOC {location_key: row.start})
MATCH (b:TCA_LOC {location_key: row.end})
MERGE (a)-[r:TCA_PART_OF]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_chunk_starts_at
UNWIND $rows AS row
MATCH (a:TCA_CHUNK {chunk_id: row.start})
MATCH (b:TCA_LOC {location_key: row.end})
MERGE (a)-[r:TCA_CHUNK_STARTS_AT]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: rel_chunk_ends_at
UNWIND $rows AS row
MATCH (a:TCA_CHUNK {chunk_id: row.start})
MATCH (b:TCA_LOC {location_key: row.end})
MERGE (a)-[r:TCA_CHUNK_ENDS_AT]->(b)
SET r += row.props, r.load_batch = coalesce(r.load_batch, $batch)

// name: snapshot_rule_keys
MATCH (n:TCA_RULE) WHERE n.model_version = $model_version RETURN n.location_key AS key

// name: snapshot_node_tca_source
MATCH (n:TCA_SOURCE) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_artifact
MATCH (n:TCA_ARTIFACT) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_usage
MATCH (n:TCA_USAGE) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_territory
MATCH (n:TCA_TERRITORY) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_country
MATCH (n:TCA_COUNTRY) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_hs_edition
MATCH (n:TCA_HS_EDITION) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_hs_code
MATCH (n:TCA_HS_CODE) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_hs6
MATCH (n:TCA_HS6) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_decision
MATCH (n:TCA_DECISION) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_decision_item
MATCH (n:TCA_DECISION_ITEM) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_doc
MATCH (n:TCA_DOC) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_page
MATCH (n:TCA_PAGE) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_loc
MATCH (n:TCA_LOC) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_chunk
MATCH (n:TCA_CHUNK) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_prior_ref
MATCH (n:TCA_PRIOR_REF) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_tariff_set
MATCH (n:TCA_TARIFF_SET) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_node_tca_tariff_code
MATCH (n:TCA_TARIFF_CODE) WHERE n.model_version = $model_version RETURN properties(n) AS props

// name: snapshot_rel_artifact_from_source
MATCH (a:TCA_ARTIFACT)-[r:TCA_FROM_SOURCE]->(b:TCA_SOURCE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.source_artifact_id AS start, b.data_source_id AS end, properties(r) AS props

// name: snapshot_rel_doc_from_source
MATCH (a:TCA_DOC)-[r:TCA_FROM_SOURCE]->(b:TCA_SOURCE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.doc_id AS start, b.data_source_id AS end, properties(r) AS props

// name: snapshot_rel_decision_from_source
MATCH (a:TCA_DECISION)-[r:TCA_FROM_SOURCE]->(b:TCA_SOURCE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.data_source_id AS end, properties(r) AS props

// name: snapshot_rel_has_usage
MATCH (a:TCA_ARTIFACT)-[r:TCA_HAS_USAGE]->(b:TCA_USAGE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.source_artifact_id AS start, b.usage_key AS end, properties(r) AS props

// name: snapshot_rel_contained_in
MATCH (a:TCA_ARTIFACT)-[r:TCA_CONTAINED_IN]->(b:TCA_ARTIFACT)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.source_artifact_id AS start, b.source_artifact_id AS end, properties(r) AS props

// name: snapshot_rel_has_country
MATCH (a:TCA_TERRITORY)-[r:TCA_HAS_COUNTRY]->(b:TCA_COUNTRY)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.territory_key AS start, b.country_cd AS end, properties(r) AS props

// name: snapshot_rel_edition_of
MATCH (a:TCA_HS_EDITION)-[r:TCA_EDITION_OF]->(b:TCA_TERRITORY)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.edition_ref AS start, b.territory_key AS end, properties(r) AS props

// name: snapshot_rel_in_edition
MATCH (a:TCA_HS_CODE)-[r:TCA_IN_EDITION]->(b:TCA_HS_EDITION)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.hs_code_key AS start, b.edition_ref AS end, properties(r) AS props

// name: snapshot_rel_parent_of
MATCH (a:TCA_HS_CODE)-[r:TCA_PARENT_OF]->(b:TCA_HS_CODE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.hs_code_key AS start, b.hs_code_key AS end, properties(r) AS props

// name: snapshot_rel_hs_from_artifact
MATCH (a:TCA_HS_CODE)-[r:TCA_FROM_ARTIFACT]->(b:TCA_ARTIFACT)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.hs_code_key AS start, b.source_artifact_id AS end, properties(r) AS props

// name: snapshot_rel_doc_from_artifact
MATCH (a:TCA_DOC)-[r:TCA_FROM_ARTIFACT]->(b:TCA_ARTIFACT)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.doc_id AS start, b.source_artifact_id AS end, properties(r) AS props

// name: snapshot_rel_loc_from_artifact
MATCH (a:TCA_LOC)-[r:TCA_FROM_ARTIFACT]->(b:TCA_ARTIFACT)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.location_key AS start, b.source_artifact_id AS end, properties(r) AS props

// name: snapshot_rel_tariff_from_artifact
MATCH (a:TCA_TARIFF_SET)-[r:TCA_FROM_ARTIFACT]->(b:TCA_ARTIFACT)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.tariff_set_key AS start, b.source_artifact_id AS end, properties(r) AS props

// name: snapshot_rel_hs_code_in_hs6
MATCH (a:TCA_HS_CODE)-[r:TCA_IN_HS6]->(b:TCA_HS6)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.hs_code_key AS start, b.hs6_code AS end, properties(r) AS props

// name: snapshot_rel_item_in_hs6
MATCH (a:TCA_DECISION_ITEM)-[r:TCA_IN_HS6]->(b:TCA_HS6)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.item_key AS start, b.hs6_code AS end, properties(r) AS props

// name: snapshot_rel_tariff_in_hs6
MATCH (a:TCA_TARIFF_CODE)-[r:TCA_IN_HS6]->(b:TCA_HS6)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.tariff_code_key AS start, b.hs6_code AS end, properties(r) AS props

// name: snapshot_rel_in_tariff_set
MATCH (a:TCA_TARIFF_CODE)-[r:TCA_IN_TARIFF_SET]->(b:TCA_TARIFF_SET)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.tariff_code_key AS start, b.tariff_set_key AS end, properties(r) AS props

// name: snapshot_rel_rate_for
MATCH (a:TCA_TARIFF_CODE)-[r:TCA_RATE_FOR]->(b:TCA_HS_CODE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.tariff_code_key AS start, b.hs_code_key AS end, properties(r) AS props

// name: snapshot_rel_import_into
MATCH (a:TCA_TARIFF_SET)-[r:TCA_IMPORT_INTO]->(b:TCA_TERRITORY)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.tariff_set_key AS start, b.territory_key AS end, properties(r) AS props

// name: snapshot_rel_has_item
MATCH (a:TCA_DECISION)-[r:TCA_HAS_ITEM]->(b:TCA_DECISION_ITEM)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.item_key AS end, properties(r) AS props

// name: snapshot_rel_decided_as
MATCH (a:TCA_DECISION_ITEM)-[r:TCA_DECIDED_AS]->(b:TCA_HS_CODE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.item_key AS start, b.hs_code_key AS end, properties(r) AS props

// name: snapshot_rel_previously_as
MATCH (a:TCA_DECISION_ITEM)-[r:TCA_PREVIOUSLY_AS]->(b:TCA_HS_CODE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.item_key AS start, b.hs_code_key AS end, properties(r) AS props

// name: snapshot_rel_decided_in
MATCH (a:TCA_DECISION)-[r:TCA_DECIDED_IN]->(b:TCA_TERRITORY)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.territory_key AS end, properties(r) AS props

// name: snapshot_rel_evidenced_by
MATCH (a:TCA_DECISION)-[r:TCA_EVIDENCED_BY]->(b:TCA_LOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.location_key AS end, properties(r) AS props

// name: snapshot_rel_replaced_by
MATCH (a:TCA_DECISION)-[r:TCA_REPLACED_BY]->(b:TCA_DECISION)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.decision_id AS end, properties(r) AS props

// name: snapshot_rel_cites_rule
MATCH (a:TCA_DECISION)-[r:TCA_CITES_RULE]->(b:TCA_LOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.location_key AS end, properties(r) AS props

// name: snapshot_rel_cites_prior
MATCH (a:TCA_DECISION)-[r:TCA_CITES_PRIOR]->(b:TCA_PRIOR_REF)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.decision_id AS start, b.ref_key AS end, properties(r) AS props

// name: snapshot_rel_loc_of_doc
MATCH (a:TCA_LOC)-[r:TCA_OF_DOC]->(b:TCA_DOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.location_key AS start, b.doc_id AS end, properties(r) AS props

// name: snapshot_rel_page_of_doc
MATCH (a:TCA_PAGE)-[r:TCA_OF_DOC]->(b:TCA_DOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.page_key AS start, b.doc_id AS end, properties(r) AS props

// name: snapshot_rel_chunk_of_doc
MATCH (a:TCA_CHUNK)-[r:TCA_OF_DOC]->(b:TCA_DOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.chunk_id AS start, b.doc_id AS end, properties(r) AS props

// name: snapshot_rel_loc_on_page
MATCH (a:TCA_LOC)-[r:TCA_ON_PAGE]->(b:TCA_PAGE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.location_key AS start, b.page_key AS end, properties(r) AS props

// name: snapshot_rel_chunk_on_page
MATCH (a:TCA_CHUNK)-[r:TCA_ON_PAGE]->(b:TCA_PAGE)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.chunk_id AS start, b.page_key AS end, properties(r) AS props

// name: snapshot_rel_part_of
MATCH (a:TCA_LOC)-[r:TCA_PART_OF]->(b:TCA_LOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.location_key AS start, b.location_key AS end, properties(r) AS props

// name: snapshot_rel_chunk_starts_at
MATCH (a:TCA_CHUNK)-[r:TCA_CHUNK_STARTS_AT]->(b:TCA_LOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.chunk_id AS start, b.location_key AS end, properties(r) AS props

// name: snapshot_rel_chunk_ends_at
MATCH (a:TCA_CHUNK)-[r:TCA_CHUNK_ENDS_AT]->(b:TCA_LOC)
WHERE a.model_version = $model_version AND b.model_version = $model_version
RETURN a.chunk_id AS start, b.location_key AS end, properties(r) AS props

// name: live_totals
// 수입 요건(load_customs_confirm_graph)과 표준품명(load_standard_item_graph)의 라벨·관계는 이 모델이 아니라서 총 건수에서 뺀다
MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'TCA_') AND NOT n:TCA_CSTM_CFRM AND NOT n:TCA_STANDARD_ITEM WITH count(n) AS nodes
OPTIONAL MATCH (a)-[r]->(b) WHERE (any(l IN labels(a) WHERE l STARTS WITH 'TCA_') OR any(l IN labels(b) WHERE l STARTS WITH 'TCA_')) AND NOT type(r) IN ['TCA_REQUIRES_CONFIRM', 'TCA_HAS_STANDARD_ITEM']
RETURN nodes, count(r) AS relationships

// name: live_indexes
SHOW INDEXES YIELD name, type, state, populationPercent RETURN name, type, state, populationPercent

// name: live_constraints
SHOW CONSTRAINTS YIELD name RETURN name

// name: steam_nodes
MATCH (n) WHERE NOT any(l IN labels(n) WHERE l STARTS WITH 'TCA_')
RETURN elementId(n) AS id, labels(n) AS labels, properties(n) AS props

// name: steam_relationships
MATCH (a)-[r]->(b) WHERE NOT any(l IN labels(a) WHERE l STARTS WITH 'TCA_') AND NOT any(l IN labels(b) WHERE l STARTS WITH 'TCA_')
RETURN elementId(r) AS id, type(r) AS type, elementId(a) AS start, elementId(b) AS end, properties(r) AS props

// name: database_totals
MATCH (n) WITH count(n) AS nodes OPTIONAL MATCH ()-[r]->() RETURN nodes, count(r) AS relationships

// name: non_tca_totals
MATCH (n) WHERE NOT any(l IN labels(n) WHERE l STARTS WITH 'TCA_') WITH count(n) AS nodes
OPTIONAL MATCH (a)-[r]->(b) WHERE NOT any(l IN labels(a) WHERE l STARTS WITH 'TCA_') AND NOT any(l IN labels(b) WHERE l STARTS WITH 'TCA_')
RETURN nodes, count(r) AS relationships

// name: steam_totals
MATCH (n:SG_NODE) WITH count(n) AS nodes
OPTIONAL MATCH (:SG_NODE)-[r]->(:SG_NODE)
RETURN nodes, count(r) AS relationships

// name: tca_totals
MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'TCA_')
RETURN count(n) AS nodes, count(CASE WHEN n.model_version = $model_version THEN 1 END) AS current_model_nodes,
       count(CASE WHEN NOT 'TCA_NODE' IN labels(n) THEN 1 END) AS foreign_nodes

// name: crossing
MATCH (a)-[r]-(b) WHERE any(l IN labels(a) WHERE l STARTS WITH 'TCA_') <> any(l IN labels(b) WHERE l STARTS WITH 'TCA_')
RETURN count(r) AS total

// name: schema_names
SHOW CONSTRAINTS YIELD name, labelsOrTypes RETURN name, labelsOrTypes
