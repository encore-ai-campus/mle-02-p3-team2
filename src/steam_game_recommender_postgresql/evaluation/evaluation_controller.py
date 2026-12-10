"""검색·답변 레코드를 받아 고급 평가 실행을 조정합니다."""

from __future__ import annotations

import json                                                                                                          # 평가 결과를 JSONL 한 줄로 직렬화
import math                                                                                                          # NaN·무한대 판별
from pathlib import Path                                                                                             # 실행 폴더와 산출물 파일 경로
from collections.abc import Mapping, Sequence                                                                        # dict·목록처럼 읽는 입력 형식
from typing import Any                                                                                               # 형식이 다양한 평가 값

from .evaluation_service import (
    CitationValidator,                                                                                               # 답변 인용 검증
    LlmJudgeEvaluator,                                                                                               # LLM Judge 평가
    RagasEvaluator,                                                                                                  # RAGAS 평가
    RetrievalEvaluator,                                                                                              # 검색 지표 계산
    build_deepeval_cases,                                                                                            # DeepEval 입력 구성
)
from .config import EvaluationConfig                                                                                 # 평가 설정


# ==============================================================
# 평가 값을 받아 JSON 으로 저장할 수 있게 NaN·무한대를 None 으로 바꾼 값을 반환
# dict·list·tuple 은 안쪽 값까지 재귀로 변환한다 (tuple 은 list 가 됨).
# ==============================================================
def _json_safe(value: Any) -> Any:
    """정의되지 않은 평가 지표를 JSON null로 보존합니다."""

    if isinstance(value, float) and not math.isfinite(value):                                                        # 정답이 없는 recall 의 NaN 같은 값
        return None                                                                                                  # JSON null 로 저장

    if isinstance(value, dict):                                                                                      # 지표 dict 는 값마다 변환
        return {key: _json_safe(item) for key, item in value.items()}                                                # 같은 key 로 새 dict 구성

    if isinstance(value, (list, tuple)):                                                                             # 목록은 원소마다 변환
        return [_json_safe(item) for item in value]                                                                  # 순서를 유지한 새 list
    return value                                                                                                     # 그 밖의 값은 그대로


# ==============================================================
# 평가 설정과 독립 평가기를 연결해 입력 레코드의 지표·인용·Judge 평가를 실행
# ==============================================================
class EvaluationController:
    """검색·답변 구현에 의존하지 않고 저장된 질문·검색·답변 레코드를 평가합니다.

    RAGAS와 LLM Judge는 주입된 평가기만 사용하고, 요청한 옵션에 필요한 평가기가
    없으면 실행 전에 거부합니다. PostgreSQL 검색과 답변 생성은 입력 레코드를 만든 모듈이 담당합니다.
    """

    # ==============================================================
    # 멤버 변수 (값은 __init__에서 할당)
    # ==============================================================
    config: EvaluationConfig                                                                                         # 평가 모델 이름과 한 번의 문항 수 상한
    ragas_evaluator: RagasEvaluator | None                                                                           # 명시적으로 주입된 비동기 RAGAS 평가기
    judge_evaluator: LlmJudgeEvaluator | None                                                                        # 명시적으로 주입된 LLM Judge 평가기
    retrieval_evaluator: RetrievalEvaluator                                                                          # 검색 순위의 Recall·MRR 계산기
    citation_validator: CitationValidator                                                                            # 답변 인용이 검색된 문서인지 확인하는 검사기

    # ==============================================================
    # 평가 설정과 선택 평가기를 생성자에서 주입
    # ==============================================================
    def __init__(
        self,
        config: EvaluationConfig,
        *,
        ragas_evaluator: RagasEvaluator | None = None,
        judge_evaluator: LlmJudgeEvaluator | None = None,
        retrieval_evaluator: RetrievalEvaluator | None = None,
        citation_validator: CitationValidator | None = None,
    ) -> None:
        config.validate()                                                                                            # 잘못된 모델명·실행 상한을 평가 시작 전에 검사
        self.config = config                                                                                         # 평가 설정을 보관
        self.ragas_evaluator = ragas_evaluator                                                                       # 실제 client가 주입된 경우에만 RAGAS 활성
        self.judge_evaluator = judge_evaluator                                                                       # 실제 모델이 주입된 경우에만 Judge 활성
        self.retrieval_evaluator = retrieval_evaluator or RetrievalEvaluator()                                       # 검색 지표는 외부 API 없이 로컬에서 계산
        self.citation_validator = citation_validator or CitationValidator()                                          # citation 검증은 외부 API 없이 수행

    # ==============================================================
    # 입력 레코드의 검색 지표·인용·선택 RAGAS/Judge 결과를 새 평가 폴더에 저장
    #   입력: simple·simple_graph 결과로 만든 질문·순위·답변 레코드와 평가 옵션
    #   반환: 평가 요약과 문항별 결과
    # region 상세 평가 옵션과 결과 저장
    # 매개변수 역할:
    #   records: question, answer, gold, retrieved, rankings를 포함한 입력 레코드
    #   output_directory: 새 평가 산출물을 저장할 경로; 이미 있으면 덮어쓰지 않음
    #   include_ragas: RAGAS 평가기 호출 여부
    #   include_judge: rubric·위치 편향 Judge 호출 여부
    #   include_length_bias: 길이 확장 후 pairwise Judge 호출 여부
    # endregion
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
        """평가를 실행하고 기존 산출물 파일 이름을 유지합니다."""

        # ---------- 1. 실행 조건 검사와 결과 저장 공간 준비 ----------
        # 옵션이 잘못됐으면 폴더를 만들거나 API 를 호출하기 전에 중단한다.
        self._validate_request(records, include_ragas, include_judge, include_length_bias)
        run_directory = Path(output_directory)                                                                       # 호출자가 지정한 새 run 경로를 표준 경로로 정규화
        run_directory.mkdir(parents=True, exist_ok=False)                                                            # 기존 실행 결과를 덮어쓰지 않도록 배타 생성
        copied_records = [dict(record) for record in records]                                                        # 입력 Mapping을 수정하지 않도록 레코드별 복사
        retrieval_rows: list[dict[str, Any]] = []                                                                    # 방식·문항별 검색 지표 행
        answer_rows: list[dict[str, Any]] = []                                                                       # citation·Judge 정보를 추가할 답변 행
        ragas_rows: list[dict[str, Any]] = []                                                                        # RAGAS에서 반환한 지표별 결과
        ragas_metric_rows: list[dict[str, Any]] = []                                                                 # 완료된 RAGAS 지표를 개별적으로 보존
        judge_rows: list[dict[str, Any]] = []                                                                        # rubric·길이 편향 결과
        missing_rankings: list[str] = []                                                                             # 검색 순위가 없는 문항 ID

        # ---------- 2. 문항별 검색 지표, 인용 검증, 선택한 Judge 평가 ----------

        # 각 입력 검색 순위를 골든 정답과 비교해 기존 검색 지표로 변환
        for record in copied_records:                                                                                # 문항 순서를 유지해 검색 지표를 계산
            sample_id = str(record.get("sample_id", record.get("no", "")))                                           # 기존 두 식별자 이름을 모두 수용
            gold_ids = [str(value) for value in record.get("gold", [])]                                              # 정답 ID를 검색 결과와 같은 문자열 형식으로 변환

            rankings = record.get("rankings") or {}                                                                  # 검색 방식 -> 문서 ID 순위

            if not rankings:                                                                                         # 순위가 없으면 0점이 아니라 누락으로 기록
                missing_rankings.append(sample_id)

            for method, ranked_ids in rankings.items():                                                              # 저장된 검색 방식별 순위를 각각 평가
                pipeline = record.get("pipeline")                                                                    # simple / simple_graph 구분
                retrieval_rows.append({                                                                              # 방식명·문항 ID와 Recall/MRR 점수를 함께 보관
                    "sample_id": sample_id,
                    "method": f"{pipeline}:{method}" if pipeline else method,                                        # 파이프라인이 다르면 따로 평균
                    **self.retrieval_evaluator.evaluate(ranked_ids, gold_ids),                                       # hit_rate·mrr·recall@k 를 펼쳐 추가
                })

            retrieved = record.get("retrieved", [])                                                                  # 답변 근거로 사용된 문서 목록
            retrieved_ids = [str(item.get("id", item.get("game_id"))) for item in retrieved]                         # 두 지원 ID key 중 존재하는 값을 검사
            answer = record.get("answer")                                                                            # 검색 전용 실행에는 답변이 없음
            citation_result = self.citation_validator.validate(str(answer), retrieved_ids) if answer else None       # 답변이 없으면 인용 검증 불가
            answer_record = {**record, "citations": citation_result}                                                 # 새 결과 행에 기존 질문·정답 필드를 보존
            answer_rows.append(answer_record)                                                                        # 다음 선택 평가가 참조할 문항 행 누적

            # rubric과 답변 길이 비교는 요청한 경우에만 호출
            if include_judge:                                                                                        # 요청이 없으면 Judge를 실행하지 않음
                assert self.judge_evaluator is not None                                                              # 사전 검사 후 주입된 Judge를 호출
                judge_record: dict[str, Any] = {                                                                     # 기존 Judge 출력 키와 점수 구조 보존
                    "sample_id": sample_id,
                    "rubric": self.judge_evaluator.score_rubric(answer_record),                                      # LLM 호출 1회: 네 항목 점수·근거
                }

                if include_length_bias:                                                                              # 답변 길이 실험도 별도 선택된 경우만 실행
                    judge_record["length_bias"] = self.judge_evaluator.evaluate_length_bias(answer_record)           # LLM 호출: 확장 1회, 숫자 검사를 통과하면 비교 2회
                judge_rows.append(judge_record)                                                                      # 입력 문항과 같은 순서로 Judge 결과 저장
                answer_rows[-1]["judge"] = judge_record                                                              # 반환 답변에도 해당 평가 결과 연결

        # ---------- 3. 선택한 RAGAS 평가 ----------

        # RAGAS는 지표 완료 callback으로 기존 JSONL 결과를 구성
        if include_ragas:                                                                                            # 유료 RAGAS 평가가 명시적으로 선택됨
            assert self.ragas_evaluator is not None                                                                  # 사전 검사 후 주입된 평가기를 사용

            # 지표가 끝나는 즉시 문항 ID·점수를 보관해 기존 중간 산출물 형식 유지
            # ==============================================================
            # 지표 하나가 끝날 때마다 호출되는 중첩 함수 (callback)
            # 입력: 평가 중인 레코드, 지표 이름, 점수
            # ==============================================================
            def save_ragas_metric(record: Mapping[str, Any], metric_name: str, score: Any) -> None:                  # 바깥 ragas_metric_rows 에 추가
                ragas_metric_rows.append({                                                                           # 전체 문항 평가가 끝나기 전에도 완료 지표 누적
                    "sample_id": str(record.get("sample_id", record.get("no", ""))),
                    "metric": metric_name,
                    "score": score,
                })

            ragas_rows = await self.ragas_evaluator.evaluate(                                                        # 기존 데이터 키와 metric 입력 규칙으로 평가
                copied_records,
                on_metric_result=save_ragas_metric,                                                                  # 지표 완료 때마다 위 함수를 호출
            )

        # ---------- 4. 위치 편향 평가와 DeepEval 입력 구성 ----------

        # 위치 편향 결과와 DeepEval 입력 케이스는 평가 모듈에서 생성
        position_bias = None                                                                                         # Judge 미실행이면 위치 편향 결과 없음

        if include_judge:                                                                                            # 양방향 비교도 승인된 Judge 평가에 포함
            assert self.judge_evaluator is not None                                                                  # 초기 검사를 통과한 Judge 사용

            # 비교 답변(B)은 레코드마다 reference, 없으면 reference_answer 를 쓴다 (두 key 가 섞여 있어도 동작).
            compared = [{**record, "reference": record.get("reference", record.get("reference_answer", ""))}
                        for record in copied_records]
            position_bias = self.judge_evaluator.evaluate_position_bias(compared, answer_b_key="reference")           # 문항당 Judge 2회 -> 판정 행과 비율

            for index, row in enumerate(position_bias["rows"]):                                                      # 양방향 결과를 해당 답변·Judge 행에 연결
                judge_rows[index]["position_bias"] = row
                answer_rows[index]["position_bias"] = row

        answered = [record for record in copied_records if record.get("answer")]                                     # 답변이 있는 문항만 케이스로 변환

        try:
            deepeval_cases = build_deepeval_cases(answered)                                                          # 외부 metric을 호출하지 않고 케이스 객체만 변환
        except ImportError:                                                                                          # deepeval 은 선택 의존성 (extra: evaluation)
            deepeval_cases = []
        deepeval_rows = [                                                                                            # JSONL 저장을 위해 Pydantic 모델을 dict로 정규화
            case.model_dump() if hasattr(case, "model_dump") else dict(case)
            for case in deepeval_cases
        ]
        retrieval_summary = self.retrieval_evaluator.summarize(retrieval_rows)                                       # 방식별 검색 지표의 문항 평균 계산

        # ---------- 5. 산출물 저장과 결과 반환 ----------
        self._write_outputs(
            run_directory,
            retrieval_rows,
            answer_rows,
            ragas_rows,
            ragas_metric_rows,
            judge_rows,
            deepeval_rows,
            position_bias,
            retrieval_summary,
        )
        return {                                                                                                     # 호출자(화면·CLI)가 사용할 평가 결과 반환
            "run_dir": str(run_directory),
            "sample_count": len(copied_records),
            "retrieval_summary": retrieval_summary,
            "missing_rankings": missing_rankings,
            "answers": answer_rows,
            "ragas": ragas_rows,
            "judge": judge_rows,
            "position_bias": position_bias,
            "deepeval_case_count": len(deepeval_rows),
        }

    # ==============================================================
    # 필요한 evaluator와 한 번의 실행 범위를 확인
    # ==============================================================
    def _validate_request(
        self,
        records: Sequence[Mapping[str, Any]],
        include_ragas: bool,
        include_judge: bool,
        include_length_bias: bool,
    ) -> None:
        """API 호출이나 과도한 문항 처리가 시작되기 전에 옵션을 검사합니다."""

        if (include_ragas or include_judge) and any(not record.get("answer") for record in records):
            raise ValueError("답변이 없는 레코드에는 RAGAS·Judge 평가를 실행할 수 없습니다.")

        paid = include_ragas or include_judge                                                                        # 문항 상한은 유료 평가에만 적용

        if paid and len(records) > self.config.max_evaluation_records:                                               # 설정된 문항 상한보다 큰 요청 거부
            raise ValueError("평가 문항 수가 EvaluationConfig의 실행 상한을 초과했습니다.")                                            # 문항 수에 비례하는 API 비용 제한

        if include_length_bias and not include_judge:                                                                # 길이 편향은 Judge 평가에 종속
            raise ValueError("include_length_bias=True이면 include_judge=True여야 합니다.")

        if include_ragas and self.ragas_evaluator is None:                                                           # RAGAS 요청에 실제 평가기가 필요한지 검사
            raise ValueError("include_ragas=True이면 RagasEvaluator를 주입해야 합니다.")

        if include_judge and self.judge_evaluator is None:                                                           # Judge 요청에 모델이 주입되었는지 검사
            raise ValueError("include_judge=True이면 LlmJudgeEvaluator를 주입해야 합니다.")

    # ==============================================================
    # 평가 결과를 기존 이름의 새 JSONL 파일로 저장
    # ==============================================================
    @staticmethod
    def _write_outputs(
        run_directory: Path,
        retrieval_rows: list[dict[str, Any]],
        answer_rows: list[dict[str, Any]],
        ragas_rows: list[dict[str, Any]],
        ragas_metric_rows: list[dict[str, Any]],
        judge_rows: list[dict[str, Any]],
        deepeval_rows: list[dict[str, Any]],
        position_bias: dict[str, Any] | None,
        retrieval_summary: dict[str, dict[str, float]],
    ) -> None:
        """계산된 산출물만 실행별 새 파일로 기록합니다."""
        payloads = {                                                                                                 # 기존 Controller가 생성하던 파일 이름을 그대로 유지
            "retrieval_metrics.jsonl": retrieval_rows,
            "citations.jsonl": [                                                                                     # 문항 ID + 인용 검증 결과
                {"sample_id": row.get("sample_id", row.get("no")), **row["citations"]}
                for row in answer_rows if row["citations"] is not None
            ],
            "answers.jsonl": answer_rows,
            "ragas_evaluation.jsonl": ragas_rows,
            "ragas_metric_results.jsonl": ragas_metric_rows,
            "judge_records.jsonl": judge_rows,
            "deepeval_cases.jsonl": deepeval_rows,
            "summary.jsonl": [retrieval_summary],                                                                    # 검색 방식별 평균 한 줄
        }

        if position_bias is not None:                                                                                # Judge가 실행된 경우에만 위치 편향 파일 생성
            payloads["judge_position_bias.jsonl"] = position_bias["rows"]                                            # 문항별 AB·BA 판정
            payloads["judge_summary.jsonl"] = [{"position_bias": position_bias}]                                     # 비율까지 포함한 요약

        for filename, rows in payloads.items():                                                                      # 파일별 결과를 JSONL 한 행씩 새로 기록

            if not rows:                                                                                             # 결과가 없는 선택 평가는 빈 파일을 만들지 않음
                continue
            target = run_directory / filename                                                                        # 허용된 출력 파일 이름으로 실행 경로 생성

            with target.open("x", encoding="utf-8") as output_file:                                                  # 같은 실행 산출물을 덮어쓰지 않도록 새 파일만 허용

                for row in rows:                                                                                     # 기존 JSONL 구조를 행 단위로 보존
                    output_file.write(json.dumps(_json_safe(row), ensure_ascii=False, allow_nan=False) + "\n")
