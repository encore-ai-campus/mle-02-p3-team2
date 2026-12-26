"""Supervisor: State 를 보고 다음에 일할 Agent 를 규칙으로 고릅니다 (LLM 호출 없음).

    계획 없음 → planner
    물품 없는 FTA·관세 절차 질문 → 고정 안내로 종료(답변 생성·근거 검증 없음)
    plan.search 이고 근거 없음 → retrieval_agent        plan.graph 가 있고 탐색 전 → graph_agent
    plan.rule_navigation 이고 후보 전 → rule_agent
    plan.data 이고 조회 전 → data_agent
    근거가 모이면 → answer_agent → verification_agent → 판정에 따라
        supported 종료 / unsupported·conflicting 답변 재생성 / insufficient 재검색 / 그 밖 보류
복구(재생성 또는 재검색)는 요청당 1회, Supervisor 배정은 12회까지입니다.
"""

from ..model.agent_state_model import SearchPlan, SupervisorUpdate, TradeState, VerificationReport                                                                                         # State 와 Supervisor 변경값 자료형
from .trade_candidate_tree_service import intermediate_answer, is_asking, review_answer                                                                                                                     # 중간 상담 판정과 고정 안내문
from .trade_followup_service import follow_questions
from .question_intent_service import UNCLEAR_ANSWER, is_unclear                                        # 되묻는 문장 (네 패키지 같음)
from .trade_answer_service import PROCEDURE_ANSWER                                                                                                                                         # 물품 없는 FTA·관세 절차 질문의 고정 안내문

# ==============================================================
# Supervisor가 무한 순환하지 않게 하는 요청별 실행 상한
# ==============================================================
MAX_SUPERVISOR_STEPS = 12                                                                                                                                                                  # Supervisor 반복 횟수 상한. 도달 시 답변 보류
MAX_RECOVERY = 1                                                                                                                                                                           # 근거 재검색 또는 답변 재생성의 최대 횟수

# 검증 판정 값을 사용자에게 노출할 표준 보류 사유 코드로 변환
WITHHELD_REASONS = {"unsupported": "unsupported_claims", "insufficient": "insufficient_evidence",
                    "conflicting": "conflicting_evidence", "unavailable": "verification_unavailable",
                    "invalid_data": "invalid_data"}                                                                                                                                        # 검증 결과별로 화면·추적에 남길 사유 이름

# 다시 검색하거나 답을 다시 쓸 때 제거할 State 키 목록
ANSWER_KEYS = ("answer", "verification")                                                                                                                                                   # 새 답변을 만들면 이전 답과 판정은 폐기
RESEARCH_KEYS = (                                                                                                                                                                          # 다시 검색하면 파생 자료와 답변·검증을 함께 초기화
    "evidence",
    "graph",
    "graph_documents",
    "target_candidates",
    "target_evidence",
    "tariffs",
    "hs_candidates",
    "code_names",
    "chunk_hits",
    "documents",
    "gaps",
    "grounds",
    *ANSWER_KEYS,
)


# ==============================================================
# 종료 신호와 상태 갱신값을 Supervisor에 돌려줄 dict로 조립
#   입력: 배정 사유, 선택적 종료 상태, 추가 State 항목
#   반환: next_agent=finish 와 호출자가 지정한 갱신 값
# ==============================================================
def finish(reason: str, status: str | None = None, **update) -> SupervisorUpdate:
    return {"next_agent": "finish", "route_reason": reason, **({"status": status} if status else {}), **update}                                                                            # **는 전달받은 키·값을 결과 dict에 펼침


# ==============================================================
# 다음 Agent와 배정 사유, 해당 Agent가 처리할 State 값을 구성
#   입력: Agent 이름, 배정 이유, 선택적 State 갱신값
#   반환: LangGraph 조건부 Edge가 읽을 라우팅 dict
# ==============================================================
def send(agent: str, reason: str, **update) -> SupervisorUpdate:
    return {"next_agent": agent, "route_reason": reason, **update}                                                                                                                         # 기존 State에 병합할 키만 반환하고 전체 State는 복사하지 않음


# ==============================================================
# plan과 현재 State를 비교해 다음 검색 Agent를 고름
#   입력: 질문 계획과 지금까지 모은 검색 결과
#   반환: 추가 작업이 있으면 배정 dict, 모두 끝났으면 None
# region pending_work의 State 확인 순서
# replan 요청이 있으면 검색 계획을 먼저 다시 세운다.
# 그다음 근거 검색, 그래프 탐색, HS·관세 자료 조회 순서로 아직 수행하지 않은 작업을 찾는다.
# 결과가 아직 없다는 뜻으로 None을 저장하므로 빈 목록([])과 미실행 상태를 구분한다.
# endregion
# ==============================================================
def pending_work(state: TradeState) -> SupervisorUpdate | None:
    plan: SearchPlan = state["plan"]                                                                                                                                                       # Planner가 만든 이번 질문의 검색 단계 선택

    if state.get("replan"):                                                                                                                                                                # 복구 플래그가 있으면 다른 미완료 업무보다 계획을 먼저 수정
        return send("planner", "근거가 부족해 검색 계획을 다시 세움")                                                                                                                                     # 재검색 전에 Planner가 질의 계획을 갱신

    if plan["search"] and state.get("evidence") is None:                                                                                                                                   # 검색 완료 후 evidence가 빈 목록이어도 여기서는 다시 실행하지 않음
        return send("retrieval_agent", "관세청 품목분류 고시·해석 규정 근거가 필요함")                                                                                                                        # None은 아직 검색하지 않았다는 표시

    if plan["graph"] and state.get("graph") is None:                                                                                                                                       # 그래프 탐색이 계획됐고 아직 상태가 없을 때만 Graph Agent 배정
        return send("graph_agent", f"관계 탐색이 필요함: {', '.join(plan['graph'])}")                                                                                                              # 계획에 든 고정 그래프 탐색을 요청

    if plan.get("rule_navigation") and (state.get("rule_path") is None or state.get("hs_candidates") is None):
        return send("rule_agent", "규정 단계(류 → 주 → 호)로 후보와 갈림 질문을 만듦")                                                                                                                       # 재검색 뒤에는 앞 경로를 다시 쓰고 후보·근거만 새로 만든다

    if plan["data"] and state.get("tariffs") is None:                                                                                                                                      # 아직 조회 결과가 없는 경우에만 Data Agent를 배정
        return send("data_agent", "HS 후보·관세율 조회가 필요함")                                                                                                                                     # HS 후보와 관세율의 정확 조회를 요청
    return None                                                                                                                                                                            # 계획된 작업이 모두 수행됨


# ==============================================================
# 답변 검증 판정에 따라 종료·재검색·재생성 경로를 선택
#   입력: Verification Agent 판정과 현재 복구 횟수
#   반환: 종료 상태 또는 다음 Agent로 전달할 State 갱신 dict
# region 검증 결과별 복구 규칙
# 정책 위반은 다른 답을 만들며 우회하지 않고 즉시 차단한다.
# 데이터 오류·검증 불가·복구 상한 도달은 보류하고, 근거 부족은 재검색한다.
# 그 밖의 답변 오류는 검색 결과를 유지한 채 Answer Agent에 한 번 재생성시킨다.
# endregion
# 재검색과 재생성은 같은 recovery_count를 사용한다.
# 재검색의 RESEARCH_KEYS는 graph와 graph_documents까지 None으로 되돌린다.
# 재생성은 ANSWER_KEYS만 비워 기존 그래프·Oracle 근거와 사용 정책을 유지한다.
# ==============================================================
def after_verification(state: TradeState) -> SupervisorUpdate:
    report: VerificationReport = state["verification"]                                                                                                                                     # 검증 Agent가 남긴 판정·문제 목록
    verdict: str = report["verdict"]                                                                                                                                                       # supported, insufficient 등 분기 기준

    if verdict == "policy_violation":                                                                                                                                                      # 다시 만들어 우회하지 않는다
        return finish("데이터 사용 정책 위반", "BLOCKED", blocked_reason="policy_violation")                                                                                                        # 정책 위반은 BLOCKED로 끝냄

    if verdict == "supported":                                                                                                                                                             # 동일 근거와 코드 검사를 통과하면 출력 안전 검사 경로로 이동
        return finish("검증 통과", "ANSWERED")                                                                                                                                                 # 근거가 답을 지지하면 정상 종료
    if state.get("answer_mode") == "template" and verdict == "unsupported":                                                                                                                # 정형 답변이 검사에 실패하면 모델 답변으로 한 번만 전환
        return send("answer_agent", "정형 답변 검증 실패: 모델 답변으로 전환", recovery="template_fallback", answer_mode="llm",
                    previous_problems=report["problems"], **dict.fromkeys(ANSWER_KEYS))                                                                                                    # 복구 횟수는 쓰지 않고, 정책 위반·데이터 오류는 이 분기에 오지 않는다
    recovery: int = state.get("recovery_count", 0)                                                                                                                                         # State에 횟수가 없으면 첫 복구로 취급

    if verdict in ("unavailable", "invalid_data") or recovery >= MAX_RECOVERY:                                                                                                             # 조회 결과 오류는 다시 만들지 않는다
        return finish("검증을 통과하지 못해 보류", "WITHHELD", withheld_reason=WITHHELD_REASONS[verdict])                                                                                             # 재시도 불가 사유 또는 상한 초과

    if verdict == "insufficient" and (state.get("graph") or {}).get("status") == "RESTRICTED":                                                                                             # 그래프 정책 제한 상태이면 근거 부족 판정이어도 재검색하지 않고 보류
        return finish("그래프 사용이 정책상 제한됨: 다시 찾지 않음", "WITHHELD", withheld_reason="policy_restricted")                                                                                        # 정책 제한 자료로 재검색하지 않음
    mode: str = "research" if verdict == "insufficient" else "regenerate"                                                                                                                  # 근거 부족이면 재검색, 그 외는 답변만 재작성
    update: TradeState = {"recovery": mode, "recovery_count": recovery + 1, "previous_problems": report["problems"],                                                                       # 단 한 번 허용되는 복구의 종류·횟수·원래 문제를 기록
                          **dict.fromkeys(RESEARCH_KEYS if mode == "research" else ANSWER_KEYS)}                                                                                           # dict.fromkeys로 폐기할 State 키를 None으로 초기화

    if mode == "research":                                                                                                                                                                 # 재검색만 Planner로 돌아가며 Graph 결과도 RESEARCH_KEYS에 따라 다시 계산
        return send("planner", "근거 부족: 검색어를 바꿔 다시 검색", replan=True, **update)                                                                                                              # 새 계획부터 다시 시작하도록 라우팅
    return send("answer_agent", "답변이 근거와 달라 다시 생성", **update)                                                                                                                              # 기존 검색 자료를 둔 채 답변을 다시 작성


# ==============================================================
# 현재 State를 읽고 Supervisor의 다음 Agent 또는 종료 상태를 결정
#   입력: 분석·계획·근거·답변·검증 결과가 누적된 State
#   반환: next_agent, 배정 사유, 다음 노드에 병합할 State 변경값
# region 전체 배정·복구 흐름
# 이미 종료 상태가 있거나 단계 상한에 닿으면 더 배정하지 않는다.
# 질문 범위 확인 → 미완료 검색 작업 → 검색 전용 종료 → 근거 확인 → 답변 → 검증 순으로 판정한다.
# Graph 검색은 Plan에 포함된 경우에만 pending_work가 Graph Agent로 연결한다.
# endregion
# ==============================================================
def decide(state: TradeState) -> SupervisorUpdate:
    """다음 Agent 와 배정 사유. 종료할 때는 next_agent 가 finish."""

    if state.get("status"):                                                                                                                                                                # 결과 상태가 정해졌으면 더 배정하지 않음
        return finish("앞 단계에서 종료가 정해짐")                                                                                                                                                    # 앞선 노드가 종료 상태를 정했으면 추가 배정 생략

    if state.get("supervisor_steps", 0) >= MAX_SUPERVISOR_STEPS:                                                                                                                           # Agent 왕복이 상한에 도달하면 추가 실행을 막고 보류 종료
        return finish(f"Supervisor 배정 {MAX_SUPERVISOR_STEPS}회 초과", "WITHHELD", withheld_reason="step_limit")                                                                               # 순환 방지 상한

    if not state.get("analysis"):                                                                                                                                                          # 분석과 계획이 없으므로 Planner부터 실행
        return send("planner", "질문 분석과 계획이 필요함")                                                                                                                                           # 질문을 분류하고 업무 계획을 만드는 첫 Agent

    if is_unclear(state["analysis"]):                                                                       # 추측하거나 검색을 생략한 채 답하지 않고 되물음
        return finish("어떤 물품인지, 무엇이 궁금한지 알 수 없어 되물음", "ANSWERED", answer=UNCLEAR_ANSWER, badge="보류")

    if state["analysis"].get("procedure"):                                                                                                                                                 # 물품이 없으면 근거 ID 를 붙일 수 없어 답변 생성·검증 없이 고정 안내로 답함
        return finish("물품 없는 FTA·관세 절차 질문", "ANSWERED", answer=PROCEDURE_ANSWER,
                      badge="보류")                                                                                                                                                          # 확정처럼 보이지 않게 '확인 필요' 배지

    if not state["analysis"]["in_scope"]:                                                                                                                                                  # 업무 범위 밖 질문은 검색·LLM 실행 없이 보류 상태로 마감
        return finish("품목분류·관세 질문이 아님", "WITHHELD", withheld_reason="out_of_scope")                                                                                                        # 범위 밖 질문은 검색·답변 전에 종료

    case = state.get("classification")

    if is_asking(case) and not state["search_only"]:                                                                                                                                      # 물을 것이 남은 중간 상담은 답변 생성·답변 검증 없이 질문 트리를 보여 줌
        return finish("중간 상담: 후보 트리의 질문을 보여 줌", "ANSWERED", answer=intermediate_answer(case), assemble=True)

    if work := pending_work(state):                                                                                                                                                        # :=가 배정 dict를 저장하고 값이 있을 때 즉시 반환
        return work                                                                                                                                                                        # 대입 표현식으로 선택 결과를 저장하고 동시에 참 여부를 확인
    documents = [*(state.get("evidence") or []), *(state.get("graph_documents") or []), *(state.get("tariffs") or [])]                                                                     # * 언패킹으로 Oracle 검색·그래프 재조회·세율 근거를 하나의 목록으로 결합

    if state["search_only"]:                                                                                                                                                               # 근거가 없더라도 답변용 복구에 들어가기 전에 검색 결과를 반환
        return finish("검색 전용 요청", assemble=True)                                                                                                                                           # 답변 생성 없이 모은 근거를 결과에 조립

    if ((case or {}).get("tree") or {}).get("review"):                                  # 고른 번호의 검토 차례: 설명문 작성·검증 없이 검토 결과를 보여 줌

        if follow_questions(state.get("choices")) and state.get("answer") is None:
            return send("answer_agent", "번호를 고른 뒤 이어서 물은 것에 답함", assemble=True)
        return finish("고른 번호 검토 결과를 정해진 형식으로 보여 줌", "ANSWERED", answer=state.get("answer") or review_answer(case), assemble=True)
    missing = [target for target, ids in (state.get("target_evidence") or {}).items() if not ids]                                                                                          # dict 컴프리헨션 입력에서 근거가 없는 비교 대상만 추림

    if missing and state.get("answer") is None and state.get("recovery_count", 0) < MAX_RECOVERY:                                                                                          # 아직 답변 전이며 비교 근거가 빠졌고 복구 한도가 남았는지 판정
        # 근거가 없거나 무관하면 답을 다시 쓰게 하지 않고 다시 찾는다. 다시 찾아도 없으면 없다고 답한다
        return send("planner", "비교 대상의 근거가 부족해 다시 검색", replan=True, recovery="research",
                    recovery_count=state.get("recovery_count", 0) + 1,
                    previous_problems=[f"근거를 찾지 못한 비교 대상: {', '.join(missing)}"],
                    **dict.fromkeys(RESEARCH_KEYS))                                                                                                                                        # 이전 검색·답변 결과를 비운 State 변경값 포함

    if not documents:                                                                                                                                                                      # Oracle·그래프·관세 결과 전체가 비어 있으면 근거 없는 답변을 만들지 않음
        restricted = bool(state.get("restrictions")) or (state.get("graph") or {}).get("status") == "RESTRICTED"                                                                           # SQL·그래프 중 정책 제한 여부

        if not restricted and state.get("recovery_count", 0) < MAX_RECOVERY:                                                                                                               # 정책 차단이 아니고 1회 복구가 남은 경우에만 재검색
            return send("planner", "근거를 찾지 못해 다시 검색", replan=True, recovery="research",
                        recovery_count=state.get("recovery_count", 0) + 1,
                        previous_problems=state.get("gaps") or ["검색된 근거가 없습니다."],
                        **dict.fromkeys(RESEARCH_KEYS))                                                                                                                                    # 정책 제한이 아닌 근거 누락만 한 번 재검색
        return finish("답할 근거가 없음", "WITHHELD", assemble=True,
                      withheld_reason="policy_restricted" if restricted else "insufficient_evidence")                                                                                      # 제한과 단순 근거 부족을 구분해 보류

    if state.get("answer") is None:                                                                                                                                                        # 모은 자료가 있으면 답변을 만들기 전에 근거 문서를 한 번 조립
        return send("answer_agent", "모은 근거로 답변 생성", assemble=True)                                                                                                                         # 첫 답변 전에 State 근거를 documents로 모으도록 표시

    if state.get("verification") is None:                                                                                                                                                  # 후보 답변이 생긴 뒤에만 검증 Agent를 실행
        return send("verification_agent", "답변 검증 필요")                                                                                                                                      # 답변이 있으면 같은 근거로 검증 Agent 실행
    return after_verification(state)                                                                                                                                                       # 최종 판정은 종료·재검색·재생성 규칙으로 위임
