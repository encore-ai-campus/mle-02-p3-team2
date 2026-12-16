"""국가별 관세율(11개 관세 영역)과 한국 수입 관세율, 세율 구성 요소를 적재합니다 (현행 A-2 스키마).

선행: 관세 영역, HS 판본, 원천 파일(TCA_SOURCE_ARTIFACT)이 DB 에 등록되어 있어야 합니다. 이 도구는 만들지 않습니다.
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.load_tariff_data            # 읽기 전용 대조
  uv run python -m trade_compliance_assistant.data_pipeline.load_tariff_data --execute  # 적재

세율 한 행은 원천 셀(파일·시트·행·열) 하나입니다. 이 네 값이 있으면 다시 넣지 않습니다.
국가별 세번은 관세 영역마다 별도 판본(TERRITORY_TARIFF)의 HS 코드로도 등록해 품명을 보존합니다.
기본 실행(dry-run)은 읽기 전용 트랜잭션에서 원천으로 만든 행을 DB 의 같은 셀과 컬럼 단위로 비교합니다.
유효기간은 시작일·종료일 모두 포함하는 YYYYMMDD 문자열입니다.
"""

import csv
import gzip
import io
import zipfile
from collections import Counter
from datetime import date

import openpyxl

from . import source_catalog as catalog
from .load_reference_data import clip
from .tariff_rate_parser import parse_korean_rate, parse_rate
from .tca_support import (BATCH_SIZE, RESEARCH_DATA, add_missing, allocate_ids, insert_rows, open_connection,
                          parse_arguments, select_map, sha256_bytes)

csv.field_size_limit(10 ** 7)
PROCESSED = RESEARCH_DATA / "processed"
COUNTRY_RATE_FILES = ("tariff_rates_full.csv.gz", "tariff_rates_ext.csv.gz")
KR_SHEET_NAME = "2.12"                                              # 가공본이 읽은 시트 (통합 문서의 2번째)
KR_SHEET_NO, KR_RATE_COLUMN_NO = 2, 3                               # '관세율' 열
RCEP_ORIGIN_UNSPECIFIED = ("AUS", "MYS")                            # RCEP 열에 원산지 구분이 없는 수입국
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


def read_gzip(name: str):
    with gzip.open(PROCESSED / name, "rt", encoding="utf-8-sig", newline="") as handle:
        yield from csv.DictReader(handle)


def zip_members(archive: zipfile.ZipFile) -> dict:
    """ZIP 안의 한글 파일 이름을 바로잡아 {이름: ZipInfo}."""
    return {(info.filename if info.flag_bits & 0x800 else info.filename.encode("cp437").decode("cp949")): info
            for info in archive.infolist()}


def column_numbers(archive, info) -> dict[str, int]:
    """국가 파일 첫 시트의 머리글 -> 열 번호(1부터). 가공본과 같게 줄바꿈과 앞뒤 공백을 없앤다."""
    book = openpyxl.load_workbook(io.BytesIO(archive.read(info)), read_only=True)
    header = next(book.worksheets[0].iter_rows(values_only=True))
    book.close()
    numbers = {}

    for number, value in enumerate(header, start=1):
        name = str(value or "").strip().replace("\n", "").replace("\r", "")
        numbers.setdefault(name, number)
    return numbers


def read_country_rates() -> tuple[list[dict], dict[str, dict[str, int]]]:
    rows = [row for name in COUNTRY_RATE_FILES for row in read_gzip(name)]
    files = sorted({row["source_file"] for row in rows})

    with zipfile.ZipFile(catalog.COUNTRY_TARIFF_ZIP) as archive:
        members = zip_members(archive)
        columns = {name: column_numbers(archive, members[name]) for name in files}

    for row in rows:
        assert row["source_column"] in columns[row["source_file"]], (row["source_file"], row["source_column"])
    return rows, columns


def required(found: dict, key: tuple, label: str):
    if key not in found:
        raise LookupError(f"{label} {key} 가 DB 에 없습니다. 기준 데이터와 원천 파일을 먼저 등록해야 합니다.")
    return found[key]


def read_territories(connection) -> dict[str, tuple[str, str]]:
    """{영역 코드: (TERRITORY_KIND_CD, TERRITORY_ID)}."""
    found = select_map(connection, "TCA_TERRITORY", ["TERRITORY_CD", "TERRITORY_KIND_CD"], "TERRITORY_ID")
    return {code: (kind, territory_id) for (code, kind), territory_id in found.items()}


def find_artifact(connection, slot: str, release_key: str, data: bytes) -> str:
    """등록된 원천 파일 행. 파일 내용이 등록 당시 해시와 다르면 중단한다."""
    found = select_map(connection, "TCA_SOURCE_ARTIFACT", ["ARTIFACT_SLOT", "RELEASE_KEY", "CONTENT_HASH"],
                       "SOURCE_ARTIFACT_ID")
    return required(found, (slot, release_key, sha256_bytes(data)), "원천 파일(슬롯·공개본·해시)")


def read_context(connection, rates: list[dict]) -> dict:
    """세율 행이 참조하는 ID 를 DB 에서 읽는다 (읽기만 한다)."""
    territories = read_territories(connection)
    editions_found = select_map(connection, "TCA_HS_EDITION",
                                ["TERRITORY_KIND_CD", "TERRITORY_ID", "SCHEME_CD", "EDITION_KEY"], "HS_EDITION_ID")
    files = {row["source_file"]: row["importer"] for row in rates}
    editions, artifacts = {}, {}

    with zipfile.ZipFile(catalog.COUNTRY_TARIFF_ZIP) as archive:
        members = zip_members(archive)

        for name, territory in sorted(files.items()):
            years = "-".join(sorted({r["tariff_year"] for r in rates if r["importer"] == territory}))
            editions[territory] = required(editions_found,
                                           (*territories[territory], "TERRITORY_TARIFF", years), "HS 판본")
            artifacts[name] = find_artifact(connection, f"country_tariffs:{territory}", COUNTRY_RELEASE_KEY,
                                            archive.read(members[name]))
    hsk_edition = required(editions_found, (*territories["KOR"], "KOREAN_HSK", KR_HSK_EDITION_KEY), "HS 판본")
    hsk_codes = {code for edition, code in select_map(connection, "TCA_HS_CD", ["HS_EDITION_ID", "HS_CD"])
                 if edition == hsk_edition}
    kr_artifact = find_artifact(connection, "kr_tariff_by_item", KR_RELEASE_KEY, catalog.KR_TARIFF_FILE.read_bytes())
    return {"territories": territories, "editions": editions, "artifacts": artifacts, "hsk_edition": hsk_edition,
            "hsk_codes": hsk_codes, "kr_artifact": kr_artifact}


def ymd(value: str) -> str:
    return date.fromisoformat(value).strftime("%Y%m%d")


def rename_components(components: list[dict]) -> list[dict]:
    return [{column: part[key] for key, column in COMPONENT_NAMES.items()} for part in components]


def country_entry(row: dict, columns: dict, context: dict) -> tuple[dict, list[dict]]:
    territory = row["importer"]
    parsed = parse_rate(territory, row["rate_raw"])
    origin_unclear = row["agreement_id"] == "RCEP" and territory in RCEP_ORIGIN_UNSPECIFIED
    code = row["national_code"]
    kind, territory_id = context["territories"][territory]
    origin = None if origin_unclear else (row["origin"] or None)
    entry = {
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
        "VALID_START_DATE": None, "VALID_END_DATE": None,         # 원천에 시행 기간이 없다
        "SOURCE_ARTIFACT_ID": context["artifacts"][row["source_file"]], "SHEET_NO": 1,
        "ROW_NO": int(row["source_row"]), "RATE_COL_NO": columns[row["source_file"]][row["source_column"]],
    }
    return entry, rename_components(parsed["components"])


def korean_entry(row: dict, context: dict) -> tuple[dict, list[dict]]:
    percent, unit_tax, base_price = row["rate_percent"], row["unit_tax_amount"], row["base_price_amount"]
    parsed = parse_korean_rate(percent, unit_tax, base_price)
    values = [("관세율(%)", percent), ("단위당세액", unit_tax), ("기준가격", base_price)]
    code = row["hs_code"]
    linked = code in context["hsk_codes"]
    scope = row["country_scope_code"]
    kind, territory_id = context["territories"]["KOR"]
    entry = {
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
    return entry, rename_components(parsed["components"])


def compare_entries(connection, pairs: list) -> dict:
    """원천으로 만든 행을 DB 의 같은 셀과 비교한다. 반환: 건수와 컬럼별 차이."""
    component_columns = list(COMPONENT_NAMES.values())
    stored = {}

    for row in select_map(connection, "TCA_TARIFF_ENTRY", ["TARIFF_ENTRY_ID", *CELL_COLUMNS, *ENTRY_COLUMNS]):
        stored[row[1:1 + len(CELL_COLUMNS)]] = (row[0], row[1 + len(CELL_COLUMNS):])
    parts: dict[str, list] = {}

    for row in select_map(connection, "TCA_TARIFF_COMPONENT", ["TARIFF_ENTRY_ID", "COMPONENT_NO", *component_columns]):
        parts.setdefault(row[0], []).append(row[1:])
    report = {"built": 0, "matched": 0, "new": 0, "different": Counter(), "component_different": 0,
              "duplicate_cell": 0, "samples": {}}
    seen = set()

    for entry, components in pairs:
        key = tuple(entry[column] for column in CELL_COLUMNS)
        report["built"] += 1

        if key in seen:
            report["duplicate_cell"] += 1
            continue
        seen.add(key)

        if key not in stored:
            report["new"] += 1
            continue
        entry_id, values = stored[key]
        differences = [(column, value, entry[column])
                       for column, value in zip(ENTRY_COLUMNS, values) if value != entry[column]]

        for column, old, new in differences:
            report["different"][column] += 1
            report["samples"].setdefault(column, (key, old, new))
        built_parts = [(number, *(part[column] for column in component_columns))
                       for number, part in enumerate(components, start=1)]
        same_parts = sorted(parts.get(entry_id, [])) == built_parts
        report["component_different"] += not same_parts
        report["matched"] += not differences and same_parts
    report["only_in_db"] = sum(key not in seen for key in stored)
    return report


def hs_code_rows(national: dict, context: dict) -> tuple[list[dict], list[dict]]:
    """관세 영역 판본의 HS 코드 행과 근거 행."""
    codes, evidence = [], []

    for (territory, code), row in national.items():
        kind, territory_id = context["territories"][territory]
        base = {"TERRITORY_KIND_CD": kind, "TERRITORY_ID": territory_id,
                "HS_EDITION_ID": context["editions"][territory], "HS_CD": code}
        codes.append(base | {"NM_KO": None, "NM_EN": clip(row["item_name_en"]), "PARENT_HS_CD": None})
        evidence.append(base | {"SOURCE_ARTIFACT_ID": context["artifacts"][row["source_file"]], "SHEET_NO": 1,
                                "ROW_NO": int(row["source_row"]), "EVD_KIND": "DIRECT", "NM_KO": None,
                                "NM_EN": clip(row["item_name_en"]), "DERIVATION_VERSION": None})
    return codes, evidence


def insert_entries(connection, pairs, known: set) -> tuple[int, int]:
    """(entry, components) 중 원천 셀이 새로운 것만 넣고 (세율 수, 구성 요소 수)."""
    entry_count = component_count = 0
    batch: list = []

    def flush(cursor) -> None:
        nonlocal entry_count, component_count
        components = []

        for (entry, parts), new_id in zip(batch, allocate_ids(cursor, "TCA_TARIFF_ENTRY", len(batch))):
            entry["TARIFF_ENTRY_ID"] = new_id
            components += [{"TARIFF_ENTRY_ID": new_id, "COMPONENT_NO": number, **part}
                           for number, part in enumerate(parts, start=1)]
        insert_rows(cursor, "TCA_TARIFF_ENTRY", [entry for entry, _ in batch])
        insert_rows(cursor, "TCA_TARIFF_COMPONENT", components)
        connection.commit()                                          # 세율과 구성 요소는 같은 트랜잭션
        entry_count += len(batch)
        component_count += len(components)
        batch.clear()

    with connection.cursor() as cursor:

        for entry, parts in pairs:
            key = (entry["SOURCE_ARTIFACT_ID"], entry["SHEET_NO"], entry["ROW_NO"], entry["RATE_COL_NO"])

            if key in known:
                continue
            known.add(key)
            batch.append((entry, parts))

            if len(batch) == BATCH_SIZE:
                flush(cursor)

                if entry_count % 50000 == 0:
                    print(f"    ... {entry_count:,}")

        if batch:
            flush(cursor)
    return entry_count, component_count


def main() -> None:
    args = parse_arguments("TCA 관세율 적재")
    rates, columns = read_country_rates()
    korean = list(read_gzip("kr_import_tariff_rates.csv.gz"))
    assert {row["source_sheet_name"] for row in korean} == {KR_SHEET_NAME}
    files = {row["source_file"]: row["importer"] for row in rates}
    national: dict[tuple, dict] = {}

    for row in rates:
        national.setdefault((row["importer"], row["national_code"]), row)
    forms = Counter(parse_rate(row["importer"], row["rate_raw"])["RATE_FORM_CODE"] for row in rates)
    korean_forms = Counter(parse_korean_rate(r["rate_percent"], r["unit_tax_amount"], r["base_price_amount"])
                           ["RATE_FORM_CODE"] for r in korean)
    clipped = sum(len(" ".join(row["item_name_en"].split())) > 1000 for row in national.values())
    print(f"국가별 세율 {len(rates):,} (영역 {len(files)}) 형태 {dict(forms)}")
    print(f"한국 세율 {len(korean):,} 형태 {dict(korean_forms)}")
    print(f"국가 세번 {len(national):,} (품명이 1000자를 넘어 자르는 것 {clipped})")

    with open_connection() as connection:

        if not args.execute:

            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
        context = read_context(connection, rates)
        code_rows, evidence_rows = hs_code_rows(national, context)

        if not args.execute:
            country = (country_entry(row, columns, context) for row in rates)
            report = compare_entries(connection, [*country, *(korean_entry(row, context) for row in korean)])
            stored_codes = select_map(connection, "TCA_HS_CD", ["HS_EDITION_ID", "HS_CD"])
            missing_codes = sum((row["HS_EDITION_ID"], row["HS_CD"]) not in stored_codes for row in code_rows)
            samples = report.pop("samples")
            report["different"] = dict(report["different"])
            print(f"DB 대조(세율): {report}")

            for column, sample in samples.items():
                print(f"  차이 예 {column}: {sample}")
            print(f"DB 대조(국가 세번): 원천 {len(code_rows):,} / DB 에 없음 {missing_codes:,}")
            print("dry-run: 저장하지 않았습니다.")
            return

        add_missing(connection, "TCA_HS_CD", ["HS_EDITION_ID", "HS_CD"], code_rows)
        add_missing(connection, "TCA_HS_CD_EVD",
                    ["HS_EDITION_ID", "HS_CD", "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO"], evidence_rows)
        known = set(select_map(connection, "TCA_TARIFF_ENTRY", CELL_COLUMNS))
        added = insert_entries(connection, (country_entry(row, columns, context) for row in rates), known)
        print(f"  국가별 세율 신규 {added[0]:,} / 구성 요소 {added[1]:,}")
        added = insert_entries(connection, (korean_entry(row, context) for row in korean), known)
        print(f"  한국 세율 신규 {added[0]:,} / 구성 요소 {added[1]:,}")


if __name__ == "__main__":
    main()
