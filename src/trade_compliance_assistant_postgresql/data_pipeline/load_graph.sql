-- 그래프 적재 원본 조회 SQL Mapper (PostgreSQL, 호출 ID: load_graph.<name>)
-- 조회(SELECT)만 있다. 노드는 key·name, 관계는 source·target 를 반환한다. 값(세율 등)은 그래프에 옮기지 않는다.

-- name: node_hs
SELECT 'HS:' || hs_code AS key, name_ko AS name, hs_code AS code
FROM trade_compliance_assistant.hs_code WHERE hs_version = 'HS2022' ORDER BY hs_code

-- name: node_case
SELECT 'CASE:' || classification_case_id AS key, item_name AS name, reference_no AS code
FROM trade_compliance_assistant.classification_case ORDER BY classification_case_id

-- name: node_legal
SELECT 'LEGAL:' || legal_reference_code AS key, label AS name, legal_reference_code AS code
FROM trade_compliance_assistant.legal_reference ORDER BY legal_reference_code

-- name: node_origin_rule
SELECT 'PSR:' || fta_agreement_code || ':' || origin_rule_id AS key, item_name_ko AS name, psr_hs_code AS code
FROM trade_compliance_assistant.origin_rule ORDER BY fta_agreement_code, origin_rule_id

-- name: node_agreement
SELECT 'FTA:' || fta_agreement_code AS key, name_ko AS name, fta_agreement_code AS code
FROM trade_compliance_assistant.fta_agreement ORDER BY fta_agreement_code

-- name: node_country
SELECT 'COUNTRY:' || country_code AS key, name_ko AS name, country_code AS code
FROM trade_compliance_assistant.country ORDER BY country_code

-- name: node_measure
SELECT 'MEASURE:' || trade_measure_id AS key, item_name AS name, status_raw AS code
FROM trade_compliance_assistant.trade_measure ORDER BY trade_measure_id

-- name: node_control
SELECT 'CONTROLNO:' || control_number AS key, MIN(item_name_ko) AS name, control_number AS code
FROM trade_compliance_assistant.strategic_item_hs_link WHERE hs_version = 'HS2022'
GROUP BY control_number ORDER BY control_number

-- name: rel_parent_of
SELECT 'HS:' || parent_hs_code AS source, 'HS:' || hs_code AS target
FROM trade_compliance_assistant.hs_code WHERE hs_version = 'HS2022' AND parent_hs_code IS NOT NULL

-- name: rel_has_case
SELECT 'HS:' || subheading_hs_code AS source, 'CASE:' || classification_case_id AS target
FROM trade_compliance_assistant.classification_case WHERE subheading_hs_code IS NOT NULL

-- name: rel_references
SELECT 'CASE:' || classification_case_id AS source, 'LEGAL:' || legal_reference_code AS target
FROM trade_compliance_assistant.classification_case_reference

-- name: rel_has_origin_rule
-- 현행 HS 코드에 연결된 원산지기준만 (연결이 확인되지 않은 기준은 관계를 만들지 않는다)
SELECT 'HS:' || linked_hs_code AS source, 'PSR:' || fta_agreement_code || ':' || origin_rule_id AS target
FROM trade_compliance_assistant.origin_rule WHERE linked_hs_code IS NOT NULL

-- name: rel_belongs_to
SELECT 'PSR:' || fta_agreement_code || ':' || origin_rule_id AS source, 'FTA:' || fta_agreement_code AS target
FROM trade_compliance_assistant.origin_rule

-- name: rel_has_party
SELECT 'FTA:' || fta_agreement_code AS source, 'COUNTRY:' || country_code AS target
FROM trade_compliance_assistant.fta_agreement_country

-- name: rel_may_be_controlled_as
SELECT DISTINCT 'HS:' || hs_code AS source, 'CONTROLNO:' || control_number AS target
FROM trade_compliance_assistant.strategic_item_hs_link WHERE hs_version = 'HS2022'

-- name: rel_imposes
-- 조치국 코드가 있는 조치만 (원천의 나라 이름만 있는 조치는 관계를 만들지 않는다)
SELECT 'COUNTRY:' || imposing_country_code AS source, 'MEASURE:' || trade_measure_id AS target
FROM trade_compliance_assistant.trade_measure WHERE imposing_country_code IS NOT NULL
