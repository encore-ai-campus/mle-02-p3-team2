"""공통 골든셋 구축 도구: 순수 함수·저장된 정답 사실·평가기 호환성을 확인한다.

가짜 객체와 모의 응답을 쓰지 않는다. 순수 함수는 저장소에 저장된 실제 정답 사실(GOLDEN_FACTS.jsonl)로 확인하고,
Oracle·Neo4j 를 읽는 시험은 TRADE_TCA_INTEGRATION=1 일 때만 읽기 전용으로 실행한다. 유료 API 는 부르지 않는다.
"""

import os                                                                                                    # 외부 DB 시험의 실행 조건 확인

import pytest                                                                                                # 조건부 skip

from trade_compliance_assistant.evaluation.runners.evaluate import load_questions, summarize_checks    # 평가기 문항 읽기·요약
from trade_compliance_assistant.tools.golden_dataset_builder import (FACTS, mechanical_check, read_jsonl, to_question)  # 기계 검사·사실 파일·평가기 변환
from trade_compliance_assistant.tools.golden_dataset_facts import (dotted, percent_text, prior_tokens, squeeze)  # 순수 변환 함수
from trade_compliance_assistant.tools.golden_dataset_model import QUESTION_TYPES, DraftBatch, ReviewBatch  # 유형 정의와 응답 계약

INTEGRATION = os.getenv("TRADE_TCA_INTEGRATION") == "1"                                                      # Oracle·Neo4j 읽기 전용 시험 허용 여부


# ==============================================================
# 유형 목표 합계가 60 이고 그래프 유형만 그래프 패키지 전용인지 확인
# ==============================================================
def test_question_types_total_sixty_and_scope():
    assert sum(spec["target"] for spec in QUESTION_TYPES.values()) == 60                                     # 목표 구성 합계
    assert [kind for kind, spec in QUESTION_TYPES.items() if spec["scope"] == "GRAPH_ONLY"] == ["GRAPH"]    # 그래프 전용은 관계 탐색 하나


# ==============================================================
# 순수 변환 함수의 실제 입력·반환값 확인
# ==============================================================
def test_pure_helpers():
    assert squeeze("가 나\n다") == "가나다"                                                                    # 줄바꿈·공백 제거
    assert dotted("871500") == "8715.00"                                                                     # HS6 표기
    assert percent_text(8.0) == "8%" and percent_text("6.5") == "6.5%"                                       # 평가기 표기와 같은 세율 문자열
    assert prior_tokens("품목분류변경고시제2025-15호, 품목분류2과-14925, 품목분류2과-7296") == {"품목분류2과-14925", "품목분류2과-7296"}  # 고시 번호는 관계 토큰이 아니다


# ==============================================================
# LLM 응답 계약이 후보 번호와 판정 필드를 요구하는지 확인
# ==============================================================
def test_response_contracts_have_required_fields():
    assert {"candidate_id", "difficulty", "question", "reference_answer"} <= set(DraftBatch.model_json_schema()["$defs"]["QuestionDraft"]["properties"])  # 초안 필드
    assert {"supported", "unambiguous", "no_leak", "type_ok"} <= set(ReviewBatch.model_json_schema()["$defs"]["ItemReview"]["properties"])  # 독립 검토 판정 필드


# ==============================================================
# 저장된 정답 사실이 모두 검증 통과이고 유형별 후보가 목표 이상인지 확인
# ==============================================================
def test_saved_facts_are_verified_and_cover_targets():
    facts = read_jsonl(FACTS)                                                                                # 저장된 정답 사실
    assert facts and all(row["verification"]["status"] == "VERIFIED" for row in facts)                       # 검증 실패 후보는 저장하지 않는다

    for kind, spec in QUESTION_TYPES.items():
        assert sum(row["type"] == kind for row in facts) >= spec["target"], kind                             # 목표 문항 수 이상의 후보


# ==============================================================
# 기계 검사: 정답 번호 노출·근거 없는 번호·세율 불일치를 실제 사실로 걸러내는지 확인
# ==============================================================
def test_mechanical_check_uses_real_facts():
    facts = read_jsonl(FACTS)                                                                                # 실제 정답 사실
    single = next(row for row in facts if row["type"] == "SINGLE")                                           # 단일 분류 후보
    code = single["expected_codes"][0]                                                                       # 정답 HS6
    good = {"question": "이 물품은 어떤 품목으로 분류하나요? 용도와 구조를 알려드립니다.", "reference_answer": f"결정 사례에 따라 {dotted(code)} 로 분류합니다. 근거는 결정 사례입니다."}
    assert mechanical_check(single, good) == []                                                              # 정상 초안은 통과
    leak = good | {"question": f"{dotted(code)} 로 분류하는 물품이 맞나요? 용도를 알려주세요."}
    assert "질문이 정답 HS 번호를 노출" in mechanical_check(single, leak)                                       # 정답 번호 노출 거절
    invented = good | {"reference_answer": f"{dotted(code)} 이며 관련 번호는 9999.99 입니다. 근거는 결정 사례입니다."}
    assert any("근거에 없는 번호" in reason for reason in mechanical_check(single, invented))                  # 근거에 없는 번호 거절
    tariff = next(row for row in facts if row["type"] == "HS_TARIFF")                                        # 관세율 후보
    entry = tariff["expected_tariffs"][0]
    rates = sorted({v for key in ("basic_A", "wto_C") for r in entry[key].values() for v in r})
    answer = f"HS {dotted(entry['hs6'])} 한국 수입 세율은 " + ", ".join(rates) + " 입니다. 세번별 세율은 표를 확인하세요."
    asked = {"question": f"2026년 12월 18일 기준 HS {dotted(entry['hs6'])} 한국 수입 기본세율과 WTO협정세율은 얼마인가요?", "reference_answer": answer}
    assert mechanical_check(tariff, asked) == []                                                             # 근거와 같은 세율은 통과
    assert "답변 세율이 근거와 다름" in mechanical_check(tariff, asked | {"reference_answer": answer + " 99%"})  # 근거에 없는 세율 거절


# ==============================================================
# 평가기 호환: 골든셋 레코드가 evaluate.load_questions 로 읽히고 공통·전용 그룹으로 집계되는지 확인
# ==============================================================
def test_export_is_loadable_by_evaluator(tmp_path):
    import json                                                                                              # 임시 문항 파일 작성

    facts = read_jsonl(FACTS)                                                                                # 실제 정답 사실에 시험용 질문 문장을 붙인다 (골든셋 파일은 만들지 않는다)
    rows = []
    for kind in ("SINGLE", "GRAPH"):
        row = next(r for r in facts if r["type"] == kind) | {"id": f"GD-TEST-{kind}", "type_name": QUESTION_TYPES[kind]["name"], "difficulty": "EASY",
                                                              "question": "시험용 질문 문장입니다.", "reference_answer": "시험용 참고 답변입니다."}
        rows.append(to_question(row))
    path = tmp_path / "golden_question_set.json"
    path.write_text(json.dumps({"version": "test", "questions": rows}, ensure_ascii=False), encoding="utf-8")
    version, questions = load_questions(path=path)                                                           # 평가기가 같은 구조로 읽는다
    assert version == "test" and [q["call_kind"] for q in questions] == ["SINGLE", "GRAPH"]
    graph = questions[1]
    assert graph["applicable_packages"] == ["simple_graph", "simple_project_graph"] and graph["expected_graph_entries_oracle"]  # 그래프 전용 범위와 정답 연번
    records = [{"pipeline": "simple_graph", "support_scope": "SUPPORTED", "checks": {"graph_relation_recall": 1.0}, "comparison_group": group}
               for group in ("common", "package_specific")]                                                  # 평가 레코드 모양의 입력 값
    summary = summarize_checks(records)
    assert {"simple_graph:supported", "simple_graph:common", "simple_graph:package_specific"} <= set(summary)   # 공통 비교와 패키지 전용을 따로 집계


# ==============================================================
# Oracle·Neo4j 읽기 전용 대조: 모든 후보 사실이 원천과 일치하는지 확인
# ==============================================================
@pytest.mark.skipif(not INTEGRATION, reason="TRADE_TCA_INTEGRATION=1 일 때만 Oracle·Neo4j 를 읽기 전용으로 조회")
def test_candidates_match_oracle_and_neo4j():
    from trade_compliance_assistant.tools.golden_dataset_builder import prepare          # 후보 계산과 검증
    from trade_compliance_assistant.tools.golden_dataset_repository import GoldenDatasetRepository  # 읽기 전용 접근

    repo = GoldenDatasetRepository()
    try:
        out, _, checks = prepare(repo)
    finally:
        repo.close()
    assert all(all(result.values()) for result in checks.values())                                           # 모든 후보의 V1~V6 통과
    assert {kind: len(cands) for kind, cands in out.items()}.keys() == QUESTION_TYPES.keys()                 # 모든 유형에 후보 목록이 있다
