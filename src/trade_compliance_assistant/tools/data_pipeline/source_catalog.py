"""적재에 쓰는 공식 원천의 목록입니다. 이용 조건을 확인한 자료만 둡니다.

CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표는 이용 조건 문제로 쓰지 않습니다.
"""

from datetime import date, datetime, timedelta, timezone                                                                               # 공개본·검토일과 파일 수정 시간의 KST 해석
from pathlib import Path                                                                                                               # 파일 경로 타입 표기

import oracledb                                                                                                                        # Oracle 연결·커서 타입 표기

from .tca_support import PROJECT_ROOT, RAW_DATA, RESEARCH_DATA, add_missing, sha256_bytes                                              # 저장소 경로·누락 행 저장·원천 해시 계산을 공통 사용

KST = timezone(timedelta(hours=9))                                                                                                     # 원천 파일 시각을 한국 표준시로 표시할 시간대
REVIEWED_AT = datetime(2026, 12, 11, tzinfo=KST)                                                                                       # 이용 조건을 확인한 날
KOGL_URL = "https://www.kogl.or.kr/info/licenseType1.do"                                                                               # 공공누리 이용 조건 확인 페이지
COPYRIGHT_LAW_URL = "https://www.law.go.kr/법령/저작권법"                                                                                    # 국가 저작물 보호 제외 근거 법령
PORTAL_POLICY_URL = "https://www.data.go.kr/ugs/selectPortalPolicyView.do"                                                             # 공공데이터포털 일반 이용 조건
REFERENCE_ONLY = "법적 효력이 없는 참고자료이며 해당 국가의 원문 규정이 우선합니다."                                                                               # 외국 관세율을 확정 판단으로 오인하지 않게 화면에 전달할 주의문

# key -> (자료명, 제공 기관, URL, 이용 조건 URL, 확인 근거, 화면에 알릴 주의)
SOURCES = {                                                                                                                            # 적재 시 출처 테이블과 이용 조건 이력에 반영할 검토 완료 원천만 선언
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

NOTICE_FILE = RAW_DATA / "notice" / "classification_change_notice_2026-55.pdf"                                                         # 관세청 분류 변경고시 원본 PDF 위치
SCHEDULE_FILE = RAW_DATA / "tariff_schedule" / "customs_act_tariff_schedule_20221231.hwp"                                              # 관세법 별표의 2022-12-31 개정 원본 HWP
COUNTRY_FILE = RAW_DATA / "country_codes" / "mofa_country_codes.csv"                                                                   # 국가 코드 매핑 CSV 원본 경로
HS_CODE_FILE = RESEARCH_DATA / "raw" / "hs_code_kr.xlsx"                                                                               # 국내 HS 품목명 자료 경로
HS_UNIT_FILE = RESEARCH_DATA / "raw" / "hs_unit_names.xlsx"                                                                            # 단위별 HS 품목명 자료 경로
COUNTRY_TARIFF_ZIP = RESEARCH_DATA / "raw" / "country_tariffs.zip"                                                                     # 외국 관세율 원천 압축 파일 경로
KR_TARIFF_FILE = RESEARCH_DATA / "raw" / "open" / "kr_tariff_by_item.xlsx"                                                             # 국내 수입 관세율표 원천 경로

# slot -> (출처, 파일, 원본 URL, 공개본 키, 공개본 표기, 원천 기준일)
FILES = {                                                                                                                              # 로더가 선택할 슬롯과 출처·공개판·기준일 메타데이터 연결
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


# ==============================================================
# 원천 파일 수정 시간을 KST로 표현해 수집 시각 필드에 사용
# ==============================================================
def collected_at(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, KST)                                                                           # 파일 시스템 수정 시각을 KST로 변환해 수집 시각으로 사용


# ==============================================================
# 출처 키로 부모 행을 추가하고 해당 원천의 1번 이용 조건을 기록
# 기존 키는 유지하며 이후 원천 파일 행에 필요한 출처 ID를 반환한다.
# ==============================================================
def ensure_sources(connection: oracledb.Connection) -> dict[str, str]:
    """출처와 이용 조건(1번 판정)을 넣고 {SOURCE_KEY: DATA_SOURCE_ID} 를 돌려준다."""
    rows = [{"SOURCE_KEY": key, "SOURCE_TITLE": item[0], "PROVIDER_NAME": item[1], "SOURCE_URL": item[2]}                              # 고정 카탈로그를 출처 테이블 적재 행으로 변환
            for key, item in SOURCES.items()]                                                                                          # 출처 코드별 메타데이터를 DB 로더가 받는 행 dict로 변환
    known, _ = add_missing(connection, "TCA_DATA_SOURCE", ["SOURCE_KEY"], rows, "DATA_SOURCE_ID")                                      # 이미 있는 SOURCE_KEY는 유지하고 신규 출처만 부모 테이블에 추가
    ids = {key[0]: value for key, value in known.items()}                                                                              # 업무 키 튜플을 출처 문자열 키로 평탄화
    terms = [{"DATA_SOURCE_ID": ids[key], "TERMS_NO": 1, "DECISION_CODE": "ALLOWED", "REVIEWED_AT": REVIEWED_AT,                       # 검토한 데이터 이용 허용 조건과 근거를 출처별로 구성
              "EFFECTIVE_AT": REVIEWED_AT, "TERMS_URL": item[3], "TERMS_EVIDENCE": item[4],
              "ATTRIBUTION_TEXT": f"출처: {item[1]} 「{item[0]}」", "DISPLAY_NOTICE": item[5], "SQL_ALLOWED": 1,
              "RAG_ALLOWED": 1, "EMBEDDING_ALLOWED": 1, "GRAPH_ALLOWED": 1, "EVALUATION_ALLOWED": 1,
              "REDISTRIBUTION_ALLOWED": 1} for key, item in SOURCES.items()]                                                           # 검토 결과로 각 원천의 SQL·RAG·임베딩·그래프·평가·재배포 허용값 기록
    add_missing(connection, "TCA_SOURCE_TERMS", ["DATA_SOURCE_ID", "TERMS_NO"], terms)                                                 # 부모 출처의 ID를 이용 조건의 키로 전달
    return ids                                                                                                                         # 새로 등록했거나 이미 존재하는 출처 ID 맵 반환


# ==============================================================
# 원천 파일 경로·내용·공개본 정보를 TCA_SOURCE_ARTIFACT용 행으로 변환
# 파일 위치는 저장소 상대 경로, 내용 확인은 원본 바이트 해시를 사용한다.
# ==============================================================
def artifact_row(source_id: str, slot: str, path: Path, url: str, release: tuple, data: bytes, **extra) -> dict:
    key, label, as_of = release                                                                                                        # 공개판 키·화면 표시명·자료 기준일을 튜플 언패킹
    return {"ARTIFACT_SLOT": slot, "FILE_NAME": path.name, "MEMBER_PATH": None,                                                        # 파일·공개본·해시·수집시각을 artifact 행으로 묶음
            "FILE_FORMAT": path.suffix.lstrip(".").upper(), "ORIGINAL_URL": url,
            "STORAGE_URI": path.relative_to(PROJECT_ROOT).as_posix(), "CONTENT_HASH": sha256_bytes(data),
            "BYTE_SIZE": len(data), "COLLECTED_AT": collected_at(path), "DATA_SOURCE_ID": source_id,
            "CONTAINER_SOURCE_ARTIFACT_ID": None, "RELEASE_KEY": key, "RELEASE_LABEL": label, "SOURCE_AS_OF": as_of,
            "COLLECTION_METHOD": "FILE_DOWNLOAD", "REVIEW_STATE": "VERIFIED", "TERMS_NO": 1, **extra}                                  # 공통 파일 출처 속성에 호출자가 제공한 추가 필드를 병합


# ==============================================================
# 슬롯에서 파일을 찾아 읽고 기존 업무 키와 중복하지 않는 파일 행을 추가
# 반환하는 슬롯별 원천 ID를 문서·판본·세율의 근거 키로 이어 쓴다.
# ==============================================================
def ensure_artifacts(connection: oracledb.Connection, source_ids: dict[str, str], slots: list[str]) -> dict[str, str]:
    """원천 파일 행을 넣고 {slot: SOURCE_ARTIFACT_ID} 를 돌려준다. 파일이 없으면 오류."""
    rows = []                                                                                                                          # 요청 슬롯별로 구성한 원천 파일 행을 모음

    for slot in slots:                                                                                                                 # 로더가 요구한 파일 슬롯의 순서를 유지
        source, path, url, *release = FILES[slot]                                                                                      # 출처·경로·URL을 먼저 꺼내고 나머지 판본 메타데이터는 별도 목록으로 모음
        rows.append(artifact_row(source_ids[source], slot, path, url, tuple(release), path.read_bytes()))                              # 실제 파일 바이트·해시·원천 ID를 묶은 artifact 행 추가
    known, _ = add_missing(connection, "TCA_SOURCE_ARTIFACT", ["DATA_SOURCE_ID", "RELEASE_KEY", "ARTIFACT_SLOT"],                      # 출처·공개판·슬롯 업무 키로 파일 행 중복 방지
                           rows, "SOURCE_ARTIFACT_ID")
    return {row["ARTIFACT_SLOT"]: known[(row["DATA_SOURCE_ID"], row["RELEASE_KEY"], row["ARTIFACT_SLOT"])] for row in rows}            # 슬롯별로 DB에서 확인된 SOURCE_ARTIFACT_ID를 연결해 반환
