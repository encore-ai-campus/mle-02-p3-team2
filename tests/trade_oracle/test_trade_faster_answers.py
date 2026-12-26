"""simple_project·simple_project_graph 답변 속도 개선(미리 시작해 겹쳐 돌리기, 이어서 답할 때 앞 검색 결과 다시 쓰기, 진행 단계 알림)을
외부 접속 없이 확인한다.

DB·OpenAI·Guardrails 에는 연결하지 않고, 가짜 객체도 쓰지 않는다. 실제 함수에 실제 입력을 넣어 확인하는 것은 다음이다.
  - 물품이 같은지 가르는 규칙(same_goods): 꾸밈만 더한 이름은 같은 물품, 끝 명사가 바뀌면 다른 물품
  - 앞 차례 결과를 다시 쓰지 못하는 이유(reuse_blocker): 정책·검색 계획·물품이 바뀌면 다시 찾음
  - 미리 시작한 일이 같은 요청의 컨텍스트를 이어받고, 쓰지 않은 일의 실패가 요청을 깨지 않는지
  - 진행 단계 알림이 문구로 바뀌고, 화면 함수가 실패해도 처리가 계속되는지
실제 모델·DB 로 줄어든 시간은 PC 의 performance.log 로 확인한다(선택식_분류_PC_테스트.md).
"""

import contextvars
from pathlib import Path
import importlib
import threading

import pytest

PROJECTS = ("simple_project", "simple_project_graph")
SERVICES = {"simple_project": 5, "simple_project_graph": 6}                                                     # Workflow 생성자가 받는 Service 수 (graph 는 그래프 탐색 하나 더)


def workflow_module(project: str):
    return importlib.import_module(f"trade_compliance_assistant.{project}.service.trade_workflow_service")


def new_workflow(project: str):
    return workflow_module(project).TradeWorkflowService(*[None] * SERVICES[project])

LEMON = {"goods": "레몬주스", "components": ["레몬주스"], "question_kind": "product", "hs_codes": [], "entry_numbers": []}
PLAN = {"search": True, "graph": ["reclassification"], "rule_first": False, "wider": False, "targets": [], "concept": False,
        "queries": ["레몬주스 분류"]}


# ==============================================================
# 꾸밈만 더한 이름은 같은 물품, 끝 명사가 바뀌면 다른 물품
# ==============================================================
@pytest.mark.parametrize("project", PROJECTS)
def test_same_name_keeps_the_head_noun(project):
    wf = workflow_module(project)
    assert wf.same_name("레몬주스", "플라스틱 병에 담긴 레몬 주스")                                               # 꾸밈만 더함 (공백 차이 무시)
    assert wf.same_name("아동용 손가방", "손가방")                                                                # 꾸밈을 뺌
    assert not wf.same_name("휴대폰", "휴대폰 케이스")                                                            # 끝 명사가 바뀜 → 다른 물품
    assert not wf.same_name("", "레몬주스") and not wf.same_name("레몬주스", "")                                      # 빈 이름은 같다고 보지 않음


# ==============================================================
# 질문 분석 둘이 같은 물품인지: 이름·구성품·질문 종류·질문에 적힌 코드·고시 연번
# ==============================================================
@pytest.mark.parametrize("project", PROJECTS)
def test_same_goods_follows_the_goods_and_its_components(project):
    wf = workflow_module(project)
    assert wf.same_goods(LEMON, LEMON | {"goods": "냉장 레몬주스", "components": ["냉장 레몬주스"]})                 # 사실만 더해짐
    assert not wf.same_goods(LEMON, LEMON | {"goods": "레몬 사탕", "components": ["레몬 사탕"]})                    # 물품이 바뀜
    assert not wf.same_goods(LEMON, LEMON | {"components": ["레몬주스", "유리컵"]})                                   # 구성품이 늘어남
    assert not wf.same_goods(LEMON, LEMON | {"question_kind": "concept"})                                          # 물품 질문 → 개념 질문
    assert not wf.same_goods(LEMON, LEMON | {"hs_codes": ["200989"]})                                              # 질문에 HS 코드가 새로 적힘
    assert not wf.same_goods(LEMON, LEMON | {"entry_numbers": [57]})                                               # 고시 연번이 새로 적힘
    assert wf.same_goods(LEMON | {"components": []}, LEMON | {"components": []})                                   # 구성품이 없으면 이름만 비교


# ==============================================================
# 앞 차례 결과를 다시 쓰지 못하는 이유: 정책·검색 계획·물품 순서로 확인
# ==============================================================
@pytest.mark.parametrize("project", PROJECTS)
def test_reuse_blocker_names_what_changed(project):
    wf = workflow_module(project)
    reuse = {"signature": "S1", "analysis": LEMON, "plan": {key: PLAN[key] for key in wf.REUSE_PLAN_KEYS},
             "retrieval": {"evidence": []}, "graph": None}
    assert wf.reuse_blocker(reuse, "S1", PLAN | {"queries": ["다른 검색어"]}, LEMON) == ""                           # 검색어만 다르면 다시 씀
    assert wf.reuse_blocker(reuse, "S2", PLAN, LEMON) == "데이터 사용 정책이 바뀜"
    if project == "simple_project_graph":                                                                       # 그래프 탐색 계획은 graph 패키지에만
        assert wf.reuse_blocker(reuse, "S1", PLAN | {"graph": []}, LEMON) == "검색 계획이 바뀜"
    assert wf.reuse_blocker(reuse, "S1", PLAN | {"targets": ["유리병", "종이팩"]}, LEMON) == "검색 계획이 바뀜"
    assert wf.reuse_blocker(reuse, "S1", PLAN, LEMON | {"goods": "휴대폰 케이스", "components": ["휴대폰 케이스"]}) == "물품이 바뀜"


# ==============================================================
# 미리 시작한 일: 다른 스레드에서 돌지만 같은 요청의 컨텍스트를 보고, 결과를 그대로 돌려준다
# 쓰지 않은 일의 실패는 끝날 때 기록만 하고, 스레드는 닫힌다
# ==============================================================
@pytest.mark.parametrize("project", PROJECTS)
def test_early_work_keeps_the_request_context_and_closes_cleanly(project):
    wf = workflow_module(project)
    request = contextvars.ContextVar("request", default=None)
    workflow = new_workflow(project)
    request.set("REQ-1")
    seen = workflow.start_early(lambda: (request.get(), threading.current_thread().name)).result()
    assert seen[0] == "REQ-1" and seen[1].startswith("trade-early")                                             # 다른 스레드, 같은 요청 ID

    def unused() -> None:
        raise RuntimeError("guard_unavailable")                                                                 # 앞 검사에 걸려 쓰지 않은 일의 실패

    workflow.start_early(unused)
    workflow.finish_early()                                                                                     # 예외를 올리지 않음
    assert workflow.pool is None and workflow.early == [] and workflow.early_output is None


# ==============================================================
# 진행 단계 알림: 노드 이름 → 화면 문구, 화면 함수가 실패해도 처리는 계속
# ==============================================================
@pytest.mark.parametrize("project", PROJECTS)
def test_progress_shows_labels_and_never_breaks_the_request(project):
    wf = workflow_module(project)
    workflow = new_workflow(project)
    shown: list[str] = []
    workflow.progress = shown.append
    workflow.announce("rule_agent")
    workflow.announce("supervisor")                                                                             # 문구가 없는 노드는 알리지 않음
    assert shown == [wf.STEP_LABELS["rule_agent"]]

    def broken(text: str) -> None:
        raise RuntimeError("screen closed")

    workflow.progress = broken
    workflow.announce("answer_agent")                                                                           # 예외 없이 지나감
    assert set(wf.STEP_LABELS) >= {"input_guard", "planner", "retrieval_agent", "rule_agent", "data_agent",
                                "answer_agent", "verification_agent", "output_guard"} | ({"graph_agent"} if project == "simple_project_graph" else set())                           # Workflow 의 모든 노드에 문구가 있음
    assert wf.EARLY_WORKERS >= 2                                                                   # 한 요청에 겹치는 일(규정 단계 + 검사)을 함께 돌림


# ==============================================================
# (simple_project) 답변을 기다리는 동안 단계별 진행 칸: 끝난 단계는 걸린 초, 지금 단계는 굵게, 다시 하는 단계는 (다시),
# 끝나면 제목을 '답변 준비 끝'으로 바꾸고 접는다. Controller 는 Workflow 앞뒤 단계(준비·결과 정리)도 알린다
# ==============================================================
def test_step_board_lists_each_stage_with_seconds():
    view = importlib.import_module("trade_compliance_assistant.simple_project.view.result_view")

    class Box:
        def __init__(self):
            self.text, self.updates = [], []

        def empty(self):
            return self

        def markdown(self, text):
            self.text.append(text)

        def update(self, **values):
            self.updates.append(values)

    box = Box()
    board = view.StepBoard(box)
    board("질문 살펴보기")
    assert box.text[-1] == "▶ **질문 살펴보기** …" and box.updates[-1]["label"].startswith(view.PROGRESS_TITLE)
    board("근거를 확인하며 답 쓰기")
    board("질문 살펴보기")
    lines = box.text[-1].split("  \n")
    assert lines[0].startswith("✓ 질문 살펴보기 · ") and lines[0].endswith("초") and lines[2] == "▶ **질문 살펴보기 (다시)** …"
    board.finish()
    assert box.updates[-1]["state"] == "complete" and box.updates[-1]["expanded"] is False
    assert box.updates[-1]["label"].startswith("답변 준비 끝") and all(line.startswith("✓") for line in box.text[-1].split("  \n"))
    board.finish(ok=False)
    assert box.updates[-1]["state"] == "error"


def test_controller_tells_setup_and_result_steps_and_never_breaks():
    controller = importlib.import_module("trade_compliance_assistant.simple_project.controller.trade_controller")
    shown: list[str] = []
    controller.tell(shown.append, controller.SETUP_STEP)
    controller.tell(None, controller.RESULT_STEP)                                                              # 알림 함수가 없어도 됨
    controller.tell(lambda text: 1 / 0, controller.RESULT_STEP)                                                # 화면 함수가 실패해도 예외 없음
    assert shown == [controller.SETUP_STEP]
    source = Path(controller.__file__).read_text(encoding="utf-8")
    assert source.index("tell(progress, SETUP_STEP)") < source.index("workflow.run(") < source.index("tell(progress, RESULT_STEP)")
    app = (Path(controller.__file__).parents[1] / "view" / "streamlit_app.py").read_text(encoding="utf-8")
    assert "StepBoard(progress_box.status(" in app and "progress=board" in app


# ==============================================================
# (simple_project) 진행 칸 단계마다 실제 결과 한 줄: 가드레일 통과·멈춤 이유, 고시·규정 건수, 후보, 검증 판정, 근거 등급, 수입 요건
# ==============================================================
def test_step_results_come_from_real_state():
    wf = workflow_module("simple_project")
    result = wf.step_result
    assert result("input_guard", {}, {}) == ("통과", "green")
    assert result("input_guard", {"status": "BLOCKED", "blocked_reason": "unsafe_input"}, {}) == ("위험한 질문으로 판단해 멈춤", "red")
    assert result("input_guard", {"status": "WITHHELD", "withheld_reason": "out_of_scope"}, {})[1] == "red"
    assert result("planner", {"plan": {"search": True, "rule_navigation": True, "data": True}}, {}) == (
        "계획: 고시·규정 검색 → 규정 탐색 → HS 후보·세율 조회", "gray")
    evidence = [{"id": "CASE:101", "kind": "case"}, {"id": "CASE:57", "kind": "case"}, {"id": "RULE:3", "kind": "rule"}]
    assert result("retrieval_agent", {"evidence": evidence}, {}) == ("관세청 품목분류 고시 2건 (연번 101 외) · 해석 규정 1건", "gray")
    path = {"chapters": [{}, {}], "headings": [{"heading": "8482"}, {"heading": "8483"}], "questions": [{}], "fallback": ""}
    assert result("rule_agent", {"rule_path": path}, {}) == ("류 2개 → 호 2개 (8482.□□-□□□□ · 8483.□□-□□□□) · 갈림 질문 1개", "gray")
    assert result("data_agent", {"hs_candidates": [{"hs6": "848210"}, {"hs6": "848310"}], "tariffs": [{}, {}]}, {}) == (
        "후보 2개: 8482.10-□□□□ · 8483.10-□□□□ · 관세율 2건", "gray")
    assert result("answer_agent", {"answer_mode": "llm"}, {}) == ("모델로 작성 · 근거 자료 가드레일 통과", "gray")
    assert result("answer_agent", {"status": "BLOCKED", "blocked_reason": "unsafe_document"}, {})[1] == "red"
    assert result("verification_agent", {"verification": {"verdict": "supported", "attempts": 1}}, {}) == ("근거와 일치", "green")
    assert result("verification_agent", {"verification": {"verdict": "unsupported", "problems": ["a"], "attempts": 1}}, {}) == (
        "근거에 없는 주장 1건 → 다시 검색·작성하거나 보류", "orange")
    assert result("output_guard", {"badge": "C"}, {"status": "ANSWERED"}) == ("통과 · 근거 등급 관세율표 기준", "green")
    assert result("output_guard", {"status": "BLOCKED", "blocked_reason": "unsafe_output"}, {"status": "ANSWERED"})[1] == "red"
    assert result("supervisor", {}, {}) is None

    workflow = new_workflow("simple_project")

    class Screen(list):
        def note(self, text, tone):
            self.append((text, tone))

    workflow.progress = Screen()
    workflow.note(("통과", "green"))
    workflow.note(None)
    assert workflow.progress == [("통과", "green")]
    workflow.progress = [].append                                                                               # note 가 없는 화면 함수는 그냥 지나감
    workflow.note(("통과", "green"))


def test_step_board_notes_and_result_line():
    view = importlib.import_module("trade_compliance_assistant.simple_project.view.result_view")
    controller = importlib.import_module("trade_compliance_assistant.simple_project.controller.trade_controller")

    class Box:
        def __init__(self):
            self.text, self.updates = [], []

        def empty(self):
            return self

        def markdown(self, text):
            self.text.append(text)

        def update(self, **values):
            self.updates.append(values)

    box = Box()
    board = view.StepBoard(box)
    board("입력 가드레일 (Guardrails)")
    board.note("통과", "green")
    board("관세청 품목분류 고시·해석 규정 검색")
    board.note("관세청 품목분류 고시 1건 (연번 101) · 해석 규정 [2]건")
    board.finish()
    text = box.text[-1]
    assert "✓ 입력 가드레일 (Guardrails) · " in text and "↳ :green[통과]" in text and "해석 규정 \\[2\\]건" in text
    assert box.updates[-1]["label"].endswith("· 2단계 (눌러서 처리 과정 보기)")

    found = {"848210": {"checked": 3, "total": 3, "items": [{}]}, "848310": {"checked": 1, "total": 3, "items": []}}
    result = {"status": "ANSWERED", "hs_candidates": [{"hs6": "848210"}, {"hs6": "848310"}], "requirements": found}
    assert controller.result_note(result) == ("후보 2개 수입 요건: 요건 있음 1개 · 확인 필요 1개", "orange")
    assert controller.result_note(result | {"requirements": None})[0] == "후보 2개 · 수입 요건 조회 실패"
    assert controller.result_note({"hs_candidates": []}) == ("후보 번호 없음", "gray")
