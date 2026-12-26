"""의사결정 트리 화면: 후보 계층을 탐색기 Tree View 처럼 펼쳐 비교하고, 라디오 버튼으로 검토할 번호 하나를 고릅니다.

펼치고 접는 것은 화면(JavaScript)에서만 처리하고, 고르면 st.fragment 만 다시 그립니다(Workflow·DB·모델 호출 없음).
물품 정보와 질문은 화면 맨 아래 입력창 하나로 받습니다. 모델을 부르는 것은 입력창에 쓴 말과 '이 번호로 정리하기'뿐입니다.
"""

import streamlit as st
import streamlit.components.v2 as components

from ..controller.trade_graph_controller import answer_tree_question
from ..model.candidate_tree_model import CandidateTree
from ..model.classification_state_model import ClassificationCase
from ..service.hs_code_util import masked_code
from ..service.trade_candidate_tree_service import DONT_KNOW, hierarchy, is_asking, told_facts
from ..service.trade_followup_service import remember_answer
from .result_view import (CHAT_TURNS, RULE_MAX_FOLLOWUPS, ScreenResult, followups_used, markdown_text, new_consultation, queue_choices,
                          render_previous_answer, render_user_turn, run_caption, tree_run)

# 화면 글은 모두 textContent 로만 넣음 (모델·DB 글을 HTML 로 해석하지 않음)
TREE_CSS = """
.dt { font-family: var(--st-font, sans-serif); color: var(--st-text-color); border: 1px solid rgba(128,128,128,.28); border-radius: 14px; padding: 14px 16px; }
.dt-code { color: #0f7b3e; font-size: 1.3rem; font-weight: 700; }
.dt-note { font-size: .8rem; opacity: .65; }
.dt-item { font-weight: 700; margin: 12px 0 4px; border-top: 1px solid rgba(128,128,128,.22); padding-top: 12px; }
ul { list-style: none; margin: 0; padding: 0 0 0 8px; }
ul ul > li { position: relative; padding-left: 20px; }
ul ul > li::before { content: ""; position: absolute; left: 4px; top: 0; bottom: 0; border-left: 1.5px solid rgba(128,128,128,.4); }
ul ul > li::after { content: ""; position: absolute; left: 4px; top: 15px; width: 12px; border-top: 1.5px solid rgba(128,128,128,.4); }
ul ul > li:last-child::before { bottom: auto; height: 15px; }
.dt-row { display: flex; align-items: baseline; gap: 6px; padding: 3px 6px; border-radius: 6px; line-height: 1.5; }
.dt-row:hover { background: rgba(128,128,128,.12); }
.dt-row.picked { background: rgba(15,123,62,.15); }
.dt-fold { width: 22px; height: 22px; flex: none; align-self: center; font-size: 1rem; line-height: 1; padding: 0; color: #0f7b3e; cursor: pointer;
  border: 1.5px solid #0f7b3e; border-radius: 5px; background: transparent; }
span.dt-fold { border: 0; cursor: default; }
.dt-fold:hover, .dt-more:hover { background: rgba(15,123,62,.18); }
.dt-more { border: 1px solid #0f7b3e; border-radius: 999px; background: transparent; color: #0f7b3e; font: inherit; font-size: .8rem;
  padding: 0 10px; cursor: pointer; white-space: nowrap; }
.dt-row input { flex: none; margin: 0; accent-color: #0f7b3e; cursor: pointer; align-self: center; }
.dt-gap { width: 13px; flex: none; }
.dt-name { flex: 1; display: flex; flex-wrap: wrap; align-items: baseline; column-gap: 14px; cursor: pointer; }
.dt-label { min-width: 14em; }
.picked .dt-label, .dt-group { font-weight: 700; }
.dt-codes { font-size: .88rem; opacity: .7; font-variant-numeric: tabular-nums; }
.dt-hint { font-size: .8rem; opacity: .65; padding: 1px 0 1px 30px; }
"""

TREE_JS = """
export default function ({ data, parentElement, setTriggerValue }) {
  const state = parentElement.__tree || (parentElement.__tree = { open: new Set() });
  let root = parentElement.querySelector(".dt");
  if (!root) {
    root = document.createElement("div"); root.className = "dt"; parentElement.appendChild(root);
    if (data.focus) setTimeout(() => root.scrollIntoView({ block: "center" }), 300);   // 다시 찾은 트리는 처음 그릴 때 한 번 그 자리로 옮김
  }

  const make = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const toggle = (key) => { state.open.has(key) ? state.open.delete(key) : state.open.add(key); draw(); };

  const count = (node) => node.children.reduce((sum, child) => sum + (child.pick ? 1 : 0) + (child.pick ? 0 : count(child)), 0);

  function branch(node, item) {
    const li = make("li");
    const folds = node.children.length > 0 || node.hints.length > 0;
    const open = state.open.has(item.id + node.key);
    const row = make("div", "dt-row" + (node.pick && node.pick === item.selected ? " picked" : ""));
    const fold = make(folds ? "button" : "span", "dt-fold", folds ? (open ? "−" : "+") : "");
    if (folds) {
      fold.type = "button";
      fold.setAttribute("aria-expanded", open ? "true" : "false");
      fold.setAttribute("aria-label", node.label + " 펼치기");
      fold.onclick = () => toggle(item.id + node.key);
    }
    row.appendChild(fold);
    const name = make("span", "dt-name");
    name.appendChild(make("span", node.code ? "dt-label" : "dt-group", node.label));
    if (node.code) name.appendChild(make("span", "dt-codes", node.code));
    const below = count(node);
    if (below) {
      const more = make("button", "dt-more", open ? "접기 ▴" : "하위 " + below + "개 보기 ▾");
      more.type = "button";
      more.onclick = (event) => { event.stopPropagation(); toggle(item.id + node.key); };
      name.appendChild(more);
    }
    if (node.pick) {
      const radio = make("input");
      radio.type = "radio"; radio.name = "pick-" + item.id; radio.checked = node.pick === item.selected;
      radio.setAttribute("aria-label", node.code + " " + node.label);
      const choose = () => {
        if (node.pick === item.selected) return;
        if (folds) state.open.add(item.id + node.key);
        setTriggerValue("action", { type: "select", item: item.id, code: node.pick });
      };
      radio.onchange = choose;
      name.onclick = choose;
      row.appendChild(radio);
    } else {
      row.appendChild(make("span", "dt-gap"));
      if (folds) name.onclick = () => toggle(item.id + node.key);
    }
    row.appendChild(name);
    li.appendChild(row);
    if (folds && open) {
      for (const hint of node.hints) li.appendChild(make("div", "dt-hint", "확인할 점: " + hint));
      if (node.children.length) {
        const list = make("ul");
        for (const child of node.children) list.appendChild(branch(child, item));
        li.appendChild(list);
      }
    }
    return li;
  }

  const holds = (node, code) => node.pick === code || node.children.some((child) => holds(child, code));
  const openTo = (node, item) => {
    if (!node.children.length || !node.children.some((child) => holds(child, item.selected))) return;
    state.open.add(item.id + node.key);
    for (const child of node.children) openTo(child, item);
  };
  if (!state.started) {
    state.started = true;
    for (const item of data.items) if (item.selected) for (const node of item.nodes) openTo(node, item);
  }

  function draw() {
    const next = document.createDocumentFragment();
    for (const item of data.items) {
      next.appendChild(make("div", "dt-code", item.shown ? "내가 고른 번호: " + item.shown : "아직 고른 번호가 없어요"));
      next.appendChild(make("div", "dt-note", "+ 로 펼쳐 비교하고, 내 물품에 맞는 번호 하나를 골라 주세요."));
      next.appendChild(make("div", "dt-item", "📦 " + item.name));
      for (const hint of item.hints) next.appendChild(make("div", "dt-hint", "확인할 점: " + hint));
      const list = make("ul");
      for (const node of item.nodes) list.appendChild(branch(node, item));
      next.appendChild(list);
    }
    root.replaceChildren(next);
  }
  draw();
}
"""

decision_tree = components.component("trade_decision_tree", css=TREE_CSS, js=TREE_JS)


# ==============================================================
# 트리와 정리하기 버튼. 고르기는 이 칸만 다시 그리고, 입력창에 쓴 말은 아래 상담 줄로 답함
# ==============================================================
@st.fragment
def tree_box(result: ScreenResult) -> None:
    case: ClassificationCase = result["classification"]
    run: str = tree_run(result)
    component_key: str = f"tree_{run}"
    selected: dict = st.session_state.setdefault(f"tree_selected_{run}", {})
    talks: list[dict] = st.session_state.setdefault(f"tree_talks_{run}", [])      # 이 트리에서 주고받은 말

    def act() -> None:
        if action := (st.session_state.get(component_key) or {}).get("action"):
            st.session_state[f"tree_selected_{run}"][action["item"]] = action["code"]

    decision_tree(data=hierarchy(case, case["tree"], selected) | {"focus": bool(case.get("tree_note"))}, key=component_key, on_action_change=act)
    ready: bool = len(selected) == len(case["items"])

    if st.button("이 번호로 정리하기", type="primary", disabled=not ready, key=f"tree_send_{run}"):
        send_tree(result, selected, talks, review=True)
    text: str = st.session_state.pop("tree_typed", "")

    if text:
        with st.spinner("후보와 견주어 답하고 있어요."):
            item_id: str = talked_item(case, text, talks, selected)
            before: list[dict] = [row for row in talks if row["item_id"] == item_id]
            reply: dict = answer_tree_question(text, case, selected, f"item:{item_id}", result.get("question", ""), before)
        talks.append({"question": text, "item_id": item_id} | reply)

    for row in talks:
        render_talk(row)

    if told := talk_facts(talks):
        st.caption("번호를 정리할 때 함께 쓰는 사실: " + " / ".join(markdown_text(fact) for fact in told))

    if text and talks[-1]["outside"] and told:                                    # 말한 사실에 맞는 번호가 후보에 없음: 후보를 다시 찾음
        send_tree(result, selected, talks, review=False)


# ==============================================================
# 입력창에 쓴 말이 어느 물품에 대한 것인지: 말에 나온 물품 → 바로 앞에서 이야기한 물품 → 아직 고르지 않은 물품
# ==============================================================
def talked_item(case: ClassificationCase, text: str, talks: list[dict], selected: dict) -> str:
    named: list[str] = [item["item_id"] for item in case["items"] if item["name"] in text]
    waiting: list[str] = [item["item_id"] for item in case["items"] if item["item_id"] not in selected]
    return [*named, *([talks[-1]["item_id"]] if talks else []), *waiting, case["items"][0]["item_id"]][0]


def talk_facts(talks: list[dict]) -> list[str]:
    return [fact for item_id in dict.fromkeys(row["item_id"] for row in talks) for fact in told_facts([row for row in talks if row["item_id"] == item_id])]


def render_talk(row: dict) -> None:
    with st.container(border=True):
        st.markdown(f"**나:** {markdown_text(row['question'])}")
        st.markdown(row["answer"].replace("~", "\\~"))

        if row.get("next"):
            st.markdown(f"💬 **{markdown_text(row['next']['text'])}** (예: {markdown_text(' / '.join([*row['next']['options'], DONT_KNOW]))})")

            if row["next"]["where"]:
                st.caption(f"모르면 여기서 확인해요: {markdown_text(row['next']['where'])}")


# ==============================================================
# 고른 번호와 상담에서 말한 사실을 Workflow 로 보냄. review 가 거짓이면 사실만 보내 후보를 다시 찾음
#   상담한 말은 지난 대화로 옮기고, 최근 것은 상태에도 남겨 다음 답이 이어지게 함
# ==============================================================
def send_tree(result: ScreenResult, selected: dict, talks: list[dict], review: bool) -> None:
    case: ClassificationCase = result["classification"]
    tree: CandidateTree = case["tree"]
    previous: dict = result.get("choices") or {}
    choices: dict = {key: value for key, value in previous.items() if key not in ("said", "turn_answers", "case")}
    plain: dict = {key: value for key, value in tree.items() if key not in ("selected", "review")}
    rows: list[dict] = [{"question": f"{item['name']}에서 고른 번호", "answer": masked_code(selected[item["item_id"]])}
                        for item in case["items"] if review]
    said: str = "\n".join(talk_facts(talks))
    rows += [{"question": "알려 준 물품 사실", "answer": said.replace("\n", " / ")}] if said else []
    turns: list[dict] = list(st.session_state.get("turns") or [])

    for row in talks:
        if row.get("kept"):                                                      # 앞서 보냈다가 실패한 뒤 다시 보낼 때 두 번 옮기지 않음
            continue
        row["kept"] = True
        case = remember_answer(case, [row["question"]], row["answer"])
        first: str = row["answer"].split("\n", 1)[0]
        turns += [{"role": "user", "text": row["question"]},
                  {"role": "assistant", "text": row["answer"], "line": f"상담: {first[:60]}{'…' if len(first) > 60 else ''}", "asked_only": True}]
    st.session_state["turns"] = turns[-CHAT_TURNS:]
    choices |= {"case": case | {"tree": plain | ({"selected": dict(selected)} if review else {})}, "turn_answers": rows}

    if said:
        choices["said"] = said
    queue_choices(choices, " · ".join(f"{row['question']}: {row['answer']}" for row in rows), rows)


# ==============================================================
# 고른 번호 카드(result_view) 아래: 다시 고르기
# ==============================================================
def render_tree_review() -> bool:
    result: ScreenResult | None = st.session_state.get("result")
    case: dict = (result or {}).get("classification") or {}
    review: list[dict] = (case.get("tree") or {}).get("review") or []

    if not review or not (result.get("choices") or {}).get("case"):
        return False
    run: str = tree_run(result)

    if st.session_state.get("tree_reopen") == run:                                  # 다시 고르기: 같은 트리를 고른 번호가 체크된 채로 엶
        plain: dict = {key: value for key, value in case["tree"].items() if key not in ("selected", "review")}
        asked: ClassificationCase = result["choices"]["case"] | {"tree": plain, "turn": case["turn"]}
        st.session_state.setdefault(f"tree_selected_{run}", dict(case["tree"]["selected"]))
        tree_box(result | {"classification": asked})
        st.button("다시 고르기 취소", key=f"tree_cancel_{run}", on_click=st.session_state.pop, args=("tree_reopen", None))
        return True
    if followups_used() < RULE_MAX_FOLLOWUPS:
        st.button("다시 고르기", key=f"tree_reopen_button_{run}", on_click=st.session_state.__setitem__, args=("tree_reopen", run))
    return False


# ==============================================================
# 중간 상담 화면. 트리 질문이 남은 결과면 대화와 트리만 그리고 True (답변 카드는 따로 그리지 않음)
# ==============================================================
def render_candidate_tree() -> bool:
    result: ScreenResult | None = st.session_state.get("result")

    if not result or "error" in result or not is_asking(result.get("classification")):
        return False
    turns: list[dict] = list(st.session_state.get("turns") or []) or [{"role": "user", "text": result.get("question", "")},
                                                                     {"role": "assistant", "text": ""}]

    for index, turn in enumerate(turns):
        with st.chat_message(turn["role"]):

            if turn["role"] == "user":
                render_user_turn(turn)
            elif index < len(turns) - 1:
                render_previous_answer(turn)
            else:
                if result.get("failed"):
                    st.error("이번 요청을 처리하지 못했어요. 앞의 질문 트리를 그대로 보여 드려요.")
                if result.get("off_topic"):
                    st.warning("이번 말은 품목분류와 관계가 없어 답하지 않았어요.")
                if followups_used() >= RULE_MAX_FOLLOWUPS:
                    st.info("이어서 답할 수 있는 횟수를 다 썼어요. 관세청 품목분류 사전심사를 권해요.")
                    st.button("새 상담 시작", key="tree_new", on_click=new_consultation)
                else:
                    if note := result["classification"].get("tree_note"):                # 새 사실로 트리를 다시 만든 까닭
                        st.warning(markdown_text(note))
                    tree_box(result)

                for notice in result.get("notices", []):
                    st.caption(markdown_text(notice))
                st.caption(run_caption(result))
    return True
