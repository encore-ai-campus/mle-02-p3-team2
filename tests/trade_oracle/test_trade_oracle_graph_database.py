"""삭제된 TC_ 그래프를 대상으로 하던 통합 시험의 보존 파일이다.

2026-12-16에 구형 그래프를 제거하고 simple_graph를 TCA_ 구조로 교체해 현재 전체 모듈을 건너뛴다.
아래 테스트 본문은 당시 Oracle 원문과 Neo4j 경로를 연결하던 검증 계약을 기록한다.
"""

import os                                                                                                                          # 과거 통합 시험의 환경변수 Guard에 사용

import pytest                                                                                                                      # 모듈 단위 skip과 통합 실행 조건 표시

# 구형 데이터와 구현은 현행 업무 코드에 존재하지 않으므로 파일 전체를 수집에서 제외한다.
pytest.skip("이전 TC_ 그래프는 삭제됨", allow_module_level=True)                                                                            # 구형 그래프 테스트 본문을 현행 pytest 수집에서 제외

# 이 import 묶음과 아래 테스트는 구형 경로를 보존하며 현재 실행 흐름에는 참여하지 않는다.
from trade_compliance_assistant.tools.data_pipeline.verify_graph import verify                                  # 구형 그래프 적재 결과의 구조 검증 함수
from trade_compliance_assistant.simple_graph.repository.trade_graph_repository import TradeGraphRepository      # 이전 Neo4j Cypher 실행 객체
from trade_compliance_assistant.simple_graph.service.trade_graph_search_service import TradeGraphSearchService  # Oracle·Neo4j 검색 결과 결합 서비스
from trade_compliance_assistant.simple_graph.repository.trade_repository import TradeRepository                 # 이전 Oracle 검색 자료 조회 객체

pytestmark = pytest.mark.skipif(
    os.getenv("TRADE_NEO4J_INTEGRATION") != "1" or os.getenv("TRADE_ORACLE_INTEGRATION") != "1",
    reason="TRADE_ORACLE_INTEGRATION=1 과 TRADE_NEO4J_INTEGRATION=1 일 때만 실행")                                                       # 파일을 별도로 활성화해도 두 실 DB 동의를 요구


# ==============================================================
# 구형 Repository 둘을 열어 Graph 검색 Service를 만들고 시험 뒤 닫기
# ==============================================================
@pytest.fixture(scope="module")
def search():
    # 반환: Oracle·Neo4j 검색을 묶은 Service
    repository, graph = TradeRepository(), TradeGraphRepository()                                                                  # 과거 구현의 Oracle·Neo4j 연결 객체를 함께 생성
    yield TradeGraphSearchService(None, repository, graph)                                                                         # 관계 탐색은 LLM API 없이 DB 객체만 사용
    repository.close()                                                                                                             # Fixture 종료 시 Oracle 세션을 반환
    graph.close()                                                                                                                  # Fixture 종료 시 Neo4j Driver 자원도 반환


# ==============================================================
# 실제 검색 결과 형식 중 그래프 확장에 필요한 입력만 구성
# ==============================================================
def retrieval(hs_codes, topics, importers=(), agreements=()) -> dict:
    """retrieve() 반환값 중 관계 확장이 읽는 부분."""
    # 반환: 문서·공백·HS 코드와 질문 분석 필드를 담은 딕셔너리
    return {"documents": [], "gaps": [], "hs_codes": list(hs_codes),                                                               # 그래프 확장에 필요한 분석 정보만 담은 이전 입력 형식
            "analysis": {"importers": list(importers), "agreements": list(agreements), "topics": list(topics)}}


# ==============================================================
# 그래프 결과에서 요청한 경로 종류만 선택
# ==============================================================
def paths_of(result: dict, kind: str) -> list[dict]:
    return [path for path in result["graph_paths"] if path["kind"] == kind]                                                        # 해당 kind에 해당하는 경로만 새 목록으로 반환


# ==============================================================
# 모든 그래프 경로의 ID가 답변 근거 문서에 포함되는지 단언
# ==============================================================
def assert_paths_are_grounded(result: dict) -> None:
    ids = {doc["id"] for doc in result["documents"]}                                                                               # Oracle에서 확보한 답변 문서의 ID 집합
    assert all(set(path["ids"]) <= ids for path in result["graph_paths"])                                                          # 그래프 경로의 모든 ID가 원문 근거 목록에 있어야 함


# ==============================================================
# Oracle 원천 데이터로 예상 그래프 구조를 검증하는 구형 통합 호출
# ==============================================================
def test_graph_matches_oracle():
    assert verify()                                                                                                                # Oracle 원천과 구형 그래프 구조 검증 함수의 성공 여부 확인


# ==============================================================
# 장·절 계층 탐색이 상위 HS 번호부터 하위 세번까지 연결되는지 확인
# ==============================================================
def test_hierarchy_path_runs_from_chapter_to_subheadings(search):
    result = search.expand(retrieval(["330499"], ["classification"]))                                                              # 입력 HS 번호의 상·하위 계층 경로 요청
    [path] = paths_of(result, "hierarchy")                                                                                         # 계층 경로 결과가 하나라는 기존 계약을 언패킹으로 확인
    assert "HS 33 " in path["text"] and "HS 3304 " in path["text"] and "HS 330499" in path["text"]                                 # 장·호·소호가 본문에 연결되어 보이는지 확인
    assert "하위 세번" in path["text"]                                                                                                 # 경로의 마지막 단계가 하위 세번임을 설명하는지 확인
    assert_paths_are_grounded(result)                                                                                              # 그래프 경로 ID가 Oracle 원문 문서 ID 안에 있는지 확인


# ==============================================================
# 협정 경로가 요청한 수입국에 한정되고 원문 근거에 연결되는지 확인
# ==============================================================
def test_agreement_path_is_limited_to_the_requested_country(search):
    result = search.expand(retrieval(["330499"], ["tariff"], importers=["VNM"]), multihop=False)                                   # 요청 수입국을 넣고 단일 단계 협정 경로 검색
    paths = paths_of(result, "agreement")                                                                                          # 검색 결과 중 협정 관계 경로만 선택
    assert paths and all("베트남" in path["text"] for path in paths)                                                                  # 경로가 존재하고 모두 베트남을 가리키는지 확인
    assert {"FTA:KORVN", "FTA:RCEP"} <= {doc_id for path in paths for doc_id in path["ids"]}                                       # 두 협정의 식별자가 경로에 보존되는지 확인
    assert_paths_are_grounded(result)                                                                                              # 협정 관계를 설명하는 원문 근거 연결 보조 검증


# ==============================================================
# 다중 경로 탐색이 전략물자 번호와 연관 품목을 찾고 비다중 탐색은 제외하는지 확인
# ==============================================================
def test_multihop_finds_strategic_control_numbers_and_other_items(search):
    result = search.expand(retrieval(["850760"], ["strategic"]))                                                                   # 기본 설정의 전략물자 다중 경로 탐색 요청
    paths = paths_of(result, "control")                                                                                            # 결과 중 통제번호 관계 경로만 분리
    assert paths and all("통제번호" in path["text"] for path in paths)                                                                 # 각 경로에 통제번호 설명이 포함되는지 확인
    assert any("다른 품목" in path["text"] for path in paths)                                                                          # 연관 품목으로 확장된 경로가 있는지 확인
    assert not paths_of(search.expand(retrieval(["850760"], ["strategic"]), multihop=False), "control")                            # Multi-hop을 끄면 확장 경로가 사라지는지 비교
    assert_paths_are_grounded(result)                                                                                              # 통제번호 다중 경로의 원천 문서 연결 보장 확인


# ==============================================================
# 같은 법적 참조를 가진 결정 사례를 찾아 원문 근거와 연결하는지 확인
# ==============================================================
def test_multihop_finds_cases_sharing_a_legal_reference(search):
    result = search.expand(retrieval(["851762"], ["classification"]))                                                              # 같은 분류 법적 참조가 연결된 사례 검색
    paths = paths_of(result, "related_case")                                                                                       # 관련 사례 관계만 선택해 검사
    assert paths and all("같은 분류 근거" in path["text"] for path in paths)                                                             # 각 경로에 연결 사유가 표현되는지 확인
    assert_paths_are_grounded(result)                                                                                              # 법적 참조를 공유하는 경로의 Oracle 근거 검사


# ==============================================================
# 등록되지 않은 번호로는 그래프 관계 경로를 만들지 않는지 확인
# ==============================================================
def test_unknown_code_creates_no_relationship(search):
    assert search.expand(retrieval(["999999"], ["classification", "strategic"]))["graph_paths"] == []                              # 미등록 HS 코드에서 그래프 후보를 임의 생성하지 않는지 확인
