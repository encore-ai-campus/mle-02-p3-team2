"""Oracle 판 업무 패키지의 구조 약속: 서로 import 하지 않고, Project 두 패키지의 공통 파일은 내용이 같다.

simple·simple_graph 는 TCA_ 모델로 다시 개발해 파일을 공유하지 않는다 (test_trade_tca_simple*.py 에서 검증).
simple_project 는 simple 의 검색 계층을 복사해 TCA_ 로 옮겼으므로 데이터·검색 파일과 워크플로가 다르다
(test_trade_tca_simple_project*.py). Multi-Agent 로 바꾸며 답변·검증·화면도 달라졌고,
simple_project_graph 는 여기에 Graph Agent 를 더했고, 운영 기능 파일(추적·요청 처리·Guardrails·고급 검색)은 두 패키지가 같다.
"""

import re
from pathlib import Path

import pytest

from trade_compliance_assistant.data_pipeline.apply_ddl import DDL_PATH, statements

ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
ALL = ("simple", "simple_graph", "simple_project", "simple_project_graph")
PROJECT = ("simple_project", "simple_project_graph")
SHARED = [
    *((name, PROJECT) for name in ("tracing.py", "request_controller.py", "trade_guard_service.py",
                                   "advanced_search_service.py", "guardrails_config/chat/config.yml",
                                   "guardrails_config/documents/config.yml")),
]


@pytest.mark.parametrize(("name", "packages"), SHARED, ids=[name for name, _ in SHARED])
def test_shared_files_are_identical(name, packages):
    contents = {(ROOT / package / name).read_bytes().replace(b"\r\n", b"\n") for package in packages}
    assert len(contents) == 1, f"{name} 의 내용이 패키지마다 다릅니다."


@pytest.mark.parametrize("package", ALL)
def test_business_packages_do_not_import_each_other(package):
    others = "|".join(other for other in ALL if other != package)
    pattern = re.compile(rf"^\s*(?:from|import)\s+(?:my_project_archive\.trade_compliance_assistant\.|\.\.)(?:{others})\b", re.M)

    for path in (ROOT / package).glob("*.py"):
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_does_not_import_postgresql_implementation():

    for path in ROOT.rglob("*.py"):
        assert "trade_compliance_assistant_postgresql" not in re.sub(
            r"\"data\" / \"trade_compliance_assistant_postgresql\"", "", path.read_text(encoding="utf-8")), path.name


def test_ddl_only_creates_objects_in_the_trade_schema():
    found = statements(DDL_PATH.read_text(encoding="utf-8"))
    assert sum(item.startswith("CREATE TABLE") for item in found) == 16
    assert sum(item.startswith("CREATE SEQUENCE") for item in found) == 4

    with pytest.raises(ValueError):
        statements("DROP TABLE TRADE_COMPLIANCE_ASSISTANT.TC_COUNTRY;")

    with pytest.raises(ValueError):
        statements("CREATE TABLE IF NOT EXISTS TC_COUNTRY (X NUMBER);")   # 스키마 생략
