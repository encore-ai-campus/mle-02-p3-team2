"""물품 설명: 말한 사실과 고른 번호의 조건만 남기는 검사, 말끝 바꾸기, 서식 전달, 표준품명 정리. 모델을 부르지 않습니다."""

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
                                          ("안에 종이가 들어 있고", "안에 종이가 들어 있음."), ("220V", "220V임."), ("식당에 팔 거예요", "식당에 팔 것임."),
                                          ("목이 둥글다", "목이 둥긂."), ("메리야스 편물이다", "메리야스 편물임."), ("무게가 가볍다", "무게가 가벼움."),
                                          ("물을 담는다", "물을 담음."), ("속을 채우지 않았다", "속을 채우지 않았음."), ("재질은 소다", "재질은 소다임.")])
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


# ==============================================================
# 고른 번호까지 이어지는 조건: 물품의 특성으로 인정하고, 말한 사실과 충돌할 때만 빼고 물음
# ==============================================================
tree_service = import_module(f"{BASE}.trade_candidate_tree_service")
SNACK = [("류", "코코아와 그 조제품"), ("호", "초콜릿과 코코아를 함유한 그 밖의 조제 식료품"), ("소호(국제 6자리)", "속을 채우지 않은 것"), ("세번(HSK 10자리)", "초콜릿과 초콜릿 과자")]


def snack(summary: str, name: str = "과자", said: str = "과자") -> list[dict]:
    return goods.describe([("form", f"물품은 {name}임.")], {}, name, said, goods.path_conditions(SNACK), summary)


def test_chosen_conditions_make_the_first_sentence():
    rows = snack("코코아를 함유한 조제 식료품으로서, 속을 채우지 않은 초콜릿 과자임.")
    assert rows == [{"field": "form", "text": "코코아를 함유한 조제 식료품으로서, 속을 채우지 않은 초콜릿 과자임.", "by": "class"}]


@pytest.mark.parametrize("summary", ["", "코코아 35%를 함유한 초콜릿 과자임.", "속을 채운 초콜릿 과자임.", "우유를 넣은 초콜릿 과자임.", "제1806호의 초콜릿 과자임.",
                                     "초콜릿 과자인지 확인이 필요함.", "조제 식료품임.", "초콜릿 과자예요.",
                                     "코코아를 함유한 조제 식료품 중 속을 채우지 않은 것 중 초콜릿 과자임."])
def test_unsupported_summary_is_replaced_by_the_official_names(summary):
    rows = snack(summary)
    assert rows[0] == {"field": "form", "text": "초콜릿 또는 코코아를 함유한 조제 식료품으로서, 속을 채우지 않은 초콜릿 과자임.", "by": "path"}
    assert not any(word in goods.description_text(rows) for word in ("35", "우유", "1806", "확인", "속을 채운"))


def test_a_limit_already_told_is_not_added_again():
    levels = goods.path_conditions([("호", "코코아를 함유한 조제 식료품"), ("중간 묶음", "기타[블록 모양ㆍ막대(bar) 모양의 것으로 한정한다]"),
                                    ("소호", "속을 채우지 않은 것"), ("세번", "초콜릿 과자")])
    told = "코코아를 함유한 조제 식료품으로서, 속을 채우지 않은 블록 모양의 초콜릿 과자임."
    assert goods.with_upper(told, levels) == told
    assert "막대(bar) 모양의" in goods.with_upper("코코아를 함유한 조제 식료품으로서, 속을 채우지 않은 초콜릿 과자임.", levels)


def test_other_uses_the_upper_name_and_repeated_names_once():
    names = [row["text"] for row in goods.path_conditions([("호", "가구(제9401호의 것은 제외한다)"), ("소호", "주방용 목제가구"), ("세번", "주방용 목제가구"), ("세번", "기타"), ("세번", "그 밖의 것")])]
    assert names == ["가구", "주방용 목제가구"]
    assert goods.describe([], {}, "선반", "선반", goods.path_conditions([("호", "가구"), ("소호", "주방용 목제가구"), ("세번", "기타")]))[0]["text"] == "선반으로서 주방용 목제가구임."


@pytest.mark.parametrize("name, names, sentence", [
    ("옷", ["티셔츠ㆍ싱글리트와 그 밖의 조끼(메리야스 편물이나 뜨개질 편물로 한정한다)", "면으로 만든 것", "티셔츠"], "옷으로서 면으로 만든 메리야스 편물이나 뜨개질 편물의 티셔츠임."),
    ("침대", ["그 밖의 가구와 그 부분품", "침실용 목제가구", "침대"], "침실용 목제가구로서, 침대임."),
    ("프라이팬", ["식탁용품ㆍ주방용품", "주철로 만든 것(법랑제의 것은 제외한다)"], "식탁용품ㆍ주방용품으로서, 주철로 만든 프라이팬임."),
    ("밥그릇", ["자기제의 식탁용품ㆍ주방용품", "식탁용품과 주방용품", "공기"], "밥그릇임. 자기제의 식탁용품ㆍ주방용품으로서, 공기임."),
    ("탈취제", ["실내용 방향(芳香) 조제품이나 탈취(脫臭) 조제품(종교적 의식에 사용되는 방향성 조제품을 포함한다)", "기타"], "실내용 방향(芳香) 조제품이나 탈취(脫臭) 조제품임."),
    ("과자", ["코코아를 함유한 조제 식료품", "기타[블록 모양ㆍ막대(bar) 모양의 것으로 한정한다]", "속을 채우지 않은 것", "초콜릿 과자"],
     "코코아를 함유한 조제 식료품으로서, 속을 채우지 않은 블록 모양ㆍ막대(bar) 모양의 초콜릿 과자임."),
    ("서랍", ["그 밖의 가구와 그 부분품", "부분품", "목재로 만든 것"], "가구의 부분품으로서, 목재로 만든 서랍임."),
    ("모터", ["전동기와 발전기", "그 밖의 다상 교류 전동기", "출력이 750와트를 초과하는 것", "출력이 75킬로와트 이하인 것"],
     "전동기 또는 발전기로서, 출력이 75킬로와트 이하인 모터임."),
])
def test_conditions_are_joined_as_one_natural_sentence(name, names, sentence):
    rows = goods.describe([], {}, name, name, goods.path_conditions([("호", text) for text in names]))
    assert rows[0]["text"] == sentence and " 중 " not in sentence


def test_a_sentence_already_told_by_the_first_one_is_not_repeated():
    rows = goods.describe([("material", "재질은 폴리에스터 100%임."), ("spec", "크기는 라지임.")], {}, "티셔츠", "폴리에스터 100% 티셔츠예요. 크기는 라지예요",
                          goods.path_conditions([("소호", "인조섬유로 만든 것"), ("세번", "티셔츠")]), "인조섬유인 폴리에스터 100%로 만든 티셔츠임.")
    assert [row["field"] for row in rows] == ["form", "spec"]


def test_only_clear_questions_about_the_goods_become_checks():
    asks = [tree_service.GoodsAsk(topic=topic, question=question) for topic, question in (
        ("한 봉지의 무게", "한 봉지는 몇 g 이에요?"), ("코코아 함량", "코코아는 몇 % 들어 있나요?"), ("번호", "1806.32 가 맞나요?"), ("세율", "관세율은 얼마예요?"), ("", "무엇이에요?"), ("재질", "면"))]
    assert tree_service.checked_asks(asks) == ["한 봉지의 무게: 한 봉지는 몇 g 이에요?", "코코아 함량: 코코아는 몇 % 들어 있나요?"]


def test_stated_volume_is_not_asked_again():
    said = "미국산 레드 와인 750mL 병입, 알코올 13%, 포도로 만든 비발포성 와인입니다. 품목번호와 관세율은?"
    asks = [tree_service.GoodsAsk(topic=topic, question=question) for topic, question in (
        ("용기", "와인이 들어있는 용기의 전체 용량(L)이 얼마인가요?"),
        ("포장", "한 병의 용량과 한 상자에 든 병이 몇 개인지 알려 주세요."),
        ("포도 종류", "어떤 품종의 포도로 만들었는지 알려 주세요."))]
    assert [line.partition(":")[0] for line in tree_service.checked_asks(asks, said)] == ["포장", "포도 종류"]
    assert len(tree_service.checked_asks(asks, "미국산 레드 와인, 알코올 13%입니다.")) == 3  # 용량을 말하지 않으면 남김


def edit_app() -> None:
    from importlib import import_module
    import streamlit as st
    view = import_module("trade_compliance_assistant.simple_project_graph.view.goods_description_view")
    st.write(view.render_goods_description({"description": [{"field": "form", "text": st.session_state["draft"], "by": "class"}]}, "과자", st.session_state["turn"], "same"))


def test_new_facts_update_the_draft_but_never_the_edited_text():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(edit_app)
    app.session_state["draft"], app.session_state["turn"] = "초콜릿 과자임.", "t1"
    assert app.run().text_area[0].value == "초콜릿 과자임."
    app.session_state["draft"], app.session_state["turn"] = "초콜릿 과자임. 무게는 90g임.", "t2"
    assert app.run().text_area[0].value == "초콜릿 과자임. 무게는 90g임." and not app.info        # 고치지 않았으면 새 초안
    app.text_area[0].set_value("내가 고친 글임.").run()
    app.session_state["draft"], app.session_state["turn"] = "초콜릿 과자임. 무게는 120g임.", "t3"
    assert app.run().text_area[0].value == "내가 고친 글임." and "120g" in app.info[0].value       # 고친 글은 그대로, 새 초안은 따로 보임
    app.button[0].click().run()
    assert not app.exception and app.text_area[0].value == "초콜릿 과자임. 무게는 120g임." and not app.info


def chosen_tree() -> dict:
    nodes = tree_service.build_nodes({"I1": ["1806"]}, {"1806": SNACK[1][1]}, [
        {"code": "180632", "parent": "1806", "name": SNACK[2][1]}, {"code": "1806321000", "parent": "180632", "name": SNACK[3][1]},
        {"code": "1806329000", "parent": "180632", "name": "기타"}])
    return tree_service.checked_tree(None, [{"item_id": "I1", "name": "과자", "stage": "HEADING"}], nodes, {}, "과자")


@pytest.mark.parametrize("condition, fact, found", [
    ("속을 채우지 않은 것", "땅콩 크림을 채운", ["속을 채우지 않은 것"]),
    ("속을 채우지 않은 것", "잼을 채운", []),                                    # 하지 않은 말
    ("가죽으로 만든 것", "땅콩 크림을 채운", []),                               # 고르지 않은 조건
])
def test_only_proven_conflicts_are_kept(condition, fact, found):
    row = {"item_id": "I1", "code": "1806321000", "verdict": "확인 필요", "fact": "", "quote": ""}
    conflicts = tree_service.path_conflicts(chosen_tree(), row, "땅콩 크림을 채운 초콜릿이에요", [tree_service.GoodsConflict(condition=condition, fact=fact)])
    assert [line["condition"] for line in conflicts] == found


@pytest.mark.parametrize("package", ["simple", "simple_graph", "simple_project", "simple_project_graph"])
def test_only_conflicts_are_asked_again(package):
    view = import_module(f"trade_compliance_assistant.{package}.view.result_view")
    row = {"code": "1806321000", "verdict": "확인 필요", "reason": "속을 채웠는지 알려 주세요.", "details": {}, "description": [{"field": "form", "text": "초콜릿 과자임.", "by": "class"}], "covers": ["material"]}
    asks = "\n".join(view.open_questions(row))
    assert "속을 채웠는지" not in asks and "재질" not in asks and "크기" in asks
    fitted = view.open_questions(row | {"asks": ["한 봉지의 무게: 한 봉지는 몇 g 이에요?"]})
    assert fitted == ["한 봉지의 무게: 한 봉지는 몇 g 이에요?"]                  # 물품에 맞춘 질문이 있으면 공통 질문은 쓰지 않음
    clash = "\n".join(view.open_questions(row | {"conflicts": [{"condition": "속을 채우지 않은 것", "fact": "땅콩 크림을 채운"}]}))
    assert "속을 채우지 않은 것" in clash and "땅콩 크림을 채운" in clash


def check_app(module: str, row: dict) -> None:
    from importlib import import_module
    import streamlit as st
    st.write(import_module(module).render_description_check(row, "k"))


@pytest.mark.parametrize("conflicts, first", [([], "True"), ([{"condition": "속을 채우지 않은 것", "fact": "땅콩 크림을 채운"}], "False")])
def test_a_conflicting_draft_goes_to_the_form_only_after_the_check(conflicts, first):
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_function(check_app, args=("trade_compliance_assistant.simple_project_graph.view.goods_description_view", {"conflicts": conflicts})).run()
    assert not app.exception and app.markdown[0].value.strip("`") == first and len(app.checkbox) == len(conflicts)

    if conflicts:
        assert app.checkbox[0].check().run().markdown[0].value.strip("`") == "True"
