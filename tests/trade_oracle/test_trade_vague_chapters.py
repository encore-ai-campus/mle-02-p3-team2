"""이름만으로 내용을 알 수 없는 류는 모델이 류를 안 골라도 호 목록에 늘 넣습니다 (네 패키지)."""

from importlib import import_module

import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")


@pytest.mark.parametrize("package", PACKAGES)
def test_only_chapters_named_after_nothing_specific_are_always_listed(package):
    tree = import_module(f"trade_compliance_assistant.{package}.service.trade_candidate_tree_service")
    assert [code for code, name in tree.CHAPTER_NAMES.items() if tree.VAGUE_CHAPTER.search(name)] == ["83", "96"]
