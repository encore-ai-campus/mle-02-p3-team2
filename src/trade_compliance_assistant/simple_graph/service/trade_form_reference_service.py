# 원본: simple_project_graph, sync_packages.py 로 복사
"""문서 설명에 쓸 근거 자료를 읽기만 해서 가져오고, 관세청 공식 조회 주소를 만듭니다.

패키지의 TradeRepository 읽기 메서드(자료 사용 정책, 청크, 결정, 품명, 표준품명)만 부릅니다.
데이터·스키마를 바꾸지 않고, 모델을 부르지 않습니다. WCO HS 해설서는 가져오지 않고 관세청 조회 주소만 만듭니다.
"""

import logging                                                                 # 조회 실패는 종류만 남김
from functools import lru_cache                                                # 같은 프로세스에서 한 번만 읽음

from ..repository.trade_repository import TradeRepository                      # 이 패키지의 읽기 전용 조회
from .hs_code_util import normalize_code                                       # 번호를 숫자만 남김

RULE_KIND = "CLASSIFICATION_RULE"                                              # 통칙·부와 류의 주 원문
CLIP_URL = "https://unipass.customs.go.kr/clip/hsinfosrch/"                    # 관세법령정보포털 품목 조회


def squash(text: str) -> str:
    return "".join((text or "").split())


# ==============================================================
# 관세청 CLIP 바로가기. 원문을 가져오거나 저장하지 않고 주소만 만듦 (화면 내부 주소라 바뀔 수 있음)
#   detail: HSK 10자리를 고른 때만 그 번호의 상세정보
#   note  : 그 호의 해설 탭(국문). aplyYy(적용 연도)가 없으면 본문이 비어서 반드시 넣음
# ==============================================================
def clip_links(code: str, year: int) -> dict[str, str]:
    digits: str = normalize_code(code) or ""
    links: dict[str, str] = {}

    if len(digits) == 10:
        links["detail"] = f"{CLIP_URL}openULS0201007Q.do?cntyCd=KR&searchVal={digits}"

    if len(digits) >= 4:
        links["note"] = (f"{CLIP_URL}openULS0202002Q.do?searchVal={digits}&aplyYy={year}"
                         "&manlOrgnTpcd=01&tabTpcd=3&engl=N&euTp=N&opnMod=P")
    return links


# ==============================================================
# 규정 청크·6자리 품명·변경고시 결정. 처음 한 번만 읽음 (실패하면 캐시하지 않고 다음에 다시 시도)
# ==============================================================
@lru_cache(maxsize=1)
def load_all() -> dict:
    repository = TradeRepository()

    try:
        policy = repository.load_policy()
        chunks: list[dict] = repository.load_chunks(policy)
        headings: list[dict] = repository.load_hs_headings(policy)
        ids: list[str] = list(dict.fromkeys(row["classification_decision_id"] for row in chunks
                                            if row.get("classification_decision_id") is not None))
        cases: list[dict] = repository.decision_documents(policy, ids)
    finally:
        repository.close()
    units: dict[str, list[dict]] = {}

    for row in sorted((row for row in chunks if row["document_kind"] == RULE_KIND), key=lambda row: row["chunk_no"]):
        units.setdefault(squash(row["unit_locator"]), []).append(row)
    return {"units": units, "cases": cases, "edition": headings[0]["edition_label"] if headings else "",
            "english": {row["hs_code"]: " ".join((row.get("name_en") or "").split()) for row in headings}}


# ==============================================================
# 주·통칙 원문, 이 6자리를 결정한 고시, 6자리 영문 품명. 읽지 못하면 None
#   반환: {notes: [{unit, text, url}], cases: [근거 문서], edition, english}
# ==============================================================
def load_reference(units: list[str], hs6: str) -> dict | None:
    try:
        return read_reference(units, hs6)
    except Exception as error:                                                  # DB 연결·권한 문제여도 화면은 계속 보여 줌
        logging.getLogger(__name__).warning("문서 근거 자료를 읽지 못함: %s", type(error).__name__)
        return None


# 실패를 구분해야 하는 화면은 예외를 그대로 받는 이 함수를 씀
def read_reference(units: list[str], hs6: str) -> dict:
    found: dict = load_all()
    notes: list[dict] = []

    for unit in units:
        rows: list[dict] = found["units"].get(squash(unit), [])

        if rows:
            notes.append({"unit": unit, "text": "\n".join(row["chunk_body"] for row in rows), "url": rows[0].get("canonical_url") or ""})
    cases: list[dict] = [case for case in found["cases"]
                         if hs6 in case["decision"].get("decided_hs6", []) and case["decision"].get("status") != "삭제"]
    return {"notes": notes, "cases": cases, "edition": found["edition"], "english": found["english"].get(hs6, "")}


# ==============================================================
# 관세청 표준품명과 규격 항목 (HSK 10자리). 품명마다 규격 이름과 고를 수 있는 값을 묶음
#   신고할 때 무엇을 적는지 알려 주는 참고 자료이며, 번호를 정하는 근거나 이 물품의 사실로 쓰지 않음
#   반환: [{name, title, specs: [{name, values}]}]. 자료가 없거나 읽지 못하면 빈 목록
# ==============================================================
STANDARD_SOURCE = "관세청, 관세청 표준품명 20260101, 공공데이터포털 (공공누리 제1유형: 출처표시)"


@lru_cache(maxsize=256)
def read_standard_items(code: str) -> tuple[dict, ...]:
    repository = TradeRepository()

    try:
        lines: list[dict] = repository.standard_item_lines(repository.load_policy(), code)
    finally:
        repository.close()
    items: dict[str, dict] = {}

    for line in lines:
        item: dict = items.setdefault(line["item_no"], {"name": line["name_ko"] or "", "title": line["item_name"] or "", "specs": {}})

        if line["spec_name"]:
            item["specs"].setdefault((line["spec_no"], line["spec_name"]), []).append(line["detail"] or line["spec_value"] or "")
    return tuple(item | {"specs": [{"name": name, "values": values} for (_, name), values in item["specs"].items()]} for item in items.values())


def standard_items(code: str) -> list[dict]:
    if len(code) != 10:
        return []
    try:
        return list(read_standard_items(code))
    except Exception as error:  # DB 연결·권한 문제여도 상담은 계속함
        logging.getLogger(__name__).warning("표준품명을 읽지 못함: %s", type(error).__name__)
        return []


# ==============================================================
# 고른 번호의 한국 관세율 행. 질문에서 관세율을 묻지 않아 조회한 세율이 없을 때 화면이 읽음 (모델 호출 없음)
#   반환: 관세율 근거 문서의 세율 행. 10자리면 그 번호의 행만. 자료가 없거나 읽지 못하면 빈 목록
# ==============================================================
@lru_cache(maxsize=256)
def read_korean_rates(code: str) -> tuple[dict, ...]:
    repository = TradeRepository()

    try:
        document: dict | None = repository.tariff_document("KOR", code[:6], "", repository.rates(repository.load_policy(), "KOR", code[:6]), code)
    finally:
        repository.close()
    rows: list[dict] = [*document["rates"], *(document.get("hidden_rates") or [])] if document else []
    return tuple(row for row in rows if len(code) < 10 or row["national_code"] == code)


def korean_rate_rows(code: str) -> list[dict]:
    if len(code) < 6:
        return []
    try:
        return list(read_korean_rates(code))
    except Exception as error:  # DB 연결·권한 문제여도 화면은 계속 보여 줌
        logging.getLogger(__name__).warning("관세율을 읽지 못함: %s", type(error).__name__)
        return []


def spec_names(items: list[dict]) -> list[str]:
    return list(dict.fromkeys(spec["name"] for item in items for spec in item["specs"]))


# ==============================================================
# 표준품명과 규격 항목에서 나온 추가 확인 사항
# ==============================================================
def standard_questions(items: list[dict]) -> list[str]:
    names: list[str] = [item["name"] for item in items if item["name"]]
    asks: list[str] = []

    if len(names) > 1:
        asks.append(f"관세청 표준품명: {', '.join(names[:8])}{f' 등 {len(names)}가지' if len(names) > 8 else ''} 가운데 어느 것인지 알려 주세요.")
    if specs := spec_names(items):
        asks.append(f"관세청 표준 규격 항목: {', '.join(specs)}")
    return asks


def standard_lines(items: list[dict]) -> list[str]:
    lines: list[str] = []

    for item in items:
        lines.append(f"{item['name']} ({item['title']})" if item["title"] and item["title"] != item["name"] else item["name"])
        lines += [f"    · {spec['name']}: {', '.join(spec['values'][:6])}{f' 등 {len(spec["values"])}가지' if len(spec['values']) > 6 else ''}"
                  for spec in item["specs"]]
    return [*lines, f"출처: {STANDARD_SOURCE}"] if lines else []
