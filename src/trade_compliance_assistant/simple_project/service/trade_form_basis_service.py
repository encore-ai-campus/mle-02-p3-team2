# 원본: simple_project_graph, sync_packages.py 로 복사
"""고른 번호의 분류 근거를 단계별로 정리합니다.

분류를 다시 판단하지 않습니다. 상담이 이미 가진 값(후보 트리, 사용자가 고른 선택지, 고른 번호 검토)과
DB 에서 읽은 원문을 문장으로 옮기고, 대조한 기록이 없는 조건은 "확인 필요"로 둡니다.
"""

import re                                                                      # 주 원문의 번호 찾기
from dataclasses import dataclass, field                                       # 근거 묶음

from ..model.candidate_tree_model import CandidateTree                         # 후보 트리
from ..model.hs_chapter_model import CHAPTER_NAMES, section_of                 # 류 이름, 소속 부
from .hs_code_util import masked_code                                          # 번호 표기

CONFIRMED, UNKNOWN, CONFLICT = "확인됨", "확인 필요", "맞지 않음"
OTHER = re.compile(r"^(?:기타|그\s*밖의)")                                      # 앞 번호에 해당하지 않는 물품을 담는 품명
NOT_IN_DB = ["WCO HS 해설서: 저작권 때문에 싣지 않음. 관세청 CLIP 에서 열람", "품목분류 사전심사 개별 회시 사례와 분류위원회 결정 (변경고시 결정만 있음)"]


# ==============================================================
# 분류 단계 하나: 조건(품명)과 대조 결과
# ==============================================================
@dataclass
class Level:

    # ==============================================================
    # 멤버 변수
    # ==============================================================
    label: str                                                                 # 류·호·소호·중간 묶음·세번
    code: str                                                                  # 표기한 번호 (묶음은 빈 글)
    name: str                                                                  # 관세율표 품명 (이 단계의 조건)
    others: list[str] = field(default_factory=list)                            # 같은 자리의 다른 갈래
    confirmed: list[str] = field(default_factory=list)                         # 맞는다고 대조한 기록
    conflicts: list[str] = field(default_factory=list)                         # 어긋난다고 대조한 기록

    @property
    def status(self) -> str:
        return CONFLICT if self.conflicts else CONFIRMED if self.confirmed else UNKNOWN


@dataclass
class Basis:

    # ==============================================================
    # 멤버 변수
    # ==============================================================
    code: str                                                                  # 고른 번호 (숫자)
    item: str                                                                  # 물품 이름
    levels: list[Level] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)                         # 이 번호의 조건에 맞춘 추가 질문
    notes: list[dict] = field(default_factory=list)                            # 적용 주·통칙 {unit, text, mentions}
    cases: list[str] = field(default_factory=list)                             # 같은 6자리의 변경고시 결정
    sources: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)                           # 확보하지 못한 자료
    english: str = ""                                                          # 6자리 영문 품명


def note_units(chapter: str) -> list[str]:
    section = section_of(chapter)
    return ["해석에 관한 통칙 제1호", "해석에 관한 통칙 제6호", *([f"제{section}부 주"] if section else []), f"제{int(chapter)}류 주"]


def quoted(names: list[str], limit: int = 6) -> str:
    more: str = f" 등 {len(names)}가지" if len(names) > limit else ""
    return ", ".join(f"'{name}'" for name in names[:limit]) + more


# ==============================================================
# 고른 번호까지의 단계와 같은 자리의 다른 갈래
# ==============================================================
def build_levels(tree: CandidateTree, item_id: str, code: str) -> list[Level]:
    mine: list[dict] = [node for node in tree["nodes"] if node["component"] == item_id]
    named: dict[str, dict] = {node["code"]: node for node in mine}
    chapter: str = code[:2]
    levels: list[Level] = [Level("류", f"제{int(chapter)}류", CHAPTER_NAMES.get(chapter, ""))]

    for length, label in ((4, "호"), (6, "소호"), (10, "세번(HSK 10자리)")):
        node: dict | None = named.get(code[:length]) if len(code) >= length else None

        if node is None:
            continue
        near: list[dict] = [other for other in mine if len(other["code"]) == length and other["code"] != node["code"]
                            and (length == 4 or other["code"][:4 if length == 6 else 6] == code[:4 if length == 6 else 6])]

        for depth, group in enumerate(node.get("groups") or []):
            beside: list[str] = [other["groups"][depth] for other in near
                                 if len(other.get("groups") or []) > depth and other["groups"][depth] != group]
            levels.append(Level("중간 묶음", "", group, list(dict.fromkeys(beside))))
        levels.append(Level(label, masked_code(code[:length]), node["name"], list(dict.fromkeys(other["name"] for other in near))))
    return levels


# ==============================================================
# 사용자가 질문에서 고른 답을 단계에 붙임. 답하지 않았거나 모른다고 한 질문은 추가 확인으로 남김
# ==============================================================
def apply_answers(tree: CandidateTree, item_id: str, code: str, levels: list[Level]) -> list[str]:
    by_length: dict[int, Level] = {len(re.sub(r"\D", "", level.code)) if level.label == "호" else
                                   {"소호": 6, "세번(HSK 10자리)": 10}.get(level.label, 0): level for level in levels}
    pending: list[str] = []

    for question in tree.get("questions") or []:
        about: list[str] = [c for option in question["options"] for c in option["codes"]]

        if question["component"] != item_id or not any(code.startswith(c) or c.startswith(code) for c in about):
            continue
        picked = (tree.get("picks") or {}).get(question["id"])
        chosen: list[dict] = [question["options"][i] for i in picked if isinstance(i, int) and i < len(question["options"])] \
            if isinstance(picked, list) else []

        if not chosen:
            options: str = " / ".join(option["fact"] for option in question["options"])
            pending.append(f"{question['text']} (해당하는 것: {options})")
            continue
        matched: list[tuple[dict, str]] = [(option, c) for option in chosen for c in option["codes"] if code.startswith(c)]

        for option, c in matched:
            if len(c) in by_length:
                by_length[len(c)].confirmed.append(f"'{question['text']}'에 \"{option['fact']}\"라고 답했습니다.")

        if not matched:                                                         # 고른 답이 가리키는 번호가 고른 번호와 다름
            length: int = max((len(c) for c in about if code.startswith(c)), default=0)

            if length in by_length:
                facts: str = ", ".join(option["fact"] for option in chosen)
                by_length[length].conflicts.append(f"'{question['text']}'에 \"{facts}\"라고 답했는데, 이 답은 다른 번호를 가리킵니다.")
    return pending


# ==============================================================
# 고른 번호 검토가 원문으로 확인한 조건(quote)과 사실(fact)을 해당 단계에 붙임
# ==============================================================
def apply_review(row: dict, levels: list[Level]) -> None:
    if not row.get("quote") or not row.get("fact") or row["verdict"] == "확인 필요":
        return
    squash = lambda text: "".join(text.split())
    piece: str = squash(row["quote"].split(" … ")[-1])
    level: Level = next((level for level in reversed(levels) if piece in squash(level.name)), levels[0])  # 품명에 없으면 류의 주
    where: str = f"조건 \"{row['quote']}\"" + (" (류의 주)" if piece not in squash(level.name) else "")
    record: str = f"{where}과 알려 준 내용 \"{row['fact']}\"을 견주었습니다."
    (level.confirmed if row["verdict"] == "맞음" else level.conflicts).append(record)


# ==============================================================
# 근거 한 묶음. reference 는 load_reference 결과 (읽지 못했으면 None)
# ==============================================================
def build_basis(tree: CandidateTree, row: dict, item: str, reference: dict | None) -> Basis:
    code: str = row["code"]
    basis = Basis(code=code, item=item, levels=build_levels(tree, row["item_id"], code))
    pending: list[str] = apply_answers(tree, row["item_id"], code, basis.levels)
    apply_review(row, basis.levels)

    for level in basis.levels[1:]:                                              # 대조 기록이 없는 조건마다 그 품명에 맞춘 질문
        if level.status != UNKNOWN:
            continue
        where: str = level.label                                                # 화면에 번호를 되풀이하지 않음

        if OTHER.match(level.name) and level.others:
            basis.questions.append(f"{where} '{level.name}': 물품이 {quoted(level.others)}에 해당하지 않는 이유(재질·형태·용도)를 알려 주세요.")
        elif level.others:
            basis.questions.append(f"{where} '{level.name}': 물품이 여기에 해당하고 {quoted(level.others)}에는 해당하지 않음을 "
                                   "보여 주는 재질·형태·용도를 알려 주세요.")
        else:
            basis.questions.append(f"{where} '{level.name}': 물품이 이 품명에 해당함을 보여 주는 사실(명칭·재질·용도)을 알려 주세요.")
    basis.questions = list(dict.fromkeys(pending + basis.questions))
    chapter: str = code[:2]
    edition: str = (reference or {}).get("edition") or ""
    basis.sources = [f"관세율표(HSK) 품명{f' · {edition} 판' if edition else ''}: {masked_code(code)}"]

    if reference is None:
        basis.notes = [{"unit": f"제{int(chapter)}류 주", "text": text, "mentions": []}
                       for key, text in (tree.get("notes") or {}).items() if key == chapter]
        basis.missing = ["근거 자료를 DB 에서 읽지 못해 통칙·부 주·분류 결정을 넣지 못했습니다.", *NOT_IN_DB]
        return basis
    wanted = re.compile(rf"(?<!\d){code[:4]}(?!\d)|{code[:4]}\.{code[4:6]}")     # 이 호·소호를 직접 적은 줄

    for note in reference["notes"]:
        mentions: list[str] = [line.strip() for line in note["text"].split("\n") if wanted.search(line)]
        basis.notes.append(note | {"mentions": mentions})
        basis.sources.append(f"관세율표 {note['unit']}" + (f" ({note['url']})" if note.get("url") else ""))

    for case in reference["cases"]:
        decision: dict = case["decision"]
        number: str = f", 고시 {decision['ref_no']}" if decision.get("ref_no") else ""
        found = re.search(r"\n고시 (.+?) · 공표일", case.get("text") or "")
        number = number or (f", 고시 {found[1]}" if found and found[1] != "번호 미확인" else "")
        basis.cases.append(f"관세청 품목분류 변경고시 연번 {decision['entry_no']}{number}, 공표일 {decision.get('published_on') or '미확인'}: "
                           f"{' '.join(str(decision.get('item_name') or '').split())} → {', '.join(decision.get('decided_codes') or []) or '번호 원문 확인'}")
    basis.english = reference.get("english") or ""
    basis.missing = list(NOT_IN_DB)

    if not basis.cases:
        basis.missing.append(f"{masked_code(code[:6])} 를 결정한 변경고시 사례 (DB 에 없음)")
    return basis


# ==============================================================
# 화면의 복사 글과 별지에 함께 쓰는 상세 설명
# ==============================================================
def basis_sections(basis: Basis) -> list[tuple[str, list[str]]]:
    levels: list[str] = []

    for level in basis.levels:
        head: str = f"[{level.status}] {level.label} {level.code}".strip()
        levels.append(f"{head}: {level.name}")
        levels += [f"    · {line}" for line in [*level.conflicts, *level.confirmed]]

        if level.status == UNKNOWN:
            levels.append("    · 물품이 이 조건에 맞는지 견준 기록이 없습니다.")
        if level.others:
            levels.append(f"    · 같은 자리의 다른 갈래: {quoted(level.others)}")
    summary: list[str] = [f"{status}: " + (", ".join(f"{level.label} '{level.name}'" for level in basis.levels if level.status == status) or "없음")
                          for status in (CONFIRMED, UNKNOWN, CONFLICT)]
    notes: list[str] = []

    for note in basis.notes:
        said: str = "이 호를 직접 적은 규정이 있습니다." if note["mentions"] else "적용 범위의 규정입니다."
        notes.append(f"{note['unit']}: {said}")
        notes += [f"    \"{line}\"" for line in note["mentions"]]
    return [("분류 체계와 단계별 조건", levels), ("조건 대조 요약", summary),
            ("적용되는 통칙과 주", notes or ["확인한 주 원문이 없습니다."]),
            ("참고 분류 결정 (같은 6자리)", basis.cases or ["찾은 결정이 없습니다."]),
            ("출처", basis.sources), ("확보하지 못한 자료", basis.missing)]


def note_sections(basis: Basis) -> list[tuple[str, list[str]]]:
    return [(f"{note['unit']} 원문", note["text"].split("\n")) for note in basis.notes]


# ==============================================================
# 사전심사 을지 '6. 신청인의 분류의견' 칸에 들어갈 짧은 글. 상세는 별지
# ==============================================================
def opinion(basis: Basis) -> str:
    last: Level = basis.levels[-1]
    done: list[Level] = [level for level in basis.levels if level.status == CONFIRMED]
    wrong: list[Level] = [level for level in basis.levels if level.status == CONFLICT]
    lines: list[str] = [f"검토 후보 {masked_code(basis.code)} ({last.name}). 관세청이 확정한 번호가 아닙니다."]

    if done:
        lines.append("확인된 조건: " + ", ".join(f"'{level.name}'" for level in done))
    if wrong:
        lines.append("맞지 않는 점이 있는 조건: " + ", ".join(f"'{level.name}'" for level in wrong))
    if any(level.status == UNKNOWN for level in basis.levels[1:]):
        lines.append("그 밖의 조건은 확인이 필요합니다.")
    return "\n".join([*lines, "단계별 근거는 별지를 참조해 주십시오."])
