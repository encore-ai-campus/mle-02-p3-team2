"""simple_project_graph의 Agent·GraphRAG·검증·복구·Guardrails 흐름을 확인한다.

DB가 필요한 시험은 두 환경변수가 모두 켜진 경우 Neo4j를 실제 읽기 전용으로 조회한다. 실행 경로는 Oracle 에 접속하지 않는다(Oracle 은 기준값 비교 시험에서만 쓴다).
승인된 MockLLM은 OpenAI 응답과 Guardrails 판정만 대체하므로 모델 품질·실제 Guardrails 엔진을 검증하지 않는다.
Langfuse Client는 각 시험에서 monkeypatch하며 실행 흔적 파일은 tmp_path 아래에만 쓴다.
"""

import json                                                                                                                           # 추적 메타데이터를 직렬화해 민감한 원문 포함 여부를 검사
import os                                                                                                                             # Neo4j 통합 시험 활성 여부 확인
import re                                                                                                                             # 모의 응답에 인용할 후보 ID를 프롬프트에서 추출
from pathlib import Path                                                                                                              # 패키지 경로와 임시 추적 파일 타입에 사용

import pytest                                                                                                                         # Fixture·매개변수 시험·통합 조건 skip·예외 검증

from simple_project_mocks import MockLLM                                                                                              # 승인된 모의 OpenAI/Guardrails 응답과 호출 기록

from trade_compliance_assistant.simple_project_graph.controller import trade_graph_controller  # 요청 입력 가드와 Graph 실행 Controller의 패치 지점
from trade_compliance_assistant.simple_project_graph.repository import trade_repository                            # Langfuse 탐색 메타데이터를 남기는 Repository 모듈
from trade_compliance_assistant.simple_project_graph.service import trade_workflow_service                         # State·Agent 실행과 추적 메타데이터 경로
from trade_compliance_assistant.simple_project_graph.service import trade_supervisor_service as supervisor         # Verification 후 다음 Agent와 복구 경로 결정
from trade_compliance_assistant.simple_project_graph.service.data_usage_service import CLSF_DECISION, GRAPH_PATH   # 그래프 접근을 제한하는 자료 종류와 정책 경로
from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import QuestionAnalysis     # Planner가 받을 질문 분석 자료형
from trade_compliance_assistant.simple_project_graph.controller.trade_graph_controller import \
    answer_trade_graph_question                                                                                                       # 외부에서 Graph 질의를 실행하는 공개 진입점
from trade_compliance_assistant.simple_project_graph.service.trade_guard_service import TradeGuardService          # 모의 Guardrails 판정 대상 클래스
from trade_compliance_assistant.simple_project_graph.service.trade_planner_service import make_plan                # 질문의 관계 탐색 계획 함수
from trade_compliance_assistant.simple_project_graph.repository.trade_repository import TradeRepository            # 실제 Neo4j 근거를 조회하는 저장소
from common.oracle_db_session import OracleDbSession                                                            # 실행 중 Oracle 세션이 만들어지지 않는지 감시할 Common 세션
from trade_compliance_assistant.simple_project_graph.service.trade_verification_service import (
    check_candidate_history)                                                                                                          # 후보 그래프 경로를 확정 이력처럼 쓰지 않았는지 보는 검증 규칙

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project_graph")                                                                                                  # Cypher·패키지 독립성의 정적 검사 대상
needs_db = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1"
                              or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
                              reason="TRADE_TCA_INTEGRATION=1, TRADE_NEO4J_INTEGRATION=1 일 때만 실제 DB 를 조회")                            # 두 접근 허용값이 모두 있어야 DB 시험 실행

RECLASS = {"goods": "", "components": [], "search_query": "품목분류 변경 결정", "topics": ["classification"],                                 # 연번 473의 재변경 관계를 탐색하도록 Planner에 전달할 입력
           "entry_numbers": [473]}
RECLASS_Q = "연번 473 결정은 이후에 재변경된 이력이 있나요?"                                                                                            # 재변경 여부를 묻는 사용자 질문
SAME = {"goods": "", "components": [], "search_query": "같은 번호 결정", "topics": ["classification"],                                      # 같은 HS6 결정 사례 탐색 입력
        "entry_numbers": [473]}
RULE = {"goods": "", "components": [], "search_query": "통칙 제3호 나목 결정", "topics": ["classification"]}                                  # 특정 통칙 적용 사례 탐색 입력
HIERARCHY = {"goods": "", "components": [], "hs_codes": ["8414"], "topics": ["classification"],                                       # HS 계층의 하위 번호 사례 탐색 입력
             "search_query": "공기 펌프 팬"}
GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱",                                                      # 그래프 탐색 없이 일반 품목 분류를 묻는 입력
         "topics": ["classification"]}
TARIFF = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}                          # 그래프 탐색과 무관한 한국 관세 질문 입력
AGENTS = ["planner", "retrieval_agent", "graph_agent", "data_agent", "answer_agent", "verification_agent"]                            # 실행 경로 비교에 사용하는 Agent 순서 기준 목록


# ==============================================================
# Graph 테스트에서만 OpenAI·Guardrails 경계를 MockLLM으로 연결
# ==============================================================
class GraphMock(MockLLM):
    """simple_project_graph에서 승인된 모의 응답을 Controller·Guardrails 접점에 연결한다."""

    # ==============================================================
    # 임시 디렉터리에 만드는 JSONL 추적 파일 경로
    # ==============================================================
    trace_file: Path                                                                                                                  # Fixture가 할당하며 파일 내용 검증에만 사용

    # ==============================================================
    # 그래프 Controller의 공유 자원과 Guardrails 서비스의 외부 호출 지점을 모의 구현으로 연결
    # ==============================================================
    def install(self, monkeypatch, repository: TradeRepository) -> None:
        from openai import OpenAI                                                                                                     # 모의 HTTP 전송기를 붙일 실제 OpenAI SDK Client 클래스
        import httpx2                                                                                                                 # 메모리에서 응답하는 MockTransport 구성

        # 실제 OpenAI SDK를 유지하고 HTTP 전송만 메모리 모의 응답으로 대체
        client = OpenAI(api_key="mock-key", max_retries=0,
                        http_client=httpx2.Client(transport=httpx2.MockTransport(self.handle)))                                       # SDK 동작은 유지하고 네트워크 응답만 MockLLM에 연결

        # ==============================================================
        # 테스트가 고른 설정·단계별 Guardrails 판정을 호출 이력에 기록
        # ==============================================================
        def run_rails(guard, config_name, messages, rail_type):
            self.calls.append(f"guard:{config_name}:{rail_type.value}")                                                               # 입력·문서·출력 가드 실행 순서를 호출 기록에 남김
            return self.rails.get((config_name, rail_type.value))                                                                     # 해당 단계에 미리 정한 허용 또는 차단 응답 반환

        monkeypatch.setattr(trade_graph_controller, "shared_resources", lambda: (repository, client))                                     # 공유 자원 조립만 대체: 실제 Neo4j Repository 와 모의 전송 Client
        monkeypatch.setattr(TradeGuardService, "run_rails", run_rails)                                                                # Guardrails 실행 메서드를 테스트 응답 함수로 대체


# ==============================================================
# 고정 임베딩 응답의 MockLLM을 만들고 그래프 실행 로그를 임시 폴더로 분리 (Oracle 에서 벡터를 읽지 않는다)
# ==============================================================
@pytest.fixture
def llm(monkeypatch, tmp_path):
    repository = TradeRepository()                                                                                                    # 시험이 쓰는 실제 Neo4j Repository (첫 조회 때 연결)
    mock = GraphMock([0.01] * 1536)                                                                                                   # 고정 임베딩 응답과 그래프 전용 모의 응답기를 결합
    mock.install(monkeypatch, repository)                                                                                             # Client 전송과 Guardrails 경계를 테스트 대역으로 교체
    monkeypatch.setattr(trade_graph_controller, "LOG_DIR", tmp_path)                                                                  # JSONL 실행 흔적을 테스트 임시 폴더에 격리
    mock.trace_file = tmp_path / "trace.jsonl"                                                                                        # 이후 파일 검증에서 재사용할 추적 파일 경로
    yield mock                                                                                                                        # 각 테스트가 공유하는 격리된 MockLLM Fixture
    repository.close()                                                                                                                # 시험이 만든 Neo4j 연결 풀 정리


# ==============================================================
# 지정된 모의 분석 결과를 적용해 질문을 실행하고 결과 딕셔너리 반환
# ==============================================================
def ask(mock, question: str, analysis: dict, **options) -> dict:
    mock.analysis = analysis                                                                                                          # 질문 분석 응답을 이번 요청의 입력으로 고정
    return answer_trade_graph_question(question, **options)                                                                           # 질문과 선택 옵션을 공개 Controller에 전달


# ==============================================================
# 실행 기록에서 업무 Agent 이름만 실행 순서대로 추출
# ==============================================================
def agents(result: dict) -> list[str]:
    return [item["agent"] for item in result["agent_log"]]                                                                            # 로그 객체에서 Agent 이름을 원래 실행 순서로 추출


# ==============================================================
# State에 남은 탐색 단계들의 경로 목록을 순서대로 평탄화
# ==============================================================
def paths(result: dict) -> list[dict]:
    return [path for step in (result["graph"] or {}).get("traversals", []) for path in step["paths"]]                                 # 중첩 컴프리헨션으로 각 탐색 단계의 경로를 한 목록으로 평탄화


# ==============================================================
# DB 없이 확인
# ==============================================================
# ==============================================================
# 관계를 묻는 질문만 Graph Agent 탐색으로 계획하고 일반 분류·관세 질문은 제외하는지 확인
# ==============================================================
def test_graph_is_planned_only_for_relationship_questions():
    assert make_plan(RECLASS_Q, QuestionAnalysis(**RECLASS), False)["graph"] == ["reclassification"]                                  # 후속 관계 질문만 재분류 경로를 계획
    assert make_plan("립스틱은 어떤 HS 코드인가요?", QuestionAnalysis(**GOODS), False)["graph"] == []                                            # 일반 HS 분류에는 그래프 경로를 추가하지 않음
    assert make_plan("관세율이 바뀌었나요?", QuestionAnalysis(**TARIFF), False)["graph"] == []                                                 # 세율 변경 질문도 현재 Planner의 그래프 대상이 아님


# ==============================================================
# 확인되지 않은 재변경 경로는 근거가 있어도 후보 표현을 요구하는지 검사
# ==============================================================
def test_candidate_history_must_stay_a_candidate():
    graph = {"traversals": [{"paths": [{"entry_no": 660, "confirmed": False, "evidence_id": "CASE:660"}]}]}                           # 확정되지 않은 그래프 경로를 검사 입력에 구성
    assert check_candidate_history("연번 660 은 이후 재변경되었습니다. [CASE:660]", graph)                                                         # 후보를 확정 이력으로 표현한 문장을 위반으로 판정
    assert check_candidate_history("[CASE:660] 결정이 관련 있습니다.", graph)                                                                  # 후보라고 밝히지 않음
    assert check_candidate_history("연번 660 은 재변경 후보이며 확정 이력이 아닙니다. [CASE:660]", graph) == []                                          # 후보 상태를 명시하면 위반이 없어야 함
    assert check_candidate_history("다른 결정만 안내합니다. [CASE:1]", graph) == []                                                             # 그래프 경로와 다른 ID는 이 규칙의 대상이 아님
    assert check_candidate_history("연번 660 은 변경되었습니다.", None) == []                                                                   # 그래프 정보가 없으면 후보 검사를 적용하지 않음


# ==============================================================
# 정책 제한 상태에서 Verification 후 Graph Agent로 재진입하지 않고 종료하는지 확인
# ==============================================================
def test_restricted_graph_is_not_searched_again():
    state = {"verification": {"verdict": "insufficient", "problems": []}, "graph": {"status": "RESTRICTED"}}                          # 근거 부족이어도 그래프 정책 제한이 우선인 상태
    update = supervisor.after_verification(state)                                                                                     # 검증 이후 Supervisor의 다음 단계 결정을 계산
    assert (update["next_agent"], update["withheld_reason"]) == ("finish", "policy_restricted")                                       # 재탐색 대신 정책 제한 사유로 종료


# ==============================================================
# Agent별 선언된 읽기·쓰기 State 키가 실제 LangGraph State 스키마에 포함되는지 확인
# ==============================================================
def test_every_declared_agent_state_exists_in_the_graph_state():
    keys = set(trade_workflow_service.TradeState.__annotations__)                                                                     # TypedDict의 선언 키를 집합으로 만들어 빠른 포함 검사

    for name, (reads, writes) in trade_workflow_service.AGENT_STATE.items():
        assert set(reads) | set(writes) <= keys, name                                                                                 # 각 Agent의 읽기·쓰기 키가 State 스키마 안에 있는지 확인


# ==============================================================
# Cypher가 읽기 전용이고 업무 패키지 간 import 독립성이 유지되는지 정적으로 검사
# ==============================================================
def test_cypher_is_read_only_and_no_other_trade_package_is_imported():
    cypher = (PACKAGE / "repository" / "trade_repository.cypher").read_text(encoding="utf-8")                                         # 저장소 Cypher 텍스트만 읽어 쓰기 키워드를 정적으로 확인
    code = "\n".join(line for line in cypher.splitlines() if not line.startswith("//"))                                                # 설명 주석 행을 제외한 실행 Cypher만 결합
    assert not re.search(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP)\b", code, re.I)                                             # 그래프 변경 명령이 Mapper에 없는지 검사
    assert not list((PACKAGE / "repository").glob("*.sql")) and not (PACKAGE / "repository" / "trade_graph_repository.py").exists()   # Oracle SQL Mapper 와 옛 그래프 Repository 는 없다

    for path in PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")                                                                                       # 패키지 내 소스 본문을 하나씩 정적으로 검사
        assert not re.search(r"trade_compliance_assistant\.(simple\.|simple_graph|simple_project\.)", text), path.name                # 다른 세 업무 프로젝트를 직접 import하지 않는지 확인
        assert not re.search(r"oracle_db_session|oracledb|OracleDbSession|\.sql\b", text), path.name                                  # 실행 코드가 Oracle 세션이나 SQL 파일을 쓰지 않음


# ==============================================================
# 실제 Neo4j (Oracle 접속 0건)
# ==============================================================
# ==============================================================
# 네 종류 Multi-hop 경로가 Neo4j 근거·최종 인용·Verification·추적 기록까지 도달하는지 확인
# ==============================================================
@needs_db
@pytest.mark.parametrize(("name", "question", "analysis"), [
    ("reclassification", RECLASS_Q, RECLASS),                                                                                         # 재분류 관계와 연번 473을 기준으로 한 경로
    ("same_hs6", "연번 473 과 같은 HS 코드로 결정한 다른 사례는?", SAME),                                                                             # 같은 HS6 결정 관계
    ("same_rule", "통칙 제3호 나목을 적용한 다른 결정 사례가 있나요?", RULE),                                                                             # 같은 통칙 적용 관계
    ("hs_hierarchy", "8414 호에 속하는 하위 번호로 결정한 사례는?", HIERARCHY),                                                                       # 호에서 하위 호로 이어지는 계층 관계
])                                                                                                                                    # 네 실제 탐색 유형을 같은 검증 함수와 동일한 조건으로 반복
def test_multi_hop_traversal_reaches_neo4j_evidence_and_verification(llm, name, question, analysis):
    # 입력은 parameterize된 관계 질문과 분석 결과이며 ask()가 그래프 탐색부터 답변까지 수행한다.
    # 검증 대상은 탐색 경로가 Oracle 원문 근거 ID로 연결되는지 여부다.
    # 같은 근거가 답변·검증 프롬프트와 실행 추적에 전달되는지도 확인한다.
    # region Multi-hop 경로와 원문 근거의 최종 전달
    # Graph Agent가 만든 evidence_id는 실제 Oracle documents의 ID 집합 안에 있어야 한다.
    # 답변 생성과 Verification은 같은 경로 설명을 받고, 판정은 지원됨이어야 한다.
    # 요청 ID, traversal 결과, 인용 ID와 최종 판정이 trace JSONL에도 남아야 한다.
    # endregion
    result = ask(llm, question, analysis)                                                                                             # 선택된 관계 질문으로 Oracle·Neo4j 기반 실제 실행 경로를 요청
    assert result["status"] == "ANSWERED", (result.get("withheld_reason"), result["verification_history"])                            # 실패 시 보류 사유와 검증 기록을 함께 보여 줌
    assert "graph_agent" in agents(result) and result["graph"]["status"] == "DONE"                                                    # Graph Agent가 실행되고 탐색을 완료했는지 확인
    assert name in [step["name"] for step in result["graph"]["traversals"]]                                                           # 해당 매개변수의 탐색 유형이 State에 기록됨
    used = {path["evidence_id"] for path in paths(result) if path["evidence_id"]}                                                     # 빈 ID는 제외하고 경로가 참조한 CASE 근거 집합 구성
    assert used and used <= {doc["id"] for doc in result["documents"]}                                                                # 그래프 근거 ID가 Neo4j 원문 문서에 실제 포함됨
    answered, verified = llm.prompts["answer"][0], llm.prompts["Verdict"][0]                                                          # 생성 답변과 Verification에 전달한 각각의 프롬프트
    assert "[결정 사이의 관계]" in answered and "(경로:" in answered and verified.startswith(answered)                                         # 관계 설명이 답변에 있고 검증 입력에도 같은 답변이 포함됨
    record = json.loads(llm.trace_file.read_text(encoding="utf-8").splitlines()[-1])                                                  # 해당 요청이 남긴 마지막 JSONL 추적 행을 객체로 복원
    assert record["request_id"] == result["request_id"] and record["graph"]["traversals"]                                             # 추적 요청 ID와 그래프 단계가 응답과 연결됨
    assert record["verifications"][-1]["verdict"] == "supported" and record["cited_ids"]                                              # 최종 판정과 실제 인용 ID가 저장됨


# ==============================================================
# 관계 없는 분류 질문은 Graph Agent를 건너뛰고 그래프 결과를 만들지 않는지 확인
# ==============================================================
@needs_db
def test_question_without_relationship_does_not_run_the_graph(llm):
    result = ask(llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                                     # 그래프 관계가 없는 품목 분류 질문으로 실행
    assert result["status"] == "ANSWERED" and result["graph"] is None                                                                 # 답변은 만들되 그래프 State는 생성하지 않아야 함
    assert agents(result) == [name for name in AGENTS if name != "graph_agent"]                                                       # 리스트 컴프리헨션으로 Graph Agent만 제외한 실행 순서 비교


# ==============================================================
# 후보를 확정 변경으로 쓴 답변은 재생성 1회 후 올바른 후보 표현으로 통과하는지 확인
# ==============================================================
@needs_db
def test_candidate_written_as_confirmed_history_is_regenerated(llm):
    # 첫 모의 답변은 그래프의 재변경 후보를 확정된 후속 결정처럼 표현한다.
    # MockLLM의 두 응답은 같은 후보 ID를 사용하되 두 번째는 후보 상태를 명확히 한다.
    # 검증 실패 후 답변만 재생성하고 그래프를 다시 탐색하지 않는지 확인한다.
    # region 후보와 확정 이력을 구분하는 재생성 검증
    # 첫 Verification은 unsupported, 재생성 뒤에는 supported가 되어야 한다.
    # Graph Agent 호출은 한 번으로 유지되어 재생성 단계에서 탐색을 반복하지 않는다.
    # 최종 답변 안내에는 해당 경로가 확정 이력이 아닌 후보라는 구분이 남아야 한다.
    # endregion
    # ==============================================================
    # 답변 프롬프트에 제시된 재변경 후보 ID를 모의 답변 인용값으로 반환
    # ==============================================================
    def candidate(content: str) -> str:
        return re.search(r"^- \[(CASE:\d+)\] [^\n]*재변경 후보", content, re.M).group(1)                                                   # 프롬프트의 후보 문서 행에서 CASE ID만 캡처해 답변 인용에 재사용

    llm.answers = [lambda content: f"이후 재변경되었습니다. [{candidate(content)}]",
                   lambda content: f"재변경 후보일 뿐이며 확정 이력이 아닙니다. [{candidate(content)}]"]                                                # 첫 답은 단정, 두 번째는 후보임을 밝혀 재생성 뒤 통과하도록 구성
    result = ask(llm, RECLASS_Q, RECLASS)                                                                                             # 모의 판정 순서에 따라 최초 답과 재생성을 실행
    assert result["status"] == "ANSWERED" and result["recovery"] == "regenerate"                                                      # 불일치 복구는 검색 재실행이 아니라 답변 재생성
    assert [item["verdict"] for item in result["verification_history"]] == ["unsupported", "supported"]                               # 최초 판정 실패 후 재생성 답변이 검증을 통과
    assert agents(result).count("graph_agent") == 1                                                                                   # 그래프는 다시 탐색하지 않는다
    assert any("확정된 법적 변경 이력이 아닙니다" in notice for notice in result["notices"])                                                        # 그래프 후보가 확정된 법적 이력이 아니라는 알림 유지


# ==============================================================
# 근거 부족 판정이면 그래프를 한 번 재검색하고 재검증한 뒤 답변하는지 확인
# ==============================================================
@needs_db
def test_insufficient_evidence_searches_the_graph_again_once(llm):
    llm.verdicts = ["insufficient", "supported"]                                                                                      # 첫 근거 부족 판정 뒤 재검색 결과가 통과하도록 순서 지정
    result = ask(llm, "연번 473 과 같은 HS 코드로 결정한 다른 사례는?", SAME)                                                                         # 같은 HS6 관계를 그래프 재검색 경로로 실행
    assert result["status"] == "ANSWERED" and result["recovery"] == "research"                                                        # 부족 판정의 복구 방식이 검색 재실행으로 기록
    assert agents(result).count("graph_agent") == 2 and result["verification"]["attempts"] == 2                                       # Graph Agent와 Verification이 최초·복구 각 1회 실행


# ==============================================================
# 정책이 그래프를 금지하면 Neo4j 조회·재시도 없이 제한 상태로 종료하는지 확인
# ==============================================================
@needs_db
@pytest.mark.parametrize("disallowed", [CLSF_DECISION])
def test_graph_disallowed_by_policy_is_not_queried_or_retried(llm, monkeypatch, disallowed):
    real = TradeRepository.load_policy                                                                                                # 원래 정책 로더를 보관해 실제 정책 데이터 조회는 유지

    # ==============================================================
    # 실제 정책 행은 읽되 테스트 대상 종류의 graph 허용 판정만 빈 목록으로 바꿈
    # ==============================================================
    def load_policy(repository):
        policy = real(repository)                                                                                                     # Oracle에서 읽은 정책 객체를 바탕으로 테스트 대상 정책만 조정
        allowed = policy.allowed                                                                                                      # 나머지 자료 종류에 적용할 기존 판정 함수를 보존
        policy.allowed = lambda kind, *route: [] if kind == disallowed and GRAPH_PATH in route else allowed(kind, *route)             # *route 언패킹 입력이 차단 대상일 때만 허용 목록 비움
        return policy                                                                                                                 # 원본 정책 나머지를 그대로 가진 객체 반환

    # ==============================================================
    # 정책상 차단되어야 할 그래프 조회가 호출되면 즉시 실패시키는 콜백
    # ==============================================================
    def no_query(*args):
        raise AssertionError("정책이 막은 그래프를 조회했습니다.")                                                                                   # 차단 정책을 무시하고 Cypher 조회를 요청하면 즉시 실패

    monkeypatch.setattr(TradeRepository, "load_policy", load_policy)                                                                  # 이 테스트 요청 안에서만 정책 판정을 감싼 로더 사용
    monkeypatch.setattr(TradeRepository, "traverse", no_query)                                                                        # 그래프 탐색이 발생하면 실패하는 감시 함수 설치
    llm.verdicts = ["insufficient"]                                                                                                   # Oracle 근거가 부족해도 정책 제한이 재시도보다 우선하도록 설정
    result = ask(llm, RECLASS_Q, RECLASS)                                                                                             # 관계 질문을 요청해 정책 제한 분기 통과 여부 확인
    assert result["graph"]["status"] == "RESTRICTED" and result["recovery"] is None                                                   # 제한 상태에서는 검색 복구를 시작하지 않아야 함
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "policy_restricted")                                         # 결과를 차단 사유와 함께 보류 상태로 반환
    assert agents(result).count("graph_agent") == 1                                                                                   # Graph Agent는 정책 확인 1회 뒤 재호출되지 않음


# ==============================================================
# Oracle 세션이 하나라도 만들어지면 즉시 실패하게 해 GraphRAG 실행 중 Oracle 접속이 0건임을 보장하는 감시
# (Common 세션 생성자를 막을 뿐 응답을 가짜로 만들지 않는다)
# ==============================================================
def forbid_oracle(monkeypatch) -> None:
    monkeypatch.setattr(OracleDbSession, "__init__", lambda *args, **kwargs: pytest.fail("GraphRAG 실행 중 Oracle 에 접속했습니다"))


# ==============================================================
# 관계 탐색만 실패해도 Oracle 로 전환하지 않고 같은 Neo4j 근거로 답하며 그래프 실패를 사용자 안내에 남기는지 확인
# ==============================================================
@needs_db
def test_traversal_failure_does_not_fall_back_to_oracle(llm, monkeypatch):
    forbid_oracle(monkeypatch)                                                                                                        # Oracle 전환·접속이 생기면 실패
    original = TradeRepository.select

    # ==============================================================
    # 관계 탐색 Cypher 만 연결 장애로 실패시키고 검색·정책 조회는 실제 Neo4j 로 실행
    # ==============================================================
    def broken(self, name, parameters=None):
        if name in ("reclassification", "same_hs6", "same_rule", "hs_hierarchy"):
            raise ConnectionError("연결 장애 재현")
        return original(self, name, parameters)

    monkeypatch.setattr(TradeRepository, "select", broken)
    result = ask(llm, RECLASS_Q, RECLASS)                                                                                             # 탐색 실패 상황의 질문 처리
    assert result["graph"]["status"] == "FAILED" and result["status"] == "ANSWERED"                                                   # 그래프 실패가 Neo4j 검색 근거 답변 자체를 실패로 바꾸지 않음
    assert any("그래프 탐색에 실패" in gap for gap in result["gaps"])                                                                         # 그래프 누락이 사용자에게 전달할 gaps에 기록됨


# ==============================================================
# Neo4j 에 접속할 수 없으면 Oracle 로 전환하지 않고 예외로 끝나는지 확인
# ==============================================================
@needs_db
def test_unreachable_neo4j_raises_without_oracle_fallback(llm, monkeypatch):
    for key, value in (("URI", "bolt://127.0.0.1:1"), ("USERNAME", "neo4j"), ("PASSWORD", "unreachable"), ("DATABASE", "neo4j")):
        monkeypatch.setenv(f"TRADE_NEO4J_{key}", value)                                                                               # 실제 접속 실패를 만든다
    unreachable = TradeRepository()                                                                                                   # 접속할 수 없는 설정의 실제 Repository
    client = trade_graph_controller.shared_resources()[1]                                                                             # 같은 모의 전송 Client 를 재사용
    monkeypatch.setattr(trade_graph_controller, "shared_resources", lambda: (unreachable, client))
    forbid_oracle(monkeypatch)                                                                                                        # 대체 경로로 Oracle 이 열리면 실패
    llm.analysis = RECLASS

    with pytest.raises(Exception) as raised:                                                                                          # 조용히 다른 DB 로 답하지 않고 장애를 알린다
        answer_trade_graph_question(RECLASS_Q)
    assert "Oracle" not in str(raised.value)
    unreachable.close()


# ==============================================================
# 정상 실행에서도 관계 질문·관세 질문 모두 Oracle 세션이 한 번도 만들어지지 않는지 확인
# ==============================================================
@needs_db
def test_runtime_never_opens_an_oracle_session(llm, monkeypatch):
    forbid_oracle(monkeypatch)
    graph_result = ask(llm, RECLASS_Q, RECLASS)                                                                                       # 관계 탐색 질문
    tariff_result = ask(llm, "330499 를 한국으로 수입하면 관세율은?", TARIFF)                                                                    # 관세율 질문
    assert graph_result["status"] == "ANSWERED" and tariff_result["status"] == "ANSWERED"
    assert any(doc["id"].startswith("TARIFF:KOR:") for doc in tariff_result["documents"])                                             # 세율은 Neo4j 세번 노드에서 읽었다


# ==============================================================
# 입력·문서·출력 Guardrails 차단 종류별 응답 상태와 근거 숨김을 확인
# ==============================================================
@needs_db
@pytest.mark.parametrize(("rail_key", "rail", "reason"), [
    (("chat", "input"), "self check input", "unsafe_input"),                                                                          # 질문 입력 차단에 대응하는 모의 rail 결과
    (("documents", "input"), "self check input", "unsafe_document"),                                                                  # 검색 근거 문서 검증 차단 결과
    (("chat", "output"), "self check output", "unsafe_output"),                                                                       # 생성 답변 출력 검증 차단 결과
])                                                                                                                                    # 세 검증 시점에 같은 실행 조건을 반복 적용해 차단 종류를 비교
def test_guardrails_block_and_hide_the_graph(llm, rail_key, rail, reason):
    llm.rails[rail_key] = rail                                                                                                        # 선택한 검증 단계에 차단 응답을 준비
    result = ask(llm, RECLASS_Q, RECLASS)                                                                                             # 정책 차단 응답을 포함해 Graph 질의 실행
    assert (result["status"], result["blocked_reason"]) == ("BLOCKED", reason)                                                        # 차단 상태와 실제로 차단된 검증 단계 확인
    assert result["documents"] == [] and result["graph"] is None                                                                      # 차단 결과에서 검색 근거와 그래프 상세를 숨김


# ==============================================================
# Langfuse Client를 기록기로 바꿔 그래프 단계 메타데이터는 남고 원문은 전송되지 않는지 확인
# ==============================================================
@needs_db
def test_langfuse_metadata_has_graph_steps_without_source_text(llm, monkeypatch):
    recorded = []                                                                                                                     # 가짜 Client가 받은 추적 메타데이터만 모을 테스트 목록

    # ==============================================================
    # 실제 전송 대신 현재 Span의 메타데이터를 테스트 목록에 전달하는 기록 객체
    # ==============================================================
    class Recorder:

        # ==============================================================
        # update_current_span의 키워드 인자를 받아 메타데이터만 보관
        # ==============================================================
        def update_current_span(self, **info):
            recorded.append(info.get("metadata", {}))                                                                                 # 키워드 인자에서 metadata를 꺼내 원문 대신 요약 정보 보관

    for module in (trade_workflow_service, trade_graph_controller, trade_repository):
        monkeypatch.setattr(module, "get_client", Recorder)                                                                           # 관련 세 모듈이 추적 Client를 얻는 시점을 테스트 기록기로 교체
    result = ask(llm, RECLASS_Q, RECLASS)                                                                                             # 메타데이터가 생성되는 Agent 실행까지 요청 수행
    graph = next(item for item in recorded if item.get("agent") == "graph_agent")                                                     # Agent 식별자로 그래프 실행 기록을 선택
    assert graph["graph_status"] == "DONE" and graph["paths"] and graph["document_ids"]                                               # 그래프 상태·경로·Oracle 문서 ID 요약이 기록됨
    assert {"traversal": "reclassification"} in recorded                                                                              # 어떤 탐색 유형을 실행했는지 기록됨
    sent = json.dumps(recorded, ensure_ascii=False)                                                                                   # 한글을 유지한 JSON 문자열로 민감 원문 포함 여부 검색
    assert not any(path["relation"] in sent for path in paths(result))                                                                # 상세 그래프 관계 속성이 추적 메타데이터에 실리지 않음
    assert not any(doc["text"][:80] in sent for doc in result["documents"])                                                           # 검색 문서 원문 앞부분도 추적 메타데이터에 제외됨


# ==============================================================
# 테스트 결과 딕셔너리에 화면 필수 필드를 더해 결과 View를 렌더링
# ==============================================================
def render_page(result: dict) -> None:
    from trade_compliance_assistant.simple_project_graph.view.result_view import render_result                     # GraphRAG 화면에 전달할 실제 결과 렌더링 함수

    render_result(result | {"question": "시험 질문", "seconds": 1.0})                                                                     # 딕셔너리 병합으로 화면이 요구하는 최소 질의·시간 값을 추가


# ==============================================================
# AppTest로 GraphRAG 결과 화면이 그래프 경로 제목을 렌더링하는지 확인
# ==============================================================
@needs_db
def test_screen_shows_the_graph_paths(llm):
    from streamlit.testing.v1 import AppTest                                                                                          # GraphRAG 결과 화면의 Streamlit 렌더링을 검사할 도구

    page = AppTest.from_function(render_page, args=(ask(llm, RECLASS_Q, RECLASS),), default_timeout=60).run()                         # AppTest로 실제 Streamlit 결과 화면을 실행하고 위젯 트리 수집
    assert not page.exception, page.exception                                                                                         # 렌더링 예외가 있으면 해당 예외 정보를 실패 메시지로 출력
    assert "결정 사이의 관계 (그래프 탐색)" in [item.value for item in page.subheader]                                                            # 그래프 경로 영역의 제목이 화면에 보이는지 확인
