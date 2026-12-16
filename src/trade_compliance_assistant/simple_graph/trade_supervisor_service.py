"""Supervisor: State 를 보고 다음에 일할 Agent 를 규칙으로 고릅니다 (LLM 호출 없음).

    계획 없음 → planner
    plan.search 이고 근거 없음 → retrieval_agent        plan.graph 가 있고 탐색 전 → graph_agent
    plan.tariff 이고 조회 전 → data_agent
    근거가 있으면 → answer_agent → code_check → 종료
검증에 실패해도 다시 검색하거나 다시 생성하지 않습니다. 한 요청에서 각 Agent 는 많아야 한 번 실행합니다.
"""


def send(agent: str, reason: str, **update) -> dict:
    return {"next_agent": agent, "route_reason": reason, **update}


def finish(reason: str, **update) -> dict:
    return send("finish", reason, **update)


def decide(state: dict) -> dict:
    """다음 Agent 와 배정 사유. assemble 은 모은 근거를 하나로 묶으라는 표시."""

    if state.get("status"):
        return finish("앞 단계에서 종료가 정해짐")

    if not state.get("analysis"):
        return send("planner", "질문 분석과 계획이 필요함")

    if not state["analysis"]["in_scope"]:
        if state["search_only"]:
            return finish("검색 전용 요청", status="SEARCH_ONLY")
        return finish("품목분류·관세 질문이 아님", status="WITHHELD", withheld_reason="OUT_OF_SCOPE")
    plan = state["plan"]

    if plan["search"] and state.get("evidence") is None:
        return send("retrieval_agent", "결정 사례·해석 규정 근거가 필요함")

    if plan["graph"] and state.get("graph") is None:
        return send("graph_agent", f"관계 탐색이 필요함: {', '.join(plan['graph'])}")

    if plan["tariff"] and state.get("tariffs") is None:
        return send("data_agent", "HS 후보·관세율 조회가 필요함" if plan["hs_selection"] else "관세율 조회가 필요함")

    if state["search_only"]:
        return finish("검색 전용 요청", status="SEARCH_ONLY", assemble=True)

    if not (state.get("evidence") or state.get("graph_documents") or state.get("tariffs")):
        restricted = bool(state.get("restrictions") or (plan["search"] and state.get("restricted_data")))
        return finish("답할 근거가 없음", status="WITHHELD", assemble=True,
                      withheld_reason="POLICY_RESTRICTED" if restricted else "NO_EVIDENCE")

    if state.get("answer") is None:
        return send("answer_agent", "모은 근거로 답변 생성", assemble=True)
    return send("code_check", "인용·세율·번호를 코드로 검사")
