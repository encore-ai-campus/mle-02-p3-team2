"""트리 상담 평가를 혜미 GPU 서버 LLM 만으로 실행합니다. 임베딩만 OpenAI 를 쓰고, 그 밖의 OpenAI 호출은 막습니다.

실행 위치: 프로젝트 루트. 인자는 tree_eval 과 같고 --llm·--guard·--judge 는 local 로 고정합니다.
  uv run python -m trade_compliance_assistant.evaluation.runners.tree_eval_local --version v3 --group 확인용 --execute --note "..."

모델 서버 오류나 문항 실행 오류가 나면 다음 문항으로 가지 않고 멈춥니다. 모델별 호출 수·토큰은 원본 기록 옆 *.usage.json 에 남깁니다.
"""

import json                                                            # 사용량 저장
import os                                                              # .env 값
import sys                                                             # 실행 인자
import time                                                            # 전체 시간

from common.query_log_config import load_project_environment

from . import openai_guard, tree_eval

EMBEDDING_PRICE = 0.02                                                 # text-embedding-3-small, 100만 토큰당 USD


def main() -> None:
    load_project_environment()
    os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
    openai_guard.install()
    run_case = tree_eval.run_case
    stopped: list[str] = []

    def guarded(case: dict, *args, **kwargs) -> dict:
        if stopped:
            raise SystemExit(f"중단: {stopped[0]}")
        record: dict = run_case(case, *args, **kwargs)
        problems: list[str] = openai_guard.STATS["errors"] + openai_guard.STATS["blocked"] + ([record["error"]] if record["error"] else [])
        problems += [f"채점 실패 {row['ragas_error']}" for row in record["asks"] if row.get("ragas_error")]

        if problems:
            stopped.append(f"{case['id']} {problems[:3]}")             # 이 문항 기록은 남기고 다음 문항 앞에서 멈춤
        return record

    tree_eval.run_case = guarded
    started: float = time.perf_counter()
    before = set(tree_eval.RAW.glob("*.jsonl"))

    try:
        tree_eval.main([*sys.argv[1:], "--llm", "local", "--guard", "local", "--judge", "local"])
    finally:
        stats: dict = openai_guard.STATS | {"wall_seconds": round(time.perf_counter() - started, 1), "stopped": stopped}
        tokens: int = sum(row["input_tokens"] for name, row in stats["models"].items() if name.startswith("openai|"))
        stats["openai_cost_usd"] = round(tokens * EMBEDDING_PRICE / 1_000_000, 6)

        for raw in set(tree_eval.RAW.glob("*.jsonl")) - before:
            raw.with_suffix(".usage.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
        print("사용량:", json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
