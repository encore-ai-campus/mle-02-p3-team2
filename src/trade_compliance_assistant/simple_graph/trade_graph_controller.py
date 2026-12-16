"""Controller: 질문 한 건의 실행 순서와 자원을 관리합니다.

    answer_trade_question()          화면·CLI 가 부르는 진입점
      └ TradeGraphController.run     공유 자원 → 워크플로(Supervisor 와 Agent) → 정책 재확인 → 추적 기록

추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_graph/ 의 sql.log, cypher.log, trace.jsonl 을 잇습니다.
"""

import json
import logging
import threading
from functools import lru_cache
from time import perf_counter

from openai import OpenAI

from common.query_log_config import load_project_environment, log_request, logged_request  # 파일 쿼리 로그의 요청 구분

from .config import CYPHER_LOG_PATH, LOG_DIR, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .trade_answer_service import CITATION, POLICY_CHANGED_ANSWER, TradeAnswerService
from .trade_graph_repository import TradeGraphRepository
from .trade_graph_search_service import TradeGraphSearchService
from .trade_planner_service import TradePlannerService
from .trade_repository import TradeRepository
from .trade_search_service import TradeSearchService
from .trade_workflow_service import TradeWorkflowService

logger = logging.getLogger(__name__)


RESOURCE_LOCK = threading.Lock()
RESULT_LISTS = {"documents": list, "chunk_hits": list, "hs_candidates": list, "code_names": dict, "gaps": list,
                "restrictions": list, "graph_documents": list, "usage_notices": list, "notices": list, "problems": list, "agent_log": list}


@lru_cache(maxsize=1)
def create_resources() -> tuple[TradeRepository, OpenAI]:
    """프로세스에서 한 번 만들어 모든 요청이 함께 쓰는 Oracle 세션(커넥션 풀)과 OpenAI client."""
    load_project_environment()
    return TradeRepository(), OpenAI(max_retries=0, timeout=60.0)


def shared_resources() -> tuple[TradeRepository, OpenAI]:
    """자원과 검색 대상(청크·품명·BM25)을 준비해 돌려준다. 답변은 저장하지 않는다."""

    with RESOURCE_LOCK:                                             # 미리 준비와 첫 요청이 겹쳐도 한 번만 읽는다
        repository, client = create_resources()
        repository.territories, repository.sources
        TradeSearchService(client, repository).corpus                # 정책이 바뀌면 요청 때 다시 만든다
    return repository, client


@lru_cache(maxsize=1)
def warm_up() -> None:
    """앱 시작 때 뒤에서 자원을 준비해 첫 질문이 느려지지 않게 한다. 실패해도 첫 질문 때 다시 시도한다."""

    def prepare() -> None:
        try:
            shared_resources()
        except Exception as error:
            logger.warning("미리 준비 실패: %s", type(error).__name__)

    threading.Thread(target=prepare, daemon=True).start()


def supported_territories() -> set[str]:
    """오늘 관세율을 쓸 수 있는 관세 영역 코드 (화면 예시의 지원 범위 표시용)."""
    repository, _ = create_resources()
    return repository.supported_territories(repository.load_policy())


def withheld(result: dict, reason: str, answer: str) -> dict:
    """보류 결과. 사유 코드를 결과와 로그에 남긴다."""
    logger.info("응답 보류 사유: %s", reason)
    return result | {"status": "WITHHELD", "withheld_reason": reason, "answer": answer}


def policy_changed(result: dict) -> dict:
    """처리 중에 정책이 바뀐 요청은 이전 정책으로 모은 자료와 답을 모두 버린다."""
    cleared = {"documents": [], "chunk_hits": [], "hs_candidates": [], "code_names": {}, "gaps": [],
               "restrictions": [], "graph_documents": [], "graph": None, "usage_notices": [], "notices": [], "problems": []}
    return withheld(result | cleared, "POLICY_CHANGED", POLICY_CHANGED_ANSWER)


# ==============================================================
# 직접 검증용 추적 기록: 요청 한 건의 Agent 경로·선택 사유, 그래프 경로, 근거 ID 를 JSON 한 줄로 남긴다
# ==============================================================
def write_trace(request_id: str, question: str, result: dict) -> None:
    record = {"request_id": request_id, "question": question, "status": result["status"],
              "withheld_reason": result["withheld_reason"], "agents": result["agent_log"], "graph": result["graph"],
              "evidence_ids": [doc["id"] for doc in result["documents"]],
              "cited_ids": result["cited_ids"]}
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    with open(LOG_DIR / "trace.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


class TradeGraphController:

    # 반환: 검색 결과 + {status, answer, notices, problems, withheld_reason}
    # status: SEARCH_ONLY, ANSWERED, WITHHELD
    # withheld_reason: POLICY_CHANGED(처리 중 정책 변경), POLICY_RESTRICTED(정책 제한으로 근거 없음), OUT_OF_SCOPE, NO_EVIDENCE, LLM_WITHHELD, CHECK_FAILED
    def run(self, question: str, search_only: bool = False, progress=lambda step: None) -> dict:
        question = question.strip()

        if not question:
            raise ValueError("질문을 입력하세요.")
        started = perf_counter()
        repository, client = shared_resources()
        graph = TradeGraphRepository()                                  # 처음 탐색할 때만 Neo4j 에 접속한다

        try:
            search = TradeSearchService(client, repository)
            result = self.respond(search, TradeGraphSearchService(repository, graph), client, question,
                                  search_only, progress)

            # 돌려주기 직전에 정책을 다시 읽는다. 읽지 못하면 예외로 끝나 결과를 내지 않는다.
            if repository.load_policy().signature != search.policy.signature:
                return policy_changed(result)
            return result
        finally:
            graph.close()
            logger.info("전체 실행: %.3fs", perf_counter() - started)

    def respond(self, search: TradeSearchService, graph_search: TradeGraphSearchService, client: OpenAI,
                question: str, search_only: bool, progress) -> dict:
        workflow = TradeWorkflowService(TradePlannerService(client, search), search, graph_search,
                                        TradeAnswerService(client), progress)
        state = workflow.run(question, search_only)
        result = {key: state.get(key) or empty() for key, empty in RESULT_LISTS.items()}
        result |= {key: state.get(key) for key in ("analysis", "reference", "withheld_reason", "graph")}
        result["status"] = state["status"]

        if state["status"] != "SEARCH_ONLY":
            result["answer"] = state["answer"]

        if result["withheld_reason"]:
            logger.info("응답 보류 사유: %s", result["withheld_reason"])
        return result


@logged_request(LOG_PROJECT, LOG_MODULE, "GraphRAG", sql_file=SQL_LOG_PATH, cypher_file=CYPHER_LOG_PATH)
def answer_trade_graph_question(question: str, *, search_only: bool = False, progress=lambda step: None) -> dict:

    with log_request(LOG_PROJECT, LOG_MODULE, "GraphRAG") as request:    # 이미 시작한 요청의 REQUEST_ID 를 읽는다
        result = TradeGraphController().run(question, search_only, progress)
        result["request_id"] = request.request_id
        answer = result.get("answer") or ""
        result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(answer))) if result["status"] == "ANSWERED" else [])
        write_trace(request.request_id, question.strip(), result)
    return result
