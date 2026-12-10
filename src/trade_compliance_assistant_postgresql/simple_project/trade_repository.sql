-- 무역 업무 조회 SQL Mapper (PostgreSQL, 호출 ID: trade_repository.<name>)
-- 스키마를 명시하며 조회(SELECT)만 있다. 이 파일은 네 패키지에서 내용이 같다.

-- name: select_schema_check
-- 접속한 DB 가 무역 데이터를 가진 DB 인지 확인
SELECT to_regclass('trade_compliance_assistant.tariff_rate') IS NOT NULL
   AND to_regclass('trade_compliance_assistant.hs_code') IS NOT NULL AS is_trade_db

-- name: select_countries
SELECT country_code, name_ko FROM trade_compliance_assistant.country ORDER BY country_code

-- name: select_data_sources
SELECT data_source_code, title, provider, url, license_note
FROM trade_compliance_assistant.data_source

-- name: select_agreements
SELECT a.fta_agreement_code, a.name_ko, a.effective_date, a.effective_date_raw, a.psr_hs_version, a.data_source_code,
       ARRAY_AGG(c.country_code ORDER BY c.country_code) AS party_codes
FROM trade_compliance_assistant.fta_agreement a
LEFT JOIN trade_compliance_assistant.fta_agreement_country c ON c.fta_agreement_code = a.fta_agreement_code
GROUP BY a.fta_agreement_code, a.name_ko, a.effective_date, a.effective_date_raw, a.psr_hs_version, a.data_source_code
ORDER BY a.fta_agreement_code

-- ---------------------------------------------------------------- 검색 대상 문서

-- name: select_hs_codes
-- 품명이 "기타"처럼 짧은 코드가 많아 4자리 호와 상위 코드의 이름을 함께 읽는다
SELECT h.hs_code, h.name_ko, h.name_en, h.data_source_code,
       heading.name_ko AS heading_name_ko, parent.name_ko AS parent_name_ko
FROM trade_compliance_assistant.hs_code h
LEFT JOIN trade_compliance_assistant.hs_code heading
       ON heading.hs_version = h.hs_version AND heading.hs_code = LEFT(h.hs_code, 4)
LEFT JOIN trade_compliance_assistant.hs_code parent
       ON parent.hs_version = h.hs_version AND parent.hs_code = h.parent_hs_code
WHERE h.hs_version = 'HS2022'
ORDER BY h.hs_code

-- name: select_cases
SELECT c.classification_case_id, c.reference_no, c.agency, c.decision_date, c.decided_hs_code, c.subheading_hs_code,
       c.item_name, c.description, c.decision_reason, c.source_url, c.data_source_code,
       (SELECT STRING_AGG(l.label, ', ' ORDER BY l.legal_reference_code)
        FROM trade_compliance_assistant.classification_case_reference r
        JOIN trade_compliance_assistant.legal_reference l ON l.legal_reference_code = r.legal_reference_code
        WHERE r.classification_case_id = c.classification_case_id) AS reference_labels
FROM trade_compliance_assistant.classification_case c
ORDER BY c.classification_case_id

-- name: select_origin_rules
SELECT r.fta_agreement_code, r.origin_rule_id, r.psr_hs_code, r.rule_division_no, r.linked_hs_code,
       r.version_link_status, r.item_name_ko, r.rule_text_ko, r.data_source_code,
       a.name_ko AS agreement_name, a.psr_hs_version
FROM trade_compliance_assistant.origin_rule r
JOIN trade_compliance_assistant.fta_agreement a ON a.fta_agreement_code = r.fta_agreement_code
ORDER BY r.fta_agreement_code, r.origin_rule_id

-- name: select_measures
SELECT trade_measure_id, direction_code, imposing_country_name, imposing_country_code, target_country_raw, item_name,
       measure_type_raw, measure_scope_raw, status_raw, investigation_start_date, apply_start_date, apply_end_date,
       source_updated_date, legal_basis_raw, data_source_code
FROM trade_compliance_assistant.trade_measure
ORDER BY trade_measure_id

-- name: select_document_ids_by_keywords
-- SQL 키워드 검색: 키워드가 많이 포함된 문서 순. :kinds 에 담긴 종류만 본다.
WITH documents AS (
    SELECT 'HS:' || hs_code AS id, 'hs' AS kind, COALESCE(name_ko, '') || ' ' || COALESCE(name_en, '') AS body
    FROM trade_compliance_assistant.hs_code WHERE hs_version = 'HS2022'
    UNION ALL
    SELECT 'CASE:' || classification_case_id, 'case',
           COALESCE(item_name, '') || ' ' || COALESCE(description, '') || ' ' || COALESCE(decision_reason, '')
    FROM trade_compliance_assistant.classification_case
    UNION ALL
    SELECT 'PSR:' || fta_agreement_code || ':' || origin_rule_id, 'origin_rule',
           COALESCE(item_name_ko, '') || ' ' || COALESCE(rule_text_ko, '')
    FROM trade_compliance_assistant.origin_rule
    UNION ALL
    SELECT 'MEASURE:' || trade_measure_id, 'measure',
           CONCAT_WS(' ', imposing_country_name, target_country_raw, item_name, measure_type_raw, status_raw)
    FROM trade_compliance_assistant.trade_measure
)
SELECT d.id, COUNT(DISTINCT LOWER(token.word)) AS keyword_score
FROM documents d
CROSS JOIN UNNEST(CAST(:keywords AS text[])) AS token(word)
WHERE d.kind = ANY(CAST(:kinds AS text[]))
  AND STRPOS(LOWER(d.body), LOWER(token.word)) > 0
GROUP BY d.id, LENGTH(d.body)
ORDER BY keyword_score DESC, LENGTH(d.body), d.id
LIMIT :limit_count

-- ---------------------------------------------------------------- 정확 조회

-- name: select_subheadings
-- 4자리 호(또는 5자리)에 속한 6자리 코드
SELECT hs_code FROM trade_compliance_assistant.hs_code
WHERE hs_version = 'HS2022' AND code_length = 6 AND STRPOS(hs_code, :prefix) = 1
ORDER BY hs_code

-- name: select_tariff_rates
SELECT importer_country_code, hs_code, national_tariff_code, rate_type, fta_agreement_code, origin_country_code,
       rate_raw, rate_percent, parse_note, item_name_en, tariff_period_raw, hs_version, data_source_code
FROM trade_compliance_assistant.tariff_rate
WHERE hs_version = 'HS2022'
  AND hs_code = :hs_code AND importer_country_code = :country_code
ORDER BY national_tariff_code, (fta_agreement_code IS NOT NULL), fta_agreement_code, rate_type, source_column_name

-- name: select_kr_import_rates
SELECT hs_code, rate_code, apply_start_date, apply_end_date, rate_percent, unit_tax_amount, base_price_amount,
       data_source_code
FROM trade_compliance_assistant.kr_import_tariff_rate
WHERE hs_version = 'HS2022' AND STRPOS(hs_code, :prefix) = 1
  AND CURRENT_DATE BETWEEN apply_start_date AND apply_end_date
ORDER BY hs_code, LENGTH(rate_code), rate_code

-- name: select_strategic_links
SELECT hs_code, control_number, item_name_ko, data_source_code
FROM trade_compliance_assistant.strategic_item_hs_link
WHERE hs_version = 'HS2022' AND STRPOS(hs_code, :prefix) = 1
ORDER BY hs_code, control_number
