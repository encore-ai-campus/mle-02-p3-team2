"""실제 PostgreSQL(읽기 전용) 통합 테스트. 유료 API 를 쓰지 않는다.

실행: TRADE_DB_INTEGRATION=1 uv run pytest tests/trade -q
"""

import os

import pytest

from trade_compliance_assistant_postgresql.data_pipeline.load_graph import build_graph
from trade_compliance_assistant_postgresql.simple.question_analysis_service import QuestionAnalysis
from trade_compliance_assistant_postgresql.simple.trade_repository import TradeRepository
from trade_compliance_assistant_postgresql.simple.trade_search_service import TradeSearchService

pytestmark = pytest.mark.skipif(os.getenv("TRADE_DB_INTEGRATION") != "1", reason="TRADE_DB_INTEGRATION=1 일 때만 실행")


@pytest.fixture(scope="module")
def repository():
    repository = TradeRepository()
    yield repository
    repository.close()


def test_reference_data(repository):
    assert len(repository.countries) == 12
    assert len(repository.agreements) == 9


def test_tariff_document_keeps_raw_text_and_source(repository):
    document = repository.tariff_document("VNM", "330499")
    assert document["id"] == "TARIFF:VNM:330499"
    assert document["rates"] and all(rate["raw"] for rate in document["rates"])
    assert "원문" in document["text"]
    assert document["source"]["title"]
    assert repository.tariff_document("VNM", "999999") is None


def test_lookup_reports_missing_data_instead_of_guessing(repository):
    search = TradeSearchService(None, repository)                    # 정확 조회는 API 를 쓰지 않는다
    analysis = QuestionAnalysis(hs_codes=["330499"], product_terms=[], importers=[], unsupported_countries=["태국"],
                                agreements=[], topics=["tariff"])
    documents, gaps = search.lookup(analysis, [("330499", "330499")], {"tariff"})
    assert not [doc for doc in documents if doc["kind"] == "tariff"]
    assert any("태국" in gap for gap in gaps)


def test_lookup_returns_tariff_and_origin_rules_for_country(repository):
    search = TradeSearchService(None, repository)
    analysis = QuestionAnalysis(hs_codes=["330499"], product_terms=[], importers=["VNM"], unsupported_countries=[],
                                agreements=[], topics=["tariff"])
    documents, _ = search.lookup(analysis, [("330499", "330499")], {"tariff"})
    kinds = {doc["kind"] for doc in documents}
    assert {"tariff", "origin_rule"} <= kinds


def test_graph_source_is_consistent():
    nodes, relationships, skipped = build_graph()
    keys = [row["key"] for rows in nodes.values() for row in rows]
    assert len(keys) == len(set(keys))                               # KEY 중복 없음
    assert len(nodes["TC_HS"]) > 20_000
    known = set(keys)

    for rows in relationships.values():
        assert all(row["source"] in known and row["target"] in known for row in rows)
    assert sum(skipped.values()) < 100                               # 끝 노드가 없는 관계는 소수 (현재 7)
