"""원본(data/raw) -> 검증용 CSV(data/processed).

실행: select -> (collect_data.py details psr) -> build
값은 원본에 있는 것만 쓰고, 규칙으로 파생한 컬럼은 이름에 derived 를 붙인다.
"""

import html
import io
import json
import re
import sys
import zipfile

import openpyxl
import pandas as pd

from poc_config import AGREEMENTS, PROCESSED, RATE_COLUMNS, RAW, TARIFF_FILES, read_csv, write_csv

CASE_FROM = "20220101"                                          # HS 2022 시행 이후 결정 사례만 사용
PER_HEADING = 3                                                 # 호별 대상 HS6 최대 수
PER_HS6_CASES = 8                                               # HS6 별 상세 수집 사례 최대 수


def clean(value) -> str:
    return "" if value is None else str(value).strip()


def sheet_rows(source, sheet=None) -> list:
    book = openpyxl.load_workbook(source, read_only=True, data_only=True)
    return list((book[sheet] if sheet else book.worksheets[0]).iter_rows(values_only=True))


# ==============================================================
# HS 품목 데이터
# ==============================================================
def build_hs() -> pd.DataFrame:
    records = {}
    book = openpyxl.load_workbook(RAW / "hs_unit_names.xlsx", read_only=True)
    for sheet in book:
        for row in list(sheet.iter_rows(values_only=True))[1:]:
            code = clean(row[0])
            if code:
                records[code] = {"hs_code": code, "name_ko": clean(row[1]), "name_en": clean(row[2]),
                                 "valid_from": "", "valid_to": "", "source_id": "SRC_HS_UNIT"}
    for row in sheet_rows(RAW / "hs_code_kr.xlsx")[1:]:
        code = clean(row[0])
        if code:
            records[code] = {"hs_code": code, "name_ko": clean(row[3]), "name_en": clean(row[4]),
                             "valid_from": clean(row[1])[:10], "valid_to": clean(row[2])[:10],
                             "source_id": "SRC_HS_KR"}
    # 6단위 시트에는 하위 세분이 없는 소호가 빠져 있다. 10단위 코드의 앞 6자리로 보완하고,
    # 품목명은 "000000+0000" 10단위가 있을 때만 그 명칭을 가져온다 (없으면 결측).
    for code in sorted(c for c in records if len(c) == 10):
        hs6 = code[:6]
        if hs6 not in records:
            single = records.get(hs6 + "0000", {})
            records[hs6] = {"hs_code": hs6, "name_ko": single.get("name_ko", ""), "name_en": single.get("name_en", ""),
                            "valid_from": "", "valid_to": "", "source_id": "SRC_HS_KR_PREFIX"}
    for code, record in records.items():
        record["digits"] = len(code)
        record["level"] = "KR_NATIONAL" if len(code) > 6 else "INTERNATIONAL"
        record["hs_version"] = "HS2022"                          # HS부호 2026 기준 (HSK 2022 체계)
        record["parent_code"] = next((code[:n] for n in range(len(code) - 1, 1, -1) if code[:n] in records), "")
    columns = ["hs_code", "digits", "level", "parent_code", "name_ko", "name_en", "hs_version",
               "valid_from", "valid_to", "source_id"]
    frame = pd.DataFrame(records.values())[columns].sort_values("hs_code")
    write_csv(frame, PROCESSED / "hs_codes.csv")
    write_csv(frame[frame.parent_code != ""][["parent_code", "hs_code", "hs_version", "source_id"]]
              .rename(columns={"hs_code": "child_code"}), PROCESSED / "hs_hierarchy.csv")
    return frame


# ==============================================================
# 공식 HS 연계표: HS2022 코드가 과거 버전과 1:1 동일한지 판정
# ==============================================================
def correlations() -> dict:
    result = {}
    for version in ("2017", "2012", "2007"):
        book = openpyxl.load_workbook(RAW / f"un_hs2022_to_hs{version}.xlsx", read_only=True)
        sheet = next(s for s in book if "Correlation" in s.title)
        table: dict = {}
        for row in sheet.iter_rows(values_only=True):
            if row and re.fullmatch(r"\d{6}", clean(row[0])):
                table.setdefault(clean(row[0]), []).append((clean(row[1]), clean(row[2])))
        result[version] = table
    return result


def version_status(hs6: str, version: str, tables: dict) -> tuple[str, str]:
    if version == "2022":
        return "same_version", hs6
    rows = tables[version].get(hs6, [])
    detail = ";".join(f"{code}({rel})" for code, rel in rows)
    if len(rows) == 1 and rows[0] == (hs6, "1:1"):
        return "verified_1to1", detail
    return "changed_not_linked", detail


# ==============================================================
# 대상 HS6 · 사례 선정 (데이터가 실제로 있는 코드를 고른다)
# ==============================================================
def load_case_list(hs: pd.DataFrame) -> pd.DataFrame:
    valid = set(hs[hs.digits == 6].hs_code)
    rows = {}
    for path in sorted((RAW / "clip").glob("list_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for item in data["items"]:
            matched = re.fullmatch(r"(\d{4})\.(\d{2})-(\d{4})", clean(item["DTRM_HS_SGN"]))
            rows[item["RRDC_NO"]] = {
                "case_id": item["RRDC_NO"], "heading_query": path.stem.split("_")[1],
                "decided_code_raw": clean(item["DTRM_HS_SGN"]),
                "hs_code": "".join(matched.groups()) if matched else "",
                "hs6": (matched[1] + matched[2]) if matched else "",
                "decision_date": clean(item["ENFR_DT"]), "reference_no": clean(item["REFF_NO"]),
                "agency": clean(item["CSTM_NM"]), "item_name": clean(item["CMDT_NM"]),
                "hs6_in_hs2022": str(bool(matched) and matched[1] + matched[2] in valid)}
    return pd.DataFrame(rows.values())


def select_targets() -> None:
    hs = build_hs()
    cases = load_case_list(hs)
    write_csv(cases, PROCESSED / "case_list_all.csv")
    usable = cases[(cases.decision_date >= CASE_FROM) & (cases.hs6_in_hs2022 == "True")]
    counts = usable.groupby("hs6").size().sort_values(ascending=False).reset_index(name="recent_cases")
    counts["heading"] = counts.hs6.str[:4]
    targets = counts.groupby("heading").head(PER_HEADING).sort_values("hs6")
    write_csv(targets, PROCESSED / "target_hs6.csv")
    picked = (usable[usable.hs6.isin(targets.hs6)].sort_values("decision_date", ascending=False)
              .groupby("hs6").head(PER_HS6_CASES))
    write_csv(picked, PROCESSED / "target_cases.csv")
    print(f"cases listed={len(cases)} recent&valid={len(usable)} target_hs6={len(targets)} detail={len(picked)}")


# ==============================================================
# 관세율
# ==============================================================
def parse_rate(country: str, rate_type: str, raw: str) -> tuple[str, str]:
    """(단순 종가세율 %, 비고). 복합·종량세는 숫자로 바꾸지 않는다."""
    text = raw
    if country == "USA" and rate_type == "FTA":
        for rate, codes in re.findall(r"([^()]+?)\s*\(([^)]*)\)", raw):
            if "KR" in [c.strip() for c in codes.split(",")]:
                text = rate.strip()
                break
        else:
            return "", "KR 특혜 코드 없음"
    if text.strip().lower() in ("free", "(free)", "무세"):
        return "0", ""
    percents = re.findall(r"(\d+(?:\.\d+)?)\s*%", text)
    if len(percents) == 1 and re.match(r"^\(?\s*\d", text) and not re.search(r"[¢$€]|/kg|per |\+|MIN|MAX", text):
        return f"{float(percents[0]):g}", ""
    return "", "복합/조건부 표기 - 원문 확인"


def build_tariffs(targets: list) -> pd.DataFrame:
    archive = zipfile.ZipFile(RAW / "country_tariffs.zip")
    members = {(i.filename if i.flag_bits & 0x800 else i.filename.encode("cp437").decode("cp949")): i
               for i in archive.infolist()}
    hs6_official = set(read_csv(PROCESSED / "hs_codes.csv").query("digits == '6'").hs_code)
    records, coverage = [], []
    for prefix, (country, _) in TARIFF_FILES.items():
        name = next(n for n in members if n.startswith(prefix))
        rows = sheet_rows(io.BytesIO(archive.read(members[name])))
        header = [clean(h).replace("\n", "").replace("\r", "") for h in rows[0]]
        index = {h: i for i, h in enumerate(header)}
        missing = [c for c in RATE_COLUMNS[country] if c not in index]
        if missing:
            raise ValueError(f"{name}: 컬럼 없음 {missing} / {header}")
        codes_all = set()
        for number, row in enumerate(rows[1:], start=2):
            code = re.sub(r"\D", "", clean(row[index["세번"]]))
            if len(code) < 6:
                continue
            codes_all.add(code[:6])
            if code[:6] not in targets:
                continue
            for column, (rate_type, agreement) in RATE_COLUMNS[country].items():
                raw = clean(row[index[column]])
                if not raw:
                    continue
                pct, note = parse_rate(country, rate_type, raw)
                records.append({
                    "tariff_id": f"T_{country}_{code}_{agreement or rate_type}_{number}",
                    "hs6": code[:6], "national_code": code, "importer": country,
                    "origin": "KOR" if rate_type == "FTA" else "", "agreement_id": agreement,
                    "rate_type": rate_type, "rate_raw": raw, "rate_pct_derived": pct, "note": note,
                    "item_name_en": clean(row[index["영문품명"]]), "tariff_year": clean(row[index["년도"]]),
                    "hs_version": "HS2022", "source_file": name, "source_row": number,
                    "source_column": column, "source_id": "SRC_TARIFF"})
        coverage.append({"importer": country, "source_file": name, "rows": len(rows) - 1,
                         "distinct_hs6": len(codes_all), "hs6_matched_hs2022": len(codes_all & hs6_official),
                         "hs2022_new_codes_found": ";".join(sorted(codes_all & {"851713", "851771", "880621"})),
                         "target_hs6_found": len(codes_all & targets)})
    frame = pd.DataFrame(records)
    write_csv(frame, PROCESSED / "tariff_rates.csv")
    write_csv(pd.DataFrame(coverage), PROCESSED / "tariff_coverage.csv")
    return frame


# ==============================================================
# 원산지결정기준(PSR)
# ==============================================================
def cell_text(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    return re.sub(r"[ \t\r]+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def psr_versions() -> dict:
    page = (RAW / "psr/index.html").read_text(encoding="utf-8")
    block = page[page.find("HS 기준 안내"):]
    block = block[:block.find("</table>")]
    cells = [re.sub(r"<[^>]+>|\s", "", c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", block, re.S)]
    names = [c for c in cells if c not in ("-", "", "원산지결정기준") and not c.isdigit()]
    years = [c for c in cells if re.fullmatch(r"20\d\d", c)]
    if len(names) != len(years):
        raise ValueError(f"HS 버전 표 해석 실패: {len(names)} != {len(years)}")
    return dict(zip(names, years))


def derive_tags(rule: str) -> str:
    patterns = {"CC": r"다른\s*류|2단위\s*(?:세번|품목번호)\s*변경", "CTH": r"4단위\s*(?:세번|품목번호)\s*변경|다른\s*호|모든\s*호\s*\(그\s*제품의\s*호는\s*제외", "CTSH": r"6단위\s*(?:세번|품목번호)\s*변경|다른\s*소호",
                "RVC": r"부가가치|재료의\s*가격이|가치포함비율", "WO": r"완전\s*생산|완전하게\s*(생산|획득)",
                "ALTERNATIVE": r"어느\s*하나|또는", "EXCEPTION": r"다만|제외한"}
    return ";".join(tag for tag, pattern in patterns.items() if re.search(pattern, rule))


def parse_psr_page(page: str) -> list:
    start = page.find("원산지기준")
    body = page[page.find("<tbody>", start):page.find("</tbody>", page.find("<tbody>", start))]
    rows, header, current = [], ["", "", ""], None
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = re.findall(r"<td([^>]*)>(.*?)</td>", tr, re.S)
        content = [cell_text(text) for attrs, text in cells if "cont_l" in attrs]
        keys = [cell_text(text) for attrs, text in cells if "cont_l" not in attrs]
        if keys:
            header[3 - len(keys):] = keys
        if len(content) != 2:
            continue
        if any("t_line_none" in attrs for attrs, _ in cells):
            if current:
                current["item_name_en"], current["rule_text_en"] = content
                rows.append(current)
                current = None
        else:
            current = {"partner_label": header[0], "listed_code": header[1], "division": header[2],
                       "item_name_ko": content[0], "rule_text_ko": content[1]}
    return rows


def build_origin_rules(targets: list, tables: dict) -> pd.DataFrame:
    versions = psr_versions()
    by_label = {label: (agreement, versions[version_key]) for agreement, (_, label, version_key) in AGREEMENTS.items()}
    records, labels_seen = [], {}
    for hs6 in sorted(targets):
        for row in parse_psr_page((RAW / f"psr/{hs6}.html").read_text(encoding="utf-8")):
            label = re.sub(r"\s+", "", row["partner_label"])
            labels_seen[label] = labels_seen.get(label, 0) + 1
            if label not in by_label:
                continue
            agreement, version = by_label[label]
            status, detail = version_status(hs6, version, tables)
            records.append({
                "rule_id": f"R_{agreement}_{hs6}_{row['division']}", "hs6": hs6, "agreement_id": agreement,
                "psr_hs_version": f"HS{version}", "version_link_status": status, "correlation_detail": detail,
                **row, "rule_tags_derived": derive_tags(row["rule_text_ko"]), "source_id": "SRC_PSR",
                "source_query": f"searchType=01&searchValue={hs6}&txrtType=ALL"})
    frame = pd.DataFrame(records).drop_duplicates("rule_id")
    write_csv(frame, PROCESSED / "origin_rules.csv")
    write_csv(pd.DataFrame(labels_seen.items(), columns=["partner_label", "rows"]), PROCESSED / "psr_labels_seen.csv")
    return frame


# ==============================================================
# 품목분류 사례와 명시된 법적 근거
# ==============================================================
def detail_section(text: str, start: str, end: str) -> str:
    matched = re.search(rf"\n{start}\n(.*?)\n{end}\n", text, re.S)
    return re.sub(r"\s*\n\s*", " ", matched[1]).strip() if matched else ""


def legal_refs(reason: str) -> list:
    found = {}

    def add(ref_id, ref_type, label, match):
        found.setdefault(ref_id, (ref_type, label, reason[max(0, match.start() - 30):match.end() + 30]))

    for m in re.finditer(r"통칙\s*(?:\(GRI\))?\s*(?:제\s*)?(\d)((?:\s*호?\s*(?:[,ㆍ·]|및|와|과)\s*(?:제\s*)?\d(?=\s*호))*)", reason):
        for number in [m[1], *re.findall(r"\d", m[2])]:
            add(f"GIR-{number}", "GENERAL_RULE", f"관세율표의 해석에 관한 통칙 제{number}호", m)
    for m in re.finditer(r"제\s*(\d{1,2})\s*(류|부)\s*(?:의\s*)?(?:소호\s*)?주\s*(?:\(Note\)\s*)?(?:제\s*)?(\d+)", reason):
        kind = "CH" if m[2] == "류" else "SEC"
        add(f"NOTE-{kind}{m[1]}-{m[3]}", "NOTE", f"제{m[1]}{m[2]} 주 제{m[3]}호", m)
    for m in re.finditer(r"제\s*(\d{4})\s*호", reason):
        add(f"HEADING-{m[1]}", "HEADING", f"관세율표 제{m[1]}호", m)
    for m in re.finditer(r"해설서", reason):
        before = reason[max(0, m.start() - 500):m.start()]
        headings = re.findall(r"제\s*(\d{4})\s*호", before)
        if headings:
            add(f"EN-{headings[-1]}", "EXPLANATORY_NOTE", f"HS 해설서 제{headings[-1]}호 (직전 언급 호 기준)", m)
    for m in re.finditer(r"「?([가-힣]{1,20}법(?:\s*시행령|\s*시행규칙)?)」?\s*제\s*(\d+)\s*조", reason):
        add(f"ACT-{m[1].replace(' ', '')}-{m[2]}", "STATUTE", f"{m[1]} 제{m[2]}조", m)
    return [(ref_id, *value) for ref_id, value in found.items()]


def build_cases() -> None:
    cases = read_csv(PROCESSED / "target_cases.csv")
    records, refs = [], []
    for case in cases.to_dict("records"):
        page = (RAW / f"clip/detail_{case['case_id']}.html").read_text(encoding="utf-8")
        page = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
        page = html.unescape(page)
        page = re.sub(r"<br\s*/?>|</?a\b(?:\"[^\"]*\"|[^>\"])*>", " ", page)
        text = "\n" + re.sub(r"\s*\n\s*", "\n", re.sub(r"<[^>]+>", "\n", page))
        description = detail_section(text, "물품설명", "결정사유")
        reason = detail_section(text, "결정사유", "이미지건수")
        records.append({
            "case_id": case["case_id"], "reference_no": case["reference_no"], "agency": case["agency"],
            "decision_date": case["decision_date"], "hs_code": case["hs_code"], "hs6": case["hs6"],
            "hs_version": "HS2022", "item_name": case["item_name"], "description": description,
            "reason": reason, "source_id": "SRC_CLIP",
            "source_url": "https://unipass.customs.go.kr/clip/prlstclsfsrch/retrieveDmstPrlstClsfCaseDtl.do"
                          f"?rrdcNo={case['case_id']}"})
        for ref_id, ref_type, label, excerpt in legal_refs(reason):
            refs.append({"case_id": case["case_id"], "ref_id": ref_id, "ref_type": ref_type, "label": label,
                         "evidence_excerpt": excerpt, "extraction": "regex_on_reason", "source_id": "SRC_CLIP"})
    write_csv(pd.DataFrame(records), PROCESSED / "classification_cases.csv")
    write_csv(pd.DataFrame(refs), PROCESSED / "legal_references.csv")


# ==============================================================
# 협정 · 국가 · 출처
# ==============================================================
def build_master() -> None:
    page = (RAW / "fta_status.html").read_text(encoding="utf-8")
    effective = {}
    for tr in re.findall(r"<tr.*?</tr>", page, re.S):
        cells = [cell_text(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
        if len(cells) >= 4:
            for key in ("미국", "EU", "중국", "베트남", "아세안", "인도", "RCEP"):
                if cells[0].startswith(key) and not cells[0].startswith("인도네시아"):
                    effective[key] = cells[3]
    status_key = {"KORUS": "미국", "KOREU": "EU", "KORCN": "중국", "KORVN": "베트남", "KORAS": "아세안",
                  "KORIN": "인도", "RCEP": "RCEP"}
    versions = psr_versions()
    write_csv(pd.DataFrame([{
        "agreement_id": a, "name_ko": name, "effective_date_raw": " ".join(effective.get(status_key[a], "").split()),
        "psr_hs_version": f"HS{versions[key]}", "source_id": "SRC_FTA_STATUS"}
        for a, (name, _, key) in AGREEMENTS.items()]), PROCESSED / "fta_agreements.csv")
    countries = [("KOR", "대한민국")] + list(TARIFF_FILES.values())
    write_csv(pd.DataFrame(countries, columns=["country_code", "name_ko"]), PROCESSED / "countries.csv")
    sources = [
        ("SRC_HS_KR", "관세청_HS부호_20260101", "관세청", "https://www.data.go.kr/data/15049722/fileData.do", "공공누리 제1유형"),
        ("SRC_HS_KR_PREFIX", "HS부호 10단위 앞 6자리에서 보완한 소호", "관세청", "https://www.data.go.kr/data/15049722/fileData.do", "공공누리 제1유형"),
        ("SRC_HS_UNIT", "관세청_HS부호 단위별 품목명_20260101", "관세청", "https://www.data.go.kr/data/15130660/fileData.do", "공공누리 제1유형"),
        ("SRC_TARIFF", "관세청_국가별 관세율표_20251231", "관세청", "https://www.data.go.kr/data/15051176/fileData.do", "공공누리 제1유형"),
        ("SRC_PSR", "FTA 포털 협정별 원산지결정기준", "관세청", "https://www.customs.go.kr/ftaportalkor/ad/ftaTrtyPsr/psr.do", "공공누리 표시 미확인"),
        ("SRC_FTA_STATUS", "FTA 포털 FTA 발효현황", "관세청", "https://www.customs.go.kr/ftaportalkor/cm/cntnts/cntntsView.do?mi=3310&cntntsId=986", "공공누리 표시 미확인"),
        ("SRC_CLIP", "관세법령정보포털 품목분류 국내사례", "관세청 관세평가분류원 등", "https://unipass.customs.go.kr/clip/index.do?opnurl=/prlstclsfsrch/openULS0203002S.do", "재배포 조건 미확인"),
        ("SRC_UN_CORR", "UNSD HS2022 conversion and correlation tables", "UN Statistics Division", "https://unstats.un.org/unsd/classifications/Econ", "재배포 조건 미확인"),
    ]
    write_csv(pd.DataFrame(sources, columns=["source_id", "title", "provider", "url", "license"]),
              PROCESSED / "source_registry.csv")


def build() -> None:
    targets = set(read_csv(PROCESSED / "target_hs6.csv").hs6)
    tables = correlations()
    tariffs = build_tariffs(targets)
    rules = build_origin_rules(targets, tables)
    build_cases()
    build_master()
    print(f"tariffs={len(tariffs)} rules={len(rules)}")


if __name__ == "__main__":
    {"select": select_targets, "build": build}[sys.argv[1]]()
