"""여러 단계 평가 실행기 시험. 모델 자리(진입 함수)만 정해 둔 결과를 돌려주는 대역이고, 질문·답·마무리 카드는 네 패키지의 화면 함수를 그대로 쓴다 (API·DB 없이).

대역 사용은 2026-12-22 사용자 요청("가짜 모델로 3문항 이상을 대화 끝까지").
"""

import asyncio
import csv
import json

import pytest

from classification_case import done_item, fact_question, stage_case, stage_item

from trade_compliance_assistant.evaluation.runners import golden_dialogue_report as report
from trade_compliance_assistant.evaluation.runners import golden_e2e_check as runner
from trade_compliance_assistant.evaluation.runners.evaluate import UsageMeter

PACKAGES = tuple(runner.ENTRY_POINTS)
ROWS = {row["ID"]: row for row in runner.golden_rows()}                                                         # 실제 골든셋 v2


# 정해 둔 결과를 차례로 돌려주는 대역. 넘겨받은 답은 결과에 실어 실제 Controller 처럼 이어지게 한다
class ScriptedModel:
    def __init__(self, *results: dict) -> None:
        self.results = list(results)
        self.received: list = []

    def __call__(self, question: str, *, choices: dict | None = None) -> dict:
        self.received.append(choices)
        result = self.results[min(len(self.received), len(self.results)) - 1]
        return dict(result, choices=choices or {})


def outcome(*items: dict, questions: list[dict] = (), candidates: list[str] = (), nationals: dict | None = None, rates: dict | None = None, **extra) -> dict:
    documents = [{"id": f"TARIFF:KOR:{code[:6]}", "kind": "tariff", "title": "관세율", "text": f"{code} 세율",
                  "rates": [{"national_code": code, "rate_kind": kind, "value": f"종가 {value}", "rate_kind_name": kind}
                            for kind, value in zip(("A", "C"), values)]} for code, values in (rates or {}).items()]
    return {"status": "ANSWERED", "answer": "답변 문장", "badge": "C", "documents": documents,
            "hs_candidates": [{"hs6": code, "name": f"후보 {code}", "grade": "C", "component": ""} for code in candidates],
            "national_codes": nationals or {}, "classification": stage_case(*items, questions=questions),
            "rule_path": {"chapters": [], "questions": [], "headings": [], "answered_facts": [], "settled_chapters": []}, **extra}


def asking(*questions: dict) -> dict:
    return outcome(stage_item("텐트", "HEADING"), questions=questions, candidates=["630622", "730890"])


COVER = fact_question(1, "겉이 천 덮개인가요?", ("천 덮개가 주된 부분이다", "6306"), ("철제 뼈대가 주된 부분이다", "7308"))
TENT = done_item("텐트", "6306220000", "합성섬유제 텐트")


def play(package: str, item_id: str, model: ScriptedModel, **options) -> dict:
    screen = runner.load_screen(package)
    screen.answer = model
    return runner.run_dialogue(screen, ROWS[item_id], **options)


@pytest.mark.parametrize("package", PACKAGES)
def test_dialogue_reaches_the_expected_number(package: str) -> None:
    model = ScriptedModel(asking(COVER), outcome(TENT, candidates=["630622"], rates={"6306220000": ("13%", "30%")}))
    record = play(package, "M01", model)
    asked = [item for turn in record["dialogue"] for item in turn["asked"]]
    assert [(item["kind"], item["picked"]) for item in asked] == [("사실", "천 덮개가 주된 부분이다")]
    assert model.received[1]["said"] == "(겉이 천 덮개인가요?) 천 덮개가 주된 부분이다"
    assert (record["turns"], record["unknowns"], record["stopped"], record["error"]) == (2, 0, "", "")
    assert (record["final_code"], record["ok4"], record["ok6"], record["ok10"]) == ("6306220000", True, True, True)
    assert record["needs_check"] is False
    assert record["rate_ok"] is True
    assert record["grade"] == "C" and record["evidence"].startswith("근거:")


# ==============================================================
# 후보가 6자리·10자리 하나여도 상태가 최종 제안이 아니면 완료로 세지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_single_code_without_a_proposal_is_not_done(package: str) -> None:
    held = stage_item("텐트", "NATIONAL", "HELD", [("63", "류"), ("6306", "호"), ("630622", "소호")])
    record = play(package, "M01", ScriptedModel(outcome(held, candidates=["630622"], nationals={"630622": [{"code": "6306220000", "name": "텐트"}]})))
    assert (record["final_code"], record["final_level"], record["needs_check"]) == ("630622", 6, True)


@pytest.mark.parametrize("package", PACKAGES)
def test_facts_outside_the_golden_row_end_as_needs_check(package: str) -> None:
    glow = fact_question(1, "야광 도료를 썼나요?", ("야광 도료를 썼다", "3926"), ("야광 도료를 쓰지 않았다", "9404"))
    record = play(package, "M01", ScriptedModel(asking(glow), outcome(stage_item("텐트", "HEADING", "HELD"), candidates=["392690", "940421"])))
    asked = [item for turn in record["dialogue"] for item in turn["asked"]]
    assert [(item["kind"], item["picked"]) for item in asked] == [("사실", "잘 모르겠음")]
    assert record["unknowns"] == 1 and record["stopped"] == ""
    assert record["needs_check"] is True and record["final_code"] == "" and record["ok4"] is False
    assert record["rate_ok"] is False


@pytest.mark.parametrize("package", PACKAGES)
def test_evidence_lacking_item_answers_unknown_by_default(package: str) -> None:
    lamp = fact_question(1, "주로 불을 밝히는 데 쓰나요?", ("주로 불을 밝히는 데 쓴다", "8513"), ("주로 가지고 노는 데 쓴다", "9503"))
    script = (asking(lamp), outcome(stage_item("손전등", "CHAPTER", "HELD"), candidates=["851310", "950300"]))
    record = play(package, "U01", ScriptedModel(*script))
    asked = [item for turn in record["dialogue"] for item in turn["asked"]]
    assert [item["picked"] for item in asked] == ["잘 모르겠음"]
    assert record["needs_check"] is True and record["error"] == ""
    assert (record["ok4"], record["ok6"], record["ok10"]) == (None, None, None)
    informed = play(package, "U01", ScriptedModel(*script), evidence_lacking="golden")
    assert [item["picked"] for item in informed["dialogue"][0]["asked"]] == ["주로 불을 밝히는 데 쓴다"]


@pytest.mark.parametrize("package", PACKAGES)
def test_repeated_question_stops_the_item(package: str) -> None:
    same = asking(COVER)

    record = play(package, "M01", ScriptedModel(same, same))

    assert record["turns"] == 2
    assert record["repeated"] == "겉이 천 덮개인가요?"
    assert record["stopped"].startswith("같은 질문")


def test_turn_limit_and_error_are_recorded() -> None:
    first = asking(COVER)
    assert play("simple", "M01", ScriptedModel(first), max_turns=1)["stopped"].startswith("차례 상한")

    def broken(question: str, *, choices=None) -> dict:
        raise TimeoutError("느림")

    record = play("simple", "M01", broken)
    assert record["error"].startswith("TimeoutError") and record["needs_check"] is True


def test_preview_calls_no_model(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def refuse(package: str):
        raise AssertionError("미리보기는 패키지를 불러오지 않아야 함")

    monkeypatch.setattr(runner, "load_screen", refuse)
    with UsageMeter() as meter:
        runner.main(["--limit", "3", "--package", "simple_project"])

    assert meter.calls == []
    plan = json.loads(capsys.readouterr().out.split("\n미리보기")[0])
    assert plan["items"] == 3 and plan["packages"]["simple_project"]["turns_max"] == 18
    assert plan["total"]["ragas_llm_calls"] == 3 * runner.RAGAS_LLM_PER_ITEM


def test_ragas_input_and_report_files(tmp_path) -> None:
    class Scorer:                                                                                               # RAGAS 채점 대역
        async def evaluate(self, records):
            self.seen = records
            return [{"sample_id": records[0]["sample_id"], "pipeline": records[0]["pipeline"], "faithfulness": 0.5}]

    record = play("simple", "M01", ScriptedModel(outcome(TENT, candidates=["630622"], rates={"6306220000": ("13%", "30%")},
                                                         nationals={"630622": [{"code": "6306220000", "name": "텐트"}]})))
    scorer = Scorer()
    asyncio.run(runner.score_ragas([record], ROWS, scorer))

    sent = scorer.seen[0]
    texts = [doc["text"] for doc in sent["retrieved"]]
    assert texts[0] == "6306220000 세율" and "6306.22-0000" in sent["reference"]                               # 검색 문서가 맨 앞
    assert any(text.startswith("[HS 6자리 품명]") for text in texts[1:])                                       # 뒤에 화면 근거를 덧붙임
    assert not any("최종 제안" in text for text in texts)                                                       # 결론 줄은 근거가 아님
    assert "최종 제안" in sent["answer"] and record["faithfulness"] == 0.5

    made = report.write_reports(tmp_path / "회차", "20261222_000000", [record], {"started": "시험"})
    with made[0].open(encoding="utf-8-sig", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert (row["id"], row["ok10"], row["faithfulness"]) == ("M01", "True", "0.5")
    text = made[1].read_text(encoding="utf-8")
    assert "| 전체 | 1 | 1/1 (100.0%) |" in text and "0.500 (1문항)" in text
    with pytest.raises(FileExistsError):                                                                        # 이전 결과를 덮어쓰지 않음
        report.write_reports(tmp_path / "회차", "20261222_000000", [record], {})


def test_two_expected_numbers_are_both_accepted() -> None:
    row = ROWS["U01"]
    assert report.code_scores("8513109090", row)["ok10"] and report.code_scores("8513109010", row)["ok10"]
    assert report.code_scores("851310", row) == {"ok4": True, "ok6": True, "ok10": False}


def test_next_run_number_counts_only_that_day(tmp_path) -> None:
    assert report.next_run_number(tmp_path / "없는 폴더", "20261224") == 1
    assert report.next_run_number(tmp_path, "20261224") == 1
    for name in ("20261223_5차_simple_gemma", "20261224_simple_gemma"):                                         # 다른 날짜, 차수 없는 옛 이름
        (tmp_path / name).mkdir()
    assert report.next_run_number(tmp_path, "20261224") == 1
    for name in ("20261224_0차_simple_graph_openai", "20261224_1차_simple_graph_gemma"):
        (tmp_path / name).mkdir()
    assert report.next_run_number(tmp_path, "20261224") == 2


def test_run_log_row_goes_under_the_table(tmp_path) -> None:
    log = tmp_path / report.RUN_LOG
    log.write_text("# 기록\n\n## 회차 표\n\n| 회차 | 날짜 |\n|---|---|\n| 0차 | 앞 줄 |\n\n## 읽을 때\n\n- 설명\n", encoding="utf-8")
    records = [{"package": "simple", "ok6": True, "ok10": False, "rate_ok": None, "faithfulness": 0.5}]

    report.append_run_log(log, 1, "2026-12-24 09:00", "gemma", "20261224_1차_simple_gemma", records)

    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[6:9] == ["| 0차 | 앞 줄 |", lines[7], ""] and lines[9] == "## 읽을 때"
    assert lines[7].startswith("| 1차 | 2026-12-24 09:00 | `simple` · 채점 gemma |  | 6자리 1/1 (100.0%), 10자리 0/1 (0.0%), 세율 - · RAGAS ")
    assert "faithfulness 0.500 (1문항)" in lines[7] and lines[7].endswith("| [폴더](20261224_1차_simple_gemma/) |")


def test_execute_path_writes_results(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    screen = runner.load_screen("simple")                                                                       # 실행 경로 전체를 대역 모델·대역 채점기로 통과
    screen.answer = ScriptedModel(outcome(TENT, candidates=["630622"]))

    class Scorer:
        def __init__(self, **options) -> None:
            self.options = options

        async def evaluate(self, records):
            return [{"sample_id": records[0]["sample_id"], "pipeline": records[0]["pipeline"], "context_recall": 1.0}]

    monkeypatch.setenv("TRADE_JUDGE_LLM", "local")                                                             # 폴더 이름이 PC 의 .env 에 따라 바뀌지 않게
    monkeypatch.setenv("HYEMI_MODEL", "gemma-test")
    monkeypatch.setattr(runner, "load_screen", lambda package: screen)
    monkeypatch.setattr("trade_compliance_assistant.evaluation.RagasEvaluator", Scorer)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "RESULTS", tmp_path / "결과")
    monkeypatch.setattr(runner, "RAW_RESULTS", tmp_path / "logs")

    runner.main(["--execute", "--package", "simple", "--ids", "M01"])

    table = next((tmp_path / "결과").glob("*_1차_simple_gemma/*_simple.csv"))
    with table.open(encoding="utf-8-sig", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert (row["id"], row["final_code"], row["context_recall"], row["error"]) == ("M01", "6306220000", "1.0", "")
    assert json.loads(row["dialogue"]) == []
    assert next((tmp_path / "결과").glob("*_simple_gemma/*_simple_요약.md")).is_file()
    assert len(list((tmp_path / "logs").glob("*.jsonl"))) == 2                                                  # 대화 원본 + 채점 뒤 원본
    rows = (tmp_path / "결과" / report.RUN_LOG).read_text(encoding="utf-8").splitlines()
    assert rows[-1].startswith("| 1차 | ") and f"[폴더]({table.parent.name}/)" in rows[-1]
