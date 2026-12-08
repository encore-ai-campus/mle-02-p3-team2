"""PostgreSQL 스팀 업무 테이블 4개를 읽기 전용으로 조회하는 원천 Repository입니다."""

from __future__ import annotations                                                   # 타입 힌트 지연 평가

from typing import Any                                                               # 컬럼마다 형식이 다른 값

from common.postgres_db_session import PostgresDbSession          # Common PostgreSQL 세션

from .game_graph_model import GameGraphNodeSpec                                      # 조회 대상 테이블 정의

NAMESPACE = "game_graph_source_repository"                                           # SQL Mapper 파일 이름 (호출 ID 의 앞부분)


# ==============================================================
# PostgreSQL 원천 테이블 조회 Repository
# Common PostgresDbSession(읽기 전용)으로 같은 이름의 .sql Mapper 를 호출한다.
# 세션 생성·종료는 만든 쪽(Controller)이 맡고 이 클래스는 조회만 한다.
# ==============================================================
class GameGraphSourceRepository:
    """GAME, GAME_CONCEPT, GAME_CONCEPT_MAPPING, GAME_REVIEW 전체 행을 조회한다."""

  # ==============================================================
  # 멤버 변수 (값은 __init__ 에서 할당)
  # ==============================================================
    sql_session: PostgresDbSession                                                   # 읽기 전용·옵션이 켜진 Common PostgreSQL 세션

  # ==============================================================
  # 주입받은 PostgreSQL 세션을 보관
  # ==============================================================
    def __init__(self, sql_session: PostgresDbSession) -> None:
        self.sql_session = sql_session                                               # Controller 가 만든 세션 (닫는 일도 Controller 몫)

  # ==============================================================
  # 노드 정의에 해당하는 PostgreSQL 테이블 전체를 PK 순서로 조회
  # 입력: 노드 정의 / 반환: [{대문자 컬럼: 값}, ...] (vector 는 float32 배열, 시각은 시간대가 있는 값)
  # ==============================================================
    def select_rows(self, spec: GameGraphNodeSpec) -> list[dict[str, Any]]:

  # game_graph_source_repository.sql 의 "-- name: select_<테이블>" 블록을 실행
        rows = self.sql_session.select_list(
            f"{NAMESPACE}.select_{spec.name}",                                       # 호출 ID: 파일이름.문장이름
            {}                                                                       # 바인드 값 없음 (테이블 전체)
        )
        return [{key.upper(): value for key, value in row.items()} for row in rows]  # Neo4j 속성 이름(대문자 컬럼)에 맞춘다
