"""Agent 공유 자료형: 실행 계획, 기준일, 검증 판정, Agent 기록, Guardrails 결과, LangGraph State."""

import operator                                                                          # State 누적 Reducer(operator.add)
from collections.abc import Callable                                                     # Agent 업무 함수와 노드의 함수 형
from typing import Annotated, Literal, NotRequired, TypedDict                            # TypedDict 선언·선택 키·고정 문자열·Reducer 결합

from .evidence_model import CaseDocument, EvidenceDocument, RagDocument, TariffDocument  # 근거 문서 자료형
from .search_model import ChunkHitView, HsCandidate                                      # 검색 청크·HS 후보 자료형
from .rule_model import ChoiceAnswers, RulePath                                          # 규정 단계 결과와 사용자 답
from .classification_state_model import ClassificationCase


# ==============================================================
# Planner 가 질문 분석 결과로 만든 실행 계획
# Supervisor·Data Agent·Retrieval Agent 가 어떤 작업이 필요한지 이 값으로 판단한다.
# ==============================================================
class SearchPlan(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    search: bool                                                                         # 결정 사례·해석 규정 검색이 필요한가
    data: bool                                                                           # HS 후보·관세율 SQL 조회가 필요한가
    tariff: bool                                                                         # 관세율 조회를 묻는 질문인가
    rule_navigation: NotRequired[bool]                                                   # 규정 단계(류 → 주 → 호)로 후보와 갈림 질문을 만들 것인가
    hs_selection: bool                                                                   # 모델이 HS 6자리 후보를 골라야 하는가
    rule_first: bool                                                                     # 해석 규정 근거를 사례보다 앞에 두는가
    queries: list[str]                                                                   # 검색에 쓸 문장 목록(비교 대상 포함)
    wider: bool                                                                          # 재검색이라 검색 범위를 넓히는가
    guidance_only: bool                                                                  # 관세율 자료를 쓸 수 없어 분류 안내만 하는가
    concept: bool                                                                        # 특정 물품이 아니라 분류 원칙·개념을 묻는가
    targets: list[str]                                                                   # 비교 질문의 비교 대상 이름
    direct_tariff: NotRequired[bool]                                                     # 코드로 한국 수입 관세율만 물어 정형 답변(L2)을 시도할 수 있는가


# ==============================================================
# 질문이 어느 시점의 세율을 묻는지 코드가 정한 기준일 정보
# ==============================================================
class QuestionReference(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    mode: Literal["AS_OF", "CURRENT", "GENERAL"]                                         # 날짜 지정 / 현재 적용 여부 / 그 밖의 세율 질문
    requested_date: str | None                                                           # 사용자가 요청한 기준일(YYYYMMDD). 없으면 None
    evaluated_date: NotRequired[str]                                                     # 유효기간을 평가할 날짜. Planner 가 요청일 또는 당일로 채운다


# ==============================================================
# 관세율·자료를 쓰지 못한 이유 한 건
# 자료가 없는 것과 정책으로 사용하지 않는 것을 구분한다.
# ==============================================================
class DataRestriction(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    territory: str | None                                                                # 제한된 관세 영역 코드. 영역과 무관한 자료 제한이면 None
    reason: str                                                                          # 제한 사유 코드
    message: str                                                                         # 화면과 답변에 알리는 안내 문장


# ==============================================================
# Verification Agent 의 판정 한 건
# ==============================================================
class VerificationReport(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    verdict: str                                                                         # supported·unsupported·insufficient·conflicting·unavailable·policy_violation·invalid_data
    problems: list[str]                                                                  # 판정 근거가 된 문제 목록
    source: Literal["code", "llm"]                                                       # 판정한 주체(코드 규칙 또는 모델)
    attempts: NotRequired[int]                                                           # 이 요청의 검증 횟수(1부터)
    recovery: NotRequired[str]                                                           # 이 검증이 복구 뒤 결과면 복구 방식
    first_problems: NotRequired[list[str]]                                               # 복구를 시작하게 한 첫 판정의 문제 목록
    withheld_reason: NotRequired[str]                                                    # 보류 사유 코드가 있는 판정


# ==============================================================
# Agent 노드 한 번 실행의 기록
# Supervisor 배정 이유와 쓴 State 키, 소요 시간을 화면·Trace 에 남긴다.
# ==============================================================
class AgentLogEntry(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    agent: str                                                                           # 실행한 Agent 이름
    reason: str | None                                                                   # Supervisor 가 이 Agent 를 고른 이유
    wrote: list[str]                                                                     # 이 Agent 가 State 에 쓴 키
    seconds: float                                                                       # 실행 시간(초)
    document_ids: NotRequired[list[str]]                                                 # 근거 문서를 만든 Agent 의 문서 ID 목록
    verdict: NotRequired[str]                                                            # Verification Agent 의 판정
    early: NotRequired[bool]                                                             # 미리 시작한 결과를 씀 (질문 분석은 입력 검사와, 규정 단계는 근거 검색과 함께)
    reused: NotRequired[bool]                                                            # 이어서 답하는 차례에 앞 차례의 결과를 다시 씀 (근거 검색·그래프)


# ==============================================================
# 요청 한 건에서 누적한 채팅 모델 호출 수와 토큰
# ==============================================================
class LlmUsage(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    calls: int                                                                           # 완료한 채팅 모델 호출 수
    input_tokens: int                                                                    # 입력 토큰 합계
    output_tokens: int                                                                   # 출력 토큰 합계


# ==============================================================
# 이어서 답하는 차례에 다시 쓸 앞 차례의 근거 검색·그래프 결과
# Workflow.run 이 결과에 덧붙이고, 화면은 같은 상담에서 이어서 답할 때 그대로 돌려준다.
# 다시 쓸지는 Workflow 가 정한다(같은 정책·같은 검색 계획·같은 물품일 때만).
# ==============================================================
class SearchReuse(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    signature: str                                                                       # 검색할 때의 데이터 사용 정책 서명
    analysis: dict                                                                       # 검색할 때의 질문 분석 (물품이 같은지 비교하는 기준)
    plan: dict                                                                           # 검색할 때의 계획 값 중 검색 결과를 바꾸는 것
    retrieval: dict                                                                      # Retrieval Agent 결과 (evidence·code_names·chunk_hits·target_candidates)
    graph: dict | None                                                                   # 그래프 탐색 결과 자리 (이 패키지는 그래프 탐색이 없어 항상 None)


# ==============================================================
# Guardrails 검사 결과
# 통과하면 빈 딕셔너리이고, 차단·보류이면 아래 키를 가진다.
# ==============================================================
class GuardResult(TypedDict, total=False):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    status: str                                                                          # BLOCKED 또는 WITHHELD
    blocked_reason: str                                                                  # 차단 사유 코드
    withheld_reason: str                                                                 # 보류 사유 코드
    answer: str                                                                          # 사용자에게 보여 줄 안내 문장


# ==============================================================
# Agent가 공유하는 State 키와 LangGraph 누적 Reducer를 선언
# TypedDict의 total=False는 처음부터 모든 키를 채울 필요가 없음을 나타낸다.
# Annotated의 operator.add는 새 목록을 기존 목록 뒤에 붙인다.
# ==============================================================
class TradeState(TypedDict, total=False):
    question: str                                                                        # 모든 Agent가 참조하는 원 질문
    search_only: bool                                                                    # 답변 생성 없이 검색 결과만 반환하는 요청인지
    choices: ChoiceAnswers                                                               # 앞 결과 화면에서 사용자가 고른 답(류 맞다·아니다, 갈림 질문 답, 입력창 말)
    # Supervisor가 기록하고 다음 노드를 정하는 State
    next_agent: str                                                                      # Supervisor가 다음으로 보낼 Agent 이름
    route_reason: str                                                                    # 해당 Agent를 선택한 규칙 기반 이유
    supervisor_steps: int                                                                # 순환 상한 확인에 쓰는 배정 횟수
    status: str                                                                          # ANSWERED·WITHHELD·BLOCKED 등 종료 상태
    blocked_reason: str                                                                  # Guardrails가 차단한 이유 코드
    withheld_reason: str                                                                 # 범위·근거·정책으로 답을 보류한 이유 코드
    recovery: str                                                                        # research(재검색) 또는 regenerate(재생성)
    recovery_count: int                                                                  # 요청에서 이미 사용한 복구 횟수
    previous_problems: list[str]                                                         # 재검색·재생성 Agent에 전달할 이전 판정 사유
    answer_mode: str                                                                     # template(정형 답변) 또는 llm(모델 답변). 정형 답변 검증에 실패하면 llm 으로 한 번만 바꾼다
    documents: list[EvidenceDocument]                                                    # 답변과 검증에 함께 전달할 evidence와 tariffs
    usage_notices: list[str]                                                             # 검색된 자료에 적용할 사용 조건 안내
    # Planner가 만든 분석과 실행 계획
    analysis: dict                                                                       # 질문에서 추출한 품목·국가·질문 유형(QuestionAnalysis.model_dump() 값)
    reference: QuestionReference                                                         # 평가 기준일과 시간 기준 정보
    plan: SearchPlan | None                                                              # 검색·데이터 조회와 복구 범위. 업무 범위 밖 질문이면 None
    restrictions: list[DataRestriction]                                                  # 관세 영역·원천별 데이터 사용 제한
    replan: bool                                                                         # 검색 실패 후 Planner가 계획을 다시 짤지
    # Retrieval Agent가 가져온 문서 근거
    evidence: list[RagDocument]                                                          # 결정 사례·해석 규정 문서
    chunk_hits: list[ChunkHitView]                                                       # 청크 검색 방식별 점수·순위
    target_candidates: dict[str, list[str]]                                              # 비교 대상 → 해당 품명의 결정 사례 ID
    # Rule Agent (규정 단계)
    rule_path: RulePath                                                                  # 류 → 주 → 호 경로와 갈림 질문
    badge: str                                                                           # 답변 전체 근거 등급(A·B·C·보류)
    branch_points: list[str]                                                             # 분류가 갈리는 지점 문장
    classification: ClassificationCase | None
    code_lists: dict[str, dict[str, list[dict]]]
    # Data Agent가 선택한 HS 코드와 정확 조회 결과
    target_evidence: dict[str, list[str]]                                                # 비교 대상 → 품목·코드가 함께 맞는 사례 ID
    hs_candidates: list[HsCandidate]                                                     # 구성품별 검토 대상 HS 코드 후보
    code_names: dict[str, str]                                                           # HS 코드 → 품명 표시 문자열
    tariffs: list[TariffDocument]                                                        # Oracle에서 조회한 관세율 근거
    gaps: list[str]                                                                      # 검색·정형 조회에서 찾지 못한 정보
    # Answer·Verification Agent의 응답과 판정
    answer: str                                                                          # 사용자에게 반환할 생성 답변
    grounds: str                                                                         # 답변 생성·검증에 사용한 근거 텍스트
    verification: VerificationReport                                                     # 최신 검증 판정·문제·재시도 정보
    verification_history: Annotated[list[VerificationReport], operator.add]              # 노드별 목록을 합치는 reducer가 적용된 판정 이력
    # 화면·추적용 누적 결과
    notices: list[str]                                                                   # 근거 표시와 함께 안내할 주의 문구
    steps: Annotated[list[str], operator.add]                                            # 각 노드가 기록한 순서를 reducer로 누적
    agent_log: Annotated[list[AgentLogEntry], operator.add]                              # Agent 이름·배정 이유·작성 키·시간을 누적
    # Workflow.run 이 마지막에 덧붙이는 값
    llm_usage: LlmUsage                                                                  # 요청 전체의 채팅 모델 호출 수와 입출력 토큰(Workflow.run 이 완료 뒤 덧붙임)
    search_reuse: SearchReuse | None                                                     # 다음 차례가 다시 쓸 이번 차례의 근거 검색·그래프 결과 (차단·범위 밖이면 None)


# ==============================================================
# Supervisor 규칙이 돌려주는 State 변경값
# State 키에 더해 assemble 신호를 담으며, supervisor_node 가 이 신호를 꺼내 근거를 합친다.
# ==============================================================
class SupervisorUpdate(TradeState, total=False):

    # ==============================================================
    # 멤버 변수 (State 외 신호)
    # ==============================================================
    assemble: bool                                                                       # True 면 노드가 evidence·tariffs 를 documents 로 합친다


AgentWork = Callable[[TradeState], TradeState]                                           # Agent 업무 함수: State 를 읽어 바꿀 키만 담은 State 를 반환
AgentNode = Callable[[TradeState], TradeState]                                           # LangGraph 노드: 업무 함수에 기록·검증·Trace 를 입힌 함수
