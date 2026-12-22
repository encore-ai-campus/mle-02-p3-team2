"""골든셋 v2 문항(golden_rows 가 읽는 CSV)을 simple_project 의 서비스 함수로 한 차례씩 돌려 화면에 보일 내용을 요약합니다.

실행 위치: 프로젝트 루트. 실제 Oracle(읽기)과 OpenAI API 를 부릅니다.
  첫 질문      uv run python -m trade_compliance_assistant.tools.golden_e2e_check --state <폴더> --start G01,G02
  이어서 답하기 uv run python -m trade_compliance_assistant.tools.golden_e2e_check --state <폴더> --id G01 --answer <답 JSON 파일>
답 JSON 키: chapters {류: 예/아니요}, both true, q {질문 ID: 예/아니요}, other {질문 ID: 글}, unknown [질문 ID],
  split "호 4자리 또는 잘 모르겠음", six "6자리 또는 잘 모르겠음", free "덧붙인 말", national "10자리"(모델을 다시 부르지 않는 화면 선택)
"""

import argparse                                                                                                  # 실행 인자 읽기
import json                                                                                                      # 답 파일과 요약 출력
import pickle                                                                                                    # 차례 사이 상태 저장
import sys                                                                                                       # 출력 인코딩 설정
import time                                                                                                      # 한 차례 걸린 시간
from pathlib import Path                                                                                         # 상태·답 파일 경로

from ..simple_project.controller.trade_controller import answer_trade_question                                   # 질문 한 차례 실행
from ..simple_project.service.trade_rule_navigation_service import chapter_checks, merged_choices, remember_unknowns, tidy_choices  # 화면과 같은 답 합치기
from ..simple_project.view import result_view as view                                                            # 화면에 보일 내용 계산
from ..simple_project.view.golden_example_view import golden_rows                                                # 골든셋 CSV 읽기


# ==============================================================
# 결과 한 건에서 화면이 보여 줄 내용(후보·등급·질문·10자리·요건)을 사전으로 요약
# ==============================================================
def summarize(result: dict) -> dict:
    path: dict | None = result.get("rule_path")
    chapters: list = chapter_checks(path) if path else []
    questions: list = path["questions"] if path else []
    six: str = view.six_heading(result) if path and not (chapters or questions) else ""
    ten: str = view.single_six(result)
    open_form: bool = bool(ten) and view.choice_form_open(result)
    return {
        "status": result.get("status"),
        "reason": result.get("withheld_reason") or result.get("blocked_reason"),
        "seconds": round(result.get("seconds", 0), 1),
        "badge": result.get("badge"),
        "candidates": [[item["hs6"], item.get("name", "")[:40], item.get("grade")] for item in result.get("hs_candidates") or []],
        "headings": [[row["heading"], row["name"][:40]] for row in (path or {}).get("headings") or []],
        "chapter_q": [[row["chapter"], row["name"][:30]] for row in chapters],
        "fact_q": [[row["id"], row["question"], f"예={row['yes_heading']}", f"아니요={row['no_heading']}"] for row in questions],
        "split_q": view.split_headings(result) if path else {},
        "six_q": view.six_options(result, six) if six else {},
        "ten_q": view.national_options(result, ten) if ten and not open_form else {},
        "ten_blocked_by_open_question": open_form,
        "final_card": view.final_lines(result),
        "unknown_card": view.unknown_closing_lines(result),
        "rate": view.conclusion_rate_line(result),
        "requirements": view.requirement_lines(result),
        "conclusion": (result.get("answer") or "").split("\n\n")[0][:600],
        "turn_changes": (result.get("choices") or {}).get("turn_changes") or [],
        "gaps": (result.get("gaps") or [])[:4],
    }


# ==============================================================
# 질문 한 차례를 실제로 실행해 상태 파일에 결과를 쌓고 요약을 출력. 실패하면 예외 종류와 문구를 기록
#   입력: 문항 ID, 상태 파일, 질문, 이번에 넘길 답(첫 질문은 None), 앞 차례 검색 결과
# ==============================================================
def run_turn(item_id: str, state_file: Path, question: str, choices: dict | None, reuse, history: list) -> None:
    try:
        started: float = time.perf_counter()
        result: dict = dict(answer_trade_question(question, choices=choices, reuse=reuse))
        result["seconds"] = time.perf_counter() - started
        result["question"] = question
        summary: dict = summarize(result)
    except Exception as error:
        result = {}
        summary = {"error": f"{type(error).__name__}: {str(error)[:200]}"}
    history.append({"choices": choices, "summary": summary})
    state_file.write_bytes(pickle.dumps({"question": question, "result": result, "history": history}))
    print(json.dumps({"id": item_id, "turn": len(history), **summary}, ensure_ascii=False, default=str), flush=True)


# ==============================================================
# 화면의 갈림 질문 칸(choice_box)·6자리 칸(six_box)과 같은 순서로 고른 답을 앞의 답에 이어 붙임
#   입력: 앞 결과, 답 JSON. 반환: 다음 차례에 넘길 답
# ==============================================================
def next_choices(result: dict, answer: dict) -> dict:
    previous: dict = result.get("choices") or {}

    if "split" in answer:
        return view.split_choices(previous, view.split_headings(result), answer["split"])

    if "six" in answer:
        heading: str = view.six_heading(result)
        return view.six_choices(previous, heading, answer["six"], view.six_options(result, heading)[answer["six"]])
    path: dict = result["rule_path"]
    chapters: list = chapter_checks(path)
    others: dict = answer.get("other") or {}
    answers: dict = dict(answer.get("q") or {}) | {key: "기타" for key in others}
    choices: dict = merged_choices(previous, answer.get("chapters") or {}, path["questions"], answers, others)
    both: str = ""

    if answer.get("both"):
        listed: str = "·".join(f"제{int(row['chapter'])}류" for row in chapters)
        both = f"이 물품은 {listed} {view.BOTH_FACT_TAIL}"
    choices = view.with_chapter_fact(choices, both, chapters)
    skipped: list = [row for row in path["questions"] if row["id"] in (answer.get("unknown") or [])]
    unknowns: list = [row["question"] for row in skipped]

    if answer.get("free"):
        choices = choices | {"said": "\n".join(filter(None, [choices.get("said"), answer["free"]]))}

    if unknowns:
        choices = tidy_choices(choices | {"turn_unknowns": unknowns}) | ({"said": choices["said"]} if choices.get("said") else {})
    return remember_unknowns(choices, skipped)


# ==============================================================
# 인자를 읽어 첫 질문 묶음을 돌리거나, 저장해 둔 문항에 답해 한 차례를 이어 감
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="골든셋 문항을 simple_project 로 한 차례씩 점검")
    parser.add_argument("--state", required=True, help="문항별 상태 파일을 둘 폴더")
    parser.add_argument("--start", help="첫 질문을 돌릴 문항 ID (쉼표로 여러 개)")
    parser.add_argument("--id", help="이어서 답할 문항 ID")
    parser.add_argument("--answer", help="답 JSON 파일")
    parser.add_argument("--batch", help="문항 ID 를 파일 이름으로 둔 답 JSON 폴더 (여러 문항을 한 번에 이어 감)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    folder = Path(args.state)
    folder.mkdir(parents=True, exist_ok=True)

    if args.start:
        rows: dict = {row["ID"]: row for row in golden_rows()}

        for item_id in args.start.split(","):
            run_turn(item_id, folder / f"{item_id}.pkl", rows[item_id]["첫질문"], None, None, [])
        return
    pairs: list = ([(path.stem, path) for path in sorted(Path(args.batch).glob("*.json"))] if args.batch
                   else [(args.id, Path(args.answer))])                                                          # (문항 ID, 답 파일)

    for item_id, answer_file in pairs:
        continue_item(item_id, folder / f"{item_id}.pkl", json.loads(answer_file.read_text(encoding="utf-8")))


# ==============================================================
# 저장해 둔 문항 하나에 답 하나를 적용 (10자리 선택은 모델 없이, 나머지는 한 차례 실행)
# ==============================================================
def continue_item(item_id: str, state_file: Path, answer: dict) -> None:
    state: dict = pickle.loads(state_file.read_bytes())                                                          # 이 도구가 앞 차례에 직접 쓴 파일만 읽음

    if "national" in answer:
        state["result"]["national_picks"] = {answer["national"][:6]: answer["national"]}
        state_file.write_bytes(pickle.dumps(state))
        print(json.dumps({"id": item_id, "final_card": view.final_lines(state["result"])}, ensure_ascii=False), flush=True)
        return
    result: dict = state["result"]

    try:
        choices: dict = next_choices(result, answer)
    except Exception as error:                                                                                   # 답 파일이 지금 화면의 질문과 맞지 않음
        print(json.dumps({"id": item_id, "error": f"답 적용 실패 {type(error).__name__}: {error}"}, ensure_ascii=False), flush=True)
        return
    run_turn(item_id, state_file, state["question"], choices, result.get("search_reuse"), state["history"])


if __name__ == "__main__":
    main()
