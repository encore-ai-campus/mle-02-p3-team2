"""simple_project_graph 의 관계 탐색(explore) 결과를 시나리오별 요약값으로 만든다 (묶음 Cypher 교체 전후 비교용).

교체 전 커밋에서 capture_simple_project_graph_baseline.py 로 한 번 저장하고, 교체 후 같은 함수로 다시 만들어 비교한다.
읽기 전용 Neo4j 조회만 하고 유료 API 는 부르지 않는다.
"""

from bundle_summary import CASE_KEYWORD_IDS, ENTRIES, RATE_QUERY, digest, summarize_cases                                                              # 요약 함수는 simple_project 기준값과 같은 것을 쓴다
from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import QuestionAnalysis  # 분석 스키마
from trade_compliance_assistant.simple_project_graph.service.trade_graph_search_service import TradeGraphSearchService  # 관계 탐색 Service

VECTOR_CHUNK_ID = "20261211_000001:1"                                                                           # 질문 벡터 대신 쓰는 저장 청크 (Neo4j 의 같은 청크 노드 임베딩)
ALL_TRAVERSALS = ["reclassification", "same_hs6", "same_rule", "hs_hierarchy"]                                  # Planner 가 낼 수 있는 탐색 전부 (계획 순서)

# (시나리오 이름, 질문, 분석 값, 근거로 이미 읽은 사례 연번, 탐색 계획)
SCENARIOS = [
    ("same_hs6_563", "연번 563과 같은 HS6로 결정된 사례", {"entry_numbers": [563]}, [563], ["same_hs6"]),
    ("reclass_same_hs6_617", "연번 617의 재변경과 같은 HS6 사례", {"entry_numbers": [617]}, [617], ["reclassification", "same_hs6"]),
    ("reclass_200", "연번 200의 재변경 후보와 같은 규정 사례", {"entry_numbers": [200]}, [200], ["reclassification", "same_hs6", "same_rule"]),
    ("all_four_563", "연번 563 이 인용한 통칙 제1호와 같은 사례, 3304 아래 결정", {"entry_numbers": [563], "hs_codes": ["3304"]},
     [563], ALL_TRAVERSALS),
    ("question_rule", "해석에 관한 통칙 제3호를 인용한 결정", {}, [1, 3], ["same_rule", "same_hs6", "hs_hierarchy"]),
    ("auto_start_from_cases", "비슷한 사례의 관계", {}, [1, 3, 6, 12], ALL_TRAVERSALS),
    ("no_start", "시작 정보 없음", {}, [], ["reclassification", "same_rule"]),
]


# ==============================================================
# 탐색 경로 목록의 요약 (탐색별 연번·결정 ID 순서, 경로 해시)
# ==============================================================
def summarize_graph(graph: dict) -> dict:
    return {"status": graph["status"], "start_entries": graph["start_entries"],
            "traversals": [{"name": step["name"], "skipped": step.get("skipped"),
                            "entries": [path["entry_no"] for path in step["paths"]],
                            "decision_ids": [path["decision_id"] for path in step["paths"]],
                            "evidence_ids": [path.get("evidence_id") for path in step["paths"]],
                            "paths_digest": digest(step["paths"])} for step in graph["traversals"]]}


# ==============================================================
# 시나리오마다 explore 를 실행해 요약값 사전을 만든다
# ==============================================================
def scenario_results(repository, service: TradeGraphSearchService) -> dict:
    policy = repository.load_policy()                                                                           # 정책 한 번 (모든 시나리오 공유)
    results: dict[str, dict] = {}

    for name, question, values, case_entries, traversals in SCENARIOS:
        ids = repository.decision_ids_by_entry(policy, case_entries)                                            # 근거로 이미 읽은 사례
        cases = repository.decision_documents(policy, ids)
        analysis = QuestionAnalysis(**values)
        found = service.explore(question, analysis, cases, traversals, policy)
        results[name] = {"graph": summarize_graph(found["graph"]), "documents": summarize_cases(found["graph_documents"]),
                         "document_ids": [doc["id"] for doc in found["graph_documents"]]}
    return results


# ==============================================================
# 저장 청크 노드의 임베딩을 질문 벡터로 읽기 (임베딩 API 를 부르지 않는다. 읽기 전용 세션)
# ==============================================================
def stored_vector(repository) -> list[float]:
    from neo4j import READ_ACCESS

    session = repository.session
    with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:
        record = neo4j_session.execute_read(lambda tx: tx.run("MATCH (q:TCA_CHUNK {chunk_id: $id}) RETURN q.embedding AS v", id=VECTOR_CHUNK_ID).single())
    return list(record["v"])
