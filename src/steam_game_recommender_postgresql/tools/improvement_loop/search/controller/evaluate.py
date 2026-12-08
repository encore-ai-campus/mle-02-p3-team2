"""검색 설정 채점기: simple_graph 의 Graph_Hybrid_RRF 검색을 설정 하나로 실행해 튜닝 또는 숨긴 세트로 채점합니다.

사용: python evaluate.py <설정 json 경로> <tune|holdout>
출력: 점수 JSON 한 줄 (hit3 = 정답 게임이 위 3개 안에 든 비율, mrr = 1 / 정답 순위의 평균, 10위 밖은 0)
질문 임베딩은 미리 저장한 파일을 쓰므로 OpenAI API 를 부르지 않는다. Neo4j 는 읽기 전용 조회만 한다.
Codex 는 이 파일을 고칠 수 없다 (작업 영역 밖, 실행기가 해시로 변경을 감시).
"""

import hashlib                                                                                                                      # 질문 원문 -> 저장된 임베딩 찾기
import json                                                                                                                         # 설정·질문·벡터 JSON 읽기
import sys                                                                                                                          # 명령행 인자와 출력 인코딩
from pathlib import Path                                                                                                            # 질문·벡터 파일 경로

from kiwipiepy import Kiwi                                                                                                          # 한국어 형태소 분석기 (BM25 질문 단어 추출)

from steam_game_recommender_postgresql.simple_graph import game_graph_search_service, game_search_service        # 설정 상수를 바꿔 끼울 기존 검색 모듈
from steam_game_recommender_postgresql.simple_graph.config import EMBEDDING_DIMENSION, EMBEDDING_MODEL           # 저장된 질문 벡터가 맞는지 확인할 기준
from steam_game_recommender_postgresql.simple_graph.game_graph_search_service import search_graph_hybrid         # BM25·Vector·개념 검색 + RRF
from steam_game_recommender_postgresql.simple_graph.game_repository import (                                     # Neo4j 읽기 전용 세션과 게임 본문 조회
    close_neo4j_session, create_neo4j_session, load_games,
)
from steam_game_recommender_postgresql.simple_graph.golden_dataset_repository import load_search_scope_game_ids  # 검증된 검색 범위 200게임
from steam_game_recommender_postgresql.evaluation.simple_evaluation_service import evaluate_retrieval              # 기존 검색 지표 (hit_rate, mrr, recall@k)
from steam_game_recommender_postgresql.tools.improvement_loop.config import HIDDEN_ROOT                          # 숨긴 평가 세트 위치

DATA_DIR = Path(__file__).resolve().parent / "data"                                                                                 # 튜닝 질문과 질문 벡터 (Codex 에게 결과를 보여 주는 세트)
HIDDEN_DIR = HIDDEN_ROOT / "search"                                                                                                 # 숨긴 평가 질문과 벡터 (작업 영역·저장소 밖, Git 제외)
LIMITS = {"rrf_c": (1, 200), "graph_concept_top_k": (1, 20), "graph_candidate_k": (5, 50)}                                          # 설정 칸마다 허용하는 정수 범위


# ==============================================================
# 설정 모양 검사: 틀리면 ValueError (채점하지 않음)
# 입력: 설정 사전 / 반환: 없음
# ==============================================================
def check_config(config: dict) -> None:

    if not isinstance(config, dict) or set(config) != set(LIMITS):                                                                  # 사전이 아니거나 칸이 빠지거나 더 있음
        raise ValueError(f"설정 칸은 {sorted(LIMITS)} 셋이어야 합니다")

    for key, (low, high) in LIMITS.items():                                                                                         # 칸 이름과 (최솟값, 최댓값)
        value = config[key]                                                                                                         # 후보가 제안한 값

        # bool 은 int 의 하위 형이라 따로 거른다. low <= value <= high 는 범위 검사다.
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"{key} 는 {low} ~ {high} 사이 정수")

    if config["graph_candidate_k"] < config["graph_concept_top_k"]:                                                                 # 후보 수가 개념 수보다 적으면 개념 경로가 무의미해짐
        raise ValueError("graph_candidate_k 는 graph_concept_top_k 이상이어야 합니다")


# ==============================================================
# 세트 이름에 맞는 질문과 저장된 질문 벡터를 읽음
# 입력: 세트 이름(tune|holdout) / 반환: (질문 목록, {질문 해시: 벡터})
# ==============================================================
def load_cases(split: str) -> tuple[list[dict], dict[str, list[float]]]:
    folder = DATA_DIR if split == "tune" else HIDDEN_DIR                                                                            # 숨긴 세트는 작업 영역 밖 폴더에서만 읽음
    cases = [
        json.loads(line)                                                                                                            # JSONL 한 줄 = 질문 하나 (id, question, gold)
        for line in (folder / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()                                                                                                             # 빈 줄 제외
    ]
    vectors = {}                                                                                                                    # 질문 해시 -> 저장된 임베딩

    for line in (folder / f"{split}_vectors.jsonl").read_text(encoding="utf-8").splitlines():                                       # 벡터 파일의 줄

        if line.strip():
            record = json.loads(line)                                                                                               # 벡터 기록 하나

            # 다른 모델·차원의 벡터로 검색하면 점수가 의미 없으므로 중단한다.
            if record["embedding_model"] != EMBEDDING_MODEL or record["dimension"] != EMBEDDING_DIMENSION:
                raise ValueError("저장된 질문 벡터의 모델·차원이 검색 설정과 다릅니다")
            vectors[record["question_sha256"]] = record["embedding"]
    return cases, vectors                                                                                                           # (질문 목록, 해시별 벡터)


# ==============================================================
# 게임 목록에서 정답 게임의 순위를 찾음
# 입력: 게임 목록(id 포함), 정답 ID 목록 / 반환: 처음 나온 정답의 순위 (목록에 없으면 None)
# ==============================================================
def gold_rank(games: list[dict], gold: list[str]) -> int | None:

    for rank, game in enumerate(games, start=1):                                                                                    # 1위부터 확인

        if game["id"] in gold:                                                                                                      # 정답 게임을 처음 만난 순위
            return rank
    return None                                                                                                                     # 목록 안에 정답 없음


# ==============================================================
# 설정 하나로 세트의 모든 질문을 검색하고 채점
# 입력: 설정 사전 또는 설정 json 경로, 세트 이름 / 반환: hit3, mrr, hit10, 틀린 질문과 경로별 정답 순위
# region 설정을 검색에 적용하는 방법
# 검색 알고리즘은 simple_graph 의 search_graph_hybrid 를 그대로 호출한다. 이 프로세스 안에서만
# RRF_C, GRAPH_CONCEPT_TOP_K, GRAPH_CANDIDATE_K 모듈 상수를 설정값으로 바꿔 끼우고, 서비스 설정(config.py)은 건드리지 않는다.
# 평가 대상은 재순위화(LLM) 전의 Graph_Hybrid_RRF 상위 10건이다.
# endregion
# ==============================================================
def evaluate(config: dict | str | Path, split: str) -> dict:

    # ---------- 1. 설정 읽기·검사와 평가 질문 준비 ----------

    if not isinstance(config, dict):                                                                                                # 경로로 받은 경우 파일에서 읽음
        config = json.loads(Path(config).read_text(encoding="utf-8-sig"))                                                           # BOM 이 붙은 파일도 읽음
    check_config(config)                                                                                                            # 범위를 벗어나면 채점 전에 중단
    cases, vectors = load_cases(split)                                                                                              # 질문 목록과 저장된 질문 벡터

    # ---------- 2. 이 프로세스의 검색 상수만 후보 설정으로 교체 ----------

    game_search_service.RRF_C = config["rrf_c"]                                                                                     # RRF 점수 1 / (c + 순위) 의 c
    game_graph_search_service.GRAPH_CONCEPT_TOP_K = config["graph_concept_top_k"]                                                   # 질문과 가까운 개념 수
    game_graph_search_service.GRAPH_CANDIDATE_K = config["graph_candidate_k"]                                                       # 개념 경로가 RRF 에 넘기는 게임 후보 수


    # ---------- 3. 문항별 검색과 지표 계산 ----------
    game_ids = load_search_scope_game_ids()                                                                                         # 검색 대상 게임 ID 목록
    kiwi = Kiwi()                                                                                                                   # 질문 형태소 분석기 (문항마다 재사용)
    session = create_neo4j_session()                                                                                                # 읽기 전용 Neo4j 세션

    try:
        games = load_games(session, game_ids)                                                                                       # 대상 게임 본문을 한 번만 조회
        rows = []                                                                                                                   # 문항별 채점 결과

        for case in cases:                                                                                                          # 평가 질문 하나씩
            vector = vectors[hashlib.sha256(case["question"].encode("utf-8")).hexdigest()]                                          # 저장된 질문 벡터 (API 호출 없음)
            found = search_graph_hybrid(
                session,                                                                                                            # Neo4j 세션
                case["question"],                                                                                                   # 질문 원문 (BM25 단어 추출)
                vector,                                                                                                             # 질문 임베딩 (Vector·개념 경로)
                game_ids,                                                                                                           # 검색 범위
                games,                                                                                                              # 조회해 둔 게임 본문
                kiwi                                                                                                                # 형태소 분석기
            )                                                                                                                       # 반환: 검색 경로 이름 -> 순위 목록
            ranked_ids = [game["id"] for game in found["Graph_Hybrid_RRF"]]                                                         # 세 경로를 RRF 로 합친 순위의 게임 ID
            metrics = evaluate_retrieval(ranked_ids, case["gold"])                                                                  # 기존 Hit Rate·MRR·Recall@k 공식
            rows.append({
                "id": case["id"],                                                                                                   # 문항 ID
                "question": case["question"],                                                                                       # 질문
                "gold": case["gold"],                                                                                               # 정답 게임 ID 목록
                "metrics": metrics,                                                                                                 # 검색 지표
                "rank": gold_rank(found["Graph_Hybrid_RRF"], case["gold"]),                                                         # 합친 순위에서 정답 위치
                "top3": ranked_ids[:3],                                                                                             # 상위 3개 게임 ID
                "path_ranks": {
                    name: gold_rank(found[name], case["gold"])                                                                      # 경로별 정답 순위 (실패 원인 분석용)
                    for name in ("BM25", "Vector", "Graph_Concept")
                }
            })
    finally:
        close_neo4j_session(session)                                                                                                # 성공·실패와 관계없이 세션 정리

    # ---------- 4. 세트 전체 지표와 실패 문항 ----------
    count = len(rows)                                                                                                               # 채점한 문항 수 (평균의 분모)
    return {
        "split": split,                                                                                                             # 세트 이름
        "n": count,                                                                                                                 # 문항 수
        "items": rows,                                                                                                              # 문항별 결과
        "hit3": round(sum(row["metrics"]["recall@3"] for row in rows) / count, 3),                                                  # 정답이 하나뿐인 질문이라 recall@3 = 상위 3개 안에 든 비율
        "mrr": round(sum(row["metrics"]["mrr"] for row in rows) / count, 3),                                                        # 정답 순위 역수의 평균 (10위 밖은 0)
        "hit10": round(sum(row["metrics"]["hit_rate"] for row in rows) / count, 3),                                                 # 상위 10개 안에 정답이 있는 비율
        "failures": [
            {key: row[key] for key in ("id", "question", "gold", "rank", "top3", "path_ranks")}                                     # Codex 에게 보여 줄 항목만 선택
            for row in rows
            if row["rank"] is None or row["rank"] > 3                                                                               # 위 3개 밖의 질문과 어느 경로가 정답을 찾았는지
        ],
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")                                                                                        # Windows 기본 cp949 대신 utf-8 로 출력
    sys.stderr.reconfigure(encoding="utf-8")                                                                                        # 설정 검사 오류 문장도 utf-8 로
    print(json.dumps(evaluate(sys.argv[1], sys.argv[2]), ensure_ascii=False))
