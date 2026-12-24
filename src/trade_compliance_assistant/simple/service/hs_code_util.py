# 원본: simple_project_graph, sync_packages.py 로 복사
"""HS 번호를 화면에 쓰는 글자로 바꿉니다. 네 패키지의 모든 화면이 이 파일의 함수만 씁니다.

번호에서 점·하이픈·공백을 떼고 자릿수(2·4·6·10자리)를 판단한 뒤, 정해지지 않은 자리를 □ 로 채웁니다.
고시 번호는 DB 에 원문 표기(3507.90-9000)로 있고 분류 단계의 번호는 숫자만 있어, 두 꼴을 모두 받습니다.
□ 는 화면 표시 전용이라 DB 조회·내부 상태·비교에는 쓰지 않습니다. 고시·규정 원문 인용은 이 함수로 바꾸지 않습니다.
"""

import logging
import re

BLANK = "□"
CODE_FORM = re.compile(r"[0-9]{2}(?:[.\-–\s]?[0-9]{2}){0,4}")             # 두 자리씩, 사이에 점·하이픈·공백 하나까지: 3507.90-9000, 3507 90 9000
CODE_DIGITS = (0, 2, 4, 6, 10)                                     # 단계마다 정해지는 자릿수: 물품 분석, 류, 호, 소호, 한국 세번
SHOWN_CODE = re.compile(r"(?<![\d.,])(\d{4})\.(\d{2})(?:-?(\d{4})|-□{4})?(?!\.?\d|-[\d□]|\s?(?:원|%|kg))")   # 글 속 번호: 3924.10, 3924.10-0000, 3924.10-□□□□ (금액은 뺌)
RAW_CODE = re.compile(r"(?<=HS )(\d{4})(\d{2})(\d{4})?(?!\d)")        # 점 없이 쓴 번호: HS 392410
CITED = re.compile(r"(「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"\n]*\")")         # 원문을 그대로 옮긴 따옴표 안. 바꾸지 않음
QUOTED = re.compile(r"연번|고시")                                    # 고시를 인용한 문장은 번호를 줄이지 않고 빈 자리만 채움


# ==============================================================
# HS 번호를 숫자만 남긴 글자로: 3507.90-9000 → 3507909000, 3507.90-□□□□ → 350790, 0712.20 → 071220 (앞자리 0 유지)
#   반환: 숫자 글자. 빈 값이나 모두 □ 면 "". 번호 꼴이 아니거나 단계에 없는 자릿수면 None
#   앞자리 0 이 사라졌을 수 있어 글자가 아닌 값(int)은 번호로 보지 않음
# ==============================================================
def normalize_code(code: str | None) -> str | None:
    if code is None:
        return ""
    if not isinstance(code, str):
        return None
    text: str = re.sub(r"[□.\-–\s]+$", "", code.strip())               # 이미 채운 뒤쪽 □ 를 뗌. 가운데 □ 는 잘못된 번호로 남음

    if text and not CODE_FORM.fullmatch(text):
        return None
    digits: str = re.sub(r"\D", "", text)
    return digits if len(digits) in CODE_DIGITS else None


# ==============================================================
# 번호를 10자리 틀로 표시: "" → □□□□.□□-□□□□, 39 → 39□□.□□-□□□□, 3924 → 3924.□□-□□□□,
# 392410 → 3924.10-□□□□, 3924100000 → 3924.10-0000
#   점·하이픈·□ 가 있는 번호도 받음. 잘못된 번호는 화면을 멈추지 않고 "번호 확인 필요(값)"로 보이고 경고 기록을 남김
# ==============================================================
def masked_code(code: str | None) -> str:
    digits: str | None = normalize_code(code)

    if digits is None:
        logging.getLogger(__name__).warning("표시할 수 없는 HS 번호: %r", code)
        return f"번호 확인 필요({code})"
    filled: str = digits.ljust(10, BLANK)
    return f"{filled[:4]}.{filled[4:6]}-{filled[6:]}"


# ==============================================================
# 세율표의 국가 세번 표시: 10자리면 8483.10-1000. 나라마다 8·11자리 세번도 있어 10자리가 아니면 받은 글자 그대로
# ==============================================================
def full_code(national: str | None) -> str:
    return masked_code(national) if len(normalize_code(national) or "") == 10 else str(national or "")


# ==============================================================
# 화면 글 속 번호를 현재 단계의 자릿수까지만 보이게 바꿈
#   입력: 글, 현재 단계에서 정해진 자릿수(2·4·6·10). 고시를 인용한 문장은 번호를 줄이지 않고 빈 자리만 □ 로 채움
#   "제3924호"처럼 관세율표 호의 이름을 부르는 말과 따옴표 안의 원문은 바꾸지 않음
# ==============================================================
def mask_text(text: str, digits: int) -> str:
    def mask(part: str) -> str:
        limit: int = 10 if QUOTED.search(part) else digits
        shorten = lambda found: masked_code("".join(piece or "" for piece in found.groups())[:limit])
        pieces: list[str] = CITED.split(part)                          # 짝수 번째가 따옴표 밖
        return "".join(piece if index % 2 else RAW_CODE.sub(shorten, SHOWN_CODE.sub(shorten, piece)) for index, piece in enumerate(pieces))

    sentences: list[str] = re.split(r"(?<=[.!?。])(?=\s)|(?<=\n)", text)
    return "".join(mask(part) for part in sentences)
