"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → input_guard ──(위험·무역과 무관)──→ END
                └→ supervisor ⇄ planner / retrieval_agent / graph_agent / data_agent / answer_agent / verification_agent
                       └──(종료)──→ output_guard → END
질문과 실행 결과에 따라 거치는 Agent 가 다릅니다. Agent 가 읽고 쓰는 State 항목은 AGENT_STATE 에 있고,
선언하지 않은 항목을 쓰면 실행을 중단합니다. 객체는 요청마다 새로 만들므로 요청 사이에 상태가 섞이지 않습니다.
"""

import logging
import operator
from time import perf_counter
from typing import Annotated, TypedDict

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.graph import END, START, StateGraph

from . import trade_supervisor_service as supervisor
from .question_analysis_service import QuestionAnalysis
from .tracing import get_client, traced
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, TradeAnswerService, build_notices)
from .trade_graph_search_service import TradeGraphSearchService, relations_of
from .trade_guard_service import BLOCKED_ANSWER, TradeGuardService
from .trade_planner_service import TradePlannerService
from .trade_search_service import TradeSearchService
from .trade_verification_service import TradeVerificationService

logger = logging.getLogger(__name__)

OUT_OF_SCOPE_ANSWER = "품목분류, 관세율표 해석 규정, 관세율에 대한 질문에만 답할 수 있습니다."
STEP_LIMIT_ANSWER = "처리 단계가 상한을 넘어 답변을 보류합니다."
RECURSION_LIMIT = 50                                                     # Supervisor 상한보다 넉넉한 그래프 안전장치

# 재변경 후보를 확정 이력으로 읽지 않도록 프로그램이 직접 알린다 (LLM 문장에 맡기지 않음)
def graph_notices(graph: dict | None) -> list[str]:
    candidates = any(not path["confirmed"] for step in (graph or {}).get("traversals", [])
                     for path in step["paths"] if path.get("evidence_id"))
    return ["재변경 후보는 같은 종전공문을 인용한 결정일 뿐이며 확정된 법적 변경 이력이 아닙니다."] if candidates else []


# Agent 별 State 책임: (읽는 항목, 쓰는 항목)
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
}


class TradeState(TypedDict, total=False):
    question: str
    search_only: bool
    # Supervisor
    next_agent: str
    route_reason: str
    supervisor_steps: int
    status: str
    blocked_reason: str
    withheld_reason: str
    recovery: str                                                        # research 또는 regenerate
    recovery_count: int
    previous_problems: list[str]
    documents: list[dict]                                                # 답변 근거 = evidence + tariffs
    usage_notices: list[str]
    # Planner
    analysis: dict
    reference: dict
    plan: dict
    restrictions: list[dict]
    replan: bool
    # Retrieval Agent
    evidence: list[dict]
    chunk_hits: list[dict]
    target_candidates: dict[str, list[str]]                              # 비교 대상 → 품명이 맞는 결정 사례 ID
    # Graph Agent
    graph: dict                                                          # 탐색 추적 (시작·중간·경로·근거 ID)
    graph_documents: list[dict]                                          # 탐색으로 새로 찾아 Oracle 에서 읽은 결정
    # Data Agent
    target_evidence: dict[str, list[str]]                                # 비교 대상 → 재질·용도까지 맞다고 고른 사례
    hs_candidates: list[dict]
    code_names: dict[str, str]
    tariffs: list[dict]
    gaps: list[str]
    # Answer · Verification Agent
    answer: str
    grounds: str
    verification: dict
    verification_history: Annotated[list[dict], operator.add]
    # 결과와 추적
    notices: list[str]
    steps: Annotated[list[str], operator.add]
    agent_log: Annotated[list[dict], operator.add]


class UsageMeter(BaseCallbackHandler):
    """LangChain 채팅 모델 호출 수와 토큰. Guardrails 와 임베딩 호출은 들어가지 않는다 (Langfuse 에서 확인)."""

    def __init__(self) -> None:
        self.totals = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

    def on_llm_end(self, response, **kwargs) -> None:
        self.totals["calls"] += 1
        usage = getattr(getattr(response.generations[0][0], "message", None), "usage_metadata", None) or {}
        for key in ("input_tokens", "output_tokens"):
            self.totals[key] += usage.get(key, 0)


def confirm_targets(targets: list[str], candidates: list[dict], cases: list[dict]) -> dict[str, list[str]]:
    """대상별 근거: HS 선택이 그 대상의 사례로 지목했고, 그 결정 번호가 대상의 후보 번호와도 맞는 것만."""
    confirmed = {}

    for target in targets:
        own = [item for item in candidates if "".join(item["component"].split()) == "".join(target.split())]
        entries = {entry for item in own for entry in item.get("entries", [])}
        codes = {item["hs6"] for item in own}
        confirmed[target] = [case["id"] for case in cases if case["decision"]["entry_no"] in entries
                             and codes & set(case["decision"]["decided_hs6"])]
    return confirmed


class TradeWorkflowService:

    def __init__(self, planner: TradePlannerService, search: TradeSearchService, graph: TradeGraphSearchService,
                 answer: TradeAnswerService, verification: TradeVerificationService, guard: TradeGuardService) -> None:
        self.planner = planner
        self.search = search
        self.graph = graph
        self.answer = answer
        self.verification = verification
        self.guard = guard
        self.stage = "input_guard"                                       # 오류 로그의 실패 단계
        self.usage = UsageMeter()

    # ==============================================================
    # 그래프 실행
    # ==============================================================
    def run(self, question: str, search_only: bool = False, technique: str | None = None) -> dict:
        state = self.build().invoke({"question": question, "search_only": search_only},
                                    config={"callbacks": [self.usage], "recursion_limit": RECURSION_LIMIT})
        return {**state, "llm_usage": self.usage.totals}

    def build(self):
        builder = StateGraph(TradeState)
        builder.add_node("input_guard", self.input_guard_node)
        builder.add_node("supervisor", self.supervisor_node)
        agents = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "graph_agent": self.graph_work,
                  "data_agent": self.data_work,
                  "answer_agent": self.answer_work, "verification_agent": self.verification_work}
        for name, work in agents.items():
            builder.add_node(name, self.agent_node(name, work))
            builder.add_edge(name, "supervisor")
        builder.add_node("output_guard", self.output_guard_node)
        builder.add_edge(START, "input_guard")
        builder.add_conditional_edges("input_guard", self.after_input, ["supervisor", END])
        builder.add_conditional_edges("supervisor", self.after_supervisor, [*agents, "output_guard"])
        builder.add_edge("output_guard", END)
        return builder.compile()

    def after_input(self, state: TradeState) -> str:
        return END if state.get("status") else "supervisor"

    def after_supervisor(self, state: TradeState) -> str:
        return "output_guard" if state["next_agent"] == "finish" else state["next_agent"]

    # ==============================================================
    # Agent 실행 공통 처리: 선언한 State 만 쓰는지 확인하고 배정 사유·변경 항목·시간을 기록
    # ==============================================================
    def agent_node(self, name: str, work):
        @traced(name, as_type="agent")
        def run(state: TradeState) -> dict:
            self.stage = name
            started = perf_counter()
            update = work(state)
            if undeclared := set(update) - set(AGENT_STATE[name][1]):
                raise RuntimeError(f"{name} 가 선언하지 않은 State 를 썼습니다: {sorted(undeclared)}")
            entry = {"agent": name, "reason": state.get("route_reason"), "wrote": sorted(update),
                     "seconds": round(perf_counter() - started, 3)}
            if found := update.get("evidence", update.get("tariffs")):
                entry["document_ids"] = [doc["id"] for doc in found]
            if "graph" in update:                                        # 원문 없이 상태·건수·근거 ID 만 남긴다
                entry |= {"graph_status": update["graph"]["status"], "traversals": state["plan"]["graph"],
                          "start_entries": update["graph"]["start_entries"],
                          "paths": {step["name"]: len(step["paths"]) for step in update["graph"]["traversals"]},
                          "document_ids": [doc["id"] for doc in update["graph_documents"]]}
            if "verification" in update:
                entry["verdict"] = update["verification"]["verdict"]
            get_client().update_current_span(metadata=entry)
            return {**update, "steps": [name], "agent_log": [entry]}
        return run

    @traced("input_guard", as_type="chain")
    def input_guard_node(self, state: TradeState) -> dict:
        self.stage = "input_guard"
        result = self.guard.check_input(state["question"])
        if result.get("withheld_reason") == "out_of_scope":
            result["answer"] = OUT_OF_SCOPE_ANSWER
        return {**result, "steps": ["input_guard"]}

    # ==============================================================
    # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
    # ==============================================================
    @traced("supervisor", as_type="agent")
    def supervisor_node(self, state: TradeState) -> dict:
        self.stage = "supervisor"
        update = supervisor.decide(state)
        update["supervisor_steps"] = state.get("supervisor_steps", 0) + 1
        if update.pop("assemble", False):
            update |= self.assemble(state)
        if update["next_agent"] == "finish" and update.get("status", state.get("status")) in ("WITHHELD", "BLOCKED"):
            update["answer"] = self.closing_answer({**state, **update})
        get_client().update_current_span(metadata={
            "step": update["supervisor_steps"], "next_agent": update["next_agent"], "reason": update["route_reason"],
            "recovery": update.get("recovery"), "status": update.get("status")})
        logger.info("Supervisor: step=%d next=%s (%s)", update["supervisor_steps"], update["next_agent"],
                    update["route_reason"])
        return update

    def assemble(self, state: TradeState) -> dict:
        found = [*(state.get("evidence") or []), *(state.get("graph_documents") or []), *(state.get("tariffs") or [])]
        documents = list({doc["id"]: doc for doc in found}.values())
        notices = self.search.policy.usage_notices(documents)
        if state.get("hs_candidates") or state.get("code_names"):
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])
        restrictions = [item for item in state.get("restrictions") or [] if item.get("territory")]
        if state["plan"]["search"]:
            restrictions += self.search.data_restrictions()
        return {"documents": documents, "usage_notices": notices, "restrictions": restrictions}

    def closing_answer(self, state: dict) -> str:
        if state.get("status") == "BLOCKED":
            return BLOCKED_ANSWER
        reason = state.get("withheld_reason")
        if reason == "out_of_scope":
            return OUT_OF_SCOPE_ANSWER
        if reason == "step_limit":
            return STEP_LIMIT_ANSWER
        messages = [item["message"] for item in state.get("restrictions") or []]
        details = [*messages, *(state.get("gaps") or [])]
        head = POLICY_WITHHELD_ANSWER if reason == "policy_restricted" else WITHHELD_ANSWER
        return "\n".join([head, *(f"- {text}" for text in details)])

    # ==============================================================
    # Agent 별 작업
    # ==============================================================
    def plan_work(self, state: TradeState) -> dict:
        if state.get("replan"):
            return {"plan": self.planner.replan(state["question"], state["plan"], state["previous_problems"]),
                    "replan": False}
        return self.planner.plan(state["question"])

    def retrieval_work(self, state: TradeState) -> dict:
        plan = state["plan"]
        return self.search.find_evidence(state["question"], QuestionAnalysis(**state["analysis"]), plan["queries"],
                                         plan["rule_first"], plan["wider"], plan["targets"])

    def graph_work(self, state: TradeState) -> dict:
        analysis = QuestionAnalysis(**state["analysis"])
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]
        found = self.graph.explore(state["question"], analysis, cases, state["plan"]["graph"], self.search.policy)
        gaps = list(state.get("gaps") or [])

        if found["graph"]["status"] == "FAILED":
            gaps.append("그래프 탐색에 실패해 결정 사이의 관계는 확인하지 못했습니다.")
        elif found["graph"]["status"] == "RESTRICTED":
            gaps.append("데이터 사용 정책에 따라 그래프 탐색을 하지 않았습니다.")
        code_names = {**(state.get("code_names") or {}), **self.search.code_names(found["graph_documents"])}
        return {**found, "code_names": code_names, "gaps": gaps}

    def data_work(self, state: TradeState) -> dict:
        plan, analysis = state["plan"], QuestionAnalysis(**state["analysis"])
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]
        candidates = (self.search.hs_candidates(state["question"], analysis, cases) if plan["hs_selection"] else [])
        names = dict(state.get("code_names") or {})
        if plan["search"]:                                               # 질문에 적힌 코드의 품목명
            for code in (code[:6] for code in analysis.hs_codes):
                if row := self.search.corpus.heading_by_code.get(code):
                    names[code] = row["name_ko"] or row["name_en"]
        tariffs, gaps = [], []
        if plan["tariff"]:
            restricted = {item["territory"]: item for item in state.get("restrictions") or [] if item.get("territory")}
            tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)
        update = {"hs_candidates": candidates, "code_names": names, "tariffs": tariffs,
                  "gaps": [*(state.get("gaps") or []), *gaps]}           # 앞 Agent 가 남긴 항목 유지
        if plan["targets"]:
            update["target_evidence"] = (confirm_targets(plan["targets"], candidates, cases)
                                         if plan["hs_selection"] else state.get("target_candidates") or {})
        return update

    # ==============================================================
    # 답변 생성. 근거가 새로 모였을 때만 문서 안의 지시문을 검사한다
    # ==============================================================
    def answer_work(self, state: TradeState) -> dict:
        gaps = [*(item["message"] for item in state.get("restrictions") or []), *(state.get("gaps") or [])]
        concept = state["plan"]["concept"]                               # 개념 질문에는 품목번호 목록을 주지 않는다
        messages = self.answer.build_prompt(state["question"], state["documents"], state.get("hs_candidates") or [],
                                            gaps, {} if concept else state.get("code_names") or {}, concept,
                                            state.get("target_evidence"), relations_of(state.get("graph")))
        grounds = messages[1].content
        if state.get("recovery") != "regenerate":
            if blocked := self.guard.check_documents(grounds):
                return {"status": blocked["status"], "blocked_reason": blocked["blocked_reason"],
                        "answer": blocked["answer"], "grounds": grounds}
        else:
            messages = self.answer.add_feedback(messages, state["previous_problems"])
        return {"answer": self.answer.generate(messages), "grounds": grounds}

    def verification_work(self, state: TradeState) -> dict:
        report = self.verification.review(state)
        report["attempts"] = len(state.get("verification_history") or []) + 1
        if state.get("recovery"):
            report |= {"recovery": state["recovery"], "first_problems": state["previous_problems"]}
        return {"verification": report, "verification_history": [report]}

    # ==============================================================
    # 출력 검사와 안내 문구. 검증을 통과한 답변에만 적용한다
    # ==============================================================
    @traced("output_guard", as_type="chain")
    def output_guard_node(self, state: TradeState) -> dict:
        self.stage = "output_guard"
        finished = {"steps": ["output_guard"]}
        if state.get("status") != "ANSWERED":
            get_client().update_current_span(metadata={"end_reason": state.get("route_reason")})
            return finished
        blocked = self.guard.check_output(state["question"], state["answer"])
        notices = [] if blocked else [*state.get("usage_notices", []),
                                      *build_notices(state["documents"], state.get("hs_candidates") or [],
                                                     state.get("reference")),
                                      *graph_notices(state.get("graph"))]
        get_client().update_current_span(metadata={"end_reason": "output_blocked" if blocked else "answered"})
        return {**finished, **blocked, "notices": notices}
