"""무역 업무 Multi-Agent GraphRAG(simple_project_graph)의 모델·검색 상수와 파일 경로입니다."""

from pathlib import Path                                     # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[3]           # pyproject.toml 이 있는 저장소 루트

# 모델 (청크를 임베딩한 모델·차원과 같아야 벡터 검색이 맞음)
EMBEDDING_MODEL = "text-embedding-3-small"                   # Oracle에 적재한 벡터와 동일한 입력 모델
EMBEDDING_DIMENSION = 1536                                   # Oracle에 저장된 벡터와 맞춰야 할 차원
ANSWER_MODEL = "gpt-6-luna"                                  # 질문 분석·HS 후보 선택·답변 모델

# Oracle: 접속 값은 저장소 공통 ORACLE_* 환경변수 (common/oracle_db_session.py)
DB_SCHEMA = "TRADE_COMPLIANCE_ASSISTANT"                     # 테이블 소유 스키마. SQL 에 명시한다
DENIED_DB_USERS = ("ADMIN",)                                 # 애플리케이션이 쓰면 안 되는 계정

# 검색
SEARCH_TOP_K = 20                                            # 벡터·BM25 가 각각 가져오는 청크 수
FUSED_TOP_K = 12                                             # RRF 로 합친 뒤 남기는 청크 수
MAX_CASES = 5                                                # 근거로 쓰는 결정 사례 수
MAX_RULES = 3                                                # 근거로 쓰는 해석 규정 청크 수
RRF_C = 60                                                   # RRF 점수 1 / (RRF_C + 순위)
HS_NAME_TOP_K = 8                                            # 구성요소 하나의 품명 검색 후보 수
MAX_HS_CODES = 4                                             # 질문 하나에서 관세율을 조회할 HS 6자리 수
MAX_COUNTRIES = 3                                            # 질문 하나에서 관세율을 조회할 관세 영역 수
MAX_TARIFF_LINES = 6                                         # 관세율 근거 하나에 담는 국가 세번 수
MAX_RATE_ROWS = 14                                           # 세번 하나에 담는 세율 행 수
CASE_TEXT_LIMIT = 3000                                       # 근거에 담는 결정 원문 글자 수
RULE_TEXT_LIMIT = 3000                                       # 답변·검증에 넘길 규정 발췌의 최대 글자 수

# 그래프 탐색
NEO4J_KEYS = ("URI", "USERNAME", "PASSWORD", "DATABASE")     # NEO4J_* 또는 TRADE_NEO4J_* 접속 값 이름
NEO4J_TIMEOUT = 10                                           # 접속·재시도 대기 상한(초)
MAX_GRAPH_START = 3                                          # 명시 연번이 없을 때 Oracle 사례에서 자동 선택할 시작점 상한
GRAPH_PATH_LIMIT = 10                                        # 탐색 하나가 가져오는 경로 수
MAX_GRAPH_CASES = 4                                          # 그래프로 새로 찾아 근거에 더하는 결정 수

# 요청 로그와 파일 경로
LOG_PROJECT = "trade_compliance_assistant"                   # 같은 업무의 실행 패키지 로그를 묶는 폴더
LOG_MODULE = __name__.split(".")[-2]                         # 패키지 이름이 곧 모듈 구분
LOG_DIR = PROJECT_ROOT / "logs" / LOG_PROJECT / LOG_MODULE   # Path의 /로 루트에 로그·업무·패키지 폴더를 순서대로 결합
SQL_LOG_PATH = LOG_DIR / "sql.log"                           # Oracle Mapper 실행 로그의 경로
CYPHER_LOG_PATH = LOG_DIR / "cypher.log"                     # 그래프 탐색의 Mapper 문장·바인드 로그 경로
