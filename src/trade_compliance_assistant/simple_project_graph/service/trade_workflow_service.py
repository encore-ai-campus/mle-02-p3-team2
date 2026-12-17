"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → input_guard ──(위험·무역과 무관)──→ END
                └→ supervisor ⇄ planner / retrieval_agent / graph_agent / data_agent / answer_agent / verification_agent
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
from .trade_graph_search_service import TradeGraphSearchService, relations_of                                             # Graph Agent의 탐색 구현과 Oracle 원문이 연결된 관계 설명을 가져옴
from .trade_guard_service import BLOCKED_ANSWER, TradeGuardService                                                        # 질문·문서·최종 답변 안전 검사
from .trade_planner_service import TradePlannerService                                                                    # 질문 분석과 검색 계획 수립
from .trade_search_service import TradeSearchService                                                                      # 문서·HS 코드·관세 자료 검색
from .trade_verification_service import TradeVerificationService                                                          # 생성 답변의 근거와 정책 검증

logger = logging.getLogger(__name__)                                                                                      # Supervisor 배정과 단계 오류를 기록

OUT_OF_SCOPE_ANSWER = "품목분류, 관세율표 해석 규정, 관세율에 대한 질문에만 답할 수 있습니다."                                                         # 업무 범위 밖 질문을 안전하게 종료할 때 사용하는 안내
STEP_LIMIT_ANSWER = "처리 단계가 상한을 넘어 답변을 보류합니다."                                                                            # Supervisor 배정 횟수 제한을 넘었을 때 반환할 문구
RECURSION_LIMIT = 50                                                                                                      # Supervisor 상한보다 넉넉한 그래프 안전장치

# 재변경 후보를 확정 이력으로 읽지 않도록 프로그램이 직접 알린다 (LLM 문장에 맡기지 않음)

# ==============================================================
# 원문을 확보한 그래프 경로 중 재변경 후보가 있을 때 답변에 유의 문구를 추가
# 경로만 있고 근거 ID가 없는 항목은 답변에 사용하지 않으므로 이 안내의 조건에서 제외한다.
# ==============================================================
def graph_notices(graph: dict | None) -> list[str]:
    candidates = any(not path["confirmed"] for step in (graph or {}).get("traversals", [])
                     for path in step["paths"] if path.get("evidence_id"))
    return ["재변경 후보는 같은 종전공문을 인용한 결정일 뿐이며 확정된 법적 변경 이력이 아닙니다."] if candidates else []


# Agent 별 State 책임: (읽는 항목, 쓰는 항목)

# --------------------------------------------------------------
# Graph Agent가 읽고 쓰는 State
# Planner가 검색 종류를 정하고, 검색이 필요하면 Retrieval Agent가 Oracle 시작 사례를 먼저 얻는다.
# Graph Agent는 상태·경로와 별도로 Oracle에서 확보한 새 문서 목록을 반환한다.
# region Graph Agent가 읽고 쓰는 State
# Data Agent의 비교 후보 선정은 최초 Oracle 사례 목록을 사용하고, 답변 직전에는 그래프 문서도 전체 근거에 합친다.
# endregion
# --------------------------------------------------------------
AGENT_STATE = {
    "planner": (("question", "plan", "previous_problems", "replan"),
                ("analysis", "reference", "plan", "restrictions", "replan")),
    "retrieval_agent": (("question", "analysis", "plan"),
                        ("evidence", "code_names", "chunk_hits", "target_candidates")),
    "graph_agent": (("question", "analysis", "plan", "evidence", "code_names", "gaps"),
                    ("graph", "graph_documents", "code_names", "gaps")),
    "data_agent": (("question", "analysis", "plan", "reference", "restrictions", "evidence", "code_names",
                    "target_candidates", "gaps"),
                   ("hs_candidates", "code_names", "tariffs", "gaps", "target_evidence")),
    "answer_agent": (("question", "documents", "hs_candidates", "code_names", "gaps", "restrictions",
                      "recovery", "previous_problems", "plan", "target_evidence", "graph"),
                     ("answer", "grounds", "status", "blocked_reason")),
    "verification_agent": (("question", "answer", "grounds", "documents", "hs_candidates", "restrictions",
                            "analysis", "plan", "reference", "target_evidence", "graph"),
                           ("verification", "verification_history")),
}                                                                                                                         # Agent별 State 읽기·쓰기 권한을 감싸는 공통 검증기가 참조하는 계약표


# ==============================================================
# Agent 사이에 이동하는 키와 누적 채널을 선언
# TypedDict의 total=False는 최초에는 질문과 실행 옵션만 주고 각 노드가 필요한 나머지 키를 채울 수 있다는 뜻이다.
# Annotated는 목록 타입에 operator.add를 결합해 단계·Agent 기록·검증 이력을 누적한다.
# region Agent 사이에 이동하는 키와 누적 채널을 선언
# 일반 채널은 노드가 반환한 값으로 갱신한다. None인 graph와 빈 경로를 포함한 DONE 결과는 Supervisor에서 미실행과 실행 완료로 구분한다.
# endregion
# ==============================================================
class TradeState(TypedDict, total=False):
    question: str                                                                                                         # 입력 경로에서 전달된 원 질문
    search_only: bool                                                                                                     # 답변 생성과 검증 전에 근거만 반환할 요청인지 여부
    # Supervisor
    next_agent: str                                                                                                       # Supervisor 분기 함수가 돌려줄 다음 노드 이름
    route_reason: str                                                                                                     # Agent 배정 이유와 종료 사유 문구
    supervisor_steps: int                                                                                                 # 업무 순환 상한을 확인할 배정 횟수
    status: str                                                                                                           # 답변 완료·보류·차단 등 종료 상태
    blocked_reason: str                                                                                                   # 안전 검사 또는 정책 위반 차단 구분
    withheld_reason: str                                                                                                  # 범위·근거·정책·실행 상한에 따른 보류 구분
    recovery: str                                                                                                         # research 또는 regenerate
    recovery_count: int                                                                                                   # 재검색·재생성에 공통으로 쓰는 복구 횟수
    previous_problems: list[str]                                                                                          # 재계획·재생성에 넘기는 앞선 답변 검증 문제나 근거 부족 사유
    documents: list[dict]                                                                                                 # Oracle 텍스트·그래프 재조회 문서·관세율을 합친 답변 근거
    usage_notices: list[str]                                                                                              # 답변 근거에 적용되는 자료 및 판본 이용 안내
    # Planner
    analysis: dict                                                                                                        # 모델과 규칙으로 얻은 품목·연번·코드·관세 영역 분석
    reference: dict                                                                                                       # 질문이 요청한 날짜와 실제 평가 기준일
    plan: dict                                                                                                            # 검색어·Oracle 검색·그래프 탐색 종류·정형 조회 플래그
    restrictions: list[dict]                                                                                              # 관세 영역이나 자료 종류의 이용 제한과 안내
    replan: bool                                                                                                          # 재검색 전에 Planner가 기존 계획의 범위를 변경할지 여부
    # Retrieval Agent
    evidence: list[dict]                                                                                                  # Retrieval Agent가 Oracle에서 찾은 사례와 규정
    chunk_hits: list[dict]                                                                                                # 벡터·BM25·RRF 순위와 문서 근거 사용 여부
    target_candidates: dict[str, list[str]]                                                                               # 비교 대상 → 품명이 맞는 결정 사례 ID
    # Graph Agent
    graph: dict                                                                                                           # 탐색 추적 (시작·중간·경로·근거 ID)
    graph_documents: list[dict]                                                                                           # 탐색으로 새로 찾아 Oracle 에서 읽은 결정
    # Data Agent
    target_evidence: dict[str, list[str]]                                                                                 # 비교 대상 → 재질·용도까지 맞다고 고른 사례
    hs_candidates: list[dict]                                                                                             # 구성품별 검토할 HS 코드와 연결 근거
    code_names: dict[str, str]                                                                                            # 코드에서 표시 품명으로 접근하는 사전
    tariffs: list[dict]                                                                                                   # 정책을 통과한 기준일별 Oracle 세율 근거
    gaps: list[str]                                                                                                       # 그래프·자료 조회에서 확인하지 못한 항목 안내
    # Answer · Verification Agent
    answer: str                                                                                                           # 생성 후보 또는 보류·차단 고정 문구
    grounds: str                                                                                                          # 답변 모델과 검증 모델이 공유하는 사용자 메시지 근거
    verification: dict                                                                                                    # Supervisor가 다음 단계를 정할 최신 판정
    verification_history: Annotated[list[dict], operator.add]                                                             # 복구 이전 판정도 유지하도록 목록에 추가하는 Reducer
    # 결과와 추적
    notices: list[str]                                                                                                    # 검증과 출력 안전 검사가 끝난 답변의 사용자 안내
    steps: Annotated[list[str], operator.add]                                                                             # 실행한 노드 이름을 순서대로 누적
    agent_log: Annotated[list[dict], operator.add]                                                                        # 배정 이유·실행 시간·변경 필드를 누적


# ==============================================================
# 요청에 설치한 LangChain Callback으로 채팅 모델의 완료 호출과 입출력 토큰을 집계
# ==============================================================
class UsageMeter(BaseCallbackHandler):
    """LangChain 채팅 모델 호출 수와 토큰. Guardrails 와 임베딩 호출은 들어가지 않는다 (Langfuse 에서 확인)."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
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
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    planner: TradePlannerService                                                                                          # 질문 분석과 최초·복구 검색 계획 작성
    search: TradeSearchService                                                                                            # 정책이 허용하는 Oracle 근거·코드·세율 검색
    graph: TradeGraphSearchService                                                                                        # Neo4j 경로와 Oracle 원문을 연결하는 Graph Agent 의존성
    answer: TradeAnswerService                                                                                            # 원문과 관계 정보를 메시지로 조립해 응답 생성
    verification: TradeVerificationService                                                                                # 현재 답변의 정책·근거 및 재변경 후보 오인을 검사
    guard: TradeGuardService                                                                                              # 질문·문서·검증된 답변의 안전 검사
    stage: str                                                                                                            # 오류 로그가 보여 줄 현재 노드 이름
    usage: UsageMeter                                                                                                     # LangGraph 실행 콜백으로 등록하는 요청별 토큰 집계

    # ==============================================================
    # Controller가 조립한 Oracle 검색·그래프 탐색·답변·검증·안전 검사 객체를 주입받음
    # 모든 요청에 별도 단계 이름과 토큰 집계 객체를 준비한다.
    # ==============================================================
    def __init__(self, planner: TradePlannerService, search: TradeSearchService, graph: TradeGraphSearchService,
                 answer: TradeAnswerService, verification: TradeVerificationService, guard: TradeGuardService) -> None:
        self.planner = planner                                                                                            # 질문 분석과 초기·복구 계획 담당
        self.search = search                                                                                              # Oracle 검색과 정책·HS·세율 조회 담당
        self.graph = graph                                                                                                # Neo4j 관계와 Oracle 원문 연결 담당
        self.answer = answer                                                                                              # 근거 기반 답변 생성 담당
        self.verification = verification                                                                                  # 생성 답변과 원문·관계 설명 대조
        self.guard = guard                                                                                                # 질문·근거·응답 안전 검사 담당
        self.stage = "input_guard"                                                                                        # 오류 로그의 실패 단계
        self.usage = UsageMeter()                                                                                         # 실행 설정의 callbacks에 전달할 요청 단위 토큰 집계

    # ==============================================================
    # 그래프 실행
    # 질문과 검색 전용 여부를 초기 State로 전달한 뒤 최종 State와 토큰 집계를 반환
    # 현재 technique는 Graph 실행 설정에 전달하지 않는다.
    # ==============================================================
    def run(self, question: str, search_only: bool = False, technique: str | None = None) -> dict:
        state = self.build().invoke({"question": question, "search_only": search_only},                                   # 시작 State에는 외부 입력만 넣음
                                    config={"callbacks": [self.usage], "recursion_limit": RECURSION_LIMIT})               # callback과 최종 순환 상한을 실행 설정으로 전달
        return {**state, "llm_usage": self.usage.totals}                                                                  # **state 복사 뒤 사용량 결과 키를 덧붙임

    # ==============================================================
    # Graph Agent를 포함한 노드를 등록하고 Edge를 연결해 실행 가능한 StateGraph를 컴파일
    # 입력 검사 결과가 종료 상태면 END, 통과하면 Supervisor로 보낸다.
    # 각 Agent는 Supervisor로 되돌아가며 다음 배정은 현재 State의 next_agent로 선택한다.
    # region Graph Agent를 포함한 노드를 등록하고 Edge를 연결해 실행 가능한 StateGraph를 컴파일
    # 컴파일은 구조를 준비하고 실제 호출은 run의 invoke에서 시작한다. Supervisor의 12회 배정 상한과 별도로 LangGraph 호출에 순환 상한을 준다.
    # endregion
    # ==============================================================
    def build(self):
        builder = StateGraph(TradeState)                                                                                  # 공유 채널 정의를 사용해 StateGraph를 초기화
        builder.add_node("input_guard", self.input_guard_node)                                                            # 질문·문서 정책을 검사하는 첫 Node 등록
        builder.add_node("supervisor", self.supervisor_node)                                                              # State를 읽어 다음 Agent를 고르는 규칙 기반 Node 등록
        agents = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "graph_agent": self.graph_work,
                  "data_agent": self.data_work,
                  "answer_agent": self.answer_work, "verification_agent": self.verification_work}                         # 이름과 각 업무 Node 함수 대응
        for name, work in agents.items():                                                                                 # 등록 사전의 각 키와 실행 함수를 순회해 Agent Node를 구성
            builder.add_node(name, self.agent_node(name, work))                                                           # 배정 사유·실행 시간·허용 State 갱신 검사 래퍼를 연결
            builder.add_edge(name, "supervisor")                                                                          # Agent 작업이 상태를 반환하면 항상 Supervisor가 다음 단계 결정
        builder.add_node("output_guard", self.output_guard_node)                                                          # 검증 통과 답변의 출력 안전성을 확인하는 Node 등록
        builder.add_edge(START, "input_guard")                                                                            # LangGraph 시작점을 사용자 질문 안전 검사로 연결
        builder.add_conditional_edges("input_guard", self.after_input, ["supervisor", END])                               # 종료 상태면 END, 통과 질문이면 Supervisor로 분기
        builder.add_conditional_edges("supervisor", self.after_supervisor, [*agents, "output_guard"])                     # *로 Agent 이름 목록을 펼치고 종료 경로인 출력 검사도 허용
        builder.add_edge("output_guard", END)                                                                             # 최종 출력 검사 뒤 그래프 실행 종료
        return builder.compile()                                                                                          # 정의한 노드와 연결을 실행 가능한 객체로 생성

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
    # Agent 실행 공통 처리: 선언한 State 만 쓰는지 확인하고 배정 사유·변경 항목·시간을 기록
    # Agent 업무를 요청 Trace의 하위 관측과 State 계약 검사로 감쌈
    # 바깥 함수의 name·work와 self를 기억하는 중첩 함수가 실제로 호출된다.
    # ==============================================================
    def agent_node(self, name: str, work):

        # ==============================================================
        # 업무 결과와 배정 사유·실행 시간·갱신 키를 State와 현재 관측에 기록
        # AGENT_STATE의 읽기 키는 문서화 계약이며 쓰기 키만 검사한다.
        # 그래프 Agent에는 탐색 이름·시작 연번·반환 경로 건수·Oracle 근거 ID를 추가한다.
        # ==============================================================
        @traced(name, as_type="agent")
        def run(state: TradeState) -> dict:
            self.stage = name                                                                                             # 실패 로깅에서 현재 Agent 이름을 식별
            started = perf_counter()                                                                                      # Agent 실행 시간 시작점
            update = work(state)                                                                                          # 주입된 Agent 업무 함수가 새 State 조각을 반환
            if undeclared := set(update) - set(AGENT_STATE[name][1]):                                                     # :=는 차집합을 저장한 결과가 비어 있지 않은지 함께 검사
                raise RuntimeError(f"{name} 가 선언하지 않은 State 를 썼습니다: {sorted(undeclared)}")                                # 차집합에 금지된 갱신 키가 있으면 즉시 실패
            entry = {"agent": name, "reason": state.get("route_reason"), "wrote": sorted(update),
                     "seconds": round(perf_counter() - started, 3)}                                                       # 추적에 남길 배정 이유·작성 키·경과 시간
            if found := update.get("evidence", update.get("tariffs")):                                                    # evidence 키가 없을 때만 tariffs를 대신 조회
                entry["document_ids"] = [doc["id"] for doc in found]                                                      # 결과에 근거 문서가 있으면 식별자만 기록
            if "graph" in update:                                                                                         # 원문 없이 상태·건수·근거 ID 만 남긴다
                entry |= {"graph_status": update["graph"]["status"], "traversals": state["plan"]["graph"],                # 탐색 상태·계획된 종류·시작 연번을 추적 항목에 추가
                          "start_entries": update["graph"]["start_entries"],
                          "paths": {step["name"]: len(step["paths"]) for step in update["graph"]["traversals"]},
                          "document_ids": [doc["id"] for doc in update["graph_documents"]]}
            if "verification" in update:
                entry["verdict"] = update["verification"]["verdict"]                                                      # 판정 본문 대신 판정 코드만 기록
            get_client().update_current_span(metadata=entry)                                                              # 현재 Agent 관측에 구조화한 실행 기록을 부착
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
    # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
    # ==============================================================
    @traced("supervisor", as_type="agent")
    def supervisor_node(self, state: TradeState) -> dict:
        self.stage = "supervisor"                                                                                         # 오류 로그에서 현재 실행 노드를 구분
        update = supervisor.decide(state)                                                                                 # 규칙 기반 Supervisor가 다음 Agent와 이유를 결정
        update["supervisor_steps"] = state.get("supervisor_steps", 0) + 1                                                 # 이번 배정 한 번을 기존 횟수에 더함
        if update.pop("assemble", False):                                                                                 # Supervisor가 종료·답변 전에 근거 묶기를 요청했는지 확인
            update |= self.assemble(state)                                                                                # 조립 플래그는 제거하고 근거·안내를 결과 dict에 병합
        if update["next_agent"] == "finish" and update.get("status", state.get("status")) in ("WITHHELD", "BLOCKED"):     # 근거 부족·차단 종료에는 생성 답변 대신 사유별 문구 사용
            update["answer"] = self.closing_answer({**state, **update})                                                   # 종료 답변은 기존 State 뒤에 최신 변경값을 덮어 계산
        get_client().update_current_span(metadata={
            "step": update["supervisor_steps"], "next_agent": update["next_agent"], "reason": update["route_reason"],
            "recovery": update.get("recovery"), "status": update.get("status")})                                          # 원문 없이 배정·복구 상태만 trace에 기록
        logger.info("Supervisor: step=%d next=%s (%s)", update["supervisor_steps"], update["next_agent"],
                    update["route_reason"])                                                                               # 터미널에서도 같은 배정 이유를 확인
        return update                                                                                                     # 다음 Node 선택과 State 갱신을 LangGraph에 전달

    # ==============================================================
    # Oracle 사례·규정, 그래프가 찾아 Oracle에서 다시 읽은 사례, 정형 세율을 합침
    # 문서 ID가 중복되면 dict에서 같은 키에 나중 값이 들어간다. 합친 근거에 적용할 사용 안내도 계산한다.
    # ==============================================================
    def assemble(self, state: TradeState) -> dict:
        found = [*(state.get("evidence") or []), *(state.get("graph_documents") or []), *(state.get("tariffs") or [])]    # * 언패킹으로 검색·그래프 재조회·세율 목록을 하나의 입력으로 펼침
        documents = list({doc["id"]: doc for doc in found}.values())                                                      # 검색·그래프·정형 조회에서 같은 ID의 근거를 중복 표시하지 않음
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
    # Agent 별 작업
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
    # 계획의 그래프 탐색 이름과 Oracle 결정 근거를 Graph Search Service에 전달
    # 반환하는 graph는 상태·관계 경로, graph_documents는 그래프가 찾아 Oracle에서 읽은 추가 근거다.
    # 실패·정책 제한은 각각의 안내를 gaps에 남긴다. DONE에 경로가 없어도 처리된 상태이므로 같은 배정에서 반복 호출하지 않는다.
    # ==============================================================
    def graph_work(self, state: TradeState) -> dict:
        analysis = QuestionAnalysis(**state["analysis"])                                                                  # 분석 dict를 **로 펼쳐 검증된 Pydantic 객체로 복원
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                                     # 규정 문서는 빼고 결정 사례만 선택
        found = self.graph.explore(state["question"], analysis, cases, state["plan"]["graph"], self.search.policy)        # 현재 정책으로 탐색 원천을 제한하고 허용되는 Oracle 원문만 확보
        gaps = list(state.get("gaps") or [])

        if found["graph"]["status"] == "FAILED":
            gaps.append("그래프 탐색에 실패해 결정 사이의 관계는 확인하지 못했습니다.")                                                             # 기술 실패는 정책 제한과 별도로 관계를 찾지 못한 이유로 기록
        elif found["graph"]["status"] == "RESTRICTED":
            gaps.append("데이터 사용 정책에 따라 그래프 탐색을 하지 않았습니다.")                                                                # 실패와 구별하여 정책상 의도적으로 생략한 이유를 누락 목록에 기록
        code_names = {**(state.get("code_names") or {}), **self.search.code_names(found["graph_documents"])}              # 기존 품명 맵에 그래프에서 추가로 읽은 사례의 코드 품명을 반영
        return {**found, "code_names": code_names, "gaps": gaps}                                                          # Graph 상태·원문·품명·미확인 사유를 State 갱신값으로 반환

    # ==============================================================
    # Planner가 지정한 HS 선택·관세율 정확 조회를 Oracle 검색 Service에 위임
    # HS 후보와 비교 대상 확인에는 Retrieval Agent의 사례를 쓴다. Graph Agent의 품명·누락 정보는 유지한다.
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
        if plan["tariff"]:                                                                                                # Planner가 관세 조회를 요청한 경우에만 정확 세율 조회 실행
            restricted = {item["territory"]: item for item in state.get("restrictions") or [] if item.get("territory")}   # 관세 영역별 제한 정보를 맵으로 구성
            tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)   # 기준일·후보·제한을 함께 전달
        update = {"hs_candidates": candidates, "code_names": names, "tariffs": tariffs,
                  "gaps": [*(state.get("gaps") or []), *gaps]}                                                            # 앞 Agent 가 남긴 항목 유지
        if plan["targets"]:                                                                                               # 비교 대상이 있을 때만 결정별 확정 근거 후보를 구성
            update["target_evidence"] = (confirm_targets(plan["targets"], candidates, cases)
                                         if plan["hs_selection"] else state.get("target_candidates") or {})               # HS 선택 여부에 따라 교차 검증하거나 검색 후보 유지
        return update

    # ==============================================================
    # 답변 생성. 근거가 새로 모였을 때만 문서 안의 지시문을 검사한다
    # 근거 자료와 Oracle 문서 ID가 연결된 그래프 관계를 답변 메시지로 구성
    # 최초 생성과 재검색 후에는 전체 근거 문자열로 문서 안전 검사를 한다. 같은 근거를 쓰는 재생성에서는 앞 판정의 문제를 추가한다.
    # ==============================================================
    def answer_work(self, state: TradeState) -> dict:
        gaps = [*(item["message"] for item in state.get("restrictions") or []), *(state.get("gaps") or [])]               # 제한·누락 안내를 답변 근거 부족 정보로 합침
        concept = state["plan"]["concept"]                                                                                # 개념 질문에는 품목번호 목록을 주지 않는다
        messages = self.answer.build_prompt(state["question"], state["documents"], state.get("hs_candidates") or [],
                                            gaps, {} if concept else state.get("code_names") or {}, concept,
                                            state.get("target_evidence"), relations_of(state.get("graph")))
        grounds = messages[1].content                                                                                     # 원문·관계 설명이 포함된 사용자 메시지를 문서 안전 검사와 Verification에 전달
        if state.get("recovery") != "regenerate":                                                                         # 최초·재검색 결과는 자료가 달라질 수 있어 문서 검사를 실행
            if blocked := self.guard.check_documents(grounds):                                                            # walrus로 검사 결과를 저장하고 차단 여부를 같은 조건에서 판정
                return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"],
                        "answer": blocked["answer"], "grounds": grounds}                                                  # 문서가 검사에 걸리면 답변 생성 전에 차단 결과를 반환
        else:
            messages = self.answer.add_feedback(messages, state["previous_problems"])                                     # 재생성 요청에 이전 검증 문제를 추가
        return {"answer": self.answer.generate(messages), "grounds": grounds}                                             # 생성 답변과 다음 검증에 전달할 근거 본문을 함께 반환

    # ==============================================================
    # Answer 결과를 검증하고 검증 횟수·복구 이력을 State에 추가
    # 현재 답변과 동일 근거에 대한 판정을 실행 이력에 추가
    # verification은 최신 판정이고 verification_history는 복구 전에 얻은 판정까지 누적한다.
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
    # 출력 검사와 안내 문구. 검증을 통과한 답변에만 적용한다
    # 근거 검증을 통과한 답변에 출력 안전 검사를 적용
    # 허용된 답변에는 자료 이용 안내와 Oracle 원문이 연결된 그래프 후보 주의사항을 붙인다.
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
                                                     state.get("reference")),
                                      *graph_notices(state.get("graph"))]
        get_client().update_current_span(metadata={"end_reason": "output_blocked" if blocked else "answered"})            # trace에는 종료 유형만 남김
        return {**finished, **blocked, "notices": notices}                                                                # 상태 갱신값과 화면 안내를 결과에 병합
