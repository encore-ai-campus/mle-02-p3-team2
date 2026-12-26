"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → supervisor ⇄ planner / retrieval_agent / rule_agent / data_agent / answer_agent / code_check
                 └──(종료)──→ END
질문에 따라 거치는 Agent 가 다릅니다. 검색·SQL·답변·검사 로직은 각 Service 에 있고 여기서는 순서만 정합니다.
어떤 Agent 가 왜 실행됐고 무슨 조건으로 찾았는지는 agent_log 와 로그에 남습니다.
(실행한 SQL 과 바인드 값은 logs/trade_compliance_assistant/simple/<날짜>/sql.log)
"""

import logging                                                                                                            # Agent 배정과 처리 시간 로그
from time import perf_counter                                                                                             # Agent 한 번의 경과 시간 측정

from langgraph.graph import END, START, StateGraph                                                                        # StateGraph와 그래프의 시작·종료 표식
from langgraph.graph.state import CompiledStateGraph                                                                      # StateGraph.compile() 이 반환하는 실행 가능한 그래프

from . import trade_supervisor_service as supervisor                                                                      # 다음 Agent를 고르는 규칙 기반 Supervisor
from ..config import FUSED_TOP_K, HS_NAME_TOP_K, RULE_NOTE_BUDGET, RULE_NOTE_UNITS, SEARCH_TOP_K                          # 검색 순위·품명 검색·규정 문서 상한
from .question_analysis_service import QuestionAnalysis                                                                   # State의 분석 dict를 다시 해석할 Pydantic 모델
from .trade_classification_service import check_stance_wording, judge                                                     # 판단 유형과 확정 상태
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, WITHHOLD_MARK, TradeAnswerService,
                                   build_notices, check_answer)                                                           # 답변 생성과 코드 검사, 보류·안내 문구 구성
from .trade_planner_service import TradePlannerService                                                                    # 질문 분석과 조회 계획 수립
from .trade_evidence_grade_service import ADVANCE_RULING, GRADE_LABELS, GRADE_NOTES, answer_badge, branch_points, grade_candidates  # 근거 등급·갈림 지점·사전심사 안내
from .trade_rule_navigation_service import RuleNavigator, question_with_facts, tidy_choices, with_said                    # 규정 단계(류 → 주 → 호)와 사용자 답 붙이기
from .trade_search_service import TradeSearchService, drop_contradicted                                                          # 정책을 적용한 문서 검색과 관세율 조회
from .trade_classification_stage_service import ClassificationStageService, SixStep, StageResult, finish_case, national_picks  # 분류 단계 전환과 완료 판단
from ..tracing import traced
from .trade_followup_service import (answer_follow_up, follow_context, follow_questions, is_follow_up, needs_new_tree, new_tree_note, only_asks,
                                      remember_answer)
from .trade_candidate_tree_service import (TreeRuleNavigator, keep_goods, apply_picks, apply_selection, ask_review, build_nodes, candidate_rows,
                                           checked_review, closer_checker, checked_tree, is_asking, review_content, review_rows, similar_cases, description_reference, with_details)
from .trade_classification_stage_service import StageJudge, evidence_codes
from .trade_rule_navigation_service import WHOLE_KINDS, fact_source
from ..config import RULE_MAX_FOLLOWUPS
from ..detail_log import write
from ..model.agent_state_model import (AgentConditions, AgentLogEntry, AgentNode, AgentWork, DataRestriction, ProgressCallback,
                                        SearchPlan, SupervisorUpdate, TradeState)                                         # Agent 공유 자료형. TradeState 는 Supervisor 와 순환하지 않도록 model 에 둔다
from ..model.evidence_model import CaseDocument, EvidenceDocument, TariffDocument                                         # 근거 문서 자료형
from ..model.search_model import HsCandidate                                                                              # 구성품별 HS 후보 자료형
from ..model.rule_model import ChoiceAnswers, RulePath                                                                    # 사용자 답과 규정 단계 결과
from ..model.evidence_model import RuleDocument                                                                           # 규정 단계가 덧붙이는 류의 주 문서

logger = logging.getLogger(__name__)                                                                                      # Agent 배정·시간 및 검증 실패를 기록하는 현재 모듈 로거
MISSING_DECISION = "고시 연번 {} 결정은 원문을 근거로 가져오지 못해 내용을 확인하지 못했습니다."                        # 연번을 적은 질문의 근거 부족 안내


def missing_decision_notice(entry_numbers: list[int], documents: list) -> str | None:
    shown = {doc["decision"]["entry_no"] for doc in documents if doc["kind"] == "case"}                                  # 근거로 가져온 결정 연번
    missing = [str(number) for number in dict.fromkeys(entry_numbers) if number not in shown]                              # 중복 없이 빠진 연번
    return MISSING_DECISION.format(", ".join(missing)) if missing else None


# ==============================================================
# 진행 표시가 필요 없는 호출(CLI·평가)의 기본 진행 콜백: 받은 단계 문구를 버린다
# 화면은 Controller 호출 때 상태 표시줄을 갱신하는 함수를 대신 넘긴다.
# ==============================================================
def ignore_progress(step: str) -> None:
    return None


# ==============================================================
# 규정 단계를 쓴 답변에 붙이는 안내: 근거 등급 배지와 사전심사 안내 (모델 문장에 맡기지 않음)
# ==============================================================
def rule_notices(state: TradeState) -> list[str]:
    if not state.get("rule_path"):                                                                                        # 규정 단계를 쓰지 않은 실행은 기존 안내만
        return []
    badge: str = state.get("badge") or "보류"                                                                               # 답변 전체 근거 등급
    return [f"근거 등급: {GRADE_LABELS[badge]} · {GRADE_NOTES[badge]}", ADVANCE_RULING]                                       # 배지와 사전심사 안내


# ==============================================================
# Controller에서 받은 Planner·검색·답변 Service를 상태 그래프로 실행
# ==============================================================
class TradeWorkflowService:

                                                                                                                          # ==============================================================
                                                                                                                          # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
                                                                                                                          # ==============================================================
    planner: TradePlannerService                                                                                          # 질문 분석과 검색·정형 조회 계획 생성
    search: TradeSearchService                                                                                            # 자료 사용 정책을 적용해 검색 근거와 관세율 조회
    answer: TradeAnswerService                                                                                            # 제공된 근거로 모델의 답변을 생성

                                                                                                                          # ==============================================================
                                                                                                                          # 요청에 쓰는 Service와 진행 콜백을 받아 Workflow 객체에 보관
                                                                                                                          # ==============================================================
    def __init__(self, planner: TradePlannerService, search: TradeSearchService, answer: TradeAnswerService,
                 progress: ProgressCallback = ignore_progress) -> None:
        self.planner = planner                                                                                            # 질문을 분석하고 필요한 작업을 계획할 객체
        self.search = search                                                                                              # 정책·검색 대상·SQL 접근을 요청 단위로 관리할 객체
        self.answer = answer                                                                                              # 근거를 프롬프트로 만들어 답변을 생성할 객체
        self.progress = progress                                                                                          # 호출자가 전달한 진행 알림 함수를 보관해 각 업무 단계에서 화면에 전달

                                                                                                                          # ==============================================================
                                                                                                                          # 질문과 검색 전용 플래그를 시작 상태로 넣고 최종 State 반환
                                                                                                                          # ==============================================================
    def run(self, question: str, search_only: bool = False, choices: ChoiceAnswers | None = None) -> TradeState:
        if choices and choices.get("said"):                                                                               # 입력창에 직접 쓴 말이 있으면 사실·질문·모름으로 나눔 (모델 1번)
            choices = with_said(self.planner.client, choices)
        choices = tidy_choices(choices) if choices else {}
        chosen_tree: dict = (choices.get("case") or {}).get("tree") or {}
        self.tree_submit = bool(chosen_tree.get("selected"))
        self.known_analysis = chosen_tree.get("analysis") if self.tree_submit else None
        self.tree_path = None

        if choices:                                                                                                       # 이어서 답하는 차례면 무엇이 붙었는지 한 줄 (PC 로그로 입력창 말 나누기가 돌았는지 확인)
            logger.info("이어서 답하기: 쌓인 사실 %d · 이번 차례 사실 %d · 물은 것 %d · 모르는 것 %d · 류 맞다 %d · 류 아니다 %d",
                        len(choices["facts"]), len(choices.get("turn_facts") or []), len(choices.get("turn_questions") or []),
                        len(choices.get("turn_unknowns") or []), len(choices["confirmed_chapters"]), len(choices["rejected_chapters"]))
        asked: str = question_with_facts(question, choices)                                                               # 사용자가 답한 사실은 질문 뒤에 붙여 질문에 적힌 사실로 읽힘
        state: TradeState = self.build().invoke({"question": asked, "search_only": search_only, "choices": choices})  # 질문 하나를 끝까지 실행

        case: dict | None = state.get("classification")
        if is_asking(case) and state.get("status") == "ANSWERED":
            return state | {"badge": "보류", "notices": state.get("usage_notices", [])}
        if ((case or {}).get("tree") or {}).get("review") and state.get("status") == "ANSWERED":
            if any(row["verdict"] != "맞음" for row in case["tree"]["review"]):
                state["badge"] = "보류"
            state["notices"] = [*state["usage_notices"],
                                *build_notices(state["documents"], state.get("hs_candidates") or [], state["reference"]),
                                *rule_notices(state)]
        if state.get("classification") and state.get("status") != "SEARCH_ONLY":
            state["classification"] = finish_case(state["classification"], state.get("status") == "ANSWERED", state.get("hs_candidates"))
        return state

                                                                                                                          # ==============================================================
                                                                                                                          # 업무 노드와 노드를 잇는 Edge를 선언하고 실행 가능한 그래프로 컴파일
                                                                                                                          # START에서는 Supervisor가 먼저 계획 여부를 확인하고 각 Agent 뒤에는 Supervisor로 돌아온다.
                                                                                                                          # 조건부 Edge에는 상태에서 next_agent를 꺼내는 lambda와 이름별 목적지 표를 넘긴다.
                                                                                                                          # region 업무 노드와 노드를 잇는 Edge를 선언하고 실행 가능한 그래프로 컴파일
                                                                                                                          # finish는 업무 노드가 아니라 예약 종료점 END로 바뀌며 다음 Agent 없이 최종 State가 반환된다.
                                                                                                                          # endregion
                                                                                                                          # ==============================================================
    def build(self) -> CompiledStateGraph:
        builder: StateGraph = StateGraph(TradeState)                                                                      # 노드들이 읽고 쓸 State 스키마를 지정
        builder.add_node("supervisor", self.supervisor_node)                                                              # 다음 Agent와 종료 여부를 결정하는 공통 Supervisor 노드 등록
        agents: dict[str, AgentWork] = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work,                # Supervisor가 고를 수 있는 업무 단계와 실행 메서드 대응표
                                        "rule_agent": self.rule_work, "data_agent": self.data_work,
                                        "answer_agent": self.answer_work, "code_check": self.check_work}

        for name, work in agents.items():                                                                                 # 선언된 Agent별로 실행 래퍼와 왕복 Edge를 같은 방식으로 등록
            builder.add_node(name, self.agent_node(name, work))                                                           # 이름·업무 함수·추적 처리를 결합한 Node를 등록
            builder.add_edge(name, "supervisor")                                                                          # 각 Agent가 반환한 State 갱신을 Supervisor가 다시 평가
        builder.add_edge(START, "supervisor")                                                                             # 입력 State는 첫 단계부터 배정 규칙을 통과
        builder.add_conditional_edges("supervisor", lambda state: state["next_agent"],                                    # lambda가 State에서 다음 목적지 이름을 선택
                                      {**{name: name for name in agents}, "finish": END})                                 # Agent 이름은 해당 노드에, finish는 LangGraph 종료점에 연결
        return builder.compile()                                                                                          # 선언한 그래프를 invoke할 수 있게 변환

                                                                                                                          # ==============================================================
                                                                                                                          # 업무 함수와 노드 이름을 기억하는 실행 함수를 등록용으로 생성
                                                                                                                          # 입력은 Agent 이름과 State를 받아 갱신값·추적 조건을 만드는 함수다.
                                                                                                                          # 등록 시점에는 함수를 돌려주고, 그래프가 노드를 실행할 때 중첩 run을 호출한다.
                                                                                                                          # region 업무 함수와 노드 이름을 기억하는 실행 함수를 등록용으로 생성
                                                                                                                          # 클로저의 name과 work는 바깥 호출이 끝난 뒤에도 유지되어 같은 래퍼로 여러 Agent를 등록할 수 있다.
                                                                                                                          # endregion
                                                                                                                          # ==============================================================
    def agent_node(self, name: str, work: AgentWork) -> AgentNode:

                                                                                                                          # ==============================================================
                                                                                                                          # 업무 결과의 상태 갱신에 배정 이유·조건·경과 시간을 추가
                                                                                                                          # ==============================================================
        @traced(name, as_type="agent")
        def run(state: TradeState) -> TradeState:
            started = perf_counter()                                                                                      # Agent 실행 직전 경과 시간 측정 시작
            update, conditions = work(state)                                                                              # 튜플 언패킹으로 State 갱신과 추적 전용 조건을 구분
            entry: AgentLogEntry = {"agent": name, "reason": state["route_reason"], "conditions": conditions,             # 실행 경로와 라우팅 이유 및 Agent별 추적 조건 구성
                                    "seconds": round(perf_counter() - started, 3)}
            logger.info("Agent %s: %.3fs %s", name, entry["seconds"], conditions)                                         # 요청 로그에 Agent별 경과 시간과 수행 조건 기록
            return {**update, "agent_log": [entry]}                                                                       # 업무 변경값을 펼치고 Reducer에 넘길 로그 한 건을 추가

        return run                                                                                                        # 실행 결과 대신 클로저 함수 자체를 반환

                                                                                                                          # ==============================================================
                                                                                                                          # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
                                                                                                                          # ==============================================================
    @traced("supervisor", as_type="agent")
    def supervisor_node(self, state: TradeState) -> TradeState:
        update: SupervisorUpdate = supervisor.decide(state)                                                               # 외부 호출 없이 현재 상태로 다음 행동을 결정

        if update.pop("assemble", False) and "documents" not in state:                                                    # 내부 조립 플래그를 제거한 뒤 최초 한 번만 문서 묶음을 생성
            update |= self.assemble(state)                                                                                # 수집한 근거·안내를 이번 노드의 State 갱신값에 합침

        if update.get("withheld_reason"):                                                                                 # Supervisor가 중단 사유를 결정한 경우 최종 안내 답변도 조립
            update["answer"] = self.closing_answer({**state, **update})                                                   # 이전 State를 복사하고 바로 정한 종료 정보를 우선해 안내 생성
        logger.info("Supervisor: next=%s (%s)", update["next_agent"], update["route_reason"])                             # 선택한 목적지와 업무 이유를 단계 로그에 남김
        return update                                                                                                     # State 변경값만 반환해 LangGraph가 기존 State와 병합

                                                                                                                          # ==============================================================
                                                                                                                          # 사례·규정·관세율 근거와 이용 조건 및 조회 제한을 묶음
                                                                                                                          # ==============================================================
    def assemble(self, state: TradeState) -> TradeState:

                                                                                                                          # --------------------------------------------------------------
                                                                                                                          # 목록의 원소를 펼쳐 사례·규정과 관세율 근거를 한 목록으로 조립
                                                                                                                          # 아직 수집하지 않은 None과 수집 후 빈 목록은 이 조립 단계에서 모두 빈 입력으로 취급
                                                                                                                          # --------------------------------------------------------------
        documents: list[EvidenceDocument] = [*(state.get("evidence") or []), *(state.get("tariffs") or [])]               # 검색 원문과 SQL 관세 근거를 같은 답변 근거 목록으로 합침
        notices: list[str] = self.search.policy.usage_notices(documents)                                                  # 최종 답변에 들어갈 실제 출처별 이용 조건을 구성

        if state.get("hs_candidates") or state.get("code_names"):                                                         # HS 후보나 품명 결과를 사용했을 때만 품명 판본 안내 확인
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])                                  # 검색에 사용한 HS 품명 판본이 요청 기준일을 벗어났는지 고지 추가
        return {"documents": documents, "usage_notices": notices,                                                         # 답변·검증 Agent가 공통으로 사용할 근거와 안내를 State에 기록
                "restrictions": [*state["restrictions"], *(state.get("restricted_data") or [])]}                          # 계획 단계와 검색 단계의 정책 제한 사유를 하나의 목록으로 결합

                                                                                                                          # ==============================================================
                                                                                                                          # 보류 사유에 맞는 안내 첫 문장과 제한·누락 목록을 한 문자열로 조립
                                                                                                                          # ==============================================================
    def closing_answer(self, state: TradeState) -> str:
        messages: list[str] = [item["message"] for item in state.get("restrictions") or []]                               # 정책 제한 객체에서 사용자에게 표시할 문장만 추출
        head = POLICY_WITHHELD_ANSWER if messages else WITHHELD_ANSWER                                                    # 제한이 있으면 정책 보류 문구를, 없으면 일반 보류 문구를 선택
        return "\n".join([head, *(f"- {text}" for text in [*messages, *(state.get("gaps") or [])])])                      # 제한 사유와 검색 누락을 글머리표로 붙여 종료 안내 생성

                                                                                                                          # ==============================================================
                                                                                                                          # Agent 별 작업. (State 갱신, 추적용 실행 조건) 을 돌려준다
                                                                                                                          # ==============================================================
    def plan_work(self, state: TradeState) -> tuple[TradeState, AgentConditions]:
        self.progress("질문 분석 중")                                                                                          # 화면에 분석 단계 진행 상황을 알림
        planned: TradeState = self.planner.plan(state["question"], *((self.known_analysis,) if self.known_analysis else ()))                                                        # Planner가 질문에서 분석·검색 계획·기준일을 만들도록 위임
        planned = {**planned, "analysis": keep_goods(planned["analysis"], state.get("choices"))}  # 다시 찾기에서는 앞 트리의 물품 이름을 유지
        return planned, {"analysis": planned["analysis"], "plan": planned["plan"],                                        # 첫 반환값은 State 갱신, 둘째는 Agent 실행 추적 조건
                         "evaluated_date": planned["reference"]["evaluated_date"]}

                                                                                                                          # ==============================================================
                                                                                                                          # 분석된 검색 문장으로 결정 사례·해석 규정을 찾고 검색 조건을 기록
                                                                                                                          # ==============================================================
    def retrieval_work(self, state: TradeState) -> tuple[TradeState, AgentConditions]:
        self.progress("관세청 품목분류 고시 검색 중")                                                                                 # 공식 분류 사례 검색 단계를 UI에 알림
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # 분석 dict의 키를 이름 있는 인자로 펼쳐 검증된 모델로 복원
        found: TradeState = self.search.find_evidence(state["question"], analysis)                                        # 정규화된 질문 분석을 검색 Service에 전달해 원문 근거 취득

        if notice := missing_decision_notice(analysis.entry_numbers, found["evidence"]):
            found["gaps"] = [notice]
        return found, {"search_query": analysis.search_query, "vector_top_k": SEARCH_TOP_K,                               # 검색 결과와 사용한 쿼리·순위 제한·문서 ID를 추적에 반환
                       "keyword_top_k": SEARCH_TOP_K, "fused_top_k": FUSED_TOP_K,
                       "document_ids": [doc["id"] for doc in found["evidence"]]}

                                                                                                                          # ==============================================================
                                                                                                                          # 규정 단계: 류 → 부·류의 주 → 호로 후보 호를 좁히고 갈림 질문을 만든 뒤
                                                                                                                          # 그 호 아래 번호와 사례 결정 번호에서 HS 후보를 고르고 근거 등급을 붙인다.
                                                                                                                          # 결정사례는 후보를 만드는 뼈대가 아니라 있으면 붙이는 근거다.
                                                                                                                          # ==============================================================
    def rule_work(self, state: TradeState) -> tuple[TradeState, AgentConditions]:
        self.progress("관세율표 규정(류 → 주 → 호) 확인 중")                                                                          # 규정 단계 진행 표시
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # 분석 dict를 검증된 모델로 복원
        evidence: list = state.get("evidence") or []                                                                      # 근거 검색 결과(사례·규정)
        cases: list[CaseDocument] = [doc for doc in evidence if doc["kind"] == "case"]                                    # 후보 풀에 붙일 결정 사례
        corpus = self.search.corpus
        navigator: RuleNavigator = self.navigator(state, analysis)
        if (update := self.tree_work(state, analysis, navigator)) is not None:
            return update, {"tree": True, "candidates": [item["hs6"] for item in update.get("hs_candidates") or []]}
        path: RulePath = self.tree_path or navigator.navigate(state["question"], analysis, state.get("choices"))
        self.progress("품목번호 후보 확인 중")                                                                                     # 후보 선택 단계 진행 표시
        judgment = judge(analysis)                                                                                        # 확정 상태(등급 판정에 씀)
        choices: ChoiceAnswers = state.get("choices") or {}
        as_of: str | None = (state.get("reference") or {}).get("evaluated_date")

        # 소호 고르기: 규정 호 아래 번호에서 고르고, 고른 답과 어긋나는 후보를 뺀 뒤 근거 등급을 붙임
        def select_sixes(rule_path: RulePath) -> SixStep:
            step: SixStep = self.search.select_sixes(state["question"], analysis, cases, rule_path, choices)
            rows = drop_contradicted(step.rows, choices, rule_path)
            step.rows = grade_candidates(rows, cases, judgment)
            return step
        stages: ClassificationStageService = ClassificationStageService(
            self.search.client, corpus.headings, lambda codes: self.search.repository.heading_sixes(self.search.policy, codes, as_of),
            lambda codes: self.search.repository.national_codes(self.search.policy, codes, as_of))
        staged: StageResult = stages.run(state["question"], analysis, judgment, choices, path, select_sixes,
                                         lambda: navigator.navigate(state["question"], analysis, choices, fresh=True), cases)
        path, candidates = staged.path, staged.rows
        notes: list[RuleDocument] = self.note_documents(evidence, path, navigator)                                        # 답변 근거로 덧붙일 류의 주 원문
        return ({"rule_path": path, "hs_candidates": candidates, "evidence": [*evidence, *notes],
                 "badge": answer_badge(candidates, judgment), "branch_points": branch_points(candidates, path),
                "classification": staged.case, "code_lists": {"sixes": staged.sixes, "nationals": staged.nationals}},
                {"chapters": [f"{row['chapter']}:{row['status']}" for row in path["chapters"]],
                 "headings": [row["heading"] for row in path["headings"]], "questions": len(path["questions"]),
                 "answered_facts": len(path["answered_facts"]), "llm_calls": path["llm_calls"],
                 "fallback": path["fallback"], "candidates": [item["hs6"] for item in candidates],
                 "document_ids": [doc["id"] for doc in notes]})

                                                                                                                          # ==============================================================
                                                                                                                          # 규정 단계가 읽은 부·류의 주를 답변 근거 문서로 덧붙인다 (단위마다 모든 청크)
                                                                                                                          # 류의 주를 먼저(주로 제외된 류 → 고른 호의 류 순서), 그다음 부의 주를 넣는다. 단위는 RULE_NOTE_UNITS 까지이고,
                                                                                                                          # 글자 수 합계가 RULE_NOTE_BUDGET 을 넘는 단위는 통째로 뺀다(첫 단위는 길어도 넣는다). 청크를 반만 넣지 않는다.
                                                                                                                          # 이미 근거에 있는 청크는 빼고 글자 수에도 세지 않는다.
                                                                                                                          # ==============================================================
    def tree_usable(self, state: TradeState, analysis: QuestionAnalysis) -> bool:
        """의사결정 트리 상담을 쓸 수 있는 물품인지 (세트·결합·검색 전용은 자동 단계 판단)."""
        return (judge(analysis)["kind"] not in (*WHOLE_KINDS, "insufficient")
                and not state.get("search_only"))

    def navigator(self, state: TradeState, analysis: QuestionAnalysis) -> RuleNavigator:
        corpus = self.search.corpus
        arguments = (self.search.client, corpus.headings, corpus.chunks, lambda query: corpus.search_headings(query, HS_NAME_TOP_K))
        if self.tree_usable(state, analysis):
            return TreeRuleNavigator(*arguments, lambda context: None, lambda query: similar_cases(self.search, query))          # 이 패키지에는 문서 안전 검사 단계가 없음
        return RuleNavigator(*arguments)

    def tree_work(self, state: TradeState, analysis: QuestionAnalysis, navigator: RuleNavigator) -> dict | None:
        choices: ChoiceAnswers = state.get("choices") or {}
        before: dict = choices.get("case") or {}
        judgment = judge(analysis)
        can_ask: bool = before.get("turn", 0) < RULE_MAX_FOLLOWUPS

        if not self.tree_submit and not self.tree_usable(state, analysis):
            return None
        reason: str = "최초 상담" if not before else "트리 없음"
        reviewed: dict | None = None                                      # 새 사실로 다시 검토한 결과 (트리를 다시 만들지 못하면 이것을 보여 줌)

        if self.tree_submit:
            reviewed = self.review_selection(state, analysis, judgment, before, navigator)

            if not can_ask or not is_follow_up(choices) or not needs_new_tree(reviewed.get("classification")):
                return reviewed
            reason = "이어서 알려 준 사실이 고른 번호와 맞지 않음"
        elif before.get("tree"):
            reason = "원하는 번호가 없어 새 사실로 다시 찾음"
        logger.info("후보 트리 구성: %s", reason)
        write("execution", "candidate_tree_search", {"reason": reason})
        path: RulePath = navigator.navigate(state["question"], analysis, choices, fresh=bool(before))
        self.tree_path = path

        if path["fallback"] or not path["headings"]:
            return reviewed
        corpus = self.search.corpus
        as_of: str | None = (state.get("reference") or {}).get("evaluated_date")
        stages = ClassificationStageService(self.search.client, corpus.headings, None, None)
        builder = StageJudge(stages, fact_source(state["question"]), analysis, judgment, choices, path, SixStep())
        builder.start_items()
        owners: dict[str, list[str]] = {item["item_id"]: list(dict.fromkeys(row["heading"] for row in path["headings"]
                                                                            if builder.owns(item, row["component"]))) for item in builder.items}
        if not all(owners.values()):                                                                                      # 호를 찾지 못한 물품이 있으면 트리 없이 판단 결과만 알림 (규정 검토는 다시 하지 않음)
            return reviewed
        headings: list[str] = list(dict.fromkeys(code for codes in owners.values() for code in codes))
        sixes: dict[str, list[dict]] = self.search.repository.heading_sixes(self.search.policy, headings, as_of)
        sixes = {code: sixes.get(code) or [{"code": six, "name": name} for six, name in stages.six_names.items() if six.startswith(code)]
                 for code in headings}
        nationals: dict[str, list[dict]] = self.search.repository.national_codes(
            self.search.policy, [row["code"] for rows in sixes.values() for row in rows], as_of)
        nodes = build_nodes(owners, stages.heading_names, sixes, nationals)
        cases: list = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]
        chapters: list[str] = list(dict.fromkeys(code[:2] for code in headings))
        notes: dict[str, str] = {code: "\n".join(navigator.note_text(unit) for unit in navigator.note_units(code)) for code in chapters}
        tree = checked_tree(getattr(navigator, "plan", None), builder.items, nodes, notes, fact_source(state["question"]), before.get("history"))
        tree["analysis"] = state["analysis"]                              # 답 제출 때 질문 분석을 다시 하지 않음
        case = {"turn": before.get("turn", 0) + 1, "kind": judgment["kind"], "facts": [], "unknowns": [], "evidence_codes": evidence_codes(cases),
                "items": builder.items, "questions": [], "changes": [], "carry": {"path": path | {"questions": []}, "rows": []},
                "history": [*(before.get("history") or []), *({"turn": before.get("turn", 0), **row} for row in choices.get("turn_answers") or [])]}
        case, _ = apply_picks(case, tree, {}, can_ask)

        if reviewed is not None:
            case["tree_note"] = new_tree_note(before, choices)
        return self.tree_result(state, analysis, judgment, case, path, navigator) | {"code_lists": {"sixes": sixes, "nationals": nationals}}

    def review_selection(self, state: TradeState, analysis: QuestionAnalysis, judgment: dict, before: dict, navigator: RuleNavigator) -> dict:
        if only_asks(state.get("choices")):                               # 묻기만 한 차례: 고른 번호와 물품 설명을 그대로 둠
            return self.tree_result(state, analysis, judgment, before, before["carry"]["path"], navigator)
        tree: dict = before["tree"]
        source: str = fact_source(state["question"])
        content: str = review_content(before, tree, tree["selected"], source)
        reference: str = description_reference(before, tree["selected"], state.get("evidence"))  # 물품 설명을 쓸 때 참고할 공식 자료

        review: list[dict] = checked_review(ask_review(self.search.client, content), tree, tree["selected"], source,
                                            closer_checker(self.search.client, tree, source))
        choices: ChoiceAnswers = state.get("choices") or {}
        review = with_details(self.search.client, before, source, review, reference)          # 신고서에 옮길 물품 설명
        case: dict = apply_selection(before, tree, review) | {
            "turn": before["turn"] + 1, "facts": list(choices.get("facts") or []),
            "history": [*before["history"], *({"turn": before["turn"], **row} for row in choices.get("turn_answers") or [])]}
        write("execution", "candidate_tree_review", {"verdicts": [(row["code"], row["verdict"]) for row in review]})
        return self.tree_result(state, analysis, judgment, case, before["carry"]["path"], navigator)

    def tree_result(self, state: TradeState, analysis: QuestionAnalysis, judgment: dict, case: dict, path: RulePath,
                    navigator: RuleNavigator) -> dict:
        corpus = self.search.corpus
        evidence: list = state.get("evidence") or []
        cases: list = [doc for doc in evidence if doc["kind"] == "case"]
        path = path | {"questions": []}
        rows: list[dict] = review_rows(case) if case["tree"].get("review") else candidate_rows(case)
        candidates = grade_candidates(rows, cases, judgment)
        nodes: list[dict] = case["tree"]["nodes"]
        lists: dict = {"sixes": {}, "nationals": {}}

        for node in nodes:
            if len(node["code"]) > 4:
                group: str = "sixes" if len(node["code"]) == 6 else "nationals"
                lists[group].setdefault(node["parent"], []).append({"code": node["code"], "name": node["name"]})
            if len(node["code"]) == 6:
                lists["nationals"].setdefault(node["code"], [])
        logger.info("분류 단계(후보 트리): %s", [(item["name"], item["stage"], item["status"]) for item in case["items"]])
        return {"rule_path": path, "hs_candidates": candidates, "evidence": [*evidence, *self.note_documents(evidence, path, navigator)],
                "badge": answer_badge(candidates, judgment), "branch_points": [], "classification": case, "code_lists": lists}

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
                                                                                                                          # 계획에 따라 HS 후보를 좁히고 기준일의 관세율을 정확 조회
                                                                                                                          # ==============================================================
    def data_work(self, state: TradeState) -> tuple[TradeState, AgentConditions]:
        analysis: QuestionAnalysis = QuestionAnalysis(**state["analysis"])                                                # 분석 dict의 키를 이름 있는 인자로 펼쳐 검증된 모델로 복원
        cases: list[CaseDocument] = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                 # 품목번호 후보 선정에는 결정 사례만 전달
        candidates: list[HsCandidate] = state.get("hs_candidates") or []                                                  # 규정 단계가 이미 만든 후보가 있으면 그대로 씀

        if state["plan"]["hs_selection"] and state.get("hs_candidates") is None:                                          # 후보 선택이 필요하고 규정 단계가 후보를 만들지 않은 질문만
            self.progress("품목번호 후보 확인 중")                                                                                 # 후보 추출 단계의 화면 진행 상태 갱신
            candidates = self.search.hs_candidates(state["question"], analysis, cases)                                    # 사례 결정 번호와 품명 검색 결과에서 후보를 고름
        self.progress("국가별 관세율 확인 중")                                                                                     # 검색 계획과 무관하게 요청한 관세율 조회 단계 표시
        restricted: dict[str, DataRestriction] = {item["territory"]: item for item in state["restrictions"]}              # 관세 영역 코드를 키로 묶어 해당 영역의 정책 사유를 찾게 함
        tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted,
                                             national_picks(state.get("classification")))       # 정책 허용 영역과 기준일로 SQL 근거 및 누락 안내 취득

        if notice := missing_decision_notice(analysis.entry_numbers, state.get("evidence") or []):
            gaps = [notice, *gaps]
        return ({"hs_candidates": candidates, "tariffs": tariffs, "gaps": gaps},                                          # 후보·SQL 근거·미조회 사유를 State 갱신값으로 반환
                {"importers": analysis.importers, "hs_codes": analysis.hs_codes,
                 "candidates": [item["hs6"] for item in candidates],
                 "evaluated_date": state["reference"]["evaluated_date"],
                 "document_ids": [doc["id"] for doc in tariffs]})

    # ==============================================================
    # 번호를 고른 뒤 이어서 물은 것에 답함: 고른 번호의 세율·수입 요건·근거만 보고 모델 1번
    # ==============================================================
    def follow_up_answer(self, state: TradeState, questions: list[str]) -> tuple[TradeState, AgentConditions]:
        case: dict = state["classification"]
        codes: list[str] = [code[:6] for code in case["tree"]["selected"].values()]
        requirements: dict | None = None

        try:
            requirements = self.search.repository.customs_confirm(codes)
        except Exception as error:                                        # 요건을 못 읽어도 나머지 자료로 답함
            logger.warning("수입 요건 조회 실패: type=%s", type(error).__name__)
        context: str = follow_context(case, (state.get("choices") or {}).get("facts") or [], state["documents"], requirements)
        answer: str = answer_follow_up(self.search.client, context, questions)
        return {"answer": answer, "classification": remember_answer(case, questions, answer)}, {"questions": len(questions)}

                                                                                                                          # ==============================================================
                                                                                                                          # 조립한 근거를 채팅 모델에 전달하고 모델의 보류 신호를 분류
                                                                                                                          # ==============================================================
    def answer_work(self, state: TradeState) -> tuple[TradeState, AgentConditions]:
        self.progress("답변 생성 및 검증 중")                                                                                     # UI 진행 단계 표시; 이 Node 뒤에는 별도 코드 검사가 실행됨
        if (questions := follow_questions(state.get("choices"))) and (state["classification"].get("tree") or {}).get("review"):
            return self.follow_up_answer(state, questions)
        gaps = [*(item["message"] for item in state["restrictions"]), *(state.get("gaps") or [])]                         # 정책 제한 및 세율 자료 누락을 모델 입력용 목록으로 합침
        answer: str = self.answer.generate(self.answer.build_prompt(                                                      # 검색 근거·HS 후보·누락 정보를 포함한 프롬프트로 답변 생성
                 state["question"], state["documents"], state.get("hs_candidates") or [], gaps,
                 state.get("code_names") or {}, judgment=judge(QuestionAnalysis(**state["analysis"])),
                 rule_path=state.get("rule_path"), badge=state.get("badge"), branches=state.get("branch_points"), case=state.get("classification")))
        conditions: AgentConditions = {"document_ids": [doc["id"] for doc in state["documents"]]}                         # 실행 추적에 모델에게 전달한 근거 문서 ID 기록

        if answer.startswith(WITHHOLD_MARK):                                                                              # 근거가 질문에 맞지 않는다고 판단한 경우
            reason = answer.removeprefix(WITHHOLD_MARK).strip()                                                           # 내부 보류 신호만 제거하고 모델이 작성한 사유를 정리
            return ({"status": "WITHHELD", "withheld_reason": "LLM_WITHHELD",                                             # 근거 부족 신호가 있으면 모델 답변을 최종 답으로 노출하지 않음
                     "answer": f"{WITHHELD_ANSWER}\n\n{reason}"}, conditions)
        return {"answer": answer}, conditions                                                                             # 답변 본문과 추적 조건을 별도로 반환

                                                                                                                          # ==============================================================
                                                                                                                          # 생성 답변의 인용·세율·HS 번호를 코드로 확인해 답변 또는 보류로 끝냄
                                                                                                                          # ==============================================================
    def check_work(self, state: TradeState) -> tuple[TradeState, AgentConditions]:
        candidates: list[HsCandidate] = state.get("hs_candidates") or []                                                  # 검색 전용 등 후보 키가 없는 State는 빈 후보 목록으로 검사
        problems: list[str] = check_answer(state["answer"], state["question"], state["documents"], candidates)            # LLM 검증 호출 없이 답변 주장과 입력 근거를 대조
        problems += check_stance_wording(state["answer"], judge(QuestionAnalysis(**state["analysis"])))                                       # 확정 전 상태에서 분류를 확정하는 표현을 막음
        conditions: AgentConditions = {"checks": "check_answer", "problems": len(problems)}                               # 실행 추적에 수행한 검사와 발견한 위반 수를 기록

        if problems:                                                                                                      # 인용·번호·세율 검사에 실패하면 답변 상태를 완료로 표시하지 않음
            logger.warning("응답 보류: %s\n보류한 답변:\n%s", problems, state["answer"])                                           # 원인 확인용 (화면에는 없음)
            return ({"status": "WITHHELD", "withheld_reason": "CHECK_FAILED", "problems": problems,                       # 검사 오류를 State에 남기고 보류 답변으로 종료하도록 전달
                     "answer": WITHHELD_ANSWER}, conditions)
        return ({"status": "ANSWERED", "notices": [*state["usage_notices"],                                               # 검증을 통과한 경우에만 최종 완료 상태와 사용 안내 기록
                                                   *build_notices(state["documents"], candidates, state["reference"]),
                                                   *rule_notices(state)]},
                conditions)
