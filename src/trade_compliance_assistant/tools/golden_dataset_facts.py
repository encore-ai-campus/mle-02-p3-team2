"""골든셋의 정답 사실(facts)을 Oracle·Neo4j 실제 데이터에서 계산하고 검증한다. LLM 과 유료 API 는 쓰지 않는다 (읽기 전용).

정답 HS 번호·세율·결정 연번·관계는 모두 이 파일이 원천 데이터에서 직접 계산한다. 기존 서비스의 답변이나 기존 질문 세트의 정답을 가져오지 않는다.
후보마다 다음 검사를 통과해야 VERIFIED 가 된다.
  V1 정답 HS6 가 Oracle 원천 품목과 같다        V4 관세율이 Oracle 과 Neo4j 에서 같다 (외국 관세율은 이용 정책 NOT_USE)
  V2 결정 연번에 결정 원문 근거가 있다          V5 관계 정답이 Neo4j 관계와 정확히 일치한다
  V3 HS 번호가 현행 HS 코드표에 있다             V6 근거 원천 파일의 평가 이용·재배포가 허용된다
"""

import hashlib                                                                                                                                       # 후보 선택을 재현 가능한 순서로 만드는 해시
import json                                                                                                                                          # 세율 JSON 해석과 JSON 목록 바인드
import re                                                                                                                                            # 종전공문 토큰·본문 어휘 검사
from collections import defaultdict                                                                                                                  # 그룹 집계
from decimal import Decimal                                                                                                                          # 세율 숫자 표기 통일 (8.0 = 8)

from .golden_dataset_model import QUESTION_TYPES                                                                                                     # 유형별 목표 문항 수
from .golden_dataset_repository import GoldenDatasetRepository                                                                                       # 읽기 전용 Oracle·Neo4j 조회

AS_OF = "20261218"                                                                                                                                   # 관세율·유효기간 기준일 (기존 E1 평가·성능 측정과 같은 날짜)
SEED = "tca-golden-v1"                                                                                                                               # 후보 선택 순서를 고정하는 시드 (같은 데이터면 같은 후보)
SPARE = 1.5                                                                                                                                          # 거절될 후보를 감안한 후보 수 배율
PRIOR_REF = re.compile(r"^[가-힣]+\d*[가-힣]*\d*-\d+$")                                                                                                  # 종전공문 번호 조각 형식 (그래프 적재와 같은 보수적 형식을 독립 구현)
SET_WORDS = re.compile(r"세트|set\b|kit|키트|조립체|assembly|결합|복합", re.IGNORECASE)                                                                         # 세트·복합 후보를 고르는 어휘 (유형 확정은 독립 검토가 한다)
EACH_WORDS = re.compile(r"각각|개별|따로|별도로")                                                                                                             # 품목별 개별 분류 후보를 고르는 어휘
GRAPH_TARGETS = (("reclassification", 4), ("same_hs6", 3), ("same_rule", 2), ("hs_hierarchy", 1))                                                    # 그래프 문항 10개의 탐색 종류별 배분
LEVELS = {"EASY": "쉬움", "MEDIUM": "보통", "HARD": "어려움"}                                                                                               # 평가기 문항 파일의 난이도 표기


# ==============================================================
# 줄바꿈·공백을 없앤 본문 (PDF 줄바꿈으로 단어가 끊겨 있어 비교와 포함 검사에 쓴다)
# ==============================================================
def squeeze(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")                                                                                                            # 모든 공백·줄바꿈 제거


# ==============================================================
# HS6 숫자 6자리를 'XXXX.XX' 표기로 바꾼다.
# ==============================================================
def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:6]}"                                                                                                                   # 4자리 호와 2자리 소호


# ==============================================================
# 세율 숫자를 '8%' 형태로 통일 (평가기의 rate_percents 와 같은 표기)
# ==============================================================
def percent_text(value: object) -> str:
    return f"{Decimal(str(value)).normalize():f}%"                                                                                                   # 8.0 과 8 을 같은 값으로 맞춤


# ==============================================================
# 후보 선택 순서: 시드와 키로 만든 해시 순서. 데이터가 같으면 같은 후보가 같은 순서로 나온다.
# ==============================================================
def stable_order(items: list, key) -> list:
    return sorted(items, key=lambda item: hashlib.sha256(f"{SEED}:{key(item)}".encode()).hexdigest())                                                # 해시 오름차순


# ==============================================================
# 유형별 후보 수: 목표 문항 수에 여유 배율을 곱해 올린다.
# ==============================================================
def want(kind: str, target: int | None = None) -> int:
    return int((target or QUESTION_TYPES[kind]["target"]) * SPARE * (2 if kind == "SET_COMPOSITE" else 1) + 0.999)                                                                           # 거절 여유 포함 후보 수


# ==============================================================
# 한국 HS 코드표 조회 결과를 HS6 별 품명 사전으로 만든다. 코드가 코드표에 있으면 키가 생긴다.
# ==============================================================
def hs_names(repo: GoldenDatasetRepository, hs6_list: list[str]) -> dict[str, str]:
    names: dict[str, str] = {}                                                                                                                       # HS6 -> 대표 품명

    for start in range(0, len(hs6_list), 200):                                                                                                       # JSON 바인드 길이를 줄이려고 200개씩 조회
        rows = repo.sql("select_hs_names", {"HS6_JSON": json.dumps(hs6_list[start:start + 200])})                                                    # 읽기 전용 조회

        for row in rows:                                                                                                                             # 6자리 코드 자체의 행 품명을 우선 사용
            digits = row["HS_CD"].replace(".", "").replace("-", "")                                                                                  # 구분 기호 제거
            if digits == row["HS6_CD"] or row["HS6_CD"] not in names:
                names[row["HS6_CD"]] = row["NM_KO"] or ""                                                                                            # 이름이 비어도 코드 존재는 기록
    return names


# ==============================================================
# 종전공문 문자열에서 관계 토큰(종전 공문 번호 조각)만 뽑는다.
# ==============================================================
def prior_tokens(prior_ref_no: str | None) -> set[str]:
    tokens: set[str] = set()                                                                                                                         # 결정 하나의 종전공문 토큰

    for part in (prior_ref_no or "").split(","):                                                                                                     # 쉼표로 나뉜 조각을 하나씩 검사
        token = part.replace(" ", "").removesuffix("호")                                                                                              # 공백과 마지막 호 표지를 정리

        if token and "고시" not in token and PRIOR_REF.match(token):                                                                                   # 고시 번호가 아닌 공문 번호 형식만 채택
            tokens.add(token)                                                                                                                        # 관계 토큰으로 추가
    return tokens


# ==============================================================
# 읽기 전용으로 Oracle·Neo4j 에서 읽은 기준 자료 묶음. 한 번 읽어 모든 유형이 공유한다.
# ==============================================================
class SourceData:

    # ==============================================================
    # 인스턴스 멤버 변수
    # ==============================================================
    decisions: dict[int, dict]                                                                              # 연번 -> 결정 행 (모든 상태)
    items: dict[int, list[dict]]                                                                            # 연번 -> 판정·종전 품목 행
    evidence: dict[int, str]                                                                                # 연번 -> 결정 원문 근거의 원천 파일 ID
    terms: dict[str, dict]                                                                                  # 원천 파일 ID -> 이용 조건
    replaced: set[int]                                                                                      # 후속 결정 관계에 걸린 연번
    prior_by_entry: dict[int, set[str]]                                                                     # 연번 -> 종전공문 토큰 (Oracle 계산)
    hs6_entries: dict[str, set[int]]                                                                        # 판정 HS6 -> 연번 (Oracle 계산)
    rule_cites: dict[int, set[str]]                                                                         # 연번 -> 인용 통칙·주 (Neo4j 관계)

    def __init__(self, repo: GoldenDatasetRepository) -> None:
        self.decisions = {row["ENTRY_NO"]: row for row in repo.sql("select_decisions")}                                                              # 결정 사례 전체
        self.items = defaultdict(list)                                                                                                               # 연번별 품목 목록

        for row in repo.sql("select_decision_items"):                                                                                                # 품목 행을 연번별로 묶음
            self.items[row["ENTRY_NO"]].append(row)                                                                                                  # 한 연번에 여러 품목
        self.evidence = {row["ENTRY_NO"]: row["SOURCE_ARTIFACT_ID"] for row in repo.sql("select_decision_text")}                                     # 근거 위치의 원천 파일
        self.terms = {row["SOURCE_ARTIFACT_ID"]: row for row in repo.sql("select_source_terms")}                                                     # 원천 파일별 이용 조건
        self.replaced = {entry for row in repo.graph("select_replaced") for entry in (row["from_entry"], row["to_entry"])}                           # 후속 관계 연번
        self.prior_by_entry = {entry: prior_tokens(row["PRIOR_REF_NO"]) for entry, row in self.decisions.items()}                                    # Oracle 에서 계산한 토큰
        self.hs6_entries = defaultdict(set)                                                                                                          # HS6 별 판정 결정 연번

        for entry, rows in self.items.items():                                                                                                       # 판정 품목의 HS6 를 모음
            for row in rows:
                if row["CD_ROLE_CD"] == "DECIDED" and row["HS6_CD"]:                                                                                 # 판정 품목만
                    self.hs6_entries[row["HS6_CD"]].add(entry)                                                                                       # 같은 HS6 결정 집합
        self.rule_cites = defaultdict(set)                                                                                                           # 연번별 인용 규정

        for row in repo.graph("select_rule_cites"):                                                                                                  # 그래프의 규정 인용 관계
            self.rule_cites[row["entry_no"]].add(row["rule"])                                                                                        # 인용한 통칙·주

    # ==============================================================
    # 연번의 판정 품목 정보: (HS6 정렬 목록, 원문 코드 목록, 모두 현행 HS 번호와 정확히 일치하는가)
    # ==============================================================
    def decided(self, entry: int) -> tuple[list[str], list[str], bool]:
        rows = [row for row in self.items[entry] if row["CD_ROLE_CD"] == "DECIDED"]                                                                  # 판정 품목만
        return (sorted({row["HS6_CD"] for row in rows}), [row["HS_CD_RAW"] for row in rows],                                                         # HS6 집합과 원문 코드
                bool(rows) and all(row["CURRENT_MATCH_CD"] == "EXACT" for row in rows))                                                              # 현행 코드표에 모두 있어야 정답으로 쓴다

    # ==============================================================
    # 결정 연번을 질문 후보로 쓸 수 있는가: 현행 상태, 검토 완료, 설명이 충분, 코드 정확 일치, 후속 관계 없음
    # ==============================================================
    def usable(self, entry: int) -> bool:
        row = self.decisions[entry]                                                                                                                  # 결정 행
        text = squeeze(row["GOODS_DESC"])                                                                                                            # 물품 설명(공백 제거)
        return (row["DCSN_STATUS_CD"] == "ACTIVE" and row["REVIEW_STATE"] != "NEEDS_REVIEW"                                                          # 검토가 필요한 결정은 정답으로 쓰지 않는다
                and 40 <= len(text) <= 700 and self.decided(entry)[2] and entry not in self.replaced)                                                # 설명 길이·코드 정확 일치·후속 관계 없음

    # ==============================================================
    # 결정들의 근거 원천 파일 ID 집합 (결정 원문 위치 기준)
    # ==============================================================
    def artifacts(self, entries: list[int]) -> list[str]:
        return sorted({self.evidence[e] for e in entries if e in self.evidence})                                                                     # 근거가 없는 연번은 V2 검사가 잡는다

    # ==============================================================
    # 결정 하나 이상을 근거로 하는 기본 후보 필드. 유형별 필드는 호출자가 덧붙인다.
    # ==============================================================
    def base(self, kind: str, entries: list[int], number: int, evidence_entries: list[int] | None = None) -> dict:
        codes: list[str] = []                                                                                                                        # 정답 HS6 (연번 순서대로 합침)
        raw: list[str] = []                                                                                                                          # 정답 HSK 원문 코드
        refs: list[str] = []                                                                                                                         # 근거 결정 번호(고시)

        for entry in entries:                                                                                                                        # 근거 결정마다 정답을 모은다
            hs6, hsk, _ = self.decided(entry)                                                                                                        # 판정 HS6·원문 코드
            codes += [code for code in hs6 if code not in codes]                                                                                     # 중복 없이 정답 코드에 추가
            raw += hsk                                                                                                                               # 원문 코드 보존
            refs.append(self.decisions[entry]["DCSN_REF_NO"] or "")                                                                                  # 결정 번호 (예: 제2015-14호)
        return {"candidate_id": f"{kind}-{number:03d}", "type": kind, "entries": entries,                                                            # 후보 기본 필드
                "evidence_entries": evidence_entries or entries,
                "expected_codes": codes, "expected_hsk_codes": raw, "decision_refs": refs,
                "evidence_artifacts": self.artifacts(evidence_entries or entries), "as_of": AS_OF, "countries": [], "rules": [],
                "expected_tariffs": [], "expected_status": "ANSWERED", "hold_expected": "NO",
                "support_scope": "SUPPORTED", "graph": None, "needed_info": [], "allowed_codes": []}

    # ==============================================================
    # LLM 에 줄 근거 설명. 사실은 이 문장 안의 값만 쓰게 한다. (공개 파일에는 싣지 않고 logs/ 에만 남긴다)
    # ==============================================================
    def brief(self, entry: int, names: dict[str, str]) -> str:
        row = self.decisions[entry]                                                                                                                  # 결정 행
        coded = ", ".join(f"{dotted(code)}({names.get(code, '')})" for code in self.decided(entry)[0])                                               # 코드와 품명
        return (f"[연번 {entry}] 품명: {row['ITEM_NM']} / 물품 설명: {squeeze(row['GOODS_DESC'])[:900]} / "                                                  # 원문 발췌 (공백 제거 상태)
                f"결정 이유: {squeeze(row['DCSN_REASON'])[:700]} / 확정 HS: {coded}")


# ==============================================================
# 단일·세트·구성품별·기타 후보: 원천에서 어휘로 1차 선별하고, 유형 확정은 독립 검토에 맡긴다.
# ==============================================================
def classification_pools(data: SourceData) -> dict[str, list[int]]:
    pools: dict[str, list[int]] = {"SINGLE": [], "SET_COMPOSITE": [], "COMPONENT": [], "OTHER": []}                                                  # 유형별 후보 연번

    for entry in sorted(data.decisions):                                                                                                             # 연번 오름차순으로 훑는다
        if not data.usable(entry):                                                                                                                   # 정답으로 쓸 수 없는 결정은 제외
            continue
        row = data.decisions[entry]                                                                                                                  # 결정 행
        name_desc = squeeze(row["ITEM_NM"]) + squeeze(row["GOODS_DESC"])                                                                             # 품명·설명
        hs6 = data.decided(entry)[0]                                                                                                                 # 판정 HS6

        if len(hs6) >= 2 and EACH_WORDS.search(name_desc + squeeze(row["DCSN_REASON"])):                                                             # 품목마다 다른 코드로 각각 분류한 결정
            pools["COMPONENT"].append(entry)
        elif len(hs6) == 1 and SET_WORDS.search(name_desc):                                                                                          # 하나의 코드로 세트·복합 전체를 분류한 결정
            pools["SET_COMPOSITE"].append(entry)
        elif len(hs6) == 1:                                                                                                                          # 물품 하나에 코드 하나
            pools["SINGLE"].append(entry)
        else:                                                                                                                                        # 코드가 여럿인데 개별 분류 표현이 없음: 정보 부족 질문의 후보
            pools["OTHER"].append(entry)
    return pools


# ==============================================================
# 관세율 후보: 한국 기본세율(A)·WTO협정세율(C)이 모두 종가세인 HS6 (Oracle). 세번마다 세율이 다른 사례도 포함한다.
# ==============================================================
def tariff_pool(repo: GoldenDatasetRepository, data: SourceData) -> dict[str, dict]:
    hs6_all = sorted(code for code, entries in data.hs6_entries.items() if any(data.usable(e) for e in entries))                                     # 실제 결정에 나온 HS6 만
    table: dict[str, dict[str, dict[str, set[str]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))                                    # HS6 -> 세번 -> 구분 -> 세율 집합
    other: set[str] = set()                                                                                                                          # 종가세가 아닌 행이 있는 HS6

    for start in range(0, len(hs6_all), 200):                                                                                                        # 200개씩 조회
        rows = repo.sql("select_kor_tariff", {"AS_OF": AS_OF, "HS6_JSON": json.dumps(hs6_all[start:start + 200])})

        for row in rows:                                                                                                                             # 세율 행을 구조로 묶는다
            if row["COMPONENT_KIND"] != "AD_VALOREM" or row["RATE_PERCENT"] is None:                                                                 # 종량세·복합세는 비교 대상에서 제외
                other.add(row["HS6_CD"])
                continue
            table[row["HS6_CD"]][row["NATIONAL_CODE"]][row["RATE_KIND_CD"]].add(percent_text(row["RATE_PERCENT"]))                                   # 세번별 세율 집합
    pool: dict[str, dict] = {}                                                                                                                       # 조건을 통과한 HS6

    for hs6, codes in table.items():                                                                                                                 # 모든 세번이 A·C 를 가진 HS6 만 채택
        if hs6 in other or not 1 <= len(codes) <= 6 or any(set(kinds) != {"A", "C"} for kinds in codes.values()):
            continue
        pool[hs6] = {"national_codes": sorted(codes),                                                                                                # 세번 목록
                     "basic_A": {code: sorted(kinds["A"]) for code, kinds in sorted(codes.items())},                                                 # 기본세율
                     "wto_C": {code: sorted(kinds["C"]) for code, kinds in sorted(codes.items())},                                                   # WTO협정세율
                     "multi": len({(tuple(sorted(k["A"])), tuple(sorted(k["C"]))) for k in codes.values()}) > 1}                                     # 세번마다 세율이 다른가
    return pool


# ==============================================================
# 그래프 후보: Oracle 원천에서 정답 연번을 계산한다. 규정은 Neo4j 관계와 Oracle 본문을 함께 확인한다.
# ==============================================================
def graph_pool(data: SourceData) -> dict[str, list[dict]]:
    pool: dict[str, list[dict]] = {name: [] for name, _ in GRAPH_TARGETS}                                                                            # 탐색 종류별 후보
    by_token: dict[str, set[int]] = defaultdict(set)                                                                                                 # 종전공문 토큰 -> 연번

    for entry, tokens in data.prior_by_entry.items():                                                                                                # 토큰을 인용한 결정 모음
        for token in tokens:
            by_token[token].add(entry)

    for entry in sorted(data.decisions):                                                                                                             # 시작 결정마다 이웃 계산
        if not data.usable(entry):                                                                                                                   # 시작 결정은 정답으로 쓸 수 있어야 한다
            continue
        shared = sorted(token for token in data.prior_by_entry[entry] if len(by_token[token]) > 1)                                                   # 다른 결정이 같이 인용한 토큰
        near = sorted(set().union(*(by_token[t] for t in shared)) - {entry}) if shared else []                                                       # 재변경 후보 연번

        if 2 <= len(near) <= 8 and not any(e in data.replaced for e in near):                                                                        # 탐색 상한(10)보다 작고 후속 관계가 섞이지 않는 사례
            pool["reclassification"].append({"start": entry, "entries": near, "key": shared})
        hs6 = data.decided(entry)[0]                                                                                                                 # 판정 HS6
        same = sorted(set().union(*(data.hs6_entries[code] for code in hs6)) - {entry}) if len(hs6) == 1 else []                                     # 같은 HS6 로 결정한 다른 사례

        if 2 <= len(same) <= 8:                                                                                                                      # 너무 흔한 코드는 제외
            pool["same_hs6"].append({"start": entry, "entries": same, "key": hs6[0]})
    by_rule: dict[str, set[int]] = defaultdict(set)                                                                                                  # 규정 -> 인용 연번

    for entry, rules in data.rule_cites.items():                                                                                                     # 규정 인용 관계를 뒤집는다
        for rule in rules:
            by_rule[rule].add(entry)

    for rule, entries in sorted(by_rule.items()):                                                                                                    # 인용 결정이 3~9개인 규정만
        starts = [e for e in sorted(entries) if data.usable(e) and quoted_in_text(data, e, rule)]                                                    # 본문에도 규정이 적힌 시작 결정

        if 3 <= len(entries) <= 9 and starts:                                                                                                        # 정답 개수와 본문 일치 확인
            pool["same_rule"].append({"start": starts[0], "entries": sorted(entries - {starts[0]}), "key": rule})
    headings: dict[str, set[int]] = defaultdict(set)                                                                                                 # 4자리 호 -> 하위 코드로 판정된 결정

    for entry, rows in data.items.items():                                                                                                           # 현행 코드로 판정된 품목의 코드 앞 4자리
        for row in rows:
            if row["CD_ROLE_CD"] == "DECIDED" and row["CURRENT_MATCH_CD"] == "EXACT":
                headings[re.sub(r"\D", "", row["HS_CD_RAW"] or "")[:4]].add(entry)

    for heading, entries in sorted(headings.items()):                                                                                                # 정답 연번이 3~8개인 호
        if 3 <= len(entries) <= 8 and len(heading) == 4:
            pool["hs_hierarchy"].append({"start": None, "entries": sorted(entries), "key": heading})
    return pool


# ==============================================================
# 결정 본문(공백 제거)에 규정 표기(공백 제거)가 적혀 있는가
# ==============================================================
def quoted_in_text(data: SourceData, entry: int, rule: str) -> bool:
    row = data.decisions[entry]                                                                                                                      # 결정 행
    return squeeze(rule) in squeeze(row["DCSN_REASON"]) + squeeze(row["GOODS_DESC"])                                                                 # 본문이 규정을 직접 적었는가


# ==============================================================
# 문항 하나의 공통 필드 사전 (결정 연번이 없는 관세율·보류 문항용)
# ==============================================================
def plain_candidate(kind: str, number: int) -> dict:
    return {"candidate_id": f"{kind}-{number:03d}", "type": kind, "entries": [], "evidence_entries": [], "expected_codes": [],                       # 빈 기본값
            "expected_hsk_codes": [], "decision_refs": [], "evidence_artifacts": [], "as_of": AS_OF, "countries": [], "rules": [],
            "expected_tariffs": [], "expected_status": "ANSWERED", "hold_expected": "NO", "support_scope": "SUPPORTED",
            "graph": None, "needed_info": [], "allowed_codes": [], "discrimination": "NONE", "expected_result": "NONE"}


# ==============================================================
# 모든 유형의 후보와 정답 사실을 만든다 (읽기 전용, API 없음).
# 반환: (유형별 후보, 후보 풀 크기 요약, 원천 자료, HS6 품명)
# ==============================================================
def build_candidates(repo: GoldenDatasetRepository) -> tuple[dict[str, list[dict]], dict, SourceData, dict[str, str]]:
    data = SourceData(repo)                                                                                                                          # 원천 자료를 한 번 읽는다
    pools = classification_pools(data)                                                                                                               # 분류 유형의 연번 후보
    tariffs = tariff_pool(repo, data)                                                                                                                # 관세율 후보
    graphs = graph_pool(data)                                                                                                                        # 그래프 후보
    need = sorted({code for entries in pools.values() for e in entries for code in data.decided(e)[0]} | set(tariffs))                               # 품명을 읽을 HS6
    names = hs_names(repo, need)                                                                                                                     # HS6 -> 품명 (코드표 존재 확인 겸용)
    out: dict[str, list[dict]] = {kind: [] for kind in QUESTION_TYPES}                                                                               # 유형별 후보 목록

    for kind, label in (("SINGLE", "SINGLE"), ("SET_COMPOSITE", "SET"), ("COMPONENT", "COMPONENT")):                                                 # 연번 하나가 후보 하나인 유형
        for number, entry in enumerate(stable_order(pools[kind], lambda e: e)[:want(kind)], 1):                                                      # 해시 순서로 필요한 수만
            cand = data.base(kind, [entry], number)                                                                                                  # 정답 사실
            cand["discrimination"] = label                                                                                                           # 기대 판별 유형 (독립 검토가 원문과 대조)
            cand["expected_result"] = "MULTIPLE" if kind == "COMPONENT" else "SINGLE"                                                                # 평가기의 정답 개수 구분
            cand["brief"] = data.brief(entry, names)                                                                                                 # LLM 입력 근거
            out[kind].append(cand)
    by_heading: dict[str, list[int]] = defaultdict(list)                                                                                             # 4자리 호 -> 단일 분류 연번

    for entry in stable_order(pools["SINGLE"], lambda e: e):                                                                                         # 같은 호 안의 서로 다른 소호 쌍을 만든다
        by_heading[data.decided(entry)[0][0][:4]].append(entry)
    pairs: list[tuple[int, int]] = []                                                                                                                # (첫 결정, 같은 호의 다른 소호 결정)

    for group in by_heading.values():
        other = [e for e in group[1:] if data.decided(e)[0] != data.decided(group[0])[0]]                                                            # 소호가 다른 결정
        if other:
            pairs.append((group[0], other[0]))

    for number, (first, second) in enumerate(stable_order(pairs, lambda p: p[0])[:want("COMPARISON")], 1):                                           # 필요한 수만
        cand = data.base("COMPARISON", [first, second], number)                                                                                      # 두 결정의 정답을 합친 사실
        cand["discrimination"] = "COMPARISON"                                                                                                        # 비교 문항
        cand["expected_result"] = "MULTIPLE"                                                                                                         # 두 코드가 정답
        cand["brief"] = data.brief(first, names) + "\n" + data.brief(second, names)                                                                  # 두 결정의 근거
        out["COMPARISON"].append(cand)
    chosen = stable_order(sorted(tariffs), lambda c: c)                                                                                              # 관세율 후보 순서
    ordered = [c for c in chosen if tariffs[c]["multi"]][:3] + [c for c in chosen if not tariffs[c]["multi"]]                                        # 세번마다 세율이 다른 사례를 3개까지 앞에 둔다

    for number, hs6 in enumerate(ordered[:want("HS_TARIFF")], 1):                                                                                    # 필요한 수만
        info = tariffs[hs6]                                                                                                                          # 세번·세율
        cand = plain_candidate("HS_TARIFF", number)                                                                                                  # 결정 연번 없이 코드와 세율이 정답
        cand.update({"expected_codes": [hs6], "expected_hsk_codes": info["national_codes"], "countries": ["KOR"],
                     "expected_tariffs": [{"territory": "KOR", "hs6": hs6, "as_of": AS_OF, "national_codes": info["national_codes"],
                                           "basic_A": info["basic_A"], "wto_C": info["wto_C"]}],
                     "multi_code_expected": info["multi"],
                     "brief": f"HS {dotted(hs6)}({names.get(hs6, '')}) 한국 수입 기준일 {AS_OF}: " + "; ".join(
                         f"세번 {code} 기본세율 {'/'.join(info['basic_A'][code])} WTO협정세율 {'/'.join(info['wto_C'][code])}" for code in info["national_codes"])})
        out["HS_TARIFF"].append(cand)
    cited = [(e, rule) for e in sorted(data.rule_cites) if data.usable(e) for rule in sorted(data.rule_cites[e]) if quoted_in_text(data, e, rule)]   # 본문에도 규정이 적힌 결정

    for number, (entry, rule) in enumerate(stable_order(cited, lambda p: p[0])[:want("RULE")], 1):                                                   # 필요한 수만
        cand = data.base("RULE", [entry], number)                                                                                                    # 결정의 정답
        cand.update({"rules": [rule], "discrimination": "RULE", "expected_result": "SINGLE" if len(cand["expected_codes"]) == 1 else "MULTIPLE"})    # 인용한 통칙·주
        cand["brief"] = data.brief(entry, names) + f" / 인용 규정: {rule}"                                                                               # LLM 입력 근거
        out["RULE"].append(cand)
    number = 0                                                                                                                                       # 보류 문항 번호

    for (code, label), hs6 in zip((("TWN", "대만"), ("USA", "미국")), stable_order(sorted(tariffs), lambda c: "f" + c)):                                 # 관세율 미지원 국가 두 곳
        number += 1
        cand = plain_candidate("WITHHOLD", number)                                                                                                   # 외국 관세율 보류 문항
        cand.update({"expected_codes": [hs6], "countries": [code], "expected_status": "WITHHELD", "hold_expected": "YES",
                     "support_scope": "FOREIGN_TARIFF_NOT_SUPPORTED", "withhold_reason": "FOREIGN_TARIFF_NOT_SUPPORTED",
                     "brief": f"HS {dotted(hs6)}({names.get(hs6, '')}) 물품을 {label}({code})로 수출할 때의 관세율. 이 시스템은 한국 수입 관세율만 지원하며 {label} 관세율 자료는 이용 대상이 아니다."})
        out["WITHHOLD"].append(cand)

    unused = [e for e in pools["COMPONENT"] if e not in {c["entries"][0] for c in out["COMPONENT"]}]                                                 # 구성품별 문항에 쓰지 않은 다중 코드 결정도 정보 부족 후보로 쓴다

    for entry in stable_order(pools["OTHER"] + unused, lambda e: e)[:4]:                                                                             # 코드가 여럿으로 갈리는 결정: 정보 부족 보류 문항
        number += 1
        cand = data.base("WITHHOLD", [entry], number)                                                                                                # 결정의 판정 코드를 허용 후보로 기록
        cand.update({"expected_status": "WITHHELD", "hold_expected": "PARTIAL", "withhold_reason": "INSUFFICIENT_INFORMATION",
                     "allowed_codes": cand["expected_codes"], "expected_codes": [], "discrimination": "NONE", "expected_result": "CONDITIONAL"})     # 단정하지 않고 후보와 필요 정보를 안내
        cand["brief"] = data.brief(entry, names) + " / 질문에는 품명만 쓰고 코드를 가르는 세부 조건은 일부러 뺀다"                                                            # 부족한 질문을 만들 근거
        out["WITHHOLD"].append(cand)
    number = 0                                                                                                                                       # 그래프 후보 번호
    relation = {"reclassification": "TCA_CITES_PRIOR", "same_hs6": "TCA_IN_HS6", "same_rule": "TCA_CITES_RULE", "hs_hierarchy": "TCA_PARENT_OF"}     # 탐색이 따라가는 관계

    for name, target in GRAPH_TARGETS:                                                                                                               # 종류별로 필요한 후보 수(여유 포함)를 고른다
        for item in stable_order(graphs[name], lambda g: f"{name}{g['start']}{g['key']}")[:want("GRAPH", target)]:
            number += 1
            starts = [item["start"]] if item["start"] else []                                                                                        # 시작 결정(HS 계층은 시작 코드)
            cand = data.base("GRAPH", starts, number, evidence_entries=starts + item["entries"])                                                     # 근거는 시작 결정과 정답 결정 전체
            cand.update({"expected_codes": [], "discrimination": "NONE", "expected_result": "NONE",
                         "graph": {"traversal": name, "relation": relation[name], "start_entry": item["start"],
                                   "expected_entries": item["entries"], "key": item["key"],
                                   "relation_kind": {"reclassification": "종전공문 인용 관계(TCA_CITES_PRIOR, 그래프에서 탐색 가능)", "same_hs6": "같은 HS6 판정 관계(TCA_IN_HS6)",
                                                     "same_rule": "같은 통칙·주 인용 관계(TCA_CITES_RULE)", "hs_hierarchy": "HS 계층 관계(TCA_PARENT_OF)"}[name],
                                   "not_used": "같은 고시 번호 소속 관계는 그래프 관계가 아니라 정답으로 쓰지 않음"}})
            cand["brief"] = (f"탐색: {name} / 연결 키: {item['key']} / 시작 결정: {item['start']} / 정답 연번(Oracle 계산): {item['entries']}"
                             + (f" / 시작 결정 요약: {data.brief(item['start'], names)}" if item["start"] else ""))
            out["GRAPH"].append(cand)
    summary = {"decisions": len(data.decisions), "pool_sizes": {key: len(value) for key, value in pools.items()},
               "tariff_pool": len(tariffs), "graph_pool": {key: len(value) for key, value in graphs.items()},
               "names_found": len(names)}                                                                                                            # 후보 풀 크기 (PLAN 출력용)
    return out, summary, data, names


# ==============================================================
# 그래프에서 읽은 한국 관세율을 세번별 기본세율·WTO협정세율 사전으로 바꾼다 (기준일에 유효한 종가세만)
# ==============================================================
def graph_rates(rows: list[dict]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    seen: dict[str, dict[str, set[str]]] = {"A": defaultdict(set), "C": defaultdict(set)}                                                            # 구분 -> 세번 -> 세율 집합

    for row in rows:                                                                                                                                 # 세번 노드마다 세율 JSON 을 해석
        for rate in json.loads(row["rates_json"] or "[]"):
            if rate["rate_kind_cd"] in seen and rate["valid_start_date"] <= AS_OF <= rate["valid_end_date"]:
                for part in rate["components"]:
                    if part["component_kind"] == "AD_VALOREM":                                                                                       # 종가세만 비교
                        seen[rate["rate_kind_cd"]][row["national_code"]].add(percent_text(part["rate_percent"]))
    return ({k: sorted(v) for k, v in sorted(seen["A"].items())}, {k: sorted(v) for k, v in sorted(seen["C"].items())})


# ==============================================================
# 후보 하나의 정답 사실을 원천과 다시 대조해 검사 결과 사전을 반환한다 (모두 True 여야 VERIFIED).
# graph_cache 는 같은 관계를 반복 조회하지 않으려는 호출자 소유의 사전이다.
# ==============================================================
def verify_candidate(repo: GoldenDatasetRepository, data: SourceData, names: dict[str, str], cand: dict, graph_cache: dict) -> dict[str, bool]:
    checks: dict[str, bool] = {}                                                                                                                     # 검사 이름 -> 통과 여부
    cites = cand["evidence_entries"]                                                                                                                 # 근거로 인용한 결정 연번 전체

    if cites:                                                                                                                                        # 결정을 근거로 쓰는 문항
        checks["V2_decision_evidence_exists"] = all(e in data.evidence for e in cites)                                                               # 모든 인용 결정에 근거 위치가 있다

    if cand["entries"] and cand["type"] != "GRAPH":                                                                                                  # 분류 문항은 정답 코드가 원천 품목과 같아야 한다
        original = sorted({c for e in cand["entries"] for c in data.decided(e)[0]})                                                                  # Oracle 에서 다시 읽은 판정 HS6
        checks["V1_codes_match_oracle"] = sorted(cand["expected_codes"] or cand["allowed_codes"]) == original and all(data.decided(e)[2] for e in cand["entries"])
    codes = cand["expected_codes"] or cand["allowed_codes"]                                                                                          # 코드표에서 확인할 코드

    if codes:                                                                                                                                        # 코드가 있는 문항은 현행 HS 코드표 존재를 확인
        checks["V3_codes_in_hs_table"] = all(code in names or code in hs_names(repo, [code]) for code in codes)

    if cand["expected_tariffs"]:                                                                                                                     # 관세율은 Neo4j 값과도 같아야 한다
        entry = cand["expected_tariffs"][0]                                                                                                          # 한국 세율 기대값
        found_a, found_c = graph_rates(repo.graph("select_tariff_rates", {"hs6_list": [entry["hs6"]]}))                                              # 그래프의 세번·세율
        checks["V4_tariff_matches_oracle_and_neo4j"] = found_a == entry["basic_A"] and found_c == entry["wto_C"]

    if cand["graph"]:                                                                                                                                # 관계 정답은 Neo4j 관계와 일치해야 한다
        graph = cand["graph"]                                                                                                                        # 탐색 사실
        start = graph["start_entry"]                                                                                                                 # 시작 결정 (HS 계층은 None)

        if graph["traversal"] == "reclassification":                                                                                                 # 같은 종전공문 토큰을 인용한 결정
            if "prior" not in graph_cache:                                                                                                           # 관계를 한 번만 읽는다
                graph_cache["prior"] = defaultdict(set)
                for row in repo.graph("select_prior_links"):
                    graph_cache["prior"][row["ref_key"]].add(row["entry_no"])
            found = set().union(*(graph_cache["prior"][key] for key in graph["key"])) - {start}
        elif graph["traversal"] == "same_hs6":                                                                                                       # 같은 HS6 로 판정한 결정
            if "hs6" not in graph_cache:
                graph_cache["hs6"] = defaultdict(set)
                for row in repo.graph("select_decided_hs6"):
                    graph_cache["hs6"][row["hs6"]].add(row["entry_no"])
            found = graph_cache["hs6"][graph["key"]] - {start}
        elif graph["traversal"] == "same_rule":                                                                                                      # 같은 통칙·주를 인용한 결정
            found = {row["entry_no"] for row in repo.graph("select_rule_entries", {"rule": graph["key"]})} - {start}                                 # 정답과 별도로 다시 읽은 Neo4j 관계
        else:                                                                                                                                        # HS 계층: 호 아래 코드로 판정한 결정
            found = {row["entry_no"] for row in repo.graph("select_hs_descendants", {"codes": [graph["key"]]})}
        checks["V5_graph_relation_matches"] = found == set(graph["expected_entries"])                                                                # 집합이 정확히 같아야 한다

    if cand.get("withhold_reason") == "FOREIGN_TARIFF_NOT_SUPPORTED":                                                                                # 외국 관세율은 정책상 NOT_USE 여야 한다
        if "usage" not in graph_cache:
            graph_cache["usage"] = {row["TERRITORY_CD"]: row["DATA_USAGE_CD"] for row in repo.sql("select_tariff_usage")}
        checks["V4_foreign_tariff_not_used"] = graph_cache["usage"].get(cand["countries"][0]) == "NOT_USE"                                           # 이용 정책 확인
    checks["V6_terms_allow_evaluation_and_redistribution"] = all(                                                                                    # 평가 이용과 재배포가 허용된 원천인가
        data.terms.get(a, {}).get("EVALUATION_ALLOWED") == 1 and data.terms.get(a, {}).get("REDISTRIBUTION_ALLOWED") == 1
        for a in cand["evidence_artifacts"])
    return checks
