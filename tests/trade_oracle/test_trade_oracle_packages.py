"""Oracle 판 업무 패키지의 구조 약속: 서로 import 하지 않고, TC_ 모델을 쓰는 세 패키지의 공통 파일은 내용이 같다.

simple 은 TCA_ 모델로 다시 개발해 파일을 공유하지 않는다 (test_trade_tca_simple.py 에서 검증).
Supervisor 의 작업 순서도 확인한다.
"""

import re
from decimal import Decimal
from datetime import date, datetime
from pathlib import Path

import pytest

from trade_compliance_assistant.data_pipeline.apply_ddl import DDL_PATH, statements
from trade_compliance_assistant.simple_project.trade_repository import python_value
from trade_compliance_assistant.simple_project_graph.trade_supervisor_service import next_action

ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
ALL = ("simple", "simple_graph", "simple_project", "simple_project_graph")
TC_MODEL = ("simple_graph", "simple_project", "simple_project_graph")   # 같은 TC_ 구현을 공유하는 패키지
GRAPH = ("simple_graph", "simple_project_graph")
PROJECT = ("simple_project", "simple_project_graph")
SHARED = [
    *((name, TC_MODEL) for name in ("config.py","trade_repository.py", "trade_repository.sql", "question_analysis_service.py",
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
    pattern = re.compile(rf"^\s*(?:from|import)\s+(?:trade_compliance_assistant\.|\.\.)(?:{others})\b", re.M)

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


def test_does_not_import_postgresql_implementation():

    for path in ROOT.rglob("*.py"):
        assert "trade_compliance_assistant_postgresql" not in re.sub(
            r"\"data\" / \"trade_compliance_assistant_postgresql\"", "", path.read_text(encoding="utf-8")), path.name


def test_ddl_only_creates_objects_in_the_trade_schema():
    found = statements(DDL_PATH.read_text(encoding="utf-8"))
    assert sum(item.startswith("CREATE TABLE") for item in found) == 16
    assert sum(item.startswith("CREATE SEQUENCE") for item in found) == 4

    with pytest.raises(ValueError):
        statements("DROP TABLE TRADE_COMPLIANCE_ASSISTANT.TC_COUNTRY;")

    with pytest.raises(ValueError):
        statements("CREATE TABLE IF NOT EXISTS TC_COUNTRY (X NUMBER);")   # 스키마 생략


def test_oracle_values_become_the_same_python_types():
    assert python_value(8.5) == Decimal("8.5")
    assert python_value(0.0001) == Decimal("0.0001")
    assert python_value(datetime(2026, 1, 1)) == date(2026, 1, 1)
    assert python_value(datetime(2026, 1, 1, 9, 30)) == datetime(2026, 1, 1, 9, 30)
    assert python_value(None) is None
