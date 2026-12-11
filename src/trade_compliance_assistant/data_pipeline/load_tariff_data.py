"""국가별 관세율(11개 관세 영역)과 한국 수입 관세율, 세율 구성 요소를 적재합니다.

선행: load_reference_data
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.load_tariff_data            # 건수 확인
  uv run python -m trade_compliance_assistant.data_pipeline.load_tariff_data --execute  # 적재

세율 한 행은 원천 셀(파일·시트·행·열) 하나입니다. 이 네 값이 있으면 다시 넣지 않습니다.
국가별 세번은 관세 영역마다 별도 판본(TERRITORY_TARIFF)의 HS 코드로도 등록해 품명을 보존합니다.
"""

import csv
import gzip
import io
import zipfile
from collections import Counter
from datetime import date, timedelta

import openpyxl

from . import source_catalog as catalog
from .load_reference_data import clip, edition_ids, ensure_territories, read_countries
from .tariff_rate_parser import parse_korean_rate, parse_rate
from .tca_support import (BATCH_SIZE, RESEARCH_DATA, add_missing, allocate_ids, insert_rows, open_connection,
                          parse_arguments, select_map)

csv.field_size_limit(10 ** 7)
PROCESSED = RESEARCH_DATA / "processed"
COUNTRY_RATE_FILES = ("tariff_rates_full.csv.gz", "tariff_rates_ext.csv.gz")
KR_SHEET_NAME = "2.12"                                              # 가공본이 읽은 시트 (통합 문서의 2번째)
KR_SHEET_NO, KR_RATE_COLUMN_NO = 2, 3                               # '관세율' 열
RCEP_ORIGIN_UNSPECIFIED = ("AUS", "MYS")                            # RCEP 열에 원산지 구분이 없는 수입국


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


def ensure_member_artifacts(connection, source_ids: dict, container_id: str, files: dict[str, str]) -> dict[str, str]:
    """ZIP 안의 국가 파일마다 원천 파일 행. files: {파일 이름: 수입 영역 코드}."""
    _, path, url, key, label, as_of = catalog.FILES["country_tariffs"]
    rows = []

    with zipfile.ZipFile(path) as archive:
        members = zip_members(archive)

        for name, territory in sorted(files.items()):
            data = archive.read(members[name])
            row = catalog.artifact_row(source_ids["SRC_TARIFF"], f"country_tariffs:{territory}", path, url,
                                       (key, label, as_of), data, CONTAINER_SOURCE_ARTIFACT_ID=container_id,
                                       MEMBER_PATH=name)
            rows.append(row | {"FILE_NAME": name, "FILE_FORMAT": "XLSX",
                               "STORAGE_URI": f"{row['STORAGE_URI']}!/{name}"})
    known, _ = add_missing(connection, "TCA_SOURCE_ARTIFACT", ["DATA_SOURCE_ID", "RELEASE_KEY", "ARTIFACT_SLOT"],
                           rows, "SOURCE_ARTIFACT_ID")
    return {row["MEMBER_PATH"]: known[(row["DATA_SOURCE_ID"], row["RELEASE_KEY"], row["ARTIFACT_SLOT"])]
            for row in rows}


def country_entry(row: dict, columns: dict, context: dict) -> tuple[dict, list[dict]]:
    territory = row["importer"]
    parsed = parse_rate(territory, row["rate_raw"])
    origin_unclear = row["agreement_id"] == "RCEP" and territory in RCEP_ORIGIN_UNSPECIFIED
    code = row["national_code"]
    entry = {
        "NATIONAL_CODE_RAW": code, "RATE_KIND_CODE": row["rate_type"], "RATE_FORM_CODE": parsed["RATE_FORM_CODE"],
        "ORIGIN_CONDITION": "원천 표의 협정세율 열에 원산지 구분이 없음" if origin_unclear else None,
        "AGREEMENT_LABEL": row["agreement_id"] or None, "USAGE_CODE": None, "OTHER_CONDITIONS": None,
        "RATE_EXPRESSION": row["rate_raw"], "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None,
        "IMPORT_CUSTOMS_TERRITORY_ID": context["territories"].get(territory),
        "IMPORT_COUNTRY_CODE": None if territory == "EU" else territory, "EXPORT_COUNTRY_CODE": None,
        "ORIGIN_COUNTRY_CODE": None if origin_unclear else (row["origin"] or None),
        "ORIGIN_CUSTOMS_TERRITORY_ID": None, "HS_EDITION_ID": context["editions"].get(territory), "HS_CODE": code,
        "HS6_CODE": row["hs6"], "COMBINE_RULE_CODE": parsed["COMBINE_RULE_CODE"], "BASE_PRICE_AMOUNT": None,
        "SOURCE_ARTIFACT_ID": context["artifacts"].get(row["source_file"]), "SHEET_NO": 1,
        "ROW_NO": int(row["source_row"]), "RATE_COL_NO": columns[row["source_file"]][row["source_column"]],
        "RATE_COL_LABEL": row["source_column"][:200], "RATE_KIND_RAW": row["rate_type"], "USAGE_RAW": None,
        "UNIT_TAX_RAW": None, "BASE_PRICE_RAW": None, "BASIS_RAW": row["tariff_year"], "NOTE_TEXT": row["note"] or None,
    }
    return entry, parsed["components"]


def korean_entry(row: dict, context: dict) -> tuple[dict, list[dict]]:
    percent, unit_tax, base_price = row["rate_percent"], row["unit_tax_amount"], row["base_price_amount"]
    parsed = parse_korean_rate(percent, unit_tax, base_price)
    values = [("관세율(%)", percent), ("단위당세액", unit_tax), ("기준가격", base_price)]
    code = row["hs_code"]
    linked = code in context["hsk_codes"]
    start, end = date.fromisoformat(row["apply_start_date"]), date.fromisoformat(row["apply_end_date"])
    scope = row["country_scope_code"]
    entry = {
        "NATIONAL_CODE_RAW": code, "RATE_KIND_CODE": row["rate_code"], "RATE_FORM_CODE": parsed["RATE_FORM_CODE"],
        "ORIGIN_CONDITION": f"적용국가구분 {scope}" if scope else None, "AGREEMENT_LABEL": None,
        "USAGE_CODE": row["usage_rate_code"] or None, "OTHER_CONDITIONS": None,
        "RATE_EXPRESSION": ", ".join(f"{name} {value}" for name, value in values if value) or "세율 값 없음",
        "EFFECTIVE_FROM": start, "EFFECTIVE_TO_EXCL": end + timedelta(days=1) if end.year < 9999 else None,
        "IMPORT_CUSTOMS_TERRITORY_ID": context["territories"].get("KOR"), "IMPORT_COUNTRY_CODE": "KOR",
        "EXPORT_COUNTRY_CODE": None, "ORIGIN_COUNTRY_CODE": None, "ORIGIN_CUSTOMS_TERRITORY_ID": None,
        "HS_EDITION_ID": context["hsk_edition"] if linked else None, "HS_CODE": code if linked else None,
        "HS6_CODE": code[:6], "COMBINE_RULE_CODE": parsed["COMBINE_RULE_CODE"],
        "BASE_PRICE_AMOUNT": float(base_price) if base_price else None,
        "SOURCE_ARTIFACT_ID": context["kr_artifact"], "SHEET_NO": KR_SHEET_NO, "ROW_NO": int(row["source_row_no"]),
        "RATE_COL_NO": KR_RATE_COLUMN_NO, "RATE_COL_LABEL": "관세율", "RATE_KIND_RAW": row["rate_code"],
        "USAGE_RAW": row["usage_rate_code"] or None, "UNIT_TAX_RAW": unit_tax or None,
        "BASE_PRICE_RAW": base_price or None, "BASIS_RAW": f"{row['apply_start_date']}~{row['apply_end_date']}",
        "NOTE_TEXT": None,
    }
    return entry, parsed["components"]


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

    if not args.execute:
        print("dry-run: 저장하지 않았습니다.")
        return

    with open_connection() as connection:
        source_ids = catalog.ensure_sources(connection)
        artifacts = catalog.ensure_artifacts(connection, source_ids, ["country_tariffs", "kr_tariff_by_item"])
        members = ensure_member_artifacts(connection, source_ids, artifacts["country_tariffs"], files)
        territories = ensure_territories(connection, read_countries())
        years = {territory: sorted({r["tariff_year"] for r in rates if r["importer"] == territory})
                 for territory in files.values()}
        known_editions = edition_ids(connection, [
            {"SCHEME_CODE": "TERRITORY_TARIFF", "EDITION_SCOPE_KEY": territory, "EDITION_KEY": "-".join(value),
             "EDITION_LABEL": f"{territory} 관세율표 {', '.join(value)}", "EFFECTIVE_FROM": None,
             "EFFECTIVE_TO_EXCL": None, "CUSTOMS_TERRITORY_ID": territories[territory]}
            for territory, value in years.items()])
        editions = {t: known_editions[("TERRITORY_TARIFF", t, "-".join(v))] for t, v in years.items()}
        add_missing(connection, "TCA_HS_CODE", ["HS_EDITION_ID", "HS_CODE"], [
            {"HS_EDITION_ID": editions[t], "HS_CODE": code, "NAME_KO": None, "NAME_EN": clip(row["item_name_en"]),
             "PARENT_HS_CODE": None} for (t, code), row in national.items()])
        add_missing(connection, "TCA_HS_CODE_EVIDENCE",
                    ["HS_EDITION_ID", "HS_CODE", "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO"], [
                        {"HS_EDITION_ID": editions[t], "HS_CODE": code,
                         "SOURCE_ARTIFACT_ID": members[row["source_file"]], "SHEET_NO": 1,
                         "ROW_NO": int(row["source_row"]), "EVIDENCE_KIND": "DIRECT", "NAME_KO": None,
                         "NAME_EN": clip(row["item_name_en"]), "DERIVATION_VERSION": None}
                        for (t, code), row in national.items()])
        hsk = select_map(connection, "TCA_HS_EDITION", ["SCHEME_CODE", "EDITION_KEY"], "HS_EDITION_ID")
        hsk_edition = hsk[("KOREAN_HSK", "HSK2026")]

        with connection.cursor() as cursor:
            cursor.execute("SELECT HS_CODE FROM TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CODE WHERE HS_EDITION_ID = :e",
                           e=hsk_edition)
            hsk_codes = {row[0] for row in cursor}
        context = {"territories": territories, "editions": editions, "artifacts": members, "hsk_edition": hsk_edition,
                   "hsk_codes": hsk_codes, "kr_artifact": artifacts["kr_tariff_by_item"]}
        known = set(select_map(connection, "TCA_TARIFF_ENTRY",
                               ["SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO", "RATE_COL_NO"]))
        added = insert_entries(connection, (country_entry(row, columns, context) for row in rates), known)
        print(f"  국가별 세율 신규 {added[0]:,} / 구성 요소 {added[1]:,}")
        added = insert_entries(connection, (korean_entry(row, context) for row in korean), known)
        print(f"  한국 세율 신규 {added[0]:,} / 구성 요소 {added[1]:,}")


if __name__ == "__main__":
    main()
