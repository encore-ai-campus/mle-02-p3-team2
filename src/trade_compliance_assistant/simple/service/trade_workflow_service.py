"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → supervisor ⇄ planner / retrieval_agent / data_agent / answer_agent / code_check
                 └──(종료)──→ END
질문에 따라 거치는 Agent 가 다릅니다. 검색·SQL·답변·검사 로직은 각 Service 에 있고 여기서는 순서만 정합니다.
어떤 Agent 가 왜 실행됐고 무슨 조건으로 찾았는지는 agent_log 와 로그에 남습니다.
(실행한 SQL 과 바인드 값은 logs/trade_compliance_assistant/simple/sql.log)
"""

import logging                                                                                                            # Agent 배정과 처리 시간 로그
import operator                                                                                                           # agent_log 목록을 합치는 LangGraph Reducer
from time import perf_counter                                                                                             # Agent 한 번의 경과 시간 측정
from typing import Annotated, TypedDict                                                                                   # 상태 키별 자료형과 누적 채널의 메타데이터

from langgraph.graph import END, START, StateGraph                                                                        # StateGraph와 그래프의 시작·종료 표식

from . import trade_supervisor_service as supervisor                                                                      # 다음 Agent를 고르는 규칙 기반 Supervisor
from ..config import FUSED_TOP_K, SEARCH_TOP_K                                                                            # 개별 검색 및 결합 순위 상한
from .question_analysis_service import QuestionAnalysis                                                                   # State의 분석 dict를 다시 해석할 Pydantic 모델
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, WITHHOLD_MARK, TradeAnswerService,
                                   build_notices, check_answer)                                                           # 답변 생성과 코드 검사, 보류·안내 문구 구성
from .trade_planner_service import TradePlannerService                                                                    # 질문 분석과 조회 계획 수립
from .trade_search_service import TradeSearchService                                                                      # 정책을 적용한 문서 검색과 관세율 조회

logger = logging.getLogger(__name__)                                                                                      # Agent 배정·시간 및 검증 실패를 기록하는 현재 모듈 로거


# ==============================================================
# 질문 한 건에서 노드들이 공유하는 상태 채널을 선언
# 입력 채널은 question과 search_only이며 Planner부터 결과 키를 차례로 채운다.
# 노드는 자기 단계가 생산한 키만 반환하고 LangGraph가 현재 상태에 합친다.
# region 질문 한 건에서 노드들이 공유하는 상태 채널을 선언
# TypedDict는 키별 값 타입을 기술하는 dict 계약이다. total=False이므로 시작 시 모든 키를 넣을 필요가 없다.
# Annotated의 operator.add는 agent_log를 덮어쓰는 대신 이전 목록 뒤에 새 항목을 이어 붙이는 Reducer다.
# endregion
# ==============================================================
class TradeState(TypedDict, total=False):
    question: str                                                                                                         # Controller에서 넘긴 사용자 질문
    search_only: bool                                                                                                     # 답변 생성과 코드 검사 없이 근거만 반환할지 여부
                                                                                                                          # Supervisor
    next_agent: str                                                                                                       # 조건부 Edge에서 읽을 다음 노드 이름
    route_reason: str                                                                                                     # 해당 노드를 배정한 업무 이유
    status: str                                                                                                           # ANSWERED·WITHHELD·SEARCH_ONLY 종료 상태
    withheld_reason: str                                                                                                  # 범위 밖·정책 제한·검사 실패 등 보류 코드
    documents: list[dict]                                                                                                 # 답변 근거 = evidence + tariffs
    usage_notices: list[str]                                                                                              # 근거 원천의 이용 조건과 HS 판본 안내
                                                                                                                          # Planner
    analysis: dict                                                                                                        # Planner가 구조화한 물품·번호·수입국·주제
    reference: dict                                                                                                       # 질문이 요청한 시점과 실제 조회 기준일
    plan: dict                                                                                                            # 검색·관세율 조회·HS 후보 선택 플래그
    restrictions: list[dict]                                                                                              # 정책 적용 결과로 사용할 수 없는 자료의 사유
                                                                                                                          # Retrieval Agent
    evidence: list[dict]                                                                                                  # Retrieval Agent가 찾은 결정·해석 규정 문서
    code_names: dict[str, str]                                                                                            # 검색에서 확인한 HS 코드별 품명
    chunk_hits: list[dict]                                                                                                # 검색 방식별 청크 순위와 점수
    restricted_data: list[dict]                                                                                           # 정책 때문에 쓰지 못한 검색 자료
                                                                                                                          # Data Agent
    hs_candidates: list[dict]                                                                                             # 관세율 조회에 사용할 구성품별 HS 후보
    tariffs: list[dict]                                                                                                   # Oracle에서 정확 조회해 만든 관세율 근거
    gaps: list[str]                                                                                                       # 조회했으나 찾지 못한 관세 자료의 사유
                                                                                                                          # Answer · 코드 검사
    answer: str                                                                                                           # 모델의 답변 또는 코드가 정한 보류 문구
    problems: list[str]                                                                                                   # 코드 검사가 발견한 근거 위반
    notices: list[str]                                                                                                    # 최종 응답에 붙일 데이터 이용·업무 판단 안내
    agent_log: Annotated[list[dict], operator.add]                                                                        # 노드별 한 건짜리 목록을 누적한 실행 경로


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
                 progress=lambda step: None) -> None:
        self.planner = planner                                                                                            # 질문을 분석하고 필요한 작업을 계획할 객체
        self.search = search                                                                                              # 정책·검색 대상·SQL 접근을 요청 단위로 관리할 객체
        self.answer = answer                                                                                              # 근거를 프롬프트로 만들어 답변을 생성할 객체
        self.progress = progress                                                                                          # 호출자가 전달한 진행 알림 함수를 보관해 각 업무 단계에서 화면에 전달

                                                                                                                          # ==============================================================
                                                                                                                          # 질문과 검색 전용 플래그를 시작 상태로 넣고 최종 State 반환
                                                                                                                          # ==============================================================
    def run(self, question: str, search_only: bool = False) -> dict:
        return self.build().invoke({"question": question, "search_only": search_only})                                    # 질문·실행 모드가 들어 있는 초기 State로 컴파일된 그래프 실행

                                                                                                                          # ==============================================================
                                                                                                                          # 업무 노드와 노드를 잇는 Edge를 선언하고 실행 가능한 그래프로 컴파일
                                                                                                                          # START에서는 Supervisor가 먼저 계획 여부를 확인하고 각 Agent 뒤에는 Supervisor로 돌아온다.
                                                                                                                          # 조건부 Edge에는 상태에서 next_agent를 꺼내는 lambda와 이름별 목적지 표를 넘긴다.
                                                                                                                          # region 업무 노드와 노드를 잇는 Edge를 선언하고 실행 가능한 그래프로 컴파일
                                                                                                                          # finish는 업무 노드가 아니라 예약 종료점 END로 바뀌며 다음 Agent 없이 최종 State가 반환된다.
                                                                                                                          # endregion
                                                                                                                          # ==============================================================
    def build(self):
        builder = StateGraph(TradeState)                                                                                  # 노드들이 읽고 쓸 State 스키마를 지정
        builder.add_node("supervisor", self.supervisor_node)                                                              # 다음 Agent와 종료 여부를 결정하는 공통 Supervisor 노드 등록
        agents = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "data_agent": self.data_work,        # Supervisor가 고를 수 있는 업무 단계와 실행 메서드 대응표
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
    def agent_node(self, name: str, work):

                                                                                                                          # ==============================================================
                                                                                                                          # 업무 결과의 상태 갱신에 배정 이유·조건·경과 시간을 추가
                                                                                                                          # ==============================================================
        def run(state: TradeState) -> dict:
            started = perf_counter()                                                                                      # Agent 실행 직전 경과 시간 측정 시작
            update, conditions = work(state)                                                                              # 튜플 언패킹으로 State 갱신과 추적 전용 조건을 구분
            entry = {"agent": name, "reason": state["route_reason"], "conditions": conditions,                            # 실행 경로와 라우팅 이유 및 Agent별 추적 조건 구성
                     "seconds": round(perf_counter() - started, 3)}
            logger.info("Agent %s: %.3fs %s", name, entry["seconds"], conditions)                                         # 요청 로그에 Agent별 경과 시간과 수행 조건 기록
            return {**update, "agent_log": [entry]}                                                                       # 업무 변경값을 펼치고 Reducer에 넘길 로그 한 건을 추가

        return run                                                                                                        # 실행 결과 대신 클로저 함수 자체를 반환

                                                                                                                          # ==============================================================
                                                                                                                          # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
                                                                                                                          # ==============================================================
    def supervisor_node(self, state: TradeState) -> dict:
        update = supervisor.decide(state)                                                                                 # 외부 호출 없이 현재 상태로 다음 행동을 결정

        if update.pop("assemble", False) and "documents" not in state:                                                    # 내부 조립 플래그를 제거한 뒤 최초 한 번만 문서 묶음을 생성
            update |= self.assemble(state)                                                                                # 수집한 근거·안내를 이번 노드의 State 갱신값에 합침

        if update.get("withheld_reason"):                                                                                 # Supervisor가 중단 사유를 결정한 경우 최종 안내 답변도 조립
            update["answer"] = self.closing_answer({**state, **update})                                                   # 이전 State를 복사하고 바로 정한 종료 정보를 우선해 안내 생성
        logger.info("Supervisor: next=%s (%s)", update["next_agent"], update["route_reason"])                             # 선택한 목적지와 업무 이유를 단계 로그에 남김
        return update                                                                                                     # State 변경값만 반환해 LangGraph가 기존 State와 병합

                                                                                                                          # ==============================================================
                                                                                                                          # 사례·규정·관세율 근거와 이용 조건 및 조회 제한을 묶음
                                                                                                                          # ==============================================================
    def assemble(self, state: TradeState) -> dict:

                                                                                                                          # --------------------------------------------------------------
                                                                                                                          # 목록의 원소를 펼쳐 사례·규정과 관세율 근거를 한 목록으로 조립
                                                                                                                          # 아직 수집하지 않은 None과 수집 후 빈 목록은 이 조립 단계에서 모두 빈 입력으로 취급
                                                                                                                          # --------------------------------------------------------------
        documents = [*(state.get("evidence") or []), *(state.get("tariffs") or [])]                                       # 검색 원문과 SQL 관세 근거를 같은 답변 근거 목록으로 합침
        notices = self.search.policy.usage_notices(documents)                                                             # 최종 답변에 들어갈 실제 출처별 이용 조건을 구성

        if state.get("hs_candidates") or state.get("code_names"):                                                         # HS 후보나 품명 결과를 사용했을 때만 품명 판본 안내 확인
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])                                  # 검색에 사용한 HS 품명 판본이 요청 기준일을 벗어났는지 고지 추가
        return {"documents": documents, "usage_notices": notices,                                                         # 답변·검증 Agent가 공통으로 사용할 근거와 안내를 State에 기록
                "restrictions": [*state["restrictions"], *(state.get("restricted_data") or [])]}                          # 계획 단계와 검색 단계의 정책 제한 사유를 하나의 목록으로 결합

                                                                                                                          # ==============================================================
                                                                                                                          # 보류 사유에 맞는 안내 첫 문장과 제한·누락 목록을 한 문자열로 조립
                                                                                                                          # ==============================================================
    def closing_answer(self, state: dict) -> str:
        messages = [item["message"] for item in state.get("restrictions") or []]                                          # 정책 제한 객체에서 사용자에게 표시할 문장만 추출
        head = POLICY_WITHHELD_ANSWER if messages else WITHHELD_ANSWER                                                    # 제한이 있으면 정책 보류 문구를, 없으면 일반 보류 문구를 선택
        return "\n".join([head, *(f"- {text}" for text in [*messages, *(state.get("gaps") or [])])])                      # 제한 사유와 검색 누락을 글머리표로 붙여 종료 안내 생성

                                                                                                                          # ==============================================================
                                                                                                                          # Agent 별 작업. (State 갱신, 추적용 실행 조건) 을 돌려준다
                                                                                                                          # ==============================================================
    def plan_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("질문 분석 중")                                                                                          # 화면에 분석 단계 진행 상황을 알림
        planned = self.planner.plan(state["question"])                                                                    # Planner가 질문에서 분석·검색 계획·기준일을 만들도록 위임
        return planned, {"analysis": planned["analysis"], "plan": planned["plan"],                                        # 첫 반환값은 State 갱신, 둘째는 Agent 실행 추적 조건
                         "evaluated_date": planned["reference"]["evaluated_date"]}

                                                                                                                          # ==============================================================
                                                                                                                          # 분석된 검색 문장으로 결정 사례·해석 규정을 찾고 검색 조건을 기록
                                                                                                                          # ==============================================================
    def retrieval_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("공식 품목분류 사례 검색 중")                                                                                  # 공식 분류 사례 검색 단계를 UI에 알림
        analysis = QuestionAnalysis(**state["analysis"])                                                                  # 분석 dict의 키를 이름 있는 인자로 펼쳐 검증된 모델로 복원
        found = self.search.find_evidence(state["question"], analysis)                                                    # 정규화된 질문 분석을 검색 Service에 전달해 원문 근거 취득
        return found, {"search_query": analysis.search_query, "vector_top_k": SEARCH_TOP_K,                               # 검색 결과와 사용한 쿼리·순위 제한·문서 ID를 추적에 반환
                       "keyword_top_k": SEARCH_TOP_K, "fused_top_k": FUSED_TOP_K,
                       "document_ids": [doc["id"] for doc in found["evidence"]]}

                                                                                                                          # ==============================================================
                                                                                                                          # 계획에 따라 HS 후보를 좁히고 기준일의 관세율을 정확 조회
                                                                                                                          # ==============================================================
    def data_work(self, state: TradeState) -> tuple[dict, dict]:
        analysis = QuestionAnalysis(**state["analysis"])                                                                  # 분석 dict의 키를 이름 있는 인자로 펼쳐 검증된 모델로 복원
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                                     # 품목번호 후보 선정에는 결정 사례만 전달
        candidates = []                                                                                                   # HS 후보 선택을 건너뛰는 경우에도 이후 로직에 빈 목록 전달

        if state["plan"]["hs_selection"]:                                                                                 # Planner가 후보 선택이 필요하다고 표시한 질문만 모델 후보 단계 수행
            self.progress("품목번호 후보 확인 중")                                                                                 # 후보 추출 단계의 화면 진행 상태 갱신
            candidates = self.search.hs_candidates(state["question"], analysis, cases)                                    # 사례 결정 번호와 품명 검색 결과에서 후보를 고름
        self.progress("국가별 관세율 확인 중")                                                                                     # 검색 계획과 무관하게 요청한 관세율 조회 단계 표시
        restricted = {item["territory"]: item for item in state["restrictions"]}                                          # 관세 영역 코드를 키로 묶어 해당 영역의 정책 사유를 찾게 함
        tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)       # 정책 허용 영역과 기준일로 SQL 근거 및 누락 안내 취득
        return ({"hs_candidates": candidates, "tariffs": tariffs, "gaps": gaps},                                          # 후보·SQL 근거·미조회 사유를 State 갱신값으로 반환
                {"importers": analysis.importers, "hs_codes": analysis.hs_codes,
                 "candidates": [item["hs6"] for item in candidates],
                 "evaluated_date": state["reference"]["evaluated_date"],
                 "document_ids": [doc["id"] for doc in tariffs]})

                                                                                                                          # ==============================================================
                                                                                                                          # 조립한 근거를 채팅 모델에 전달하고 모델의 보류 신호를 분류
                                                                                                                          # ==============================================================
    def answer_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("답변 생성 및 검증 중")                                                                                     # UI 진행 단계 표시; 이 Node 뒤에는 별도 코드 검사가 실행됨
        gaps = [*(item["message"] for item in state["restrictions"]), *(state.get("gaps") or [])]                         # 정책 제한 및 세율 자료 누락을 모델 입력용 목록으로 합침
        answer = self.answer.generate(self.answer.build_prompt(                                                           # 검색 근거·HS 후보·누락 정보를 포함한 프롬프트로 답변 생성
            state["question"], state["documents"], state.get("hs_candidates") or [], gaps,
            state.get("code_names") or {}))
        conditions = {"document_ids": [doc["id"] for doc in state["documents"]]}                                          # 실행 추적에 모델에게 전달한 근거 문서 ID 기록

        if answer.startswith(WITHHOLD_MARK):                                                                              # 근거가 질문에 맞지 않는다고 판단한 경우
            reason = answer.removeprefix(WITHHOLD_MARK).strip()                                                           # 내부 보류 신호만 제거하고 모델이 작성한 사유를 정리
            return ({"status": "WITHHELD", "withheld_reason": "LLM_WITHHELD",                                             # 근거 부족 신호가 있으면 모델 답변을 최종 답으로 노출하지 않음
                     "answer": f"{WITHHELD_ANSWER}\n\n{reason}"}, conditions)
        return {"answer": answer}, conditions                                                                             # 답변 본문과 추적 조건을 별도로 반환

                                                                                                                          # ==============================================================
                                                                                                                          # 생성 답변의 인용·세율·HS 번호를 코드로 확인해 답변 또는 보류로 끝냄
                                                                                                                          # ==============================================================
    def check_work(self, state: TradeState) -> tuple[dict, dict]:
        candidates = state.get("hs_candidates") or []                                                                     # 검색 전용 등 후보 키가 없는 State는 빈 후보 목록으로 검사
        problems = check_answer(state["answer"], state["question"], state["documents"], candidates)                       # LLM 검증 호출 없이 답변 주장과 입력 근거를 대조
        conditions = {"checks": "check_answer", "problems": len(problems)}                                                # 실행 추적에 수행한 검사와 발견한 위반 수를 기록

        if problems:                                                                                                      # 인용·번호·세율 검사에 실패하면 답변 상태를 완료로 표시하지 않음
            logger.warning("응답 보류: %s\n보류한 답변:\n%s", problems, state["answer"])                                           # 원인 확인용 (화면에는 없음)
            return ({"status": "WITHHELD", "withheld_reason": "CHECK_FAILED", "problems": problems,                       # 검사 오류를 State에 남기고 보류 답변으로 종료하도록 전달
                     "answer": WITHHELD_ANSWER}, conditions)
        return ({"status": "ANSWERED", "notices": [*state["usage_notices"],                                               # 검증을 통과한 경우에만 최종 완료 상태와 사용 안내 기록
                                                   *build_notices(state["documents"], candidates, state["reference"])]},
                conditions)
