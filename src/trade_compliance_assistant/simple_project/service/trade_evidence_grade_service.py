# 원본: simple_project_graph, sync_packages.py 로 복사
"""근거 등급 Service: HS 후보마다 근거가 얼마나 강한지 A·B·C 로 붙이고, 답변 전체 배지와 갈림 지점을 만듭니다.

판정 규칙은 docs/02_아키텍처/품목분류_근거등급_설계.md 4절을 따르며 DB·모델을 부르지 않는 순수 함수입니다.
이 패키지(simple_project 계열)는 후보와 사례를 잇는 연번(entries)과 검증 Agent 판정이 있어 A 까지 붙일 수 있습니다.
  A: 아래를 모두 채움 (A8 검증 통과는 검증 뒤 final_grades 가 확인)
     A1 이 번호를 결정한 사례가 검색됨 · A2 후보의 entries 가 그 사례를 가리킴 · A3 사례가 유효하고 다시 변경되지 않음
     A4 사례에 검토 필요(NEEDS_REVIEW) 표시가 없음 · A5 번호가 현행 품명표에 있음 · A6 더 물을 사실이 없음(DETERMINED)
     A7 같은 구성품의 다른 후보가 다른 사례에서 다른 번호로 나오지 않음
  B: 관세청 품목분류 고시가 이 번호로 결정했지만 A 조건 하나 이상이 빠짐
  C: 관세청 품목분류 고시 없이 규정 단계(류·주·호 이름) 또는 품명 검색으로만 고른 번호
  보류: 사실 부족(NEED_INFO)이거나 후보가 없거나 답변 검증을 통과하지 못함
"""

from typing import Literal                                                                                   # 등급 값

from ..model.evidence_model import CaseDocument                                                              # 검색된 결정사례
from ..model.rule_model import RulePath, either_or                                                                      # 규정 단계 결과
from ..model.search_model import HsCandidate                                                                 # HS 후보
from .trade_classification_service import ClassificationJudgment                                             # 확정 상태

Grade = Literal["A", "B", "C", "보류"]                                                                         # 등급 값
GRADE_ORDER: dict[str, int] = {"A": 3, "B": 2, "C": 1, "보류": 0}                                              # 높을수록 근거가 강함
GRADE_LABELS: dict[str, str] = {"A": "고시 일치", "B": "고시 유사", "C": "관세율표 기준", "보류": "확인 필요"}                   # 화면 배지 이름 (A·B·C 글자는 화면에 보이지 않음)
GRADE_NOTES: dict[str, str] = {"A": "관세청이 같은 물품을 이 번호로 정한 고시가 있어요.",
                               "B": "비슷한 물품을 이 번호로 정한 고시가 있어요.",
                               "C": "관세율표 문구로 좁힌 번호예요. 같은 번호의 고시는 아직 없어요.",
                               "보류": "사실이 부족하거나 후보가 없거나 답변 검증을 통과하지 못해 다시 봐야 해요."}                           # 배지 아래 한 줄 설명
GRADE_COLORS: dict[str, str] = {"A": "green", "B": "blue", "C": "gray", "보류": "orange"}                      # 배지 색
ADVANCE_RULING = "이 결과는 후보이며 확정 분류가 아닙니다. 사전심사는 필수가 아니며, 번호가 애매하면 수입신고 전에 관세청 품목분류 사전심사(관세법 제86조)를 신청해 미리 확인받을 수 있습니다."                          # 모든 답변에 붙는 안내
NEEDS_REVIEW = "NEEDS_REVIEW"                                                                                # 사례 검토 상태 중 A 를 막는 값 (TCA_CLSF_DCSN.REVIEW_STATE)
RECHANGED = "다시 변경되었다"                                                                                       # 사례 본문에서 후속 변경을 알리는 문구 (trade_repository.case_document)
UNVERIFIED = " 답변이 근거와 맞다는 검증을 통과하지 못해 A 로 보지 않았습니다."                                                        # 검증 실패로 A 를 내릴 때 붙이는 이유


# ==============================================================
# 후보 하나의 등급과 이유
#   current: 현행 품명표에 있는 HS6 집합 (A5)
#   conflict: 같은 구성품의 다른 후보가 다른 사례에서 다른 번호로 나왔는지 (A7)
# ==============================================================
def candidate_grade(candidate: HsCandidate, cases: list[CaseDocument], judgment: ClassificationJudgment,
                    current: set[str], conflict: bool) -> tuple[Grade, str]:
    deciding: list[CaseDocument] = [case for case in cases if candidate["hs6"] in case["decision"]["decided_hs6"]
                                    and case["decision"].get("status") != "삭제"]                                  # 이 번호로 결정한 사례(삭제된 결정은 근거로 치지 않음)

    if not deciding:                                                                                         # 결정사례에서 나오지 않은 번호
        if "규정 단계" in candidate["basis"]:                                                                    # 규정 단계 호 아래에서 고른 번호
            return "C", "관세청 품목분류 고시 없이 관세율표의 류·호 이름과 주로 좁힌 번호입니다."
        return "C", "관세청 품목분류 고시 없이 품명 검색으로 고른 번호입니다."
    entries: str = ", ".join(str(case["decision"]["entry_no"]) for case in deciding)                         # 사례 연번 표시
    linked: list[CaseDocument] = [case for case in deciding
                                  if case["decision"]["entry_no"] in (candidate.get("entries") or [])]       # A2: 후보가 지목한 사례
    missing: list[str] = []                                                                                  # 빠진 A 조건의 쉬운 말

    if not linked:
        missing.append("같은 물품인지 연결되지 않았습니다")
    elif not any(case["decision"]["status"] == "유효" and RECHANGED not in case["text"] for case in linked):   # A3
        missing.append("이 결정이 이후 다시 변경되었거나 유효하지 않습니다")
    elif not any(case["decision"]["review_state"] != NEEDS_REVIEW for case in linked):                       # A4: 검토 필요 표시만 막음 (자동 추출 AUTO_EXTRACTED 는 통과)
        missing.append("고시 자료에 검토 필요 표시가 있습니다")

    if candidate["hs6"] not in current:                                                                      # A5
        missing.append("결정 당시 번호가 지금 품명표에 없습니다")

    if judgment["stance"] != "DETERMINED":                                                                   # A6
        missing.append("포장·판매 형태 같은 사실에 따라 번호가 달라질 수 있습니다")

    if conflict:                                                                                             # A7
        missing.append("비슷한 관세청 품목분류 고시가 서로 다른 번호로 결정했습니다")

    if not missing:
        return "A", f"같은 물품으로 연결된 유효한 관세청 품목분류 고시(연번 {entries})가 이 번호로 결정했습니다."
    return "B", f"비슷한 관세청 품목분류 고시(연번 {entries})가 이 번호로 결정했습니다. " + " ".join(f"{text}." for text in missing)


# ==============================================================
# 후보마다 grade·grade_reason 을 붙인 새 목록
# ==============================================================
def grade_candidates(candidates: list[HsCandidate], cases: list[CaseDocument], judgment: ClassificationJudgment,
                     current: set[str] | None = None) -> list[HsCandidate]:
    sources: dict[str, set[int]] = {}                                                                        # {후보 번호: 결정한 사례 연번}

    for item in candidates:
        sources[item["hs6"]] = {case["decision"]["entry_no"] for case in cases if item["hs6"] in case["decision"]["decided_hs6"]}
    graded: list[HsCandidate] = []                                                                           # 등급을 붙인 후보

    for item in candidates:                                                                                  # 원래 후보 순서 유지
        conflict: bool = bool(sources[item["hs6"]]) and any(
            other["component"] == item["component"] and other["hs6"] != item["hs6"]
            and sources[other["hs6"]] - sources[item["hs6"]] for other in candidates)                        # 같은 구성품, 다른 번호, 다른 사례
        grade, reason = candidate_grade(item, cases, judgment, current if current is not None else {item["hs6"]}, conflict)
        graded.append(item | {"grade": grade, "grade_reason": reason})                                       # 원래 dict 를 복사해 등급을 덧붙임
    return graded


# ==============================================================
# 검증 판정 반영(A8): 검증을 통과하지 못하면 A 를 B 로 내린다
# ==============================================================
def final_grades(candidates: list[HsCandidate], verdict: str | None) -> list[HsCandidate]:
    if verdict == "supported":                                                                               # 검증 통과면 그대로
        return candidates
    return [item | {"grade": "B", "grade_reason": item.get("grade_reason", "") + UNVERIFIED} if item.get("grade") == "A" else item
            for item in candidates]


# ==============================================================
# 답변 전체 배지: 구성품마다 가장 높은 등급 중 가장 낮은 것
# 사실 부족이거나 후보가 없거나 검증을 통과하지 못하면 보류
# ==============================================================
def answer_badge(candidates: list[HsCandidate], judgment: ClassificationJudgment, verdict: str | None = "supported") -> Grade:
    if judgment["stance"] == "NEED_INFO" or not candidates or verdict not in (None, "supported"):
        return "보류"
    best: dict[str, str] = {}                                                                                # {구성품: 가장 높은 등급}

    for item in candidates:                                                                                  # 구성품별 최고 등급
        grade = item.get("grade", "C")                                                                       # 등급이 없으면 약함으로 본다
        best[item["component"]] = max(best.get(item["component"], "보류"), grade, key=GRADE_ORDER.get)
    return min(best.values(), key=GRADE_ORDER.get)                                                           # 가장 약한 구성품이 전체 배지


# ==============================================================
# 갈림 지점 문장: 갈림 질문, 같은 구성품 후보끼리 호(4자리)·소호(6자리)가 다른 곳
# ==============================================================
def branch_points(candidates: list[HsCandidate], path: RulePath | None) -> list[str]:
    points: list[str] = [f"{row['question']} ({row['yes_fact']} / {row['no_fact']})" if either_or(row["question"])
                         else f"{row['question']} (예: {row['yes_fact']} / 아니요: {row['no_fact']})"
                         for row in (path or {}).get("questions") or []]                                     # 사실에 따른 갈림
    by_component: dict[str, list[str]] = {}                                                                  # {구성품: 후보 6자리}

    for item in candidates:                                                                                  # 구성품별로 후보 번호 묶기
        by_component.setdefault(item["component"], []).append(item["hs6"])

    for component, codes in by_component.items():                                                            # 후보가 둘 이상인 구성품만

        if len(codes) < 2:
            continue
        shown = " / ".join(f"{code[:4]}.{code[4:]}" for code in codes)                                       # 점 표기 번호
        kind = "호(앞 4자리)" if len({code[:4] for code in codes}) > 1 else "소호(6자리)"                            # 어디서 갈리는지
        points.append(f"{component}: {kind}에서 {shown}로 갈립니다.")
    return points
