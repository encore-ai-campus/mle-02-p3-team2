"""골든셋 V2: 저장된 파일의 구조·구성·해시·평가기 호환성을 확인한다.

가짜 객체를 쓰지 않는다. 저장된 실제 V2 파일을 읽고, Oracle·Neo4j 대조는 TRADE_TCA_INTEGRATION=1 일 때만 읽기 전용으로 실행한다.
유료 API 는 부르지 않는다.
"""

import json
import os

import pytest

from trade_compliance_assistant.tools import golden_dataset_v2 as v2
from trade_compliance_assistant.evaluation.runners.evaluate import checks_of, load_questions
from trade_compliance_assistant.tools.golden_dataset_builder import read_jsonl, sha256_of

INTEGRATION = os.getenv("TRADE_TCA_INTEGRATION") == "1"
RECORDS = read_jsonl(v2.DATASET)


def test_composition_matches_approved_plan():
    counts = {kind: sum(r["type"] == kind for r in RECORDS) for kind in v2.V2_TYPES}
    assert counts == {kind: spec[1] for kind, spec in v2.V2_TYPES.items()}  # 승인된 구성과 정확히 같다
    assert len(RECORDS) == 59 and len({r["id"] for r in RECORDS}) == 59  # 중복 ID 없음


def test_graph_relation_kinds_match_goal():
    kinds = {t: sum(1 for r in RECORDS if r["type"] == "GRAPH" and r["graph"]["traversal"] == t) for t in v2.GRAPH_GOAL}
    assert kinds == v2.GRAPH_GOAL  # reclassification 4, same_hs6 2, same_rule 2, hs_hierarchy 2


def test_graph_answers_exclude_replaced_links_and_record_distinction():
    for r in (r for r in RECORDS if r["type"] == "GRAPH"):
        assert r["graph_distinction"]["replaced_link_in_answer"] == []  # 후속 변경(TCA_REPLACED_BY) 관계가 걸린 연번은 정답에 없다
        assert r["graph"]["relation"] in ("TCA_CITES_PRIOR", "TCA_IN_HS6", "TCA_CITES_RULE", "TCA_PARENT_OF")  # 같은 고시 소속은 관계로 쓰지 않는다
        assert r["applicable_packages"] == list(v2.GRAPH_PACKAGES)


def test_evaluation_type_and_composition_type_are_independent():
    for r in RECORDS:
        assert r["composition_type"] in ("SINGLE", "SET", "COMPOSITE", "COMPONENT", "NONE")
        assert (r["composition_status"] == "CONFIRMED") == (r["composition_type"] != "NONE")  # 판별 대상이면 확정 상태, 아니면 NOT_APPLICABLE
    by_id = {r["id"]: r for r in RECORDS}
    clothes = by_id["GD-COMPONENT-006"]  # 소매용 세트 의류를 각각 분류: 평가 유형은 구성품별, 실제 구성은 SET
    assert (clothes["type"], clothes["composition_type"], clothes["result_type"]) == ("COMPONENT", "SET", "MULTI_HS_BY_COMPONENT")
    assert by_id["GD-CONDITIONAL-001"]["result_type"] == "CONDITIONAL_HS" and by_id["GD-CONDITIONAL-001"]["composition_type"] == "SINGLE"


def test_component_and_condition_maps_cover_expected_codes():
    for r in RECORDS:
        rows = r.get("expected_component_map") or r.get("condition_map")

        if r["type"] in ("COMPONENT", "CONDITIONAL"):
            assert rows, r["id"]  # 구성품별·조건별 문항은 대응표가 있다
            assert sorted({c for row in rows for c in row["hs6"]}) == sorted(r["expected_codes"])
            assert all(row["aliases"] for row in rows)
        else:
            assert not rows


def test_set_and_composite_have_source_quote_and_not_only_physical_assembly():
    for r in (r for r in RECORDS if r["type"] in ("SET", "COMPOSITE")):
        verdict = r["auto_review"]["verdict"]
        assert verdict["discrimination_confirmed"].upper() == r["composition_type"]  # 원문 기준 검수 결과가 기대 구성 유형과 같다
        assert len(verdict["source_quote"]) >= 8  # 원문 인용이 있다


def test_verification_stages_are_recorded_separately():
    for r in RECORDS:
        assert r["fact_verification"]["status"] == "VERIFIED"
        assert r["auto_review"]["status"] in ("PASSED", "NOT_RUN")
        assert r["source_crosscheck"]["status"] in ("PASSED", "FLAGGED", "NOT_APPLICABLE")
        assert r["human_review"]["status"] == "PENDING"  # 사람 검토는 아직 하지 않았다(완료로 쓰지 않는다)
        assert r["change_history"] and r["dataset_version"] == "2.0"


def test_manifest_hashes_match_files_and_v1_is_preserved():
    manifest = json.loads(v2.MANIFEST.read_text(encoding="utf-8"))
    assert manifest["sha256"]["dataset_v2"] == v2.sha256_full(v2.DATASET)
    assert manifest["sha256"]["question_set_v2"] == v2.sha256_full(v2.QUESTION_SET)
    assert manifest["sha256"]["v1_dataset"] == v2.sha256_full(v2.V1_DATASET)  # V1 원본이 V2 작업 뒤에도 같다
    assert len(read_jsonl(v2.V1_DATASET)) == 58 and sha256_of(v2.V1_DATASET)
    assert manifest["paid_calls_v2"]["logged_calls"] <= 40 and manifest["paid_calls_v2"]["logged_cost_usd"] <= 0.02  # 승인 한도 안


def test_foreign_tariff_withhold_count_matches_records():
    foreign = [r["id"] for r in RECORDS if r.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED"]
    assert foreign == ["GD-WITHHOLD-001", "GD-WITHHOLD-002"]  # 완료 보고의 외국 관세율 보류 문항 수와 같다


def test_question_set_loads_and_keeps_existing_check_names():
    version, questions = load_questions(path=v2.QUESTION_SET)
    assert version.startswith("golden-v2") and len(questions) == 59
    first = next(q for q in questions if q["id"] == "GD-COMPONENT-006")
    result = {"status": "ANSWERED", "documents": [], "hs_candidates": [], "answer": "상의는 6109.10호, 하의는 6104.62호에 분류됩니다."}
    checks = checks_of(first, result)

    for name in ("hold_as_expected", "codes_in_evidence", "codes_in_answer", "rules_in_evidence", "graph_relation_recall", "foreign_tariff_documents", "limit_reported"):
        assert name in checks  # 기존 지표 이름은 그대로
    assert checks["component_hs_mapping_accuracy"] == 1.0 and checks["result_type_accuracy"] == 1.0  # 새 지표 추가


@pytest.mark.skipif(not INTEGRATION, reason="TRADE_TCA_INTEGRATION=1 일 때만 Oracle·Neo4j 를 읽기 전용으로 조회")
def test_records_match_oracle_and_neo4j():
    from trade_compliance_assistant.tools.golden_dataset_facts import build_candidates
    from trade_compliance_assistant.tools.golden_dataset_repository import GoldenDatasetRepository

    repo = GoldenDatasetRepository()

    try:
        _, _, data, names = build_candidates(repo)
        cache: dict = {}

        for r in RECORDS:
            checks = v2.fact_checks(repo, data, names, r, cache)
            assert all(checks.values()), (r["id"], [n for n, ok in checks.items() if not ok])
    finally:
        repo.close()
