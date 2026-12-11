"""분류 사례·원산지결정기준·무역규제의 임베딩을 Oracle EMBEDDING 컬럼에 저장합니다. 기본은 계획만 출력합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.build_vector_index                         # 계획 (읽기)
  uv run python -m trade_compliance_assistant.data_pipeline.build_vector_index --execute               # 기존 벡터 재사용
  uv run python -m trade_compliance_assistant.data_pipeline.build_vector_index --execute --allow-api   # 없는 것은 생성 (유료)

PostgreSQL 판이 만든 로컬 색인 파일에 같은 본문의 벡터가 있으면 그대로 옮깁니다 (API 호출 없음).
Oracle 에 같은 본문 해시의 벡터가 이미 있으면 건너뜁니다. HS 품명은 임베딩하지 않습니다.
"""

import argparse
import hashlib                                                      # 본문이 바뀌었는지 확인
from array import array                                             # VECTOR(FLOAT32) 바인드
from pathlib import Path

import numpy as np
import oracledb
from openai import OpenAI

from ..simple.config import DB_SCHEMA, EMBEDDING_DIMENSION, EMBEDDING_MODEL, PROJECT_ROOT
from ..simple_project.trade_repository import TradeRepository
from .oracle_connection import connect

BATCH_SIZE = 100                                                    # 임베딩 요청 하나에 담는 문서 수
MAX_CHARS = 6000                                                    # 문서 하나에서 임베딩하는 글자 수 (PostgreSQL 판과 같다)
REUSE_PATH = PROJECT_ROOT / "data" / "trade_compliance_assistant_postgresql" / "vector_index.npz"
# 문서 종류 -> (테이블, ID 컬럼). 문서 ID 의 마지막 부분이 그 테이블의 ID 이다.
TARGETS = {"case": ("TC_CLASSIFICATION_CASE", "CLASSIFICATION_CASE_ID"),
           "origin_rule": ("TC_ORIGIN_RULE", "ORIGIN_RULE_ID"),
           "measure": ("TC_TRADE_MEASURE", "TRADE_MEASURE_ID")}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_documents() -> list[dict]:
    repository = TradeRepository()

    try:
        return [*repository.load_case_documents(), *repository.load_origin_rule_documents(),
                *repository.load_measure_documents()]
    finally:
        repository.close()


def load_reusable(path: Path) -> dict[str, tuple[str, np.ndarray]]:
    """문서 ID -> (본문 해시, 벡터). 파일이 없거나 모델이 다르면 비어 있다."""

    if not path.exists():
        return {}

    with np.load(path, allow_pickle=False) as index:

        if str(index["model"]) != EMBEDDING_MODEL:
            return {}
        return {doc_id: (value, vector) for doc_id, value, vector in
                zip(index["ids"].tolist(), index["digests"].tolist(), index["vectors"])}


def stored_digests(connection) -> dict[tuple[str, str], str]:
    found = {}

    with connection.cursor() as cursor:

        for kind, (table, column) in TARGETS.items():
            cursor.execute(f"SELECT {column}, SEARCH_TEXT_HASH FROM {DB_SCHEMA}.{table} WHERE EMBEDDING IS NOT NULL")
            found |= {(kind, row_id): value for row_id, value in cursor}
    return found


def save(connection, document: dict, vector) -> None:
    table, column = TARGETS[document["kind"]]

    with connection.cursor() as cursor:
        cursor.setinputsizes(EMBEDDING=oracledb.DB_TYPE_VECTOR)
        cursor.execute(
            f"UPDATE {DB_SCHEMA}.{table} SET EMBEDDING = :EMBEDDING, SEARCH_TEXT_HASH = :HASH, "
            f"EMBEDDING_UPDATED_AT = SYSTIMESTAMP WHERE {column} = :ROW_ID",
            EMBEDDING=array("f", np.asarray(vector, dtype=np.float32).tolist()),
            HASH=digest(document["text"][:MAX_CHARS]), ROW_ID=document["id"].rsplit(":", 1)[1])

        if cursor.rowcount != 1:
            raise RuntimeError(f"{document['id']} 에 해당하는 행이 {cursor.rowcount}건입니다.")


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 자료 임베딩을 Oracle 에 저장 (기본: 계획만)")
    parser.add_argument("--execute", action="store_true", help="Oracle 에 저장")
    parser.add_argument("--allow-api", action="store_true", help="재사용할 수 없는 문서는 임베딩 API 로 생성 (유료)")
    parser.add_argument("--from-index", type=Path, default=REUSE_PATH, help="재사용할 로컬 색인 파일")
    args = parser.parse_args()
    documents = load_documents()
    reusable = load_reusable(args.from_index)

    with connect() as connection:
        stored = stored_digests(connection)
        pending = [doc for doc in documents
                   if stored.get((doc["kind"], doc["id"].rsplit(":", 1)[1])) != digest(doc["text"][:MAX_CHARS])]
        reuse = [doc for doc in pending
                 if reusable.get(doc["id"], ("",))[0] == digest(doc["text"][:MAX_CHARS])]
        reused_ids = {doc["id"] for doc in reuse}
        create = [doc for doc in pending if doc["id"] not in reused_ids]
        print(f"대상 {len(documents):,}건 · 이미 저장 {len(documents) - len(pending):,}건 · "
              f"기존 벡터 재사용 {len(reuse):,}건 · 새로 만들어야 함 {len(create):,}건")

        if not args.execute:
            print("계획만 출력했습니다. Oracle 에 아무것도 쓰지 않았습니다.")
            return

        for doc in reuse:
            save(connection, doc, reusable[doc["id"]][1])
        connection.commit()

        if create and args.allow_api:
            client = OpenAI(max_retries=0, timeout=60.0)

            for start in range(0, len(create), BATCH_SIZE):
                batch = create[start:start + BATCH_SIZE]
                response = client.embeddings.create(model=EMBEDDING_MODEL, dimensions=EMBEDDING_DIMENSION,
                                                    input=[doc["text"][:MAX_CHARS] for doc in batch])

                for doc, item in zip(batch, response.data):
                    save(connection, doc, item.embedding)
                connection.commit()
        saved = len(reuse) + (len(create) if args.allow_api else 0)
        print(f"저장 {saved:,}건" + (f" · 만들지 않은 문서 {len(create):,}건 (--allow-api)" if create and not args.allow_api else ""))


if __name__ == "__main__":
    main()
