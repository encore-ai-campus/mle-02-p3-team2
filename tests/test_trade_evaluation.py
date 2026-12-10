"""무역 평가 모듈 검증. RAGAS·Judge 는 외부 API 대신 Mock 을 주입한다 (실제 평가 품질을 뜻하지 않음)."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from trade_compliance_assistant_postgresql.evaluation import (
    CitationValidator, EvaluationConfig, EvaluationController, LlmJudgeEvaluator, PairwisePick,
    RagasEvaluator, RetrievalEvaluator, select_criteria,
)
from trade_compliance_assistant_postgresql.evaluation import judge_service


class _MockMetric:
    async def ascore(self, **_):
        return SimpleNamespace(value=0.5)


class _MockJudge:
    """요청한 스키마의 필드를 채워 돌려주고 프롬프트를 보관한다."""

    def __init__(self, winner="tie"):
        self.winner, self.prompts = winner, []

    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, prompt):
        self.prompts.append(prompt)
        if self.schema is PairwisePick:
            return PairwisePick(reason="mock", winner=self.winner)
        return self.schema(**{name: ("mock" if name.startswith("reason_") else 4) for name in self.schema.model_fields})


def _record(pipeline="simple", **changes):
    record = {
        "sample_id": "T001", "pipeline": pipeline, "question": "HS 330499 의 한-미 FTA 원산지 기준은?",
        "reference": "CTH", "gold": ["OR:R1", "CASE:C1"], "question_types": ["origin"],
        "rankings": {"Vector": ["HS:330499", "OR:R1"]},
        "retrieved": [{"id": "OR:R1", "text": "세번변경기준 CTH"}], "answer": "CTH 입니다 [OR:R1]",
    }
    record.update(changes)
    return record


def test_retrieval_distinguishes_not_evaluable_from_zero():
    evaluator = RetrievalEvaluator()
    assert evaluator.evaluate(["a"], []) == dict.fromkeys(["hit_rate", "mrr", "recall@1", "recall@3", "recall@5", "recall@10"])
    assert evaluator.evaluate([], ["a"])["recall@3"] == 0.0
    rows = [{"method": "m", **evaluator.evaluate(["b", "a"], ["a"])}, {"method": "m", **evaluator.evaluate(["b"], [])}]
    summary = evaluator.summarize(rows)["m"]
    assert summary["recall@3"] == 1.0 and summary["mrr"] == 0.5
    assert (summary["evaluated"], summary["not_evaluable"]) == (1, 1)
    assert evaluator.hit_by_kind(["OR:R1"], ["OR:R1", "CASE:C1"]) == {"OR": True, "CASE": False}


def test_citation_accepts_trade_document_ids():
    result = CitationValidator().validate("근거 [OR:R_KORUS_330499_1], [CASE:없음] [CASE:9]", ["OR:R_KORUS_330499_1"])
    assert result["cited_ids"] == ["OR:R_KORUS_330499_1", "CASE:9"]
    assert result["not_retrieved_ids"] == ["CASE:9"] and not result["all_citations_retrieved"]


def test_criteria_follow_question_type_and_prompt_is_trade_specific():
    assert select_criteria(_record(question_types=None)) == ["groundedness", "relevance", "completeness"]
    assert select_criteria(_record())[0] == "origin_rule"
    assert "tariff_fta" not in select_criteria(_record())
    assert "uncertainty" in select_criteria(_record(answerable=False))
    with pytest.raises(ValueError):
        select_criteria(_record(question_types=["steam"]))
    judge = _MockJudge()
    score = LlmJudgeEvaluator(judge).score_rubric(_record())
    assert set(score["scores"]) == set(score["reasons"]) == set(score["applied"])
    assert "원산지" in judge.prompts[0] and "tariff_fta" not in judge.prompts[0] and "Steam" not in judge.prompts[0]
    assert "Steam" not in judge_service.JUDGE_RULE


def test_controller_without_api_handles_missing_values(tmp_path):
    records = [_record(gold=[]), _record(sample_id="T002", rankings=None, answer=None)]
    result = asyncio.run(EvaluationController(EvaluationConfig()).run_evaluation(records, tmp_path / "run"))
    assert result["missing_rankings"] == ["T002"]
    assert result["retrieval_summary"]["simple:Vector"] == {"evaluated": 0, "not_evaluable": 1}
    assert result["answers"][1]["citations"] is None
    assert "NaN" not in (tmp_path / "run" / "retrieval_metrics.jsonl").read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        asyncio.run(EvaluationController(EvaluationConfig()).run_evaluation(records, tmp_path / "run"))


def test_mock_ragas_and_judge_and_pipeline_comparison(tmp_path):
    ragas = RagasEvaluator(metrics={name: _MockMetric() for name in RagasEvaluator.DEFAULT_NEEDS})
    controller = EvaluationController(EvaluationConfig(), ragas_evaluator=ragas,
                                      judge_evaluator=LlmJudgeEvaluator(_MockJudge()))
    records = [_record(), _record("simple_graph", reference="", graph={"paths": []})]
    result = asyncio.run(controller.run_evaluation(records, tmp_path / "run", include_ragas=True, include_judge=True))
    assert result["ragas"][0]["context_recall"] == 0.5
    assert result["ragas"][1]["context_recall"] is None and result["ragas"][1]["faithfulness"] == 0.5
    assert result["judge"][0]["rubric"]["mean_score"] == 4
    saved = (tmp_path / "run" / "answers.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(saved[1])["graph"] == {"paths": []}

    judge = LlmJudgeEvaluator(_MockJudge(winner="1"))
    compared = judge.compare_pipelines([_record()], [_record("simple_graph")])
    assert compared["rows"][0]["final_winner"] == "불일치" and compared["first_position_rate"] == 1.0
    with pytest.raises(ValueError):
        judge.compare_pipelines([_record()], [_record("simple_graph", question="다른 질문")])


def test_paid_options_are_rejected_before_creating_output(tmp_path):
    with pytest.raises(ValueError, match="RagasEvaluator"):
        asyncio.run(EvaluationController(EvaluationConfig()).run_evaluation([_record()], tmp_path / "x", include_ragas=True))
    assert not (tmp_path / "x").exists()
