"""무역규제 Oracle 4개 패키지의 품목분류 판단 조건(trade_classification_service)을 외부 접속 없이 확인한다.

실제 `QuestionAnalysis`·`Presentation` 객체와 순수 함수만 쓰며 DB·OpenAI 에는 연결하지 않고 Mock·Stub 도 없다.
시험 입력은 "햇빛가리개와 커버" 질문 변형에 질문 원문 문구를 붙인 사실이다. HS 코드·관세율의 정답은 만들지 않는다.
실제 LLM 이 이 사실을 얼마나 정확히 뽑는지, 그 결과의 분류 정확성은 실제 호출이 필요해 여기서 검증하지 않는다.
"""

import importlib

import pytest

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
PROJECTS = ["simple_project", "simple_project_graph"]
RULE_1, RULE_2, RULE_3 = (f"해석에 관한 통칙 제{number}호" for number in (1, 2, 3))


def load(package: str, module: str):
    return importlib.import_module(f"{BASE}.{package}.service.{module}")


def analysis_of(package: str, question: str, components: list[str], **presentation):
    """모델이 뽑은 값을 그대로 담은 실제 QuestionAnalysis(검증 전)와 질문 원문 검증을 거친 결과."""
    analysis_module = load(package, "question_analysis_service")
    raw = analysis_module.QuestionAnalysis(goods=question, components=components,
                                           presentation=analysis_module.Presentation(**presentation))
    return raw.model_copy(update={"presentation": analysis_module.verify_presentation(raw.presentation, question)})


# ==============================================================
# 질문 원문에 없는 근거 문구의 사실은 버리고, 세트라는 단어는 코드가 찾는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_facts_without_a_real_quote_are_dropped(package):
    module = load(package, "question_analysis_service")
    question = "햇빛가리개와 커버를 한 상자에 담아 소매로 팔면 어떻게 분류하나요?"
    kept = module.verify_presentation(module.Presentation(packaging="together", packaging_quote="한 상자에 담아"), question)
    assert kept.packaging == "together" and kept.packaging_quote == "한 상자에 담아"

    invented = module.verify_presentation(module.Presentation(packaging="separate", packaging_quote="각각 따로 포장",
                                                              direct_sale="yes", direct_sale_quote="그대로 판매",
                                                              common_purpose="유모차 보호"), question)
    assert invented.packaging == "not_stated" and invented.packaging_quote == ""
    assert invented.direct_sale == "not_stated" and invented.common_purpose == ""


@pytest.mark.parametrize("package", PACKAGES)
def test_a_model_claim_without_any_quote_is_not_accepted(package):
    module = load(package, "question_analysis_service")
    claimed = module.Presentation(packaging="together")
    assert module.verify_presentation(claimed, "햇빛가리개와 커버를 수출합니다").packaging == "not_stated"


@pytest.mark.parametrize("package", PACKAGES)
def test_set_word_is_detected_by_code_and_is_only_a_fact(package):
    module = load(package, "question_analysis_service")
    assert module.verify_presentation(module.Presentation(set_word=False), "햇빛가리개와 커버 세트를 수출하면?").set_word is True
    assert module.verify_presentation(module.Presentation(set_word=True), "햇빛가리개를 수출하면?").set_word is False


# ==============================================================
# 시나리오별 유형·규정·확정 상태
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_single_item_gets_rule_1_only_and_no_questions(package):
    service = load(package, "trade_classification_service")
    judgment = service.judge(analysis_of(package, "햇빛가리개를 베트남에 수출하면?", ["햇빛가리개"]))
    assert (judgment["kind"], judgment["stance"], judgment["questions"]) == ("single", "DETERMINED", [])
    assert judgment["rule_units"] == [RULE_1]


@pytest.mark.parametrize("package", PACKAGES)
def test_separately_packed_items_do_not_get_rule_3(package):
    service = load(package, "trade_classification_service")
    question = "햇빛가리개와 커버를 각각 따로 포장해 수출합니다. 분류는?"
    judgment = service.judge(analysis_of(package, question, ["햇빛가리개", "커버"], packaging="separate", packaging_quote="각각 따로 포장해"))
    assert judgment["kind"] == "separate" and judgment["stance"] == "DETERMINED"
    assert RULE_3 not in judgment["rule_units"]


@pytest.mark.parametrize("package", PACKAGES)
def test_two_components_with_the_word_set_only_needs_information(package):
    service = load(package, "trade_classification_service")
    judgment = service.judge(analysis_of(package, "햇빛가리개와 커버 세트를 수출하면 어떤 품목인가요?", ["햇빛가리개", "커버"]))
    assert judgment["kind"] == "insufficient" and judgment["stance"] == "NEED_INFO"
    assert service.ASK_PACKAGING in judgment["questions"] and RULE_3 in judgment["rule_units"]


@pytest.mark.parametrize("package", PACKAGES)
def test_listing_two_items_without_set_facts_does_not_ask_extra_questions(package):
    service = load(package, "trade_classification_service")
    judgment = service.judge(analysis_of(package, "햇빛가리개와 커버 관세는?", ["햇빛가리개", "커버"]))
    assert (judgment["kind"], judgment["stance"], judgment["questions"]) == ("separate", "DETERMINED", [])       # 구성품마다 통칙 제1호로 분류
    assert RULE_3 not in judgment["rule_units"]


@pytest.mark.parametrize("package", PACKAGES)
def test_goods_classified_by_rule_1_never_need_rule_3(package):
    service = load(package, "trade_classification_service")
    for question, components in [("HS 8708.99 관세율은?", []), ("햇빛가리개를 수출하면?", ["햇빛가리개"])]:
        judgment = service.judge(analysis_of(package, question, components))
        assert judgment["stance"] == "DETERMINED" and RULE_3 not in judgment["rule_units"]


@pytest.mark.parametrize("package", PACKAGES)
def test_retail_set_candidate_is_never_confirmed_even_with_all_facts(package):
    service = load(package, "trade_classification_service")
    question = "햇빛가리개와 커버를 하나의 소매 포장에 담아 재포장 없이 소비자에게 그대로 판매하며, 유모차 보호를 위해 구성했습니다."
    judgment = service.judge(analysis_of(package, question, ["햇빛가리개", "커버"], packaging="together", packaging_quote="하나의 소매 포장에 담아",
                                         direct_sale="yes", direct_sale_quote="재포장 없이 소비자에게 그대로 판매",
                                         common_purpose="유모차 보호를 위해 구성"))
    assert judgment["kind"] == "set_candidate" and judgment["stance"] == "CONDITIONAL"
    assert judgment["questions"] == [] and service.NOTE_SET in judgment["notes"]                       # 사실은 다 있어도 공식 요건 자료 전에는 확정하지 않음
    assert judgment["rule_units"] == [RULE_1, RULE_3]


@pytest.mark.parametrize("package", PACKAGES)
def test_set_candidate_asks_for_the_missing_sales_facts(package):
    service = load(package, "trade_classification_service")
    question = "햇빛가리개와 커버를 하나의 소매 포장에 담아 수출합니다."
    judgment = service.judge(analysis_of(package, question, ["햇빛가리개", "커버"], packaging="together", packaging_quote="하나의 소매 포장에 담아"))
    assert judgment["questions"] == [service.ASK_DIRECT_SALE, service.ASK_PURPOSE]


@pytest.mark.parametrize("package", PACKAGES)
def test_physically_joined_product_is_composite_and_conditional(package):
    service = load(package, "trade_classification_service")
    question = "햇빛가리개와 커버가 봉제로 붙어 하나의 제품입니다."
    judgment = service.judge(analysis_of(package, question, ["햇빛가리개", "커버"], packaging="joined", packaging_quote="봉제로 붙어 하나의 제품"))
    assert (judgment["kind"], judgment["stance"]) == ("composite", "CONDITIONAL")
    assert judgment["rule_units"] == [RULE_1, RULE_2, RULE_3] and service.ASK_ESSENTIAL in judgment["questions"]


@pytest.mark.parametrize("package", PACKAGES)
def test_unassembled_goods_get_rule_2_and_a_completeness_question(package):
    service = load(package, "trade_classification_service")
    question = "분해된 상태로 햇빛가리개를 수출합니다."
    judgment = service.judge(analysis_of(package, question, ["햇빛가리개"], packaging="unassembled", packaging_quote="분해된 상태"))
    assert (judgment["kind"], judgment["stance"]) == ("unassembled", "CONDITIONAL")
    assert RULE_2 in judgment["rule_units"] and service.ASK_COMPLETE in judgment["questions"]


@pytest.mark.parametrize("package", PROJECTS)
def test_comparison_and_concept_questions_in_project_packages(package):
    module = load(package, "question_analysis_service")
    service = load(package, "trade_classification_service")
    compare = module.QuestionAnalysis(components=["햇빛가리개", "커버"], compare_targets=["햇빛가리개", "커버"],
                                      presentation=module.Presentation(set_word=True))
    assert service.judge(compare)["kind"] == "comparison" and RULE_3 not in service.judge(compare)["rule_units"]
    concept = module.QuestionAnalysis(question_kind="concept", components=["a", "b"])
    judgment = service.judge(concept)
    assert (judgment["kind"], judgment["rule_units"], judgment["stance"]) == ("concept", [], "DETERMINED")


# ==============================================================
# 확정 상태가 아닐 때 확정 어조를 막고, 사례 소개·조건부 설명은 통과시킨다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_confirming_wording_is_flagged_only_when_not_determined(package):
    service = load(package, "trade_classification_service")
    conditional = service.judge(analysis_of(package, "햇빛가리개와 커버 세트를 수출하면?", ["햇빛가리개", "커버"]))
    determined = service.judge(analysis_of(package, "햇빛가리개를 수출하면?", ["햇빛가리개"]))
    assertive = "질문하신 상품은 세트로 분류됩니다. [CASE:376]"
    assert service.check_stance_wording(assertive, conditional) != [] and service.check_stance_wording(assertive, determined) == []
    soft = ["공식 결정 사례에서는 하나로 분류했습니다. [CASE:376]", "하나의 소매 포장으로 함께 판매하면 세트로 분류될 수 있습니다.",
            "각각 따로 포장하면 구성품마다 나눠 분류하는 경우가 있습니다."]

    soft.append("통칙 제3호는 세트를 구성품 중 성격을 정하는 것에 따라 하나의 호로 분류합니다.")             # 질문 물품이 아닌 일반 규칙 설명
    for sentence in soft:
        assert service.check_stance_wording(sentence, conditional) == [], sentence


# ==============================================================
# 답변 입력과 HS 선택 입력에 판단 조건이 실제로 전달된다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_answer_prompt_carries_the_judgment_block_and_new_rules(package):
    answer = load(package, "trade_answer_service")
    service = load(package, "trade_classification_service")
    judgment = service.judge(analysis_of(package, "햇빛가리개와 커버 세트를 수출하면?", ["햇빛가리개", "커버"]))
    messages = answer.TradeAnswerService(client=None).build_prompt("질문", [], [], [], judgment=judgment)
    assert "[판단 조건]" in messages[1].content and "NEED_INFO" in messages[1].content and service.ASK_PACKAGING in messages[1].content
    assert "구성품마다(통칙 제1호 기준) 가능한 HS 후보" in messages[0].content                         # 정보 부족이어도 후보·근거·세율을 함께 제공
    assert "확정 상태가 DETERMINED 이면" in messages[0].content and "확정 상태가 CONDITIONAL 이면" in messages[0].content
    plain = answer.TradeAnswerService(client=None).build_prompt("질문", [], [], [])
    assert "[판단 조건]" not in plain[1].content


@pytest.mark.parametrize("package", PACKAGES)
def test_hs_prompt_no_longer_picks_a_whole_set_from_a_similar_case_alone(package):
    search = load(package, "trade_search_service")
    assert "[질문에 적힌 포장·결합 사실]에 그런 내용이 없으면" in search.HS_PROMPT
    assert not hasattr(search, "SET_RULE")                                                              # 구성품 개수로 통칙 제3호를 붙이던 상수 제거


def test_project_classification_files_are_identical_and_simple_ones_differ_only_by_two_branches():
    first = load("simple_project", "trade_classification_service").__file__
    second = load("simple_project_graph", "trade_classification_service").__file__
    assert open(first, "rb").read() == open(second, "rb").read()
    simple = open(load("simple", "trade_classification_service").__file__, encoding="utf-8").read()
    assert open(load("simple_graph", "trade_classification_service").__file__, encoding="utf-8").read() == simple
    assert "question_kind" not in simple and "compare_targets" not in simple
