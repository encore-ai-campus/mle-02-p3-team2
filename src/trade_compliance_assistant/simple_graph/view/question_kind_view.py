# 원본: simple_project_graph, sync_packages.py 로 복사
"""종류별 예시 질문과 연속형 대화의 자동 답을 Streamlit 화면에 그립니다.

질문 목록은 docs/SCREEN_QUESTION_KINDS.json (tools/kind_question_set.py 가 스냅샷 정답으로 만든 파일)에서 읽습니다.
이 모듈은 DB·API 를 부르지 않습니다. 자동 답 버튼은 화면이 넘겨준 함수로 '이어서 답하기' 요청만 만듭니다.
네 패키지의 view 폴더에 같은 내용으로 둡니다 (패키지끼리 서로 import 하지 않음).
"""

import json                                                                                                                    # 종류별 예시 질문 JSON 읽기
import logging                                                                                                                 # 파일을 못 읽었을 때 경고 기록
from collections.abc import Callable                                                                                           # 자동 답 요청을 만드는 함수 자료형
from functools import lru_cache                                                                                                # 재실행마다 파일을 다시 읽지 않게 한 번만 읽음
from pathlib import Path                                                                                                       # 모듈 위치 기준으로 docs 폴더 찾기

import streamlit as st                                                                                                         # 안내 글·접힌 칸·사이드바 버튼

KINDS_PATH = Path(__file__).resolve().parents[2] / "docs" / "SCREEN_QUESTION_KINDS.json"                                       # 네 패키지가 함께 읽는 예시 질문 파일
ACTION_LABELS = {"drop_fact": "사이드바에서 이 사실 빼기", "reject_chapter": "예전 화면의 류 확인 답 (지금은 물품 사실로 답해요)"}                                       # 버튼으로 보내지 않는 차례의 안내 이름


# ==============================================================
# 예시 질문 파일을 한 번만 읽는다. 없거나 깨졌으면 빈 묶음 (화면은 기존 예시만 보인다)
# ==============================================================
@lru_cache(maxsize=1)
def kind_catalog() -> dict:
    try:                                                                                                                       # 파일이 없어도 화면 전체가 멈추지 않게
        return json.loads(KINDS_PATH.read_text(encoding="utf-8"))                                                              # {"kinds": [{label, description, items}], "notice": ...}
    except (OSError, ValueError) as error:                                                                                     # 파일 없음·JSON 오류
        logging.getLogger(__name__).warning("종류별 예시 질문을 읽지 못함: %s", type(error).__name__)
        return {"kinds": [], "notice": ""}                                                                                     # 빈 묶음


# ==============================================================
# 질문 종류 이름 -> 예시 질문 문장 목록 (선택 칸에 그대로 쓴다)
# ==============================================================
def kind_groups() -> dict[str, list[str]]:
    return {kind["label"]: [item["question"] for item in kind["items"]] for kind in kind_catalog()["kinds"] if kind["items"]}  # 문항이 있는 종류만


# ==============================================================
# 예시 질문 -> 관세율을 묻는 관세 영역 목록 (관세율 지원 범위 표시용, 분류만 묻는 질문은 빈 목록)
# ==============================================================
def kind_countries() -> dict[str, list[str]]:
    return {item["question"]: item.get("countries", []) for kind in kind_catalog()["kinds"] for item in kind["items"]}         # 질문 문장으로 찾기


# ==============================================================
# 질문 문장으로 예시 한 건과 그 종류를 찾는다. 예시가 아니면 (None, None)
# ==============================================================
def find_example(question: str) -> tuple[dict | None, dict | None]:
    for kind in kind_catalog()["kinds"]:                                                                                       # 종류 순서대로
        for item in kind["items"]:
            if item["question"] == question:                                                                                   # 고친 문장은 예시로 보지 않음
                return item, kind
    return None, None


# ==============================================================
# 고른 예시 아래에 종류 설명과 평가용 정답·자동 답 미리보기를 접힌 칸으로 보인다 (실행하지 않음)
# ==============================================================
def render_kind_hint(question: str) -> None:
    item, kind = find_example(question)                                                                                        # 종류별 예시인지

    if item is None:                                                                                                           # 기존 예시·직접 입력은 안내 없음
        return
    st.caption(f"{kind['label']} · {kind['description']}")                                                                     # 무엇을 재는 질문인지

    with st.expander("평가용 정답·자동 답 보기", expanded=False):                                                                        # 시연 때만 펼침
        st.markdown(item["answer_line"])                                                                                       # 정답 HS·근거 연번
        st.caption(kind_catalog().get("notice", ""))                                                                           # 화면 답변과 다를 수 있다는 안내

        if item.get("theme"):                                                                                                  # 실사용 대화 시나리오의 주제
            st.markdown(f"**시나리오**: {item['theme']}")
        for turn in item.get("auto_answers", []):                                                                              # 자동 답 차례
            label = ACTION_LABELS.get(turn["action"], "보낼 말")                                                                  # 말인지, 사실 빼기·류 아니요인지
            st.markdown(f"{turn['no']}. {label}: {turn['text']}")
            if turn.get("note"):                                                                                               # 일부러 넣은 틀린 말·모름 등의 설명
                st.caption(turn["note"])
        if item.get("auto_answers"):                                                                                           # 자동 답이 있는 시나리오만
            st.caption("질문하기로 첫 답을 받은 뒤 사이드바의 '자동 답'에서 차례로 보낼 수 있습니다.")


# ==============================================================
# 사이드바 '자동 답 (시연용)': 지금 상담이 연속형·실사용 대화 예시이면 차례별 버튼을 그린다
#   question: 지금 상담의 질문(이어서 답해도 바뀌지 않는 첫 질문)
#   followups: 이번 상담에서 이어서 답한 횟수, limit: 한 상담의 상한
#   enabled: 규정 단계가 켜져 있는지 (꺼져 있으면 이어서 답하기가 없음)
#   send: 말 한 줄로 '이어서 답하기' 요청을 만드는 함수 (화면의 입력창과 같은 경로)
#   반환: 버튼이 눌린 재실행이면 send 가 만든 요청, 아니면 None
# ==============================================================
def render_auto_answers(question: str, followups: int, limit: int, enabled: bool, send: Callable[[str], object | None]) -> object | None:
    item, _ = find_example(question)                                                                                           # 지금 상담이 시나리오 예시인지

    if item is None or not item.get("auto_answers"):                                                                           # 자동 답이 없는 질문
        return None
    progress: dict[str, list[int]] = st.session_state.setdefault("auto_sent", {})                                              # 시나리오 ID -> 보낸 차례 번호 (재실행에도 유지)

    if followups == 0:                                                                                                         # 새 상담의 첫 답 상태면 보낸 기록을 비움
        progress.pop(item["id"], None)
    sent: list[int] = progress.get(item["id"], [])                                                                             # 이미 보낸 차례
    request = None                                                                                                             # 이번 재실행에 만든 요청

    with st.sidebar:
        st.subheader("자동 답 (시연용)")
        st.caption(item.get("theme") or "빠진 사실을 차례로 보내 정답 호로 좁혀지는지 봅니다.")

        for turn in item["auto_answers"]:                                                                                      # 차례 순서대로
            if turn["action"] != "say":                                                                                        # 사실 빼기·류 아니요는 사람이 화면에서 직접 한다
                st.markdown(f"{turn['no']}. {ACTION_LABELS.get(turn['action'], turn['action'])}: {turn['text']}")
                continue
            done = turn["no"] in sent                                                                                          # 보낸 차례는 다시 못 누름
            clicked = st.button(f"{'✓' if done else '▶'} {turn['no']}. {turn['text']}", key=f"auto_{item['id']}_{turn['no']}",
                                disabled=done or not enabled or followups >= limit, help=turn.get("note") or None)             # 누른 재실행에서만 True

            if clicked:                                                                                                        # 입력창에 쓴 것과 같은 요청으로 이어서 답함
                request = send(turn["text"])

                if request is not None:                                                                                        # 요청이 만들어졌을 때만 보낸 것으로 기록
                    progress[item["id"]] = sent + [turn["no"]]
        if not enabled:                                                                                                        # 규정 단계를 끈 경우
            st.caption("규정 단계를 끄면(TRADE_RULE_NAVIGATION=0) 이어서 답하기가 없어 자동 답을 보낼 수 없습니다.")
        elif followups >= limit:                                                                                               # 상한 도달
            st.caption(f"이어서 답하기는 한 상담에 {limit}번까지입니다. 새 상담을 눌러 주세요.")
    return request
