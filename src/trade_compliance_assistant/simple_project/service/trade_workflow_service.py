"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → input_guard ──(위험·무역과 무관)──→ END
                └→ supervisor ⇄ planner / retrieval_agent / rule_agent / data_agent / answer_agent / verification_agent
                       └──(종료)──→ output_guard → END
질문과 실행 결과에 따라 거치는 Agent 가 다릅니다. Agent 가 읽고 쓰는 State 항목은 AGENT_STATE 에 있고,
선언하지 않은 항목을 쓰면 실행을 중단합니다. 객체는 요청마다 새로 만들므로 요청 사이에 상태가 섞이지 않습니다.
"""

import logging                                                                                                            # Agent 실행 단계와 실패 원인을 터미널에 기록
from time import perf_counter                                                                                             # Agent별 처리 시간을 측정

from langchain_core.callbacks import BaseCallbackHandler                                                                  # LLM 실행 callback으로 사용량 응답을 수신
from langchain_core.messages import BaseMessage                                                                           # 채팅 모델에 보내는 메시지 목록의 원소 타입
from langchain_core.outputs import LLMResult                                                                              # 채팅 모델 호출 결과(토큰 사용량 포함)
from langgraph.graph import END, START, StateGraph                                                                        # 노드·Edge·종료 조건을 가진 StateGraph 구성
from langgraph.graph.state import CompiledStateGraph                                                                      # StateGraph.compile() 이 반환하는 실행 가능한 그래프

from . import trade_supervisor_service as supervisor                                                                      # State를 읽고 다음 Agent를 고르는 규칙
from ..model.agent_state_model import (AgentLogEntry, AgentNode, AgentWork, DataRestriction, GuardResult, LlmUsage, SearchPlan,
                                        SupervisorUpdate, TradeState, VerificationReport)                                 # Agent 공유 자료형. TradeState 는 Supervisor 와 순환하지 않도록 model 에 둔다
from ..model.evidence_model import CaseDocument, EvidenceDocument, RagDocument, TariffDocument                            # 근거 문서 자료형
from ..model.search_model import HsCandidate                                                                              # 구성품별 HS 후보 자료형
from .question_analysis_service import QuestionAnalysis                                                                   # Planner 분석 dict를 검증된 자료형으로 복원
from .trade_classification_service import judge                                                                           # 판단 유형과 확정 상태
from ..tracing import get_client, traced                                                                                  # Langfuse trace 접근과 노드별 실행 추적
from ..performance import add_stage                                                                                       # compile 시간을 요청 성능 기록에 추가
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, TradeAnswerService, build_notices, direct_answer)  # 답변과 정책 안내 생성
from .trade_guard_service import BLOCKED_ANSWER, TradeGuardService                                                        # 질문·문서·최종 답변 안전 검사
from .trade_planner_service import TradePlannerService                                                                    # 질문 분석과 검색 계획 수립
from .trade_search_service import TradeSearchService                                                                      # 문서·HS 코드·관세 자료 검색
from .trade_verification_service import TradeVerificationService                                                          # 생성 답변의 근거와 정책 검증
from .trade_evidence_grade_service import ADVANCE_RULING, GRADE_LABELS, answer_badge, branch_points, final_grades, grade_candidates  # 근거 등급·갈림 지점·사전심사 안내
from .trade_rule_navigation_service import RuleNavigator, question_with_facts, tidy_choices, with_said                    # 규정 단계(류 → 주 → 호)와 사용자 답 붙이기
from ..config import HS_NAME_TOP_K, RULE_NOTE_BUDGET, RULE_NOTE_UNITS                                                     # 품명 검색·규정 문서 상한
from ..model.rule_model import ChoiceAnswers, RulePath                                                                    # 사용자 답과 규정 단계 결과
from ..model.evidence_model import RuleDocument                                                                           # 규정 단계가 덧붙이는 부·류의 주 문서

logger = logging.getLogger(__name__)                                                                                      # Supervisor 배정과 단계 오류를 기록

OUT_OF_SCOPE_ANSWER = "품목분류, 관세율표 해석 규정, 관세율에 대한 질문에만 답할 수 있습니다."                                                         # 업무 범위 밖 질문을 안전하게 종료할 때 사용하는 안내
STEP_LIMIT_ANSWER = "처리 단계가 상한을 넘어 답변을 보류합니다."                                                                            # Supervisor 배정 횟수 제한을 넘었을 때 반환할 문구
RECURSION_LIMIT = 50                                                                                                      # Supervisor 상한보다 넉넉하게 둔 LangGraph 최종 안전장치

# ==============================================================
# Agent별 읽기·쓰기 계약: {Agent 이름: (읽는 State 키, 쓸 수 있는 State 키)}
# ==============================================================

# --------------------------------------------------------------
# Agent 입출력 계약
# 읽기 키 목록은 각 업무가 사용하는 데이터의 문서화이며, 실행 중 강제하는 것은 반환 dict의 쓰기 키 집합이다.
# 공통 래퍼가 검사를 마친 뒤 steps와 agent_log를 덧붙여 LangGraph로 보낸다.
# region Agent 입출력 계약
# State에는 처음부터 모든 키가 필요하지 않다. 계획이 없는 경우, 조회 전 None과 조회 결과 빈 목록은 Supervisor에서 서로 다른 의미를 갖는다.
# endregion
# --------------------------------------------------------------
AGENT_STATE = {
    "planner": (("question", "plan", "previous_problems", "replan"),
                ("analysis", "reference", "plan", "restrictions", "replan")),
    "retrieval_agent": (("question", "analysis", "plan"),
                        ("evidence", "code_names", "chunk_hits", "target_candidates")),
    "rule_agent": (("question", "analysis", "evidence", "choices", "rule_path"),
                   ("rule_path", "hs_candidates", "evidence", "badge", "branch_points")),
    "data_agent": (("question", "analysis", "plan", "reference", "restrictions", "evidence", "code_names", "hs_candidates",
                    "target_candidates"),
                   ("hs_candidates", "code_names", "tariffs", "gaps", "target_evidence")),
    "answer_agent": (("question", "analysis", "documents", "hs_candidates", "code_names", "gaps", "restrictions",
                      "rule_path", "badge", "branch_points", "recovery", "previous_problems", "plan", "target_evidence"),
                     ("answer", "grounds", "status", "blocked_reason", "answer_mode")),
    "verification_agent": (("question", "answer", "grounds", "documents", "hs_candidates", "restrictions",
                            "analysis", "plan", "reference", "target_evidence"),
                           ("verification", "verification_history")),
}                                                                                                                         # Agent별 State 읽기·쓰기 권한을 감싸는 공통 검증기가 참조하는 계약표


# ==============================================================
# LangChain 응답의 토큰 사용량을 요청별로 누적하는 callback
# ==============================================================
class UsageMeter(BaseCallbackHandler):
    """LangChain 채팅 모델 호출 수와 토큰. Guardrails 와 임베딩 호출은 들어가지 않는다 (Langfuse 에서 확인)."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 __init__에서 할당)
    # ==============================================================
    totals: LlmUsage                                                                                                      # 현재 요청의 LangChain 호출 수와 입출력 토큰 합계

    # ==============================================================
    # LLM 호출·입출력 토큰 합계를 0으로 초기화
    # ==============================================================
    def __init__(self) -> None:
        self.totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}                                                 # 이 Workflow 요청의 누적 사용량

    # ==============================================================
    # LLM 호출이 끝날 때 실제 응답의 usage_metadata를 누적
    # ==============================================================
    def on_llm_end(self, response: LLMResult, **kwargs: object) -> None:
        self.totals["calls"] += 1                                                                                         # 성공 응답 한 건의 호출 수를 더함
        generation = response.generations[0][0]                                                                           # LLM이 돌려준 첫 번째 응답 후보
        message: object | None = getattr(generation, "message", None)                                                     # SDK 응답에 메시지가 없으면 None
        usage: dict[str, int] = getattr(message, "usage_metadata", None) or {}                                            # 사용량 정보가 없으면 빈 사용량으로 처리

        for key in ("input_tokens", "output_tokens"):
            self.totals[key] += usage.get(key, 0)                                                                         # API가 제공하지 않은 토큰 값은 0으로 누적


# ==============================================================
# 선택된 HS 후보와 원문 결정 사례를 비교 대상별 근거로 확정
#   입력: Planner 대상 목록, Agent가 고른 후보, Oracle 결정 사례
#   반환: 대상별로 선택 근거와 결정 코드가 동시에 일치한 사례 ID
# ==============================================================
def confirm_targets(targets: list[str], candidates: list[HsCandidate], cases: list[CaseDocument]) -> dict[str, list[str]]:
    """대상별 근거: HS 선택이 그 대상의 사례로 지목했고, 그 결정 번호가 대상의 후보 번호와도 맞는 것만."""
    confirmed: dict[str, list[str]] = {}                                                                                  # 대상별 확인 결과를 담을 새 dict

    for target in targets:
        own: list[HsCandidate] = [item for item in candidates                                                             # 공백 차이를 없애 같은 대상 후보만 선택
                                 if "".join(item["component"].split()) == "".join(target.split())]
        entries: set[int] = {entry for item in own for entry in item.get("entries", [])}                                  # 후보가 근거로 지정한 결정 연번 집합
        codes: set[str] = {item["hs6"] for item in own}                                                                   # 해당 대상에 선택된 HS 6자리 집합
        confirmed[target] = [case["id"] for case in cases if case["decision"]["entry_no"] in entries
                             and codes & set(case["decision"]["decided_hs6"])]                                            # 연번과 결정 HS 코드가 둘 다 맞는 사례만 유지
    return confirmed                                                                                                      # 비교 대상별로 검증된 ID 목록 반환


# ==============================================================
# 요청마다 새로 조립되는 Multi-Agent StateGraph Workflow
# ==============================================================
class TradeWorkflowService:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 __init__에서 할당)
    # ==============================================================
    planner: TradePlannerService                                                                                          # 질문 분석과 최초·복구 계획을 맡는 Service
    search: TradeSearchService                                                                                            # 사례·해석 규정·HS 후보·관세율을 찾는 Service
    answer: TradeAnswerService                                                                                            # 근거를 프롬프트에 담고 답변을 생성하는 Service
    verification: TradeVerificationService                                                                                # 동일 근거로 답변의 주장과 정책 준수를 검사하는 Service
    guard: TradeGuardService                                                                                              # 질문·문서·최종 답변에 안전 검사를 적용하는 Service
    stage: str                                                                                                            # 실패 로그에서 식별할 현재 노드 이름
    usage: UsageMeter                                                                                                     # 그래프 실행에 전달하는 요청별 LangChain 콜백

    # ==============================================================
    # 각 Agent Service와 Guard를 주입받아 요청 상태를 초기화
    # ==============================================================
    def __init__(self, planner: TradePlannerService, search: TradeSearchService, answer: TradeAnswerService,
                 verification: TradeVerificationService, guard: TradeGuardService) -> None:
        self.planner = planner                                                                                            # 질문 분석과 검색 계획을 수행할 Planner
        self.search = search                                                                                              # Oracle 근거를 검색할 Service
        self.answer = answer                                                                                              # 근거를 답변으로 바꾸는 Service
        self.verification = verification                                                                                  # 답변 주장을 근거와 대조하는 Service
        self.guard = guard                                                                                                # 입력·문서·출력 안전 검사를 수행
        self.stage = "input_guard"                                                                                        # 오류 로그에서 현재 실패 노드를 식별
        self.usage = UsageMeter()                                                                                         # 이 Workflow에서 발생한 LLM 토큰을 누적

    # ==============================================================
    # 질문 입력을 LangGraph에 전달하고 실행 상태와 토큰 사용량을 반환
    #   입력: 사용자 질문과 검색 전용 여부. technique는 현재 사용하지 않는다.
    #   technique: 고급 RAG 기법은 새 검색 계층에 연결되지 않아 읽지 않는다. Controller 와 호출 시그니처를 맞추려고 유지한다.
    #   반환: 최종 State에 이 요청의 LLM 호출·토큰 합계를 추가한 dict
    # ==============================================================
    def run(self, question: str, search_only: bool = False, technique: str | None = None,
            choices: ChoiceAnswers | None = None) -> TradeState:
        if choices and choices.get("said"):                                                                               # 입력창에 직접 쓴 말이 있으면 사실·질문·모름으로 나눔 (모델 1번)
            choices = with_said(self.planner.client, choices)
        choices = tidy_choices(choices) if choices else {}                                                                # 같은 답 한 번·반대 답 정리·최근 상한

        if choices:                                                                                                       # 이어서 답하는 차례면 무엇이 붙었는지 한 줄 (PC 로그로 입력창 말 나누기가 돌았는지 확인)
            logger.info("이어서 답하기: 쌓인 사실 %d · 이번 차례 사실 %d · 물은 것 %d · 모르는 것 %d · 류 맞다 %d · 류 아니다 %d",
                        len(choices["facts"]), len(choices.get("turn_facts") or []), len(choices.get("turn_questions") or []),
                        len(choices.get("turn_unknowns") or []), len(choices["confirmed_chapters"]), len(choices["rejected_chapters"]))
        question = question_with_facts(question, choices)                                                                 # 사용자가 답한 사실은 질문 뒤에 붙여 질문에 적힌 사실로 읽힘
        compile_started = perf_counter()                                                                                  # StateGraph 조립·compile 시간 측정 시작
        graph: CompiledStateGraph = self.build()                                                                          # 요청마다 새로 조립해 compile(재사용하지 않음)
        add_stage("compile", perf_counter() - compile_started)                                                            # compile 시간(workflow 단계 시간 안에 포함됨)
        state = graph.invoke({"question": question, "search_only": search_only, "choices": choices},                      # 시작 State에는 외부 입력만 넣음
                             config={"callbacks": [self.usage], "recursion_limit": RECURSION_LIMIT})                      # callback과 최종 순환 상한을 실행 설정으로 전달
        return {**state, "llm_usage": self.usage.totals}                                                                  # **state 복사 뒤 사용량 결과 키를 덧붙임

    # ==============================================================
    # Agent Node와 Edge를 등록하고 실행 가능한 StateGraph를 컴파일
    #   반환: START부터 END까지 조건에 따라 호출할 노드가 연결된 Graph
    # 노드는 State를 읽고 갱신할 항목만 반환한다. Edge는 다음 노드를 지정한다.
    # region 이 Workflow의 고정 Edge와 조건부 Edge
    # 입력 검사를 통과하면 Supervisor가 Agent를 선택하고, 각 Agent 뒤에는 Supervisor로 돌아간다.
    # Supervisor는 next_agent 값에 맞는 Agent 또는 output_guard로 연결된다.
    # Agent 순서와 재시도 판단은 이 메서드가 아니라 trade_supervisor_service.decide가 결정한다.
    # endregion
    # ==============================================================
    def build(self) -> CompiledStateGraph:
        builder: StateGraph = StateGraph(TradeState)                                                                      # 노드가 공유하는 State 스키마로 그래프 생성
        builder.add_node("input_guard", self.input_guard_node)                                                            # 첫 질문 안전 검사를 담당하는 Node 등록
        builder.add_node("supervisor", self.supervisor_node)                                                              # 다음 Agent를 정하는 규칙 Node 등록
        agents: dict[str, AgentWork] = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "rule_agent": self.rule_work, "data_agent": self.data_work,
                                        "answer_agent": self.answer_work, "verification_agent": self.verification_work}   # 이름과 각 업무 Node 함수 대응

        for name, work in agents.items():                                                                                 # 선언된 Agent별로 실행 래퍼와 왕복 Edge를 같은 방식으로 등록
            builder.add_node(name, self.agent_node(name, work))                                                           # 공통 로그·State 검사를 덧씌워 Agent Node 등록
            builder.add_edge(name, "supervisor")                                                                          # 업무 결과를 받은 뒤 항상 다음 배정을 요청
        builder.add_node("output_guard", self.output_guard_node)                                                          # 사용자에게 내보내기 전 최종 출력 검사
        builder.add_edge(START, "input_guard")                                                                            # 그래프 진입점을 입력 검사로 연결
        builder.add_conditional_edges("input_guard", self.after_input, ["supervisor", END])                               # 입력 검사에서 종료 상태를 받으면 END, 통과하면 Supervisor
        builder.add_conditional_edges("supervisor", self.after_supervisor, [*agents, "output_guard"])                     # *agents는 등록된 Agent 이름을 허용 목록에 펼침
        builder.add_edge("output_guard", END)                                                                             # 출력 검사 후 반드시 종료

        # --------------------------------------------------------------
        # 컴파일과 실제 실행 분리
        # 컴파일은 등록한 노드와 연결을 실행 가능한 그래프 객체로 준비한다.
        # 실제 요청은 run의 invoke에서 시작하고 각 노드가 반환한 변경 dict가 적용된 State를 다음 노드가 읽는다.
        # region 컴파일과 실제 실행 분리
        # 일반 채널은 새 값으로 교체되고 steps·agent_log·verification_history는 목록 덧셈으로 누적된다.
        # endregion
        # --------------------------------------------------------------
        return builder.compile()                                                                                          # 구성한 Node·Edge를 실행용 Graph로 변환

    # ==============================================================
    # 입력 검사 결과를 보고 Supervisor 또는 END로 보내는 조건부 Edge 함수
    # ==============================================================
    def after_input(self, state: TradeState) -> str:
        return END if state.get("status") else "supervisor"                                                               # 이미 BLOCKED·WITHHELD이면 추가 Agent를 실행하지 않음

    # ==============================================================
    # Supervisor가 고른 next_agent를 LangGraph Edge 이름으로 변환
    # ==============================================================
    def after_supervisor(self, state: TradeState) -> str:
        return "output_guard" if state["next_agent"] == "finish" else state["next_agent"]                                 # finish는 응답 검사 Node 이름으로 치환

    # ==============================================================
    # Agent 실행 공통 Node를 만들고 State 변경·추적 메타데이터를 확인
    #   입력: Agent 이름과 실제 업무를 수행할 bound method
    #   반환: LangGraph가 호출할 State 입력 → 갱신 dict 변환 함수
    # region 중첩 함수가 사용하는 값과 실행 순서
    # run은 바깥 함수의 name·work와 Workflow 인스턴스 self를 기억하는 closure다.
    # traced decorator는 실행을 해당 Agent 이름의 Langfuse span으로 묶는다.
    # 업무 결과가 AGENT_STATE에 선언되지 않은 키를 쓰면 오류를 내서 State 계약 위반을 드러낸다.
    # endregion
    # ==============================================================
    def agent_node(self, name: str, work: AgentWork) -> AgentNode:

        # ==============================================================
        # Agent 업무 함수를 호출해 State 변경값을 검사하고 실행 기록을 반환
        # ==============================================================
        @traced(name, as_type="agent")
        def run(state: TradeState) -> TradeState:
            self.stage = name                                                                                             # 실패 로깅에서 현재 Agent 이름을 식별
            started = perf_counter()                                                                                      # Agent 실행 시간 시작점
            update: TradeState = work(state)                                                                              # 주입된 Agent 업무 함수가 새 State 조각을 반환

            if undeclared := set(update) - set(AGENT_STATE[name][1]):                                                     # :=로 차집합을 저장하고 빈 집합인지 동시에 확인
                raise RuntimeError(f"{name} 가 선언하지 않은 State 를 썼습니다: {sorted(undeclared)}")                                # 차집합에 금지된 갱신 키가 있으면 즉시 실패
            entry: AgentLogEntry = {"agent": name, "reason": state.get("route_reason"), "wrote": sorted(update),
                                    "seconds": round(perf_counter() - started, 3)}                                        # 추적에 남길 배정 이유·작성 키·경과 시간

            if found := update.get("evidence", update.get("tariffs")):                                                    # evidence 키가 없을 때만 tariffs를 대신 조회
                entry["document_ids"] = [doc["id"] for doc in found]                                                      # 결과에 근거 문서가 있으면 식별자만 기록

            if "verification" in update:
                entry["verdict"] = update["verification"]["verdict"]                                                      # 판정 본문 대신 판정 코드만 기록
            get_client().update_current_span(metadata=entry)                                                              # 현재 span에 Agent 처리 메타데이터를 추가
            return {**update, "steps": [name], "agent_log": [entry]}                                                      # 업무 결과에 실행 순서와 로그 항목을 병합
        return run                                                                                                        # decorator가 적용된 실행 함수를 LangGraph에 돌려줌

    # ==============================================================
    # 질문 Guardrails를 실행하고 범위 밖 질문의 종료 답변을 준비
    # ==============================================================
    @traced("input_guard", as_type="chain")
    def input_guard_node(self, state: TradeState) -> TradeState:
        self.stage = "input_guard"                                                                                        # 오류 로그의 현재 처리 노드
        result = self.guard.check_input(state["question"])                                                                # 사용자 입력을 안전성·업무 범위 검사에 전달

        if result.get("withheld_reason") == "out_of_scope":
            result["answer"] = OUT_OF_SCOPE_ANSWER                                                                        # 범위 밖이면 고정 안내문을 결과에 추가
        return {**result, "steps": ["input_guard"]}                                                                       # 변경 결과에 첫 Node 실행 기록을 덧붙임

    # ==============================================================
    # Supervisor의 배정 결과를 반영하고 종료 응답·추적 정보를 정리
    # ==============================================================
    @traced("supervisor", as_type="agent")
    def supervisor_node(self, state: TradeState) -> TradeState:
        self.stage = "supervisor"                                                                                         # 오류 로그에서 현재 실행 노드를 구분
        update: SupervisorUpdate = supervisor.decide(state)                                                               # 규칙 기반 Supervisor가 다음 Agent와 이유를 결정
        update["supervisor_steps"] = state.get("supervisor_steps", 0) + 1                                                 # 이번 배정 한 번을 기존 횟수에 더함

        if update.pop("assemble", False):
            update |= self.assemble(state)                                                                                # 조립 플래그는 제거하고 근거·안내를 결과 dict에 병합

        if update["next_agent"] == "finish" and update.get("status", state.get("status")) in ("WITHHELD", "BLOCKED"):
            update["answer"] = self.closing_answer({**state, **update})                                                   # 종료 답변은 기존 State 뒤에 최신 변경값을 덮어 계산
        get_client().update_current_span(metadata={
            "step": update["supervisor_steps"], "next_agent": update["next_agent"], "reason": update["route_reason"],
            "recovery": update.get("recovery"), "status": update.get("status")})                                          # 원문 없이 배정·복구 상태만 trace에 기록
        logger.info("Supervisor: step=%d next=%s (%s)", update["supervisor_steps"], update["next_agent"],
                    update["route_reason"])                                                                               # 터미널에서도 같은 배정 이유를 확인
        return update                                                                                                     # 다음 Node 선택과 State 갱신을 LangGraph에 전달

    # ==============================================================
    # 답변·검증에 사용할 문서, 정책 안내, 제한 목록을 State에서 조립
    # ==============================================================
    def assemble(self, state: TradeState) -> TradeState:
        documents: list[EvidenceDocument] = [*(state.get("evidence") or []), *(state.get("tariffs") or [])]               # 두 목록을 펼쳐 답변용 근거 목록으로 합침
        notices: list[str] = self.search.policy.usage_notices(documents)                                                  # 해당 근거 원천의 이용 조건 안내 생성

        if state.get("hs_candidates") or state.get("code_names"):                                                         # HS 후보나 품명 결과를 사용했을 때만 품명 판본 안내 확인
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])                                  # HS 자료의 기준 판본 안내 추가
        restrictions: list[DataRestriction] = [item for item in state.get("restrictions") or []                           # 관세 영역이 특정된 제한만 보존
                                               if item.get("territory")]

        if state["plan"]["search"]:
            restrictions += self.search.data_restrictions()                                                               # 검색 계획이 있는 요청에 현재 자료 제한도 포함
        return {"documents": documents, "usage_notices": notices, "restrictions": restrictions}                           # 답변·화면에서 공통 사용하는 State 조각

    # ==============================================================
    # 범위·정책·근거 사유에 맞는 고정 보류 답변을 구성
    # ==============================================================
    def closing_answer(self, state: TradeState) -> str:

        if state.get("status") == "BLOCKED":
            return BLOCKED_ANSWER                                                                                         # 안전 검사 차단은 정책상 고정 문구 사용
        reason = state.get("withheld_reason")                                                                             # 세부 보류 원인을 다음 분기에서 선택

        if reason == "out_of_scope":
            return OUT_OF_SCOPE_ANSWER                                                                                    # 업무 범위 밖은 검색 불가 안내

        if reason == "step_limit":
            return STEP_LIMIT_ANSWER                                                                                      # 최대 단계 초과는 순환 방지 안내
        messages: list[str] = [item["message"] for item in state.get("restrictions") or []]                               # 제한 객체에서 사용자 안내 문장만 추출
        details: list[str] = [*messages, *(state.get("gaps") or [])]                                                      # 제한 안내와 검색 누락 목록을 한 리스트로 병합
        head = POLICY_WITHHELD_ANSWER if reason == "policy_restricted" else WITHHELD_ANSWER                               # 정책 보류와 근거 부족의 첫 문구 구분
        return "\n".join([head, *(f"- {text}" for text in details)])                                                      # 여러 안내 문장을 줄바꿈된 답변으로 반환

    # ==============================================================
    # Planner가 요청 상태에 따라 최초 계획 또는 복구 계획을 생성
    # ==============================================================
    def plan_work(self, state: TradeState) -> TradeState:

        if state.get("replan"):
            return {"plan": self.planner.replan(state["question"], state["plan"], state["previous_problems"]),
                    "replan": False}                                                                                      # 기존 계획·실패 이유를 넘기고 다음 Supervisor용 표시를 초기화
        return self.planner.plan(state["question"])                                                                       # 첫 실행은 질문만 전달해 새 계획을 생성

    # ==============================================================
    # Planner 검색 범위를 Retrieval Service에 전달해 사례·규정 근거 조회
    # ==============================================================
    def retrieval_work(self, state: TradeState) -> TradeState:
        plan: SearchPlan = state["plan"]                                                                                  # 복구 계획일 수 있으므로 최신 계획 사용
        return self.search.find_evidence(state["question"], QuestionAnalysis(**state["analysis"]), plan["queries"],
                                         plan["rule_first"], plan["wider"], plan["targets"])                              # **는 분석 dict 키를 QuestionAnalysis 생성자 인자로 전달

    # ==============================================================
    # 규정 단계: 류 → 부·류의 주 → 호로 후보 호를 좁히고 갈림 질문을 만든 뒤
    # 그 호 아래 번호와 사례 결정 번호에서 HS 후보를 고르고 근거 등급(검증 전)을 붙인다.
    # 재검색으로 후보·근거가 지워진 뒤에는 앞의 경로를 다시 쓰고 후보·주 근거만 새로 만든다(규정 단계 모델 호출 없음).
    # ==============================================================
    def rule_work(self, state: TradeState) -> TradeState:
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # 분석 dict를 검증된 모델로 복원
        evidence: list = state.get("evidence") or []                                                                      # 근거 검색 결과(사례·규정)
        cases: list[CaseDocument] = [doc for doc in evidence if doc["kind"] == "case"]                                    # 후보 풀에 붙일 결정 사례
        corpus = self.search.corpus                                                                                       # 요청이 쓰는 품명 행·청크 색인
        navigator = RuleNavigator(self.search.client, corpus.headings, corpus.chunks,
                                  lambda query: corpus.search_headings(query, HS_NAME_TOP_K))                             # 모델 실패 때 쓸 품명 검색(질문 → HS6 목록)
        path: RulePath = state.get("rule_path") or navigator.navigate(state["question"], analysis, state.get("choices"))  # 질문·분석·사용자 답 → 류·호·갈림 질문
        judgment = judge(analysis)                                                                                        # 확정 상태(등급 판정에 씀)
        candidates: list[HsCandidate] = grade_candidates(
            self.search.hs_candidates(state["question"], analysis, cases, path), cases, judgment, set(corpus.heading_by_code))  # 규정 호 아래 번호 + 사례 번호 → 후보 → 등급
        notes: list[RuleDocument] = self.note_documents(evidence, path, navigator)                                        # 답변 근거로 덧붙일 부·류의 주 원문
        logger.info("Agent rule_agent: %s", {"chapters": [f"{row['chapter']}:{row['status']}" for row in path["chapters"]],
                                             "headings": [row["heading"] for row in path["headings"]], "questions": len(path["questions"]),
                                             "answered_facts": len(path["answered_facts"]), "llm_calls": navigator.calls,
                                             "reused": "rule_path" in state and state["rule_path"] is not None,
                                             "fallback": path["fallback"], "candidates": [item["hs6"] for item in candidates]})
        return {"rule_path": path, "hs_candidates": candidates, "evidence": [*evidence, *notes],
                "badge": answer_badge(candidates, judgment), "branch_points": branch_points(candidates, path)}

    # ==============================================================
    # 규정 단계가 읽은 부·류의 주를 답변 근거 문서로 덧붙인다 (단위마다 모든 청크)
    # 류의 주를 먼저(주로 제외된 류 → 고른 호의 류 순서), 그다음 부의 주를 넣는다. 단위는 RULE_NOTE_UNITS 까지이고,
    # 글자 수 합계가 RULE_NOTE_BUDGET 을 넘는 단위는 통째로 뺀다(첫 단위는 길어도 넣는다). 청크를 반만 넣지 않는다.
    # 이미 근거에 있는 청크는 빼고 글자 수에도 세지 않는다.
    # ==============================================================
    def note_documents(self, evidence: list, path: RulePath, navigator: RuleNavigator) -> list[RuleDocument]:
        known: set[str] = {doc["id"] for doc in evidence}                                                                 # 이미 근거에 있는 문서 ID
        chapters: list[str] = [row["chapter"] for row in path["chapters"] if row["note_quote"]]                           # 주 인용이 있는 류 먼저
        chapters += [row["chapter"] for row in path["headings"]]                                                          # 고른 호의 류
        ordered: list[str] = list(dict.fromkeys(chapters))                                                                # 중복 없는 류 순서
        units: list[str] = [navigator.note_units(chapter)[-1] for chapter in ordered]                                     # 류의 주 먼저
        units += [unit for chapter in ordered for unit in navigator.note_units(chapter)[:-1]]                             # 부의 주는 뒤에
        found: list[RuleDocument] = []                                                                                    # 덧붙일 규정 문서
        used: int = 0                                                                                                     # 넣은 단위 수
        length: int = 0                                                                                                   # 넣은 원문 글자 수 합계

        for unit in dict.fromkeys(unit for unit in units if navigator.note_chunks(unit)):                                 # 적재된 주만, 같은 부의 주는 한 번만
            documents = [document for chunk in navigator.note_chunks(unit)
                         if (document := self.search.rule_document(chunk))["id"] not in known]                            # 단위의 새 청크 → 규정 문서
            size: int = sum(len(document["text"]) for document in documents)                                              # 이 단위가 더할 글자 수

            if not documents:                                                                                             # 청크가 모두 이미 근거에 있음
                continue

            if used >= RULE_NOTE_UNITS or (found and length + size > RULE_NOTE_BUDGET):                                   # 단위 수·예산을 넘으면 통째로 뺌
                logger.info("규정 단계 근거에서 뺀 주: %s (%d자)", unit, size)                                                       # 뺀 단위를 요청 로그에 남김
                continue
            found += documents
            known.update(document["id"] for document in documents)
            used += 1
            length += size
        return found


    # ==============================================================
    # 선택된 HS 후보와 정책 허용 관세율을 조회해 Data Agent 결과를 구성
    # ==============================================================
    def data_work(self, state: TradeState) -> TradeState:
        plan = state["plan"]                                                                                              # Planner가 세운 검색 계획
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # dict 분석을 검증된 객체로 복원
        cases: list[CaseDocument] = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                 # 규정 문서는 빼고 결정 사례만 선택
        candidates: list[HsCandidate] = (state["hs_candidates"] if state.get("hs_candidates") is not None                 # 규정 단계가 만든 후보가 있으면 그대로 씀
                                         else self.search.hs_candidates(state["question"], analysis, cases) if plan["hs_selection"] else [])
        names: dict[str, str] = dict(state.get("code_names") or {})                                                       # 이전 단계의 코드명을 복사해 필요한 이름을 추가

        if plan["search"]:                                                                                                # 질문에 적힌 코드의 품목명

            for code in (code[:6] for code in analysis.hs_codes):

                if row := self.search.corpus.heading_by_code.get(code):                                                   # 현재 판본에서 HS6 정보를 찾았을 때만 품명 사용
                    names[code] = row["name_ko"] or row["name_en"]                                                        # 한국어 품명이 비면 원문 영문 품명 사용
        tariffs: list[TariffDocument] = []                                                                                # 조회한 관세율 근거 문서
        gaps: list[str] = []                                                                                              # 조회하지 못한 항목 안내

        if plan["tariff"]:
            restricted = {item["territory"]: item for item in state.get("restrictions") or [] if item.get("territory")}   # 관세 영역별 제한 정보를 맵으로 구성
            tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)   # 기준일·후보·제한을 함께 전달
        update: TradeState = {"hs_candidates": candidates, "code_names": names, "tariffs": tariffs, "gaps": gaps}         # Data Agent의 후보·품명·세율·검색 누락 결과를 하나의 State 조각으로 묶음

        if plan["targets"]:
            update["target_evidence"] = (confirm_targets(plan["targets"], candidates, cases)
                                         if plan["hs_selection"] else state.get("target_candidates") or {})               # HS 선택 여부에 따라 교차 검증하거나 검색 후보 유지
        return update                                                                                                     # 현재 Agent가 선언한 키만 Supervisor에 반환

    # ==============================================================
    # 같은 근거로 답변을 만들고 문서 지시문 차단 검사를 실행
    # ==============================================================
    def answer_work(self, state: TradeState) -> TradeState:
        gaps = [*(item["message"] for item in state.get("restrictions") or []), *(state.get("gaps") or [])]               # 제한·누락 안내를 답변 근거 부족 정보로 합침
        concept = state["plan"]["concept"]                                                                                # 개념 질문 여부에 따라 HS 번호 정보를 차단
        messages: list[BaseMessage] = self.answer.build_prompt(state["question"], state["documents"], state.get("hs_candidates") or [],
                                                               gaps, {} if concept else state.get("code_names") or {}, concept,
                                                               state.get("target_evidence"), judgment=judge(QuestionAnalysis(**state["analysis"])),
                                                               rule_path=state.get("rule_path"), badge=state.get("badge"),
                                                               branches=state.get("branch_points"))                       # 질문·문서·대상별 근거 ID를 프롬프트에 전달
        grounds = messages[1].content                                                                                     # 사용자 메시지 본문을 Verification에도 동일하게 전달
        direct: str | None = None                                                                                         # 정형 답변이 만들어지면 그 문장

        if state["plan"].get("direct_tariff") and state.get("answer_mode") is None:                                       # 첫 시도에서만 정형 답변을 쓰고 전환한 뒤에는 다시 쓰지 않는다
            direct = direct_answer(state["analysis"], state["documents"], state["reference"]["evaluated_date"],
                                   state.get("gaps") or [], state.get("restrictions") or [])                              # 조건이 어긋나면 None 이므로 기존 모델 답변 경로

        if state.get("recovery") not in ("regenerate", "template_fallback"):                                              # 최초 답변과 재검색 뒤 답변은 새 근거에 대해 문서 검사를 수행

            if blocked := self.guard.check_documents(grounds):
                return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"],
                        "answer": blocked["answer"], "grounds": grounds}                                                  # 문서가 검사에 걸리면 답변 생성 전에 차단 결과를 반환
        elif state.get("recovery") == "regenerate":
            messages = self.answer.add_feedback(messages, state["previous_problems"])                                     # 재생성 요청에 이전 검증 문제를 추가
        if direct is not None:
            return {"answer": direct, "grounds": grounds, "answer_mode": "template"}                                      # 모델 호출 없이 정형 답변
        return {"answer": self.answer.generate(messages), "grounds": grounds, "answer_mode": "llm"}                       # 기존 모델 답변

    # ==============================================================
    # Answer 결과를 검증하고 검증 횟수·복구 이력을 State에 추가
    # ==============================================================
    def verification_work(self, state: TradeState) -> TradeState:
        report: VerificationReport = self.verification.review(state)                                                      # 답변과 동일한 근거를 검증 Service에 전달

        # --------------------------------------------------------------
        # 최신 판정과 판정 이력을 구분
        # verification은 Supervisor가 다음 배정을 정할 최신 판정이다.
        # verification_history는 재검색·재생성으로 verification이 None으로 초기화돼도 이전 판정을 보존한다.
        # --------------------------------------------------------------
        report["attempts"] = len(state.get("verification_history") or []) + 1                                             # 누적 이력 길이에 현재 판정 한 번을 더함

        if state.get("recovery"):
            report |= {"recovery": state["recovery"], "first_problems": state["previous_problems"]}                       # 복구 단계와 최초 문제를 판정에 첨부
        return {"verification": report, "verification_history": [report]}                                                 # reducer가 새 판정 목록을 기존 이력에 누적

    # ==============================================================
    # 출력 Guardrails를 적용하고 사용자에게 보여줄 주의 문구를 반환
    # ==============================================================
    @traced("output_guard", as_type="chain")
    def output_guard_node(self, state: TradeState) -> TradeState:
        self.stage = "output_guard"                                                                                       # 오류 로그에서 최종 출력 검사를 식별
        finished = {"steps": ["output_guard"]}                                                                            # 이 노드가 실행됐음을 결과에 기록

        if state.get("rule_path"):                                                                                        # 검증 판정을 반영한 최종 등급(A8)과 배지
            verdict: str | None = ((state.get("verification") or {}).get("verdict") if state.get("status") == "ANSWERED"
                                   else "not_answered")                                                                   # 보류·차단이면 배지도 보류
            candidates: list[HsCandidate] = final_grades(state.get("hs_candidates") or [], verdict)
            finished |= {"hs_candidates": candidates,
                         "badge": answer_badge(candidates, judge(QuestionAnalysis(**state["analysis"])), verdict)}

        if state.get("status") != "ANSWERED":
            get_client().update_current_span(metadata={"end_reason": state.get("route_reason")})                          # 보류·차단 사유만 trace에 남김
            return finished                                                                                               # 답변이 아닌 상태는 출력 검사·안내 생성을 하지 않음
        blocked: GuardResult = self.guard.check_output(state["question"], state["answer"])                                # 최종 답변을 사용자에게 내보내기 전에 검사

        if blocked and "badge" in finished:                                                                               # 출력 검사에서 막힌 답에는 A 를 남기지 않고 배지는 보류
            finished |= {"hs_candidates": final_grades(finished["hs_candidates"], "output_blocked"), "badge": "보류"}
        notices: list[str] = [] if blocked else [*state.get("usage_notices", []),
                                                 *build_notices(state["documents"], state.get("hs_candidates") or [],
                                                                state.get("reference")),
                                                 *([f"근거 등급: {finished['badge']} ({GRADE_LABELS[finished['badge']]})", ADVANCE_RULING]
                                                   if "badge" in finished else [])]                                       # 차단되지 않은 답에만 자료 사용·HS 안내 추가
        get_client().update_current_span(metadata={"end_reason": "output_blocked" if blocked else "answered"})            # trace에는 종료 유형만 남김
        return {**finished, **blocked, "notices": notices}                                                                # 상태 갱신값과 화면 안내를 결과에 병합
