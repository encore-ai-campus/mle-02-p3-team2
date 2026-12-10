// 그래프 적재·확인 Cypher Mapper (호출 ID: load_graph.<name>)
// __LABEL__ / __TYPE__ 자리는 load_graph.py 의 고정 목록에 있는 이름으로만 바꾼다 (Cypher 는 라벨을 파라미터로 받지 않는다).
// MERGE 만 사용하므로 다시 실행해도 중복이 생기지 않는다. 삭제 문장은 없다.

// name: create_key_constraint
CREATE CONSTRAINT TC_NODE_KEY IF NOT EXISTS FOR (N:TC_NODE) REQUIRE N.KEY IS UNIQUE

// name: merge_nodes
UNWIND $ROWS AS ROW
MERGE (N:TC_NODE {KEY: ROW.key})
SET N:__LABEL__, N.NAME = ROW.name, N.CODE = ROW.code

// name: merge_relationships
UNWIND $ROWS AS ROW
MATCH (A:TC_NODE {KEY: ROW.source})
MATCH (B:TC_NODE {KEY: ROW.target})
MERGE (A)-[:__TYPE__]->(B)

// name: select_node_keys
MATCH (N:__LABEL__)
RETURN N.KEY AS KEY

// name: select_relationship_pairs
MATCH (A:TC_NODE)-[:__TYPE__]->(B:TC_NODE)
RETURN A.KEY AS SOURCE, B.KEY AS TARGET

// name: select_database_size
CALL { MATCH (N) RETURN count(N) AS NODES }
CALL { MATCH ()-[R]->() RETURN count(R) AS RELATIONSHIPS }
CALL { MATCH (N:TC_NODE) RETURN count(N) AS TRADE_NODES }
CALL { MATCH (:TC_NODE)-[R]->(:TC_NODE) RETURN count(R) AS TRADE_RELATIONSHIPS }
RETURN NODES, RELATIONSHIPS, TRADE_NODES, TRADE_RELATIONSHIPS
