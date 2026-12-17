"""Controller: 질문 한 건의 실행 순서와 자원을 관리합니다.

    answer_trade_question()          화면·CLI 가 부르는 진입점
      └ TradeGraphController.run     공유 자원 → 워크플로(Supervisor 와 Agent) → 정책 재확인 → 추적 기록

추적: REQUEST_ID 하나로 logs/trade_compliance_assistant/simple_graph/ 의 sql.log, cypher.log, trace.jsonl 을 잇습니다.
"""

import json                                                                                                                                  # Graph Agent 추적 결과를 JSON 한 줄로 기록
import logging                                                                                                                               # 자원 준비 오류와 요청 경과 시간 기록
import threading                                                                                                                             # 초기화 중복 방지용 잠금과 백그라운드 준비 스레드
from functools import lru_cache                                                                                                              # 프로세스의 Oracle·OpenAI 자원 생성과 사전 준비를 호출 단위로 캐시
from time import perf_counter                                                                                                                # 요청 단위 전체 경과 시간의 단조 시계

from openai import OpenAI                                                                                                                    # 질문 분석·임베딩·답변에 사용할 모델 접속 객체

from common.query_log_config import load_project_environment, log_request, logged_request                                                    # 파일 쿼리 로그의 요청 구분

from ..config import CYPHER_LOG_PATH, LOG_DIR, LOG_MODULE, LOG_PROJECT, SQL_LOG_PATH                                                         # SQL·Cypher·JSONL 파일 위치와 요청 로그 분류
from ..service.trade_answer_service import CITATION, POLICY_CHANGED_ANSWER, TradeAnswerService                                               # 인용 추출 규칙·정책 변경 안내와 답변 생성 Service
from ..repository.trade_graph_repository import TradeGraphRepository                                                                         # 요청 단위 Neo4j Driver와 Cypher Mapper 관리
from ..service.trade_graph_search_service import TradeGraphSearchService                                                                     # 허용 그래프 경로를 Oracle 근거로 연결하는 Service
from ..service.trade_planner_service import TradePlannerService                                                                              # 질문 분석과 검색·관계 탐색 계획 수립
from ..repository.trade_repository import TradeRepository                                                                                    # 공유 Oracle 세션과 키별 원문 조회
from ..service.trade_search_service import TradeSearchService                                                                                # 정책을 적용한 Oracle 검색·정형 조회
from ..service.trade_workflow_service import TradeWorkflowService, ignore_progress                                                           # Agent 노드와 Supervisor 분기를 실행
from ..model.agent_state_model import ProgressCallback, TradeState                                                                           # Workflow 최종 State 와 진행 콜백 자료형
from ..model.trade_result_model import TradeResult                                                                                           # 화면·CLI 에 돌려주는 결과 자료형

logger = logging.getLogger(__name__)                                                                                                         # 요청 단계와 실패 사유를 기록하는 모듈 Logger


RESOURCE_LOCK = threading.Lock()                                                                                                             # 첫 초기화와 백그라운드 준비를 직렬화
RESULT_LISTS = {"documents": list, "chunk_hits": list, "hs_candidates": list, "code_names": dict, "gaps": list,                              # State에 없거나 빈 결과를 키마다 list·dict 새 기본값으로 구성하는 함수 목록
                "restrictions": list, "graph_documents": list, "usage_notices": list, "notices": list, "problems": list, "agent_log": list}


# ==============================================================
# 프로세스에서 재사용할 Oracle Repository와 OpenAI Client를 생성
# @lru_cache는 같은 인자의 결과를 보관한다. 이 함수는 인자가 없어 초기화 결과 하나를 재사용한다.
# ==============================================================
@lru_cache(maxsize=1)                                                                                                                        # 1)=호출 결과를 프로세스에서 재사용하므로 다음 실행에 같은 객체가 전달됨
def create_resources() -> tuple[TradeRepository, OpenAI]:
    """프로세스에서 한 번 만들어 모든 요청이 함께 쓰는 Oracle 세션(커넥션 풀)과 OpenAI client."""
    load_project_environment()                                                                                                               # Oracle과 OpenAI 접속 객체를 만들기 전에 프로젝트 환경을 준비
    return TradeRepository(), OpenAI(max_retries=0, timeout=60.0)                                                                            # DB 연결은 Repository 첫 조회 때 열고 API 재시도는 끔


# ==============================================================
# 공유 Oracle 기준 정보와 정책별 BM25 색인을 준비하고 접속 자원을 반환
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

        try:                                                                                                                                 # 백그라운드 준비 실패를 사용자 질문 실행 실패로 전파하지 않음
            shared_resources()                                                                                                               # 동일한 초기화 경로로 자원·검색 색인을 준비
        except Exception as error:                                                                                                           # 시작 시 미리 준비에 실패해도 다음 요청에서 다시 접근 가능
            logger.warning("미리 준비 실패: %s", type(error).__name__)                                                                             # 자격 증명 등 민감한 예외 메시지는 남기지 않음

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
               "restrictions": [], "graph_documents": [], "graph": None, "usage_notices": [], "notices": [], "problems": []}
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
    LOG_DIR.mkdir(parents=True, exist_ok=True)                                                                                               # 로그 디렉터리가 없을 때 만들고 이미 있으면 유지

    with open(LOG_DIR / "trace.jsonl", "a", encoding="utf-8") as file:                                                                       # 한 줄 추가 모드로 열고 정상·예외 종료 때 파일을 닫음
        file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")                                                               # 한글을 이스케이프하지 않은 JSON 한 줄을 추가 기록


# ==============================================================
# 질문 단위 GraphRAG 자원과 검색·답변 Workflow를 조립
# ==============================================================
class TradeGraphController:

    # ==============================================================
    # 공용 Oracle 자원을 쓰고 Neo4j Repository는 요청에 한해 관리
    # 반환은 검색·그래프 자료, 상태, 안내와 보류 사유를 담은 dict다.
    # 실행 완료 뒤 최신 데이터 사용 정책을 읽어 시작 때의 서명과 비교한다.
    # 조회 실패는 예외로 처리하며 정책이 다르면 기존 결과를 비운다.
    # region 공용 Oracle 자원을 쓰고 Neo4j Repository는 요청에 한해 관리
    # finally에서 Neo4j Driver를 닫고 요청 시간을 기록한다. 그래프 미사용 요청은 닫을 Driver가 없다.
    # 보류 사유는 정책 변경·제한, 범위 밖, 근거 부족, 모델 보류, 검사 실패로 구분한다.
    # endregion
    # ==============================================================
    def run(self, question: str, search_only: bool = False, progress: ProgressCallback = ignore_progress) -> TradeResult:
        question = question.strip()                                                                                                          # 앞뒤 공백을 제거한 값으로 입력을 확인하고 검색

        if not question:                                                                                                                     # 공백 제거 뒤에도 질문 내용이 남았는지 확인
            raise ValueError("질문을 입력하세요.")                                                                                                   # 빈 질문은 DB·API를 호출하기 전에 거부
        started = perf_counter()                                                                                                             # finally 에서 성공·실패 모두의 실행 시간을 계산
        repository, client = shared_resources()                                                                                              # 프로세스 공유 Oracle Repository와 OpenAI Client
        graph: TradeGraphRepository = TradeGraphRepository()                                                                                 # 처음 탐색할 때만 Neo4j 에 접속한다

        try:                                                                                                                                 # 검색·답변 중 예외가 나도 요청 시간 로깅은 finally에서 수행
            search: TradeSearchService = TradeSearchService(client, repository)                                                              # 요청 정책과 검색 문서 색인을 가진 검색 Service
            result = self.respond(search, TradeGraphSearchService(repository, graph), client, question,                                      # Oracle 검색과 Graph 탐색 Service를 같은 요청 자원에 연결
                                  search_only, progress)

            # 돌려주기 직전에 정책을 다시 읽는다. 읽지 못하면 예외로 끝나 결과를 내지 않는다.
            if repository.load_policy().signature != search.policy.signature:                                                                # 그래프와 Oracle 원문은 모두 시작 정책과 반환 시점의 정책이 일치할 때만 공개
                return policy_changed(result)                                                                                                # 정책 버전이 다르면 이전 근거·답변을 모두 비움
            return result                                                                                                                    # 실행 시점과 반환 시점의 정책이 같을 때만 결과 전달
        finally:
            graph.close()                                                                                                                    # 정상 반환·보류·예외 모두에서 요청이 소유한 Neo4j 자원을 해제
            logger.info("전체 실행: %.3fs", perf_counter() - started)                                                                            # 성공·실패와 관계없이 요청 전체 소요 시간 기록

    # ==============================================================
    # SQL·검색·그래프·답변 Service가 연결된 Workflow를 실행해 최종 State를 화면 반환값으로 변환
    # ==============================================================
    def respond(self, search: TradeSearchService, graph_search: TradeGraphSearchService, client: OpenAI,
                question: str, search_only: bool, progress: ProgressCallback) -> TradeResult:
        workflow: TradeWorkflowService = TradeWorkflowService(TradePlannerService(client, search), search, graph_search,                     # Controller가 준비한 검색·그래프·답변 객체를 Workflow에 조립
                                        TradeAnswerService(client), progress)
        state: TradeState = workflow.run(question, search_only)                                                                              # 질문과 검색 전용 플래그를 시작 State로 전달
        result: TradeResult = {key: state.get(key) or empty() for key, empty in RESULT_LISTS.items()}                                        # 키가 없거나 값이 비어 있으면 함수로 새 기본 목록이나 사전을 생성
        result |= {key: state.get(key) for key in ("analysis", "reference", "withheld_reason", "graph")}                                     # 옵션 상태 및 그래프 추적 정보를 결과에 병합
        result["status"] = state["status"]                                                                                                   # 화면 분기에서 반드시 필요한 상태를 복사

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
@logged_request(LOG_PROJECT, LOG_MODULE, "GraphRAG", sql_file=SQL_LOG_PATH, cypher_file=CYPHER_LOG_PATH)
def answer_trade_graph_question(question: str, *, search_only: bool = False, progress: ProgressCallback = ignore_progress) -> TradeResult:

    with log_request(LOG_PROJECT, LOG_MODULE, "GraphRAG") as request:                                                                        # 이미 시작한 요청의 REQUEST_ID 를 읽는다
        result: TradeResult = TradeGraphController().run(question, search_only, progress)                                                    # 요청 전용 Controller에서 그래프 검색 포함 전체 실행
        result["request_id"] = request.request_id                                                                                            # SQL·Cypher 로그 및 그래프 경로 추적을 같은 요청으로 찾는 키
        answer = result.get("answer") or ""                                                                                                  # 보류·검색 전용처럼 답변이 없을 때 정규식 입력을 빈 문자열로 준비
        result["cited_ids"] = (list(dict.fromkeys(CITATION.findall(answer))) if result["status"] == "ANSWERED" else [])                      # 정상 답변의 CASE·RULE ID만 중복 없이 추출하고 나머지는 빈 목록
        write_trace(request.request_id, question.strip(), result)                                                                            # 정책 재확인이 끝난 최종 응답 상태로 JSONL 기록 작성
    return result                                                                                                                            # 요청 ID·인용 ID·기록이 반영된 응답 반환
