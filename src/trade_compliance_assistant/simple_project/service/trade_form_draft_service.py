# 원본: simple_project_graph, sync_packages.py 로 복사
"""고른 번호의 상담 결과를 공식 서식의 칸에 옮깁니다.

분류·검색·Agent 와 무관한 값 변환만 합니다. 모델·DB 를 부르지 않고, 사용자가 말하지 않은 사실은 만들지 않습니다.
근거가 없는 칸은 "확인 필요"로 남깁니다. 칸별 대응 근거: docs/08_공식서식/상담결과_자동입력_대응.md
"""

from dataclasses import dataclass, field                                       # 서식에 넘기는 값 묶음

FILLED, DRAFT, NEEDED = "자동", "초안", "확인 필요"                            # 칸 상태
NOTICE = "초안 · 관세청이 확정한 것이 아니에요 · 제출 전에 확인해 주세요"       # 모든 출력에 넣는 문구
RULING, DECLARATION = "ruling", "declaration"                                  # 서식 구분
# 수입신고 전산 입력 제한(영문·숫자 자릿수). 수입통관 사무처리에 관한 고시 별지 1의2 작성요령
LIMITS = {"name_en": 50, "trade_name": 50, "brand": 30, "model": 100, "material": 70}
TITLES = {RULING: "품목분류 사전심사 신청서·물품설명서", DECLARATION: "수입신고서"}


# ==============================================================
# 상담 결과에서 화면이 뽑아 넘기는 값. 서식 모듈은 이 값만 봄
# ==============================================================
@dataclass(frozen=True)
class GoodsSource:

    # ==============================================================
    # 멤버 변수
    # ==============================================================
    item: str                                                                  # 상담에서 쓴 물품 이름
    code: str                                                                  # 고른 번호 (숫자 4·6·10자리)
    verdict: str                                                               # 검토 결과: 맞음·확인 필요·불일치
    details: dict[str, list[str]] = field(default_factory=dict)                # form·material·process·use·spec
    description: dict[str, list[str]] | None = None  # 화면에서 확정한 물품 설명 문장 (항목별). 있으면 details 대신 씀
    others: list[str] = field(default_factory=list)                            # 항목에 넣지 못한 사용자 말
    opinion: str = ""                                                          # 분류의견 칸에 넣을 짧은 글
    appendix: list[tuple[str, list[str]]] = field(default_factory=list)        # 별지로 붙일 상세 설명 (제목, 줄)
    english: str = ""                                                          # 관세율표 6자리 영문 품명
    questions: list[str] = field(default_factory=list)                         # 더 확인할 것
    requirement: str = ""                                                      # 세관장 확인(수입 요건) 안내


# ==============================================================
# 서식의 칸 하나
# ==============================================================
@dataclass(frozen=True)
class Entry:

    # ==============================================================
    # 멤버 변수
    # ==============================================================
    key: str                                                                   # PDF 위치를 찾는 이름
    label: str                                                                 # 서식의 칸 이름
    value: str                                                                 # 넣을 값 (없으면 빈 글)
    state: str                                                                 # 자동·초안·확인 필요


@dataclass(frozen=True)
class FormDraft:

    # ==============================================================
    # 멤버 변수
    # ==============================================================
    kind: str                                                                  # RULING·DECLARATION
    title: str                                                                 # 서식 이름
    entries: list[Entry]                                                       # 물품에 관한 칸
    blanks: list[str]                                                          # 사용자가 따로 채울 칸 (상담에서 받지 않음)
    notes: list[str]                                                           # 별지에 함께 적을 참고 내용
    appendix: list[tuple[str, list[str]]] = field(default_factory=list)        # 별지 상세 설명


# ==============================================================
# 값이 있으면 주어진 상태, 없으면 확인 필요
# ==============================================================
def entry(key: str, label: str, lines: list[str], state: str = DRAFT) -> Entry:
    value: str = "\n".join(line for line in lines if line)
    return Entry(key, label, value, state if value else NEEDED)


# ==============================================================
# 서식 번호 표기: 9999.99-9999 (4·6자리는 있는 만큼)
# ==============================================================
def form_code(code: str) -> str:
    if len(code) >= 10:
        return f"{code[:4]}.{code[4:6]}-{code[6:10]}"
    return f"{code[:4]}.{code[4:]}" if len(code) > 4 else code


# ==============================================================
# 신고·신청 번호 칸에는 10자리이고 검토 결과가 '맞음'인 번호만 넣음
# ==============================================================
def usable_code(source: GoodsSource) -> str:
    return form_code(source.code) if len(source.code) == 10 and source.verdict == "맞음" else ""


# ==============================================================
# 물품에 관한 칸에 넣을 글. 화면의 물품 설명이 있으면 그것만 씀 (지운 문장을 되살리지 않고, 모델로 다시 쓰지 않음)
# ==============================================================
def goods_facts(source: GoodsSource) -> dict[str, list[str]]:
    return source.details if source.description is None else source.description


# ==============================================================
# 사전심사 신청서(갑지)와 물품설명서(을지). 글자 수 제한은 확인되지 않아 칸은 요약, 상세는 별지
# ==============================================================
def ruling_draft(source: GoodsSource) -> FormDraft:
    found = goods_facts(source).get
    spec: list[str] = found("spec") or []
    material: list[str] = found("material") or []
    entries: list[Entry] = [
        entry("direction", "② 수출입구분", ["수입"]),
        entry("name", "㉓ 품명", [source.item]),
        entry("model", "㉔ 모델", []),
        entry("spec", "㉕ 규격", spec),
        entry("origin", "㉖ 원산지", []),
        entry("price", "㉗ 거래가격", []),
        entry("code", "㉙ 검토 품목번호", [usable_code(source)], FILLED),
        entry("customs", "㉚ 통관예정 세관", []),
        entry("d1", "1. 품명(모델, 규격 등 포함)", [f"품명: {source.item}", *(spec if source.description is not None else [f"규격: {line}" for line in spec]), "거래품명·상표·모델: 확인 필요"]),
        entry("d2", "2. 구조 및 형태", list(found("form") or [])),
        entry("d3", "3. 기능 및 용도", list(found("use") or [])),
        entry("d4", "4. 성분(함량) 및 제조공정", [*(material if source.description is not None else [f"성분·재질: {line}" for line in material]),
                                                *(found("process") or [] if source.description is not None else [f"제조공정: {line}" for line in found("process") or []])]),
        entry("d5", "5. 제출서류 목록", []),
        entry("d6", "6. 신청인의 분류의견", [source.opinion]),
    ]
    blanks: list[str] = ["① 신청인구분", "③~⑬ 신청인 정보(회사명·대표자·사업자등록번호·연락처 등)", "⑭~㉒ 수출입업체·해외거래처 정보",
                         "㉛~㊲ 신청사유·신속심사·신고이력·견본·비공개 여부", "신청일과 서명"]
    described: list[tuple[str, list[str]]] = [("물품 설명", [" ".join(line for lines in source.description.values() for line in lines)])] \
        if source.description else []  # 칸이 좁아 나뉜 설명을 별지 첫머리에 한 번에 보임
    notes: list[str] = [*(f"그 밖에 알려 준 내용: {line}" for line in source.others), *(f"확인할 것: {line}" for line in source.questions)]
    return FormDraft(RULING, TITLES[RULING], entries, blanks, notes, [*described, *source.appendix])


# ==============================================================
# 수입신고서 품명·규격 란. 신고에 필요한 물품 사실만 짧게 옮기고 상담 문구와 분류 근거는 넣지 않음
# ==============================================================
def declaration_draft(source: GoodsSource) -> FormDraft:
    found = goods_facts(source).get
    english: str = source.english.rstrip(" :;.")
    short: bool = bool(english) and len(english) <= LIMITS["name_en"] and len(english.split()) <= 4 and source.verdict == "맞음"
    spec: list[str] = list(dict.fromkeys([*(found("form") or []), *(found("spec") or []), *(found("use") or [])]))
    entries: list[Entry] = [
        entry("name_en", "㉚ 품명(영문)", [english.upper()] if short else []),
        entry("trade_name", "㉛ 거래품명", []),
        entry("brand", "㉜ 상표", []),
        entry("model", "㉝ 모델·규격", spec),
        entry("material", "㉞ 성분", list(found("material") or [])),
        entry("code", "㊳ 품목번호", [usable_code(source)], FILLED),
    ]
    blanks: list[str] = ["신고·화물 정보(B/L, 화물관리번호, 입항일, 반입일 등)", "당사자(신고인, 수입자, 납세의무자, 해외거래처 등)",
                         "수량·단가·금액·중량·원산지·과세가격", "세율·감면·세액(원산지와 협정에 따라 달라 자동으로 넣지 않음)"]
    missing: list[str] = [title for name, title in (("material", "재질·성분과 함량"), ("use", "용도"), ("spec", "크기·규격"),
                                                    ("form", "형태·상태")) if not found(name)]
    notes: list[str] = ["품명·규격은 영문과 숫자로 적어야 해요. 국문 내용은 옮겨 적기 전의 초안이에요.",
                        "전산 입력 제한(자): 품명 50(4단어 이내) · 거래품명 50 · 상표 30 · 모델·규격 100 · 성분 70",
                        *([f"관세율표 6자리 영문 품명(참고): {english}"] if english and not short else []),
                        f"검토 중인 번호: {form_code(source.code)} (검토 결과: {source.verdict})",
                        *([f"확인 필요: {', '.join(missing)}"] if missing else []),
                        *([f"수입 요건 안내: {source.requirement}"] if source.requirement else [])]
    return FormDraft(DECLARATION, TITLES[DECLARATION], entries, blanks, notes)


def build_draft(kind: str, source: GoodsSource) -> FormDraft:
    return ruling_draft(source) if kind == RULING else declaration_draft(source)


# ==============================================================
# 복사할 일반 텍스트
# ==============================================================
def draft_text(draft: FormDraft) -> str:
    lines: list[str] = [f"[{draft.title} 초안]", NOTICE, ""]

    for row in draft.entries:
        body: list[str] = row.value.split("\n") if row.value else [NEEDED]
        lines += [f"■ {row.label} ({row.state})", *(f"  {line}" for line in body)]
    for title, rows in draft.appendix:
        lines += ["", f"■ [별지] {title}", *(f"  {row}" for row in rows)]
    lines += ["", "■ 직접 채워야 하는 칸", *(f"  - {blank}" for blank in draft.blanks)]

    if draft.notes:
        lines += ["", "■ 참고", *(f"  - {note}" for note in draft.notes)]
    return "\n".join(lines)
