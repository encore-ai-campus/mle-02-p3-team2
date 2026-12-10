"""안전성 검사 Service: NeMo Guardrails 로 질문, 검색 자료, 답변을 검사합니다.

    질문   → check_input     → 위험하면 BLOCKED, 게임과 무관하면 WITHHELD(out_of_scope)
    자료   → check_documents → AI 를 조종하는 지시문이 있으면 BLOCKED (답변 생성 전)
    답변   → check_output    → 위험하면 BLOCKED (근거 검증을 통과한 답변만)

VerificationService 는 "답변이 근거에 맞는가"를, 이 Service 는 "안전한가"를 봅니다.
검사를 실행하지 못하면 통과시키지 않고 RuntimeError 로 중단합니다 (fail-closed).
검사 기준(프롬프트)과 모델은 guardrails_config/ 의 YAML 에 있습니다.
"""

import logging                                                                     # 검사 결과 기록
import os                                                                          # NeMo 사용 통계 전송 끄기
from pathlib import Path                                                           # 설정 폴더 경로

os.environ.setdefault("NEMO_GUARDRAILS_NO_USAGE_STATS", "1")                       # 사용 통계를 외부로 보내지 않는다 (import 전에 설정)

from langfuse import get_client                                                    # 검사 결과를 Trace 에 기록
from nemoguardrails import Guardrails, RailsConfig                                 # NeMo Guardrails 공식 API
from nemoguardrails.rails.llm.options import RailsResult, RailStatus, RailType     # 검사 결과와 검사 종류

from common.background_loop import run_in_background_loop       # 전용 이벤트 루프에서 실행

from .tracing import traced                                                        # 검사를 Observation 으로 기록

logger = logging.getLogger(__name__)                                               # 검사 결과 로그

BLOCKED_ANSWER = "안전 정책에 따라 이 요청에는 답변하지 않습니다."
OUT_OF_SCOPE_ANSWER = "Steam 게임 추천과 게임 정보에 대한 질문에만 답할 수 있습니다."
MAX_CHECK_CHARS = 150_000                                                          # 검사할 글자 수 상한 (YAML 의 max_length 보다 작아야 한다)
CHECK_TIMEOUT_SECONDS = 75                                                         # 검사 1회의 상한 (YAML 의 모델 호출 30초 × 2회보다 크게)
RAILS: dict[str, Guardrails] = {}                                                  # 설정 폴더별 NeMo 객체. 모든 요청이 재사용


def blocked(reason: str) -> dict:
    return {"status": "BLOCKED", "blocked_reason": reason, "answer": BLOCKED_ANSWER}


class GameGuardService:

    def __init__(self, config_root: Path = Path(__file__).parent / "guardrails_config") -> None:
        self.config_root = config_root                                             # chat(질문·답변), documents(검색 자료)

    # NeMo 객체는 설정마다 처음 한 번만 만들어 재사용한다 (루프 스레드 하나에서 만들므로 동시에 생성되지 않는다).
    # use_iorails=False: 기본 엔진(IORails)은 이 모델이 거절하는 max_tokens 를 보내므로 LLMRails 엔진을 쓴다.
    async def get_rails(self, config_name: str) -> Guardrails:
        config_path = str(self.config_root / config_name)

        if config_path not in RAILS:
            RAILS[config_path] = Guardrails(RailsConfig.from_path(config_path), use_iorails=False)
        return RAILS[config_path]

    # 검사는 Common 의 전용 이벤트 루프 하나에서 실행한다. NeMo 는 HTTP 클라이언트를 전역으로 공유해서,
    # 요청 스레드마다 다른 루프를 쓰는 동기 check() 는 동시 요청에서 전송 타임아웃이 났다. 검사끼리는 동시에 진행된다.
    async def check_rails(self, config_name: str, messages: list[dict], rail_type: RailType) -> RailsResult:
        rails = await self.get_rails(config_name)
        try:
            return await rails.check_async(messages, rail_types=[rail_type])
        finally:
            rails.rails_engine.events_history_cache.clear()                        # 객체를 재사용하므로 NeMo 가 쌓는 대화 기록(원문)을 비운다

    # ==============================================================
    # NeMo 검사 1회: 통과하면 None, 차단하면 차단한 rail 이름, 검사를 못 하면 RuntimeError
    # ==============================================================
    def run_rails(self, config_name: str, messages: list[dict], rail_type: RailType) -> str | None:

        if sum(len(message["content"]) for message in messages) > MAX_CHECK_CHARS:
            raise RuntimeError("guard_unavailable")                                # NeMo 는 너무 긴 입력을 정책 차단처럼 돌려주므로 먼저 오류로 처리

        try:
            result = run_in_background_loop(self.check_rails(config_name, messages, rail_type), CHECK_TIMEOUT_SECONDS)
        except Exception as error:
            logger.error("Guardrails 실행 실패: type=%s", type(error).__name__)
            raise RuntimeError("guard_unavailable") from None

        if result.status not in (RailStatus.PASSED, RailStatus.BLOCKED):
            raise RuntimeError("guard_unavailable")
        rail = result.rail if result.status == RailStatus.BLOCKED else None
        logger.info("Guardrails %s/%s: %s", config_name, rail_type.value, rail or "통과")
        get_client().update_current_span(metadata={"guard_passed": rail is None, "guard_rail": rail})
        return rail

    # 질문 검사: 통과하면 빈 dict, 아니면 State 에 담을 차단·거절 결과
    @traced("input_guard", as_type="guardrail")
    def check_input(self, question: str) -> dict:
        rail = self.run_rails("chat", [{"role": "user", "content": question}], RailType.INPUT)

        if rail is None:
            return {}

        if rail.startswith("topic safety"):
            return {"status": "WITHHELD", "withheld_reason": "out_of_scope", "answer": OUT_OF_SCOPE_ANSWER}  # 위험하지 않고 범위만 벗어남
        return blocked("unsafe_input")

    # 검색 자료 검사: 통과하면 None
    @traced("document_guard", as_type="guardrail")
    def check_documents(self, grounds: str) -> dict | None:
        rail = self.run_rails("documents", [{"role": "user", "content": grounds}], RailType.INPUT)
        return blocked("unsafe_document") if rail else None

    # 답변 검사: 통과하면 빈 dict
    @traced("output_guard", as_type="guardrail")
    def check_output(self, question: str, answer: str) -> dict:
        messages = [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
        rail = self.run_rails("chat", messages, RailType.OUTPUT)
        return blocked("unsafe_output") if rail else {}
