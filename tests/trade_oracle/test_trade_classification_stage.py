"""네 패키지의 분류 단계 상태와 단계 전환을 외부 접속 없이 확인한다.

모델 응답은 시험용으로 정한 값이고(2026-12-24 사용자 승인), 품명 행·규정 청크도 시험용 몇 행이다. 그래서 실제 모델이 번호를
얼마나 맞게 고르는지는 여기서 검증하지 않는다. 확인하는 것은 코드가 정하는 규칙이다.
  - 물품 사실이 확인되고 남은 조건이 없을 때만 다음 단계로 넘어가는지, 번호가 하나라는 이유로 끝내지 않는지
  - 모름·답 수정·대화 횟수 초과·검증 실패를 어떻게 다루는지, 세트·결합 물품과 구성품 참고 번호를 구분하는지
  - 사용자에게 번호나 법 해석을 묻지 않는지, 화면 번호 표기가 한 함수로 나오는지
"""

from types import SimpleNamespace

import pytest

from test_trade_rule_navigation import CHUNKS, FakeModel, analysis, chunk, module

PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]


@pytest.fixture(autouse=True)
def navigation_on(monkeypatch):
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")


def heading(code: str, name: str, parent: str) -> dict:
    return {"hs_code": code, "name_ko": name, "name_en": name, "heading_name_ko": parent, "edition_label": "HSK 2026", "edition_end_date": None}


KITCHEN, AIR = "플라스틱으로 만든 식탁용품ㆍ주방용품", "텐트와 캠프용품"
HEADINGS = [heading("392410", "식탁용품과 주방용품", KITCHEN), heading("392490", "기타", KITCHEN), heading("392690", "기타", "플라스틱으로 만든 그 밖의 제품"),
            heading("630640", "공기 매트리스", AIR), heading("630690", "기타", AIR), heading("841480", "기타", "공기펌프"),
            heading("880621", "최대이륙중량이 250그램 이하인 것", "무인기"), heading("880622", "최대이륙중량이 250그램 초과 7킬로그램 이하인 것", "무인기"),
            heading("950300", "그 밖의 완구", "완구"), heading("940490", "기타", "매트리스 서포트와 침구")]
NATIONALS = {"392410": [("3924100000", "식탁용품과 주방용품")], "392490": [("3924901000", "가정용품"), ("3924909000", "기타")], "392690": [("3926909000", "기타")],
             "630640": [("6306401000", "면으로 만든 것"), ("6306409000", "기타")], "630690": [("6306900000", "기타")], "841480": [("8414809000", "기타")],
             "880621": [("8806210000", "최대이륙중량이 250그램 이하인 것")], "880622": [("8806220000", "최대이륙중량이 250그램 초과인 것")],
             "950300": [("9503003900", "기타")], "940490": [("9404900000", "기타")]}
RULE_3 = "통칙 제2호나목이나 그 밖의 이유로 동일한 물품이 둘 이상의 호로 분류되는 것으로 볼 수 있는 경우 본질적인 특성을 부여하는 재료나 구성요소로 이루어진 물품으로 보아 분류한다."
RULES = [*CHUNKS, chunk(21, "해석에 관한 통칙 제3호", RULE_3), chunk(22, "제63류 주", "1. 제1절은 제품으로 된 물품에만 적용한다."),
         chunk(23, "제88류 주", "1. 무인기란 조종사가 탑승하지 않고 비행하도록 설계된 항공기를 말한다.")]


# ==============================================================
# 대화 한 건을 차례대로 돌리는 시험 도구: 규정 단계 → 소호 → 단계 전환까지 실제 코드를 쓰고 모델 응답만 정해 둠
# ==============================================================
class Talk:

    def __init__(self, package: str, monkeypatch, question: str, *, nationals: dict | None = None, notices: list | None = None, **values):
        self.package, self.question = package, question
        self.search_module, self.nav, self.stage = (module(package, name) for name in
                                                   ("trade_search_service", "trade_rule_navigation_service", "trade_classification_stage_service"))
        self.model = FakeModel(package)

        for target in (self.search_module, self.nav, self.stage):
            monkeypatch.setattr(target, "ask_structured", self.model)
        self.search = self.search_module.TradeSearchService(object(), SimpleNamespace())
        self.search._corpus = self.search_module.Corpus(RULES, HEADINGS)
        self.analysis = analysis(package, **values)
        self.nationals = NATIONALS | (nationals or {})
        self.notices = notices or []
        self.case, self.choices = None, {}

    # 다음 차례를 돌림: answers 는 {질문 순서(1부터): 보기 순서 또는 "모름"}
    def turn(self, answers: dict | None = None, said: str = "", verified: bool = True, **models):
        self.model.answers = {name: list(rows) for name, rows in models.items()}
        self.model.calls.clear()

        if self.case:
            picked = {f"Q{number}": value for number, value in (answers or {}).items()}
            self.choices = self.stage.answer_choices(self.case, self.choices, picked, None, said)
            self.choices = self.nav.with_said(object(), self.choices)
        asked = self.nav.question_with_facts(self.question, self.choices)
        navigator = self.nav.RuleNavigator(object(), HEADINGS, RULES, lambda query: [])
        path = navigator.navigate(asked, self.analysis, self.choices)
        judgment = module(self.package, "trade_classification_service").judge(self.analysis)
        service = self.stage.ClassificationStageService(object(), HEADINGS, self.sixes, self.national_rows)
        result = service.run(asked, self.analysis, judgment, self.choices, path,
                             lambda rule_path: self.search.select_sixes(asked, self.analysis, [], rule_path, self.choices),
                             lambda: navigator.navigate(asked, self.analysis, self.choices, fresh=True), self.notices)
        self.rows = result.rows
        self.case = self.stage.finish_case(result.case, verified, result.rows)
        return self.case

    def sixes(self, codes):
        return {code: [{"code": row["hs_code"], "name": row["name_ko"]} for row in HEADINGS if row["hs_code"].startswith(code)] for code in codes}

    def national_rows(self, codes):
        return {code: [{"code": hsk, "name": name} for hsk, name in self.nationals[code]] for code in codes if code in self.nationals}

    @property
    def called(self) -> list[str]:
        return [name for name, _ in self.model.calls]


def chapters(*codes: str) -> dict:
    return {"chapters": [{"chapter": code, "reason": "이름이 맞음"} for code in codes]}


def step(*picks: tuple, questions: list | None = None, **more) -> dict:
    return {"notes": [], "headings": [{"heading": code, "component": component, "reason": "이름이 맞음", "quote": "", "fact_quote": quote}
                                      for code, component, quote in picks], "questions": questions or []} | more


def ask(question: str, yes: tuple[str, str], no: tuple[str, str], component: str = "") -> dict:
    return {"question": question, "yes_fact": yes[0], "yes_heading": yes[1], "no_fact": no[0], "no_heading": no[1], "component": component, "axis": "기타"}


def options(question: str, *rows: tuple[str, str], component: str = "") -> dict:
    return {"question": question, "component": component, "axis": "기타", "options": [{"fact": fact, "code": code} for fact, code in rows]}


def six(*picks: tuple, questions: list | None = None, recheck: bool = False) -> dict:
    return {"candidates": [{"component": component, "hs6": code, "reason": "이름이 맞음", "quote": quote} for code, component, quote in picks],
            "questions": questions or [], "recheck": recheck}


def nation(*picks: tuple, questions: list | None = None) -> dict:
    return {"picks": [{"component": component, "code": code, "quote": quote, "reason": "이름이 맞음"} for code, component, quote in picks], "questions": questions or []}


def only(case: dict) -> dict:
    assert len(case["items"]) == 1
    return case["items"][0]


BOWL = "실리콘 반려동물 밥그릇"
FOR_PET = ask("반려동물에게 먹이를 주는 데 쓰나요?", ("반려동물 급식용이다", "3924"), ("장식용이다", "3926"))


def bowl(package, monkeypatch, question: str = "실리콘으로 만든 반려동물 밥그릇의 HS 코드는?", **more) -> Talk:
    return Talk(package, monkeypatch, question, goods=BOWL, components=[BOWL], **more)


# ==============================================================
# 실리콘 반려동물 밥그릇: 호 질문에 답한 뒤 소호가 하나로 정해지고 세번이 하나면 질문 없이 제안까지 간다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_silicone_pet_bowl_moves_one_stage_at_a_time(package, monkeypatch):
    talk = bowl(package, monkeypatch)
    item = only(talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "실리콘으로 만든"), ("3926", BOWL, ""), questions=[FOR_PET])],
                          HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert (item["stage"], item["status"], item["proposal"]) == ("HEADING", "ASKING", None)
    assert list(item["selected"]) == ["CHAPTER", "NOTE"] and [row["code"] for row in item["candidates"]] == ["3924", "3926"]
    assert [row["code"] for row in item["reference_candidates"]] == ["392410"]                                # 소호는 참고로만 남음
    assert [row["question"] for row in talk.case["questions"]] == [FOR_PET["question"]]

    item = only(talk.turn({1: 0}, RuleStep=[step(("3924", BOWL, "반려동물 급식용이다"))], HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert talk.called == ["RuleStep", "HsSelection"]                                                         # 류는 다시 고르지 않음
    assert (item["stage"], item["status"], item["proposal"]["hsk10"]) == ("DONE", "DONE", "3924100000")
    assert talk.case["questions"] == [] and item["selected"]["HEADING"]["facts"] == ["반려동물 급식용이다"]
    assert talk.case["history"] == [{"turn": 1, "question": FOR_PET["question"], "answer": "반려동물 급식용이다"}]


# ==============================================================
# 소형 드론: 중량을 모른다고 하면 두 소호가 남고 보류한다. 뒤에 중량을 알려 주면 소호부터 이어서 본다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_small_drone_unknown_weight_is_held_then_resumed(package, monkeypatch):
    weight = options("배터리를 포함해 날릴 때의 최대 무게가 250g 이하인가요?", ("최대이륙중량이 250g 이하이다", "880621"), ("최대이륙중량이 250g을 넘는다", "880622"))
    talk = Talk(package, monkeypatch, "카메라가 달린 소형 드론의 HS 코드는?", goods="소형 드론", components=["소형 드론"])
    item = only(talk.turn(ChapterSelection=[chapters("88")], RuleStep=[step(("8806", "소형 드론", "카메라가 달린 소형 드론"))],
                          HsSelection=[six(("880621", "소형 드론", ""), questions=[weight])]))
    assert (item["stage"], item["status"]) == ("SUBHEADING", "ASKING") and item["selected"]["HEADING"]["code"] == "8806"

    item = only(talk.turn({1: "모름"}, HsSelection=[six(("880621", "소형 드론", "소형 드론"))]))
    assert talk.called == ["HsSelection"]                                                                     # 호까지는 그대로 이어받음
    assert (item["status"], item["hold_reason"], item["proposal"]) == ("HELD", "UNKNOWN_FACT", None)          # 모델이 하나를 골라도 제안하지 않음
    assert [row["code"] for row in item["candidates"]] == ["880621", "880622"] and "SUBHEADING" not in item["selected"]
    assert item["conditions"][0]["status"] == "UNKNOWN" and talk.case["questions"] == []

    item = only(talk.turn(said="최대 무게는 249g이에요",
                          SaidSplit=[{"facts": ["최대이륙중량은 249g이다"], "questions": [], "unknowns": [], "resolves": [weight["question"]]}],
                          ChapterSelection=[chapters("88")], RuleStep=[step(("8806", "소형 드론", "소형 드론"))],
                          HsSelection=[six(("880621", "소형 드론", "최대이륙중량은 249g이다"))]))
    assert item["proposal"]["hsk10"] == "8806210000" and talk.case["unknowns"] == []


# ==============================================================
# 캠핑용 자동 공기 매트리스: 류가 갈리면 류 단계에서 묻고, 세번이 여러 개면 재질을 묻는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_self_inflating_mattress_asks_facts_down_to_the_national_code(package, monkeypatch):
    goods = "캠핑용 자동 공기 매트리스"
    skin = ask("겉감이 방직용 섬유 직물인가요?", ("겉감이 방직용 섬유 직물이다", "6306"), ("겉감이 플라스틱 시트이다", "3926"))
    fiber = options("겉감 섬유는 무엇인가요?", ("겉감이 면이다", "6306401000"), ("겉감이 폴리에스터이다", "6306409000"))
    talk = Talk(package, monkeypatch, "캠핑용 자동 공기 매트리스를 수입하려고 해요", goods=goods, components=[goods])
    item = only(talk.turn(ChapterSelection=[chapters("63", "39")], RuleStep=[step(("6306", goods, "캠핑용"), ("3926", goods, ""), questions=[skin])],
                          HsSelection=[six(("630640", goods, "공기 매트리스"))]))
    assert (item["stage"], item["status"], item["selected"]) == ("CHAPTER", "ASKING", {})
    assert [row["code"] for row in item["candidates"]] == ["39", "63"]

    item = only(talk.turn({1: 0}, RuleStep=[step(("6306", goods, "겉감이 방직용 섬유 직물이다"))], HsSelection=[six(("630640", goods, "공기 매트리스"))],
                          NationalStep=[nation(("6306401000", goods, ""), ("6306409000", goods, ""), questions=[fiber])]))
    assert (item["stage"], item["status"], item["selected"]["SUBHEADING"]["code"]) == ("NATIONAL", "ASKING", "630640")

    item = only(talk.turn({1: 1}, NationalStep=[nation(("6306409000", goods, "겉감이 폴리에스터이다"))]))
    assert talk.called == ["NationalStep"] and item["proposal"]["hsk10"] == "6306409000"                      # 앞 단계는 다시 부르지 않음


# ==============================================================
# 후보가 하나여도 근거 사실이 질문·답에 없으면 넘어가지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_single_candidate_without_a_stated_fact_does_not_pass(package, monkeypatch):
    talk = bowl(package, monkeypatch)
    item = only(talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "전자레인지에 쓸 수 있다"))],
                          HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert (item["stage"], item["status"], item["hold_reason"], item["proposal"]) == ("HEADING", "HELD", "NO_FACT_GROUND", None)


# ==============================================================
# HS6 하나 + HSK10 하나라도 남은 조건이 있으면 최종 제안이 아니다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_one_six_and_one_national_still_wait_for_an_open_condition(package, monkeypatch):
    use = options("음식을 담는 그릇인가요?", ("음식을 담는 그릇이다", "392410"), ("음식을 담지 않는 생활용품이다", "392490"))
    talk = bowl(package, monkeypatch)
    item = only(talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("392410", BOWL, "밥그릇"), questions=[use])]))
    assert (item["stage"], item["status"], item["proposal"]) == ("SUBHEADING", "ASKING", None)


# ==============================================================
# HS6 하나 + HSK10 여러 개: 모델이 하나를 못 고르고 질문도 없으면 보류하고 목록을 남긴다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_many_national_codes_without_a_fact_are_held(package, monkeypatch):
    talk = bowl(package, monkeypatch)
    item = only(talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("392490", BOWL, "밥그릇"))],
                          NationalStep=[nation()]))
    assert (item["stage"], item["status"], item["proposal"]) == ("NATIONAL", "HELD", None)
    assert [row["code"] for row in item["candidates"]] == ["3924901000", "3924909000"]


# ==============================================================
# 세번 0개·조회 실패를 구분해 보류한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_missing_national_codes_and_lookup_failure_are_different(package, monkeypatch):
    models = {"ChapterSelection": [chapters("39")], "RuleStep": [step(("3924", BOWL, "밥그릇"))], "HsSelection": [six(("392410", BOWL, "밥그릇"))]}
    empty = only(bowl(package, monkeypatch, nationals={"392410": []}).turn(**models))
    assert (empty["stage"], empty["hold_reason"]) == ("NATIONAL", "NO_HSK")
    talk = bowl(package, monkeypatch)

    def broken(codes):
        raise RuntimeError("연결 끊김")
    talk.national_rows = broken
    assert only(talk.turn(**models))["hold_reason"] == "LOOKUP_FAILED"


# ==============================================================
# 기존 답 수정: 앞 사실이 빠지면 류부터 다시 보고, 앞 사실로 고른 번호는 남지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_corrected_answer_restarts_and_clears_lower_stages(package, monkeypatch):
    talk = bowl(package, monkeypatch, "반려동물 밥그릇의 HS 코드는?")
    talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET])], HsSelection=[six()])
    talk.turn({1: 0}, RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("392410", BOWL, "밥그릇"))])
    assert only(talk.case)["status"] == "DONE"
    item = only(talk.turn(said="다시 보니 장식용이에요",
                          SaidSplit=[{"facts": ["장식용 소품이다"], "questions": [], "unknowns": [], "replaces": ["반려동물 급식용이다"]}],
                          ChapterSelection=[chapters("39")], RuleStep=[step(("3926", BOWL, "장식용 소품이다"))], HsSelection=[six(("392690", BOWL, "장식용 소품이다"))]))
    assert talk.called[:2] == ["SaidSplit", "ChapterSelection"] and talk.case["facts"] == ["장식용 소품이다"]
    assert item["selected"]["HEADING"]["code"] == "3926" and item["proposal"]["hsk10"] == "3926909000"
    assert talk.choices["turn_changes"] and "반려동물 급식용이다" in talk.choices["turn_changes"][0]


# ==============================================================
# 새 사실이 앞 단계와 맞지 않다고 하면(recheck) 류부터 한 번만 다시 본다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_recheck_goes_back_to_the_rules_once(package, monkeypatch):
    use = options("음식을 담는 그릇인가요?", ("음식을 담는 그릇이다", "392410"), ("벽에 거는 장식품이다", "392490"))
    talk = bowl(package, monkeypatch)
    talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("392410", BOWL, "밥그릇"), questions=[use])])
    item = only(talk.turn({1: 1}, ChapterSelection=[chapters("39")], RuleStep=[step(("3926", BOWL, "벽에 거는 장식품이다"))],
                          HsSelection=[six(recheck=True), six(("392690", BOWL, "벽에 거는 장식품이다"))]))
    assert talk.called == ["HsSelection", "ChapterSelection", "RuleStep", "HsSelection"]
    assert item["selected"]["HEADING"]["code"] == "3926"


# ==============================================================
# 최대 대화 횟수: 확인할 사실이 남았으면 완료가 아니라 보류로 끝난다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_turn_limit_ends_in_hold_not_in_done(package, monkeypatch):
    talk = bowl(package, monkeypatch)
    limit = importlib_config(package).RULE_MAX_FOLLOWUPS

    facts = [("뚜껑이 달려 있다", "뚜껑이 없다"), ("바닥에 미끄럼 방지 처리를 했다", "바닥이 매끈하다"), ("벽면에 고정한다", "바닥에 놓고 쓴다"),
             ("음식을 직접 담는다", "장식만 한다"), ("접어서 휴대한다", "접히지 않는다"), ("손잡이가 두 개이다", "손잡이가 보이지 않는다")]

    for number in range(limit + 1):
        question = ask(f"확인 {number}: {facts[number][0]}고 볼 수 있나요?", (facts[number][0], "3924"), (facts[number][1], "3926"))
        item = only(talk.turn({1: 0} if number else None, ChapterSelection=[chapters("39")],
                              RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[question])], HsSelection=[six(("392410", BOWL, "밥그릇"))]))
        assert item["status"] == ("ASKING" if number < limit else "HELD")
    assert item["hold_reason"] == "TURN_LIMIT" and item["proposal"] is None and talk.case["questions"] == []


def importlib_config(package: str):
    import importlib
    return importlib.import_module(f"trade_compliance_assistant.{package}.config")


SET_VALUES = {"goods": "캠핑 매트리스 세트", "components": ["공기 매트리스", "공기펌프"], "topics": ["classification"]}
SHARED_PACK = {"packaging": "together", "packaging_quote": "한 상자에 함께 담아", "direct_sale": "yes", "direct_sale_quote": "그대로 판매",
               "common_purpose": "캠핑 취침용"}
SET_QUESTION = "공기 매트리스와 공기펌프를 한 상자에 함께 담아 소비자에게 그대로 판매하는 캠핑 취침용 세트의 HS 코드는?"


def set_talk(package, monkeypatch, question: str = SET_QUESTION, pack: dict | None = None, **more) -> Talk:
    return Talk(package, monkeypatch, question, presentation=SHARED_PACK if pack is None else pack, **(SET_VALUES | more))


SET_STEP = [("6306", "전체", "캠핑 취침용"), ("6306", "공기 매트리스", "공기 매트리스"), ("8414", "공기펌프", "공기펌프")]
SET_SIX = six(("630640", "전체", "공기 매트리스"), ("630640", "공기 매트리스", "공기 매트리스"), ("841480", "공기펌프", "공기펌프"))
FABRIC = nation(("6306409000", "전체", "공기 매트리스"), ("6306409000", "공기 매트리스", "공기 매트리스"))


# ==============================================================
# 세트상품: 같은 고시가 없어도 통칙 원문과 적힌 사실이 있으면 전체 번호를 제안하고, 구성품 번호는 참고로만 둔다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_set_is_proposed_from_rule_text_and_facts_without_a_same_notice(package, monkeypatch):
    whole = {"rule": 3, "rule_quote": "본질적인 특성을 부여하는 재료나 구성요소로 이루어진 물품으로 보아 분류한다", "fact_quotes": ["캠핑 취침용"]}
    talk = set_talk(package, monkeypatch)
    case = talk.turn(ChapterSelection=[chapters("63", "84")], RuleStep=[step(*SET_STEP, whole=whole)], HsSelection=[SET_SIX], NationalStep=[FABRIC])
    whole_item, *parts = case["items"]
    assert (whole_item["role"], whole_item["proposal"]["hsk10"]) == ("WHOLE", "6306409000")
    assert any("통칙 제3호 적용" in text for text in whole_item["rules"])
    assert [(row["name"], row["reference_only"], row["proposal"]) for row in parts] == [("공기 매트리스", True, None), ("공기펌프", True, None)]
    assert parts[1]["selected"]["HEADING"]["code"] == "8414" and "참고" in parts[1]["hold_text"]               # 구성품은 참고 번호까지만
    assert "본질적인 특성" in talk.model.calls[1][1]                                                            # 통칙 원문이 모델 입력에 들어감


# ==============================================================
# 복합물품: 통칙은 맞지만 적용할 사실이 없으면 구조·비중을 묻고, 규정만으로 정하기 어려우면 전체 번호를 보류한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_composite_goods_ask_for_facts_or_hold_the_whole(package, monkeypatch):
    pack = {"packaging": "joined", "packaging_quote": "공기펌프가 붙어 있는"}
    question = "공기펌프가 붙어 있는 공기 매트리스의 HS 코드는?"
    quote = "본질적인 특성을 부여하는 재료나 구성요소로 이루어진 물품으로 보아 분류한다"
    models = {"ChapterSelection": [chapters("63", "84")], "HsSelection": [SET_SIX], "NationalStep": [FABRIC]}
    asked = set_talk(package, monkeypatch, question, pack)
    item = asked.turn(RuleStep=[step(*SET_STEP[:1], *SET_STEP[1:], whole={"rule": 3, "rule_quote": quote, "facts_missing": True})], **models)["items"][0]
    assert item["status"] == "ASKING" and item["proposal"] is None and len(asked.case["questions"]) == 1
    assert not module(package, "trade_rule_navigation_service").asks_legal_judgment(asked.case["questions"][0]["question"])

    held = set_talk(package, monkeypatch, question, pack)
    models = {"ChapterSelection": [chapters("63", "84")], "HsSelection": [SET_SIX], "NationalStep": [FABRIC]}
    case = held.turn(RuleStep=[step(*SET_STEP, whole={"rule": 0})], **models)
    assert (case["items"][0]["status"], case["items"][0]["hold_reason"]) == ("HELD", "RULE_INSUFFICIENT")
    assert case["items"][2]["selected"]["HEADING"]["code"] == "8414" and case["items"][2]["reference_only"]    # 구성품 참고 결과는 따로 남음


# ==============================================================
# 지어낸 통칙 인용이나 질문에 없는 사실로는 전체 번호를 제안하지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("whole", [{"rule": 3, "rule_quote": "지어낸 통칙", "fact_quotes": ["캠핑 취침용"]},
                                   {"rule": 3, "rule_quote": "본질적인 특성을 부여하는", "fact_quotes": ["매트리스 값이 훨씬 비싸다"]}])
def test_whole_judgment_needs_real_rule_and_fact_quotes(package, whole, monkeypatch):
    case = set_talk(package, monkeypatch).turn(ChapterSelection=[chapters("63", "84")], RuleStep=[step(*SET_STEP, whole=whole)],
                                               HsSelection=[SET_SIX], NationalStep=[FABRIC])
    assert case["items"][0]["proposal"] is None and case["items"][0]["status"] in ("HELD", "ASKING")


# ==============================================================
# 구성품별 분류: 따로 파는 물품은 각각 단계를 갖고, 한쪽이 막혀도 다른 쪽은 제안한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_separate_goods_keep_their_own_stage(package, monkeypatch):
    talk = set_talk(package, monkeypatch, "공기 매트리스와 공기펌프를 각각 따로 포장해 팔아요. HS 코드는?",
                    {"packaging": "separate", "packaging_quote": "각각 따로 포장해"})
    fiber = options("겉감 섬유는 무엇인가요?", ("겉감이 면이다", "6306401000"), ("겉감이 폴리에스터이다", "6306409000"), component="공기 매트리스")
    case = talk.turn(ChapterSelection=[chapters("63", "84")], RuleStep=[step(*SET_STEP[1:])], HsSelection=[six(*[(r["hs6"], r["component"], r["quote"]) for r in SET_SIX["candidates"][1:]])],
                     NationalStep=[nation(questions=[fiber])])
    mattress, pump = case["items"]
    assert (mattress["stage"], mattress["status"]) == ("NATIONAL", "ASKING") and pump["proposal"]["hsk10"] == "8414809000"
    assert [row["component"] for row in case["questions"]] == ["공기 매트리스"]


# ==============================================================
# 필수 정보 부족: 포장·판매 형태를 물품 사실로 묻고, 모른다고 하면 보류한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_missing_pack_facts_are_asked_as_facts(package, monkeypatch):
    talk = set_talk(package, monkeypatch, "공기 매트리스와 공기펌프 세트 HS 코드는?", {"set_word": True})
    models = {"ChapterSelection": [chapters("63", "84")], "RuleStep": [step(*SET_STEP[1:])], "HsSelection": [SET_SIX], "NationalStep": [FABRIC]}
    case = talk.turn(**models)
    assert case["items"][0]["status"] == "ASKING" and case["questions"]
    assert all(not option["code"] for option in case["questions"][0]["options"]) and len(case["questions"][0]["options"]) == 3
    case = talk.turn({number: "모름" for number in range(1, len(case["questions"]) + 1)}, **models)
    assert case["items"][0]["status"] == "HELD" and case["items"][0]["proposal"] is None


# ==============================================================
# 번호·법 해석을 묻는 질문은 사용자에게 보이지 않고, 확인할 조건으로 남아 제안을 막는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_legal_questions_are_not_shown_but_still_block(package, monkeypatch):
    legal = ask("이 물품은 제39류에 해당하나요?", ("제39류에 해당한다", "3924"), ("제39류에 해당하지 않는다", "3926"))
    item = only((talk := bowl(package, monkeypatch)).turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), questions=[legal])],
                                                         HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert talk.case["questions"] == [] and item["proposal"] is None and item["status"] == "HELD"


@pytest.mark.parametrize("text, legal", [("이 물품은 제39류에 해당하나요?", True), ("3924호로 볼까요?", True), ("HS 코드가 3924.10인가요?", True),
                                         ("본질적 특성은 무엇인가요?", True), ("통칙 제3호를 적용하나요?", True), ("주로 어떤 재질인가요?", False),
                                         ("무게가 250g 이하인가요?", False), ("2026년에 만든 제품인가요?", False), ("해상도가 1080p인가요?", False),
                                         ("소매용으로 포장했나요?", False), ("제1공장에서 만들었나요?", False)])
def test_legal_question_filter(text, legal):
    assert module("simple_project_graph", "rule_model").asks_legal_judgment(text) is legal


# ==============================================================
# 검색된 고시의 번호는 근거로만 남고 후보·선정 번호에 들어가지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_notice_codes_stay_in_the_evidence_area(package, monkeypatch):
    notice = {"id": "CASE:7", "kind": "case", "title": "물놀이 완구", "decision": {"entry_no": 7, "item_name": "물놀이 완구", "decided_hs6": ["950300"], "decided_codes": ["9503003900"]}}
    talk = bowl(package, monkeypatch, notices=[notice])
    item = only(talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("950300", BOWL, "밥그릇"), ("392410", BOWL, "밥그릇"))]))
    assert talk.case["evidence_codes"] == [{"code": "9503003900", "entry_no": 7, "name": "물놀이 완구"}]
    assert item["selected"]["SUBHEADING"]["code"] == "392410" and all(row["hs6"] != "950300" for row in talk.rows)


# ==============================================================
# 검증 실패: 번호가 좁혀졌어도 최종 제안으로 올리지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_failed_verification_keeps_the_number_but_not_the_proposal(package, monkeypatch):
    talk = bowl(package, monkeypatch)
    item = only(talk.turn(verified=False, ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert (item["status"], item["hold_reason"], item["proposal"]) == ("HELD", "VERIFY_FAILED", None)
    assert talk.stage.current_code(item) == "3924100000" and talk.stage.proposals(talk.case) == []
    assert talk.stage.national_picks(talk.case) == {"392410": "3924100000"}                                   # 세율은 잠정 번호로 볼 수 있음


# ==============================================================
# 번호 표기는 한 함수가 만들고, 정해지지 않은 자리는 □ 로 보인다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_masked_codes_follow_the_stage(package):
    util = module(package, "hs_code_util")
    assert [util.masked_code(code) for code in ("", "39", "3924", "392410", "3924100000")] == [
        "□□□□.□□-□□□□", "39□□.□□-□□□□", "3924.□□-□□□□", "3924.10-□□□□", "3924.10-0000"]

    text = "3924.10-0000으로 보입니다. 연번 7 고시는 9503.00-3900으로 결정했습니다."
    assert util.mask_text(text, 4) == "3924.□□-□□□□으로 보입니다. 연번 7 고시는 9503.00-3900으로 결정했습니다."
    assert util.mask_text("후보는 3924.10. 고시 연번 7은 3924.10 이고 HS 392410 입니다. 제3924호", 4) == (
        "후보는 3924.□□-□□□□. 고시 연번 7은 3924.10-□□□□ 이고 HS 3924.10-□□□□ 입니다. 제3924호")
    assert util.mask_text("후보는 3924.10-□□□□ 입니다.", 4) == "후보는 3924.□□-□□□□ 입니다."                     # 이미 채운 번호도 지금 단계까지만
    assert util.mask_text("3924.10-□□□□, 1234.56원, 12.50%", 10) == "3924.10-□□□□, 1234.56원, 12.50%"          # 이미 채운 번호와 금액은 그대로


# ==============================================================
# 상태는 그대로 JSON 으로 저장할 수 있고 □ 가 내부 값에 들어가지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_state_is_json_and_has_no_display_mark(package, monkeypatch):
    import json
    talk = bowl(package, monkeypatch)
    talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET])], HsSelection=[six()])
    text = json.dumps(talk.case, ensure_ascii=False)
    assert "□" not in text and json.loads(text) == talk.case
    assert "3924.□□" not in talk.stage.case_text(talk.case) and "현재 단계" in talk.stage.case_text(talk.case)


# ==============================================================
# 호가 둘로 갈렸는데 물어볼 사실이 없으면 번호를 고르게 하지 않고 보류한다. 모름으로 답해도 두 호가 그대로 남는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_two_headings_without_a_question_are_held_not_asked(package, monkeypatch):
    talk = bowl(package, monkeypatch)
    item = only(talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""))],
                          HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert (item["stage"], item["status"], item["hold_reason"], item["proposal"]) == ("HEADING", "HELD", "NEED_FACT", None)
    assert [row["code"] for row in item["candidates"]] == ["3924", "3926"] and talk.case["questions"] == []
    talk = bowl(package, monkeypatch)
    talk.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET])],
              HsSelection=[six(("392410", BOWL, "밥그릇"))])
    item = only(talk.turn({1: "모름"}, RuleStep=[step(("3924", BOWL, "밥그릇"))], HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert (item["status"], item["hold_reason"]) == ("HELD", "UNKNOWN_FACT") and {row["code"] for row in item["candidates"]} == {"3924", "3926"}


# ==============================================================
# 사용자의 답이 가리킨 번호를 모델이 빼도 후보에 남겨, 모델이 고른 다른 번호로 조용히 끝나지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_number_led_by_an_answer_is_not_dropped_silently(package, monkeypatch):
    use = options("음식을 담는 그릇인가요?", ("음식을 담는 그릇이다", "392410"), ("음식을 담지 않는 생활용품이다", "392490"))
    talk = bowl(package, monkeypatch)
    first = {"ChapterSelection": [chapters("39")], "RuleStep": [step(("3924", BOWL, "밥그릇"))]}
    talk.turn(**first, HsSelection=[six(("392410", BOWL, "밥그릇"), questions=[use])])
    item = only(talk.turn({1: 1}, HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert item["stage"] == "SUBHEADING" and item["proposal"] is None
    assert {row["code"] for row in item["candidates"]} == {"392410", "392490"}
