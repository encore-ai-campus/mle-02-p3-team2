"""simple_project Multi-Agent 실행 흐름 검증. 실제 Oracle(읽기 전용) + 모의 LLM·Guardrails 판정.

TRADE_TCA_INTEGRATION=1 일 때만 실행한다. 유료 API 는 부르지 않는다.
모의 응답이므로 확인하는 것은 경로·State·정책·검사 규칙이며, 실제 모델의 답변 품질은 아니다.
"""

import os
from pathlib import Path

import pytest
from simple_project_mocks import DOC_ID

from trade_compliance_assistant.simple_project import trade_supervisor_service as supervisor
from trade_compliance_assistant.simple_project import (trade_controller, trade_search_service,
                                                                          trade_workflow_service)
from trade_compliance_assistant.simple_project.trade_controller import answer_trade_question
from trade_compliance_assistant.simple_project.trade_planner_service import make_plan
from trade_compliance_assistant.simple_project.question_analysis_service import QuestionAnalysis
from trade_compliance_assistant.simple_project.trade_repository import (TradeRepository,
                                                                                          numbered_goods)
from trade_compliance_assistant.simple_project.trade_search_service import mentions
from trade_compliance_assistant.simple_project.trade_workflow_service import confirm_targets
from trade_compliance_assistant.simple_project.trade_verification_service import (
    check_compared_codes, check_dates, check_required, check_tariff_documents, check_written_codes, policy_violations)

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project")
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")

GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱",
         "topics": ["classification"]}
KOREA = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}
VIETNAM = {"goods": "화장품", "components": ["화장품"], "hs_codes": ["330499"], "importers": ["VNM"],
           "search_query": "기초 화장품", "topics": ["tariff"]}
CONCEPT = {"goods": "여러 물건", "components": ["한 상자에 담은 여러 물건"], "search_query": "소매용 세트 본질적 특성 통칙",
           "topics": ["classification", "rule"], "question_kind": "concept"}
COMPARE = {"goods": "아동용 손가방", "components": ["손가방"], "search_query": "어린이 손가방 재질",
           "compare_targets": ["방직용 섬유로 만든 손가방", "실리콘으로 만든 손가방"], "topics": ["classification"]}
MIXED = {"goods": "화장품", "components": ["화장품"], "importers": ["KOR"], "search_query": "기초 화장품",
         "topics": ["classification", "tariff"]}


def agents(result: dict) -> list[str]:
    return [item["agent"] for item in result["agent_log"]]


def ask(mock_llm, question: str, analysis: dict, **options) -> dict:
    mock_llm.analysis = analysis
    return answer_trade_question(question, **options)


# ==============================================================
# DB 없이 확인: 계획·배정·검사 규칙
# ==============================================================
def test_plan_keeps_classification_guidance_for_restricted_tariffs():
    analysis = QuestionAnalysis(**VIETNAM)
    assert make_plan("관세율은?", analysis, restricted=True)["search"] is True
    korea = make_plan("관세율은?", QuestionAnalysis(**KOREA), restricted=False)
    assert (korea["search"], korea["data"], korea["hs_selection"]) == (False, True, False)


def test_plan_searches_each_component_of_a_comparison_question():
    analysis = QuestionAnalysis(components=["플라스틱 용기", "유리 용기"], search_query="용기")
    assert make_plan("두 용기의 분류를 비교해 줘", analysis, False)["queries"] == ["용기", "플라스틱 용기", "유리 용기"]
    assert make_plan("두 용기를 담는 세트의 분류는?", analysis, False)["queries"] == ["용기"]


def test_supervisor_stops_at_the_step_limit():
    update = supervisor.decide({"supervisor_steps": supervisor.MAX_SUPERVISOR_STEPS, "search_only": False})
    assert (update["next_agent"], update["status"], update["withheld_reason"]) == ("finish", "WITHHELD", "step_limit")


def test_code_checks_for_policy_dates_and_required_codes():
    restricted = [{"territory": "VNM"}]
    assert policy_violations("베트남 관세율은 20% 입니다.", [], restricted)
    assert policy_violations("[TARIFF:VNM:330499]", [], restricted)
    assert policy_violations("면 100% 제품이며 관세율은 사용하지 않습니다.", [], restricted) == []
    assert check_dates("2030-01-01 까지 유효합니다.", "유효 2026-01-01 ~ 2026-12-31")
    assert check_dates("2026-12-31 까지", "유효 2026-01-01 ~ 2026-12-31") == []
    candidates = [{"component": "유리병", "hs6": "701090"}, {"component": "플라스틱병", "hs6": "392330"}]
    assert check_required("7010.90 입니다.", candidates) == ["답변에 HS 번호가 빠졌습니다: 플라스틱병"]
    assert check_required("7010.90 과 3923.30", candidates) == []


def test_every_declared_agent_state_exists_in_the_graph_state():
    keys = set(trade_workflow_service.TradeState.__annotations__)     # 없는 항목은 LangGraph 가 버린다

    for name, (reads, writes) in trade_workflow_service.AGENT_STATE.items():
        assert set(reads) | set(writes) <= keys, name


def test_tariff_result_check_rejects_rows_outside_the_request():
    rate = {"national_code": "3304991000", "rate_kind": "A", "valid_start": "20260101", "valid_end": "20261231"}
    doc = {"id": "TARIFF:KOR:330499", "kind": "tariff", "rates": [rate]}
    analysis = {"hs_codes": ["330499"], "importers": ["KOR"]}
    assert check_tariff_documents([doc], analysis, [], "20261216") == []
    assert check_tariff_documents([doc], analysis | {"importers": ["VNM"]}, [], "20261216")
    assert check_tariff_documents([doc], analysis | {"hs_codes": ["871500"]}, [], "20261216")
    assert check_tariff_documents([doc], analysis, [], "20270101")


def test_compared_codes_are_required_only_when_a_decision_splits_them():
    case = {"id": "CASE:1", "kind": "case", "decision": {"decided_codes": ["7013.99-1000", "7013.99-9000"]}}
    candidates = [{"component": "유리컵", "hs6": "701399"}]
    evidence = {"유리컵": ["CASE:1"], "종이컵": ["CASE:1"]}
    assert check_compared_codes("7013.99 로 같습니다.", [case], candidates, evidence)
    assert check_compared_codes("7013.99-1000 과 7013.99-9000 입니다.", [case], candidates, evidence) == []
    assert check_compared_codes("7013.99 입니다.", [case], candidates, {}) == []
    single = case | {"decision": {"decided_codes": ["7013.99-1000"]}}
    assert check_compared_codes("7013.99 입니다.", [single], candidates, evidence) == []
    assert check_written_codes("7013.99-5555 입니다.", "7013.99-1000")


def test_target_evidence_needs_both_the_selection_and_a_matching_code():
    cases = [{"id": "CASE:1", "decision": {"entry_no": 1, "decided_hs6": ["701399"]}},
             {"id": "CASE:2", "decision": {"entry_no": 2, "decided_hs6": ["940360"]}}]
    candidates = [{"component": "유리 컵", "hs6": "701399", "entries": [1, 2]},
                  {"component": "종이 컵", "hs6": "482369", "entries": [1]}]
    assert confirm_targets(["유리 컵", "종이 컵"], candidates, cases) == {"유리 컵": ["CASE:1"], "종이 컵": []}
    assert mentions({"text": "방직용 섬유 제 손 가 방"}, "손가방") and not mentions({"text": "짐볼"}, "손가방")


NOTICE = """ㅇ 품명및종전공문
ㅇ 변경후HS 품목번호: {codes}
ㅇ 변경사유
(적용일) 안내
번호
품
명
종전공문
1
Glass
cup; A1
품목분류4과-2601
(2021.03.30.)
2
종이컵; B2
품목분류1과-1736
(2018.06.01.)
"""


def test_numbered_goods_pairs_only_an_unambiguous_notice():
    codes = ["7013.99-0000", "4823.69-0000"]
    body = NOTICE.format(codes="①제7013.99-0000호②제4823.69-0000호")
    assert [(g["mark"], g["item"], g["hs_code"]) for g in numbered_goods(body, codes)] == [
        ("①", "Glass cup; A1", codes[0]), ("②", "종이컵; B2", codes[1])]
    labelled = "ㅇ 변경후HS 품목번호: ① 유리컵: 제7013.99-0000호\n② 종이컵: 제4823.69-0000호\nㅇ 변경사유"
    assert [g["item"] for g in numbered_goods(labelled, codes)] == ["유리컵", "종이컵"]
    assert not numbered_goods(body, codes[:1])                             # DB 추출 번호와 다르다
    assert not numbered_goods(NOTICE.format(codes="①～③ 제7013.99-0000호"), codes[:1])   # 품명 2건, 번호 3건
    assert not numbered_goods(NOTICE.format(codes="①제7013.99-0000호 뚜껑 제4823.69-0000호"), codes)
    assert not numbered_goods(body.replace("종이컵; B2", "① 종이컵"), codes)
    assert not numbered_goods(body.replace("품목분류1과-1736", "기타"), codes)
    assert not numbered_goods(body.replace("종이컵; B2", "Glass cup; A1"), codes)     # 같은 품명, 다른 번호


def test_structured_pairs_reach_answer_and_verification_together_with_the_source():
    repository = TradeRepository()
    policy = repository.load_policy()
    document = repository.decision_documents(policy, repository.decision_ids_by_entry(policy, [549]))[0]
    repository.close()
    assert [g["hs_code"] for g in document["decision"]["goods"]] == ["4202.92-2000", "4202.92-1090"]
    assert "Handbag" in document["decision"]["goods"][0]["item"] and "실리콘" in document["decision"]["goods"][1]["item"]
    text = document["text"]
    assert text.index("[품목별 변경 후 번호") < text.index("[고시 원문]") and document["source"]


def test_missing_target_evidence_searches_again_instead_of_answering():
    state = {"search_only": False, "analysis": {"in_scope": True}, "plan": {"search": True, "data": True},
             "evidence": [{"id": "CASE:1"}], "tariffs": [], "target_evidence": {"가": ["CASE:1"], "나": []}}
    update = supervisor.decide(state)
    assert (update["next_agent"], update["recovery"], update["evidence"]) == ("planner", "research", None)
    assert supervisor.decide(state | {"recovery_count": 1})["next_agent"] == "answer_agent"


def test_no_other_trade_package_is_imported():
    for path in PACKAGE.glob("*.py"):
        text = path.read_text(encoding="utf-8")

        for other in ("simple.", "simple_graph", "simple_project_graph"):
            assert f"trade_compliance_assistant.{other}" not in text, (path.name, other)


# ==============================================================
# 질문 유형별 실행 경로
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("question", "analysis", "path"), [
    ("립스틱은 어떤 HS 코드인가요?", GOODS,
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"]),
    ("330499 를 한국으로 수입하면 관세율은?", KOREA, ["planner", "data_agent", "answer_agent", "verification_agent"]),
    ("여러 물건을 한 상자에 담으면 하나로 신고하나요?", CONCEPT,
     ["planner", "retrieval_agent", "answer_agent", "verification_agent"]),
    ("330499 화장품을 베트남에 수출할 때 관세율과 분류는?", VIETNAM,
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"]),
    ("화장품의 HS 코드와 한국 수입 관세율은?", MIXED,
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"]),
])
def test_each_question_type_takes_its_own_path(mock_llm, question, analysis, path):
    result = ask(mock_llm, question, analysis)
    assert result["status"] == "ANSWERED", (result.get("withheld_reason"), result["verification"])
    assert agents(result) == path
    assert result["steps"] == ["input_guard", *path, "output_guard"]
    assert result["notices"] and result["llm_usage"]["calls"] == sum(
        name not in ("embedding",) and not name.startswith("guard:") for name in mock_llm.calls)


@needs_oracle
def test_verification_uses_the_same_evidence_as_the_answer(mock_llm):
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    answered, verified = mock_llm.prompts["answer"][0], mock_llm.prompts["Verdict"][0]
    assert verified.startswith(answered)
    assert result["hs_candidates"] and "[HS 후보]" in answered


@needs_oracle
def test_restricted_foreign_tariff_still_gets_classification_guidance(mock_llm):
    result = ask(mock_llm, "330499 화장품을 베트남에 수출할 때 관세율은?", VIETNAM)
    assert result["status"] == "ANSWERED"
    assert [item["territory"] for item in result["restrictions"]] == ["VNM"]
    assert all(doc["kind"] in ("case", "rule") for doc in result["documents"]) and result["documents"]
    assert "330499" in result["code_names"]
    assert "TARIFF:" not in mock_llm.prompts["answer"][0]


@needs_oracle
def test_search_only_never_writes_an_answer(mock_llm):
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS, search_only=True)
    assert result["status"] == "SEARCH_ONLY" and result["documents"] and "answer" not in result
    assert agents(result) == ["planner", "retrieval_agent", "data_agent"]


@needs_oracle
def test_concept_question_has_no_hs_selection_or_code_requirement(mock_llm):
    mock_llm.answers = [lambda content: f"아닙니다. 통칙 기준에 따라 다릅니다. [{DOC_ID.search(content).group(1)}]"]
    result = ask(mock_llm, "여러 물건을 한 상자에 담으면 하나로 신고하나요?", CONCEPT)
    assert result["status"] == "ANSWERED" and result["recovery"] is None and result["hs_candidates"] == []
    assert "HsSelection" not in mock_llm.calls and "data_agent" not in agents(result)
    prompt = mock_llm.prompts["answer"][0]
    assert "[HS 후보]" not in prompt and "[번호의 품목명]" not in prompt
    system = mock_llm.systems["answer"][0]
    assert "개념 질문" in system and "개념 질문" not in prompt      # 지시문은 근거와 분리
    checked = mock_llm.prompts["Verdict"][0]
    assert checked.startswith(prompt) and "통칙·주의 기준을 먼저" not in checked
    assert "질문 유형: 분류 원칙" in checked


@needs_oracle
def test_comparison_question_keeps_evidence_and_candidates_per_target(mock_llm):
    result = ask(mock_llm, "아이 손가방은 천과 실리콘의 번호가 다른가요?", COMPARE, search_only=True)
    targets = COMPARE["compare_targets"]
    assert result["plan"]["targets"] == targets and set(targets) <= set(result["plan"]["queries"])
    assert list(result["target_candidates"]) == targets and all(result["target_candidates"].values())
    assert list(result["target_evidence"]) == targets
    documents = {doc["id"]: doc for doc in result["documents"]}
    for found in result["target_candidates"].values():              # 품명이 원문에 있는 결정만 대상의 후보
        assert all("손가방" in "".join(documents[doc_id]["text"].split()) for doc_id in found)
    assert [item["component"] for item in result["hs_candidates"]] == targets


@needs_oracle
def test_tariff_answer_is_checked_for_claims_not_for_completeness(mock_llm):
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)
    assert result["status"] == "ANSWERED" and "ClaimVerdict" in mock_llm.calls and "Verdict" not in mock_llm.calls

    mock_llm.verdicts = ["unsupported"]                             # 설명 문장이 근거와 다르면 여전히 보류
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "unsupported_claims")

    mock_llm.verdicts, mock_llm.answers = ["supported"], ["기본 세율은 8% 입니다. [TARIFF:KOR:330499]"]
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)
    assert result["status"] == "WITHHELD"                          # 답변 문장의 세율 숫자는 코드가 막는다


# ==============================================================
# 복구와 보류
# ==============================================================
@needs_oracle
def test_insufficient_evidence_searches_again_once(mock_llm):
    mock_llm.verdicts = ["insufficient", "supported"]
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert result["status"] == "ANSWERED" and result["recovery"] == "research"
    assert agents(result) == ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"] * 2
    assert result["plan"]["wider"] and result["plan"]["queries"][0].startswith("넓힌 검색 문장")
    assert result["verification"]["attempts"] == 2 and mock_llm.calls.count("QueryRewrite") == 1


@needs_oracle
def test_unsupported_answer_is_written_again_without_searching(mock_llm):
    mock_llm.verdicts = ["unsupported", "supported"]
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert result["status"] == "ANSWERED" and result["recovery"] == "regenerate"
    assert agents(result)[-4:] == ["answer_agent", "verification_agent"] * 2
    assert agents(result).count("retrieval_agent") == 1
    assert "모의 지적" in mock_llm.prompts["answer"][1]


@needs_oracle
@pytest.mark.parametrize(("verdict", "reason"), [("unsupported", "unsupported_claims"),
                                                 ("insufficient", "insufficient_evidence")])
def test_a_second_failure_withholds_the_answer(mock_llm, verdict, reason):
    mock_llm.verdicts = [verdict]
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", reason)
    assert mock_llm.calls.count("answer") == 2 and "근거 자료에 따른 안내" not in result["answer"]
    assert result["notices"] == []


@needs_oracle
def test_withhold_mark_and_code_checks_trigger_recovery(mock_llm):
    mock_llm.answers = ["[보류] 근거가 없습니다.", "근거 ID 없는 답변"]
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "unsupported_claims")
    assert "Verdict" not in mock_llm.calls                          # 코드 검사에서 걸리면 LLM 검증을 부르지 않는다


@needs_oracle
def test_restricted_rate_written_by_the_model_is_blocked_without_retry(mock_llm):
    mock_llm.answers = [lambda content: "베트남 관세율은 20% 입니다."]
    result = ask(mock_llm, "330499 화장품을 베트남에 수출할 때 관세율은?", VIETNAM)
    assert (result["status"], result["blocked_reason"]) == ("BLOCKED", "policy_violation")
    assert mock_llm.calls.count("answer") == 1 and result["documents"] == [] and "20%" not in result["answer"]


@needs_oracle
def test_step_limit_withholds_the_answer(mock_llm, monkeypatch):
    monkeypatch.setattr(supervisor, "MAX_SUPERVISOR_STEPS", 3)
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "step_limit")
    assert "answer" not in mock_llm.calls


@needs_oracle
def test_out_of_scope_question_stops_after_planning(mock_llm):
    result = ask(mock_llm, "오늘 날씨 어때?", {"in_scope": False})
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "out_of_scope")
    assert agents(result) == ["planner"] and result["documents"] == []


# ==============================================================
# Guardrails 와 정책
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("rail_key", "rail", "status", "reason", "answer_calls"), [
    (("chat", "input"), "self check input", "BLOCKED", "unsafe_input", 0),
    (("chat", "input"), "topic safety check input $model=topic_control", "WITHHELD", "out_of_scope", 0),
    (("documents", "input"), "self check input", "BLOCKED", "unsafe_document", 0),
    (("chat", "output"), "self check output", "BLOCKED", "unsafe_output", 1),
])
def test_guardrail_results_stop_the_request(mock_llm, rail_key, rail, status, reason, answer_calls):
    mock_llm.rails[rail_key] = rail
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)
    assert result["status"] == status
    assert reason in (result.get("blocked_reason"), result.get("withheld_reason"))
    assert mock_llm.calls.count("answer") == answer_calls and result["documents"] == []


@needs_oracle
def test_policy_change_during_the_request_discards_everything(mock_llm, monkeypatch):
    real = TradeRepository.load_policy
    loaded = []

    def load_policy(repository):
        policy = real(repository)
        loaded.append(policy)

        if len(loaded) > 1:                                        # 요청 마지막의 재확인만 다른 판정
            policy.signature = ("changed",)
        return policy

    monkeypatch.setattr(TradeRepository, "load_policy", load_policy)
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "POLICY_CHANGED")
    assert result["documents"] == [] and result["notices"] == [] and result["verification"] is None


@needs_oracle
def test_policy_read_failure_returns_no_answer(mock_llm, monkeypatch):
    def load_policy(repository):
        raise RuntimeError("policy_unavailable")

    monkeypatch.setattr(TradeRepository, "load_policy", load_policy)

    with pytest.raises(RuntimeError, match="policy_unavailable"):
        ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)
    assert "answer" not in mock_llm.calls


@needs_oracle
def test_nothing_is_returned_when_oracle_is_unreachable(mock_llm, monkeypatch):
    monkeypatch.setenv("ORACLE_DSN", "no_such_service")            # 실제 접속 실패. 계정·비밀번호는 바꾸지 않는다

    with pytest.raises(Exception):
        ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)
    assert "answer" not in mock_llm.calls


# ==============================================================
# 화면: 실제 실행 결과를 Streamlit 시험 실행기로 그려 확인
# ==============================================================
def render_page(result: dict) -> None:
    from trade_compliance_assistant.simple_project.result_view import render_result

    render_result(result | {"question": "시험 질문", "seconds": 1.0})


def screen(result: dict) -> tuple[list[str], str]:
    from streamlit.testing.v1 import AppTest

    page = AppTest.from_function(render_page, args=(result,), default_timeout=60).run()
    assert not page.exception, page.exception
    texts = [item.value for kind in (page.success, page.warning, page.error, page.info, page.markdown, page.caption)
             for item in kind]
    return [item.value for item in page.subheader], "\n".join(texts)


@needs_oracle
def test_screen_shows_the_new_result_structure(mock_llm):
    headers, text = screen(ask(mock_llm, "330499 화장품을 베트남에 수출할 때 관세율은?", VIETNAM))
    assert {"답변", "Verification Agent 검증", "번호의 품목명", "품목분류·관세 근거 출처"} <= set(headers)
    assert "사용 제한:" in text and "근거와 일치" in text and "[CASE:" not in text.split("검증")[0]
    assert "관세율 조회 결과" not in headers

    headers, text = screen(ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA))
    assert "관세율 조회 결과" in headers and "기준일" in text

    headers, _ = screen(ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS))
    assert "HS 후보 (확정 분류가 아닙니다)" in headers


@needs_oracle
def test_screen_hides_a_withheld_answer_and_blocked_evidence(mock_llm):
    mock_llm.verdicts = ["unsupported"]
    headers, text = screen(ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS))
    assert "근거에 없는 주장" in text and "근거 자료에 따른 안내" not in text

    mock_llm.rails[("documents", "input")] = "self check input"
    headers, text = screen(ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS))
    assert "차단" in text and "검색 결과와 근거" not in headers


# ==============================================================
# 추적 정보: Langfuse 로 보낼 메타데이터를 기록해 확인 (전송은 하지 않음)
# ==============================================================
@needs_oracle
def test_trace_metadata_records_agents_reasons_and_recovery(mock_llm, monkeypatch):
    recorded = []

    class Recorder:

        def update_current_span(self, **info):
            recorded.append(info.get("metadata", {}))

    monkeypatch.setattr(trade_workflow_service, "get_client", Recorder)
    monkeypatch.setattr(trade_controller, "get_client", Recorder)
    mock_llm.verdicts = ["insufficient", "supported"]
    ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)

    runs = [item for item in recorded if "agent" in item]
    assert [item["agent"] for item in runs][:2] == ["planner", "retrieval_agent"]
    assert all(item["reason"] and item["seconds"] >= 0 and "wrote" in item for item in runs)
    assert any(item.get("document_ids") for item in runs) and any(item.get("verdict") for item in runs)
    assert any(item.get("recovery") == "research" for item in recorded)
    final = recorded[-1]
    assert final["status"] == "ANSWERED" and final["llm_usage"]["input_tokens"] > 0
