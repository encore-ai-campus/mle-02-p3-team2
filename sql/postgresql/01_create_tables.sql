-- [검토용 초안 · 미실행] 수출입 관세·FTA GraphRAG 테이블 생성 DDL (PostgreSQL)
-- 대상: database postgres / schema trade_compliance_assistant (기존 스키마 사용, 생성·삭제하지 않음)
-- 실행 순서: 01_create_tables → 02_create_indexes → 03_insert_sample_data → 04_validate
-- 실행 전 확인 (같은 이름의 객체가 있으면 IF NOT EXISTS 가 조용히 건너뛰고, COMMENT ON 은 덮어쓴다):
--   SELECT table_name FROM information_schema.tables WHERE table_schema = 'trade_compliance_assistant';
-- 물리 FK: 설계 가이드 기본값은 '미생성' 이다. 이번 작업 지시에 따라 포함했다 (docs/database/07 참조).

BEGIN;

DO $$
BEGIN
    IF to_regnamespace('trade_compliance_assistant') IS NULL THEN
        RAISE EXCEPTION 'schema trade_compliance_assistant 가 없습니다. 접속 대상을 확인하세요.';
    END IF;
END $$;

-- ===== 업무 식별자: YYYYMMDD(Asia/Seoul)_ + 시퀀스 6자리 (설계 가이드 3절) =====
CREATE SEQUENCE IF NOT EXISTS trade_compliance_assistant.seq_classification_case INCREMENT BY 1 MINVALUE 1 MAXVALUE 999999 CYCLE;
CREATE SEQUENCE IF NOT EXISTS trade_compliance_assistant.seq_tariff_rate INCREMENT BY 1 MINVALUE 1 MAXVALUE 999999 CYCLE;
CREATE SEQUENCE IF NOT EXISTS trade_compliance_assistant.seq_origin_rule INCREMENT BY 1 MINVALUE 1 MAXVALUE 999999 CYCLE;

DO $do$
BEGIN
    IF to_regprocedure('trade_compliance_assistant.fn_get_biz_id(text)') IS NULL THEN          -- 기존 함수는 덮어쓰지 않는다
        CREATE FUNCTION trade_compliance_assistant.fn_get_biz_id(p_table_name text) RETURNS varchar
        LANGUAGE sql VOLATILE AS $fn$
            SELECT (to_char(now() AT TIME ZONE 'Asia/Seoul', 'YYYYMMDD') || '_' ||
                    lpad(nextval(format('%I.%I', 'trade_compliance_assistant', 'seq_' || p_table_name)::regclass)::text, 6, '0'))::varchar
        $fn$;
    END IF;
END $do$;

-- ===== data_source : 데이터 출처 정보 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.data_source (
    data_source_code         varchar(30) NOT NULL,
    title                    varchar(200) NOT NULL,
    provider                 varchar(100) NOT NULL,
    url                      varchar(500) NOT NULL,
    license_note             varchar(100) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT data_source_pkey PRIMARY KEY (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.data_source IS '데이터 출처 정보';
COMMENT ON COLUMN trade_compliance_assistant.data_source.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.data_source.title IS '자료명';
COMMENT ON COLUMN trade_compliance_assistant.data_source.provider IS '제공 기관';
COMMENT ON COLUMN trade_compliance_assistant.data_source.url IS '출처 URL';
COMMENT ON COLUMN trade_compliance_assistant.data_source.license_note IS '이용 조건';
COMMENT ON COLUMN trade_compliance_assistant.data_source.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.data_source.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.data_source.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.data_source.update_user_id IS '수정자 ID';

-- ===== country : 국가·경제권 정보 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.country (
    country_code             varchar(3) NOT NULL,
    name_ko                  varchar(100) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT country_pkey PRIMARY KEY (country_code),
    CONSTRAINT ck_country_code CHECK (country_code ~ '^[A-Z]{2,3}$')
);
COMMENT ON TABLE trade_compliance_assistant.country IS '국가·경제권 정보';
COMMENT ON COLUMN trade_compliance_assistant.country.country_code IS '국가 코드';
COMMENT ON COLUMN trade_compliance_assistant.country.name_ko IS '국가명(한글)';
COMMENT ON COLUMN trade_compliance_assistant.country.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.country.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.country.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.country.update_user_id IS '수정자 ID';

-- ===== fta_agreement : FTA 협정 정보 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.fta_agreement (
    fta_agreement_code       varchar(10) NOT NULL,
    name_ko                  varchar(100) NOT NULL,
    effective_date           date,
    effective_date_raw       varchar(200) NOT NULL,
    psr_hs_version           varchar(6) NOT NULL,
    data_source_code         varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT fta_agreement_pkey PRIMARY KEY (fta_agreement_code),
    CONSTRAINT ck_fta_agreement_psr_hs_version CHECK (psr_hs_version IN ('HS2007','HS2012','HS2017','HS2022')),
    CONSTRAINT fk_fta_agreement_data_source FOREIGN KEY (data_source_code)
        REFERENCES trade_compliance_assistant.data_source (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.fta_agreement IS 'FTA 협정 정보';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.fta_agreement_code IS '협정 코드';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.name_ko IS '협정명(한글)';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.effective_date IS '발효일';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.effective_date_raw IS '발효일 원문';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.psr_hs_version IS '원산지기준 HS 버전';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement.update_user_id IS '수정자 ID';

-- ===== fta_agreement_country : 협정 당사국 매핑 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.fta_agreement_country (
    fta_agreement_code       varchar(10) NOT NULL,
    country_code             varchar(3) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT fta_agreement_country_pkey PRIMARY KEY (fta_agreement_code, country_code),
    CONSTRAINT fk_fta_agreement_country_agreement FOREIGN KEY (fta_agreement_code)
        REFERENCES trade_compliance_assistant.fta_agreement (fta_agreement_code),
    CONSTRAINT fk_fta_agreement_country_country FOREIGN KEY (country_code)
        REFERENCES trade_compliance_assistant.country (country_code)
);
COMMENT ON TABLE trade_compliance_assistant.fta_agreement_country IS '협정 당사국 매핑';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement_country.fta_agreement_code IS '협정 코드';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement_country.country_code IS '당사국 코드';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement_country.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement_country.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement_country.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.fta_agreement_country.update_user_id IS '수정자 ID';

-- ===== hs_code : HS 품목 코드 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.hs_code (
    hs_code                  varchar(10) NOT NULL,
    parent_hs_code           varchar(10),
    code_length              smallint GENERATED ALWAYS AS (length(hs_code)) STORED,
    hs_level                 varchar(20) NOT NULL,
    name_ko                  text,
    name_en                  text,
    hs_version               varchar(6) NOT NULL,
    valid_from               date,
    valid_to                 date,
    data_source_code         varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT hs_code_pkey PRIMARY KEY (hs_code),
    CONSTRAINT ck_hs_code_code CHECK (hs_code ~ '^[0-9]{2,10}$'),
    CONSTRAINT ck_hs_code_level CHECK (hs_level IN ('INTERNATIONAL','KR_NATIONAL')),
    CONSTRAINT ck_hs_code_parent CHECK (parent_hs_code IS NULL OR (parent_hs_code <> hs_code AND starts_with(hs_code, parent_hs_code))),
    CONSTRAINT ck_hs_code_period CHECK (valid_from IS NULL OR valid_to IS NULL OR valid_from <= valid_to),
    CONSTRAINT fk_hs_code_parent FOREIGN KEY (parent_hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code),
    CONSTRAINT fk_hs_code_data_source FOREIGN KEY (data_source_code)
        REFERENCES trade_compliance_assistant.data_source (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.hs_code IS 'HS 품목 코드';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.hs_code IS 'HS 코드';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.parent_hs_code IS '상위 HS 코드';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.code_length IS '코드 자릿수';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.hs_level IS '코드 체계 구분';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.name_ko IS '품목명(한글)';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.name_en IS '품목명(영문)';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.hs_version IS 'HS 버전';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.valid_from IS '적용 시작일';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.valid_to IS '적용 종료일';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.hs_code.update_user_id IS '수정자 ID';

-- ===== hs_code_correlation : HS 버전 연계 정보 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.hs_code_correlation (
    hs_code                  varchar(10) NOT NULL,
    target_hs_version        varchar(6) NOT NULL,
    target_hs_code           varchar(6) NOT NULL,
    relationship_type        varchar(3) NOT NULL,
    data_source_code         varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT hs_code_correlation_pkey PRIMARY KEY (hs_code, target_hs_version, target_hs_code),
    CONSTRAINT ck_hs_code_correlation_version CHECK (target_hs_version IN ('HS2007','HS2012','HS2017')),
    CONSTRAINT ck_hs_code_correlation_type CHECK (relationship_type IN ('1:1','1:n','n:1','n:n')),
    CONSTRAINT ck_hs_code_correlation_target CHECK (target_hs_code ~ '^[0-9]{6}$'),
    CONSTRAINT fk_hs_code_correlation_hs_code FOREIGN KEY (hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code),
    CONSTRAINT fk_hs_code_correlation_data_source FOREIGN KEY (data_source_code)
        REFERENCES trade_compliance_assistant.data_source (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.hs_code_correlation IS 'HS 버전 연계 정보';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.hs_code IS 'HS2022 코드(6자리)';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.target_hs_version IS '대상 HS 버전';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.target_hs_code IS '대상 버전 HS 코드';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.relationship_type IS '대응 유형';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.hs_code_correlation.update_user_id IS '수정자 ID';

-- ===== legal_reference : 분류 판단 근거 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.legal_reference (
    legal_reference_code     varchar(40) NOT NULL,
    reference_type           varchar(20) NOT NULL,
    label                    varchar(200) NOT NULL,
    related_hs_code          varchar(10),
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT legal_reference_pkey PRIMARY KEY (legal_reference_code),
    CONSTRAINT ck_legal_reference_type CHECK (reference_type IN ('GENERAL_RULE','NOTE','HEADING','EXPLANATORY_NOTE','STATUTE')),
    CONSTRAINT fk_legal_reference_hs_code FOREIGN KEY (related_hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code)
);
COMMENT ON TABLE trade_compliance_assistant.legal_reference IS '분류 판단 근거';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.legal_reference_code IS '판단 근거 코드';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.reference_type IS '근거 유형';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.label IS '근거 명칭';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.related_hs_code IS '관련 HS 코드';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.legal_reference.update_user_id IS '수정자 ID';

-- ===== classification_case : 품목분류 사례 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.classification_case (
    classification_case_id   varchar(20) DEFAULT trade_compliance_assistant.fn_get_biz_id('classification_case') NOT NULL,
    source_case_no           varchar(20) NOT NULL,
    reference_no             varchar(50) NOT NULL,
    agency                   varchar(100) NOT NULL,
    decision_date            date NOT NULL,
    decided_hs_code          varchar(10),
    subheading_hs_code       varchar(10) GENERATED ALWAYS AS (left(decided_hs_code, 6)) STORED,
    hs_version               varchar(6) NOT NULL,
    item_name                varchar(500) NOT NULL,
    description              text,
    decision_reason          text,
    source_url               varchar(500) NOT NULL,
    data_source_code         varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT classification_case_pkey PRIMARY KEY (classification_case_id),
    CONSTRAINT uk_classification_case_source_case_no UNIQUE (source_case_no),
    CONSTRAINT fk_classification_case_decided_hs FOREIGN KEY (decided_hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code),
    CONSTRAINT fk_classification_case_subheading_hs FOREIGN KEY (subheading_hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code),
    CONSTRAINT fk_classification_case_data_source FOREIGN KEY (data_source_code)
        REFERENCES trade_compliance_assistant.data_source (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.classification_case IS '품목분류 사례';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.classification_case_id IS '분류 사례 ID';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.source_case_no IS '원천 사례 번호';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.reference_no IS '문서 번호';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.agency IS '결정 기관';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.decision_date IS '결정일';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.decided_hs_code IS '결정 HS 코드';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.subheading_hs_code IS '결정 HS 6자리';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.hs_version IS 'HS 버전';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.item_name IS '물품명';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.description IS '물품 설명';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.decision_reason IS '결정 사유';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.source_url IS '원문 URL';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.classification_case.update_user_id IS '수정자 ID';

-- ===== classification_case_reference : 사례별 판단 근거 매핑 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.classification_case_reference (
    classification_case_id   varchar(20) NOT NULL,
    legal_reference_code     varchar(40) NOT NULL,
    evidence_excerpt         text NOT NULL,
    extraction_method        varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT classification_case_reference_pkey PRIMARY KEY (classification_case_id, legal_reference_code),
    CONSTRAINT fk_classification_case_reference_case FOREIGN KEY (classification_case_id)
        REFERENCES trade_compliance_assistant.classification_case (classification_case_id),
    CONSTRAINT fk_classification_case_reference_reference FOREIGN KEY (legal_reference_code)
        REFERENCES trade_compliance_assistant.legal_reference (legal_reference_code)
);
COMMENT ON TABLE trade_compliance_assistant.classification_case_reference IS '사례별 판단 근거 매핑';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.classification_case_id IS '분류 사례 ID';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.legal_reference_code IS '판단 근거 코드';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.evidence_excerpt IS '근거 발췌문';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.extraction_method IS '추출 방식';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.classification_case_reference.update_user_id IS '수정자 ID';

-- ===== tariff_rate : 국가별 관세율 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.tariff_rate (
    tariff_rate_id           varchar(20) DEFAULT trade_compliance_assistant.fn_get_biz_id('tariff_rate') NOT NULL,
    importer_country_code    varchar(3) NOT NULL,
    national_tariff_code     varchar(12) NOT NULL,
    hs_code                  varchar(10) GENERATED ALWAYS AS (left(national_tariff_code, 6)) STORED,
    rate_type                varchar(20) NOT NULL,
    fta_agreement_code       varchar(10),
    origin_country_code      varchar(3),
    rate_raw                 text NOT NULL,
    rate_percent             numeric(8,4),
    parse_note               varchar(100),
    item_name_en             text NOT NULL,
    tariff_period_raw        varchar(6) NOT NULL,
    hs_version               varchar(6) NOT NULL,
    source_file_name         varchar(200) NOT NULL,
    source_row_no            integer NOT NULL,
    source_column_name       varchar(100) NOT NULL,
    data_source_code         varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT tariff_rate_pkey PRIMARY KEY (tariff_rate_id),
    CONSTRAINT uk_tariff_rate_source UNIQUE (importer_country_code, source_file_name, source_row_no, source_column_name),
    CONSTRAINT ck_tariff_rate_code CHECK (national_tariff_code ~ '^[0-9]{6,12}$'),
    CONSTRAINT ck_tariff_rate_type CHECK (rate_type IN ('MFN','BASE','PROVISIONAL','FTA')),
    CONSTRAINT ck_tariff_rate_fta CHECK ((rate_type = 'FTA') = (fta_agreement_code IS NOT NULL)),
    CONSTRAINT ck_tariff_rate_origin CHECK ((rate_type = 'FTA') = (origin_country_code IS NOT NULL)),
    CONSTRAINT ck_tariff_rate_percent CHECK (rate_percent IS NULL OR rate_percent >= 0),
    CONSTRAINT ck_tariff_rate_period CHECK (tariff_period_raw ~ '^[0-9]{4}([0-9]{2})?$'),
    CONSTRAINT fk_tariff_rate_importer FOREIGN KEY (importer_country_code)
        REFERENCES trade_compliance_assistant.country (country_code),
    CONSTRAINT fk_tariff_rate_origin FOREIGN KEY (origin_country_code)
        REFERENCES trade_compliance_assistant.country (country_code),
    CONSTRAINT fk_tariff_rate_hs_code FOREIGN KEY (hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code),
    CONSTRAINT fk_tariff_rate_agreement FOREIGN KEY (fta_agreement_code)
        REFERENCES trade_compliance_assistant.fta_agreement (fta_agreement_code),
    CONSTRAINT fk_tariff_rate_data_source FOREIGN KEY (data_source_code)
        REFERENCES trade_compliance_assistant.data_source (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.tariff_rate IS '국가별 관세율';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.tariff_rate_id IS '관세율 ID';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.importer_country_code IS '수입국 코드';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.national_tariff_code IS '수입국 세번';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.hs_code IS 'HS 6자리 코드';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.rate_type IS '세율 유형';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.fta_agreement_code IS '협정 코드';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.origin_country_code IS '원산지국 코드';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.rate_raw IS '세율 원문';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.rate_percent IS '종가세율(%)';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.parse_note IS '세율 해석 비고';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.item_name_en IS '품목명(영문)';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.tariff_period_raw IS '세율표 기준 연월';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.hs_version IS 'HS 버전';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.source_file_name IS '원본 파일명';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.source_row_no IS '원본 행 번호';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.source_column_name IS '원본 컬럼명';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.tariff_rate.update_user_id IS '수정자 ID';

-- ===== origin_rule : 원산지결정기준 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.origin_rule (
    origin_rule_id           varchar(20) DEFAULT trade_compliance_assistant.fn_get_biz_id('origin_rule') NOT NULL,
    fta_agreement_code       varchar(10) NOT NULL,
    psr_hs_code              varchar(6) NOT NULL,
    rule_division_no         smallint NOT NULL,
    linked_hs_code           varchar(10),
    version_link_status      varchar(20) NOT NULL,
    correlation_detail       varchar(500) NOT NULL,
    item_name_ko             text NOT NULL,
    item_name_en             text,
    rule_text_ko             text NOT NULL,
    rule_text_en             text,
    source_query             varchar(200) NOT NULL,
    data_source_code         varchar(30) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT origin_rule_pkey PRIMARY KEY (origin_rule_id),
    CONSTRAINT uk_origin_rule_natural UNIQUE (fta_agreement_code, psr_hs_code, rule_division_no),
    CONSTRAINT ck_origin_rule_status CHECK (version_link_status IN ('same_version','verified_1to1','changed_not_linked')),
    CONSTRAINT ck_origin_rule_link CHECK ((version_link_status = 'changed_not_linked') = (linked_hs_code IS NULL)),
    CONSTRAINT ck_origin_rule_linked_code CHECK (linked_hs_code IS NULL OR linked_hs_code = psr_hs_code),
    CONSTRAINT fk_origin_rule_agreement FOREIGN KEY (fta_agreement_code)
        REFERENCES trade_compliance_assistant.fta_agreement (fta_agreement_code),
    CONSTRAINT fk_origin_rule_hs_code FOREIGN KEY (linked_hs_code)
        REFERENCES trade_compliance_assistant.hs_code (hs_code),
    CONSTRAINT fk_origin_rule_data_source FOREIGN KEY (data_source_code)
        REFERENCES trade_compliance_assistant.data_source (data_source_code)
);
COMMENT ON TABLE trade_compliance_assistant.origin_rule IS '원산지결정기준';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.origin_rule_id IS '원산지기준 ID';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.fta_agreement_code IS '협정 코드';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.psr_hs_code IS '협정 기준 품목번호';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.rule_division_no IS '품목 구분 번호';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.linked_hs_code IS '연결 HS2022 코드';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.version_link_status IS 'HS 버전 연결 상태';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.correlation_detail IS '연계표 대응 내역';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.item_name_ko IS '품목명(한글)';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.item_name_en IS '품목명(영문)';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.rule_text_ko IS '원산지기준(한글)';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.rule_text_en IS '원산지기준(영문)';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.source_query IS '원천 조회 조건';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.data_source_code IS '출처 코드';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule.update_user_id IS '수정자 ID';

-- ===== origin_rule_tag : 원산지기준 유형 태그 =====
CREATE TABLE IF NOT EXISTS trade_compliance_assistant.origin_rule_tag (
    origin_rule_id           varchar(20) NOT NULL,
    tag_code                 varchar(20) NOT NULL,
    create_date              timestamptz DEFAULT now() NOT NULL,
    create_user_id           varchar(50) NOT NULL,
    update_date              timestamptz DEFAULT now() NOT NULL,
    update_user_id           varchar(50) NOT NULL,
    CONSTRAINT origin_rule_tag_pkey PRIMARY KEY (origin_rule_id, tag_code),
    CONSTRAINT ck_origin_rule_tag_code CHECK (tag_code IN ('CC','CTH','CTSH','RVC','WO','ALTERNATIVE','EXCEPTION')),
    CONSTRAINT fk_origin_rule_tag_rule FOREIGN KEY (origin_rule_id)
        REFERENCES trade_compliance_assistant.origin_rule (origin_rule_id)
);
COMMENT ON TABLE trade_compliance_assistant.origin_rule_tag IS '원산지기준 유형 태그';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule_tag.origin_rule_id IS '원산지기준 ID';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule_tag.tag_code IS '기준 유형 태그';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule_tag.create_date IS '등록 일시';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule_tag.create_user_id IS '등록자 ID';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule_tag.update_date IS '수정 일시';
COMMENT ON COLUMN trade_compliance_assistant.origin_rule_tag.update_user_id IS '수정자 ID';

COMMIT;
