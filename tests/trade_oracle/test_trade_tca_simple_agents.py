"""simple의 경량 Multi-Agent 실행 경로와 코드 검증·보류 정책을 확인한다.

Oracle 시험은 환경변수가 켜진 경우 실제 DB를 읽기 전용으로 조회한다. 승인된 MockLLM은 OpenAI 응답만
대체하고 LangGraph·Supervisor·Agent·SQL 실행은 실제 코드를 통과하므로, 실제 모델 품질을 검증하지 않는다.
"""

import os                                                                                                                 # Oracle 통합 시험의 환경 조건
from pathlib import Path                                                                                                  # simple 패키지 소스를 정적으로 탐색

import httpx2                                                                                                             # OpenAI SDK에 모의 HTTP transport를 연결한다
import pytest                                                                                                             # Fixture·매개변수 시험·skip Marker
from openai import OpenAI                                                                                                 # 네트워크 대신 MockTransport를 쓰는 SDK Client 생성
from simple_project_mocks import MockLLM                                                                                  # 승인된 고정 응답기와 호출 이력 수집기

from trade_compliance_assistant.scripts.sync_packages import HEADER                                # 복사한 파일의 첫 줄 안내 주석
from trade_compliance_assistant.simple.controller import trade_controller                              # Simple 업무 실행 Controller와 자원 조립 지점
from trade_compliance_assistant.simple.service import trade_supervisor_service                         # 규칙 기반 Agent 다음 단계 배정 로직

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant" / "simple")  # 정적 독립성 검사 대상
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")                                   # Repository를 사용하는 시험만 명시적으로 실행
TARIFF = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}              # 한국 관세율 단독 질문의 Planner 입력
GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱", "topics": ["classification"]}            # 품목 분류 검색 질문 입력
MIXED = {"goods": "화장품", "components": ["화장품"], "importers": ["KOR"], "search_query": "기초 화장품",
         "topics": ["classification", "tariff"]}                                                                          # 분류 근거와 국내 관세율을 함께 묻는 분석 입력


# ==============================================================
# Repository와 MockLLM을 만들고 Controller의 자원 조립 지점을 해당 객체로 교체
# ==============================================================
@pytest.fixture
def mock(monkeypatch):
    # Fixture 종료 시 monkeypatch가 원래 함수로 복구된다.
    repository = trade_controller.create_resources()[0]                                                                   # Controller의 실제 객체 조립에서 Repository를 가져옴
    llm = MockLLM([0.01] * 1536)                                                                                          # 임베딩 응답에 쓸 고정 1536차원 시험 벡터 준비
    client = OpenAI(api_key="mock-key", max_retries=0,                                                                    # 실제 SDK Client에 네트워크 없는 MockTransport 적용
                    http_client=httpx2.Client(transport=httpx2.MockTransport(llm.handle)))
    monkeypatch.setattr(trade_controller, "shared_resources", lambda: (repository, client))                               # Controller가 이 테스트에서만 모의 Client를 사용
    return llm                                                                                                            # Agent 호출 순서·프롬프트를 시험이 검사하도록 반환


# ==============================================================
# 지정 분석 결과로 질문 실행 후 Agent 로그의 순서를 이름 목록으로 변환
# ==============================================================
def ask(mock, analysis: dict, question: str) -> tuple[dict, list[str]]:
    mock.analysis = analysis                                                                                              # 질문 분석 응답을 시험 사례별로 주입
    result = trade_controller.TradeController().run(question)                                                             # 실제 Supervisor·Agent 실행 흐름에 질문 전달
    return result, [entry["agent"] for entry in result["agent_log"]]                                                      # 응답과 Agent 실행 로그의 이름 순서를 함께 반환


# ==============================================================
# 관세·분류·혼합 질문별로 필요한 Agent만 한 번씩 정해진 순서로 실행하는지 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("analysis", "question", "path"), [
    (TARIFF, "330499 를 한국으로 수입하면 관세율은?", ["planner", "data_agent", "answer_agent", "code_check"]),
    (GOODS, "립스틱은 어떻게 분류되나요?", ["planner", "retrieval_agent", "answer_agent", "code_check"]),
    (MIXED, "화장품을 한국으로 수입하면 번호와 관세율은?",
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "code_check"]),
])
def test_only_the_agents_the_question_needs_run(mock, analysis, question, path):
    result, agents = ask(mock, analysis, question)                                                                        # 사전 정의한 분석 결과로 단일 질의 실행
    assert agents == path and result["status"] == "ANSWERED"                                                              # 유형별 기대 Agent 순서와 최종 응답 상태 확인
    assert ("embedding" in mock.calls) == ("retrieval_agent" in path)                                                     # 검색 Agent가 배정될 때만 임베딩 경계가 호출되는지 확인
    assert mock.calls.count("answer") == 1 and "Verdict" not in mock.calls                                                # 답변은 한 번 생성하고 LLM Verdict Agent는 사용하지 않음
    assert all(entry["reason"] and entry["conditions"] for entry in result["agent_log"])                                  # 각 Agent 배정 기록에 사유와 조건이 있는지 확인


# ==============================================================
# 코드 검사 실패는 답변을 보류하고 검색·답변을 다시 실행하지 않는지 확인
# ==============================================================
@needs_oracle
def test_failed_code_check_withholds_without_searching_or_answering_again(mock):
    mock.answers = ["관세율은 77% 입니다. [TARIFF:KOR:330499]"]                                                                  # 근거에 없는 77%를 포함한 모의 답변 입력
    result, agents = ask(mock, TARIFF, "330499 를 한국으로 수입하면 관세율은?")                                                        # 코드 검사 후 결과와 실행 순서 수집
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "CHECK_FAILED")                                  # 코드 불일치 답변이 사용자에게 전달되지 않는지 확인
    assert result["problems"] and "77%" not in result["answer"]                                                           # 문제 설명은 남고 수치 주장은 최종 답변에서 제거
    assert agents == ["planner", "data_agent", "answer_agent", "code_check"] and mock.calls.count("answer") == 1          # 검증 뒤 재검색·재생성 없이 종료되는지 확인


# ==============================================================
# 범위 밖·정책 제한·근거 부재 질문은 답변 생성 단계까지 진행하지 않는지 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("analysis", "question", "reason", "path"), [
    ({"in_scope": False}, "오늘 날씨 어때?", "OUT_OF_SCOPE", ["planner"]),
    (TARIFF | {"importers": ["TWN"]}, "330499 를 대만에 수출하면 관세율은?", "POLICY_RESTRICTED", ["planner", "data_agent"]),
    (TARIFF | {"importers": ["VNM"]}, "330499 를 베트남에 수출하면 관세율은?", "NO_EVIDENCE", ["planner", "data_agent"]),
    (TARIFF, "2025-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?", "NO_EVIDENCE", ["planner", "data_agent"]),
])
def test_no_answer_is_generated_without_usable_evidence(mock, analysis, question, reason, path):
    result, agents = ask(mock, analysis, question)                                                                        # 범위·정책·근거 입력을 바꿔 질문 실행
    assert (result["status"], result["withheld_reason"], agents) == ("WITHHELD", reason, path)                            # 각 차단 사유별 종료 상태와 실행 Agent 목록 확인
    assert mock.calls == ["QuestionAnalysis"] and result["documents"] == [] and result["answer"]                          # 질문 분석 뒤 외부 검색·답변 LLM을 부르지 않고 안내 반환


# ==============================================================
# Code Check 이후 Supervisor가 이미 완료된 단계를 재배정하지 않고 종료하는지 확인
# ==============================================================
def test_supervisor_never_repeats_a_step_after_the_check():
    state = {"search_only": False, "analysis": {"in_scope": True}, "plan": {"search": True, "tariff": False},
             "evidence": [{"id": "CASE:1"}], "answer": "답", "status": "WITHHELD"}                                         # 코드 검사가 끝났지만 결과는 보류된 상태
    assert trade_supervisor_service.decide(state)["next_agent"] == "finish"                                               # 검증 단계 완료 상태에서 다음 Agent로 되돌아가지 않음


# ==============================================================
# 단순 프로젝트 패키지 안에 Project 전용 기능 의존성이 들어오지 않았는지 파일 내용으로 검사
# ==============================================================
def test_project_only_features_are_not_in_simple():
    for path in PACKAGE.rglob("*.py"):                                                                                    # simple 패키지 내부 소스만 정적 검사
        text = path.read_text(encoding="utf-8").removeprefix(f"{HEADER}\n")                                           # 의존성 문자열을 실행 없이 읽음 (복사 안내 첫 줄은 뺌)
        assert not any(word in text for word in ("nemoguardrails", "langfuse", "VerificationService",                     # 경량 Simple에 허용하지 않은 Project 기능 토큰 검사
                                                 "simple_project")), path.name
