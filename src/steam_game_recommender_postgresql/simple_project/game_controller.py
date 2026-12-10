"""Controller: 일반 RAG 요청에 필요한 객체를 조립합니다.

    recommend_games()                  화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ GameController.recommend       공통 처리는 부모 RequestController (request_controller.py)
           ├ create_repository         Oracle Repository
           └ build_workflow            Service 들을 만들어 워크플로에 전달
"""

from common.query_log_config import logged_request  # 파일 쿼리 로그의 요청 구분

from .advanced_search_service import AdvancedSearchService             # 고급 RAG
from .config import LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH              # 로그 위치와 이름
from .game_answer_service import GameAnswerService                     # 답변
from .game_guard_service import GameGuardService                       # 안전성 검사
from .game_repository import GameRepository                            # DB 조회
from .game_search_service import GameSearchService                     # 검색
from .game_verification_service import GameVerificationService         # 답변 검증
from .game_workflow_service import GameWorkflowService                 # 실행 순서
from .golden_dataset_repository import load_search_scope_game_ids      # 평가 검색 범위
from .request_controller import RequestController                      # 요청 공통 처리
from .tracing import trace_request                                     # 요청을 하나의 Trace 로 묶음


class GameController(RequestController):

    def create_repository(self) -> GameRepository:
        return GameRepository()

    def build_workflow(self, client, repository) -> GameWorkflowService:
        search = GameSearchService(client, repository, load_search_scope_game_ids())
        return GameWorkflowService(search, AdvancedSearchService(client, search), GameAnswerService(client),
                                   GameVerificationService(client), GameGuardService())


# ==============================================================
# 진입점: 질문 한 건의 검색과 답변
# technique: None(기본 검색), rewrite, decompose, hyde, crag
# ==============================================================
@logged_request(LOG_PROJECT, LOG_MODULE, GameController.MODE, sql_file=SQL_LOG_PATH)
@trace_request
def recommend_games(question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
    return GameController().recommend(question, search_only=search_only, technique=technique)
