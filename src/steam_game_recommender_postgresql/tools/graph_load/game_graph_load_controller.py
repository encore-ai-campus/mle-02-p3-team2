"""PostgreSQL 스팀 업무 테이블을 Neo4j SG_ 그래프로 옮기는 전체 실행 흐름을 제어합니다."""

from __future__ import annotations                                                                                                # 타입 힌트를 문자열로 지연 평가

import json                                                                                                                       # 스냅샷 읽기와 보고서 저장
import logging                                                                                                                    # 업무 단계 로그
import os                                                                                                                         # 접속 정책에 쓰는 환경변수
from dataclasses import asdict                                                                                                    # 결과 객체 -> dict (보고서 JSON 용)
from datetime import datetime                                                                                                     # 시작·종료 시각
from pathlib import Path                                                                                                          # 실행 폴더와 파일 경로
from typing import Any                                                                                                            # 보고서처럼 형식이 섞인 값

from common.database_manager import DatabaseManager                                                            # 읽기 전용 연결 관리
from common.neo4j_connection import create_neo4j_driver                                                        # 환경변수로 Neo4j 드라이버 생성
from common.postgres_db_session import PostgresDbSession                                                       # 원천 조회용 Common PostgreSQL 세션
from common.query_log_config import (                                                                          # SQL·Cypher 파일 로그 설정과 .env 로딩
    attach_cypher_file_handler, attach_query_log_handlers, load_project_environment,
)
from common.query_logger import QueryLogger                                                                    # 로그에서 가릴 key 목록

from .game_graph_config import (                                                                                                  # Mapper 위치, 실행 모드 이름, 설정 객체
    MAPPER_ROOT, MODE_DRY_RUN, MODE_EXECUTE, MODE_REBUILD, MODE_VERIFY, MODES, GameGraphLoadConfig,
)
from .game_graph_load_service import GameGraphLoadService, collect_parent_keys, validate_source                                   # 노드·관계 적재와 원천 검증
from .game_graph_model import (                                                                                                   # 변환 대상 정의, 결과 모델, 예외
    LABEL_COMMON, NODE_SPECS, PREFIX, RELATIONSHIP_SPECS, GameGraphLoadError, NodeLoadResult,
    RelationshipLoadResult,
)
from .game_graph_repository import GameGraphRepository                                                                            # Neo4j 조회·쓰기
from .game_graph_source_repository import GameGraphSourceRepository                                                               # PostgreSQL 원천 조회
from .game_graph_verify_service import GameGraphVerifyService                                                                     # 적재 결과 검증

logger = logging.getLogger(__name__)                                                                                              # 업무 단계 로그 (SQL·Cypher 파일 로그와 별개)


# ==============================================================
# 스팀 그래프 적재 Controller
# 실행 모드별로 PostgreSQL 읽기 -> 원천 검증 -> Neo4j 점검 -> (삭제) -> 제약 -> 노드 -> 관계 -> 검증 순서를 제어한다.
# region 모드 설명
# dry_run: PostgreSQL 과 Neo4j 를 읽기만 하고 계획을 보고한다 (기본, DB 변경 없음).
# verify: 읽기만 하며 그래프가 원천과 같은지 검증한다.
# execute: 없는 노드·관계를 만들고 다른 속성만 갱신한다 (MERGE). 삭제하지 않는다.
# rebuild: 스팀 SG_ 영역(관계 3종과 SG_NODE 노드)만 지운 뒤 전체를 다시 적재한다. 카드 dp_ 등 다른 데이터는 지우지 않는다.
# 쓰기 모드(execute, rebuild)는 --confirm-database 가 NEO4J_DATABASE 와 같아야 한다.
# 실행마다 새 폴더에 sql.log, cypher.log(전체 replay), report.json 을 남긴다.
# endregion
# ==============================================================
class GameGraphLoadController:
    """스팀 그래프 적재의 실행 순서, 정책 점검, 로그·보고서 저장을 맡는다."""

  # ==============================================================
  # 멤버 변수 (값은 __init__ 에서 할당)
  # ==============================================================
    config: GameGraphLoadConfig                                                                                                   # 접속 정책, 배치 크기, 로그 위치 설정

  # ==============================================================
  # 설정을 받아 보관 (없으면 기본 설정)
  # ==============================================================
    def __init__(self, config: GameGraphLoadConfig | None = None) -> None:
        self.config = config or GameGraphLoadConfig()                                                                             # 주입되지 않으면 기본 정책 사용

  # ==============================================================
  # 선택한 모드로 적재 작업 전체를 실행하고 보고서 dict 를 반환
  # 입력: 모드, 쓰기 확인용 DB 이름, 비교용 이전 스냅샷 파일 / 반환: report (report["ok"] 가 최종 성공 여부)
  # region 상세 처리와 안전 순서
  # 1. 환경 점검: DB_URL 설정, NEO4J_DATABASE 설정, 쓰기 모드의 --confirm-database 일치.
  # 2. 실행 폴더와 로그 파일을 만든다 (회전 없음, 실행 기록 유실 방지).
  # 3. PostgreSQL 원천을 읽기 전용으로 모두 읽고 변환·PK·고아를 검증한다. 이 검증이 끝나기 전에는 Neo4j 에 쓰지 않는다.
  # 4. Neo4j 점검: DB 이름, 에디션, 현재 사용량, 용량 한도, 제약 현황, (재구축) SG_ 외 데이터와의 연결 여부.
  # 5. 쓰기 모드에서 차단 사유가 있으면 아무것도 쓰지 않고 중단한다.
  # 6. (재구축) SG_ 관계와 노드를 배치로 삭제 -> 제약 생성 -> 노드 -> 관계 적재 -> 다시 읽어 검증.
  # 어떤 단계에서 실패해도 보고서는 남기며, 예외는 호출자에게 다시 던진다.
  # endregion
  # ==============================================================
    def run(
        self,
        mode: str,                                                                                                                # dry_run, verify, execute, rebuild 중 하나
        confirm_database: str | None = None,                                                                                      # 쓰기 모드에서 사용자가 입력한 대상 DB 이름
        baseline_path: Path | None = None                                                                                         # verify 에서 비교할 이전 보고서 파일
    ) -> dict[str, Any]:

        # ---------- 0. 모드·환경 점검과 보고서 준비 (접속 전) ----------

        if mode not in MODES:                                                                                                     # 정의된 네 모드가 아니면 아무것도 하지 않음
            raise ValueError(f"알 수 없는 모드: {mode}")
        load_project_environment()                                                                                                # 저장소 .env (기존 환경변수 우선)
        self.config.validate_database_url(os.getenv(self.config.db_url_env))                                                      # 접속 전에 URL 설정 확인
        database = (os.getenv("NEO4J_DATABASE") or "").strip()                                                                    # 공유 DB 를 암묵적으로 고르지 않는다

        if not database:
            raise GameGraphLoadError("NEO4J_DATABASE 환경변수가 필요합니다.")
        writes = mode in (MODE_EXECUTE, MODE_REBUILD)                                                                             # DB 를 바꾸는 모드인지

        if writes and confirm_database != database:                                                                               # 사용자가 대상 DB 이름을 직접 입력해야 한다
            raise GameGraphLoadError("쓰기 모드는 --confirm-database 값이 NEO4J_DATABASE 와 같아야 합니다.")
        previous = self._load_baseline(baseline_path) if baseline_path else None                                                  # verify 비교용 이전 스냅샷

        run_directory = self.config.new_run_directory(mode)                                                                       # 이번 실행 전용 폴더
        self._attach_logs(run_directory)                                                                                          # 이 폴더에 sql.log, cypher.log 연결
        report: dict[str, Any] = {
            "mode": mode,                                                                                                         # 실행 모드
            "database": database,                                                                                                 # 대상 Neo4j DB
            "run_directory": str(run_directory),                                                                                  # 로그·보고서 위치
            "started_at": datetime.now().isoformat(timespec="seconds"),                                                           # 시작 시각 (초 단위)
            "problems": [],                                                                                                       # 차단·검증 실패 사유
            "ok": False,                                                                                                          # 마지막에 확정
        }                                                                                                                         # 보고서 (실행하며 채운다)
        problems: list[str] = report["problems"]                                                                                  # 차단·실패 사유 목록 (같은 객체)
        driver = None                                                                                                             # Neo4j 드라이버 (finally 에서 닫는다)

        try:

  # ---------- 1. PostgreSQL 원천 읽기와 검증 (DB 변경 없음) ----------
            source_rows = self._read_source()                                                                                     # {노드 라벨: PostgreSQL 행 목록}
            report["source"] = validate_source(self.config, source_rows)                                                          # 변환·PK·고아 검증과 건수 요약 (실패 시 예외)
            parent_keys = collect_parent_keys(source_rows)                                                                        # 관계의 부모 노드 PK 집합

  # ---------- 2. Neo4j 점검 ----------
            driver = create_neo4j_driver()                                                                                        # 여기서 처음 Neo4j 에 접속할 객체 생성
            repository = GameGraphRepository(driver, database)                                                                    # Mapper 등록과 쓰기 문장의 SG_ 범위 검사 포함
            baseline = repository.select_snapshot()                                                                               # 적재 전 라벨·관계 Type별 건수
            report["baseline"] = baseline
            self._preflight(
                repository,                                                                                                       # Neo4j 조회 객체
                database,                                                                                                         # 기대하는 DB 이름
                mode,                                                                                                             # 실행 모드
                source_rows,                                                                                                      # 용량 예측에 쓸 원천 행
                baseline,                                                                                                         # 적재 전 건수
                report,                                                                                                           # 점검 결과를 담을 보고서
                problems                                                                                                          # 차단 사유를 추가할 목록
            )

            if writes and problems:                                                                                               # 차단 사유가 있으면 쓰지 않는다
                raise GameGraphLoadError("쓰기를 시작하지 않았습니다: " + "; ".join(problems))

  # ---------- 3. (재구축) SG_ 영역 삭제 ----------
            service = GameGraphLoadService(repository, self.config)                                                               # 배치 비교·적재 Service

            if mode == MODE_REBUILD:                                                                                              # 재구축 모드에서만 삭제
                report["deleted"] = self._delete_sg(repository)                                                                   # 삭제 건수

  # ---------- 4. 제약 생성, 노드·관계 적재 (또는 계획) ----------

            if writes:                                                                                                            # 제약은 쓰기 모드에서만 생성
                report["constraints_created"] = self._create_constraints(repository)
            node_results, rel_results = self._load_all(service, source_rows, parent_keys, apply=writes)                           # apply=False 면 계획만
            report["load"] = {
                "nodes": {label: asdict(result) for label, result in node_results.items()},                                       # 라벨별 결과를 dict 로
                "relationships": {rel_type: asdict(result) for rel_type, result in rel_results.items()},                          # 관계 Type별 결과
            }

  # ---------- 5. 검증 ----------

            if mode != MODE_DRY_RUN:                                                                                              # 계획 모드는 비교할 적재 결과가 없음

                if writes:                                                                                                        # 쓴 뒤에는 다시 읽어 차이가 없는지 계획을 새로 만든다
                    node_results, rel_results = self._load_all(service, source_rows, parent_keys, apply=False)
                verifier = GameGraphVerifyService(repository, self.config.embedding_dimension)                                    # 검증 Service
                checks = verifier.verify(
                    node_results,                                                                                                 # 라벨별 계획 결과
                    rel_results,                                                                                                  # 관계 Type별 계획 결과
                    baseline if writes else previous                                                                              # 쓰기: 방금 찍은 적재 전 스냅샷, verify: 지정한 이전 스냅샷
                )
                report["verification"] = checks                                                                                   # 항목별 기대·실제·통과 여부
                failed = [item["name"] for item in checks if not item["passed"]]                                                  # 실패 항목 이름

                if failed:
                    problems.append(f"검증 실패 {len(failed)}건: {failed}")

                if mode == MODE_VERIFY and previous is None:                                                                      # 비교할 스냅샷이 없으면 생략 사실을 남김
                    report["note"] = "--baseline 이 없어 기존 프로젝트 데이터 불변 검증은 생략했습니다."
            report["ok"] = not problems                                                                                           # 문제 목록이 비어 있으면 성공
            return report                                                                                                         # finally 에서 종료 시각을 더해 파일로 저장
        except Exception as error:                                                                                                # 실패해도 보고서를 남긴다
            report["ok"] = False
            report["error"] = (
                f"{type(error).__name__}: {error}"                                                                                # 정책·검증 오류는 사유까지 기록
                if isinstance(error, (GameGraphLoadError, PermissionError, ValueError))
                else type(error).__name__                                                                                         # 그 밖(접속·드라이버)은 종류만 (접속 정보 보호)
            )
            raise                                                                                                                 # 같은 예외를 호출자에게 다시 던짐
        finally:

            if driver is not None:                                                                                                # 접속 전에 실패하면 닫을 것이 없음
                driver.close()                                                                                                    # 드라이버는 만든 쪽이 닫는다
            report["finished_at"] = datetime.now().isoformat(timespec="seconds")                                                  # 종료 시각
            self._write_report(run_directory, report)                                                                             # 성공·실패 모두 report.json 저장

  # ==============================================================
  # 이번 실행 전용 SQL·Cypher replay 로그 파일을 설정
  # Common replay 기능을 그대로 쓰고, max_bytes=0 으로 회전을 꺼서 실행 기록이 유실되지 않게 한다.
  # 기존 애플리케이션(simple, basic, 카드)의 로그 회전 설정은 바꾸지 않는다.
  # ==============================================================
    def _attach_logs(self, run_directory: Path) -> None:
        attach_query_log_handlers(
            terminal=False,                                                                                                       # SQL 전문은 터미널에 출력하지 않음
            file=True,                                                                                                            # 파일에 기록
            file_path=run_directory / "sql.log",                                                                                  # 이번 실행의 SQL replay 로그
            max_bytes=0,                                                                                                          # 0: 크기에 따른 회전 없음
            backup_count=0                                                                                                        # 회전 백업 파일 없음
        )
        attach_cypher_file_handler(
            run_directory / "cypher.log",                                                                                         # 이번 실행의 Cypher replay 로그
            max_bytes=0,                                                                                                          # 회전 없음
            backup_count=0
        )
        logger.info("실행 로그 폴더: %s", run_directory)                                                                                # 사용자가 로그를 찾을 위치

  # ==============================================================
  # PostgreSQL 원천 4개 테이블을 읽기 전용 세션으로 모두 읽어 {노드 라벨: 행 목록} 으로 반환
  # 세션은 읽기가 끝나면 바로 닫는다.
  # ==============================================================
    def _read_source(self) -> dict[str, list[dict[str, Any]]]:
        session = PostgresDbSession(
            mapper_root=MAPPER_ROOT,                                                                                              # .sql Mapper 를 읽을 폴더
            camel_case_keys=False,                                                                                                # 결과 key 를 컬럼명 그대로 (Repository 가 대문자로 바꾼다)
            database_manager=DatabaseManager(read_only=True),                                                                     # 모든 연결을 읽기 전용으로
            sql_log_mode="replay",                                                                                                # SQL 은 재실행용 전문을 sql.log 에 기록
            sensitive_log_keys=QueryLogger.DEFAULT_SENSITIVE_KEYS,                                                                # 비밀번호·키·토큰 마스킹 유지
        )

        try:
            repository = GameGraphSourceRepository(session)                                                                       # 원천 조회 Repository
            rows = {spec.label: repository.select_rows(spec) for spec in NODE_SPECS}                                              # 딕셔너리 컴프리헨션: 라벨 -> 테이블 전체 행
        finally:
            session.database_manager.close()                                                                                      # 조회가 실패해도 PostgreSQL 연결 반납
        logger.info("PostgreSQL 원천 행: %s", {label: len(items) for label, items in rows.items()})                                  # 라벨별 건수만 기록
        return rows

  # ==============================================================
  # Neo4j 점검 결과를 보고서에 담고, 쓰기를 막아야 하는 사유를 problems 에 추가
  # 점검: 대상 DB 이름 일치, 에디션(NODE KEY), 제약 현황, 용량 한도, (재구축) SG_ 외 데이터와의 연결
  # ==============================================================
    def _preflight(
        self,
        repository: GameGraphRepository,                                                                                          # Neo4j 조회 객체
        database: str,                                                                                                            # 기대하는 DB 이름
        mode: str,                                                                                                                # 실행 모드
        source_rows: dict[str, list[dict[str, Any]]],                                                                             # 원천 행
        baseline: dict[str, Any],                                                                                                 # 적재 전 스냅샷
        report: dict[str, Any],                                                                                                   # 결과를 담을 보고서 (직접 수정)
        problems: list[str]                                                                                                       # 차단 사유 목록 (직접 추가)
    ) -> None:

        # ---------- 1. DB 이름, 에디션, 제약 ----------
        actual_database = repository.select_database_name()                                                                       # 실제 접속한 DB 이름
        edition = repository.select_kernel_edition()                                                                              # NODE KEY 에 필요한 에디션
        existing = repository.select_constraint_names()                                                                           # 이미 있는 제약
        missing_constraints = [spec.constraint_name for spec in NODE_SPECS if spec.constraint_name not in existing]               # 아직 없는 제약 이름
        report["neo4j"] = {"database": actual_database, "edition": edition, "missing_constraints": missing_constraints}

        if actual_database != database:
            problems.append(f"접속한 DB 이름이 NEO4J_DATABASE 와 다릅니다 ({actual_database})")

        if edition != self.config.required_edition:
            problems.append(f"NODE KEY 제약에 필요한 에디션이 아닙니다 ({edition})")

        if mode == MODE_VERIFY and missing_constraints:                                                                           # 검증 모드는 제약이 이미 있어야 한다
            problems.append(f"NODE KEY 제약 누락: {missing_constraints}")

        sg_nodes = baseline["label_counts"].get(LABEL_COMMON, 0)                                                                  # 이미 있는 SG_ 노드 수
        sg_relationships = sum(                                                                                                   # 이미 있는 SG_ 관계 수
            count for name, count in baseline["relationship_type_counts"].items()
            if name.startswith(PREFIX)                                                                                            # SG_ 관계 Type 만 합산
        )
        rebuild = mode == MODE_REBUILD                                                                                            # 재구축이면 기존 SG_ 데이터는 지워진다
        new_nodes = sum(len(rows) for rows in source_rows.values())                                                               # 원천 노드 수 (모두 새로 만든다고 보는 상한)
        new_relationships = sum(len(source_rows[spec.child_label]) for spec in RELATIONSHIP_SPECS)                                # 자식 행 하나 = 관계 하나

        # ---------- 2. 용량 예측: 현재 전체 - (재구축이면 지울 SG_) + 원천에서 만들 수 ----------
        projected_nodes = baseline["totals"]["nodes"] - (sg_nodes if rebuild else 0) + new_nodes
        projected_relationships = baseline["totals"]["relationships"] - (sg_relationships if rebuild else 0) + new_relationships
        report["capacity"] = {
            "current_nodes": baseline["totals"]["nodes"],                                                                         # 현재 전체 노드
            "current_relationships": baseline["totals"]["relationships"],                                                         # 현재 전체 관계
            "projected_nodes": projected_nodes,                                                                                   # 적재 후 예상 노드
            "projected_relationships": projected_relationships,                                                                   # 적재 후 예상 관계
            "node_limit": self.config.neo4j_node_limit,                                                                           # 노드 한도
            "relationship_limit": self.config.neo4j_relationship_limit,                                                           # 관계 한도
            "note": "공식 한도 기준 노드·관계 수만 확인한다. 저장 용량(1GB)과 실제 잔여 디스크는 확인하지 않았다.",
        }

        if projected_nodes > self.config.neo4j_node_limit:
            problems.append(f"적재 후 노드 수 {projected_nodes} 가 한도 {self.config.neo4j_node_limit} 를 넘습니다")

        if projected_relationships > self.config.neo4j_relationship_limit:
            problems.append(f"적재 후 관계 수 {projected_relationships} 가 한도 {self.config.neo4j_relationship_limit} 를 넘습니다")

        if rebuild:                                                                                                               # 삭제 범위가 SG_ 안에 있는지 확인
            stats = repository.select_sg_stats()                                                                                  # SG_ 영역의 구조 통계

            if stats["external_relationships"] or stats["label_issues"]:                                                          # 다른 데이터와 연결됐거나 라벨이 섞임
                problems.append("SG_ 노드가 SG_ 가 아닌 노드·라벨과 연결되어 있어 삭제하지 않습니다")

  # ==============================================================
  # 재구축: 스팀 관계 3종과 SG_ 노드를 배치로 모두 삭제하고 삭제 건수를 반환
  # 관계를 먼저 지운 뒤 노드를 DETACH 없이 지운다. 삭제 후 SG_ 라벨·관계 Type 이 남았으면 오류로 중단한다.
  # ==============================================================
    def _delete_sg(self, repository: GameGraphRepository) -> dict[str, int]:
        deleted = {"relationships": 0, "nodes": 0}                                                                                # 삭제 건수 누적

        while True:                                                                                                               # 더 지울 관계가 없을 때까지 배치 삭제
            count = repository.delete_sg_relationships(self.config.delete_batch_size)                                             # 이번 트랜잭션에서 지운 수
            deleted["relationships"] += count

            if count == 0:                                                                                                        # 남은 관계 없음
                break

        while True:                                                                                                               # 더 지울 노드가 없을 때까지 배치 삭제
            count = repository.delete_sg_nodes(self.config.delete_batch_size)                                                     # 이번 트랜잭션에서 지운 수
            deleted["nodes"] += count

            if count == 0:                                                                                                        # 남은 노드 없음
                break

        remaining = repository.select_snapshot()                                                                                  # 삭제 후 SG_ 객체가 남았는지 확인
        left = [
            name for name in list(remaining["label_counts"]) + list(remaining["relationship_type_counts"])                        # 남은 라벨과 관계 Type 이름
            if name.startswith(PREFIX)                                                                                            # SG_ 로 시작하는 것만
        ]

        if left:
            raise GameGraphLoadError(f"삭제 후에도 SG_ 객체가 남았습니다: {left}")
        logger.info("SG_ 영역 삭제: %s", deleted)                                                                                     # 삭제 건수 기록
        return deleted

  # ==============================================================
  # 노드 PK 제약(NODE KEY) 중 없는 것을 만들고 새로 만든 제약 이름을 반환
  # ==============================================================
    def _create_constraints(self, repository: GameGraphRepository) -> list[str]:
        existing = repository.select_constraint_names()                                                                           # 이미 있는 제약
        created: list[str] = []                                                                                                   # 이번에 만든 제약 이름

        for spec in NODE_SPECS:                                                                                                   # 노드 라벨마다 NODE KEY 하나

            if spec.constraint_name in existing:                                                                                  # 이미 있으면 건너뜀
                continue
            repository.create_constraint(spec)                                                                                    # IF NOT EXISTS 로 생성
            created.append(spec.constraint_name)                                                                                  # 보고서에 남길 이름
        return created

  # ==============================================================
  # 노드 4개 라벨과 관계 3종을 부모 -> 자식 순서로 계획(apply=False)하거나 적재(apply=True)
  # 반환: ({노드 라벨: NodeLoadResult}, {관계 Type: RelationshipLoadResult})
  # ==============================================================
    def _load_all(
        self,
        service: GameGraphLoadService,                                                                                            # 배치 계획·적재 Service
        source_rows: dict[str, list[dict[str, Any]]],                                                                             # 라벨별 원천 행
        parent_keys: dict[str, set[Any]],                                                                                         # 부모 라벨별 PK 집합
        apply: bool                                                                                                               # False: 계획만, True: 적재
    ) -> tuple[dict[str, NodeLoadResult], dict[str, RelationshipLoadResult]]:

        # 노드를 모두 처리한 뒤 관계를 처리해야 관계의 양 끝 노드가 존재한다.
        node_results = {spec.label: service.load_nodes(spec, source_rows[spec.label], apply) for spec in NODE_SPECS}              # 정의 순서대로
        rel_results = {
            rel_spec.rel_type: service.load_relationships(
                rel_spec,                                                                                                         # 관계 정의
                source_rows[rel_spec.child_label],                                                                                # 관계의 근거가 되는 자식 행
                parent_keys[rel_spec.parent_label],                                                                               # 존재해야 하는 부모 PK
                apply)
            for rel_spec in RELATIONSHIP_SPECS
        }
        return node_results, rel_results                                                                                          # 두 결과 dict 를 튜플로 반환

  # ==============================================================
  # 이전 실행 보고서(또는 스냅샷 파일)에서 적재 전 스냅샷을 읽는다
  # ==============================================================
    @staticmethod
    def _load_baseline(path: Path) -> dict[str, Any]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))                                                                 # 보고서 JSON
        snapshot = data.get("baseline", data)                                                                                     # 보고서면 baseline 키, 스냅샷이면 그대로

        if "label_counts" not in snapshot or "relationship_type_counts" not in snapshot:                                          # 비교에 필요한 두 key
            raise GameGraphLoadError(f"스냅샷 형식이 아닙니다: {path}")
        return snapshot                                                                                                           # 검증에서 비교할 적재 전 건수

  # ==============================================================
  # 실행 결과를 실행 폴더의 report.json 으로 저장 (기존 파일은 덮어쓰지 않는다)
  # ==============================================================
    @staticmethod
    def _write_report(run_directory: Path, report: dict[str, Any]) -> None:

        with open(run_directory / "report.json", "x", encoding="utf-8") as file:                                                  # "x": 이미 있으면 오류 (덮어쓰기 금지)
            json.dump(report, file, ensure_ascii=False, indent=2, default=str)                                                    # 한글 유지, JSON 이 모르는 타입은 문자열로
