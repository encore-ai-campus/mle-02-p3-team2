"""TCA_DATA_USAGE 정책 행의 판정 규칙과 Simple 검색 경로 적용을 확인한다.

앞부분은 합성 행을 입력한 순수 정책 시험이다. 뒤쪽은 환경변수로 켠 경우에만 실제 Oracle을
읽기 전용 조회하며, 정책 변경은 읽어 온 행의 사본으로 흉내 낸다. 질문 분석은 실제 코드 규칙을
통과하고 OpenAI 실제 전송은 conftest가 막는다.
"""

import os                                                                                                                    # 실제 Oracle 시험을 켜는 환경변수 확인

import pytest                                                                                                                # 매개변수 시험·Fixture·조건부 skip·예외 검증에 사용

from trade_compliance_assistant.simple.service.data_usage_service import (CLSF_DECISION, EMBEDDING_PATH,
                                                                                  HS_CODE, NOT_SECURED, RAG_PATH,
                                                                                  RULE_DOC, SQL_PATH, TARIFF_RATE,
                                                                                  UNREGISTERED, DataUsagePolicy)             # 정책 판정 대상 코드와 구현 객체


# ==============================================================
# 정책 판정 테스트에서 사용할 최소 데이터 사용 행을 구성
# ==============================================================
def row(artifact: str = "A1", kind: str = TARIFF_RATE, no: int = 1, load: str = "VERIFIED", usage: str = "USE",
        release: str = "2026", **terms) -> dict:
    # **terms는 호출자가 지정한 사용 조건만 기본 필드 위에 펼쳐 덮어쓴다.
    # 입력: 출처·종류·판정 순번·적재 상태·사용 상태·공개 판본
    # 반환: 실제 DataUsagePolicy가 읽는 필드 구조의 딕셔너리
    return {"source_artifact_id": artifact, "data_kind_cd": kind, "usage_no": no, "load_state_cd": load,                     # 실제 정책 객체가 읽는 필드명에 맞춘 합성 행 생성
            "data_usage_cd": usage, "release_key": release, "source_as_of": "20251231",
            "sql_allowed": 1, "rag_allowed": 1, "embedding_allowed": 1, **terms}


# ---------------------------------------------------------------- 판정 규칙
# ==============================================================
# 적재 검증·사용 판정·경로별 조건이 허용 또는 차단 사유로 변환되는지 확인
# ==============================================================
@pytest.mark.parametrize(("change", "reason"), [
    ({}, None),
    ({"usage": "NOT_USE"}, "NOT_USE"),
    ({"usage": "REVIEW"}, "REVIEW"),
    ({"usage": "SOMETHING_NEW"}, "NOT_USE"),
    ({"load": "LOADED"}, "NOT_VERIFIED"),
    ({"load": "FAILED", "usage": "CONDITIONAL"}, "NOT_VERIFIED"),
    ({"usage": "CONDITIONAL"}, None),
    ({"usage": "CONDITIONAL", "release": "20251231"}, "CONDITION_NOT_IMPLEMENTED"),                                          # 적용 연도를 알 수 없다
    ({"usage": "CONDITIONAL", "release": None}, "CONDITION_NOT_IMPLEMENTED"),
    ({"sql_allowed": 0}, "TERMS"),
    ({"sql_allowed": None}, "TERMS"),                                                                                        # 이용 조건 미등록
])
def test_only_verified_permitted_rows_are_usable(change, reason):
    # 입력: 기본 정책 행에 덮어쓸 필드와 기대 차단 사유
    assert DataUsagePolicy([row(**change)]).block_reason("A1", TARIFF_RATE, SQL_PATH) == reason                              # 각 매개변수 정책 행이 기대한 허용·차단 사유로 판정되는지 확인


# ==============================================================
# 미등록 자료와 조건 구현이 없는 조건부 자료가 검색 허용 목록에서 제외되는지 확인
# ==============================================================
def test_unregistered_data_is_blocked_and_conditions_without_logic_are_not_exposed():
    policy = DataUsagePolicy([row(kind="STRATEGIC", usage="CONDITIONAL")])                                                   # 전략물자만 등록한 정책을 구성
    assert policy.block_reason("A9", TARIFF_RATE, SQL_PATH) == UNREGISTERED                                                  # 등록하지 않은 자료 ID는 검색 허용 대상이 아님
    assert policy.block_reason("A1", TARIFF_RATE, SQL_PATH) == UNREGISTERED                                                  # 같은 파일 ID라도 종류가 다르면 미등록으로 판단
    assert policy.allowed("STRATEGIC", SQL_PATH) == []                                                                       # 조건 처리 로직이 없는 종류는 허용 목록에 노출하지 않음


# ==============================================================
# 같은 자료의 여러 판정 중 순번이 가장 높은 최신 판정이 먼저 선택되는지 확인
# ==============================================================
@pytest.mark.parametrize(("old", "new", "expected"), [("USE", "NOT_USE", []), ("NOT_USE", "USE", ["A1"]),
                                                      ("USE", "REVIEW", [])])
def test_latest_verdict_wins_before_the_state_is_filtered(old, new, expected):
    # 입력 목록은 최신 행을 먼저 배치해 행 정렬에 기대지 않음을 검증
    rows = [row(no=2, usage=new), row(no=1, usage=old)]                                                                      # 최신 판정을 먼저 놓아 입력 정렬에 의존하지 않도록 구성
    assert DataUsagePolicy(rows).allowed(TARIFF_RATE, SQL_PATH) == expected                                                  # 높은 순번의 판정만 반영한 허용 ID 목록 비교


# ==============================================================
# SQL 조회 허용과 임베딩 경로 허용을 별도 조건으로 판정하는지 확인
# ==============================================================
def test_each_path_needs_its_own_permission():
    policy = DataUsagePolicy([row(kind=CLSF_DECISION, embedding_allowed=0)])                                                 # RAG 허용·임베딩 금지 조건을 갖는 결정 자료 행
    assert policy.allowed(CLSF_DECISION, RAG_PATH) == ["A1"]                                                                 # 일반 검색 경로에서는 정책 허용을 확인
    assert policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH) == []                                                     # 임베딩 경로를 추가하면 별도 금지 조건이 적용되는지 확인


# ==============================================================
# 정책 내용이 바뀐 경우에만 캐시 식별 서명이 달라지는지 확인
# ==============================================================
def test_signature_changes_with_verdict_or_terms():
    base = DataUsagePolicy([row()]).signature                                                                                # 최초 정책 상태의 캐시 비교 서명
    assert DataUsagePolicy([row()]).signature == base                                                                        # 동일한 데이터는 같은 서명을 만들어 캐시를 재사용
    assert DataUsagePolicy([row(), row(no=2, usage="NOT_USE")]).signature != base                                            # 새 판정 행은 서명을 바꾸는지 확인
    assert DataUsagePolicy([row(rag_allowed=0)]).signature != base                                                           # 사용 조건 변경도 서명에 반영되는지 확인


# ==============================================================
# 기준일에 해당하는 관세율 원천만 선택하고 보장 기간 이후는 미확보로 처리하는지 확인
# ==============================================================
def test_tariff_files_of_two_years_are_never_mixed():
    policy = DataUsagePolicy([row("Y2026", usage="CONDITIONAL", release="2026"),                                             # 연도별로 공개 판본이 다른 관세 원천 정책
                              row("Y2027", usage="CONDITIONAL", release="2027")])
    files = ["Y2026", "Y2027"]                                                                                               # 서로 다른 관세율 판본 파일의 식별자
    assert policy.tariff_sources(files, "20261231")[0] == ["Y2026"]                                                          # 2026년 마지막 날에는 같은 판본만 선택
    assert policy.tariff_sources(files, "20270101")[0] == ["Y2027"]                                                          # 다음 연도 시작부터 새 판본을 선택
    assert policy.tariff_sources(files, "20280101")[:2] == ([], NOT_SECURED)                                                 # 보장 기간 밖은 자료 미확보 상태를 반환


# ==============================================================
# 확인된 한국 판본에만 코드로 등록된 제공 기준일을 반환하는지 확인
# ==============================================================
def test_korean_publication_date_is_known_only_for_the_checked_release():
    policy = DataUsagePolicy([row("Y2026", release="2026"), row("Y2027", release="2027")])                                   # 확인된 판본과 미확인 판본을 함께 둔 정책
    assert policy.korean_tariff_as_of("Y2026") == "20260211"                                                                 # 코드에 확인된 한국 판본만 제공 기준일이 알려짐
    assert policy.korean_tariff_as_of("Y2027") is None                                                                       # 미확인 판본에 임의 기준일을 붙이지 않음
    assert policy.korean_tariff_as_of("A9") is None                                                                          # 알 수 없는 자료 ID도 기준일 미확인으로 처리


# ---------------------------------------------------------------- 실제 Oracle (읽기 전용)
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")                                      # 통합 시험 실행 조건을 여러 함수에서 재사용


# ==============================================================
# 실제 무역 Repository를 모듈 단위로 생성하는 Oracle Fixture
# ==============================================================
@pytest.fixture(scope="module")
def repository():
    from trade_compliance_assistant.simple.controller.trade_controller import create_resources            # 실제 Controller의 객체 조립 결과에서 Repository를 준비
    return create_resources()[0]                                                                                             # 조립된 업무 객체 튜플에서 Repository만 반환


# ==============================================================
# 실제 저장소에서 읽은 정책 행을 통합 시험들에 공유
# ==============================================================
@pytest.fixture(scope="module")
def rows(repository):
    return repository.select("select_usage_policy")                                                                          # 업무 Repository의 고정 Mapper로 정책 행을 읽기 전용 조회


# ==============================================================
# DB 행은 바꾸지 않고 지정 종류에 더 높은 순번의 새 판정이 생긴 상황을 구성
# ==============================================================
def changed(rows: list[dict], kind: str, usage: str) -> DataUsagePolicy:
    """DB 는 그대로 두고, 읽어 온 판정의 다음 순번을 하나 더한 것처럼 만든 정책."""
    # 반환: 원래 행과 사본 행을 함께 읽는 DataUsagePolicy
    # 딕셔너리 합집합은 각 원본 행을 복사하고 순번과 사용 판정만 새 값으로 덮어쓴다.
    return DataUsagePolicy(rows + [{**item, "usage_no": item["usage_no"] + 1, "data_usage_cd": usage}                        # 원본 정책 행을 보존하며 지정 자료 종류의 다음 판정 행을 덧붙임
                                   for item in rows if item["data_kind_cd"] == kind])


# ==============================================================
# 실제 Repository와 Service를 연결해 질문 하나를 검색 전용으로 처리
# ==============================================================
def retrieve(repository, question: str, policy: DataUsagePolicy | None = None) -> dict:
    # 입력: 질문 및 선택 정책
    # 반환: Controller가 만든 검색 결과 구조
    from trade_compliance_assistant.simple.controller.trade_controller import TradeController             # 데이터 사용 정책의 허용·제한 분기를 검사할 Controller
    from trade_compliance_assistant.simple.service.trade_search_service import TradeSearchService         # Oracle 검색 대신 정책 및 검색 호출 경계를 검사할 Search Service
    search = TradeSearchService(None, repository, policy)                                                                    # 정책을 고정 주입해 실제 검색 흐름의 판정만 관찰
    return TradeController().respond(search, None, question, True, lambda step: None)                                        # 화면 추적 콜백만 비우고 검색 전용 Controller 응답 반환


# ==============================================================
# 적재 정책이 한국 관세율과 HS 자료만 허용하고 미지원 데이터 종류는 제외하는지 확인
# ==============================================================
@needs_oracle
def test_loaded_policy_supports_only_korea_and_keeps_foreign_hs_codes(repository, rows):
    policy = DataUsagePolicy(rows)                                                                                           # 읽기 전용으로 가져온 실제 정책행을 판정 객체로 구성
    assert repository.supported_territories(policy) == {"KOR"}                                                               # 현행 정책이 관세율 지원 국가를 한국으로 제한하는지 확인
    assert len(policy.allowed(TARIFF_RATE, SQL_PATH)) == 1                                                                   # SQL 조회 허용 관세 원천이 예상 한 건인지 확인
    assert len(policy.allowed(HS_CODE, SQL_PATH)) == 4                                                                       # 국내 2 + 미국·대만 2: 관세율 정책과 별도 보존, 4개국 밖 영역 자료는 정비로 삭제됨
    for kind in ("FIXED_CHUNK", "STANDARD_ITEM", "STRATEGIC", "TRADE_MEASURE"):                                              # 현행 SQL 조회에서 제외해야 하는 자료 종류 순회
        assert policy.allowed(kind, SQL_PATH) == []                                                                          # 각 종류가 업무 검색 허용 목록에 들어오지 않는지 확인


# ==============================================================
# 한국 2026 관세율 질문이 실제 근거와 조건부 사용 안내를 반환하는지 확인
# ==============================================================
@needs_oracle
def test_korean_2026_rates_are_answered_with_conditional_notice(repository):
    result = retrieve(repository, "330499 를 한국으로 수입하면 관세율은?")                                                                # 정책 허용된 한국 관세율 질문의 검색 전용 결과
    assert [doc["id"] for doc in result["documents"]] == ["TARIFF:KOR:330499"]                                               # 검색 근거가 요청 국가와 HS 번호에 일치
    assert result["restrictions"] == [] and "2026년 적용 자료" in result["usage_notices"][0]                                      # 정책 차단은 없고 판본 조건 안내가 포함되는지 확인


# ==============================================================
# 정책 제한과 실제 자료 누락이 서로 다른 응답 상태·메시지로 구분되는지 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("question", "reason", "word"), [
    ("330499 를 대만에 수출하면 관세율은?", "NOT_USE", "지원하지 않는 자료"),               # 4개국 중 관세율 사용 판정이 NOT_USE 인 대만(정책 제한 검증 유지)
    ("2027-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?", NOT_SECURED, "2027년 관세율은 자료 미확보"),
])
def test_restricted_tariff_is_distinguished_from_missing_data(repository, question, reason, word):
    result = retrieve(repository, question)                                                                                  # 정책 차단 또는 보장되지 않은 날짜 검색 결과
    assert result["documents"] == []                                                                                         # 제한된 자료가 답변 근거 목록에 섞이지 않았는지 확인
    assert [item["reason"] for item in result["restrictions"]] == [reason]                                                   # 예상한 정책 코드 하나만 제한 사유로 반환
    assert word in result["restrictions"][0]["message"]                                                                      # 사용자용 안내에 조건별 설명이 포함되는지 확인
    assert not any("자료가 없습니다" in gap for gap in result["gaps"])                                                              # 정책 제한을 단순 자료 누락 메시지와 혼동하지 않음


# ==============================================================
# 정비로 자료를 삭제한 국가(베트남)는 정책 제한이 아닌 자료 없음으로 처리하고 세율을 답하지 않는지 확인
# ==============================================================
@needs_oracle
def test_country_outside_the_four_has_no_rate_data_and_no_rate_is_answered(repository):
    from trade_compliance_assistant.simple.controller.trade_controller import TradeController             # 정책 판정 이후 검색 호출을 검사할 Controller

    result = retrieve(repository, "330499 를 베트남에 수출하면 관세율은?")                                                       # 검색 전용 경로에서 삭제된 영역 질문 처리
    assert result["documents"] == [] and result["restrictions"] == []                                                            # 세율 근거가 없고 정책 제한(NOT_USE)이 아니라 자료 없음으로 구분되는지 확인
    assert any("베트남의 HS 330499 현재 관세율 자료가 없습니다" in gap for gap in result["gaps"])                                      # 자료 없음 사유가 사용자 안내에 남는지 확인
    answer = TradeController().run("330499 를 베트남에 수출하면 관세율은?")                                                         # 일반 업무 Controller 경로에서도 같은 질문 처리
    assert (answer["status"], answer["withheld_reason"]) == ("WITHHELD", "NO_EVIDENCE")                                          # 답변 보류와 근거 없음 사유(정책 제한과 다른 코드) 확인
    assert answer["documents"] == [] and "%" not in answer["answer"]                                                             # 미지원 국가의 세율이 답변에 들어가지 않는지 확인


# ==============================================================
# 요청 기준일이 세율 유효 시작일보다 이르면 정책 차단이 아닌 자료 공백으로 처리하는지 확인
# ==============================================================
@needs_oracle
def test_past_date_before_validity_is_no_data_not_a_policy_restriction(repository):
    result = retrieve(repository, "2025-01-01 기준으로 330499 를 한국으로 수입하면 관세율은?")                                                # 확인된 시작일보다 이른 기준일을 검색에 전달
    assert result["documents"] == [] and result["restrictions"] == []                                                        # 사용 정책 차단이 아니라 날짜 필터로 자료가 빠졌는지 확인
    assert any("현재 관세율 자료가 없습니다" in gap for gap in result["gaps"])                                                           # 결과 공백을 설명하되 정책 제한으로 표시하지 않음


# ==============================================================
# Controller가 제한된 외국 관세율 질문을 답변 보류와 정책 사유로 반환하는지 확인
# ==============================================================
@needs_oracle
def test_controller_withholds_foreign_tariff_with_policy_reason(repository):
    from trade_compliance_assistant.simple.controller.trade_controller import TradeController             # 정책 판정 이후 검색 호출을 검사할 Controller

    result = TradeController().run("330499 를 대만에 수출하면 관세율은?")                                                                # 일반 업무 Controller 경로에서 NOT_USE 국가 질문 처리
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "POLICY_RESTRICTED")                                # 답변 보류와 정책 제한 상태 코드 확인
    assert "지원하지 않는 자료" in result["answer"] and result["documents"] == []                                                    # 안내는 주되 허용되지 않은 문서는 반환하지 않음


# ==============================================================
# 정책 판정 변경이 Vector·BM25·결정 조회·세율 조회와 캐시 재생성에 함께 반영되는지 확인
# ==============================================================
@needs_oracle
def test_policy_change_is_applied_to_rates_search_index_and_cache(repository, rows):
    from trade_compliance_assistant.simple.service.trade_search_service import (CASE_KIND, RULE_KIND,     # 검색 종류 식별값과 실제 검색 동작을 함께 확인할 상수·Service
                                                                                           TradeSearchService)
    current = DataUsagePolicy(rows)                                                                                          # 현재 정책으로 검색할 때의 기준 코퍼스 생성
    before = TradeSearchService(None, repository, current).corpus                                                            # 현재 허용 자료 종류를 기준 객체로 보관
    assert {chunk["document_kind"] for chunk in before.chunks} == {CASE_KIND, RULE_KIND}                                     # 결정 사례와 규칙 청크가 모두 포함된 상태 확인

    blocked = changed(rows, CLSF_DECISION, "NOT_USE")                                                                        # DB를 바꾸지 않고 결정 자료의 사용 판정 사본을 제한
    after = TradeSearchService(None, repository, blocked).corpus                                                             # 변경 정책 서명에 따라 새 검색 코퍼스 구성
    assert after is not before and {chunk["document_kind"] for chunk in after.chunks} == {RULE_KIND}                         # 캐시 객체가 교체되고 제한된 자료가 빠지는지 확인
    assert after.search_chunks("픽업트럭 트럭캠퍼", CASE_KIND, 3) == []                                                              # BM25 색인에도 없다
    assert repository.search_chunks_by_vector(blocked, [0.01] * 1536, CASE_KIND, 5) == []                                    # 정책 제한 자료는 고정 벡터 검색 결과에서도 제외
    assert repository.decision_ids_by_entry(blocked, [193]) == []                                                            # 원문 결정 조회도 허용되지 않는지 확인
    assert repository.rates_for(changed(rows, TARIFF_RATE, "NOT_USE"), ["KOR"], ["330499"]) == {}                            # 관세 원천 제한은 세율 조회 결과에 반영
    assert repository.load_hs_headings(changed(rows, HS_CODE, "REVIEW")) == []                                               # 검토 상태로 바뀐 HS 자료는 목록에서 제외
    remaining = repository.load_chunks(changed(rows, RULE_DOC, "NOT_USE"))                                                   # 규칙 문서만 별도로 제한한 검색 자료 목록
    assert {chunk["document_kind"] for chunk in remaining} == {CASE_KIND}                                                    # 허용 결정 청크만 남는지 확인

    again = TradeSearchService(None, repository, current).corpus                                                             # 되돌리면 다시 만든다
    assert len(again.chunks) == len(before.chunks)                                                                           # 원래 정책 복귀 시 기준 문서 수가 다시 확보되는지 확인


# ==============================================================
# 외국 관세율 파일 사용을 허용하면 국가 코드 변경 없이 세율 행을 조회하는지 확인
# ==============================================================
@needs_oracle
def test_allowing_a_foreign_file_needs_no_country_code_change(repository, rows):
    opened = changed(rows, TARIFF_RATE, "USE")                                                                               # DB 행 대신 읽은 정책 사본에서 외국 파일 사용을 허용
    assert {"TWN", "USA"} <= repository.supported_territories(opened)                                                        # 국가 마스터를 바꾸지 않아도 파일 정책으로 국가가 노출됨
    assert "VNM" not in repository.supported_territories(opened)                                                             # 정비로 자료를 삭제한 영역은 정책을 열어도 지원 국가가 되지 않음
    document = repository.tariff_document("TWN", "330499", "33049990",                                                       # 시험 국가·HS에 대한 Oracle 세율 문서 구성
                                          repository.rates(opened, "TWN", "330499"))
    assert {rate["rate_kind"]: rate["raw"] for rate in document["rates"]} == {                                               # 대만 일반세율(MFN) 원문 값 확인
        "MFN": "0%"}
    assert document["source_as_of"] == "20251231" and document["start_unknown_count"] == len(document["rates"])              # 원천 제공일 및 시작일 미확인 수를 모든 반환 행과 비교
    past = repository.rates_for(opened, ["TWN"], ["330499"], "20240501")                                                     # 세율 시작 전 과거 날짜로 별도 조회
    assert past == {}                                                                                                        # 확인된 시작일보다 앞선 기간에는 행을 반환하지 않음


# ==============================================================
# 정책 조회 실패 때 기존 캐시를 근거로 허용하는 fallback이 없는지 확인
# ==============================================================
@needs_oracle
def test_policy_read_failure_does_not_fall_back_to_allowing(repository):
    # ==============================================================
    # 테스트 안에서 정책 조회 실패를 구분할 전용 예외 타입
    # ==============================================================
    class Broken(Exception):
        pass

    from trade_compliance_assistant.simple.service.trade_search_service import TradeSearchService         # 검색어 전달 및 필터링 결과를 확인할 Search Service

    # ==============================================================
    # 정책을 읽으려는 시점에 Broken 예외를 발생시키는 지역 함수
    # ==============================================================
    def fail():                                                                                                              # 정책 저장소 장애를 재현하는 중첩 함수
        raise Broken                                                                                                         # 허용 여부를 알 수 없으면 예외로 검색을 중단해야 함

    original = repository.load_policy                                                                                        # 저장소 메서드 원본을 격리 복구용으로 보관
    assert TradeSearchService(None, repository).corpus.chunks                                                                # 이전 캐시가 이미 있는 상태를 먼저 준비
    repository.load_policy = fail                                                                                            # 다음 정책 조회만 실패 함수로 잠시 교체
    try:                                                                                                                     # 예외 검증 후에도 저장소 객체를 원래대로 복구
        with pytest.raises(Broken):                                                                                          # 실패를 허용 결과로 삼지 않고 예외 전파를 기대
            retrieve(repository, "330499 를 한국으로 수입하면 관세율은?")                                                                 # 캐시가 있어도 새 정책 조회가 실패하면 요청을 중단
    finally:                                                                                                                 # Assertion 실패 여부와 무관하게 정리 실행
        repository.load_policy = original                                                                                    # 다음 테스트에 영향을 주지 않도록 메서드 복구


# ==============================================================
# 서로 다른 정책으로 동시 검색해도 캐시 인덱스가 요청 사이에 섞이지 않는지 확인
# ==============================================================
@needs_oracle
def test_concurrent_requests_never_share_an_index_built_with_another_policy(repository, rows):
    from concurrent.futures import ThreadPoolExecutor                                                                        # 동시 검색 호출 시 스레드 풀 실행을 확인할 도구

    from trade_compliance_assistant.simple.service.trade_search_service import (CASE_KIND, RULE_KIND,     # 검색 종류별 동작 및 호출 인자를 확인할 상수·Service
                                                                                           TradeSearchService)
    current, blocked = DataUsagePolicy(rows), changed(rows, CLSF_DECISION, "NOT_USE")                                        # 허용 정책과 제한 정책을 동시에 비교할 입력 준비

    # ==============================================================
    # 한 정책으로 새 Service를 구성해 현재 코퍼스에 포함된 자료 종류를 반환
    # ==============================================================
    def kinds(policy):
        return {chunk["document_kind"] for chunk in TradeSearchService(None, repository, policy).corpus.chunks}              # 주어진 정책으로 생성된 코퍼스의 자료 종류 집합 반환

    with ThreadPoolExecutor(max_workers=4) as pool:                                                                          # 번갈아 요청해 색인을 계속 다시 만들게 한다
        results = list(pool.map(kinds, [current, blocked] * 3))                                                              # 두 정책 호출을 번갈아 세 번 실행해 캐시 간섭 확인
    assert results == [{CASE_KIND, RULE_KIND}, {RULE_KIND}] * 3                                                              # 각 요청이 자기 정책의 인덱스만 읽었는지 순서대로 비교


# ==============================================================
# 한 요청 처리 도중 정책 판정이 바뀌면 기존 검색 결과를 폐기하는지 확인
# ==============================================================
@needs_oracle
def test_policy_change_during_a_request_discards_the_result(repository, rows):
    from trade_compliance_assistant.simple.controller.trade_controller import TradeController             # Controller 응답과 정책 판정 결과를 확인할 객체

    original = repository.load_policy                                                                                        # 진행 중 복구를 위해 정책 조회 메서드 원본 저장
    blocked = changed(rows, TARIFF_RATE, "NOT_USE")                                                                          # 요청 중 전환될 정책 판정의 사본

    # ==============================================================
    # 검색 중 지정 단계에 도달하면 이후 정책 조회 결과를 바꾸는 진행 콜백
    # ==============================================================
    def change_policy(step):                                                                                                 # 검색이 시작된 뒤 정책이 바뀌는 상황 (격리)
        if step == "국가별 관세율 확인 중":                                                                                           # 검색이 기존 정책으로 시작된 이후 단계인지 판정
            repository.load_policy = lambda: blocked                                                                         # 다음 조회부터 차단 정책을 반환하는 클로저 설치

    try:
        result = TradeController().run("330499 를 한국으로 수입하면 관세율은?", search_only=True,                                         # 진행 단계 콜백에서 정책이 변하는 읽기 전용 검색 요청
                                       progress=change_policy)
    finally:
        repository.load_policy = original                                                                                    # 진행 중 정책 변경이 있더라도 원본 메서드 복구
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "POLICY_CHANGED")                                   # 이전 판정과 달라진 결과를 사용자에게 보류 상태로 반환
    assert result["documents"] == [] and result["chunk_hits"] == []                                                          # 정책 변경 전에 수집한 근거를 최종 응답에서 폐기


# ==============================================================
# HS 코드 사용이 제한되면 해당 코드에서 가져온 품명 표시도 비우는지 확인
# ==============================================================
@needs_oracle
def test_tariff_names_follow_hs_code_policy(repository, rows):
    rates = repository.rates(changed(rows, HS_CODE, "NOT_USE"), "KOR", "330499")                                             # HS 품명 정책만 제한한 사본으로 세율 행 조회
    assert rates and {rate["name_ko"] for rate in rates} == {None}                                                           # 세율은 유지하되 제한된 코드의 한국어 품명은 비움
