"""워크플로 Service: 질문 한 건의 실행 순서를 LangGraph StateGraph 로 정의합니다.

    START → input_guard ──(위험·무역과 무관)──→ END
                └→ search_worker ──(검색 전용·근거 없음)──→ output_guard → END
                       ▲   └→ answer_generation ──(검색 자료 차단)──→ output_guard
                       │           ▲      └→ verification ──(통과·보류)──→ output_guard
                       │           └──(답변 재생성)──────────┘ │
                       └──────────────(재검색)────────────────┘

일반 RAG 는 검색 전략이 하나라 Supervisor 없이 조건 분기만으로 순서를 정합니다.
객체는 요청마다 새로 만들므로 요청 사이에 상태가 섞이지 않습니다. GraphRAG 는 이 클래스를 상속해 그래프 구성을 바꿉니다.

이 파일은 simple_project 와 simple_project_graph 에서 내용이 같다.
"""

import logging
import operator                                                     # steps 목록을 이어 붙이는 reducer
from time import perf_counter
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .advanced_search_service import AdvancedSearchService
from .tracing import traced
from .trade_answer_service import WITHHELD_ANSWER, TradeAnswerService, build_notices
from .trade_guard_service import TradeGuardService
from .trade_search_service import TradeSearchService
from .trade_verification_service import TradeVerificationService

logger = logging.getLogger(__name__)


class TradeState(TypedDict, total=False):
    question: str
    search_only: bool                                               # True 면 답변 생성 없이 종료
    technique: str                                                  # 고급 RAG 기법. 없으면 기본 검색
    advanced: dict                                                  # 고급 RAG 실행 기록
    analysis: dict                                                  # 질문 분석 결과
    hs_codes: list[str]                                             # 조회한 HS 6자리
    hs_source: str                                                  # question(질문에 적힘) / product_name(품명으로 추정)
    documents: list[dict]                                           # 근거 문서
    gaps: list[str]                                                 # 자료가 없어 확인하지 못한 것
    rankings: dict[str, list[str]]                                  # 검색 방식별 문서 ID 순위
    reranking_skipped: bool
    vector_used: bool
    answer: str                                                     # 검증을 통과한 답변 또는 안내 문구
    grounds: str                                                    # 답변 생성에 쓴 근거와 질문 (검증 입력)
    status: str                                                     # ANSWERED, WITHHELD, BLOCKED
    blocked_reason: str
    withheld_reason: str
    verification: dict
    recovery: str                                                   # research 또는 regenerate. 값이 있으면 더 복구하지 않는다
    notices: list[str]                                              # 반드시 알려야 하는 적용 조건
    steps: Annotated[list[str], operator.add]                       # 실행한 노드 이름


class TradeWorkflowService:

    def __init__(self, search: TradeSearchService, advanced: AdvancedSearchService, answer: TradeAnswerService,
                 verification: TradeVerificationService, guard: TradeGuardService) -> None:
        self.search = search
        self.advanced = advanced
        self.answer = answer
        self.verification = verification
        self.guard = guard
        self.stage = "input_guard"                                  # 실패 로그에 남길 현재 단계

    def run(self, question: str, search_only: bool = False, technique: str | None = None) -> dict:
        return self.build().invoke({"question": question, "search_only": search_only, "technique": technique})

    def build(self):
        builder = StateGraph(TradeState)
        builder.add_node("input_guard", self.input_guard_node)
        builder.add_node("search_worker", self.search_node)
        builder.add_node("answer_generation", self.answer_node)
        builder.add_node("verification", self.verification_node)
        builder.add_node("output_guard", self.output_guard_node)
        builder.add_edge(START, "input_guard")
        builder.add_conditional_edges("input_guard", self.after_input, ["search_worker", END])
        builder.add_conditional_edges("search_worker", self.after_search, ["answer_generation", "output_guard"])
        builder.add_conditional_edges("answer_generation", self.after_answer, ["verification", "output_guard"])
        builder.add_conditional_edges("verification", self.after_verification,
                                      ["search_worker", "answer_generation", "output_guard"])
        builder.add_edge("output_guard", END)
        return builder.compile()

    # ---------------------------------------------------------------- Node: 바꾼 State 값만 반환한다
    def input_guard_node(self, state: TradeState) -> dict:
        self.stage = "input_guard"
        return {**self.guard.check_input(state["question"]), "steps": ["input_guard"]}

    # 검색: 기본 검색, 고급 RAG 검색, 검증 후의 재검색 중 하나. 근거가 없으면 답변을 만들지 않고 보류한다.
    @traced("search_worker", as_type="chain")
    def search_node(self, state: TradeState) -> dict:
        self.stage = "search"
        started = perf_counter()

        if state.get("recovery") == "research":
            update = self.search.retrieve(state["question"], wider=True)
        elif state.get("technique"):
            update = self.advanced.run(state["technique"], state["question"])
        else:
            update = self.search.retrieve(state["question"])
        logger.info("검색: %.3fs 근거 %d건", perf_counter() - started, len(update["documents"]))

        if not update["documents"] and not state["search_only"]:
            answer = "\n".join([WITHHELD_ANSWER, *(f"- {gap}" for gap in update["gaps"])])
            update |= {"status": "WITHHELD", "withheld_reason": "insufficient_evidence", "answer": answer}
        return {**update, "steps": ["search_worker"]}

    # 답변 생성: 검색 자료를 검사한 뒤 생성. 재생성이면 검증에서 발견한 문제를 알려준다.
    def answer_node(self, state: TradeState) -> dict:
        self.stage = "answer"
        started = perf_counter()
        messages = self.build_prompt(state)
        grounds = messages[1].content

        if state.get("recovery") != "regenerate":                   # 재생성은 이미 검사한 자료를 다시 쓴다
            blocked = self.guard.check_documents(grounds)

            if blocked:
                return {**blocked, "grounds": grounds, "steps": ["answer_generation"]}

        if state.get("recovery"):
            messages = self.answer.add_feedback(messages, state["verification"]["problems"])
        answer = self.answer.generate(messages)
        logger.info("답변 생성: %.3fs", perf_counter() - started)
        return {"answer": answer, "grounds": grounds, "steps": ["answer_generation"]}

    # GraphRAG 는 관계 경로를 더하도록 이 메서드만 바꾼다
    def build_prompt(self, state: TradeState) -> list:
        return self.answer.build_prompt(state["question"], state["documents"], state["gaps"])

    def verification_node(self, state: TradeState) -> dict:
        self.stage = "verification"
        return {**self.verification.review(state), "steps": ["verification"]}

    # 답변 검사는 근거 검증을 통과한 답변만 한다. 통과하면 적용 조건 안내를 붙인다.
    def output_guard_node(self, state: TradeState) -> dict:

        if state.get("status") != "ANSWERED":
            return {"steps": ["output_guard"]}
        self.stage = "output_guard"
        blocked = self.guard.check_output(state["question"], state["answer"])
        notices = [] if blocked else build_notices(state["documents"], state["hs_codes"], state["hs_source"])
        return {**blocked, "notices": notices, "steps": ["output_guard"]}

    # ---------------------------------------------------------------- 조건 분기
    def after_input(self, state: TradeState) -> str:
        return END if state.get("status") else "search_worker"

    def after_search(self, state: TradeState) -> str:
        return "output_guard" if state["search_only"] or state.get("status") else "answer_generation"

    def after_answer(self, state: TradeState) -> str:
        return "output_guard" if state.get("status") else "verification"

    # 상태가 정해지지 않았으면 복구: 근거를 비웠으면 재검색, 답변만 비웠으면 재생성
    def after_verification(self, state: TradeState) -> str:

        if state.get("status"):
            return "output_guard"
        return "search_worker" if state.get("documents") is None else "answer_generation"
