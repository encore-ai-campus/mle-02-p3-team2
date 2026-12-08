"""원천 행을 검증·변환하고 노드와 관계를 배치로 계획·적재하는 Service입니다."""

from __future__ import annotations                                                                                           # 타입 힌트 지연 평가

import logging                                                                                                               # 업무 단계 로그
from collections.abc import Mapping, Sequence                                                                                # 읽기용 dict·목록 형식
from typing import Any                                                                                                       # 컬럼 값 형식

from .game_graph_config import GameGraphLoadConfig                                                                           # 배치 크기·차원 설정
from .game_graph_convert_util import (                                                                                       # 변환·비교·배치 분할 함수
    classify_node, convert_row, count_properties, find_duplicate_keys, key_of, key_params, split_batches,
)
from .game_graph_model import (                                                                                              # 대상 정의, 상태, 결과 모델, 예외
    NODE_SPECS, RELATIONSHIP_SPECS, STATUS_INSERT, STATUS_UNCHANGED, GameGraphLoadError, GameGraphNodeSpec,
    GameGraphRelationshipSpec, NodeLoadResult, RelationshipLoadResult,
)
from .game_graph_repository import GameGraphRepository                                                                       # Neo4j 조회·쓰기

logger = logging.getLogger(__name__)                                                                                         # 업무 단계 로그 (SQL·Cypher 파일 로그와 별개)


# ==============================================================
# 단일 키 노드(GAME, GAME_CONCEPT)의 원천 PK 집합을 라벨별로 만든다
# 관계의 부모 노드가 원천에 있는지 확인하는 데 쓴다.
# 반환 예: {"SG_GAME": {"20261120_000001", ...}, "SG_GAME_CONCEPT": {...}}
# ==============================================================
def collect_parent_keys(source_rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, set[Any]]:
    return {                                                                                                                 # 라벨 -> 첫 번째 PK 값 집합
        spec.label: {row[spec.keys[0]] for row in source_rows[spec.label]}
        for spec in NODE_SPECS
        if len(spec.keys) == 1                                                                                               # 부모가 될 수 있는 단일 키 노드만
    }


# ==============================================================
# 쓰기 전에 원천 데이터를 모두 검증한다 (DB 변경 없음)
# 입력: 설정, {라벨: PostgreSQL 행 목록} / 반환: 라벨별 건수·속성·임베딩 요약
# region 상세 검증
# 1. PK 가 중복되면 노드를 만들 수 없으므로 중단한다.
# 2. 모든 행을 실제로 변환해 본다. 타입, 범위, 임베딩 차원, JSON 형식 오류가 있으면 여기서 중단한다.
# 3. 부모 노드가 원천에 없는 자식 행(고아)이 있으면 관계를 만들 수 없으므로 중단한다.
# 재구축은 SG_ 영역을 지우기 전에 이 검증을 통과해야 하므로, 원천 오류로 지운 뒤 적재하지 못하는 일을 막는다.
# endregion
# ==============================================================
def validate_source(config: GameGraphLoadConfig, source_rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:

  # ---------- 1. 라벨별 PK 중복 검사와 전체 행 시험 변환 ----------
    summary: dict[str, Any] = {"nodes": {}, "orphans": {}}                                                                   # 보고서에 넣을 요약 (지역)

    for spec in NODE_SPECS:                                                                                                  # 노드 정의별 검증
        rows = source_rows[spec.label]                                                                                       # 이 테이블의 원천 행
        duplicates = find_duplicate_keys(spec, rows)                                                                         # 중복 PK

        if duplicates:
            raise GameGraphLoadError(f"{spec.table}: PK 중복 {duplicates[:config.sample_limit]}")
        property_count, embedding_count = 0, 0                                                                               # 변환 결과에서 센 속성 수, 임베딩 수

        for batch in split_batches(rows, config.batch_size(spec.label)):                                                     # 한 번에 일부만 변환해 메모리를 아낀다

            for row in batch:
                expected = convert_row(spec, row, config.embedding_dimension)                                                # 변환 오류는 GameGraphLoadError
                property_count += count_properties(expected)                                                                 # 비NULL 속성 값 수
                embedding_count += 1 if expected.get("EMBEDDING") is not None else 0                                         # 임베딩 컬럼이 없는 테이블은 0
        summary["nodes"][spec.label] = {
            "source_count": len(rows),                                                                                       # 원천 행 수
            "property_count": property_count,                                                                                # 속성 값 수
            "embedding_count": embedding_count,                                                                              # 임베딩 수
        }

  # ---------- 2. 부모 없는 자식 행(고아) 검사 ----------
    parent_keys = collect_parent_keys(source_rows)                                                                           # 부모 PK 집합

    for rel_spec in RELATIONSHIP_SPECS:                                                                                      # 관계 정의별 고아 검사
        children = source_rows[rel_spec.child_label]                                                                         # 관계의 근거가 되는 자식 행
        orphans = [row for row in children if row[rel_spec.parent_column] not in parent_keys[rel_spec.parent_label]]         # 부모 PK 가 원천에 없는 행
        summary["orphans"][rel_spec.rel_type] = len(orphans)

        if orphans:
            raise GameGraphLoadError(f"{rel_spec.rel_type}: 부모 노드가 없는 자식 행 {len(orphans)}건")
    return summary                                                                                                           # 보고서의 source 항목


# ==============================================================
# 노드·관계 적재 Service
# 같은 코드로 계획(apply=False)과 적재(apply=True)를 수행한다. 계획 단계는 Neo4j 를 읽기만 한다.
# 배치마다 저장된 노드를 읽어 원천과 비교한 뒤 달라진 노드만 쓰므로 같은 데이터를 다시 실행해도 쓰기가 없다.
# ==============================================================
class GameGraphLoadService:
    """원천 변환값과 Neo4j 저장 값을 비교해 필요한 노드·관계만 배치 트랜잭션으로 쓴다."""

  # ==============================================================
  # 멤버 변수 (값은 __init__ 에서 할당)
  # ==============================================================
    repository: GameGraphRepository                                                                                          # Neo4j 조회·쓰기를 맡는 Repository
    config: GameGraphLoadConfig                                                                                              # 배치 크기와 임베딩 차원 등 실행 설정

  # ==============================================================
  # Repository 와 설정을 주입받아 보관
  # ==============================================================
    def __init__(self, repository: GameGraphRepository, config: GameGraphLoadConfig) -> None:
        self.repository = repository                                                                                         # 주입된 Neo4j Repository
        self.config = config                                                                                                 # 주입된 설정

  # ==============================================================
  # 노드 라벨 하나를 배치로 계획하거나 적재
  # 입력: 노드 정의, 원천 행 목록, 적재 여부(apply) / 반환: 건수·계획·결과를 담은 NodeLoadResult
  # region 상세 처리
  # 배치마다 (1) 원천 행 변환 (2) Neo4j 에서 같은 PK 노드 조회 (3) INSERT·UPDATE·UNCHANGED 분류
  # (4) apply 이면 달라진 노드만 MERGE 하고 같은 트랜잭션에서 되읽어 검증한다.
  # 모두 끝나면 Neo4j 에만 있는 노드(원천에서 사라진 데이터)를 찾아 보고하며 삭제하지 않는다.
  # endregion
  # ==============================================================
    def load_nodes(
        self,
        spec: GameGraphNodeSpec,                                                                                             # 대상 테이블·라벨 정의
        source_rows: Sequence[Mapping[str, Any]],                                                                            # 이 테이블의 원천 행
        apply: bool                                                                                                          # False: 계획만, True: 쓰기
    ) -> NodeLoadResult:
        result = NodeLoadResult(label=spec.label, source_count=len(source_rows))                                             # 이 라벨의 결과 누적 객체
        source_keys: set[tuple[Any, ...]] = set()                                                                            # 원천 PK 전체 (Neo4j 에만 있는 노드 확인용)

        # ---------- 1. 배치별 변환 -> 저장값 조회 -> 분류 -> 쓰기 ----------

        for batch in split_batches(source_rows, self.config.batch_size(spec.label)):                                         # 라벨별 배치 크기
            expected_rows = [convert_row(spec, row, self.config.embedding_dimension) for row in batch]                       # 원천 변환값
            key_rows = [key_params(spec, expected) for expected in expected_rows]                                            # PK 만 담은 조회 파라미터
            stored = self.repository.select_nodes_by_keys(spec, key_rows)                                                    # 같은 PK 로 저장된 노드 (없으면 빠짐)

            write_rows: list[dict[str, Any]] = []                                                                            # 이번 배치에서 쓸 행
            write_expected: list[dict[str, Any]] = []                                                                        # 위 행의 원천 전체 값 (되읽기 검증용)
            insert_count = 0                                                                                                 # 이번 배치에서 새로 만들 노드 수

            for expected, key_row in zip(expected_rows, key_rows):                                                           # zip: 같은 위치의 값과 PK 를 짝지음
                key = key_of(spec, expected)                                                                                 # 이 행의 PK 튜플
                source_keys.add(key)                                                                                         # 원천에 있는 PK 로 기록
                result.expected_property_count += count_properties(expected)                                                 # 비NULL 속성 값 수 누적
                result.expected_embedding_count += 1 if expected.get("EMBEDDING") is not None else 0                         # 임베딩 기대 수
                properties, labels = stored.get(key, (None, []))                                                             # 저장된 속성과 라벨 (없으면 None)
                status, changes = classify_node(spec, expected, properties, labels)                                          # (상태, 쓸 속성)

                if status == STATUS_UNCHANGED:                                                                               # 원천과 같으면 쓰지 않는다
                    result.unchanged += 1
                    continue

                if status == STATUS_INSERT:                                                                                  # 새 노드
                    result.inserted += 1
                    insert_count += 1
                else:                                                                                                        # 기존 노드 갱신
                    result.updated += 1
                write_rows.append({**key_row, "PROPS": changes})                                                             # PK + 쓸 속성 (None 은 속성 제거)
                write_expected.append(expected)                                                                              # 되읽기 검증에 쓸 원천 값

            if apply and write_rows:                                                                                         # 적재 모드에서 쓸 행이 있을 때만 쓴다
                self.repository.merge_nodes(
                    spec,                                                                                                    # 노드 정의
                    write_rows,                                                                                              # PK 와 쓸 속성
                    write_expected,                                                                                          # 같은 트랜잭션에서 비교할 원천 값
                    insert_count                                                                                             # 서버가 생성했다고 보고해야 하는 수
                )
                result.written_batches += 1                                                                                  # 커밋한 배치 수

        # ---------- 2. Neo4j 에만 있는 노드 보고 (삭제하지 않음) ----------

        graph_only = sorted(self.repository.select_node_keys(spec) - source_keys, key=str)                                   # Neo4j 에만 있는 PK
        result.graph_only_count = len(graph_only)                                                                            # 전체 건수
        result.graph_only_samples = [list(key) for key in graph_only[:self.config.sample_limit]]                             # 앞의 몇 건만 예시로
        logger.info(
            "%s: 원천 %s건 INSERT %s UPDATE %s UNCHANGED %s (쓰기 배치 %s)",                                                        # %s 자리에 아래 값이 순서대로 들어감
            spec.label,
            result.source_count,
            result.inserted,
            result.updated,
            result.unchanged,
            result.written_batches
        )
        return result                                                                                                        # 이 라벨의 계획·적재 결과

  # ==============================================================
  # 관계 Type 하나를 계획하거나 적재
  # 입력: 관계 정의, 자식 원천 행, 부모 PK 집합, 적재 여부 / 반환: RelationshipLoadResult
  # region 상세 처리
  # 자식 행마다 (자식 PK..., 부모 PK) 식별자를 만들고 Neo4j 에 이미 있는 관계와 비교한다.
  # 없는 관계만 배치로 MERGE 하며, 배치의 모든 행이 양쪽 노드를 찾고 새 관계가 만들어졌는지 검증한다.
  # Neo4j 에만 있는 관계는 지우지 않고 보고한다.
  # endregion
  # ==============================================================
    def load_relationships(
        self,
        rel_spec: GameGraphRelationshipSpec,
        child_rows: Sequence[Mapping[str, Any]],
        parent_keys: set[Any],
        apply: bool,
    ) -> RelationshipLoadResult:
        result = RelationshipLoadResult(rel_type=rel_spec.rel_type, source_count=len(child_rows))                            # 결과 누적 객체
        expected: list[tuple[Any, ...]] = []                                                                                 # 원천에서 만들어야 할 관계 식별자

        # ---------- 1. 원천에서 만들어야 할 관계 식별자 ----------

        for row in child_rows:
            parent = row[rel_spec.parent_column]                                                                             # 자식 행이 가리키는 부모 PK 값

            if parent not in parent_keys:                                                                                    # 부모가 원천에 없으면 고아
                result.orphan_count += 1
                continue
            expected.append(tuple(row[column] for column in rel_spec.child_keys) + (parent,))                                # (자식 PK..., 부모 PK) 튜플. (parent,) 는 원소 하나짜리 튜플

        if apply and result.orphan_count:                                                                                    # 고아가 있으면 쓰지 않는다
            raise GameGraphLoadError(f"{rel_spec.rel_type}: 부모 노드가 없는 자식 행 {result.orphan_count}건")

        # ---------- 2. 기존 관계와 비교해 없는 것만 배치 MERGE ----------
        existing = self.repository.select_relationship_identities(rel_spec)                                                  # Neo4j 에 이미 있는 관계
        missing = [identity for identity in expected if identity not in existing]                                            # 아직 없는 관계
        result.missing = len(missing)                                                                                        # 만들어야 하는 관계 수

        if apply:                                                                                                            # 적재 모드에서만 쓴다

            for batch in split_batches(missing, self.config.relationship_batch_size):                                        # 트랜잭션 크기 단위
                rows = [dict(zip(rel_spec.child_keys, identity[:-1])) for identity in batch]                                 # 자식 PK 만 Cypher 행으로
                result.created += self.repository.merge_relationships(rel_spec, rows)                                        # 새로 만든 관계 수 누적
                result.written_batches += 1

        # ---------- 3. Neo4j 에만 있는 관계 보고 ----------
        graph_only = sorted(existing - set(expected), key=str)                                                               # Neo4j 에만 있는 관계
        result.graph_only_count = len(graph_only)
        result.graph_only_samples = [list(identity) for identity in graph_only[:self.config.sample_limit]]                   # 예시 몇 건
        logger.info(
            "%s: 원천 %s건 누락 %s 생성 %s (쓰기 배치 %s)",
            rel_spec.rel_type,
            result.source_count,
            result.missing,
            result.created,
            result.written_batches
        )
        return result                                                                                                        # 이 관계 Type 의 결과
