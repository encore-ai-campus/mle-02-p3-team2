"""워크플로 Service: Supervisor 가 State 를 보고 Agent 를 골라 실행하는 LangGraph StateGraph 입니다.

    START → supervisor ⇄ planner / retrieval_agent / graph_agent / data_agent / answer_agent / code_check
                 └──(종료)──→ END
질문에 따라 거치는 Agent 가 다릅니다. 검색·SQL·답변·검사 로직은 각 Service 에 있고 여기서는 순서만 정합니다.
어떤 Agent 가 왜 실행됐고 무슨 조건으로 찾았는지는 agent_log 와 로그에 남습니다.
(실행한 SQL 과 바인드 값은 logs/trade_compliance_assistant/simple_graph/sql.log, Cypher 는 같은 폴더의 cypher.log)
"""

import logging                                                                                                          # Agent 배정과 처리 시간 로그
import operator                                                                                                         # agent_log 목록을 합치는 LangGraph Reducer
from time import perf_counter                                                                                           # Agent 한 번의 경과 시간 측정
from typing import Annotated, TypedDict                                                                                 # 상태 키별 자료형과 누적 채널의 메타데이터

from langgraph.graph import END, START, StateGraph                                                                      # StateGraph와 그래프의 시작·종료 표식

from . import trade_supervisor_service as supervisor                                                                    # 다음 Agent를 고르는 규칙 기반 Supervisor
from ..config import FUSED_TOP_K, SEARCH_TOP_K                                                                          # 개별 검색 및 결합 순위 상한
from .question_analysis_service import QuestionAnalysis                                                                 # State의 분석 dict를 다시 해석할 Pydantic 모델
from .trade_answer_service import (POLICY_WITHHELD_ANSWER, WITHHELD_ANSWER, WITHHOLD_MARK, TradeAnswerService,
                                   build_notices, check_answer)                                                         # 답변 생성과 코드 검사, 보류·안내 문구 구성
from .trade_graph_search_service import TradeGraphSearchService, relations_of                                           # Graph Agent의 관계 탐색과 Oracle 근거 ID에 연결한 관계만 추출
from .trade_planner_service import TradePlannerService                                                                  # 질문 분석과 조회 계획 수립
from .trade_search_service import TradeSearchService                                                                    # 정책을 적용한 문서 검색과 관세율 조회

logger = logging.getLogger(__name__)                                                                                    # Agent 배정·시간 및 검증 실패를 기록하는 현재 모듈 로거


# 재변경 후보를 확정 이력으로 읽지 않도록 프로그램이 직접 알린다 (LLM 문장에 맡기지 않음)

# ==============================================================
# 근거 ID가 있는 재변경 후보를 사용자에게 따로 알리는 처리
# 후보 경로는 확인된 법적 변경 이력이 아니라는 안내를 코드에서 결정한다.
# ==============================================================
def graph_notices(graph: dict | None) -> list[str]:
    candidates = any(not path["confirmed"] for step in (graph or {}).get("traversals", [])                              # Oracle 근거 ID가 부여된 경로 중 확정 연결이 아닌 후보가 하나라도 있는지 검사
                     for path in step["paths"] if path.get("evidence_id"))
    return ["재변경 후보는 같은 종전공문을 인용한 결정일 뿐이며 확정된 법적 변경 이력이 아닙니다."] if candidates else []                                   # 후보가 있을 때만 최종 답변에 법적 확정이 아니라는 안내 추가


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
    question: str                                                                                                       # Controller에서 넘긴 사용자 질문
    search_only: bool                                                                                                   # 답변 생성과 코드 검사 없이 근거만 반환할지 여부
    # Supervisor
    next_agent: str                                                                                                     # 조건부 Edge에서 읽을 다음 노드 이름
    route_reason: str                                                                                                   # 해당 노드를 배정한 업무 이유
    status: str                                                                                                         # ANSWERED·WITHHELD·SEARCH_ONLY 종료 상태
    withheld_reason: str                                                                                                # 범위 밖·정책 제한·검사 실패 등 보류 코드
    documents: list[dict]                                                                                               # 답변 근거 = evidence + graph_documents + tariffs
    usage_notices: list[str]                                                                                            # 근거 원천의 이용 조건과 HS 판본 안내
    # Planner
    analysis: dict                                                                                                      # Planner가 구조화한 물품·번호·수입국·주제
    reference: dict                                                                                                     # 질문이 요청한 시점과 실제 조회 기준일
    plan: dict                                                                                                          # Oracle 검색·관세율 조회·HS 후보 선택 플래그와 그래프 탐색 이름 목록
    restrictions: list[dict]                                                                                            # 정책 적용 결과로 사용할 수 없는 자료의 사유
    # Retrieval Agent
    evidence: list[dict]                                                                                                # Retrieval Agent가 찾은 결정·해석 규정 문서
    code_names: dict[str, str]                                                                                          # 검색에서 확인한 HS 코드별 품명
    chunk_hits: list[dict]                                                                                              # 검색 방식별 청크 순위와 점수
    restricted_data: list[dict]                                                                                         # 정책 때문에 쓰지 못한 검색 자료
    # Graph Agent
    graph: dict                                                                                                         # 탐색 추적 (시작·중간·경로·근거 ID)
    graph_documents: list[dict]                                                                                         # 탐색으로 새로 찾아 Oracle 에서 읽은 결정
    # Data Agent
    hs_candidates: list[dict]                                                                                           # 관세율 조회에 사용할 구성품별 HS 후보
    tariffs: list[dict]                                                                                                 # Oracle에서 정확 조회해 만든 관세율 근거
    gaps: list[str]                                                                                                     # 관세율 조회 누락 또는 그래프 탐색 제한·실패의 사유
    # Answer · 코드 검사
    answer: str                                                                                                         # 모델의 답변 또는 코드가 정한 보류 문구
    problems: list[str]                                                                                                 # 코드 검사가 발견한 근거 위반
    notices: list[str]                                                                                                  # 최종 응답에 붙일 데이터 이용·업무 판단 안내
    agent_log: Annotated[list[dict], operator.add]                                                                      # 노드별 한 건짜리 목록을 누적한 실행 경로


# ==============================================================
# Planner·Oracle 검색·그래프 검색·답변 Service를 상태 그래프로 실행
# ==============================================================
class TradeWorkflowService:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
    # ==============================================================
    planner: TradePlannerService                                                                                        # 질문 분석과 검색·정형 조회 계획 생성
    search: TradeSearchService                                                                                          # 자료 사용 정책을 적용해 검색 근거와 관세율 조회
    answer: TradeAnswerService                                                                                          # 제공된 근거로 모델의 답변을 생성
    graph: TradeGraphSearchService                                                                                      # 정책에 맞는 Neo4j 경로를 찾고 Oracle의 결정 원문에 연결

    # ==============================================================
    # Planner·Oracle 검색·관계 검색·답변 Service와 진행 콜백을 주입받아 보관
    # ==============================================================
    def __init__(self, planner: TradePlannerService, search: TradeSearchService, graph: TradeGraphSearchService,
                 answer: TradeAnswerService, progress=lambda step: None) -> None:
        self.planner = planner                                                                                          # 질문을 분석하고 필요한 작업을 계획할 객체
        self.search = search                                                                                            # 정책·검색 대상·SQL 접근을 요청 단위로 관리할 객체
        self.graph = graph                                                                                              # Neo4j 관계를 찾고 Oracle 결정 원문으로 연결하는 요청용 Service
        self.answer = answer                                                                                            # 근거를 프롬프트로 만들어 답변을 생성할 객체
        self.progress = progress                                                                                        # 화면에 단계를 알리는 함수

    # ==============================================================
    # 질문과 검색 전용 플래그를 시작 상태로 넣고 최종 State 반환
    # ==============================================================
    def run(self, question: str, search_only: bool = False) -> dict:
        return self.build().invoke({"question": question, "search_only": search_only})                                  # 질문·실행 모드가 들어 있는 초기 State로 컴파일된 그래프 실행

    # ==============================================================
    # Planner부터 코드 검사까지의 노드를 등록하고 Supervisor의 선택을 Edge로 연결
    # START에서는 Supervisor가 먼저 분석 여부를 보고, 각 Agent 뒤에는 다시 Supervisor로 돌아온다.
    # 조건부 Edge의 lambda가 next_agent를 읽고 finish를 END로 연결한다.
    # region Planner부터 코드 검사까지의 노드를 등록하고 Supervisor의 선택을 Edge로 연결
    # simple과 달리 graph_agent 노드를 등록하지만 실제 실행 여부는 plan.graph와 완료 State에 따라 정한다.
    # endregion
    # ==============================================================
    def build(self):
        builder = StateGraph(TradeState)                                                                                # 노드가 읽고 쓸 키와 누적 규칙을 가진 State 스키마를 지정
        builder.add_node("supervisor", self.supervisor_node)                                                            # 다음 Agent와 종료 여부를 결정하는 공통 Supervisor 노드 등록
        agents = {"planner": self.plan_work, "retrieval_agent": self.retrieval_work, "graph_agent": self.graph_work,    # Supervisor가 반환하는 노드명과 각 Agent 업무 메서드를 연결
                  "data_agent": self.data_work,
                  "answer_agent": self.answer_work, "code_check": self.check_work}

        for name, work in agents.items():                                                                               # 선언된 Agent별로 실행 래퍼와 왕복 Edge를 같은 방식으로 등록
            builder.add_node(name, self.agent_node(name, work))                                                         # 이름·업무 함수·추적 처리를 결합한 Node를 등록
            builder.add_edge(name, "supervisor")                                                                        # 각 Node가 State 일부를 바꾸고 나면 다음 배정을 판단
        builder.add_edge(START, "supervisor")                                                                           # 입력 State는 첫 단계부터 배정 규칙을 통과
        builder.add_conditional_edges("supervisor", lambda state: state["next_agent"],                                  # 직전 Supervisor의 State 필드로 다음 Agent 또는 종료 Edge 선택
                                      {**{name: name for name in agents}, "finish": END})                               # Agent 이름은 해당 노드에, finish는 LangGraph 종료점에 연결
        return builder.compile()                                                                                        # 선언한 그래프를 invoke할 수 있게 변환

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
            started = perf_counter()                                                                                    # Agent 실행 직전 경과 시간 측정 시작
            update, conditions = work(state)                                                                            # 튜플 언패킹으로 State 갱신과 추적 전용 조건을 구분
            entry = {"agent": name, "reason": state["route_reason"], "conditions": conditions,                          # 현재 Agent의 배정 이유·입력 조건·소요 시간을 추적 레코드로 묶음
                     "seconds": round(perf_counter() - started, 3)}
            logger.info("Agent %s: %.3fs %s", name, entry["seconds"], conditions)                                       # 요청 로그에 Agent별 경과 시간과 수행 조건 기록
            return {**update, "agent_log": [entry]}                                                                     # 업무 변경값을 펼치고 Reducer에 넘길 로그 한 건을 추가

        return run                                                                                                      # 실행 결과 대신 클로저 함수 자체를 반환

    # ==============================================================
    # Supervisor: 배정 결정. 답변 전과 종료 전에는 모은 근거를 하나로 묶는다
    # ==============================================================
    def supervisor_node(self, state: TradeState) -> dict:
        update = supervisor.decide(state)                                                                               # 외부 호출 없이 현재 상태로 다음 행동을 결정

        if update.pop("assemble", False) and "documents" not in state:                                                  # 내부 조립 플래그를 제거한 뒤 최초 한 번만 문서 묶음을 생성
            update |= self.assemble(state)                                                                              # 수집한 근거·안내를 이번 노드의 State 갱신값에 합침

        if update.get("withheld_reason"):                                                                               # Supervisor가 중단 사유를 결정한 경우 최종 안내 답변도 조립
            update["answer"] = self.closing_answer({**state, **update})                                                 # 이전 State를 복사하고 바로 정한 종료 정보를 우선해 안내 생성
        logger.info("Supervisor: next=%s (%s)", update["next_agent"], update["route_reason"])                           # 선택한 목적지와 업무 이유를 단계 로그에 남김
        return update                                                                                                   # State 변경값만 반환해 LangGraph가 기존 State와 병합

    # ==============================================================
    # 검색·그래프 추가 조회·관세율 근거를 합쳐 답변과 화면에 전달
    # 세 목록을 같은 순서로 펼친다. 문서 ID가 같은 경우 dict에서 마지막 문서 값으로 합친다.
    # 통합 문서 목록으로 정책 안내를 다시 구성하고 기존 제한과 검색 자료 제한을 전달한다.
    # ==============================================================
    def assemble(self, state: TradeState) -> dict:
        found = [*(state.get("evidence") or []), *(state.get("graph_documents") or []), *(state.get("tariffs") or [])]  # Oracle 검색, Graph 원문 재조회, 관세 조회 결과를 순서대로 합침
        documents = list({doc["id"]: doc for doc in found}.values())                                                    # ID를 키로 묶어 동일한 결정 원문을 여러 번 답변에 보내지 않음
        notices = self.search.policy.usage_notices(documents)                                                           # 최종 답변에 들어갈 실제 출처별 이용 조건을 구성

        if state.get("hs_candidates") or state.get("code_names"):                                                       # HS 후보나 품명 결과를 사용했을 때만 품명 판본 안내 확인
            notices += self.search.edition_notices(state["reference"]["evaluated_date"])                                # 검색에 사용한 HS 품명 판본이 요청 기준일을 벗어났는지 고지 추가
        return {"documents": documents, "usage_notices": notices,                                                       # 다음 Agent와 화면에 전달할 통합 문서·안내·제한 State 조각 반환
                "restrictions": [*state["restrictions"], *(state.get("restricted_data") or [])]}                        # 계획 단계와 검색 단계의 정책 제한 사유를 하나의 목록으로 결합

    # ==============================================================
    # 보류 사유에 맞는 안내 첫 문장과 제한·누락 목록을 한 문자열로 조립
    # ==============================================================
    def closing_answer(self, state: dict) -> str:
        messages = [item["message"] for item in state.get("restrictions") or []]                                        # 정책 제한 객체에서 사용자에게 표시할 문장만 추출
        head = POLICY_WITHHELD_ANSWER if messages else WITHHELD_ANSWER                                                  # 제한이 있으면 정책 보류 문구를, 없으면 일반 보류 문구를 선택
        return "\n".join([head, *(f"- {text}" for text in [*messages, *(state.get("gaps") or [])])])                    # 제한 사유와 검색 누락을 글머리표로 붙여 종료 안내 생성

    # ==============================================================
    # Agent 별 작업. (State 갱신, 추적용 실행 조건) 을 돌려준다
    # ==============================================================
    def plan_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("질문 분석 중")                                                                                        # 화면에 분석 단계 진행 상황을 알림
        planned = self.planner.plan(state["question"])                                                                  # Planner가 질문에서 분석·검색 계획·기준일을 만들도록 위임
        return planned, {"analysis": planned["analysis"], "plan": planned["plan"],                                      # 업무 State 변경과 실행 추적용 요약을 각각 반환
                         "evaluated_date": planned["reference"]["evaluated_date"]}

    # ==============================================================
    # 분석된 검색 문장으로 결정 사례·해석 규정을 찾고 검색 조건을 기록
    # ==============================================================
    def retrieval_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("공식 품목분류 사례 검색 중")                                                                                # 공식 분류 사례 검색 단계를 UI에 알림
        analysis = QuestionAnalysis(**state["analysis"])                                                                # 분석 dict의 키를 이름 있는 인자로 펼쳐 검증된 모델로 복원
        found = self.search.find_evidence(state["question"], analysis)                                                  # 정규화된 질문 분석을 검색 Service에 전달해 원문 근거 취득
        return found, {"search_query": analysis.search_query, "vector_top_k": SEARCH_TOP_K,                             # 실행 조건 로그에 검색 문장과 각 검색 후보 상한을 기록
                       "keyword_top_k": SEARCH_TOP_K, "fused_top_k": FUSED_TOP_K,
                       "document_ids": [doc["id"] for doc in found["evidence"]]}

    # ==============================================================
    # Graph Agent의 입력을 Neo4j 탐색에 넘기고 Oracle 결정 근거와 추적을 State에 추가
    # 입력은 질문·구조화 분석·기존 Oracle 결정 근거·계획된 탐색 종류·이번 요청의 데이터 사용 정책이다.
    # 반환은 graph와 graph_documents가 든 상태 변경값, 시작 연번·종류별 경로 수·근거 ID를 담은 로그 조건이다.
    # region Graph Agent의 입력을 Neo4j 탐색에 넘기고 Oracle 결정 근거와 추적을 State에 추가
    # 실패하거나 정책상 제한되면 gaps에 사유를 넣는다. 기존 Oracle 근거를 이 노드에서 지우지 않는다.
    # 새로 읽은 결정의 HS 품명을 기존 code_names에 덧붙인다. Graph Agent는 답변 문장을 생성하지 않는다.
    # endregion
    # ==============================================================
    def graph_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("결정 간 관계 탐색 중")                                                                                   # 화면에 Graph Agent 실행 단계를 알림
        analysis = QuestionAnalysis(**state["analysis"])                                                                # 분석 dict의 키를 이름 있는 인자로 펼쳐 검증된 모델로 복원
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                                   # 품목번호 후보 선정에는 결정 사례만 전달
        found = self.graph.explore(state["question"], analysis, cases, state["plan"]["graph"], self.search.policy)      # 그래프 탐색과 Oracle 추가 조회에 검색 때와 같은 정책 전달
        trace = found["graph"]                                                                                          # DONE·FAILED·RESTRICTED와 시작점·경로가 들어 있는 추적 dict

        if trace["status"] == "FAILED":                                                                                 # 그래프 장애는 확인하지 못한 관계 안내로 남김
            found["gaps"] = ["그래프 탐색에 실패해 결정 사이의 관계는 확인하지 못했습니다."]                                                      # 관계 확인 실패를 답변 생성 시 빠뜨리지 않도록 누락 사유에 추가
        elif trace["status"] == "RESTRICTED":                                                                           # 허용된 결정 원천이 없으면 탐색 생략 사유를 남김
            found["gaps"] = ["데이터 사용 정책에 따라 그래프 탐색을 하지 않았습니다."]                                                         # 정책 제한을 그래프 검색 결과 부족과 구분해 안내
        code_names = {**(state.get("code_names") or {}), **self.search.code_names(found["graph_documents"])}            # 기존 이름 사전을 복사하고 추가 결정의 HS 품명을 같은 키로 병합
        return ({**found, "code_names": code_names},                                                                    # graph trace·추가 문서와 품명 사전을 State 갱신값으로 반환
                {"traversals": state["plan"]["graph"], "status": trace["status"],
                 "start_entries": trace["start_entries"],
                 "paths": {step["name"]: len(step["paths"]) for step in trace["traversals"]},
                 "document_ids": [doc["id"] for doc in found["graph_documents"]]})

    # ==============================================================
    # 정형 조회를 실행하고 앞 Agent가 남긴 누락 안내와 새 관세율 조회 안내를 합침
    # 질문의 번호 또는 선정 후보를 사용하며, 후보 선정에 전달하는 사례는 Retrieval Agent의 evidence에서 읽는다.
    # ==============================================================
    def data_work(self, state: TradeState) -> tuple[dict, dict]:
        analysis = QuestionAnalysis(**state["analysis"])                                                                # Planner가 저장한 구조화 dict를 검증된 분석 객체로 복원
        cases = [doc for doc in state.get("evidence") or [] if doc["kind"] == "case"]                                   # 품목 후보 생성에 필요한 결정 사례만 검색 근거에서 선택
        candidates = []                                                                                                 # 계획에서 HS 선택을 요구할 때만 아래에서 목록을 채움

        if state["plan"]["hs_selection"]:                                                                               # Planner가 후보 선택이 필요하다고 표시한 질문만 모델 후보 단계 수행
            self.progress("품목번호 후보 확인 중")                                                                               # 후보 추출 단계의 화면 진행 상태 갱신
            candidates = self.search.hs_candidates(state["question"], analysis, cases)                                  # 사례 결정 번호와 품명 검색 결과에서 후보를 고름
        self.progress("국가별 관세율 확인 중")                                                                                   # 검색 계획과 무관하게 요청한 관세율 조회 단계 표시
        restricted = {item["territory"]: item for item in state["restrictions"]}                                        # 관세 영역 코드를 키로 묶어 해당 영역의 정책 사유를 찾게 함
        tariffs, gaps = self.search.tariffs(analysis, candidates, state["reference"]["evaluated_date"], restricted)     # 정책 허용 영역과 기준일로 SQL 근거 및 누락 안내 취득
        gaps = [*(state.get("gaps") or []), *gaps]                                                                      # 앞 Agent 가 남긴 "확인하지 못한 것" 유지
        return ({"hs_candidates": candidates, "tariffs": tariffs, "gaps": gaps},                                        # 후보·관세율·누락을 State로 전달하고 별도 추적 조건을 반환
                {"importers": analysis.importers, "hs_codes": analysis.hs_codes,
                 "candidates": [item["hs6"] for item in candidates],
                 "evaluated_date": state["reference"]["evaluated_date"],
                 "document_ids": [doc["id"] for doc in tariffs]})

    # ==============================================================
    # Oracle 근거에 연결된 그래프 관계 설명을 보조 입력으로 보내 답변을 생성
    # 근거를 확보한 경로만 relations_of로 추린 뒤 질문·문서·후보·누락 안내와 함께 전달한다.
    # 모델의 보류 신호를 받으면 보류 상태로 끝내고 일반 답변은 코드 검사로 넘긴다.
    # ==============================================================
    def answer_work(self, state: TradeState) -> tuple[dict, dict]:
        self.progress("답변 생성 및 검증 중")                                                                                   # UI 진행 단계 표시; 이 Node 뒤에는 별도 코드 검사가 실행됨
        gaps = [*(item["message"] for item in state["restrictions"]), *(state.get("gaps") or [])]                       # 정책 제한 및 세율 자료 누락을 모델 입력용 목록으로 합침
        answer = self.answer.generate(self.answer.build_prompt(                                                         # 그래프 관계는 확정 근거가 있는 것만 추려 보조 정보로 함께 전달
            state["question"], state["documents"], state.get("hs_candidates") or [], gaps,
            state.get("code_names") or {}, relations_of(state.get("graph"))))
        conditions = {"document_ids": [doc["id"] for doc in state["documents"]]}                                        # 실행 추적에 모델에게 전달한 근거 문서 ID 기록

        if answer.startswith(WITHHOLD_MARK):                                                                            # 근거가 질문에 맞지 않는다고 판단한 경우
            reason = answer.removeprefix(WITHHOLD_MARK).strip()                                                         # 내부 보류 신호만 제거하고 모델이 작성한 사유를 정리
            return ({"status": "WITHHELD", "withheld_reason": "LLM_WITHHELD",                                           # 모델 보류 신호를 종료 State로 변환하며 코드 검사로 진행하지 않음
                     "answer": f"{WITHHELD_ANSWER}\n\n{reason}"}, conditions)
        return {"answer": answer}, conditions                                                                           # 답변 본문과 추적 조건을 별도로 반환

    # ==============================================================
    # 코드 검사를 통과한 답변에 원천 이용 조건과 그래프 후보 주의 문구를 붙임
    # 검사 문제가 있으면 모델 답변 대신 보류 문구와 위반 내용을 반환한다.
    # ==============================================================
    def check_work(self, state: TradeState) -> tuple[dict, dict]:
        candidates = state.get("hs_candidates") or []                                                                   # 검색 전용 등 후보 키가 없는 State는 빈 후보 목록으로 검사
        problems = check_answer(state["answer"], state["question"], state["documents"], candidates)                     # LLM 검증 호출 없이 답변 주장과 입력 근거를 대조
        conditions = {"checks": "check_answer", "problems": len(problems)}                                              # 검사 종류와 오류 개수만 Agent 실행 조건에 보관

        if problems:                                                                                                    # 통과하지 못한 답변은 반환하지 않는다
            logger.warning("응답 보류: %s\n보류한 답변:\n%s", problems, state["answer"])                                         # 원인 확인용 (화면에는 없음)
            return ({"status": "WITHHELD", "withheld_reason": "CHECK_FAILED", "problems": problems,                     # 코드 검사 실패 내용을 남기고 모델 답변은 보류 문구로 대체
                     "answer": WITHHELD_ANSWER}, conditions)
        return ({"status": "ANSWERED", "notices": [*state["usage_notices"],                                             # 검증 통과 때만 이용 조건·그래프 후보 안내를 사용자에게 전달
                                                   *build_notices(state["documents"], candidates, state["reference"]),
                                                   *graph_notices(state.get("graph"))]},
                conditions)
