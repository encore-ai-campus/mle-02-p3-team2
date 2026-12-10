"""네 업무 패키지의 구조 약속: 공통 파일은 내용이 같고, 서로 import 하지 않는다. Supervisor 의 작업 순서."""

import re
from pathlib import Path

import pytest

from trade_compliance_assistant_postgresql.simple_project_graph.trade_supervisor_service import next_action

ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant_postgresql"
ALL = ("simple", "simple_graph", "simple_project", "simple_project_graph")
GRAPH = ("simple_graph", "simple_project_graph")
PROJECT = ("simple_project", "simple_project_graph")
SHARED = [
    *((name, ALL) for name in ("config.py", "trade_repository.py", "trade_repository.sql", "question_analysis_service.py",
                               "trade_search_service.py", "trade_answer_service.py", "result_view.py")),
    *((name, GRAPH) for name in ("trade_graph_repository.py", "trade_graph_repository.cypher",
                                 "trade_graph_search_service.py", "trade_graph_answer_service.py")),
    *((name, PROJECT) for name in ("tracing.py", "request_controller.py", "trade_guard_service.py",
                                   "trade_verification_service.py", "advanced_search_service.py",
                                   "trade_workflow_service.py", "guardrails_config/chat/config.yml",
                                   "guardrails_config/documents/config.yml")),
]


@pytest.mark.parametrize(("name", "packages"), SHARED, ids=[name for name, _ in SHARED])
def test_shared_files_are_identical(name, packages):
    contents = {(ROOT / package / name).read_bytes().replace(b"\r\n", b"\n") for package in packages}
    assert len(contents) == 1, f"{name} 의 내용이 패키지마다 다릅니다."


@pytest.mark.parametrize("package", ALL)
def test_business_packages_do_not_import_each_other(package):
    others = "|".join(other for other in ALL if other != package)
    pattern = re.compile(rf"^\s*(?:from|import)\s+(?:trade_compliance_assistant_postgresql\.|\.\.)(?:{others})\b", re.M)

    for path in (ROOT / package).glob("*.py"):
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_supervisor_runs_workers_in_order_and_redoes_cleared_work():
    state = {"question": "q", "search_only": False}
    assert next_action(state) == "search_worker"
    state["documents"] = [{"id": "HS:330499"}]
    assert next_action(state) == "graph_worker"
    state["graph_paths"] = []                                        # 경로가 없어도 한 번 실행했으면 끝난 작업이다
    assert next_action(state) == "answer_generation"
    state["answer"] = "답"
    assert next_action(state) == "verification"
    state["answer"] = None                                           # 검증이 답변만 다시 만들라고 한 경우
    assert next_action(state) == "answer_generation"
    assert next_action(state | {"status": "ANSWERED"}) == "finish"


def test_supervisor_stops_before_answer_in_search_only():
    assert next_action({"search_only": True, "documents": [], "graph_paths": []}) == "finish"
