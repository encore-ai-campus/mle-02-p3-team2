-- Simple Project 게임 조회 SQL Mapper (PostgreSQL, 호출 ID: game_repository.<name>)
-- 접속 URL 은 .env 의 DB_URL 이며 스키마를 명시한다. 조회(SELECT)만 있다.
-- :game_ids 는 검색 대상 게임 ID 배열(text[])이다.

-- name: select_games
SELECT game_id, search_text
FROM steam_game_recommender.game
WHERE game_id = ANY(CAST(:game_ids AS text[]))
  AND search_text IS NOT NULL AND search_text <> ''
ORDER BY game_id

-- name: select_games_by_keywords
WITH keyword_counts AS (
    SELECT g.game_id, COUNT(DISTINCT LOWER(token.word)) AS keyword_score
    FROM steam_game_recommender.game g
    CROSS JOIN UNNEST(CAST(:keywords AS text[])) AS token(word)
    WHERE g.game_id = ANY(CAST(:game_ids AS text[]))
      AND STRPOS(LOWER(g.search_text), LOWER(token.word)) > 0
    GROUP BY g.game_id
)
SELECT g.game_id, g.search_text, k.keyword_score
FROM keyword_counts k JOIN steam_game_recommender.game g ON g.game_id = k.game_id
ORDER BY k.keyword_score DESC, g.game_id ASC
LIMIT :limit_count

-- name: select_games_by_vector
-- pgvector 코사인 거리 연산자(<=>). 벡터 인덱스 없이 정확 검색한다.
SELECT g.game_id, g.search_text,
       g.embedding <=> CAST(:query_vector_json AS vector) AS distance
FROM steam_game_recommender.game g
WHERE g.game_id = ANY(CAST(:game_ids AS text[]))
  AND g.search_text IS NOT NULL AND g.search_text <> ''
  AND g.embedding IS NOT NULL
ORDER BY distance ASC, g.game_id ASC
LIMIT :limit_count
