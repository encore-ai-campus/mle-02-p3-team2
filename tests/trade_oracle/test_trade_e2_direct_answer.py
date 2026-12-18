"""L2 정형 답변(simple_project·simple_project_graph): 실제 Oracle 읽기 전용 + 순수 함수 시험. Mock·Stub 없음, 유료 API 호출 없음."""
import importlib
import os

import pytest

BASE = "trade_compliance_assistant"
PACKAGES = ["simple_project", "simple_project_graph"]
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="실제 Oracle 읽기 전용 시험(TRADE_TCA_INTEGRATION=1)")
T03 = "2026년 12월 18일 기준으로 HSK 3304992000(메이크업용 제품류)을 한국으로 수입할 때 관세율은 얼마인가요?"
HS6 = "2026년 12월 18일 기준으로 HS 330499 한국 수입 관세율을 알려 주세요."
HS6_MULTI = "2026년 12월 18일 기준 HS 330499 한국 수입 관세율"


def load(package: str, name: str):
    return importlib.import_module(f"{BASE}.{package}.{name}")


@pytest.fixture(scope="module")
def parts():
    from openai import OpenAI

    def build(package: str):
        repository = load(package, "repository.trade_repository").TradeRepository()
        search = load(package, "service.trade_search_service").TradeSearchService(OpenAI(api_key="unused"), repository)
        planner = load(package, "service.trade_planner_service").TradePlannerService(search.client, search)
        return planner, search
    return build


def state_of(package: str, parts, question: str):
    planner, search = parts(package)
    planned = planner.plan(question)
    analysis = load(package, "service.question_analysis_service").QuestionAnalysis(**planned["analysis"])
    as_of = planned["reference"]["evaluated_date"]
    tariffs, gaps = search.tariffs(analysis, [], as_of, {item["territory"]: item for item in planned["restrictions"] if item.get("territory")})
    return planned, tariffs, gaps, as_of


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_t03_gets_a_template_answer_that_passes_every_code_check(package, parts):
    answer_module = load(package, "service.trade_answer_service")
    verify_module = load(package, "service.trade_verification_service")
    planned, tariffs, gaps, as_of = state_of(package, parts, T03)
    assert planned["plan"]["direct_tariff"] is True
    answer = answer_module.direct_answer(planned["analysis"], tariffs, as_of, gaps, planned["restrictions"])
    assert answer and answer_module.DIRECT_NOTICE in answer and "%" not in answer and "3304992000" not in answer
    _, search = parts(package)
    state = {"answer": answer, "documents": tariffs, "analysis": planned["analysis"], "reference": planned["reference"], "question": T03,
             "grounds": "\n".join(doc["text"] for doc in tariffs) + T03, "restrictions": [], "plan": planned["plan"], "answer_mode": "template"}
    report = verify_module.TradeVerificationService(None).review(state)                          # client=None: 의미 검증 모델을 부르면 즉시 실패
    assert report["verdict"] == "supported" and report["source"] == "code"


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_hs6_with_several_national_codes_is_not_collapsed(package, parts):
    answer_module = load(package, "service.trade_answer_service")
    planned, tariffs, gaps, as_of = state_of(package, parts, HS6_MULTI)
    assert planned["plan"]["direct_tariff"] is True and tariffs[0]["national_count"] > 1
    answer = answer_module.direct_answer(planned["analysis"], tariffs, as_of, gaps, planned["restrictions"])
    assert f"{tariffs[0]['national_count']}개" in answer and "하나로 정하지 않았습니다" in answer


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_official_name_mismatch_is_not_a_direct_answer(package, parts):
    planner, _ = parts(package)
    other = "2026년 12월 18일 기준으로 HSK 3304992000(자동차 부품)을 한국으로 수입할 때 관세율은 얼마인가요?"
    assert planner.direct_analysis(other) is None                                                # L1 도 L2 도 아님


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("question", ["HS 330499 미국 수입 관세율", "HS 330499 한국 수입 관세율과 분류 이유를 설명해 주세요",
                                      "HS 330499와 HS 851822의 한국 수입 관세율 비교", "립스틱 세트 한국 수입 관세율"])
def test_other_questions_are_not_direct(package, question, parts):
    planner, _ = parts(package)
    assert planner.direct_analysis(question) is None


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_no_rate_data_gives_no_template_answer(package, parts):
    answer_module = load(package, "service.trade_answer_service")
    planned, tariffs, gaps, as_of = state_of(package, parts, "2026년 12월 18일 기준 HS 999999 한국 수입 관세율")
    assert answer_module.direct_answer(planned["analysis"], tariffs, as_of, gaps, planned["restrictions"]) is None


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_not_use_territory_never_becomes_direct(package, parts):
    planner, _ = parts(package)
    planned = planner.plan("2026년 12월 18일 기준 HS 330499 미국 수입 관세율") if planner.direct_analysis("HS 330499 미국 수입 관세율") else None
    assert planned is None                                                                       # 한국 외 영역은 L1 자체가 아님(기존 LLM 경로)


@pytest.mark.parametrize("package", PACKAGES)
def test_template_check_failures_are_reported_and_never_pass(package):
    answer_module = load(package, "service.trade_answer_service")
    verify_module = load(package, "service.trade_verification_service")
    rate = {"national_code": "3304992000", "rate_kind": "A", "valid_start": None, "valid_end": None}
    doc = {"id": "TARIFF:KOR:330499", "kind": "tariff", "rates": [rate], "national_count": 1, "shown_count": 1}
    analysis = {"hs_codes": ["3304992000"], "importers": ["KOR"]}
    notice = answer_module.DIRECT_NOTICE
    good = f"입력하신 HS 330499의 한국 수입 관세율은 표에 있습니다. [TARIFF:KOR:330499]\n{notice}"
    assert verify_module.check_direct_answer(good, [doc], analysis, []) == []
    assert verify_module.check_direct_answer(good.replace(notice, ""), [doc], analysis, [])           # 고정 안내 누락
    assert verify_module.check_direct_answer(good.replace("330499]", "330490]"), [doc], analysis, [])  # 근거에 없는 인용
    other = {**doc, "rates": [{**rate, "national_code": "3304991000"}]}
    assert verify_module.check_direct_answer(good, [other], analysis, [])                             # HSK 10자리 정확 일치 아님
    assert verify_module.check_direct_answer(good, [doc], analysis, [{"territory": "KOR"}])           # 정책 제한 있음
    assert verify_module.check_direct_answer(good, [doc, {**doc, "id": "CASE:1", "kind": "case"}], analysis, [])  # 근거 혼합


def decision(package: str, state: dict) -> dict:
    return load(package, "service.trade_supervisor_service").decide(state)


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_supervisor_fallback_happens_once_and_never_bypasses_policy_or_data_errors(package, parts):
    planned, tariffs, gaps, as_of = state_of(package, parts, T03)
    base = {"question": T03, "analysis": planned["analysis"], "reference": planned["reference"], "plan": planned["plan"],
            "restrictions": [], "tariffs": tariffs, "evidence": [], "search_only": False, "answer": "정형 답변",
            "supervisor_steps": 3, "hs_candidates": [], "gaps": [], "target_evidence": {}}
    # 정형 답변 검증 실패 → 모델 답변으로 한 번 전환(복구 횟수는 쓰지 않는다)
    first = decision(package, {**base, "answer_mode": "template", "verification": {"verdict": "unsupported", "problems": ["고정 안내 없음"]}})
    assert first["next_agent"] == "answer_agent" and first["recovery"] == "template_fallback" and first["answer_mode"] == "llm"
    assert first["answer"] is None and first["verification"] is None and "recovery_count" not in first
    # 전환 뒤 모델 답변이 다시 실패하면 기존 규칙대로 재생성 1회, 그다음은 보류(무한 반복 없음)
    again = {**base, "answer_mode": "llm", "recovery": "template_fallback", "verification": {"verdict": "unsupported", "problems": ["x"]}}
    second = decision(package, again)
    assert second["recovery"] == "regenerate" and second["recovery_count"] == 1
    third = decision(package, {**again, "recovery_count": 1, "recovery": "regenerate"})
    assert third["next_agent"] == "finish" and third["status"] == "WITHHELD"
    # 정책 위반·데이터 오류·통과는 전환 대상이 아니다
    for verdict, status in (("policy_violation", "BLOCKED"), ("invalid_data", "WITHHELD"), ("supported", "ANSWERED")):
        result = decision(package, {**base, "answer_mode": "template", "verification": {"verdict": verdict, "problems": []}})
        assert result["next_agent"] == "finish" and result["status"] == status
