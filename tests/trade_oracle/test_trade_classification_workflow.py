"""분류 상태가 Workflow·Controller 전체를 지나 결과까지 가는지 확인한다.

모델 응답은 시험용으로 정한 값이다(2026-12-24 사용자 승인). 앞쪽은 외부 접속 없이 Workflow 를 돌리고, 뒤쪽은 실제 Oracle·Neo4j 를
읽기 전용으로 조회해 Controller 전체를 돌린다. 실제 모델이 번호를 얼마나 맞게 고르는지는 검증하지 않는다.
"""

import os
from importlib import import_module
from types import SimpleNamespace

import pytest
from streamlit.testing.v1 import AppTest

from test_trade_classification_stage import (BOWL, FOR_PET, HEADINGS, NATIONALS, RULES, ask, chapters, nation, only, options, six, step)
from test_trade_code_marks import drawn, leaks, screen
from test_trade_rule_navigation import (BASE, FakeGuard, FakeModel, FakePlanner, FakeProjectPlanner, FakeProjectPolicy, FakeRepository, analysis,
                                        module)

PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
PROJECTS = PACKAGES[2:]
QUESTION = "실리콘으로 만든 반려동물 밥그릇의 HS 코드는?"


@pytest.fixture(autouse=True)
def navigation_on(monkeypatch):
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")


# ==============================================================
# 정해 둔 판정을 차례로 돌려주는 검증 대역. 마지막 판정은 계속 쓴다
# ==============================================================
class Verdicts:

    def __init__(self, *verdicts: str):
        self.verdicts = list(verdicts)

    def review(self, state):
        verdict = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        return {"verdict": verdict, "problems": [] if verdict == "supported" else ["근거에 없는 문장"], "source": "llm"}


# ==============================================================
# Workflow 전체를 외부 접속 없이 실행. 모델 응답과 번호표만 시험용 값이고 노드·분기·상태는 실제 코드
#   반환: (마지막 State, 구조화 응답 모델 대역)
# ==============================================================
def run(package: str, monkeypatch, models: dict, *, answers=("후보는 3924.10 입니다. [RULE:11]",), verdicts=("supported",), guard=None, choices=None,
        evidence=(), on_generate=None, single=False, parts=(BOWL,)):
    names = ("trade_rule_navigation_service", "trade_search_service", "trade_classification_stage_service")
    model = FakeModel(package, **models)

    for name in names:
        monkeypatch.setattr(module(package, name), "ask_structured", model)
    search_module, answer_module = module(package, "trade_search_service"), module(package, "trade_answer_service")
    goods = analysis(package, goods=BOWL, components=list(parts), topics=["classification"],
                     presentation={"packaging": "not_stated" if single else "unassembled"})                      # 미조립 물품은 트리로 고르지 않음

    class Search(search_module.TradeSearchService):

        def find_evidence(self, *args, **kwargs):
            return {"evidence": list(evidence), "code_names": {}, "chunk_hits": []} | ({} if package in PROJECTS else {"restricted_data": []})

    class Repository(FakeRepository):

        def code_tree(self, policy, codes, as_of):
            sixes = [row for row in HEADINGS if row["hs_code"][:4] in codes]
            return [{"code": row["hs_code"], "parent": row["hs_code"][:4], "name": row["name_ko"]} for row in sixes] + [
                {"code": hsk, "parent": row["hs_code"], "name": name} for row in sixes for hsk, name in NATIONALS[row["hs_code"]]]

        def heading_sixes(self, policy, codes, as_of):
            return {code: [{"code": row["hs_code"], "name": row["name_ko"]} for row in HEADINGS if row["hs_code"].startswith(code)] for code in codes}

        def national_codes(self, policy, codes, as_of):
            return {code: [{"code": hsk, "name": name} for hsk, name in NATIONALS[code]] for code in codes}

    search = Search(object(), Repository(), FakeProjectPolicy())
    search._corpus = search_module.Corpus(RULES, HEADINGS)
    texts = list(answers)
    answer = answer_module.TradeAnswerService(object())
    monkeypatch.setattr(answer, "generate", lambda messages: (on_generate(messages) if on_generate else None) or
                        (texts.pop(0) if len(texts) > 1 else texts[0]))
    project: bool = package in PROJECTS
    planner = (FakeProjectPlanner if project else FakePlanner)(package)
    planner.client = object()
    plan = planner.plan
    monkeypatch.setattr(planner, "plan", lambda question: plan(question) | {"analysis": goods.model_dump()})
    parts = [planner, search] + ([SimpleNamespace()] if package.endswith("graph") else []) + [answer]
    parts += [Verdicts(*verdicts), guard or FakeGuard()] if project else []
    return module(package, "trade_workflow_service").TradeWorkflowService(*parts).run(QUESTION, choices=choices), model


WHOLE = {"rule": 3, "rule_quote": "본질적인 특성을 부여하는 재료나 구성요소로 이루어진 물품으로 보아 분류한다", "fact_quotes": ["밥그릇"]}
READY = {"ChapterSelection": [chapters("39")], "RuleStep": [step(("3924", BOWL, "밥그릇"), whole=WHOLE)], "HsSelection": [six(("392410", BOWL, "밥그릇"))]}


# ==============================================================
# 모든 단계가 정해지고 답변 검증을 통과하면 네 패키지 모두 최종 제안이 된다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_workflow_ends_with_a_proposal(package, monkeypatch):
    state, _ = run(package, monkeypatch, READY)
    item = only(state["classification"])
    assert state["status"] == "ANSWERED" and (item["status"], item["proposal"]["hsk10"]) == ("DONE", "3924100000")
    assert state["code_lists"]["nationals"] == {"392410": [{"code": "3924100000", "name": "식탁용품과 주방용품"}]}


# ==============================================================
# 물품 사실이 남으면 답변은 하되 최종 제안은 없고 질문이 상태에 남는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_workflow_keeps_the_question_when_a_fact_is_missing(package, monkeypatch):
    rule = step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET], whole=WHOLE)
    state, _ = run(package, monkeypatch, READY | {"RuleStep": [rule]})
    item = only(state["classification"])
    assert state["status"] == "ANSWERED" and (item["stage"], item["status"], item["proposal"]) == ("HEADING", "ASKING", None)
    assert [row["question"] for row in state["classification"]["questions"]] == [FOR_PET["question"]]


# ==============================================================
# 기준형: 답변에 근거 없는 번호가 있어 코드 검사에 걸리면 번호를 좁혔어도 보류한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES[:2])
def test_simple_code_check_failure_holds_the_proposal(package, monkeypatch):
    state, _ = run(package, monkeypatch, READY, answers=["후보는 8516.60 입니다. [RULE:11]"])
    item = only(state["classification"])
    assert state["status"] == "WITHHELD" and (item["status"], item["hold_reason"], item["proposal"]) == ("HELD", "VERIFY_FAILED", None)


# ==============================================================
# PROJECT: 첫 답변이 검증에 걸려 다시 쓴 답변이 통과하면 제안하고, 분류 판단은 다시 하지 않는다. 끝내 걸리면 보류한다
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
def test_project_recovery_keeps_the_state_and_a_final_failure_holds_it(package, monkeypatch):
    state, model = run(package, monkeypatch, READY, verdicts=("unsupported", "supported"))
    assert [entry["agent"] for entry in state["agent_log"]].count("answer_agent") == 2
    assert only(state["classification"])["status"] == "DONE" and [name for name, _ in model.calls].count("RuleStep") == 1

    state, _ = run(package, monkeypatch, READY, verdicts=("unsupported",))
    item = only(state["classification"])
    assert state["status"] == "WITHHELD" and (item["status"], item["hold_reason"], item["proposal"]) == ("HELD", "VERIFY_FAILED", None)
    assert item["selected"]["NATIONAL"]["code"] == "3924100000"                                           # 좁힌 번호는 참고로 남음


# ==============================================================
# PROJECT: 출력 안전성 검사에서 막히면 검증을 통과했어도 제안하지 않는다. 입력 검사에서 막히면 분류를 시작하지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
def test_guardrails_never_leave_a_proposal(package, monkeypatch):
    guard = FakeGuard()
    guard.check_output = lambda question, answer: {"status": "BLOCKED", "blocked_reason": "unsafe_output", "answer": "차단"}
    state, _ = run(package, monkeypatch, READY, guard=guard)
    item = only(state["classification"])
    assert state["status"] == "BLOCKED" and item["status"] == "HELD" and item["proposal"] is None

    guard = FakeGuard()
    guard.check_input = lambda question: {"status": "BLOCKED", "blocked_reason": "unsafe_input", "answer": "차단"}
    state, model = run(package, monkeypatch, READY, guard=guard)
    assert state["status"] == "BLOCKED" and not state.get("classification") and model.calls == []


# ==============================================================
# 물품 하나는 트리에서만 고른다. 옛 단계 판단(소호·세번 고르기)은 돌지 않고, 규정 검토도 한 번만 한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_single_goods_use_only_the_tree(package, monkeypatch):
    tree_service = module(package, "trade_candidate_tree_service")
    calls: list[str] = []

    def reply(client, schema, instruction, content):
        calls.append(schema.__name__)
        answers = {"WideHeadings": {"headings": [{"heading": "3924", "component": BOWL}]}, "ChapterSelection": chapters("39")}
        return schema.model_validate(answers[schema.__name__]) if schema.__name__ in answers else None
    monkeypatch.setattr(tree_service, "ask_structured", reply)
    monkeypatch.setattr(module(package, "trade_workflow_service"), "similar_cases", lambda search, query: {})
    state, model = run(package, monkeypatch, READY, single=True)
    case = state["classification"]
    assert state["status"] == "ANSWERED" and case["tree"]["nodes"] and case["questions"] == []
    assert calls.count("TreeStep") == 1 and len(calls) == len(set(calls))                                  # 같은 모델 호출을 되풀이하지 않음
    assert not {"RuleStep", "HsSelection", "NationalStep"} & {name for name, _ in model.calls}


# ==============================================================
# 호를 못 찾은 물품이 섞여 트리를 못 만들어도, 이미 끝난 규정 검토를 다시 하지 않고 그 결과로 판단만 알린다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_rules_are_read_once_when_the_tree_cannot_be_built(package, monkeypatch):
    workflow = module(package, "trade_workflow_service")
    visits: list[int] = []

    class Navigator(module(package, "trade_rule_navigation_service").RuleNavigator):

        def navigate(self, *args, **kwargs):
            visits.append(1)
            return super().navigate(*args, **kwargs)
    monkeypatch.setattr(workflow, "TreeRuleNavigator", lambda client, headings, chunks, search, *rest: Navigator(client, headings, chunks, search))
    state, _ = run(package, monkeypatch, READY, single=True, parts=[BOWL, "도자기 화분"])
    assert len(visits) == 1 and not state["classification"].get("tree") and len(state["classification"]["items"]) == 2


# 여기부터 실제 Oracle·Neo4j 읽기 전용 시험
needs_db = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1" or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
                              reason="실제 Oracle·Neo4j 읽기 전용 시험")
ENTRIES = {"simple": ("trade_controller", "answer_trade_question"), "simple_project": ("trade_controller", "answer_trade_question"),
           "simple_graph": ("trade_graph_controller", "answer_trade_graph_question"),
           "simple_project_graph": ("trade_graph_controller", "answer_trade_graph_question")}


# ==============================================================
# 실제 DB 를 읽는 Controller 로 대화를 이어 가는 도구. 검색 자료·품목번호표·세율·요건은 실제 값이고 모델 응답만 정해 둔다
# ==============================================================
class DbTalk:

    def __init__(self, package: str, monkeypatch, question: str, **found):
        import httpx2
        from openai import OpenAI
        from simple_project_mocks import MockLLM

        controller_name, function = ENTRIES[package]
        controller = import_module(f"{BASE}.{package}.controller.{controller_name}")
        self.stage = module(package, "trade_classification_stage_service")
        self.repository = controller.create_resources()[0]
        self.llm = MockLLM([0.01] * 1536)
        self.llm.analysis = {"search_query": found["goods"], "components": [found["goods"]], "topics": ["classification"],
                             "presentation": {"packaging": "unassembled", "packaging_quote": "조립하지 않은"}} | found              # 트리로 고르지 않는 물품
        client = OpenAI(api_key="mock-key", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(self.llm.handle)))
        monkeypatch.setattr(controller, "shared_resources", lambda: (self.repository, client))

        if package in PROJECTS:
            guard = module(package, "trade_guard_service").TradeGuardService
            monkeypatch.setattr(guard, "run_rails", lambda service, config, messages, rail: self.llm.rails.get((config, rail.value)))
        self.model = FakeModel(package)

        for name in ("trade_rule_navigation_service", "trade_search_service", "trade_classification_stage_service"):
            monkeypatch.setattr(module(package, name), "ask_structured", self.model)
        self.answer, self.question, self.result = getattr(controller, function), f"{question} 조립하지 않은 상태예요.", {}

    def turn(self, said: str = "", **models) -> dict:
        self.model.answers = {name: list(rows) for name, rows in models.items()}
        case, choices = self.result.get("classification"), None
        if case:
            choices = self.stage.answer_choices(case, self.result.get("choices"), said)
        self.result = self.answer(self.question, choices=choices)
        return self.result["classification"]


@pytest.fixture
def talk(monkeypatch):
    opened: list[DbTalk] = []

    def start(package: str, question: str, **found) -> DbTalk:
        opened.append(DbTalk(package, monkeypatch, question, **found))
        return opened[-1]

    yield start

    for item in opened:
        item.repository.close()


# ==============================================================
# 실리콘 반려동물 밥그릇: 호 질문 → 소호·세번까지, 세번이 하나면 질문 없이 끝나고 세율은 그 번호의 실제 값
# ==============================================================
@needs_db
@pytest.mark.parametrize("package", PACKAGES)
def test_db_silicone_pet_bowl(package, talk):
    chat = talk(package, "실리콘으로 만든 반려동물 밥그릇을 한국으로 수입할 때 HS 코드와 관세율은?", goods=BOWL, importers=["KOR"], topics=["classification", "tariff"])
    item = only(chat.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET], whole=WHOLE)],
                          HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert (item["stage"], item["status"], item["proposal"]) == ("HEADING", "ASKING", None)
    item = only(chat.turn(FOR_PET["yes_fact"], SaidSplit=[{"facts": [FOR_PET["yes_fact"]]}], RuleStep=[step(("3924", BOWL, "반려동물 급식용이다"), whole=WHOLE)], HsSelection=[six(("392410", BOWL, "밥그릇"))]))
    assert chat.result["status"] == "ANSWERED" and (item["status"], item["proposal"]["hsk10"]) == ("DONE", "3924100000")
    view = import_module(f"{BASE}.{package}.view.result_view")
    lines = view.final_lines(chat.result, item)
    assert lines[0].startswith("✓ **최종 제안: 3924.10-0000") and any(line.startswith("세율(한국 수입 기준): 기본세율 ") for line in lines)
    assert set(chat.result["national_codes"]) >= {"392410"} and chat.result["requirements"] is not None


# ==============================================================
# 소형 드론: 중량을 모르면 두 소호가 남고 보류. 뒤에 알려 주면 실제 번호표의 세번까지 간다
# ==============================================================
@needs_db
@pytest.mark.parametrize("package", PACKAGES)
def test_db_small_drone(package, talk):
    goods = "소형 드론"
    weight = options("배터리를 포함한 최대 무게가 250g 이하인가요?", ("최대이륙중량이 250g 이하이다", "880621"), ("최대이륙중량이 250g을 넘는다", "880622"))
    chat = talk(package, "원격으로 조종하는 소형 드론의 HS 코드는?", goods=goods)
    rule = {"ChapterSelection": [chapters("88")], "RuleStep": [step(("8806", goods, "소형 드론"), whole=WHOLE | {"fact_quotes": ["소형 드론"]})]}
    item = only(chat.turn(**rule, HsSelection=[six(("880621", goods, ""), questions=[weight])]))
    assert (item["stage"], item["status"], item["selected"]["HEADING"]["code"]) == ("SUBHEADING", "ASKING", "8806")
    item = only(chat.turn("무게는 잘 모르겠어요", SaidSplit=[{"unsure": [weight["question"]]}], HsSelection=[six(("880621", goods, "소형 드론"))]))
    assert (item["status"], item["hold_reason"], item["proposal"]) == ("HELD", "UNKNOWN_FACT", None)
    assert {row["code"] for row in item["candidates"]} == {"880621", "880622"}
    said = {"facts": ["최대이륙중량은 249g이다"], "questions": [], "unknowns": [], "resolves": [weight["question"]]}
    item = only(chat.turn(said="무게는 249g이에요", SaidSplit=[said], **rule, HsSelection=[six(("880621", goods, "최대이륙중량은 249g이다"))]))
    assert (item["status"], item["proposal"]["hsk10"]) == ("DONE", "8806210000")


# ==============================================================
# 캠핑용 자동 공기 매트리스: 류가 갈리면 사실을 묻고, 답에 따라 다른 번호로 간다. 세번이 여럿인 번호는 세번 단계에서 멈춘다
# ==============================================================
@needs_db
@pytest.mark.parametrize("package", PACKAGES)
def test_db_self_inflating_mattress(package, talk):
    goods = "캠핑용 자동 공기 매트리스"
    whole = WHOLE | {"fact_quotes": ["공기 매트리스"]}
    skin = ask("겉감이 섬유 직물인가요?", ("겉감이 섬유 직물이다", "6306"), ("겉감이 플라스틱 시트이다", "3926"))
    first = {"ChapterSelection": [chapters("63", "39")], "HsSelection": [six(("630640", goods, "공기 매트리스"))],
             "RuleStep": [step(("6306", goods, "캠핑용"), ("3926", goods, ""), questions=[skin], whole=whole)]}
    chat = talk(package, "캠핑용 자동 공기 매트리스의 HS 코드는?", goods=goods)
    item = only(chat.turn(**first))
    assert (item["stage"], item["status"], [row["code"] for row in item["candidates"]]) == ("CHAPTER", "ASKING", ["39", "63"])
    item = only(chat.turn(skin["yes_fact"], SaidSplit=[{"facts": [skin["yes_fact"]]}], ChapterSelection=first["ChapterSelection"], RuleStep=[step(("6306", goods, "겉감이 섬유 직물이다"), whole=whole)], HsSelection=[six(("630640", goods, "공기 매트리스"))]))
    assert item["proposal"]["hsk10"] == "6306400000"

    chat = talk(package, "캠핑용 자동 공기 매트리스의 HS 코드는?", goods=goods)
    chat.turn(**first)
    item = only(chat.turn(skin["no_fact"], SaidSplit=[{"facts": [skin["no_fact"]]}], ChapterSelection=first["ChapterSelection"], RuleStep=[step(("3926", goods, "겉감이 플라스틱 시트이다"), whole=whole)], HsSelection=[six(("392690", goods, "겉감이 플라스틱 시트이다"))],
                          NationalStep=[nation()]))
    assert (item["stage"], item["status"], item["proposal"]) == ("NATIONAL", "HELD", None) and len(item["candidates"]) == 7


# ==============================================================
# 실제 DB 의 고시 번호(3507.90-9000 꼴)가 담긴 결과를 화면까지 그린다. 숫자만 쓴 시험용 값으로는 이 꼴을 놓친다
# ==============================================================
@needs_db
@pytest.mark.parametrize("package", PACKAGES)
def test_db_notice_codes_are_drawn_on_the_screen(package, talk):
    chat = talk(package, QUESTION, goods=BOWL)
    chat.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET], whole=WHOLE)],
              HsSelection=[six(("392410", BOWL, "밥그릇"))])
    raw = [row["code"] for row in chat.result["classification"]["evidence_codes"]]
    app = AppTest.from_function(screen, args=(f"{BASE}.{package}.view.result_view", chat.result | {"question": QUESTION, "seconds": 1.0}, []),
                                default_timeout=60).run()
    app.toggle[0].set_value(True).run()
    texts, _, cells = drawn(app)
    assert raw and any("-" in code for code in raw) and not app.exception
    assert {code if "-" in code else f"{code}-□□□□" for code in raw} == set(cells["고시가 결정한 번호"]) and leaks(texts) == []


# ==============================================================
# 번호를 직접 적은 관세율 조회는 단계 없이 예전처럼 답한다
# ==============================================================
@needs_db
@pytest.mark.parametrize("package", PACKAGES)
def test_db_direct_number_lookup_has_no_stage(package, talk):
    chat = talk(package, "330499 를 한국으로 수입하면 관세율은?", goods="", components=[], hs_codes=["330499"], importers=["KOR"], topics=["tariff"])
    assert chat.turn() is None and chat.result["status"] == "ANSWERED"
    view = import_module(f"{BASE}.{package}.view.result_view")
    assert any(doc["id"] == "TARIFF:KOR:330499" for doc in chat.result["documents"]) and not view.main_items(chat.result)
    assert chat.model.calls == []


# ==============================================================
# PROJECT: 이어서 답하는 차례가 입력 검사에 막히면 앞 차례의 상태를 그대로 돌려준다
# ==============================================================
@needs_db
@pytest.mark.parametrize("package", PROJECTS)
def test_db_blocked_turn_keeps_the_previous_state(package, talk, monkeypatch):
    chat = talk(package, QUESTION, goods=BOWL)
    before = chat.turn(ChapterSelection=[chapters("39")], RuleStep=[step(("3924", BOWL, "밥그릇"), ("3926", BOWL, ""), questions=[FOR_PET], whole=WHOLE)],
                       HsSelection=[six(("392410", BOWL, "밥그릇"))])
    guard = module(package, "trade_guard_service").TradeGuardService
    monkeypatch.setattr(guard, "check_input", lambda service, question: {"status": "BLOCKED", "blocked_reason": "unsafe_input", "answer": "차단"})
    after = chat.turn(FOR_PET["yes_fact"])
    assert chat.result["status"] == "BLOCKED" and after == before
