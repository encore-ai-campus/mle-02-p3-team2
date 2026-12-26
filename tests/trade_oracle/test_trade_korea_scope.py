"""한국 수입 전용 범위의 약속: FTA 는 한미 FTA 만, 수출·다른 나라는 세율을 조회하지 않는다고 안내.

rates_for 시험은 조회 문장 실행(select)과 원천 목록만 준비한 행으로 바꾸고, 행을 거르는 실제 코드를 그대로 부른다.
"""

import json
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest

BASE = "trade_compliance_assistant"
ROOT = Path(__file__).resolve().parents[2] / "src" / "trade_compliance_assistant"
PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
ONLY_KOREA = "이 서비스는 한국 수입 세율만 다뤄요. 수출 물품은 HS 6자리까지만 참고해 주세요."
CODES = ("A", "C", "F", "FUS1", "FCN1", "FRCCN1", "FID1")
POLICY = SimpleNamespace(tariff_sources=lambda artifacts, day: (artifacts, None, []), allowed=lambda *args: [],
                         korean_tariff_as_of=lambda artifact: None, signature=())


def module(package: str, name: str):
    return import_module(f"{BASE}.{package}.{name}")


def sql_rows() -> list[dict]:
    return [{"tariff_entry_id": number, "territory_code": "KOR", "hs6_code": "850440", "national_code_raw": "8504403090",
             "rate_kind_code": code, "agreement_label": None, "source_as_of": "20260101", "source_artifact_id": "A1",
             "component_no": None} for number, code in enumerate(CODES)]


def graph_rows() -> list[dict]:
    rates = [{"hs6_cd": "850440", "tariff_entry_id": number, "national_cd_raw": "8504403090", "rate_kind_cd": code,
              "sheet_no": 1, "row_no": number} for number, code in enumerate(CODES)]
    return [{"territory_code": "KOR", "name_ko": "이름", "name_en": "name", "source_as_of": "20260101", "source_key": "K",
             "source_artifact_id": "A1", "file_name": "f.xlsx", "code_names_json": json.dumps({"rate_kind_cd": {}, "usage_cd": {}}),
             "entry_constants_json": "{}", "component_constants_json": "{}", "rates_json": json.dumps(rates)}]


@pytest.mark.parametrize("package", PACKAGES)
def test_rates_for_keeps_only_the_us_fta(package, monkeypatch):
    repository = module(package, "repository.trade_repository").TradeRepository
    rows = graph_rows() if "graph" in package else sql_rows()
    monkeypatch.setattr(repository, "tariff_artifacts", lambda self, territories: {"KOR": ["A1"]})
    monkeypatch.setattr(repository, "select", lambda self, statement, parameters: rows)

    found = repository().rates_for(POLICY, ["KOR"], ["850440"])[("KOR", "850440")]

    assert sorted(rate["rate_kind_code"] for rate in found) == ["A", "C", "F", "FUS1"]


@pytest.mark.parametrize("package", PACKAGES)
def test_rate_kind_line_names_the_us_fta(package):
    view = module(package, "view.result_view")
    rates = [{"rate_kind": code} for code in ("A", "C", "F", "FUS1", "FUS2")]

    assert view.other_rate_kinds(rates) == ["한미 FTA 협정세율 · 미국산 물품, 원산지 증명이 있어야 적용"]


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize(("values", "question", "country"), [
    ({"gaps": ["수입국이 지정되지 않아 관세율을 조회하지 않았습니다."]}, "수출할 때 관세율은?", ""),
    ({"analysis": {"topics": ["tariff"], "importers": ["VNM"]}}, "베트남에 수출하면 관세율은?", ""),
    ({"analysis": {"topics": ["tariff"], "importers": ["VNM"]}, "gaps": [f"베트남 세율은 다루지 않아요. {ONLY_KOREA}"]},
     "베트남에 수출하면 관세율은?", "베트남"),
    ({"analysis": {"topics": ["tariff"], "importers": ["USA"]},
      "restrictions": [{"territory": "USA", "message": f"미합중국 세율은 다루지 않아요. {ONLY_KOREA}"}]}, "미국에 보내면 관세율은?", "미합중국"),
    ({"analysis": {"topics": ["tariff"], "importers": [], "unsupported_countries": ["태국"]}}, "태국에 수출하면 관세율은?", "태국"),
    ({"analysis": {"topics": ["tariff"], "importers": ["USA"], "unsupported_countries": ["태국"]},
      "restrictions": [{"territory": "USA", "message": f"미합중국 세율은 다루지 않아요. {ONLY_KOREA}"}]},
     "태국과 미국에 수출하면 관세율은?", "태국, 미합중국"),
])
def test_export_question_says_only_korean_import_rates(package, values, question, country):
    view = module(package, "view.result_view")
    result = {"analysis": {"topics": ["tariff"], "importers": []}, "question": question} | values

    assert view.missing_rate_text(result) == (f"{country} 세율은 다루지 않아요. " if country else "") + ONLY_KOREA


@pytest.mark.parametrize("package", PACKAGES)
@pytest.mark.parametrize("reason", ["NOT_USE", "NOT_SECURED"])
def test_other_territory_restriction_message(package, reason):
    usage = module(package, "service.data_usage_service")

    message = usage.tariff_restriction("미합중국", "USA", reason, "20261223", ["2026"])["message"]
    assert message == f"미합중국 세율은 다루지 않아요. {ONLY_KOREA}"


@pytest.mark.parametrize("package", PACKAGES)
def test_screen_title_and_notice_state_korean_import(package):
    title: str = (ROOT / package / "view" / "streamlit_app.py").read_text(encoding="utf-8")
    notice: str = (ROOT / package / "view" / "result_view.py").read_text(encoding="utf-8")

    assert 'render_question_form("한국 수입 품목분류·관세율 (' in title
    assert "한국으로 수입하는 물품만 다룹니다. FTA는 한미 FTA만 지원하며(협정세율은 참고용, 원산지 증명 필요) 원산지는 판정하지 않습니다." in notice


# ==============================================================
# 누락 안내도 같은 문장: 목록에 없는 나라가 여럿이면 한 줄로 묶음 (수입국 코드가 없어 DB 조회 전에 끝나는 경로)
# ==============================================================
@pytest.mark.parametrize("package", PACKAGES)
def test_tariff_gaps_use_the_same_notice(package):
    analysis = module(package, "service.question_analysis_service").QuestionAnalysis(
        topics=["tariff"], unsupported_countries=["태국", "영국"], hs_codes=["852351"])
    tariffs = module(package, "service.trade_search_service").TradeSearchService.tariffs

    assert tariffs(None, analysis, [], "20261223", {}) == ([], [f"태국, 영국 세율은 다루지 않아요. {ONLY_KOREA}"])
