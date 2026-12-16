"""Planner Agent: 질문을 분석해 어떤 검색·그래프 탐색·업무 조회가 필요한지 정합니다.

LLM 은 질문 분석에 한 번만 쓰고, 어떤 Agent 가 필요한지는 코드 규칙으로 정합니다.
"""

import re
from datetime import datetime

from openai import OpenAI

from .config import MAX_COUNTRIES
from .question_analysis_service import QuestionAnalysis, QuestionAnalysisService, reference_in_question
from .trade_repository import today_text

OUT_OF_SCOPE_GAP = "품목분류·관세에 관한 질문이 아니어서 검색하지 않았습니다."

# 질문의 표현으로 그래프 탐색 종류를 정한다. 해당하는 표현이 없으면 그래프 Agent 는 실행하지 않는다.
GRAPH_WORDS = {
    "reclassification": re.compile(r"재변경|다시\s*(?:변경|바뀌|바뀐)|변경\s*(?:이력|후보|된|됐|되었)|바뀌|바뀐|종전"),
    "same_hs6": re.compile(r"(?:같은|동일한?)\s*(?:번호|코드|HS|세번|소호)|(?:비슷한|유사한|다른)\s*(?:결정|사례)"),
    "same_rule": re.compile(r"(?:같은|동일한?)\s*(?:통칙|주(?![가-힣]))"
                            r"|(?:통칙|주(?:를|가|에)?)[^.?]{0,20}(?:인용|적용|근거)[^.?]{0,20}(?:결정|사례)"),
    "hs_hierarchy": re.compile(r"하위|상위\s*(?:호|번호|코드)|계층|호에\s*속|아래(?:의)?\s*(?:번호|세번|코드)|세분"),
}


def graph_traversals(question: str, analysis: QuestionAnalysis) -> list[str]:
    topics = set(analysis.topics) or {"classification"}
    found = [name for name, pattern in GRAPH_WORDS.items() if pattern.search(question)]

    # 세율만 묻는 질문의 "바뀌었나" 같은 표현은 결정 이력 탐색이 아니다. 코드의 하위 분류를 묻는 것만 남긴다
    if topics == {"tariff"}:
        return [name for name in found if name == "hs_hierarchy" and analysis.hs_codes]
    return found


# ==============================================================
# 실행 계획 (LLM 없음)
#   search: 결정 사례·해석 규정 검색 / graph: 그래프 탐색 종류 목록 / tariff: 관세율 SQL 조회 / hs_selection: 조회할 HS 후보 선택
# ==============================================================
def make_plan(analysis: QuestionAnalysis, restricted: int, question: str = "") -> dict:
    topics = set(analysis.topics) or {"classification"}
    # HS 코드를 적고 세율만 물은 질문은 사례 검색 없이 SQL 조회만 한다
    search = bool(topics & {"classification", "rule"}) or not analysis.hs_codes
    requested = len(analysis.importers[:MAX_COUNTRIES])

    # 요청한 나라의 자료가 없거나 쓸 수 없고 세율만 물었으면 다른 자료로 채우지 않는다
    if topics == {"tariff"} and restricted == requested and (restricted or analysis.unsupported_countries):
        search = False
    tariff = "tariff" in topics
    graph = graph_traversals(question, analysis)

    if any(name != "hs_hierarchy" or not analysis.hs_codes for name in graph):
        search = True
    return {"search": search, "tariff": tariff, "graph": graph,
            # HS 후보는 관세율을 조회할 번호를 고르는 단계다. 분류만 물으면 사례의 번호로 바로 답한다
            "hs_selection": search and tariff and not analysis.hs_codes}


class TradePlannerService:

    def __init__(self, client: OpenAI, search) -> None:
        self.client = client
        self.search = search                                             # 지원 관세 영역과 데이터 사용 정책 확인

    def plan(self, question: str) -> dict:
        analysis = QuestionAnalysisService(self.client, self.search.repository.territories).analyze(question)
        # 평가 기준일: 사용자가 날짜를 말했으면 그 날짜, 아니면 조회 당일. 원천 자료 기준일(SOURCE_AS_OF)과는 다른 의미다.
        reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())
        reference["evaluated_date"] = reference["requested_date"] or today_text()
        self.search.policy                                               # 정책을 읽지 못하면 검색하지 않고 실패한다
        planned = {"analysis": analysis.model_dump(), "reference": reference, "restrictions": [], "plan": None}

        if not analysis.in_scope:
            return planned | {"gaps": [OUT_OF_SCOPE_GAP]}
        requested = analysis.importers[:MAX_COUNTRIES]
        restricted = (self.search.restrictions(requested, reference["evaluated_date"])
                      if "tariff" in analysis.topics and requested else {})
        return planned | {"restrictions": list(restricted.values()), "plan": make_plan(analysis, len(restricted), question)}
