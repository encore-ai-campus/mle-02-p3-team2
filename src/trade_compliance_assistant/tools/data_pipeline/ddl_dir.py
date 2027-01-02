"""DDL 파일 위치를 환경 변수 TCA_DDL_DIR 에서 읽습니다. DDL 파일은 이 저장소에 두지 않습니다."""

import os                                                                                             # 환경 변수
from pathlib import Path                                                                              # 파일 경로

ENV_NAME = "TCA_DDL_DIR"                                                                              # DDL SQL 파일이 바로 들어 있는 폴더


def ddl_file(name: str) -> Path:
    """DDL 파일의 전체 경로. 환경 변수가 없으면 안내하고 멈춘다."""
    folder = os.environ.get(ENV_NAME, "").strip()
    if not folder:
        raise SystemExit(f"{ENV_NAME} 환경 변수에 DDL 폴더를 지정해 주세요. DB 구조는 ERD 를 참고합니다.")
    return Path(folder) / name
