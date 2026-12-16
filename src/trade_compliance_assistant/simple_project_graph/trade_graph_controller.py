"""Controller: Multi-Agent GraphRAG 요청에 필요한 객체를 조립합니다.

    answer_trade_graph_question()      화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ TradeGraphController.answer         공통 처리는 부모 RequestController (request_controller.py)
           ├ create_resources          Oracle Repository, Neo4j Repository
           └ build_workflow            Agent Service 들을 만들어 워크플로에 전달
처리 중에 데이터 사용 정책이 바뀌면 이전 정책으로 만든 결과를 모두 버립니다.
추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_project_graph/ 의 sql.log, cypher.log, trace.jsonl 을 잇습니다.
"""

import json

from common.query_log_config import logged_request

from .config import CYPHER_LOG_PATH, LOG_DIR, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .request_controller import RequestController
from .tracing import get_client, trace_request
from .trade_answer_service import CITATION, TradeAnswerService
from .trade_graph_repository import TradeGraphRepository
from .trade_graph_search_service import TradeGraphSearchService
from .trade_guard_service import TradeGuardService
from .trade_planner_service import TradePlannerService
from .trade_repository import TradeRepository
from .trade_search_service import TradeSearchService
from .trade_verification_service import TradeVerificationService
from .trade_workflow_service import TradeWorkflowService

POLICY_CHANGED_ANSWER = "처리 중에 데이터 사용 정책이 바뀌어 결과를 버렸습니다. 다시 질문해 주세요."


# 검색 계층이 만든 항목과, 값이 없거나 버려야 할 때의 빈 값
SEARCH_RESULT_EMPTY = {"documents": [], "gaps": [], "hs_candidates": [], "code_names": {}, "restrictions": [],
                       "usage_notices": [], "chunk_hits": [], "target_candidates": {},
                       "target_evidence": {}, "graph_documents": []}
TECHNIQUE_MESSAGE = "고급 검색 기법은 아직 새 검색 계층에 연결하지 않았습니다."


# ==============================================================
# 직접 검증용 추적 기록: 요청 한 건의 Agent 경로·선택 사유, 그래프 경로, 근거 ID, 검증·복구를 JSON 한 줄로 남긴다
# ==============================================================
def write_trace(question: str, result: dict) -> None:
    record = {"request_id": result["request_id"], "question": question, "status": result["status"],
              "reason": result.get("withheld_reason") or result.get("blocked_reason"),
              "agents": result["agent_log"], "graph": result["graph"],
              "evidence_ids": [doc["id"] for doc in result["documents"]], "cited_ids": result["cited_ids"],
              "verifications": result["verification_history"], "recovery": result["recovery"]}
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    with open(LOG_DIR / "trace.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


class TradeGraphController(RequestController):
    MODE = "GraphRAG"

    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
        if technique:
            raise NotImplementedError(TECHNIQUE_MESSAGE)
        return super().answer(question, search_only=search_only)

    def create_resources(self) -> list:
        return [TradeRepository(), TradeGraphRepository()]              # Neo4j 는 처음 탐색할 때만 접속한다

    def build_workflow(self, client, repository, graph) -> TradeWorkflowService:
        search = TradeSearchService(client, repository)
        self.repository, self.search = repository, search
        return TradeWorkflowService(TradePlannerService(client, search), search,
                                    TradeGraphSearchService(repository, graph), TradeAnswerService(client),
                                    TradeVerificationService(client), TradeGuardService())

    def build_result(self, state: dict) -> dict:
        result = super().build_result(state)
        hidden = result["status"] == "BLOCKED" or state.get("withheld_reason") == "out_of_scope"
        result |= {key: empty if hidden else state.get(key) or empty for key, empty in SEARCH_RESULT_EMPTY.items()}
        result |= {"analysis": state.get("analysis"), "plan": state.get("plan"), "reference": state.get("reference"),
                   "agent_log": state.get("agent_log", []), "llm_usage": state.get("llm_usage"),
                   "recovery": state.get("recovery"), "graph": None if hidden else state.get("graph"),
                   "verification_history": state.get("verification_history", [])}
        if self.repository.load_policy().signature != self.search.policy.signature:
            result |= SEARCH_RESULT_EMPTY | {"status": "WITHHELD", "withheld_reason": "POLICY_CHANGED",
                                             "answer": POLICY_CHANGED_ANSWER, "notices": [], "verification": None,
                                             "graph": None, "verification_history": []}
        get_client().update_current_span(metadata={
            "status": result["status"], "end_reason": result.get("withheld_reason") or result.get("blocked_reason"),
            "recovery": result["recovery"], "llm_usage": result["llm_usage"]})
        return result


@logged_request(LOG_PROJECT, LOG_MODULE, TradeGraphController.MODE, sql_file=SQL_LOG_PATH, cypher_file=CYPHER_LOG_PATH)
@trace_request
def answer_trade_graph_question(question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
    result = TradeGraphController().answer(question, search_only=search_only, technique=technique)
    result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(result["answer"])))
                           if result["status"] == "ANSWERED" else [])
    write_trace(question.strip(), result)
    return result
