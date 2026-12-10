"""Controller: 질문 한 건의 GraphRAG 실행 순서와 자원을 관리합니다.

    answer_trade_graph_question()      화면·CLI·평가가 부르는 진입점
      └ TradeGraphController.run       객체 조립 → 검색 → 관계 확장 → (답변 → 코드 검사) → 자원 정리
"""

import logging
from time import perf_counter

from openai import OpenAI

from common.query_log_config import load_project_environment, logged_request

from .config import CYPHER_LOG_PATH, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .trade_answer_service import WITHHELD_ANSWER, build_notices, check_answer
from .trade_graph_answer_service import TradeGraphAnswerService
from .trade_graph_repository import TradeGraphRepository
from .trade_graph_search_service import TradeGraphSearchService
from .trade_repository import TradeRepository

logger = logging.getLogger(__name__)


class TradeGraphController:

    # 반환: 검색 결과 + {graph_paths, status, answer, notices, problems, steps}
    def run(self, question: str, search_only: bool = False) -> dict:
        question = question.strip()

        if not question:
            raise ValueError("질문을 입력하세요.")
        load_project_environment()
        started = perf_counter()
        repository, graph = TradeRepository(), TradeGraphRepository()
        client = OpenAI(max_retries=0, timeout=30.0)

        try:
            search = TradeGraphSearchService(client, repository, graph)
            result = search.retrieve(question)
            result |= search.expand(result)
            result |= {"steps": ["search", "graph"], "notices": [], "problems": [], "status": "SEARCH_ONLY"}

            if search_only:
                return result

            if not result["documents"]:
                answer = "\n".join([WITHHELD_ANSWER, *(f"- {gap}" for gap in result["gaps"])])
                return result | {"status": "WITHHELD", "answer": answer}
            answer_service = TradeGraphAnswerService(client)
            messages = answer_service.build_prompt(question, result["documents"], result["gaps"], result["graph_paths"])
            answer = answer_service.generate(messages)
            problems = check_answer(answer, question, result["documents"])
            result["steps"] += ["answer", "check"]

            if problems:
                return result | {"status": "WITHHELD", "answer": WITHHELD_ANSWER, "problems": problems}
            return result | {"status": "ANSWERED", "answer": answer,
                             "notices": build_notices(result["documents"], result["hs_codes"], result["hs_source"])}
        finally:
            repository.close()
            graph.close()
            client.close()
            logger.info("전체 실행: %.3fs", perf_counter() - started)


@logged_request(LOG_PROJECT, LOG_MODULE, "GraphRAG", sql_file=SQL_LOG_PATH, cypher_file=CYPHER_LOG_PATH)
def answer_trade_graph_question(question: str, *, search_only: bool = False) -> dict:
    return TradeGraphController().run(question, search_only)
