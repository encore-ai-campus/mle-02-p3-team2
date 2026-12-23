# 원본: simple_project_graph, sync_packages.py 로 복사
"""품목분류 판단 조건 Service: 질문에 적힌 사실로 분류 대상의 유형을 정하고, 부족한 사실은 추가 질문으로 돌립니다.

LLM 이 뽑은 사실(포장·결합 형태 등)은 질문 원문에 그 문구가 실제로 있을 때만 인정합니다(question_analysis_service).
이 Service 는 그 사실만으로 다음을 정하는 순수 함수 모음이며 DB·모델·네트워크를 쓰지 않습니다.
  - 유형(단일·개별 복수 품목·소매용 세트 후보·복합 물품·미조립 물품·비교·정보 부족)
  - 함께 보여 줄 통칙 번호(규정 근거 선택용)
  - 확정 상태(DETERMINED 확정 가능 / CONDITIONAL 조건부 / NEED_INFO 추가 질문 필요)와 되물을 질문
  - 확정 상태가 아닐 때 답변이 분류를 확정 어조로 말했는지 검사
구성품 개수나 "세트"라는 단어만으로 소매용 세트·복합 물품을 확정하지 않습니다.
소매용 세트 요건과 본질적 특성의 법적 기준은 서비스에 적재된 공식 근거가 아직 없어 판정하지 않고,
해당 유형은 항상 조건부(CONDITIONAL)로 답하게 합니다.

이 파일은 simple_project·simple_project_graph 에서 같다. simple·simple_graph 는 질문 분석에 개념·비교 필드가 없어 그 분기만 뺐다.
"""

import re                                                                                                                   # 확정 어조 표현을 정규식으로 찾음
from typing import Literal, TypedDict                                                                                       # 판단 결과 자료형과 허용 값 지정

from .question_analysis_service import QuestionAnalysis, Presentation                                                       # 분석 결과와 질문에 적힌 사실

Kind = Literal["concept", "comparison", "unassembled", "composite", "separate", "set_candidate", "insufficient", "single"]  # 분류 대상 유형
Stance = Literal["DETERMINED", "CONDITIONAL", "NEED_INFO"]                                                                  # 답변 확정 상태

RULE_UNIT = "해석에 관한 통칙 제{number}호"                                                                                          # DB 규정 단위 이름(find_rule 이 찾는 위치 이름)
ASK_PACKAGING = "각 물품을 따로 포장해 판매합니까, 하나의 포장에 함께 담아 판매합니까, 아니면 물리적으로 결합된 하나의 제품입니까?"                                         # 포장·결합 형태 질문
ASK_DIRECT_SALE = "그 포장은 다시 포장하지 않고 최종 사용자에게 그대로 판매하는 형태입니까?"                                                               # 판매 형태 질문
ASK_PURPOSE = "구성품이 함께 어떤 용도나 활동을 위해 구성되었습니까?"                                                                              # 함께 구성한 용도 질문
ASK_ESSENTIAL = "결합된 제품에서 성격을 가장 크게 좌우하는 구성품은 무엇이며 그 이유(주된 기능·수량·가치 등)는 무엇입니까?"                                             # 본질적 특성 판단에 필요한 사실 질문
ASK_COMPLETE = "제시된 상태에서 이미 완성된 물품의 주된 특성을 갖추고 있습니까, 아니면 부품·재료 단계입니까?"                                                      # 미조립·미완성 물품 판단에 필요한 사실 질문
NOTE_SET = "소매용 세트에 해당하는지 판단하는 공식 요건 자료가 아직 서비스에 반영되지 않아 세트로 확정하지 않습니다."                                                    # 세트 후보 안내
NOTE_COMPOSITE = "복합 물품의 본질적 특성을 판단하는 공식 기준 자료가 아직 서비스에 반영되지 않아 확정하지 않습니다."                                                 # 복합 물품 안내
CONFIRMING = re.compile(r"(?:세트|하나|한\s*번호|단일)[^.\n]{0,20}(?:으로|로|의\s*번호로)\s*분류(?:됩니다|합니다|하면\s*됩니다|해야\s*합니다)")  # 질문 물품의 분류를 확정하는 어조
HEDGES = re.compile(r"사례|결정|경우|가능|확인|조건|따라|면\s|라면|수\s*있")                                                                   # 사례 소개·조건부 설명으로 보는 표현
SUBJECT = re.compile(r"질문|문의|말씀|귀하|해당\s*(?:물품|제품|세트)|이\s*(?:물품|제품|세트)")                                                     # 질문 물품을 가리키는 표현(일반 규칙 설명은 제외)


# ==============================================================
# 판단 결과: 유형·확정 상태·되물을 질문·안내 문구·함께 보여 줄 통칙 이름
# ==============================================================
class ClassificationJudgment(TypedDict):
    kind: Kind                                                                                                              # 분류 대상 유형
    stance: Stance                                                                                                          # 답변 확정 상태
    questions: list[str]                                                                                                    # 확정하려면 사용자에게 확인해야 할 질문
    notes: list[str]                                                                                                        # 확정하지 않는 이유 등 사용자에게 알릴 문구
    rule_units: list[str]                                                                                                   # 근거로 함께 보여 줄 통칙 규정 단위 이름
    facts: list[str]                                                                                                        # 질문에 적힌 사실과 그 원문 인용(모델에 전달)


# ==============================================================
# 질문 분석 결과로 분류 대상 유형을 정함
# 구성품 개수만으로는 세트·복합을 정하지 않고, 질문에 적힌 포장·결합 사실을 우선한다.
# 입력은 검증을 마친 QuestionAnalysis 이고 반환은 Kind 하나이다.
# ==============================================================
def classify_kind(analysis: QuestionAnalysis) -> Kind:
    presentation: Presentation = analysis.presentation
    count: int = len(analysis.components)

    if analysis.question_kind == "concept":                                                                                 # 분류 원칙을 묻는 질문은 물품 판단 대상이 아님
        return "concept"

    if len(analysis.compare_targets) > 1:                                                                                   # 비교 질문은 대상별로 따로 판단
        return "comparison"

    if presentation.packaging == "unassembled":                                                                             # 통칙 제2호 가목 대상 후보
        return "unassembled"

    if presentation.packaging == "joined":                                                                                  # 물리적으로 결합된 하나의 제품
        return "composite"

    if presentation.packaging == "separate" and count >= 2:                                                                 # 따로 포장해 판매하는 여러 품목
        return "separate"

    if presentation.packaging == "together" and count >= 2:                                                                 # 함께 포장했다고 질문에 적힌 소매용 세트 후보
        return "set_candidate"

    if presentation.set_word:                                                                                               # 세트라는 단어만 있고 포장·결합 사실이 없음
        return "insufficient"

    if count >= 2:                                                                                                          # 질문에 세트 사실이 없는 여러 품목은 구성품마다 따로 분류(통칙 제1호)
        return "separate"
    return "single"


# ==============================================================
# 유형별로 근거에 함께 보여 줄 통칙 규정 단위 이름을 반환
# 구성품 개수가 아니라 유형으로 정하므로 개별 복수 품목과 단일 물품에는 통칙 제3호를 붙이지 않는다.
# ==============================================================
def rule_units_of(kind: Kind) -> list[str]:
    numbers: dict[str, list[int]] = {"concept": [], "single": [1], "separate": [1], "comparison": [1], "unassembled": [1, 2],
                                     "composite": [1, 2, 3], "set_candidate": [1, 3], "insufficient": [1, 3]}               # 유형별 통칙 번호
    return [RULE_UNIT.format(number=number) for number in numbers[kind]]


# ==============================================================
# 유형과 질문에 적힌 사실로 확정 상태, 되물을 질문, 안내 문구를 정함
# 소매용 세트 후보와 복합 물품은 공식 판단 기준 자료가 없어 사실이 다 있어도 조건부로 둔다.
# ==============================================================
def judge(analysis: QuestionAnalysis) -> ClassificationJudgment:
    kind: Kind = classify_kind(analysis)
    presentation: Presentation = analysis.presentation
    questions: list[str] = []
    notes: list[str] = []
    stance: Stance = "DETERMINED"

    if kind == "insufficient":                                                                                              # 유형 자체를 가를 사실이 없음
        questions.append(ASK_PACKAGING)
        stance = "NEED_INFO"
    elif kind == "set_candidate":
        stance = "CONDITIONAL"
        notes.append(NOTE_SET)

        if presentation.direct_sale == "not_stated":
            questions.append(ASK_DIRECT_SALE)

        if not presentation.common_purpose:
            questions.append(ASK_PURPOSE)
    elif kind == "composite":
        stance = "CONDITIONAL"
        notes.append(NOTE_COMPOSITE)
        questions.append(ASK_ESSENTIAL)
    elif kind == "unassembled":
        stance = "CONDITIONAL"
        questions.append(ASK_COMPLETE)
    return {"kind": kind, "stance": stance, "questions": questions, "notes": notes, "rule_units": rule_units_of(kind),
            "facts": facts_of(presentation)}


# ==============================================================
# 질문에 적힌 사실을 "항목: 값 (질문 원문: 인용)" 목록으로 정리
# 사실이 없으면 "적혀 있지 않음"으로 표시해 모델이 지어내지 않게 한다.
# ==============================================================
def facts_of(presentation: Presentation) -> list[str]:
    names: dict[str, str] = {"together": "하나의 포장에 함께 담음", "separate": "각각 따로 포장", "joined": "물리적으로 결합된 하나의 제품",
                             "unassembled": "조립되지 않았거나 분해된 상태", "not_stated": "질문에 적혀 있지 않음"}                               # 포장·결합 값의 표시 문구
    sale: dict[str, str] = {"yes": "재포장 없이 최종 사용자에게 판매", "no": "그렇지 않음", "not_stated": "질문에 적혀 있지 않음"}                      # 판매 형태 값의 표시 문구
    facts: list[str] = [f"포장·결합 형태: {names[presentation.packaging]}"
                        + (f" (질문 원문: \"{presentation.packaging_quote}\")" if presentation.packaging_quote else ""),
                        f"판매 형태: {sale[presentation.direct_sale]}"
                        + (f" (질문 원문: \"{presentation.direct_sale_quote}\")" if presentation.direct_sale_quote else ""),
                        "함께 구성한 용도: " + (f"\"{presentation.common_purpose}\"" if presentation.common_purpose else "질문에 적혀 있지 않음")]
    return facts


# ==============================================================
# 모델 입력에 붙일 [판단 조건] 문단을 만듦
# 반환 문자열은 답변 지침(ANSWER_RULE)의 "판단 조건" 규칙이 참조한다.
# ==============================================================
def judgment_text(judgment: ClassificationJudgment) -> str:
    lines: list[str] = [f"- 확정 상태: {judgment['stance']}", f"- 유형: {judgment['kind']}", *(f"- {fact}" for fact in judgment["facts"])]
    lines += [f"- 확정하지 않는 이유: {note}" for note in judgment["notes"]]
    lines += [f"- 확인할 질문: {question}" for question in judgment["questions"]]
    return "[판단 조건]\n" + "\n".join(lines)


# ==============================================================
# 확정 상태가 DETERMINED 가 아닌데 답변이 질문 물품의 분류를 확정 어조로 말했는지 검사
# 사례를 소개하거나 조건을 달아 설명한 문장은 확정으로 보지 않는다. 반환은 위반 문구 목록이다.
# ==============================================================
def check_stance_wording(answer: str, judgment: ClassificationJudgment) -> list[str]:
    if judgment["stance"] == "DETERMINED":
        return []
    sentences: list[str] = re.split(r"(?<=[.!?。])\s+|\n+", answer)
    return [f"분류 확정 전인데 확정하는 표현을 썼습니다: {sentence.strip()[:80]}" for sentence in sentences
            if SUBJECT.search(sentence) and CONFIRMING.search(sentence) and not HEDGES.search(sentence)]
