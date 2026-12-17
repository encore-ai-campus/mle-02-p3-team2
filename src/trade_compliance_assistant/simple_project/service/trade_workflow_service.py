"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → input_guard ──(위험·무역과 무관)──→ END
                └→ supervisor ⇄ planner / retrieval_agent / data_agent / answer_agent / verification_agent
                       └──(종료)──→ output_guard → END
질문과 실행 결과에 따라 거치는 Agent 가 다릅니다. Agent 가 읽고 쓰는 State 항목은 AGENT_STATE 에 있고,
선언하지 않은 항목을 쓰면 실행을 중단합니다. 객체는 요청마다 새로 만들므로 요청 사이에 상태가 섞이지 않습니다.
"""

import logging                                                                                                            # Agent 실행 단계와 실패 원인을 터미널에 기록
import operator                                                                                                           # LangGraph State 목록 누적용 덧셈 Reducer
from time import perf_counter                                                                                             # Agent별 처리 시간을 측정
from typing import Annotated, TypedDict                                                                                   # State 키 타입과 누락 가능한 입력 구조를 선언

from langchain_core.callbacks import BaseCallbackHandler                                                                  # LLM 실행 callback으로 사용량 응답을 수신
from langgraph.graph import END, START, StateGraph                                                                        # 노드·Edge·종료 조건을 가진 StateGraph 구성

from . import trade_supervisor_service as supervisor                                                                      # State를 읽고 다음 Agent를 고르는 규칙
from .question_analysis_service import QuestionAnalysis                                                                   # Planner 분석 dict를 검증된 자료형으로 복원
from ..tracing import get_client, traced                                                                                  # Langfuse trace 접근과 노드별 실행 추적
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, TradeAnswerService, build_notices)            # 답변과 정책 안내 생성
from .trade_guard_service import BLOCKED_ANSWER, TradeGuardService                                                        # 질문·문서·최종 답변 안전 검사
from .trade_planner_service import TradePlannerService                                                                    # 질문 분석과 검색 계획 수립
from .trade_search_service import TradeSearchService                                                                      # 문서·HS 코드·관세 자료 검색
from .trade_verification_service import TradeVerificationService                                                          # 생성 답변의 근거와 정책 검증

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
    "data_agent": (("question", "analysis", "plan", "reference", "restrictions", "evidence", "code_names",
                    "target_candidates"),
                   ("hs_candidates", "code_names", "tariffs", "gaps", "target_evidence")),
    "answer_agent": (("question", "documents", "hs_candidates", "code_names", "gaps", "restrictions",
                      "recovery", "previous_problems", "plan", "target_evidence"),
                     ("answer", "grounds", "status", "blocked_reason")),
    "verification_agent": (("question", "answer", "grounds", "documents", "hs_candidates", "restrictions",
                            "analysis", "plan", "reference", "target_evidence"),
                           ("verification", "verification_history")),
}                                                                                                                         # Agent별 State 읽기·쓰기 권한을 감싸는 공통 검증기가 참조하는 계약표


# ==============================================================
# Agent가 공유하는 State 키와 LangGraph 누적 Reducer를 선언
# TypedDict의 total=False는 처음부터 모든 키를 채울 필요가 없음을 나타낸다.
# Annotated의 operator.add는 새 목록을 기존 목록 뒤에 붙인다.
# ==============================================================
class TradeState(TypedDict, total=False):
    question: str                                                                                                         # 모든 Agent가 참조하는 원 질문
    search_only: bool                                                                                                     # 답변 생성 없이 검색 결과만 반환하는 요청인지
    # Supervisor가 기록하고 다음 노드를 정하는 State
    next_agent: str                                                                                                       # Supervisor가 다음으로 보낼 Agent 이름
    route_reason: str                                                                                                     # 해당 Agent를 선택한 규칙 기반 이유
    supervisor_steps: int                                                                                                 # 순환 상한 확인에 쓰는 배정 횟수
    status: str                                                                                                           # ANSWERED·WITHHELD·BLOCKED 등 종료 상태
    blocked_reason: str                                                                                                   # Guardrails가 차단한 이유 코드
    withheld_reason: str                                                                                                  # 범위·근거·정책으로 답을 보류한 이유 코드
    recovery: str                                                                                                         # research(재검색) 또는 regenerate(재생성)
    recovery_count: int                                                                                                   # 요청에서 이미 사용한 복구 횟수
    previous_problems: list[str]                                                                                          # 재검색·재생성 Agent에 전달할 이전 판정 사유
    documents: list[dict]                                                                                                 # 답변과 검증에 함께 전달할 evidence와 tariffs
    usage_notices: list[str]                                                                                              # 검색된 자료에 적용할 사용 조건 안내
    # Planner가 만든 분석과 실행 계획
    analysis: dict                                                                                                        # 질문에서 추출한 품목·국가·질문 유형
    reference: dict                                                                                                       # 평가 기준일과 시간 기준 정보
    plan: dict                                                                                                            # 검색·데이터 조회와 복구 범위
    restrictions: list[dict]                                                                                              # 관세 영역·원천별 데이터 사용 제한
    replan: bool                                                                                                          # 검색 실패 후 Planner가 계획을 다시 짤지
    # Retrieval Agent가 가져온 문서 근거
    evidence: list[dict]                                                                                                  # 결정 사례·해석 규정 문서
    chunk_hits: list[dict]                                                                                                # 청크 검색 방식별 점수·순위
    target_candidates: dict[str, list[str]]                                                                               # 비교 대상 → 해당 품명의 결정 사례 ID
    # Data Agent가 선택한 HS 코드와 정확 조회 결과
    target_evidence: dict[str, list[str]]                                                                                 # 비교 대상 → 품목·코드가 함께 맞는 사례 ID
    hs_candidates: list[dict]                                                                                             # 구성품별 검토 대상 HS 코드 후보
    code_names: dict[str, str]                                                                                            # HS 코드 → 품명 표시 문자열
    tariffs: list[dict]                                                                                                   # Oracle에서 조회한 관세율 근거
    gaps: list[str]                                                                                                       # 검색·정형 조회에서 찾지 못한 정보
    # Answer·Verification Agent의 응답과 판정
    answer: str                                                                                                           # 사용자에게 반환할 생성 답변
    grounds: str                                                                                                          # 답변 생성·검증에 사용한 근거 텍스트
    verification: dict                                                                                                    # 최신 검증 판정·문제·재시도 정보
    verification_history: Annotated[list[dict], operator.add]                                                             # 노드별 목록을 합치는 reducer가 적용된 판정 이력
    # 화면·추적용 누적 결과
    notices: list[str]                                                                                                    # 근거 표시와 함께 안내할 주의 문구
    steps: Annotated[list[str], operator.add]                                                                             # 각 노드가 기록한 순서를 reducer로 누적
    agent_log: Annotated[list[dict], operator.add]                                                                        # Agent 이름·배정 이유·작성 키·시간을 누적


# ==============================================================
# LangChain 응답의 토큰 사용량을 요청별로 누적하는 callback
# ==============================================================
class UsageMeter(BaseCallbackHandler):
    """LangChain 채팅 모델 호출 수와 토큰. Guardrails 와 임베딩 호출은 들어가지 않는다 (Langfuse 에서 확인)."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 __init__에서 할당)
    # ==============================================================
    totals: dict[str, int]                                                                                                # 현재 요청의 LangChain 호출 수와 입출력 토큰 합계

    # ==============================================================
    # LLM 호출·입출력 토큰 합계를 0으로 초기화
    # ==============================================================
    def __init__(self) -> None:
        self.totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}                                                 # 이 Workflow 요청의 누적 사용량

    # ==============================================================
    # LLM 호출이 끝날 때 실제 응답의 usage_metadata를 누적
    # ==============================================================
    def on_llm_end(self, response, **kwargs) -> None:
        self.totals["calls"] += 1                                                                                         # 성공 응답 한 건의 호출 수를 더함
        usage = getattr(getattr(response.generations[0][0], "message", None), "usage_metadata", None) or {}               # SDK 응답 경로가 없으면 빈 사용량으로 처리

        for key in ("input_tokens", "output_tokens"):
            self.totals[key] += usage.get(key, 0)                                                                         # API가 제공하지 않은 토큰 값은 0으로 누적


# ==============================================================
# 선택된 HS 후보와 원문 결정 사례를 비교 대상별 근거로 확정
#   입력: Planner 대상 목록, Agent가 고른 후보, Oracle 결정 사례
#   반환: 대상별로 선택 근거와 결정 코드가 동시에 일치한 사례 ID
# ==============================================================
def confirm_targets(targets: list[str], candidates: list[dict], cases: list[dict]) -> dict[str, list[str]]:
    """대상별 근거: HS 선택이 그 대상의 사례로 지목했고, 그 결정 번호가 대상의 후보 번호와도 맞는 것만."""
    confirmed = {}                                                                                                        # 대상별 확인 결과를 담을 새 dict

    for target in targets:
        own = [item for item in candidates if "".join(item["component"].split()) == "".join(target.split())]              # 공백 차이를 없애 같은 대상 후보만 선택
        entries = {entry for item in own for entry in item.get("entries", [])}                                            # 후보가 근거로 지정한 결정 연번 집합
        codes = {item["hs6"] for item in own}                                                                             # 해당 대상에 선택된 HS 6자리 집합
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
    #   반환: 최종 State에 이 요청의 LLM 호출·토큰 합계를 추가한 dict
    # ==============================================================
    def run(self, question: str, search_only: bool = False, technique: str | None = None) -> dict:
        state = self.build().invoke({"question": question, "search_only": search_only},                                   # 시작 State에는 외부 입력만 넣음
                                    config={"callbacks": [self.usage], "recursion_limit": RECURSION_LIMIT})               # callback과 최종 순환 상한을 실행 설정으로 전달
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
    def build(self):
        builder = StateGraph(TradeState)                                                                                  # 노드가 공유하는 State 스키마로 그래프 생성
        builder.add_node("input_guard", self.input_guard_node)                                                            # 첫 질문 안전 검사를 담당하는 Node 등록
        builder.add_node("supervisor", self.supervisor_node)                                                              # 다음 Agent를 정하는 규칙 Node 등록
        agents = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "data_agent": self.data_work,
                  "answer_agent": self.answer_work, "verification_agent": self.verification_work}                         # 이름과 각 업무 Node 함수 대응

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
    def agent_node(self, name: str, work):

        # ==============================================================
        # Agent 업무 함수를 호출해 State 변경값을 검사하고 실행 기록을 반환
        # ==============================================================
        @traced(name, as_type="agent")
        def run(state: TradeState) -> dict:
            self.stage = name                                                                                             # 실패 로깅에서 현재 Agent 이름을 식별
            started = perf_counter()                                                                                      # Agent 실행 시간 시작점
            update = work(state)                                                                                          # 주입된 Agent 업무 함수가 새 State 조각을 반환

            if undeclared := set(update) - set(AGENT_STATE[name][1]):                                                     # :=로 차집합을 저장하고 빈 집합인지 동시에 확인
                raise RuntimeError(f"{name} 가 선언하지 않은 State 를 썼습니다: {sorted(undeclared)}")                                # 차집합에 금지된 갱신 키가 있으면 즉시 실패
            entry = {"agent": name, "reason": state.get("route_reason"), "wrote": sorted(update),
                     "seconds": round(perf_counter() - started, 3)}                                                       # 추적에 남길 배정 이유·작성 키·경과 시간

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
    def input_guard_node(self, state: TradeState) -> dict:
        self.stage = "input_guard"                                                                                        # 오류 로그의 현재 처리 노드
        result = self.guard.check_input(state["question"])                                                                # 사용자 입력을 안전성·업무 범위 검사에 전달

        if result.get("withheld_reason") == "out_of_scope":
            result["answer"] = OUT_OF_SCOPE_ANSWER                                                                        # 범위 밖이면 고정 안내문을 결과에 추가
        return {**result, "steps": ["input_guard"]}                                                                       # 변경 결과에 첫 Node 실행 기록을 덧붙임

    # ==============================================================
    # Supervisor의 배정 결과를 반영하고 종료 응답·추적 정보를 정리
    # ==============================================================
    @traced("supervisor", as_type="agent")
    def supervisor_node(self, state: TradeState) -> dict:
        self.stage = "supervisor"                                                                                         # 오류 로그에서 현재 실행 노드를 구분
        update = supervisor.decide(state)                                                                                 # 규칙 기반 Supervisor가 다음 Agent와 이유를 결정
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
    def assemble(self, state: TradeState) -> dict:
        documents = [*(state.get("evidence") or []), *(state.get("tariffs") or [])]                                       # 두 목록을 펼쳐 답변용 근거 목록으로 합침
        notices = self.search.policy.usage_notices(documents)                                                             # 해당 근거 원천의 이용 조건 안내 생성

        if state.get("hs_candidates") or state.get("code_names"):                                                         # HS 후보나 품명 결과를 사용했을 때만 품명 판본 안내 확인
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])                                  # HS 자료의 기준 판본 안내 추가
        restrictions = [item for item in state.get("restrictions") or [] if item.get("territory")]                        # 관세 영역이 특정된 제한만 보존

        if state["plan"]["search"]:
            restrictions += self.search.data_restrictions()                                                               # 검색 계획이 있는 요청에 현재 자료 제한도 포함
        return {"documents": documents, "usage_notices": notices, "restrictions": restrictions}                           # 답변·화면에서 공통 사용하는 State 조각

    # ==============================================================
    # 범위·정책·근거 사유에 맞는 고정 보류 답변을 구성
    # ==============================================================
    def closing_answer(self, state: dict) -> str:

        if state.get("status") == "BLOCKED":
            return BLOCKED_ANSWER                                                                                         # 안전 검사 차단은 정책상 고정 문구 사용
        reason = state.get("withheld_reason")                                                                             # 세부 보류 원인을 다음 분기에서 선택

        if reason == "out_of_scope":
            return OUT_OF_SCOPE_ANSWER                                                                                    # 업무 범위 밖은 검색 불가 안내

        if reason == "step_limit":
            return STEP_LIMIT_ANSWER                                                                                      # 최대 단계 초과는 순환 방지 안내
        messages = [item["message"] for item in state.get("restrictions") or []]                                          # 제한 객체에서 사용자 안내 문장만 추출
        details = [*messages, *(state.get("gaps") or [])]                                                                 # 제한 안내와 검색 누락 목록을 한 리스트로 병합
        head = POLICY_WITHHELD_ANSWER if reason == "policy_restricted" else WITHHELD_ANSWER                               # 정책 보류와 근거 부족의 첫 문구 구분
        return "\n".join([head, *(f"- {text}" for text in details)])                                                      # 여러 안내 문장을 줄바꿈된 답변으로 반환

    # ==============================================================
    # Planner가 요청 상태에 따라 최초 계획 또는 복구 계획을 생성
    # ==============================================================
    def plan_work(self, state: TradeState) -> dict:

        if state.get("replan"):
            return {"plan": self.planner.replan(state["question"], state["plan"], state["previous_problems"]),
                    "replan": False}                                                                                      # 기존 계획·실패 이유를 넘기고 다음 Supervisor용 표시를 초기화
        return self.planner.plan(state["question"])                                                                       # 첫 실행은 질문만 전달해 새 계획을 생성

    # ==============================================================
    # Planner 검색 범위를 Retrieval Service에 전달해 사례·규정 근거 조회
    # ==============================================================
    def retrieval_work(self, state: TradeState) -> dict:
        plan = state["plan"]                                                                                              # 복구 계획일 수 있으므로 최신 계획 사용
        return self.search.find_evidence(state["question"], QuestionAnalysis(**state["analysis"]), plan["queries"],
                                         plan["rule_first"], plan["wider"], plan["targets"])                              # **는 분석 dict 키를 QuestionAnalysis 생성자 인자로 전달

    # ==============================================================
    # 선택된 HS 후보와 정책 허용 관세율을 조회해 Data Agent 결과를 구성
    # ==============================================================
    def data_work(self, state: TradeState) -> dict:
        plan, analysis = state["plan"], QuestionAnalysis(**state["analysis"])                                             # dict 분석을 검증된 객체로 바꿔 검색 함수에 전달
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                                     # 규정 문서는 빼고 결정 사례만 선택
        candidates = (self.search.hs_candidates(state["question"], analysis, cases) if plan["hs_selection"] else [])      # 계획에서 고른 경우에만 HS 후보 요청
        names = dict(state.get("code_names") or {})                                                                       # 이전 단계의 코드명을 복사해 필요한 이름을 추가

        if plan["search"]:                                                                                                # 질문에 적힌 코드의 품목명

            for code in (code[:6] for code in analysis.hs_codes):

                if row := self.search.corpus.heading_by_code.get(code):                                                   # 현재 판본에서 HS6 정보를 찾았을 때만 품명 사용
                    names[code] = row["name_ko"] or row["name_en"]                                                        # 한국어 품명이 비면 원문 영문 품명 사용
        tariffs, gaps = [], []                                                                                            # 조회 결과와 못 찾은 이유의 기본 목록

        if plan["tariff"]:
            restricted = {item["territory"]: item for item in state.get("restrictions") or [] if item.get("territory")}   # 관세 영역별 제한 정보를 맵으로 구성
            tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)   # 기준일·후보·제한을 함께 전달
        update = {"hs_candidates": candidates, "code_names": names, "tariffs": tariffs, "gaps": gaps}                     # Data Agent의 후보·품명·세율·검색 누락 결과를 하나의 State 조각으로 묶음

        if plan["targets"]:
            update["target_evidence"] = (confirm_targets(plan["targets"], candidates, cases)
                                         if plan["hs_selection"] else state.get("target_candidates") or {})               # HS 선택 여부에 따라 교차 검증하거나 검색 후보 유지
        return update                                                                                                     # 현재 Agent가 선언한 키만 Supervisor에 반환

    # ==============================================================
    # 같은 근거로 답변을 만들고 문서 지시문 차단 검사를 실행
    # ==============================================================
    def answer_work(self, state: TradeState) -> dict:
        gaps = [*(item["message"] for item in state.get("restrictions") or []), *(state.get("gaps") or [])]               # 제한·누락 안내를 답변 근거 부족 정보로 합침
        concept = state["plan"]["concept"]                                                                                # 개념 질문 여부에 따라 HS 번호 정보를 차단
        messages = self.answer.build_prompt(state["question"], state["documents"], state.get("hs_candidates") or [],
                                            gaps, {} if concept else state.get("code_names") or {}, concept,
                                            state.get("target_evidence"))                                                 # 질문·문서·대상별 근거 ID를 프롬프트에 전달
        grounds = messages[1].content                                                                                     # 사용자 메시지 본문을 Verification에도 동일하게 전달

        if state.get("recovery") != "regenerate":                                                                         # 최초 답변과 재검색 뒤 답변은 새 근거에 대해 문서 검사를 수행

            if blocked := self.guard.check_documents(grounds):
                return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"],
                        "answer": blocked["answer"], "grounds": grounds}                                                  # 문서가 검사에 걸리면 답변 생성 전에 차단 결과를 반환
        else:
            messages = self.answer.add_feedback(messages, state["previous_problems"])                                     # 재생성 요청에 이전 검증 문제를 추가
        return {"answer": self.answer.generate(messages), "grounds": grounds}                                             # 생성 답변과 다음 검증에 전달할 근거 본문을 함께 반환

    # ==============================================================
    # Answer 결과를 검증하고 검증 횟수·복구 이력을 State에 추가
    # ==============================================================
    def verification_work(self, state: TradeState) -> dict:
        report = self.verification.review(state)                                                                          # 답변과 동일한 근거를 검증 Service에 전달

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
    def output_guard_node(self, state: TradeState) -> dict:
        self.stage = "output_guard"                                                                                       # 오류 로그에서 최종 출력 검사를 식별
        finished = {"steps": ["output_guard"]}                                                                            # 이 노드가 실행됐음을 결과에 기록

        if state.get("status") != "ANSWERED":
            get_client().update_current_span(metadata={"end_reason": state.get("route_reason")})                          # 보류·차단 사유만 trace에 남김
            return finished                                                                                               # 답변이 아닌 상태는 출력 검사·안내 생성을 하지 않음
        blocked = self.guard.check_output(state["question"], state["answer"])                                             # 최종 답변을 사용자에게 내보내기 전에 검사
        notices = [] if blocked else [*state.get("usage_notices", []),
                                      *build_notices(state["documents"], state.get("hs_candidates") or [],
                                                     state.get("reference"))]                                             # 차단되지 않은 답에만 자료 사용·HS 안내 추가
        get_client().update_current_span(metadata={"end_reason": "output_blocked" if blocked else "answered"})            # trace에는 종료 유형만 남김
        return {**finished, **blocked, "notices": notices}                                                                # 상태 갱신값과 화면 안내를 결과에 병합
