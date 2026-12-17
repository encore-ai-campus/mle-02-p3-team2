"""분류 사례·원산지결정기준·무역규제의 임베딩을 Oracle EMBEDDING 컬럼에 저장합니다. 기본은 계획만 출력합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_vector_index                         # 계획 (읽기)
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_vector_index --execute               # 기존 벡터 재사용
  uv run python -m trade_compliance_assistant.tools.data_pipeline.build_vector_index --execute --allow-api   # 없는 것은 생성 (유료)

PostgreSQL 판이 만든 로컬 색인 파일에 같은 본문의 벡터가 있으면 그대로 옮깁니다 (API 호출 없음).
Oracle 에 같은 본문 해시의 벡터가 이미 있으면 건너뜁니다. HS 품명은 임베딩하지 않습니다.
"""

import argparse                                                                                                              # 실행·모델 호출 허용과 기존 NPZ 경로를 명령행에서 선택
import hashlib                                                                                                               # 본문이 바뀌었는지 확인
from array import array                                                                                                      # VECTOR(FLOAT32) 바인드
from pathlib import Path                                                                                                     # 로컬 벡터 파일 경로를 Path로 처리

import numpy as np                                                                                                           # NPZ 배열과 Oracle 바인드 직전의 단정도 실수 변환
import oracledb                                                                                                              # 바인드 타입을 Oracle VECTOR로 지정
from openai import OpenAI                                                                                                    # 재사용할 수 없는 문서의 임베딩 생성

from ...simple.config import DB_SCHEMA, EMBEDDING_DIMENSION, EMBEDDING_MODEL, PROJECT_ROOT                                   # 대상 스키마와 절대 경로 기준, 임베딩 모델·차원
from ...simple_project.repository.trade_repository import TradeRepository                                                    # 이전 본문 조회를 시도하는 현행 Oracle Repository 의존성
from .oracle_connection import connect                                                                                       # 저장 벡터 해시 조회 및 업데이트용 연결

BATCH_SIZE = 100                                                                                                             # 임베딩 요청 하나에 담는 문서 수
MAX_CHARS = 6000                                                                                                             # 문서 하나에서 임베딩하는 글자 수 (PostgreSQL 판과 같다)
REUSE_PATH = PROJECT_ROOT / "data" / "trade_compliance_assistant_postgresql" / "vector_index.npz"                            # 재사용용 PostgreSQL 프로젝트가 생성한 로컬 임베딩 색인
# 문서 종류 -> (테이블, ID 컬럼). 문서 ID 의 마지막 부분이 그 테이블의 ID 이다.
TARGETS = {"case": ("TC_CLASSIFICATION_CASE", "CLASSIFICATION_CASE_ID"),
           "origin_rule": ("TC_ORIGIN_RULE", "ORIGIN_RULE_ID"),
           "measure": ("TC_TRADE_MEASURE", "TRADE_MEASURE_ID")}                                                              # 문서 종류별 구형 테이블과 업무 PK 열


# ==============================================================
# 최대 길이로 잘라낸 실제 임베딩 문자열의 UTF-8 해시 계산
# ==============================================================
def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()                                                                  # 실제 임베딩 입력 문자열의 SHA-256을 계산해 변경 여부 비교


# ==============================================================
# 이전 본문 조회 API로 사례·원산지 규정·규제 문서를 모으고 Repository를 닫음
# 호출하는 load_case_documents 등 세 메서드는 현재 가져오는 TradeRepository에 없어 진입부터 호환성 확인이 필요하다.
# ==============================================================
def load_documents() -> list[dict]:
    repository = TradeRepository()                                                                                           # Oracle 저장소 객체를 만들고 세 종류의 검색 문서 조회에 재사용

    try:
        return [*repository.load_case_documents(), *repository.load_origin_rule_documents(),                                 # 사례·원산지 규정·규제 문서 목록을 순서대로 하나로 결합
                *repository.load_measure_documents()]
    finally:
        repository.close()                                                                                                   # 조회 도중 예외가 나더라도 열린 Repository 자원을 정리


# ==============================================================
# 로컬 NPZ에서 모델 이름이 같은 경우에만 ID별 기존 해시·벡터를 읽음
# allow_pickle=False로 배열만 읽는다. 반환값이 빈 dict면 재사용 후보가 없다는 뜻이다.
# ==============================================================
def load_reusable(path: Path) -> dict[str, tuple[str, np.ndarray]]:
    """문서 ID -> (본문 해시, 벡터). 파일이 없거나 모델이 다르면 비어 있다."""

    if not path.exists():
        return {}                                                                                                            # 로컬 재사용 인덱스가 없으면 모든 문서를 신규 후보로 처리

    with np.load(path, allow_pickle=False) as index:                                                                         # 객체 배열 역직렬화를 막고 NPZ 배열만 읽음

        if str(index["model"]) != EMBEDDING_MODEL:
            return {}                                                                                                        # 현재 설정 모델과 다른 벡터는 의미 공간이 달라 재사용하지 않음
        return {doc_id: (value, vector) for doc_id, value, vector in
                zip(index["ids"].tolist(), index["digests"].tolist(), index["vectors"])}                                     # 세 배열을 같은 위치끼리 묶어 문서 ID별 해시와 벡터를 구성


# ==============================================================
# 구형 TC_ 테이블에서 이미 벡터가 있는 업무 키의 입력 해시를 수집
# ==============================================================
def stored_digests(connection: oracledb.Connection) -> dict[tuple[str, str], str]:
    found = {}                                                                                                               # (문서 종류, 업무 ID)를 키로 저장된 본문 해시를 모음

    with connection.cursor() as cursor:

        for kind, (table, column) in TARGETS.items():
            cursor.execute(f"SELECT {column}, SEARCH_TEXT_HASH FROM {DB_SCHEMA}.{table} WHERE EMBEDDING IS NOT NULL")        # 현재 벡터와 해시가 함께 저장된 행의 식별자 및 해시 조회
            found |= {(kind, row_id): value for row_id, value in cursor}                                                     # 조회 결과를 dict 병합 연산자로 누적해 종류별 키 충돌 방지
    return found                                                                                                             # 종류·업무 ID별 저장 본문 지문 반환


# ==============================================================
# 구형 대상의 한 행에 단정도 벡터·입력 해시와 갱신 시각을 바인딩
# 행 식별자에 정확히 한 행이 대응하지 않으면 오류를 낸다.
# ==============================================================
def save(connection: oracledb.Connection, document: dict, vector: list[float]) -> None:
    table, column = TARGETS[document["kind"]]                                                                                # 문서 종류에 대응하는 대상 테이블과 PK 컬럼 선택

    with connection.cursor() as cursor:                                                                                      # 해당 Oracle 행 한 건을 UPDATE하고 영향 행 수 확인
        cursor.setinputsizes(EMBEDDING=oracledb.DB_TYPE_VECTOR)                                                              # 드라이버가 배열을 VECTOR 바인드로 해석하도록 명시
        cursor.execute(
            f"UPDATE {DB_SCHEMA}.{table} SET EMBEDDING = :EMBEDDING, SEARCH_TEXT_HASH = :HASH, "
            f"EMBEDDING_UPDATED_AT = SYSTIMESTAMP WHERE {column} = :ROW_ID",
            EMBEDDING=array("f", np.asarray(vector, dtype=np.float32).tolist()),
            HASH=digest(document["text"][:MAX_CHARS]), ROW_ID=document["id"].rsplit(":", 1)[1])                              # 실제 임베딩 본문 해시와 문서 ID 마지막 조각을 바인드

        if cursor.rowcount != 1:
            raise RuntimeError(f"{document['id']} 에 해당하는 행이 {cursor.rowcount}건입니다.")                                         # PK 갱신 결과가 정확히 한 행이 아니면 데이터 연결 오류로 중단


# ==============================================================
# Oracle 벡터 저장 계획을 확인해 --execute에서 재사용 벡터를 쓰고 --allow-api도 있으면 누락분 생성
# 파일명과 달리 구현은 기존 VECTOR 컬럼 갱신이며 Vector Index DDL을 실행하지 않는다.
# 계획 모드도 조회 경로를 거치며, 재사용 배치와 신규 생성 배치는 따로 커밋한다.
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="무역 자료 임베딩을 Oracle 에 저장 (기본: 계획만)")                                         # 기본 실행이 계획 출력임을 CLI 도움말에 표시
    parser.add_argument("--execute", action="store_true", help="Oracle 에 저장")                                                # 명시한 경우에만 Oracle 갱신 허용
    parser.add_argument("--allow-api", action="store_true", help="재사용할 수 없는 문서는 임베딩 API 로 생성 (유료)")                          # 유료 임베딩 호출을 별도 동의 옵션으로 분리
    parser.add_argument("--from-index", type=Path, default=REUSE_PATH, help="재사용할 로컬 색인 파일")                                 # 기존 임베딩이 담긴 NPZ 위치를 바꿀 수 있게 설정
    args = parser.parse_args()                                                                                               # 실행 인자를 Namespace 객체로 파싱
    documents = load_documents()                                                                                             # 원천 데이터에서 임베딩 대상 텍스트를 모음
    reusable = load_reusable(args.from_index)                                                                                # 동일 모델로 만들어진 로컬 벡터만 재사용 후보로 삼음

    with connect() as connection:                                                                                            # 계획 조회와 명시된 저장 작업을 한 연결 컨텍스트에서 처리
        stored = stored_digests(connection)                                                                                  # DB에 저장된 벡터 입력 해시를 읽어 변경 여부 판단 준비
        pending = [doc for doc in documents                                                                                  # 현재 본문 해시가 DB 벡터 해시와 다른 문서만 변경 대상으로 선정
                   if stored.get((doc["kind"], doc["id"].rsplit(":", 1)[1])) != digest(doc["text"][:MAX_CHARS])]
        reuse = [doc for doc in pending                                                                                      # 누락분 중 로컬에 같은 ID와 본문 해시가 있는 행
                 if reusable.get(doc["id"], ("",))[0] == digest(doc["text"][:MAX_CHARS])]
        reused_ids = {doc["id"] for doc in reuse}                                                                            # 기존 NPZ 벡터로 처리할 문서 ID 집합
        create = [doc for doc in pending if doc["id"] not in reused_ids]                                                     # DB에도 없고 로컬 재사용 벡터도 없는 신규 생성 대상
        print(f"대상 {len(documents):,}건 · 이미 저장 {len(documents) - len(pending):,}건 · "
              f"기존 벡터 재사용 {len(reuse):,}건 · 새로 만들어야 함 {len(create):,}건")

        if not args.execute:                                                                                                 # 기본은 DB에 쓰지 않는 계획 전용 동작
            print("계획만 출력했습니다. Oracle 에 아무것도 쓰지 않았습니다.")
            return                                                                                                           # 기본 계획 모드는 조회 결과만 보여주고 쓰기 경로에 진입하지 않음

        for doc in reuse:                                                                                                    # API 호출 없이 로컬에서 확인한 기존 벡터만 저장
            save(connection, doc, reusable[doc["id"]][1])                                                                    # 본문 해시가 같은 로컬 벡터만 기존 Oracle 행에 저장
        connection.commit()                                                                                                  # 재사용 벡터 배치를 먼저 확정해 신규 API 처리와 트랜잭션을 분리

        if create and args.allow_api:                                                                                        # 별도 옵션이 있고 재사용 불가 문서가 있을 때만 유료 생성 진행
            client = OpenAI(max_retries=0, timeout=60.0)                                                                     # 자동 재시도 없이 제한 시간 내 응답을 받도록 API 클라이언트 생성

            for start in range(0, len(create), BATCH_SIZE):                                                                  # 신규 벡터 API 요청 크기를 배치 제한으로 나눔
                batch = create[start:start + BATCH_SIZE]                                                                     # 요청 크기 상한만큼 신규 문서를 나눈 배치
                response = client.embeddings.create(model=EMBEDDING_MODEL, dimensions=EMBEDDING_DIMENSION,
                                                    input=[doc["text"][:MAX_CHARS] for doc in batch])                        # 길이 제한된 원문을 OpenAI 임베딩 API에 전달

                for doc, item in zip(batch, response.data):                                                                  # 요청과 응답의 같은 순서 항목을 연결
                    save(connection, doc, item.embedding)                                                                    # 배치 응답 순서와 입력 문서를 연결해 벡터 저장
                connection.commit()                                                                                          # 각 API 배치를 별도 커밋해 처리 완료분을 DB에 반영
        saved = len(reuse) + (len(create) if args.allow_api else 0)                                                          # 재사용 및 API 생성 허용분을 합산해 저장 건수 계산
        print(f"저장 {saved:,}건" + (f" · 만들지 않은 문서 {len(create):,}건 (--allow-api)" if create and not args.allow_api else ""))


if __name__ == "__main__":
    main()
