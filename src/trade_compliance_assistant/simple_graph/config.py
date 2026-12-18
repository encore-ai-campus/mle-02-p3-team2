"""품목분류·관세 GraphRAG(simple_graph)의 모델·검색 상수, 접속 설정 이름, 파일 경로입니다."""

import os                                                            # 로그 폴더 분리 설정 환경변수 읽기
from datetime import date                                            # 날짜별 로그 폴더 이름 계산
from pathlib import Path                                             # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[3]                   # pyproject.toml 이 있는 저장소 루트

# 모델 (청크를 임베딩한 모델·차원과 같아야 벡터 검색이 맞음)
EMBEDDING_MODEL = "text-embedding-3-small"                           # 저장된 청크 벡터와 질문을 같은 모델 공간에서 비교
EMBEDDING_DIMENSION = 1536                                           # Neo4j 벡터 인덱스 및 요청·응답 차원이 맞아야 비교 가능
ANSWER_MODEL = "gpt-6-luna"                                          # 질문 분석·HS 후보 선택·답변 모델

# 검색
SEARCH_TOP_K = 20                                                    # 벡터·BM25 가 각각 가져오는 청크 수
FUSED_TOP_K = 12                                                     # RRF 로 합친 뒤 남기는 청크 수
MAX_CASES = 5                                                        # 근거로 쓰는 결정 사례 수
MAX_RULES = 3                                                        # 근거로 쓰는 해석 규정 청크 수
RRF_C = 60                                                           # RRF 점수 1 / (RRF_C + 순위)
HS_NAME_TOP_K = 8                                                    # 구성요소 하나의 품명 검색 후보 수
MAX_HS_CODES = 4                                                     # 질문 하나에서 관세율을 조회할 HS 6자리 수
MAX_COUNTRIES = 3                                                    # 질문 하나에서 관세율을 조회할 관세 영역 수
MAX_TARIFF_LINES = 6                                                 # 관세율 근거 하나에 담는 국가 세번 수
MAX_RATE_ROWS = 14                                                   # 세번 하나에 담는 세율 행 수
CASE_TEXT_LIMIT = 3000                                               # 근거에 담는 결정 원문 글자 수
RULE_TEXT_LIMIT = 3000                                               # 답변 근거에 포함할 해석 규정 본문 길이 제한

# 그래프 탐색
NEO4J_KEYS = ("URI", "USERNAME", "PASSWORD", "DATABASE")             # NEO4J_* 또는 TRADE_NEO4J_* 접속 값 이름
NEO4J_TIMEOUT = 10                                                   # 접속·재시도 대기 상한(초)
MAX_GRAPH_START = 3                                                  # 질문에 연번이 없을 때 시작점으로 사용할 검색 결정 수
GRAPH_PATH_LIMIT = 10                                                # 탐색 하나가 가져오는 경로 수
MAX_GRAPH_CASES = 4                                                  # 그래프로 새로 찾아 근거에 더하는 결정 수

# 요청 로그와 파일 경로
LOG_PROJECT = "trade_compliance_assistant"                           # 공용 로그에서 저장소의 다른 업무 모듈과 구분할 프로젝트 이름
LOG_MODULE = __name__.split(".")[-2]                                 # 패키지 이름이 곧 모듈 구분
LOG_DIR = PROJECT_ROOT / "logs" / LOG_PROJECT / LOG_MODULE           # 저장소 루트 기준 프로젝트·모듈별 로그 디렉터리


# ==============================================================
# 날짜별 로그 폴더: logs/trade_compliance_assistant/<패키지>/<YYYY-MM-DD>/
#   day 를 생략하면 오늘. 쓰는 파일만 만들며 폴더는 처음 쓸 때 생성한다. 기존 폴더 바로 아래의 이전 로그는 그대로 둔다.
# ==============================================================
def log_base_dir() -> Path:
    scope = os.getenv("TRADE_LOG_SUBDIR", "").strip()                # 임시 검증 실행이 운영 로그와 섞이지 않게 하위 폴더를 지정
    scope = scope or ("pytest" if "PYTEST_CURRENT_TEST" in os.environ else "")  # pytest 실행은 기본으로 pytest 하위 폴더에 쓴다
    return LOG_DIR / scope if scope else LOG_DIR


def log_day_dir(day: date | None = None) -> Path:
    return log_base_dir() / f"{day or date.today():%Y-%m-%d}"


def trace_log_path() -> Path:
    return log_base_dir() / "trace.jsonl"                            # 요청 추적 기록(JSON 한 줄, 날짜 폴더 밖)


def cypher_log_path(day: date | None = None) -> Path:
    return log_day_dir(day) / "replay.cypher"                        # Neo4j Cypher 실행 기록(쿼리·바인드·결과가 한 블록, Neo4j Browser 에서 복사 실행)


def performance_log_path(day: date | None = None) -> Path:
    return log_day_dir(day) / "performance.log"                      # 요청 단위 성능 기록(JSON 한 줄)


def error_log_path(day: date | None = None) -> Path:
    return log_day_dir(day) / "error.log"                            # 실패한 요청의 오류 종류 기록
