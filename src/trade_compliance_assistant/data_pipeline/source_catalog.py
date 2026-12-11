"""적재에 쓰는 공식 원천의 목록입니다. 이용 조건을 확인한 자료만 둡니다.

CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표는 이용 조건 문제로 쓰지 않습니다.
"""

from datetime import date, datetime, timedelta, timezone

from .tca_support import PROJECT_ROOT, RAW_DATA, RESEARCH_DATA, add_missing, sha256_bytes

KST = timezone(timedelta(hours=9))
REVIEWED_AT = datetime(2026, 12, 11, tzinfo=KST)                    # 이용 조건을 확인한 날
KOGL_URL = "https://www.kogl.or.kr/info/licenseType1.do"
COPYRIGHT_LAW_URL = "https://www.law.go.kr/법령/저작권법"
PORTAL_POLICY_URL = "https://www.data.go.kr/ugs/selectPortalPolicyView.do"
REFERENCE_ONLY = "법적 효력이 없는 참고자료이며 해당 국가의 원문 규정이 우선합니다."

# key -> (자료명, 제공 기관, URL, 이용 조건 URL, 확인 근거, 화면에 알릴 주의)
SOURCES = {
    "SRC_HS_KR": ("관세청_HS부호_20260101", "관세청", "https://www.data.go.kr/data/15049722/fileData.do",
                  KOGL_URL, "공공누리 제1유형 (출처표시)", None),
    "SRC_HS_UNIT": ("관세청_HS부호 단위별 품목명_20260101", "관세청", "https://www.data.go.kr/data/15130660/fileData.do",
                    KOGL_URL, "공공누리 제1유형 (출처표시)", None),
    "SRC_TARIFF": ("관세청_국가별 관세율표_20251231", "관세청", "https://www.data.go.kr/data/15051176/fileData.do",
                   KOGL_URL, "공공누리 제1유형 (출처표시)", REFERENCE_ONLY),
    "SRC_KR_TARIFF": ("관세청_품목번호별 관세율표", "관세청", "https://www.data.go.kr/data/15051179/fileData.do",
                      KOGL_URL, "공공누리 제1유형 (출처표시)", "세율 구분 부호의 뜻은 확인되지 않았습니다."),
    "SRC_COUNTRY": ("외교부_국가_지역별 표준코드", "외교부", "https://www.data.go.kr/data/15076566/fileData.do",
                    PORTAL_POLICY_URL, "공공데이터포털 표기: 이용허락범위 제한 없음", None),
    "SRC_CLASS_NOTICE": ("수출입물품 등에 대한 품목분류 변경고시", "관세청",
                         "https://www.law.go.kr/행정규칙/수출입물품등에대한품목분류변경고시",
                         COPYRIGHT_LAW_URL, "국가의 고시: 저작권법 제7조 제2호의 보호받지 못하는 저작물",
                         "기존 분류를 바꾼 결정만 담습니다."),
    "SRC_TARIFF_SCHEDULE": ("관세법 [별표] 관세율표", "대한민국", "https://www.law.go.kr/법령/관세법",
                            COPYRIGHT_LAW_URL, "법령: 저작권법 제7조 제1호의 보호받지 못하는 저작물", None),
}

NOTICE_FILE = RAW_DATA / "notice" / "classification_change_notice_2026-55.pdf"
SCHEDULE_FILE = RAW_DATA / "tariff_schedule" / "customs_act_tariff_schedule_20221231.hwp"
COUNTRY_FILE = RAW_DATA / "country_codes" / "mofa_country_codes.csv"
HS_CODE_FILE = RESEARCH_DATA / "raw" / "hs_code_kr.xlsx"
HS_UNIT_FILE = RESEARCH_DATA / "raw" / "hs_unit_names.xlsx"
COUNTRY_TARIFF_ZIP = RESEARCH_DATA / "raw" / "country_tariffs.zip"
KR_TARIFF_FILE = RESEARCH_DATA / "raw" / "open" / "kr_tariff_by_item.xlsx"

# slot -> (출처, 파일, 원본 URL, 공개본 키, 공개본 표기, 원천 기준일)
FILES = {
    "hs_code_kr": ("SRC_HS_KR", HS_CODE_FILE, SOURCES["SRC_HS_KR"][2], "20260101", "2026-01-01 기준", date(2026, 1, 1)),
    "hs_unit_names": ("SRC_HS_UNIT", HS_UNIT_FILE, SOURCES["SRC_HS_UNIT"][2], "20260101", "2026-01-01 기준", date(2026, 1, 1)),
    "country_tariffs": ("SRC_TARIFF", COUNTRY_TARIFF_ZIP, SOURCES["SRC_TARIFF"][2], "20251231", "2025-12-31 기준", date(2025, 12, 31)),
    "kr_tariff_by_item": ("SRC_KR_TARIFF", KR_TARIFF_FILE, SOURCES["SRC_KR_TARIFF"][2], "2026", "2026년 적용분", None),
    "country_codes": ("SRC_COUNTRY", COUNTRY_FILE, SOURCES["SRC_COUNTRY"][2], "20260728", "2026-07-28 수정본", date(2026, 7, 28)),
    "class_notice_pdf": ("SRC_CLASS_NOTICE", NOTICE_FILE, "https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593",
                         "2026-55", "관세청고시 제2026-55호", date(2026, 9, 14)),
    "tariff_schedule_hwp": ("SRC_TARIFF_SCHEDULE", SCHEDULE_FILE,
                            "http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp",
                            "20221231", "2022-12-31 개정 별표", date(2022, 12, 31)),
}


def collected_at(path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, KST)


def ensure_sources(connection) -> dict[str, str]:
    """출처와 이용 조건(1번 판정)을 넣고 {SOURCE_KEY: DATA_SOURCE_ID} 를 돌려준다."""
    rows = [{"SOURCE_KEY": key, "SOURCE_TITLE": item[0], "PROVIDER_NAME": item[1], "SOURCE_URL": item[2]}
            for key, item in SOURCES.items()]
    known, _ = add_missing(connection, "TCA_DATA_SOURCE", ["SOURCE_KEY"], rows, "DATA_SOURCE_ID")
    ids = {key[0]: value for key, value in known.items()}
    terms = [{"DATA_SOURCE_ID": ids[key], "TERMS_NO": 1, "DECISION_CODE": "ALLOWED", "REVIEWED_AT": REVIEWED_AT,
              "EFFECTIVE_AT": REVIEWED_AT, "TERMS_URL": item[3], "TERMS_EVIDENCE": item[4],
              "ATTRIBUTION_TEXT": f"출처: {item[1]} 「{item[0]}」", "DISPLAY_NOTICE": item[5], "SQL_ALLOWED": 1,
              "RAG_ALLOWED": 1, "EMBEDDING_ALLOWED": 1, "GRAPH_ALLOWED": 1, "EVALUATION_ALLOWED": 1,
              "REDISTRIBUTION_ALLOWED": 1} for key, item in SOURCES.items()]
    add_missing(connection, "TCA_SOURCE_TERMS", ["DATA_SOURCE_ID", "TERMS_NO"], terms)
    return ids


def artifact_row(source_id: str, slot: str, path, url: str, release: tuple, data: bytes, **extra) -> dict:
    key, label, as_of = release
    return {"ARTIFACT_SLOT": slot, "FILE_NAME": path.name, "MEMBER_PATH": None,
            "FILE_FORMAT": path.suffix.lstrip(".").upper(), "ORIGINAL_URL": url,
            "STORAGE_URI": path.relative_to(PROJECT_ROOT).as_posix(), "CONTENT_HASH": sha256_bytes(data),
            "BYTE_SIZE": len(data), "COLLECTED_AT": collected_at(path), "DATA_SOURCE_ID": source_id,
            "CONTAINER_SOURCE_ARTIFACT_ID": None, "RELEASE_KEY": key, "RELEASE_LABEL": label, "SOURCE_AS_OF": as_of,
            "COLLECTION_METHOD": "FILE_DOWNLOAD", "REVIEW_STATE": "VERIFIED", "TERMS_NO": 1, **extra}


def ensure_artifacts(connection, source_ids: dict[str, str], slots: list[str]) -> dict[str, str]:
    """원천 파일 행을 넣고 {slot: SOURCE_ARTIFACT_ID} 를 돌려준다. 파일이 없으면 오류."""
    rows = []

    for slot in slots:
        source, path, url, *release = FILES[slot]
        rows.append(artifact_row(source_ids[source], slot, path, url, tuple(release), path.read_bytes()))
    known, _ = add_missing(connection, "TCA_SOURCE_ARTIFACT", ["DATA_SOURCE_ID", "RELEASE_KEY", "ARTIFACT_SLOT"],
                           rows, "SOURCE_ARTIFACT_ID")
    return {row["ARTIFACT_SLOT"]: known[(row["DATA_SOURCE_ID"], row["RELEASE_KEY"], row["ARTIFACT_SLOT"])] for row in rows}
