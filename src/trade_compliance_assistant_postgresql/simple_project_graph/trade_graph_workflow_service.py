"""그래프 워크플로 Service: Supervisor 가 다음 작업을 정하는 LangGraph 입니다.

    START → input_guard ─→ supervisor ─┬→ search_worker      (품목·국가 확정, 정확 조회 + 하이브리드 검색)
                 │             ▲       ├→ graph_worker       (관계 탐색. 전략이 multihop 이면 여러 단계)
                 │             │       ├→ answer_generation
                 │             │       ├→ verification
                 │             └───────┘  작업이 끝나면 supervisor 로 돌아온다
                 │                     └→ output_guard → END (남은 작업이 없으면)
                 └→ END (위험하거나 무역과 무관한 질문)

TradeWorkflowService 를 상속해 검색·답변·검증·안전 검사 노드는 그대로 쓰고, 그래프 구성과 관계 탐색을 더합니다.
"""

from langgraph.graph import END, START, StateGraph

from .tracing import traced
from .trade_supervisor_service import TradeSupervisorService
from .trade_workflow_service import TradeState, TradeWorkflowService


class TradeGraphState(TradeState, total=False):
    strategy: str                                                    # 검색 전략 (hybrid, multihop)
    graph_paths: list[dict]                                          # 관계 경로
    next_action: str                                                 # Supervisor 가 정한 다음 작업
    decisions: list[dict]                                            # Supervisor 판단 기록


class TradeGraphWorkflowService(TradeWorkflowService):

    def __init__(self, supervisor: TradeSupervisorService, search, advanced, answer, verification, guard) -> None:
        super().__init__(search, advanced, answer, verification, guard)
        self.supervisor = supervisor

    # input_schema 를 꼭 지정한다: LangGraph 는 노드 함수의 타입 주석에 있는 키만 그 노드에 넘기는데,
    # 부모에게서 물려받은 노드의 주석은 TradeState 라 지정하지 않으면 graph_paths 가 전달되지 않는다.
    def build(self):
        builder = StateGraph(TradeGraphState)
        nodes = {"input_guard": self.input_guard_node, "supervisor": self.supervisor_node,
                 "search_worker": self.search_node, "graph_worker": self.graph_node,
                 "answer_generation": self.answer_node, "verification": self.verification_node,
                 "output_guard": self.output_guard_node}

        for name, node in nodes.items():
            builder.add_node(name, node, input_schema=TradeGraphState)
        builder.add_edge(START, "input_guard")
        builder.add_conditional_edges("input_guard", self.after_input_to_supervisor, ["supervisor", END])
        builder.add_conditional_edges("supervisor", self.after_supervisor,
                                      ["search_worker", "graph_worker", "answer_generation", "verification", "output_guard"])

        for worker in ("search_worker", "graph_worker", "answer_generation", "verification"):
            builder.add_edge(worker, "supervisor")
        builder.add_edge("output_guard", END)
        return builder.compile()

    # ---------------------------------------------------------------- Node
    def supervisor_node(self, state: TradeGraphState) -> dict:
        self.stage = "supervisor"
        return self.supervisor.decide(state)

    @traced("graph_worker", as_type="chain")
    def graph_node(self, state: TradeGraphState) -> dict:
        self.stage = "graph"
        return {**self.search.expand(state, multihop=state["strategy"] == "multihop"), "steps": ["graph_worker"]}

    def build_prompt(self, state: TradeGraphState) -> list:
        return self.answer.build_prompt(state["question"], state["documents"], state["gaps"], state.get("graph_paths"))

    # ---------------------------------------------------------------- 조건 분기
    def after_input_to_supervisor(self, state: TradeGraphState) -> str:
        return END if state.get("status") else "supervisor"

    def after_supervisor(self, state: TradeGraphState) -> str:
        return "output_guard" if state["next_action"] == "finish" else state["next_action"]
