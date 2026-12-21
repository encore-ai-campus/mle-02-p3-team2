"""simple·simple_graph·simple_project·simple_project_graph 의 규정 단계(류 → 부·류의 주 → 호, 갈림 질문)와 근거 등급을 외부 접속 없이 확인한다.

DB·OpenAI 에는 연결하지 않는다. 모델 응답은 구조화 호출 함수(ask_structured)를 시험용 함수로 바꿔 고정 값을 돌려주고,
품명 행·규정 청크는 시험용으로 만든 몇 행만 쓴다(실제 관세율표 원문이 아님). 그래서 실제 모델이 류·호를 얼마나
맞게 고르는지는 여기서 검증하지 않는다. 확인하는 것은 코드가 지키는 규칙이다.
  - 목록 밖 류·호와 주 원문에 없는 제외 근거를 버리는지, 사용자가 고른 답을 어떻게 반영하는지
  - 후보 풀이 규정 단계의 호 아래 번호로 바뀌는지, 등급·배지·갈림 지점이 규칙대로 나오는지
  - Supervisor 가 근거 검색 뒤·관세율 조회 전에 rule_agent 를 한 번만 넣는지, 끄면 기존 경로 그대로인지
  - Workflow 전체가 rule_agent 를 거쳐 답변 입력에 [규정 단계]와 사전심사 안내를 붙이는지
"""

import csv
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
PROJECTS = ("simple_project", "simple_project_graph")                                                        # 입력·출력 검사와 Verification Agent 가 있는 패키지
HS_CSV = Path(__file__).resolve().parents[2] / "research" / "trade_compliance_assistant" / "data" / "processed" / "hs_codes.csv"

HEADINGS = [                                                                                                 # 시험용 6자리 품명 행 (류 39·73·94)
    {"hs_code": "392410", "name_ko": "식탁용품과 주방용품", "name_en": "Tableware", "heading_name_ko": "플라스틱으로 만든 식탁용품ㆍ주방용품",
     "edition_label": "HSK 2026", "edition_end_date": None},
    {"hs_code": "392490", "name_ko": "기타", "name_en": "Other", "heading_name_ko": "플라스틱으로 만든 식탁용품ㆍ주방용품",
     "edition_label": "HSK 2026", "edition_end_date": None},
    {"hs_code": "392690", "name_ko": "기타", "name_en": "Other", "heading_name_ko": "플라스틱으로 만든 그 밖의 제품",
     "edition_label": "HSK 2026", "edition_end_date": None},
    {"hs_code": "732393", "name_ko": "스테인리스강으로 만든 것", "name_en": "Of stainless steel",
     "heading_name_ko": "철강으로 만든 식탁용품ㆍ주방용품", "edition_label": "HSK 2026", "edition_end_date": None},
    {"hs_code": "940370", "name_ko": "플라스틱으로 만든 가구", "name_en": "Furniture of plastics", "heading_name_ko": "그 밖의 가구",
     "edition_label": "HSK 2026", "edition_end_date": None},
]
NOTE_39 = "1. 이 류에서 제외하는 것은 다음 각 목과 같다.\n(가) 제94류의 물품(예: 가구ㆍ조명기구)"                                           # 시험용 주 원문


def chunk(number: int, unit: str, body: str) -> dict:
    return {"chunk_id": f"R:{number}", "chunk_no": number, "document_kind": "CLASSIFICATION_RULE", "source_key": "TARIFF_LAW",
            "canonical_url": None, "chunk_body": body, "first_locator": unit, "last_locator": unit, "unit_locator": unit,
            "classification_decision_id": None, "source_artifact_id": "A1"}


CHUNKS = [chunk(11, "제39류 주", NOTE_39), chunk(12, "제7부 주", "1. 이 부에서 플라스틱이란 …"),
          chunk(13, "제94류 주", "1. 이 류에서 제외하는 것은 다음 각 목과 같다.\n(가) 공기나 물을 넣어 쓰는 매트리스")]


def module(package: str, name: str):
    folder = "model" if name.endswith("_model") else "service"
    return importlib.import_module(f"{BASE}.{package}.{folder}.{name}")


def analysis(package: str, **values):
    return module(package, "question_analysis_service").QuestionAnalysis(**({"goods": "플라스틱 밀폐용기", "components": ["플라스틱 밀폐용기"],
                                                                         "search_query": "플라스틱 밀폐용기"} | values))


# ==============================================================
# 모델 호출을 대신하는 함수: 스키마 이름별로 준비한 응답을 차례로 돌려주고 받은 입력을 기록
# ==============================================================
class FakeModel:

    def __init__(self, package: str, **answers):
        self.package = package
        self.answers = {name: list(values) for name, values in answers.items()}                              # {스키마 이름: [응답, …]}
        self.calls: list[tuple[str, str]] = []                                                               # (스키마 이름, 사용자 입력)

    def __call__(self, client, schema, instruction, content):
        self.calls.append((schema.__name__, content))
        queue = self.answers.get(schema.__name__) or []
        value = queue.pop(0) if queue else None
        return schema.model_validate(value) if isinstance(value, dict) else value


def navigator(package: str, monkeypatch, **answers):
    service = module(package, "trade_rule_navigation_service")
    fake = FakeModel(package, **answers)
    monkeypatch.setattr(service, "ask_structured", fake)                                                     # 서비스 모듈이 부르는 이름을 바꿈
    found = service.RuleNavigator(object(), HEADINGS, CHUNKS, lambda query: ["940370", "392410"])
    return found, fake


STEP_39 = {"notes": [], "headings": [{"heading": "3924", "component": "플라스틱 밀폐용기", "reason": "주방용품", "quote": "주방용품"}],
           "questions": []}


# ==============================================================
# 류 이름표는 저장소 CSV 의 2자리 97행과 같고 모든 류가 부에 속한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_chapter_table_matches_repository_csv(package):
    chapters = module(package, "hs_chapter_model")
    rows = [row for row in csv.DictReader(HS_CSV.open(encoding="utf-8-sig")) if row["digits"] == "2"]
    assert len(rows) == len(chapters.CHAPTER_NAMES) == 97
    assert all(" ".join(row["name_ko"].split()).endswith(chapters.CHAPTER_NAMES[row["hs_code"]]) for row in rows)
    assert all(chapters.section_of(f"{number:02d}") for number in range(1, 98))
    assert chapters.normalize_chapter("제9류") == "09" and chapters.normalize_chapter("77") == "" and chapters.normalize_chapter("99") == ""


# ==============================================================
# 사용자가 답한 사실은 질문 뒤에 붙어 질문 원문 사실 검사를 통과한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_answered_facts_become_question_facts(package):
    service = module(package, "trade_rule_navigation_service")
    analysis_module = module(package, "question_analysis_service")
    asked = service.question_with_facts("햇빛가리개와 커버를 수출하면?", {"facts": ["하나의 포장에 함께 담아 판매한다", " ", "하나의 포장에 함께 담아 판매한다"]})
    assert asked.endswith("[사용자가 답한 사실]\n- 하나의 포장에 함께 담아 판매한다")
    assert service.split_facts(asked) == ("햇빛가리개와 커버를 수출하면?", ["하나의 포장에 함께 담아 판매한다"])
    kept = analysis_module.verify_presentation(analysis_module.Presentation(packaging="together", packaging_quote="하나의 포장에 함께 담아"), asked)
    assert kept.packaging == "together"                                                                      # 사용자 답이 질문에 적힌 사실로 인정됨
    assert service.question_with_facts("질문", None) == "질문" and service.question_with_facts("질문", {"facts": []}) == "질문"


# ==============================================================
# 목록 밖 류·호는 버리고, 원문에 없는 제외 근거는 인정하지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_out_of_list_codes_and_unquoted_exclusions_are_dropped(package, monkeypatch):
    nav, fake = navigator(package, monkeypatch,
                          ChapterSelection=[{"chapters": [{"chapter": "39", "reason": "플라스틱 제품"}, {"chapter": "77"},
                                                          {"chapter": "제99류"}, {"chapter": "73", "reason": "철강 주방용품"}]}],
                          RuleStep=[{"notes": [{"chapter": "73", "excluded": True, "note_quote": "지어낸 문장", "moved_to": "94"}],
                                     "headings": [{"heading": "3924", "quote": "주방용품"}, {"heading": "8516", "quote": "전열기"},
                                                  {"heading": "3926.90", "quote": "없는 말"}],
                                     "questions": [{"question": "용기 몸체가 플라스틱인가요?", "yes_fact": "몸체가 플라스틱이다",
                                                    "no_fact": "몸체가 철강이다", "yes_heading": "3924", "no_heading": "7323"},
                                                   {"question": "빈 질문", "yes_fact": "", "no_fact": "x"}]}])
    path = nav.navigate("플라스틱 밀폐용기는 어떻게 분류하나요?", analysis(package))
    assert [row["chapter"] for row in path["chapters"]] == ["39", "73"]                                      # 77(유보)·99(목록 밖) 버림
    assert all(row["status"] == "kept" for row in path["chapters"])                                          # 원문에 없는 제외 근거는 무시
    assert [row["heading"] for row in path["headings"]] == ["3924", "3926"]                                  # 8516 은 고른 류 밖이라 버림
    assert [row["quote_found"] for row in path["headings"]] == [True, False]
    assert len(path["questions"]) == 1 and path["questions"][0]["no_heading"] == ""                          # 7323 은 고른 호가 아니라 빈 값
    assert path["llm_calls"] == 2 and [name for name, _ in fake.calls] == ["ChapterSelection", "RuleStep"]
    assert "제39류 주" in path["notes_used"] and "제7부 주" in path["notes_used"]
    assert "(가) 제94류의 물품" in fake.calls[1][1]                                                                # 주 원문이 모델 입력에 들어감


# ==============================================================
# 주 원문으로 확인한 제외는 류를 빼고, 가리킨 류로 한 번만 옮겨 다시 묻는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_quoted_exclusion_moves_to_the_pointed_chapter_once(package, monkeypatch):
    nav, fake = navigator(package, monkeypatch,
                          ChapterSelection=[{"chapters": [{"chapter": "39", "reason": "플라스틱"}]}],
                          RuleStep=[{"notes": [{"chapter": "39", "excluded": True, "note_quote": "(가) 제94류의 물품(예: 가구ㆍ조명기구)",
                                                "moved_to": "94"}], "headings": [], "questions": []},
                                    {"notes": [], "headings": [{"heading": "9403", "quote": "가구", "reason": "플라스틱 가구"}],
                                     "questions": []}])
    path = nav.navigate("플라스틱 의자", analysis(package, goods="플라스틱 의자", components=["플라스틱 의자"]))
    statuses = {row["chapter"]: row["status"] for row in path["chapters"]}
    assert statuses == {"39": "excluded", "94": "moved_in"} and path["chapters"][0]["moved_to"] == "94"
    assert [row["heading"] for row in path["headings"]] == ["9403"] and path["llm_calls"] == 3
    assert "제39류" not in fake.calls[2][1] and "제94류" in fake.calls[2][1]                                     # 다시 물을 때 제외한 류는 뺌


# ==============================================================
# 사용자가 맞다고 한 류만 따라가고, 아니라고 한 류는 목록에서 뺀다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_user_choices_steer_the_chapters(package, monkeypatch):
    nav, fake = navigator(package, monkeypatch, RuleStep=[STEP_39])
    path = nav.navigate("플라스틱 밀폐용기", analysis(package), {"confirmed_chapters": ["39"], "rejected_chapters": ["73"]})
    assert [(row["chapter"], row["status"]) for row in path["chapters"]] == [("39", "confirmed")]
    assert [name for name, _ in fake.calls] == ["RuleStep"] and path["rejected_chapters"] == ["73"]

    nav, fake = navigator(package, monkeypatch, ChapterSelection=[{"chapters": [{"chapter": "73"}, {"chapter": "39"}]}], RuleStep=[STEP_39])
    path = nav.navigate("플라스틱 밀폐용기\n\n[사용자가 답한 사실]\n- 몸체가 플라스틱이다", analysis(package), {"rejected_chapters": ["73"]})
    listing = fake.calls[0][1]
    assert "\n73: " not in listing and "[제외할 류]\n73" in listing                                              # 아니라고 한 류는 목록에서 빠짐
    assert [row["chapter"] for row in path["chapters"]] == ["39"]                                            # 모델이 골라도 버림
    assert path["answered_facts"] == ["몸체가 플라스틱이다"] and "- 몸체가 플라스틱이다" in fake.calls[1][1]
    assert "[사용자가 답한 사실]" not in fake.calls[0][1].split("질문:")[1]                                            # 원 질문만 넘김


# ==============================================================
# 모델이 류를 못 고르면 품명 검색 상위 번호의 류로 대신한다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_model_failure_falls_back_to_name_search(package, monkeypatch):
    nav, _ = navigator(package, monkeypatch)                                                                 # 모든 응답 None
    path = nav.navigate("플라스틱 의자", analysis(package))
    assert [row["chapter"] for row in path["chapters"]] == ["94", "39"]
    assert path["headings"] == [] and path["fallback"] == "품명 검색 상위 번호의 류"


# ==============================================================
# 후보 풀: 규정 단계가 호를 고르면 그 호 아래 번호와 사례 번호만 쓰고 품명 검색은 쓰지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_candidate_pool_uses_rule_headings(package, monkeypatch):
    search_module = module(package, "trade_search_service")
    fake = FakeModel(package, HsSelection=[{"candidates": [{"component": "용기", "hs6": "3924.90", "reason": "주방용품"},
                                                           {"component": "용기", "hs6": "940370", "reason": "목록 밖"}]},
                                           {"candidates": [{"component": "용기", "hs6": "940370", "reason": "품명"}]}])
    monkeypatch.setattr(search_module, "ask_structured", fake)
    service = search_module.TradeSearchService(object(), SimpleNamespace())
    service._corpus = search_module.Corpus(CHUNKS, HEADINGS)                                                 # DB 대신 시험용 검색 대상
    path = {"headings": [{"heading": "3924", "chapter": "39", "name": "플라스틱으로 만든 식탁용품ㆍ주방용품", "component": "용기",
                          "reason": "", "quote": "", "quote_found": True}], "chapters": [], "questions": [], "answered_facts": []}
    picked = service.hs_candidates("플라스틱 밀폐용기", analysis(package), [], path)
    assert [(item["hs6"], item["basis"]) for item in picked] == [("392490", "규정 단계 (제39류 → 3924호)")]
    listing = fake.calls[0][1].split("[참고 사례]")[0]
    assert "392410" in listing and "392490" in listing and "940370" not in listing and "품명 검색" not in listing
    assert "[규정 단계]" in fake.calls[0][1]

    baseline = service.hs_candidates("플라스틱 가구", analysis(package, goods="플라스틱 가구", components=["플라스틱 가구"]), [])
    assert baseline and baseline[0]["basis"] == "품명 검색" and "[규정 단계]" not in fake.calls[1][1]                # 규정 단계 없으면 기존 경로


# ==============================================================
# 근거 등급: 사례 번호는 B(이 패키지는 A 없음), 규정·품명만이면 C, 사실 부족·후보 없음은 보류
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_grades_badge_and_branch_points(package):
    grade = module(package, "trade_evidence_grade_service")
    case = {"decision": {"entry_no": 57, "decided_hs6": ["392490"]}}
    determined = {"stance": "DETERMINED"}
    candidates = [{"component": "용기", "hs6": "392490", "name": "", "reason": "", "basis": "연번 57 결정, 규정 단계 (제39류 → 3924호)"},
                  {"component": "용기", "hs6": "732393", "name": "", "reason": "", "basis": "규정 단계 (제73류 → 7323호)"},
                  {"component": "뚜껑", "hs6": "392690", "name": "", "reason": "", "basis": "품명 검색"}]
    graded = grade.grade_candidates(candidates, [case], determined)
    assert [item["grade"] for item in graded] == ["B", "C", "C"]
    assert "연번 57" in graded[0]["grade_reason"] and "류·호 이름" in graded[1]["grade_reason"] and "품명 검색" in graded[2]["grade_reason"]
    assert grade.answer_badge(graded, determined) == "C"                                                     # 가장 약한 구성품(뚜껑 C)
    assert grade.answer_badge(graded[:2], determined) == "B"
    assert grade.answer_badge(graded, {"stance": "NEED_INFO"}) == "보류" and grade.answer_badge([], determined) == "보류"
    points = grade.branch_points(graded, {"questions": [{"question": "몸체가 플라스틱인가요?", "yes_fact": "플라스틱", "no_fact": "철강"}]})
    assert points[0].startswith("몸체가 플라스틱인가요?") and "호(앞 4자리)에서 3924.90 / 7323.93" in points[1]


# ==============================================================
# Supervisor: 근거 검색(그래프 패키지는 관계 탐색까지) 뒤, 관세율 조회 전에 rule_agent 를 한 번
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_supervisor_inserts_rule_agent_once(package):
    supervisor = module(package, "trade_supervisor_service")
    plan = {"search": True, "tariff": True, "hs_selection": True, "rule_navigation": True, "graph": [], "data": True}
    state = {"analysis": {"in_scope": True}, "plan": plan, "search_only": False, "restrictions": []}
    assert supervisor.decide(state)["next_agent"] == "retrieval_agent"
    state["evidence"] = []
    assert supervisor.decide(state)["next_agent"] == "rule_agent"
    state["rule_path"] = {"chapters": []}

    if package in PROJECTS:                                                                                  # 프로젝트 패키지는 rule_agent 가 후보까지 만든다
        assert supervisor.decide(state)["next_agent"] == "rule_agent"                                        # 경로만 있고 후보가 지워졌으면(재검색 뒤) 다시
        state["hs_candidates"] = []
    assert supervisor.decide(state)["next_agent"] == "data_agent"
    off = {**state, "plan": {**plan, "rule_navigation": False}}
    off.pop("rule_path")
    assert supervisor.decide(off)["next_agent"] == "data_agent"                                              # 끄면 기존 순서

    if package == "simple_graph":                                                                            # 관계 탐색이 계획에 있으면 그 뒤에 규정 단계
        graph_state = {**state, "plan": {**plan, "graph": ["successor"]}}
        graph_state.pop("rule_path")
        assert supervisor.decide(graph_state)["next_agent"] == "graph_agent"


# ==============================================================
# Planner: 번호 없는 분류·관세 질문에서만 켜고, 환경변수 0 이면 끈다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_plan_flag_and_switch(package, monkeypatch):
    planner = module(package, "trade_planner_service")
    goods = analysis(package, topics=["classification"])
    coded = analysis(package, topics=["tariff"], hs_codes=["392490"], importers=["KOR"])
    call = ((lambda item: planner.make_plan("질문", item, False)) if package in PROJECTS
            else (lambda item: planner.make_plan(item, 0, "")) if package == "simple_graph" else (lambda item: planner.make_plan(item, 0)))
    monkeypatch.delenv("TRADE_RULE_NAVIGATION", raising=False)
    assert call(goods)["rule_navigation"] is True and call(coded)["rule_navigation"] is False
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "0")
    assert call(goods)["rule_navigation"] is False


# ==============================================================
# Workflow 전체: 시험용 Planner·검색·답변으로 rule_agent 를 거쳐 답변 입력·안내가 바뀌는지 본다
# ==============================================================
class FakePolicy:
    signature = ("policy", 1)

    def usage_notices(self, documents):
        return []


class FakeRepository:

    def source(self, key, url):
        return {"title": "관세율표", "provider": None, "url": url, "notice": None}


class FakePlanner:

    def __init__(self, package):
        self.package = package
        self.questions: list[str] = []

    def plan(self, question):
        self.questions.append(question)
        return {"analysis": analysis(self.package, topics=["classification"]).model_dump(),
                "reference": {"mode": "GENERAL", "requested_date": None, "evaluated_date": "20261221"}, "restrictions": [],
                "plan": {"search": True, "tariff": False, "hs_selection": False, "rule_navigation": True, "graph": []}}


@pytest.mark.parametrize("package", ["simple", "simple_graph"])
def test_workflow_runs_rule_agent_and_marks_the_answer(package, monkeypatch):
    nav_module, search_module = module(package, "trade_rule_navigation_service"), module(package, "trade_search_service")
    answer_module, workflow_module = module(package, "trade_answer_service"), module(package, "trade_workflow_service")
    monkeypatch.setattr(nav_module, "ask_structured", FakeModel(package, ChapterSelection=[{"chapters": [{"chapter": "39"}]}],
                                                                RuleStep=[STEP_39 | {"questions": [{
                                                                    "question": "식탁에서 쓰나요?", "yes_fact": "식탁에서 쓴다",
                                                                    "no_fact": "주방에서만 쓴다", "yes_heading": "3924"}]}]))
    monkeypatch.setattr(search_module, "ask_structured", FakeModel(package, HsSelection=[
        {"candidates": [{"component": "플라스틱 밀폐용기", "hs6": "392490", "reason": "주방용품"}]}]))

    class FakeSearch(search_module.TradeSearchService):

        def find_evidence(self, question, analysis):
            return {"evidence": [], "code_names": {}, "chunk_hits": [], "restricted_data": []}

    search = FakeSearch(object(), FakeRepository(), FakePolicy())
    search._corpus = search_module.Corpus(CHUNKS, HEADINGS)
    prompts: list = []
    answer = answer_module.TradeAnswerService(object())
    monkeypatch.setattr(answer, "generate", lambda messages: prompts.append(messages) or
                        "결정 사례 없이 관세율표 규정으로 좁힌 후보는 3924.90 입니다. [RULE:11]")
    planner = FakePlanner(package)
    parts = (planner, search, SimpleNamespace(), answer) if package == "simple_graph" else (planner, search, answer)
    state = workflow_module.TradeWorkflowService(*parts).run("플라스틱 밀폐용기는 어떻게 분류하나요?",
                                                             choices={"facts": ["식탁에서 쓴다"]})
    assert [entry["agent"] for entry in state["agent_log"]] == ["planner", "retrieval_agent", "rule_agent", "answer_agent", "code_check"]
    assert planner.questions[0].endswith("[사용자가 답한 사실]\n- 식탁에서 쓴다")                                          # 사용자 답이 질문 뒤에 붙음
    assert state["status"] == "ANSWERED" and state["badge"] == "C"
    assert state["hs_candidates"][0]["grade"] == "C" and "RULE:11" in {doc["id"] for doc in state["documents"]}
    system, human = prompts[0][0].content, prompts[0][1].content
    assert "규정 단계 (입력에 [규정 단계]가 있을 때)" in system and "[규정 단계]" in human and "[근거 등급]\n- 답변 전체: C" in human
    assert any("사전심사" in notice for notice in state["notices"]) and "근거 등급: C (근거 약함)" in state["notices"]


# ==============================================================
# 프로젝트 패키지 Workflow 전체: 입력 검사 → planner → retrieval → rule_agent → answer → verification → 출력 검사
# 검증이 통과해야 C 배지가 나오고, 검증이 실패하면 배지는 보류가 된다. 검증 모델에는 사용자가 답한 사실이 질문으로 들어간다.
# ==============================================================
class FakeProjectPolicy(FakePolicy):

    def allowed(self, data_kind, path):
        return True


class FakeGuard:

    def check_input(self, question):
        return {}

    def check_documents(self, documents):
        return {}

    def check_output(self, question, answer):
        return {}


class FakeVerification:

    def __init__(self, verdict):
        self.verdict = verdict
        self.questions: list[str] = []

    def review(self, state):
        self.questions.append(state["question"])
        return {"verdict": self.verdict, "problems": [] if self.verdict == "supported" else ["근거 부족"], "source": "llm"}


class FakeProjectPlanner(FakePlanner):

    def plan(self, question):
        self.questions.append(question)
        planner = module(self.package, "trade_planner_service")
        found = analysis(self.package, topics=["classification"])
        plan = planner.make_plan(question, found, False) | {"tariff": False}
        return {"analysis": found.model_dump(), "plan": plan, "restrictions": [],
                "reference": {"mode": "GENERAL", "requested_date": None, "evaluated_date": "20261221"}}

    def replan(self, question, plan, problems):
        return plan | {"wider": True}


@pytest.mark.parametrize("package", PROJECTS)
@pytest.mark.parametrize("verdict", ["supported", "insufficient"])
def test_project_workflow_runs_rule_agent_and_verification(package, verdict, monkeypatch):
    nav_module, search_module = module(package, "trade_rule_navigation_service"), module(package, "trade_search_service")
    answer_module, workflow_module = module(package, "trade_answer_service"), module(package, "trade_workflow_service")
    monkeypatch.delenv("TRADE_RULE_NAVIGATION", raising=False)
    monkeypatch.setattr(nav_module, "ask_structured", FakeModel(package, ChapterSelection=[{"chapters": [{"chapter": "39"}]}],
                                                                RuleStep=[STEP_39]))
    monkeypatch.setattr(search_module, "ask_structured", FakeModel(package, HsSelection=[
        {"candidates": [{"component": "플라스틱 밀폐용기", "hs6": "392490", "reason": "주방용품"}]}] * 3))

    class FakeSearch(search_module.TradeSearchService):

        def find_evidence(self, question, analysis, *args, **kwargs):
            return {"evidence": [], "code_names": {}, "chunk_hits": []}

    search = FakeSearch(object(), FakeRepository(), FakeProjectPolicy())
    search._corpus = search_module.Corpus(CHUNKS, HEADINGS)
    answer = answer_module.TradeAnswerService(object())
    monkeypatch.setattr(answer, "generate", lambda messages: "규정으로 좁힌 후보는 3924.90 입니다. [RULE:11]")
    planner, verification = FakeProjectPlanner(package), FakeVerification(verdict)
    parts = ((planner, search, answer, verification, FakeGuard()) if package == "simple_project"
             else (planner, search, SimpleNamespace(), answer, verification, FakeGuard()))
    state = workflow_module.TradeWorkflowService(*parts).run("플라스틱 밀폐용기는 어떻게 분류하나요?",
                                                             choices={"facts": ["식탁에서 쓴다"]})
    agents = [entry["agent"] for entry in state["agent_log"]]
    assert agents[:6] == ["planner", "retrieval_agent", "rule_agent", "data_agent", "answer_agent", "verification_agent"]  # data_agent 는 rule_agent 후보를 그대로 씀
    assert verification.questions[0].endswith("[사용자가 답한 사실]\n- 식탁에서 쓴다")                                     # 검증 모델도 사용자 답을 본다
    assert state["hs_candidates"][0]["grade"] == "C"

    if verdict == "supported":
        assert state["status"] == "ANSWERED" and state["badge"] == "C"
        assert "근거 등급: C (근거 약함)" in state["notices"] and any("사전심사" in notice for notice in state["notices"])
    else:
        assert state["status"] != "ANSWERED" and state["badge"] == "보류"
        assert len(nav_module.ask_structured.calls) == 2                                                     # 재검색 뒤에도 규정 단계 모델은 다시 부르지 않음


# ==============================================================
# (Codex 점검 반영) 검증은 통과했어도 출력 검사에서 막히면 A 를 남기지 않고 배지는 보류
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
@pytest.mark.parametrize("blocked", [False, True])
def test_output_block_drops_grade_a_and_badge(package, blocked, monkeypatch):
    workflow_module = module(package, "trade_workflow_service")
    workflow = workflow_module.TradeWorkflowService.__new__(workflow_module.TradeWorkflowService)

    class Guard(FakeGuard):

        def check_output(self, question, answer):
            return {"status": "BLOCKED", "blocked_reason": "unsafe_output", "answer": "차단"} if blocked else {}

    workflow.guard = Guard()
    workflow.search = SimpleNamespace(policy=FakePolicy())
    monkeypatch.setattr(workflow_module, "judge", lambda analysis: {"stance": "DETERMINED"})
    state = {"question": "밀폐용기?", "status": "ANSWERED", "answer": "후보는 3924.90 입니다.", "documents": [], "reference": None,
             "analysis": analysis(package, topics=["classification"]).model_dump(), "verification": {"verdict": "supported"},
             "rule_path": {"chapters": [], "headings": [], "questions": []},
             "hs_candidates": [{"component": "밀폐용기", "hs6": "392490", "name": "", "reason": "", "basis": "연번 57 결정",
                                "grade": "A", "grade_reason": "유효한 결정 사례"}]}
    finished = workflow.output_guard_node(state)
    assert finished["hs_candidates"][0]["grade"] == ("B" if blocked else "A")
    assert finished["badge"] == ("보류" if blocked else "A")


# ==============================================================
# (PC 실행) 실제 Oracle 을 읽고 모델만 고정 응답으로 바꿔 Controller 전체에서 rule_agent 를 거치는지 본다
# TRADE_TCA_INTEGRATION=1 일 때만 실행한다. 모델 품질이 아니라 실행 경로와 결과 키만 확인한다.
# ==============================================================
needs_oracle = pytest.mark.skipif(__import__("os").environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


@needs_oracle
@pytest.mark.parametrize(("package", "controller_name", "function"), [
    ("simple", "trade_controller", "answer_trade_question"),
    ("simple_graph", "trade_graph_controller", "answer_trade_graph_question"),
])
def test_controller_runs_rule_agent_with_oracle(package, controller_name, function, monkeypatch):
    import httpx2
    from openai import OpenAI
    from simple_project_mocks import MockLLM

    controller = importlib.import_module(f"{BASE}.{package}.controller.{controller_name}")
    repository = controller.create_resources()[0]
    llm = MockLLM([0.01] * 1536)
    llm.analysis = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱", "topics": ["classification"]}
    client = OpenAI(api_key="mock-key", max_retries=0, http_client=httpx2.Client(transport=httpx2.MockTransport(llm.handle)))
    monkeypatch.setattr(controller, "shared_resources", lambda: (repository, client))
    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "1")
    result = getattr(controller, function)("립스틱은 어떻게 분류하나요?", choices={"facts": ["입술에 바르는 제품이다"]})
    agents = [entry["agent"] for entry in result["agent_log"]]
    assert agents[:3] == ["planner", "retrieval_agent", "rule_agent"] or agents[:4] == ["planner", "retrieval_agent", "graph_agent", "rule_agent"]
    assert result["rule_path"]["headings"] and result["rule_path"]["answered_facts"] == ["입술에 바르는 제품이다"]
    assert all(item.get("grade") in {"B", "C"} for item in result["hs_candidates"])


# ==============================================================
# (Codex 점검 반영) 주가 가리킨 류라도 사용자가 아니라고 한 류로는 옮기지 않는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_move_does_not_bring_back_a_rejected_chapter(package, monkeypatch):
    nav, fake = navigator(package, monkeypatch,
                          ChapterSelection=[{"chapters": [{"chapter": "39"}]}],
                          RuleStep=[{"notes": [{"chapter": "39", "excluded": True, "note_quote": "(가) 제94류의 물품(예: 가구ㆍ조명기구)",
                                                "moved_to": "94"}], "headings": [], "questions": []}])
    path = nav.navigate("플라스틱 의자", analysis(package), {"rejected_chapters": ["94"]})
    assert [(row["chapter"], row["status"], row["moved_to"]) for row in path["chapters"]] == [("39", "excluded", "")]
    assert path["llm_calls"] == 2 and path["rejected_chapters"] == ["94"]                                    # 옮기지 않았으니 다시 묻지 않음


# ==============================================================
# (Codex 점검 반영) 답변 근거에는 쓴 류의 주와 부의 주를 단위마다 모든 청크로 넣는다
# ==============================================================
LONG_NOTE = [chunk(41, "제84류 주", "1. 이 류에서 제외하는 것 … (1/3)"), chunk(42, "제84류 주", "… (2/3)"),
             chunk(43, "제84류 주", "… 마지막 (3/3)"), chunk(44, "제16부 주", "1. 이 부에서 제외하는 것 …")]
HEADINGS_84 = [{"hs_code": "847130", "name_ko": "휴대용", "name_en": "Portable", "heading_name_ko": "자동자료처리기계",
                "edition_label": "HSK 2026", "edition_end_date": None}]


@pytest.mark.parametrize("package", PACKAGES)
def test_note_documents_carry_every_chunk_of_used_notes(package, monkeypatch):
    nav_module, search_module = module(package, "trade_rule_navigation_service"), module(package, "trade_search_service")
    workflow_module = module(package, "trade_workflow_service")
    search = search_module.TradeSearchService(object(), FakeRepository(), FakePolicy())
    search._corpus = search_module.Corpus(CHUNKS + LONG_NOTE, HEADINGS + HEADINGS_84)
    nav = nav_module.RuleNavigator(object(), search._corpus.headings, search._corpus.chunks, lambda query: [])
    assert nav.note_text("제84류 주").endswith("마지막 (3/3)")                                                     # 모델 입력에도 긴 주가 끝까지 들어감
    path = {"chapters": [{"chapter": "39", "note_quote": "(가) 제94류의 물품", "status": "excluded"}, {"chapter": "84", "note_quote": ""}],
            "headings": [{"heading": "8471", "chapter": "84"}], "questions": [], "answered_facts": []}
    parts = {"simple": (None, search, None), "simple_graph": (None, search, None, None),
             "simple_project": (None, search, None, None, None), "simple_project_graph": (None, search, None, None, None, None)}[package]
    workflow = workflow_module.TradeWorkflowService(*parts)
    found = workflow.note_documents([{"id": "RULE:12"}], path, nav)                                          # 제7부 주(RULE:12)는 이미 근거에 있음
    assert [doc["id"] for doc in found] == ["RULE:11", "RULE:41", "RULE:42", "RULE:43", "RULE:44"]
    assert "부·류의 주를 답변 근거" not in found[0]["text"]                                                           # 근거 본문은 원문 그대로


# ==============================================================
# (Codex 점검 반영) 화면: 결과가 바뀌면 위젯 키도 바뀌고, 고른 답이 없거나 같으면 다시 실행하지 않는다
# ==============================================================
APP = '''
import json, streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
st.session_state.setdefault("result", json.loads({result!r}))
request = rv.pending_request()
if request:
    st.session_state["sent"] = request.choices
    st.session_state["note"] = request.note
rv.render_choice_form(st.session_state["result"], st.session_state["result"]["rule_path"])
'''


def screen_result(question: str, facts: list[str], previous: dict, yes: str = "예 사실", no: str = "아니요 사실") -> dict:
    path = {"chapters": [{"chapter": "39", "name": "플라스틱", "section": 7, "reason": "", "status": "kept", "note_quote": "",
                          "moved_to": ""}],
            "headings": [], "questions": [{"id": "Q1", "question": question, "yes_fact": yes, "no_fact": no,
                                           "yes_heading": "", "no_heading": ""}],
            "notes_used": [], "answered_facts": facts, "rejected_chapters": [], "fallback": "", "llm_calls": 2}
    return {"question": "밀폐용기?", "rule_path": path, "badge": "C", "branch_points": [], "choices": previous}


def press(app, label: str):
    return next(item for item in app.button if item.label == label).click().run()                            # 이름으로 버튼 누르기


@pytest.mark.parametrize("package", PACKAGES)
def test_screen_keys_follow_the_result_and_empty_submit_does_not_rerun(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "app.py"
    script.write_text(APP.format(package=package, result=json.dumps(screen_result("몸체가 플라스틱인가요?", [], {}), ensure_ascii=False)),
                      encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    press(app, "고른 답으로 이어서 답변")                                                                             # 모두 모름으로 제출
    assert "sent" not in app.session_state and "pending_choices" not in app.session_state
    assert any("새로 고른 답이 없어" in item.value for item in app.info)

    app.radio[1].set_value("예")                                                                              # 갈림 질문에 예를 골라 제출
    press(app, "고른 답으로 이어서 답변")
    assert app.session_state["sent"]["facts"] == ["예 사실"]                                                    # pending_request 가 답을 꺼냄
    app.session_state["result"] = screen_result("뚜껑이 실리콘인가요?", ["예 사실"], {"facts": ["예 사실"]}, "실리콘 사실", "실리콘 아님")
    app.run()                                                                                                # 다시 실행한 결과의 질문이 바뀌면
    assert app.radio[1].label == "뚜껑이 실리콘인가요?" and app.radio[1].value == "모름"                                # 앞의 "예"가 옮겨 붙지 않음

    app.radio[1].set_value("아니요")
    press(app, "고른 답으로 이어서 답변")
    assert app.session_state["sent"]["facts"] == ["예 사실", "실리콘 아님"]                                          # 앞의 답에 새 답을 이어 붙임


# ==============================================================
# (Codex 재점검 반영) 긴 주: 실제 최장 단위(7,469자)는 자르지 않고, 상한을 넘으면 잘렸다고 표시한다
# 같은 부의 주는 규정 단계 입력에 한 번만 넣는다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_long_notes_are_not_cut_and_section_notes_are_not_repeated(package, monkeypatch):
    nav_module = module(package, "trade_rule_navigation_service")
    long_chunks = [chunk(51 + index, "제11부 주", "가" * 940) for index in range(8)]                             # 8청크, 이어 붙이면 7,527자
    huge = [chunk(61, "제85류 주", "나" * 13000)]                                                                # 상한을 넘는 시험용 단위
    sixteen = [chunk(71, "제16부 주", "제16부 주 원문")]
    headings = HEADINGS + HEADINGS_84 + [{"hs_code": "851712", "name_ko": "휴대전화", "name_en": "", "heading_name_ko": "전화기",
                                          "edition_label": "HSK 2026", "edition_end_date": None}]
    nav = nav_module.RuleNavigator(object(), headings, CHUNKS + LONG_NOTE + long_chunks + huge + sixteen, lambda query: [])
    assert len(nav.note_text("제11부 주")) == 7527 and not nav.note_text("제11부 주").endswith(nav_module.CUT_MARK)
    assert nav.note_text("제85류 주").endswith(nav_module.CUT_MARK)
    fake = FakeModel(package)
    monkeypatch.setattr(nav_module, "ask_structured", fake)
    rows = [nav_module.chapter_row("84", "", "kept"), nav_module.chapter_row("85", "", "kept")]
    nav.ask_step("휴대전화", analysis(package), rows, [])
    content = fake.calls[0][1]
    assert content.count("제16부 주 원문") == 1 and "(앞 문단에 같은 원문이 있습니다)" in content


# ==============================================================
# (Codex 재점검 반영) 답변 근거의 주 원문은 글자 수 예산 안에서 류의 주 먼저, 부의 주는 남는 만큼
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_note_documents_respect_the_length_budget(package, monkeypatch):
    nav_module, search_module = module(package, "trade_rule_navigation_service"), module(package, "trade_search_service")
    workflow_module = module(package, "trade_workflow_service")
    monkeypatch.setattr(workflow_module, "RULE_NOTE_BUDGET", 5000)
    notes = [chunk(81, "제84류 주", "다" * 2500), chunk(82, "제84류 주", "라" * 2000), chunk(83, "제16부 주", "마" * 1500),
             chunk(84, "제39류 주", "바" * 300)]
    search = search_module.TradeSearchService(object(), FakeRepository(), FakePolicy())
    search._corpus = search_module.Corpus(notes + [chunk(12, "제7부 주", "사" * 100)], HEADINGS + HEADINGS_84)
    nav = nav_module.RuleNavigator(object(), search._corpus.headings, search._corpus.chunks, lambda query: [])
    parts = {"simple": (None, search, None), "simple_graph": (None, search, None, None),
             "simple_project": (None, search, None, None, None), "simple_project_graph": (None, search, None, None, None, None)}[package]
    workflow = workflow_module.TradeWorkflowService(*parts)
    path = {"chapters": [{"chapter": "84", "note_quote": ""}], "headings": [{"heading": "8471", "chapter": "84"},
                                                                             {"heading": "3924", "chapter": "39"}],
            "questions": [], "answered_facts": []}
    found = [doc["id"] for doc in workflow.note_documents([], path, nav)]
    assert found == ["RULE:81", "RULE:82", "RULE:84", "RULE:12"]                                             # 류의 주 둘 → 남는 예산에 맞는 부의 주만
    monkeypatch.setattr(workflow_module, "RULE_NOTE_BUDGET", 1000)
    assert [doc["id"] for doc in workflow.note_documents([], path, nav)][:2] == ["RULE:81", "RULE:82"]       # 첫 단위는 길어도 통째로


# ==============================================================
# (사용자 의견 반영) 화면에는 판단에 쓴 조항만 보이고, 주 원문 전체는 접어 둔다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_kept_chapter_keeps_only_a_verified_short_quote(package, monkeypatch):
    nav, _ = navigator(package, monkeypatch, ChapterSelection=[{"chapters": [{"chapter": "39"}, {"chapter": "94"}]}],
                       RuleStep=[{"notes": [{"chapter": "39", "excluded": False, "note_quote": "1. 이 류에서 제외하는 것은 다음 각 목과 같다."},
                                            {"chapter": "94", "excluded": False, "note_quote": "원문에 없는 문장"}],
                                  "headings": [], "questions": []}])
    path = nav.navigate("플라스틱 밀폐용기", analysis(package))
    quotes = {row["chapter"]: (row["status"], row["note_quote"]) for row in path["chapters"]}
    assert quotes == {"39": ("kept", "1. 이 류에서 제외하는 것은 다음 각 목과 같다."), "94": ("kept", "")}


def rule_doc(number: int, unit: str, locator: str) -> dict:
    return {"id": f"RULE:{number}", "kind": "rule", "title": f"관세율표 {unit}", "text": f"관세율표 {locator}\n{unit} 본문 {number}",
            "locator": locator, "source_artifact_ids": ["A1"], "source": {"title": "관세율표", "provider": None, "url": None, "notice": None}}


@pytest.mark.parametrize("package", PACKAGES)
def test_sources_merge_chunks_of_one_note_and_answer_labels_do_not_repeat(package):
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    answer_module = module(package, "trade_answer_service")
    main = importlib.import_module(f"{BASE}.{package}.main")
    case = {"id": "CASE:57", "kind": "case", "title": "연번 57", "locator": "별표 57", "decision": {"entry_no": 57}}
    documents = [rule_doc(41, "제84류 주", "제84류 주 1"), case, rule_doc(42, "제84류 주", "제84류 주 2 ~ 제84류 주 3"),
                 rule_doc(44, "제16부 주", "제16부 주 1")]
    merged = view.merged_rules(documents)
    assert [doc["id"] for doc in merged] == ["RULE:41", "CASE:57", "RULE:44"]
    assert merged[0]["locator"] == "제84류 주 1 ~ 제84류 주 3 (청크 2개)" and documents[0]["locator"] == "제84류 주 1"   # 원본은 그대로
    assert [(title, [doc["id"] for doc in items]) for title, items in main.grouped(documents)] == [
        ("관세율표 제84류 주", ["RULE:41", "RULE:42"]), ("연번 57", ["CASE:57"]), ("관세율표 제16부 주", ["RULE:44"])]
    shown = answer_module.readable_answer("기계입니다 [RULE:41] [RULE:42]. 부의 주 [RULE:44]", documents)
    assert shown == "기계입니다 [제84류 주]. 부의 주 [제16부 주]"


NOTE_APP = '''
import json, streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
data = json.loads({data!r})
rv.render_note_texts(data["documents"], data["path"])
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_full_note_text_is_folded(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    data = {"documents": [rule_doc(41, "제84류 주", "제84류 주 1"), rule_doc(42, "제84류 주", "제84류 주 2"),
                          rule_doc(11, "제39류 주", "제39류 주 1")],
            "path": {"notes_used": ["제84류 주", "제16부 주"]}}
    script = tmp_path / "notes.py"
    script.write_text(NOTE_APP.format(package=package, data=json.dumps(data, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert [item.label for item in app.expander] == ["제84류 주 원문 전체 (25자, 펼쳐 보기)"]                            # 읽은 주만, 단위마다 하나
    assert app.text[0].value == "제84류 주 본문 41\n제84류 주 본문 42"                                                 # 위치 줄 없이 청크 순서대로


# ==============================================================
# (사용자 화면 확인 반영) 쌓인 답 정리: 같은 질문·류에 다시 답하면 바꾸고, 사실 문장은 최근 10개, 체크한 답만 뺀다
# ==============================================================
QUESTION = {"id": "Q1", "question": "바탕이 편물인가요?", "yes_fact": "바탕이 편물이다", "no_fact": "바탕이 편물이 아니다",
            "yes_heading": "6110", "no_heading": "6211"}


@pytest.mark.parametrize("package", PACKAGES)
def test_answers_replace_the_same_question_and_chapter(package):
    service = module(package, "trade_rule_navigation_service")
    first = service.merged_choices({}, {"61": "예"}, [QUESTION], {"Q1": "예"})
    assert first == {"confirmed_chapters": ["61"], "rejected_chapters": [], "facts": ["바탕이 편물이다"], "turn_facts": ["바탕이 편물이다"]}
    again = service.merged_choices(first, {"61": "아니요", "62": "모름"}, [QUESTION | {"id": "Q9"}], {"Q9": "아니요"})
    assert again == {"confirmed_chapters": [], "rejected_chapters": ["61"], "facts": ["바탕이 편물이 아니다"],
                     "turn_facts": ["바탕이 편물이 아니다"]}   # 반대 답이 같이 남지 않음
    flipped = service.merged_choices(again, {"61": "예"}, [], {})
    assert flipped["confirmed_chapters"] == ["61"] and flipped["rejected_chapters"] == []                    # 류도 이번 답으로 바뀜
    tidy = service.tidy_choices({"confirmed_chapters": ["61", "9"], "rejected_chapters": ["61", "77"], "facts": [" a  b ", "", "a b"]})
    assert tidy == {"confirmed_chapters": ["09"], "rejected_chapters": ["61"], "facts": ["a b"]}              # 양쪽이면 아니다, 유보 류 버림
    dropped = service.without_choices(first, {"바탕이 편물이다"}, {"61"}, set())
    assert dropped == {"confirmed_chapters": [], "rejected_chapters": [], "facts": []}


@pytest.mark.parametrize("package", PACKAGES)
def test_facts_keep_only_the_latest_ten(package):
    service = module(package, "trade_rule_navigation_service")
    config = importlib.import_module(f"{BASE}.{package}.config")
    facts = [f"사실 {number}" for number in range(15)] + ["사실 3"]                                              # 사실 3 을 마지막에 다시 답함
    kept = service.tidy_choices({"facts": facts})["facts"]
    assert len(kept) == config.RULE_MAX_FACTS == 10 and kept[-1] == "사실 3" and kept[0] == "사실 6"              # 최근 답 순서로 10개
    question = service.question_with_facts("조끼?", {"facts": facts})
    assert question.count("\n- ") == 10 and "- 사실 0" not in question


@pytest.mark.parametrize("package", PACKAGES)
def test_chapter_checks_skip_chapters_a_fact_question_already_splits(package):
    service = module(package, "trade_rule_navigation_service")
    rows = [{"chapter": code, "name": "", "section": 11, "reason": "", "status": status, "note_quote": "", "moved_to": ""}
            for code, status in [("61", "kept"), ("62", "kept"), ("63", "kept"), ("39", "excluded"), ("96", "confirmed")]]
    path = {"chapters": rows, "questions": [QUESTION]}
    assert [row["chapter"] for row in service.chapter_checks(path)] == ["63"]                                  # 61·62 는 편물 질문이 가름
    assert [row["chapter"] for row in service.chapter_checks(path | {"questions": []})] == ["61", "62", "63"]


SIDE_APP = '''
import json, streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
if "seeded" not in st.session_state:                                                                         # 첫 실행에만 결과를 넣음
    st.session_state.update(seeded=True, result=json.loads({result!r}), question_text="조끼?")
request = rv.pending_request()
if request:
    st.session_state["sent"] = request.choices
    st.session_state["note"] = request.note
rv.render_fact_sidebar()
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_sidebar_lists_answers_drops_one_and_starts_over(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    previous = {"confirmed_chapters": [], "rejected_chapters": ["94"], "facts": ["예 사실", "뚜껑이 실리콘이다"]}
    script = tmp_path / "side.py"
    script.write_text(SIDE_APP.format(package=package, result=json.dumps(screen_result("몸체?", previous["facts"], previous),
                                                                         ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert [item.value for item in app.sidebar.markdown] == ["예 사실", "뚜껑이 실리콘이다", "제94류는 아님"]
    press(app, "✕")                                                                                          # 첫 항목만 뺌
    assert app.session_state["sent"] == {"confirmed_chapters": [], "rejected_chapters": ["94"], "facts": ["뚜껑이 실리콘이다"]}
    assert app.session_state["note"] == "뺀 답: 예 사실"
    press(app, "답 모두 비우고 다시 답변")
    assert app.session_state["sent"] == {}                                                                    # 빈 답으로 같은 질문을 다시
    press(app, "새 상담")
    assert "result" not in app.session_state and app.session_state["question_text"] == ""                       # 대화·결과·질문 칸을 비움


@pytest.mark.parametrize("package", PACKAGES)
def test_chapter_check_is_asked_as_a_question(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "app.py"
    script.write_text(APP.format(package=package, result=json.dumps(screen_result("몸체?", [], {}), ensure_ascii=False)),
                      encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert app.radio[0].label == "이 물품이 제39류 「플라스틱」에 해당하나요?" and app.radio[0].options == ["모름", "예", "아니요"]
    app.radio[0].set_value("아니요")
    app.radio[1].set_value("예")
    press(app, "고른 답으로 이어서 답변")
    assert app.session_state["sent"] == {"confirmed_chapters": [], "rejected_chapters": ["39"], "facts": ["예 사실"], "turn_facts": ["예 사실"]}
    assert app.session_state["note"] == "고른 답: 제39류 아니요 · 예 사실"                                              # 사용자 말풍선에 남을 글


ASK_APP = '''
import streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
st.session_state.setdefault("previous_example", "직접 입력")
st.session_state.setdefault("question_text", "볼펜 한국 관세율")
request = rv.render_question_form("시험", *(() if "{package}".startswith("simple_project") else ({{"KR"}},))) or rv.pending_request()
if request:
    st.session_state["sent"] = {{"choices": request.choices}}
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_ask_button_always_starts_fresh(package, tmp_path):
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "ask.py"
    script.write_text(ASK_APP.format(package=package), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30)
    app.session_state["result"] = {"question": "볼펜 한국 관세율"}
    app.run()
    app.session_state["pending_choices"] = {"facts": ["앞 답"]}
    app.session_state["pending_note"] = "고른 답: 앞 답"
    press(app, "질문하기")
    assert app.session_state["sent"] == {"choices": None}
    assert "pending_choices" not in app.session_state and "pending_note" not in app.session_state


# ==============================================================
# 대화형 화면: 말풍선이 쌓이고, 지난 답변은 한 줄 요약, 최신 답변만 요약 표·갈림 질문, 긴 내용은 자세히 보기
# ==============================================================
CHAT_APP = '''
import json, streamlit as st
from time import perf_counter
from trade_compliance_assistant.{package}.view import result_view as rv
data = json.loads({data!r})
if "turns" not in st.session_state:
    first = rv.QuestionRequest(question="조끼 관세율?", search_only=False, started=perf_counter())
    rv.save_result(first, data["result"])
    for number in range(data["more"]):
        again = rv.QuestionRequest(question="조끼 관세율?", search_only=False, started=perf_counter(),
                                   choices={{"facts": [f"사실 {{number}}"]}}, note=f"고른 답: 사실 {{number}}")
        rv.save_result(again, data["result"] | {{"choices": {{"facts": [f"사실 {{number}}"]}}}})
typed = rv.followup_request()
if typed:
    st.session_state["sent"] = {{"choices": typed.choices, "note": typed.note}}
rv.show_saved_result()
'''


def full_result() -> dict:
    result = screen_result("겉감이 편물인가요?", [], {})
    return result | {"status": "ANSWERED", "answer": "이 조끼는 제61류 후보입니다.\n\n자세한 이유는 이렇습니다.", "documents": [],
                     "hs_candidates": [{"component": "조끼", "hs6": "611020", "name": "면 조끼", "reason": "편물", "basis": "규정 단계",
                                        "grade": "C"},
                                       {"component": "조끼", "hs6": "621132", "name": "면 의류", "reason": "직물", "basis": "규정 단계",
                                        "grade": "C"}],
                     "problems": [], "restrictions": [], "gaps": [], "notices": [], "seconds": 1.0}


@pytest.mark.parametrize("package", PACKAGES)
def test_conversation_stacks_turns_with_short_previous_answers(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "chat.py"
    script.write_text(CHAT_APP.format(package=package, data=json.dumps({"result": full_result(), "more": 1}, ensure_ascii=False)),
                      encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert [item.name for item in app.chat_message] == ["user", "assistant", "user", "assistant"]
    assert not app.success                                                                                     # 정상 응답 표시는 보이지 않음
    assert app.chat_message[2].text[0].value == "고른 답: 사실 0"                                                       # 고른 답이 사용자 말풍선으로
    assert app.chat_message[1].markdown[0].value == "1차: 6110.20 후보 외 1개, 근거 등급 C"                              # 지난 답변은 한 줄 요약
    latest = app.chat_message[3]
    assert "제61류 후보" in latest.info[0].value and latest.radio[1].label == "겉감이 편물인가요?"                       # 결론 → 갈림 질문
    assert not any("자세한 이유" in item.value for item in latest.markdown)                                         # 나머지 본문은 자세히 보기 안
    latest.toggle[0].set_value(True).run()
    assert any("자세한 이유" in item.value for item in app.chat_message[3].markdown)

    app.chat_input[0].set_value("겉감은 폴리에스터예요").run()                                                          # 직접 쓴 사실
    assert app.session_state["sent"] == {"choices": {"confirmed_chapters": [], "rejected_chapters": [], "facts": ["사실 0"],
                                                     "said": "겉감은 폴리에스터예요"}, "note": "겉감은 폴리에스터예요"}  # 사실로 붙일지는 Workflow 가 정함


@pytest.mark.parametrize("package", PACKAGES)
def test_followups_stop_at_the_limit(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    config = importlib.import_module(f"{BASE}.{package}.config")
    script = tmp_path / "chat.py"
    script.write_text(CHAT_APP.format(package=package, data=json.dumps({"result": full_result(), "more": config.RULE_MAX_FOLLOWUPS},
                                                                       ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    latest = app.chat_message[-1]
    assert config.RULE_MAX_FOLLOWUPS == 5 and not latest.radio                                                   # 갈림 질문 대신
    assert "품목분류 사전심사" in latest.info[-1].value and latest.button[0].label == "새 상담 시작"
    assert app.chat_input[0].disabled                                                                          # 입력창도 막힘


# ==============================================================
# (PC 시험 반영) 입력창에 쓴 말은 사실·질문·모름으로 나눠 사실만 쌓고, 이번 차례는 답변 결론 첫 줄에서 다룬다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_typed_words_are_split_into_facts_questions_and_unknowns(package, monkeypatch):
    service = module(package, "trade_rule_navigation_service")
    said = "음성 신호 재생은 되는데 저장은 모르겠어 저장도 되나?"
    monkeypatch.setattr(service, "ask_structured", lambda client, schema, prompt, content: schema(
        facts=["음성 신호를 재생할 수 있다"], questions=["저장 기능도 있나?"], unknowns=["저장 기능이 있는지"]))
    choices = service.with_said(None, {"facts": ["사운드바와 서브우퍼를 한 상자에 담았다"], "said": said})
    assert choices["facts"] == ["사운드바와 서브우퍼를 한 상자에 담았다", "음성 신호를 재생할 수 있다"]          # 질문·모름은 사실로 쌓지 않음
    assert "said" not in choices and choices["turn_questions"] == ["저장 기능도 있나?"]
    question = service.question_with_facts("사운드바 세트 관세율?", choices)
    assert question.endswith("[이번 차례]\n- 새로 알려 준 사실: 음성 신호를 재생할 수 있다\n- 사용자가 물은 것: 저장 기능도 있나?\n"
                             "- 사용자가 모른다고 한 것: 저장 기능이 있는지")
    head, facts = service.split_facts(question)
    assert facts == choices["facts"] and head.startswith("사운드바 세트 관세율?") and "사용자가 물은 것" in head   # 규정 단계도 이번 질문을 봄

    monkeypatch.setattr(service, "ask_structured", lambda *args: None)                                      # 모델 실패
    assert service.split_said(None, "저장도 되나?") == {"facts": [], "questions": ["저장도 되나?"], "unknowns": []}
    assert service.split_said(None, "겉감은 폴리에스터예요") == {"facts": ["겉감은 폴리에스터예요"], "questions": [], "unknowns": []}


@pytest.mark.parametrize("package", PACKAGES)
def test_workflow_splits_typed_words_once_and_answer_rule_follows_the_turn(package, monkeypatch, caplog):
    import logging

    workflow_module = module(package, "trade_workflow_service")
    caplog.set_level(logging.INFO, logger=workflow_module.__name__)
    calls = []
    monkeypatch.setattr(workflow_module, "with_said", lambda client, choices: calls.append(choices["said"]) or
                        {"facts": ["새 사실"], "turn_questions": ["저장도 되나?"]})
    workflow = workflow_module.TradeWorkflowService.__new__(workflow_module.TradeWorkflowService)
    workflow.planner = SimpleNamespace(client="client")
    workflow.usage = SimpleNamespace(totals={})                                                              # 프로젝트 패키지는 사용량 집계를 결과에 붙임
    invoked = []
    workflow.build = lambda: SimpleNamespace(invoke=lambda state, config=None: invoked.append(state) or state)
    state = workflow.run("세트?", False, choices={"facts": [], "said": "저장도 되나?"})
    assert calls == ["저장도 되나?"] and state["choices"]["facts"] == ["새 사실"]
    assert "이어서 답하기: 쌓인 사실 1 · 이번 차례 사실 0 · 물은 것 1 · 모르는 것 0" in caplog.text            # PC 로그로 나누기 확인
    assert state["question"] == "세트?\n\n[사용자가 답한 사실]\n- 새 사실\n\n[이번 차례]\n- 사용자가 물은 것: 저장도 되나?"
    workflow.run("세트?", False, choices={"facts": ["새 사실"]})                                                  # 고른 답만이면 나누지 않음
    assert calls == ["저장도 되나?"]

    answer_module = module(package, "trade_answer_service")
    system = answer_module.TradeAnswerService.build_prompt(None, state["question"], [], [], [])[0].content
    assert "이어서 답하는 차례" in system and "이어서 답하는 차례" not in answer_module.TradeAnswerService.build_prompt(
        None, "세트?", [], [], [])[0].content


@pytest.mark.parametrize("package", PACKAGES)
def test_choice_form_is_hidden_when_nothing_is_left_to_ask(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    result = screen_result("몸체?", [], {})
    result["rule_path"]["questions"] = []
    result["rule_path"]["chapters"][0]["status"] = "confirmed"
    script = tmp_path / "app.py"
    script.write_text(APP.format(package=package, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert not app.button and not app.radio and "입력창" in app.caption[0].value


# ==============================================================
# (사용자 요청) 갈림 질문마다 기타(직접 입력): 어느 질문의 답인지 붙여 넘기고, 같은 질문의 예·아니요 사실은 지운다
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_other_answer_carries_its_question(package, monkeypatch):
    service = module(package, "trade_rule_navigation_service")
    first = service.merged_choices({}, {}, [QUESTION], {"Q1": "예"})
    other = service.merged_choices(first, {}, [QUESTION], {"Q1": "기타"}, {"Q1": " 겉감만 편물,  안감은 직물 "})
    assert other["facts"] == [] and other["said"] == "(바탕이 편물인가요?) 겉감만 편물, 안감은 직물"              # 앞의 예 답은 지움
    blank = service.merged_choices(first, {}, [QUESTION], {"Q1": "기타"}, {"Q1": " "})                       # 기타인데 비었으면 바꾸지 않음
    assert blank["facts"] == first["facts"] and "said" not in blank
    monkeypatch.setattr(service, "ask_structured", lambda *args: None)                                      # 모델 실패 때도 질문과 함께 사실로
    assert service.split_said(None, other["said"])["facts"] == ["바탕이 편물인가요? → 겉감만 편물, 안감은 직물"]


@pytest.mark.parametrize("package", PACKAGES)
def test_other_box_on_screen_sends_the_answer_with_its_question(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "app.py"
    script.write_text(APP.format(package=package, result=json.dumps(screen_result("겉감이 편물인가요?", [], {}), ensure_ascii=False)),
                      encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert app.radio[1].options == ["모름", "예", "아니요", "기타"]
    app.text_input[0].input("겉감만 편물")                                                                       # 입력칸에 쓰면 기타로 봄
    press(app, "고른 답으로 이어서 답변")
    assert app.session_state["sent"]["said"] == "(겉감이 편물인가요?) 겉감만 편물"
    assert app.session_state["note"] == "고른 답: 겉감이 편물인가요? → 겉감만 편물"


@pytest.mark.parametrize("package", PACKAGES)
def test_followup_input_and_sidebar_hide_when_navigation_is_off(package, tmp_path, monkeypatch):
    import json
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "0")
    script = tmp_path / "chat.py"
    script.write_text(CHAT_APP.format(package=package, data=json.dumps({"result": full_result(), "more": 0}, ensure_ascii=False))
                      + "rv.render_fact_sidebar()\n", encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert not app.chat_input and not app.sidebar.markdown and not app.sidebar.button
