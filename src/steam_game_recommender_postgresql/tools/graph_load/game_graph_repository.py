"""Neo4j SG_ 스팀 그래프를 Cypher Mapper로 조회·적재·삭제하는 Repository입니다."""

from __future__ import annotations                                                                                           # 타입 힌트 지연 평가

import re                                                                                                                    # Cypher 정적 검사 정규식
from collections.abc import Mapping, Sequence                                                                                # 읽기용 파라미터·행 형식
from pathlib import Path                                                                                                     # Mapper 폴더 경로
from time import perf_counter                                                                                                # 쿼리 실행 시간 측정
from typing import Any                                                                                                       # 드라이버 객체와 속성 값

from neo4j import READ_ACCESS, WRITE_ACCESS                                                                                  # 세션 접근 모드

from common.neo4j_db_session import Neo4jDbSession, log_cypher_replay, log_cypher_result                  # Mapper 등록과 Cypher 로그

from .game_graph_config import MAPPER_ROOT                                                                                   # .cypher 파일 폴더
from .game_graph_convert_util import classify_node                                                                           # 되읽은 노드 검증
from .game_graph_model import (                                                                                              # 대상 정의, 접두어, 상태, 예외
    NODE_SPECS, PREFIX, RELATIONSHIP_SPECS, STATUS_UNCHANGED, GameGraphLoadError, GameGraphNodeSpec,
    GameGraphRelationshipSpec,
)

NAMESPACE = "game_graph_repository"                                                                                          # Cypher Mapper 파일 이름 (호출 ID 의 앞부분)

_COMMENT = re.compile(r"//[^\n]*")                                                                                           # 줄 주석
_STRING = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")                                                              # 문자열 리터럴
_REQUIRE_TUPLE = re.compile(r"REQUIRE\s*\([^)]*\)")                                                                          # 제약의 속성 목록 (노드 패턴이 아님)
_NODE_PATTERN = re.compile(r"(?<![A-Za-z0-9_])\(\s*([A-Za-z_][A-Za-z0-9_]*)?\s*((?::\s*[A-Za-z_][A-Za-z0-9_]*)*)\s*([){])")  # (변수:라벨...) 노드 패턴. 그룹 1 변수, 그룹 2 라벨들
_RELATIONSHIP_PATTERN = re.compile(r"\[\s*[A-Za-z_]?[A-Za-z0-9_]*\s*(?::\s*([A-Za-z0-9_|\s]+?))?\s*[\]{]")                   # [변수:TYPE|TYPE] 관계 패턴. 그룹 1 Type
_SET_LABEL = re.compile(r"\bSET\s+[A-Za-z_][A-Za-z0-9_]*\s*:\s*([A-Za-z_][A-Za-z0-9_]*)")                                    # SET n:LABEL 의 라벨
_CONSTRAINT_NAME = re.compile(r"\bCONSTRAINT\s+([A-Za-z_][A-Za-z0-9_]*)")                                                    # 제약 이름
_ALWAYS_FORBIDDEN = re.compile(r"\b(DETACH|DROP|REMOVE|CALL|FOREACH|LOAD|APOC)\b", re.IGNORECASE)                            # 쓰기 문장 금지 키워드
_DELETE = re.compile(r"\bDELETE\b", re.IGNORECASE)                                                                           # 삭제 문장에서만 허용


# ==============================================================
# 쓰기·삭제 Cypher 한 문장이 스팀 SG_ 영역만 대상으로 하는지 정적으로 검사
# 입력: 문장 ID, Cypher 문자열, DELETE 허용 여부 / 반환: 없음 (위반 시 GameGraphLoadError)
# region 검사 규칙
# 주석과 문자열 리터럴을 지운 뒤 다음을 확인한다.
# 1. DETACH, DROP, REMOVE, CALL, FOREACH, LOAD, APOC 는 어떤 쓰기 문장에도 없어야 한다. DELETE 는 허용한 문장만 쓴다.
# 2. 모든 노드 패턴은 라벨이 있고 라벨은 SG_ 로 시작한다 (라벨 없는 패턴은 모든 노드를 대상으로 하므로 금지).
#    단 (A) 처럼 같은 문장에서 이미 라벨과 함께 정의한 변수를 다시 쓰는 패턴은 허용한다.
# 3. 모든 관계 패턴은 SG_ 로 시작하는 Type 을 명시한다. SET n:LABEL 의 라벨과 제약조건 이름도 SG_ 로 시작한다.
# 4. 라벨, 관계 Type, 제약 이름 중 하나도 찾지 못하면 대상을 알 수 없으므로 거부한다.
# endregion
# ==============================================================
def check_cypher_scope(statement_id: str, query: str, *, allow_delete: bool = False) -> None:

  # ---------- 1. 금지 키워드 ----------
    text = _STRING.sub("''", _COMMENT.sub("", query))                                                                        # 주석, 문자열 리터럴 제거 (지역)
    problems: list[str] = []                                                                                                 # 발견한 위반 사항 모음

    forbidden = _ALWAYS_FORBIDDEN.findall(text)                                                                              # 금지 키워드

    if forbidden:
        problems.append(f"금지 키워드 {sorted({word.upper() for word in forbidden})}")

    if _DELETE.search(text) and not allow_delete:                                                                            # 삭제 문장으로 지정되지 않은 곳의 DELETE
        problems.append("삭제 문장이 아닌데 DELETE 가 있습니다")

  # ---------- 2. 노드 패턴의 라벨 ----------
    scoped = _REQUIRE_TUPLE.sub("REQUIRE X", text)                                                                           # 제약 속성 목록은 노드 패턴 검사에서 제외
    found = 0                                                                                                                # 확인한 SG_ 대상 수
    matches = list(_NODE_PATTERN.finditer(scoped))                                                                           # 노드 패턴 전체
    bound = {m.group(1) for m in matches if m.group(1) and m.group(2).strip()}                                               # 라벨과 함께 먼저 정의된 변수 이름

    for match in matches:                                                                                                    # 노드 패턴마다 라벨 검사
        labels = [label.strip() for label in match.group(2).split(":") if label.strip()]                                     # ":A:B" -> ["A", "B"]

        if not labels and not (match.group(1) and match.group(1) in bound):                                                  # 이미 라벨로 정의한 변수를 다시 쓰는 경우만 허용
            problems.append("라벨 없는 노드 패턴")

        for label in labels:
            found += 1                                                                                                       # 확인한 대상 수

            if not label.startswith(PREFIX):
                problems.append(f"SG_ 가 아닌 라벨 {label}")

  # ---------- 3. 관계 Type, SET 라벨, 제약 이름 ----------

    for match in _RELATIONSHIP_PATTERN.finditer(scoped):                                                                     # 관계 패턴마다 Type 검사
        types = [item.strip() for item in (match.group(1) or "").split("|") if item.strip()]                                 # "A|B" -> 두 Type, 없으면 빈 목록

        if not types:
            problems.append("Type 없는 관계 패턴")

        for rel_type in types:
            found += 1

            if not rel_type.startswith(PREFIX):
                problems.append(f"SG_ 가 아닌 관계 Type {rel_type}")

    for label in _SET_LABEL.findall(scoped) + _CONSTRAINT_NAME.findall(scoped):                                              # SET n:LABEL, 제약 이름
        found += 1

        if not label.startswith(PREFIX):
            problems.append(f"SG_ 가 아닌 이름 {label}")

  # ---------- 4. 판정 ----------

    if found == 0:
        problems.append("SG_ 대상(라벨·관계 Type·제약 이름)을 찾을 수 없습니다")

    if problems:                                                                                                             # 위반을 모두 모아 한 번에 알림
        raise GameGraphLoadError(f"{statement_id}: SG_ 범위 검사 실패 - " + "; ".join(problems))


# ==============================================================
# Neo4j SG_ 그래프 Repository
# Mapper 등록, replay 로그 함수, 드라이버 생성은 Common 을 쓰고 쿼리는 드라이버 세션으로 직접 실행한다.
# 읽기는 READ_ACCESS + execute_read, 쓰기는 WRITE_ACCESS + execute_write 를 사용한다.
# region 상세 설명
# READ_ACCESS 는 서버 권한이 아니라 클라이언트 세션 모드다. 서버 사용자는 쓰기 권한을 가지므로 이것을
# 서버의 쓰기 차단으로 간주하지 않는다. 쓰기·삭제 문장은 시작할 때 check_cypher_scope 로 SG_ 범위만 쓰는지 검사한다.
# 드라이버와 세션 수명은 만든 쪽(Controller)이 관리하고 이 클래스는 닫지 않는다.
# endregion
# ==============================================================
class GameGraphRepository:
    """SG_ 노드·관계의 조회, 배치 쓰기(같은 트랜잭션에서 되읽어 검증), SG_ 영역 삭제를 맡는다."""

  # ==============================================================
  # 멤버 변수 (값은 __init__ 에서 할당)
  # ==============================================================
    driver: Any                                                                                                              # Common create_neo4j_driver() 가 만든 Neo4j 드라이버
    database: str | None                                                                                                     # 대상 데이터베이스 이름 (None 이면 서버 기본 DB)
    mapper_session: Neo4jDbSession                                                                                           # .cypher Mapper 등록과 replay 로그용 Common 세션 (쿼리 실행에는 쓰지 않음)

  # ==============================================================
  # 드라이버를 받아 Mapper 를 등록하고 쓰기·삭제 문장의 SG_ 범위를 검사
  # ==============================================================
    def __init__(self, driver: Any, database: str | None, mapper_root: Path = MAPPER_ROOT) -> None:

        self.driver = driver                                                                                                 # 주입된 드라이버 (닫지 않는다)
        self.database = database                                                                                             # 대상 DB 이름
        self.mapper_session = Neo4jDbSession(mapper_root=mapper_root, cypher_log_mode="none")                                # 드라이버 없이 Mapper 만 등록

        for spec in NODE_SPECS:                                                                                              # 노드 정의마다 쓰기·읽기 문장 확인
            check_cypher_scope(
                f"{NAMESPACE}.create_{spec.name}_constraint",                                                                # 오류 메시지에 쓸 문장 ID
                self._query(f"create_{spec.name}_constraint")                                                                # 검사할 Cypher
            )
            check_cypher_scope(f"{NAMESPACE}.merge_{spec.name}", self._query(f"merge_{spec.name}"))
            self._query(f"select_{spec.name}_nodes")                                                                         # 읽기 문장도 등록돼 있어야 한다
            self._query(f"select_{spec.name}_keys")

        for rel_spec in RELATIONSHIP_SPECS:                                                                                  # 관계 정의마다 쓰기·읽기 문장 확인
            check_cypher_scope(f"{NAMESPACE}.merge_{rel_spec.name}", self._query(f"merge_{rel_spec.name}"))
            self._query(f"select_{rel_spec.name}")

        for name in ("delete_sg_relationships", "delete_sg_nodes"):                                                          # 삭제 문장은 DELETE 만 허용
            check_cypher_scope(f"{NAMESPACE}.{name}", self._query(name), allow_delete=True)

  # ==============================================================
  # 문장 이름으로 등록된 Cypher 문자열을 찾는다 (없으면 LookupError)
  # ==============================================================
    def _query(self, name: str) -> str:
        statement_id = f"{NAMESPACE}.{name}"                                                                                 # 예: game_graph_repository.merge_game

        if statement_id not in self.mapper_session.mappers:
            raise LookupError(f"Cypher 문장을 찾을 수 없습니다: {statement_id}")
        return self.mapper_session.mappers[statement_id]                                                                     # 파일에서 읽은 Cypher 원문

  # ==============================================================
  # 쓰기·읽기 트랜잭션 안에서 Cypher 를 실행하고 replay 로그를 남긴다
  # 입력: 트랜잭션, 문장 이름, 파라미터 / 반환: (레코드 dict 목록, ResultSummary)
  # ==============================================================
    def _run(self, tx: Any, name: str, parameters: Mapping[str, Any] | None = None) -> tuple[list[dict[str, Any]], Any]:

        statement_id = f"{NAMESPACE}.{name}"                                                                                 # 로그에 남길 문장 ID
        query = self._query(name)                                                                                            # Mapper 의 Cypher 문자열
        bound = dict(parameters or {})                                                                                       # 호출자 dict 를 바꾸지 않도록 복사
        log_cypher_replay(self.mapper_session.query_logger, statement_id, query, bound)                                      # 전체 파라미터 replay 파일 로그
        started = perf_counter()                                                                                             # 실행 시간 측정 시작
        result = tx.run(query, bound)                                                                                        # 실제 실행은 원본 Cypher + 원본 파라미터
        rows = [dict(record) for record in result]                                                                           # 결과 레코드를 모두 읽어 dict 로
        summary = result.consume()                                                                                           # 쓰기 통계(counters) 확보
        log_cypher_result(statement_id, len(rows), (perf_counter() - started) * 1000)                                        # 건수·시간 로그
        return rows, summary                                                                                                 # 조회 결과와 쓰기 통계

  # ==============================================================
  # 읽기 전용 세션에서 문장 하나를 실행해 레코드 dict 목록을 반환
  # ==============================================================
    def _read(self, name: str, parameters: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:

        with self.driver.session(database=self.database, default_access_mode=READ_ACCESS) as session:                        # with 를 벗어나면 세션 반납
            # lambda: 드라이버가 만든 트랜잭션(tx)을 받아 실행할 함수. [0] 은 (rows, summary) 중 rows
            return session.execute_read(lambda tx: self._run(tx, name, parameters)[0])                                       # 클라이언트 읽기 모드 트랜잭션

  # ---------- 접속·용량·스냅샷 조회 ----------

  # ==============================================================
  # 접속한 Neo4j 데이터베이스 이름을 반환
  # ==============================================================
    def select_database_name(self) -> str:
        return str(self._read("select_database_name")[0]["DATABASE_NAME"])                                                   # 결과 첫 행의 이름

  # ==============================================================
  # Neo4j 커널 에디션(소문자)을 반환. NODE KEY 제약은 enterprise 가 필요하다
  # ==============================================================
    def select_kernel_edition(self) -> str:
        return str(self._read("select_kernel_edition")[0]["EDITION"]).lower()                                                # 비교하기 쉽게 소문자

  # ==============================================================
  # 이미 있는 제약조건 이름 집합을 반환
  # ==============================================================
    def select_constraint_names(self) -> set[str]:
        return {row["NAME"] for row in self._read("select_constraints")}                                                     # 집합 컴프리헨션: 이름만 모음

  # ==============================================================
  # 데이터베이스 전체 노드 수와 관계 수를 반환
  # ==============================================================
    def select_totals(self) -> dict[str, int]:
        row = self._read("select_totals")[0]                                                                                 # 한 행: NODE_TOTAL, RELATIONSHIP_TOTAL
        return {"nodes": int(row["NODE_TOTAL"]), "relationships": int(row["RELATIONSHIP_TOTAL"])}                            # 대문자 컬럼 -> 보고서 key

  # ==============================================================
  # 적재 전후 비교를 위한 라벨별·관계 Type별 건수 스냅샷을 반환
  # 반환 예: {"totals": {...}, "label_counts": {"SG_GAME": 200, ...}, "relationship_type_counts": {...}}
  # ==============================================================
    def select_snapshot(self) -> dict[str, Any]:
        return {
            "totals": self.select_totals(),                                                                                  # 전체 노드·관계 수
            "label_counts": {row["LABEL"]: int(row["NODE_COUNT"]) for row in self._read("select_label_counts")},             # {라벨: 노드 수}
            "relationship_type_counts": {                                                                                    # {관계 Type: 관계 수}
                row["RELATIONSHIP_TYPE"]: int(row["RELATIONSHIP_COUNT"])
                for row in self._read("select_relationship_type_counts")
            },
        }

  # ==============================================================
  # SG_ 그래프의 속성·임베딩·라벨·관계 정합성 통계를 반환
  # ==============================================================
    def select_sg_stats(self) -> dict[str, Any]:
        properties = self._read("select_sg_property_count")[0]                                                               # SG_NODE 수와 속성 값 총수
        embeddings = self._read("select_sg_embedding_stats")[0]                                                              # 임베딩 수와 차원 범위
        return {
            "node_count": int(properties["NODE_COUNT"]),
            "property_count": int(properties["PROPERTY_COUNT"] or 0),                                                        # 노드가 없으면 sum 이 None
            "embedding_count": int(embeddings["EMBEDDING_COUNT"]),                                                           # 임베딩이 있는 노드 수
            "min_dimension": embeddings["MIN_DIMENSION"],                                                                    # 임베딩이 없으면 None
            "max_dimension": embeddings["MAX_DIMENSION"],
            "label_issues": int(self._read("select_sg_label_issues")[0]["ISSUE_COUNT"]),                                     # 라벨 구성이 잘못된 노드 수
            "unmarked_nodes": int(self._read("select_sg_unmarked_nodes")[0]["ISSUE_COUNT"]),                                 # SG_NODE 가 빠진 노드 수
            "external_relationships": int(self._read("select_sg_external_relationships")[0]["RELATIONSHIP_COUNT"]),          # SG_ 밖과 이어진 관계 수
            "orphans": {row["RELATIONSHIP_TYPE"]: int(row["ORPHAN_COUNT"]) for row in self._read("select_sg_orphans")},      # 부모 없는 자식 수
        }

  # ---------- 노드·관계 조회 ----------

  # ==============================================================
  # Neo4j 에 있는 SG_ 노드의 PK 튜플 집합을 반환 (원천에 없는 노드 확인용)
  # ==============================================================
    def select_node_keys(self, spec: GameGraphNodeSpec) -> set[tuple[Any, ...]]:
        rows = self._read(f"select_{spec.name}_keys")                                                                        # [{PK 컬럼: 값}, ...]
        return {tuple(row[key] for key in spec.keys) for row in rows}                                                        # 행마다 PK 튜플 하나

  # ==============================================================
  # 트랜잭션 안에서 PK 로 노드를 찾아 {PK 튜플: (속성 dict, 라벨 목록)} 을 반환
  # ==============================================================
    def _stored_nodes(
        self,
        tx: Any,                                                                                                             # 실행 중인 트랜잭션
        spec: GameGraphNodeSpec,                                                                                             # 노드 정의
        key_rows: Sequence[Mapping[str, Any]]                                                                                # 찾을 PK 목록
    ) -> dict[tuple[Any, ...], tuple[dict[str, Any], list[str]]]:

        rows, _ = self._run(tx, f"select_{spec.name}_nodes", {"ROWS": list(key_rows)})                                       # PK 목록으로 한 번에 조회
        stored: dict[tuple[Any, ...], tuple[dict[str, Any], list[str]]] = {}                                                 # PK 튜플 -> (속성, 라벨)

        for row in rows:                                                                                                     # 찾은 노드만 결과에 있음
            properties = dict(row["PROPS"])                                                                                  # Neo4j 속성 맵
            stored[tuple(properties[key] for key in spec.keys)] = (properties, list(row["LABELS"]))                          # 원천과 같은 PK 튜플을 key 로
        return stored

  # ==============================================================
  # PK 목록에 해당하는 저장된 노드를 읽기 전용으로 조회
  # 입력: 노드 정의, [{PK 컬럼: 값}, ...] / 반환: {PK 튜플: (속성 dict, 라벨 목록)}
  # ==============================================================
    def select_nodes_by_keys(
        self,
        spec: GameGraphNodeSpec,                                                                                             # 노드 정의
        key_rows: Sequence[Mapping[str, Any]]                                                                                # 찾을 PK 목록
    ) -> dict[tuple[Any, ...], tuple[dict[str, Any], list[str]]]:

        if not key_rows:                                                                                                     # 조회할 키가 없으면 DB 를 부르지 않는다
            return {}

        with self.driver.session(database=self.database, default_access_mode=READ_ACCESS) as session:
            return session.execute_read(lambda tx: self._stored_nodes(tx, spec, key_rows))                                   # 읽기 트랜잭션 안에서 조회 함수 실행

  # ==============================================================
  # 이미 있는 관계를 (자식 PK 값들..., 부모 PK 값) 튜플 집합으로 반환
  # ==============================================================
    def select_relationship_identities(self, rel_spec: GameGraphRelationshipSpec) -> set[tuple[Any, ...]]:
        rows = self._read(f"select_{rel_spec.name}")                                                                         # 자식 PK 컬럼과 PARENT_KEY
        return {tuple(row[key] for key in rel_spec.child_keys) + (row["PARENT_KEY"],) for row in rows}                       # 원천 식별자와 같은 모양

  # ---------- 쓰기 (execute_write) ----------

  # ==============================================================
  # 노드 PK 제약(NODE KEY)을 IF NOT EXISTS 로 만든다. 제약은 데이터 쓰기와 다른 트랜잭션이어야 한다
  # ==============================================================
    def create_constraint(self, spec: GameGraphNodeSpec) -> None:

        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as session:
            session.execute_write(lambda tx: self._run(tx, f"create_{spec.name}_constraint"))                                # 쓰기 트랜잭션에서 제약 생성 문장 실행

  # ==============================================================
  # 노드 한 배치를 MERGE 하고 같은 트랜잭션에서 되읽어 원천과 비교한다
  # 입력: 노드 정의, 쓸 행 [{PK..., "PROPS": {...}}], 행별 원천 변환값, 새로 만들 노드 수
  # 반환: 새로 만든 노드 수. 검증에 실패하면 예외로 트랜잭션이 커밋되지 않는다.
  # region 상세 검증
  # 1. MERGE 가 돌려준 노드 수가 입력 행 수와 같아야 한다.
  # 2. 서버가 보고한 nodes_created 가 INSERT 로 계획한 수와 같아야 한다 (중복 노드 생성 방지).
  # 3. 같은 트랜잭션에서 PK 로 다시 읽어 classify_node 가 UNCHANGED 여야 한다 (모든 속성·라벨 일치).
  # 하나라도 어긋나면 GameGraphLoadError 를 던져 execute_write 가 롤백한다.
  # endregion
  # ==============================================================
    def merge_nodes(
        self,
        spec: GameGraphNodeSpec,                                                                                             # 노드 정의
        rows: Sequence[Mapping[str, Any]],                                                                                   # 쓸 행: PK + PROPS
        expected_rows: Sequence[Mapping[str, Any]],                                                                          # 같은 순서의 원천 전체 값
        insert_count: int                                                                                                    # 새로 만들어져야 하는 노드 수
    ) -> int:

        # ==============================================================
        # 노드 MERGE 와 되읽기 검증을 한 트랜잭션에서 수행
        # 입력: 드라이버가 넘기는 트랜잭션 / 반환: 새로 만든 수 (예외면 롤백)
        # ==============================================================
        def work(tx: Any) -> int:                                                                                            # execute_write 가 호출하는 트랜잭션 함수
            records, summary = self._run(tx, f"merge_{spec.name}", {"ROWS": list(rows)})                                     # 노드 MERGE + 속성 SET
            returned = records[0]["NODE_COUNT"] if records else 0                                                            # MERGE 가 처리한 노드 수

            if returned != len(rows):                                                                                        # 처리 누락
                raise GameGraphLoadError(f"{spec.label}: MERGE 노드 수 {returned} != 입력 {len(rows)}")
            created = summary.counters.nodes_created                                                                         # 서버가 보고한 생성 노드 수

            if created != insert_count:                                                                                      # 계획과 다른 생성 (중복 노드 등)
                raise GameGraphLoadError(f"{spec.label}: 생성 노드 수 {created} != 계획 {insert_count}")
            key_rows = [{key: row[key] for key in spec.keys} for row in rows]                                                # 방금 쓴 노드의 PK 목록
            stored = self._stored_nodes(tx, spec, key_rows)                                                                  # 같은 트랜잭션에서 되읽기

            for expected in expected_rows:                                                                                   # 원천 값과 하나씩 비교
                key = tuple(expected[name] for name in spec.keys)                                                            # 이 행의 PK
                properties, labels = stored.get(key, (None, []))                                                             # 되읽은 노드 (없으면 None)
                status, changes = classify_node(spec, expected, properties, labels)                                          # 계획과 같은 비교 규칙

                if status != STATUS_UNCHANGED:                                                                               # 아직 차이가 있으면 롤백
                    raise GameGraphLoadError(f"{spec.label} {key}: 적재 후 값이 원천과 다릅니다 ({sorted(changes)})")
            return created                                                                                                   # 정상 반환하면 커밋

        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as session:
            return session.execute_write(work)                                                                               # 예외가 나면 롤백

  # ==============================================================
  # 관계 한 배치를 MERGE 한다. 입력 행 수만큼 새 관계가 만들어져야 하며 아니면 롤백한다
  # 입력: 관계 정의, [{자식 PK 컬럼: 값}, ...] / 반환: 새로 만든 관계 수
  # ==============================================================
    def merge_relationships(self, rel_spec: GameGraphRelationshipSpec, rows: Sequence[Mapping[str, Any]]) -> int:
        # ==============================================================
        # 관계 MERGE 와 건수 검증을 한 트랜잭션에서 수행
        # 입력: 드라이버가 넘기는 트랜잭션 / 반환: 새로 만든 수 (예외면 롤백)
        # ==============================================================
        def work(tx: Any) -> int:                                                                                            # execute_write 가 호출하는 트랜잭션 함수
            records, summary = self._run(tx, f"merge_{rel_spec.name}", {"ROWS": list(rows)})                                 # 관계 MERGE
            matched = records[0]["RELATIONSHIP_COUNT"] if records else 0                                                     # 양쪽 노드를 모두 찾은 행 수

            if matched != len(rows):
                raise GameGraphLoadError(f"{rel_spec.rel_type}: 끝점 노드가 없는 행이 있습니다 ({matched}/{len(rows)})")
            created = summary.counters.relationships_created                                                                 # 서버가 보고한 생성 관계 수

            if created != len(rows):                                                                                         # 없는 관계만 넘겼으므로 모두 새로 생겨야 함
                raise GameGraphLoadError(f"{rel_spec.rel_type}: 생성 관계 수 {created} != 입력 {len(rows)}")
            return created                                                                                                   # 정상 반환하면 커밋

        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as session:
            return session.execute_write(work)                                                                               # 트랜잭션 함수의 반환값

  # ---------- 재구축 전용 삭제 (SG_ 영역만) ----------

  # ==============================================================
  # 삭제 문장 하나를 실행하고 삭제 건수를 반환
  # ==============================================================
    def _delete(self, name: str, batch_size: int) -> int:

        with self.driver.session(database=self.database, default_access_mode=WRITE_ACCESS) as session:
            records = session.execute_write(lambda tx: self._run(tx, name, {"BATCH_SIZE": batch_size})[0])                   # 한 배치 삭제 트랜잭션
        return int(records[0]["DELETED_COUNT"]) if records else 0

  # ==============================================================
  # 스팀 관계 Type 3종의 관계를 한 배치만큼 삭제하고 삭제 건수를 반환 (0 이면 더 없음)
  # ==============================================================
    def delete_sg_relationships(self, batch_size: int) -> int:
        return self._delete("delete_sg_relationships", batch_size)                                                           # 관계 삭제 문장

  # ==============================================================
  # SG_ 라벨만 가진 노드를 한 배치만큼 삭제하고 삭제 건수를 반환 (관계가 남아 있으면 오류, 0 이면 더 없음)
  # ==============================================================
    def delete_sg_nodes(self, batch_size: int) -> int:
        return self._delete("delete_sg_nodes", batch_size)                                                                   # 노드 삭제 문장
