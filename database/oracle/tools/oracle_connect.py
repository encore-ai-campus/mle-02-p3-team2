"""Oracle 공통 접속 헬퍼 (python-oracledb Thin 모드, Wallet 기반 mTLS).

접속 계정 정책
- 모든 작업(노트북, 애플리케이션, DDL, 마이그레이션)은 ORACLE_USER = ACADEMY_USER 로 접속한다.
- 업무 스키마(예: STEAM_GAME_RECOMMENDER)는 데이터 소유자일 뿐 직접 접속하지 않는다.
  ACADEMY_USER 가 스키마 단위 권한(ON SCHEMA)으로 DDL·DML 을 수행하고,
  DDL 에는 반드시 스키마명을 명시해 OWNER 가 업무 스키마가 되게 한다.
- ADMIN 계정은 프로젝트에서 사용하지 않는다 (접속 시도 자체를 거부).

공통 접속 설정 (.env)
- ORACLE_USER / ORACLE_PASSWORD
- ORACLE_DSN              : wallet tnsnames.ora 의 별칭 (예: <db_name>_medium)
- ORACLE_WALLET_LOCATION  : wallet 폴더 (PC 마다 다를 수 있음, 프로젝트로 복사하지 않음)
- ORACLE_WALLET_PASSWORD  : wallet 비밀번호

비밀번호와 wallet 내용은 출력하지 않는다.
"""

from __future__ import annotations

import os
from pathlib import Path

import oracledb
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(PROJECT_ROOT / ".env")


def load_wallet_settings() -> dict:
    """.env 의 접속 설정을 검증해 반환한다 (값은 출력하지 않는다)."""
    user = os.getenv("ORACLE_USER")
    password = os.getenv("ORACLE_PASSWORD")
    if not user or not password:
        raise KeyError(".env 에 ORACLE_USER / ORACLE_PASSWORD 가 필요합니다.")
    if user.strip().upper() == "ADMIN":
        raise PermissionError("ADMIN 계정은 이 프로젝트에서 사용하지 않습니다.")

    wallet = os.getenv("ORACLE_WALLET_LOCATION", "")
    if not (Path(wallet) / "tnsnames.ora").is_file():
        raise FileNotFoundError(f"이 PC 에서 wallet 을 찾을 수 없습니다: ORACLE_WALLET_LOCATION={wallet!r}")
    return {"user": user, "password": password, "dsn": os.environ["ORACLE_DSN"],
            "wallet": wallet, "wallet_password": os.getenv("ORACLE_WALLET_PASSWORD")}


def connect_app() -> oracledb.Connection:
    """공통 애플리케이션 계정(ORACLE_USER = ACADEMY_USER)으로 접속한다."""
    settings = load_wallet_settings()
    return oracledb.connect(
        user=settings["user"],
        password=settings["password"],
        dsn=settings["dsn"],
        config_dir=settings["wallet"],
        wallet_location=settings["wallet"],
        wallet_password=settings["wallet_password"],
    )


def session_identity(connection: oracledb.Connection) -> dict:
    """실제 접속 계정과 대상 DB 식별 정보 (비밀 아님)."""
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT USER,
                   SYS_CONTEXT('USERENV', 'DB_UNIQUE_NAME'),
                   SYS_CONTEXT('USERENV', 'CON_NAME')
            FROM DUAL
        """)
        user, db_unique_name, con_name = cursor.fetchone()
    return {"user": user, "db_unique_name": db_unique_name, "con_name": con_name,
            "version": connection.version}


def expected_app_user() -> str:
    return os.environ["ORACLE_USER"].strip().upper()
