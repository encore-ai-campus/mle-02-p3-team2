"""MLflow 추적 모드 시험: 네 모드, 중복, 원문이 새지 않는지, 서버가 없을 때 계속하는지.

모드마다 새 프로세스에서 실제 SDK 로 실행하며 모델·DB 는 부르지 않습니다. Langfuse 는 닫힌 로컬 주소로 두어 밖으로 보내지 않습니다.
MLflow 서버에 기록하는 시험은 TRADE_MLFLOW_SMOKE=1 일 때만 trade-graphrag-smoke 에 남깁니다.
"""

import json
import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

CASE = Path(__file__).with_name("mlflow_trace_case.py")
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
STEPS = ["answer", "broken", "search"]
CLOSED = "http://127.0.0.1:9"
SMOKE = pytest.mark.skipif(os.getenv("TRADE_MLFLOW_SMOKE") != "1", reason="실제 MLflow 서버 시험")


def run(package: str, langfuse: bool, mlflow: bool, server: str | None = None) -> dict:
    done = subprocess.run([sys.executable, str(CASE), package], capture_output=True, text=True, encoding="utf-8", timeout=120,
                          env=os.environ | {"LANGFUSE_TRACING_ENABLED": str(langfuse).lower(), "TRADE_MLFLOW_ENABLED": str(mlflow).lower(),
                                            "LANGFUSE_PUBLIC_KEY": "unused", "LANGFUSE_SECRET_KEY": "unused", "LANGFUSE_BASE_URL": CLOSED,
                                            **({"MLFLOW_TRACKING_URI": server} if server else {}), "MLFLOW_EXPERIMENT_NAME": "trade-graphrag-smoke", "PYTHONUTF8": "1"})
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    assert lines, done.stderr[-800:]
    return json.loads(lines[0][7:])


def langfuse_steps(found: dict) -> list[str]:
    return [name for name in found["langfuse"] if not name.startswith("trade-oracle")]


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("langfuse", [False, True])
def test_without_mlflow(package, langfuse):
    found = run(package, langfuse, False)
    assert found["reply_ok"] and not found["mlflow_loaded"]
    assert langfuse_steps(found) == (STEPS if langfuse else [])


def test_unreachable_server_keeps_working():
    found = run("simple_project_graph", True, True, CLOSED)
    assert found["reply_ok"] and found["mlflow"] == []
    assert langfuse_steps(found) == STEPS


@SMOKE
@pytest.mark.parametrize("langfuse", [False, True])
def test_mlflow_records_once_without_text(langfuse):
    found = run("simple_project_graph", langfuse, True)
    parents = {name: parent for name, _, parent, _ in found["mlflow"]}
    assert found["traces"] == 1 and len(found["mlflow"]) == 6 and not found["leak"]
    assert parents["neo4j.select_item_names"] == "search" and parents["answer_generation"] == "answer" and parents["search"].startswith("trade-oracle")
    assert {name for name, _, _, status in found["mlflow"] if status == "ERROR"} == {"broken"}
    assert found["tokens"]["total_tokens"] == 120 and found["metadata"]["mlflow.user"] == found["metadata"]["mlflow.source.name"] == "trade"
    assert langfuse_steps(found) == (STEPS if langfuse else [])


@pytest.mark.parametrize("package", PACKAGES)
def test_safe_values(package):
    safe = import_module(f"trade_compliance_assistant.{package}.mlflow_trace").safe
    kept = safe({"count": 3, "ok": True, "code": "9617.00-1000", "ids": ["DOC-1", "고객 이름"], "reason": "물품을 찾아 검색함", "none": None,
                 "url": "http://host/x", "name": "password-1", "agent": "task-agent", "nested": {"calls": 2, "text": "긴 문장 입니다"}})
    assert kept == {"count": 3, "ok": True, "code": "9617.00-1000", "ids": ["DOC-1"], "agent": "task-agent", "nested": {"calls": 2}}
