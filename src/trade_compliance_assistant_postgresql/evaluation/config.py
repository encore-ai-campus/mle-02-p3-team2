"""무역 업무 답변 평가에 사용할 모델과 범위를 설정합니다."""

from dataclasses import dataclass                    # 설정 값 객체 선언


# ==============================================================
# 평가 모델과 유료 평가 한 번의 문항 수 상한을 보관
# ==============================================================
@dataclass(frozen=True)
class EvaluationConfig:
    judge_model: str = "gpt-6-luna"                  # RAGAS 와 LLM Judge 모델
    embedding_model: str = "text-embedding-3-small"  # RAGAS 관련성 지표용 임베딩
    max_evaluation_records: int = 12                 # 유료 평가 한 번의 최대 문항 수

    # ==============================================================
    # 빈 모델명과 잘못된 상한을 거부
    # ==============================================================
    def validate(self) -> None:
        if not self.judge_model.strip() or not self.embedding_model.strip():
            raise ValueError("judge_model 과 embedding_model 은 비어 있을 수 없습니다.")

        if self.max_evaluation_records < 1:
            raise ValueError("max_evaluation_records는 1 이상이어야 합니다.")
