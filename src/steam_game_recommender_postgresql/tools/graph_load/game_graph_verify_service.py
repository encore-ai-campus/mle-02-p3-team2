"""적재된 SG_ 그래프가 PostgreSQL 원천과 같은지, 다른 프로젝트 데이터가 그대로인지 검증하는 Service입니다."""

from __future__ import annotations                                                                                      # 타입 힌트 지연 평가

from collections.abc import Mapping                                                                                     # 읽기만 하는 dict 형식
from typing import Any                                                                                                  # 항목마다 다른 기대·실제 값

from .game_graph_model import (                                                                                         # 대상 라벨·관계 Type 과 적재 결과 모델
    PREFIX, SG_LABELS, SG_RELATIONSHIP_TYPES, LABEL_COMMON, NodeLoadResult, RelationshipLoadResult,
)
from .game_graph_repository import GameGraphRepository                                                                  # Neo4j 건수·통계 조회


# ==============================================================
# 검증 항목 하나를 만든다
# 입력: 항목 이름, 기대값, 실제값 / 반환: {"name", "expected", "actual", "passed"}
# ==============================================================
def check_item(name: str, expected: Any, actual: Any) -> dict[str, Any]:
    return {"name": name, "expected": expected, "actual": actual, "passed": expected == actual}                         # 같을 때만 통과


# ==============================================================
# 적재 정합성 검증 Service
# 계획 단계(적재 후 다시 수행한 apply=False 결과)와 Neo4j 통계를 원천 기대값과 비교한다.
# 기대값은 모두 이번 실행에서 읽은 PostgreSQL 원천에서 계산하며 고정 숫자를 쓰지 않는다.
# ==============================================================
class GameGraphVerifyService:
    """원천과 그래프의 건수·속성·임베딩·관계·라벨을 비교하고 기존 프로젝트 데이터 불변을 확인한다."""

  # ==============================================================
  # 멤버 변수 (값은 __init__ 에서 할당)
  # ==============================================================
    repository: GameGraphRepository                                                                                     # Neo4j 통계 조회를 맡는 Repository
    embedding_dimension: int                                                                                            # 원천 VECTOR 컬럼의 고정 차원 (임베딩 차원 검증 기준)

  # ==============================================================
  # Repository 와 임베딩 차원을 주입받아 보관
  # ==============================================================
    def __init__(self, repository: GameGraphRepository, embedding_dimension: int) -> None:
        self.repository = repository                                                                                    # 주입된 Neo4j Repository
        self.embedding_dimension = embedding_dimension                                                                  # 기대 임베딩 차원

  # ==============================================================
  # 전체 검증 항목을 수행해 결과 목록을 반환
  # 입력: 라벨별 노드 결과, 관계 Type별 결과, 적재 시작 전 스냅샷(없으면 None)
  # 반환: [{"name", "expected", "actual", "passed"}, ...]
  # region 검증 항목
  # 건수: 라벨별·SG_NODE 노드 수와 관계 Type별 관계 수가 원천 건수와 같다.
  # 미반영: 새로 만들거나 고칠 노드·관계가 0 이고, Neo4j 에만 있는 노드·관계(원천에서 사라진 데이터)가 0 이다.
  # 속성: 저장된 속성 값 총수가 원천 비NULL 값 수와 같다 (NULL 은 속성 없음).
  # 임베딩: 임베딩 수가 원천과 같고 모든 차원이 설정 차원과 같다.
  # 그래프 구조: 라벨 오류, 공통 라벨 누락, 부모 없는 자식, SG_ 외 노드와의 연결이 0 이고 SG_ 관계 Type 은 정의된 3종뿐이다.
  # 기존 데이터 보호: 스냅샷이 있으면 SG_ 가 아닌 라벨·관계 Type 의 건수가 적재 전과 같다.
  # endregion
  # ==============================================================
    def verify(
        self,
        node_results: Mapping[str, NodeLoadResult],
        rel_results: Mapping[str, RelationshipLoadResult],
        baseline: Mapping[str, Any] | None,
    ) -> list[dict[str, Any]]:
        snapshot = self.repository.select_snapshot()                                                                    # 현재 라벨별·관계 Type별 건수
        stats = self.repository.select_sg_stats()                                                                       # SG_ 속성·임베딩·구조 통계
        items: list[dict[str, Any]] = []                                                                                # 검증 결과 목록 (지역)


        # ---------- 1. 건수: 원천 행 수 <-> 그래프 노드·관계 수 ----------

        for label in SG_LABELS:                                                                                         # 노드 라벨별 건수
            items.append(check_item(
                f"노드 수 {label}",                                                                                        # 항목 이름
                node_results[label].source_count,                                                                       # 기대: 원천 행 수
                snapshot["label_counts"].get(label, 0)                                                                  # 실제: 라벨이 없으면 0
            ))
        items.append(check_item(
            f"노드 수 {LABEL_COMMON}",
            sum(r.source_count for r in node_results.values()),                                                         # 기대: 모든 라벨의 원천 행 합
            snapshot["label_counts"].get(LABEL_COMMON, 0)                                                               # 실제: 공통 라벨 노드 수
        ))

        for rel_type in SG_RELATIONSHIP_TYPES:                                                                          # 관계 Type별 건수
            result = rel_results[rel_type]                                                                              # 이 Type 의 계획 결과
            items.append(check_item(
                f"관계 수 {rel_type}",
                result.source_count - result.orphan_count,                                                              # 기대: 부모가 있는 자식 행 수
                snapshot["relationship_type_counts"].get(rel_type, 0)                                                   # 실제 관계 수
            ))

        # ---------- 2. 미반영: 남은 쓰기 대상과 원천에 없는 데이터 ----------


        for label in SG_LABELS:                                                                                         # 아직 반영되지 않은 노드와 원천에 없는 노드
            result = node_results[label]                                                                                # 이 라벨의 계획 결과
            items.append(check_item(f"미반영 노드 {label} (INSERT+UPDATE)", 0, result.inserted + result.updated))
            items.append(check_item(f"Neo4j 에만 있는 노드 {label}", 0, result.graph_only_count))

        for rel_type in SG_RELATIONSHIP_TYPES:                                                                          # 아직 없는 관계와 원천에 없는 관계
            result = rel_results[rel_type]
            items.append(check_item(f"누락 관계 {rel_type}", 0, result.missing))
            items.append(check_item(f"Neo4j 에만 있는 관계 {rel_type}", 0, result.graph_only_count))


        # ---------- 3. 속성 값과 임베딩 ----------
        items.append(check_item(
            "저장된 속성 값 총수",
            sum(r.expected_property_count for r in node_results.values()),                                              # 원천의 비NULL 값 수
            stats["property_count"]                                                                                     # 그래프에 저장된 속성 값 수
        ))
        items.append(check_item(
            "임베딩 수",
            sum(r.expected_embedding_count for r in node_results.values()),                                             # 원천의 비NULL 임베딩 수
            stats["embedding_count"]                                                                                    # 그래프의 임베딩 수
        ))

        if stats["embedding_count"]:                                                                                    # 임베딩이 있을 때만 차원을 확인
            items.append(check_item("임베딩 최소 차원", self.embedding_dimension, stats["min_dimension"]))
            items.append(check_item("임베딩 최대 차원", self.embedding_dimension, stats["max_dimension"]))


        # ---------- 4. 그래프 구조 ----------
        items.append(check_item("라벨 오류 노드", 0, stats["label_issues"]))
        items.append(check_item("공통 라벨 SG_NODE 누락 노드", 0, stats["unmarked_nodes"]))
        items.append(check_item("SG_ 노드와 다른 노드를 잇는 관계", 0, stats["external_relationships"]))

        for rel_type in SG_RELATIONSHIP_TYPES:                                                                          # 부모 관계가 없는 자식 노드
            items.append(check_item(f"부모 관계 없는 자식 {rel_type}", 0, stats["orphans"].get(rel_type, 0)))
        found_types = {name for name in snapshot["relationship_type_counts"] if name.startswith(PREFIX)}                # 그래프에 있는 SG_ 관계 Type
        items.append(check_item("정의되지 않은 SG_ 관계 Type", [], sorted(found_types - set(SG_RELATIONSHIP_TYPES))))           # 차집합: 정의에 없는 Type


        # ---------- 5. 기존 데이터 보호 ----------

        if baseline is not None:                                                                                        # 기존 프로젝트 데이터 불변 확인

            # 적재 전후에서 SG_ 가 아닌 이름만 골라 {이름: 건수} dict 를 만들고 통째로 비교한다.
            before_labels = {k: v for k, v in baseline["label_counts"].items() if not k.startswith(PREFIX)}
            after_labels = {k: v for k, v in snapshot["label_counts"].items() if not k.startswith(PREFIX)}
            before_types = {k: v for k, v in baseline["relationship_type_counts"].items() if not k.startswith(PREFIX)}
            after_types = {k: v for k, v in snapshot["relationship_type_counts"].items() if not k.startswith(PREFIX)}
            items.append(check_item("SG_ 외 라벨별 노드 수 (적재 전후)", before_labels, after_labels))
            items.append(check_item("SG_ 외 관계 Type별 건수 (적재 전후)", before_types, after_types))
        return items                                                                                                    # 통과 여부를 담은 전체 항목
