"""Agent 공유 자료형: 실행 계획, 기준일, 제한, Agent 기록, LangGraph State, 진행 콜백."""

import operator                                                                          # State 누적 Reducer(operator.add)
from collections.abc import Callable                                                     # 진행 콜백·Agent 업무 함수의 함수 형
from typing import Annotated, Literal, NotRequired, TypedDict                            # TypedDict 선언·선택 키·고정 문자열·Reducer 결합

from .evidence_model import CaseDocument, EvidenceDocument, RagDocument, TariffDocument  # 근거 문서 자료형
from .search_model import ChunkHitView, HsCandidate                                      # 검색 청크·HS 후보 자료형
from .rule_model import ChoiceAnswers, RulePath                                          # 규정 단계 결과와 사용자 답
from .classification_state_model import ClassificationCase
from .graph_model import GraphTrace                                                      # 그래프 탐색 결과 자료형


# ==============================================================
# Planner 가 만드는 검색·조회 계획
# Supervisor 가 읽고 어떤 Agent 를 실행할지 정한다.
# ==============================================================
class SearchPlan(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    search: bool                                                                         # 결정 사례·해석 규정 검색이 필요한가
    tariff: bool                                                                         # 관세율 조회가 필요한가
    graph: list[str]                                                                     # 실행할 그래프 탐색 종류
    hs_selection: bool                                                                   # HS 후보를 모델로 골라야 하는가(질문에 HS 번호가 없을 때)
    rule_navigation: NotRequired[bool]                                                   # 규정 단계(류 → 주 → 호)로 후보와 갈림 질문을 만들 것인가


# ==============================================================
# 질문이 요청한 시점(기준일) 정보
# 코드가 정하며 질문 분석 모델이 정하지 않는다.
# ==============================================================
class QuestionReference(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    mode: Literal["AS_OF", "CURRENT", "GENERAL"]                                         # 날짜 지정 / 현재 적용 여부 / 일반 질문
    requested_date: str | None                                                           # 사용자가 요청한 기준일(YYYYMMDD). 없으면 None
    evaluated_date: NotRequired[str]                                                     # 실제 조회에 쓰는 기준일. 요청일이 없으면 오늘, Planner 가 덧붙인다


# ==============================================================
# 관세율을 낼 수 없는 영역과 이유
# 자료가 없는 영역은 포함하지 않고 정책으로 제한한 경우만 담는다.
# ==============================================================
class DataRestriction(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    territory: str | None                                                                # 제한된 관세 영역 코드. 자료 종류 전체 제한이면 None
    reason: str                                                                          # 제한 사유 코드(NO_USABLE_SOURCE 등)
    message: str                                                                         # 사용자에게 보여 줄 안내 문장


# ==============================================================
# Agent 노드 한 번 실행의 기록
# Supervisor 배정 이유와 Agent 가 쓴 조건, 소요 시간을 남긴다.
# ==============================================================
class AgentLogEntry(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    agent: str                                                                           # 실행한 Agent 이름
    reason: str                                                                          # Supervisor 가 이 Agent 를 고른 이유
    conditions: dict[str, object]                                                        # Agent 가 사용한 검색·조회 조건(Agent 마다 키가 다르다)
    seconds: float                                                                       # 실행 시간(초)


# ==============================================================
# 질문 한 건에서 노드들이 공유하는 상태 채널을 선언
# 입력 채널은 question과 search_only이며 Planner부터 결과 키를 차례로 채운다.
# 노드는 자기 단계가 생산한 키만 반환하고 LangGraph가 현재 상태에 합친다.
# region 질문 한 건에서 노드들이 공유하는 상태 채널을 선언
# TypedDict는 키별 값 타입을 기술하는 dict 계약이다. total=False이므로 시작 시 모든 키를 넣을 필요가 없다.
# Annotated의 operator.add는 agent_log를 덮어쓰는 대신 이전 목록 뒤에 새 항목을 이어 붙이는 Reducer다.
# endregion
# ==============================================================
class TradeState(TypedDict, total=False):
    question: str                                                                        # Controller에서 넘긴 사용자 질문
    search_only: bool                                                                    # 답변 생성과 코드 검사 없이 근거만 반환할지 여부
    choices: ChoiceAnswers                                                               # 앞 결과 화면에서 사용자가 고른 답(류 맞다·아니다, 갈림 질문 답)
    # Supervisor
    next_agent: str                                                                      # 조건부 Edge에서 읽을 다음 노드 이름
    route_reason: str                                                                    # 해당 노드를 배정한 업무 이유
    status: str                                                                          # ANSWERED·WITHHELD·SEARCH_ONLY 종료 상태
    withheld_reason: str                                                                 # 범위 밖·정책 제한·검사 실패 등 보류 코드
    documents: list[EvidenceDocument]                                                    # 답변 근거 = evidence + graph_documents + tariffs
    usage_notices: list[str]                                                             # 근거 원천의 이용 조건과 HS 판본 안내
    # Planner
    analysis: dict                                                                       # 질문에서 추출한 품목·국가·질문 유형(QuestionAnalysis.model_dump() 값)
    reference: QuestionReference                                                         # 질문이 요청한 시점과 실제 조회 기준일
    plan: SearchPlan | None                                                              # 검색·관세율 조회 범위. 업무 범위 밖 질문이면 None
    restrictions: list[DataRestriction]                                                  # 정책 적용 결과로 사용할 수 없는 자료의 사유
    # Retrieval Agent
    evidence: list[RagDocument]                                                          # Retrieval Agent가 찾은 결정·해석 규정 문서
    code_names: dict[str, str]                                                           # 검색에서 확인한 HS 코드별 품명
    chunk_hits: list[ChunkHitView]                                                       # 검색 방식별 청크 순위와 점수
    restricted_data: list[DataRestriction]                                               # 정책 때문에 쓰지 못한 검색 자료
    # Graph Agent
    graph: GraphTrace                                                                    # 탐색 추적 (시작·중간·경로·근거 ID)
    graph_documents: list[CaseDocument]                                                  # 탐색으로 새로 찾아 Oracle 에서 읽은 결정
    # Rule Agent (규정 단계)
    rule_path: RulePath                                                                  # 류 → 주 → 호 경로와 갈림 질문
    badge: str                                                                           # 답변 전체 근거 등급(A·B·C·보류)
    branch_points: list[str]                                                             # 분류가 갈리는 지점 문장
    classification: ClassificationCase | None
    code_lists: dict[str, dict[str, list[dict]]]
    # Data Agent
    hs_candidates: list[HsCandidate]                                                     # 관세율 조회에 사용할 구성품별 HS 후보
    tariffs: list[TariffDocument]                                                        # Oracle에서 정확 조회해 만든 관세율 근거
    gaps: list[str]                                                                      # 관세율 조회 누락 또는 그래프 탐색 제한·실패의 사유
    # Answer · 코드 검사
    answer: str                                                                          # 모델의 답변 또는 코드가 정한 보류 문구
    problems: list[str]                                                                  # 코드 검사가 발견한 근거 위반
    notices: list[str]                                                                   # 최종 응답에 붙일 데이터 이용·업무 판단 안내
    agent_log: Annotated[list[AgentLogEntry], operator.add]                              # 노드별 한 건짜리 목록을 누적한 실행 경로


# ==============================================================
# Supervisor 규칙이 돌려주는 State 변경값
# State 키에 더해 assemble 신호를 담으며, supervisor_node 가 이 신호를 꺼내 근거를 합친다.
# ==============================================================
class SupervisorUpdate(TradeState, total=False):

    # ==============================================================
    # 멤버 변수 (State 외 신호)
    # ==============================================================
    assemble: bool                                                                       # True 면 노드가 evidence·tariffs 를 documents 로 합친다


ProgressCallback = Callable[[str], None]                                                 # 진행 단계 문구를 받는 함수(화면은 상태 표시줄 갱신, CLI·평가는 무시)
AgentConditions = dict[str, object]                                                      # Agent 가 사용한 조건 기록(AgentLogEntry.conditions)
AgentWork = Callable[[TradeState], tuple[TradeState, AgentConditions]]                   # Agent 업무 함수: State 를 읽어 (바꿀 키, 사용한 조건)을 반환
AgentNode = Callable[[TradeState], TradeState]                                           # LangGraph 노드: 업무 함수에 기록을 덧붙인 함수
