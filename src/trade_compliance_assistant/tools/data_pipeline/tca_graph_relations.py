"""Oracle 논리 관계 88개가 Neo4j 그래프에서 어떻게 처리되는지 한곳에 정리한 표 (데이터 전용 모듈).

변환 도구(build_tca_graph)는 이 표로 코드명 속성을 만들고, 검증 도구(verify_tca_graph)는 이 표로
"Oracle 의 논리 관계 88개가 빠짐없이 처리 방식과 사유를 갖는지", "관계 생성으로 표시된 것은 건수가 맞는지"를 확인한다.
처리 방식: 관계 생성 / 속성 보존(값은 속성으로 남기고 별도 관계는 만들지 않음) / 구조 흡수(1:1 부속 행을 노드에 합침)
         / 코드명 속성(공통코드 이름을 속성으로 비정규화) / 미변환(이번 승인 범위 밖)
"""

# 공통코드 참조 31개: 관계 ID -> (원본 테이블, 컬럼, 공통코드 그룹 ID). 컬럼 값의 이름을 '<컬럼>_name' 속성으로 붙인다.
CODE_COLUMNS = {
    "C01": ("TERRITORY", "TERRITORY_KIND_CD", "TERRITORY_KIND"), "C02": ("HS_EDITION", "SCHEME_CD", "HS_SCHEME"),
    "C03": ("HS_CD_EVD", "EVD_KIND", "HS_EVD_KIND"), "C04": ("CLSF_DCSN", "DCSN_KIND_CD", "CLSF_DCSN_KIND"),
    "C05": ("CLSF_DCSN", "DCSN_STATUS_CD", "CLSF_DCSN_STATUS"), "C06": ("CLSF_DCSN", "GOODS_UNIT_CD", "GOODS_UNIT"),
    "C07": ("CLSF_DCSN", "GOODS_FORM_CD", "GOODS_FORM"), "C08": ("CLSF_DCSN", "HEADING_RESULT_CD", "HEADING_RESULT"),
    "C09": ("CLSF_DCSN", "REVIEW_STATE", "CLSF_REVIEW_STATE"), "C10": ("CLSF_DCSN_EVD", "EVD_ROLE", "CLSF_EVD_ROLE"),
    "C11": ("CLSF_DCSN_ITEM", "ITEM_SCOPE_CD", "ITEM_SCOPE"), "C12": ("CLSF_DCSN_ITEM", "CD_ROLE_CD", "HS_CD_ROLE"),
    "C13": ("CLSF_DCSN_ITEM", "CURRENT_MATCH_CD", "HS_MATCH_RESULT"), "C14": ("DOC", "DOC_KIND", "DOC_KIND"),
    "C15": ("DOC", "PROCESS_STATE", "DOC_PROCESS_STATE"), "C16": ("DOC_ARTIFACT", "ARTIFACT_ROLE", "DOC_ARTIFACT_ROLE"),
    "C17": ("DOC_LOC", "LOC_KIND", "DOC_LOC_KIND"), "C18": ("SOURCE_ARTIFACT", "FILE_FORMAT", "FILE_FORMAT"),
    "C19": ("SOURCE_ARTIFACT", "COLLECTION_METHOD", "COLLECTION_METHOD"), "C20": ("SOURCE_ARTIFACT", "REVIEW_STATE", "SOURCE_REVIEW_STATE"),
    "C21": ("SOURCE_TERMS", "DCSN_CD", "TERMS_DCSN"), "C22": ("TARIFF_COMPONENT", "COMPONENT_KIND", "TARIFF_COMP_KIND"),
    "C23": ("TARIFF_COMPONENT", "UNIT_BASIS_CD", "UNIT_BASIS"), "C24": ("TARIFF_ENTRY", "RATE_FORM_CD", "RATE_FORM"),
    "C25": ("TARIFF_ENTRY", "COMBINE_RULE_CD", "COMBINE_RULE"), "C26": ("TARIFF_ENTRY", "RATE_KIND_CD", "TARIFF_RATE_KIND"),
    "C27": ("TRADE_MEASURE", "DIRECTION_CD", "TRADE_DIRECTION"), "C28": ("TRADE_MEASURE", "MEASURE_TYPE_CD", "MEASURE_TYPE"),
    "C29": ("STRATEGIC_CONTROL", "CONTROL_SCHEME", "CONTROL_SCHEME"), "C30": ("TARIFF_COMPONENT", "CURRENCY_CD", "CURRENCY"),
    "C31": ("TARIFF_ENTRY", "USAGE_CD", "KR_USAGE_RATE"),
}

# 공통코드 이름을 붙이는 대상: 원본 테이블 -> 그래프 요소 (설명용)
CODE_TARGET = {
    "TERRITORY": "TCA_TERRITORY", "HS_EDITION": "TCA_HS_EDITION", "HS_CD_EVD": "TCA_HS_CODE", "CLSF_DCSN": "TCA_DECISION",
    "CLSF_DCSN_EVD": "TCA_EVIDENCED_BY 관계", "CLSF_DCSN_ITEM": "TCA_DECISION_ITEM", "DOC": "TCA_DOC",
    "DOC_ARTIFACT": "TCA_FROM_ARTIFACT(DOC->ARTIFACT) 관계", "DOC_LOC": "TCA_LOC", "SOURCE_ARTIFACT": "TCA_ARTIFACT",
    "SOURCE_TERMS": "TCA_SOURCE", "TARIFF_COMPONENT": "TCA_TARIFF_SET.code_names_json", "TARIFF_ENTRY": "TCA_TARIFF_SET.code_names_json",
}

# 테이블 간 논리 관계 L01~L56: 관계 ID -> (처리 방식, 그래프 요소, 사유, 건수 검증에 쓰는 관계 이름 또는 None)
RELATIONS = {
    "L01": ("관계 생성", "TCA_DECIDED_IN", "결정의 관세 영역", "decided_in"),
    "L02": ("관계 생성", "TCA_FROM_SOURCE(DECISION->SOURCE)", "결정의 출처", "decision_from_source"),
    "L03": ("관계 생성", "TCA_EVIDENCED_BY", "결정과 근거 위치. 근거 행은 관계로 흡수하고 evd_no·evd_role 을 속성으로 둠", "evidenced_by"),
    "L04": ("속성 보존", "TCA_EVIDENCED_BY.item_no", "근거의 품목 번호는 현재 전부 NULL(결정 단위 근거). 값이 있으면 관계 속성으로 보존", None),
    "L05": ("관계 생성", "TCA_EVIDENCED_BY", "근거가 가리키는 원문 위치", "evidenced_by"),
    "L06": ("관계 생성", "TCA_HAS_ITEM", "결정과 결정 품목(PK 승계)", "has_item"),
    "L07": ("관계 생성", "TCA_DECIDED_AS / TCA_PREVIOUSLY_AS (+속성 hs_cd·hs_cd_raw)", "현행 코드 완전 일치(EXACT)만 관계로 만든다. 그 외는 hs_cd_raw·current_match_cd 속성으로 보존", "decided_as"),
    "L08": ("관계 생성", "TCA_HAS_COUNTRY", "영역에 속한 국가", "has_country"),
    "L09": ("관계 생성", "TCA_HAS_COUNTRY", "영역에 속한 국가 (rel_seq 로 구분, 유효기간·범위 메모는 관계 속성)", "has_country"),
    "L10": ("관계 생성", "TCA_FROM_SOURCE(DOC->SOURCE)", "문서의 출처", "doc_from_source"),
    "L11": ("구조 흡수", "TCA_FROM_ARTIFACT(DOC->ARTIFACT)", "문서-원천 파일 연결 행을 관계로 만들고 artifact_role 을 속성으로 둠", "doc_from_artifact"),
    "L12": ("관계 생성", "TCA_FROM_ARTIFACT(DOC->ARTIFACT)", "문서의 원천 파일", "doc_from_artifact"),
    "L13": ("관계 생성", "TCA_OF_DOC(CHUNK->DOC)", "청크가 속한 문서", "chunk_of_doc"),
    "L14": ("관계 생성", "TCA_CHUNK_STARTS_AT", "청크의 첫 위치", "chunk_starts_at"),
    "L15": ("관계 생성", "TCA_CHUNK_ENDS_AT", "청크의 끝 위치", "chunk_ends_at"),
    "L16": ("관계 생성", "TCA_OF_DOC(LOC->DOC)", "위치가 속한 문서", "loc_of_doc"),
    "L17": ("관계 생성", "TCA_PART_OF", "위치 계층(자식->부모)", "part_of"),
    "L18": ("관계 생성", "TCA_FROM_ARTIFACT(LOC->ARTIFACT)", "위치의 원천 파일(source_artifact_id 속성도 보존)", "loc_from_artifact"),
    "L19": ("관계 생성", "TCA_IN_EDITION", "코드가 속한 HS 판본", "in_edition"),
    "L20": ("관계 생성", "TCA_PARENT_OF", "HS 코드 계층(같은 판본 안에서 부모->자식)", "parent_of"),
    "L21": ("구조 흡수", "TCA_HS_CODE 속성(sheet_no·row_no·evd_kind 등)", "HS 코드와 원천 증빙은 1:1 이므로 코드 노드에 합침", None),
    "L22": ("관계 생성", "TCA_FROM_ARTIFACT(HS_CODE->ARTIFACT)", "코드의 원천 파일", "hs_from_artifact"),
    "L23": ("관계 생성", "TCA_EDITION_OF", "HS 판본이 속한 영역", "edition_of"),
    "L24": ("관계 생성", "TCA_CONTAINED_IN", "압축 파일 등 컨테이너 원천", "contained_in"),
    "L25": ("관계 생성", "TCA_FROM_SOURCE(ARTIFACT->SOURCE)", "원천 파일의 출처", "artifact_from_source"),
    "L26": ("구조 흡수", "TCA_ARTIFACT.terms_no, TCA_SOURCE 의 이용 조건", "약관은 출처 노드에 최신 조건으로 합치고 파일이 가리키는 약관 번호는 속성으로 보존", None),
    "L27": ("구조 흡수", "TCA_SOURCE", "약관 행은 출처 노드에 합침(출처당 1건)", None),
    "L28": ("미변환", "-", "표준품명은 이번 승인 범위 밖(후속 결정)", None),
    "L29": ("미변환", "-", "표준품명 규격은 이번 승인 범위 밖(후속 결정)", None),
    "L30": ("미변환", "-", "표준품명 규격 원천은 이번 승인 범위 밖(후속 결정)", None),
    "L31": ("미변환", "-", "전략물자 연결은 이번 승인 범위 밖(후속 결정)", None),
    "L32": ("미변환", "-", "전략물자 통제는 이번 승인 범위 밖(후속 결정)", None),
    "L33": ("미변환", "-", "전략물자 연결 증빙은 이번 승인 범위 밖(후속 결정)", None),
    "L34": ("미변환", "-", "전략물자 연결 증빙 원천은 이번 승인 범위 밖(후속 결정)", None),
    "L35": ("구조 흡수", "TCA_TARIFF_CODE.rates_json 의 components", "구성 요소는 세율 JSON 안에 PK(구성 번호)와 함께 보존(M3)", None),
    "L36": ("속성 보존", "TCA_TARIFF_CODE.rates_json(export_country_cd)", "수출국 코드는 JSON 값으로 보존, 국가 노드 존재는 검증 도구가 확인", None),
    "L37": ("관계 생성", "TCA_RATE_FOR", "세번 노드와 HS 코드(판본 포함 복합 키)", "rate_for"),
    "L38": ("속성 보존", "TCA_TARIFF_SET.entry_constants_json(import_country_cd)", "수입국 코드는 영역 공통 값 또는 JSON 으로 보존, 국가 노드 존재는 검증 도구가 확인", None),
    "L39": ("관계 생성", "TCA_IMPORT_INTO", "수입 관세 영역(영역 공통 값이면 영역 노드에서 관계로 연결)", "import_into"),
    "L40": ("속성 보존", "TCA_TARIFF_CODE.rates_json(origin_country_cd)", "원산국 코드는 JSON 값으로 보존, 국가 노드 존재는 검증 도구가 확인", None),
    "L41": ("속성 보존", "TCA_TARIFF_CODE.rates_json(origin_customs_territory_*)", "원산 영역 코드는 JSON 값으로 보존, 영역 노드 존재는 검증 도구가 확인", None),
    "L42": ("관계 생성", "TCA_FROM_ARTIFACT(TARIFF_SET->ARTIFACT)", "세율의 원천 파일(영역 단위)", "tariff_from_artifact"),
    "L43": ("미변환", "-", "무역 조치는 이번 승인 범위 밖(REVIEW, 후속 결정)", None),
    "L44": ("미변환", "-", "무역 조치 부과국은 이번 승인 범위 밖", None),
    "L45": ("미변환", "-", "무역 조치 부과 영역은 이번 승인 범위 밖", None),
    "L46": ("미변환", "-", "무역 조치 증빙 원천은 이번 승인 범위 밖", None),
    "L47": ("미변환", "-", "무역 조치 증빙은 이번 승인 범위 밖", None),
    "L48": ("미변환", "-", "무역 조치 대상국은 이번 승인 범위 밖", None),
    "L49": ("미변환", "-", "무역 조치 대상 영역은 이번 승인 범위 밖", None),
    "L50": ("미변환", "-", "무역 조치 대상은 이번 승인 범위 밖", None),
    "L51": ("관계 생성", "TCA_OF_DOC(PAGE->DOC)", "페이지가 속한 문서", "page_of_doc"),
    "L52": ("속성 보존", "TCA_PAGE.source_artifact_id", "페이지의 원천 파일은 속성으로 보존(문서-원천 관계로 도달 가능)", None),
    "L53": ("미변환", "-", "고정 길이 청크(FIXED_CHUNK)는 NOT_USE 이고 RAG 에서 쓰지 않음", None),
    "L54": ("관계 생성", "TCA_ON_PAGE(CHUNK->PAGE)", "청크가 걸친 페이지", "chunk_on_page"),
    "L55": ("관계 생성", "TCA_ON_PAGE(CHUNK->PAGE)", "청크가 걸친 페이지(양끝 모두 존재)", "chunk_on_page"),
    "L56": ("관계 생성", "TCA_ON_PAGE(LOC->PAGE)", "위치가 있는 페이지", "loc_on_page"),
    "COMMON_CODE": ("구조 흡수", "공통코드 이름 속성", "공통코드 값은 노드 속성에 이름을 붙이는 데에만 쓰고 별도 노드로 두지 않음", None),
}


def disposition(relation_id: str) -> tuple[str, str, str, str | None]:
    """논리 관계 ID 하나의 (처리 방식, 그래프 요소, 사유, 건수 검증 관계 이름)을 돌려준다."""
    if relation_id in RELATIONS:
        return RELATIONS[relation_id]                 # 테이블 간 관계는 위 표에서 직접 조회
    table, column, group = CODE_COLUMNS[relation_id]  # 공통코드 참조는 (테이블, 컬럼, 그룹) 로 설명 생성
    target = CODE_TARGET.get(table)                   # 이름을 붙이는 그래프 요소

    if target is None:
        return ("미변환", "-", f"{table} 은 이번 승인 범위 밖이라 변환하지 않음", None)
    return ("코드명 속성", f"{target} 의 {column.lower()}_name", f"공통코드 그룹 {group} 의 이름을 비정규화", None)
