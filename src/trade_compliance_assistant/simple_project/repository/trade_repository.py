"""Oracle(TCA_ 테이블)에서 청크·결정 사례·품명·관세율을 읽는 Repository. SQL 은 trade_repository.sql 에 있습니다.

테이블·컬럼 이름과 값의 해석은 이 파일에만 둔다.
근거 문서 모양: {"id", "kind", "title", "text", "locator", "source": {"title", "provider", "url", "notice"}}
  id 예: CASE:193 · RULE:42 · TARIFF:VNM:330499
"""

import json                                                                                                                                # 목록 바인드를 JSON 배열 문자열로 전달
import logging
import re                                                                                                                                  # 고시 원문의 ①·② 품목과 번호 대응 읽기
from array import array                                                                                                                    # Oracle VECTOR 바인드
from datetime import datetime, time, timedelta, timezone                                                                                   # Oracle DATE 를 날짜로 변환, 한국 시간 기준 당일
from decimal import Decimal                                                                                                                # 세율 숫자의 정확한 표기
from functools import cached_property
from time import perf_counter                                                                                                              # 요청 안에서 한 번만 읽는 기준 정보
from threading import RLock                                                                                                                # 여러 요청이 동시에 첫 연결을 만들지 못하게 하는 재진입 잠금
from pathlib import Path                                                                                                                   # SQL Mapper 폴더 위치

from common.oracle_db_session import OracleDbSession                                                                    # SQL 실행·SQL 로그를 맡는 Common 세션
from common.query_log_config import attach_query_log_handlers, load_project_environment                                 # 조회 시 SQL 로그를 연결하고 접속 환경을 로딩
from common.query_logger import QueryLogger                                                                             # 비밀번호·키 바인드 마스킹 기본 목록
from ..model.evidence_model import CaseDocument, NumberedGood, SourceInfo, TariffDocument, TariffRateLine                                  # 결정 사례·관세율 문서와 출처 자료형
from ..model.search_model import ChunkRow, HsHeadingRow                                                                                    # 청크·HS 품명 SQL 행 자료형
from ..model.tariff_model import RateSqlRow, TariffRateRow                                                                                 # 관세율 SQL 행과 항목별 묶음 자료형

from ..performance import add_sql                                                                                                          # 요청별 Oracle 호출 횟수·시간 누적
from ..config import (SHOWN_FTA_PREFIXES, CASE_TEXT_LIMIT, DB_SCHEMA, DENIED_DB_USERS, MAX_RATE_ROWS, MAX_TARIFF_LINES, RRF_C,
                     sql_log_path)                                                                                                         # 스키마·허용되지 않는 계정·근거 발췌 및 관세 행 수 제한
from ..service.data_usage_service import (CLSF_DECISION, EMBEDDING_PATH, HS_CODE, RAG_PATH, RULE_DOC, SQL_PATH, STANDARD_ITEM,
                                 DataUsagePolicy)                                                                                          # 데이터 사용 정책 판정

logger = logging.getLogger(__name__)

STATUS_NAMES = {"ACTIVE": "유효", "REPLACED": "삭제 후 재변경", "DELETED": "삭제"}                                                                   # 결정 상태 코드를 근거 문서의 표시 이름으로 변환
MATCH_NAMES = {"EXACT": "현행 HSK 에 있음", "HS6_ONLY": "현행 HSK 에는 6자리만 있음", "NOT_FOUND": "현행 HSK 에 없음",
               "UNCHECKED": "확인 안 함"}                                                                                                      # 데이터베이스의 코드 일치 상태를 근거에 표시할 한글 이름으로 변환
START_UNKNOWN = "START_UNKNOWN"                                                                                                            # 유효 시작일이 원천에 없는 세율 (현재 적용 여부를 단정하지 않는다)
USAGE_COLUMNS = ("source_artifact_id", "data_kind_cd", "usage_no", "load_state_cd", "data_usage_cd", "release_key", "source_as_of",
                 "sql_allowed", "rag_allowed", "embedding_allowed")                                                                        # select_usage_policy 가 돌려주는 컬럼 (정책 서명의 입력)
OPEN_END_DATE = "99991231"                                                                                                                 # 종료일 미확정


# ==============================================================
# 읽기 전용 Oracle 세션 설정에 호출 옵션을 병합
# 입력: Mapper 폴더, 호출자가 덮어쓸 이름 있는 옵션
# 반환: 계정 확인과 바인드 로그 설정을 가진 Common 세션
# region create_session 상세 흐름
# **options는 이름 있는 인자를 dict로 받고 오른쪽 옵션이 기존 키를 우선한다.
# endregion
# ==============================================================
def create_session(mapper_root: Path, **options: object) -> OracleDbSession:
    """읽기 전용 Oracle 세션. ADMIN 계정은 거부하고 실제 접속 계정을 확인한다."""
    load_project_environment()                                                                                                             # Oracle 접속에 필요한 프로젝트 환경변수를 읽음
    settings = {"mapper_root": mapper_root, "camel_case_keys": False, "sql_log_mode": "replay",
                "sensitive_log_keys": QueryLogger.DEFAULT_SENSITIVE_KEYS, "read_only": True,
                "denied_users": DENIED_DB_USERS, "verify_session_user": True,
                "max_string_size": "EXTENDED"}                                                                                             # SQL 로그의 긴 문자열 표기 기준
    return OracleDbSession(**{**settings, **options})                                                                                      # 세션 생성자가 받는 키워드 인자로 설정값을 펼침


# ==============================================================
# Oracle 값 중 실수와 시각 없는 날짜를 업무 코드에서 쓰는 형식으로 변환
# ==============================================================
def python_value(value: object) -> object:
    """Oracle 드라이버의 값을 다루기 쉬운 형으로: 소수는 Decimal, 시각 없는 DATE 는 date."""

    if isinstance(value, float):                                                                                                           # 드라이버가 반환한 부동소수점은 정확한 소수 표기를 위해 변환
        return Decimal(repr(value))                                                                                                        # 실수의 문자열 표현을 거쳐 Decimal로 변환

    if isinstance(value, datetime) and value.tzinfo is None and value.time() == time.min:                                                  # Oracle DATE가 시간대 없는 자정이면 업무 날짜로 취급
        return value.date()                                                                                                                # Oracle DATE의 시각이 자정이고 시간대가 없으면 날짜만 사용
    return value                                                                                                                           # 변환 대상이 아닌 값은 드라이버 원래 자료형 유지


# ==============================================================
# 세율 숫자에서 의미 없는 소수점 아래 0을 지워 표시 문자열 반환
# ==============================================================
def number(value: Decimal | float | int | str) -> str:
    """Decimal('8.0000') -> '8', Decimal('6.5000') -> '6.5'."""
    text = f"{Decimal(str(value)):f}"                                                                                                      # 고정 소수점 문자열로 만들어 지수 표기를 피함
    return text.rstrip("0").rstrip(".") if "." in text else text                                                                           # 소수점이 있는 경우에만 끝의 0을 제거


# ==============================================================
# 허용 원천 ID 목록을 Oracle 목록 바인드용 JSON으로 변환
# ==============================================================
def id_list(ids: list[str]) -> str:
    """허용 원천 파일 ID 바인드. 비어 있으면 어떤 행도 일치하지 않는다."""
    return json.dumps(list(ids))                                                                                                           # Oracle에 ID 배열을 SQL 문자열 조립 없이 값으로 전달


# ==============================================================
# 통합 검색 순위 행을 종류별 목록으로 정리 (select_fused_chunks 와 select_search_bundle 의 CHUNK 행이 같이 쓴다)
# ==============================================================
def fused_rows(rows: list[dict]) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {"CLASSIFICATION_DECISION": [], "CLASSIFICATION_RULE": []}                                              # 종류별 최종 순위 목록
    for row in rows:                                                                                                                       # SQL 이 종류·최종 순위 순으로 정렬해 돌려줌
        result[row["document_kind"]].append({"chunk_id": row["chunk_id"], "vector_rank": None if row["vector_rank"] is None else int(row["vector_rank"]),
                                             "keyword_rank": None if row["keyword_rank"] is None else int(row["keyword_rank"]),
                                             "similarity": None if row["similarity"] is None else float(row["similarity"]),
                                             "rrf_score": float(row["rrf_score"]), "final_rank": int(row["final_rank"])})
    return result


# ==============================================================
# 공백과 개행을 한 칸으로 합쳐 원문을 한 줄로 표시
# ==============================================================
def one_line(text: str | None) -> str:
    return " ".join((text or "").split())                                                                                                  # None을 빈 문자열로 보고 연속 공백·개행을 한 칸으로 정리


# ==============================================================
# 세율 한 행의 표시
# 원문을 항상 보여 주고, DB 에 구성 요소(숫자)가 없으면 없다고 적는다. 숫자가 없는 것은 0% 가 아니다.
# ==============================================================
def component_text(part: RateSqlRow) -> str:

    if part["component_kind"] == "AD_VALOREM":                                                                                             # 종가세 구성 요소는 금액 비율로 표시
        return f"종가 {number(part['rate_percent'])}%"                                                                                       # 종가세는 가격 대비 백분율로 표현

    if part["unit_amount"] is not None:                                                                                                    # 단위당 세액이 있을 때만 종량세로 표현
        unit = f" {part['currency_code']}/{part['quantity_unit']}" if part["currency_code"] else " (통화·단위 원천에 없음)"                         # 통화가 확인될 때만 단위 문자열에 포함
        return f"종량 {number(part['unit_amount'])}{unit}"                                                                                   # 종량세는 수량 단위당 금액으로 표현
    return "기타 구성"                                                                                                                         # 수치 또는 종가·종량 구분이 없는 구성 요소 표시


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
    parts = [component_text(part) for part in rate["components"]]                                                                          # 각 구성 요소의 표시를 만든 목록

    if not parts:                                                                                                                          # 원천 숫자 해석이 없으면 0으로 간주하지 않음
        return "숫자 해석 없음 (무관세라는 뜻이 아님, 원문 확인)"                                                                                             # 빈 구성 요소에서 0퍼센트를 추정하지 않음
    joiner = {"SUM": " + ", "HIGHER_OF": " 와 비교해 큰 쪽 ", "LOWER_OF": " 와 비교해 작은 쪽 "}.get(rate["combine_rule_code"], " / ")                  # 원천 결합 규칙 코드를 사람이 읽는 연결 문구로 매핑
    value = joiner.join(parts)                                                                                                             # 복합세율은 원천의 결합 방식으로 구성 요소를 연결

    if rate["combine_rule_code"] in ("CONDITIONAL", "UNVERIFIED"):                                                                         # 결합 규칙이 조건부이거나 확인되지 않은 경우
        value += " (적용 조건·결합 방식 확인 필요)"                                                                                                    # 숫자 결과를 확정값으로 오해하지 않게 주의 표시 추가
    return value                                                                                                                           # 구성 요소와 원천 결합 규칙으로 만든 세율 표시 문자열


# ==============================================================
# 8자리 날짜를 연·월·일로 나누고 확인할 수 없으면 안내 문구 반환
# ==============================================================
def date_text(value: str | None) -> str:
    """YYYYMMDD 를 YYYY-MM-DD 로. 값이 없으면 "확인되지 않음"."""
    return f"{value[:4]}-{value[4:6]}-{value[6:]}" if value and len(value) == 8 else "확인되지 않음"                                             # 8자리 날짜만 하이픈 형식으로 바꾸고 그 밖은 미확인으로 표시


# ==============================================================
# 질문에 기준일이 없을 때 쓸 한국 시간의 당일 날짜 반환
# ==============================================================
def today_text() -> str:
    """조회 당일(한국 시간)의 YYYYMMDD. 사용자가 기준일을 말하지 않았을 때 세율의 유효기간을 평가하는 날짜다."""
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y%m%d")                                                                   # 서버 시간대와 무관하게 한국 기준 오늘 날짜를 문자열로 반환


# ==============================================================
# 세율의 적용 기간을 표시하고 시작일·종료일의 미확인 상태를 구분
# ==============================================================
def validity_text(rate: TariffRateRow) -> str:
    """세율 유효기간 표시 (원천 자료 기준일과 다른 의미). 양쪽 경계를 포함하며 종료일 99991231 은 종료일 미확정이다."""

    if rate["validity_status"] == START_UNKNOWN:                                                                                           # 시작일 자체가 원천에서 확인되지 않은 세율
        return "유효 시작일 확인되지 않음"                                                                                                            # 임의 날짜 대신 확인 불가 상태를 표시
    end = rate["valid_end_date"]                                                                                                           # 종료일 미확정 센티넬과 실제 종료일을 구분할 값
    return f"유효 {date_text(rate['valid_start_date'])} ~ " + ("종료일 미확정" if not end or end == OPEN_END_DATE else date_text(end))             # 양 끝 날짜를 표시하고 열린 종료 기간은 미확정으로 표기


# ==============================================================
# 관세 영역에 맞는 분류명과 원문·수치·유효기간을 한 행으로 표시
# ==============================================================
def format_rate(rate: TariffRateRow, mark_validity: bool = False) -> str:
    kind = rate["rate_kind_code"]                                                                                                          # 원천 세율 구분 코드
    kind_name = f" {rate['rate_kind_name']}" if rate["rate_kind_name"] else ""                                                             # 코드에 연결된 표시명이 있을 때만 뒤에 결합

    if rate["territory"] == "KOR":                                                                                                         # 한국 세율은 용도 코드가 세율 행 구분에 필요
        usage = ""                                                                                                                         # 용도 코드가 없으면 빈 문자열
        if rate["usage_code"]:                                                                                                             # 원천 용도 코드가 있을 때만 용도 표기를 만듦
            usage = f", 용도 부호 {rate['usage_code']}"                                                                                        # 용도 부호
            if rate["usage_name"]:                                                                                                         # 코드에 연결된 용도 명칭이 있을 때만 덧붙임
                usage += f" {rate['usage_name']}"                                                                                          # 용도 명칭
        name = f"세율 구분 부호 {kind}{kind_name}{usage}"                                                                                        # 한국 전용 세율·용도 식별 표기를 구성
    elif rate["agreement_label"]:                                                                                                          # 협정 이름이 있는 외국 세율은 원산지 조건을 함께 표시
        origin = rate["origin_country_code"] or "원산지 구분 없는 열"                                                                              # 원산지 값이 없으면 이를 명시하는 표시 문구 선택
        name = f"{rate['agreement_label']} 협정 세율 (원산지 {origin})"                                                                           # 협정 라벨과 원천 원산지 코드를 결합
    else:                                                                                                                                  # 한국 전용·협정 세율이 아닌 일반 세율의 원천 표시명 선택
        name = rate["rate_kind_name"] or kind                                                                                              # 협정 구분이 없으면 원천 표시명, 없으면 코드 사용
    # 유효기간은 확인된 세율과 아닌 세율이 섞였을 때만 확인된 쪽에 적는다. 미확인 안내는 답변마다 한 번만 하므로 행마다 반복하지 않는다.
    note = f" [{validity_text(rate)}]" if mark_validity and rate["validity_status"] != START_UNKNOWN else ""                               # 요청된 경우 유효기간이 확인된 행에만 기간을 붙임
    return f'  · {name}: 원문 "{one_line(rate["rate_expression"])[:200]}" → {rate_value(rate)}{note}'                                        # 원문 표현식과 수치 해석을 나란히 보여 주는 한 행 생성


# ==============================================================
# 기본·MFN 세율과 주요 세율 부호를 앞에 두는 정렬 키 반환
# ==============================================================
def rate_priority(rate: TariffRateRow) -> tuple[int, str, str]:
    """기본·MFN 세율과 한국 관련 협정을 앞에 둔다."""
    first = ("MFN", "BASE", "A", "C")                                                                                                      # 우선 표시할 세율 부호의 순서
    kind = rate["rate_kind_code"] or ""                                                                                                    # None도 빈 코드로 정렬 키에 넣어 비교 가능하게 함
    return (first.index(kind) if kind in first else len(first), rate["agreement_label"] or "", kind)                                       # 우선 세율, 협정명, 코드 순으로 안정된 정렬 기준 반환


# ==============================================================
# 고시 원문의 번호로 품목과 "변경후" HS 번호를 짝짓는다. 조금이라도 불명확하면 빈 목록 (원문만 전달)
# ==============================================================
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"                                                                                                           # 원문 표식의 위치를 0부터 대응시키는 순서 문자열
MARK = f"[{CIRCLED}]"                                                                                                                      # 정규식에 쓸 원문 번호 범위를 대괄호 문자 집합으로 표현
CODE_BLOCK = re.compile(r"변\s*경\s*후\s*HS\s*품목\s*번호\s*:(.*?)(?=ㅇ|\(시행일\)|\(적용일\)|$)", re.S)                                                 # 변경 후 번호 표 구간을 다음 안내 표식 전까지 추출
CODE_ENTRY = re.compile(rf"\s*({MARK})(?:\s*[~～〜\-]\s*({MARK}))?\s*(?:([^①-⑳:]{{1,40}}?)\s*:)?\s*"                                         # 표식 범위·품명 선택값·세번 표현을 순서대로 포착
                        r"제\s*(\d{4}\.\d{2}-\d{4})\s*호\s*[,、]?")
REFERENCE_LINE = re.compile(r"^(?:[가-힣]+\d*(?:과|실|원|센터)|감정|분석)\S*-\d+호?")                                                                  # 종전공문 번호 줄
DATE_LINE = re.compile(r"^\(?\d{4}\.")                                                                                                     # 표에서 번호 행 뒤에 붙는 날짜 행을 구분


# ==============================================================
# 고시 원문에 포함된 번호·품명·종전 공문 표를 행 순서대로 읽음
# 정상 표로 해석할 수 없으면 빈 목록을 반환해 추정한 품명을 근거로 쓰는 일을 피한다.
# ==============================================================
def table_names(body: str) -> list[str]:
    """"번호 / 품명 / 종전공문" 표의 품명을 1번부터. 행 구조를 끝까지 읽지 못하면 빈 목록."""
    lines = [line.strip() for line in body.splitlines() if line.strip()]                                                                   # 원문을 줄 단위로 나누고 공백뿐인 행을 제거
    header = next((i for i, line in enumerate(lines) if line.replace(" ", "") == "종전공문"), None)                                            # 헤더를 발견한 첫 행 번호를 얻고 없으면 None

    if header is None:                                                                                                                     # 0번 행도 유효하므로 truthy 검사 대신 None을 비교
        return []                                                                                                                          # 같은 품명에 다른 번호: 품명으로 구분 불가
    names: list[str] = []                                                                                                                  # 번호 순서대로 확인한 품명만 보관
    position = header + 1                                                                                                                  # 표 머리글 바로 다음 행부터 번호 검사를 시작

    while position < len(lines) and lines[position] == str(len(names) + 1):                                                                # 다음 번호가 기대한 행 번호와 일치할 동안만 표 읽기
        end = next((i for i in range(position + 1, len(lines))
                    if REFERENCE_LINE.match(lines[i].replace(" ", ""))), None)                                                             # 종전 공문 번호의 다음 시작 행을 품명 끝으로 선택
        name = " ".join(lines[position + 1:end]) if end else ""                                                                            # 번호와 종전 공문 사이의 여러 줄을 하나의 품명으로 합침

        if not name or re.search(MARK, name):                                                                                              # 행 안에 또 ①이 있으면 어느 번호인지 모른다
            return []                                                                                                                      # 연번 목록이 비어 있으면 SQL 실행을 생략
        names.append(name)                                                                                                                 # 표 번호 순서에 품명을 추가
        position = end + 1                                                                                                                 # 공문 번호 행 이후를 다음 번호 탐색 위치로 이동

        while position < len(lines) and DATE_LINE.match(lines[position].replace(" ", "")):
            position += 1                                                                                                                  # 표 행 사이의 날짜만 건너뛰고 다음 품명 번호를 찾음
    return [] if str(len(names) + 1) in lines[position:] else names                                                                        # 다음 번호가 남았으면 표를 끝까지 읽지 못한 것으로 처리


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
    blocks = CODE_BLOCK.findall(body)                                                                                                      # 원문에서 번호 표 영역을 모두 찾아 유일성부터 확인

    if len(blocks) != 1:
        return []                                                                                                                          # 같은 품명에 다른 번호: 품명으로 구분 불가
    codes: dict[int, str] = {}                                                                                                             # 동그라미 번호 인덱스별 결정 세번 저장
    labels: dict[int, str] = {}                                                                                                            # 번호 인덱스별 표에 적힌 품명 저장
    rest = blocks[0].strip()                                                                                                               # 파싱할 때마다 앞에서 읽은 문자열을 제거하는 잔여 영역

    while rest:
        entry = CODE_ENTRY.match(rest)                                                                                                     # 현재 시작 위치가 예상한 표식·세번 형식인지 검사

        if not entry:                                                                                                                      # 번호·코드 말고 다른 말이 섞여 있다
            return []                                                                                                                      # 연번 목록이 비어 있으면 SQL 실행을 생략
        first, last, label, code = entry.groups()                                                                                          # 정규식 그룹을 시작 표식·끝 표식·품명·세번으로 분해

        for index in range(CIRCLED.index(first), CIRCLED.index(last or first) + 1):
            if index in codes:                                                                                                             # 같은 표식에 두 세번을 붙일 수 없으므로 확정하지 않음
                return []                                                                                                                  # 같은 원문 표식에 번호가 중복되면 품목-번호 대응을 확정하지 않음
            codes[index], labels[index] = code, (label or "").strip()                                                                      # 번호 범위의 각 표식에 같은 세번과 선택 품명을 연결
        rest = rest[entry.end():].strip()                                                                                                  # 소비한 코드 표현을 빼 다음 번호 표현을 파싱

    if len(codes) < 2 or sorted(codes) != list(range(len(codes))) or set(codes.values()) != set(decided_codes):
        return []                                                                                                                          # 원문 결정번호와 개수·연속성·세번 집합이 다르면 근거 생성 중단
    names = [labels[i] for i in sorted(codes)]                                                                                             # 번호 표식 순서대로 품명 목록을 구성

    if not all(names):                                                                                                                     # 코드 블록에서 품명이 빠지면 표 형태 원문을 조회
        names = table_names(body)                                                                                                          # 고시 본문 표의 번호 순서로 품명 대응을 보완

    if len(names) != len(codes):                                                                                                           # 원문 표식과 표에서 읽은 품명 수가 다른지 확인
        return []                                                                                                                          # 모호한 대응은 추정하지 않고 번호별 표현을 생략

    if len({(name, codes[i]) for i, name in enumerate(names)}) != len(set(names)):
        return []                                                                                                                          # 같은 품명에 다른 번호: 품명으로 구분 불가
    return [{"mark": CIRCLED[i], "item": name, "hs_code": codes[i]} for i, name in enumerate(names)]                                       # 검증된 표식·품명·결정 번호만 화면 및 답변 근거 구조로 반환


# ==============================================================
# Oracle Mapper를 실행하고 조회 행을 서비스가 소비하는 근거 구조로 변환
# 세션을 첫 조회까지 지연하고 인스턴스에서 재사용
# ==============================================================
class TradeRepository:
    """객체 하나가 요청 하나의 DB 세션을 가진다. 세션은 처음 조회할 때 만들고 close() 로 닫는다."""

    # ==============================================================
    # 인스턴스 멤버 변수 (값은 기존 객체 조립 또는 생성자 초기화에서 할당)
    # ==============================================================
    _session: OracleDbSession | None                                                                                                       # 현재 요청에서 재사용할 지연 연결. 열기 전과 닫은 뒤에는 None

    # ==============================================================
    # 아직 Oracle 세션을 열지 않은 상태로 초기화
    # ==============================================================
    def __init__(self) -> None:
        self._session: OracleDbSession | None = None                                                                                       # 첫 조회 전에는 열린 세션이 없음
        self._session_lock = RLock()                                                                                                       # 첫 연결 생성만 직렬화(조회는 잠그지 않음)
        self._reference_key: tuple | None = None                                                                                           # 기준정보를 마지막으로 확인한 (정책 서명, 날짜). 처음에는 없음

    # ==============================================================
    # 처음 접근하면 세션을 만들고 업무 테이블 조회 가능 여부를 확인
    # 반환: 확인을 마친 읽기 전용 세션
    # @property로 호출 괄호 없이 사용할 수 있다.
    # ==============================================================
    @property
    def session(self) -> OracleDbSession:

        with self._session_lock:
            if self._session is None:                                                                                                      # 처음 접근하거나 세션을 닫은 경우만 생성
                attach_query_log_handlers(terminal=False, file_path=sql_log_path())                                                        # 쿼리 로그 파일 처리기 연결
                session = create_session(Path(__file__).resolve().parent)                                                                  # 현재 Repository 옆의 SQL Mapper 사용

                if session.select_one("trade_repository.select_schema_check", {})["TABLE_COUNT"] < 2:                                      # TCA 조회에 필요한 테이블이 보이는지 스키마 확인
                    session.close()                                                                                                        # 업무 테이블 확인에 실패한 세션은 인스턴스에 저장하기 전에 닫음
                    raise PermissionError(f"접속한 DB 에 {DB_SCHEMA} 스키마의 TCA_ 테이블이 없거나 조회 권한이 없습니다.")                                         # 필수 업무 테이블에 접근할 수 없으면 조회를 중단
                self._session = session                                                                                                    # 이후 호출도 같은 세션을 사용
            return self._session                                                                                                           # 확인과 연결 준비가 끝난 요청별 읽기 전용 세션 반환

    # ==============================================================
    # 열려 있는 세션을 닫고 다음 조회가 다시 초기화하도록 상태를 비움
    # ==============================================================
    def close(self) -> None:

        if self._session is not None:                                                                                                      # 조회에 사용한 세션이 열린 경우에만 종료 처리
            session = self._session                                                                                                        # 닫기 전에 참조를 지역 변수로 옮김
            self._session = None                                                                                                           # 닫기가 실패해도 닫힌 연결을 다음 조회에서 재사용하지 않도록 먼저 비움
            session.close()                                                                                                                # Oracle 연결과 세션 자원을 닫음(예외는 호출자에게 전달)

    # ==============================================================
    # Mapper 이름과 바인드로 조회하고 행 키와 값을 Python에서 쓰는 형식으로 변환
    # ==============================================================
    def select(self, name: str, parameters: dict | None = None) -> list[dict]:
        started = perf_counter()                                                                                                           # 세션 준비와 SQL 실행 시간을 함께 재기 시작
        try:
            rows = self.session.select_list(f"trade_repository.{name}", parameters or {})                                                  # Mapper namespace와 문장 ID를 연결하고 이름 있는 바인드를 전달
        finally:
            add_sql(perf_counter() - started, name)                                                                                              # 성공·실패와 관계없이 요청 성능 기록에 호출 시간 누적
        return [{key.lower(): python_value(value) for key, value in row.items()} for row in rows]                                          # 행마다 컬럼 키를 소문자로 바꾸고 드라이버 값을 정규화

    # ---------------------------------------------------------------- 기준 정보
    # ==============================================================
    # 관세 영역 코드별 표시 이름을 읽고 Repository 인스턴스에서 재사용
    # ==============================================================
    @cached_property
    def territories(self) -> dict[str, str]:
        return {row["territory_code"]: row["name_ko"] or row["name_en"] for row in self.select("select_territories")}                      # 영역 코드를 키로 하고 한글 우선 표시명을 값으로 만든 캐시 사전

    # ==============================================================
    # 원천 키별 기관·제목·URL·이용 안내를 읽고 인스턴스에서 재사용
    # ==============================================================
    @cached_property
    def sources(self) -> dict[str, SourceInfo]:
        return {row["source_key"]: {"title": row["source_title"], "provider": row["provider_name"],
                                    "url": row["source_url"], "notice": row["display_notice"]}                                             # 출처 키로 화면에 전달할 기관·제목·URL·이용 안내를 묶음
                for row in self.select("select_sources")}                                                                                  # Mapper 행마다 사전 값을 만들고 source_key를 빠른 조회 키로 사용

    # ==============================================================
    # 원천 키로 출처를 찾고 개별 문서 URL이 있으면 출처 URL보다 우선
    # ==============================================================
    def source(self, key: str, url: str | None = None) -> SourceInfo:
        source = self.sources.get(key, {"title": key, "provider": None, "url": None, "notice": None})                                      # 미등록 출처도 식별 키를 제목으로 표시할 기본 구조 사용
        return {**source, "url": url or source["url"]}                                                                                     # 문서 고유 URL이 있으면 출처 기본 URL보다 우선하도록 복사 병합

    # ---------------------------------------------------------------- 데이터 사용 정책
    # 요청마다 새로 읽는다. 읽지 못하면 예외가 그대로 올라가 요청이 실패한다 (허용으로 우회하지 않는다).
    # ==============================================================
    # 요청마다 현재 데이터 사용 정책을 읽어 판정 객체 반환
    # 조회 실패는 호출부로 전달해 이전 정책으로 진행하지 않게 함
    # 요청 끝의 정책 재확인과 화면·초기화가 쓴다. 요청 처음의 정책은 plan_bundle 이 읽는다.
    # ==============================================================
    def load_policy(self) -> DataUsagePolicy:
        policy = DataUsagePolicy(self.select("select_usage_policy"))                                                                       # 정책 조회 행으로 요청 시점 판정 객체 생성
        self.refresh_reference(policy)                                                                                                     # 정책·날짜가 바뀌었으면 기준정보 캐시를 버림
        return policy                                                                                                                      # 요청마다 최신 정책 판정 객체 반환(조회 실패는 호출부로 전달)

    # ==============================================================
    # 정책 서명·날짜가 마지막 확인과 다르면 보관한 기준정보(영역·출처)를 버린다
    # ==============================================================
    def refresh_reference(self, policy: DataUsagePolicy) -> None:
        key = (policy.signature, today_text())                                                                                             # 검색 색인과 같은 기준: 정책이 바뀌거나 날짜가 바뀌면 기준정보도 다시 읽는다

        if self._reference_key is not None and key != self._reference_key:                                                                 # 공유 Repository 는 프로세스 동안 살아 있으므로 오래된 기준정보를 버린다
            self.__dict__.pop("territories", None)                                                                                         # cached_property 값을 지워 다음 접근에서 다시 조회(없어도 오류 없음)
            self.__dict__.pop("sources", None)                                                                                             # 출처 이용 안내도 같은 시점에 다시 조회
        self._reference_key = key                                                                                                          # 다음 요청과 비교할 현재 기준

    # ==============================================================
    # 묶음 A: 정책 판정 행과 요청 관세 영역의 관세율 원천 목록을 DB 한 번으로 읽는다 (select_plan_bundle)
    # 입력: 관세 영역 코드 목록 (관세 주제가 아니면 빈 목록)
    # 반환: (정책 객체, {관세 영역: 관세율 원천 파일 ID}). 요청 영역은 원천이 없어도 빈 목록으로 키를 유지한다.
    # region plan_bundle 상세 흐름
    # 정책 객체의 서명이 select_usage_policy 결과와 같아야 요청 끝 재확인이 맞으므로 USAGE 행에서 그 쿼리의 컬럼만 꺼낸다.
    # endregion
    # ==============================================================
    def plan_bundle(self, territories: list[str]) -> tuple[DataUsagePolicy, dict[str, list[str]]]:
        usage_rows: list[dict] = []                                                                                                        # select_usage_policy 와 같은 컬럼의 사용 판정 행
        artifacts: dict[str, list[str]] = {code: [] for code in territories}                                                               # 조회 행이 없어도 요청 영역의 키를 보존

        for row in self.select("select_plan_bundle", {"TERRITORIES_JSON": json.dumps(list(territories))}):
            if row["row_type"] == "USAGE":                                                                                                 # 사용 판정 행은 정책 객체의 입력
                usage_rows.append({key: row[key] for key in USAGE_COLUMNS})                                                                # 원천 행 전용 컬럼을 빼 서명이 load_policy 와 같게 함
            else:
                artifacts[row["territory_code"]].append(row["source_artifact_id"])                                                         # 영역별 관세율 원천 파일 ID 누적
        policy = DataUsagePolicy(usage_rows)                                                                                               # 판정은 SQL 이 아니라 Python 정책 객체가 한다
        self.refresh_reference(policy)                                                                                                     # load_policy 와 같은 기준정보 무효화
        return policy, artifacts                                                                                                           # 정책과 영역별 원천 목록 반환

    # ==============================================================
    # 관세 영역별 관세율 원천 ID를 모으고 미적재 영역은 빈 목록 유지
    # ==============================================================
    def tariff_artifacts(self, territories: list[str]) -> dict[str, list[str]]:
        """{관세 영역: 관세율이 적재된 원천 파일 ID}. 적재가 없는 영역은 빈 목록이다."""
        found: dict[str, list[str]] = {code: [] for code in territories}                                                                   # 조회 행이 없어도 요청 영역의 키를 보존

        for row in self.select("select_tariff_artifacts", {"TERRITORIES_JSON": json.dumps(list(territories))}):                            # 관세 영역 목록을 JSON 바인드로 넘겨 적재 원천을 읽음
            found[row["territory_code"]].append(row["source_artifact_id"])                                                                 # 해당 영역에 적재된 관세 원천 파일 ID를 누적
        return found                                                                                                                       # 요청 영역별 원천 목록을 빈 영역까지 포함해 반환

    # ==============================================================
    # 원천별 정책과 기준일을 모두 만족하는 관세 영역 집합 반환
    # ==============================================================
    def supported_territories(self, policy: DataUsagePolicy, as_of: str | None = None) -> set[str]:
        """기준일에 관세율을 쓸 수 있는 관세 영역 코드."""
        date_value = as_of or today_text()                                                                                                 # 평가 날짜 미지정 시 한국 시간의 오늘 날짜 적용
        return {code for code, artifacts in self.tariff_artifacts(list(self.territories)).items()
                if policy.tariff_sources(artifacts, date_value)[0]}                                                                        # 정책·기준일에 허용된 원천이 하나라도 있는 코드만 집합에 포함

    # ---------------------------------------------------------------- 검색 대상
    # ==============================================================
    # 결정 사례·해석 규정에서 검색 허용된 청크 행을 BM25 색인 구성에 전달
    # ==============================================================
    def load_chunks(self, policy: DataUsagePolicy) -> list[ChunkRow]:
        return self.select("select_chunks", {"CASE_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH)),                            # 사례 검색에 허용된 원천 파일만 전달
                                             "RULE_IDS_JSON": id_list(policy.allowed(RULE_DOC, RAG_PATH))})                                # 해석 규정 검색에 허용된 원천 ID를 별도 바인드로 전달

    # 세관장 확인 대상(수입 요건)을 HS 6자리로 읽는다 (TCA_CSTM_CFRM_CHK, TCA_CSTM_CFRM_LINK → TCA_CSTM_CFRM, 한국 관세 영역)
    # 세관장 확인 대상(수입 요건)을 HS 6자리로 읽는다 (TCA_CSTM_CFRM·TCA_CSTM_CFRM_CHK, 한국 관세 영역)
    # 반환 {HS 6자리: {"checked": 정상 조회한 10자리 번호 수, "total": 품목 코드 표의 10자리 번호 수, "items": 요건 줄 목록}}. 조회 기록이 없으면 checked 0
    # ==============================================================
    def customs_confirm(self, hs6_codes: list[str], imex: str = "2") -> dict[str, dict]:
        codes: str = json.dumps(list(dict.fromkeys(hs6_codes)))
        as_of: str = today_text()
        found: dict[str, dict] = {code: {"checked": 0, "items": []} for code in dict.fromkeys(hs6_codes)}
        for row in self.select("select_customs_confirm_checks", {"HS6_JSON": codes, "IMEX_CD": imex, "AS_OF_DATE": as_of}):
            entry = found.setdefault(row["hs6"], {"checked": 0, "items": []})
            entry["checked"] += int(row["checked"])                                                                  # 판본이 겹쳐 두 줄이면 더함
            entry["total"] = entry.get("total", 0) + int(row.get("total") or 0)                                       # 품목 코드 표의 10자리 번호 수
        for row in self.select("select_customs_confirm_items", {"HS6_JSON": codes, "IMEX_CD": imex, "AS_OF_DATE": as_of}):
            found.setdefault(row["hs6"], {"checked": 0, "items": []})["items"].append(
                {key: row[key] for key in ("hs_cd", "law_cd", "law_nm", "agency_cd", "agency_nm", "doc_nm", "start_date")})
        return found

    # ==============================================================
    # 관세청 표준품명과 규격 줄 (HSK 10자리 정확 조회, 정책이 허용한 원천, 기준일에 유효한 줄)
    # 네 패키지가 같은 열 이름과 순서로 돌려준다. 규격이 없는 품명은 규격 열이 비어 있는 한 줄. 분류 판단에는 쓰지 않는다
    # ==============================================================
    def standard_item_lines(self, policy: DataUsagePolicy, hs_code: str, as_of: str | None = None) -> list[dict]:
        return self.select("select_standard_items", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(STANDARD_ITEM, SQL_PATH)), "HS_CODE": hs_code,
                                                     "AS_OF_DATE": as_of or today_text()})

    # ==============================================================
    # 호(4자리) 아래 분류 계층 전체를 DB 의 부모 관계로 한 번에 읽음 (5·7~9자리 중간 묶음 포함, 번호 순서)
    # 반환 [{"code": 번호, "parent": DB 의 부모 번호, "name": 품명}]. 화면용 트리로 바꾸는 일은 build_nodes 가 함
    # ==============================================================
    def code_tree(self, policy: DataUsagePolicy, headings: list[str], as_of: str | None = None) -> list[dict]:
        if not headings:
            return []
        rows: list[dict] = self.select("select_code_tree", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)),
                                                            "HEADINGS_JSON": json.dumps(headings), "AS_OF_DATE": as_of or today_text()})
        return [{"code": row["hs_code"], "parent": row["parent_code"] or "", "name": row["name_ko"] or ""} for row in rows]

    # ==============================================================
    # HS 6자리 아래 한국 10자리 세번과 품명 (HS_CODE 정책이 허용한 원천, 기준일 판본 하나)
    # 반환 {HS 6자리: [{"code": 10자리, "name": 품명}]}. 표에 없는 6자리는 빈 목록
    # ==============================================================
    def national_codes(self, policy: DataUsagePolicy, hs6_codes: list[str], as_of: str | None = None) -> dict[str, list[dict]]:
        codes: list[str] = list(dict.fromkeys(code for code in hs6_codes if len(code) == 6))                                               # 6자리만, 순서 유지·중복 제거
        found: dict[str, list[dict]] = {code: [] for code in codes}                                                                        # 6자리마다 빈 목록으로 시작 (표에 없으면 빈 목록 그대로)
        if not codes:                                                                                                                      # 조회할 번호가 없으면
            return found                                                                                                                   # DB 를 부르지 않고 반환
        for row in self.select("select_national_codes", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)),        # HS_CODE 정책 허용 원천·6자리 목록·기준일 바인드 -> 10자리 행
                                                         "HS6_JSON": json.dumps(codes), "AS_OF_DATE": as_of or today_text()}):
            found.setdefault(row["hs6"], []).append({"code": row["hs_code"], "name": row["name_ko"] or ""}
                                                    | ({"groups": json.loads(row["group_names"])} if row.get("group_names") else {}))                                # 6자리별로 {10자리, 품명} 누적
        return found                                                                                                                       # {hs6: [{code, name}]}

    # ==============================================================
    # 호(4자리) 아래 한국 HSK 6자리와 품명·5자리 묶음 이름 (HS_CODE 정책이 허용한 원천, 기준일 판본 하나)
    # 반환 {호 4자리: [{"code": 6자리, "name": 품명, "group": 5자리 묶음 이름 또는 ""}]}. 표에 없는 호는 빈 목록
    # ==============================================================
    def heading_sixes(self, policy: DataUsagePolicy, headings: list[str], as_of: str | None = None) -> dict[str, list[dict]]:
        codes: list[str] = list(dict.fromkeys(code for code in headings if len(code) == 4))                                                # 4자리만, 순서 유지·중복 제거
        found: dict[str, list[dict]] = {code: [] for code in codes}                                                                        # 호마다 빈 목록으로 시작
        if not codes:                                                                                                                      # 조회할 호가 없으면
            return found                                                                                                                   # DB 를 부르지 않고 반환
        for row in self.select("select_heading_sixes", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)),         # HS_CODE 정책 허용 원천·호 목록·기준일 바인드 -> 6자리 행
                                                        "HEADINGS_JSON": json.dumps(codes), "AS_OF_DATE": as_of or today_text()}):
            found.setdefault(row["heading"], []).append({"code": row["hs6"], "name": row["name_ko"] or "",                                 # 호별 행 누적
                                                         "group": row["group_name_ko"] or ""})                                             # 호별로 {6자리, 품명, 묶음 이름} 누적
        return found                                                                                                                       # {호: [{code, name, group}]}

    # ==============================================================
    # 허용 원천과 평가 기준일을 바인드해 HS 품명 조회
    # ==============================================================
    def item_names(self, policy: DataUsagePolicy, words: list[str]) -> list[str]:
        """말이 들어 있는 품목분류명. 찾을 말이 없으면 DB 를 부르지 않음."""
        return [row["name"] for row in self.select("select_item_names", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)),
                                                                             "WORDS_JSON": json.dumps(words, ensure_ascii=False)})] if words else []

    def load_hs_headings(self, policy: DataUsagePolicy, as_of: str | None = None) -> list[HsHeadingRow]:
        return self.select("select_hs_headings", {"ARTIFACT_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH)),
                                                  "AS_OF_DATE": as_of or today_text()})                                                    # 날짜 미지정 시 한국 기준 당일을 HS 명칭 유효성에 사용

    # ==============================================================
    # 허용 원천과 문서 종류에서 벡터 거리순 청크 조회
    # 입력: 사용 정책, 질문 벡터, 문서 종류, 결과 상한
    # 반환: 청크 ID와 코사인 유사도 튜플 목록
    # ==============================================================
    def fused_chunks(self, policy: DataUsagePolicy, vector: list[float], keyword_ids: dict[str, list[str]], search_count: int,
                     limit: int) -> dict[str, list[dict]]:
        """종류별 통합 검색 결과 {문서 종류: [{chunk_id, vector_rank, keyword_rank, similarity, rrf_score, final_rank}]}.

        BM25 순위(청크 ID 목록)는 Python(Kiwi+BM25)이 만들어 바인드로 전달하고, 코사인 거리·RRF·상위 후보 선정은 한 SQL 에서 처리한다.
        """
        rows = self.select("select_fused_chunks",
                           {"QUERY_VECTOR": array("f", vector), "SEARCH_COUNT": search_count, "FUSED_COUNT": limit, "RRF_C": RRF_C,
                            "CASE_KEYWORD_JSON": json.dumps(keyword_ids["CLASSIFICATION_DECISION"]),
                            "RULE_KEYWORD_JSON": json.dumps(keyword_ids["CLASSIFICATION_RULE"]),
                            "CASE_ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH)),
                            "RULE_ARTIFACT_IDS_JSON": id_list(policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH))})                           # 사례·규정의 허용 원천을 각각 바인드
        return fused_rows(rows)                                                                                                                    # 순위 행을 종류별 목록으로 정리

    # ==============================================================
    # 묶음 B: 통합 검색 + 질문 연번·상위 사례의 근거 결정 고르기 + 결정 원문·번호 항목을 DB 한 번으로 읽는다 (select_search_bundle)
    # 입력: fused_chunks 의 인자 + 질문에 적힌 연번, 근거 결정 상한. 검색어 1개·비교 대상 없음일 때만 쓴다.
    # 반환: (종류별 순위 행, 고른 순서(PICK_ORDER)대로의 결정 행). 결정 행은 decision_case 로 근거 문서가 된다.
    # ==============================================================
    def search_bundle(self, policy: DataUsagePolicy, vector: list[float], keyword_ids: dict[str, list[str]], search_count: int,
                      fused_count: int, entries: list[int], max_cases: int) -> tuple[dict[str, list[dict]], list[dict]]:
        rows = self.select("select_search_bundle",
                           {"QUERY_VECTOR": array("f", vector), "SEARCH_COUNT": search_count, "FUSED_COUNT": fused_count, "RRF_C": RRF_C,
                            "CASE_KEYWORD_JSON": json.dumps(keyword_ids["CLASSIFICATION_DECISION"]),
                            "RULE_KEYWORD_JSON": json.dumps(keyword_ids["CLASSIFICATION_RULE"]),
                            "CASE_ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH)),
                            "RULE_ARTIFACT_IDS_JSON": id_list(policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH)),
                            "ENTRIES_JSON": json.dumps(list(entries)), "ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH)),
                            "MAX_CASES": max_cases})                                                                                       # 검색 바인드와 결정 고르기 바인드를 한 문장에 전달
        decisions = sorted((row for row in rows if row["row_type"] == "DECISION"), key=lambda row: row["pick_order"])                      # 고른 순서대로 정렬(SQL 도 같은 순서)
        return fused_rows([row for row in rows if row["row_type"] == "CHUNK"]), decisions                                                  # 순위 행과 결정 행을 나눠 반환

    def search_chunks_by_vector(self, policy: DataUsagePolicy, vector: list[float], document_kind: str,
                                limit: int) -> list[tuple[str, float]]:
        """[(청크 ID, 코사인 유사도)]. 유사도 = 1 - 코사인 거리. 허용 파일만 거리 계산 대상이다."""
        data_kind = CLSF_DECISION if document_kind == "CLASSIFICATION_DECISION" else RULE_DOC                                              # 문서 종류를 데이터 정책이 쓰는 종류 코드로 변환
        # --------------------------------------------------------------
        # 질문 벡터를 Oracle VECTOR에 맞춰 float 배열로 바인드
        # 문서 종류·건수와 허용 파일 JSON을 함께 전달
        # Mapper가 허용 원천 안에서만 거리 순위를 계산
        # --------------------------------------------------------------
        rows = self.select("select_chunks_by_vector",
                           {"QUERY_VECTOR": array("f", vector), "DOCUMENT_KIND": document_kind, "LIMIT_COUNT": limit,
                            "ARTIFACT_IDS_JSON": id_list(policy.allowed(data_kind, RAG_PATH, EMBEDDING_PATH))})                            # 질문 벡터와 허용 원천을 이름 있는 SQL 바인드로 전달
        return [(row["chunk_id"], 1.0 - float(row["distance"])) for row in rows]                                                           # 거리가 작을수록 높은 점수가 되도록 1에서 빼고 순서는 유지

    # ---------------------------------------------------------------- 결정 사례
    # ==============================================================
    # 고시 연번을 허용 원천에서 찾아 내부 결정 ID로 변환
    # ==============================================================
    def decision_ids_by_entry(self, policy: DataUsagePolicy, entries: list[int]) -> list[str]:

        if not entries:                                                                                                                    # 검색 결과에서 추출된 연번이 없으면 ID Mapper 호출 생략
            return []                                                                                                                      # 연번 목록이 비어 있으면 SQL 실행을 생략
        rows = self.select("select_decision_ids_by_entry",
                           {"ENTRIES_JSON": json.dumps(entries),
                            "ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH))})                                        # 연번 목록과 정책 통과 원천만 SQL에 전달
        return [row["classification_decision_id"] for row in rows]                                                                         # 연번에 해당하는 내부 결정 ID를 쿼리 순서대로 반환

    # ==============================================================
    # 검색이 고른 결정 ID를 받아 정책 허용 원문과 부속 품목번호를 답변용 근거로 조립
    # Mapper의 select_decisions는 허용 출처를 함께 바인딩하고 결정에 딸린 번호 항목도 같은 문장에서 함께 가져온다(DB 호출 1회).
    # 반환 순서는 Oracle 결과 행 순서와 무관하게 호출자가 넘긴 검색 순서를 따른다.
    # ==============================================================
    def decision_documents(self, policy: DataUsagePolicy, ids: list[str]) -> list[CaseDocument]:
        """결정 ID 순서대로의 근거 문서 목록 (허용되지 않았거나 없는 결정은 빠진다)."""

        return list(self.decision_document_map(policy, ids).values())

    # ==============================================================
    # 같은 조립을 결정 ID 를 키로 돌려준다. 여러 결정을 한 번에 조회해 ID 로 바로 찾을 때 쓴다.
    # ==============================================================
    def decision_document_map(self, policy: DataUsagePolicy, ids: list[str]) -> dict[str, CaseDocument]:
        """결정 ID → 근거 문서. 번호는 자동 추출 값이라 그렇게 표시한다."""

        if not ids:                                                                                                                        # 비교할 결정이 없으면 두 Mapper 호출을 모두 생략
            return {}                                                                                                                      # 빈 ID 입력은 빈 근거 목록으로 처리

        # --------------------------------------------------------------
        # 1단계: 허용된 출처의 결정 원문 행 조회
        # --------------------------------------------------------------
        rows = {row["classification_decision_id"]: row for row in self.select(
            "select_decisions", {"IDS_JSON": json.dumps(ids),
                                 "ARTIFACT_IDS_JSON": id_list(policy.allowed(CLSF_DECISION, RAG_PATH))})}                                  # Oracle 행을 결정 ID 키로 색인해 요청 순서와 분리

        # --------------------------------------------------------------
        # 2단계: 결정 ID 순서대로 근거 문서 조립 (허용되지 않았거나 없는 결정은 빠진다)
        # --------------------------------------------------------------
        return {decision_id: self.case_document(rows[decision_id]) for decision_id in ids if decision_id in rows and has_body(rows[decision_id])}                          # 요청 순서를 지킨 사례 근거 문서 사전 반환

    # ==============================================================
    # 묶음 B 가 돌려준 결정 행(고른 순서)을 근거 문서 목록으로 변환
    # ==============================================================
    def decision_cases(self, rows: list[dict]) -> list[CaseDocument]:
        by_id = {row["classification_decision_id"]: row for row in rows}                                                                   # select_decisions 처럼 결정 ID 당 한 행(같은 ID 가 겹치면 마지막 행)
        return [self.case_document(row) for row in by_id.values() if has_body(row)]                                                                         # 행 순서(PICK_ORDER)를 그대로 유지

    # ==============================================================
    # 결정 한 행(select_decisions 의 한 행 또는 select_search_bundle 의 DECISION 행)을 근거 문서로 조립
    # 번호 항목(ITEMS_JSON)은 같은 행에 묶여 와서 별도 조회가 없다. 번호는 자동 추출 값이라 그렇게 표시한다.
    # ==============================================================
    def case_document(self, row: dict) -> CaseDocument:
        raw = row["items_json"]                                                                                                            # 항목이 없으면 None, 있으면 CLOB 문자열
        codes: list[dict] = [{key.lower(): value for key, value in item.items()}
                             for item in json.loads(raw.read() if hasattr(raw, "read") else raw)] if raw else []                           # JSON 키를 기존 소문자 항목 키로 되돌림. 추출 번호가 없는 결정도 원문은 유지
        status = STATUS_NAMES.get(row["decision_status_code"], row["decision_status_code"])                                            # 번호와 함께 표시할 결정 상태 이름을 조회
        lines: list[str] = [f"품목분류 변경고시 연번 {row['notice_entry_no']}: {row['item_name']}",                                              # 모델이 읽을 결정 식별 정보와 공표 정보를 본문 앞에 구성
                            f"고시 {row['decision_ref_no'] or '번호 미확인'} · 공표일 {row['published_on'] or '미확인'} · {row['agency_name']}"
                            f" · 상태 {status}"]

        if row["successor_entry_raw"]:                                                                                                 # 원천에 후속 변경 연번이 있을 때만 재변경 정보를 추가
            lines.append(f"이 결정은 연번 {row['successor_entry_raw']} 로 다시 변경되었다.")                                                         # 후속 연번을 확정 해석이 아닌 원문 연결 정보로 제공

        for role, label in (("PREVIOUS", "변경 전"), ("DECIDED", "변경 후(결정)")):                                                            # 코드 역할별로 변경 전·결정된 번호를 분리
            found = [f"{code['hs_code_raw']}({MATCH_NAMES[code['current_match_code']]})"
                     for code in codes if code["code_role_code"] == role]                                                              # 현재 결정의 PREVIOUS 또는 DECIDED 역할 코드만 선택

            if found:                                                                                                                  # 해당 역할 코드가 있을 때만 본문 줄 생성
                lines.append(f"{label} 번호(자동 추출, 구성품·대안 구분은 원문 확인): {', '.join(found)}")                                               # 자동 추출 코드가 법적 확정 분류가 아님을 표시
        body = row["location_body"][:CASE_TEXT_LIMIT]                                                                                  # 답변 입력 크기를 제한해 원문 발췌를 보존
        decided: list[str] = [c["hs_code_raw"] for c in codes if c["code_role_code"] == "DECIDED"]                                     # 결정된 역할로 원문 번호를 나중에 검증할 후보 목록
        goods: list[NumberedGood] = numbered_goods(body, decided)                                                                      # 자동 추출 세번과 원문 품목을 확실히 연결할 수 있는 경우만 표시

        if goods:                                                                                                                      # 원문 표식과 품명이 모호하지 않을 때만 연결 표를 노출
            lines.append("[품목별 변경 후 번호 (아래 원문의 품명 번호와 ①·② 를 짝지음)]\n"
                         + "\n".join(f"{g['mark']} {g['item']} → {g['hs_code']}" for g in goods))                                      # 표식을 유지한 매핑을 문장형 근거에 덧붙임
        lines.append(f"[고시 원문]\n{body}")                                                                                               # 추출·해석과 대조할 수 있도록 원문 발췌를 마지막에 보존
        return {
            "id": f"CASE:{row['notice_entry_no']}", "kind": "case",                                                                    # 고시 연번으로 추적 가능한 CASE 문서 ID 구성
            "title": f"연번 {row['notice_entry_no']} {one_line(row['item_name'])[:60]}", "text": "\n".join(lines),                       # 제목을 제한 길이로 만들고 설명 줄과 고시 원문을 합침
            "locator": row["source_locator"], "source": self.source(row["source_key"], row["canonical_url"]),                          # 원천 문서 위치와 고유 URL 우선 출처 정보를 연결
            "decision": {"entry_no": row["notice_entry_no"], "item_name": row["item_name"], "status": status,
                         "published_on": str(row["published_on"] or ""),
                         "decided_codes": decided, "goods": goods,
                         "decided_hs6": [c["hs6_code"] for c in codes if c["code_role_code"] == "DECIDED"],
                         "review_state": row["review_state"], "ref_no": row["decision_ref_no"]},                                           # 고시 문서 번호(DCSN_REF_NO)를 화면 근거 줄에 씀
        }                                                                                                                             # 근거 ID·출처·원문과 번호 메타데이터를 한 문서로 누적

    # ---------------------------------------------------------------- 관세율 (SQL 정확 조회)
    # ==============================================================
    # 관세 영역과 HS 6자리 조합의 세율을 조회해 세율별 구성 요소를 묶음
    # 입력: 정책, 관세 영역 목록, HS6 목록, 평가 기준일
    # 반환: (관세 영역, HS6)별 세율 목록
    # region rates_for 상세 흐름
    # 세율 조회 전에 영역별 원천 적재 목록을 읽고 정책으로 거른다.
    # endregion
    # ==============================================================
    def rates_for(self, policy: DataUsagePolicy, territories: list[str], hs6_codes: list[str], as_of: str | None = None,
                  artifacts: dict[str, list[str]] | None = None) -> dict[tuple[str, str], list[TariffRateRow]]:
        """{(관세 영역, HS 6자리): 세율 행 목록} 을 SQL 한 번으로 읽는다. 구성 요소는 각 행의 components 에 모은다.
        as_of(YYYYMMDD)는 유효기간을 평가할 날짜이며 없으면 조회 당일이다. 원천 자료 기준일과 다른 의미다.
        artifacts 는 묶음 A(plan_bundle)가 이미 읽은 {관세 영역: 관세율 원천 파일 ID}. 목록에 없는 영역이 있을 때만 그 영역의 원천을 다시 읽는다."""
        entries: dict[str, TariffRateRow] = {}                                                                                             # 세율 ID당 대표 행과 구성 요소 목록
        date_value = as_of or today_text()                                                                                                 # 질문 기준일을 우선하며 없으면 당일을 사용
        known = dict(artifacts or {})                                                                                                      # 호출자가 넘긴 원천 목록(묶음 A 결과)을 복사해 쓴다
        missing = [code for code in territories if code not in known]                                                                      # 원천을 아직 모르는 영역만 다시 읽는다 (없으면 DB 호출 없음)

        if missing:
            known |= self.tariff_artifacts(missing)                                                                                        # select_tariff_artifacts: 목록에 없는 영역일 때만
        allowed = [artifact for code in dict.fromkeys(territories) for artifact in policy.tariff_sources(known[code], date_value)[0]]                     # 기준일 사용 정책을 통과한 파일만 SQL 바인드 후보로 펼침

        if not allowed:                                                                                                                    # 요청한 영역에 정책 허용 원천이 없으면 세율 SQL을 실행하지 않음
            return {}                                                                                                                      # 허용된 세율 원천이 없으면 세율 SQL을 실행하지 않음
        # --------------------------------------------------------------
        # SQL 문자열은 Mapper에 두고 값만 바인드
        # HS6은 dict.fromkeys로 첫 등장 순서를 보존하며 중복 제거
        # 세율 원천과 품명 원천은 서로 다른 허용 목록을 전달
        # region 데이터 전달과 예외
        # CONFIRMED_ONLY는 과거 기준일의 불명 시작일을 제외하는 정수 플래그
        # endregion
        # --------------------------------------------------------------
        parameters = {"TERRITORIES_JSON": json.dumps(list(territories)),
                      "HS6_JSON": json.dumps(list(dict.fromkeys(hs6_codes))), "AS_OF_DATE": date_value,
                      "ARTIFACT_IDS_JSON": id_list(allowed), "CONFIRMED_ONLY": int(date_value < today_text()),                             # 평가일이 과거이면 유효 시작일이 확인된 행만 허용하는 바인드
                      "NAME_IDS_JSON": id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))}                                               # 세율과 품명에 각각 허용된 출처 집합을 전달

        for row in self.select("select_rates", parameters):                                                                                # Mapper가 반환한 세율과 종가·종량 구성 행을 순서대로 처리
            if not shown_rate_kind(row["rate_kind_code"]):                                                               # 한미 FTA 가 아닌 협정세율은 뺌
                continue
            entry = entries.get(row["tariff_entry_id"])                                                                                    # 같은 세율 ID의 대표 행이 이미 만들어졌는지 확인

            if entry is None:                                                                                                              # 세율 ID의 첫 행이면 기본 정보와 빈 구성 목록을 초기화
                entry = {**row, "territory": row["territory_code"], "hs6": row["hs6_code"], "components": []}                              # 첫 구성 행에서 세율 대표 정보와 빈 구성 목록을 만듦
                entries[row["tariff_entry_id"]] = entry                                                                                    # 같은 세율 ID의 다음 행이 이 대표 행을 재사용하도록 등록

                if entry["territory"] == "KOR" and not entry["source_as_of"]:                                                              # 한국 자료의 원천 기준일 누락 시 확인된 공개본 기준일만 보완
                    entry["source_as_of"] = policy.korean_tariff_as_of(entry["source_artifact_id"])                                        # 데이터 사용 정책의 확인된 보조 값을 연결

            if row["component_no"] is not None:                                                                                            # LEFT JOIN에서 실제 구성 요소가 붙은 행인지 확인
                entry["components"].append(row)                                                                                            # 구성 요소가 실제로 있는 JOIN 행만 보존
        grouped: dict[tuple[str, str], list[TariffRateRow]] = {}                                                                           # 관세 영역과 HS6 값을 복합 키로 묶음

        for entry in entries.values():                                                                                                     # 세율 ID별 대표 행을 검색 키 단위로 다시 묶음
            grouped.setdefault((entry["territory"], entry["hs6"]), []).append(entry)                                                       # 관세 영역·HS6 조합마다 여러 세율 행을 누적
        return grouped                                                                                                                     # 화면·서비스가 관세 영역과 HS6으로 찾아 쓸 결과 반환

    # ==============================================================
    # 단일 관세 영역과 HS6의 세율만 꺼내고 누락 시 빈 목록 반환
    # ==============================================================
    def rates(self, policy: DataUsagePolicy, territory: str, hs6: str) -> list[TariffRateRow]:
        return self.rates_for(policy, [territory], [hs6]).get((territory, hs6), [])                                                        # 다건 조회 결과에서 요청 조합을 꺼내고 없으면 빈 목록 반환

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
        narrowed = [rate for rate in rates if rate["national_code_raw"].startswith(prefix)]                                                # 요청한 접두어가 있으면 그 세번을 우선하며 일치가 없으면 전체 유지
        rates = narrowed or rates                                                                                                          # 일치 항목이 없으면 검색된 HS6 전체 세율을 보존

        if not rates:                                                                                                                      # 표시할 세율이 없으면 관세율 근거 문서를 만들지 않음
            return None                                                                                                                    # 검색 결과 없음과 구조화 근거 문서 생성을 구분
        by_code: dict[str, list[TariffRateRow]] = {}                                                                                       # 국가 세번별 기본·협정 세율 행을 묶을 결과 사전

        for rate in rates:                                                                                                                 # 국가 세번 하나에 여러 세율과 협정이 연결될 수 있음
            by_code.setdefault(rate["national_code_raw"], []).append(rate)                                                                 # 세번별 목록에 현재 원천 세율 행을 누적

        # --------------------------------------------------------------
        # 2단계: 안내 문구 구성 (영역 이름·원천 기준일·법적 효력 고지)
        # --------------------------------------------------------------
        name = self.territories[territory]                                                                                                 # 관세 영역 코드에 해당하는 표시 이름
        first = rates[0]                                                                                                                   # 동일 조회 그룹의 출처 표기는 첫 세율 행에서 읽음
        lines: list[str] = [f"{name}({territory}) 수입 관세율, HS {hs6} (DB 정형 조회값)",                                                           # 답변용 요약에 영역·HS 코드와 조회 자료 성격을 표시
                            f"국가 세번 {len(by_code)}개" + (f" 중 {MAX_TARIFF_LINES}개 표시" if len(by_code) > MAX_TARIFF_LINES else "")]

        as_of = first["source_as_of"]                                                                                                      # 원천 자료 기준일 (법적 시행일이 아님)
        lines.append(f"원천 자료 기준일 {date_text(as_of)} (법적 시행일이 아님)")                                                                         # 답변에 법적 시행일로 오인하지 말라는 주의와 함께 표시

        if territory == "KOR":                                                                                                             # 한국 세율 구분에는 공식 코드 이름과 실제 거래 적용 조건이 다름
            lines.append("세율 구분 부호의 명칭은 관세청 관세율구분코드의 공식 명칭이다. 거래에 실제로 적용되는 세율은 법령·협정·원산지·용도 조건으로 확인해야 한다.")                                # 조건 판단을 대신하지 않음을 원문 근거와 함께 고지
        else:
            lines.append(f"관세율표 표기 {first['basis_raw']}. 법적 효력이 없는 참고자료다. 외국 세율 구분은 프로젝트 분류이며 한국 부호와 같은 뜻이 아니다.")                          # 외국 자료의 원천 분류를 한국 공식 부호로 오해하지 않도록 설명

        # --------------------------------------------------------------
        # 3단계: 세번별 세율 행 문구 작성 (유효기간 표시 여부 판단 포함)
        # --------------------------------------------------------------
        mixed: bool = (any(rate["validity_status"] == START_UNKNOWN for rate in rates)
                       and any(rate["validity_status"] != START_UNKNOWN for rate in rates))
        shown: list[TariffRateRow] = []                                                                                                    # 표시 대상 세번의 구조화 세율 행을 모음

        listed: dict[str, list[TariffRateRow]] = dict(list(by_code.items())[:MAX_TARIFF_LINES])                          # 근거 본문에 담을 세번
        if chosen in by_code:                                                                                             # 고른 번호는 개수 제한과 상관없이 담음
            listed[chosen] = by_code[chosen]
        elif chosen:
            lines.append(f"세번 {chosen} (사용자가 고른 번호): 이 번호의 세율 자료 없음")

        for code, items in listed.items():
            items = sorted(items, key=rate_priority)                                                                                       # 우선 표시할 기본·MFN과 주요 세율 부호를 앞에 배치
            lines.append(f"세번 {code} {one_line(items[0]['name_ko'] or items[0]['name_en'])[:120]}" + (" (사용자가 고른 번호)" if code == chosen else ""))                                        # 세번 번호와 대표 한글·영문 품명을 제목 행으로 추가
            lines += [format_rate(rate, mixed) for rate in items[:MAX_RATE_ROWS]]                                                          # 세번별 최대 행까지만 원문 및 구성 요소 설명을 추가
            shown += items                                                                                                                 # 화면 표와 상세 보기는 조회한 세율을 모두 쓴다

            if len(items) > MAX_RATE_ROWS:                                                                                                 # 표시 상한을 넘긴 세율이 있는 경우 생략량 안내
                lines.append(f"  · 그 밖의 세율 {len(items) - MAX_RATE_ROWS}행 생략")                                                              # 실제 생략 행 수를 사용자에게 알림

        # --------------------------------------------------------------
        # 4단계: 화면 상세 표 행 구성과 근거 문서 조립
        # --------------------------------------------------------------
        rate_lines: list[TariffRateLine] = []                                                                                              # 화면 상세 표에 쓸 세율 행 목록

        document: TariffDocument = {                                                                                                       # 원래 순서대로 만든 결과 dict. source()는 세율 행 계산보다 먼저 호출됨
            "id": f"TARIFF:{territory}:{hs6}", "kind": "tariff", "title": f"{name} 관세율 HS {hs6}",                                          # 영역·HS6 조합을 고유 근거 ID와 제목에 기록
            "text": "\n".join(lines), "locator": f"{first['file_name']} 시트 {first['sheet_no']} {first['row_no']}행 부터",                     # 요약 문장과 원천 파일의 시트·행 위치를 구성
            "source": self.source(first["source_key"]),                                                                                    # 원천 키에 등록된 기관·URL·이용 안내 연결
            "territory_name": name, "hs6": hs6, "national_count": len(by_code),                                                            # 화면 표가 사용할 영역·HS6과 전체 세번 수
            "shown_count": min(len(by_code), MAX_TARIFF_LINES) + (chosen in list(by_code)[MAX_TARIFF_LINES:]), "basis": one_line(first["basis_raw"]),                                     # 출력한 세번 수 상한과 원천 관세율표 표시를 보존
            "source_artifact_ids": sorted({rate["source_artifact_id"] for rate in rates}),                                                 # 중복 없는 원천 ID를 정렬해 근거 추적 정보로 보존
            "source_as_of": as_of, "start_unknown_count": sum(rate["validity_status"] == START_UNKNOWN for rate in rates),                 # 원천 기준일과 시작일 미확인 행 수 기록
            "rates": rate_lines,
            "hidden_rates": [],
        }                                                                                                                                  # 검색·답변·화면이 공유하는 관세율 근거 사전 반환

        rest: list[TariffRateRow] = ([rate for code, items in by_code.items() if code not in listed for rate in sorted(items, key=rate_priority)]
                                     if territory == "KOR" else [])  # 한국은 화면에서 어느 10자리를 골라도 세율을 찾게 제한 밖 행도 담음

        for target, source_rows in ((rate_lines, shown), (document["hidden_rates"], rest)):

            for rate in source_rows:
                target.append({"territory": territory, "hs6": hs6, "national_code": rate["national_code_raw"],                             # 국가 세번·세율 종류·원문·해석·유효기간·원천 위치를 한 행으로 구성
                               "national_name": one_line(rate["name_ko"] or rate["name_en"]),
                               "rate_kind": rate["agreement_label"] or rate["rate_kind_code"],
                               "raw": one_line(rate["rate_expression"]), "value": rate_value(rate),
                               "form": rate["rate_form_code"], "agreement": rate["agreement_label"],
                               "rate_kind_name": rate["rate_kind_name"], "validity": rate["validity_status"],
                               "valid_start": rate["valid_start_date"], "valid_end": rate["valid_end_date"],
                               "source_as_of": rate["source_as_of"],
                               "row": f"{rate['file_name']} {rate['row_no']}행"})

        return document                                                                                                                    # 세율 행까지 채운 근거 문서를 반환
