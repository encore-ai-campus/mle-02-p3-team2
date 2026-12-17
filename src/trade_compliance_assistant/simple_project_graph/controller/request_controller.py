"""요청 한 건의 공통 처리: 입력 확인 → 객체 조립 → 실행 → 결과 변환 → 자원 정리.

RAG 의 TradeController 와 GraphRAG 의 TradeGraphController 가 상속합니다.
하위 클래스는 객체를 어떻게 만드는지(create_resources, build_workflow)만 정합니다.

이 파일은 simple_project 와 simple_project_graph 에서 내용이 같다.
"""

import logging                                                                                                 # 실패한 단계와 예외 종류, 전체 처리 시간을 기록
from time import perf_counter                                                                                  # 시스템 시각 보정의 영향을 받지 않는 경과 시간을 측정

from langfuse import get_client                                                                                # 현재 Trace에 접근해 식별자와 조회 URL을 얻음

from common.query_log_config import load_project_environment, log_request                                      # 파일 쿼리 로그의 요청 구분

from ..service.advanced_search_service import TECHNIQUES                                                       # 공통 템플릿에서 허용 기법 이름을 확인할 때 사용하는 레지스트리
from ..config import LOG_MODULE, LOG_PROJECT                                                                   # 로컬 요청 로그의 업무와 실행 패키지 이름
from ..tracing import OpenAI, describe_request, record_text                                                    # 추적 설정별 OpenAI 구현과 요청 메타데이터 기록

logger = logging.getLogger(__name__)                                                                           # 공통 요청 처리의 실패 단계와 자원 정리 시간을 기록


# ==============================================================
# 요청 한 건의 전처리부터 연결 정리까지 실행 순서를 고정하는 상위 Controller
# 하위 클래스가 Repository 구성과 Workflow 조립을 결정한다.
# ==============================================================
class RequestController:
    MODE = "RAG"                                                                                               # 파일 쿼리 로그의 MODE

    # ==============================================================
    # 요청 한 건 실행
    # status: SEARCH_ONLY, ANSWERED(검증 통과), WITHHELD(근거 부족·검증 실패·범위 밖), BLOCKED(안전 정책 차단)
    # 실행 오류는 예외로 전달한다. 안전성 검사를 실행하지 못하면 답변 없이 RuntimeError("guard_unavailable").
    # region 요청 한 건 실행
    # 질문과 실행 옵션을 확인하고 Workflow 결과를 화면·CLI용 dict로 변환
    # 입력은 질문, 검색 전용 여부, 선택적 기법이며 * 뒤의 인자는 이름으로만 지정한다.
    # 반환값에는 요청 ID와 추적이 활성화된 경우 Trace 식별 정보가 포함된다.
    # endregion
    # ==============================================================
    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None) -> dict:
        question = question.strip()                                                                            # 공백만 입력한 요청을 빈 문자열과 같은 조건으로 검증

        if not question:                                                                                       # 양끝 공백을 제거한 결과가 비면 자원 생성 전에 입력 오류 반환
            raise ValueError("질문을 입력하세요.")                                                                     # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달

        if technique and technique not in TECHNIQUES:                                                          # 등록된 고급 검색 기법 외 요청은 실행 전 거부
            raise ValueError("지원하지 않는 고급 RAG 기법입니다.")                                                          # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달
        load_project_environment()                                                                             # Client 또는 Repository 생성 전에 프로젝트 환경 설정 로드
        started = perf_counter()                                                                               # Graph뿐 아니라 자원 조립부터 종료까지 포함하는 측정 시작점

        with log_request(LOG_PROJECT, LOG_MODULE, self.MODE, question) as request:                             # 요청 로그 컨텍스트가 요청 ID의 수명과 로그 연결을 관리
            describe_request(request.request_id, search_only=search_only, technique=technique)                 # 파일 로그의 요청 ID를 현재 Trace와 연결
            record_text(question=question)                                                                     # 평가·시연 설정일 때만 질문 원문 기록
            client = workflow = None                                                                           # 조립 중 실패해도 오류 단계와 닫을 Client 유무를 구분
            resources = []                                                                                     # 닫아야 하는 Repository

            # --------------------------------------------------------------
            # 요청 자원 수명
            # Repository 생성 시점과 실제 Oracle 연결 시점은 다르다. Workflow를 만든 뒤 실행하며 정상 반환과 오류 모두 finally에서 정리 경로로 진입한다.
            # --------------------------------------------------------------
            try:
                resources = self.create_resources()                                                            # DB 접속은 검색이 시작될 때
                client = OpenAI(max_retries=0, timeout=30.0)                                                   # 요청마다 Client를 만들고 SDK 자동 재시도 없이 호출당 제한 시간을 적용
                workflow = self.build_workflow(client, *resources)                                             # *는 목록의 Repository를 하위 클래스 메서드의 위치 인자로 펼침
                state = workflow.run(question, search_only, technique)                                         # Agent 실행과 분기는 조립한 Workflow에 위임
                result = self.build_result(state)                                                              # 내부 키 전체를 넘기지 않고 화면·CLI가 읽을 결과만 조립
                trace_id = get_client().get_current_trace_id()                                                 # 추적을 사용하지 않으면 ID가 없을 수 있음
                result |= {"request_id": request.request_id, "trace_id": trace_id,                             # 파일 로그 요청 ID와 추적이 활성화된 경우의 Trace 조회 정보를 응답에 추가
                           "trace_url": get_client().get_trace_url(trace_id=trace_id) if trace_id else None}
                record_text(answer=result.get("answer"))                                                       # 사용자 응답 원문은 현재 추적 설정이 허용할 때만 기록
                return result                                                                                  # 결과 변환과 요청 식별자 연결이 끝난 최종 응답 반환
            except Exception as error:
                logger.error("실행 실패: stage=%s type=%s",                                                        # 오류 문구에 섞일 수 있는 비밀값 제외
                             workflow.stage if workflow else "setup", type(error).__name__)
                raise                                                                                          # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달
            finally:

                for resource in resources:                                                                     # 여러 Repository가 생성된 경우 요청 종료 시 각각 정리
                    resource.close()                                                                           # Oracle 세션 등 하위 객체가 소유한 자원을 닫음

                if client is not None:                                                                         # Client를 만들기 전에 실패했으면 닫을 대상이 없음
                    client.close()                                                                             # 요청이 직접 만든 OpenAI Client 연결을 종료
                logger.info("전체 실행: %.3fs", perf_counter() - started)                                          # setup부터 성공·실패 후 정리까지 포함한 경과 시간 기록

    # ---------------------------------------------------------------- 하위 클래스가 정하는 것

    # ==============================================================
    # 현재 요청에서 닫아야 하는 Repository 목록을 만드는 하위 클래스 확장 지점
    # 기본 구현을 직접 사용하면 객체 조립이 누락된 것으로 보고 예외를 낸다.
    # ==============================================================
    def create_resources(self) -> list:
        raise NotImplementedError                                                                              # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달

    # ==============================================================
    # OpenAI Client와 Repository들을 받아 실행 가능한 Workflow를 조립하는 확장 지점
    # *resources는 서로 다른 개수의 Repository를 위치 인자로 받는다.
    # ==============================================================
    def build_workflow(self, client, *resources):
        raise NotImplementedError                                                                              # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달

    # ---------------------------------------------------------------- 최종 State → 실행 결과

    # ==============================================================
    # Workflow 종료 State를 공통 응답 형식으로 변환
    # State 키가 아직 없을 수 있어 기본값을 쓰고 차단·범위 밖 결과의 검색 근거와 순위를 숨긴다.
    # ==============================================================
    def build_result(self, state: dict) -> dict:
        status = state.get("status") or "SEARCH_ONLY"                                                          # 종료 상태가 없으면 답변 없이 근거만 만든 검색 전용 실행으로 판단
        reason = state.get("withheld_reason") or (state.get("verification") or {}).get("withheld_reason")      # 직접 종료 사유가 없으면 검증 Agent의 보류 사유 사용
        hidden = status == "BLOCKED" or reason == "out_of_scope"                                               # 차단·범위 밖 요청은 검색 자료를 반환하지 않는다
        result = {"status": status, "steps": state.get("steps", []),                                           # State 중 화면·CLI가 소비할 키만 기본값과 함께 공통 응답으로 구성
                  "documents": [] if hidden else state.get("documents") or [],
                  "rankings": {} if hidden else state.get("rankings", {}),
                  "hs_codes": state.get("hs_codes", []), "gaps": state.get("gaps", []),
                  "analysis": state.get("analysis"), "notices": state.get("notices", []),
                  "reranking_skipped": state.get("reranking_skipped", False),
                  "vector_used": state.get("vector_used", False)}

        if state.get("advanced"):                                                                              # 고급 검색 기법의 실행 기록이 있을 때만 선택적으로 결과에 추가
            result["advanced"] = state["advanced"]                                                             # 기법별 재작성·하위 질문·HyDE 등 해당 모듈이 실제 기록한 값 보존

        if state.get("status"):                                                                                # 종료 상태가 있는 경우에만 답변·판정·종료 원인을 추가
            result |= {"answer": state["answer"], "verification": state.get("verification"),                   # 상태가 끝난 요청에만 답변과 검증 판정, 종료 원인을 응답에 추가
                       "withheld_reason": reason, "blocked_reason": state.get("blocked_reason")}
        return result                                                                                          # Controller와 View가 공유할 최종 응답에 요청 식별자·검증·추적 메타데이터를 합친 결과 반환
