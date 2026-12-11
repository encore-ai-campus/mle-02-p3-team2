"""품목분류 변경고시와 관세율표(통칙·부·류의 주)의 원문, 위치, 품목분류 결정을 적재합니다.

선행: load_reference_data
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.load_documents            # 건수 확인
  uv run python -m trade_compliance_assistant.data_pipeline.load_documents --execute  # 적재

결정은 모두 "연번 단위, 물품 미분리, 단일·복수 미확인" 상태로 넣습니다.
사람이 원문을 확인하기 전에는 SINGLE·MULTIPLE 을 저장하지 않습니다.
"""

from collections import Counter

from . import source_catalog as catalog
from .document_parsers import deletion_status, notice_number_and_date, parse_notice, parse_schedule
from .load_reference_data import ensure_territories, read_countries
from .tca_support import add_missing, open_connection, parse_arguments, select_map, sha256_text

NOTICE_DOCUMENT = ("class-change-notice", "CLASSIFICATION_DECISION", "2026-55", "notice-parser-v1")
SCHEDULE_DOCUMENT = ("customs-act-tariff-schedule", "CLASSIFICATION_RULE", "20221231", "schedule-parser-v1")
# 미분리 연번의 번호는 원문 순서대로 둔다. 대안인지 구성품별 번호인지 확인하지 않았다는 표시.
UNREVIEWED_CODE_NOTE = "미검토: 원문에 나온 순서의 번호이며 대안·구성품 구분을 확인하지 않음"


def build_decisions(notice: dict) -> list[dict]:
    """연번마다 결정 1건. 본문을 분리하지 못한 연번은 목차 정보만 가지며 NEEDS_REVIEW."""
    decisions = []

    for entry_no, listed in sorted(notice["index"].items()):
        entry = notice["entries"].get(entry_no)
        reference, published = notice_number_and_date(listed["notice"])
        status, changed, successors = deletion_status(listed["title"])
        decisions.append({
            "entry_no": entry_no,
            "location_no": entry["section_no"] if entry else listed["page"],
            "previous": entry["previous_codes"] if entry else [],
            "decided": entry["decided_codes"] if entry else [],
            "row": {
                "DECISION_KEY": f"notice-entry-{entry_no}", "DECISION_KIND_CODE": "CHANGE_NOTICE",
                "NOTICE_ENTRY_NO": entry_no, "GOODS_NO": 0, "GOODS_UNIT_CODE": "ENTRY_UNSPLIT",
                "DECISION_REF_NO": reference, "PRIOR_REF_NO": entry["prior_refs"] if entry else None,
                "MEETING_LABEL": entry["meeting"] if entry else None, "AGENCY_NAME": "관세청", "DECIDED_ON": None,
                "PUBLISHED_ON": published, "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None,
                "APPLY_RULE_TEXT": entry["apply_rule"] if entry else None, "DECISION_STATUS_CODE": status,
                "STATUS_CHANGED_ON": changed, "SUCCESSOR_ENTRY_RAW": successors,
                "ITEM_NAME": (listed["title"] or f"연번 {entry_no}")[:1000],
                "GOODS_DESCRIPTION": entry["description"] if entry else None,
                "DECISION_REASON": entry["reason"] if entry else None, "GOODS_FORM_CODE": "UNVERIFIED",
                "HEADING_RESULT_CODE": "UNVERIFIED",
                "REVIEW_STATE": "AUTO_EXTRACTED" if entry and entry["decided_codes"] else "NEEDS_REVIEW",
            },
        })
    return decisions


def build_items(decision: dict, hsk_codes: set[str], hsk_edition: str | None) -> list[dict]:
    """번호마다 상세 1행. 현행 HSK 에 같은 10자리가 있을 때만 현행 코드에 연결한다."""
    items = []

    for role, codes in (("PREVIOUS", decision["previous"]), ("DECIDED", decision["decided"])):

        for order, raw in enumerate(codes, start=1):
            digits = raw.replace(".", "").replace("-", "")
            exact = len(digits) == 10 and digits in hsk_codes
            match = "EXACT" if exact else ("HS6_ONLY" if digits[:6] in hsk_codes else "NOT_FOUND")
            items.append({
                "ITEM_NO": len(items) + 1, "ITEM_SCOPE_CODE": "WHOLE", "COMPONENT_NO": 0, "ALTERNATIVE_NO": order,
                "CODE_ROLE_CODE": role, "COMPONENT_NAME": None, "COMPONENT_DESCRIPTION": None, "ROLE_CODE": None,
                "HS_CODE_RAW": raw, "CODE_BASIS_RAW": None, "CONDITION_TEXT": UNREVIEWED_CODE_NOTE,
                "HS6_CODE": digits[:6], "HS_EDITION_ID": hsk_edition if exact else None,
                "HS_CODE": digits if exact else None, "CURRENT_MATCH_CODE": match, "BASIS_TEXT": None,
            })
    return items


def save_document(connection, source_id: str, artifact_id: str, spec: tuple, version: dict, parsed: dict) -> tuple:
    """문서·판본·첨부 연결·위치를 넣고 (DOCUMENT_ID, VERSION_NO)."""
    document_key, kind, version_key, extraction = spec
    known, _ = add_missing(connection, "TCA_DOCUMENT", ["DATA_SOURCE_ID", "DOCUMENT_KEY"], [
        {"DOCUMENT_KEY": document_key, "DOCUMENT_KIND": kind, "SOURCE_DOC_REF": version["SOURCE_REVISION_REF"],
         "DATA_SOURCE_ID": source_id}], "DOCUMENT_ID")
    document_id = known[(source_id, document_key)]
    versions = select_map(connection, "TCA_DOCUMENT_VERSION", ["DOCUMENT_ID", "VERSION_KEY"], "VERSION_NO")
    version_no = versions.get((document_id, version_key))

    if version_no is None:
        version_no = max((number for (doc, _), number in versions.items() if doc == document_id), default=0) + 1
    body = parsed["body"]
    add_missing(connection, "TCA_DOCUMENT_VERSION", ["DOCUMENT_ID", "VERSION_NO"], [
        {"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "VERSION_KEY": version_key, **version,
         "EXTRACTED_BODY": body, "BODY_HASH": sha256_text(body), "EXTRACTION_VERSION": extraction,
         "PROCESS_STATE": "EXTRACTED"}])
    add_missing(connection, "TCA_DOC_VERSION_ARTIFACT", ["DOCUMENT_ID", "VERSION_NO", "SOURCE_ARTIFACT_ID"], [
        {"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "SOURCE_ARTIFACT_ID": artifact_id,
         "ARTIFACT_ROLE": "BODY"}])
    rows = []

    for item in parsed["locations"]:
        text = body[item["start"]:item["end"]]
        is_page = item["kind"] == "PAGE"
        rows.append({"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "LOCATION_NO": item["no"],
                     "LOCATION_KIND": item["kind"], "SOURCE_LOCATOR": item["locator"], "FILE_PAGE_NO": item["page"],
                     "PRINTED_PAGE_LABEL": None, "OCR_USED": 0 if is_page else None, "START_OFFSET": item["start"],
                     "END_OFFSET": item["end"], "LOCATION_BODY": text, "LOCATION_BODY_HASH": sha256_text(text),
                     "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None, "SOURCE_ARTIFACT_ID": artifact_id,
                     "PARENT_LOCATION_NO": item["parent"]})
    add_missing(connection, "TCA_DOCUMENT_LOCATION", ["DOCUMENT_ID", "VERSION_NO", "LOCATION_NO"], rows)
    return document_id, version_no


def save_decisions(connection, source_id: str, territory_id: str, document: tuple, decisions: list[dict]) -> None:
    editions = select_map(connection, "TCA_HS_EDITION", ["SCHEME_CODE", "EDITION_KEY"], "HS_EDITION_ID")
    hsk_edition = editions[("KOREAN_HSK", "HSK2026")]
    codes = select_map(connection, "TCA_HS_CODE", ["HS_EDITION_ID", "HS_CODE"])
    hsk_codes = {code for edition, code in codes if edition == hsk_edition}
    known, _ = add_missing(connection, "TCA_CLASSIFICATION_DECISION", ["DATA_SOURCE_ID", "DECISION_KEY"], [
        {"DATA_SOURCE_ID": source_id, "CUSTOMS_TERRITORY_ID": territory_id, **decision["row"]}
        for decision in decisions], "CLASSIFICATION_DECISION_ID")
    items, evidence = [], []

    for decision in decisions:
        decision_id = known[(source_id, decision["row"]["DECISION_KEY"])]
        items += [{"CLASSIFICATION_DECISION_ID": decision_id, **item}
                  for item in build_items(decision, hsk_codes, hsk_edition)]
        evidence.append({"CLASSIFICATION_DECISION_ID": decision_id, "EVIDENCE_NO": 1, "ITEM_NO": None,
                         "DOCUMENT_ID": document[0], "VERSION_NO": document[1],
                         "LOCATION_NO": decision["location_no"], "EVIDENCE_ROLE": "DECISION_TEXT"})
    add_missing(connection, "TCA_CLASSIFICATION_DECISION_ITEM", ["CLASSIFICATION_DECISION_ID", "ITEM_NO"], items)
    add_missing(connection, "TCA_CLASSIFICATION_DECISION_EVIDENCE",
                ["CLASSIFICATION_DECISION_ID", "EVIDENCE_NO"], evidence)


def main() -> None:
    args = parse_arguments("TCA 원문·품목분류 결정 적재")
    notice = parse_notice(catalog.NOTICE_FILE)
    schedule = parse_schedule(catalog.SCHEDULE_FILE)
    decisions = build_decisions(notice)
    print(f"변경고시: 목차 {len(notice['index'])} / 본문 분리 {len(notice['entries'])} / 위치 "
          f"{dict(Counter(item['kind'] for item in notice['locations']))}")
    print(f"결정 {len(decisions)} / 상태 {dict(Counter(d['row']['DECISION_STATUS_CODE'] for d in decisions))} / 검토 "
          f"{dict(Counter(d['row']['REVIEW_STATE'] for d in decisions))} / 번호 "
          f"{sum(len(d['previous']) + len(d['decided']) for d in decisions)}")
    print(f"관세율표: 위치 {dict(Counter(item['kind'] for item in schedule['locations']))}")

    if not args.execute:
        print("dry-run: 저장하지 않았습니다.")
        return

    with open_connection() as connection:
        source_ids = catalog.ensure_sources(connection)
        artifacts = catalog.ensure_artifacts(connection, source_ids, ["class_notice_pdf", "tariff_schedule_hwp"])
        territories = ensure_territories(connection, read_countries())
        _, _, notice_url, _, _, notice_date = catalog.FILES["class_notice_pdf"]
        notice_id = save_document(
            connection, source_ids["SRC_CLASS_NOTICE"], artifacts["class_notice_pdf"], NOTICE_DOCUMENT,
            {"TITLE": "수출입물품 등에 대한 품목분류 변경고시 [별표]", "ISSUER_NAME": "관세청",
             "CANONICAL_URL": notice_url, "SOURCE_REVISION_REF": "관세청고시 제2026-55호",
             "PROMULGATED_ON": notice_date, "EVENT_ON": None, "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None,
             "SOURCE_UPDATED_AT": None, "PRIOR_VERSION_NO": None}, notice)
        _, _, schedule_url, _, _, schedule_date = catalog.FILES["tariff_schedule_hwp"]
        save_document(
            connection, source_ids["SRC_TARIFF_SCHEDULE"], artifacts["tariff_schedule_hwp"], SCHEDULE_DOCUMENT,
            {"TITLE": "관세법 [별표] 관세율표", "ISSUER_NAME": "대한민국", "CANONICAL_URL": schedule_url,
             "SOURCE_REVISION_REF": "개정 2022.12.31", "PROMULGATED_ON": schedule_date, "EVENT_ON": None,
             "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None, "SOURCE_UPDATED_AT": None,
             "PRIOR_VERSION_NO": None}, schedule)
        save_decisions(connection, source_ids["SRC_CLASS_NOTICE"], territories["KOR"], notice_id, decisions)


if __name__ == "__main__":
    main()
