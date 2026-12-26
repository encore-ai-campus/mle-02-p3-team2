"""물품 설명: 말한 사실만 남기는 검사, 말끝 바꾸기, 서식 전달, 표준품명 정리. 모델을 부르지 않습니다."""

from importlib import import_module

import pytest

BASE = "trade_compliance_assistant.simple_project_graph.service"
goods = import_module(f"{BASE}.goods_description_service")
forms = import_module(f"{BASE}.trade_form_draft_service")
reference = import_module(f"{BASE}.trade_form_reference_service")

SAID = ("스테인리스 보온병이에요. HS 코드가 뭐예요?\n[사용자가 답한 사실]\n- 커피를 담아 따뜻하게 유지하는 데 써요\n- 용량은 500ml예요\n"
        "- 진공인지는 잘 모르겠어요\n- 전기는 쓰지 않아요\n- (뚜껑이 있나요?) 네\n- (유리인가요?) 아니요")
DETAILS = {"form": ["스테인리스 보온병"], "use": ["커피를 담아 따뜻하게 유지하는 데 써요"], "spec": ["용량은 500ml예요"]}


def written(field: str, text: str) -> list[dict]:
    return goods.describe([(field, text)], DETAILS, "스테인리스 보온병", SAID)


@pytest.mark.parametrize("field, text", [("use", "커피를 담아 따뜻하게 유지하는 데 사용됨."), ("spec", "용량은 500ml임."), ("material", "재질은 스테인리스임."),
                                         ("use", "전기는 사용하지 않음."), ("spec", "뚜껑이 있음.")])
def test_sentences_made_of_said_facts_are_kept(field, text):
    assert {"field": field, "text": text, "by": "model"} in written(field, text)


@pytest.mark.parametrize("field, text", [
    ("form", "진공 단열 구조의 보온병임."),                                   # 모른다고 한 사실
    ("form", "유리 보온병임."),                                              # 아니라고 한 질문의 낱말
    ("use", "전기를 사용함."),                                               # 아니라고 한 사실을 그렇다고 씀
    ("spec", "용량은 750ml임."),                                             # 다른 숫자
    ("material", "재질은 STS304 스테인리스임."),                              # 말하지 않은 규격
    ("form", "제9617호에 분류되는 보온병임."), ("form", "품목번호는 9617임."),     # 분류 판단
    ("spec", "용량은 확인이 필요함."), ("use", "용도를 알려 주세요."), ("use", "커피를 담아 써요."),   # 안내, 질문, 말투
])
def test_guidance_judgment_and_unsaid_facts_are_left_out(field, text):
    rows = written(field, text)
    assert text not in [row["text"] for row in rows] and not any(word in goods.description_text(rows) for word in ("진공", "750", "STS", "9617", "확인"))


def test_said_words_fill_the_place_of_a_rejected_sentence():
    rows = written("use", "진공으로 커피를 보관함.")
    assert {"field": "use", "text": "커피를 담아 따뜻하게 유지하는 데 씀.", "by": "said"} in rows


def test_a_fact_missing_from_the_sentences_is_added():
    details = {"spec": ["길이는 20cm예요", "건전지는 안 들어가요"]}
    rows = goods.describe([("spec", "크기는 길이 20cm임."), ("spec", "특이사항은 건전지는 안 들어감.")], details, "장난감", "길이는 20cm예요. 건전지는 안 들어가요")
    assert goods.description_text(rows) == "장난감임. 크기는 길이 20cm임. 건전지는 안 들어감."


@pytest.mark.parametrize("text, formal", [("플라스틱으로 만들었어요", "플라스틱으로 만들었음."), ("손으로 만들어요", "손으로 만듦."), ("냄새를 없애요", "냄새를 없앰."),
                                          ("손으로 밀어 움직여요", "손으로 밀어 움직임."), ("병에 담깁니다", "병에 담김."), ("부엌에서 쓰는", "부엌에서 쓰는 것임."),
                                          ("안에 종이가 들어 있고", "안에 종이가 들어 있음."), ("220V", "220V임."), ("식당에 팔 거예요", "식당에 팔 것임.")])
def test_spoken_endings_become_document_endings(text, formal):
    assert goods.formal(text) == formal


def test_edited_text_goes_to_the_matching_boxes_and_deleted_facts_do_not_return():
    rows = written("use", "커피를 담아 따뜻하게 유지하는 데 사용됨.")
    fields = goods.sentence_fields("스테인리스 보온병임. 커피와 차를 담아 따뜻하게 유지하는 데 사용됨.\n용량은 0.5L임.", rows)
    source = forms.GoodsSource(item="보온병", code="9617001000", verdict="맞음", details=DETAILS | {"material": ["스테인리스"]}, description=fields)
    ruling = {row.key: row for row in forms.build_draft(forms.RULING, source).entries}
    declaration = {row.key: row for row in forms.build_draft(forms.DECLARATION, source).entries}

    assert ruling["d2"].value == "스테인리스 보온병임." and "커피와 차" in ruling["d3"].value and "0.5L" in ruling["spec"].value
    assert ruling["d4"].state == declaration["material"].state == forms.NEEDED   # 지운 재질 문장은 되살리지 않음
    assert "커피와 차" in declaration["model"].value and "500ml" not in declaration["model"].value
    assert forms.build_draft(forms.RULING, source).appendix[0][0] == "물품 설명"


def test_standard_items_become_questions_not_facts():
    items = [{"name": "데크", "title": "목재", "specs": [{"name": "재질", "values": ["멜바우", "기타"]}]}, {"name": "몰딩", "title": "목재", "specs": []}]
    asks = reference.standard_questions(items)
    assert "데크, 몰딩" in asks[0] and asks[1] == "관세청 표준 규격 항목: 재질" and "멜바우" not in "".join(asks)
    assert "공공누리 제1유형" in reference.standard_lines(items)[-1] and reference.standard_lines([]) == [] and reference.standard_items("961700") == []


def test_rates_are_empty_when_the_code_is_short_or_the_db_is_unreachable(without_db):
    assert reference.korean_rate_rows("6911") == [] and reference.korean_rate_rows("6911102000") == []
