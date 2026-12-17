"""Controller: Multi-Agent RAG 요청에 필요한 객체를 조립합니다.

    answer_trade_question()            화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ TradeController.answer         공통 처리는 부모 RequestController (request_controller.py)
           ├ create_resources          Oracle Repository
           └ build_workflow            Agent Service 들을 만들어 워크플로에 전달
처리 중에 데이터 사용 정책이 바뀌면 이전 정책으로 만든 결과를 모두 버립니다.
"""

from common.query_log_config import logged_request                                                                      # 업무 요청과 SQL 실행을 요청 단위로 묶는 데코레이터

from ..config import LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH                                                              # 요청 로그 구분명과 SQL 로그 경로
from .request_controller import RequestController                                                                       # 자원 초기화·Workflow 호출·정리를 수행하는 상위 클래스
from ..tracing import get_client, trace_request                                                                         # 요청 Trace 데코레이터와 현재 관측 기록 접근
from ..service.trade_answer_service import TradeAnswerService                                                           # 근거를 입력 메시지로 가공하고 답변을 생성
from ..service.trade_guard_service import TradeGuardService                                                             # 질문·근거·검증을 통과한 최종 답변의 안전 검사
from ..service.trade_planner_service import TradePlannerService                                                         # 질문에서 실행 계획과 재검색 계획을 작성
from ..repository.trade_repository import TradeRepository                                                               # Oracle Mapper 실행과 세션 정리를 담당
from ..service.trade_search_service import TradeSearchService                                                           # 사례·규정·HS 후보 및 세율 검색
from ..service.trade_verification_service import TradeVerificationService                                               # 생성 답변의 정책과 근거를 평가
from ..service.trade_workflow_service import TradeWorkflowService                                                       # Supervisor와 Agent 노드를 연결해 실행

POLICY_CHANGED_ANSWER = "처리 중에 데이터 사용 정책이 바뀌어 결과를 버렸습니다. 다시 질문해 주세요."                                                   # 사용 시작·종료 시 정책 서명이 달라진 요청의 고정 응답


# 검색 계층이 만든 항목과, 값이 없거나 버려야 할 때의 빈 값
SEARCH_RESULT_EMPTY = {"documents": [], "gaps": [], "hs_candidates": [], "code_names": {}, "restrictions": [],          # 정책 변경 또는 민감한 종료 상태에서 화면에 노출하지 않을 검색 자료의 빈 기본값
                       "usage_notices": [], "chunk_hits": [], "target_candidates": {},
                       "target_evidence": {}}
TECHNIQUE_MESSAGE = "고급 검색 기법은 아직 새 검색 계층에 연결하지 않았습니다."                                                                 # 지원하지 않는 technique 인자가 들어왔을 때 반환할 예외 메시지


# ==============================================================
# Oracle RAG 요청에 필요한 객체 조립과 최종 응답의 정책 확인을 담당
# ==============================================================
class TradeController(RequestController):

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    repository: TradeRepository                                                                                         # Workflow 조립 시 생성한 Oracle 조회 객체. 응답 반환 직전에 정책을 다시 읽음
    search: TradeSearchService                                                                                          # 현재 요청이 처음 로딩한 정책과 실제 검색 근거를 관리

    # ==============================================================
    # 단일 질문과 검색 전용 옵션을 공통 템플릿으로 전달
    # 현재 진입점은 technique가 설정되면 자원을 만들기 전에 예외를 낸다.
    # ==============================================================
    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
        if technique:                                                                                                   # 고급 검색 보조 코드가 있어도 이 진입점에서는 활성화하지 않음
            raise NotImplementedError(TECHNIQUE_MESSAGE)                                                                # 미연결 기능 요청은 Oracle·LLM 자원을 만들기 전에 즉시 거부
        return super().answer(question, search_only=search_only)                                                        # super()를 통해 상위 구현의 요청·자원 수명 관리 사용

    # ==============================================================
    # 요청에서 사용할 Oracle Repository 한 개를 생성
    # Repository 생성자는 연결을 열지 않고 실제 세션은 조회 시점에 준비된다.
    # ==============================================================
    def create_resources(self) -> list:
        return [TradeRepository()]                                                                                      # RequestController가 순회하며 종료할 요청 소유 Repository 목록

    # ==============================================================
    # Repository·OpenAI Client를 각 Agent Service에 조립하고 Workflow에 주입
    # 검색과 정책 재확인에 같은 Repository를 쓴다. 노드 등록과 실행은 Workflow에 맡긴다.
    # ==============================================================
    def build_workflow(self, client, repository) -> TradeWorkflowService:
        search = TradeSearchService(client, repository)                                                                 # Agent가 공유할 검색 객체에 Client와 동일 Repository를 주입
        self.repository, self.search = repository, search                                                               # 한 번 만든 객체를 최종 응답의 정책 서명 검사에서도 재사용
        return TradeWorkflowService(TradePlannerService(client, search), search, TradeAnswerService(client),            # 같은 요청의 Client·검색 객체를 Planner·답변·검증 Agent에 주입
                                    TradeVerificationService(client), TradeGuardService())

    # ==============================================================
    # 공통 응답에 검색·Agent 필드를 추가하고 최신 정책과 비교
    # 정책 서명이 달라지면 검색 필드 비움 값으로 덮고 고정 정책 보류 응답을 만든다.
    # ==============================================================
    def build_result(self, state: dict) -> dict:
        result = super().build_result(state)                                                                            # 공통 상태·Trace 필드를 먼저 만들고 무역 검색 전용 결과를 이어 붙임
        hidden = result["status"] == "BLOCKED" or state.get("withheld_reason") == "out_of_scope"                        # 차단 또는 업무 범위 밖일 때 근거 관련 필드를 노출하지 않을 조건
        result |= {key: empty if hidden else state.get(key) or empty for key, empty in SEARCH_RESULT_EMPTY.items()}     # dict 컴프리헨션으로 화면 필드마다 보존할 값 또는 빈 기본값을 선택
        result |= {"analysis": state.get("analysis"), "plan": state.get("plan"), "reference": state.get("reference"),   # 검색 설명과 Agent 실행 기록을 공통 반환 형식에 추가
                   "agent_log": state.get("agent_log", []), "llm_usage": state.get("llm_usage"),
                   "recovery": state.get("recovery")}
        if self.repository.load_policy().signature != self.search.policy.signature:                                     # 처리 도중 정책이 갱신됐는지 최신 조회 결과와 최초 사용 정책을 비교
            result |= SEARCH_RESULT_EMPTY | {"status": "WITHHELD", "withheld_reason": "POLICY_CHANGED",                 # 정책이 바뀌면 이전 서명으로 수집한 근거·후보·답변 보조 자료를 모두 비움
                                             "answer": POLICY_CHANGED_ANSWER, "notices": [], "verification": None}
        get_client().update_current_span(metadata={                                                                     # 사용자 원문 대신 종료 상태·복구 모드·사용량을 요청 관측에 추가
            "status": result["status"], "end_reason": result.get("withheld_reason") or result.get("blocked_reason"),
            "recovery": result["recovery"], "llm_usage": result["llm_usage"]})
        return result                                                                                                   # 실행 시점과 반환 시점의 정책이 같을 때만 결과 전달


# ==============================================================
# CLI·Streamlit·평가의 단일 질문 진입점
# 데코레이터는 아래부터 적용된다. 호출은 바깥쪽 요청 로그 래퍼에서 시작해 안쪽 Trace 래퍼로 들어간다.
# ==============================================================
@logged_request(LOG_PROJECT, LOG_MODULE, TradeController.MODE, sql_file=SQL_LOG_PATH)
@trace_request
def answer_trade_question(question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
    return TradeController().answer(question, search_only=search_only, technique=technique)                             # 함수형 진입점의 옵션을 객체 Controller에 전달하고 응답 반환
