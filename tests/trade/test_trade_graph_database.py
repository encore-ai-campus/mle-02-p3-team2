"""적재된 Neo4j 와 PostgreSQL 의 통합 테스트 (둘 다 읽기만, 유료 API 없음).

실행: TRADE_NEO4J_INTEGRATION=1 uv run pytest tests/trade -q
"""

import os

import pytest

from trade_compliance_assistant_postgresql.data_pipeline.load_graph import GraphDatabaseAccess, build_graph, verify
from trade_compliance_assistant_postgresql.simple_graph.trade_graph_repository import TradeGraphRepository
from trade_compliance_assistant_postgresql.simple_graph.trade_graph_search_service import TradeGraphSearchService
from trade_compliance_assistant_postgresql.simple_graph.trade_repository import TradeRepository

pytestmark = pytest.mark.skipif(os.getenv("TRADE_NEO4J_INTEGRATION") != "1",
                                reason="TRADE_NEO4J_INTEGRATION=1 일 때만 실행")


@pytest.fixture(scope="module")
def search():
    repository, graph = TradeRepository(), TradeGraphRepository()
    yield TradeGraphSearchService(None, repository, graph)               # 관계 탐색은 API 를 쓰지 않는다
    repository.close()
    graph.close()


def retrieval(hs_codes, topics, importers=(), agreements=()) -> dict:
    """retrieve() 반환값 중 관계 확장이 읽는 부분."""
    return {"documents": [], "gaps": [], "hs_codes": list(hs_codes),
            "analysis": {"importers": list(importers), "agreements": list(agreements), "topics": list(topics)}}


def paths_of(result: dict, kind: str) -> list[dict]:
    return [path for path in result["graph_paths"] if path["kind"] == kind]


def assert_paths_are_grounded(result: dict) -> None:
    ids = {doc["id"] for doc in result["documents"]}
    assert all(set(path["ids"]) <= ids for path in result["graph_paths"])   # 경로가 인용하는 ID 는 근거에 있다


def test_graph_matches_postgresql():
    nodes, relationships, _ = build_graph()
    graph = GraphDatabaseAccess()

    try:
        assert verify(nodes, relationships, graph)
    finally:
        graph.close()


def test_hierarchy_path_runs_from_chapter_to_subheadings(search):
    result = search.expand(retrieval(["330499"], ["classification"]))
    [path] = paths_of(result, "hierarchy")
    assert "HS 33 " in path["text"] and "HS 3304 " in path["text"] and "HS 330499" in path["text"]
    assert "하위 세번" in path["text"]
    assert_paths_are_grounded(result)


def test_agreement_path_is_limited_to_the_requested_country(search):
    result = search.expand(retrieval(["330499"], ["tariff"], importers=["VNM"]), multihop=False)
    paths = paths_of(result, "agreement")
    assert paths and all("베트남" in path["text"] for path in paths)
    assert {"FTA:KORVN", "FTA:RCEP"} <= {doc_id for path in paths for doc_id in path["ids"]}
    assert_paths_are_grounded(result)


def test_multihop_finds_strategic_control_numbers_and_other_items(search):
    result = search.expand(retrieval(["850760"], ["strategic"]))
    paths = paths_of(result, "control")
    assert paths and all("통제번호" in path["text"] for path in paths)
    assert any("다른 품목" in path["text"] for path in paths)
    assert not paths_of(search.expand(retrieval(["850760"], ["strategic"]), multihop=False), "control")
    assert_paths_are_grounded(result)


def test_multihop_finds_cases_sharing_a_legal_reference(search):
    result = search.expand(retrieval(["851762"], ["classification"]))
    paths = paths_of(result, "related_case")
    assert paths and all("같은 분류 근거" in path["text"] for path in paths)
    assert_paths_are_grounded(result)


def test_unknown_code_creates_no_relationship(search):
    assert search.expand(retrieval(["999999"], ["classification", "strategic"]))["graph_paths"] == []
