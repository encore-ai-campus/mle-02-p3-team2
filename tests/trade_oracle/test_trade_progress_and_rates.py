"""화면 로딩 표시와 관세율 안내: 실제 화면 함수와 순수 함수를 그대로 실행 (가짜 객체·모델·DB 호출 없음)."""

from importlib import import_module
from pathlib import Path

import pytest

BASE = "trade_compliance_assistant"
PACKAGES = ["simple", "simple_graph", "simple_project", "simple_project_graph"]
guide = import_module(f"{BASE}.simple_project_graph.service.trade_rate_guide_service")
view = import_module(f"{BASE}.simple_project_graph.view.result_view")

# 2026-12-26 DB 에서 읽은 값과 같은 모양의 세율 행
NAMES = {"A": "기본세율", "C": "WTO협정세율", "FUS1": "한ㆍ미 FTA 협정세율(선택1)", "R": "최빈국특혜관세", "U": "북한산", "P3": "할당관세(수입전량)",
         "L": "조정관세", "T1": "특별긴급관세(물량기준)", "W1": "농림축산물양허관세(추천)", "W2": "농림축산물양허관세(미추천)"}


def rows(code: str = "9403910000", **values: str) -> list[dict]:
    return [{"national_code": code, "rate_kind": kind, "rate_kind_name": NAMES.get(kind), "value": value, "validity": "CONFIRMED",
             "valid_start": "20260101", "valid_end": "20261231", "source_as_of": "20260211"} for kind, value in values.items()]


# ==============================================================
# 예상 적용 세율: 관세법 제50조 순서. FTA 0% 같은 가장 낮은 값을 고르지 않음
# ==============================================================
@pytest.mark.parametrize(("values", "expected"), [
    ({"A": "종가 8%", "C": "종가 13%", "FUS1": "종가 0%", "R": "종가 0%", "U": "종가 0%"}, ("A", "8%")),
    ({"A": "종가 8%", "C": "종가 6.5%", "FUS1": "종가 0%"}, ("C", "6.5%")),
    ({"A": "종가 27%", "C": "종가 27%"}, ("A", "27%")),
    ({"A": "종가 8%", "FUS1": "종가 0%"}, ("A", "8%")),
    ({"A": "종가 5%", "W1": "종가 5%", "W2": "종가 513%"}, None),
    ({"A": "종가 30%", "W2": "종가 40%"}, None),
    ({"A": "종가 8%", "C": "종가 6.5%", "P3": "종가 0%"}, None),
    ({"A": "종가 8%", "C": "종가 13%", "L": "종가 50%"}, None),
    ({"A": "종가 8%", "X9": "종가 1%"}, None),
    ({"A": "종량 100원/kg", "C": "종가 13%"}, None),
    ({"FUS1": "종가 0%"}, None),
])
def test_expected_rate_follows_the_law_not_the_lowest_value(values, expected):
    found = guide.rate_guide(rows(**values))
    assert (found.expected and (found.expected.kind, found.expected.value)) == expected
    assert found.reason and len(found.others()) == len(values) - bool(expected)


def test_missing_information_is_not_decided():
    assert guide.rate_guide([]).expected is None
    assert guide.rate_guide(rows(A="종가 8%") + rows("9403999000", A="종가 8%")).expected is None
    assert guide.rate_guide([row | {"validity": "START_UNKNOWN"} for row in rows(A="종가 8%")]).expected is None
    unclear = guide.rate_guide(rows(A="종가 50%", W1="종가 50%", W2="종가 135%"))
    assert "추천" in unclear.reason and all("먼저 적용될 수 있음" in line.condition for line in unclear.lines if line.kind.startswith("W"))
    onion = guide.rate_guide(rows(A="종가 50%", FUS1="종가 0%", FUS8="종가 135%", W1="종가 50%"))
    assert all("어느 선택" in line.condition for line in onion.lines if line.kind.startswith("FUS"))
    fta = next(line for line in guide.rate_guide(rows(A="종가 8%", FUS1="종가 0%")).lines if line.kind == "FUS1")
    assert "미국" in fta.condition and "원산지증빙서류" in fta.condition and "신청" in fta.condition and "높으면 적용하지 않음" in fta.condition


# 관세법 제50조(2026-10-02 시행)와 FTA 관세특례법 제5·6·8조(2026-01-02 시행)에서 화면에 꼭 있어야 하는 조건
def test_guide_keeps_the_conditions_of_the_current_law():
    assert guide.rate_guide(rows(A="종가 8%", I="종가 20%")).expected is None                      # 덤핑방지관세 자료가 있으면 정하지 않음
    assert "덤핑방지관세" in guide.rate_guide(rows(A="종가 8%")).reason and "확인이 필요" in guide.GENERAL  # 자료에 없어도 대상일 수 있음
    assert "1번 세율은 FTA 협정세율보다 먼저" in guide.PRIORITY and "수입신고 수리 전까지" in guide.PRIORITY and "대통령령" in guide.PRIORITY
    assert guide.PRIORITY.count("https://www.law.go.kr/") == 2


def rate_app() -> None:
    from importlib import import_module
    import streamlit as st
    module = import_module("trade_compliance_assistant.simple_project_graph.view.result_view")
    module.render_figures({}, {"code": "9403910000"}, st.session_state["rates"], False)
    module.render_duties(st.session_state["rates"], False)


def test_rates_are_shown_apart_and_never_summed():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(rate_app, default_timeout=60)
    app.session_state["rates"] = rows(A="종가 8%", C="종가 13%", FUS1="종가 0%", R="종가 0%")
    app.run()
    assert not app.exception
    shown = "\n".join(block.value for block in [*app.markdown, *app.caption, *app.info])
    assert "예상 적용 세율" in shown and "### :green[8%] 기본세율" in shown and "참고 세율" in shown and "서로 더하지 않아요" in shown and "제50조" in shown
    frame = app.dataframe[0].value
    assert list(frame["구분"]) == ["예상 적용", "참고", "참고", "참고"] and frame["적용 조건"].str.len().min() > 5
    app.session_state["rates"] = rows(A="종가 5%", W1="종가 5%", W2="종가 513%")
    app.run()
    shown = "\n".join(block.value for block in [*app.markdown, *app.caption])
    assert "조건 확인 필요" in shown and ":green[" not in shown and "예상 적용" not in set(app.dataframe[0].value["구분"])


# ==============================================================
# 로딩 막: 실제 단계 이름마다 쉬운 문구, 퍼센트 없음, 실패해도 걷힘
# ==============================================================
def test_every_real_step_has_a_plain_text():
    steps = []
    for package in ("simple_project", "simple_project_graph"):
        steps += import_module(f"{BASE}.{package}.service.trade_workflow_service").STEP_LABELS.values()
    steps += ["질문 분석 중", "관세청 품목분류 고시 검색 중", "결정 간 관계 탐색 중", "관세율표 규정(류 → 주 → 호) 확인 중", "품목번호 후보 확인 중",
              "국가별 관세율 확인 중", "답변 생성 및 검증 중"]
    known = {text for _, text in view.WORK_TEXTS}
    assert all(view.work_text(step, False) in known for step in steps)
    assert view.work_text("입력 가드레일 (Guardrails) · 질문 분석 함께 시작", False).startswith("안전성 검사")
    assert view.work_text("답변 작성 + 근거 자료 가드레일 (Answer Agent)", False).startswith("답변을 작성")
    assert view.work_text("규정 탐색: 류 → 부·류의 주 → 호 (Rule Agent · LLM)", True) == view.REVIEW_TEXT_SHOWN
    assert view.work_text("관세청 품목분류 고시·해석 규정 검색 (Retrieval · 키워드+벡터)", True) != view.REVIEW_TEXT_SHOWN


def cover_app() -> None:
    from importlib import import_module
    import streamlit as st
    module = import_module("trade_compliance_assistant.simple_project_graph.view.result_view")
    board = module.StepBoard(st.status("t"), module.WorkCover(st.empty(), "main", "시작"))
    board("답변 작성 + 근거 자료 가드레일 (Answer Agent)")
    if st.session_state["ends"] is not None:
        board.finish(ok=st.session_state["ends"])


@pytest.mark.parametrize("ends", [None, True, False])
def test_cover_is_shown_while_working_and_removed_after(ends):
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(cover_app, default_timeout=60)
    app.session_state["ends"] = ends
    app.run()
    assert not app.exception
    covers = [block.proto.body for block in app.get("html") if "<div class='work-cover'" in block.proto.body]
    assert len(covers) == (ends is None) and not any("%<" in body for body in covers)


@pytest.mark.parametrize("package", PACKAGES)
def test_screens_use_the_same_cover_and_fill_details_last(package):
    folder = Path(view.__file__).parents[2] / package / "view"
    app = (folder / "streamlit_app.py").read_text(encoding="utf-8")
    assert "WorkCover(" in app and app.index("render_followup_input(choosing") < app.index("fill_details(details)")
    tree = (folder / "candidate_tree_view.py").read_text(encoding="utf-8")
    assert "WorkCover(" in tree and "cover.close()" in tree


# ==============================================================
# 상세 항목 조회: 같은 값은 한 번만 부르고, 실패는 다시 조회를 누를 때만 다시 부름
# ==============================================================
def load_app() -> None:
    from importlib import import_module
    import streamlit as st
    module = import_module("trade_compliance_assistant.simple_project_graph.view.result_view")

    def read(value):
        st.session_state["calls"] = st.session_state.get("calls", 0) + 1
        return value if value is not None else open("/no/such/file")

    module.load_detail("rates", "1", lambda: read([1]))
    module.load_detail("standards", "1", lambda: read([]))
    module.load_detail("reference", "1", lambda: read(None))
    st.button("다시", on_click=module.forget_failed, args=("1",))


def test_details_are_read_once_and_failures_wait_for_a_retry():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(load_app, default_timeout=60).run()
    states = {name: state for (name, _), (state, _) in app.session_state["detail_loads"].items()}
    assert states == {"rates": "조회 완료", "standards": "조회 결과 없음", "reference": "조회 실패"}
    app.run()
    assert app.session_state["calls"] == 3
    app.button[0].click().run()
    assert app.session_state["calls"] == 4
