# 원본: simple_project_graph, sync_packages.py 로 복사
"""사전심사 신청서 초안을 고시 HWPX 원본의 빈 칸과 빈 문단에 채웁니다.

원본 XML 은 다시 만들지 않고 글을 넣을 자리만 고칩니다. 표준 라이브러리만 씁니다.
채운 파일이 한글에서 열리는지는 아직 확인하지 않았습니다.
"""

import io                                                                      # 메모리에서 ZIP 만들기
import re                                                                      # 문단·칸 위치 찾기
import zipfile                                                                 # HWPX 는 ZIP + XML
from xml.sax.saxutils import escape                                            # 사용자 글을 XML 에 안전하게

from .trade_form_draft_service import NEEDED, NOTICE, RULING, FormDraft        # 채울 값
from .trade_form_pdf_service import HWPX_FILES, form_file                          # 서식 원본

SECTION = "Contents/section0.xml"
CELLS = {"name": (14, 2), "model": (15, 2), "spec": (16, 2), "origin": (17, 2), "price": (17, 8),  # 갑지 표의 (행, 열)
         "code": (19, 2), "customs": (19, 8)}
HEADINGS = {"d1": "1. 품명", "d2": "2. 구조 및 형태", "d3": "3. 기능 및 용도", "d4": "4. 성분", "d5": "5. 제출서류",  # 을지 제목
            "d6": "6. 신청인의 분류의견"}
PARAGRAPH = re.compile(r"<hp:p[ >]|</hp:p>")
EMPTY_RUN = re.compile(r'<hp:run charPrIDRef="(\d+)"(?:/>|>(?:<hp:t/>|<hp:t>\s*</hp:t>)</hp:run>)')  # 글이 없거나 공백뿐인 자리
LINES = re.compile(r"<hp:linesegarray>.*?</hp:linesegarray>", re.DOTALL)        # 한글이 저장해 둔 줄 배치 (지우면 다시 계산)


# ==============================================================
# 본문 바로 아래 문단의 (시작, 끝). 표 안의 문단은 바깥 문단에 포함됨
# ==============================================================
def top_paragraphs(xml: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    depth, start = 0, 0

    for match in PARAGRAPH.finditer(xml):
        if match.group() == "</hp:p>":
            depth -= 1
            if depth == 0:
                spans.append((start, match.end()))
        else:
            start = match.start() if depth == 0 else start
            depth += 1
    return spans


def plain(part: str) -> str:
    return "".join(re.findall(r"<hp:t>([^<]*)", part)).strip()


# ==============================================================
# 빈 문단 하나를 본떠 글 한 줄에 문단 하나를 만듦
# ==============================================================
def filled(empty: str, text: str) -> str:
    safe: str = escape(re.sub(r"[\x00-\x08\x0b-\x1f]", "", text))
    return EMPTY_RUN.sub(lambda m: f'<hp:run charPrIDRef="{m[1]}"><hp:t>{safe}</hp:t></hp:run>', LINES.sub("", empty), count=1)


def fill_cell(xml: str, row: int, column: int, text: str) -> str:
    address: str = f'<hp:cellAddr colAddr="{column}" rowAddr="{row}"/>'
    end: int = xml.index(address)                                               # 갑지 표가 문서의 첫 표라 처음 것이 맞음
    start: int = xml.rindex("<hp:tc ", 0, end)
    cell: str = xml[start:end]
    first: re.Match = re.search(r"<hp:p [^>]*>.*?</hp:p>", cell, re.DOTALL)

    if not first or not EMPTY_RUN.search(first.group()):
        raise ValueError("서식의 빈 칸을 찾지 못했어요")
    body: str = "".join(filled(first.group(), line) for line in text.split("\n"))
    return xml[:start] + cell[:first.start()] + body + cell[first.end():] + xml[end:]


# ==============================================================
# 을지: 제목 뒤 '☞' 안내 다음의 빈 문단에 내용을 넣음
# ==============================================================
def fill_section(xml: str, heading: str, text: str) -> str:
    spans = top_paragraphs(xml)
    at: int = next(i for i, (a, b) in enumerate(spans) if plain(xml[a:b]).startswith(heading))
    empty: int | None = None

    for i in range(at + 1, len(spans)):
        part: str = xml[spans[i][0]:spans[i][1]]

        if "<hp:tbl " in part:                                                  # 다음 제목 표
            break
        if not plain(part) and EMPTY_RUN.search(part):
            empty = i
            break
    if empty is None:                                                           # 빈 문단이 없으면 안내 뒤에 덧붙임
        source: str = next(xml[a:b] for a, b in spans if not plain(xml[a:b]) and EMPTY_RUN.search(xml[a:b]) and "<hp:tbl " not in xml[a:b])
        last: int = spans[-1][1]
        return xml[:last] + "".join(filled(source, line) for line in text.split("\n")) + xml[last:]
    a, b = spans[empty]
    return xml[:a] + "".join(filled(xml[a:b], line) for line in text.split("\n")) + xml[b:]


# ==============================================================
# 초안을 채운 HWPX 바이트. 사전심사 신청서만 지원
# ==============================================================
def render_hwpx(draft: FormDraft) -> bytes:
    if draft.kind != RULING:
        raise ValueError("HWPX 는 사전심사 신청서만 만들 수 있어요")

    with zipfile.ZipFile(form_file(HWPX_FILES[RULING])) as source:
        xml: str = source.read(SECTION).decode("utf-8")

        for row in draft.entries:
            if row.key == "direction":
                xml = xml.replace("□ 수입", "■ 수입", 1)
            elif row.key in CELLS:
                xml = fill_cell(xml, *CELLS[row.key], row.value or NEEDED)
            else:
                xml = fill_section(xml, HEADINGS[row.key], row.value or NEEDED)

        # 끝에 직접 채울 칸과 참고를 덧붙이고, 첫 줄에 초안 문구를 넣음
        spans = top_paragraphs(xml)
        empty: str = next(xml[a:b] for a, b in reversed(spans) if "<hp:tbl " not in xml[a:b] and EMPTY_RUN.search(xml[a:b]))
        extra: list[str] = ["", NOTICE, *(line for title, rows in draft.appendix for line in (f"[별지] {title}", *rows)),
                            "[직접 채워야 하는 칸]", *draft.blanks, "[참고]", *draft.notes]
        xml = xml[:spans[-1][1]] + "".join(filled(empty, line) for line in extra) + xml[spans[-1][1]:]
        xml = xml.replace("[별지 제1호서식 － 갑지]", f"[별지 제1호서식 － 갑지]  ※ {NOTICE}", 1)
        buffer = io.BytesIO()

        with zipfile.ZipFile(buffer, "w") as target:
            for info in source.infolist():                                      # mimetype 이 첫 항목·무압축인 순서를 그대로 유지
                target.writestr(info, xml.encode("utf-8") if info.filename == SECTION else source.read(info))
    return buffer.getvalue()
