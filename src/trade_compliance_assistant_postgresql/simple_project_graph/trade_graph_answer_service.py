"""그래프 답변 Service: 근거 문서에 그래프의 관계 경로를 더한 프롬프트를 만듭니다.

TradeAnswerService 를 상속해 build_prompt 만 바꿉니다.

이 파일은 그래프 두 패키지에서 내용이 같다.
"""

from langchain_core.messages import SystemMessage

from .trade_answer_service import ANSWER_RULE, TradeAnswerService

PATH_RULE = """

[관계 경로]는 그래프에서 조회한 사실입니다.
- 품목·협정·국가·사례·통제번호 사이의 관계는 [관계 경로]와 [근거 자료]에 있는 것만 말하고, 없는 관계를 만들지 마세요.
- 관계를 말한 문장 뒤에도 그 경로에 적힌 근거 ID 를 표시하세요. "[관계 경로]"라는 말은 근거 ID 가 아니므로 쓰지 마세요.
- 같은 분류 근거를 쓴 사례나 같은 통제번호의 품목은 참고 대상일 뿐, 질문한 물품이 같은 분류라는 뜻이 아닙니다."""


def path_line(path: dict) -> str:
    """경로 문구에 아직 없는 근거 ID 를 뒤에 붙인다."""
    missing = " ".join(f"[{doc_id}]" for doc_id in path["ids"] if f"[{doc_id}]" not in path["text"])
    return f"- {path['text']} {missing}".rstrip()


class TradeGraphAnswerService(TradeAnswerService):

    def build_prompt(self, question: str, documents: list[dict], gaps: list[str], paths: list[dict] | None = None) -> list:
        evidence = "\n".join(path_line(path) for path in paths or [])
        messages = super().build_prompt(question, documents, gaps, evidence or None)

        if evidence:
            messages[0] = SystemMessage(content=ANSWER_RULE + PATH_RULE)
        return messages
