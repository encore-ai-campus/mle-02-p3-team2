"""이관 원본 PostgreSQL 을 읽습니다 (읽기 전용). 테이블 목록·컬럼 형·PK 를 이관과 대조 도구가 함께 씁니다."""

import os
from datetime import timezone
from decimal import Decimal

import psycopg

from common.query_log_config import load_project_environment

SOURCE_SCHEMA = "trade_compliance_assistant"
SOURCE_URL_ENVS = ("TRADE_DB_URL", "DB_URL")                        # PostgreSQL 판과 같은 설정
# Oracle 테이블 이름은 TC_<원본 이름(대문자)>
TABLES = ("data_source", "country", "fta_agreement", "fta_agreement_country", "hs_code", "hs_code_correlation",
          "legal_reference", "classification_case", "classification_case_reference", "origin_rule", "origin_rule_tag",
          "trade_measure", "trade_measure_hs_code", "strategic_item_hs_link", "tariff_rate", "kr_import_tariff_rate")


def connect() -> psycopg.Connection:
    load_project_environment()
    url = next((os.getenv(name) for name in SOURCE_URL_ENVS if os.getenv(name)), None)

    if not url:
        raise PermissionError(f"원본 PostgreSQL 접속에는 {' 또는 '.join(SOURCE_URL_ENVS)} 환경변수가 필요합니다.")
    connection = psycopg.connect(url)
    connection.read_only = True                                      # 원본은 바꾸지 않는다
    return connection


def columns_of(connection, table: str) -> list[dict]:
    """[{name, type, generated}] (원본 컬럼 순서)."""
    rows = connection.execute(
        "SELECT column_name, data_type, is_generated FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position", (SOURCE_SCHEMA, table)).fetchall()
    return [{"name": name, "type": data_type, "generated": generated == "ALWAYS"} for name, data_type, generated in rows]


def primary_key_of(connection, table: str) -> list[str]:
    rows = connection.execute(
        "SELECT a.attname FROM pg_index i "
        "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = %s::regclass AND i.indisprimary ORDER BY array_position(i.indkey, a.attnum)",
        (f"{SOURCE_SCHEMA}.{table}",)).fetchall()
    return [row[0] for row in rows]


def comparable(value, data_type: str):
    """두 DB 의 값을 같은 모양으로: 숫자는 Decimal, 시각은 UTC, Oracle DATE 는 날짜."""

    if value is None:
        return None

    if data_type in ("numeric", "integer", "smallint"):
        return format(Decimal(str(value)).normalize(), "f")

    if data_type == "date":
        return value.strftime("%Y-%m-%d")

    if data_type == "timestamp with time zone":

        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.isoformat(timespec="microseconds")
    return value
