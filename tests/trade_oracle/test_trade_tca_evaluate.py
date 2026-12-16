"""평가 도구(tools/evaluate.py)의 문항 읽기와 결과 변환 시험.

Mock 없이 확인한다. 문항은 실제 QUESTION_SET.json 을 읽고, 변환 시험의 근거는 실제 Oracle 검색·조회 결과로 만든다
(TRADE_TCA_INTEGRATION=1 일 때만, 읽기 전용). 유료 API 는 호출하지 않는다.
"""

import os

import pytest

from trade_compliance_assistant.tools.evaluate import (BudgetGuard, UsageMeter, call_plan, case_ranking,
                                                                          load_questions, summarize_checks, to_record)


def test_question_set_is_split_into_supported_and_unsupported():
    _, everything = load_questions()
    _, supported = load_questions("supported")
    _, unsupported = load_questions("unsupported")
    assert (len(everything), len(supported), len(unsupported)) == (40, 25, 15)
    assert [q["decision_entries"] for q in load_questions(ids=["A01"])[1]] == [[57]]


def test_plan_counts_calls_without_running():
    _, questions = load_questions()
    plan = call_plan(questions, ["simple"], ragas=True)
    held = sum(q["hold_expected"] == "YES" for q in questions)
    assert plan["app_llm_calls_max"] == 120 and plan["app_embedding_calls_max"] == 40
    assert plan["ragas_answers_max"] == 40 - held
    assert call_plan(questions, ["simple"], ragas=False)["ragas_llm_calls"] == 0


@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                    reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")
def test_record_is_built_from_real_search_results():
    from trade_compliance_assistant.simple.trade_controller import create_resources
    from trade_compliance_assistant.simple.trade_search_service import TradeSearchService

    repository = create_resources()[0]
    search = TradeSearchService(None, repository)
    question = load_questions(ids=["A01"])[1][0]
    chunks = {chunk["chunk_id"]: chunk for chunk in search.corpus.chunks}
    found = search.corpus.search_chunks(question["question"], "CLASSIFICATION_DECISION", 12)
    hits = [{**chunks[chunk_id], "group": "결정 사례", "final_rank": rank}
            for rank, chunk_id in enumerate(found, start=1)]
    ranking = case_ranking({"chunk_hits": hits})
    assert ranking and all(item.startswith("CASE:") for item in ranking)

    cases = search.case_documents(type("Entries", (), {"entry_numbers": [57]})(), hits)
    result = {"status": "SEARCH_ONLY", "documents": cases, "chunk_hits": hits, "hs_candidates": [],
              "restrictions": [], "gaps": []}
    record = to_record(question, "simple", result, 1.0)
    assert record["gold"] == ["CASE:57"] and record["rankings"]["Evidence"][0] == "CASE:57"
    assert record["checks"]["codes_in_evidence"] == 1.0 and record["checks"]["foreign_tariff_documents"] == 0
    assert "answer" not in record
    assert summarize_checks([record])["simple:supported"]["codes_in_evidence"] == (1.0, 1)


def test_budget_guard_stops_before_the_limit_is_passed():
    meter = UsageMeter()
    guard = BudgetGuard(meter, 0.01)
    guard.check()
    guard.add(0.02)

    with pytest.raises(SystemExit):
        guard.check()
