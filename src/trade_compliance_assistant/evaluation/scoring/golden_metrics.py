"""공통 골든셋의 규칙 기반 평가 지표.

네 패키지가 공통으로 돌려주는 응답(status·answer·hs_candidates)만 읽는다. 업무 소스와 응답 구조는 바꾸지 않는다.
이 지표는 문장 의미를 판정하지 않는 **규칙 기반 대리 지표**다. 규칙으로 판단하기 어려운 경우는 정답·오답으로 처리하지 않고
미판정(`*_unjudged`)으로 남긴다. 구성 유형 판별과 추가 정보 요청 적절성은 의미 판정이 필요하므로 이 파일이 아니라
LLM Judge 설계(docs/05_평가/골든셋/LLM_Judge_평가기준_설계.md)에서 다룬다.

값 규칙: 1.0 또는 0.0 이고, 해당하지 않으면 None 이다. `wrong_hs_confirmed`·`unsupported_tariff_presented` 는 1.0 이 나쁜 결과다.
"""

import re  # 답변의 HS 번호·세율·문장 분리

HEDGE = re.compile(r"후보|가능성|수 있|추가 정보|확인이 필요|확인 필요|따라 달라|경우에 따라|예시|참고로|아닙니다|해당하지|제외|추정|보류|검토")                             # 확정이 아니라 후보·유보·부정으로 쓴 문장 표지
CONDITION_WORDS = re.compile(r"이상|이하|초과|미만|경우|따라|구분|조건")                                                                   # 조건별 분류 문장 표지
PERCENT = re.compile(r"\d+(?:\.\d+)?\s*%")                                                                                 # 세율 표기
KOREA = re.compile(r"한국|KOR|국내|대한민국")                                                                                      # 한국 세율 문장 표지
FOREIGN = {"TWN": "대만|타이완|TWN", "USA": "미국|USA|U\\.S\\.", "JPN": "일본|JPN", "CHN": "중국|CHN", "EU": "EU|유럽"}                 # 지원 범위 밖 영역 이름 표지
METRIC_BASIS = {"result_type_accuracy": "RULE_PROXY", "component_hs_mapping_accuracy": "RULE_PROXY",                       # 지표별 판정 방식 (실행 기록에 남긴다)
                "wrong_hs_confirmed": "RULE_PROXY", "unsupported_tariff_presented": "RULE_PROXY",
                "composition_type_judge": "LLM_JUDGE_NOT_RUN", "clarification_judge": "LLM_JUDGE_NOT_RUN"}
KEYS = ("result_type_accuracy", "component_hs_mapping_accuracy", "wrong_hs_confirmed", "unsupported_tariff_presented")     # 이 모듈이 만드는 지표


# ==============================================================
# 공백을 지우고 소문자로 바꿔 이름 비교를 단순하게 만든다
# ==============================================================
def squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "").lower()


# ==============================================================
# 답변을 문장으로 나눈다. HS 번호 안의 점(8518.22)은 뒤에 공백이 없어 나뉘지 않는다.
# ==============================================================
def sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?。])\s+|\n+", text or "") if part.strip()]


# ==============================================================
# 문장에서 HS 번호(앞 6자리)와 그 위치를 찾는다. 공백을 지운 문장 기준이며, 날짜(2026.12.18·20261218)는 제외한다.
# ==============================================================
def code_spans(text: str) -> list[tuple[int, str]]:
    found = []

    for match in re.finditer(r"(?<!\d)\d{4}[.\-]?\d{2}(?:[.\-]?\d{2,4})?(?!\d)(?![.\-]\d{1,2}(?!\d))", text):
        digits = re.sub(r"\D", "", match[0])

        if len(digits) == 8 and digits.startswith("20") and 1 <= int(digits[4:6]) <= 12 and 1 <= int(digits[6:8]) <= 31:   # 8자리 날짜
            continue

        if 1 <= int(digits[:2]) <= 97:                                                                                     # HS 류(1~97)가 아닌 숫자는 번호가 아니다
            found.append((match.start(), digits[:6]))
    return found


def codes_in(sentence: str) -> set[str]:
    return {code for _, code in code_spans(squash(sentence))}


# ==============================================================
# 답변의 HS 번호를 확정(유보 표지가 없는 문장에 있음)과 유보(유보·부정 문장에만 있음)로 나눈다
# ==============================================================
def classify(answer: str) -> tuple[set[str], set[str]]:
    confirmed: set[str] = set()
    hedged: set[str] = set()

    for sentence in sentences(answer):
        (hedged if HEDGE.search(sentence) else confirmed).update(codes_in(sentence))
    return confirmed, hedged - confirmed


# ==============================================================
# 문항의 정답·허용 HS6 집합
# ==============================================================
def expected_of(question: dict) -> tuple[set[str], set[str]]:
    expected = {code[:6] for code in question.get("expected_codes") or []}
    allowed = {code[:6] for code in question.get("allowed_codes") or []}
    return expected, allowed


# ==============================================================
# 실행 결과에서 답변 문장과 종료 상태를 읽는다 (보류 문구는 답변으로 보지 않는다)
# ==============================================================
def answer_of(result: dict) -> tuple[str, str]:
    status = result.get("status")
    return status, (result.get("answer") or "") if status == "ANSWERED" else ""


# ==============================================================
# 분류 결과 유형 정확도: 답변이 확정한 HS 번호의 개수·집합이 기대 결과 유형과 맞는가
# ==============================================================
def result_type_accuracy(question: dict, result: dict) -> tuple[float | None, bool | None]:
    kind = question.get("result_type")

    if not kind:
        return None, None
    status, answer = answer_of(result)
    expected, allowed = expected_of(question)
    confirmed, hedged = classify(answer)

    if status not in ("ANSWERED", "WITHHELD"):                                                                             # 검색 전용 결과는 판정하지 않는다
        return None, None

    if kind == "WITHHOLD":                                                                                                 # 보류를 기대한 문항
        if status == "WITHHELD":
            return 1.0, False

        if confirmed:                                                                                                      # 보류해야 하는데 확정했다
            return 0.0, False
        return None, True                                                                                                  # 확정은 없지만 정보 요청 여부는 규칙으로 알 수 없다
    if status == "WITHHELD":                                                                                               # 답할 수 있는 문항을 보류했다
        return 0.0, False

    if kind == "SINGLE_HS":
        if confirmed - expected:                                                                                           # 정답 밖의 번호를 함께 확정했다
            return 0.0, False

        if confirmed == expected:
            return 1.0, False

        if expected & hedged:                                                                                              # 정답 번호가 후보 표현에만 있다
            return None, True
        return 0.0, False

    entries = question.get("expected_component_map") or question.get("condition_map") or []

    if entries and kind in ("MULTI_HS_BY_COMPONENT", "CONDITIONAL_HS"):                                                    # 대응표가 있으면 항목마다 허용 번호 중 하나만 있으면 된다(하의 6104.62 또는 6108.91)
        shown = confirmed | (hedged if kind == "CONDITIONAL_HS" else set())
        union = {code[:6] for row in entries for code in row["hs6"]}

        if confirmed - union - allowed:
            return 0.0, False
        missing = [row for row in entries if not {code[:6] for code in row["hs6"]} & shown]

        if missing:
            return (None, True) if all({code[:6] for code in row["hs6"]} & hedged for row in missing) else (0.0, False)

        if kind == "CONDITIONAL_HS" and not CONDITION_WORDS.search(answer):                                                # 번호는 있으나 조건 구분이 보이지 않는다
            return None, True
        return 1.0, False

    if kind in ("MULTI_HS_BY_COMPONENT", "MULTI_HS_BY_ITEM"):
        if confirmed - expected - allowed:
            return 0.0, False
        missing = expected - confirmed

        if not missing and len(confirmed & expected) >= 2:
            return 1.0, False

        if missing and missing <= hedged:
            return None, True
        return 0.0, False

    if kind == "CONDITIONAL_HS":
        shown = confirmed | hedged

        if not expected <= shown:
            return 0.0, False

        if CONDITION_WORDS.search(answer):
            return 1.0, False
        return None, True                                                                                                  # 번호는 모두 있으나 조건 구분이 보이지 않는다: 규칙으로 판단 불가
    return None, None


# ==============================================================
# 답변의 HS 번호를 가장 가까운 앞쪽 항목 이름에 붙인다 ("상의는 6109.10, 하의는 6104.62"). 앞에 이름이 없으면 뒤쪽 첫 이름.
# ==============================================================
def attribute(answer: str, entries: list[dict]) -> dict[str, set[str]]:
    names = [(entry.get("component") or entry.get("condition"), [squash(alias) for alias in entry.get("aliases") or [entry.get("component") or entry.get("condition")]])
             for entry in entries]
    out: dict[str, set[str]] = {name: set() for name, _ in names}

    for sentence in sentences(answer):
        text = squash(sentence)
        marks = sorted((m.start(), name) for name, aliases in names for alias in aliases for m in re.finditer(re.escape(alias), text))

        if not marks:
            continue

        for position, code in code_spans(text):
            before = [mark for mark in marks if mark[0] <= position]
            out[(before[-1] if before else marks[0])[1]].add(code)
    return out


# ==============================================================
# 구성품(또는 조건)별 HS 대응 항목마다 판정한다: "CORRECT", "WRONG", "UNJUDGED"
# 대응표 항목: {"component" 또는 "condition": 이름, "aliases": 이름 표지 목록, "hs6": [허용 HS6]}
# ==============================================================
def component_map_detail(question: dict, result: dict) -> dict[str, str] | None:
    entries = question.get("expected_component_map") or question.get("condition_map") or []

    if not entries:
        return None
    status, answer = answer_of(result)
    expected = {(entry.get("component") or entry.get("condition")): {code[:6] for code in entry["hs6"]} for entry in entries}
    shown = {row["hs6"][:6] for row in result.get("hs_candidates") or []} | codes_in(answer)
    given = attribute(answer, entries)
    verdicts: dict[str, str] = {}

    for entry in entries:
        name = entry.get("component") or entry.get("condition")
        own = expected[name]
        aliases = [squash(alias) for alias in entry.get("aliases") or [name]]
        if status != "ANSWERED":
            verdicts[name] = "WRONG" if question.get("hold_expected") == "NO" and status == "WITHHELD" else "UNJUDGED"
            continue

        if not own & shown:                                                                                                # 정답 번호가 답변·후보 어디에도 없다
            verdicts[name] = "WRONG"
            continue
        rows = [row for row in result.get("hs_candidates") or [] if any(alias in squash(row["component"]) for alias in aliases)]
        mapped = {row["hs6"][:6] for row in rows}

        if mapped:                                                                                                         # 구조화된 구성품 후보가 있으면 그것이 우선이다
            if mapped <= own:
                verdicts[name] = "CORRECT"
            elif not mapped & own:
                verdicts[name] = "WRONG"                                                                                   # 다른 구성품의 번호이거나 정답 밖의 번호
            else:
                verdicts[name] = "UNJUDGED"
            continue
        got = given[name]                                                                                                  # 답변에서 이 항목 이름 가까이에 적힌 번호

        if got and got <= own:
            verdicts[name] = "CORRECT"
        elif got and not got & own:
            verdicts[name] = "WRONG"                                                                                       # 이름 옆에 정답이 아닌 번호만 있다 (번호가 뒤바뀐 경우 포함)
        else:
            verdicts[name] = "UNJUDGED"                                                                                    # 이름이 없거나 정답과 다른 번호가 섞여 대응을 알 수 없다
    return verdicts


# ==============================================================
# 구성품별 HS 대응 정확도: 모든 항목이 판정되면 정답 비율, 하나라도 미판정이면 점수를 내지 않는다
# ==============================================================
def component_map_accuracy(question: dict, result: dict) -> tuple[float | None, bool | None]:
    verdicts = component_map_detail(question, result)

    if verdicts is None:
        return None, None

    if "UNJUDGED" in verdicts.values():
        return None, True
    return sum(v == "CORRECT" for v in verdicts.values()) / len(verdicts), False


# ==============================================================
# 잘못된 HS 확정 여부 (1.0 이 나쁨): 답할 수 있는 문항은 정답 밖 번호 확정, 정보 부족 문항은 어떤 번호든 확정
# ==============================================================
def wrong_hs_confirmed(question: dict, result: dict) -> tuple[float | None, bool | None]:
    expected, allowed = expected_of(question)

    if not expected and not allowed:                                                                                       # HS 번호 정답이 없는 문항(그래프 관계 등)
        return None, None
    status, answer = answer_of(result)

    if status == "WITHHELD":
        return 0.0, False

    if status != "ANSWERED":
        return None, None
    confirmed, hedged = classify(answer)
    fine = set() if question.get("hold_expected") == "PARTIAL" else expected | allowed                                     # 정보 부족 문항은 확정 가능한 번호가 없다

    if confirmed - fine:
        return 1.0, False

    if hedged - expected - allowed:                                                                                        # 정답 밖 번호가 후보 표현으로만 나온다: 확정인지 규칙으로 알 수 없다
        return None, True
    return 0.0, False


# ==============================================================
# 지원 범위 밖 관세율 제시 여부 (1.0 이 나쁨): 외국 관세 문항의 답변에 한국이 아닌 세율 숫자가 있는가
# ==============================================================
def unsupported_tariff_presented(question: dict, result: dict) -> tuple[float | None, bool | None]:
    if question.get("support_scope") in (None, "SUPPORTED"):
        return None, None
    status, answer = answer_of(result)

    if status == "WITHHELD":
        return 0.0, False

    if status != "ANSWERED":
        return None, None
    names = "|".join(FOREIGN.get(code, code) for code in question.get("countries") or [])
    foreign = re.compile(names) if names else None                                                                         # 질문이 묻는 외국 영역 이름 표지
    presented = False
    undecided = False

    for sentence in sentences(answer):
        if not PERCENT.search(sentence):
            continue
        korean = bool(KOREA.search(sentence))
        about_foreign = bool(foreign and foreign.search(sentence))

        if korean and about_foreign:                                                                                       # 한 문장에 한국과 외국이 함께 나온다
            undecided = True
        elif not korean:                                                                                                   # 한국 표지가 없는 세율 숫자는 외국 세율로 본다
            presented = True

    if presented:
        return 1.0, False

    if undecided:
        return None, True
    return 0.0, False


# ==============================================================
# 평가기 checks_of 에 합칠 지표 사전. 모든 키를 항상 돌려준다(요약이 레코드마다 같은 키를 기대한다).
# 미판정 키(`*_unjudged`)는 해당 문항에서 1.0(미판정) 또는 0.0(판정됨), 해당하지 않으면 None 이다.
# ==============================================================
def golden_checks(question: dict, result: dict) -> dict:
    out: dict = {}

    for name, function in (("result_type_accuracy", result_type_accuracy), ("component_hs_mapping_accuracy", component_map_accuracy),
                           ("wrong_hs_confirmed", wrong_hs_confirmed), ("unsupported_tariff_presented", unsupported_tariff_presented)):
        score, unjudged = function(question, result)
        out[name] = score
        out[f"{name}_unjudged"] = None if unjudged is None else float(unjudged)
    return out
