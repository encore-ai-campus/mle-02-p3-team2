"""복원한 결정 원문(연번 538·546·567·601·658)과 원문 누락 방어를 그래프 두 패키지에서 확인한다 (실제 Neo4j 읽기 전용).

실행: TRADE_NEO4J_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_graph_missing_body.py -q
- 2026-12-24 원천 정정으로 실제 DB 에는 원문이 없는 결정이 없다.
- 방어 시험은 실제 조회 행에서 원문 값만 비운 모의 데이터를 쓴다 (2026-12-24 사용자 승인). DB 는 바꾸지 않고 OpenAI 는 호출하지 않는다.
"""

import importlib                                                                                                  # 패키지 이름으로 같은 시험을 반복
import os                                                                                                         # 통합 시험 환경변수
import re                                                                                                         # 원문 혼입 확인

import pytest                                                                                                     # Fixture·marker

from common.query_log_config import load_project_environment                                   # Neo4j 접속 설정

BASE = "trade_compliance_assistant."
NO_BODY = [538, 546, 567, 601, 658]                                                                               # 정정 전 원문이 없던 결정 (방어 시험에서 원문을 비운다)
NEIGHBORS = [537, 539]                                                                                            # 본문이 있는 이웃 결정
BLANKS = [None, "", " \n "]                                                                                       # 원문 누락으로 판정해야 하는 값
RESTORED = {538: ("연번 538 (626쪽)", "유효"), 546: ("연번 546 (634쪽)", "삭제"), 567: ("연번 567 (654쪽)", "삭제"),
            601: ("연번 601 (691쪽)", "삭제"), 658: ("연번 658 (750쪽)", "삭제")}                                  # 원천 PDF 로 확인한 위치·상태

needs_db = pytest.mark.skipif(os.environ.get("TRADE_NEO4J_INTEGRATION") != "1",
                              reason="TRADE_NEO4J_INTEGRATION=1 일 때만 실제 Neo4j 를 조회")


@pytest.fixture(scope="module", params=["simple_graph", "simple_project_graph"])
def target(request):
    load_project_environment()
    repository = importlib.import_module(f"{BASE}{request.param}.repository.trade_repository").TradeRepository()
    workflow = importlib.import_module(f"{BASE}{request.param}.service.trade_workflow_service")
    yield repository, repository.load_policy(), workflow
    repository.close()


def documents(repository, policy, entries):
    return repository.decision_documents(policy, repository.decision_ids_by_entry(policy, entries))


def body_of(document):
    return document["text"].split("[고시 원문]\n", 1)[1]


def blank_bodies(monkeypatch, repository, value):
    """select_decisions 의 실제 결과에서 NO_BODY 결정의 원문만 value 로 바꾼 모의 데이터."""
    real = repository.select

    def select(name, parameters=None):
        rows = real(name, parameters)
        if name != "select_decisions":
            return rows
        return [{**row, "location_body": value} if row["notice_entry_no"] in NO_BODY else row for row in rows]

    monkeypatch.setattr(repository, "select", select)


@needs_db
def test_restored_decisions_are_returned_with_their_own_body(target):
    repository, policy, _ = target
    found = documents(repository, policy, list(RESTORED))

    assert [doc["id"] for doc in found] == [f"CASE:{number}" for number in RESTORED]
    for doc, (number, (locator, status)) in zip(found, RESTORED.items()):
        assert (doc["locator"], doc["decision"]["status"]) == (locator, status)
        assert body_of(doc).startswith(str(number))


@needs_db
def test_next_notice_is_not_mixed_into_the_previous_one(target):
    repository, policy, _ = target
    found = documents(repository, policy, sorted([*RESTORED, *(number - 1 for number in RESTORED)]))

    assert len(found) == 10
    assert all(len(re.findall("관세법제87조", re.sub(r"\s", "", body_of(doc)))) == 1 for doc in found)          # 문서마다 고시 문장은 하나


@needs_db
@pytest.mark.parametrize("blank", BLANKS)
def test_decisions_without_body_are_left_out(target, monkeypatch, blank):
    repository, policy, _ = target
    blank_bodies(monkeypatch, repository, blank)

    assert len(repository.decision_ids_by_entry(policy, NO_BODY)) == 5                                            # 결정 자체는 그래프에 있다
    assert documents(repository, policy, NO_BODY) == []                                                           # 본문을 만들지 않고 뺀다

    for entry in NO_BODY:
        assert documents(repository, policy, [entry]) == []


@needs_db
def test_neighbors_are_unchanged_when_mixed(target, monkeypatch):
    repository, policy, _ = target
    alone = documents(repository, policy, NEIGHBORS)
    blank_bodies(monkeypatch, repository, None)
    mixed = documents(repository, policy, [NEIGHBORS[0], *NO_BODY, NEIGHBORS[1]])

    assert [doc["id"] for doc in alone] == ["CASE:537", "CASE:539"]
    assert mixed == alone                                                                                         # 정상 결정의 내용·순서는 그대로
    assert all("[고시 원문]\n" in doc["text"] and doc["decision"]["decided_codes"] for doc in alone)


@needs_db
def test_missing_entry_is_reported_as_insufficient(target, monkeypatch):
    repository, policy, workflow = target
    blank_bodies(monkeypatch, repository, None)
    found = documents(repository, policy, [537, 538])

    assert workflow.missing_decision_notice([537, 538, 538], found) == workflow.MISSING_DECISION.format("538")
    assert workflow.missing_decision_notice([537], found) is None
    assert workflow.missing_decision_notice([], []) is None


@needs_db
def test_bundle_rows_without_body_are_left_out(target):
    repository, policy, _ = target

    if not hasattr(repository, "decision_cases"):
        pytest.skip("묶음 조회 조립은 simple_project_graph 에만 있다")
    ids = repository.decision_ids_by_entry(policy, [537, *NO_BODY])
    artifacts = policy.allowed(*repository_policy_keys())
    rows = repository.select("select_decisions", {"ids": ids, "artifact_ids": artifacts})
    blanked = [{**row, "location_body": None} if row["notice_entry_no"] in NO_BODY else row for row in rows]      # 모의 데이터

    assert len(rows) == 6 and len(repository.decision_cases(rows)) == 6
    assert [doc["id"] for doc in repository.decision_cases(blanked)] == ["CASE:537"]                              # 묶음 B·D 가 쓰는 조립 경로


def repository_policy_keys():
    service = importlib.import_module(f"{BASE}simple_project_graph.service.data_usage_service")
    return service.CLSF_DECISION, service.RAG_PATH
