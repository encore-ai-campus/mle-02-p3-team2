"""Controller: 일반 RAG 요청에 필요한 객체를 조립합니다.

    answer_trade_question()            화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ TradeController.answer         공통 처리는 부모 RequestController (request_controller.py)
           ├ create_resources          PostgreSQL Repository
           └ build_workflow            Service 들을 만들어 워크플로에 전달
"""

from common.query_log_config import logged_request

from .advanced_search_service import AdvancedSearchService
from .config import LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .request_controller import RequestController
from .tracing import trace_request
from .trade_answer_service import TradeAnswerService
from .trade_guard_service import TradeGuardService
from .trade_repository import TradeRepository
from .trade_search_service import TradeSearchService
from .trade_verification_service import TradeVerificationService
from .trade_workflow_service import TradeWorkflowService


class TradeController(RequestController):

    def create_resources(self) -> list:
        return [TradeRepository()]

    def build_workflow(self, client, repository) -> TradeWorkflowService:
        search = TradeSearchService(client, repository)
        return TradeWorkflowService(search, AdvancedSearchService(client, search), TradeAnswerService(client),
                                    TradeVerificationService(client), TradeGuardService())


# technique: None(기본 검색), rewrite, decompose, hyde, crag
@logged_request(LOG_PROJECT, LOG_MODULE, TradeController.MODE, sql_file=SQL_LOG_PATH)
@trace_request
def answer_trade_question(question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
    return TradeController().answer(question, search_only=search_only, technique=technique)
