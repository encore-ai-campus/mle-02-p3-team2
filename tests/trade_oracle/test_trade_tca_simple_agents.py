"""simple 의 경량 Multi-Agent: 질문 유형별 Agent 경로, 코드 검사, 답변 제한.

LLM·임베딩 응답만 모의다 (사용자 승인, 2026-12-16). LangGraph·Agent·SQL 은 실제 코드이며 Oracle 은 읽기 전용이다.
"""

import os
from pathlib import Path

import httpx2
import pytest
from openai import OpenAI
from simple_project_mocks import MockLLM

from trade_compliance_assistant.simple import trade_controller, trade_supervisor_service

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant" / "simple")
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")
TARIFF = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}
GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱", "topics": ["classification"]}
MIXED = {"goods": "화장품", "components": ["화장품"], "importers": ["KOR"], "search_query": "기초 화장품",
         "topics": ["classification", "tariff"]}


@pytest.fixture
def mock(monkeypatch):
    repository = trade_controller.create_resources()[0]
    llm = MockLLM([0.01] * 1536)
    client = OpenAI(api_key="mock-key", max_retries=0,
                    http_client=httpx2.Client(transport=httpx2.MockTransport(llm.handle)))
    monkeypatch.setattr(trade_controller, "shared_resources", lambda: (repository, client))
    return llm


def ask(mock, analysis: dict, question: str) -> tuple[dict, list[str]]:
    mock.analysis = analysis
    result = trade_controller.TradeController().run(question)
    return result, [entry["agent"] for entry in result["agent_log"]]


@needs_oracle
@pytest.mark.parametrize(("analysis", "question", "path"), [
    (TARIFF, "330499 를 한국으로 수입하면 관세율은?", ["planner", "data_agent", "answer_agent", "code_check"]),
    (GOODS, "립스틱은 어떻게 분류되나요?", ["planner", "retrieval_agent", "answer_agent", "code_check"]),
    (MIXED, "화장품을 한국으로 수입하면 번호와 관세율은?",
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "code_check"]),
])
def test_only_the_agents_the_question_needs_run(mock, analysis, question, path):
    result, agents = ask(mock, analysis, question)
    assert agents == path and result["status"] == "ANSWERED"
    assert ("embedding" in mock.calls) == ("retrieval_agent" in path)
    assert mock.calls.count("answer") == 1 and "Verdict" not in mock.calls
    assert all(entry["reason"] and entry["conditions"] for entry in result["agent_log"])


@needs_oracle
def test_failed_code_check_withholds_without_searching_or_answering_again(mock):
    mock.answers = ["관세율은 77% 입니다. [TARIFF:KOR:330499]"]
    result, agents = ask(mock, TARIFF, "330499 를 한국으로 수입하면 관세율은?")
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "CHECK_FAILED")
    assert result["problems"] and "77%" not in result["answer"]
    assert agents == ["planner", "data_agent", "answer_agent", "code_check"] and mock.calls.count("answer") == 1


@needs_oracle
@pytest.mark.parametrize(("analysis", "question", "reason", "path"), [
    ({"in_scope": False}, "오늘 날씨 어때?", "OUT_OF_SCOPE", ["planner"]),
    (TARIFF | {"importers": ["VNM"]}, "330499 를 베트남에 수출하면 관세율은?", "POLICY_RESTRICTED", ["planner", "data_agent"]),
    (TARIFF, "2025-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?", "NO_EVIDENCE", ["planner", "data_agent"]),
])
def test_no_answer_is_generated_without_usable_evidence(mock, analysis, question, reason, path):
    result, agents = ask(mock, analysis, question)
    assert (result["status"], result["withheld_reason"], agents) == ("WITHHELD", reason, path)
    assert mock.calls == ["QuestionAnalysis"] and result["documents"] == [] and result["answer"]


def test_supervisor_never_repeats_a_step_after_the_check():
    state = {"search_only": False, "analysis": {"in_scope": True}, "plan": {"search": True, "tariff": False},
             "evidence": [{"id": "CASE:1"}], "answer": "답", "status": "WITHHELD"}
    assert trade_supervisor_service.decide(state)["next_agent"] == "finish"


def test_project_only_features_are_not_in_simple():
    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not any(word in text for word in ("nemoguardrails", "langfuse", "VerificationService",
                                                 "simple_project")), path.name
