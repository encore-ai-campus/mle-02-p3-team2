"""끝난 평가 결과를 MLflow 에 등록하는 도구의 계산 부분. 저장소에 있는 실제 결과 파일로 확인합니다 (서버·모델 호출 없음)."""

import pytest

from trade_compliance_assistant.evaluation.runners import mlflow_import as tool


@pytest.fixture(scope="module")
def records():
    return [record for reader in tool.READERS if reader is not tool.tree_loads for record in reader()]


def test_paths_and_personal_details_are_masked():
    text = tool.mask(r"파일 C:\Users\someone\a.csv, C:/Users/someone/b.csv, 메일 a.b@example.com, 주소 203.0.113.7:5000, 전화 010-0000-0000")
    assert "someone" not in text and "example.com" not in text and "203.0" not in text and "0000" not in text
    assert tool.mask("HS 9617.00-1000, 정답 3924.90") == "HS 9617.00-1000, 정답 3924.90"


def test_empty_and_missing_values_are_not_zero():
    assert tool.value_of("3/10 (30%)") == 0.3 and tool.value_of("0/0") is None and tool.value_of("-") is None
    assert tool.share([{"ok": ""}, {"ok": "True"}, {"ok": "False"}], "ok") == {"ok": 0.5}


def test_only_rounds_with_the_same_questions_are_compared(records):
    group = lambda record: f"{record.kind}-{tool.digest(record.same)}"
    tuning = {group(record) for record in records if record.kind == "tree_consult" and record.params["group"] == "조정용"}
    other = {group(record) for record in records if record.kind == "tree_consult" and record.params["group"] != "조정용"}
    local = {group(record) for record in records if record.kind == "intent" and record.params["answer_llm"] == "local"}
    paid = {group(record) for record in records if record.kind == "intent" and record.params["answer_llm"] == "openai"}
    assert len(tuning) == 1 and not tuning & other and not local & paid


def test_known_scores_and_unique_keys(records):
    found = {record.key: record for record in records}
    assert len(found) == len(records)
    assert found["20261225_의도분류_변경후150_simple_project_graph_openai|simple_project_graph"].metrics["intent_accuracy"] == pytest.approx(289 / 300)
    assert found["20261225_트리_9차_simple_project_graph|조정용"].metrics["reask_hs4_hit"] == pytest.approx(0.6)
    assert found["20261225_안전검사_모델비교_1번째|로컬 LLM"].tags["valid"] == "false"
