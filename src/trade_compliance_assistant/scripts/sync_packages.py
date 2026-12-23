"""네 패키지의 공통 파일을 simple_project_graph(원본)에서 나머지 패키지로 복사합니다.

실행 위치: 저장소 루트
  uv run python src/trade_compliance_assistant/scripts/sync_packages.py          # 복사
  uv run python src/trade_compliance_assistant/scripts/sync_packages.py --check  # 복사하지 않고 다른 파일만 알림

복사할 파일은 같은 폴더의 sync_packages_list.txt 에만 적습니다. 공통 파일은 원본에서 고친 뒤 이 스크립트로 복사합니다.
패키지는 실행할 때 서로 import 하지 않으므로, 이 스크립트는 개발할 때만 씁니다.
"""

import argparse                                                               # --check 옵션 읽기
import sys                                                                    # 출력 인코딩과 종료 코드
from pathlib import Path                                                      # 패키지 폴더와 목록 파일 경로

ROOT = Path(__file__).resolve().parents[1]                                    # 네 패키지가 있는 폴더
LIST_PATH = Path(__file__).with_name("sync_packages_list.txt")                # 복사 목록
SOURCE = "simple_project_graph"                                               # 원본 패키지
TARGETS = ("simple", "simple_graph", "simple_project")                        # 복사받을 수 있는 패키지
HEADER = "# 원본: simple_project_graph, sync_packages.py 로 복사"                  # 복사하는 파일의 첫 줄


# ==============================================================
# 복사 목록을 읽음. 형식이 틀리거나 원본에 없는 파일이면 멈춤
#   반환: [(패키지 안의 상대 경로, 복사할 패키지들)]
# ==============================================================
def read_list(path: Path = LIST_PATH, root: Path = ROOT) -> list[tuple[str, tuple[str, ...]]]:
    entries: list[tuple[str, tuple[str, ...]]] = []

    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.startswith("#"):                          # 빈 줄과 설명 줄
            continue
        name, _, targets = (part.strip() for part in line.partition("|"))
        packages: tuple[str, ...] = TARGETS if targets == "all" else tuple(part.strip() for part in targets.split(","))

        if unknown := [package for package in packages if package not in TARGETS]:
            raise ValueError(f"{path.name} {number}번째 줄: 모르는 패키지 {unknown}")

        if ".." in Path(name).parts or not (root / SOURCE / name).is_file():  # 패키지 밖을 가리키거나 없는 파일
            raise ValueError(f"{path.name} {number}번째 줄: 원본에 없는 파일 {name}")
        entries.append((name, packages))
    return entries


# ==============================================================
# 줄 끝(CRLF·LF) 차이를 뺀 파일 내용
# ==============================================================
def content(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


# ==============================================================
# 원본과 다르거나 없는 복사본을 찾음
#   반환: [(상대 경로, 패키지, 까닭)]. 모두 같으면 빈 목록
# ==============================================================
def find_differences(entries: list[tuple[str, tuple[str, ...]]], root: Path = ROOT) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []

    for name, packages in entries:
        source: bytes = content(root / SOURCE / name)

        if source.split(b"\n", 1)[0].decode("utf-8") != HEADER:
            found.append((name, SOURCE, "첫 줄에 복사 안내 주석이 없음"))

        for package in packages:
            target: Path = root / package / name
            if not target.is_file():
                found.append((name, package, "파일이 없음"))
            elif content(target) != source:
                found.append((name, package, "원본과 내용이 다름"))
    return found


# ==============================================================
# 원본과 다른 복사본만 원본 내용으로 덮어씀
#   반환: 바꾼 파일 [(상대 경로, 패키지)]
# ==============================================================
def copy_files(entries: list[tuple[str, tuple[str, ...]]], root: Path = ROOT) -> list[tuple[str, str]]:
    changed: list[tuple[str, str]] = [(name, package) for name, package, _ in find_differences(entries, root) if package != SOURCE]

    for name, package in changed:
        target: Path = root / package / name
        target.parent.mkdir(parents=True, exist_ok=True)                      # 새로 생기는 파일의 폴더
        target.write_bytes((root / SOURCE / name).read_bytes())
    return changed


# ==============================================================
# 복사하거나(기본) 다른 파일만 알림(--check). 다른 파일이 있으면 종료 코드 1
# ==============================================================
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="네 패키지의 공통 파일을 simple_project_graph 에서 복사")
    parser.add_argument("--check", action="store_true", help="복사하지 않고 원본과 다른 파일만 알림")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    entries: list[tuple[str, tuple[str, ...]]] = read_list()

    if not args.check:
        for name, package in copy_files(entries):
            print(f"복사: {package}/{name}")
    different: list[tuple[str, str, str]] = find_differences(entries)

    for name, package, reason in different:
        print(f"다름: {package}/{name} ({reason})")
    print(f"목록 {len(entries)}개, 다른 파일 {len(different)}개")
    return 1 if different else 0


if __name__ == "__main__":
    sys.exit(main())
