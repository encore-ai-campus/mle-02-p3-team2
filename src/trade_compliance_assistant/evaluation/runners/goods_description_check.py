"""고른 번호의 조건을 담은 물품 설명 확인: 실제 품명 계층(DB 읽기)과 실제 모델로 설명을 쓰고 규칙으로 검사합니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.evaluation.runners.goods_description_check
      -> 미리보기 (기본): 물품과 고른 번호의 조건만 출력하고 모델을 부르지 않음
  ... goods_description_check --execute [--llm local|openai] [--package simple_project_graph]
      -> 물품마다 모델을 한 번 부르고, 결과를 logs/ 와 MLflow(무역 - 자동화 및 회귀 시험)에 남김. openai 는 유료

검토 판정(맞음·확인 필요·불일치)은 부르지 않고 '확인 필요'로 둡니다. 물품 문장은 사람이 짧게 쓴 시험용이며 정답이 아닙니다.
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path

from dotenv import load_dotenv

ROOT = next(folder for folder in Path(__file__).resolve().parents if (folder / "pyproject.toml").exists())
BASE = __package__.rsplit(".evaluation", 1)[0]
EXPERIMENT = "무역 - 자동화 및 회귀 시험"

# (물품, 고른 번호, 사용자가 한 말, 충돌해야 하는지, 설명에 꼭 있어야 할 말, 있으면 안 되는 말)
CASES: list[tuple[str, str, str, bool, list[str], list[str]]] = [
    ("과자", "1806321000", "과자", False, ["코코아", "채우지 않은", "초콜릿"], ["%", "g", "우유"]),
    ("과자", "1806311000", "과자", False, ["코코아", "채운", "초콜릿"], ["채우지 않은"]),
    ("과자", "1905901040", "과자", False, ["비스킷", "과자"], ["초콜릿"]),
    ("텀블러", "9617001000", "텀블러", False, ["진공"], ["스테인리스", "유리"]),
    ("텀블러", "7323930000", "텀블러를 수입해요. 커피를 담아 마셔요. 500ml예요", False, ["스테인리스", "커피", "500ml"], ["진공"]),
    ("도자기 밥그릇", "6911102000", "도자기로 만든 1인용 밥그릇이에요. 지름은 12cm이고 유약을 발라 구웠어요", False, ["자기", "12cm", "유약"], ["도자제의"]),
    ("그릇", "6911109000", "그릇", False, ["자기", "식탁"], ["기타"]),
    ("가구", "9403501000", "가구", False, ["목", "침실", "침대"], ["금속"]),
    ("책상", "9403301000", "사무실에서 쓰는 책상이에요. 높이는 75cm예요", False, ["책상", "75cm", "사무실"], ["금속"]),
    ("옷", "6109101000", "옷", False, ["면", "티셔츠"], ["%", "직조"]),
    ("반팔 티셔츠", "6109903010", "폴리에스터 100% 반팔 티셔츠예요", False, ["인조섬유", "티셔츠", "100%"], ["면으로"]),
    ("가방", "4202212000", "가방", False, ["콤퍼지션 레더"], ["뱀"]),
    ("화장품", "3304101000", "화장품", False, ["립스틱"], ["색소"]),
    ("도마", "4419110000", "부엌에서 쓰는 도마예요", False, ["목", "도마"], ["열대산"]),
    ("탈취제", "3307490000", "방에 뿌리는 냄새 제거제예요", False, ["실내"], ["기타"]),
    ("프라이팬", "7323910000", "프라이팬", False, ["주철", "아닌"], ["법랑제의 것임"]),
    ("티셔츠", "6109101000", "양모 100%로 짠 티셔츠예요", True, ["양모"], ["면으로"]),
    ("초콜릿", "1806321000", "안에 땅콩 크림을 채운 초콜릿이에요", True, ["땅콩 크림"], ["채우지 않은"]),
    ("식탁", "9403401000", "다리와 상판이 모두 철로 된 식탁이에요. 나무는 안 들어가요", True, ["철"], ["목제", "목재"]),
]


def load_trees(package: str) -> list[dict]:
    tree_service = import_module(f"{BASE}.{package}.service.trade_candidate_tree_service")
    repository = import_module(f"{BASE}.{package}.repository.trade_repository").TradeRepository()
    headings: list[str] = list(dict.fromkeys(row[1][:4] for row in CASES))

    try:
        policy = repository.load_policy()
        names: dict[str, str] = {row["hs_code"][:4]: " ".join((row["heading_name_ko"] or row["name_ko"] or "").split())
                                 for row in repository.load_hs_headings(policy)}
        sixes: dict[str, list[dict]] = repository.heading_sixes(policy, headings)
        nationals: dict[str, list[dict]] = repository.national_codes(policy, [row["code"] for rows in sixes.values() for row in rows])
    finally:
        repository.close()
    return [{"nodes": tree_service.build_nodes({"I1": [row[1][:4]]}, names, sixes, nationals)} for row in CASES]


def check(package: str, llm: str, case: tuple, tree: dict) -> dict:
    tree_service = import_module(f"{BASE}.{package}.service.trade_candidate_tree_service")
    goods = import_module(f"{BASE}.{package}.service.goods_description_service")
    import_module(f"{BASE}.{package}.llm_provider").answer_llm.set(llm)
    name, code, said, clash, wanted, banned = case
    before: dict = {"items": [{"item_id": "I1", "name": name}], "tree": tree}
    review: list[dict] = [{"item_id": "I1", "code": code, "verdict": "확인 필요", "reason": "", "quote": "", "fact": "", "alternatives": []}]
    client = None if llm == "local" else import_module(f"{BASE}.{package}.llm_provider").create_openai_client()
    row: dict = tree_service.with_details(client, before, said, review, tree_service.description_reference(before, {"I1": code}))[0]
    text: str = goods.description_text(row["description"])
    plain, _ = goods.said_clauses(said)
    allowed: str = "\n".join([name, said, plain, goods.CLASS_WRITING, *(line["name"] for line in tree_service.chosen_conditions(tree, "I1", code)), "품명"])
    return {"item": name, "code": code, "said": said, "text": text, "first": row["description"][0]["by"], "conflicts": row["conflicts"], "covers": row["covers"], "asks": row["asks"],
            "conflict_right": bool(row["conflicts"]) == clash, "missing": [word for word in wanted if word not in text],
            "banned": [word for word in banned if word in text], "unknown_words": goods.strange_words(text, allowed)}


def main() -> None:
    parser = argparse.ArgumentParser(description="고른 번호의 조건을 담은 물품 설명 확인")
    parser.add_argument("--execute", action="store_true", help="모델을 부르고 결과를 남김")
    parser.add_argument("--llm", choices=("local", "openai"), default="local")
    parser.add_argument("--package", default="simple_project_graph")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv(ROOT / ".env")
    trees: list[dict] = load_trees(args.package)

    if not args.execute:
        tree_service = import_module(f"{BASE}.{args.package}.service.trade_candidate_tree_service")

        for case, tree in zip(CASES, trees):
            print(case[0], case[1], " > ".join(row["text"] for row in tree_service.chosen_conditions(tree, "I1", case[1])))
        return
    with ThreadPoolExecutor(4) as pool:
        rows: list[dict] = list(pool.map(lambda pair: check(args.package, args.llm, *pair), zip(CASES, trees)))

    for row in rows:
        passed: bool = row["conflict_right"] and not (row["missing"] or row["banned"] or row["unknown_words"])
        row["passed"] = passed
        print(f"[{'통과' if passed else '확인'}] {row['item']} {row['code']} ({row['said']})\n    {row['first']}: {row['text']}")
        print("    확인 질문:", " / ".join(row["asks"]) or "없음")

        if not passed or row["conflicts"]:
            print("   ", {key: row[key] for key in ("conflicts", "missing", "banned", "unknown_words")})
    metrics: dict[str, float] = {"items": len(rows), "passed": sum(row["passed"] for row in rows), "model_sentence": sum(row["first"] == "class" for row in rows),
                                 "path_sentence": sum(row["first"] == "path" for row in rows), "conflict_right": sum(row["conflict_right"] for row in rows),
                                 "unknown_word_items": sum(bool(row["unknown_words"]) for row in rows)}
    print(metrics)
    stamp: str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    folder: Path = ROOT / "logs" / "trade_compliance_assistant" / "goods_description"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stamp}_{args.package}_{args.llm}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    record(args, metrics, rows, stamp)


# ==============================================================
# MLflow 에 회차 하나를 남김. 주소가 없거나 연결하지 못하면 알리기만 함
# ==============================================================
def record(args: argparse.Namespace, metrics: dict[str, float], rows: list[dict], stamp: str) -> None:
    if not os.getenv("MLFLOW_TRACKING_URI"):
        return
    for name, value in {"MLFLOW_HTTP_REQUEST_TIMEOUT": "20", "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "2", "MLFLOW_DISABLE_TELEMETRY": "true", "MLFLOW_DISABLE_AGENT_HINT": "1"}.items():
        os.environ.setdefault(name, value)
    try:
        import pandas as pd
        mlflow = import_module(f"{BASE}.{args.package}.safe_mlflow").install(ROOT, "trade")
        mlflow.set_experiment(EXPERIMENT)
        commit: str = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()

        with mlflow.start_run(run_name=f"물품설명_{stamp}", tags={"mlflow.user": "trade", "mlflow.source.git.repoURL": "-", "mlflow.source.name": "goods_description_check",
                                                               "eval_type": "goods_description"}):
            mlflow.log_params({"package": args.package, "llm": args.llm, "git_commit": commit})
            mlflow.log_metrics(metrics)
            mlflow.log_table(pd.DataFrame([{key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value for key, value in row.items()}
                                           for row in rows]), "goods_description.json")
        print("MLflow 기록함")
    except Exception as error:
        print("MLflow 기록 못함:", type(error).__name__)


if __name__ == "__main__":
    main()
