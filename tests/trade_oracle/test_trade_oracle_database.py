"""실제 Oracle(읽기 전용) 통합 테스트. 유료 API 를 쓰지 않는다. 스키마 생성·적재 뒤에 실행한다.

실행: TRADE_ORACLE_INTEGRATION=1 uv run pytest tests/trade_oracle -q
"""

import os

import numpy as np
import pytest

from trade_compliance_assistant.data_pipeline.verify_graph import build_expected
from trade_compliance_assistant.simple_project.config import PROJECT_ROOT
from trade_compliance_assistant.simple_project.question_analysis_service import QuestionAnalysis
from trade_compliance_assistant.simple_project.trade_repository import TradeRepository
from trade_compliance_assistant.simple_project.trade_search_service import TradeSearchService

pytestmark = pytest.mark.skipif(os.getenv("TRADE_ORACLE_INTEGRATION") != "1", reason="TRADE_ORACLE_INTEGRATION=1 일 때만 실행")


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


def test_graph_source_keys_are_consistent():
    nodes, relationships = build_expected()
    assert len(nodes["TC_HS"]) > 20_000
    assert sum(len(keys) for keys in nodes.values()) == len(set().union(*nodes.values()))   # 라벨 사이 KEY 중복 없음
    assert all(relationships.values())


def test_vector_search_returns_the_document_itself_first(repository):
    assert repository.embedded_kinds() == {"case", "origin_rule", "measure"}
    path = PROJECT_ROOT / "data" / "trade_compliance_assistant_postgresql" / "vector_index.npz"

    if not path.exists():
        pytest.skip("재사용한 로컬 색인 파일이 없는 환경")

    with np.load(path, allow_pickle=False) as index:
        doc_id, vector = index["ids"][0].item(), index["vectors"][0].tolist()
    kind = {"CASE": "case", "PSR": "origin_rule", "MEASURE": "measure"}[doc_id.split(":")[0]]
    assert repository.search_ids_by_vector(vector, [kind], 3)[0] == doc_id
