// [시험] 시험 인덱스 확인 (읽기 전용)
SHOW INDEXES YIELD name, type, state, populationPercent, labelsOrTypes, properties
WHERE name IN ['TCA_CHUNK_TEXT_CJK', 'TCA_HS_CODE_NAME_CJK']
RETURN name, type, state, populationPercent, labelsOrTypes, properties;

CALL db.index.fulltext.queryNodes('TCA_CHUNK_TEXT_CJK', '냉각 팬', {limit: 5}) YIELD node, score
RETURN node.chunk_id AS chunk_id, score;

// 원본 불변: TCA_NODE 노드 86,064 / 관계 258,915
MATCH (n:TCA_NODE) RETURN count(n) AS nodes;
MATCH (:TCA_NODE)-[r]->(:TCA_NODE) RETURN count(r) AS relationships;
