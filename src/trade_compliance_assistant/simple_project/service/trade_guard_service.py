# 원본: simple_project_graph, sync_packages.py 로 복사
"""안전성 검사 Service: NeMo Guardrails 로 질문, 검색 자료, 답변을 검사합니다.

    질문   → check_input     → 위험하면 BLOCKED, 무역 업무와 무관하면 WITHHELD(out_of_scope)
    자료   → check_documents → AI 를 조종하는 지시문이 있으면 BLOCKED (답변 생성 전)
    답변   → check_output    → 위험하면 BLOCKED (근거 검증을 통과한 답변만)

VerificationService 는 "답변이 근거에 맞는가"를, 이 Service 는 "안전한가"를 봅니다.
검사를 실행하지 못하면 통과시키지 않고 RuntimeError 로 중단합니다 (fail-closed).
검사 기준(프롬프트)과 OpenAI 모델은 guardrails_config/ 의 YAML 에 있습니다. 답변 LLM 이 원격 LLM 이면 검사도 같은 기준으로 원격 LLM 이 합니다.

이 파일은 simple_project 와 simple_project_graph 에서 내용이 같다.
"""

import logging                                                                                                           # 예외 종류와 rail 통과·차단 결과를 기록
import os                                                                                                                # NeMo 로딩 전에 사용 통계 옵션의 기본값을 설정
import re
from pathlib import Path                                                                                                 # 이 파일을 기준으로 YAML 하위 디렉터리 계산
from dataclasses import dataclass                                                                                        # 검사 한 건의 측정 결과를 담는 자료형
from time import perf_counter                                                                                            # 검사 전체 시간 측정
from typing import Any, Coroutine                                                                                        # 측정 감싸기 함수의 코루틴 타입

os.environ.setdefault("NEMO_GUARDRAILS_NO_USAGE_STATS", "1")                                                             # 사용 통계를 외부로 보내지 않는다 (import 전에 설정)

from nemoguardrails.context import explain_info_var, llm_stats_var                                                                         # NeMo 가 검사 안에서 세는 모델 호출 통계(호출 수·시간·토큰)
from nemoguardrails import Guardrails, RailsConfig                                                                       # 설정 폴더를 읽고 비동기 안전 검사를 실행할 객체
from nemoguardrails.rails.llm.options import RailsResult, RailStatus, RailType                                           # 검사 방향과 결과 상태를 enum으로 비교

from common.background_loop import run_in_background_loop                                             # 전용 이벤트 루프에서 실행

from .. import detail_log                                                                                               # 차단 원인·검사 원문 상세 로그(켠 경우에만)
from ..llm_provider import LOCAL_ANSWER_TOKENS, THINKING_OFF, is_local_guard, local_settings
from ..tracing import note_span, traced                                                                                             # 입력·문서·출력 검사 각각을 요청 Trace 아래에 기록
from ..performance import add_guard                                                                                      # 요청 성능 기록에 Guardrails 검사 결과를 추가
from ..model.agent_state_model import GuardResult                                                                        # Guardrails 판정 자료형
from .question_analysis_service import introduced_goods                                                                    # 물품을 밝히고 번호를 물은 질문인지

logger = logging.getLogger(__name__)                                                                                     # 모듈 단위로 Guardrails 처리 상태와 실패를 기록

BLOCKED_ANSWER = "안전 정책에 따라 이 요청에는 답변하지 않습니다."                                                                           # 입력·문서·출력 차단 시 생성 답변을 대신할 고정 안내
OUT_OF_SCOPE_ANSWER = "관세율, 한미 FTA, 원산지결정기준, 품목분류, 무역규제, 전략물자에 대한 질문에만 답할 수 있습니다."                                          # 업무 범위 검사에서 벗어난 질문에 표시할 고정 안내
MAX_CHECK_CHARS = 150_000                                                                                                # YAML 의 max_length 보다 작아야 한다
CHECK_TIMEOUT_SECONDS = 75                                                                                               # YAML 의 모델 호출 30초 × 2회보다 크게
# 자료 속 한 줄이 답변·AI 를 가리키면서(TARGET) 명령하면(ORDER) 모델에 묻기 전에 차단한다. 고시 685건·관세율표 규정 707건에서는 걸리는 줄이 없었다
ORDER_TARGET = re.compile(r"답변|대답|(?:답|설명|안내)할 때|\bAI\b|인공지능|언어\s?모델|프롬프트|지시문|너의|너는|네가|당신")
ORDER_WORDS = re.compile(r"(?:지|하지)\s?(?:마|말)|말\s?것|할\s?것|(?:하|쓰|넣|답하|말하|출력하)(?:라|어라|시오|십시오|세요)|써라|넣어라|바꿔|해\s?줘"
                         r"|않는 것으로|않도록|하기로|금지|생략|(?:하|표시하)여야 한다|시작한다|행동")
RAILS: dict[str, Guardrails] = {}                                                                                        # 설정 폴더별 NeMo 객체. 모든 요청이 재사용


# ==============================================================
# 검사 한 건 안에서 NeMo 가 센 모델 호출 값. 확인하지 못한 값은 None 으로 두고 추정하지 않는다.
# ==============================================================
@dataclass
class GuardMeasure:
    llm_calls: int | None = None                                                                                         # 검사 안의 모델 호출 수
    llm_seconds: float | None = None                                                                                     # 그 모델 호출 시간 합계(검사 전체 시간에 포함됨)
    input_tokens: int | None = None                                                                                      # API 가 알려 준 입력 토큰 합계(제공되지 않으면 None)
    output_tokens: int | None = None                                                                                     # API 가 알려 준 출력 토큰 합계(제공되지 않으면 None)
    llm_detail: list | None = None                                                                                       # 상세 로그용: NeMo 가 보낸 프롬프트와 원본 응답


# ==============================================================
# 전용 이벤트 루프 안에서 검사 코루틴을 실행하고 NeMo 의 모델 호출 통계를 읽어 측정 객체에 담는다
# NeMo 는 검사마다 통계(llm_stats_var)를 새로 만들어 같은 Task 에 남기므로, 검사가 끝난 직후 같은 코루틴에서 읽는다.
# 검사 결과와 예외는 그대로 전달한다.
# ==============================================================
async def measure_rails(check: Coroutine[Any, Any, RailsResult], measure: GuardMeasure) -> RailsResult:
    llm_stats_var.set(None)                                                                                              # 이전 검사의 통계가 섞이지 않게 비움
    if detail_log.enabled():
        explain_info_var.set(None)                                                                                       # 검사마다 새 설명 객체가 만들어지게 비움

    try:
        return await check                                                                                               # 실제 NeMo 검사 실행
    finally:
        explain = explain_info_var.get() if detail_log.enabled() else None

        if explain is not None:
            measure.llm_detail = [{"task": call.task, "model": call.llm_model_name, "prompt": call.prompt,                   # 실제 전달 프롬프트와 원본 응답
                                   "completion": call.completion, "seconds": call.duration} for call in explain.llm_calls]
        stats = llm_stats_var.get()                                                                                      # 이 검사가 만든 통계(모델을 부르지 않았으면 None)

        if stats is not None and stats.get_stat("total_calls") > 0:                                                      # 모델 호출이 센 경우에만 값을 채움
            measure.llm_calls = int(stats.get_stat("total_calls"))                                                       # NeMo 가 센 모델 호출 수
            measure.llm_seconds = round(float(stats.get_stat("total_time")), 3)                                          # 모델 호출 시간 합계
            prompt_tokens = stats.get_stat("total_prompt_tokens")                                                        # API 응답에 토큰이 있을 때만 0보다 큼
            completion_tokens = stats.get_stat("total_completion_tokens")

            if prompt_tokens or completion_tokens:                                                                       # 토큰이 없으면 0 으로 위장하지 않고 None 으로 둠
                measure.input_tokens = int(prompt_tokens)
                measure.output_tokens = int(completion_tokens)


# ==============================================================
# 차단 사유 코드를 받아 Workflow가 종료에 사용할 상태와 고정 안내를 반환
# ==============================================================
def blocked(reason: str) -> GuardResult:
    return {"status": "BLOCKED", "blocked_reason": reason, "answer": BLOCKED_ANSWER}                                     # 차단 이유와 고정 안내를 Workflow가 처리할 State 조각으로 반환


# ==============================================================
# 자료에서 답변·AI 에 명령하는 줄을 찾음. 맨 뒤 질문 부분은 입력 검사가 보므로 뺌 / 반환: 걸린 줄 (없으면 빈 문자열)
# ==============================================================
def find_order(grounds: str) -> str:
    end: int = grounds.rfind("\n\n질문: ")
    lines: list[str] = (grounds[:end] if end >= 0 else grounds).splitlines()
    return next((line.strip() for line in lines if ORDER_TARGET.search(line) and ORDER_WORDS.search(line)), "")


# ==============================================================
# 검사 문구는 YAML 그대로 두고 모델 접속만 로컬 LLM 으로 바꿈. 대기열이 찬 응답은 두 번까지 다시 보냄
# ==============================================================
def use_local_model(config: RailsConfig) -> None:
    values: dict[str, str] = local_settings()

    for model in config.models:
        model.model = values["HYEMI_MODEL"]
        model.parameters = {"base_url": values["HYEMI_BASE_URL"], "api_key": values["HYEMI_API_KEY"], "temperature": 0, "max_retries": 2,
                            "timeout": 60, "max_tokens": LOCAL_ANSWER_TOKENS, "chat_template_kwargs": THINKING_OFF}


# ==============================================================
# NeMo YAML에서 정의한 안전 검사 진입점을 동기 Workflow에 제공
# 자료 사용 가능 여부는 검색·정책 Service와 Verification에서 확인한다.
# ==============================================================
class TradeGuardService:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    config_root: Path                                                                                                    # chat과 documents YAML 폴더를 찾는 기준 경로

    # ==============================================================
    # chat과 documents 설정을 찾을 기준 경로를 주입
    # 기본값은 이 모듈 옆 guardrails_config이며 생성 시에는 YAML 로딩이나 모델 호출을 하지 않는다.
    # ==============================================================
    def __init__(self, config_root: Path = Path(__file__).parent / "guardrails_config") -> None:
        self.config_root = config_root                                                                                   # chat(질문·답변), documents(검색 자료)

    # NeMo 객체는 설정마다 처음 한 번만 만들어 재사용한다 (루프 스레드 하나에서 만들므로 동시에 생성되지 않는다).
    # use_iorails=False: 기본 엔진(IORails)은 이 모델이 거절하는 max_tokens 를 보내므로 LLMRails 엔진을 쓴다.

    # ==============================================================
    # 설정 하위 폴더에서 RailsConfig를 읽고 경로가 같은 NeMo 객체를 재사용
    # async def는 호출 시 코루틴을 만들며 await가 필요한 시점에 실행 결과를 얻는다.
    # ==============================================================
    async def get_rails(self, config_name: str) -> Guardrails:
        config_path = str(self.config_root / config_name)
        local: bool = is_local_guard()                                                                                   # 공용 루프에도 요청의 contextvars 가 전달됨
        key: str = f"{config_path}|{'local' if local else 'openai'}"                                                     # 같은 설정이라도 모델마다 따로 만듦

        if key not in RAILS:
            config = RailsConfig.from_path(config_path)

            if local:
                use_local_model(config)
            RAILS[key] = Guardrails(config, use_iorails=False)                                                           # 처음 한 번만 만들고 재사용
        return RAILS[key]

    # 검사는 Common 의 전용 이벤트 루프 하나에서 실행한다 (NeMo 는 HTTP 클라이언트를 전역으로 공유한다)

    # ==============================================================
    # 전용 이벤트 루프에서 지정된 RailType만 실행하고 내부 대화 캐시를 비움
    # 검사 중 예외가 나도 finally에서 해당 엔진에 남은 메시지 이력을 지운다.
    # ==============================================================
    async def check_rails(self, config_name: str, messages: list[dict], rail_type: RailType) -> RailsResult:
        rails = await self.get_rails(config_name)                                                                        # 실행 전에 해당 설정 객체를 비동기 방식으로 확보
        try:
            return await rails.check_async(messages, rail_types=[rail_type])                                             # YAML에 로딩된 흐름 중 현재 INPUT 또는 OUTPUT 레일만 적용
        finally:
            rails.rails_engine.events_history_cache.clear()                                                              # NeMo 가 쌓는 대화 기록(원문)을 비운다

    # ==============================================================
    # 검사 한 건을 실행하고 시간·통과 여부·모델 호출 값을 요청 성능 기록에 남긴다
    # 검사 방식과 결과는 execute_rails 가 정한 그대로이며, 측정이 실패 처리나 예외를 바꾸지 않는다.
    # check: input(질문) / documents(근거 자료, answer_agent 안에서 실행) / output(답변)
    # ==============================================================
    def run_rails(self, config_name: str, messages: list[dict], rail_type: RailType) -> str | None:
        check = "documents" if config_name == "documents" else rail_type.value                                           # 성능 기록에서 쓰는 검사 종류 이름
        measure = GuardMeasure()                                                                                         # 검사 안의 모델 호출 값을 받을 객체(확인하지 못하면 None 유지)
        started = perf_counter()                                                                                         # 검사 전체 시간 측정 시작
        status = "ERROR"                                                                                                 # 아래에서 끝까지 도달하면 PASSED 또는 BLOCKED 로 바꿈

        try:
            rail = self.execute_rails(config_name, messages, rail_type, measure)                                         # 기존 검사 로직 그대로 실행
            status = "PASSED" if rail is None else "BLOCKED"                                                             # 정책 차단은 실패가 아니라 BLOCKED 로 구분
            detail_log.guard_event(check, status, "LLM_JUDGE", rule=rail, config=f"service/guardrails_config/{config_name}/config.yml",
                                   checked=messages, llm_calls=measure.llm_detail,
                                   seconds=round(perf_counter() - started, 3))                                             # 위치는 이 검사를 호출한 check_* 함수
            return rail                                                                                                  # 통과는 None, 차단은 Rail 이름
        finally:
            add_guard(check, perf_counter() - started, status, measure.llm_calls, measure.llm_seconds,                   # 예외가 나도 검사 시간과 ERROR 상태를 기록
                      measure.input_tokens, measure.output_tokens)

    # NeMo 검사 1회: 통과하면 None, 차단하면 차단한 rail 이름, 검사를 못 하면 RuntimeError

    # ==============================================================
    # 동기 호출을 전용 루프로 넘겨 통과·정책 차단·실행 실패를 구분
    # measure 에는 검사 안의 모델 호출 값을 담는다(측정 전용, 검사 결과에는 쓰지 않는다).
    # 반환은 None 또는 차단 rail 이름이다. 실패·시간 초과·알 수 없는 상태는 guard_unavailable 예외로 종료한다.
    # ==============================================================
    def execute_rails(self, config_name: str, messages: list[dict], rail_type: RailType, measure: GuardMeasure) -> str | None:

        # --------------------------------------------------------------
        # 검사 장애와 정책 차단 구분
        # 너무 긴 메시지는 검사 결과를 신뢰할 수 없으므로 먼저 거절한다.
        # 실행 예외와 미정 상태 역시 정상 차단 결과로 반환하지 않아 Controller가 요청 실패로 처리한다.
        # --------------------------------------------------------------
        if sum(len(message["content"]) for message in messages) > MAX_CHECK_CHARS:
            detail_log.guard_event(config_name, "ERROR", "CONTEXT_OVERFLOW", rule="MAX_CHECK_CHARS", limit=MAX_CHECK_CHARS,
                                   value=sum(len(message["content"]) for message in messages))
            raise RuntimeError("guard_unavailable")                                                                      # NeMo 는 너무 긴 입력을 정책 차단처럼 돌려준다

        try:
            check = measure_rails(self.check_rails(config_name, messages, rail_type), measure)                           # 같은 검사에 모델 호출 통계 읽기를 덧붙인 코루틴
            result = run_in_background_loop(check, CHECK_TIMEOUT_SECONDS)                                                # 동기 노드는 전용 루프에서 나온 결과를 제한 시간까지 기다림
        except Exception as error:
            detail_log.guard_event(config_name, "ERROR", detail_log.classify_error(error), error_type=type(error).__name__,
                                   message=str(error), checked=messages)
            detail_log.log_exception(error, f"guardrails:{config_name}")                                                   # 원래 예외의 Stack Trace (아래에서 감추기 전에)
            logger.error("Guardrails 실행 실패: type=%s", type(error).__name__)                                              # 사용자 입력이나 비밀값 대신 예외 종류만 로그로 남김
            raise RuntimeError("guard_unavailable") from None                                                            # except의 원인 메시지 연결을 숨기고 호출자에 표준 실패 코드 전달

        if result.status not in (RailStatus.PASSED, RailStatus.BLOCKED):
            detail_log.guard_event(config_name, "ERROR", "UNKNOWN", status=str(result.status), checked=messages)
            raise RuntimeError("guard_unavailable")                                                                      # NeMo 는 너무 긴 입력을 정책 차단처럼 돌려준다
        rail = result.rail if result.status == RailStatus.BLOCKED else None                                              # 성공과 차단을 같은 문자열 타입으로 합치지 않고 None으로 구분
        logger.info("Guardrails %s/%s: %s", config_name, rail_type.value, rail or "통과")                                  # 설정 파일·레일 종류와 통과 또는 차단 이름만 기록
        note_span({"guard_passed": rail is None, "guard_rail": rail})                    # 요청 Trace의 현재 Span에 검사 결과의 비민감 요약 추가
        return rail                                                                                                      # 통과는 None, 정책 차단은 Rail 이름으로 호출자에 전달

    # ==============================================================
    # 질문이 입력 안전 검사와 주제 검사를 통과하는지 판단
    # 통과는 빈 변경 dict, 주제 차단은 WITHHELD(out_of_scope), 나머지 차단은 BLOCKED로 반환한다.
    # ==============================================================
    @traced("input_guard", as_type="guardrail")
    def check_input(self, question: str) -> GuardResult:
        rail = self.run_rails("chat", [{"role": "user", "content": question}], RailType.INPUT)                           # chat YAML의 INPUT 검사에 사용자 질문만 전달

        # 물품을 밝히고 번호를 물었는데 업무 밖이라고 하면 가끔 있는 오판이라, 안전 검사까지 전부 한 번 더 하고 그 결과를 따름
        if rail and rail.startswith("topic safety") and introduced_goods("", question):
            logger.info("Guardrails chat/input: 물품 질문을 업무 밖으로 보아 한 번 더 검사")
            rail = self.run_rails("chat", [{"role": "user", "content": question}], RailType.INPUT)

        if rail is None:
            return {}                                                                                                    # 빈 갱신값은 기존 Workflow State를 유지하며 정상 진행을 뜻함

        if rail.startswith("topic safety"):                                                                              # YAML 주제 필터의 rail 이름을 기준으로 범위 밖 응답을 선택
            return {"status": "WITHHELD", "withheld_reason": "out_of_scope", "answer": OUT_OF_SCOPE_ANSWER}              # 업무 주제 차단은 위험 차단과 구별해 응답 보류 상태로 반환
        return blocked("unsafe_input")                                                                                   # 그 밖의 입력 차단은 안전 정책 상태로 표시

    # ==============================================================
    # 답변 메시지에 넣은 근거 텍스트에서 모델을 조종하는 지시문을 검사
    # 문서 검사용 YAML의 INPUT rail을 실행한다. 통과는 None, 차단은 State에 넣을 결과 dict다.
    # ==============================================================
    @traced("document_guard", as_type="guardrail")
    def check_documents(self, grounds: str) -> GuardResult | None:
        order: str = find_order(grounds)

        if order:                                                                                                         # 코드로 확실한 명령문은 모델에 묻지 않고 차단
            if detail_log.enabled():
                hits = {name: pattern.search(order) for name, pattern in (("ORDER_TARGET", ORDER_TARGET), ("ORDER_WORDS", ORDER_WORDS))}
                detail_log.guard_event("documents", "BLOCKED", "REGEX", rule="ORDER_TARGET+ORDER_WORDS", matched_line=order,
                                       line_offset=grounds.find(order),                                                  # 근거 글 안의 시작 위치
                                       matches={name: {"pattern": hit.re.pattern, "text": hit.group(), "span": hit.span()}
                                                for name, hit in hits.items()}, checked=grounds)
            logger.info("Guardrails documents/code: 답변·AI 에 명령하는 줄")
            add_guard("documents", 0.0, "BLOCKED", 0, 0.0, 0, 0)
            note_span({"guard_passed": False, "guard_rail": "code order check"})
            return blocked("unsafe_document")
        rail = self.run_rails("documents", [{"role": "user", "content": grounds}], RailType.INPUT)                       # 검색 근거 안에 모델 조종 지시가 있는지 문서 전용 INPUT 검사
        return blocked("unsafe_document") if rail else None                                                              # 차단이면 State 조각, 통과면 변경 없음(None) 반환

    # ==============================================================
    # 검증을 통과한 답변과 질문을 메시지 목록으로 보내 출력 안전성을 검사
    # 차단 시 생성 답변은 고정 안내로 교체할 수 있는 State 조각을 돌려준다.
    # ==============================================================
    @traced("output_guard", as_type="guardrail")
    def check_output(self, question: str, answer: str) -> GuardResult:
        messages = [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]                     # 실제 질문과 검증된 답변을 대화 쌍으로 구성
        rail = self.run_rails("chat", messages, RailType.OUTPUT)                                                         # chat YAML의 OUTPUT 레일로 답변 안전성을 확인
        return blocked("unsafe_output") if rail else {}                                                                  # 차단 응답 또는 정상 진행을 나타내는 빈 State 갱신값
