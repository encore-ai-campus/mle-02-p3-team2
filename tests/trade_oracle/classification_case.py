"""화면·평가 도구 시험에 쓰는 분류 상태(classification) 값. 상태를 만드는 규칙은 test_trade_classification_stage.py 가 확인합니다."""

STAGES = {2: ("CHAPTER", "NOTE"), 4: ("HEADING",), 6: ("SUBHEADING",), 10: ("NATIONAL",)}


# ==============================================================
# 물품 하나의 상태. codes 는 지금까지 선정한 (번호, 이름), candidates 는 지금 단계의 (번호, 이름)
# ==============================================================
def stage_item(name: str, stage: str, status: str = "ASKING", codes=(), candidates=(), **more) -> dict:
    selected = {step: {"code": code, "name": label, "reason": "", "grounds": [], "facts": []} for code, label in codes for step in STAGES[len(code)]}
    rows = [{"code": code, "name": label, "reason": ""} for code, label in candidates]
    return {"item_id": "I1", "name": name, "role": "SINGLE", "reference_only": False, "stage": stage, "status": status, "rules": [], "candidates": rows,
            "reference_candidates": [], "selected": selected, "excluded": [], "conditions": [], "hold_reason": "", "hold_text": "", "proposal": None,
            "grade": "", "verified": False} | more


# ==============================================================
# 검증까지 통과해 최종 제안이 된 물품
# ==============================================================
def done_item(name: str, code: str, label: str, **more) -> dict:
    codes = [(code[:2], "류"), (code[:4], "호"), (code[:6], "소호"), (code, label)]
    return stage_item(name, "DONE", "DONE", codes, proposal={"hsk10": code, "hs6": code[:6], "name": label}, verified=True, **more)


# ==============================================================
# 물품 사실 질문 하나. options 는 (물품 사실, 참고 번호)
# ==============================================================
def fact_question(number: int, text: str, *options: tuple[str, str], stage: str = "HEADING") -> dict:
    rows = [{"fact": fact, "code": code} for fact, code in options]
    return {"id": f"Q{number}", "question": text, "yes_fact": rows[0]["fact"], "no_fact": rows[1]["fact"], "yes_heading": rows[0]["code"],
            "no_heading": rows[1]["code"], "axis": "", "component": "", "stage": stage, "options": rows}


# ==============================================================
# 상담 한 건의 상태
# ==============================================================
def stage_case(*items: dict, questions=(), **more) -> dict:
    return {"turn": 1, "kind": "single", "facts": [], "unknowns": [], "evidence_codes": [],
            "items": [item | {"item_id": f"I{number}"} for number, item in enumerate(items, 1)], "questions": list(questions), "history": [], "carry": {}} | more
