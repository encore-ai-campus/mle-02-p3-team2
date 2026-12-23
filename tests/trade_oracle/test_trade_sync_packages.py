"""공통 파일 복사 확인: 복사 목록의 파일과, 목록 밖에 있는 고정 문장이 패키지마다 같은지 봅니다. 모델·DB 를 부르지 않습니다."""

import ast                                                                                 # 모듈을 실행하지 않고 고정 문장 값을 읽음
from pathlib import Path                                                                   # 임시 패키지 폴더 경로

import pytest                                                                              # 파일·문장마다 따로 표시되는 시험

from trade_compliance_assistant.scripts import sync_packages as sync    # 시험 대상 스크립트

ALL = (*sync.TARGETS, sync.SOURCE)                                                         # 네 패키지
BASIC = ("simple", "simple_graph")                                                         # 기본판
PROJECT = ("simple_project", "simple_project_graph")                                       # 가드레일이 있는 실전판
ENTRIES = sync.read_list()                                                                 # 실제 복사 목록
# 복사 목록 밖 파일에 있는 고정 문장: (파일, 상수 이름, 그 문장이 있는 패키지). 답변 규칙·프롬프트는 일부러 다르므로 넣지 않는다
FIXED = [
    *(("config.py", name, ALL) for name in ("DATA_SOURCE_NOTICE", "DATA_SOURCE_TITLE", "DATA_SOURCE_FOOTER")),
    *(("service/trade_answer_service.py", name, ALL) for name in ("PROCEDURE_ANSWER", "PROCEDURE_SOURCE", "WITHHELD_ANSWER",
                                                                  "POLICY_WITHHELD_ANSWER", "POLICY_CHANGED_ANSWER")),
    ("service/trade_answer_service.py", "DIRECT_NOTICE", PROJECT),
    ("service/trade_evidence_grade_service.py", "ADVANCE_RULING", ALL),
    ("service/trade_planner_service.py", "OUT_OF_SCOPE_GAP", BASIC),
    ("service/trade_guard_service.py", "BLOCKED_ANSWER", PROJECT),
    *(("service/trade_workflow_service.py", name, PROJECT) for name in ("OUT_OF_SCOPE_ANSWER", "STEP_LIMIT_ANSWER", "STOP_NAMES")),
]


# ==============================================================
# 파일 맨 바깥에 적힌 상수의 값. 파일이나 상수가 없으면 None
# ==============================================================
def constant(package: str, name: str, target: str):
    path: Path = sync.ROOT / package / name
    if not path.is_file():
        return None

    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        targets: list = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        if any(isinstance(item, ast.Name) and item.id == target for item in targets):
            return ast.literal_eval(node.value)
    return None


# ==============================================================
# 복사 목록의 파일이 원본과 같은지 (sync_packages.py --check 와 같은 검사). 다르면 파일과 패키지를 표시
# ==============================================================
@pytest.mark.parametrize("entry", ENTRIES, ids=[name for name, _ in ENTRIES])
def test_copied_file_matches_the_source(entry):
    different = sync.find_differences([entry])
    assert not different, "\n".join(["sync_packages.py 로 다시 복사하세요."] + [f"{package}/{name}: {reason}" for name, package, reason in different])


# ==============================================================
# 고정 문장이 정한 패키지에만 있고 값이 같은지. 다르면 패키지별 값을 표시
# ==============================================================
@pytest.mark.parametrize(("name", "target", "packages"), FIXED, ids=[f"{Path(name).stem}-{target}" for name, target, _ in FIXED])
def test_fixed_sentence_is_the_same(name, target, packages):
    values = {package: value for package in ALL if (value := constant(package, name, target)) is not None}
    assert set(values) == set(packages), f"{name} 의 {target} 이 있는 패키지: {sorted(values)}"
    assert all(value == values[packages[0]] for value in values.values()), f"{name} 의 {target} 이 패키지마다 다름: {values}"


# ==============================================================
# 임시 폴더에 작은 네 패키지와 복사 목록을 만듦
# ==============================================================
def small_packages(root: Path) -> Path:
    for package in ALL:
        (root / package).mkdir()
    (root / sync.SOURCE / "service").mkdir()
    (root / sync.SOURCE / "same.py").write_bytes(f"{sync.HEADER}\r\nVALUE = 1\r\n".encode())
    (root / sync.SOURCE / "service" / "pair.py").write_bytes(f"{sync.HEADER}\nVALUE = 2\n".encode())
    listed: Path = root / "list.txt"
    listed.write_text("# 설명\n\nsame.py | all\nservice/pair.py | simple_project\n", encoding="utf-8")
    return listed


# ==============================================================
# 확인은 파일을 바꾸지 않고, 복사는 목록에 적은 패키지에만 하며, 두 번째 복사는 바꿀 것이 없음
# ==============================================================
def test_check_and_copy_follow_the_list(tmp_path):
    entries = sync.read_list(small_packages(tmp_path), tmp_path)
    (tmp_path / "simple" / "same.py").write_bytes(f"{sync.HEADER}\nVALUE = 1\n".encode())  # 줄 끝만 다른 파일
    (tmp_path / "simple_graph" / "same.py").write_bytes(b"VALUE = 9\n")
    different = sync.find_differences(entries, tmp_path)

    assert different == [("same.py", "simple_graph", "원본과 내용이 다름"), ("same.py", "simple_project", "파일이 없음"),
                         ("service/pair.py", "simple_project", "파일이 없음")]
    assert (tmp_path / "simple_graph" / "same.py").read_bytes() == b"VALUE = 9\n"
    assert sync.copy_files(entries, tmp_path) == [(name, package) for name, package, _ in different]
    assert sync.find_differences(entries, tmp_path) == [] and sync.copy_files(entries, tmp_path) == []
    assert not (tmp_path / "simple" / "service").exists()


# ==============================================================
# 목록의 패키지 이름이 틀리거나 원본에 없는 파일이면 복사 전에 멈춤. 첫 줄 안내가 빠진 원본도 알림
# ==============================================================
def test_wrong_list_and_missing_header_are_reported(tmp_path):
    listed = small_packages(tmp_path)

    for line in ("same.py | simple_projec", "none.py | all", "../list.txt | all"):
        listed.write_text(line, encoding="utf-8")
        with pytest.raises(ValueError, match="1번째 줄"):
            sync.read_list(listed, tmp_path)
    listed.write_text("same.py | simple", encoding="utf-8")
    (tmp_path / sync.SOURCE / "same.py").write_text("VALUE = 1\n", encoding="utf-8")
    assert ("same.py", sync.SOURCE, "첫 줄에 복사 안내 주석이 없음") in sync.find_differences(sync.read_list(listed, tmp_path), tmp_path)
