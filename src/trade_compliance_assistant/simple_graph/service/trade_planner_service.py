"""Planner Agent: 질문을 분석해 어떤 검색·그래프 탐색·업무 조회가 필요한지 정합니다.

LLM 은 질문 분석에 한 번만 쓰고, 어떤 Agent 가 필요한지는 코드 규칙으로 정합니다.
"""

import re                                                                                                                     # 질문 표현을 네 고정 그래프 탐색의 이름과 연결
from datetime import datetime                                                                                                 # 오늘 날짜 문자열을 평가 기준일 파서가 받는 날짜로 변환

from openai import OpenAI                                                                                                     # 질문 분석 Service에 전달할 OpenAI Client 타입

from ..config import MAX_COUNTRIES                                                                                            # 한 요청에서 고려할 최대 수입 영역 수
from .question_analysis_service import QuestionAnalysis, QuestionAnalysisService, direct_tariff_analysis, direct_tariff_query, reference_in_question  # 질문 분석 스키마·실행 객체와 기준일 추출
from ..model.agent_state_model import DataRestriction, SearchPlan, TradeState                                                 # 계획·State·제한 자료형
from ..repository.trade_repository import today_text                                                                          # 한국 시간 기준 오늘 날짜 조회
from .question_intent_service import is_unclear, needs_names, words_to_find  # 되물을 질문, 품목표 확인 (네 패키지 같음)
from .trade_search_service import TradeSearchService                                                                          # Planner 가 정책·제한 조회에 쓰는 검색 서비스
from .trade_rule_navigation_service import rule_navigation_enabled                                                            # 규정 단계 켜기·끄기

OUT_OF_SCOPE_GAP = "품목분류·관세에 관한 질문이 아니어서 검색하지 않았습니다."                                                                         # 범위 밖 질문을 근거 누락으로 오해하지 않게 하는 안내문

# 질문의 표현으로 그래프 탐색 종류를 정한다. 해당하는 표현이 없으면 그래프 Agent 는 실행하지 않는다.
GRAPH_WORDS = {                                                                                                               # 정규 표현식의 일치 여부를 Cypher 문장 이름으로 연결
    "reclassification": re.compile(r"재변경|다시\s*(?:변경|바뀌|바뀐)|변경\s*(?:이력|후보|된|됐|되었)|바뀌|바뀐|종전"),
    "same_hs6": re.compile(r"(?:같은|동일한?)\s*(?:번호|코드|HS|세번|소호)|(?:비슷한|유사한|다른)\s*(?:결정|사례)"),
    "same_rule": re.compile(r"(?:같은|동일한?)\s*(?:통칙|주(?![가-힣]))"
                            r"|(?:통칙|주(?:를|가|에)?)[^.?]{0,20}(?:인용|적용|근거)[^.?]{0,20}(?:결정|사례)"),
    "hs_hierarchy": re.compile(r"하위|상위\s*(?:호|번호|코드)|계층|호에\s*속|아래(?:의)?\s*(?:번호|세번|코드)|세분"),
}


# ==============================================================
# 질문 원문을 정규 표현식과 대조해 고정 Cypher의 탐색 이름을 고른다
# 품목분류 등 관계 질문은 일치한 이름을 선언 순서대로 모두 반환한다.
# 관세율만 묻는 질문은 HS 코드가 명시되고 계층 표현이 있을 때만 hs_hierarchy를 남긴다.
# ==============================================================
def graph_traversals(question: str, analysis: QuestionAnalysis) -> list[str]:
    topics = set(analysis.topics) or {"classification"}                                                                       # 중복 주제를 없애고 주제를 확인하지 못하면 분류로 계획
    found = [name for name, pattern in GRAPH_WORDS.items() if pattern.search(question)]                                       # 한 질문에서 여러 탐색 표현이 일치하면 여러 문장을 계획할 수 있음

    # 세율만 묻는 질문의 "바뀌었나" 같은 표현은 결정 이력 탐색이 아니다. 코드의 하위 분류를 묻는 것만 남긴다
    if topics == {"tariff"}:                                                                                                  # 세율 질문에서 그래프 탐색은 품목번호 계층 확인으로 제한
        return [name for name in found if name == "hs_hierarchy" and analysis.hs_codes]                                       # 세율 변경 시점 질문을 품목분류 결정의 재변경으로 오인하지 않음
    return found                                                                                                              # 규칙에 맞는 고정 탐색 ID 목록을 Supervisor 실행 계획에 전달


# ==============================================================
# 실행 계획 (LLM 없음)
#   search: 결정 사례·해석 규정 검색 / graph: 그래프 탐색 종류 목록 / tariff: 관세율 SQL 조회 / hs_selection: 조회할 HS 후보 선택
# 질문이 명시한 코드와 주제·정책 제한·그래프 표현을 조합해 실행 플래그를 정함
# ==============================================================
def make_plan(analysis: QuestionAnalysis, restricted: int, question: str = "") -> SearchPlan:
    topics = set(analysis.topics) or {"classification"}                                                                       # 중복 주제를 집합으로 정리하고 주제 분석이 없으면 분류 질문으로 기본 처리
    # HS 코드를 적고 세율만 물은 질문은 사례 검색 없이 SQL 조회만 한다
    search = bool(topics & {"classification", "rule"}) or not analysis.hs_codes                                               # 분류·규정 질문이거나 HS 번호가 없을 때 사례·규정 검색 활성화
    requested = len(analysis.importers[:MAX_COUNTRIES])                                                                       # 수입 영역 목록에서 조회 상한까지의 요청 수

    # 요청한 나라의 자료가 없거나 쓸 수 없고 세율만 물었으면 다른 자료로 채우지 않는다
    if topics == {"tariff"} and restricted == requested and (restricted or analysis.unsupported_countries):                   # 세율만 질문했고 모든 요청 영역이 차단·미지원이면 대체 검색도 하지 않음
        search = False                                                                                                        # 제한된 자료로 다른 근거를 채우지 않도록 검색 단계 비활성화
    tariff = "tariff" in topics                                                                                               # 분석 주제에 관세율 조회가 들어 있는지 확인
    graph = graph_traversals(question, analysis)                                                                              # 그래프 탐색 이름을 규칙으로 선택해 나중에 Supervisor에 전달

    if any(name != "hs_hierarchy" or not analysis.hs_codes for name in graph):                                                # 명시 코드로 바로 시작할 HS 계층 외의 그래프 탐색은 Oracle 검색으로 먼저 근거를 준비
        search = True                                                                                                         # 명시 코드만으로 시작할 수 없는 그래프 탐색은 먼저 결정 원문 검색을 요구
    return {"search": search, "tariff": tariff, "graph": graph,                                                               # Supervisor가 조건 분기할 검색·세율·그래프 실행 계획 반환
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
    client: OpenAI                                                                                                            # 질문 분석 Service에 전달하는 OpenAI 접속 객체

    # ==============================================================
    # Controller에서 조립한 OpenAI Client와 검색 Service를 받아 보관
    # ==============================================================
    def __init__(self, client: OpenAI, search: TradeSearchService) -> None:
        self.client = client                                                                                                  # 질문 분석 시 이미 조립된 모델 접속 객체 재사용
        self.search = search                                                                                                  # 지원 관세 영역과 데이터 사용 정책 확인

    # ==============================================================
    # L1 경량 경로: 코드로 한국 수입 관세율만 묻는 질문이면 분석 LLM 없이 규칙으로 분석 결과를 만든다
    # 코드 바로 뒤 괄호 설명이 있으면 Oracle 의 공식 품명과 같을 때만 쓰고, 그 밖의 불명확한 경우는 None 이다.
    # 이후의 기준일·데이터 사용 정책·계획·검증은 기존 경로와 같다.
    # ==============================================================
    def direct_analysis(self, question: str) -> QuestionAnalysis | None:
        query = direct_tariff_query(question)                                                                                 # 규칙으로 읽은 코드와 괄호 설명(L1 조건에 안 맞으면 None)

        if query is None:                                                                                                     # 조건이 불명확하면 기존 질문 분석 LLM 경로
            return None                                                                                                       # 호출한 쪽이 LLM 분석을 한다

        if query["description"]:                                                                                              # 괄호 설명이 있으면 공식 품명과 같은지 확인
            reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())                     # 질문의 기준일(없으면 조회 당일)

            if not self.search.is_official_name(query["code"], query["description"], reference["requested_date"] or today_text()):
                return None                                                                                                   # 공식 품명이 아니면 새 분류 조건이나 다른 요청일 수 있어 기존 경로

        return direct_tariff_analysis(query)                                                                                  # 기존 QuestionAnalysis 구조로 만든 L1 분석 결과

    # ==============================================================
    # 질문 분석 결과와 평가 기준일을 얻고 정책 제한·그래프 계획을 State로 구성
    # 분석만 구조화 모델에 맡기고 탐색 종류는 질문 원문을 본 코드 규칙으로 결정한다.
    # 범위 밖 질문은 계획 대신 종료 사유를 반환해 Supervisor가 검색 없이 처리하도록 한다.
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
        analysis = QuestionAnalysis(**known) if known else self.direct_analysis(question)                                                                             # L1 경량 경로(코드로 한국 수입 관세율만 묻는 질문): 분석 LLM 없이 규칙으로 분석

        if analysis is None:                                                                                                  # L1 조건이 아니거나 불명확하면 기존 질문 분석 LLM 경로
            analysis = self.analyze(question)             # Oracle이 제공한 최신 관세 영역 코드·이름을 분석 입력에 사용
        # 평가 기준일: 사용자가 날짜를 말했으면 그 날짜, 아니면 조회 당일. 원천 자료 기준일(SOURCE_AS_OF)과는 다른 의미다.
        reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())                         # 질문의 기준일 표현을 조회 당일 날짜와 함께 정형화
        reference["evaluated_date"] = reference["requested_date"] or today_text()                                             # 명시 날짜를 우선하며 없으면 한국 시간의 조회 당일을 사용
        self.search.policy                                                                                                    # 정책을 읽지 못하면 검색하지 않고 실패한다
        planned: TradeState = {"analysis": analysis.model_dump(), "reference": reference,                                     # Supervisor가 사용할 분석·기준일·제한·계획 기본 State 구성
                               "restrictions": [], "plan": None}

        if not analysis.in_scope:                                                                                             # 무역 규제 업무 범위를 벗어나면 검색 계획을 생성하지 않음
            return planned | {"gaps": [OUT_OF_SCOPE_GAP]}                                                                     # dict 합집합으로 공유 결과를 복사하고 미실행 사유를 덧붙임

        if analysis.procedure or is_unclear(planned["analysis"]):                                                                                                # 물품 없는 FTA·관세 절차 질문은 검색·세율 조회 계획을 세우지 않음
            return planned                                                                                                    # Supervisor가 고정 절차 안내로 종료

        requested = analysis.importers[:MAX_COUNTRIES]                                                                        # 분석 결과의 수입 영역 가운데 조회 상한까지만 선택
        restricted: dict[str, DataRestriction] = (self.search.restrictions(requested, reference["evaluated_date"])            # 관세율 요청과 수입 영역이 있을 때만 기준일의 지원 제한을 확인
                                                  if "tariff" in analysis.topics and requested else {})                       # 요청 영역이 있을 때만 조회하고 나머지는 빈 dict 사용
        return planned | {"restrictions": list(restricted.values()), "plan": make_plan(analysis, len(restricted), question)}  # 공통 분석 State에 제한 행과 계획을 새 키로 병합
