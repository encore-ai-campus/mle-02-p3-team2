"""Controller: Multi-Agent GraphRAG 요청에 필요한 객체를 조립합니다.

    answer_trade_graph_question()      화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ TradeGraphController.answer         입력 확인 → 자원 생성 → Workflow 실행 → 결과 조립 → 자원 정리를 이 클래스가 직접 수행
           ├ create_repositories       Oracle Repository, Neo4j Repository
           ├ create_workflow           Agent Service 들을 만들어 워크플로에 전달
           ├ build_result              결과 조립과 최종 정책 서명 확인
           └ close_resources           Repository·Client 정리
처리 중에 데이터 사용 정책이 바뀌면 이전 정책으로 만든 결과를 모두 버립니다.
추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_project_graph/ 의 sql.log, cypher.log, trace.jsonl 을 잇습니다.
"""

import logging                                                                                                            # 실패한 단계와 예외 종류, 전체 처리 시간을 남기는 로거
from time import perf_counter                                                                                             # 시스템 시각 보정의 영향을 받지 않는 경과 시간 측정

from langfuse import get_client as get_trace_client                                                                       # 현재 Trace 식별자와 조회 URL 읽기(span 메타데이터용 get_client 와 구분되는 읽기 전용 참조)

import json                                                                                                               # 요청 기록을 JSON Lines의 한 행으로 직렬화

from common.query_log_config import load_project_environment, log_request, logged_request                                 # 프로젝트 환경 설정 로드와 요청 로그 컨텍스트, 진입점 요청 로그 데코레이터

from ..config import CYPHER_LOG_PATH, LOG_DIR, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH                                      # 업무·실행 모듈 이름 및 로컬 요청·쿼리 기록 위치
from ..tracing import OpenAI, describe_request, get_client, record_text, trace_request                                    # 추적 설정별 OpenAI 구현, Trace 메타데이터 기록 함수, 요청 Trace 데코레이터
from ..model.agent_state_model import TradeState                                                                          # Workflow 최종 State 자료형
from ..model.trade_result_model import TradeResult                                                                        # 화면·CLI 에 돌려주는 결과 자료형
from ..service.trade_answer_service import CITATION, TradeAnswerService                                                   # 답변 생성과 답변에서 인용 ID를 찾는 정규식
from ..repository.trade_graph_repository import TradeGraphRepository                                                      # Neo4j의 고정 Mapper 조회와 연결 관리
from ..service.trade_graph_search_service import TradeGraphSearchService                                                  # Graph Agent의 관계 탐색과 Oracle 원문 연결
from ..service.trade_guard_service import TradeGuardService                                                               # 질문·근거·검증된 답변의 안전 검사
from ..service.trade_planner_service import TradePlannerService                                                           # 질문 분석·검색 계획과 재검색 계획
from ..repository.trade_repository import TradeRepository                                                                 # Oracle 검색 원문과 정책·세율 조회
from ..service.trade_search_service import TradeSearchService                                                             # Oracle 검색과 HS 후보 선택
from ..service.trade_verification_service import TradeVerificationService                                                 # 답변 정책·근거 대조와 후보 오인 검사
from ..service.trade_workflow_service import TradeWorkflowService                                                         # StateGraph 노드 등록과 Agent 실행

logger = logging.getLogger(__name__)                                                                                      # 공통 요청 처리의 실패 단계와 자원 정리 시간을 남기는 로거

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
def write_trace(question: str, result: TradeResult) -> None:
    record: dict[str, object] = {"request_id": result["request_id"], "question": question, "status": result["status"],
                                 "reason": result.get("withheld_reason") or result.get("blocked_reason"),
                                 "agents": result["agent_log"], "graph": result["graph"],
                                 "evidence_ids": [doc["id"] for doc in result["documents"]], "cited_ids": result["cited_ids"],
                                 "verifications": result["verification_history"], "recovery": result["recovery"]}         # 원문 전체 대신 요청 판정·근거 ID·실행 이력을 추적용 한 행으로 구성
    LOG_DIR.mkdir(parents=True, exist_ok=True)                                                                            # 첫 요청에서도 부모 폴더가 없으면 만들고 이미 있으면 재사용

    with open(LOG_DIR / "trace.jsonl", "a", encoding="utf-8") as file:                                                    # append 모드로 앞 요청 기록을 보존하고 블록 종료 시 파일 정리
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")                                            # 한글을 유지하고 JSON 기본 타입이 아닌 값은 문자열로 변환


# ==============================================================
# 요청 한 건의 입력 확인 → 자원 생성 → Workflow 조립·실행 → 결과 조립 → 자원 정리를 직접 수행하는 Controller
# Oracle·Neo4j Repository 두 개를 만들고, 응답 직전에 최신 데이터 사용 정책으로 결과를 다시 확인한다.
# 상속 없이 이 클래스만 읽으면 요청 처리 전체를 Ctrl+클릭으로 따라갈 수 있다. 값은 인자로 전달하고 인스턴스에 요청 상태를 두지 않는다.
# ==============================================================
class TradeGraphController:
    MODE = "GraphRAG"                                                                                                     # 공통 요청 로그에서 프로젝트 실행 모드를 구분

    # ==============================================================
    # 요청 한 건 실행
    # status: SEARCH_ONLY, ANSWERED(검증 통과), WITHHELD(근거 부족·검증 실패·범위 밖), BLOCKED(안전 정책 차단)
    # 실행 오류는 예외로 전달한다. 안전성 검사를 실행하지 못하면 답변 없이 RuntimeError("guard_unavailable").
    # region 요청 한 건 실행
    # 입력은 질문, 검색 전용 여부, 선택적 기법이며 * 뒤의 인자는 이름으로만 지정한다.
    # 반환값에는 요청 ID와 추적이 활성화된 경우 Trace 식별 정보가 포함된다.
    # technique 는 공개 시그니처 호환을 위해 유지하며, 값이 있으면 입력 정리·자원 생성 전에 NotImplementedError 로 거절한다.
    # 고급 RAG 기법은 새 검색 계층에 연결되지 않았다. Trace 메타데이터에는 technique=None 으로 기록한다.
    # endregion
    # ==============================================================
    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None) -> TradeResult:
        if technique:                                                                                                     # 고급 검색 보조 코드가 현재 Workflow에 연결되지 않아 요청을 거절
            raise NotImplementedError(TECHNIQUE_MESSAGE)                                                                  # 미연결 기능 요청은 Oracle·LLM 자원을 만들기 전에 호출자에게 알림

        question = question.strip()                                                                                       # 공백만 입력한 요청을 빈 문자열과 같은 조건으로 검증

        if not question:                                                                                                  # 양끝 공백을 제거한 결과가 비면 자원 생성 전에 입력 오류 반환
            raise ValueError("질문을 입력하세요.")                                                                                # 빈 질문은 ValueError 로 호출자에게 알림

        load_project_environment()                                                                                        # Client 또는 Repository 생성 전에 프로젝트 환경 설정 로드
        started = perf_counter()                                                                                          # 자원 조립부터 정리까지 포함하는 전체 실행 시간의 측정 시작점

        with log_request(LOG_PROJECT, LOG_MODULE, self.MODE, question) as request:                                        # 요청 로그 컨텍스트가 요청 ID의 수명과 로그 연결을 관리
            describe_request(request.request_id, search_only=search_only, technique=None)                                 # 파일 로그의 요청 ID를 현재 Trace와 연결(technique은 항상 None)
            record_text(question=question)                                                                                # 평가·시연 설정일 때만 질문 원문 기록
            repository: TradeRepository | None = None                                                                     # 조립 중 실패해도 닫을 Oracle Repository 유무를 구분
            graph: TradeGraphRepository | None = None                                                                     # 닫아야 하는 Neo4j Repository. 두 Repository가 모두 만들어진 뒤에만 채워진다
            client: OpenAI | None = None                                                                                  # 조립 중 실패해도 닫을 Client 유무를 구분
            workflow: TradeWorkflowService | None = None                                                                  # 오류 로그의 실행 단계(stage) 확인용

            # --------------------------------------------------------------
            # 요청 자원 수명
            # Repository 생성 시점과 실제 연결 시점은 다르다. Workflow를 만든 뒤 실행하며 정상 반환과 오류 모두 finally에서 정리 경로로 진입한다.
            # --------------------------------------------------------------
            try:
                repository, graph = self.create_repositories()                                                            # Oracle·Neo4j Repository를 함께 생성(둘 다 만들어진 뒤에만 변수에 대입)
                client = OpenAI(max_retries=0, timeout=30.0)                                                              # 요청마다 Client를 만들고 SDK 자동 재시도 없이 호출당 제한 시간을 적용
                search: TradeSearchService = TradeSearchService(client, repository)                                       # Planner와 Retrieval Agent가 같은 정책 스냅샷을 쓰는 검색 객체
                workflow = self.create_workflow(client, repository, graph, search)                                        # Agent Service를 조립한 Workflow 생성
                state: TradeState = workflow.run(question, search_only)                                                   # Agent 실행과 분기는 조립한 Workflow에 위임
                result: TradeResult = self.build_result(state, repository, search)                                        # 화면·CLI가 읽을 결과 조립과 최종 정책 서명 확인
                trace_id: str | None = get_trace_client().get_current_trace_id()                                          # 추적을 사용하지 않으면 ID가 없을 수 있음
                result |= {"request_id": request.request_id, "trace_id": trace_id,                                        # 파일 로그 요청 ID와 추적이 활성화된 경우의 Trace 조회 정보를 응답에 추가
                           "trace_url": get_trace_client().get_trace_url(trace_id=trace_id) if trace_id else None}
                record_text(answer=result.get("answer"))                                                                  # 사용자 응답 원문은 현재 추적 설정이 허용할 때만 기록
                return result                                                                                             # 결과 변환과 요청 식별자 연결이 끝난 최종 응답 반환
            except Exception as error:
                logger.error("실행 실패: stage=%s type=%s",                                                                   # 오류 문구에 섞일 수 있는 비밀값 제외
                             workflow.stage if workflow else "setup", type(error).__name__)
                raise                                                                                                     # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달
            finally:
                self.close_resources(repository, graph, client)                                                           # 생성된 Repository들과 Client를 만든 순서대로 정리
                logger.info("전체 실행: %.3fs", perf_counter() - started)                                                     # setup부터 성공·실패 후 정리까지 포함한 경과 시간 기록

    # ==============================================================
    # 요청에서 사용할 Oracle·Neo4j Repository를 한 번에 생성
    # 두 객체가 모두 만들어진 뒤에만 호출자가 변수에 대입하므로, 생성 도중 실패하면 반쪽 자원은 정리 대상이 되지 않는다(기존 동작).
    # ==============================================================
    def create_repositories(self) -> tuple[TradeRepository, TradeGraphRepository]:
        return TradeRepository(), TradeGraphRepository()                                                                  # Oracle과 Neo4j 객체를 고정 순서로 반환하되 Neo4j Driver는 첫 조회 때 연결

    # ==============================================================
    # 검색, 그래프, 답변, 검증과 Guard Service를 조립해 Workflow를 만든다
    # Graph Search Service는 Oracle Repository와 Neo4j Repository를 함께 받아 관계에 대응하는 원문을 읽을 수 있다.
    # ==============================================================
    def create_workflow(self, client: OpenAI, repository: TradeRepository, graph: TradeGraphRepository,
                        search: TradeSearchService) -> TradeWorkflowService:
        return TradeWorkflowService(TradePlannerService(client, search), search,                                          # 질문 분석·Oracle 검색·Neo4j 탐색·답변·검증·Guard 의존 객체를 Workflow에 주입
                                    TradeGraphSearchService(repository, graph), TradeAnswerService(client),
                                    TradeVerificationService(client), TradeGuardService())

    # ==============================================================
    # 요청에서 만든 Repository들과 Client를 정리
    # 만들어지지 않은(None) 자원은 건너뛴다. 순서는 Repository → Client 이며 각 close 의 예외는 감싸지 않고 그대로 올린다(기존 동작).
    # ==============================================================
    def close_resources(self, repository: TradeRepository | None, graph: TradeGraphRepository | None, client: OpenAI | None) -> None:
        if repository is not None:                                                                                        # Repository를 만들기 전에 실패했으면 닫을 대상이 없음
            repository.close()                                                                                            # Oracle 세션 등 하위 객체가 소유한 자원을 닫음

        if graph is not None:                                                                                             # Neo4j Repository는 Oracle Repository와 함께 만들어진 경우에만 존재
            graph.close()                                                                                                 # Neo4j Driver를 닫음

        if client is not None:                                                                                            # Client를 만들기 전에 실패했으면 닫을 대상이 없음
            client.close()                                                                                                # 요청이 직접 만든 OpenAI Client 연결을 종료

    # ==============================================================
    # Workflow 종료 State를 공통 응답 형식으로 변환
    # State 키가 아직 없을 수 있어 기본값을 쓰고 차단·범위 밖 결과의 검색 근거와 순위를 숨긴다.
    # ==============================================================
    def build_base_result(self, state: TradeState) -> TradeResult:
        status = state.get("status") or "SEARCH_ONLY"                                                                     # 종료 상태가 없으면 답변 없이 근거만 만든 검색 전용 실행으로 판단
        reason: str | None = state.get("withheld_reason") or (                                                            # 직접 종료 사유가 없으면 검증 Agent의 보류 사유 사용
                               state.get("verification") or {}).get("withheld_reason")
        hidden = status == "BLOCKED" or reason == "out_of_scope"                                                          # 차단·범위 밖 요청은 검색 자료를 반환하지 않는다
        result: TradeResult = {"status": status, "steps": state.get("steps", []),                                         # State 중 화면·CLI가 소비할 키만 기본값과 함께 공통 응답으로 구성
                               "documents": [] if hidden else state.get("documents") or [],
                               "rankings": {} if hidden else state.get("rankings", {}),
                               "hs_codes": state.get("hs_codes", []), "gaps": state.get("gaps", []),
                               "analysis": state.get("analysis"), "notices": state.get("notices", []),
                               "reranking_skipped": state.get("reranking_skipped", False),
                               "vector_used": state.get("vector_used", False)}

        if state.get("advanced"):                                                                                         # 고급 검색 기법의 실행 기록이 있을 때만 선택적으로 결과에 추가
            result["advanced"] = state["advanced"]                                                                        # 기법별 재작성·하위 질문·HyDE 등 해당 모듈이 실제 기록한 값 보존

        if state.get("status"):                                                                                           # 종료 상태가 있는 경우에만 답변·판정·종료 원인을 추가
            result |= {"answer": state["answer"], "verification": state.get("verification"),                              # 상태가 끝난 요청에만 답변과 검증 판정, 종료 원인을 응답에 추가
                       "withheld_reason": reason, "blocked_reason": state.get("blocked_reason")}
        return result                                                                                                     # Controller와 View가 공유할 최종 응답에 요청 식별자·검증·추적 메타데이터를 합친 결과 반환

    # ==============================================================
    # 공통 응답에 그래프·판정 이력을 추가하고 최종 정책 서명으로 결과를 재확인
    # 차단·범위 밖의 경우 그래프 추적과 근거를 화면 결과에서 제거한다.
    # ==============================================================
    def build_result(self, state: TradeState, repository: TradeRepository, search: TradeSearchService) -> TradeResult:
        result: TradeResult = self.build_base_result(state)                                                               # 상위 요청 결과에 기본 상태·답변·실행 단계 포함
        hidden = result["status"] == "BLOCKED" or state.get("withheld_reason") == "out_of_scope"                          # 안전 차단이나 범위 밖 질문에는 검색 자료를 결과에서 감춤
        search_fields: dict = {}                                                                                          # 화면에 보여 줄 검색 자료 필드를 모을 새 dict
        for key, empty in SEARCH_RESULT_EMPTY.items():                                                                    # 필드마다 숨김 여부에 따라 값을 고름
            if hidden:                                                                                                    # 차단·범위 밖 종료이면 근거를 노출하지 않음
                search_fields[key] = empty                                                                                # 빈 기본값으로 대체
            else:
                search_fields[key] = state.get(key) or empty                                                              # State 값이 없거나 비어 있으면 빈 기본값
        result |= search_fields                                                                                           # 검색 자료 필드를 공통 결과에 합침
        result |= {"analysis": state.get("analysis"), "plan": state.get("plan"), "reference": state.get("reference"),
                   "agent_log": state.get("agent_log", []), "llm_usage": state.get("llm_usage"),
                   "recovery": state.get("recovery"), "graph": None if hidden else state.get("graph"),
                   "verification_history": state.get("verification_history", [])}                                         # 그래프 추적·Supervisor 이력·Verification 이력을 응답 계약에 병합
        if repository.load_policy().signature != search.policy.signature:                                                 # 처리 중 정책 변경 시 이전 정책으로 마련한 그래프·근거를 포함해 응답을 정리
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
def answer_trade_graph_question(question: str, *, search_only: bool = False, technique: str | None = None) -> TradeResult:
    result: TradeResult = TradeGraphController().answer(question, search_only=search_only, technique=technique)           # Controller가 요청 단위 자원·Workflow·최종 정책 검사를 수행
    result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(result["answer"])))
                           if result["status"] == "ANSWERED" else [])                                                     # 답변 상태일 때만 인용 ID를 첫 등장 순서대로 추출
    write_trace(question.strip(), result)                                                                                 # 질문과 결과를 로컬 검증 기록에 함께 남김
    return result                                                                                                         # CLI·화면·평가 호출부에 GraphRAG 결과 전달
