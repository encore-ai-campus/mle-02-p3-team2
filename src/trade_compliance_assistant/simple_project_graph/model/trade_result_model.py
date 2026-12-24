"""처리 결과 자료형: Controller 반환 값과 화면 저장 값."""

from typing import NotRequired, TypedDict                                                                                   # TypedDict 선언과 선택 키

from .agent_state_model import (AgentLogEntry, DataRestriction, LlmUsage, QuestionReference, SearchPlan, SearchReuse,
                                VerificationReport)                                                                         # Agent 공유 자료형
from .evidence_model import EvidenceDocument, CaseDocument                                                                  # 근거 문서 자료형
from .search_model import ChunkHitView, HsCandidate                                                                         # 검색 청크·HS 후보 자료형
from .rule_model import ChoiceAnswers, RulePath                                                                             # 규정 단계 결과와 사용자 답
from .classification_state_model import ClassificationCase
from .graph_model import GraphTrace                                                                                         # 그래프 탐색 결과 자료형


# ==============================================================
# Controller 가 화면·CLI·평가에 돌려주는 질문 처리 결과
# 키는 상태에 따라 일부만 있을 수 있다(검색 전용에는 answer 없음).
# ==============================================================
class TradeResult(TypedDict, total=False):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    status: str                                                                                                             # ANSWERED·SEARCH_ONLY·WITHHELD·BLOCKED
    steps: list[str]                                                                                                        # 실행한 노드 이름 순서
    documents: list[EvidenceDocument]                                                                                       # 답변 근거 문서. 차단·범위 밖이면 빈 목록
    rankings: dict[str, object]                                                                                             # State 가 채우지 않아 현재는 항상 빈 딕셔너리
    hs_codes: list[str]                                                                                                     # State 가 채우지 않아 현재는 항상 빈 목록
    gaps: list[str]                                                                                                         # 찾지 못한 정보 안내
    analysis: dict | None                                                                                                   # 질문 분석 결과(QuestionAnalysis.model_dump() 값)
    notices: list[str]                                                                                                      # 답변에 덧붙일 주의 문구
    reranking_skipped: bool                                                                                                 # State 가 채우지 않아 현재는 항상 False
    vector_used: bool                                                                                                       # State 가 채우지 않아 현재는 항상 False
    advanced: NotRequired[dict]                                                                                             # 고급 RAG 결과. 현재 검색 계층에 연결되지 않아 값이 없다
    answer: str                                                                                                             # 사용자에게 반환할 답변. 검색 전용이면 없다
    verification: VerificationReport | None                                                                                 # 최종 검증 판정
    withheld_reason: str | None                                                                                             # 보류 사유 코드
    rule_path: NotRequired[RulePath | None]                                                                                 # 규정 단계 경로(류·주·호·갈림 질문). 규정 단계를 안 쓰면 None
    badge: NotRequired[str | None]                                                                                          # 답변 전체 근거 등급(A·B·C·보류)
    national_codes: NotRequired[dict[str, list[dict]]]                                                                      # HS6별 한국 10자리 세번·품명 {hs6: [{code, name}]}. 조회 실패면 빈 dict
    branch_points: NotRequired[list[str]]                                                                                   # 분류가 갈리는 지점 문장
    classification: NotRequired[ClassificationCase | None]
    choices: NotRequired[ChoiceAnswers]                                                                                     # 이번 실행에 넘어온 사용자 답
    blocked_reason: str | None                                                                                              # 차단 사유 코드
    hs_candidates: list[HsCandidate]                                                                                        # 구성품별 HS 후보
    code_names: dict[str, str]                                                                                              # HS 코드 → 품명
    restrictions: list[DataRestriction]                                                                                     # 관세 영역·자료별 사용 제한
    usage_notices: list[str]                                                                                                # 자료 사용 조건 안내
    chunk_hits: list[ChunkHitView]                                                                                          # 검색 청크 점수·순위
    target_candidates: dict[str, list[str]]                                                                                 # 비교 대상 → 결정 사례 ID
    target_evidence: dict[str, list[str]]                                                                                   # 비교 대상 → 품목·코드가 함께 맞는 사례 ID
    plan: SearchPlan | None                                                                                                 # 실행 계획. 범위 밖 질문이면 None
    reference: QuestionReference | None                                                                                     # 기준일 정보
    agent_log: list[AgentLogEntry]                                                                                          # Agent 실행 기록
    llm_usage: LlmUsage | None                                                                                              # 채팅 모델 호출 수·토큰
    recovery: str | None                                                                                                    # 복구 방식(research·regenerate)
    request_id: str                                                                                                         # 파일 쿼리 로그와 Trace 를 잇는 요청 ID
    trace_id: str | None                                                                                                    # Langfuse Trace ID
    trace_url: str | None                                                                                                   # Langfuse Trace 주소
    graph: GraphTrace | None                                                                                                # 그래프 탐색 결과. 차단·범위 밖이면 None
    graph_documents: list[CaseDocument]                                                                                     # 그래프로 찾아 Neo4j 에서 다시 읽은 결정 원문
    requirements: NotRequired[dict | None]                                                                                  # 후보 HS6별 세관장 확인 대상(수입 요건) {checked, items}. 조회 실패면 None
    search_reuse: NotRequired[SearchReuse | None]                                                                           # 이어서 답하는 차례가 다시 쓸 근거 검색·그래프 결과 (화면이 그대로 돌려줌)
    verification_history: list[VerificationReport]                                                                          # 검증 판정 이력
    cited_ids: list[str]                                                                                                    # 답변이 인용한 근거 ID(ANSWERED 일 때만)


# ==============================================================
# Streamlit 이 session_state 에 저장하는 결과
# Controller 결과에 질문과 경과 시간을 덧붙이거나, 실행 오류만 담는다.
# ==============================================================
class ScreenResult(TradeResult, total=False):

    # ==============================================================
    # 멤버 변수 (화면이 덧붙인 값)
    # ==============================================================
    question: str                                                                                                           # 화면에서 실행한 질문
    seconds: float                                                                                                          # 버튼 클릭부터 결과 수신까지의 시간(초)
    error: str                                                                                                              # 실행 중 예외 종류 이름. 있으면 정상 결과 키는 없다
    guard_unavailable: bool                                                                                                 # Guardrails 검사를 실행하지 못한 오류인가
