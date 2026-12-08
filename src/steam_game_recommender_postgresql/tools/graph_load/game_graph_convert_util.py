"""PostgreSQL 행을 Neo4j 속성 값으로 변환하고 원천과 저장된 노드를 비교하는 상태 없는 함수 모음입니다."""

from __future__ import annotations                                                                             # 타입 힌트 지연 평가

import json                                                                                                    # JSON 컬럼 검증과 직렬화
import math                                                                                                    # 유한한 실수인지 확인
from collections.abc import Iterable, Iterator, Mapping, Sequence                                              # 입력·반환 컬렉션 형식
from datetime import datetime, timezone                                                                        # 시각 컬럼의 UTC 변환
from typing import Any                                                                                         # 컬럼마다 다른 값 형식

from .game_graph_model import (                                                                                # 컬럼 종류, 분류 상태, 예외, 노드 정의
    BOOLEAN, FLOAT, INTEGER, JSON, LABEL_COMMON, STATUS_INSERT, STATUS_UNCHANGED, STATUS_UPDATE, STRING,
    TIMESTAMP, VECTOR, GameGraphLoadError, GameGraphNodeSpec,
)

INT64_MIN = -(2**63)                                                                                           # Neo4j INTEGER 최솟값
INT64_MAX = 2**63 - 1                                                                                          # Neo4j INTEGER 최댓값


# ==============================================================
# PostgreSQL 값 하나를 Neo4j 속성 값으로 변환
# 입력: 컬럼 이름, 종류, PostgreSQL 값, 임베딩 차원 / 반환: 변환값 (NULL 이면 None = 속성 없음)
# region 종류별 변환 규칙
# STRING: 문자열 그대로 (빈 문자열은 Oracle 버전과 같게 NULL 로 보아 None)
# INTEGER: 64비트 범위 확인 후 int, FLOAT: 유한한 float
# BOOLEAN: bool, JSON: 파싱 검증 후 공백 없는 JSON 문자열 (맵은 Neo4j 속성에 저장할 수 없음)
# TIMESTAMP: UTC 기준 tz 포함 datetime (조회 SQL 이 SYS_EXTRACT_UTC 로 UTC 값을 준다)
# VECTOR: float 목록 (FLOAT32 값을 64비트 실수로 바꿔도 값은 그대로), 차원과 유한성 확인
# endregion
# ==============================================================
def convert_value(column: str, kind: str, value: Any, dimension: int) -> Any:

    if value is None:                                                                                          # NULL 은 Neo4j 에서 속성 없음
        return None

    if kind == STRING:                                                                                         # varchar, text
        text = str(value)                                                                                      # psycopg 는 text 를 str 로 반환
        return text if text != "" else None                                                                    # 빈 문자열은 NULL 과 같게 취급

    if kind == INTEGER:                                                                                        # smallint, integer, bigint

        if isinstance(value, bool) or int(value) != value:                                                     # 불리언 혼입, 소수부가 있는 값 거부
            raise GameGraphLoadError(f"{column}: 정수가 아닌 값 {value!r}")
        number = int(value)                                                                                    # Decimal, float 로 와도 정수로 변환

        if not INT64_MIN <= number <= INT64_MAX:                                                               # Neo4j INTEGER 범위 초과 거부
            raise GameGraphLoadError(f"{column}: 64비트 정수 범위를 넘는 값 {number}")
        return number                                                                                          # 검증을 통과한 int

    if kind == FLOAT:                                                                                          # numeric(p,s)
        number = float(value)                                                                                  # Decimal, int 로 와도 float 로 변환

        if not math.isfinite(number):                                                                          # NaN, 무한대 거부
            raise GameGraphLoadError(f"{column}: 유한하지 않은 실수 {value!r}")
        return number                                                                                          # 검증을 통과한 float

    if kind == BOOLEAN:                                                                                        # BOOLEAN

        if not isinstance(value, (bool, int)) or value not in (0, 1):                                          # 0/1/True/False 만 허용
            raise GameGraphLoadError(f"{column}: 불리언이 아닌 값 {value!r}")
        return bool(value)                                                                                     # 0/1 을 False/True 로

    if kind == JSON:                                                                                           # JSON_SERIALIZE 결과 문자열 (또는 파싱된 객체)
        parsed = json.loads(value) if isinstance(value, (str, bytes)) else value                               # 문자열이면 파싱해 형식을 검증
        return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))                                   # 한글 유지, 공백 없는 JSON 문자열

    if kind == TIMESTAMP:                                                                                      # TIMESTAMP WITH TIME ZONE

        if not isinstance(value, datetime):
            raise GameGraphLoadError(f"{column}: 시각이 아닌 값 {value!r}")

        if value.tzinfo is None:                                                                               # SYS_EXTRACT_UTC 결과는 tz 없는 UTC 값
            return value.replace(tzinfo=timezone.utc)                                                          # UTC tz 를 명시해 ZONED DATETIME 으로 저장
        return value.astimezone(timezone.utc)                                                                  # tz 가 있으면 UTC 로 환산

    if kind == VECTOR:                                                                                         # vector(1536)
        vector = [float(item) for item in value]                                                               # pgvector float32 배열의 각 값을 float 로 (값 변화 없음)

        if len(vector) != dimension:                                                                           # 설정된 차원과 다르면 거부
            raise GameGraphLoadError(f"{column}: 임베딩 차원 {len(vector)} (기대 {dimension})")

        if not all(math.isfinite(item) for item in vector):                                                    # NaN, 무한대 거부
            raise GameGraphLoadError(f"{column}: 임베딩에 유한하지 않은 값이 있습니다.")
        return vector                                                                                          # float 목록

    raise GameGraphLoadError(f"{column}: 알 수 없는 종류 {kind}")                                                    # 정의에 없는 종류는 설정 오류


# ==============================================================
# PostgreSQL 행 하나를 컬럼 전체의 변환값 dict 로 변환
# 입력: 노드 정의, PostgreSQL 행 (대문자 컬럼 key), 임베딩 차원
# 반환: {컬럼: 변환값 또는 None} - 정의된 컬럼을 모두 포함
# ==============================================================
def convert_row(spec: GameGraphNodeSpec, row: Mapping[str, Any], dimension: int) -> dict[str, Any]:
    missing = [name for name, _ in spec.columns if name not in row]                                            # 조회 SQL 에 빠진 컬럼 확인

    if missing:
        raise GameGraphLoadError(f"{spec.table}: 조회 결과에 없는 컬럼 {missing}")
    converted = {name: convert_value(name, kind, row[name], dimension) for name, kind in spec.columns}         # 컬럼별 변환

    for key in spec.keys:                                                                                      # PK 는 NULL 일 수 없다

        if converted[key] is None:
            raise GameGraphLoadError(f"{spec.table}: PK 컬럼 {key} 값이 비어 있습니다.")
    return converted                                                                                           # 모든 컬럼을 포함한 변환 dict


# ==============================================================
# 변환된 행에서 PK 값 튜플을 만든다 (같은 노드를 찾는 식별자)
# ==============================================================
def key_of(spec: GameGraphNodeSpec, values: Mapping[str, Any]) -> tuple[Any, ...]:
    return tuple(values[key] for key in spec.keys)                                                             # 예: ("20261120_000001", "20261120_000123")


# ==============================================================
# PK 값만 담은 Cypher 행 파라미터를 만든다
# 반환 예: {"GAME_ID": "20261120_000001", "GAME_REVIEW_ID": "20261120_000123"}
# ==============================================================
def key_params(spec: GameGraphNodeSpec, values: Mapping[str, Any]) -> dict[str, Any]:
    return {key: values[key] for key in spec.keys}                                                             # 키 이름은 원천 PK 컬럼 이름 그대로


# ==============================================================
# Neo4j 드라이버가 돌려준 속성 값을 파이썬 기본 타입으로 바꾼다
# neo4j.time.DateTime 은 to_native() 로 datetime 이 되고 나머지는 그대로 둔다.
# ==============================================================
def normalize_stored(value: Any) -> Any:

    if hasattr(value, "to_native"):                                                                            # neo4j.time.DateTime 등 드라이버 시간 타입
        return value.to_native()                                                                               # 파이썬 datetime
    return value                                                                                               # 그 밖의 타입은 그대로


# ==============================================================
# 원천 값과 저장된 값이 같은지 타입까지 비교
# 불리언과 정수(True == 1)처럼 값은 같지만 타입이 다른 경우는 다른 값으로 본다.
# ==============================================================
def values_equal(expected: Any, stored: Any) -> bool:
    return type(expected) is type(stored) and expected == stored                                               # 같은 타입이고 값이 같을 때만 동일


# ==============================================================
# 원천 변환값과 Neo4j 에 저장된 노드를 비교해 쓰기 계획을 만든다
# 입력: 노드 정의, 원천 변환값, 저장된 속성 (없으면 None), 저장된 라벨 목록
# 반환: (INSERT | UPDATE | UNCHANGED, 쓸 속성 dict)
# region 상세 규칙
# 노드가 없으면 INSERT: PK 를 제외한 비NULL 속성을 모두 쓴다.
# 노드가 있으면 PK 를 제외한 컬럼을 비교해 다른 컬럼만 쓴다. 원천이 NULL 인데 저장값이 있으면 None 을 담아
# Cypher 의 SET += 가 그 속성을 제거하게 한다. 공통 라벨 SG_NODE 가 없으면 UPDATE 로 보고 라벨을 붙인다.
# 원천에 없는 속성이 노드에 더 있어도 지우지 않는다 (검증 단계에서 별도로 보고).
# endregion
# ==============================================================
def classify_node(
    spec: GameGraphNodeSpec,
    expected: Mapping[str, Any],
    stored: Mapping[str, Any] | None,
    stored_labels: Iterable[str] = (),
) -> tuple[str, dict[str, Any]]:

    if stored is None:                                                                                         # Neo4j 에 노드가 없음
        return STATUS_INSERT, {
            name: expected[name] for name in spec.value_columns
            if expected[name] is not None                                                                      # NULL 컬럼은 속성을 만들지 않음
        }

    changes: dict[str, Any] = {}                                                                               # 값이 다른 컬럼만 모은다

    for name in spec.value_columns:                                                                            # PK 를 제외한 컬럼 전체
        stored_value = normalize_stored(stored.get(name))                                                      # 저장된 값 (없으면 None)

        if not values_equal(expected[name], stored_value):                                                     # 타입 또는 값이 다르면
            changes[name] = expected[name]                                                                     # 원천 값으로 갱신 (None 이면 속성 제거)

    if changes or LABEL_COMMON not in set(stored_labels):                                                      # 값이 다르거나 공통 라벨이 빠진 경우
        return STATUS_UPDATE, changes                                                                          # 라벨만 빠진 경우 changes 는 빈 dict
    return STATUS_UNCHANGED, {}                                                                                # 쓸 것이 없음


# ==============================================================
# 변환된 행에서 값이 있는 (NULL 이 아닌) 속성 수를 센다
# Neo4j 에 저장될 속성 개수의 기대값 계산에 쓴다.
# ==============================================================
def count_properties(expected: Mapping[str, Any]) -> int:
    return sum(1 for value in expected.values() if value is not None)                                          # NULL 은 속성이 없으므로 제외


# ==============================================================
# 목록을 일정 크기로 나눈 배치를 차례로 반환
# ==============================================================
def split_batches(items: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:

    if size < 1:                                                                                               # 0 이하면 range 의 간격으로 쓸 수 없음
        raise ValueError("배치 크기는 1 이상이어야 합니다.")

    for start in range(0, len(items), size):                                                                   # 0, size, 2*size ... 위치에서 시작
        yield items[start:start + size]                                                                        # 한 배치 (마지막은 더 짧을 수 있음)


# ==============================================================
# 원천 행들의 PK 가 중복되는지 검사해 중복 PK 목록을 반환
# ==============================================================
def find_duplicate_keys(spec: GameGraphNodeSpec, rows: Sequence[Mapping[str, Any]]) -> list[tuple[Any, ...]]:
    seen: set[tuple[Any, ...]] = set()                                                                         # 지금까지 본 PK (지역)
    duplicates: list[tuple[Any, ...]] = []                                                                     # 두 번 이상 나온 PK

    for row in rows:
        key = tuple(row[name] for name in spec.keys)                                                           # 원본 행의 PK 값 튜플

        if key in seen:                                                                                        # 앞에서 이미 나온 PK
            duplicates.append(key)
        seen.add(key)                                                                                          # 본 PK 로 기록
    return duplicates                                                                                          # 비어 있으면 중복 없음
