"""평가 실행 도구의 질문 분류·호출 계획·평가 레코드 변환을 확인한다.

일반 시험은 저장된 QUESTION_SET.json과 순수 변환 함수를 사용하며 실제 평가나 유료 API 호출은 하지 않는다.
레코드 생성 비교만 TRADE_TCA_INTEGRATION=1일 때 실제 Oracle 검색 결과를 읽기 전용으로 사용한다.
"""

import os                                                                                                                    # Oracle을 조회하는 시험의 실행 조건 확인

import pytest                                                                                                                # Oracle 조건부 skip과 예외 발생 검증에 사용

from trade_compliance_assistant.tools.evaluate import (BudgetGuard, UsageMeter, call_plan, case_ranking,
                                                                          load_questions, summarize_checks, to_record)       # 평가 입력·실행 계획·레코드 요약을 담당하는 도구 함수


# ==============================================================
# 저장된 Golden Set을 전체·지원·미지원 집합으로 나누고 지정 ID를 찾는지 확인
# ==============================================================
def test_question_set_is_split_into_supported_and_unsupported():
    _, everything = load_questions()                                                                                         # 조건 필터 없이 전체 Golden Set 로딩
    _, supported = load_questions("supported")                                                                               # 실제 검색 대상 문항만 선택
    _, unsupported = load_questions("unsupported")                                                                           # 미지원 예상 문항만 별도로 선택
    assert (len(everything), len(supported), len(unsupported)) == (40, 25, 15)                                               # 세 집합의 크기와 분류 누락 여부 확인
    assert [q["decision_entries"] for q in load_questions(ids=["A01"])[1]] == [[57]]                                         # 지정 ID의 정답 원문 연번이 유지되는지 확인


# ==============================================================
# 평가 호출 계획만 계산하고 실행하지 않으며 RAGAS 선택 여부를 구분하는지 확인
# ==============================================================
def test_plan_counts_calls_without_running():
    _, questions = load_questions()                                                                                          # 호출 계획에 사용할 전체 평가 질문 입력
    plan = call_plan(questions, ["simple"], ragas=True)                                                                      # 실제 실행 없이 simple·RAGAS 예상량을 계산
    held = sum(q["hold_expected"] == "YES" for q in questions)                                                               # 답변 보류가 예상되는 문항 수를 세어 RAGAS 제외량 산출
    assert plan["app_llm_calls_max"] == 120 and plan["app_embedding_calls_max"] == 40                                        # 앱 답변·임베딩의 예상 최대 호출 수 확인
    assert plan["ragas_answers_max"] == 40 - held                                                                            # 답변 보류 문항은 RAGAS 대상에서 빠지는지 확인
    assert call_plan(questions, ["simple"], ragas=False)["ragas_llm_calls"] == 0                                             # 선택하지 않은 RAGAS의 예상 호출은 0


# ==============================================================
# 실제 검색 결과를 평가 레코드로 변환하면서 정답 ID·검색 순위·코드 검사를 보존하는지 확인
# ==============================================================
@pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                    reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")
def test_record_is_built_from_real_search_results():
    from trade_compliance_assistant.simple.controller.trade_controller import create_resources                               # 평가용 Repository와 검색 객체를 조립하는 실제 Controller
    from trade_compliance_assistant.simple.service.trade_search_service import TradeSearchService                            # 평가 데이터에 따라 검색 호출을 수행할 업무 Service

    repository = create_resources()[0]                                                                                       # 실제 Controller의 조립 경로에서 Oracle Repository 생성
    search = TradeSearchService(None, repository)                                                                            # 검색 입력과 결과를 평가 레코드 형식으로 변환할 Service
    question = load_questions(ids=["A01"])[1][0]                                                                             # 단일 평가 문항의 질문·정답 자료 선택
    chunks = {chunk["chunk_id"]: chunk for chunk in search.corpus.chunks}                                                    # 검색 결과 ID에서 원문 청크를 찾을 색인 구성
    found = search.corpus.search_chunks(question["question"], "CLASSIFICATION_DECISION", 12)                                 # BM25로 결정 사례 종류의 상위 결과를 요청
    hits = [{**chunks[chunk_id], "group": "결정 사례", "final_rank": rank}                                                       # 검색 청크를 평가용 그룹·순위가 포함된 히트로 변환
            for rank, chunk_id in enumerate(found, start=1)]
    ranking = case_ranking({"chunk_hits": hits})                                                                             # 정렬된 검색 결과를 CASE 문서 ID 목록으로 변환
    assert ranking and all(item.startswith("CASE:") for item in ranking)                                                     # 결과가 비지 않고 모두 결정 사례 ID인지 확인

    # type()으로 시험 한 번에 쓸 최소 속성 객체를 만들어 필요한 연번만 전달한다.
    cases = search.case_documents(type("Entries", (), {"entry_numbers": [57]})(), hits)                                      # 동적 속성 객체로 요청 연번만 전달하는 테스트 입력
    result = {"status": "SEARCH_ONLY", "documents": cases, "chunk_hits": hits, "hs_candidates": [],                          # 답변 없이 근거만 반환하는 기존 검색 결과 계약을 구성
              "restrictions": [], "gaps": []}
    record = to_record(question, "simple", result, 1.0)                                                                      # 검색 결과와 입력 정답을 고정 평가 레코드로 변환
    assert record["gold"] == ["CASE:57"] and record["rankings"]["Evidence"][0] == "CASE:57"                                  # 원문 정답 ID와 첫 검색 순위가 모두 보존되는지 확인
    assert record["checks"]["codes_in_evidence"] == 1.0 and record["checks"]["foreign_tariff_documents"] == 0                # 근거에 코드가 있고 외국 관세 문서가 없다는 정적 검사 결과 확인
    assert "answer" not in record                                                                                            # 검색 전용 레코드에 답변 필드를 임의 생성하지 않음
    assert summarize_checks([record])["simple:supported"]["codes_in_evidence"] == (1.0, 1)                                   # 그룹 요약이 점수와 평가 건수를 함께 유지


# ==============================================================
# 예상 비용 한도를 넘기면 후속 평가 호출 전에 종료 예외가 발생하는지 확인
# ==============================================================
def test_budget_guard_stops_before_the_limit_is_passed():
    meter = UsageMeter()                                                                                                     # 호출량·비용 기록을 누적할 계측 객체 생성
    guard = BudgetGuard(meter, 0.01)                                                                                         # 1센트 상한을 적용하는 사전 검사 객체
    guard.check()                                                                                                            # 현재 누적 비용이 한도 이내인 첫 상태 검사
    guard.add(0.02)                                                                                                          # 한도를 넘기는 비용을 시험용으로 기록

    with pytest.raises(SystemExit):                                                                                          # 한도 초과 뒤에는 다음 실행을 시작하지 않고 종료해야 함
        guard.check()                                                                                                        # 누적 비용을 다시 비교해 중지 조건 확인
