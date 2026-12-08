"""스팀 게임 그래프 적재의 접속 정책, 배치 크기, 실행별 로그 위치를 보관합니다."""

from __future__ import annotations                                                               # 타입 힌트 지연 평가

from dataclasses import dataclass, field                                                         # 설정 객체 선언과 가변 기본값
from datetime import datetime                                                                    # 실행 폴더 이름의 시각
from pathlib import Path                                                                         # 저장소·로그 경로

PROJECT_ROOT = Path(__file__).resolve().parents[4]                                               # pyproject.toml 이 있는 저장소 루트
MAPPER_ROOT = Path(__file__).resolve().parent                                                    # .sql 과 .cypher Mapper 를 이 폴더에 둔다

MODE_DRY_RUN = "dry_run"                                                                         # 기본: PostgreSQL, Neo4j 모두 읽기만 하고 계획을 출력
MODE_VERIFY = "verify"                                                                           # 읽기 전용: 적재된 그래프가 원천과 같은지 검증
MODE_EXECUTE = "execute"                                                                         # MERGE 적재: 없는 노드·관계를 만들고 다른 속성만 갱신
MODE_REBUILD = "rebuild"                                                                         # SG_ 영역만 삭제한 뒤 전체 적재
MODES = (MODE_DRY_RUN, MODE_VERIFY, MODE_EXECUTE, MODE_REBUILD)                                  # Controller 가 허용하는 전체 모드


# ==============================================================
# 적재 정책과 실행 설정을 한곳에 보관하는 불변 설정 클래스
# 접속 정보(비밀번호, Wallet, URI)는 보관하지 않고 환경변수에서만 읽는다.
# ==============================================================
@dataclass(frozen=True)                                                                          # frozen: 만든 뒤에는 값을 바꿀 수 없음
class GameGraphLoadConfig:
    """PostgreSQL 접속 환경변수, Neo4j 용량 한도, 배치 크기, 로그 폴더를 제공한다."""

  # ==============================================================
  # 멤버 변수 (frozen dataclass 필드)
  # ==============================================================
    db_url_env: str = "DB_URL"                                                                   # PostgreSQL 접속 URL 환경변수 이름 (값은 .env 에만 둔다)
    embedding_dimension: int = 1536                                                              # PostgreSQL vector(1536) 컬럼의 고정 차원
    required_edition: str = "enterprise"                                                         # NODE KEY 제약에 필요한 Neo4j 에디션
    neo4j_node_limit: int = 200_000                                                              # AuraDB Free 공식 노드 한도 (실제 잔여 용량은 미확인)
    neo4j_relationship_limit: int = 400_000                                                      # AuraDB Free 공식 관계 한도
    relationship_batch_size: int = 500                                                           # 관계 쓰기 트랜잭션 하나당 행 수
    delete_batch_size: int = 1000                                                                # SG_ 영역 삭제 트랜잭션 하나당 건수
    sample_limit: int = 10                                                                       # 보고서에 남길 불일치 예시 최대 건수
    log_root: Path = PROJECT_ROOT / "logs" / "steam_game_recommender_postgresql" / "graph_load"  # 실행별 로그 상위 폴더
    node_batch_sizes: dict[str, int] = field(default_factory=lambda: {                           # dict 는 객체마다 새로 만들어야 해서 factory 사용
        "SG_GAME": 25,                                                                           # 게임당 본문·벡터가 커서 작게
        "SG_GAME_CONCEPT": 54,                                                                   # 개념은 작아 한 번에
        "SG_GAME_CONCEPT_MAPPING": 200,                                                          # 매핑은 근거 문장만 있어 크게
        "SG_GAME_REVIEW": 100,                                                                   # 리뷰는 본문과 벡터를 함께 보내므로 중간 크기
    })                                                                                           # 노드 라벨별 쓰기 트랜잭션 하나당 행 수

  # ==============================================================
  # PostgreSQL 접속 URL 환경변수가 설정되어 있는지 접속 전에 확인
  # 입력: 환경변수 값 / 반환: 없음 (비어 있으면 PermissionError, 값은 출력하지 않는다)
  # ==============================================================
    def validate_database_url(self, database_url: str | None) -> None:

        if not (database_url or "").strip():                                                     # 접속 URL 누락
            raise PermissionError(f"스팀 그래프 적재에는 {self.db_url_env} 환경변수가 필요합니다.")

  # ==============================================================
  # 노드 라벨의 쓰기 배치 크기를 반환
  # ==============================================================
    def batch_size(self, label: str) -> int:
        return self.node_batch_sizes[label]                                                      # 정의되지 않은 라벨이면 KeyError 로 즉시 드러낸다

  # ==============================================================
  # 이번 실행 전용 로그·보고서 폴더를 새로 만들어 반환
  # 입력: 실행 모드 / 반환: logs/.../graph_load/<시각>_<모드>/ (이미 있으면 오류)
  # ==============================================================
    def new_run_directory(self, mode: str) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")                                         # 실행 시각 (초 단위)
        run_directory = self.log_root / f"{stamp}_{mode}"                                        # 모드별로 구분된 실행 폴더
        run_directory.mkdir(parents=True, exist_ok=False)                                        # 기존 실행 기록을 덮어쓰지 않는다
        return run_directory                                                                     # 로그와 보고서를 둘 폴더
