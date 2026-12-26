"""평가 화면이 읽는 보조 집계(eval_records.json)를 만듭니다. 모델과 DB 는 부르지 않고 MLflow 는 읽기만 합니다.

실행 위치: 프로젝트 루트 (수동 실행)
  uv run python -m trade_compliance_assistant.evaluation.runners.export_dashboard_records

- 정확도·RAGAS 같은 집계는 받은 파일(eval_snapshot.json)에 있어 여기서 다시 만들지 않습니다.
- 여기서 만드는 것: Agent 별 시간, 회차끼리 문항이 같은지, 계층 조회 전후, 자동 시험, 평가 뒤에 바뀐 코드.
- 질문, 정답, 답변, 경로, 주소, 커밋 번호는 담지 않습니다. 원본이 없는 항목은 기존 파일의 값을 그대로 둡니다.
"""

import json  # 저장 형식
import os  # MLflow 주소
import re  # 문서의 표와 공개 전 검사
import subprocess  # 평가 뒤에 바뀐 코드
import sys  # 출력 설정
from collections import defaultdict  # Agent 별 묶음
from datetime import datetime  # 시각

from dotenv import load_dotenv  # MLflow 주소와 키

from .mlflow_import import BASE, ROOT, digest, times, tree_loads, tree_rounds

OUT = BASE / "evaluation" / "dashboard" / "eval_records.json"
REPORT = BASE / "docs" / "05_평가" / "평가_현황.md"
TESTS = "무역 - 자동화 및 회귀 시험"
PACKAGES = {"simple": "simple (Oracle 기본판)", "simple_graph": "simple_graph (Neo4j 기본판)",
            "simple_project": "simple_project (Oracle 실전판)", "simple_project_graph": "simple_project_graph (Neo4j 실전판)"}
FORBIDDEN = re.compile(r"[A-Za-z]:[\\/]|https?://|[\w.+-]+@[\w-]+\.\w+|\b\d{1,3}(?:\.\d{1,3}){3}\b|(?<![\d.])\d{10}(?![\d.])|\b[0-9a-f]{24,}\b")


# ==============================================================
# 회차별 Agent 실행 시간. 요청 하나에서 부른 Agent 만 세므로 Agent 마다 건수가 다름
# ==============================================================
def agent_times() -> list[dict]:
    found: list[dict] = []

    for record in tree_loads():
        rows = [json.loads(line) for path in record.sources for line in path.read_text(encoding="utf-8").splitlines()]
        spent: dict[str, list[float]] = defaultdict(list)

        for row in rows:
            for agent in row.get("agents", []):
                spent[agent["agent"]].append(agent["seconds"])
        found.append({"round": int(record.params["round"]), "package": record.package, "golden": record.params["goldenset_version"],
                      "steps": record.params["steps"], "requests": len(rows), "ended_at": max(row["ended_at"] for row in rows),
                      "agents": {name: {"count": len(values)} | {key: round(value, 3) for key, value in times(values).items()} for name, values in spent.items()}})
    return sorted(found, key=lambda row: row["round"])


# ==============================================================
# 번호·질문·정답이 모두 같은 회차 묶음. 골든셋 버전 이름이 달라도 문항이 같으면 이어서 볼 수 있음
# ==============================================================
def question_sets() -> list[dict]:
    found: dict[str, dict] = {}

    for record in tree_rounds():
        row = found.setdefault(digest(record.same[:3]), {"bundle": record.params["group"], "questions": record.params["n_questions"], "rounds": [], "versions": []})
        row["rounds"].append(int(record.params["round"]))
        row["versions"].append(record.params["goldenset_version"])
    return [row | {"rounds": sorted(row["rounds"]), "versions": sorted(set(row["versions"]))} for row in found.values()]


# ==============================================================
# 계층 조회 전후 시간: 평가 현황 문서의 표에서 읽음
# ==============================================================
def hierarchy() -> dict:
    text: str = REPORT.read_text(encoding="utf-8").split("### 4.1", 1)[1]
    rows = [{"package": name, "before_ms": int(before), "after_ms": int(after)}
            for name, before, after in re.findall(r"\| `(\w+)` \| (\d+)ms \| (\d+)ms \|", text)]
    assert [row["package"] for row in rows] == list(PACKAGES), "문서에서 계층 조회 표를 찾지 못했어요."
    return {"measured_on": re.search(r"\((\d{4}-\d\d-\d\d)", text)[1], "calls_before": 2, "calls_after": 1, "headings": 5, "repeats": 9, "rows": rows}


# ==============================================================
# MLflow 의 자동 시험 기록. 전체 시험은 한 번에 돌리거나 두 묶음으로 나눠 동시에 돌려, 나눈 것은 합쳐서 한 번으로 셈
# ==============================================================
def search_compare() -> dict:
    source = BASE / "docs" / "05_평가" / "검색_성능_비교" / "벡터_하이브리드_비교결과.json"
    found: dict = json.loads(source.read_text(encoding="utf-8"))
    rows: list[dict] = [{"backend": backend, "method": method} | values for backend, data in found["backends"].items() for method, values in data["methods"].items()]
    return {"measured_on": found["run_at"][:10], "questions": found["questions"], "embedding_calls": found["embedding"]["calls"],
            "embedding_cost_usd": found["embedding"]["cost_usd"], "rows": rows}


def test_runs() -> dict:
    load_dotenv(ROOT / ".env")
    os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "20")
    from ...simple_project_graph import safe_mlflow  # 켤 때만 불러옴
    mlflow = safe_mlflow.install(ROOT, "trade")
    experiment = mlflow.get_experiment_by_name(TESTS)
    runs = mlflow.search_runs([experiment.experiment_id], output_format="list", max_results=5000, order_by=["attributes.start_time ASC"])
    full, live, goods, parts = [], [], [], {}

    for run in runs:
        name, values = run.info.run_name, run.data.metrics
        row = {"at": datetime.fromtimestamp(run.info.start_time / 1000).strftime("%Y-%m-%d %H:%M"), "passed": int(values.get("passed", 0)),
               "failed": int(values.get("failed", 0)), "skipped": int(values.get("skipped", 0)), "seconds": round(values.get("wall_seconds", 0), 1)}

        if run.data.tags.get("eval_type") == "goods_description":
            goods.append({"at": row["at"], "passed": row["passed"]})
        elif name == "자동시험_test_trade_live_flow":
            live.append(row)
        elif name == "자동시험_전체" and row["skipped"] >= 300:  # 무역 시험이 모두 든 실행
            full.append(row)
        elif found := re.fullmatch(r"자동시험_test_trade_(answer_codes|b_stage_equivalence)_외_(\d+)개", name):
            if int(found[2]) < 28:  # 일부만 돌린 실행
                continue
            other = parts.pop("b_stage_equivalence" if found[1] == "answer_codes" else "answer_codes", None)

            if other and (datetime.fromisoformat(row["at"]) - datetime.fromisoformat(other["at"])).seconds <= 180:
                full.append({"at": row["at"], "seconds": max(row["seconds"], other["seconds"])} | {key: row[key] + other[key] for key in ("passed", "failed", "skipped")})
            else:
                parts[found[1]] = row
    return {"runs": len(runs), "full": full, "live": live, "goods": goods}


# ==============================================================
# 마지막 정확도 평가 뒤에 바뀐 서비스 코드. 평가 값이 지금 코드의 값이 아님을 알리는 데 씀
# ==============================================================
def later_changes(ended_at: str) -> list[dict]:
    paths = [str(BASE / package / folder) for package in PACKAGES for folder in ("service", "repository", "controller")]
    shown = subprocess.run(["git", "log", "--reverse", f"--since={ended_at}", "--format=%cd|%s", "--date=format:%Y-%m-%d %H:%M", "--", *paths],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout.splitlines()
    return [{"at": at, "title": re.sub(r"^\w+\([^)]*\):\s*", "", title)} for at, title in (line.split("|", 1) for line in shown)]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    before: dict = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    agents = agent_times()
    measured: list[dict] = agents or before["agent_times"]                 # 화면의 대표 정확도는 가장 새 골든셋의 마지막 회차
    newest: int = max(int(row["golden"][1:]) for row in measured)
    last = max((row for row in measured if int(row["golden"][1:]) == newest), key=lambda row: row["round"])
    data: dict = {"schema_version": 1, "packages": PACKAGES, "agent_times": agents if len(agents) >= len(before.get("agent_times", [])) else before["agent_times"],
                  "question_sets": question_sets(), "hierarchy": hierarchy(), "later_changes": later_changes(last["ended_at"]), "search_compare": search_compare()}

    try:
        data["tests"] = test_runs()
    except Exception as error:  # 서버가 꺼져 있으면 앞 값을 둠
        print("MLflow 를 읽지 못해 자동 시험은 앞 값을 둡니다:", type(error).__name__)
        data["tests"] = before["tests"]

    if found := FORBIDDEN.search(json.dumps(data, ensure_ascii=False)):
        sys.exit(f"공개하면 안 되는 모양이 있어 저장하지 않았어요: {found.start()}번째 글자")
    if {key: value for key, value in before.items() if key != "exported_at"} == data:
        print("값이 같아 파일을 바꾸지 않았어요.")
        return
    OUT.write_text(json.dumps({"exported_at": datetime.now().astimezone().isoformat(timespec="seconds")} | data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("저장:", OUT.name, {key: len(value) for key, value in data.items() if isinstance(value, (list, dict))})


if __name__ == "__main__":
    main()
