// Simple Project GraphRAG 게임 조회 Cypher mapper (호출 ID: game_repository.<name>)
//   모두 읽기 전용이다. $GAME_IDS 는 검색 대상 게임 ID 리스트다. 예: ["20261120_000001", ...]
//   파라미터, 반환 컬럼, 변수, 속성 이름은 대문자 규칙을 따른다. 문장 끝에는 세미콜론을 쓰지 않는다.

// name: select_games
// Cypher select_games: 검색 범위 게임의 ID 와 검색 본문 (BM25 검색 재료)
MATCH (N:SG_GAME)
WHERE N.GAME_ID IN $GAME_IDS AND N.SEARCH_TEXT IS NOT NULL
RETURN N.GAME_ID AS GAME_ID, N.SEARCH_TEXT AS SEARCH_TEXT
ORDER BY GAME_ID

// name: select_games_by_vector
// Cypher select_games_by_vector: 질문 벡터와 저장 벡터(SG_GAME.EMBEDDING)의 코사인 거리가 가까운 순 (벡터 인덱스 없이 전수 비교)
// Neo4j vector.similarity.cosine 은 (1 + cos) / 2 인 유사도(0~1)이고 Oracle VECTOR_DISTANCE(COSINE)는 1 - cos 인 거리(0~2)다.
// DISTANCE = 2.0 - 2.0 * 유사도 로 환산하면 두 값의 의미가 같고 같은 DISTANCE ASC 정렬을 쓸 수 있다.
MATCH (N:SG_GAME)
WHERE N.GAME_ID IN $GAME_IDS AND N.SEARCH_TEXT IS NOT NULL AND N.EMBEDDING IS NOT NULL
WITH N, 2.0 - 2.0 * vector.similarity.cosine(N.EMBEDDING, $QUERY_VECTOR) AS DISTANCE
RETURN N.GAME_ID AS GAME_ID, N.SEARCH_TEXT AS SEARCH_TEXT, DISTANCE
ORDER BY DISTANCE ASC, GAME_ID ASC
LIMIT $LIMIT_COUNT

// name: select_games_by_concept_vector
// Graph_Concept 검색: 질문과 가까운 상위 개념(전수 비교, 벡터 인덱스 없음) -> 매핑 -> 게임 순으로 관계를 따라가 게임 후보를 만든다.
//   게임 점수 CONCEPT_DISTANCE: 그 게임에 닿은 개념 중 가장 가까운 개념의 거리 (매핑·개념 개수는 점수에 쓰지 않는다).
//   같은 개념에서 닿은 게임은 거리가 같아 동점이며 GAME_ID 오름차순으로 정렬한다. $CONCEPT_LIMIT 은 상위 개념 개수다.
MATCH (C:SG_GAME_CONCEPT)
WHERE C.EMBEDDING IS NOT NULL
WITH C, 2.0 - 2.0 * vector.similarity.cosine(C.EMBEDDING, $QUERY_VECTOR) AS DISTANCE
ORDER BY DISTANCE ASC, C.GAME_CONCEPT_ID ASC
LIMIT $CONCEPT_LIMIT
MATCH (C)<-[:SG_MAPS_TO_CONCEPT]-(:SG_GAME_CONCEPT_MAPPING)<-[:SG_HAS_CONCEPT_MAPPING]-(G:SG_GAME)
WHERE G.GAME_ID IN $GAME_IDS AND G.SEARCH_TEXT IS NOT NULL
WITH G, min(DISTANCE) AS CONCEPT_DISTANCE
RETURN G.GAME_ID AS GAME_ID, G.SEARCH_TEXT AS SEARCH_TEXT, CONCEPT_DISTANCE
ORDER BY CONCEPT_DISTANCE ASC, GAME_ID ASC
LIMIT $LIMIT_COUNT

// name: select_concept_evidence_by_games
// 답변 근거 조회: 최종 게임에 연결된 개념과 매핑 근거문 (게임 순위는 바꾸지 않는다)
//   게임 -> SG_HAS_CONCEPT_MAPPING -> 매핑 -> SG_MAPS_TO_CONCEPT -> 개념 관계를 따라 읽는다.
//   DISTANCE: 질문과 개념의 코사인 거리로 질문과 가까운 개념부터 고르는 데 쓴다. 게임당 개수 제한은 파이썬에서 적용한다.
MATCH (G:SG_GAME)-[:SG_HAS_CONCEPT_MAPPING]->(M:SG_GAME_CONCEPT_MAPPING)-[:SG_MAPS_TO_CONCEPT]->(C:SG_GAME_CONCEPT)
WHERE G.GAME_ID IN $GAME_IDS AND C.EMBEDDING IS NOT NULL
RETURN G.GAME_ID AS GAME_ID, C.GAME_CONCEPT_ID AS GAME_CONCEPT_ID, C.CONCEPT_NAME AS CONCEPT_NAME,
       C.CONCEPT_TYPE AS CONCEPT_TYPE, M.GAME_CONCEPT_MAPPING_ID AS GAME_CONCEPT_MAPPING_ID,
       M.EVIDENCE_SOURCE AS EVIDENCE_SOURCE, M.EVIDENCE_TEXT AS EVIDENCE_TEXT,
       2.0 - 2.0 * vector.similarity.cosine(C.EMBEDDING, $QUERY_VECTOR) AS DISTANCE
ORDER BY GAME_ID ASC, DISTANCE ASC, GAME_CONCEPT_ID ASC, GAME_CONCEPT_MAPPING_ID ASC

// name: select_all_game_ids
// Cypher select_all_game_ids: 서비스 검색 범위(search_scope="service") = 검색 본문이 있는 SG_GAME 전체의 게임 ID
// 평가 범위(골든 manifest 200개)와 달리 방식 A·B 가 나중에 추가한 게임도 포함한다. 읽기 전용이며 파라미터가 없다.
MATCH (N:SG_GAME)
WHERE N.SEARCH_TEXT IS NOT NULL
RETURN N.GAME_ID AS GAME_ID
ORDER BY GAME_ID

// name: select_game_names
// Multi-hop 의 기준 게임 식별: 질문과 대조할 검색 범위의 게임 이름
MATCH (N:SG_GAME)
WHERE N.GAME_ID IN $GAME_IDS
RETURN N.GAME_ID AS GAME_ID, N.NAME AS NAME, N.KOR_NAME AS KOR_NAME
ORDER BY GAME_ID

// name: select_games_by_multihop
// Multi-hop: 기준 게임($SEED_IDS) -> 개념 -> 그 개념을 가진 범위 안의 다른 게임. 연결 경로를 함께 반환한다.
//   정렬: 공유 개념 수 -> 희소성 점수(1/DEGREE 의 합, 적은 게임이 가진 개념일수록 큼) -> 게임 ID.
//   DEGREE 는 개념에 연결된 매핑 수다. 관계 수가 고정된 패턴이라 탐색 깊이가 늘어나지 않는다.
MATCH (S:SG_GAME)-[:SG_HAS_CONCEPT_MAPPING]->(:SG_GAME_CONCEPT_MAPPING)-[:SG_MAPS_TO_CONCEPT]->(C:SG_GAME_CONCEPT)
WHERE S.GAME_ID IN $SEED_IDS
MATCH (C)<-[:SG_MAPS_TO_CONCEPT]-(M:SG_GAME_CONCEPT_MAPPING)<-[:SG_HAS_CONCEPT_MAPPING]-(T:SG_GAME)
WHERE T.GAME_ID IN $GAME_IDS AND NOT T.GAME_ID IN $SEED_IDS AND T.SEARCH_TEXT IS NOT NULL
WITH S, C, T, M ORDER BY S.GAME_ID, M.GAME_CONCEPT_MAPPING_ID
WITH T, C, collect(DISTINCT S.NAME) AS SEEDS, head(collect(M.EVIDENCE_TEXT)) AS EVIDENCE
WITH T, C, SEEDS, EVIDENCE, COUNT { (C)<-[:SG_MAPS_TO_CONCEPT]-() } AS DEGREE
ORDER BY T.GAME_ID, DEGREE, C.GAME_CONCEPT_ID
WITH T, count(C) AS SHARED, sum(1.0 / DEGREE) AS SCORE,
     collect({seeds: SEEDS, concept: C.CONCEPT_NAME, evidence: EVIDENCE}) AS PATHS
RETURN T.GAME_ID AS GAME_ID, T.SEARCH_TEXT AS SEARCH_TEXT, SHARED, PATHS[..$PATH_LIMIT] AS PATHS
ORDER BY SHARED DESC, SCORE DESC, GAME_ID ASC
LIMIT $LIMIT_COUNT
