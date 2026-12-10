"""그래프 답변 Service: 게임 본문에 개념 근거와 Multi-hop 관계 경로를 더한 프롬프트를 만듭니다.

GameAnswerService 를 상속해 build_prompt 만 바꿉니다.
"""

from langchain_core.messages import HumanMessage, SystemMessage                   # LLM 입력 메시지 형식

from .game_answer_service import RAG_RULE, GameAnswerService                      # 부모 클래스와 기본 답변 규칙

GRAPH_RULE = RAG_RULE + """
각 게임 근거는 [본문], [개념 근거]로 구분됩니다.
게임 정보는 [본문]과 [개념 근거]에서 답하고, [개념 근거]가 없는 게임은 [본문]만으로 답하세요."""
PATH_RULE = """
[관계 경로]는 질문의 기준 게임과 이 게임이 함께 가진 개념이며 그래프에서 조회한 사실입니다.
두 게임이 왜 관련되는지는 [관계 경로]에 있는 개념으로만 설명하고, 없는 관계를 만들지 마세요."""


class GameGraphAnswerService(GameAnswerService):

    def build_prompt(self, question: str, games: list[dict], evidence: dict | None = None) -> list:
        rule = GRAPH_RULE + (PATH_RULE if any(game.get("paths") for game in games) else "")
        blocks = []                                                               # 게임별 근거 블록

        for game in games:
            lines = [f"[{game['id']}]", f"[본문] {game['text']}"]
            concepts = (evidence or {}).get(game["id"], [])

            if concepts:
                lines.append("[개념 근거]")
                lines += [f"- {item['concept_name']} ({item['concept_type']}, {item['evidence_source']}): {item['evidence_text']}"
                          for item in concepts]

            if game.get("paths"):
                lines.append("[관계 경로]")
                lines += [f"- {', '.join(path['seeds'])} → {path['concept']} → 이 게임: {path['evidence']}"
                          for path in game["paths"]]
            blocks.append("\n".join(lines))
        context = "\n\n".join(blocks)
        return [SystemMessage(content=rule), HumanMessage(content=f"검색된 근거:\n{context}\n\n질문: {question}")]
