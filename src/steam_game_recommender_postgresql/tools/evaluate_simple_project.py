"""Simple Project 두 패키지(simple_project, simple_project_graph)를 evaluation 패키지로 평가합니다.

실행 위치: 프로젝트 루트 (pyproject.toml 이 있는 폴더)
실행 명령: uv run python -m steam_game_recommender_postgresql.tools.evaluate_simple_project <단계> [옵션]

    retrieval  검색 지표 (Hit Rate·MRR·Recall@K). 유료 API 는 질문 임베딩 1회
    answers    공개 실행 함수로 답변을 만들어 레코드 저장 (상태·시간·호출 수 포함)
    quality    저장한 레코드 중 정상 답변만 RAGAS 와 LLM Judge 로 채점

질문은 docs/reports/simple_project/evaluation_questions.jsonl 이고, 골든 데이터셋 파일이 있으면 함께 씁니다.
--max-calls 를 넘는 OpenAI 요청은 보내지 않고 중단합니다.
결과는 logs/steam_game_recommender_postgresql/simple_project_eval/ 아래 실행마다 새 폴더에 저장합니다 (Git 제외).
"""

import argparse                                                       # 명령행 옵션
import asyncio                                                        # RAGAS 비동기 실행
import importlib                                                      # 평가 대상 패키지 불러오기
import json                                                           # 질문·레코드 파일
from datetime import datetime                                         # 실행 폴더 이름
from pathlib import Path                                              # 파일 경로
from time import perf_counter                                         # 문항별 실행 시간

import httpx                                                          # NeMo Guardrails 의 OpenAI 요청
import httpx2                                                         # OpenAI SDK(RAGAS·LangChain 포함)의 요청
from dotenv import load_dotenv                                        # 프로젝트 환경변수

BASE = __package__.rsplit(".", 1)[0]                                                                        # steam_game_recommender_postgresql
DATABASE = "postgresql"
PACKAGES = ("simple_project", "simple_project_graph")
ROOT = Path(__file__).resolve().parents[3]
QUESTIONS = ROOT / "docs" / "reports" / "simple_project" / "evaluation_questions.jsonl"                           # 개발에 쓰지 않은 평가 질문
GOLDEN = ROOT / "notebooks" / "59-8-2_steam_golden_dataset.jsonl"                                           # 골든 12문항 (저장소에 없으면 건너뜀)
OUTPUT = ROOT / "logs" / BASE / "simple_project_eval"
USAGE = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "limit": 100}                                   # 이번 실행의 OpenAI 요청 수와 토큰


def load(name: str):
    return importlib.import_module(f"{BASE}.{name}")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_jsonl(path: Path, row: dict) -> None:

    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def load_questions() -> list[dict]:
    new = [{**row, "group": "independent"} for row in read_jsonl(QUESTIONS)]
    golden = [{"id": row["sample_id"], "group": "golden", "category": row["type"], "question": row["question"],
               "gold": row["gold"], "expected_status": "ANSWERED", "reference": row["reference"]} for row in (read_jsonl(GOLDEN) if GOLDEN.exists() else [])]
    return new + golden


# ==============================================================
# OpenAI 요청 수와 토큰 세기 (RAGAS·Guardrails 내부 호출 포함)
# OpenAI SDK 는 httpx2, NeMo 는 httpx 를 쓰므로 둘의 동기·비동기 send 를 감싼다.
# 상한에 도달하면 요청을 보내기 전에 오류를 낸다.
# ==============================================================
def count_openai_calls(limit: int) -> None:
    USAGE["limit"] = limit

    def before(request) -> bool:
        if request.url.host != "api.openai.com":
            return False

        if USAGE["calls"] >= USAGE["limit"]:
            raise RuntimeError("OpenAI 호출 상한 도달")
        USAGE["calls"] += 1
        return True

    def after(response) -> None:
        try:
            usage = response.json().get("usage") or {}
        except ValueError:
            return
        USAGE["input_tokens"] += usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        USAGE["output_tokens"] += usage.get("completion_tokens") or usage.get("output_tokens") or 0

    def wrap(library) -> None:
        send, async_send = library.Client.send, library.AsyncClient.send

        def counted(client, request, *args, **kwargs):
            paid = before(request)
            response = send(client, request, *args, **kwargs)

            if paid:
                response.read()
                after(response)
            return response

        async def counted_async(client, request, *args, **kwargs):
            paid = before(request)
            response = await async_send(client, request, *args, **kwargs)

            if paid:
                await response.aread()
                after(response)
            return response

        library.Client.send, library.AsyncClient.send = counted, counted_async

    for library in (httpx, httpx2):
        wrap(library)


# 한 질문의 검색 방식별 순위 (재순위화·답변 없음). GraphRAG 는 기준 게임이 있으면 Multi-hop 순위도 남긴다.
def search_rankings(package: str, question: str, vector: list[float], game_ids: list[str]) -> dict:
    repository = load(f"{package}.game_repository").GameRepository()

    try:

        if not package.endswith("graph"):
            return load(f"{package}.game_search_service").GameSearchService(None, repository, game_ids).search(question, vector)
        service = load(f"{package}.game_graph_search_service").GameGraphSearchService(None, repository, game_ids)
        rankings = service.search(question, vector)
        linked = service.search_multihop(question, vector)

        if linked is not None:
            rankings["Graph_Multihop"] = linked
        return rankings
    finally:
        repository.close()


# ==============================================================
# 1. 검색 지표: 정답 게임이 있는 문항의 임베딩을 한 번에 만들고 패키지별 검색만 실행
# ==============================================================
def run_retrieval(run_dir: Path) -> None:
    from openai import OpenAI

    questions = [q for q in load_questions() if q["gold"]]
    config = load("simple_project.config")
    response = OpenAI(max_retries=0).embeddings.create(model=config.EMBEDDING_MODEL, dimensions=config.EMBEDDING_DIMENSION,
                                                       input=[q["question"] for q in questions])
    vectors = [item.embedding for item in response.data]
    ids = load("simple_project.golden_dataset_repository").load_search_scope_game_ids()
    evaluator = load("evaluation.evaluation_service").RetrievalEvaluator()
    rows = []

    for package in PACKAGES:

        for question, vector in zip(questions, vectors):
            started = perf_counter()
            rankings = search_rankings(package, question["question"], vector, ids)
            seconds = round(perf_counter() - started, 2)

            for method, games in rankings.items():
                ranked = [game["id"] for game in games]
                row = {"database": DATABASE, "package": package, "group": question["group"], "question_id": question["id"],
                       "category": question["category"], "method": method, "ranked": ranked, "seconds": seconds,
                       **evaluator.evaluate(ranked, question["gold"])}
                append_jsonl(run_dir / "retrieval.jsonl", row)
                rows.append(row)

    for group in ("independent", "golden"):
        selected = [{**row, "method": f"{row['package']}/{row['method']}"} for row in rows if row["group"] == group]
        print(f"== {DATABASE} {group}")

        for method, metrics in evaluator.summarize(selected).items():
            count = sum(1 for row in selected if row["method"] == method)
            print(f"  {method} (n={count}): " + ", ".join(f"{name}={value:.3f}" if isinstance(value, float) else f"{name}={value}"
                                                      for name, value in metrics.items()))
            append_jsonl(run_dir / "retrieval_summary.jsonl",
                         {"database": DATABASE, "group": group, "method": method, "n": count, **metrics})


# ==============================================================
# 2. 답변 레코드: 공개 실행 함수를 그대로 호출 (quality 단계의 입력)
# 보류·차단·오류의 answer 는 비운다. 안내 문구를 답변처럼 채점하지 않기 위해서다.
# ==============================================================
def run_answers(run_dir: Path, question_ids: list[str], packages: list[str]) -> None:
    questions = {q["id"]: q for q in load_questions()}

    for question_id in question_ids:
        question = questions[question_id]

        for package in packages:

            if package.endswith("graph"):
                function = load(f"{package}.game_graph_controller").recommend_graph_games
            else:
                function = load(f"{package}.game_controller").recommend_games
            before = dict(USAGE)
            started = perf_counter()

            try:
                result = function(question["question"])
                status, error = result["status"], None
            except Exception as failure:
                result, status, error = {}, "ERROR", type(failure).__name__
            evidence = result.get("evidence", {})
            retrieved = [{"id": game["id"], "text": "\n".join(
                [game["text"]] + [f"- {item['concept_name']}: {item['evidence_text']}" for item in evidence.get(game["id"], [])]
                + [f"- {', '.join(path['seeds'])} → {path['concept']}: {path['evidence']}" for path in game.get("paths", [])])}
                for game in result.get("ranked_games", [])]          # 답변 모델이 받은 근거와 같은 내용
            verification = result.get("verification") or {}
            row = {"sample_id": f"{question_id}:{DATABASE}:{package}", "question_id": question_id, "database": DATABASE,
                   "package": package, "group": question["group"], "category": question["category"],
                   "question": question["question"], "gold": question["gold"], "reference": question["reference"],
                   "expected_status": question["expected_status"], "status": status, "error": error,
                   "withheld_reason": result.get("withheld_reason"), "blocked_reason": result.get("blocked_reason"),
                   "answer": result.get("answer", "") if status == "ANSWERED" else "", "retrieved": retrieved,
                   "rankings": result.get("rankings", {}), "strategy": result.get("strategy"),
                   "verification": verification, "recovered": verification.get("attempts", 1) > 1,
                   "seconds": round(perf_counter() - started, 1),
                   **{key: USAGE[key] - before[key] for key in ("calls", "input_tokens", "output_tokens")}}
            append_jsonl(run_dir / "answers.jsonl", row)
            print(f"{question_id} {package}: {status} {row['withheld_reason'] or row['blocked_reason'] or ''} "
                  f"calls={row['calls']} {row['seconds']}s (누적 {USAGE['calls']})")


# ==============================================================
# 3. 답변 품질: 정상 답변(ANSWERED)이고 기준 답변이 있는 레코드만 채점
# RAGAS 4개 지표 + 기존 LLM Judge rubric + 인용 검증. 지표 하나가 끝날 때마다 저장한다.
# ==============================================================
def run_quality(run_dir: Path, records: list[dict]) -> None:
    from langchain_openai import ChatOpenAI

    service = load("evaluation.evaluation_service")
    settings = load("evaluation.config").EvaluationConfig()
    needs = {"faithfulness": ("user_input", "response", "retrieved_contexts"),
             "answer_relevancy": ("user_input", "response"),
             "context_precision": ("user_input", "reference", "retrieved_contexts"),
             "context_recall": ("user_input", "retrieved_contexts", "reference")}
    ragas = service.RagasEvaluator(metric_needs=needs, judge_model=settings.judge_model, embedding_model=settings.embedding_model)
    judge = service.LlmJudgeEvaluator(ChatOpenAI(model=settings.judge_model, reasoning_effort="none", max_retries=0, timeout=60))
    citations = service.CitationValidator()
    targets = [row for row in records if row["status"] == "ANSWERED" and row["reference"]]

    def save_metric(record, name, score) -> None:
        append_jsonl(run_dir / "ragas_metrics.jsonl", {"sample_id": record["sample_id"], "metric": name, "score": score})
        print(f"  {record['sample_id']} {name}={score:.3f} (누적 호출 {USAGE['calls']})")

    async def score_all() -> None:

        for record in targets:
            before = USAGE["calls"]
            row = {"sample_id": record["sample_id"], "question_id": record["question_id"], "database": record["database"],
                   "package": record["package"], "group": record["group"],
                   "citations": citations.validate(record["answer"], [doc["id"] for doc in record["retrieved"]])}
            row.update(await ragas.evaluate_record(record, on_metric_result=save_metric))
            row["judge"] = judge.score_rubric(record)
            row["calls"] = USAGE["calls"] - before
            append_jsonl(run_dir / "quality.jsonl", row)

    print(f"채점 대상 {len(targets)}건 (전체 {len(records)}건)")
    asyncio.run(score_all())


def main() -> None:
    parser = argparse.ArgumentParser(description="Simple Project 평가")
    parser.add_argument("stage", choices=["retrieval", "answers", "quality"])
    parser.add_argument("--questions", nargs="+", help="answers: 질문 ID 목록")
    parser.add_argument("--packages", nargs="+", default=list(PACKAGES), choices=PACKAGES)
    parser.add_argument("--records", type=Path, help="quality: answers.jsonl 경로")
    parser.add_argument("--max-calls", type=int, default=100, help="이번 실행의 OpenAI 요청 상한")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    count_openai_calls(args.max_calls)
    run_dir = OUTPUT / f"{datetime.now():%Y%m%d_%H%M%S}_{DATABASE}_{args.stage}"
    run_dir.mkdir(parents=True, exist_ok=False)                       # 기존 결과를 덮어쓰지 않는다

    try:

        if args.stage == "retrieval":
            run_retrieval(run_dir)
        elif args.stage == "answers":
            run_answers(run_dir, args.questions, args.packages)
        else:
            run_quality(run_dir, read_jsonl(args.records))
    finally:
        append_jsonl(run_dir / "usage.jsonl", {key: USAGE[key] for key in ("calls", "input_tokens", "output_tokens")})
        print(f"OpenAI 호출 {USAGE['calls']}회, 입력 {USAGE['input_tokens']} / 출력 {USAGE['output_tokens']} 토큰 -> {run_dir}")


if __name__ == "__main__":
    main()
