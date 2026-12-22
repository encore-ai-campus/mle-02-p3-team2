"""종류별 질문 세트 빌더 (단답형·연속형 대화·사례 없는 호·류 갈림·개념·분류+관세율·실사용 대화).

사람이 쓴 질문 초안(KIND_QUESTION_SEED.json)에 정답·근거를 붙여 평가용·화면용 파일을 만든다.
정답 HS 번호·결정 연번·근거 위치·규정 원문은 모두 Oracle 스냅샷 CSV(2026-12-21 추출)에서 계산하고, 관세율은 골든셋 V2 의 값을 그대로 옮긴다.
DB·LLM·유료 API 를 부르지 않는다. 기존 골든셋 V1·V2 파일은 읽기만 한다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.tools.kind_question_set build   # 검증 후 산출물 저장
  uv run python -m trade_compliance_assistant.tools.kind_question_set check   # 저장된 산출물이 스냅샷·초안과 맞는지 다시 계산해 비교 (파일 안 바꿈)

검증(하나라도 어기면 저장하지 않고 오류 목록을 낸다):
  S1 스냅샷 CSV 의 행 수·컬럼이 manifest.json 과 같다            S5 질문·자동 답의 grounding 문구가 원문에 있다 (공백 무시)
  S2 결정사례는 ACTIVE 만 쓴다 (DELETED·REPLACED 는 정답 원천 제외)  S6 사례 없는 호는 결정 품목(확정·이전) 어디에도 없다
  S3 확정 품목 HS6 가 HSK 2026 현행 6자리 표에 있고 NOT_FOUND 가 아니다  S7 개념 질문의 요점이 규정 원문에 있다
  S4 근거·규정 원천 파일의 데이터 사용 판정이 USE·CONDITIONAL 이다    S8 관세율 문항의 HS6 가 골든셋 V2 관세율 문항과 같다
"""

import argparse                                                                                                                               # build·check 하위 명령
import csv                                                                                                                                    # 스냅샷 CSV 읽기 (UTF-8 BOM)
import hashlib                                                                                                                                # 스냅샷 무결성·산출물 해시
import json                                                                                                                                   # 초안·산출물 JSON 입출력
import re                                                                                                                                     # 공백 정리와 원문 구간 찾기
import sys                                                                                                                                    # check 실패 시 종료 코드
from collections import defaultdict                                                                                                           # 결정별 품목·근거 묶기
from pathlib import Path                                                                                                                      # 저장소 안 경로 계산

ROOT = Path(__file__).resolve().parents[3]                                                                                                    # 저장소 루트
PACKAGE_ROOT = Path(__file__).resolve().parents[1]                                                                                            # trade_compliance_assistant 폴더
SNAPSHOT = ROOT / "database" / "oracle" / "trade_compliance_assistant" / "question_set_export" / "data" / "20261221"                          # 질문 세트 원천 스냅샷 (읽기만)
KIND_DIR = PACKAGE_ROOT / "docs" / "05_평가" / "종류별_질문세트"                                                                                       # 초안과 산출물 폴더
SEED = KIND_DIR / "KIND_QUESTION_SEED.json"                                                                                                   # 사람이 쓴 질문 초안 (정답 없음)
QUESTION_SET = KIND_DIR / "KIND_QUESTION_SET.json"                                                                                            # 평가기 호환 한 차례 문항 (evaluate.py --question-file)
SCENARIOS = KIND_DIR / "KIND_SCENARIOS.json"                                                                                                  # 여러 차례 대화 시나리오 (자동 답·차례별 기대)
MANIFEST = KIND_DIR / "KIND_MANIFEST.json"                                                                                                    # 구성·처리 방침 건수·해시
REVIEW = KIND_DIR / "종류별_질문세트_검토표.md"                                                                                                         # 사람이 원문과 대조하는 표 (자동 작성)
SCREEN = PACKAGE_ROOT / "docs" / "SCREEN_QUESTION_KINDS.json"                                                                                 # 네 패키지 화면이 읽는 종류별 예시 질문
V2_QUESTION_SET = PACKAGE_ROOT / "docs" / "05_평가" / "골든셋" / "GOLDEN_QUESTION_SET_V2.json"                                                     # 관세율 정답 출처 (읽기만)
AS_OF = "20261221"                                                                                                                            # 스냅샷 추출일 (결정·규정·HS 코드 기준일)
TARIFF_AS_OF = "20261218"                                                                                                                     # 골든셋 V2 관세율 기준일
ALL_PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]                                                           # 모든 문항이 적용되는 네 패키지
DECISION_ARTIFACT = "20261211_000017"                                                                                                         # 품목분류 변경고시 원천 파일
RULE_ARTIFACT = "20261211_000018"                                                                                                             # 관세율표 해석 통칙·주 원천 파일
HS_ARTIFACTS = ("20261211_000001", "20261211_000002")                                                                                         # HS·HSK 코드표 원천 파일
CALLS = {"CLASSIFY": {"simple": {"chat": 3, "embedding": 1}, "simple_graph": {"chat": 3, "embedding": 1},
                      "simple_project": {"chat": 8, "embedding": 1}, "simple_project_graph": {"chat": 8, "embedding": 1}},
         "RULE": {"simple": {"chat": 3, "embedding": 1}, "simple_graph": {"chat": 3, "embedding": 1},
                  "simple_project": {"chat": 8, "embedding": 1}, "simple_project_graph": {"chat": 8, "embedding": 1}}}                        # 문항당 예상 호출 수 (골든셋 V2 SINGLE·RULE 과 같은 값)
SINGLE_TURN_KINDS = ("SINGLE_SHOT", "NO_CASE_HEADING", "CHAPTER_SPLIT", "CONCEPT", "TARIFF")                                                  # 평가기 한 차례 문항 파일에 넣는 종류
SCENARIO_KINDS = ("CONVERSATION", "DIALOGUE")                                                                                                 # 여러 차례 시나리오 파일에 넣는 종류


# ==============================================================
# 줄바꿈·공백을 모두 지운 문자열 (PDF 추출 본문은 단어 사이 공백이 들쭉날쭉해 포함 검사에 쓴다)
# ==============================================================
def squeeze(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")                                                                                                     # 모든 공백 제거


# ==============================================================
# HS6 숫자 6자리를 'XXXX.XX' 표기로 바꾼다
# ==============================================================
def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:6]}"                                                                                                            # 4자리 호와 2자리 소호


# ==============================================================
# 바이트 내용의 SHA-256 (스냅샷 무결성과 산출물 기록용)
# ==============================================================
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()                                                                                                   # 16진수 해시 문자열


# ==============================================================
# 파일의 SHA-256: 줄바꿈을 LF 로 맞춘 뒤 계산 (Windows·Linux 체크아웃에서 같은 값)
# ==============================================================
def stable_sha(path: Path) -> str:
    return sha256_bytes(path.read_bytes().replace(b"\r\n", b"\n"))                                                                            # CRLF 를 LF 로 바꿔 해시


# ==============================================================
# 공백을 무시하고 찾은 원문 구간을 원래 모양(공백 포함)으로 돌려준다. 없으면 빈 문자열
# ==============================================================
def original_span(body: str, key: str) -> str:
    pattern = r"\s*".join(re.escape(char) for char in squeeze(key))                                                                           # 글자 사이에 공백이 있어도 맞게
    found = re.search(pattern, body)                                                                                                          # 원문에서 첫 위치
    return " ".join(found.group(0).split()) if found else ""                                                                                  # 줄바꿈을 한 칸 공백으로 정리


# ==============================================================
# 스냅샷 CSV 묶음: 결정·품목·근거·HS 코드·규정 단위·데이터 사용 판정을 메모리에 읽어 둔다
# ==============================================================
class Snapshot:
    """2026-12-21 Oracle 스냅샷 CSV 를 읽고 결정 연번·HS 코드·규정 위치로 찾게 한다."""

    # ==============================================================
    # 멤버 변수 (값은 __init__ 에서 할당)
    # ==============================================================
    folder: Path                                                                                                                              # 스냅샷 폴더
    errors: list[str]                                                                                                                         # S1 무결성 검사 오류
    hash_matches: dict[str, bool]                                                                                                             # 파일별 스냅샷 해시 일치 여부 (줄바꿈 변환 때문에 참고만)
    decisions: dict[int, dict[str, str]]                                                                                                      # 결정 연번 -> 결정 행
    items: dict[str, list[dict[str, str]]]                                                                                                    # 결정 ID -> 결정 품목 행 목록
    evidence: dict[str, list[dict[str, str]]]                                                                                                 # 결정 ID -> 근거 위치 행 목록
    hsk: dict[str, str]                                                                                                                       # HSK 2026 현행 코드 -> 한글 품명 (2·4·6자리 포함)
    rule_units: dict[str, dict[str, str]]                                                                                                     # 규정 단위 위치 이름 -> 규정 단위 행
    usage: list[dict[str, str]]                                                                                                               # 데이터 사용 판정 행

    # ==============================================================
    # 폴더의 CSV 를 읽고 스냅샷 manifest.json 의 해시와 대조한다
    # ==============================================================
    def __init__(self, folder: Path = SNAPSHOT):
        self.folder = folder                                                                                                                  # 읽을 스냅샷 폴더
        self.errors = self.check_hashes()                                                                                                     # S1: 파일이 추출 당시 그대로인지
        self.decisions = {int(row["NOTICE_ENTRY_NO"]): row for row in self.read("01_clsf_dcsn.csv")}                                          # 연번으로 찾기
        self.items = defaultdict(list)                                                                                                        # 결정 ID 별 품목

        for row in self.read("02_clsf_dcsn_item.csv"):                                                                                        # 품목 행을 결정 ID 로 묶음
            self.items[row["CLSF_DCSN_ID"]].append(row)
        self.evidence = defaultdict(list)                                                                                                     # 결정 ID 별 근거 위치

        for row in self.read("03_clsf_dcsn_evd.csv"):                                                                                         # 근거 행을 결정 ID 로 묶음
            self.evidence[row["CLSF_DCSN_ID"]].append(row)
        self.hsk = {row["HS_CD"]: row["NM_KO"] for row in self.read("09_hs_cd.csv")
                    if row["SCHEME_CD"] == "KOREAN_HSK" and row["CURRENT_EDITION_YN"] == "Y"}                                                 # 현행 HSK 2026 표만 정답 대조에 씀
        self.rule_units = {row["UNIT_LOCATOR"]: row for row in self.read("06_rule_units.csv")}                                                # 통칙·부·류의 주 단위
        self.usage = self.read("11_data_usage.csv")                                                                                           # 원천별 사용 판정

    # ==============================================================
    # CSV 한 파일을 dict 행 목록으로 읽는다 (UTF-8 BOM, 따옴표 안 줄바꿈 보존)
    # ==============================================================
    def read(self, name: str) -> list[dict[str, str]]:
        with (self.folder / name).open(encoding="utf-8-sig", newline="") as handle:                                                           # BOM 을 떼고 csv 모듈 규칙으로 읽음
            return list(csv.DictReader(handle))                                                                                               # 머리글을 키로 한 행 목록

    # ==============================================================
    # S1: 스냅샷 manifest.json 에 적힌 파일별 행 수·컬럼과 실제 CSV 를 비교한다
    # 해시는 Git 줄바꿈 변환(CRLF↔LF) 때문에 PC 마다 달라질 수 있어 맞는지 여부만 기록하고, 행 수·컬럼이 다르면 오류로 본다.
    # ==============================================================
    def check_hashes(self) -> list[str]:
        manifest = json.loads((self.folder / "manifest.json").read_text(encoding="utf-8"))                                                    # 추출 당시 기록
        problems = []                                                                                                                         # 맞지 않는 파일
        self.hash_matches = {}                                                                                                                # 파일 -> 해시 일치 여부 (원본 그대로 또는 CRLF 로 바꿨을 때)

        for name, record in manifest["files"].items():                                                                                        # CSV 파일마다
            data = (self.folder / name).read_bytes()                                                                                          # 지금 파일 내용
            crlf = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")                                                                       # Windows 에서 쓴 줄바꿈으로 되돌린 내용
            self.hash_matches[name] = record["sha256"] in (sha256_bytes(data), sha256_bytes(crlf))                                            # 참고 기록
            rows = self.read(name)                                                                                                            # 실제 행

            if len(rows) != record["row_count"] or (rows and list(rows[0]) != record["columns"]):                                             # 행 수·컬럼이 다르면 다른 스냅샷
                problems.append(f"S1 {name}: 행 수 또는 컬럼이 스냅샷 manifest.json 과 다릅니다")
        return problems                                                                                                                       # 비어 있으면 통과

    # ==============================================================
    # 원천 파일·자료 종류의 최신 사용 판정 (USE·CONDITIONAL·NOT_USE 와 사용 조건)
    # ==============================================================
    def usage_of(self, artifact: str, kind: str) -> dict[str, str] | None:
        rows = [row for row in self.usage if row["SOURCE_ARTIFACT_ID"] == artifact and row["DATA_KIND_CD"] == kind]                           # 같은 원천·종류
        return max(rows, key=lambda row: int(row["USAGE_NO"])) if rows else None                                                              # 판정 번호가 가장 큰 것이 최신

    # ==============================================================
    # 결정 품목을 확정(DECIDED)·이전(PREVIOUS)으로 나눈다
    # ==============================================================
    def roles(self, decision: dict[str, str]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
        rows = self.items[decision["CLSF_DCSN_ID"]]                                                                                           # 이 결정의 품목
        return ([row for row in rows if row["CD_ROLE_CD"] == "DECIDED"],
                [row for row in rows if row["CD_ROLE_CD"] == "PREVIOUS"])                                                                     # (확정 품목, 이전 품목)

    # ==============================================================
    # 호(4자리) 아래에 결정 품목(확정·이전)이 하나라도 있는지
    # ==============================================================
    def heading_has_case(self, heading: str) -> bool:
        return any(row["HS6_CD"].startswith(heading) for rows in self.items.values() for row in rows)                                         # 모든 결정의 모든 품목


# ==============================================================
# HS6 의 사람이 읽는 이름: '제XXXX호 호 이름 > 소호 이름' (호 이름은 40자에서 자름)
# ==============================================================
def hs_label(snapshot: Snapshot, hs6: str) -> str:
    heading = snapshot.hsk.get(hs6[:4], "")                                                                                                   # 4자리 호 이름
    short = heading if len(heading) <= 40 else heading[:40] + "…"                                                                             # 긴 호 이름은 줄임
    return f"제{hs6[:4]}호 {short} > {snapshot.hsk.get(hs6, '현행 표에 없음')}"                                                                       # 호와 소호 이름


# ==============================================================
# 결정사례 한 건을 정답 사실로 바꾼다 (S2·S3·S4 검사 포함). 오류는 problems 에 쌓는다
#   반환: 확정 HS6·HSK10·이전 HS6·근거 위치·결정 정보 dict, 실패하면 None
# ==============================================================
def decision_facts(snapshot: Snapshot, entry: int, item_id: str, problems: list[str]) -> dict | None:
    decision = snapshot.decisions.get(entry)                                                                                                  # 연번으로 결정 찾기

    if decision is None:                                                                                                                      # 스냅샷에 없는 연번
        problems.append(f"{item_id}: 결정 연번 {entry} 가 스냅샷에 없습니다")
        return None
    if decision["DCSN_STATUS_CD"] != "ACTIVE":                                                                                                # S2: 삭제·재변경 결정은 정답 원천에서 제외
        successor = decision["SUCCESSOR_ENTRY_RAW"] or "없음"                                                                                   # 재변경이면 뒤 결정 연번
        problems.append(f"{item_id}: S2 연번 {entry} 는 {decision['DCSN_STATUS_CD']} 입니다 (후속 연번 {successor})")
        return None
    decided, previous = snapshot.roles(decision)                                                                                              # 확정·이전 품목

    if not decided:                                                                                                                           # 확정 번호가 없는 결정
        problems.append(f"{item_id}: 연번 {entry} 에 확정 품목이 없습니다")
        return None
    for row in decided:                                                                                                                       # S3: 확정 품목마다 현행 표 대조

        if row["CURRENT_MATCH_CD"] == "NOT_FOUND" or row["HS6_CD"] not in snapshot.hsk:                                                       # 현행 표에 없는 확정 번호
            problems.append(f"{item_id}: S3 연번 {entry} 확정 번호 {row['HS_CD_RAW']} 가 현행 HSK 표에 없습니다")
            return None
    usage = snapshot.usage_of(DECISION_ARTIFACT, "CLSF_DECISION")                                                                             # 결정 원천의 사용 판정

    if not usage or usage["DATA_USAGE_CD"] not in ("USE", "CONDITIONAL"):                                                                     # S4
        problems.append(f"{item_id}: S4 결정 원천 사용 판정이 USE·CONDITIONAL 이 아닙니다")
        return None
    hs6 = sorted({row["HS6_CD"] for row in decided})                                                                                          # 확정 HS6 (중복 제거)
    hsk10 = sorted({row["HS_CD"] for row in decided if row["CURRENT_MATCH_CD"] == "EXACT" and row["HS_CD"]})                                  # 10자리는 현행 표와 정확히 같을 때만
    prior = sorted({row["HS6_CD"] for row in previous if row["HS6_CD"]} - set(hs6))                                                           # 확정과 다른 이전 HS6
    places = [{"doc_id": row["DOC_ID"], "loc_no": int(row["LOC_NO"]), "locator": row["SOURCE_LOCATOR"],
               "source_artifact": row["SOURCE_ARTIFACT_ID"], "role": row["EVD_ROLE"]}
              for row in snapshot.evidence[decision["CLSF_DCSN_ID"]]]                                                                         # 결정 원문 근거 위치

    if not places:                                                                                                                            # 결정 원문 위치가 없으면 근거를 댈 수 없음
        problems.append(f"{item_id}: 연번 {entry} 에 근거 위치가 없습니다")
        return None
    return {"entry": entry, "ref": decision["DCSN_REF_NO"], "item_name": " ".join(decision["ITEM_NM"].split()),
            "published_on": decision["PUBLISHED_ON"], "review_state": decision["REVIEW_STATE"],
            "hs6": hs6, "hsk10": hsk10, "previous_hs6": prior,
            "match": sorted({row["CURRENT_MATCH_CD"] for row in decided}), "reason": squeeze(decision["DCSN_REASON"]),
            "text": squeeze(decision["ITEM_NM"] + decision["GOODS_DESC"] + decision["DCSN_REASON"]), "evidence": places}                      # 정답 사실


# ==============================================================
# S5: grounding 문구가 결정 원문(품명·설명·이유)에 있는지 검사한다
# ==============================================================
def check_grounding(facts: dict, terms: list[str], label: str, problems: list[str]) -> None:
    for term in terms:                                                                                                                        # 문구마다 공백 무시 포함 검사

        if squeeze(term) not in facts["text"]:                                                                                                # 원문에 없는 사실을 질문·자동 답에 썼음
            problems.append(f"{label}: S5 '{term}' 가 연번 {facts['entry']} 원문에 없습니다")


# ==============================================================
# 결정사례 정답을 사람이 읽는 참고 답변으로 만든다 (새 사실을 만들지 않고 데이터 값만 넣는다)
# ==============================================================
def case_answer(snapshot: Snapshot, facts: dict) -> str:
    codes = ", ".join(f"HS {dotted(code)}({hs_label(snapshot, code)})" for code in facts["hs6"])                                              # 확정 번호와 이름
    return (f"결정사례 연번 {facts['entry']}({facts['ref']})는 '{facts['item_name']}'을 {codes}로 분류했습니다. "
            f"결정 이유(원문, 공백 제거): {facts['reason'] or '원문에 없음'}")                                                                               # 연번·번호·이유


# ==============================================================
# 평가기 호환 문항의 공통 필드 (evaluate.py 가 읽는 키를 모두 채운다)
# ==============================================================
def base_question(seed_item: dict, kinds: dict, question: str) -> dict:
    kind = kinds[seed_item["kind"]]                                                                                                           # 종류 이름·설명
    return {"id": seed_item["id"], "kind": seed_item["kind"], "group": kind["label"], "type": kind["label"], "level": "보통",
            "question": question, "countries": [], "rules": [], "hold_expected": "NO", "expected_status": "ANSWERED",
            "support_scope": "SUPPORTED", "applicable_packages": list(ALL_PACKAGES), "as_of": AS_OF,
            "dataset_version": "kind-1.0", "human_review": {"status": "PENDING"}}                                                             # 사람 검토 전 초안


# ==============================================================
# 결정사례 기반 한 차례 문항 (단답형·류 갈림·분류+관세율)
# ==============================================================
def case_question(snapshot: Snapshot, seed_item: dict, kinds: dict, v2: dict, problems: list[str]) -> dict | None:
    facts = decision_facts(snapshot, seed_item["entry"], seed_item["id"], problems)                                                           # S2·S3·S4

    if facts is None:                                                                                                                         # 정답을 만들 수 없는 결정
        return None
    check_grounding(facts, seed_item.get("grounding", []), seed_item["id"], problems)                                                         # S5
    record = base_question(seed_item, kinds, seed_item["question"]) | {
        "expected_answer": case_answer(snapshot, facts), "expected_codes": facts["hs6"],
        "expected_headings": sorted({code[:4] for code in facts["hs6"]}), "expected_hsk10": facts["hsk10"],
        "allowed_codes": [], "previous_codes": facts["previous_hs6"], "decision_entries": [facts["entry"]],
        "evidence": facts["evidence"], "result_type": "SINGLE_HS" if len(facts["hs6"]) == 1 else "MULTI_HS_BY_ITEM",
        "expected_result": "SINGLE" if len(facts["hs6"]) == 1 else "MULTIPLE", "expected_tariffs": [],
        "estimated_calls_per_run": CALLS["CLASSIFY"], "source": f"SNAPSHOT_{AS_OF}",
        "notices": ["품목분류 변경고시 결정은 자동 추출값이며 결정 상태(삭제·재변경)를 함께 확인해야 합니다."]}                                                                    # 결정 원천 사용 조건 고지

    if seed_item["kind"] == "CHAPTER_SPLIT":                                                                                                  # 이전 류와 결정 류가 달라야 함
        chapters = sorted({code[:2] for code in facts["hs6"]})                                                                                # 결정 류
        rejected = sorted({code[:2] for code in facts["previous_hs6"]} - set(chapters))                                                       # 이전 분류의 다른 류

        if not rejected:                                                                                                                      # 류가 갈리지 않는 사례
            problems.append(f"{seed_item['id']}: 이전 분류와 결정 분류의 류가 같습니다")
            return None
        record |= {"expected_chapters": chapters, "previous_chapters": rejected,
                   "expected_answer": (f"제{chapters[0]}류({snapshot.hsk.get(chapters[0], '')}) 쪽입니다. 이전 분류는 제"
                                       f"{', '.join(rejected)}류였습니다. " + record["expected_answer"])}                                          # 류 결론을 앞에

    if seed_item["kind"] == "TARIFF":                                                                                                         # S8: 골든셋 V2 관세율 문항과 HS6 가 같아야 함
        reference = v2.get(seed_item["v2_ref"])                                                                                               # V2 문항
        tariffs = (reference or {}).get("expected_tariffs") or []                                                                             # V2 기대 관세율

        if not tariffs or [entry["hs6"] for entry in tariffs] != facts["hs6"]:                                                                # HS6 가 다르면 세율을 옮길 수 없음
            problems.append(f"{seed_item['id']}: S8 골든셋 V2 {seed_item['v2_ref']} 의 HS6 가 결정 번호와 다릅니다")
            return None
        lines = []                                                                                                                            # 세번별 세율 문장

        for entry in tariffs:                                                                                                                 # 관세 영역·HS6 마다
            for code in entry["national_codes"]:                                                                                              # 세번마다 기본·WTO
                lines.append(f"{code}: 기본 {'/'.join(entry['basic_A'].get(code, ['없음']))}, WTO {'/'.join(entry['wto_C'].get(code, ['없음']))}")
        record |= {"expected_tariffs": tariffs, "countries": ["KOR"], "tariff_as_of": TARIFF_AS_OF,
                   "source": f"SNAPSHOT_{AS_OF} + GOLDEN_V2:{seed_item['v2_ref']}",
                   "expected_answer": record["expected_answer"] + f" 2026년 12월 18일 한국 수입 세율(골든셋 V2 {seed_item['v2_ref']}): " + "; ".join(lines),
                   "notices": record["notices"] + ["관세율은 2026년 적용분이며 거래별 적용 조건은 판정하지 않습니다."]}                                                 # 관세율 사용 조건 고지
    return record


# ==============================================================
# 사례 없는 호 문항 (S6): 결정 품목이 하나도 없는 호의 소호를 정답으로
# ==============================================================
def no_case_question(snapshot: Snapshot, seed_item: dict, kinds: dict, problems: list[str]) -> dict | None:
    target = seed_item["target_hs6"]                                                                                                          # 질문 물품이 해당하는 소호
    heading = target[:4]                                                                                                                      # 정답 호

    if target not in snapshot.hsk or heading not in snapshot.hsk:                                                                             # 현행 표에 없는 번호
        problems.append(f"{seed_item['id']}: {target} 가 현행 HSK 표에 없습니다")
        return None
    if snapshot.heading_has_case(heading):                                                                                                    # S6: 이 호에 결정 품목이 있으면 '사례 없음'이 아님
        problems.append(f"{seed_item['id']}: S6 제{heading}호에 결정 품목이 있습니다")
        return None
    siblings = sorted(code for code in snapshot.hsk if len(code) == 6 and code.startswith(heading))                                           # 같은 호의 소호 전부
    answer = (f"제{heading}호({snapshot.hsk[heading]})입니다. 질문의 물품은 HS {dotted(target)}({snapshot.hsk[target]})에 해당합니다. "
              "이 호에는 결정사례가 없으므로 관세율표 호·소호 용어로 판단합니다.")                                                                                        # 호 단위 정답
    return base_question(seed_item, kinds, seed_item["question"]) | {
        "expected_answer": answer, "expected_codes": [target], "expected_headings": [heading], "expected_hsk10": [],
        "allowed_codes": siblings, "previous_codes": [], "decision_entries": [], "evidence": [
            {"doc_id": "", "loc_no": 0, "locator": f"HSK 2026 {code} {snapshot.hsk[code][:40]}", "source_artifact": "|".join(HS_ARTIFACTS),
             "role": "HS_CODE"} for code in (heading, target)],
        "result_type": "SINGLE_HS", "expected_result": "SINGLE", "expected_tariffs": [], "scoring": "HEADING",
        "estimated_calls_per_run": CALLS["CLASSIFY"], "source": f"SNAPSHOT_{AS_OF}", "notices": []}                                           # 호 단위로 채점, 소호는 참고


# ==============================================================
# 개념 문항 (S7): 규정 단위 원문에서 요점 구간을 찾아 참고 답변으로 쓴다
# ==============================================================
def concept_question(snapshot: Snapshot, seed_item: dict, kinds: dict, problems: list[str]) -> dict | None:
    unit = snapshot.rule_units.get(seed_item["rule_unit"])                                                                                    # 통칙·주 단위

    if unit is None:                                                                                                                          # 없는 위치 이름
        problems.append(f"{seed_item['id']}: 규정 단위 '{seed_item['rule_unit']}' 가 스냅샷에 없습니다")
        return None
    usage = snapshot.usage_of(unit["SOURCE_ARTIFACT_ID"], "RULE_DOC")                                                                         # 규정 원천 사용 판정

    if not usage or usage["DATA_USAGE_CD"] not in ("USE", "CONDITIONAL"):                                                                     # S4
        problems.append(f"{seed_item['id']}: S4 규정 원천 사용 판정이 USE·CONDITIONAL 이 아닙니다")
        return None
    spans = [original_span(unit["UNIT_BODY"], key) for key in seed_item["key_points"]]                                                        # 요점의 원문 모양

    for key, span in zip(seed_item["key_points"], spans):                                                                                     # S7: 요점이 원문에 있어야 함
        if not span:
            problems.append(f"{seed_item['id']}: S7 '{key}' 가 {seed_item['rule_unit']} 원문에 없습니다")
    if not all(spans):                                                                                                                        # 요점 하나라도 없으면 문항 제외
        return None
    for entry in seed_item.get("related_entries", []):                                                                                        # 함께 보여 줄 결정사례도 ACTIVE 여야 함
        decision_facts(snapshot, entry, seed_item["id"], problems)
    answer = f"{seed_item['rule_unit']} 원문 요점: " + " / ".join(f"'{span}'" for span in spans)                                                  # 원문 인용만
    return base_question(seed_item, kinds, seed_item["question"]) | {
        "expected_answer": answer, "expected_codes": [], "expected_headings": [], "expected_hsk10": [], "allowed_codes": [],
        "previous_codes": [], "decision_entries": seed_item.get("related_entries", []), "rules": [seed_item["rule_unit"]],
        "key_points": spans, "evidence": [{"doc_id": unit["DOC_ID"], "loc_no": int(unit["LOC_NO"]), "locator": seed_item["rule_unit"],
                                           "source_artifact": unit["SOURCE_ARTIFACT_ID"], "role": "RULE_TEXT"}],
        "result_type": "RULE_TEXT", "expected_result": "NONE", "expected_tariffs": [], "scoring": "KEY_POINTS",
        "estimated_calls_per_run": CALLS["RULE"], "source": f"SNAPSHOT_{AS_OF}",
        "notices": [f"해석 통칙·주는 {usage['RELEASE_KEY'][:4]}-{usage['RELEASE_KEY'][4:6]}-{usage['RELEASE_KEY'][6:]} 개정판 기준입니다."]}                # 규정 원천 사용 조건 고지


# ==============================================================
# 연속형 대화·실사용 대화 시나리오: 첫 질문 + 차례별 자동 답 + 마지막 차례 기대 정답
# ==============================================================
def scenario(snapshot: Snapshot, seed_item: dict, kinds: dict, problems: list[str]) -> dict | None:
    facts = decision_facts(snapshot, seed_item["entry"], seed_item["id"], problems)                                                           # S2·S3·S4

    if facts is None:
        return None
    raw_turns = seed_item.get("auto_answers") or seed_item.get("turns") or []                                                                 # 연속형은 auto_answers, 실사용은 turns
    turns = []                                                                                                                                # 정리한 차례

    for number, turn in enumerate(raw_turns, start=1):                                                                                        # 차례마다 grounding 검사와 기본값
        grounded = turn.get("grounded", True)                                                                                                 # 일부러 넣은 틀린 말·모름·다른 주제는 False

        if grounded:                                                                                                                          # S5
            check_grounding(facts, turn.get("grounding", []), f"{seed_item['id']} 차례 {number}", problems)
        turns.append({"no": number, "action": turn.get("action", "say"), "text": turn["text"],
                      "expect": turn.get("expect", ["FACT"]), "grounded": grounded, "note": turn.get("note", ""),
                      **({"chapter": turn["chapter"]} if "chapter" in turn else {})})                                                         # 화면·CLI 가 쓰는 차례 값
    facts_for_cli = [turn["text"] for turn in turns if turn["action"] == "say" and turn["grounded"] and "FACT" in turn["expect"]]             # 마지막 차례에 남아야 할 사실
    rejected = [turn["chapter"] for turn in turns if turn["action"] == "reject_chapter"]                                                      # 아니라고 고른 류
    return {"id": seed_item["id"], "kind": seed_item["kind"], "group": kinds[seed_item["kind"]]["label"],
            "theme": seed_item.get("theme", ""), "first_question": seed_item["first_question"], "turns": turns,
            "expected_first_turn": {"allowed_codes": sorted(set(facts["hs6"]) | set(facts["previous_hs6"])),
                                    "note": "첫 질문에는 갈림 사실이 없어 후보를 여럿 내거나 갈림 질문을 해도 된다. 이전 분류도 허용 후보로 둔다."},
            "expected_final": {"codes": facts["hs6"], "headings": sorted({code[:4] for code in facts["hs6"]}),
                               "chapters": sorted({code[:2] for code in facts["hs6"]}), "hsk10": facts["hsk10"],
                               "answer": case_answer(snapshot, facts)},
            "previous_codes": facts["previous_hs6"], "decision_entries": [facts["entry"]], "evidence": facts["evidence"],
            "expected_behavior": seed_item.get("expected_behavior", ["자동 답이 모두 들어오면 결정사례의 호로 좁혀진다."]),
            "cli_final": {"question": seed_item["first_question"], "facts": facts_for_cli, "reject_chapters": rejected},
            "applicable_packages": list(ALL_PACKAGES), "as_of": AS_OF, "source": f"SNAPSHOT_{AS_OF}",
            "human_review": {"status": "PENDING"}}                                                                                            # 시나리오 한 건


# ==============================================================
# 화면용 한 줄 정답 (평가 정답을 보여 주되 길지 않게)
# ==============================================================
def screen_answer(record: dict) -> str:
    if record.get("kind") == "CONCEPT":                                                                                                       # 규정 설명
        return f"근거: {record['rules'][0]}"
    codes = record.get("expected_codes") or record.get("expected_final", {}).get("codes", [])                                                 # 한 차례 또는 시나리오 정답
    entries = record.get("decision_entries", [])                                                                                              # 근거 결정 연번
    where = f" · 관세청 분류 고시 연번 {', '.join(map(str, entries))}" if entries else " · 관세청 분류 고시 없음 (호 용어로 판단)"                                              # 근거 종류
    return "정답: " + ", ".join(f"HS {dotted(code)}" for code in codes) + where


# ==============================================================
# 초안 전체를 검증하고 산출물 내용을 만든다 (파일은 쓰지 않음)
#   반환: (파일 경로 -> 내용 문자열, 오류 목록)
# ==============================================================
def build_outputs(snapshot_folder: Path = SNAPSHOT) -> tuple[dict[Path, str], list[str]]:
    snapshot = Snapshot(snapshot_folder)                                                                                                      # CSV 읽기 + S1
    problems = list(snapshot.errors)                                                                                                          # 모든 검사 오류
    seed = json.loads(SEED.read_text(encoding="utf-8"))                                                                                       # 사람이 쓴 초안
    kinds = seed["kinds"]                                                                                                                     # 종류 정의
    v2 = {item["id"]: item for item in json.loads(V2_QUESTION_SET.read_text(encoding="utf-8"))["questions"]}                                  # 관세율 정답 출처
    singles, scenarios = [], []                                                                                                               # 한 차례 문항, 여러 차례 시나리오
    seen = set()                                                                                                                              # ID 중복 검사

    for seed_item in seed["items"]:                                                                                                           # 초안 순서대로
        if seed_item["id"] in seen:                                                                                                           # 같은 ID 두 번
            problems.append(f"{seed_item['id']}: ID 가 중복됩니다")
        seen.add(seed_item["id"])
        kind = seed_item["kind"]                                                                                                              # 종류별 처리

        if kind in ("SINGLE_SHOT", "CHAPTER_SPLIT", "TARIFF"):                                                                                # 결정사례 한 차례
            record = case_question(snapshot, seed_item, kinds, v2, problems)
        elif kind == "NO_CASE_HEADING":                                                                                                       # 사례 없는 호
            record = no_case_question(snapshot, seed_item, kinds, problems)
        elif kind == "CONCEPT":                                                                                                               # 규정 설명
            record = concept_question(snapshot, seed_item, kinds, problems)
        elif kind in SCENARIO_KINDS:                                                                                                          # 여러 차례
            record = scenario(snapshot, seed_item, kinds, problems)
        else:                                                                                                                                 # 정의되지 않은 종류
            problems.append(f"{seed_item['id']}: 알 수 없는 종류 {kind}")
            record = None
        if record is not None:                                                                                                                # 검사를 통과한 것만 담음
            (scenarios if kind in SCENARIO_KINDS else singles).append(record)
    policy = decision_policy(snapshot)                                                                                                        # 삭제·재변경·현행 표 불일치 건수
    question_set = {"version": "kind-1.0-draft", "as_of": AS_OF, "as_of_text": "2026년 12월 21일",
                    "status": "종류별 질문 세트 (사람 검토 전 초안)", "basis": "tools/kind_question_set.py 가 스냅샷 CSV 로 정답을 계산",
                    "source_snapshot": str(snapshot_folder.relative_to(ROOT)).replace("\\", "/"), "questions": singles}                       # evaluate.py 호환
    scenario_set = {"version": "kind-1.0-draft", "as_of": AS_OF, "status": "여러 차례 대화 시나리오 (사람 검토 전 초안)",
                    "how_to_run": "화면: 질문 종류에서 고른 뒤 자동 답 보내기 / CLI: cli_final 의 질문과 --fact 들로 마지막 차례를 재현",
                    "scenarios": scenarios}                                                                                                   # 시나리오 파일
    screen = screen_catalog(seed, singles, scenarios)                                                                                         # 화면 예시 묶음
    outputs = {QUESTION_SET: dumps(question_set), SCENARIOS: dumps(scenario_set), SCREEN: dumps(screen)}                                      # 내용 먼저
    manifest = {"version": "kind-1.0-draft", "as_of": AS_OF, "snapshot": question_set["source_snapshot"],
                "snapshot_manifest_sha256": stable_sha(snapshot_folder / "manifest.json"),
                "seed_sha256": stable_sha(SEED), "golden_v2_question_set_sha256": stable_sha(V2_QUESTION_SET),
                "snapshot_rows_checked": sorted(snapshot.hash_matches),
                "counts": count_kinds(seed, singles, scenarios), "decision_policy": policy, "data_usage": usage_summary(snapshot),
                "outputs_sha256": {path.name: sha256_bytes(text.encode("utf-8")) for path, text in outputs.items()},
                "rules": ["정답 HS·연번·근거 위치·규정 원문은 스냅샷 CSV 에서 계산한다.", "관세율은 골든셋 V2 값을 옮긴다(스냅샷에 관세율 없음).",
                          "질문·자동 답 문장은 사람이 쓴 초안이며 grounding 으로 원문 포함을 검사한다.", "DB·LLM·유료 API 를 부르지 않는다."]}                                    # 구성 기록 (시각 없음 → 다시 만들어도 같음)
    outputs[MANIFEST] = dumps(manifest)
    outputs[REVIEW] = review_markdown(seed, singles, scenarios, policy, manifest)                                                             # 사람 검토표
    return outputs, problems                                                                                                                  # 오류가 있으면 저장하지 않음


# ==============================================================
# JSON 을 사람이 읽기 좋게 (한글 그대로, 들여쓰기 1, 끝 줄바꿈)
# ==============================================================
def dumps(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=1) + "\n"                                                                           # 기존 골든셋 파일과 같은 형식


# ==============================================================
# 결정 상태·현행 표 대조 방침의 근거 건수 (문서와 매니페스트에 기록)
# ==============================================================
def decision_policy(snapshot: Snapshot) -> dict:
    status = defaultdict(list)                                                                                                                # 상태 -> [(연번, 후속 연번)]
    match = defaultdict(int)                                                                                                                  # 확정 품목의 현행 일치 상태별 수

    for entry, decision in sorted(snapshot.decisions.items()):                                                                                # 연번 순
        if decision["DCSN_STATUS_CD"] != "ACTIVE":                                                                                            # 삭제·재변경
            status[decision["DCSN_STATUS_CD"]].append({"entry": entry, "successor": decision["SUCCESSOR_ENTRY_RAW"] or None})
        for row in snapshot.roles(decision)[0]:                                                                                               # 확정 품목
            match[row["CURRENT_MATCH_CD"]] += 1
    return {"inactive_decisions": dict(status), "decided_item_current_match": dict(sorted(match.items())),
            "rule": {"DELETED": "정답 원천으로 쓰지 않는다. 질문에도 쓰지 않는다.",
                     "REPLACED": "정답 원천으로 쓰지 않는다. 같은 물품을 물으면 후속 연번(SUCCESSOR)의 결정을 정답으로 본다.",
                     "NOT_FOUND": "현행 HSK 2026 표에 없는 확정 번호는 정답으로 쓰지 않아 그 결정은 문항에서 뺀다.",
                     "HS6_ONLY": "6자리까지만 현행 표와 같으므로 정답을 6자리로 두고 10자리는 비운다."}}                                                                 # 처리 방침


# ==============================================================
# 문항 원천의 데이터 사용 판정 요약 (어떤 원천을 어떤 조건으로 썼는지)
# ==============================================================
def usage_summary(snapshot: Snapshot) -> list[dict]:
    wanted = [(DECISION_ARTIFACT, "CLSF_DECISION"), (RULE_ARTIFACT, "RULE_DOC"), (HS_ARTIFACTS[0], "HS_CODE"), (HS_ARTIFACTS[1], "HS_CODE")]  # 이 세트가 쓴 원천
    rows = []                                                                                                                                 # 요약 행

    for artifact, kind in wanted:                                                                                                             # 원천마다 최신 판정
        usage = snapshot.usage_of(artifact, kind)
        rows.append({"source_artifact": artifact, "data_kind": kind, "file": usage["FILE_NM"] if usage else "",
                     "usage": usage["DATA_USAGE_CD"] if usage else "MISSING", "reason": usage["USAGE_REASON"] if usage else "",
                     "condition": usage["USAGE_COND"] if usage else ""})
    rows.append({"source_artifact": "GOLDEN_V2", "data_kind": "TARIFF_RATE", "file": "GOLDEN_QUESTION_SET_V2.json",
                 "usage": "REFERENCE", "reason": "스냅샷에 관세율이 없어 Oracle 대조를 마친 골든셋 V2 관세율 값을 옮김",
                 "condition": "2026년 적용분, 기준일 2026-12-18, 거래별 적용 조건은 판정하지 않음"})                                                               # 관세율 출처
    return rows


# ==============================================================
# 종류별 문항 수 (초안 수와 통과 수)
# ==============================================================
def count_kinds(seed: dict, singles: list[dict], scenarios: list[dict]) -> dict:
    built = defaultdict(int)                                                                                                                  # 통과한 수

    for record in singles + scenarios:
        built[record["kind"]] += 1
    drafted = defaultdict(int)                                                                                                                # 초안 수

    for item in seed["items"]:
        drafted[item["kind"]] += 1
    return {kind: {"label": seed["kinds"][kind]["label"], "draft": drafted[kind], "built": built[kind]}
            for kind in sorted(seed["kinds"], key=lambda name: seed["kinds"][name]["order"])}                                                 # 종류 순서대로


# ==============================================================
# 화면용 종류별 예시 질문 묶음 (네 패키지 화면이 같은 파일을 읽는다)
# ==============================================================
def screen_catalog(seed: dict, singles: list[dict], scenarios: list[dict]) -> dict:
    groups = []                                                                                                                               # 종류별 묶음

    for kind in sorted(seed["kinds"], key=lambda name: seed["kinds"][name]["order"]):                                                         # 종류 순서대로
        items = []                                                                                                                            # 이 종류의 예시

        for record in singles + scenarios:                                                                                                    # 초안 순서 유지
            if record["kind"] != kind:
                continue
            items.append({"id": record["id"], "question": record.get("question") or record["first_question"],
                          "answer_line": screen_answer(record), "theme": record.get("theme", ""), "countries": record.get("countries", []),
                          "auto_answers": [{"no": turn["no"], "action": turn["action"], "text": turn["text"],
                                            "note": turn["note"], **({"chapter": turn["chapter"]} if "chapter" in turn else {})}
                                           for turn in record.get("turns", [])]})                                                             # 시나리오만 자동 답이 있음
        groups.append({"kind": kind, "label": seed["kinds"][kind]["label"], "description": seed["kinds"][kind]["description"],
                       "items": items})
    return {"version": "kind-1.0-draft", "as_of": AS_OF, "source": "docs/05_평가/종류별_질문세트 (tools/kind_question_set.py 가 작성)",
            "notice": "정답 줄은 평가용 기대값입니다. 화면 답변과 다를 수 있으며 확정은 관세청 품목분류 사전심사로 하세요.",
            "kinds": groups}


# ==============================================================
# 사람 검토표 (Markdown): 종류별 표 + 시나리오 차례 + CLI 재현 명령
# ==============================================================
def review_markdown(seed: dict, singles: list[dict], scenarios: list[dict], policy: dict, manifest: dict) -> str:
    lines = ["# 종류별 질문 세트 검토표", "", "`tools/kind_question_set.py build` 가 작성한다. 손으로 고치지 말고 초안(`KIND_QUESTION_SEED.json`)을 고친 뒤 다시 만든다.", "",
             f"- 기준: Oracle 스냅샷 `{manifest['snapshot']}` (2026-12-21 추출), 관세율은 골든셋 V2(2026-12-18)", "- 상태: 사람 검토 전 초안. `사람 확인` 칸은 비워 두었다.", "",
             "| 종류 | 초안 | 통과 |", "|---|---:|---:|"]                                                                                           # 머리말과 건수 표
    for kind, row in manifest["counts"].items():
        lines.append(f"| {row['label']} | {row['draft']} | {row['built']} |")

    for kind in sorted(seed["kinds"], key=lambda name: seed["kinds"][name]["order"]):                                                         # 종류별 절
        label = seed["kinds"][kind]["label"]
        lines += ["", f"## {label}", "", seed["kinds"][kind]["description"], ""]

        if kind in SINGLE_TURN_KINDS:                                                                                                         # 한 차례 표
            lines += ["| ID | 질문 | 정답 | 근거 | 이전 분류 | 사람 확인 |", "|---|---|---|---|---|---|"]
            for record in (item for item in singles if item["kind"] == kind):
                codes = ", ".join(dotted(code) for code in record["expected_codes"]) or "-"                                                   # HS 정답
                if record["kind"] == "NO_CASE_HEADING":                                                                                       # 호 단위
                    codes = f"제{record['expected_headings'][0]}호 ({codes})"
                if record["kind"] == "CONCEPT":
                    codes = "; ".join(record["key_points"])
                where = ", ".join(place["locator"] for place in record["evidence"])                                                           # 근거 위치
                prior = ", ".join(dotted(code) for code in record["previous_codes"]) or "-"
                lines.append(f"| {record['id']} | {cell(record['question'])} | {cell(codes)} | {cell(where)} | {prior} |  |")
        else:                                                                                                                                 # 시나리오
            for record in (item for item in scenarios if item["kind"] == kind):
                final = ", ".join(dotted(code) for code in record["expected_final"]["codes"])
                lines += [f"### {record['id']} {record['theme']}".rstrip(), "",
                          f"- 첫 질문: {record['first_question']}",
                          f"- 첫 차례 허용 후보: {', '.join(dotted(code) for code in record['expected_first_turn']['allowed_codes'])}",
                          f"- 마지막 차례 정답: HS {final} (결정사례 연번 {record['decision_entries'][0]}, {record['evidence'][0]['locator']})"]
                for turn in record["turns"]:
                    tag = {"say": "말", "drop_fact": "사실 빼기", "reject_chapter": "류 아니요"}.get(turn["action"], turn["action"])
                    extra = f" — {turn['note']}" if turn["note"] else ""
                    lines.append(f"  {turn['no']}. [{tag} · {'/'.join(turn['expect'])}] {turn['text']}{extra}")
                for behavior in record["expected_behavior"]:
                    lines.append(f"- 기대: {behavior}")
                command = cli_command(record)                                                                                                 # 마지막 차례 재현
                lines += ["- CLI 재현(마지막 차례, 유료 API 호출):", "", "```powershell", command, "```", ""]
    lines += ["", "## 결정 상태·현행 표 처리 방침", ""]
    for name, rule in policy["rule"].items():
        lines.append(f"- `{name}`: {rule}")
    inactive = "; ".join(f"{status} {', '.join(str(row['entry']) + ('→' + row['successor'] if row['successor'] else '') for row in rows)}"
                         for status, rows in policy["inactive_decisions"].items())                                                            # 삭제·재변경 목록
    lines += [f"- 스냅샷의 비활성 결정: {inactive}",
              f"- 확정 품목의 현행 일치 상태: {', '.join(f'{key} {value}' for key, value in policy['decided_item_current_match'].items())}", ""]
    return "\n".join(lines)


# ==============================================================
# 표 칸 안의 '|' 와 줄바꿈을 바꾼다
# ==============================================================
def cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")                                                                                    # 표가 깨지지 않게


# ==============================================================
# 시나리오 마지막 차례를 simple CLI 로 재현하는 명령 (PowerShell 한 줄)
# ==============================================================
def cli_command(record: dict) -> str:
    final = record["cli_final"]                                                                                                               # 질문·사실·아니라고 고른 류
    parts = ["uv run python -m trade_compliance_assistant.simple.main", quote(final["question"])]
    parts += [f"--fact {quote(fact)}" for fact in final["facts"]]
    parts += [f"--reject-chapter {chapter}" for chapter in final["reject_chapters"]]
    return " ".join(parts)


# ==============================================================
# PowerShell 작은따옴표 인용 (안의 작은따옴표는 두 번)
# ==============================================================
def quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


# ==============================================================
# 명령 실행: build 는 검증 통과 시 저장, check 는 저장된 파일과 다시 만든 내용을 비교
# ==============================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="종류별 질문 세트 빌더 (무료, 읽기 전용 스냅샷)")                                                              # 하위 명령
    parser.add_argument("command", choices=["build", "check"])
    args = parser.parse_args()
    outputs, problems = build_outputs()                                                                                                       # 검증 + 내용 생성

    if problems:                                                                                                                              # 하나라도 어기면 저장하지 않음
        print("\n".join(problems))
        sys.exit(1)
    if args.command == "build":                                                                                                               # 파일 저장
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"저장: {path.relative_to(ROOT)}")
        return
    stale = [path for path, text in outputs.items() if not path.exists() or path.read_text(encoding="utf-8") != text]                         # 다시 만든 내용과 다른 파일

    if stale:
        print("다시 만들어야 하는 파일:\n" + "\n".join(str(path.relative_to(ROOT)) for path in stale))
        sys.exit(1)
    print(f"일치: {len(outputs)}개 파일")


if __name__ == "__main__":
    main()
