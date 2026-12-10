"""그래프 워크플로 Service: Supervisor 가 다음 작업을 정하는 LangGraph 입니다.

    START → input_guard ─→ supervisor ─┬→ search_worker      (전략에 따라 Multi-hop)
                 │             ▲       ├→ graph_worker       (최종 게임의 개념 근거)
                 │             │       ├→ answer_generation
                 │             │       ├→ verification
                 │             └───────┘  작업이 끝나면 supervisor 로 돌아온다
                 │                     └→ output_guard → END (남은 작업이 없으면)
                 └→ END (위험하거나 게임과 무관한 질문)

GameWorkflowService 를 상속해 답변·검증·안전 검사 노드는 그대로 쓰고, 그래프 구성과 검색 노드를 바꿉니다.
"""

from langgraph.graph import END, START, StateGraph                          # LangGraph 공식 API

from .game_supervisor_service import GameSupervisorService                  # 다음 작업 결정
from .game_workflow_service import GameWorkflowService, RecommendState      # 부모 클래스와 공통 State
from .tracing import traced                                                 # Observation 기록


class GraphRecommendState(RecommendState, total=False):
    strategy: str                                                           # 검색 전략 (hybrid, multihop)
    evidence: dict                                                          # 게임 ID -> 개념 근거
    next_action: str                                                        # Supervisor 가 정한 다음 작업
    decisions: list[dict]                                                   # Supervisor 판단 기록


class GameGraphWorkflowService(GameWorkflowService):

    def __init__(self, supervisor: GameSupervisorService, search, advanced, answer, verification, guard) -> None:
        super().__init__(search, advanced, answer, verification, guard)
        self.supervisor = supervisor

    # ==============================================================
    # Node 등록과 Edge 연결
    # input_schema 를 꼭 지정한다: LangGraph 는 노드 함수의 타입 주석에 있는 키만 그 노드에 넘기는데,
    # 부모에게서 물려받은 노드의 주석은 RecommendState 라 지정하지 않으면 evidence 가 전달되지 않는다.
    # ==============================================================
    def build(self):
        builder = StateGraph(GraphRecommendState)
        nodes = {"input_guard": self.input_guard_node, "supervisor": self.supervisor_node,
                 "search_worker": self.graph_search_node, "graph_worker": self.evidence_node,
                 "answer_generation": self.answer_node, "verification": self.verification_node,
                 "output_guard": self.output_guard_node}

        for name, node in nodes.items():
            builder.add_node(name, node, input_schema=GraphRecommendState)
        builder.add_edge(START, "input_guard")
        builder.add_conditional_edges("input_guard", self.after_input_to_supervisor, ["supervisor", END])
        builder.add_conditional_edges("supervisor", self.after_supervisor,
                                      ["search_worker", "graph_worker", "answer_generation", "verification", "output_guard"])

        for worker in ("search_worker", "graph_worker", "answer_generation", "verification"):
            builder.add_edge(worker, "supervisor")
        builder.add_edge("output_guard", END)
        return builder.compile()

    # ---------------------------------------------------------------- Node
    def supervisor_node(self, state: GraphRecommendState) -> dict:
        self.stage = "supervisor"
        return self.supervisor.decide(state)

    # Supervisor 가 고른 전략을 검색 Service 에 알려주고 부모의 검색 노드를 실행
    def graph_search_node(self, state: GraphRecommendState) -> dict:
        self.search.strategy = state["strategy"]
        return self.search_node(state)

    @traced("graph_worker", as_type="chain")
    def evidence_node(self, state: GraphRecommendState) -> dict:
        self.stage = "evidence"
        evidence = self.search.load_evidence(state["vector"], state["ranked_games"])
        return {"evidence": evidence, "steps": ["graph_worker"]}

    # ---------------------------------------------------------------- 조건 분기
    def after_input_to_supervisor(self, state: GraphRecommendState) -> str:
        return END if state.get("status") else "supervisor"

    def after_supervisor(self, state: GraphRecommendState) -> str:
        return "output_guard" if state["next_action"] == "finish" else state["next_action"]
