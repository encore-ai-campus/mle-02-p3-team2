"""고급 평가 실행에 사용할 모델과 범위를 설정합니다."""

from dataclasses import dataclass                                     # 설정 값 객체를 간단히 선언하는 데코레이터


# ==============================================================
# 평가 모델과 질문 수 상한을 보관하고 설정 오류를 검사
# ==============================================================
@dataclass(frozen=True)                                               # frozen: 생성한 뒤에는 설정 값을 바꿀 수 없음
class EvaluationConfig:
    """고급 답변 평가에 사용할 기본 모델과 실행 문항 상한입니다."""

    judge_model: str = "gpt-6-luna"                                   # RAGAS와 LLM Judge에서 사용할 기존 모델 이름
    embedding_model: str = "text-embedding-3-small"                   # RAGAS 관련성 지표에 사용할 기존 임베딩 이름
    max_evaluation_records: int = 12                                  # 한 번의 유료 평가에서 처리할 최대 문항 수

    # ==============================================================
    # 모델 이름과 평가 실행 상한이 유효한지 검사
    # ==============================================================
    def validate(self) -> None:
        """비어 있는 모델명과 잘못된 문항 상한을 거부합니다."""

        if not self.judge_model.strip():                              # 유료 모델 식별자가 비어 있으면 실행할 수 없음
            raise ValueError("judge_model은 비어 있을 수 없습니다.")

        if not self.embedding_model.strip():                          # 임베딩 기반 지표 모델명도 실행 전에 확인
            raise ValueError("embedding_model은 비어 있을 수 없습니다.")

        if self.max_evaluation_records < 1:                           # 제한이 0 이하이면 비용 통제가 작동하지 않음
            raise ValueError("max_evaluation_records는 1 이상이어야 합니다.")
