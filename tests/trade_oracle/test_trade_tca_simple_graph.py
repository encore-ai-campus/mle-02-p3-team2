"""simple_graph의 Graph Agent 배정·고정 탐색·정책 차단·장애 처리와 simple 동등 경로를 확인한다. 실행 경로는 Neo4j 만 쓴다(Oracle 은 기준값 비교용).

두 환경변수가 모두 켜진 시험은 Oracle·Neo4j를 실제 읽기 전용으로 조회한다. 승인된 MockLLM은
OpenAI 응답만 대체하므로 실제 모델 답변 품질을 검증하지 않는다. 계획·Cypher·독립성의 일부는 정적 검사다.
"""

import json                                                                                                                     # 실행 로그 JSONL을 읽고 저장한 내용 검증
import os                                                                                                                       # 두 DB 통합 시험의 실행 조건 확인
import re                                                                                                                       # Cypher 위험 문장과 패키지 import 문자열 검사
from pathlib import Path                                                                                                        # simple_graph 업무 소스 경로 구성

import httpx2                                                                                                                   # 모의 HTTP 요청과 응답 생성
import pytest                                                                                                                   # Fixture·Marker·매개변수 시험·실패 조건
from openai import OpenAI                                                                                                       # 모의 전송 계층을 쓰는 SDK Client 객체
from simple_project_mocks import MockLLM                                                                                        # 승인된 응답·프롬프트·호출 이력 관리 도구

from trade_compliance_assistant.simple.controller import trade_controller as simple_controller               # 비교 기준인 비그래프 업무 Controller
from trade_compliance_assistant.simple_graph.controller import trade_graph_controller as controller          # Graph Agent 실행 진입점과 자원 조립
from trade_compliance_assistant.simple_graph.service import trade_planner_service as planner                 # 질문별 그래프 탐색을 고르는 Planner
from trade_compliance_assistant.simple_graph.service.data_usage_service import DataUsagePolicy               # 실제 정책 행을 해석하는 정책 객체
from trade_compliance_assistant.simple_graph.service.question_analysis_service import QuestionAnalysis       # 테스트가 지정하는 Planner 분석 입력 자료형
from trade_compliance_assistant.simple_graph.repository.trade_repository import TradeRepository                # 정책 차단·장애 때 호출 금지를 검사할 Neo4j Repository
from common.oracle_db_session import OracleDbSession                                                          # 실행 중 Oracle 세션이 만들어지지 않는지 감시할 Common 세션

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_graph")                                                                                                    # 정적 소스·Mapper 검사 대상
needs_db = pytest.mark.skipif(
    os.environ.get("TRADE_TCA_INTEGRATION") != "1" or os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
    reason="TRADE_TCA_INTEGRATION=1 과 TRADE_NEO4J_INTEGRATION=1 일 때만 실제 Oracle·Neo4j 를 조회")                                     # 둘 중 하나라도 꺼져 있으면 DB 접근 시험은 skip
GOODS = {"goods": "CPU 와 냉각팬 세트", "components": ["CPU", "냉각팬"], "search_query": "CPU 냉각팬 소매 세트 프로세서",
         "topics": ["classification"]}                                                                                          # 구성품 분류 검색용 분석 결과
TARIFF = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}                    # 그래프가 필요 없는 관세 검색 입력
HIERARCHY = {"hs_codes": ["847330"], "topics": ["classification"], "search_query": "컴퓨터 부분품"}                                   # HS 계층 경로 탐색용 입력
# (자연어 질문, Planner 분석 결과, 기대하는 고정 탐색 이름)
TRAVERSALS = [                                                                                                                  # 실제 고정된 Graph 탐색의 질문·분석·탐색 ID 조합
    ("연번 473 결정이 나중에 재변경 됐는지 알려줘", GOODS, "reclassification"),
    ("연번 57 과 같은 번호로 결정된 다른 사례가 있나요?", GOODS, "same_hs6"),
    ("해석에 관한 통칙 제1호를 인용한 결정 사례를 알려줘", GOODS | {"topics": ["rule", "classification"]}, "same_rule"),
    ("847330 하위 번호로 결정된 사례는?", HIERARCHY, "hs_hierarchy"),
]


# ==============================================================
# 선택한 Controller 모듈의 Client 생성 함수만 MockLLM transport로 연결
# ==============================================================
def install(monkeypatch, module) -> MockLLM:
    # 반환: 시험이 응답·프롬프트를 설정하고 검사할 MockLLM
    repository = module.create_resources()[0]                                                                                   # 선택 Controller가 실제로 조립하는 Repository를 사용
    llm = MockLLM([0.01] * 1536)                                                                                                # 고정 벡터와 응답 기록을 제공하는 승인된 모의 도구
    client = OpenAI(api_key="mock-key", max_retries=0,                                                                          # SDK Client는 유지하고 MockTransport로 HTTP만 대체
                    http_client=httpx2.Client(transport=httpx2.MockTransport(llm.handle)))
    monkeypatch.setattr(module, "shared_resources", lambda: (repository, client))                                               # 전달된 모듈에서만 Client 조립 함수를 대체
    return llm                                                                                                                  # 동일 요청의 응답 기록을 테스트에 제공


# ==============================================================
# 임시 로그 폴더와 Graph Controller 전용 모의 Client를 제공하는 Fixture
# ==============================================================
@pytest.fixture
def mock(monkeypatch, tmp_path):
    monkeypatch.setattr(controller, "trace_log_path", lambda: tmp_path / "trace.jsonl")                                                                        # 추적 기록은 임시 폴더에
    return install(monkeypatch, controller)                                                                                     # Graph Controller용 모의 Client를 Fixture 값으로 반환


# ==============================================================
# 지정 분석 결과로 Graph Controller를 실행하고 결과와 Agent 순서를 함께 반환
# ==============================================================
def ask(mock, analysis: dict, question: str) -> tuple[dict, list[str]]:
    mock.analysis = analysis                                                                                                    # Planner 입력을 문항별로 고정
    result = controller.answer_trade_graph_question(question)                                                                   # 실제 Graph Controller와 Agent 실행 흐름 수행
    return result, [entry["agent"] for entry in result["agent_log"]]                                                            # 응답과 실제 Agent 배정 순서를 함께 반환


TRAVERSAL_NAMES = ("reclassification", "same_hs6", "same_rule", "hs_hierarchy")                                              # 고정 관계 탐색 Cypher 이름


# ==============================================================
# 관계 탐색 Cypher 만 호출되면 즉시 실패하게 하고 나머지 조회는 실제로 실행
# ==============================================================
def forbid_traversals(monkeypatch) -> None:
    original = TradeRepository.select

    # ==============================================================
    # 탐색 이름이면 실패, 그 외는 실제 Neo4j 조회
    # ==============================================================
    def guarded(self, name, parameters=None):
        if name in TRAVERSAL_NAMES:
            pytest.fail("그래프를 조회했습니다")
        return original(self, name, parameters)

    monkeypatch.setattr(TradeRepository, "select", guarded)


# ==============================================================
# 질문 유형을 받아 분석 객체를 만들고 Planner의 그래프 탐색 목록을 반환
# ==============================================================
def test_graph_runs_only_for_relationship_questions():
    # ==============================================================
    # 질문 분석 키워드로 QuestionAnalysis를 만들고 고정 탐색 계획을 반환
    # ==============================================================
    def plan(question, **analysis):
        return planner.make_plan(QuestionAnalysis(**analysis), 0, question)                                                     # 딕셔너리 언패킹으로 분석 필드를 만들고 결정 계획 계산

    assert plan("립스틱은 어떻게 분류되나요?", topics=["classification"])["graph"] == []                                                    # 일반 분류 질문만으로 관계 탐색을 추가하지 않음
    assert plan("화장품 관세율이 바뀌었나요?", topics=["tariff"], hs_codes=["330499"])["graph"] == []                                       # 관세율 변경 질문도 그래프 대상이 아님
    assert plan("이 물품의 주요 기능은?", topics=["classification"])["graph"] == []                                                      # 관계를 묻지 않는 일반 질문은 탐색을 생략
    for question, analysis, name in TRAVERSALS:                                                                                 # 사전 정의된 관계 질문별 고정 탐색을 확인
        assert name in planner.graph_traversals(question, QuestionAnalysis(**analysis)), question                               # 분석 필드를 객체로 풀어 기대 탐색 이름이 선택되는지 확인


# ==============================================================
# 고정 탐색 네 종류가 Oracle 원문 ID·답변 근거·요청별 추적 JSONL에 연결되는지 확인
# ==============================================================
@needs_db
@pytest.mark.parametrize(("question", "analysis", "name"), TRAVERSALS, ids=[name for *_, name in TRAVERSALS])
def test_each_fixed_traversal_leads_to_oracle_evidence(mock, question, analysis, name):
    result, agents = ask(mock, analysis, question)                                                                              # 동일한 입력의 검색 결과와 Agent 실행 로그 수집
    step = next(step for step in result["graph"]["traversals"] if step["name"] == name)                                         # 해당 고정 탐색 단계의 State 결과 선택
    ids = {doc["id"] for doc in result["documents"]}                                                                            # 최종 답변으로 전달되는 Oracle 문서 ID 집합
    assert "graph_agent" in agents and agents.index("graph_agent") < agents.index("answer_agent")                               # 그래프 검색이 답변 생성 전에 배정되는지 확인
    assert step["paths"] and any(path["evidence_id"] for path in step["paths"])                                                 # 탐색 경로와 원문 근거 연결이 모두 존재
    assert {path["evidence_id"] for path in step["paths"] if path["evidence_id"]} <= ids                                        # 근거는 Oracle 에서 읽은 것
    assert result["status"] == "ANSWERED" and set(result["cited_ids"]) <= ids and result["request_id"]                          # 인용 ID는 실제 원문 검색 문서 ID 안에 있어야 함
    prompt = mock.prompts["answer"][-1]                                                                                         # 최종 답변 Agent에 전달한 마지막 프롬프트
    assert "[결정 사이의 관계]" in prompt                                                                                              # 탐색한 관계 정보가 답변 입력에 전달됐는지 확인
    record = json.loads(controller.trace_log_path().read_text(encoding="utf-8").splitlines()[-1])                      # 임시 로그의 마지막 요청 추적 행을 JSON으로 복원
    assert record["request_id"] == result["request_id"] and record["graph"]["traversals"] and record["agents"]                  # 요청 ID·그래프 단계·Agent 기록이 한 추적에 포함


# ==============================================================
# 재분류 그래프 경로를 확정 변경이 아닌 후보로 표시하는지 확인
# ==============================================================
@needs_db
def test_reclassification_is_reported_as_a_candidate_not_a_confirmed_change(mock):
    result, _ = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")                                                                  # 후보가 포함될 수 있는 실제 그래프 질의 흐름
    paths = result["graph"]["traversals"][0]["paths"]                                                                           # 첫 탐색 단계에서 찾은 관계 경로 목록
    found = next(path for path in paths if path["entry_no"] == 660)                                                             # 후속 연결로 언급되는 연번 660 경로 선택
    assert found["confirmed"] is False and "확정된 법적 변경 이력이 아니다" in found["relation"]                                             # 관계 후보를 법적 확정 이력으로 표기하지 않음
    assert any("확정된 법적 변경 이력이 아닙니다" in notice for notice in result["notices"])                                                  # 후보라는 사용자 안내도 결과에 포함


# ==============================================================
# 관세율 질문은 그래프 저장소를 조회하지 않고 기존 Agent 경로만 실행하는지 확인
# ==============================================================
@needs_db
def test_tariff_question_does_not_touch_the_graph(mock, monkeypatch):
    forbid_traversals(monkeypatch)                                                                                              # 관세 질문에서 관계 탐색이 호출되면 즉시 실패
    result, agents = ask(mock, TARIFF, "330499 를 한국으로 수입하면 관세율은?")                                                              # 관계 탐색이 불필요한 관세 질문 처리
    assert agents == ["planner", "data_agent", "answer_agent", "code_check"] and result["graph"] is None                        # 그래프 저장소는 조회하지 않고 기존 Agent 흐름만 사용


# ==============================================================
# 실제 정책 행을 읽어 지정 자료 종류의 graph_allowed 값만 메모리에서 끈다
# ==============================================================
def without_graph(monkeypatch, kinds: set[str]) -> None:
    # 반환: monkeypatch로 저장소의 정책 조회를 바꾸며 DB 행은 수정하지 않는다
    repository = controller.create_resources()[0]                                                                               # Controller에서 정책 저장소를 실제 구성
    rows = repository.select("select_usage_policy")                                                                             # 정책 Mapper로 읽기 전용 행 목록 수신
    changed = [row | {"graph_allowed": 0} if row["data_kind_cd"] in kinds else row for row in rows]                             # 지정 종류만 사본 값으로 그래프 허용 비트를 끔
    monkeypatch.setattr(repository, "load_policy", lambda: DataUsagePolicy(changed))                                            # 실제 DB는 두지 않고 Fixture 동안 메모리 정책 사용


# ==============================================================
# Graph 경로에 허용되지 않은 자료는 Neo4j 탐색 전에 걸러지는지 확인
# ==============================================================
@needs_db
def test_sources_not_allowed_for_graph_are_not_traversed(mock, monkeypatch):
    without_graph(monkeypatch, {"CLSF_DECISION"})                                                                               # 결정 자료의 Graph 사용만 메모리에서 제한
    result, _ = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")                                                                  # 제한 정책으로 관계 질문을 처리
    assert result["graph"]["status"] == "RESTRICTED" and result["graph_documents"] == []                                        # Neo4j 결과 없이 제한 상태와 빈 그래프 문서 반환


# ==============================================================
# 경로 중간의 규칙 원천이 금지되면 해당 관계 경로도 결과에서 빠지는지 확인
# ==============================================================
@needs_db
def test_restricted_rule_source_cannot_be_reached_through_a_path(mock, monkeypatch):
    without_graph(monkeypatch, {"RULE_DOC"})                                                                                    # 규칙 문서 종류의 Graph 사용만 시험용으로 제한
    result, _ = ask(mock, TRAVERSALS[2][1], TRAVERSALS[2][0])                                                                   # 규칙 인용 관계를 묻는 등록 질문 처리
    step = result["graph"]["traversals"][0]                                                                                     # 첫 번째 고정 탐색 단계에서 결과 확인
    assert step["name"] == "same_rule" and step["paths"] == []                                                                  # 금지된 중간 자료가 관계 경로에 노출되지 않음


# ==============================================================
# 정책 조회 예외가 그래프 조회 전에 전파되고 이후 저장소 조회가 없음을 확인
# ==============================================================
@needs_db
def test_policy_failure_blocks_graph_search(mock, monkeypatch):
    repository = controller.create_resources()[0]                                                                               # 정책 조회 예외를 설치할 실제 객체 조립 Repository

    # ==============================================================
    # 정책 조회 실패를 재현하는 지역 함수; 예외 종류와 메시지를 기대 조건으로 고정
    # ==============================================================
    def broken():
        raise RuntimeError("정책 조회 실패")                                                                                          # 정책을 확인할 수 없으면 그래프 검색 전 실패해야 함

    monkeypatch.setattr(repository, "load_policy", broken)                                                                      # 정책 조회를 실패 콜백으로 바꿈
    forbid_traversals(monkeypatch)                                                                                              # 정책 확인 실패 시 관계 탐색 Cypher가 실행되지 않도록 감시
    mock.analysis = GOODS                                                                                                       # 외부 모델 대신 고정 분석 결과를 사용

    with pytest.raises(RuntimeError):                                                                                           # 정책 조회 장애는 묵살하거나 허용으로 바꾸지 않고 전파
        controller.answer_trade_graph_question("연번 473 결정이 나중에 재변경 됐는지 알려줘")                                                    # 실패가 그래프 조회보다 먼저 발생하는지 검사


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
def test_traversal_failure_does_not_fall_back_to_oracle(mock, monkeypatch):
    forbid_oracle(monkeypatch)                                                                                                  # Oracle 전환·접속이 생기면 실패
    original = TradeRepository.select

    # ==============================================================
    # 관계 탐색 Cypher 만 연결 장애로 실패시키고 검색·정책 조회는 실제 Neo4j 로 실행
    # ==============================================================
    def broken(self, name, parameters=None):
        if name in TRAVERSAL_NAMES:
            raise ConnectionError("연결 장애 재현")
        return original(self, name, parameters)

    monkeypatch.setattr(TradeRepository, "select", broken)
    result, agents = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")                                                             # 탐색 실패 상황의 질문 처리
    assert result["graph"]["status"] == "FAILED" and result["graph_documents"] == []                                            # 그래프 실패 상태와 빈 그래프 자료 반환
    assert result["status"] == "ANSWERED" and "graph_agent" in agents                                                           # Graph Agent가 실패를 기록해도 Neo4j 근거 답변은 남음
    assert any("그래프 탐색에 실패" in gap for gap in result["gaps"])                                                                   # 그래프 실패를 결과 공백 안내에 명시


# ==============================================================
# Neo4j 에 접속할 수 없으면 Oracle 로 전환하지 않고 예외로 끝나는지 확인
# ==============================================================
@needs_db
def test_unreachable_neo4j_raises_without_oracle_fallback(mock, monkeypatch):
    for key, value in (("URI", "bolt://127.0.0.1:1"), ("USERNAME", "neo4j"), ("PASSWORD", "unreachable"),
                       ("DATABASE", "neo4j")):
        monkeypatch.setenv(f"TRADE_NEO4J_{key}", value)                                                                         # 실제 접속 실패를 만든다
    unreachable = TradeRepository()                                                                                             # 접속할 수 없는 설정의 실제 Repository
    client = controller.shared_resources()[1]                                                                                   # 같은 OpenAI Client 를 재사용
    monkeypatch.setattr(controller, "shared_resources", lambda: (unreachable, client))
    forbid_oracle(monkeypatch)                                                                                                  # 대체 경로로 Oracle 이 열리면 실패
    mock.analysis = GOODS

    with pytest.raises(Exception) as raised:                                                                                    # 조용히 다른 DB 로 답하지 않고 장애를 알린다
        controller.answer_trade_graph_question("연번 473 결정이 나중에 재변경 됐는지 알려줘")
    assert "Oracle" not in str(raised.value)
    unreachable.close()


# ==============================================================
# 정상 실행에서도 관계 질문·관세 질문 모두 Oracle 세션이 한 번도 만들어지지 않고 Cypher 가 실행되는지 확인
# ==============================================================
@needs_db
def test_runtime_never_opens_an_oracle_session(mock, monkeypatch):
    forbid_oracle(monkeypatch)
    graph_result, _ = ask(mock, GOODS, "연번 473 결정이 나중에 재변경 됐는지 알려줘")                                                       # 관계 탐색 질문
    tariff_result, _ = ask(mock, TARIFF, "330499 를 한국으로 수입하면 관세율은?")                                                         # 관세율 질문
    assert graph_result["status"] == "ANSWERED" and tariff_result["status"] == "ANSWERED"
    assert any(doc["id"].startswith("TARIFF:KOR:") for doc in tariff_result["documents"])                                       # 세율은 Neo4j 세번 노드에서 읽었다


# ==============================================================
# 관계가 필요 없는 질문은 Graph Agent를 생략하고 Simple 실행 결과와 일치하는지 비교
# ==============================================================
@needs_db
@pytest.mark.parametrize(("analysis", "question"), [
    (TARIFF, "330499 를 한국으로 수입하면 관세율은?"),
    (GOODS, "CPU 와 냉각팬 세트는 어떻게 분류되나요?"),
    (GOODS | {"importers": ["KOR"], "topics": ["classification", "tariff"]}, "CPU 와 냉각팬 세트의 번호와 관세율은?"),
])
def test_questions_without_relationships_behave_like_simple(mock, monkeypatch, analysis, question):
    result, agents = ask(mock, analysis, question)                                                                              # Graph 패키지에서 관계 없는 질문을 처리
    base = install(monkeypatch, simple_controller)                                                                              # 같은 Mock 응답을 비그래프 기준 Controller에도 연결
    base.analysis = analysis                                                                                                    # 양쪽에 동일한 질문 분석 결과 주입
    expected = simple_controller.TradeController().run(question)                                                                # Simple 기준 실행 결과를 비교값으로 계산

    # 사용자 결과에 영향을 주는 공통 필드가 양쪽 구현에서 모두 같은지 하나씩 대조한다.
    for key in ("status", "documents", "hs_candidates", "gaps", "restrictions", "notices", "answer"):                           # 사용자 결과에 영향을 주는 필드만 비교
        assert result[key] == expected[key], key                                                                                # 두 구현의 상태·근거·안내·답변이 같은지 필드별 검증
    assert agents == [entry["agent"] for entry in expected["agent_log"]]                                                        # 그래프 없는 질문의 Agent 순서도 동일
    assert mock.prompts["answer"] == base.prompts["answer"]                                                                     # 최종 답변 입력 문맥이 그래프 없는 경우 동일


# ==============================================================
# Cypher Mapper의 쓰기 명령 부재와 패키지 간 import 독립성을 정적으로 검사
# ==============================================================
def test_package_uses_only_read_cypher_and_no_other_project():
    cypher = (PACKAGE / "repository" / "trade_repository.cypher").read_text(encoding="utf-8")                             # Neo4j Repository가 쓰는 Mapper 파일을 정적으로 읽음
    code = "\n".join(line for line in cypher.splitlines() if not line.startswith("//"))                                         # 설명 주석 행을 제외한 실행 Cypher만 결합
    assert not re.search(r"\b(CREATE|MERGE|DELETE|SET|REMOVE|DROP)\b", code, re.I)                                              # 검사 대상 Mapper에 그래프 변경 명령이 없는지 확인

    for path in PACKAGE.rglob("*.py"):                                                                                          # 업무 패키지 내부 소스를 실행 없이 순회
        text = path.read_text(encoding="utf-8")                                                                                 # import 문자열 검사에 쓸 파일 본문
        assert not re.search(r"(from|import)\s+\S*(trade_compliance_assistant\.|\.\.)simple(_project\w*)?\b", text), path.name  # 다른 Simple 계열을 직접 참조하는 import를 소스 문자열에서 검사
        assert not any(word in text for word in ("nemoguardrails", "with_structured_output(cypher")), path.name     # Project 전용 기능 및 LLM Cypher 생성을 배제
        assert not re.search(r"oracle_db_session|oracledb|OracleDbSession|\.sql\b", text), path.name                                  # 실행 코드가 Oracle 세션이나 SQL 파일을 쓰지 않음
