"""품목분류 결정(연번)과 관세율표 해석 규정(통칙·부의 주·류의 주)을 청크로 나누고 임베딩합니다.

선행: load_documents
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.data_pipeline.build_chunks             # 청크 수·토큰·예상 비용
  uv run python -m trade_compliance_assistant.data_pipeline.build_chunks --execute   # 청크 저장 (API 호출 없음)
  uv run python -m trade_compliance_assistant.data_pipeline.build_chunks --execute --embed  # 임베딩 생성 (유료)

청크 기준 (CHUNK_POLICY_KEY = unit-1200-100-v1)
- 연번 하나, 통칙 한 호, 부·류 하나의 주가 1,200토큰 이하이면 나누지 않습니다.
- 넘으면 규정은 주의 호 경계에서, 연번은 줄 경계에서 나눕니다. 줄 경계로 나눌 때는 앞 청크의 끝 약 100토큰을 겹칩니다.
- 임베딩 입력은 "상위 문맥 머리말 + 청크 본문" 입니다. 머리말은 CHUNK_BODY 에 저장하지 않고 해시에만 반영합니다.

요금표·품목표는 임베딩하지 않습니다 (SQL 로 조회합니다).
"""

import array
from datetime import datetime

import tiktoken                                                     # 임베딩 모델의 토큰 수 계산
from openai import OpenAI

from ..simple.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL
from . import source_catalog as catalog
from .document_parsers import parse_notice, parse_schedule
from .load_documents import NOTICE_DOCUMENT, SCHEDULE_DOCUMENT
from .tca_support import (SCHEMA, PIPELINE_USER, add_missing, open_connection, parse_arguments, select_map,
                          sha256_text)

CHUNK_POLICY_KEY = "unit-1200-100-v1"
MAX_TOKENS = 1200
OVERLAP_TOKENS = 100
EMBED_BATCH = 64
USD_PER_MILLION_TOKENS = 0.02                                       # text-embedding-3-small 공개 단가 (예상치 계산용)
ENCODER = tiktoken.get_encoding("cl100k_base")


def token_count(text: str) -> int:
    return len(ENCODER.encode(text))


def line_pieces(body: str, start: int, end: int) -> list[tuple[int, int]]:
    """[start, end) 를 줄 단위 구간으로."""
    pieces, position = [], start

    for line in body[start:end].splitlines(keepends=True):
        pieces.append((position, position + len(line)))
        position += len(line)
    return pieces


def pack(body: str, pieces: list[tuple[int, int]], overlap: int) -> list[tuple[int, int]]:
    """연속한 구간을 MAX_TOKENS 이하로 묶는다. 구간 하나가 한도를 넘으면 줄 단위로 다시 나눈다."""
    flat = []

    for start, end in pieces:

        if token_count(body[start:end]) > MAX_TOKENS:
            flat += line_pieces(body, start, end)
        else:
            flat.append((start, end))
    sizes = [token_count(body[start:end]) for start, end in flat]
    spans, first = [], 0

    while first < len(flat):
        last, total = first, 0

        while last < len(flat) and (last == first or total + sizes[last] <= MAX_TOKENS):
            total += sizes[last]
            last += 1
        spans.append((flat[first][0], flat[last - 1][1]))

        if last == len(flat):
            break
        next_first, carried = last, 0

        # 앞 청크의 끝부분을 겹친다. 시작점은 항상 앞으로 나아가야 한다.
        while next_first - 1 > first and carried + sizes[next_first - 1] <= overlap:
            next_first -= 1
            carried += sizes[next_first]
        first = next_first
    return spans


def make_chunk(body: str, start: int, end: int, header: str, locate) -> dict:
    text = body[start:end]
    search_text = f"{header}\n{text}"
    return {"START_OFFSET": start, "END_OFFSET": end, "CHUNK_BODY": text, "CHUNK_BODY_HASH": sha256_text(text),
            "TOKEN_COUNT": token_count(search_text), "FIRST_LOCATION_NO": locate(start),
            "LAST_LOCATION_NO": locate(end - 1), "search_text": search_text}


def notice_chunks(parsed: dict) -> list[dict]:
    """연번 단위. 위치는 그 청크가 시작·끝나는 쪽(PAGE)이다."""
    body = parsed["body"]
    pages = [item for item in parsed["locations"] if item["kind"] == "PAGE"]

    def page_of(offset: int) -> int:
        return next(page["no"] for page in pages if page["start"] <= offset < page["end"])

    chunks = []

    for entry_no, entry in sorted(parsed["entries"].items()):
        title = parsed["index"][entry_no]["title"]
        header = f"품목분류 변경고시 연번 {entry_no}: {title}"
        whole = token_count(body[entry["start"]:entry["end"]]) <= MAX_TOKENS
        spans = [(entry["start"], entry["end"])] if whole else pack(
            body, line_pieces(body, entry["start"], entry["end"]), OVERLAP_TOKENS)
        chunks += [make_chunk(body, start, end, header, page_of) for start, end in spans]
    return chunks


def schedule_chunks(parsed: dict) -> list[dict]:
    """통칙 한 호 또는 부·류의 주 단위. 위치는 가장 좁은 항목(NOTE·ARTICLE·SECTION)이다."""
    body, locations = parsed["body"], parsed["locations"]
    by_number = {item["no"]: item for item in locations}

    def narrowest(offset: int) -> int:
        covering = [item for item in locations if item["start"] <= offset < item["end"]]
        return min(covering, key=lambda item: item["end"] - item["start"])["no"]

    chunks = []

    for unit in parsed["units"]:
        whole = by_number[unit["no"]]
        header = f"{unit['context']} - {unit['title']}"
        notes = sorted((item["start"], item["end"]) for item in locations if item["parent"] == unit["no"])

        if token_count(body[whole["start"]:whole["end"]]) <= MAX_TOKENS:
            spans = [(whole["start"], whole["end"])]
        elif notes:
            # 첫 주 앞의 제목 부분도 하나의 구간으로 둔다. 호 경계로 나누므로 겹치지 않는다.
            head = [(whole["start"], notes[0][0])] if notes[0][0] > whole["start"] else []
            spans = pack(body, head + notes, 0)
        else:
            spans = pack(body, line_pieces(body, whole["start"], whole["end"]), OVERLAP_TOKENS)
        chunks += [make_chunk(body, start, end, header, narrowest) for start, end in spans]
    return chunks


def all_chunks() -> dict[str, list[dict]]:
    """{DOCUMENT_KEY: 청크 목록}."""
    return {NOTICE_DOCUMENT[0]: notice_chunks(parse_notice(catalog.NOTICE_FILE)),
            SCHEDULE_DOCUMENT[0]: schedule_chunks(parse_schedule(catalog.SCHEDULE_FILE))}


def save_chunks(connection, documents: dict[str, list[dict]]) -> list[dict]:
    """청크를 저장하고 PK 를 붙인 목록을 돌려준다. 저장된 전문과 지금 파싱한 전문이 다르면 중단한다."""
    ids = {key[0]: value for key, value in
           select_map(connection, "TCA_DOCUMENT", ["DOCUMENT_KEY"], "DOCUMENT_ID").items()}
    saved = []

    for spec in (NOTICE_DOCUMENT, SCHEDULE_DOCUMENT):
        document_key, _, version_key, _ = spec
        document_id = ids[document_key]
        version_no = select_map(connection, "TCA_DOCUMENT_VERSION", ["DOCUMENT_ID", "VERSION_KEY"],
                                "VERSION_NO")[(document_id, version_key)]

        with connection.cursor() as cursor:
            cursor.execute(f"SELECT EXTRACTED_BODY FROM {SCHEMA}.TCA_DOCUMENT_VERSION "
                           "WHERE DOCUMENT_ID = :d AND VERSION_NO = :v", d=document_id, v=version_no)
            body = cursor.fetchone()[0].read()

        rows = []

        for number, chunk in enumerate(documents[document_key], start=1):

            if body[chunk["START_OFFSET"]:chunk["END_OFFSET"]] != chunk["CHUNK_BODY"]:
                raise ValueError(f"저장된 전문과 청크가 다릅니다: {document_key} 청크 {number}")
            key = {"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "CHUNK_POLICY_KEY": CHUNK_POLICY_KEY,
                   "CHUNK_NO": number}
            rows.append(key | {name: value for name, value in chunk.items() if name != "search_text"})
            saved.append(key | {"search_text": chunk["search_text"], "TOKEN_COUNT": chunk["TOKEN_COUNT"]})
        add_missing(connection, "TCA_DOCUMENT_CHUNK",
                    ["DOCUMENT_ID", "VERSION_NO", "CHUNK_POLICY_KEY", "CHUNK_NO"], rows)
    return saved


def pending_embeddings(connection, chunks: list[dict]) -> list[dict]:
    """벡터가 없거나 임베딩 입력이 바뀐 청크."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT DOCUMENT_ID, VERSION_NO, CHUNK_NO, SEARCH_TEXT_HASH FROM {SCHEMA}.TCA_DOCUMENT_CHUNK "
                       "WHERE CHUNK_POLICY_KEY = :p AND EMBEDDING IS NOT NULL", p=CHUNK_POLICY_KEY)
        done = {(row[0], row[1], row[2]): row[3] for row in cursor}
    return [chunk for chunk in chunks
            if done.get((chunk["DOCUMENT_ID"], chunk["VERSION_NO"], chunk["CHUNK_NO"]))
            != sha256_text(chunk["search_text"])]


def embed(connection, pending: list[dict]) -> None:
    """배치마다 commit 하므로 중간에 실패해도 다시 실행하면 남은 것만 처리한다."""
    client = OpenAI(timeout=60.0, max_retries=2)
    statement = (f"UPDATE {SCHEMA}.TCA_DOCUMENT_CHUNK SET EMBEDDING = :embedding, SEARCH_TEXT_HASH = :hash, "
                 "EMBEDDING_CREATED_AT = COALESCE(EMBEDDING_CREATED_AT, :at), EMBEDDING_UPDATED_AT = :at, "
                 "UPDATE_DATE = SYSTIMESTAMP, UPDATE_USER_ID = :writer "
                 "WHERE DOCUMENT_ID = :document AND VERSION_NO = :version AND CHUNK_POLICY_KEY = :policy "
                 "AND CHUNK_NO = :chunk")

    for start in range(0, len(pending), EMBED_BATCH):
        batch = pending[start:start + EMBED_BATCH]
        response = client.embeddings.create(model=EMBEDDING_MODEL, input=[chunk["search_text"] for chunk in batch])
        vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]

        if len(vectors) != len(batch) or any(len(vector) != EMBEDDING_DIMENSION for vector in vectors):
            raise ValueError("임베딩 응답의 개수 또는 차원이 다릅니다.")
        now = datetime.now(catalog.KST)

        with connection.cursor() as cursor:
            cursor.executemany(statement, [
                {"embedding": array.array("f", vector), "hash": sha256_text(chunk["search_text"]), "at": now,
                 "writer": PIPELINE_USER, "document": chunk["DOCUMENT_ID"], "version": chunk["VERSION_NO"],
                 "policy": chunk["CHUNK_POLICY_KEY"], "chunk": chunk["CHUNK_NO"]}
                for chunk, vector in zip(batch, vectors)])
        connection.commit()
        print(f"  임베딩 {start + len(batch):,}/{len(pending):,}")


def main() -> None:
    import sys

    wants_embedding = "--embed" in sys.argv

    if wants_embedding:
        sys.argv.remove("--embed")
    args = parse_arguments("TCA 청크 생성·임베딩 (--embed 는 --execute 와 함께)")
    documents = all_chunks()
    total = 0

    for key, chunks in documents.items():
        tokens = sum(chunk["TOKEN_COUNT"] for chunk in chunks)
        total += tokens
        print(f"{key}: 청크 {len(chunks):,} / 토큰 {tokens:,} / 최대 {max(c['TOKEN_COUNT'] for c in chunks):,}")
    count = sum(len(chunks) for chunks in documents.values())
    print(f"합계 청크 {count:,} / 토큰 {total:,} / 예상 비용 ${total / 1_000_000 * USD_PER_MILLION_TOKENS:.4f} "
          f"({EMBEDDING_MODEL}, API 요청 약 {(count + EMBED_BATCH - 1) // EMBED_BATCH}회)")

    if not args.execute:
        print("dry-run: 저장하지 않았습니다.")
        return

    with open_connection() as connection:
        saved = save_chunks(connection, documents)
        pending = pending_embeddings(connection, saved)
        print(f"임베딩이 필요한 청크 {len(pending):,} / 토큰 {sum(c['TOKEN_COUNT'] for c in pending):,}")

        if wants_embedding and pending:
            embed(connection, pending)


if __name__ == "__main__":
    main()
