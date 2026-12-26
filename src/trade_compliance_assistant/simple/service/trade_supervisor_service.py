"""Supervisor: State 를 보고 다음에 일할 Agent 를 규칙으로 고릅니다 (LLM 호출 없음).

    계획 없음 → planner
    물품 없는 FTA·관세 절차 질문 → 고정 안내로 종료(답변 생성·근거 검증 없음)
    plan.search 이고 근거 없음 → retrieval_agent        plan.rule_navigation 이고 규정 단계 전 → rule_agent
    plan.tariff 이고 조회 전 → data_agent
    근거가 있으면 → answer_agent → code_check → 종료
검증에 실패해도 다시 검색하거나 다시 생성하지 않습니다. 한 요청에서 각 Agent 는 많아야 한 번 실행합니다.
"""

from ..model.agent_state_model import SearchPlan, SupervisorUpdate, TradeState                             # State 와 Supervisor 변경값 자료형
from .question_intent_service import UNCLEAR_ANSWER, is_unclear                                        # 되묻는 문장 (네 패키지 같음)
from .trade_answer_service import PROCEDURE_ANSWER, PROCEDURE_SOURCE                                       # 물품 없는 FTA·관세 절차 질문의 고정 안내문
from .trade_candidate_tree_service import intermediate_answer, is_asking, review_answer
from .trade_followup_service import follow_questions


# ==============================================================
# 다음 노드 이름과 배정 사유 및 추가 State를 한 dict로 반환
# ==============================================================
def send(agent: str, reason: str, **update) -> SupervisorUpdate:
    return {"next_agent": agent, "route_reason": reason, **update}                                         # **update로 키워드 인자에 모인 State 변경값을 펼쳐 반환


# ==============================================================
# 그래프의 종료 분기에 연결할 finish 표시와 결과 상태를 반환
# ==============================================================
def finish(reason: str, **update) -> SupervisorUpdate:
    return send("finish", reason, **update)                                                                # 종료 노드와 사유를 공통 State 갱신 함수에 위임


# ==============================================================
# 현재 State와 Planner 플래그를 순서대로 검사해 다음 Agent를 결정
# 분석 전에는 Planner를 실행하고 계획된 검색·조회부터 완료한다.
# 검색 전용이면 근거만 돌려주고 일반 질문은 근거가 있는 경우 답변 생성과 코드 검사를 잇는다.
# region 현재 State와 Planner 플래그를 순서대로 검사해 다음 Agent를 결정
# 검색·조회 결과의 None은 아직 미실행이라는 뜻이다. 빈 목록은 이미 실행한 결과라 같은 Agent에 재배정하지 않는다.
# status는 앞 단계에서 종료가 정해졌음을 나타낸다. 코드 검사 실패는 보류로 끝난다.
# endregion
# ==============================================================
def decide(state: TradeState) -> SupervisorUpdate:
    """다음 Agent 와 배정 사유. assemble 은 모은 근거를 하나로 묶으라는 표시."""

    if state.get("status"):                                                                                # 결과 상태가 정해졌으면 더 배정하지 않음
        return finish("앞 단계에서 종료가 정해짐")                                                                    # 이미 종료 상태가 있으므로 Agent 재실행 없이 END로 연결

    if not state.get("analysis"):                                                                          # 분석과 계획이 없으므로 Planner부터 실행
        return send("planner", "질문 분석과 계획이 필요함")                                                           # 아직 분석 필드가 없으면 Planner를 첫 업무 Agent로 배정

    if is_unclear(state["analysis"]):                                                                       # 추측하거나 검색을 생략한 채 답하지 않고 되물음
        return finish("어떤 물품인지, 무엇이 궁금한지 알 수 없어 되물음", status="ANSWERED", answer=UNCLEAR_ANSWER, badge="보류")

    if state["analysis"].get("procedure"):                                                                 # 물품이 없으면 근거 ID 를 붙일 수 없어 답변 생성·검증 없이 고정 안내로 답함
        return finish("물품 없는 FTA·관세 절차 질문", status="ANSWERED", answer=PROCEDURE_ANSWER,
                      badge="보류", notices=[PROCEDURE_SOURCE])                                              # 확정처럼 보이지 않게 '확인 필요' 배지

    if not state["analysis"]["in_scope"]:                                                                  # 무역규제 질문 범위 여부로 후속 검색·답변 실행 경로 분기

        if state["search_only"]:                                                                           # 범위 밖 질문도 검색 전용 호출이면 답변 보류 대신 종료 상태만 반환
            return finish("검색 전용 요청", status="SEARCH_ONLY")                                                # 답변 생성 없이 종료하도록 검색 전용 상태 지정
        return finish("품목분류·관세 질문이 아님", status="WITHHELD", withheld_reason="OUT_OF_SCOPE")                 # 일반 요청은 업무 범위 밖 사유로 보류 처리
    plan: SearchPlan = state["plan"]
    case = state.get("classification")
    # 후보 트리의 질문이 남으면 답변을 만들지 않고 질문을 보여 줌
    if is_asking(case) and not state["search_only"]:
        return finish("중간 상담: 후보 트리의 질문을 보여 줌", status="ANSWERED", answer=intermediate_answer(case), assemble=True)

    if plan["search"] and state.get("evidence") is None:                                                   # 검색 완료 후 evidence가 빈 목록이어도 여기서는 다시 실행하지 않음
        return send("retrieval_agent", "관세청 품목분류 고시·해석 규정 근거가 필요함")                                        # None은 아직 미실행이므로 사례·규정 검색 Agent를 배정

    if plan.get("rule_navigation") and state.get("rule_path") is None:                                     # 근거 검색 뒤, 후보 번호를 만들기 전에 규정 단계를 한 번 실행
        return send("rule_agent", "규정 단계(류 → 주 → 호)로 후보와 갈림 질문을 만듦")                                       # 사례가 없어도 관세율표 규정으로 후보를 좁힌다

    if plan["tariff"] and state.get("tariffs") is None:                                                    # 계획에 관세율이 있고 조회 결과가 아직 저장되지 않은 경우
        return send("data_agent", "HS 후보·관세율 조회가 필요함" if plan["hs_selection"] else "관세율 조회가 필요함")          # HS 선택 플래그에 따라 같은 데이터 Agent의 배정 사유를 구분

    if state["search_only"]:                                                                               # 계획된 검색이 끝났으면 답변 생성·검증을 생략
        return finish("검색 전용 요청", status="SEARCH_ONLY", assemble=True)                                     # 모은 검색 결과만 정리하는 종료 경로로 전환

    # 고른 번호의 검토는 정해진 형식으로 보여 줌 (자유 답변을 만들지 않음)
    if ((case or {}).get("tree") or {}).get("review"):

        if follow_questions(state.get("choices")) and state.get("answer") is None:
            return send("answer_agent", "번호를 고른 뒤 이어서 물은 것에 답함", assemble=True)
        return finish("고른 번호 검토 결과를 정해진 형식으로 보여 줌", status="ANSWERED", answer=state.get("answer") or review_answer(case), assemble=True)
    if not (state.get("evidence") or state.get("tariffs")):                                                # 사용할 검색 근거와 정형 조회 근거가 모두 비어 있음
        restricted = bool(state.get("restrictions") or (plan["search"] and state.get("restricted_data")))  # 정책 때문에 후보가 없는 경우를 단순 검색 실패와 구분
        return finish("답할 근거가 없음", status="WITHHELD", assemble=True,                                       # 근거가 비었어도 정책 제한·검색 실패 원인을 조립해 보류 결과로 반환
                      withheld_reason="POLICY_RESTRICTED" if restricted else "NO_EVIDENCE")                # 같은 보류 상태에 원인을 정책 차단 또는 근거 부재로 기록

    if state.get("answer") is None:                                                                        # 근거를 조립하고 답변 생성을 처음 요청
        return send("answer_agent", "모은 근거로 답변 생성", assemble=True)                                         # 검색 근거를 합친 뒤 답변 Agent로 전달
    return send("code_check", "인용·세율·번호를 코드로 검사")                                                          # 이미 받은 답변을 코드 검사 단계에 전달
