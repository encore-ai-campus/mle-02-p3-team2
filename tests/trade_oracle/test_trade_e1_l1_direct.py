"""L1 경량 경로(HS·HSK 코드로 한국 수입 관세율만 묻는 질문의 분석 LLM 생략)를 4개 Oracle 패키지에서 확인한다.

Mock·Stub 없이 실제 규칙 함수와 실제 클래스를 쓴다. 규칙 시험은 외부 접속이 없다. 괄호 설명의 공식 품명 확인과 Planner 연결은
TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 읽기 전용으로 조회하며, 그 시험은 유료 API 를 호출하지 않는다
(L1 이 아닌 질문은 분석 LLM 경로로 가므로 이 시험에서는 호출 전에 direct_analysis 가 None 인지만 확인한다).
"""

import importlib
import os

import pytest
from openai import OpenAI

from common.query_log_config import load_project_environment

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
T03 = "2026년 12월 18일 기준으로 HSK 3304992000(메이크업용 제품류)을 한국으로 수입할 때 관세율은 얼마인가요?"
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1", reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.{module}")


# 질문과 읽은 결과(코드, 괄호 설명). None 이면 기존 질문 분석 LLM 경로로 가야 한다.
APPLIES = [
    ("HS 330499 한국 수입 관세율 알려주세요", ("330499", "")),
    ("한국으로 수입할 때 HS 3304.99 관세율은?", ("330499", "")),
    ("2026-12-18 기준 851822 한국 수입 세율", ("851822", "")),
    ("2026년 12월 18일 기준으로 HSK 3304.99-2000 한국으로 수입할 때 관세율은 얼마인가요?", ("3304992000", "")),
    (T03, ("3304992000", "메이크업용 제품류")),
]
EXCLUDED = [
    ("HS 330499 미국 수입 관세율", "다른 나라"),
    ("HS 330499 한국 수출 관세율", "수출 방향"),
    ("HS 330499 영국 수입 관세율", "미지원 나라"),
    ("HS 330499 한국 수입 관세율 알려주세요 그리고 분류도", "분류 요청"),
    ("HS 330499와 851822 한국 수입 관세율", "복수 코드"),
    ("HS 330499 한국 수입 관세율과 851830 비교", "비교"),
    ("HS 330499 한국 수입 관세율 세트", "세트"),
    ("HSK 3304992000(세트) 한국 수입 관세율", "세트 설명"),
    ("HS 3304 한국 수입 관세율", "4자리 호"),
    ("HS 33049920 한국 수입 관세율", "8자리"),
    ("현재 HS 330499 한국 수입 관세율", "현재 표현(기준일 불명확)"),
    ("연번 617 HS 330499 한국 수입 관세율", "연번 지정"),
    ("블루투스 이어폰 HS 330499 한국 수입 관세율", "물품 설명"),
    ("HS 330499 한국 수입 관세율 FTA 적용돼요?", "협정 적용 판단"),
    ("HS 330499 (메이크업) (기타) 한국 수입 관세율", "괄호 둘"),
    ("한국 수입 관세율", "코드 없음"),
    ("이 물건 한국으로 수입하면 관세가 얼마예요?", "코드 없음"),
    ("HS 330499 한국 관세율", "수입 방향 없음"),
    ("HS 330499 한국 수입", "조회 목적 없음"),
]


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("question,expected", APPLIES)
def test_l1_reads_code_and_description_for_clear_korea_import_tariff_questions(package, question, expected):
    query = load(package, "service.question_analysis_service").direct_tariff_query(question)
    assert query is not None and (query["code"], query["description"]) == expected


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("question,reason", EXCLUDED)
def test_l1_is_not_used_when_any_condition_is_unclear(package, question, reason):
    assert load(package, "service.question_analysis_service").direct_tariff_query(question) is None, reason


@pytest.mark.parametrize("package", PACKAGES)
def test_l1_analysis_keeps_the_existing_structure_and_plans_only_a_tariff_lookup(package):
    module = load(package, "service.question_analysis_service")
    query = module.direct_tariff_query(T03)
    analysis = module.direct_tariff_analysis(query)
    assert isinstance(analysis, module.QuestionAnalysis)                                           # 기존 QuestionAnalysis 구조 그대로
    assert (analysis.hs_codes, analysis.importers, analysis.topics) == (["3304992000"], ["KOR"], ["tariff"])
    assert analysis.in_scope and analysis.components == ["메이크업용 제품류"] and not analysis.unsupported_countries
    assert not analysis.compare_targets if hasattr(analysis, "compare_targets") else True
    judgment = load(package, "service.trade_classification_service").judge(analysis)
    assert (judgment["kind"], judgment["stance"]) == ("single", "DETERMINED")                      # 분류 판단 조건은 기존 단일 물품과 같음


@pytest.mark.parametrize("package", PACKAGES)
def test_hs6_code_is_passed_through_without_choosing_one_detail_code(package):
    module = load(package, "service.question_analysis_service")
    analysis = module.direct_tariff_analysis(module.direct_tariff_query("HS 330499 한국 수입 관세율 알려주세요"))
    assert analysis.hs_codes == ["330499"] and analysis.components == []                           # 6자리 그대로 → 세번은 SQL 이 모두 조회


# ==============================================================
# 실제 Oracle(읽기 전용): Planner 연결, 공식 품명 확인, 정책 유지
# ==============================================================
@pytest.fixture
def planner_of(monkeypatch):
    load_project_environment()
    monkeypatch.setenv("OPENAI_API_KEY", "not-used-in-tests")
    resources = []

    def make(package: str):
        repository = load(package, "repository.trade_repository").TradeRepository()
        search = load(package, "service.trade_search_service").TradeSearchService(OpenAI(api_key="not-used-in-tests"), repository)
        planner = load(package, "service.trade_planner_service").TradePlannerService(search.client if hasattr(search, "client") else None, search)
        resources.append(repository)
        return planner, search

    yield make

    for repository in resources:
        close = getattr(repository, "close", None)
        if close:
            close()


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_planner_uses_l1_without_any_llm_call_and_keeps_policy_and_plan(package, planner_of):
    planner, search = planner_of(package)
    performance = load(package, "performance")
    record = performance.start_performance("l1-test", kind="check")
    planned = planner.plan(T03)                                                                    # 공식 품명 확인까지 실제 Oracle 로 수행
    assert record.llm_calls == 0 and record.llm_failed == 0                                        # 분석 LLM 이 한 번도 호출되지 않음
    assert planned["analysis"]["hs_codes"] == ["3304992000"] and planned["analysis"]["search_query"] == "3304992000"
    assert planned["reference"]["evaluated_date"] == "20261218" and planned["restrictions"] == []
    assert planned["plan"]["tariff"] is True and planned["plan"]["search"] is False and planned["plan"]["hs_selection"] is False
    rows = search.tariffs(load(package, "service.question_analysis_service").QuestionAnalysis(**planned["analysis"]), [], "20261218")[0]
    assert [doc["national_count"] for doc in rows] == [1]                                          # 기존 경로와 같이 HSK 10자리로 좁혀 조회


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_hs6_lookup_shows_every_detail_code_not_one_arbitrary_code(package, planner_of):
    planner, search = planner_of(package)
    analysis = planner.direct_analysis("2026년 12월 18일 기준 HS 330499 한국 수입 관세율은 얼마인가요?")
    assert analysis is not None
    documents = search.tariffs(analysis, [], "20261218")[0]
    assert [doc["national_count"] for doc in documents] == [4]                                     # 세부 번호 4개 모두


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("question", [
    "2026년 12월 18일 기준으로 HSK 3304992000(블루투스 이어폰)을 한국으로 수입할 때 관세율은 얼마인가요?",   # 공식 품명이 아닌 설명
    "2026년 12월 18일 기준으로 HSK 3304992000(세트)을 한국으로 수입할 때 관세율은 얼마인가요?",             # 세트 설명
    "2026년 12월 18일 기준으로 HSK 3304992000(메이크업용)을 한국으로 수입할 때 관세율은 얼마인가요?",        # 일부만 같은 설명
])
def test_description_that_is_not_the_official_name_goes_to_the_llm_path(package, question, planner_of):
    planner, _ = planner_of(package)
    assert planner.direct_analysis(question) is None


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_official_name_of_another_code_is_not_accepted(package, planner_of):
    planner, search = planner_of(package)
    assert search.is_official_name("3304992000", "메이크업용 제품류", "20261218") is True
    assert search.is_official_name("8518220000", "메이크업용 제품류", "20261218") is False        # 코드와 맞지 않는 설명
    assert search.is_official_name("3304992000", "", "20261218") is False                          # 빈 설명은 인정하지 않음


# ==============================================================
# 같은 요청 안의 관세율 조회 재사용(공식 품명 확인 → Data Agent). 실제 Oracle 읽기 전용
# ==============================================================
def sql_calls_of(package: str, work) -> tuple[int, object]:
    record = load(package, "performance").start_performance("reuse-test", kind="check")
    result = work()
    return record.sql_calls + record.cypher_calls, result                                          # Oracle 패키지는 SQL, Neo4j 패키지는 Cypher 실행 횟수로 센다(한쪽은 항상 0)


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_rates_read_for_the_official_name_are_reused_by_the_tariff_lookup(package, planner_of):
    module = load(package, "service.question_analysis_service")

    def lookup(forget: bool):
        planner, search = planner_of(package)

        def work():
            planned = planner.plan(T03)                                                            # 공식 품명 확인에서 세율 행을 한 번 읽음
            if forget:
                search._last_rates = None                                                          # 재사용이 없던 이전 동작을 같은 요청에서 재현
            return search.tariffs(module.QuestionAnalysis(**planned["analysis"]), [], "20261218")

        return sql_calls_of(package, work), search

    (reused_calls, (reused_docs, _)), search = lookup(forget=False)
    (fresh_calls, (fresh_docs, _)), _ = lookup(forget=True)
    assert reused_calls < fresh_calls                                                              # 중복 조회(세율 + 원천 파일 확인 SQL)가 줄어든다
    expected_savings = 2 if package in {"simple", "simple_graph"} else 1                           # 기준형은 원천·세율 조회, Project 계열은 묶음 A 이후 세율 조회만 줄어든다
    assert fresh_calls - reused_calls == expected_savings
    assert reused_docs == fresh_docs                                                               # 관세율 표 내용은 완전히 같다
    assert search._last_rates[0][0] == search.policy.signature                                     # 조회 조건에 데이터 사용 정책 서명이 포함됨


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_rates_are_read_again_when_the_query_conditions_differ(package, planner_of):
    _, search = planner_of(package)
    first = search.read_rates(["KOR"], ["330499"], "20261218")
    calls, same = sql_calls_of(package, lambda: search.read_rates(["KOR"], ["330499"], "20261218"))
    assert calls == 0 and same is first                                                            # 같은 조건은 SQL 없이 재사용
    for territories, codes, as_of in ((["KOR"], ["330499"], "20260101"), (["KOR"], ["851822"], "20261218"),
                                      (["KOR", "USA"], ["330499"], "20261218")):
        calls, _ = sql_calls_of(package, lambda: search.read_rates(territories, codes, as_of))
        assert calls > 0                                                                           # 기준일·HS·영역 중 하나라도 다르면 Oracle 을 다시 조회


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_a_new_request_never_inherits_rates_from_another_request(package, planner_of):
    _, first = planner_of(package)
    first.read_rates(["KOR"], ["330499"], "20261218")
    _, second = planner_of(package)
    assert first._last_rates is not None and second._last_rates is None                            # 요청 간 공유 캐시 없음


@needs_oracle
@pytest.mark.parametrize("package", PACKAGES)
def test_rates_are_read_again_when_the_data_usage_policy_signature_changes(package, planner_of):
    _, search = planner_of(package)
    search.read_rates(["KOR"], ["330499"], "20261218")
    rows = [dict(row) for row in search.repository.select("select_usage_policy")]                  # 실제 Oracle 정책 행(읽기 전용)을 복사
    rows[0]["policy_note"] = "서명만 바꾸는 표식"                                                     # 값 하나만 달라진 같은 정책
    changed = load(package, "service.data_usage_service").DataUsagePolicy(rows)
    assert changed.signature != search.policy.signature                                            # 정책 값이 하나라도 달라지면 서명이 달라진다
    search._policy = changed
    calls, _ = sql_calls_of(package, lambda: search.read_rates(["KOR"], ["330499"], "20261218"))
    assert calls > 0                                                                               # 서명이 바뀌면 같은 HS·기준일이어도 Oracle 을 다시 조회
    calls, _ = sql_calls_of(package, lambda: search.read_rates(["KOR"], ["330499"], "20261218"))
    assert calls == 0                                                                              # 바뀐 서명으로 읽은 뒤에는 같은 조건이면 다시 재사용
