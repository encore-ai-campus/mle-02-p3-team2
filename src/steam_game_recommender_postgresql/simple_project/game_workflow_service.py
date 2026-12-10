"""워크플로 Service: 질문 한 건의 실행 순서를 LangGraph StateGraph 로 정의합니다.

State 는 노드 사이에 넘기는 데이터, Node 는 Service 객체를 부르는 메서드, Edge 는 다음 단계 연결이다.

    START → input_guard ──(위험·게임과 무관)──→ END
                └→ search_worker ──(검색 전용·생성 전 보류)──→ output_guard → END
                       ▲   └→ answer_generation ──(검색 자료 차단)──→ output_guard
                       │           ▲      └→ verification ──(통과·보류)──→ output_guard
                       │           └──(답변 재생성)──────────┘ │
                       └──────────────(재검색)────────────────┘

일반 RAG 는 검색 전략이 하나라 Supervisor 없이 조건 분기만으로 순서를 정합니다.
객체는 요청마다 새로 만들므로 요청 사이에 상태가 섞이지 않습니다. GraphRAG 는 이 클래스를 상속해 그래프 구성을 바꿉니다.
"""

import logging                                                      # 단계별 실행 시간 기록
import operator                                                     # steps 목록을 이어 붙이는 reducer
from time import perf_counter                                       # 단계별 실행 시간 측정
from typing import Annotated, TypedDict                             # State 정의

from langgraph.graph import END, START, StateGraph                  # LangGraph 공식 API

from .advanced_search_service import AdvancedSearchService          # 고급 RAG 검색
from .game_answer_service import GameAnswerService                  # 프롬프트와 답변
from .game_guard_service import GameGuardService                    # 안전성 검사
from .game_search_service import GameSearchService                  # 기본 검색
from .game_verification_service import GameVerificationService      # 답변 검증
from .tracing import traced                                         # Observation 기록

logger = logging.getLogger(__name__)                                # 단계 로그


class RecommendState(TypedDict, total=False):
    question: str                                                   # 사용자 질문
    search_only: bool                                               # True 면 답변 생성 없이 종료
    technique: str                                                  # 고급 RAG 기법. 없으면 기본 검색
    advanced: dict                                                  # 고급 RAG 실행 기록
    vector: list[float]                                             # 질문 임베딩 벡터
    rankings: dict[str, list[dict]]                                 # 검색 방식별 게임 순위
    ranked_games: list[dict]                                        # 최종 게임
    reranking_skipped: bool                                         # 재순위화를 생략하고 기존 순위를 썼는지
    answer: str                                                     # 검증을 통과한 답변 또는 안내 문구
    grounds: str                                                    # 답변 생성에 쓴 근거와 질문 (검증 입력)
    status: str                                                     # ANSWERED, WITHHELD, BLOCKED
    blocked_reason: str                                             # BLOCKED 사유
    withheld_reason: str                                            # 검색 단계 이전·도중에 보류한 사유
    verification: dict                                              # 검증 결과
    recovery: str                                                   # 복구 방법 (research, regenerate). 값이 있으면 더 복구하지 않는다
    steps: Annotated[list[str], operator.add]                       # 실행한 노드 이름 (실행 순서 표시용)


class GameWorkflowService:

    def __init__(self, search: GameSearchService, advanced: AdvancedSearchService, answer: GameAnswerService,
                 verification: GameVerificationService, guard: GameGuardService) -> None:
        self.search = search
        self.advanced = advanced
        self.answer = answer
        self.verification = verification
        self.guard = guard
        self.stage = "input_guard"                                  # 실패 로그에 남길 현재 단계

    # 질문 한 건을 실행하고 최종 State 를 반환
    def run(self, question: str, search_only: bool = False, technique: str | None = None) -> dict:
        return self.build().invoke({"question": question, "search_only": search_only, "technique": technique})

    # ==============================================================
    # Node 등록과 Edge 연결 (고정 연결은 add_edge, 조건 분기는 add_conditional_edges)
    # ==============================================================
    def build(self):
        builder = StateGraph(RecommendState)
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
    def input_guard_node(self, state: RecommendState) -> dict:
        self.stage = "input_guard"
        return {**self.guard.check_input(state["question"]), "steps": ["input_guard"]}

    # 검색: 기본 검색, 고급 RAG 검색, 검증 후의 재검색 중 하나
    @traced("search_worker", as_type="chain")
    def search_node(self, state: RecommendState) -> dict:
        self.stage = "search"
        started = perf_counter()

        if state.get("recovery") == "research":
            update = self.search.research(state["question"], state["rankings"])
        elif state.get("technique"):
            update = self.advanced.run(state["technique"], state["question"], state["search_only"])
        else:
            update = self.search.retrieve(state["question"])
        logger.info("검색: %.3fs", perf_counter() - started)
        return {**update, "steps": ["search_worker"]}

    # 답변 생성: 검색 자료를 검사한 뒤 생성. 재생성이면 검증에서 발견한 문제를 알려준다.
    def answer_node(self, state: RecommendState) -> dict:
        self.stage = "answer"
        started = perf_counter()
        messages = self.answer.build_prompt(state["question"], state["ranked_games"], state.get("evidence"))
        grounds = messages[1].content                               # 검증에 넘길 근거와 질문

        if state.get("recovery") != "regenerate":                   # 재생성은 이미 검사한 자료를 다시 쓴다
            blocked = self.guard.check_documents(grounds)

            if blocked:
                return {**blocked, "grounds": grounds, "steps": ["answer_generation"]}

        if state.get("recovery"):
            messages = self.answer.add_feedback(messages, state["verification"]["problems"])
        answer = self.answer.generate(messages)
        logger.info("답변 생성: %.3fs", perf_counter() - started)
        return {"answer": answer, "grounds": grounds, "steps": ["answer_generation"]}

    def verification_node(self, state: RecommendState) -> dict:
        self.stage = "verification"
        return {**self.verification.review(state), "steps": ["verification"]}

    # 답변 검사는 근거 검증을 통과한 답변만 한다 (보낼 답변이 없으면 지나간다)
    def output_guard_node(self, state: RecommendState) -> dict:

        if state.get("status") != "ANSWERED":
            return {"steps": ["output_guard"]}
        self.stage = "output_guard"
        return {**self.guard.check_output(state["question"], state["answer"]), "steps": ["output_guard"]}

    # ---------------------------------------------------------------- 조건 분기
    def after_input(self, state: RecommendState) -> str:
        return END if state.get("status") else "search_worker"

    def after_search(self, state: RecommendState) -> str:
        return "output_guard" if state["search_only"] or state.get("status") else "answer_generation"

    def after_answer(self, state: RecommendState) -> str:
        return "output_guard" if state.get("status") else "verification"

    # 상태가 정해지지 않았으면 복구: 근거를 비웠으면 재검색, 답변만 비웠으면 재생성
    def after_verification(self, state: RecommendState) -> str:

        if state.get("status"):
            return "output_guard"
        return "search_worker" if state.get("ranked_games") is None else "answer_generation"
