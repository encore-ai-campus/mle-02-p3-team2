"""스팀 게임 그래프 적재의 변환 대상 정의와 실행 결과 모델입니다."""

from __future__ import annotations                                                                          # 타입 힌트 지연 평가

from dataclasses import dataclass, field                                                                    # 값 객체 선언과 목록 기본값
from typing import Any                                                                                      # 예시 값 형식

STRING = "STRING"                                                                                           # varchar, text -> 문자열
INTEGER = "INTEGER"                                                                                         # smallint, integer, bigint -> 64비트 정수
FLOAT = "FLOAT"                                                                                             # numeric(p,s) -> 실수
BOOLEAN = "BOOLEAN"                                                                                         # boolean -> 불리언
JSON = "JSON"                                                                                               # jsonb -> JSON 문자열
TIMESTAMP = "TIMESTAMP"                                                                                     # timestamptz -> UTC ZONED DATETIME
VECTOR = "VECTOR"                                                                                           # vector(1536) -> 실수 목록

LABEL_COMMON = "SG_NODE"                                                                                    # 모든 스팀 그래프 노드가 함께 갖는 공통 라벨
PREFIX = "SG_"                                                                                              # 스팀 그래프 객체(라벨, 관계 Type, 제약) 이름 접두어

STATUS_INSERT = "INSERT"                                                                                    # Neo4j에 노드가 없어 새로 만들 대상
STATUS_UPDATE = "UPDATE"                                                                                    # 노드는 있으나 속성 값이 원천과 달라 갱신할 대상
STATUS_UNCHANGED = "UNCHANGED"                                                                              # 원천과 같아 쓰지 않을 대상


# ==============================================================
# 변환 대상 PostgreSQL 테이블 하나와 Neo4j 노드 라벨의 대응 정의
# 컬럼 이름은 PostgreSQL 원천 컬럼 이름을 그대로 Neo4j 속성 이름으로 쓴다.
# ==============================================================
@dataclass(frozen=True)
class GameGraphNodeSpec:
    """테이블 하나를 노드 라벨 하나로 옮기는 정의 (불변)."""

  # ==============================================================
  # 멤버 변수 (frozen dataclass 필드)
  # ==============================================================
    name: str                                                                                               # Mapper 문장 이름에 쓰는 소문자 이름 (예: game_review)
    label: str                                                                                              # Neo4j 노드 라벨 (예: SG_GAME_REVIEW)
    table: str                                                                                              # PostgreSQL 테이블 이름 (steam_game_recommender 스키마)
    keys: tuple[str, ...]                                                                                   # PK 컬럼 이름 순서 (Neo4j NODE KEY 속성)
    columns: tuple[tuple[str, str], ...]                                                                    # (컬럼 이름, 종류) 목록: 원천 컬럼 전체
    constraint_name: str                                                                                    # NODE KEY 제약 이름 (예: SG_PK_GAME_REVIEW)

  # ==============================================================
  # PK가 아닌 컬럼 이름 목록을 반환 (속성 갱신 대상)
  # ==============================================================
    @property
    def value_columns(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.columns if name not in self.keys)                             # PK 제외 컬럼


# ==============================================================
# 부모와 자식 노드를 잇는 관계 Type 하나의 정의
# 관계는 자식 테이블 행의 PK 컬럼 값에서 만든다 (원천의 논리적 참조 관계).
# ==============================================================
@dataclass(frozen=True)
class GameGraphRelationshipSpec:
    """자식 행 하나가 관계 하나가 되는 정의 (불변)."""

  # ==============================================================
  # 멤버 변수 (frozen dataclass 필드)
  # ==============================================================
    name: str                                                                                               # Mapper 문장 이름에 쓰는 소문자 이름 (예: game_has_review)
    rel_type: str                                                                                           # Neo4j 관계 Type (예: SG_HAS_REVIEW)
    child_label: str                                                                                        # 관계의 근거가 되는 자식 노드 라벨
    child_keys: tuple[str, ...]                                                                             # 자식 노드 식별 컬럼 (Cypher 행 파라미터 키)
    parent_label: str                                                                                       # 부모 노드 라벨
    parent_column: str                                                                                      # 자식 행에서 부모 노드의 PK 값을 가진 컬럼


# 원천 컬럼 전체 정의 (기존 PostgreSQL 테이블 컬럼. SEARCH_TEXT_HASH, EMBEDDING_UPDATED_AT 은 PostgreSQL 에 없어 제외하며,
# Neo4j 에 이미 있는 두 속성은 비교하지도 지우지도 않는다)
GAME = GameGraphNodeSpec(                                                                                   # 게임 본문·가격·평점·임베딩
    name="game",                                                                                            # Mapper 문장 이름
    label="SG_GAME",                                                                                        # 노드 라벨
    table="GAME",                                                                                           # PostgreSQL 테이블
    keys=("GAME_ID",),                                                                                      # PK 컬럼
    constraint_name="SG_PK_GAME",                                                                           # NODE KEY 제약 이름
    columns=(                                                                                               # (컬럼 이름, 종류) 쌍
        ("GAME_ID", STRING), ("APPID", INTEGER), ("NAME", STRING), ("DESCRIPTION", STRING),
        ("SEARCH_TEXT", STRING), ("GENRES", JSON), ("PLATFORMS", JSON), ("DEVELOPERS", JSON),
        ("RELEASE_DATE_RAW", STRING), ("RELEASE_COMING_SOON", BOOLEAN), ("MINIMUM_REQUIREMENTS", STRING),
        ("IS_FREE", BOOLEAN), ("PRICE_CURRENCY", STRING), ("INITIAL_PRICE_MINOR", INTEGER),
        ("FINAL_PRICE_MINOR", INTEGER), ("DISCOUNT_PERCENT", INTEGER), ("TOTAL_POSITIVE", INTEGER),
        ("TOTAL_NEGATIVE", INTEGER), ("TOTAL_REVIEWS", INTEGER), ("POSITIVE_RATE", FLOAT),
        ("REVIEW_SCORE", INTEGER), ("REVIEW_SCORE_DESC", STRING), ("STORE_URL", STRING),
        ("SOURCE_URL", STRING), ("COLLECTED_AT", TIMESTAMP), ("CREATE_DATE", TIMESTAMP),
        ("CREATE_USER_ID", STRING), ("UPDATE_DATE", TIMESTAMP), ("UPDATE_USER_ID", STRING),
        ("CATEGORIES", JSON), ("DETAILED_DESCRIPTION", STRING), ("SUPPORTED_LANGUAGES", STRING),
        ("PUBLISHERS", JSON), ("KOR_NAME", STRING), ("EMBEDDING", VECTOR),
    ),
)
GAME_CONCEPT = GameGraphNodeSpec(                                                                           # 장르·특징 같은 게임 개념
    name="game_concept",
    label="SG_GAME_CONCEPT",
    table="GAME_CONCEPT",
    keys=("GAME_CONCEPT_ID",),
    constraint_name="SG_PK_GAME_CONCEPT",
    columns=(
        ("GAME_CONCEPT_ID", STRING), ("CONCEPT_TYPE", STRING), ("CONCEPT_NAME", STRING),
        ("DESCRIPTION", STRING), ("SEARCH_TEXT", STRING), ("CREATE_DATE", TIMESTAMP),
        ("CREATE_USER_ID", STRING), ("UPDATE_DATE", TIMESTAMP), ("UPDATE_USER_ID", STRING),
        ("EMBEDDING", VECTOR),
    ),
)
GAME_CONCEPT_MAPPING = GameGraphNodeSpec(                                                                   # 게임과 개념의 연결과 근거 문장 (PK 3개)
    name="game_concept_mapping",
    label="SG_GAME_CONCEPT_MAPPING",
    table="GAME_CONCEPT_MAPPING",
    keys=("GAME_CONCEPT_MAPPING_ID", "GAME_ID", "GAME_CONCEPT_ID"),
    constraint_name="SG_PK_GAME_CONCEPT_MAPPING",
    columns=(
        ("GAME_CONCEPT_MAPPING_ID", STRING), ("GAME_ID", STRING), ("GAME_CONCEPT_ID", STRING),
        ("EVIDENCE_SOURCE", STRING), ("EVIDENCE_TEXT", STRING), ("CREATE_DATE", TIMESTAMP),
        ("CREATE_USER_ID", STRING), ("UPDATE_DATE", TIMESTAMP), ("UPDATE_USER_ID", STRING),
    ),
)
GAME_REVIEW = GameGraphNodeSpec(                                                                            # 사용자 리뷰와 임베딩 (PK 2개)
    name="game_review",
    label="SG_GAME_REVIEW",
    table="GAME_REVIEW",
    keys=("GAME_ID", "GAME_REVIEW_ID"),
    constraint_name="SG_PK_GAME_REVIEW",
    columns=(
        ("GAME_ID", STRING), ("GAME_REVIEW_ID", STRING), ("RECOMMENDATIONID", STRING), ("REVIEW", STRING),
        ("SEARCH_TEXT", STRING), ("VOTED_UP", BOOLEAN), ("LANGUAGE", STRING), ("VOTES_UP", INTEGER),
        ("PLAYTIME_AT_REVIEW_MINUTES", INTEGER), ("CREATED_AT", TIMESTAMP), ("SOURCE_URL", STRING),
        ("COLLECTED_AT", TIMESTAMP), ("CREATE_DATE", TIMESTAMP), ("CREATE_USER_ID", STRING),
        ("UPDATE_DATE", TIMESTAMP), ("UPDATE_USER_ID", STRING), ("EMBEDDING", VECTOR),
    ),
)
NODE_SPECS = (GAME, GAME_CONCEPT, GAME_CONCEPT_MAPPING, GAME_REVIEW)                                        # 노드 적재 순서 (부모 -> 자식)

# 관계 3종 정의 (자식 테이블 행 하나 = 관계 하나)
GAME_HAS_REVIEW = GameGraphRelationshipSpec(                                                                # 게임 -> 리뷰
    name="game_has_review",                                                                                 # Mapper 문장 이름
    rel_type="SG_HAS_REVIEW",                                                                               # 관계 Type
    child_label="SG_GAME_REVIEW",                                                                           # 근거 행의 노드 라벨
    child_keys=("GAME_ID", "GAME_REVIEW_ID"),                                                               # 자식 식별 컬럼
    parent_label="SG_GAME",                                                                                 # 부모 노드 라벨
    parent_column="GAME_ID",                                                                                # 부모 PK 를 가진 자식 컬럼
)
GAME_HAS_CONCEPT_MAPPING = GameGraphRelationshipSpec(                                                       # 게임 -> 개념 매핑
    name="game_has_concept_mapping",                                                                        # Mapper 문장 이름
    rel_type="SG_HAS_CONCEPT_MAPPING",                                                                      # 관계 Type
    child_label="SG_GAME_CONCEPT_MAPPING",                                                                  # 근거 행의 노드 라벨
    child_keys=("GAME_CONCEPT_MAPPING_ID", "GAME_ID", "GAME_CONCEPT_ID"),                                   # 자식 식별 컬럼
    parent_label="SG_GAME",                                                                                 # 부모 노드 라벨
    parent_column="GAME_ID",                                                                                # 부모 PK 를 가진 자식 컬럼
)
MAPPING_MAPS_TO_CONCEPT = GameGraphRelationshipSpec(                                                        # 개념 매핑 -> 개념 (관계의 부모는 개념 노드)
    name="mapping_maps_to_concept",                                                                         # Mapper 문장 이름
    rel_type="SG_MAPS_TO_CONCEPT",                                                                          # 관계 Type
    child_label="SG_GAME_CONCEPT_MAPPING",                                                                  # 근거 행의 노드 라벨
    child_keys=("GAME_CONCEPT_MAPPING_ID", "GAME_ID", "GAME_CONCEPT_ID"),                                   # 자식 식별 컬럼
    parent_label="SG_GAME_CONCEPT",                                                                         # 부모 노드 라벨
    parent_column="GAME_CONCEPT_ID",                                                                        # 부모 PK 를 가진 자식 컬럼
)
RELATIONSHIP_SPECS = (GAME_HAS_REVIEW, GAME_HAS_CONCEPT_MAPPING, MAPPING_MAPS_TO_CONCEPT)                   # 관계 적재 순서
SG_LABELS = tuple(spec.label for spec in NODE_SPECS)                                                        # 업무 라벨 4개
SG_RELATIONSHIP_TYPES = tuple(spec.rel_type for spec in RELATIONSHIP_SPECS)                                 # 관계 Type 3개


# ==============================================================
# 적재 도구가 검증·쓰기에서 실패했을 때 던지는 예외
# ==============================================================
class GameGraphLoadError(Exception):
    """원천 데이터 변환·정합성 검증·안전 규칙 위반을 나타낸다."""


# ==============================================================
# 노드 라벨 하나의 계획과 적재 결과
# ==============================================================
@dataclass
class NodeLoadResult:
    """노드 라벨 하나의 건수와 실제 쓰기 결과 (실행 중 누적)."""

  # ==============================================================
  # 멤버 변수 (dataclass 필드)
  # ==============================================================
    label: str                                                                                              # 노드 라벨
    source_count: int = 0                                                                                   # PostgreSQL 원천 행 수
    inserted: int = 0                                                                                       # 새로 만들 (또는 만든) 노드 수
    updated: int = 0                                                                                        # 속성을 갱신할 (또는 갱신한) 노드 수
    unchanged: int = 0                                                                                      # 원천과 같아 쓰지 않은 노드 수
    expected_property_count: int = 0                                                                        # 원천의 비NULL 속성 값 총수
    expected_embedding_count: int = 0                                                                       # 원천의 비NULL 임베딩 수
    written_batches: int = 0                                                                                # 커밋한 쓰기 배치 수
    graph_only_count: int = 0                                                                               # Neo4j에만 있고 원천에 없는 노드 수
    graph_only_samples: list[Any] = field(default_factory=list)                                             # 위 노드 키 예시 (최대 몇 건)


# ==============================================================
# 관계 Type 하나의 계획과 적재 결과
# ==============================================================
@dataclass
class RelationshipLoadResult:
    """관계 Type 하나의 건수와 실제 쓰기 결과 (실행 중 누적)."""

  # ==============================================================
  # 멤버 변수 (dataclass 필드)
  # ==============================================================
    rel_type: str                                                                                           # 관계 Type
    source_count: int = 0                                                                                   # 원천 행에서 만들어야 할 관계 수
    missing: int = 0                                                                                        # Neo4j에 아직 없는 관계 수
    created: int = 0                                                                                        # 실제로 만든 관계 수
    orphan_count: int = 0                                                                                   # 부모 노드가 원천에 없는 자식 행 수 (있으면 중단)
    written_batches: int = 0                                                                                # 커밋한 쓰기 배치 수
    graph_only_count: int = 0                                                                               # Neo4j에만 있고 원천에 없는 관계 수
    graph_only_samples: list[Any] = field(default_factory=list)                                             # 위 관계 예시
