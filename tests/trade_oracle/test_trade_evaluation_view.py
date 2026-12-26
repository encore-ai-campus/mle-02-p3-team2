"""실험 및 평가 결과 화면: 저장한 집계만 읽고, 없는 값과 조건이 다른 값을 바르게 다루는지 실제 파일로 확인한다."""

import json
import re
from importlib import import_module
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

BASE = "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
view = import_module(f"{BASE}.simple_project_graph.view.evaluation_view")


def page() -> None:
    from importlib import import_module
    import_module("trade_compliance_assistant.simple_project_graph.view.evaluation_view").render_evaluation()


@pytest.mark.parametrize("section", list(view.SECTIONS))
def test_every_section_draws_without_error(section):
    app = AppTest.from_function(page, default_timeout=30)
    app.session_state["eval_section"] = section
    app.run()
    assert not app.exception and not app.error and app.subheader[0].value == section and len(app.dataframe) >= 1
    assert "데이터 갱신" in app.caption[0].value and "실시간 값이 아니에요" in app.caption[0].value


def test_missing_value_is_not_zero():
    assert view.show(None, "ratio") == "측정 안 함" and view.show(0, "ratio") == "0%" and view.show(0.409, "seconds") == "409ms" and view.show(0, "seconds") == "1ms 미만"
    assert view.change(None, 0.5, "ratio", "high") == ("측정 안 함", "-") and view.change(0, 0.5, "ratio", "high") == ("+50.0%p", "-")


def test_change_follows_the_better_direction():
    assert view.change(0.5, 0.6, "ratio", "high") == ("+10.0%p", "20% 개선") and view.change(2.0, 1.0, "seconds", "low") == ("-1.0초", "50% 개선")
    assert view.change(0.1, 0.2, "ratio", "low")[1] == "100% 나빠짐" and view.change(3, 4, "count", None)[1] == "-"


def test_no_rate_when_conditions_differ():
    data = view.Snapshot(view.load("eval_snapshot.json"), view.load("eval_records.json"))
    first, second = ({run["conditions"]["패키지"]: run for run in data.group(name)} for name in ("pkg_final1", "pkg_final2"))
    assert "안전검사모델 다름" in data.compare(first["simple_project"], second["simple_project"], [view.HIT4])[0]["개선율"]
    assert "비교 안 함" not in data.compare(first["simple"], second["simple"], [view.HIT4])[0]["개선율"]


def test_trend_joins_only_rounds_with_the_same_questions():
    data = view.Snapshot(view.load("eval_snapshot.json"), view.load("eval_records.json"))
    assert [row["순서"] for row in view.rounds(data, "전체", view.HIT4)] == [1, 2, 3, 10] and not view.rounds(data, "단일", view.HIT4)
    assert view.first_and_last(data, "전체", [view.HIT4])[0]["차이"] == "+14.3%p"


@pytest.mark.parametrize("name", ["eval_snapshot.json", "eval_records.json"])
def test_public_files_hold_no_private_text(name):
    text = (view.FOLDER / name).read_text(encoding="utf-8")
    assert json.loads(text)["schema_version"] == 1
    assert not re.search(r"[A-Za-z]:[\\/]|https?://|[\w.+-]+@[\w-]+\.\w+|\b\d{1,3}(?:\.\d{1,3}){3}\b|(?<![\d.])\d{10}(?![\d.])|\b[0-9a-f]{24,}\b", text)


@pytest.mark.parametrize("package", PACKAGES)
def test_menu_comes_before_the_consult_screen(package):
    app = (Path(view.__file__).parents[2] / package / "view" / "streamlit_app.py").read_text(encoding="utf-8")
    assert app.index("if evaluation_open():") < app.index("\nwarm_up()")
    source = (Path(view.__file__).parents[2] / package / "view" / "evaluation_view.py").read_text(encoding="utf-8")
    assert "import mlflow" not in source and "requests" not in re.findall(r"^import (\w+)", source, re.M)
