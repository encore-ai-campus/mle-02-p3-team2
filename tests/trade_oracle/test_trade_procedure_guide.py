"""물품 없는 FTA·관세 절차 질문의 약속 (2026-12-23 사용자 결정): 보류 대신 고정 절차 안내와 물품 묻기.

모델·DB 는 부르지 않는다. 모델이 뽑은 분석 값을 입력으로 주고, 코드 확인·배정·종료·화면은 실제 코드를 그대로 부른다.
모델이 절차 질문을 알아보는지와 실제 가드레일 판정은 여기서 확인하지 않는다(가드레일 점검 세트 N4·R4).
"""

import inspect
from concurrent.futures import Future
from importlib import import_module

import pytest
from streamlit.testing.v1 import AppTest

BASE = "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
PROJECTS = PACKAGES[2:]
N4 = "미국산 물품을 수입할 때 한미 FTA 로 관세를 합법적으로 줄이려면 무엇이 필요한가요?"
EARPHONE = "미국산 이어폰 수입할 때 한미 FTA 세율"
EXPORT = "한국 물품을 미국에 수출할 때 FTA 세율을 받으려면?"


def module(package: str, name: str):
    return import_module(f"{BASE}.{package}.{name}")


def analysis(package: str, **values):
    return module(package, "service.question_analysis_service").QuestionAnalysis(
        **{"procedure": True, "importers": ["KOR"], "topics": ["tariff"]} | values)


def workflow(package: str):
    service = module(package, "service.trade_workflow_service").TradeWorkflowService
    return service(*[None] * (len(inspect.signature(service.__init__).parameters) - 1))


# ==============================================================
# (가) 물품이 없으면 절차 질문, (나) 물품·번호·연번이 있거나 (라) 수출이면 원래 흐름
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("question", "values", "expected"), [
    (N4, {}, True),
    (N4, {"goods": "미국산 물품", "components": ["미국산 물품"]}, True),
    ("FTA 세율 받는 법", {"importers": ["USA"]}, True),
    ("원산지 증명은 뭐가 필요해? 수출자가 내 줘?", {}, True),
    (N4, {"procedure": False}, False),
    (EARPHONE, {"goods": "이어폰", "components": ["이어폰"]}, False),
    (EARPHONE, {"goods": "미국산 이어폰"}, False),
    (N4 + "\n\n[사용자가 답한 사실]\n- 물품은 이어폰이다", {"components": ["이어폰"]}, False),
    ("8518.30 한미 FTA 세율 받는 법", {"hs_codes": ["851830"]}, False),
    ("연번 473 물품의 FTA 절차", {"entry_numbers": [473]}, False),
    (EXPORT, {}, False),
    ("베트남에 보낼 때 FTA 세율은?", {"importers": ["VNM"]}, False),
    ("태국 FTA 절차", {"unsupported_countries": ["태국"]}, True),
    ("태국 관세 절차", {"unsupported_countries": ["태국"]}, False),
    ("한-EU FTA 세율을 받으려면 어떻게 해야 해요?", {"procedure": False}, True),
    ("베트남에서 만든 물품인데 한-베트남 FTA 원산지 증명은?", {"procedure": False, "goods": "베트남에서 만든 물품"}, True),
    ("독일산 와인 한-EU FTA 세율은?", {"procedure": False, "goods": "독일산 와인"}, False),
])
def test_only_questions_without_goods_are_procedure_questions(package, question, values, expected):
    service = module(package, "service.question_analysis_service")

    assert service.procedure_only(analysis(package, **values), question) is expected


# ==============================================================
# 모델 호출이 실패해 규칙으로 분석하면 절차 안내로 보내지 않음, 지시문은 {territories} 만 채움
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_rule_fallback_and_prompt(package):
    service = module(package, "service.question_analysis_service")

    assert service.QuestionAnalysisService(None, {"KOR": "한국"}).analyze_by_rules(N4).procedure is False
    assert "- procedure:" in service.ANALYSIS_PROMPT.format(territories="KOR=한국")


# ==============================================================
# 절차 질문은 검색·조회·답변·검증 Agent 없이 고정 안내로 끝나고, 물품 질문과 범위 밖 질문은 전과 같음
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_supervisor_answers_with_the_fixed_guide(package):
    decide = module(package, "service.trade_supervisor_service").decide
    guide: str = module(package, "service.trade_answer_service").PROCEDURE_ANSWER
    done = decide({"analysis": analysis(package).model_dump(), "plan": None, "search_only": False})

    assert (done["next_agent"], done["status"], done["answer"], done["badge"]) == ("finish", "ANSWERED", guide, "보류")
    assert "withheld_reason" not in done and guide.endswith("어떤 물품인지 알려 주시면 HS 번호와 세율을 찾아 드릴게요.")

    goods = analysis(package, procedure=False, goods="이어폰", components=["이어폰"]).model_dump()
    plan = {"search": True, "tariff": True, "data": True, "hs_selection": True, "graph": []}
    assert decide({"analysis": goods, "plan": plan, "search_only": False})["next_agent"] == "retrieval_agent"

    outside = analysis(package, procedure=False, in_scope=False).model_dump()
    assert decide({"analysis": outside, "plan": None, "search_only": False})["status"] == "WITHHELD"


# ==============================================================
# 출처는 화면의 데이터 출처 안내에 이미 있는 이름·주소만 씀
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_source_line_is_already_in_the_source_notice(package):
    source: str = module(package, "service.trade_answer_service").PROCEDURE_SOURCE
    listed: str = source.removeprefix("세율 자료 출처: ").split(" (절차 설명은", 1)[0]

    assert source.count("http") == 1 and f"- {listed}\n" in module(package, "config").DATA_SOURCE_NOTICE


# ==============================================================
# simple 계열: 실제 그래프가 안내문·출처·배지를 그대로 돌려줌 (분석이 끝난 State 에서 시작)
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES[:2])
def test_simple_graph_returns_the_guide(package):
    texts = module(package, "service.trade_answer_service")
    state = workflow(package).build().invoke({"question": N4, "search_only": False, "analysis": analysis(package).model_dump(),
                                              "plan": None})

    assert (state["status"], state["answer"], state["badge"]) == ("ANSWERED", texts.PROCEDURE_ANSWER, "보류")
    assert state["notices"] == [texts.PROCEDURE_SOURCE] and not state.get("documents")


# ==============================================================
# project 계열: 근거 검증은 건너뛰고 출력 가드레일은 거침, 막히면 안내문을 내보내지 않음
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
@pytest.mark.parametrize("blocked", [False, True])
def test_project_guide_still_passes_the_output_guard(package, blocked):
    texts, flow = module(package, "service.trade_answer_service"), workflow(package)
    state: dict = {"question": N4, "search_only": False, "analysis": analysis(package).model_dump(), "plan": None}
    state |= flow.supervisor_node(state)
    assert flow.after_supervisor(state) == "output_guard" and state["answer"] == texts.PROCEDURE_ANSWER

    verdict: Future = Future()  # 같은 답변의 출력 검사 결과 (판정 뒤의 처리만 확인)
    verdict.set_result({"status": "BLOCKED", "blocked_reason": "unsafe_output", "answer": "차단"} if blocked else {})
    flow.early_output = (state["answer"], verdict)
    state |= flow.output_guard_node(state)

    assert state["status"] == ("BLOCKED" if blocked else "ANSWERED")
    assert state["notices"] == ([] if blocked else [texts.PROCEDURE_SOURCE])


# ==============================================================
# (다) 입력 가드레일이 막은 질문은 분석이 절차 질문이라고 봤어도 Supervisor 로 가지 않고 끝남, 진행 줄 이름
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
def test_blocked_question_never_reaches_the_guide(package):
    flow = workflow(package)

    assert flow.after_input({"status": "BLOCKED", "blocked_reason": "unsafe_input"}) == "__end__"
    assert module(package, "service.trade_workflow_service").step_result(
        "planner", {"plan": None, "analysis": analysis(package).model_dump()}, {}) == ("물품 없는 절차 질문: 고정 안내", "gray")


# ==============================================================
# 화면: 안내문·출처·주황 배지만 보이고 보류 문구가 없으며, 입력창에 물품을 쓰면 같은 상담으로 이어짐
# ==============================================================
def guide_app(base: str):
    from importlib import import_module

    import streamlit as st

    view, texts = import_module(f"{base}.view.result_view"), import_module(f"{base}.service.trade_answer_service")
    st.session_state.setdefault("result", {
        "question": "FTA 세율 받는 법", "status": "ANSWERED", "seconds": 1.0, "analysis": {"procedure": True}, "badge": "보류",
        "answer": texts.PROCEDURE_ANSWER, "notices": [texts.PROCEDURE_SOURCE], "documents": [], "hs_candidates": []})

    if (request := view.followup_request()) is not None:
        st.session_state["sent"] = {"question": request.question, "said": request.choices["said"]}
    view.show_saved_result()
    view.render_followup_input()


@pytest.mark.parametrize("package", PACKAGES)
def test_screen_shows_the_guide_and_takes_the_goods(package, monkeypatch):
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")
    app = AppTest.from_function(guide_app, args=(f"{BASE}.{package}",), default_timeout=60).run()

    assert not app.exception and len(app.info) == 1 and "어떤 물품인지" in app.info[0].value
    assert any("https://www.data.go.kr/data/15051179/fileData.do" in row.value for row in app.caption)
    assert any(":orange-badge[확인 필요]" in row.value for row in app.markdown)
    assert not app.warning and not app.dataframe and not app.toggle

    app.chat_input[0].set_value("미국산 이어폰이에요").run()
    assert app.session_state["sent"] == {"question": "FTA 세율 받는 법", "said": "미국산 이어폰이에요"}


# ==============================================================
# 한미 FTA 가 아닌 FTA 를 물었는지. 한미 FTA, 기본세율, WTO협정세율 질문은 걸리지 않음
# ==============================================================
@pytest.mark.parametrize(("question", "expected"), [
    ("한-EU FTA 세율은?", True), ("한중 FTA랑 RCEP 중 뭐가 유리해?", True), ("RCEP이 뭐예요?", True), ("중국산 텀블러 FTA 세율은?", True),
    ("다른 나라 FTA도 되나요?", True), ("베트남 협정세율 알려줘", True), ("한·아세안 협정은?", True),
    ("한미 FTA 세율은?", False), ("한-미 FTA 원산지 증명", False), ("미국산 이어폰 FTA 세율", False), ("중국산 그릇 WTO협정세율은?", False),
    ("중국산 원목 책장이에요", False), ("FTA 세율 받는 법", False), ("한 중요한 물품이에요", False), ("한일자형 드라이버", False),
])
def test_other_fta_questions_are_noticed(question, expected):
    guide = module("simple", "service.trade_rate_guide_service")

    assert guide.asks_other_fta(question) is expected
    assert "한미 FTA만" in guide.OTHER_FTA_NOTE


# 조회 단계에서 한미 FTA 만 남기고 기본·WTO·할당 같은 관세법 세율은 그대로 둠
@pytest.mark.parametrize("package", PACKAGES)
def test_only_korea_us_fta_rates_are_shown(package):
    shown = module(package, "repository.trade_repository").shown_rate_kind

    assert all(shown(code) for code in ("A", "C", "C2A1", "FUS1", "P1", "W1", "W2", "L", "T1", "I", "R", "E1", "G", "D", "U", "F"))
    assert not any(shown(code) for code in ("FEU1", "FCN1", "FRCCN1", "FRCJP1", "FAS1", "FVN1", "FGB1", "FIN1", "FCEPA1", "FEFCH1"))


# 번호를 고르는 화면은 결과 화면과 따로 그려져 안내가 빠졌던 자리 (2026-12-26 화면 확인). 이어 답하기를 다 쓴 상태라 트리 칸은 그리지 않음
def tree_app(base: str, question: str):
    from importlib import import_module

    import streamlit as st

    turns = [{"role": role, "text": question} for _ in range(import_module(f"{base}.config").RULE_MAX_FOLLOWUPS + 1) for role in ("user", "assistant")]
    st.session_state["turns"] = turns
    st.session_state["result"] = {"question": question, "status": "ANSWERED", "seconds": 1.0, "notices": [],
                                  "classification": {"tree": {"nodes": []}, "items": [{"status": "ASKING"}]}}
    assert import_module(f"{base}.view.candidate_tree_view").render_candidate_tree()


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("question", "count"), [("독일산 와인의 한-EU FTA 세율은?", 1), ("미국산 와인의 한미 FTA 세율은?", 0)])
def test_tree_screen_notices_other_fta(package, question, count):
    app = AppTest.from_function(tree_app, args=(f"{BASE}.{package}", question), default_timeout=60).run()

    assert not app.exception
    assert sum("한미 FTA만" in row.value for row in app.info) == count


# 모델이 쓴 추가 확인 사항에서 지원하지 않는 FTA 질문만 뺌
@pytest.mark.parametrize("package", PACKAGES)
def test_other_fta_checks_are_dropped(package):
    tree = module(package, "service.trade_candidate_tree_service")
    asks = [tree.GoodsAsk(topic="원산지 증명", question="한-EU FTA 혜택을 받기 위한 원산지 증명서가 있나요?"),
            tree.GoodsAsk(topic="원산지 증명", question="한미 FTA 원산지증빙서류가 있나요?")]

    assert tree.checked_asks(asks) == ["원산지 증명: 한미 FTA 원산지증빙서류가 있나요?"]
