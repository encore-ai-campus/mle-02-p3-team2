// 공유 그래프 대조 Cypher Mapper (호출 ID: verify_graph.<name>)
// 읽기 문장만 있다. __LABEL__ / __TYPE__ 자리는 verify_graph.py 의 고정 목록에 있는 이름으로만 바꾼다.

// name: select_node_keys
MATCH (N:__LABEL__)
RETURN N.KEY AS KEY

// name: select_relationship_pairs
MATCH (A:TC_NODE)-[:__TYPE__]->(B:TC_NODE)
RETURN A.KEY AS SOURCE, B.KEY AS TARGET
