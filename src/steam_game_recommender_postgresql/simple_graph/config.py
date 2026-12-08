"""Simple Graph 단일 질문 게임 추천 RAG(Neo4j Cypher)의 모델·검색 상수와 파일 경로입니다."""

from pathlib import Path                                                                                       # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[3]                                                             # pyproject.toml이 있는 저장소 루트

# 임베딩·답변 모델 (Neo4j SG_GAME.EMBEDDING으로 복사된 Oracle GAME.EMBEDDING을 만든 모델·차원과 같아야 벡터 검색이 맞음)
EMBEDDING_MODEL = "text-embedding-3-small"                                                                     # 질문 임베딩 모델
EMBEDDING_DIMENSION = 1536                                                                                     # 질문·저장 벡터 차원
ANSWER_MODEL = "gpt-6-luna"                                                                                    # 게임 추천 답변 모델

# 검색 상수 (기존 Oracle Simple·Basic과 같은 값이어야 검색 순위가 같음)
SEARCH_TOP_K = 10                                                                                              # BM25·Vector·Hybrid_RRF·재순위화 결과 수
KEYWORD_RRF_TOP_K = 3                                                                                          # Cypher_Keyword_RRF 최종 결과 수
RRF_CANDIDATE_K = 20                                                                                           # Cypher 키워드·벡터 검색이 RRF에 넘기는 후보 수
RRF_C = 60                                                                                                     # RRF 점수 1 / (RRF_C + 순위)의 순위 보정 상수
GRAPH_CONCEPT_TOP_K = 5                                                                                        # Graph_Concept 가 RRF 에 쓰는 상위 개념 개수
GRAPH_CANDIDATE_K = 20                                                                                         # 개념 경로가 RRF 에 넘기는 게임 후보 최대 수
GRAPH_CONCEPT_EVIDENCE_PER_GAME = 3                                                                            # 게임마다 답변 근거로 붙이는 개념 근거 최대 수 (질문과 가까운 개념부터)
GRAPH_EVIDENCE_TEXT_MAX_CHARS = 400                                                                            # 개념 근거문 한 건의 프롬프트 글자 수 상한
RERANKER_MODEL = ANSWER_MODEL                                                                                  # 재순위화에 쓰는 OpenAI 모델 (로컬 모델 사용 안 함)

# 파일 경로 (기존 데이터·로그 위치를 그대로 사용)
GOLDEN_DATASET_PATH = PROJECT_ROOT / "notebooks" / "59-8-2_steam_golden_dataset.jsonl"                         # 화면·CLI에서 고를 골든 질문
GOLDEN_MANIFEST_PATH = PROJECT_ROOT / "notebooks" / "59-8-2_steam_golden_manifest.json"                        # 검색 대상 게임 ID 범위
CYPHER_LOG_PATH = PROJECT_ROOT / "logs" / "steam_game_recommender_postgresql" / "simple_graph" / "cypher.log"  # 재실행용 replay Cypher 파일 로그
