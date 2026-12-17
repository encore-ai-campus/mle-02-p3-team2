"""국가별 관세율(11개 관세 영역)과 한국 수입 관세율, 세율 구성 요소를 적재합니다 (현행 A-2 스키마).

선행: 관세 영역, HS 판본, 원천 파일(TCA_SOURCE_ARTIFACT)이 DB 에 등록되어 있어야 합니다. 이 도구는 만들지 않습니다.
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_tariff_data            # 읽기 전용 대조
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_tariff_data --execute  # 적재

세율 한 행은 원천 셀(파일·시트·행·열) 하나입니다. 이 네 값이 있으면 다시 넣지 않습니다.
국가별 세번은 관세 영역마다 별도 판본(TERRITORY_TARIFF)의 HS 코드로도 등록해 품명을 보존합니다.
기본 실행(dry-run)은 읽기 전용 트랜잭션에서 원천으로 만든 행을 DB 의 같은 셀과 컬럼 단위로 비교합니다.
유효기간은 시작일·종료일 모두 포함하는 YYYYMMDD 문자열입니다.
"""

import csv                                                                                                               # 가공된 세율 텍스트의 열과 원천 셀 키를 읽음
import gzip                                                                                                              # 압축 CSV를 행 단위로 열기
import io                                                                                                                # ZIP에서 읽은 XLSX 바이트를 파일형 객체로 변환
import zipfile                                                                                                           # 국가별 원본 XLSX를 담은 압축 파일 탐색
from collections import Counter                                                                                          # 부모 세율 형태와 컬럼별 차이 건수 집계
from datetime import date                                                                                                # 원천 날짜 형식 확인과 유효기간 문자열 변환
from collections.abc import Iterator                                                                                     # 제너레이터 반환 타입 표기

import openpyxl                                                                                                          # 국가별 실제 XLSX 머리글에서 열 번호 확인
import oracledb                                                                                                          # Oracle 연결·커서 타입 표기

from . import source_catalog as catalog                                                                                  # 관세율 로컬 원천 경로와 공개본 카탈로그
from .load_reference_data import clip                                                                                    # 세번 품명의 공백 정리와 길이 제한
from .tariff_rate_parser import parse_korean_rate, parse_rate                                                            # 국가별·한국 세율 원문을 구성 요소로 해석
from .tca_support import (BATCH_SIZE, RESEARCH_DATA, add_missing, allocate_ids, insert_rows, open_connection,
                          parse_arguments, select_map, sha256_bytes)                                                     # 원천 해시, 키 조회, ID 선발급과 배치 INSERT 공통 도구

csv.field_size_limit(10 ** 7)
PROCESSED = RESEARCH_DATA / "processed"                                                                                  # 압축 관세 원천 CSV가 있는 전처리 폴더
COUNTRY_RATE_FILES = ("tariff_rates_full.csv.gz", "tariff_rates_ext.csv.gz")
KR_SHEET_NAME = "2.12"                                                                                                   # 가공본이 읽은 시트 (통합 문서의 2번째)
KR_SHEET_NO, KR_RATE_COLUMN_NO = 2, 3                                                                                    # '관세율' 열
RCEP_ORIGIN_UNSPECIFIED = ("AUS", "MYS")                                                                                 # RCEP 열에 원산지 구분이 없는 수입국
KR_RELEASE_KEY, KR_HSK_EDITION_KEY, COUNTRY_RELEASE_KEY = "2026", "HSK2026", "20251231"
CELL_COLUMNS = ["SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO", "RATE_COL_NO"]
ENTRY_COLUMNS = [
    "EXPORT_COUNTRY_CD", "TERRITORY_KIND_CD", "TERRITORY_ID", "HS_EDITION_ID", "HS_CD", "IMPORT_COUNTRY_CD",
    "IMPORT_CUSTOMS_TERRITORY_KIND_CD", "IMPORT_CUSTOMS_TERRITORY_ID", "ORIGIN_COUNTRY_CD",
    "ORIGIN_CUSTOMS_TERRITORY_KIND_CD", "ORIGIN_CUSTOMS_TERRITORY_ID", "NATIONAL_CD_RAW", "RATE_KIND_CD",
    "RATE_FORM_CD", "AGREEMENT_LABEL", "USAGE_CD", "HS6_CD", "COMBINE_RULE_CD", "BASE_PRICE_AMT", "RATE_COL_LABEL",
    "USAGE_RAW", "UNIT_TAX_RAW", "BASE_PRICE_RAW", "BASIS_RAW", "ORIGIN_CONDITION", "OTHER_CONDITIONS",
    "RATE_EXPRESSION", "NOTE_TEXT", "VALID_START_DATE", "VALID_END_DATE"]
# 파서가 돌려주는 구성 요소 키 -> 컬럼 이름 (파서는 검증 도구·테스트도 쓰므로 그대로 둔다)
COMPONENT_NAMES = {"COMPONENT_KIND": "COMPONENT_KIND", "RATE_PERCENT": "RATE_PERCENT", "UNIT_AMOUNT": "UNIT_AMT",
                   "CURRENCY_CODE": "CURRENCY_CD", "QUANTITY_UNIT": "QTY_UNIT", "BASE_QUANTITY": "BASE_QTY",
                   "COMPONENT_EXPRESSION": "COMPONENT_EXPRESSION", "UNIT_BASIS_CODE": "UNIT_BASIS_CD",
                   "CONDITION_TEXT": "CONDITION_TEXT"}


# ==============================================================
# 압축 CSV를 문자열 스트림으로 열고 행 dict를 한 건씩 넘김
# yield from이 내부 CSV 반복자를 이어 주며 파일은 반복 종료 시 닫힌다.
# ==============================================================
def read_gzip(name: str) -> Iterator[dict[str, str]]:
    with gzip.open(PROCESSED / name, "rt", encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)                                                                                # CSV 행 반복자를 호출부에 이어 전달하고 파일은 반복 종료 시 닫음


# ==============================================================
# ZIP의 UTF-8 표시가 없는 이름을 CP437에서 CP949로 해석해 XLSX 멤버 이름을 맞춤
# ==============================================================
def zip_members(archive: zipfile.ZipFile) -> dict:
    """ZIP 안의 한글 파일 이름을 바로잡아 {이름: ZipInfo}."""
    return {(info.filename if info.flag_bits & 0x800 else info.filename.encode("cp437").decode("cp949")): info
            for info in archive.infolist()}                                                                              # UTF-8 플래그 유무에 따라 파일명을 해석하고 원본 ZipInfo 연결


# ==============================================================
# ZIP 내 XLSX의 첫 시트 머리글을 정리해 이름과 1부터 세는 원천 열 번호를 연결
# ==============================================================
def column_numbers(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> dict[str, int]:
    """국가 파일 첫 시트의 머리글 -> 열 번호(1부터). 가공본과 같게 줄바꿈과 앞뒤 공백을 없앤다."""
    book = openpyxl.load_workbook(io.BytesIO(archive.read(info)), read_only=True)                                        # ZIP 안 XLSX 바이트를 메모리에서 읽기 전용 Workbook으로 열기
    header = next(book.worksheets[0].iter_rows(values_only=True))                                                        # 첫 시트의 첫 행을 원천 헤더로 사용
    book.close()                                                                                                         # 헤더만 읽은 통합 문서 자원 해제
    numbers = {}                                                                                                         # 정리된 머리글과 1 기반 엑셀 열 번호 연결

    for number, value in enumerate(header, start=1):                                                                     # 실제 Excel 열 번호와 동일하게 1부터 순회
        name = str(value or "").strip().replace("\n", "").replace("\r", "")                                              # 개행과 양끝 공백을 제거해 CSV 열 표기와 비교
        numbers.setdefault(name, number)                                                                                 # 같은 이름의 중복 머리글은 최초 열 번호 유지
    return numbers                                                                                                       # 원천 열 위치를 호출부에 반환


# ==============================================================
# 두 압축 CSV의 국가 세율을 읽고 원본 XLSX에서 같은 머리글의 열 위치 검증
# ==============================================================
def read_country_rates() -> tuple[list[dict], dict[str, dict[str, int]]]:
    rows = [row for name in COUNTRY_RATE_FILES for row in read_gzip(name)]                                               # 두 압축 CSV의 모든 국가별 관세 행을 하나로 결합
    files = sorted({row["source_file"] for row in rows})                                                                 # 등장한 고유 원본 파일 이름을 결정적 순서로 정렬

    with zipfile.ZipFile(catalog.COUNTRY_TARIFF_ZIP) as archive:
        members = zip_members(archive)                                                                                   # 압축 파일의 경로를 입력 파일 이름과 연결
        columns = {name: column_numbers(archive, members[name]) for name in files}                                       # 원천 파일마다 실제 헤더 열 인덱스 계산

    for row in rows:                                                                                                     # 가공 CSV에 기록된 각 원천 셀 열이 원본 XLSX 헤더에도 있는지 대조
        assert row["source_column"] in columns[row["source_file"]], (row["source_file"], row["source_column"])           # 불일치하면 잘못된 원천 위치 적재를 막음
    return rows, columns                                                                                                 # 세율 레코드와 파일별 열 번호 맵 반환


# ==============================================================
# 선행 적재가 있어야 하는 업무 키를 조회하며 누락 시 임의로 만들지 않고 중단
# ==============================================================
def required(found: dict, key: tuple, label: str) -> object:
    if key not in found:
        raise LookupError(f"{label} {key} 가 DB 에 없습니다. 기준 데이터와 원천 파일을 먼저 등록해야 합니다.")                                     # 선행 기준 데이터가 없으면 추측 ID를 만들지 않고 중단
    return found[key]                                                                                                    # DB에서 확인된 식별자만 반환


# ==============================================================
# 현행 영역 코드 기준으로 Oracle 관세 영역 종류와 ID를 조회
# ==============================================================
def read_territories(connection: oracledb.Connection) -> dict[str, tuple[str, str]]:
    """{영역 코드: (TERRITORY_KIND_CD, TERRITORY_ID)}."""
    found = select_map(connection, "TCA_TERRITORY", ["TERRITORY_CD", "TERRITORY_KIND_CD"], "TERRITORY_ID")               # 관세 영역 코드·종류 키로 저장 ID 조회
    return {code: (kind, territory_id) for (code, kind), territory_id in found.items()}                                  # 호출부에서 코드만으로 영역 종류와 ID 접근


# ==============================================================
# 슬롯·공개본·파일 바이트 해시가 같은 원천 등록 ID를 확인
# ==============================================================
def find_artifact(connection: oracledb.Connection, slot: str, release_key: str, data: bytes) -> str:
    """등록된 원천 파일 행. 파일 내용이 등록 당시 해시와 다르면 중단한다."""
    found = select_map(connection, "TCA_SOURCE_ARTIFACT", ["ARTIFACT_SLOT", "RELEASE_KEY", "CONTENT_HASH"],
                       "SOURCE_ARTIFACT_ID")                                                                             # 파일 구분·공개본·내용 해시를 업무 키로 등록 ID 조회
    return required(found, (slot, release_key, sha256_bytes(data)), "원천 파일(슬롯·공개본·해시)")                                  # 바이트 내용이 DB 등록 해시와 같은 원천 파일만 선택


# ==============================================================
# 국가별 판본, 한국 HSK, 원본 파일과 유효한 코드 식별자를 Oracle에서 읽음
# ==============================================================
def read_context(connection: oracledb.Connection, rates: list[dict]) -> dict:
    """세율 행이 참조하는 ID 를 DB 에서 읽는다 (읽기만 한다)."""
    territories = read_territories(connection)                                                                           # 이미 등록된 관세 영역 ID 조회
    editions_found = select_map(connection, "TCA_HS_EDITION",
                                ["TERRITORY_KIND_CD", "TERRITORY_ID", "SCHEME_CD", "EDITION_KEY"], "HS_EDITION_ID")
    files = {row["source_file"]: row["importer"] for row in rates}                                                       # 원본 파일별 수입 관세 영역 매핑
    editions, artifacts = {}, {}                                                                                         # 수입 영역별 판본 ID와 원천 파일 ID

    with zipfile.ZipFile(catalog.COUNTRY_TARIFF_ZIP) as archive:
        members = zip_members(archive)                                                                                   # 압축 파일의 경로를 입력 파일 이름과 연결

        for name, territory in sorted(files.items()):                                                                    # 파일 이름 순서로 영역별 판본·artifact 정보를 구성
            years = "-".join(sorted({r["tariff_year"] for r in rates if r["importer"] == territory}))                    # 해당 영역의 고유 연도를 정렬 후 판본 키로 결합
            editions[territory] = required(editions_found,
                                           (*territories[territory], "TERRITORY_TARIFF", years), "HS 판본")
            artifacts[name] = find_artifact(connection, f"country_tariffs:{territory}", COUNTRY_RELEASE_KEY,
                                            archive.read(members[name]))                                                 # 원본 XLSX의 압축 해제 바이트 해시로 등록 파일 ID 확인
    hsk_edition = required(editions_found, (*territories["KOR"], "KOREAN_HSK", KR_HSK_EDITION_KEY), "HS 판본")             # 이미 등록된 한국 HSK 판본 ID 확보
    hsk_codes = {code for edition, code in select_map(connection, "TCA_HS_CD", ["HS_EDITION_ID", "HS_CD"])
                 if edition == hsk_edition}                                                                              # 해당 판본에 존재하는 코드만 국내 세율의 현행 연결 대상으로 구성
    kr_artifact = find_artifact(connection, "kr_tariff_by_item", KR_RELEASE_KEY, catalog.KR_TARIFF_FILE.read_bytes())    # 국내 원천 파일 전체 내용 해시로 artifact 연결
    return {"territories": territories, "editions": editions, "artifacts": artifacts, "hsk_edition": hsk_edition,
            "hsk_codes": hsk_codes, "kr_artifact": kr_artifact}                                                          # 이후 세율 행 생성에 필요한 조회 컨텍스트 반환


# ==============================================================
# ISO 날짜 문자열을 Oracle 유효기간 비교용 YYYYMMDD로 변환
# ==============================================================
def ymd(value: str) -> str:
    return date.fromisoformat(value).strftime("%Y%m%d")                                                                  # ISO 날짜를 유효기간 비교·저장에 쓰는 YYYYMMDD 문자열로 변환


# ==============================================================
# 파서 출력 키를 현행 세율 구성 요소의 컬럼명으로 변환
# ==============================================================
def rename_components(components: list[dict]) -> list[dict]:
    return [{column: part[key] for key, column in COMPONENT_NAMES.items()} for part in components]                       # 파서 출력 키를 기존 DB 컬럼명으로 바꾼 구성요소 목록


# ==============================================================
# 국가별 CSV의 원천 셀과 세율 문장을 부모 세율 행과 구성 요소에 매핑
# 원천에 적용 기간이 없으면 비우고 RCEP 일부 영역은 원산지 미표기 사유를 남긴다.
# ==============================================================
def country_entry(row: dict, columns: dict, context: dict) -> tuple[dict, list[dict]]:
    territory = row["importer"]                                                                                          # 세율 자료의 관세 영역 식별 코드
    parsed = parse_rate(territory, row["rate_raw"])                                                                      # 해당 국가·지역의 보수적 원문 세율 파싱
    origin_unclear = row["agreement_id"] == "RCEP" and territory in RCEP_ORIGIN_UNSPECIFIED                              # 두 영역은 원산지 코드가 빠진 RCEP 열로 분류
    code = row["national_code"]                                                                                          # 원천에 적힌 국가 관세 세번 원문
    kind, territory_id = context["territories"][territory]                                                               # 사전 조회한 관세 영역 종류 및 ID
    origin = None if origin_unclear else (row["origin"] or None)                                                         # 조건이 불명확하면 원산지 국가를 특정하지 않음
    entry = {                                                                                                            # 원천 셀 식별자와 원문, 파싱 결과를 세율 부모 행으로 구성
        "EXPORT_COUNTRY_CD": None, "TERRITORY_KIND_CD": kind, "TERRITORY_ID": territory_id,
        "HS_EDITION_ID": context["editions"][territory], "HS_CD": code,
        "IMPORT_COUNTRY_CD": None if territory == "EU" else territory,
        "IMPORT_CUSTOMS_TERRITORY_KIND_CD": kind, "IMPORT_CUSTOMS_TERRITORY_ID": territory_id,
        "ORIGIN_COUNTRY_CD": origin, "ORIGIN_CUSTOMS_TERRITORY_KIND_CD": None, "ORIGIN_CUSTOMS_TERRITORY_ID": None,
        "NATIONAL_CD_RAW": code, "RATE_KIND_CD": row["rate_type"], "RATE_FORM_CD": parsed["RATE_FORM_CODE"],
        "AGREEMENT_LABEL": row["agreement_id"] or None, "USAGE_CD": None, "HS6_CD": row["hs6"],
        "COMBINE_RULE_CD": parsed["COMBINE_RULE_CODE"], "BASE_PRICE_AMT": None,
        "RATE_COL_LABEL": row["source_column"][:200], "USAGE_RAW": None, "UNIT_TAX_RAW": None,
        "BASE_PRICE_RAW": None, "BASIS_RAW": row["tariff_year"],
        "ORIGIN_CONDITION": "원천 표의 협정세율 열에 원산지 구분이 없음" if origin_unclear else None,
        "OTHER_CONDITIONS": None, "RATE_EXPRESSION": row["rate_raw"], "NOTE_TEXT": row["note"] or None,
        "VALID_START_DATE": None, "VALID_END_DATE": None,                                                                # 원천에 시행 기간이 없다
        "SOURCE_ARTIFACT_ID": context["artifacts"][row["source_file"]], "SHEET_NO": 1,
        "ROW_NO": int(row["source_row"]), "RATE_COL_NO": columns[row["source_file"]][row["source_column"]],
    }
    return entry, rename_components(parsed["components"])                                                                # 부모 세율 행과 정규 컬럼명으로 바꾼 세율 구성요소 반환


# ==============================================================
# 한국 세율 CSV의 코드·원천 위치·원문·포함 유효기간을 적재 컬럼에 대응
# 조회한 HSK에 코드가 있을 때만 현행 판본 참조를 붙인다.
# ==============================================================
def korean_entry(row: dict, context: dict) -> tuple[dict, list[dict]]:
    percent, unit_tax, base_price = row["rate_percent"], row["unit_tax_amount"], row["base_price_amount"]                # 원문 CSV의 종가세·종량세·기준가격 값
    parsed = parse_korean_rate(percent, unit_tax, base_price)                                                            # 원천에 없는 결합 규칙은 추정하지 않는 한국 세율 해석
    values = [("관세율(%)", percent), ("단위당세액", unit_tax), ("기준가격", base_price)]                                            # 출력 원문을 재구성할 표시명·값 쌍
    code = row["hs_code"]                                                                                                # 국내 관세표의 HS 코드 문자열
    linked = code in context["hsk_codes"]                                                                                # 선택된 HSK 판본에 같은 코드가 있을 때만 판본 FK 연결
    scope = row["country_scope_code"]                                                                                    # 적용 국가 범위 원문 코드
    kind, territory_id = context["territories"]["KOR"]                                                                   # 수입 관세 영역은 대한민국으로 지정
    entry = {                                                                                                            # 검증된 코드 연결 여부와 원본 셀 위치를 포함한 부모 세율 행
        "EXPORT_COUNTRY_CD": None, "TERRITORY_KIND_CD": kind if linked else None,
        "TERRITORY_ID": territory_id if linked else None,
        "HS_EDITION_ID": context["hsk_edition"] if linked else None, "HS_CD": code if linked else None,
        "IMPORT_COUNTRY_CD": "KOR", "IMPORT_CUSTOMS_TERRITORY_KIND_CD": kind,
        "IMPORT_CUSTOMS_TERRITORY_ID": territory_id, "ORIGIN_COUNTRY_CD": None,
        "ORIGIN_CUSTOMS_TERRITORY_KIND_CD": None, "ORIGIN_CUSTOMS_TERRITORY_ID": None,
        "NATIONAL_CD_RAW": code, "RATE_KIND_CD": row["rate_code"], "RATE_FORM_CD": parsed["RATE_FORM_CODE"],
        "AGREEMENT_LABEL": None, "USAGE_CD": row["usage_rate_code"] or None, "HS6_CD": code[:6],
        "COMBINE_RULE_CD": parsed["COMBINE_RULE_CODE"],
        "BASE_PRICE_AMT": float(base_price) if base_price else None, "RATE_COL_LABEL": "관세율",
        "USAGE_RAW": row["usage_rate_code"] or None, "UNIT_TAX_RAW": unit_tax or None,
        "BASE_PRICE_RAW": base_price or None, "BASIS_RAW": f"{row['apply_start_date']}~{row['apply_end_date']}",
        "ORIGIN_CONDITION": f"적용국가구분 {scope}" if scope else None, "OTHER_CONDITIONS": None,
        "RATE_EXPRESSION": ", ".join(f"{name} {value}" for name, value in values if value) or "세율 값 없음",
        "NOTE_TEXT": None,
        "VALID_START_DATE": ymd(row["apply_start_date"]), "VALID_END_DATE": ymd(row["apply_end_date"]),
        "SOURCE_ARTIFACT_ID": context["kr_artifact"], "SHEET_NO": KR_SHEET_NO, "ROW_NO": int(row["source_row_no"]),
        "RATE_COL_NO": KR_RATE_COLUMN_NO,
    }
    return entry, rename_components(parsed["components"])                                                                # 세율 부모 행 및 파서 구성요소 반환


# ==============================================================
# 생성한 부모 세율과 구성 요소를 이미 저장된 같은 원천 셀과 비교
# 중복 셀·새 셀·컬럼 차이·DB에만 있는 셀의 건수와 예시를 돌려준다.
# ==============================================================
def compare_entries(connection: oracledb.Connection, pairs: list) -> dict:
    """원천으로 만든 행을 DB 의 같은 셀과 비교한다. 반환: 건수와 컬럼별 차이."""
    component_columns = list(COMPONENT_NAMES.values())                                                                   # DB 구성요소 비교에 필요한 열 이름 순서
    stored = {}                                                                                                          # 원천 셀 키를 기존 부모 ID와 열 값 튜플에 연결

    for row in select_map(connection, "TCA_TARIFF_ENTRY", ["TARIFF_ENTRY_ID", *CELL_COLUMNS, *ENTRY_COLUMNS]):
        stored[row[1:1 + len(CELL_COLUMNS)]] = (row[0], row[1 + len(CELL_COLUMNS):])                                     # SELECT 순서에 따라 원천 키·부모 ID·세율 컬럼 분리
    parts: dict[str, list] = {}                                                                                          # 부모 세율 ID별 기존 구성요소 행 목록

    for row in select_map(connection, "TCA_TARIFF_COMPONENT", ["TARIFF_ENTRY_ID", "COMPONENT_NO", *component_columns]):
        parts.setdefault(row[0], []).append(row[1:])                                                                     # 부모 ID 아래 구성요소 번호와 값들을 누적
    report = {"built": 0, "matched": 0, "new": 0, "different": Counter(), "component_different": 0,
              "duplicate_cell": 0, "samples": {}}
    seen = set()                                                                                                         # 이번 원천 입력에서 중복 셀을 한 번만 비교하기 위한 집합

    for entry, components in pairs:                                                                                      # 원천 변환 결과의 부모 행과 구성요소를 차례로 대조
        key = tuple(entry[column] for column in CELL_COLUMNS)                                                            # 파일·시트·행·열을 셀 단위 업무 키로 구성
        report["built"] += 1                                                                                             # 원천에서 생성한 후보 수 누적

        if key in seen:                                                                                                  # 원천 셀 중복은 보고에만 카운트하고 반복 비교에서 제외
            report["duplicate_cell"] += 1                                                                                # 이미 본 원천 셀은 중복 건수로만 보고
            continue                                                                                                     # 중복된 입력 레코드를 두 번 비교하지 않음
        seen.add(key)                                                                                                    # 이후 같은 키가 다시 나오면 중복으로 처리

        if key not in stored:
            report["new"] += 1                                                                                           # DB에 없는 원천 셀은 신규 추가 대상 건수로 계산
            continue                                                                                                     # 기존 행 컬럼 비교는 수행하지 않음
        entry_id, values = stored[key]                                                                                   # 기존 부모 ID와 저장 당시 세율 컬럼 튜플 확보
        differences = [(column, value, entry[column])
                       for column, value in zip(ENTRY_COLUMNS, values) if value != entry[column]]

        for column, old, new in differences:                                                                             # 컬럼 값 차이를 이름별로 집계
            report["different"][column] += 1                                                                             # 해당 컬럼의 불일치 행 수 증가
            report["samples"].setdefault(column, (key, old, new))                                                        # 컬럼별 첫 차이만 대표 예시로 보존
        built_parts = [(number, *(part[column] for column in component_columns))
                       for number, part in enumerate(components, start=1)]
        same_parts = sorted(parts.get(entry_id, [])) == built_parts                                                      # 구성요소 번호·값의 정렬된 목록이 일치하는지 비교
        report["component_different"] += not same_parts                                                                  # Python bool을 정수처럼 사용해 구성요소 차이 건수 누적
        report["matched"] += not differences and same_parts                                                              # 부모와 모든 구성요소가 같을 때만 완전 일치 수 증가
    report["only_in_db"] = sum(key not in seen for key in stored)                                                        # 이번 가공 원천에서 재현되지 않은 저장 셀의 건수만 보고
    return report                                                                                                        # 원천 중복·신규·차이 및 DB 단독 셀 요약 반환


# ==============================================================
# 국가별 세번을 영역 판본의 HS 코드 행과 직접 원천 위치 근거로 만듦
# ==============================================================
def hs_code_rows(national: dict, context: dict) -> tuple[list[dict], list[dict]]:
    """관세 영역 판본의 HS 코드 행과 근거 행."""
    codes, evidence = [], []                                                                                             # 관세 영역 판본 코드 행과 XLSX 원천 위치 근거 행

    for (territory, code), row in national.items():                                                                      # 수입 관세 영역과 국가 세번 조합별 대표 행 순회
        kind, territory_id = context["territories"][territory]                                                           # 사전 조회한 판본 범위 종류와 영역 ID
        base = {"TERRITORY_KIND_CD": kind, "TERRITORY_ID": territory_id,
                "HS_EDITION_ID": context["editions"][territory], "HS_CD": code}
        codes.append(base | {"NM_KO": None, "NM_EN": clip(row["item_name_en"]), "PARENT_HS_CD": None})                   # 국가별 품명 행과 기준 정보 딕셔너리를 병합
        evidence.append(base | {"SOURCE_ARTIFACT_ID": context["artifacts"][row["source_file"]], "SHEET_NO": 1,           # 같은 코드의 원본 파일 및 행 위치 근거 작성
                                "ROW_NO": int(row["source_row"]), "EVD_KIND": "DIRECT", "NM_KO": None,
                                "NM_EN": clip(row["item_name_en"]), "DERIVATION_VERSION": None})
    return codes, evidence                                                                                               # 판본별 HS 코드 및 직접 근거 목록 반환


# ==============================================================
# 원천 셀 복합 키가 미등록인 부모·자식 행을 배치 단위로 추가
# ==============================================================
def insert_entries(connection: oracledb.Connection, pairs, known: set) -> tuple[int, int]:
    """(entry, components) 중 원천 셀이 새로운 것만 넣고 (세율 수, 구성 요소 수)."""
    entry_count = component_count = 0                                                                                    # 커밋한 부모 세율과 구성요소 행 수
    batch: list = []                                                                                                     # 새 원천 셀의 부모 행·구성요소 입력 배치

                                                                                                                         # ==============================================================
                                                                                                                         # 부모 세율 ID를 발급하고 그 ID를 붙인 구성 요소를 같은 트랜잭션에서 커밋
                                                                                                                         # nonlocal을 통해 바깥 함수의 누적 건수를 갱신한다.
                                                                                                                         # 실행 분기의 채번은 현행 공통 함수 대신 기존 시퀀스 직접 호출 경로를 사용한다.
                                                                                                                         # ==============================================================
    def flush(cursor: oracledb.Cursor) -> None:
        nonlocal entry_count, component_count
        components = []                                                                                                  # 발급한 부모 ID를 포함하는 자식 행들을 누적

        for (entry, parts), new_id in zip(batch, allocate_ids(cursor, "TCA_TARIFF_ENTRY", len(batch))):                  # 부모 행과 시퀀스 ID를 같은 배치 순서로 결합
            entry["TARIFF_ENTRY_ID"] = new_id                                                                            # 부모 행 ID를 먼저 만들어 자식 구성 요소에 같은 값 사용
            components += [{"TARIFF_ENTRY_ID": new_id, "COMPONENT_NO": number, **part}
                           for number, part in enumerate(parts, start=1)]
        insert_rows(cursor, "TCA_TARIFF_ENTRY", [entry for entry, _ in batch])                                           # 먼저 부모 세율 행을 배치 삽입
        insert_rows(cursor, "TCA_TARIFF_COMPONENT", components)                                                          # 부모 ID를 연결한 구성요소 행 삽입
        connection.commit()                                                                                              # 세율과 구성 요소는 같은 트랜잭션
        entry_count += len(batch)                                                                                        # 성공적으로 커밋한 부모 세율 행 수 누적
        component_count += len(components)                                                                               # 성공적으로 커밋한 자식 구성요소 수 누적
        batch.clear()                                                                                                    # 동일 목록을 재사용하도록 커밋한 행 제거

    with connection.cursor() as cursor:

        for entry, parts in pairs:                                                                                       # 변환된 세율 원천 셀을 입력 순서대로 처리
            key = (entry["SOURCE_ARTIFACT_ID"], entry["SHEET_NO"], entry["ROW_NO"], entry["RATE_COL_NO"])                # 재실행 중복 판정에 쓸 출처 셀 키

            if key in known:                                                                                             # 현재 DB와 이번 입력의 두 종류 중복을 같은 원천 키 집합으로 건너뜀
                continue                                                                                                 # DB 또는 앞선 입력에서 이미 확인된 원천 셀은 재삽입하지 않음
            known.add(key)                                                                                               # 같은 실행 안에서 중복되는 셀도 막도록 키를 즉시 등록
            batch.append((entry, parts))                                                                                 # 부모·자식 데이터를 함께 배치에 넣음

            if len(batch) == BATCH_SIZE:
                flush(cursor)                                                                                            # 정해진 최대 배치에 도달하면 부모와 구성요소를 함께 삽입·커밋

                if entry_count % 50000 == 0:
                    print(f"    ... {entry_count:,}")                                                                    # 5만 부모 행 단위 진행 상황 출력

        if batch:
            flush(cursor)                                                                                                # 마지막 불완전 배치도 빠짐없이 삽입·커밋
    return entry_count, component_count                                                                                  # 이번 호출에서 실제 저장한 부모 및 자식 행 수 반환


# ==============================================================
# 원천 파싱 후 기본은 읽기 전용 DB 비교, --execute에서는 국가 세번과 근거를 추가하고 세율·구성 요소를 적재
# 판본·영역·파일 메타데이터는 미리 등록돼 있어야 한다. 기존 셀의 값 변경은 비교에서 보고하고 적재 시 덮어쓰지 않는다.
# ==============================================================
def main() -> None:
    args = parse_arguments("TCA 관세율 적재")                                                                                 # 실행 옵션에 따라 읽기 전용 대조 또는 DB 적재 선택
    rates, columns = read_country_rates()                                                                                # 국가별 가공 세율과 원본 XLSX의 실제 열 번호 로딩
    korean = list(read_gzip("kr_import_tariff_rates.csv.gz"))                                                            # 국내 가공 세율 CSV를 목록으로 읽음
    assert {row["source_sheet_name"] for row in korean} == {KR_SHEET_NAME}                                               # 파일에 기록된 원본 시트가 예상 시트 하나인지 확인
    files = {row["source_file"]: row["importer"] for row in rates}                                                       # 파일별 수입 영역 매핑을 만듦
    national: dict[tuple, dict] = {}                                                                                     # 영역·세번별 국가 품명 대표 행 저장

    for row in rates:
        national.setdefault((row["importer"], row["national_code"]), row)                                                # 중복 국가 세번은 최초 행의 품명을 대표로 유지
    forms = Counter(parse_rate(row["importer"], row["rate_raw"])["RATE_FORM_CODE"] for row in rates)                     # 국가별 세율 표현 종류 분포 집계
    korean_forms = Counter(parse_korean_rate(r["rate_percent"], r["unit_tax_amount"], r["base_price_amount"])
                           ["RATE_FORM_CODE"] for r in korean)
    clipped = sum(len(" ".join(row["item_name_en"].split())) > 1000 for row in national.values())                        # 공백 정리 후 1,000자를 넘는 국가 품명 수 집계
    print(f"국가별 세율 {len(rates):,} (영역 {len(files)}) 형태 {dict(forms)}")
    print(f"한국 세율 {len(korean):,} 형태 {dict(korean_forms)}")
    print(f"국가 세번 {len(national):,} (품명이 1000자를 넘어 자르는 것 {clipped})")

    with open_connection() as connection:

        if not args.execute:                                                                                             # 기본 모드는 원천 셀 비교만 수행하고 DB 변경은 금지

            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")                                                              # 기본 모드는 연결을 하되 세율 및 기준 데이터 조회를 읽기 전용으로 설정
        context = read_context(connection, rates)                                                                        # 선행 적재된 판본·영역·원천 파일 ID를 읽음
        code_rows, evidence_rows = hs_code_rows(national, context)                                                       # 국가별 세번 및 원본 위치 근거 행 구성

        if not args.execute:
            country = (country_entry(row, columns, context) for row in rates)                                            # 국가별 부모·구성요소를 지연 생성하는 제너레이터
            report = compare_entries(connection, [*country, *(korean_entry(row, context) for row in korean)])            # 원천에서 만든 두 자료형을 기존 DB 행과 컬럼 단위 대조
            stored_codes = select_map(connection, "TCA_HS_CD", ["HS_EDITION_ID", "HS_CD"])                               # DB에 이미 있는 판본별 국가 HS 코드 키 조회
            missing_codes = sum((row["HS_EDITION_ID"], row["HS_CD"]) not in stored_codes for row in code_rows)           # 코드 행 중 아직 적재되지 않은 개수 집계
            samples = report.pop("samples")                                                                              # 첫 차이 예시는 별도 출력에 쓰기 위해 요약 결과에서 분리
            report["different"] = dict(report["different"])                                                              # Counter를 로그·출력하기 쉬운 일반 dict로 변환
            print(f"DB 대조(세율): {report}")

            for column, sample in samples.items():
                print(f"  차이 예 {column}: {sample}")                                                                      # 컬럼별 첫 불일치 행과 기존·원천 값을 출력
            print(f"DB 대조(국가 세번): 원천 {len(code_rows):,} / DB 에 없음 {missing_codes:,}")
            print("dry-run: 저장하지 않았습니다.")
            return                                                                                                       # 읽기 전용 대조 결과를 출력하고 삽입 구간에 진입하지 않음

        add_missing(connection, "TCA_HS_CD", ["HS_EDITION_ID", "HS_CD"], code_rows)                                      # 기존 판본·코드 복합키 기준으로 국가 HS 코드 누락분 추가
        add_missing(connection, "TCA_HS_CD_EVD",
                    ["HS_EDITION_ID", "HS_CD", "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO"], evidence_rows)
        known = set(select_map(connection, "TCA_TARIFF_ENTRY", CELL_COLUMNS))                                            # 이미 존재하는 원천 셀 업무 키 집합
        added = insert_entries(connection, (country_entry(row, columns, context) for row in rates), known)               # 신규 국가별 세율과 구성요소를 셀 기준 추가
        print(f"  국가별 세율 신규 {added[0]:,} / 구성 요소 {added[1]:,}")
        added = insert_entries(connection, (korean_entry(row, context) for row in korean), known)                        # 같은 셀 키 집합을 이어 사용해 국내 세율 중복도 방지
        print(f"  한국 세율 신규 {added[0]:,} / 구성 요소 {added[1]:,}")


if __name__ == "__main__":
    main()
