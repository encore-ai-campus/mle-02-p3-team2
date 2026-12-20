"""simple_project 의 묶음 쿼리(select_plan_bundle·select_search_bundle) 구조를 확인한다.

DB 없이 확인하는 시험은 Mapper·Repository 의 문장 이름 짝과 설정 플래그 부재를 본다.
실제 실행 시험은 TRADE_TCA_INTEGRATION=1 일 때만 Oracle 을 읽기 전용으로 조회한다. 임베딩은 DB 에 저장된 청크의
벡터를 쓰고(simple_project_mocks.py 의 MockLLM), 유료 API 는 부르지 않는다. 질문 하나가 DB 를 몇 번, 어떤 순서로
부르는지는 TradeRepository.select 를 감싸 문장 이름만 기록해 센다 (조회 결과는 실제 DB 값이다).
교체 전 기준값(bundle_baseline/simple_project_baseline.json)과 같은 결과인지도 확인한다.
"""

import json                                                                                                         # 기준값 파일 읽기
import os                                                                                                           # Oracle 시험의 환경 조건 확인
import re                                                                                                           # Mapper 의 문장 이름을 추출
import sys                                                                                                          # 요약 모듈·접속 도구 경로 등록
from pathlib import Path                                                                                            # 소스·기준값 경로 계산

import pytest                                                                                                       # 시험 도구

sys.path.insert(0, str(Path(__file__).resolve().parent / "bundle_baseline"))                                        # 교체 전후가 같은 요약 함수를 쓰도록 등록

from bundle_summary import (CASE_KEYWORD_IDS, ENTRIES, RATE_QUERY, VECTOR_CHUNK, summarize_cases, summarize_fused,
                            summarize_policy, summarize_rates)                                                      # 교체 전 기준값과 같은 요약
from trade_compliance_assistant.simple_project.config import FUSED_TOP_K, MAX_CASES, SEARCH_TOP_K   # 설정 상수
from trade_compliance_assistant.simple_project.controller.trade_controller import answer_trade_question  # 질문 실행 진입점
from trade_compliance_assistant.simple_project.repository.trade_repository import TradeRepository  # 조회 호출을 기록할 Repository

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project")                                                                                      # 정적 검사 대상 패키지
BASELINE = Path(__file__).resolve().parent / "bundle_baseline" / "simple_project_baseline.json"                     # 교체 전 기준값
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")                        # DB 가 필요한 시험만 표시

KOREA = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}         # 한국 관세율만 묻는 분석
GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱",
         "topics": ["classification"]}                                                                              # 분류만 묻는 분석
MIXED = {"goods": "화장품", "components": ["화장품"], "importers": ["KOR"], "search_query": "기초 화장품",
         "topics": ["classification", "tariff"]}                                                                    # 분류 + 한국 관세율
COMPARE = {"goods": "아동용 손가방", "components": ["손가방"], "search_query": "어린이 손가방 재질",
           "compare_targets": ["방직용 섬유로 만든 손가방", "실리콘으로 만든 손가방"], "topics": ["classification"]}    # 비교 질문


# ==============================================================
# DB 없이 확인
# ==============================================================
# ==============================================================
# Repository 가 부르는 문장 이름이 모두 Mapper 에 있고, 묶음 문장 둘이 실제로 쓰이는지 확인
# ==============================================================
def test_every_called_statement_exists_in_the_mapper():
    mapper = (PACKAGE / "repository" / "trade_repository.sql").read_text(encoding="utf-8")
    declared = set(re.findall(r"^--\s*name:\s*(\w+)\s*$", mapper, flags=re.M))                                      # Mapper 에 선언된 문장 이름
    source = (PACKAGE / "repository" / "trade_repository.py").read_text(encoding="utf-8")
    called = set(re.findall(r'self\.select(?:_\w+)?\(\s*"(\w+)"', source))                                          # Repository 가 이름으로 부르는 문장
    assert called <= declared, called - declared                                                                    # 없는 문장을 부르면 안 된다
    assert {"select_plan_bundle", "select_search_bundle"} <= called                                                 # 묶음 A·B 가 실제 호출 경로에 있다


# ==============================================================
# 옛 경로로 되돌리는 설정 플래그가 없는지 확인 (교체했고 플래그로 남기지 않는다)
# ==============================================================
def test_no_switch_keeps_the_old_path():
    for path in PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"USE_BUNDLE|BUNDLE_QUERY|BUNDLE_ENABLED|LEGACY_QUERY", text), path.name              # 옛 경로 전환용 플래그 이름


# ==============================================================
# 실제 Oracle (읽기 전용)
# ==============================================================
# ==============================================================
# TradeRepository.select 가 부르는 문장 이름을 기록하되 실제 조회는 그대로 실행하는 감시자
# ==============================================================
@pytest.fixture
def select_log(monkeypatch):
    calls: list[str] = []                                                                                           # 호출된 문장 이름(순서대로)
    real = TradeRepository.select                                                                                   # 실제 조회 메서드

    def select(self, name, parameters=None):
        calls.append(name)                                                                                          # 이름만 기록하고 결과는 DB 값 그대로
        return real(self, name, parameters)

    monkeypatch.setattr(TradeRepository, "select", select)
    return calls


# ==============================================================
# 같은 질문을 두 번 실행해 두 번째의 DB 호출 순서를 돌려준다
# 첫 번째 실행이 기준 정보(영역·출처)와 검색 대상(청크·품명)을 읽어 두므로 두 번째는 질문 하나의 호출만 남는다.
# ==============================================================
def calls_of(mock_llm, select_log: list[str], question: str, analysis: dict, **options) -> list[str]:
    mock_llm.analysis = analysis
    answer_trade_question(question, **options)                                                                      # 초기화 호출을 끝내기 위한 첫 실행
    select_log.clear()
    mock_llm.analysis = analysis
    answer_trade_question(question, **options)                                                                      # 측정하는 실행
    return list(select_log)


# ==============================================================
# 관세율만 묻는 질문: 묶음 A → 관세율 → 끝 정책 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize("rules_only", [True, False], ids=["L1 규칙 분석", "분석 LLM"])
def test_tariff_only_question_takes_three_calls(mock_llm, select_log, rules_only):
    if rules_only:
        mock_llm.fail("QuestionAnalysis")                                                                           # 코드 규칙(L1)으로 분석
    calls = calls_of(mock_llm, select_log, "330499 를 한국으로 수입하면 관세율은?", KOREA, search_only=True)
    assert calls == ["select_plan_bundle", "select_rates", "select_usage_policy"]


# ==============================================================
# 분류만 묻는 질문: 묶음 A → 묶음 B → 끝 정책 확인
# ==============================================================
@needs_oracle
def test_classification_question_takes_three_calls(mock_llm, select_log):
    calls = calls_of(mock_llm, select_log, "립스틱은 어떤 HS 코드인가요?", GOODS, search_only=True)
    assert calls == ["select_plan_bundle", "select_search_bundle", "select_usage_policy"]


# ==============================================================
# 분류 + 관세율 질문: 묶음 A → 묶음 B → 관세율 → 끝 정책 확인
# ==============================================================
@needs_oracle
def test_classification_with_tariff_takes_four_calls(mock_llm, select_log):
    calls = calls_of(mock_llm, select_log, "화장품의 HS 코드와 한국 수입 관세율은?", MIXED, search_only=True)
    assert calls == ["select_plan_bundle", "select_search_bundle", "select_rates", "select_usage_policy"]


# ==============================================================
# 비교 질문: 검색어별 순위를 Python 이 합치고 품명을 대조해야 해서 묶음 B 대신 지금 경로를 쓴다
# ==============================================================
@needs_oracle
def test_comparison_question_keeps_the_per_query_path(mock_llm, select_log):
    calls = calls_of(mock_llm, select_log, "아이 손가방은 천과 실리콘의 번호가 다른가요?", COMPARE, search_only=True)
    assert calls[0] == "select_plan_bundle" and calls[-1] == "select_usage_policy"
    assert "select_search_bundle" not in calls
    assert calls.count("select_fused_chunks") == 3                                                                 # 일반 검색어 + 비교 대상 둘
    assert "select_decisions" in calls


# ==============================================================
# 근거 부족 재검색(wider)도 묶음 B 를 쓰지 않고 검색어별 경로로 다시 찾는다
# ==============================================================
@needs_oracle
def test_research_after_insufficient_evidence_uses_the_per_query_path(mock_llm, select_log):
    mock_llm.verdicts = ["insufficient", "supported"]                                                              # 첫 검증은 근거 부족, 재검색 뒤 통과
    mock_llm.analysis = GOODS
    answer_trade_question("립스틱은 어떤 HS 코드인가요?")                                                          # 초기화 호출을 끝내기 위한 첫 실행
    select_log.clear()
    mock_llm.verdicts = ["insufficient", "supported"]
    answer_trade_question("립스틱은 어떤 HS 코드인가요?")
    first = select_log.index("select_search_bundle")                                                               # 첫 검색은 묶음 B
    assert select_log.count("select_search_bundle") == 1                                                           # 재검색은 묶음 B 가 아니다
    assert "select_fused_chunks" in select_log[first:]                                                             # 재검색은 검색어별 순위 조회
    assert select_log[0] == "select_plan_bundle" and select_log[-1] == "select_usage_policy"


# ==============================================================
# 교체 전 기준값과 새 경로의 결과가 같은지 확인 (정책·원천, 청크 순위, 결정 ID·순서·원문, 세율 행)
# ==============================================================
@needs_oracle
def test_bundle_results_equal_the_baseline_from_before_the_replacement():
    sys.path.insert(0, str(PACKAGE.parents[2] / "database" / "oracle" / "tools"))
    from capture_simple_project_baseline import stored_vector                                                       # 저장 청크의 임베딩(임베딩 API 호출 없음)

    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    repository = TradeRepository()

    try:
        policy, artifacts = repository.plan_bundle(RATE_QUERY["territories"])                                      # 묶음 A
        assert summarize_policy(policy, artifacts) == baseline["policy"]
        assert policy.signature == repository.load_policy().signature                                              # 요청 끝 재확인의 서명과 같다
        keyword_ids = {"CLASSIFICATION_DECISION": CASE_KEYWORD_IDS, "CLASSIFICATION_RULE": []}
        fused, decisions = repository.search_bundle(policy, stored_vector(), keyword_ids, SEARCH_TOP_K, FUSED_TOP_K, ENTRIES, MAX_CASES)  # 묶음 B
        assert summarize_fused(fused) == baseline["fused"]
        documents = repository.decision_cases(decisions)
        assert [row["classification_decision_id"] for row in decisions] == baseline["decision_ids"]                # 연번 결정이 먼저, 그다음 검색 순위
        assert summarize_cases(documents) == baseline["cases"]
        rates = repository.rates_for(policy, RATE_QUERY["territories"], RATE_QUERY["hs6"], RATE_QUERY["as_of"], artifacts)
        assert summarize_rates(rates) == baseline["rates"]
    finally:
        repository.close()


# ==============================================================
# 원천 목록을 넘기지 않은 rates_for 도 같은 세율을 낸다 (목록에 없는 영역만 원천을 다시 읽는다)
# ==============================================================
@needs_oracle
def test_rates_for_reads_missing_sources_only_when_needed(select_log):
    repository = TradeRepository()

    try:
        policy, artifacts = repository.plan_bundle(["KOR"])
        select_log.clear()
        given = repository.rates_for(policy, ["KOR"], ["330499"], RATE_QUERY["as_of"], artifacts)
        assert select_log == ["select_rates"]                                                                      # 원천을 넘기면 select_tariff_artifacts 를 다시 부르지 않는다
        select_log.clear()
        alone = repository.rates_for(policy, ["KOR"], ["330499"], RATE_QUERY["as_of"])
        assert select_log == ["select_tariff_artifacts", "select_rates"]                                           # 넘기지 않으면 지금처럼 원천을 읽는다
        assert summarize_rates(given) == summarize_rates(alone)
    finally:
        repository.close()
