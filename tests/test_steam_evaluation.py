"""Steam 평가 모듈 검증. 외부 평가 API 는 Mock 이다."""

import ast
import asyncio
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from steam_game_recommender_postgresql.evaluation import (
    EvaluationConfig, EvaluationController, LlmJudgeEvaluator, PairwisePick, RagasEvaluator, SteamRubricScore,
)
from steam_game_recommender_postgresql.evaluation.record_adapter import to_record
from steam_game_recommender_postgresql.evaluation.simple_evaluation_service import (
    evaluate_retrieval, summarize_retrieval,
)

PACKAGE = Path(__file__).resolve().parents[1] / "src/steam_game_recommender_postgresql"
CASE = {"sample_id": "SG001", "type": "게임 정보", "question": "질문", "reference": "정답", "gold": ["G1"]}
GAMES = [{"id": "G1", "text": "본문1"}, {"id": "G2", "text": "본문2"}]


class _MockMetric:
    async def ascore(self, **_):
        return SimpleNamespace(value=0.5)


class _MockJudge:
    def with_structured_output(self, schema):
        self.schema = schema
        return self

    def invoke(self, _):
        if self.schema is PairwisePick:
            return PairwisePick(reason="mock", winner="tie")
        return SteamRubricScore(**{n: ("mock" if n.startswith("reason_") else 4) for n in SteamRubricScore.model_fields})


def _simple_result():
    return {"rankings": {"BM25": ["G2", "G1"]}, "ranked_games": GAMES, "reranking_skipped": False, "answer": "답 [G1]"}


def _graph_result():
    evidence = {"G1": [{"concept_name": "협동", "concept_type": "MECHANIC", "evidence_source": "tag", "evidence_text": "근거"}]}
    return {**_simple_result(), "rankings": {"Graph_Hybrid_RRF": ["G1"]}, "evidence": evidence}


def test_evaluation_does_not_import_implementations():
    for path in (PACKAGE / "evaluation").glob("*.py"):
        modules = [node.module or "" for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                   if isinstance(node, ast.ImportFrom)]
        assert not [m for m in modules if "simple_graph" in m or m.startswith(("simple.", "common", "steam_"))], path.name


def test_adapter_matches_controller_return_keys():
    """실제 Controller 소스가 돌려주는 키를 adapter 가 읽는 키와 대조한다 (DB·API 호출 없음)."""
    for relative in ("simple/game_controller.py", "simple_graph/game_graph_controller.py"):
        source = (PACKAGE / relative).read_text(encoding="utf-8")
        assert all(f'"{key}"' in source for key in ("rankings", "ranked_games", "reranking_skipped", "answer")), relative
    graph = to_record(_graph_result(), CASE, "simple_graph")
    assert "[개념 근거]" in graph["retrieved"][0]["text"] and graph["retrieved"][1]["text"] == "본문2"
    search_only = {k: v for k, v in _simple_result().items() if k != "answer"}
    assert to_record(search_only, CASE, "simple")["answer"] is None


def test_no_gold_is_not_evaluable_not_zero():
    assert set(evaluate_retrieval(["G1"], []).values()) == {None}
    summary = summarize_retrieval([{"method": "m", **evaluate_retrieval(["G1"], ["G1"])},
                                   {"method": "m", **evaluate_retrieval(["G1"], [])}])["m"]
    assert summary["recall@1"] == 1.0 and summary["not_evaluable"] == 1


def test_controller_mock_ragas_judge_and_comparison(tmp_path):
    records = [to_record(_simple_result(), CASE, "simple"), to_record(_graph_result(), CASE, "simple_graph")]
    judge = LlmJudgeEvaluator(_MockJudge())
    controller = EvaluationController(
        EvaluationConfig(),
        ragas_evaluator=RagasEvaluator(metrics={n: _MockMetric() for n in RagasEvaluator.DEFAULT_NEEDS}),
        judge_evaluator=judge,
    )
    result = asyncio.run(controller.run_evaluation(records, tmp_path / "run", include_ragas=True, include_judge=True))
    assert set(result["retrieval_summary"]) == {"simple:BM25", "simple_graph:Graph_Hybrid_RRF"}
    assert result["ragas"][0]["faithfulness"] == 0.5 and result["judge"][0]["rubric"]["mean_score"] == 4.0
    assert judge.compare_pipelines(records[:1], records[1:])[0]["final_winner"] == "tie"


def test_missing_rankings_and_answer(tmp_path):
    record = {"sample_id": "X", "question": "질문", "gold": ["G1"]}
    result = asyncio.run(EvaluationController(EvaluationConfig()).run_evaluation([record], tmp_path / "run"))
    assert result["missing_rankings"] == ["X"] and result["answers"][0]["citations"] is None


def test_integrated_analysis_without_rankings(tmp_path, monkeypatch, capsys):
    module = importlib.import_module("steam_game_recommender_postgresql.tools.improvement_loop.integrated_analysis")
    records = [{"sample_id": "A"}, {"sample_id": "B", "gold": [], "rankings": {"BM25": ["G1"]}, "answer": "[G1]",
                                    "retrieved": GAMES}]
    (tmp_path / "answers.jsonl").write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["integrated_analysis", "--run-dir", str(tmp_path)])
    module.main()
    output = capsys.readouterr().out
    assert "1건 ['A']" in output and "not_evaluable=1" in output and "nan" not in output.lower()


def test_search_loop_evaluator_imports():
    importlib.import_module("steam_game_recommender_postgresql.tools.improvement_loop.search.controller.evaluate")


@pytest.mark.parametrize("module_name", ["simple", "simple_graph"])
def test_screen_opens_without_golden_dataset(module_name, tmp_path, monkeypatch):
    repository = importlib.import_module(f"steam_game_recommender_postgresql.{module_name}.golden_dataset_repository")
    monkeypatch.setattr(repository, "GOLDEN_DATASET_PATH", tmp_path / "없는파일.jsonl")
    assert repository.load_golden_questions() == {}
    assert len(repository.load_search_scope_game_ids()) == 200  # manifest 는 저장소에 포함
