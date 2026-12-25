"""처리 결과 자료형: Controller 반환 값과 화면 저장 값."""

from typing import NotRequired, TypedDict                                         # TypedDict 선언과 선택 키

from .agent_state_model import AgentLogEntry, DataRestriction, QuestionReference  # Agent 공유 자료형
from .evidence_model import CaseDocument, EvidenceDocument                        # 근거 문서 자료형
from .search_model import ChunkHitView, HsCandidate                               # 검색 청크·HS 후보 자료형
from .rule_model import ChoiceAnswers, RulePath                                   # 규정 단계 결과와 사용자 답
from .classification_state_model import ClassificationCase
from .graph_model import GraphTrace                                               # 그래프 탐색 결과 자료형


# ==============================================================
# Controller 가 화면·CLI·평가에 돌려주는 질문 처리 결과
# ==============================================================
class TradeResult(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    status: str                                                                   # ANSWERED·SEARCH_ONLY·WITHHELD
    documents: list[EvidenceDocument]                                             # 답변 근거 문서
    chunk_hits: list[ChunkHitView]                                                # 검색 청크 점수·순위
    hs_candidates: list[HsCandidate]                                              # 구성품별 HS 후보
    code_names: dict[str, str]                                                    # HS 코드 → 품명
    gaps: list[str]                                                               # 찾지 못한 정보 안내
    restrictions: list[DataRestriction]                                           # 관세 영역·자료별 사용 제한
    usage_notices: list[str]                                                      # 자료 사용 조건 안내
    notices: list[str]                                                            # 답변에 덧붙일 주의 문구
    problems: list[str]                                                           # 코드 검사가 찾은 문제(보류 때만 비어 있지 않다)
    agent_log: list[AgentLogEntry]                                                # Agent 실행 기록
    analysis: dict | None                                                         # 질문 분석 결과(QuestionAnalysis.model_dump() 값)
    reference: QuestionReference | None                                           # 기준일 정보
    withheld_reason: str | None                                                   # 보류 사유 코드
    answer: NotRequired[str]                                                      # 사용자에게 반환할 답변. 검색 전용이면 없다
    rule_path: NotRequired[RulePath | None]                                       # 규정 단계 경로(류·주·호·갈림 질문). 규정 단계를 안 쓰면 None
    badge: NotRequired[str | None]                                                # 답변 전체 근거 등급(A·B·C·보류)
    branch_points: NotRequired[list[str]]                                         # 분류가 갈리는 지점 문장
    classification: NotRequired[ClassificationCase | None]
    choices: NotRequired[ChoiceAnswers]                                           # 이번 실행에 넘어온 사용자 답
    requirements: NotRequired[dict | None]                                        # 후보 HS6별 세관장 확인 대상(수입 요건) 조회 결과 (화면용)
    national_codes: NotRequired[dict[str, list[dict]]]                            # HS6별 한국 10자리 세번·품명 (화면용)
    graph_documents: list[CaseDocument]                                           # 그래프로 찾아 Oracle 에서 다시 읽은 결정 원문
    graph: GraphTrace | None                                                      # 그래프 탐색 결과
    request_id: NotRequired[str]                                                  # SQL·Cypher 로그와 trace.jsonl 을 잇는 요청 ID
    trace_id: NotRequired[str | None]                                              # Langfuse Trace ID
    trace_url: NotRequired[str | None]                                             # Langfuse Trace 주소
    cited_ids: NotRequired[list[str]]                                             # 답변이 인용한 근거 ID(ANSWERED 일 때만)


# ==============================================================
# Streamlit 이 session_state 에 저장하는 결과
# Controller 결과에 질문과 경과 시간을 덧붙이거나, 실행 오류만 담는다.
# ==============================================================
class ScreenResult(TradeResult, total=False):

    # ==============================================================
    # 멤버 변수 (화면이 덧붙인 값)
    # ==============================================================
    question: str                                                                 # 화면에서 실행한 질문
    seconds: float                                                                # 버튼 클릭부터 결과 수신까지의 시간(초)
    error: str                                                                    # 실행 중 예외 종류 이름. 있으면 정상 결과 키는 없다
