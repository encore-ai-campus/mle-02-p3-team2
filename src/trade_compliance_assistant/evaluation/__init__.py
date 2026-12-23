"""RAG·GraphRAG 구현과 독립적인 무역 업무 평가 기능을 제공합니다.

Controller 와 scoring 은 DB나 질문 생성 기능을 직접 호출하지 않고 전달된 평가 레코드만
처리한다. 업무 패키지를 실행해 레코드를 만드는 것은 runners 뿐이다. 하위 모듈의 주요 설정·평가기·Judge 객체를 패키지 경로에서 사용할 수 있도록 모은다.
"""

from .config import EvaluationConfig                                              # 평가 모델 이름과 문항 상한 설정
from .evaluation_controller import EvaluationController                           # 평가 순서 조정 및 실행 결과 저장
from .scoring.evaluation_service import (                                                 # 검색·인용·RAGAS 평가와 DeepEval 입력 변환
    CitationValidator, RagasEvaluator, RetrievalEvaluator, build_deepeval_cases,
)
from .scoring.judge_service import LlmJudgeEvaluator, PairwisePick, select_criteria       # 무역 기준 Judge와 구조화 판정

# 외부 호출자는 이 공개 목록만 보고 사용할 수 있는 주요 평가 기능을 확인한다.
__all__ = [
    "CitationValidator",
    "EvaluationConfig",
    "EvaluationController",
    "LlmJudgeEvaluator",
    "PairwisePick",
    "RagasEvaluator",
    "RetrievalEvaluator",
    "build_deepeval_cases",
    "select_criteria",
]
