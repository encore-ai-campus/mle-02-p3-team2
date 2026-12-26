"""Controller: 질문 한 건의 실행 순서와 자원을 관리합니다.

    answer_trade_question()          화면·CLI 가 부르는 진입점
      └ TradeController.run          공유 자원 → 워크플로(Supervisor 와 Agent) → 정책 재확인
"""

import logging                                                                                                          # 실행 상태와 보류 사유를 터미널에 기록
import threading                                                                                                        # 최초 자원 준비가 동시에 중복되는 것을 방지
from functools import lru_cache                                                                                         # 프로세스 범위 자원을 한 번만 생성
from time import perf_counter                                                                                           # 요청 전체 처리 시간을 측정


from common.query_log_config import load_project_environment, log_request, logged_request            # 환경변수와 요청 단위 SQL 로그 설정

from ..config import LOG_MODULE, LOG_PROJECT                                                                            # 로그 식별자(날짜별 로그 파일 경로는 performance.py 가 준비)
from ..llm_provider import answer_llm
from ..tracing import OpenAI, describe_request, note_result, request_trace, trace_branch, trace_request    # Langfuse 실행 추적
from ..service.trade_answer_service import POLICY_CHANGED_ANSWER, TradeAnswerService                                    # 답변 Service와 정책 변경 시 보류 문구
from ..service.trade_planner_service import TradePlannerService                                                         # 질문 분석·실행 계획 Service
from ..repository.trade_repository import TradeRepository                                                               # Oracle 읽기 전용 데이터 Repository
from ..service.trade_search_service import TradeSearchService                                                           # SQL·Vector·BM25 검색 Service
from ..service.trade_workflow_service import TradeWorkflowService, ignore_progress                                      # Supervisor와 Agent의 LangGraph 실행 Service
from ..model.agent_state_model import ProgressCallback, TradeState                                                      # Workflow 최종 State 와 진행 콜백 자료형
from ..model.trade_result_model import TradeResult                                                                      # 화면·CLI 에 돌려주는 결과 자료형
from ..model.rule_model import ChoiceAnswers                                                                            # 결과 화면에서 사용자가 고른 답
from ..service.trade_candidate_tree_service import BranchReply, ask_branch, branch_context, branch_reply, is_asking, plain_reply, reply_text, unknown_numbers, with_history
from ..performance import add_stage, finish_performance, log_request_start, new_work_id, prepare_log_files, start_performance  # 날짜별 로그 파일 준비와 요청 성능 기록

logger = logging.getLogger(__name__)                                                                                    # 요청 단계와 실패 사유를 기록하는 모듈 Logger


# ==============================================================
# 여러 Streamlit 요청이 함께 쓰는 자원과 결과 기본 구조
# ==============================================================
RESOURCE_LOCK = threading.Lock()                                                                                        # 첫 초기화와 백그라운드 준비를 직렬화
RESULT_LISTS = {"documents": list, "chunk_hits": list, "hs_candidates": list, "code_names": dict, "gaps": list,         # 화면에서 항상 존재해야 하는 결과 키와 기본 자료형
                "restrictions": list, "usage_notices": list, "notices": list, "problems": list, "agent_log": list}      # 누락 State를 빈 결과로 채울 키와 자료형


# ==============================================================
# 프로세스에서 공유할 Oracle Repository와 OpenAI Client를 생성
# 반환: 공용 읽기 전용 Repository와 재시도 없는 OpenAI Client
# ==============================================================
@lru_cache(maxsize=1)                                                                                                   # 1)=호출 결과를 프로세스에서 재사용하므로 다음 실행에 같은 객체가 전달됨
def create_resources() -> tuple[TradeRepository, OpenAI]:
    """프로세스에서 한 번 만들어 모든 요청이 함께 쓰는 Oracle 세션(커넥션 풀)과 OpenAI client."""
    load_project_environment()                                                                                          # 프로젝트 .env 값을 현재 프로세스에 반영
    return TradeRepository(), OpenAI(max_retries=0, timeout=60.0)                                                       # DB 연결은 Repository 첫 조회 때 열고 API 재시도는 끔


# ==============================================================
# 공유 자원과 첫 검색 색인을 준비하고 두 자원을 반환
# ==============================================================
def shared_resources() -> tuple[TradeRepository, OpenAI]:
    """자원과 검색 대상(청크·품명·BM25)을 준비해 돌려준다. 답변은 저장하지 않는다."""

    with RESOURCE_LOCK:                                                                                                 # 미리 준비와 첫 요청이 겹쳐도 한 번만 읽는다
        repository, client = create_resources()                                                                         # 캐시된 연결 객체를 받고 최초 호출 때만 생성
        repository.territories, repository.sources                                                                      # 화면과 검색에서 반복 조회할 기준 정보를 미리 읽음
        TradeSearchService(client, repository).corpus                                                                   # 검색 청크·품명·BM25 색인을 미리 준비하고 정책 변경 시 다시 구성
    return repository, client                                                                                           # 초기화된 공용 자원 쌍을 실행 계층에 전달


# ==============================================================
# 앱 시작 시 첫 요청의 대기 시간을 줄이도록 자원을 백그라운드 준비
# ==============================================================
@lru_cache(maxsize=1)                                                                                                   # 1)=호출 결과를 프로세스에서 재사용하므로 다음 실행에 같은 객체가 전달됨
def warm_up() -> None:
    """앱 시작 때 뒤에서 자원을 준비해 첫 질문이 느려지지 않게 한다. 실패해도 첫 질문 때 다시 시도한다."""

                                                                                                                        # ==============================================================
                                                                                                                        # 준비 실패는 기록만 하고 실제 질문 요청에서 다시 시도
                                                                                                                        # ==============================================================
    def prepare() -> None:
        record = start_performance(new_work_id("warm_up"), "warm_up")                                                   # 요청과 구분되는 준비 작업 성능 기록 시작
        failure: BaseException | None = None                                                                            # 준비 실패 시 기록할 예외

        try:                                                                                                            # 백그라운드 준비 실패를 사용자 질문 실행 실패로 전파하지 않음
            shared_resources()                                                                                          # 동일한 초기화 경로로 자원·검색 색인을 준비
        except Exception as error:                                                                                      # 시작 시 미리 준비에 실패해도 첫 질문에서 다시 시도
            failure = error                                                                                             # 성능·오류 기록에 남길 실패 예외
            logger.warning("미리 준비 실패: %s", type(error).__name__)                                                  # 자격 증명 등 민감 정보가 섞일 수 있어 종류만 남김
        finally:
            finish_performance(record, None, failure)                                                                   # 준비 시간과 SQL 호출 수를 warm_up 으로 기록

                                                                                                                        # target에 prepare()가 아닌 함수 자체를 전달하므로 새 스레드가 호출한다.
    threading.Thread(target=prepare, daemon=True).start()                                                               # 프로세스 종료를 막지 않는 백그라운드 작업 시작


# ==============================================================
# 현재 정책과 날짜 기준으로 관세율 조회를 허용하는 영역 코드 반환
# 반환: 지원 가능한 관세 영역 코드 집합
# ==============================================================
def supported_territories() -> set[str]:
    """오늘 관세율을 쓸 수 있는 관세 영역 코드 (화면 예시의 지원 범위 표시용)."""
    repository, _ = create_resources()                                                                                  # 화면 표시에는 DB Repository만 필요
    return repository.supported_territories(repository.load_policy())                                                   # 최신 데이터 사용 정책을 적용한 코드 집합 반환


# ==============================================================
# 응답을 보류 상태로 바꾸고 사유를 기록
# ==============================================================
def withheld(result: TradeResult, reason: str, answer: str) -> TradeResult:
    """보류 결과. 사유 코드를 결과와 로그에 남긴다."""
    logger.info("응답 보류 사유: %s", reason)                                                                                 # 사유 코드만 기록해 근거 원문 노출을 피함
    return result | {"status": "WITHHELD", "withheld_reason": reason, "answer": answer}                                 # 기존 결과를 복사해 보류 필드를 덮어씀


# ==============================================================
# 처리 중 정책 변경을 발견하면 이전 정책으로 모은 자료를 폐기
# ==============================================================
def policy_changed(result: TradeResult) -> TradeResult:
    """처리 중에 정책이 바뀐 요청은 이전 정책으로 모은 자료와 답을 모두 버린다."""
    cleared = {"documents": [], "chunk_hits": [], "hs_candidates": [], "code_names": {}, "gaps": [],                    # 현재 정책과 다른 시점에 모은 근거·후보·오류 상태를 초기화
               "restrictions": [], "usage_notices": [], "notices": [], "problems": [],
               "rule_path": None, "badge": None, "branch_points": [], "classification": None}                                                   # 이전 정책으로 얻은 근거와 파생 결과
    return withheld(result | cleared, "POLICY_CHANGED", POLICY_CHANGED_ANSWER)                                          # 복사한 결과에서 민감 결과를 비우고 변경 사유를 표시


# ==============================================================
# 질문 한 건의 자원·Agent 실행과 정책 재확인을 조정
# ==============================================================
# 후보 HS6 의 세관장 확인 대상(수입 요건). 답변과 별개인 화면용 조회라 실패해도 답변은 그대로 두고 None(화면은 "확인 필요")
# ==============================================================
def customs_requirements(repository: TradeRepository, candidates: list) -> dict | None:
    codes: list[str] = [item["hs6"] for item in candidates if item.get("hs6")]
    if not codes:
        return None
    try:
        return repository.customs_confirm(codes)
    except Exception as error:                                                                                          # 테이블이 아직 없거나 조회가 실패해도 답변은 막지 않는다
        logger.warning("수입 요건 조회 실패: type=%s", type(error).__name__)
        return None

# ==============================================================
# 후보·답변에 나온 HS6 아래 한국 10자리 세번(화면에서 "8482.10-□□□□ · 세번 3개" 표기용). 실패해도 답변은 그대로 두고 빈 dict
# ==============================================================
def national_codes(repository: TradeRepository, policy, result: dict, known: dict | None = None) -> dict:
    codes: list[str] = [item["hs6"] for item in result.get("hs_candidates") or [] if item.get("hs6")]                   # 선정 후보의 HS 6자리 목록
    codes += [code for code in (result.get("code_names") or {}) if len(code) == 6]                                      # 답변·질문 칸에 이름이 나온 6자리도 함께 조회
    found: dict = dict(known or {})                                                                                        # 분류 단계에서 이미 조회한 목록은 다시 조회하지 않음
    codes = [code for code in codes if code not in found]

    if not codes or is_asking(result.get("classification")):
        return found
    try:
        return found | repository.national_codes(policy, codes, (result.get("reference") or {}).get("evaluated_date"))          # 정책·6자리 목록·질문 기준일 -> {hs6: [{code, name}]}
    except Exception as error:                                                                                          # 조회가 실패하면 6자리 표기 그대로
        logger.warning("10자리 세번 조회 실패: type=%s", type(error).__name__)                                                  # 예외 종류만 기록
        return found                                                                                                       # 빈 dict 로 6자리 표기 유지

# ==============================================================
# 화면용 조회 묶음: 수입 요건·10자리 세번 (답변과 별개라 실패해도 답변은 그대로). 범위 밖·차단이면 비움
#   입력: Repository, 사용 정책, 조립한 결과. 반환: 결과에 더할 dict
# ==============================================================
def screen_lookups(repository: TradeRepository, policy, result: dict, known: dict | None = None) -> dict:
    if result.get("status") == "BLOCKED" or (result.get("withheld_reason") or "").lower() == "out_of_scope":            # 차단·범위 밖이면 조회하지 않음
        return {"requirements": None, "national_codes": {}}                                        # 빈 값
    return {"requirements": customs_requirements(repository, result.get("hs_candidates") or []),                        # 후보의 수입 요건(DB 값)
            "national_codes": national_codes(repository, policy, result, known)}                                               # 후보 6자리 아래 10자리 세번

# ==============================================================
class TradeController:

                                                                                                                        # ==============================================================
                                                                                                                        # 질문을 검증하고 공유 자원으로 워크플로를 실행한 뒤 정책 변경 여부를 확인
                                                                                                                        #   입력: 질문, 검색 전용 여부, 단계별 진행 콜백
                                                                                                                        #   반환: 검색 결과와 실행 상태·답변·보류 사유
                                                                                                                        # region 결과 상태와 진행 콜백
                                                                                                                        # status: SEARCH_ONLY(검색만), ANSWERED(답변), WITHHELD(보류)
                                                                                                                        # withheld_reason: POLICY_CHANGED, POLICY_RESTRICTED, OUT_OF_SCOPE, NO_EVIDENCE, LLM_WITHHELD, CHECK_FAILED
                                                                                                                        # progress: 실행 중인 Agent 이름을 받는 함수. 기본 lambda는 호출해도 아무 작업도 하지 않는다.
                                                                                                                        # endregion
                                                                                                                        # ==============================================================
    def run(self, question: str, search_only: bool = False, progress: ProgressCallback = ignore_progress,
            choices: ChoiceAnswers | None = None) -> TradeResult:
        question = question.strip()                                                                                     # 앞뒤 공백을 제거한 값으로 입력을 확인하고 검색

        if not question:                                                                                                # 공백 제거 뒤에도 질문 내용이 남았는지 확인
            raise ValueError("질문을 입력하세요.")                                                                              # 빈 질문은 DB·API를 호출하기 전에 거부
        started = perf_counter()                                                                                        # finally 에서 성공·실패 모두의 실행 시간을 계산
        repository, client = shared_resources()                                                                         # 프로세스 공유 Oracle Repository와 OpenAI Client
        add_stage("resources", perf_counter() - started)                                                                # 공유 자원 확보(첫 요청이면 준비 포함) 시간

        try:                                                                                                            # 검색·답변 중 예외가 나도 요청 시간 로깅은 finally에서 수행
            search: TradeSearchService = TradeSearchService(client, repository)                                         # 요청 정책과 검색 문서 색인을 가진 검색 Service

            respond_started = perf_counter()                                                                            # Agent 실행·결과 조립 시간 측정 시작
            result = self.respond(search, client, question, search_only, progress, choices)                             # Agent 실행 후 화면 결과 구조로 변환

                                                                                                                        # 답변과 근거를 내보내기 직전 정책을 다시 읽는다. 읽기 실패는 예외로 전달한다.
            add_stage("respond", perf_counter() - respond_started)                                                      # Agent 실행과 결과 조립 시간
            if repository.load_policy().signature != search.policy.signature:                                           # 처리 도중 정책 버전이 바뀌었는지 결과 공개 직전에 재확인
                return policy_changed(result)                                                                           # 정책 버전이 다르면 이전 근거·답변을 모두 비움
            return result                                                                                               # 실행 시점과 반환 시점의 정책이 같을 때만 결과 전달
        finally:
            logger.info("전체 실행: %.3fs", perf_counter() - started)                                                       # 성공·실패와 관계없이 요청 전체 소요 시간 기록

                                                                                                                        # ==============================================================
                                                                                                                        # 주입받은 실행 자원을 Agent Workflow에 연결하고 상태를 화면 결과로 변환
                                                                                                                        #   입력: 검색 Service, OpenAI Client, 질문, 검색 전용 여부, 진행 콜백
                                                                                                                        #   반환: 결과 목록 기본값과 실행 상태·답변을 포함한 dict
                                                                                                                        # ==============================================================
    def respond(
        self, search: TradeSearchService, client: OpenAI, question: str, search_only: bool, progress: ProgressCallback,
        choices: ChoiceAnswers | None = None,
    ) -> TradeResult:
        workflow: TradeWorkflowService = TradeWorkflowService(                                                          # Planner·검색·답변 Service를 요청 단위 Workflow에 연결 Controller가 객체를 조립해 Workflow에 의존성을 주입
            TradePlannerService(client, search), search, TradeAnswerService(client),
            progress,
        )
        state: TradeState = workflow.run(question, search_only, choices)                                                # LangGraph 실행 결과 State를 받음

                                                                                                                        # --------------------------------------------------------------
                                                                                                                        # 각 결과 키에 리스트 또는 dict를 만드는 함수를 연결한다.
                                                                                                                        # State 키가 없거나 값이 비어 있으면 empty()를 호출해 새 기본값을 만든다.
                                                                                                                        # 화면과 CLI가 매번 누락 키를 검사할 필요 없이 같은 자료형을 받는다.
                                                                                                                        # --------------------------------------------------------------
        result: TradeResult = {key: state.get(key) or empty() for key, empty in RESULT_LISTS.items()}                   # 없거나 빈 결과를 키별 기본 자료형으로 맞춤

        result |= {key: state.get(key) for key in ("analysis", "reference", "withheld_reason", "rule_path", "badge")}   # 분석·평가 기준일·보류 사유 추가
        result |= {"branch_points": state.get("branch_points") or [], "choices": state.get("choices") or {}}            # 갈림 지점과 이번 실행에 받은 사용자 답
        result["classification"] = state.get("classification")                                                              # 분류 단계 상태
        result["status"] = state["status"]                                                                              # 화면 분기에서 반드시 필요한 상태를 복사
        result |= screen_lookups(search.repository, search.policy, result, (state.get("code_lists") or {}).get("nationals"))                                              # 화면용 조회: 수입 요건·10자리 세번·호 아래 6자리

        if state["status"] != "SEARCH_ONLY":                                                                            # 검색 전용이 아닐 때에만 생성된 답변을 결과에 포함
            result["answer"] = state["answer"]                                                                          # 검색 전용 결과에는 답변 키를 만들지 않음

        if result["withheld_reason"]:                                                                                   # 보류 상태의 원인이 있으면 코드만 로그에 남김
            logger.info("응답 보류 사유: %s", result["withheld_reason"])                                                      # 사용자 응답과 별도로 원인 코드를 기록
        return result                                                                                                   # Streamlit·CLI가 공통으로 소비할 결과 반환


# ==============================================================
# CLI·Streamlit이 호출하는 요청 단위 진입점
#   입력: 질문, 검색 전용 여부, Agent 진행 콜백
#   반환: TradeController가 만든 검색·답변 결과
# ==============================================================
# 의사결정 트리의 가지별 자유 질문: 모델 1번, 자료에 없는 번호는 보여 주지 않음. 분류 상태는 바꾸지 않음
BRANCH_FAILED = "지금은 답하지 못했어요. 잠시 뒤 다시 물어봐 주세요."
BRANCH_UNKNOWN_NUMBER = "자료에서 확인되지 않는 번호가 섞여 있어 답을 보여 드리지 않았어요. 사전심사나 전문가 확인을 권해요."


@trace_branch
def answer_tree_question(question: str, case: dict, picks: dict, key: str, asked: str = "", history: list[dict] | None = None) -> BranchReply:
    load_project_environment()
    started = perf_counter()

    with log_request(LOG_PROJECT, LOG_MODULE, "RAG", question) as request:
        prepare_log_files(request)
        performance = start_performance(request.request_id)
        log_request_start(request.request_id, "RAG", question)
        describe_request(request.request_id, technique="branch_question")
        status: str | None = None
        failure: BaseException | None = None

        try:
            _, client = shared_resources()
            context: str = with_history(branch_context(case, case["tree"], picks, key), history or [])

            found = ask_branch(client, f"{context}\n\n질문: {question}")

            if found is None:
                status = "WITHHELD"
                return plain_reply(BRANCH_FAILED)
            reply: BranchReply = branch_reply(found, history or [], question)

            if unknown_numbers(reply_text(reply), context):
                status = "WITHHELD"
                return plain_reply(BRANCH_UNKNOWN_NUMBER)
            status = "ANSWERED"
            return reply
        except Exception as error:
            logger.error("가지 질문 실패: type=%s", type(error).__name__)
            failure = error
            return plain_reply(BRANCH_FAILED)
        finally:
            finish_performance(performance, status, failure)
            logger.info("가지 질문 실행: %.3fs", perf_counter() - started)


@logged_request(LOG_PROJECT, LOG_MODULE, "RAG")
@trace_request
def answer_trade_question(question: str, *, search_only: bool = False, progress: ProgressCallback = ignore_progress,
                          choices: ChoiceAnswers | None = None) -> TradeResult:
    with log_request(LOG_PROJECT, LOG_MODULE, "RAG") as request:                                                        # 이미 시작한 요청 로그를 이어받아 요청 ID를 읽는다
        prepare_log_files(request)                                                                                      # 날짜가 바뀌었으면 오늘 폴더의 로그 파일로 옮김
        performance = start_performance(request.request_id)                                                             # 이 요청의 SQL·LLM 호출 시간을 모을 성능 기록 시작
        log_request_start(request.request_id, "RAG", question)
        describe_request(request.request_id)
        result_status: str | None = None                                                                                # 성능 기록에 남길 응답 상태(실패 시 None)
        failure: BaseException | None = None                                                                            # 성능 기록에 남길 실패 예외(성공 시 None)

        try:
            result: TradeResult = TradeController().run(question, search_only, progress, choices)                       # Controller 가 자원 확보부터 정책 재확인까지 수행
            performance.agents = [{"agent": entry["agent"], "seconds": entry["seconds"]} for entry in result.get("agent_log", [])]  # Agent별 실행 시간
            result_status = result["status"]                                                                            # 성능 기록에 남길 응답 상태
            performance.verification = result.get("verification_history", [])                                           # 터미널 요약에 쓸 검증 이력
            performance.recovery = result.get("recovery")                                                               # 터미널 요약에 쓸 복구 방식
            performance.trace_id, trace_url = request_trace()
            result |= {"request_id": request.request_id, "trace_id": performance.trace_id, "trace_url": trace_url}
            note_result(result, answer_llm.get())
            return result
        except Exception as error:
            failure = error                                                                                             # 성능 기록에 남길 실패 예외
            raise
        finally:
            finish_performance(performance, result_status, failure)                                                     # 성공·실패와 관계없이 요청 성능 한 줄 기록
