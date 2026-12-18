"""새 Simple Repository가 실제 TCA_ Oracle 데이터를 정책에 맞게 읽고 검색하는지 확인한다.

파일 수준의 환경 조건이 꺼져 있으면 테스트 본문은 실행되지 않는다. 실행할 경우 Oracle만
읽기 전용으로 조회하며 OpenAI API는 호출하지 않는다. 벡터 검색 입력은 1536차원의 고정값이다.
"""

import os                                                                                                                     # 실제 Oracle 통합 시험의 활성 조건을 확인

import pytest                                                                                                                 # 환경변수 Marker와 Repository Fixture 정의

from trade_compliance_assistant.simple.repository.trade_repository import TradeRepository                  # 실제 TCA_ 행을 읽는 Oracle Repository
from trade_compliance_assistant.simple.service.trade_search_service import (CASE_KIND, RULE_KIND, Corpus,
                                                                                       TradeSearchService)                    # 코퍼스 검색 종류와 검색 Service

pytestmark = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")                                         # 명시적으로 켜기 전까지 모든 통합 시험 skip


# ==============================================================
# Oracle Repository를 모듈 범위로 재사용하고 시험이 끝나면 세션을 닫는 Fixture
# ==============================================================
@pytest.fixture(scope="module")
def repository():
    instance = TradeRepository()                                                                                              # Oracle 통합 시험들이 공유할 실제 Repository 생성
    yield instance                                                                                                            # 시험 함수 실행 뒤 정리 구문으로 다시 이어짐
    instance.close()                                                                                                          # 모듈 시험이 모두 끝난 뒤 실제 DB 세션 반환


# ==============================================================
# Repository가 조회한 현재 데이터 사용 정책을 후속 시험에 제공
# ==============================================================
@pytest.fixture(scope="module")
def policy(repository):
    return repository.load_policy()                                                                                           # 이후 조회에 적용할 Oracle 정책 행을 읽기 전용으로 수신


# ==============================================================
# 정책으로 허용된 실제 청크와 HS 상위 번호를 코퍼스로 구성
# ==============================================================
@pytest.fixture(scope="module")
def corpus(repository, policy):
    return Corpus(repository.load_chunks(policy), repository.load_hs_headings(policy))                                        # 정책 허용 청크와 HS 제목을 합쳐 검색 코퍼스 구성


# ==============================================================
# 적재된 결정·규칙 청크 수와 문서 연결 단위가 기대값을 만족하는지 확인
# ==============================================================
def test_chunks_are_loaded_with_their_units(corpus):
    cases = [chunk for chunk in corpus.chunks if chunk["document_kind"] == CASE_KIND]                                         # 결정 사례 청크만 별도 목록으로 추출
    rules = [chunk for chunk in corpus.chunks if chunk["document_kind"] == RULE_KIND]                                         # 규칙 문서 청크만 별도 목록으로 추출
    assert (len(cases), len(rules)) == (704, 183)                                                                             # 적재된 두 문서 종류의 기대 행 수 비교
    assert len(corpus.by_id) == 887                                                                                           # 조인 때문에 같은 청크가 두 번 나오지 않는다
    assert all(chunk["classification_decision_id"] and chunk["unit_locator"] for chunk in cases)                              # 사례 청크가 원문 결정 ID와 내부 위치를 모두 보유
    assert all(chunk["unit_locator"] for chunk in rules)                                                                      # 규칙 청크도 원문 단위를 찾을 위치를 보유


# ==============================================================
# Oracle Vector 검색이 지정 종류의 상위 5개 결과를 내림차순으로 반환하는지 확인
# ==============================================================
def test_vector_search_runs_in_oracle(repository, policy, corpus):
    found = repository.search_chunks_by_vector(policy, [0.01] * 1536, CASE_KIND, 5)                                           # 고정 벡터로 Oracle 검색만 확인하고 임베딩 API는 호출하지 않음
    assert len(found) == 5                                                                                                    # 지정한 top-k 개수만 반환되는지 확인
    assert all(corpus.by_id[chunk_id]["document_kind"] == CASE_KIND for chunk_id, _ in found)                                 # 결과가 요청한 결정 사례 종류에 한정되는지 확인
    assert [score for _, score in found] == sorted((score for _, score in found), reverse=True)                               # Oracle이 유사도 점수 내림차순으로 정렬했는지 확인


# ==============================================================
# 실제 코퍼스 BM25 검색이 픽업트럭 사례를 상위에 반환하는지 확인
# ==============================================================
def test_keyword_search_finds_the_pickup_camper_case(corpus):
    top = corpus.search_chunks("픽업트럭 트럭캠퍼 턴버클", CASE_KIND, 3)                                                                 # 고정 질문으로 로컬 BM25 코퍼스에서 상위 사례 검색
    assert corpus.by_id[top[0]]["unit_locator"].startswith("연번 193 ")                                                         # 193번 결정 단위가 첫 결과에 오는지 확인


# ==============================================================
# 결정 사례 문서가 복수 HS 제목과 원문 페이지 위치를 보존하는지 확인
# ==============================================================
def test_decision_keeps_both_headings_and_source_page(repository, policy):
    document = repository.decision_documents(policy, repository.decision_ids_by_entry(policy, [193]))[0]                      # 193번 결정 ID를 찾아 원문 결정 문서 구성
    assert document["decision"]["decided_codes"] == ["8704.31-1020", "8708.99-9000"]                                          # 단일 사례에 복수 결정 세번이 함께 유지되는지 확인
    assert document["locator"] == "연번 193 (233쪽)"                                                                             # 연번과 쪽수 위치 정보가 결과에 보존
    assert "8708.99-9000" in document["text"] and document["source"]["url"]                                                   # 본문과 출처 URL을 함께 제공하는지 확인


# ==============================================================
# 원문이 인용한 규칙 청크를 결정 문서 근거로 연결하는지 확인
# ==============================================================
def test_cited_note_is_followed(repository, corpus):
    service = TradeSearchService(client=None, repository=repository)                                                          # LLM을 호출하지 않는 규칙 문서 조립 Service
    chunk = next(c for c in corpus.chunks if c["unit_locator"] == "제11부 주" and "\n14. " in c["chunk_body"])                   # 특정 주석의 14호 문장을 포함한 청크 검색
    assert "소매용 세트" in chunk["chunk_body"]                                                                                    # 찾은 원문 청크에 질문 대상 문구가 있는지 확인
    assert service.rule_document(chunk)["id"] == f"RULE:{chunk['chunk_no']}"                                                  # 조립한 문서 ID가 원본 청크 번호와 연결되는지 확인


# ==============================================================
# 외국 관세율은 정책으로 차단해도 원천 파일 존재 사실과 구분해 유지하는지 확인
# ==============================================================
def test_foreign_rates_are_blocked_by_policy_but_data_is_kept(repository, policy):
    assert repository.rates(policy, "TWN", "330499") == []                                                                    # NOT_USE 정책 제한으로 미국·대만 세율 행은 검색되지 않음
    assert repository.rates(policy, "USA", "330499") == []                                                                    # 미국도 같은 정책 제한이 유지되는지 확인
    assert repository.tariff_artifacts(["TWN", "USA"]).keys() == {"TWN", "USA"}                                               # 자료는 있고 정책이 막는다
    assert not repository.tariff_artifacts(["VNM"]).get("VNM")                                                                # 4개국 밖 영역은 정비로 자료가 삭제돼 원천 파일 연결도 없다(정책 제한과 구분)
    assert repository.rates(policy, "VNM", "330499") == []                                                                    # 삭제된 영역의 세율 행은 반환되지 않는다


# ==============================================================
# 정책이 허용한 한국 관세율이 원문 부호 이름과 국내 세번을 보존하는지 확인
# ==============================================================
def test_korean_rates_are_current_and_unlabelled(repository, policy):
    document = repository.tariff_document("KOR", "330499", "", repository.rates(policy, "KOR", "330499"))                     # 실제 원천 행으로 한국 관세 근거 문서 조립
    assert {rate["national_code"] for rate in document["rates"]} >= {"3304991000", "3304999000"}                              # 국내 세번 자리수와 복수 행 보존 확인
    assert "세율 구분 부호의 명칭은 관세청 관세율구분코드의 공식 명칭이다" in document["text"]                                                           # 세율 구분 이름의 출처 설명이 표시되는지 확인


# ==============================================================
# 세율 데이터가 없는 HS 번호는 빈 문서 대신 None으로 반환하는지 확인
# ==============================================================
def test_unknown_code_returns_no_tariff(repository, policy):
    assert repository.tariff_document("KOR", "000000", "", repository.rates(policy, "KOR", "000000")) is None                 # 자료가 없는 세번은 빈 근거 문서 대신 None 반환


# ==============================================================
# 판단 유형이 요구한 통칙 규정 단위만 규정 근거에 추가하고, 요구가 없으면(구성품 개수가 여럿이어도) 추가하지 않는지 확인
# ==============================================================
def test_rule_units_requested_by_the_judgment_are_added_only(repository, corpus):
    service = TradeSearchService(client=None, repository=repository)
    titles = [doc["title"] for doc in service.rule_documents("한 상자에 담아 팔면?", [], [], rule_units=["해석에 관한 통칙 제3호"])]
    assert titles == ["관세율표 해석에 관한 통칙 제3호"]
    assert service.rule_documents("한 상자에 담아 팔면?", [], []) == []
