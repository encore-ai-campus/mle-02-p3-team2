"""simple_project_graph 의 지금(묶음 Cypher 교체 전) 관계 탐색 결과를 기준값 파일로 저장한다.

읽기 전용 Neo4j 조회만 하고 유료 API 는 부르지 않는다. 교체 전 커밋에서 한 번 실행한다.
    uv run python tests/trade_oracle/bundle_baseline/capture_simple_project_graph_baseline.py
"""

import json                                                                                                     # 기준값 파일 저장
import sys                                                                                                      # 요약 모듈 경로 등록
from pathlib import Path                                                                                        # 저장 위치 계산

sys.path.insert(0, str(Path(__file__).resolve().parent))                                                        # bundle_summary·graph_scenarios 사용 경로

from bundle_summary import CASE_KEYWORD_IDS, ENTRIES, RATE_QUERY, summarize_cases, summarize_fused, summarize_policy, summarize_rates  # 교체 전후가 같은 요약 함수
from graph_scenarios import SCENARIOS, scenario_results, stored_vector                                                         # 교체 전후가 같은 시나리오 함수를 쓴다
from trade_compliance_assistant.simple_project_graph.config import FUSED_TOP_K, MAX_CASES, SEARCH_TOP_K  # 설정 상수
from trade_compliance_assistant.simple_project_graph.repository.trade_repository import TradeRepository  # 지금 경로의 Repository
from trade_compliance_assistant.simple_project_graph.service.trade_graph_search_service import TradeGraphSearchService  # 관계 탐색


def main() -> None:
    repository = TradeRepository()
    results = scenario_results(repository, TradeGraphSearchService(repository))
    policy = repository.load_policy()                                                                           # select_usage_policy
    artifacts = repository.tariff_artifacts(RATE_QUERY["territories"])                                          # select_tariff_artifacts
    keyword_ids = {"CLASSIFICATION_DECISION": CASE_KEYWORD_IDS, "CLASSIFICATION_RULE": []}
    fused = repository.fused_chunks(policy, stored_vector(repository), keyword_ids, SEARCH_TOP_K, FUSED_TOP_K)  # select_fused_chunks
    by_id = {chunk["chunk_id"]: chunk for chunk in repository.load_chunks(policy)}                              # 청크 → 결정 ID 연결 (서비스 코퍼스와 같은 값)
    ids = repository.decision_ids_by_entry(policy, ENTRIES)                                                     # select_decision_ids_by_entry
    ids += [by_id[row["chunk_id"]]["classification_decision_id"] for row in fused["CLASSIFICATION_DECISION"]
            if row["chunk_id"] in by_id and by_id[row["chunk_id"]]["classification_decision_id"]]               # case_documents 의 검색 결정 순서
    picked = list(dict.fromkeys(ids))[:MAX_CASES]
    documents = repository.decision_documents(policy, picked)                                                   # select_decisions
    rates = repository.rates_for(policy, RATE_QUERY["territories"], RATE_QUERY["hs6"], RATE_QUERY["as_of"])     # select_tariff_artifacts + select_rate_codes
    baseline = {"policy": summarize_policy(policy, artifacts), "fused": summarize_fused(fused), "decision_ids": picked,
                "cases": summarize_cases(documents), "rates": summarize_rates(rates), "note": "묶음 Cypher 교체 전(작업 시작 커밋) simple_project_graph 관계 탐색 결과 요약. 읽기 전용, 유료 API 없음.",
                "scenarios": [name for name, *_ in SCENARIOS], "results": results}
    path = Path(__file__).resolve().parent / "simple_project_graph_baseline.json"
    path.write_text(json.dumps(baseline, ensure_ascii=False, indent=1), encoding="utf-8")

    for name, result in results.items():
        print(name, [(step["name"], len(step["entries"])) for step in result["graph"]["traversals"]], result["document_ids"])
    repository.close()


if __name__ == "__main__":
    main()
