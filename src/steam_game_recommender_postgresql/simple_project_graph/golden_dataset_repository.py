"""기존 골든 데이터셋에서 검색 대상 게임 범위와 실습용 질문을 읽습니다."""

import hashlib                                                                                               # 검색 범위 해시 검증
import json                                                                                                  # manifest·JSONL 읽기

from .config import GOLDEN_DATASET_PATH, GOLDEN_MANIFEST_PATH                                                # 골든 데이터 파일 위치


# ==============================================================
# manifest에 기록된 검색 대상 게임 ID 목록을 검증해 반환
# 입력: 없음 / 반환: 검색을 허용할 게임 ID 목록
# ==============================================================
def load_search_scope_game_ids() -> list[str]:
    """ID 건수와 SHA-256이 manifest 기록과 같을 때만 검색 범위로 사용합니다."""
    manifest = json.loads(GOLDEN_MANIFEST_PATH.read_text(encoding="utf-8"))
    game_ids = manifest["source_scope_game_ids"]                                                             # 예: ["20261120_000001", ...] (200건)

    # 정렬한 ID를 줄바꿈으로 이어 해시를 만들고 manifest 기록과 비교 (다른 스냅샷 사용 방지)
    scope_hash = hashlib.sha256("\n".join(sorted(game_ids)).encode("utf-8")).hexdigest()
    if len(game_ids) != manifest["source_document_count"] or scope_hash != manifest["source_scope_sha256"]:
        raise ValueError("manifest의 검색 대상 게임 ID가 기록된 건수·해시와 다릅니다.")
    return game_ids


# ==============================================================
# 골든 데이터셋의 질문을 문항 ID별로 반환 (질문 한 건 선택용)
# 입력: 없음 / 반환: {"SG001": "질문", ...}
# ==============================================================
def load_golden_questions() -> dict[str, str]:
    """화면과 CLI에서 골든 질문 한 건을 고를 수 있게 문항 ID와 질문만 읽습니다."""
    if not GOLDEN_DATASET_PATH.exists():                                                                     # 저장소에 없는 파일: 직접 입력만 사용
        return {}
    with GOLDEN_DATASET_PATH.open(encoding="utf-8") as file:
        items = [json.loads(line) for line in file if line.strip()]                                          # 빈 줄을 건너뛴 JSONL 한 줄 = 문항 하나
    return {item["sample_id"]: item["question"] for item in items}
