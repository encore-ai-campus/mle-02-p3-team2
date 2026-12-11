"""출처·원천 파일, 국가, 관세 영역, HS 품목표 판본과 코드를 적재합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.load_reference_data            # 건수 확인
  uv run python -m trade_compliance_assistant.data_pipeline.load_reference_data --execute  # 적재

HS 코드는 두 판본으로 넣습니다.
- 국제 HS(HS2022): 2~6자리
- 한국 HSK(HSK2026): 2~10자리 전체
코드마다 원천 XLSX 의 시트·행을 근거로 남깁니다. 10자리의 앞 6자리로 보완한 소호는 DERIVED 로 표시합니다.
"""

import csv
from datetime import date

import openpyxl

from . import source_catalog as catalog
from .tca_support import RESEARCH_DATA, add_missing, open_connection, parse_arguments

# 관세율 자료가 있는 관세 영역: 코드 -> 국가 코드(EU 는 국가가 아니므로 None)
TARIFF_TERRITORIES = {"KOR": "KOR", "USA": "USA", "EU": None, "CHN": "CHN", "VNM": "VNM", "JPN": "JPN", "IND": "IND",
                      "TWN": "TWN", "MEX": "MEX", "SGP": "SGP", "AUS": "AUS", "MYS": "MYS"}
PREFIX_DERIVATION = "prefix6-v1"                                    # 10자리 앞 6자리에서 보완한 소호


def read_countries() -> list[dict]:
    """원천에 3자리·2자리 코드가 모두 있는 행만. 빈 값을 추측해 채우지 않는다."""
    with catalog.COUNTRY_FILE.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    skipped = [row["한글국가명"] for row in rows if not (row["ISO3자리"].strip() and row["ISO2자리"].strip())]

    if skipped:
        print(f"국가 코드가 비어 제외한 원천 행: {', '.join(skipped)}")
    return [{"COUNTRY_CODE": row["ISO3자리"].strip(), "COUNTRY_ALPHA2_CODE": row["ISO2자리"].strip(),
             "COUNTRY_NUMERIC_CODE": row["ISO숫자"].strip().zfill(3) if row["ISO숫자"].strip() else None,
             "NAME_KO": row["한글국가명"].strip(), "NAME_EN": row["영문국가명"].strip(),
             "OFFICIAL_REFERENCE_URL": catalog.SOURCES["SRC_COUNTRY"][2]}
            for row in rows if row["ISO3자리"].strip() and row["ISO2자리"].strip()]


def territory_rows(countries: list[dict]) -> list[dict]:
    by_code = {row["COUNTRY_CODE"]: row for row in countries}
    rows = []

    for code, country in TARIFF_TERRITORIES.items():

        if country:
            item = by_code[country]
            rows.append({"TERRITORY_SCHEME": "COUNTRY", "TERRITORY_CODE": code, "NAME_KO": item["NAME_KO"],
                         "NAME_EN": item["NAME_EN"], "OFFICIAL_REFERENCE_URL": item["OFFICIAL_REFERENCE_URL"]})
        else:
            rows.append({"TERRITORY_SCHEME": "CUSTOMS_UNION", "TERRITORY_CODE": "EU", "NAME_KO": "유럽연합",
                         "NAME_EN": "European Union", "OFFICIAL_REFERENCE_URL": "https://european-union.europa.eu/"})
    return rows


def read_hs_codes() -> list[dict]:
    with (RESEARCH_DATA / "processed" / "hs_codes.csv").open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def sheet_positions(path) -> dict[str, list[tuple[int, int, str | None, str | None]]]:
    """{코드: [(시트 번호, 행 번호, 한글명, 영문명)]}. 첫 행은 머리글이다."""
    found: dict[str, list] = {}
    book = openpyxl.load_workbook(path, read_only=True)
    name_columns = None

    for sheet_no, sheet in enumerate(book.worksheets, start=1):
        rows = sheet.iter_rows(values_only=True)
        header = [str(value) for value in next(rows)]
        name_columns = (header.index("한글품목명"), header.index("영문품목명"))

        for row_no, row in enumerate(rows, start=2):

            if row[0] is not None:
                found.setdefault(str(row[0]).strip(), []).append(
                    (sheet_no, row_no, row[name_columns[0]], row[name_columns[1]]))
    book.close()
    return found


def clip(value, limit: int = 1000) -> str | None:
    text = " ".join(str(value).split()) if value else ""
    return text[:limit] or None


def build_hs_rows(codes: list[dict]) -> tuple[list[dict], list[dict], int]:
    """(코드 행, 근거 행, 근거를 찾지 못한 코드 수). 판본은 EDITION 키로 표시하고 저장할 때 ID 로 바꾼다."""
    direct = {"SRC_HS_KR": sheet_positions(catalog.HS_CODE_FILE), "SRC_HS_UNIT": sheet_positions(catalog.HS_UNIT_FILE)}
    slots = {"SRC_HS_KR": "hs_code_kr", "SRC_HS_UNIT": "hs_unit_names"}
    first_by_prefix: dict[str, tuple] = {}

    for code, positions in sorted(direct["SRC_HS_KR"].items()):
        first_by_prefix.setdefault(code[:6], positions[0])
    known = {row["hs_code"] for row in codes}
    code_rows, evidence_rows, missing = [], [], 0

    for row in codes:
        code, source = row["hs_code"], row["source_id"]
        editions = ["HSK2026"] + (["HS2022"] if len(code) <= 6 else [])
        parent = row["parent_code"] or None

        if source == "SRC_HS_KR_PREFIX":
            position = first_by_prefix.get(code)
            slot, kind, version = "hs_code_kr", "DERIVED", PREFIX_DERIVATION
        else:
            position = (direct[source].get(code) or [None])[0]
            slot, kind, version = slots[source], "DIRECT", None

        for edition in editions:
            code_rows.append({"EDITION": edition, "HS_CODE": code, "NAME_KO": clip(row["name_ko"]),
                              "NAME_EN": clip(row["name_en"]),
                              "PARENT_HS_CODE": parent if parent in known else None})

            if position is None:
                missing += 1
                continue
            evidence_rows.append({"EDITION": edition, "HS_CODE": code, "SLOT": slot, "SHEET_NO": position[0],
                                  "ROW_NO": position[1], "EVIDENCE_KIND": kind,
                                  "NAME_KO": clip(row["name_ko"]), "NAME_EN": clip(row["name_en"]),
                                  "DERIVATION_VERSION": version})
    return code_rows, evidence_rows, missing


def ensure_territories(connection, countries: list[dict]) -> dict[str, str]:
    known, _ = add_missing(connection, "TCA_CUSTOMS_TERRITORY", ["TERRITORY_SCHEME", "TERRITORY_CODE"],
                           territory_rows(countries), "CUSTOMS_TERRITORY_ID")
    return {key[1]: value for key, value in known.items()}


def edition_ids(connection, rows: list[dict]) -> dict[tuple, str]:
    known, _ = add_missing(connection, "TCA_HS_EDITION", ["SCHEME_CODE", "EDITION_SCOPE_KEY", "EDITION_KEY"],
                           rows, "HS_EDITION_ID")
    return known


def main() -> None:
    args = parse_arguments("TCA 기준 데이터 적재")
    countries = read_countries()
    codes = read_hs_codes()
    code_rows, evidence_rows, missing = build_hs_rows(codes)
    print(f"국가 {len(countries)} / 관세 영역 {len(TARIFF_TERRITORIES)} / 원천 코드 {len(codes):,}")
    print(f"HS 코드 행 {len(code_rows):,} (국제 {sum(r['EDITION'] == 'HS2022' for r in code_rows):,}, "
          f"HSK {sum(r['EDITION'] == 'HSK2026' for r in code_rows):,}) / 근거 {len(evidence_rows):,} / 근거 위치 없음 {missing}")

    for column in ("COUNTRY_CODE", "COUNTRY_ALPHA2_CODE", "COUNTRY_NUMERIC_CODE"):
        values = [row[column] for row in countries if row[column]]
        assert len(values) == len(set(values)), f"국가 {column} 중복"

    if not args.execute:
        print("dry-run: 저장하지 않았습니다.")
        return

    with open_connection() as connection:
        source_ids = catalog.ensure_sources(connection)
        artifacts = catalog.ensure_artifacts(connection, source_ids, ["hs_code_kr", "hs_unit_names", "country_codes"])
        add_missing(connection, "TCA_COUNTRY", ["COUNTRY_CODE"], countries)
        territories = ensure_territories(connection, countries)
        editions = edition_ids(connection, [
            {"SCHEME_CODE": "INTERNATIONAL_HS", "EDITION_SCOPE_KEY": "GLOBAL", "EDITION_KEY": "HS2022",
             "EDITION_LABEL": "HS 2022", "EFFECTIVE_FROM": date(2022, 1, 1), "EFFECTIVE_TO_EXCL": None,
             "CUSTOMS_TERRITORY_ID": None},
            {"SCHEME_CODE": "KOREAN_HSK", "EDITION_SCOPE_KEY": "KOR", "EDITION_KEY": "HSK2026",
             "EDITION_LABEL": "HSK 2026-01-01", "EFFECTIVE_FROM": date(2026, 1, 1),
             "EFFECTIVE_TO_EXCL": date(2027, 1, 1), "CUSTOMS_TERRITORY_ID": territories["KOR"]}])
        edition = {"HS2022": editions[("INTERNATIONAL_HS", "GLOBAL", "HS2022")],
                   "HSK2026": editions[("KOREAN_HSK", "KOR", "HSK2026")]}
        add_missing(connection, "TCA_HS_CODE", ["HS_EDITION_ID", "HS_CODE"],
                    [{"HS_EDITION_ID": edition[r["EDITION"]], **{k: v for k, v in r.items() if k != "EDITION"}}
                     for r in code_rows])
        add_missing(connection, "TCA_HS_CODE_EVIDENCE",
                    ["HS_EDITION_ID", "HS_CODE", "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO"],
                    [{"HS_EDITION_ID": edition[r["EDITION"]], "SOURCE_ARTIFACT_ID": artifacts[r["SLOT"]],
                      **{k: v for k, v in r.items() if k not in ("EDITION", "SLOT")}} for r in evidence_rows])


if __name__ == "__main__":
    main()
