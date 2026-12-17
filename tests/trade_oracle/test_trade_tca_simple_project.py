"""simple_project의 데이터·검색 결과가 새 Simple 구현과 같은지, 저장소 경로가 유효한지 확인한다.

DB 비교는 TRADE_TCA_INTEGRATION=1일 때만 Oracle을 읽기 전용으로 조회한다. 벡터 비교에는 DB에
이미 저장된 벡터 한 개를 재사용하고 임베딩 API를 호출하지 않는다. 질문 실행 비교의 OpenAI 경계는
승인된 simple_project_mocks.py가 대체하며 두 업무 프로젝트 간 import는 만들지 않는다.
"""

import os                                                                                                                         # 실제 Oracle 시험의 환경 조건 확인
import re                                                                                                                         # 소스·SQL 파일의 참조 검사와 원문 구역 제거에 사용
import sys                                                                                                                        # 읽기 전용 DB 접속 도구 경로를 Fixture에서 등록
from pathlib import Path                                                                                                          # 프로젝트 소스·SQL 파일 경로 계산

import pytest                                                                                                                     # skip Marker, Fixture, 예외 검사

from trade_compliance_assistant.simple.service import data_usage_service as simple_usage                                          # Simple과 Project 정책 코드 값 비교 기준
from trade_compliance_assistant.simple.service import trade_search_service as simple_search                                       # Simple 검색 결과 비교 기준
from trade_compliance_assistant.simple.controller.trade_controller import TradeController as SimpleController                     # 함수형 Simple의 실제 검색 처리 Controller
from trade_compliance_assistant.simple.service.question_analysis_service import (
    QuestionAnalysis as SimpleAnalysis)                                                                                           # 비교 입력의 Simple 전용 분석 자료형
from trade_compliance_assistant.simple.repository.trade_repository import TradeRepository as SimpleRepository                     # 기준 Simple Oracle 접근 객체
from trade_compliance_assistant.simple_project.service import trade_search_service as project_search                              # 객체지향 Project 검색 로직
from trade_compliance_assistant.simple_project.service.data_usage_service import (
    CLSF_DECISION, HS_CODE, RAG_PATH, RULE_DOC, SQL_PATH, TARIFF_RATE, DataUsagePolicy)                                           # 정책 종류·경로와 Project 정책 객체
from trade_compliance_assistant.simple_project.service.question_analysis_service import QuestionAnalysis                          # Project 검색 입력의 분석 자료형
from trade_compliance_assistant.simple_project.controller.trade_controller import (TradeController,
                                                                                          answer_trade_question)                  # 객체형 Controller와 공개 질문 실행 진입점
from trade_compliance_assistant.simple_project.repository.trade_repository import TradeRepository                                 # Project Oracle Repository

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project")                                                                                                    # 정적 구조·SQL 검사 대상 Project 패키지
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")                                           # DB Fixture가 필요한 시험만 명시적으로 활성화


# ==============================================================
# 테스트가 직접 SQL parse를 요청할 때만 ACADEMY_USER 읽기 전용 연결을 연다
# ==============================================================
def read_only_cursor():
    """시험이 직접 확인할 때 쓰는 읽기 전용 접속 (ACADEMY_USER)."""
    # 반환: 호출자가 with 블록으로 수명을 관리할 Connection과 Cursor
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "database" / "oracle" / "tools"))                                # 공통 Oracle 접속 모듈의 검색 경로 등록
    from oracle_connect import connect_app                                                                                        # 실제 Oracle 통합 Fixture에서 연결 함수로 세션을 생성

    connection = connect_app()                                                                                                    # Oracle 읽기 전용 Fixture가 호출된 때만 연결 생성
    cursor = connection.cursor()                                                                                                  # SQL 문장을 parse할 커서 준비
    cursor.execute("SET TRANSACTION READ ONLY")                                                                                   # 이 Cursor의 트랜잭션에서 쓰기 문장을 막는다
    return connection, cursor                                                                                                     # 호출 측이 SQL 파싱과 연결 종료 시점을 관리


# ==============================================================
# DB 없이 확인
# ==============================================================
# ==============================================================
# 현재 Project 소스와 Mapper에서 제거한 구형 TC_ 테이블 이름이 다시 나타나지 않는지 검사
# ==============================================================
def test_no_reference_to_the_old_tables_remains():
    for path in [*PACKAGE.rglob("*.py"), *PACKAGE.rglob("*.sql")]:                                                                # Project 소스와 Mapper를 실행 없이 모두 탐색
        assert not re.search(r"\bTC_[A-Z]", path.read_text(encoding="utf-8")), path.name                                          # 구형 테이블 이름이 현행 코드에 남지 않았는지 확인


# ==============================================================
# 연결되지 않은 검색 기법은 예외로 거절하고 외부 진입 함수 이름은 유지되는지 확인
# ==============================================================
def test_unconnected_search_techniques_are_refused():
    with pytest.raises(NotImplementedError):                                                                                      # 미구현 검색 기법은 명시적으로 거부되어야 함
        TradeController().answer("330499 를 한국으로 수입하면 관세율은?", technique="crag")                                                    # 실제 API 호출 없이 Controller의 미지원 분기를 확인
    assert answer_trade_question.__name__ == "answer_trade_question"                                                              # 화면·평가가 부르는 진입점은 유지


# ==============================================================
# 실제 Oracle (읽기 전용)
# ==============================================================
# ==============================================================
# simple과 simple_project Repository를 함께 만들고 모듈 시험 종료 뒤 모두 닫는 Fixture
# ==============================================================
@pytest.fixture(scope="module")
def repositories():
    pair = SimpleRepository(), TradeRepository()                                                                                  # 비교할 두 Repository를 실제로 생성
    yield pair                                                                                                                    # 시험 함수들에 같은 객체 쌍 제공
    for repository in pair:                                                                                                       # 모든 시험 종료 뒤 각 객체를 정리
        repository.close()                                                                                                        # 연결 및 자원을 반환


# ==============================================================
# Project Repository에서 실제 정책 행을 한 번 조회해 비교 시험에 공유
# ==============================================================
@pytest.fixture(scope="module")
def rows(repositories):
    return repositories[1].select("select_usage_policy")                                                                          # Project의 SQL Mapper로 읽기 전용 정책 행 조회


# ==============================================================
# DB 데이터는 수정하지 않고 지정 종류에 새 정책 판정이 추가된 상태를 메모리에서 구성
# ==============================================================
def changed(rows: list[dict], kind: str, usage: str) -> DataUsagePolicy:
    """DB 는 그대로 두고, 읽어 온 판정의 다음 순번을 하나 더한 것처럼 만든 정책."""
    # 행 복사본의 순번·사용 코드만 바꾸어 새 DataUsagePolicy에 전달한다.
    return DataUsagePolicy(rows + [{**item, "usage_no": item["usage_no"] + 1, "data_usage_cd": usage}                             # DB 행 대신 메모리 사본에 다음 판정을 추가
                                   for item in rows if item["data_kind_cd"] == kind])


# ==============================================================
# 두 Repository에 대응하는 검색 Service를 동일한 정책으로 조립
# ==============================================================
def services(repositories, policies=(None, None)):
    # 반환: (simple 검색 Service, simple_project 검색 Service)
    return (simple_search.TradeSearchService(None, repositories[0], policies[0]),                                                 # 동일 위치의 Repository·정책으로 두 구현 Service를 각각 조립
            project_search.TradeSearchService(None, repositories[1], policies[1]))


# ==============================================================
# 현재 SQL Mapper의 모든 ID 문장을 실제 Oracle에서 실행하지 않고 parse하는지 확인
# ==============================================================
@needs_oracle
def test_every_sql_statement_parses_on_the_current_schema():
    text = (PACKAGE / "repository" / "trade_repository.sql").read_text(encoding="utf-8")                                          # Project Repository의 SQL Mapper를 문자열로 로드
    parts = re.split(r"^--\s*name:\s*(\w+)\s*$", text, flags=re.M)                                                                # 문장 ID와 SQL 본문 경계를 정규식으로 분리
    names = parts[1::2]                                                                                                           # Mapper 분할 결과에서 각 SQL 문장 ID만 추출
    assert len(names) >= 10                                                                                                       # Repository가 사용할 여러 개의 named statement가 유지됨을 확인

    connection, cursor = read_only_cursor()                                                                                       # parse 대상 객체를 확인할 읽기 전용 Oracle 연결

    with connection:                                                                                                              # SQL parse 후 Oracle 세션을 정리

        for name, sql in zip(names, parts[2::2]):                                                                                 # 문장 ID와 본문을 선언 순서대로 짝지음
            cursor.parse(sql.strip().rstrip(";"))                                                                                 # SQL 실행이나 데이터 변경 없이 문법·객체·컬럼을 확인


# ==============================================================
# 두 패키지에서 읽은 정책의 서명·허용 경로·지원 국가가 같은지 확인
# ==============================================================
@needs_oracle
def test_policy_verdicts_match_simple(repositories):
    mine, theirs = repositories[1].load_policy(), repositories[0].load_policy()                                                   # Project와 Simple의 현재 정책을 각각 읽기
    assert mine.signature == theirs.signature                                                                                     # 데이터가 같으면 정책 캐시 서명도 동일해야 함
    kinds = {kind for _, kind in mine.entries}                                                                                    # 중복 없는 자료 유형 목록으로 반복 범위 구성

    for kind in kinds:                                                                                                            # 각 데이터 종류의 정책 허용 결과 비교
        for path in (SQL_PATH, RAG_PATH):                                                                                         # SQL과 RAG 경로를 각각 확인
            assert mine.allowed(kind, path) == theirs.allowed(kind, path), (kind, path)                                           # 두 구현이 같은 허용 행을 선택해야 함
    assert repositories[1].supported_territories(mine) == {"KOR"}                                                                 # 관세율 지원 범위가 한국으로 제한됐는지 확인
    assert simple_usage.TARIFF_RATE == TARIFF_RATE                                                                                # 정책 코드 이름이 두 구현에서 대응되는지 확인


# ==============================================================
# 여러 관세 질문에서 Project와 Simple의 근거·제한·공백 결과가 일치하는지 확인
# ==============================================================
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
    # OpenAI 요청은 mock_llm Fixture가 대체하며 실제 모델 답변 품질은 검증하지 않는다.
    mock_llm.fail("QuestionAnalysis")                                                                                             # 두 쪽 모두 코드 규칙으로 분석
    theirs = SimpleController().respond(services(repositories)[0], None, question, True, lambda step: None)                       # Simple Controller로 같은 질문을 검색 전용 실행
    mine = answer_trade_question(question, search_only=True)                                                                      # Project의 공개 실행 진입점으로 동일 질문 처리
    tariffs = [[doc for doc in result["documents"] if doc["kind"] == "tariff"] for result in (mine, theirs)]                      # 두 결과에서 관세 근거만 추려 순서대로 묶음
    assert tariffs[0] == tariffs[1]                                                                                               # 양쪽 국가별 근거 행이 같은지 비교
    territory = [[item for item in result["restrictions"] if item["territory"]] for result in (mine, theirs)]                     # 지역 단위 정책 제한만 따로 모음
    assert territory[0] == territory[1]                                                                                           # 수입국·대상국 제한 결과가 같은지 확인
    assert mine["gaps"] == theirs["gaps"] and mine["reference"] == theirs["reference"]                                            # 검색 공백과 기준일 안내도 비교
    assert all(doc["id"].startswith("TARIFF:KOR:") for doc in tariffs[0])                                                         # 국내 관세 문서만 최종 근거로 남았는지 확인


# ==============================================================
# 품목별 번호 구역만 제거한 결정 문서를 만들어 두 구현의 나머지 본문을 비교
# ==============================================================
def without_goods(document: dict) -> dict:
    """짝짓기 구역과 그 값을 뺀 문서."""
    text = re.sub(r"\n\[품목별 변경 후 번호[^\n]*(\n[①-⑳][^\n]*)+", "", document["text"])                                                 # Project에서만 추가한 구성품 구역을 제거해 공통 본문 비교
    decision = {key: value for key, value in document["decision"].items() if key != "goods"}                                      # 새 딕셔너리를 만들며 goods 항목만 제외
    return document | {"text": text, "decision": decision}                                                                        # 원문 필드는 유지하고 비교 제외 영역만 덮어씀


# ==============================================================
# 두 패키지의 코퍼스·Vector/BM25 순위·결정 및 규칙 근거가 같은지 확인
# ==============================================================
@needs_oracle
def test_search_and_evidence_match_simple(repositories):
    theirs, mine = services(repositories)                                                                                         # 같은 Repository 쌍에서 Simple·Project 검색 객체 생성
    assert [chunk["chunk_id"] for chunk in mine.corpus.chunks] == [chunk["chunk_id"] for chunk in theirs.corpus.chunks]           # 정책 필터 후 청크 ID·순서가 일치하는지 비교
    assert mine.corpus.headings == theirs.corpus.headings                                                                         # HS 제목 색인 자료도 동일한지 확인

    connection, cursor = read_only_cursor()                                                                                       # 저장된 임베딩을 한 건 읽을 읽기 전용 연결

    with connection:                                                                                                              # 블록을 벗어나면 Oracle 세션 자원을 정리
        cursor.execute("SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK "
                       "WHERE EMBEDDING IS NOT NULL ORDER BY DOC_ID, SEM_CHUNK_NO FETCH FIRST 1 ROWS ONLY")                       # 저장된 벡터만 한 건 읽고 임베딩 API는 호출하지 않음
        vector = list(cursor.fetchone()[0])                                                                                       # 저장 벡터를 검색 양쪽에 같은 질의 벡터로 전달

    for query, kind in (("픽업트럭 트럭캠퍼 적재", project_search.CASE_KIND),
                        ("소매용 세트 본질적 특성", project_search.RULE_KIND)):
        found = mine.search(query, vector, kind)                                                                                  # 같은 저장 벡터와 검색 종류로 Project 결과 획득
        assert found and found == theirs.search(query, vector, kind)                                                              # BM25·Vector 결합 ID와 점수 순위가 일치하는지 확인
        assert any(hit["vector_rank"] for hit in found) and any(hit["keyword_rank"] for hit in found)                             # 양쪽 검색 방식의 후보 순위가 결과에 들어 있는지 확인

    hits = mine.search("픽업트럭 트럭캠퍼 적재", vector, project_search.CASE_KIND)                                                          # 사례 검색 결과를 원문 문서 구성 입력으로 사용
    cases = mine.case_documents(QuestionAnalysis(entry_numbers=[193, 57]), hits)                                                  # 지정한 두 결정 연번의 Project 문서 생성
    # simple_project 만 ①·② 품목·번호 짝을 덧붙인다. 그 구역을 빼면 simple 과 같아야 한다
    assert [without_goods(case) for case in cases] == theirs.case_documents(SimpleAnalysis(entry_numbers=[193, 57]), hits)        # Project 전용 구성품 영역을 빼면 Simple 문서와 본문 동일
    assert {"CASE:193", "CASE:57"} <= {case["id"] for case in cases}                                                              # 요청한 두 연번이 문서 ID로 모두 구성됐는지 확인
    question = "통칙 제3호와 제16부 주 제2호를 알려줘"                                                                                          # 두 종류의 규칙 근거가 필요한 동일 질의
    rules = mine.rule_documents(question, cases, [], 2)                                                                           # 복수 구성품 질문의 규칙 근거 문서 조립
    assert rules and rules == theirs.rule_documents(question, cases, [], 2)                                                       # 문서가 존재하고 두 구현 결과가 같은지 확인


# ==============================================================
# 금지된 자료는 Vector·BM25·직접 조회에서 빠지고 허용 자료는 남는지 확인
# ==============================================================
@needs_oracle
def test_restricted_sources_are_left_out_of_search(repositories, rows):
    repository = repositories[1]                                                                                                  # 정책 필터를 적용할 Project Oracle Repository
    policy = DataUsagePolicy(rows)                                                                                                # 저장된 정책 행의 판정 결과를 메모리 객체로 구성

    for kind in ("FIXED_CHUNK", "STANDARD_ITEM", "STRATEGIC", "TRADE_MEASURE"):                                                   # 현재 SQL 검색에서 허용되지 않는 자료 유형 순회
        assert policy.allowed(kind, SQL_PATH) == []                                                                               # 종류별 정책 허용 ID 목록이 비었는지 확인
    before = project_search.TradeSearchService(None, repository, policy).corpus                                                   # 변경 전 검색 코퍼스를 캐시 기준으로 저장

    blocked = changed(rows, CLSF_DECISION, "NOT_USE")                                                                             # 실제 테이블을 바꾸지 않고 결정 자료 정책을 사본에서 제한
    after = project_search.TradeSearchService(None, repository, blocked).corpus                                                   # 정책이 바뀌면 다시 만든다
    assert after is not before                                                                                                    # 정책 변경 때 다른 캐시 인스턴스가 만들어지는지 확인
    assert {chunk["document_kind"] for chunk in after.chunks} == {project_search.RULE_KIND}                                       # 제한 사례는 제외되고 허용 규칙 청크는 유지
    assert repository.search_chunks_by_vector(blocked, [0.01] * 1536, project_search.CASE_KIND, 5) == []                          # Vector 검색도 제한된 결정 자료를 반환하지 않음
    assert repository.decision_ids_by_entry(blocked, [193]) == []                                                                 # 원문 결정 ID 직접 조회의 정책 적용 확인
    assert repository.load_hs_headings(changed(rows, HS_CODE, "REVIEW")) == []                                                    # 검토 중인 HS 자료는 색인 대상에서 제외
    assert repository.load_chunks(changed(rows, RULE_DOC, "NOT_USE")) != []                                                       # 규칙 자료를 제한해도 허용 사례는 남아 있는지 확인
    assert repository.rates_for(changed(rows, TARIFF_RATE, "NOT_USE"), ["KOR"], ["330499"]) == {}                                 # 관세 원천 제한이 SQL 조회 결과에 적용되는지 확인
