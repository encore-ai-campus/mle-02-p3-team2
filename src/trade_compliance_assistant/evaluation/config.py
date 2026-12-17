"""무역 업무 답변 평가에 사용할 모델과 범위를 설정합니다."""

from dataclasses import dataclass                                              # 설정 필드를 자동 생성자로 묶고 불변 객체로 구성


# ==============================================================
# 평가 모델과 유료 평가 한 번의 문항 수 상한을 보관
# ==============================================================
@dataclass(frozen=True)
class EvaluationConfig:
    """평가용 Judge·임베딩 모델 이름과 1회 실행 문항 상한을 보관한다.

    dataclass는 필드에서 생성자와 비교 기능을 만들고 frozen=True는 생성 뒤 값 재할당을 막는다.
    이 설정 객체는 모델을 생성하거나 API를 호출하지 않는다.
    """
    judge_model: str = "gpt-6-luna"                                            # RAGAS 와 LLM Judge 모델
    embedding_model: str = "text-embedding-3-small"                            # RAGAS 관련성 지표용 임베딩
    max_evaluation_records: int = 12                                           # 유료 평가 한 번의 최대 문항 수

    # ==============================================================
    # 빈 모델명과 잘못된 상한을 거부
    # ==============================================================
    def validate(self) -> None:
        """모델명이 공백이 아니고 평가 레코드 상한이 양수인지 확인한다."""
        if not self.judge_model.strip() or not self.embedding_model.strip():
            raise ValueError("judge_model 과 embedding_model 은 비어 있을 수 없습니다.")  # 외부 평가기를 만들기 전에 모델 설정 누락을 거부

        if self.max_evaluation_records < 1:
            raise ValueError("max_evaluation_records는 1 이상이어야 합니다.")           # 평가 요청의 문항 상한이 유효하지 않으면 설정 오류로 중단
