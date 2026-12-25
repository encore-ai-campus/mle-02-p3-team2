"""Planner Agent: 질문을 분석해 어떤 검색과 업무 조회가 필요한지 정합니다.

LLM 은 질문 분석에 한 번만 쓰고, 어떤 Agent 가 필요한지는 코드 규칙으로 정합니다.
"""

from datetime import datetime                                                                                       # 오늘 날짜 문자열을 평가 기준일 파서가 받는 날짜로 변환

from openai import OpenAI                                                                                           # 질문 분석 Service에 전달할 OpenAI Client 타입

from ..config import MAX_COUNTRIES                                                                                  # 한 요청에서 고려할 최대 수입 영역 수
from .question_analysis_service import QuestionAnalysis, QuestionAnalysisService, direct_tariff_analysis, direct_tariff_query, reference_in_question  # 질문 분석 스키마·실행 객체와 기준일 추출
from ..model.agent_state_model import DataRestriction, SearchPlan, TradeState                                       # 계획·State·제한 자료형
from ..repository.trade_repository import today_text                                                                # 한국 시간 기준 오늘 날짜 조회
from .question_intent_service import is_unclear, needs_names, words_to_find  # 되물을 질문, 품목표 확인 (네 패키지 같음)
from .trade_search_service import TradeSearchService                                                                # Planner 가 정책·제한 조회에 쓰는 검색 서비스
from .trade_rule_navigation_service import rule_navigation_enabled                                                  # 규정 단계 켜기·끄기

OUT_OF_SCOPE_GAP = "품목분류·관세에 관한 질문이 아니어서 검색하지 않았습니다."                                                               # 범위 밖 질문을 근거 누락으로 오해하지 않게 하는 안내문


# ==============================================================
# 실행 계획 (LLM 없음)
#   search: 결정 사례·해석 규정 검색 / tariff: 관세율 SQL 조회 / hs_selection: 조회할 HS 후보 선택
# ==============================================================
def make_plan(analysis: QuestionAnalysis, restricted: int) -> SearchPlan:
    topics = set(analysis.topics) or {"classification"}                                                             # 중복 주제를 없애고 주제를 확인하지 못하면 분류로 계획
                                                                                                                    # HS 코드를 적고 세율만 물은 질문은 사례 검색 없이 SQL 조회만 한다
    search = bool(topics & {"classification", "rule"}) or not analysis.hs_codes                                     # 분류·규정 질문이거나 HS 번호가 없을 때 사례·규정 검색 활성화
    requested = len(analysis.importers[:MAX_COUNTRIES])                                                             # 수입 영역 목록에서 조회 상한까지의 요청 수

                                                                                                                    # 요청한 나라의 자료가 없거나 쓸 수 없고 세율만 물었으면 다른 자료로 채우지 않는다
    if topics == {"tariff"} and restricted == requested and (restricted or analysis.unsupported_countries):         # 세율만 질문했고 모든 요청 영역이 차단·미지원이면 대체 검색도 하지 않음
        search = False                                                                                              # 제한된 자료로 다른 근거를 채우지 않도록 검색 단계 비활성화
    tariff = "tariff" in topics                                                                                     # 분석 주제에 관세율 조회가 들어 있는지 확인
    return {"search": search, "tariff": tariff,                                                                     # Supervisor가 사례 검색·세율 SQL·HS 후보 선택 노드를 판단할 플래그 묶음
                                                                                                                    # HS 후보는 관세율을 조회할 번호를 고르는 단계다. 분류만 물으면 사례의 번호로 바로 답한다
            "hs_selection": search and tariff and not analysis.hs_codes,
                                                                                                                    # 규정 단계: 번호를 모르는 분류·관세 질문이면 류 → 주 → 호로 후보를 만든다(TRADE_RULE_NAVIGATION=0 이면 끔)
            "rule_navigation": rule_navigation_enabled() and search and not analysis.hs_codes and bool(topics & {"classification", "tariff"})}


# ==============================================================
# 분석 모델과 요청 정책으로 Supervisor가 읽을 실행 플래그를 만듦
# ==============================================================
class TradePlannerService:

                                                                                                                    # ==============================================================
                                                                                                                    # 인스턴스 멤버 변수 (값은 기존 생성자에서 할당)
                                                                                                                    # ==============================================================
    client: OpenAI                                                                                                  # 질문 분석 Service에 전달하는 OpenAI 접속 객체

                                                                                                                    # ==============================================================
                                                                                                                    # Controller에서 조립한 OpenAI Client와 검색 Service를 받아 보관
                                                                                                                    # ==============================================================
    def __init__(self, client: OpenAI, search: TradeSearchService) -> None:
        self.client = client                                                                                        # 질문 분석 시 이미 조립된 모델 접속 객체 재사용
        self.search = search                                                                                        # 지원 관세 영역과 데이터 사용 정책 확인

                                                                                                                    # ==============================================================
    # L1 경량 경로: 코드로 한국 수입 관세율만 묻는 질문이면 분석 LLM 없이 규칙으로 분석 결과를 만든다
    # 코드 바로 뒤 괄호 설명이 있으면 Oracle 의 공식 품명과 같을 때만 쓰고, 그 밖의 불명확한 경우는 None 이다.
    # 이후의 기준일·데이터 사용 정책·계획·검증은 기존 경로와 같다.
    # ==============================================================
    def direct_analysis(self, question: str) -> QuestionAnalysis | None:
        query = direct_tariff_query(question)                                                                       # 규칙으로 읽은 코드와 괄호 설명(L1 조건에 안 맞으면 None)

        if query is None:                                                                                           # 조건이 불명확하면 기존 질문 분석 LLM 경로
            return None                                                                                             # 호출한 쪽이 LLM 분석을 한다

        if query["description"]:                                                                                    # 괄호 설명이 있으면 공식 품명과 같은지 확인
            reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())           # 질문의 기준일(없으면 조회 당일)

            if not self.search.is_official_name(query["code"], query["description"], reference["requested_date"] or today_text()):
                return None                                                                                         # 공식 품명이 아니면 새 분류 조건이나 다른 요청일 수 있어 기존 경로

        return direct_tariff_analysis(query)                                                                        # 기존 QuestionAnalysis 구조로 만든 L1 분석 결과

    # ==============================================================
                                                                                                                    # 질문 분석과 평가 기준일을 확정하고 제한 사항과 실행 계획을 반환
                                                                                                                    # 질문 분석만 모델에 요청하고, 대상 영역 제한과 Agent 선택 플래그는 코드로 계산한다.
                                                                                                                    # 범위 밖에서는 분석·기준일·사유를 반환해 Supervisor가 종료할 수 있게 한다.
                                                                                                                    # ==============================================================
    def analyze(self, question: str) -> QuestionAnalysis:
        """질문 분석. 의도가 불분명할 때만 품목표에서 이름을 찾아 한 번 더 봄 (이름이 없다고 의도를 바꾸지는 않음)."""
        service = QuestionAnalysisService(self.client, self.search.repository.territories)
        analysis: QuestionAnalysis = service.analyze(question)

        if needs_names(analysis.intents):
            names: list[str] = self.search.repository.item_names(self.search.policy, words_to_find(question, self.search.corpus.keywords(question)))

            if names:
                return service.analyze(question, names)
        return analysis

    def plan(self, question: str, known: dict | None = None) -> TradeState:
        analysis = QuestionAnalysis(**known) if known else self.direct_analysis(question)                                                                   # L1 경량 경로(코드로 한국 수입 관세율만 묻는 질문): 분석 LLM 없이 규칙으로 분석

        if analysis is None:                                                                                        # L1 조건이 아니거나 불명확하면 기존 질문 분석 LLM 경로
            analysis = self.analyze(question)   # Oracle 기준 정보에 있는 관세 영역만 분석에 제공
                                                                                                                    # 평가 기준일: 사용자가 날짜를 말했으면 그 날짜, 아니면 조회 당일. 원천 자료 기준일(SOURCE_AS_OF)과는 다른 의미다.
        reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())               # 질문의 기준일 표현을 조회 당일 날짜와 함께 정형화
        reference["evaluated_date"] = reference["requested_date"] or today_text()                                   # 명시한 기준일이 없으면 한국 시간의 오늘로 평가
        self.search.policy                                                                                          # 요청 시작 시 정책 스냅샷을 확보하지 못하면 이후 계획을 진행하지 않음
        planned: TradeState = {"analysis": analysis.model_dump(), "reference": reference,                           # Supervisor가 사용할 분석·기준일·제한·계획 기본 State 구성
                               "restrictions": [], "plan": None}

        if not analysis.in_scope:                                                                                   # 무역 규제 업무 범위를 벗어나면 검색 계획을 생성하지 않음
            return planned | {"gaps": [OUT_OF_SCOPE_GAP]}                                                           # dict 합집합으로 공유 결과를 복사하고 미실행 사유를 덧붙임

        if analysis.procedure or is_unclear(planned["analysis"]):                                                                                      # 물품 없는 FTA·관세 절차 질문은 검색·세율 조회 계획을 세우지 않음
            return planned                                                                                          # Supervisor가 고정 절차 안내로 종료

        requested = analysis.importers[:MAX_COUNTRIES]                                                              # 분석 결과의 수입 영역 가운데 조회 상한까지만 선택
        restricted: dict[str, DataRestriction] = (self.search.restrictions(requested, reference["evaluated_date"])  # 관세 질문에 한해 기준일별 사용 제한을 Repository 결과로 확인
                                                  if "tariff" in analysis.topics and requested else {})             # 요청 영역이 있을 때만 조회하고 나머지는 빈 dict 사용
        return planned | {"restrictions": list(restricted.values()), "plan": make_plan(analysis, len(restricted))}  # 계획 플래그와 영역별 차단 안내를 초기 결과에 병합
