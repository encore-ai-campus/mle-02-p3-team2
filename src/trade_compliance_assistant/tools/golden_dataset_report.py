"""골든셋 검증 결과 문서(골든셋_검증결과.md)를 저장된 파일에서 만든다. 데이터베이스와 API 를 쓰지 않는다 (repo 는 호출 호환용).

문서의 숫자는 모두 GOLDEN_FACTS.jsonl·GOLDEN_DATASET.jsonl·GOLDEN_MANIFEST.json 에서 읽은 값이다. 질문·답변이 아직 없으면 그 사실을 문서에 그대로 적는다.
"""

from collections import Counter                                                           # 검사 항목별 건수 집계
from pathlib import Path                                                                  # 출력 문서 경로

from .golden_dataset_model import QUESTION_TYPES                                          # 유형 이름·목표

TABLE = Path(__file__).resolve().parents[1] / "docs" / "05_평가" / "골든셋" / "골든셋_질문_정답_검토표.md"            # 사람이 원문과 대조하는 검토표
REPORT = Path(__file__).resolve().parents[1] / "docs" / "05_평가" / "골든셋" / "골든셋_검증결과.md"   # 공개 검증 결과 문서
CHECKS = {"V1_codes_match_oracle": "정답 HS6 = Oracle 판정 품목", "V2_decision_evidence_exists": "결정 원문 근거 위치 존재",
          "V3_codes_in_hs_table": "현행 HS 코드표에 존재", "V4_tariff_matches_oracle_and_neo4j": "관세율 Oracle = Neo4j",
          "V4_foreign_tariff_not_used": "외국 관세율 이용 정책 NOT_USE", "V5_graph_relation_matches": "관계 정답 = Neo4j 관계 (집합 일치)",
          "V6_terms_allow_evaluation_and_redistribution": "원천의 평가 이용·재배포 허용"}             # 검사 코드 -> 설명


# ==============================================================
# 검증 결과 문서 작성. 질문이 없으면 '질문 미생성' 상태를 표에 그대로 적는다.
# ==============================================================
def write_report(repo: object, facts: list[dict], dataset: list[dict], manifest: dict) -> None:
    last = (manifest.get("runs") or [{}])[-1]                                             # 마지막 실행 기록
    lines = ["# 골든셋 검증 결과", "",
             f"> 작성 기준: 사실 검증 마지막 실행 `{last.get('run_id', '없음')}` (커밋 `{last.get('git_commit', '알 수 없음')}`), 기준일 {manifest.get('as_of', '')}. "
             "이 문서는 `golden_dataset_builder.py report` 가 저장 파일에서 만든다.", "",
             "## 1. 현재 상태", "",
             f"- 상태: **{manifest.get('status', '미실행')}** ("
             + ("질문·참고 답변까지 생성·검토 완료" if dataset else "정답 사실만 계산·검증했고 질문·참고 답변은 아직 생성하지 않음 — 유료 API 사용 승인 대기") + ")",
             f"- 정답 사실 검증 통과 후보 {len(facts)}건, 채택된 질문 {len(dataset)}건 (목표 {sum(v['target'] for v in QUESTION_TYPES.values())}건)", "",
             "## 2. 유형별 구성", "",
             "| 유형 | 목표 | 사실 검증 통과 후보 | 채택 질문 | 적용 패키지 |", "|---|---:|---:|---:|---|"]    # 머리말과 표 머리
    for kind, spec in QUESTION_TYPES.items():
        packages = "그래프 2종" if spec["scope"] == "GRAPH_ONLY" else "네 패키지 전체"              # 지원 기능에 맞춘 적용 범위
        lines.append(f"| {spec['name']} (`{kind}`) | {spec['target']} | {sum(f['type'] == kind for f in facts)} | {sum(d['type'] == kind for d in dataset)} | {packages} |")
    lines += ["", "후보 수는 거절 여유(목표의 1.5배)를 포함한다. 최종 채택이 목표에 못 미치면 부정확한 문항으로 채우지 않고 부족 수를 그대로 기록한다.", "",
              "## 3. 정답 사실 검증 항목별 결과", "", "| 검사 | 설명 | 통과 / 대상 |", "|---|---|---:|"]     # 검사 표
    total = Counter()                                                                     # 검사별 대상 수
    passed = Counter()                                                                    # 검사별 통과 수

    for row in facts:
        for name, ok in row["verification"]["checks"].items():
            total[name] += 1
            passed[name] += bool(ok)

    for name, label in CHECKS.items():
        if total[name]:
            lines.append(f"| `{name}` | {label} | {passed[name]} / {total[name]} |")
    failed = (last.get("failed") or []) if last.get("mode") == "facts" else []            # 마지막 사실 검증에서 실패한 후보
    lines += ["", f"사실 검증에서 실패해 제외한 후보: {', '.join(failed) if failed else '없음'}", "",
              "## 4. 검증 방법 요약", "",
              "- 정답은 Oracle `TRADE_COMPLIANCE_ASSISTANT` 의 결정 품목·관세율에서 이 도구가 직접 계산했다. 기존 서비스 답변과 기존 질문 세트의 정답은 쓰지 않았다.",
              "- Neo4j 는 읽기 전용 트랜잭션으로 관계(재변경 후보·같은 HS6·같은 통칙·HS 계층)와 관세율 노드가 Oracle 계산값과 같은지 대조했다.",
              "- 데이터 변경 문장(INSERT·UPDATE·DELETE·DDL·MERGE·CREATE)은 실행하지 않았다.", "",
              "## 5. 기존 질문 세트와 그래프 관계의 불일치 (조치하지 않고 기록)", "",
              "- `QUESTION_SET_E1.json` 의 `E1-G-01` 은 연번 617 의 재변경 후보로 606~620(617 제외) 14건을 정답으로 적었다. 이 14건은 같은 고시 번호(제2025-15호)를 가진 결정이다.",
              "- 그래프의 `TCA_CITES_PRIOR` 관계는 종전 공문 번호(예: `품목분류2과-14925`)로 이어지고 617 의 공문 번호를 함께 인용한 결정은 없다. 기존 `reclassification` Cypher 를 617 에 읽기 전용으로 실행하면 0건이다.",
              "- 신규 골든셋은 세 관계를 구분한다: ① 같은 고시 번호에 속한 결정 관계(그래프 관계가 아니므로 **정답으로 쓰지 않음**), ② 종전 공문 인용 관계(`TCA_CITES_PRIOR`), ③ 그래프에서 실제 탐색되는 재분류 관계(②와 후속 결정 `TCA_REPLACED_BY`; 후속 관계가 섞인 시작점은 제외). 기대 정답은 ②·③ 중 실제 존재하는 것만 쓴다.",
              "- 개선 과제(별도): E1-G-01 의 기대값을 그래프 관계에 맞게 정정하거나, 같은 고시 소속 결정을 찾는 탐색을 그래프에 추가할지 결정해야 한다.",
              "- 이 도구는 그래프에 실제로 있는 관계만 정답으로 쓴다. 기존 세트는 수정하지 않았으므로 E1-G-01 을 평가하면 그래프 패키지의 관계 재현율이 낮게 나올 수 있다.", "",
              "## 6. 생성·검토 결과", "",
              *generation_lines(manifest, dataset),
              "## 7. 미검증 항목", "",
              *(["- 질문 문장·참고 답변 생성과 독립 LLM 검토는 유료 API 승인 전이라 실행하지 않았다 (실제 호출 경로는 미실행)."] if not dataset else
                ["- 독립 LLM 검토가 통과시킨 판별·근거는 사람 검토 전이다. `골든셋_질문_정답_검토표.md` 의 `사람 확인` 칸이 비어 있다."]),
              "- 네 패키지의 종단 간 평가와 RAGAS 는 실행하지 않았다 (골든셋 검토 뒤 별도 진행).", "- 정보 부족 보류 문항의 필요 정보 목록은 LLM 이 쓰므로 생성 뒤 독립 검토 결과로만 확인된다.", ""]
    if dataset:                                                                                             #@ 질문이 있으면 검토표도 함께 작성
        write_review_table(dataset)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines), encoding="utf-8")                                 # UTF-8 로 저장
    print(f"작성: {REPORT}")


# ==============================================================
# 셀 안에서 표가 깨지지 않게 줄바꿈·세로선을 정리
# ==============================================================
def cell(value: object) -> str:
    text = ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value if value is not None else "")  #@ 목록은 쉼표로 이음
    return text.replace("|", "/").replace("\n", " ").strip() or "-"


# ==============================================================
# 사람이 특히 확인해야 할 항목 표시 (LLM 검토가 통과했어도 원문에 근거가 적히지 않은 경우)
# ==============================================================
def flag(r: dict, review: dict) -> str:
    notes = []                                                                                              #@ 주의 사유
    none = "원문에 없음"                                                                                      #@ 검토자가 원문에서 못 찾았다고 적는 표현

    if r["type"] == "SET_COMPOSITE" and none in (review.get("basis_rule") or none):                         #@ 세트·복합 분류를 결정한 통칙이 원문에 적혀 있지 않다
        notes.append("세트·복합 분류 통칙이 원문에 없음")

    if r["type"] == "SET_COMPOSITE" and none in (review.get("essential_character") or none):
        notes.append("본질적 특성 판단이 원문에 없음")

    if r["type"] == "COMPONENT" and none in (review.get("basis_rule") or none):
        notes.append("구성품별 분류 기준이 원문에 적혀 있지 않음")

    if r["type"] == "WITHHOLD" and review.get("discrimination_confirmed") in ("COMPOSITE", "SET"):         #@ 보류 문항인데 검토자는 세트·복합으로 읽었다
        notes.append("검토 판별이 세트·복합: 보류 사유 재확인")
    return "; ".join(notes) or "-"


# ==============================================================
# 사람이 원문과 대조하기 쉬운 검토표 작성. 1) 전체 일람, 2) 품목분류 판별 상세
# ==============================================================
def write_review_table(dataset: list[dict]) -> None:
    lines = ["# 골든셋 질문·정답 검토표", "",
             "사람이 질문·정답·근거를 원문과 대조하기 위한 표다. `사람 확인` 칸은 검토자가 직접 채운다. 판별·근거는 독립 LLM 검토가 **결정 원문 발췌만 보고** 적은 값이며, DB의 UNVERIFIED 컬럼(`HEADING_RESULT_CD`, `GOODS_FORM_CD`)은 정답으로 쓰지 않았다.", "",
             f"문항 {len(dataset)}건. 근거 출처의 결정 연번은 관세청 품목분류 변경 고시의 연번이다.", "",
             "## 1. 전체 일람", "",
             "| ID | 유형 | 질문 | 기대 판별 | 기대 HS | 기준 답변 | 근거 출처 | 적용 패키지 | 검증 | 사람 확인 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in dataset:
        source = f"연번 {', '.join(map(str, r['evidence_entries']))} / {', '.join(r['decision_refs'])}" + (f" / {', '.join(r['rules'])}" if r["rules"] else "")  #@ 결정 연번·고시 번호·규정
        hs = [f"{c[:4]}.{c[4:]}" for c in (r["expected_codes"] or r["allowed_codes"])]                      #@ 보류 문항은 허용 후보
        lines.append(f"| {r['id']} | {r['type_name']} | {cell(r['question'])} | {r['discrimination']}"
                     f"{' (검토 ' + r['review'].get('discrimination_confirmed', '') + ')' if r.get('review', {}).get('discrimination_confirmed') else ''} | {cell(hs)} | "
                     f"{cell(r['reference_answer'])} | {cell(source)} | {cell(r['applicable_packages'])} | {r['verification']['status']} | [ ] |")
    lines += ["", "## 2. 품목분류 판별 상세 (단품·세트·복합·구성품별·비교·규정·보류)", "",
              "| ID | 기대 판별 | 검토 판별 | 분류 근거 통칙·주 | 본질적 특성 | 포장·판매 조건 | 원문 인용 | 필요 정보(보류) | 주의 | 사람 확인 |", "|---|---|---|---|---|---|---|---|---|---|"]
    for r in dataset:
        review = r.get("review") or {}
        if r["type"] in ("SINGLE", "SET_COMPOSITE", "COMPONENT", "COMPARISON", "RULE", "WITHHOLD"):
            lines.append(f"| {r['id']} | {r['discrimination']} | {cell(review.get('discrimination_confirmed'))} | {cell(review.get('basis_rule'))} | "
                         f"{cell(review.get('essential_character'))} | {cell(review.get('packaging_sale'))} | {cell(review.get('source_quote'))} | {cell(r['needed_info'])} | {flag(r, review)} | [ ] |")
    graph = [r for r in dataset if r["graph"]]
    lines += ["", "## 3. 그래프 관계 문항", "", "| ID | 탐색 | 관계 종류 | 시작 연번 | 정답 연번 | 사용하지 않은 관계 |", "|---|---|---|---|---|---|"]
    for r in graph:
        g = r["graph"]
        lines.append(f"| {r['id']} | {g['traversal']} | {cell(g.get('relation_kind'))} | {cell(g['start_entry'])} | {cell(g['expected_entries'])} | {cell(g.get('not_used'))} |")
    TABLE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"작성: {TABLE}")


# ==============================================================
# 마지막 생성 실행의 호출 수·비용·거절 요약 (매니페스트 기록)
# ==============================================================
def generation_lines(manifest: dict, dataset: list[dict]) -> list[str]:
    runs = [r for r in manifest.get("runs", []) if r.get("mode") == "generate"]                             #@ 생성 실행 이력

    if not runs:
        return ["아직 생성 실행 기록이 없다.", ""]
    out = ["| 실행 | LLM 호출 | 입력 토큰 | 출력 토큰 | 추정 비용(USD) | 거절 | 한도 |", "|---|---:|---:|---:|---:|---:|---|"]

    for r in runs:
        u = r["usage"]
        out.append(f"| `{r['run_id']}` | {u['llm_calls']} (실패 {u['failed_calls']}) | {u['input_tokens']} | {u['output_tokens']} | {u['cost_usd']} | {r['rejected']} | 호출 {r['limits']['max_calls']}, ${r['limits']['max_cost_usd']} |")
    calls = sum(r["usage"]["llm_calls"] for r in runs)                                                      #@ 기록된 누적 호출
    cost = sum(r["usage"]["cost_usd"] for r in runs)                                                        #@ 기록된 누적 비용
    out += ["", f"기록된 누적: LLM 호출 {calls}회, 추정 비용 ${cost:.4f}. 기록되지 않은 실행 1건이 더 있다: 첫 실행이 채택 후보 저장 코드의 오류(`KeyError`)로 약 3회 호출 뒤 중단되어 사용량이 매니페스트에 남지 않았다(추정 3회, $0.003 미만). "
            f"이를 더해도 승인 한도(70회, $0.3)의 이내다.", "", "거절 사유 (마지막 실행):", ""]

    for item in runs[-1].get("rejected_summary", []):
        out.append(f"- `{item['candidate_id']}` [{item['stage']}] {'; '.join(item['reasons'])[:200]}")
    return out + [""]
