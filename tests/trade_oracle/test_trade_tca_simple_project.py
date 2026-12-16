"""simple_project 의 데이터·검색 계층 검증. 기준은 simple 의 실제 결과다.

실제 Oracle 은 TRADE_TCA_INTEGRATION=1 일 때만 읽기 전용으로 조회하고, 유료 API 는 부르지 않는다.
  - 벡터 검색 비교: 저장돼 있는 청크 임베딩 하나를 질의 벡터로 쓴다.
  - 실행 흐름이 필요한 비교: OpenAI 요청만 모의 응답으로 바꾼다 (simple_project_mocks.py).
두 프로젝트는 서로 import 하지 않고, 결과 비교는 이 시험에서만 한다.
"""

import os
import re
import sys
from pathlib import Path

import pytest

from trade_compliance_assistant.simple import data_usage_service as simple_usage
from trade_compliance_assistant.simple import trade_search_service as simple_search
from trade_compliance_assistant.simple.trade_controller import TradeController as SimpleController
from trade_compliance_assistant.simple.question_analysis_service import (
    QuestionAnalysis as SimpleAnalysis)
from trade_compliance_assistant.simple.trade_repository import TradeRepository as SimpleRepository
from trade_compliance_assistant.simple_project import trade_search_service as project_search
from trade_compliance_assistant.simple_project.data_usage_service import (
    CLSF_DECISION, HS_CODE, RAG_PATH, RULE_DOC, SQL_PATH, TARIFF_RATE, DataUsagePolicy)
from trade_compliance_assistant.simple_project.question_analysis_service import QuestionAnalysis
from trade_compliance_assistant.simple_project.trade_controller import (TradeController,
                                                                                          answer_trade_question)
from trade_compliance_assistant.simple_project.trade_repository import TradeRepository

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project")
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


def read_only_cursor():
    """시험이 직접 확인할 때 쓰는 읽기 전용 접속 (ACADEMY_USER)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "database" / "oracle" / "tools"))
    from oracle_connect import connect_app

    connection = connect_app()
    cursor = connection.cursor()
    cursor.execute("SET TRANSACTION READ ONLY")
    return connection, cursor


# ==============================================================
# DB 없이 확인
# ==============================================================
def test_no_reference_to_the_old_tables_remains():
    for path in [*PACKAGE.glob("*.py"), *PACKAGE.glob("*.sql")]:
        assert not re.search(r"\bTC_[A-Z]", path.read_text(encoding="utf-8")), path.name


def test_unconnected_search_techniques_are_refused():
    with pytest.raises(NotImplementedError):
        TradeController().answer("330499 를 한국으로 수입하면 관세율은?", technique="crag")
    assert answer_trade_question.__name__ == "answer_trade_question"   # 화면·평가가 부르는 진입점은 유지


# ==============================================================
# 실제 Oracle (읽기 전용)
# ==============================================================
@pytest.fixture(scope="module")
def repositories():
    pair = SimpleRepository(), TradeRepository()
    yield pair
    for repository in pair:
        repository.close()


@pytest.fixture(scope="module")
def rows(repositories):
    return repositories[1].select("select_usage_policy")


def changed(rows: list[dict], kind: str, usage: str) -> DataUsagePolicy:
    """DB 는 그대로 두고, 읽어 온 판정의 다음 순번을 하나 더한 것처럼 만든 정책."""
    return DataUsagePolicy(rows + [{**item, "usage_no": item["usage_no"] + 1, "data_usage_cd": usage}
                                   for item in rows if item["data_kind_cd"] == kind])


def services(repositories, policies=(None, None)):
    return (simple_search.TradeSearchService(None, repositories[0], policies[0]),
            project_search.TradeSearchService(None, repositories[1], policies[1]))


@needs_oracle
def test_every_sql_statement_parses_on_the_current_schema():
    text = (PACKAGE / "trade_repository.sql").read_text(encoding="utf-8")
    parts = re.split(r"^--\s*name:\s*(\w+)\s*$", text, flags=re.M)
    names = parts[1::2]
    assert len(names) >= 10

    connection, cursor = read_only_cursor()

    with connection:

        for name, sql in zip(names, parts[2::2]):
            cursor.parse(sql.strip().rstrip(";"))                     # 실행하지 않고 문법·객체·컬럼만 확인


@needs_oracle
def test_policy_verdicts_match_simple(repositories):
    mine, theirs = repositories[1].load_policy(), repositories[0].load_policy()
    assert mine.signature == theirs.signature
    kinds = {kind for _, kind in mine.entries}

    for kind in kinds:
        for path in (SQL_PATH, RAG_PATH):
            assert mine.allowed(kind, path) == theirs.allowed(kind, path), (kind, path)
    assert repositories[1].supported_territories(mine) == {"KOR"}
    assert simple_usage.TARIFF_RATE == TARIFF_RATE


@needs_oracle
@pytest.mark.parametrize("question", [
    "330499 를 한국으로 수입하면 관세율은?",
    "871500 을 한국으로 수입하면 관세율은?",
    "330499 를 베트남에 수출하면 관세율은?",
    "330499 를 미국과 인도에 수출하면 관세율은?",
    "2025-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?",
    "2027-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?",
])
def test_tariff_questions_give_the_same_result_as_simple(repositories, mock_llm, question):
    mock_llm.fail("QuestionAnalysis")                              # 두 쪽 모두 코드 규칙으로 분석
    theirs = SimpleController().respond(services(repositories)[0], None, question, True, lambda step: None)
    mine = answer_trade_question(question, search_only=True)
    tariffs = [[doc for doc in result["documents"] if doc["kind"] == "tariff"] for result in (mine, theirs)]
    assert tariffs[0] == tariffs[1]
    territory = [[item for item in result["restrictions"] if item["territory"]] for result in (mine, theirs)]
    assert territory[0] == territory[1]
    assert mine["gaps"] == theirs["gaps"] and mine["reference"] == theirs["reference"]
    assert all(doc["id"].startswith("TARIFF:KOR:") for doc in tariffs[0])


def without_goods(document: dict) -> dict:
    """짝짓기 구역과 그 값을 뺀 문서."""
    text = re.sub(r"\n\[품목별 변경 후 번호[^\n]*(\n[①-⑳][^\n]*)+", "", document["text"])
    decision = {key: value for key, value in document["decision"].items() if key != "goods"}
    return document | {"text": text, "decision": decision}


@needs_oracle
def test_search_and_evidence_match_simple(repositories):
    theirs, mine = services(repositories)
    assert [chunk["chunk_id"] for chunk in mine.corpus.chunks] == [chunk["chunk_id"] for chunk in theirs.corpus.chunks]
    assert mine.corpus.headings == theirs.corpus.headings

    connection, cursor = read_only_cursor()

    with connection:
        cursor.execute("SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK "
                       "WHERE EMBEDDING IS NOT NULL ORDER BY DOC_ID, SEM_CHUNK_NO FETCH FIRST 1 ROWS ONLY")
        vector = list(cursor.fetchone()[0])

    for query, kind in (("픽업트럭 트럭캠퍼 적재", project_search.CASE_KIND),
                        ("소매용 세트 본질적 특성", project_search.RULE_KIND)):
        found = mine.search(query, vector, kind)
        assert found and found == theirs.search(query, vector, kind)
        assert any(hit["vector_rank"] for hit in found) and any(hit["keyword_rank"] for hit in found)

    hits = mine.search("픽업트럭 트럭캠퍼 적재", vector, project_search.CASE_KIND)
    cases = mine.case_documents(QuestionAnalysis(entry_numbers=[193, 57]), hits)
    # simple_project 만 ①·② 품목·번호 짝을 덧붙인다. 그 구역을 빼면 simple 과 같아야 한다
    assert [without_goods(case) for case in cases] == theirs.case_documents(SimpleAnalysis(entry_numbers=[193, 57]), hits)
    assert {"CASE:193", "CASE:57"} <= {case["id"] for case in cases}
    question = "통칙 제3호와 제16부 주 제2호를 알려줘"
    rules = mine.rule_documents(question, cases, [], 2)
    assert rules and rules == theirs.rule_documents(question, cases, [], 2)


@needs_oracle
def test_restricted_sources_are_left_out_of_search(repositories, rows):
    repository = repositories[1]
    policy = DataUsagePolicy(rows)

    for kind in ("FIXED_CHUNK", "STANDARD_ITEM", "STRATEGIC", "TRADE_MEASURE"):
        assert policy.allowed(kind, SQL_PATH) == []
    before = project_search.TradeSearchService(None, repository, policy).corpus

    blocked = changed(rows, CLSF_DECISION, "NOT_USE")
    after = project_search.TradeSearchService(None, repository, blocked).corpus      # 정책이 바뀌면 다시 만든다
    assert after is not before
    assert {chunk["document_kind"] for chunk in after.chunks} == {project_search.RULE_KIND}
    assert repository.search_chunks_by_vector(blocked, [0.01] * 1536, project_search.CASE_KIND, 5) == []
    assert repository.decision_ids_by_entry(blocked, [193]) == []
    assert repository.load_hs_headings(changed(rows, HS_CODE, "REVIEW")) == []
    assert repository.load_chunks(changed(rows, RULE_DOC, "NOT_USE")) != []
    assert repository.rates_for(changed(rows, TARIFF_RATE, "NOT_USE"), ["KOR"], ["330499"]) == {}
