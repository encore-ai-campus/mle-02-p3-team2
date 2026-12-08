--=========================================================
-- game_graph_source_repository SQL mapper (PostgreSQL)
--   파일 이름이 namespace 이며 "game_graph_source_repository.문장이름"으로 호출한다.
--   Neo4j SG_ 그래프로 옮길 steam_game_recommender 원천 4개 테이블을 PK 순서로 전체 조회한다 (SELECT 만 있다).
--   jsonb 컬럼은 문자열(::text)로 받는다. 기존 테이블에는 SEARCH_TEXT_HASH, EMBEDDING_UPDATED_AT 컬럼이 없다.
--=========================================================

-- name: select_game
-- game 전체 컬럼 (35개)
SELECT game_id, appid, name, description, search_text,
       genres::text AS genres,
       platforms::text AS platforms,
       developers::text AS developers,
       release_date_raw, release_coming_soon, minimum_requirements, is_free, price_currency,
       initial_price_minor, final_price_minor, discount_percent, total_positive, total_negative,
       total_reviews, positive_rate, review_score, review_score_desc, store_url, source_url,
       collected_at, create_date, create_user_id, update_date, update_user_id,
       categories::text AS categories,
       detailed_description, supported_languages,
       publishers::text AS publishers,
       kor_name, embedding
FROM steam_game_recommender.game
ORDER BY game_id

-- name: select_game_concept
-- game_concept 전체 컬럼 (10개)
SELECT game_concept_id, concept_type, concept_name, description, search_text,
       create_date, create_user_id, update_date, update_user_id, embedding
FROM steam_game_recommender.game_concept
ORDER BY game_concept_id

-- name: select_game_concept_mapping
-- game_concept_mapping 전체 컬럼 (9개)
SELECT game_concept_mapping_id, game_id, game_concept_id, evidence_source, evidence_text,
       create_date, create_user_id, update_date, update_user_id
FROM steam_game_recommender.game_concept_mapping
ORDER BY game_concept_mapping_id, game_id, game_concept_id

-- name: select_game_review
-- game_review 전체 컬럼 (17개)
SELECT game_id, game_review_id, recommendationid, review, search_text, voted_up, language,
       votes_up, playtime_at_review_minutes, created_at, source_url, collected_at,
       create_date, create_user_id, update_date, update_user_id, embedding
FROM steam_game_recommender.game_review
ORDER BY game_id, game_review_id
