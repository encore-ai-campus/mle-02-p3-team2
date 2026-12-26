"""Neo4j(M3 그래프)에서 청크·결정 사례·품명·관세율·관계를 읽는 Repository. Cypher 는 trade_repository.cypher 에 있습니다.

실행 중 Oracle 에는 접속하지 않습니다. 노드·속성 이름과 값의 해석은 이 파일에만 둔다.
근거 문서 모양: {"id", "kind", "title", "text", "locator", "source": {"title", "provider", "url", "notice"}}
  id 예: CASE:193 · RULE:42 · TARIFF:VNM:330499
"""

import json                                                                                                                                                 # 세율·목록 JSON 해석
import logging                                                                                                                            # 원문 본문이 없는 결정을 로그에 남김
import os                                                                                                                                                   # 공통 또는 무역 전용 Neo4j 설정을 환경 변수에서 읽음
from datetime import datetime, timedelta, timezone                                                                                                          # 기준일(한국 시간) 계산
from decimal import Decimal                                                                                                                                 # 세율 숫자를 부동소수점 오차 없이 표현
from functools import cached_property                                                                                                                       # 영역·출처 기준 정보를 요청 안에서 한 번만 조회
import re                                                                                                                                                   # 고시 원문의 ①·② 품목과 번호 대응 읽기
from pathlib import Path                                                                                                                                    # Repository 와 같은 폴더의 Cypher Mapper 탐색 기준
from threading import RLock                                                                                                                                 # 여러 요청이 동시에 첫 연결을 만들지 못하게 하는 재진입 잠금
from time import perf_counter                                                                                                                               # 읽기 트랜잭션 실행과 결과 수집 시간 측정

from neo4j import READ_ACCESS, Driver, GraphDatabase                                                                                                        # Python 드라이버 진입점과 읽기 접근 모드

from common.neo4j_connection import driver_arguments                                                                                     # URI 옵션을 드라이버가 받는 연결 인자로 분리
from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result                                                 # Mapper 래퍼와 Cypher 재현·결과 로그
from common.query_log_config import attach_cypher_file_handler, load_project_environment                                                 # 프로젝트 환경 로드와 요청별 Cypher 파일 로그
from common.query_logger import QueryLogger                                                                                              # 로그에 출력할 때 가릴 민감 파라미터 이름

from ..model.evidence_model import CaseDocument, NumberedGood, SourceInfo, TariffDocument, TariffRateLine                                                   # 결정 사례·출처·관세율 근거 문서 자료형
from ..model.search_model import ChunkRow, HsHeadingRow                                                                                                     # 청크·HS 품명 행 자료형
from ..model.tariff_model import RateSqlRow, TariffRateRow                                                                                                  # 관세율 행 자료형
from ..tracing import note_span, traced                                                                                                                    # 그래프 탐색 조회를 Langfuse 관측에 연결
from ..performance import add_cypher                                                                                                                        # 요청별 Cypher 호출 횟수·시간 누적
from ..config import (SHOWN_FTA_PREFIXES, CASE_TEXT_LIMIT, MAX_RATE_ROWS, MAX_TARIFF_LINES, NEO4J_KEYS, RRF_C, NEO4J_TIMEOUT, cypher_log_path)                                         # 표시 상한과 Neo4j 접속 설정 이름·대기 제한
from ..service.data_usage_service import (CLSF_DECISION, EMBEDDING_PATH, GRAPH_PATH, HS_CODE, RAG_PATH, RULE_DOC, SQL_PATH, STANDARD_ITEM,
                                          DataUsagePolicy)                                                                                                  # 데이터 종류·이용 경로 이름과 정책 판정

logger = logging.getLogger(__name__)                                                                                                      # 근거에서 제외한 결정을 남기는 로거

STATUS_NAMES = {"ACTIVE": "유효", "REPLACED": "삭제 후 재변경", "DELETED": "삭제"}                                                                                    # 결정 상태 코드를 근거 문서의 표시 이름으로 변환
MATCH_NAMES = {"EXACT": "현행 HSK 에 있음", "HS6_ONLY": "현행 HSK 에는 6자리만 있음", "NOT_FOUND": "현행 HSK 에 없음",                                                         # 그래프의 일치 코드 값을 근거 문서에서 읽기 쉬운 표시 문구로 대응
               "UNCHECKED": "확인 안 함"}
START_UNKNOWN = "START_UNKNOWN"                                                                                                                             # 유효 시작일이 원천에 없는 세율 (현재 적용 여부를 단정하지 않는다)
OPEN_END_DATE = "99991231"                                                                                                                                  # 종료일 미확정


# ==============================================================
# 통합 검색 순위 행을 종류별 목록으로 정리 (select_fused_chunks 와 select_search_bundle 의 chunks 가 같이 쓴다)
# ==============================================================
def fused_rows(rows: list[dict]) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {"CLASSIFICATION_DECISION": [], "CLASSIFICATION_RULE": []}                  # 종류별 최종 순위 목록
    for row in rows:                                                                                           # Cypher 가 종류·최종 순위 순으로 정렬해 돌려줌
        result[row["document_kind"]].append({key: row[key] for key in ("chunk_id", "vector_rank", "keyword_rank", "similarity", "rrf_score", "final_rank")})
    return result


# ==============================================================
# 세율 숫자에서 의미 없는 소수점 아래 0을 지워 표시 문자열 반환
# ==============================================================
def number(value: Decimal | float | int | str) -> str:
    """Decimal('8.0000') -> '8', Decimal('6.5000') -> '6.5'."""
    text = f"{Decimal(str(value)):f}"                                                                                                                       # 고정 소수점 문자열로 만들어 지수 표기를 피함
    return text.rstrip("0").rstrip(".") if "." in text else text                                                                                            # 소수점이 있는 경우에만 끝의 0을 제거


# ==============================================================
# 공백과 개행을 한 칸으로 합쳐 원문을 한 줄로 표시
# ==============================================================
def one_line(text: str | None) -> str:
    return " ".join((text or "").split())                                                                                                                   # None을 빈 문자열로 보고 연속 공백·개행을 한 칸으로 정리


# ==============================================================
# 세율 한 행의 표시
# 원문을 항상 보여 주고, DB 에 구성 요소(숫자)가 없으면 없다고 적는다. 숫자가 없는 것은 0% 가 아니다.
# ==============================================================
def component_text(part: RateSqlRow) -> str:

    if part["component_kind"] == "AD_VALOREM":                                                                                                              # 종가세 구성 요소는 금액 비율로 표시
        return f"종가 {number(part['rate_percent'])}%"                                                                                                        # 종가세는 가격 대비 백분율로 표현

    if part["unit_amount"] is not None:                                                                                                                     # 단위당 세액이 있을 때만 종량세로 표현
        unit = f" {part['currency_code']}/{part['quantity_unit']}" if part["currency_code"] else " (통화·단위 원천에 없음)"                                          # 통화가 확인될 때만 단위 문자열에 포함
        return f"종량 {number(part['unit_amount'])}{unit}"                                                                                                    # 종량세는 수량 단위당 금액으로 표현
    return "기타 구성"                                                                                                                                          # 수치 또는 종가·종량 구분이 없는 구성 요소 표시


# ==============================================================
# 보여 줄 세율 부호인지. F 뒤에 글자가 더 붙는 것은 FTA 협정세율이라 한미 FTA(FUS)만 남김
# F(국제협력관세) 한 글자와 그 밖의 부호는 그대로 둠
# ==============================================================
def shown_rate_kind(code: str | None) -> bool:
    code = code or ""
    return not (len(code) >= 2 and code.startswith("F") and not code.startswith(SHOWN_FTA_PREFIXES))


# ==============================================================
# 종가·종량 구성 요소를 결합 규칙에 맞춰 읽을 수 있는 문장으로 표시
# ==============================================================
def rate_value(rate: TariffRateRow) -> str:
    parts = [component_text(part) for part in rate["components"]]                                                                                           # 각 구성 요소의 표시를 만든 목록

    if not parts:                                                                                                                                           # 원천 숫자 해석이 없으면 0으로 간주하지 않음
        return "숫자 해석 없음 (무관세라는 뜻이 아님, 원문 확인)"                                                                                                              # 빈 구성 요소에서 0퍼센트를 추정하지 않음
    joiner = {"SUM": " + ", "HIGHER_OF": " 와 비교해 큰 쪽 ", "LOWER_OF": " 와 비교해 작은 쪽 "}.get(rate["combine_rule_code"], " / ")                                   # 원천 결합 규칙 코드를 사람이 읽는 연결 문구로 매핑
    value = joiner.join(parts)                                                                                                                              # 복합세율은 원천의 결합 방식으로 구성 요소를 연결

    if rate["combine_rule_code"] in ("CONDITIONAL", "UNVERIFIED"):                                                                                          # 결합 규칙이 조건부이거나 확인되지 않은 경우
        value += " (적용 조건·결합 방식 확인 필요)"                                                                                                                     # 숫자 결과를 확정값으로 오해하지 않게 주의 표시 추가
    return value                                                                                                                                            # 구성 요소와 원천 결합 규칙으로 만든 세율 표시 문자열


# ==============================================================
# 8자리 날짜를 연·월·일로 나누고 확인할 수 없으면 안내 문구 반환
# ==============================================================
def date_text(value: str | None) -> str:
    """YYYYMMDD 를 YYYY-MM-DD 로. 값이 없으면 "확인되지 않음"."""
    return f"{value[:4]}-{value[4:6]}-{value[6:]}" if value and len(value) == 8 else "확인되지 않음"                                                              # 8자리 날짜만 하이픈 형식으로 바꾸고 그 밖은 미확인으로 표시


# ==============================================================
# 질문에 기준일이 없을 때 쓸 한국 시간의 당일 날짜 반환
# ==============================================================
def today_text() -> str:
    """조회 당일(한국 시간)의 YYYYMMDD. 사용자가 기준일을 말하지 않았을 때 세율의 유효기간을 평가하는 날짜다."""
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")                                                                                    # 서버 시간대와 무관하게 한국 기준 오늘 날짜를 문자열로 반환


# ==============================================================
# 세율의 적용 기간을 표시하고 시작일·종료일의 미확인 상태를 구분
# ==============================================================
def validity_text(rate: TariffRateRow) -> str:
    """세율 유효기간 표시 (원천 자료 기준일과 다른 의미). 양쪽 경계를 포함하며 종료일 99991231 은 종료일 미확정이다."""

    if rate["validity_status"] == START_UNKNOWN:                                                                                                            # 시작일 자체가 원천에서 확인되지 않은 세율
        return "유효 시작일 확인되지 않음"                                                                                                                             # 임의 날짜 대신 확인 불가 상태를 표시
    end = rate["valid_end_date"]                                                                                                                            # 종료일 미확정 센티넬과 실제 종료일을 구분할 값
    return f"유효 {date_text(rate['valid_start_date'])} ~ " + ("종료일 미확정" if not end or end == OPEN_END_DATE else date_text(end))                              # 양 끝 날짜를 표시하고 열린 종료 기간은 미확정으로 표기


# ==============================================================
# 관세 영역에 맞는 분류명과 원문·수치·유효기간을 한 행으로 표시
# ==============================================================
def format_rate(rate: TariffRateRow, mark_validity: bool = False) -> str:
    kind = rate["rate_kind_code"]                                                                                                                           # 원천 세율 구분 코드
    kind_name = f" {rate['rate_kind_name']}" if rate["rate_kind_name"] else ""                                                                              # 코드에 연결된 표시명이 있을 때만 뒤에 결합

    if rate["territory"] == "KOR":                                                                                                                          # 한국 세율은 용도 코드가 세율 행 구분에 필요
        usage = ""                                                                                                                                          # 용도 코드가 없으면 빈 문자열
        if rate["usage_code"]:                                                                                                                              # 원천 용도 코드가 있을 때만 용도 표기를 만듦
            usage = f", 용도 부호 {rate['usage_code']}"                                                                                                         # 용도 부호
            if rate["usage_name"]:                                                                                                                          # 코드에 연결된 용도 명칭이 있을 때만 덧붙임
                usage += f" {rate['usage_name']}"                                                                                                           # 용도 명칭
        name = f"세율 구분 부호 {kind}{kind_name}{usage}"                                                                                                         # 한국 전용 세율·용도 식별 표기를 구성
    elif rate["agreement_label"]:                                                                                                                           # 협정 이름이 있는 외국 세율은 원산지 조건을 함께 표시
        origin = rate["origin_country_code"] or "원산지 구분 없는 열"                                                                                               # 원산지 값이 없으면 이를 명시하는 표시 문구 선택
        name = f"{rate['agreement_label']} 협정 세율 (원산지 {origin})"                                                                                            # 협정 라벨과 원천 원산지 코드를 결합
    else:                                                                                                                                                   # 한국 전용·협정 세율이 아닌 일반 세율의 원천 표시명 선택
        name = rate["rate_kind_name"] or kind                                                                                                               # 협정 구분이 없으면 원천 표시명, 없으면 코드 사용
    # 유효기간은 확인된 세율과 아닌 세율이 섞였을 때만 확인된 쪽에 적는다. 미확인 안내는 답변마다 한 번만 하므로 행마다 반복하지 않는다.
    note = f" [{validity_text(rate)}]" if mark_validity and rate["validity_status"] != START_UNKNOWN else ""                                                # 요청된 경우 유효기간이 확인된 행에만 기간을 붙임
    return f'  · {name}: 원문 "{one_line(rate["rate_expression"])[:200]}" → {rate_value(rate)}{note}'                                                         # 원문 표현식과 수치 해석을 나란히 보여 주는 한 행 생성


# ==============================================================
# 기본·MFN 세율과 주요 세율 부호를 앞에 두는 정렬 키 반환
# ==============================================================
def rate_priority(rate: TariffRateRow) -> tuple[int, str, str]:
    """기본·MFN 세율과 한국 관련 협정을 앞에 둔다."""
    first = ("MFN", "BASE", "A", "C")                                                                                                                       # 우선 표시할 세율 부호의 순서
    kind = rate["rate_kind_code"] or ""                                                                                                                     # None도 빈 코드로 정렬 키에 넣어 비교 가능하게 함
    return (first.index(kind) if kind in first else len(first), rate["agreement_label"] or "", kind)                                                        # 우선 세율, 협정명, 코드 순으로 안정된 정렬 기준 반환



# ==============================================================
# 고시 원문의 번호로 품목과 "변경후" HS 번호를 짝짓는다. 조금이라도 불명확하면 빈 목록 (원문만 전달)
# ==============================================================
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"                                                                                                                            # 원문 표식의 위치를 0부터 대응시키는 순서 문자열
MARK = f"[{CIRCLED}]"                                                                                                                                       # 정규식에 쓸 원문 번호 범위를 대괄호 문자 집합으로 표현
CODE_BLOCK = re.compile(r"변\s*경\s*후\s*HS\s*품목\s*번호\s*:(.*?)(?=ㅇ|\(시행일\)|\(적용일\)|$)", re.S)                                                                  # 변경 후 번호 표 구간을 다음 안내 표식 전까지 추출
CODE_ENTRY = re.compile(rf"\s*({MARK})(?:\s*[~～〜\-]\s*({MARK}))?\s*(?:([^①-⑳:]{{1,40}}?)\s*:)?\s*"                                                          # 표식 범위·품명 선택값·세번 표현을 순서대로 포착
                        r"제\s*(\d{4}\.\d{2}-\d{4})\s*호\s*[,、]?")
REFERENCE_LINE = re.compile(r"^(?:[가-힣]+\d*(?:과|실|원|센터)|감정|분석)\S*-\d+호?")                                                                                   # 종전공문 번호 줄
DATE_LINE = re.compile(r"^\(?\d{4}\.")                                                                                                                      # 표에서 번호 행 뒤에 붙는 날짜 행을 구분


# ==============================================================
# 고시 원문에 포함된 번호·품명·종전 공문 표를 행 순서대로 읽음
# 정상 표로 해석할 수 없으면 빈 목록을 반환해 추정한 품명을 근거로 쓰는 일을 피한다.
# ==============================================================
def table_names(body: str) -> list[str]:
    """"번호 / 품명 / 종전공문" 표의 품명을 1번부터. 행 구조를 끝까지 읽지 못하면 빈 목록."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]                                                                                    # 원문을 줄 단위로 나누고 공백뿐인 행을 제거
    header = next((i for i, line in enumerate(lines) if line.replace(" ", "") == "종전공문"), None)                                                             # 헤더를 발견한 첫 행 번호를 얻고 없으면 None

    if header is None:                                                                                                                                      # 0번 행도 유효하므로 truthy 검사 대신 None을 비교
        return []
    names: list[str] = []                                                                                                                                   # 번호 순서대로 확인한 품명만 보관
    position = header + 1                                                                                                                                   # 표 머리글 바로 다음 행부터 번호 검사를 시작

    while position < len(lines) and lines[position] == str(len(names) + 1):                                                                                 # 다음 번호가 기대한 행 번호와 일치할 동안만 표 읽기
        end = next((i for i in range(position + 1, len(lines))
                    if REFERENCE_LINE.match(lines[i].replace(" ", ""))), None)                                                                              # 종전 공문 번호의 다음 시작 행을 품명 끝으로 선택
        name = " ".join(lines[position + 1:end]) if end else ""                                                                                             # 번호와 종전 공문 사이의 여러 줄을 하나의 품명으로 합침

        if not name or re.search(MARK, name):                                                                                                               # 행 안에 또 ①이 있으면 어느 번호인지 모른다
            return []
        names.append(name)                                                                                                                                  # 표 번호 순서에 품명을 추가
        position = end + 1                                                                                                                                  # 공문 번호 행 이후를 다음 번호 탐색 위치로 이동

        while position < len(lines) and DATE_LINE.match(lines[position].replace(" ", "")):
            position += 1                                                                                                                                   # 표 행 사이의 날짜만 건너뛰고 다음 품명 번호를 찾음
    return [] if str(len(names) + 1) in lines[position:] else names                                                                                         # 다음 번호가 남았으면 표를 끝까지 읽지 못한 것으로 처리


# ==============================================================
# 결정 행에 원문 본문이 있는지 판정
# 고시 원문을 연번으로 나누지 못한 결정은 그래프 위치 노드에 본문이 없다. 그런 행은 근거 문서를 만들지 않는다.
# ==============================================================
def has_body(row: dict) -> bool:
    if (row["location_body"] or "").strip():
        return True
    logger.warning("결정 원문 본문 없음: 연번 %s 은 근거에서 제외", row["notice_entry_no"])                                               # 내용을 만들지 않고 근거 부족으로 처리
    return False


# ==============================================================
# 원문 표식과 결정 세번이 일치할 때 품목별 번호를 구성
# 표식의 범위를 펼쳐 연속 여부를 확인하고 누락된 품명은 원문의 행에서 가져온다.
# ==============================================================
def numbered_goods(body: str, decided_codes: list[str]) -> list[NumberedGood]:
    """[{"mark": "①", "item": 품명, "hs_code": "4202.92-2000"}]."""
    blocks = CODE_BLOCK.findall(body)                                                                                                                       # 원문에서 번호 표 영역을 모두 찾아 유일성부터 확인

    if len(blocks) != 1:
        return []
    codes: dict[int, str] = {}                                                                                                                              # 동그라미 번호 인덱스별 결정 세번 저장
    labels: dict[int, str] = {}                                                                                                                             # 번호 인덱스별 표에 적힌 품명 저장
    rest = blocks[0].strip()                                                                                                                                # 파싱할 때마다 앞에서 읽은 문자열을 제거하는 잔여 영역

    while rest:
        entry = CODE_ENTRY.match(rest)                                                                                                                      # 현재 시작 위치가 예상한 표식·세번 형식인지 검사

        if not entry:                                                                                                                                       # 번호·코드 말고 다른 말이 섞여 있다
            return []
        first, last, label, code = entry.groups()                                                                                                           # 정규식 그룹을 시작 표식·끝 표식·품명·세번으로 분해

        for index in range(CIRCLED.index(first), CIRCLED.index(last or first) + 1):
            if index in codes:                                                                                                                              # 같은 표식에 두 세번을 붙일 수 없으므로 확정하지 않음
                return []
            codes[index], labels[index] = code, (label or "").strip()                                                                                       # 번호 범위의 각 표식에 같은 세번과 선택 품명을 연결
        rest = rest[entry.end():].strip()                                                                                                                   # 소비한 코드 표현을 빼 다음 번호 표현을 파싱

    if len(codes) < 2 or sorted(codes) != list(range(len(codes))) or set(codes.values()) != set(decided_codes):
        return []
    names = [labels[i] for i in sorted(codes)]                                                                                                              # 번호 표식 순서대로 품명 목록을 구성

    if not all(names):                                                                                                                                      # 코드 블록에서 품명이 빠지면 표 형태 원문을 조회
        names = table_names(body)                                                                                                                           # 고시 본문 표의 번호 순서로 품명 대응을 보완

    if len(names) != len(codes):                                                                                                                            # 원문 표식과 표에서 읽은 품명 수가 다른지 확인
        return []

    if len({(name, codes[i]) for i, name in enumerate(names)}) != len(set(names)):
        return []                                                                                                                                           # 같은 품명에 다른 번호: 품명으로 구분 불가
    return [{"mark": CIRCLED[i], "item": name, "hs_code": codes[i]} for i, name in enumerate(names)]                                                        # 검증된 표식·품명·결정 번호만 화면 및 답변 근거 구조로 반환


# ==============================================================
# 접속 설정: 무역 전용 값(TRADE_NEO4J_*)을 하나라도 지정하면 넷 다 전용 값이어야 한다
# 전용 접속 정보 또는 기본 접속 정보 중 한 세트를 골라 누락을 검사
# ==============================================================
def neo4j_settings() -> dict[str, str]:
    load_project_environment()                                                                                                                              # 저장소 루트와 공통 설정에 정의된 환경 변수 로드
    trade = any((os.getenv(f"TRADE_NEO4J_{key}") or "").strip() for key in NEO4J_KEYS)                                                                      # 전용 값이 하나라도 있으면 전용 세트를 선택
    prefix = "TRADE_NEO4J_" if trade else "NEO4J_"                                                                                                          # 선택한 접두어로 환경 변수 이름을 구성
    settings = {key: (os.getenv(prefix + key) or "").strip() for key in NEO4J_KEYS}                                                                         # 선택한 접두어의 값을 키별로 정리
    missing = [prefix + key for key, value in settings.items() if not value]                                                                                # 값이 비어 있는 환경 변수 이름만 모음

    if missing:                                                                                                                                             # 공유 DB 를 암묵적으로 고르지 않는다
        raise ValueError("Neo4j 설정이 필요합니다: " + ", ".join(missing))                                                                                          # 비어 있는 설정 키를 한 번에 알림
    return settings                                                                                                                                         # 이후 Driver 생성에 필요한 접속 값 반환


# ==============================================================
# 접속 설정을 Neo4j 연결 풀의 Driver와 대상 DB 이름으로 변환
# ==============================================================
def create_driver() -> tuple[Driver, str]:
    """반환: (드라이버, 데이터베이스 이름). 장애 때 오래 기다리지 않게 대기 시간을 제한한다."""
    settings = neo4j_settings()                                                                                                                             # 전용 또는 공통 접속 설정을 검증
    uri, options = driver_arguments(settings["URI"])                                                                                                        # 드라이버가 받는 URI와 추가 옵션 분리
    driver = GraphDatabase.driver(uri, auth=(settings["USERNAME"], settings["PASSWORD"]),                                                                   # 연결 풀을 한 번 생성하고 인증·시간 제한을 설정
                                  notifications_min_severity="OFF", connection_timeout=NEO4J_TIMEOUT,
                                  connection_acquisition_timeout=NEO4J_TIMEOUT,
                                  max_transaction_retry_time=NEO4J_TIMEOUT, **options)
    return driver, settings["DATABASE"]                                                                                                                     # Driver와 질의 대상 DB 반환


# ==============================================================
# Neo4j Mapper 를 실행하고 조회 행을 서비스가 소비하는 근거 구조로 변환
# 객체 하나가 Driver 하나(연결 풀)를 가지며 처음 조회할 때 만든다. 여러 요청이 함께 써도 된다(읽기 전용).
# ==============================================================
class TradeRepository:
    """GraphRAG 의 유일한 데이터 조회 Repository. 노드·속성·관계 해석은 이 클래스에만 둔다."""

    # ==============================================================
    # 인스턴스 멤버 변수
    # ==============================================================
    _session: Neo4jDbSession | None                                                                                                                         # 첫 조회에서 만든 Mapper 래퍼
    _session_lock: RLock                                                                                                                                    # 첫 연결 생성이 겹치지 않게 하는 재진입 잠금
    _reference_key: tuple | None                                                                                                                            # 기준정보를 마지막으로 확인한 (정책 서명, 날짜). None 이면 아직 확인 전

    def __init__(self) -> None:
        self._session_lock = RLock()                                                                                                                        # 첫 연결 생성만 직렬화(조회는 잠그지 않음)
        self._reference_key: tuple | None = None                                                                                                            # 기준정보를 마지막으로 확인한 (정책 서명, 날짜). 처음에는 없음
        self._session: Neo4jDbSession | None = None                                                                                                         # 첫 조회 전에는 Driver 를 만들지 않음

    # ==============================================================
    # 첫 Cypher 조회 시 Driver·DB·Mapper 를 준비하고 이후 재사용
    # ==============================================================
    @property
    def session(self) -> Neo4jDbSession:

        with self._session_lock:
            if self._session is None:                                                                                                                       # 아직 최초 조회가 일어나지 않음
                attach_cypher_file_handler(cypher_log_path())                                                                                               # Cypher 로그를 별도 파일에 추가
                driver, database = create_driver()                                                                                                          # 최초 조회에서 Driver 와 DB 이름 준비

                try:                                                                                                                                        # 래퍼 초기화 실패 시 Driver 자원까지 정리
                    self._session = Neo4jDbSession(mapper_root=Path(__file__).resolve().parent, driver=driver, database=database,                           # 현재 폴더의 Cypher Mapper 로 래퍼 생성
                                                   cypher_log_mode="none", sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS)
                except Exception:                                                                                                                           # 래퍼 생성 중 오류가 나도 연결 풀은 남기지 않음
                    driver.close()
                    raise
            return self._session

    # ==============================================================
    # 이 Repository 가 소유한 Driver 를 닫고 래퍼 참조를 해제
    # ==============================================================
    def close(self) -> None:

        if self._session is not None:                                                                                                                       # Driver 가 실제 생성된 경우에만 닫기
            session = self._session                                                                                                                         # 닫기 전에 참조를 지역 변수로 옮김
            self._session = None                                                                                                                            # 닫기가 실패해도 닫힌 연결을 다시 쓰지 않도록 먼저 비움
            session.driver.close()                                                                                                                          # 연결 풀 종료(예외는 호출자에게 전달)

    # ==============================================================
    # Mapper 문장 하나를 읽기 전용 트랜잭션으로 실행하고 행 dict 목록을 반환
    # ==============================================================
    def select(self, name: str, parameters: dict | None = None) -> list[dict]:
        session = self.session                                                                                                                              # 첫 select 라면 Driver·Mapper 를 준비
        statement_id = f"trade_repository.{name}"                                                                                                           # 파일 namespace 와 문장 이름
        query = session.mappers[statement_id]                                                                                                               # 고정 Cypher 문자열
        values = parameters or {}                                                                                                                           # 바인드 값 (없으면 빈 dict)
        log_cypher_replay(session.query_logger, statement_id, query, values)                                                                                # 재현 가능한 Cypher 로그
        started = perf_counter()                                                                                                                            # 실행·수집 시간 측정 시작

        with session.driver.session(database=session.database, default_access_mode=READ_ACCESS) as neo4j_session:                                           # 읽기 모드의 SDK Session
            rows = neo4j_session.execute_read(lambda tx: [dict(record) for record in tx.run(query, values)])                                                # 콜백 안에서 모든 행을 dict 로 읽음
        add_cypher(perf_counter() - started, name, len(rows))                                                                                                                # 요청 성능 기록에 Cypher 시간 누적
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)                                                                       # 결과 건수와 경과 시간 로그
        return rows

    # ==============================================================
    # 묶음 D: 계획에 든 고정 관계 탐색 4종 + 허용 원천 걸러내기 + 새 결정 고르기 + 결정 원문을 Neo4j 한 번으로 읽는다 (select_graph_bundle)
    # 문장 이름·탐색 이름은 코드가 정한 값이며 질문이나 모델이 만든 Cypher 는 실행하지 않는다. Langfuse 에는 탐색 이름과 건수만 남긴다.
    # 반환: (탐색별 {name, paths} 목록, 새로 고른 순서(pick_order)대로의 결정 행)
    # ==============================================================
    @traced("graph_query", as_type="retriever")                                                                # Langfuse 에는 탐색 종류와 건수만 남는다
    def graph_bundle(self, parameters: dict) -> tuple[list[dict], list[dict]]:
        note_span({"traversals": parameters["traversals"]})                   # 현재 추적 Span 에 고정 탐색 종류만 기록
        rows = self.select("select_graph_bundle", parameters)                                                  # 같은 읽기 전용 실행·Cypher 로그·성능 기록
        return rows[0]["traces"], rows[0]["decisions"]                                                         # 항상 한 행(탐색 결과가 없어도 빈 목록)

    # ==============================================================
    # 영역 코드 -> 한글 이름(없으면 영문), 출처 키 -> 표시 정보. 요청 안에서 한 번만 조회
    # ==============================================================
    @cached_property
    def territories(self) -> dict[str, str]:
        return {row["territory_code"]: row["name_ko"] or row["name_en"] for row in self.select("select_territories")}

    @cached_property
    def sources(self) -> dict[str, SourceInfo]:
        return {row["source_key"]: {"title": row["source_title"], "provider": row["provider_name"],
                                    "url": row["source_url"], "notice": row["display_notice"]}
                for row in self.select("select_sources")}

    def source(self, key: str, url: str | None = None) -> SourceInfo:
        source = self.sources.get(key, {"title": key, "provider": None, "url": None, "notice": None})                                                       # 미등록 출처도 식별 키로 표시
        return {**source, "url": url or source["url"]}                                                                                                      # 문서 고유 URL 이 있으면 우선

    # ==============================================================
    # 최신 이용 판정(DataUsagePolicy)과 관세율 원천 파일, 기준일에 관세율을 쓸 수 있는 영역
    # ==============================================================
    def load_policy(self) -> DataUsagePolicy:
        policy = DataUsagePolicy(self.select("select_usage_policy"))                                           # 요청 끝의 정책 재확인과 화면·초기화가 쓴다. 요청 처음의 정책은 plan_bundle 이 읽는다.
        self.refresh_reference(policy)                                                                         # 정책·날짜가 바뀌었으면 기준정보 캐시를 버림
        return policy                                                                                          # 요청마다 최신 정책 판정 객체 반환

    # ==============================================================
    # 정책 서명·날짜가 마지막 확인과 다르면 보관한 기준정보(영역·출처)를 버린다
    # ==============================================================
    def refresh_reference(self, policy: DataUsagePolicy) -> None:
        key = (policy.signature, today_text())                                                                 # 검색 색인과 같은 기준: 정책이 바뀌거나 날짜가 바뀌면 다시 읽음

        if self._reference_key is not None and key != self._reference_key:                                     # 공유 Repository 는 프로세스 동안 살아 있음
            self.__dict__.pop("territories", None)                                                             # cached_property 값을 지워 다음 접근에서 다시 조회
            self.__dict__.pop("sources", None)                                                                 # 출처 이용 안내도 같은 시점에 다시 조회
        self._reference_key = key                                                                              # 다음 요청과 비교할 현재 기준

    # ==============================================================
    # 묶음 A: 정책 판정 행과 요청 관세 영역의 관세율 원천 목록을 Neo4j 한 번으로 읽는다 (select_plan_bundle)
    # 입력: 관세 영역 코드 목록 (관세 주제가 아니면 빈 목록)
    # 반환: (정책 객체, {관세 영역: 관세율 원천 파일 ID}). 요청 영역은 원천이 없어도 빈 목록으로 키를 유지한다.
    # ==============================================================
    def plan_bundle(self, territories: list[str]) -> tuple[DataUsagePolicy, dict[str, list[str]]]:
        usage_rows: list[dict] = []                                                                            # select_usage_policy 와 같은 키의 사용 판정 행
        artifacts: dict[str, list[str]] = {code: [] for code in territories}                                   # 조회 행이 없어도 요청 영역의 키를 보존

        for row in self.select("select_plan_bundle", {"territories": list(territories)}):
            if row["row_type"] == "USAGE":                                                                     # 사용 판정 행은 정책 객체의 입력
                usage_rows.append(row["row"])
            else:
                artifacts[row["row"]["territory_code"]].append(row["row"]["source_artifact_id"])               # 영역별 관세율 원천 파일 ID 누적
        policy = DataUsagePolicy(usage_rows)                                                                   # 판정은 Cypher 가 아니라 Python 정책 객체가 한다
        self.refresh_reference(policy)                                                                         # load_policy 와 같은 기준정보 무효화
        return policy, artifacts                                                                               # 정책과 영역별 원천 목록 반환

    def tariff_artifacts(self, territories: list[str]) -> dict[str, list[str]]:
        """{관세 영역: 관세율 원천 파일 ID}. 원천이 없는 영역은 빈 목록이다."""
        found: dict[str, list[str]] = {code: [] for code in territories}                                                                                    # 행이 없어도 요청 영역 키를 유지

        for row in self.select("select_tariff_artifacts", {"territories": list(territories)}):
            found[row["territory_code"]].append(row["source_artifact_id"])
        return found

    def supported_territories(self, policy: DataUsagePolicy, as_of: str | None = None) -> set[str]:
        """기준일에 관세율을 쓸 수 있는 관세 영역 코드."""
        date_value = as_of or today_text()                                                                                                                  # 기준일 미지정 시 한국 시간 오늘
        return {code for code, artifacts in self.tariff_artifacts(list(self.territories)).items()
                if policy.tariff_sources(artifacts, date_value)[0]}

    # ==============================================================
    # 검색 대상 청크, 품명, 벡터 검색
    # ==============================================================
    def load_chunks(self, policy: DataUsagePolicy) -> list[ChunkRow]:
        return self.select("select_chunks", {"case_ids": policy.allowed(CLSF_DECISION, RAG_PATH),                                                           # 사례 검색에 허용된 원천
                                             "rule_ids": policy.allowed(RULE_DOC, RAG_PATH)})                                                               # 해석 규정 검색에 허용된 원천

    def item_names(self, policy: DataUsagePolicy, words: list[str]) -> list[str]:
        """말이 들어 있는 품목분류명. 찾을 말이 없으면 DB 를 부르지 않음."""
        return [row["name"] for row in self.select("select_item_names", {"artifact_ids": policy.allowed(HS_CODE, SQL_PATH, RAG_PATH), "words": words})] if words else []

    def load_hs_headings(self, policy: DataUsagePolicy, as_of: str | None = None) -> list[HsHeadingRow]:
        return self.select("select_hs_headings", {"artifact_ids": policy.allowed(HS_CODE, SQL_PATH, RAG_PATH),                                              # 정책 허용 품명 파일
                                                  "as_of_date": as_of or today_text()})

    # ==============================================================
    # 관세청 표준품명과 규격 줄 (HSK 10자리 정확 조회, 정책이 허용한 원천, 기준일에 유효한 줄)
    # 네 패키지가 같은 열 이름과 순서로 돌려준다. 규격이 없는 품명은 규격 열이 비어 있는 한 줄. 분류 판단에는 쓰지 않는다
    # ==============================================================
    def standard_item_lines(self, policy: DataUsagePolicy, hs_code: str, as_of: str | None = None) -> list[dict]:
        found: list[dict] = []

        for item in self.select("select_standard_items", {"artifact_ids": policy.allowed(STANDARD_ITEM, SQL_PATH, GRAPH_PATH), "hs_code": hs_code}):
            for line in json.loads(item["specs_json"]):  # 원천 파일의 줄 순서 그대로
                spec: dict = dict(zip(item["spec_columns"], line))

                if spec["valid_start_date"] <= (as_of or today_text()) <= spec["valid_end_date"]:
                    found.append({name: item[name] for name in ("item_no", "item_name", "name_ko", "name_en")}
                                 | {"spec_no": spec["source_spec_no"], "spec_order": spec["source_spec_order"], "spec_name": spec["spec_nm_ko"],
                                    "spec_value": spec["spec_value"], "detail": spec["detail_text"], "usage_note": spec["usage_raw"]})
        return found

    # ==============================================================
    # 호(4자리) 아래 분류 계층 전체를 DB 의 부모 관계로 한 번에 읽음 (5·7~9자리 중간 묶음 포함, 번호 순서)
    # 반환 [{"code": 번호, "parent": DB 의 부모 번호, "name": 품명}]. 화면용 트리로 바꾸는 일은 build_nodes 가 함
    # ==============================================================
    def code_tree(self, policy: DataUsagePolicy, headings: list[str], as_of: str | None = None) -> list[dict]:
        if not headings:
            return []
        rows: list[dict] = self.select("select_code_tree", {"artifact_ids": policy.allowed(HS_CODE, SQL_PATH, RAG_PATH), "headings": headings,
                                                            "as_of_date": as_of or today_text()})
        return [{"code": row["hs_code"], "parent": row["parent_code"] or "", "name": row["name_ko"] or ""} for row in rows]

    # ==============================================================
    # HS 6자리 아래 한국 10자리 세번과 품명 (HS_CODE 정책이 허용한 원천, 기준일 판본 하나)
    # 반환 {HS 6자리: [{"code": 10자리, "name": 품명}]}. 그래프에 없는 6자리는 빈 목록
    # ==============================================================
    def national_codes(self, policy: DataUsagePolicy, hs6_codes: list[str], as_of: str | None = None) -> dict[str, list[dict]]:
        codes: list[str] = list(dict.fromkeys(code for code in hs6_codes if len(code) == 6))                                                                # 6자리만, 순서 유지·중복 제거
        found: dict[str, list[dict]] = {code: [] for code in codes}                                                                                         # 6자리마다 빈 목록으로 시작
        if not codes:                                                                                                                                       # 조회할 번호가 없으면
            return found                                                                                                                                    # Neo4j 를 부르지 않고 반환
        for row in self.select("select_national_codes", {"artifact_ids": policy.allowed(HS_CODE, SQL_PATH, RAG_PATH), "hs6_codes": codes,                   # 정책 허용 품명 파일·6자리 목록
                                                         "as_of_date": as_of or today_text()}):
            groups: list[str] = [name for name in row.get("group_names") or [] if name]                                        # 6자리와 10자리 사이의 묶음
            found.setdefault(row["hs6"], []).append({"code": row["hs_code"], "name": row["name_ko"] or ""}
                                                    | ({"groups": groups} if groups else {}))                                                 # 6자리별로 {10자리, 품명} 누적
        return found                                                                                                                                        # {hs6: [{code, name}]}

    # ==============================================================
    # 호(4자리) 아래 한국 HSK 6자리와 품명·5자리 묶음 이름 (HS_CODE 정책이 허용한 원천, 기준일 판본 하나)
    # 반환 {호 4자리: [{"code": 6자리, "name": 품명, "group": 5자리 묶음 이름 또는 ""}]}
    # ==============================================================
    def heading_sixes(self, policy: DataUsagePolicy, headings: list[str], as_of: str | None = None) -> dict[str, list[dict]]:
        codes: list[str] = list(dict.fromkeys(code for code in headings if len(code) == 4))                                                                 # 4자리만, 순서 유지·중복 제거
        found: dict[str, list[dict]] = {code: [] for code in codes}                                                                                         # 호마다 빈 목록으로 시작
        if not codes:                                                                                                                                       # 조회할 호가 없으면
            return found                                                                                                                                    # Neo4j 를 부르지 않고 반환
        for row in self.select("select_heading_sixes", {"artifact_ids": policy.allowed(HS_CODE, SQL_PATH, RAG_PATH), "headings": codes,                     # 정책 허용 품명 파일·호 목록
                                                        "as_of_date": as_of or today_text()}):
            found.setdefault(row["heading"], []).append({"code": row["hs6"], "name": row["name_ko"] or "", "group": row["group_name_ko"] or ""})            # 호별로 {6자리, 품명, 묶음 이름} 누적
        return found                                                                                                                                        # {호: [{code, name, group}]}

    def fused_chunks(self, policy: DataUsagePolicy, vector: list[float], keyword_ids: dict[str, list[str]], search_count: int,
                     limit: int) -> dict[str, list[dict]]:
        """종류별 통합 검색 결과 {문서 종류: [{chunk_id, vector_rank, keyword_rank, similarity, rrf_score, final_rank}]}.

        BM25 순위(청크 ID 목록)는 Python(Kiwi+BM25)이 만들어 바인드로 전달하고, 코사인 검색·RRF·상위 후보 선정은 한 Cypher 에서 처리한다.
        """
        rows = self.select("select_fused_chunks",
                           {"vector": vector, "candidate_count": 1000, "search_count": search_count, "fused_count": limit, "rrf_c": RRF_C,
                            "case_keyword_ids": keyword_ids["CLASSIFICATION_DECISION"], "rule_keyword_ids": keyword_ids["CLASSIFICATION_RULE"],
                            "case_artifact_ids": policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH),
                            "rule_artifact_ids": policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH)})                                           # 사례·규정의 허용 원천을 각각 바인드
        return fused_rows(rows)                                                                                # 순위 행을 종류별 목록으로 정리

    # ==============================================================
    # 묶음 B: 통합 검색 + 질문 연번·상위 사례의 근거 결정 고르기 + 결정 원문·번호 항목을 Neo4j 한 번으로 읽는다 (select_search_bundle)
    # 입력: fused_chunks 의 인자 + 질문에 적힌 연번, 근거 결정 상한. 검색어 1개·비교 대상 없음일 때만 쓴다.
    # 반환: (종류별 순위 행, 고른 순서(pick_order)대로의 결정 행). 결정 행은 decision_cases 로 근거 문서가 된다.
    # ==============================================================
    def search_bundle(self, policy: DataUsagePolicy, vector: list[float], keyword_ids: dict[str, list[str]], search_count: int,
                      fused_count: int, entries: list[int], max_cases: int) -> tuple[dict[str, list[dict]], list[dict]]:
        rows = self.select("select_search_bundle",
                           {"vector": vector, "candidate_count": 1000, "search_count": search_count, "fused_count": fused_count, "rrf_c": RRF_C,
                            "case_keyword_ids": keyword_ids["CLASSIFICATION_DECISION"], "rule_keyword_ids": keyword_ids["CLASSIFICATION_RULE"],
                            "case_artifact_ids": policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH),
                            "rule_artifact_ids": policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH),
                            "entries": list(entries), "artifact_ids": policy.allowed(CLSF_DECISION, RAG_PATH),
                            "max_cases": max_cases})                                                           # 검색 바인드와 결정 고르기 바인드를 한 문장에 전달
        return fused_rows(rows[0]["chunks"]), sorted(rows[0]["decisions"], key=lambda row: row["pick_order"])  # 순위 행과 고른 순서의 결정 행

    def search_chunks_by_vector(self, policy: DataUsagePolicy, vector: list[float], document_kind: str,
                                limit: int) -> list[tuple[str, float]]:
        """[(청크 ID, 코사인 유사도)]. Neo4j 점수 (1 + 코사인) / 2 를 코사인 유사도로 되돌린다. 허용 파일만 대상이다."""
        data_kind = CLSF_DECISION if document_kind == "CLASSIFICATION_DECISION" else RULE_DOC                                                               # 문서 종류를 정책 종류로
        rows = self.select("select_chunks_by_vector",
                           {"vector": vector, "document_kind": document_kind, "limit_count": limit, "candidate_count": 1000,                                # 인덱스 후보를 충분히 받고 허용 파일로 거름
                            "artifact_ids": policy.allowed(data_kind, RAG_PATH, EMBEDDING_PATH)})
        return [(row["chunk_id"], 2.0 * float(row["score"]) - 1.0) for row in rows]

    def decision_ids_by_entry(self, policy: DataUsagePolicy, entries: list[int]) -> list[str]:
        if not entries:                                                                                                                                     # 연번이 없으면 조회하지 않음
            return []
        rows = self.select("select_decision_ids_by_entry",
                           {"entries": entries, "artifact_ids": policy.allowed(CLSF_DECISION, RAG_PATH)})
        return [row["classification_decision_id"] for row in rows]


    # ==============================================================
    # 허용된 결정과 품목번호를 결합해 입력 ID 순서로 근거 문서 반환
    # ==============================================================
    def decision_documents(self, policy: DataUsagePolicy, ids: list[str]) -> list[CaseDocument]:
        """결정 ID 순서대로의 근거 문서 목록 (허용되지 않았거나 없는 결정은 빠진다)."""

        return list(self.decision_document_map(policy, ids).values())

    # ==============================================================
    # 같은 조립을 결정 ID 를 키로 돌려준다. 여러 결정을 한 번에 조회해 ID 로 바로 찾을 때 쓴다.
    # ==============================================================
    def decision_document_map(self, policy: DataUsagePolicy, ids: list[str]) -> dict[str, CaseDocument]:
        """결정 ID → 근거 문서. 번호는 자동 추출 값이라 그렇게 표시한다."""

        if not ids:                                                                                                                                         # 실제 조회할 ID가 없으면 SQL을 호출하지 않음
            return {}                                                                                                                                       # 근거 문서가 없음을 빈 목록으로 호출자에게 반환

        # --------------------------------------------------------------
        # 1단계: 허용된 출처의 결정 원문 행 조회
        # --------------------------------------------------------------
        rows = {row["classification_decision_id"]: row for row in self.select(                                                                              # 허용 원천의 결정만 품목번호 조회 대상으로 삼음
            "select_decisions", {"ids": ids, "artifact_ids": policy.allowed(CLSF_DECISION, RAG_PATH)})}

        # --------------------------------------------------------------
        # 2단계: 결정 ID 순서대로 근거 문서 조립 (허용되지 않았거나 없는 결정은 빠진다)
        # --------------------------------------------------------------
        return {decision_id: self.case_document(rows[decision_id]) for decision_id in ids                                               # 요청 순서를 지킨 사례 근거 문서 사전 반환
                if decision_id in rows and has_body(rows[decision_id])}                                                          # 원문 본문이 없는 결정은 근거에서 제외

    # ==============================================================
    # 묶음 B·D 가 돌려준 결정 행(고른 순서)을 근거 문서 목록으로 변환
    # ==============================================================
    def decision_cases(self, rows: list[dict]) -> list[CaseDocument]:
        by_id = {row["classification_decision_id"]: row for row in rows}                                       # select_decisions 처럼 결정 ID 당 한 행(같은 ID 가 겹치면 마지막 행)
        return [self.case_document(row) for row in by_id.values() if has_body(row)]                            # 행 순서(pick_order)를 그대로 유지, 본문 없는 결정은 제외

    # ==============================================================
    # 결정 한 행(select_decisions 의 한 행 또는 묶음의 decisions 한 행)을 근거 문서로 조립
    # 번호 항목(items)은 같은 행에 묶여 와서 별도 조회가 없다. 번호는 자동 추출 값이라 그렇게 표시한다.
    # ==============================================================
    def case_document(self, row: dict) -> CaseDocument:
        codes: list[dict] = row["items"]                                                                                                              # 추출 번호가 없는 결정도 원문은 유지
        status = STATUS_NAMES.get(row["decision_status_code"], row["decision_status_code"])                                                             # 번호와 함께 표시할 결정 상태 이름을 조회
        lines: list[str] = [f"품목분류 변경고시 연번 {row['notice_entry_no']}: {row['item_name']}",                                                               # 결정 고시 원문과 메타데이터를 LLM 입력용 근거 문장으로 구성
                            f"고시 {row['decision_ref_no'] or '번호 미확인'} · 공표일 {row['published_on'] or '미확인'} · {row['agency_name']}"
                            f" · 상태 {status}"]

        if row["successor_entry_raw"]:                                                                                                                  # 원천에 후속 변경 연번이 있을 때만 재변경 정보를 추가
            lines.append(f"이 결정은 연번 {row['successor_entry_raw']} 로 다시 변경되었다.")                                                                          # 후속 연번을 확정 해석이 아닌 원문 연결 정보로 제공

        for role, label in (("PREVIOUS", "변경 전"), ("DECIDED", "변경 후(결정)")):                                                                             # 코드 역할별로 변경 전·결정된 번호를 분리
            found = [f"{code['hs_code_raw']}({MATCH_NAMES[code['current_match_code']]})"                                                                # 현재 HSK 대조 결과를 코드별 상태와 함께 변경 전·후 목록으로 모음
                     for code in codes if code["code_role_code"] == role]                                                                               # 현재 결정의 PREVIOUS 또는 DECIDED 역할 코드만 선택

            if found:                                                                                                                                   # 해당 역할 코드가 있을 때만 본문 줄 생성
                lines.append(f"{label} 번호(자동 추출, 구성품·대안 구분은 원문 확인): {', '.join(found)}")                                                                # 자동 추출 코드가 법적 확정 분류가 아님을 표시
        body = row["location_body"][:CASE_TEXT_LIMIT]                                                                                                   # 답변 입력 크기를 제한해 원문 발췌를 보존
        decided: list[str] = [c["hs_code_raw"] for c in codes if c["code_role_code"] == "DECIDED"]                                                      # 결정된 역할로 원문 번호를 나중에 검증할 후보 목록
        goods: list[NumberedGood] = numbered_goods(body, decided)                                                                                       # 자동 추출 세번과 원문 품목을 확실히 연결할 수 있는 경우만 표시

        if goods:                                                                                                                                       # 원문 표식과 품명이 모호하지 않을 때만 연결 표를 노출
            lines.append("[품목별 변경 후 번호 (아래 원문의 품명 번호와 ①·② 를 짝지음)]\n"
                         + "\n".join(f"{g['mark']} {g['item']} → {g['hs_code']}" for g in goods))                                                       # 표식을 유지한 매핑을 문장형 근거에 덧붙임
        lines.append(f"[고시 원문]\n{body}")                                                                                                                # 추출·해석과 대조할 수 있도록 원문 발췌를 마지막에 보존
        return {                                                                                                                              # 반환 행 하나를 추적 ID·표시 제목·근거 원문을 가진 문서로 정규화
            "id": f"CASE:{row['notice_entry_no']}", "kind": "case",                                                                                     # 고시 연번으로 추적 가능한 CASE 문서 ID 구성
            "title": f"연번 {row['notice_entry_no']} {one_line(row['item_name'])[:60]}", "text": "\n".join(lines),                                        # 제목을 제한 길이로 만들고 설명 줄과 고시 원문을 합침
            "locator": row["source_locator"], "source": self.source(row["source_key"], row["canonical_url"]),                                           # 원천 문서 위치와 고유 URL 우선 출처 정보를 연결
            "decision": {"entry_no": row["notice_entry_no"], "item_name": row["item_name"], "status": status,
                         "published_on": str(row["published_on"] or ""),
                         "decided_codes": decided, "goods": goods,
                         "decided_hs6": [c["hs6_code"] for c in codes if c["code_role_code"] == "DECIDED"],
                         "review_state": row["review_state"]},
        }

    # ==============================================================
    # 관세율: 세번 노드의 JSON 속성을 정확 조회하고 유효기간·적용 조건은 여기서 판정
    # 세관장 확인 대상(수입 요건)을 HS 6자리로 읽는다. imex 는 수집 때 넘긴 수출입 구분 코드(기본 2)
    # 반환 {HS 6자리: {"checked": 조회한 10자리 번호 수, "total": 그 6자리의 10자리 번호 수, "items": 요건 행 목록}}. 조회 기록이 없으면 checked 0
    # ==============================================================
    def customs_confirm(self, hs6_codes: list[str], imex: str = "2") -> dict[str, dict]:
        rows = self.select("select_customs_confirm", {"hs6_codes": list(dict.fromkeys(hs6_codes)), "imex": imex, "as_of_date": today_text()})
        return {row["hs6"]: {"checked": row["checked"], "total": row["total"], "items": row["items"]} for row in rows}

    # ==============================================================
    # 반환 {(관세 영역, HS 6자리): 세율 행 목록}. 구성 요소는 각 행의 components 에 모은다.
    # as_of(YYYYMMDD)는 유효기간을 평가할 날짜이며 없으면 조회 당일이다. 원천 자료 기준일과 다른 의미다.
    # ==============================================================
    def rates_for(self, policy: DataUsagePolicy, territories: list[str], hs6_codes: list[str], as_of: str | None = None,
                  artifacts: dict[str, list[str]] | None = None) -> dict[tuple[str, str], list[TariffRateRow]]:
        date_value = as_of or today_text()                                                                                                                  # 질문 기준일을 우선하며 없으면 조회 당일
        known = dict(artifacts or {})                                                                                                       # 호출자가 넘긴 원천 목록(묶음 A 결과)을 복사
        missing = [code for code in territories if code not in known]                                                                       # 원천을 아직 모르는 영역만 다시 읽는다

        if missing:
            known |= self.tariff_artifacts(missing)                                                                                         # select_tariff_artifacts: 목록에 없는 영역일 때만
        allowed = [artifact for code in dict.fromkeys(territories) for artifact in policy.tariff_sources(known[code], date_value)[0]]       # 기준일 사용 정책을 통과한 원천 파일만 Cypher 바인드로 전달

        if not allowed:                                                                                                                                     # 허용된 세율 원천이 없으면 조회하지 않음
            return {}
        confirmed_only = date_value < today_text()                                                                                                          # 평가일이 과거이면 유효 시작일이 확인된 세율만
        grouped: dict[tuple[str, str], list[TariffRateRow]] = {}                                                                                            # 관세 영역과 HS6 를 복합 키로 묶음
        rows = self.select("select_rate_codes", {"territories": list(territories), "hs6_codes": list(dict.fromkeys(hs6_codes)),
                                                 "artifact_ids": allowed, "name_ids": policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)})

        for row in rows:                                                                                                                                    # 세번 노드 하나의 세율 JSON 을 행으로 풀어 냄
            names = json.loads(row["code_names_json"])                                                                                                      # 코드 -> 이름 대조표(세율 구분·용도 부호)
            entry_constants = {key.lower(): value for key, value in json.loads(row["entry_constants_json"]).items()}                                        # 묶음 전체에 같은 세율 열
            component_constants = {key.lower(): value for key, value in json.loads(row["component_constants_json"]).items()}                                # 묶음 전체에 같은 구성 요소 열
            territory = row["territory_code"]

            for entry in json.loads(row["rates_json"]):
                merged = {**entry_constants, **entry}                                                                                                       # 묶음 상수와 세번별 값을 합침
                start, end = merged.get("valid_start_date"), merged.get("valid_end_date")                                                                   # 유효 시작일·종료일
                in_period = ((start is None or start <= date_value) and (end is None or end == OPEN_END_DATE or end >= date_value)
                             and not (confirmed_only and start is None))                                                                                    # 양쪽 경계 포함 유효기간 판정
                korean_or_open = (merged.get("agreement_label") is None or merged.get("origin_country_cd") in (None, "KOR"))                                # 협정 세율은 원산지가 한국이거나 구분 없는 열만

                if not (in_period and korean_or_open):                                                                                                      # 기준일에 쓸 수 없는 세율
                    continue

                if not shown_rate_kind(merged.get("rate_kind_cd")):                                                               # 한미 FTA 가 아닌 협정세율은 뺌
                    continue
                base: dict = {
                    "territory_code": territory, "hs6_code": merged["hs6_cd"], "tariff_entry_id": merged["tariff_entry_id"],
                    "national_code_raw": merged["national_cd_raw"], "name_ko": row["name_ko"], "name_en": row["name_en"],
                    "rate_kind_code": merged.get("rate_kind_cd"), "rate_kind_name": names["rate_kind_cd"].get(merged.get("rate_kind_cd")),
                    "agreement_label": merged.get("agreement_label"), "origin_country_code": merged.get("origin_country_cd"),
                    "origin_condition": merged.get("origin_condition"), "usage_code": merged.get("usage_cd"),
                    "usage_name": names["usage_cd"].get(merged.get("usage_cd")), "rate_form_code": merged.get("rate_form_cd"),
                    "combine_rule_code": merged.get("combine_rule_cd"), "rate_expression": merged.get("rate_expression"),
                    "valid_start_date": start, "valid_end_date": end, "source_as_of": row["source_as_of"],
                    "validity_status": START_UNKNOWN if start is None else "CONFIRMED", "basis_raw": merged.get("basis_raw"),
                    "note_text": merged.get("note_text"), "source_key": row["source_key"], "source_artifact_id": row["source_artifact_id"],
                    "file_name": row["file_name"], "sheet_no": int(merged["sheet_no"]), "row_no": int(merged["row_no"])}
                parts: list[dict] = []                                                                                                                      # 구성 요소마다 세율 행 정보에 구성 열을 덧붙인 행

                for component in entry.get("components", []):
                    part = {**component_constants, **component}
                    parts.append({**base, "component_no": int(part["component_no"]), "component_kind": part["component_kind"],
                                  "rate_percent": Decimal(part["rate_percent"]) if part.get("rate_percent") is not None else None,
                                  "unit_amount": Decimal(part["unit_amt"]) if part.get("unit_amt") is not None else None,
                                  "currency_code": part.get("currency_cd"), "quantity_unit": part.get("qty_unit"),
                                  "condition_text": part.get("condition_text")})
                first = parts[0] if parts else {**base, "component_no": None, "component_kind": None, "rate_percent": None,
                                                "unit_amount": None, "currency_code": None, "quantity_unit": None, "condition_text": None}
                rate: TariffRateRow = {**first, "territory": territory, "hs6": merged["hs6_cd"], "components": parts}                                       # 첫 구성 행이 대표 행, 구성 요소는 따로 모음

                if territory == "KOR" and not rate["source_as_of"]:                                                                                         # 한국 자료의 원천 기준일이 없으면 정책의 확정값 사용
                    rate["source_as_of"] = policy.korean_tariff_as_of(rate["source_artifact_id"])
                grouped.setdefault((territory, merged["hs6_cd"]), []).append(rate)

        for rates in grouped.values():                                                                                                                      # 이전 정렬 기준: 국가 세번, 협정, 세율 구분, 세율 ID
            rates.sort(key=lambda rate: (rate["national_code_raw"], rate["agreement_label"] or "", rate["rate_kind_code"] or "", rate["tariff_entry_id"]))
        return grouped

    def rates(self, policy: DataUsagePolicy, territory: str, hs6: str) -> list[TariffRateRow]:
        return self.rates_for(policy, [territory], [hs6]).get((territory, hs6), [])


    # ==============================================================
    # 정확 조회한 관세율을 답변용 문자열과 화면용 행 목록으로 변환
    # 입력: 관세 영역, HS6, 세번 접두어, 조회 행
    # 반환: 출처·원문·세율 행을 담은 근거 문서 또는 None
    # ==============================================================
    def tariff_document(self, territory: str, hs6: str, prefix: str, rates: list[TariffRateRow],
                        chosen: str = "") -> TariffDocument | None:
        """한 관세 영역·HS 6자리의 관세율 근거. prefix 를 주면 그 세번만 (없으면 6자리 전체)."""

        # --------------------------------------------------------------
        # 1단계: 표시할 세율 선별 (세번 접두 조건이 맞는 행, 없으면 전체)
        # --------------------------------------------------------------
        narrowed = [rate for rate in rates if rate["national_code_raw"].startswith(prefix)]                                                                 # 요청한 접두어가 있으면 그 세번을 우선하며 일치가 없으면 전체 유지
        rates = narrowed or rates                                                                                                                           # 일치 항목이 없으면 검색된 HS6 전체 세율을 보존

        if not rates:                                                                                                                                       # 표시할 세율이 없으면 관세율 근거 문서를 만들지 않음
            return None                                                                                                                                     # 검색 결과 없음과 구조화 근거 문서 생성을 구분
        by_code: dict[str, list[TariffRateRow]] = {}                                                                                                        # 국가 세번별 기본·협정 세율 행을 묶을 결과 사전

        for rate in rates:                                                                                                                                  # 국가 세번 하나에 여러 세율과 협정이 연결될 수 있음
            by_code.setdefault(rate["national_code_raw"], []).append(rate)                                                                                  # 세번별 목록에 현재 원천 세율 행을 누적

        # --------------------------------------------------------------
        # 2단계: 안내 문구 구성 (영역 이름·원천 기준일·법적 효력 고지)
        # --------------------------------------------------------------
        name = self.territories[territory]                                                                                                                  # 관세 영역 코드에 해당하는 표시 이름
        first = rates[0]                                                                                                                                    # 동일 조회 그룹의 출처 표기는 첫 세율 행에서 읽음
        lines: list[str] = [f"{name}({territory}) 수입 관세율, HS {hs6} (DB 정형 조회값)",                                                                            # 세율 근거 문서의 제목·요약에 쓸 품목과 조회 결과 유형 구성
                            f"국가 세번 {len(by_code)}개" + (f" 중 {MAX_TARIFF_LINES}개 표시" if len(by_code) > MAX_TARIFF_LINES else "")]

        as_of = first["source_as_of"]                                                                                                                       # 원천 자료 기준일 (법적 시행일이 아님)
        lines.append(f"원천 자료 기준일 {date_text(as_of)} (법적 시행일이 아님)")                                                                                          # 답변에 법적 시행일로 오인하지 말라는 주의와 함께 표시

        if territory == "KOR":                                                                                                                              # 한국 세율 구분에는 공식 코드 이름과 실제 거래 적용 조건이 다름
            lines.append("세율 구분 부호의 명칭은 관세청 관세율구분코드의 공식 명칭이다. 거래에 실제로 적용되는 세율은 법령·협정·원산지·용도 조건으로 확인해야 한다.")                                                 # 조건 판단을 대신하지 않음을 원문 근거와 함께 고지
        else:
            lines.append(f"관세율표 표기 {first['basis_raw']}. 법적 효력이 없는 참고자료다. 외국 세율 구분은 프로젝트 분류이며 한국 부호와 같은 뜻이 아니다.")                                           # 외국 자료의 원천 분류를 한국 공식 부호로 오해하지 않도록 설명

        # --------------------------------------------------------------
        # 3단계: 세번별 세율 행 문구 작성 (유효기간 표시 여부 판단 포함)
        # --------------------------------------------------------------
        mixed: bool = (any(rate["validity_status"] == START_UNKNOWN for rate in rates)
                       and any(rate["validity_status"] != START_UNKNOWN for rate in rates))
        shown: list[TariffRateRow] = []                                                                                                                     # 표시 대상 세번의 구조화 세율 행을 모음

        listed: dict[str, list[TariffRateRow]] = dict(list(by_code.items())[:MAX_TARIFF_LINES])                          # 근거 본문에 담을 세번
        if chosen in by_code:                                                                                             # 고른 번호는 개수 제한과 상관없이 담음
            listed[chosen] = by_code[chosen]
        elif chosen:
            lines.append(f"세번 {chosen} (사용자가 고른 번호): 이 번호의 세율 자료 없음")

        for code, items in listed.items():
            items = sorted(items, key=rate_priority)                                                                                                        # 우선 표시할 기본·MFN과 주요 세율 부호를 앞에 배치
            lines.append(f"세번 {code} {one_line(items[0]['name_ko'] or items[0]['name_en'])[:120]}" + (" (사용자가 고른 번호)" if code == chosen else ""))                                                         # 세번 번호와 대표 한글·영문 품명을 제목 행으로 추가
            lines += [format_rate(rate, mixed) for rate in items[:MAX_RATE_ROWS]]                                                                           # 세번별 최대 행까지만 원문 및 구성 요소 설명을 추가
            shown += items                                                                                                                                  # 화면 표와 상세 보기는 조회한 세율을 모두 쓴다

            if len(items) > MAX_RATE_ROWS:                                                                                                                  # 표시 상한을 넘긴 세율이 있는 경우 생략량 안내
                lines.append(f"  · 그 밖의 세율 {len(items) - MAX_RATE_ROWS}행 생략")                                                                               # 실제 생략 행 수를 사용자에게 알림

        # --------------------------------------------------------------
        # 4단계: 화면 상세 표 행 구성과 근거 문서 조립
        # --------------------------------------------------------------
        rate_lines: list[TariffRateLine] = []                                                                                                               # 화면 상세 표에 쓸 세율 행 목록

        document: TariffDocument = {                                                                                                                        # 원래 순서대로 만든 결과 dict. source()는 세율 행 계산보다 먼저 호출됨
            "id": f"TARIFF:{territory}:{hs6}", "kind": "tariff", "title": f"{name} 관세율 HS {hs6}",                                                           # 영역·HS6 조합을 고유 근거 ID와 제목에 기록
            "text": "\n".join(lines), "locator": f"{first['file_name']} 시트 {first['sheet_no']} {first['row_no']}행 부터",                                      # 요약 문장과 원천 파일의 시트·행 위치를 구성
            "source": self.source(first["source_key"]),                                                                                                     # 원천 키에 등록된 기관·URL·이용 안내 연결
            "territory_name": name, "hs6": hs6, "national_count": len(by_code),                                                                             # 화면 표가 사용할 영역·HS6과 전체 세번 수
            "shown_count": min(len(by_code), MAX_TARIFF_LINES) + (chosen in list(by_code)[MAX_TARIFF_LINES:]), "basis": one_line(first["basis_raw"]),                                                      # 출력한 세번 수 상한과 원천 관세율표 표시를 보존
            "source_artifact_ids": sorted({rate["source_artifact_id"] for rate in rates}),                                                                  # 중복 없는 원천 ID를 정렬해 근거 추적 정보로 보존
            "source_as_of": as_of, "start_unknown_count": sum(rate["validity_status"] == START_UNKNOWN for rate in rates),                                  # 원천 기준일과 시작일 미확인 행 수 기록
            "rates": rate_lines,
            "hidden_rates": [],
        }

        rest: list[TariffRateRow] = ([rate for code, items in by_code.items() if code not in listed for rate in sorted(items, key=rate_priority)]
                                     if territory == "KOR" else [])  # 한국은 화면에서 어느 10자리를 골라도 세율을 찾게 제한 밖 행도 담음

        for target, source_rows in ((rate_lines, shown), (document["hidden_rates"], rest)):

            for rate in source_rows:
                target.append({"territory": territory, "hs6": hs6, "national_code": rate["national_code_raw"],                                              # 국가 세번·세율 종류·원문·해석·유효기간·원천 위치를 한 행으로 구성
                               "national_name": one_line(rate["name_ko"] or rate["name_en"]),
                               "rate_kind": rate["agreement_label"] or rate["rate_kind_code"],
                               "raw": one_line(rate["rate_expression"]), "value": rate_value(rate),
                               "form": rate["rate_form_code"], "agreement": rate["agreement_label"],
                               "rate_kind_name": rate["rate_kind_name"], "validity": rate["validity_status"],
                               "valid_start": rate["valid_start_date"], "valid_end": rate["valid_end_date"],
                               "source_as_of": rate["source_as_of"],
                               "row": f"{rate['file_name']} {rate['row_no']}행"})

        return document                                                                                                                                     # 세율 행까지 채운 근거 문서를 반환
