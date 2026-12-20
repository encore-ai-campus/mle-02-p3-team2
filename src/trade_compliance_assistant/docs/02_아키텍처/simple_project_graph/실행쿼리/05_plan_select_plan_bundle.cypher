// simple_project_graph · select_plan_bundle · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행: 15행 = USAGE 14 + TARIFF_ARTIFACT 1)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. Neo4j Browser·cypher-shell 등 읽기 전용 세션에서 실행한다.

// ============================================================================
// 조회명 : select_plan_bundle (복사 실행용)
// 값     : $territories = ['KOR'] (한국 수입을 물은 관세 질문)
// 구분   : 복사 실행용. 2026-12-20 읽기 전용 재현 실행에서 실행했다(결과 요약은 첫 줄). 읽기 전용 세션에서 실행할 것
// ============================================================================
CALL () {
    // USAGE: select_usage_policy 와 같음
    MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(u:TCA_USAGE)
    MATCH (a)-[:TCA_FROM_SOURCE]->(s:TCA_SOURCE)
    RETURN 'USAGE' AS row_type,
           {source_artifact_id: a.source_artifact_id, data_kind_cd: u.data_kind_cd, usage_no: u.usage_no,
            load_state_cd: u.load_state_cd, data_usage_cd: u.data_usage_cd, release_key: a.release_key,
            source_as_of: a.source_as_of, sql_allowed: s.sql_allowed, rag_allowed: s.rag_allowed,
            embedding_allowed: s.embedding_allowed, graph_allowed: s.graph_allowed} AS row
    UNION ALL
    // TARIFF_ARTIFACT: select_tariff_artifacts 와 같음
    UNWIND ['KOR'] AS code
    MATCH (t:TCA_TERRITORY {territory_cd: code})
    CALL (t) {
        MATCH (s:TCA_TARIFF_SET {territory_cd: t.territory_cd})
        RETURN s.source_artifact_id AS artifact_id
        UNION
        MATCH (a:TCA_ARTIFACT)-[:TCA_HAS_USAGE]->(:TCA_USAGE {data_kind_cd: 'TARIFF_RATE'})
        WHERE a.artifact_slot ENDS WITH (':' + t.territory_cd)
        RETURN a.source_artifact_id AS artifact_id
    }
    RETURN 'TARIFF_ARTIFACT' AS row_type, {territory_code: t.territory_cd, source_artifact_id: artifact_id} AS row
}
RETURN row_type, row
ORDER BY row_type DESC, row.source_artifact_id, row.data_kind_cd, row.usage_no   // USAGE 먼저 (현재 정렬과 같음)
