"""실제 Oracle 의 TCA_ 데이터를 새 Simple 의 Repository 로 읽는 통합 테스트 (읽기 전용, API 호출 없음).

적재와 임베딩이 끝난 DB 가 필요하다.
  TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_tca_database.py -q
"""

import os

import pytest

from trade_compliance_assistant.simple.trade_repository import TradeRepository
from trade_compliance_assistant.simple.trade_search_service import (CASE_KIND, RULE_KIND, Corpus,
                                                                                       TradeSearchService)

pytestmark = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


@pytest.fixture(scope="module")
def repository():
    instance = TradeRepository()
    yield instance
    instance.close()


@pytest.fixture(scope="module")
def policy(repository):
    return repository.load_policy()


@pytest.fixture(scope="module")
def corpus(repository, policy):
    return Corpus(repository.load_chunks(policy), repository.load_hs_headings(policy))


def test_chunks_are_loaded_with_their_units(corpus):
    cases = [chunk for chunk in corpus.chunks if chunk["document_kind"] == CASE_KIND]
    rules = [chunk for chunk in corpus.chunks if chunk["document_kind"] == RULE_KIND]
    assert (len(cases), len(rules)) == (704, 183)
    assert len(corpus.by_id) == 887                                  # 조인 때문에 같은 청크가 두 번 나오지 않는다
    assert all(chunk["classification_decision_id"] and chunk["unit_locator"] for chunk in cases)
    assert all(chunk["unit_locator"] for chunk in rules)


def test_vector_search_runs_in_oracle(repository, policy, corpus):
    found = repository.search_chunks_by_vector(policy, [0.01] * 1536, CASE_KIND, 5)
    assert len(found) == 5
    assert all(corpus.by_id[chunk_id]["document_kind"] == CASE_KIND for chunk_id, _ in found)
    assert [score for _, score in found] == sorted((score for _, score in found), reverse=True)


def test_keyword_search_finds_the_pickup_camper_case(corpus):
    top = corpus.search_chunks("픽업트럭 트럭캠퍼 턴버클", CASE_KIND, 3)
    assert corpus.by_id[top[0]]["unit_locator"].startswith("연번 193 ")


def test_decision_keeps_both_headings_and_source_page(repository, policy):
    document = repository.decision_documents(policy, repository.decision_ids_by_entry(policy, [193]))[0]
    assert document["decision"]["decided_codes"] == ["8704.31-1020", "8708.99-9000"]
    assert document["locator"] == "연번 193 (233쪽)"
    assert "8708.99-9000" in document["text"] and document["source"]["url"]


def test_cited_note_is_followed(repository, corpus):
    service = TradeSearchService(client=None, repository=repository)
    chunk = next(c for c in corpus.chunks if c["unit_locator"] == "제11부 주" and "\n14. " in c["chunk_body"])
    assert "소매용 세트" in chunk["chunk_body"]
    assert service.rule_document(chunk)["id"] == f"RULE:{chunk['chunk_no']}"


def test_foreign_rates_are_blocked_by_policy_but_data_is_kept(repository, policy):
    assert repository.rates(policy, "VNM", "330499") == []
    assert repository.tariff_artifacts(["VNM"])["VNM"]                # 자료는 있고 정책이 막는다


def test_korean_rates_are_current_and_unlabelled(repository, policy):
    document = repository.tariff_document("KOR", "330499", "", repository.rates(policy, "KOR", "330499"))
    assert {rate["national_code"] for rate in document["rates"]} >= {"3304991000", "3304999000"}
    assert "세율 구분 부호의 명칭은 관세청 관세율구분코드의 공식 명칭이다" in document["text"]


def test_unknown_code_returns_no_tariff(repository, policy):
    assert repository.tariff_document("KOR", "000000", "", repository.rates(policy, "KOR", "000000")) is None


def test_set_rule_is_added_only_when_there_are_several_components(repository, corpus):
    service = TradeSearchService(client=None, repository=repository)
    titles = [doc["title"] for doc in service.rule_documents("한 상자에 담아 팔면?", [], [], components=2)]
    assert titles == ["관세율표 해석에 관한 통칙 제3호"]
    assert service.rule_documents("한 상자에 담아 팔면?", [], [], components=1) == []
