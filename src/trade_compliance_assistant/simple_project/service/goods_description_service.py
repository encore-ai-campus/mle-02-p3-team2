# 원본: simple_project_graph, sync_packages.py 로 복사
"""신고서와 사전심사 신청서에 옮길 물품 설명 문장을 검사하고 완성합니다.

문장은 모델이 쓰고, 이 모듈은 사용자가 말한 사실만 남깁니다. 말하지 않은 낱말·숫자가 섞이거나 안내·질문·분류 판단이
들어간 문장은 버리고, 그 자리는 사용자가 한 말을 말끝만 바꿔 넣습니다. 물품 이름 목록은 쓰지 않습니다.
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
    if (found := re.search(r"([가-힣])요$", text)) and not (ord(found[1]) - 0xAC00) % 28:  # 움직여요 → 움직임, 들어가요 → 들어감
        first, vowel = divmod((ord(found[1]) - 0xAC00) // 28, 21)
        vowel = {6: 20, 14: 13, 9: 8}.get(vowel, 18 if vowel == 4 and first in (1, 4, 10, 15) else vowel)     # ㅕ→ㅣ, ㅝ→ㅜ, ㅘ→ㅗ, 커→크
        return text[:found.start()] + chr(0xAC00 + (first * 21 + vowel) * 28 + 16) + "."
    if formal_end(text):
        return text + "."
    return text + (" 것임." if re.search(r"(?:는|만든|된|한)$", text) else "임.")


# ==============================================================
# 사용자가 한 말이 이미 쓴 문장에 들어 있는지: 첫 낱말이 있고, 낱말의 앞 두 글자와 숫자가 절반 넘게 보이면 들어 있다고 봄
# ==============================================================
def told_already(fact: str, text: str) -> bool:
    marks: list[str] = [word[:2] if "가" <= word[0] <= "힣" else word for word in re.findall(r"[가-힣]{2,}|[A-Za-z0-9.%]+", fact)]
    return bool(marks) and marks[0] in text and sum(mark in text for mark in marks) * 2 >= len(marks)


# ==============================================================
# 물품 설명 한 벌. sentences: 모델 문장 [(항목, 글)], details: 항목마다 사용자가 한 말
#   반환: [{field, text, by}] by 는 model(문장을 새로 씀)·said(한 말을 그대로 옮김)
# ==============================================================
def describe(sentences: list[tuple[str, str]], details: dict[str, list[str]], name: str, source: str) -> list[dict]:
    plain, negative = said_clauses(source)
    plain = f"{name}\n{plain}"
    tidy: list[tuple[str, str]] = [(field, DOUBLE_TOPIC.sub("", " ".join(text.split())).rstrip(" .") + ".") for field, text in sentences if text.strip()]
    kept: list[tuple[str, str]] = [(field, text) for field, text in dict.fromkeys(tidy) if not problem(text, plain, negative)]
    whole: str = " ".join(text for _, text in kept)
    rows: list[dict] = []

    for field in FIELD_ORDER:
        rows += [{"field": field, "text": text, "by": "model"} for found, text in kept if found == field]
        rows += [{"field": field, "text": formal(text), "by": "said"} for text in details.get(field) or []  # 문장에서 빠진 사실
                 if not told_already(text, whole) and not UNSURE.search(text) and not ASKING.search(text)]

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
