"""출처·원천 파일, 국가, 관세 영역, HS 품목표 판본과 코드를 적재합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_reference_data            # 건수 확인
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_reference_data --execute  # 적재

HS 코드는 두 판본으로 넣습니다.
- 국제 HS(HS2022): 2~6자리
- 한국 HSK(HSK2026): 2~10자리 전체
코드마다 원천 XLSX 의 시트·행을 근거로 남깁니다. 10자리의 앞 6자리로 보완한 소호는 DERIVED 로 표시합니다.
"""

import csv                                                                                                                 # BOM이 있을 수 있는 국가와 가공 HS 코드 CSV 파싱
from datetime import date                                                                                                  # 국제·한국 HS 판본의 적용 날짜 구성
from pathlib import Path                                                                                                   # 파일 경로 타입 표기

import openpyxl                                                                                                            # 원천 XLSX 각 시트의 실제 품명 위치 조회
import oracledb                                                                                                            # Oracle 연결·커서 타입 표기

from . import source_catalog as catalog                                                                                    # 공개본과 기준 원천 경로 및 적재 메타데이터
from .tca_support import RESEARCH_DATA, add_missing, open_connection, parse_arguments                                      # 실행 플래그·계정 확인·누락 행 저장 지원

# 관세율 자료가 있는 관세 영역: 코드 -> 국가 코드(EU 는 국가가 아니므로 None)
TARIFF_TERRITORIES = {"KOR": "KOR", "USA": "USA", "EU": None, "CHN": "CHN", "VNM": "VNM", "JPN": "JPN", "IND": "IND",      # 관세율 데이터가 등록될 국가·EU 영역 목록
                      "TWN": "TWN", "MEX": "MEX", "SGP": "SGP", "AUS": "AUS", "MYS": "MYS"}
PREFIX_DERIVATION = "prefix6-v1"                                                                                           # 10자리 앞 6자리에서 보완한 소호


# ==============================================================
# 외교부 CSV를 읽어 국가 이름과 ISO 코드를 표준 컬럼 행으로 변환
# BOM을 허용하고 ISO2·ISO3 중 하나라도 없으면 그 행을 보고한 뒤 제외한다.
# ==============================================================
def read_countries() -> list[dict]:
    """원천에 3자리·2자리 코드가 모두 있는 행만. 빈 값을 추측해 채우지 않는다."""
    with catalog.COUNTRY_FILE.open(encoding="utf-8-sig", newline="") as handle:                                            # UTF-8 BOM을 처리하는 CSV 파일 컨텍스트
        rows = list(csv.DictReader(handle))                                                                                # UTF-8 BOM을 허용해 헤더명을 보존하면서 CSV 행을 딕셔너리로 읽음
    skipped = [row["한글국가명"] for row in rows if not (row["ISO3자리"].strip() and row["ISO2자리"].strip())]                      # ISO 2·3자리 중 하나라도 없는 국가명 수집

    if skipped:                                                                                                            # 필수 코드가 비어 행을 제외한 경우만 사용자가 확인할 수 있게 보고
        print(f"국가 코드가 비어 제외한 원천 행: {', '.join(skipped)}")
    return [{"COUNTRY_CODE": row["ISO3자리"].strip(), "COUNTRY_ALPHA2_CODE": row["ISO2자리"].strip(),                          # ISO3을 업무 국가 코드로 사용하고 ISO2도 별도 보존
             "COUNTRY_NUMERIC_CODE": row["ISO숫자"].strip().zfill(3) if row["ISO숫자"].strip() else None,
             "NAME_KO": row["한글국가명"].strip(), "NAME_EN": row["영문국가명"].strip(),
             "OFFICIAL_REFERENCE_URL": catalog.SOURCES["SRC_COUNTRY"][2]}
            for row in rows if row["ISO3자리"].strip() and row["ISO2자리"].strip()]                                            # 두 코드가 모두 존재하는 원천 행만 적재 대상화


# ==============================================================
# 국가 코드 또는 EU 관세동맹을 관세율 조회의 관세 영역 행으로 변환
# ==============================================================
def territory_rows(countries: list[dict]) -> list[dict]:
    by_code = {row["COUNTRY_CODE"]: row for row in countries}                                                              # 국가 코드를 키로 빠르게 참조할 입력 맵
    rows = []                                                                                                              # 국가 관세 영역과 EU 관세 동맹 영역 결과

    for code, country in TARIFF_TERRITORIES.items():                                                                       # 관세율 원천을 보유한 국가·지역 매핑을 순회

        if country:                                                                                                        # 국가 ISO 코드가 있으면 국가 영역이고 None이면 별도 EU 관세동맹 영역
            item = by_code[country]                                                                                        # 국가 코드 기준으로 앞서 파싱한 표시 이름 및 출처 링크 조회
            rows.append({"TERRITORY_SCHEME": "COUNTRY", "TERRITORY_CODE": code, "NAME_KO": item["NAME_KO"],                # 개별 국가는 COUNTRY 영역으로 저장
                         "NAME_EN": item["NAME_EN"], "OFFICIAL_REFERENCE_URL": item["OFFICIAL_REFERENCE_URL"]})
        else:
            rows.append({"TERRITORY_SCHEME": "CUSTOMS_UNION", "TERRITORY_CODE": "EU", "NAME_KO": "유럽연합",                   # EU는 단일 국가가 아닌 관세동맹으로 별도 표시
                         "NAME_EN": "European Union", "OFFICIAL_REFERENCE_URL": "https://european-union.europa.eu/"})
    return rows                                                                                                            # 적재할 영역 행 목록 반환


# ==============================================================
# 연구 가공 CSV에서 코드·품명·부모 코드와 원천 식별자를 읽음
# ==============================================================
def read_hs_codes() -> list[dict]:
    with (RESEARCH_DATA / "processed" / "hs_codes.csv").open(encoding="utf-8-sig", newline="") as handle:                  # 전처리된 코드 CSV의 파일 수명 관리
        return list(csv.DictReader(handle))                                                                                # 전처리된 HS 코드 CSV를 헤더 기반 행 딕셔너리로 반환


# ==============================================================
# 원천 XLSX를 읽기 전용으로 열어 코드별 시트·행·국영문명 위치를 색인
# ==============================================================
def sheet_positions(path: str | Path) -> dict[str, list[tuple[int, int, str | None, str | None]]]:
    """{코드: [(시트 번호, 행 번호, 한글명, 영문명)]}. 첫 행은 머리글이다."""
    found: dict[str, list] = {}                                                                                            # 코드별 XLSX 시트·행·한글·영문 품명 위치 목록
    book = openpyxl.load_workbook(path, read_only=True)                                                                    # 대용량 원천을 수정하지 않고 순차 읽기 모드로 열기
    name_columns = None                                                                                                    # 각 시트 헤더에서 찾아 둘 이름 열 인덱스 쌍

    for sheet_no, sheet in enumerate(book.worksheets, start=1):                                                            # 시트 번호를 원본 표기처럼 1부터 부여하며 순회
        rows = sheet.iter_rows(values_only=True)                                                                           # 셀 객체 대신 값 튜플을 스트리밍으로 순회
        header = [str(value) for value in next(rows)]                                                                      # 첫 행을 문자열 헤더로 바꿔 열 이름을 검색
        name_columns = (header.index("한글품목명"), header.index("영문품목명"))                                                      # 품명 컬럼의 0 기반 인덱스 저장

        for row_no, row in enumerate(rows, start=2):                                                                       # 첫 머리글 다음 실제 행 번호는 2부터 시작

            if row[0] is not None:                                                                                         # 코드 값이 있는 XLSX 데이터 행만 위치 색인에 추가
                found.setdefault(str(row[0]).strip(), []).append(                                                          # 같은 코드가 여러 위치에 있으면 모든 근거 위치 누적
                    (sheet_no, row_no, row[name_columns[0]], row[name_columns[1]]))                                        # 원천 시트·행과 한글·영문명 저장
    book.close()                                                                                                           # 읽기 전용 통합 문서 파일 자원 해제
    return found                                                                                                           # 코드별 원천 위치 인덱스 반환


# ==============================================================
# 연속 공백을 정리하고 컬럼 상한을 적용
# 값이 없거나 정리 결과가 비면 None을 반환한다.
# ==============================================================
def clip(value: object, limit: int = 1000) -> str | None:
    text = " ".join(str(value).split()) if value else ""                                                                   # 값이 있을 때만 문자열화하고 연속 공백을 하나로 정리
    return text[:limit] or None                                                                                            # DB 컬럼 상한까지만 보존하고 빈 결과는 None으로 표현


# ==============================================================
# 가공 코드와 원천 XLSX 위치를 묶어 판본별 코드·근거를 생성
# 국제 HS는 6자리 이하, 한국 HSK에는 전체 코드를 넣고 접두사 파생 근거는 직접 근거와 구분한다.
# ==============================================================
def build_hs_rows(codes: list[dict]) -> tuple[list[dict], list[dict], int]:
    """(코드 행, 근거 행, 근거를 찾지 못한 코드 수). 판본은 EDITION 키로 표시하고 저장할 때 ID 로 바꾼다."""
    direct = {"SRC_HS_KR": sheet_positions(catalog.HS_CODE_FILE), "SRC_HS_UNIT": sheet_positions(catalog.HS_UNIT_FILE)}    # 한국 HS 코드와 단위명 원천의 직접 위치 색인
    slots = {"SRC_HS_KR": "hs_code_kr", "SRC_HS_UNIT": "hs_unit_names"}                                                    # 원천 식별자를 artifact 키에 연결
    first_by_prefix: dict[str, tuple] = {}                                                                                 # 6자리 접두사에서 파생한 코드가 참조할 대표 원천 위치

    for code, positions in sorted(direct["SRC_HS_KR"].items()):                                                            # 정렬 순서로 접두사별 대표 근거 선택을 재현 가능하게 함
        first_by_prefix.setdefault(code[:6], positions[0])                                                                 # 정렬된 원천에서 6자리 접두사별 첫 위치를 파생 근거로 채택
    known = {row["hs_code"] for row in codes}                                                                              # 전체 가공 파일에 실제로 존재하는 코드 집합
    code_rows, evidence_rows, missing = [], [], 0                                                                          # 판본 코드, 원천 근거, 근거 누락 수를 각각 누적

    for row in codes:                                                                                                      # 전처리 코드마다 대상 판본과 원천 근거를 계산
        code, source = row["hs_code"], row["source_id"]                                                                    # 코드 문자열과 출처 ID 분해
        editions = ["HSK2026"] + (["HS2022"] if len(code) <= 6 else [])                                                    # 국제 HS는 6자리 이하, 한국 HSK는 전체 코드로 판본 대상화
        parent = row["parent_code"] or None                                                                                # 빈 부모 표기는 None으로 통일

        if source == "SRC_HS_KR_PREFIX":                                                                                   # 국제 원천에서 보완된 한국 6자리 접두사인지 구분
            position = first_by_prefix.get(code)                                                                           # 접두사 코드에 대응하는 대표 한국 HS 원천 위치 사용
            slot, kind, version = "hs_code_kr", "DERIVED", PREFIX_DERIVATION                                               # 파생 근거와 파생 규칙 버전을 명시
        else:
            position = (direct[source].get(code) or [None])[0]                                                             # 해당 코드의 직접 원천 위치 중 첫 번째만 선택
            slot, kind, version = slots[source], "DIRECT", None                                                            # 원천 직접 일치이므로 파생 규칙 버전은 없음

        for edition in editions:                                                                                           # 적용 대상 판본마다 코드 행과 근거 행을 각각 구성
            code_rows.append({"EDITION": edition, "HS_CODE": code, "NAME_KO": clip(row["name_ko"]),                        # 판본·코드·정리된 품명 및 부모 코드를 저장 대상으로 구성
                              "NAME_EN": clip(row["name_en"]),
                              "PARENT_HS_CODE": parent if parent in known else None})

            if position is None:                                                                                           # 코드 행은 마련하되 확인할 수 없는 XLSX 위치는 근거로 등록하지 않음
                missing += 1                                                                                               # 코드 행은 유지하되 XLSX 원천 위치를 찾지 못한 수를 집계
                continue                                                                                                   # 확인되지 않은 근거 행을 만들지 않음
            evidence_rows.append({"EDITION": edition, "HS_CODE": code, "SLOT": slot, "SHEET_NO": position[0],              # 확인된 원천 셀 위치와 근거 종류를 별도 기록
                                  "ROW_NO": position[1], "EVIDENCE_KIND": kind,
                                  "NAME_KO": clip(row["name_ko"]), "NAME_EN": clip(row["name_en"]),
                                  "DERIVATION_VERSION": version})
    return code_rows, evidence_rows, missing                                                                               # 적재용 행과 근거 누락 건수를 반환


# ==============================================================
# 관세 영역 종류와 코드의 업무 키를 기준으로 추가하고 영역 ID를 반환
# ==============================================================
def ensure_territories(connection: oracledb.Connection, countries: list[dict]) -> dict[str, str]:
    known, _ = add_missing(connection, "TCA_CUSTOMS_TERRITORY", ["TERRITORY_SCHEME", "TERRITORY_CODE"],                    # 영역 코드 복합키 기준으로 없는 행만 추가
                           territory_rows(countries), "CUSTOMS_TERRITORY_ID")
    return {key[1]: value for key, value in known.items()}                                                                 # (종류, 코드) 키에서 코드만 꺼내 호출자가 쓰는 맵으로 반환


# ==============================================================
# 체계·적용 범위·판본 키별로 누락 판본만 저장하고 기존·신규 ID를 반환
# ==============================================================
def edition_ids(connection: oracledb.Connection, rows: list[dict]) -> dict[tuple, str]:
    known, _ = add_missing(connection, "TCA_HS_EDITION", ["SCHEME_CODE", "EDITION_SCOPE_KEY", "EDITION_KEY"],              # 체계·범위·판본 복합키를 기준으로 누락만 적재
                           rows, "HS_EDITION_ID")
    return known                                                                                                           # 기존 및 신규 판본의 업무 키별 식별자 맵 반환


# ==============================================================
# 원천 정보를 정리한 뒤 실행 시 출처·파일·국가·관세 영역·판본·코드·근거 순으로 적재
# 기본 실행은 로컬 원천만 읽으며 국가 코드 중복으로 인한 잘못된 적재를 막는다.
# ==============================================================
def main() -> None:
    args = parse_arguments("TCA 기준 데이터 적재")                                                                                # 기본 dry-run 또는 명시적 --execute 옵션 파싱
    countries = read_countries()                                                                                           # 외교부 코드 원천에서 유효 국가 행만 읽음
    codes = read_hs_codes()                                                                                                # 가공 HS CSV에서 코드와 이름·부모·출처를 읽음
    code_rows, evidence_rows, missing = build_hs_rows(codes)                                                               # 판본별 코드와 실제 원천 위치 근거를 구성
    print(f"국가 {len(countries)} / 관세 영역 {len(TARIFF_TERRITORIES)} / 원천 코드 {len(codes):,}")                                 # 적재 전 원천 규모 확인
    print(f"HS 코드 행 {len(code_rows):,} (국제 {sum(r['EDITION'] == 'HS2022' for r in code_rows):,}, "
          f"HSK {sum(r['EDITION'] == 'HSK2026' for r in code_rows):,}) / 근거 {len(evidence_rows):,} / 근거 위치 없음 {missing}")

    for column in ("COUNTRY_CODE", "COUNTRY_ALPHA2_CODE", "COUNTRY_NUMERIC_CODE"):                                         # 국가 식별에 사용하는 세 코드 열을 각각 점검
        values = [row[column] for row in countries if row[column]]                                                         # 비어 있지 않은 해당 국가 코드 값만 검사 목록으로 수집
        assert len(values) == len(set(values)), f"국가 {column} 중복"                                                          # 동일 코드가 중복되면 적재 전 즉시 실패

    if not args.execute:                                                                                                   # 코드 정리와 중복 검사 이후 로컬 계획에서 종료
        print("dry-run: 저장하지 않았습니다.")
        return                                                                                                             # 중복 검사까지 수행한 계획 출력 모드에서는 Oracle에 연결하지 않고 종료

    with open_connection() as connection:                                                                                  # --execute 이후에만 Oracle 데이터 적재 연결 생성
        source_ids = catalog.ensure_sources(connection)                                                                    # 참조 데이터 출처 부모 행 ID 확보
        artifacts = catalog.ensure_artifacts(connection, source_ids, ["hs_code_kr", "hs_unit_names", "country_codes"])     # 원천 파일별 첨부 ID 확보
        add_missing(connection, "TCA_COUNTRY", ["COUNTRY_CODE"], countries)                                                # 국가 코드 기본 행을 업무 키 기준으로 누락분 적재
        territories = ensure_territories(connection, countries)                                                            # 국가 및 EU 관세 영역 식별자 맵 확보
        editions = edition_ids(connection, [                                                                               # 국제 HS와 한국 HSK 판본을 적용 기간·지역과 함께 등록
            {"SCHEME_CODE": "INTERNATIONAL_HS", "EDITION_SCOPE_KEY": "GLOBAL", "EDITION_KEY": "HS2022",
             "EDITION_LABEL": "HS 2022", "EFFECTIVE_FROM": date(2022, 1, 1), "EFFECTIVE_TO_EXCL": None,
             "CUSTOMS_TERRITORY_ID": None},
            {"SCHEME_CODE": "KOREAN_HSK", "EDITION_SCOPE_KEY": "KOR", "EDITION_KEY": "HSK2026",
             "EDITION_LABEL": "HSK 2026-01-01", "EFFECTIVE_FROM": date(2026, 1, 1),
             "EFFECTIVE_TO_EXCL": date(2027, 1, 1), "CUSTOMS_TERRITORY_ID": territories["KOR"]}])
        edition = {"HS2022": editions[("INTERNATIONAL_HS", "GLOBAL", "HS2022")],                                           # 코드 행의 표시 판본을 DB 판본 ID로 바꾸는 맵
                   "HSK2026": editions[("KOREAN_HSK", "KOR", "HSK2026")]}
        add_missing(connection, "TCA_HS_CODE", ["HS_EDITION_ID", "HS_CODE"],                                               # 판본별 코드 복합키 기준으로 없는 HS 코드만 저장
                    [{"HS_EDITION_ID": edition[r["EDITION"]], **{k: v for k, v in r.items() if k != "EDITION"}}
                     for r in code_rows])                                                                                  # 표시용 EDITION을 판본 ID로 치환하고 해당 키 필드는 제외
        add_missing(connection, "TCA_HS_CODE_EVIDENCE",                                                                    # 코드 원천 위치를 코드 행과 별도 테이블에 보존
                    ["HS_EDITION_ID", "HS_CODE", "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO"],
                    [{"HS_EDITION_ID": edition[r["EDITION"]], "SOURCE_ARTIFACT_ID": artifacts[r["SLOT"]],
                      **{k: v for k, v in r.items() if k not in ("EDITION", "SLOT")}} for r in evidence_rows])             # 표시 전용 판본·artifact 키를 실제 FK 값으로 치환


if __name__ == "__main__":
    main()                                                                                                                 # 직접 실행 시 기준 데이터 계획 또는 적재 흐름 진입
