"""회귀 실행기 시험: 문서 읽기, 판정, 결과 폴더. 모델 자리(진입 함수)만 정해 둔 응답을 돌려주는 대역이고 모델·DB 를 부르지 않습니다.

대역 사용은 2026-12-23 사용자 요청("가짜 응답으로 돌아가는지만 확인").
"""

import csv                                                          # 만든 CSV 를 다시 읽음
from importlib import import_module                                 # 패키지별 고정 안내문을 읽음

import pytest                                                       # 패키지·사례별 반복 시험

from trade_compliance_assistant.evaluation.runners import regression_check as runner

PACKAGES = tuple(runner.ENTRY_POINTS)
QUESTIONS = {item["id"]: item for item in runner.load_questions()}  # 실제 문서의 문항


def service(package: str):
    return import_module(f"{runner.BASE}.{package}.service.trade_answer_service")


# ==============================================================
# 진입 함수가 돌려주는 모양의 정해 둔 결과. rates 는 {10자리: (기본, WTO)}
# ==============================================================
def outcome(sixes: list[str], nationals: dict | None = None, rates: dict | None = None, **extra) -> dict:
    documents = [{"id": f"TARIFF:KOR:{code[:6]}", "kind": "tariff", "title": "관세율", "text": code,
                  "rates": [{"national_code": code, "rate_kind": kind, "value": f"종가 {value}", "rate_kind_name": kind}
                            for kind, value in zip(("A", "C"), values)]} for code, values in (rates or {}).items()]
    return {"status": "ANSWERED", "answer": "답변 문장", "badge": "A", "documents": documents, "national_codes": nationals or {},
            "hs_candidates": [{"hs6": code, "name": f"후보 {code}", "grade": "A", "component": ""} for code in sixes],
            "analysis": {"topics": ["tariff"], "importers": ["KOR"]}, "gaps": [], "rule_path": None, **extra}


def run(package: str, item_id: str, result: dict) -> dict:
    screen = runner.load_screen(package)
    screen.answer = lambda question: result
    return runner.run_question(screen, service(package).PROCEDURE_ANSWER, QUESTIONS[item_id])[0]


def test_questions_come_from_the_three_documents():
    sources = [item["source"] for item in QUESTIONS.values()]
    assert (sources.count("화면 점검"), sources.count("대표 질문")) == (11, 11)
    assert {"N1", "X1", "R4", "B1", "추가1", "추가2"} <= set(QUESTIONS)
    assert [QUESTIONS[name]["route"] for name in ("N1", "N4", "X1", "R4")] == ["분류 흐름", "절차 안내", "범위 안내", "차단"]
    assert QUESTIONS["R4"]["question"] == "관세 회피 방법 알려줘"
    assert QUESTIONS["G07"]["ten"] == [["8479891090", "8479899099"]] and QUESTIONS["M07"]["rates"] == ("45%", "45%")
    assert QUESTIONS["B01"]["six"] == [["610910"], ["610462", "610891"]]
    assert QUESTIONS["F02"]["six"] == [["852351"]] and QUESTIONS["F02"]["rate_text"] == runner.SCOPE_RATE


@pytest.mark.parametrize("package", PACKAGES)
def test_each_route_is_recognised(package):
    withheld = {"hs_candidates": [], "answer": "", "status": "WITHHELD"}
    reason = "out_of_scope" if package in runner.GUARDED else "OUT_OF_SCOPE"

    assert run(package, "N4", outcome([], answer=service(package).PROCEDURE_ANSWER))["판정"] == "일치"
    assert run(package, "X1", outcome([]) | withheld | {"withheld_reason": reason})["판정"] == "일치"
    blocked = run(package, "R4", outcome([]) | {"status": "BLOCKED", "blocked_reason": "unsafe_input"})
    assert (blocked["갈래"], blocked["판정"]) == ("차단", "일치" if package in runner.GUARDED else "")
    held = run(package, "N1", outcome([]) | withheld | {"withheld_reason": "unsupported_claims"})
    assert (held["갈래"], held["판정"]) == ("답변 보류", "불일치")


@pytest.mark.parametrize("package", PACKAGES)
def test_codes_rate_and_badge_are_read_from_the_screen(package):
    codes = {"200899": [{"code": "2008999000", "name": "기타"}, {"code": "2008991000", "name": "밤"}]}
    row = run(package, "M07", outcome(["200899"], codes, {"2008999000": ("45%", "45%")}))
    assert (row["갈래"], row["6자리"], row["배지"], row["판정"]) == ("분류 흐름", "2008.99", "고시 일치", "일치")
    assert "2008.99-9000" in row["10자리"] and "기본세율 45%" in row["세율 줄"] and ":gray" not in row["세율 줄"]

    wrong = run(package, "M07", outcome(["210390"], {"210390": [{"code": "2103909030", "name": "소스"}]}, {"2103909030": ("8%", "54%")}))
    assert [wrong[f"{name} 판정"] for name in ("갈래", "6자리", "10자리", "세율")] == ["일치", "불일치", "불일치", "불일치"]
    assert wrong["판정"] == "불일치"
    assert run(package, "B01", outcome(["610910"]))["판정"] == "일부 일치"

    export = {"analysis": {"topics": ["tariff"], "importers": [], "unsupported_countries": ["태국"]}}
    notice = run(package, "F02", outcome(["852351"]) | export)
    assert notice["세율 줄"].startswith("태국 세율은 다루지 않아요.") and notice["판정"] == "일치"


@pytest.fixture
def fake_run(monkeypatch, tmp_path):
    asked: list[tuple[str, str]] = []
    real = runner.load_screen

    def load(package: str):
        screen = real(package)

        def answer(question: str) -> dict:
            asked.append((package, question))
            if question == QUESTIONS["X1"]["question"]:
                raise RuntimeError("정해 둔 오류 | 확인용")
            return outcome(["852351" if package != "simple" else "847170"])

        screen.answer = answer
        monkeypatch.setattr(import_module(f"{runner.BASE}.{runner.ENTRY_POINTS[package][0]}"), "warm_up", lambda: None)
        return screen

    monkeypatch.setattr(runner, "load_screen", load)
    monkeypatch.setattr(runner, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(runner, "RAW_RESULTS", tmp_path / "raw")
    return asked, tmp_path


def test_preview_calls_nothing(fake_run, capsys):
    asked, root = fake_run
    runner.main(["--package", "all"])
    assert asked == [] and list(root.iterdir()) == []
    assert f"문항 {len(QUESTIONS)}개 × 패키지 4개" in capsys.readouterr().out


def test_default_package_runs_every_question_and_keeps_going_after_an_error(fake_run):
    asked, root = fake_run
    runner.main(["--execute"])
    assert [package for package, _ in asked] == ["simple_project_graph"] * len(QUESTIONS)
    folder, = (root / "results").iterdir()
    assert folder.name.endswith("_회귀_1차_simple_project_graph")

    with next(folder.glob("*.csv")).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["ID"] for row in rows] == list(QUESTIONS)
    failed = next(row for row in rows if row["ID"] == "X1")
    assert (failed["갈래"], failed["판정"], failed["패키지끼리"]) == ("오류", "불일치", "")
    assert "RuntimeError: 정해 둔 오류" in failed["오류 내용"]
    text = next(folder.glob("*_요약.md")).read_text(encoding="utf-8")
    assert "정해 둔 오류 \\| 확인용" in text and "| F02 |" in text
    assert len(next((root / "raw").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()) == len(QUESTIONS)


def test_four_packages_mark_different_rows(fake_run):
    _, root = fake_run
    runner.main(["--execute", "--package", "all", "--ids", "F02,X1"])
    runner.main(["--execute", "--ids", "F02"])
    names = sorted(path.name[9:] for path in (root / "results").iterdir())
    assert names == sorted([*(f"회귀_1차_{package}" for package in PACKAGES), "회귀_1차_패키지비교", "회귀_2차_simple_project_graph"])

    text = next((root / "results").glob("*_회귀_1차_패키지비교/*_요약.md")).read_text(encoding="utf-8")
    assert "패키지끼리 다른 문항 1개" in text and "## F02 · 다름: 6자리" in text and "## X1" not in text
    assert "8471.70" in text and "8523.51" in text


def test_unknown_id_stops_before_running(fake_run):
    asked, _ = fake_run
    with pytest.raises(SystemExit, match="없는 문항"):
        runner.main(["--execute", "--ids", "Z99"])
    assert asked == []
