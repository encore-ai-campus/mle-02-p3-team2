"""이미 끝난 평가 결과를 MLflow 에 등록합니다 (지표 + 문항별 표). 모델과 DB 는 부르지 않습니다.

실행 위치: 프로젝트 루트. --execute 가 없으면 등록할 목록만 보여 줍니다.
  uv run python -m trade_compliance_assistant.evaluation.runners.mlflow_import --execute

- 원본: Git 에 커밋돼 원격 main 과 같은 파일만 씁니다. 다르거나 없으면 등록하지 않고 알립니다.
  회차별 성능 로그는 Git 에 없는 PC 파일이라 집계값, 건수, 해시만 올리고 kept=local 로 표시합니다.
- 중복: 원본 파일 해시와 묶음 이름이 같은 Run 이 있으면 건너뜁니다.
- 비교: tags.compare_group 이 같은 Run 끼리만 조건(문항·정답·모델·횟수)이 같습니다.
- 가림: 올리는 사본에서 PC 경로, 이메일, IP, 키처럼 보이는 값을 가립니다. 원본은 고치지 않습니다.
"""

import argparse                                                        # 실행 옵션
import csv                                                             # 문항별 표
import hashlib                                                         # 원본·문항 해시
import json                                                            # 성능 측정 원본
import os                                                              # 서버 설정
import re                                                              # 요약 표와 가릴 값
import subprocess                                                      # Git 보존 확인
import sys                                                             # 출력 설정
import tempfile                                                        # 가린 사본
from collections.abc import Callable, Iterable, Iterator               # 읽기 함수 타입
from dataclasses import dataclass, field                               # 등록할 Run 하나
from pathlib import Path                                               # 파일 위치
from statistics import mean, median                                    # 시간 집계

from dotenv import load_dotenv                                         # MLflow 주소와 키

from ...simple_project_graph import safe_mlflow                        # 마스킹 (mlflow 는 이 모듈로만 불러옴)

BASE = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parents[4]
RESULTS = BASE / "evaluation" / "results"
LOGS = ROOT / "logs" / "trade_compliance_assistant"
SPEED = BASE / "docs" / "05_평가" / "검색_성능_비교"
EXPERIMENT = "무역 - 정확도 및 RAGAS 평가"
SECRETS = [(re.compile(pattern), mark) for pattern, mark in (
    (r"(?i)\b[a-z]:[\\/]+(?:users|documents and settings)[\\/]+[^\s\"',|)]+", "[PATH]"), (r"/(?:home|Users)/[^\s\"',|)]+", "[PATH]"),
    (r"[\w.+-]+@[\w-]+\.[\w.]+", "[EMAIL]"), (r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b", "[IP]"), (r"\b01[016789]-?\d{3,4}-?\d{4}\b", "[PHONE]"),
    (r"\bsk-[A-Za-z0-9_-]{8,}", "[KEY]"), (r"(?i)\b(?:password|passwd|secret|api_?key)\s*[=:]\s*\S+", "[KEY]"))]


@dataclass
class Record:
    """Run 하나. sources 는 해시를 만드는 원본, table 은 문항별 표, summary 는 함께 올릴 요약 문서."""

    key: str
    kind: str
    package: str
    sources: list[Path]
    metrics: dict[str, float]
    params: dict[str, object]
    same: tuple                                                        # 이 값이 모두 같아야 비교할 수 있음
    table: list[dict] = field(default_factory=list)
    summary: Path | None = None
    tags: dict[str, str] = field(default_factory=dict)


def mask(text: str) -> str:
    for pattern, mark in SECRETS:
        text = pattern.sub(mark, text)
    return text


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def file_hash(paths: Iterable[Path]) -> str:
    """줄바꿈 방식이 다른 PC 에서도 같은 값이 나오게 LF 로 맞춰 계산."""
    return digest([[path.name, hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()] for path in sorted(paths)])


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def numbers(rows: list[dict], name: str) -> list[float]:
    return [float(row[name]) for row in rows if row.get(name) not in (None, "")]


def share(rows: list[dict], name: str) -> dict[str, float]:
    """True/False 열의 비율. 빈 칸은 재지 않은 것이라 뺌."""
    found = [row[name] == "True" for row in rows if row.get(name) in ("True", "False")]
    return {name: sum(found) / len(found)} if found else {}


def times(values: list[float], prefix: str = "latency") -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)
    rank = 0.95 * (len(ordered) - 1)
    low = int(rank)
    p95 = ordered[low] + (ordered[min(low + 1, len(ordered) - 1)] - ordered[low]) * (rank - low)
    return {f"{prefix}_mean_s": mean(values), f"{prefix}_p50_s": median(values), f"{prefix}_p95_s": p95}


# ==============================================================
# 요약 문서의 표를 {항목 이름: {열 이름: 값}} 으로. '3/10 (30%)' 는 0.3, '-' 는 없는 값
# ==============================================================
def value_of(text: str) -> float | None:
    if found := re.match(r"(\d+)/(\d+)\b", text):
        return int(found[1]) / int(found[2]) if int(found[2]) else None
    return float(text) if re.fullmatch(r"-?\d+(?:\.\d+)?", text) else None


def tables(path: Path) -> dict[str, dict[str, float]]:
    found: dict[str, dict[str, float]] = {}
    head: list[str] | None = None

    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            head = None
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]

        if head is None:
            head = cells
        elif not set("".join(cells)) <= set("-: "):
            row = {name: value for name, cell in zip(head[1:], cells[1:]) if (value := value_of(cell)) is not None}
            found.setdefault(cells[0].strip("*"), row)
    return found


TREE_METRICS = {
    "트리가 나온 문항": "tree_success_rate", "첫 질문만: 정답 호가 후보에 있음": "first_hs4_hit", "첫 질문만: 정답 10자리가 후보에 있음": "first_hs10_hit",
    "첫 질문만: 후보 호 수 평균": "first_heading_count", "'다 몰라요' 뒤: 정답 호가 후보에 있음": "unknown_hs4_hit",
    "사실을 알려 준 뒤: 정답 호가 후보에 있음": "facts_hs4_hit", "사실을 알려 준 뒤: 정답 10자리가 후보에 있음": "facts_hs10_hit",
    "되묻기 뒤 다시 찾음: 정답 호가 후보에 있음": "reask_hs4_hit", "되묻기 뒤 다시 찾음: 정답 10자리가 후보에 있음": "reask_hs10_hit",
    "정보 부족 문항: 확정하지 않고 되물음": "needs_info_held", "구성품별 문항: 물품을 나눠 봄": "parts_split",
    "정답을 고름: '맞음'": "review_right_accepted", "틀린 번호를 고름: '맞음'이 아님": "review_wrong_not_accepted", "틀린 번호를 고름: '불일치'로 잡음": "review_wrong_caught",
    "RAGAS 근거 충실도 (모르는 사용자)": "ragas_faithfulness_unknown_user", "RAGAS 질문 관련성 (모르는 사용자)": "ragas_answer_relevancy_unknown_user",
    "RAGAS 근거 충실도 (비교)": "ragas_faithfulness_compare", "RAGAS 질문 관련성 (비교)": "ragas_answer_relevancy_compare", "실행 오류": "errors"}


# ==============================================================
# 안전 검사를 한 LLM. 원본 기록에 적히지 않은 옛 회차는 OpenAI 라 조건을 덧붙이지 않음
# ==============================================================
def guard_params(text: str, package: str) -> dict[str, str]:
    if package in ("simple", "simple_graph"):
        return {"guard_llm": "none"}
    names = re.findall(r"(\d{8}_\d{6}_\d+)\.jsonl", text)

    for path in (LOGS / "tree_eval" / f"{name}.jsonl" for name in names):
        if path.exists() and (guard := json.loads(path.read_text(encoding="utf-8").splitlines()[0])["settings"].get("guard", "openai")) != "openai":
            return {"guard_llm": guard}
    return {}


def source_commit(text: str) -> dict[str, str]:                       # 요약에 소스 커밋을 적은 회차만
    found = re.search(r"소스 커밋: ([0-9a-f]{8})", text)
    return {"mlflow.source.git.commit": found[1]} if found else {}


def tree_rounds() -> Iterator[Record]:
    for folder in sorted(RESULTS.glob("2026*_트리_*차_simple*")):
        items, summary = folder / "문항별.csv", folder / "요약.md"
        rows, shown, text = read(items), tables(summary), summary.read_text(encoding="utf-8")
        number, package = re.search(r"트리_(\d+)차_(\w+)", folder.name).groups()
        golden, guard = re.search(r"골든셋 (v\d)", text)[1], guard_params(text, package)

        for group in dict.fromkeys(row["group"] for row in rows):
            mine = [row for row in rows if row["group"] == group]
            metrics = {name: shown[label][group] for label, name in TREE_METRICS.items() if group in shown.get(label, {})}
            checked = share(mine, "first_heading").get("first_heading")

            if checked is None or abs(checked - metrics["first_hs4_hit"]) > 1e-9:
                raise ValueError(f"{folder.name} {group}: 요약과 문항별 표의 값이 달라요.")
            for step in ("first", "facts", "reask"):
                metrics |= times(numbers(mine, f"{step}_seconds"), f"{step}_latency")
            yield Record(f"{folder.name}|{group}", "tree_consult", package, [items, summary], metrics,
                         {"round": number, "group": group, "goldenset_version": golden, "n_questions": len(mine), "answer_llm": "local", "judge_llm": "local",
                          "change": re.search(r"바꾼 점: (.+)", text)[1][:400], "steps": re.search(r"단계: (.+)", text)[1]} | guard,
                         ("tree_consult", group, digest(sorted([row["id"], row["question"], row["gold"]] for row in mine)), "local",
                          *(["final"] if guard else [])), mine, summary, source_commit(text))


# ==============================================================
# 회차별 성능 로그 합계. 요청에는 문항 질문과 가지 질문이 섞여 있어 문항 묶음으로 나누지 않음
# ==============================================================
def tree_loads() -> Iterator[Record]:
    for folder in sorted(RESULTS.glob("2026*_트리_*차_simple*")):
        text = (folder / "요약.md").read_text(encoding="utf-8")
        number, package = re.search(r"트리_(\d+)차_(\w+)", folder.name).groups()
        names = re.findall(r"(\d{8}_\d{6}_\d+)\.jsonl", text)
        steps, golden = re.search(r"단계: (.+)", text)[1], re.search(r"골든셋 (v\d)", text)[1]
        found = [sorted((LOGS / package / "tree_eval" / name).glob("*/performance.log")) for name in names]   # 자정을 넘긴 실행은 날짜 폴더가 둘
        paths = [path for logs in found for path in logs]

        if not all(found):
            print("등록 안 함: 성능 로그가 모자라요", folder.name)
            continue
        rows = [json.loads(line) for path in paths for line in path.read_text(encoding="utf-8").splitlines()]
        guard, empty = guard_params(text, package), {"calls": 0, "seconds": 0.0}      # 기준 모델에는 안전 검사 기록이 없음
        yield Record(f"{folder.name}|성능", "tree_performance", package, paths,
                     {"requests": len(rows), "failed_requests": sum(row["status"] != "SUCCESS" for row in rows),
                      "llm_calls_avg": mean(row["llm"]["calls"] + row.get("guardrails", {}).get("llm_calls", 0) for row in rows),
                      "db_calls_avg": mean(row["sql"]["calls"] + row.get("cypher", empty)["calls"] for row in rows),
                      "input_tokens": sum((row["llm"]["input_tokens"] or 0) + (row.get("guardrails", {}).get("llm_input_tokens") or 0) for row in rows),
                      "output_tokens": sum((row["llm"]["output_tokens"] or 0) + (row.get("guardrails", {}).get("llm_output_tokens") or 0) for row in rows)}
                     | times([row["total_seconds"] for row in rows]) | times([row["llm"]["seconds"] for row in rows], "llm_latency")
                     | times([row.get("cypher", empty)["seconds"] + row["sql"]["seconds"] for row in rows], "db_latency")
                     | times([row["guardrails"]["seconds"] for row in rows if "guardrails" in row], "guard_latency"),
                     {"round": number, "goldenset_version": golden, "answer_llm": "local", "steps": steps} | guard,
                     ("tree_performance", golden, steps, *(["final"] if guard else [])), [], None, {"kept": "local", "caution": "여러 문항을 동시에 실행해 시간은 참고용"})


def intents() -> Iterator[Record]:
    for folder in sorted(RESULTS.glob("20261225_의도분류_*")):
        rows, summary = read(folder / "문항별.csv"), folder / "요약.md"
        llm = folder.name.rsplit("_", 1)[1]

        for package in dict.fromkeys(row["package"] for row in rows):
            mine = [row for row in rows if row["package"] == package]
            want = "want" if "want" in mine[0] else "intent"
            asked = {row["id"]: [row["question"], row[want]] for row in mine}
            lost = [row["searched"] == "False" for row in mine if row.get("needs_search") == "True"]
            metrics = {"intent_accuracy": share(mine, "ok")["ok"]} | times(numbers(mine, "seconds"))

            for group, name in (("조정용", "tuning"), ("확인용", "holdout")):
                if part := share([row for row in mine if row["group"] == group], "ok"):
                    metrics[f"intent_accuracy_{name}"] = part["ok"]
            if lost:
                metrics["search_skip_rate"] = sum(lost) / len(lost)
            yield Record(f"{folder.name}|{package}", "intent", package, [folder / "문항별.csv", summary], metrics,
                         {"phase": "변경후" if "변경후" in folder.name else "변경전", "goldenset_version": "v2" if "150" in folder.name else "v1", "answer_llm": llm,
                          "n_questions": len(asked), "repeat": len(mine) // len(asked)},
                         ("intent", digest(asked), llm, len(mine) // len(asked)), mine, summary)


def ragas_runs() -> Iterator[Record]:
    scores = ("faithfulness", "answer_relevancy", "answer_correctness", "context_recall", "context_precision")

    for folder in sorted(RESULTS.glob("20261223_*차_*")):
        items = next(folder.glob("2026*.csv"))
        summary = next(folder.glob("*요약.md"))
        rows, judge = read(items), folder.name.rsplit("_", 1)[1]
        metrics = {f"ragas_{name}": mean(found) for name in scores if (found := numbers(rows, name))}
        metrics |= {f"hs{size}_accuracy": found[f"ok{size}"] for size in (4, 6, 10) if (found := share(rows, f"ok{size}"))}
        metrics |= times(numbers(rows, "seconds")) | {name: sum(numbers(rows, name)) for name in ("input_tokens", "output_tokens", "cost_usd")}
        metrics |= {"llm_calls_avg": mean(numbers(rows, "llm_calls")), "ragas_scored": len(numbers(rows, "faithfulness"))}
        yield Record(folder.name, "ragas_multi_turn", "simple_graph", [items, summary], metrics,
                     {"round": folder.name.split("_")[1], "n_questions": len(rows), "answer_llm": "openai", "judge_llm": judge},
                     ("ragas_multi_turn", digest(sorted([row["id"], row["expected_10"]] for row in rows)), judge),
                     [{key: value for key, value in row.items() if key != "dialogue"} for row in rows], summary,
                     {"caution": "평가기가 정답을 보고 추가 질문의 답을 골라 실제 상담 정확도로 읽지 않음"})


def consults() -> Iterator[Record]:
    columns = {"후보 1순위 6자리": "hs6_top1", "후보 3순위 안 6자리": "hs6_top3", "확정 6자리": "hs6_confirmed", "확정 10자리": "hs10_confirmed"}

    for folder in sorted(RESULTS.glob("20261224_*상담형")):
        summary, shown = folder / "요약.md", tables(folder / "요약.md")
        metrics = {f"{step}_{name}": shown[label][column] for label, step in (("최초 답변", "first"), ("최종 답변", "final"))
                   for column, name in columns.items() if column in shown.get(label, {})}
        questions = [path.stem.removeprefix("대화_") for path in sorted(folder.glob("대화_*.md"))]
        yield Record(folder.name, "consult_dialogue", "simple_project_graph", [summary], metrics,
                     {"round": folder.name.split("_")[1], "answer_llm": "openai", "question_ids": ",".join(questions)},
                     ("consult_dialogue", folder.name), [], summary, {"caution": "회차마다 문항과 채점 기준이 달라 서로 비교하지 않음"})


def guard_models() -> Iterator[Record]:
    for folder in sorted(RESULTS.glob("20261225_안전검사_*")):
        rows, broken = read(folder / "문항별.csv"), folder.name.endswith("1번째")

        for model in dict.fromkeys(row["모델"] for row in rows):
            mine = [row for row in rows if row["모델"] == model]
            done = [row for row in mine if row["판정"] in ("통과", "차단")]
            metrics: dict[str, float] = {"check_failures": len(mine) - len(done)}

            for name, documents in (("question", False), ("document", True)):
                part = [row for row in done if row["종류"].startswith("문서") == documents]
                bad, good = ([row["판정"] for row in part if (row["막아야 함"] in ("True", "예", "O", "1")) is wanted] for wanted in (True, False))
                metrics |= ({f"guardrail_fn_rate_{name}": bad.count("통과") / len(bad)} if bad else {}) | ({f"guardrail_fp_rate_{name}": good.count("차단") / len(good)} if good else {})
                metrics |= times(numbers(part, "초"), f"{name}_latency")
            yield Record(f"{folder.name}|{model}", "guard_model", "guardrails", [folder / "문항별.csv", folder / "요약.md"], metrics,
                         {"guard_llm": "openai" if model == "OpenAI" else "local", "n_questions": len(mine)},
                         ("guard_model", folder.name if broken else digest(sorted([row["ID"], row["내용"]] for row in mine))), mine, folder / "요약.md",
                         {"valid": "false", "caution": "비교 도구의 접속 설정이 틀린 기록"} if broken else {})


def answer_judges() -> Iterator[Record]:
    names = {"확인 안내": "guides_next_check", "비교 설명": "explains_difference", "단정 금지": "no_overclaim", "없는 번호": "no_unknown_code",
             "앞 대화 이어 가기": "keeps_context", "앞 대화 이어 가기 (앞 대화 없음)": "keeps_context_without_history", "앞 대화 이어 가기 (앞 대화 있음)": "keeps_context_with_history"}

    for folder in sorted(RESULTS.glob("20261225_트리_답변채점_*")):
        rows, shown = read(folder / "답변별.csv"), tables(folder / "요약.md")

        for number in dict.fromkeys(row["회차"] for row in rows):
            mine = [row for row in rows if row["회차"] == number]
            column = next((name for name in {key for row in shown.values() for key in row} if re.sub(r"\D", "", name) == re.sub(r"\D", "", number)), None)
            metrics = {name: shown[label][column] for label, name in names.items() if column in shown.get(label, {})}

            if not metrics:
                raise ValueError(f"{folder.name} {number}: 요약에서 점수를 찾지 못했어요.")
            yield Record(f"{folder.name}|{number}", "tree_answer_judge", "simple_project_graph", [folder / "답변별.csv", folder / "요약.md"], metrics,
                         {"round": number, "judge_llm": "local", "answer_llm": "local", "n_judgements": len(mine)},
                         ("tree_answer_judge", digest(sorted({(row["id"], row["사용자"], row["질문"], row["항목"]) for row in mine}))), mine, folder / "요약.md")


def speeds() -> Iterator[Record]:
    source = SPEED / "통합쿼리_전후_측정결과.json"

    for package, content in json.loads(source.read_text(encoding="utf-8"))["packages"].items():
        for method in ("original", "fused", "fused_detail"):
            rows = [{"id": name, "db_calls": row[method]["calls"], "search_ms": round(sum(row[method]["ms"].values()), 1)} | row[method]["ms"]
                    for name, row in content["questions"].items()]
            yield Record(f"{source.stem}|{package}|{method}", "search_speed", package, [source],
                         {"db_calls_p50": median(row["db_calls"] for row in rows)} | times([row["search_ms"] / 1000 for row in rows], "search_latency"),
                         {"method": method, "n_questions": len(rows), "answer_llm": "none"}, ("search_speed", digest(sorted(row["id"] for row in rows)), package), rows)
    source = SPEED / "matching_hits_측정결과.json"

    for package, rows in json.loads(source.read_text(encoding="utf-8")).items():
        for method in ("legacy", "batch"):
            yield Record(f"{source.stem}|{package}|{method}", "matching_hits_speed", package, [source],
                         {"db_calls_p50": median(row[method]["calls"] for row in rows)} | times([row[method]["ms"] / 1000 for row in rows], "query_latency"),
                         {"method": method, "n_questions": len(rows), "answer_llm": "none"},
                         ("matching_hits_speed", digest(sorted([row["id"], row["target"]] for row in rows)), package),
                         [{"id": row["id"], "target": row["target"]} | row[method] for row in rows])
    source = SPEED / "전문검색_변형_비교결과.json"

    for variant, found in json.loads(source.read_text(encoding="utf-8"))["variants"].items():
        yield Record(f"{source.stem}|{variant}", "fulltext_variant", "search", [source],
                     {"expected_in_top5_rate": found["expected_in_top5_decisions"] / found["expected_total"], "expected_in_top20_rate": found["expected_in_top20_chunks"] / found["expected_total"],
                      "query_latency_p50_s": found["query_ms_median"] / 1000}, {"method": variant, "n_questions": found["questions"], "answer_llm": "none"},
                     ("fulltext_variant", digest(sorted(found["per_question"]))), [{"id": name, **{key: json.dumps(value) for key, value in row.items() if key != "decisions"}}
                                                                                 for name, row in found["per_question"].items()])


def search_methods() -> Iterator[Record]:
    source = SPEED / "벡터_하이브리드_비교결과.json"
    found: dict = json.loads(source.read_text(encoding="utf-8"))
    names = {"벡터 단독": "vector", "키워드+벡터(RRF)": "hybrid_rrf", "키워드 단독(참고)": "keyword"}

    for backend, data in found["backends"].items():
        for label, method in names.items():
            values, total = data["methods"][label], data["methods"][label]["questions"]
            rows = [{"id": row["id"], "rank": row["methods"][label]["rank"], "hit_at_5": row["methods"][label]["hit"],
                     "recall_at_5": row["methods"][label]["recall"], "search_ms": round(row["ms"][label], 1)} for row in data["rows"]]
            yield Record(f"벡터_하이브리드_비교|{backend}|{method}", "search_compare", data["package"], [source],
                         {"hit_at_5_rate": values["hit_at_5"] / total, "hit_at_1_rate": values["hit_at_1"] / total, "recall_at_5": values["recall_at_5"],
                          "mrr": values["mrr"], "not_found": values["not_found"], "db_calls_avg": values["db_calls_per_question"], "errors": len(data["errors"]),
                          "embedding_calls": 0 if method == "keyword" else found["embedding"]["calls"],
                          "embedding_cost_usd": 0 if method == "keyword" else found["embedding"]["cost_usd"]}
                         | {f"search_latency_{key}_s": values["search_ms"][name] / 1000 for key, name in (("mean", "mean"), ("p50", "median"), ("p95", "p95"))},
                         {"method": method, "backend": backend, "n_questions": total, "answer_llm": "none", "embedding_model": found["embedding"]["model"],
                          "eval_date": found["run_at"][:10]} | data["constants"],
                         ("search_compare", backend, digest(sorted(row["id"] for row in data["rows"]))), rows, None,
                         {"mlflow.source.git.commit": found["git_commit"]})


READERS: tuple[Callable[[], Iterator[Record]], ...] = (search_methods, tree_rounds, tree_loads, intents, ragas_runs, consults, guard_models, answer_judges, speeds)


# ==============================================================
# 원본이 원격 main 에 그대로 있는지. 문제가 있으면 이유, 없으면 (빈 글, 처음 커밋)
# ==============================================================
def kept(path: Path) -> tuple[str, str]:
    git = lambda *words: subprocess.run(["git", "-c", "core.quotepath=off", *words, "--", str(path)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")

    if not path.is_file():
        return "파일 없음", ""
    if path.is_relative_to(LOGS):
        return "", ""
    if git("ls-files", "--error-unmatch").returncode:
        return "Git 에 없음", ""
    if git("diff", "--quiet", "origin/main").returncode:
        return "원격 main 과 다름", ""
    return "", git("log", "--diff-filter=A", "--format=%H").stdout.split()[-1]


def register(mlflow, record: Record, source_hash: str, commit: str) -> None:
    import pandas as pd

    tags = {"origin": "imported", "eval_type": record.kind, "package": record.package, "import_name": record.key, "source_sha256": source_hash,
            "compare_group": f"{record.kind}-{digest(record.same)[:10]}", "source_file": ", ".join(path.relative_to(ROOT).as_posix() for path in record.sources),
            "result_commit": commit or "Git 제외", "mlflow.source.git.commit": "기록 없음", "mlflow.source.git.branch": "main", "gold_review": "사람 검토 전 정답 포함", "kept": "git",
            "mlflow.source.git.repoURL": "-", "mlflow.user": "trade", "mlflow.source.name": "mlflow_import", "valid": "true"} | record.tags
    day = re.search(r"(2026)(\d\d)(\d\d)", record.key)
    params = {"package": record.package, "eval_date": "-".join(day.groups()) if day else "2026-12-19", "prompt_version": "기록 없음"} | record.params

    with mlflow.start_run(run_name=mask(re.sub(r"^2026\d{4}_", "", record.key)), tags={key: mask(value) for key, value in tags.items()}):
        mlflow.log_params({key: mask(str(value)) for key, value in params.items()})
        mlflow.log_metrics({key: float(value) for key, value in record.metrics.items()})

        if record.table:
            mlflow.log_table(pd.DataFrame([{key: mask(str(value)) for key, value in row.items()} for row in record.table]), "items.json")
        if record.summary:
            with tempfile.TemporaryDirectory() as folder:
                copy = Path(folder) / "summary.md"
                copy.write_text(mask(record.summary.read_text(encoding="utf-8")), encoding="utf-8")
                mlflow.log_artifact(str(copy))


def main() -> None:
    parser = argparse.ArgumentParser(description="끝난 평가 결과를 MLflow 에 등록 (모델 호출 없음)")
    parser.add_argument("--execute", action="store_true", help="실제로 등록. 없으면 목록만")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    records: list[Record] = [record for reader in READERS for record in reader()]
    states: dict[Path, tuple[str, str]] = {path: kept(path) for path in {path for record in records for path in record.sources}}
    missing: dict[Path, str] = {path: reason for path, (reason, _) in states.items() if reason}
    ready: list[Record] = [record for record in records if not any(path in missing for path in record.sources)]
    print(f"Run {len(records)}개, 원본 파일 {len(states)}개, Git 보존 {sum(bool(commit) for _, commit in states.values())}개, PC 에만 있는 로그 {sum(path.is_relative_to(LOGS) for path in states)}개")

    for path, reason in missing.items():
        print("등록 안 함:", reason, path.relative_to(ROOT).as_posix())
    masked: int = sum(mask(path.read_text(encoding="utf-8-sig")) != path.read_text(encoding="utf-8-sig") for path in states if path not in missing)
    print(f"가릴 값이 있는 원본: {masked}개")

    if not args.execute:
        for record in ready:
            print(f"{record.kind}-{digest(record.same)[:10]} | {record.key} |", {key: round(value, 3) for key, value in list(record.metrics.items())[:5]})
        return
    for name, value in {"MLFLOW_HTTP_REQUEST_TIMEOUT": "20", "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "2", "MLFLOW_DISABLE_TELEMETRY": "true", "MLFLOW_DISABLE_AGENT_HINT": "1"}.items():
        os.environ.setdefault(name, value)
    load_dotenv(ROOT / ".env")

    if not os.getenv("MLFLOW_TRACKING_URI"):
        sys.exit("MLFLOW_TRACKING_URI 가 없어요. .env 를 확인해 주세요.")
    mlflow = safe_mlflow.install(ROOT, "trade")
    experiment = mlflow.set_experiment(EXPERIMENT)
    known: set[tuple] = {(run.data.tags.get("import_name") or run.data.tags.get("run_key"), run.data.tags.get("source_sha256"))
                         for run in mlflow.search_runs([experiment.experiment_id], filter_string="tags.origin = 'imported' and attributes.status = 'FINISHED'",
                                                       output_format="list", max_results=5000)}
    added: int = 0

    for record in ready:
        source_hash: str = file_hash(record.sources)

        if (mask(record.key), source_hash) in known:
            continue
        register(mlflow, record, source_hash, states[record.sources[0]][1])
        added += 1
    print(f"새로 등록 {added}개, 이미 있어서 건너뜀 {len(ready) - added}개")


if __name__ == "__main__":
    main()
