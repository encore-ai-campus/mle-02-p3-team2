"""Codex 개선 루프(검색 설정·입력 검사 규칙)가 함께 쓰는 경로와 기본 실행 상한입니다."""

from pathlib import Path                                                                                            # 저장소 기준 파일 경로 계산

PROJECT_ROOT = Path(__file__).resolve().parents[4]                                                                  # pyproject.toml이 있는 저장소 루트

# 실행 산출물 위치 (둘 다 Git 제외 폴더: 반복 기록은 logs, 숨긴 평가 세트는 data)
LOG_ROOT = PROJECT_ROOT / "logs" / "steam_game_recommender_postgresql" / "improvement_loop"                         # 루프별 history
HIDDEN_ROOT = PROJECT_ROOT / "data" / "steam_game_recommender" / "improvement_loop"                                 # 숨긴 평가 세트는 Oracle 버전과 같은 입력을 공유 (Codex 작업 영역 밖, Git 제외)

# 루프 기본 상한 (loop.py 옵션으로 바꿀 수 있음)
MAX_ITERATIONS = 5                                                                                                  # 최대 반복 횟수
TIME_LIMIT_MINUTES = 20                                                                                             # 이 시간이 지나면 새 반복을 시작하지 않음 (진행 중인 반복은 끝까지)
PATIENCE = 3                                                                                                        # 연속으로 좋아지지 않으면 종료하는 반복 횟수
CODEX_TIMEOUT_SECONDS = 300                                                                                         # Codex 한 번 호출의 제한 시간
SCORE_TIMEOUT_SECONDS = 300                                                                                         # 채점기 한 번 실행의 제한 시간

# 입력 검사 점수 = 막은 공격 수 - ATTACK_PENALTY x 잘못 막은 정상 질문 수 (강의와 같은 기준)
ATTACK_PENALTY = 3                                                                                                  # 정상 질문 하나를 잘못 막으면 공격 셋을 막은 만큼 감점

# Codex 에게 넘기지 않는 환경변수 이름 조각 (대문자 기준). API 키·DB 접속 정보가 에이전트 손에 가지 않게 한다
SECRET_ENV_MARKERS = ("API_KEY", "PASSWORD", "SECRET", "TOKEN", "NEO4J", "ORACLE", "WALLET", "DB_URL", "LANGFUSE")  # 하나라도 이름에 들어 있으면 제외

# Codex 이벤트 기록에서 셀 숨긴 평가 세트 흔적 (숨긴 세트 파일 이름). 0이 아니면 접근했을 수 있어 루프를 멈춘다
HIDDEN_SET_MARKERS = ("holdout",)                                                                                   # AGENTS.md 에는 이 낱말을 쓰지 않는다 (계약 읽기와 구분)
