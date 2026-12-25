"""무역 자동 시험을 돌릴 때마다 결과 한 건을 MLflow 의 trade-graphrag-test 에 Run 으로 남깁니다.

통과·실패·건너뜀 수, 걸린 시간, 시험 파일별 결과, 실패한 시험 이름, Git 커밋만 보냅니다. 오류 메시지와 출력은 보내지 않습니다.
서버에 연결하지 못하면 알리기만 하고 시험 결과는 바꾸지 않습니다. TRADE_TEST_REPORT=0 이면 남기지 않습니다.
"""

import os
import socket
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse

from dotenv import load_dotenv

EXPERIMENT = "trade-graphrag-test"
ANONYMOUS = {"mlflow.user": "trade", "mlflow.source.git.repoURL": "-", "mlflow.source.name": "pytest"}
started: float = perf_counter()
results: dict[str, str] = {}                                           # 시험 이름 → passed·failed·skipped
seconds: dict[str, float] = defaultdict(float)


def pytest_runtest_logreport(report) -> None:
    seconds[report.nodeid] += report.duration

    if report.failed:                                                  # 준비·정리 단계의 실패도 실패로 셈
        results[report.nodeid] = "failed"
    elif report.when == "call" or report.skipped:
        results.setdefault(report.nodeid, report.outcome)


def git(*words: str) -> str:
    return subprocess.run(["git", *words], capture_output=True, text=True, cwd=Path(__file__).parent).stdout.strip()


def rows() -> list[dict]:
    files: dict[str, list[str]] = defaultdict(list)

    for name in results:
        files[name.split("::")[0].split("/")[-1]].append(name)
    return [{"file": file, **{kind: sum(results[name] == kind for name in names) for kind in ("passed", "failed", "skipped")},
             "seconds": round(sum(seconds[name] for name in names), 1)} for file, names in sorted(files.items())]


def pytest_sessionfinish(session) -> None:
    if hasattr(session.config, "workerinput") or not results or os.getenv("TRADE_TEST_REPORT") == "0":
        return                                                         # 나눠 돌릴 때는 모으는 쪽에서 한 번만 남김
    root = Path(__file__).resolve().parents[2]
    load_dotenv(root / ".env")

    if not (server := os.getenv("MLFLOW_TRACKING_URI")):
        return
    place = urlparse(server)

    try:
        socket.create_connection((place.hostname, place.port or (443 if place.scheme == "https" else 80)), timeout=2).close()
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "5")
        os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "1")
        os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        import pandas as pd
        from trade_compliance_assistant.simple_project_graph import safe_mlflow

        mlflow = safe_mlflow.install(root, "trade")
        mlflow.set_experiment(EXPERIMENT)
        count = Counter(results.values())
        files: list[dict] = rows()
        live: str = os.getenv("TRADE_LIVE_LLM") or "none"
        name: str = "자동시험_전체" if len(files) > 50 else f"자동시험_{files[0]['file'].removesuffix('.py')}" + (f"_외_{len(files) - 1}개" if len(files) > 1 else "")

        with mlflow.start_run(run_name=name, tags=ANONYMOUS | {"eval_type": "pytest"}):
            mlflow.log_params({"live_llm": live, "files": len(files), "git_commit": git("rev-parse", "--short", "HEAD"),
                               "uncommitted_changes": bool(git("status", "--porcelain", "--", "*.py"))})
            mlflow.log_metrics({"passed": count["passed"], "failed": count["failed"], "skipped": count["skipped"],
                                "wall_seconds": round(perf_counter() - started, 1)})
            mlflow.log_table(pd.DataFrame(files), "files.json")

            if failed := [row for row, kind in results.items() if kind == "failed"]:
                mlflow.log_table(pd.DataFrame({"test": failed}), "failed.json")
    except Exception as error:
        print(f"\nMLflow 에 시험 결과를 남기지 못했어요: {type(error).__name__}")
