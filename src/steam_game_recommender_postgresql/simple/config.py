"""Simple 단일 질문 게임 추천 RAG의 모델·검색 상수와 파일 경로입니다."""

from pathlib import Path                                                                           # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[3]                                                 # pyproject.toml이 있는 저장소 루트

# 임베딩·답변 모델 (PostgreSQL game.embedding을 만든 모델·차원과 같아야 벡터 검색이 맞음)
EMBEDDING_MODEL = "text-embedding-3-small"                                                         # 질문 임베딩 모델
EMBEDDING_DIMENSION = 1536                                                                         # 질문·저장 벡터 차원
ANSWER_MODEL = "gpt-6-luna"                                                                        # 게임 추천 답변 모델

# 검색 상수 (Basic과 같은 값이어야 검색 순위가 같음)
SEARCH_TOP_K = 10                                                                                  # BM25·Vector·Hybrid_RRF·재순위화 결과 수
KEYWORD_RRF_TOP_K = 3                                                                              # SQL_Keyword_RRF 최종 결과 수
RRF_CANDIDATE_K = 20                                                                               # SQL 키워드·벡터 검색이 RRF에 넘기는 후보 수
RRF_C = 60                                                                                         # RRF 점수 1 / (RRF_C + 순위)의 순위 보정 상수
RERANKER_MODEL = ANSWER_MODEL                                                                      # 재순위화에 쓰는 OpenAI 모델 (로컬 모델 사용 안 함)

# PostgreSQL 접속 정책 (접속 URL 은 .env 에서만 읽고, 세션은 항상 읽기 전용)
DB_URL_ENV = "DB_URL"                                                                              # Common DatabaseManager가 읽는 접속 URL 환경변수 이름

# 파일 경로 (기존 데이터·로그 위치를 그대로 사용)
GOLDEN_DATASET_PATH = PROJECT_ROOT / "notebooks" / "59-8-2_steam_golden_dataset.jsonl"             # 화면·CLI에서 고를 골든 질문
GOLDEN_MANIFEST_PATH = PROJECT_ROOT / "notebooks" / "59-8-2_steam_golden_manifest.json"            # 검색 대상 게임 ID 범위
SQL_LOG_PATH = PROJECT_ROOT / "logs" / "steam_game_recommender_postgresql" / "simple" / "sql.log"  # 재실행용 replay SQL 파일 로그
