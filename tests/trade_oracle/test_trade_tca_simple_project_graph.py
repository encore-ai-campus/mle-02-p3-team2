"""simple_project_graph Multi-Agent GraphRAG 검증. 실제 Oracle·Neo4j(읽기 전용) + 모의 LLM·Guardrails 판정.

TRADE_TCA_INTEGRATION=1 과 TRADE_NEO4J_INTEGRATION=1 일 때만 DB 시험을 실행한다. 유료 API 는 부르지 않는다.
모의 응답이므로 확인하는 것은 경로·State·정책·검사 규칙이며, 실제 모델의 답변 품질은 아니다.
"""

import json
import os
import re
from pathlib import Path

import pytest

from simple_project_mocks import MockLLM

from trade_compliance_assistant.simple_project_graph import (request_controller,
                                                                                trade_graph_controller,
                                                                                trade_graph_repository,
                                                                                trade_workflow_service)
from trade_compliance_assistant.simple_project_graph import trade_supervisor_service as supervisor
from trade_compliance_assistant.simple_project_graph.data_usage_service import CLSF_DECISION, GRAPH_PATH
from trade_compliance_assistant.simple_project_graph.question_analysis_service import QuestionAnalysis
from trade_compliance_assistant.simple_project_graph.trade_graph_controller import \
    answer_trade_graph_question
from trade_compliance_assistant.simple_project_graph.trade_guard_service import TradeGuardService
from trade_compliance_assistant.simple_project_graph.trade_planner_service import make_plan
from trade_compliance_assistant.simple_project_graph.trade_repository import TradeRepository
from trade_compliance_assistant.simple_project_graph.trade_verification_service import (
    check_candidate_history)

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project_graph")
needs_db = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1"
                              or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
                              reason="TRADE_TCA_INTEGRATION=1, TRADE_NEO4J_INTEGRATION=1 일 때만 실제 DB 를 조회")

RECLASS = {"goods": "", "components": [], "search_query": "품목분류 변경 결정", "topics": ["classification"],
           "entry_numbers": [473]}
RECLASS_Q = "연번 473 결정은 이후에 재변경된 이력이 있나요?"
SAME = {"goods": "", "components": [], "search_query": "같은 번호 결정", "topics": ["classification"],
        "entry_numbers": [473]}
RULE = {"goods": "", "components": [], "search_query": "통칙 제3호 나목 결정", "topics": ["classification"]}
HIERARCHY = {"goods": "", "components": [], "hs_codes": ["8414"], "topics": ["classification"],
             "search_query": "공기 펌프 팬"}
GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱",
         "topics": ["classification"]}
TARIFF = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}
AGENTS = ["planner", "retrieval_agent", "graph_agent", "data_agent", "answer_agent", "verification_agent"]


class GraphMock(MockLLM):
    """simple_project 시험의 모의 응답을 이 패키지에 연결한다."""

    def install(self, monkeypatch) -> None:
        from openai import OpenAI
        import httpx2

        def client(**options):
            return OpenAI(api_key="mock-key", http_client=httpx2.Client(transport=httpx2.MockTransport(self.handle)),
                          **options)

        def run_rails(guard, config_name, messages, rail_type):
            self.calls.append(f"guard:{config_name}:{rail_type.value}")
            return self.rails.get((config_name, rail_type.value))

        monkeypatch.setattr(request_controller, "OpenAI", client)
        monkeypatch.setattr(TradeGuardService, "run_rails", run_rails)


@pytest.fixture
def llm(stored_vector, monkeypatch, tmp_path):
    mock = GraphMock(stored_vector)
    mock.install(monkeypatch)
    monkeypatch.setattr(trade_graph_controller, "LOG_DIR", tmp_path)
    mock.trace_file = tmp_path / "trace.jsonl"
    return mock


def ask(mock, question: str, analysis: dict, **options) -> dict:
    mock.analysis = analysis
    return answer_trade_graph_question(question, **options)


def agents(result: dict) -> list[str]:
    return [item["agent"] for item in result["agent_log"]]


def paths(result: dict) -> list[dict]:
    return [path for step in (result["graph"] or {}).get("traversals", []) for path in step["paths"]]


# ==============================================================
# DB 없이 확인
# ==============================================================
def test_graph_is_planned_only_for_relationship_questions():
    assert make_plan(RECLASS_Q, QuestionAnalysis(**RECLASS), False)["graph"] == ["reclassification"]
    assert make_plan("립스틱은 어떤 HS 코드인가요?", QuestionAnalysis(**GOODS), False)["graph"] == []
    assert make_plan("관세율이 바뀌었나요?", QuestionAnalysis(**TARIFF), False)["graph"] == []


def test_candidate_history_must_stay_a_candidate():
    graph = {"traversals": [{"paths": [{"entry_no": 660, "confirmed": False, "evidence_id": "CASE:660"}]}]}
    assert check_candidate_history("연번 660 은 이후 재변경되었습니다. [CASE:660]", graph)
    assert check_candidate_history("[CASE:660] 결정이 관련 있습니다.", graph)              # 후보라고 밝히지 않음
    assert check_candidate_history("연번 660 은 재변경 후보이며 확정 이력이 아닙니다. [CASE:660]", graph) == []
    assert check_candidate_history("다른 결정만 안내합니다. [CASE:1]", graph) == []
    assert check_candidate_history("연번 660 은 변경되었습니다.", None) == []


def test_restricted_graph_is_not_searched_again():
    state = {"verification": {"verdict": "insufficient", "problems": []}, "graph": {"status": "RESTRICTED"}}
    update = supervisor.after_verification(state)
    assert (update["next_agent"], update["withheld_reason"]) == ("finish", "policy_restricted")


def test_every_declared_agent_state_exists_in_the_graph_state():
    keys = set(trade_workflow_service.TradeState.__annotations__)

    for name, (reads, writes) in trade_workflow_service.AGENT_STATE.items():
        assert set(reads) | set(writes) <= keys, name


def test_cypher_is_read_only_and_no_other_trade_package_is_imported():
    cypher = (PACKAGE / "trade_graph_repository.cypher").read_text(encoding="utf-8")
    assert not re.search(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP)\b", cypher)

    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"trade_compliance_assistant\.(simple\.|simple_graph|simple_project\.)", text), path.name


# ==============================================================
# 실제 Oracle·Neo4j
# ==============================================================
@needs_db
@pytest.mark.parametrize(("name", "question", "analysis"), [
    ("reclassification", RECLASS_Q, RECLASS),
    ("same_hs6", "연번 473 과 같은 HS 코드로 결정한 다른 사례는?", SAME),
    ("same_rule", "통칙 제3호 나목을 적용한 다른 결정 사례가 있나요?", RULE),
    ("hs_hierarchy", "8414 호에 속하는 하위 번호로 결정한 사례는?", HIERARCHY),
])
def test_multi_hop_traversal_reaches_oracle_evidence_and_verification(llm, name, question, analysis):
    result = ask(llm, question, analysis)
    assert result["status"] == "ANSWERED", (result.get("withheld_reason"), result["verification_history"])
    assert "graph_agent" in agents(result) and result["graph"]["status"] == "DONE"
    assert name in [step["name"] for step in result["graph"]["traversals"]]
    used = {path["evidence_id"] for path in paths(result) if path["evidence_id"]}
    assert used and used <= {doc["id"] for doc in result["documents"]}
    answered, verified = llm.prompts["answer"][0], llm.prompts["Verdict"][0]
    assert "[결정 사이의 관계]" in answered and "(경로:" in answered and verified.startswith(answered)
    record = json.loads(llm.trace_file.read_text(encoding="utf-8").splitlines()[-1])
    assert record["request_id"] == result["request_id"] and record["graph"]["traversals"]
    assert record["verifications"][-1]["verdict"] == "supported" and record["cited_ids"]


@needs_db
def test_question_without_relationship_does_not_run_the_graph(llm):
    result = ask(llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert result["status"] == "ANSWERED" and result["graph"] is None
    assert agents(result) == [name for name in AGENTS if name != "graph_agent"]


@needs_db
def test_candidate_written_as_confirmed_history_is_regenerated(llm):
    def candidate(content: str) -> str:
        return re.search(r"^- \[(CASE:\d+)\] [^\n]*재변경 후보", content, re.M).group(1)

    llm.answers = [lambda content: f"이후 재변경되었습니다. [{candidate(content)}]",
                   lambda content: f"재변경 후보일 뿐이며 확정 이력이 아닙니다. [{candidate(content)}]"]
    result = ask(llm, RECLASS_Q, RECLASS)
    assert result["status"] == "ANSWERED" and result["recovery"] == "regenerate"
    assert [item["verdict"] for item in result["verification_history"]] == ["unsupported", "supported"]
    assert agents(result).count("graph_agent") == 1                       # 그래프는 다시 탐색하지 않는다
    assert any("확정된 법적 변경 이력이 아닙니다" in notice for notice in result["notices"])


@needs_db
def test_insufficient_evidence_searches_the_graph_again_once(llm):
    llm.verdicts = ["insufficient", "supported"]
    result = ask(llm, "연번 473 과 같은 HS 코드로 결정한 다른 사례는?", SAME)
    assert result["status"] == "ANSWERED" and result["recovery"] == "research"
    assert agents(result).count("graph_agent") == 2 and result["verification"]["attempts"] == 2


@needs_db
@pytest.mark.parametrize("disallowed", [CLSF_DECISION])
def test_graph_disallowed_by_policy_is_not_queried_or_retried(llm, monkeypatch, disallowed):
    real = TradeRepository.load_policy

    def load_policy(repository):
        policy = real(repository)
        allowed = policy.allowed
        policy.allowed = lambda kind, *route: [] if kind == disallowed and GRAPH_PATH in route else allowed(kind, *route)
        return policy

    def no_query(*args):
        raise AssertionError("정책이 막은 그래프를 조회했습니다.")

    monkeypatch.setattr(TradeRepository, "load_policy", load_policy)
    monkeypatch.setattr(trade_graph_repository.TradeGraphRepository, "select", no_query)
    llm.verdicts = ["insufficient"]
    result = ask(llm, RECLASS_Q, RECLASS)
    assert result["graph"]["status"] == "RESTRICTED" and result["recovery"] is None
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "policy_restricted")
    assert agents(result).count("graph_agent") == 1


@needs_db
def test_unreachable_neo4j_answers_from_oracle_and_says_so(llm, monkeypatch):
    monkeypatch.setenv("TRADE_NEO4J_URI", "bolt://127.0.0.1:1")
    monkeypatch.setenv("TRADE_NEO4J_USERNAME", "none")
    monkeypatch.setenv("TRADE_NEO4J_PASSWORD", "none")
    monkeypatch.setenv("TRADE_NEO4J_DATABASE", "neo4j")
    result = ask(llm, RECLASS_Q, RECLASS)
    assert result["graph"]["status"] == "FAILED" and result["status"] == "ANSWERED"
    assert any("그래프 탐색에 실패" in gap for gap in result["gaps"])


@needs_db
@pytest.mark.parametrize(("rail_key", "rail", "reason"), [
    (("chat", "input"), "self check input", "unsafe_input"),
    (("documents", "input"), "self check input", "unsafe_document"),
    (("chat", "output"), "self check output", "unsafe_output"),
])
def test_guardrails_block_and_hide_the_graph(llm, rail_key, rail, reason):
    llm.rails[rail_key] = rail
    result = ask(llm, RECLASS_Q, RECLASS)
    assert (result["status"], result["blocked_reason"]) == ("BLOCKED", reason)
    assert result["documents"] == [] and result["graph"] is None


@needs_db
def test_langfuse_metadata_has_graph_steps_without_source_text(llm, monkeypatch):
    recorded = []

    class Recorder:

        def update_current_span(self, **info):
            recorded.append(info.get("metadata", {}))

    for module in (trade_workflow_service, trade_graph_controller, trade_graph_repository):
        monkeypatch.setattr(module, "get_client", Recorder)
    result = ask(llm, RECLASS_Q, RECLASS)
    graph = next(item for item in recorded if item.get("agent") == "graph_agent")
    assert graph["graph_status"] == "DONE" and graph["paths"] and graph["document_ids"]
    assert {"traversal": "reclassification"} in recorded
    sent = json.dumps(recorded, ensure_ascii=False)
    assert not any(path["relation"] in sent for path in paths(result))
    assert not any(doc["text"][:80] in sent for doc in result["documents"])


def render_page(result: dict) -> None:
    from trade_compliance_assistant.simple_project_graph.result_view import render_result

    render_result(result | {"question": "시험 질문", "seconds": 1.0})


@needs_db
def test_screen_shows_the_graph_paths(llm):
    from streamlit.testing.v1 import AppTest

    page = AppTest.from_function(render_page, args=(ask(llm, RECLASS_Q, RECLASS),), default_timeout=60).run()
    assert not page.exception, page.exception
    assert "결정 사이의 관계 (그래프 탐색)" in [item.value for item in page.subheader]
