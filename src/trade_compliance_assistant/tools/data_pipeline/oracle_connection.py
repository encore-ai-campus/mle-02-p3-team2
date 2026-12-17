"""data_pipeline 의 쓰기 도구가 쓰는 Oracle 연결입니다.

애플리케이션은 읽기 전용 Common 세션을 쓰고, DDL·적재만 이 연결을 씁니다.
"""

import os                                                                        # Oracle 사용자 환경변수를 읽어 금지 사용자를 검사

import oracledb                                                                  # 설정된 Oracle 접속 인자로 연결 생성

from common.oracle_db_session import oracle_connect_params                       # 공통 Wallet·DSN 설정으로 접속 인자 구성
from common.query_log_config import load_project_environment                     # 저장소 환경 설정을 접속 전에 읽음

from ...simple.config import DENIED_DB_USERS                                     # 금지 사용자 목록의 단일 기준 사용


# ==============================================================
# 환경 설정을 읽고 Thin 모드 접속 인자를 구성해 Oracle 연결을 반환
# 금지 사용자는 연결 전에 거절한다. 쓰기 방지 트랜잭션 설정은 이 함수에서 적용하지 않는다.
# ==============================================================
def connect() -> oracledb.Connection:
    load_project_environment()                                                   # 저장소 환경 파일을 읽고 Oracle 접속 변수를 준비

    if (os.getenv("ORACLE_USER") or "").strip().upper() in DENIED_DB_USERS:      # 대소문자·공백을 정규화한 계정명이 금지 목록에 있는지 확인
        raise PermissionError("ADMIN 계정은 사용하지 않습니다.")                            # 관리 계정 연결 시도는 Oracle 호출 전에 거절
    return oracledb.connect(**oracle_connect_params())                           # **로 공통 Wallet·DSN 인자를 펼쳐 실제 연결 생성
