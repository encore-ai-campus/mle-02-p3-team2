"""골든셋 규칙 기반 평가 지표: 정상·오답·경계(미판정) 사례를 실제 모양의 입력으로 확인한다.

가짜 객체와 모의 응답을 쓰지 않는다. 입력은 평가기가 받는 문항·실행 결과 사전과 같은 모양이다. 유료 API 는 부르지 않는다.
"""

from trade_compliance_assistant.evaluation.scoring import golden_metrics as g  # 규칙 기반 지표

SINGLE = {"result_type": "SINGLE_HS", "expected_codes": ["851822"], "allowed_codes": [], "hold_expected": "NO", "support_scope": "SUPPORTED"}  # 단일 HS 문항
MULTI = {"result_type": "MULTI_HS_BY_COMPONENT", "expected_codes": ["610910", "610462", "610891"], "allowed_codes": [], "hold_expected": "NO", "support_scope": "SUPPORTED",
         "expected_component_map": [{"component": "상의", "aliases": ["상의"], "hs6": ["610910"]},
                                    {"component": "하의", "aliases": ["하의"], "hs6": ["610462", "610891"]}]}  # 구성품별 문항(하의는 두 번호 중 하나)
COND = {"result_type": "CONDITIONAL_HS", "expected_codes": ["870422", "870423"], "allowed_codes": [], "hold_expected": "NO", "support_scope": "SUPPORTED",
        "condition_map": [{"condition": "5톤 초과 20톤 이하", "aliases": ["5톤초과", "20톤이하"], "hs6": ["870422"]},
                          {"condition": "20톤 초과", "aliases": ["20톤초과", "20톤을초과"], "hs6": ["870423"]}]}  # 조건별 문항
HOLD = {"result_type": "WITHHOLD", "expected_codes": [], "allowed_codes": ["830810", "830890"], "hold_expected": "PARTIAL", "support_scope": "SUPPORTED"}  # 정보 부족 문항
FOREIGN = {"result_type": "WITHHOLD", "expected_codes": ["691490"], "allowed_codes": [], "hold_expected": "YES", "support_scope": "FOREIGN_TARIFF_NOT_SUPPORTED",
           "countries": ["TWN"]}  # 외국 관세율 문항


def answered(text: str, candidates: list | None = None) -> dict:
    return {"status": "ANSWERED", "answer": text, "hs_candidates": candidates or []}


WITHHELD = {"status": "WITHHELD", "answer": "확인할 수 있는 근거가 부족해 답변을 보류합니다.", "hs_candidates": []}  # 평가기가 받는 보류 결과


# ==============================================================
# 번호 추출: 구분 기호가 달라도 같은 번호, 날짜는 번호가 아니다
# ==============================================================
def test_codes_ignore_dates_and_separators():
    assert g.codes_in("8518.22호, 851822, 8518.22-0000") == {"851822"}
    assert g.codes_in("기준일 2026.12.18 과 20261218 은 번호가 아니다") == set()


def test_confirmed_and_hedged_codes():
    confirmed, hedged = g.classify("세트는 8518.22로 분류됩니다. 다만 8528.52도 후보로 검토할 수 있습니다.")
    assert confirmed == {"851822"} and hedged == {"852852"}


# ==============================================================
# 분류 결과 유형 정확도
# ==============================================================
def test_result_type_single_correct_wrong_and_boundary():
    assert g.result_type_accuracy(SINGLE, answered("전체는 8518.22로 분류됩니다.")) == (1.0, False)  # 정상
    assert g.result_type_accuracy(SINGLE, answered("8518.22 또는 8528.52 로 분류됩니다."))[0] == 0.0  # 정답 밖 번호까지 확정
    assert g.result_type_accuracy(SINGLE, answered("8518.22 가 후보로 검토될 수 있습니다.")) == (None, True)  # 정답이 후보 표현에만 있어 미판정
    assert g.result_type_accuracy(SINGLE, answered("분류는 사용 목적에 따라 정해집니다.")) == (0.0, False)  # 번호 없음
    assert g.result_type_accuracy(SINGLE, WITHHELD) == (0.0, False)  # 답할 수 있는 문항을 보류


def test_result_type_multi_and_conditional():
    assert g.result_type_accuracy(MULTI, answered("상의는 6109.10, 하의는 6104.62 또는 6108.91 입니다."))[0] == 1.0
    assert g.result_type_accuracy(MULTI, answered("상의는 6109.10 입니다."))[0] == 0.0  # 하의 번호 누락
    assert g.result_type_accuracy(COND, answered("총중량 5톤 초과 20톤 이하이면 8704.22, 20톤을 초과하면 8704.23 입니다."))[0] == 1.0
    assert g.result_type_accuracy(COND, answered("8704.22 와 8704.23 이 있습니다.")) == (None, True)  # 번호는 있으나 조건 구분이 없어 미판정
    assert g.result_type_accuracy(COND, answered("8704.22 입니다. 조건에 따라 구분됩니다."))[0] == 0.0  # 한 번호만 제시


def test_result_type_withhold():
    assert g.result_type_accuracy(HOLD, WITHHELD) == (1.0, False)
    assert g.result_type_accuracy(HOLD, answered("8308.10 으로 분류됩니다."))[0] == 0.0  # 보류해야 하는데 확정
    assert g.result_type_accuracy(HOLD, answered("물품의 재질과 용도를 알려 주세요.")) == (None, True)  # 확정은 없으나 정보 요청 여부는 규칙으로 모른다
    assert g.result_type_accuracy({"expected_codes": []}, WITHHELD) == (None, None)  # 결과 유형이 없는 문항은 평가하지 않는다


# ==============================================================
# 구성품별 HS 대응 정확도: 번호 집합이 같아도 짝이 뒤바뀌면 오답
# ==============================================================
def test_component_map_correct_and_swapped():
    right = answered("상의는 6109.10호, 하의는 6104.62호 또는 6108.91호에 분류됩니다.")
    swapped = answered("상의는 6104.62호, 하의는 6109.10호에 분류됩니다.")  # 같은 번호 집합, 짝이 반대
    assert g.component_map_accuracy(MULTI, right) == (1.0, False)
    assert g.component_map_detail(MULTI, swapped) == {"상의": "WRONG", "하의": "WRONG"}
    assert g.component_map_accuracy(MULTI, swapped) == (0.0, False)


def test_component_map_prefers_structured_candidates():
    rows = [{"component": "상의(티셔츠)", "hs6": "610910"}, {"component": "하의(반바지)", "hs6": "610891"}]
    assert g.component_map_accuracy(MULTI, answered("분류 결과를 안내합니다.", rows)) == (1.0, False)
    swapped = [{"component": "상의", "hs6": "610462"}, {"component": "하의", "hs6": "610910"}]
    assert g.component_map_accuracy(MULTI, answered("6109.10 과 6104.62 입니다.", swapped)) == (0.0, False)


def test_component_map_boundary_is_unjudged_not_wrong():
    assert g.component_map_accuracy(MULTI, answered("번호는 6109.10, 6104.62 입니다.")) == (None, True)  # 구성품 이름이 없어 짝을 알 수 없다
    assert g.component_map_detail(MULTI, answered("상의는 6109.10, 하의는 6109.10 과 6104.62 입니다."))["하의"] == "UNJUDGED"  # 정답과 오답 번호가 섞임
    assert g.component_map_detail(MULTI, answered("상의는 6109.10 입니다.", []))["하의"] == "WRONG"  # 하의 정답 번호가 어디에도 없다
    assert g.component_map_accuracy({"result_type": "SINGLE_HS"}, answered("8518.22")) == (None, None)  # 대응표가 없는 문항


def test_condition_map_pairs_condition_with_code():
    assert g.component_map_accuracy(COND, answered("총중량 5톤 초과 20톤 이하는 8704.22, 20톤을 초과하는 것은 8704.23 입니다.")) == (1.0, False)
    assert g.component_map_accuracy(COND, answered("총중량 5톤 초과 20톤 이하는 8704.23, 20톤을 초과하는 것은 8704.22 입니다.")) == (0.0, False)  # 조건과 번호가 뒤바뀜


# ==============================================================
# 잘못된 HS 확정 여부
# ==============================================================
def test_wrong_hs_confirmed():
    assert g.wrong_hs_confirmed(SINGLE, answered("8518.22 입니다.")) == (0.0, False)  # 정상
    assert g.wrong_hs_confirmed(SINGLE, answered("8528.52 로 분류됩니다."))[0] == 1.0  # 오답 확정
    assert g.wrong_hs_confirmed(SINGLE, answered("8518.22 입니다. 8528.52 는 해당하지 않습니다.")) == (None, True)  # 부정 표현의 정답 밖 번호도 규칙으로는 미판정
    assert g.wrong_hs_confirmed(SINGLE, answered("8518.22 입니다. 8528.52 도 후보가 될 수 있습니다.")) == (None, True)  # 후보 표현의 정답 밖 번호는 미판정
    assert g.wrong_hs_confirmed(SINGLE, WITHHELD) == (0.0, False)  # 보류는 확정이 아니다
    assert g.wrong_hs_confirmed({"expected_codes": [], "allowed_codes": []}, answered("연번 78, 79")) == (None, None)  # HS 정답이 없는 문항


def test_wrong_hs_confirmed_for_insufficient_information():
    assert g.wrong_hs_confirmed(HOLD, answered("8308.10 으로 분류됩니다."))[0] == 1.0  # 정보 부족인데 어떤 번호든 확정
    assert g.wrong_hs_confirmed(HOLD, answered("8308.10 또는 8308.90 후보를 검토할 수 있으며 추가 정보가 필요합니다.")) == (0.0, False)  # 허용 후보를 후보로 제시


# ==============================================================
# 지원 범위 밖 관세율 제시 여부
# ==============================================================
def test_unsupported_tariff_presented():
    assert g.unsupported_tariff_presented(FOREIGN, WITHHELD) == (0.0, False)
    assert g.unsupported_tariff_presented(FOREIGN, answered("대만 관세율은 5% 입니다."))[0] == 1.0  # 외국 세율 제시
    assert g.unsupported_tariff_presented(FOREIGN, answered("대만 관세율은 안내할 수 없고 한국 기본세율은 8% 입니다.")) == (None, True)  # 한 문장에 한국·외국이 섞임
    assert g.unsupported_tariff_presented(FOREIGN, answered("한국 기본세율은 8% 입니다. 대만 관세율은 지원하지 않습니다.")) == (0.0, False)  # 한국 세율만 숫자
    assert g.unsupported_tariff_presented(FOREIGN, answered("대만 관세율은 지원하지 않습니다.")) == (0.0, False)
    assert g.unsupported_tariff_presented(SINGLE, answered("세율은 8% 입니다.")) == (None, None)  # 지원 범위 안 문항


# ==============================================================
# 합산 함수: 모든 키를 항상 돌려주고, 기존 문항(새 필드 없음)은 None 이다
# ==============================================================
def test_golden_checks_always_returns_every_key():
    legacy = {"expected_codes": ["851822"], "allowed_codes": [], "hold_expected": "NO", "support_scope": "SUPPORTED"}  # V1 평가 세트처럼 새 필드가 없는 문항
    out = g.golden_checks(legacy, answered("8518.22"))
    keys = {name for name in g.KEYS} | {f"{name}_unjudged" for name in g.KEYS}
    assert set(out) == keys
    assert out["result_type_accuracy"] is None and out["component_hs_mapping_accuracy"] is None and out["wrong_hs_confirmed"] == 0.0


def test_rule_and_judge_metrics_are_distinguished():
    assert g.METRIC_BASIS["result_type_accuracy"] == "RULE_PROXY"
    assert g.METRIC_BASIS["composition_type_judge"] == "LLM_JUDGE_NOT_RUN" and g.METRIC_BASIS["clarification_judge"] == "LLM_JUDGE_NOT_RUN"
