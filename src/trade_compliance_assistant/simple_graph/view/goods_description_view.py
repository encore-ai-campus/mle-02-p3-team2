# 원본: simple_project_graph, sync_packages.py 로 복사
"""신고서와 사전심사 신청서에 옮길 물품 설명: 자동 작성한 글을 고치고 복사하는 칸.

모델과 DB 를 부르지 않습니다. 여기서 고친 글을 결과 화면이 서식 초안에 그대로 넘깁니다. 안내와 확인할 것은 이 칸에 넣지 않습니다.
"""

import streamlit as st  # 위젯
import streamlit.components.v2 as components  # 화면의 현재 글을 복사하는 버튼

from ..service.goods_description_service import describe, description_text, told_already
from ..service.trade_candidate_tree_service import DETAIL_FIELDS

COPY_CSS = """
button { font: inherit; width: 100%; padding: .45rem .75rem; border-radius: .5rem; cursor: pointer;
  color: var(--st-text-color); background: var(--st-background-color); border: 1px solid var(--st-border-color); }
button:hover { border-color: var(--st-primary-color); color: var(--st-primary-color); }
"""
# 글상자에서 고치는 중이어도 지금 보이는 글을 복사함. 브라우저가 막으면 실패했다고 알림
COPY_JS = """
export default function (component) {
  const { data, parentElement } = component;
  let button = parentElement.querySelector("button");
  if (!button) { button = document.createElement("button"); button.type = "button"; parentElement.appendChild(button); }
  button.textContent = "물품 설명 복사";
  button.onclick = async () => {
    const box = document.querySelector(".st-key-" + data.box + " textarea");
    let done = true;
    try { await navigator.clipboard.writeText(box ? box.value : data.text); } catch (error) { done = false; }
    button.textContent = done ? "복사했어요" : "복사하지 못했어요. 글을 직접 골라 복사해 주세요";
    setTimeout(() => { button.textContent = "물품 설명 복사"; }, 2000);
  };
}
"""

copy_button = components.component("trade_copy_description", css=COPY_CSS, js=COPY_JS)


# ==============================================================
# 자동 작성한 문장. 설명이 없는 예전 결과는 사용자가 한 말로 만듦
# ==============================================================
def goods_description(row: dict, item: str) -> list[dict]:
    return row.get("description") or describe([], row.get("details") or {}, item, "")


# ==============================================================
# 물품 설명 칸. same: 상담 차례가 바뀌어도 같은 물품·번호의 키. 반환: 지금 칸에 있는 글
#   새 사실로 초안이 바뀌면 고치지 않은 글만 바꾸고, 고친 글은 사용자가 누를 때만 바꿈
# ==============================================================
def render_goods_description(row: dict, item: str, key: str, same: str) -> str:
    sentences: list[dict] = goods_description(row, item)
    written: str = description_text(sentences)
    box: str = f"goods_text_{key}"
    kept: dict = st.session_state.setdefault("goods_kept", {})                  # {같은 물품·번호: 고친 글과 그때의 초안}. 칸이 잠시 사라져도 남음
    mine: dict = kept.get(same) or {}

    if box not in st.session_state:
        st.session_state[box] = mine["text"] if mine else written               # 새 사실로 초안이 바뀌어도 고친 글을 먼저 보임
    title, button = st.columns([3, 1], vertical_alignment="center")
    title.markdown("**물품 설명 자동 작성**")

    with button:
        copy_button(data={"box": box, "text": st.session_state[box]}, key=f"goods_copy_{key}")
    text: str = st.text_area("물품 설명", key=box, height=130, label_visibility="collapsed").strip()
    st.caption("알려 주신 사실과 고르신 번호의 분류 조건으로 쓴 초안이에요. 실제 물품과 다른 곳은 고쳐 주세요. 고친 글은 공식 서식에 그대로 들어가요.")

    if any(line["by"] == "said" for line in sentences if line["field"] != "form"):
        titles: list[str] = list(dict.fromkeys(DETAIL_FIELDS[line["field"]][0] for line in sentences if line["by"] == "said" and line["field"] != "form"))
        st.caption(f"업무용 문장으로 바꾸지 못해 하신 말씀을 거의 그대로 옮긴 부분: {', '.join(titles)}")

    if text == written:
        kept.pop(same, None)
    else:
        kept[same] = {"text": text, "draft": mine["draft"] if mine.get("text") == text else written}

        if kept[same]["draft"] != written:
            st.info(f"새로 알려 주신 내용으로 초안을 다시 썼어요. 고치신 글은 그대로 두었어요.\n\n새 초안: {written.replace('~', chr(92) + '~')}")
    # 늘 같은 자리에 두어, 글을 고친 뒤 아래 버튼을 누를 때 화면이 밀리지 않게 함
    st.button("자동 작성한 글로 바꾸기", key=f"goods_reset_{key}", disabled=text == written, on_click=st.session_state.__setitem__, args=(box, written))
    return text


# ==============================================================
# 설명에 쓴 고른 조건과 쓰지 않은 조건. 어느 단계의 품명인지 함께 보임
# ==============================================================
def condition_lines(row: dict, item: str) -> list[str]:
    text: str = description_text(goods_description(row, item))
    left: list[str] = [f"{line['label']} '{line['name']}' (알려 주신 사실과 어긋나 설명에 넣지 않음)" for line in
                       ({"label": "조건", "name": conflict["condition"]} for conflict in row.get("conflicts") or [])]
    return [f"{line['label']}: {line['name']}{'' if told_already(line['text'], text) else ' (설명에는 줄여 쓰거나 넣지 않음)'}"
            for line in row.get("conditions") or []] + left


# ==============================================================
# 말한 사실과 고른 조건이 어긋나면, 사용자가 설명을 확인해야 서식에 넣음. 반환: 서식에 넣어도 되는지
# ==============================================================
def render_description_check(row: dict, key: str) -> bool:
    if not row.get("conflicts"):
        return True
    return st.checkbox("물품 설명을 실제 물품과 견주어 확인했어요 (체크하면 서식 초안에 들어가요)", key=f"goods_checked_{key}")
