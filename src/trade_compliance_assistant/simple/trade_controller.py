"""Controller: 질문 한 건의 실행 순서와 자원을 관리합니다.

    answer_trade_question()          화면·CLI 가 부르는 진입점
      └ TradeController.run          공유 자원 → 검색 → (답변 → 코드 검사)
"""

import logging
import threading
from functools import lru_cache
from time import perf_counter

from openai import OpenAI

from common.query_log_config import load_project_environment, logged_request  # 파일 쿼리 로그의 요청 구분

from .config import LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH
from .trade_answer_service import WITHHELD_ANSWER, WITHHOLD_MARK, TradeAnswerService, build_notices, check_answer
from .trade_repository import TradeRepository
from .trade_search_service import TradeSearchService

logger = logging.getLogger(__name__)


RESOURCE_LOCK = threading.Lock()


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
        TradeSearchService(client, repository).corpus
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


class TradeController:

    # 반환: 검색 결과 + {status, answer, notices, problems}
    # status: SEARCH_ONLY, ANSWERED, WITHHELD(근거 없음·LLM 보류·코드 검사 실패)
    def run(self, question: str, search_only: bool = False, progress=lambda step: None) -> dict:
        question = question.strip()

        if not question:
            raise ValueError("질문을 입력하세요.")
        started = perf_counter()
        repository, client = shared_resources()

        try:
            result = TradeSearchService(client, repository).retrieve(question, progress)
            logger.info("검색 단계: %.3fs", perf_counter() - started)
            result |= {"notices": [], "problems": [], "status": "SEARCH_ONLY"}

            if search_only:
                return result

            if not result["documents"]:
                answer = "\n".join([WITHHELD_ANSWER, *(f"- {gap}" for gap in result["gaps"])])
                return result | {"status": "WITHHELD", "answer": answer}
            progress("답변 생성 및 검증 중")
            service = TradeAnswerService(client)
            answer = service.generate(service.build_prompt(question, result["documents"], result["hs_candidates"],
                                                           result["gaps"], result["code_names"]))

            if answer.startswith(WITHHOLD_MARK):                    # 근거가 질문에 맞지 않는다고 판단한 경우
                reason = answer.removeprefix(WITHHOLD_MARK).strip()
                return result | {"status": "WITHHELD", "answer": f"{WITHHELD_ANSWER}\n\n{reason}"}
            problems = check_answer(answer, question, result["documents"], result["hs_candidates"])

            if problems:                                            # 코드 검사를 통과하지 못한 답변은 반환하지 않는다
                logger.warning("응답 보류: %s\n보류한 답변:\n%s", problems, answer)   # 원인 확인용 (화면에는 보이지 않음)
                return result | {"status": "WITHHELD", "answer": WITHHELD_ANSWER, "problems": problems}
            return result | {"status": "ANSWERED", "answer": answer,
                             "notices": build_notices(result["documents"], result["hs_candidates"])}
        finally:
            logger.info("전체 실행: %.3fs", perf_counter() - started)


@logged_request(LOG_PROJECT, LOG_MODULE, "RAG", sql_file=SQL_LOG_PATH)
def answer_trade_question(question: str, *, search_only: bool = False, progress=lambda step: None) -> dict:
    return TradeController().run(question, search_only, progress)
