"""답변 Service: 검색한 게임을 근거로 프롬프트를 만들고 LLM 답변을 생성합니다.

GraphRAG 는 이 클래스를 상속해 build_prompt 만 바꿉니다.
"""

from langchain.chat_models import init_chat_model                                  # 공급자 문자열로 채팅 모델 생성
from langchain_core.messages import HumanMessage, SystemMessage                    # LLM 입력 메시지 형식
from openai import OpenAI                                                          # 답변 생성에 재사용하는 OpenAI client

from .config import ANSWER_MODEL                                                   # 답변 생성 모델 이름
from .tracing import traced                                                        # 실행을 Langfuse Observation 으로 기록

# System 메시지에 넣을 답변 규칙: 검색 근거만 쓰고 문장마다 출처 게임 ID를 표시
RAG_RULE = """검색된 Steam 게임 정보만 근거로 한국어로 답하세요.
근거에 없는 내용은 추측하지 말고, 답변의 각 문장 뒤에 근거 문서 ID를 [game_id]로 표시하세요.
질문에서 비교는 각 게임의 근거를 분리하고 명확히 설명하세요."""


# ==============================================================
# OpenAI client를 쓰는 LangChain 채팅 모델 (재시도 없음)
# 답변·검증·전략 선택·고급 RAG 가 같은 설정을 쓴다.
# ==============================================================
def create_chat_model(client: OpenAI):
    return init_chat_model(
        f"openai:{ANSWER_MODEL}",
        reasoning_effort="none",
        max_retries=0,                                                             # 실패 시 재시도하지 않아 예상 밖의 추가 과금을 막음
        client=client.chat.completions,
        root_client=client,
    )


class GameAnswerService:

    def __init__(self, client: OpenAI) -> None:
        self.client = client

    # ==============================================================
    # 질문과 최종 게임 본문으로 [SystemMessage, HumanMessage] 구성
    # 근거마다 "[게임 ID] 본문" 형식이라 답변에서 [game_id]로 출처를 표시할 수 있다.
    # evidence 는 GraphRAG 의 개념 근거다 (일반 RAG 는 쓰지 않는다).
    # ==============================================================
    def build_prompt(self, question: str, games: list[dict], evidence: dict | None = None) -> list:
        context = "\n\n".join(f"[{game['id']}] {game['text']}" for game in games)
        return [SystemMessage(content=RAG_RULE), HumanMessage(content=f"검색된 근거:\n{context}\n\n질문: {question}")]

    # 답변을 다시 만들 때 검증에서 발견한 문제를 프롬프트에 덧붙인다
    def add_feedback(self, messages: list, problems: list[str]) -> list:
        found = "\n".join(f"- {problem}" for problem in problems)
        return [*messages, HumanMessage(content=f"이전 답변은 근거 검증을 통과하지 못했습니다.\n{found}\n"
                                                "검색된 근거에 있는 내용만으로 다시 답하고, 확인할 수 없는 내용은 빼세요.")]

    # 답변 생성 (유료 API 1회)
    @traced("answer")
    def generate(self, messages: list) -> str:
        return create_chat_model(self.client).invoke(messages).text.strip()
