"""무역 업무 RAG 의 모델·검색 상수, 접속 설정 이름, 파일 경로입니다.

이 파일은 네 패키지(simple, simple_graph, simple_project, simple_project_graph)에서 내용이 같다.
"""

from pathlib import Path                                                    # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[3]                          # pyproject.toml 이 있는 저장소 루트

# 모델 (벡터 색인을 만든 임베딩 모델·차원과 같아야 벡터 검색이 맞음)
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSION = 1536
ANSWER_MODEL = "gpt-6-luna"                                                 # 질문 분석·재순위화·답변·검증 모델

# PostgreSQL: 무역 전용 URL 이 있으면 그것을, 없으면 저장소 공통 DB_URL 을 쓴다
DB_URL_ENVS = ("TRADE_DB_URL", "DB_URL")
DB_SCHEMA = "trade_compliance_assistant"                                    # SQL 에 명시하는 스키마 (패키지 이름과 다르다)

# Neo4j: TRADE_NEO4J_* 를 하나라도 지정하면 넷 다 TRADE_ 값을 쓴다 (서로 다른 DB 의 값이 섞이지 않게)
NEO4J_KEYS = ("URI", "USERNAME", "PASSWORD", "DATABASE")

# 검색
SEARCH_TOP_K = 10                                                           # BM25·벡터·키워드 결과 수
EVIDENCE_TOP_K = 5                                                          # 재순위화 뒤 근거로 쓰는 서술형 문서 수
RRF_C = 60                                                                  # RRF 점수 1 / (RRF_C + 순위)
HS_CANDIDATE_K = 30                                                         # 품명으로 HS 코드를 고를 때의 후보 수
MAX_HS_CODES = 3                                                            # 질문 하나에서 조회할 HS 6자리 수
MAX_COUNTRIES = 3                                                           # 질문 하나에서 관세율을 조회할 수입국 수
MAX_TARIFF_LINES = 12                                                       # 관세율 근거 하나에 담는 국가 세번 수
MAX_CASES = 3                                                               # HS 코드로 조회하는 분류 사례 수
MAX_MEASURES = 8                                                            # 무역규제 조치 조회 수

# 요청 로그와 파일 경로
LOG_PROJECT = "trade_compliance_assistant_postgresql"
LOG_MODULE = __name__.split(".")[-2]                                        # 패키지 이름이 곧 모듈 구분
LOG_DIR = PROJECT_ROOT / "logs" / LOG_PROJECT / LOG_MODULE
SQL_LOG_PATH = LOG_DIR / "sql.log"
CYPHER_LOG_PATH = LOG_DIR / "cypher.log"
VECTOR_INDEX_PATH = PROJECT_ROOT / "data" / LOG_PROJECT / "vector_index.npz"  # data_pipeline 이 만드는 로컬 색인
