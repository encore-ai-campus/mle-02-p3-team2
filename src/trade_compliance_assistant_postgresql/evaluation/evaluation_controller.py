"""검색·답변 레코드를 받아 무역 업무 평가 실행을 조정하고 실행별 새 폴더에 저장합니다."""

import json                                                   # JSONL 저장
from collections.abc import Mapping, Sequence                 # 평가 입력 형식
from pathlib import Path                                      # 실행 폴더
from typing import Any                                        # 동적 평가 값

from .config import EvaluationConfig
from .evaluation_service import CitationValidator, RagasEvaluator, RetrievalEvaluator, build_deepeval_cases
from .judge_service import LlmJudgeEvaluator, select_criteria

REQUIRED_KEYS = ("sample_id", "question")                     # 모든 레코드의 필수 키


# ==============================================================
# 평가 순서: 입력 검사 -> 검색 지표·인용(API 없음) -> 선택 Judge -> 선택 RAGAS -> 저장
# RAGAS·Judge 는 호출자가 평가기를 주입하고 include_* 를 켠 경우에만 실행한다.
# ==============================================================
class EvaluationController:
    config: EvaluationConfig                                  # 모델 이름과 유료 평가 문항 상한
    ragas_evaluator: RagasEvaluator | None                    # 주입한 경우에만 RAGAS
    judge_evaluator: LlmJudgeEvaluator | None                 # 주입한 경우에만 Judge
    retrieval_evaluator: RetrievalEvaluator                   # 검색 지표 (API 없음)
    citation_validator: CitationValidator                     # 인용 검증 (API 없음)

    def __init__(
        self,
        config: EvaluationConfig,
        *,
        ragas_evaluator: RagasEvaluator | None = None,
        judge_evaluator: LlmJudgeEvaluator | None = None,
    ) -> None:
        config.validate()
        self.config = config
        self.ragas_evaluator = ragas_evaluator
        self.judge_evaluator = judge_evaluator
        self.retrieval_evaluator = RetrievalEvaluator()
        self.citation_validator = CitationValidator()

    # ==============================================================
    # 레코드를 평가해 output_directory(새 폴더)에 저장하고 요약을 반환
    # 레코드 키는 같은 폴더의 README.md 참고
    # ==============================================================
    async def run_evaluation(
        self,
        records: Sequence[Mapping[str, Any]],
        output_directory: Path,
        *,
        include_ragas: bool = False,
        include_judge: bool = False,
        include_length_bias: bool = False,
    ) -> dict[str, Any]:
        self._validate(records, include_ragas, include_judge, include_length_bias)
        run_directory = Path(output_directory)
        run_directory.mkdir(parents=True, exist_ok=False)     # 기존 실행 결과를 덮어쓰지 않음
        retrieval_rows, answer_rows, judge_rows, ragas_metric_rows = [], [], [], []
        missing_rankings: list[str] = []

        # ---------- 1. 문항별 검색 지표, 인용, 선택 Judge ----------
        for record in records:
            sample_id = str(record["sample_id"])
            pipeline = record.get("pipeline")
            gold = record.get("gold") or []
            rankings = record.get("rankings") or {}

            if not rankings:                                  # 0점이 아니라 누락으로 기록
                missing_rankings.append(sample_id)

            for method, ranked_ids in rankings.items():
                retrieval_rows.append({
                    "sample_id": sample_id,
                    "method": f"{pipeline}:{method}" if pipeline else method,
                    **self.retrieval_evaluator.evaluate(ranked_ids, gold),
                    "hit_by_kind": self.retrieval_evaluator.hit_by_kind(ranked_ids, gold),
                })
            answer = record.get("answer")
            retrieved_ids = [str(doc["id"]) for doc in record.get("retrieved", [])]
            row = {**record, "citations": self.citation_validator.validate(str(answer), retrieved_ids) if answer else None}
            answer_rows.append(row)

            if include_judge:
                judge_row = {"sample_id": sample_id, "pipeline": pipeline,
                             "rubric": self.judge_evaluator.score_rubric(record)}

                if include_length_bias:
                    judge_row["length_bias"] = self.judge_evaluator.evaluate_length_bias(record)
                judge_rows.append(judge_row)

        # ---------- 2. 선택 RAGAS ----------
        ragas_rows = []

        if include_ragas:
            ragas_rows = await self.ragas_evaluator.evaluate(
                records,
                on_metric_result=lambda record, name, score: ragas_metric_rows.append(
                    {"sample_id": str(record["sample_id"]), "metric": name, "score": score}),
            )

        # ---------- 3. DeepEval 입력 (선택 의존성이 없으면 생략) ----------
        try:
            deepeval_rows = [case.model_dump() for case in build_deepeval_cases(
                [record for record in records if record.get("answer")])]
        except ImportError:
            deepeval_rows = []

        # ---------- 4. 저장 ----------
        summary = self.retrieval_evaluator.summarize(retrieval_rows)
        self._write(run_directory, {
            "retrieval_metrics.jsonl": retrieval_rows,
            "answers.jsonl": answer_rows,
            "judge_records.jsonl": judge_rows,
            "ragas_evaluation.jsonl": ragas_rows,
            "ragas_metric_results.jsonl": ragas_metric_rows,
            "deepeval_cases.jsonl": deepeval_rows,
            "summary.jsonl": [{"retrieval_summary": summary, "missing_rankings": missing_rankings}],
        })
        return {
            "run_dir": str(run_directory),
            "sample_count": len(records),
            "retrieval_summary": summary,
            "missing_rankings": missing_rankings,
            "answers": answer_rows,
            "judge": judge_rows,
            "ragas": ragas_rows,
        }

    # ==============================================================
    # 폴더 생성이나 API 호출 전에 입력과 옵션을 검사
    # ==============================================================
    def _validate(
        self, records: Sequence[Mapping[str, Any]], include_ragas: bool, include_judge: bool, include_length_bias: bool
    ) -> None:
        for index, record in enumerate(records):
            missing = [key for key in REQUIRED_KEYS if not record.get(key)]

            if missing:
                raise ValueError(f"{index}번째 레코드에 필수 값이 없습니다: {missing}")
            select_criteria(record)                           # 알 수 없는 question_types 를 미리 거부

        if include_length_bias and not include_judge:
            raise ValueError("include_length_bias=True이면 include_judge=True여야 합니다.")

        if include_ragas and self.ragas_evaluator is None:
            raise ValueError("include_ragas=True이면 RagasEvaluator를 주입해야 합니다.")

        if include_judge and self.judge_evaluator is None:
            raise ValueError("include_judge=True이면 LlmJudgeEvaluator를 주입해야 합니다.")

        if include_ragas or include_judge:
            if any(not record.get("answer") for record in records):
                raise ValueError("답변이 없는 레코드에는 RAGAS·Judge 평가를 실행할 수 없습니다.")

            if len(records) > self.config.max_evaluation_records:
                raise ValueError("평가 문항 수가 EvaluationConfig의 실행 상한을 초과했습니다.")

    # ==============================================================
    # 결과가 있는 항목만 새 JSONL 파일로 저장
    # ==============================================================
    @staticmethod
    def _write(run_directory: Path, payloads: Mapping[str, Sequence[Mapping[str, Any]]]) -> None:
        for filename, rows in payloads.items():
            if not rows:
                continue

            with (run_directory / filename).open("x", encoding="utf-8") as file:
                for row in rows:
                    file.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")
