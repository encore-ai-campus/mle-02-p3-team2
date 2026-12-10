"""Simple Project GraphRAG 의 모델·검색 상수와 파일 경로입니다."""

from pathlib import Path                                                                   # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[3]                                         # pyproject.toml이 있는 저장소 루트

# 임베딩·답변 모델 (Neo4j SG_GAME.EMBEDDING 을 만든 모델·차원과 같아야 벡터 검색이 맞음)
EMBEDDING_MODEL = "text-embedding-3-small"                                                 # 질문 임베딩 모델
EMBEDDING_DIMENSION = 1536                                                                 # 질문·저장 벡터 차원
ANSWER_MODEL = "gpt-6-luna"                                                                # 답변·검증·전략 선택 모델
RERANKER_MODEL = ANSWER_MODEL                                                              # 재순위화 모델

# 검색 상수 (Lite Project 와 같은 값이어야 검색 순위가 같음)
SEARCH_TOP_K = 10                                                                          # BM25·Vector·결합·재순위화 결과 수
RRF_C = 60                                                                                 # RRF 점수 1 / (RRF_C + 순위)의 순위 보정 상수
KEYWORD_RRF_TOP_K = 3                                                                      # 부모 클래스(RAG 검색)용. 그래프 검색은 쓰지 않는다
RRF_CANDIDATE_K = 20                                                                       # 부모 클래스(RAG 검색)용. 그래프 검색은 쓰지 않는다

# 그래프 검색
GRAPH_CONCEPT_TOP_K = 5                                                                    # 질문과 가까운 개념의 선택 개수
GRAPH_CANDIDATE_K = 20                                                                     # 개념 관계로 찾을 게임 후보 상한
GRAPH_CONCEPT_EVIDENCE_PER_GAME = 3                                                        # 최종 게임마다 붙일 개념 근거 상한
GRAPH_EVIDENCE_TEXT_MAX_CHARS = 400                                                        # 근거 글 한 건의 글자 수 상한
MULTIHOP_LIMIT = 50                                                                        # Multi-hop 연결 게임 후보 상한
MULTIHOP_PATH_LIMIT = 3                                                                    # 게임마다 근거로 남길 경로 수 (희소한 개념부터)
SEED_LIMIT = 3                                                                             # 질문 하나에서 인정할 기준 게임 수

# 요청 로그와 파일 경로
LOG_PROJECT = "steam_game_recommender_postgresql"                                          # 파일 쿼리 로그의 PROJECT 값
LOG_MODULE = "simple_project_graph"                                                        # 파일 쿼리 로그의 MODULE 값
CYPHER_LOG_PATH = PROJECT_ROOT / "logs" / LOG_PROJECT / LOG_MODULE / "cypher.log"          # 재실행용 replay Cypher 파일 로그
GOLDEN_DATASET_PATH = PROJECT_ROOT / "notebooks" / "59-8-2_steam_golden_dataset.jsonl"     # 화면·CLI에서 고를 골든 질문
GOLDEN_MANIFEST_PATH = PROJECT_ROOT / "notebooks" / "59-8-2_steam_golden_manifest.json"    # 평가 검색 범위 게임 ID
