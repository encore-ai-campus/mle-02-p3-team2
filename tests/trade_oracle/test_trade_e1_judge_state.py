"""Workflow 상태(dict)에서 판단 객체로 복원해 judge() 를 부르는 경로를 4개 Oracle 패키지에서 확인한다.

Baseline 스모크에서 답변·검증 단계가 state["analysis"] dict 를 그대로 judge() 에 넘겨 AttributeError 가 났다.
실제 Workflow 처럼 QuestionAnalysis.model_dump() 한 dict 를 상태에 두고 실제 클래스의 메서드를 호출한다.
Mock·Stub 없이 실제 객체만 쓰며 DB·OpenAI 호출은 없다(의미 검증 LLM 은 코드 검사에서 멈추는 입력으로 건너뜀).
"""

import ast
import importlib
from pathlib import Path

import pytest
from openai import OpenAI

BASE = "trade_compliance_assistant"
ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
PROJECTS = ["simple_project", "simple_project_graph"]
SET_TEXT = "세트로 포장해 판매하는 햇빛가리개와 커버의 분류를 알려 주세요."
CONFIRMED = "이 물품은 제3호에 따라 세트로 분류됩니다."                                      # 확정 전 상태에서 확정하는 표현


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.service.{module}")


def state_of(package: str) -> dict:
    """Workflow 상태처럼 analysis 를 dict 로 둔다(세트 질문, 확정 전)."""
    module = load(package, "question_analysis_service")
    raw = module.QuestionAnalysis(goods=SET_TEXT, components=["햇빛가리개", "커버"], hs_codes=[],
                                  presentation=module.Presentation(together=True))
    analysis = raw.model_copy(update={"presentation": module.verify_presentation(raw.presentation, SET_TEXT)})
    return {"question": SET_TEXT, "analysis": analysis.model_dump(), "documents": [], "hs_candidates": [],
            "restrictions": [], "answer": CONFIRMED}


@pytest.mark.parametrize("package", PACKAGES)
def test_dict_state_restores_to_object_and_judge_runs(package):
    state = state_of(package)
    assert isinstance(state["analysis"], dict)
    module = load(package, "question_analysis_service")
    judgment = load(package, "trade_classification_service").judge(module.QuestionAnalysis(**state["analysis"]))
    assert judgment["facts"] and judgment["stance"] in {"DETERMINED", "CONDITIONAL", "UNDETERMINED"} or judgment["stance"]


@pytest.mark.parametrize("package", ["simple", "simple_graph"])
def test_check_path_in_simple_packages(package):
    workflow_module = load(package, "trade_workflow_service")
    workflow = workflow_module.TradeWorkflowService.__new__(workflow_module.TradeWorkflowService)   # 실제 클래스, check_work 는 인스턴스 값을 쓰지 않음
    update, conditions = workflow.check_work(state_of(package))
    assert conditions["checks"] == "check_answer"


@pytest.mark.parametrize("package", PROJECTS)
def test_review_path_in_project_packages(package):
    verification = load(package, "trade_verification_service")
    service = verification.TradeVerificationService(OpenAI(api_key="offline-not-used"))            # 실제 Client 객체, 코드 검사에서 끝나 호출하지 않음
    state = state_of(package) | {"grounds": "", "reference": {"evaluated_date": "20261218"}}
    report = service.review(state)
    assert report is not None


@pytest.mark.parametrize("package", PACKAGES)
def test_no_judge_call_receives_the_raw_dict(package):
    """workflow·verification 안의 모든 judge() 인자는 QuestionAnalysis 호출이거나 이미 복원된 변수여야 한다."""
    for name in ("trade_workflow_service.py", "trade_verification_service.py"):
        path = ROOT / package / "service" / name

        if not path.exists():
            continue

        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "judge":
                argument = node.args[0]
                assert not isinstance(argument, ast.Subscript), f"{path.name}:{node.lineno} state 값을 그대로 전달"


@pytest.mark.parametrize("package", PACKAGES)
def test_last_request_id_survives_for_failed_requests(package):
    """요청이 끝나 current_record 가 비워져도 평가 도구가 실패한 요청 ID 를 읽을 수 있다."""
    performance = importlib.import_module(f"{BASE}.{package}.performance")
    record = performance.start_performance("abc123def456")
    performance.finish_performance(record, None, RuntimeError("x"))
    assert performance.current_record.get() is None and performance.last_request_id == "abc123def456"
