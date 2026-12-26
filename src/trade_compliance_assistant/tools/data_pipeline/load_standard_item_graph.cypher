// 표준품명·규격 적재·대조·복구 Cypher (호출 ID: load_standard_item_graph.<name>)
// 적재는 MERGE·SET 이라 다시 실행해도 늘지 않는다. HS 번호 노드는 MATCH 만 하고 속성도 바꾸지 않는다.
// 지우는 문장은 rollback 하나이며, 이 도구가 만든 라벨과 지정한 적재 배치의 노드만 지운다.

// name: constraint_item
CREATE CONSTRAINT TCA_STANDARD_ITEM_KEY IF NOT EXISTS FOR (n:TCA_STANDARD_ITEM) REQUIRE n.item_key IS NODE KEY

// name: found_hs
UNWIND $keys AS key
MATCH (h:TCA_HS_CODE {hs_code_key: key})
RETURN h.hs_code_key AS key

// name: node_item
UNWIND $rows AS row
MERGE (n:TCA_STANDARD_ITEM {item_key: row.props.item_key})
SET n += row.props, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: rel_item
UNWIND $rows AS row
MATCH (h:TCA_HS_CODE {hs_code_key: row.hs_code_key})
MATCH (n:TCA_STANDARD_ITEM {item_key: row.props.item_key})
MERGE (h)-[q:TCA_HAS_STANDARD_ITEM]->(n)
SET q.model_version = $model_version, q.load_batch = coalesce(q.load_batch, $batch)

// name: live_items
MATCH (n:TCA_STANDARD_ITEM)
OPTIONAL MATCH (h:TCA_HS_CODE)-[:TCA_HAS_STANDARD_ITEM]->(n)
RETURN properties(n) AS props, collect(h.hs_code_key) AS hs_keys

// name: node_counts
MATCH (n) RETURN labels(n) AS labels, count(*) AS n

// name: relationship_counts
MATCH ()-[r]->() RETURN type(r) AS type, count(r) AS n

// name: batch_nodes
MATCH (n:TCA_STANDARD_ITEM {load_batch: $batch}) RETURN count(n) AS n

// name: rollback
MATCH (n:TCA_STANDARD_ITEM {load_batch: $batch}) DETACH DELETE n
