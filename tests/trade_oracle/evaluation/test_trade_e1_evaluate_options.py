"""E-1 평가 도구 옵션 시험: 문항 파일 선택·프로젝트별 적용 문항·반복 횟수 계획이 기존 기본 실행과 호환되는지 확인한다.

실제 문항 파일(QUESTION_SET.json, QUESTION_SET_E1.json)과 실제 함수만 쓰고 프로젝트 실행·DB·API 는 호출하지 않는다.
"""

import json

import pytest

from trade_compliance_assistant.evaluation.runners import evaluate

E1 = "QUESTION_SET_E1.json"
ALL = list(evaluate.ENTRY_POINTS)


def test_default_question_file_is_the_existing_one():
    assert evaluate.resolve_question_file(None) == evaluate.QUESTIONS
    version, questions = evaluate.load_questions()
    assert len(questions) == 40 and version == "2026-12-11"


def test_question_file_can_be_chosen_by_name_or_path_and_missing_file_fails():
    by_name = evaluate.resolve_question_file(E1)
    assert by_name == (evaluate.DOCS / E1).resolve() and evaluate.resolve_question_file(str(by_name)) == by_name
    with pytest.raises(FileNotFoundError):
        evaluate.resolve_question_file("없는_문항.json")


def test_e1_question_set_loads_and_ids_can_be_selected():
    path = evaluate.resolve_question_file(E1)
    version, questions = evaluate.load_questions(path=path)
    assert len(questions) == 29 and version.startswith("E1-")
    _, chosen = evaluate.load_questions("all", ["E1-K-T01", "E1-G-01"], path)
    assert [question["id"] for question in chosen] == ["E1-K-T01", "E1-G-01"]


def test_every_e1_question_has_the_fields_the_evaluator_reads():
    _, questions = evaluate.load_questions(path=evaluate.resolve_question_file(E1))
    needed = {"id", "question", "expected_answer", "decision_entries", "expected_codes", "countries", "rules", "hold_expected", "support_scope"}

    for question in questions:
        assert needed <= question.keys(), question["id"]
        assert question["as_of"] == "20261218"
        assert set(question["applicable_packages"]) <= set(ALL)


def test_package_specific_questions_run_only_where_they_apply():
    _, questions = evaluate.load_questions(path=evaluate.resolve_question_file(E1))
    by_id = {question["id"]: question for question in questions}
    assert [package for package in ALL if evaluate.applies(by_id["E1-G-01"], package)] == ["simple_graph", "simple_project_graph"]
    assert [package for package in ALL if evaluate.applies(by_id["E1-D-01"], package)] == ["simple_project", "simple_project_graph"]
    assert all(evaluate.applies(by_id["E1-K-T01"], package) for package in ALL)
    existing = evaluate.load_questions()[1][0]
    assert all(evaluate.applies(existing, package) for package in ALL)                    # applicable_packages 가 없는 기존 문항은 모든 프로젝트


def test_call_plan_counts_repeat_and_applicable_pairs_and_keeps_old_keys():
    _, questions = evaluate.load_questions("all", ["E1-K-T01", "E1-G-01"], evaluate.resolve_question_file(E1))
    plan = evaluate.call_plan(questions, ["simple_project", "simple_project_graph"], False, 4)
    assert plan["runs"] == 12 and plan["repeat"] == 4                                    # T01 은 2개 프로젝트, G-01 은 그래프 1개 프로젝트
    assert plan["estimated_calls"]["embedding"] == (0 + 0 + 1) * 4                       # T01 은 검색 없음(0), G-01 은 임베딩 1회
    default_plan = evaluate.call_plan(evaluate.load_questions()[1][:3], ["simple"], False)
    assert default_plan["runs"] == 3 and default_plan["app_llm_calls_max"] == 9 and "estimated_calls" not in default_plan


def test_run_metadata_records_file_and_options():
    path = evaluate.resolve_question_file(E1)
    version, questions = evaluate.load_questions("all", ["E1-K-T01"], path)
    meta = evaluate.run_metadata(version, questions, ["simple_project"], path, {"repeat": 4, "warm_up": False})
    assert meta["question_set_file"] == E1 and meta["run_options"] == {"repeat": 4, "warm_up": False}
    assert len(meta["question_set_sha256"]) == 64 and json.dumps(meta)
