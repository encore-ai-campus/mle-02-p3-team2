# 원본: simple_project_graph, sync_packages.py 로 복사
"""서식 초안을 공식 PDF 원본 위에 얹어 PDF 로 만듭니다.

한글 프로그램 없이 PyMuPDF 만 씁니다. 원본 파일은 읽기만 하고, 칸에 다 들어가지 않는 내용은 뒤에 붙임 쪽을 더합니다.
"""

from pathlib import Path                                                       # 서식 원본 위치

import hashlib                                                             # 받은 서식이 확인한 판인지 비교
import json                                                                # 서식 출처 목록(manifest) 읽기
import os                                                                  # TRADE_FORM_DIR 설정
import pymupdf                                                                 # PDF 읽기·쓰기·그림 변환

from .trade_form_draft_service import DECLARATION, NEEDED, NOTICE, RULING, FormDraft  # 채울 값

FORMS = Path(__file__).resolve().parents[2] / "docs" / "08_공식서식"            # 출처 목록(manifest)과 원본 기본 폴더
TEMPLATES = {                                                                  # (PDF 원본, 쓰는 쪽)
    RULING: (Path("02_사전심사_신청서") / "고시_별지1_품목분류사전심사_신청서_물품설명서.pdf", [0, 2]),
    DECLARATION: (Path("01_수입신고서") / "시행규칙_별지1의3_수입신고서.pdf", [0]),
}
HWPX_FILES = {RULING: Path("02_사전심사_신청서") / "고시_별지1_품목분류사전심사_신청서_물품설명서.hwpx"}  # 빈 서식(원본 그대로)

# 칸 위치: {key: (쪽, x0, y0, x1, y1)}. 위 원본의 선과 글자 좌표에서 잰 값이라 서식이 바뀌면 다시 재야 함
BOXES = {
    RULING: {"name": (0, 182, 285, 550, 300), "model": (0, 182, 300, 550, 315), "spec": (0, 182, 315, 550, 330),
             "origin": (0, 182, 330, 324, 345), "price": (0, 424, 330, 550, 345), "code": (0, 182, 359, 324, 374),
             "customs": (0, 424, 359, 550, 374), "d1": (1, 75, 175, 540, 218), "d2": (1, 75, 281, 540, 323),
             "d3": (1, 75, 386, 540, 429), "d4": (1, 75, 491, 540, 534), "d5": (1, 75, 616, 540, 662),
             "d6": (1, 75, 729, 540, 800)},
    DECLARATION: {"name_en": (0, 126, 386, 335, 402), "trade_name": (0, 126, 402, 335, 420), "brand": (0, 378, 386, 534, 402),
                  "model": (0, 58, 433, 151, 455), "material": (0, 154, 433, 247, 455), "code": (0, 112, 458, 246, 475)},
}
INK, WARN = (0.0, 0.1, 0.6), (0.8, 0.25, 0.0)                                   # 채운 글자색, 확인 필요·경고색
SIZES = {RULING: (10, 9), DECLARATION: (9, 8)}                                 # 서식 지정 글꼴(10~12pt, 8~10pt)에 가깝게. 더 줄이지 않음
PAGE_W, PAGE_H, MARGIN = 595, 842, 56                                           # 붙임 쪽 크기와 여백


# ==============================================================
# 원본 서식 파일 찾기. 팀 저장소에는 원본이 없으므로 각자 받아 둔 폴더를 쓸 수 있음
#   폴더: TRADE_FORM_DIR (없으면 docs/08_공식서식). 그 아래 경로는 manifest.json 의 path 와 같음
#   칸 좌표가 맞는 판인지 SHA-256 으로 확인. 다르면 어긋난 서식을 만들지 않고 알림
# ==============================================================
class FormMissing(ValueError):
    pass


def form_file(relative: Path) -> Path:
    folder: Path = Path(os.environ.get("TRADE_FORM_DIR") or FORMS)
    path: Path = folder / relative
    known: dict = {row["path"]: row for row in json.loads((FORMS / "manifest.json").read_text(encoding="utf-8-sig"))}
    row: dict = known[relative.as_posix()]

    if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]:
        return path
    problem: str = "받아 둔 서식이 확인한 판과 달라요" if path.is_file() else "원본 서식 파일이 없어요"
    raise FormMissing(f"{problem}: {relative.as_posix()}\n\n[공식 서식 내려받기]({row['url']}) 후 위 이름으로 "
                      "`docs/08_공식서식` 아래에 저장하거나, `.env` 의 `TRADE_FORM_DIR` 에 받아 둔 폴더를 적어 주세요.")


# ==============================================================
# 한글이 들어 있는 내장 글꼴. 보는 PC 에 글꼴이 없어도 보이도록 PDF 안에 넣음
# ==============================================================
def korean_font() -> pymupdf.Font:
    return pymupdf.Font("cjk")


# 글 한 문단을 폭에 맞춰 줄로 나눔 (한글은 띄어쓰기 없이도 끊김)
def wrap(text: str, font: pymupdf.Font, size: float, width: float) -> list[str]:
    lines: list[str] = [""]

    for char in text:
        if lines[-1] and font.text_length(lines[-1] + char, fontsize=size) > width:
            lines.append("")
        lines[-1] += char
    return lines


def write(page: pymupdf.Page, font: pymupdf.Font, x: float, y: float, text: str, size: float, color: tuple = INK) -> None:
    writer = pymupdf.TextWriter(page.rect, color=color)
    writer.append((x, y), text, font=font, fontsize=size)
    writer.write_text(page)


# ==============================================================
# 칸에 글을 넣음. 작은 쪽 글자로도 넘치면 False
# ==============================================================
def fill(page: pymupdf.Page, font: pymupdf.Font, rect: tuple, text: str, color: tuple, sizes: tuple) -> bool:
    x0, y0, x1, y1 = rect

    for size in sizes:
        lines: list[str] = [line for part in text.split("\n") for line in wrap(part, font, size, x1 - x0 - 4)]

        if len(lines) * size * 1.25 <= y1 - y0:
            for number, line in enumerate(lines):
                write(page, font, x0 + 2, y0 + size + number * size * 1.25, line, size, color)
            return True
    return False


# ==============================================================
# 붙임 쪽: 칸에 넘친 내용, 참고, 직접 채울 칸
# ==============================================================
def add_attachment(document: pymupdf.Document, font: pymupdf.Font, sections: list[tuple[str, list[str]]]) -> None:
    page: pymupdf.Page | None = None
    y: float = PAGE_H

    def put(text: str, size: float, color: tuple, indent: float = 0) -> None:
        nonlocal page, y

        for line in wrap(text, font, size, PAGE_W - 2 * MARGIN - indent):
            if y + size * 1.5 > PAGE_H - MARGIN:
                page = document.new_page(width=PAGE_W, height=PAGE_H)
                write(page, font, MARGIN, 36, NOTICE, 8, WARN)
                y = MARGIN
            y += size * 1.5
            write(page, font, MARGIN + indent, y, line, size, color)

    put("별지 (붙임 자료)", 14, (0, 0, 0))

    for title, lines in sections:
        y += 8
        put(title, 11, (0, 0, 0))

        for line in lines:
            for part in line.split("\n"):
                put(part, 9.5, INK, 10)


# ==============================================================
# 초안 한 건을 PDF 바이트로 만듦
# ==============================================================
def render_pdf(draft: FormDraft) -> bytes:
    relative, pages = TEMPLATES[draft.kind]
    path: Path = form_file(relative)
    font: pymupdf.Font = korean_font()
    overflow: list[tuple[str, list[str]]] = []

    with pymupdf.open(path) as source, pymupdf.open() as document:
        for number in pages:
            document.insert_pdf(source, from_page=number, to_page=number)

        for page in document:
            write(page, font, MARGIN, 36, NOTICE, 8, WARN)

        for row in draft.entries:
            if row.key == "direction":                                          # 글이 아니라 □ 수입 칸에 표시
                if hits := document[0].search_for("□ 수입"):
                    write(document[0], font, hits[0].x0 + 1, hits[0].y1 - 2, "✔", 9)
                continue
            number, *rect = BOXES[draft.kind][row.key]
            color: tuple = INK if row.value else WARN

            if not fill(document[number], font, tuple(rect), row.value or NEEDED, color, SIZES[draft.kind]):
                fill(document[number], font, tuple(rect), "별지 참조", WARN, SIZES[draft.kind])
                overflow.append((f"{row.label} (칸에 다 들어가지 않은 전체 내용)", [row.value]))
        sections: list[tuple[str, list[str]]] = [*overflow, *draft.appendix, ("직접 채워야 하는 칸", draft.blanks)]
        add_attachment(document, font, sections + ([("참고", draft.notes)] if draft.notes else []))
        document.subset_fonts()                                                 # 쓴 글자만 남겨 파일을 줄임
        return document.tobytes(garbage=3, deflate=True)


# 미리보기 그림 (쪽마다 PNG)
def preview_images(pdf: bytes, dpi: int = 90) -> list[bytes]:
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        return [page.get_pixmap(dpi=dpi).tobytes("png") for page in document]
