"""질문의 의도를 제대로 나누는지 네 패키지의 질문 분석만 같은 문항으로 잽니다.

실행 위치: 프로젝트 루트. OpenAI 를 부르므로 --execute 가 없으면 계획만 보여 줍니다.
  uv run python -m trade_compliance_assistant.evaluation.runners.intent_eval --execute --label 변경전 --save
      --group 조정용|확인용, --llm local|openai, --repeat 2

예전 버전에는 의도 항목이 없어, 그 버전이 실제로 고르는 길(업무 밖, 비교, 개념, 세율, 분류)을 의도로 바꿔 셉니다.
"""
import argparse                                                        # 실행 인자
import csv                                                             # 문항별 결과
import json                                                            # 시험 문항
import sys                                                             # 출력 인코딩
import threading                                                         # 스레드마다 DB 연결을 따로 둠
import time                                                            # 분석 시간
from collections import Counter                                        # 어디로 잘못 갔는지
from concurrent.futures import ThreadPoolExecutor                      # 문항 동시 실행
from datetime import date                                              # 결과 폴더 이름
from importlib import import_module                                    # 패키지별 모듈
from pathlib import Path                                               # 파일 경로
from statistics import median                                          # 분석 시간 중앙값

BASE = Path(__file__).resolve().parents[2]
DATA = BASE / "docs" / "05_평가" / "골든셋" / "의도분류_시험셋" / "의도분류_시험셋_v2.json"
RESULTS = BASE / "evaluation" / "results"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
TERRITORIES = {"KOR": "한국", "USA": "미국", "CHN": "중국", "VNM": "베트남", "EUU": "유럽연합", "JPN": "일본"}


# ==============================================================
# 질문 분석 결과를 의도 묶음으로. 의도 항목이 있으면 그대로, 없는 예전 버전은 실제로 가는 길로 정함
# ==============================================================
def intents_of(analysis) -> set[str]:
    if found := getattr(analysis, "intents", None):
        return set(found)
    if analysis.procedure:                                             # 절차 안내로 답함
        return {"concept"}
    if not analysis.in_scope:
        return {"other"}
    if len(getattr(analysis, "compare_targets", [])) > 1:
        return {"compare"} | ({"tariff"} if "tariff" in analysis.topics else set())
    if getattr(analysis, "question_kind", "") == "concept" and not analysis.hs_codes:
        return {"concept"}
    if not (analysis.goods.strip() or analysis.components or analysis.hs_codes):
        return {"concept"}                                             # 물품이 없으면 규정 설명으로 답함
    names: dict[str, str] = {"classification": "classify", "tariff": "tariff"}
    return {names[topic] for topic in analysis.topics if topic in names} or {"classify"}


# ==============================================================
# 물품 후보를 찾는 길로 가는지. 품목분류·관세율·비교 질문이 여기서 빠지면 후보 트리가 나오지 않음
# ==============================================================
def searches(analysis) -> bool:
    found: set[str] = intents_of(analysis)
    return bool(found & {"classify", "tariff", "compare"} and (analysis.goods.strip() or analysis.components or analysis.hs_codes))


# ==============================================================
# 한 패키지의 문항을 모두 실행
# ==============================================================
def run_package(package: str, items: list[dict], repeat: int, llm: str) -> list[dict]:
    from openai import OpenAI

    root: str = f"trade_compliance_assistant.{package}"
    provider = import_module(f"{root}.llm_provider")
    service_of = import_module(f"{root}.service.question_analysis_service").QuestionAnalysisService
    planner_of = import_module(f"{root}.service.trade_planner_service").TradePlannerService
    search_of = import_module(f"{root}.service.trade_search_service").TradeSearchService
    repository_of = import_module(f"{root}.repository.trade_repository").TradeRepository
    client, box = OpenAI(), threading.local()

    def analyze(question: str):
        """서비스와 같은 길: 질문 분석 → 불분명하면 품목표 확인 → 한 번 더. 이 단계가 없는 예전 버전은 질문 분석만."""
        if not hasattr(planner_of, "analyze"):
            return service_of(client, TERRITORIES).analyze(question)
        if not hasattr(box, "planner"):                                 # 스레드마다 DB 연결 하나
            repository = repository_of()
            repository.territories = TERRITORIES                        # 변경 전 측정과 같은 나라 목록
            box.planner = planner_of(client, search_of(client, repository))
        return box.planner.analyze(question)

    def one(item: dict) -> dict:
        provider.answer_llm.set(llm)
        started: float = time.perf_counter()
        found = analyze(item["question"])
        got: set[str] = intents_of(found)
        want: set[str] = set(item["intents"])
        return {"package": package, "id": item["id"], "group": item["group"], "category": item["category"], "question": item["question"],
                "want": "+".join(sorted(want)), "got": "+".join(sorted(got)), "ok": want <= got <= want | set(item.get("also", [])),
                "needs_search": bool(want & {"classify", "tariff", "compare"}), "searched": searches(found), "goods": found.goods, "no_intent": not getattr(found, "intents", None),
                "seconds": round(time.perf_counter() - started, 2)}

    with ThreadPoolExecutor(2 if llm == "local" else 8) as pool:       # 로컬 서버는 동시에 두 건까지
        return list(pool.map(one, [item for item in items for _ in range(repeat)]))


def rate(rows: list[dict]) -> str:
    return f"{sum(row['ok'] for row in rows)}/{len(rows)}" if rows else "-"


def main() -> None:
    parser = argparse.ArgumentParser(description="의도 분류 정확도")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--label", default="측정", help="결과 이름 (예: 변경전)")
    parser.add_argument("--group", choices=("조정용", "확인용"))
    parser.add_argument("--packages", nargs="+", choices=PACKAGES, default=list(PACKAGES))
    parser.add_argument("--llm", choices=("openai", "local"), default="openai")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    data: dict = json.loads(DATA.read_text(encoding="utf-8"))
    items: list[dict] = [item for item in data["items"] if args.group in (None, item["group"])]
    print(f"문항 {len(items)}개 × {args.repeat}번 × 패키지 {len(args.packages)}개")

    if not args.execute:
        return
    from common.query_log_config import load_project_environment

    load_project_environment()
    rows: list[dict] = [row for package in args.packages for row in run_package(package, items, args.repeat, args.llm)]
    lines: list[str] = ["| 묶음 | " + " | ".join(args.packages) + " |", "|---|" + "---|" * len(args.packages)]
    of = lambda package, keep: [row for row in rows if row["package"] == package and keep(row)]
    cuts: list[tuple] = [("**전체**", lambda row: True), *((name, lambda row, name=name: row["group"] == name) for name in ("조정용", "확인용")),
                         *((name, lambda row, name=name: row["category"] == name) for name in dict.fromkeys(item["category"] for item in items))]
    lines += [f"| {name} | " + " | ".join(rate(of(package, keep)) for package in args.packages) + " |" for name, keep in cuts]
    lost = lambda package: [row for row in of(package, lambda row: row["needs_search"]) if not row["searched"]]
    needed = lambda package: len(of(package, lambda row: row["needs_search"]))
    lines.append("| **물품을 물었는데 후보 검색이 생략됨 (적을수록 좋음)** | " + " | ".join(f"{len(lost(package))}/{needed(package)}" for package in args.packages) + " |")
    extra = lambda package: of(package, lambda row: row["want"] in ("concept", "unclear", "other"))
    lines.append("| 설명·불명확·업무 밖인데 후보를 찾음 (적을수록 좋음) | " + " | ".join(
        f"{sum(row['searched'] for row in extra(package))}/{len(extra(package))}" for package in args.packages) + " |")
    lines.append("| 질문 분석 시간 중앙값(초) | " + " | ".join(f"{median(row['seconds'] for row in of(package, lambda row: True)):.1f}" for package in args.packages) + " |")
    print("\n".join(lines))
    print("의도를 못 받은 실행 (새 버전에서는 모델 실패):", {package: len(of(package, lambda row: row["no_intent"])) for package in args.packages})

    for package in args.packages:                                      # 확인용의 틀린 문항은 보여 주지 않음
        wrong = Counter((row["question"].replace("\n", " ")[:70], row["want"], row["got"]) for row in of(package, lambda row: row["group"] == "조정용" and not row["ok"]))
        print(f"== {package}", *(f"{count}번 {name}" for name, count in wrong.items()), sep="\n  ")

    if args.save:
        folder: Path = RESULTS / f"{date.today():%Y%m%d}_의도분류_{args.label}_{args.llm}"
        folder.mkdir()                                                 # 있으면 멈춤. 덮어쓰지 않음
        with (folder / "문항별.csv").open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        (folder / "요약.md").write_text(f"# 의도 분류 정확도 ({args.label}, {args.llm})\n\n" + data["note"] + f"\n문항마다 {args.repeat}번 실행했습니다.\n\n"
                                      + "\n".join(lines) + "\n", encoding="utf-8")
        print("저장:", folder.name)


if __name__ == "__main__":
    main()
