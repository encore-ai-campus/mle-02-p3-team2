"""Controller: 질문 한 건의 실행 순서와 자원을 관리합니다.

    answer_trade_question()          화면·CLI 가 부르는 진입점
      └ TradeController.run          객체 조립 → 검색 → (답변 → 코드 검사) → 자원 정리
"""

import logging
from time import perf_counter

from openai import OpenAI

from common.query_log_config import load_project_environment, logged_request  # 파일 쿼리 로그의 요청 구분

from .config import LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .trade_answer_service import WITHHELD_ANSWER, WITHHOLD_MARK, TradeAnswerService, build_notices, check_answer
from .trade_repository import TradeRepository
from .trade_search_service import TradeSearchService

logger = logging.getLogger(__name__)


class TradeController:

    # 반환: 검색 결과 + {status, answer, notices, problems}
    # status: SEARCH_ONLY, ANSWERED, WITHHELD(근거 없음·LLM 보류·코드 검사 실패)
    def run(self, question: str, search_only: bool = False) -> dict:
        question = question.strip()

        if not question:
            raise ValueError("질문을 입력하세요.")
        load_project_environment()
        started = perf_counter()
        repository = TradeRepository()
        client = OpenAI(max_retries=0, timeout=60.0)

        try:
            result = TradeSearchService(client, repository).retrieve(question)
            result |= {"notices": [], "problems": [], "status": "SEARCH_ONLY"}

            if search_only:
                return result

            if not result["documents"]:
                answer = "\n".join([WITHHELD_ANSWER, *(f"- {gap}" for gap in result["gaps"])])
                return result | {"status": "WITHHELD", "answer": answer}
            service = TradeAnswerService(client)
            answer = service.generate(service.build_prompt(question, result["documents"], result["hs_candidates"],
                                                           result["gaps"], result["code_names"]))

            if answer.startswith(WITHHOLD_MARK):                    # 근거가 질문에 맞지 않는다고 판단한 경우
                reason = answer.removeprefix(WITHHOLD_MARK).strip()
                return result | {"status": "WITHHELD", "answer": f"{WITHHELD_ANSWER}\n\n{reason}"}
            problems = check_answer(answer, question, result["documents"], result["hs_candidates"])

            if problems:                                            # 코드 검사를 통과하지 못한 답변은 반환하지 않는다
                return result | {"status": "WITHHELD", "answer": WITHHELD_ANSWER, "problems": problems}
            return result | {"status": "ANSWERED", "answer": answer,
                             "notices": build_notices(result["documents"], result["hs_candidates"])}
        finally:
            repository.close()
            client.close()
            logger.info("전체 실행: %.3fs", perf_counter() - started)


@logged_request(LOG_PROJECT, LOG_MODULE, "RAG", sql_file=SQL_LOG_PATH)
def answer_trade_question(question: str, *, search_only: bool = False) -> dict:
    return TradeController().run(question, search_only)
