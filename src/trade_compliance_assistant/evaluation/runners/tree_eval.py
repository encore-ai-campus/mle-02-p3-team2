"""트리 상담 평가 실행기: 첫 질문 → 후보 트리 → (모르는 사용자 / 사실을 아는 사용자) → 가지 질문·고른 번호 검토 → RAGAS.

실행 위치: 프로젝트 루트. 대상은 --package 로 고르며 기본은 simple_project_graph 입니다.
  uv run python -m trade_compliance_assistant.evaluation.runners.tree_eval --group 조정용
      -> 미리보기만 (모델·DB 를 부르지 않음)
  ... --execute --note "바꾼 점" [--steps tree] [--llm local] [--budget 1.0]      실제 실행
  uv run python -m ...evaluation.scoring.tree_score <원본 기록.jsonl>             실행 뒤 채점 (무료)

실행기는 문항 파일만 읽고, 실행 중에는 정답 파일을 여는 것을 막습니다. 답변·채점이 로컬 LLM 이어도 안전 검사와 임베딩은 OpenAI 를 씁니다.
"""

import argparse                                                        # 실행 인자
import asyncio                                                         # RAGAS 비동기 호출
import json                                                            # 문항·원본 기록
import logging                                          # 추적 모듈이 알리는 Trace ID 를 모음
import os                                                              # 트리 설정, 평가 로그 분리
import re                                                              # 정답 파일 이름 판별
import sys                                                             # 출력 인코딩
import time                                                            # 차례별 시간
from collections.abc import Callable                                   # 패키지별 진입 함수
from datetime import datetime                                          # 원본 기록 이름
from importlib import import_module                                    # 고른 패키지만 불러옴
from pathlib import Path                                               # 파일 경로

ROOT = next(path for path in Path(__file__).resolve().parents if (path / "pyproject.toml").exists())
GOLD_FILE = re.compile(r"_정답\.json|_검토서\.md|골든셋_v2_.*\.csv|GOLDEN_[A-Z0-9_]*\.jsonl?")

DATA = Path(__file__).resolve().parents[2] / "docs" / "05_평가" / "골든셋" / "트리상담_골든셋"
RAW = ROOT / "logs" / "trade_compliance_assistant" / "tree_eval"       # 원본 기록 (Git 제외)
UNKNOWN_SAID = "재질이나 성분 같은 자세한 건 하나도 모르겠어요."       # 모르는 사용자의 말
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
GROUPS = ("조정용", "확인용", "전체", "단일", "세트", "복합", "세트+복합", "구성품별", "정보 부족")  # 뒤의 여섯은 v4 의 유형
STEPS = ("tree", "unknown", "facts", "ask", "dialog", "reask", "review", "ragas")         # 실행 단계


# ==============================================================
# 실행 중에는 정답 파일을 열지 못하게 막음
# ==============================================================
def block_gold_files() -> None:
    def hook(event: str, args: tuple) -> None:
        if event == "open" and isinstance(args[0], (str, os.PathLike)) and GOLD_FILE.search(os.path.basename(args[0])):
            raise RuntimeError(f"실행 중에는 정답 파일을 열 수 없어요: {os.path.basename(args[0])}")

    sys.addaudithook(hook)


# ==============================================================
# 문항 고르기 (묶음 이름이나 ID)
# ==============================================================
def load_cases(version: str, group: str | None, ids: str | None) -> list[dict]:
    cases: list[dict] = json.loads((DATA / f"트리상담_{version}_문항.json").read_text(encoding="utf-8"))["items"]

    if ids:
        wanted: list[str] = ids.split(",")
        if missing := sorted(set(wanted) - {case["id"] for case in cases}):
            raise ValueError(f"없는 문항이에요: {missing}")
        return [case for case in cases if case["id"] in wanted]
    return [case for case in cases if group in (None, case["group"])]


# ==============================================================
# 결과에서 채점에 쓸 것만 남김. 트리가 없으면 화면에 나온 후보 번호만
# ==============================================================
def summary(result: dict, seconds: float) -> dict:
    case: dict = result.get("classification") or {}
    tree: dict = case.get("tree") or {}
    path: dict = result.get("rule_path") or {}
    return {"seconds": round(seconds, 1), "status": result.get("status"), "answer": result.get("answer") or "",
            "has_tree": bool(tree), "items": [{key: item.get(key) for key in ("item_id", "name", "stage", "status")} for item in case.get("items") or []],
            "nodes": [{key: node[key] for key in ("code", "name", "component")} for node in tree.get("nodes") or []],
            "questions": [{"text": row["text"], "options": row["options"]} for row in tree.get("questions") or []],
            "candidates": [row["hs6"] for row in result.get("hs_candidates") or []],
            "chapters": [f"{row['chapter']}:{row['status']}" for row in path.get("chapters") or []],
            "review": tree.get("review") or []}


# ==============================================================
# 이어 말하기 입력: 화면(candidate_tree_view)의 '다시 찾기'·'최종 검토' 버튼이 만드는 것과 같음
# ==============================================================
def next_choices(result: dict, said: str = "", selected: dict | None = None) -> dict:
    previous: dict = result.get("choices") or {}
    choices: dict = {key: value for key, value in previous.items() if key not in ("said", "turn_answers", "case")}
    case: dict | None = result.get("classification")

    if case:
        plain: dict = {key: value for key, value in (case.get("tree") or {}).items() if key not in ("selected", "review")}
        choices["case"] = case | ({"tree": plain | ({"selected": selected} if selected else {})} if plain else {})
    choices["turn_answers"] = [{"question": "추가 사실", "answer": said}] if said else []
    return choices | ({"said": said} if said else {})


# ==============================================================
# OpenAI 추정 비용(USD): 계량기 합계 + 안전 검사. NeMo 는 다른 HTTP 경로를 써서 계량기에 안 잡히므로 성능 로그의 토큰으로 더함
# ==============================================================
def spent(meter, log_root: Path, price: tuple[float, float], guard_llm: str = "openai") -> float:
    total: float = meter.since()["cost_usd"]

    if guard_llm == "local":                                           # 로컬 검사는 OpenAI 비용이 없음
        return round(total, 5)

    for path in log_root.rglob("performance.log"):

        for line in path.read_text(encoding="utf-8").splitlines():
            guard: dict = json.loads(line).get("guardrails") or {}
            total += ((guard.get("llm_input_tokens") or 0) * price[0] + (guard.get("llm_output_tokens") or 0) * price[1]) / 1_000_000
    return round(total, 5)


# ==============================================================
# 문항마다 생긴 Trace 의 (요청 ID, 주소)를 모음. 추적 모듈이 요청마다 남기는 로그 한 줄에서 읽으며, 추적을 끄면 비어 있음
# ==============================================================
class TraceLinks(logging.Handler):
    def __init__(self, tracing) -> None:
        super().__init__(logging.INFO)
        self.tracing, self.rows = tracing, []
        tracing.logger.setLevel(logging.INFO)
        tracing.logger.addHandler(self)

    def emit(self, record: logging.LogRecord) -> None:
        if isinstance(record.args, tuple) and len(record.args) == 3 and "Trace ID" in str(record.msg):
            self.rows.append({"tool": record.args[0], "trace_id": record.args[1], "request_id": record.args[2], "trace_url": self.tracing.request_trace()[1]})

    def take(self) -> list[dict]:
        rows, self.rows = self.rows, []
        return rows


# ==============================================================
# 고를 번호: 문항의 번호마다 트리에서 그 아래 첫 번호. 고를 것이 하나뿐이면 문항에 없는 호의 번호를 더해 틀린 선택을 만듦
#   반환: [(문항에 적힌 번호 또는 "", {item_id: 고른 번호})]
# ==============================================================
def selections(tree: dict, items: list[dict], picks: list[str]) -> list[tuple[str, dict]]:
    leaves: dict[str, list[str]] = {}

    for item in items:
        codes: list[str] = [node["code"] for node in tree["nodes"] if node["component"] == item["item_id"] and len(node["code"]) > 4]
        leaves[item["item_id"]] = [code for code in codes if not any(other != code and other.startswith(code) for other in codes)]

    if not all(leaves.values()):
        return []
    first: dict[str, str] = {item_id: codes[0] for item_id, codes in leaves.items()}
    found: list[tuple[str, dict]] = []

    for pick in picks:
        hit = next(((item_id, code) for item_id, codes in leaves.items() for code in codes if code.startswith(pick)), None)
        if hit:
            found.append((pick, first | {hit[0]: hit[1]}))
    heads: set[str] = {pick[:4] for pick in picks}
    extra = next(((item_id, code) for item_id, codes in leaves.items() for code in codes if code[:4] not in heads), None)
    return found + ([("", first | {extra[0]: extra[1]})] if extra and len(found) < 2 else [])


# ==============================================================
# 물품 사실만 아는 가상 사용자(로컬 LLM). 되묻는 질문의 보기 가운데 하나를 고르고, 사실에 없으면 모른다고 답함. 번호는 주지 않음
# ==============================================================
REASK_TURNS = 3
USER_PROMPT = """당신은 물품을 가지고 있는 사람입니다. [내가 아는 사실]만 보고 상담원의 질문에 답하세요.
- pick: 사실에 맞는 보기의 번호. 맞는 보기가 없거나 사실에 답이 없으면 0.
- own_words: 사실에 답이 분명히 있는데 맞는 보기가 없을 때만 짧게 적는 답. 아니면 빈 글. 짐작해서 적지 마세요."""


def user_reply(facts: str, row: dict) -> str:
    from pydantic import BaseModel

    from trade_compliance_assistant.simple_project_graph.llm_provider import LOCAL, answer_llm
    from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import ask_structured
    from trade_compliance_assistant.simple_project_graph.service.trade_candidate_tree_service import DONT_KNOW

    class UserReply(BaseModel):
        pick: int
        own_words: str

    options: str = "\n".join(f"{number}. {text}" for number, text in enumerate(row["options"], 1))
    token = answer_llm.set(LOCAL)

    try:
        found = ask_structured(None, UserReply, USER_PROMPT, f"[내가 아는 사실]\n{facts}\n\n[상담원의 질문]\n{row['text']}\n{options}")
    finally:
        answer_llm.reset(token)
    if found is None:
        raise RuntimeError("가상 사용자가 답하지 못했어요.")
    return row["options"][found.pick - 1] if 0 < found.pick <= len(row["options"]) else found.own_words.strip() or DONT_KNOW


# ==============================================================
# 문항 하나 실행. 단계 하나가 실패하면 이유를 남기고 다음 문항으로
# ==============================================================
def run_case(case: dict, steps: list[str], llm: str, judge: str, meter, package: str = "simple_project_graph") -> dict:
    module = lambda name: import_module(f"trade_compliance_assistant.{package}.{name}")
    controller = module("controller.trade_graph_controller" if package.endswith("graph") else "controller.trade_controller")
    answer: Callable = controller.answer_trade_graph_question if package.endswith("graph") else controller.answer_trade_question
    answer_tree_question: Callable = controller.answer_tree_question
    score: Callable = module("service.ragas_score_service").score
    tree_service = module("service.trade_candidate_tree_service")
    branch_context, told_facts = tree_service.branch_context, tree_service.told_facts

    question: str = case["first_question"]
    record: dict = {"id": case["id"], "group": case["group"], "question": question, "turns": {}, "asks": [], "dialogs": [], "reask": [], "reviews": [], "error": ""}

    def turn(name: str, before: dict | None = None, said: str = "", selected: dict | None = None) -> dict:
        started: float = time.perf_counter()
        choices: dict | None = next_choices(before, said, selected) if before is not None else None
        reuse: dict = {"reuse": (before or {}).get("search_reuse")} if "project" in package else {}      # 앞 검색 재사용은 project 패키지에만 있음
        result: dict = dict(answer(question, choices=choices, **reuse))
        result.setdefault("choices", choices or {})
        record["turns"][name] = summary(result, time.perf_counter() - started)
        return result

    def ask(name: str, result: dict, text: str, selected: dict) -> None:
        state: dict = result["classification"]
        key: str = f"item:{state['items'][0]['item_id']}"
        started: float = time.perf_counter()
        reply: str = answer_tree_question(text, state, selected, key, question)["answer"]
        record["asks"].append({"name": name, "question": text, "answer": reply, "seconds": round(time.perf_counter() - started, 1),
                               "context": branch_context(state, state["tree"], selected, key)})

    # 같은 트리에서 앞 대화를 주지 않은 상담과 준 상담을 나란히 실행. 첫 질문은 조건이 같으므로 한 번만 물음
    def talk(result: dict) -> None:
        state: dict = result["classification"]
        key: str = f"item:{state['items'][0]['item_id']}"
        context: str = branch_context(state, state["tree"], {}, key)
        opening: list[dict] = []

        for mode in ("앞 대화 없음", "앞 대화 있음"):
            rows: list[dict] = [dict(row, mode=mode) for row in opening]

            for step in case["dialog"][len(rows):]:
                before: list[dict] = [{"question": row["question"], "answer": row["answer"]} for row in rows]
                started: float = time.perf_counter()
                reply: str = answer_tree_question(step["ask"], state, {}, key, question, before if mode == "앞 대화 있음" else None)["answer"]
                rows.append({"mode": mode, "stage": step["stage"], "question": step["ask"], "answer": reply, "before": before,
                             "seconds": round(time.perf_counter() - started, 1), "context": context})
                opening = opening or rows[:1]
            record["dialogs"] += rows

    # 상담원이 되묻는 것에 가상 사용자가 답하고, 그 답에서 나온 사실만으로 다시 찾음 (물품 설명 전체를 한꺼번에 주는 facts 와 비교)
    def reask(result: dict) -> None:
        state: dict = result["classification"]
        key: str = f"item:{state['items'][0]['item_id']}"
        rows: list[dict] = []
        said: str = case.get("ask_unknown") or "지금 후보들은 서로 뭐가 달라요?"

        for _ in range(REASK_TURNS + 1):
            started: float = time.perf_counter()
            reply: dict = answer_tree_question(said, state, {}, key, question, rows)
            rows.append({"question": said} | reply | {"seconds": round(time.perf_counter() - started, 1)})
            if reply["outside"] or not reply["next"] or len(rows) > REASK_TURNS:
                break
            said = user_reply(case["facts"], reply["next"])
        record["reask"] = rows
        if told := told_facts(rows):
            turn("reask", result, "\n".join(told))

    def options(result: dict, picks: list[str]) -> list[tuple[str, dict]]:
        state: dict = result.get("classification") or {}
        return selections(state["tree"], state["items"], picks) if state.get("tree") else []

    mark: int = len(meter.calls)

    try:
        first: dict = turn("first")
        ready: bool = record["turns"]["first"]["has_tree"]

        if ready and "ask" in steps:
            ask("모르는 사용자", first, case["ask_unknown"], {})
        if ready and "dialog" in steps and case.get("dialog"):
            talk(first)
        if ready and "reask" in steps:
            reask(first)
        if "unknown" in steps:
            turn("unknown", first, UNKNOWN_SAID)
        if "facts" in steps:
            known: dict = turn("facts", first, case["facts"])

            if record["turns"]["facts"]["has_tree"]:
                if "ask" in steps:
                    ask("비교", known, case["ask_compare"], {})
        if "review" in steps:                                              # 첫 트리에서 고르면서 사실도 적음. 첫 트리에 없는 번호만 다시 찾은 트리에서
            chosen: list[tuple] = [(first, case["facts"], *row) for row in options(first, case["picks"])]
            missing: list[str] = [pick for pick in case["picks"] if pick not in {row[2] for row in chosen}]
            chosen += [(known, "", *row) for row in options(known, missing) if row[0]] if "facts" in steps else []

            for before, said, pick, selected in chosen:
                turn("review", before, said, selected)
                done: dict = record["turns"].pop("review")
                record["reviews"].append({"pick": pick, "selected": selected, "tree": "facts" if before is not first else "first",
                                          "review": done["review"], "seconds": done["seconds"], "status": done["status"]})
    except Exception as error:
        record["error"] = f"{type(error).__name__}: {str(error)[:200]}"

    if "ragas" in steps:
        for row in record["asks"]:
            try:
                row["ragas"] = asyncio.run(score(row["question"], row["answer"], [row["context"]], judge))
            except Exception as error:                                     # 채점 실패는 점수와 따로 셈
                row["ragas_error"] = f"{type(error).__name__}: {str(error)[:120]}"
    return record | {"answer_llm": llm, "usage": meter.since(mark)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="트리 상담 평가 (기본은 미리보기)")
    parser.add_argument("--execute", action="store_true", help="실제 모델·DB 를 불러 실행")
    parser.add_argument("--version", default="v3", help="골든셋 버전")
    parser.add_argument("--group", choices=GROUPS, help="문항 묶음 (없으면 90문항)")
    parser.add_argument("--ids", help="문항 ID (쉼표로 여러 개)")
    parser.add_argument("--steps", default=",".join(STEPS), help=f"실행 단계 (tree 는 항상 실행): {','.join(STEPS)}")
    parser.add_argument("--package", choices=PACKAGES, default="simple_project_graph", help="평가할 패키지")
    parser.add_argument("--llm", choices=("local", "openai"), default="local", help="답변 LLM")
    parser.add_argument("--guard", choices=("local", "openai"), default="openai", help="안전 검사 LLM (화면은 답변 LLM 을 따라감. 앞 회차와 견주려고 기본은 openai)")
    parser.add_argument("--judge", choices=("local", "openai"), default="local", help="RAGAS 채점 LLM")
    parser.add_argument("--budget", type=float, default=1.0, help="OpenAI 추정 비용 상한(USD)")
    parser.add_argument("--note", default="", help="이 회차에서 바꾼 점")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    steps: list[str] = args.steps.split(",")

    if unknown := set(steps) - set(STEPS):
        parser.error(f"모르는 단계예요: {sorted(unknown)}")
    cases: list[dict] = load_cases(args.version, args.group, args.ids)

    if not args.execute:
        print(f"{len(cases)}문항 · 단계 {steps} · 답변 {args.llm} · 안전 검사 {args.guard} · 채점 {args.judge}. 실제로 돌리려면 --execute 를 붙이세요.")
        return
    from common.query_log_config import load_project_environment
    provider = import_module(f"trade_compliance_assistant.{args.package}.llm_provider")
    from .evaluate import LLM_PRICE, UsageMeter                        # 토큰 단가, 호출 수·토큰 계측

    load_project_environment()
    os.environ["TRADE_CANDIDATE_TREE"] = "1"                           # .env 와 상관없이 트리 상담을 시험
    run: str = f"{datetime.now():%Y%m%d_%H%M%S}_{os.getpid()}"
    os.environ["TRADE_LOG_SUBDIR"] = f"tree_eval/{run}"                # 운영 로그·다른 회차와 섞지 않음
    os.environ["TRADE_DETAIL_LOG"] = "1"                               # 안전 검사가 막은 문장을 나중에 확인 (Git 제외 폴더)
    os.environ["TRADE_DETAIL_LOG_DIR"] = str(RAW / "detail" / run)
    logs: Path = RAW.parent / args.package / "tree_eval" / run
    provider.answer_llm.set(args.llm)
    provider.guard_llm.set(args.guard)
    tracing = import_module(f"trade_compliance_assistant.{args.package}.tracing")
    links = TraceLinks(tracing)
    block_gold_files()
    raw: Path = RAW / f"{run}.jsonl"
    raw.parent.mkdir(parents=True, exist_ok=True)
    settings: dict = {"version": args.version, "group": args.group or args.ids or "90문항", "steps": steps, "package": args.package, "llm": args.llm,
                      "judge": args.judge, "guard": args.guard, "note": args.note}

    with UsageMeter() as meter, raw.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps({"settings": settings}, ensure_ascii=False) + "\n")

        for case in cases:
            if spent(meter, logs, LLM_PRICE, args.guard) >= args.budget:
                print(f"비용 상한 ${args.budget} 에 닿아 멈춰요.")
                break
            record: dict = run_case(case, steps, args.llm, args.judge, meter, args.package)
            record["traces"] = links.take()
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            handle.flush()                                             # 중간에 끊겨도 앞 문항은 남음
            print(json.dumps({"id": case["id"], "error": record["error"], "traces": len(record["traces"]), "trace_url": next((row["trace_url"] for row in record["traces"]), None), "seconds": {name: row["seconds"] for name, row in record["turns"].items()},
                              "spent_usd": spent(meter, logs, LLM_PRICE, args.guard)}, ensure_ascii=False), flush=True)
        handle.write(json.dumps({"spent_usd": spent(meter, logs, LLM_PRICE, args.guard)}) + "\n")
    tracing.get_client().flush()                         # 끝나기 전에 남은 Trace 를 보냄
    tracing.mlflow_trace.flush()
    print(f"원본 기록: {raw.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
