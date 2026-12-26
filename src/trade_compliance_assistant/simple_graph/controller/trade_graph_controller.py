"""Controller: 질문 한 건의 실행 순서와 자원을 관리합니다.

    answer_trade_question()          화면·CLI 가 부르는 진입점
      └ TradeGraphController.run     공유 자원 → 워크플로(Supervisor 와 Agent) → 정책 재확인 → 추적 기록

추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_graph/<날짜>/ 의 replay.cypher, performance.log 와 simple_graph/trace.jsonl 을 잇습니다.
"""

import json                                                                                                                                  # Graph Agent 추적 결과를 JSON 한 줄로 기록
import logging                                                                                                                               # 자원 준비 오류와 요청 경과 시간 기록
import threading                                                                                                                             # 초기화 중복 방지용 잠금과 백그라운드 준비 스레드
from functools import lru_cache                                                                                                              # 프로세스의 Oracle·OpenAI 자원 생성과 사전 준비를 호출 단위로 캐시
from time import perf_counter                                                                                                                # 요청 단위 전체 경과 시간의 단조 시계


from common.query_log_config import load_project_environment, log_request, logged_request                                 # 파일 쿼리 로그의 요청 구분

from ..config import LOG_MODULE, LOG_PROJECT, trace_log_path                                                                                 # SQL·Cypher·JSONL 파일 위치와 요청 로그 분류
from ..llm_provider import answer_llm
from ..tracing import OpenAI, describe_request, note_result, request_trace, trace_branch, trace_request    # Langfuse 실행 추적
from ..service.trade_answer_service import CITATION, POLICY_CHANGED_ANSWER, TradeAnswerService                                               # 인용 추출 규칙·정책 변경 안내와 답변 생성 Service
from ..service.trade_graph_search_service import TradeGraphSearchService                                                                     # 허용 그래프 경로를 Oracle 근거로 연결하는 Service
from ..service.trade_planner_service import TradePlannerService                                                                              # 질문 분석과 검색·관계 탐색 계획 수립
from ..repository.trade_repository import TradeRepository                                                                                    # 공유 Oracle 세션과 키별 원문 조회
from ..service.trade_search_service import TradeSearchService                                                                                # 정책을 적용한 Oracle 검색·정형 조회
from ..service.trade_workflow_service import TradeWorkflowService, ignore_progress                                                           # Agent 노드와 Supervisor 분기를 실행
from ..model.agent_state_model import ProgressCallback, TradeState                                                                           # Workflow 최종 State 와 진행 콜백 자료형
from ..model.trade_result_model import TradeResult                                                                                           # 화면·CLI 에 돌려주는 결과 자료형
from ..model.rule_model import ChoiceAnswers                                                                                                 # 결과 화면에서 사용자가 고른 답
from ..service.trade_candidate_tree_service import BranchReply, ask_branch, branch_context, branch_reply, is_asking, plain_reply, reply_text, unknown_numbers, with_history
from ..performance import add_stage, finish_performance, log_request_start, new_work_id, prepare_log_files, start_performance                # 날짜별 로그 파일 준비와 요청 성능 기록

logger = logging.getLogger(__name__)                                                                                                         # 요청 단계와 실패 사유를 기록하는 모듈 Logger


RESOURCE_LOCK = threading.Lock()                                                                                                             # 첫 초기화와 백그라운드 준비를 직렬화
RESULT_LISTS = {"documents": list, "chunk_hits": list, "hs_candidates": list, "code_names": dict, "gaps": list,                              # State에 없거나 빈 결과를 키마다 list·dict 새 기본값으로 구성하는 함수 목록
                "restrictions": list, "graph_documents": list, "usage_notices": list, "notices": list, "problems": list, "agent_log": list}


# ==============================================================
# 프로세스에서 재사용할 Neo4j Repository와 OpenAI Client를 생성
# @lru_cache는 같은 인자의 결과를 보관한다. 이 함수는 인자가 없어 초기화 결과 하나를 재사용한다.
# ==============================================================
@lru_cache(maxsize=1)                                                                                                                        # 1)=호출 결과를 프로세스에서 재사용하므로 다음 실행에 같은 객체가 전달됨
def create_resources() -> tuple[TradeRepository, OpenAI]:
    """프로세스에서 한 번 만들어 모든 요청이 함께 쓰는 Neo4j Driver(연결 풀)와 OpenAI client. 실행 중 Oracle 에는 접속하지 않는다."""
    load_project_environment()                                                                                                               # Oracle과 OpenAI 접속 객체를 만들기 전에 프로젝트 환경을 준비
    return TradeRepository(), OpenAI(max_retries=0, timeout=60.0)                                                                            # DB 연결은 Repository 첫 조회 때 열고 API 재시도는 끔


# ==============================================================
# 공유 Neo4j 기준 정보와 정책별 BM25 색인을 준비하고 접속 자원을 반환
# ==============================================================
def shared_resources() -> tuple[TradeRepository, OpenAI]:
    """자원과 검색 대상(청크·품명·BM25)을 준비해 돌려준다. 답변은 저장하지 않는다."""

    with RESOURCE_LOCK:                                                                                                                      # 미리 준비와 첫 요청이 겹쳐도 한 번만 읽는다
        repository, client = create_resources()                                                                                              # 공유 자원 두 개를 반환한 튜플을 언패킹
        repository.territories, repository.sources                                                                                           # 화면과 검색에서 반복 조회할 기준 정보를 미리 읽음
        TradeSearchService(client, repository).corpus                                                                                        # 정책이 바뀌면 요청 때 다시 만든다
    return repository, client                                                                                                                # 초기화된 공용 자원 쌍을 실행 계층에 전달


# ==============================================================
# 화면 열기 뒤의 백그라운드 스레드에서 공유 자원을 준비
# ==============================================================
@lru_cache(maxsize=1)                                                                                                                        # 1)=호출 결과를 프로세스에서 재사용하므로 다음 실행에 같은 객체가 전달됨
def warm_up() -> None:
    """앱 시작 때 뒤에서 자원을 준비해 첫 질문이 느려지지 않게 한다. 실패해도 첫 질문 때 다시 시도한다."""

    # ==============================================================
    # 미리 준비가 실패해도 오류 유형만 기록하고 화면 흐름으로 예외를 전파하지 않음
    # ==============================================================
    def prepare() -> None:
        record = start_performance(new_work_id("warm_up"), "warm_up")                                                                        # 요청과 구분되는 준비 작업 성능 기록 시작
        failure: BaseException | None = None                                                                                                 # 준비 실패 시 기록할 예외

        try:                                                                                                                                 # 백그라운드 준비 실패를 사용자 질문 실행 실패로 전파하지 않음
            shared_resources()                                                                                                               # 동일한 초기화 경로로 자원·검색 색인을 준비
        except Exception as error:                                                                                                           # 시작 시 미리 준비에 실패해도 첫 질문에서 다시 시도
            failure = error                                                                                                                  # 성능·오류 기록에 남길 실패 예외
            logger.warning("미리 준비 실패: %s", type(error).__name__)                                                                       # 자격 증명 등 민감 정보가 섞일 수 있어 종류만 남김
        finally:
            finish_performance(record, None, failure)                                                                                        # 준비 시간과 SQL 호출 수를 warm_up 으로 기록

    threading.Thread(target=prepare, daemon=True).start()                                                                                    # 함수를 즉시 호출하지 않고 스레드가 target을 실행. 데몬은 종료를 막지 않음


# ==============================================================
# 현재 정책과 한국 시간 기준일에 관세율을 표시할 수 있는 영역 코드 반환
# ==============================================================
def supported_territories() -> set[str]:
    """오늘 관세율을 쓸 수 있는 관세 영역 코드 (화면 예시의 지원 범위 표시용)."""
    repository, _ = create_resources()                                                                                                       # 두 번째 자원은 지원 범위 확인에 사용하지 않음을 표시
    return repository.supported_territories(repository.load_policy())                                                                        # 최신 데이터 사용 정책을 적용한 코드 집합 반환


# ==============================================================
# 기존 결과에 보류 상태·사유·표시할 문구를 덮은 새 dict를 반환
# ==============================================================
def withheld(result: TradeResult, reason: str, answer: str) -> TradeResult:
    """보류 결과. 사유 코드를 결과와 로그에 남긴다."""
    logger.info("응답 보류 사유: %s", reason)                                                                                                      # 사유 코드만 기록해 근거 원문 노출을 피함
    return result | {"status": "WITHHELD", "withheld_reason": reason, "answer": answer}                                                      # dict 합집합으로 원본을 덮지 않고 보류 결과만 반환


# ==============================================================
# 실행 중 사용 정책이 달라지면 검색·관세·그래프 근거와 답변을 폐기
# ==============================================================
def policy_changed(result: TradeResult) -> TradeResult:
    """처리 중에 정책이 바뀐 요청은 이전 정책으로 모은 자료와 답을 모두 버린다."""
    cleared = {"documents": [], "chunk_hits": [], "hs_candidates": [], "code_names": {}, "gaps": [],                                         # 이전 정책으로 수집한 원문·검색·그래프·답변 보조 자료를 모두 비움
               "restrictions": [], "graph_documents": [], "graph": None, "usage_notices": [], "notices": [], "problems": [],
               "rule_path": None, "badge": None, "branch_points": [], "classification": None}
    return withheld(result | cleared, "POLICY_CHANGED", POLICY_CHANGED_ANSWER)                                                               # 복사한 결과에서 민감 결과를 비우고 변경 사유를 표시


# ==============================================================
# 직접 검증용 추적 기록: 요청 한 건의 Agent 경로·선택 사유, 그래프 경로, 근거 ID 를 JSON 한 줄로 남긴다
# 요청 ID에 그래프 경로·Agent 선택 이유와 근거 및 인용 ID를 연결해 JSONL에 누적
# ==============================================================
def write_trace(request_id: str, question: str, result: TradeResult) -> None:
    record: dict[str, object] = {"request_id": request_id, "question": question, "status": result["status"],                                 # 요청 식별자와 상태·경로·근거를 한 JSON 레코드로 구성
                                 "withheld_reason": result["withheld_reason"], "agents": result["agent_log"], "graph": result["graph"],
                                 "evidence_ids": [doc["id"] for doc in result["documents"]],
                                 "cited_ids": result["cited_ids"]}
    trace_path = trace_log_path()                                                                                                            # 날짜 폴더 밖 trace.jsonl 위치(pytest·TRADE_LOG_SUBDIR 실행은 하위 폴더)

    trace_path.parent.mkdir(parents=True, exist_ok=True)                                                                                     # 첫 요청에서도 부모 폴더가 없으면 만들고 이미 있으면 재사용
    with open(trace_path, "a", encoding="utf-8") as file:                                                                                    # 한 줄 추가 모드로 열고 정상·예외 종료 때 파일을 닫음
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")                                                               # 한글을 이스케이프하지 않은 JSON 한 줄을 추가 기록


# ==============================================================
# 질문 단위 GraphRAG 자원과 검색·답변 Workflow를 조립
# ==============================================================
# 후보 HS6 의 세관장 확인 대상(수입 요건). 답변과 별개인 화면용 조회라 실패해도 답변은 그대로 두고 None(화면은 "확인 필요")
# ==============================================================
def customs_requirements(repository: TradeRepository, candidates: list) -> dict | None:
    codes: list[str] = [item["hs6"] for item in candidates if item.get("hs6")]
    if not codes:
        return None
    try:
        return repository.customs_confirm(codes)
    except Exception as error:                                                                                                               # 테이블이 아직 없거나 조회가 실패해도 답변은 막지 않는다
        logger.warning("수입 요건 조회 실패: type=%s", type(error).__name__)
        return None

# ==============================================================
# 후보·답변에 나온 HS6 아래 한국 10자리 세번(화면에서 "8482.10-□□□□ · 세번 3개" 표기용). 실패해도 답변은 그대로 두고 빈 dict
# ==============================================================
def national_codes(repository: TradeRepository, policy, result: dict, known: dict | None = None) -> dict:
    codes: list[str] = [item["hs6"] for item in result.get("hs_candidates") or [] if item.get("hs6")]                                        # 선정 후보의 HS 6자리 목록
    codes += [code for code in (result.get("code_names") or {}) if len(code) == 6]                                                           # 답변·질문 칸에 이름이 나온 6자리도 함께 조회
    found: dict = dict(known or {})                                                                                        # 분류 단계에서 이미 조회한 목록은 다시 조회하지 않음
    codes = [code for code in codes if code not in found]

    if not codes or is_asking(result.get("classification")):
        return found
    try:
        return found | repository.national_codes(policy, codes, (result.get("reference") or {}).get("evaluated_date"))                               # 정책·6자리 목록·질문 기준일 -> {hs6: [{code, name}]}
    except Exception as error:                                                                                                               # 조회가 실패하면 6자리 표기 그대로
        logger.warning("10자리 세번 조회 실패: type=%s", type(error).__name__)                                                                       # 예외 종류만 기록
        return found                                                                                                                            # 빈 dict 로 6자리 표기 유지

# ==============================================================
# 화면용 조회 묶음: 수입 요건·10자리 세번 (답변과 별개라 실패해도 답변은 그대로). 범위 밖·차단이면 비움
#   입력: Repository, 사용 정책, 조립한 결과. 반환: 결과에 더할 dict
# ==============================================================
def screen_lookups(repository: TradeRepository, policy, result: dict, known: dict | None = None) -> dict:
    if result.get("status") == "BLOCKED" or (result.get("withheld_reason") or "").lower() == "out_of_scope":                                 # 차단·범위 밖이면 조회하지 않음
        return {"requirements": None, "national_codes": {}}                                                             # 빈 값
    return {"requirements": customs_requirements(repository, result.get("hs_candidates") or []),                                             # 후보의 수입 요건(DB 값)
            "national_codes": national_codes(repository, policy, result, known)}                                                                    # 후보 6자리 아래 10자리 세번

# ==============================================================
class TradeGraphController:

    # ==============================================================
    # 프로세스 공용 Neo4j Repository 로 검색·그래프 탐색·답변을 실행
    # 반환은 검색·그래프 자료, 상태, 안내와 보류 사유를 담은 dict다.
    # 실행 완료 뒤 최신 데이터 사용 정책을 읽어 시작 때의 서명과 비교한다.
    # 조회 실패는 예외로 처리하며 정책이 다르면 기존 결과를 비운다.
    # region 프로세스 공용 Neo4j Repository 로 검색·그래프 탐색·답변을 실행
    # Driver 는 프로세스가 공유하므로 요청에서 닫지 않고 finally 에서 요청 시간만 기록한다. Neo4j 장애 때 Oracle 로 전환하지 않는다.
    # 보류 사유는 정책 변경·제한, 범위 밖, 근거 부족, 모델 보류, 검사 실패로 구분한다.
    # endregion
    # ==============================================================
    def run(self, question: str, search_only: bool = False, progress: ProgressCallback = ignore_progress,
            choices: ChoiceAnswers | None = None) -> TradeResult:
        question = question.strip()                                                                                                          # 앞뒤 공백을 제거한 값으로 입력을 확인하고 검색

        if not question:                                                                                                                     # 공백 제거 뒤에도 질문 내용이 남았는지 확인
            raise ValueError("질문을 입력하세요.")                                                                                                   # 빈 질문은 DB·API를 호출하기 전에 거부
        started = perf_counter()                                                                                                             # finally 에서 성공·실패 모두의 실행 시간을 계산
        repository, client = shared_resources()                                                                                              # 프로세스 공유 Neo4j Repository와 OpenAI Client
        add_stage("resources", perf_counter() - started)                                                                                     # 공유 자원 확보(첫 요청이면 준비 포함) 시간

        try:                                                                                                                                 # 검색·답변 중 예외가 나도 요청 시간 로깅은 finally에서 수행
            search: TradeSearchService = TradeSearchService(client, repository)                                                              # 요청 정책과 검색 문서 색인을 가진 검색 Service
            respond_started = perf_counter()                                                                                                 # Agent 실행·결과 조립 시간 측정 시작
            result = self.respond(search, TradeGraphSearchService(repository), client, question,                                      # 검색과 Graph 탐색 Service를 같은 요청 자원에 연결
                                  search_only, progress, choices)

            # 돌려주기 직전에 정책을 다시 읽는다. 읽지 못하면 예외로 끝나 결과를 내지 않는다.
            add_stage("respond", perf_counter() - respond_started)                                                                           # Agent 실행과 결과 조립 시간
            if repository.load_policy().signature != search.policy.signature:                                                                # 그래프와 Oracle 원문은 모두 시작 정책과 반환 시점의 정책이 일치할 때만 공개
                return policy_changed(result)                                                                                                # 정책 버전이 다르면 이전 근거·답변을 모두 비움
            return result                                                                                                                    # 실행 시점과 반환 시점의 정책이 같을 때만 결과 전달
        finally:
            logger.info("전체 실행: %.3fs", perf_counter() - started)                                                                            # 성공·실패와 관계없이 요청 전체 소요 시간 기록

    # ==============================================================
    # SQL·검색·그래프·답변 Service가 연결된 Workflow를 실행해 최종 State를 화면 반환값으로 변환
    # ==============================================================
    def respond(self, search: TradeSearchService, graph_search: TradeGraphSearchService, client: OpenAI,
                question: str, search_only: bool, progress: ProgressCallback,
                choices: ChoiceAnswers | None = None) -> TradeResult:
        workflow: TradeWorkflowService = TradeWorkflowService(TradePlannerService(client, search), search, graph_search,                     # Controller가 준비한 검색·그래프·답변 객체를 Workflow에 조립
                                        TradeAnswerService(client), progress)
        state: TradeState = workflow.run(question, search_only, choices)                                                                     # 질문과 검색 전용 플래그를 시작 State로 전달
        result: TradeResult = {key: state.get(key) or empty() for key, empty in RESULT_LISTS.items()}                                        # 키가 없거나 값이 비어 있으면 함수로 새 기본 목록이나 사전을 생성
        result |= {key: state.get(key) for key in ("analysis", "reference", "withheld_reason", "graph", "rule_path", "badge")}               # 옵션 상태 및 그래프 추적 정보를 결과에 병합
        result |= {"branch_points": state.get("branch_points") or [], "choices": state.get("choices") or {}}                                 # 갈림 지점과 이번 실행에 받은 사용자 답
        result["classification"] = state.get("classification")                                                              # 분류 단계 상태
        result["status"] = state["status"]                                                                                                   # 화면 분기에서 반드시 필요한 상태를 복사
        result |= screen_lookups(search.repository, search.policy, result, (state.get("code_lists") or {}).get("nationals"))                                                                   # 화면용 조회: 수입 요건·10자리 세번·호 아래 6자리

        if state["status"] != "SEARCH_ONLY":                                                                                                 # 검색만 실행한 결과는 answer 키를 만들지 않음
            result["answer"] = state["answer"]                                                                                               # 검색 전용 결과에는 답변 키를 만들지 않음

        if result["withheld_reason"]:                                                                                                        # 보류 상태의 원인이 있으면 코드만 로그에 남김
            logger.info("응답 보류 사유: %s", result["withheld_reason"])                                                                           # 사용자 응답과 별도로 원인 코드를 기록
        return result                                                                                                                        # Streamlit·CLI가 공통으로 소비할 결과 반환


# ==============================================================
# CLI와 Streamlit이 호출하는 요청 진입점에서 SQL·Cypher·추적 경로에 같은 요청 ID를 부여
# @logged_request가 요청 로그의 시작과 종료를 관리하며 with 블록은 기존 요청 정보를 읽는다.
# 검색 전용과 보류에는 인용 ID를 비우고 정상 답변에서는 정규식으로 추출한다.
# ==============================================================
# 의사결정 트리의 가지별 자유 질문: 모델 1번, 자료에 없는 번호는 보여 주지 않음. 분류 상태는 바꾸지 않음
BRANCH_FAILED = "지금은 답하지 못했어요. 잠시 뒤 다시 물어봐 주세요."
BRANCH_UNKNOWN_NUMBER = "자료에서 확인되지 않는 번호가 섞여 있어 답을 보여 드리지 않았어요. 사전심사나 전문가 확인을 권해요."


@trace_branch
def answer_tree_question(question: str, case: dict, picks: dict, key: str, asked: str = "", history: list[dict] | None = None) -> BranchReply:
    load_project_environment()
    started = perf_counter()

    with log_request(LOG_PROJECT, LOG_MODULE, "GraphRAG", question) as request:
        prepare_log_files(request)
        performance = start_performance(request.request_id)
        log_request_start(request.request_id, "GraphRAG", question)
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


@logged_request(LOG_PROJECT, LOG_MODULE, "GraphRAG")
@trace_request
def answer_trade_graph_question(question: str, *, search_only: bool = False, progress: ProgressCallback = ignore_progress,
                                choices: ChoiceAnswers | None = None) -> TradeResult:

    with log_request(LOG_PROJECT, LOG_MODULE, "GraphRAG") as request:                                                                        # 이미 시작한 요청 로그를 이어받아 요청 ID를 읽는다
        prepare_log_files(request)                                                                                                           # 날짜가 바뀌었으면 오늘 폴더의 로그 파일로 옮김
        performance = start_performance(request.request_id)                                                                                  # 이 요청의 SQL·Cypher·LLM 호출 시간을 모을 성능 기록 시작
        log_request_start(request.request_id, "GraphRAG", question)
        describe_request(request.request_id)
        result_status: str | None = None                                                                                                     # 성능 기록에 남길 응답 상태(실패 시 None)
        failure: BaseException | None = None                                                                                                 # 성능 기록에 남길 실패 예외(성공 시 None)

        try:
            result: TradeResult = TradeGraphController().run(question, search_only, progress, choices)                                       # 요청 전용 Controller 가 자원 확보부터 정책 재확인까지 수행
            performance.agents = [{"agent": entry["agent"], "seconds": entry["seconds"]} for entry in result.get("agent_log", [])]           # Agent별 실행 시간
            result_status = result["status"]                                                                                                 # 성능 기록에 남길 응답 상태
            performance.verification = result.get("verification_history", [])                                                                # 터미널 요약에 쓸 검증 이력
            performance.recovery = result.get("recovery")                                                                                    # 터미널 요약에 쓸 복구 방식
            performance.trace_id, trace_url = request_trace()
            result |= {"request_id": request.request_id, "trace_id": performance.trace_id, "trace_url": trace_url}
            note_result(result, answer_llm.get())
            result["request_id"] = request.request_id                                                                                        # SQL·Cypher 로그 및 추적 기록과 연결할 요청 ID
            answer = result.get("answer") or ""                                                                                              # 보류·검색 전용 결과에는 답변이 없을 수 있다
            result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(answer))) if result["status"] == "ANSWERED" else [])                  # 정상 답변의 CASE·RULE 인용 ID를 첫 등장 순서대로 추출
            write_trace(request.request_id, question.strip(), result)                                                                        # 정책 재확인이 끝난 최종 결과를 추적 파일에 기록
        except Exception as error:
            failure = error                                                                                                                  # 성능 기록에 남길 실패 예외
            raise
        finally:
            finish_performance(performance, result_status, failure)                                                                          # 성공·실패와 관계없이 요청 성능 한 줄 기록
    return result
