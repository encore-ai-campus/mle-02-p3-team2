"""검색 점수, RAGAS, LLM Judge, 인용 및 DeepEval case 함수입니다."""

import re                                                                                                  # 답변의 숫자 표현과 [ID] 인용을 찾는 정규식
from collections.abc import Mapping                                                                        # dict 처럼 읽을 수 있는 입력 형식
from pathlib import Path                                                                                   # 실행 폴더와 산출물 파일 경로
from typing import Any                                                                                     # 모델 객체·평가 값처럼 형식이 다양한 값

import json                                                                                                # 평가 결과를 JSONL 한 줄로 직렬화

from .evaluation_service import _extract_message_text as extract_message_text                              # LLM 응답 -> 문자열 변환 함수 재사용


# ==============================================================
# 실행 폴더, 파일명, 결과 dict 를 받아 JSONL 한 줄을 이어 쓰고 파일 경로를 반환
# ==============================================================
def append_jsonl(run_directory: Path, filename: str, record: dict[str, Any]) -> Path:
    """이관된 평가 결과를 실행 폴더에 누적합니다."""

    # 빈 이름이나 폴더가 섞인 이름은 실행 폴더 밖에 쓸 수 있으므로 거부한다.
    if not filename or Path(filename).name != filename:
        raise ValueError("산출물 파일명에 경로를 넣을 수 없습니다.")

    path = run_directory / filename                                                                        # 실행 폴더 안의 산출물 파일

    # 파일이 있으면 뒤에 이어 쓰고("a"), 없으면 새로 만든다("x"). 기존 줄은 덮어쓰지 않는다.
    with path.open("a" if path.exists() else "x", encoding="utf-8", newline="") as file:

        # 한글은 그대로 저장하고, JSON 이 모르는 값은 문자열로 바꾼다. NaN·무한대가 있으면 오류가 난다.
        file.write(json.dumps(record, ensure_ascii=False, default=str, allow_nan=False) + "\n")

    return path                                                                                            # 저장한 파일 경로


# --------------------------------------------------------------
# RAGAS 지표별로 metric.ascore() 에 넘길 입력 이름
#   user_input: 사용자 질문, response: RAG 답변
#   retrieved_contexts: 검색 문서 본문 목록, reference: 기준 정답
# --------------------------------------------------------------
RAGAS_NEEDS = {
    "answer_relevancy": ("user_input", "response"),                                                        # 답변이 질문에 맞게 대응하는가
    "faithfulness": ("user_input", "response", "retrieved_contexts"),                                      # 답변 내용이 검색 문맥으로 뒷받침되는가
    "answer_correctness": ("user_input", "response", "reference"),                                         # 답변이 기준 정답과 일치하는가
    "context_recall": ("user_input", "retrieved_contexts", "reference"),                                   # 기준 정답에 필요한 내용을 검색해 왔는가
}

# LLM Judge Rubric: 정확성·관련성·충실성·완전성을 각각 1~5점으로 채점하게 하는 평가 지침
STEAM_RUBRIC = """Steam 게임 추천 답변을 평가하라. 각 항목을 독립적으로 1~5점으로 평가하고 구체적인 근거를 작성하라.
정확성: 답변 사실과 검색 자료가 맞는가. 관련성: 추천이 질문의 장르·분위기·요구에 맞는가.
충실성: 답변 정보가 검색 자료에 뒷받침되는가. 완전성: 답변이 다시 질문에 답하고 핵심을 다루는가.
5 완전히 만족, 4 대부분 만족, 3 일부 만족/중요 누락, 2 대부분 불만족/중요 오류, 1 전반적으로 잘못됨.
자료에 없음 문항은 확인할 수 없다고 정확히 답하면 높은 점수를 줄 수 있다."""

# Pairwise 평가: 두 답변의 우열을 Rubric 과 같은 네 관점으로 비교하게 하는 판정 기준
PAIRWISE_CRITERIA = (
    "정확성, 관련성, 검색 근거에 대한 충실성, 질문 요구사항에 대한 완전성을 비교하라. "
    "차이가 없거나 전체적으로 판단하기 어려우면 tie를 선택하라."
)

# --------------------------------------------------------------
# Rubric 채점 결과의 구조화 출력 스키마 (JSON Schema)
# 항목마다 판단 근거(reason_*)와 점수를 따로 받는다.
# 점수는 1~5 정수이며 required 의 여덟 필드를 모두 받아야 한다.
# --------------------------------------------------------------
RUBRIC_SCHEMA = {
    "title": "SteamRubricScore",                                                                           # 구조화 출력의 이름
    "description": "Steam 게임 답변의 네 평가 항목과 근거",                                                             # 모델에 전달되는 스키마 설명
    "type": "object",
    "properties": {
        "reason_accuracy": {"type": "string"},                                                             # 정확성 점수의 근거
        "reason_relevance": {"type": "string"},                                                            # 관련성 점수의 근거
        "reason_faithfulness": {"type": "string"},                                                         # 충실성 점수의 근거
        "reason_completeness": {"type": "string"},                                                         # 완전성 점수의 근거
        "accuracy": {"type": "integer", "minimum": 1, "maximum": 5},                                       # 정확성 점수
        "relevance": {"type": "integer", "minimum": 1, "maximum": 5},                                      # 관련성 점수
        "faithfulness": {"type": "integer", "minimum": 1, "maximum": 5},                                   # 충실성 점수
        "completeness": {"type": "integer", "minimum": 1, "maximum": 5},                                   # 완전성 점수
    },
    "required": [
        "reason_accuracy", "reason_relevance", "reason_faithfulness",
        "reason_completeness", "accuracy", "relevance", "faithfulness", "completeness",
    ],
    "additionalProperties": False,                                                                         # 정의하지 않은 필드는 허용하지 않음
}

# --------------------------------------------------------------
# Pairwise 비교 결과의 구조화 출력 스키마 (JSON Schema)
# winner 는 "1"(첫 번째 위치의 답변), "2"(두 번째 위치), "tie" 중 하나이고
# reason 에는 그렇게 판정한 이유를 받는다.
# --------------------------------------------------------------
PAIRWISE_SCHEMA = {
    "title": "PairwisePick",                                                                               # 구조화 출력의 이름
    "description": "두 답변의 비교 결과",                                                                          # 모델에 전달되는 스키마 설명
    "type": "object",
    "properties": {
        "reason": {"type": "string"},                                                                      # 판정 근거
        "winner": {"type": "string", "enum": ["1", "2", "tie"]},                                           # 위치 번호 또는 동점
    },
    "required": ["reason", "winner"],
    "additionalProperties": False,                                                                         # 정의하지 않은 필드는 허용하지 않음
}


# ==============================================================
# 검색 순위의 문서 ID 목록과 정답 ID 목록을 받아 한 문항의 검색 지표 dict 를 반환
#   hit_rate: 정답이 순위에 하나라도 있으면 1.0, 없으면 0.0
#   mrr: 1 / (정답이 처음 나온 순위), 정답이 없으면 0.0
# region Recall 계산식
#   recall@k: 상위 k 개 안의 정답 수 / 전체 정답 수 (k = 1, 3, 5, 10)
# endregion
# ==============================================================
def evaluate_retrieval(ranked_ids: list[str], gold_ids: list[str]) -> dict[str, float | None]:
    """Hit Rate, MRR, Recall@1/3/5/10 을 계산하며 정답이 없으면 모두 None 입니다."""
    gold_set = set(str(value) for value in gold_ids)                                                       # 정답 문서 ID 집합 (문자열로 통일, 중복 제거)
    normalized_ids = [str(value) for value in ranked_ids]                                                  # 검색 순서를 유지한 문서 ID 목록
    relevant_ranks: list[int] = []                                                                         # 정답 문서가 나온 순위들 (1부터)

    if not gold_set:                                                                                       # 평가 불가: 0점과 구분
        return dict.fromkeys(("hit_rate", "mrr", "recall@1", "recall@3", "recall@5", "recall@10"))

    # ---------- 1. 검색 순위에서 정답 문서의 위치 수집 ----------
    for rank, document_id in enumerate(normalized_ids, start=1):                                           # 1위부터 순위와 문서 ID 를 확인

        if document_id in gold_set:                                                                        # 이 순위의 문서가 정답인 경우
            relevant_ranks.append(rank)                                                                    # 정답 순위 기록

    # ---------- 2. Hit Rate 와 MRR ----------
    metrics = {
        "hit_rate": float(bool(relevant_ranks)),                                                           # 정답 순위가 하나라도 있으면 1.0
        "mrr": 1.0 / min(relevant_ranks) if relevant_ranks else 0.0,                                       # 가장 높은 정답 순위의 역수 (1위 1.0, 2위 0.5)
    }

    # ---------- 3. Recall@k ----------
    for cutoff in (1, 3, 5, 10):                                                                           # 상위 몇 개까지 볼지 정하는 k
        found = len(set(normalized_ids[:cutoff]) & gold_set)                                               # 상위 k 개와 정답 집합의 교집합 크기

        metrics[f"recall@{cutoff}"] = found / len(gold_set)

    return metrics                                                                                         # 지표 이름 -> 값


# ==============================================================
# 문항별 검색 지표 행 목록을 받아 검색 방식별 평균 dict 를 반환
#   입력: [{"method": 방식 이름, "hit_rate": ..., "mrr": ..., "recall@1": ...}, ...]
#   반환: {방식 이름: {지표 이름: 평균}}
# ==============================================================
def summarize_retrieval(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """문항별 검색 지표의 평균을 검색 방식별로 계산합니다."""
    grouped: dict[str, list[dict[str, Any]]] = {}                                                          # 검색 방식 -> 그 방식의 문항별 행

    for row in rows:                                                                                       # 모든 문항·방식의 지표 행
        grouped.setdefault(str(row["method"]), []).append(row)                                             # 방식별 목록이 없으면 만들고 행 추가

    metric_names = ("hit_rate", "mrr", "recall@1", "recall@3", "recall@5", "recall@10")                    # 평균을 낼 지표
    summary: dict[str, dict[str, float]] = {}                                                              # 검색 방식별 평균 결과

    for method, method_rows in grouped.items():                                                            # 검색 방식 하나씩 평균 계산
        evaluated = sum(row.get("hit_rate") is not None for row in method_rows)                            # 평균에 포함한 문항 수
        summary[method] = {"evaluated": evaluated, "not_evaluable": len(method_rows) - evaluated}

        for metric_name in metric_names:                                                                   # 지표 하나씩 평균 계산

            # 평가 불가(None) 행은 평균에서 제외한다.
            values = [float(row[metric_name]) for row in method_rows if row.get(metric_name) is not None]

            if values:                                                                                     # 계산할 값이 있는 지표만 결과에 추가
                summary[method][metric_name] = sum(values) / len(values)                                   # 문항 평균

    return summary                                                                                         # 방식별 지표 평균


# ==============================================================
# 답변 레코드 목록을 RAGAS 네 지표로 채점해 문항별 결과 목록을 반환
#   입력: 평가 레코드, 산출물 실행 폴더, 모델 이름 설정(judge_model, embedding_model)
#   반환: [{"no", "type", 지표 이름: 점수, "hit"}, ...]
# region 레코드 형식과 부수 효과
# 레코드 필드: sample_id, question, answer, retrieved([{"id", "text"}]),
#   reference 또는 reference_answer, type 또는 question_type, gold
# 부수 효과: 지표 하나가 끝날 때마다 ragas_metric_results.jsonl 에,
#   문항이 끝날 때마다 ragas_evaluation.jsonl 에 한 줄씩 저장한다.
# 비용: 실제 OpenAI API 를 호출한다 (문항 x 지표 순서대로 실행).
# endregion
# ==============================================================
async def evaluate_ragas(
    records: list[dict[str, Any]], run_directory: Path, settings: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """AsyncOpenAI 로 metric별 결과를 저장합니다."""

    # 평가를 실제로 실행할 때만 RAGAS 와 OpenAI 라이브러리를 불러온다.
    from openai import AsyncOpenAI                                                                         # 비동기 OpenAI client
    from ragas.embeddings.base import embedding_factory                                                    # RAGAS 용 임베딩 생성기
    from ragas.llms import llm_factory                                                                     # RAGAS 용 채점 LLM 생성기
    from ragas.metrics.collections import (
        AnswerCorrectness,                                                                                 # 답변과 기준 정답의 일치도
        AnswerRelevancy,                                                                                   # 답변의 질문 관련성
        ContextRecall,                                                                                     # 기준 정답에 필요한 내용의 검색 재현율
        Faithfulness,                                                                                      # 답변의 검색 문맥 근거성
    )

    client = AsyncOpenAI(max_retries=0)                                                                    # 자동 재시도를 끈 API client (키는 환경 변수)

    try:

        # ---------- 1. 채점 모델, 임베딩, 지표 객체 구성 ----------
        judge = llm_factory(                                                                               # 지표가 판단에 사용할 채팅 모델
            str(settings["judge_model"]),                                                                  # 모델 이름
            client=client,
            max_tokens=4096,                                                                               # 채점 응답의 최대 토큰
            max_retries=0,                                                                                 # 실패 시 재호출하지 않음
        )
        embeddings = embedding_factory(                                                                    # 유사도 계산이 필요한 지표용 임베딩
            "openai", model=str(settings["embedding_model"]), client=client
        )
        metrics = {                                                                                        # 지표 이름 -> 지표 객체 (실행 순서)
            "answer_relevancy": AnswerRelevancy(llm=judge, embeddings=embeddings),
            "faithfulness": Faithfulness(llm=judge),
            "answer_correctness": AnswerCorrectness(llm=judge, embeddings=embeddings),
            "context_recall": ContextRecall(llm=judge),
        }

        results: list[dict[str, Any]] = []                                                                 # 문항별 평가 결과

        for record in records:                                                                             # 문항을 입력 순서대로 채점

            # ---------- 2. 레코드를 RAGAS 입력 이름에 맞게 구성 ----------
            values = {
                "user_input": str(record["question"]),                                                     # 사용자 질문
                "response": str(record["answer"]),                                                         # 평가 대상 RAG 답변

                # 기준 정답은 reference 를 우선 읽고, 없으면 reference_answer, 둘 다 없으면 빈 문자열
                "reference": str(record.get("reference", record.get("reference_answer", ""))),
                "retrieved_contexts": [str(doc["text"]) for doc in record["retrieved"]],                   # 검색 문서 본문 목록
            }
            result: dict[str, Any] = {                                                                     # 문항 식별 정보부터 담는 결과 행
                "no": record["sample_id"],                                                                 # 문항 ID
                "type": record.get("type", record.get("question_type")),                                   # 문항 유형
            }

            # ---------- 3. 지표별 점수 계산과 중간 저장 ----------
            for metric_name, metric in metrics.items():                                                    # 지표를 하나씩 순서대로 실행
                needed_values: dict[str, Any] = {}                                                         # 이 지표에 필요한 입력만 담음

                if not all(values[key] for key in RAGAS_NEEDS[metric_name]):                               # 필요한 입력이 비면 호출하지 않음
                    result[metric_name] = None
                    continue

                for key in RAGAS_NEEDS[metric_name]:                                                       # 지표가 요구하는 입력 이름
                    needed_values[key] = values[key]                                                       # 해당 입력 값 선택

                # **needed_values 로 입력 이름을 키워드 인자로 펼쳐 전달하고 채점 완료를 기다린다.
                score = await metric.ascore(**needed_values)
                result[metric_name] = score.value                                                          # 지표 점수를 결과 행에 기록
                append_jsonl(                                                                              # 중간에 실패해도 완료한 지표는 남도록 즉시 저장
                    run_directory,
                    "ragas_metric_results.jsonl",
                    {
                        "sample_id": record["sample_id"],
                        "metric": metric_name,
                        "score": score.value,
                    },
                )

            # ---------- 4. 검색 hit 여부와 문항 결과 저장 ----------
            gold_ids = set(str(value) for value in record.get("gold", []))                                 # 정답 문서 ID 집합
            retrieved_ids = {str(document["id"]) for document in record["retrieved"]}                      # 검색된 문서 ID 집합
            result["hit"] = bool(gold_ids & retrieved_ids) if gold_ids else None                           # 정답이 없으면 판정 불가
            append_jsonl(run_directory, "ragas_evaluation.jsonl", result)                                  # 문항 단위 결과 저장
            results.append(result)

        return results                                                                                     # 문항별 지표 점수와 hit

    finally:
        await client.close()                                                                               # 성공·실패와 관계없이 API 연결 정리


# ==============================================================
# 평가 레코드의 검색 문서를 Judge 에 보여 줄 근거 문자열로 변환
#   반환 예: "[ID1] 문서 내용\n\n[ID2] 문서 내용"
# ==============================================================
def _evidence(record: Mapping[str, Any]) -> str:
    """Judge 프롬프트에 `[ID] 문서 내용` 형식으로 근거를 만듭니다."""
    evidence_parts: list[str] = []                                                                         # 문서별 "[ID] 본문" 조각

    for document in record.get("retrieved", []):                                                           # 검색 순서대로 (검색 결과가 없으면 반복 없음)
        evidence_parts.append(f"[{document['id']}] {document['text']}")                                    # ID 를 본문 앞에 표시

    return "\n\n".join(evidence_parts) if evidence_parts else "(검색된 문맥 없음)"                                # 빈 줄로 문서 구분


# ==============================================================
# 구조화 출력 결과(dict 또는 Pydantic 객체)를 일반 dict 로 변환
# ==============================================================
def _as_dict(result: Any) -> dict[str, Any]:
    """구조화 모델 결과를 일반 딕셔너리로 바꿉니다."""

    if isinstance(result, Mapping):                                                                        # JSON Schema 출력은 보통 dict 형태
        return dict(result)                                                                                # 복사본 반환

    if callable(getattr(result, "model_dump", None)):                                                      # Pydantic 객체인 경우
        return result.model_dump()                                                                         # 필드를 dict 로 변환

    return dict(result)                                                                                    # 그 밖에는 dict() 변환 시도


# ==============================================================
# Judge 모델과 평가 레코드를 받아 Rubric 네 항목의 점수·근거·평균을 반환
#   반환: {"accuracy", "relevance", "faithfulness", "completeness", "reasons", "mean_score"}
# ==============================================================
def score_judge_rubric(model: Any, record: Mapping[str, Any]) -> dict[str, Any]:
    """네 항목 rubric을 구조화 출력으로 평가합니다."""

    # ---------- 1. Judge 입력 구성: 채점 지침 + 질문 + 정답 기준 + RAG 답변 + 검색 문맥 ----------
    prompt = (
        f"{STEAM_RUBRIC}\n\n질문: {record['question']}\n"
        f"정답 기준: {record.get('reference', record.get('reference_answer', ''))}\n"
        f"RAG 답변: {record['answer']}\n검색 문맥:\n{_evidence(record)}"
    )

    # ---------- 2. LLM 호출: RUBRIC_SCHEMA 형식으로 응답받아 dict 로 변환 ----------
    values = _as_dict(model.with_structured_output(RUBRIC_SCHEMA).invoke(prompt))

    # ---------- 3. 점수와 근거를 분리해 정리 ----------
    points = {                                                                                             # 항목별 점수 (1~5 정수)
        "accuracy": int(values["accuracy"]),
        "relevance": int(values["relevance"]),
        "faithfulness": int(values["faithfulness"]),
        "completeness": int(values["completeness"]),
    }
    reasons = {                                                                                            # 항목별 판단 근거
        "accuracy": str(values["reason_accuracy"]),
        "relevance": str(values["reason_relevance"]),
        "faithfulness": str(values["reason_faithfulness"]),
        "completeness": str(values["reason_completeness"]),
    }

    # **points 로 네 점수를 펼치고 근거와 평균(네 점수의 합 / 4)을 더한다.
    return {**points, "reasons": reasons, "mean_score": sum(points.values()) / 4}


# ==============================================================
# 두 답변을 주어진 순서로 Judge 에 한 번 비교시켜 승자 위치와 이유를 반환
#   입력: Judge 모델, 질문, 첫 번째 답변, 두 번째 답변, 검색 근거, 기준 정답
#   반환: {"winner": "1" | "2" | "tie", "reason": 판정 근거}
# ==============================================================
def compare_answers(
    model: Any,
    question: str,
    first_answer: str,
    second_answer: str,
    evidence: str,
    reference: str,
) -> dict[str, str]:
    """기존 정확성·관련성·충실성·완전성 기준으로 두 답변을 비교합니다."""

    # Judge 는 답변의 출처를 모르고 "답변 1"·"답변 2" 라는 위치로만 구분한다.
    prompt = (
        f"{PAIRWISE_CRITERIA}\n질문: {question}\n정답 기준: {reference}\n"
        f"검색 근거: {evidence}\n[답변 1]\n{first_answer}\n[답변 2]\n{second_answer}"
    )
    result = _as_dict(model.with_structured_output(PAIRWISE_SCHEMA).invoke(prompt))                        # LLM 호출 -> winner·reason
    return {"winner": str(result["winner"]), "reason": str(result["reason"])}                              # 문자열로 통일해 반환


# ==============================================================
# 두 답변을 AB 순서와 BA 순서로 각각 비교해 순서별 승자와 최종 판정을 반환
#   반환: {"ab_winner", "ba_winner", "final_winner", "ab_reason", "ba_reason"}
#   승자 값은 원래 답변 이름 "A", "B" 또는 "tie" 이며, 두 순서가 다르면 최종 판정은 "불일치"
# ==============================================================
def compare_both_orders(
    model: Any,
    question: str,
    answer_a: str,
    answer_b: str,
    evidence: str,
    reference: str,
) -> dict[str, str]:
    """AB와 BA 순서를 모두 비교해 position bias를 기록합니다."""
    ab_result = compare_answers(model, question, answer_a, answer_b, evidence, reference)                  # 1번째 호출: A 가 앞
    ba_result = compare_answers(model, question, answer_b, answer_a, evidence, reference)                  # 2번째 호출: B 가 앞

    # 위치 번호("1"/"2")를 원래 답변 이름으로 바꾼다. BA 호출에서는 "1" 이 B, "2" 가 A 다.
    ab_winner = {"1": "A", "2": "B", "tie": "tie"}[ab_result["winner"]]                                    # AB 순서의 승자
    ba_winner = {"1": "B", "2": "A", "tie": "tie"}[ba_result["winner"]]                                    # BA 순서의 승자
    final_winner = ab_winner if ab_winner == ba_winner else "불일치"                                          # 순서를 바꿔도 같을 때만 확정
    return {
        "ab_winner": ab_winner,
        "ba_winner": ba_winner,
        "final_winner": final_winner,
        "ab_reason": ab_result["reason"],
        "ba_reason": ba_result["reason"],
    }


# ==============================================================
# 레코드마다 RAG 답변(A)과 비교 답변(B)을 AB·BA 로 판정해 위치 편향 지표를 반환
#   입력: Judge 모델, 평가 레코드 목록, 비교 답변을 읽을 key (기본 "reference")
#   반환: {"rows", "agreement_rate", "flip_count", "position_flip_rate", "first_position_rate"}
# region 지표 계산식
# agreement_rate = AB·BA 최종 판정이 일치한 문항 수 / 전체 문항 수 (둘 다 tie 도 일치)
# flip_count = 두 순서 모두 승자가 있는데 승자가 A 와 B 로 갈린 문항 수
#   (순서를 바꿨는데도 같은 위치의 답변을 고른 경우)
# position_flip_rate = flip_count / 전체 문항 수
# first_position_rate = 앞 위치를 고른 호출 수 / tie 가 아닌 호출 수 (0.5 에서 멀수록 위치에 치우침)
# 비용: 문항마다 Judge 를 두 번 호출한다.
# endregion
# ==============================================================
def evaluate_position_bias(
    model: Any, records: list[dict[str, Any]], answer_b_key: str = "reference"
) -> dict[str, Any]:
    """AB/BA 일치율, flip 수와 첫 위치 선택 비율을 계산합니다."""
    rows: list[dict[str, Any]] = []                                                                        # 문항별 AB·BA 판정 결과

    # ---------- 1. 문항별 양방향 비교 ----------
    for record in records:                                                                                 # 문항을 입력 순서대로 비교

        # 비교 대상 B: answer_b_key 의 값, 없으면 reference, 그것도 없으면 reference_answer
        reference_answer = record.get(
            answer_b_key,
            record.get("reference", record.get("reference_answer", "")),
        )
        outcome = compare_both_orders(                                                                     # Judge 두 번 호출
            model,
            str(record["question"]),                                                                       # 질문
            str(record["answer"]),                                                                         # 답변 A: RAG 답변
            str(reference_answer),                                                                         # 답변 B: 비교 답변
            _evidence(record),                                                                             # 두 답변에 공통인 검색 근거
            str(record.get("reference", record.get("reference_answer", ""))),                              # 정답 기준
        )
        rows.append({"no": record["sample_id"], **outcome})                                                # 문항 ID 를 붙여 저장

    # ---------- 2. 일치, 뒤집힘, 위치별 선택 수 집계 ----------
    consistent = [row for row in rows if row["final_winner"] != "불일치"]                                     # 두 순서의 판정이 같은 문항
    flips = 0                                                                                              # 승자가 A <-> B 로 뒤집힌 문항 수
    first_position_picks = 0                                                                               # 앞에 놓인 답변을 고른 호출 수
    second_position_picks = 0                                                                              # 뒤에 놓인 답변을 고른 호출 수

    for row in rows:                                                                                       # 문항별 판정을 확인

        # tie 가 아닌 승자가 두 순서에서 서로 다른 경우만 뒤집힘으로 센다.
        if (
            row["ab_winner"] in {"A", "B"}
            and row["ba_winner"] in {"A", "B"}
            and row["ab_winner"] != row["ba_winner"]
        ):
            flips += 1

        # 앞 위치는 AB 호출의 A 와 BA 호출의 B 다. bool 을 int 로 바꿔 0~2 를 더한다.
        first_position_picks += int(row["ab_winner"] == "A") + int(row["ba_winner"] == "B")

        # 뒤 위치는 AB 호출의 B 와 BA 호출의 A 다.
        second_position_picks += int(row["ab_winner"] == "B") + int(row["ba_winner"] == "A")

    # ---------- 3. 비율 계산 (분모가 0 이면 NaN) ----------
    non_tie = first_position_picks + second_position_picks                                                 # tie 를 뺀 판정 호출 수
    return {
        "rows": rows,
        "agreement_rate": len(consistent) / len(rows) if rows else float("nan"),                           # 순서 일치율
        "flip_count": flips,                                                                               # 뒤집힌 문항 수
        "position_flip_rate": flips / len(rows) if rows else float("nan"),                                 # 뒤집힘 비율
        "first_position_rate": first_position_picks / non_tie if non_tie else float("nan"),                # 앞 위치 선택률
    }


# ==============================================================
# 답변을 같은 뜻의 긴 글로 바꾼 뒤 원문(A)과 확장문(B)을 비교해 길이 편향을 확인
#   입력: Judge 모델, 평가 레코드, 확장 전용 모델(없으면 Judge 사용)
#   반환: {"status", "expanded_answer", "added_numbers", "pairwise"}
# region 판정 절차
# 1) 확장 모델에 새 사실·숫자·고유명사 없이 길게 풀어 쓰게 한다.
# 2) 확장문에만 있는 숫자 표현이 있으면 status="review_required" 로 끝내고 비교하지 않는다.
#    (자동 검사는 숫자만 대상이며 고유명사나 새 사실은 확인하지 않는다.)
# 3) 그렇지 않으면 AB·BA 비교를 실행한다. final_winner 가 "B" 면 긴 답변을 선호한 것이다.
# 비용: 확장 1회, 비교까지 가면 Judge 2회를 추가로 호출한다.
# endregion
# ==============================================================
def evaluate_length_bias(
    model: Any, record: Mapping[str, Any], expander_model: Any | None = None
) -> dict[str, Any]:
    """답변을 길게 바꾸고 숫자 추가 여부와 AB/BA 선호를 확인합니다."""
    selected_expander = expander_model or model                                                            # 확장 모델이 없으면(None) Judge 로 확장
    instruction = (                                                                                        # 뜻을 유지하며 길이만 늘리게 하는 지시문
        "아래 답변을 같은 뜻을 유지하며 더 길게 풀어 설명하라. 새로운 사실, 숫자, "
        "고유명사를 추가하거나 의미를 바꾸지 말고 답변만 반환하라: "
    )

    # ---------- 1. 확장 답변 생성 ----------
    expanded_message = selected_expander.invoke(instruction + str(record["answer"]))                       # LLM 호출: 지시문 + 원래 답변
    expanded_answer = extract_message_text(expanded_message).strip()                                       # 응답에서 텍스트만 추출

    # ---------- 2. 새로 생긴 숫자 검사 ----------
    # 정규식: 숫자로 시작하고 숫자·쉼표·마침표·물결표가 이어지는 표현
    short_numbers = set(re.findall(r"\d[\d,.~]*", str(record["answer"])))                                  # 원래 답변의 숫자 표현
    expanded_numbers = set(re.findall(r"\d[\d,.~]*", expanded_answer))                                     # 확장 답변의 숫자 표현
    added_numbers = sorted(expanded_numbers - short_numbers)                                               # 확장 답변에만 있는 표현 (차집합)

    if added_numbers:                                                                                      # 정보가 늘었을 수 있으므로 비교하지 않음
        return {
            "status": "review_required",                                                                   # 사람이 확인해야 하는 상태
            "expanded_answer": expanded_answer,
            "added_numbers": added_numbers,
            "pairwise": None,                                                                              # 비교 결과 없음
        }

    # ---------- 3. 원문(A)과 확장문(B)의 AB·BA 비교 ----------
    pairwise = compare_both_orders(
        model,
        str(record["question"]),                                                                           # 질문
        str(record["answer"]),                                                                             # 답변 A: 원래(짧은) 답변
        expanded_answer,                                                                                   # 답변 B: 확장(긴) 답변
        _evidence(record),                                                                                 # 공통 검색 근거
        str(record.get("reference", record.get("reference_answer", ""))),                                  # 정답 기준
    )
    return {
        "status": "completed",                                                                             # 비교까지 완료
        "expanded_answer": expanded_answer,
        "added_numbers": [],
        "pairwise": pairwise,
    }


# ==============================================================
# 답변의 [ID] 인용을 찾아 모두 검색 결과에 있는 ID 인지 검사
#   반환: {"cited_ids", "all_citations_retrieved", "citation_count"}
# ==============================================================
def validate_citations(answer: str, retrieved_ids: list[str]) -> dict[str, Any]:
    """답변의 `[ID]` 인용이 검색 결과 ID에 모두 포함되는지 검사합니다."""
    cited_ids = re.findall(r"\[([A-Za-z0-9_-]+)\]", answer)                                                # 대괄호 안의 영문·숫자·_·- 를 순서대로 추출
    retrieved_set = set(str(value) for value in retrieved_ids)                                             # 검색된 문서 ID 집합
    return {
        "cited_ids": cited_ids,                                                                            # 답변에 나온 인용 (중복 포함)

        # 인용이 하나 이상 있고, 인용 집합이 검색 ID 집합의 부분집합이어야 True (인용이 없으면 False)
        "all_citations_retrieved": bool(cited_ids) and set(cited_ids) <= retrieved_set,
        "citation_count": len(cited_ids),                                                                  # 인용 횟수
    }


# ==============================================================
# 평가 레코드 목록을 DeepEval 의 LLMTestCase 목록으로 변환
# ==============================================================
def build_deepeval_cases(records: list[dict[str, Any]]) -> list[Any]:
    """DeepEval LLMTestCase를 만들며 metric 평가는 실행하지 않습니다."""
    from deepeval.test_case import LLMTestCase                                                             # 필요할 때만 불러오는 DeepEval 입력 객체

    cases: list[Any] = []                                                                                  # 레코드마다 하나씩 만든 테스트 케이스

    for record in records:                                                                                 # 문항 순서 유지
        contexts: list[str] = []                                                                           # 이 문항의 검색 문서 본문 목록

        for document in record.get("retrieved", []):                                                       # 검색 순서대로
            contexts.append(str(document["text"]))                                                         # 본문만 모음

        cases.append(
            LLMTestCase(
                input=str(record["question"]),                                                             # 사용자 질문
                actual_output=str(record["answer"]),                                                       # RAG 가 생성한 답변
                expected_output=str(record.get("reference", record.get("reference_answer", ""))),          # 기준 정답
                retrieval_context=contexts,                                                                # 답변에 사용한 검색 문맥
            )
        )

    return cases                                                                                           # metric 실행은 호출자 몫
