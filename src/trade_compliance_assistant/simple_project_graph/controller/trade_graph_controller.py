"""Controller: Multi-Agent GraphRAG 요청에 필요한 객체를 조립합니다.

    answer_trade_graph_question()      화면·CLI·평가가 부르는 진입점 (파일 쿼리 로그와 Trace 의 요청 단위)
      └ TradeGraphController.answer         입력 확인 → 공유 자원 확보 → Workflow 실행 → 결과 조립을 이 클래스가 직접 수행
           ├ shared_resources          프로세스 공유 Neo4j Repository 와 OpenAI Client (create_resources 로 생성)
           ├ create_workflow           Agent Service 들을 만들어 워크플로에 전달
           ├ build_result              결과 조립과 최종 정책 서명 확인
           └ close_shared_resources    프로세스 종료 때 close_resources 로 공유 자원 정리
처리 중에 데이터 사용 정책이 바뀌면 이전 정책으로 만든 결과를 모두 버립니다.
추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_project_graph/<날짜>/ 의 replay.cypher, performance.log 와 simple_project_graph/trace.jsonl 을 잇습니다.
"""

import atexit                                                                                                             # 프로세스 종료 때 공유 자원을 닫도록 등록
import logging                                                                                                            # 실패한 단계와 예외 종류, 전체 처리 시간을 남기는 로거
import threading                                                                                                          # 공유 자원의 최초 생성·정리가 겹치지 않게 잠금
from collections.abc import Callable                                                                                      # 화면에 진행 단계를 알리는 함수 타입
from time import perf_counter                                                                                             # 시스템 시각 보정의 영향을 받지 않는 경과 시간 측정
from functools import lru_cache                                                                                           # 프로세스에서 한 번 만든 자원을 모든 요청이 재사용

from langfuse import get_client as get_trace_client                                                                       # 현재 Trace 식별자와 조회 URL 읽기(span 메타데이터용 get_client 와 구분되는 읽기 전용 참조)

import json                                                                                                               # 요청 기록을 JSON Lines의 한 행으로 직렬화

from common.query_log_config import load_project_environment, log_request, logged_request              # 프로젝트 환경 설정 로드와 요청 로그 컨텍스트, 진입점 요청 로그 데코레이터

from ..config import LOG_MODULE, LOG_PROJECT, trace_log_path                                                              # 업무·실행 모듈 이름 및 로컬 요청·쿼리 기록 위치
from .. import mlflow_trace                                             # 가지 질문 전체를 한 Trace 로 묶음
from ..llm_provider import answer_llm                                      # 이 요청이 쓴 답변 LLM
from ..tracing import OpenAI, describe_request, note_span, record_text, trace_request                                    # 추적 설정별 OpenAI 구현, Trace 메타데이터 기록 함수, 요청 Trace 데코레이터
from ..service.trade_candidate_tree_service import BranchReply, ask_branch, branch_context, branch_reply, guard_text, is_asking, plain_reply, reply_text, unknown_numbers, with_history                                                             # 중간 상담이면 번호를 다시 조회하지 않음
from ..model.rule_model import ChoiceAnswers                                                                              # 결과 화면에서 사용자가 고른 답
from ..model.agent_state_model import SearchReuse, TradeState                                                             # Workflow 최종 State 자료형과 앞 차례 검색 결과
from ..performance import finish_performance, log_request_start, new_work_id, prepare_log_files, start_performance        # 날짜별 로그 파일 준비와 요청 성능 기록
from ..model.trade_result_model import TradeResult                                                                        # 화면·CLI 에 돌려주는 결과 자료형
from ..service.trade_answer_service import CITATION, TradeAnswerService                                                   # 답변 생성과 답변에서 인용 ID를 찾는 정규식
from ..service.trade_graph_search_service import TradeGraphSearchService                                                  # Graph Agent의 관계 탐색과 Neo4j 원문 연결
from ..service.trade_guard_service import TradeGuardService                                                               # 질문·근거·검증된 답변의 안전 검사
from ..service.trade_planner_service import TradePlannerService                                                           # 질문 분석·검색 계획과 재검색 계획
from ..repository.trade_repository import TradeRepository                                                                 # Neo4j 검색 원문과 정책·세율 조회
from ..service.trade_search_service import TradeSearchService                                                             # Neo4j 검색과 HS 후보 선택
from ..service.trade_verification_service import TradeVerificationService                                                 # 답변 정책·근거 대조와 후보 오인 검사
from ..service.trade_workflow_service import TradeWorkflowService                                                         # StateGraph 노드 등록과 Agent 실행

logger = logging.getLogger(__name__)                                                                                      # 공통 요청 처리의 실패 단계와 자원 정리 시간을 남기는 로거

POLICY_CHANGED_ANSWER = "처리 중에 데이터 사용 정책이 바뀌어 결과를 버렸습니다. 다시 질문해 주세요."                                                     # 최종 정책이 최초 검색 시점과 다를 때 기존 근거를 폐기하고 다시 묻도록 안내


# 검색 계층이 만든 항목과, 값이 없거나 버려야 할 때의 빈 값
SEARCH_RESULT_EMPTY = {"documents": [], "gaps": [], "hs_candidates": [], "code_names": {}, "restrictions": [],
                       "usage_notices": [], "chunk_hits": [], "target_candidates": {},
                       "target_evidence": {}, "graph_documents": []}                                                      # 차단·보류할 때 화면에 노출하지 않을 검색 및 그래프 자료의 빈 형태
TECHNIQUE_MESSAGE = "고급 검색 기법은 아직 새 검색 계층에 연결하지 않았습니다."                                                                   # 미연결 technique 인자를 받았을 때 요청을 중단할 안내


# ==============================================================
# 후보 HS6 의 세관장 확인 대상(수입 요건). 답변과 별개인 화면용 조회라 실패해도 답변은 그대로 두고 None(화면은 "확인 필요")
# ==============================================================
def customs_requirements(repository: TradeRepository, candidates: list) -> dict | None:
    codes: list[str] = [item["hs6"] for item in candidates if item.get("hs6")]
    if not codes:
        return None
    try:
        return repository.customs_confirm(codes)
    except Exception as error:                                                                                            # 요건 노드 조회 실패는 답변을 막지 않는다
        logger.warning("수입 요건 조회 실패: type=%s", type(error).__name__)
        return None


# ==============================================================
# 후보·답변에 나온 HS6 아래 한국 10자리 세번(화면에서 "8482.10-□□□□ · 세번 3개" 표기용). 실패해도 답변은 그대로 두고 빈 dict
# ==============================================================
def national_codes(repository: TradeRepository, policy, result: dict, known: dict | None = None) -> dict:
    codes: list[str] = [item["hs6"] for item in result.get("hs_candidates") or [] if item.get("hs6")]                     # 선정 후보의 HS 6자리 목록
    codes += [code for code in (result.get("code_names") or {}) if len(code) == 6]                                        # 답변·질문 칸에 이름이 나온 6자리도 함께 조회
    found: dict = dict(known or {})                                                                                        # 분류 단계에서 이미 조회한 목록은 다시 조회하지 않음
    codes = [code for code in codes if code not in found]

    if not codes or is_asking(result.get("classification")):                                                             # 조회할 번호가 없거나 중간 상담(화면은 트리 번호를 씀)이면
        return found                                                                                                         # 빈 dict (화면은 6자리 표기 그대로)
    try:
        return found | repository.national_codes(policy, codes, (result.get("reference") or {}).get("evaluated_date"))            # 정책·6자리 목록·질문 기준일 -> {hs6: [{code, name}]}
    except Exception as error:                                                                                            # 조회가 실패하면 6자리 표기 그대로
        logger.warning("10자리 세번 조회 실패: type=%s", type(error).__name__)                                                    # 예외 종류만 기록
        return found                                                                                                         # 빈 dict 로 6자리 표기 유지

SETUP_STEP = "준비: Neo4j 연결·검색 색인·Workflow 조립 (첫 실행은 더 걸려요)"                                                               # 화면 진행 단계: Workflow 시작 전
RESULT_STEP = "결과 정리: 수입 요건·10자리 세번 조회 (Neo4j)·정책 재확인"                                                                    # 화면 진행 단계: Workflow 끝난 뒤

# ==============================================================
# 직접 검증용 추적 기록: 요청 한 건의 Agent 경로·선택 사유, 그래프 경로, 근거 ID, 검증·복구를 JSON 한 줄로 남긴다
# 로컬 trace.jsonl에 요청별 질문·배정·그래프 경로·검증 이력을 한 줄 추가
# SQL·Cypher 로그와 같은 요청 ID를 쓰며, 이 파일 기록 경로는 외부 Langfuse 원문 전송 토글과 별개다.
# ==============================================================
def write_trace(question: str, result: TradeResult) -> None:
    record: dict[str, object] = {"request_id": result["request_id"], "trace_id": result.get("trace_id"), "question": question,
                                 "status": result["status"],
                                 "reason": result.get("withheld_reason") or result.get("blocked_reason"),
                                 "agents": result["agent_log"], "graph": result["graph"],
                                 "evidence_ids": [doc["id"] for doc in result["documents"]], "cited_ids": result["cited_ids"],
                                 "verifications": result["verification_history"], "recovery": result["recovery"]}         # 원문 전체 대신 요청 판정·근거 ID·실행 이력을 추적용 한 행으로 구성
    trace_path = trace_log_path()                                                                                         # 날짜 폴더 밖 trace.jsonl 위치(pytest·TRADE_LOG_SUBDIR 실행은 하위 폴더)

    trace_path.parent.mkdir(parents=True, exist_ok=True)                                                                  # 첫 요청에서도 부모 폴더가 없으면 만들고 이미 있으면 재사용
    with open(trace_path, "a", encoding="utf-8") as file:                                                                 # append 모드로 앞 요청 기록을 보존하고 블록 종료 시 파일 정리
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")                                            # 한글을 유지하고 JSON 기본 타입이 아닌 값은 문자열로 변환


RESOURCE_LOCK = threading.Lock()                                                                                          # 공유 자원의 최초 생성·정리를 한 번에 한 스레드만 하게 하는 잠금

# ==============================================================
# 프로세스에서 공유할 Neo4j Repository·OpenAI Client를 생성
# 연결 풀·Driver·HTTP 연결은 프로세스에서 한 번만 만들고 요청은 거기서 연결을 빌려 쓴다. 요청 상태는 이 객체들에 두지 않는다.
# 생성이 실패하면 결과를 보관하지 않아 다음 요청이 다시 시도하고, 만들던 자원은 닫는다. 실행 중 Neo4j 에는 접속하지 않는다.
# @lru_cache 는 인자가 같은 호출의 결과를 보관한다. 이 함수는 인자가 없어 결과 하나를 재사용한다.
# ==============================================================
@lru_cache(maxsize=1)
def create_resources() -> tuple[TradeRepository, OpenAI]:
    repository = TradeRepository()                                                                                        # Neo4j 객체 생성(Driver 는 첫 조회 때)

    try:
        client = OpenAI(max_retries=0, timeout=30.0)                                                                      # SDK 자동 재시도 없이 호출당 제한 시간 30초
    except Exception:
        try:
            TradeGraphController().close_resources(repository, None)                                                      # 만들던 Repository 를 닫고 원래 예외를 전달
        except Exception as close_error:
            logger.error("자원 정리 실패: type=%s", type(close_error).__name__)
        raise
    return repository, client


# ==============================================================
# 요청이 쓸 공유 자원을 반환. 동시에 들어온 첫 요청들이 자원을 중복 생성하지 않도록 잠근다.
# ==============================================================
def shared_resources() -> tuple[TradeRepository, OpenAI]:
    with RESOURCE_LOCK:                                                                                                   # 공유 자원의 최초 생성·정리를 한 번에 한 스레드만 하게 하는 잠금
        return create_resources()


# ==============================================================
# 공유 자원을 닫고 다음 호출이 새로 만들게 비운다. 프로세스 종료 때 자동 실행되며, 정리가 실패해도 나머지를 모두 닫고 첫 예외를 올린다.
# ==============================================================
def close_shared_resources() -> None:
    with RESOURCE_LOCK:                                                                                                   # 공유 자원의 최초 생성·정리를 한 번에 한 스레드만 하게 하는 잠금
        if create_resources.cache_info().currsize == 0:
            return
        repository, client = create_resources()
        create_resources.cache_clear()                                                                                    # 닫은 자원을 다음 호출이 다시 쓰지 않게 비움
    TradeGraphController().close_resources(repository, client)


atexit.register(close_shared_resources)                                                                                   # 프로세스가 끝날 때 연결 풀·Driver·HTTP 연결을 정리


# ==============================================================
# 앱 시작 때 첫 질문의 대기 시간을 줄이도록 자원과 검색 색인을 백그라운드에서 준비
# 준비가 실패해도 질문 요청이 같은 경로로 다시 시도한다.
# ==============================================================
@lru_cache(maxsize=1)
def warm_up() -> None:
    def prepare() -> None:
        record = start_performance(new_work_id("warm_up"), "warm_up")
        failure: BaseException | None = None

        try:
            repository, client = shared_resources()
            repository.territories, repository.sources                                                                    # 화면과 검색에서 반복 조회할 기준 정보를 미리 읽음
            TradeSearchService(client, repository).corpus                                                                 # 검색 청크·품명·BM25 색인을 미리 만들어 첫 요청의 대기를 줄임
            mlflow_trace.client()                                              # 켜져 있으면 첫 질문 전에 연결
        except Exception as error:
            failure = error
            logger.warning("미리 준비 실패: %s", type(error).__name__)
        finally:
            finish_performance(record, None, failure)

    threading.Thread(target=prepare, daemon=True).start()                                                                 # 프로세스 종료를 막지 않는 백그라운드 작업

# ==============================================================
# 결과 정리 단계에 붙일 한 줄: 후보 6자리마다 수입 요건이 있는지·없는지·확인이 필요한지 센다
#   입력: 조립한 결과(hs_candidates, requirements). 반환: (화면 문구, 색 gray·orange·red)
# ==============================================================
def result_note(result: dict) -> tuple[str, str]:
    if result.get("status") == "WITHHELD" and result.get("withheld_reason") == "POLICY_CHANGED":                          # 처리 중 정책이 바뀌어 결과를 버린 경우
        return "처리 중 데이터 사용 정책이 바뀌어 결과를 버림", "red"                                                                        # 버렸다는 사실만 빨간 글씨로
    codes: list[str] = list(dict.fromkeys(item["hs6"] for item in result.get("hs_candidates") or [] if item.get("hs6")))  # 후보 6자리 목록 (순서 유지, 중복 제거)
    if not codes:                                                                                                         # 후보가 없으면
        return "후보 번호 없음", "gray"                                                                                         # 수입 요건을 셀 것이 없음
    found: dict | None = result.get("requirements")                                                                       # 6자리별 수입 요건 조회 결과 {hs6: {checked, total, items}}
    if found is None:                                                                                                     # 조회 자체가 실패했으면 (테이블 없음 등)
        return f"후보 {len(codes)}개 · 수입 요건 조회 실패", "orange"                                                                # 실패를 주황으로 알림
    has = need = none = 0                                                                                                 # 요건 있음·확인 필요·요건 없음 개수 (지역 변수)
    for code in codes:                                                                                                    # 후보 6자리마다
        entry: dict = found.get(code) or {}                                                                               # 이 6자리의 조회 결과 (없으면 빈 dict)
        if entry.get("items"):                                                                                            # 요건 줄이 하나라도 있으면
            has += 1                                                                                                      # 요건 있음
        elif entry.get("checked") and entry.get("checked", 0) >= entry.get("total", 0):                                   # 10자리를 다 조회했고 요건이 없으면
            none += 1                                                                                                     # 요건 없음
        else:
            need += 1                                                                                                     # 조회 기록이 없거나 일부만 조회됨
    parts: list[str] = [f"{name} {count}개" for name, count in (("요건 있음", has), ("요건 없음", none), ("확인 필요", need)) if count]  # 개수가 있는 것만 "이름 N개"로
    return f"후보 {len(codes)}개 수입 요건: {' · '.join(parts)}", "orange" if need else "gray"                                   # 확인 필요가 있으면 주황, 아니면 회색


# ==============================================================
# 화면의 진행 칸에 방금 끝난 단계의 결과 한 줄을 붙임. 화면 함수에 note 가 없거나 실패해도 처리는 계속한다
# ==============================================================
def tell_note(progress: Callable[[str], None] | None, note: tuple[str, str]) -> None:
    if progress is None or not callable(getattr(progress, "note", None)):                                                 # 알림 함수가 없거나 결과 줄을 받지 못하는 화면이면
        return                                                                                                            # 아무것도 하지 않음
    try:
        progress.note(*note)                                                                                              # 화면 함수에 (문구, 색) 전달
    except Exception as error:                                                                                            # 화면 쪽 실패는
        logger.warning("진행 결과 표시 실패: %s", type(error).__name__)                                                           # 예외 종류만 남기고 처리는 계속


# ==============================================================
# 화면에 진행 단계를 알림. 알림 함수가 없거나 실패해도 처리는 계속한다
# ==============================================================
def tell(progress: Callable[[str], None] | None, step: str) -> None:
    if progress is None:                                                                                                  # 알림 함수가 없으면
        return                                                                                                            # 아무것도 하지 않음
    try:
        progress(step)                                                                                                    # 화면 함수에 단계 이름 전달
    except Exception as error:                                                                                            # 화면 쪽 실패는
        logger.warning("진행 단계 표시 실패: %s", type(error).__name__)                                                           # 예외 종류만 남기고 처리는 계속


# ==============================================================
# 요청 한 건의 입력 확인 → 자원 생성 → Workflow 조립·실행 → 결과 조립 → 자원 정리를 직접 수행하는 Controller
# Neo4j Repository 하나로 검색·관계 탐색·원문 조회를 하고, 응답 직전에 최신 데이터 사용 정책으로 결과를 다시 확인한다. Neo4j 장애 때 Neo4j 로 전환하지 않는다.
# 상속 없이 이 클래스만 읽으면 요청 처리 전체를 Ctrl+클릭으로 따라갈 수 있다. 값은 인자로 전달하고 인스턴스에 요청 상태를 두지 않는다.
# ==============================================================
class TradeGraphController:
    MODE = "GraphRAG"                                                                                                     # 공통 요청 로그에서 프로젝트 실행 모드를 구분

    # ==============================================================
    # 요청 한 건 실행
    # status: SEARCH_ONLY, ANSWERED(검증 통과), WITHHELD(근거 부족·검증 실패·범위 밖), BLOCKED(안전 정책 차단)
    # 실행 오류는 예외로 전달한다. 안전성 검사를 실행하지 못하면 답변 없이 RuntimeError("guard_unavailable").
    # region 요청 한 건 실행
    # 입력은 질문, 검색 전용 여부, 선택적 기법이며 * 뒤의 인자는 이름으로만 지정한다.
    # 반환값에는 요청 ID와 추적이 활성화된 경우 Trace 식별 정보가 포함된다.
    # technique 는 공개 시그니처 호환을 위해 유지하며, 값이 있으면 입력 정리·자원 생성 전에 NotImplementedError 로 거절한다.
    # 고급 RAG 기법은 새 검색 계층에 연결되지 않았다. Trace 메타데이터에는 technique=None 으로 기록한다.
    # reuse 는 같은 상담에서 이어서 답할 때 앞 결과의 search_reuse, progress 는 진행 단계를 받을 화면 함수다(둘 다 없어도 된다).
    # endregion
    # ==============================================================
    def answer(self, question: str, *, search_only: bool = False, technique: str | None = None,
               choices: ChoiceAnswers | None = None, reuse: SearchReuse | None = None,
               progress: Callable[[str], None] | None = None) -> TradeResult:
        if technique:                                                                                                     # 고급 검색 보조 코드가 현재 Workflow에 연결되지 않아 요청을 거절
            raise NotImplementedError(TECHNIQUE_MESSAGE)                                                                  # 미연결 기능 요청은 Neo4j·LLM 자원을 만들기 전에 호출자에게 알림

        question = question.strip()                                                                                       # 공백만 입력한 요청을 빈 문자열과 같은 조건으로 검증

        if not question:                                                                                                  # 양끝 공백을 제거한 결과가 비면 자원 생성 전에 입력 오류 반환
            raise ValueError("질문을 입력하세요.")                                                                                # 빈 질문은 ValueError 로 호출자에게 알림

        load_project_environment()                                                                                        # Client 또는 Repository 생성 전에 프로젝트 환경 설정 로드
        started = perf_counter()                                                                                          # 자원 조립부터 정리까지 포함하는 전체 실행 시간의 측정 시작점

        with log_request(LOG_PROJECT, LOG_MODULE, self.MODE, question) as request:                                        # 요청 로그 컨텍스트가 요청 ID의 수명과 로그 연결을 관리
            prepare_log_files(request)                                                                                    # 날짜가 바뀌었으면 오늘 폴더의 로그 파일로 옮김
            performance = start_performance(request.request_id)                                                           # 이 요청의 Cypher·LLM 호출 시간을 모을 성능 기록 시작
            log_request_start(request.request_id, self.MODE, question)                                                    # 요청 시작을 터미널에 한 줄로 알림
            result_status: str | None = None                                                                              # 성능 기록에 남길 응답 상태(실패 시 None)
            failure: BaseException | None = None                                                                          # 성능 기록에 남길 실패 예외(성공 시 None)
            describe_request(request.request_id, search_only=search_only, technique=None)                                 # 파일 로그의 요청 ID를 현재 Trace와 연결(technique은 항상 None)
            record_text(question=question)                                                                                # 평가·시연 설정일 때만 질문 원문 기록
            workflow: TradeWorkflowService | None = None                                                                  # 오류 로그의 실행 단계(stage) 확인용

            # --------------------------------------------------------------
            # 요청 자원 수명
            # 연결 풀·Driver·OpenAI Client 는 프로세스에서 공유하므로 요청이 만들지도 닫지도 않는다. 요청마다 새로 만드는 것은 검색 객체(정책 스냅샷)와 Workflow 이다.
            # --------------------------------------------------------------
            try:
                tell(progress, SETUP_STEP)                                                                                # 화면: 자료·모델 준비 (첫 실행은 오래 걸림)
                repository, client = shared_resources()                                                                   # 공유 Neo4j Repository 와 OpenAI Client(연결 풀·Driver 는 프로세스 단위)
                search: TradeSearchService = TradeSearchService(client, repository)                                       # Planner와 Retrieval Agent가 같은 정책 스냅샷을 쓰는 검색 객체
                workflow = self.create_workflow(client, repository, search)                                               # Agent Service를 조립한 Workflow 생성
                performance.stages["setup"] = perf_counter() - started                                                    # Controller 초기화(자원·Workflow 조립) 시간
                workflow_started = perf_counter()                                                                         # Workflow 실행 시간 측정 시작
                state: TradeState = workflow.run(question, search_only, choices=choices, reuse=reuse, progress=progress)  # Agent 실행과 분기는 조립한 Workflow에 위임
                performance.stages["workflow"] = perf_counter() - workflow_started                                        # Agent 실행 전체 시간
                performance.agents = [{"agent": entry["agent"], "seconds": entry["seconds"]}                              # Agent별 실행 시간
                                      | {key: True for key in ("early", "reused") if entry.get(key)}                      # 미리 시작한 결과·앞 차례 결과를 썼으면 표시
                                      for entry in state.get("agent_log", [])]
                result_started = perf_counter()                                                                           # 결과 조립·정책 재확인 시간 측정 시작
                tell(progress, RESULT_STEP)                                                                               # 화면: 관세율·수입 요건을 읽어 결과 정리
                result: TradeResult = self.build_result(state, repository, search)                                        # 화면·CLI가 읽을 결과 조립과 최종 정책 서명 확인
                tell_note(progress, result_note(result))                                                                  # 화면: 수입 요건 조회 결과 한 줄
                performance.stages["result"] = perf_counter() - result_started                                            # 결과 조립과 정책 재확인 시간
                result_status = result["status"]                                                                          # 성능 기록에 남길 응답 상태
                performance.verification = result.get("verification_history", [])                                         # 터미널 요약에 쓸 검증 이력
                performance.recovery = result.get("recovery")                                                             # 터미널 요약에 쓸 복구 방식
                trace_id: str | None = get_trace_client().get_current_trace_id()                                          # 추적을 사용하지 않으면 ID가 없을 수 있음
                performance.trace_id = trace_id                                                                           # performance.log 에 같은 Langfuse Trace ID 를 남김
                result |= {"request_id": request.request_id, "trace_id": trace_id,                                        # 파일 로그 요청 ID와 추적이 활성화된 경우의 Trace 조회 정보를 응답에 추가
                           "trace_url": get_trace_client().get_trace_url(trace_id=trace_id) if trace_id else None}
                record_text(answer=result.get("answer"))                                                                  # 사용자 응답 원문은 현재 추적 설정이 허용할 때만 기록
                mlflow_trace.describe(result_status=result_status, answer_llm=answer_llm.get())
                mlflow_trace.note(result_status=result_status, withheld_reason=result.get("withheld_reason"), blocked_reason=result.get("blocked_reason"),
                                  has_tree=bool((result.get("classification") or {}).get("tree")), recovery=result.get("recovery"),
                                  candidates=[row["hs6"] for row in result.get("hs_candidates") or []])
                return result                                                                                             # 결과 변환과 요청 식별자 연결이 끝난 최종 응답 반환
            except Exception as error:
                logger.error("실행 실패: stage=%s type=%s",                                                                   # 오류 문구에 섞일 수 있는 비밀값 제외
                             workflow.stage if workflow else "setup", type(error).__name__)
                failure = error                                                                                           # 성능 기록에 남길 실패 예외
                raise                                                                                                     # except의 인자 없는 raise는 현재 예외를 원래 경로로 다시 전달
            finally:
                finish_performance(performance, result_status, failure)                                                   # 요청 처리 실패를 성능 기록에 남김(공유 자원은 요청이 닫지 않음)
                logger.info("전체 실행: %.3fs", perf_counter() - started)                                                     # setup부터 결과 조립까지 포함한 전체 실행 시간

    # ==============================================================
    # 검색, 그래프, 답변, 검증과 Guard Service를 조립해 Workflow를 만든다
    # Graph Search Service는 같은 Neo4j Repository 로 관계를 찾고 대응하는 원문도 읽는다.
    # ==============================================================
    def create_workflow(self, client: OpenAI, repository: TradeRepository, search: TradeSearchService) -> TradeWorkflowService:
        return TradeWorkflowService(TradePlannerService(client, search), search,                                          # 질문 분석·Neo4j 검색·Neo4j 탐색·답변·검증·Guard 의존 객체를 Workflow에 주입
                                    TradeGraphSearchService(repository), TradeAnswerService(client),
                                    TradeVerificationService(client), TradeGuardService())

    # ==============================================================
    # 공유 Repository와 Client를 정리(close_shared_resources 가 프로세스 종료 때 호출)
    # 만들어지지 않은(None) 자원은 건너뛴다. 순서는 Repository → Client 이며 하나가 실패해도 나머지를 모두 닫고 처음 생긴 예외를 올린다.
    # ==============================================================
    def close_resources(self, repository: TradeRepository | None, client: OpenAI | None) -> None:

        first_error: Exception | None = None                                                                              # 가장 먼저 생긴 정리 예외(모두 시도한 뒤 이것을 올림)

        if repository is not None:                                                                                        # Repository를 만들기 전에 실패했으면 닫을 대상이 없음
            try:
                repository.close()                                                                                        # Neo4j Driver(연결 풀)를 닫음
            except Exception as error:
                first_error = error                                                                                       # 실패해도 아래 자원 정리를 계속함
                logger.error("Repository 정리 실패: type=%s", type(error).__name__)                                           # 예외 종류만 기록

        if client is not None:                                                                                            # Client를 만들기 전에 실패했으면 닫을 대상이 없음
            try:
                client.close()                                                                                            # 요청이 직접 만든 OpenAI Client 연결을 종료
            except Exception as error:
                first_error = first_error or error                                                                        # 앞에서 실패했으면 그 예외를 유지
                logger.error("OpenAI Client 정리 실패: type=%s", type(error).__name__)                                        # 예외 종류만 기록

        if first_error is not None:                                                                                       # 하나라도 실패했으면 모두 시도한 뒤 첫 예외를 호출자에게 전달
            raise first_error                                                                                             # 정리 실패를 숨기지 않음

    # ==============================================================
    # Workflow 종료 State를 공통 응답 형식으로 변환
    # State 키가 아직 없을 수 있어 기본값을 쓰고 차단·범위 밖 결과의 검색 근거와 순위를 숨긴다.
    # ==============================================================
    def build_base_result(self, state: TradeState) -> TradeResult:
        status = state.get("status") or "SEARCH_ONLY"                                                                     # 종료 상태가 없으면 답변 없이 근거만 만든 검색 전용 실행으로 판단
        reason: str | None = state.get("withheld_reason") or (                                                            # 직접 종료 사유가 없으면 검증 Agent의 보류 사유 사용
                               state.get("verification") or {}).get("withheld_reason")
        hidden = status == "BLOCKED" or reason == "out_of_scope"                                                          # 차단·범위 밖 요청은 검색 자료를 반환하지 않는다
        result: TradeResult = {"status": status, "steps": state.get("steps", []),                                         # State 중 화면·CLI가 소비할 키만 기본값과 함께 공통 응답으로 구성
                               "documents": [] if hidden else state.get("documents") or [],
                               "rankings": {} if hidden else state.get("rankings", {}),
                               "hs_codes": state.get("hs_codes", []), "gaps": state.get("gaps", []),
                               "analysis": state.get("analysis"), "notices": state.get("notices", []),
                               "reranking_skipped": state.get("reranking_skipped", False),
                               "vector_used": state.get("vector_used", False)}

        if state.get("advanced"):                                                                                         # 고급 검색 기법의 실행 기록이 있을 때만 선택적으로 결과에 추가
            result["advanced"] = state["advanced"]                                                                        # 기법별 재작성·하위 질문·HyDE 등 해당 모듈이 실제 기록한 값 보존

        if state.get("status"):                                                                                           # 종료 상태가 있는 경우에만 답변·판정·종료 원인을 추가
            result |= {"answer": state["answer"], "verification": state.get("verification"),                              # 상태가 끝난 요청에만 답변과 검증 판정, 종료 원인을 응답에 추가
                       "withheld_reason": reason, "blocked_reason": state.get("blocked_reason")}
        return result                                                                                                     # Controller와 View가 공유할 최종 응답에 요청 식별자·검증·추적 메타데이터를 합친 결과 반환

    # ==============================================================
    # 공통 응답에 그래프·판정 이력을 추가하고 최종 정책 서명으로 결과를 재확인
    # 차단·범위 밖의 경우 그래프 추적과 근거를 화면 결과에서 제거한다.
    # ==============================================================
    def build_result(self, state: TradeState, repository: TradeRepository, search: TradeSearchService) -> TradeResult:
        result: TradeResult = self.build_base_result(state)                                                               # 상위 요청 결과에 기본 상태·답변·실행 단계 포함
        hidden = result["status"] == "BLOCKED" or state.get("withheld_reason") == "out_of_scope"                          # 안전 차단이나 범위 밖 질문에는 검색 자료를 결과에서 감춤
        search_fields: dict = {}                                                                                          # 화면에 보여 줄 검색 자료 필드를 모을 새 dict
        for key, empty in SEARCH_RESULT_EMPTY.items():                                                                    # 필드마다 숨김 여부에 따라 값을 고름
            if hidden:                                                                                                    # 차단·범위 밖 종료이면 근거를 노출하지 않음
                search_fields[key] = empty                                                                                # 빈 기본값으로 대체
            else:
                search_fields[key] = state.get(key) or empty                                                              # State 값이 없거나 비어 있으면 빈 기본값
        result |= search_fields                                                                                           # 검색 자료 필드를 공통 결과에 합침
        result |= {"analysis": state.get("analysis"), "plan": state.get("plan"), "reference": state.get("reference"),
                   "agent_log": state.get("agent_log", []), "llm_usage": state.get("llm_usage"),
                   "recovery": state.get("recovery"), "graph": None if hidden else state.get("graph"),
                   "verification_history": state.get("verification_history", [])}                                         # 그래프 추적·Supervisor 이력·Verification 이력을 응답 계약에 병합
        result |= {"rule_path": None if hidden else state.get("rule_path"), "badge": None if hidden else state.get("badge"),  # 규정 단계 경로·근거 등급
                   "branch_points": [] if hidden else state.get("branch_points") or [], "choices": state.get("choices") or {},  # 갈림 지점과 이번 실행에 받은 사용자 답
                   "search_reuse": None if hidden else state.get("search_reuse")}                                         # 다음 차례가 다시 쓸 근거 검색·그래프 결과

        result["classification"] = (state.get("choices") or {}).get("case") if hidden else state.get("classification")  # 막힌 요청은 앞 차례의 상태를 그대로 둠
        result["requirements"] = None if hidden else customs_requirements(repository, result.get("hs_candidates") or [])  # 후보의 수입 요건(DB 값)
        result["national_codes"] = {} if hidden else national_codes(repository, search.policy, result, (state.get("code_lists") or {}).get("nationals"))                    # 후보 6자리 아래 10자리 세번(그래프 값)

        if repository.load_policy().signature != search.policy.signature:                                                 # 처리 중 정책 변경 시 이전 정책으로 마련한 그래프·근거를 포함해 응답을 정리
            result |= SEARCH_RESULT_EMPTY | {"status": "WITHHELD", "withheld_reason": "POLICY_CHANGED",
                                             "answer": POLICY_CHANGED_ANSWER, "notices": [], "verification": None,
                                             "rule_path": None, "badge": None, "branch_points": [], "classification": None,
                                             "graph": None, "verification_history": [], "search_reuse": None}             # 정책 변경 시 검색 결과·그래프·검증 기록을 모두 폐기
        note_span({                                                                       # 상태·종료 사유·복구·사용량을 요청의 외부 추적 메타데이터에 추가
            "status": result["status"], "end_reason": result.get("withheld_reason") or result.get("blocked_reason"),
            "recovery": result["recovery"], "llm_usage": result["llm_usage"]})
        return result                                                                                                     # 최종 정책 확인과 trace 메타데이터 기록 후 Controller 응답 반환


# ==============================================================
# 의사결정 트리의 가지별 자유 질문: 입력·근거·출력 안전 검사를 거쳐 모델 1번. 분류 상태는 바꾸지 않음
# ==============================================================
BRANCH_FAILED = "지금은 답하지 못했어요. 잠시 뒤 다시 물어봐 주세요."
BRANCH_UNKNOWN_NUMBER = "자료에서 확인되지 않는 번호가 섞여 있어 답을 보여 드리지 않았어요. 사전심사나 전문가 확인을 권해요."


@lru_cache(maxsize=1)
def branch_guard() -> TradeGuardService:
    return TradeGuardService()


@mlflow_trace.traced_request("trade-branch-question")
def answer_tree_question(question: str, case: dict, picks: dict, key: str, asked: str = "", history: list[dict] | None = None) -> BranchReply:
    load_project_environment()
    started = perf_counter()

    with log_request(LOG_PROJECT, LOG_MODULE, TradeGraphController.MODE, question) as request:
        prepare_log_files(request)
        performance = start_performance(request.request_id)
        log_request_start(request.request_id, TradeGraphController.MODE, question)
        describe_request(request.request_id, search_only=False, technique="branch_question")
        status: str | None = None
        failure: BaseException | None = None

        try:
            _, client = shared_resources()
            guard: TradeGuardService = branch_guard()
            context: str = with_history(branch_context(case, case["tree"], picks, key), history or [])                              # picks: {item_id: 고른 번호}

            if blocked := guard.check_input(guard_text(case, case["tree"], picks, key, question)) or guard.check_documents(context):
                status = blocked["status"]
                return plain_reply(blocked["answer"])
            found = ask_branch(client, f"{context}\n\n질문: {question}")

            if found is None:
                status = "WITHHELD"
                return plain_reply(BRANCH_FAILED)
            reply: BranchReply = branch_reply(found, history or [])

            if unknown_numbers(reply_text(reply), context):
                status = "WITHHELD"
                return plain_reply(BRANCH_UNKNOWN_NUMBER)
            checked = guard.check_output(question, reply_text(reply))
            status = checked.get("status", "ANSWERED")
            return plain_reply(checked["answer"]) if "answer" in checked else reply
        except Exception as error:
            logger.error("가지 질문 실패: type=%s", type(error).__name__)
            failure = error
            return plain_reply(BRANCH_FAILED)
        finally:
            finish_performance(performance, status, failure)
            logger.info("가지 질문 실행: %.3fs", perf_counter() - started)


# ==============================================================
# CLI·Streamlit·평가가 호출하는 단일 질문 진입점
# 바깥 요청 로그 데코레이터와 안쪽 Trace 데코레이터 아래 답변 실행·인용 ID 추출·로컬 기록을 수행한다.
# ==============================================================
@logged_request(LOG_PROJECT, LOG_MODULE, TradeGraphController.MODE)
@trace_request
def answer_trade_graph_question(question: str, *, search_only: bool = False, technique: str | None = None,
                                choices: ChoiceAnswers | None = None, reuse: SearchReuse | None = None,
                                progress: Callable[[str], None] | None = None) -> TradeResult:
    result: TradeResult = TradeGraphController().answer(question, search_only=search_only, technique=technique, choices=choices,
                                                        reuse=reuse, progress=progress)  # Controller가 요청 단위 자원·Workflow·최종 정책 검사를 수행
    result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(result["answer"])))
                           if result["status"] == "ANSWERED" else [])                                                     # 답변 상태일 때만 인용 ID를 첫 등장 순서대로 추출
    write_trace(question.strip(), result)                                                                                 # 질문과 결과를 로컬 검증 기록에 함께 남김
    return result                                                                                                         # CLI·화면·평가 호출부에 GraphRAG 결과 전달
