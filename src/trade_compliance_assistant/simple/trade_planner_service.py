"""Planner Agent: 질문을 분석해 어떤 검색과 업무 조회가 필요한지 정합니다.

LLM 은 질문 분석에 한 번만 쓰고, 어떤 Agent 가 필요한지는 코드 규칙으로 정합니다.
"""

from datetime import datetime

from openai import OpenAI

from .config import MAX_COUNTRIES
from .question_analysis_service import QuestionAnalysis, QuestionAnalysisService, reference_in_question
from .trade_repository import today_text

OUT_OF_SCOPE_GAP = "품목분류·관세에 관한 질문이 아니어서 검색하지 않았습니다."


# ==============================================================
# 실행 계획 (LLM 없음)
#   search: 결정 사례·해석 규정 검색 / tariff: 관세율 SQL 조회 / hs_selection: 조회할 HS 후보 선택
# ==============================================================
def make_plan(analysis: QuestionAnalysis, restricted: int) -> dict:
    topics = set(analysis.topics) or {"classification"}
    # HS 코드를 적고 세율만 물은 질문은 사례 검색 없이 SQL 조회만 한다
    search = bool(topics & {"classification", "rule"}) or not analysis.hs_codes
    requested = len(analysis.importers[:MAX_COUNTRIES])

    # 요청한 나라의 자료가 없거나 쓸 수 없고 세율만 물었으면 다른 자료로 채우지 않는다
    if topics == {"tariff"} and restricted == requested and (restricted or analysis.unsupported_countries):
        search = False
    tariff = "tariff" in topics
    return {"search": search, "tariff": tariff,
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
        return planned | {"restrictions": list(restricted.values()), "plan": make_plan(analysis, len(restricted))}
