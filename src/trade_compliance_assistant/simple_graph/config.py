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
SHOWN_FTA_PREFIXES = ("FUS",)                                # 보여 주는 FTA 협정세율 부호: 한미 FTA 만 (2026-12-23 사용자 결정)
MAX_RATE_ROWS = 14                                                   # 세번 하나에 담는 세율 행 수
CASE_TEXT_LIMIT = 3000                                               # 근거에 담는 결정 원문 글자 수
RULE_TEXT_LIMIT = 3000                                               # 답변 근거에 포함할 해석 규정 본문 길이 제한

# 규정 단계 (류 → 부·류의 주 → 호, 갈림 질문). 켜고 끄기는 환경변수 TRADE_RULE_NAVIGATION (0 이면 끔, 기본 켬)
RULE_MAX_CHAPTERS = 4                                                # 류 고르기에서 남기는 류 수 (구성품이 여럿이면 합쳐서)
RULE_HEADING_LIMIT = 4                                               # 호 고르기에서 남기는 호 수 (구성품이 여럿이면 합쳐서)
RULE_MAX_QUESTIONS = 3                                               # 갈림 질문 수
RULE_MAX_FACTS = 10                                                  # 다시 질문할 때 질문 뒤에 붙이는 사용자 답 사실 문장 수 (최근 답부터)
RULE_MAX_FOLLOWUPS = 5                                               # 한 상담에서 이어서 답하기(고른 답·직접 쓴 사실·답 빼기) 횟수. 넘으면 사전심사 안내와 새 상담만 보임
RULE_NOTE_LIMIT = 12000                                               # 주 단위 하나의 원문을 모델에 넣는 글자 수 (DB 최장 제11부 주 7,469자보다 넉넉히)
RULE_NOTE_UNITS = 4                                                  # 답변 근거에 덧붙이는 부·류의 주 단위 수 (단위마다 모든 청크를 넣는다)
RULE_NOTE_BUDGET = 9000                                              # 답변 근거에 덧붙이는 주 원문 글자 수 합계 (류의 주 먼저, 부의 주는 남는 만큼)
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


# ==============================================================
# 화면과 명령행이 함께 보여 주는 데이터 출처·이용 조건·지원 범위
# 서비스가 실제로 사용하는 자료만 적는다. 건수는 2026-12-18 데이터 정비 기록 기준이므로
# 데이터를 다시 적재하면 docs/01_프로젝트/데이터_출처_수집방법.md 와 함께 고친다.
# ==============================================================
DATA_SOURCE_NOTICE = """
**서비스가 실제로 사용하는 자료 (7종)**

- HS부호 (관세청, 2026-01-01 기준) · 공공누리 제1유형(출처표시) · https://www.data.go.kr/data/15049722/fileData.do
- HS부호 단위별 품목명 (관세청, 2026-01-01 기준) · 공공누리 제1유형(출처표시) · https://www.data.go.kr/data/15130660/fileData.do
- 품목번호별 관세율표 (관세청, 2026년 적용분) · 공공누리 제1유형(출처표시) · https://www.data.go.kr/data/15051179/fileData.do
- 국가·지역별 표준코드 (외교부, 2026-07-28 수정본) · 이용허락범위 제한 없음 · https://www.data.go.kr/data/15076566/fileData.do
- 품목분류 변경고시 제2026-55호 별표 (관세청, 2026-09-14) · 저작권법 제7조(국가의 고시) · https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593
- 관세법 별표 관세율표 (대한민국, 2022-12-31 개정) · 저작권법 제7조(법령) · http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp
- 세관장확인대상물품 (관세청 · 공공데이터포털 Open API, 수집일 기준) · 이용허락범위 제한 없음 · https://www.data.go.kr/data/15101589/openapi.do

**이용 조건**

- 공공누리 제1유형 자료는 위 제공 기관이 개방한 저작물을 가공해 이용했습니다. 유형 안내: https://www.kogl.or.kr/info/licenseType1.do
- 이 서비스는 관세청·외교부 등 제공 기관의 공식 서비스가 아니며 후원·보증을 받지 않았습니다.
- 국가법령정보센터 사이트의 별도 이용약관은 확인하지 못했습니다(미확인).

**지원 범위**

- 한국으로 수입하는 물품만 다룹니다. 원산지는 따지지 않으며, FTA 협정세율은 한미 FTA만 참고로 보여 줍니다(원산지 증명 필요). 수출 물품은 HS 6자리까지만 참고할 수 있습니다.
- 관세율은 **한국 수입 관세율만** 지원합니다. 2026년 적용분 380,216건(2026-12-18 정비 기록 기준)이며 용도·원산지 등 거래별 적용 조건은 판정하지 않습니다.
- 관세청 품목분류 고시는 685건입니다.
- DB 에 보관만 하고 답변에 쓰지 않는 자료: 미국 관세율 32,251건, 대만 관세율 12,582건, 표준품명·규격, 전략물자 연계표, 무역규제 자료. 영국 관세율은 없습니다.
- 위 건수는 실시간 조회 값이 아닙니다. 관세율 자료와 AI 답변은 법적 효력이 있는 판단이 아닙니다.
"""
DATA_SOURCE_TITLE = "데이터 출처 및 이용 조건"
DATA_SOURCE_FOOTER = ("데이터 출처: 관세청(공공누리 제1유형)·외교부·국가법령정보센터 · 관세율은 한국 수입만 지원 · "
                      "상세: --sources")


# 분류 트리 상담 (기본 켬, 환경변수 TRADE_CANDIDATE_TREE=0 이면 기존 질문 칸 흐름)
def candidate_tree_enabled() -> bool:
    return os.environ.get("TRADE_CANDIDATE_TREE", "1").strip() != "0"
