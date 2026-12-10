"""무역 업무 기준의 LLM Judge: 질문 유형별 채점 항목, Pairwise 비교, 위치·길이 편향."""

import re                                                   # 확장 답변에 추가된 숫자 검사
from collections.abc import Mapping, Sequence               # 평가 입력 형식
from typing import Any, Literal                             # 동적 모델 객체와 판정 값

from pydantic import BaseModel, Field, create_model         # 질문 유형에 맞춘 구조화 출력 스키마

# --------------------------------------------------------------
# 채점 항목: 이름 -> 판정 기준
# --------------------------------------------------------------
CRITERIA = {
    "hs_classification": "HS Code 및 품목분류 정확성: 코드 자릿수, 호·소호, 분류 근거(통칙·주 규정·분류사례)가 근거 자료와 맞는가.",
    "tariff_fta": "관세율 및 FTA 적용 조건 정확성: 수입국, 협정, 세율 종류(협정·기본), 적용 연도, HS 버전을 혼동하지 않았는가.",
    "origin_rule": "원산지 판정 조건 설명 정확성: 세번변경 수준, 부가가치 기준, 선택·결합 조건을 근거대로 설명했는가.",
    "groundedness": "근거 충실성: 답변의 주장이 제공된 공식 법령·규정·사례 자료에 뒷받침되며 자료에 없는 내용을 만들지 않았는가.",
    "relevance": "관련성: 질문이 묻는 품목·국가·협정에 답하는가.",
    "completeness": "완전성: 질문의 요구를 빠짐없이 다루고 필요한 단서를 밝혔는가.",
    "uncertainty": "불확실성 표현: 근거가 부족하거나 버전이 맞지 않으면 확정하지 않고 판단을 유보하며 이유를 밝혔는가.",
}
COMMON_ITEMS = ("groundedness", "relevance", "completeness")  # 모든 질문에 적용
TYPE_ITEMS = {                                                # 질문 유형 -> 추가 항목
    "classification": "hs_classification",
    "tariff": "tariff_fta",
    "origin": "origin_rule",
}
QUESTION_TYPES = (*TYPE_ITEMS, "general")                     # 레코드의 question_types 에 허용하는 값
JUDGE_RULE = (
    "무역 업무(품목분류·관세율·FTA 원산지) 답변을 평가하라. 제시한 항목만 서로 독립적으로 1~5점으로 채점하고 "
    "항목마다 근거 자료를 인용해 판단 이유를 쓴다. 5 완전히 만족, 4 대부분 만족, 3 일부 만족·중요 누락, "
    "2 대부분 불만족·중요 오류, 1 전반적으로 잘못됨. 너의 사전 지식이 아니라 제공된 근거와 정답 기준으로 판단한다."
)
PAIRWISE_CRITERIA = (
    "품목분류·관세율·원산지 조건 중 질문이 요구한 사실의 정확성, 근거 충실성, 관련성, 완전성, "
    "근거 부족 시 판단 유보의 적절성을 비교하라. 차이가 없거나 판단하기 어려우면 tie를 선택하라."
)


# ==============================================================
# 두 답변 비교 결과. winner 는 Judge 에 보여 준 위치("1" 앞, "2" 뒤)
# ==============================================================
class PairwisePick(BaseModel):
    reason: str = Field(description="판정 근거")
    winner: Literal["1", "2", "tie"] = Field(description="첫 답변, 두 번째 답변 또는 동점")


# ==============================================================
# 레코드의 질문 유형으로 적용할 채점 항목을 결정
# question_types 가 없으면 공통 항목만 적용한다 (HS·세율·원산지를 일괄 요구하지 않음).
# uncertainty 는 답할 수 없는 문항(answerable=False)이거나 검색 근거가 없을 때만 적용한다.
# ==============================================================
def select_criteria(record: Mapping[str, Any]) -> list[str]:
    types = record.get("question_types") or []
    unknown = sorted(set(types) - set(QUESTION_TYPES))

    if unknown:
        raise ValueError(f"알 수 없는 question_types: {unknown} (허용: {QUESTION_TYPES})")
    items = [TYPE_ITEMS[name] for name in TYPE_ITEMS if name in types]
    items.extend(COMMON_ITEMS)

    if record.get("answerable") is False or not record.get("retrieved"):
        items.append("uncertainty")
    return items


# ==============================================================
# 적용 항목만 갖는 구조화 출력 스키마 생성 (항목마다 근거 -> 점수)
# ==============================================================
def build_rubric_schema(items: Sequence[str]) -> type[BaseModel]:
    fields: dict[str, Any] = {}

    for item in items:
        fields[f"reason_{item}"] = (str, Field(description=f"{item} 점수의 근거"))
        fields[item] = (int, Field(ge=1, le=5, description=f"{item} 1~5점"))
    return create_model("TradeRubricScore", **fields)


# ==============================================================
# 검색 근거를 "[문서 ID] 본문" 묶음으로 구성
# ==============================================================
def format_evidence(documents: Sequence[Mapping[str, Any]]) -> str:
    return "\n\n".join(f"[{doc.get('id', '')}] {doc.get('text', '')}" for doc in documents) or "(검색된 문맥 없음)"


# ==============================================================
# 주입된 Judge 모델로 rubric, Pairwise, 편향 평가를 실행
# model 은 with_structured_output(schema).invoke(prompt) 를 지원해야 한다.
# ==============================================================
class LlmJudgeEvaluator:
    model: Any                                              # Judge 모델
    expander_model: Any                                     # 길이 편향용 확장 모델

    def __init__(self, model: Any, expander_model: Any | None = None) -> None:
        self.model = model
        self.expander_model = expander_model or model

    # ==============================================================
    # 질문 유형에 맞는 항목의 점수·근거·평균 (LLM 1회)
    # ==============================================================
    def score_rubric(self, record: Mapping[str, Any]) -> dict[str, Any]:
        items = select_criteria(record)
        prompt = (
            f"{JUDGE_RULE}\n\n" + "\n".join(f"- {item}: {CRITERIA[item]}" for item in items)
            + f"\n\n질문: {record['question']}\n정답 기준: {record.get('reference', '')}\n"
            f"답변: {record['answer']}\n근거 자료:\n{format_evidence(record.get('retrieved', []))}"
        )
        score = self.model.with_structured_output(build_rubric_schema(items)).invoke(prompt)
        points = {item: getattr(score, item) for item in items}
        return {
            "applied": items,
            "scores": points,
            "reasons": {item: getattr(score, f"reason_{item}") for item in items},
            "mean_score": sum(points.values()) / len(points),
        }

    # ==============================================================
    # 두 답변을 AB·BA 두 순서로 비교 (LLM 2회). 순서에 따라 갈리면 "불일치"
    # ==============================================================
    def compare_both_orders(
        self, question: str, answer_a: str, answer_b: str, evidence: str, reference: str
    ) -> dict[str, str]:
        picks = []

        for first, second in ((answer_a, answer_b), (answer_b, answer_a)):
            prompt = (
                f"{PAIRWISE_CRITERIA}\n질문: {question}\n정답 기준: {reference}\n"
                f"검색 근거: {evidence}\n[답변 1]\n{first}\n[답변 2]\n{second}"
            )
            picks.append(self.model.with_structured_output(PairwisePick).invoke(prompt))
        ab = {"1": "A", "2": "B", "tie": "tie"}[picks[0].winner]
        ba = {"1": "B", "2": "A", "tie": "tie"}[picks[1].winner]
        return {
            "ab_winner": ab,
            "ba_winner": ba,
            "final_winner": ab if ab == ba else "불일치",
            "ab_reason": picks[0].reason,
            "ba_reason": picks[1].reason,
        }

    # ==============================================================
    # 같은 골든 문항에 대한 Simple RAG(A)와 GraphRAG(B) 답변 비교
    # 문항 구성, 질문, 정답 기준이 다르면 호출 전에 거부하고, 근거는 두 검색 결과를 합쳐 똑같이 제공한다.
    # 반환: 문항별 판정과 위치 편향 요약
    # ==============================================================
    def compare_pipelines(
        self, records_a: Sequence[Mapping[str, Any]], records_b: Sequence[Mapping[str, Any]]
    ) -> dict[str, Any]:
        by_id_b = {str(record["sample_id"]): record for record in records_b}

        if {str(r["sample_id"]) for r in records_a} != set(by_id_b) or len(records_a) != len(records_b):
            raise ValueError("두 파이프라인의 sample_id 구성이 달라 비교할 수 없습니다.")
        pairs = [(a, by_id_b[str(a["sample_id"])]) for a in records_a]

        for a, b in pairs:
            if any(a.get(key) != b.get(key) for key in ("question", "reference")):
                raise ValueError(f"{a['sample_id']}: 두 레코드의 질문 또는 정답 기준이 다릅니다.")

            if not (a.get("answer") and b.get("answer")):
                raise ValueError(f"{a['sample_id']}: 답변이 없는 레코드는 비교할 수 없습니다.")
        rows = []

        for a, b in pairs:
            documents = {str(d.get("id")): d for d in [*a.get("retrieved", []), *b.get("retrieved", [])]}
            outcome = self.compare_both_orders(
                str(a["question"]), str(a["answer"]), str(b["answer"]),
                format_evidence(list(documents.values())), str(a.get("reference", "")),
            )
            rows.append({"sample_id": str(a["sample_id"]), **outcome})
        return {"rows": rows, **summarize_position_bias(rows)}

    # ==============================================================
    # 답변을 같은 뜻으로 길게 바꿔 원문(A)과 비교. 새 숫자가 생기면 비교하지 않고 검토 요청
    # ==============================================================
    def evaluate_length_bias(self, record: Mapping[str, Any]) -> dict[str, Any]:
        answer = str(record["answer"])
        response = self.expander_model.invoke(
            "아래 답변을 같은 뜻을 유지하며 더 길게 풀어 설명하라. 새로운 사실, 숫자, 고유명사를 "
            "추가하거나 의미를 바꾸지 말고 답변만 반환하라: " + answer
        )
        longer = str(getattr(response, "content", response)).strip()
        added = sorted(set(re.findall(r"\d[\d,.~]*", longer)) - set(re.findall(r"\d[\d,.~]*", answer)))

        if added:
            return {"status": "review_required", "expanded_answer": longer, "added_numbers": added, "pairwise": None}
        pairwise = self.compare_both_orders(
            str(record["question"]), answer, longer,
            format_evidence(record.get("retrieved", [])), str(record.get("reference", "")),
        )
        return {"status": "completed", "expanded_answer": longer, "added_numbers": [], "pairwise": pairwise}


# ==============================================================
# AB·BA 판정 행으로 일치율·뒤집힘·앞 위치 선택률을 계산 (분모가 0 이면 None)
# ==============================================================
def summarize_position_bias(rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    flips = sum({row["ab_winner"], row["ba_winner"]} == {"A", "B"} for row in rows)
    first = sum((row["ab_winner"] == "A") + (row["ba_winner"] == "B") for row in rows)
    second = sum((row["ab_winner"] == "B") + (row["ba_winner"] == "A") for row in rows)
    return {
        "agreement_rate": sum(row["final_winner"] != "불일치" for row in rows) / len(rows) if rows else None,
        "flip_count": flips,
        "position_flip_rate": flips / len(rows) if rows else None,
        "first_position_rate": first / (first + second) if first + second else None,
    }
