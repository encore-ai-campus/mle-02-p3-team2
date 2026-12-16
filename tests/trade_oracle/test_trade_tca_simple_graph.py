"""simple_graph: Graph Agent 선택, 고정 Cypher 4종, 데이터 사용 정책, Neo4j 장애, simple 과의 동일성.

LLM·임베딩 응답만 모의다 (사용자 승인, 2026-12-16). Oracle 과 Neo4j 는 실제이며 읽기만 한다.
실행: TRADE_TCA_INTEGRATION=1 TRADE_NEO4J_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_tca_simple_graph.py -q
"""

import json
import os
import re
from pathlib import Path

import httpx2
import pytest
from openai import OpenAI
from simple_project_mocks import MockLLM

from trade_compliance_assistant.simple import trade_controller as simple_controller
from trade_compliance_assistant.simple_graph import trade_graph_controller as controller
from trade_compliance_assistant.simple_graph import trade_planner_service as planner
from trade_compliance_assistant.simple_graph.data_usage_service import DataUsagePolicy
from trade_compliance_assistant.simple_graph.question_analysis_service import QuestionAnalysis
from trade_compliance_assistant.simple_graph.trade_graph_repository import TradeGraphRepository

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_graph")
needs_db = pytest.mark.skipif(
    os.environ.get("TRADE_TCA_INTEGRATION") != "1" or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
    reason="TRADE_TCA_INTEGRATION=1 과 TRADE_NEO4J_INTEGRATION=1 일 때만 실제 Oracle·Neo4j 를 조회")
GOODS = {"goods": "CPU 와 냉각팬 세트", "components": ["CPU", "냉각팬"], "search_query": "CPU 냉각팬 소매 세트 프로세서",
         "topics": ["classification"]}
TARIFF = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}
HIERARCHY = {"hs_codes": ["847330"], "topics": ["classification"], "search_query": "컴퓨터 부분품"}
# (질문, 분석, 기대 탐색)
TRAVERSALS = [
    ("연번 473 결정이 나중에 재변경 됐는지 알려줘", GOODS, "reclassification"),
    ("연번 57 과 같은 번호로 결정된 다른 사례가 있나요?", GOODS, "same_hs6"),
    ("해석에 관한 통칙 제1호를 인용한 결정 사례를 알려줘", GOODS | {"topics": ["rule", "classification"]}, "same_rule"),
    ("847330 하위 번호로 결정된 사례는?", HIERARCHY, "hs_hierarchy"),
]


def install(monkeypatch, module) -> MockLLM:
    repository = module.create_resources()[0]
    llm = MockLLM([0.01] * 1536)
    client = OpenAI(api_key="mock-key", max_retries=0,
                    http_client=httpx2.Client(transport=httpx2.MockTransport(llm.handle)))
    monkeypatch.setattr(module, "shared_resources", lambda: (repository, client))
    return llm


@pytest.fixture
def mock(monkeypatch, tmp_path):
    monkeypatch.setattr(controller, "LOG_DIR", tmp_path)                # 추적 기록은 임시 폴더에
    return install(monkeypatch, controller)


def ask(mock, analysis: dict, question: str) -> tuple[dict, list[str]]:
    mock.analysis = analysis
    result = controller.answer_trade_graph_question(question)
    return result, [entry["agent"] for entry in result["agent_log"]]


def test_graph_runs_only_for_relationship_questions():
    def plan(question, **analysis):
        return planner.make_plan(QuestionAnalysis(**analysis), 0, question)

    assert plan("립스틱은 어떻게 분류되나요?", topics=["classification"])["graph"] == []
    assert plan("화장품 관세율이 바뀌었나요?", topics=["tariff"], hs_codes=["330499"])["graph"] == []
    assert plan("이 물품의 주요 기능은?", topics=["classification"])["graph"] == []
    for question, analysis, name in TRAVERSALS:
        assert name in planner.graph_traversals(question, QuestionAnalysis(**analysis)), question


@needs_db
@pytest.mark.parametrize(("question", "analysis", "name"), TRAVERSALS, ids=[name for *_, name in TRAVERSALS])
def test_each_fixed_traversal_leads_to_oracle_evidence(mock, question, analysis, name):
    result, agents = ask(mock, analysis, question)
    step = next(step for step in result["graph"]["traversals"] if step["name"] == name)
    ids = {doc["id"] for doc in result["documents"]}
    assert "graph_agent" in agents and agents.index("graph_agent") < agents.index("answer_agent")
    assert step["paths"] and any(path["evidence_id"] for path in step["paths"])
    assert {path["evidence_id"] for path in step["paths"] if path["evidence_id"]} <= ids    # 근거는 Oracle 에서 읽은 것
    assert result["status"] == "ANSWERED" and set(result["cited_ids"]) <= ids and result["request_id"]
    prompt = mock.prompts["answer"][-1]
    assert "[결정 사이의 관계]" in prompt
    record = json.loads((controller.LOG_DIR / "trace.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert record["request_id"] == result["request_id"] and record["graph"]["traversals"] and record["agents"]


@needs_db
def test_reclassification_is_reported_as_a_candidate_not_a_confirmed_change(mock):
    result, _ = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")
    paths = result["graph"]["traversals"][0]["paths"]
    found = next(path for path in paths if path["entry_no"] == 660)
    assert found["confirmed"] is False and "확정된 법적 변경 이력이 아니다" in found["relation"]
    assert any("확정된 법적 변경 이력이 아닙니다" in notice for notice in result["notices"])


@needs_db
def test_tariff_question_does_not_touch_the_graph(mock, monkeypatch):
    monkeypatch.setattr(TradeGraphRepository, "select", lambda *args: pytest.fail("그래프를 조회했습니다"))
    result, agents = ask(mock, TARIFF, "330499 를 한국으로 수입하면 관세율은?")
    assert agents == ["planner", "data_agent", "answer_agent", "code_check"] and result["graph"] is None


# 실제 정책 행에서 그래프 허용만 끈다 (DB 는 바꾸지 않는다)
def without_graph(monkeypatch, kinds: set[str]) -> None:
    repository = controller.create_resources()[0]
    rows = repository.select("select_usage_policy")
    changed = [row | {"graph_allowed": 0} if row["data_kind_cd"] in kinds else row for row in rows]
    monkeypatch.setattr(repository, "load_policy", lambda: DataUsagePolicy(changed))


@needs_db
def test_sources_not_allowed_for_graph_are_not_traversed(mock, monkeypatch):
    without_graph(monkeypatch, {"CLSF_DECISION"})
    result, _ = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")
    assert result["graph"]["status"] == "RESTRICTED" and result["graph_documents"] == []


@needs_db
def test_restricted_rule_source_cannot_be_reached_through_a_path(mock, monkeypatch):
    without_graph(monkeypatch, {"RULE_DOC"})
    result, _ = ask(mock, TRAVERSALS[2][1], TRAVERSALS[2][0])
    step = result["graph"]["traversals"][0]
    assert step["name"] == "same_rule" and step["paths"] == []


@needs_db
def test_policy_failure_blocks_graph_search(mock, monkeypatch):
    repository = controller.create_resources()[0]

    def broken():
        raise RuntimeError("정책 조회 실패")

    monkeypatch.setattr(repository, "load_policy", broken)
    monkeypatch.setattr(TradeGraphRepository, "select", lambda *args: pytest.fail("그래프를 조회했습니다"))
    mock.analysis = GOODS

    with pytest.raises(RuntimeError):
        controller.answer_trade_graph_question("연번 473 결정이 나중에 재변경 됐는지 알려줘")


@needs_db
def test_neo4j_failure_answers_from_oracle_and_says_so(mock, monkeypatch):
    for key, value in (("URI", "bolt://127.0.0.1:1"), ("USERNAME", "neo4j"), ("PASSWORD", "unreachable"),
                       ("DATABASE", "neo4j")):
        monkeypatch.setenv(f"TRADE_NEO4J_{key}", value)                 # 실제 접속 실패를 만든다
    result, agents = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")
    assert result["graph"]["status"] == "FAILED" and result["graph_documents"] == []
    assert result["status"] == "ANSWERED" and "graph_agent" in agents
    assert any("그래프 탐색에 실패" in gap for gap in result["gaps"])


@needs_db
@pytest.mark.parametrize(("analysis", "question"), [
    (TARIFF, "330499 를 한국으로 수입하면 관세율은?"),
    (GOODS, "CPU 와 냉각팬 세트는 어떻게 분류되나요?"),
    (GOODS | {"importers": ["KOR"], "topics": ["classification", "tariff"]}, "CPU 와 냉각팬 세트의 번호와 관세율은?"),
])
def test_questions_without_relationships_behave_like_simple(mock, monkeypatch, analysis, question):
    result, agents = ask(mock, analysis, question)
    base = install(monkeypatch, simple_controller)
    base.analysis = analysis
    expected = simple_controller.TradeController().run(question)

    for key in ("status", "documents", "hs_candidates", "gaps", "restrictions", "notices", "answer"):
        assert result[key] == expected[key], key
    assert agents == [entry["agent"] for entry in expected["agent_log"]]
    assert mock.prompts["answer"] == base.prompts["answer"]


def test_package_uses_only_read_cypher_and_no_other_project():
    cypher = (PACKAGE / "trade_graph_repository.cypher").read_text(encoding="utf-8")
    code = "\n".join(line for line in cypher.splitlines() if not line.startswith("//"))
    assert not re.search(r"\b(CREATE|MERGE|DELETE|SET|REMOVE|DROP)\b", code, re.I)

    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"(from|import)\s+\S*(trade_compliance_assistant\.|\.\.)simple(_project\w*)?\b", text), path.name
        assert not any(word in text for word in ("nemoguardrails", "langfuse", "with_structured_output(cypher")), path.name
