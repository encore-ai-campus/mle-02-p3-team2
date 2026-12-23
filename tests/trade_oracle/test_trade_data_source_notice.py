"""무역 4개 패키지의 데이터 출처·이용 조건 표시를 확인합니다.

화면은 Streamlit AppTest 로, 명령행은 실제 프로세스로 실행합니다. Controller·DB·API 를 호출하지 않습니다.
"""

import subprocess
import sys
from importlib import import_module

import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
ROOT = "trade_compliance_assistant"
SOURCE_URLS = ("data/15049722", "data/15130660", "data/15051179", "data/15076566", "flSeq=169130593", "law0015562022123119186KC")


# ==============================================================
# AppTest 안에서 패키지의 질문 화면만 렌더링
# ==============================================================
def form_app(package: str) -> None:
    from importlib import import_module

    view = import_module(f"trade_compliance_assistant.{package}.view.result_view")

    view.render_question_form("출처 확인")                                                                       # 네 패키지 모두 같은 질문 칸 (2026-12-22)


# ==============================================================
# 네 패키지가 같은 안내를 쓰고 원천 6종·이용 조건·지원 범위를 담는지 확인
# ==============================================================
CONFIRM_LINE = "- 세관장확인대상물품 (관세청 · 공공데이터포털 Open API, 수집일 기준) · 이용허락범위 제한 없음 · https://www.data.go.kr/data/15101589/openapi.do\n"


def shared_part(notice: str) -> str:
    return notice.replace(CONFIRM_LINE, "").replace("(7종)", "(6종)")                                         # simple_project_graph 에 먼저 넣은 수입 요건 출처는 빼고 비교


def test_four_packages_share_one_notice():
    notices = {shared_part(import_module(f"{ROOT}.{package}.config").DATA_SOURCE_NOTICE) for package in PACKAGES}
    assert len(notices) == 1
    notice = notices.pop()

    for expected in (*SOURCE_URLS, "공공누리 제1유형", "저작권법 제7조", "후원·보증을 받지 않았습니다", "(미확인)",
                     "한국 수입 관세율만", "380,216건", "2026-12-18"):
        assert expected in notice

    assert "674,545" not in notice and "12곳" not in notice


# ==============================================================
# 화면에 접힌 출처 영역이 하나 있고 안내 내용이 들어 있는지 확인
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_screen_has_collapsed_source_section(package):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_function(form_app, args=(package,), default_timeout=60).run()
    assert not app.exception
    sections = [item for item in app.expander if item.label == "데이터 출처 및 이용 조건"]
    assert len(sections) == 1 and not sections[0].proto.expanded
    text = " ".join(element.value for element in sections[0].markdown)

    for expected in (*SOURCE_URLS, "한국 수입 관세율만"):
        assert expected in text

    assert any("한국으로 수입하는 물품만 다루며" in element.value for element in app.caption)


# ==============================================================
# --sources 가 질문·접속 없이 같은 출처를 출력하고 질문이 없으면 사용법 오류인지 확인
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_cli_prints_sources_without_question(package):
    command = [sys.executable, "-m", f"{ROOT}.{package}.main"]
    shown = subprocess.run([*command, "--sources"], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert shown.returncode == 0, shown.stderr

    for expected in (*SOURCE_URLS, "한국 수입 관세율만"):
        assert expected in shown.stdout

    missing = subprocess.run(command, capture_output=True, timeout=120)
    assert missing.returncode == 2


def test_project_graph_notice_lists_customs_confirm_source():
    notice = import_module(f"{ROOT}.simple_project_graph.config").DATA_SOURCE_NOTICE
    assert CONFIRM_LINE in notice and "(7종)" in notice
