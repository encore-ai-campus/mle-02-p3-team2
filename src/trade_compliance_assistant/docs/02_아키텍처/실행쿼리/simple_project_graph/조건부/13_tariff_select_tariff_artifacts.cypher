// simple_project_graph · select_tariff_artifacts · 실제 값을 넣은 실행 쿼리 (2026-12-20 읽기 전용 재현 실행에서 기록, 2026-12-20 11:18:07)
// 이 파일의 쿼리는 바인드를 값으로 바꾼 리터럴 쿼리다. 읽기 전용(SELECT·MATCH·CALL 조회)이며 데이터를 바꾸지 않는다.
// 접속 정보는 포함하지 않는다. SQL Developer·cypher-shell 등 읽기 전용 세션에서 실행한다.

// 영역별 관세율 원천 파일: 관세율 묶음이 있는 영역, 또는 관세율 파일이 영역 이름으로 등록된 영역(미국·대만)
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
RETURN t.territory_cd AS territory_code, artifact_id AS source_artifact_id
;
