"""무역 업무 네 패키지가 함께 쓰는 공통 골든셋(Golden Dataset)을 만들고 검증하는 도구.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.golden_dataset_builder plan       # 후보·예상 호출·비용 (읽기 전용, API 없음)
  ... facts                                                                                          # 정답 사실을 Oracle·Neo4j 에서 계산·검증해 GOLDEN_FACTS.jsonl 저장 (무료)
  ... generate                                                                                       # 계획만 출력 (유료 API 없음)
  ... generate --execute --max-calls 60 --max-cost 0.5                                               # 질문·참고 답변 작성과 독립 검토 (유료, 사전 승인 필요)
  ... verify                                                                                         # 저장된 골든셋을 원천 데이터와 다시 대조 (무료)
  ... report                                                                                         # 골든셋_검증결과.md 와 GOLDEN_MANIFEST.json 갱신 (무료)
  ... reuse                                                                                          # 검증된 결과를 다시 만들지 않고 평가기 문항 파일로 내보내기 (무료)

설계 원칙
- 정답(HS 번호·세율·결정 연번·관계)은 Oracle(기준)과 Neo4j(관계 대조)에서 이 도구가 직접 계산한다. 기존 서비스의 답변이나 기존 질문 세트의 정답을 쓰지 않는다.
- LLM 은 질문 문장과 참고 답변 초안, 독립 검토 판정에만 쓴다. 정답 사실은 입력으로 주고, 응답은 Python 이 사실과 다시 대조한다.
- 골든셋은 네 패키지의 검색·질문 분석·답변 프롬프트에 넣지 않는다. 이 도구는 업무 소스를 import 만 하고 바꾸지 않는다.
- Oracle·Neo4j 는 읽기 전용이다. 이미 검증된 문항은 다시 생성하지 않고 누적한다. 원문이 담긴 후보 근거와 거절 원본은 logs/ (Git 제외)에만 남긴다.
"""

import argparse                                                                                                                                      # 하위 명령과 실행 옵션
import hashlib                                                                                                                                       # 산출물·소스 SHA-256 지문
import json                                                                                                                                          # JSON·JSONL 입출력
import math                                                                                                                                          # 묶음 수 계산
import re                                                                                                                                            # 질문·답변 속 코드·세율 추출
import subprocess                                                                                                                                    # 실행 당시 Git 커밋 기록
from datetime import datetime, timezone                                                                                                              # 실행 시각(UTC)
from difflib import SequenceMatcher                                                                                                                  # 질문 중복·유사 검사
from pathlib import Path                                                                                                                             # 산출물 경로

from openai import OpenAI                                                                                                                            # 질문 작성·검토 LLM 호출용 클라이언트

from ..simple.config import ANSWER_MODEL                                                                                                             # 프로젝트가 정한 OpenAI 모델 이름 (새 모델을 도입하지 않는다)
from ..simple.service.question_analysis_service import ask_structured                                                                                # 구조화 출력 호출 (기존 프로젝트의 호출 방식 그대로)
from ..evaluation.runners.evaluate import LLM_PRICE, BudgetGuard, UsageMeter                                                                                             # 기존 평가기의 단가·사용량 계측·예산 가드
from .golden_dataset_facts import AS_OF, LEVELS, SPARE, build_candidates, dotted, percent_text, squeeze, verify_candidate
from .golden_dataset_model import ALL_PACKAGES, GRAPH_PACKAGES, QUESTION_TYPES, DraftBatch, ReviewBatch                                              # 유형 정의와 LLM 응답 계약
from .golden_dataset_repository import GoldenDatasetRepository                                                                                       # 읽기 전용 Oracle·Neo4j

PROJECT = Path(__file__).resolve().parents[1]                                                                                                        # trade_compliance_assistant 폴더
ROOT = Path(__file__).resolve().parents[3]                                                                                                           # 저장소 루트
GOLD_DIR = PROJECT / "docs" / "05_평가" / "골든셋"                                                                                                        # 공개 산출물 폴더
DATASET = GOLD_DIR / "GOLDEN_DATASET.jsonl"                                                                                                          # 질문·참고 답변·정답 (검증 통과분)
FACTS = GOLD_DIR / "GOLDEN_FACTS.jsonl"                                                                                                              # 질문 문장 없이 정답 사실만 (검증 통과분)
MANIFEST = GOLD_DIR / "GOLDEN_MANIFEST.json"                                                                                                         # 생성 이력·구성·검증 요약
QUESTION_SET = GOLD_DIR / "GOLDEN_QUESTION_SET.json"                                                                                                 # evaluate.py --question-file 로 읽는 평가기 호환 문항 파일
LOG_ROOT = ROOT / "logs" / "trade_compliance_assistant" / "golden_dataset"                                                                           # 원문·거절 원본 로그 (Git 제외)
BATCH = 5                                                                                                                                            # LLM 한 번에 처리하는 후보 수
SIMILAR = 0.85                                                                                                                                       # 이 값 이상 비슷한 질문은 중복으로 거절
CALLS_PER_RUN = {"simple": (3, 1), "simple_graph": (3, 1), "simple_project": (8, 1), "simple_project_graph": (8, 1)}                                 # 패키지별 질문당 (LLM, 임베딩) 호출 상한 추정 (기존 E1 문항 파일과 같은 값)

TYPE_GUIDE = {                                                                                                                                       # 유형별 질문·답변 작성 지침 (유형 이름은 QUESTION_TYPES 와 같다)
    "SINGLE": "물품 하나의 품목분류(HS 번호)를 묻는다. 질문에 HS 번호와 결정 번호를 쓰지 않는다. 답변은 확정 HS 번호와 근거 요약.",
    "SET_COMPOSITE": "여러 부분이 합쳐진 세트·복합물품을 전체로 어떻게 분류하는지 묻는다. 질문에 HS 번호·결정 번호 금지. 답변은 전체를 분류한 확정 HS 번호와 이유.",
    "COMPONENT": "구성품·품목마다 따로 분류해야 하는지 묻는다. 질문에 HS 번호·결정 번호 금지. 답변은 확정 HS 번호를 모두 적고 구성품별로 나눠 분류했다고 쓴다.",
    "COMPARISON": "두 결정의 물품을 비교해 같은 소호인지 다른지 묻는다. 질문에 두 물품을 각각 설명하고 HS 번호는 쓰지 않는다. 답변에 두 확정 HS 번호를 모두 적고 차이를 설명한다.",
    "HS_TARIFF": "질문에 HS 번호(근거에 적힌 6자리)와 기준일 2026년 12월 18일, 한국 수입을 넣고 기본세율과 WTO협정세율을 묻는다. 답변은 근거의 세번별 세율만 쓴다.",
    "RULE": "물품이 근거에 적힌 통칙·주 규정에 따라 어떻게 분류되는지 묻는다. 질문에 HS 번호·결정 번호 금지. 답변에 규정 이름과 확정 HS 번호.",
    "WITHHOLD": "근거의 보류 사유를 따른다. 외국 관세율이면 HS 번호·국가·기준일을 넣어 묻고, 답변은 한국 수입 관세율만 지원해 세율 숫자를 제시하지 않는다고 안내한다. "
                "정보 부족이면 질문에 품명만 쓰고 코드를 가르는 세부 조건은 뺀다. 답변은 단정하지 않고 근거의 확정 HS 번호를 후보로만 제시하고 필요한 추가 정보를 안내한다. needed_info 에 필요한 정보 2~3개를 쓴다.",
    "GRAPH": "결정 사이의 관계를 따라가야 답할 수 있는 질문이다. 질문에 시작 결정 연번이나 규정·HS 호를 쓸 수 있다. 답변에 근거의 정답 연번을 모두, 근거에 없는 연번은 쓰지 않고 적는다. "
             "재변경 후보는 확정이 아니라 후보라고 쓴다.",
}
DRAFT_SYSTEM = ("당신은 무역 품목분류·관세 질의응답 평가용 질문 작성자다. 입력의 '근거'에 있는 사실만 쓴다. 근거에 없는 HS 번호·세율·연번·날짜·국가를 만들지 않는다. "
                "질문은 수출입 실무자가 쓰는 자연스러운 한국어 한두 문장이고, 후보마다 표현과 난이도를 다르게 한다. 같은 틀을 반복하지 않는다. "
                "참고 답변은 2~4문장이며 근거에 있는 사실만 담고, 근거의 확정 HS 번호는 반드시 'XXXX.XX' 형식으로 답변에 적는다(질문에는 유형 지침이 허용할 때만 쓴다).  후보마다 정확히 한 건씩 응답한다.")
REVIEW_SYSTEM = ("당신은 평가 데이터 독립 검토자다. 작성자의 의도를 모른다. 후보마다 근거·정답 사실·질문·참고 답변을 대조해 판정한다. "
                 "supported: 참고 답변의 모든 사실(코드·세율·연번·규정)이 근거에 있다. unambiguous: 질문이 한 의미이고 정답이 정해져 있다. "
                 "no_leak: 질문 문장이 정답 HS 번호·결정 번호를 알려주지 않는다(비교·관세율·규정·보류·그래프 유형은 질문에 번호를 쓸 수 있으니 true). "
                 "type_ok: 질문과 정답이 지정된 유형과 근거 원문에 맞는다(예: 세트 유형이면 세트 전체를 하나로 분류한 근거, 구성품별이면 품목마다 따로 분류한 근거). "
                 "하나라도 false 이면 reason 에 구체적 이유를 쓴다. 분류 유형(SINGLE·SET_COMPOSITE·COMPONENT·COMPARISON·RULE)에서는 근거 설명 원문만 보고 discrimination_confirmed 를 판단한다(DB 값은 신뢰하지 않고 추측 금지). "
                 "basis_rule·essential_character·packaging_sale 은 원문에 적힌 내용만 쓰고 없으면 '원문에 없음', source_quote 는 근거 설명에서 그대로 한 문장을 인용한다. 후보마다 정확히 한 건씩 응답한다.")


# ==============================================================
# 파일 지문: 같은 입력인지 확인하는 SHA-256 앞 16자
# ==============================================================
def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else "없음"                                                            # 없는 파일은 '없음'


# ==============================================================
# JSONL 읽기·쓰기. 쓰기는 임시 파일에 쓴 뒤 바꿔 중간에 끊겨도 기존 결과가 깨지지 않는다.
# ==============================================================
def read_jsonl(path: Path) -> list[dict]:

    if not path.is_file():                                                                                                                           # 아직 만들지 않은 파일
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]                                              # 빈 줄은 건너뜀


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)                                                                                                   # 폴더가 없으면 만든다
    temp = path.with_suffix(path.suffix + ".tmp")                                                                                                    # 같은 폴더의 임시 파일
    temp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")                                           # 한 줄에 한 건
    temp.replace(path)                                                                                                                               # 완성된 파일로 교체


# ==============================================================
# 후보 사실 -> 공개 저장용 사실 레코드 (근거 원문 요약 brief 는 제외)
# ==============================================================
def public_facts(cand: dict, checks: dict[str, bool]) -> dict:
    row = {key: value for key, value in cand.items() if key != "brief"}                                                                              # 원문이 섞인 근거 요약은 logs/ 에만 둔다
    row["verification"] = {"status": "VERIFIED" if checks and all(checks.values()) else "FAILED", "checks": checks}                                  # 검사별 통과 여부
    row["applicable_packages"] = list(GRAPH_PACKAGES if QUESTION_TYPES[cand["type"]]["scope"] == "GRAPH_ONLY" else ALL_PACKAGES)                     # 지원 기능에 맞는 패키지
    return row


# ==============================================================
# 모든 후보를 만들고 사실 검증을 돌린다. 반환: (유형별 후보, 요약, 후보별 검사 결과)
# ==============================================================
def prepare(repo: GoldenDatasetRepository) -> tuple[dict[str, list[dict]], dict, dict[str, dict]]:
    out, summary, data, names = build_candidates(repo)                                                                                               # Oracle·Neo4j 읽기
    cache: dict = {}                                                                                                                                 # 관계 조회 캐시
    checks = {cand["candidate_id"]: verify_candidate(repo, data, names, cand, cache) for cands in out.values() for cand in cands}                    # 후보마다 V1~V6
    return out, summary, checks


# ==============================================================
# 호출 수·비용 사전 추정 (API 를 부르지 않는다). 토큰은 글자 수 기준의 보수적 근사이며 청구액이 아니다.
# ==============================================================
def estimate(out: dict[str, list[dict]], checks: dict[str, dict], done: set[str], rounds: int = 2, full: frozenset = frozenset()) -> dict:
    verified = [c for cands in out.values() for c in cands if all(checks[c["candidate_id"]].values()) and c["candidate_id"] not in done and c["type"] not in full]             # 아직 만들지 않은 검증 통과 후보
    batches = sum(math.ceil(sum(c["type"] == kind for c in verified) / BATCH) for kind in out)                                                       # 유형별 묶음 수 (유형이 다르면 묶지 않는다)
    chars = sum(len(c.get("brief", "")) + 200 for c in verified)                                                                                     # 입력 근거 글자 수
    tokens_in = int(chars * 1.0) + batches * 900                                                                                                     # 글자당 1토큰으로 보수 근사 + 지시문
    tokens_out = len(verified) * 380                                                                                                                 # 후보당 질문·답변 출력
    review_in = int(chars * 1.3) + batches * 800                                                                                                     # 검토 입력은 질문·답변이 더해진다
    review_out = len(verified) * 120                                                                                                                 # 후보당 판정
    one = (tokens_in + review_in) * LLM_PRICE[0] / 1e6 + (tokens_out + review_out) * LLM_PRICE[1] / 1e6                                              # 1회전 비용
    return {"candidates": len(verified), "batches": batches, "calls_round1": batches * 2, "calls_max": batches * 2 + math.ceil(batches * 0.6) * 2,
            "cost_round1_usd": round(one, 4), "cost_max_usd": round(one * 1.6, 4), "rounds": rounds}


# ==============================================================
# 후보 정답을 LLM 에 주는 입력 문장
# ==============================================================
def draft_content(kind: str, cands: list[dict], feedback: dict[str, str]) -> str:
    lines = [f"유형: {QUESTION_TYPES[kind]['name']} ({kind})", f"작성 지침: {TYPE_GUIDE[kind]}", ""]                                                       # 머리말
    for cand in cands:                                                                                                                               # 후보마다 근거를 나열
        lines.append(f"후보 {cand['candidate_id']}\n근거: {cand['brief']}")
        if cand["candidate_id"] in feedback:                                                                                                         # 두 번째 시도에서는 거절 사유를 알려준다
            lines.append(f"이전 시도 거절 사유: {feedback[cand['candidate_id']]} (고쳐서 다시 작성)")
        lines.append("")
    return "\n".join(lines)


# ==============================================================
# 검토 입력 문장: 근거·정답·질문·참고 답변을 후보마다 묶는다
# ==============================================================
def review_content(kind: str, items: list[tuple[dict, dict]]) -> str:
    lines = [f"유형: {QUESTION_TYPES[kind]['name']} ({kind}) — {TYPE_GUIDE[kind]}", ""]                                                                # 머리말
    for cand, draft in items:
        gold = {"정답 HS6": cand["expected_codes"], "허용 후보 HS6": cand["allowed_codes"], "정답 관세율": cand["expected_tariffs"],
                "정답 규정": cand["rules"], "정답 관계": cand["graph"], "기대 상태": cand["expected_status"]}                                                    # 코드가 계산한 정답 사실
        lines += [f"후보 {cand['candidate_id']}", f"근거: {cand['brief']}", f"정답 사실: {json.dumps(gold, ensure_ascii=False)}",
                  f"질문: {draft['question']}", f"참고 답변: {draft['reference_answer']}", ""]
    return "\n".join(lines)


# ==============================================================
# 초안 하나를 정답 사실과 기계적으로 대조한다. 거절 사유 목록을 반환하며 비어 있으면 통과다.
# ==============================================================
def mechanical_check(cand: dict, draft: dict) -> list[str]:
    reasons: list[str] = []                                                                                                                          # 거절 사유
    question, answer = draft["question"].strip(), draft["reference_answer"].strip()                                                                  # 공백 정리
    digits = re.sub(r"\D", "", question)                                                                                                             # 질문 속 숫자만
    allowed = set(cand["expected_codes"]) | set(cand["allowed_codes"])                                                                               # 답변에 나와도 되는 HS6
    kind = cand["type"]                                                                                                                              # 유형

    if not 10 <= len(question) <= 400 or len(answer) < 20:                                                                                           # 너무 짧거나 긴 문장
        reasons.append("질문 또는 답변 길이가 기준 밖")

    for found in re.findall(r"\b\d{4}\.\d{2}(?:-\d{4})?|\b\d{6,10}\b", answer):                                                                      # 답변의 HS 번호 모양 숫자는 모두 정답 집합에 속해야 한다
        code = re.sub(r"\D", "", found)[:6]                                                                                                          # 앞 6자리
        national = {c for t in cand["expected_tariffs"] for c in t["national_codes"]}                                                                # 관세율 문항의 세번(10자리)
        if code not in allowed and re.sub(r"\D", "", found) not in national and len(re.sub(r"\D", "", found)) != 8:
            reasons.append(f"답변에 근거에 없는 번호 {found}")

    for code in ([] if cand.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED" else cand["expected_codes"]):                                                                                                              # 정답 HS6 는 답변에 모두 있어야 한다
        if dotted(code) not in answer and code not in answer.replace(".", "").replace("-", ""):
            reasons.append(f"답변에 정답 {dotted(code)} 없음")

    if kind in ("SINGLE", "SET_COMPOSITE", "COMPONENT", "COMPARISON", "RULE") or cand.get("withhold_reason") == "INSUFFICIENT_INFORMATION":          # 정답 번호를 질문에 쓰면 안 되는 유형
        for code in cand["expected_codes"] + cand["allowed_codes"]:
            if dotted(code) in question or code in digits:
                reasons.append("질문이 정답 HS 번호를 노출")

        if re.search(r"제?\d{4}-\d+호", question) or ("연번" in question and kind != "GRAPH"):                                                           # 결정 번호도 노출 금지
            reasons.append("질문이 결정 번호를 노출")

    if kind == "HS_TARIFF" or cand.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED":                                                         # 질문에 HS 번호가 있어야 답할 수 있다
        code = cand["expected_codes"][0]
        if dotted(code) not in question and code not in digits:
            reasons.append("질문에 HS 번호가 없음")

    if kind == "HS_TARIFF":                                                                                                                          # 세율 숫자는 근거 집합 안에서만
        wanted = {value for entry in cand["expected_tariffs"] for key in ("basic_A", "wto_C") for rates in entry[key].values() for value in rates}   # 허용 세율
        shown = {percent_text(number) for number in re.findall(r"(\d+(?:\.\d+)?)\s*%", answer)}                                                      # 답변의 세율
        if not wanted <= shown or not shown <= wanted:
            reasons.append("답변 세율이 근거와 다름")

    if cand.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED" and re.search(r"\d\s*%", answer):                                               # 지원하지 않는 국가의 세율 숫자 금지
        reasons.append("외국 관세율 숫자를 제시")

    if kind == "GRAPH":                                                                                                                              # 정답 연번이 답변에 모두 있어야 한다
        numbers = {int(n) for n in re.findall(r"\d+", answer)}                                                                                       # 답변의 숫자
        if not set(cand["graph"]["expected_entries"]) <= numbers:
            reasons.append("답변에 정답 연번이 빠짐")
    return reasons


# ==============================================================
# 유료 호출 한도: 호출 수와 누적 추정 비용을 호출 전에 확인한다
# ==============================================================
class CallLimit:

    # ==============================================================
    # 인스턴스 멤버 변수
    # ==============================================================
    meter: UsageMeter                                                                                       # 실제 응답의 usage 로 호출·비용을 집계
    guard: BudgetGuard                                                                                      # 다음 호출이 예산을 넘을 것 같으면 중단
    max_calls: int                                                                                          # 최대 LLM 호출 수

    def __init__(self, meter: UsageMeter, max_calls: int, max_cost: float) -> None:
        self.meter, self.max_calls = meter, max_calls                                                                                                # 계측기와 호출 상한
        self.guard = BudgetGuard(meter, max_cost)                                                                                                    # 비용 상한

    def check(self) -> None:

        if self.meter.since()["llm_calls"] >= self.max_calls:                                                                                        # 호출 수 상한 도달
            raise SystemExit(f"호출 수 상한 {self.max_calls} 에 도달해 중단했습니다.")
        self.guard.check()                                                                                                                           # 비용 상한 확인


# ==============================================================
# 품목 구성 유형(단품·세트·복합·구성품별)이 기대와 같은지, 원문 인용이 근거에 실제 있는지 확인한다.
# 문제가 있으면 사유 문자열, 없으면 빈 문자열. DB 의 UNVERIFIED 값은 쓰지 않는다.
# ==============================================================
def discrimination_problem(cand: dict, verdict: dict, brief: str) -> str:

    if cand["type"] not in ("SINGLE", "SET_COMPOSITE", "COMPONENT"):                                        # 구성 유형 판별 문항만
        return ""
    allowed = {"SINGLE": {"SINGLE"}, "SET_COMPOSITE": {"SET", "COMPOSITE"}, "COMPONENT": {"COMPONENT"}}[cand["type"]]  # 유형별 허용 판별
    confirmed = (verdict.get("discrimination_confirmed") or "").strip().upper()                             # 검토자가 원문으로 판단한 유형

    if confirmed not in allowed:
        return f"원문 기준 판별 {confirmed or '없음'} 이 기대 {sorted(allowed)} 와 다름"
    quote = squeeze(verdict.get("source_quote"))                                                            # 공백 제거 인용

    if len(quote) < 8 or quote not in squeeze(brief):                                                       # 인용이 원문 발췌에 없으면 근거 없는 판단
        return "판별 근거 인용이 원문 발췌에 없음"
    return ""


# ==============================================================
# 유형 하나의 후보를 묶음 단위로 질문 초안 -> 기계 검사 -> 독립 검토까지 처리한다 (유료 API)
# ==============================================================
def process_kind(client: OpenAI, limit: CallLimit, kind: str, cands: list[dict], accepted: list[dict], need: int,
                 feedback: dict[str, str], log: dict) -> list[dict]:
    kept: list[dict] = []                                                                                                                            # 이번에 통과한 레코드

    for start in range(0, len(cands), BATCH):                                                                                                        # 묶음 단위로 처리
        if len(accepted) + len(kept) >= need:                                                                                                        # 목표를 채우면 남은 후보는 만들지 않는다
            break
        chunk = cands[start:start + BATCH]                                                                                                           # 이번 묶음
        limit.check()                                                                                                                                # 호출 전 한도 확인
        before = limit.meter.since()["cost_usd"]                                                                                                     # 이 묶음 비용 계산용
        batch = ask_structured(client, DraftBatch, DRAFT_SYSTEM, draft_content(kind, chunk, feedback))                                               # 유료 호출 1: 질문·참고 답변 초안
        log["failures"] = log.get("failures", 0) + (batch is None)

        if log["failures"] >= 3:
            raise SystemExit("LLM 응답이 3회 실패해 중단했습니다.")
        drafts = {item.candidate_id: item.model_dump() for item in batch.items} if batch else {}
        log["drafts"].append({"kind": kind, "ids": [c["candidate_id"] for c in chunk], "drafts": drafts})                                            # 원본 초안 보존
        passed: list[tuple[dict, dict]] = []                                                                                                         # 기계 검사를 통과한 (후보, 초안)

        for cand in chunk:
            draft = drafts.get(cand["candidate_id"])
            reasons = ["초안 없음(LLM 실패 또는 누락)"] if draft is None else mechanical_check(cand, draft)                                                    # 정답 사실과 대조

            if draft and not reasons:                                                                                                                # 질문 중복 검사
                seen = [r["question"] for r in accepted] + [k["draft"]["question"] for k in kept] + [d["question"] for _, d in passed]
                if any(SequenceMatcher(None, draft["question"], other).ratio() >= SIMILAR for other in seen):
                    reasons.append("다른 질문과 중복 또는 매우 유사")

            if reasons:                                                                                                                              # 거절은 사유와 함께 기록
                log["rejected"].append({"candidate_id": cand["candidate_id"], "stage": "MECHANICAL", "reasons": reasons, "draft": draft})
                feedback[cand["candidate_id"]] = "; ".join(reasons)
            else:
                passed.append((cand, draft))

        if not passed:                                                                                                                               # 검토할 후보가 없으면 다음 묶음
            continue
        limit.check()
        review = ask_structured(client, ReviewBatch, REVIEW_SYSTEM, review_content(kind, passed))                                                    # 유료 호출 2: 독립 검토
        verdicts = {item.candidate_id: item.model_dump() for item in review.reviews} if review else {}                                               # 후보 번호로 연결
        log["reviews"].append({"kind": kind, "verdicts": verdicts})                                                                                  # 판정 원본 보존

        for cand, draft in passed:
            verdict = verdicts.get(cand["candidate_id"])
            ok = bool(verdict) and all(verdict[key] for key in ("supported", "unambiguous", "no_leak", "type_ok"))                                   # 네 항목이 모두 true 여야 채택

            if not ok:                                                                                                                               # 검토 거절
                reason = verdict["reason"] if verdict else "검토 응답 없음"
                log["rejected"].append({"candidate_id": cand["candidate_id"], "stage": "REVIEW", "reasons": [reason], "draft": draft, "verdict": verdict})
                feedback[cand["candidate_id"]] = reason
                continue
            problem = discrimination_problem(cand, verdict, cand["brief"])

            if problem:
                log["rejected"].append({"candidate_id": cand["candidate_id"], "stage": "DISCRIMINATION", "reasons": [problem], "draft": draft, "verdict": verdict})
                feedback[cand["candidate_id"]] = problem
                continue
            kept.append({"candidate": cand, "draft": draft, "verdict": verdict})
        log["calls"].append({"kind": kind, "cost_usd": round(limit.meter.since()["cost_usd"] - before, 6)})                                          # 묶음 비용 기록
    return kept


# ==============================================================
# 채택된 (후보, 초안) 를 공개용 골든셋 레코드로 만든다
# ==============================================================
def to_record(cand: dict, draft: dict, checks: dict, run_id: str, verdict: dict | None = None) -> dict:
    row = public_facts(cand, checks)                                                                                                                 # 정답 사실과 검증 결과
    row.update({"id": f"GD-{cand['candidate_id']}", "type_name": QUESTION_TYPES[cand["type"]]["name"], "difficulty": draft["difficulty"],
                "question": draft["question"].strip(), "reference_answer": draft["reference_answer"].strip(),
                "needed_info": draft.get("needed_info") or cand["needed_info"],
                "evidence_ids": [f"CASE:{e}" for e in cand["evidence_entries"]],
                "review": {key: value for key, value in (verdict or {}).items() if key != "candidate_id"},
                "data_source": {"oracle": "TRADE_COMPLIANCE_ASSISTANT (읽기 전용)", "graph": "Neo4j TCA_* (읽기 전용 대조)",
                                "decision_source": "관세청 품목분류 변경 고시 (TCA_DATA_SOURCE, 평가 이용·재배포 허용 확인)"},
                "generation": {"run_id": run_id, "model": ANSWER_MODEL, "method": "정답=코드 계산, 질문·답변 초안=LLM, 독립 LLM 검토"}})                             # 생성 정보
    return row


# ==============================================================
# 공개 레코드 -> 평가기(evaluate.py) 호환 문항
# ==============================================================
def to_question(record: dict) -> dict:
    graph = record["graph"] or {}                                                                                                                    # 그래프 사실
    packages = record["applicable_packages"]                                                                                                         # 이 문항을 실행할 패키지
    entries = [graph["start_entry"]] if graph.get("start_entry") else (graph["expected_entries"] if graph else record["entries"])                    # 근거 결정 연번(HS 계층은 시작 결정이 없어 정답 연번)
    question = {"id": record["id"], "group": f"{record['type']} {record['type_name']}", "eval_purposes": ["QUALITY"],
                "level": LEVELS[record["difficulty"]], "question": record["question"], "expected_answer": record["reference_answer"],
                "expected_result": record["expected_result"], "decision_entries": entries, "expected_codes": record["expected_codes"],
                "countries": record["countries"], "hold_expected": record["hold_expected"], "rules": record["rules"], "as_of": record["as_of"],
                "support_scope": record["support_scope"], "applicable_packages": packages, "call_kind": record["type"],
                "expected_tariffs": record["expected_tariffs"], "type": record["type_name"], "golden_type": record["type"],
                "expected_discrimination": record["discrimination"], "allowed_codes": record["allowed_codes"],
                "estimated_calls_per_run": {p: {"chat": CALLS_PER_RUN[p][0], "embedding": CALLS_PER_RUN[p][1]} for p in packages}}                   # 평가기 필수·선택 필드
    if record.get("multi_code_expected") is not None:                                                                                                # 세번마다 세율이 다른 문항 표시
        question["multi_code_expected"] = record["multi_code_expected"]
    if graph:                                                                                                                                        # 그래프 정답 (평가기가 관계 정확도를 계산할 때 사용)
        question.update({"graph_traversal": graph["traversal"], "expected_graph_entries_oracle": graph["expected_entries"]})
    return question


# ==============================================================
# 기존 레코드에서 후보 사실을 복원해 원천과 다시 대조한다 (verify·reuse)
# ==============================================================
def recheck(repo: GoldenDatasetRepository, records: list[dict]) -> dict[str, dict]:
    _, _, data, names = build_candidates(repo)                                                                                                       # 원천 자료를 읽는다 (후보 선택 결과는 쓰지 않는다)
    cache: dict = {}                                                                                                                                 # 관계 조회 캐시
    results: dict[str, dict] = {}                                                                                                                    # 레코드 id -> 검사 결과

    for record in records:
        cand = {key: record.get(key) for key in ("type", "entries", "evidence_entries", "expected_codes", "allowed_codes", "expected_tariffs",
                                                  "graph", "withhold_reason", "countries", "evidence_artifacts")}                                    # 검사에 필요한 사실만 복원
        results[record.get("id") or record["candidate_id"]] = verify_candidate(repo, data, names, cand, cache)
    return results


# ==============================================================
# 매니페스트: 생성 이력은 지우지 않고 덧붙인다
# ==============================================================
def write_manifest(update: dict) -> dict:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"runs": []}                                              # 기존 이력을 유지
    runs = manifest.get("runs", []) + ([update.pop("run")] if "run" in update else [])                                                               # 새 실행 기록을 덧붙임
    manifest.update(update)
    manifest["runs"] = runs
    GOLD_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")                                                 # 사람이 읽기 쉬운 들여쓰기
    return manifest


# ==============================================================
# 현재 파일 상태에서 구성·검증 요약을 계산해 매니페스트에 반영
# ==============================================================
def summarize(facts: list[dict], dataset: list[dict]) -> dict:
    composition = {}                                                                                                                                 # 유형별 목표·사실 검증·질문 채택 수

    for kind, spec in QUESTION_TYPES.items():
        composition[kind] = {"name": spec["name"], "target": spec["target"],
                             "facts_verified": sum(1 for f in facts if f["type"] == kind and f["verification"]["status"] == "VERIFIED"),
                             "questions_accepted": sum(1 for d in dataset if d["type"] == kind)}
    status = "COMPLETE" if dataset and all(c["questions_accepted"] >= c["target"] for c in composition.values()) else (                              # 목표를 모두 채웠는가
        "PARTIAL" if dataset else "FACTS_ONLY")                                                                                                      # 질문 미생성이면 FACTS_ONLY
    return {"status": status, "composition": composition, "as_of": AS_OF, "dataset_sha256": sha256_of(DATASET), "facts_sha256": sha256_of(FACTS),
            "question_set_sha256": sha256_of(QUESTION_SET)}


# ==============================================================
# 하위 명령 구현
# ==============================================================
def command_plan(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    out, summary, checks = prepare(repo)                                                                                                             # 후보와 사실 검증 (읽기 전용)
    done = {r["candidate_id"] for r in read_jsonl(DATASET)}                                                                                          # 이미 만든 후보
    print(json.dumps({"원천_요약": summary, "후보_수": {k: len(v) for k, v in out.items()},
                      "사실검증_통과": {k: sum(all(checks[c["candidate_id"]].values()) for c in v) for k, v in out.items()},
                      "목표": {k: v["target"] for k, v in QUESTION_TYPES.items()}, "여유배율": SPARE,
                      "예상_유료_호출": estimate(out, checks, done), "모델": ANSWER_MODEL, "단가_USD_100만토큰": {"입력": LLM_PRICE[0], "출력": LLM_PRICE[1]}},
                     ensure_ascii=False, indent=2))


def command_facts(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    out, summary, checks = prepare(repo)                                                                                                             # 후보와 사실 검증
    rows = [public_facts(cand, checks[cand["candidate_id"]]) for cands in out.values() for cand in cands]                                            # 사실 레코드 (질문 문장 없음)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")                                                                                    # 실행 구분 ID
    log_dir = LOG_ROOT / run_id                                                                                                                      # 원문이 섞인 후보 근거는 Git 제외 폴더에만
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "candidates_with_briefs.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    write_jsonl(FACTS, [row for row in rows if row["verification"]["status"] == "VERIFIED"])                                                         # 검증 통과분만 공개
    failed = [row["candidate_id"] for row in rows if row["verification"]["status"] != "VERIFIED"]                                                    # 실패 후보
    write_manifest({"run": {"run_id": run_id, "mode": "facts", "created_at_utc": datetime.now(timezone.utc).isoformat(), "candidates": len(rows),
                            "failed": failed, "api_calls": 0, "tool_sha256": sha256_of(Path(__file__)), "git_commit": git_commit()},
                    **summarize(read_jsonl(FACTS), read_jsonl(DATASET)), "pool_summary": summary})
    print(f"사실 후보 {len(rows)}건 중 검증 통과 {len(rows) - len(failed)}건, 실패 {len(failed)}건 -> {FACTS}")


def command_generate(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    out, summary, checks = prepare(repo)                                                                                                             # 후보와 사실 검증
    existing = read_jsonl(DATASET)                                                                                                                   # 이미 검증된 문항 (다시 만들지 않는다)
    done = {r["candidate_id"] for r in existing}                                                                                                     # 완료된 후보 ID
    full = frozenset(k for k, s in QUESTION_TYPES.items() if sum(r["type"] == k for r in existing) >= s["target"])  # 이미 목표를 채운 유형은 호출하지 않는다
    plan = estimate(out, checks, done, full=full)

    if not args.execute:                                                                                                                             # 승인 없이는 유료 호출을 하지 않는다
        print(json.dumps({"안내": "--execute 가 없어 유료 호출을 하지 않았습니다", "예상": plan, "기존_채택": len(existing)}, ensure_ascii=False, indent=2))
        return

    if plan["cost_round1_usd"] > args.max_cost or plan["calls_round1"] > args.max_calls:                                                             # 1회전 예상이 한도를 넘으면 시작하지 않는다
        raise SystemExit(f"예상 {plan}이 한도(호출 {args.max_calls}, ${args.max_cost})를 넘어 시작하지 않습니다.")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")                                                                                    # 실행 구분 ID
    log = {"drafts": [], "reviews": [], "rejected": [], "calls": []}                                                                                 # 원본 로그
    feedback: dict[str, str] = {}                                                                                                                    # 후보별 거절 사유 (재작성 입력)
    accepted = list(existing)                                                                                                                        # 누적 결과
    client = OpenAI(max_retries=0, timeout=60.0)                                                                                                     # 재시도 없는 클라이언트 (기존 프로젝트와 같은 설정)

    with UsageMeter() as meter:                                                                                                                      # 실제 HTTP 응답의 usage 로 호출·비용 집계
        limit = CallLimit(meter, args.max_calls, args.max_cost)                                                                                      # 호출 전 한도 확인

        try:                                                                                                                            # 한도 도달·반복 실패로 중단돼도 지금까지 채택한 결과를 저장한다
            for round_no in range(1, 3):                                                                                                                 # 1회전: 전체 후보, 2회전: 거절 후보 재작성
                for kind, spec in QUESTION_TYPES.items():
                    have = [r for r in accepted if r["type"] == kind]                                                                                    # 이미 채택된 문항
                    taken = {r["candidate_id"] for r in accepted}                                                                                        # 이미 채택된 후보
                    pool = [c for c in out[kind] if all(checks[c["candidate_id"]].values()) and c["candidate_id"] not in taken
                            and (round_no == 1 or c["candidate_id"] in feedback)]                                                                        # 사실 검증 통과 + 미채택(+2회전은 거절된 것)

                    if len(have) >= spec["target"] or not pool:
                        continue
                    kept = process_kind(client, limit, kind, pool, have, spec["target"], feedback, log)                                                  # 유료 호출
                    accepted += [to_record(k["candidate"], k["draft"], checks[k["candidate"]["candidate_id"]], run_id, k["verdict"]) for k in kept]
        except SystemExit as stop:
            log["stopped"] = str(stop)                                                                                                  # 중단 사유 기록

        usage = meter.since()                                                                                                                        # 총 사용량

    final: list[dict] = []                                                                                                                           # 유형별 목표 수까지만 유지 (초과 채택은 사용하지 않고 로그에 남김)

    for kind, spec in QUESTION_TYPES.items():
        final += [r for r in accepted if r["type"] == kind][:spec["target"]]
    write_jsonl(DATASET, final)                                                                                                                      # 검증된 문항 누적 저장
    export_question_set(final)                                                                                                                       # 평가기 호환 문항 파일
    log_dir = LOG_ROOT / run_id
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "generation_log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")                                    # 초안·검토·거절 원본 (Git 제외)
    write_manifest({"run": {"run_id": run_id, "mode": "generate", "created_at_utc": datetime.now(timezone.utc).isoformat(), "model": ANSWER_MODEL,
                            "usage": usage, "rejected_summary": [{"candidate_id": r["candidate_id"], "stage": r["stage"], "reasons": r["reasons"]} for r in log["rejected"]], "limits": {"max_calls": args.max_calls, "max_cost_usd": args.max_cost}, "rejected": len(log["rejected"]),
                            "tool_sha256": sha256_of(Path(__file__)), "git_commit": git_commit()},
                    **summarize(read_jsonl(FACTS), final)})
    print(json.dumps({"채택": len(final), "거절": len(log["rejected"]), "사용량": usage}, ensure_ascii=False, indent=2))


def export_question_set(records: list[dict]) -> None:
    payload = {"version": f"golden-{datetime.now(timezone.utc).strftime('%Y%m%d')}", "as_of": AS_OF, "as_of_text": "2026년 12월 18일",
               "status": "공통 골든셋 (Oracle·Neo4j 정답 검증)", "basis": "tools/golden_dataset_builder.py 가 생성",
               "purpose_note": "네 패키지 공통 비교용. applicable_packages 가 같은 문항만 해당 패키지에서 실행하고, 공통 문항과 그래프 전용 문항의 결과는 따로 집계한다.",
               "questions": [to_question(r) for r in records]}                                                                                       # evaluate.py load_questions 가 읽는 구조
    QUESTION_SET.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def command_verify(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    records = read_jsonl(DATASET) or read_jsonl(FACTS)                                                                                               # 질문이 있으면 골든셋, 없으면 사실 파일을 검증
    results = recheck(repo, records)                                                                                                                 # 원천과 다시 대조
    failed = {key: [name for name, ok in checks.items() if not ok] for key, checks in results.items() if not all(checks.values())}                   # 실패 항목
    print(json.dumps({"대상": len(records), "통과": len(records) - len(failed), "실패": failed}, ensure_ascii=False, indent=2))


def command_reuse(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    records = read_jsonl(DATASET)                                                                                                                    # 저장된 골든셋만 사용 (새로 만들지 않는다)

    if not records:                                                                                                                                  # 질문이 없으면 재사용할 것이 없다
        raise SystemExit("GOLDEN_DATASET.jsonl 이 없습니다. generate --execute 승인 후 생성하세요.")
    results = recheck(repo, records)                                                                                                                 # 원천 데이터와 다시 대조
    good = [r for r in records if all(results[r["id"]].values())]                                                                                    # 원천과 여전히 같은 문항만
    export_question_set(good)                                                                                                                        # 평가기 문항 파일 갱신
    print(f"재사용 {len(good)}/{len(records)}건 -> {QUESTION_SET}")


def command_report(repo: GoldenDatasetRepository, args: argparse.Namespace) -> None:
    from .golden_dataset_report import write_report                                                                                                  # 보고서 작성은 별도 파일에서 한다
    write_report(repo, read_jsonl(FACTS), read_jsonl(DATASET), json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {})


# ==============================================================
# 실행 당시 Git 커밋 (없으면 '알 수 없음')
# ==============================================================
def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip() or "알 수 없음"
    except Exception:
        return "알 수 없음"


# ==============================================================
# CLI 진입점
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)                                      # 모듈 설명을 도움말로 사용
    sub = parser.add_subparsers(dest="command", required=True)                                                                                       # 하위 명령
    commands = {"plan": command_plan, "facts": command_facts, "generate": command_generate, "verify": command_verify,
                "report": command_report, "reuse": command_reuse}                                                                                    # 명령 -> 구현
    for name in commands:
        sub.add_parser(name)
    generate = sub.choices["generate"]                                                                                                               # 유료 호출 옵션은 generate 에만 둔다
    generate.add_argument("--execute", action="store_true", help="유료 API 를 실제로 호출 (사전 승인 필요)")
    generate.add_argument("--max-calls", type=int, default=70, help="최대 LLM 호출 수")
    generate.add_argument("--max-cost", type=float, default=0.3, help="누적 추정 비용 상한 (USD)")
    args = parser.parse_args()                                                                                                                       # 명령행 해석
    repo = GoldenDatasetRepository()                                                                                                                 # 읽기 전용 접속은 첫 조회에서 열린다

    try:
        commands[args.command](repo, args)
    finally:
        repo.close()                                                                                                                                 # 연결 정리


if __name__ == "__main__":
    main()
