"""simple·simple_graph 실행 결과(dict)와 골든 문항을 평가 레코드로 바꿉니다 (구현 모듈을 import 하지 않음)."""

from collections.abc import Mapping                                   # dict 처럼 읽는 입력 형식
from typing import Any                                                # 형식이 다양한 레코드 값

PIPELINES = ("simple", "simple_graph")                                # 비교 대상 파이프라인 이름


# ==============================================================
# Controller 반환값 하나와 골든 문항 하나를 평가 레코드 하나로 변환
# 입력: recommend_games() 또는 recommend_graph_games() 반환 dict, 골든 JSONL 한 줄, 파이프라인 이름
# 반환: EvaluationController.run_evaluation() 이 받는 레코드
# region GraphRAG 근거
# simple_graph 는 답변 프롬프트에 게임 본문과 개념 근거를 함께 넣는다. 본문만 평가 문맥으로 쓰면
# 개념 근거에서 온 문장이 "근거 없음"으로 채점되므로, 답변에 실제로 보여 준 개념 근거를 문서 본문에 붙인다.
# endregion
# ==============================================================
def to_record(result: Mapping[str, Any], case: Mapping[str, Any], pipeline: str) -> dict[str, Any]:
    if pipeline not in PIPELINES:
        raise ValueError(f"pipeline 은 {PIPELINES} 중 하나여야 합니다: {pipeline}")
    evidence = result.get("evidence") or {}                           # {게임 ID: [개념 근거]} (simple_graph 만)
    retrieved = []                                                    # 답변에 사용한 문서

    for game in result.get("ranked_games", []):
        text = game["text"]
        concepts = evidence.get(game["id"], [])

        if concepts:
            text += "\n[개념 근거]\n" + "\n".join(
                f"- {item['concept_name']} ({item['concept_type']}, {item['evidence_source']}): {item['evidence_text']}"
                for item in concepts
            )
        retrieved.append({"id": game["id"], "text": text})

    return {
        "sample_id": case["sample_id"],
        "type": case.get("type"),
        "pipeline": pipeline,
        "question": case["question"],
        "reference": case.get("reference", case.get("reference_answer", "")),
        "gold": list(case.get("gold", [])),
        "rankings": dict(result.get("rankings", {})),
        "retrieved": retrieved,
        "answer": result.get("answer"),                               # search_only 실행이면 None
        "reranking_skipped": result.get("reranking_skipped"),
    }
