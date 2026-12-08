"""검색된 게임에 개념 근거를 구분해 붙인 GraphRAG 프롬프트를 만듭니다."""

from langchain_core.messages import HumanMessage, SystemMessage                                                                 # LLM 입력 메시지 형식

from .game_answer_service import RAG_RULE                                                                                       # 기존 답변 규칙 (본문 근거, 출처 게임 ID 표시)

# System 메시지: 기존 규칙에 근거 종류별 사용 방법을 더함
GRAPH_RAG_RULE = RAG_RULE + """
각 게임 근거는 [본문], [개념 근거]로 구분됩니다.
게임 정보는 [본문]과 [개념 근거]에서 답하고, [개념 근거]가 없는 게임은 [본문]만으로 답하세요."""


# ==============================================================
# 질문, 재순위화된 게임, 조회한 개념 근거로 LLM 입력 메시지를 구성
# 입력: 질문, 근거 게임 목록, expand_graph_evidence() 결과 {게임 ID: [개념 근거]} / 반환: [SystemMessage, HumanMessage]
# region 프롬프트 구성
# 게임 순서는 입력 목록(재순위화 결과)을 그대로 따르며 근거 조회는 순서를 바꾸지 않는다.
# 게임마다 "[게임 ID]" 아래에 [본문], [개념 근거]를 구분해 쓰고 근거가 없는 구분은 생략한다.
# 예: "[20261120_000093]\n[본문] ...\n[개념 근거]\n- 경영·매장 운영 (MECHANIC, description): ..."
# endregion
# ==============================================================
def build_graph_prompt(question: str, games: list[dict], evidence: dict) -> list:
    blocks = []
    for game in games:
        lines = [f"[{game['id']}]", f"[본문] {game['text']}"]
        concepts = evidence.get(game["id"], [])
        if concepts:
            lines.append("[개념 근거]")
            lines += [f"- {item['concept_name']} ({item['concept_type']}, {item['evidence_source']}): {item['evidence_text']}"
                      for item in concepts]
        blocks.append("\n".join(lines))
    context = "\n\n".join(blocks)                                                                                               # 게임 사이를 빈 줄로 구분
    return [
        SystemMessage(content=GRAPH_RAG_RULE),
        HumanMessage(content=f"검색된 근거:\n{context}\n\n질문: {question}"),
    ]
