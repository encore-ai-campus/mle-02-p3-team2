// game_graph_repository Cypher mapper
//   파일 이름이 namespace 이며 "game_graph_repository.문장이름"으로 호출한다.
//   스팀 SG_ 그래프 전용이다. 쓰기·삭제 문장은 모든 노드 라벨과 관계 Type 을 SG_ 로 명시한다.
//   파라미터 이름, 반환 컬럼 이름, 변수, 속성은 대문자 언더스코어 규칙을 따른다 (Neo4j 는 대소문자를 구분한다).
//   문장 끝에는 세미콜론을 쓰지 않는다.

// name: select_database_name
// 접속한 Neo4j 데이터베이스 이름
CALL db.info() YIELD name
RETURN name AS DATABASE_NAME

// name: select_kernel_edition
// NODE KEY 제약은 enterprise 에디션이 필요하다
CALL dbms.components() YIELD name, edition
WHERE name = 'Neo4j Kernel'
RETURN edition AS EDITION

// name: select_constraints
// 이미 있는 제약조건 목록 (SG_ 제약 존재 여부 확인용)
SHOW CONSTRAINTS YIELD name, type, labelsOrTypes, properties
RETURN name AS NAME, type AS TYPE, labelsOrTypes AS LABELS, properties AS PROPERTIES

// name: select_totals
// 데이터베이스 전체 노드·관계 수 (용량 확인용)
MATCH (N)
WITH count(N) AS NODE_TOTAL
MATCH ()-[R]->()
RETURN NODE_TOTAL, count(R) AS RELATIONSHIP_TOTAL

// name: select_label_counts
// 라벨별 노드 수 (SG_ 외 다른 프로젝트 데이터의 적재 전후 비교용)
MATCH (N)
UNWIND labels(N) AS LABEL
RETURN LABEL, count(*) AS NODE_COUNT
ORDER BY LABEL

// name: select_relationship_type_counts
// 관계 Type별 건수 (SG_ 외 다른 프로젝트 데이터의 적재 전후 비교용)
MATCH ()-[R]->()
RETURN type(R) AS RELATIONSHIP_TYPE, count(*) AS RELATIONSHIP_COUNT
ORDER BY RELATIONSHIP_TYPE

// name: select_sg_property_count
// SG_NODE 노드 수와 저장된 속성 값 총수 (NULL 은 속성이 없으므로 비NULL 값의 수)
MATCH (N:SG_NODE)
RETURN count(N) AS NODE_COUNT, sum(size(keys(N))) AS PROPERTY_COUNT

// name: select_sg_embedding_stats
// EMBEDDING 속성을 가진 SG_ 노드 수와 차원 범위
MATCH (N:SG_NODE)
WHERE N.EMBEDDING IS NOT NULL
RETURN count(N) AS EMBEDDING_COUNT, min(size(N.EMBEDDING)) AS MIN_DIMENSION, max(size(N.EMBEDDING)) AS MAX_DIMENSION

// name: select_sg_label_issues
// SG_NODE 노드가 업무 라벨을 정확히 하나만 갖는지, SG_ 가 아닌 라벨이 섞이지 않았는지 확인
MATCH (N:SG_NODE)
WHERE any(L IN labels(N) WHERE NOT L STARTS WITH 'SG_')
   OR size([L IN labels(N) WHERE L <> 'SG_NODE']) <> 1
RETURN count(N) AS ISSUE_COUNT

// name: select_sg_unmarked_nodes
// 업무 라벨은 있으나 공통 라벨 SG_NODE 가 없는 노드 수
MATCH (N)
WHERE NOT N:SG_NODE
  AND (N:SG_GAME OR N:SG_GAME_CONCEPT OR N:SG_GAME_CONCEPT_MAPPING OR N:SG_GAME_REVIEW)
RETURN count(N) AS ISSUE_COUNT

// name: select_sg_external_relationships
// SG_ 노드와 SG_ 가 아닌 노드를 잇는 관계 수 (0 이어야 한다)
MATCH (A:SG_NODE)-[R]-(B)
WHERE NOT B:SG_NODE
RETURN count(DISTINCT R) AS RELATIONSHIP_COUNT

// name: select_sg_orphans
// 부모 관계가 없는 자식 노드 수 (관계 Type별, 0 이어야 한다)
MATCH (N:SG_GAME_REVIEW)
WHERE NOT (:SG_GAME)-[:SG_HAS_REVIEW]->(N)
RETURN 'SG_HAS_REVIEW' AS RELATIONSHIP_TYPE, count(N) AS ORPHAN_COUNT
UNION ALL
MATCH (N:SG_GAME_CONCEPT_MAPPING)
WHERE NOT (:SG_GAME)-[:SG_HAS_CONCEPT_MAPPING]->(N)
RETURN 'SG_HAS_CONCEPT_MAPPING' AS RELATIONSHIP_TYPE, count(N) AS ORPHAN_COUNT
UNION ALL
MATCH (N:SG_GAME_CONCEPT_MAPPING)
WHERE NOT (N)-[:SG_MAPS_TO_CONCEPT]->(:SG_GAME_CONCEPT)
RETURN 'SG_MAPS_TO_CONCEPT' AS RELATIONSHIP_TYPE, count(N) AS ORPHAN_COUNT

// name: create_game_constraint
CREATE CONSTRAINT SG_PK_GAME IF NOT EXISTS
FOR (N:SG_GAME) REQUIRE N.GAME_ID IS NODE KEY

// name: create_game_concept_constraint
CREATE CONSTRAINT SG_PK_GAME_CONCEPT IF NOT EXISTS
FOR (N:SG_GAME_CONCEPT) REQUIRE N.GAME_CONCEPT_ID IS NODE KEY

// name: create_game_concept_mapping_constraint
CREATE CONSTRAINT SG_PK_GAME_CONCEPT_MAPPING IF NOT EXISTS
FOR (N:SG_GAME_CONCEPT_MAPPING) REQUIRE (N.GAME_CONCEPT_MAPPING_ID, N.GAME_ID, N.GAME_CONCEPT_ID) IS NODE KEY

// name: create_game_review_constraint
CREATE CONSTRAINT SG_PK_GAME_REVIEW IF NOT EXISTS
FOR (N:SG_GAME_REVIEW) REQUIRE (N.GAME_ID, N.GAME_REVIEW_ID) IS NODE KEY

// name: select_game_keys
// SG_GAME 노드 PK 전체 (원천에 없는 노드 확인용)
MATCH (N:SG_GAME)
RETURN N.GAME_ID AS GAME_ID
ORDER BY GAME_ID

// name: select_game_concept_keys
MATCH (N:SG_GAME_CONCEPT)
RETURN N.GAME_CONCEPT_ID AS GAME_CONCEPT_ID
ORDER BY GAME_CONCEPT_ID

// name: select_game_concept_mapping_keys
MATCH (N:SG_GAME_CONCEPT_MAPPING)
RETURN N.GAME_CONCEPT_MAPPING_ID AS GAME_CONCEPT_MAPPING_ID, N.GAME_ID AS GAME_ID, N.GAME_CONCEPT_ID AS GAME_CONCEPT_ID
ORDER BY GAME_CONCEPT_MAPPING_ID, GAME_ID, GAME_CONCEPT_ID

// name: select_game_review_keys
MATCH (N:SG_GAME_REVIEW)
RETURN N.GAME_ID AS GAME_ID, N.GAME_REVIEW_ID AS GAME_REVIEW_ID
ORDER BY GAME_ID, GAME_REVIEW_ID

// name: select_game_nodes
// PK 로 SG_GAME 노드를 찾아 저장된 속성과 라벨을 반환 ($ROWS: [{GAME_ID}, ...])
UNWIND $ROWS AS ROW
MATCH (N:SG_GAME {GAME_ID: ROW.GAME_ID})
RETURN properties(N) AS PROPS, labels(N) AS LABELS

// name: select_game_concept_nodes
UNWIND $ROWS AS ROW
MATCH (N:SG_GAME_CONCEPT {GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
RETURN properties(N) AS PROPS, labels(N) AS LABELS

// name: select_game_concept_mapping_nodes
UNWIND $ROWS AS ROW
MATCH (N:SG_GAME_CONCEPT_MAPPING {GAME_CONCEPT_MAPPING_ID: ROW.GAME_CONCEPT_MAPPING_ID, GAME_ID: ROW.GAME_ID, GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
RETURN properties(N) AS PROPS, labels(N) AS LABELS

// name: select_game_review_nodes
UNWIND $ROWS AS ROW
MATCH (N:SG_GAME_REVIEW {GAME_ID: ROW.GAME_ID, GAME_REVIEW_ID: ROW.GAME_REVIEW_ID})
RETURN properties(N) AS PROPS, labels(N) AS LABELS

// name: merge_game
// PK 로 노드를 찾거나 만들고 공통 라벨을 붙인 뒤 달라진 속성만 쓴다 ($ROWS: [{GAME_ID, PROPS: {...}}, ...])
// PROPS 값이 NULL 이면 SET += 가 그 속성을 제거한다.
UNWIND $ROWS AS ROW
MERGE (N:SG_GAME {GAME_ID: ROW.GAME_ID})
SET N:SG_NODE
SET N += ROW.PROPS
RETURN count(N) AS NODE_COUNT

// name: merge_game_concept
UNWIND $ROWS AS ROW
MERGE (N:SG_GAME_CONCEPT {GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
SET N:SG_NODE
SET N += ROW.PROPS
RETURN count(N) AS NODE_COUNT

// name: merge_game_concept_mapping
UNWIND $ROWS AS ROW
MERGE (N:SG_GAME_CONCEPT_MAPPING {GAME_CONCEPT_MAPPING_ID: ROW.GAME_CONCEPT_MAPPING_ID, GAME_ID: ROW.GAME_ID, GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
SET N:SG_NODE
SET N += ROW.PROPS
RETURN count(N) AS NODE_COUNT

// name: merge_game_review
UNWIND $ROWS AS ROW
MERGE (N:SG_GAME_REVIEW {GAME_ID: ROW.GAME_ID, GAME_REVIEW_ID: ROW.GAME_REVIEW_ID})
SET N:SG_NODE
SET N += ROW.PROPS
RETURN count(N) AS NODE_COUNT

// name: select_game_has_review
// 자식 PK 와 부모 PK 값 (PARENT_KEY) 로 이미 있는 SG_HAS_REVIEW 관계를 반환
MATCH (A:SG_GAME)-[R:SG_HAS_REVIEW]->(B:SG_GAME_REVIEW)
RETURN B.GAME_ID AS GAME_ID, B.GAME_REVIEW_ID AS GAME_REVIEW_ID, A.GAME_ID AS PARENT_KEY

// name: select_game_has_concept_mapping
MATCH (A:SG_GAME)-[R:SG_HAS_CONCEPT_MAPPING]->(B:SG_GAME_CONCEPT_MAPPING)
RETURN B.GAME_CONCEPT_MAPPING_ID AS GAME_CONCEPT_MAPPING_ID, B.GAME_ID AS GAME_ID, B.GAME_CONCEPT_ID AS GAME_CONCEPT_ID, A.GAME_ID AS PARENT_KEY

// name: select_mapping_maps_to_concept
MATCH (B:SG_GAME_CONCEPT_MAPPING)-[R:SG_MAPS_TO_CONCEPT]->(A:SG_GAME_CONCEPT)
RETURN B.GAME_CONCEPT_MAPPING_ID AS GAME_CONCEPT_MAPPING_ID, B.GAME_ID AS GAME_ID, B.GAME_CONCEPT_ID AS GAME_CONCEPT_ID, A.GAME_CONCEPT_ID AS PARENT_KEY

// name: merge_game_has_review
// 양쪽 노드가 모두 있을 때만 관계를 만든다. 반환 건수가 입력 행 수보다 적으면 끝점이 없는 행이 있다는 뜻이다.
UNWIND $ROWS AS ROW
MATCH (A:SG_GAME {GAME_ID: ROW.GAME_ID})
MATCH (B:SG_GAME_REVIEW {GAME_ID: ROW.GAME_ID, GAME_REVIEW_ID: ROW.GAME_REVIEW_ID})
MERGE (A)-[R:SG_HAS_REVIEW]->(B)
RETURN count(R) AS RELATIONSHIP_COUNT

// name: merge_game_has_concept_mapping
UNWIND $ROWS AS ROW
MATCH (A:SG_GAME {GAME_ID: ROW.GAME_ID})
MATCH (B:SG_GAME_CONCEPT_MAPPING {GAME_CONCEPT_MAPPING_ID: ROW.GAME_CONCEPT_MAPPING_ID, GAME_ID: ROW.GAME_ID, GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
MERGE (A)-[R:SG_HAS_CONCEPT_MAPPING]->(B)
RETURN count(R) AS RELATIONSHIP_COUNT

// name: merge_mapping_maps_to_concept
UNWIND $ROWS AS ROW
MATCH (A:SG_GAME_CONCEPT_MAPPING {GAME_CONCEPT_MAPPING_ID: ROW.GAME_CONCEPT_MAPPING_ID, GAME_ID: ROW.GAME_ID, GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
MATCH (B:SG_GAME_CONCEPT {GAME_CONCEPT_ID: ROW.GAME_CONCEPT_ID})
MERGE (A)-[R:SG_MAPS_TO_CONCEPT]->(B)
RETURN count(R) AS RELATIONSHIP_COUNT

// name: delete_sg_relationships
// 재구축 전용: 스팀 관계 Type 3종만 지운다. SG_NODE 끼리의 관계로 한정하고 DETACH 를 쓰지 않는다.
MATCH (:SG_NODE)-[R:SG_HAS_REVIEW|SG_HAS_CONCEPT_MAPPING|SG_MAPS_TO_CONCEPT]->(:SG_NODE)
WITH R LIMIT $BATCH_SIZE
DELETE R
RETURN count(R) AS DELETED_COUNT

// name: delete_sg_nodes
// 재구축 전용: SG_ 라벨만 가진 노드를 지운다. DETACH 없이 DELETE 하므로 관계가 남아 있으면 오류로 중단된다.
MATCH (N:SG_NODE)
WHERE all(L IN labels(N) WHERE L STARTS WITH 'SG_')
WITH N LIMIT $BATCH_SIZE
DELETE N
RETURN count(N) AS DELETED_COUNT
