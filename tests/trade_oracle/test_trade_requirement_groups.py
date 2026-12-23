"""수입 요건 문구: 승인 기관만 다른 줄은 요건 하나로 센다 (네 패키지 공통)."""

from importlib import import_module

import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
ELECTRIC = "전기용품 및 생활용품 안전관리법"


# ==============================================================
# 10자리·법령·기관 하나를 조회 결과 줄 모양으로 만듦
# ==============================================================
def row(agency: str, law_cd: str = "23", law: str = ELECTRIC, doc: str = "요건확인서", hs_cd: str = "8517130000") -> dict:
    return {"hs_cd": hs_cd, "law_cd": law_cd, "law_nm": law, "agency_cd": agency, "agency_nm": agency, "doc_nm": doc,
            "start_date": "20260101"}


@pytest.mark.parametrize("package", PACKAGES)
def test_agencies_of_one_requirement_are_counted_once(package):
    view = import_module(f"trade_compliance_assistant.{package}.view.result_view")
    items = [row(name) for name in ("가", "나", "다", "라", "마")] + [row("연", "39", "전파법", "인증확인서")]

    assert view.requirement_summary({"checked": 1, "total": 1, "items": items}) == (
        f"수입 요건 2개 · {ELECTRIC} 「요건확인서」(승인 기관 5곳 중 1곳: 가, 나, 다, 라, 마) · 전파법 「인증확인서」(연)")


@pytest.mark.parametrize("package", PACKAGES)
def test_agencies_that_differ_by_national_code_are_not_called_one_of_n(package):
    view = import_module(f"trade_compliance_assistant.{package}.view.result_view")
    items = [row("가"), row("나", hs_cd="8517180000")]
    many = [row(f"기관{number}") for number in range(7)]

    assert "10자리 번호마다 달라요, 모두 2곳: 가, 나" in view.requirement_summary({"checked": 2, "items": items})
    assert "승인 기관 7곳 중 1곳: 기관0, 기관1, 기관2, 기관3, 기관4 외 2곳" in view.requirement_summary({"checked": 1, "items": many})
