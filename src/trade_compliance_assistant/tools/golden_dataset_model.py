"""골든셋 구축 도구의 자료형: 질문 유형 정의, 패키지 적용 범위, LLM 구조화 응답 계약.

사실값(HS 번호·세율·연번·관계)은 이 파일의 자료형으로 LLM 에 맡기지 않는다. LLM 응답 계약은 질문 문장·참고 답변 초안·독립 검토 판정만 담는다.
"""

from typing import Literal                                                                                         # 난이도·판정 값을 고정 문자열로 제한

from pydantic import BaseModel, Field                                                                              # 구조화 출력(Pydantic) 응답 계약

# ==============================================================
# 질문 유형 정의: 코드 -> (표시 이름, 목표 문항 수, 적용 패키지 범위)
# ==============================================================
QUESTION_TYPES: dict[str, dict] = {                                                                                # 유형 코드별 목표·범위 표 (골든셋 구성의 단일 기준)
    "SINGLE": {"name": "단일 품목 분류", "target": 10, "scope": "COMMON"},                                               # 물품 하나에 HS 번호 하나가 결정된 사례
    "SET_COMPOSITE": {"name": "세트·복합물품 분류", "target": 10, "scope": "COMMON"},                                      # 세트·복합 물품 전체를 하나로 분류한 사례
    "COMPONENT": {"name": "구성품별 개별 분류", "target": 5, "scope": "COMMON"},                                           # 구성품·품목마다 각각 분류한 사례
    "COMPARISON": {"name": "품목 비교", "target": 5, "scope": "COMMON"},                                               # 두 결정 사례의 HS 번호를 비교하는 질문
    "HS_TARIFF": {"name": "HS 번호·관세율", "target": 10, "scope": "COMMON"},                                           # HS 번호의 한국 기본세율·WTO협정세율 조회
    "RULE": {"name": "분류 규정 해석", "target": 5, "scope": "COMMON"},                                                  # 결정 사례가 인용한 통칙·주 해석
    "WITHHOLD": {"name": "정보 부족·보류", "target": 5, "scope": "COMMON"},                                              # 정보가 부족하거나 지원 범위 밖이라 보류해야 하는 질문
    "GRAPH": {"name": "그래프 관계 탐색", "target": 10, "scope": "GRAPH_ONLY"},                                           # 결정 사이 관계를 따라가야 답하는 질문
}
ALL_PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")                                # 네 패키지 (평가기의 진입 이름과 같다)
GRAPH_PACKAGES = ("simple_graph", "simple_project_graph")                                                          # 그래프 관계 탐색을 지원하는 패키지
GRAPH_TRAVERSALS = ("reclassification", "same_hs6", "same_rule", "hs_hierarchy")                                   # 고정 Cypher 탐색 4종 (GraphRAG 패키지의 탐색 이름과 같다)
DIFFICULTIES = ("EASY", "MEDIUM", "HARD")                                                                          # 난이도 구분


# ==============================================================
# LLM 이 쓰는 질문 초안 한 건. 사실값은 입력으로 받은 값만 쓰게 하고, 응답에서는 문장만 받는다.
# ==============================================================
class QuestionDraft(BaseModel):
    candidate_id: str = Field(description="입력으로 받은 후보 번호 그대로")                                                     # 후보와 초안을 연결하는 키
    difficulty: Literal["EASY", "MEDIUM", "HARD"] = Field(description="질문의 난이도")                                   # 문장 난이도 자기 평가
    question: str = Field(description="사용자가 입력할 한국어 질문 한 개. 정답 HS 번호를 적지 않는다(비교·관세율 유형 제외)")                       # 실제 평가에 넣을 질문
    reference_answer: str = Field(description="입력된 확인 사실만으로 쓴 한국어 참고 답변. 사실에 없는 번호·세율·연번을 쓰지 않는다")                 # 정답 초안 (Python 이 사실과 대조)
    needed_info: list[str] = Field(default_factory=list, description="정보 부족 보류 유형에서만: 분류를 확정하려면 필요한 추가 정보 2~3개")   # 보류 문항의 추가 확인 사항


# ==============================================================
# 질문 초안 묶음 (유형 하나, 한 번의 LLM 호출)
# ==============================================================
class DraftBatch(BaseModel):
    items: list[QuestionDraft] = Field(description="입력 후보마다 정확히 한 건씩")                                             # 후보 순서와 무관하게 candidate_id 로 연결


# ==============================================================
# 독립 검토자가 후보 한 건에 내린 판정
# ==============================================================
class ItemReview(BaseModel):
    candidate_id: str = Field(description="검토한 후보 번호")                                                             # 판정 대상 연결 키
    supported: bool = Field(description="참고 답변의 모든 사실이 제공된 원천 근거에 있다")                                             # 근거 없는 주장이 없는지
    unambiguous: bool = Field(description="질문이 하나의 의미로 읽히고 정답이 유일하거나 허용 범위로 명시되어 있다")                              # 모호성 검사
    no_leak: bool = Field(description="질문 문장이 정답 번호·결정 연번을 그대로 알려주지 않는다(비교·관세율·규정 유형 제외)")                         # 정답 유출 검사
    type_ok: bool = Field(description="질문이 지정된 유형(단일·세트·구성품별 등)과 원천 근거에 맞는다")                                      # 유형 일치 검사
    discrimination_confirmed: str = Field(default="", description="원문만 보고 판단한 품목 구성 유형: SINGLE(단품)·SET(세트 전체를 하나로)·COMPOSITE(복합물품)·COMPONENT(구성품별 개별)·UNCLEAR. 분류 유형 문항에서만")  #@ DB 의 UNVERIFIED 값이 아니라 원문 기준 판별
    basis_rule: str = Field(default="", description="원문에 적힌 분류 근거 통칙·주·호. 원문에 없으면 '원문에 없음'")  #@ 세트 분류를 결정한 통칙과 근거
    essential_character: str = Field(default="", description="원문에 적힌 본질적 특성 판단 근거. 없으면 '원문에 없음'")  #@ 본질적 특성 근거
    packaging_sale: str = Field(default="", description="원문에 적힌 포장·판매 조건. 없으면 '원문에 없음'")  #@ 소매 포장·세트 판매 조건
    source_quote: str = Field(default="", description="판별 근거가 되는 근거 설명의 문장을 한 군데 그대로 인용(공백까지 그대로)")  #@ 사람 대조용 원문 인용, Python 이 원문 포함 여부를 확인
    reason: str = Field(description="하나라도 false 이면 구체적 이유, 모두 true 이면 빈 문자열")                                      # 거절 사유 기록


# ==============================================================
# 독립 검토 묶음
# ==============================================================
class ReviewBatch(BaseModel):
    reviews: list[ItemReview] = Field(description="후보마다 정확히 한 건씩")                                                 # candidate_id 로 후보와 연결
