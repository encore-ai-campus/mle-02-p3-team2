// [시험] Neo4j Full-text 시험 인덱스 생성 (cjk 분석기). 노드·관계·속성·기존 인덱스(벡터 포함)는 바꾸지 않는다.
// 이름은 TCA_ 접두 + _CJK 접미로 기존 인덱스와 겹치지 않는다(2026-12-19 확인). IF NOT EXISTS 로 재실행해도 안전하다.
// 되돌리기: 03_proposed_fulltext_test_drop.cypher

CREATE FULLTEXT INDEX TCA_CHUNK_TEXT_CJK IF NOT EXISTS
FOR (c:TCA_CHUNK) ON EACH [c.chunk_body]
OPTIONS {indexConfig: {`fulltext.analyzer`: 'cjk', `fulltext.eventually_consistent`: false}};

CREATE FULLTEXT INDEX TCA_HS_CODE_NAME_CJK IF NOT EXISTS
FOR (h:TCA_HS_CODE) ON EACH [h.nm_ko, h.nm_en]
OPTIONS {indexConfig: {`fulltext.analyzer`: 'cjk', `fulltext.eventually_consistent`: false}};
