"""골든셋 v2 문항을 네 패키지의 화면이 부르는 함수로 돌립니다. 화면 없이 대화를 끝까지 잇고 채점까지 합니다.

실행 위치: 프로젝트 루트. 자세한 사용법은 docs/05_평가/여러_단계_평가_실행.md
여러 단계 평가 (--state 없이)
  uv run python -m trade_compliance_assistant.evaluation.runners.golden_e2e_check
      -> 미리보기만: 문항·차례·호출 수와 토큰 추정을 출력 (모델·DB 를 부르지 않음)
  ... --package simple_project --ids G01,M01 --execute      고른 문항만 실제 실행 (유료)
  ... --execute                                             네 패키지 전 문항 (유료)
손으로 한 차례씩 점검 (--state, simple_project 만, 실행하면 실제 Oracle·OpenAI 를 부름)
  첫 질문      ... --state <폴더> --start G01,G02
  이어서 답하기 ... --state <폴더> --id G01 --answer <답 JSON 파일>
답 JSON 키: chapters {류: 예/아니요}, chapter_unknown "류 질문을 모를 때의 문장", both true, q {질문 ID: 예/아니요},
  other {질문 ID: 글}, unknown [질문 ID], split "호 4자리 또는 잘 모르겠음", six "6자리 또는 잘 모르겠음",
  free "덧붙인 말", national "10자리"(모델을 다시 부르지 않는 화면 선택)
"""

import argparse                                                                                                 # 실행 인자 읽기
import asyncio                                                                                                  # RAGAS 비동기 채점
import importlib                                                                                                # 고른 패키지의 모듈만 불러옴
import inspect                                                                                                  # 진입 함수가 reuse 를 받는지 확인
import json                                                                                                     # 답 파일과 요약 출력
import pickle                                                                                                   # 차례 사이 상태 저장
import re                                                                                                       # 마크다운 색 표시 지우기
import sys                                                                                                      # 출력 인코딩 설정
import time                                                                                                     # 한 차례 걸린 시간
from datetime import datetime                                                                                   # 결과 파일 이름의 실행 시각
from pathlib import Path                                                                                        # 상태·답·결과 파일 경로
from types import SimpleNamespace                                                                               # 패키지 하나의 화면 함수 묶음

from ...simple_project.view.golden_example_view import golden_rows                                               # 골든셋 CSV 읽기 (네 패키지가 같은 파일)
from .golden_dialogue_report import (RUN_LOG, append_run_log, code_scores, next_run_number, rate_ok,
                                     write_reports)                                                             # 채점·회차·결과 파일
from .. import judge_llm                                                                                        # 잘린 채점 응답 수
from ..judge_llm import judge_info                                                                              # 결과에 남길 채점 모델 이름
from ..scoring.golden_evidence import evidence_contexts                                                         # 화면에 보여 준 DB·원문 근거를 채점 문맥으로 모음

BASE = __package__.rsplit(".", 2)[0]                                                                            # 무역 업무 패키지
ROOT = Path(__file__).resolve().parents[4]                                                                      # 저장소 루트
RESULTS = Path(__file__).resolve().parents[1] / "results"                                                       # 날짜·회차·패키지·채점모델 폴더의 상위
RAW_RESULTS = ROOT / "logs" / BASE / "golden_dialogue"                                                          # 근거 본문이 든 원본 기록 (Git 제외)
EVIDENCE_KEYS = ("rule_path", "hs_candidates", "code_names", "national_codes", "heading_sixes",                 # 원본 기록에 남길 결과 키
                 "requirements", "documents", "reference")
ENTRY_POINTS = {                                                                                                # 패키지 → (Controller 모듈, 진입 함수)
    "simple": ("simple.controller.trade_controller", "answer_trade_question"),
    "simple_graph": ("simple_graph.controller.trade_graph_controller", "answer_trade_graph_question"),
    "simple_project": ("simple_project.controller.trade_controller", "answer_trade_question"),
    "simple_project_graph": ("simple_project_graph.controller.trade_graph_controller", "answer_trade_graph_question"),
}
# 미리보기 추정값: 2026-12-21~22 simple_project·simple_project_graph 성능 로그 평균(한 차례). simple·simple_graph 는 잰 값이 없어 같게 둠
LLM_PER_TURN = 7                                                                                                # 답변·분석 채팅 모델 호출
GUARD_LLM_PER_TURN = 4.5                                                                                        # Guardrails 호출 (*_project 만)
EMBEDDING_PER_TURN = 1                                                                                          # 임베딩 호출 (첫 검색)
INPUT_TOKENS_PER_TURN = 56_000                                                                                  # 채팅 입력 토큰
OUTPUT_TOKENS_PER_TURN = 1_350                                                                                  # 채팅 출력 토큰
EXPECTED_TURNS = 3                                                                                              # 문항당 차례 수 가정 (잰 값 없음)
RAGAS_LLM_PER_ITEM = 19                                                                                         # 관련성 3 + 충실성 2 + 정확성 3 + 재현율 1 + 정밀도 근거 10개 가정
RAGAS_EMBEDDING_PER_ITEM = 4                                                                                    # 관련성·정확성의 임베딩


# ==============================================================
# 패키지 하나의 화면 함수 묶음: 진입 함수, 규정 단계 서비스, 화면 계산, 설정
# 모듈을 여기서 처음 불러오므로 미리보기는 모델·DB 쪽 모듈을 만지지 않음
# ==============================================================
def load_screen(package: str) -> SimpleNamespace:
    module, function = ENTRY_POINTS[package]
    return SimpleNamespace(
        package=package,
        answer=getattr(importlib.import_module(f"{BASE}.{module}"), function),
        navigation=importlib.import_module(f"{BASE}.{package}.service.trade_rule_navigation_service"),
        view=importlib.import_module(f"{BASE}.{package}.view.result_view"),
        max_followups=importlib.import_module(f"{BASE}.{package}.config").RULE_MAX_FOLLOWUPS)


# ==============================================================
# 결과 한 건에서 화면이 보여 줄 내용(후보·등급·질문·10자리·요건)을 사전으로 요약
# ==============================================================
def summarize(result: dict, screen: SimpleNamespace | None = None) -> dict:
    screen = screen or load_screen("simple_project")
    view, chapter_checks = screen.view, screen.navigation.chapter_checks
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
        result: dict = dict(load_screen("simple_project").answer(question, choices=choices, reuse=reuse))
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
def next_choices(result: dict, answer: dict, screen: SimpleNamespace | None = None) -> dict:
    screen = screen or load_screen("simple_project")
    view = screen.view
    chapter_checks, merged_choices = screen.navigation.chapter_checks, screen.navigation.merged_choices
    remember_unknowns, tidy_choices = screen.navigation.remember_unknowns, screen.navigation.tidy_choices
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
    chapter_unknown: list = [answer["chapter_unknown"]] if answer.get("chapter_unknown") else []                # 류 질문의 모름은 문장만
    skipped: list = chapter_unknown + [row for row in path["questions"] if row["id"] in (answer.get("unknown") or [])]
    unknowns: list = [row if isinstance(row, str) else row["question"] for row in skipped]

    if answer.get("free"):
        choices = choices | {"said": "\n".join(filter(None, [choices.get("said"), answer["free"]]))}

    if unknowns:
        choices = tidy_choices(choices | {"turn_unknowns": unknowns}) | ({"said": choices["said"]} if choices.get("said") else {})
    return remember_unknowns(choices, skipped)


# ==============================================================
# 화면이 보는 "이번 상담의 답변 수"를 맞춤: 이어서 답하기 상한과 마무리 카드 표시가 여기에 달림
# ==============================================================
def set_screen_turns(count: int) -> None:
    import streamlit                                                                                            # 화면 함수가 읽는 session_state (화면 없이도 값은 남음)

    streamlit.session_state["turns"] = [{"role": "assistant"}] * count


# ==============================================================
# 사실 질문의 답: 예·아니요 가운데 한쪽만 정답 호(없으면 정답 류)로 이어지면 그쪽, 아니면 None(모름)
# ==============================================================
def fact_answer(question: dict, heading: str, chapter: str) -> str | None:
    for target in (heading, chapter):                                                                           # 호가 먼저, 그다음 류
        yes: bool = bool(target) and (question.get("yes_heading") or "").startswith(target)
        no: bool = bool(target) and (question.get("no_heading") or "").startswith(target)
        if yes != no:
            return "예" if yes else "아니요"
    return None


# ==============================================================
# 지금 화면에 뜬 질문을 읽고 골든셋 줄에서 답을 고름 (화면의 순서: 류·사실 → 호 → 6자리 → 10자리)
#   unknown_only: 모든 질문에 '잘 모르겠음'으로 답함 (근거부족 문항)
#   반환: (답 JSON 또는 None, [{kind, key, text, picked}]). 질문이 없으면 (None, [])
# ==============================================================
def pick_answer(screen: SimpleNamespace, result: dict, row: dict, unknown_only: bool) -> tuple[dict | None, list[dict]]:
    view, navigation = screen.view, screen.navigation
    heading: str = "" if unknown_only else re.sub(r"\D", "", row["기대_호"])[:4]                                   # 모름만 답하면 정답을 쓰지 않음
    chapter: str = "" if unknown_only else row["기대_류"].strip().zfill(2)
    six: str = "" if unknown_only else re.sub(r"\D", "", row["기대_6자리"])[:6]
    tens: list[str] = [] if unknown_only else [re.sub(r"\D", "", part) for part in row["기대_10자리"].split("또는")]

    if not view.choice_form_open(result):
        hs6: str = view.single_six(result)
        if not hs6 or view.final_lines(result) or (result.get("national_picks") or {}).get(hs6):
            return None, []
        options: dict = view.national_options(result, hs6)
        code: str | None = next((ten for ten in tens if ten in options), None)
        asked: list[dict] = [{"kind": "10자리", "key": f"10:{hs6}", "text": f"{hs6} 아래 10자리",
                              "picked": options[code] if code else view.NATIONAL_UNKNOWN}]
        return {"national": code, "hs6": hs6}, asked

    path: dict = result["rule_path"]
    chapters: list = navigation.chapter_checks(path)

    if not (chapters or path["questions"]):
        if names := view.split_headings(result):
            code = heading if heading in names else view.SIX_UNKNOWN
            listed: str = "·".join(sorted(names))
            return {"split": code}, [{"kind": "호", "key": f"호:{listed}", "text": f"{listed} 가운데 어느 호", "picked": code}]
        six_of: str = view.six_heading(result)
        options = view.six_options(result, six_of)
        code = six if six in options else view.SIX_UNKNOWN
        return {"six": code}, [{"kind": "6자리", "key": f"6:{six_of}", "text": f"제{six_of}호 안의 6자리", "picked": code}]

    answer: dict = {"chapters": {}, "q": {}, "unknown": []}
    asked = []
    if chapters:
        codes: list[str] = [item["chapter"] for item in chapters]
        names = [f"제{int(item['chapter'])}류 「{item['name']}」" for item in chapters]
        picked: str = view.UNKNOWN
        if len(codes) == 1:
            text: str = f"이 물품이 {names[0]}에 해당하는지"
            if chapter:
                picked = "예" if codes[0] == chapter else "아니요"
                answer["chapters"] = {codes[0]: picked}
        else:
            text = f"이 물품이 {'·'.join(names)} 중 어느 류에 더 가까운지"
            if chapter in codes:
                picked = f"제{int(chapter)}류"
                answer["chapters"] = {chapter: "예"}
        if picked == view.UNKNOWN:
            answer["chapter_unknown"] = text
        asked.append({"kind": "류", "key": f"류:{'·'.join(codes)}", "text": text, "picked": picked})

    for question in path["questions"]:
        picked = fact_answer(question, heading, chapter)
        if picked:
            answer["q"][question["id"]] = picked
        else:
            answer["unknown"].append(question["id"])
        asked.append({"kind": "사실", "key": f"사실:{' '.join(question['question'].split())}", "text": question["question"],
                      "picked": picked or view.UNKNOWN})
    return answer, asked


# ==============================================================
# 마지막 화면에서 채점에 쓸 값: 번호(10 → 6 → 4자리), 확인 필요 여부, 근거 등급·출처, 세율 칸
# ==============================================================
def final_state(screen: SimpleNamespace, result: dict) -> dict:
    view = screen.view
    card: list[str] = view.final_lines(result)
    found = view.final_code(result)
    sixes: set[str] = {item["hs6"] for item in result.get("hs_candidates") or [] if item.get("hs6")}
    headings: set[str] = {code[:4] for code in sixes}
    code: str = found[1] if found else next(iter(sixes)) if len(sixes) == 1 else next(iter(headings)) if len(headings) == 1 else ""
    basis: str = next((line for line in card if line.startswith("근거:")), "")
    if not basis:                                                                                               # 카드가 없으면 답에 넘긴 근거 종류
        basis = "근거 문서: " + ", ".join(sorted({doc.get("kind", "?") for doc in result.get("documents") or []}))
    rate: str = next((line for line in card if line.startswith("세율:")), "") or view.conclusion_rate_line(result)
    shown: str = "\n".join([*(card or view.unknown_closing_lines(result)), result.get("answer") or ""]).strip()
    return {"final_code": code, "final_level": len(code), "needs_check": not card, "grade": result.get("badge") or "",
            "evidence": re.sub(r":[a-z]+(-badge)?\[([^\]]*)\]", r"\2", basis), "rate_shown": rate, "answer": shown}


# ==============================================================
# 문항 하나를 대화 끝까지 돌림. 같은 질문이 다시 나오거나 차례 상한을 넘으면 멈추고 까닭을 남김
#   meter: 호출 수를 세는 객체 (evaluate.UsageMeter 와 같은 since() 를 가진 것, 없으면 0)
#   반환: 채점 레코드 (question·contexts 는 RAGAS 입력)
# ==============================================================
def run_dialogue(screen: SimpleNamespace, row: dict, *, evidence_lacking: str = "unknown", max_turns: int = 0,
                 meter=None) -> dict:
    view = screen.view
    limit: int = max_turns or screen.max_followups + 1                                                          # 첫 답 + 이어서 답하기 상한
    unknown_only: bool = row["유형"] == "근거부족" and evidence_lacking == "unknown"
    takes_reuse: bool = "reuse" in inspect.signature(screen.answer).parameters
    question: str = row["첫질문"]
    started: float = time.perf_counter()
    mark: int = len(meter.calls) if meter else 0
    record: dict = {"package": screen.package, "id": row["ID"], "유형": row["유형"], "question": question, "expected_10": row["기대_10자리"],
                    "turns": 0, "unknowns": 0, "repeated": "", "stopped": "", "error": "", "dialogue": [],
                    "rate_expected": row.get("세율질문") == "Y"}
    result: dict = {}
    choices: dict | None = None
    seen: set[str] = set()

    try:
        while True:
            previous: dict = result
            options: dict = {"choices": choices}
            if takes_reuse:
                options["reuse"] = previous.get("search_reuse") if choices is not None else None                # 화면과 같이 이어서 답할 때만 넘김
            result = dict(screen.answer(question, **options))
            result["question"] = question
            if previous.get("national_picks"):
                result["national_picks"] = previous["national_picks"]
            record["turns"] += 1
            set_screen_turns(record["turns"])
            answer, asked = pick_answer(screen, result, row, unknown_only)

            if answer and "national" in answer:                                                                 # 10자리 선택은 모델을 다시 부르지 않음
                record["dialogue"].append({"turn": record["turns"], "asked": asked})
                record["unknowns"] += answer["national"] is None
                if answer["national"]:
                    result["national_picks"] = {answer["hs6"]: answer["national"]}
                break
            if answer is None:
                break
            record["dialogue"].append({"turn": record["turns"], "asked": asked})
            if repeated := [item["text"] for item in asked if item["key"] in seen]:
                record["repeated"] = " / ".join(repeated)
                record["stopped"] = f"같은 질문이 다시 나옴: {record['repeated']}"
                break
            seen |= {item["key"] for item in asked}
            record["unknowns"] += sum(item["picked"] == view.SIX_UNKNOWN for item in asked)
            if record["turns"] >= limit:
                record["stopped"] = f"차례 상한 {limit} 에 닿음"
                break
            choices = next_choices(result, answer, screen)
            tidy = screen.navigation.tidy_choices
            if not (choices.get("said") or choices.get("turn_unknowns")) and view.same_choices(choices, tidy(result.get("choices"))):
                record["stopped"] = "새로 고른 답이 없어 화면이 다시 묻지 않음"
                break
        record |= final_state(screen, result)
    except Exception as error:                                                                                  # 한 문항이 실패해도 다음 문항은 계속
        record["error"] = f"{type(error).__name__}: {str(error)[:200]}"
        record |= {"final_code": "", "final_level": 0, "needs_check": True, "grade": "", "evidence": "", "rate_shown": "", "answer": ""}
    finally:
        set_screen_turns(0)

    usage: dict = meter.since(mark) if meter else {}

    # 채점 문맥 = 검색 문서 본문 + 화면에 보여 준 DB·원문 근거. 두 묶음을 따로도 남겨 비교와 재사용에 씀
    record["search_contexts"] = [doc.get("text", "") for doc in result.get("documents") or []]                  # 검색 문서 본문
    record["evidence_contexts"] = evidence_contexts(result, record["dialogue"], view) if result else []         # 오류 문항은 빈 목록
    record["contexts"] = record["search_contexts"] + record["evidence_contexts"]                                # RAGAS 의 retrieved_contexts
    record["evidence_state"] = {key: result.get(key) for key in EVIDENCE_KEYS}                                  # 답을 다시 만들지 않고 문맥을 다시 만들 때 씀
    record["seconds"] = round(time.perf_counter() - started, 1)
    record |= {name: usage.get(name, 0) for name in ("llm_calls", "embedding_calls", "input_tokens", "output_tokens", "cost_usd")}
    record |= code_scores(record["final_code"], row)

    # 근거부족 문항을 모름으로 답했으면 번호 일치가 아니라 '확인 필요'로 끝났는지로 채점 (docs/05_평가/여러_단계_평가_실행.md)
    if unknown_only:                                                                                            # 번호 채점 대상에서 제외
        record |= {"ok4": None, "ok6": None, "ok10": None}                                                      # None 은 정확도 분모에서 빠짐
    record["rate_ok"] = rate_ok(record["rate_shown"], row)
    return record


# ==============================================================
# RAGAS 입력 레코드. 기준 답은 골든셋의 번호·세율·핵심근거로 만든 문장
# ==============================================================
def ragas_record(record: dict, row: dict) -> dict:
    reference: str = f"이 물품의 HS 코드는 {row['기대_10자리']}이에요. {row['핵심근거']}"
    if record["rate_expected"]:
        reference += f" 기본세율 {row['기대_기본세율(A)']}, WTO협정세율 {row['기대_WTO협정세율(C)']}이에요."
    return {"sample_id": f"{record['id']}:{record['package']}", "pipeline": record["package"], "question": record["question"],
            "answer": record["answer"], "reference": reference,
            "retrieved": [{"text": text} for text in record["contexts"] if text]}


# ==============================================================
# 마지막 답과 근거로 RAGAS 5지표를 잼 (유료). 한 문항이 실패하면 그 문항에 까닭만 남김
# ==============================================================
async def score_ragas(records: list[dict], rows: dict, evaluator) -> None:
    for record in records:
        if not record["answer"]:
            continue
        cut_before: int = judge_llm.truncated_responses
        try:
            scores: dict = (await evaluator.evaluate([ragas_record(record, rows[record["id"]])]))[0]
            record |= {name: value for name, value in scores.items() if name not in ("sample_id", "pipeline")}
        except Exception as error:
            record["ragas_error"] = f"{type(error).__name__}: {str(error)[:200]}"
        record["ragas_truncated"] = judge_llm.truncated_responses - cut_before                         # 로컬 채점의 잘린 응답 수


# ==============================================================
# 미리보기: 문항·호출 수와 토큰 추정 (모델·DB 를 부르지 않음)
# ==============================================================
def preview(packages: list[str], rows: list[dict], max_turns: int, ragas: bool) -> dict:
    plan: dict = {"items": len(rows), "packages": {}}
    for package in packages:
        guard: float = GUARD_LLM_PER_TURN if "project" in package else 0
        turns: int = len(rows) * min(EXPECTED_TURNS, max_turns)
        judged: int = len(rows) if ragas else 0
        plan["packages"][package] = {
            "turns_expected": turns, "turns_max": len(rows) * max_turns,
            "llm_calls": round(turns * (LLM_PER_TURN + guard)), "llm_calls_max": round(len(rows) * max_turns * (LLM_PER_TURN + guard)),
            "embedding_calls": turns * EMBEDDING_PER_TURN, "ragas_llm_calls": judged * RAGAS_LLM_PER_ITEM,
            "ragas_embedding_calls": judged * RAGAS_EMBEDDING_PER_ITEM,
            "input_tokens": turns * INPUT_TOKENS_PER_TURN, "output_tokens": turns * OUTPUT_TOKENS_PER_TURN}
    totals = plan["packages"].values()
    plan["total"] = {key: sum(item[key] for item in totals) for key in next(iter(totals))}
    return plan


# ==============================================================
# 여러 단계 평가: 미리보기 또는 (--execute) 실행·채점·저장
# ==============================================================
def evaluate_dialogues(args: argparse.Namespace) -> None:
    packages: list[str] = args.package or list(ENTRY_POINTS)
    rows: list[dict] = list(golden_rows())
    if args.ids:
        wanted: list[str] = args.ids.split(",")
        if missing := sorted(set(wanted) - {row["ID"] for row in rows}):
            raise SystemExit(f"골든셋에 없는 ID: {missing}")
        rows = [row for row in rows if row["ID"] in wanted]
    rows = rows[:args.limit] if args.limit else rows
    if not rows:
        raise SystemExit("돌릴 문항이 없습니다.")
    screens_limit: int = args.max_turns or 6                                                                    # 미리보기는 모듈을 불러오지 않아 화면 상한 5 + 1 을 씀

    if not args.execute:
        plan: dict = preview(packages, rows, screens_limit, not args.no_ragas)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        print("미리보기만 했어요. 실제로 돌리려면 --execute 를 붙이세요 (유료).")
        return

    from .. import EvaluationConfig, RagasEvaluator                                                                     # 실행할 때만 불러옴
    from .evaluate import UsageMeter                                                                            # OpenAI 응답의 호출 수·토큰 계측
    from common.query_log_config import load_project_environment

    load_project_environment()
    started: datetime = datetime.now()
    stamp: str = started.strftime("%Y%m%d_%H%M%S")
    raw: Path = RAW_RESULTS / f"{stamp}.jsonl"
    raw.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict] = []

    with UsageMeter() as meter:
        for package in packages:
            screen: SimpleNamespace = load_screen(package)
            for row in rows:
                record: dict = run_dialogue(screen, row, evidence_lacking=args.evidence_lacking, max_turns=args.max_turns, meter=meter)
                records.append(record)
                with raw.open("a", encoding="utf-8") as handle:                                                 # 중간에 끊겨도 앞 문항은 남음
                    handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                print(json.dumps({key: record[key] for key in ("package", "id", "turns", "final_code", "ok6", "needs_check",
                                                               "stopped", "error", "llm_calls", "seconds")}, ensure_ascii=False), flush=True)
    if not args.no_ragas:
        # 채점 LLM 은 TRADE_JUDGE_LLM 으로 고름 (evaluation/judge_llm.py)
        asyncio.run(score_ragas(records, {row["ID"]: row for row in rows}, RagasEvaluator(include_context_precision=True)))
        with raw.with_name(f"{stamp}_ragas.jsonl").open("x", encoding="utf-8") as handle:
            handle.writelines(json.dumps(record, ensure_ascii=False, default=str) + "\n" for record in records)
    for record in records:
        record["dialogue"] = json.dumps(record["dialogue"], ensure_ascii=False)
    judge, judge_model = ("no_ragas", "") if args.no_ragas else judge_info(EvaluationConfig().judge_model)        # 폴더 이름표와 모델 이름
    options: dict = {"started": started.isoformat(timespec="seconds"), "evidence_lacking": args.evidence_lacking,
                     "judge_model": judge_model}
    made: list[Path] = []
    run: int = next_run_number(RESULTS, stamp[:8])                                                              # 한 번 실행한 패키지들은 같은 회차

    for package in packages:                                                                                    # 패키지별 결과 폴더에 나눠 저장하고 실행 기록에 한 줄씩
        folder: str = f"{stamp[:8]}_{run}차_{package}_{judge}"
        group: list[dict] = [record for record in records if record["package"] == package]
        made += write_reports(RESULTS / folder, stamp, group, options)
        append_run_log(RESULTS / RUN_LOG, run, f"{started:%Y-%m-%d %H:%M}",
                       f"{judge} ({judge_model})" if judge_model else judge, folder, group)
    print("결과:", *[str(path.relative_to(ROOT)) for path in made], f"원본: {raw.relative_to(ROOT)}", sep="\n  ")


# ==============================================================
# 인자를 읽어 여러 단계 평가(기본 미리보기)를 하거나, --state 가 있으면 한 차례씩 손 점검
# ==============================================================
def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="골든셋 문항을 대화 끝까지 돌려 평가 (기본은 미리보기)")
    parser.add_argument("--package", action="append", choices=ENTRY_POINTS, help="대상 패키지 (여러 번 가능, 기본 네 개)")
    parser.add_argument("--ids", help="문항 ID (쉼표로 여러 개)")
    parser.add_argument("--limit", type=int, default=0, help="앞에서 몇 문항만")
    parser.add_argument("--execute", action="store_true", help="실제 모델·DB 를 불러 실행 (유료)")
    parser.add_argument("--no-ragas", action="store_true", help="RAGAS 채점 생략")
    parser.add_argument("--max-turns", type=int, default=0, help="문항당 최대 차례 (기본: 화면 상한 + 첫 답 = 6)")
    parser.add_argument("--evidence-lacking", choices=("unknown", "golden"), default="unknown",
                        help="근거부족 문항의 답: unknown 은 모두 '잘 모르겠음'(기본), golden 은 다른 문항처럼 골든셋 정답에서 고름")
    parser.add_argument("--state", help="손 점검: 문항별 상태 파일을 둘 폴더")
    parser.add_argument("--start", help="손 점검: 첫 질문을 돌릴 문항 ID (쉼표로 여러 개)")
    parser.add_argument("--id", help="손 점검: 이어서 답할 문항 ID")
    parser.add_argument("--answer", help="손 점검: 답 JSON 파일")
    parser.add_argument("--batch", help="손 점검: 문항 ID 를 파일 이름으로 둔 답 JSON 폴더")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    if not args.state:
        evaluate_dialogues(args)
        return
    folder = Path(args.state)
    folder.mkdir(parents=True, exist_ok=True)

    if args.start:
        rows: dict = {row["ID"]: row for row in golden_rows()}

        for item_id in args.start.split(","):
            run_turn(item_id, folder / f"{item_id}.pkl", rows[item_id]["첫질문"], None, None, [])
        return
    pairs: list = ([(path.stem, path) for path in sorted(Path(args.batch).glob("*.json"))] if args.batch
                   else [(args.id, Path(args.answer))])                                                         # (문항 ID, 답 파일)

    for item_id, answer_file in pairs:
        continue_item(item_id, folder / f"{item_id}.pkl", json.loads(answer_file.read_text(encoding="utf-8")))


# ==============================================================
# 저장해 둔 문항 하나에 답 하나를 적용 (10자리 선택은 모델 없이, 나머지는 한 차례 실행)
# ==============================================================
def continue_item(item_id: str, state_file: Path, answer: dict) -> None:
    state: dict = pickle.loads(state_file.read_bytes())                                                         # 이 도구가 앞 차례에 직접 쓴 파일만 읽음

    if "national" in answer:
        state["result"]["national_picks"] = {answer["national"][:6]: answer["national"]}
        state_file.write_bytes(pickle.dumps(state))
        view = load_screen("simple_project").view
        print(json.dumps({"id": item_id, "final_card": view.final_lines(state["result"])}, ensure_ascii=False), flush=True)
        return
    result: dict = state["result"]

    try:
        choices: dict = next_choices(result, answer)
    except Exception as error:                                                                                  # 답 파일이 지금 화면의 질문과 맞지 않음
        print(json.dumps({"id": item_id, "error": f"답 적용 실패 {type(error).__name__}: {error}"}, ensure_ascii=False), flush=True)
        return
    run_turn(item_id, state_file, state["question"], choices, result.get("search_reuse"), state["history"])


if __name__ == "__main__":
    main()
