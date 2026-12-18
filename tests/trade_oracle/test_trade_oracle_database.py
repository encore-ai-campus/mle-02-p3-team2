"""구형 TC_ 기반 Oracle 통합 시험의 보존 기록이다.

현재 스키마와 맞지 않아 파일 단위 pytest.skip으로 비활성화되어 있다. 아래 테스트 본문은 당시의
조회·검색 검증 범위를 보여 주지만 현행 TCA_ 동작의 증거로 사용하지 않는다.
"""

import os                                                                                                                                  # 이전 통합 시험의 실행 환경 Guard에 사용

import numpy as np                                                                                                                         # 기존 로컬 벡터 색인 파일을 읽는 데 사용
import pytest                                                                                                                              # 모듈 단위 건너뛰기·Fixture·조건부 실행 표시

# 현재 코드에는 TCA_ 검증 파일이 있으므로 이 구형 시험 전체를 수집 대상에서 제외한다.
pytest.skip("옛 TC_ 기반 simple_project_graph 의 Oracle 통합 시험. 2026-12-16 TCA_ 구조로 교체해 더 이상 맞지 않는다 (test_trade_tca_simple_project_graph.py)",
            allow_module_level=True)                                                                                                       # 현재 테스트 수집에서 파일 전체를 제외하고 과거 코드는 보존

# 아래 import와 테스트는 비활성 모듈의 과거 계약을 보존한다. pytest가 위에서 모듈을 건너뛰므로 현행 시험으로 실행되지 않는다.
from trade_compliance_assistant.tools.data_pipeline.verify_graph import build_expected                                  # 구형 그래프의 예상 노드·관계 구성 함수
from trade_compliance_assistant.simple_project_graph.config import PROJECT_ROOT                                         # 이전 Project Graph의 프로젝트 루트
from trade_compliance_assistant.simple_project_graph.service.question_analysis_service import QuestionAnalysis          # 구형 검색 입력 분석 자료형
from trade_compliance_assistant.simple_project_graph.repository.trade_repository import TradeRepository                 # 이전 Oracle 테이블 조회 객체
from trade_compliance_assistant.simple_project_graph.service.trade_search_service import TradeSearchService             # 이전 SQL 기반 조회 실행 객체

pytestmark = pytest.mark.skipif(os.getenv("TRADE_ORACLE_INTEGRATION") != "1", reason="TRADE_ORACLE_INTEGRATION=1 일 때만 실행")                 # 구형 파일을 다시 활성화할 경우 추가로 환경변수를 요구


# ==============================================================
# 기존 스키마를 조회하는 Repository를 모듈 범위에서 열고 종료
# ==============================================================
@pytest.fixture(scope="module")
def repository():
    # 반환: 테스트들이 공유하는 실제 Oracle Repository
    repository = TradeRepository()                                                                                                         # 해당 구형 테스트 묶음이 공유할 Oracle Repository 생성
    yield repository                                                                                                                       # 시험 함수들이 같은 객체를 사용한 뒤 정리 코드로 복귀
    repository.close()                                                                                                                     # 모듈 테스트가 끝나면 실제 DB 세션 반환


# ==============================================================
# 국가·협정 기준 데이터의 과거 행 수를 확인
# ==============================================================
def test_reference_data(repository):
    # 기대: 국가 12건, 협정 9건
    assert len(repository.countries) == 12                                                                                                 # 구형 국가 기준 데이터가 예상 건수인지 확인
    assert len(repository.agreements) == 9                                                                                                 # 구형 협정 기준 데이터가 예상 건수인지 확인


# ==============================================================
# 관세 문서의 원문·출처 보존과 존재하지 않는 세번 처리 확인
# ==============================================================
def test_tariff_document_keeps_raw_text_and_source(repository):
    # 입력: 베트남 330499 및 미등록 999999 조회
    document = repository.tariff_document("VNM", "330499")                                                                                 # 등록된 베트남 세번의 관세 근거 문서 조회
    assert document["id"] == "TARIFF:VNM:330499"                                                                                           # 국가와 HS 번호가 문서 식별자에 반영됐는지 확인
    assert document["rates"] and all(rate["raw"] for rate in document["rates"])                                                            # 반환한 세율 행마다 원문 표시값이 보존됐는지 확인
    assert "원문" in document["text"]                                                                                                        # 검색 문서 본문에 관세 원문 안내가 있는지 확인
    assert document["source"]["title"]                                                                                                     # 출처 제목을 함께 제공하는지 확인
    assert repository.tariff_document("VNM", "999999") is None                                                                             # 등록되지 않은 세번을 임의 자료로 채우지 않는지 확인


# ==============================================================
# 지원하지 않는 국가를 추측하지 않고 데이터 공백으로 돌려주는지 확인
# ==============================================================
def test_lookup_reports_missing_data_instead_of_guessing(repository):
    search = TradeSearchService(None, repository)                                                                                          # 정확 조회는 API 를 쓰지 않는다
    analysis = QuestionAnalysis(hs_codes=["330499"], product_terms=[], importers=[], unsupported_countries=["태국"],                         # 미지원 국가를 포함한 과거 검색 분석 입력
                                agreements=[], topics=["tariff"])
    documents, gaps = search.lookup(analysis, [("330499", "330499")], {"tariff"})                                                          # 정책상 지원되지 않는 국가 검색 결과와 공백 안내를 분리
    assert not [doc for doc in documents if doc["kind"] == "tariff"]                                                                       # 지원하지 않는 국가의 관세 문서를 만들어 내지 않는지 확인
    assert any("태국" in gap for gap in gaps)                                                                                                # 결과 공백에 미지원 국가가 명시되는지 확인


# ==============================================================
# 국가가 지원되면 관세율과 원산지 규칙이 검색 결과에 포함되는지 확인
# ==============================================================
def test_lookup_returns_tariff_and_origin_rules_for_country(repository):
    search = TradeSearchService(None, repository)                                                                                          # 데이터 조회에만 필요한 검색 서비스를 구성
    analysis = QuestionAnalysis(hs_codes=["330499"], product_terms=[], importers=["VNM"], unsupported_countries=[],                        # 지원 국가만 지정한 과거 관세 검색 입력
                                agreements=[], topics=["tariff"])
    documents, _ = search.lookup(analysis, [("330499", "330499")], {"tariff"})                                                             # 베트남 관세 검색과 연결된 원산지 규칙을 조회
    kinds = {doc["kind"] for doc in documents}                                                                                             # 반환 문서 종류를 중복 없이 모아 검사
    assert {"tariff", "origin_rule"} <= kinds                                                                                              # 관세와 원산지 결정기준 두 근거가 모두 포함됐는지 확인


# ==============================================================
# 원천 데이터로 예상한 그래프 키 집합과 관계가 구성되는지 확인
# ==============================================================
def test_graph_source_keys_are_consistent():
    nodes, relationships = build_expected()                                                                                                # 원천 자료에서 구성하는 구형 그래프 식별자 모음 계산
    assert len(nodes["TC_HS"]) > 20_000                                                                                                    # HS 계층 노드가 기대하는 대량 범위를 유지하는지 확인
    assert sum(len(keys) for keys in nodes.values()) == len(set().union(*nodes.values()))                                                  # 라벨 사이 KEY 중복 없음
    assert all(relationships.values())                                                                                                     # 각 관계 유형에 적어도 하나의 연결이 있는지 확인


# ==============================================================
# 저장 임베딩을 이용한 벡터 검색이 자기 문서를 최상위에 반환하는지 확인
# ==============================================================
def test_vector_search_returns_the_document_itself_first(repository):
    assert repository.embedded_kinds() == {"case", "origin_rule", "measure"}                                                               # 구형 저장 임베딩의 문서 종류가 모두 등록됐는지 확인
    path = PROJECT_ROOT / "data" / "trade_compliance_assistant_postgresql" / "vector_index.npz"                                            # 실제 적재가 아닌 과거 로컬 색인 파일 위치 검사

    if not path.exists():                                                                                                                  # 재사용할 로컬 색인이 없으면 벡터 시험을 수행할 수 없음
        pytest.skip("재사용한 로컬 색인 파일이 없는 환경")                                                                                                # 색인이 없으면 벡터 입력을 만들 수 없어 이 시험만 건너뜀

    with np.load(path, allow_pickle=False) as index:                                                                                       # pickle 객체 로딩을 금지한 채 NumPy 색인 파일을 읽음
        doc_id, vector = index["ids"][0].item(), index["vectors"][0].tolist()                                                              # 첫 문서 식별자와 저장 벡터를 Python 값으로 복원
    kind = {"CASE": "case", "PSR": "origin_rule", "MEASURE": "measure"}[doc_id.split(":")[0]]                                              # 문서 ID 접두사로 벡터 검색 종류를 결정
    assert repository.search_ids_by_vector(vector, [kind], 3)[0] == doc_id                                                                 # 저장 벡터의 자기 문서가 최상위로 검색되는지 확인
