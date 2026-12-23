"""공통 골든셋 V2 구성·생성·검증 도구.

V1(GOLDEN_DATASET.jsonl, 58문항 초안)은 바꾸지 않고 보존한다. 이 도구는 V1 문항을 원문 근거에 따라 유지·이동·제외하고,
부족한 문항만 새로 만들어 별도 파일(GOLDEN_DATASET_V2.jsonl 등)로 저장한다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.golden_dataset_v2 plan       # 신규 후보·사실 검증·예상 호출 (무료)
  ... generate --execute --max-calls 40 --max-cost 0.02                                            # 신규·수정 문항 생성과 독립 검수 (유료, 승인된 한도)
  ... build                                                                                        # V1 + 신규로 V2 조립, 원문 대조, 사실 검증, 파일 저장 (무료)
  ... verify                                                                                       # 저장된 V2 를 Oracle·Neo4j 와 다시 대조 (무료)
  ... report                                                                                       # 검토표·검증 결과 문서 작성 (무료)

원칙: 정답(HS 번호·세율·연번·관계)은 Oracle·Neo4j 에서 계산한다. DB 의 UNVERIFIED 컬럼은 정답으로 쓰지 않는다.
LLM 은 질문·참고 답변 초안과 독립 검수에만 쓰고, 호출마다 사용량을 즉시 장부(logs/)에 남긴다.
"""

import argparse                                                                                                                                          # 하위 명령과 유료 호출 옵션
import json                                                                                                                                              # 장부·레코드 입출력
import math                                                                                                                                              # 묶음 수 계산
import os                                                                                                                                                # 장부를 디스크에 바로 기록
import re                                                                                                                                                # 질문 어휘·원문 신호 검색
from datetime import datetime, timezone                                                                                                                  # 실행 시각
from difflib import SequenceMatcher                                                                                                                      # 질문 중복 검사
from pathlib import Path                                                                                                                                 # 산출물 경로

from openai import OpenAI                                                                                                                                # 질문 작성·검수 LLM 클라이언트

from ..simple.config import ANSWER_MODEL                                                                                                                 # 프로젝트가 정한 OpenAI 모델 (새 모델을 도입하지 않는다)
from ..simple.service.question_analysis_service import ask_structured                                                                                    # 구조화 출력 호출 (기존 프로젝트의 호출 방식 그대로)
from ..evaluation.runners.evaluate import UsageMeter, BudgetGuard                                                                                                            # 실제 HTTP 응답 기준 사용량·예산 가드
from .golden_dataset_builder import (DATASET as V1_DATASET, DRAFT_SYSTEM, GOLD_DIR, LOG_ROOT, ROOT, SIMILAR, TYPE_GUIDE, git_commit,                      # V1 도구의 검증된 부품을 재사용
                                     mechanical_check, read_jsonl, sha256_of, to_question, write_jsonl)
from .golden_dataset_facts import AS_OF, SourceData, dotted, build_candidates, squeeze, verify_candidate                                                 # 원천 자료·정답 계산·관계 검증
from .golden_dataset_model import ALL_PACKAGES, GRAPH_PACKAGES, DraftBatch, ReviewBatch                                                                  # LLM 응답 계약
from .golden_dataset_repository import GoldenDatasetRepository                                                                                           # 읽기 전용 Oracle·Neo4j

VERSION = "2.0"                                                                                                                                          # 골든셋 버전
DATASET = GOLD_DIR / "GOLDEN_DATASET_V2.jsonl"                                                                                                           # V2 문항 (검증 통과분)
NEW_ITEMS = GOLD_DIR / "GOLDEN_V2_NEW_ITEMS.jsonl"                                                                                                       # 이번에 새로 만든 문항 (생성 중간 결과, 중단돼도 보존)
EXCLUDED = GOLD_DIR / "GOLDEN_V2_EXCLUDED.jsonl"                                                                                                         # 제외·보류·예비 문항과 사유
QUESTION_SET = GOLD_DIR / "GOLDEN_QUESTION_SET_V2.json"                                                                                                  # 평가기 호환 문항 파일
MANIFEST = GOLD_DIR / "GOLDEN_MANIFEST_V2.json"                                                                                                          # 버전·해시·모델·비용·구성
V1_QUESTION_SET = GOLD_DIR / "GOLDEN_QUESTION_SET.json"                                                                                                  # V1 평가기 문항 (해시 기록용)
BATCH = 5                                                                                                                                                # LLM 한 번에 처리하는 후보 수

V2_TYPES = {                                                                                                                                             # 평가 유형: (이름, 목표, 적용 범위). 평가 유형은 실제 물품 구성 유형과 다르다
    "SINGLE": ("단일 품목 분류", 10, "COMMON"), "SET": ("소매용 세트상품 분류", 5, "COMMON"), "COMPOSITE": ("복합물품 분류", 5, "COMMON"),
    "COMPONENT": ("구성품별 개별 분류", 3, "COMMON"), "CONDITIONAL": ("조건별 분류", 1, "COMMON"), "COMPARISON": ("품목 비교", 5, "COMMON"),
    "HS_TARIFF": ("HS 번호·관세율", 10, "COMMON"), "RULE": ("분류 규정 해석", 5, "COMMON"), "WITHHOLD": ("정보 부족·보류", 5, "COMMON"),
    "GRAPH": ("그래프 관계 탐색", 10, "GRAPH_ONLY")}
LEGACY_KIND = {"SET": "SET_COMPOSITE", "COMPOSITE": "SET_COMPOSITE", "CONDITIONAL": "COMPONENT"}                                                           # V1 기계 검사가 아는 유형 이름
GRAPH_GOAL = {"reclassification": 4, "same_hs6": 2, "same_rule": 2, "hs_hierarchy": 2}                                                                   # 그래프 관계 종류별 목표
COMPOSITION = ("SINGLE", "SET", "COMPOSITE", "COMPONENT")                                                                                                # 실제 물품 구성 유형 (평가 유형과 별개)
RESULT_LEGACY = {"SINGLE_HS": "SINGLE", "MULTI_HS_BY_COMPONENT": "MULTIPLE", "MULTI_HS_BY_ITEM": "MULTIPLE", "CONDITIONAL_HS": "CONDITIONAL",
                 "WITHHOLD": "CONDITIONAL", "TARIFF_RATE": "NONE", "GRAPH_RELATION": "NONE"}                                                            # 기존 평가기 필드 expected_result 값

TYPE_GUIDE_V2 = dict(TYPE_GUIDE) | {                                                                                                                     # 새 유형의 질문·답변 작성 지침
    "SET": "소매용으로 함께 포장·제시된 물품 전체를 어떻게 분류하는지 묻는다. 질문에는 소매용 세트로 제시된 상황을 설명하되 HS 번호·결정 번호는 쓰지 않는다. "
           "답변은 세트 전체를 분류한 확정 HS 번호와 근거에 적힌 이유만 쓴다(근거에 없는 통칙 번호·본질적 특성 판단을 만들지 않는다).",
    "COMPOSITE": "서로 다른 재료·부분이 결합된 물품을 전체로 어떻게 분류하는지, 어느 구성요소·기능을 기준으로 했는지 묻는다. 질문에 HS 번호·결정 번호 금지. "
                 "답변은 확정 HS 번호와 근거에 적힌 본질적 특성·주기능 판단만 쓴다(근거에 없는 통칙 번호를 만들지 않는다).",
    "COMPONENT": "함께 제시된 물품·구성품을 각각 따로 분류하는지와 구성품별 HS 번호를 묻는다. 질문에 HS 번호·결정 번호 금지. "
                 "답변에는 구성품 이름마다 'OO는 XXXX.XX' 형태로 번호를 짝지어 적는다. '질문 범위'가 있으면 그 범위만 다룬다.",
    "CONDITIONAL": "조건에 따라 HS 번호가 달라지는 물품이다. 질문은 '이·그' 같은 지시어 없이 물품을 근거의 품명으로 분명히 서술해 단독으로 이해되게 한다. 질문에 HS 번호·결정 번호 금지. 답변은 근거의 '조건별 분류' 문장에 있는 조건마다 HS 번호를 짝지어 쓴다. "
                   "근거에 없는 조건을 만들지 않는다."}
REVIEW_SYSTEM_V2 = (                                                                                                                                     # 독립 검수 지시: 구성 유형 정의를 V1 보다 엄격하게 둔다
    "당신은 평가 데이터 독립 검토자다. 작성자의 의도를 모른다. 후보마다 근거·정답 사실·질문·참고 답변을 대조해 판정한다. "
    "supported: 참고 답변의 모든 사실(코드·세율·연번·규정·조건)이 근거에 있다. unambiguous: 질문이 한 의미이고 정답이 정해져 있다. "
    "no_leak: 질문이 정답 HS 번호·결정 번호를 알려주지 않는다(비교·관세율·규정·보류·그래프 유형은 질문에 번호를 쓸 수 있으니 true). "
    "type_ok: 질문과 정답이 지정된 유형과 근거 원문에 맞는다. 하나라도 false 이면 reason 에 구체적 이유를 쓴다. "
    "discrimination_confirmed 는 근거 설명 원문만 보고 판단한 **물품의 실제 구성 유형**이다: SINGLE(하나의 물품), SET(소매용 세트로 함께 포장·제시), "
    "COMPOSITE(서로 다른 재료·부분이 하나로 결합된 복합물품), COMPONENT(함께 제시된 서로 다른 물품·구성품을 각각 분류), UNCLEAR(원문만으로 판단 불가). "
    "부품이 결합되어 있다는 사실만으로 SET·COMPOSITE 로 판단하지 말고 원문이 그렇게 밝힌 경우에만 고른다. DB 값은 신뢰하지 않고 추측하지 않는다. "
    "basis_rule·essential_character·packaging_sale 은 원문에 적힌 내용만 쓰고 없으면 '원문에 없음', source_quote 는 근거 설명에서 그대로 한 문장을 인용한다. "
    "후보마다 정확히 한 건씩 응답한다.")

V1_ACTIONS = {                                                                                                                                           # V1 문항 id -> (조치, V2 유형, 사유). 조치: KEEP 유지, DROP 제외·보류·예비, MOVE 다른 문항으로 대체
    "GD-SET_COMPOSITE-005": ("KEEP", "COMPOSITE", "원문이 통칙 제3호 나목과 본질적 특성을 밝힘"),
    "GD-SET_COMPOSITE-008": ("KEEP", "COMPOSITE", "원문이 용기보다 배출펌프에 본질적 특성이 있다고 밝힘(통칙 번호는 원문에 없음)"),
    "GD-SET_COMPOSITE-018": ("KEEP", "COMPOSITE", "원문이 두 재료 결합 물품의 본질적 특성을 셀룰러 고무로 밝힘"),
    "GD-SET_COMPOSITE-020": ("KEEP", "COMPOSITE", "원문이 복합물품의 본질적 특성을 유리섬유로 밝힘"),
    "GD-SET_COMPOSITE-025": ("DROP", "RESERVE", "예비: 본질적 특성은 있으나 통칙 근거가 약해 복합물품 5건 목표에서 제외"),
    "GD-SET_COMPOSITE-030": ("DROP", "RESERVE", "예비: 주기능 판단은 있으나 통칙 근거가 약해 복합물품 5건 목표에서 제외"),
    "GD-SET_COMPOSITE-004": ("DROP", "RECLASSIFY_SINGLE", "제외: 용접된 단일 제품이며 세트·복합 판단 근거가 원문에 없음(단일 품목 후보로 재분류)"),
    "GD-SET_COMPOSITE-010": ("DROP", "RECLASSIFY_SINGLE", "제외: 호 문언('접속함')에 해당하는 단일 물품(단일 품목 후보로 재분류)"),
    "GD-SET_COMPOSITE-011": ("DROP", "RECLASSIFY_SINGLE", "제외: 동축케이블 호의 단일 물품(단일 품목 후보로 재분류)"),
    "GD-SET_COMPOSITE-026": ("DROP", "HOLD", "보류: 결합 물품이나 세트·복합 판단 근거가 원문에 없어 UNDETERMINED_INSUFFICIENT_SOURCE"),
    "GD-COMPONENT-001": ("MOVE", "CONDITIONAL", "구성품이 아니라 총중량 조건별 분류라 CONDITIONAL-001 로 대체"),
    "GD-COMPONENT-003": ("KEEP", "COMPONENT", "원문이 차량과 캠퍼를 각각 다른 번호로 분류(결정 이유의 '각각')"),
    "GD-COMPONENT-005": ("KEEP", "COMPONENT", "원문이 ①단일 화합물 ②조제품으로 각각 분류(함께 제시된 서로 다른 물품)"),
    "GD-WITHHOLD-005": ("MOVE", "COMPONENT", "소매용 세트 의류를 각각 분류한 근거라 구성품별 문항(COMPONENT-006)으로 이동"),
    "GD-SINGLE-007": ("DROP", "RESERVE", "예비: 결정 이유가 본질적 특성으로 분류해 부품·재료 결합 물품 가능성이 있어 단일 품목 판별이 약함(복합물품 후보)"),
    "GD-SINGLE-012": ("DROP", "RESERVE", "예비: 주기판·LCD·프레임으로 구성된 계기판을 주기능으로 분류해 단일 품목 판별이 약함(복합물품 후보)"),
    "GD-GRAPH-005": ("DROP", "RESERVE", "예비: 재분류 관계 목표 4건 초과분"), "GD-GRAPH-006": ("DROP", "RESERVE", "예비: 재분류 관계 목표 4건 초과분"),
    "GD-GRAPH-007": ("DROP", "RESERVE", "예비: 정답 연번 164 에 후속 변경(TCA_REPLACED_BY) 관계가 함께 있어 관계 구분이 흐려짐"),
    "GD-GRAPH-010": ("DROP", "RESERVE", "예비: 같은 HS6 관계 목표 2건 초과분")}

COMPONENT_MAPS = {                                                                                                                                       # 구성품별 HS 대응 정답. hs6 는 원문이 허용한 번호 목록, aliases 는 답변에서 이름을 알아보는 표지
    "GD-COMPONENT-003": [{"component": "픽업트럭(차량)", "aliases": ["픽업트럭", "트럭", "차량"], "hs6": ["870431"], "source": "결정 이유 '그밖의 화물자동차'"},
                         {"component": "트럭 캠퍼", "aliases": ["캠퍼", "camper"], "hs6": ["870899"], "source": "결정 이유 '그밖의 차량용 부속품'"}],
    "GD-COMPONENT-005": [{"component": "화학적으로 단일한 물질", "aliases": ["단일물질", "화학적으로단일", "단일한", "단일"], "hs6": ["294000"], "source": "결정 이유 ①"},
                         {"component": "주성분 조제품", "aliases": ["조제품", "주성분"], "hs6": ["382499"], "source": "결정 이유 ②"}],
    "GD-COMPONENT-006": [{"component": "상의", "aliases": ["상의", "윗옷"], "hs6": ["610910"], "source": "결정 이유 ①~③ 상의"},
                         {"component": "하의", "aliases": ["하의", "바지"], "hs6": ["610462", "610891"], "source": "결정 이유 ①~③ 하의(6104.62 또는 6108.91)"}]}
CONDITION_MAPS = {                                                                                                                                       # 조건별 HS 대응. 조건은 결정 원문이 아니라 HS 코드표 품명에서 가져왔다(condition_source 에 기록)
    "GD-CONDITIONAL-001": [{"condition": "총중량 5톤 초과 20톤 이하", "aliases": ["5톤초과", "5톤을초과", "20톤이하", "5톤을넘"], "hs6": ["870422"]},
                           {"condition": "총중량 20톤 초과", "aliases": ["20톤초과", "20톤을초과", "20톤을넘", "20톤넘"], "hs6": ["870423"]}]}

NEW_SPECS = (                                                                                                                                            # 신규 문항: (후보 id, 평가 유형, 결정 연번, 실제 구성 유형, 결과 유형, 추가 사실)
    ("SET-001", "SET", [442], "SET", "SINGLE_HS", {}), ("SET-002", "SET", [670], "SET", "SINGLE_HS", {"source_thin": True}),
    ("SET-003", "SET", [436], "SET", "SINGLE_HS", {}), ("SET-004", "SET", [263], "SET", "SINGLE_HS", {}), ("SET-005", "SET", [32], "SET", "SINGLE_HS", {}),
    ("SET-006", "SET", [175], "SET", "SINGLE_HS", {"spare": True}),
    ("COMPOSITE-006", "COMPOSITE", [509], "COMPOSITE", "SINGLE_HS", {}), ("COMPOSITE-007", "COMPOSITE", [565], "COMPOSITE", "SINGLE_HS", {"spare": True}),
    ("COMPOSITE-008", "COMPOSITE", [467], "COMPOSITE", "SINGLE_HS", {"spare": True}),
    ("COMPONENT-006", "COMPONENT", [475], "SET", "MULTI_HS_BY_COMPONENT", {"scope_excluded_codes": ["610463"], "map": "GD-COMPONENT-006",
                                                                           "scope_note": "질문 범위: 원문 ①~③(상의 6109.10, 하의 6104.62 또는 6108.91). ④번(하의 6104.63)은 질문 범위에서 제외"}),
    ("CONDITIONAL-001", "CONDITIONAL", [72], "SINGLE", "CONDITIONAL_HS", {"map": "GD-CONDITIONAL-001", "condition_source": "HS 코드표 품명",
                                                                        "scope_note": "조건별 분류(HS 코드표 품명): 8704.22 = 총중량이 5톤 초과 20톤 이하인 것, 8704.23 = 총중량이 20톤을 초과하는 것. 결정 원문은 조건을 적지 않고 두 번호로 분류했다"}))


# ==============================================================
# 호출 한도: 시도 횟수(실패·재시도 포함)와 HTTP 응답 기준 호출 수 중 큰 값, 누적 추정 비용으로 자동 중단한다.
# 호출마다 사용량을 장부(JSONL)에 즉시 기록해 프로그램 오류로 중단돼도 누적값이 남는다.
# ==============================================================
class CallLimit:

    # ==============================================================
    # 인스턴스 멤버 변수
    # ==============================================================
    meter: UsageMeter                                                                                         # 실제 응답의 usage 로 호출·비용을 집계
    guard: BudgetGuard                                                                                        # 다음 호출이 예산을 넘을 것 같으면 중단
    max_calls: int                                                                                            # 최대 LLM 호출 수 (실패·재시도 포함)
    attempts: int                                                                                             # 응답 여부와 상관없이 시도한 호출 수
    ledger: Path                                                                                              # 호출별 사용량 장부

    def __init__(self, meter: UsageMeter, max_calls: int, max_cost: float, ledger: Path) -> None:
        self.meter, self.max_calls, self.attempts, self.ledger = meter, max_calls, 0, ledger
        self.guard = BudgetGuard(meter, max_cost)
        ledger.parent.mkdir(parents=True, exist_ok=True)

    def used(self) -> int:
        return max(self.attempts, self.meter.since()["llm_calls"])                                                                                       # 응답이 없는 시도도 한도에 넣는다

    def check(self) -> None:
        if self.used() >= self.max_calls:
            raise SystemExit(f"호출 수 상한 {self.max_calls} 에 도달해 중단했습니다.")
        self.guard.check()                                                                                                                               # 비용 상한 확인

    def ask(self, client: OpenAI, schema: type, system: str, content: str, purpose: str):
        self.check()
        self.attempts += 1
        result = ask_structured(client, schema, system, content)                                                                                         # 유료 호출 1회
        usage = self.meter.since()
        record = {"time_utc": datetime.now(timezone.utc).isoformat(), "purpose": purpose, "attempts": self.attempts, "responded": result is not None,
                  "calls_by_response": usage["llm_calls"], "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"], "cost_usd": usage["cost_usd"]}

        with self.ledger.open("a", encoding="utf-8") as stream:                                                                                          # 호출 직후 장부에 바로 덧붙이고 디스크에 밀어 넣는다
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return result


# ==============================================================
# 질문 범위 밖 번호(와 그 번호를 적은 결정 이유 문장)를 LLM 입력 근거에서 뺀다
# ==============================================================
def scoped_brief(brief: str, excluded_codes: list[str]) -> str:
    for code in excluded_codes:
        brief = re.sub(rf",?\s*{re.escape(dotted(code))}\([^)]*\)", "", brief)                                                                          # 확정 HS 목록에서 제거
        brief = re.sub(rf",?[④⑤⑥][^,/]*?{re.escape(dotted(code)[:4])}\.{re.escape(dotted(code)[5:])}[^,/]*?호에분류", "", brief)                         # 결정 이유의 해당 번호 문장 제거
    return brief


# ==============================================================
# 신규 후보 사실 만들기 (읽기 전용): 유형별 후보 목록. 정답은 Oracle 에서 계산한다.
# ==============================================================
def new_candidates(repo: GoldenDatasetRepository) -> tuple[list[dict], SourceData, dict[str, str]]:
    out, _, data, names = build_candidates(repo)                                                                                                         # V1 후보 계산 (그래프·보류 후보 재사용)
    cands: list[dict] = []

    for cid, kind, entries, composition, result, extra in NEW_SPECS:
        cand = data.base(kind, entries, int(cid.rsplit("-", 1)[1]))                                                                                      # 결정에서 정답 사실을 계산
        cand["candidate_id"] = cid
        cand["composition_type"], cand["result_type"] = composition, result
        cand["expected_result"] = RESULT_LEGACY[result]
        cand["discrimination"] = composition
        cand["brief"] = scoped_brief(data.brief(entries[0], names), extra.get("scope_excluded_codes", [])) + (f" / {extra['scope_note']}" if extra.get("scope_note") else "")
        cand["spare"] = bool(extra.get("spare"))
        cand["source_thin"] = bool(extra.get("source_thin"))
        scope_out = extra.get("scope_excluded_codes", [])
        cand["scope_excluded_codes"] = scope_out
        cand["expected_codes"] = [code for code in cand["expected_codes"] if code not in scope_out]                                                      # 질문 범위 밖 번호는 정답에서 뺀다 (기록은 남긴다)

        if extra.get("map"):
            mapping = COMPONENT_MAPS.get(extra["map"]) or CONDITION_MAPS[extra["map"]]
            cand["expected_component_map" if extra["map"] in COMPONENT_MAPS else "condition_map"] = mapping
            cand["expected_codes"] = sorted({code for row in mapping for code in row["hs6"]})                                                            # 대응표의 번호가 곧 정답 집합
        if extra.get("condition_source"):
            cand["condition_source"] = extra["condition_source"]
        cands.append(cand)
    used = {r["candidate_id"] for r in read_jsonl(V1_DATASET)}

    for cand in out["SINGLE"]:                                                                                                                           # 단일 품목 보강 후보: V1 에 없고 원문에 구성 유형 신호가 없는 것만
        entry = cand["entries"][0]
        clean = not re.search(r"소매|세트|결합|복합|본질적|주기능|각각", re.sub(r"(상세물품설명은)?종전공문(각각)?참조", "", source_text(data, [entry])))

        if cand["candidate_id"] not in used and clean:
            cand.update({"composition_type": "SINGLE", "result_type": "SINGLE_HS", "spare": False})
            cands.append(cand)
    withhold = [c for c in out["WITHHOLD"] if c.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED" and c["countries"] == ["USA"]]                   # 외국 관세율 보류 두 번째 후보(미국)

    for cand in withhold:
        cand.update({"composition_type": "NONE", "result_type": "WITHHOLD"})
        cands.append(cand)

    for entry, number in ((512, 7), (350, 8), (573, 9)):                                                                                                 # 정보 부족 보류 후보 (품명만 묻고 코드를 가르는 조건은 뺀다)
        cand = data.base("WITHHOLD", [entry], number)
        cand.update({"expected_status": "WITHHELD", "hold_expected": "PARTIAL", "withhold_reason": "INSUFFICIENT_INFORMATION", "allowed_codes": cand["expected_codes"],
                     "expected_codes": [], "discrimination": "NONE", "expected_result": "CONDITIONAL", "composition_type": "NONE", "result_type": "WITHHOLD",
                     "brief": data.brief(entry, names) + " / 질문에는 품명만 쓰고 코드를 가르는 세부 조건은 일부러 뺀다", "spare": number > 7})
        cands.append(cand)
    graph = {c["graph"]["traversal"]: [] for c in out["GRAPH"]}

    for cand in out["GRAPH"]:
        graph[cand["graph"]["traversal"]].append(cand)

    for traversal in ("same_rule", "hs_hierarchy"):                                                                                                      # V1 에서 목표 초과로 잘린 관계 종류
        for cand in graph[traversal]:
            cand.update({"composition_type": "NONE", "result_type": "GRAPH_RELATION"})
            cands.append(cand)
    return cands, data, names


# ==============================================================
# 후보 사실 -> 검사 입력. 평가 유형을 V1 기계 검사가 아는 이름으로 바꾼다.
# ==============================================================
def legacy_view(cand: dict) -> dict:
    return cand | {"type": LEGACY_KIND.get(cand["type"], cand["type"])}


# ==============================================================
# 후보 사실 검증: V1 검사(V1~V6)에 질문 범위 밖 번호를 되돌려 넣어 원천과 대조한다
# ==============================================================
def fact_checks(repo: GoldenDatasetRepository, data: SourceData, names: dict, cand: dict, cache: dict) -> dict[str, bool]:
    view = legacy_view(cand)
    view["expected_codes"] = sorted(set(cand["expected_codes"]) | set(cand.get("scope_excluded_codes") or []))                                           # 질문 범위에서 뺀 번호도 원천에는 있다
    checks = verify_candidate(repo, data, names, view, cache)
    entry = cand["entries"][0] if cand["entries"] else None

    if entry and cand["type"] in ("SET", "COMPOSITE", "COMPONENT", "CONDITIONAL", "SINGLE"):
        row = data.decisions[entry]
        checks["V7_decision_active_not_replaced"] = row["DCSN_STATUS_CD"] == "ACTIVE" and entry not in data.replaced                                      # 현행 결정이고 후속 변경 관계가 없다

    if cand["type"] in ("COMPONENT", "CONDITIONAL"):
        mapping = cand.get("expected_component_map") or cand.get("condition_map") or []
        decided = set(data.decided(entry)[0])
        checks["V8_map_codes_in_decision_or_hs_table"] = all(code in decided or code in names or code in cand["expected_codes"] for row in mapping for code in row["hs6"])
    return checks


# ==============================================================
# LLM 입력 문장
# ==============================================================
def draft_content(kind: str, cands: list[dict], feedback: dict[str, str]) -> str:
    lines = [f"유형: {V2_TYPES[kind][0]} ({kind})", f"작성 지침: {TYPE_GUIDE_V2[kind]}", ""]

    for cand in cands:
        lines.append(f"후보 {cand['candidate_id']}\n근거: {cand['brief']}")

        for key, label in (("expected_component_map", "구성품별 정답 대응"), ("condition_map", "조건별 정답 대응")):
            if cand.get(key):
                lines.append(f"{label}: " + "; ".join(f"{row.get('component') or row.get('condition')}={'/'.join(row['hs6'])}" for row in cand[key]))

        if cand["candidate_id"] in feedback:
            lines.append(f"이전 시도 거절 사유: {feedback[cand['candidate_id']]} (고쳐서 다시 작성)")
        lines.append("")
    return "\n".join(lines)


def review_content(kind: str, items: list[tuple[dict, dict]]) -> str:
    lines = [f"유형: {V2_TYPES[kind][0]} ({kind}) — {TYPE_GUIDE_V2[kind]}", ""]

    for cand, draft in items:
        gold = {"정답 HS6": cand["expected_codes"], "허용 후보 HS6": cand["allowed_codes"], "정답 관세율": cand["expected_tariffs"], "정답 규정": cand["rules"],
                "정답 관계": cand["graph"], "기대 상태": cand["expected_status"], "구성품별 대응": cand.get("expected_component_map"), "조건별 대응": cand.get("condition_map")}
        lines += [f"후보 {cand['candidate_id']}", f"근거: {cand['brief']}", f"정답 사실: {json.dumps(gold, ensure_ascii=False)}",
                  f"질문: {draft['question']}", f"참고 답변: {draft['reference_answer']}", ""]
    return "\n".join(lines)


# ==============================================================
# 구성 유형 검수 결과가 기대와 같고 원문 인용이 근거에 있는지 확인한다. 문제가 있으면 사유, 없으면 빈 문자열.
# ==============================================================
def composition_problem(cand: dict, verdict: dict) -> str:
    if cand["type"] not in ("SINGLE", "SET", "COMPOSITE", "COMPONENT", "CONDITIONAL"):
        return ""
    want = cand["composition_type"]
    confirmed = (verdict.get("discrimination_confirmed") or "").strip().upper()

    if confirmed != want:
        return f"원문 기준 구성 유형 {confirmed or '없음'} 이 기대 {want} 와 다름"
    quote = squeeze(verdict.get("source_quote"))

    if len(quote) < 8 or quote not in squeeze(cand["brief"]):
        return "구성 유형 근거 인용이 원문 발췌에 없음"

    if want == "SET" and not re.search(r"소매|세트", squeeze(cand["brief"])):
        return "원문에 소매·세트 표현이 없음"
    return ""


# ==============================================================
# 유형 하나의 후보를 묶음 단위로 초안 -> 기계 검사 -> 독립 검수한다 (유료). 통과분을 바로 파일에 덧붙인다.
# ==============================================================
def process_kind(client: OpenAI, limit: CallLimit, kind: str, cands: list[dict], accepted: list[dict], need: int, feedback: dict[str, str],
                 log: dict, run_id: str, checks: dict[str, dict]) -> None:
    for start in range(0, len(cands), BATCH):
        have = [r for r in accepted if r["type"] == kind]

        if len(have) >= need:
            break
        chunk = [c for c in cands[start:start + BATCH]]
        batch = limit.ask(client, DraftBatch, DRAFT_SYSTEM, draft_content(kind, chunk, feedback), f"draft:{kind}")
        drafts = {item.candidate_id: item.model_dump() for item in batch.items} if batch else {}
        log["drafts"].append({"kind": kind, "ids": [c["candidate_id"] for c in chunk], "drafts": drafts})
        passed: list[tuple[dict, dict]] = []

        for cand in chunk:
            draft = drafts.get(cand["candidate_id"])
            reasons = ["초안 없음(LLM 실패 또는 누락)"] if draft is None else mechanical_check(legacy_view(cand), draft)

            if draft and not reasons:
                seen = [r["question"] for r in accepted] + [d["question"] for _, d in passed]

                if any(SequenceMatcher(None, draft["question"], other).ratio() >= SIMILAR for other in seen):
                    reasons.append("다른 질문과 중복 또는 매우 유사")

            if reasons:
                log["rejected"].append({"candidate_id": cand["candidate_id"], "stage": "MECHANICAL", "reasons": reasons, "draft": draft})
                feedback[cand["candidate_id"]] = "; ".join(reasons)
            else:
                passed.append((cand, draft))

        if not passed:
            continue
        review = limit.ask(client, ReviewBatch, REVIEW_SYSTEM_V2, review_content(kind, passed), f"review:{kind}")
        verdicts = {item.candidate_id: item.model_dump() for item in review.reviews} if review else {}
        log["reviews"].append({"kind": kind, "verdicts": verdicts})

        for cand, draft in passed:
            if len([r for r in accepted if r["type"] == kind]) >= need:                                                                                  # 목표를 채웠으면 예비 후보는 채택하지 않는다
                break
            verdict = verdicts.get(cand["candidate_id"])
            ok = bool(verdict) and all(verdict[key] for key in ("supported", "unambiguous", "no_leak", "type_ok"))
            problem = "" if not ok else composition_problem(cand, verdict)

            if not ok or problem:
                reason = problem or (verdict["reason"] if verdict else "검토 응답 없음")
                log["rejected"].append({"candidate_id": cand["candidate_id"], "stage": "REVIEW" if not ok else "COMPOSITION", "reasons": [reason], "draft": draft,
                                        "verdict": verdict})
                feedback[cand["candidate_id"]] = reason
                continue
            record = to_record(cand, draft, checks[cand["candidate_id"]], run_id, verdict)
            accepted.append(record)
            write_jsonl(NEW_ITEMS, accepted)                                                                                                             # 채택 즉시 저장: 중단돼도 지금까지의 결과가 남는다


# ==============================================================
# 신규 후보 + 초안 + 검수 -> V2 레코드
# ==============================================================
def to_record(cand: dict, draft: dict, checks: dict, run_id: str, verdict: dict) -> dict:
    kind = cand["type"]
    record = base_record(cand, kind)
    record.update({"id": f"GD-{cand['candidate_id']}", "difficulty": draft["difficulty"], "question": draft["question"].strip(),
                   "reference_answer": draft["reference_answer"].strip(), "needed_info": draft.get("needed_info") or cand["needed_info"],
                   "fact_verification": {"status": "VERIFIED" if all(checks.values()) else "FAILED", "checks": checks},
                   "auto_review": {"status": "PASSED", "model": ANSWER_MODEL, "run_id": run_id, "verdict": {k: v for k, v in verdict.items() if k != "candidate_id"}},
                   "generation": {"run_id": run_id, "model": ANSWER_MODEL, "review_model": ANSWER_MODEL, "origin": "NEW_V2",
                                  "method": "정답=코드 계산, 질문·답변 초안=LLM, 독립 LLM 검수(같은 모델, 별도 프롬프트)"},
                   "change_history": [{"version": VERSION, "action": "NEW", "note": "V2 신규 문항"}]})
    return record


# ==============================================================
# 공통 레코드 뼈대: 평가 유형·구성 유형·결과 유형·정답 사실을 모두 별도 필드로 둔다
# ==============================================================
def base_record(source: dict, kind: str) -> dict:
    composition = source.get("composition_type", "NONE")
    status = ("CONFIRMED" if composition in COMPOSITION else "NOT_APPLICABLE")
    record = {key: source.get(key) for key in ("candidate_id", "entries", "evidence_entries", "expected_codes", "expected_hsk_codes", "decision_refs", "evidence_artifacts",
                                               "as_of", "countries", "rules", "expected_tariffs", "expected_status", "hold_expected", "support_scope", "graph",
                                               "needed_info", "allowed_codes", "expected_result", "withhold_reason", "multi_code_expected", "scope_excluded_codes",
                                               "expected_component_map", "condition_map", "condition_source", "source_thin") if key in source}
    record.update({"type": kind, "type_name": V2_TYPES[kind][0], "composition_type": composition if composition in COMPOSITION else "NONE", "composition_status": status,
                   "result_type": source["result_type"],
                   "applicable_packages": list(GRAPH_PACKAGES if V2_TYPES[kind][2] == "GRAPH_ONLY" else ALL_PACKAGES), "dataset_version": VERSION,
                   "evidence_ids": [f"CASE:{e}" for e in (source.get("evidence_entries") or [])],
                   "data_source": {"oracle": "TRADE_COMPLIANCE_ASSISTANT (읽기 전용)", "graph": "Neo4j TCA_* (읽기 전용 대조)",
                                   "decision_source": "관세청 품목분류 변경 고시 (TCA_DATA_SOURCE, 평가 이용·재배포 허용 확인)"},
                   "human_review": {"status": "PENDING"}})
    return record


# ==============================================================
# V1 레코드 -> V2 레코드 (질문·답변·원천 사실은 그대로, 구성·결과 유형과 이력만 추가)
# ==============================================================
RESULT_OF = {"SINGLE": "SINGLE_HS", "COMPARISON": "MULTI_HS_BY_ITEM", "HS_TARIFF": "TARIFF_RATE", "GRAPH": "GRAPH_RELATION", "WITHHOLD": "WITHHOLD"}  # V1 유형 -> 결과 유형


def adapt_v1(old: dict, kind: str, note: str) -> dict:
    source = dict(old)
    legacy = old["type"]
    source["result_type"] = ("SINGLE_HS" if legacy == "SINGLE" else "MULTI_HS_BY_COMPONENT" if kind == "COMPONENT" else "SINGLE_HS" if kind == "COMPOSITE"
                             else ("SINGLE_HS" if old["expected_result"] == "SINGLE" else "MULTI_HS_BY_ITEM") if legacy == "RULE" else RESULT_OF[legacy])
    source["composition_type"] = {"SINGLE": "SINGLE", "COMPOSITE": "COMPOSITE", "COMPONENT": "COMPONENT"}.get(kind, "NONE")
    record = base_record(source, kind)
    record.update({key: old[key] for key in ("id", "difficulty", "question", "reference_answer", "needed_info")})
    record["fact_verification"] = old["verification"]
    review = old.get("review") or {}
    record["auto_review"] = {"status": "PASSED" if review else "NOT_RUN", "model": old["generation"]["model"], "run_id": old["generation"]["run_id"], "verdict": review}
    record["generation"] = old["generation"] | {"review_model": old["generation"]["model"], "origin": "V1"}
    record["change_history"] = [{"version": "1.0", "action": "CREATED", "note": f"V1 초안({old['generation']['run_id']})"},
                                {"version": VERSION, "action": "KEEP", "note": note}]

    if old["id"] in COMPONENT_MAPS:
        record["expected_component_map"] = COMPONENT_MAPS[old["id"]]
        record["expected_codes"] = sorted({code for row in COMPONENT_MAPS[old["id"]] for code in row["hs6"]})
    return record


# ==============================================================
# 원문 직접 대조: 질문 어휘가 근거 결정 원문에 있는지, 참고 답변 번호가 결정 번호 집합 안인지, 구성 유형 신호가 기대와 어긋나는지
# ==============================================================
STOP = {"분류", "품목", "어떤", "어느", "물품", "번호", "어떻게", "알려", "알려주세요", "확인", "해당", "대해", "관련", "경우", "있는", "하는", "되는", "무엇", "결정", "연번", "기준"}
FUNCTION_WORD = re.compile(r"품목분류|확인|검토|후보|적용|가능|궁금|알려|분류|구간|달라|따라|물품|제품|해당|묻|어떻|무엇|있나요|되나요|인가요|싶습니다")  # 질문의 형식적 낱말(원문 대조 대상이 아님)
SIGNALS = {"소매": "소매 포장·세트", "세트": "세트", "결합": "결합", "복합": "복합", "본질적": "본질적 특성", "주기능": "주기능", "각각": "각각 분류"}


def source_text(data: SourceData, entries: list[int]) -> str:
    return "".join(squeeze(data.decisions[e]["ITEM_NM"]) + squeeze(data.decisions[e]["GOODS_DESC"]) + squeeze(data.decisions[e]["DCSN_REASON"]) for e in entries if e in data.decisions)


def source_crosscheck(data: SourceData, record: dict) -> dict:
    kind, entries = record["type"], record["evidence_entries"] or record["entries"]
    text = re.sub(r"(상세물품설명은)?종전공문(각각)?참조", "", source_text(data, entries)).lower()                                                                     # 모든 결정에 붙는 '종전공문 각각 참조' 고정 문구는 분류 신호가 아니다
    out: dict = {"status": "NOT_APPLICABLE", "note": ""}

    if not entries or kind in ("HS_TARIFF", "GRAPH") or (kind == "WITHHOLD" and not record["entries"]):
        out["note"] = "결정 원문이 아니라 관세율표·그래프 관계가 근거라 사실 검증(V4·V5)으로 대조"
        return out
    tokens = [t for t in re.findall(r"[가-힣A-Za-z0-9]{2,}", record["question"]) if t not in STOP and not FUNCTION_WORD.search(t)]
    found = [t for t in tokens if any(t[:n].lower() in text for n in range(len(t), 1, -1))]                                                              # 조사가 붙은 낱말은 앞부분으로도 찾는다
    ratio = len(found) / len(tokens) if tokens else 1.0
    decided = {code for e in entries if e in data.decisions for code in data.decided(e)[0]}
    answer_codes = {re.sub(r"\D", "", m)[:6] for m in re.findall(r"\d{4}\.\d{2}(?:-\d{4})?", record["reference_answer"])}
    signals = sorted({label for word, label in SIGNALS.items() if word in text})
    problems = []

    if ratio < 0.5:
        problems.append(f"질문 낱말 중 원문에서 찾은 비율 {ratio:.0%}")

    if answer_codes and not answer_codes <= (decided | set(record.get("scope_excluded_codes") or [])):
        problems.append(f"참고 답변 번호 {sorted(answer_codes - decided)} 가 결정 번호 집합 밖")

    if kind == "SINGLE" and set(signals) & {"소매 포장·세트", "세트", "본질적 특성", "주기능", "각각 분류"}:
        problems.append(f"단일 품목인데 원문에 구성 유형 신호가 있음: {signals}")
    out.update({"status": "FLAGGED" if problems else "PASSED", "term_match_ratio": round(ratio, 2), "decided_codes": sorted(decided), "signals": signals,
                "note": "; ".join(problems)})
    return out


# ==============================================================
# 그래프 문항 관계 구분 기록: 정답 관계, 같은 고시 소속(정답으로 쓰지 않음), 후속 변경 관계(정답에서 제외)를 구분한다
# ==============================================================
def graph_distinction(data: SourceData, record: dict) -> dict:
    graph = record["graph"]
    start = graph["start_entry"]
    notice = data.decisions[start]["DCSN_REF_NO"] if start else None
    same_notice = sorted(e for e, row in data.decisions.items() if notice and row["DCSN_REF_NO"] == notice and e != start)
    expected = set(graph["expected_entries"])
    return {"used_relation": graph["relation"], "used_for": graph["traversal"],
            "answer_with_same_notice": sorted(expected & set(same_notice)),                                                                              # 정답 중 시작 결정과 같은 고시인 연번(우연히 겹친 것)
            "same_notice_not_used_count": len(set(same_notice) - expected),                                                                              # 같은 고시이지만 정답에 넣지 않은 연번 수
            "replaced_link_in_answer": sorted(expected & data.replaced),                                                                                 # 후속 변경 관계가 걸린 정답 연번(없어야 한다)
            "note": "종전공문 인용(TCA_CITES_PRIOR)·같은 HS6·같은 통칙·HS 계층 관계만 정답. 같은 고시 소속과 후속 변경(TCA_REPLACED_BY) 관계는 정답에 쓰지 않음"}


# ==============================================================
# 평가기 호환 문항: V1 변환기를 재사용하고 V2 필드를 더한다
# ==============================================================
def v2_question(record: dict) -> dict:
    shim = record | {"discrimination": record["composition_type"], "expected_result": record.get("expected_result") or RESULT_LEGACY[record["result_type"]],
                     "verification": record["fact_verification"], "generation": record["generation"]}
    question = to_question(shim)
    question.update({"composition_type": record["composition_type"], "composition_status": record["composition_status"], "result_type": record["result_type"],
                     "expected_component_map": record.get("expected_component_map") or [], "condition_map": record.get("condition_map") or [],
                     "evaluation_type": record["type"], "expected_status": record["expected_status"], "dataset_version": VERSION})
    return question


def export_question_set(records: list[dict]) -> None:
    payload = {"version": f"golden-v{VERSION}-draft", "as_of": AS_OF, "as_of_text": "2026년 12월 18일", "status": "공통 골든셋 V2 (사람 검토 전 초안)",
               "basis": "tools/golden_dataset_v2.py 가 생성", "purpose_note": "평가 유형(type)과 실제 물품 구성 유형(composition_type), 분류 결과 유형(result_type)은 독립 필드다.",
               "questions": [v2_question(r) for r in records]}
    QUESTION_SET.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ==============================================================
# 명령: plan / generate / build / verify / report
# ==============================================================
def command_plan(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    cands, data, names = new_candidates(repo)
    cache: dict = {}
    checks = {c["candidate_id"]: fact_checks(repo, data, names, c, cache) for c in cands}
    accepted = read_jsonl(NEW_ITEMS)
    todo = [c for c in cands if all(checks[c["candidate_id"]].values()) and c["candidate_id"] not in {r["candidate_id"] for r in accepted}]
    batches = sum(math.ceil(sum(c["type"] == k for c in todo) / BATCH) for k in V2_TYPES)
    print(json.dumps({"후보": {k: [c["candidate_id"] for c in cands if c["type"] == k] for k in V2_TYPES if any(c["type"] == k for c in cands)},
                      "사실검증_실패": {cid: [n for n, ok in c.items() if not ok] for cid, c in checks.items() if not all(c.values())},
                      "예상_호출": {"1회전": batches * 2, "재작성 포함 최대": batches * 2 + math.ceil(batches * 0.6) * 2}, "이미_채택": len(accepted)}, ensure_ascii=False, indent=2))


def command_generate(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    cands, data, names = new_candidates(repo)
    cache: dict = {}
    checks = {c["candidate_id"]: fact_checks(repo, data, names, c, cache) for c in cands}
    accepted = read_jsonl(NEW_ITEMS)

    if not args.execute:
        print("--execute 가 없어 유료 호출을 하지 않았습니다. plan 으로 후보와 예상 호출을 확인하세요.")
        return
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    log_dir = LOG_ROOT / f"v2_{run_id}"
    log = {"drafts": [], "reviews": [], "rejected": []}
    feedback: dict[str, str] = {}
    need = {"SINGLE": 2, "SET": 5, "COMPOSITE": 1, "COMPONENT": 1, "CONDITIONAL": 1, "WITHHOLD": 1, "GRAPH": 4}                                                       # 신규로 만들어야 하는 수
    client = OpenAI(max_retries=0, timeout=60.0)
    stopped = ""

    with UsageMeter() as meter:
        limit = CallLimit(meter, args.max_calls, args.max_cost, log_dir / "usage_ledger.jsonl")

        try:
            for round_no in (1, 2):                                                                                                                      # 2회전은 거절된 후보를 사유와 함께 다시 쓴다
                for kind, total in need.items():
                    taken = {r["candidate_id"] for r in accepted}
                    pool = [c for c in cands if c["type"] == kind and all(checks[c["candidate_id"]].values()) and c["candidate_id"] not in taken
                            and (round_no == 1 or c["candidate_id"] in feedback)]
                    have = [r for r in accepted if r["type"] == kind]
                    goal = total

                    if kind == "GRAPH":                                                                                                                  # 그래프는 관계 종류별 목표를 채운다
                        for traversal in ("same_rule", "hs_hierarchy"):
                            part = [c for c in pool if c["graph"]["traversal"] == traversal]
                            got = sum(1 for r in have if r["graph"]["traversal"] == traversal)

                            if part and got < GRAPH_GOAL[traversal]:
                                process_graph(client, limit, part, accepted, GRAPH_GOAL[traversal], traversal, feedback, log, run_id, checks)
                        continue

                    if len(have) < goal and pool:
                        process_kind(client, limit, kind, pool, accepted, goal, feedback, log, run_id, checks)
        except SystemExit as stop:
            stopped = str(stop)
        finally:
            usage = meter.since()
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "generation_log.json").write_text(json.dumps(log | {"stopped": stopped}, ensure_ascii=False, indent=1), encoding="utf-8")
            write_run(run_id, usage, args, stopped, log, limit.attempts)
    print(json.dumps({"채택_신규": len(accepted), "거절": len(log["rejected"]), "중단": stopped, "사용량": usage, "시도_횟수": limit.attempts}, ensure_ascii=False, indent=2))


def process_graph(client, limit, part, accepted, goal, traversal, feedback, log, run_id, checks) -> None:
    sub = [r for r in accepted if r["type"] == "GRAPH" and r["graph"]["traversal"] == traversal]
    pseudo = [r for r in accepted if r["type"] == "GRAPH"]
    need_total = len(pseudo) - len(sub) + goal                                                                                                           # 같은 유형 목록에서 이 관계 종류가 목표만큼 채워지는 총량
    process_kind(client, limit, "GRAPH", part, accepted, need_total, feedback, log, run_id, checks)


def write_run(run_id: str, usage: dict, args: argparse.Namespace, stopped: str, log: dict, attempts: int) -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"runs": []}
    manifest.setdefault("runs", []).append({"run_id": run_id, "mode": "generate", "created_at_utc": datetime.now(timezone.utc).isoformat(), "model": ANSWER_MODEL,
                                            "review_model": ANSWER_MODEL, "usage": usage, "attempts": attempts, "limits": {"max_calls": args.max_calls, "max_cost_usd": args.max_cost},
                                            "stopped": stopped, "rejected": [{"candidate_id": r["candidate_id"], "stage": r["stage"], "reasons": r["reasons"]} for r in log["rejected"]],
                                            "git_commit": git_commit()})
    GOLD_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ==============================================================
# V2 조립: V1 문항을 조치대로 옮기고 신규 문항을 더한다. 목표 수까지만 유지하고 나머지는 예비로 기록한다.
# ==============================================================
def command_build(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    v1 = {r["id"]: r for r in read_jsonl(V1_DATASET)}
    new = read_jsonl(NEW_ITEMS)
    cands, data, names = new_candidates(repo)
    final: list[dict] = []
    excluded: list[dict] = []

    for old_id, old in v1.items():
        action = V1_ACTIONS.get(old_id)

        if action and action[0] in ("DROP", "MOVE"):
            excluded.append({"id": old_id, "from_type": old["type"], "action": action[0], "disposition": action[1], "reason": action[2],
                             "composition_status": "UNDETERMINED_INSUFFICIENT_SOURCE" if action[1] == "HOLD" else "NOT_IN_V2", "question": old["question"],
                             "reference_answer": old["reference_answer"], "entries": old["entries"]})
            continue
        kind = action[1] if action else old["type"]
        record = adapt_v1(old, kind, action[2] if action else "V1 문항을 원문 대조 후 유지")

        if kind == "COMPONENT" and old_id in COMPONENT_MAPS:
            record["composition_type"] = "COMPONENT"                                                                                                     # 함께 제시된 서로 다른 물품·구성품을 각각 분류한 사례
        final.append(record)
    order = list(V2_TYPES)
    picked: dict[str, int] = {}

    for record in new:                                                                                                                                   # 신규 문항: 목표를 넘는 것은 예비
        kind = record["type"]
        picked[kind] = picked.get(kind, 0) + 1

        if kind == "GRAPH":
            have = sum(1 for r in final if r["type"] == "GRAPH" and r["graph"]["traversal"] == record["graph"]["traversal"])

            if have >= GRAPH_GOAL[record["graph"]["traversal"]]:
                excluded.append({"id": record["id"], "action": "RESERVE", "disposition": "RESERVE", "reason": "관계 종류 목표 초과", "question": record["question"]})
                continue
        elif sum(1 for r in final if r["type"] == kind) >= V2_TYPES[kind][1]:
            excluded.append({"id": record["id"], "action": "RESERVE", "disposition": "RESERVE", "reason": "유형 목표 초과 예비", "question": record["question"]})
            continue
        final.append(record)
    cache: dict = {}

    for record in final:                                                                                                                                 # 원문 대조·사실 재검증·그래프 관계 구분을 모든 문항에 적용
        record["source_crosscheck"] = source_crosscheck(data, record)
        checks = fact_checks(repo, data, names, record, cache)
        record["fact_verification"] = {"status": "VERIFIED" if all(checks.values()) else "FAILED", "checks": checks}

        if record["type"] == "GRAPH":
            record["graph_distinction"] = graph_distinction(data, record)
    final.sort(key=lambda r: (order.index(r["type"]), r["id"]))
    write_jsonl(DATASET, final)
    write_jsonl(EXCLUDED, excluded)
    export_question_set(final)
    write_build_manifest(final, excluded)
    counts = {k: sum(r["type"] == k for r in final) for k in order}
    print(json.dumps({"문항": len(final), "유형별": counts, "목표": {k: v[1] for k, v in V2_TYPES.items()}, "제외_보류_예비": len(excluded),
                      "사실검증_실패": [r["id"] for r in final if r["fact_verification"]["status"] != "VERIFIED"],
                      "원문대조_플래그": [r["id"] for r in final if r["source_crosscheck"]["status"] == "FLAGGED"]}, ensure_ascii=False, indent=2))


def write_build_manifest(final: list[dict], excluded: list[dict]) -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"runs": []}
    generate_runs = [r for r in manifest["runs"] if r["mode"] == "generate"]
    manifest.update({"dataset_version": VERSION, "status": "DRAFT_PENDING_HUMAN_REVIEW", "as_of": AS_OF,
                     "composition": {k: {"name": v[0], "target": v[1], "accepted": sum(r["type"] == k for r in final)} for k, v in V2_TYPES.items()},
                     "graph_composition": {t: {"target": goal, "accepted": sum(1 for r in final if r["type"] == "GRAPH" and r["graph"]["traversal"] == t)} for t, goal in GRAPH_GOAL.items()},
                     "sha256": {"dataset_v2": sha256_full(DATASET), "question_set_v2": sha256_full(QUESTION_SET), "excluded": sha256_full(EXCLUDED), "new_items": sha256_full(NEW_ITEMS),
                                "v1_dataset": sha256_full(V1_DATASET), "v1_question_set": sha256_full(V1_QUESTION_SET)},
                     "models": {"generation": ANSWER_MODEL, "independent_review": ANSWER_MODEL, "note": "검수는 생성과 같은 모델을 별도 프롬프트로 호출한 것이다"},
                     "paid_calls_v2": {"logged_calls": sum(r["usage"]["llm_calls"] for r in generate_runs), "logged_attempts": sum(r.get("attempts", 0) for r in generate_runs),
                                       "logged_cost_usd": round(sum(r["usage"]["cost_usd"] for r in generate_runs), 6)},
                     "verification_summary": {"fact_verified": sum(r["fact_verification"]["status"] == "VERIFIED" for r in final),
                                              "auto_review_passed": sum(r["auto_review"]["status"] == "PASSED" for r in final),
                                              "source_crosscheck": {s: sum(r["source_crosscheck"]["status"] == s for r in final) for s in ("PASSED", "FLAGGED", "NOT_APPLICABLE")},
                                              "human_review_done": sum(r["human_review"]["status"] == "DONE" for r in final)},
                     "excluded_count": len(excluded), "tool_sha256": sha256_full(Path(__file__)), "git_commit": git_commit()})
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_full(path: Path) -> str:
    import hashlib                                                                                                                                       # 전체 SHA-256 (파일 비교·변조 확인용)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "없음"


def command_verify(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    records = read_jsonl(DATASET)
    _, _, data, names = build_candidates(repo)
    cache: dict = {}
    failed = {}

    for record in records:
        view = record | {"type": LEGACY_KIND.get(record["type"], record["type"]),
                         "expected_codes": sorted(set(record["expected_codes"]) | set(record.get("scope_excluded_codes") or []))}
        checks = verify_candidate(repo, data, names, view, cache)

        if not all(checks.values()):
            failed[record["id"]] = [n for n, ok in checks.items() if not ok]
    print(json.dumps({"대상": len(records), "통과": len(records) - len(failed), "실패": failed}, ensure_ascii=False, indent=2))


def command_report(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    from .golden_dataset_v2_report import write_documents                                                                                                # 문서 작성은 별도 파일
    write_documents(read_jsonl(DATASET), read_jsonl(EXCLUDED), json.loads(MANIFEST.read_text(encoding="utf-8")))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    commands = {"plan": command_plan, "generate": command_generate, "build": command_build, "verify": command_verify, "report": command_report}

    for name in commands:
        sub.add_parser(name)
    generate = sub.choices["generate"]
    generate.add_argument("--execute", action="store_true", help="유료 API 를 실제로 호출 (승인된 한도 안에서만)")
    generate.add_argument("--max-calls", type=int, default=40, help="최대 LLM 호출 수 (실패·재시도 포함)")
    generate.add_argument("--max-cost", type=float, default=0.02, help="누적 추정 비용 상한 (USD)")
    args = parser.parse_args()
    repo = GoldenDatasetRepository()

    try:
        commands[args.command](repo, args)
    finally:
        repo.close()


if __name__ == "__main__":
    main()
