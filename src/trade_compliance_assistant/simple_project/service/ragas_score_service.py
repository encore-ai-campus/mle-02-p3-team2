# 원본: simple_project_graph, sync_packages.py 로 복사
"""화면에 보이는 답변 하나를 RAGAS 로 채점합니다. 채점 LLM 은 채점 버튼 옆에서 고른 것, 임베딩은 항상 OpenAI API 입니다.

기준 정답이 필요 없는 두 지표만 계산합니다: 근거 충실도(faithfulness), 질문 관련성(answer_relevancy). 0~1 점수입니다.
"""

import asyncio                                                                                       # RAGAS 비동기 채점 실행
import logging                                                                                       # 채점에 쓴 모델 기록
import os                                                                                            # RAGAS 사용 통계 전송 끄기
import threading                                                                                     # 로컬 채점 동시 실행 제한
from contextlib import nullcontext                                                                   # OpenAI 채점은 제한 없음

from ..llm_provider import LOCAL, LOCAL_TIMEOUT, OPENAI, THINKING_OFF, is_truncated, local_max_tokens, local_settings

OPENAI_JUDGE_MODEL = "gpt-6-luna"                                                                    # OpenAI 를 골랐을 때의 채점 모델
JUDGE_EMBEDDING_MODEL = "text-embedding-3-small"                                                     # 관련성 지표의 임베딩 (항상 OpenAI)
# 채점 하나는 요청을 차례로 보내므로, 동시에 채점하는 수를 2로 묶으면 로컬 서버 동시 요청도 2건 이하 (이 프로세스 기준)
LOCAL_SLOTS = threading.BoundedSemaphore(2)
logger = logging.getLogger(__name__)
COUNTS = {"failed": 0, "truncated": 0}      # 이 프로세스에서 누적한 채점 실패 건수와 잘린 응답 수


# ==============================================================
# 로컬 채점 응답마다 불려 잘린 응답을 세고 기록
# ==============================================================
async def count_truncated(response) -> None:
    await response.aread()

    if is_truncated(response.content):
        COUNTS["truncated"] += 1
        logger.warning("RAGAS 채점 응답 잘림: 출력 한도 %d, 누적 잘림 %d", local_max_tokens(), COUNTS["truncated"])


# ==============================================================
# 지표 두 개를 차례로 계산. 로컬 LLM 은 GPU 를 나눠 쓰므로 동시에 보내지 않음
# ==============================================================
async def score(question: str, answer: str, contexts: list[str], llm: str) -> dict:                  # 점수 두 개와 채점 모델
    os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")                                              # 질문·답변과 무관한 통계 전송도 막음
    import httpx2                                                                                    # openai 가 쓰는 HTTP 라이브러리
    from openai import AsyncOpenAI                                                                   # 비동기 Client
    from ragas.embeddings.base import embedding_factory                                              # 임베딩 객체 생성 함수
    from ragas.llms import base as ragas_llm_base                                                    # llm_factory 와 instructor Mode
    from ragas.metrics.collections import AnswerRelevancy, Faithfulness                              # 정답이 필요 없는 지표 두 개

    async with AsyncOpenAI(timeout=60.0) as openai_client:                                           # 블록을 벗어나면 연결 종료
        if llm == LOCAL:                                                                             # 로컬 채점
            values = local_settings()                                                                # 접속 값
            model = values["HYEMI_MODEL"]                                                            # 채점 모델 이름
            judge_client = AsyncOpenAI(api_key=values["HYEMI_API_KEY"], base_url=values["HYEMI_BASE_URL"],
                                       timeout=LOCAL_TIMEOUT, max_retries=2,
                                       http_client=httpx2.AsyncClient(event_hooks={"response": [count_truncated]}, timeout=LOCAL_TIMEOUT))
            judge = ragas_llm_base.llm_factory(model, client=judge_client,
                                               mode=ragas_llm_base.instructor.Mode.JSON_SCHEMA, temperature=0,
                                               max_tokens=local_max_tokens(), max_retries=0,   # 일괄 평가처럼 재질문 없음
                                               extra_body={"chat_template_kwargs": THINKING_OFF, "schema_descriptions": True})
        elif llm == OPENAI:                                                                          # OpenAI 채점
            judge_client = None                                                                      # 따로 닫을 Client 없음
            model = OPENAI_JUDGE_MODEL                                                               # 채점 모델 이름
            judge = ragas_llm_base.llm_factory(OPENAI_JUDGE_MODEL, client=openai_client)             # OpenAI 채점 LLM
        else:                                                                                        # 그 밖의 값
            raise ValueError(f"모르는 LLM 선택이에요: {llm}")                                                # 잘못된 선택 거부
        embeddings = embedding_factory("openai", model=JUDGE_EMBEDDING_MODEL, client=openai_client)  # 임베딩은 항상 OpenAI

        try:                                                                                         # 실패해도 finally 에서 연결 반납
            faithfulness = await Faithfulness(llm=judge).ascore(user_input=question, response=answer,
                                                                retrieved_contexts=contexts)
            relevancy = await AnswerRelevancy(llm=judge, embeddings=embeddings).ascore(user_input=question, response=answer)
        finally:                                                                                     # 정상·예외 공통
            if judge_client is not None:                                                             # 로컬 Client 를 만든 경우
                await judge_client.close()                                                           # 로컬 연결 종료
    scores = {"faithfulness": float(faithfulness.value), "answer_relevancy": float(relevancy.value)}  # 0~1 점수 두 개
    logger.info("RAGAS 채점: llm=%s model=%s faithfulness=%.3f answer_relevancy=%.3f", llm, model, *scores.values())
    return scores | {"judge_model": model}                                                           # 점수와 채점 모델


# ==============================================================
# Streamlit(동기 코드)에서 부르는 진입점. 질문·답변·근거가 비면 ValueError
# ==============================================================
def score_answer(question: str, answer: str, contexts: list[str], llm: str) -> dict:                 # 화면이 호출
    if not (question.strip() and answer.strip() and contexts):                                       # 셋 중 하나라도 비면
        raise ValueError("채점하려면 질문·답변·근거가 모두 있어야 해요.")                                               # API 를 부르지 않고 거부

    with LOCAL_SLOTS if llm == LOCAL else nullcontext():                                             # 로컬 채점은 자리가 날 때까지 대기
        try:
            return asyncio.run(score(question, answer, contexts, llm))                               # 새 이벤트 루프에서 끝까지 실행
        except Exception as error:
            COUNTS["failed"] += 1
            logger.warning("RAGAS 채점 실패: llm=%s type=%s 누적 실패 %d, 누적 잘림 %d",
                           llm, type(error).__name__, COUNTS["failed"], COUNTS["truncated"])
            raise
