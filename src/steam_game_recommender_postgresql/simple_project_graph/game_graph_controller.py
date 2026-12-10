"""Controller: GraphRAG 요청에 필요한 객체를 조립합니다.

    recommend_graph_games()                 화면·CLI·평가가 부르는 진입점
      └ GameGraphController.recommend       공통 처리는 부모 RequestController (request_controller.py)
           ├ create_repository              Neo4j Repository
           ├ build_workflow                 그래프용 Service 와 Supervisor 를 만들어 워크플로에 전달
           └ build_result                   evidence·strategy·supervisor 를 결과에 추가
"""

from common.query_log_config import logged_request  # 파일 쿼리 로그의 요청 구분

from .advanced_search_service import AdvancedSearchService             # 고급 RAG
from .config import CYPHER_LOG_PATH, LOG_MODULE, LOG_PROJECT           # 로그 위치와 이름
from .game_graph_answer_service import GameGraphAnswerService          # 그래프 근거 답변
from .game_graph_search_service import GameGraphSearchService          # 그래프 검색
from .game_graph_workflow_service import GameGraphWorkflowService      # 실행 순서
from .game_guard_service import GameGuardService                       # 안전성 검사
from .game_repository import GameRepository                            # Neo4j 조회
from .game_supervisor_service import GameSupervisorService             # Supervisor
from .game_verification_service import GameVerificationService         # 답변 검증
from .golden_dataset_repository import load_search_scope_game_ids      # 평가 검색 범위
from .request_controller import RequestController                      # 요청 공통 처리
from .tracing import trace_request                                     # 요청을 하나의 Trace 로 묶음

SEARCH_SCOPES = ("evaluation", "service")                              # 골든 평가 200개 / 본문이 있는 전체 게임


class GameGraphController(RequestController):
    MODE = "GraphRAG"

    def __init__(self, search_scope: str = "evaluation") -> None:

        if search_scope not in SEARCH_SCOPES:
            raise ValueError("검색 범위가 올바르지 않습니다.")
        self.search_scope = search_scope

    def request_info(self) -> dict:
        return {"search_scope": self.search_scope}

    def create_repository(self) -> GameRepository:
        return GameRepository()

    def build_workflow(self, client, repository) -> GameGraphWorkflowService:
        game_ids = load_search_scope_game_ids() if self.search_scope == "evaluation" else None
        search = GameGraphSearchService(client, repository, game_ids)
        return GameGraphWorkflowService(
            GameSupervisorService(client), search, AdvancedSearchService(client, search),
            GameGraphAnswerService(client), GameVerificationService(client), GameGuardService())

    def build_result(self, state: dict, technique: str | None) -> dict:
        return super().build_result(state, technique) | {
            "evidence": state.get("evidence") or {},
            "strategy": state.get("strategy"),
            "supervisor": state.get("decisions", []),
        }


# ==============================================================
# 진입점: 질문 한 건의 GraphRAG 검색과 답변
# search_scope: evaluation(골든 평가 범위), service(전체 게임)
# technique: None(기본 검색), rewrite, decompose, hyde, crag
# ==============================================================
@logged_request(LOG_PROJECT, LOG_MODULE, GameGraphController.MODE, cypher_file=CYPHER_LOG_PATH)
@trace_request
def recommend_graph_games(question: str, *, search_only: bool = False, search_scope: str = "evaluation",
                          technique: str | None = None) -> dict:
    controller = GameGraphController(search_scope)
    return controller.recommend(question, search_only=search_only, technique=technique)
