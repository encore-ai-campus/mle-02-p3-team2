// Oracle -> Neo4j TCA_ 그래프 적재·대조 Cypher (호출 ID: load_tca_graph.<name>)
// TCA_ 라벨·관계만 만들고 읽는다. 삭제 문장은 없다. 모두 MERGE 라 다시 실행해도 늘지 않는다.
// load_batch: 처음 만든 실행의 식별자 (적재분 식별·복구용)

// name: constraint_tca_decision
CREATE CONSTRAINT TCA_DECISION_KEY IF NOT EXISTS FOR (n:TCA_DECISION) REQUIRE n.decision_id IS NODE KEY

// name: constraint_tca_decision_item
CREATE CONSTRAINT TCA_DECISION_ITEM_KEY IF NOT EXISTS FOR (n:TCA_DECISION_ITEM) REQUIRE n.item_key IS NODE KEY

// name: constraint_tca_hs_code
CREATE CONSTRAINT TCA_HS_CODE_KEY IF NOT EXISTS FOR (n:TCA_HS_CODE) REQUIRE n.hs_code_key IS NODE KEY

// name: constraint_tca_hs6
CREATE CONSTRAINT TCA_HS6_KEY IF NOT EXISTS FOR (n:TCA_HS6) REQUIRE n.hs6_code IS NODE KEY

// name: constraint_tca_rule
CREATE CONSTRAINT TCA_RULE_KEY IF NOT EXISTS FOR (n:TCA_RULE) REQUIRE n.location_key IS NODE KEY

// name: constraint_tca_prior_ref
CREATE CONSTRAINT TCA_PRIOR_REF_KEY IF NOT EXISTS FOR (n:TCA_PRIOR_REF) REQUIRE n.ref_key IS NODE KEY

// name: index_decision_entry
CREATE INDEX TCA_DECISION_ENTRY IF NOT EXISTS FOR (n:TCA_DECISION) ON (n.entry_no)

// name: index_hs_code
CREATE INDEX TCA_HS_CODE_CODE IF NOT EXISTS FOR (n:TCA_HS_CODE) ON (n.hs_code)

// name: node_decision
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_DECISION {decision_id: row.decision_id})
ON CREATE SET n.load_batch = $batch
SET n += row

// name: node_item
UNWIND $rows AS row
MERGE (i:TCA_NODE:TCA_DECISION_ITEM {item_key: row.item_key})
ON CREATE SET i.load_batch = $batch
SET i += row

// name: node_hs_code
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_HS_CODE {hs_code_key: row.hs_code_key})
ON CREATE SET n.load_batch = $batch
SET n += row

// name: node_hs6
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_HS6 {hs6_code: row.hs6_code})
ON CREATE SET n.load_batch = $batch

// name: node_rule
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_RULE {location_key: row.location_key})
ON CREATE SET n.load_batch = $batch
SET n += row

// name: node_prior_ref
UNWIND $rows AS row
MERGE (n:TCA_NODE:TCA_PRIOR_REF {ref_key: row.ref_key})
ON CREATE SET n.load_batch = $batch

// name: rel_has_item
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start}), (b:TCA_DECISION_ITEM {item_key: row.end})
MERGE (a)-[r:TCA_HAS_ITEM]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_decided_as
UNWIND $rows AS row
MATCH (a:TCA_DECISION_ITEM {item_key: row.start}), (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_DECIDED_AS]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_previously_as
UNWIND $rows AS row
MATCH (a:TCA_DECISION_ITEM {item_key: row.start}), (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_PREVIOUSLY_AS]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_item_in_hs6
UNWIND $rows AS row
MATCH (a:TCA_DECISION_ITEM {item_key: row.start}), (b:TCA_HS6 {hs6_code: row.end})
MERGE (a)-[r:TCA_IN_HS6]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_code_in_hs6
UNWIND $rows AS row
MATCH (a:TCA_HS_CODE {hs_code_key: row.start}), (b:TCA_HS6 {hs6_code: row.end})
MERGE (a)-[r:TCA_IN_HS6]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_parent_of
UNWIND $rows AS row
MATCH (a:TCA_HS_CODE {hs_code_key: row.start}), (b:TCA_HS_CODE {hs_code_key: row.end})
MERGE (a)-[r:TCA_PARENT_OF]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_part_of
UNWIND $rows AS row
MATCH (a:TCA_RULE {location_key: row.start}), (b:TCA_RULE {location_key: row.end})
MERGE (a)-[r:TCA_PART_OF]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_replaced_by
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start}), (b:TCA_DECISION {decision_id: row.end})
MERGE (a)-[r:TCA_REPLACED_BY]->(b)
ON CREATE SET r.load_batch = $batch

// name: rel_cites_rule
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start}), (b:TCA_RULE {location_key: row.end})
MERGE (a)-[r:TCA_CITES_RULE]->(b)
ON CREATE SET r.load_batch = $batch, r.derived_by = 'cited_rules'

// name: rel_cites_prior
UNWIND $rows AS row
MATCH (a:TCA_DECISION {decision_id: row.start}), (b:TCA_PRIOR_REF {ref_key: row.end})
MERGE (a)-[r:TCA_CITES_PRIOR]->(b)
ON CREATE SET r.load_batch = $batch, r.derived_by = 'prior_ref_no'

// name: keys_tca_decision
MATCH (n:TCA_DECISION) RETURN n.decision_id AS key, n.source_artifact_id AS source_artifact_id

// name: keys_tca_decision_item
MATCH (n:TCA_DECISION_ITEM) RETURN n.item_key AS key, n.source_artifact_id AS source_artifact_id

// name: keys_tca_hs_code
MATCH (n:TCA_HS_CODE) RETURN n.hs_code_key AS key, n.source_artifact_id AS source_artifact_id

// name: keys_tca_hs6
MATCH (n:TCA_HS6) RETURN n.hs6_code AS key, n.source_artifact_id AS source_artifact_id

// name: keys_tca_rule
MATCH (n:TCA_RULE) RETURN n.location_key AS key, n.source_artifact_id AS source_artifact_id

// name: keys_tca_prior_ref
MATCH (n:TCA_PRIOR_REF) RETURN n.ref_key AS key, n.source_artifact_id AS source_artifact_id

// name: relationship_keys
MATCH (a:TCA_NODE)-[r]->(b:TCA_NODE)
RETURN type(r) AS type, labels(a) AS start_labels, properties(a) AS start, labels(b) AS end_labels, properties(b) AS end

// name: crossing
MATCH (a:TCA_NODE)-[r]-(b) WHERE NOT b:TCA_NODE RETURN count(r) AS total

// name: database_totals
CALL () { MATCH (n) RETURN count(n) AS nodes }
CALL () { MATCH ()-[r]->() RETURN count(r) AS relationships }
RETURN nodes, relationships

// name: tca_totals
CALL () { MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'TCA_') RETURN count(n) AS nodes, count(CASE WHEN NOT n:TCA_NODE THEN 1 END) AS foreign_nodes }
RETURN nodes, foreign_nodes

// name: schema_names
SHOW CONSTRAINTS YIELD name, labelsOrTypes RETURN name, labelsOrTypes
