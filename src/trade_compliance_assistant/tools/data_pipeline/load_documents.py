"""품목분류 변경고시와 관세율표(통칙·부·류의 주)의 원문, 위치, 품목분류 결정을 적재합니다.

선행: load_reference_data
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_documents            # 건수 확인
  uv run python -m trade_compliance_assistant.tools.data_pipeline.load_documents --execute  # 적재

결정은 모두 "연번 단위, 물품 미분리, 단일·복수 미확인" 상태로 넣습니다.
사람이 원문을 확인하기 전에는 SINGLE·MULTIPLE 을 저장하지 않습니다.
"""

from collections import Counter                                                                                       # 목차·본문 위치·검토 상태의 계획 건수를 집계

import oracledb                                                                                                       # Oracle 연결·커서 타입 표기

from . import source_catalog as catalog                                                                               # PDF·HWP 원천 경로와 출처·파일 등록 함수
from .document_parsers import deletion_status, notice_number_and_date, parse_notice, parse_schedule                   # 원문 문단·위치·결정 상태와 날짜를 파싱
from .load_reference_data import ensure_territories, read_countries                                                   # 국가 원천과 관세 영역 등록 로직 재사용
from .tca_support import add_missing, open_connection, parse_arguments, select_map, sha256_text                       # 누락 행 저장, 기존 키 조회와 위치 본문 해시

NOTICE_DOCUMENT = ("class-change-notice", "CLASSIFICATION_DECISION", "2026-55", "notice-parser-v1")                   # 변경고시 문서의 업무 키·종류·판본·파서 버전
SCHEDULE_DOCUMENT = ("customs-act-tariff-schedule", "CLASSIFICATION_RULE", "20221231", "schedule-parser-v1")          # 관세율표 문서 판본의 업무 식별 정보
# 미분리 연번의 번호는 원문 순서대로 둔다. 대안인지 구성품별 번호인지 확인하지 않았다는 표시.
UNREVIEWED_CODE_NOTE = "미검토: 원문에 나온 순서의 번호이며 대안·구성품 구분을 확인하지 않음"                                                      # 원문 번호의 업무 의미를 아직 확인하지 않았다는 상세 주석


# ==============================================================
# 고시 목차 연번을 결정 한 건으로 행을 구성
# 본문이 빠진 목차 항목은 페이지 위치를 사용하며 검토 필요 상태로 유지한다.
# ==============================================================
def build_decisions(notice: dict) -> list[dict]:
    """연번마다 결정 1건. 본문을 분리하지 못한 연번은 목차 정보만 가지며 NEEDS_REVIEW."""
    decisions = []                                                                                                    # 목차 연번 순서대로 Oracle 결정 행을 구성할 목록

    for entry_no, listed in sorted(notice["index"].items()):                                                          # 목차의 번호 순서대로 본문 파싱 결과와 목록 정보를 결합
        entry = notice["entries"].get(entry_no)                                                                       # 본문 분리 성공 여부에 따라 결정 원문과 연결 위치 선택
        reference, published = notice_number_and_date(listed["notice"])                                               # 고시 번호와 공개일을 확인된 원문에서 추출
        status, changed, successors = deletion_status(listed["title"])                                                # 제목 표기만으로 삭제·재변경 상태와 날짜를 판단

        if status == "ACTIVE" and entry and entry["deleted_in_body"]:                                                 # 본문이 삭제(폐지) 고시인데 목차 제목에 표시가 없는 경우
            status = "DELETED"                                                                                        # 삭제일은 원문에 따로 없어 비워 둔다
        decisions.append({                                                                                            # 연번 하나를 단일 미분리 결정으로 저장할 필드 구성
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
    return decisions                                                                                                  # 목차 전체의 결정 입력 목록 반환


# ==============================================================
# 변경 전후 세번을 번호 상세 행으로 변환
# 10자리 전체가 현행 HSK 판본에 일치할 때만 해당 코드에 연결한다.
# ==============================================================
def build_items(decision: dict, hsk_codes: set[str], hsk_edition: str | None) -> list[dict]:
    """번호마다 상세 1행. 현행 HSK 에 같은 10자리가 있을 때만 현행 코드에 연결한다."""
    items = []                                                                                                        # 변경 전·후 각 번호에 부여할 상세 행 목록

    for role, codes in (("PREVIOUS", decision["previous"]), ("DECIDED", decision["decided"])):                        # 이전 번호와 결정 번호를 역할 코드로 구분해 순회

        for order, raw in enumerate(codes, start=1):                                                                  # 원문 출현 순서를 대안 번호에 보존
            digits = raw.replace(".", "").replace("-", "")                                                            # 구분 기호를 제거해 숫자 코드 비교용 문자열 생성
            exact = len(digits) == 10 and digits in hsk_codes                                                         # 10자리 전체가 현행 HSK 코드에 일치하는지 확인
            match = "EXACT" if exact else ("HS6_ONLY" if digits[:6] in hsk_codes else "NOT_FOUND")                    # 전체·6자리·미일치 상태를 구분
            items.append({                                                                                            # 원문 번호와 보수적인 현행 코드 연결 상태를 상세 행으로 구성
                "ITEM_NO": len(items) + 1, "ITEM_SCOPE_CODE": "WHOLE", "COMPONENT_NO": 0, "ALTERNATIVE_NO": order,
                "CODE_ROLE_CODE": role, "COMPONENT_NAME": None, "COMPONENT_DESCRIPTION": None, "ROLE_CODE": None,
                "HS_CODE_RAW": raw, "CODE_BASIS_RAW": None, "CONDITION_TEXT": UNREVIEWED_CODE_NOTE,
                "HS6_CODE": digits[:6], "HS_EDITION_ID": hsk_edition if exact else None,
                "HS_CODE": digits if exact else None, "CURRENT_MATCH_CODE": match, "BASIS_TEXT": None,
            })
    return items                                                                                                      # 순서가 유지된 상세 번호 목록 반환


# ==============================================================
# 출처별 문서를 만든 후 판본·파일 연결·원문 위치에 ID를 넘겨 적재
# 위치 본문과 해시는 파싱 전문의 시작·끝 오프셋을 기준으로 만든다.
# ==============================================================
def save_document(connection: oracledb.Connection, source_id: str, artifact_id: str, spec: tuple, version: dict, parsed: dict) -> tuple:
    """문서·판본·첨부 연결·위치를 넣고 (DOCUMENT_ID, VERSION_NO)."""
    document_key, kind, version_key, extraction = spec                                                                # 문서 종류·고정 판본 키·파서 버전 설정을 분해
    known, _ = add_missing(connection, "TCA_DOCUMENT", ["DATA_SOURCE_ID", "DOCUMENT_KEY"], [                          # 출처·업무 키 기준으로 부모 문서 누락분 등록
        {"DOCUMENT_KEY": document_key, "DOCUMENT_KIND": kind, "SOURCE_DOC_REF": version["SOURCE_REVISION_REF"],
         "DATA_SOURCE_ID": source_id}], "DOCUMENT_ID")
    document_id = known[(source_id, document_key)]                                                                    # 부모 문서 ID를 판본·위치 키에 공통 사용
    versions = select_map(connection, "TCA_DOCUMENT_VERSION", ["DOCUMENT_ID", "VERSION_KEY"], "VERSION_NO")           # 문서별 판본 키와 버전 번호를 읽어 중복 삽입 방지
    version_no = versions.get((document_id, version_key))                                                             # 같은 공개 판본이 이미 있으면 기존 버전 번호 재사용

    if version_no is None:                                                                                            # 동일 공개본이 없으면 같은 문서의 최대 판본 번호 다음 값을 사용
        version_no = max((number for (doc, _), number in versions.items() if doc == document_id), default=0) + 1      # 동일 문서의 기존 최대 번호 다음 판본을 배정
    body = parsed["body"]                                                                                             # 문서 파서가 만든 전체 원문을 판본 본문으로 사용
    add_missing(connection, "TCA_DOCUMENT_VERSION", ["DOCUMENT_ID", "VERSION_NO"], [                                  # 없는 판본만 추가하고 본문 해시와 파서 상태 기록
        {"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "VERSION_KEY": version_key, **version,
         "EXTRACTED_BODY": body, "BODY_HASH": sha256_text(body), "EXTRACTION_VERSION": extraction,
         "PROCESS_STATE": "EXTRACTED"}])
    add_missing(connection, "TCA_DOC_VERSION_ARTIFACT", ["DOCUMENT_ID", "VERSION_NO", "SOURCE_ARTIFACT_ID"], [        # 판본과 원본 파일의 본문 역할 연결 추가
        {"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "SOURCE_ARTIFACT_ID": artifact_id,
         "ARTIFACT_ROLE": "BODY"}])
    rows = []                                                                                                         # 위치별 원문 구간과 출처 메타데이터를 담을 상세 행

    for item in parsed["locations"]:                                                                                  # 페이지·연번·표 단위의 파서 위치 정보를 순회
        text = body[item["start"]:item["end"]]                                                                        # 시작 포함·끝 제외 오프셋으로 원문 일부 추출
        is_page = item["kind"] == "PAGE"                                                                              # PDF 페이지 위치일 때만 OCR 미사용 사실을 저장
        rows.append({"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "LOCATION_NO": item["no"],                 # 추출 본문과 해당 위치의 식별·관계 정보 구성
                     "LOCATION_KIND": item["kind"], "SOURCE_LOCATOR": item["locator"], "FILE_PAGE_NO": item["page"],
                     "PRINTED_PAGE_LABEL": None, "OCR_USED": 0 if is_page else None, "START_OFFSET": item["start"],
                     "END_OFFSET": item["end"], "LOCATION_BODY": text, "LOCATION_BODY_HASH": sha256_text(text),
                     "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None, "SOURCE_ARTIFACT_ID": artifact_id,
                     "PARENT_LOCATION_NO": item["parent"]})
    add_missing(connection, "TCA_DOCUMENT_LOCATION", ["DOCUMENT_ID", "VERSION_NO", "LOCATION_NO"], rows)              # 위치 행은 문서·판본·위치 번호 복합키 기준으로 누락분만 적재
    return document_id, version_no                                                                                    # 결정 근거에서 참조할 문서 ID와 판본 번호 반환


# ==============================================================
# 결정 부모 ID를 확보하고 각 세번 상세 및 Oracle 문서 위치 연결을 기록
# ==============================================================
def save_decisions(connection: oracledb.Connection, source_id: str, territory_id: str, document: tuple, decisions: list[dict]) -> None:
    editions = select_map(connection, "TCA_HS_EDITION", ["SCHEME_CODE", "EDITION_KEY"], "HS_EDITION_ID")              # 현행 코드 체계·판본 키별 ID 조회
    hsk_edition = editions[("KOREAN_HSK", "HSK2026")]                                                                 # 2026 대한민국 HSK 판본 ID를 상세 연결 기준으로 선택
    codes = select_map(connection, "TCA_HS_CODE", ["HS_EDITION_ID", "HS_CODE"])                                       # 현재 적재된 판본별 HS 코드 집합 조회
    hsk_codes = {code for edition, code in codes if edition == hsk_edition}                                           # 선택한 판본의 코드만 멤버십 검사 집합으로 구성
    known, _ = add_missing(connection, "TCA_CLASSIFICATION_DECISION", ["DATA_SOURCE_ID", "DECISION_KEY"], [           # 분류 결정의 업무 키로 기존·신규 부모 ID 조회
        {"DATA_SOURCE_ID": source_id, "CUSTOMS_TERRITORY_ID": territory_id, **decision["row"]}
        for decision in decisions], "CLASSIFICATION_DECISION_ID")
    items, evidence = [], []                                                                                          # 분류 번호 상세 및 원문 위치 근거 행을 각각 누적

    for decision in decisions:                                                                                        # 부모 결정 ID를 기준으로 번호와 원문 근거를 연결
        decision_id = known[(source_id, decision["row"]["DECISION_KEY"])]                                             # 부모 결정 ID를 상세 세번과 원문 연결의 키로 사용
        items += [{"CLASSIFICATION_DECISION_ID": decision_id, **item}
                  for item in build_items(decision, hsk_codes, hsk_edition)]
        evidence.append({"CLASSIFICATION_DECISION_ID": decision_id, "EVIDENCE_NO": 1, "ITEM_NO": None,                # 해당 연번 원문 위치를 결정 전체의 근거로 등록
                         "DOCUMENT_ID": document[0], "VERSION_NO": document[1],
                         "LOCATION_NO": decision["location_no"], "EVIDENCE_ROLE": "DECISION_TEXT"})
    add_missing(connection, "TCA_CLASSIFICATION_DECISION_ITEM", ["CLASSIFICATION_DECISION_ID", "ITEM_NO"], items)     # 결정별 번호 상세 중 기존에 없는 행만 적재
    add_missing(connection, "TCA_CLASSIFICATION_DECISION_EVIDENCE",                                                   # 결정별 근거 위치를 복합 업무 키로 누락 적재
                ["CLASSIFICATION_DECISION_ID", "EVIDENCE_NO"], evidence)


# ==============================================================
# PDF와 HWP 파싱 결과를 계획으로 보여 주고 --execute에만 Oracle 적재
# 부모 출처·원천 파일과 영역을 준비한 뒤 문서 판본·위치·결정을 추가한다.
# ==============================================================
def main() -> None:
    args = parse_arguments("TCA 원문·품목분류 결정 적재")                                                                       # --execute가 없으면 읽기 전용 계획 모드로 동작
    notice = parse_notice(catalog.NOTICE_FILE)                                                                        # 품목분류 변경고시 PDF 원문·연번·위치 파싱
    schedule = parse_schedule(catalog.SCHEDULE_FILE)                                                                  # 관세율표 HWP의 통칙·부·류 주와 위치 파싱
    decisions = build_decisions(notice)                                                                               # 목차 연번을 검토 전 상태의 결정 입력으로 구성
    print(f"변경고시: 목차 {len(notice['index'])} / 본문 분리 {len(notice['entries'])} / 위치 "
          f"{dict(Counter(item['kind'] for item in notice['locations']))}")
    print(f"결정 {len(decisions)} / 상태 {dict(Counter(d['row']['DECISION_STATUS_CODE'] for d in decisions))} / 검토 "
          f"{dict(Counter(d['row']['REVIEW_STATE'] for d in decisions))} / 번호 "
          f"{sum(len(d['previous']) + len(d['decided']) for d in decisions)}")
    print(f"관세율표: 위치 {dict(Counter(item['kind'] for item in schedule['locations']))}")

    if not args.execute:                                                                                              # 원천 파싱·계획 집계까지만 실행하고 쓰기 전 종료
        print("dry-run: 저장하지 않았습니다.")
        return                                                                                                        # 명시적인 실행 옵션이 없으면 DB 연결 및 쓰기 없이 종료

    with open_connection() as connection:                                                                             # 명시적 --execute인 경우에만 Oracle 세션 생성
        source_ids = catalog.ensure_sources(connection)                                                               # 데이터 출처 부모 행 ID 확보
        artifacts = catalog.ensure_artifacts(connection, source_ids, ["class_notice_pdf", "tariff_schedule_hwp"])     # 출처별 PDF·HWP 원본 파일 ID 등록
        territories = ensure_territories(connection, read_countries())                                                # 참조 국가 파일 기반 관세 영역 ID 확보
        _, _, notice_url, _, _, notice_date = catalog.FILES["class_notice_pdf"]                                       # 변경고시 원천 카탈로그의 공개 URL과 날짜
        notice_id = save_document(                                                                                    # 변경고시의 문서·판본·원문 위치를 저장하고 ID를 받아 결정 근거에 사용
            connection, source_ids["SRC_CLASS_NOTICE"], artifacts["class_notice_pdf"], NOTICE_DOCUMENT,
            {"TITLE": "수출입물품 등에 대한 품목분류 변경고시 [별표]", "ISSUER_NAME": "관세청",
             "CANONICAL_URL": notice_url, "SOURCE_REVISION_REF": "관세청고시 제2026-55호",
             "PROMULGATED_ON": notice_date, "EVENT_ON": None, "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None,
             "SOURCE_UPDATED_AT": None, "PRIOR_VERSION_NO": None}, notice)
        _, _, schedule_url, _, _, schedule_date = catalog.FILES["tariff_schedule_hwp"]                                # 관세율표 원천 카탈로그의 공개 URL과 날짜
        save_document(                                                                                                # 관세율표 문서도 동일 구조로 등록해 추출 원문과 위치를 보존
            connection, source_ids["SRC_TARIFF_SCHEDULE"], artifacts["tariff_schedule_hwp"], SCHEDULE_DOCUMENT,
            {"TITLE": "관세법 [별표] 관세율표", "ISSUER_NAME": "대한민국", "CANONICAL_URL": schedule_url,
             "SOURCE_REVISION_REF": "개정 2022.12.31", "PROMULGATED_ON": schedule_date, "EVENT_ON": None,
             "EFFECTIVE_FROM": None, "EFFECTIVE_TO_EXCL": None, "SOURCE_UPDATED_AT": None,
             "PRIOR_VERSION_NO": None}, schedule)
        save_decisions(connection, source_ids["SRC_CLASS_NOTICE"], territories["KOR"], notice_id, decisions)          # 대한민국 영역의 결정 행·세번 상세·원문 근거 적재


if __name__ == "__main__":
    main()                                                                                                            # 직접 모듈 실행일 때만 CLI 계획 또는 DB 적재 시작
