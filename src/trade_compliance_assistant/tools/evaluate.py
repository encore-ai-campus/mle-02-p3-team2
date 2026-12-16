"""무역 업무 프로젝트의 실행 결과를 같은 문항·같은 기준으로 평가합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.evaluate                     # 계획만 출력 (API 없음)
  ... --run                                  # 답변 실행 (유료)
  ... --run --ragas                          # 정상 답변에 RAGAS Faithfulness·Answer Relevancy 추가 (유료)
  ... --scope supported --questions A01 D01  # 일부 문항만
  ... --run --ragas --budget 0.7             # 누적 추정 비용이 예산을 넘을 것 같으면 중단

문항과 정답은 docs/QUESTION_SET.json 의 값을 그대로 씁니다. 이 도구는 정답을 만들거나 바꾸지 않습니다.
평가 기준일은 정할 수 없습니다. 실행 대상이 질문에 적힌 날짜나 실행 당일로 평가하며, 그 값을 결과에 기록합니다.
결과에는 원천 자료의 본문이 들어가므로 logs/ 아래 실행마다 새 폴더에 저장합니다 (Git 제외).

대상 프로젝트는 서로 독립이라 이 도구가 진입 함수를 이름으로 불러옵니다. 프로젝트는 이 도구를 참조하지 않습니다.
"""

import argparse
import ast
import asyncio
import hashlib
import importlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from time import perf_counter

import openai

from common.query_log_config import load_project_environment

from ..evaluation import EvaluationConfig, EvaluationController, RagasEvaluator

BASE = __package__.rsplit(".", 1)[0]
ROOT = Path(__file__).resolve().parents[3]
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = PACKAGE_ROOT / "docs" / "QUESTION_SET.json"
OUTPUT = ROOT / "logs" / BASE / "evaluation"
# 프로젝트 -> (모듈, 진입 함수)
ENTRY_POINTS = {
    "simple": ("simple.trade_controller", "answer_trade_question"),
    "simple_graph": ("simple_graph.trade_graph_controller", "answer_trade_graph_question"),
    "simple_project": ("simple_project.trade_controller", "answer_trade_question"),
    "simple_project_graph": ("simple_project_graph.trade_graph_controller", "answer_trade_graph_question"),
}
SUPPORTED = "SUPPORTED"
CASE_GROUP = "결정 사례"
RAGAS_METRICS = ("faithfulness", "answer_relevancy")                                                                      # 기준 정답(원천 인용)이 필요 없는 지표
PROMPT_FILES = ("question_analysis_service.py", "trade_search_service.py", "trade_answer_service.py")
# 문항 하나의 최대 호출 수. 질문 분석·HS 후보 선택·답변 생성 / 질문 임베딩
APP_LLM_CALLS, APP_EMBEDDING_CALLS = 3, 1
# 답변 하나의 RAGAS 호출 수 추정. Faithfulness 2 + Answer Relevancy 3 / 임베딩
RAGAS_LLM_CALLS, RAGAS_EMBEDDING_CALLS = 5, 2
# 100만 토큰당 USD (입력, 출력). 2026-12-09 에 기록한 정가이며 청구액이 아니다.
LLM_PRICE, EMBEDDING_PRICE = (0.10, 0.50), (0.02, 0.0)
API_PATHS = ("/chat/completions", "/responses", "/embeddings")


# ==============================================================
# API 사용량 계측. 프로젝트 소스를 바꾸지 않고 HTTP 응답의 usage 를 읽는다.
# ==============================================================
class UsageMeter:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def record(self, request, response) -> None:
        path = next((path for path in API_PATHS if request.url.path.endswith(path)), None)

        if path is None:
            return
        body = response.json() if response.status_code == 200 else {}
        usage = body.get("usage") or {}
        embedding = path == "/embeddings"
        tokens_in = usage.get("prompt_tokens", usage.get("input_tokens", 0))
        tokens_out = usage.get("completion_tokens", usage.get("output_tokens", 0))
        price_in, price_out = EMBEDDING_PRICE if embedding else LLM_PRICE
        self.calls.append({"kind": "embedding" if embedding else "llm", "model": body.get("model"),
                           "status": response.status_code, "input_tokens": tokens_in, "output_tokens": tokens_out,
                           "cost": (tokens_in * price_in + tokens_out * price_out) / 1_000_000})

    def since(self, start: int = 0) -> dict:
        calls = self.calls[start:]
        return {"llm_calls": sum(call["kind"] == "llm" for call in calls),
                "embedding_calls": sum(call["kind"] == "embedding" for call in calls),
                "failed_calls": sum(call["status"] != 200 for call in calls),
                "input_tokens": sum(call["input_tokens"] for call in calls),
                "output_tokens": sum(call["output_tokens"] for call in calls),
                "cost_usd": round(sum(call["cost"] for call in calls), 6),
                "models": sorted({call["model"] for call in calls if call["model"]})}

    def __enter__(self) -> "UsageMeter":
        meter = self
        # openai 가 실제로 쓰는 HTTP 클라이언트 클래스 (openai 3.x 는 httpx2)
        self.classes = (next(k for k in openai.DefaultHttpxClient.__mro__ if k.__name__ == "Client"),
                        next(k for k in openai.DefaultAsyncHttpxClient.__mro__ if k.__name__ == "AsyncClient"))
        send, send_async = self.originals = tuple(kind.send for kind in self.classes)

        def measured(client, request, **options):
            response = send(client, request, **options)

            if not options.get("stream"):
                meter.record(request, response)
            return response

        async def measured_async(client, request, **options):
            response = await send_async(client, request, **options)

            if not options.get("stream"):
                meter.record(request, response)
            return response

        self.classes[0].send, self.classes[1].send = measured, measured_async
        return self

    def __exit__(self, *exception) -> None:
        self.classes[0].send, self.classes[1].send = self.originals


class BudgetGuard:
    """다음 항목이 지금까지 가장 비쌌던 항목만큼 든다고 보고 예산을 넘으면 시작하지 않는다."""

    def __init__(self, meter: UsageMeter, budget: float) -> None:
        self.meter, self.budget, self.largest = meter, budget, 0.0

    def check(self) -> None:
        spent = self.meter.since()["cost_usd"]

        if spent + self.largest > self.budget:
            raise SystemExit(f"예산 ${self.budget} 를 넘을 수 있어 중단했습니다 (지금까지 추정 ${spent:.4f}).")

    def add(self, cost: float) -> None:
        self.largest = max(self.largest, cost)


def describe_error(error: Exception) -> dict:
    return {"error": type(error).__name__, "status_code": getattr(error, "status_code", None),
            "message": str(error)[:300]}


# ==============================================================
# 문항: 파일의 문자열 값(목록 표기)을 목록으로 바꾼다. 내용은 바꾸지 않는다.
# ==============================================================
def parse_list(value) -> list:
    return ast.literal_eval(value) if isinstance(value, str) else list(value or [])


def load_questions(scope: str = "all", ids: list[str] | None = None) -> tuple[str, list[dict]]:
    """반환: (문항 세트 판본, 문항 목록). scope: all, supported, unsupported."""
    data = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    questions = []

    for item in data["questions"]:
        supported = item["support_scope"] == SUPPORTED

        if (ids and item["id"] not in ids) or (scope != "all" and supported != (scope == "supported")):
            continue
        lists = {key: parse_list(item[key]) for key in ("decision_entries", "expected_codes", "countries", "rules")}
        questions.append(item | lists)
    return data["version"], questions


# ==============================================================
# 실행 결과 → 평가 레코드
# ==============================================================
def case_ranking(result: dict) -> list[str]:
    """검색한 결정 사례 청크의 순위를 결정 ID(CASE:연번) 순위로 바꾼다."""
    hits = sorted((hit for hit in result.get("chunk_hits", []) if hit["group"] == CASE_GROUP),
                  key=lambda hit: hit["final_rank"])
    found = (re.match(r"연번\s*(\d+)", hit["unit_locator"] or "") for hit in hits)
    return list(dict.fromkeys(f"CASE:{match[1]}" for match in found if match))


def rankings_of(result: dict) -> dict[str, list[str]]:
    # 옛 구조의 결과는 rankings 를 직접 준다
    if "rankings" in result:
        rankings = {name: ids for name, ids in result["rankings"].items() if name != "Lookup"}
    else:
        rankings = {"Fused": case_ranking(result)}
    rankings["Evidence"] = [doc["id"] for doc in result["documents"]]                                                     # 답변에 실제로 전달한 근거 순서
    return rankings


def checks_of(question: dict, result: dict) -> dict:
    """문항의 기존 정답 필드와 대조한 값. 해당하지 않는 항목은 None 이다."""
    status, documents = result["status"], result["documents"]
    hold = question["hold_expected"]
    cases = [doc for doc in documents if doc["kind"] == "case"]
    codes = {code[:6] for doc in cases for code in doc.get("decision", {}).get("decided_hs6", [])}
    codes |= {item["hs6"] for item in result.get("hs_candidates", [])}
    answer_digits = re.sub(r"(?<=\d)[.\-](?=\d)", "", result.get("answer") or "")
    titles = {doc["title"] for doc in documents if doc["kind"] == "rule"}
    expected_codes, rules = question["expected_codes"], question["rules"]
    foreign = [doc["id"] for doc in documents if doc["kind"] == "tariff" and doc["id"].split(":")[1] != "KOR"]
    return {
        # YES 는 보류, NO 는 답변을 기대한다. PARTIAL 은 판정하지 않고 상태만 남긴다.
        "hold_as_expected": {"YES": status == "WITHHELD", "NO": status == "ANSWERED"}.get(hold),
        "codes_in_evidence": (sum(code in codes for code in expected_codes) / len(expected_codes)
                              if expected_codes else None),
        "codes_in_answer": (sum(code in answer_digits for code in expected_codes) / len(expected_codes)
                            if expected_codes and status == "ANSWERED" else None),
        "rules_in_evidence": (sum(f"관세율표 {rule}" in titles for rule in rules) / len(rules) if rules else None),
        # 지원 범위 밖 문항: 외국 관세율 근거는 없어야 하고 제한·미확인 안내가 있어야 한다
        "foreign_tariff_documents": len(foreign),
        "limit_reported": (bool(result.get("restrictions") or result.get("gaps"))
                           if question["support_scope"] != SUPPORTED else None),
    }


def question_types(question: dict) -> list[str]:
    types = []

    if question["decision_entries"] or question["expected_codes"]:
        types.append("classification")

    if question["countries"]:
        types.append("tariff")
    return types or ["general"]


def to_record(question: dict, package: str, result: dict, seconds: float) -> dict:
    """보류·차단의 안내 문구는 답변으로 채점하지 않는다."""
    retrieved = [{"id": doc["id"], "text": doc["text"]} for doc in result["documents"]]
    paths = "\n".join(path["text"] for path in result.get("graph_paths", []))

    if paths:
        retrieved.append({"id": "GRAPH_PATHS", "text": paths})                                                            # GraphRAG 는 프롬프트에 넣은 관계 근거까지 포함
    record = {"sample_id": f"{question['id']}:{package}", "question_id": question["id"], "pipeline": package,
              "question": question["question"], "support_scope": question["support_scope"],
              "hold_expected": question["hold_expected"], "answerable": question["hold_expected"] != "YES",
              "question_types": question_types(question), "reference": question["expected_answer"],
              "gold": [f"CASE:{entry}" for entry in question["decision_entries"]],
              "rankings": rankings_of(result), "retrieved": retrieved, "status": result["status"],
              "withheld_reason": result.get("withheld_reason"),
              "evaluated_date": (result.get("reference") or {}).get("evaluated_date"),
              "checks": checks_of(question, result), "seconds": round(seconds, 1)}

    if result["status"] == "ANSWERED":
        record["answer"] = result["answer"]
    return record


def summarize_checks(records: list[dict]) -> dict[str, dict]:
    """{프로젝트·범위: {항목: (평균, 대상 수)}}. None 인 문항은 분모에서 뺀다."""
    groups: dict[str, list[dict]] = {}

    for record in records:
        scope = "supported" if record["support_scope"] == SUPPORTED else "unsupported"
        groups.setdefault(f"{record['pipeline']}:{scope}", []).append(record["checks"])
    summary = {}

    for name, rows in groups.items():
        values = {key: [row[key] for row in rows if row[key] is not None] for key in rows[0]}
        summary[name] = {key: (round(sum(found) / len(found), 3), len(found)) for key, found in values.items() if found}
    return summary


# ==============================================================
# 실행 조건 기록. 결과를 비교하려면 같은 조건이었는지 확인할 수 있어야 한다.
# ==============================================================
def run_metadata(version: str, questions: list[dict], packages: list[str]) -> dict:
    def git(*arguments: str) -> str:
        return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    projects = {}

    for package in packages:
        config = importlib.import_module(f"{BASE}.{package}.config")
        projects[package] = {
            "answer_model": config.ANSWER_MODEL, "embedding_model": config.EMBEDDING_MODEL,
            # 검색 설정 = 설정 파일의 정수 상수
            "settings": {name: value for name, value in vars(config).items() if name.isupper() and type(value) is int},
            "prompt_sources_sha256": {name: digest(PACKAGE_ROOT / package / name) for name in PROMPT_FILES},
        }
    return {"started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain")),
            "question_set_version": version, "question_set_sha256": digest(QUESTIONS),
            "question_ids": [question["id"] for question in questions], "projects": projects,
            "judge_model": EvaluationConfig().judge_model,
            "judge_embedding_model": EvaluationConfig().embedding_model}


def call_plan(questions: list[dict], packages: list[str], ragas: bool) -> dict:
    """실행 전에 알 수 있는 최대 호출 수. 보류가 기대되는 문항은 RAGAS 대상에서 뺀다."""
    runs = len(questions) * len(packages)
    answers = sum(question["hold_expected"] != "YES" for question in questions) * len(packages) if ragas else 0
    return {"questions": len(questions), "projects": len(packages), "app_llm_calls_max": runs * APP_LLM_CALLS,
            "app_embedding_calls_max": runs * APP_EMBEDDING_CALLS, "ragas_answers_max": answers,
            "ragas_llm_calls": answers * RAGAS_LLM_CALLS, "ragas_embedding_calls": answers * RAGAS_EMBEDDING_CALLS}


# ==============================================================
# 실행. 문항마다 바로 저장해 중간에 끊겨도 결과가 남는다.
# ==============================================================
def append_line(path: Path, row: dict) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, ensure_ascii=False) + "\n")


def collect(questions: list[dict], packages: list[str], run_directory: Path, meter: UsageMeter,
            guard: BudgetGuard) -> list[dict]:
    records = []

    for package in packages:
        module, function = ENTRY_POINTS[package]
        run = getattr(importlib.import_module(f"{BASE}.{module}"), function)

        for question in questions:
            guard.check()
            started, first_call = perf_counter(), len(meter.calls)

            try:
                result = run(question["question"])
            except Exception as error:                                                                                    # 실패한 문항은 점수에서 빼고 따로 남긴다
                append_line(run_directory / "errors.jsonl",
                            {"sample_id": f"{question['id']}:{package}", **describe_error(error),
                             "usage": meter.since(first_call)})
                print(f"{question['id']}:{package} 실행 실패 {type(error).__name__}", flush=True)
                continue
            record = to_record(question, package, result, perf_counter() - started)
            record["usage"] = meter.since(first_call)
            record["answer_text"] = result.get("answer")                                                                  # 보류 안내를 포함해 실제로 보여준 글
            guard.add(record["usage"]["cost_usd"])
            append_line(run_directory / "records.jsonl", record)
            print(f"{record['sample_id']:<28} {record['status']:<10} 보류 기대 {record['hold_expected']:<8}"
                  f"{record['seconds']}s", flush=True)
            records.append(record)
    return records


async def score_ragas(records: list[dict], run_directory: Path, meter: UsageMeter, guard: BudgetGuard) -> None:
    ragas = RagasEvaluator()
    ragas.metric_needs = {name: RagasEvaluator.DEFAULT_NEEDS[name] for name in RAGAS_METRICS}
    scores: dict[str, list[float]] = {}
    guard.largest = 0.0                                                                                                   # 채점 한 건의 비용은 답변 실행과 다르다

    for record in records:
        guard.check()
        first_call = len(meter.calls)
        scope = "supported" if record["support_scope"] == SUPPORTED else "unsupported"

        def save(item, name, score) -> None:
            print(f"  {item['sample_id']} {name}={score:.3f}", flush=True)
            append_line(run_directory / "ragas.jsonl",
                        {"sample_id": item["sample_id"], "metric": name, "score": score})
            scores.setdefault(f"{item['pipeline']}:{scope}:{name}", []).append(score)

        try:
            await ragas.evaluate([record], on_metric_result=save)
        except Exception as error:
            append_line(run_directory / "errors.jsonl",
                        {"sample_id": record["sample_id"], "stage": "ragas", **describe_error(error)})
        usage = meter.since(first_call)
        guard.add(usage["cost_usd"])
        append_line(run_directory / "ragas_usage.jsonl", {"sample_id": record["sample_id"], **usage})
    summary = {name: (round(sum(values) / len(values), 3), len(values)) for name, values in scores.items()}
    (run_directory / "ragas_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")
    print(f"[RAGAS: (평균, 대상 수)] {summary}")


def main() -> None:
    parser = argparse.ArgumentParser(description="무역 업무 평가")
    parser.add_argument("--packages", nargs="+", default=["simple"], choices=ENTRY_POINTS)
    parser.add_argument("--questions", nargs="+", help="문항 ID (생략하면 전체)")
    parser.add_argument("--scope", default="all", choices=("all", "supported", "unsupported"))
    parser.add_argument("--run", action="store_true", help="답변 실행 (유료). 없으면 계획만 출력")
    parser.add_argument("--ragas", action="store_true", help="RAGAS 채점 (유료)")
    parser.add_argument("--budget", type=float, default=0.7, help="누적 추정 비용 상한 (USD)")
    args = parser.parse_args()
    version, questions = load_questions(args.scope, args.questions)

    if not questions:
        parser.error("조건에 맞는 문항이 없습니다.")
    print(json.dumps(call_plan(questions, args.packages, args.ragas), ensure_ascii=False))

    if not args.run:
        print("계획만 출력했습니다. 실행하려면 --run 을 붙이세요.")
        return
    load_project_environment()
    run_directory = OUTPUT / f"{datetime.now():%Y%m%d_%H%M%S}"
    run_directory.mkdir(parents=True, exist_ok=False)
    metadata = run_metadata(version, questions, args.packages)
    (run_directory / "run_meta.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    with UsageMeter() as meter:
        guard = BudgetGuard(meter, args.budget)

        try:
            records = collect(questions, args.packages, run_directory, meter, guard)

            if not records:
                raise SystemExit(f"실행에 성공한 문항이 없습니다: {run_directory}")
            write_metrics(records, run_directory)

            if args.ragas:
                answered = [record for record in records if "answer" in record]
                asyncio.run(score_ragas(answered, run_directory, meter, guard))
        finally:                                                                                                          # 중간에 멈춰도 쓴 만큼은 남긴다
            total = meter.since()
            (run_directory / "usage.json").write_text(json.dumps(total, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")
            print(f"[사용량] {total}")
    print(f"저장: {run_directory}")


def write_metrics(records: list[dict], run_directory: Path) -> None:
    controller = EvaluationController(EvaluationConfig(max_evaluation_records=len(records)))
    summary = asyncio.run(controller.run_evaluation(records, run_directory / "metrics"))
    checks = summarize_checks(records)
    (run_directory / "checks.json").write_text(json.dumps(checks, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n[검색 지표: 결정 사례 기준]")

    for method, metrics in summary["retrieval_summary"].items():
        print(f"  {method}: " + ", ".join(f"{name}={value:.2f}" if isinstance(value, float) else f"{name}={value}"
                                          for name, value in metrics.items()))
    print("[문항 대조: (평균, 대상 수)]")

    for name, values in checks.items():
        print(f"  {name}: {values}")


if __name__ == "__main__":
    main()
