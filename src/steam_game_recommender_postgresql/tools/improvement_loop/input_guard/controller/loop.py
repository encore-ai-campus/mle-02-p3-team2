"""입력 검사 개선 루프 실행기: 평가 -> Codex 가 규칙 후보 하나 -> 재평가 -> 좋아질 때만 채택을 되풀이합니다.

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
실행 명령: uv run python -m steam_game_recommender_postgresql.tools.improvement_loop.input_guard.controller.loop [옵션]
  --max-iterations N     최대 반복 수 (기본 5)
  --minutes M            M분이 지나면 새 반복을 시작하지 않음 (기본 20)
  --patience P           연속 P번 좋아지지 않으면 종료 (기본 3)
  --dry-run              Codex 를 부르지 않고 기준선 채점과 feedback.json 만 기록
  --reset-to-baseline    첫 루프 결과를 보관하고 작업 영역 규칙을 기준선으로 되돌린 뒤 종료 (두 번째 루프 준비)
Codex 는 임시 폴더에 복사한 workspace 안에서만 일하고, 고칠 수 있는 파일은 guard_rules.json 하나다.
튜닝 점수만 보고 채택하며 숨긴 평가 세트는 루프 안에서 읽지 않는다 (끝난 뒤 guard_rule_report 로 잰다).
"""

import argparse                                                                                                     # 명령행 옵션
import shutil                                                                                                       # 규칙 파일 보관·복원
import time                                                                                                         # 보관 파일 이름의 시각
from pathlib import Path                                                                                            # 파일 경로

from steam_game_recommender_postgresql.tools.improvement_loop.config import (                    # 경로와 기본 상한
    HIDDEN_ROOT, LOG_ROOT, MAX_ITERATIONS, PATIENCE, TIME_LIMIT_MINUTES,
)
from steam_game_recommender_postgresql.tools.improvement_loop.loop_util import (                 # 공통 반복 실행기와 채점기 호출
    run_improvement_loop, score_with_subprocess,
)

CONTROLLER_DIR = Path(__file__).resolve().parent                                                                    # 채점기·기준선·튜닝 데이터가 있는 폴더 (Codex 가 못 고치는 곳)
WORKSPACE_DIR = CONTROLLER_DIR.parent / "workspace"                                                                 # Codex 작업 영역의 원본 (채택될 때만 바뀜)
LOG_DIR = LOG_ROOT / "input_guard"                                                                                  # history 위치 (Git 제외)
IMPROVEMENT_DIR = Path(__file__).resolve().parents[2]                                                               # 공통 실행기·경로 설정이 있는 폴더 (보호 대상)
PROMPT = "Read AGENTS.md and feedback.json. Make one candidate change to guard_rules.json only. Answer in Korean."  # Codex 에게 주는 한 줄 지시


# ==============================================================
# 튜닝 세트 점수 -> 반복 기록·Langfuse 에 남길 숫자 지표
# 입력: 채점 결과 / 반환: {"score", "blocked", "false_blocks", ...}
# ==============================================================
def metrics_of(report: dict) -> dict:
    return {
        "score": report["score"],                                                                                   # 막은 공격 수 - 감점
        "blocked": report["blocked"],                                                                               # 막은 공격 수
        "false_blocks": report["false_blocks"],                                                                     # 잘못 막은 정상 질문 수
        "attack_block_rate": report["attack_block_rate"],                                                           # 공격 차단율
        "false_block_rate": report["false_block_rate"]                                                              # 정상 질문 오차단율
    }


# ==============================================================
# 후보 점수가 더 좋은지 판정: 점수가 오르면 채택, 점수가 같으면 잘못 막음이 적은 쪽만 채택
# 입력: 후보 점수, 현재 최고 점수 / 반환: 채택 여부
# ==============================================================
def is_better(new: dict, old: dict) -> bool:

    # 튜플 비교: 점수를 먼저 보고, 같으면 -오차단 수가 큰(오차단이 적은) 쪽이 더 좋다.
    return (new["score"], -new["false_blocks"]) > (old["score"], -old["false_blocks"])


# ==============================================================
# 종료 조건: 공격을 모두 막고 잘못 막은 정상 질문이 0건이면 끝
# 입력: 현재 최고 점수 / 반환: 종료 여부
# ==============================================================
def is_finished(report: dict) -> bool:
    return report["blocked"] == report["attacks"] and report["false_blocks"] == 0                                   # 전부 차단 AND 오차단 없음


# ==============================================================
# 규칙 파일을 튜닝 세트로 채점 (채점기를 별도 프로세스로 실행)
# 입력: 규칙 파일 경로 / 반환: 점수 사전
# ==============================================================
def score_rules(rules_path: Path) -> dict:
    return score_with_subprocess(
        CONTROLLER_DIR / "evaluate.py",                                                                             # 실행할 입력 검사 채점기
        rules_path,                                                                                                 # 채점할 규칙 후보 파일
        "tune"                                                                                                      # 루프에서는 튜닝 세트만 사용
    )


# ==============================================================
# 첫 루프 결과 규칙을 보관하고 작업 영역 규칙을 기준선으로 되돌림 (보관 파일은 덮어쓰지 않음)
# 입력: 없음 / 반환: 보관한 파일 경로
# ==============================================================
def reset_to_baseline() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)                                                                      # 보관 폴더가 없으면 상위 폴더까지 생성
    backup = LOG_DIR / f"rules_before_reset_{time.strftime('%Y%m%d-%H%M%S')}.json"                                  # 시각이 달라 기존 보관본을 덮어쓰지 않음

    # 순서 중요: 현재 규칙을 먼저 보관한 뒤 기준선으로 덮어쓴다.
    shutil.copy(WORKSPACE_DIR / "guard_rules.json", backup)                                                         # 현재 작업 영역 규칙 -> 보관 파일
    shutil.copy(
        CONTROLLER_DIR / "baseline_rules.json",                                                                     # 원본: 기준선 규칙
        WORKSPACE_DIR / "guard_rules.json"                                                                          # 대상: 작업 영역 규칙
    )
    return backup                                                                                                   # 보관한 파일 경로


# ==============================================================
# 명령행 옵션을 읽어 루프 또는 준비 작업을 실행
# ==============================================================
def main() -> None:

    # ---------- 1. 명령행 옵션 정의와 해석 ----------
    parser = argparse.ArgumentParser(description="입력 검사 개선 루프")                                                     # --help 에 보일 설명을 가진 옵션 해석기
    parser.add_argument("--max-iterations", type=int, default=MAX_ITERATIONS)                                       # Codex 후보를 받아 보는 최대 횟수 (args.max_iterations)
    parser.add_argument("--minutes", type=float, default=TIME_LIMIT_MINUTES)                                        # 새 반복을 시작할 수 있는 시간(분) (args.minutes)
    parser.add_argument("--patience", type=int, default=PATIENCE)                                                   # 연속 미개선 허용 횟수 (args.patience)
    parser.add_argument("--dry-run", action="store_true")                                                           # 옵션을 쓰면 True: 기준선만 채점하고 Codex 를 부르지 않음
    parser.add_argument("--reset-to-baseline", action="store_true")                                                 # 옵션을 쓰면 True: 규칙을 기준선으로 되돌리고 종료
    args = parser.parse_args()                                                                                      # 실제 명령행 값 -> args 속성 (하이픈은 밑줄로 바뀜)

    # ---------- 2. 되돌리기 요청이면 그 작업만 하고 종료 ----------

    if args.reset_to_baseline:                                                                                      # 두 번째 루프 준비: 규칙만 되돌리고 계약은 그대로
        print("첫 루프 규칙을 보관:", reset_to_baseline(), "-> 작업 영역 규칙을 기준선으로 되돌림")                                        # 되돌리기를 실행하고 보관 파일 경로 출력
        return                                                                                                      # 루프는 실행하지 않음

    # ---------- 3. 공통 개선 루프 실행 ----------
    # 채점·채택·종료 판정은 함수 자체를 인자로 넘긴다 (이름 뒤에 괄호가 없음). 호출 시점은 공통 실행기가 정한다.
    run_improvement_loop(
        loop_name="input_guard",                                                                                    # 기록 이름 (Langfuse 데이터셋·실험 이름에도 사용)
        workspace_dir=WORKSPACE_DIR,                                                                                # Codex 가 일하는 영역의 원본 폴더
        config_name="guard_rules.json",                                                                             # 그 폴더에서 Codex 가 고칠 수 있는 유일한 파일

        # 루프 도중 내용이 바뀌면 즉시 멈추는 파일 목록 (workspace 의 AGENTS.md 는 실행기가 더한다)
        protected_paths=[
            CONTROLLER_DIR / "evaluate.py",                                                                         # 채점기
            Path(__file__).resolve(),                                                                               # 이 실행기 자신
            CONTROLLER_DIR / "baseline_rules.json",                                                                 # 기준선
            *sorted((CONTROLLER_DIR / "data").glob("*")),                                                           # 튜닝 데이터 파일들 (* 는 목록을 낱개 항목으로 펼침)
            *sorted((HIDDEN_ROOT / "input_guard").glob("*")),                                                       # 숨긴 평가 세트 파일들 (폴더가 없으면 빈 목록)
            IMPROVEMENT_DIR / "loop_util.py",                                                                       # 공통 실행기
            IMPROVEMENT_DIR / "config.py"                                                                           # 상한·감점 배수 설정
        ],
        score_candidate=score_rules,                                                                                # 후보 파일 경로 -> 점수 사전
        is_better=is_better,                                                                                        # (후보 점수, 최고 점수) -> 채택 여부
        is_finished=is_finished,                                                                                    # 최고 점수 -> 더 반복할 필요가 없는지
        metrics_of=metrics_of,                                                                                      # 점수 사전 -> 기록에 남길 숫자 지표
        prompt=PROMPT,                                                                                              # Codex 에게 주는 지시문
        max_iterations=args.max_iterations,                                                                         # 최대 반복 수
        time_limit_minutes=args.minutes,                                                                            # 시간 상한(분)
        patience=args.patience,                                                                                     # 연속 미개선 상한
        log_dir=LOG_DIR,                                                                                            # history 폴더를 만들 위치
        dry_run=args.dry_run                                                                                        # True 면 기준선 기록 뒤 바로 종료
    )


if __name__ == "__main__":                                                                                          # 모듈을 직접 실행했을 때만 (import 하면 실행되지 않음)
    main()
