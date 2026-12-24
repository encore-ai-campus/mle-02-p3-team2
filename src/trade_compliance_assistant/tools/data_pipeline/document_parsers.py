"""품목분류 변경고시 별표(PDF)와 관세율표(HWP)를 원문 전문 + 위치 목록으로 바꿉니다.

위치(location) 하나는 전문 안의 [start, end) 구간입니다.
    {"no", "kind", "locator", "start", "end", "parent", "page"}
원문에 없는 값은 만들지 않고, 찾지 못한 항목은 None 으로 둡니다.
"""

import re                                                                                                          # 고시·연번·세번과 규정 구조 표지를 확인
from datetime import date                                                                                          # 파싱한 원문 날짜를 유효한 date 객체로 변환
from pathlib import Path                                                                                           # 파일 경로 타입 표기

import pymupdf                                                                                                     # PDF 텍스트·표 추출

from .hwp_reader import read_paragraphs                                                                            # HWP 5의 저수준 스트림을 읽어 본문 문단을 얻음

# 연번 본문의 첫머리인지 확인하는 표현 (쪽 번호·목록 번호와 구분)
ENTRY_HEAD = re.compile(r"품목분류.{0,6}(?:고시|삭제|폐지)|고시제?\d{4}-\d+호")                                             # 연번 본문 첫머리 (삭제·폐지 고시 포함)
# 번호 뒤 마침표가 없는 첫머리는 본문의 숫자와 헷갈리므로 제목 바로 뒤에 고시 번호까지 있어야 인정한다.
STRICT_HEAD = re.compile(r"품목분류(?:변경고시|삭제\(폐지\)).{0,6}\d{4}-\d+호")                                            # 마침표 없는 첫머리의 조건
DELETION_HEAD = re.compile(r"품목분류삭제\(폐지\)|품목분류.{0,6}폐지고시")                                                      # 첫머리가 삭제·폐지 고시임을 알리는 표현
# 연번 본문 안의 구역 표지. 원문은 글자 사이에 공백·줄바꿈이 섞여 있다.
MARKERS = {                                                                                                        # 변경고시 본문을 의미 구역으로 나누는 원문 표지 패턴
    "description": r"물\s*품\s*(?:설\s*명|개\s*요)",
    "previous": r"변\s*경\s*전",
    "decided": r"변\s*경\s*후",
    "reason": r"(?:변\s*경|분\s*류|결\s*정|삭\s*제)\s*사\s*유",
    "apply": r"\(\s*(?:시\s*행\s*일|적\s*용\s*일)\s*\)",
    "goods_table": r"번\s*호\s*\n\s*품\s*\n?\s*명",
}
HS_CODE = re.compile(r"(?<![\d.\-])(\d{4})\.(\d{2})(?:-(\d{4}))?(?!\d)")                                           # 6자리·10자리 품목 번호 표기 패턴
PRIOR_REF = re.compile(r"(?:품목분류|검사분류|분류\d*과|세원\d*과)[가-힣\d]*-\d+호?")                                               # 선행 공문 번호 표기 후보
MEETING = re.compile(r"\d{4}년(?:도)?제\d+(?:차|회)(?:관세)?품목분류(?:위원회|협의회|실무위원회)")                                       # 회의 연도·회차·종류 표기
# 종전공문 칸·표지에 적힌 공문 번호. 부서 앞머리가 다양해 이 구간에서만 넓게 읽는다(본문 전체에 쓰면 다른 인용까지 잡힌다).
AGENCY_REF = (r"(?:서울|부산|인천공항|인천|안산|안양|수원|대구|광주|평택|마산|울산|창원|구미|천안|청주|대전|김해|양산|군산|목포|여수|제주)?(?:세관)?"                                              # 세관 부서는 세관 이름까지가 번호의 일부
              r"(?:품목분류|품목뷴류|품목품류|품목(?=\d+과)|검사분류|평가분류|분류(?=\d*과)|분석실|분석관|분석|감정|고충처리|"
              r"(?:납세|세원|조사)?심사(?:총괄|정책)?(?=과))(?:과?\d*과)?-?\d*-\d+호?")                                        # 원문의 표기 흔들림은 고치지 않고 읽는다
COLUMN_REF = re.compile(AGENCY_REF)                                                                                # 종전공문 구간 안의 번호
COLUMN_START = re.compile(r"번호품명종전공문|종전공문[:：]|폐지공문-|삭제조치[:：]")                                               # 공백 제거 본문의 종전공문 구간 시작
COLUMN_END = re.compile(r"ㅇ물품|물품설명|※상세|변경전HS|ㅇ변경")                                                             # 종전공문 구간이 끝나는 표지
# 번호 뒤 발급일: 괄호 또는 "번호호,일자)" 형식. 가운뎃점으로 이은 번호는 뒤의 일자를 함께 쓴다.
REF_DATE = (r"호?(?:·[가-힣]*\d*[가-힣]*-?\d+-?\d*호?)*"
            r"[(,](?:[A-Z]-\d\d-\d+,)?[’'‘`]?(\d{4}|\d\d)[.\-]+(\d{1,2})[.\-]+(\d{1,2})\.?\)")
PRIOR_REF_LIMIT = 500                                                                                              # TCA_CLSF_DCSN.PRIOR_REF_NO 의 글자 수 한도


# ==============================================================
# 원문은 보존하고 정규식 대조에 쓸 문자열에서 공백 문자를 제거
# ==============================================================
def squeeze(text: str) -> str:
    return re.sub(r"\s+", "", text)                                                                                # 파싱 대상 사본에서 모든 공백 문자를 제거해 원문 형식 차이를 정규식에서 무시


# ==============================================================
# 품목분류 변경고시 별표
# PDF 앞부분의 4열 표에서 연번·고시·제목·쪽을 읽음
# 목차 마지막 인덱스는 0부터 시작하며 화면과 적재용 쪽 번호는 1부터 센다.
# ==============================================================
def read_index(document: pymupdf.Document) -> tuple[dict[int, dict], int]:
    """앞부분의 목차 표: {연번: {notice, title, page}} 와 목차의 마지막 쪽(0부터)."""
    index, last_page = {}, 0                                                                                       # 연번별 목차 정보와 목차 마지막 페이지의 0 기반 인덱스

    for number, page in enumerate(document):                                                                       # PDF 쪽 순서대로 전문과 위치 오프셋 구성
        text = page.get_text()                                                                                     # 페이지 텍스트를 읽어 목차가 이어지는지 판별

        if number > 3 and ("고시번호" not in text or "비고" not in text):                                                # 목차 머리글이 사라진 뒤 페이지 번호 오인을 막고 탐색 종료
            break                                                                                                  # 목차 표지 조건이 끝난 첫 페이지에서 목차 탐색 종료

        for table in page.find_tables().tables:                                                                    # 페이지 내 표를 순회해 4열 목차 후보를 조사

            for row in table.extract():                                                                            # 표 행을 추출해 번호·고시·제목·쪽 정보를 확인

                if row and row[0] and row[0].strip().isdigit() and len(row) == 4:                                  # 번호·고시·제목·쪽으로 구성된 목차 행만 수용
                    index[int(row[0])] = {"notice": (row[1] or "").replace("\n", " ").strip(),                     # 연번을 키로 삼고 줄바꿈된 고시번호를 정리
                                          "title": " ".join((row[2] or "").split()), "page": number + 1}           # 제목 공백을 정규화하고 PDF 페이지는 1부터 기록
        last_page = number                                                                                         # 처리한 마지막 목차 페이지 인덱스를 갱신
    return index, last_page                                                                                        # 연번 인덱스와 본문 탐색 시작 기준 페이지를 함께 반환


# ==============================================================
# 고시 표기의 번호와 작은따옴표가 붙은 연월일을 분리
# 형식이 없거나 달력에 없는 날짜는 None으로 남긴다.
# ==============================================================
def notice_number_and_date(text: str) -> tuple[str | None, date | None]:
    """"2015-14호('15.4.21)" -> ('제2015-14호', 2015-04-21)."""
    flat = squeeze(text)                                                                                           # 원문 공백을 제거한 복사본에서 정형 번호와 날짜를 찾음
    number = re.search(r"(\d{4}-\d+)호", flat)                                                                      # 고시 번호의 연도-일련번호 부분 검색
    day = re.search(r"['‘’](\d{2})\.(\d{1,2})\.(\d{1,2})", flat)                                                   # 작은따옴표가 붙은 축약 연월일 검색
    published = None                                                                                               # 날짜 형식을 찾지 못하거나 유효하지 않을 때 사용할 미확인 값

    if day:                                                                                                        # 축약 날짜 표기가 있는 경우에만 달력 날짜로 변환
        try:
            published = date(2000 + int(day[1]), int(day[2]), int(day[3]))                                         # 두 자리 연도를 2000년대로 해석하고 달력 날짜 생성
        except ValueError:                                                                                         # 달력에 없는 날짜는 임의 보정하지 않고 미확인으로 유지
            published = None                                                                                       # 달력에 없는 날짜는 임의 보정하지 않고 미확인으로 유지
    return (f"제{number[1]}호" if number else None), published                                                       # 번호와 발행일을 각각 확인된 경우에만 반환


# ==============================================================
# 목차의 삭제·재변경 표시를 상태·날짜·후속 연번으로 분해
# 원문 상태를 해석하는 함수이며 DB 행을 삭제하지 않는다.
# ==============================================================
def deletion_status(title: str) -> tuple[str, date | None, str | None]:
    """목차 제목의 삭제 표시 -> (상태 코드, 일자, 재변경 연번 원문)."""

    if "삭제" not in title:                                                                                          # 제목에 삭제 근거가 없으면 활성 상태로 분류
        return "ACTIVE", None, None                                                                                # 삭제 표기가 없는 항목은 활성 상태이며 날짜·후속 번호도 없음
    day = re.search(r"삭제\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})", title)                                            # 제목의 삭제일 표기를 검색
    changed = date(int(day[1]), int(day[2]), int(day[3])) if day else None                                         # 날짜 패턴이 있으면 달력 날짜로 변환
    successors = re.findall(r"(\d+)\s*번", title) if "재변경" in title else []                                         # 재변경 문구가 있을 때만 후속 연번 후보 수집
    return ("REPLACED" if successors else "DELETED"), changed, ",".join(successors) or None                        # 후속 연번 존재 여부로 교체·삭제 상태를 구분


# ==============================================================
# 연번 본문에서 표지 순으로 다음 경계를 찾아 이름별 본문 범위를 계산
# :=로 검색 결과를 저장하며 부분 문자열 매치 위치를 원래 위치로 환산한다.
# ==============================================================
def find_sections(text: str) -> dict[str, tuple[int, int]]:
    """연번 본문에서 표지별 (시작, 끝) 구간. 표지는 정해진 순서로 처음 나오는 것을 쓴다."""
    starts, cursor = {}, 0                                                                                         # 표지별 원문 경계와 다음 검색을 시작할 문자열 위치

    for name, pattern in MARKERS.items():

        if match := re.search(pattern, text[cursor:]):                                                             # 표지 패턴을 앞선 표지 다음 위치부터 찾아 순서 보존
            starts[name] = (cursor + match.start(), cursor + match.end())                                          # 잘라낸 부분의 검색 위치를 전체 원문 오프셋으로 환산
            cursor += match.end()                                                                                  # 다음 표지는 직전 표지 뒤에서 찾아 순서 역행을 방지
    ordered = sorted(starts.items(), key=lambda item: item[1][0])                                                  # 표지 출현 오프셋 기준으로 실제 문서 순서 정렬
    sections = {}                                                                                                  # 이름별 본문 구간을 만들 결과 맵

    for position, (name, (_, body_start)) in enumerate(ordered):                                                   # 각 구간의 시작과 다음 구간 시작을 연결
        end = ordered[position + 1][1][0] if position + 1 < len(ordered) else len(text)                            # 다음 표지 또는 원문 끝을 현재 구간 끝으로 선택
        sections[name] = (body_start, end)                                                                         # 표지 뒤부터 다음 표지 전까지의 [시작, 끝) 범위 보관
    return sections                                                                                                # 추출된 표지 구간만 반환하며 없는 항목은 만들지 않음


# ==============================================================
# 표지와 앞뒤 장식 문자만 덜어낸 값 반환
# 내용이 없으면 None으로 적재해 확인된 빈 문자열과 섞지 않는다.
# ==============================================================
def clean_block(text: str) -> str | None:
    cleaned = re.sub(r"^[\s:：\-ㅇ○]+|[\sㅇ○*]+$", "", text)                                                          # 블록 가장자리 장식 문자만 걷어냄
    cleaned = re.sub(r"^HS\s*품\s*목\s*번\s*호\s*[:：]?\s*", "", cleaned)                                               # 본문 맨 앞의 번호 표지를 제거
    return cleaned or None                                                                                         # 내용이 사라진 경우 빈 문자열 대신 미확인 None 반환


# ==============================================================
# 6자리·10자리 원문 세번 표기를 정규식으로 읽고 순서대로 중복을 제거
# ==============================================================
def hs_codes_in(text: str) -> list[str]:
    """원문에 나온 순서대로의 번호 표기 (중복 제거). '8542.31' 처럼 6자리만 적힌 것도 포함."""
    found = []                                                                                                     # 정규식에서 찾은 HS 코드를 원문 출현 순서대로 임시 보관

    for match in HS_CODE.finditer(squeeze(text)):                                                                  # 공백 정규화 후 6자리 또는 10자리 세번 표기를 검색
        found.append(match[1] + "." + match[2] + (f"-{match[3]}" if match[3] else ""))                             # 포획한 조각을 원문 표기 형태로 결합
    return list(dict.fromkeys(found))                                                                              # dict 삽입 순서를 이용해 첫 출현 순서를 유지하며 중복 제거


# ==============================================================
# 종전공문 번호를 원문 출현 순서로 수집
# 종전공문 표·표지 구간은 부서 앞머리를 넓게 읽고, 그 밖의 본문은 기존 규칙(PRIOR_REF)만 쓴다.
# 구간이 없는 옛 형식은 본문 전체를 넓게 읽는다. 고시 자신의 번호는 종전공문이 아니다.
# ==============================================================
def prior_references(text: str) -> list[str]:
    flat = squeeze(text)
    blocks = []

    for start in COLUMN_START.finditer(flat):
        end = COLUMN_END.search(flat, start.end())
        blocks.append((start.end(), end.start() if end else len(flat)))
    found = [match for begin, end in blocks for match in COLUMN_REF.finditer(flat, begin, end)]

    if not found:
        found = list(COLUMN_REF.finditer(flat))
    found += list(PRIOR_REF.finditer(flat))
    references = {}

    for match in sorted(found, key=lambda item: (item.start(), -item.end())):
        name = match[0].removesuffix("호")

        # 같은 자리의 짧은 표기(부서 앞머리가 잘린 것)는 긴 표기에 이미 들어 있다.
        if "고시" not in name and not any(begin <= match.start() < end for begin, end, _ in references.values()):
            references.setdefault(name, (match.start(), match.end(), match[0]))
    return [value[2] for value in references.values()]


# ==============================================================
# 종전공문 번호 뒤에 적힌 발급일을 수집 (원문에 날짜가 없으면 빈 집합)
# 번호의 부서 일련번호는 해마다 다시 시작하므로 날짜까지 있어야 같은 공문으로 판단할 수 있다.
# ==============================================================
def reference_dates(text: str, reference: str) -> set[date]:
    flat, dates = squeeze(text), set()
    name = re.escape(reference.removesuffix("호"))

    for match in re.finditer(rf"{name}(?!\d){REF_DATE}", flat):
        year = int(match[1]) if len(match[1]) == 4 else (1900 if int(match[1]) > 60 else 2000) + int(match[1])

        try:
            dates.add(date(year, int(match[2]), int(match[3])))
        except ValueError:                                                                                         # 달력에 없는 날짜는 임의 보정하지 않는다
            continue
    return dates


# ==============================================================
# 결정 하나가 인용한 종전공문을 그래프 노드 속성으로 변환
# 번호와 전체 발급일이 모두 같아야 같은 공문이다. 날짜를 모르면 다른 결정의 공문과 합치지 않는다.
# ==============================================================
def prior_citations(decision_id: str, body: str, stored: str | None) -> list[dict]:
    references = prior_references(body) if body else [part.replace(" ", "") for part in (stored or "").split(",") if part.strip()]
    citations = {}

    for reference in references:
        number = reference.removesuffix("호")

        if not number or "고시" in number:
            continue
        issuer = re.sub(r"-\d+$", "", number).rstrip("0123456789-")

        for issued in sorted(reference_dates(body, number)) or [None]:
            key = f"{number}|{issued:%Y%m%d}" if issued else f"{number}|?|{decision_id}"
            citations[key] = {"ref_key": key, "ref_no": number, "issuer_dept": issuer,
                              "ref_label": f"{number} ({issued.isoformat() if issued else '날짜 미확인'})",
                              **({"issued_on": f"{issued:%Y%m%d}"} if issued else {})}
    return list(citations.values())


# ==============================================================
# 컬럼 한도를 넘으면 번호 중간을 자르지 않고 온전한 번호까지만 잇는다
# ==============================================================
def join_references(references: list[str]) -> str | None:
    joined = ""

    for reference in references:
        candidate = f"{joined}, {reference}" if joined else reference

        if len(candidate) > PRIOR_REF_LIMIT:
            break
        joined = candidate
    return joined or None


# ==============================================================
# 연번 전문에서 물품 설명·변경 전후 번호·이유·종전 공문을 각각 추출
# ==============================================================
def parse_entry(text: str) -> dict:
    sections = find_sections(text)                                                                                 # 연번 본문에서 설명·변경 전후·사유 구간 위치 계산
    part = {name: text[start:end] for name, (start, end) in sections.items()}                                      # 구간 오프셋으로 각 항목의 원문 부분을 잘라 맵 구성
    flat = squeeze(text)                                                                                           # 회의명과 종전 문서 번호 검색용 공백 제거 사본
    meeting = MEETING.search(flat)                                                                                 # 본문에서 첫 관세 품목분류 회의 명칭 검색
    return {
        "sections": sections,
        "description": clean_block(part.get("description", "")),
        "previous_codes": hs_codes_in(part.get("previous", "")),
        "decided_codes": hs_codes_in(part.get("decided", "")),
        "previous_text": clean_block(part.get("previous", "")),
        "decided_text": clean_block(part.get("decided", "")),
        "reason": clean_block(part.get("reason", "")),
        "apply_rule": clean_block(part.get("apply", "")),
        "meeting": meeting[0] if meeting else None,
        "prior_refs": join_references(prior_references(text)),
    }


# ==============================================================
# PDF를 하나의 전문으로 합치고 쪽·연번·품명표의 위치와 목차를 구성
# 오프셋은 Python 절단 구간과 같은 시작 포함·끝 제외 규칙을 쓴다.
# 목차 뒤에서 연번 순서대로 고시 표지를 확인하며 찾지 못한 본문을 임의로 채우지 않는다.
# ==============================================================
def parse_notice(path: str | Path) -> dict:
    """반환: {body, locations, entries, index}. entries 의 section_no 는 연번 본문의 위치 번호."""
    document = pymupdf.open(path)                                                                                  # PDF 문서를 열어 페이지 텍스트와 표를 읽음
    index, last_index_page = read_index(document)                                                                  # 목차 연번 및 본문 검색 시작 페이지 확보
    body, locations, page_ranges = "", [], []                                                                      # 전체 전문, 위치 목록, 페이지별 전문 오프셋 범위

    for number, page in enumerate(document):
        text = page.get_text() + "\n"                                                                              # 글자 없는 쪽도 위치를 남긴다
        page_ranges.append((len(body), len(body) + len(text)))                                                     # 현재 쪽 텍스트가 차지할 전문의 시작·끝 오프셋 저장
        locations.append({"no": number + 1, "kind": "PAGE", "locator": f"{number + 1}쪽", "start": len(body),       # 각 PDF 쪽을 원문 위치 레코드로 추가
                          "end": len(body) + len(text), "parent": None, "page": number + 1})
        body += text                                                                                               # 페이지 전문을 연결해 이후 위치 범위가 가리킬 기준 문자열 생성

                                                                                                                   # 연번 본문의 시작: 목차 뒤에서 "N." 다음에 고시 제목이 오는 곳을 연번 순서대로 찾는다
    starts, cursor = [], page_ranges[last_index_page][1]                                                           # 목차 마지막 페이지 끝에서 본문 연번 검색 시작

    for entry_no in sorted(index):                                                                                 # 목차의 연번 오름차순으로 본문 시작 위치를 찾음

        for match in re.finditer(rf"\n[ \t]*{entry_no}(?:[ \t]*\.|(?P<bare>[ \t]+))", body[cursor - 1:]):              # 마침표가 있거나 빈칸만 있는 연번 표기
            begin = cursor - 1 + match.start() + 1                                                                 # 검색 부분 문자열 위치를 PDF 전체 전문 오프셋으로 환산
            head = squeeze(body[cursor - 1 + match.end():cursor - 1 + match.end() + 400])[:260]                    # 후보 뒤 400자에서 공백 제거 후 앞 260자로 고시 표지 확인

            if (STRICT_HEAD if match["bare"] else ENTRY_HEAD).search(head):                                        # 숫자 목록이 아닌 해당 연번의 고시 본문만 인정
                starts.append((entry_no, begin))                                                                   # 확인된 연번과 시작 오프셋만 본문 경계 목록에 추가
                cursor = cursor - 1 + match.end()                                                                  # 다음 연번은 현재 제목 뒤에서 검색하도록 기준 이동
                break                                                                                              # 연번별 첫 유효 본문 위치만 채택

                                                                                                                   # ==============================================================
                                                                                                                   # 전문 오프셋을 포함하는 페이지의 1부터 세는 번호를 찾는 중첩 함수
                                                                                                                   # ==============================================================
    def page_of(offset: int) -> int:
        return next(number for number, (start, end) in enumerate(page_ranges, start=1) if start <= offset < end)   # 오프셋을 포함하는 첫 페이지의 1 기반 번호 반환

    entries = {}                                                                                                   # 연번을 키로 파싱 필드와 전문 위치를 보관

    for position, (entry_no, begin) in enumerate(starts):                                                          # 확인한 연번 경계를 문서 전문 범위로 변환
        end = starts[position + 1][1] if position + 1 < len(starts) else len(body)                                 # 다음 연번 시작 또는 문서 끝을 현재 본문 끝으로 사용
        text = body[begin:end]                                                                                     # 연번 범위의 실제 본문 텍스트
        first, last = page_of(begin), page_of(end - 1)                                                             # 본문 양 끝 오프셋이 속한 PDF 페이지 계산
        section_no = len(locations) + 1                                                                            # 앞서 추가된 페이지·연번 위치 다음의 새 위치 번호
        pages = f"{first}쪽" if first == last else f"{first}~{last}쪽"                                               # 본문이 걸친 쪽 범위를 표기
        locations.append({"no": section_no, "kind": "SECTION", "locator": f"연번 {entry_no} ({pages})",              # 연번 본문 범위와 페이지 표기를 위치 목록에 추가
                          "start": begin, "end": end, "parent": None, "page": None})
        parsed = parse_entry(text)                                                                                 # 구간 본문에서 분류 코드와 항목별 설명을 구조화
        parsed["deleted_in_body"] = bool(DELETION_HEAD.search(squeeze(text)[:200]))                                # 목차 제목에 없어도 본문 첫머리의 삭제를 남긴다

        if "goods_table" in parsed["sections"]:                                                                    # 품명 표지 구간이 검출된 연번에만 별도 위치 구성
            table_start = begin + parsed["sections"]["goods_table"][0]                                             # 연번 상대 오프셋을 PDF 전체 전문 위치로 변환
            locations.append({"no": len(locations) + 1, "kind": "TABLE",                                           # 해당 연번 SECTION 하위의 표 위치로 등록
                              "locator": f"연번 {entry_no} 품명·종전공문 표", "start": table_start, "end": end,
                              "parent": section_no, "page": None})
        entries[entry_no] = {**parsed, "section_no": section_no, "start": begin, "end": end, "first_page": first,  # 연번 파싱 결과를 펼쳐 위치 번호와 전문 범위를 추가
                             "last_page": last}
    return {"body": body, "locations": locations, "entries": entries, "index": index}                              # 원문과 위치·연번·목차 결과를 로더에 전달


# ==============================================================
# 관세율표: 해석에 관한 통칙, 부의 주, 류의 주
# 배열: 통칙 → "제N부" → 제목 → "주:" → 주 → "제N류" → 제목 → "주:" → 주 → "번 호"(세율표)
# 세율표 부분은 위치를 만들지 않는다 (세율은 정형 데이터로 적재한다).
# ==============================================================
PART_MARK = re.compile(r"^제(\d+)(부|류)$")                                                                           # 관세율표의 부·류 계층 경계 표기
RULE_START = re.compile(r"^([1-7])\.")                                                                             # 해석에 관한 통칙 번호 시작 표기
NOTE_START = re.compile(r"^(\d{1,2})\.")                                                                           # 번호가 붙은 부·류 주 시작 표기
NOTE_HEADS = ("주", "주:", "소호주", "소호주:", "보충주", "보충주:")                                                             # 본문에서 주 구간을 시작하는 머리말 후보


# ==============================================================
# HWP 문단을 전문으로 합쳐 통칙·부·류의 주에 해당하는 위치 관계를 구성
# 세율표는 청크용 위치에서 제외하고 원문 전문에는 유지한다.
# ==============================================================
def parse_schedule(path: str | Path) -> dict:
    """반환: {body, locations, units}. units: 청크를 만들 단위 {no, title, context}."""
    paragraphs = read_paragraphs(path)                                                                             # HWP 리더가 복원한 비어 있지 않은 본문 문단
    body, offsets = "", []                                                                                         # 전체 전문과 각 문단 시작 오프셋 목록

    for paragraph in paragraphs:
        offsets.append(len(body))                                                                                  # 다음 문단이 시작할 전문 오프셋 기록
        body += paragraph + "\n"                                                                                   # 줄바꿈을 구분자로 문단 원문을 하나의 전문으로 연결
    offsets.append(len(body))                                                                                      # 마지막 문단의 끝 위치를 범위 경계로 추가
    flat = [squeeze(paragraph) for paragraph in paragraphs]                                                        # 제목·표지 일치용으로 공백을 제거한 문단 사본 생성
    locations, units = [], []                                                                                      # 출처 위치 레코드와 청크 생성 단위 목록

                                                                                                                   # ==============================================================
                                                                                                                   # 문단 인덱스를 전문 오프셋으로 옮겨 위치 행을 추가
                                                                                                                   # 바깥 함수의 위치 목록과 오프셋을 사용하는 클로저이며 생성 위치 번호를 반환한다.
                                                                                                                   # ==============================================================
    def add(kind: str, locator: str, first: int, last: int, parent: int | None = None) -> int:
        number = len(locations) + 1                                                                                # 위치가 추가되는 순서로 1 기반 식별 번호 구성
        locations.append({"no": number, "kind": kind, "locator": locator, "start": offsets[first],
                          "end": offsets[last], "parent": parent, "page": None})
        return number                                                                                              # 부모·하위 관계에서 참조할 위치 식별 번호 반환

    rule_title = next(i for i, text in enumerate(flat) if text == "관세율표의해석에관한통칙")                                  # 통칙 제목 문단 인덱스 탐색
    first_part = next(i for i in range(rule_title, len(flat)) if flat[i] == "제1부")                                 # 제1부부터 관·부·류 계층 탐색 시작
    rule_starts = []                                                                                               # 번호 순서가 맞는 통칙 문단 인덱스

    for i in range(rule_title + 1, first_part):                                                                    # 통칙 제목 다음부터 제1부 전까지 문단 순회

        if (match := RULE_START.match(paragraphs[i])) and int(match[1]) == len(rule_starts) + 1:                   # 번호가 앞선 통칙 다음 순서인 문단만 추가
            rule_starts.append(i)                                                                                  # 예상한 연속 순번의 통칙 시작 문단만 보존

    for position, start in enumerate(rule_starts):                                                                 # 통칙마다 다음 시작 위치를 찾아 독립 범위 구성
        end = rule_starts[position + 1] if position + 1 < len(rule_starts) else first_part                         # 마지막 통칙의 끝은 제1부 시작
        name = f"해석에 관한 통칙 제{position + 1}호"                                                                       # 목록 위치를 원문에서 사용하는 통칙 번호로 표현
        units.append({"no": add("ARTICLE", name, start, end), "title": name, "context": "관세율표의 해석에 관한 통칙"})        # 위치 ID와 청크 제목·상위 문맥을 함께 보관

    marks = [i for i in range(first_part, len(flat)) if PART_MARK.match(flat[i])]                                  # 제N부·제N류에 해당하는 문단 위치 수집
    section_title = ""                                                                                             # 현재 류의 문맥에 포함할 상위 부 제목

    for position, start in enumerate(marks):                                                                       # 각 부·류 표지부터 다음 계층 표지까지 분석
        limit = marks[position + 1] if position + 1 < len(marks) else len(flat)                                    # 다음 부·류 또는 문서 끝을 현재 범위 한계로 선택
        table = next((i for i in range(start, limit) if flat[i] == "번호"), limit)                                   # 세율표 시작 표지가 있으면 그 앞까지만 주석 구간으로 제한
        number, level = PART_MARK.match(flat[start]).groups()                                                      # 정규식 그룹에서 부·류 번호와 계층 명칭 분리
        title = paragraphs[start + 1] if start + 1 < table else ""                                                 # 계층 표지 바로 다음 제목 문단 확보

        if level == "부":                                                                                           # 새 부를 만나면 하위 류가 사용할 상위 문맥 갱신
            section_title = f"제{number}부 {title}"                                                                  # 제N부 번호와 원문 제목을 결합
        note_start = next((i for i in range(start + 1, table) if flat[i] in NOTE_HEADS), None)                     # 부·류 본문에서 주 표지 시작점 검색

        if note_start is None:                                                                                     # 주 표지가 없는 부·류는 위치와 청크 단위를 만들지 않음
            continue                                                                                               # 주 내용이 없는 계층은 위치 및 학습 청크를 생성하지 않음
        name = f"제{number}{level} 주"                                                                               # 해당 부·류의 주 위치 제목
        context = section_title if level == "부" else f"{section_title} > 제{number}류 {title}"                       # 류는 소속 부 제목까지 문맥에 포함
        parent = add("SECTION", name, start, table)                                                                # 상위 부·류 위치를 먼저 만들고 내부 주가 참조할 번호를 받음
        numbered = [i for i in range(note_start, table) if NOTE_START.match(paragraphs[i])]                        # 번호가 붙은 주 문단 시작 위치 수집

        for index, note in enumerate(numbered):                                                                    # 각 번호 주의 시작에서 다음 주까지 범위 계산
            end = numbered[index + 1] if index + 1 < len(numbered) else table                                      # 마지막 주의 끝은 세율표 시작 또는 계층 범위 끝
            label = NOTE_START.match(paragraphs[note])[1]                                                          # 문단 표지에서 주 번호 문자열 추출
            sub = "소호주" if any(flat[i].startswith("소호주") for i in range(note_start, note)) else "주"                # 앞선 표지에서 소호주 구간 여부 판정
            add("NOTE", f"제{number}{level} {sub} 제{label}호", note, end, parent)                                    # 개별 주 위치를 상위 부·류 위치에 연결
        units.append({"no": parent, "title": f"{name} ({title})", "context": context})                             # 상위 주 단위를 청크 생성 입력에 추가
    return {"body": body, "locations": locations, "units": units}                                                  # 통칙·주 원문과 위치 및 청크 단위 반환
