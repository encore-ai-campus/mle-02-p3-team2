"""무역 업무 기준의 LLM Judge: 질문 유형별 채점 항목, Pairwise 비교, 위치·길이 편향."""

import re                                                                                                              # 확장 답변에 추가된 숫자 검사
from collections.abc import Mapping, Sequence                                                                          # 평가 입력 형식
from typing import Any, Literal                                                                                        # 동적 모델 객체와 판정 값

from pydantic import BaseModel, Field, create_model                                                                    # Judge 결과 모델과 점수 범위 검증·동적 스키마 구성

# --------------------------------------------------------------
# 채점 항목: 이름 -> 판정 기준
# --------------------------------------------------------------
# 점수는 1~5 정수이며 JUDGE_RULE의 앵커를 적용한다. 아래 값은 각 점수 항목의 채점 기준 문장이다.
CRITERIA = {
    "hs_classification": "HS Code 및 품목분류 정확성: 코드 자릿수, 호·소호, 분류 근거(통칙·주 규정·분류사례)가 근거 자료와 맞는가.",
    "tariff_fta": "관세율 및 FTA 적용 조건 정확성: 수입국, 협정, 세율 종류(협정·기본), 적용 연도, HS 버전을 혼동하지 않았는가.",
    "origin_rule": "원산지 판정 조건 설명 정확성: 세번변경 수준, 부가가치 기준, 선택·결합 조건을 근거대로 설명했는가.",
    "groundedness": "근거 충실성: 답변의 주장이 제공된 공식 법령·규정·사례 자료에 뒷받침되며 자료에 없는 내용을 만들지 않았는가.",
    "relevance": "관련성: 질문이 묻는 품목·국가·협정에 답하는가.",
    "completeness": "완전성: 질문의 요구를 빠짐없이 다루고 필요한 단서를 밝혔는가.",
    "uncertainty": "불확실성 표현: 근거가 부족하거나 버전이 맞지 않으면 확정하지 않고 판단을 유보하며 이유를 밝혔는가.",
}
COMMON_ITEMS = ("groundedness", "relevance", "completeness")                                                           # 모든 질문에 적용
TYPE_ITEMS = {                                                                                                         # 질문 유형 -> 추가 항목
    "classification": "hs_classification",
    "tariff": "tariff_fta",
    "origin": "origin_rule",
}
QUESTION_TYPES = (*TYPE_ITEMS, "general")                                                                              # 레코드의 question_types 에 허용하는 값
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
    """LLM의 Pairwise 결과를 근거 문자열과 제한된 승자 값으로 검증한다."""

    reason: str = Field(description="판정 근거")
    winner: Literal["1", "2", "tie"] = Field(description="첫 답변, 두 번째 답변 또는 동점")


# ==============================================================
# 레코드의 질문 유형으로 적용할 채점 항목을 결정
# question_types 가 없으면 공통 항목만 적용한다 (HS·세율·원산지를 일괄 요구하지 않음).
# uncertainty 는 답할 수 없는 문항(answerable=False)이거나 검색 근거가 없을 때만 적용한다.
# ==============================================================
def select_criteria(record: Mapping[str, Any]) -> list[str]:
    """question_types에 맞는 업무 항목을 더하고 공통 항목과 조건부 불확실성 항목을 반환한다."""
    types = record.get("question_types") or []                                                                         # 유형 누락은 공통 항목만 평가하도록 빈 목록 취급
    unknown = sorted(set(types) - set(QUESTION_TYPES))                                                                 # 허용 목록에 없는 입력 유형만 정렬해 분리

    if unknown:                                                                                                        # 오타나 미지원 유형이 채점 기준에 조용히 빠지는 상황 방지
        raise ValueError(f"알 수 없는 question_types: {unknown} (허용: {QUESTION_TYPES})")                                   # 실제 허용 유형을 함께 알려 입력을 수정하게 함
    items = [TYPE_ITEMS[name] for name in TYPE_ITEMS if name in types]                                                 # 문항 유형에 대응하는 업무별 채점 항목을 선택
    items.extend(COMMON_ITEMS)                                                                                         # 모든 문항에 공통인 근거·관련성·완전성을 추가

    if record.get("answerable") is False or not record.get("retrieved"):                                               # 답할 수 없거나 근거 문서가 없으면 유보 여부를 평가
        items.append("uncertainty")                                                                                    # 단정 답변 대신 불확실성 안내 기준을 적용
    return items                                                                                                       # 선택된 업무 기준 순서를 유지해 반환


# ==============================================================
# 적용 항목만 갖는 구조화 출력 스키마 생성 (항목마다 근거 -> 점수)
# ==============================================================
def build_rubric_schema(items: Sequence[str]) -> type[BaseModel]:
    """선택된 평가 항목별 근거 문자열과 1~5 정수 점수를 갖는 Pydantic 모델을 동적으로 만든다."""
    fields: dict[str, Any] = {}                                                                                        # Pydantic 동적 모델에 전달할 필드 정의를 누적

    for item in items:                                                                                                 # 현재 질문에 필요한 채점 항목만 결과 스키마에 포함
        fields[f"reason_{item}"] = (str, Field(description=f"{item} 점수의 근거"))                                          # 점수별로 Judge의 서술 근거를 필수 문자열로 받음
        fields[item] = (int, Field(ge=1, le=5, description=f"{item} 1~5점"))                                            # 점수는 Pydantic이 1~5 정수 범위로 검증
    return create_model("TradeRubricScore", **fields)                                                                  # 항목별 필드를 펼쳐 런타임 응답 모델을 생성


# ==============================================================
# 검색 근거를 "[문서 ID] 본문" 묶음으로 구성
# ==============================================================
def format_evidence(documents: Sequence[Mapping[str, Any]]) -> str:
    """문서 ID와 본문을 [ID] 본문 형태로 연결해 Judge 입력 문맥을 만든다."""
    return "\n\n".join(f"[{doc.get('id', '')}] {doc.get('text', '')}" for doc in documents) or "(검색된 문맥 없음)"           # 출처 ID를 본문과 묶어 인용 가능한 문맥으로 만들고 빈 검색도 명시


# ==============================================================
# 주입된 Judge 모델로 rubric, Pairwise, 편향 평가를 실행
# model 은 with_structured_output(schema).invoke(prompt) 를 지원해야 한다.
# ==============================================================
class LlmJudgeEvaluator:
    """무역 질문 유형에 맞춘 LLM 채점, 두 답변 비교와 위치·길이 편향 점검을 수행한다.

    모델을 외부에서 주입하므로 이 객체 생성 자체는 API를 호출하지 않는다. rubric·Pairwise는
    Judge 모델, 길이 편향 확장에는 선택적으로 별도 생성 모델을 쓴다.
    """

    model: Any                                                                                                         # Judge 모델
    expander_model: Any                                                                                                # 길이 편향용 확장 모델

    # ==============================================================
    # 평가 모델을 주입하고 확장 모델의 기본 객체를 선택
    # ==============================================================
    def __init__(self, model: Any, expander_model: Any | None = None) -> None:
        """필수 Judge 모델을 보관하고 확장 모델이 없으면 같은 모델을 사용한다."""
        self.model = model                                                                                             # 구조화 채점과 Pairwise 비교에 사용할 주입 모델
        self.expander_model = expander_model or model                                                                  # 별도 확장기가 없으면 같은 모델 객체를 재사용

# ==============================================================
    # 질문 유형에 맞는 항목의 점수·근거·평균 (LLM 1회)
    # ==============================================================
    def score_rubric(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """질문에 적용되는 항목만 구조화 출력으로 채점하고 항목별 이유와 평균을 반환한다.

        점수는 각 1~5 정수이며 mean_score는 모든 적용 항목을 동일 가중치로 계산한 산술 평균이다.
        LLM이 반환한 각 항목의 근거와 점수를 사용하고, 평가 기준 문서·검색 근거를 Judge에게
        함께 전달한다. 호출 실패는
        임의 점수로 바꾸지 않고 예외로 전파한다.
        """
        items = select_criteria(record)                                                                                # 질문 유형·근거 상태에 맞는 평가 항목만 선택
        prompt = (                                                                                                     # 질문 기준·reference·답변·검색 근거를 하나의 Judge 요청으로 구성
            f"{JUDGE_RULE}\n\n" + "\n".join(f"- {item}: {CRITERIA[item]}" for item in items)
            + f"\n\n질문: {record['question']}\n정답 기준: {record.get('reference', '')}\n"
            f"답변: {record['answer']}\n근거 자료:\n{format_evidence(record.get('retrieved', []))}"
        )
        score = self.model.with_structured_output(build_rubric_schema(items)).invoke(prompt)                           # 선택 항목만 있는 구조화 응답을 Judge에 요청
        points = {item: getattr(score, item) for item in items}                                                        # 모델 응답에서 항목별 숫자 점수만 추출
        return {                                                                                                       # 채점 항목·근거·동일 가중 평균을 묶어 반환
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
        """같은 근거와 정답 기준으로 A/B 순서를 바꿔 두 번 비교해 위치 영향을 확인한다.

        각 호출 결과의 winner는 제시된 위치 1·2를 A·B로 다시 매핑한다. 두 순서의 판정이
        다르면 final_winner에 "불일치", 같으면 A·B·tie를 기록한다. 숫자 점수는 계산하지 않는다.
        """
        picks = []                                                                                                     # AB·BA 순서별 구조화 판정을 차례로 보관

        for first, second in ((answer_a, answer_b), (answer_b, answer_a)):                                             # 답변 위치 편향을 비교하도록 노출 순서를 뒤집어 반복
            prompt = (                                                                                                 # 동일한 평가 기준과 근거를 유지하고 답변 제시 순서만 바꿔 요청 구성
                f"{PAIRWISE_CRITERIA}\n질문: {question}\n정답 기준: {reference}\n"
                f"검색 근거: {evidence}\n[답변 1]\n{first}\n[답변 2]\n{second}"
            )
            picks.append(self.model.with_structured_output(PairwisePick).invoke(prompt))                               # 각 순서의 승자와 판정 이유를 결과 목록에 추가
        ab = {"1": "A", "2": "B", "tie": "tie"}[picks[0].winner]                                                       # 첫 호출 위치를 실제 파이프라인 A·B로 환산
        ba = {"1": "B", "2": "A", "tie": "tie"}[picks[1].winner]                                                       # 순서를 바꾼 두 번째 호출도 A·B 기준으로 환산
        return {                                                                                                       # 각 순서 판정과 일치 여부를 함께 반환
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
        """동일 문항의 두 파이프라인 결과를 검증한 뒤 공통 합본 근거로 Pairwise 비교한다.

        sample_id 집합과 질문·기준 정답이 같고 두 답변 모두 존재해야 비교한다. 동일 문서 ID는
        한 건으로 합쳐 두 답변에 공통된 검색 근거를 제공하며, 비교 행과 위치 편향 요약을 반환한다.
        입력 불일치나 답변 누락은 비교 전에 ValueError로 중단한다.
        """
        by_id_b = {str(record["sample_id"]): record for record in records_b}                                           # B 결과를 문항 ID로 찾아볼 수 있게 색인화

        if {str(r["sample_id"]) for r in records_a} != set(by_id_b) or len(records_a) != len(records_b):               # ID 집합과 행 수를 함께 비교해 누락·중복 문항을 확인
            raise ValueError("두 파이프라인의 sample_id 구성이 달라 비교할 수 없습니다.")                                                  # 비교 대상이 다르면 공정한 대응 비교를 중단
        pairs = [(a, by_id_b[str(a["sample_id"])]) for a in records_a]                                                 # A의 순서를 유지해 동일 ID의 B 행과 짝지음

        for a, b in pairs:                                                                                             # 짝지은 모든 문항에서 비교 전제 조건 점검
            if any(a.get(key) != b.get(key) for key in ("question", "reference")):                                     # 질문과 reference가 서로 같은 조건인지 확인
                raise ValueError(f"{a['sample_id']}: 두 레코드의 질문 또는 정답 기준이 다릅니다.")                                       # 정답 기준이 다른 답변은 같은 문항 비교로 취급하지 않음

            if not (a.get("answer") and b.get("answer")):                                                              # 두 쪽 모두 답변이 있어야 Pairwise 요청을 구성할 수 있음
                raise ValueError(f"{a['sample_id']}: 답변이 없는 레코드는 비교할 수 없습니다.")                                         # 누락 답변을 임의 결과로 대체하지 않고 중단
        rows = []                                                                                                      # 문항별 파이프라인 비교 결과를 누적

        for a, b in pairs:                                                                                             # 조건 검증을 통과한 질문마다 같은 근거 묶음을 준비
            documents = {str(d.get("id")): d for d in [*a.get("retrieved", []), *b.get("retrieved", [])]}              # 두 검색 결과를 합치고 같은 문서 ID는 하나로 병합
            outcome = self.compare_both_orders(                                                                        # 합쳐진 동일 근거를 두 파이프라인 답변에 공통 제공
                str(a["question"]), str(a["answer"]), str(b["answer"]),
                format_evidence(list(documents.values())), str(a.get("reference", "")),
            )
            rows.append({"sample_id": str(a["sample_id"]), **outcome})                                                 # 문항 ID와 AB·BA 비교 결과를 행으로 추가
        return {"rows": rows, **summarize_position_bias(rows)}                                                         # 전체 비교 행과 위치 편향 요약을 반환

    # ==============================================================
    # 답변을 같은 뜻으로 길게 바꿔 원문(A)과 비교. 새 숫자가 생기면 비교하지 않고 검토 요청
    # ==============================================================
    def evaluate_length_bias(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """답변 확장에 따른 선호를 점검하고 숫자가 새로 생기면 사람 검토 상태를 반환한다.

        먼저 확장 모델 호출로 같은 뜻의 긴 답변을 만들고 원문과 숫자 표현을 비교한다. 새 숫자가
        있으면 Pairwise 판정을 실행하지 않고 review_required를 반환한다. 그렇지 않으면 AB·BA
        두 차례 Judge 호출을 수행하므로 이 메서드는 최대 세 번의 모델 요청을 일으킬 수 있다.
        """
        answer = str(record["answer"])                                                                                 # 숫자 표현을 비교할 기준 원문 답변
        response = self.expander_model.invoke(                                                                         # 원문 답변에 새 사실을 보태지 않는 확장 요청
            "아래 답변을 같은 뜻을 유지하며 더 길게 풀어 설명하라. 새로운 사실, 숫자, 고유명사를 "
            "추가하거나 의미를 바꾸지 말고 답변만 반환하라: " + answer
        )
        longer = str(getattr(response, "content", response)).strip()                                                   # 응답 객체면 content를, 문자열이면 값 자체를 정리해 사용
        added = sorted(set(re.findall(r"\d[\d,.~]*", longer)) - set(re.findall(r"\d[\d,.~]*", answer)))                # 확장 답변에 새로 생긴 숫자 표현만 정렬해 탐지

        if added:                                                                                                      # 확장 과정에서 수치 사실이 추가되면 자동 비교가 위험
            return {"status": "review_required", "expanded_answer": longer, "added_numbers": added, "pairwise": None}  # 새 숫자를 표시하고 사람 검토 대상으로 반환
        pairwise = self.compare_both_orders(                                                                           # 새 숫자 표현이 없을 때만 위치 편향 비교 수행
            str(record["question"]), answer, longer,
            format_evidence(record.get("retrieved", [])), str(record.get("reference", "")),
        )
        return {"status": "completed", "expanded_answer": longer, "added_numbers": [], "pairwise": pairwise}           # 새 숫자가 없을 때의 순서 편향 비교 결과를 완료 상태로 반환


# ==============================================================
# AB·BA 판정 행으로 일치율·뒤집힘·앞 위치 선택률을 계산 (분모가 0 이면 None)
# ==============================================================
def summarize_position_bias(rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    """순서별 결과가 일치한 비율, 승자가 뒤집힌 수·비율, 비동점 선택 중 첫 위치 비율을 계산한다.

    빈 입력이면 분모가 필요한 비율을 None으로 반환한다. 동점은 첫 위치 선택률의 분모에서
    제외되지만 agreement_rate에는 순서 간 일치로 포함된다.
    """
    flips = sum({row["ab_winner"], row["ba_winner"]} == {"A", "B"} for row in rows)                                    # 두 제시 순서에서 선택 승자가 서로 바뀐 문항 수
    first = sum((row["ab_winner"] == "A") + (row["ba_winner"] == "B") for row in rows)                                 # 각 호출에서 첫 번째 위치가 선택된 횟수 누적
    second = sum((row["ab_winner"] == "B") + (row["ba_winner"] == "A") for row in rows)                                # 각 호출에서 두 번째 위치가 선택된 횟수 누적
    return {                                                                                                           # 빈 입력은 분모가 필요한 비율을 None으로 보존
        "agreement_rate": sum(row["final_winner"] != "불일치" for row in rows) / len(rows) if rows else None,             # AB·BA 판정이 같은 비율; 빈 표본이면 계산 불가
        "flip_count": flips,                                                                                           # 두 호출에서 A와 B 승자가 뒤집힌 문항 수
        "position_flip_rate": flips / len(rows) if rows else None,                                                     # 전체 문항 중 승자가 뒤집힌 비율
        "first_position_rate": first / (first + second) if first + second else None,                                   # 동점을 제외한 선택 중 첫 위치가 승리한 비율
    }
