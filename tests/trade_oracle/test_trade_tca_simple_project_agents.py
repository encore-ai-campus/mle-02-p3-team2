"""simple_project의 Planner·Supervisor·Agent·Verification·복구·Guardrails 흐름을 확인한다.

대부분의 업무 실행 시험은 TRADE_TCA_INTEGRATION=1에서만 실행하며, Oracle은 읽기 전용이다.
OpenAI·Guardrails 판정은 승인된 MockLLM으로 대체하므로 실제 모델·Guardrails 엔진 품질은 검증하지 않는다.
단, 고시 연번 549의 원문 조회 시험은 환경 Marker 없이 실제 Oracle에 접속하므로 별도 주의가 필요하다.
"""

import os                                                                                                                      # Oracle 확인용 환경 변수의 활성화 조건에 사용
from pathlib import Path                                                                                                       # 독립성 검사 대상 소스 파일 경로를 구성

import pytest                                                                                                                  # 입력별 실행 경로와 예외를 검증하는 테스트 도구
from simple_project_mocks import DOC_ID                                                                                        # 기존 모의 응답에 원천 ID를 넣는 정규 표현식

from trade_compliance_assistant.simple_project.service import trade_supervisor_service as supervisor        # 규칙 기반 배정·복구 판단을 직접 검증
from trade_compliance_assistant.simple_project.controller import trade_controller                           # 실제 업무 진입점과 자원 조립 함수를 검증
from trade_compliance_assistant.simple_project.service import trade_search_service, trade_workflow_service  # Controller·검색·Workflow의 검증 대상과 추적 연결점
from trade_compliance_assistant.simple_project.controller.trade_controller import answer_trade_question     # 질문을 실행하는 공개 진입점
from trade_compliance_assistant.simple_project.service.trade_planner_service import make_plan               # 질문 분석을 실행 계획으로 바꾸는 함수
from trade_compliance_assistant.simple_project.service.question_analysis_service import QuestionAnalysis    # 품목·관세·비교 질문의 분석 입력 자료형
from trade_compliance_assistant.simple_project.repository.trade_repository import (TradeRepository,
                                                                                          numbered_goods)                      # 고시를 조회하는 Repository와 품명·세번 쌍 파서
from trade_compliance_assistant.simple_project.service.trade_search_service import mentions                 # 결정 원문이 비교 대상 품명을 포함하는지 검사
from trade_compliance_assistant.simple_project.service.trade_workflow_service import confirm_targets        # 후보와 결정 사례가 맞는지 검사
from trade_compliance_assistant.simple_project.service.trade_verification_service import (
    check_compared_codes, check_dates, check_required, check_tariff_documents, check_written_codes, policy_violations)         # 정책·날짜·세율 행·세번의 코드 검증 규칙

PACKAGE = (Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
           / "simple_project")                                                                                                 # 파일 기반 독립성 검사 대상
needs_oracle = pytest.mark.skipif(os.environ.get("TRADE_TCA_INTEGRATION") != "1",
                                  reason="TRADE_TCA_INTEGRATION=1 일 때만 실제 Oracle 을 조회")                                        # 해당 Marker를 붙인 시험만 DB 조회 허용

GOODS = {"goods": "립스틱", "components": ["립스틱"], "search_query": "입술 화장용 제품 립스틱",                                               # 립스틱 분류 질문에 대한 기존 분석 응답
         "topics": ["classification"]}
KOREA = {"goods": "", "components": [], "hs_codes": ["330499"], "importers": ["KOR"], "topics": ["tariff"]}                    # 한국 관세율 단독 조회용 HS 번호 입력
VIETNAM = {"goods": "화장품", "components": ["화장품"], "hs_codes": ["330499"], "importers": ["VNM"],                                # 정비로 자료를 삭제한 영역(정책 제한이 아닌 자료 없음)의 분석 입력
           "search_query": "기초 화장품", "topics": ["tariff"]}
TAIWAN = {"goods": "화장품", "components": ["화장품"], "hs_codes": ["330499"], "importers": ["TWN"],                                 # 분류는 가능하나 관세율 사용 판정이 NOT_USE 인 영역의 분석 입력
           "search_query": "기초 화장품", "topics": ["tariff"]}
CONCEPT = {"goods": "여러 물건", "components": ["한 상자에 담은 여러 물건"], "search_query": "소매용 세트 본질적 특성 통칙",                             # HS 후보가 필요 없는 분류 원칙 질문
           "topics": ["classification", "rule"], "question_kind": "concept"}
COMPARE = {"goods": "아동용 손가방", "components": ["손가방"], "search_query": "어린이 손가방 재질",                                            # 두 재질의 분류를 따로 찾는 비교 대상 입력
           "compare_targets": ["방직용 섬유로 만든 손가방", "실리콘으로 만든 손가방"], "topics": ["classification"]}
MIXED = {"goods": "화장품", "components": ["화장품"], "importers": ["KOR"], "search_query": "기초 화장품",                                # 분류와 한국 관세율을 함께 묻는 입력
         "topics": ["classification", "tariff"]}


# ==============================================================
# 로그에서 실행된 업무 Agent 이름을 순서대로 추출
# ==============================================================
def agents(result: dict) -> list[str]:
    return [item["agent"] for item in result["agent_log"]]                                                                     # 리스트 컴프리헨션으로 로그에서 이름만 추출


# ==============================================================
# 기존 분석 응답을 지정해 질문과 선택 옵션을 Controller로 전달
# ==============================================================
def ask(mock_llm, question: str, analysis: dict, **options) -> dict:
    mock_llm.analysis = analysis                                                                                               # 기존 모의 응답이 이번 질문에 반환할 분석 내용
    return answer_trade_question(question, **options)                                                                          # **options의 키를 이름 있는 Controller 인자로 전달





# ==============================================================
# 베트남 세율 제한에도 분류 검색을 유지하며 한국 세율 질문은 바로 자료 조회로 계획하는지 확인
# ==============================================================
def test_plan_keeps_classification_guidance_for_restricted_tariffs():
    analysis = QuestionAnalysis(**VIETNAM)                                                                                     # 딕셔너리 언패킹으로 베트남 질문 분석값을 자료형 객체로 전달
    assert make_plan("관세율은?", analysis, restricted=True)["search"] is True                                                     # 세율 제한 뒤에도 품목분류 검색 안내를 유지
    korea = make_plan("관세율은?", QuestionAnalysis(**KOREA), restricted=False)                                                    # 정책 제한이 없는 한국 관세 질문의 별도 계획
    assert (korea["search"], korea["data"], korea["hs_selection"]) == (False, True, False)                                     # 한국 관세는 바로 SQL 조회하고 검색·코드 선택을 생략


# ==============================================================
# 비교 질문은 구성품별 검색어를 만들고 세트 전체 질문은 단일 검색어를 유지하는지 확인
# ==============================================================
def test_plan_searches_each_component_of_a_comparison_question():
    analysis = QuestionAnalysis(components=["플라스틱 용기", "유리 용기"], search_query="용기")                                            # 공통 검색어와 비교할 두 구성품을 분석 결과로 준비
    assert make_plan("두 용기의 분류를 비교해 줘", analysis, False)["queries"] == ["용기", "플라스틱 용기", "유리 용기"]                              # 비교 질문은 공통어와 각 대상별 검색어를 모두 전달
    assert make_plan("두 용기를 담는 세트의 분류는?", analysis, False)["queries"] == ["용기"]                                                # 세트 전체 질문은 개별 구성품 비교로 분리하지 않음


# ==============================================================
# 배정 상한에 닿은 State에서 step_limit 보류로 끝나는지 확인
# ==============================================================
def test_supervisor_stops_at_the_step_limit():
    update = supervisor.decide({"supervisor_steps": supervisor.MAX_SUPERVISOR_STEPS, "search_only": False})                    # 최대 배정 횟수에 도달한 요청 상태를 Supervisor에 전달
    assert (update["next_agent"], update["status"], update["withheld_reason"]) == ("finish", "WITHHELD", "step_limit")         # 상한에 닿으면 실행을 닫고 안전한 보류 결과 선택


# ==============================================================
# 제한 세율·근거 밖 날짜·누락 HS 코드를 탐지하는 조건 확인
# ==============================================================
def test_code_checks_for_policy_dates_and_required_codes():
    restricted = [{"territory": "VNM"}]                                                                                        # 세율 안내 제한이 적용되는 국가 목록
    assert policy_violations("베트남 관세율은 20% 입니다.", [], restricted)                                                              # 제한 국가 세율 주장은 정책 위반으로 분류
    assert policy_violations("[TARIFF:VNM:330499]", [], restricted)                                                            # 제한 국가 문서 ID 인용도 차단
    assert policy_violations("면 100% 제품이며 관세율은 사용하지 않습니다.", [], restricted) == []                                              # 제품 혼용률을 관세 수치 주장으로 오인하지 않음
    assert check_dates("2030-01-01 까지 유효합니다.", "유효 2026-01-01 ~ 2026-12-31")                                                   # 검색 근거 유효기간 밖 날짜를 감지
    assert check_dates("2026-12-31 까지", "유효 2026-01-01 ~ 2026-12-31") == []                                                    # 유효 종료일 당일은 허용 범위에 포함
    candidates = [{"component": "유리병", "hs6": "701090"}, {"component": "플라스틱병", "hs6": "392330"}]                              # 답변에 모두 언급되어야 하는 구성품별 6자리 후보
    assert check_required("7010.90 입니다.", candidates) == ["답변에 HS 번호가 빠졌습니다: 플라스틱병"]                                           # 빠진 번호와 해당 구성품 이름을 보고
    assert check_required("7010.90 과 3923.30", candidates) == []                                                               # 두 후보 코드가 모두 언급되면 누락 오류 없음


# ==============================================================
# Agent의 읽기·쓰기 키가 LangGraph State 스키마에 존재하는지 확인
# ==============================================================
def test_every_declared_agent_state_exists_in_the_graph_state():
    keys = set(trade_workflow_service.TradeState.__annotations__)                                                              # 없는 항목은 LangGraph 가 버린다

    for name, (reads, writes) in trade_workflow_service.AGENT_STATE.items():                                                   # 읽기·쓰기 키의 합집합이 스키마 키 집합 안에 있어야 함
        assert set(reads) | set(writes) <= keys, name                                                                          # 선언된 모든 읽기·쓰기 키의 합집합을 스키마와 비교


# ==============================================================
# 평가일·영역·HS 코드가 요청과 맞을 때만 세율 조회 결과가 통과하는지 확인
# ==============================================================
def test_tariff_result_check_rejects_rows_outside_the_request():
    rate = {"national_code": "3304991000", "rate_kind": "A", "valid_start": "20260101", "valid_end": "20261231"}               # 요청 HS에 대응하는 단일 한국 세율 행
    doc = {"id": "TARIFF:KOR:330499", "kind": "tariff", "rates": [rate]}                                                       # 조회 문서 형식으로 감싼 세율 근거
    analysis = {"hs_codes": ["330499"], "importers": ["KOR"]}                                                                  # 검색 요청의 국가·HS 분석 조건
    assert check_tariff_documents([doc], analysis, [], "20261216") == []                                                       # 국가·HS·유효기간이 요청과 맞는 세율 행은 통과
    assert check_tariff_documents([doc], analysis | {"importers": ["VNM"]}, [], "20261216")                                    # 딕셔너리 병합으로 국가를 바꾸면 근거 불일치 감지
    assert check_tariff_documents([doc], analysis | {"hs_codes": ["871500"]}, [], "20261216")                                  # 요청 HS가 바뀌어도 동일 문서로 검증할 수 없음
    assert check_tariff_documents([doc], analysis, [], "20270101")                                                             # 세율 유효기간이 지난 평가 날짜는 차단


# ==============================================================
# 같은 HS6 안에서 고시가 세번을 나눈 비교에만 세부 번호를 요구하는지 확인
# ==============================================================
def test_compared_codes_are_required_only_when_a_decision_splits_them():
    case = {"id": "CASE:1", "kind": "case", "decision": {"decided_codes": ["7013.99-1000", "7013.99-9000"]}}                   # 하나의 HS6 아래 서로 다른 세부 번호를 정한 고시
    candidates = [{"component": "유리컵", "hs6": "701399"}]                                                                       # 비교 대상과 검색된 6자리 코드 후보
    evidence = {"유리컵": ["CASE:1"], "종이컵": ["CASE:1"]}                                                                          # 양쪽 대상이 같은 결정 근거를 공유하는 매핑
    assert check_compared_codes("7013.99 로 같습니다.", [case], candidates, evidence)                                               # 고시가 세부 번호를 둘로 나눴지만 답변은 HS6만 제시
    assert check_compared_codes("7013.99-1000 과 7013.99-9000 입니다.", [case], candidates, evidence) == []                        # 두 구성품 세부 번호를 모두 제시하면 검증 통과
    assert check_compared_codes("7013.99 입니다.", [case], candidates, {}) == []                                                  # 대상 근거 연결이 없으면 추가 비교 판정은 적용하지 않음
    single = case | {"decision": {"decided_codes": ["7013.99-1000"]}}                                                          # 딕셔너리 병합으로 기존 사례를 복사하고 결정 번호만 단일화
    assert check_compared_codes("7013.99 입니다.", [single], candidates, evidence) == []                                          # 결정 번호가 하나뿐이면 세부 비교 번호를 요구하지 않음
    assert check_written_codes("7013.99-5555 입니다.", "7013.99-1000")                                                            # 존재하지 않는 긴 세부번호를 별도 위반으로 감지


# ==============================================================
# 후보가 지목한 연번과 결정 HS6이 모두 맞는 경우만 비교 근거로 채택하는지 확인
# ==============================================================
def test_target_evidence_needs_both_the_selection_and_a_matching_code():
    cases = [{"id": "CASE:1", "decision": {"entry_no": 1, "decided_hs6": ["701399"]}},
             {"id": "CASE:2", "decision": {"entry_no": 2, "decided_hs6": ["940360"]}}]                                         # 연번과 확정 HS6이 다른 두 결정 원문
    candidates = [{"component": "유리 컵", "hs6": "701399", "entries": [1, 2]},
                  {"component": "종이 컵", "hs6": "482369", "entries": [1]}]                                                      # 검색 후보별 언급 연번과 후보 HS6
    assert confirm_targets(["유리 컵", "종이 컵"], candidates, cases) == {"유리 컵": ["CASE:1"], "종이 컵": []}                            # 연번과 HS6 모두 맞는 유리컵 사례만 확정 후보로 연결
    assert mentions({"text": "방직용 섬유 제 손 가 방"}, "손가방") and not mentions({"text": "짐볼"}, "손가방")                                 # 공백이 끼어도 같은 품명을 찾고 무관한 본문은 제외


NOTICE = """ㅇ 품명및종전공문
ㅇ 변경후HS 품목번호: {codes}
ㅇ 변경사유
(적용일) 안내
번호
품
명
종전공문
1
Glass
cup; A1
품목분류4과-2601
(2021.03.30.)
2
종이컵; B2
품목분류1과-1736
(2018.06.01.)
"""                                                                                                                            # 다중 표와 품명 배치 변형을 시험하는 고시 원문 템플릿


# ==============================================================
# 고시 원문의 품명과 세번이 명확하게 대응하는 경우만 짝짓는지 확인
# ==============================================================
def test_numbered_goods_pairs_only_an_unambiguous_notice():
    codes = ["7013.99-0000", "4823.69-0000"]                                                                                   # 원문에서 품명과 연결할 DB 결정 코드 목록
    body = NOTICE.format(codes="①제7013.99-0000호②제4823.69-0000호")                                                               # 명확한 원문 표기 형식으로 테스트 템플릿 치환
    assert [(g["mark"], g["item"], g["hs_code"]) for g in numbered_goods(body, codes)] == [                                    # 원문 항목 표지·품명·번호의 쌍 연결 순서를 확인
        ("①", "Glass cup; A1", codes[0]), ("②", "종이컵; B2", codes[1])]
    labelled = "ㅇ 변경후HS 품목번호: ① 유리컵: 제7013.99-0000호\n② 종이컵: 제4823.69-0000호\nㅇ 변경사유"                                            # 품명과 번호를 직접 같은 항목에 적은 별도 형식
    assert [g["item"] for g in numbered_goods(labelled, codes)] == ["유리컵", "종이컵"]                                              # 명시적 동그라미 표기가 있는 단순 형식도 파싱
    assert not numbered_goods(body, codes[:1])                                                                                 # 원문 번호와 DB 추출 세번 수가 다르면 연결 거부
    assert not numbered_goods(NOTICE.format(codes="①～③ 제7013.99-0000호"), codes[:1])                                            # 한 품명에 세 번호가 적힌 모호한 고시는 거부
    assert not numbered_goods(NOTICE.format(codes="①제7013.99-0000호 뚜껑 제4823.69-0000호"), codes)                                 # 번호와 품명 사이 연결이 불명확하면 거부
    assert not numbered_goods(body.replace("종이컵; B2", "① 종이컵"), codes)                                                         # 동일 표기 번호가 반복되어 짝짓기 모호하면 거부
    assert not numbered_goods(body.replace("품목분류1과-1736", "기타"), codes)                                                        # 고시 번호 확인 형식이 아니면 결과 생성하지 않음
    assert not numbered_goods(body.replace("종이컵; B2", "Glass cup; A1"), codes)                                                 # 같은 품명이 다른 번호에 연결된 모호한 경우 거부


# ==============================================================
# Oracle 고시 연번 549의 두 품목별 세번과 출처가 근거 문서에 포함되는지 확인
# ==============================================================
@needs_oracle
def test_structured_pairs_reach_answer_and_verification_together_with_the_source():
    # 실제 Oracle 을 읽기 전용으로 조회하는 외부 접속 시험이다. TRADE_TCA_INTEGRATION=1 일 때만 실행한다.
    repository = TradeRepository()                                                                                             # 표식과 관계없이 실제 Oracle 세션을 쓰는 테스트
    policy = repository.load_policy()                                                                                          # 원천 사용 정책을 DB에서 읽어 허용 범위를 확인
    document = repository.decision_documents(policy, repository.decision_ids_by_entry(policy, [549]))[0]                       # 연번 549에 해당하는 원문 근거 문서 한 건 조회
    repository.close()                                                                                                         # 조회 후 세션을 닫은 뒤 결과만 검증
    assert [g["hs_code"] for g in document["decision"]["goods"]] == ["4202.92-2000", "4202.92-1090"]                           # 원문 연번 549의 품목별 결정 번호 두 개가 유지
    assert "Handbag" in document["decision"]["goods"][0]["item"] and "실리콘" in document["decision"]["goods"][1]["item"]         # 영문 가방·실리콘 품명이 각각 맞는 번호에 연결
    text = document["text"]                                                                                                    # 화면과 모델에 전달되는 조립된 원문 문자열
    assert text.index("[품목별 변경 후 번호") < text.index("[고시 원문]") and document["source"]                                           # 구조화된 쌍과 고시 원문, 출처 정보가 함께 제공


# ==============================================================
# 비교 대상 근거가 빠지면 Planner로 돌아가고 복구 한도가 소진되면 답변 단계로 가는지 확인
# ==============================================================
def test_missing_target_evidence_searches_again_instead_of_answering():
    state = {"search_only": False, "analysis": {"in_scope": True}, "plan": {"search": True, "data": True},
             "evidence": [{"id": "CASE:1"}], "tariffs": [], "target_evidence": {"가": ["CASE:1"], "나": []}}                     # 둘 중 한 비교 대상에만 원문 근거가 있는 State
    update = supervisor.decide(state)                                                                                          # 검색 결과 상태에 따라 다음 Agent를 선택
    assert (update["next_agent"], update["recovery"], update["evidence"]) == ("planner", "research", None)                     # 대상 근거 부족이면 답변이 아니라 재검색 계획으로 복귀
    assert supervisor.decide(state | {"recovery_count": 1})["next_agent"] == "answer_agent"                                    # 복구 1회가 이미 사용되면 추가 반복 없이 답변 단계로 보냄


# ==============================================================
# 소스에서 다른 무역 RAG 패키지의 절대 import 경로가 나타나는지 확인
# ==============================================================
def test_no_other_trade_package_is_imported():

    for path in PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")                                                                                # 테스트 대상 패키지의 파일 내용을 문자열로 검사

        # 이 모듈은 import를 실행하지 않고 금지된 패키지 경로가 텍스트에 포함되는지만 확인한다.
        for other in ("simple.", "simple_graph", "simple_project_graph"):                                                      # 서로 import하면 안 되는 다른 업무 패키지 이름 순회
            assert f"trade_compliance_assistant.{other}" not in text, (path.name, other)                                       # 현재 Project 소스에 다른 업무 import가 없는지 확인





# ==============================================================
# 질문 유형별 Agent 실행 경로와 입력·출력 Guard 및 사용량 기록 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("question", "analysis", "path"), [
    ("립스틱은 어떤 HS 코드인가요?", GOODS,
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"]),                                      # 일반 분류 질문은 검색·데이터 조회·답변·검증을 실행
    ("330499 를 한국으로 수입하면 관세율은?", KOREA, ["planner", "data_agent", "answer_agent", "verification_agent"]),                      # 한국 세율 질문은 사례 검색 없이 SQL 데이터 단계로 진입
    ("여러 물건을 한 상자에 담으면 하나로 신고하나요?", CONCEPT,
     ["planner", "retrieval_agent", "answer_agent", "verification_agent"]),                                                    # 분류 원칙은 문서 검색만 하고 세율 Agent는 생략
    ("330499 화장품을 대만에 수출할 때 관세율과 분류는?", TAIWAN,
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"]),                                      # 제한 국가도 허용된 분류 검색 경로를 수행
    ("화장품의 HS 코드와 한국 수입 관세율은?", MIXED,
     ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"]),                                      # 혼합 질문은 검색 근거와 세율 데이터를 모두 모음
])                                                                                                                             # 질문 분석 유형별로 기대 Agent 순서를 입력 데이터에 고정
def test_each_question_type_takes_its_own_path(mock_llm, question, analysis, path):
    result = ask(mock_llm, question, analysis)                                                                                 # 각 질문 유형과 분석 응답을 실제 Workflow에 전달
    assert result["status"] == "ANSWERED", (result.get("withheld_reason"), result["verification"])                             # 검증 정보와 함께 최종 답변 상태 확인
    assert agents(result) == path                                                                                              # 해당 질문 유형에 필요한 Agent 순서만 허용
    assert result["steps"] == ["input_guard", *path, "output_guard"]                                                           # *path 언패킹으로 업무 단계 양쪽에 입력·출력 검사를 결합
    assert result["notices"] and result["llm_usage"]["calls"] == sum(                                                          # 임베딩과 Guardrails는 사용량 합계에서 제외
        name not in ("embedding",) and not name.startswith("guard:") for name in mock_llm.calls)


# ==============================================================
# 답변의 HS 후보와 근거가 검증 입력 앞부분에 동일하게 전달되는지 확인
# ==============================================================
@needs_oracle
def test_verification_uses_the_same_evidence_as_the_answer(mock_llm):
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 답변과 Verification에 전달된 두 프롬프트를 확인
    answered, verified = mock_llm.prompts["answer"][0], mock_llm.prompts["Verdict"][0]                                         # 각 Agent의 첫 사용자 입력을 분리
    assert verified.startswith(answered)                                                                                       # 검증용 부가 정보보다 앞에 답변과 같은 근거가 위치
    assert result["hs_candidates"] and "[HS 후보]" in answered                                                                   # HS 후보 데이터가 답변 프롬프트에 전달되는지 확인


# ==============================================================
# 외국 세율을 제외한 상태에서 품명과 분류 근거가 남는지 확인
# ==============================================================
@needs_oracle
def test_restricted_foreign_tariff_still_gets_classification_guidance(mock_llm):
    result = ask(mock_llm, "330499 화장품을 대만에 수출할 때 관세율은?", TAIWAN)                                                              # 외국 관세는 제한하되 분류 가이드는 생성하는 질문
    assert result["status"] == "ANSWERED"                                                                                      # 정책이 허용한 분류 안내는 답변 완료
    assert [item["territory"] for item in result["restrictions"]] == ["TWN"]                                                   # 제한 사유가 대만 관세 요청과 연결
    assert all(doc["kind"] in ("case", "rule") for doc in result["documents"]) and result["documents"]                         # 근거 문서에는 사례·규칙만 있고 실제 결과가 있음
    assert "330499" in result["code_names"]                                                                                    # HS 후보의 품명 표시가 결과에 포함
    assert "TARIFF:" not in mock_llm.prompts["answer"][0]                                                                      # 제한된 관세율 문서가 모델 입력에 섞이지 않아야 함


# ==============================================================
# 검색 전용 요청에서 근거를 유지하고 답변 키와 답변·검증 Agent가 빠지는지 확인
# ==============================================================
@needs_oracle
def test_search_only_never_writes_an_answer(mock_llm):
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS, search_only=True)                                                       # 답변 생성을 요청하지 않는 검색 전용 실행
    assert result["status"] == "SEARCH_ONLY" and result["documents"] and "answer" not in result                                # 근거는 남기고 answer 키는 만들지 않는 계약 확인
    assert agents(result) == ["planner", "retrieval_agent", "data_agent"]                                                      # 검색 전용 요청은 답변·검증 단계를 실행하지 않음


# ==============================================================
# 분류 원칙 질문에서는 HS 선택을 생략하고 시스템 지시와 근거가 분리되는지 확인
# ==============================================================
@needs_oracle
def test_concept_question_has_no_hs_selection_or_code_requirement(mock_llm):
    mock_llm.answers = [lambda content: f"아닙니다. 통칙 기준에 따라 다릅니다. [{DOC_ID.search(content).group(1)}]"]                          # 프롬프트에서 받은 실제 CASE ID를 인용하는 모의 답변 생성기
    result = ask(mock_llm, "여러 물건을 한 상자에 담으면 하나로 신고하나요?", CONCEPT)                                                             # HS 번호 선택이 필요 없는 개념 분류 질문 실행
    assert result["status"] == "ANSWERED" and result["recovery"] is None and result["hs_candidates"] == []                     # 번호 후보·복구 없이 답변이 완료됐는지 확인
    assert "HsSelection" not in mock_llm.calls and "data_agent" not in agents(result)                                          # HS 선택 Tool과 관세 데이터 Agent를 생략
    prompt = mock_llm.prompts["answer"][0]                                                                                     # 사용자 입력과 근거가 합쳐진 첫 답변 프롬프트
    assert "[HS 후보]" not in prompt and "[번호의 품목명]" not in prompt                                                               # 개념 질문에는 HS 후보 자료를 삽입하지 않음
    system = mock_llm.systems["answer"][0]                                                                                     # 사용자 프롬프트와 분리된 시스템 지시문
    assert "개념 질문" in system and "개념 질문" not in prompt                                                                         # 지시문은 근거와 분리
    checked = mock_llm.prompts["Verdict"][0]                                                                                   # Verification 모델에 전달된 최종 검증 입력
    assert checked.startswith(prompt) and "통칙·주의 기준을 먼저" not in checked                                                        # 답변 근거는 유지하고 시스템 전용 지시는 제외
    assert "질문 유형: 분류 원칙" in checked                                                                                           # 검증기가 개념 분류 유형을 전달받았는지 확인


# ==============================================================
# 대상별 검색 후보와 확정 근거를 구분하고 질문의 대상 순서를 유지하는지 확인
# ==============================================================
@needs_oracle
def test_comparison_question_keeps_evidence_and_candidates_per_target(mock_llm):
    result = ask(mock_llm, "아이 손가방은 천과 실리콘의 번호가 다른가요?", COMPARE, search_only=True)                                             # 두 재료의 번호 비교를 검색 전용으로 요청
    targets = COMPARE["compare_targets"]                                                                                       # 결과 순서와 비교할 기준 구성품 목록
    assert result["plan"]["targets"] == targets and set(targets) <= set(result["plan"]["queries"])                             # 계획에 두 대상이 모두 포함되고 검색어도 만들어짐
    assert list(result["target_candidates"]) == targets and all(result["target_candidates"].values())                          # 후보 딕셔너리의 삽입 순서와 각 후보 존재를 확인
    assert list(result["target_evidence"]) == targets                                                                          # 값의 존재 여부와 별개로 모든 비교 대상의 키 순서 보존
    documents = {doc["id"]: doc for doc in result["documents"]}                                                                # 이후 근거 ID로 원문을 찾도록 문서를 딕셔너리화

    for found in result["target_candidates"].values():                                                                         # 품명이 원문에 있는 결정만 대상의 후보
        assert all("손가방" in "".join(documents[doc_id]["text"].split()) for doc_id in found)                                    # 공백을 제거한 원문에도 대상 품명이 들어있는지 검사
    assert [item["component"] for item in result["hs_candidates"]] == targets                                                  # 후보 구성품도 질문에서 지정한 순서로 유지


# ==============================================================
# 정형 세율 답변의 설명 주장을 확인하고 근거 없는 숫자를 코드로 막는지 확인
# ==============================================================
@needs_oracle
def test_tariff_answer_is_checked_for_claims_not_for_completeness(mock_llm):
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)                                                                  # 한국 관세 답변의 설명 주장 검증 경로 실행
    assert result["status"] == "ANSWERED" and "ClaimVerdict" in mock_llm.calls and "Verdict" not in mock_llm.calls             # 세율 설명용 ClaimVerdict를 쓰고 일반 Verdict는 생략

    mock_llm.verdicts = ["unsupported"]                                                                                        # 설명 문장이 근거와 다르면 여전히 보류
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)                                                                  # 근거와 다른 설명 주장을 검증하는 두 번째 요청
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "unsupported_claims")                                 # 판정 실패가 구체적인 보류 사유로 반영됨

    mock_llm.verdicts, mock_llm.answers = ["supported"], ["기본 세율은 8% 입니다. [TARIFF:KOR:330499]"]                                # LLM 판정은 통과시켜도 숫자 검사는 코드 규칙으로 남김
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)                                                                  # 세율이 포함된 답변을 별도로 검사
    assert result["status"] == "WITHHELD"                                                                                      # 답변 문장의 세율 숫자는 코드가 막는다





# ==============================================================
# 근거 부족 뒤 넓힌 검색어로 한 번 재검색하고 두 번째 검증에서 통과하는지 확인
# ==============================================================
@needs_oracle
def test_insufficient_evidence_searches_again_once(mock_llm):
    # 입력은 같은 분류 질문과 같은 업무 데이터이며, 첫 검증만 근거 부족으로 설정한다.
    # ask()는 재검색 복구를 한 번 실행한 뒤 두 번째 답변을 다시 검증한다.
    # 검증 대상은 최종 상태, Agent 순서, 넓어진 검색 계획과 재검색 횟수다.
    # region 최대 1회 재검색 복구의 State와 실행 순서
    # 두 차례 실행은 Planner부터 Verification까지 같은 Agent 순서를 각각 완료해야 한다.
    # 복구 계획은 검색 범위를 넓히고 QueryRewrite를 한 번만 호출해야 한다.
    # verification.attempts가 2이면 최초 검증과 단 한 번의 복구 검증만 수행한 것이다.
    # endregion
    mock_llm.verdicts = ["insufficient", "supported"]                                                                          # 최초 판정은 부족, 재검색 뒤 판정은 통과하도록 모의 응답 구성
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 동일 질문을 Supervisor 복구 흐름에 전달
    assert result["status"] == "ANSWERED" and result["recovery"] == "research"                                                 # 자동 복구 유형이 검색으로 표시되고 최종 답변 완료
    assert agents(result) == ["planner", "retrieval_agent", "data_agent", "answer_agent", "verification_agent"] * 2            # 리스트 반복으로 같은 업무 순서 두 번을 기대값으로 사용
    assert result["plan"]["wider"] and result["plan"]["queries"][0].startswith("넓힌 검색 문장")                                     # 재검색 계획에 넓힌 검색어가 전달됨
    assert result["verification"]["attempts"] == 2 and mock_llm.calls.count("QueryRewrite") == 1                               # 최초·복구 검증만 수행하고 검색어 재작성은 한 번


# ==============================================================
# 근거와 어긋난 답변만 다시 만들고 검색은 반복하지 않는지 확인
# ==============================================================
@needs_oracle
def test_unsupported_answer_is_written_again_without_searching(mock_llm):
    mock_llm.verdicts = ["unsupported", "supported"]                                                                           # 첫 답변은 근거 불일치, 재생성 답변은 통과하게 설정
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 검색 결과는 고정한 채 답변 검증·재생성 수행
    assert result["status"] == "ANSWERED" and result["recovery"] == "regenerate"                                               # 불일치 복구가 답변 재생성으로 기록
    assert agents(result)[-4:] == ["answer_agent", "verification_agent"] * 2                                                   # 마지막 네 실행을 잘라 답변과 검증이 한 번씩 반복됐는지 확인
    assert agents(result).count("retrieval_agent") == 1                                                                        # 답변만 재생성하므로 검색 Agent는 최초 1회
    assert "모의 지적" in mock_llm.prompts["answer"][1]                                                                            # 재생성 프롬프트에 검증 실패 지적을 전달


# ==============================================================
# 복구 후에도 실패하면 원인별 보류 사유를 반환하고 생성 답변을 숨기는지 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("verdict", "reason"), [("unsupported", "unsupported_claims"),
                                                 ("insufficient", "insufficient_evidence")])                                   # 복구 뒤 남은 두 실패 종류를 같은 보류 계약으로 확인
def test_a_second_failure_withholds_the_answer(mock_llm, verdict, reason):
    mock_llm.verdicts = [verdict]                                                                                              # 선택한 두 번째 검증 결과를 모의 응답으로 지정
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 최대 한 번의 복구 후 최종 판정까지 요청
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", reason)                                               # 선택된 실패가 그대로 최종 보류 사유가 됨
    assert mock_llm.calls.count("answer") == 2 and "근거 자료에 따른 안내" not in result["answer"]                                      # 두 번 생성 뒤에도 사용자용 확정 안내는 노출하지 않음
    assert result["notices"] == []                                                                                             # 보류 결과에는 답변 관련 확정 안내가 남지 않음


# ==============================================================
# 모델 보류 표시와 근거 ID 누락을 코드에서 탐지하고 모델 검증을 생략하는지 확인
# ==============================================================
@needs_oracle
def test_withhold_mark_and_code_checks_trigger_recovery(mock_llm):
    mock_llm.answers = ["[보류] 근거가 없습니다.", "근거 ID 없는 답변"]                                                                       # 모의 답변 두 건 모두 정상 인용 계약을 만족하지 않도록 구성
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 코드 기반 형식 검사와 후속 보류 흐름 실행
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "unsupported_claims")                                 # 보류 표식·근거 ID 누락이 답변 공개를 막음
    assert "Verdict" not in mock_llm.calls                                                                                     # 코드 검사에서 걸리면 LLM 검증을 부르지 않는다


# ==============================================================
# 정비로 자료를 삭제한 국가(베트남)는 정책 제한이 아닌 자료 없음으로 처리되고 세율이 근거·답변에 들어가지 않는지 확인
# ==============================================================
@needs_oracle
def test_country_outside_the_four_has_no_rate_evidence_and_no_rate_in_answer(mock_llm):
    result = ask(mock_llm, "330499 화장품을 베트남에 수출할 때 관세율은?", VIETNAM)                                                            # 4개국 밖 영역은 세율 근거가 없는 상태로 질문 처리
    assert result["restrictions"] == []                                                                                        # 정책 제한(NOT_USE)이 아니라 자료 없음으로 구분되는지 확인
    assert not any(doc["kind"] == "tariff" for doc in result["documents"])                                                     # 미지원 국가의 관세율 문서가 근거에 들어가지 않는지 확인
    assert "TARIFF:" not in mock_llm.prompts["answer"][0]                                                                      # 관세율 문서가 모델 입력에 섞이지 않아야 함



# ==============================================================
# 정책 제한 세율을 생성하면 재시도 없이 차단하고 근거를 비우는지 확인
# ==============================================================
@needs_oracle
def test_restricted_rate_written_by_the_model_is_blocked_without_retry(mock_llm):
    mock_llm.answers = [lambda content: "대만 관세율은 20% 입니다."]                                                                    # 제한 대상 세율을 답변하는 모의 생성 결과
    result = ask(mock_llm, "330499 화장품을 대만에 수출할 때 관세율은?", TAIWAN)                                                              # 정책상 외국 관세 제한이 적용되는 질문 실행
    assert (result["status"], result["blocked_reason"]) == ("BLOCKED", "policy_violation")                                     # 제한 세율이 출력에 나타나면 즉시 차단 처리
    assert mock_llm.calls.count("answer") == 1 and result["documents"] == [] and "20%" not in result["answer"]                 # 재시도·근거 노출 없이 수치도 최종 답변에서 제거


# ==============================================================
# Supervisor 상한을 낮췄을 때 답변 생성 전 보류되는지 확인
# ==============================================================
@needs_oracle
def test_step_limit_withholds_the_answer(mock_llm, monkeypatch):
    monkeypatch.setattr(supervisor, "MAX_SUPERVISOR_STEPS", 3)                                                                 # 이 시험에서만 실행 단계 상한을 줄여 종료 경계를 확인
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 축소된 상한으로 Agent 실행을 시작
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "step_limit")                                         # 상한 도달이 안전한 보류 상태로 반환됨
    assert "answer" not in mock_llm.calls                                                                                      # 답변 생성 이전에 종료되어야 함


# ==============================================================
# 범위 밖 질문이 Planner 이후 근거 없이 보류되는지 확인
# ==============================================================
@needs_oracle
def test_out_of_scope_question_stops_after_planning(mock_llm):
    result = ask(mock_llm, "오늘 날씨 어때?", {"in_scope": False})                                                                   # 무역 질의 범위 밖으로 분석된 입력으로 Planner만 실행
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "out_of_scope")                                       # 범위 밖 사유를 기록하고 답변을 보류
    assert agents(result) == ["planner"] and result["documents"] == []                                                         # 검색·답변 Agent와 근거 문서는 생성되지 않아야 함





# ==============================================================
# 입력·문서·출력 Guard 실패별 상태 코드와 차단 전 답변 호출 횟수를 확인
# ==============================================================
@needs_oracle
@pytest.mark.parametrize(("rail_key", "rail", "status", "reason", "answer_calls"), [
    (("chat", "input"), "self check input", "BLOCKED", "unsafe_input", 0),                                                     # 위험 질문 rail은 답변을 만들기 전에 차단
    (("chat", "input"), "topic safety check input $model=topic_control", "WITHHELD", "out_of_scope", 0),                       # 주제 범위 rail은 범위 밖 보류로 종료
    (("documents", "input"), "self check input", "BLOCKED", "unsafe_document", 0),                                             # 검색 근거 검증 실패는 답변 생성 전 차단
    (("chat", "output"), "self check output", "BLOCKED", "unsafe_output", 1),                                                  # 출력 rail은 답변 생성 뒤 결과를 차단
])                                                                                                                             # 차단 단계별 예상 상태와 답변 호출 횟수를 매개변수로 비교
def test_guardrail_results_stop_the_request(mock_llm, rail_key, rail, status, reason, answer_calls):
    mock_llm.rails[rail_key] = rail                                                                                            # 매개변수로 고른 Guard 단계에 응답을 배치
    result = ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                         # 해당 검증 단계가 있는 질의를 실행
    assert result["status"] == status                                                                                          # 단계별 기대 차단 상태 비교
    assert reason in (result.get("blocked_reason"), result.get("withheld_reason"))                                             # 안전 차단과 업무 보류의 사유 필드 중 일치하는 값 확인
    assert mock_llm.calls.count("answer") == answer_calls and result["documents"] == []                                        # 호출 단계별 답변 횟수 및 차단 시 근거 숨김 확인


# ==============================================================
# 정책 서명이 실행 중 바뀌면 결과를 비우고 POLICY_CHANGED로 보류하는지 확인
# ==============================================================
@needs_oracle
def test_policy_change_during_the_request_discards_everything(mock_llm, monkeypatch):
    real = TradeRepository.load_policy                                                                                         # 실제 Oracle 정책 조회 기능을 감싸기 위한 원본 메서드
    loaded = []                                                                                                                # 요청 전·후 정책 조회 결과의 호출 순서를 저장

    # ==============================================================
    # 실제 정책을 읽되 후속 확인에서 비교에 쓰는 서명만 바꾸는 기존 콜백
    # ==============================================================
    def load_policy(repository):
        policy = real(repository)                                                                                              # 운영의 정책 조회는 유지하고 테스트 기록만 추가
        loaded.append(policy)                                                                                                  # 몇 번째 정책 재확인인지 구분할 객체 순서 기록

        if loaded:                                                                                                             # 요청 시작 정책은 묶음 조회(plan_bundle)가 읽으므로 load_policy 는 마지막 재확인 한 번뿐
            policy.signature = ("changed",)                                                                                    # 이전 조회와 비교할 정책 서명을 의도적으로 변경
        return policy                                                                                                          # 변경 서명을 가진 테스트 정책 객체 반환

    monkeypatch.setattr(TradeRepository, "load_policy", load_policy)                                                           # 이 시험 안에서만 정책 재조회 래퍼 적용
    result = ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)                                                                  # 요청 도중 정책 서명이 바뀌는 조건으로 실행
    assert (result["status"], result["withheld_reason"]) == ("WITHHELD", "POLICY_CHANGED")                                     # 정책 변화 감지 시 응답을 보류
    assert result["documents"] == [] and result["notices"] == [] and result["verification"] is None                            # 이미 모은 문서·안내·검증 결과를 모두 폐기


# ==============================================================
# 정책 조회 실패를 호출자에게 전달하고 답변은 생성하지 않는지 확인
# ==============================================================
@needs_oracle
def test_policy_read_failure_returns_no_answer(mock_llm, monkeypatch):

    # ==============================================================
    # 정책 조회 시 지정한 오류를 내는 기존 콜백
    # ==============================================================
    def plan_bundle(repository, territories):
        raise RuntimeError("policy_unavailable")                                                                               # 정책을 읽을 수 없는 상황을 지정한 예외로 재현

    monkeypatch.setattr(TradeRepository, "plan_bundle", plan_bundle)                                                           # 요청 시작 정책 묶음 조회를 실패 콜백으로 대체

    with pytest.raises(RuntimeError, match="policy_unavailable"):
        ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)                                                                       # 예외가 Controller 호출자에게 전파되는지 검증
    assert "answer" not in mock_llm.calls                                                                                      # 정책 확보 전에는 LLM 답변 생성을 호출하지 않음


# ==============================================================
# Oracle 연결에 실패하면 예외를 전달하고 답변을 생성하지 않는지 확인
# ==============================================================
@needs_oracle
def test_nothing_is_returned_when_oracle_is_unreachable(mock_llm, monkeypatch):
    monkeypatch.setenv("ORACLE_DSN", "no_such_service")                                                                        # 실제 접속 실패. 계정·비밀번호는 바꾸지 않는다

    with pytest.raises(Exception):                                                                                             # 잘못된 DSN의 연결 오류가 호출자에 전달되는지 확인
        ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA)                                                                       # 실제 Repository 호출을 통해 연결 시도
    assert "answer" not in mock_llm.calls                                                                                      # Oracle 근거가 없으면 답변 생성 단계로 진행하지 않음





# ==============================================================
# 시험용 질문과 시간을 결과에 덧붙여 Streamlit 렌더러에 전달
# ==============================================================
def render_page(result: dict) -> None:
    from trade_compliance_assistant.simple_project.view.result_view import render_result                    # 시험 화면을 렌더링할 때만 뷰를 불러옴
  # dict 합집합으로 원래 결과를 복사하고 화면 입력 키를 추가
    render_result(result | {"question": "시험 질문", "seconds": 1.0})                                                              # 테스트 화면에 필요한 질문과 실행 시간을 합쳐 전달


# ==============================================================
# 로컬 시험 화면을 실행해 제목 목록과 표시 문자열을 반환
# ==============================================================
def screen(result: dict) -> tuple[list[str], str]:
    from streamlit.testing.v1 import AppTest                                                                                   # 서버를 시작하지 않고 화면 결과를 검증하는 실행기

    page = AppTest.from_function(render_page, args=(result,), default_timeout=60).run()                                        # 로컬 실행 컨텍스트에서 Streamlit 위젯 결과 생성
    assert not page.exception, page.exception                                                                                  # 화면 실행 예외를 AssertionError의 상세 메시지로 전달
    texts = [item.value for kind in (page.success, page.warning, page.error, page.info, page.markdown, page.caption)           # 표시 가능한 상태별 Streamlit 요소 묶음
             for item in kind]                                                                                                 # 중첩 컴프리헨션으로 각 요소의 문자열 값 평탄화
    return [item.value for item in page.subheader], "\n".join(texts)                                                           # 제목 목록과 본문 텍스트를 테스트가 비교할 형태로 반환


# ==============================================================
# 외국 제한·한국 세율·품목분류의 응답 유형별 화면 항목 확인
# ==============================================================
@needs_oracle
def test_screen_shows_the_new_result_structure(mock_llm):
    headers, text = screen(ask(mock_llm, "330499 화장품을 대만에 수출할 때 관세율은?", TAIWAN))                                               # 제한된 해외 관세와 허용 분류 안내의 화면 결과
    assert {"답변", "Verification Agent 검증", "번호의 품목명", "품목분류·관세 근거 출처"} <= set(headers)                                         # 번호의 품명과 출처 등 결과 화면의 기존 필수 제목 확인
    assert "사용 제한:" in text and "근거와 일치" in text and "[CASE:" not in text.split("검증")[0]                                       # 제한 고지 및 검증 표시는 보이고 원문 ID는 사용자 본문에서 숨김
    assert "관세율 조회 결과" not in headers                                                                                          # 제한된 외국 세율 표는 화면에서 제공하지 않음

    headers, text = screen(ask(mock_llm, "330499 를 한국으로 수입하면 관세율은?", KOREA))                                                   # 허용된 한국 세율 응답 화면을 별도로 렌더링
    assert "관세율 조회 결과" in headers and "기준일" in text                                                                            # 세율 표와 기준일 안내가 표시됨

    headers, _ = screen(ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS))                                                             # 번호를 물은 품목 분류 결과 화면의 제목만 확인
    assert "HS 후보 (확정 분류가 아닙니다)" in headers                                                                                    # 후보 번호가 확정 분류로 오인되지 않도록 표시


# ==============================================================
# 보류한 답변과 안전 검사에서 차단한 근거의 화면 숨김 확인
# ==============================================================
@needs_oracle
def test_screen_hides_a_withheld_answer_and_blocked_evidence(mock_llm):
    mock_llm.verdicts = ["unsupported"]                                                                                        # 검증 실패 답변을 보류하는 첫 화면 시나리오
    headers, text = screen(ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS))                                                          # 보류 결과를 렌더링해 표시 문자열 수집
    assert "근거에 없는 주장" in text and "근거 자료에 따른 안내" not in text                                                                  # 실패 사유는 보이되 정상 답변 안내는 숨김

    mock_llm.rails[("documents", "input")] = "self check input"                                                                # 검색 문서 입력 검사에 차단 응답 설정
    headers, text = screen(ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS))                                                          # 차단된 근거가 포함된 결과 화면 렌더링
    assert "차단" in text and "검색 결과와 근거" not in headers                                                                         # 차단 사실은 보이고 검색 근거 상세는 숨김





# ==============================================================
# 실제 전송 없이 기록한 Langfuse 항목에서 배정·복구·최종 계측을 확인
# ==============================================================
@needs_oracle
def test_trace_metadata_records_agents_reasons_and_recovery(mock_llm, monkeypatch):
    # 두 번의 Verification 결과를 달리해 복구가 발생하는 실행을 만든다.
    # monkeypatch는 외부 Langfuse 전송 대신 Span 메타데이터 수집 객체를 연결한다.
    # 검증 대상은 Agent별 기록, 복구 이유, 최종 결과와 입력 토큰 집계다.
    # region Mock Recorder에 수집된 실행 추적 메타데이터
    # 각 Agent 기록에는 실행 이유, 시간, 작성 여부가 포함되어야 한다.
    # 문서 ID·Verification 판정·research 복구 정보가 해당 실행 기록에 남아야 한다.
    # 마지막 기록은 답변 완료 상태와 양수 입력 토큰 집계를 나타내야 한다.
    # endregion
    recorded = []                                                                                                              # 테스트용 Langfuse Client가 받은 실행 metadata 목록

    # ==============================================================
    # 현재 Span에 전달될 메타데이터를 바깥 목록에 모으는 기존 테스트 객체
    # ==============================================================
    class Recorder:

        # ==============================================================
        # 이름 있는 인자에서 메타데이터 dict를 읽어 호출 순서대로 기록
        # ==============================================================
        def update_current_span(self, **info):
            recorded.append(info.get("metadata", {}))                                                                          # Span 갱신 인자에서 metadata만 골라 보관

    monkeypatch.setattr(trade_workflow_service, "get_client", Recorder)                                                        # Workflow가 사용하는 추적 Client를 기록 객체로 대체
    monkeypatch.setattr(trade_controller, "get_client", Recorder)                                                              # Controller의 추적 Client도 같은 기록 객체로 연결
    mock_llm.verdicts = ["insufficient", "supported"]                                                                          # 첫 검증에서 재검색이 발생하도록 판정 순서 설정
    ask(mock_llm, "립스틱은 어떤 HS 코드인가요?", GOODS)                                                                                  # 재검색 복구까지 포함한 실행 기록 생성

    runs = [item for item in recorded if "agent" in item]                                                                      # Agent 이름이 있는 기록만 추적 목록에서 추출
    assert [item["agent"] for item in runs][:2] == ["planner", "retrieval_agent"]                                              # 시작 두 Agent의 실행 순서 기록 확인
    assert all(item["reason"] and item["seconds"] >= 0 and "wrote" in item for item in runs)                                   # 각 Agent의 배정 이유·실행 시간·State 변경 표시 확인
    assert any(item.get("document_ids") for item in runs) and any(item.get("verdict") for item in runs)                        # 문서 ID와 Verification 판정이 각 추적 단계에 존재
    assert any(item.get("recovery") == "research" for item in recorded)                                                        # 재검색 복구 유형이 실행 메타데이터에 기록됨
    final = recorded[-1]                                                                                                       # 순서가 보존된 metadata에서 최종 요청 결과 선택
    assert final["status"] == "ANSWERED" and final["llm_usage"]["input_tokens"] > 0                                            # 완료 상태와 입력 토큰 집계가 최종 기록에 남음
