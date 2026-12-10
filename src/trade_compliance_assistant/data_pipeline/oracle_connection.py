"""data_pipeline 의 쓰기 도구가 쓰는 Oracle 연결입니다.

애플리케이션은 읽기 전용 Common 세션을 쓰고, DDL·적재만 이 연결을 씁니다.
"""

import os

import oracledb

from common.oracle_db_session import oracle_connect_params
from common.query_log_config import load_project_environment

from ..simple.config import DENIED_DB_USERS


def connect() -> oracledb.Connection:
    load_project_environment()

    if (os.getenv("ORACLE_USER") or "").strip().upper() in DENIED_DB_USERS:
        raise PermissionError("ADMIN 계정은 사용하지 않습니다.")
    return oracledb.connect(**oracle_connect_params())
