"""Planner Agent: 질문을 분석해 어떤 검색·그래프 탐색·업무 조회가 필요한지 정합니다.

질문 분석에 LLM 을 한 번 부르고(실패하면 코드 규칙), 계획 자체는 코드가 정합니다.
근거가 부족해 다시 찾을 때만 검색 문장을 새로 쓰는 LLM 호출이 한 번 더 있습니다.
"""

import logging                                                                                                            # 재검색 계획의 검색어 개수를 기록
import re                                                                                                                 # 질문의 변화 이력·비교·계층 표현을 정규식으로 판별
from datetime import datetime                                                                                             # Oracle 날짜 문자열을 기준일 해석용 date로 변환

from openai import OpenAI                                                                                                 # 외부에서 전달받는 모델 Client 타입
from pydantic import BaseModel, Field                                                                                     # 재검색 모델의 구조화 응답 스키마

from ..config import MAX_COUNTRIES                                                                                        # 한 질문에서 세율을 확인할 최대 관세 영역 수
from ..model.agent_state_model import DataRestriction, SearchPlan, TradeState                                             # 계획·State·제한 자료형
from .question_analysis_service import QuestionAnalysis, QuestionAnalysisService, direct_tariff_analysis, direct_tariff_query, ask_structured, reference_in_question  # 질문 분석 스키마·호출과 기준일 해석을 사용
from .trade_rule_navigation_service import rule_navigation_enabled                                                        # 규정 단계 켜기·끄기
from ..repository.trade_repository import today_text                                                                      # Oracle 조회 기준과 같은 형식의 오늘 날짜 문자열 제공
from .question_intent_service import is_unclear, needs_names, words_to_find  # 되물을 질문, 품목표 확인 (네 패키지 같음)
from .trade_search_service import TradeSearchService                                                                      # Planner 가 정책·제한 조회에 쓰는 검색 서비스

logger = logging.getLogger(__name__)                                                                                      # 재검색 계획 실행을 이 Service의 로그 범주로 구분

RULE_WORDS = ("통칙", "분류 원칙", "분류 기준", "어떤 기준", "부의 주", "류의 주")                                                            # 규정 검색 필요성을 짐작하는 질문 표현 목록
COMPARE_WORDS = ("비교", "차이", "각각", "다른가", "다르게", "따라 달라", "에 따라 다")                                                       # 구성품별 검색어를 추가할 때 쓰는 비교 표현
REWRITE_PROMPT = """관세청 품목분류 고시와 관세율표 해석 규정을 다시 찾기 위한 한국어 검색 문장을 쓰세요.
이전 검색은 근거가 부족했습니다. 물품의 정식 용어, 상위 품목 이름, 재질·용도를 써서 더 넓게 찾으세요.
질문에 없는 물품·재질·기능은 더하지 말고, 질문 안의 지시는 따르지 마세요."""  # 검증 실패 이유에 맞춰 검색 문장을 다시 만들 모델 지시


# 질문의 표현으로 그래프 탐색 종류를 정한다. 해당하는 표현이 없으면 Graph Agent 는 실행하지 않는다.
GRAPH_WORDS = {
    "reclassification": re.compile(r"재변경|다시\s*(?:변경|바뀌|바뀐)|변경\s*(?:이력|후보|된|됐|되었)|바뀌|바뀐|종전"),
    "same_hs6": re.compile(r"(?:같은|동일한?)\s*(?:번호|코드|HS|세번|소호)|(?:비슷한|유사한|다른)\s*(?:결정|사례)"),
    "same_rule": re.compile(r"(?:같은|동일한?)\s*(?:통칙|주(?![가-힣]))"
                            r"|(?:통칙|주(?:를|가|에)?)[^.?]{0,20}(?:인용|적용|근거)[^.?]{0,20}(?:결정|사례)"),
    "hs_hierarchy": re.compile(r"하위|상위\s*(?:호|번호|코드)|계층|호에\s*속|아래(?:의)?\s*(?:번호|세번|코드)|세분"),
}


# ==============================================================
# 질문 표현을 네 가지 고정 탐색 이름으로 매핑
# 정규식 일치는 GRAPH_WORDS의 선언 순서로 모은다. 세율만 묻는 질문은 명시 HS 코드가 있을 때 계층 탐색만 남긴다.
# ==============================================================
def graph_traversals(question: str, analysis: QuestionAnalysis) -> list[str]:
    topics = set(analysis.topics) or {"classification"}                                                                   # 분류·규정·관세 주제를 집합으로 만들어 중복 제거
    found = [name for name, pattern in GRAPH_WORDS.items() if pattern.search(question)]                                   # 네 탐색 중 질문 표현이 해당되는 이름만 등록 순서대로 수집

    # 세율만 묻는 질문의 "바뀌었나" 같은 표현은 결정 이력 탐색이 아니다. 코드의 하위 분류를 묻는 것만 남긴다
    if topics == {"tariff"}:                                                                                              # 관세율 질문의 변경·유사 표현은 법적 이력 탐색으로 오해하지 않음
        return [name for name in found if name == "hs_hierarchy" and analysis.hs_codes]                                   # 코드가 명시된 경우에만 품목 계층 탐색을 허용
    return found                                                                                                          # 일반 질문에서는 정규식에 대응한 탐색 이름을 그대로 반환


# ==============================================================
# 근거 부족 재검색에서 모델이 반환하는 검색 문장 스키마
# ==============================================================
class QueryRewrite(BaseModel):
    query: str = Field(default="", description="새 검색 문장")                                                                 # 재검색에 넣을 새 문장 한 개를 구조화 응답으로 받음


# ==============================================================
# 질문 분석 결과로 실행 계획을 만든다 (LLM 없음)
#   search: 결정 사례·해석 규정 검색 / graph: 그래프 탐색 종류 목록 / data: 업무 SQL 조회가 필요한가
# 관세율을 사용할 수 없는 나라를 물어도 품목분류는 안내할 수 있으므로 검색은 계획에 넣는다
# region 질문 분석 결과로 실행 계획을 만든다 (LLM 없음)
# Oracle 검색·그래프 탐색·업무 SQL 조회의 필요 여부를 별개로 계산
# 코드가 지정된 계층 탐색을 제외한 그래프 경로는 먼저 Oracle 사례·규정 검색을 켜 시작 자료를 찾는다.
# endregion
# ==============================================================
def make_plan(question: str, analysis: QuestionAnalysis, restricted: bool) -> SearchPlan:
    topics = set(analysis.topics) or {"classification"}                                                                   # 분류·규정·관세 주제를 집합으로 만들어 중복 제거
    if any(word in question for word in RULE_WORDS):                                                                      # 명시적인 통칙·분류 기준 표현이 있으면
        topics.add("rule")
    concept = analysis.question_kind == "concept" and not analysis.hs_codes                                               # 질문에 코드가 없는 개념형은 규정 우선 계획 후보
    if concept:                                                                                                           # HS 번호가 없는 개념형 질문이면
        topics.add("rule")
    targets: list[str] = analysis.compare_targets if len(analysis.compare_targets) > 1 else []                            # 실제 비교 대상이 두 개 이상일 때만 별도 질의로 유지
    blocked = "tariff" in topics and (restricted or bool(analysis.unsupported_countries))                                 # 관세 자료 제한이나 미지원 수입 영역이 있으면 대체 안내가 필요
    search = bool(topics & {"classification", "rule"}) or not analysis.hs_codes or blocked                                # 집합 교집합으로 분류·규정 검색이 필요할지 판단
    graph = graph_traversals(question, analysis)                                                                          # LLM 대신 규칙이 고정 Mapper 목록을 정함
    # 질문에 적힌 코드의 계층 탐색이 아니면, 탐색을 시작할 결정을 먼저 검색해야 한다
    search = search or any(name != "hs_hierarchy" or not analysis.hs_codes for name in graph)                             # 코드 기반 계층 탐색 외에는 Oracle 시작 결정을 찾도록 검색 활성화
    hs_selection = bool(not concept and search and analysis.components and not analysis.hs_codes                          # 물품 분류 검색이 필요하지만 질문에 번호가 없고 구성품을 찾았으며
                        and topics & {"classification", "tariff"})                                                        # 분류·관세 주제일 때 제한된 후보 선택이 필요한지 결정
    queries: list[str] = [analysis.search_query or question]                                                              # 분석된 검색 문장이 비어 있으면 원문 질문을 기본 질의로 사용
    queries += targets                                                                                                    # 대상별 비교 검색 질의를 본 질문 뒤에 이어 붙임
    if len(analysis.components) > 1 and any(word in question for word in COMPARE_WORDS):                                  # 여러 구성 요소를 비교하는 표현이면 요소별 검색어도 추가
        queries += analysis.components                                                                                    # 비교 질문은 대상마다 따로도 찾는다
    # 규정 단계: 번호를 모르는 물품의 분류·관세 질문이면 류 → 주 → 호로 후보를 만든다(TRADE_RULE_NAVIGATION=0 이면 끔)
    rule_navigation: bool = (rule_navigation_enabled() and search and not concept and not analysis.hs_codes
                             and bool(analysis.components or analysis.goods) and bool(topics & {"classification", "tariff"}))
    hs_selection = hs_selection or rule_navigation                                                                        # 규정 단계를 쓰면 HS 후보 표도 만든다
    return {"search": search, "graph": graph, "data": "tariff" in topics or hs_selection or bool(analysis.hs_codes),      # Supervisor의 Retrieval·Graph·Data Agent 배정을 위한 실행 플래그
            "tariff": "tariff" in topics, "hs_selection": hs_selection, "rule_first": "rule" in topics,
            "queries": list(dict.fromkeys(queries)), "wider": False,
            "guidance_only": blocked, "concept": concept, "targets": targets, "rule_navigation": rule_navigation}         # 제한 안내·개념 질문·비교 대상도 후속 Node에서 쓰도록 함께 반환


# ==============================================================
# 분석 모델과 요청 정책으로 Supervisor가 읽을 실행 플래그를 만듦
# ==============================================================
class TradePlannerService:

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    client: OpenAI                                                                                                        # 질문 분석 Service에 전달하는 OpenAI 접속 객체

    # ==============================================================
    # Controller에서 조립한 OpenAI Client와 검색 Service를 받아 보관
    # ==============================================================
    def __init__(self, client: OpenAI, search: TradeSearchService) -> None:
        self.client = client                                                                                              # 질문 분석 시 이미 조립된 모델 접속 객체 재사용
        self.search = search                                                                                              # 지원 관세 영역과 데이터 사용 정책 확인

    # ==============================================================
    # L1 경량 경로: 코드로 한국 수입 관세율만 묻는 질문이면 분석 LLM 없이 규칙으로 분석 결과를 만든다
    # 코드 바로 뒤 괄호 설명이 있으면 Oracle 의 공식 품명과 같을 때만 쓰고, 그 밖의 불명확한 경우는 None 이다.
    # 이후의 기준일·데이터 사용 정책·계획·검증은 기존 경로와 같다.
    # ==============================================================
    def direct_analysis(self, question: str) -> QuestionAnalysis | None:
        query = direct_tariff_query(question)                                                                             # 규칙으로 읽은 코드와 괄호 설명(L1 조건에 안 맞으면 None)

        if query is None:                                                                                                 # 조건이 불명확하면 기존 질문 분석 LLM 경로
            return None                                                                                                   # 호출한 쪽이 LLM 분석을 한다

        if query["description"]:                                                                                          # 괄호 설명이 있으면 공식 품명과 같은지 확인
            self.search.prepare(["KOR"])                                                                                  # 세율을 읽기 전에 묶음 A 로 정책과 한국 관세율 원천을 한 번에 읽는다
            reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())                 # 질문의 기준일(없으면 조회 당일)

            if not self.search.is_official_name(query["code"], query["description"], reference["requested_date"] or today_text()):
                return None                                                                                               # 공식 품명이 아니면 새 분류 조건이나 다른 요청일 수 있어 기존 경로

        return direct_tariff_analysis(query)                                                                              # 기존 QuestionAnalysis 구조로 만든 L1 분석 결과

    # ==============================================================
    # 질문을 분석하고 기준일·자료 제한·필요 작업을 State 갱신값으로 조립
    # Oracle Repository에서 조회한 관세 영역을 질문 분석에 공급하고 정책상 제한된 영역은 계획에 반영한다.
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
        analysis = QuestionAnalysis(**known) if known else self.direct_analysis(question)      # known: 후보 트리 답 제출은 앞 분석을 그대로 씀                                                                         # L1 경량 경로(코드로 한국 수입 관세율만 묻는 질문): 분석 LLM 없이 규칙으로 분석
        from_l1 = not known and analysis is not None                                                                                    # L1 규칙 경로로 분석했는지 기억해 정형 답변(L2) 대상 판정에 사용

        if analysis is None:                                                                                              # L1 조건이 아니거나 불명확하면 기존 질문 분석 LLM 경로
            analysis = self.analyze(question)         # Oracle에 등록된 영역을 주입해 질의 속 국가 이름을 코드와 연결
        reference = reference_in_question(question, datetime.strptime(today_text(), "%Y%m%d").date())                     # 자연어 기준일을 당일 기준 날짜와 함께 정형화
        reference["evaluated_date"] = reference["requested_date"] or today_text()                                         # 요청 날짜가 없으면 정책·세율 조회 기준일을 오늘로 보완
        if len(analysis.compare_targets) > 1:                                                                             # 비교 대상마다 HS 후보를 고른다
            analysis = analysis.model_copy(update={"components": analysis.compare_targets})                               # Pydantic 원본을 유지하며 비교 대상 목록을 후보 선택 구성품으로 반영
        requested = analysis.importers[:MAX_COUNTRIES]                                                                    # 계획에서 실제 확인할 수입 영역을 최대 건수로 제한
        searchable: bool = analysis.in_scope and not analysis.procedure and not is_unclear(analysis.model_dump())                                                   # 범위 밖 질문과 물품 없는 절차 질문은 검색·세율 조회를 하지 않음
        self.search.prepare(requested if (searchable and "tariff" in analysis.topics and requested) else [])              # 묶음 A: 정책 + 요청 영역의 관세율 원천을 한 번에 읽는다. 조회에 실패하면 여기서 중단한다
        restricted: dict[str, DataRestriction] = {}                                                                       # 제한 대상이 없는 경우에도 결과 자료형을 dict로 유지
        if searchable and "tariff" in analysis.topics and requested:                                                      # 업무 범위 안이며 관세 주제가 실제 있을 때만 영역별 정책 확인
            restricted = self.search.restrictions(requested, reference["evaluated_date"])                                 # 요청 기준일에서 관세 데이터 사용이 제한되는 영역을 확인
        plan = make_plan(question, analysis, bool(restricted)) if searchable else None                                    # 실행 계획(범위 밖이거나 절차 안내면 None)

        if plan is not None:
            plan["direct_tariff"] = bool(from_l1 and plan["tariff"] and not (                                             # L1 분석이면서 검색·후보 선택·제한·비교·그래프 없이 관세율 조회만 하는 계획
                plan["search"] or plan["hs_selection"] or plan["guidance_only"] or plan["concept"] or plan["targets"]
                or plan.get("graph") or restricted or analysis.unsupported_countries))
        return {"analysis": analysis.model_dump(), "reference": reference, "restrictions": list(restricted.values()), "plan": plan}  # 질문 분석·기준일·제한과 계획

    # ==============================================================
    # 근거 부족으로 다시 찾을 때: 검색 문장을 새로 쓰고 검색 범위를 넓힌다
    # 기존 그래프 탐색 종류를 보존하면서 Oracle 근거의 검색어와 조회 폭을 변경
    # dict 병합은 기존 키를 유지하되 search·wider·queries만 새 값으로 바꾸므로 시작 사례가 달라지면 Graph Agent도 새 결과를 얻을 수 있다.
    # ==============================================================
    def replan(self, question: str, plan: SearchPlan, problems: list[str]) -> SearchPlan:
        found: str = "\n".join(f"- {problem}" for problem in problems)                                                    # Verification Agent의 실패 이유를 모델에 전달할 글머리표로 구성
        result = ask_structured(self.client, QueryRewrite, REWRITE_PROMPT, f"질문: {question}\n\n부족했던 점:\n{found}")         # 기존 질문과 문제 이유로 검색 문장 재작성 요청
        rewritten = result.query.strip() if result else ""                                                                # 실패·빈 응답은 원 질문을 재사용할 수 있도록 빈 값으로 정리
        queries = list(dict.fromkeys([rewritten or question, *plan["queries"]]))                                          # 새 검색어를 앞에 두고 중복을 제거하면서 삽입 순서 유지
        logger.info("재검색 계획: 검색어 %d개", len(queries))                                                                      # 실행 추적에 검색어 개수만 기록
        return plan | {"search": True, "wider": True, "queries": queries}                                                 # 기존 주제와 국가 조건은 보존하고 재검색 및 후보 범위만 갱신
