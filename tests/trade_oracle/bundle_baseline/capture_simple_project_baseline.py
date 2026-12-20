"""simple_project 의 지금(묶음 쿼리 교체 전) 조회 경로 결과를 기준값 파일로 저장한다.

읽기 전용 Oracle 조회만 하고 유료 API 는 부르지 않는다. 질문 벡터 대신 저장 청크 20261211_000001:1 의 임베딩을 쓴다.
교체 전 커밋에서 한 번 실행해 simple_project_baseline.json 을 만든다.
    uv run python tests/trade_oracle/bundle_baseline/capture_simple_project_baseline.py
"""

import json                                                                                                     # 기준값 파일 저장
import sys                                                                                                      # 접속 도구·요약 모듈 경로 등록
from pathlib import Path                                                                                        # 저장소 기준 경로 계산

ROOT = Path(__file__).resolve().parents[3]                                                                      # 저장소 루트
sys.path.insert(0, str(ROOT / "database" / "oracle" / "tools"))                                                 # connect_app 사용 경로
sys.path.insert(0, str(Path(__file__).resolve().parent))                                                        # bundle_summary 사용 경로

from bundle_summary import (CASE_KEYWORD_IDS, ENTRIES, RATE_QUERY, VECTOR_CHUNK, summarize_cases, summarize_fused,
                            summarize_policy, summarize_rates)                                                  # 교체 전후가 같은 요약 함수를 쓴다
from trade_compliance_assistant.simple_project.config import FUSED_TOP_K, MAX_CASES, SEARCH_TOP_K  # 설정 상수
from trade_compliance_assistant.simple_project.repository.trade_repository import TradeRepository  # 지금 경로의 Repository
from oracle_connect import connect_app                                                                          # 저장 벡터를 읽는 읽기 전용 접속


# ==============================================================
# 저장 청크의 임베딩을 질문 벡터로 읽기 (임베딩 API 를 부르지 않는다)
# ==============================================================
def stored_vector() -> list[float]:
    with connect_app() as connection:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK WHERE DOC_ID = :1 AND SEM_CHUNK_NO = :2",
                       VECTOR_CHUNK)
        return list(cursor.fetchone()[0])


def main() -> None:
    repository = TradeRepository()
    vector = stored_vector()
    policy = repository.load_policy()                                                                           # select_usage_policy
    artifacts = repository.tariff_artifacts(["KOR"])                                                            # select_tariff_artifacts
    keyword_ids = {"CLASSIFICATION_DECISION": CASE_KEYWORD_IDS, "CLASSIFICATION_RULE": []}
    fused = repository.fused_chunks(policy, vector, keyword_ids, SEARCH_TOP_K, FUSED_TOP_K)                     # select_fused_chunks
    by_id = {chunk["chunk_id"]: chunk for chunk in repository.load_chunks(policy)}                              # 청크 → 결정 ID 연결 (서비스 코퍼스와 같은 행)
    ids = repository.decision_ids_by_entry(policy, ENTRIES)                                                     # select_decision_ids_by_entry
    ids += [by_id[row["chunk_id"]]["classification_decision_id"] for row in fused["CLASSIFICATION_DECISION"]
            if row["chunk_id"] in by_id and by_id[row["chunk_id"]]["classification_decision_id"]]               # case_documents 의 검색 결정 순서
    picked = list(dict.fromkeys(ids))[:MAX_CASES]
    documents = repository.decision_documents(policy, picked)                                                   # select_decisions
    rates = repository.rates_for(policy, RATE_QUERY["territories"], RATE_QUERY["hs6"], RATE_QUERY["as_of"])     # select_tariff_artifacts + select_rates
    baseline = {"note": "묶음 쿼리 교체 전(작업 시작 커밋) simple_project 조회 경로 결과 요약. 읽기 전용, 유료 API 없음.",
                "inputs": {"vector_chunk": list(VECTOR_CHUNK), "case_keyword_ids": CASE_KEYWORD_IDS, "entries": ENTRIES,
                           "rates": RATE_QUERY},
                "policy": summarize_policy(policy, artifacts), "fused": summarize_fused(fused),
                "decision_ids": picked, "cases": summarize_cases(documents), "rates": summarize_rates(rates)}
    path = Path(__file__).resolve().parent / "simple_project_baseline.json"
    path.write_text(json.dumps(baseline, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {path.name} · 정책 {baseline['policy']['entry_count']}건 · 청크 "
          f"{ {kind: len(rows) for kind, rows in baseline['fused'].items()} } · 결정 {picked} · 세율 {list(baseline['rates'])}")
    repository.close()


if __name__ == "__main__":
    main()
