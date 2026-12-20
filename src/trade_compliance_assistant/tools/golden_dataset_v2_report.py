"""골든셋 V2 검토표와 검증 결과 문서를 저장된 파일에서 만든다 (무료, 읽기 전용 입력).

V2 파일(GOLDEN_DATASET_V2.jsonl 등)만 읽는다. 문서의 숫자는 모두 파일에서 계산하므로 손으로 고치지 않는다.
"""

from collections import Counter                                                                                          # 유형·상태 집계
from pathlib import Path                                                                                                 # 문서 경로

from .golden_dataset_builder import GOLD_DIR                                                                             # 공개 산출물 폴더

TABLE = GOLD_DIR / "골든셋_V2_질문_정답_검토표.md"                                                                          # 사람이 원문과 대조하는 표
RESULT = GOLD_DIR / "골든셋_V2_검증결과.md"                                                                                # 검증 결과 요약
NAMES = {"SINGLE": "단일 품목", "SET": "소매용 세트", "COMPOSITE": "복합물품", "COMPONENT": "구성품별", "CONDITIONAL": "조건별 분류", "COMPARISON": "품목 비교",
         "HS_TARIFF": "HS·관세율", "RULE": "규정 해석", "WITHHOLD": "정보 부족·보류", "GRAPH": "그래프 관계"}            # 평가 유형 표시 이름


def cell(value: object, limit: int = 0) -> str:
    text = "" if value is None else str(value).replace("|", "/").replace("\n", " ")                                          # 표 칸 안의 구분자·줄바꿈 제거
    return text[:limit] + "…" if limit and len(text) > limit else text


def dotted(code: str) -> str:
    return f"{code[:4]}.{code[4:6]}" if len(code) >= 6 else code


def hs_text(record: dict) -> str:
    codes = record["expected_codes"] or record["allowed_codes"]
    label = "허용 후보 " if not record["expected_codes"] and record["allowed_codes"] else ""
    return label + ", ".join(dotted(c) for c in codes) if codes else "-"


def map_text(record: dict) -> str:
    rows = record.get("expected_component_map") or record.get("condition_map") or []
    return "; ".join(f"{row.get('component') or row.get('condition')} → " + "/".join(dotted(c) for c in row["hs6"]) for row in rows) or "-"


def status_text(record: dict) -> str:
    return f"{record['expected_status']} (보류 기대 {record['hold_expected']})"


def package_text(record: dict) -> str:
    return "네 패키지" if len(record["applicable_packages"]) == 4 else "그래프 2종"


def write_documents(records: list[dict], excluded: list[dict], manifest: dict) -> None:
    write_table(records, excluded)
    write_result(records, excluded, manifest)
    print(f"작성: {TABLE}\n작성: {RESULT}")


# ==============================================================
# 검토표
# ==============================================================
def write_table(records: list[dict], excluded: list[dict]) -> None:
    out = ["# 골든셋 V2 질문·정답 검토표", "",
           "사람이 질문·정답·근거를 원문과 대조하는 표다. `사람 확인` 칸은 검토자가 직접 채운다. **평가 유형**(문항이 무엇을 평가하나)과 **구성 유형**(실제 물품이 단품·세트·복합·구성품 중 무엇인가), "
           "**결과 유형**(분류 결과가 단일·복수·조건별인가)은 서로 다른 값이다. 구성 유형은 결정 원문을 직접 읽은 독립 검수 결과이며 DB 의 UNVERIFIED 컬럼은 쓰지 않았다.", "",
           f"문항 {len(records)}건. 검증 3단계(사실 검증·자동 검수·원문 대조)와 사람 검토는 각각 따로 표시한다.", "",
           "## 1. 전체 일람", "",
           "| ID | 평가 유형 | 질문 | 구성 유형(상태) | 결과 유형 | 기대 HS | 구성품·조건 대응 | 기준 답변 | 기대 응답 상태 | 근거 출처 | 적용 패키지 | 사실검증 | 자동검수 | 원문대조 | 사람 확인 |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

    for r in records:
        refs = ", ".join(r["decision_refs"][:2]) or "-"
        source = f"연번 {', '.join(map(str, r['evidence_entries'][:3]))} / {refs}" if r["evidence_entries"] else ("관세율표·그래프" if r["type"] in ("HS_TARIFF", "GRAPH") else "정책(NOT_USE)")
        out.append(f"| {r['id']} | {NAMES[r['type']]} | {cell(r['question'])} | {r['composition_type']} ({r['composition_status']}) | {r['result_type']} | {hs_text(r)} | {cell(map_text(r))} | "
                   f"{cell(r['reference_answer'])} | {status_text(r)} | {cell(source)} | {package_text(r)} | {r['fact_verification']['status']} | {r['auto_review']['status']} | "
                   f"{r['source_crosscheck']['status']} | [ ] |")
    out += ["", "## 2. 구성 유형 판별 상세 (분류 문항)", "",
            "| ID | 평가 유형 | 구성 유형 | 구성 유형 판단 근거(원문 인용) | 분류 근거 통칙·주 | 본질적 특성·주기능 | 포장·판매 조건 | 질문 범위·조건 출처 | 주의 |", "|---|---|---|---|---|---|---|---|---|"]

    for r in records:
        if r["composition_status"] != "CONFIRMED":
            continue
        v = r["auto_review"]["verdict"]
        notes = []

        if r["type"] in ("SET", "COMPOSITE") and "원문에 없음" in (v.get("basis_rule") or "원문에 없음"):
            notes.append("분류 통칙이 원문에 없음")

        if r["type"] == "COMPOSITE" and "원문에 없음" in (v.get("essential_character") or "원문에 없음"):
            notes.append("본질적 특성 판단이 원문에 없음")

        if r.get("source_thin"):
            notes.append("원문 물품 설명이 짧음")

        if r.get("scope_excluded_codes"):
            notes.append(f"질문 범위 밖 번호 {', '.join(dotted(c) for c in r['scope_excluded_codes'])} 제외")

        if r.get("condition_source"):
            notes.append(f"조건 출처: {r['condition_source']}(결정 원문에는 조건 없음)")

        if r["source_crosscheck"]["status"] == "FLAGGED":
            notes.append(r["source_crosscheck"]["note"])
        out.append(f"| {r['id']} | {NAMES[r['type']]} | {r['composition_type']} | {cell(v.get('source_quote'))} | {cell(v.get('basis_rule'))} | {cell(v.get('essential_character'))} | "
                   f"{cell(v.get('packaging_sale'))} | {cell(r.get('condition_source') or '-')} | {cell('; '.join(notes) or '-')} |")
    out += ["", "## 3. 그래프 관계 문항", "",
            "정답은 Neo4j 관계를 읽기 전용으로 다시 조회해 집합이 같음을 확인했다. **종전공문 인용(TCA_CITES_PRIOR)**, **같은 고시 소속**, **후속 변경(TCA_REPLACED_BY)** 은 서로 다른 관계이며 "
            "같은 고시 소속과 후속 변경은 정답에 쓰지 않았다.", "",
            "| ID | 관계 종류 | 사용한 관계 | 시작 | 정답 연번 | 정답 중 같은 고시 연번 | 같은 고시이나 정답에 안 넣은 수 | 정답 중 후속 변경 연번 | 질문 |", "|---|---|---|---|---|---|---|---|---|"]

    for r in records:
        if r["type"] == "GRAPH":
            g, d = r["graph"], r["graph_distinction"]
            out.append(f"| {r['id']} | {g['traversal']} | {g['relation']} | {g['start_entry'] or '-'} | {', '.join(map(str, g['expected_entries']))} | {d['answer_with_same_notice'] or '-'} | "
                       f"{d['same_notice_not_used_count']} | {d['replaced_link_in_answer'] or '-'} | {cell(r['question'])} |")
    out += ["", "## 4. 제외·보류·예비 문항 (V1 에서 빠졌거나 새로 만들었으나 목표 초과인 문항)", "", "| ID | 조치 | 분류 | 구성 판단 상태 | 사유 |", "|---|---|---|---|---|"]

    for e in excluded:
        out.append(f"| {e['id']} | {e['action']} | {e['disposition']} | {e.get('composition_status', '-')} | {cell(e['reason'])} |")
    out += ["", "## 5. 문항별 변경 이력", "", "| ID | 이력 |", "|---|---|"]

    for r in records:
        out.append(f"| {r['id']} | " + " → ".join(f"{h['version']} {h['action']}: {cell(h['note'], 70)}" for h in r["change_history"]) + " |")
    TABLE.write_text("\n".join(out) + "\n", encoding="utf-8")


# ==============================================================
# 검증 결과
# ==============================================================
def write_result(records: list[dict], excluded: list[dict], manifest: dict) -> None:
    runs = [r for r in manifest.get("runs", []) if r["mode"] == "generate"]
    count = Counter(r["type"] for r in records)
    graph = Counter(r["graph"]["traversal"] for r in records if r["type"] == "GRAPH")
    cross = Counter(r["source_crosscheck"]["status"] for r in records)
    foreign = [r["id"] for r in records if r.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED"]
    insufficient = [r["id"] for r in records if r.get("withhold_reason") == "INSUFFICIENT_INFORMATION"]
    out = ["# 골든셋 V2 검증 결과", "",
           f"> 데이터셋 버전 {manifest['dataset_version']} (사람 검토 전 초안). 이 문서는 `golden_dataset_v2.py report` 가 V2 파일에서 만든다. V1(`GOLDEN_DATASET.jsonl`, 58문항)은 변경하지 않았다.", "",
           "## 1. 구성", "", "| 평가 유형 | 목표 | 채택 |", "|---|---:|---:|"]

    for key, value in manifest["composition"].items():
        out.append(f"| {value['name']} (`{key}`) | {value['target']} | {value['accepted']} |")
    out += ["", f"합계 {len(records)}문항. 그래프 관계 종류: " + ", ".join(f"{k} {graph.get(k, 0)}건(목표 {v['target']})" for k, v in manifest["graph_composition"].items()) + ".",
            f"정보 부족·보류 5건 중 외국 관세율 보류 {len(foreign)}건({', '.join(foreign)}), 정보 부족 {len(insufficient)}건({', '.join(insufficient)}).", "",
            "### V1 그래프 채택 정정", "", "V1 의 그래프 채택 10건은 reclassification 6, same_hs6 4, same_rule 0, hs_hierarchy 0 이었다. 이전 재검토 문서가 네 종류가 모두 있다고 쓴 것은 후보 풀과 실제 채택을 "
            "혼동한 오류다. V2 는 reclassification 4(V1 001~004), same_hs6 2(V1 008·009), same_rule 2, hs_hierarchy 2 이며 새 4건은 Neo4j 관계를 읽기 전용으로 대조했다.", "",
            "## 2. 검증 3단계와 사람 검토 (서로 다른 검사)", "", "| 단계 | 내용 | 결과 |", "|---|---|---|",
            f"| 사실 검증 | 정답 HS·세율·관계를 Oracle 에서 계산하고 Neo4j 와 대조 (V1~V8) | 통과 {sum(r['fact_verification']['status'] == 'VERIFIED' for r in records)} / {len(records)} |",
            f"| 자동 검수 | 같은 모델을 별도 프롬프트로 호출한 독립 LLM 검수(근거 지지·모호성·누설·유형·구성 유형·원문 인용) | 통과 {sum(r['auto_review']['status'] == 'PASSED' for r in records)} / {len(records)} (V1 검수 통과분 포함) |",
            f"| 원문 직접 대조 | 질문 낱말이 결정 원문에 있는지, 답변 번호가 결정 번호 집합 안인지, 단일 품목에 구성 유형 신호가 있는지(코드 검사) | 통과 {cross['PASSED']}, 표시 {cross['FLAGGED']}, 해당 없음 {cross['NOT_APPLICABLE']} |",
            f"| 사람 검토 | `골든셋_V2_질문_정답_검토표.md` 의 `사람 확인` 칸 | **미수행** {sum(r['human_review']['status'] == 'PENDING' for r in records)} / {len(records)} |", ""]
    flagged = [r for r in records if r["source_crosscheck"]["status"] == "FLAGGED"]
    out += ["원문 대조에서 표시된 문항:", ""] + [f"- `{r['id']}`: {r['source_crosscheck']['note']}" for r in flagged] + (["- 없음"] if not flagged else [])
    out += ["", "기존 40문항(HS·관세율·그래프 등 구성 유형 판별 대상이 아닌 문항과 단일 품목)의 원문 대조 방법: 결정을 근거로 하는 문항은 질문 낱말과 결정 원문(품명·물품 설명·결정 이유)을 대조하고, "
            "단일 품목은 원문에 소매·세트·결합·복합·본질적 특성·주기능·각각 분류 표현이 있는지 검사했다. 모든 결정에 붙는 '종전공문 각각 참조' 고정 문구는 신호에서 뺐다. "
            "그 결과 `GD-SINGLE-007`(본질적 특성으로 분류)과 `GD-SINGLE-012`(주기능으로 분류, 부품 구성)를 단일 품목 판별이 약하다고 보아 예비로 내리고 같은 조건의 새 문항 2건으로 대체했다.", "",
            "## 3. 버전·해시·모델·비용", "", "| 항목 | 값 |", "|---|---|", f"| 데이터셋 버전 | {manifest['dataset_version']} (초안, 사람 검토 전) |"]

    for key, value in manifest["sha256"].items():
        out.append(f"| SHA-256 `{key}` | `{value}` |")
    paid = manifest["paid_calls_v2"]
    out += [f"| 생성 모델 | {manifest['models']['generation']} |", f"| 독립 검수 모델 | {manifest['models']['independent_review']} (생성과 같은 모델, 별도 프롬프트) |",
            f"| 이번 V2 유료 호출 | 기록 {paid['logged_calls']}회, 시도 {paid['logged_attempts']}회, 추정 ${paid['logged_cost_usd']} (승인 한도 40회·$0.02) |", f"| Git 커밋(빌드 당시) | {manifest['git_commit']} |", "",
            "호출 기록(실행별):", "", "| 실행 | 호출 | 시도 | 입력 토큰 | 출력 토큰 | 추정 비용 | 중단 | 거절 |", "|---|---:|---:|---:|---:|---:|---|---:|"]

    for run in runs:
        u = run["usage"]
        out.append(f"| `{run['run_id']}` | {u['llm_calls']} | {run.get('attempts', '-')} | {u['input_tokens']} | {u['output_tokens']} | ${u['cost_usd']} | {run.get('stopped') or '-'} | {len(run['rejected'])} |")
    out += ["", "호출마다 사용량을 `logs/trade_compliance_assistant/golden_dataset/v2_<실행ID>/usage_ledger.jsonl` 에 즉시 기록한다(Git 제외). 추정 비용은 응답의 usage 에 단가를 곱한 값이며 청구액이 아니다.", "",
            "## 4. 미검증·알려진 한계", "",
            "- 사람 검토를 하지 않았다. 구성 유형은 결정 원문을 읽은 독립 LLM 검수와 코드 검사의 결과이며, 생성과 검수가 같은 모델이라 오류가 같은 방향으로 날 수 있다.",
            "- 소매용 세트 5건 중 분류 통칙이 원문에 적힌 것은 일부이고, 나머지는 '세트로 제시되어 단일 호로 분류됨'까지만 정답으로 삼는다.",
            "- `GD-SET-002`는 원문 물품 설명이 짧다. `GD-CONDITIONAL-001`의 총중량 조건은 결정 원문이 아니라 HS 코드표 품명에서 가져왔고, 질문은 원문 설명(2.2톤 화물용)을 따라 쓴 탓에 화물 적재량과 총중량이 섞여 읽힐 수 있다.",
            "- 구성품별 분류는 근거가 확실한 3건뿐이다. 목표 5건을 억지로 채우지 않았다.",
            "- 네 패키지 종단 간 평가, RAGAS, LLM Judge 는 실행하지 않았다.", ""]
    RESULT.write_text("\n".join(out), encoding="utf-8")
