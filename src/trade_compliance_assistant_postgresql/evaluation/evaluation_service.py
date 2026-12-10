"""검색 지표, 인용 검증, RAGAS 평가를 수행합니다. 입력은 레코드(dict)이며 DB·검색·답변 생성을 하지 않습니다."""

import re                                                   # 답변의 [문서 ID] 인용 추출
from collections.abc import Callable, Mapping, Sequence     # 평가 입력 형식
from typing import Any, ClassVar                            # 동적 평가 값


# ==============================================================
# 검색 순위와 정답 문서 ID 로 Hit Rate·MRR·Recall@k 를 계산
# region 평가 불가와 0점의 구분
# 정답(gold)이 없는 문항은 맞고 틀림을 판정할 수 없어 모든 지표가 None 이다.
# 정답이 있는데 순위에 없거나 순위가 빈 목록이면 실제 0점이다.
# 평균은 None 을 제외하며 evaluated / not_evaluable 문항 수를 함께 남긴다.
# endregion
# ==============================================================
class RetrievalEvaluator:
    recall_at: tuple[int, ...]                              # Recall 을 계산할 순위 구간

    def __init__(self, recall_at: Sequence[int] = (1, 3, 5, 10)) -> None:
        if any(value < 1 for value in recall_at):
            raise ValueError("recall_at 값은 1 이상이어야 합니다.")
        self.recall_at = tuple(recall_at)

    # ==============================================================
    # 한 문항의 검색 지표
    # ==============================================================
    def evaluate(self, ranked_ids: Sequence[str], gold_ids: Sequence[str]) -> dict[str, float | None]:
        gold = set(map(str, gold_ids))
        ranked = list(map(str, ranked_ids))

        if not gold:
            return dict.fromkeys(["hit_rate", "mrr", *(f"recall@{k}" for k in self.recall_at)])
        ranks = [rank for rank, doc_id in enumerate(ranked, start=1) if doc_id in gold]
        metrics = {"hit_rate": float(bool(ranks)), "mrr": 1.0 / ranks[0] if ranks else 0.0}

        for k in self.recall_at:
            metrics[f"recall@{k}"] = len(set(ranked[:k]) & gold) / len(gold)
        return metrics

    # ==============================================================
    # 정답 문서를 종류(문서 ID 의 ':' 앞부분)별로 나눠 하나라도 검색됐는지 확인
    # 예: OR(원산지결정기준), TG(관세율), CASE(품목분류사례), LAW(법령 근거), HS(품목번호)
    # 반환: {종류: 검색 여부} (정답이 없으면 빈 dict)
    # ==============================================================
    @staticmethod
    def hit_by_kind(ranked_ids: Sequence[str], gold_ids: Sequence[str]) -> dict[str, bool]:
        ranked = set(map(str, ranked_ids))
        result: dict[str, bool] = {}

        for doc_id in map(str, gold_ids):
            kind = doc_id.split(":", 1)[0] if ":" in doc_id else "기타"
            result[kind] = result.get(kind, False) or doc_id in ranked
        return result

    # ==============================================================
    # 문항별 지표 행을 검색 방식별 평균으로 요약
    # ==============================================================
    def summarize(self, rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
        grouped: dict[str, list[Mapping[str, Any]]] = {}

        for row in rows:
            grouped.setdefault(str(row["method"]), []).append(row)
        summary = {}

        for method, group in grouped.items():
            evaluated = sum(row.get("hit_rate") is not None for row in group)
            averages = {"evaluated": evaluated, "not_evaluable": len(group) - evaluated}

            for name in ["hit_rate", "mrr", *(f"recall@{k}" for k in self.recall_at)]:
                values = [row[name] for row in group if row.get(name) is not None]

                if values:
                    averages[name] = sum(values) / len(values)
            summary[method] = averages
        return summary


# ==============================================================
# 답변의 [문서 ID] 인용이 검색 결과에 있는지 검사 (문장 내용의 사실 여부는 확인하지 않음)
# 무역 문서 ID 는 "OR:R_KORUS_330499_1", "CASE:..." 처럼 ':' 와 '.' 을 포함할 수 있다.
# ==============================================================
class CitationValidator:
    CITATION_PATTERN: ClassVar[re.Pattern[str]] = re.compile(r"\[([A-Za-z0-9_:.\-]+)\]")

    def validate(self, answer: str, retrieved_ids: Sequence[str]) -> dict[str, Any]:
        cited = self.CITATION_PATTERN.findall(answer)
        retrieved = set(map(str, retrieved_ids))
        return {
            "cited_ids": cited,
            "not_retrieved_ids": sorted(set(cited) - retrieved),
            "all_citations_retrieved": bool(cited) and set(cited) <= retrieved,
            "citation_count": len(cited),
        }


# ==============================================================
# 사용자가 요청했을 때만 RAGAS metric 을 구성해 평가
# region 지표와 선택 사항
# 기본: answer_relevancy, faithfulness, answer_correctness, context_recall
# context_precision 은 include_context_precision=True 일 때만 추가한다 (질문·검색 문맥·기준 정답 필요).
# 지표에 필요한 입력이 비어 있으면 호출하지 않고 None 으로 둔다.
# endregion
# ==============================================================
class RagasEvaluator:
    DEFAULT_NEEDS: ClassVar[dict[str, tuple[str, ...]]] = {
        "answer_relevancy": ("user_input", "response"),
        "faithfulness": ("user_input", "response", "retrieved_contexts"),
        "answer_correctness": ("user_input", "response", "reference"),
        "context_recall": ("user_input", "retrieved_contexts", "reference"),
    }
    CONTEXT_PRECISION_NEEDS: ClassVar[tuple[str, ...]] = ("user_input", "retrieved_contexts", "reference")

    metrics: dict[str, Any] | None                          # 첫 평가 때 구성 (테스트에서는 주입)
    client: Any | None                                      # 비동기 OpenAI client
    judge_model: str                                        # 채점 모델
    embedding_model: str                                    # 임베딩 모델
    metric_needs: dict[str, tuple[str, ...]]                # 지표별 필수 입력

    def __init__(
        self,
        metrics: Mapping[str, Any] | None = None,
        *,
        client: Any | None = None,
        judge_model: str = "gpt-6-luna",
        embedding_model: str = "text-embedding-3-small",
        include_context_precision: bool = False,
    ) -> None:
        self.metrics = dict(metrics) if metrics is not None else None
        self.client = client
        self.judge_model = judge_model
        self.embedding_model = embedding_model
        self.metric_needs = dict(self.DEFAULT_NEEDS)

        if include_context_precision:
            self.metric_needs["context_precision"] = self.CONTEXT_PRECISION_NEEDS

    # ==============================================================
    # RAGAS metric 구성 (선택 의존성: uv sync --extra evaluation)
    # ==============================================================
    def _build_metrics(self) -> dict[str, Any]:
        if self.metrics is not None:
            return self.metrics
        from openai import AsyncOpenAI
        from ragas.embeddings.base import embedding_factory
        from ragas.llms import llm_factory
        from ragas.metrics.collections import (
            AnswerCorrectness, AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness,
        )

        if self.client is None:
            self.client = AsyncOpenAI(max_retries=0)
        judge = llm_factory(self.judge_model, client=self.client, max_tokens=4096, max_retries=0)
        embeddings = embedding_factory("openai", model=self.embedding_model, client=self.client)
        available = {
            "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=embeddings),
            "faithfulness": Faithfulness(llm=judge),
            "answer_correctness": AnswerCorrectness(llm=judge, embeddings=embeddings),
            "context_recall": ContextRecall(llm=judge),
            "context_precision": ContextPrecision(llm=judge),
        }
        self.metrics = {name: available[name] for name in self.metric_needs}
        return self.metrics

    # ==============================================================
    # 레코드를 입력 순서대로 평가. 지표 하나가 끝날 때마다 callback 호출
    # ==============================================================
    async def evaluate(
        self,
        records: Sequence[Mapping[str, Any]],
        on_metric_result: Callable[[Mapping[str, Any], str, Any], None] | None = None,
    ) -> list[dict[str, Any]]:
        results = []

        for record in records:
            values = {
                "user_input": str(record["question"]),
                "response": str(record["answer"]),
                "reference": str(record.get("reference") or ""),
                "retrieved_contexts": [str(doc["text"]) for doc in record.get("retrieved", [])],
            }
            row: dict[str, Any] = {"sample_id": record["sample_id"], "pipeline": record.get("pipeline")}

            for name, needs in self.metric_needs.items():
                if not all(values[key] for key in needs):
                    row[name] = None
                    continue
                score = await self._build_metrics()[name].ascore(**{key: values[key] for key in needs})
                row[name] = score.value

                if on_metric_result is not None:
                    on_metric_result(record, name, score.value)
            results.append(row)
        return results


# ==============================================================
# DeepEval 입력 케이스로 변환 (metric 은 실행하지 않음, 선택 의존성)
# ==============================================================
def build_deepeval_cases(records: Sequence[Mapping[str, Any]]) -> list[Any]:
    from deepeval.test_case import LLMTestCase

    return [
        LLMTestCase(
            input=str(record["question"]),
            actual_output=str(record["answer"]),
            expected_output=str(record.get("reference") or ""),
            retrieval_context=[str(doc["text"]) for doc in record.get("retrieved", [])],
        )
        for record in records
    ]
