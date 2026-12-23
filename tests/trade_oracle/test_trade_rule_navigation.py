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
import json
import re
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
PROJECTS = ("simple_project", "simple_project_graph")
SCREENS = tuple(PACKAGES)                                                                                  # 2026-12-22 부터 네 패키지가 같은 화면(글자 트리·진행 칸·6자리·10자리 질문)


# ==============================================================
# 보기 글에서 후보 이름(번호)을 꾸민 색 표시(simple_project)를 빼고 글만 비교한다
# ==============================================================
def plain(options: list[str]) -> list[str]:
    options = [re.sub(r" :(?:green|gray)\[\*\*\\\[(?:관세청 품목분류 고시|관세율표)\\\]\*\*\]", "", option) for option in options]  # 근거 표시 빼기
    return [re.sub(r":blue\[\*\*(.*?)\*\*\]", r"\1", option) for option in options]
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
    assert "관세청 품목분류 고시(연번 57)" in graded[0]["grade_reason"] and "결정사례" not in graded[0]["grade_reason"]


# ==============================================================
# 근거 등급: 상태가 "삭제"인 고시는 근거로 치지 않는다 (네 패키지 같은 규칙, 2026-12-22 사용자 요청)
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_deleted_notice_is_not_evidence(package):
    grade = module(package, "trade_evidence_grade_service")
    deleted = {"text": "", "decision": {"entry_no": 57, "decided_hs6": ["392490"], "status": "삭제", "review_state": "AUTO_EXTRACTED"}}
    candidate = {"component": "용기", "hs6": "392490", "name": "", "reason": "", "basis": "연번 57 결정", "entries": [57]}
    graded = grade.grade_candidates([candidate], [deleted], {"stance": "DETERMINED"})
    assert graded[0]["grade"] == "C"                                                                         # 삭제된 고시뿐이면 관세율표 기준


# ==============================================================
# 근거 등급 A(실전판): 실제 DB 의 검토 상태 값으로 자동 추출(AUTO_EXTRACTED)은 A, 검토 필요(NEEDS_REVIEW)는 B
# ==============================================================
@pytest.mark.parametrize("package", PROJECTS)
def test_grade_a_uses_real_review_state_values(package):
    grade = module(package, "trade_evidence_grade_service")
    determined = {"stance": "DETERMINED"}
    candidate = {"component": "용기", "hs6": "392490", "name": "", "reason": "", "basis": "연번 57 결정", "entries": [57]}

    def case(review_state: str) -> dict:
        return {"text": "", "decision": {"entry_no": 57, "decided_hs6": ["392490"], "status": "유효", "review_state": review_state}}
    auto = grade.grade_candidates([candidate], [case("AUTO_EXTRACTED")], determined, {"392490"})
    assert auto[0]["grade"] == "A" and "관세청 품목분류 고시(연번 57)" in auto[0]["grade_reason"]
    assert grade.final_grades(auto, "supported")[0]["grade"] == "A"                                          # 검증 통과면 그대로
    assert grade.final_grades(auto, "unsupported")[0]["grade"] == "B"                                        # 검증 실패면 B
    review = grade.grade_candidates([candidate], [case("NEEDS_REVIEW")], determined, {"392490"})
    assert review[0]["grade"] == "B" and "검토 필요" in review[0]["grade_reason"]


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
    assert any("사전심사" in notice for notice in state["notices"]) and "근거 등급: 관세율표 기준 · 관세율표 문구로 좁힌 번호예요. 같은 번호의 고시는 아직 없어요." in state["notices"]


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
        assert "근거 등급: 관세율표 기준 · 관세율표 문구로 좁힌 번호예요. 같은 번호의 고시는 아직 없어요." in state["notices"] and any("사전심사" in notice for notice in state["notices"])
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
    workflow.early_output = None                                                                             # simple_project_graph: 검증과 함께 시작한 출력 검사가 없음 → 여기서 검사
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
    st.session_state["answers"] = getattr(request, "answers", None)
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
    lead = {k: v for k, v in first.items() if k not in ("fact_headings", "fact_against")}                    # simple_project_graph 는 답이 가리킨 호도, simple_project 는 반대쪽 호도 함께 남김
    assert first.get("fact_headings") in (None, {"바탕이 편물이다": "6110"})
    assert lead == {"confirmed_chapters": ["61"], "rejected_chapters": [], "facts": ["바탕이 편물이다"], "turn_facts": ["바탕이 편물이다"]}
    again = service.merged_choices(first, {"61": "아니요", "62": "모름"}, [QUESTION | {"id": "Q9"}], {"Q9": "아니요"})
    assert {k: v for k, v in again.items() if k not in ("fact_headings", "fact_against")} == {"confirmed_chapters": [], "rejected_chapters": ["61"], "facts": ["바탕이 편물이 아니다"],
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


ASK_APP = '''
import streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
st.session_state.setdefault("previous_example", "직접 입력")
st.session_state.setdefault("question_text", "볼펜 한국 관세율")
request = rv.render_question_form("시험") or rv.pending_request()                                        # 네 패키지 모두 같은 질문 칸 (2026-12-22)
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
rv.render_followup_input()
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
    named: str = "면 조끼(6110.20)" if package in SCREENS else "6110.20"                         # 글자 트리 패키지는 이름(번호)
    tag: str = " [관세율표]" if package in SCREENS else ""                                         # (simple_project) 근거 표시
    assert app.chat_message[1].markdown[0].value == f"1차: {named} 후보{tag} 외 1개 · 관세율표 기준"                         # 지난 답변은 한 줄 요약
    latest = app.chat_message[3]
    assert "제61류 후보" in latest.info[0].value and latest.radio[1].label.endswith("겉감이 편물인가요?")                       # 결론 → 갈림 질문
    assert not any("자세한 이유" in item.value for item in latest.markdown)                                         # 나머지 본문은 자세히 보기 안
    latest.toggle[0].set_value(True).run()
    assert any("자세한 이유" in item.value for item in app.chat_message[3].markdown)

    expected = {"confirmed_chapters": [], "rejected_chapters": [], "facts": ["사실 0"], "said": "겉감은 폴리에스터예요"}  # 사실로 붙일지는 Workflow 가 정함
    assert app.chat_message[2].text[0].value == "고른 답: 사실 0"

    if True:                                                                                                       # 질문 칸이 떠 있으면 입력창 대신 칸 맨 아래 자유 칸
        assert not app.chat_input
        app.chat_message[3].text_area[0].input("겉감은 폴리에스터예요").run()
        send = next(item for item in app.chat_message[3].button if item.key.startswith("rule_choices_send_"))
        assert send.label == "덧붙인 말로 이어서 답변" and not send.disabled
        send.click().run()
        assert app.session_state["pending_choices"] == expected
        assert app.session_state["pending_answers"] == [{"answer": "덧붙인 말", "color": "blue", "question": "", "text": "겉감은 폴리에스터예요"}]
        return
    app.chat_input[0].set_value("겉감은 폴리에스터예요").run()                                                          # 직접 쓴 사실
    assert app.session_state["sent"] == {"choices": expected, "note": "겉감은 폴리에스터예요"}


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
    workflow.build = lambda: SimpleNamespace(invoke=lambda state, config=None: invoked.append(state) or state,
                                             stream=lambda state, config=None, stream_mode=None:              # simple_project_graph 는 stream 으로 노드마다 진행 단계를 알림
                                             invoked.append(state) or iter([("values", state)]))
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
def test_followup_input_and_sidebar_hide_when_navigation_is_off(package, tmp_path, monkeypatch):
    import json
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("TRADE_RULE_NAVIGATION", "0")
    script = tmp_path / "chat.py"
    script.write_text(CHAT_APP.format(package=package, data=json.dumps({"result": full_result(), "more": 0}, ensure_ascii=False))
                      + "rv.render_fact_sidebar()\n", encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert not app.chat_input and not app.sidebar.markdown and not app.sidebar.button


# ==============================================================
# (화면 검사 의견 반영, 네 패키지) 더 좁히려면 답해 주세요 칸
#   처음엔 아무것도 안 고름, 류는 한 질문에 하나만, 사실 질문마다 번호·직접 입력, 잘 모르겠음도 답으로 셈
# ==============================================================
def two_chapter_result(question: str) -> dict:
    result = screen_result(question, [], {})
    result["rule_path"]["chapters"] = [
        {"chapter": "19", "name": "곡물 조제품", "section": 4, "reason": "", "status": "kept", "note_quote": "", "moved_to": ""},
        {"chapter": "21", "name": "각종 조제 식료품", "section": 4, "reason": "", "status": "kept", "note_quote": "", "moved_to": ""}]
    return result


def clear_app(tmp_path, result: dict, package: str = "simple_project_graph"):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "app.py"
    script.write_text(APP.format(package=package, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
    return AppTest.from_file(str(script), default_timeout=30).run()


def send_button(app):
    return next(item for item in app.button if item.key and item.key.startswith("rule_choices_send_"))      # 이어서 답변 버튼


@pytest.mark.parametrize("package", PACKAGES)
def test_clear_form_starts_empty_numbers_questions_and_counts_answers(package, tmp_path):
    app = clear_app(tmp_path, screen_result("몸체가 플라스틱인가요?", [], {}), package)
    tree: bool = package in SCREENS                                                           # 글자 트리 패키지는 보기 글에 이어지는 곳을 붙임
    chapter: str = "플라스틱(제39류)" if tree else "제39류 「플라스틱」"
    assert app.radio[0].label == f"질문 1 / 2 · 이 물품이 {chapter}에 해당하나요?" and app.radio[0].value is None
    assert plain(app.radio[0].options) == (["예", "아니요 → 다른 류를 다시 찾아요", "잘 모르겠음 → 확인할 자료를 알려 드려요"] if tree
                                    else ["예", "아니요", "잘 모르겠음"])
    assert app.radio[1].label == "질문 2 / 2 · 몸체가 플라스틱인가요?" and app.radio[1].value is None              # 미리 선택 없음
    assert plain(app.radio[1].options) == (["예", "아니요", "직접 입력 (아래 칸에 써 주세요)", "잘 모르겠음 → 확인할 자료를 알려 드려요"] if tree
                                    else ["예", "아니요", "직접 입력", "잘 모르겠음"])
    assert send_button(app).disabled and send_button(app).label == "답한 질문이 없어요"                           # 하나도 안 고르면 꺼짐
    assert len(app.text_input) == 1 and app.text_input[0].value == ""                                         # 직접 입력 칸은 처음부터 보임(비어 있음)
    assert app.text_area[0].label == "그 밖에 알려 줄 사실이나 궁금한 점 (선택)"                                     # 칸 맨 아래 자유 칸
    app.radio[1].set_value("예").run()
    assert send_button(app).label == "답 1개로 이어서 답변" and not send_button(app).disabled
    send_button(app).click().run()
    assert app.session_state["sent"]["facts"] == ["예 사실"] and app.session_state["note"] == "고른 답: 예 사실"
    app.session_state["result"] = screen_result("뚜껑이 실리콘인가요?", ["예 사실"], {"facts": ["예 사실"]}, "실리콘 사실", "실리콘 아님")
    app.run()                                                                                                # 결과가 바뀌면 앞에서 고른 값이 옮겨 붙지 않음
    assert app.radio[1].label.endswith("뚜껑이 실리콘인가요?") and app.radio[1].value is None


@pytest.mark.parametrize("package", PACKAGES)
def test_clear_form_asks_one_chapter_question_with_both_and_unknown(package, tmp_path):
    app = clear_app(tmp_path, two_chapter_result("압착 귀리 플레이크가 가공됐나요?"), package)
    assert app.radio[0].label == "질문 1 / 2 · 이 물품은 어느 류에 더 가까운가요? (하나만 고르세요)"
    assert plain(app.radio[0].options) == (["곡물 조제품(제19류)", "각종 조제 식료품(제21류)", "둘 다 해당될 것 같음 → 어느 쪽이 주된지 따져 봐요",
                                     "잘 모르겠음 → 확인할 자료를 알려 드려요"] if package in SCREENS
                                    else ["제19류 「곡물 조제품」", "제21류 「각종 조제 식료품」", "둘 다 해당될 것 같음", "잘 모르겠음"])
    app.radio[0].set_value("제21류 「각종 조제 식료품」").run()
    send_button(app).click().run()
    assert app.session_state["sent"]["confirmed_chapters"] == ["21"] and app.session_state["sent"]["rejected_chapters"] == []
    assert app.session_state["note"] == "고른 답: 제21류에 더 가까움"

    app = clear_app(tmp_path, two_chapter_result("압착 귀리 플레이크가 가공됐나요?"), package)
    app.radio[0].set_value("둘 다 해당될 것 같음").run()
    send_button(app).click().run()
    sent = app.session_state["sent"]
    assert sent["confirmed_chapters"] == [] and sent["facts"] == ["이 물품은 제19류·제21류 설명에 모두 맞아 보인다"]  # 통칙 3으로 따지도록 사실로 넘김


@pytest.mark.parametrize("package", PACKAGES)
def test_clear_form_opens_direct_input_under_its_question(package, tmp_path):
    app = clear_app(tmp_path, screen_result("겉감이 편물인가요?", [], {}), package)
    app.radio[1].set_value("직접 입력").run()
    assert len(app.text_input) == 1 and send_button(app).disabled                                           # 보기만 고르고 아직 안 씀
    app = clear_app(tmp_path, screen_result("겉감이 편물인가요?", [], {}), package)
    app.text_input[0].input("겉감만 편물").run()                                                              # 보기를 안 골라도 칸에 쓰면
    assert app.radio[1].value == "직접 입력"                                                                  # 직접 입력이 저절로 골라짐
    assert send_button(app).label == "답 1개로 이어서 답변"
    send_button(app).click().run()
    assert app.session_state["sent"]["said"] == "(겉감이 편물인가요?) 겉감만 편물"
    assert app.session_state["note"] == "고른 답: 겉감이 편물인가요? → 겉감만 편물"


@pytest.mark.parametrize("package", PACKAGES)
def test_clear_form_sends_unknowns_as_this_turn_without_facts(package, tmp_path):
    app = clear_app(tmp_path, two_chapter_result("압착 귀리 플레이크가 가공됐나요?"), package)
    app.radio[0].set_value("잘 모르겠음").run()
    app.radio[1].set_value("잘 모르겠음").run()
    assert send_button(app).label == "답 2개(모름 2개 포함)로 이어서 답변"                                         # 모름도 답으로 셈
    send_button(app).click().run()
    sent = app.session_state["sent"]
    assert sent["facts"] == [] and sent["confirmed_chapters"] == [] and not any("새로 고른 답이 없어" in item.value for item in app.info)
    assert sent["turn_unknowns"] == ["이 물품이 제19류 「곡물 조제품」·제21류 「각종 조제 식료품」 중 어느 류에 더 가까운지",
                                     "압착 귀리 플레이크가 가공됐나요?"]
    nav = module(package, "trade_rule_navigation_service")
    question = nav.question_with_facts("귀리 플레이크?", nav.tidy_choices(sent))
    assert "[이번 차례]" in question and "- 사용자가 모른다고 한 것: 압착 귀리 플레이크가 가공됐나요?" in question  # 기존 이번 차례 경로를 그대로 씀


@pytest.mark.parametrize("package", PACKAGES)
def test_typed_words_keep_unknowns_chosen_on_screen(package, monkeypatch):
    nav = module(package, "trade_rule_navigation_service")
    monkeypatch.setattr(nav, "split_said", lambda client, said: {"facts": ["새 사실"], "questions": [], "unknowns": ["무게"]})
    merged = nav.with_said(None, {"facts": [], "said": "(질문) 답", "turn_unknowns": ["재질"]})
    assert merged["turn_unknowns"] == ["재질", "무게"] and merged["facts"] == ["새 사실"]                           # 화면의 모름과 입력창 모름을 함께


RESULT_APP = '''
import json, streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
rv.render_result(json.loads({result!r}))
'''


def answered_result(answer: str, unknowns: list[str]) -> dict:
    result = screen_result("몸체가 플라스틱인가요?", [], {"facts": [], "turn_unknowns": unknowns} if unknowns else {})
    return result | {"status": "ANSWERED", "answer": answer, "documents": [], "seconds": 1.0, "candidates": [], "steps": [],
                     "hs_candidates": [], "problems": [], "gaps": [], "notices": [], "restrictions": []}


def result_app(tmp_path, result: dict, package: str = "simple_project_graph"):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "result_app.py"
    script.write_text(RESULT_APP.format(package=package, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
    return AppTest.from_file(str(script), default_timeout=30).run()


@pytest.mark.parametrize("package", PACKAGES)
def test_document_lines_take_only_document_names_from_the_model(package):
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    answer = "후보는 그대로입니다.\n\n### 확인할 자료\n1. 원재료표, 제조공정서\n2. 제19류 해당 여부 확인 자료: 원재료표\n\n### 품목분류\n설명"
    lines, rest = view.document_lines(answer, ["귀리를 어떻게 가공했는지", "귀리를 볶았나요?"])
    assert lines == ["- 귀리를 어떻게 가공했는지 → 원재료표와 제조공정서에서 찾아볼 수 있어요.",               # 모델 서류 이름을 코드 틀에
                     "- 귀리를 볶았나요? → 제조공정서에서 찾아볼 수 있어요."]                                 # 어려운 말이 섞이면 질문 낱말로 고른 기본 서류
    assert "확인할 자료" not in rest and rest.startswith("후보는 그대로입니다.") and "### 품목분류\n설명" in rest   # 본문에서 빠져 두 번 안 보임


@pytest.mark.parametrize("package", PACKAGES)
def test_document_lines_fix_the_chapter_line_and_fill_in_defaults(package):
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    lines, rest = view.document_lines("후보는 그대로입니다.", [
        "이 물품이 제84류 「원자로·보일러」·제73류 「철강의 제품」 중 어느 류에 더 가까운지", "이 물품이 제19류 「곡물」에 해당하는지",
        "몸체 재질이 플라스틱인가요?", "저장 기능이 있는지", "포장 단위는?"])
    assert lines == ["- 제84류·제73류 중 어디에 들어가는지 → 무엇으로 만들었는지(원재료표)와 어디에 쓰는지(제품 설명서)를 보면 알 수 있어요.",
                     "- 제19류에 들어가는지 → 무엇으로 만들었는지(원재료표)와 어디에 쓰는지(제품 설명서)를 보면 알 수 있어요.",
                     "- 몸체 재질이 플라스틱인가요? → 성분표와 원재료표에서 찾아볼 수 있어요.",
                     "- 저장 기능이 있는지 → 제품 설명서와 도면에서 찾아볼 수 있어요.",
                     "- 포장 단위는? → 포장 라벨에서 찾아볼 수 있어요."] and rest == "후보는 그대로입니다."
    assert view.document_lines("후보는 그대로입니다.\n\n### 확인할 자료\n1. 성분표", []) == (
        [], "후보는 그대로입니다.\n\n### 확인할 자료\n1. 성분표")                                                    # 모름이 없으면 칸도 없고 답변 그대로


@pytest.mark.parametrize("package", PACKAGES)
def test_all_unknown_answer_shows_documents_under_the_conclusion(package, tmp_path):
    app = result_app(tmp_path, answered_result("세 가지 모두 확인되지 않아 후보를 그대로 둡니다.\n\n### 이렇게 보는 이유\n- 근거", ["몸체 재질"]), package)
    assert not app.exception, app.exception
    texts = [item.value for item in app.markdown]
    assert "세 가지 모두 확인되지 않아 후보를 그대로 둡니다." in [item.value for item in app.info]
    assert any(text.startswith("**확인할 자료**") for text in texts)
    assert "- 몸체 재질 → 성분표와 원재료표에서 찾아볼 수 있어요." in texts                                         # 모델이 빠뜨려도 코드가 채움
    assert any("'품목분류 사전심사'를 신청해서" in item.value for item in app.caption)

    app = result_app(tmp_path, answered_result("후보는 39류입니다.\n\n### 이렇게 보는 이유\n- 근거", []), package)
    assert not any(item.value.startswith("**확인할 자료**") for item in app.markdown)                          # 모름이 없으면 칸 없음


@pytest.mark.parametrize("package", PACKAGES)
def test_free_box_alone_sends_said_and_bubble_lists_each_answer(package, tmp_path):
    app = clear_app(tmp_path, two_chapter_result("압착 귀리 플레이크가 가공됐나요?"), package)
    app.text_area[0].input("설탕을 10% 넣었어요. 사전심사는 오래 걸리나요?").run()
    assert send_button(app).label == "덧붙인 말로 이어서 답변" and not send_button(app).disabled                  # 자유 칸만 써도 보냄
    app.radio[0].set_value("제21류 「각종 조제 식료품」").run()
    app.radio[1].set_value("잘 모르겠음").run()
    assert send_button(app).label == "답 2개(모름 1개 포함) + 덧붙인 말로 이어서 답변"
    send_button(app).click().run()
    sent = app.session_state["sent"]
    assert sent["said"] == "설탕을 10% 넣었어요. 사전심사는 오래 걸리나요?" and sent["confirmed_chapters"] == ["21"]
    assert sent["turn_unknowns"] == ["압착 귀리 플레이크가 가공됐나요?"]
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    assert [row["answer"] for row in app.session_state["answers"]] == ["제21류 「각종 조제 식료품」", "잘 모르겠음", "덧붙인 말"]  # 말풍선 답 줄(류는 짧은 이름)
    assert app.session_state["note"] == "고른 답: 제21류에 더 가까움 · 모름: 압착 귀리 플레이크가 가공됐나요? · 덧붙인 말: 설탕을 10% 넣었어요. 사전심사는 오래 걸리나요?"
    assert [line.split("\n")[-1].split("[")[0] for line in map(view.answer_line, [
        {"answer": "제21류 「각종 조제 식료품」", "color": "violet", "question": "어느 류에 더 가까운가요?"},
        view.answer_row("잘 모르겠음", "압착 귀리 플레이크가 가공됐나요?"),
        view.answer_row("덧붙인 말", "", "설탕을 10% 넣었어요.")])] == [":violet-badge", ":gray-badge", ":blue-badge"]


BUBBLE_APP = '''
import json, streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
rv.render_user_turn(json.loads({turn!r}))
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_user_bubble_shows_my_answers_one_per_line(package, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    rows = [view.answer_row("예", "몸체가 플라스틱인가요?"), view.answer_row("직접 입력", "뚜껑 재질은?", "실리콘*과* [고무]"),
            view.answer_row("잘 모르겠음", "아주 긴 질문 " * 10)]
    script = tmp_path / "bubble.py"
    script.write_text(BUBBLE_APP.format(package=package, turn=json.dumps({"text": "고른 답: …", "answers": rows}, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert app.markdown[0].value == "**내 답 3개**"
    assert app.markdown[1].value == ":gray[몸체가 플라스틱인가요?]  \n:green-badge[예]"                               # 질문 전체 아래에 답
    assert app.markdown[2].value == ":gray[뚜껑 재질은?]  \n:blue-badge[직접 입력] **실리콘\\*과\\* \\[고무\\]**"     # 쓴 글은 굵게, 문법 글자는 그대로 보이게
    assert app.markdown[3].value == ":gray[" + "아주 긴 질문 " * 9 + "아주 긴 질문]  \n:gray-badge[잘 모르겠음]"       # 긴 질문도 줄이지 않음
    assert view.answer_line(view.answer_row("덧붙인 말", "", "설탕 10%")) == ":blue-badge[덧붙인 말] **설탕 10%**"     # 질문 없는 자유 칸
    script.write_text(BUBBLE_APP.format(package=package, turn=json.dumps({"text": "조끼 관세율?"}, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert app.text[0].value == "조끼 관세율?" and not app.markdown                                             # 답 줄이 없으면 쓴 글 그대로


# ==============================================================
# 근거 등급은 A·B·C 글자 없이 짧은 색 배지와 한 줄 설명으로 보인다
# ==============================================================
GRADE_APP = '''
import streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
rv.render_grade_line("{badge}")
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_grade_line_shows_badge_name_and_one_line_note(package, tmp_path):
    from streamlit.testing.v1 import AppTest

    expected = {"A": (":green-badge[고시 일치]", "관세청이 같은 물품을 이 번호로 정한 고시가 있어요."),
                "B": (":blue-badge[고시 유사]", "비슷한 물품을 이 번호로 정한 고시가 있어요."),
                "C": (":gray-badge[관세율표 기준]", "관세율표 문구로 좁힌 번호예요. 같은 번호의 고시는 아직 없어요."),
                "보류": (":orange-badge[확인 필요]", "사실이 부족하거나 후보가 없거나 답변 검증을 통과하지 못해 다시 봐야 해요." if package in PROJECTS
                         else "번호를 가를 사실이 부족하거나 권할 후보가 없어 다시 봐야 해요.")}                                       # 기본판엔 검증 단계가 없어 검증 이야기를 하지 않음
    for badge, (mark, note) in expected.items():
        script = tmp_path / "grade.py"
        script.write_text(GRADE_APP.format(package=package, badge=badge), encoding="utf-8")
        app = AppTest.from_file(str(script), default_timeout=30).run()
        assert app.markdown[0].value == f"근거 등급 {mark} :small[:gray[{note}]]"
        assert "사전심사" in app.caption[0].value and " A " not in app.markdown[0].value


# ==============================================================
# 후보마다 근거 등급이 다르면 아래 줄을 높은 등급 하나로 뭉치지 않고 번호별로 보인다 (2026-12-22 실DB 점검)
# ==============================================================
MIXED_GRADE_APP = '''
import streamlit as st
from trade_compliance_assistant.{package}.view import result_view as rv
rv.render_grade_line("B", True, [{{"hs6": "871500", "grade": "B"}}, {{"hs6": "950300", "grade": "C"}}])
'''


@pytest.mark.parametrize("package", PACKAGES)
def test_grade_line_keeps_each_candidate_grade(package, tmp_path):
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "mixed.py"
    script.write_text(MIXED_GRADE_APP.format(package=package), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    line = app.markdown[0].value
    assert "8715.00 :blue-badge[고시 유사]" in line and "9503.00 :gray-badge[관세율표 기준]" in line


# ==============================================================
# (PC 시험 반영) 답마다 이어지는 호 후보와 답 조합 요약, 이미 답한 사실을 말만 바꿔 다시 묻지 않기
# ==============================================================
def split_result() -> dict:
    result = screen_result("이 기기는 통신망으로 송수신하나요?", [], {})
    path = result["rule_path"]
    path["chapters"] = []
    path["headings"] = [{"heading": "8517", "name": "전화기(셀룰러 통신망용)와 음성ㆍ영상 송수신 기기", "chapter": "85"},
                        {"heading": "8521", "name": "영상기록용이나 재생용 기기(비디오튜너를 결합한 것인지에 상관없다)", "chapter": "85"}]
    path["questions"] = [dict(path["questions"][0], yes_heading="8517", no_heading="8521"),
                         {"id": "Q2", "question": "동영상을 기록하나요?", "yes_fact": "동영상을 기록한다", "no_fact": "동영상을 기록하지 않는다",
                          "yes_heading": "8521", "no_heading": ""}]
    return result


@pytest.mark.parametrize("package", PACKAGES)
def test_reworded_answered_question_is_not_asked_again(package):
    nav = module(package, "trade_rule_navigation_service")
    facts = ["이 기기는 음성이나 영상을 통신망으로 송수신하는 기능이 있다"]
    assert nav.answered_already("이 기기는 음성이나 영상을 통신망으로 송수신하는 기능이 있다.", "없다", facts)
    assert not nav.answered_already("뚜껑이 실리콘이다", "뚜껑이 실리콘이 아니다", ["몸체가 플라스틱이다"])
    step = nav.RuleStep(notes=[], headings=[], questions=[
        nav.QuestionPick(question="통신 기능이 있나요?", yes_fact="이 기기는 음성이나 영상을 통신망으로 송수신하는 기능이 있다",
                         no_fact="이 기기는 통신 기능이 없다", yes_heading="8517", no_heading="8521"),
        nav.QuestionPick(question="주로 통신용으로 쓰나요?", yes_fact="주된 기능은 통신이다", no_fact="주된 기능은 영상 재생이다",
                         yes_heading="8517", no_heading="8521")])
    navigator = nav.RuleNavigator.__new__(nav.RuleNavigator)
    kept = navigator.pick_questions(step, [{"heading": "8517"}, {"heading": "8521"}], facts)
    assert [row["question"] for row in kept] == ["주로 통신용으로 쓰나요?"]                                  # 말만 바꾼 재질문은 빠지고 주된 기능 질문만
    assert "주된 기능(본질적 특성)" in nav.STEP_PROMPT


# ==============================================================
# (simple_project_graph 먼저) 글자 트리: 보기마다 "→ 이름(번호) 쪽 후보", 답한 뒤 말풍선에 같은 가지, 결론 번호는 이름(번호)
# ==============================================================
def tree_result() -> dict:
    result = split_result()
    result["hs_candidates"] = [{"component": "기기", "hs6": "852190", "name": "영상기록용이나 재생용 기기 > 기타", "basis": "", "reason": ""}]
    return result


@pytest.mark.parametrize("project", SCREENS)
def test_text_tree_shows_where_each_answer_leads(project, tmp_path):
    view = importlib.import_module(f"{BASE}.{project}.view.result_view")
    result = tree_result()
    path = result["rule_path"]
    targets = view.target_names(result, path)
    assert targets == {"8517": "전화기(제8517호)", "8521": "영상기록용이나 재생용 기기(8521.90)"}                             # 6자리 후보가 하나면 그 번호, 없으면 호
    assert view.short_name("자동자료처리기계와 그 단위기기, 자기식 > 휴대용 자동자료처리기계(중량이 10킬로그램 이하)") == "휴대용 자동자료처리기계"
    tag: str = " [관세율표]" if project in SCREENS else ""                                          # (simple_project) 고시 없는 후보 표시
    assert view.fact_labels(path["questions"][0], targets) == {
        "예": f"예 → 전화기(제8517호) 쪽 후보{tag}", "아니요": f"아니요 → 영상기록용이나 재생용 기기(8521.90) 쪽 후보{tag}",
        "직접 입력": "직접 입력 (아래 칸에 써 주세요)", "잘 모르겠음": "잘 모르겠음 → 확인할 자료를 알려 드려요"}
    assert view.combination_lines(path, 1, targets) == ["- 전화기(제8517호) 쪽 후보: 질문 1 예",
                                                        "- 영상기록용이나 재생용 기기(8521.90) 쪽 후보: 질문 1 아니요 · 질문 2 예"]
    assert view.combination_lines(dict(path, questions=path["questions"][:1]), 1, targets) == []             # 갈리는 질문이 하나면 보기 글로 충분
    assert view.name_first("후보는 8471.30(휴대용 자동자료처리기계)입니다. 1904.20(곡물 플레이크(볶지 않은 것))") == \
        "후보는 휴대용 자동자료처리기계(8471.30)입니다. 1904.20(곡물 플레이크(볶지 않은 것))"                                            # 괄호가 겹친 것은 그대로

    app = clear_app(tmp_path, result, project)
    assert plain(app.radio[0].options) == ["예 → 전화기(제8517호) 쪽 후보", "아니요 → 영상기록용이나 재생용 기기(8521.90) 쪽 후보",
                                    "직접 입력 (아래 칸에 써 주세요)", "잘 모르겠음 → 확인할 자료를 알려 드려요"]
    if project in SCREENS:                                                                          # 이어지는 후보 이름(번호)은 색·굵게
        assert app.radio[0].options[0] == "예 → :blue[**전화기(제8517호)**] 쪽 후보 :gray[**\\[관세율표\\]**]"
        assert view.short_name("음성 녹음용이나 재생용 기기 > 자기식ㆍ광학식이나 그 밖의 반도체 매체를 이용하는 기기") == \
            "자기식·광학식이나 그 밖의 반도체 매체를 이용하는 기기"                                                         # 긴 이름도 줄이지 않음
    assert "제8521호 영상기록용이나 재생용 기기" in app.radio[0].help                                                      # 긴 이름 전체는 ? 표시에
    assert not app.get("graphviz_chart")                                                                     # 그림은 뺌
    assert any("st-key-choice_tree" in item.value for item in app.markdown)                                  # 가지 선 CSS
    app.radio[0].set_value("아니요").run()
    send_button(app).click().run()
    row = app.session_state["answers"][0]                                                                    # 말풍선에 남길 답 줄
    assert row["picked"] == f"아니요 → 영상기록용이나 재생용 기기(8521.90) 쪽 후보{tag}" and len(row["options"]) == 4 and row["color"] == "red"


# (simple_project, 2026-12-22 사용자 결정) 후보마다 근거 출처 한 줄: 관세청 품목분류 고시면 초록(고시 번호·연번·물품), 아니면 관세율표 규정 회색.
# 질문 칸 보기에는 고시가 있는 후보 뒤에 초록 [관세청 품목분류 고시], 없으면 회색 [관세율표]. 고시 값은 검색된 사례 문서에서만 가져온다
def test_candidate_basis_line_and_notice_tag():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    case = {"kind": "case", "id": "CASE:57", "text": "품목분류 변경고시 연번 57: 볼 스플라인\n고시 품목분류2과-123 · 공표일 2026-09-14",
            "decision": {"entry_no": 57, "item_name": "볼 스플라인", "status": "유효", "decided_hs6": ["848210"]}}
    gone = {"kind": "case", "id": "CASE:58", "text": "", "decision": {"entry_no": 58, "item_name": "축", "status": "삭제", "decided_hs6": ["848310"]}}
    result = {"documents": [case, gone], "code_names": {},
              "hs_candidates": [{"component": "기기", "hs6": "848210", "name": "볼베어링", "entries": [57], "grade": "B", "basis": "", "reason": ""},
                                {"component": "기기", "hs6": "848310", "name": "전동축", "entries": [], "grade": "C", "basis": "", "reason": ""}]}
    notice, schedule = (view.basis_line(result, item) for item in result["hs_candidates"])
    assert notice.startswith(":green[8482.10 근거\\: 관세청 품목분류 고시 연번 57 ") and "품목분류2과-123" in notice and "비슷한 물품" in notice
    assert schedule == ":gray[8483.10 근거: 관세율표 제8483호 규정 \\(관세청 품목분류 고시 없음\\)]"                              # 삭제된 고시는 근거로 치지 않음
    case["decision"]["ref_no"] = "품목분류1과-9"                                                                 # 새 결과는 고시 번호를 따로 받음
    assert "품목분류1과-9" in view.basis_line(result, result["hs_candidates"][0] | {"grade": "A"}) and \
        "같은 물품" in view.basis_line(result, result["hs_candidates"][0] | {"grade": "A"})
    path = {"headings": [{"heading": "8482", "name": "구름베어링", "chapter": "84"}, {"heading": "8483", "name": "전동축", "chapter": "84"}]}
    labels = view.fact_labels({"yes_heading": "8482", "no_heading": "8483"}, view.target_names(result, path), view.backed_headings(result, path))
    assert labels["예"] == "예 → 볼베어링(8482.10) 쪽 후보 [관세청 품목분류 고시]" and labels["아니요"] == "아니요 → 전동축(8483.10) 쪽 후보 [관세율표]"
    assert view.lead_label(labels["예"]) == "예 → :blue[**볼베어링(8482.10)**] 쪽 후보 :green[**\\[관세청 품목분류 고시\\]**]"
    assert view.lead_label(labels["아니요"]) == "아니요 → :blue[**전동축(8483.10)**] 쪽 후보 :gray[**\\[관세율표\\]**]"


@pytest.mark.parametrize("project", SCREENS)
def test_answer_bubble_keeps_the_branch_with_picked_line(project):
    view = importlib.import_module(f"{BASE}.{project}.view.result_view")
    row = view.answer_row("아니요", "주로 통화용인가요?", "", ["예 → 전화기(제8517호) 쪽 후보", "아니요 → 영상기록용이나 재생용 기기(8521.90) 쪽 후보",
                                                             "잘 모르겠음"], "아니요 → 영상기록용이나 재생용 기기(8521.90) 쪽 후보")
    lines = view.answer_line(row).split("  \n")
    assert lines[0] == ":gray[주로 통화용인가요?]"
    if project in SCREENS:                                                                          # 고른 줄은 색 대신 선택 표시(●), 나머지는 빈 표시(○)
        assert lines[1] == ":gray[├ ○ 예 → 전화기\\(제8517호\\) 쪽 후보]"
        assert lines[2] == "├ ● **아니요 → 영상기록용이나 재생용 기기\\(8521.90\\) 쪽 후보**"
        assert lines[3] == ":gray[└ ○ 잘 모르겠음]"
    else:
        assert lines[1] == ":gray[├ 예 → 전화기\\(제8517호\\) 쪽 후보]"                                               # 안 고른 가지는 흐리게
        assert lines[2] == "├ :red[**아니요 → 영상기록용이나 재생용 기기\\(8521.90\\) 쪽 후보**]"                              # 고른 가지는 답 색·굵게
        assert lines[3] == ":gray[└ 잘 모르겠음]"                                                                 # 마지막은 끝 가지
    assert view.answer_line(view.answer_row("예", "질문?")) == ":gray[질문?]  \n:green-badge[예]"                  # 보기 목록이 없는 지난 답은 전과 같이


@pytest.mark.parametrize("project", SCREENS)
def test_settled_chapter_is_not_asked_again(project):
    service = module(project, "trade_rule_navigation_service")
    rows = [{"chapter": code, "name": "", "section": 16, "reason": "", "status": "kept", "note_quote": "", "moved_to": ""} for code in ("84", "85")]
    headings = [{"heading": "8471", "chapter": "84"}, {"heading": "8521", "chapter": "85"}]
    path = {"chapters": rows, "headings": headings, "questions": [], "answered_facts": []}
    assert [row["chapter"] for row in service.chapter_checks(path)] == ["84", "85"]                          # 처음엔 류를 물음
    assert service.chapter_checks(path | {"settled_chapters": ["84", "85"]}) == []                           # 답한 사실이 이미 가른 류
    assert service.chapter_checks(path | {"answered_facts": ["주된 기능은 전자사전"], "headings": headings[:1]}) == []  # 호가 한 류에만 남음
    assert [row["chapter"] for row in service.chapter_checks(path | {"headings": headings[:1]})] == ["84"]   # 호가 없는 류는 묻지 않음

    step = service.RuleStep(notes=[], headings=[], questions=[
        service.QuestionPick(question="주로 전자사전으로 쓰나요?", yes_fact="주된 기능은 전자사전이다", no_fact="주된 기능은 영상 재생이다",
                             yes_heading="8471", no_heading="8521")])
    navigator = service.RuleNavigator.__new__(service.RuleNavigator)
    settled: list[str] = []
    assert navigator.pick_questions(step, headings, ["주된 기능은 전자사전이다"], settled) == [] and settled == ["84", "85"]


# ==============================================================
# (simple_project_graph) 답변이 보류돼도 막다른 길이 되지 않게: 결론 카드(좁혀진 후보·사전심사), 걸린 점은 주의사항 칸, 다시 받기
# ==============================================================
@pytest.mark.parametrize("project", SCREENS)
def test_withheld_answer_still_shows_where_it_narrowed_and_next_step(project, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    view = importlib.import_module(f"{BASE}.{project}.view.result_view")
    assert view.short_name("영상기록용이나 재생용 기기(비디오튜너) > 기타") == "영상기록용이나 재생용 기기"                                 # 끝 이름이 "기타"면 호 이름
    result = answered_result("확인할 수 있는 근거가 부족해 답변을 보류합니다.", []) | {
        "status": "WITHHELD", "withheld_reason": "unsupported_claims",
        "verification": {"verdict": "unsupported", "problems": ["근거에 없는 HS 번호가 있습니다: 8521.90"], "source": "code"},
        "hs_candidates": [{"component": "기기", "hs6": "851981", "name": "음성 녹음용이나 재생용 기기 > 반도체 매체를 이용하는 기기",
                           "basis": "", "reason": ""}]}
    result["rule_path"]["questions"] = []
    script = tmp_path / "withheld.py"
    script.write_text(RESULT_APP.format(package=project, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    conclusion = [item.body for item in app.info if "관세율표 기준으로 좁힌 후보는" in item.body]
    assert conclusion and "반도체 매체를 이용하는 기기(8519.81)예요." in conclusion[0] and "사전심사를 신청" in conclusion[0]   # 결론은 후보와 사전심사 안내만
    assert not any("WITHHELD" in item.body or "근거에 없는 주장" in item.body for item in app.warning)                     # 내부 용어 노란 띠 없음
    assert [item.label for item in app.expander] .count("주의사항") == 1                                                     # 걸린 점은 접힌 주의사항 칸
    assert any("근거에 없는 HS 번호가 있습니다: 8521.90" in item.value for item in app.markdown)                          # 걸린 점
    assert any(item.label == "같은 답으로 설명 다시 받기" for item in app.button)
    assert not any("이 결과는 후보이며 확정 분류가 아닙니다" in item.value for item in app.caption)                         # 사전심사 안내는 한 번만


@pytest.mark.parametrize("project", PROJECTS)
def test_followup_rule_keeps_old_numbers_out_and_report_logs_problems(project, caplog):
    answer = module(project, "trade_answer_service")
    assert "앞 차례의 후보 번호가" in answer.FOLLOWUP_ANSWER_RULE
    verification = module(project, "trade_verification_service")
    service = verification.TradeVerificationService.__new__(verification.TradeVerificationService)
    with caplog.at_level("INFO"):
        service.report("unsupported", ["근거에 없는 HS 번호가 있습니다: 8521.90"], "code")
    assert "근거에 없는 HS 번호가 있습니다: 8521.90" in caplog.text


# ==============================================================
# (simple_project_graph) 결론은 근거·후보 → 더 좁힐 사실 → 사전심사 신청 순서, 부정형으로 끝내지 않기. 사전심사 줄은 겹치면 한 번만
# ==============================================================
@pytest.mark.parametrize("project", PROJECTS)
def test_conclusion_rule_leads_with_candidate_and_ends_with_advance_ruling(project, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    answer = module(project, "trade_answer_service")
    assert "관세율표 규정으로 좁힌 후보는" in answer.RULE_ANSWER_RULE and "사전심사를 신청해" in answer.RULE_ANSWER_RULE
    assert "단정할 수 없습니다\"처럼 못 하는 것을 말하는 문장으로 끝내지 마세요" in answer.RULE_ANSWER_RULE
    assert "반복하지 않아도 됩니다" not in answer.RULE_ANSWER_RULE                                                     # 예전 규칙(사전심사는 프로그램이 붙임)은 뺌

    for text, shown in (("후보는 음성 녹음·재생 기기(8519.81)입니다. 확정하려면 관세청 품목분류 사전심사를 신청해 관세청 판단을 받으세요. [RULE:1]", 0),
                        ("후보는 음성 녹음·재생 기기(8519.81)입니다. [RULE:1]", 1)):
        result = answered_result(text, [])
        result["rule_path"]["questions"] = []
        script = tmp_path / "ruling.py"
        script.write_text(RESULT_APP.format(package=project, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
        app = AppTest.from_file(str(script), default_timeout=30).run()
        assert sum("품목분류 사전심사(관세법 제86조)" in item.value for item in app.caption) == shown                     # 결론에 있으면 배지 아래 줄은 빼서 한 번만


# ==============================================================
# (simple_project_graph) 후보 표에 조건 없는 세율(기본·WTO)만 숫자로, 다른 세율은 종류만 한 줄, 결론에 후보 세율 한 줄 (모두 DB 조회값)
# ==============================================================
def kor_rate(code: str, value: str) -> dict:
    return {"territory": "KOR", "hs6": "851981", "national_code": "8519811000", "national_name": "", "rate_kind": code, "raw": "",
            "value": value, "form": "AD_VALOREM", "agreement": None, "rate_kind_name": "", "validity": "CONFIRMED",
            "valid_start": "20260101", "valid_end": "20261231", "source_as_of": None, "row": ""}


def rated_result() -> dict:
    result = answered_result("관세율표 규정으로 좁힌 후보는 음성 녹음·재생 기기(8519.81)입니다. [RULE:1]", [])
    result["rule_path"]["questions"] = []
    result["reference"] = {"mode": "AS_OF", "requested_date": "20261218", "evaluated_date": "20261218"}
    result["hs_candidates"] = [{"component": "기기", "hs6": "851981", "name": "음성 녹음용이나 재생용 기기 > 반도체 매체를 이용하는 기기",
                                "basis": "", "reason": ""}, {"component": "기기", "hs6": "852713", "name": "라디오 > 그 밖의 기기",
                                                              "basis": "", "reason": ""}]
    rates = [kor_rate("A", "종가 8%"), kor_rate("C", "종가 0%"), kor_rate("C1", "종가 0%"), kor_rate("FUS1", "종가 0%"),
             kor_rate("FUS2", "종가 0%"), kor_rate("FCN1", "종가 0%"), kor_rate("P", "종가 0%"), kor_rate("U", "종가 0%")]
    result["documents"] = [{"id": "TARIFF:KOR:851981", "kind": "tariff", "title": "", "text": "", "rates": rates}]
    return result


def test_conclusion_rates_one_line_per_national_code():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    result = rated_result()
    codes = [("8519811000", "3%", "5%"), ("8519819010", "8%", "13%"), ("8519819090", "8%", "13%")]
    result["documents"][0]["rates"] = [dict(kor_rate(kind, f"종가 {value}"), national_code=code)
                                       for code, basic, wto in codes for kind, value in (("A", basic), ("C", wto))]
    assert view.conclusion_rate_line(result) == ("관세율(한국 수입 기준, 조회일 2026-12-18)\n"
                                                 "- 반도체 매체를 이용하는 기기(8519.81): 10자리 번호마다 달라요\n"
                                                 "    - 8519.81-1000: 기본세율 3% · WTO협정세율 5%\n"
                                                 "    - 8519.81-9010: 기본세율 8% · WTO협정세율 13%\n"
                                                 "    - 8519.81-9090: 기본세율 8% · WTO협정세율 13%\n\n"
                                                 ":gray[WTO협정세율이 기본세율보다 높으면 낮은 기본세율이 적용돼요.]")
    assert view.wto_higher(result["documents"][0]["rates"]) and not view.wto_higher(rated_result()["documents"][0]["rates"])
    result["national_codes"] = {"851981": [{"code": code, "name": name} for code, name in
                                           (("8519811000", "음성 기록용"), ("8519819010", "디지털 기기"), ("8519819090", "기타"))]}
    assert view.conclusion_rate_line(result).split("\n")[1] == "- 반도체 매체를 이용하는 기기(8519.81-□□□□ · 세번 3개): 10자리 번호마다 달라요"


def test_six_digit_candidates_show_blank_last_four():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    three = [{"code": "8482101000", "name": "볼베어링 > 지름 30mm 이하"}, {"code": "8482102000", "name": "볼베어링 > 그 밖의 것"},
             {"code": "8482109000", "name": "기타"}]
    result = {"national_codes": {"848210": three, "848310": [{"code": "8483100000", "name": "전동축"}], "852713": []}}
    assert view.six_label(result, "848210") == "8482.10-□□□□ · 세번 3개"                                       # 6자리까지만 정해짐
    assert view.six_label(result, "848310") == "8483.10-0000"                                                  # 세번이 하나면 바로 10자리
    assert view.six_label(result, "852713") == "8527.13" and view.six_label({}, "852713") == "8527.13"         # 조회 결과가 없으면 6자리
    assert view.ten_digit_names(result, "848210") == "8482.10-1000 지름 30mm 이하 · 8482.10-2000 볼베어링 · 8482.10-9000 기타"
    tip = view.ten_digit_tip(result, ["848210", "848310"])
    assert tip.startswith("8482.10 아래 10자리 3개") and "- 8482.10-2000 볼베어링 > 그 밖의 것" in tip and "8483.10" not in tip
    path = {"headings": [{"heading": "8482", "chapter": "84", "name": "구름베어링"}, {"heading": "8483", "chapter": "84", "name": "전동축"}]}
    result |= {"hs_candidates": [{"hs6": "848210", "name": "구름베어링 > 볼베어링"}, {"hs6": "848310", "name": "전동축 > 전동축"}],
               "code_names": {}}
    assert view.target_names(result, path) == {"8482": "볼베어링(8482.10-□□□□ · 세번 3개)", "8483": "전동축(8483.10-0000)"}
    assert view.lead_label("예 → 볼베어링(8482.10-□□□□ · 세번 3개) 쪽 후보") == "예 → :blue[**볼베어링(8482.10-□□□□ · 세번 3개)**] 쪽 후보"
    assert view.question_tip(result, path, ["8482", "8483"]).startswith("제8482호 구름베어링 → 볼베어링(8482.10-□□□□ · 세번 3개)  \n8482.10 아래")


@pytest.mark.parametrize("project", SCREENS)
def test_candidate_table_shows_plain_rates_and_other_kinds(project, tmp_path):
    import json
    from streamlit.testing.v1 import AppTest

    view = importlib.import_module(f"{BASE}.{project}.view.result_view")
    result = rated_result()
    rates = view.korean_rates(result, "851981")
    assert view.plain_rate(rates, "A") == "8%" and view.plain_rate(rates, "C") == "0%"
    assert view.plain_rate([], "A") == "확인 필요"
    two = [kor_rate("A", "종가 8%"), dict(kor_rate("A", "종가 6.5%"), national_code="8519812000", national_name="그 밖의 것")]
    if project in SCREENS:                                                                           # 10자리 번호 전체(끝 4자리만 쓰면 -1000 이 세율처럼 읽힘)
        assert view.plain_rate(two, "A") == "8519.81-1000: 8% · 8519.81-2000: 6.5%"
        assert view.national_names([dict(two[0], national_name="귀리로 만든 것"), two[1]]) == "8519.81-1000 귀리로 만든 것 · 8519.81-2000 그 밖의 것"
        assert view.conclusion_rate_line(result) == ("관세율(한국 수입 기준, 조회일 2026-12-18)\n"
                                                     "- 반도체 매체를 이용하는 기기(8519.81): 기본세율 8% · WTO협정세율 0%")
    else:
        assert view.plain_rate(two, "A") == "-1000 8% · -2000 6.5%"                                          # 10자리 세번마다 끝 4자리와 함께
        assert view.national_names([dict(two[0], national_name="귀리로 만든 것"), two[1]]) == "-1000 귀리로 만든 것 · -2000 그 밖의 것"
        assert view.conclusion_rate_line(result) == ("관세율(한국 수입 기준, 조회일 2026-12-18): 반도체 매체를 이용하는 기기(8519.81) 기본세율 8% · WTO협정세율 0%")
    assert view.other_rate_kinds(rates) == ["한미 FTA 협정세율 · 미국산 물품, 원산지 증명이 있어야 적용", "할당관세 · 기간·물량 한정"]               # 선택 세율·북한산은 뺌

    script = tmp_path / "rates.py"
    script.write_text(RESULT_APP.format(package=project, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    frame = app.dataframe[0].value
    assert list(frame["기본세율"]) == ["8%", "확인 필요"] and list(frame["WTO협정세율"]) == ["0%", "확인 필요"]              # 조회 결과가 없는 번호는 확인 필요
    assert any("8519.81 다른 세율: 한미 FTA 협정세율" in item.value for item in app.caption)
    assert "기본세율 8% · WTO협정세율 0%" in app.info[0].value                                                       # 결론 카드에 후보 세율 한 줄
    assert any(item.value.startswith("8519.81 수입 요건: 확인 필요") for item in app.caption)                        # 요건 자료가 없으면 지어내지 않고 확인 필요

    plain = answered_result("후보는 음성 녹음·재생 기기(8519.81)입니다. [RULE:1]", []) | {"hs_candidates": rated_result()["hs_candidates"]}
    plain["rule_path"]["questions"] = []
    script.write_text(RESULT_APP.format(package=project, result=json.dumps(plain, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert "기본세율" not in list(app.dataframe[0].value.columns)                                                # 관세율을 조회하지 않은 질문은 칸 없음


# ==============================================================
# (simple_project·simple_project_graph) 수입 요건: 후보마다 한 줄(있음·없음·확인 필요), 자세히 보기에 10자리별 상세. 값은 DB 조회 결과만
# ==============================================================
def requirement_items() -> list[dict]:
    return [{"hs_cd": "8519811000", "law_cd": "23", "law_nm": "전기용품 및 생활용품 안전관리법", "agency_cd": "B1",
             "agency_nm": "한국제품안전관리원", "doc_nm": "안전확인신고증명서", "start_date": "20260101"},
            {"hs_cd": "8519812000", "law_cd": "39", "law_nm": "전파법", "agency_cd": "B2", "agency_nm": "국립전파연구원",
             "doc_nm": "적합성평가확인서", "start_date": "20260101"}]


@pytest.mark.parametrize("package", ["simple_project", "simple_project_graph"])
def test_requirement_line_says_found_none_or_unknown(tmp_path, package):
    import json
    from streamlit.testing.v1 import AppTest

    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    items = requirement_items()
    assert view.requirement_summary({"checked": 2, "items": items}) == \
        ("수입 요건 2개 · 전기용품 및 생활용품 안전관리법 「안전확인신고증명서」(한국제품안전관리원)"
         " · 전파법 「적합성평가확인서」(국립전파연구원)")
    assert view.requirement_summary({"checked": 3, "items": []}).startswith("수입 요건 없음 (DB 기준")
    assert view.requirement_summary({"checked": 0, "items": []}).startswith("확인 필요")
    assert view.requirement_summary(None).startswith("확인 필요")                                                # 조회 실패·자료 없음
    half = view.requirement_summary({"checked": 2, "total": 5, "items": []})                                  # 6자리 아래 번호를 다 받지 않음
    assert half.startswith("확인 필요") and "10자리 5개 중 2개만 조회함" in half
    assert view.requirement_summary({"checked": 2, "total": 5, "items": items}).endswith("(10자리 5개 중 2개만 조회함)")
    assert view.requirement_summary({"checked": 3, "total": 3, "items": []}).startswith("수입 요건 없음")      # 다 받았으면 없음
    many = [dict(items[0], law_cd=f"{n}", law_nm=f"법 {n}") for n in range(5)]
    assert view.requirement_summary({"checked": 1, "items": many}).endswith("외 2개")

    result = rated_result() | {"requirements": {"851981": {"checked": 2, "items": items}, "852713": {"checked": 4, "items": []}}}
    assert view.requirement_lines(result) == [
        "8519.81 수입 요건: 2개 · 전기용품 및 생활용품 안전관리법 「안전확인신고증명서」(한국제품안전관리원) · 전파법 「적합성평가확인서」(국립전파연구원)",
        "8527.13 수입 요건: 없음 (DB 기준, 세관장 확인 대상이 아님)"]
    script = tmp_path / "req.py"
    script.write_text(RESULT_APP.format(package=package, result=json.dumps(result, ensure_ascii=False)), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    assert any(item.value.startswith("8519.81 수입 요건: 2개") for item in app.caption)


@pytest.mark.parametrize("package", ["simple_project", "simple_project_graph"])
def test_requirement_detail_table_lists_each_ten_digit_code(tmp_path, package):
    import json
    from streamlit.testing.v1 import AppTest

    script = tmp_path / "detail.py"
    script.write_text('''
import json, streamlit as st
from trade_compliance_assistant.PACKAGE.view import result_view as rv
rv.render_requirements(json.loads({result!r}))
'''.format(result=json.dumps({"requirements": {"851981": {"checked": 2, "items": requirement_items()}}}, ensure_ascii=False)),
                      encoding="utf-8")
    script.write_text(script.read_text(encoding="utf-8").replace("PACKAGE", package), encoding="utf-8")
    app = AppTest.from_file(str(script), default_timeout=30).run()
    frame = app.dataframe[0].value
    assert list(frame["HS"]) == ["8519.81-1000", "8519.81-2000"] and list(frame["적용 시작"]) == ["2026-01-01", "2026-01-01"]
    assert list(frame["확인 서류"]) == ["안전확인신고증명서", "적합성평가확인서"]
    assert "공공데이터포털" in app.caption[0].value


# PC 화면(2026-12-22): 8519.81 이 '확인 필요'. 수집이 8417.80 에서 멈춰 8519.81 은 아직 조회 기록이 없어서 맞는 표시다.
# 경계의 6자리(일부 10자리만 받음)가 '없음'으로 보이지 않게 조회 기록 수와 품목 코드 표의 10자리 수를 함께 읽는다.
def test_repository_reads_checked_and_total_ten_digit_counts():
    repo_module = importlib.import_module(f"{BASE}.simple_project.repository.trade_repository")
    repository = repo_module.TradeRepository.__new__(repo_module.TradeRepository)
    rows = {"select_customs_confirm_checks": [{"hs6": "841780", "checked": 2, "total": 5}],
            "select_customs_confirm_items": []}
    repository.select = lambda name, params: rows[name]
    found = repository.customs_confirm(["841780", "851981"])
    assert found == {"841780": {"checked": 2, "items": [], "total": 5}, "851981": {"checked": 0, "items": []}}
    sql = (Path(repo_module.__file__).with_suffix(".sql")).read_text(encoding="utf-8")
    block = sql[sql.index("-- name: select_customs_confirm_checks"):sql.index("-- name: select_customs_confirm_items")]
    assert "AS TOTAL" in block and "LENGTH(H.HS_CD) = 10" in block


@pytest.mark.parametrize("module_path", ["simple_project_graph.controller.trade_graph_controller", "simple_project.controller.trade_controller"])
def test_requirement_lookup_failure_does_not_break_answer(module_path):
    controller = importlib.import_module(f"{BASE}.{module_path}")

    class Broken:
        def customs_confirm(self, codes):
            raise RuntimeError("neo4j down")

    class Fine:
        def customs_confirm(self, codes):
            return {code: {"checked": 1, "items": []} for code in codes}

    assert controller.customs_requirements(Broken(), [{"hs6": "851981"}]) is None                            # 화면은 확인 필요
    assert controller.customs_requirements(Fine(), [{"hs6": "851981"}]) == {"851981": {"checked": 1, "items": []}}
    assert controller.customs_requirements(Fine(), []) is None


def test_customs_confirm_collector_reads_xml_and_hides_key():
    collector = importlib.import_module("trade_compliance_assistant.tools.data_pipeline.collect_customs_confirm")
    body = ("<response><header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header><body><items>"
            "<item><hsSgn>8519811000</hsSgn><dcerCfrmLworCd>A1</dcerCfrmLworCd><dcerCfrmLworNm>전파법</dcerCfrmLworNm>"
            "<reqApreIttCd>B2</reqApreIttCd><reqApreIttNm>국립전파연구원</reqApreIttNm><aplyStrtDt>20260101</aplyStrtDt></item>"
            "</items><totalCount>1</totalCount></body></response>").encode()
    code, message, total, rows = collector.parse(body)
    assert code == "00" and total == 1 and len(rows) == 1
    assert rows[0]["dcerCfrmLworNm"] == "전파법" and collector.field(rows[0], "agency_nm") == "국립전파연구원"
    empty = collector.parse(b"<response><header><resultCode>00</resultCode></header><body><items/></body></response>")
    assert empty[3] == [] and collector.is_ok(empty[0])                                                      # 요건 없는 번호
    assert collector.masked("https://x?serviceKey=abc%2Bdef&hsSgn=1") == "https://x?serviceKey=***&hsSgn=1"
    assert collector.KEY_NAMES[0] == "KCS_CONFIRM_ITEM_API_KEY"


def test_customs_confirm_collector_saves_files_and_resumes(tmp_path, monkeypatch):
    collector = importlib.import_module("trade_compliance_assistant.tools.data_pipeline.collect_customs_confirm")
    sink = collector.FileSink(tmp_path)
    item = {"hsSgn": "8519811000", "dcerCfrmLworNm": "전파법", "reqApreIttNm": "국립전파연구원"}
    sink.save("8519811000", "2", "00", "NORMAL SERVICE.", [item], "<response>***</response>")
    sink.save("8519812000", "2", "00", "", [], "")
    sink.save("8519813000", "2", "99", "ERROR", [], "")
    assert sink.done("2") == {"8519811000", "8519812000"}                                                     # 오류 번호는 다음에 다시 부름
    sink.manifest({"calls": 3})
    manifest = collector.json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert (manifest["checked_hs"], manifest["hs_with_items"], manifest["item_rows"], manifest["not_ok"]) == (3, 1, 1, 1)
    table = (tmp_path / "items.csv").read_text(encoding="utf-8-sig").splitlines()
    assert table[0] == "hs_cd,imex_tp_cd,collected_at,dcerCfrmLworNm,hsSgn,reqApreIttNm" and "전파법" in table[1]   # 응답 항목 이름 그대로
    assert (tmp_path / "checks.csv").read_bytes().count(b"\xef\xbb\xbf") == 1                                 # BOM 은 맨 앞 한 번
    assert list((tmp_path / "samples").glob("*.xml")) == [tmp_path / "samples" / "8519811000_2.xml"]

    calls = []
    monkeypatch.setattr(collector, "call", lambda key, params: calls.append(params["hsSgn"]) or ("00", "", 0, [], ""))
    monkeypatch.setattr(collector, "CALL_GAP", 0)
    collector.collect(sink, "key", "2", 10, ["8519811000", "8519813000", "8519814000"])
    assert calls == ["8519813000", "8519814000"]                                                              # 이어서 하기
    monkeypatch.setattr("sys.argv", ["collect_customs_confirm", "--execute"])
    with pytest.raises(SystemExit):                                                                          # 수집기는 DB 에 쓰지 않음 (적재는 load_customs_confirm)
        collector.main()


# ==============================================================
# 수입 요건 적재: 파일 → TCA_CSTM_CFRM·TCA_CSTM_CFRM_CHK. 마지막 정상 조회 줄만, PK 열 중복 없이, 물리 PK 있음·FK 없음 DDL
# ==============================================================
def test_customs_confirm_loader_reads_latest_ok_rows(tmp_path):
    loader = importlib.import_module("trade_compliance_assistant.tools.data_pipeline.load_customs_confirm")
    first = {"aplyStrtDt": "20200406", "bfhnAffcRtmTpcd": "2", "dcerCfrmLworCd": "01", "dcerCfrmLworNm": "약사법", "hsSgn": "3307903000",
             "reqApreIttCd": "243", "reqApreIttNm": "한국의약품수출입협회", "reqCfrmIstmNm": "표준통관예정보고서(의약품등)"}
    second = dict(first, reqApreIttCd="261", reqApreIttNm="한국동물약품협회")
    lines = [{"hs_cd": "3307903000", "imex_tp_cd": "2", "collected_at": "2026-12-22T09:00:00+09:00", "item": first},    # 앞선 조회(버림)
             {"hs_cd": "3307903000", "imex_tp_cd": "2", "collected_at": "2026-12-22T10:00:00+09:00", "item": first},
             {"hs_cd": "3307903000", "imex_tp_cd": "2", "collected_at": "2026-12-22T10:00:00+09:00", "item": second},
             {"hs_cd": "3307903000", "imex_tp_cd": "2", "collected_at": "2026-12-22T10:00:00+09:00", "item": second}]  # 같은 줄 두 번
    (tmp_path / "items.jsonl").write_text("\n".join(json.dumps(line, ensure_ascii=False) for line in lines), encoding="utf-8")
    (tmp_path / "checks.csv").write_text("\ufeffhs_cd,imex_tp_cd,item_cnt,result_cd,result_msg,checked_at\n"
                                         "3307903000,2,1,OK,,2026-12-22T09:00:00+09:00\n"
                                         "3307903000,2,2,OK,,2026-12-22T10:00:00+09:00\n"
                                         "8519811000,2,0,OK,,2026-12-22T10:00:01+09:00\n"
                                         "8519812000,2,0,ERROR,접속 실패,2026-12-22T10:00:02+09:00\n", encoding="utf-8")
    checks, items, skipped = loader.read_files(tmp_path)
    assert [(row["hs_cd"], row["row_cnt"]) for row in checks] == [("3307903000", 2), ("8519811000", 0)] and skipped == 1
    assert [(row["agency_cd"], row["doc_nm"], row["start_date"], row["src_kind_raw"], row["row_no"]) for row in items] == [
        ("243", "표준통관예정보고서(의약품등)", "20200406", "2", 2), ("261", "표준통관예정보고서(의약품등)", "20200406", "2", 3),
        ("261", "표준통관예정보고서(의약품등)", "20200406", "2", 4)]                                              # 근거는 줄마다 (줄 번호 = ROW_NO)
    assert len({loader.link_bk(row) for row in items}) == 2 and len({loader.cfrm_key(row) for row in items}) == 2   # 연결·기준은 키마다 한 줄
    assert items[0]["hs_raw"] == "3307903000" and items[0]["law_nm_raw"] == "약사법"
    assert loader.bad_rows(items) == [] and loader.bad_rows([dict(items[0], start_date="")]) != []
    assert loader.missing_codes(items, {("CFRM_LAW", "01")}) == [{"grp": "CFRM_AGNC", "cd": "243", "nm": "한국의약품수출입협회", "start_date": "20200406"},
                                                                 {"grp": "CFRM_AGNC", "cd": "261", "nm": "한국동물약품협회", "start_date": "20200406"}]
    artifact = loader.artifact_values(tmp_path, items)
    assert artifact["release_key"] == "20261222" and len(artifact["content_hash"]) == 64 and artifact["file_nm"] == "items.jsonl"
    assert set(re.findall(r":([a-z]\w*)", loader.INSERT_ARTIFACT)) == set(artifact) | {"artifact_id", "source_id", "user_id"}
    common = {"kind": "", "territory": "", "edition": "", "source_id": "", "user_id": ""}
    link = {"hs_cd": "", "cfrm_id": "", "start_date": "", "collected_at": ""}
    rows = {loader.MERGE_CHK: {key: checks[0][key] for key in ("hs_cd", "hs6_cd", "imex_cd", "row_cnt", "result_cd", "checked_at")},
            loader.MERGE_LINK: link | {"hs6_cd": ""},
            loader.MERGE_EVD: link | {key: items[0][key] for key in (*loader.RAW_KEYS, "row_no")} | {"artifact_id": "", "sheet_no": 1}}
    for statement, row in rows.items():                                                                       # 넘기는 바인드 = 문장의 바인드 (남거나 모자라면 Oracle 오류)
        assert set(loader.binds(statement, [row], common)[0]) == set(re.findall(r":([a-z]\w*)", statement)), statement[:40]


def test_customs_confirm_ddl_has_primary_keys_without_foreign_keys_and_full_comments():
    folder = Path(__file__).resolve().parents[2] / "database" / "oracle" / "trade_compliance_assistant"
    ddl = (folder / "150_proposed_customs_confirm_create.sql").read_text(encoding="utf-8")
    body = "\n".join(line for line in ddl.splitlines() if not line.lstrip().startswith("--"))
    assert "FOREIGN KEY" not in body and "REFERENCES" not in body and "CHECK (" not in body and "UNIQUE" not in body     # 사용자 결정: 물리 FK·CHECK 없음
    assert body.count("CREATE SEQUENCE") == 1 and "SEQ_TCA_CSTM_CFRM START WITH 1" in body                     # 기준 표만 채번
    hs_key = ["TERRITORY_KIND_CD", "TERRITORY_ID", "HS_EDITION_ID", "HS_CD"]
    keys = {"TCA_CSTM_CFRM": ["CSTM_CFRM_ID"], "TCA_CSTM_CFRM_LINK": hs_key + ["CSTM_CFRM_ID", "VALID_START_DATE"],
            "TCA_CSTM_CFRM_CHK": hs_key + ["IMEX_CD"],
            "TCA_CSTM_CFRM_EVD": hs_key + ["CSTM_CFRM_ID", "VALID_START_DATE", "SOURCE_ARTIFACT_ID", "SHEET_NO", "ROW_NO"]}
    for table, key in keys.items():                                                                           # 부모 키를 앞에서부터 그대로 이어받음
        block = re.search(rf"CREATE TABLE TRADE_COMPLIANCE_ASSISTANT\.{table} \((.*?)\) TABLESPACE DATA LOGGING;", body, re.S).group(1)
        columns = [line.split()[0] for line in block.strip().splitlines()]
        assert columns[:len(key)] == key, table
        assert f"ADD CONSTRAINT PK_{table} PRIMARY KEY ({', '.join(key)});" in body, table                  # 물리 PK 는 부모 키를 승계한 열 순서
        assert f"COMMENT ON TABLE TRADE_COMPLIANCE_ASSISTANT.{table} IS" in body
        assert all(f"COMMENT ON COLUMN TRADE_COMPLIANCE_ASSISTANT.{table}.{column} IS" in body for column in columns), table
        assert columns[-4:] == ["CREATE_DATE", "CREATE_USER_ID", "UPDATE_DATE", "UPDATE_USER_ID"]
    loader = importlib.import_module("trade_compliance_assistant.tools.data_pipeline.load_customs_confirm")
    assert [len(loader.statements(kind)) for kind in ("ddl", "codes", "verify", "drop_old")] == [81, 11, 11, 4]   # 허용한 문장만 (시퀀스 1·테이블 4·인덱스 9·PK 4·코멘트 63)
    codes = (folder / "153_proposed_customs_confirm_codes.sql").read_text(encoding="utf-8")
    assert all(f"'{group}'" in codes for group in ("IMEX", "CFRM_LAW", "CFRM_AGNC", "CFRM_SRC_KIND", "JSONL", "OPEN_API"))
    assert not re.search(r"^\s*COMMIT\s*;", codes, re.M)
    old = {"objects": {"TCA_CSTM_CFRM": "TABLE", "TCA_CSTM_CFRM_CHK": "TABLE", "SEQ_TCA_CSTM_CFRM": "SEQUENCE", "SEQ_TCA_CSTM_CFRM_CHK": "SEQUENCE"},
           "old_main": True, "old_chk": True}
    assert len(loader.old_drops(old)) == 4                                                                    # 1차 구조면 4개 모두
    assert loader.old_drops({"objects": dict.fromkeys(loader.NEW_OBJECTS, "TABLE"), "old_main": False, "old_chk": False}) == []  # 2차 구조는 안 지움


def test_customs_confirm_collector_retries_dropped_connections(tmp_path, monkeypatch):
    import http.client
    collector = importlib.import_module("trade_compliance_assistant.tools.data_pipeline.collect_customs_confirm")
    monkeypatch.setattr(collector, "RETRY_WAITS", (0, 0, 0, 0))
    monkeypatch.setattr(collector, "CALL_GAP", 0)
    body = b"<response><header><resultCode>00</resultCode><resultMsg>OK</resultMsg></header><body><items/></body></response>"

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return body

    drops = iter([http.client.RemoteDisconnected("closed"), ConnectionResetError("reset")])
    def urlopen(request, timeout):
        error = next(drops, None)
        if error:
            raise error
        return Reply()
    monkeypatch.setattr(collector.urllib.request, "urlopen", urlopen)
    before = collector.SENT["requests"]
    assert collector.call("secret", {"hsSgn": "8519811000"})[0] == "00"                                        # 두 번 끊겨도 세 번째에 받음
    assert collector.SENT["requests"] - before == 3                                                           # 재시도도 요청 수에 셈

    monkeypatch.setattr(collector.urllib.request, "urlopen", lambda request, timeout: (_ for _ in ()).throw(http.client.RemoteDisconnected("closed")))
    with pytest.raises(RuntimeError, match="RemoteDisconnected") as caught:
        collector.call("secret", {"hsSgn": "8519811000"})
    assert "secret" not in str(caught.value)

    sink = collector.FileSink(tmp_path)
    monkeypatch.setattr(collector, "call", lambda key, params: (_ for _ in ()).throw(RuntimeError("접속 실패")))
    codes = [f"85198{index:05d}" for index in range(8)]
    collector.collect(sink, "key", "2", 100, codes)                                                           # 프로세스가 죽지 않고 멈춤
    manifest = collector.json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["not_ok"] == collector.STOP_AFTER_FAILS and manifest["runs"][-1]["left"] == 8             # 실패 번호는 기록만, 다음에 다시
    assert "연결 실패" in manifest["runs"][-1]["stop"]


def test_customs_confirm_collector_reads_by_prefix(tmp_path, monkeypatch):
    collector = importlib.import_module("trade_compliance_assistant.tools.data_pipeline.collect_customs_confirm")
    pages = {1: [{"hsSgn": "8519811000", "lworNm": "전파법"}, {"hsSgn": "8519812000", "lworNm": "전파법"}],
             2: [{"hsSgn": "8519812000", "lworNm": "전기용품안전관리법"}]}
    calls = []
    monkeypatch.setattr(collector, "call", lambda key, params: calls.append((params["hsSgn"], params["pageNo"])) or ("00", "", 3, pages[params["pageNo"]], ""))
    monkeypatch.setattr(collector, "CALL_GAP", 0)
    sink = collector.FileSink(tmp_path)
    collector.collect_prefix(sink, "key", "2", 10, ["8519811000", "8519812000", "8519813000"], 4, 2)
    assert calls == [("8519", 1), ("8519", 2)]                                                                # 앞자리 한 번에 페이지 두 장
    manifest = collector.json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert (manifest["checked_hs"], manifest["hs_with_items"], manifest["item_rows"]) == (3, 2, 3)            # 요건 없는 번호도 조회 기록


# ==============================================================
# (simple_project_graph, PC 로그 반영) 고른 답이 가리킨 호는 다음 차례 후보에서 빠지지 않는다, 고른 답만 더하면 앞 검색을 다시 쓴다,
# 사전심사 고정 안내는 검증에서 문제로 보지 않는다, 답변은 세율을 쓰지 않는다
# ==============================================================
OAT_QUESTION = {"id": "Q1", "question": "귀리를 압착한 뒤 별도로 가열·조리했나요?", "yes_fact": "압착 뒤 가열·조리했다",
                "no_fact": "압착 뒤 가열·조리하지 않았다", "yes_heading": "1904", "no_heading": "2106"}


@pytest.mark.parametrize("project", SCREENS)
def test_picked_answer_keeps_its_heading_for_the_next_turn(project):
    nav = module(project, "trade_rule_navigation_service")
    choices = nav.merged_choices({}, {}, [OAT_QUESTION], {"Q1": "아니요"})
    assert choices["fact_headings"] == {"압착 뒤 가열·조리하지 않았다": "2106"} and nav.lead_headings(choices) == ["2106"]
    changed = nav.merged_choices(choices, {}, [OAT_QUESTION], {"Q1": "예"})                                   # 같은 질문에 다시 답하면 앞 답의 호는 지움
    assert nav.lead_headings(changed) == ["1904"]
    assert nav.lead_headings(nav.without_choices(choices, {"압착 뒤 가열·조리하지 않았다"}, set(), set())) == []         # 사실을 빼면 호도 빠짐

    navigator = nav.RuleNavigator.__new__(nav.RuleNavigator)
    navigator.heading_names = lambda chapter: {"19": {"1904": "곡물을 팽창시키거나 볶아서 얻은 조제 식료품"},
                                               "21": {"2106": "따로 분류되지 않은 조제 식료품"}}.get(chapter, {})
    chapters = [nav.chapter_row("19", "", "kept"), nav.chapter_row("21", "", "kept")]
    step = nav.RuleStep(notes=[], headings=[nav.HeadingPick(heading="1904", component="오트밀", quote="", reason="")], questions=[])
    picked = navigator.pick_headings(chapters, step, ["2106"])
    assert [row["heading"] for row in picked] == ["2106", "1904"] and picked[0]["reason"] == "사용자가 고른 답이 가리킨 호입니다."
    excluded = [nav.chapter_row("19", "", "kept"), dict(nav.chapter_row("21", "", "kept"), status="excluded")]
    assert [row["heading"] for row in navigator.pick_headings(excluded, step, ["2106"])] == ["1904"]         # 주로 제외된 류의 호는 넣지 않음
    assert "사용자가 고른 답이 가리킨 호: 2106호" in nav.rule_path_text(
        {"chapters": [], "headings": [], "questions": [], "answered_facts": [], "lead_headings": ["2106"]})
    assert "[사용자가 고른 답이 가리킨 호]가 있으면" in nav.STEP_PROMPT


# PC 화면(2026-12-22): "주된 기능이 라디오 방송 수신인가요?"에 '아니요'만 답했는데 후보가 8521.90 하나로 끝났다.
# 아니요가 가리킨 8519(음성 기록·재생 기기) 쪽 후보는 다음 차례 규정 단계에 남고, 최종 후보에서 빠지면 화면이 알린다.
RADIO_QUESTION = {"id": "Q1", "question": "기기의 주된 기능은 라디오 방송을 수신해 듣는 것인가요?",
                  "yes_fact": "주된 기능이 라디오 방송 수신이다", "no_fact": "주된 기능이 라디오 방송 수신이 아니다",
                  "yes_heading": "8527", "no_heading": "8519"}


@pytest.mark.parametrize("project", SCREENS)
def test_radio_no_answer_keeps_the_sound_heading(project, tmp_path):
    nav = module(project, "trade_rule_navigation_service")
    choices = nav.merged_choices({}, {}, [RADIO_QUESTION], {"Q1": "아니요"})
    assert nav.lead_headings(choices) == ["8519"]
    navigator = nav.RuleNavigator.__new__(nav.RuleNavigator)
    navigator.heading_names = lambda chapter: {"85": {"8519": "음성 기록용이나 재생용 기기", "8521": "영상기록용이나 재생용 기기",
                                                      "8527": "라디오 방송용 수신기기"}}.get(chapter, {})
    step = nav.RuleStep(notes=[], headings=[nav.HeadingPick(heading="8521", component="휴대용 기기", quote="", reason="")], questions=[])
    picked = navigator.pick_headings([nav.chapter_row("85", "", "kept")], step, nav.lead_headings(choices))
    assert [row["heading"] for row in picked] == ["8519", "8521"]                                            # 모델이 8521 만 골라도 8519 를 남김

    view = importlib.import_module(f"{BASE}.{project}.view.result_view")
    result = {"rule_path": {"chapters": [], "headings": [{"heading": "8519", "name": "음성 기록용이나 재생용 기기", "chapter": "85"},
                                                         {"heading": "8521", "name": "영상기록용이나 재생용 기기", "chapter": "85"}],
                            "questions": [], "lead_headings": ["8519"]},
              "hs_candidates": [{"component": "휴대용 기기", "hs6": "852190", "name": "영상기록용이나 재생용 기기 > 기타"}]}
    assert view.missed_leads(result) == "음성 기록용이나 재생용 기기(제8519호)"                                        # 화면 알림 줄에 들어갈 이름(번호)


@pytest.mark.parametrize("project", SCREENS)
def test_navigate_puts_back_the_chapter_of_the_picked_answer(project, monkeypatch):
    nav = module(project, "trade_rule_navigation_service")
    navigator = nav.RuleNavigator.__new__(nav.RuleNavigator)
    navigator.calls = 0
    monkeypatch.setattr(navigator, "choose_chapters", lambda *args: ([nav.chapter_row("19", "", "kept")], ""), raising=False)
    seen = {}

    def ask_step(question, analysis, chapters, facts, leads=None, unknown=None):
        seen["chapters"], seen["leads"] = [row["chapter"] for row in chapters], leads
        return None
    monkeypatch.setattr(navigator, "ask_step", ask_step, raising=False)
    monkeypatch.setattr(navigator, "note_units", lambda chapter: [], raising=False)
    monkeypatch.setattr(navigator, "heading_names", lambda chapter: {}, raising=False)
    choices = nav.merged_choices({}, {}, [OAT_QUESTION], {"Q1": "아니요"})
    path = navigator.navigate("오트밀?", None, choices)
    assert seen == {"chapters": ["19", "21"], "leads": ["2106"]}                                             # 모델이 빠뜨린 21류를 다시 넣음
    assert path["lead_headings"] == []                                                                       # 호를 못 고른 실행(모델 응답 없음)은 남길 호가 없음


@pytest.mark.parametrize("project", PROJECTS)
def test_clicked_answers_reuse_search_even_if_model_renames_goods(project):
    workflow = module(project, "trade_workflow_service")
    old = {"question_kind": "goods", "hs_codes": [], "entry_numbers": [], "goods": "인스턴트 오트밀", "components": ["인스턴트 오트밀"]}
    new = old | {"goods": "압착 귀리 플레이크 조제품", "components": ["압착 귀리 플레이크", "설탕"]}
    reuse = {"signature": "s", "plan": {}, "analysis": old}
    assert workflow.reuse_blocker(reuse, "s", {}, new) == "물품이 바뀜"                                           # 입력창에 쓴 말이 있으면 그대로 엄격
    assert workflow.reuse_blocker(reuse, "s", {}, new, clicked_only=True) == ""                              # 화면에서 고른 답만 더함
    assert workflow.reuse_blocker(reuse, "s", {}, new | {"hs_codes": ["330499"]}, clicked_only=True) == "물품이 바뀜"


@pytest.mark.parametrize("project", PROJECTS)
def test_verifier_accepts_fixed_advance_ruling_and_answer_leaves_rates_out(project):
    verification = module(project, "trade_verification_service")
    answer = module(project, "trade_answer_service")
    for prompt in (verification.VERIFY_PROMPT, verification.CLAIM_PROMPT):
        assert "사전심사(관세법 제86조)" in prompt and "고정 안내" in prompt
        assert "같은 호(앞 4자리) 안의 세번" in prompt and "사실 주장이 아니므로" in prompt                              # 같은 호 안 세번 미선택·확인할 사실 안내는 문제 아님
    assert "답변에는 세율 이야기를 쓰지 마세요" in answer.RULE_ANSWER_RULE
    assert "사용자의 답을 무시하고 앞 후보를 그대로 단정하지 마세요" in answer.RULE_ANSWER_RULE


@pytest.mark.parametrize("project", SCREENS)
def test_missed_lead_heading_is_explained_on_screen(project):
    view = importlib.import_module(f"{BASE}.{project}.view.result_view")
    result = rated_result()
    result["rule_path"]["headings"] = [{"heading": "2106", "name": "따로 분류되지 않은 조제 식료품", "chapter": "21"}]
    result["rule_path"]["lead_headings"] = ["2106"]
    assert view.missed_leads(result) == "따로 분류되지 않은 조제 식료품(제2106호)"
    result["hs_candidates"].append({"component": "기", "hs6": "210690", "name": "기타", "basis": "", "reason": ""})
    assert view.missed_leads(result) == ""


# ==============================================================
# (simple_project) 6자리 하나로 좁혀졌는데 10자리가 여럿이면 10자리 보기 질문. 고르면 □□□□ 가 채워지고 세율은 그 번호 한 줄
# ==============================================================
def oatmeal_result() -> dict:
    rate = lambda code, kind, value: {"territory": "KOR", "hs6": "190420", "national_code": code, "national_name": "", "rate_kind": kind,
                                      "raw": "", "value": value, "form": "AD_VALOREM", "agreement": None, "rate_kind_name": "",
                                      "validity": "CONFIRMED", "valid_start": "20260101", "valid_end": "20261231", "source_as_of": None, "row": ""}
    case = {"id": "CASE:148", "kind": "case", "title": "", "text": "", "locator": None, "source": {},
            "decision": {"entry_no": 148, "item_name": "오트밀", "status": "유효", "published_on": "", "decided_codes": ["1904.20-9000"],
                         "goods": [], "decided_hs6": ["190420"], "review_state": None, "ref_no": "제2020-1호"}}
    return {"hs_candidates": [{"component": "전체", "hs6": "190420", "name": "곡물 플레이크 > 볶지 않은 곡물 플레이크", "basis": "", "reason": ""}],
            "national_codes": {"190420": [{"code": "1904201000", "name": "볶지 않은 곡물 플레이크를 주로 한 것"},
                                          {"code": "1904209000", "name": "기타"}]},
            "documents": [case, {"id": "TARIFF:KOR:190420", "kind": "tariff", "title": "", "text": "",
                                 "rates": [rate("1904201000", "A", "종가 45%"), rate("1904201000", "C", "종가 45%"),
                                           rate("1904209000", "A", "종가 5.4%"), rate("1904209000", "C", "종가 5.4%")]}],
            "reference": {"evaluated_date": "20261218"}}


def test_ten_digit_question_lists_every_code_and_fills_the_blank():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    result = oatmeal_result()
    assert view.single_six(result) == "190420"
    options = view.national_options(result, "190420")
    assert list(options) == ["1904209000", "1904201000", view.NATIONAL_UNKNOWN]                                # 고시가 정한 번호는 '기타'여도 맨 앞 (2026-12-23 사용자 결정)
    assert options["1904209000"] == "기타 (다른 번호의 조건에 해당하지 않는 것) → 1904.20-9000 쪽 · 기본세율 5.4% [관세청 품목분류 고시]"
    assert options["1904201000"] == "볶지 않은 곡물 플레이크를 주로 한 것 → 1904.20-1000 쪽 · 기본세율 45% [관세율표]"
    assert view.national_label(options["1904209000"]).endswith("→ :blue[**1904.20-9000**] 쪽 · 기본세율 5.4% :green[**\\[관세청 품목분류 고시\\]**]")
    assert view.notice_national(result, "190420")[0] == "1904209000"
    assert view.six_label(result, "190420") == "1904.20-□□□□ · 세번 2개"
    assert view.conclusion_rate_line(result).split("\n")[1].endswith("10자리 번호마다 달라요")

    picked = result | {"national_picks": {"190420": "1904201000"}}                                            # 1904.20-1000 을 고름
    assert view.six_label(picked, "190420") == "1904.20-1000"
    assert view.plain_rate(view.korean_rates(picked, "190420"), "A") == "45%"
    assert view.conclusion_rate_line(picked) == ("관세율(한국 수입 기준, 조회일 2026-12-18)\n"
                                                 "- 볶지 않은 곡물 플레이크(1904.20-1000): 기본세율 45% · WTO협정세율 45%")
    assert view.ten_digit_names(picked, "190420") == ""
    unknown = result | {"national_picks": {"190420": view.NATIONAL_UNKNOWN}}                                  # 잘 모르겠음이면 빈칸 그대로
    assert view.six_label(unknown, "190420") == "1904.20-□□□□ · 세번 2개"
    assert view.single_six(result | {"hs_candidates": result["hs_candidates"] * 2}) == "190420"
    assert view.single_six(result | {"national_codes": {"190420": result["national_codes"]["190420"][:1]}}) == ""


def test_ten_digit_question_on_screen_changes_the_rate_line(tmp_path):
    result = oatmeal_result()
    result |= {"status": "ANSWERED", "answer": "후보는 곡물 플레이크(1904.20)입니다. [고시 연번 148]", "seconds": 1.0, "steps": [],
               "problems": [], "gaps": [], "notices": [], "restrictions": [], "choices": {}, "rule_path": None}
    app = result_app(tmp_path, result, "simple_project")
    assert not app.exception
    radio = next(item for item in app.radio if "아래 10자리 2개 중 어느 쪽인가요?" in item.label)
    assert radio.value is None and len(radio.options) == 3
    radio.set_value("1904201000").run()
    assert not app.exception
    shown = " ".join(block.value for block in app.markdown) + " ".join(block.body for block in app.info)
    assert "1904.20-1000: 기본세율" not in shown and "볶지 않은 곡물 플레이크(1904.20-1000): 기본세율 45%" in shown
    assert any("1904.20-1000으로 골랐어요" in block.value for block in app.caption)
    assert any("좁힌 번호: 1904.20-1000" in block.value for block in app.markdown)                                 # 마무리 카드 (질문이 없는 결과)


def test_blank_last_four_shows_codes_on_hover():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    codes = oatmeal_result()["national_codes"]
    line, changed = view.hover_blanks("1차: 볶지 않은 곡물 플레이크(1904.20-□□□□ · 세번 2개) 후보 <b>", codes)
    assert changed and '<span title="1904.20-1000 볶지 않은 곡물 플레이크를 주로 한 것&#10;1904.20-9000 기타"' in line
    assert line.endswith("후보 &lt;b&gt;")                                                                           # 나머지 꺾쇠는 글자로
    assert view.hover_blanks("8482.10 후보", codes) == ("8482.10 후보", False)                                        # 빈칸이 없으면 그대로
    assert view.hover_blanks("(8482.10-□□□□ · 세번 3개)", codes) == ("(8482.10-□□□□ · 세번 3개)", False)              # 목록을 모르면 그대로
    tree, _ = view.hover_blanks("질문  \n├ ● **예 → 플레이크(1904.20-□□□□ · 세번 2개) 쪽 후보**  \n:gray[└ ○ 플레이크(1904.20-□□□□ · 세번 2개)]", codes)
    assert tree.count("<span") == 1                                                                                   # 회색 줄에는 넣지 않음


def test_chapter_question_shows_the_same_notice_tag_as_fact_questions():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    path = {"headings": [{"heading": "1904", "chapter": "19", "name": "곡물 조제품"}, {"heading": "1901", "chapter": "19", "name": "맥아 추출물"}]}
    targets = {"1904": "볶지 않은 곡물 플레이크(1904.20-□□□□ · 세번 2개)", "1901": "맥아 추출물(제1901호)"}
    assert view.chapter_targets("19", path, targets, {"1904"}) == (
        " → 볶지 않은 곡물 플레이크(1904.20-□□□□ · 세번 2개) · 맥아 추출물(제1901호) 쪽 후보 [관세청 품목분류 고시]")
    one = {"headings": path["headings"][:1]}
    lead = view.chapter_targets("19", one, targets, {"1904"})
    assert view.lead_label(f"예{lead}").endswith(":green[**\\[관세청 품목분류 고시\\]**]")                             # 사실 질문 보기와 같은 초록 표시
    assert view.chapter_targets("19", one, targets) == " → 볶지 않은 곡물 플레이크(1904.20-□□□□ · 세번 2개) 쪽 후보 [관세율표]"
    assert view.lead_label(f"예{view.chapter_targets('19', one, targets)}").endswith(":gray[**\\[관세율표\\]**]")


def test_ten_digit_box_waits_for_open_questions_then_final_card(tmp_path):
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    result = oatmeal_result()
    result["hs_candidates"][0] |= {"grade": "B", "entries": [148]}
    result["requirements"] = {"190420": {"checked": 2, "total": 2, "items": [{"hs_cd": "1904201000", "law_nm": "식품위생법", "agency_nm": "식약처"}]}}
    assert view.final_lines(result) == []                                                                     # 10자리를 아직 안 고름
    picked = result | {"national_picks": {"190420": "1904209000"}}
    assert view.final_lines(picked) == [
        "✓ **좁힌 번호: 1904.20-9000 기타**", "근거: :green[**\\[관세청 품목분류 고시\\]**] 연번 148 · 비슷한 물품",
        "세율(한국 수입 기준): 기본세율 5.4% · WTO협정세율 5.4%", "수입 요건: 없음 (DB 기준, 세관장 확인 대상이 아님)", f"다음 단계: {view.FINAL_NEXT}"]
    other = result | {"national_picks": {"190420": "1904201000"}}
    assert view.final_lines(other)[3] == "수입 요건: 1개 · 식품위생법(식약처)"                                       # 고른 10자리의 요건 줄만
    single = result | {"national_codes": {"190420": result["national_codes"]["190420"][:1]}}                    # 세번이 하나면 바로 카드
    assert view.final_lines(single)[0] == "✓ **좁힌 번호: 1904.20-1000 볶지 않은 곡물 플레이크를 주로 한 것**"

    path = {"chapters": [], "headings": [{"heading": "1904", "chapter": "19", "name": "곡물 조제품"}, {"heading": "1901", "chapter": "19", "name": "맥아 추출물"}],
            "questions": [{"id": "q1", "question": "인스턴트 제품인가요?", "yes_heading": "1904", "no_heading": "1901"}],
            "notes_used": [], "answered_facts": [], "rejected_chapters": [], "fallback": "", "llm_calls": 0}
    waiting = picked | {"status": "ANSWERED", "answer": "후보는 1904.20입니다.", "seconds": 1.0, "steps": [], "problems": [], "gaps": [],
                        "notices": [], "restrictions": [], "choices": {}, "rule_path": path, "badge": "B", "branch_points": []}
    app = result_app(tmp_path, waiting | {"national_picks": {}}, "simple_project")
    assert not app.exception
    assert not any("아래 10자리" in item.label for item in app.radio)                                             # 남은 질문이 있으면 10자리 상자는 닫힘
    assert any("아래 질문에 먼저 답하면 10자리를 고를 수 있어요" in item.value for item in app.caption)
    assert view.final_lines(waiting) == []                                                                     # 질문이 남으면 카드도 없음


def test_question_tips_list_candidate_numbers_and_ten_digit_codes():
    view = importlib.import_module(f"{BASE}.simple_project.view.result_view")
    result = oatmeal_result() | {"code_names": {"210690": "따로 분류되지 않은 조제 식료품"}}
    result["national_codes"]["210690"] = [{"code": f"21069090{n:02d}", "name": f"조제품 {n}"} for n in range(20)]
    path = {"headings": [{"heading": "1904", "chapter": "19", "name": "곡물 조제품"}, {"heading": "2106", "chapter": "21", "name": "조제 식료품"}]}
    tip = view.chapter_tip(result, path, {"19": "제19류 「곡물 조제품」", "21": "제21류 「각종 조제 식료품」"})
    first, second = tip.split("  \n\n")
    assert first.startswith("제19류 「곡물 조제품」  \n제1904호 곡물 조제품 → 볶지 않은 곡물 플레이크(1904.20-□□□□ · 세번 2개)  \n1904.20 아래 10자리 2개")
    assert "- 1904.20-9000 기타" in first
    assert second.startswith("제21류 「각종 조제 식료품」  \n제2106호 조제 식료품 → 따로 분류되지 않은 조제 식료품(2106.90-□□□□ · 세번 20개)")
    assert "- 2106.90-9007 조제품 7" in second and "- 2106.90-9008" not in second and second.endswith("- 외 12개")   # 8개까지 + 외 N개
    assert view.question_tip(result, path, ["1904"]).startswith("제1904호 곡물 조제품 → 볶지 않은 곡물 플레이크(1904.20-□□□□ · 세번 2개)")


def test_question_whose_answers_lead_to_the_same_heading_is_dropped():
    nav = importlib.import_module(f"{BASE}.simple_project.service.trade_rule_navigation_service")
    from types import SimpleNamespace as Item
    step = Item(questions=[Item(question="즉석식품인가요?", yes_fact="즉석식품이다", no_fact="즉석식품이 아니다", yes_heading="1904", no_heading="1904", axis=""),
                           Item(question="인스턴트인가요?", yes_fact="인스턴트다", no_fact="인스턴트가 아니다", yes_heading="1904", no_heading="1901", axis="")])
    navigator = nav.RuleNavigator.__new__(nav.RuleNavigator)
    found = navigator.pick_questions(step, [{"heading": "1904"}, {"heading": "1901"}])
    assert [row["question"] for row in found] == ["인스턴트인가요?"] and found[0]["id"] == "Q1"


# ==============================================================
# (2026-12-22 사용자 시험 M04: 자동차 루프 고정용 알루미늄 사다리) 아래 다섯 가지 회귀 시험
#   ① 류를 가른 답을 한 뒤 같은 류를 다시 묻지 않음  ② 앞 답과 다른 답은 이번 답을 따르고 알림
#   ③ 호 안의 6자리를 묻고 고른 6자리를 후보에 반영  ④ 10자리는 HSK 표(national_codes)에 있는 번호만 카드에
#   ⑤ 검증이 막히면 ✓ 마무리 카드 대신 주의 칸
# ==============================================================
LADDER_Q = {"id": "Q1", "question": "이 사다리는 제8701호부터 제8705호까지의 자동차에 전용되나요?",
            "yes_fact": "자동차 전용으로 설계됐다", "no_fact": "자동차 전용이 아니다", "yes_heading": "8708", "no_heading": "7616"}
LADDER_HEADINGS = [{"hs_code": code, "name_ko": name, "name_en": "", "heading_name_ko": heading, "edition_label": "HSK 2026",
                    "edition_end_date": None}
                   for code, name, heading in (("870829", "기타", "부분품과 부속품"), ("870899", "기타", "부분품과 부속품"),
                                               ("761699", "기타", "알루미늄으로 만든 그 밖의 제품"))]
LADDER_SIXES = {"8708": [{"code": "870829", "name": "기타", "group": "차체(운전실을 포함한다)의 그 밖의 부분품과 부속품"},
                         {"code": "870899", "name": "기타", "group": "그 밖의 부분품과 부속품"},
                         {"code": "870810", "name": "완충기와 그 부분품", "group": ""}]}


@pytest.mark.parametrize("package", PACKAGES)
def test_m04_answered_chapter_is_not_asked_again(package, monkeypatch):
    nav = module(package, "trade_rule_navigation_service")
    choices = nav.merged_choices({}, {}, [LADDER_Q], {"Q1": "예"})
    assert choices["fact_against"] == {"자동차 전용으로 설계됐다": "7616"}                                       # 두 답이 다른 류로 가면 반대쪽 호를 기억
    assert nav.answered_chapters(choices) == ({"87"}, {"76"})                                                  # 87 정해짐 · 76 빠짐
    fake = FakeModel(package, ChapterSelection=[{"chapters": [{"chapter": "87"}, {"chapter": "76"}]}],
                     RuleStep=[{"notes": [], "headings": [{"heading": "8708", "component": "사다리", "reason": "", "quote": ""},
                                                          {"heading": "7616", "component": "사다리", "reason": "", "quote": ""}],
                                "questions": []}])
    monkeypatch.setattr(nav, "ask_structured", fake)
    navigator = nav.RuleNavigator(object(), LADDER_HEADINGS, [], lambda query: [])
    question = nav.question_with_facts("자동차 루프 알루미늄 사다리 코드", choices)
    path = navigator.navigate(question, analysis(package, goods="알루미늄 사다리", components=["알루미늄 사다리"]), choices)
    assert "76" not in {row["chapter"] for row in path["chapters"]}                                            # 빠진 류는 류 고르기에서 뺌
    assert [row["heading"] for row in path["headings"]] == ["8708"]                                            # 모델이 7616 을 다시 골라도 남지 않음
    assert {"76", "87"} <= set(path["settled_chapters"]) and nav.chapter_checks(path) == []                    # "어느 류에 더 가까운가요?"를 다시 묻지 않음
    assert "76" not in fake.calls[0][1].split("[류 목록]")[1].split("\n\n")[0].split(":")[0::2]                   # 류 목록에도 76 없음


@pytest.mark.parametrize("package", PACKAGES)
def test_m04_contradicting_answer_is_followed_and_flagged(package):
    nav = module(package, "trade_rule_navigation_service")
    first = nav.merged_choices({}, {}, [LADDER_Q], {"Q1": "예"})
    second = nav.merged_choices(first, {"76": "예"}, [], {})                                                    # 앞 답(87 쪽)과 다르게 76 을 고름
    assert second["facts"] == [] and second["confirmed_chapters"] == ["76"]                                    # 앞 사실을 지우고 이번 답을 따름
    assert "fact_headings" not in second and "fact_against" not in second
    assert second["turn_changes"] == ["앞에서 고른 「자동차 전용으로 설계됐다」 답이 이번 답(제76류 맞음)과 달라서 이번 답을 따랐어요."]
    third = nav.merged_choices(second, {}, [LADDER_Q], {"Q1": "예"})                                            # 다시 87 쪽 사실을 고름
    assert third["confirmed_chapters"] == [] and third["facts"] == ["자동차 전용으로 설계됐다"]
    assert third["turn_changes"] == ["앞에서 제76류가 맞다고 고른 답이 이번 답(「자동차 전용으로 설계됐다」)과 달라서 이번 답을 따랐어요."]
    same = nav.merged_choices(first, {"87": "예"}, [], {})                                                      # 같은 쪽이면 안내 없음
    assert "turn_changes" not in same and same["facts"] == ["자동차 전용으로 설계됐다"]


@pytest.mark.parametrize("package", SCREENS)
def test_m04_contradiction_note_is_shown_on_screen(package, tmp_path):
    result = oatmeal_result() | {"status": "ANSWERED", "answer": "후보는 1904.20입니다.", "seconds": 1.0, "steps": [], "problems": [],
                                 "gaps": [], "notices": [], "restrictions": [], "rule_path": None,
                                 "choices": {"facts": [], "confirmed_chapters": ["76"], "rejected_chapters": [],
                                             "turn_changes": ["앞에서 고른 「자동차 전용」 답이 이번 답(제76류 맞음)과 달라서 이번 답을 따랐어요."]}}
    app = result_app(tmp_path, result, package)
    assert not app.exception
    assert app.warning[0].value.startswith("앞에서 고른 「자동차 전용」 답이")                                          # 맨 위에 노란 안내


def ladder_result(**more) -> dict:
    path = {"chapters": [{"chapter": "87", "name": "차량", "reason": "", "status": "kept", "note_quote": ""}],
            "headings": [{"heading": "8708", "chapter": "87", "name": "부분품과 부속품", "component": "", "reason": "", "quote": "",
                          "quote_found": False}],
            "questions": [], "notes_used": [], "answered_facts": ["자동차 전용으로 설계됐다"], "rejected_chapters": [],
            "settled_chapters": ["76", "87"], "fallback": "", "llm_calls": 0}
    return {"status": "ANSWERED", "answer": "후보는 8708.29 입니다.", "seconds": 1.0, "steps": [], "problems": [], "gaps": [],
            "notices": [], "restrictions": [], "documents": [], "rule_path": path, "badge": "C", "branch_points": [],
            "hs_candidates": [{"component": "사다리", "hs6": "870829", "name": "부분품과 부속품 > 기타", "basis": "", "reason": "", "grade": "C"}],
            "national_codes": {"870829": [{"code": "8708290000", "name": "기타"}]}, "heading_sixes": LADDER_SIXES,
            "choices": {"facts": ["자동차 전용으로 설계됐다"], "confirmed_chapters": [], "rejected_chapters": []},
            "reference": {"evaluated_date": "20261222"}} | more


@pytest.mark.parametrize("package", SCREENS)
def test_m04_six_digit_question_is_asked_before_the_final_card(package, tmp_path):
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    result = ladder_result()
    assert view.six_heading(result) == "8708" and view.choice_form_open(result)                                # 호 안의 6자리를 아직 안 물음
    assert view.final_lines(result) == []                                                                      # 6자리 질문이 남으면 마무리 카드 없음
    options = view.six_options(result, "8708")
    assert options["870829"] == "차체(운전실을 포함한다)의 그 밖의 부분품과 부속품 중 기타(8708.29) [관세율표]"           # "기타"는 묶음 이름과 함께
    assert options["870810"] == "완충기와 그 부분품(8708.10) [관세율표]" and list(options)[-1] == view.SIX_UNKNOWN
    assert view.six_option_label(options["870899"]).startswith(":blue[**그 밖의 부분품과 부속품 중 기타(8708.99)**]")
    picked = view.six_choices(result["choices"], "8708", "870899", options["870899"])
    assert picked["six_picks"] == {"8708": "870899"}
    assert picked["turn_facts"] == ["이 물품은 제8708호 안에서 「그 밖의 부분품과 부속품 중 기타」(8708.99)에 해당한다"]
    assert view.six_heading(result | {"choices": picked}) == ""                                                # 한 번 답하면 다시 묻지 않음
    unknown = view.six_choices(result["choices"], "8708", view.SIX_UNKNOWN, view.UNKNOWN_LEAD)
    assert unknown["six_picks"] == {"8708": ""} and unknown["turn_unknowns"] and unknown["facts"] == ["자동차 전용으로 설계됐다"]
    assert view.six_heading(result | {"hs_candidates": [result["hs_candidates"][0] | {"grade": "A"}]}) == ""    # 같은 물품 고시가 정했으면 묻지 않음
    app = result_app(tmp_path, result, package)
    assert not app.exception
    radio = next(item for item in app.radio if "제8708호 안에서 어느 것에 더 가까운가요?" in item.label)
    assert len(radio.options) == 4 and radio.value is None
    assert not any("좁힌 번호:" in block.value for block in app.markdown)


@pytest.mark.parametrize("package", SCREENS)
def test_m04_picked_six_replaces_the_model_six(package):
    search = module(package, "trade_search_service")
    names = {row["hs_code"]: row for row in LADDER_HEADINGS}
    rows = [{"component": "사다리", "hs6": "870829", "name": "x", "basis": "", "reason": "", "entries": []},
            {"component": "고정쇠", "hs6": "761699", "name": "y", "basis": "", "reason": "", "entries": []}]
    picked = search.pick_sixes(rows, {"8708": "870899"}, names)
    assert [row["hs6"] for row in picked] == ["870899", "761699"]                                              # 같은 자리에 고른 6자리
    assert picked[0]["name"] == "부분품과 부속품 > 기타" and picked[0]["component"] == "사다리"
    assert search.pick_sixes(rows, {"8708": ""}, names) == rows                                                # 모름이면 그대로
    assert search.pick_sixes(rows, {"8708": "870829"}, names) == rows                                          # 모델과 같으면 그대로


@pytest.mark.parametrize("package", SCREENS)
def test_m04_final_card_uses_only_codes_in_the_hsk_table_and_says_when_rates_were_not_asked(package):
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    result = ladder_result(choices={"facts": [], "confirmed_chapters": [], "rejected_chapters": [], "six_picks": {"8708": "870829"}})
    lines = view.final_lines(result)
    assert lines[0] == "✓ **좁힌 번호: 8708.29-0000 기타**"                                                     # HSK 2026 표에 있는 10자리 (세번 하나)
    assert lines[2] == f"세율: {view.RATE_NOT_ASKED}"                                                           # 세율을 안 물어 조회하지 않았음
    missing = result | {"national_codes": {"870829": []}}                                                      # 표에서 못 찾은 6자리
    assert view.final_lines(missing) == [] and view.six_label(missing, "870829") == "8708.29"                 # 10자리를 지어내지 않고 6자리 표기
    queried = result | {"documents": [{"id": "TARIFF:KOR:999999", "kind": "tariff", "rates": []}]}
    assert view.final_lines(queried)[2] == "세율: 이 번호의 세율 자료 없음"                                     # 조회했는데 이 번호가 없으면 확인 필요


@pytest.mark.parametrize("package", SCREENS)
def test_m04_blocked_verification_shows_a_warning_instead_of_the_final_card(package, tmp_path):
    view = importlib.import_module(f"{BASE}.{package}.view.result_view")
    result = ladder_result(badge="보류", choices={"facts": [], "confirmed_chapters": [], "rejected_chapters": [], "six_picks": {"8708": "870829"}})
    assert view.final_lines(result) == [] and view.final_code(result, ignore_hold=True)                        # 번호는 좁혀졌지만 카드는 안 띄움
    assert view.final_lines(result | {"badge": "C"})                                                            # 검증이 끝났으면 카드
    app = result_app(tmp_path, result, package)
    assert not app.exception
    assert not any("좁힌 번호:" in block.value for block in app.markdown)
    assert any(block.value == view.HELD_NOTE for block in app.warning)


@pytest.mark.parametrize("package", SCREENS)
def test_golden_examples_show_their_source_under_the_selector(package):
    golden = importlib.import_module(f"{BASE}.{package}.view.golden_example_view")
    assert golden.GOLDEN_SOURCE.startswith("예시 질문은 영국 HMRC 사전 품목분류 결정(Advance Tariff Rulings, ATaR)")
    assert f"[Open Government Licence v3.0]({golden.OGL_URL})" in golden.GOLDEN_SOURCE
    assert golden.golden_row(golden.golden_rows()[0]["첫질문"])["출처_ATaR"]                                         # 문항마다 영국 결정 번호
