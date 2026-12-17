"""Controller: Multi-Agent GraphRAG 요청에 필요한 객체를 조립합니다.

    answer_trade_graph_question()      화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ TradeGraphController.answer         공통 처리는 부모 RequestController (request_controller.py)
           ├ create_resources          Oracle Repository, Neo4j Repository
           └ build_workflow            Agent Service 들을 만들어 워크플로에 전달
처리 중에 데이터 사용 정책이 바뀌면 이전 정책으로 만든 결과를 모두 버립니다.
추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_project_graph/ 의 sql.log, cypher.log, trace.jsonl 을 잇습니다.
"""

import json                                                                                                               # 요청 기록을 JSON Lines의 한 행으로 직렬화

from common.query_log_config import logged_request                                                                        # SQL·Cypher 쿼리 로그를 요청 ID와 연계

from ..config import CYPHER_LOG_PATH, LOG_DIR, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH                                      # 업무·실행 모듈 이름 및 로컬 요청·쿼리 기록 위치
from .request_controller import RequestController                                                                         # 자원 준비·Workflow 호출·정리의 상위 요청 템플릿
from ..tracing import get_client, trace_request                                                                           # 요청 Trace와 현재 관측 메타데이터 기록
from ..service.trade_answer_service import CITATION, TradeAnswerService                                                   # 답변 생성과 답변에서 인용 ID를 찾는 정규식
from ..repository.trade_graph_repository import TradeGraphRepository                                                      # Neo4j의 고정 Mapper 조회와 연결 관리
from ..service.trade_graph_search_service import TradeGraphSearchService                                                  # Graph Agent의 관계 탐색과 Oracle 원문 연결
from ..service.trade_guard_service import TradeGuardService                                                               # 질문·근거·검증된 답변의 안전 검사
from ..service.trade_planner_service import TradePlannerService                                                           # 질문 분석·검색 계획과 재검색 계획
from ..repository.trade_repository import TradeRepository                                                                 # Oracle 검색 원문과 정책·세율 조회
from ..service.trade_search_service import TradeSearchService                                                             # Oracle 검색과 HS 후보 선택
from ..service.trade_verification_service import TradeVerificationService                                                 # 답변 정책·근거 대조와 후보 오인 검사
from ..service.trade_workflow_service import TradeWorkflowService                                                         # StateGraph 노드 등록과 Agent 실행

POLICY_CHANGED_ANSWER = "처리 중에 데이터 사용 정책이 바뀌어 결과를 버렸습니다. 다시 질문해 주세요."                                                     # 최종 정책이 최초 검색 시점과 다를 때 기존 근거를 폐기하고 다시 묻도록 안내


# 검색 계층이 만든 항목과, 값이 없거나 버려야 할 때의 빈 값
SEARCH_RESULT_EMPTY = {"documents": [], "gaps": [], "hs_candidates": [], "code_names": {}, "restrictions": [],
                       "usage_notices": [], "chunk_hits": [], "target_candidates": {},
                       "target_evidence": {}, "graph_documents": []}                                                      # 차단·보류할 때 화면에 노출하지 않을 검색 및 그래프 자료의 빈 형태
TECHNIQUE_MESSAGE = "고급 검색 기법은 아직 새 검색 계층에 연결하지 않았습니다."                                                                   # 미연결 technique 인자를 받았을 때 요청을 중단할 안내


# ==============================================================
# 직접 검증용 추적 기록: 요청 한 건의 Agent 경로·선택 사유, 그래프 경로, 근거 ID, 검증·복구를 JSON 한 줄로 남긴다
# 로컬 trace.jsonl에 요청별 질문·배정·그래프 경로·검증 이력을 한 줄 추가
# SQL·Cypher 로그와 같은 요청 ID를 쓰며, 이 파일 기록 경로는 외부 Langfuse 원문 전송 토글과 별개다.
# ==============================================================
def write_trace(question: str, result: dict) -> None:
    record = {"request_id": result["request_id"], "question": question, "status": result["status"],
              "reason": result.get("withheld_reason") or result.get("blocked_reason"),
              "agents": result["agent_log"], "graph": result["graph"],
              "evidence_ids": [doc["id"] for doc in result["documents"]], "cited_ids": result["cited_ids"],
              "verifications": result["verification_history"], "recovery": result["recovery"]}                            # 원문 전체 대신 요청 판정·근거 ID·실행 이력을 추적용 한 행으로 구성
    LOG_DIR.mkdir(parents=True, exist_ok=True)                                                                            # 첫 요청에서도 부모 폴더가 없으면 만들고 이미 있으면 재사용

    with open(LOG_DIR / "trace.jsonl", "a", encoding="utf-8") as file:                                                    # append 모드로 앞 요청 기록을 보존하고 블록 종료 시 파일 정리
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")                                            # 한글을 유지하고 JSON 기본 타입이 아닌 값은 문자열로 변환


# ==============================================================
# Oracle과 Neo4j 의존 객체를 조립하고 GraphRAG 응답의 정책을 최종 확인
# ==============================================================
class TradeGraphController(RequestController):
    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    repository: TradeRepository                                                                                           # Workflow 조립 시 생성한 Oracle 조회 객체. 응답 반환 직전에 정책을 다시 읽음
    search: TradeSearchService                                                                                            # 현재 요청이 처음 로딩한 정책과 실제 검색 근거를 관리

    MODE = "GraphRAG"                                                                                                     # 공통 요청 로그에서 프로젝트 실행 모드를 구분

    # ==============================================================
    # 공통 요청 템플릿을 실행
    # 현재 진입점은 truthy technique 요청을 자원 조립 전에 거절한다.
    # ==============================================================
    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
        if technique:                                                                                                     # 고급 검색 보조 코드가 현재 GraphRAG Workflow에 연결되지 않음
            raise NotImplementedError(TECHNIQUE_MESSAGE)                                                                  # 현재 Controller가 지원하지 않는 실행 선택을 명시적으로 거절
        return super().answer(question, search_only=search_only)                                                          # 상위 클래스에서 환경 세팅과 자원 정리를 수행

    # ==============================================================
    # 요청에서 사용할 Oracle·Neo4j Repository를 위치 순서대로 반환
    # ==============================================================
    def create_resources(self) -> list:
        return [TradeRepository(), TradeGraphRepository()]                                                                # Oracle과 Neo4j 객체를 고정 순서로 반환하되 Neo4j Driver는 첫 조회에 생성

    # ==============================================================
    # 검색, 그래프, 답변, 검증과 Guard Service를 조립해 Workflow에 전달
    # Graph Search Service는 Oracle Repository와 Neo4j Repository를 함께 받아 관계에 대응하는 원문을 읽을 수 있다.
    # ==============================================================
    def build_workflow(self, client, repository, graph) -> TradeWorkflowService:
        search = TradeSearchService(client, repository)                                                                   # Planner와 Retrieval Agent가 같은 정책 스냅샷을 쓰는 검색 객체 구성
        self.repository, self.search = repository, search                                                                 # 최종 정책 서명 비교에도 같은 두 인스턴스를 사용
        return TradeWorkflowService(TradePlannerService(client, search), search,
                                    TradeGraphSearchService(repository, graph), TradeAnswerService(client),
                                    TradeVerificationService(client), TradeGuardService())                                # 질문 분석·Oracle 검색·Neo4j 탐색·답변·검증·Guard 의존 객체를 Workflow에 주입

    # ==============================================================
    # 공통 응답에 그래프·판정 이력을 추가하고 최종 정책 서명으로 결과를 재확인
    # 차단·범위 밖의 경우 그래프 추적과 근거를 화면 결과에서 제거한다.
    # ==============================================================
    def build_result(self, state: dict) -> dict:
        result = super().build_result(state)                                                                              # 상위 요청 결과에 기본 상태·답변·실행 단계 포함
        hidden = result["status"] == "BLOCKED" or state.get("withheld_reason") == "out_of_scope"                          # 안전 차단이나 범위 밖 질문에는 검색 자료를 결과에서 감춤
        result |= {key: empty if hidden else state.get(key) or empty for key, empty in SEARCH_RESULT_EMPTY.items()}       # dict 컴프리헨션으로 필드마다 종료 상태에 맞는 빈 값이나 기존 값 선택
        result |= {"analysis": state.get("analysis"), "plan": state.get("plan"), "reference": state.get("reference"),
                   "agent_log": state.get("agent_log", []), "llm_usage": state.get("llm_usage"),
                   "recovery": state.get("recovery"), "graph": None if hidden else state.get("graph"),
                   "verification_history": state.get("verification_history", [])}                                         # 그래프 추적·Supervisor 이력·Verification 이력을 응답 계약에 병합
        if self.repository.load_policy().signature != self.search.policy.signature:                                       # 처리 중 정책 변경 시 이전 정책으로 마련한 그래프·근거를 포함해 응답을 정리
            result |= SEARCH_RESULT_EMPTY | {"status": "WITHHELD", "withheld_reason": "POLICY_CHANGED",
                                             "answer": POLICY_CHANGED_ANSWER, "notices": [], "verification": None,
                                             "graph": None, "verification_history": []}                                   # 정책 변경 시 검색 결과·그래프·검증 기록을 모두 폐기
        get_client().update_current_span(metadata={                                                                       # 상태·종료 사유·복구·사용량을 요청의 외부 추적 메타데이터에 추가
            "status": result["status"], "end_reason": result.get("withheld_reason") or result.get("blocked_reason"),
            "recovery": result["recovery"], "llm_usage": result["llm_usage"]})
        return result                                                                                                     # 최종 정책 확인과 trace 메타데이터 기록 후 Controller 응답 반환


# ==============================================================
# CLI·Streamlit·평가가 호출하는 단일 질문 진입점
# 바깥 요청 로그 데코레이터와 안쪽 Trace 데코레이터 아래 답변 실행·인용 ID 추출·로컬 기록을 수행한다.
# ==============================================================
@logged_request(LOG_PROJECT, LOG_MODULE, TradeGraphController.MODE, sql_file=SQL_LOG_PATH, cypher_file=CYPHER_LOG_PATH)
@trace_request
def answer_trade_graph_question(question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
    result = TradeGraphController().answer(question, search_only=search_only, technique=technique)                        # Controller가 요청 단위 자원·Workflow·최종 정책 검사를 수행
    result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(result["answer"])))
                           if result["status"] == "ANSWERED" else [])                                                     # 답변 상태일 때만 인용 ID를 첫 등장 순서대로 추출
    write_trace(question.strip(), result)                                                                                 # 질문과 결과를 로컬 검증 기록에 함께 남김
    return result                                                                                                         # CLI·화면·평가 호출부에 GraphRAG 결과 전달
