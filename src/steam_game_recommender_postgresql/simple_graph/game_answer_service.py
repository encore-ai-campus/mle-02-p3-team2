"""검색한 게임을 근거로 프롬프트를 만들고 LLM으로 게임 추천 답변을 생성합니다."""

from langchain.chat_models import init_chat_model                              # 공급자 문자열로 채팅 모델 생성
from langchain_core.messages import HumanMessage, SystemMessage                # LLM 입력 메시지 형식
from openai import OpenAI                                                      # 호출 수·비용을 추적하는 OpenAI client

from .config import ANSWER_MODEL                                               # 답변 생성 모델 이름

# System 메시지에 넣을 답변 규칙: 검색 근거만 쓰고 문장마다 출처 게임 ID를 표시
RAG_RULE = """검색된 Steam 게임 정보만 근거로 한국어로 답하세요.
근거에 없는 내용은 추측하지 말고, 답변의 각 문장 뒤에 근거 문서 ID를 [game_id]로 표시하세요.
질문에서 비교는 각 게임의 근거를 분리하고 명확히 설명하세요."""


# ==============================================================
# 사용량 추적 client를 쓰는 LangChain 채팅 모델 생성 (재시도 없음)
# 입력: OpenAI client / 반환: invoke()로 답변을 받는 채팅 모델
# ==============================================================
def create_chat_model(client: OpenAI):
    return init_chat_model(
        f"openai:{ANSWER_MODEL}",
        reasoning_effort="none",
        max_retries=0,                                                         # 실패 시 재시도하지 않아 예상 밖의 추가 과금을 막음
        client=client.chat.completions,                                        # LangChain이 호출할 Chat Completions 경로 (사용량 추적됨)
        root_client=client,
    )


# ==============================================================
# 질문과 재순위화된 게임 본문으로 LLM 입력 메시지를 구성
# 입력: 질문, 근거 게임 목록 / 반환: [SystemMessage, HumanMessage]
# region 프롬프트 구성
# 근거마다 "[게임 ID] 본문" 형식으로 이어 붙여 답변에서 [game_id]로 출처를 표시할 수 있게 한다.
# System 메시지에는 답변 규칙을, Human 메시지에는 검색 근거와 질문을 넣는다.
# 예: "검색된 근거:\n[20261120_000016] Celeste ...\n\n질문: ..."
# endregion
# ==============================================================
def build_prompt(question: str, games: list[dict]) -> list:
    context = "\n\n".join(f"[{game['id']}] {game['text']}" for game in games)  # 근거 사이를 빈 줄로 구분
    return [
        SystemMessage(content=RAG_RULE),
        HumanMessage(content=f"검색된 근거:\n{context}\n\n질문: {question}"),
    ]


# ==============================================================
# 채팅 모델에 메시지를 보내 답변 문자열을 반환 (유료 API 호출)
# 입력: 채팅 모델, 프롬프트 메시지 / 반환: 앞뒤 공백을 지운 답변
# ==============================================================
def generate_answer(model, messages: list) -> str:
    response = model.invoke(messages)                                          # AIMessage 응답
    return response.text.strip()                                               # LangChain이 응답의 텍스트 부분을 문자열로 제공
