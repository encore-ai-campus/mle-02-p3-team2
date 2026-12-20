// simple_project_graph · select_search_bundle · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행: 1행: chunks 24건, decisions 5건(연번 563, 1, 3, 6, 12))
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. Neo4j Browser·cypher-shell 등 읽기 전용 세션에서 실행한다.

// ============================================================================
// 조회명 : select_search_bundle (복사 실행용)
// 값     : $vector = 저장 청크 20261211_000001:1 의 임베딩 (질문 벡터 대신)
//          $case_keyword_ids = ['20261211_000001:1', '20261211_000001:3'], $rule_keyword_ids = [] (BM25 순위 예시)
//          $case_artifact_ids = ['20261211_000017'], $rule_artifact_ids = ['20261211_000018']
//          $entries = [563], $artifact_ids = ['20261211_000017']
//          $candidate_count = 1000, $search_count = 20, $rrf_c = 60, $fused_count = 12, $max_cases = 5 (설정 상수)
// 구분   : 복사 실행용. 2026-12-20 읽기 전용 재현 실행에서 실행했다(결과 요약은 첫 줄). 읽기 전용 세션에서 실행할 것
// ============================================================================
MATCH (q:TCA_CHUNK {chunk_id: '20261211_000001:1'})                             // 질문 벡터 대신 쓸 저장 청크
WITH q.embedding AS query_vector
CALL (query_vector) {
    // VECTOR_SEARCH: [select_fused_chunks 와 같은 계산] 인덱스 후보 중 허용 원천만, 종류별 점수 순위
    CALL db.index.vector.queryNodes('TCA_CHUNK_EMBEDDING', 1000, query_vector) YIELD node, score
    MATCH (node)-[:TCA_OF_DOC]->(d:TCA_DOC)
    MATCH (node)-[:TCA_CHUNK_STARTS_AT]->(f:TCA_LOC)
    WHERE (d.doc_kind = 'CLASSIFICATION_DECISION' AND f.source_artifact_id IN ['20261211_000017'])
       OR (d.doc_kind = 'CLASSIFICATION_RULE' AND f.source_artifact_id IN ['20261211_000018'])
    WITH d.doc_kind AS document_kind, node.chunk_id AS chunk_id, score
    ORDER BY document_kind, score DESC, chunk_id
    WITH document_kind, collect({chunk_id: chunk_id, score: score})[0..20] AS ranked
    UNWIND range(0, size(ranked) - 1) AS i
    RETURN document_kind, ranked[i].chunk_id AS chunk_id, i + 1 AS vector_rank, 2.0 * ranked[i].score - 1.0 AS similarity, null AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: [개별 문장과 같은 계산] 결정 사례의 BM25 순위
    UNWIND range(0, size(['20261211_000001:1', '20261211_000001:3']) - 1) AS i
    RETURN 'CLASSIFICATION_DECISION' AS document_kind, ['20261211_000001:1', '20261211_000001:3'][i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
    UNION ALL
    // KEYWORD_SEARCH: [개별 문장과 같은 계산] 해석 규정의 BM25 순위
    UNWIND range(0, size([]) - 1) AS i
    RETURN 'CLASSIFICATION_RULE' AS document_kind, [][i] AS chunk_id, null AS vector_rank, null AS similarity, i + 1 AS keyword_rank
}
// RRF_RANKING: [개별 문장과 같은 계산]
WITH document_kind, chunk_id, max(vector_rank) AS vector_rank, max(keyword_rank) AS keyword_rank, max(similarity) AS similarity
WITH document_kind, chunk_id, vector_rank, keyword_rank, similarity,
     CASE WHEN vector_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat(60) + vector_rank) END
   + CASE WHEN keyword_rank IS NULL THEN 0.0 ELSE 1.0 / (toFloat(60) + keyword_rank) END AS rrf_score
ORDER BY document_kind, rrf_score DESC, chunk_id
// TOP_CANDIDATES: [개별 문장과 같은 계산] 종류별 상위 12 건과 최종 순위. 여기서 한 행의 목록(chunks)으로 모은다
WITH document_kind, collect({chunk_id: chunk_id, vector_rank: vector_rank, keyword_rank: keyword_rank,
                             similarity: similarity, rrf_score: rrf_score})[0..12] AS top
UNWIND range(0, size(top) - 1) AS i
WITH document_kind, top[i] AS h, i + 1 AS final_rank
ORDER BY document_kind, final_rank
WITH collect({document_kind: document_kind, chunk_id: h.chunk_id, vector_rank: h.vector_rank, keyword_rank: h.keyword_rank,
              similarity: h.similarity, rrf_score: h.rrf_score, final_rank: final_rank}) AS chunks
// CASE_PICK: [묶음에서 DB 로 옮김] 연번 결정(1그룹) 다음 검색 결정(2그룹), 중복 제거, 앞에서 5 건 (현재 Python case_documents)
CALL (chunks) {
    CALL (chunks) {
        // 1그룹: 질문에 적힌 연번의 결정 (조건은 select_decision_ids_by_entry 와 같음)
        MATCH (d:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
        WHERE d.notice_entry_no IN [563] AND l.source_artifact_id IN ['20261211_000017']
        RETURN d.decision_id AS decision_id, 1 AS pick_group, d.notice_entry_no AS pick_key
        UNION ALL
        // 2그룹: 상위 사례 청크가 속한 결정 (select_chunks 의 최상위 단위 u · 결정 e 연결과 같은 조건)
        UNWIND chunks AS h
        WITH h WHERE h.document_kind = 'CLASSIFICATION_DECISION'
        MATCH (c:TCA_CHUNK {chunk_id: h.chunk_id})
        MATCH (u:TCA_LOC {doc_id: c.doc_id})
        WHERE u.loc_kind IN ['SECTION', 'ARTICLE'] AND u.parent_loc_no IS NULL
          AND c.start_offset >= u.start_offset AND c.start_offset < u.end_offset
        MATCH (e:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(u)
        RETURN e.decision_id AS decision_id, 2 AS pick_group, h.final_rank AS pick_key
    }
    WITH decision_id, min(pick_group * 100000 + pick_key) AS pick_sort          // 같은 결정은 앞 그룹·앞 순서 하나만
    ORDER BY pick_sort, decision_id
    RETURN collect(decision_id)[0..5] AS picked                         // 결과가 없어도 빈 목록 한 행
}
// DECISION_READ: [키·조건은 select_decisions 와 같음] 고른 결정의 원문과 번호 항목
CALL (picked) {
    UNWIND range(0, size(picked) - 1) AS k
    MATCH (d:TCA_DECISION {decision_id: picked[k]})-[:TCA_EVIDENCED_BY]->(l:TCA_LOC)
    WHERE l.source_artifact_id IN ['20261211_000017']
    MATCH (d)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    MATCH (doc:TCA_DOC {doc_id: l.doc_id})
    CALL (d) {
        MATCH (d)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM)
        WITH i ORDER BY i.item_no
        RETURN collect({code_role_code: i.cd_role_cd, hs_code_raw: i.hs_cd_raw, hs6_code: i.hs6_cd, current_match_code: i.current_match_cd}) AS items
    }
    WITH k, d, l, s, doc, items ORDER BY k
    RETURN collect({pick_order: k + 1, classification_decision_id: d.decision_id, notice_entry_no: d.notice_entry_no,
                    item_name: d.item_nm, decision_ref_no: d.dcsn_ref_no, published_on: d.published_on,
                    meeting_label: d.meeting_label, agency_name: d.agency_nm, decision_status_code: d.dcsn_status_cd,
                    status_changed_on: d.status_changed_on, successor_entry_raw: d.successor_entry_raw,
                    heading_result_code: d.heading_result_cd, review_state: d.review_state,
                    goods_description: d.goods_desc, decision_reason: d.dcsn_reason,
                    source_locator: l.source_locator, location_body: substring(l.body, 0, 32000),
                    source_key: s.source_key, canonical_url: doc.canonical_url, items: items}) AS decisions
}
RETURN chunks, decisions
