"""요청 한 건의 공통 처리: 입력 확인 → 객체 조립 → 실행 → 결과 변환 → 자원 정리.

RAG 의 TradeController 와 GraphRAG 의 TradeGraphController 가 상속합니다.
하위 클래스는 객체를 어떻게 만드는지(create_resources, build_workflow)만 정합니다.

이 파일은 simple_project 와 simple_project_graph 에서 내용이 같다.
"""

import logging
from time import perf_counter

from langfuse import get_client

from common.query_log_config import load_project_environment, log_request   # 파일 쿼리 로그의 요청 구분

from .advanced_search_service import TECHNIQUES
from .config import LOG_MODULE, LOG_PROJECT
from .tracing import OpenAI, describe_request, record_text

logger = logging.getLogger(__name__)


class RequestController:
    MODE = "RAG"                                                    # 파일 쿼리 로그의 MODE

    # ==============================================================
    # 요청 한 건 실행
    # status: SEARCH_ONLY, ANSWERED(검증 통과), WITHHELD(근거 부족·검증 실패·범위 밖), BLOCKED(안전 정책 차단)
    # 실행 오류는 예외로 전달한다. 안전성 검사를 실행하지 못하면 답변 없이 RuntimeError("guard_unavailable").
    # ==============================================================
    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
        question = question.strip()

        if not question:
            raise ValueError("질문을 입력하세요.")

        if technique and technique not in TECHNIQUES:
            raise ValueError("지원하지 않는 고급 RAG 기법입니다.")
        load_project_environment()
        started = perf_counter()

        with log_request(LOG_PROJECT, LOG_MODULE, self.MODE, question) as request:
            describe_request(request.request_id, search_only=search_only, technique=technique)
            record_text(question=question)                          # 평가·시연 설정일 때만 질문 원문 기록
            client = workflow = None
            resources = []                                          # 닫아야 하는 Repository

            try:
                resources = self.create_resources()                 # DB 접속은 검색이 시작될 때
                client = OpenAI(max_retries=0, timeout=30.0)
                workflow = self.build_workflow(client, *resources)
                state = workflow.run(question, search_only, technique)
                result = self.build_result(state)
                trace_id = get_client().get_current_trace_id()
                result |= {"request_id": request.request_id, "trace_id": trace_id,
                           "trace_url": get_client().get_trace_url(trace_id=trace_id) if trace_id else None}
                record_text(answer=result.get("answer"))
                return result
            except Exception as error:
                logger.error("실행 실패: stage=%s type=%s",          # 오류 문구에 섞일 수 있는 비밀값 제외
                             workflow.stage if workflow else "setup", type(error).__name__)
                raise
            finally:

                for resource in resources:
                    resource.close()

                if client is not None:
                    client.close()
                logger.info("전체 실행: %.3fs", perf_counter() - started)

    # ---------------------------------------------------------------- 하위 클래스가 정하는 것
    def create_resources(self) -> list:
        raise NotImplementedError

    def build_workflow(self, client, *resources):
        raise NotImplementedError

    # ---------------------------------------------------------------- 최종 State → 실행 결과
    def build_result(self, state: dict) -> dict:
        status = state.get("status") or "SEARCH_ONLY"
        reason = state.get("withheld_reason") or (state.get("verification") or {}).get("withheld_reason")
        hidden = status == "BLOCKED" or reason == "out_of_scope"     # 차단·범위 밖 요청은 검색 자료를 반환하지 않는다
        result = {"status": status, "steps": state.get("steps", []),
                  "documents": [] if hidden else state.get("documents") or [],
                  "rankings": {} if hidden else state.get("rankings", {}),
                  "hs_codes": state.get("hs_codes", []), "gaps": state.get("gaps", []),
                  "analysis": state.get("analysis"), "notices": state.get("notices", []),
                  "reranking_skipped": state.get("reranking_skipped", False),
                  "vector_used": state.get("vector_used", False)}

        if state.get("advanced"):
            result["advanced"] = state["advanced"]

        if state.get("status"):
            result |= {"answer": state["answer"], "verification": state.get("verification"),
                       "withheld_reason": reason, "blocked_reason": state.get("blocked_reason")}
        return result
