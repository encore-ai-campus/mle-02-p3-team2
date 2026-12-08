"""평가 질문의 임베딩을 한 번 만들어 파일로 저장합니다 (질문당 임베딩 API 1회, 이후 루프 채점은 API 를 부르지 않음).

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
실행 명령: uv run python -m steam_game_recommender_postgresql.tools.improvement_loop.search.controller.build_question_vectors <tune|holdout>
이미 저장된 질문은 다시 만들지 않고 새 질문만 추가한다 (기존 줄을 덮어쓰거나 지우지 않음).
"""

import hashlib                                                                                                                           # 질문 원문 해시 (저장된 벡터 찾기 키)
import json                                                                                                                              # 질문·벡터 JSONL 입출력
import sys                                                                                                                               # 세트 이름 인자
import time                                                                                                                              # 생성 시각 기록

from openai import OpenAI                                                                                                                # 질문 임베딩 API client

from common.query_log_config import load_project_environment                                                          # 저장소 .env 로딩 (OPENAI_API_KEY)
from steam_game_recommender_postgresql.simple_graph.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL                # 서비스와 같은 임베딩 모델·차원
from steam_game_recommender_postgresql.simple_graph.game_search_service import embed_question                         # 기존 질문 임베딩 함수 (차원·유한값 검사 포함)
from steam_game_recommender_postgresql.tools.improvement_loop.search.controller.evaluate import DATA_DIR, HIDDEN_DIR  # 세트별 질문·벡터 폴더


# ==============================================================
# 세트의 질문 중 아직 벡터가 없는 것만 임베딩해 벡터 파일 끝에 추가
# 입력: 세트 이름(tune|holdout) / 반환: 새로 만든 질문 수
# ==============================================================
def build_vectors(split: str) -> int:

    # ---------- 1. 질문 목록과 이미 만든 벡터 확인 ----------
    folder = DATA_DIR if split == "tune" else HIDDEN_DIR                                                                                 # 세트 이름에 따른 폴더
    vector_path = folder / f"{split}_vectors.jsonl"                                                                                      # 벡터를 쌓는 파일
    cases = [
        json.loads(line)                                                                                                                 # 질문 한 건 (id, question, gold)
        for line in (folder / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()                                                                                                                  # 빈 줄 제외
    ]
    done = set()                                                                                                                         # 벡터가 이미 있는 질문 해시

    if vector_path.exists():                                                                                                             # 이전에 만든 벡터가 있으면
        saved = vector_path.read_text(encoding="utf-8").splitlines()                                                                     # 저장된 줄
        done = {json.loads(line)["question_sha256"] for line in saved if line.strip()}                                                   # 해시만 집합으로

    # ---------- 2. 새 질문만 임베딩해 파일 끝에 추가 ----------
    load_project_environment()                                                                                                           # .env 의 API 키 로딩
    client = OpenAI(max_retries=0, timeout=30.0)                                                                                         # 자동 재시도 없이 30초 제한
    created = 0                                                                                                                          # 이번에 만든 벡터 수

    try:

        with open(vector_path, "a", encoding="utf-8") as file:                                                                           # "a": 기존 줄을 지우지 않고 추가

            for case in cases:
                digest = hashlib.sha256(case["question"].encode("utf-8")).hexdigest()                                                    # 질문 원문 해시

                if digest in done:                                                                                                       # 이미 만든 질문은 API 를 부르지 않음
                    continue
                record = {
                    "question_id": case["id"],                                                                                           # 문항 ID
                    "question": case["question"],                                                                                        # 질문 원문
                    "question_sha256": digest,                                                                                           # 채점기가 벡터를 찾는 키
                    "embedding_model": EMBEDDING_MODEL,                                                                                  # 임베딩 모델
                    "dimension": EMBEDDING_DIMENSION,                                                                                    # 벡터 차원
                    "embedding": embed_question(client, case["question"]),                                                               # 임베딩 API 호출
                    "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())                                                 # 생성 시각(UTC)
                }
                file.write(json.dumps(record, ensure_ascii=False) + "\n")                                                                # JSONL 한 줄
                created += 1
    finally:
        client.close()                                                                                                                   # API 연결 정리
    return created                                                                                                                       # 새로 만든 질문 수


if __name__ == "__main__":
    print("새로 만든 질문 벡터:", build_vectors(sys.argv[1]))
