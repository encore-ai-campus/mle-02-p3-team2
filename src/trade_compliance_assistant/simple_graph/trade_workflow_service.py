"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → supervisor ⇄ planner / retrieval_agent / graph_agent / data_agent / answer_agent / code_check
                 └──(종료)──→ END
질문에 따라 거치는 Agent 가 다릅니다. 검색·SQL·답변·검사 로직은 각 Service 에 있고 여기서는 순서만 정합니다.
어떤 Agent 가 왜 실행됐고 무슨 조건으로 찾았는지는 agent_log 와 로그에 남습니다.
(실행한 SQL 과 바인드 값은 logs/trade_compliance_assistant/simple_graph/sql.log, Cypher 는 같은 폴더의 cypher.log)
"""

import logging
import operator
from time import perf_counter
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from . import trade_supervisor_service as supervisor
from .config import FUSED_TOP_K, SEARCH_TOP_K
from .question_analysis_service import QuestionAnalysis
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, WITHHOLD_MARK, TradeAnswerService,
                                   build_notices, check_answer)
from .trade_graph_search_service import TradeGraphSearchService, relations_of
from .trade_planner_service import TradePlannerService
from .trade_search_service import TradeSearchService

logger = logging.getLogger(__name__)


# 재변경 후보를 확정 이력으로 읽지 않도록 프로그램이 직접 알린다 (LLM 문장에 맡기지 않음)
def graph_notices(graph: dict | None) -> list[str]:
    candidates = any(not path["confirmed"] for step in (graph or {}).get("traversals", [])
                     for path in step["paths"] if path.get("evidence_id"))
    return ["재변경 후보는 같은 종전공문을 인용한 결정일 뿐이며 확정된 법적 변경 이력이 아닙니다."] if candidates else []


class TradeState(TypedDict, total=False):
    question: str
    search_only: bool
    # Supervisor
    next_agent: str
    route_reason: str
    status: str
    withheld_reason: str
    documents: list[dict]                                                # 답변 근거 = evidence + tariffs
    usage_notices: list[str]
    # Planner
    analysis: dict
    reference: dict
    plan: dict
    restrictions: list[dict]
    # Retrieval Agent
    evidence: list[dict]
    code_names: dict[str, str]
    chunk_hits: list[dict]
    restricted_data: list[dict]                                          # 정책 때문에 쓰지 못한 검색 자료
    # Graph Agent
    graph: dict                                                          # 탐색 추적 (시작·중간·경로·근거 ID)
    graph_documents: list[dict]                                          # 탐색으로 새로 찾아 Oracle 에서 읽은 결정
    # Data Agent
    hs_candidates: list[dict]
    tariffs: list[dict]
    gaps: list[str]
    # Answer · 코드 검사
    answer: str
    problems: list[str]
    notices: list[str]
    agent_log: Annotated[list[dict], operator.add]


class TradeWorkflowService:

    def __init__(self, planner: TradePlannerService, search: TradeSearchService, graph: TradeGraphSearchService,
                 answer: TradeAnswerService, progress=lambda step: None) -> None:
        self.planner = planner
        self.search = search
        self.graph = graph
        self.answer = answer
        self.progress = progress                                         # 화면에 단계를 알리는 함수

    def run(self, question: str, search_only: bool = False) -> dict:
        return self.build().invoke({"question": question, "search_only": search_only})

    def build(self):
        builder = StateGraph(TradeState)
        builder.add_node("supervisor", self.supervisor_node)
        agents = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "graph_agent": self.graph_work,
                  "data_agent": self.data_work,
                  "answer_agent": self.answer_work, "code_check": self.check_work}

        for name, work in agents.items():
            builder.add_node(name, self.agent_node(name, work))
            builder.add_edge(name, "supervisor")
        builder.add_edge(START, "supervisor")
        builder.add_conditional_edges("supervisor", lambda state: state["next_agent"],
                                      {**{name: name for name in agents}, "finish": END})
        return builder.compile()

    def agent_node(self, name: str, work):

        def run(state: TradeState) -> dict:
            started = perf_counter()
            update, conditions = work(state)
            entry = {"agent": name, "reason": state["route_reason"], "conditions": conditions,
                     "seconds": round(perf_counter() - started, 3)}
            logger.info("Agent %s: %.3fs %s", name, entry["seconds"], conditions)
            return {**update, "agent_log": [entry]}

        return run

    # ==============================================================
    # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
    # ==============================================================
    def supervisor_node(self, state: TradeState) -> dict:
        update = supervisor.decide(state)

        if update.pop("assemble", False) and "documents" not in state:
            update |= self.assemble(state)

        if update.get("withheld_reason"):
            update["answer"] = self.closing_answer({**state, **update})
        logger.info("Supervisor: next=%s (%s)", update["next_agent"], update["route_reason"])
        return update

    def assemble(self, state: TradeState) -> dict:
        found = [*(state.get("evidence") or []), *(state.get("graph_documents") or []), *(state.get("tariffs") or [])]
        documents = list({doc["id"]: doc for doc in found}.values())
        notices = self.search.policy.usage_notices(documents)

        if state.get("hs_candidates") or state.get("code_names"):
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])
        return {"documents": documents, "usage_notices": notices,
                "restrictions": [*state["restrictions"], *(state.get("restricted_data") or [])]}

    def closing_answer(self, state: dict) -> str:
        messages = [item["message"] for item in state.get("restrictions") or []]
        head = POLICY_WITHHELD_ANSWER if messages else WITHHELD_ANSWER
        return "\n".join([head, *(f"- {text}" for text in [*messages, *(state.get("gaps") or [])])])

    # ==============================================================
    # Agent 별 작업. (State 갱신, 추적용 실행 조건) 을 돌려준다
    # ==============================================================
    def plan_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("질문 분석 중")
        planned = self.planner.plan(state["question"])
        return planned, {"analysis": planned["analysis"], "plan": planned["plan"],
                         "evaluated_date": planned["reference"]["evaluated_date"]}

    def retrieval_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("공식 품목분류 사례 검색 중")
        analysis = QuestionAnalysis(**state["analysis"])
        found = self.search.find_evidence(state["question"], analysis)
        return found, {"search_query": analysis.search_query, "vector_top_k": SEARCH_TOP_K,
                       "keyword_top_k": SEARCH_TOP_K, "fused_top_k": FUSED_TOP_K,
                       "document_ids": [doc["id"] for doc in found["evidence"]]}

    def graph_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("결정 간 관계 탐색 중")
        analysis = QuestionAnalysis(**state["analysis"])
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]
        found = self.graph.explore(state["question"], analysis, cases, state["plan"]["graph"], self.search.policy)
        trace = found["graph"]

        if trace["status"] == "FAILED":
            found["gaps"] = ["그래프 탐색에 실패해 결정 사이의 관계는 확인하지 못했습니다."]
        elif trace["status"] == "RESTRICTED":
            found["gaps"] = ["데이터 사용 정책에 따라 그래프 탐색을 하지 않았습니다."]
        code_names = {**(state.get("code_names") or {}), **self.search.code_names(found["graph_documents"])}
        return ({**found, "code_names": code_names},
                {"traversals": state["plan"]["graph"], "status": trace["status"],
                 "start_entries": trace["start_entries"],
                 "paths": {step["name"]: len(step["paths"]) for step in trace["traversals"]},
                 "document_ids": [doc["id"] for doc in found["graph_documents"]]})

    def data_work(self, state: TradeState) -> tuple[dict, dict]:
        analysis = QuestionAnalysis(**state["analysis"])
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]
        candidates = []

        if state["plan"]["hs_selection"]:
            self.progress("품목번호 후보 확인 중")
            candidates = self.search.hs_candidates(state["question"], analysis, cases)
        self.progress("국가별 관세율 확인 중")
        restricted = {item["territory"]: item for item in state["restrictions"]}
        tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)
        gaps = [*(state.get("gaps") or []), *gaps]                       # 앞 Agent 가 남긴 "확인하지 못한 것" 유지
        return ({"hs_candidates": candidates, "tariffs": tariffs, "gaps": gaps},
                {"importers": analysis.importers, "hs_codes": analysis.hs_codes,
                 "candidates": [item["hs6"] for item in candidates],
                 "evaluated_date": state["reference"]["evaluated_date"],
                 "document_ids": [doc["id"] for doc in tariffs]})

    def answer_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("답변 생성 및 검증 중")
        gaps = [*(item["message"] for item in state["restrictions"]), *(state.get("gaps") or [])]
        answer = self.answer.generate(self.answer.build_prompt(
            state["question"], state["documents"], state.get("hs_candidates") or [], gaps,
            state.get("code_names") or {}, relations_of(state.get("graph"))))
        conditions = {"document_ids": [doc["id"] for doc in state["documents"]]}

        if answer.startswith(WITHHOLD_MARK):                             # 근거가 질문에 맞지 않는다고 판단한 경우
            reason = answer.removeprefix(WITHHOLD_MARK).strip()
            return ({"status": "WITHHELD", "withheld_reason": "LLM_WITHHELD",
                     "answer": f"{WITHHELD_ANSWER}\n\n{reason}"}, conditions)
        return {"answer": answer}, conditions

    def check_work(self, state: TradeState) -> tuple[dict, dict]:
        candidates = state.get("hs_candidates") or []
        problems = check_answer(state["answer"], state["question"], state["documents"], candidates)
        conditions = {"checks": "check_answer", "problems": len(problems)}

        if problems:                                                     # 통과하지 못한 답변은 반환하지 않는다
            logger.warning("응답 보류: %s\n보류한 답변:\n%s", problems, state["answer"])   # 원인 확인용 (화면에는 없음)
            return ({"status": "WITHHELD", "withheld_reason": "CHECK_FAILED", "problems": problems,
                     "answer": WITHHELD_ANSWER}, conditions)
        return ({"status": "ANSWERED", "notices": [*state["usage_notices"],
                                                   *build_notices(state["documents"], candidates, state["reference"]),
                                                   *graph_notices(state.get("graph"))]},
                conditions)
