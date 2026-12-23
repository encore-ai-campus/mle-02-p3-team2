"""E-1 평가 도구의 관세율 표 지표 시험: 정상·세율 오류·표 누락·같은 6자리의 다른 세부 번호 혼입·세부 번호 축소.

실제 문항 파일(QUESTION_SET_E1.json)의 기대값과 실제 `checks_of` 만 쓰고 Mock·Stub 없이 DB·OpenAI 를 호출하지 않는다.
관세 문서는 제품 Repository 가 만드는 TariffDocument 와 같은 키 구조의 값으로 직접 구성한다
(T03 스모크 결과 `1f51fef2e416` 의 근거 문서와 같은 값).
"""

import pytest

from trade_compliance_assistant.evaluation.runners import evaluate

_, QUESTIONS = evaluate.load_questions(path=evaluate.resolve_question_file("QUESTION_SET_E1.json"))
BY_ID = {question["id"]: question for question in QUESTIONS}


def line(code: str, kind: str, name: str, percent: str) -> dict:
    return {"national_code": code, "rate_kind": kind, "rate_kind_name": name, "value": f"종가 {percent}"}


def tariff(hs6: str, codes: list[str], basic: dict[str, str], wto: dict[str, str], *, national_count: int | None = None,
           shown_count: int | None = None) -> dict:
    """한국 관세 문서 하나. 코드마다 기본세율 A·WTO협정세율 C 와 FTA 행 한 줄을 둔다."""
    rates = []
    for code in codes:
        rates += [line(code, "A", "기본세율", basic[code]), line(code, "C", "WTO협정세율", wto[code]),
                  line(code, "한ㆍ아세안 FTA협정세율(선택1)", "한ㆍ아세안 FTA협정세율(선택1)", "0%")]
    return {"id": f"TARIFF:KOR:{hs6}", "kind": "tariff", "national_count": national_count or len(codes),
            "shown_count": shown_count or len(codes), "rates": rates}


def result_of(*documents: dict, answer: str = "설명 문장입니다.") -> dict:
    return {"status": "ANSWERED", "documents": list(documents), "answer": answer, "hs_candidates": []}


def t03_correct() -> dict:
    return tariff("330499", ["3304992000"], {"3304992000": "8%"}, {"3304992000": "6.5%"})


def test_t03_exact_hsk_row_passes_all_table_checks_and_skips_answer_code_check():
    checks = evaluate.checks_of(BY_ID["E1-K-T03"], result_of(t03_correct()))
    assert checks["codes_in_evidence"] == 1.0                               # 10자리는 표의 국가 세번으로 확인
    assert checks["codes_in_answer"] is None                                 # 답변 문장에 HSK 10자리가 없는 것이 설계 → 평가 제외
    assert checks["codes_in_tariff_table"] == 1.0 and checks["no_other_codes_in_table"] == 1.0
    assert checks["national_codes_reported"] == 1.0 and checks["tariff_rows_match"] == 1.0
    assert checks["not_collapsed_to_one_code"] is None


def test_t03_wrong_rate_is_detected():
    wrong = tariff("330499", ["3304992000"], {"3304992000": "8%"}, {"3304992000": "5%"})
    checks = evaluate.checks_of(BY_ID["E1-K-T03"], result_of(wrong))
    assert checks["tariff_rows_match"] == 0.5 and checks["no_other_codes_in_table"] == 1.0   # A 는 맞고 C 가 틀림


def test_t03_missing_table_fails_instead_of_passing():
    checks = evaluate.checks_of(BY_ID["E1-K-T03"], result_of())
    assert checks["codes_in_evidence"] == 0.0 and checks["codes_in_tariff_table"] == 0.0
    assert checks["national_codes_reported"] == 0.0 and checks["tariff_rows_match"] == 0.0


def test_t03_other_detail_codes_in_same_hs6_are_flagged():
    mixed = tariff("330499", ["3304991000", "3304992000", "3304993000", "3304999000"],
                   dict.fromkeys(["3304991000", "3304992000", "3304993000", "3304999000"], "8%"),
                   dict.fromkeys(["3304991000", "3304992000", "3304993000", "3304999000"], "6.5%"))
    checks = evaluate.checks_of(BY_ID["E1-K-T03"], result_of(mixed))
    assert checks["no_other_codes_in_table"] == 0.0 and checks["national_codes_reported"] == 0.0   # 기대는 세번 1개
    assert checks["codes_in_tariff_table"] == 1.0                           # 정답 세번 자체는 표에 있음


def test_t01_hs6_lookup_expects_all_four_national_codes():
    expected = BY_ID["E1-K-T01"]["expected_tariffs"][0]
    codes = expected["national_codes"]
    document = tariff("330499", codes, {code: expected["basic_A"][code][0] for code in codes},
                      {code: expected["wto_C"][code][0] for code in codes})
    checks = evaluate.checks_of(BY_ID["E1-K-T01"], result_of(document))
    assert checks["codes_in_evidence"] == 1.0 and checks["tariff_rows_match"] == 1.0 and checks["national_codes_reported"] == 1.0
    one = tariff("330499", ["3304992000"], {"3304992000": "8%"}, {"3304992000": "6.5%"})        # 4개를 1개로 줄임
    reduced = evaluate.checks_of(BY_ID["E1-K-T01"], result_of(one))
    assert reduced["national_codes_reported"] == 0.0 and reduced["codes_in_tariff_table"] == 0.25


def t04_document(codes: list[str], shown: int = 6) -> dict:
    expected = BY_ID["E1-K-T04"]["expected_tariffs"][0]
    return tariff("180690", codes[:shown], {code: expected["basic_A"][code][0] for code in codes},
                  {code: expected["wto_C"].get(code, ["0%"])[0] for code in codes}, national_count=len(codes), shown_count=shown)


def test_t04_distinguishes_code_count_from_row_count_and_display_limit():
    codes = BY_ID["E1-K-T04"]["expected_tariffs"][0]["national_codes"]
    assert len(codes) == 17 and BY_ID["E1-K-T04"]["expected_tariffs"][0]["rows"] == 461     # 세번 17개, 세율 행 461개는 다른 값
    document = t04_document(codes)                                           # 조회 17개 중 6개 표시
    checks = evaluate.checks_of(BY_ID["E1-K-T04"], result_of(document))
    assert checks["national_codes_reported"] == 1.0                          # 조회 세번 수 17 == 기대 17
    assert checks["codes_in_tariff_table"] == 1.0                            # 표시 상한 6개 안에서 모두 기대 집합
    assert checks["tariff_rows_match"] == 1.0 and checks["not_collapsed_to_one_code"] == 1.0
    assert evaluate.checks_of(BY_ID["E1-K-T04"], result_of(document))["codes_in_answer"] is not None   # HS6 기대는 답변 문장 검사 대상


def test_t04_collapsed_to_one_code_is_flagged():
    codes = BY_ID["E1-K-T04"]["expected_tariffs"][0]["national_codes"]
    collapsed = t04_document(codes[:1], shown=1)
    collapsed["national_count"] = 1                                          # 하나의 번호만 조회한 것처럼 축소
    checks = evaluate.checks_of(BY_ID["E1-K-T04"], result_of(collapsed))
    assert checks["not_collapsed_to_one_code"] == 0.0 and checks["national_codes_reported"] == 0.0


def test_questions_without_expected_table_are_excluded_not_failed():
    checks = evaluate.checks_of(BY_ID["E1-K-R01"], result_of())
    assert all(checks[name] is None for name in ("codes_in_tariff_table", "no_other_codes_in_table", "national_codes_reported",
                                                 "tariff_rows_match", "not_collapsed_to_one_code"))


def test_existing_question_set_keeps_old_behavior_and_summary_ignores_none():
    _, old = evaluate.load_questions()
    checks = evaluate.checks_of(old[0], {"status": "ANSWERED", "documents": [], "answer": "답", "hs_candidates": []})
    assert checks["tariff_rows_match"] is None and "hold_as_expected" in checks      # 기존 문항은 표 지표가 평가 제외
    records = [{"support_scope": old[0]["support_scope"], "pipeline": "p", "checks": checks}]
    assert "tariff_rows_match" not in evaluate.summarize_checks(records)["p:supported"]


def test_rate_percents_normalizes_notation():
    assert evaluate.rate_percents("종가 8.0%") == ["8%"] and evaluate.rate_percents("종가 6.5%") == ["6.5%"]
    assert evaluate.rate_percents("숫자 해석 없음") == [] and evaluate.rate_percents(None) == []
