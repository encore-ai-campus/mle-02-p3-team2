# 원본: simple_project_graph, sync_packages.py 로 복사
"""분류 계층 잠금: 앞 차례에 선정한 류·호·소호·세번을 유지하고, 정해진 경우에만 이유를 남기고 풉니다.

순수 함수만 둡니다(모델·DB 호출 없음). 규정 단계(RuleNavigator)와 단계 Service 가 같은 결과를 씁니다.
푸는 경우: 선정 근거였던 사실이 없어짐(정정·답 변경), 사용자가 그 류를 아니라고 고름, 모델의 recheck(호출자가 잠금을 버림).
새 사실을 덧붙인 것만으로는 풀지 않습니다. 이 파일은 네 패키지에서 내용이 같습니다.
"""

import re
from difflib import SequenceMatcher

from ..model.classification_state_model import STAGE_LABELS, ClassificationCase, ItemState, StageChange
from ..model.rule_model import ChoiceAnswers

LOCK_ORDER = ("CHAPTER", "HEADING", "SUBHEADING", "NATIONAL")     # 잠그는 단계 순서 (NOTE 는 류·호와 함께 다님)
SAME_QUESTION = 0.8                                               # 이미 답한 질문과 같다고 보는 문장 유사도


def plain(text: str) -> str:
    """띄어쓰기·문장부호를 뺀 글 (사실 문구 대조용)."""
    return re.sub(r"[^\w]", "", text or "")


# ==============================================================
# 이번 답에서 없어진 앞 사실이 선정 근거였던 가장 앞 단계. 없으면 None
#   호 이상의 근거가 사라지면 류부터 다시 본다(다른 류가 맞을 수 있음)
# ==============================================================
def broken_stage(item: ItemState, removed: set[str]) -> str | None:
    for stage in LOCK_ORDER:
        quotes: list[str] = [plain(quote) for quote in (item["selected"].get(stage) or {}).get("facts") or []]

        if any(quote and (quote in plain(fact) or plain(fact) in quote) for quote in quotes for fact in removed):
            return "CHAPTER" if stage == "HEADING" else stage
    return None


# ==============================================================
# 앞 차례 상태에서 이번에도 유지할 선정 번호를 정함
#   입력: 다음 요청의 답 묶음(case 포함) / 반환: ({item_id: {단계: 선정}}, 이번에 푼 기록)
# ==============================================================
def locks_of(choices: ChoiceAnswers | None) -> tuple[dict[str, dict], list[StageChange]]:
    case: ClassificationCase | dict = (choices or {}).get("case") or {}

    if not case or ((case.get("carry") or {}).get("path") or {}).get("fallback"):   # 모델 실패로 이름만 찾은 판단은 잠그지 않음
        return {}, []
    now: set[str] = {" ".join(fact.split()) for fact in (choices or {}).get("facts") or []}
    removed: set[str] = set(case.get("facts") or []) - now
    rejected: set[str] = set((choices or {}).get("rejected_chapters") or [])
    turn: int = case.get("turn", 0) + 1
    locks: dict[str, dict] = {}
    changes: list[StageChange] = []

    for item in case.get("items") or []:
        kept: dict = {stage: row for stage, row in item["selected"].items()}
        chapter: str = (kept.get("CHAPTER") or {}).get("code", "")
        start: str | None = "CHAPTER" if chapter and chapter in rejected else broken_stage(item, removed)

        if start:
            reason: str = ("사용자가 이 류가 아니라고 답했어요." if chapter in rejected else "선정 근거였던 답이 바뀌었어요.")
            drop: tuple = LOCK_ORDER[LOCK_ORDER.index(start):]

            for stage in drop:
                if stage in kept:
                    changes.append({"turn": turn, "item": item["name"], "stage": stage, "action": "reopened",
                                    "code": kept.pop(stage)["code"], "reason": reason})

            if start == "CHAPTER":
                kept.pop("NOTE", None)

        if kept:
            locks[item["item_id"]] = kept
    return locks, changes


# ==============================================================
# 모든 분류 대상(참고용 구성품 제외)이 통과한 단계의 번호. 하나라도 빠지면 빈 집합(범위를 좁히지 않음)
# ==============================================================
def shared_codes(choices: ChoiceAnswers | None, stage: str) -> set[str]:
    items: list[ItemState] = [item for item in (((choices or {}).get("case") or {}).get("items") or []) if not item["reference_only"]]
    locks: dict[str, dict] = locks_of(choices)[0]
    codes: list[str] = [(locks.get(item["item_id"]) or {}).get(stage, {}).get("code", "") for item in items]
    return set(codes) if codes and all(codes) else set()


# ==============================================================
# 잠금을 반영한 "다시 볼 단계". 앞 판단(stage)보다 위로는 올라가지 않는다
#   typed: 번호가 붙지 않은 새 사실이 있는지. 있으면 잠긴 호 아래의 소호부터 다시 확인해 recheck 기회를 남긴다
# ==============================================================
def locked_resume(choices: ChoiceAnswers | None, stage: str, typed: bool, order: tuple[str, ...]) -> str:
    if locks_of(choices)[1]:
        return "CHAPTER"
    floor: str = "CHAPTER"

    for level, next_stage in (("CHAPTER", "HEADING"), ("HEADING", "SUBHEADING"), ("SUBHEADING", "NATIONAL"), ("NATIONAL", "DONE")):
        if shared_codes(choices, level):
            floor = next_stage

    if typed and order.index(floor) > order.index("SUBHEADING"):
        floor = "SUBHEADING"
    return max(stage, floor, key=order.index)


# ==============================================================
# 이미 답한 질문과 거의 같은 질문인지
# ==============================================================
def asked_before(question: str, history: list) -> bool:
    new: str = plain(question)
    return bool(new) and any(SequenceMatcher(None, new, plain(row.get("question", ""))).ratio() >= SAME_QUESTION
                             for row in history if row.get("question") != "직접 입력")


# ==============================================================
# 선정·해제 이력 한 줄
# ==============================================================
def selected_change(turn: int, item: str, stage: str, code: str, reason: str) -> StageChange:
    return {"turn": turn, "item": item, "stage": stage, "action": "selected", "code": code, "reason": reason or STAGE_LABELS[stage]}
