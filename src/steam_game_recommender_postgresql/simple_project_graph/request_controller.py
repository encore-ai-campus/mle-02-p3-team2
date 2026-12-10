"""요청 한 건의 공통 처리: 입력 확인 → 객체 조립 → 실행 → 결과 변환 → 자원 정리.

RAG 의 GameController 와 GraphRAG 의 GameGraphController 가 상속합니다.
하위 클래스는 객체를 어떻게 만드는지(create_repository, build_workflow)만 정합니다.
"""

import logging                                                      # 실행 결과와 오류 기록
from time import perf_counter                                       # 전체 실행 시간 측정

from dotenv import load_dotenv                                      # 프로젝트 환경변수 로딩
from langfuse import get_client                                     # 현재 요청의 Trace ID

from common.query_log_config import log_request  # 파일 쿼리 로그의 요청 구분

from .advanced_search_service import TECHNIQUES                     # 선택할 수 있는 고급 RAG 기법
from .config import LOG_MODULE, LOG_PROJECT, PROJECT_ROOT           # 로그 이름과 .env 위치
from .tracing import OpenAI, describe_request, record_text          # 추적

logger = logging.getLogger(__name__)                                # 요청 로그


class RequestController:
    MODE = "RAG"                                                    # 파일 쿼리 로그의 MODE

    # ==============================================================
    # 요청 한 건 실행
    # 반환: {rankings, ranked_games, reranking_skipped, steps, request_id, trace_id, status
    #        [, advanced] [, answer, verification, withheld_reason, blocked_reason]}
    # status: SEARCH_ONLY, ANSWERED(검증 통과), WITHHELD(근거 부족·검증 실패·범위 밖), BLOCKED(안전 정책 차단)
    # 실행 오류는 예외로 전달한다. 안전성 검사를 실행하지 못하면 답변 없이 RuntimeError("guard_unavailable").
    # ==============================================================
    def recommend(self, question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
        question = question.strip()

        if not question:
            raise ValueError("질문을 입력하세요.")

        if technique and technique not in TECHNIQUES:
            raise ValueError("지원하지 않는 고급 RAG 기법입니다.")
        load_dotenv(PROJECT_ROOT / ".env")                          # 기존 환경변수는 덮어쓰지 않음
        started = perf_counter()

        with log_request(LOG_PROJECT, LOG_MODULE, self.MODE, question) as request:  # 이미 요청 안이면 그 요청을 쓴다
            describe_request(request.request_id, search_only=search_only, technique=technique, **self.request_info())
            record_text(question=question)                          # 평가·시연 설정일 때만 질문 원문 기록
            client = repository = workflow = None

            try:
                repository = self.create_repository()               # DB 접속은 검색이 시작될 때
                client = OpenAI(max_retries=0, timeout=30.0)        # 재시도 없이 30초 제한
                workflow = self.build_workflow(client, repository)
                state = workflow.run(question, search_only, technique)
                result = self.build_result(state, technique)
                result |= {"request_id": request.request_id, "trace_id": get_client().get_current_trace_id()}
                record_text(answer=result.get("answer"))
                return result
            except Exception as error:
                logger.error("실행 실패: stage=%s type=%s",          # 오류 문구에 섞일 수 있는 비밀값 제외
                             workflow.stage if workflow else "setup", type(error).__name__)
                raise
            finally:

                if repository is not None:
                    repository.close()

                if client is not None:
                    client.close()
                logger.info("전체 실행: %.3fs", perf_counter() - started)

    # ---------------------------------------------------------------- 하위 클래스가 정하는 것
    def create_repository(self):
        raise NotImplementedError

    def build_workflow(self, client, repository):
        raise NotImplementedError

    def request_info(self) -> dict:
        return {}                                                   # Trace 에 추가로 남길 실행 구분

    # ---------------------------------------------------------------- 최종 State → 실행 결과
    def build_result(self, state: dict, technique: str | None) -> dict:
        result = {"rankings": {name: [game["id"] for game in games]  # 방식별 게임 ID 순위
                               for name, games in state.get("rankings", {}).items()},
                  "ranked_games": state.get("ranked_games") or [],
                  "reranking_skipped": state.get("reranking_skipped", False),
                  "steps": state.get("steps", []),
                  "status": state.get("status") or "SEARCH_ONLY"}

        if technique:
            result["advanced"] = state.get("advanced")              # 질문 검사에서 끝나면 None

        if state.get("status"):
            verification = state.get("verification")                # 검증 전에 끝나면 None
            result |= {"answer": state["answer"], "verification": verification,
                       "withheld_reason": state.get("withheld_reason") or (verification or {}).get("withheld_reason"),
                       "blocked_reason": state.get("blocked_reason")}
        return result
