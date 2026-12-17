"""이관 원본 PostgreSQL 을 읽습니다 (읽기 전용). 테이블 목록·컬럼 형·PK 를 이관과 대조 도구가 함께 씁니다."""

import os                                                                                                                  # 원본 PostgreSQL URL을 환경에서 선택
from datetime import timezone                                                                                              # 시각을 UTC로 통일하기 위한 시간대 객체
from decimal import Decimal                                                                                                # 숫자 비교에서 불필요한 소수점 자리 차이를 제거

import psycopg                                                                                                             # 원본 PostgreSQL 접속과 파라미터 바인딩

from common.query_log_config import load_project_environment                                                               # URL 검색 전 저장소 환경을 읽음

SOURCE_SCHEMA = "trade_compliance_assistant"                                                                               # 원본 PostgreSQL에서만 사용하는 스키마
SOURCE_URL_ENVS = ("TRADE_DB_URL", "DB_URL")                                                                               # 업무 전용 URL을 공통 URL보다 먼저 검사
# Oracle 테이블 이름은 TC_<원본 이름(대문자)>
TABLES = ("data_source", "country", "fta_agreement", "fta_agreement_country", "hs_code", "hs_code_correlation",            # 이관·대조 도구가 공유하는 원본 테이블 명시 목록
          "legal_reference", "classification_case", "classification_case_reference", "origin_rule", "origin_rule_tag",
          "trade_measure", "trade_measure_hs_code", "strategic_item_hs_link", "tariff_rate", "kr_import_tariff_rate")


# ==============================================================
# 준비된 URL 우선순위로 PostgreSQL 연결을 열고 읽기 전용으로 설정
# URL이 없으면 접속하지 않고 필요한 환경변수 이름을 안내한다.
# ==============================================================
def connect() -> psycopg.Connection:
    load_project_environment()                                                                                             # 저장소 .env 값을 환경변수로 로딩
    url = next((os.getenv(name) for name in SOURCE_URL_ENVS if os.getenv(name)), None)                                     # 우선순위에서 첫 설정을 얻고 모두 없으면 None 반환

    if not url:                                                                                                            # 허용된 원본 URL이 어느 변수에도 없으면 연결 중단
        raise PermissionError(f"원본 PostgreSQL 접속에는 {' 또는 '.join(SOURCE_URL_ENVS)} 환경변수가 필요합니다.")                           # 필요한 변수 이름만 안내하고 URL 값은 출력하지 않음
    connection = psycopg.connect(url)                                                                                      # 원본 DB에 접속한 뒤 아래에서 트랜잭션을 읽기 전용으로 고정
    connection.read_only = True                                                                                            # 원본은 바꾸지 않는다
    return connection                                                                                                      # 읽기 전용 설정까지 적용된 PostgreSQL 연결 반환


# ==============================================================
# PostgreSQL 정보 스키마에서 컬럼 이름·자료형·생성 컬럼 유무를 원본 순서로 조회
# ==============================================================
def columns_of(connection: psycopg.Connection, table: str) -> list[dict]:
    """[{name, type, generated}] (원본 컬럼 순서)."""
    rows = connection.execute(                                                                                             # 정보 스키마에서 해당 테이블의 실제 컬럼 순서·형식 조회
        "SELECT column_name, data_type, is_generated FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position", (SOURCE_SCHEMA, table)).fetchall()
    return [{"name": name, "type": data_type, "generated": generated == "ALWAYS"} for name, data_type, generated in rows]  # DB 반환 튜플을 검증 도구가 쓰는 필드 사전으로 변환


# ==============================================================
# PostgreSQL 카탈로그에서 PK 컬럼을 복합 키 선언 순서대로 조회
# ==============================================================
def primary_key_of(connection: psycopg.Connection, table: str) -> list[str]:
    rows = connection.execute(                                                                                             # PostgreSQL 카탈로그에서 선언 순서가 있는 PK 열 조회
        "SELECT a.attname FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = %s::regclass AND i.indisprimary ORDER BY array_position(i.indkey, a.attnum)",
        (f"{SOURCE_SCHEMA}.{table}",)).fetchall()
    return [row[0] for row in rows]                                                                                        # 복합키 순서를 보존한 컬럼명 목록 반환


# ==============================================================
# Oracle과 PostgreSQL 값을 키나 행 대조에 사용할 형식으로 정규화
# None은 유지하고 숫자·날짜·UTC 시각의 표현 차이를 없앤다.
# ==============================================================
def comparable(value: object, data_type: str) -> object:
    """두 DB 의 값을 같은 모양으로: 숫자는 Decimal, 시각은 UTC, Oracle DATE 는 날짜."""

    if value is None:                                                                                                      # DB NULL과 0 또는 빈 문자열의 차이를 유지
        return None                                                                                                        # 양쪽 DB에서 NULL 상태가 같도록 그대로 반환

    if data_type in ("numeric", "integer", "smallint"):                                                                    # 정밀도와 소수 표현이 다른 숫자 데이터 정규화
        return format(Decimal(str(value)).normalize(), "f")                                                                # DB 간 정밀도 차이를 없애 비교 가능한 십진 문자열로 통일

    if data_type == "date":                                                                                                # Oracle DATE와 PostgreSQL date를 일자 기준으로 비교
        return value.strftime("%Y-%m-%d")                                                                                  # 날짜 시각 정보 없이 ISO 날짜만 비교

    if data_type == "timestamp with time zone":                                                                            # DB별 시간대 표기를 같은 UTC 기준으로 대조

        if value.tzinfo is not None:                                                                                       # 시간대가 포함된 원본 시각만 UTC로 맞춤
            value = value.astimezone(timezone.utc).replace(tzinfo=None)                                                    # UTC 변환 후 tzinfo를 없애 DB간 문자열 비교 형식을 통일
        return value.isoformat(timespec="microseconds")                                                                    # 소수 초 자리까지 고정해 시각 비교
    return value                                                                                                           # 문자열·불리언 등 나머지 값은 원형을 유지
