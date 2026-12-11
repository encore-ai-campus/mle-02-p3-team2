"""품목분류 변경고시 별표(PDF)와 관세율표(HWP)를 원문 전문 + 위치 목록으로 바꿉니다.

위치(location) 하나는 전문 안의 [start, end) 구간입니다.
    {"no", "kind", "locator", "start", "end", "parent", "page"}
원문에 없는 값은 만들지 않고, 찾지 못한 항목은 None 으로 둡니다.
"""

import re
from datetime import date

import pymupdf                                                      # PDF 텍스트·표 추출

from .hwp_reader import read_paragraphs

# 연번 본문의 첫머리인지 확인하는 표현 (쪽 번호·목록 번호와 구분)
ENTRY_HEAD = re.compile(r"품목분류.{0,6}고시|고시제?\d{4}-\d+호")
# 연번 본문 안의 구역 표지. 원문은 글자 사이에 공백·줄바꿈이 섞여 있다.
MARKERS = {
    "description": r"물\s*품\s*(?:설\s*명|개\s*요)",
    "previous": r"변\s*경\s*전",
    "decided": r"변\s*경\s*후",
    "reason": r"(?:변\s*경|분\s*류|결\s*정)\s*사\s*유",
    "apply": r"\(\s*(?:시\s*행\s*일|적\s*용\s*일)\s*\)",
    "goods_table": r"번\s*호\s*\n\s*품\s*\n?\s*명",
}
HS_CODE = re.compile(r"(?<![\d.\-])(\d{4})\.(\d{2})(?:-(\d{4}))?(?!\d)")
PRIOR_REF = re.compile(r"(?:품목분류|검사분류|분류\d*과|세원\d*과)[가-힣\d]*-\d+호?")
MEETING = re.compile(r"\d{4}년(?:도)?제\d+(?:차|회)(?:관세)?품목분류(?:위원회|협의회|실무위원회)")


def squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text)


# ==============================================================
# 품목분류 변경고시 별표
# ==============================================================
def read_index(document) -> tuple[dict[int, dict], int]:
    """앞부분의 목차 표: {연번: {notice, title, page}} 와 목차의 마지막 쪽(0부터)."""
    index, last_page = {}, 0

    for number, page in enumerate(document):
        text = page.get_text()

        if number > 3 and ("고시번호" not in text or "비고" not in text):
            break

        for table in page.find_tables().tables:

            for row in table.extract():

                if row and row[0] and row[0].strip().isdigit() and len(row) == 4:
                    index[int(row[0])] = {"notice": (row[1] or "").replace("\n", " ").strip(),
                                          "title": " ".join((row[2] or "").split()), "page": number + 1}
        last_page = number
    return index, last_page


def notice_number_and_date(text: str) -> tuple[str | None, date | None]:
    """"2015-14호('15.4.21)" -> ('제2015-14호', 2015-04-21)."""
    flat = squeeze(text)
    number = re.search(r"(\d{4}-\d+)호", flat)
    day = re.search(r"['‘’](\d{2})\.(\d{1,2})\.(\d{1,2})", flat)
    published = None

    if day:
        try:
            published = date(2000 + int(day[1]), int(day[2]), int(day[3]))
        except ValueError:
            published = None
    return (f"제{number[1]}호" if number else None), published


def deletion_status(title: str) -> tuple[str, date | None, str | None]:
    """목차 제목의 삭제 표시 -> (상태 코드, 일자, 재변경 연번 원문)."""

    if "삭제" not in title:
        return "ACTIVE", None, None
    day = re.search(r"삭제\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})", title)
    changed = date(int(day[1]), int(day[2]), int(day[3])) if day else None
    successors = re.findall(r"(\d+)\s*번", title) if "재변경" in title else []
    return ("REPLACED" if successors else "DELETED"), changed, ",".join(successors) or None


def find_sections(text: str) -> dict[str, tuple[int, int]]:
    """연번 본문에서 표지별 (시작, 끝) 구간. 표지는 정해진 순서로 처음 나오는 것을 쓴다."""
    starts, cursor = {}, 0

    for name, pattern in MARKERS.items():

        if match := re.search(pattern, text[cursor:]):
            starts[name] = (cursor + match.start(), cursor + match.end())
            cursor += match.end()
    ordered = sorted(starts.items(), key=lambda item: item[1][0])
    sections = {}

    for position, (name, (_, body_start)) in enumerate(ordered):
        end = ordered[position + 1][1][0] if position + 1 < len(ordered) else len(text)
        sections[name] = (body_start, end)
    return sections


def clean_block(text: str) -> str | None:
    cleaned = re.sub(r"^[\s:：\-ㅇ○]+|[\sㅇ○*]+$", "", text)
    cleaned = re.sub(r"^HS\s*품\s*목\s*번\s*호\s*[:：]?\s*", "", cleaned)
    return cleaned or None


def hs_codes_in(text: str) -> list[str]:
    """원문에 나온 순서대로의 번호 표기 (중복 제거). '8542.31' 처럼 6자리만 적힌 것도 포함."""
    found = []

    for match in HS_CODE.finditer(squeeze(text)):
        found.append(match[1] + "." + match[2] + (f"-{match[3]}" if match[3] else ""))
    return list(dict.fromkeys(found))


def parse_entry(text: str) -> dict:
    sections = find_sections(text)
    part = {name: text[start:end] for name, (start, end) in sections.items()}
    flat = squeeze(text)
    meeting = MEETING.search(flat)
    prior = list(dict.fromkeys(PRIOR_REF.findall(flat)))
    return {
        "sections": sections,
        "description": clean_block(part.get("description", "")),
        "previous_codes": hs_codes_in(part.get("previous", "")),
        "decided_codes": hs_codes_in(part.get("decided", "")),
        "previous_text": clean_block(part.get("previous", "")),
        "decided_text": clean_block(part.get("decided", "")),
        "reason": clean_block(part.get("reason", "")),
        "apply_rule": clean_block(part.get("apply", "")),
        "meeting": meeting[0] if meeting else None,
        "prior_refs": ", ".join(prior)[:500] or None,
    }


def parse_notice(path) -> dict:
    """반환: {body, locations, entries, index}. entries 의 section_no 는 연번 본문의 위치 번호."""
    document = pymupdf.open(path)
    index, last_index_page = read_index(document)
    body, locations, page_ranges = "", [], []

    for number, page in enumerate(document):
        text = page.get_text() + "\n"                               # 글자 없는 쪽도 위치를 남긴다
        page_ranges.append((len(body), len(body) + len(text)))
        locations.append({"no": number + 1, "kind": "PAGE", "locator": f"{number + 1}쪽", "start": len(body),
                          "end": len(body) + len(text), "parent": None, "page": number + 1})
        body += text

    # 연번 본문의 시작: 목차 뒤에서 "N." 다음에 고시 제목이 오는 곳을 연번 순서대로 찾는다
    starts, cursor = [], page_ranges[last_index_page][1]

    for entry_no in sorted(index):

        for match in re.finditer(rf"\n[ \t]*{entry_no}[ \t]*\.", body[cursor - 1:]):
            begin = cursor - 1 + match.start() + 1
            head = squeeze(body[cursor - 1 + match.end():cursor - 1 + match.end() + 400])[:260]

            if ENTRY_HEAD.search(head):
                starts.append((entry_no, begin))
                cursor = cursor - 1 + match.end()
                break

    def page_of(offset: int) -> int:
        return next(number for number, (start, end) in enumerate(page_ranges, start=1) if start <= offset < end)

    entries = {}

    for position, (entry_no, begin) in enumerate(starts):
        end = starts[position + 1][1] if position + 1 < len(starts) else len(body)
        text = body[begin:end]
        first, last = page_of(begin), page_of(end - 1)
        section_no = len(locations) + 1
        pages = f"{first}쪽" if first == last else f"{first}~{last}쪽"
        locations.append({"no": section_no, "kind": "SECTION", "locator": f"연번 {entry_no} ({pages})",
                          "start": begin, "end": end, "parent": None, "page": None})
        parsed = parse_entry(text)

        if "goods_table" in parsed["sections"]:
            table_start = begin + parsed["sections"]["goods_table"][0]
            locations.append({"no": len(locations) + 1, "kind": "TABLE",
                              "locator": f"연번 {entry_no} 품명·종전공문 표", "start": table_start, "end": end,
                              "parent": section_no, "page": None})
        entries[entry_no] = {**parsed, "section_no": section_no, "start": begin, "end": end, "first_page": first,
                             "last_page": last}
    return {"body": body, "locations": locations, "entries": entries, "index": index}


# ==============================================================
# 관세율표: 해석에 관한 통칙, 부의 주, 류의 주
# 배열: 통칙 → "제N부" → 제목 → "주:" → 주 → "제N류" → 제목 → "주:" → 주 → "번 호"(세율표)
# 세율표 부분은 위치를 만들지 않는다 (세율은 정형 데이터로 적재한다).
# ==============================================================
PART_MARK = re.compile(r"^제(\d+)(부|류)$")
RULE_START = re.compile(r"^([1-7])\.")
NOTE_START = re.compile(r"^(\d{1,2})\.")
NOTE_HEADS = ("주", "주:", "소호주", "소호주:", "보충주", "보충주:")


def parse_schedule(path) -> dict:
    """반환: {body, locations, units}. units: 청크를 만들 단위 {no, title, context}."""
    paragraphs = read_paragraphs(path)
    body, offsets = "", []

    for paragraph in paragraphs:
        offsets.append(len(body))
        body += paragraph + "\n"
    offsets.append(len(body))
    flat = [squeeze(paragraph) for paragraph in paragraphs]
    locations, units = [], []

    def add(kind: str, locator: str, first: int, last: int, parent: int | None = None) -> int:
        number = len(locations) + 1
        locations.append({"no": number, "kind": kind, "locator": locator, "start": offsets[first],
                          "end": offsets[last], "parent": parent, "page": None})
        return number

    rule_title = next(i for i, text in enumerate(flat) if text == "관세율표의해석에관한통칙")
    first_part = next(i for i in range(rule_title, len(flat)) if flat[i] == "제1부")
    rule_starts = []

    for i in range(rule_title + 1, first_part):

        if (match := RULE_START.match(paragraphs[i])) and int(match[1]) == len(rule_starts) + 1:
            rule_starts.append(i)

    for position, start in enumerate(rule_starts):
        end = rule_starts[position + 1] if position + 1 < len(rule_starts) else first_part
        name = f"해석에 관한 통칙 제{position + 1}호"
        units.append({"no": add("ARTICLE", name, start, end), "title": name, "context": "관세율표의 해석에 관한 통칙"})

    marks = [i for i in range(first_part, len(flat)) if PART_MARK.match(flat[i])]
    section_title = ""

    for position, start in enumerate(marks):
        limit = marks[position + 1] if position + 1 < len(marks) else len(flat)
        table = next((i for i in range(start, limit) if flat[i] == "번호"), limit)
        number, level = PART_MARK.match(flat[start]).groups()
        title = paragraphs[start + 1] if start + 1 < table else ""

        if level == "부":
            section_title = f"제{number}부 {title}"
        note_start = next((i for i in range(start + 1, table) if flat[i] in NOTE_HEADS), None)

        if note_start is None:
            continue
        name = f"제{number}{level} 주"
        context = section_title if level == "부" else f"{section_title} > 제{number}류 {title}"
        parent = add("SECTION", name, start, table)
        numbered = [i for i in range(note_start, table) if NOTE_START.match(paragraphs[i])]

        for index, note in enumerate(numbered):
            end = numbered[index + 1] if index + 1 < len(numbered) else table
            label = NOTE_START.match(paragraphs[note])[1]
            sub = "소호주" if any(flat[i].startswith("소호주") for i in range(note_start, note)) else "주"
            add("NOTE", f"제{number}{level} {sub} 제{label}호", note, end, parent)
        units.append({"no": parent, "title": f"{name} ({title})", "context": context})
    return {"body": body, "locations": locations, "units": units}
