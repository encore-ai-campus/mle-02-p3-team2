"""검색·답변 레코드를 받아 무역 업무 평가 실행을 조정하고 실행별 새 폴더에 저장합니다."""

import json                                                                                                                  # 평가 레코드를 UTF-8 JSONL로 직렬화
from collections.abc import Mapping, Sequence                                                                                # 읽기 전용 입력 레코드와 순서 있는 묶음 표현
from pathlib import Path                                                                                                     # 실행 결과 폴더와 파일 경로 결합
from typing import Any                                                                                                       # RAGAS 등 동적 평가 결과의 타입 표현

from .config import EvaluationConfig                                                                                         # 실행 모델과 평가 문항 상한
from .scoring.evaluation_service import (                                                                                            # 검색·인용·RAGAS 계산과 DeepEval 케이스 변환
    CitationValidator, RagasEvaluator, RetrievalEvaluator, build_deepeval_cases,
)
from .scoring.judge_service import LlmJudgeEvaluator, select_criteria                                                                # 선택 Judge 실행과 질문 유형 사전 검사

REQUIRED_KEYS = ("sample_id", "question")                                                                                    # 모든 레코드의 필수 키


# ==============================================================
# 평가 순서: 입력 검사 -> 검색 지표·인용(API 없음) -> 선택 Judge -> 선택 RAGAS -> 저장
# RAGAS·Judge 는 호출자가 평가기를 주입하고 include_* 를 켠 경우에만 실행한다.
# ==============================================================
class EvaluationController:
    """이미 생성된 질문·검색·답변 레코드에 평가 단계를 적용하고 새 실행 폴더에 결과를 저장한다.

    검색 지표와 인용 ID 검증은 전달된 값만 쓰므로 외부 API가 필요 없다. RAGAS와 LLM Judge는
    호출자가 평가기 객체를 주입하고 해당 옵션을 켰을 때에만 실행한다.
    """

    # ==============================================================
    # Controller가 요청마다 보유하는 설정 및 계산기 의존성
    # ==============================================================
    config: EvaluationConfig                                                                                                 # 모델 이름과 유료 평가 문항 상한
    ragas_evaluator: RagasEvaluator | None                                                                                   # 주입한 경우에만 RAGAS
    judge_evaluator: LlmJudgeEvaluator | None                                                                                # 주입한 경우에만 Judge
    retrieval_evaluator: RetrievalEvaluator                                                                                  # 검색 지표 (API 없음)
    citation_validator: CitationValidator                                                                                    # 인용 검증 (API 없음)

    # ==============================================================
    # 설정을 검사하고 호출자가 제공한 선택 평가기를 보관
    # ==============================================================
    def __init__(
        self,
        config: EvaluationConfig,
        *,
        ragas_evaluator: RagasEvaluator | None = None,
        judge_evaluator: LlmJudgeEvaluator | None = None,
    ) -> None:
        """설정을 먼저 검증하고 선택 평가기를 저장한 뒤 API 없는 계산기를 준비한다.

        ragas_evaluator와 judge_evaluator가 None이면 각 외부 평가 단계는 비활성 상태다.
        Controller가 이 객체를 자동 생성하거나 네 업무 프로젝트를 import하지 않는다.
        """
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
        """레코드 목록을 검증·평가하고 덮어쓰지 않는 실행 폴더에 JSONL 결과를 저장한다.

        입력 레코드는 question·sample_id와 선택적인 pipeline, rankings, gold, retrieved,
        answer, reference, question_types, answerable을 가진다. gold는 검색 순위와 비교할 문서
        ID 목록이고 reference는 답변 평가에 제공하는 문장형 기준 정답이라 서로 대체할 수 없다.
        검색 지표는 rankings와 gold를 비교하고 인용 검증은 answer의 인용 ID와 retrieved ID를
        대조한다. include_ragas/include_judge를 켜면 이미 답변이 있는 레코드에 외부 채점을
        수행한다. 반환값은 실행 경로·검색 요약·평가 레코드이며, 평가 실패는 기본 점수로 바꾸지
        않고 예외로 전달한다.
        """
        self._validate(records, include_ragas, include_judge, include_length_bias)                                           # 외부 평가 전 필수 입력·선택기·문항 상한을 검사
        run_directory = Path(output_directory)                                                                               # 호출자가 준 경로를 pathlib 경로 객체로 통일
        run_directory.mkdir(parents=True, exist_ok=False)                                                                    # 기존 실행 결과를 덮어쓰지 않고 새 실행 폴더를 생성
        # 평가 단계별 JSONL 자료를 따로 모아 저장 시 원본 답변·검색 순위·평가 결과를 구분한다.
        retrieval_rows, answer_rows, judge_rows, ragas_metric_rows = [], [], [], []                                          # 평가 종류별 결과를 저장할 독립 목록
        missing_rankings: list[str] = []                                                                                     # 검색 순위가 없어 지표를 계산하지 못한 문항 ID

        # ---------- 1. 문항별 검색 지표, 인용, 선택 Judge ----------
        for record in records:
            sample_id = str(record["sample_id"])                                                                             # 결과 행을 원본 문항과 연결할 식별자를 문자열로 통일
            pipeline = record.get("pipeline")                                                                                # 여러 프로젝트 결과를 구분할 선택적 파이프라인 이름
            gold = record.get("gold") or []                                                                                  # 검색 지표와 비교할 정답 문서 ID 목록
            rankings = record.get("rankings") or {}                                                                          # 검색 방식별 문서 순위; 없으면 빈 매핑으로 처리

            if not rankings:                                                                                                 # 검색 결과가 없다는 사실을 0점과 구분해 기록
                missing_rankings.append(sample_id)                                                                           # 요약에서 평가 누락 사유를 추적할 수 있도록 문항 ID 보관

            for method, ranked_ids in rankings.items():                                                                      # 같은 문항에서 계산한 검색 순위 방법별로 지표 행을 생성
                retrieval_rows.append({
                    "sample_id": sample_id,
                    "method": f"{pipeline}:{method}" if pipeline else method,
                    **self.retrieval_evaluator.evaluate(ranked_ids, gold),
                    "hit_by_kind": self.retrieval_evaluator.hit_by_kind(ranked_ids, gold),
                })
            answer = record.get("answer")                                                                                    # 답변이 없을 수 있는 검색 전용 레코드도 허용
            retrieved_ids = [str(doc["id"]) for doc in record.get("retrieved", [])]                                          # 인용 검증에 쓸 검색 문서 ID를 문자열 목록으로 구성
            row = {**record, "citations": self.citation_validator.validate(str(answer), retrieved_ids) if answer else None}  # 원본 레코드를 보존하고 답변이 있을 때만 인용 검사 결과를 추가
            answer_rows.append(row)                                                                                          # 질문별 답변과 인용 검증 결과를 출력 묶음에 누적

            if include_judge:                                                                                                # 호출자가 선택했을 때만 비용이 드는 Judge 평가 실행
                judge_row = {"sample_id": sample_id, "pipeline": pipeline,
                             "rubric": self.judge_evaluator.score_rubric(record)}

                if include_length_bias:                                                                                      # 별도 옵션이 켜진 경우에만 답변 길이 편향을 추가 평가
                    judge_row["length_bias"] = self.judge_evaluator.evaluate_length_bias(record)                             # 확장 답변과 원문 비교 결과를 같은 문항에 저장
                judge_rows.append(judge_row)                                                                                 # 해당 문항의 Judge 점수를 결과 목록에 누적

        # ---------- 2. 선택 RAGAS ----------
        ragas_rows = []                                                                                                      # RAGAS 지표별 원시 평가 결과를 모을 목록

        if include_ragas:                                                                                                    # 호출자가 선택한 경우에만 RAGAS API 평가 수행
            ragas_rows = await self.ragas_evaluator.evaluate(                                                                # 문항별 실제 평가가 끝날 때 결과 행 목록을 돌려받음
                records,
                # lambda는 아래 리스트를 닫힌 범위에서 참조해 metric 점수가 끝날 때마다 행을 추가한다.
                on_metric_result=lambda record, name, score: ragas_metric_rows.append(
                    {"sample_id": str(record["sample_id"]), "metric": name, "score": score}),
            )

        # ---------- 3. DeepEval 입력 (선택 의존성이 없으면 생략) ----------
        try:                                                                                                                 # DeepEval 선택 의존성 유무와 무관하게 나머지 평가 결과를 저장
            # 답변이 있는 행만 케이스로 바꾸며 DeepEval metric 자체는 실행하지 않는다.
            deepeval_rows = [case.model_dump() for case in build_deepeval_cases(
                [record for record in records if record.get("answer")])]
        except ImportError:                                                                                                  # 선택 패키지가 없으면 케이스 내보내기만 생략
            deepeval_rows = []                                                                                               # metric 평가는 실행하지 않으므로 빈 결과로 기록

        # ---------- 4. 저장 ----------
        summary = self.retrieval_evaluator.summarize(retrieval_rows)                                                         # 문항별 검색 지표를 검색 방식별 평균으로 요약
        self._write(run_directory, {
            "retrieval_metrics.jsonl": retrieval_rows,
            "answers.jsonl": answer_rows,
            "judge_records.jsonl": judge_rows,
            "ragas_evaluation.jsonl": ragas_rows,
            "ragas_metric_results.jsonl": ragas_metric_rows,
            "deepeval_cases.jsonl": deepeval_rows,
            "summary.jsonl": [{"retrieval_summary": summary, "missing_rankings": missing_rankings}],
        })
        return {                                                                                                             # 파일 저장 결과와 같은 실행의 핵심 결과를 호출자에게 반환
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
        """출력 폴더 생성과 유료 API 호출 전에 필수 키·질문 유형·옵션·문항 상한을 확인한다.

        모든 선택 필드의 형식이나 업무상 정답 타당성을 검사하는 범용 스키마 검증기는 아니다.
        RAGAS 입력의 필수 값이 비면 해당 metric은 평가 불가(None)로 처리한다.
        """
        for index, record in enumerate(records):                                                                             # 입력 순서와 레코드를 함께 읽어 오류 위치를 표시
            missing = [key for key in REQUIRED_KEYS if not record.get(key)]                                                  # 비어 있거나 누락된 필수 식별·질문 키만 수집

            if missing:                                                                                                      # 잘못된 입력은 결과 폴더나 외부 평가 호출 전에 거부
                raise ValueError(f"{index}번째 레코드에 필수 값이 없습니다: {missing}")                                                    # 누락 키와 레코드 위치를 호출자에게 알림
            select_criteria(record)                                                                                          # 알 수 없는 question_types 를 미리 거부

        if include_length_bias and not include_judge:                                                                        # 길이 편향 평가는 Judge를 전제로 하므로 단독 실행 금지
            raise ValueError("include_length_bias=True이면 include_judge=True여야 합니다.")                                         # 서로 모순되는 평가 옵션을 설정 오류로 반환

        if include_ragas and self.ragas_evaluator is None:                                                                   # RAGAS 실행을 요청했지만 실행 객체가 없는 경우
            raise ValueError("include_ragas=True이면 RagasEvaluator를 주입해야 합니다.")                                               # 자동 생성 대신 누락된 의존성을 명시적으로 보고

        if include_judge and self.judge_evaluator is None:                                                                   # Judge 실행을 요청했지만 실행 객체가 없는 경우
            raise ValueError("include_judge=True이면 LlmJudgeEvaluator를 주입해야 합니다.")                                            # 자동 생성 대신 누락된 의존성을 명시적으로 보고

        if include_ragas or include_judge:                                                                                   # 유료 평가 단계가 하나라도 선택된 경우 공통 입력 조건 검사
            if any(not record.get("answer") for record in records):                                                          # 하나라도 답변이 없으면 질문별 평가 입력이 불완전
                raise ValueError("답변이 없는 레코드에는 RAGAS·Judge 평가를 실행할 수 없습니다.")                                                 # 불완전한 입력으로 일부 문항만 평가되는 상황을 방지

            if len(records) > self.config.max_evaluation_records:                                                            # 설정된 1회 평가 문항 수 상한을 넘었는지 검사
                raise ValueError("평가 문항 수가 EvaluationConfig의 실행 상한을 초과했습니다.")                                                # 예상보다 큰 유료 호출을 시작하지 않도록 중단

    # ==============================================================
    # 결과가 있는 항목만 새 JSONL 파일로 저장
    # ==============================================================
    @staticmethod
    def _write(run_directory: Path, payloads: Mapping[str, Sequence[Mapping[str, Any]]]) -> None:
        """비어 있지 않은 결과 목록을 실행 폴더의 새 JSONL 파일로만 저장한다.

        open("x")는 같은 이름의 파일이 있으면 덮어쓰지 않고 실패한다. allow_nan=False는 JSON
        표준에서 허용하지 않는 NaN·Infinity 값이 점수 파일에 조용히 기록되는 것을 막는다.
        """
        for filename, rows in payloads.items():                                                                              # 결과 파일명과 해당 평가 행 묶음을 순회
            if not rows:                                                                                                     # 비어 있는 단계는 불필요한 빈 JSONL 파일을 만들지 않음
                continue                                                                                                     # 다음 평가 결과 종류로 이동

            with (run_directory / filename).open("x", encoding="utf-8") as file:                                             # 새 파일만 허용해 이전 평가 기록을 덮어쓰지 않음
                for row in rows:                                                                                             # 결과 행마다 JSON 객체 하나를 기록
                    file.write(json.dumps(row, ensure_ascii=False, allow_nan=False, default=str) + "\n")                     # 한글을 보존하고 비표준 수치 값을 거부한 뒤 JSONL 한 줄로 저장
