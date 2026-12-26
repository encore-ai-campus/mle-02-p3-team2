# 원본: simple_project_graph, sync_packages.py 로 복사
"""신고서와 사전심사 신청서에 옮길 물품 설명 문장을 검사하고 완성합니다.

물품의 특성으로 인정하는 것은 두 가지입니다. 사용자가 말한 사실과, 사용자가 고른 번호까지 이어지는 품명의 조건(고른 조건)입니다.
문장은 모델이 쓰고, 이 모듈은 두 가지에 없는 낱말·숫자가 섞이거나 안내·질문·분류 판단이 들어간 문장을 버립니다.
버린 자리는 사용자가 한 말을 말끝만 바꾸거나 고른 조건의 품명을 이어서 채웁니다. 사용자가 말한 사실과 충돌하는 조건은 쓰지 않습니다.
물품 이름 목록은 쓰지 않습니다.
"""

import re  # 문장·낱말 나누기
from difflib import SequenceMatcher  # 고친 문장이 원래 어느 항목이었는지 찾기

FIELD_ORDER = ("form", "material", "process", "use", "spec")  # 설명에 쓰는 순서
UNSURE = re.compile(r"모르|모름|몰라|확실하지|확실치|일\s*수도|것\s*같|아마|확인해\s*봐")
ASKING = re.compile(r"\?|까요|인가요|나요|알려\s*주|궁금|무엇|어떻게|뭐예요|관세율|세율|품목번호|(?<![A-Za-z])HS(?![A-Za-z])|HSK|코드")
DOUBLE_TOPIC = re.compile(r"^\S+[은는]\s+(?=\S+[은는]\s)")  # "크기는 길이는 20cm" → "길이는 20cm"
PURPOSE = re.compile(r"하려고|하려는|할까|싶|예정|부탁|안녕")  # 상담 목적이나 인사
YES = re.compile(r"^\s*(?:네|예|응|맞|그래|그렇)")  # 상담 질문에 그렇다고 답함
NEGATIVE = re.compile(r"아니|아님|않|없(?![애앤앰앴])|못|(?<![가-힣])안\s(?!에|쪽|으로)|미포함|제외|무첨가")
# 신고 자료에 들어가면 안 되는 말: 안내·요청·주의, 분류 판단
GUIDANCE = re.compile(r"확인|문의|주의|바랍|바람|필요|하세요|주세요|해야|권장|예상|추정|가능성|것으로 보")
LEGAL = re.compile(r"품목번호|품목분류|세번|관세|세율|통칙|분류|해당함|제\s*\d+\s*(?:호|류|부)|(?<![A-Za-z])HSK?(?![A-Za-z])|\d{4}\.\d{2}")
# 어떤 물품에나 쓰는 서술 낱말. 재질·구조·성분을 뜻하는 말은 넣지 않음
WRITING = ("물품", "품목", "제품", "작동", "원리", "해당", "재질", "소재", "재료", "원료", "원재료", "성분", "함량", "비율", "형태", "형상", "모양", "구조", "구성", "구성품", "용도", "기능",
           "목적", "방식", "방법", "공정", "규격", "크기", "용량", "중량", "무게", "치수", "상태", "포장", "제작", "제조", "생산", "가공", "사용", "이용",
           "이루어", "이뤄", "구비", "포함", "함유", "갖춘", "갖춤", "가지", "있음", "없음", "위하여", "위해", "위한", "통해", "통하여", "의해", "의하여",
           "대한", "따라", "경우", "각각", "또는", "그리고", "본", "각", "약", "총", "수", "것", "등", "및", "자", "데", "때", "후", "시")
ENDING = re.compile(r"(?:으로서|으로써|로서|로써|으로|에서|에게|하기|되기|하여|되어|하며|되며|이며|이고|하는|되는|된|한|할|될|함|됨|임|인|있는|없는|있음|없음|"
                    r"부터|까지|마다|씩|긴|김|겨|감|로|은|는|이|가|을|를|의|에|와|과|도|만|용|제|형|식|들|며|고|음|기|던|했|었|았|였|하|되|지|않|아니)*")


# ==============================================================
# 사용자가 확실하게 말한 구절만: 질문·모른다는 말·안내 제목은 뺌
#   상담 질문은 괄호로 들어오며, "네"라고 답한 질문만 사실로 봄. 반환: (그렇다고 한 말, 아니라고 한 말)
# ==============================================================
def said_clauses(source: str) -> tuple[str, str]:
    plain: list[str] = []
    negative: list[str] = []

    for line in (source or "").splitlines():
        line = line.strip().removeprefix("-").strip()

        if not line or line.startswith("["):
            continue
        asked = re.match(r"\((.*\?)\)\s*(.*)", line)

        if asked:  # 묻는 말은 사용자가 한 말이 아님
            line = f"{asked[1].rstrip('?')}. {asked[2]}" if YES.match(asked[2]) else asked[2]
        elif ":" in line and line.partition(":")[0].endswith("사실"):  # "추가 사실: ..."
            line = line.partition(":")[2]

        for clause in re.split(r"(?<!\d)[.,](?!\d)|(?<=[.!?])\s+|(?<=지만)\s+|(?<=는데)\s+|(?<=고)\s+", line):

            if not clause or not clause.strip() or UNSURE.search(clause) or (ASKING.search(clause) and not (asked and YES.match(asked[2]))):
                continue
            (negative if NEGATIVE.search(clause) else plain).append(clause.strip())
    return "\n".join(plain), "\n".join(negative)


# ==============================================================
# 고른 번호까지 이어지는 품명을 설명에 쓸 조건으로 다듬음. levels: [(단계, 품명)]
#   제외·다른 번호를 적은 괄호는 빼고, '기타'처럼 혼자서는 뜻이 없는 품명은 넣지 않음. 반환: [{label, name, text}] name 은 원래 품명
# ==============================================================
EMPTY_NAME = re.compile(r"(?:기타|그\s*밖의\s*것)?")
BRACKET = re.compile(r"\s*[(\[][^()\[\]]*(?:제외|제\s*\d+\s*(?:호|류|부))[^()\[\]]*[)\]]")


def path_conditions(levels: list[tuple[str, str]]) -> list[dict]:
    rows: list[dict] = []

    for label, name in levels:
        text: str = either(" ".join(BRACKET.sub("", name).split()).strip(" :;,."))

        if not EMPTY_NAME.fullmatch(text) and all(row["text"] != text for row in rows):  # 소호와 세번의 품명이 같으면 한 번만
            rows.append({"label": label, "name": name, "text": text})
    return rows


def conditions_text(conditions: list[dict]) -> str:
    return "\n".join(row["text"] for row in conditions)


# ==============================================================
# 낱말 하나가 말한 내용과 서술 낱말로만 이루어졌는지
# ==============================================================
def known_word(word: str, said: str) -> bool:
    if re.fullmatch(r"[A-Za-z0-9.,%~×/\-]+", word):  # 숫자·영문은 그대로 있어야 함
        return word.lower().strip(".,") in said.lower()
    position: int = 0

    while position < len(word):

        if ENDING.fullmatch(word[position:]):
            return True
        size: int = next((size for size in range(len(word) - position, 0, -1)
                          if (chunk := word[position:position + size]) in WRITING or (size > 1 and chunk in said)
                          or (size == 1 and re.search(rf"(?:^|\s){re.escape(chunk)}", said))), 0)

        if not size:
            return False
        position += size
    return True


def strange_words(text: str, said: str) -> list[str]:
    squashed: str = said + "\n" + "".join(said.split())  # 띄어쓰기가 달라도 같은 말
    return [word for word in re.findall(r"[가-힣]+|[A-Za-z0-9][A-Za-z0-9.,%~×/\-]*", text) if not known_word(word, squashed)]


def formal_end(text: str) -> bool:
    last: str = text.rstrip(" .")[-1:]
    return "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 == 16  # ㅁ 받침(~임·함·됨·음)


# ==============================================================
# 모델이 쓴 문장 하나를 신고 자료에 쓸 수 있는지. 쓸 수 없으면 이유, 있으면 빈 글
# ==============================================================
def problem(text: str, plain: str, negative: str) -> str:
    said: str = f"{plain}\n{negative}"

    if not formal_end(text):
        return "말끝"
    if (found := GUIDANCE.search(text)) and found[0] not in said:
        return "안내 문구"
    if LEGAL.search(text):
        return "분류 판단"
    if strange_words(text, said):
        return "말하지 않은 낱말"
    if strange_words(text, plain) and not NEGATIVE.search(text):  # 아니라고 한 말을 그렇다고 씀
        return "부정한 사실"
    if NEGATIVE.search(text) and not negative:
        return "말하지 않은 부정"
    return ""


# ==============================================================
# 고른 조건을 담은 문장을 쓸 수 있는지. 쓸 수 없으면 이유, 있으면 빈 글
#   허용하는 낱말: 고른 조건과 사용자가 그렇다고 한 말. "채우지 않은"처럼 부정한 조건의 낱말은 부정하는 말과 함께만 씀
# ==============================================================
CLASS_WRITING = "중 가운데 속 속하 속한 종류 일종 아닌 형태 가진 갖는 이루어진 만든 해당"
CHAINED = re.compile(r"[가-힣)]\s(?:중|가운데)(?:에서)?\s|로서의\s")                 # "~ 중 ~ 중 ~임", "~로서의 ~인"
CLAUSE_END = re.compile(r"[,;.]|(?<=[가-힣])(?:고|며|면서)\s")


def class_problem(text: str, conditions: list[dict], plain: str) -> str:
    names: str = conditions_text(conditions)
    pieces: list[str] = [piece for piece in re.split(r"[()\n,;]|(?<=[가-힣])(?:고|며)\s", names) if piece.strip()]
    positive: str = "\n".join([plain, CLASS_WRITING, *(piece for piece in pieces if not NEGATIVE.search(piece))])
    everything: str = f"{plain}\n{names}\n{CLASS_WRITING}"

    if not formal_end(text):
        return "말끝"
    if (found := GUIDANCE.search(text)) and found[0] not in everything:
        return "안내 문구"
    if (found := LEGAL.search(text)) and (re.search(r"\d", found[0]) or found[0] not in names):
        return "분류 판단"
    if CHAINED.search(text) and not CHAINED.search(f"{plain}\n{names}"):
        return "품명을 이어 붙임"
    if strange_words(text, everything):
        return "말하지도 고르지도 않은 낱말"
    for word in strange_words(text, positive):                                  # 부정한 조건에만 있는 낱말
        rest: str = CLAUSE_END.split(text[text.index(word):])[0]

        if not NEGATIVE.search(rest):
            return "부정한 조건"
    if NEGATIVE.search(text) and not NEGATIVE.search(names):
        return "고르지 않은 부정"
    if conditions and len(conditions[-1]["text"]) <= LONG_NAME and not told_already(conditions[-1]["text"], text) and not any(told_word(word, text) for word in condition_words(conditions[-1]["text"])):
        return "가장 자세한 조건이 빠짐"
    return ""


# ==============================================================
# 품명이 여러 물품을 늘어놓은 것("초콜릿과 초콜릿 과자")이면 물품 하나를 가리키도록 "또는"으로 이음
# ==============================================================
LONG_NAME = 40


def either(name: str) -> str:
    return re.sub(r"(?<=[가-힣)])(?<!이)[과와]\s(?=\S)", " 또는 ", name)


# ==============================================================
# 모델 문장을 다듬음: 늘어놓은 품명은 "또는"으로, 빠뜨린 상위 조건은 품명 그대로 앞에 붙임
#   특성은 물품 앞에, 종류는 "~로서"로 붙임. 상위 조건이 길거나 "그 밖의"로 시작하면 붙여도 물품이 더 분명해지지 않아 붙이지 않음
# ==============================================================
OTHER = re.compile(r"^기타\s*[(\[]")                                             # "기타[막대 모양의 것으로 한정한다]"는 괄호 안의 말로 견줌


def with_upper(text: str, conditions: list[dict]) -> str:
    text, last = either(text), conditions[-1]["text"]
    missing: list[str] = [row["text"] for row in conditions[:-1] if row["label"] != "류" and len(row["text"]) <= LONG_NAME
                          and last not in row["text"] and not row["text"].startswith("그 밖의") and not told_already(OTHER.sub("", row["text"]).split("ㆍ")[0], text)]
    traits, kinds = split_names(missing)
    text = " ".join([*traits, text])

    if not kinds:
        return text
    return f"{text.rstrip(' .')}. {kinds[-1]}에 속함." if ROLE.search(text) else f"{as_role(kinds[-1])}, {text}"


# ==============================================================
# 첫 문장에 없는 물품 이름을 앞에 붙임: 텀블러 → "텀블러로서 진공 플라스크임."
# ==============================================================
def with_name(text: str, name: str) -> str:
    return f"{name}임. {text}" if ROLE.search(text) else f"{as_role(name)} {text}"


ROLE = re.compile(r"[가-힣]로서[\s,]")


def as_role(name: str) -> str:
    last: int = (ord(name[-1]) - 0xAC00) % 28 if "가" <= name[-1] <= "힣" else 0
    return f"{name}{'로서' if last in (0, 8) else '으로서'}"


def condition_words(text: str) -> list[str]:
    return [word for word in re.findall(r"[가-힣]{2,}", text) if not known_word(word, "")]


def told_word(word: str, text: str) -> bool:
    return word[:max(2, len(word) - 1)] in text                                 # 조사가 달라도 같은 낱말


# ==============================================================
# 모델의 문장을 쓸 수 없을 때: 고른 조건으로 "(종류)로서, (특성) (물품)임."을 만듦. 품명에 없는 말은 더하지 않음
# ==============================================================
def path_sentence(conditions: list[dict], name: str = "") -> str:
    names: list[str] = [row["text"] for row in conditions if row["label"] != "류" and not re.search(r"제\s*\d+\s*(?:호|류|부)", row["text"])]
    names = [text for text in names if len(re.sub(r"\s*[(\[][^()\[\]]*[)\]]", "", text)) <= LONG_NAME]                  # 여러 물품을 늘어놓은 긴 품명은 어느 물품인지 알려 주지 못해 뺌
    traits, kinds = split_names(names)

    if not names or not (kinds or name.strip()):
        return ""
    traits_last: bool = bool(traits) and bool(re.search(r"\s것$", LIMIT.sub("", names[-1])))         # 맨 아래 조건이 특성이면 사용자가 말한 물품을 꾸밈
    head: str = name.strip() if name.strip() and (traits_last or not kinds) else kinds.pop()
    pieces: list[str] = PIECE.split(head)
    fitting: list[str] = [name.strip()] if name.strip() in pieces else [piece for piece in pieces if name.strip() and piece.endswith(name.strip())]
    head = fitting[0] if len(fitting) == 1 else head                            # 늘어놓은 품명 가운데 사용자가 말한 물품
    clear: list[str] = [kind for kind in kinds if f"그 밖의 {kind}" not in "\n".join(names)]     # "그 밖의 실"은 위의 품명보다 알려 주는 것이 없음
    kind: str = (clear or kinds[:1] or [""])[-1]                                # 가장 자세한 종류 하나만

    if re.fullmatch(r"부분품|부속품", kind) and len(kinds) > 1:                  # 무엇의 부분품인지
        kind = f"{kinds[0]}의 {kind}"
    upper: str = f"{as_role(kind)}, " if kind else ""
    return upper + " ".join([*traits, head]) + "임."


# ==============================================================
# 품명을 물품의 특성과 종류로 나눔: "속을 채우지 않은 것" → 특성 "속을 채우지 않은", "주방용 목제가구" → 종류
#   한정하는 괄호는 특성으로 떼고, 더 자세한 품명이 이미 알려 주는 종류는 빼서 같은 말을 되풀이하지 않음
# ==============================================================
PIECE = re.compile(r"\s또는\s|ㆍ|,\s*")
INNER = r"(?:[^()\[\]]|\([^()\[\]]*\))"                                         # 괄호 안의 글자. "막대(bar) 모양"처럼 안쪽 괄호 하나까지
LIMIT = re.compile(rf"\s*[(\[]({INNER}+?)(?:으로|로)\s*한정{INNER}*[)\]]$")


def split_names(names: list[str]) -> tuple[list[str], list[str]]:
    traits: list[str] = []
    kinds: list[str] = []

    for name in names:
        if limit := LIMIT.search(name):
            name = name[:limit.start()].strip()
            traits.append(re.sub(r"\s*것$", "", limit[1]) if limit[1].endswith("것") else f"{limit[1]}의")
        name = re.sub(r"(^|ㆍ|[한된은는]\s)그\s*밖의\s+(?!것)", r"\g<1>", name)
        name = re.sub(r"\s*(?:와|과|또는|및)\s*그\s*(?:부분품|부속품)[^,]*$", "", name)

        name = re.sub(rf"\s*[(\[]{INNER}*[)\]]$", "", name)                       # "(향기가 있는지에 상관없다)" 같은 풀이는 물품을 설명하지 않음

        if EMPTY_NAME.fullmatch(name):
            continue
        if re.search(r"\s것$", name):
            traits.append(re.sub(r"\s*것$", "", name))
        else:
            kinds.append(name)
    kinds = [kind for index, kind in enumerate(kinds) if not any(told_already(kind, later) or later in PIECE.split(kind) for later in kinds[index + 1:])]
    kinds = [kind for index, kind in enumerate(kinds) if index in (0, len(kinds) - 1) or not all(piece in kinds[0] for piece in PIECE.split(kind))]
    traits = sorted(dict.fromkeys(traits), key=lambda trait: trait.endswith("의"))                          # "막대 모양의"는 물품 이름 바로 앞에
    traits = [trait for index, trait in enumerate(traits) if not any(same_trait(trait, later) for later in traits[index + 1:])]
    return [trait for trait in traits if not any(trait in kind for kind in kinds)], kinds


# ==============================================================
# 아래 단계가 같은 특성을 더 자세히 말하는지: "출력이 50와트를 초과하는" → "출력이 750와트 이하인", "식물성 재료로 만든" → "대나무로 만든"
# ==============================================================
def same_trait(upper: str, lower: str) -> bool:
    first, other = upper.split()[0], lower.split()[0]
    return first == other and len(first) > 1 and first[-1] in "이가" or upper.endswith("로 만든") and lower.endswith("로 만든")


# ==============================================================
# "~다" 앞 글자를 "~ㅁ/음"으로. 소다·캐나다처럼 "다"로 끝나는 이름일 수 있으면 빈 글
# ==============================================================
def plain_end(last: str) -> str:
    code, final = ord(last), (ord(last) - 0xAC00) % 28

    if not final:
        return chr(code + 16) if last in "이하되니크지리르" else ""
    if final in (4, 8):                                              # ㄴ다 → ㅁ, ㄹ다 → ㄻ
        return chr(code + (12 if final == 4 else 2))
    if last in "볍겁껍럽렵롭":                                       # 가볍다 → 가벼움
        return chr(code - 17) + "움"
    return last + "음"


# ==============================================================
# 사용자가 한 말의 말끝만 신고서 말투로 바꿈
# ==============================================================
def formal(text: str) -> str:
    text = " ".join(text.split()).rstrip(" .,!")
    text = re.sub(r"(?:이고|이며)$", "임", re.sub(r"([있했었았였됐])(?:고|으며)$", r"\1음", text))  # 이어지던 말을 끝맺음

    for pattern, made in ((r"거(?:예요|에요)$", "것임"), (r"(?:이에요|예요|입니다|이야)$", "임"), (r"(?:돼요|됩니다)$", "됨"), (r"(?:해요|합니다)$", "함"), (r"써요$", "씀")):

        if re.search(pattern, text):
            return re.sub(pattern, made, text) + "."
    if found := re.search(r"([가-힣])(?:어요|아요|습니다)$", text):  # 만들었어요 → 만들었음, 만들어요 → 만듦
        return text[:found.start()] + (chr(ord(found[1]) + 2) if (ord(found[1]) - 0xAC00) % 28 == 8 else found[1] + "음") + "."
    if (found := re.search(r"([가-힣])니다$", text)) and (ord(found[1]) - 0xAC00) % 28 == 17:  # 담깁니다 → 담김
        return text[:found.start()] + chr(ord(found[1]) - 1) + "."
    if found := re.search(r"([가-힣])다$", text):                                          # 둥글다 → 둥긂, 움직인다 → 움직임, 가볍다 → 가벼움
        if made := plain_end(re.sub(r"는다$", "다", text)[-2]):
            return re.sub(r"는?다$", "", text)[:-1] + made + "."
    if (found := re.search(r"([가-힣])요$", text)) and not (ord(found[1]) - 0xAC00) % 28:  # 움직여요 → 움직임, 들어가요 → 들어감
        first, vowel = divmod((ord(found[1]) - 0xAC00) // 28, 21)
        vowel = {6: 20, 14: 13, 9: 8}.get(vowel, 18 if vowel == 4 and first in (1, 4, 10, 15) else vowel)     # ㅕ→ㅣ, ㅝ→ㅜ, ㅘ→ㅗ, 커→크
        return text[:found.start()] + chr(0xAC00 + (first * 21 + vowel) * 28 + 16) + "."
    if formal_end(text):
        return text + "."
    return text + (" 것임." if re.search(r"(?:는|만든|된|한|운)$", text) else "임.")


# ==============================================================
# 사용자가 한 말이 이미 쓴 문장에 들어 있는지: 낱말의 앞 두 글자와 숫자가 첫 낱말까지 절반 넘게, 또는 넷 중 셋 넘게 보이면 들어 있다고 봄
# ==============================================================
def told_already(fact: str, text: str) -> bool:
    marks: list[str] = [word[:2] if "가" <= word[0] <= "힣" else word for word in re.findall(r"[가-힣]{2,}|[A-Za-z0-9.%]+", fact)]
    hits: int = sum(mark in text for mark in marks)
    return bool(marks) and (marks[0] in text and hits * 2 >= len(marks) or hits * 4 >= len(marks) * 3)


# ==============================================================
# 물품 설명 한 벌. sentences: 모델 문장 [(항목, 글)], details: 항목마다 사용자가 한 말
#   conditions: 고른 번호의 조건 (충돌하는 것은 뺀 것), summary: 그 조건과 물품을 합쳐 모델이 쓴 첫 문장
#   반환: [{field, text, by}] by 는 class(고른 조건을 담음)·path(품명을 이음)·model(말한 사실로 새로 씀)·said(한 말을 그대로 옮김)
# ==============================================================
SUBJECT = re.compile(r"^(?:물품|품목|제품|품명|형태|종류)(?:의 (?:종류|형태|명칭|이름))?[은는]\s+")


def describe(sentences: list[tuple[str, str]], details: dict[str, list[str]], name: str, source: str,
             conditions: list[dict] | None = None, summary: str = "") -> list[dict]:
    plain, negative = said_clauses(source)
    plain = f"{name}\n{plain}"
    tidy: list[tuple[str, str]] = [(field, DOUBLE_TOPIC.sub("", " ".join(text.split())).rstrip(" .") + ".") for field, text in sentences if text.strip()]
    kept: list[tuple[str, str]] = [(field, text) for field, text in dict.fromkeys(tidy) if not problem(text, plain, negative)]
    rows: list[dict] = []

    if conditions:
        summary = " ".join(summary.split()).rstrip(" .") + "." if summary.strip() else ""
        fits: bool = bool(summary) and not class_problem(summary, conditions, plain)
        first: str = with_upper(summary, conditions) if fits else path_sentence(conditions, name)
        bare = lambda text: "".join(SUBJECT.sub("", text).split()).removesuffix(".").removesuffix("임")
        kept = [(field, text) for field, text in kept if not first or bare(text) != "".join(name.split())
                and not (field == "form" and told_already(SUBJECT.sub("", text), first)) and not repeats(text, first)]                      # 첫 문장이나 물품 이름만 되풀이한 것

        if first and name.strip() and not told_already(name, first) and name.strip() not in first and not any(name.strip() in text for _, text in kept):
            first = with_name(first, name.strip())
        rows += [{"field": "form", "text": first, "by": "class" if fits else "path"}] if first else []
    whole: str = " ".join([*(row["text"] for row in rows), *(text for _, text in kept)])
    said: list[str] = [" ".join(text.split()) for texts in details.values() for text in texts]

    for field in FIELD_ORDER:
        rows += [{"field": field, "text": text, "by": "model"} for found, text in kept if found == field]
        rows += [{"field": field, "text": formal(text), "by": "said"} for text in details.get(field) or []  # 문장에서 빠진 사실
                 if not told_already(text, whole) and not any(text != other and " ".join(text.split()) in other for other in said)  # 더 긴 말의 토막
                 and not UNSURE.search(text) and not ASKING.search(text)]

        if field == "form" and name and not rows:
            rows.append({"field": "form", "text": f"{name.strip()}임.", "by": "said"})
    return rows


# ==============================================================
# 사용자가 한 말 가운데 설명에 들어가지 않은 것. 빠뜨린 사실이 있는지 사용자가 볼 수 있게 화면에 알림
# ==============================================================
def left_out(rows: list[dict], source: str) -> list[str]:
    text: str = description_text(rows)
    said: list[str] = [line for part in said_clauses(source) for line in part.split("\n")]
    return [line for line in dict.fromkeys(said) if len(line) > 2 and not PURPOSE.search(line) and not told_already(line, text)]


# 첫 문장이 이미 말한 것뿐인 문장인지: "재질은 폴리에스터 100%임."
def repeats(text: str, first: str) -> bool:
    marks: list[str] = re.findall(r"[가-힣]{2,}|[A-Za-z0-9.%]+", re.sub(r"^\S+[은는]\s+", "", text.rstrip(" .")))
    marks = [mark[:2] if "가" <= mark[0] <= "힣" else mark for mark in marks if not known_word(mark, "")]
    return bool(marks) and all(mark in first for mark in marks)


def description_text(rows: list[dict]) -> str:
    return " ".join(row["text"] for row in rows)


# ==============================================================
# 사용자가 고친 글을 문장마다 항목에 다시 나눔. 그대로인 문장은 원래 항목, 고친 문장은 가장 비슷한 문장의 항목
#   닮은 문장이 없으면 바로 앞 문장의 항목 (처음이면 형태)
# ==============================================================
def sentence_fields(text: str, rows: list[dict]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    field: str = "form"

    for line in re.split(r"(?<=[.!?])\s+|\n+", text.strip()):

        if not (line := line.strip()):
            continue
        near = max(rows, key=lambda row: SequenceMatcher(None, row["text"], line).ratio(), default=None)

        if near and SequenceMatcher(None, near["text"], line).ratio() >= 0.5:
            field = near["field"]
        found.setdefault(field, []).append(line)
    return found
