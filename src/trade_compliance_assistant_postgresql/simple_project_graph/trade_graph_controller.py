"""Controller: GraphRAG 요청에 필요한 객체를 조립합니다.

    answer_trade_graph_question()      화면·CLI·평가가 부르는 진입점
      └ TradeGraphController.answer    공통 처리는 부모 RequestController (request_controller.py)
           ├ create_resources          PostgreSQL Repository, Neo4j Repository
           ├ build_workflow            Service 와 Supervisor 를 만들어 워크플로에 전달
           └ build_result              graph_paths·strategy·supervisor 를 결과에 추가
"""

from common.query_log_config import logged_request

from .advanced_search_service import AdvancedSearchService
from .config import CYPHER_LOG_PATH, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .request_controller import RequestController
from .tracing import trace_request
from .trade_graph_answer_service import TradeGraphAnswerService
from .trade_graph_repository import TradeGraphRepository
from .trade_graph_search_service import TradeGraphSearchService
from .trade_graph_workflow_service import TradeGraphWorkflowService
from .trade_guard_service import TradeGuardService
from .trade_repository import TradeRepository
from .trade_supervisor_service import TradeSupervisorService
from .trade_verification_service import TradeVerificationService


class TradeGraphController(RequestController):
    MODE = "GraphRAG"

    def create_resources(self) -> list:
        return [TradeRepository(), TradeGraphRepository()]

    def build_workflow(self, client, repository, graph) -> TradeGraphWorkflowService:
        search = TradeGraphSearchService(client, repository, graph)
        return TradeGraphWorkflowService(
            TradeSupervisorService(client), search, AdvancedSearchService(client, search),
            TradeGraphAnswerService(client), TradeVerificationService(client), TradeGuardService())

    def build_result(self, state: dict) -> dict:
        result = super().build_result(state)
        hidden = not result["documents"]                             # 차단·범위 밖이면 경로도 반환하지 않는다
        return result | {"graph_paths": [] if hidden else state.get("graph_paths") or [],
                         "strategy": state.get("strategy"), "supervisor": state.get("decisions", [])}


# technique: None(기본 검색), rewrite, decompose, hyde, crag
@logged_request(LOG_PROJECT, LOG_MODULE, TradeGraphController.MODE, sql_file=SQL_LOG_PATH, cypher_file=CYPHER_LOG_PATH)
@trace_request
def answer_trade_graph_question(question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
    return TradeGraphController().answer(question, search_only=search_only, technique=technique)
