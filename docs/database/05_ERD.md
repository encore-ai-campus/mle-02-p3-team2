# 05. ERD

Mermaid ERD. 수정할 때는 이 문서와 [04 테이블 정의서](04_테이블_정의서.md), DDL 을 함께 고친다.

- `||` 필수 부모(1), `|o` 선택 부모(0..1), `o{` 자식 0..N
- 실선: 식별 관계(부모 키가 자식 PK 에 포함) · 점선: 비식별 관계
- 공통 관리 컬럼 4개는 생략
- `FK` 표시는 **논리 참조**다. 물리 FK 는 없어 DBeaver ERD 에는 관계선이 그려지지 않는다. 관계는 이 문서를 본다.

## 1. 전체 관계 (키 컬럼만)

`data_source` 참조선은 가독성을 위해 3절에 분리했다.

```mermaid
erDiagram
    fta_agreement ||--o{ fta_agreement_country : "fta_agreement_code"
    country ||--o{ fta_agreement_country : "country_code"
    hs_code |o..o{ hs_code : "hs_version, parent_hs_code"
    hs_code ||--o{ hs_code_correlation : "hs_version, hs_code"
    hs_code |o..o{ legal_reference : "related_hs_version, related_hs_code"
    hs_code |o..o{ classification_case : "hs_version, decided_hs_code"
    hs_code |o..o{ classification_case : "hs_version, subheading_hs_code"
    classification_case ||--o{ classification_case_reference : "classification_case_id"
    legal_reference ||--o{ classification_case_reference : "legal_reference_code"
    country ||--o{ tariff_rate : "importer_country_code"
    country |o..o{ tariff_rate : "origin_country_code"
    hs_code ||..o{ tariff_rate : "hs_version, hs_code"
    fta_agreement |o..o{ tariff_rate : "fta_agreement_code"
    fta_agreement ||--o{ origin_rule : "fta_agreement_code"
    hs_code |o..o{ origin_rule : "linked_hs_version, linked_hs_code"
    origin_rule ||--o{ origin_rule_tag : "fta_agreement_code, origin_rule_id"
    country {
        varchar country_code PK
    }
    fta_agreement {
        varchar fta_agreement_code PK
        varchar data_source_code FK
    }
    fta_agreement_country {
        varchar fta_agreement_code PK, FK
        varchar country_code PK, FK
    }
    hs_code {
        varchar hs_version PK
        varchar hs_code PK
        varchar parent_hs_code FK
        varchar data_source_code FK
    }
    hs_code_correlation {
        varchar hs_version PK, FK
        varchar hs_code PK, FK
        varchar target_hs_version PK
        varchar target_hs_code PK
        varchar data_source_code FK
    }
    legal_reference {
        varchar legal_reference_code PK
        varchar related_hs_version FK
        varchar related_hs_code FK
    }
    classification_case {
        varchar classification_case_id PK
        varchar source_case_no UK
        varchar hs_version FK
        varchar decided_hs_code FK
        varchar subheading_hs_code FK
        varchar data_source_code FK
    }
    classification_case_reference {
        varchar classification_case_id PK, FK
        varchar legal_reference_code PK, FK
    }
    tariff_rate {
        varchar importer_country_code PK, FK, UK
        varchar tariff_rate_id PK, UK
        varchar hs_version FK
        varchar hs_code FK
        varchar fta_agreement_code FK
        varchar origin_country_code FK
        varchar source_file_name UK
        integer source_row_no UK
        varchar source_column_name UK
        varchar data_source_code FK
    }
    origin_rule {
        varchar fta_agreement_code PK, FK, UK
        varchar origin_rule_id PK, UK
        varchar psr_hs_code UK
        smallint rule_division_no UK
        varchar linked_hs_version FK
        varchar linked_hs_code FK
        varchar data_source_code FK
    }
    origin_rule_tag {
        varchar fta_agreement_code PK, FK
        varchar origin_rule_id PK, FK
        varchar tag_code PK
    }
```

## 2. 전체 컬럼

```mermaid
erDiagram
    data_source {
        varchar data_source_code PK
        varchar title
        varchar provider
        varchar url
        varchar license_note
    }
    country {
        varchar country_code PK
        varchar name_ko
    }
    fta_agreement {
        varchar fta_agreement_code PK
        varchar name_ko
        date effective_date
        varchar effective_date_raw
        varchar psr_hs_version
        varchar data_source_code FK
    }
    fta_agreement_country {
        varchar fta_agreement_code PK, FK
        varchar country_code PK, FK
    }
    hs_code {
        varchar hs_version PK
        varchar hs_code PK
        varchar parent_hs_code FK
        smallint code_length
        varchar hs_level
        text name_ko
        text name_en
        date valid_from
        date valid_to
        varchar data_source_code FK
    }
    hs_code_correlation {
        varchar hs_version PK, FK
        varchar hs_code PK, FK
        varchar target_hs_version PK
        varchar target_hs_code PK
        varchar relationship_type
        varchar data_source_code FK
    }
    legal_reference {
        varchar legal_reference_code PK
        varchar reference_type
        varchar label
        varchar related_hs_version FK
        varchar related_hs_code FK
    }
    classification_case {
        varchar classification_case_id PK
        varchar source_case_no UK
        varchar reference_no
        varchar agency
        date decision_date
        varchar decided_hs_code FK
        varchar subheading_hs_code FK
        varchar hs_version
        varchar item_name
        text description
        text decision_reason
        varchar source_url
        varchar data_source_code FK
    }
    classification_case_reference {
        varchar classification_case_id PK, FK
        varchar legal_reference_code PK, FK
        text evidence_excerpt
        varchar extraction_method
    }
    tariff_rate {
        varchar importer_country_code PK, FK, UK
        varchar tariff_rate_id PK, UK
        varchar national_tariff_code
        varchar hs_code FK
        varchar rate_type
        varchar fta_agreement_code FK
        varchar origin_country_code FK
        text rate_raw
        numeric rate_percent
        varchar parse_note
        text item_name_en
        varchar tariff_period_raw
        varchar hs_version
        varchar source_file_name UK
        integer source_row_no UK
        varchar source_column_name UK
        varchar data_source_code FK
    }
    origin_rule {
        varchar fta_agreement_code PK, FK, UK
        varchar origin_rule_id PK, UK
        varchar psr_hs_code UK
        smallint rule_division_no UK
        varchar linked_hs_version FK
        varchar linked_hs_code FK
        varchar version_link_status
        varchar correlation_detail
        text item_name_ko
        text item_name_en
        text rule_text_ko
        text rule_text_en
        varchar source_query
        varchar data_source_code FK
    }
    origin_rule_tag {
        varchar fta_agreement_code PK, FK
        varchar origin_rule_id PK, FK
        varchar tag_code PK
    }
```

## 3. 출처 참조

```mermaid
erDiagram
    data_source ||..o{ fta_agreement : "data_source_code"
    data_source ||..o{ hs_code : "data_source_code"
    data_source ||..o{ hs_code_correlation : "data_source_code"
    data_source ||..o{ classification_case : "data_source_code"
    data_source ||..o{ tariff_rate : "data_source_code"
    data_source ||..o{ origin_rule : "data_source_code"
```
