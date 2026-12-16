"""Supervisor: State 를 보고 다음에 일할 Agent 를 규칙으로 고릅니다 (LLM 호출 없음).

    계획 없음 → planner
    plan.search 이고 근거 없음 → retrieval_agent        plan.graph 가 있고 탐색 전 → graph_agent
    plan.data 이고 조회 전 → data_agent
    근거가 모이면 → answer_agent → verification_agent → 판정에 따라
        supported 종료 / unsupported·conflicting 답변 재생성 / insufficient 재검색 / 그 밖 보류
복구(재생성 또는 재검색)는 요청당 1회, Supervisor 배정은 12회까지입니다.
"""

MAX_SUPERVISOR_STEPS = 12
MAX_RECOVERY = 1

WITHHELD_REASONS = {"unsupported": "unsupported_claims", "insufficient": "insufficient_evidence",
                    "conflicting": "conflicting_evidence", "unavailable": "verification_unavailable",
                    "invalid_data": "invalid_data"}
# 다시 검색하거나 답할 때 비우는 State 항목
ANSWER_KEYS = ("answer", "verification")
RESEARCH_KEYS = ("evidence", "graph", "graph_documents", "target_candidates", "target_evidence", "tariffs", "hs_candidates", "code_names", "chunk_hits", "documents", "gaps", "grounds",
                 *ANSWER_KEYS)


def finish(reason: str, status: str | None = None, **update) -> dict:
    return {"next_agent": "finish", "route_reason": reason, **({"status": status} if status else {}), **update}


def send(agent: str, reason: str, **update) -> dict:
    return {"next_agent": agent, "route_reason": reason, **update}


# ==============================================================
# 근거를 모으는 단계: 아직 하지 않은 일이 있으면 그 Agent, 모두 끝났으면 None
# ==============================================================
def pending_work(state: dict) -> dict | None:
    plan = state["plan"]
    if state.get("replan"):
        return send("planner", "근거가 부족해 검색 계획을 다시 세움")
    if plan["search"] and state.get("evidence") is None:
        return send("retrieval_agent", "결정 사례·해석 규정 근거가 필요함")
    if plan["graph"] and state.get("graph") is None:
        return send("graph_agent", f"관계 탐색이 필요함: {', '.join(plan['graph'])}")
    if plan["data"] and state.get("tariffs") is None:
        return send("data_agent", "HS 후보·관세율 조회가 필요함")
    return None


# ==============================================================
# 검증 판정 뒤의 처리
# ==============================================================
def after_verification(state: dict) -> dict:
    report = state["verification"]
    verdict = report["verdict"]
    if verdict == "policy_violation":                                    # 다시 만들어 우회하지 않는다
        return finish("데이터 사용 정책 위반", "BLOCKED", blocked_reason="policy_violation")
    if verdict == "supported":
        return finish("검증 통과", "ANSWERED")
    recovery = state.get("recovery_count", 0)
    if verdict in ("unavailable", "invalid_data") or recovery >= MAX_RECOVERY:     # 조회 결과 오류는 다시 만들지 않는다
        return finish("검증을 통과하지 못해 보류", "WITHHELD", withheld_reason=WITHHELD_REASONS[verdict])
    if verdict == "insufficient" and (state.get("graph") or {}).get("status") == "RESTRICTED":
        return finish("그래프 사용이 정책상 제한됨: 다시 찾지 않음", "WITHHELD", withheld_reason="policy_restricted")
    mode = "research" if verdict == "insufficient" else "regenerate"
    update = {"recovery": mode, "recovery_count": recovery + 1, "previous_problems": report["problems"],
              **dict.fromkeys(RESEARCH_KEYS if mode == "research" else ANSWER_KEYS)}
    if mode == "research":
        return send("planner", "근거 부족: 검색어를 바꿔 다시 검색", replan=True, **update)
    return send("answer_agent", "답변이 근거와 달라 다시 생성", **update)


def decide(state: dict) -> dict:
    """다음 Agent 와 배정 사유. 종료할 때는 next_agent 가 finish."""
    if state.get("status"):
        return finish("앞 단계에서 종료가 정해짐")
    if state.get("supervisor_steps", 0) >= MAX_SUPERVISOR_STEPS:
        return finish(f"Supervisor 배정 {MAX_SUPERVISOR_STEPS}회 초과", "WITHHELD", withheld_reason="step_limit")
    if not state.get("analysis"):
        return send("planner", "질문 분석과 계획이 필요함")
    if not state["analysis"]["in_scope"]:
        return finish("품목분류·관세 질문이 아님", "WITHHELD", withheld_reason="out_of_scope")
    if work := pending_work(state):
        return work
    documents = [*(state.get("evidence") or []), *(state.get("graph_documents") or []), *(state.get("tariffs") or [])]
    if state["search_only"]:
        return finish("검색 전용 요청", assemble=True)
    missing = [target for target, ids in (state.get("target_evidence") or {}).items() if not ids]
    if missing and state.get("answer") is None and state.get("recovery_count", 0) < MAX_RECOVERY:
        # 근거가 없거나 무관하면 답을 다시 쓰게 하지 않고 다시 찾는다. 다시 찾아도 없으면 없다고 답한다
        return send("planner", "비교 대상의 근거가 부족해 다시 검색", replan=True, recovery="research",
                    recovery_count=state.get("recovery_count", 0) + 1,
                    previous_problems=[f"근거를 찾지 못한 비교 대상: {', '.join(missing)}"],
                    **dict.fromkeys(RESEARCH_KEYS))
    if not documents:
        restricted = bool(state.get("restrictions")) or (state.get("graph") or {}).get("status") == "RESTRICTED"
        if not restricted and state.get("recovery_count", 0) < MAX_RECOVERY:
            return send("planner", "근거를 찾지 못해 다시 검색", replan=True, recovery="research",
                        recovery_count=state.get("recovery_count", 0) + 1,
                        previous_problems=state.get("gaps") or ["검색된 근거가 없습니다."],
                        **dict.fromkeys(RESEARCH_KEYS))
        return finish("답할 근거가 없음", "WITHHELD", assemble=True,
                      withheld_reason="policy_restricted" if restricted else "insufficient_evidence")
    if state.get("answer") is None:
        return send("answer_agent", "모은 근거로 답변 생성", assemble=True)
    if state.get("verification") is None:
        return send("verification_agent", "답변 검증 필요")
    return after_verification(state)
