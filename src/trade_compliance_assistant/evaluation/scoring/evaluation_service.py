"""검색 지표, 인용 검증, RAGAS 평가를 수행합니다. 입력은 레코드(dict)이며 DB·검색·답변 생성을 하지 않습니다."""

import re                                                                                                   # 답변에서 대괄호로 감싼 문서 ID를 찾음
from collections.abc import Callable, Mapping, Sequence                                                     # 점수 통지 함수와 읽기 전용 레코드 묶음 형식
from typing import Any, ClassVar                                                                            # 동적 외부 점수와 클래스 공유 정규식 선언


# ==============================================================
# 검색 순위와 정답 문서 ID 로 Hit Rate·MRR·Recall@k 를 계산
# region 평가 불가와 0점의 구분
# 정답(gold)이 없는 문항은 맞고 틀림을 판정할 수 없어 모든 지표가 None 이다.
# 정답이 있는데 순위에 없거나 순위가 빈 목록이면 실제 0점이다.
# 평균은 None 을 제외하며 evaluated / not_evaluable 문항 수를 함께 남긴다.
# endregion
# ==============================================================
class RetrievalEvaluator:
    """순위 목록과 정답 문서 ID만으로 검색 품질 지표를 계산한다.

    답변 생성·DB 조회·모델 호출은 하지 않는다. 정답 집합이 비어 있으면 평가 불가(None),
    정답은 있지만 검색 목록에서 찾지 못하면 실제 0점으로 분리한다.
    """

    # ==============================================================
    # 검색 순위 평가기가 보유하는 Recall 구간
    # ==============================================================
    recall_at: tuple[int, ...]                                                                              # Recall 을 계산할 순위 구간

    # ==============================================================
    # 양수 순위 구간을 보관할 불변 튜플로 구성
    # ==============================================================
    def __init__(self, recall_at: Sequence[int] = (1, 3, 5, 10)) -> None:
        """호출자가 지정한 Recall@k 순위를 검증하고 이후 변경되지 않게 튜플로 저장한다."""
        if any(value < 1 for value in recall_at):
            raise ValueError("recall_at 값은 1 이상이어야 합니다.")
        self.recall_at = tuple(recall_at)

    # ==============================================================
    # 한 문항의 검색 지표
    # ==============================================================
    def evaluate(self, ranked_ids: Sequence[str], gold_ids: Sequence[str]) -> dict[str, float | None]:
        """검색된 ID 순위와 정답 ID 목록으로 Hit Rate, MRR, 각 Recall@k를 계산한다.

        Hit Rate는 정답 하나 이상 검색 여부(0 또는 1), MRR은 가장 높은 정답 순위의 역수,
        Recall@k는 상위 k개 중 고유 정답 ID 수를 전체 정답 수로 나눈 값이다. 값은 0~1 범위다.
        빈 gold는 모든 지표를 None으로 반환하고, gold가 있으나 순위가 비면 0으로 반환한다.
        """
        gold = set(map(str, gold_ids))                                                                      # 정답 ID를 문자열 집합으로 정규화해 중복 없이 비교
        ranked = list(map(str, ranked_ids))                                                                 # 검색 순위와 순서를 유지하면서 ID 자료형을 문자열로 통일

        if not gold:                                                                                        # 정답 근거가 없으면 검색 성능을 계산할 분모가 없음
            return dict.fromkeys(["hit_rate", "mrr", *(f"recall@{k}" for k in self.recall_at)])             # 키별 점수를 기본값 None으로 채움; *는 Recall 키들을 펼침
        ranks = [rank for rank, doc_id in enumerate(ranked, start=1) if doc_id in gold]                     # enumerate로 1위부터 세며 정답 ID가 나타난 순위를 모음
        metrics = {"hit_rate": float(bool(ranks)), "mrr": 1.0 / ranks[0] if ranks else 0.0}                 # 정답 검색 여부와 첫 정답 역순위 계산; 없으면 MRR 0

        for k in self.recall_at:                                                                            # 설정된 각 상위 k 범위의 재현율을 별도로 계산
            metrics[f"recall@{k}"] = len(set(ranked[:k]) & gold) / len(gold)                                # 앞 k개와 정답 집합의 교집합 비율
        return metrics                                                                                      # 한 문항에서 계산한 검색 지표 사전을 반환

    # ==============================================================
    # 정답 문서를 종류(문서 ID 의 ':' 앞부분)별로 나눠 하나라도 검색됐는지 확인
    # 예: OR(원산지결정기준), TG(관세율), CASE(품목분류사례), LAW(법령 근거), HS(품목번호)
    # 반환: {종류: 검색 여부} (정답이 없으면 빈 dict)
    # ==============================================================
    @staticmethod
    def hit_by_kind(ranked_ids: Sequence[str], gold_ids: Sequence[str]) -> dict[str, bool]:
        """문서 ID의 첫 콜론 앞 유형별로 정답 중 하나라도 순위에 등장했는지 반환한다."""
        ranked = set(map(str, ranked_ids))                                                                  # 순위 목록을 집합으로 바꿔 ID 포함 여부를 빠르게 확인
        result: dict[str, bool] = {}                                                                        # 문서 ID 유형별 정답 검색 여부를 누적할 결과

        for doc_id in map(str, gold_ids):                                                                   # 정답 ID를 하나씩 유형으로 나눠 확인
            kind = doc_id.split(":", 1)[0] if ":" in doc_id else "기타"                                       # 콜론 앞 접두사를 유형으로, 구분자가 없으면 기타로 분류
            result[kind] = result.get(kind, False) or doc_id in ranked                                      # 같은 유형 정답 중 하나라도 검색됐으면 True 유지
        return result                                                                                       # 유형별 검색 성공 여부를 반환; 정답이 없으면 빈 dict

    # ==============================================================
    # 문항별 지표 행을 검색 방식별 평균으로 요약
    # ==============================================================
    def summarize(self, rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
        """검색 방식별로 None이 아닌 문항만 평균하고 평가 가능·불가 수를 함께 집계한다."""
        grouped: dict[str, list[Mapping[str, Any]]] = {}                                                    # 검색 방식 이름별 평가 행 목록을 모음

        for row in rows:                                                                                    # 입력 평가 행을 검색 방식별 그룹으로 분류
            grouped.setdefault(str(row["method"]), []).append(row)                                          # 그룹이 없으면 빈 목록을 만든 뒤 현재 문항을 추가
        summary = {}                                                                                        # 검색 방식별 평균과 계산 가능 건수를 담을 결과

        for method, group in grouped.items():                                                               # 방식별로 계산 가능한 문항만 평균에 반영
            evaluated = sum(row.get("hit_rate") is not None for row in group)                               # bool 합계로 Hit Rate가 None이 아닌 문항 수 계산
            averages = {"evaluated": evaluated, "not_evaluable": len(group) - evaluated}                    # 평가 가능·불가 문항 수를 함께 보존

            for name in ["hit_rate", "mrr", *(f"recall@{k}" for k in self.recall_at)]:                      # 기본 지표와 설정된 Recall 키를 순서대로 순회
                values = [row[name] for row in group if row.get(name) is not None]                          # 계산 가능한 값만 골라 평균의 분모에서 None 제외

                if values:                                                                                  # 모든 문항이 계산 불가인 지표는 평균을 만들지 않음
                    averages[name] = sum(values) / len(values)                                              # 해당 방식에서 계산 가능한 문항만 산술 평균
            summary[method] = averages                                                                      # 계산한 평균과 문항 수를 방식 이름에 연결
        return summary                                                                                      # 모든 검색 방식의 요약 결과 반환


# ==============================================================
# 답변의 [문서 ID] 인용이 검색 결과에 있는지 검사 (문장 내용의 사실 여부는 확인하지 않음)
# 무역 문서 ID 는 "OR:R_KORUS_330499_1", "CASE:..." 처럼 ':' 와 '.' 을 포함할 수 있다.
# ==============================================================
class CitationValidator:
    """답변의 문서 ID 표기가 실제 전달된 검색 문서 ID에 포함되는지만 검사한다."""

    CITATION_PATTERN: ClassVar[re.Pattern[str]] = re.compile(r"\[([A-Za-z0-9_:.\-]+)\]")

    # ==============================================================
    # 답변에서 인용 ID를 뽑아 검색 결과 ID와 비교
    # ==============================================================
    def validate(self, answer: str, retrieved_ids: Sequence[str]) -> dict[str, Any]:
        """인용 ID 목록, 검색되지 않은 ID, 인용 존재 여부와 인용 수를 반환한다.

        이 검사는 출처 문장이 실제 주장을 뒷받침하는지, 법적 근거가 옳은지 판정하지 않는다.
        답변에 인용이 하나도 없으면 all_citations_retrieved도 False로 반환한다.
        """
        cited = self.CITATION_PATTERN.findall(answer)                                                       # 정규식에 맞는 대괄호 문서 ID를 답변에서 추출
        retrieved = set(map(str, retrieved_ids))                                                            # 검색 결과 ID를 문자열 집합으로 바꿔 포함 여부 비교
        return {                                                                                            # 인용 추출·검색 여부·개수를 묶어 반환하며 인용 내용의 사실성은 판정하지 않음
            "cited_ids": cited,                                                                             # 답변에서 발견한 인용 ID 목록
            "not_retrieved_ids": sorted(set(cited) - retrieved),                                            # 집합 차집합으로 검색되지 않은 ID만 정렬해 반환
            "all_citations_retrieved": bool(cited) and set(cited) <= retrieved,                             # 인용이 있고 모두 검색 집합의 부분집합인지 확인
            "citation_count": len(cited),                                                                   # 중복 인용을 포함한 답변 내 인용 표기 수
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
    """레코드를 RAGAS metric 입력으로 변환하고 호출자가 요청한 지표만 비동기 계산한다.

    이 구현은 설치 잠금 버전 RAGAS 0.4.4의 collections metric과 `ascore()`를 사용한다.
    기본 지표는 Answer Relevancy, Faithfulness, Answer Correctness, Context Recall이며
    Context Precision은 설정으로 추가한다. 전체 지표를 자동 실행하거나 결과 범위를 재조정하지 않는다.
    """

    # region RAGAS 0.4.4 collections 구현과 현재 입력·점수 의미
    # Answer Relevancy(question,response): 응답이 질문에 맞는 정도. 구현 기본 설정의 관련성 점수(0~1).
    # Faithfulness(question,response,contexts): 응답 주장이 검색 문맥으로 뒷받침되는 정도(0~1).
    # Answer Correctness(question,response,reference): 기준 답변과 사실·의미가 맞는 정도(기본 조합 점수 0~1).
    # Context Recall(question,contexts,reference): 기준 답변의 사실이 검색 문맥에 포함되는 정도(0~1).
    # Context Precision(question,contexts,reference): 순위가 높은 검색 문맥이 질문·기준 정답에 유용한 정도(0~1).
    # 이 코드는 collections의 기본 설정을 그대로 사용하며 점수 계산식이나 metric 가중치를 직접 바꾸지 않는다.
    # runners/evaluate.py는 이 중 Faithfulness와 Answer Relevancy만 골라 실제 평가 경로에 전달한다.
    # endregion
    DEFAULT_NEEDS: ClassVar[dict[str, tuple[str, ...]]] = {
        "answer_relevancy": ("user_input", "response"),
        "faithfulness": ("user_input", "response", "retrieved_contexts"),
        "answer_correctness": ("user_input", "response", "reference"),
        "context_recall": ("user_input", "retrieved_contexts", "reference"),
    }
    CONTEXT_PRECISION_NEEDS: ClassVar[tuple[str, ...]] = ("user_input", "retrieved_contexts", "reference")

    metrics: dict[str, Any] | None                                                                          # 첫 평가 때 구성 (테스트에서는 주입)
    client: Any | None                                                                                      # 비동기 OpenAI client
    judge_model: str                                                                                        # OpenAI 를 골랐을 때의 채점 모델
    used_judge_model: str | None = None                                                                     # 직접 구성한 지표가 실제로 쓰는 채점 모델
    embedding_model: str                                                                                    # 임베딩 모델
    metric_needs: dict[str, tuple[str, ...]]                                                                # 지표별 필수 입력

    # ==============================================================
    # 외부 평가 설정과 선택 지표 목록을 초기화
    # ==============================================================
    def __init__(
        self,
        metrics: Mapping[str, Any] | None = None,
        *,
        client: Any | None = None,
        judge_model: str = "gpt-6-luna",
        embedding_model: str = "text-embedding-3-small",
        include_context_precision: bool = False,
    ) -> None:
        """기존 metric/client를 선택적으로 주입하고 각 metric의 입력 필드를 설정한다.

        include_context_precision은 기본 평가 집합에 precision을 추가하는 명시 선택이다.
        여기서 SDK 객체를 자동 생성하거나 API를 호출하지 않는다.
        """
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
        """요청된 이름에 대응하는 RAGAS metric 객체를 만들고 동일 인스턴스에 보관한다.

        호출자가 metrics를 주입했다면 이를 반환한다. 아니면 비동기 OpenAI client, judge LLM,
        임베딩 객체를 구성한다. Answer Relevancy와 Answer Correctness는 임베딩을 사용하고,
        나머지 구현 metric은 judge LLM을 사용한다. 이 메서드 호출은 외부 평가 준비 단계다.
        """
        if self.metrics is not None:
            return self.metrics
        from openai import AsyncOpenAI
        from ragas.embeddings.base import embedding_factory
        from ragas.llms import llm_factory                                                                  # OpenAI 채점 LLM
        from ragas.metrics.collections import (
            AnswerCorrectness, AnswerRelevancy, ContextPrecision, ContextRecall, Faithfulness,
        )

        if self.client is None:
            self.client = AsyncOpenAI(max_retries=0)
        # 채점 LLM 은 TRADE_JUDGE_LLM 으로 고름: local(기본, HYEMI_*·Mode.JSON_SCHEMA·추론 끔) 또는 openai. 임베딩은 항상 OpenAI
        from ..judge_llm import create_local_judge, judge_backend, judge_info                                # 채점 LLM 선택·생성

        if judge_backend() == "openai":
            judge = llm_factory(self.judge_model, client=self.client, max_tokens=4096, max_retries=0)
        else:
            judge = create_local_judge()                                                                    # 모든 지표가 함께 쓰는 로컬 채점 LLM
        self.used_judge_model = judge_info(self.judge_model)[1]                                             # 결과 행에 남길 모델 이름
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
        """각 레코드에서 RAGAS 필드를 만들고 입력이 갖춰진 metric만 순서대로 평가한다.

        user_input은 question, response는 answer, reference는 기준 답변, retrieved_contexts는
        retrieved 문서 본문에서 가져온다. 지표가 요구하는 문자열이나 문맥이 비면 API를 부르지
        않고 None을 둔다. metric 계산 예외는 잡지 않고 호출자에게 전달하며, 점수는 0~1 척도의
        score.value를 별도 변환 없이 기록한다. callback은 각 점수 직후 호출된다.
        """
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

            if self.used_judge_model:                                                                       # 주입한 지표는 모델을 알 수 없어 넣지 않음
                row["judge_model"] = self.used_judge_model
            results.append(row)
        return results


# ==============================================================
# DeepEval 입력 케이스로 변환 (metric 은 실행하지 않음, 선택 의존성)
# ==============================================================
def build_deepeval_cases(records: Sequence[Mapping[str, Any]]) -> list[Any]:
    """답변 레코드를 DeepEval LLMTestCase 입력 객체로 변환하되 평가 metric은 실행하지 않는다."""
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
