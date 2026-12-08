-- 검증 SQL (조회 전용). 03 적재 후 실행. '0건/0행이 정상' 표시를 확인한다.

-- 1. 테이블 생성 여부 (모두 true)
SELECT t.name AS table_name, to_regclass('trade_compliance_assistant.' || t.name) IS NOT NULL AS exists
FROM unnest(ARRAY['data_source', 'country', 'fta_agreement', 'fta_agreement_country', 'hs_code', 'hs_code_correlation', 'legal_reference', 'classification_case', 'classification_case_reference', 'tariff_rate', 'origin_rule', 'origin_rule_tag']) AS t(name);

-- 1-1. 코멘트 누락 (0행이 정상)
SELECT c.table_name, c.column_name
FROM information_schema.columns c
WHERE c.table_schema = 'trade_compliance_assistant'
  AND c.table_name IN ('data_source', 'country', 'fta_agreement', 'fta_agreement_country', 'hs_code', 'hs_code_correlation', 'legal_reference', 'classification_case', 'classification_case_reference', 'tariff_rate', 'origin_rule', 'origin_rule_tag')
  AND col_description(format('%I.%I', c.table_schema, c.table_name)::regclass, c.ordinal_position) IS NULL;

-- 2. 테이블별 건수
SELECT 'data_source' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.data_source
UNION ALL SELECT 'country' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.country
UNION ALL SELECT 'fta_agreement' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.fta_agreement
UNION ALL SELECT 'fta_agreement_country' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.fta_agreement_country
UNION ALL SELECT 'hs_code' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.hs_code
UNION ALL SELECT 'hs_code_correlation' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.hs_code_correlation
UNION ALL SELECT 'legal_reference' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.legal_reference
UNION ALL SELECT 'classification_case' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.classification_case
UNION ALL SELECT 'classification_case_reference' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.classification_case_reference
UNION ALL SELECT 'tariff_rate' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.tariff_rate
UNION ALL SELECT 'origin_rule' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.origin_rule
UNION ALL SELECT 'origin_rule_tag' AS table_name, count(*) AS row_count FROM trade_compliance_assistant.origin_rule_tag;

-- 3. PK·업무 키 중복 (모두 0)
SELECT 'data_source.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.data_source GROUP BY data_source_code HAVING count(*) > 1) d
UNION ALL SELECT 'country.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.country GROUP BY country_code HAVING count(*) > 1) d
UNION ALL SELECT 'fta_agreement.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.fta_agreement GROUP BY fta_agreement_code HAVING count(*) > 1) d
UNION ALL SELECT 'fta_agreement_country.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.fta_agreement_country GROUP BY fta_agreement_code, country_code HAVING count(*) > 1) d
UNION ALL SELECT 'hs_code.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.hs_code GROUP BY hs_version, hs_code HAVING count(*) > 1) d
UNION ALL SELECT 'hs_code_correlation.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.hs_code_correlation GROUP BY hs_version, hs_code, target_hs_version, target_hs_code HAVING count(*) > 1) d
UNION ALL SELECT 'legal_reference.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.legal_reference GROUP BY legal_reference_code HAVING count(*) > 1) d
UNION ALL SELECT 'classification_case.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.classification_case GROUP BY classification_case_id HAVING count(*) > 1) d
UNION ALL SELECT 'classification_case.uk_source_case_no' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.classification_case GROUP BY source_case_no HAVING count(*) > 1) d
UNION ALL SELECT 'classification_case_reference.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.classification_case_reference GROUP BY classification_case_id, legal_reference_code HAVING count(*) > 1) d
UNION ALL SELECT 'tariff_rate.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.tariff_rate GROUP BY importer_country_code, tariff_rate_id HAVING count(*) > 1) d
UNION ALL SELECT 'tariff_rate.uk_id', count(*) FROM (SELECT 1 FROM trade_compliance_assistant.tariff_rate GROUP BY tariff_rate_id HAVING count(*) > 1) d
UNION ALL SELECT 'tariff_rate.uk_source' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.tariff_rate GROUP BY importer_country_code, source_file_name, source_row_no, source_column_name HAVING count(*) > 1) d
UNION ALL SELECT 'origin_rule.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.origin_rule GROUP BY fta_agreement_code, origin_rule_id HAVING count(*) > 1) d
UNION ALL SELECT 'origin_rule.uk_id', count(*) FROM (SELECT 1 FROM trade_compliance_assistant.origin_rule GROUP BY origin_rule_id HAVING count(*) > 1) d
UNION ALL SELECT 'origin_rule.uk_natural' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.origin_rule GROUP BY fta_agreement_code, psr_hs_code, rule_division_no HAVING count(*) > 1) d
UNION ALL SELECT 'origin_rule_tag.pk' AS check_name, count(*) AS duplicate_groups FROM (SELECT 1 FROM trade_compliance_assistant.origin_rule_tag GROUP BY fta_agreement_code, origin_rule_id, tag_code HAVING count(*) > 1) d;

-- 4. 논리 참조 무결성: 고아 행 (모두 0). 물리 FK 가 없으므로 적재 후 반드시 실행한다.
SELECT 'fta_agreement.data_source' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.fta_agreement ch
  WHERE ch.data_source_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.data_source p WHERE p.data_source_code = ch.data_source_code)
UNION ALL SELECT 'fta_agreement_country.agreement' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.fta_agreement_country ch
  WHERE ch.fta_agreement_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.fta_agreement p WHERE p.fta_agreement_code = ch.fta_agreement_code)
UNION ALL SELECT 'fta_agreement_country.country' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.fta_agreement_country ch
  WHERE ch.country_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.country p WHERE p.country_code = ch.country_code)
UNION ALL SELECT 'hs_code.parent' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.hs_code ch
  WHERE ch.parent_hs_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.hs_version AND p.hs_code = ch.parent_hs_code)
UNION ALL SELECT 'hs_code.data_source' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.hs_code ch
  WHERE ch.data_source_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.data_source p WHERE p.data_source_code = ch.data_source_code)
UNION ALL SELECT 'hs_code_correlation.hs_code' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.hs_code_correlation ch
  WHERE NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.hs_version AND p.hs_code = ch.hs_code)
UNION ALL SELECT 'hs_code_correlation.data_source' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.hs_code_correlation ch
  WHERE ch.data_source_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.data_source p WHERE p.data_source_code = ch.data_source_code)
UNION ALL SELECT 'legal_reference.hs_code' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.legal_reference ch
  WHERE ch.related_hs_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.related_hs_version AND p.hs_code = ch.related_hs_code)
UNION ALL SELECT 'classification_case.decided_hs' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.classification_case ch
  WHERE ch.decided_hs_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.hs_version AND p.hs_code = ch.decided_hs_code)
UNION ALL SELECT 'classification_case.subheading_hs' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.classification_case ch
  WHERE ch.subheading_hs_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.hs_version AND p.hs_code = ch.subheading_hs_code)
UNION ALL SELECT 'classification_case.data_source' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.classification_case ch
  WHERE ch.data_source_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.data_source p WHERE p.data_source_code = ch.data_source_code)
UNION ALL SELECT 'classification_case_reference.case' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.classification_case_reference ch
  WHERE ch.classification_case_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.classification_case p WHERE p.classification_case_id = ch.classification_case_id)
UNION ALL SELECT 'classification_case_reference.reference' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.classification_case_reference ch
  WHERE ch.legal_reference_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.legal_reference p WHERE p.legal_reference_code = ch.legal_reference_code)
UNION ALL SELECT 'tariff_rate.importer' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.tariff_rate ch
  WHERE ch.importer_country_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.country p WHERE p.country_code = ch.importer_country_code)
UNION ALL SELECT 'tariff_rate.origin' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.tariff_rate ch
  WHERE ch.origin_country_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.country p WHERE p.country_code = ch.origin_country_code)
UNION ALL SELECT 'tariff_rate.hs_code' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.tariff_rate ch
  WHERE ch.hs_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.hs_version AND p.hs_code = ch.hs_code)
UNION ALL SELECT 'tariff_rate.agreement' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.tariff_rate ch
  WHERE ch.fta_agreement_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.fta_agreement p WHERE p.fta_agreement_code = ch.fta_agreement_code)
UNION ALL SELECT 'tariff_rate.data_source' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.tariff_rate ch
  WHERE ch.data_source_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.data_source p WHERE p.data_source_code = ch.data_source_code)
UNION ALL SELECT 'origin_rule.agreement' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.origin_rule ch
  WHERE ch.fta_agreement_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.fta_agreement p WHERE p.fta_agreement_code = ch.fta_agreement_code)
UNION ALL SELECT 'origin_rule.hs_code' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.origin_rule ch
  WHERE ch.linked_hs_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.hs_code p WHERE p.hs_version = ch.linked_hs_version AND p.hs_code = ch.linked_hs_code)
UNION ALL SELECT 'origin_rule.data_source' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.origin_rule ch
  WHERE ch.data_source_code IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.data_source p WHERE p.data_source_code = ch.data_source_code)
UNION ALL SELECT 'origin_rule_tag.rule' AS check_name, count(*) AS orphan_count FROM trade_compliance_assistant.origin_rule_tag ch
  WHERE ch.origin_rule_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM trade_compliance_assistant.origin_rule p WHERE p.fta_agreement_code = ch.fta_agreement_code AND p.origin_rule_id = ch.origin_rule_id);

-- 5. 필수 컬럼 NULL (모두 0)
SELECT 'data_source' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.data_source
  WHERE data_source_code IS NULL OR title IS NULL OR provider IS NULL OR url IS NULL OR license_note IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'country' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.country
  WHERE country_code IS NULL OR name_ko IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'fta_agreement' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.fta_agreement
  WHERE fta_agreement_code IS NULL OR name_ko IS NULL OR effective_date_raw IS NULL OR psr_hs_version IS NULL OR data_source_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'fta_agreement_country' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.fta_agreement_country
  WHERE fta_agreement_code IS NULL OR country_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'hs_code' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.hs_code
  WHERE hs_version IS NULL OR hs_code IS NULL OR hs_level IS NULL OR hs_version IS NULL OR data_source_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'hs_code_correlation' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.hs_code_correlation
  WHERE hs_version IS NULL OR hs_code IS NULL OR target_hs_version IS NULL OR target_hs_code IS NULL OR relationship_type IS NULL OR data_source_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'legal_reference' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.legal_reference
  WHERE legal_reference_code IS NULL OR reference_type IS NULL OR label IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'classification_case' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.classification_case
  WHERE classification_case_id IS NULL OR source_case_no IS NULL OR reference_no IS NULL OR agency IS NULL OR decision_date IS NULL OR hs_version IS NULL OR item_name IS NULL OR source_url IS NULL OR data_source_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'classification_case_reference' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.classification_case_reference
  WHERE classification_case_id IS NULL OR legal_reference_code IS NULL OR evidence_excerpt IS NULL OR extraction_method IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'tariff_rate' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.tariff_rate
  WHERE tariff_rate_id IS NULL OR importer_country_code IS NULL OR national_tariff_code IS NULL OR rate_type IS NULL OR rate_raw IS NULL OR item_name_en IS NULL OR tariff_period_raw IS NULL OR hs_version IS NULL OR source_file_name IS NULL OR source_row_no IS NULL OR source_column_name IS NULL OR data_source_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'origin_rule' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.origin_rule
  WHERE origin_rule_id IS NULL OR fta_agreement_code IS NULL OR psr_hs_code IS NULL OR rule_division_no IS NULL OR version_link_status IS NULL OR correlation_detail IS NULL OR item_name_ko IS NULL OR rule_text_ko IS NULL OR source_query IS NULL OR data_source_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL
UNION ALL SELECT 'origin_rule_tag' AS table_name, count(*) AS null_rows FROM trade_compliance_assistant.origin_rule_tag
  WHERE fta_agreement_code IS NULL OR origin_rule_id IS NULL OR tag_code IS NULL OR create_date IS NULL OR create_user_id IS NULL OR update_date IS NULL OR update_user_id IS NULL;

-- 5-1. 업무 규칙 (모두 0)
SELECT '생성 HS6 누락' AS check_name, count(*) FROM trade_compliance_assistant.tariff_rate WHERE hs_code IS NULL
UNION ALL SELECT '자릿수 2 가 아닌 최상위 코드', count(*) FROM trade_compliance_assistant.hs_code WHERE parent_hs_code IS NULL AND code_length <> 2
UNION ALL SELECT '미연결 원산지기준의 HS 연결', count(*) FROM trade_compliance_assistant.origin_rule
  WHERE version_link_status = 'changed_not_linked' AND linked_hs_code IS NOT NULL;

-- 6. 주요 JOIN: HS6 330499 의 협정별 원산지기준과 협정세율
SELECT h.hs_code, h.name_ko, a.name_ko AS agreement, o.rule_text_ko,
       t.importer_country_code, t.national_tariff_code, t.rate_raw
FROM trade_compliance_assistant.hs_code h
JOIN trade_compliance_assistant.origin_rule o ON o.linked_hs_version = h.hs_version AND o.linked_hs_code = h.hs_code
JOIN trade_compliance_assistant.fta_agreement a ON a.fta_agreement_code = o.fta_agreement_code
LEFT JOIN trade_compliance_assistant.tariff_rate t ON t.hs_version = h.hs_version AND t.hs_code = h.hs_code AND t.fta_agreement_code = o.fta_agreement_code
WHERE h.hs_version = 'HS2022' AND h.hs_code = '330499'
ORDER BY a.fta_agreement_code, t.importer_country_code;

-- 7. 1-hop: HS6 → 분류 사례
SELECT subheading_hs_code, reference_no, decision_date, item_name
FROM trade_compliance_assistant.classification_case WHERE hs_version = 'HS2022' AND subheading_hs_code = '850790';

-- 8. 2-hop A: HS → 원산지기준 → 협정
SELECT o.linked_hs_code, o.origin_rule_id, a.fta_agreement_code, a.name_ko
FROM trade_compliance_assistant.origin_rule o JOIN trade_compliance_assistant.fta_agreement a USING (fta_agreement_code)
WHERE o.linked_hs_version = 'HS2022' AND o.linked_hs_code = '330499';

-- 9. 2-hop B: HS → 분류 사례 → 판단 근거
SELECT c.subheading_hs_code, c.reference_no, r.legal_reference_code, r.label
FROM trade_compliance_assistant.classification_case c
JOIN trade_compliance_assistant.classification_case_reference cr USING (classification_case_id)
JOIN trade_compliance_assistant.legal_reference r USING (legal_reference_code)
WHERE c.hs_version = 'HS2022' AND c.subheading_hs_code = '850790';

-- 10. 2-hop C: HS → 관세율 → 수입국
SELECT t.hs_code, t.national_tariff_code, k.name_ko AS importer, t.rate_type, t.rate_raw
FROM trade_compliance_assistant.tariff_rate t JOIN trade_compliance_assistant.country k ON k.country_code = t.importer_country_code
WHERE t.hs_version = 'HS2022' AND t.hs_code = '330499' ORDER BY k.country_code, t.rate_type;

-- 11. 2-hop 역방향: 판단 근거 → 사례 → HS (같은 주를 근거로 든 서로 다른 품목)
SELECT r.label, c.reference_no, h.hs_code, h.name_ko
FROM trade_compliance_assistant.legal_reference r
JOIN trade_compliance_assistant.classification_case_reference cr USING (legal_reference_code)
JOIN trade_compliance_assistant.classification_case c USING (classification_case_id)
JOIN trade_compliance_assistant.hs_code h ON h.hs_version = c.hs_version AND h.hs_code = c.subheading_hs_code
WHERE r.legal_reference_code = 'NOTE-SEC16-2';

-- 12. HS 계층: 330499 의 상위 코드 (재귀)
WITH RECURSIVE up AS (
    SELECT hs_version, hs_code, parent_hs_code, name_ko, 0 AS depth FROM trade_compliance_assistant.hs_code WHERE hs_version = 'HS2022' AND hs_code = '330499'
    UNION ALL
    SELECT p.hs_version, p.hs_code, p.parent_hs_code, p.name_ko, up.depth + 1
    FROM trade_compliance_assistant.hs_code p JOIN up ON p.hs_version = up.hs_version AND p.hs_code = up.parent_hs_code
)
SELECT * FROM up ORDER BY depth;

-- 13. 물리 FK 개수 (0 이 정상)
SELECT count(*) AS physical_fk_count FROM pg_constraint
WHERE connamespace = 'trade_compliance_assistant'::regnamespace AND contype = 'f';

-- 14. PK 구성
SELECT c.conrelid::regclass::text AS table_name, pg_get_constraintdef(c.oid) AS primary_key
FROM pg_constraint c
WHERE c.connamespace = 'trade_compliance_assistant'::regnamespace AND c.contype = 'p'
ORDER BY 1;

-- 15. 테이블 코멘트 누락 (0행이 정상)
SELECT c.relname FROM pg_class c
WHERE c.relnamespace = 'trade_compliance_assistant'::regnamespace AND c.relkind = 'r'
  AND obj_description(c.oid, 'pg_class') IS NULL;

-- 16. 업무 ID 형식 위반 (모두 0)
SELECT 'classification_case' AS table_name, count(*) AS bad_id FROM trade_compliance_assistant.classification_case WHERE classification_case_id !~ '^[0-9]{8}_[0-9]{6}$'
UNION ALL SELECT 'tariff_rate', count(*) FROM trade_compliance_assistant.tariff_rate WHERE tariff_rate_id !~ '^[0-9]{8}_[0-9]{6}$'
UNION ALL SELECT 'origin_rule', count(*) FROM trade_compliance_assistant.origin_rule WHERE origin_rule_id !~ '^[0-9]{8}_[0-9]{6}$';
