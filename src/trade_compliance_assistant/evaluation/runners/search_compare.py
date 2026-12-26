"""분류 결정 검색을 벡터 단독과 키워드(BM25)+벡터(RRF)로 비교합니다. DB 읽기 전용, LLM 호출 없음, 유료 호출은 질문 임베딩뿐입니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.evaluation.runners.search_compare --execute

두 방식은 같은 질문 임베딩, 같은 DB 벡터 조회(SEARCH_TOP_K), 같은 청크 상한(FUSED_TOP_K), 같은 결정 상한(MAX_CASES)을 씁니다.
다른 점은 BM25 순위를 RRF 로 합치는지뿐입니다. 서비스 코드를 바꾸지 않고 각 패키지의 Repository·Corpus·rrf_fusion 을 그대로 부릅니다.
질문 문장만 쓰며, 서비스의 질문 분석·연번 직접 조회·비교 대상 검색은 넣지 않습니다. 최종 품목분류 정확도를 재는 도구가 아닙니다.
"""

import argparse                                                        # 실행 옵션
import json                                                            # 결과 저장
import logging                                                         # 요청 로그 끄기
import re                                                              # 질문 속 연번
import statistics                                                      # 평균·중앙값
import time                                                            # 시간
from datetime import datetime                                          # 실행 시각

from common.query_log_config import load_project_environment

from ...tools import baseline_measure as base
from . import openai_guard

BACKENDS = {"Oracle": "simple_project", "Neo4j": "simple_project_graph"}
METHODS = ("벡터 단독", "키워드+벡터(RRF)", "키워드 단독(참고)")
CASE = "CLASSIFICATION_DECISION"
EMBEDDING_PRICE = 0.02                                                 # 100만 토큰당 USD
OUT = base.PACKAGE_ROOT / "docs" / "05_평가" / "검색_성능_비교" / "벡터_하이브리드_비교결과.json"


def summary(values: list[float]) -> dict:                              # ms
    ordered: list[float] = sorted(values)
    p95: float = ordered[max(0, int(len(ordered) * 0.95 + 0.999) - 1)]
    return {"mean": round(statistics.mean(ordered), 1), "median": round(statistics.median(ordered), 1), "p95": round(p95, 1)}


# ==============================================================
# 청크 순위 → 결정 순위(같은 결정의 청크는 하나). 기대 결정의 첫 순위와 상위 5건 포함 여부
# ==============================================================
def judge(chunk_ids: list[str], corpus, expected: set[str], top: int) -> dict:
    decisions: list[str] = list(dict.fromkeys(corpus.by_id[cid]["classification_decision_id"] for cid in chunk_ids
                                              if corpus.by_id[cid].get("classification_decision_id")))
    rank: int | None = next((i for i, key in enumerate(decisions, start=1) if key in expected), None)
    return {"rank": rank, "hit": rank is not None and rank <= top,
            "recall": len(expected & set(decisions[:top])) / len(expected), "decisions": decisions[:top]}


def run_backend(name: str, package: str, questions: list[dict], vectors: dict, reps: int) -> dict:
    ctx: dict = base.load_package(package)
    repository, constants = ctx["repo"], ctx["constants"]
    base.prepare(ctx)
    corpus, policy = ctx["corpus"], ctx["policy"]
    search_top, chunk_top, top = constants["SEARCH_TOP_K"], constants["FUSED_TOP_K"], constants["MAX_CASES"]
    rows: list[dict] = []
    errors: list[str] = []
    repository.search_chunks_by_vector(policy, vectors[questions[0]["id"]], CASE, search_top)   # 첫 연결·실행 계획 시간 제외

    for item in questions:
        try:
            entries: list[int] = item["expected_entries"]
            expected: set[str] = set(repository.decision_ids_by_entry(policy, entries))
            row: dict = {"id": item["id"], "category": item["category"], "expected_entries": entries,
                         "entry_no_in_question": any(re.search(rf"(?<!\d){n}(?!\d)", item["question"]) for n in entries),
                         "expected_found_in_db": len(expected)}
            if not expected:
                raise ValueError("기대 연번의 결정이 검색 대상에 없음")
            db, keyword, fuse = [], [], []

            for _ in range(reps):
                mark: int = len(base.CALLS)
                started: float = time.perf_counter()
                pairs = repository.search_chunks_by_vector(policy, vectors[item["id"]], CASE, search_top)
                db.append((time.perf_counter() - started) * 1000)
                db_calls: int = len(base.CALLS) - mark
                started = time.perf_counter()
                keyword_ids: list[str] = corpus.search_chunks(item["question"], CASE, search_top)
                keyword.append((time.perf_counter() - started) * 1000)
                vector_ids: list[str] = [cid for cid, _ in pairs if cid in corpus.by_id]
                started = time.perf_counter()
                fused: list[str] = ctx["search"].rrf_fusion([vector_ids, keyword_ids], chunk_top)
                fuse.append((time.perf_counter() - started) * 1000)
            service = repository.fused_chunks(policy, vectors[item["id"]], {CASE: keyword_ids, "CLASSIFICATION_RULE": []},
                                              search_top, chunk_top)[CASE]        # 서비스의 통합 조회와 같은 결과인지 확인
            row["matches_service_query"] = [hit["chunk_id"] for hit in service] == fused
            row["db_calls"] = db_calls
            ranked = {"벡터 단독": vector_ids[:chunk_top], "키워드+벡터(RRF)": fused, "키워드 단독(참고)": keyword_ids[:chunk_top]}
            row["methods"] = {method: judge(ids, corpus, expected, top) for method, ids in ranked.items()}
            row["ms"] = {"벡터 단독": statistics.median(db),
                         "키워드+벡터(RRF)": statistics.median(a + b + c for a, b, c in zip(db, keyword, fuse)),
                         "키워드 단독(참고)": statistics.median(keyword)}
            rows.append(row)
        except Exception as error:
            errors.append(f"{item['id']} {type(error).__name__}: {str(error)[:200]}")
    repository.close()
    methods: dict = {}

    for method in METHODS:
        found = [row["methods"][method] for row in rows]
        methods[method] = {"hit_at_5": sum(f["hit"] for f in found), "questions": len(found),
                           "recall_at_5": round(statistics.mean(f["recall"] for f in found), 4),
                           "mrr": round(statistics.mean(1 / f["rank"] if f["rank"] else 0 for f in found), 4),
                           "hit_at_1": sum(f["rank"] == 1 for f in found),
                           "not_found": sum(f["rank"] is None for f in found),
                           "search_ms": summary([row["ms"][method] for row in rows]),
                           "db_calls_per_question": 0 if method.startswith("키워드 단독") else max(row["db_calls"] for row in rows)}
    return {"package": package, "constants": {key: constants[key] for key in ("SEARCH_TOP_K", "FUSED_TOP_K", "MAX_CASES", "RRF_C")},
            "chunks": len(corpus.chunks), "methods": methods, "errors": errors, "rows": rows,
            "matches_service_query": sum(row["matches_service_query"] for row in rows)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="질문 임베딩(유료)을 만들고 측정")
    parser.add_argument("--reps", type=int, default=5)
    args = parser.parse_args()
    questions: list[dict] = [item for item in base.select_questions() if item["expected_entries"]]
    print(f"문항 {len(questions)}개, 임베딩 {len(questions)}회 예정")

    if not args.execute:
        return
    load_project_environment()
    logging.disable(logging.INFO)
    openai_guard.install()
    from openai import OpenAI

    client = OpenAI(timeout=30.0, max_retries=0)
    vectors: dict = {}
    embed_ms: list[float] = []
    tokens: int = 0

    for item in questions:
        started: float = time.perf_counter()
        response = client.embeddings.create(model="text-embedding-3-small", dimensions=1536, input=[item["question"]])
        embed_ms.append((time.perf_counter() - started) * 1000)
        vectors[item["id"]] = response.data[0].embedding
        tokens += response.usage.total_tokens
    result: dict = {
        "run_at": datetime.now().isoformat(timespec="seconds"), "git_commit": base.git("rev-parse", "--short=8", "HEAD"),
        "question_sets": {name: base.sha256_of(path) for name, path in base.QUESTION_FILES.items()},
        "questions": len(questions), "reps": args.reps, "as_of": base.AS_OF,
        "embedding": {"model": "text-embedding-3-small", "calls": len(questions), "tokens": tokens,
                      "cost_usd": round(tokens * EMBEDDING_PRICE / 1_000_000, 6), "ms": summary(embed_ms)},
        "llm_calls": 0,
        "backends": {name: run_backend(name, package, questions, vectors, args.reps) for name, package in BACKENDS.items()}}
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    for name, data in result["backends"].items():
        print(name, "서비스 통합 조회와 일치", data["matches_service_query"], "/", len(data["rows"]), "오류", data["errors"][:3])
        for method, values in data["methods"].items():
            print(" ", method, values)
    print("임베딩", result["embedding"], "차단", openai_guard.STATS["blocked"])


if __name__ == "__main__":
    main()
