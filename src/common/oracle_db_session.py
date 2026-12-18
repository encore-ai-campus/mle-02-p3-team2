"""Oracle DB(일반 Oracle / Oracle Cloud Autonomous Database)용 ``QuerySession`` 구현 모듈.

``PostgresDbSession`` / ``Neo4jDbSession`` 과 같은 메서드 이름(``select_list``, ``select_one``,
``execute``, ``execute_many``, ``transaction``)으로 ``namespace.statement`` ID의 SQL을 실행한다.
드라이버는 ``python-oracledb`` 의 Thin 모드(Oracle Client 설치 불필요)를 사용한다.

일반 Oracle과 ADB Wallet 접속은 클래스를 나누지 않고 환경변수로 구분한다.

    ORACLE_USER / ORACLE_PASSWORD / ORACLE_DSN        필수
    ORACLE_CONFIG_DIR                                 tnsnames.ora 폴더(DSN에 alias를 쓸 때)
    ORACLE_WALLET_LOCATION / ORACLE_WALLET_PASSWORD   ADB mTLS Wallet(ewallet.pem 폴더와 비밀번호)
    ORACLE_POOL_MIN_SIZE / ORACLE_POOL_MAX_SIZE       pool 크기(기본 1 / 5)

    일반 Oracle            ORACLE_DSN=host:1521/service_name (Easy Connect)
    ADB + Wallet (mTLS)    ORACLE_DSN=mydb_high + ORACLE_WALLET_LOCATION=<압축 푼 Wallet 폴더> + ORACLE_WALLET_PASSWORD
    ADB TLS (Wallet 없음)  ORACLE_DSN=(description=(...)(protocol=tcps)...) 콘솔의 TLS 연결 문자열 전체

호출 흐름(조회):
    Repository → ``select_list("card.select_card", {...})`` → ``_query()`` 로 SQL 조회
    → 트랜잭션 연결 또는 pool에서 대여한 연결 → ``cursor.execute(sql, parameters)``
    → 행을 dict list로 변환 → 로그 출력 후 반환(연결은 pool에 반환)

이 모듈은 import 시점에 ``oracledb`` 를 필요로 하지 않고, pool을 처음 만들 때 import한다.
"""

from array import array
from collections.abc import Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import json
import logging
import math
import os
from pathlib import Path
import re
from threading import RLock, local
from time import perf_counter
from typing import Any, Self

from .query_log_config import SQL_LOGGER_NAME, load_project_environment
from .query_logger import DEFAULT_SENSITIVE_KEYS, QueryLogger, is_numeric_sequence, parse_json_vector
from .query_session import QuerySession

# 공통 SQL logger(<common 패키지>.sql)의 하위 logger라서 attach_query_log_handlers() 로 켠 SQL 로그 설정을 그대로 따른다.
# (아카이브 개선 2026-11-28: 다른 프로젝트 이름 "car_search_rag.sql.oracle" 하드코딩 제거)
logger = logging.getLogger(f"{SQL_LOGGER_NAME}.oracle")

REQUIRED_ENV_NAMES: tuple[str, ...] = ("ORACLE_USER", "ORACLE_PASSWORD", "ORACLE_DSN")
WALLET_PEM_FILE = "ewallet.pem"                                                                                                          # Thin 모드가 읽는 Wallet 파일(cwallet.sso는 Thick 모드 전용)
TNSNAMES_FILE = "tnsnames.ora"
# 아카이브 표준(2026-11-28): Mapper 기본 확장자는 .sql (Repository 와 같은 이름·같은 폴더).
# 기존 프로젝트 사본은 mapper_suffix=".oracle" 로 그대로 쓸 수 있다.
# PostgresDbSession도 *.sql 을 재귀 검색하므로 한 mapper_root에는 한 DB의 mapper만 둔다.
DEFAULT_MAPPER_SUFFIX = ".sql"
LEGACY_MAPPER_SUFFIX = ".oracle"
MAPPER_SUFFIX = DEFAULT_MAPPER_SUFFIX                                                                                                    # 하위 호환용 이름(기본 확장자)
# 명시적 VECTOR 바인드에서 Python list/tuple 을 바꿀 array 형식(FLOAT32). 아카이브 임베딩 컬럼은 VECTOR(1536, FLOAT32).
VECTOR_ARRAY_TYPECODE = "f"
# python-oracledb 가 VECTOR 로 바인드하는 array.array 형식: FLOAT32 / FLOAT64 / INT8 / BINARY
VECTOR_ARRAY_TYPECODES = frozenset({"f", "d", "b", "B"})
# verify_session_user=True 일 때 실제 접속 계정을 확인하는 고정 SQL(입력값을 조립하지 않는다).
SESSION_USER_SQL = "SELECT SYS_CONTEXT('USERENV', 'SESSION_USER') FROM DUAL"
SET_READ_ONLY_SQL = "SET TRANSACTION READ ONLY"

_STATEMENT_HEADER = re.compile(r"^[ \t]*--[ \t]*name:[ \t]*(\S+)[ \t]*$", re.MULTILINE)
# 선언처럼 보이지만 형식이 틀린 줄(뒤에 주석, 대문자 NAME 등)을 찾아 앞 statement에 섞이지 않게 막는다.
_HEADER_LIKE = re.compile(r"^[ \t]*--[ \t]*name[ \t]*:", re.MULTILINE | re.IGNORECASE)
_LEADING_BLOCK_COMMENTS = re.compile(r"^(\s*/\*.*?\*/)+", re.DOTALL)
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# 끝의 ';' 가 문법의 일부인 PL/SQL 블록과 저장 프로시저 정의
_PLSQL_START = re.compile(
    r"^(BEGIN|DECLARE|CREATE\s+(OR\s+REPLACE\s+)?((NON)?EDITIONABLE\s+)?"
    r"(PROCEDURE|FUNCTION|PACKAGE|TRIGGER|TYPE)\b)",
    re.IGNORECASE,
)
# combined SQL 로그 렌더링(로그 전용, 실행에는 쓰지 않는다)
_BIND_NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_$#")
_Q_QUOTE_CLOSERS = {"[": "]", "{": "}", "(": ")", "<": ">"}
LOG_BYTES_PREVIEW_LIMIT = 64                                                                                                             # combined 로그에 HEXTORAW 로 그대로 표시할 최대 bytes 길이
ORACLE_LITERAL_MAX_BYTES = 4000                                                                                                          # SQL 문자열 리터럴 최대 길이(초과 시 ORA-01704). 넘으면 CLOB 조각으로 결합
ORACLE_CLOB_CHUNK_BYTES = 3000                                                                                                           # CLOB 조각 하나의 UTF-8 bytes 상한 (리터럴 한도보다 여유 있게)
NOTE_MASKED = "-- NOT REPRODUCIBLE AS-IS: masked values ('<MASKED>') differ from the executed values"
NOTE_VECTOR = "-- NOT REPRODUCIBLE AS-IS: vector values are shown as previews, not the executed values"
NOTE_BYTES = "-- NOT REPRODUCIBLE AS-IS: long binary values are shown as previews, not the executed values"


# region 1. 접속 설정(환경변수)
# region [DB 설명] python-oracledb Thin 모드와 ADB Wallet
# Thin 모드는 Python만으로 Oracle Net 프로토콜을 구현해 Instant Client 설치가 필요 없다(기본 모드).
# ADB mTLS 접속은 콘솔에서 받은 Wallet zip을 풀어 쓰며, Thin 모드는 그중 다음 파일만 읽는다.
#   tnsnames.ora : DSN alias(mydb_high 등) → 실제 접속 주소.   config_dir 로 지정
#   ewallet.pem  : 클라이언트 인증서·CA(Wallet 비밀번호로 암호화). wallet_location 으로 지정
# ADB에서 "mTLS 필수"를 끄면 Wallet 없이 TLS 연결 문자열만으로도 접속할 수 있다.
# endregion
def _existing_directory(value: str, env_name: str) -> Path:
    """환경변수에 적은 폴더가 실제로 있는지 확인한다(없으면 접속 시도 전에 오류)."""
    path = Path(value).expanduser()
    if not path.is_dir():
        raise FileNotFoundError(f"{env_name} directory does not exist: {path}")
    return path


def oracle_connect_params(environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """환경변수로 ``oracledb.create_pool()`` 에 넘길 접속 인자를 만든다. DB에는 접속하지 않는다.

    Wallet 설정(``ORACLE_WALLET_LOCATION`` 또는 ``ORACLE_WALLET_PASSWORD``)이 있으면 Wallet(mTLS) 접속,
    없으면 일반 접속이다. Wallet 폴더만 지정하고 ``ORACLE_CONFIG_DIR`` 를 비워 두면, 그 폴더에
    ``tnsnames.ora`` 가 있을 때 ``config_dir`` 로도 사용한다(압축 푼 ADB Wallet 폴더 하나로 설정).

    Args:
        environ: 읽을 환경변수 Mapping. ``None`` 이면 ``os.environ``. (``.env`` 로딩은 호출자 책임)

    Returns:
        ``user``, ``password``, ``dsn`` 과 필요한 경우 ``config_dir``, ``wallet_location``,
        ``wallet_password`` 를 담은 dict.

    Raises:
        ValueError: 필수 환경변수가 비어 있거나 Wallet 폴더를 알 수 없는 경우(값은 메시지에 넣지 않는다).
        FileNotFoundError: 지정한 폴더 또는 ``ewallet.pem`` 이 없는 경우.
    """
    env = os.environ if environ is None else environ
    missing = [name for name in REQUIRED_ENV_NAMES if not env.get(name)]
    if missing:
        raise ValueError("Missing Oracle settings: " + ", ".join(missing))
    params: dict[str, Any] = {
        "user": env["ORACLE_USER"],
        "password": env["ORACLE_PASSWORD"],
        "dsn": env["ORACLE_DSN"].strip(),
    }

    config_dir = (env.get("ORACLE_CONFIG_DIR") or "").strip()
    if config_dir:
        params["config_dir"] = str(_existing_directory(config_dir, "ORACLE_CONFIG_DIR"))

    wallet_location = (env.get("ORACLE_WALLET_LOCATION") or "").strip()
    wallet_password = env.get("ORACLE_WALLET_PASSWORD") or ""
    if wallet_location or wallet_password:
        if not wallet_location and not config_dir:
            raise ValueError("ORACLE_WALLET_PASSWORD requires ORACLE_WALLET_LOCATION or ORACLE_CONFIG_DIR")
        env_name = "ORACLE_WALLET_LOCATION" if wallet_location else "ORACLE_CONFIG_DIR"
        wallet_dir = _existing_directory(wallet_location or config_dir, env_name)
        if not (wallet_dir / WALLET_PEM_FILE).is_file():
            raise FileNotFoundError(
                f"{WALLET_PEM_FILE} not found in {wallet_dir}; python-oracledb Thin mode reads ewallet.pem "
                "(cwallet.sso is for Thick mode only)"
            )
        params["wallet_location"] = str(wallet_dir)
        if wallet_password:
            params["wallet_password"] = wallet_password
        if "config_dir" not in params and (wallet_dir / TNSNAMES_FILE).is_file():
            params["config_dir"] = str(wallet_dir)
    return params


def connection_mode(params: Mapping[str, Any]) -> str:
    """로그용 접속 방식 이름. 비밀번호·DSN 같은 값은 포함하지 않는다."""
    return "wallet" if "wallet_location" in params else "basic"


def pool_size_settings(environ: Mapping[str, str] | None = None) -> tuple[int, int]:
    """``ORACLE_POOL_MIN_SIZE`` / ``ORACLE_POOL_MAX_SIZE`` 를 읽어 검증한다(기본 1 / 5).

    Raises:
        ValueError: 숫자가 아니거나 ``0 <= min <= max, max >= 1`` 을 만족하지 않는 경우.
    """
    env = os.environ if environ is None else environ
    min_size = int(env.get("ORACLE_POOL_MIN_SIZE") or "1")
    max_size = int(env.get("ORACLE_POOL_MAX_SIZE") or "5")
    if min_size < 0 or max_size < 1 or min_size > max_size:
        raise ValueError("ORACLE_POOL_MIN_SIZE and ORACLE_POOL_MAX_SIZE must satisfy 0 <= min <= max and max >= 1")
    return min_size, max_size


# endregion
# region 2. mapper / 결과 변환 도우미
def normalize_statement(text: str) -> str:
    """mapper에서 잘라낸 SQL을 oracledb가 실행할 수 있는 형태로 정리한다.

    * 끝쪽의 빈 줄과 ``--`` 주석 줄(다음 statement 설명)을 제거한다.
    * SQL*Plus 실행 기호 ``/`` 줄을 제거한다.
    * 일반 SQL 끝의 ``;`` 를 제거한다(남아 있으면 ORA-00933/ORA-00911). PL/SQL 블록은 유지한다.
    """
    lines = text.strip().splitlines()
    while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("--") or lines[-1].strip() == "/"):
        lines.pop()
    sql = "\n".join(lines).strip()
    body = "\n".join(line for line in lines if not line.lstrip().startswith("--"))
    body = _LEADING_BLOCK_COMMENTS.sub("", body).strip()
    if not _PLSQL_START.match(body):
        sql = sql.rstrip(";").rstrip()
    return sql


def snake_to_camel(name: str) -> str:
    """Oracle 컬럼명을 camelCase로 바꾼다. 대문자 이름(따옴표 없는 식별자)은 먼저 소문자로 만든다.

    Example:
        ``CARD_ID`` → ``cardId``, ``card_name`` → ``cardName``, ``"cardNo"`` 별칭 → ``cardNo``
    """
    base = name.lower() if name.isupper() else name
    parts = base.split("_")
    return parts[0] + "".join(word.capitalize() for word in parts[1:])


def oracle_error_code(exc: BaseException) -> str | None:
    """oracledb 예외의 오류 코드(``ORA-00942``, ``DPY-6005`` 등). oracledb 예외가 아니면 ``None``."""
    error = exc.args[0] if getattr(exc, "args", None) else None
    return getattr(error, "full_code", None)


def _bind_parameters(parameters: Any) -> Any:
    """oracledb에 넘길 바인딩 값. Mapping은 dict 복사본으로, None은 빈 dict로 바꾼다(위치 바인딩 list는 그대로)."""
    if parameters is None:
        return {}
    if isinstance(parameters, Mapping):
        return dict(parameters)
    return parameters


def _normalize_user(name: Any) -> str:
    """계정 이름 비교용 정규화. 따옴표 없는 Oracle 식별자처럼 앞뒤 공백을 지우고 대문자로 바꾼다."""
    return str(name).strip().upper()


def _log_bind_view(bind: Any) -> Any:
    """로그 전용 사본. array.array 벡터를 list로 바꿔 QueryLogger 의 벡터 축약 표시를 그대로 쓰게 한다."""
    if isinstance(bind, dict) and any(isinstance(value, array) for value in bind.values()):
        return {key: value.tolist() if isinstance(value, array) else value for key, value in bind.items()}
    return bind


# endregion
# region 3. combined SQL 로그 렌더링 (로그 전용)
# region [DB 설명] combined 로그와 실제 실행의 분리
# python-oracledb 는 SQL 과 바인드 값을 서버에 따로 보내므로(서버 바인딩) 값이 채워진 SQL 문자열이 없다.
# psycopg 의 mogrify() 같은 드라이버 기능도 없어서, 아래 함수가 :NAME 자리에 Oracle 리터럴을 넣은 문자열을 직접 만든다.
# 이 문자열은 로그 확인용이다. 실제 실행은 항상 원본 SQL + 바인드 dict 로 cursor.execute() 가 수행한다.
# 렌더링에는 QueryLogger 가 마스킹·벡터 축약을 적용한 로그용 사본만 넘어오므로 원본 값은 로그에 나타나지 않는다.
# endregion
# region [DB 설명] 긴 문자열 리터럴과 CLOB 조각 결합
# Oracle SQL 문자열 리터럴 한도는 STANDARD 4000, EXTENDED 32767 bytes다.
# 1536 차원 질문 벡터 JSON(약 30KB)처럼 긴 값은 TO_CLOB('조각1') || TO_CLOB('조각2') ... 로 나눠 결합한다.
# 결과는 CLOB 이며 TO_VECTOR·JSON_TABLE 은 CLOB 입력을 받는다. 조각 경계는 문자 단위라 결합 결과는 원래 문자열과 같다.
# 4000 bytes 이하 값은 기존처럼 일반 리터럴('...')로 둔다 (VARCHAR2 비교 동작 유지).
# endregion
def _clob_concat(text: str) -> str:
    """긴 문자열을 ``ORACLE_CLOB_CHUNK_BYTES`` 이하 조각의 ``TO_CLOB('...')`` 결합식으로 만든다(로그 전용)."""
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for char in text:
        piece = "''" if char == "'" else char                                                                                            # 이스케이프한 표기로 크기를 센다
        piece_bytes = len(piece.encode("utf-8"))
        if current and size + piece_bytes > ORACLE_CLOB_CHUNK_BYTES:                                                                     # 다음 문자가 들어가지 않으면 조각을 닫음
            chunks.append("".join(current))
            current, size = [], 0
        current.append(piece)
        size += piece_bytes
    if current:
        chunks.append("".join(current))
    return "(" + "\n || ".join(f"TO_CLOB('{chunk}')" for chunk in chunks) + ")"


def _quote_text(text: str, max_literal_bytes: int = ORACLE_LITERAL_MAX_BYTES) -> str:
    """작은따옴표를 이스케이프하고 설정된 바이트 한도를 초과하면 CLOB으로 나눈다."""
    escaped = text.replace("'", "''")
    if len(escaped.encode("utf-8")) <= max_literal_bytes:
        return "'" + escaped + "'"
    return _clob_concat(text)


def _timestamp_literal(value: datetime) -> str:
    """datetime 을 ``TIMESTAMP 'YYYY-MM-DD HH24:MI:SS[.FF] [TZH:TZM]'`` 리터럴로 만든다."""
    timespec = "microseconds" if value.microsecond else "seconds"
    text = value.replace(tzinfo=None).isoformat(sep=" ", timespec=timespec)
    offset = value.strftime("%z")                                                                                                        # 예: "+0900", tz 정보가 없으면 ""
    if offset:
        text += f" {offset[:3]}:{offset[3:5]}"
    return f"TIMESTAMP '{text}'"


def _interval_literal(value: timedelta) -> str:
    """timedelta 를 ``INTERVAL 'D HH:MI:SS.FF' DAY(9) TO SECOND(6)`` 리터럴로 만든다."""
    sign = "-" if value < timedelta(0) else ""
    value = abs(value)
    hours, remainder = divmod(value.seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return (f"INTERVAL '{sign}{value.days} {hours:02d}:{minutes:02d}:{seconds:02d}.{value.microseconds:06d}'"
            " DAY(9) TO SECOND(6)")


def oracle_literal(value: Any, max_literal_bytes: int = ORACLE_LITERAL_MAX_BYTES) -> str:
    """로그 표시용 값을 Oracle SQL 리터럴 문자열로 바꾼다. DB 실행에는 쓰지 않는다.

    ``None`` → ``NULL``, bool → ``TRUE``/``FALSE``, 숫자 → 그대로(NaN·무한대는 ``BINARY_DOUBLE_*``),
    datetime → ``TIMESTAMP '...'``, date → ``DATE '...'``, timedelta → ``INTERVAL ... DAY TO SECOND``,
    짧은 bytes → ``HEXTORAW('...')``, dict/list/tuple → JSON 문자열 리터럴, 그 밖의 값 → 문자열 리터럴.
    설정된 리터럴 바이트 한도를 넘으면 ``TO_CLOB`` 조각 결합식으로 만든다.
    """
    # region [Python 설명] isinstance 검사 순서
    # bool 은 int 의 하위 타입, datetime 은 date 의 하위 타입이다. 그래서 하위 타입(bool, datetime)을 먼저 검사해야
    # True 가 1 로, datetime 이 시각 없는 DATE 로 잘못 표시되지 않는다.
    # endregion
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "BINARY_DOUBLE_NAN"
        if math.isinf(value):
            return "BINARY_DOUBLE_INFINITY" if value > 0 else "-BINARY_DOUBLE_INFINITY"
        return repr(value)
    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else _quote_text(str(value))
    if isinstance(value, datetime):
        return _timestamp_literal(value)
    if isinstance(value, date):
        return f"DATE '{value.isoformat()}'"
    if isinstance(value, time):
        return _quote_text(value.isoformat())                                                                                            # Oracle 에는 TIME 타입이 없어 문자열로 표시
    if isinstance(value, timedelta):
        return _interval_literal(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        data = bytes(value)
        if len(data) > LOG_BYTES_PREVIEW_LIMIT:
            return _quote_text(f"<BYTES length={len(data)}>")
        return f"HEXTORAW('{data.hex().upper()}')"
    if isinstance(value, (dict, list, tuple)):
        return _quote_text(json.dumps(value, ensure_ascii=False, default=str), max_literal_bytes)
    return _quote_text(str(value), max_literal_bytes)


def _skip_quoted(sql: str, start: int) -> int:
    """``start`` 의 ``'`` 로 시작한 문자열 리터럴이 끝난 다음 위치를 반환한다(``''`` 는 이스케이프)."""
    index = start + 1
    while index < len(sql):
        if sql[index] == "'":
            if sql.startswith("''", index):
                index += 2
                continue
            return index + 1
        index += 1
    return len(sql)


def _q_quote_end(sql: str, start: int) -> int | None:
    """``start`` 가 ``q'[...]'`` 대체 인용 리터럴의 ``q`` 이면 리터럴이 끝난 다음 위치, 아니면 ``None``."""
    if not sql.startswith("'", start + 1) or start + 2 >= len(sql):
        return None
    previous = sql[start - 1] if start > 0 else ""
    if previous in _BIND_NAME_CHARS:
        # nq'...' (national) 은 허용하고, 식별자 중간의 q' (예: ABCQ'...') 는 대체 인용이 아니다.
        before_n = sql[start - 2] if start > 1 else ""
        if previous not in "nN" or before_n in _BIND_NAME_CHARS:
            return None
    delimiter = sql[start + 2]
    closer = _Q_QUOTE_CLOSERS.get(delimiter, delimiter) + "'"
    end = sql.find(closer, start + 3)
    return len(sql) if end < 0 else end + 2


def render_oracle_sql(sql: str, parameters: Any, max_literal_bytes: int = ORACLE_LITERAL_MAX_BYTES) -> str:
    """``:NAME`` 바인드 자리에 로그용 값의 Oracle 리터럴을 넣은 SQL 문자열을 만든다(로그 전용).

    문자열 리터럴(``'...'``, ``q'[...]'``), 따옴표 식별자(``"..."``), ``--`` / ``/* */`` 주석 안의
    ``:NAME`` 표기는 바꾸지 않는다. 바인드 이름은 끝까지 읽어 비교하므로 ``:ID`` 와 ``:ID2`` 를 혼동하지 않으며,
    같은 이름이 여러 번 나오면 모두 같은 값으로 바꾼다. 이름 비교는 대소문자를 무시한다(oracledb 와 같다).

    Args:
        sql: 등록된 Mapper SQL 원문.
        parameters: 로그용 바인드 값(마스킹·벡터 축약된 사본). Mapping 은 이름 바인드,
            list/tuple 은 나오는 순서대로 위치 바인드(``:1``, ``:2`` ...)로 본다.

    Returns:
        값이 결합된 SQL. Mapping 에 없는 바인드는 원래 ``:NAME`` 으로 남긴다.

    Raises:
        ValueError: 위치 바인드 값 개수가 SQL 의 바인드 개수와 다른 경우(QueryLogger 가 SQL 원문 로그로 되돌린다).
    """
    named: dict[str, Any] | None = None
    positional: list[Any] | None = None
    if isinstance(parameters, Mapping):
        named = {str(key).upper(): value for key, value in parameters.items()}
    elif isinstance(parameters, (list, tuple)):
        positional = list(parameters)
    else:
        named = {}
    position = 0
    parts: list[str] = []
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        end: int | None = None
        if char == "-" and sql.startswith("--", index):
            newline = sql.find("\n", index)
            end = length if newline < 0 else newline                                                                                     # 줄 주석: 줄바꿈 전까지 그대로
        elif char == "/" and sql.startswith("/*", index):
            close = sql.find("*/", index + 2)
            end = length if close < 0 else close + 2                                                                                     # 블록 주석·옵티마이저 힌트 그대로
        elif char in "qQ":
            end = _q_quote_end(sql, index)                                                                                               # q'[...]' 대체 인용 리터럴
        elif char == "'":
            end = _skip_quoted(sql, index)                                                                                               # 일반 문자열 리터럴
        elif char == '"':
            close = sql.find('"', index + 1)
            end = length if close < 0 else close + 1                                                                                     # 따옴표 식별자
        elif char == ":" and index + 1 < length and sql[index + 1] in _BIND_NAME_CHARS and sql[index + 1] not in "$#":
            name_end = index + 1
            while name_end < length and sql[name_end] in _BIND_NAME_CHARS:
                name_end += 1
            if positional is not None:
                if position >= len(positional):
                    raise ValueError("fewer positional bind values than bind placeholders")
                parts.append(oracle_literal(positional[position], max_literal_bytes))
                position += 1
            else:
                key = sql[index + 1:name_end].upper()
                parts.append(oracle_literal(named[key], max_literal_bytes) if key in named else sql[index:name_end])
            index = name_end
            continue
        if end is None:
            parts.append(char)
            index += 1
        else:
            parts.append(sql[index:end])
            index = end
    if positional is not None and position != len(positional):
        raise ValueError("more positional bind values than bind placeholders")
    return "".join(parts)


def _contains_value(value: Any, predicate) -> bool:
    """dict/list/tuple 을 재귀로 살펴 ``predicate`` 를 만족하는 값이 있는지 확인한다."""
    if predicate(value):
        return True
    if isinstance(value, Mapping):
        return any(_contains_value(item, predicate) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_value(item, predicate) for item in value)
    return False


def combined_log_notes(query_logger: QueryLogger, log_view: Any, *, replay: bool = False) -> list[str]:
    """결합 SQL 이 실제 실행 값과 달라지는 경우의 ``--`` 주석 줄 목록(로그 전용).

    - 민감 키가 ``<MASKED>`` 로 바뀐 경우 (replay 도 마스킹은 유지하므로 표시)
    - 벡터(``array``, 긴 숫자 list/tuple, 숫자 JSON 배열 문자열)가 ``<VECTOR ...>`` 미리보기로 바뀐 경우 (combined 만)
    - ``LOG_BYTES_PREVIEW_LIMIT`` 를 넘는 bytes 가 ``<BYTES length=N>`` 으로 바뀐 경우
    """
    values = log_view or {}
    notes = []
    if values and query_logger.mask(values) is not values:
        notes.append(NOTE_MASKED)
    min_length = query_logger.VECTOR_LOG_SEQUENCE_MIN_LENGTH
    if not replay and _contains_value(values, lambda item: is_numeric_sequence(item, min_length)
                                      or parse_json_vector(item, min_length) is not None):
        notes.append(NOTE_VECTOR)
    if _contains_value(values, lambda item: isinstance(item, (bytes, bytearray, memoryview))
                       and len(bytes(item)) > LOG_BYTES_PREVIEW_LIMIT):
        notes.append(NOTE_BYTES)
    return notes


# endregion
# region 4. Oracle 세션
class OracleDbSession(QuerySession):
    """``namespace.statement`` 이름의 SQL을 python-oracledb connection pool로 실행한다.

    ``mapper_root`` 아래의 ``*.sql`` (기본, ``mapper_suffix`` 로 변경) 파일을 재귀적으로 찾는다.
    파일 이름(stem)이 namespace이고, 파일 안의 ``-- name: statement`` 줄이 statement의 시작이다.
    바인딩은 Oracle 형식 ``:NAME`` 이다.

    Args:
        mapper_root: mapper 검색 시작 폴더(보통 Repository 가 있는 모듈 폴더).
        pool: 외부에서 만든 ``oracledb.ConnectionPool``. 생략하면 첫 쿼리 때 환경변수로 만들고
            이 세션이 소유·종료한다. 주입한 pool은 닫지 않는다.
        camel_case_keys: True(기본)면 ``CARD_ID`` → ``cardId``, False면 Oracle이 돌려준 컬럼명 그대로.
        sql_log_mode: combined / replay / separate / none. combined(기본)는 ``:NAME`` 자리에 로그용 값(벡터 축약)을 결합한 SQL만
            (``PARAMS`` 줄 없음), replay 는 전체 벡터를 넣고 민감 키만 가린 재실행용 결합 SQL(4000 bytes 초과 값은 CLOB 조각 결합),
            separate 는 SQL 원문 + ``PARAMS`` 줄, none 이면 QUERY 로그를 끈다.
            결합 렌더링이 실패하면 마스킹된 separate 형식으로 대체한다. 결합 SQL 은 로그 전용이며 실행은 항상
            원본 SQL + 바인드로 한다. ``execute_many()`` 는 모드와 관계없이 SQL 원문 + 배치 파라미터로 기록한다(none 이면 끔).
        result_log / result_log_limit: 결과 표 로그(PostgreSQL / Neo4j와 같다).
        sensitive_log_keys: 로그에서만 ``<MASKED>`` 로 가릴 키. 기본값은 ``DEFAULT_SENSITIVE_KEYS``.
        mapper_suffix: mapper 파일 확장자. 기본 ``.sql``, 기존 프로젝트 사본 호환은 ``.oracle``.
        read_only: True면 ``execute()`` / ``execute_many()`` / ``transaction()`` 을 DB 접속 전에 거부하고,
            조회 연결마다 ``SET TRANSACTION READ ONLY`` 를 먼저 실행해 DB에서도 변경을 막는다.
        require_transaction: True면 트랜잭션 밖의 ``execute()`` / ``execute_many()`` 를 거부한다
            (기본 False = 기존 호출 단위 자동 commit 유지).
        denied_users: 접속을 거부할 계정 이름 목록(대소문자 무시). pool 생성 전에 ``ORACLE_USER`` 를 확인한다.
            정책값(예: ``("ADMIN",)``)은 각 모듈 Config 가 넘긴다.
        verify_session_user: True면 pool을 처음 쓸 때 실제 ``SESSION_USER`` 를 조회해
            ``ORACLE_USER`` (직접 만든 pool일 때)와 같은지, ``denied_users`` 에 없는지 확인한다.
        vector_keys: VECTOR 로 바인드할 파라미터 이름(대소문자 무시). list/tuple 값은 FLOAT32 ``array`` 로 바꾼다.
            이름과 관계없이 ``array.array`` (f/d/b/B) 값도 VECTOR 로 바인드한다.

    Example:
        .. code-block:: python

            with OracleDbSession(mapper_root=Path(__file__).resolve().parent, camel_case_keys=False) as session:
                rows = session.select_list("card_repository.select_by_company", {"COMPANY_ID": 10})
                with session.transaction():
                    session.execute("card_repository.insert_card", {"CARD_ID": 1, "CARD_NAME": "A"})

    Note:
        * 생성자는 DB에 접속하지 않는다. pool은 첫 쿼리 또는 ``ping()`` 때 만든다.
        * 트랜잭션 밖의 ``execute()`` / ``execute_many()`` 는 호출 단위로 commit한다(``require_transaction=False`` 일 때).
          실패하면 연결 반환 시 Oracle이 rollback한다.
        * CLOB/BLOB은 str/bytes로 받는다(``fetch_lobs=False``). 연결을 pool에 돌려준 뒤에도 값을 읽을 수 있게 하기 위함이다.
        * 트랜잭션 연결은 thread 별로 보관한다(``threading.local``). 한 세션을 여러 thread가 공유해도
          다른 thread의 조회가 진행 중인 트랜잭션 연결을 쓰지 않는다. 같은 thread 안의 asyncio 동시 작업끼리는
          분리되지 않으므로 await 사이에 걸친 트랜잭션을 여러 작업이 공유하지 않는다.
    """

    # ==============================================================
    # 멤버 변수 (값은 __init__ 에서 할당)
    # ==============================================================
    mapper_root: Path                                                                                                                    # mapper 검색 시작 폴더
    mapper_suffix: str                                                                                                                   # mapper 파일 확장자 (.sql 기본, .oracle 호환)
    camel_case_keys: bool                                                                                                                # 결과 key camelCase 변환 여부
    read_only: bool                                                                                                                      # 쓰기 차단 + SET TRANSACTION READ ONLY
    require_transaction: bool                                                                                                            # 트랜잭션 밖 변경 SQL 거부
    denied_users: frozenset[str]                                                                                                         # 접속 거부 계정(대문자)
    verify_session_user: bool                                                                                                            # 실제 SESSION_USER 확인 여부
    vector_keys: frozenset[str]                                                                                                          # VECTOR 로 바인드할 파라미터 이름(대문자)
    max_string_size: str                                                                                                                 # Oracle 문자열 한도 STANDARD 또는 EXTENDED
    query_logger: QueryLogger                                                                                                            # SQL·파라미터·결과 로그
    mappers: dict[str, str]                                                                                                              # "namespace.statement" → SQL
    mapper_paths: dict[str, Path]                                                                                                        # "namespace.statement" → mapper 파일 경로

    def __init__(
        self,
        *,
        mapper_root: str | Path,
        pool: Any = None,
        camel_case_keys: bool = True,
        sql_log_mode: str = "combined",
        result_log: bool = False,
        result_log_limit: int = 100,
        sensitive_log_keys: Collection[str] | None = DEFAULT_SENSITIVE_KEYS,
        mapper_suffix: str = DEFAULT_MAPPER_SUFFIX,
        read_only: bool = False,
        require_transaction: bool = False,
        denied_users: Collection[str] = (),
        verify_session_user: bool = False,
        vector_keys: Collection[str] = (),
        max_string_size: str = "STANDARD",
    ) -> None:
        """로그 설정과 pool 참조를 보관하고 mapper를 등록한다. DB에는 접속하지 않는다."""
        if not isinstance(mapper_suffix, str) or not re.fullmatch(r"\.[A-Za-z0-9_]+", mapper_suffix):
            raise ValueError("mapper_suffix must look like '.sql' or '.oracle'")
        if isinstance(denied_users, str) or isinstance(vector_keys, str):
            raise TypeError("denied_users and vector_keys must be collections of names, not a single string")
        if max_string_size not in ("STANDARD", "EXTENDED"):
            raise ValueError("max_string_size must be STANDARD or EXTENDED")
        self.max_string_size = max_string_size
        self.mapper_root = Path(mapper_root)
        self.mapper_suffix = mapper_suffix
        self.camel_case_keys = camel_case_keys
        self.read_only = read_only
        self.require_transaction = require_transaction
        self.denied_users = frozenset(_normalize_user(name) for name in denied_users)
        self.verify_session_user = verify_session_user
        self.vector_keys = frozenset(str(key).upper() for key in vector_keys)
        self._pool = pool
        self._owns_pool = pool is None                                                                                                   # 직접 만든 pool만 close()에서 닫는다
        self._pool_lock = RLock()
        self._local = local()                                                                                                            # thread 별 트랜잭션 연결(_active_connection)
        self._open_transactions = 0                                                                                                      # 모든 thread에서 진행 중인 트랜잭션 수(close() 보호용)
        self._session_user_verified = False
        self._expected_user: str | None = None                                                                                           # 직접 만든 pool 의 ORACLE_USER (verify_session_user 비교용)
        self.query_logger = QueryLogger(
            logger,
            log_mode=sql_log_mode,
            result_log=result_log,
            result_log_limit=result_log_limit,
            mode_option_name="sql_log_mode",
            query_label="SQL",
            sensitive_keys=sensitive_log_keys,
            combined_params_line=False,                                                                                                  # combined 는 결합 SQL만 출력(PARAMS 줄 중복 제거, 2026-11-28)
            allow_replay=True,                                                                                                           # 재실행용 결합 SQL 모드 허용 (2026-11-28)
        )
        self.mappers: dict[str, str] = {}
        self.mapper_paths: dict[str, Path] = {}
        self.register_mappers()

    # 아래 property들은 값을 QueryLogger에 위임한다(PostgresDbSession의 property 설명 참고).
    @property
    def sql_log_mode(self) -> str:
        """현재 SQL 상세 로그 모드(combined / separate / none)."""
        return self.query_logger.log_mode

    @sql_log_mode.setter
    def sql_log_mode(self, value: str) -> None:
        self.query_logger.log_mode = value

    @property
    def result_log(self) -> bool:
        """조회/실행 결과를 표 형태로 로그에 남길지 여부."""
        return self.query_logger.result_log

    @result_log.setter
    def result_log(self, value: bool) -> None:
        self.query_logger.result_log = value

    @property
    def result_log_limit(self) -> int:
        """결과 표 로그에 표시할 최대 행 수."""
        return self.query_logger.result_log_limit

    @result_log_limit.setter
    def result_log_limit(self, value: int) -> None:
        self.query_logger.result_log_limit = value

    @property
    def _active_connection(self) -> Any:
        """현재 thread 가 연 트랜잭션 연결. 트랜잭션 밖이거나 다른 thread 의 트랜잭션이면 ``None``."""
        return getattr(self._local, "connection", None)

    @_active_connection.setter
    def _active_connection(self, connection: Any) -> None:
        self._local.connection = connection

    @property
    def in_transaction(self) -> bool:
        """현재 thread 에서 이 세션의 ``transaction()`` 블록이 진행 중인지 여부.

        Service 가 바깥 트랜잭션에 합류할 때 쓴다.

        Example:
            .. code-block:: python

                scope = nullcontext() if session.in_transaction else session.transaction()
                with scope:
                    session.execute("result_repository.insert_result", {...})
        """
        return self._active_connection is not None

    #=========================================================
    # mapper 등록 / 조회
    #=========================================================
    def register_mappers(self) -> dict[str, str]:
        """``*{mapper_suffix}`` (기본 ``*.sql``) 파일의 ``-- name:`` 블록을 ``{"namespace.statement": SQL}`` 로 등록한다.

        Raises:
            FileNotFoundError / NotADirectoryError: ``mapper_root`` 가 없거나 폴더가 아닌 경우.
            ValueError: 선언 없는 파일, 잘못된 이름(aiosql의 ``!`` 같은 접미사 포함), 빈 statement, 중복 statement.
        """
        if not self.mapper_root.exists():
            raise FileNotFoundError(f"Oracle SQL mapper root does not exist: {self.mapper_root}")
        if not self.mapper_root.is_dir():
            raise NotADirectoryError(f"Oracle SQL mapper root is not a directory: {self.mapper_root}")
        for path in sorted(self.mapper_root.rglob(f"*{self.mapper_suffix}")):
            text = path.read_text(encoding="utf-8-sig")
            headers = list(_STATEMENT_HEADER.finditer(text))
            valid_starts = {header.start() for header in headers}
            for candidate in _HEADER_LIKE.finditer(text):
                if candidate.start() not in valid_starts:
                    line_no = text.count("\n", 0, candidate.start()) + 1
                    raise ValueError(f"Malformed '-- name:' line at {path}:{line_no}; use '-- name: statement_name' alone on the line")
            if not headers:
                raise ValueError(f"No '-- name: statement' declarations found in '{path}'")
            namespace = path.stem
            if not _IDENTIFIER.fullmatch(namespace):
                raise ValueError(f"Invalid Oracle SQL mapper namespace {namespace!r} in '{path}'")
            for index, header in enumerate(headers):
                statement = header.group(1)
                if not _IDENTIFIER.fullmatch(statement):
                    raise ValueError(
                        f"Invalid statement name {statement!r} in '{path}' "
                        "(Oracle mapper names have no aiosql suffix such as '!' or '^')"
                    )
                statement_id = f"{namespace}.{statement}"
                end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
                sql = normalize_statement(text[header.end():end])
                if not sql:
                    raise ValueError(f"Empty Oracle SQL statement '{statement_id}' in '{path}'")
                if statement_id in self.mappers:
                    raise ValueError(
                        f"Duplicate Oracle SQL statement '{statement_id}' in "
                        f"'{self.mapper_paths[statement_id]}' and '{path}'"
                    )
                self.mappers[statement_id] = sql
                self.mapper_paths[statement_id] = path
        return self.mappers

    def _query(self, statement_id: str) -> str:
        """``namespace.statement`` ID를 검증하고 등록된 SQL을 반환한다.

        Raises:
            ValueError: 형식이 잘못된 경우.  LookupError: 등록되지 않은 경우.
        """
        if not isinstance(statement_id, str) or statement_id.count(".") != 1:
            raise ValueError("statement_id must use namespace.statement format")
        namespace, statement = statement_id.split(".", 1)
        if not _IDENTIFIER.fullmatch(namespace) or not _IDENTIFIER.fullmatch(statement):
            raise ValueError("statement_id must contain valid namespace and statement identifiers")
        try:
            return self.mappers[statement_id]
        except KeyError as exc:
            raise LookupError(f"Oracle SQL statement '{statement_id}' was not found") from exc

    #=========================================================
    # 연결 생성 / 대여 / 종료
    #=========================================================
    def _get_pool(self):
        """pool을 처음 한 번만 만들고 이후 재사용한다. 생성 실패한 pool은 보관하지 않는다.

        ``denied_users`` 는 pool 생성 전에 ``ORACLE_USER`` 로, ``verify_session_user`` 는 pool을 처음 쓸 때
        실제 ``SESSION_USER`` 로 확인한다. 정책 위반이면 ``PermissionError`` 이고 직접 만든 pool은 닫고 보관하지 않는다.
        """
        with self._pool_lock:
            if self._pool is None:
                import oracledb                                                                                                          # 실제 접속이 필요할 때만 드라이버를 불러온다

                load_project_environment()                                                                                               # 저장소 .env를 읽되 이미 설정된 프로세스 환경변수는 유지
                params = oracle_connect_params()
                self._check_user_policy(params["user"], source="ORACLE_USER")                                                            # 거부 계정은 접속 시도 전에 차단
                min_size, max_size = pool_size_settings()
                try:
                    # Thin 모드 기본값을 그대로 쓴다(init_oracle_client()를 호출하지 않음).
                    # ping_interval(기본 60초)이 오래 쉰 연결을 대여 전에 확인해 ADB idle 끊김에 대응한다.
                    self._pool = oracledb.create_pool(min=min_size, max=max_size, increment=1, **params)
                except Exception as exc:
                    self._log_error("POOL CREATE", "-", exc)
                    raise
                self._expected_user = _normalize_user(params["user"])
                # 비밀번호·DSN은 남기지 않고 접속 방식과 pool 크기만 기록한다.
                logger.info("ORACLE POOL created mode=%s min_size=%d max_size=%d",
                            connection_mode(params), min_size, max_size)
            if self.verify_session_user and not self._session_user_verified:
                self._verify_session_user(self._pool)
            return self._pool

    def _check_user_policy(self, user: str, *, source: str) -> None:
        """계정이 ``denied_users`` 에 있으면 ``PermissionError``. 비밀번호 같은 값은 메시지에 넣지 않는다."""
        if _normalize_user(user) in self.denied_users:
            logger.error("ORACLE ACCOUNT POLICY REJECTED source=%s", source)
            raise PermissionError(f"{source} is a denied account for this session (denied_users policy)")

    def _verify_session_user(self, pool) -> None:
        """실제 DB 세션 계정을 조회해 정책과 맞는지 확인한다. 실패하면 직접 만든 pool은 닫고 버린다."""
        try:
            with pool.acquire() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(SESSION_USER_SQL)
                    row = cursor.fetchone()
                connection.rollback()                                                                                                    # 조회만 했으므로 트랜잭션 상태를 남기지 않는다
            session_user = _normalize_user(row[0]) if row and row[0] else ""
            expected = self._expected_user if self._owns_pool else None
            if not session_user:
                raise PermissionError("Oracle SESSION_USER could not be verified")
            self._check_user_policy(session_user, source="SESSION_USER")
            if expected is not None and session_user != expected:
                logger.error("ORACLE ACCOUNT POLICY REJECTED source=SESSION_USER reason=mismatch")
                raise PermissionError("Oracle SESSION_USER does not match ORACLE_USER")
        except PermissionError:
            self._discard_owned_pool(pool)
            raise
        except Exception as exc:
            self._log_error("VERIFY SESSION USER", "-", exc)
            raise
        self._session_user_verified = True
        logger.info("ORACLE SESSION USER verified")

    def _discard_owned_pool(self, pool) -> None:
        """정책 위반으로 쓰지 않을 pool을 정리한다. 주입받은 pool은 닫지 않는다."""
        if not self._owns_pool:
            return
        try:
            pool.close(force=True)
        except Exception as exc:
            self._log_error("POOL CLOSE", "-", exc)
        if self._pool is pool:
            self._pool = None

    def _acquire(self):
        """pool에서 연결 하나를 빌린다. 접속 실패는 오류 코드만 로그로 남기고 원래 예외를 전파한다."""
        pool = self._get_pool()
        try:
            return pool.acquire()
        except Exception as exc:
            self._log_error("CONNECT", "-", exc)
            raise

    def _reject_write(self, operation: str) -> None:
        """``read_only`` / ``require_transaction`` 정책에 어긋나는 변경 작업을 DB 접속 전에 막는다."""
        if self.read_only:
            raise RuntimeError(f"읽기 전용 세션(read_only=True)에서는 {operation} 를 사용할 수 없습니다.")
        if self.require_transaction and not self.in_transaction and operation != "transaction()":
            raise RuntimeError(
                f"require_transaction=True 세션에서는 {operation} 를 transaction() 블록 안에서만 실행할 수 있습니다."
            )

    # region [DB 설명] oracledb 연결 반환과 commit
    # pool에서 빌린 연결은 `with connection:` 블록이 끝날 때(close) pool로 돌아가며,
    # 이때 commit하지 않은 작업은 Oracle이 rollback한다. 그래서 트랜잭션 밖의 변경 SQL은
    # 이 메서드가 블록 정상 종료 시 직접 commit한다(PostgreSQL pool.connection()의 동작과 같은 결과).
    # endregion
    @contextmanager
    def _connection(self, *, commit: bool) -> Iterator[Any]:
        """트랜잭션 중이면 그 연결을, 아니면 pool에서 빌린 연결을 제공한다.

        Args:
            commit: True면 트랜잭션 밖에서 블록이 정상 종료될 때 commit한다(변경 SQL용).
        """
        if self._active_connection is not None:
            yield self._active_connection
            return
        with self._acquire() as connection:
            if self.read_only:
                self._begin_read_only(connection)                                                                                        # 이 연결의 트랜잭션을 DB 수준 읽기 전용으로 시작
            yield connection
            if commit:
                try:
                    connection.commit()
                except Exception as exc:
                    self.query_logger.log_transaction_failure("COMMIT", exc)
                    raise
            elif self.read_only:
                connection.rollback()                                                                                                    # 읽기 전용 트랜잭션을 끝내고 pool에 반환

    # region [DB 설명] SET TRANSACTION READ ONLY
    # Oracle 의 SET TRANSACTION 은 트랜잭션의 첫 문장이어야 한다. pool 에서 빌린 연결은 반환 때 rollback 되어
    # 새 트랜잭션으로 시작하므로, 대여 직후 실행하면 이후 SELECT 는 읽기 일관성을 가지며
    # INSERT/UPDATE/DELETE 는 ORA-01456 으로 DB 가 거부한다. 블록 끝에서 rollback 으로 트랜잭션을 닫는다.
    # endregion
    def _begin_read_only(self, connection) -> None:
        """대여한 연결에 ``SET TRANSACTION READ ONLY`` 를 실행한다. 실패하면 오류 코드만 로그로 남긴다."""
        try:
            with connection.cursor() as cursor:
                cursor.execute(SET_READ_ONLY_SQL)
        except Exception as exc:
            self._log_error("SET READ ONLY", "-", exc)
            raise

    def ping(self) -> bool:
        """연결을 하나 빌려 서버 왕복(``connection.ping()``)을 확인한다. 실패하면 예외를 전파한다.

        Example:
            .. code-block:: python

                session.ping()   # 접속 정보·Wallet 설정 확인용
        """
        with self._connection(commit=False) as connection:
            try:
                connection.ping()
            except Exception as exc:
                self._log_error("PING", "-", exc)
                raise
        return True

    def close(self) -> None:
        """이 세션이 만든 pool을 닫는다. 주입받은 pool은 닫지 않는다. 반복 호출해도 안전하다.

        Raises:
            RuntimeError: 어느 thread 에서든 트랜잭션이 진행 중인 경우.
        """
        with self._pool_lock:
            if self._open_transactions:
                raise RuntimeError("Cannot close the Oracle session while a transaction is active")
            pool = self._pool if self._owns_pool else None
        if pool is None:
            return
        # 대여 중인 연결이 있으면 pool.close()가 예외를 낸다. 이때 참조를 유지해야 나중에 다시 닫을 수 있다.
        pool.close()
        with self._pool_lock:
            if self._pool is pool:
                self._pool = None
                self._session_user_verified = False                                                                                      # 다시 만든 pool 은 다시 확인한다

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    #=========================================================
    # 실행
    #=========================================================
    def _log_error(self, event: str, statement_id: str, exc: BaseException) -> None:
        """실패를 ERROR로 남긴다. 파라미터·접속 정보는 넣지 않고 예외 타입과 ORA/DPY 코드만 기록한다."""
        try:
            from .query_log_config import request_query_suffix                                                                          # 요청 안이면 SEQ·REQUEST_ID 를 붙여 sql 파일 로그와 이어 본다
            logger.error("ORACLE %s FAILED [%s]: %s %s%s", event, statement_id,
                         type(exc).__name__, oracle_error_code(exc) or "", request_query_suffix("sql", advance=False))
        except Exception:
            pass

    def _row_keys(self, description) -> list[str]:
        """``cursor.description`` 의 컬럼명을 dict key로 바꾼다."""
        names = [column[0] for column in description]
        return [snake_to_camel(name) for name in names] if self.camel_case_keys else names

    # region [DB 설명] VECTOR 바인드
    # python-oracledb 는 Python list 를 VECTOR 가 아니라 일반 배열로 해석하므로, VECTOR 컬럼·함수에 넘길 값은
    # array.array 로 바꾸고 cursor.setinputsizes(NAME=DB_TYPE_VECTOR) 로 형식을 지정한다.
    # 프로토타입 Oracle 전환본은 키 이름에 VECTOR/EMBEDDING 이 들어가면 변환했지만, 이름이 우연히 겹치는 것을
    # 막기 위해 아카이브는 vector_keys 로 이름을 명시하거나 array.array 값을 직접 넘긴 경우만 변환한다.
    # endregion
    def _prepare_vector_binds(self, bind: Any) -> list[str]:
        """바인드 dict(복사본)의 VECTOR 값을 ``array`` 로 바꾸고 VECTOR 로 지정할 키 목록을 반환한다."""
        if not isinstance(bind, dict):
            return []
        keys: list[str] = []
        for key, value in bind.items():
            if isinstance(value, array) and value.typecode in VECTOR_ARRAY_TYPECODES:
                keys.append(key)
            elif str(key).upper() in self.vector_keys and isinstance(value, (list, tuple)):
                bind[key] = array(VECTOR_ARRAY_TYPECODE, value)
                keys.append(key)
        return keys

    def _set_vector_input_sizes(self, cursor, keys: Collection[str]) -> None:
        """VECTOR 키를 ``DB_TYPE_VECTOR`` 로 지정한다. 키가 없으면 아무것도 하지 않는다."""
        if not keys:
            return
        import oracledb                                                                                                                  # 드라이버 상수는 실제 실행 때만 불러온다

        cursor.setinputsizes(**{key: oracledb.DB_TYPE_VECTOR for key in keys})

    # region [Python 설명] lambda 로 callback 넘기기
    # `_run()` 은 `render_combined=lambda log_parameters: ...` 로 이 메서드를 감싼 함수를 QueryLogger 에 넘긴다.
    # QueryLogger 는 combined 모드이고 INFO 로그가 켜져 있을 때만 호출하므로, 로그가 꺼져 있으면 렌더링 비용이 없다.
    # 렌더링이 실패하면 QueryLogger 가 WARNING 을 남기고 SQL 원문 + PARAMS 로 되돌린다(실행에는 영향 없음).
    # endregion
    def _render_combined_sql(self, sql: str, log_view: Any, log_parameters: Any, *, replay: bool = False) -> str:
        """로그용 값(``log_parameters``)을 결합한 SQL 앞에 재실행 불가 안내 주석을 붙여 반환한다(로그 전용)."""
        if self.max_string_size == "EXTENDED":
            rendered = render_oracle_sql(sql, log_parameters, 32767)
        else:
            rendered = render_oracle_sql(sql, log_parameters)
        replay = replay or self.query_logger.log_mode == QueryLogger.REPLAY_MODE                                                         # 파일 replay도 전체 벡터를 사용
        notes = combined_log_notes(self.query_logger, log_view, replay=replay)
        return "\n".join([*notes, rendered]) if notes else rendered

    def _run(self, statement_id: str, parameters: Any, *, commit: bool) -> tuple[list[dict] | None, int, dict]:
        """SQL 한 건을 실행하고 ``(행 list 또는 None, rowcount, 시간 측정값)`` 을 반환한다.

        결과 컬럼(``cursor.description``)이 있으면 모든 행을 연결 반환 전에 읽는다.
        """
        sql = self._query(statement_id)
        bind = _bind_parameters(parameters)
        vector_keys = self._prepare_vector_binds(bind)
        timings: dict[str, float] = {}
        started = perf_counter()
        with self._connection(commit=commit) as connection:
            connected = perf_counter()
            timings["connect_ms"] = (connected - started) * 1000
            log_view = _log_bind_view(bind)                                                                                              # 로그 전용 사본(array → list). 실행에는 bind 를 그대로 쓴다
            self.query_logger.log_query(
                statement_id, sql, log_view,
                render_combined=lambda log_parameters: self._render_combined_sql(sql, log_view, log_parameters),
                render_replay=lambda log_parameters: self._render_combined_sql(sql, log_view, log_parameters, replay=True),
            )
            fetch_started = perf_counter()
            timings["sql_log_ms"] = (fetch_started - connected) * 1000
            with connection.cursor() as cursor:
                try:
                    self._set_vector_input_sizes(cursor, vector_keys)
                    cursor.execute(sql, bind, fetch_lobs=False)
                    rows = None
                    if cursor.description:
                        keys = self._row_keys(cursor.description)
                        rows = [dict(zip(keys, values)) for values in cursor.fetchall()]
                    row_count = cursor.rowcount
                except Exception as exc:
                    self._log_error("SQL", statement_id, exc)
                    raise
            timings["query_fetch_ms"] = (perf_counter() - fetch_started) * 1000
        timings["started"] = started
        return rows, row_count, timings

    def select_list(self, statement_id: str, parameters: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """SELECT를 실행하고 모든 행을 dict 목록으로 반환한다(결과가 없으면 빈 list).

        Example:
            .. code-block:: python

                rows = session.select_list("card.select_by_company", {"company_id": 10})
                # [{"cardId": 1, "cardName": "..."}, ...]
        """
        rows, _, timings = self._run(statement_id, parameters, commit=False)
        rows = rows or []
        self.query_logger.log_result_data(statement_id, rows)
        self.query_logger.log_summary(
            "RESULT", statement_id, rows=len(rows),
            connect_ms=timings["connect_ms"], sql_log_ms=timings["sql_log_ms"],
            query_fetch_ms=timings["query_fetch_ms"], total_ms=(perf_counter() - timings["started"]) * 1000,
        )
        return rows

    def select_one(self, statement_id: str, parameters: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
        """첫 행 또는 ``None`` 을 반환한다. ``FETCH FIRST 1 ROWS ONLY`` 를 자동으로 붙이지 않는다."""
        rows = self.select_list(statement_id, parameters)
        return rows[0] if rows else None

    def execute(self, statement_id: str, parameters: Mapping[str, Any] | None = None) -> Any:
        """INSERT / UPDATE / DELETE / MERGE / PL/SQL 블록 등을 실행한다.

        Returns:
            결과 컬럼이 없으면 영향받은 행 수(``cursor.rowcount``), 결과 컬럼이 있으면 ``list[dict]``.

        Note:
            트랜잭션 밖에서는 호출 단위로 commit한다. Oracle의 DDL(CREATE/ALTER/DROP)은
            트랜잭션 안에서도 앞선 작업까지 암묵적으로 commit하므로 ``transaction()`` 에 섞지 않는다.

        Example:
            .. code-block:: python

                count = session.execute("card.update_name", {"card_id": 1, "card_name": "B"})

        Raises:
            RuntimeError: ``read_only=True`` 이거나, ``require_transaction=True`` 인데 트랜잭션 밖인 경우(DB 접속 전).
        """
        self._reject_write("execute()")
        rows, row_count, timings = self._run(statement_id, parameters, commit=True)
        result = rows if rows is not None else row_count
        self.query_logger.log_result_data(statement_id, result)
        self.query_logger.log_summary("DONE", statement_id, rows=row_count,
                                      elapsed_ms=(perf_counter() - timings["started"]) * 1000)
        return result

    def execute_many(self, statement_id: str, parameters_list: Sequence[Mapping[str, Any]]) -> int:
        """같은 변경 SQL을 여러 파라미터에 ``cursor.executemany()`` (Oracle array DML)로 실행한다.

        한 번의 왕복으로 전체를 보내며, 트랜잭션 밖이면 전체를 한 번에 commit한다(실패 시 전체 rollback).

        Returns:
            빈 목록이면 실행하지 않고 0, 그 외에는 영향받은 전체 행 수(``cursor.rowcount``).

        Example:
            .. code-block:: python

                session.execute_many("card.insert_card", [
                    {"card_id": 1, "card_name": "A"},
                    {"card_id": 2, "card_name": "B"},
                ])

        Raises:
            RuntimeError: ``read_only=True`` 이거나, ``require_transaction=True`` 인데 트랜잭션 밖인 경우(DB 접속 전).
        """
        self._reject_write("execute_many()")
        sql = self._query(statement_id)
        if not parameters_list:
            return 0
        bind_list = [_bind_parameters(parameters) for parameters in parameters_list]
        vector_keys = sorted({key for bind in bind_list for key in self._prepare_vector_binds(bind)})
        started = perf_counter()
        with self._connection(commit=True) as connection:
            self.query_logger.log_batch_query(statement_id, sql, [_log_bind_view(bind) for bind in bind_list])
            with connection.cursor() as cursor:
                try:
                    self._set_vector_input_sizes(cursor, vector_keys)
                    cursor.executemany(sql, bind_list)
                    row_count = cursor.rowcount
                except Exception as exc:
                    self._log_error("BATCH SQL", statement_id, exc)
                    raise
        self.query_logger.log_summary("BATCH DONE", statement_id, rows=len(bind_list), affected=row_count,
                                      elapsed_ms=(perf_counter() - started) * 1000)
        return row_count

    #=========================================================
    # 트랜잭션
    #=========================================================
    @contextmanager
    def transaction(self) -> Iterator[Self]:
        """연결 하나를 빌려 블록 안의 모든 호출이 공유하고, 정상 종료 시 commit, 예외 시 rollback한다.

        Example:
            .. code-block:: python

                with session.transaction():
                    session.execute("card.insert_card", {...})
                    session.execute("card.insert_benefit", {...})

        Raises:
            RuntimeError: 현재 thread 에서 이미 트랜잭션이 진행 중인 경우(중첩·SAVEPOINT 미지원),
                ``read_only=True`` 세션인 경우(DB 접속 전).

        Note:
            블록 안에서 예외를 직접 처리해 삼키면 정상 종료로 보고 commit한다.
            commit이 실패하면 rollback을 시도한 뒤 commit 예외를, rollback이 실패해도 원래 예외를 전파한다.
            트랜잭션 연결은 thread 별로 보관하므로 다른 thread 는 이 트랜잭션 연결을 쓰지 않고 자기 연결을 빌린다.
        """
        self._reject_write("transaction()")
        if self._active_connection is not None:
            raise RuntimeError("이미 Transaction이 실행 중입니다.")
        with self._acquire() as connection:
            self._active_connection = connection
            with self._pool_lock:
                self._open_transactions += 1
            self.query_logger.log_transaction("BEGIN")
            try:
                try:
                    yield self
                except BaseException:
                    self._rollback(connection)
                    raise
                try:
                    connection.commit()
                except BaseException as exc:
                    self.query_logger.log_transaction_failure("COMMIT", exc)
                    self._rollback(connection)
                    raise
                self.query_logger.log_transaction("COMMIT")
            finally:
                self._active_connection = None
                with self._pool_lock:
                    self._open_transactions -= 1

    def _rollback(self, connection) -> None:
        """rollback을 시도한다. rollback 예외는 로그만 남기고 원래 예외를 보존한다."""
        try:
            connection.rollback()
        except Exception:
            self.query_logger.log_rollback_failure()
        else:
            self.query_logger.log_transaction("ROLLBACK")

# endregion
