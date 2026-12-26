"""공식 서식 초안: 칸 대응 규칙, PDF 생성, 네 패키지 화면. 모델·DB 를 부르지 않습니다."""

from dataclasses import replace
from importlib import import_module

import pymupdf
import pytest

PACKAGES = ("simple", "simple_graph", "simple_project", "simple_project_graph")
BASE = "trade_compliance_assistant"
forms = import_module(f"{BASE}.simple_project_graph.service.trade_form_draft_service")
pdfs = import_module(f"{BASE}.simple_project_graph.service.trade_form_pdf_service")

SOURCE = forms.GoodsSource(item="도자기 그릇", code="6912001090", verdict="맞음",
                           details={"material": ["도자기로 만들었어요"], "use": ["음식을 담아 먹는 데 써요"]},
                           opinion="검토 후보 6912.00-1090. 관세청이 확정한 번호가 아닙니다.", questions=["제조공정을 알려 주세요."])


def has_forms() -> bool:
    try:
        for relative in [*(found[0] for found in pdfs.TEMPLATES.values()), *pdfs.HWPX_FILES.values()]:
            pdfs.form_file(relative)
    except pdfs.FormMissing:
        return False
    return True


needs_forms = pytest.mark.skipif(not has_forms(), reason="공식 서식 원본이 없음 (TRADE_FORM_DIR)")


def values(kind: str, source) -> dict:
    return {row.key: row for row in forms.build_draft(kind, source).entries}


def test_only_said_facts_are_filled_and_the_rest_need_checking():
    found = values(forms.RULING, SOURCE)
    assert found["code"].value == "6912.00-1090" and found["code"].state == forms.FILLED
    assert found["d3"].value == "음식을 담아 먹는 데 써요" and "도자기로 만들었어요" in found["d4"].value
    assert all(found[key].state == forms.NEEDED and not found[key].value for key in ("spec", "model", "origin", "price", "d5"))


@pytest.mark.parametrize("change", [{"verdict": "확인 필요"}, {"verdict": "불일치"}, {"code": "691200"}])
def test_uncertain_number_is_not_written_in_the_number_box(change):
    for kind in (forms.RULING, forms.DECLARATION):
        row = values(kind, replace(SOURCE, **change))["code"]
        assert not row.value and row.state == forms.NEEDED


def test_declaration_leaves_english_name_blank():
    found = values(forms.DECLARATION, SOURCE)
    assert not found["name_en"].value and found["material"].value == "도자기로 만들었어요"


@needs_forms
@pytest.mark.parametrize("kind, form_pages", [(forms.RULING, 2), (forms.DECLARATION, 1)])
def test_pdf_keeps_every_long_line(kind, form_pages):
    long = [f"긴 설명 {number}번째 문장이에요. 재질과 쓰임을 자세히 적었어요." for number in range(60)]
    pdf = pdfs.render_pdf(forms.build_draft(kind, replace(SOURCE, details={"material": long, "use": long})))
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        text = "".join(page.get_text() for page in document).replace("\n", "").replace(" ", "")
        assert len(document) > form_pages and "별지참조" in text
    assert "긴설명59번째" in text and "관세청이확정한것이아니에요" in text
    assert len(pdfs.preview_images(pdf, 50)) > form_pages


@pytest.mark.parametrize("package", PACKAGES)
def test_selected_card_offers_preview_copy_and_download(package, without_db):
    from streamlit.testing.v1 import AppTest

    from test_trade_candidate_tree import SOURCE as SAID, group_case, review_plan, selected_app, tree_service

    tree, case = group_case()
    selected = {"I1": "6912001020"}
    review = tree_service.checked_review(review_plan(verdict="맞음"), tree | {"selected": selected}, selected, SAID)
    done = tree_service.apply_selection(case, tree | {"selected": selected}, review)
    app = AppTest.from_function(selected_app, args=(f"{BASE}.{package}.view.result_view",), default_timeout=90)
    app.session_state["result"] = {"question": "그릇이에요", "status": "ANSWERED", "seconds": 1.0, "badge": "C", "gaps": [], "classification": done,
                                   "answer": tree_service.review_answer(done), "hs_candidates": tree_service.review_rows(done), "national_codes": {},
                                   "analysis": {"topics": ["classification"], "importers": [], "unsupported_countries": []},
                                   "choices": {"facts": ["도자기로 만들었어요"], "case": case}}
    app.run()
    assert not app.exception and not app.code                                   # 서식은 버튼을 눌러야 팝업으로 열림
    press = lambda: next(button for button in app.button if button.label == "공식 서식 작성").click().run()
    press()
    assert not app.exception and "품목분류 사전심사 신청서·물품설명서 초안" in app.code[-1].value
    app.toggle(key=next(toggle.key for toggle in app.toggle if toggle.key.startswith("form_pdf_"))).set_value(True)
    press()
    assert not app.exception and not app.error
    if has_forms():
        assert app.get("download_button")
    else:                                                                       # 원본이 없으면 받는 곳만 알리고 화면은 유지
        assert any("law.go.kr" in box.value for box in app.info) and app.code


@needs_forms
def test_hwpx_keeps_the_original_and_adds_only_the_draft():
    import io
    import zipfile
    import xml.etree.ElementTree as ET

    hwpx = import_module(f"{BASE}.simple_project_graph.service.trade_form_hwpx_service")
    source = replace(SOURCE, item="도자기 <그릇> & 접시")
    data = hwpx.render_hwpx(forms.build_draft(forms.RULING, source))
    text_of = lambda root: [node.text or "" for node in root.iter("{http://www.hancom.co.kr/hwpml/2011/paragraph}t")]

    with zipfile.ZipFile(pdfs.form_file(pdfs.HWPX_FILES[forms.RULING])) as old, zipfile.ZipFile(io.BytesIO(data)) as new:
        assert new.testzip() is None and [i.filename for i in new.infolist()] == [i.filename for i in old.infolist()]
        assert new.infolist()[0].filename == "mimetype" and new.infolist()[0].compress_type == zipfile.ZIP_STORED
        before = text_of(ET.fromstring(old.read(hwpx.SECTION)))
        after = "\n".join(text_of(ET.fromstring(new.read(hwpx.SECTION))))
    assert all(line.replace("□ 수입", "■ 수입") in after for line in before)          # 원본 글은 그대로
    for value in ("도자기 <그릇> & 접시", "6912.00-1090", "음식을 담아 먹는 데 써요", "제조공정을 알려 주세요.", forms.NOTICE):
        assert value in after
    assert after.index("3. 기능 및 용도") < after.index("음식을 담아 먹는 데 써요") < after.index("4. 성분")

    with pytest.raises(ValueError):
        hwpx.render_hwpx(forms.build_draft(forms.DECLARATION, SOURCE))


def test_basis_separates_checked_unchecked_and_conflicting_conditions():
    from test_trade_candidate_tree import group_case

    basis = import_module(f"{BASE}.simple_project_graph.service.trade_form_basis_service")
    tree, _ = group_case()
    tree = tree | {"questions": [{"id": "Q1", "component": "I1", "text": "어떤 재질인가요?", "multi": False, "parent": "", "parent_option": 0,
                                  "options": [{"fact": "도자기예요", "codes": ["6912"], "quote": ""}, {"fact": "플라스틱이에요", "codes": ["3924"], "quote": ""}]}],
                   "picks": {"Q1": [0]}}
    row = {"item_id": "I1", "code": "6912001020", "verdict": "맞음", "reason": "", "fact": "", "quote": "", "alternatives": []}
    found = basis.build_basis(tree, row, "그릇", None)
    levels = {level.label: level for level in found.levels}
    assert levels["호"].status == basis.CONFIRMED and levels["세번(HSK 10자리)"].status == basis.CHOSEN
    assert found.questions == [] and "신청인이 선택한 조건" in basis.opinion(found)                         # 번호를 고르며 인정한 조건은 다시 묻지 않음
    assert any("읽지 못해" in line for line in found.missing)

    wrong = basis.build_basis(tree | {"picks": {"Q1": [1]}}, row, "그릇", None)
    assert {level.label: level.status for level in wrong.levels}["호"] == basis.CONFLICT
    skipped = basis.build_basis(tree | {"picks": {"Q1": "모름"}}, row, "그릇", None)
    assert skipped.questions == [] and skipped.levels[1].status == basis.CHOSEN                      # 번호를 고르며 정해진 갈림


@pytest.mark.parametrize("kind", [forms.RULING, forms.DECLARATION])
def test_only_the_ruling_form_carries_the_long_grounds(kind):
    source = replace(SOURCE, appendix=[("분류 체계와 단계별 조건", ["[확인됨] 호 6912: 도자제 식탁용품"])])
    text = forms.draft_text(forms.build_draft(kind, source))
    assert ("분류 체계와 단계별 조건" in text) == (kind == forms.RULING)
    assert ("확인할 것:" in text) == (kind == forms.RULING)


# CLIP 바로가기: 상세정보는 10자리일 때만, 호 해설은 적용 연도와 함께
def test_clip_links_follow_code_length():
    from trade_compliance_assistant.simple_project_graph.service.trade_form_reference_service import clip_links

    full = clip_links("1806.32-1000", 2026)
    assert full["detail"].endswith("openULS0201007Q.do?cntyCd=KR&searchVal=1806321000")
    assert "searchVal=1806321000&aplyYy=2026" in full["note"] and "tabTpcd=3" in full["note"]
    assert set(clip_links("180632", 2026)) == {"note"}
    assert clip_links("", 2026) == {}


# 원본 서식이 없거나 다른 판이면 PDF 를 만들지 않고 받는 곳을 알림 (팀 저장소 상황)
@pytest.mark.parametrize("content", [None, b"old edition"])
def test_missing_or_other_edition_form_is_reported(tmp_path, monkeypatch, content):
    from trade_compliance_assistant.simple_project_graph.service import trade_form_pdf_service as pdf

    relative = pdf.TEMPLATES[pdf.RULING][0]
    if content is not None:
        (tmp_path / relative).parent.mkdir(parents=True)
        (tmp_path / relative).write_bytes(content)
    monkeypatch.setenv("TRADE_FORM_DIR", str(tmp_path))
    with pytest.raises(pdf.FormMissing, match="law.go.kr"):
        pdf.form_file(relative)
