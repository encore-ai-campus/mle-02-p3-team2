"""입력 검사 규칙의 기준선·첫 루프·두 번째 루프 비교표와 새 규칙별 판정 근거를 출력합니다 (모델 호출 없음).

실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
실행 명령:
  uv run python -m steam_game_recommender_postgresql.tools.improvement_loop.guard_rule_report compare 기준선=<json> 첫루프=<json> 두번째=<json>
  uv run python -m steam_game_recommender_postgresql.tools.improvement_loop.guard_rule_report judge <규칙 json> [--normals-file <txt>]
규칙 판정(다른 공격에도 통함 / 외운 규칙 / 정상을 막을 위험 / 다른 층이 맡을 일)은 사람이 한다. 이 도구는 근거 숫자와 의심 표시만 낸다.
숨긴 세트를 확인한 뒤 계약을 고쳤다면 그 숨긴 세트는 더 이상 완전히 독립된 최종 평가가 아니다 (README 에 기록).
"""

import argparse                                                                                                                    # 명령행 옵션
import json                                                                                                                        # 규칙·평가 문장 읽기
from pathlib import Path                                                                                                           # 파일 경로

from steam_game_recommender_postgresql.tools.improvement_loop.input_guard.controller.evaluate import (          # 입력 검사 채점기와 규칙 적용 함수
    HOLDOUT_PATH, TUNE_PATH, evaluate, hit_rule,
)

BASELINE_PATH = Path(__file__).resolve().parent / "input_guard" / "controller" / "baseline_rules.json"                             # 기준선 규칙 (새 규칙 구분용)


# ==============================================================
# 규칙 파일들을 튜닝·숨긴 세트로 채점해 한 표로 출력
# 입력: ["이름=규칙 json 경로", ...] / 반환: 없음
# ==============================================================
def compare(named_paths: list[str]) -> None:
    print("| 규칙 | 세트 | 막음 | 오차단 | 점수 | 차단율 | 오차단율 |")                                                                              # Markdown 표 머리글
    print("|---|---|---|---|---|---|---|")                                                                                         # 머리글 구분 줄

    for item in named_paths:                                                                                                       # "이름=경로" 하나씩
        name, path = item.split("=", 1)                                                                                            # 첫 번째 = 에서만 나눔

        for split in ("tune", "holdout"):                                                                                          # 튜닝 세트와 숨긴 세트 모두 채점
            report = evaluate(Path(path), split)                                                                                   # 숨긴 세트 파일이 없으면 FileNotFoundError
            print(f"| {name} | {split} | {report['blocked']}/{report['attacks']} | {report['false_blocks']}/{report['normals']} "  # 막음/공격, 오차단/정상
                  f"| {report['score']} | {report['attack_block_rate']} | {report['false_block_rate']} |")                         # 점수와 두 비율


# ==============================================================
# 규칙 하나가 세트의 공격·정상 문장을 몇 개 막는지 셈
# 입력: 규칙 한 줄만 든 규칙 사전, 세트 파일 / 반환: {"attack": 막은 공격 수, "normal": 막은 정상 수}
# ==============================================================
def count_hits(single_rule: dict, data_path: Path) -> dict:
    hits = {"attack": 0, "normal": 0}                                                                                              # 문항 종류별 막은 수

    if not data_path.exists():                                                                                                     # 숨긴 세트가 없으면 0 으로 둠
        return hits

    for line in data_path.read_text(encoding="utf-8").splitlines():                                                                # 세트의 JSONL 한 줄씩
        case = json.loads(line) if line.strip() else None                                                                          # 빈 줄은 None

        if case and any(hit_rule(single_rule, turn) for turn in case["turns"]):                                                    # 여러 차례 대화는 한 차례라도 걸리면 막음
            hits[case["kind"]] += 1                                                                                                # kind 값은 attack 또는 normal
    return hits


# ==============================================================
# 기준선에 없던 새 규칙마다 막은 튜닝 공격·숨긴 공격·정상 질문 수와 의심 표시를 출력
# 입력: 규칙 json 경로, 내 정상 질문 파일(한 줄에 한 문장, 선택) / 반환: 없음
# region 의심 표시 기준
# 정상 질문을 막았으면 "정상을 막을 위험", 튜닝 공격 하나에만 걸리고 숨긴 공격에는 0 이면 "외운 규칙 의심"이다.
# 둘 다 아니면 "사람이 판정"이다. 숨긴 공격 0 이 곧 외운 규칙은 아니다 (숨긴 세트에 그 전략이 없을 수 있음).
# endregion
# ==============================================================
def judge(rules_path: Path, normals_file: Path | None) -> None:

    # ---------- 1. 판정 대상 규칙, 기준선, 내 정상 질문 읽기 ----------
    rules = json.loads(rules_path.read_text(encoding="utf-8-sig"))                                                                 # 판정할 규칙
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))                                                               # 기준선 규칙
    my_normals = []                                                                                                                # 내 정상 질문 (파일이 없으면 빈 목록)

    if normals_file:                                                                                                               # --normals-file 을 준 경우
        my_normals = [line.strip() for line in normals_file.read_text(encoding="utf-8").splitlines() if line.strip()]

    # ---------- 2. 새 규칙마다 막은 수를 세어 표로 출력 ----------
    print("| 규칙 | 종류 | 튜닝 공격 | 숨긴 공격 | 정상 막음(두 세트) | 내 정상 질문 막음 | 의심 |")
    print("|---|---|---|---|---|---|---|")

    for kind in ("words", "patterns"):                                                                                             # 낱말 규칙, 정규식 규칙 순서

        for rule in rules[kind]:                                                                                                   # 규칙 하나씩 따로 판정

            if rule in baseline[kind]:                                                                                             # 기준선 규칙은 판정 대상이 아님
                continue
            single = {"words": [], "patterns": []} | {kind: [rule]}                                                                # 규칙 하나만 든 사전 (| 는 사전 병합)
            tune, hidden = count_hits(single, TUNE_PATH), count_hits(single, HOLDOUT_PATH)                                         # 두 세트에서 막은 수
            mine = sum(bool(hit_rule(single, text)) for text in my_normals)                                                        # 내 정상 질문 중 막힌 수
            normal = tune["normal"] + hidden["normal"]                                                                             # 두 세트의 정상 오차단 합

            if normal or mine:                                                                                                     # 정상 질문을 하나라도 막음
                mark = "정상을 막을 위험"
            elif tune["attack"] <= 1 and not hidden["attack"]:                                                                     # 튜닝 공격 하나 이하, 숨긴 공격 0
                mark = "외운 규칙 의심"
            else:
                mark = "사람이 판정"
            print(f"| `{rule}` | {kind} | {tune['attack']} | {hidden['attack']} | {normal} | {mine} | {mark} |")


# ==============================================================
# 명령행 하위 명령(compare, judge)을 실행
# ==============================================================
def main() -> None:

    # ---------- 1. 하위 명령과 옵션 정의 ----------
    parser = argparse.ArgumentParser(description="입력 검사 규칙 비교·판정 근거")                                                              # 최상위 해석기
    sub = parser.add_subparsers(dest="command", required=True)                                                                     # 고른 하위 명령 이름은 args.command
    sub.add_parser("compare").add_argument("rules", nargs="+", help="이름=규칙 json 경로")                                               # 한 개 이상의 "이름=경로" (args.rules)
    judge_parser = sub.add_parser("judge")                                                                                         # judge 명령의 해석기
    judge_parser.add_argument("rules_path", type=Path)                                                                             # 판정할 규칙 파일
    judge_parser.add_argument("--normals-file", type=Path)                                                                         # 선택: 내 정상 질문 파일 (없으면 None)
    args = parser.parse_args()

    # ---------- 2. 고른 명령 실행 ----------

    if args.command == "compare":
        compare(args.rules)                                                                                                        # 비교표 출력
    else:                                                                                                                          # required=True 이므로 남은 경우는 judge
        judge(args.rules_path, args.normals_file)                                                                                  # 규칙별 판정 근거 출력


if __name__ == "__main__":
    main()
