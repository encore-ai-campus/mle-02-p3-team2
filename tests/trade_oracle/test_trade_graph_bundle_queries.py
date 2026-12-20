"""simple_project_graph 의 묶음 Cypher(select_plan_bundle·select_search_bundle·select_graph_bundle) 구조를 확인한다.

DB 없이 확인하는 시험은 Mapper·Repository 의 문장 이름 짝, 지운 문장·메서드의 부재, 설정 플래그 부재를 본다.
실제 실행 시험은 TRADE_TCA_INTEGRATION=1 과 TRADE_NEO4J_INTEGRATION=1 일 때만 Neo4j 를 읽기 전용으로 조회한다.
유료 API 는 부르지 않는다(임베딩·LLM 응답은 승인된 MockLLM). 질문 하나가 DB 를 몇 번, 어떤 순서로 부르는지는
TradeRepository.select 를 감싸 문장 이름만 기록해 센다 (조회 결과는 실제 DB 값이다).
교체 전 기준값(bundle_baseline/simple_project_graph_baseline.json)과 같은 결과인지도 확인한다.
"""

import json                                                                                                         # 기준값 파일 읽기
import os                                                                                                           # Neo4j 시험의 환경 조건 확인
import re                                                                                                           # Mapper 의 문장 이름을 추출
import sys                                                                                                          # 요약 모듈 경로 등록
from pathlib import Path                                                                                            # 소스·기준값 경로 계산

import pytest                                                                                                       # 시험 도구

sys.path.insert(0, str(Path(__file__).resolve().parent / "bundle_baseline"))                                        # 교체 전후가 같은 요약 함수를 쓰도록 등록

from bundle_summary import (CASE_KEYWORD_IDS, ENTRIES, RATE_QUERY, plain, summarize_cases, summarize_fused,
                            summarize_policy, summarize_rates)                                                      # 교체 전 기준값과 같은 요약
from graph_scenarios import ALL_TRAVERSALS, SCENARIOS, scenario_results, stored_vector                              # 관계 탐색 시나리오와 저장 청크 벡터
from test_trade_tca_simple_project_graph import GOODS, RECLASS, RECLASS_Q, SAME, TARIFF, ask, llm                    # 그래프 시험의 MockLLM 조립과 질문 입력 (llm 은 Fixture)
from trade_compliance_assistant.simple_project_graph.config import FUSED_TOP_K, MAX_CASES, SEARCH_TOP_K  # 설정 상수
from trade_compliance_assistant.simple_project_graph.repository.trade_repository import TradeRepository  # 조회 호출을 기록할 Repository
from trade_compliance_assistant.simple_project_graph.service.trade_graph_search_service import TradeGraphSearchService  # 관계 탐색 Service

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project_graph")                                                                                # 정적 검사 대상 패키지
BASELINE = Path(__file__).resolve().parent / "bundle_baseline" / "simple_project_graph_baseline.json"               # 교체 전 기준값
needs_db = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1" or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
                              reason="TRADE_TCA_INTEGRATION=1, TRADE_NEO4J_INTEGRATION=1 일 때만 실제 Neo4j 를 조회")  # DB 가 필요한 시험만 표시


# ==============================================================
# DB 없이 확인
# ==============================================================
# ==============================================================
# Repository 가 부르는 문장 이름이 모두 Mapper 에 있고, 묶음 문장 셋이 실제로 쓰이는지 확인
# ==============================================================
def test_every_called_statement_exists_in_the_mapper():
    mapper = (PACKAGE / "repository" / "trade_repository.cypher").read_text(encoding="utf-8")
    declared = set(re.findall(r"^//\s*name:\s*(\w+)\s*$", mapper, flags=re.M))                                      # Mapper 에 선언된 문장 이름
    source = (PACKAGE / "repository" / "trade_repository.py").read_text(encoding="utf-8")
    called = set(re.findall(r'self\.select(?:_\w+)?\(\s*"(\w+)"', source))                                          # Repository 가 이름으로 부르는 문장
    assert called <= declared, called - declared                                                                    # 없는 문장을 부르면 안 된다
    assert {"select_plan_bundle", "select_search_bundle", "select_graph_bundle"} <= called                          # 묶음 A·B·D 가 실제 호출 경로에 있다


# ==============================================================
# 교체로 쓸모가 없어진 개별 탐색 문장·메서드가 남아 있지 않은지 확인
# ==============================================================
def test_individual_traversal_statements_and_method_are_gone():
    mapper = (PACKAGE / "repository" / "trade_repository.cypher").read_text(encoding="utf-8")
    declared = set(re.findall(r"^//\s*name:\s*(\w+)\s*$", mapper, flags=re.M))
    assert not declared & {"reclassification", "same_hs6", "same_rule", "hs_hierarchy"}                             # 탐색 이름의 개별 문장 삭제
    assert "def traverse(" not in (PACKAGE / "repository" / "trade_repository.py").read_text(encoding="utf-8")


# ==============================================================
# 옛 경로로 되돌리는 설정 플래그가 없는지 확인 (교체했고 플래그로 남기지 않는다)
# ==============================================================
def test_no_switch_keeps_the_old_path():
    for path in PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"USE_BUNDLE|BUNDLE_QUERY|BUNDLE_ENABLED|LEGACY_QUERY", text), path.name              # 옛 경로 전환용 플래그 이름


# ==============================================================
# 실제 Neo4j (읽기 전용)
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
def calls_of(llm, select_log: list[str], question: str, analysis: dict) -> list[str]:
    ask(llm, question, analysis, search_only=True)                                                                  # 초기화 호출을 끝내기 위한 첫 실행
    select_log.clear()
    ask(llm, question, analysis, search_only=True)                                                                  # 측정하는 실행
    return list(select_log)


# ==============================================================
# 관세율만 묻는 질문: 묶음 A → 관세율 → 끝 정책 확인
# ==============================================================
@needs_db
def test_tariff_only_question_takes_three_calls(llm, select_log):
    assert calls_of(llm, select_log, "330499 를 한국으로 수입하면 관세율은?", TARIFF) == ["select_plan_bundle", "select_rate_codes", "select_usage_policy"]


# ==============================================================
# 분류만 묻는 질문: 묶음 A → 묶음 B → 끝 정책 확인
# ==============================================================
@needs_db
def test_classification_question_takes_three_calls(llm, select_log):
    assert calls_of(llm, select_log, "립스틱은 어떤 HS 코드인가요?", GOODS) == ["select_plan_bundle", "select_search_bundle", "select_usage_policy"]


# ==============================================================
# 관계 질문(탐색 1종): 묶음 A → 묶음 B → 묶음 D → 끝 정책 확인
# ==============================================================
@needs_db
@pytest.mark.parametrize("question, analysis", [(RECLASS_Q, RECLASS), ("연번 473 과 같은 HS 코드로 결정한 다른 사례는?", SAME)],
                         ids=["재변경", "같은 HS6"])
def test_relationship_question_takes_four_calls(llm, select_log, question, analysis):
    assert calls_of(llm, select_log, question, analysis) == ["select_plan_bundle", "select_search_bundle", "select_graph_bundle", "select_usage_policy"]


# ==============================================================
# 탐색이 여러 종류여도 묶음 D 는 한 번만 부른다
# ==============================================================
@needs_db
def test_four_traversals_take_one_graph_call(select_log):
    repository = TradeRepository()

    try:
        policy = repository.load_policy()
        select_log.clear()
        from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import QuestionAnalysis

        analysis = QuestionAnalysis(entry_numbers=[563], hs_codes=["3304"])
        cases = repository.decision_documents(policy, repository.decision_ids_by_entry(policy, [563]))
        select_log.clear()
        result = TradeGraphSearchService(repository).explore("연번 563 의 통칙 제1호", analysis, cases, ALL_TRAVERSALS, policy)
        assert select_log == ["select_graph_bundle"]                                                                # 탐색 4종 + 도착 결정 원문이 한 번의 조회
        assert result["graph"]["status"] == "DONE" and len(result["graph"]["traversals"]) == 4
    finally:
        repository.close()


# ==============================================================
# 교체 전 기준값과 새 경로의 결과가 같은지 확인 (정책·원천, 청크 순위, 결정 ID·순서·원문, 세율 행)
# ==============================================================
@needs_db
def test_search_bundles_equal_the_baseline_from_before_the_replacement():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    repository = TradeRepository()

    try:
        policy, artifacts = repository.plan_bundle(RATE_QUERY["territories"])                                      # 묶음 A
        assert summarize_policy(policy, artifacts) == baseline["policy"]
        assert policy.signature == repository.load_policy().signature                                              # 요청 끝 재확인의 서명과 같다
        keyword_ids = {"CLASSIFICATION_DECISION": CASE_KEYWORD_IDS, "CLASSIFICATION_RULE": []}
        fused, decisions = repository.search_bundle(policy, stored_vector(repository), keyword_ids, SEARCH_TOP_K, FUSED_TOP_K, ENTRIES, MAX_CASES)  # 묶음 B
        assert summarize_fused(fused) == baseline["fused"]
        assert [row["classification_decision_id"] for row in decisions] == baseline["decision_ids"]                # 연번 결정이 먼저, 그다음 검색 순위
        assert summarize_cases(repository.decision_cases(decisions)) == baseline["cases"]
        rates = repository.rates_for(policy, RATE_QUERY["territories"], RATE_QUERY["hs6"], RATE_QUERY["as_of"], artifacts)
        assert summarize_rates(rates) == baseline["rates"]
    finally:
        repository.close()


# ==============================================================
# 관계 탐색 시나리오마다 경로 순서·고른 도착 결정·원문·근거 ID 연결이 교체 전과 같은지 확인
# 탐색이 둘 이상인 시나리오(reclass_200, all_four_563)가 탐색 종류를 번갈아 고르는 순서(GRAPH_PICK)를 확인한다.
# ==============================================================
@needs_db
def test_graph_bundle_equals_the_individual_traversals_from_before_the_replacement():
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    repository = TradeRepository()

    try:
        results = plain(scenario_results(repository, TradeGraphSearchService(repository)))
    finally:
        repository.close()
    assert list(results) == baseline["scenarios"]
    for name, expected in baseline["results"].items():
        assert json.loads(json.dumps(results[name])) == expected, name
    picks = {name: result["document_ids"] for name, result in results.items()}
    assert picks["all_four_563"] == ["CASE:577", "CASE:376", "CASE:133", "CASE:578"]                               # 같은 HS6·같은 규정·HS 계층이 번갈아 나온다
    assert len([name for name, *_ in SCENARIOS]) == len(baseline["scenarios"])


# ==============================================================
# 원천 목록을 넘기지 않은 rates_for 도 같은 세율을 낸다 (목록에 없는 영역만 원천을 다시 읽는다)
# ==============================================================
@needs_db
def test_rates_for_reads_missing_sources_only_when_needed(select_log):
    repository = TradeRepository()

    try:
        policy, artifacts = repository.plan_bundle(["KOR"])
        select_log.clear()
        given = repository.rates_for(policy, ["KOR"], ["330499"], RATE_QUERY["as_of"], artifacts)
        assert select_log == ["select_rate_codes"]                                                                 # 원천을 넘기면 select_tariff_artifacts 를 다시 부르지 않는다
        select_log.clear()
        alone = repository.rates_for(policy, ["KOR"], ["330499"], RATE_QUERY["as_of"])
        assert select_log == ["select_tariff_artifacts", "select_rate_codes"]                                      # 넘기지 않으면 지금처럼 원천을 읽는다
        assert summarize_rates(given) == summarize_rates(alone)
    finally:
        repository.close()
