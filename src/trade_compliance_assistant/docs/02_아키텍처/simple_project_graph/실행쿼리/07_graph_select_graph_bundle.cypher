// simple_project_graph · select_graph_bundle · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행: 1행: traces same_hs6 5경로(연번 577, 578, 579, 564, 418), decisions 4건(577, 578, 579, 564))
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. Neo4j Browser·cypher-shell 등 읽기 전용 세션에서 실행한다.

// ============================================================================
// 조회명 : select_graph_bundle (복사 실행용)
// 값     : $traversals = ['same_hs6'] (대표 질문 2: 연번 563 과 같은 HS6 로 결정된 다른 사례)
//          $entries = [563], $rule_entries = [563], $locators = [], $codes = [] (same_hs6 만 실행)
//          $decision_sources = ['20261211_000017'], $rule_sources = ['20261211_000018'], $code_sources = HS 코드 원천 4개
//          $allowed_ids = 위 원천 합집합, $have_entries = [563] (연번 563 은 묶음 B 에서 이미 읽음)
//          $artifact_ids = ['20261211_000017'], $limit = 10, $max_graph_cases = 4 (설정 상수)
// 구분   : 복사 실행용. 2026-12-20 읽기 전용 재현 실행에서 실행했다(결과 요약은 첫 줄). 읽기 전용 세션에서 실행할 것
// ============================================================================
// TRAVERSE: 계획에 없는 탐색은 ['same_hs6'] 에 이름이 없어 0행
CALL () {
    // 1. reclassification: [개별 문장과 같은 계산] 같은 종전공문을 인용한 결정(후보) 또는 원천에 기록된 후속 결정
    MATCH (a:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
    WHERE 'reclassification' IN ['same_hs6'] AND a.notice_entry_no IN [563] AND la.source_artifact_id IN ['20261211_000017']
    CALL (a) {
        MATCH (a)-[:TCA_CITES_PRIOR]->(p:TCA_PRIOR_REF)<-[:TCA_CITES_PRIOR]-(b:TCA_DECISION)
        WHERE b <> a
        RETURN b, 'TCA_CITES_PRIOR' AS via, collect(DISTINCT coalesce(p.ref_label, p.ref_key)) AS shared
        UNION
        MATCH (a)-[r:TCA_REPLACED_BY]-(b:TCA_DECISION)
        RETURN b, CASE WHEN startNode(r) = a THEN 'TCA_REPLACED_BY' ELSE 'TCA_REPLACES' END AS via, [] AS shared
    }
    MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN ['20261211_000017']
    WITH {start_entry: a.notice_entry_no, start_date: a.published_on, via: via, shared: shared,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [la.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'reclassification' AS name, row
    UNION ALL
    // 2. same_hs6: [개별 문장과 같은 계산] 같은 HS6 로 결정된 다른 사례
    MATCH (a:TCA_DECISION)-[:TCA_HAS_ITEM]->(i:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})-[:TCA_IN_HS6]->(h:TCA_HS6)
          <-[:TCA_IN_HS6]-(j:TCA_DECISION_ITEM {cd_role_cd: 'DECIDED'})<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)
    WHERE 'same_hs6' IN ['same_hs6'] AND a.notice_entry_no IN [563] AND b <> a
    MATCH (a)-[:TCA_EVIDENCED_BY]->(la:TCA_LOC)
    MATCH (b)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE la.source_artifact_id IN ['20261211_000017'] AND lb.source_artifact_id IN ['20261211_000017']
    WITH {start_entry: a.notice_entry_no, hs6: h.hs6_code, start_item: i.item_key, item: j.item_key,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [la.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'same_hs6' AS name, row
    UNION ALL
    // 3. same_rule: [개별 문장과 같은 계산] 같은 통칙·주를 인용한 결정
    MATCH (r:TCA_RULE)
    WHERE 'same_rule' IN ['same_hs6'] AND r.source_artifact_id IN ['20261211_000018']
      AND (r.source_locator IN []
           OR EXISTS { MATCH (s:TCA_DECISION)-[:TCA_CITES_RULE]->(r) WHERE s.notice_entry_no IN [563] })
    MATCH (r)<-[:TCA_CITES_RULE]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN ['20261211_000017'] AND NOT b.notice_entry_no IN [563]
    WITH {rule_key: r.location_key, rule: r.source_locator, decision_id: b.decision_id, entry_no: b.notice_entry_no,
          published_on: b.published_on, sources: [r.source_artifact_id, lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'same_rule' AS name, row
    UNION ALL
    // 4. hs_hierarchy: [개별 문장과 같은 계산] 적힌 코드에서 하위 코드로 내려가 그 코드로 결정한 사례
    MATCH (top:TCA_HS_CODE {scheme_cd: 'KOREAN_HSK'})
    WHERE 'hs_hierarchy' IN ['same_hs6'] AND top.hs_code IN [] AND top.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011']
    MATCH path = (top)-[:TCA_PARENT_OF*0..6]->(c:TCA_HS_CODE)
    WHERE all(n IN nodes(path) WHERE n.source_artifact_id IN ['20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'])
    MATCH (c)<-[:TCA_DECIDED_AS]-(i:TCA_DECISION_ITEM)<-[:TCA_HAS_ITEM]-(b:TCA_DECISION)-[:TCA_EVIDENCED_BY]->(lb:TCA_LOC)
    WHERE lb.source_artifact_id IN ['20261211_000017']
    WITH {codes: [n IN nodes(path) | n.hs_code], name: c.nm_ko, item: i.item_key,
          decision_id: b.decision_id, entry_no: b.notice_entry_no, published_on: b.published_on,
          sources: [n IN nodes(path) | n.source_artifact_id] + [lb.source_artifact_id]} AS row
    ORDER BY row.published_on DESC, row.entry_no
    LIMIT 10
    RETURN 'hs_hierarchy' AS name, row
}
// TRACE: [묶음 전 Python explore 와 같은 판정] 경로의 원천이 모두 허용 원천인 것만, 탐색별 순서 유지
WITH name, row
ORDER BY name, row.published_on DESC, row.entry_no
WITH name, [r IN collect(row) WHERE all(x IN r.sources WHERE x IN ['20261211_000017', '20261211_000018', '20261211_000001', '20261211_000002', '20261211_000008', '20261211_000011'])] AS paths
WITH collect({name: name, paths: paths}) AS traces
// GRAPH_PICK: [묶음에서 DB 로 옮김] 이미 근거에 있는 연번을 빼고, 탐색 종류를 번갈아(라운드 k, 계획 순서 t) 새 결정 4 건 (현재 Python documents)
CALL (traces) {
    UNWIND traces AS x
    WITH [i IN range(0, size(['same_hs6']) - 1) WHERE ['same_hs6'][i] = x.name][0] AS t,
         [p IN x.paths WHERE NOT p.entry_no IN [563]] AS queue
    UNWIND range(0, size(queue) - 1) AS k
    WITH queue[k].decision_id AS decision_id, min(k * 10 + t) AS first_turn          // 같은 결정은 처음 꺼낸 차례 하나만
    ORDER BY first_turn
    RETURN collect(decision_id)[0..4] AS picked
}
// DECISION_READ: [묶음 B 와 같음] 고른 결정의 원문과 번호 항목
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
RETURN traces, decisions
