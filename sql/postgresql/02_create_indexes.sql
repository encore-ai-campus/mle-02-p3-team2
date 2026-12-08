-- [검토용 초안 · 미실행] 조회·관계 탐색용 인덱스. PK·UNIQUE 선두 컬럼과 중복되는 것은 만들지 않는다.
-- 실제 실행 계획 확인 전의 후보다 (설계 가이드 10절).

BEGIN;

-- 하위 코드 탐색(계층)
CREATE INDEX IF NOT EXISTS idx_hs_code_parent_hs_code
    ON trade_compliance_assistant.hs_code (parent_hs_code);

-- 과거 버전 → HS2022 역방향
CREATE INDEX IF NOT EXISTS idx_hs_code_correlation_target_hs_version_target_hs_code
    ON trade_compliance_assistant.hs_code_correlation (target_hs_version, target_hs_code);

-- 국가 → 협정 역방향
CREATE INDEX IF NOT EXISTS idx_fta_agreement_country_country_code_fta_agreement_code
    ON trade_compliance_assistant.fta_agreement_country (country_code, fta_agreement_code);

-- HS 호 → 판단 근거
CREATE INDEX IF NOT EXISTS idx_legal_reference_related_hs_code
    ON trade_compliance_assistant.legal_reference (related_hs_code);

-- HS6 → 사례 (최신순)
CREATE INDEX IF NOT EXISTS idx_classification_case_subheading_hs_code_decision_date
    ON trade_compliance_assistant.classification_case (subheading_hs_code, decision_date);

-- 10자리 결정 세번 → 사례
CREATE INDEX IF NOT EXISTS idx_classification_case_decided_hs_code
    ON trade_compliance_assistant.classification_case (decided_hs_code);

-- 근거 → 사례 역방향
CREATE INDEX IF NOT EXISTS idx_classification_case_reference_legal_reference_code_classifi
    ON trade_compliance_assistant.classification_case_reference (legal_reference_code, classification_case_id);

-- HS6 + 수입국 → 세율
CREATE INDEX IF NOT EXISTS idx_tariff_rate_hs_code_importer_country_code
    ON trade_compliance_assistant.tariff_rate (hs_code, importer_country_code);

-- 국가 → 세율
CREATE INDEX IF NOT EXISTS idx_tariff_rate_importer_country_code
    ON trade_compliance_assistant.tariff_rate (importer_country_code);

-- 협정 → 세율
CREATE INDEX IF NOT EXISTS idx_tariff_rate_fta_agreement_code
    ON trade_compliance_assistant.tariff_rate (fta_agreement_code);

-- HS6 → 원산지기준
CREATE INDEX IF NOT EXISTS idx_origin_rule_linked_hs_code
    ON trade_compliance_assistant.origin_rule (linked_hs_code);

COMMIT;
