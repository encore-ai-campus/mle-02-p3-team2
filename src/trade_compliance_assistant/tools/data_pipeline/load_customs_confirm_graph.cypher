// 수입 요건(세관장 확인 대상) 적재·대조 Cypher (호출 ID: load_customs_confirm_graph.<name>)
// 삭제 문장은 없다. 모두 MERGE·SET 이라 다시 실행해도 늘지 않는다. HS 번호 노드는 MATCH 만 한다(만들지 않는다).

// name: constraint_cfrm
CREATE CONSTRAINT TCA_CSTM_CFRM_KEY IF NOT EXISTS FOR (n:TCA_CSTM_CFRM) REQUIRE n.cstm_cfrm_id IS NODE KEY

// name: found_hs
UNWIND $keys AS key
MATCH (h:TCA_HS_CODE {hs_code_key: key})
RETURN h.hs_code_key AS key

// name: node_cfrm
UNWIND $rows AS row
MERGE (n:TCA_CSTM_CFRM {cstm_cfrm_id: row.cstm_cfrm_id})
SET n += row, n:TCA_NODE, n.model_version = $model_version, n.load_batch = coalesce(n.load_batch, $batch)

// name: hs_check
UNWIND $rows AS row
MATCH (h:TCA_HS_CODE {hs_code_key: row.hs_code_key})
SET h.cfrm_import_result_cd = row.result_cd, h.cfrm_import_row_cnt = row.row_cnt, h.cfrm_import_checked_at = row.checked_at

// name: rel_confirm
UNWIND $rows AS row
MATCH (h:TCA_HS_CODE {hs_code_key: row.hs_code_key})
MATCH (c:TCA_CSTM_CFRM {cstm_cfrm_id: row.cstm_cfrm_id})
MERGE (h)-[q:TCA_REQUIRES_CONFIRM {valid_start_date: row.props.valid_start_date}]->(c)
SET q += row.props, q.model_version = $model_version, q.load_batch = coalesce(q.load_batch, $batch)

// name: live_cfrm
MATCH (n:TCA_CSTM_CFRM)
RETURN properties(n) AS props

// name: live_checks
MATCH (h:TCA_HS_CODE) WHERE h.cfrm_import_result_cd IS NOT NULL
RETURN h.hs_code_key AS key, h.cfrm_import_result_cd AS result_cd, h.cfrm_import_row_cnt AS row_cnt, h.cfrm_import_checked_at AS checked_at

// name: live_links
MATCH (h:TCA_HS_CODE)-[q:TCA_REQUIRES_CONFIRM]->(c:TCA_CSTM_CFRM)
RETURN h.hs_code_key AS key, c.cstm_cfrm_id AS cstm_cfrm_id, properties(q) AS props
