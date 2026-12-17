"""품목분류 결정(연번)과 관세율표 해석 규정(통칙·부의 주·류의 주)을 청크로 나누고 임베딩합니다.

선행: load_documents
실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_chunks             # 청크 수·토큰·예상 비용
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_chunks --execute   # 청크 저장 (API 호출 없음)
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_chunks --execute --embed  # 임베딩 생성 (유료)

청크 기준 (CHUNK_POLICY_KEY = unit-1200-100-v1)
- 연번 하나, 통칙 한 호, 부·류 하나의 주가 1,200토큰 이하이면 나누지 않습니다.
- 넘으면 규정은 주의 호 경계에서, 연번은 줄 경계에서 나눕니다. 줄 경계로 나눌 때는 앞 청크의 끝 약 100토큰을 겹칩니다.
- 임베딩 입력은 "상위 문맥 머리말 + 청크 본문" 입니다. 머리말은 CHUNK_BODY 에 저장하지 않고 해시에만 반영합니다.

요금표·품목표는 임베딩하지 않습니다 (SQL 로 조회합니다).
"""

import array                                                                                                            # Oracle VECTOR 바인드용 단정도 실수 배열 생성
from datetime import datetime                                                                                           # 각 배치의 벡터 생성·갱신 시각 구성

import tiktoken                                                                                                         # 임베딩 모델의 토큰 수 계산
from collections.abc import Callable                                                                                    # 위치 계산 함수 타입 표기
from openai import OpenAI                                                                                               # 요청 배치가 있을 때 외부 임베딩 모델 호출
import oracledb                                                                                                         # Oracle 연결·커서 타입 표기

from ...simple.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL                                                       # 텍스트 임베딩 모델 이름과 저장 벡터 차원
from . import source_catalog as catalog                                                                                 # 고시와 관세율표의 로컬 경로
from .document_parsers import parse_notice, parse_schedule                                                              # 청크의 전문 범위와 의미상 위치 단위를 추출
from .load_documents import NOTICE_DOCUMENT, SCHEDULE_DOCUMENT                                                          # 로드된 문서·판본을 같은 업무 키로 식별
from .tca_support import (SCHEMA, PIPELINE_USER, add_missing, open_connection, parse_arguments, select_map,             # SQL 적재, 공통 데이터베이스 연결·인자·키 조회 도구
                          sha256_text)                                                                                  # Oracle 적재·업무 키 조회·공통 감사 값과 해시 함수

CHUNK_POLICY_KEY = "unit-1200-100-v1"                                                                                   # 청크 경계·크기가 달라지면 구분할 정책 버전 키
MAX_TOKENS = 1200                                                                                                       # 검색 문맥 머리말을 포함한 청크 토큰 상한
OVERLAP_TOKENS = 100                                                                                                    # 연번을 줄 단위로 나눌 때 앞 청크 끝에서 재사용할 토큰 목표
EMBED_BATCH = 64                                                                                                        # 한 번의 임베딩 API 및 저장 배치에 넣을 청크 수
USD_PER_MILLION_TOKENS = 0.02                                                                                           # text-embedding-3-small 공개 단가 (예상치 계산용)
ENCODER = tiktoken.get_encoding("cl100k_base")                                                                          # 모듈 로딩 때 인코더를 준비하며 로컬 캐시가 없으면 라이브러리가 자료를 가져올 수 있음


# ==============================================================
# 임베딩 입력 길이를 cl100k_base 토큰 개수로 계산
# ==============================================================
def token_count(text: str) -> int:
    return len(ENCODER.encode(text))                                                                                    # 현재 임베딩 입력 문자열을 cl100k_base 토큰으로 인코딩해 개수 계산


# ==============================================================
# 전문을 기준으로 줄의 시작·끝 문자 위치를 얻음
# 줄바꿈을 보존하여 다음 줄 오프셋을 원래 전문에서 유지한다.
# ==============================================================
def line_pieces(body: str, start: int, end: int) -> list[tuple[int, int]]:
    """[start, end) 를 줄 단위 구간으로."""
    pieces, position = [], start                                                                                        # 문자 구간 목록과 원문에서 현재 줄이 시작하는 절대 위치

    for line in body[start:end].splitlines(keepends=True):                                                              # 지정 범위만 줄로 나누되 줄바꿈 문자도 길이 계산에 포함
        pieces.append((position, position + len(line)))                                                                 # 현재 줄의 시작·끝 오프셋을 반개구간 튜플로 저장
        position += len(line)                                                                                           # 다음 줄 시작 위치를 원문 문자 수만큼 전진
    return pieces                                                                                                       # 원문 위치와 대응되는 줄별 구간 목록 반환


# ==============================================================
# 연속한 위치를 토큰 예산 안에서 묶고 이전 끝부분을 선택적으로 겹침
# 긴 구간은 먼저 줄 단위로 다시 나눈다. 줄 하나가 한도를 넘으면 그 줄을 더 자르지는 않는다.
# 호 같은 규정 경계를 보존하는 경우 overlap=0, 연번의 줄 분할은 끝부분 약 100토큰을 재사용한다.
# ==============================================================
def pack(body: str, pieces: list[tuple[int, int]], overlap: int) -> list[tuple[int, int]]:
    """연속한 구간을 MAX_TOKENS 이하로 묶는다. 구간 하나가 한도를 넘으면 줄 단위로 다시 나눈다."""
    flat = []                                                                                                           # 긴 구간은 줄로 나누고 나머지는 보존해 토큰 크기를 조정할 구간 목록

    for start, end in pieces:                                                                                           # 원문에서 이어지는 구간을 차례로 검사

        if token_count(body[start:end]) > MAX_TOKENS:                                                                   # 구간 전체가 청크 토큰 예산을 넘는지 판정
            flat += line_pieces(body, start, end)                                                                       # 토큰 상한을 넘는 위치 구간을 더 작은 줄 구간으로 치환
        else:
            flat.append((start, end))                                                                                   # 상한 이내 구간은 분할하지 않고 그대로 보존
    sizes = [token_count(body[start:end]) for start, end in flat]                                                       # 각 구간 토큰 수를 계산해 반복 중 재계산을 피함
    spans, first = [], 0                                                                                                # 완성 청크 범위와 다음 청크를 시작할 구간 인덱스

    while first < len(flat):                                                                                            # 아직 청크에 배정하지 않은 구간이 남아 있는 동안 반복
        last, total = first, 0                                                                                          # 현재 청크의 끝 인덱스와 누적 토큰 수를 초기화

        while last < len(flat) and (last == first or total + sizes[last] <= MAX_TOKENS):                                # 첫 구간은 단독 초과도 허용하고 이후는 예산 안에서 확장
            total += sizes[last]                                                                                        # 이번 구간 토큰 수를 현재 청크 합계에 누적
            last += 1                                                                                                   # 다음에 검사할 구간으로 인덱스 이동
        spans.append((flat[first][0], flat[last - 1][1]))                                                               # 첫 구간 시작부터 마지막 포함 구간 끝까지 하나의 연속 범위로 저장

        if last == len(flat):                                                                                           # 모든 구간을 청크에 포함했으면 겹침 계산 없이 종료
            break                                                                                                       # 바깥 반복이 같은 마지막 범위를 다시 만들지 않도록 중단
        next_first, carried = last, 0                                                                                   # 다음 청크 후보 위치와 겹쳐서 가져올 토큰 수

                                                                                                                        # 앞 청크의 끝부분을 겹친다. 시작점은 항상 앞으로 나아가야 한다.
        while next_first - 1 > first and carried + sizes[next_first - 1] <= overlap:                                    # 겹침 예산 안에서 직전 구간을 추가할 수 있는 동안
            next_first -= 1                                                                                             # 다음 청크가 이전 범위의 끝부분을 다시 포함하도록 시작 위치를 뒤로 이동
            carried += sizes[next_first]                                                                                # 겹쳐 가져온 구간의 토큰 수를 예산에 누적
        first = next_first                                                                                              # 겹치는 경우에도 시작점을 전진시켜 같은 범위의 무한 반복을 막음
    return spans                                                                                                        # 청크별 원문 오프셋 범위를 순서대로 반환


# ==============================================================
# 원문 구간과 임베딩 입력을 분리해 저장할 청크 정보를 작성
# 상위 문맥 머리말은 임베딩 입력에만 합치고 인용 본문 해시는 원문 부분으로 계산한다.
# ==============================================================
def make_chunk(body: str, start: int, end: int, header: str, locate: Callable[[int], int]) -> dict:
    text = body[start:end]                                                                                              # 원문에서 청크에 해당하는 반개구간 [start, end)만 추출
    search_text = f"{header}\n{text}"                                                                                   # 상위 문맥 머리말은 검색·임베딩 입력에만 덧붙이고 원문 본문과 분리
    return {"START_OFFSET": start, "END_OFFSET": end, "CHUNK_BODY": text, "CHUNK_BODY_HASH": sha256_text(text),         # 원문 위치·본문·해시를 저장할 청크 레코드 구성
            "TOKEN_COUNT": token_count(search_text), "FIRST_LOCATION_NO": locate(start),                                # 검색 입력 토큰 수와 시작 위치의 문서 위치 번호 계산
            "LAST_LOCATION_NO": locate(end - 1), "search_text": search_text}                                            # 마지막 포함 문자 위치와 임베딩용 검색 문자열을 함께 반환


# ==============================================================
# 고시 연번 단위로 청크를 만들고 각 청크의 처음과 끝 페이지 번호를 연결
# ==============================================================
def notice_chunks(parsed: dict) -> list[dict]:
    """연번 단위. 위치는 그 청크가 시작·끝나는 쪽(PAGE)이다."""
    body = parsed["body"]                                                                                               # PDF 파서가 만든 연속 전문
    pages = [item for item in parsed["locations"] if item["kind"] == "PAGE"]                                            # 문서 위치 중 페이지 경계만 페이지 번호 판정에 사용

                                                                                                                        # ==============================================================
                                                                                                                        # 바깥의 PDF 쪽 범위 목록에서 오프셋에 해당하는 위치 번호를 찾음
                                                                                                                        # ==============================================================
    def page_of(offset: int) -> int:
        return next(page["no"] for page in pages if page["start"] <= offset < page["end"])                              # 문서 오프셋을 포함하는 페이지 위치 번호 반환

    chunks = []                                                                                                         # 연번별로 만든 최종 청크 데이터 누적 목록

    for entry_no, entry in sorted(parsed["entries"].items()):                                                           # 연번 오름차순으로 각각 독립 청크 단위 생성
        title = parsed["index"][entry_no]["title"]                                                                      # 원문 목차에서 해당 연번의 물품 제목 확보
        header = f"품목분류 변경고시 연번 {entry_no}: {title}"                                                                    # 임베딩 입력에만 붙일 문서·연번 문맥
        whole = token_count(body[entry["start"]:entry["end"]]) <= MAX_TOKENS                                            # 머리말을 제외한 원문 연번이 토큰 상한 안인지 판정
        spans = [(entry["start"], entry["end"])] if whole else pack(
            body, line_pieces(body, entry["start"], entry["end"]), OVERLAP_TOKENS)
        chunks += [make_chunk(body, start, end, header, page_of) for start, end in spans]                               # 오프셋별 청크를 만들고 페이지 위치 함수 전달
    return chunks                                                                                                       # 전체 고시 연번에서 생성한 청크 반환


# ==============================================================
# 통칙 및 부·류의 주를 의미 단위로 묶고 길면 절 경계나 줄 경계로 분할
# 현행 스키마의 페이지 내부 고정 청크 테이블을 따로 구축하는 루틴은 여기에 없다.
# ==============================================================
def schedule_chunks(parsed: dict) -> list[dict]:
    """통칙 한 호 또는 부·류의 주 단위. 위치는 가장 좁은 항목(NOTE·ARTICLE·SECTION)이다."""
    body, locations = parsed["body"], parsed["locations"]                                                               # 원문 전문과 문서 위치 인덱스
    by_number = {item["no"]: item for item in locations}                                                                # 단위 시작 위치 ID로 원문 범위를 빠르게 찾는 맵

                                                                                                                        # ==============================================================
                                                                                                                        # 같은 오프셋을 포함하는 위치 중 길이가 가장 짧은 항목 번호를 선택
                                                                                                                        # ==============================================================
    def narrowest(offset: int) -> int:
        covering = [item for item in locations if item["start"] <= offset < item["end"]]                                # 오프셋을 포함하는 모든 상·하위 위치 구간
        return min(covering, key=lambda item: item["end"] - item["start"])["no"]                                        # 범위 길이가 가장 짧은 세부 위치의 ID 선택

    chunks = []                                                                                                         # 통칙·부·류 주 단위 청크 누적 목록

    for unit in parsed["units"]:                                                                                        # 파서가 만든 의미 단위마다 독립 청크 범위 계산
        whole = by_number[unit["no"]]                                                                                   # 해당 통칙 또는 부·류 주의 전문 범위
        header = f"{unit['context']} - {unit['title']}"                                                                 # 상위 문맥과 단위 제목을 검색 입력에만 추가
        notes = sorted((item["start"], item["end"]) for item in locations if item["parent"] == unit["no"])              # 하위 주의 시작·끝 오프셋을 정렬

        if token_count(body[whole["start"]:whole["end"]]) <= MAX_TOKENS:                                                # 단위 전문이 상한 이내면 경계 유지
            spans = [(whole["start"], whole["end"])]                                                                    # 하위 항목을 따로 자르지 않는 단일 구간
        elif notes:
                                                                                                                        # 첫 주 앞의 제목 부분도 하나의 구간으로 둔다. 호 경계로 나누므로 겹치지 않는다.
            head = [(whole["start"], notes[0][0])] if notes[0][0] > whole["start"] else []
            spans = pack(body, head + notes, 0)                                                                         # 절 경계를 보존하고 겹치지 않게 인접 규정 구간 묶음
        else:
            spans = pack(body, line_pieces(body, whole["start"], whole["end"]), OVERLAP_TOKENS)                         # 하위 주 경계가 없으면 줄과 겹침 기준으로 분할
        chunks += [make_chunk(body, start, end, header, narrowest) for start, end in spans]                             # 가장 좁은 위치 ID를 찾으며 청크 레코드 생성
    return chunks                                                                                                       # 규정 문서에 속한 모든 청크 반환


# ==============================================================
# 고시 PDF와 규정 HWP를 파싱해 문서 업무 키별 청크를 반환
# ==============================================================
def all_chunks() -> dict[str, list[dict]]:
    """{DOCUMENT_KEY: 청크 목록}."""
    return {NOTICE_DOCUMENT[0]: notice_chunks(parse_notice(catalog.NOTICE_FILE)),                                       # PDF 변경고시를 연번 단위로 파싱해 청크화
            SCHEDULE_DOCUMENT[0]: schedule_chunks(parse_schedule(catalog.SCHEDULE_FILE))}                               # HWP 관세율표를 규정 단위로 파싱해 청크화


# ==============================================================
# Oracle에 있는 판본 전문과 오프셋 본문이 일치하는 청크를 저장
# 이 도구는 이전 TCA_DOCUMENT 계열의 판본·정책·청크 번호 구조를 사용한다.
# 기존 복합 키는 보존하고 임베딩에 전달할 문맥 첨부 문자열은 메모리 결과에만 남긴다.
# ==============================================================
def save_chunks(connection: oracledb.Connection, documents: dict[str, list[dict]]) -> list[dict]:
    """청크를 저장하고 PK 를 붙인 목록을 돌려준다. 저장된 전문과 지금 파싱한 전문이 다르면 중단한다."""
    ids = {key[0]: value for key, value in                                                                              # SELECT 결과의 튜플 업무 키를 문서 키로 평탄화
           select_map(connection, "TCA_DOCUMENT", ["DOCUMENT_KEY"], "DOCUMENT_ID").items()}                             # 문서 업무 키별 기존 Oracle 식별자
    saved = []                                                                                                          # 저장되었거나 이미 존재하는 청크의 ID·임베딩 입력 목록

    for spec in (NOTICE_DOCUMENT, SCHEDULE_DOCUMENT):                                                                   # 두 문서 판본을 같은 검증·저장 절차로 처리
        document_key, _, version_key, _ = spec                                                                          # 문서 키와 판본 키만 청크 저장에 필요
        document_id = ids[document_key]                                                                                 # 부모 문서의 기존 DB 식별자
        version_no = select_map(connection, "TCA_DOCUMENT_VERSION", ["DOCUMENT_ID", "VERSION_KEY"],
                                "VERSION_NO")[(document_id, version_key)]                                               # 업무 키로 연결된 판본의 실제 번호 조회

        with connection.cursor() as cursor:                                                                             # DB에 보존된 판본 본문과 파서 입력 일치 여부 확인
            cursor.execute(f"SELECT EXTRACTED_BODY FROM {SCHEMA}.TCA_DOCUMENT_VERSION "
                           "WHERE DOCUMENT_ID = :d AND VERSION_NO = :v", d=document_id, v=version_no)
            body = cursor.fetchone()[0].read()                                                                          # Oracle 전문 CLOB을 실제 문자열로 읽어 파서 오프셋과 비교

        rows = []                                                                                                       # 신규 청크 행을 테이블 컬럼 구조로 변환해 담을 목록

        for number, chunk in enumerate(documents[document_key], start=1):                                               # 기존 테이블의 CHUNK_NO 규칙에 맞춰 1부터 순번 부여

            if body[chunk["START_OFFSET"]:chunk["END_OFFSET"]] != chunk["CHUNK_BODY"]:                                  # 원문 판본이 다르면 그 문서의 청크 추가 전 오류로 중단
                raise ValueError(f"저장된 전문과 청크가 다릅니다: {document_key} 청크 {number}")                                       # 다른 판본 원문에 오프셋을 적용해 잘못 저장하지 않도록 중단
            key = {"DOCUMENT_ID": document_id, "VERSION_NO": version_no, "CHUNK_POLICY_KEY": CHUNK_POLICY_KEY,          # 문서·판본·정책·순번의 청크 복합키 구성
                   "CHUNK_NO": number}
            rows.append(key | {name: value for name, value in chunk.items() if name != "search_text"})                  # 검색용 머리말은 제외하고 원문 청크 컬럼만 저장 대상화
            saved.append(key | {"search_text": chunk["search_text"], "TOKEN_COUNT": chunk["TOKEN_COUNT"]})              # 임베딩 입력 문자열은 DB 행과 분리해 메모리에 보존
        add_missing(connection, "TCA_DOCUMENT_CHUNK",                                                                   # 복합 업무 키에 없는 청크만 추가
                    ["DOCUMENT_ID", "VERSION_NO", "CHUNK_POLICY_KEY", "CHUNK_NO"], rows)
    return saved                                                                                                        # 이후 벡터 존재·본문 해시 검사에 쓸 목록 반환


# ==============================================================
# 벡터가 없거나 현 입력 해시와 저장 시점의 입력 해시가 다른 청크를 선별
# ==============================================================
def pending_embeddings(connection: oracledb.Connection, chunks: list[dict]) -> list[dict]:
    """벡터가 없거나 임베딩 입력이 바뀐 청크."""
    with connection.cursor() as cursor:                                                                                 # 이미 벡터가 저장된 청크의 입력 지문 확인
        cursor.execute(f"SELECT DOCUMENT_ID, VERSION_NO, CHUNK_NO, SEARCH_TEXT_HASH FROM {SCHEMA}.TCA_DOCUMENT_CHUNK "
                       "WHERE CHUNK_POLICY_KEY = :p AND EMBEDDING IS NOT NULL", p=CHUNK_POLICY_KEY)
        done = {(row[0], row[1], row[2]): row[3] for row in cursor}                                                     # 문서·판본·순번 키에 저장된 검색 입력 해시 연결
    return [chunk for chunk in chunks                                                                                   # 새 입력 해시가 필요하거나 벡터가 없는 청크 필터링
            if done.get((chunk["DOCUMENT_ID"], chunk["VERSION_NO"], chunk["CHUNK_NO"]))
            != sha256_text(chunk["search_text"])]                                                                       # 기존 해시와 다르거나 벡터가 없는 청크만 반환


# ==============================================================
# 임베딩을 배치 요청하고 개수·차원을 확인한 뒤 Oracle VECTOR와 입력 해시를 함께 갱신
# 기존 청크의 본문은 유지하고 벡터·시각·갱신 사용자를 변경한다. 과거 배치 커밋은 이후 실패와 별개다.
# ==============================================================
def embed(connection: oracledb.Connection, pending: list[dict]) -> None:
    """배치마다 commit 하므로 중간에 실패해도 다시 실행하면 남은 것만 처리한다."""
    client = OpenAI(timeout=60.0, max_retries=2)                                                                        # 명시적 --embed 실행 시 쓸 제한시간·재시도 OpenAI 클라이언트
    statement = (f"UPDATE {SCHEMA}.TCA_DOCUMENT_CHUNK SET EMBEDDING = :embedding, SEARCH_TEXT_HASH = :hash, "           # 벡터·해시·시각·갱신자를 같은 청크 행에 갱신하는 SQL
                 "EMBEDDING_CREATED_AT = COALESCE(EMBEDDING_CREATED_AT, :at), EMBEDDING_UPDATED_AT = :at, "
                 "UPDATE_DATE = SYSTIMESTAMP, UPDATE_USER_ID = :writer "
                 "WHERE DOCUMENT_ID = :document AND VERSION_NO = :version AND CHUNK_POLICY_KEY = :policy "
                 "AND CHUNK_NO = :chunk")

    for start in range(0, len(pending), EMBED_BATCH):                                                                   # 대기 청크를 정해진 최대 API 요청 수로 분할
        batch = pending[start:start + EMBED_BATCH]                                                                      # 이번 임베딩 API 요청 단위
        response = client.embeddings.create(model=EMBEDDING_MODEL, input=[chunk["search_text"] for chunk in batch])     # 검색 문맥 머리말을 포함한 문자열을 유료 API에 전송
        vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]                       # 응답 index 순으로 정렬해 입력 배치와 벡터를 정확히 짝지음

        if len(vectors) != len(batch) or any(len(vector) != EMBEDDING_DIMENSION for vector in vectors):                 # 요청 응답 수·차원 검증으로 잘못된 벡터 저장 방지
            raise ValueError("임베딩 응답의 개수 또는 차원이 다릅니다.")                                                                 # 대상 청크와 1:1 대응하지 않거나 저장 차원이 다르면 배치 저장 중단
        now = datetime.now(catalog.KST)                                                                                 # 배치 갱신 시각을 설정된 한국 시간대로 통일

        with connection.cursor() as cursor:                                                                             # Oracle VECTOR 갱신을 위한 cursor 수명 관리
            cursor.executemany(statement, [                                                                             # 인덱스 순서가 검증된 벡터를 Oracle 행에 일괄 반영
                {"embedding": array.array("f", vector), "hash": sha256_text(chunk["search_text"]), "at": now,
                 "writer": PIPELINE_USER, "document": chunk["DOCUMENT_ID"], "version": chunk["VERSION_NO"],
                 "policy": chunk["CHUNK_POLICY_KEY"], "chunk": chunk["CHUNK_NO"]}
                for chunk, vector in zip(batch, vectors)])
        connection.commit()                                                                                             # 승인된 배치의 VECTOR UPDATE와 입력 해시를 한 턴에 확정
        print(f"  임베딩 {start + len(batch):,}/{len(pending):,}")                                                         # 성공적으로 커밋된 처리 누계 출력


# ==============================================================
# 로컬에서 계획을 출력한 뒤 --execute에서 청크 저장, --embed도 있으면 유료 임베딩 실행
# 기본은 파일 파싱과 토큰 추정만 하며 Oracle 연결과 외부 모델 호출은 별도 분기다.
# ==============================================================
def main() -> None:
    import sys                                                                                                          # 공통 옵션 파서에 넘기기 전에 --embed 플래그를 별도 처리

    wants_embedding = "--embed" in sys.argv                                                                             # 유료 API 호출을 추가로 요청했는지 기억

    if wants_embedding:
        sys.argv.remove("--embed")                                                                                      # 공통 파서가 모르는 옵션을 처리하기 전에 인자 목록에서 제거
    args = parse_arguments("TCA 청크 생성·임베딩 (--embed 는 --execute 와 함께)")                                                  # 공통 --execute 및 데이터베이스 인자 파싱
    documents = all_chunks()                                                                                            # 원천 PDF·HWP를 읽어 청크를 메모리에서 생성
    total = 0                                                                                                           # 모든 문서의 임베딩 토큰 추정 합계

    for key, chunks in documents.items():                                                                               # 문서 종류별 청크 수와 토큰 사용량 요약
        tokens = sum(chunk["TOKEN_COUNT"] for chunk in chunks)                                                          # 문서의 청크 토큰 수 합계
        total += tokens                                                                                                 # 전체 비용 추정에 쓸 합계 누적
        print(f"{key}: 청크 {len(chunks):,} / 토큰 {tokens:,} / 최대 {max(c['TOKEN_COUNT'] for c in chunks):,}")              # 문서별 최대 청크 포함 계획 출력
    count = sum(len(chunks) for chunks in documents.values())                                                           # 두 문서 전체 청크 수
    print(f"합계 청크 {count:,} / 토큰 {total:,} / 예상 비용 ${total / 1_000_000 * USD_PER_MILLION_TOKENS:.4f} "
          f"({EMBEDDING_MODEL}, API 요청 약 {(count + EMBED_BATCH - 1) // EMBED_BATCH}회)")                                 # 고정 단가 예상 비용과 요청 수 요약

    if not args.execute:                                                                                                # 파일 파싱·토큰 추정만 실행한 dry-run 경로
        print("dry-run: 저장하지 않았습니다.")
        return                                                                                                          # 계획 모드에서는 DB 연결·저장·임베딩 API 요청 없이 종료

    with open_connection() as connection:                                                                               # --execute 이후에만 Oracle 세션을 열어 청크 저장
        saved = save_chunks(connection, documents)                                                                      # 판본 원문 일치 확인 후 정책 키별 청크 행을 누락분 저장
        pending = pending_embeddings(connection, saved)                                                                 # 새롭거나 검색 입력 본문이 달라진 벡터 대상 선별
        print(f"임베딩이 필요한 청크 {len(pending):,} / 토큰 {sum(c['TOKEN_COUNT'] for c in pending):,}")                          # 실제 해시 기준으로 남은 벡터 대상과 토큰 표시

        if wants_embedding and pending:                                                                                 # 두 실행 플래그 분기를 통과하고 갱신 대상이 있을 때만 서비스 요청
            embed(connection, pending)                                                                                  # 명시한 --embed 조건에서만 유료 임베딩 API와 Oracle 갱신 실행


if __name__ == "__main__":
    main()                                                                                                              # 모듈 직접 실행일 때만 청크 생성·저장 절차 진입
