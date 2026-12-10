"""벡터 검색용 로컬 색인을 만듭니다. DB 는 읽기만 하고, 결과는 data/ 아래 파일 하나입니다 (Git 제외).

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant_postgresql.data_pipeline.build_vector_index              # 대상과 예상 비용만 표시
  uv run python -m trade_compliance_assistant_postgresql.data_pipeline.build_vector_index --execute    # 임베딩 생성 (유료)
  ... --include-hs                     # HS 품명 약 2만 건도 포함 (대량 임베딩)

기본 대상은 서술형 자료(분류 사례, 원산지결정기준, 무역규제)입니다.
이미 색인에 있고 본문이 같은 문서는 다시 임베딩하지 않습니다.
"""

import argparse
import hashlib                                                      # 본문이 바뀌었는지 확인

import numpy as np
from openai import OpenAI

from common.query_log_config import load_project_environment

from ..simple.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL, VECTOR_INDEX_PATH
from ..simple.trade_repository import TradeRepository

BATCH_SIZE = 100                                                    # 요청 하나에 담는 문서 수
MAX_CHARS = 6000                                                    # 문서 하나에서 임베딩하는 글자 수
PRICE_PER_MILLION = 0.02                                            # text-embedding-3-small, 100만 토큰당 달러


def load_documents(include_hs: bool) -> list[dict]:
    repository = TradeRepository()

    try:
        documents = [*repository.load_case_documents(), *repository.load_origin_rule_documents(),
                     *repository.load_measure_documents()]
        return documents + (repository.load_hs_documents() if include_hs else [])
    finally:
        repository.close()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_index() -> dict[str, tuple[str, np.ndarray]]:
    """문서 ID -> (본문 해시, 벡터). 모델이 다르면 다시 만든다."""

    if not VECTOR_INDEX_PATH.exists():
        return {}

    with np.load(VECTOR_INDEX_PATH, allow_pickle=False) as index:

        if str(index["model"]) != EMBEDDING_MODEL:
            return {}
        return {doc_id: (value, vector) for doc_id, value, vector in
                zip(index["ids"].tolist(), index["digests"].tolist(), index["vectors"])}


def save_index(entries: dict[str, tuple[str, np.ndarray]]) -> None:
    VECTOR_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = VECTOR_INDEX_PATH.with_suffix(".tmp.npz")
    ids = sorted(entries)
    np.savez_compressed(temporary, model=np.array(EMBEDDING_MODEL), ids=np.array(ids),
                        digests=np.array([entries[key][0] for key in ids]),
                        vectors=np.stack([entries[key][1] for key in ids]).astype(np.float32))
    temporary.replace(VECTOR_INDEX_PATH)                            # 중간에 끊겨도 기존 색인은 남는다


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 자료 벡터 색인 만들기 (기본: 예상만 표시)")
    parser.add_argument("--execute", action="store_true", help="임베딩 API 를 호출해 색인 저장 (유료)")
    parser.add_argument("--include-hs", action="store_true", help="HS 품명 약 2만 건도 포함")
    args = parser.parse_args()
    load_project_environment()
    documents = load_documents(args.include_hs)
    entries = load_index()
    pending = [doc for doc in documents
               if entries.get(doc["id"], ("",))[0] != digest(doc["text"][:MAX_CHARS])]
    characters = sum(len(doc["text"][:MAX_CHARS]) for doc in pending)
    batches = (len(pending) + BATCH_SIZE - 1) // BATCH_SIZE
    print(f"대상 {len(documents):,}건 중 새로 임베딩할 문서 {len(pending):,}건 · API 요청 {batches}회 · "
          f"{characters:,}자 · 예상 비용 최대 ${characters * PRICE_PER_MILLION / 1_000_000:.4f} (1글자=1토큰 가정)")

    if not args.execute or not pending:
        return
    client = OpenAI(max_retries=0, timeout=60.0)
    used_tokens = 0

    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start:start + BATCH_SIZE]
        response = client.embeddings.create(model=EMBEDDING_MODEL, dimensions=EMBEDDING_DIMENSION,
                                            input=[doc["text"][:MAX_CHARS] for doc in batch])
        used_tokens += response.usage.total_tokens

        for doc, item in zip(batch, response.data):
            entries[doc["id"]] = (digest(doc["text"][:MAX_CHARS]), np.asarray(item.embedding, dtype=np.float32))
        save_index(entries)                                         # 요청 하나가 끝날 때마다 저장
    print(f"저장: {VECTOR_INDEX_PATH} · 색인 {len(entries):,}건 · 사용 토큰 {used_tokens:,} "
          f"(약 ${used_tokens * PRICE_PER_MILLION / 1_000_000:.4f})")


if __name__ == "__main__":
    main()
