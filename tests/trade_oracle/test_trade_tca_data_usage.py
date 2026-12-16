"""데이터 사용 정책(TCA_DATA_USAGE) 적용 시험.

Mock 없이 확인한다.
  판정 규칙: DataUsagePolicy 에 판정 행을 직접 넣는 순수 함수 시험
  실제 Oracle: TRADE_TCA_INTEGRATION=1 일 때만 (읽기 전용). 정책 변경은 DB 를 바꾸지 않고, 읽어 온 행의 사본을 고쳐 확인한다.
유료 API 는 conftest 가 막으며, 질문 분석은 코드 규칙으로 대신한다.
"""

import os

import pytest

from trade_compliance_assistant.simple.data_usage_service import (CLSF_DECISION, EMBEDDING_PATH,
                                                                                  HS_CODE, NOT_SECURED, RAG_PATH,
                                                                                  RULE_DOC, SQL_PATH, TARIFF_RATE,
                                                                                  UNREGISTERED, DataUsagePolicy)


def row(artifact: str = "A1", kind: str = TARIFF_RATE, no: int = 1, load: str = "VERIFIED", usage: str = "USE",
        release: str = "2026", **terms) -> dict:
    return {"source_artifact_id": artifact, "data_kind_cd": kind, "usage_no": no, "load_state_cd": load,
            "data_usage_cd": usage, "release_key": release, "source_as_of": "20251231",
            "sql_allowed": 1, "rag_allowed": 1, "embedding_allowed": 1, **terms}


# ---------------------------------------------------------------- 판정 규칙
@pytest.mark.parametrize(("change", "reason"), [
    ({}, None),
    ({"usage": "NOT_USE"}, "NOT_USE"),
    ({"usage": "REVIEW"}, "REVIEW"),
    ({"usage": "SOMETHING_NEW"}, "NOT_USE"),
    ({"load": "LOADED"}, "NOT_VERIFIED"),
    ({"load": "FAILED", "usage": "CONDITIONAL"}, "NOT_VERIFIED"),
    ({"usage": "CONDITIONAL"}, None),
    ({"usage": "CONDITIONAL", "release": "20251231"}, "CONDITION_NOT_IMPLEMENTED"),      # 적용 연도를 알 수 없다
    ({"usage": "CONDITIONAL", "release": None}, "CONDITION_NOT_IMPLEMENTED"),
    ({"sql_allowed": 0}, "TERMS"),
    ({"sql_allowed": None}, "TERMS"),                                                    # 이용 조건 미등록
])
def test_only_verified_permitted_rows_are_usable(change, reason):
    assert DataUsagePolicy([row(**change)]).block_reason("A1", TARIFF_RATE, SQL_PATH) == reason


def test_unregistered_data_is_blocked_and_conditions_without_logic_are_not_exposed():
    policy = DataUsagePolicy([row(kind="STRATEGIC", usage="CONDITIONAL")])
    assert policy.block_reason("A9", TARIFF_RATE, SQL_PATH) == UNREGISTERED
    assert policy.block_reason("A1", TARIFF_RATE, SQL_PATH) == UNREGISTERED             # 같은 파일의 다른 종류
    assert policy.allowed("STRATEGIC", SQL_PATH) == []


@pytest.mark.parametrize(("old", "new", "expected"), [("USE", "NOT_USE", []), ("NOT_USE", "USE", ["A1"]),
                                                      ("USE", "REVIEW", [])])
def test_latest_verdict_wins_before_the_state_is_filtered(old, new, expected):
    rows = [row(no=2, usage=new), row(no=1, usage=old)]                                  # 읽은 순서와 무관
    assert DataUsagePolicy(rows).allowed(TARIFF_RATE, SQL_PATH) == expected


def test_each_path_needs_its_own_permission():
    policy = DataUsagePolicy([row(kind=CLSF_DECISION, embedding_allowed=0)])
    assert policy.allowed(CLSF_DECISION, RAG_PATH) == ["A1"]
    assert policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH) == []


def test_signature_changes_with_verdict_or_terms():
    base = DataUsagePolicy([row()]).signature
    assert DataUsagePolicy([row()]).signature == base
    assert DataUsagePolicy([row(), row(no=2, usage="NOT_USE")]).signature != base
    assert DataUsagePolicy([row(rag_allowed=0)]).signature != base


def test_tariff_files_of_two_years_are_never_mixed():
    policy = DataUsagePolicy([row("Y2026", usage="CONDITIONAL", release="2026"),
                              row("Y2027", usage="CONDITIONAL", release="2027")])
    files = ["Y2026", "Y2027"]
    assert policy.tariff_sources(files, "20261231")[0] == ["Y2026"]
    assert policy.tariff_sources(files, "20270101")[0] == ["Y2027"]
    assert policy.tariff_sources(files, "20280101")[:2] == ([], NOT_SECURED)


def test_korean_publication_date_is_known_only_for_the_checked_release():
    policy = DataUsagePolicy([row("Y2026", release="2026"), row("Y2027", release="2027")])
    assert policy.korean_tariff_as_of("Y2026") == "20260211"
    assert policy.korean_tariff_as_of("Y2027") is None
    assert policy.korean_tariff_as_of("A9") is None


# ---------------------------------------------------------------- 실제 Oracle (읽기 전용)
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")


@pytest.fixture(scope="module")
def repository():
    from trade_compliance_assistant.simple.trade_controller import create_resources
    return create_resources()[0]


@pytest.fixture(scope="module")
def rows(repository):
    return repository.select("select_usage_policy")


def changed(rows: list[dict], kind: str, usage: str) -> DataUsagePolicy:
    """DB 는 그대로 두고, 읽어 온 판정의 다음 순번을 하나 더한 것처럼 만든 정책."""
    return DataUsagePolicy(rows + [{**item, "usage_no": item["usage_no"] + 1, "data_usage_cd": usage}
                                   for item in rows if item["data_kind_cd"] == kind])


def retrieve(repository, question: str, policy: DataUsagePolicy | None = None) -> dict:
    from trade_compliance_assistant.simple.trade_controller import TradeController
    from trade_compliance_assistant.simple.trade_search_service import TradeSearchService
    search = TradeSearchService(None, repository, policy)
    return TradeController().respond(search, None, question, True, lambda step: None)


@needs_oracle
def test_loaded_policy_supports_only_korea_and_keeps_foreign_hs_codes(repository, rows):
    policy = DataUsagePolicy(rows)
    assert repository.supported_territories(policy) == {"KOR"}
    assert len(policy.allowed(TARIFF_RATE, SQL_PATH)) == 1
    assert len(policy.allowed(HS_CODE, SQL_PATH)) == 13                # 국내 2 + 외국 11: 관세율과 독립
    for kind in ("FIXED_CHUNK", "STANDARD_ITEM", "STRATEGIC", "TRADE_MEASURE"):
        assert policy.allowed(kind, SQL_PATH) == []


@needs_oracle
def test_korean_2026_rates_are_answered_with_conditional_notice(repository):
    result = retrieve(repository, "330499 를 한국으로 수입하면 관세율은?")
    assert [doc["id"] for doc in result["documents"]] == ["TARIFF:KOR:330499"]
    assert result["restrictions"] == [] and "2026년 적용 자료" in result["usage_notices"][0]


@needs_oracle
@pytest.mark.parametrize(("question", "reason", "word"), [
    ("330499 를 베트남에 수출하면 관세율은?", "NOT_USE", "지원하지 않는 자료"),
    ("2027-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?", NOT_SECURED, "2027년 관세율은 자료 미확보"),
])
def test_restricted_tariff_is_distinguished_from_missing_data(repository, question, reason, word):
    result = retrieve(repository, question)
    assert result["documents"] == []
    assert [item["reason"] for item in result["restrictions"]] == [reason]
    assert word in result["restrictions"][0]["message"]
    assert not any("자료가 없습니다" in gap for gap in result["gaps"])


@needs_oracle
def test_past_date_before_validity_is_no_data_not_a_policy_restriction(repository):
    result = retrieve(repository, "2025-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?")
    assert result["documents"] == [] and result["restrictions"] == []
    assert any("현재 관세율 자료가 없습니다" in gap for gap in result["gaps"])


@needs_oracle
def test_controller_withholds_foreign_tariff_with_policy_reason(repository):
    from trade_compliance_assistant.simple.trade_controller import TradeController

    result = TradeController().run("330499 를 베트남에 수출하면 관세율은?")
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "POLICY_RESTRICTED")
    assert "지원하지 않는 자료" in result["answer"] and result["documents"] == []


@needs_oracle
def test_policy_change_is_applied_to_rates_search_index_and_cache(repository, rows):
    from trade_compliance_assistant.simple.trade_search_service import (CASE_KIND, RULE_KIND,
                                                                                           TradeSearchService)
    current = DataUsagePolicy(rows)
    before = TradeSearchService(None, repository, current).corpus
    assert {chunk["document_kind"] for chunk in before.chunks} == {CASE_KIND, RULE_KIND}

    blocked = changed(rows, CLSF_DECISION, "NOT_USE")
    after = TradeSearchService(None, repository, blocked).corpus
    assert after is not before and {chunk["document_kind"] for chunk in after.chunks} == {RULE_KIND}
    assert after.search_chunks("픽업트럭 트럭캠퍼", CASE_KIND, 3) == []                    # BM25 색인에도 없다
    assert repository.search_chunks_by_vector(blocked, [0.01] * 1536, CASE_KIND, 5) == []
    assert repository.decision_ids_by_entry(blocked, [193]) == []
    assert repository.rates_for(changed(rows, TARIFF_RATE, "NOT_USE"), ["KOR"], ["330499"]) == {}
    assert repository.load_hs_headings(changed(rows, HS_CODE, "REVIEW")) == []
    remaining = repository.load_chunks(changed(rows, RULE_DOC, "NOT_USE"))
    assert {chunk["document_kind"] for chunk in remaining} == {CASE_KIND}

    again = TradeSearchService(None, repository, current).corpus                        # 되돌리면 다시 만든다
    assert len(again.chunks) == len(before.chunks)


@needs_oracle
def test_allowing_a_foreign_file_needs_no_country_code_change(repository, rows):
    opened = changed(rows, TARIFF_RATE, "USE")
    assert "VNM" in repository.supported_territories(opened)
    document = repository.tariff_document("VNM", "330499", "33049990",
                                          repository.rates(opened, "VNM", "330499"))
    assert {rate["rate_kind"]: rate["raw"] for rate in document["rates"]} == {
        "MFN": "18%", "KORAS": "5%", "KORVN": "0%", "RCEP": "12%"}
    assert document["source_as_of"] == "20251231" and document["start_unknown_count"] == len(document["rates"])
    past = repository.rates_for(opened, ["VNM"], ["330499"], "20240501")
    assert past == {}                                                  # 과거 기준일은 시작일이 확인된 세율만


@needs_oracle
def test_policy_read_failure_does_not_fall_back_to_allowing(repository):
    class Broken(Exception):
        pass

    from trade_compliance_assistant.simple.trade_search_service import TradeSearchService

    def fail():
        raise Broken

    original = repository.load_policy
    assert TradeSearchService(None, repository).corpus.chunks          # 이전 캐시가 있는 상태에서
    repository.load_policy = fail                                      # 조회 실패 상황 (격리: 끝나면 되돌린다)
    try:
        with pytest.raises(Broken):
            retrieve(repository, "330499 를 한국으로 수입하면 관세율은?")
    finally:
        repository.load_policy = original


@needs_oracle
def test_concurrent_requests_never_share_an_index_built_with_another_policy(repository, rows):
    from concurrent.futures import ThreadPoolExecutor

    from trade_compliance_assistant.simple.trade_search_service import (CASE_KIND, RULE_KIND,
                                                                                           TradeSearchService)
    current, blocked = DataUsagePolicy(rows), changed(rows, CLSF_DECISION, "NOT_USE")

    def kinds(policy):
        return {chunk["document_kind"] for chunk in TradeSearchService(None, repository, policy).corpus.chunks}

    with ThreadPoolExecutor(max_workers=4) as pool:                    # 번갈아 요청해 색인을 계속 다시 만들게 한다
        results = list(pool.map(kinds, [current, blocked] * 3))
    assert results == [{CASE_KIND, RULE_KIND}, {RULE_KIND}] * 3


@needs_oracle
def test_policy_change_during_a_request_discards_the_result(repository, rows):
    from trade_compliance_assistant.simple.trade_controller import TradeController

    original = repository.load_policy
    blocked = changed(rows, TARIFF_RATE, "NOT_USE")

    def change_policy(step):                                           # 검색이 시작된 뒤 정책이 바뀌는 상황 (격리)
        if step == "국가별 관세율 확인 중":                           # 이전 정책을 이미 읽은 뒤
            repository.load_policy = lambda: blocked

    try:
        result = TradeController().run("330499 를 한국으로 수입하면 관세율은?", search_only=True,
                                       progress=change_policy)
    finally:
        repository.load_policy = original
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "POLICY_CHANGED")
    assert result["documents"] == [] and result["chunk_hits"] == []


@needs_oracle
def test_tariff_names_follow_hs_code_policy(repository, rows):
    rates = repository.rates(changed(rows, HS_CODE, "NOT_USE"), "KOR", "330499")
    assert rates and {rate["name_ko"] for rate in rates} == {None}
