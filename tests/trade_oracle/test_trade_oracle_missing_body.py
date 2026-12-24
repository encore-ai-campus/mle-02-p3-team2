"""Oracle 두 패키지가 원문이 없는 결정을 목차 글 없이 근거에서 빼는지 확인한다 (실제 Oracle 읽기 전용).

실행: TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_oracle_missing_body.py -q
- 2026-12-24 원천 정정으로 실제 DB 에는 원문이 없는 결정이 없다.
- 방어 시험은 실제 데이터에서 원문 값이나 위치 종류만 바꾼 모의 데이터를 쓴다 (2026-12-24 사용자 승인). DB 는 바꾸지 않고 OpenAI 는 호출하지 않는다.
"""

import importlib                                                                                                  # 패키지 이름으로 같은 시험을 반복
import json                                                                                                       # 결정 ID 바인드
import os                                                                                                         # 통합 시험 환경변수
from pathlib import Path                                                                                          # 패키지의 SQL 파일 위치

import pytest                                                                                                     # Fixture·marker

from common.query_log_config import load_project_environment                                   # Oracle 접속 설정

BASE = "trade_compliance_assistant."
NO_BODY = [538, 546, 567, 601, 658]                                                                               # 정정 전 원문이 없던 결정 (방어 시험에서 원문을 비운다)
BLANKS = [None, "", " \n "]                                                                                       # 원문 누락으로 판정해야 하는 값
LOCATION = "TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L "                                                            # select_decisions 의 결정 위치 JOIN
PAGE_LOCATION = ("(SELECT DOC_ID, LOC_NO, 'PAGE' AS LOC_KIND, START_OFFSET, END_OFFSET, SOURCE_LOCATOR, SOURCE_ARTIFACT_ID "
                 "FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC) L ")                                               # 위치가 쪽(목차)인 모의 데이터

needs_db = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                              reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


@pytest.fixture(scope="module", params=["simple", "simple_project"])
def target(request):
    load_project_environment()
    repository = importlib.import_module(f"{BASE}{request.param}.repository.trade_repository").TradeRepository()
    workflow = importlib.import_module(f"{BASE}{request.param}.service.trade_workflow_service")
    policy = repository.load_policy()
    ids = repository.decision_ids_by_entry(policy, list(range(1, 686)))
    documents = repository.decision_documents(policy, ids)
    yield repository, policy, workflow, documents
    repository.close()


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
def test_table_of_contents_is_never_shown_as_decision_text(target):
    *_, documents = target

    assert len(documents) == 685                                                                                  # 정정 후 모든 연번에 원문이 있다
    assert all(doc["text"].split("[고시 원문]\n", 1)[1].strip() for doc in documents)
    assert not [doc["id"] for doc in documents if "고시번호" in doc["text"] and "비고" in doc["text"][:600]]


@needs_db
@pytest.mark.parametrize("blank", BLANKS)
def test_entries_without_body_are_left_out_and_reported(target, monkeypatch, blank):
    repository, policy, workflow, _ = target
    blank_bodies(monkeypatch, repository, blank)
    ids = repository.decision_ids_by_entry(policy, [537, *NO_BODY])
    found = repository.decision_documents(policy, ids)

    assert len(ids) == 6 and [doc["id"] for doc in found] == ["CASE:537"]
    assert workflow.missing_decision_notice([537, 538, 538], found) == workflow.MISSING_DECISION.format("538")


@needs_db
def test_sql_returns_no_body_for_page_locations(target):
    """패키지의 실제 select_decisions 문장에서 위치 테이블만 모의 데이터로 바꿔 읽기 전용으로 실행한다."""
    from trade_compliance_assistant.tools.data_pipeline.oracle_connection import connect

    repository, policy, _, documents = target
    package = type(repository).__module__.split(".")[-3]
    service = importlib.import_module(f"{BASE}{package}.service.data_usage_service")
    path = Path(__file__).resolve().parents[2] / "src/trade_compliance_assistant" / package
    text = (path / "repository/trade_repository.sql").read_text(encoding="utf-8")
    statement = text.split("-- name: select_decisions\n", 1)[1].split("-- name:", 1)[0].strip().rstrip(";")
    binds = {"IDS_JSON": json.dumps(repository.decision_ids_by_entry(policy, NO_BODY)),
             "ARTIFACT_IDS_JSON": json.dumps(list(policy.allowed(service.CLSF_DECISION, service.RAG_PATH)))}

    assert statement.count(LOCATION) == 1
    with connect() as connection:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")

        def bodies(sql):
            cursor.execute(sql, binds)
            column = [item[0] for item in cursor.description].index("LOCATION_BODY")
            return [None if row[column] is None else "본문" for row in cursor.fetchall()]

        assert bodies(statement) == ["본문"] * 5                                                                   # 지금 데이터는 원문이 있다
        assert bodies(statement.replace(LOCATION, PAGE_LOCATION)) == [None] * 5                                    # 쪽 위치면 목차 글 대신 NULL
    if package == "simple_project":
        assert text.count("CASE WHEN L.LOC_KIND <> 'PAGE' THEN") == 2                                              # 묶음 조회에도 같은 방어가 있다
