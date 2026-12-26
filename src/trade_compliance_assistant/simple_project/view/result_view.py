# 원본: simple_project_graph, sync_packages.py 로 복사
"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

대화형 화면: 이번 상담의 질문·고른 답과 답변을 말풍선으로 쌓고, 최신 답변만 전체 결과를 그린다.
말풍선에는 핵심 결론·후보 요약·갈림 질문만 두고 나머지(검증·실행 경로·근거)는 "자세히 보기" 안에 둔다.
사이드바는 확인된 사실과 빼기·새 상담, 맨 아래 입력창은 이어서 답하기다 (TRADE_RULE_NAVIGATION=0 이면 둘 다 숨김).

보여 주지 않는 것: 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료, 검증을 통과하지 못한 답변의 문장.
"""

from collections.abc import Callable
from dataclasses import dataclass, field                                                                                    # 화면 질문 요청 값을 담는 데이터 클래스
import hashlib                                                                                                              # 위젯 키에 붙일 결과 지문
import html                                                                                                                 # 마우스 풍선(title) 글 이스케이프
import logging                                                                                                          # 화면 실행 예외를 종류만 남겨 진단
import os                                                                                                              # 화면의 LLM 선택 표시 여부
import re                                                                                                                   # 확인할 자료 줄의 류 번호·서류 이름 고르기
from datetime import date                                                                                                   # CLIP 해설 주소에 넣을 적용 연도
from typing import NamedTuple
from time import perf_counter                                                                                               # 실행 버튼부터 결과가 돌아올 때까지 시간을 측정

import pandas as pd                                                                                                         # 행 dict 목록을 Streamlit이 표시할 DataFrame으로 변환
import streamlit.components.v2 as components
import streamlit as st                                                                                                      # 위젯·세션 상태·결과 표시 API

from ..detail_log import log_exception, write                                                  # 상세 로그(켠 경우에만)
from ..service.trade_answer_service import readable_answer                                                                  # 근거 ID를 읽을 수 있는 표시용 인용으로 변환
from ..service.data_usage_service import KOREA_ONLY_NOTICE, foreign_rate_notice
from ..repository.trade_repository import date_text                                                                         # DB 기준일 문자열을 날짜 표시 형식으로 변환
from ..llm_provider import LLM_LABELS, LOCAL, OPENAI, answer_llm, local_settings                                                                                       # 답변 LLM 선택과 RAGAS 채점 LLM
from ..service.ragas_score_service import score_answer                                                                      # 답변 하나의 RAGAS 채점
from ..model.evidence_model import EvidenceDocument                                                                         # 근거 문서 자료형
from ..model.graph_model import GraphTrace                                                                                  # 그래프 탐색 결과 자료형
from ..model.search_model import HsCandidate                                                                                # 구성품별 HS 후보 자료형
from ..model.rule_model import ChoiceAnswers, RulePath, SplitQuestion, question_options                                     # 규정 단계 결과와 사용자 답
from ..model.classification_state_model import STAGE_LABELS, ClassificationCase, ItemState, StageCandidate                  # 분류 단계 상태
from ..service.hs_code_util import full_code, masked_code, mask_text                                                                   # 번호 표기는 이 함수만 씀
from ..service.trade_classification_stage_service import (answer_choices, condition_text, current_code, current_name,
                                                          national_picks, proposals, shown_digits, quote_in)          # 상태에서 읽는 값과 답 묶음
from ..service.trade_evidence_grade_service import ADVANCE_RULING, GRADE_COLORS, GRADE_LABELS, GRADE_NOTES                  # 근거 등급 이름과 사전심사 안내
from ..service.trade_rule_navigation_service import rule_navigation_enabled, tidy_choices, without_choices                                                               # 사용자 답 정리와 규정 단계 켜짐 여부
from ..model.trade_result_model import ScreenResult, TradeResult                                                            # Controller 결과와 화면 저장 결과 자료형
from ..config import DATA_SOURCE_NOTICE, DATA_SOURCE_TITLE, RULE_MAX_FACTS, RULE_MAX_FOLLOWUPS                              # 화면에 표시할 데이터 출처·이용 조건
from .golden_example_view import golden_groups, render_golden_hint, render_golden_source                                    # 예시 질문: 단계별 골든셋 초안 20건 (docs/05_평가/골든셋/ATaR_단계별_초안)
from ..service.trade_candidate_tree_service import DETAIL_FIELDS, NOT_KNOWN, RATIO, RATIO_QUESTION, is_asking, path_names, path_steps, selection_record
from ..service.question_intent_service import is_unclear                                                    # 되묻는 답인지
from .goods_description_view import condition_lines, goods_description, render_description_check, render_goods_description  # 물품 설명 (복사·수정)
from ..service.goods_description_service import sentence_fields  # 고친 문장을 항목에 나눔
from .form_draft_view import render_form                                             # 공식 서식 초안 (미리보기·PDF)
from ..service.trade_form_draft_service import GoodsSource                              # 서식에 넘기는 값
from ..service.trade_form_basis_service import Basis, basis_sections, build_basis, note_sections, note_units, opinion  # 분류 근거 정리
from ..service.trade_followup_service import follow_questions, only_asks
from ..service.trade_form_reference_service import (STANDARD_SOURCE, clip_links, read_korean_rates, read_reference, read_standard_items,
                                                    standard_lines, standard_questions)  # 문서 설명용 읽기 조회
from ..service.trade_rate_guide_service import NO_SUM, OTHER_FTA_NOTE, PRIORITY, RateGuide, RateLine, asks_other_fta, rate_guide  # 예상 적용 세율과 참고 세율
from .question_kind_view import render_auto_answers                                                                         # 연속형 대화 자동 답 (docs/SCREEN_QUESTION_KINDS.json)

PROGRESS_TITLE = "답변을 준비하는 중이에요"                                                                                            # 진행 단계 칸 제목 (경과 시간이 뒤에 붙음)
RULING_REQUEST = "사전심사는 선택이며, 번호가 애매하면 수입신고 전에 관세청 품목분류 사전심사를 신청해 미리 확인받을 수 있어요."                                                                       # 보류 화면 결론 끝 안내
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "답변 보류", "BLOCKED": "답변 차단"}                     # Controller의 종료 상태 코드를 사용자 문구로 변환
REASON_LABELS = {"insufficient_evidence": "근거 부족", "unsupported_claims": "근거에 없는 주장",
                 "conflicting_evidence": "근거끼리 모순", "verification_unavailable": "검증을 실행하지 못함",
                 "policy_restricted": "데이터 사용 정책상 제공하지 않음", "policy_violation": "데이터 사용 정책 위반",
                 "step_limit": "처리 단계 상한 초과", "invalid_data": "관세율 조회 결과 검사 실패", "POLICY_CHANGED": "처리 중 정책 변경",
                 "out_of_scope": "품목분류·관세와 무관한 질문", "unsafe_input": "위험한 질문",
                 "unsafe_document": "검색 자료에 지시문", "unsafe_output": "위험한 답변"}                                                # 상태별 상세 이유를 화면에 간결한 한글로 표시
VERDICT_LABELS = {"supported": "근거와 일치", "unsupported": "근거에 없는 주장", "insufficient": "근거 부족",
                  "conflicting": "근거끼리 모순", "unavailable": "검증 실패", "policy_violation": "정책 위반",
                  "invalid_data": "조회 결과 오류"}                                                                               # 코드·LLM 검증 상태를 화면 판정명으로 바꿈
RECOVERY_LABELS = {"research": "재검색", "regenerate": "재생성", "template_fallback": "정형 답변 검사 실패 후 모델 답변"}                      # Supervisor가 선택한 복구 코드 표시명


# ==============================================================
# 화면용 행 dict 목록을 DataFrame으로 바꾸고 전달받은 표시 옵션으로 표를 그림
# ==============================================================
def table(rows: list[dict[str, object]], **options: object) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)                                           # **options로 표의 선택 표시 옵션을 이름 있는 인자로 넘김


# ==============================================================
# 화면에서 한 번 실행된 질문 요청 (입력창 질문·검색 전용 여부)
# render_question_form 이 만들고 streamlit_app.py 가 읽어 Controller 에 넘긴다.
# ==============================================================
@dataclass
class QuestionRequest:

    # ==============================================================
    # 멤버 변수 (질문 요청 값)
    # ==============================================================
    question: str                                                                                                           # 공백을 제거한 질문 문장
    search_only: bool                                                                                                       # True 면 검색만 실행, False 면 질문하기(답변 생성)
    started: float                                                                                                          # 버튼을 누른 시각(perf_counter). 결과의 실행 시간 계산에 사용
    choices: ChoiceAnswers | None = None                                                                                    # 결과 화면에서 고른 답으로 다시 질문할 때의 답. 첫 질문은 None
    note: str = ""                                                                                                          # 대화에서 사용자 말풍선에 보일 글 (비면 질문 문장)
    answers: list[dict[str, str]] = field(default_factory=list)                                                             # 고른 답 줄(배지·직접 쓴 말·질문). 있으면 말풍선을 "내 답 N개"로


# ==============================================================
# 질문 입력창과 버튼을 그리고, 버튼이 눌린 재실행에서만 질문 요청을 반환
# Controller 는 이 함수에서 부르지 않는다. 반환된 요청을 받은 streamlit_app.py 가 직접 호출한다.
# 위젯을 조작할 때마다 스크립트가 다시 실행되므로 질문 문장과 이전 예시 선택은 session_state 에 둔다.
#   반환: 버튼이 눌린 재실행이면 QuestionRequest, 그 밖의 재실행이면 None
# ==============================================================
def render_question_form(title: str) -> QuestionRequest | None:
    st.set_page_config(page_title=title, layout="wide")                                                                     # 페이지 요소를 만들기 전에 제목과 넓은 레이아웃 설정
    st.title(title)                                                                                                         # 전달받은 프로젝트 이름을 화면 제목으로 표시
    st.caption("참고용 정보이며 법적 효력이 없습니다. 품목분류와 적용 세율을 확정하지 않습니다. 한국으로 수입하는 물품만 다룹니다. FTA는 한미 FTA만 지원하며(협정세율은 참고용, 원산지 증명 필요) 원산지는 판정하지 않습니다. 수출 물품은 HS 6자리까지만 참고해 주세요.")                                                             # 결과의 참고 성격과 법적 판단 한계를 입력 단계에서 안내

    with st.expander(DATA_SOURCE_TITLE, expanded=False):                                                                    # 접힌 상태의 출처 안내 영역
        st.markdown(DATA_SOURCE_NOTICE)                                                                                     # 실제 사용 자료·이용 조건·지원 범위를 표시

    groups: dict[str, list[str]] = golden_groups() or {"직접 입력만": []}                                                        # 골든셋 초안 종류별 첫 질문 (2026-12-22 사용자 요청: 기존 예시 대신), 파일이 없으면 직접 입력만
    left, right = st.columns([1, 3])                                                                                        # 질문 종류와 예시 선택 칸을 좌우로 나눔
    group = left.selectbox("질문 종류", list(groups), key="question_group")                                                     # 고른 종류가 오른쪽 예시 목록을 정한다
    selected = right.selectbox("예시 질문 (고른 뒤 고쳐 써도 됩니다)", ["직접 입력", *groups[group]], key="example_question")                 # 직접 입력과 고른 종류의 예시

    if selected != st.session_state.get("previous_example"):                                                                # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected                                         # 직접 입력은 비우고 예시는 선택 문장을 채움
        st.session_state["previous_example"] = selected                                                                     # 다음 재실행에서 같은 선택을 다시 덮지 않게 기억
    render_golden_source()                                                                                                  # 예시 질문 출처(영국 ATaR·OGL v3.0) 회색 한 줄
    render_golden_hint(selected)                                                                                            # 골든셋 예시면 종류 설명과 평가용 기대 답을 접힌 칸에 보임 (실행하지 않음)
    st.text_area("질문", key="question_text", height=100)                                                                     # key와 같은 session_state 항목을 질문 입력과 공유
    question = st.session_state.get("question_text", "").strip()                                                            # 재실행에서 유지된 입력의 양끝 공백 제거
    search_clicked = st.button("검색만 실행", disabled=not question)                                                             # 빈 질문에서는 검색 요청을 보낼 수 없게 비활성화
    answer_clicked = st.button("질문하기", disabled=not question, type="primary")                                               # 질문하기 버튼은 검색과 답변 처리 전체를 요청

    if search_clicked or answer_clicked:                                                                                    # 질문하기·검색만 실행은 언제나 새 질문: 앞 결과에서 쌓인 답을 버림
        st.session_state.pop("pending_choices", None)
        st.session_state.pop("pending_note", None)
        st.session_state.pop("pending_answers", None)

    if not (search_clicked or answer_clicked):                                                                              # 버튼을 누른 재실행에서만 요청을 만든다 (중복 호출 방지)
        return None                                                                                                         # 버튼이 안 눌렸으면 Controller 호출 없이 저장된 결과만 표시하게 한다
    return QuestionRequest(question=question, search_only=search_clicked, started=perf_counter())                           # 검색 전용 여부는 눌린 버튼으로 결정


KEPT_NOTE = "앞에서 확인한 사실과 분류 단계는 그대로 남아 있어요. 아래 입력창에 물품 사실을 더 적으면 이어서 답해요."
FAILED_NOTE = "이번 답은 만들지 못했어요. 앞에서 확인한 사실과 분류 단계는 그대로 두었으니 다시 답하거나 적어 주세요."
OFF_TOPIC_NOTE = "품목분류·관세와 관련 없는 말이라 답하지 않았어요. 앞의 후보와 확인한 사실은 그대로 두었어요."


# ==============================================================
# 앞에 후보가 있는데 이번 말이 업무 범위 밖이면 앞 결과를 그대로 두고 안내 말풍선만 덧붙입니다. 반환: 그렇게 했는지
# ==============================================================
def keep_previous(request: QuestionRequest, result: ScreenResult) -> bool:
    previous: ScreenResult = st.session_state.get("result") or {}
    if result.get("withheld_reason") != "out_of_scope" or not previous.get("hs_candidates"):
        return False
    turns: list[dict] = list(st.session_state.get("turns") or [])
    turns.append({"role": "user", "text": request.note or request.question}
                 | ({"answers": request.answers} if request.answers else {}))
    turns.append({"role": "assistant", "text": OFF_TOPIC_NOTE, "line": "품목분류와 무관한 말", "off_topic": True})                   # 이어서 답한 횟수에 넣지 않음
    st.session_state["turns"] = turns[-CHAT_TURNS:]
    st.session_state["result"] = previous | {"off_topic": True}
    return True


# ==============================================================
# Controller 가 돌려준 결과에 질문과 실행 시간을 덧붙여 session_state 에 저장
# ==============================================================
def save_result(request: QuestionRequest, result: TradeResult) -> None:
    seconds: float = perf_counter() - request.started                                                                       # 버튼 클릭부터 결과 수신까지의 경과 시간(초)
    saved: ScreenResult = result | {"question": request.question, "seconds": seconds, "answer_llm": answer_llm.get()}                                       # 화면에 필요한 값을 덧붙인 복사본
    write("execution", "screen_result", {"question": request.question, "answers": request.answers, "history": st.session_state.get("turns"),
                                         "status": saved.get("status"), "answer": saved.get("answer"), "seconds": round(seconds, 3)})

    if keep_previous(request, saved):                                                                                       # 무관한 말이면 앞 후보·카드 유지
        return
    add_turns(request, saved)                                                                                               # 대화에 질문·답변 말풍선을 덧붙임
    st.session_state["result"] = saved                                                                                      # 결과 dict 를 복사해 화면에 필요한 값을 덧붙임


# ==============================================================
# 실행 중 예외를 종류만 남겨 session_state 에 저장 (접속 정보가 섞일 수 있는 메시지는 담지 않는다)
# ==============================================================
def save_error(error: Exception, request: QuestionRequest | None = None) -> None:
    logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)                                                 # 예외 종류만 로그에 남겨 인증 정보 노출 방지
    log_exception(error, "screen")
    write("execution", "screen_error", {"question": request.question if request else None, "error_type": type(error).__name__})
    failure: dict = {"error": type(error).__name__, "guard_unavailable": str(error) == "guard_unavailable"}
    previous: ScreenResult = st.session_state.get("result") or {}

    if request is not None and request.choices is not None and previous.get("question") == request.question:               # 이어서 답하던 중이면 앞 결과(확인된 사실·분류 단계)를 남기고 실패만 알림
        turns: list[dict] = list(st.session_state.get("turns") or [])
        turns.append({"role": "user", "text": request.note or request.question}
                     | ({"answers": request.answers} if request.answers else {}))
        turns.append({"role": "assistant", "text": FAILED_NOTE, "line": "실행 실패", "off_topic": True})                       # 답하지 못했으므로 이어서 답한 횟수에 넣지 않음
        st.session_state["turns"] = turns[-CHAT_TURNS:]
        st.session_state["result"] = {key: value for key, value in previous.items() if key != "off_topic"} | {"failed": failure}
        return
    st.session_state["result"] = failure

    if request is not None:                                                                                                 # 실패도 대화에 남김
        add_turns(request, st.session_state["result"])                                                                      # 접속 정보가 섞일 수 있는 메시지는 담지 않는다


# ==============================================================
# 사용자 말풍선: 고른 답이 있으면 맨 위 "내 답 N개", 답마다 질문 전체(회색, 줄이지 않음) 아래에 색 배지 + 직접 쓴 말 굵게.
# 첫 질문·입력창에 쓴 말처럼 답 줄이 없으면 쓴 글을 그대로(Markdown 해석 없이) 보인다.
# ==============================================================
def render_user_turn(turn: dict) -> None:
    rows: list[dict[str, str]] = turn.get("answers") or []

    if not rows:
        st.text(turn["text"])
        return
    st.markdown(f"**내 답 {len(rows)}개**")
    for row in rows:                                                                                                        # 답마다 한 덩어리(긴 질문은 줄바꿈)
        markdown_hover(answer_line(row))                                                                                    # 답 줄마다 그림(□□□□ 에는 마우스 풍선)


def answer_line(row: dict) -> str:
    question: str = row.get("question") or ""                                                                               # 무엇에 답했는지 헷갈리지 않게 질문 전체
    badge: str = row["answer"].replace("[", "\\[").replace("]", "\\]")
    answer: str = f":{row.get('color', 'gray')}-badge[{badge}]" + (f" **{markdown_text(row['text'])}**" if row.get("text") else "")
    return f":gray[{markdown_text(question)}]  \n{answer}" if question else answer


def markdown_text(text: str) -> str:
    return "".join("\\" + char if char in "\\`*_{}[]()#+!|~<>:$" else char for char in " ".join(text.split()))              # 사용자가 쓴 글이 Markdown·배지 문법으로 읽히지 않게


# ==============================================================
# 공개 배포에서 모르는 사용자가 OpenAI 비용을 만들지 않게, TRADE_SHOW_OPENAI=true 일 때만 LLM 선택을 보임
# ==============================================================
def openai_selectable() -> bool:
    return os.getenv("TRADE_SHOW_OPENAI", "").strip().lower() == "true"


# ==============================================================
# 답변 LLM 을 이번 실행의 answer_llm 에 넣어 그 뒤의 모든 LLM 호출이 따르게 함.
# 공개 화면은 Hyemi GPU Server 하나만 표시해 고정하고, 접속 설정이 없으면 OpenAI 로 넘어가지 않고 화면을 멈춤
# ==============================================================
def select_answer_llm() -> None:
    if not openai_selectable():
        try:
            local_settings()
        except ValueError:
            answer_llm.set(LOCAL)
            st.error("지금은 질문을 받을 수 없어요. 로컬 LLM 접속 설정이 없어요.")
            st.stop()
    options: list[str] = [LOCAL, OPENAI] if openai_selectable() else [LOCAL]                                                # OpenAI 는 뒤에 붙는 선택지
    llm: str = st.sidebar.radio("답변 LLM", options, format_func=LLM_LABELS.get,
                                key="answer_llm", horizontal=True,
                                help="안전 검사도 고른 LLM 으로 해요. 임베딩은 항상 OpenAI API 예요. 다음 질문부터 적용돼요.")
    answer_llm.set(llm)


# ==============================================================
# 답변 아래 실행 시간 글자: "실행 시간 12.3초 · 답변 LLM: OpenAI API"
# ==============================================================
def run_caption(result: ScreenResult) -> str:
    label: str | None = LLM_LABELS.get(result.get("answer_llm"))
    return f"실행 시간 {result['seconds']:.1f}초" + (f" · 답변 LLM: {label}" if label else "")


# ==============================================================
# 최신 답변 아래의 RAGAS 채점 LLM 선택(기본 로컬 LLM)과 버튼. 누를 때만 고른 LLM 으로 채점하고, 점수와 채점 모델을 답변·LLM 별로 보관
# ==============================================================
def render_ragas(result: ScreenResult) -> None:
    answer: str = result.get("answer") or ""
    contexts: list[str] = [str(doc["text"]) for doc in result.get("documents") or [] if doc.get("text")]

    if result.get("status") != "ANSWERED" or not answer or not contexts:                                                    # 채점할 답변·근거가 없으면 버튼을 두지 않음
        return
    llm: str = LOCAL                                                                                                        # 선택을 숨기면 로컬 LLM 으로만 채점

    if openai_selectable():
        llm = st.radio("RAGAS 채점 LLM", list(LLM_LABELS), index=list(LLM_LABELS).index(LOCAL), format_func=LLM_LABELS.get,
                       key="ragas_llm", horizontal=True, help="채점에만 쓰고 답변에는 영향이 없어요. 임베딩은 항상 OpenAI API 예요.")
    key: str = hashlib.sha256(f"{llm}\n{result.get('question', '')}\n{answer}".encode()).hexdigest()[:16]
    scores: dict[str, dict] = st.session_state.setdefault("ragas_scores", {})

    if st.button(f"RAGAS 채점 ({LLM_LABELS[llm]})", key=f"ragas_{key}"):
        try:
            with st.spinner("채점하고 있어요."):
                scores[key] = score_answer(result.get("question", ""), answer, contexts, llm)
        except Exception as error:                                                                                          # 채점 실패는 답변 화면에 영향을 주지 않음
            logging.getLogger(__name__).warning("RAGAS 채점 실패: type=%s", type(error).__name__)
            st.warning(f"채점하지 못했어요. ({type(error).__name__})")

    if key in scores:
        left, right = st.columns(2)
        left.metric("근거 충실도", f"{scores[key]['faithfulness']:.2f}")
        right.metric("질문 관련성", f"{scores[key]['answer_relevancy']:.2f}")
        st.caption(f"채점 모델: {LLM_LABELS[llm]} · {scores[key]['judge_model']}")


# ==============================================================
# 이번 상담의 대화를 말풍선으로 그린다. 마지막 답변만 전체 결과(갈림 질문·후보·근거)를, 지난 답변은 본문만 보인다
# ==============================================================
def show_saved_result(reopened: Callable[[ScreenResult], None] | None = None, later: list | None = None) -> None:
    cards: list = [] if later is None else later                                                                            # 상세 항목을 아직 조회하지 않은 카드. later 를 주면 부른 쪽이 화면을 다 그린 뒤 채움
    result: ScreenResult | None = st.session_state.get("result")                                                            # 최근 결과
    turns: list[dict[str, str]] = list(st.session_state.get("turns") or [])                                                 # 이번 상담의 말풍선

    if result and not turns:                                                                                                # 대화 기록 없이 결과만 있는 경우(이전 방식으로 저장된 결과)
        turns = [{"role": "user", "text": result.get("question", "")}, {"role": "assistant", "text": ""}]

    for index, turn in enumerate(turns):                                                                                    # 위에서 아래로
        with st.chat_message(turn["role"]):
            if turn["role"] == "user":                                                                                      # 사용자 말: 고른 답이면 "내 답 N개" 줄, 아니면 그대로
                render_user_turn(turn)
            elif index == len(turns) - 1 and result:                                                                        # 최신 답변은 전체 결과
                render_result(result, reopened, cards)
            else:
                render_previous_answer(turn)

    if later is None:
        fill_details(cards)


# 첫 화면을 다 그린 뒤 상세 항목을 하나씩 조회함. 이미 조회했으면 아무것도 하지 않음
def fill_details(cards: list) -> None:
    for card in cards:
        card.fill()


# ==============================================================
# 확인할 자료 칸의 줄을 만든다. 문장 틀은 코드가 정하고, 모델 답에서는 "### 확인할 자료" 단락의 서류 이름만 받는다.
#   류 모름: "제19류에 들어가는지 → 무엇으로 만들었는지(원재료표)와 어디에 쓰는지(제품 설명서)를 보면 알 수 있어요." (코드 고정)
#   사실 모름: "{질문} → {서류}에서 찾아볼 수 있어요." 모델이 쓴 서류 이름이 틀에 안 맞거나 어려운 말이면 질문 낱말로 고른 기본 서류
# 반환: (칸에 보일 줄, 단락을 뺀 답변). 모른다고 한 것이 없으면 줄도 없고 답변도 그대로.
# ==============================================================
def document_lines(answer: str, unknowns: list[str]) -> tuple[list[str], str]:
    if not unknowns:
        return [], answer
    head, found, rest = answer.partition(DOCUMENT_HEADER)                                                                   # 모델이 쓴 확인할 자료 단락
    named: list[list[str]] = []                                                                                             # 모른 것 순서대로 모델이 고른 서류 이름

    if found:
        body, mark, tail = rest.partition("\n###")                                                                          # 다음 제목 전까지가 목록
        named = [document_names(line) for line in body.splitlines() if line.strip()]
        answer = head.rstrip() + ("\n\n###" + tail if mark else "")                                                         # 본문에서는 빼서 두 번 보이지 않게
    lines: list[str] = []

    for index, unknown in enumerate(unknowns):
        chapters: list[str] = re.findall(r"제(\d+)류", unknown) if unknown.startswith("이 물품이") else []                        # 화면 류 질문의 모름
        if chapters:
            lines.append(f"- {'·'.join(f'제{code}류' for code in chapters)} 중 어디에 들어가는지" if len(chapters) > 1
                         else f"- 제{chapters[0]}류에 들어가는지")
            lines[-1] += " → 무엇으로 만들었는지(원재료표)와 어디에 쓰는지(제품 설명서)를 보면 알 수 있어요."
            continue
        documents: list[str] = (named[index] if index < len(named) else []) or default_documents(unknown)                   # 틀에 맞는 모델 서류, 없으면 기본
        lines.append(f"- {markdown_text(unknown)} → {joined_with_and(documents)}에서 찾아볼 수 있어요.")
    return lines, answer


# ==============================================================
# 모델 한 줄("1. 원재료표, 제조공정서")에서 서류 이름만. 하나라도 틀에 안 맞거나 어려운 말이면 빈 목록(코드 기본으로)
# ==============================================================
def document_names(line: str) -> list[str]:
    text: str = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", line).strip()                                                        # 번호·글머리 떼기
    names: list[str] = [name.strip(" .") for name in re.split(r"[,·/]|\s+및\s+|\s+또는\s+", text) if name.strip(" .")]

    if not names or len(names) > 3 or any(len(name) > 12 or HARD_WORDS.search(name) or not DOCUMENT_NAME.search(name)
                                          for name in names):
        return []
    return names


# ==============================================================
# 모른 것의 낱말로 고르는 기본 서류 (재질·성분 → 성분표, 가공 → 제조공정서, 기능·구조 → 제품 설명서·도면)
# ==============================================================
def default_documents(unknown: str) -> list[str]:
    picked: list[str] = [name for pattern, names in DEFAULT_DOCUMENTS if re.search(pattern, unknown) for name in names]
    return list(dict.fromkeys(picked))[:3] or ["제품 설명서"]


def joined_with_and(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    last: str = names[-2]
    final: bool = "가" <= last[-1] <= "힣" and (ord(last[-1]) - 0xAC00) % 28 > 0                                              # 받침이 있으면 "과"
    return ", ".join(names[:-2] + [f"{last}{'과' if final else '와'} {names[-1]}"])


# ==============================================================
# 확인할 자료 칸: 잘 모르겠다고 한 질문마다 답이 적혀 있을 제품 서류와 사전심사 안내
# ==============================================================
def render_documents(lines: list[str]) -> None:
    with st.container(border=True):
        st.markdown("**확인할 자료** · 잘 모르겠다고 한 질문은 가지고 계신 제품 서류에서 답을 찾을 수 있어요.")
        st.markdown("\n".join(lines))
        st.caption("서류를 봐도 애매하면 수입 전에 관세청에 '품목분류 사전심사'를 신청해서 번호를 미리 정해 받을 수 있어요.")


# ==============================================================
# 근거 등급 줄: 색 배지(고시 일치·고시 유사·관세율표 기준·확인 필요)와 작은 회색 설명 한 줄, 그 아래 사전심사 안내
# ==============================================================
def render_grade_line(badge: str, ruling: bool = True, candidates: list[HsCandidate] | None = None) -> None:
    grades: dict[str, str] = {item["hs6"]: item["grade"] for item in candidates or [] if item.get("grade")}                 # 후보 번호별 등급
    if badge != "보류" and len(set(grades.values())) > 1:                                                                     # 후보마다 다르면 한 등급으로 뭉치지 않고 번호별로
        shown: str = " · ".join(f"{masked_code(code)} :{GRADE_COLORS[grade]}-badge[{GRADE_LABELS[grade]}]" for code, grade in grades.items())  # 번호마다 점 표기와 등급 배지
        st.markdown(f"근거 등급 {shown} :small[:gray[후보마다 근거가 달라요]]")                                                           # 번호별 등급 한 줄
    else:                                                                                                                   # 후보가 하나이거나 등급이 같으면 전체 등급 한 줄
        st.markdown(f"근거 등급 :{GRADE_COLORS[badge]}-badge[{GRADE_LABELS[badge]}] :small[:gray[{GRADE_NOTES[badge]}]]")       # 배지와 짧은 설명
    if ruling:                                                                                                              # 결론이 이미 사전심사를 안내하면 겹치지 않게 뺌
        st.caption(ADVANCE_RULING)


# ==============================================================
# 물품 없는 FTA·관세 절차 질문의 화면: 고정 안내문 → 자료 출처 → '확인 필요' 배지
# 물품을 말하면 맨 아래 입력창의 말이 사실로 붙어 원래 분류 흐름으로 이어집니다.
# ==============================================================
def render_procedure(result: ScreenResult) -> None:
    st.info(result["answer"], title="절차 안내")                                                                                # 결론 자리에 고정 안내문
    for notice in result.get("notices") or []:                                                                              # 자료 출처 이름·주소
        st.caption(notice)
    st.markdown(f":{GRADE_COLORS['보류']}-badge[{GRADE_LABELS['보류']}] :small[:gray[일반 안내예요. 물품마다 적용 여부와 세율이 달라요.]]")          # 확정처럼 보이지 않게
    st.caption(run_caption(result))


# ==============================================================
# 답변 글: 근거 ID를 출처 이름으로 바꾸고, 분류 상태가 있으면 번호를 정한 자리까지만 보인다
# ==============================================================
def shown_answer(result: ScreenResult) -> str:
    text: str = name_first(readable_answer(result.get("answer") or "", result.get("documents") or []))
    return shown_text(result, text)


# ==============================================================
# 화면에 쓰는 글 속 번호를 정한 자리까지만 보이고 나머지는 □ 로. 분류 상태가 없으면(번호를 직접 물은 질문) 줄이지 않고 빈 자리만 채움
# ==============================================================
def shown_text(result: ScreenResult, text: str | None) -> str:
    case: ClassificationCase | None = case_of(result)
    return mask_text(text or "", shown_digits(case) if case else 10)


# ==============================================================
# 근거 자료 제목. 관세율 자료의 제목은 화면이 붙인 이름이라 번호를 틀에 맞추고, 고시·규정 제목은 원문 그대로 둔다
# ==============================================================
def document_title(result: ScreenResult, doc: EvidenceDocument) -> str:
    return mask_text(doc["title"], 10) if doc["kind"] == "tariff" else doc["title"]


# ==============================================================
# 저장된 실행 dict를 대화 말풍선 안에 표시: 핵심 결론 → 후보 요약 → 갈림 질문 → (자세히 보기) 나머지
# 정상 응답은 따로 알리지 않는다. 차단 또는 범위 밖이면 후보·근거를 그리기 전에 반환한다.
# ==============================================================
def render_result(result: ScreenResult, reopened: Callable[[ScreenResult], None] | None = None, cards: list | None = None) -> None:
    remember_national(result)                                                                                               # 말풍선 □□□□ 풍선에 쓸 10자리 목록

    if "error" in result:                                                                                                   # 예외 결과에는 정상 상태·근거 키가 없어 오류 안내만
        st.error(f"시스템 오류 (ERROR): {result['error']}")                                                                      # 화면에 저장된 예외 종류 코드만 표시
        st.write("안전성 검사를 실행하지 못해 답변하지 않았습니다." if result.get("guard_unavailable")
                 else "검색 또는 답변 실행에 실패했습니다. 터미널 로그를 확인하세요.")
        return                                                                                                              # 오류 결과에는 정상 답변 렌더링을 이어가지 않음
    if result.get("failed"):                                                                                               # 이번 차례만 실패. 아래는 앞 차례의 결과
        st.error("안전성 검사를 실행하지 못해 답변하지 않았습니다." if result["failed"]["guard_unavailable"]
                 else f"시스템 오류 (ERROR): {result['failed']['error']}")
        st.warning(FAILED_NOTE)
    if result.get("off_topic"):                                                                                             # 이번 말은 답하지 않고 앞 결과를 다시 보임
        st.warning(OFF_TOPIC_NOTE)
    status = result["status"]                                                                                               # Controller가 결정한 답변·검색·보류 상태

    if status == "ANSWERED" and (result.get("analysis") or {}).get("procedure"):                                            # 물품 없는 FTA·관세 절차 질문
        render_procedure(result)
        return                                                                                                              # 후보·세율·근거가 없으므로 안내만 보임
    if status == "ANSWERED" and is_unclear(result.get("analysis")):                                                          # 무엇을 찾는지 몰라 되묻는 답
        st.info(result["answer"], title="먼저 알려 주세요")
        st.caption(run_caption(result))
        return
    reason = result.get("blocked_reason") or result.get("withheld_reason")                                                  # 차단 사유가 없으면 보류 사유를 화면 설명에 사용
    label = STATUS_LABELS[status] + (f" · 사유: {REASON_LABELS.get(reason, reason)}" if reason else "")                       # 등록된 사유는 한글화하고 새 사유 코드는 그대로

    withheld_rule: bool = status == "WITHHELD" and bool(result.get("rule_path"))                                            # 규정 단계 보류는 노란 띠 대신 결론 카드와 주의사항 칸
    if status != "ANSWERED" and not withheld_rule:                                                                          # 정상 응답은 따로 알리지 않고 검색 전용·보류·차단만 알림
        {"SEARCH_ONLY": st.info, "WITHHELD": st.warning, "BLOCKED": st.error}[status](label)
    if asks_other_fta("\n".join([result.get("question") or "", *((result.get("choices") or {}).get("turn_questions") or [])])):  # 다른 나라 FTA 를 물었으면 지원 범위부터 알림
        st.info(OTHER_FTA_NOTE)
    for line in (result.get("choices") or {}).get("turn_changes") or []:                                                    # 이번 답이 앞 답과 달라 앞 답을 지웠으면 그 사실을 먼저 알림
        st.warning(line)                                                                                                    # 앞 답을 말없이 무시하지 않게 (2026-12-22 사용자 시험)
    picked: bool = status == "ANSWERED" and bool(reviewed_rows(result))                                      # 사용자가 번호를 고른 차례: 카드 하나로 보임
    asked: bool = picked and bool(follow_questions(result.get("choices")))                                                  # 번호를 고른 뒤 이어서 물은 차례: 답을 카드 아래에 보임
    if status != "BLOCKED" and reason != "out_of_scope" and not picked:
        render_progress(result)                                                                                             # 물품마다 지금 단계

    remainder: str = ""                                                                                                     # 자세히 보기에 넣을 답변 나머지
    unknowns: list[str] = [] if asked else (result.get("choices") or {}).get("turn_unknowns") or []                                          # 이번 차례에 잘 모르겠다고 한 것
    documents: list[str] = document_lines("", unknowns)[0]                                                                  # 답변이 없어도(검색 전용) 모름이 있으면 자료 안내

    if status != "SEARCH_ONLY":                                                                                             # 검색 전용 결과에는 답변이 없음
        readable = shown_answer(result).replace("~", "\\~")                                                     # 근거 ID는 출처 이름으로, 번호는 정한 자리까지만
        documents, readable = document_lines(readable, unknowns)                                                            # 모름에 대한 확인할 자료는 따로 꺼내 결론 아래에
        conclusion, _, remainder = readable.partition("\n\n")                                                               # 첫 빈 줄에서 핵심 결론과 나머지 본문으로 분리

        if withheld_rule:                                                                                                   # 보류면 결론 자리에 좁혀진 후보·사전심사, 걸린 점은 주의사항 칸
            render_withheld_help(result)
        elif picked:
            if not asked:                                                                                                   # 결과가 나오면 카드 위쪽(번호·분류 경로)부터 보임
                scroll_here(data={"run": detail_key(result)}, key="scroll_here")
            waiting = render_selected_card(result, reopened)

            if cards is None:
                fill_details(waiting)
            else:
                cards.extend(waiting)

            if asked:                                                                                                       # 답은 카드 아래, 입력창 가까이에 두고 화면을 그 자리로 옮김
                scroll_here(data={"run": detail_key(result)}, key="scroll_here")
                st.info(readable, title="물어보신 것에 대한 답")
                remainder = ""
        elif conclusion and not conclusion.lstrip().startswith(("#", "|", "-")):                                            # 일반 문장인 첫 단락만 강조 카드로
            st.info(conclusion + (f"\n\n{line}" if (line := conclusion_rate_line(result)) else ""), title="핵심 결론")          # 관세율 조회 결과가 있으면 후보 세율 한 줄(DB 값)
        else:
            st.markdown(conclusion)                                                                                         # 제목·표·목록으로 시작하면 첫 덩어리만 그대로

    if status == "BLOCKED" and case_of(result) and followups_used() < RULE_MAX_FOLLOWUPS:                                   # 막힌 차례에도 앞 상태는 남아 있음을 알림
        st.caption(KEPT_NOTE)
    if status == "BLOCKED" or reason == "out_of_scope":                                                                     # 사용 제한 상태는 후보·근거·갈림 질문을 그리지 않음
        st.caption(run_caption(result))
        return
    if documents:                                                                                                           # 모름이 있으면 결론 바로 아래에 확인할 자료 (모델이 빠뜨려도 코드가 채움)
        render_documents([shown_text(result, line) for line in documents])

    if not picked:
        render_final_card(result)                                                                                               # 최종 제안 또는 보류 (상태가 정함)
        render_candidate_summary(result)                                                                                        # 단계 후보와 근거

    if case_of(result) and (not picked or followups_used() >= RULE_MAX_FOLLOWUPS):
        render_more_facts(result)                                                                                          # 물품 사실 질문

    for item in result.get("restrictions", []):                                                                             # 정책상 사용하지 않은 관세 자료 사유는 늘 보임
        st.error(f"사용 제한: {item['message']}")

    if st.toggle("개발·평가용 정보 (실행 기록·검증·검색 근거·RAGAS 채점)" if picked else "자세히 보기 (답변 전문·검증·후보 이유·관세율·근거·주 원문·RAGAS 채점)", key=f"details_{detail_key(result)}"):                               # 긴 내용은 펼칠 때만
        if remainder.strip():                                                                                               # 답변의 나머지 본문
            st.subheader("답변 전문")
            st.markdown(remainder)
        if picked:                                                                                             # 후보 표·근거 줄은 고른 뒤에는 여기서만
            render_candidate_summary(result)
        render_rule_path(result)                                                                                            # 규정 단계 경로·근거 등급·주 원문(접힘)

        for notice in result.get("notices", []):                                                                            # 데이터 기준일·이용 조건·근거 등급 안내
            st.warning(notice)
        st.caption(f"{run_caption(result)} · 실행 순서: {' → '.join(result.get('steps', []))}")                        # 처리 시간과 기록된 Agent 순서

        if result.get("trace_url"):                                                                                         # 추적 설정에서 URL을 제공한 요청에만 링크 표시
            st.markdown(f"[{'MLflow' if '/#/experiments/' in result['trace_url'] else 'Langfuse'} Trace 열기]({result['trace_url']})")
        render_run(result)                                                                                                  # Agent 배정·사용량 정보

        if result.get("gaps"):
            st.subheader("확인하지 못한 것")                                                                                       # 검색·SQL에서 결과가 없거나 제한된 항목

            for gap in result["gaps"]:
                st.write(f"- {shown_text(result, gap)}")
        render_verification(result)                                                                                         # 코드·LLM 검증 판정과 복구 이력 표시
        render_candidates(result)                                                                                           # 확정 판정이 아닌 HS 후보와 품명 표시
        render_rates(result)                                                                                                # DB에서 정형 조회한 관세율 행 표시
        render_requirements(result)                                                                                         # 수입 요건 상세(10자리별 법령·기관)
        render_graph(result.get("graph"))                                                                                   # 그래프 관계 표시와 DB에서 실제 읽은 증거를 함께 확인 (그래프가 없는 결과는 그리지 않음)
        render_sources(result)                                                                                              # 실제 답변에 인용된 자료의 출처 및 URL 표시
        render_evidence(result)                                                                                             # 검색 원문과 검색 순위 추적 영역 표시
        render_ragas(result)                                                                                                # 누를 때만 채점


# ==============================================================
# 결과 한 건의 자세히 보기 토글 키 (질문·실행 시간이 같으면 같은 값)
# ==============================================================
def detail_key(result: ScreenResult) -> str:
    return fingerprint(f"{result.get('question', '')}\n{result.get('seconds', '')}\n{result.get('choices', '')}")


# ==============================================================
# 고른 번호 카드의 키. 묻기만 한 차례에는 상담 차례 수가 그대로라 사용자가 고친 물품 설명이 남음
# ==============================================================
def card_key(result: ScreenResult, row: dict) -> str:
    return fingerprint(f"{result.get('question', '')}\n{case_of(result)['turn']}\n{row['code']}")


# ==============================================================
# 이 결과의 분류 상태. 분류 질문이 아니거나 규정 단계를 끈 실행이면 None
# ==============================================================
def case_of(result: ScreenResult) -> ClassificationCase | None:
    return result.get("classification")


# ==============================================================
# 상태의 물품 가운데 구성품 참고가 아닌 것
# ==============================================================
def main_items(result: ScreenResult) -> list[ItemState]:
    return [item for item in (case_of(result) or {}).get("items") or [] if not item["reference_only"]]


# ==============================================================
# 세율·수입 요건·근거를 붙일 6자리 후보. 상태가 있으면 소호까지 선정한 물품만, 없으면 답변에 쓴 후보
# ==============================================================
def rated_rows(result: ScreenResult) -> list[HsCandidate]:
    rows: list[HsCandidate] = list({row["hs6"]: row for row in result.get("hs_candidates") or [] if row.get("hs6")}.values())  # 6자리마다 한 번

    if not case_of(result):
        return rows
    settled: set[str] = {item["selected"]["SUBHEADING"]["code"] for item in main_items(result) if "SUBHEADING" in item["selected"]}
    return [row for row in rows if row["hs6"] in settled]


# ==============================================================
# 이름과 번호 표기: "식탁용품(3924.□□-□□□□)". 아직 정한 번호가 없으면 물품 이름과 빈 틀
# ==============================================================
def item_label(item: ItemState) -> str:
    return f"{short_name(current_name(item)) or item['name']}({masked_code(current_code(item))})"


# ==============================================================
# 후보를 근거 고시가 있는 번호 먼저, 이름이 "기타"인 번호는 마지막으로 정렬
# ==============================================================
def ordered(result: ScreenResult, rows: list[StageCandidate]) -> list[StageCandidate]:
    return sorted(rows, key=lambda row: (not is_backed(result, row["code"]), bool(GENERIC_NAME.match(row["name"] or ""))))


# ==============================================================
# 이 번호(또는 그 아래 번호)를 결정한 고시가 검색됐는지. 삭제된 고시는 뺌
# ==============================================================
def is_backed(result: ScreenResult, code: str) -> bool:
    return any(decided.startswith(code[:6]) for doc in result.get("documents") or [] if doc.get("kind") == "case" and doc["decision"].get("status") != "삭제"
               for decided in doc["decision"].get("decided_hs6", []))


# ==============================================================
# 진행 상태 한 줄: 물품마다 지난 단계는 ✓, 지금 단계는 굵게
# ==============================================================
STEP_NAMES = ("ITEM", "CHAPTER", "NOTE", "HEADING", "SUBHEADING", "NATIONAL")
STATUS_TEXTS = {"ASKING": "확인할 사실이 있어요", "HELD": "판단 보류", "READY": "검증 전", "DONE": "✓ 최종 제안"}


def status_text(item: ItemState) -> str:                                                                  # 고른 번호의 검토에서 남은 후보는 '판단 보류'와 구분
    return "내가 고른 번호" if item.get("hold_reason") == "REVIEW_NEEDED" else STATUS_TEXTS[item["status"]]


def progress_line(item: ItemState) -> str:
    now: int = len(STEP_NAMES) if item["stage"] == "DONE" else STEP_NAMES.index(item["stage"])                              # 지금 단계의 순서
    steps: list[str] = [f"{STAGE_LABELS[name]} ✓" if index < now else f"**{STAGE_LABELS[name]}**" if index == now else f":gray[{STAGE_LABELS[name]}]"
                        for index, name in enumerate(STEP_NAMES)]
    return f"{markdown_text(item['name'])} · {masked_code(current_code(item))} · {status_text(item)}  \n:small[{' → '.join(steps)}]"


def render_progress(result: ScreenResult) -> None:
    for item in main_items(result):
        st.markdown(progress_line(item))


# ==============================================================
# 상태의 후보 표: 지금 단계의 후보만 그 자릿수까지 보인다. 아래 단계 번호와 고시 번호는 따로 접힌 칸에 둔다
# ==============================================================
def render_stage_candidates(result: ScreenResult) -> None:
    for item in main_items(result):
        if item["candidates"] and item["status"] != "DONE":
            st.markdown(f"**{markdown_text(item['name'])} · {STAGE_LABELS[item['stage']]} 후보**")
            table([{"번호": masked_code(row["code"]), "품목명": row["name"], "근거": source_tag(is_backed(result, row["code"])).strip("[]"), "이유": shown_text(result, row["reason"])}
                   for row in ordered(result, item["candidates"])])
    render_options(result)
    parts: list[ItemState] = [item for item in case_of(result)["items"] if item["reference_only"] and current_code(item)]

    if parts:
        with st.expander("구성품 하나로 봤을 때의 참고 번호"):
            table([{"구성품": item["name"], "번호": masked_code(current_code(item)), "품목명": current_name(item), "살펴본 단계": STAGE_LABELS[item["stage"]]} for item in parts])
            st.caption("구성품만 따로 봤을 때의 참고예요. 실제로 따로 분류해야 하는 물품이라는 뜻은 아니에요.")
    expected: list[dict] = [row | {"item": item["name"]} for item in main_items(result) for row in item["reference_candidates"]]

    if expected:
        with st.expander("아직 확인하지 않은 참고 후보"):
            table([{"물품": row["item"], "번호": masked_code(row["code"]), "품목명": row["name"]} for row in expected])
            st.caption("앞 단계가 정해지기 전에 미리 살펴본 번호예요. 선정한 번호가 아니에요.")
    if notices := case_of(result)["evidence_codes"]:
        with st.expander("검색된 고시가 결정한 번호"):
            table([{"고시 연번": row["entry_no"], "고시 물품": row["name"], "고시가 결정한 번호": masked_code(row["code"])}
                   for row in notices])
            st.caption("그 고시 물품의 번호이고, 내 물건의 번호가 아니에요.")


# ==============================================================
# 지금 단계의 하위 번호 전체(후보·제외와 이유)와, 앞 선정을 다시 열었을 때의 이유
# ==============================================================
def render_options(result: ScreenResult) -> None:
    case: ClassificationCase = case_of(result)

    for row in case.get("changes") or []:

        if row["action"] == "reopened" and row["turn"] == case["turn"]:
            st.info(f"{markdown_text(row['item'])}: {STAGE_LABELS[row['stage']]}을 다시 봤어요. {row['reason']}")

    for item in main_items(result):
        options: list[StageCandidate] = item.get("options") or []

        if len(options) < 2 or item["status"] == "DONE":
            continue
        live: set[str] = {row["code"] for row in item["candidates"]}
        gone: dict[str, str] = {row["code"]: row["reason"] for row in item["excluded"]}

        with st.expander(f"{item['name']} · {STAGE_LABELS[item['stage']]}의 하위 번호 {len(options)}개"):
            table([{"번호": masked_code(row["code"]), "품목명": row["name"],
                    "상태": "지금 후보" if row["code"] in live else "제외" if row["code"] in gone else "확인 전",
                    "이유": shown_text(result, gone.get(row["code"], ""))} for row in options])


# ==============================================================
# 분류 질문이 아닌 결과(번호를 직접 물은 질문, 규정 단계를 끈 실행)의 후보 표
# ==============================================================
def render_plain_candidates(result: ScreenResult) -> None:
    candidates: list[HsCandidate] = result.get("hs_candidates") or []

    if candidates:
        rated: bool = has_korean_rates(result)
        table([{"구성품": item["component"], "HS 번호": masked_code(item["hs6"]), "품목명": item["name"],
                **({"기본세율": plain_rate(korean_rates(result, item["hs6"]), "A"),
                    "WTO협정세율": plain_rate(korean_rates(result, item["hs6"]), "C")} if rated else {}),
                **({"근거 등급": GRADE_LABELS[item['grade']]} if item.get("grade") else {})} for item in candidates])


# ==============================================================
# 말풍선 안의 후보 요약: 단계 후보 표 → 근거·세율·수입 요건 줄 → 근거 등급
# ==============================================================
def render_candidate_summary(result: ScreenResult) -> None:
    case: ClassificationCase | None = case_of(result)

    if case:
        render_stage_candidates(result)
    else:
        render_plain_candidates(result)
    rows: list[HsCandidate] = rated_rows(result)

    for item in rows:
        st.caption(basis_line(result, item))
    if has_korean_rates(result) and rows:
        for item in rows:
            if kinds := other_rate_kinds(korean_rates(result, item["hs6"])):
                st.caption(f"{masked_code(item['hs6'])} 다른 세율: {' / '.join(kinds)}")
        st.caption("세율 숫자와 협정별 조건은 '자세히 보기'의 관세율 조회 결과에 있어요. 결론의 세율은 조건 없이 적용되는 세율이에요."
                   + (f" {WTO_HIGHER_NOTE}" if any(wto_higher(korean_rates(result, item["hs6"])) for item in rows) else ""))
    for line in requirement_lines(result):
        st.caption(line)
    if result.get("rule_path"):
        conclusion: str = (result.get("answer") or "").split("\n\n", 1)[0]                                                  # 답변 첫 문단
        render_grade_line(result.get("badge") or "보류", "사전심사" not in conclusion and result.get("status") != "WITHHELD" and not proposals(case), rows)


# ==============================================================
# 후보의 근거 출처 한 줄: 이 번호로 결정한 관세청 품목분류 고시(검색된 사례 문서)가 있으면 초록, 없으면 관세율표 규정 회색.
#   색은 근거 등급 배지와 같다(고시 일치 초록·관세율표 기준 회색). 고시 번호·연번·품명은 검색된 사례 값만 쓴다
# ==============================================================
BASIS_COLORS = {"notice": "green", "schedule": "gray"}                                                                      # 근거 출처별 색


# ==============================================================
# 후보 6자리를 결정한 관세청 품목분류 고시 문서 목록 (삭제된 고시는 빼고, 후보가 지목한 연번을 앞에)
#   입력: 결과, 후보. 반환: 사례 문서 목록
# ==============================================================
def deciding_cases(result: ScreenResult, item: HsCandidate) -> list:
    cases: list = [doc for doc in result.get("documents") or [] if doc.get("kind") == "case"                                # 이 6자리를 결정한 사례 문서 (삭제된 고시는 뺌)
                   and item["hs6"] in doc["decision"].get("decided_hs6", []) and doc["decision"].get("status") != "삭제"]
    linked: set[int] = set(item.get("entries") or [])                                                                       # 후보가 지목한 연번을 앞에
    return sorted(cases, key=lambda doc: doc["decision"]["entry_no"] not in linked)                                         # 후보가 지목한 연번이 앞에 오게 정렬


# ==============================================================
# 고시 문서 번호: decision 의 ref_no, 예전 결과는 본문 둘째 줄에서 읽음. 없으면 빈 문자열
# ==============================================================
def case_ref_no(case: dict) -> str:
    ref: str | None = case["decision"].get("ref_no")                                                                        # 새 결과는 고시 번호를 따로 받음
    if ref is None:                                                                                                         # 예전 결과: 본문 둘째 줄 "고시 … · 공표일"
        found = re.search(r"\n고시 (.+?) · 공표일", case.get("text") or "")                                                      # 본문 둘째 줄에서 고시 번호 읽기
        ref = found.group(1) if found else None                                                                             # 찾으면 그 번호, 없으면 None
    return "" if not ref or ref == "번호 미확인" else ref                                                                        # 번호가 없거나 미확인이면 빈 문자열


# ==============================================================
# 후보의 근거 출처 한 줄 (고시가 있으면 초록 연번·고시 번호·같은/비슷한 물품, 없으면 회색 관세율표 호 규정)
# ==============================================================
def basis_line(result: ScreenResult, item: HsCandidate) -> str:
    cases: list = deciding_cases(result, item)                                                                              # 이 후보 번호를 결정한 고시 목록
    if not cases:                                                                                                           # 고시가 없으면
        return f":{BASIS_COLORS['schedule']}[{masked_code(item['hs6'])} 근거: 관세율표 제{item['hs6'][:4]}호 규정 \\(관세청 품목분류 고시 없음\\)]"   # 회색 관세율표 근거 줄
    first: dict = cases[0]["decision"]                                                                                      # 첫 고시의 구조화 값
    same: str = "같은 물품" if item.get("grade") == "A" else "비슷한 물품"                                                           # 고시 일치(A)만 같은 물품
    parts: list[str] = [f"고시 {case_ref_no(cases[0])}"] if case_ref_no(cases[0]) else []                                     # 고시 번호가 있으면 괄호 안 첫 항목
    parts.append(f"{same}: {' '.join(str(first.get('item_name') or '').split())}")                                          # 같은/비슷한 물품과 고시 품명
    more: str = f" 외 {len(cases) - 1}건" if len(cases) > 1 else ""                                                           # 고시가 더 있으면 "외 N건"
    text: str = f"{masked_code(item['hs6'])} 근거: 관세청 품목분류 고시 연번 {first['entry_no']}{more} ({', '.join(parts)})"                  # "8482.10 근거: 관세청 품목분류 고시 연번 N (…)"
    return f":{BASIS_COLORS['notice']}[{markdown_text(text)}]"                                                              # 초록 근거 줄 (Markdown 문법 글자는 막음)


# ==============================================================
# 수입 요건(세관장 확인 대상) 한 줄: DB(TCA_CSTM_CFRM·TCA_CSTM_CFRM_CHK)에서 읽은 값만 쓴다
#   조회 기록이 없으면 "확인 필요", 조회했는데 요건이 없으면 "없음 (DB 기준)", 있으면 요건 수와 법령·서류(승인 기관)
# ==============================================================
REQUIREMENT_UNKNOWN = "확인 필요 · 이 번호는 세관장 확인 대상 자료를 아직 받지 않았어요. 관세청 세관장확인대상물품 고시(관세법 제226조)로 확인해 주세요."
REQUIREMENT_LIMIT = 3                                                                                                       # 한 줄에 보일 요건(법령·서류) 수, 나머지는 "외 N개"
AGENCY_LIMIT = 5                                                                                                            # 요건 하나에 이름을 적을 승인 기관 수, 나머지는 "외 N곳"


# ==============================================================
# 조회한 요건 줄(10자리 × 법령 × 승인 기관)을 요건 하나(확인 법령·확인 서류)로 묶는다. 조회가 수입(IMEX_CD=2)만 읽어 구분은 하나다
#   반환: [{law, doc, agencies: 이름 목록, rows: 묶인 원래 줄}] (조회 순서 유지)
# ==============================================================
def requirement_groups(items: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}                                                                                    # (법령 코드, 서류명) -> 원래 줄
    for item in items:
        groups.setdefault((item.get("law_cd") or item.get("law_nm"), item.get("doc_nm") or ""), []).append(item)            # 기관만 다른 줄은 같은 요건
    return [{"law": rows[0].get("law_nm") or rows[0].get("law_cd") or "법령 이름 없음", "doc": key[1], "rows": rows,              # 법령·서류 이름
             "agencies": sorted({row.get("agency_nm") or row.get("agency_cd") or "기관 이름 없음" for row in rows})}              # 공통코드로 푼 기관 이름 (중복 제거)
            for key, rows in groups.items()]


# ==============================================================
# 요건 하나의 승인 기관 문구. 여럿이면 그중 한 곳의 승인을 받으면 되고, 10자리 번호마다 기관이 다르면 그렇게 적는다
# ==============================================================
def agency_text(group: dict) -> str:
    names: list[str] = group["agencies"]                                                                                    # 이 요건의 승인 기관 이름
    if len(names) == 1:
        return names[0]
    per_code: dict[str, set] = {}                                                                                           # 10자리 -> 그 번호의 승인 기관
    for row in group["rows"]:
        per_code.setdefault(row.get("hs_cd"), set()).add(row.get("agency_nm") or row.get("agency_cd") or "기관 이름 없음")
    shown: str = ", ".join(names[:AGENCY_LIMIT]) + (f" 외 {len(names) - AGENCY_LIMIT}곳" if len(names) > AGENCY_LIMIT else "")
    if any(found != set(names) for found in per_code.values()):                                                             # 번호마다 다르면 "N곳 중 1곳"이 틀릴 수 있음
        return f"승인 기관은 10자리 번호마다 달라요, 모두 {len(names)}곳: {shown}"
    return f"승인 기관 {len(names)}곳 중 1곳: {shown}"


def requirement_summary(info: dict | None) -> str:
    if not info or not info.get("checked"):
        return REQUIREMENT_UNKNOWN
    total: int = int(info.get("total") or 0)                                                                        # 품목 코드 표의 10자리 번호 수 (모르면 0)
    partial: str = (f" (10자리 {total}개 중 {info['checked']}개만 조회함)" if info["checked"] < total else "")        # 수집이 덜 된 번호
    pairs: list[str] = [f"{group['law']}" + (f" 「{group['doc']}」" if group["doc"] else "") + f"({agency_text(group)})"      # 요건 하나에 한 문구
                        for group in requirement_groups(info.get("items") or [])]
    if not pairs and partial:                                                                                       # 받은 번호에 요건이 없어도 나머지는 모름
        return f"확인 필요 · 받은 번호에는 요건이 없지만 아직 다 받지 않았어요{partial}. 관세청 세관장확인대상물품 고시(관세법 제226조)로 확인해 주세요."
    if not pairs:
        return "수입 요건 없음 (DB 기준, 세관장 확인 대상이 아님)"
    more: str = f" 외 {len(pairs) - REQUIREMENT_LIMIT}개" if len(pairs) > REQUIREMENT_LIMIT else ""
    return f"수입 요건 {len(pairs)}개 · " + " · ".join(pairs[:REQUIREMENT_LIMIT]) + more + partial                               # 묶은 요건 수를 앞에


def requirement_lines(result: ScreenResult) -> list[str]:
    found: dict = result.get("requirements") or {}
    return [f"{masked_code(hs6)} 수입 요건: {requirement_summary(found.get(hs6)).removeprefix('수입 요건 ')}"
            for hs6 in dict.fromkeys(item["hs6"] for item in rated_rows(result))]


def render_requirements(result: ScreenResult) -> None:
    rows: list[dict] = []                                                                                                   # 10자리 × 요건마다 한 줄
    for info in (result.get("requirements") or {}).values():
        for hs_cd in dict.fromkeys(item["hs_cd"] for item in info.get("items") or []):
            for group in requirement_groups([item for item in info["items"] if item["hs_cd"] == hs_cd]):
                count: int = len(group["agencies"])                                                                         # 승인 기관 수
                agencies: str = (f"{count}곳 중 1곳: " if count > 1 else "") + ", ".join(group["agencies"])
                rows.append({"HS": full_code(hs_cd), "확인 법령": group["law"], "확인 서류": group["doc"],
                             "요건 승인 기관": agencies,
                             "적용 시작": date_text(max((row.get("start_date") or "" for row in group["rows"]), default=""))})
    if rows:
        st.subheader("수입 요건 (세관장 확인 대상)")
        table(rows)
        st.caption("출처: 관세청_세관장확인대상물품(GW), 공공데이터포털. 수입신고 때 세관장에게 요건 확인을 받아야 하는 법령과 기관이에요. "
                   "10자리 번호마다 다를 수 있으니 실제 신고 번호로 확인해 주세요.")


# ==============================================================
# 후보 표의 세율: 관세율 조회 결과(TCA_TARIFF_ENTRY·TCA_TARIFF_COMPONENT, 질문 기준일에 유효한 행)의 한국 세율만 쓴다.
#   칸에는 조건 없이 적용되는 기본세율(부호 A)·WTO협정세율(부호 C)의 숫자, 그 밖의 세율은 종류와 조건만 한 줄.
#   모델이 숫자를 쓰지 않으므로 답변 검증과 무관하고, 값이 없으면 "확인 필요"
# ==============================================================
OTHER_RATE_KINDS = [                                                                                                        # (부호 앞글자, 종류 이름, 적용 조건) 앞에서부터 맞는 것 하나
    (("FUS",), "한미 FTA 협정세율", "미국산 물품, 원산지 증명이 있어야 적용"),
    (("P",), "할당관세", "기간·물량 한정"),
    (("L",), "조정관세", "기간 한정"),
    (("D", "E", "G", "R"), "개도국·최빈국 특혜세율", "해당 나라 원산지만"),
    (("W",), "농림축산물 양허관세", "추천을 받아야 적용"),
    (("I",), "덤핑방지관세", "해당 공급자에만"),
    (("T",), "특별긴급관세", "발동 기간에만"),
]


# ==============================================================
# 근거 문서의 세율 행 전체. 본문·표에 담는 번호 수 제한 밖의 행(hidden_rates)까지 봅니다
# ==============================================================
def all_tariff_rates(doc: dict) -> list:
    return [*doc["rates"], *(doc.get("hidden_rates") or [])]


# ==============================================================
# 세율을 보여 줄 10자리: 상태가 선정한 세번. 선정 전이면 빈 문자열이라 그 아래 세번의 세율을 모두 봄
# ==============================================================
def chosen_code(result: ScreenResult, hs6: str) -> str:
    return national_picks(case_of(result)).get(hs6) or ""


def korean_rates(result: ScreenResult, hs6: str) -> list:
    rates: list = [rate for doc in result.get("documents") or [] if doc.get("kind") == "tariff" and doc["id"] == f"TARIFF:KOR:{hs6}"
                   for rate in all_tariff_rates(doc)]                                                                       # 이 6자리의 한국 세율 행 전체
    code: str = chosen_code(result, hs6)                                                                                    # 고른 번호 (세번이 하나면 그 번호)
    if not code:                                                                                                            # 번호가 정해지지 않았으면 전체
        return rates
    return [rate for rate in rates if rate["national_code"] == code]                                                        # 없으면 빈 목록. 다른 번호 값으로 대신하지 않음


def has_korean_rates(result: ScreenResult) -> bool:
    return any(doc.get("kind") == "tariff" and doc["id"].startswith("TARIFF:KOR:") for doc in result.get("documents") or [])


def plain_rate(rates: list, code: str) -> str:
    by_code: dict[str, str] = {}                                                                                            # {10자리 세번: 세율}
    for rate in rates:
        if rate["rate_kind"] == code:
            by_code.setdefault(rate["national_code"], rate["value"].removeprefix("종가 "))
    if not by_code:
        return "확인 필요"
    if len(set(by_code.values())) == 1:                                                                                     # 세번끼리 같으면 한 값
        return next(iter(by_code.values()))
    shown: list[str] = [f"{full_code(national)}: {value}" for national, value in list(by_code.items())[:4]]                 # 세번마다 다르면 10자리 번호와 함께
    return " · ".join(shown) + (f" 외 {len(by_code) - 4}개" if len(by_code) > 4 else "")


WTO_HIGHER_NOTE = "WTO협정세율이 기본세율보다 높으면 낮은 기본세율이 적용돼요."                                                                      # 관세법 제50조: 국제협력관세는 기본세율보다 낮을 때만 우선 적용


# ==============================================================
# 세율 문자열에서 % 숫자를 읽어 float 로 반환 (읽을 수 없으면 None)
# ==============================================================
def percent(value: str | None) -> float | None:
    found = re.match(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$", value or "")                                                           # "8%"·"5.4 %" 꼴의 숫자만 읽음 (종량세 등은 None)
    return float(found.group(1)) if found else None                                                                         # 숫자면 float, 아니면 None


# ==============================================================
# 10자리 중 하나라도 WTO협정세율이 기본세율보다 높은지 (관세법 제50조: 낮은 기본세율이 적용됨)
# ==============================================================
def wto_higher(rates: list) -> bool:
    for row in rates_by_code(rates).values():                                                                               # 10자리마다 기본(A)·WTO(C) 세율
        basic, wto = percent(row.get("A")), percent(row.get("C"))                                                           # 두 세율을 숫자로
        if basic is not None and wto is not None and wto > basic:                                                           # 둘 다 숫자이고 WTO 가 더 높으면
            return True                                                                                                     # 기본세율 적용 안내가 필요함
    return False                                                                                                            # 그런 번호가 없음


# ==============================================================
# 세율 행 목록을 10자리별 {A: 기본세율, C: WTO협정세율} 로 묶어 반환
# ==============================================================
def rates_by_code(rates: list) -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}                                                                                   # {10자리 세번: {부호: 세율}}
    for rate in rates:                                                                                                      # 세율 행마다
        if rate["rate_kind"] in ("A", "C"):                                                                                 # 기본세율(A)·WTO협정세율(C)만
            found.setdefault(rate["national_code"], {}).setdefault(rate["rate_kind"], rate["value"].removeprefix("종가 "))    # 10자리별 {부호: 세율}, 같은 부호는 처음 값
    return found                                                                                                            # {10자리: {A, C}}


def other_rate_kinds(rates: list) -> list[str]:
    found: dict[str, set[str]] = {}                                                                                         # {종류 이름: 협정·부호 묶음}
    notes: dict[str, str] = {}

    for rate in rates:
        code: str = rate["rate_kind"] or ""
        if not code or re.match(r"^[AC](?:\d|$)", code) or code in ("F", "U"):                                              # 기본·WTO(선택 세율 포함)는 칸에, 국제협력·북한산은 뺌
            continue
        for prefixes, name, note in OTHER_RATE_KINDS:
            if code.startswith(prefixes):
                found.setdefault(name, set()).add(re.sub(r"\d+$", "", code))                                                # FUS1·FUS2 는 같은 협정
                notes[name] = note
                break
    return [f"{name} {len(codes)}종 · {notes[name]}" if len(codes) > 1 else f"{name} · {notes[name]}" for name, codes in found.items()]


def conclusion_rate_line(result: ScreenResult) -> str:
    if not has_korean_rates(result):
        return ""
    lines: list[str] = []                                                                                                   # 결론 세율 줄 (지역 변수)
    higher: bool = False                                                                                                    # WTO협정세율이 기본세율보다 높은 번호가 있는지
    for item in rated_rows(result)[:2]:                          # 후보 두 개까지
        rates = korean_rates(result, item["hs6"])
        if not rates and not chosen_code(result, item["hs6"]):                                                               # 이 후보의 세율 조회 결과가 없으면
            continue                                                                                                        # 다음 후보로
        label: str = f"{short_name(item['name'])}({six_label(result, item['hs6'])})"                                        # 후보 이름(번호), 10자리를 골랐으면 그 번호
        if not rates:                                                                                                       # 고른 번호의 자료가 없음
            lines.append(f"- {label}: {NO_CODE_RATE}")
            continue
        higher = higher or wto_higher(rates)                                                                                # 한 번호라도 WTO 가 높으면 안내
        by_code: dict[str, dict[str, str]] = rates_by_code(rates)                                                           # 10자리별 기본·WTO 세율
        pairs: set[tuple] = {(row.get("A"), row.get("C")) for row in by_code.values()}                                      # 서로 다른 (기본, WTO) 조합
        if len(pairs) <= 1:                                                                                                 # 세번끼리 같으면 한 줄
            lines.append(f"- {label}: 기본세율 {plain_rate(rates, 'A')} · WTO협정세율 {plain_rate(rates, 'C')}")                    # 후보마다 한 줄
            continue                                                                                                        # 다음 후보로
        lines.append(f"- {label}: 10자리 번호마다 달라요")                                                                           # 세번마다 다르면 번호 한 줄씩(기본·WTO 나란히)
        for national, row in list(by_code.items())[:4]:                                                                     # 10자리 4개까지
            lines.append(f"    - {full_code(national)}: 기본세율 {row.get('A') or '확인 필요'} · WTO협정세율 {row.get('C') or '확인 필요'}")  # 번호 한 줄씩 기본·WTO
        if len(by_code) > 4:                                                                                                # 더 있으면
            lines.append(f"    - 그 밖에 {len(by_code) - 4}개는 자세히 보기")                                                         # 나머지는 자세히 보기로
    day: str = ((result.get("reference") or {}).get("evaluated_date") or "")
    when: str = f", 조회일 {day[:4]}-{day[4:6]}-{day[6:]}" if len(day) == 8 else ""
    note: str = f"\n\n:gray[{WTO_HIGHER_NOTE}]" if higher else ""                                                           # 세율 묶음에 한 번만
    ready: bool = not case_of(result) or bool(proposals(case_of(result)))                                                   # 최종 제안이 있는지 (상태가 없으면 구분하지 않음)
    basis: str = "" if ready else ", 아직 확정 전이라 잠정 번호 기준"

    if not lines and case_of(result):
        return "관세율은 번호를 6자리 이상으로 좁히면 보여 드려요. 참고 후보의 세율은 '자세히 보기'에 있어요."
    return f"관세율(한국 수입 기준{when}{basis})\n" + "\n".join(lines) + note if lines else ""


# ==============================================================
# 답변이 보류됐을 때(규정 단계를 쓴 실행): 지금까지 좁힌 번호와 걸린 점, 다음에 할 일을 보인다
# ==============================================================
def render_withheld_help(result: ScreenResult) -> None:
    items: list[ItemState] = [item for item in main_items(result) if current_code(item)]                                    # 류라도 정해진 물품
    names: list[str] = [item_label(item) for item in items] or [f"{short_name(row['name'])}({six_label(result, row['hs6'])})" for row in rated_rows(result)]
    problems: list[str] = ((result.get("verification") or {}).get("problems") or [])[:2]
    lines: list[str] = [f"관세율표 기준으로 지금까지 좁힌 번호는 {' · '.join(names[:3])}예요. {RULING_REQUEST}"] if names else []

    if line := conclusion_rate_line(result):
        lines.append(line)
    if lines:
        st.info("\n\n".join(lines), title="핵심 결론")
    with st.expander("주의사항"):
        st.markdown("이번에는 후보를 설명하는 답변 문장이 근거 자료와 맞는지 자동 검사를 통과하지 못해, 설명은 빼고 후보와 세율만 보여 드려요.")

        for item in problems:
            st.markdown(f"- 검사에서 걸린 문장: {shown_text(result, item)}")
        if followups_used() < RULE_MAX_FOLLOWUPS:
            if st.button("같은 답으로 설명 다시 받기", key=f"withheld_retry_{detail_key(result)}"):
                queue_choices(answer_choices(case_of(result), result.get("choices")), "같은 답으로 다시 답변 받기")
        st.caption("고른 답을 바꾸려면 왼쪽 '확인된 사실'에서 그 답을 빼고 다시 답해 주세요.")


# ==============================================================
# 후보 번호 표기: 소호까지 정한 번호는 뒤 네 자리를 □ 로, 세번까지 선정한 번호는 10자리로
# ==============================================================
def six_label(result: ScreenResult, hs6: str) -> str:
    return masked_code(national_picks(case_of(result)).get(hs6) or hs6)


# ==============================================================
# 말풍선 줄의 "8482.10-□□□□ · 세번 3개"에 마우스를 올리면 10자리 번호·품명 목록이 보이게 (HTML title 풍선)
# 지난 답변 줄·내 답 말풍선처럼 st.markdown 으로 그리는 곳에만 쓴다. 결론 카드(st.info)·보기 글(st.radio)·표 칸은
# HTML 을 못 써서 ? 풍선·표 아래 세번 줄로 대신한다. 목록은 이번 상담에서 받은 결과의 national_codes 를 모아 둔 것
# ==============================================================
NATIONAL_HOVER = "national_hover"                                                                                           # session_state 키 {6자리: [{code, name}]}
BLANK_PATTERN = re.compile(r"(\d{4})\.(\d{2})-□□□□")                                                            # "8482.10-□□□□ · 세번 3개" 찾기


# ==============================================================
# 받은 결과의 10자리 목록을 상담 동안 모아 둠 (지난 답변 줄의 마우스 풍선에 씀)
# ==============================================================
def remember_national(result: ScreenResult) -> None:
    try:
        st.session_state[NATIONAL_HOVER] = dict(st.session_state.get(NATIONAL_HOVER) or {}) | (result.get("national_codes") or {})  # 받은 결과의 10자리 목록을 상담 동안 모음
    except Exception:                                                                                                       # 화면 밖(시험)
        pass                                                                                                                # 화면 밖(시험)에서는 건너뜀


# ==============================================================
# 모아 둔 10자리 목록 {6자리: [{code, name}]} (화면 밖이면 빈 dict)
# ==============================================================
def hover_codes() -> dict[str, list[dict]]:
    try:
        return dict(st.session_state.get(NATIONAL_HOVER) or {})                                                             # 모아 둔 10자리 목록
    except Exception:                                                                                                       # 화면 밖(시험)이면
        return {}                                                                                                           # 빈 목록


# ==============================================================
# 글 속 "8482.10-□□□□ · 세번 N개"를 마우스 풍선(title)이 달린 span 으로 감쌈
#   반환: (바꾼 글, HTML 을 허용해야 하는지). 목록을 모르거나 빈칸이 없으면 그대로
# ==============================================================
def hover_blanks(text: str, codes: dict[str, list[dict]] | None = None) -> tuple[str, bool]:
    codes = hover_codes() if codes is None else codes                                                                       # 목록을 넘기지 않으면 모아 둔 것
    if not BLANK_PATTERN.search(text) or not any(codes.get(f"{found.group(1)}{found.group(2)}") for found in BLANK_PATTERN.finditer(text)):  # 빈칸 표기가 없거나 목록을 모르면
        return text, False                                                                                                  # 그대로 (HTML 안 씀)
    safe: str = (text.replace("\\<", "&lt;").replace("\\>", "&gt;")                                                         # 꺾쇠를 HTML 글자로 바꿈
                 .replace("<", "&lt;").replace(">", "&gt;"))                                                                # 풍선을 넣는 줄은 HTML 로 읽히므로 나머지 꺾쇠는 글자로

    # ==============================================================
    # 찾은 빈칸 표기 하나를 10자리 목록 풍선이 달린 span 으로 (중첩 함수, re.sub 이 부름)
    # ==============================================================
    def wrap(found: re.Match) -> str:
        rows: list[dict] = codes.get(f"{found.group(1)}{found.group(2)}") or []                                             # 이 6자리 아래 10자리
        if not rows:                                                                                                        # 목록이 없으면
            return found.group(0)                                                                                           # 그대로
        tip: str = "&#10;".join(html.escape(f"{full_code(row['code'])} {row['name']}", quote=True) for row in rows)
        return f'<span title="{tip}" style="text-decoration: underline dotted; cursor: help">{found.group(0)}</span>'       # 마우스를 올리면 목록이 뜨는 점선 밑줄
    lines: list[str] = [line if line.startswith(":gray[") else BLANK_PATTERN.sub(wrap, line)                                # 줄마다 바꾸되 회색 줄은 그대로
                        for line in safe.split("  \n")]                                                                     # 회색 색 칸 안에는 넣지 않음(색 문법이 깨지지 않게)
    return "  \n".join(lines), True                                                                                         # (바꾼 글, HTML 허용 여부)


# ==============================================================
# 빈칸 표기에 풍선을 넣어 Markdown 으로 그림 (풍선을 넣은 줄만 HTML 허용)
# ==============================================================
def markdown_hover(text: str) -> None:
    shown, changed = hover_blanks(text)                                                                                     # 풍선을 넣은 글과 HTML 사용 여부
    st.markdown(shown, unsafe_allow_html=changed)                                                                           # 풍선을 넣은 줄만 HTML 허용


# ==============================================================
# 최종 제안 카드: 분류 상태가 완료(DONE)인 물품만 번호·근거·확인한 사실·세율·수입 요건·사전심사 안내를 한 칸에 보인다.
# 완료 여부는 단계 Service 가 정하고 화면은 후보 개수로 판단하지 않는다. 값은 모두 조회 결과에서 가져온다
# ==============================================================
FINAL_NEXT = ("\n- **일반 수입신고:** 품명·재질·용도를 확인한 뒤 이 후보 번호를 참고해 신고할 수 있어요. 신고 번호의 책임은 신고인에게 있고, 세관 심사에서 달라질 수 있어요."
              "\n- **품목분류 사전심사(선택):** 번호가 애매하거나 세율 차이가 크면, 신고 전에 관세청에 신청해 번호를 미리 확인받을 수 있어요.")  # 최종 제안 카드의 다음 단계 문구
RATE_NOT_ASKED = "이번 질문에서는 세율을 조회하지 않았어요. 세율도 물어보면 알려 드려요."                     # 세율을 묻지 않은 질문
NO_CODE_RATE = "이 번호의 세율 자료 없음"                                                              # 조회했지만 고른 번호의 행이 없음
RATE_FAILED = "세율을 조회하지 못했어요."                                                                    # 물었는데 조회를 건너뛴 안내의 첫 문장
RATE_NO_COUNTRY = f"{RATE_FAILED} 수입국이 적혀 있지 않아요. '한국으로 수입해요'라고 알려 주면 조회해요."
# ==============================================================
# 결과에서 세율을 다루지 않는 나라 이름을 찾음 (사용 제한·누락 안내 문장과 관세율 문서). 없으면 빈 목록
# ==============================================================
def foreign_names(result: ScreenResult) -> list[str]:
    lines: list[str] = [*(result.get("gaps") or []), *(item.get("message") or "" for item in result.get("restrictions") or [])]
    found: list[str] = [name for line in lines if (hit := re.match(r"(.+?) 세율은 다루지 않아요", line)) for name in hit[1].split(", ")]
    found += [doc["territory_name"] for doc in result.get("documents") or []
              if doc.get("kind") == "tariff" and not doc["id"].startswith("TARIFF:KOR:")]                                   # 예전 결과의 다른 나라 관세율 문서
    return list(dict.fromkeys(found))


# ==============================================================
# 최종 제안 카드의 세율 칸에 넣을 한국 세율이 없을 때의 글.
# 세율을 묻지 않은 질문이면 그렇게 알리고, 물었으면 조회하지 못한 이유를 알려요.
# ==============================================================
def missing_rate_text(result: ScreenResult) -> str:
    analysis: dict = result.get("analysis") or {}
    if "tariff" not in (analysis.get("topics") or []):                                                      # 세율을 묻지 않은 질문
        return RATE_NOT_ASKED
    gaps: str = " ".join(result.get("gaps") or [])
    importers: list[str] = analysis.get("importers") or []
    if unsupported := analysis.get("unsupported_countries"):                                                # 지원하지 않는 수입국
        return foreign_rate_notice(list(dict.fromkeys([*unsupported, *foreign_names(result)])))
    if "수입국이 지정되지 않아" in gaps:                                                                         # 도착 나라를 알 수 없음
        return KOREA_ONLY_NOTICE if "수출" in (result.get("question") or "") else RATE_NO_COUNTRY
    if importers and "KOR" not in importers:                                                                # 한국 수입이 아닌 질문 (수출·다른 나라)
        return foreign_rate_notice(foreign_names(result))
    if any(item.get("territory") in importers for item in result.get("restrictions") or []):                # 자료 사용 제한
        return f"{RATE_FAILED} 수입국의 관세율 자료에 사용 제한이 있어요. 사용 제한 안내를 확인해 주세요."
    if "HS 코드를 특정하지 못해" in gaps:                                                                         # 조회할 번호가 없음
        return f"{RATE_FAILED} 품목번호가 확정되지 않았어요."
    if "현재 관세율 자료가 없습니다" in gaps:                                                                        # 조회했지만 자료가 없음
        return f"{RATE_FAILED} 이 번호의 현재 관세율 자료가 없어요."
    return f"{RATE_FAILED} '자세히 보기'의 확인하지 못한 것을 살펴봐 주세요."


# ==============================================================
# 최종 제안 카드 줄: 번호·근거·세율·수입 요건·다음 단계. 상태가 최종 제안으로 표시한 물품만 넣는다
# ==============================================================
def final_lines(result: ScreenResult, item: ItemState) -> list[str]:
    proposal: dict = item["proposal"]
    hs6, code = proposal["hs6"], proposal["hsk10"]
    row: HsCandidate = next((row for row in result.get("hs_candidates") or [] if row["hs6"] == hs6), {"hs6": hs6, "grade": item["grade"]})
    cases: list = deciding_cases(result, row)                                                                               # 같은 번호를 결정한 고시
    basis: str = (f"{colored_tag(NOTICE_TAG).strip()} 연번 {cases[0]['decision']['entry_no']} · "
                  f"{'같은 물품' if row.get('grade') == 'A' else '비슷한 물품'}" if cases
                  else f"{colored_tag(SCHEDULE_TAG).strip()} 제{hs6[:4]}호 규정")
    rates: list = korean_rates(result, hs6)
    rate: str = (f"기본세율 {plain_rate(rates, 'A')} · WTO협정세율 {plain_rate(rates, 'C')}"
                 + (f" :gray[({WTO_HIGHER_NOTE})]" if wto_higher(rates) else "")) if rates else (
        NO_CODE_RATE if has_korean_rates(result) else missing_rate_text(result))
    guide: RateGuide = rate_guide(rates)
    info: dict | None = (result.get("requirements") or {}).get(hs6)

    if info:
        info = info | {"items": [need for need in info.get("items") or [] if need.get("hs_cd") == code]}
    facts: list[str] = list(dict.fromkeys(fact for step in item["selected"].values() for fact in step["facts"]))            # 단계마다 근거가 된 물품 사실
    return [f"✓ **최종 제안: {masked_code(code)} {step_text(proposal['name'])}**", f"물품: {markdown_text(item['name'])}", f"근거: {basis}",
            *([f"확인한 물품 사실: {step_text(' / '.join(facts))}"] if facts else []),
            f"세율{'(한국 수입 기준)' if rates else ''}: {rate}", *([f"예상 적용 세율: {rate_text(guide)} :gray[({guide.reason} {NO_SUM})]"] if rates else []), f"수입 요건: {step_text(requirement_summary(info).removeprefix('수입 요건 '))}",
            f"다음 단계{FINAL_NEXT}"]


# ==============================================================
# 보류 카드 줄: 지금까지 좁힌 번호, 보류한 이유, 확인할 사실과 자료
# ==============================================================
def hold_lines(item: ItemState) -> list[str]:
    left: list[str] = list(dict.fromkeys(condition_text(row) for row in item["conditions"]))                                # 남은 조건
    lines: list[str] = [f"**{markdown_text(item['name'])} · {status_text(item)}**  \n지금까지 좁힌 번호: {masked_code(current_code(item))} {step_text(current_name(item))}", item["hold_text"]]

    if left:
        papers: list[str] = list(dict.fromkeys(name for text in left for name in default_documents(text)))
        lines += ["확인할 사실\n" + "\n".join(f"- {step_text(text)}" for text in left), f"살펴볼 자료: {', '.join(papers)}"]
    return [*lines, "다음 단계: 확인한 사실을 알려 주세요. 필요하면 품목분류 사전심사(선택)를 신청할 수 있어요."]


# ==============================================================
# 번호를 고른 뒤의 카드: 고른 번호 → 알려 준 정보 → 그 번호의 설명 → 살펴본 내용 → 확인 부탁
#   판정 이름('확인 필요')은 쓰지 않고, 정보와 어긋날 때만 경고 색으로 알림. 정보는 사용자가 말한 것만 옮김
# ==============================================================
def reviewed_rows(result: ScreenResult) -> list[dict]:
    return ((case_of(result) or {}).get("tree") or {}).get("review") or []


def told_lines(result: ScreenResult) -> list[str]:
    return list(tidy_choices(result.get("choices"))["facts"])


def selected_names(result: ScreenResult, row: dict) -> tuple[str, list[str]]:
    case: ClassificationCase = case_of(result)
    item: str = next(item["name"] for item in case["items"] if item["item_id"] == row["item_id"])
    return item, path_names(case["tree"], row["item_id"], row["code"]) or ["품명 없음"]


# ==============================================================
# 신고서·신청서에 옮길 물품 설명의 재료: 확인된 내용과 확인이 필요한 내용
#   확인된 내용은 사용자가 한 말을 글자 그대로 나눈 것뿐이고, 빈 항목은 채우지 않고 물을 것으로 넘김
# ==============================================================
def known_details(result: ScreenResult, row: dict) -> tuple[list[tuple[str, list[str]]], list[str]]:
    details: dict = row.get("details") or {}
    known: list[tuple[str, list[str]]] = [(title, list(details.get(name) or [])) for name, (title, _) in DETAIL_FIELDS.items()]
    kept: list[str] = [line for _, lines in known for line in lines]
    pieces: list[str] = [piece.strip() for fact in told_lines(result) for piece in re.split(r"(?<=[.!?])\s+|\n", fact)]
    rest: list[str] = [piece for piece in pieces if piece and not NOT_KNOWN.search(piece)
                       and not any(quote_in(line, piece) or quote_in(piece, line) for line in kept)]
    rest = list(row["left_out"]) if row.get("left_out") else rest  # 첫 질문에서 빠진 말까지 들어 있음
    return known, rest                                                  # rest: 어느 항목에도 넣지 못한 말 (빠뜨리지 않고 따로 보여 줌)


def open_questions(row: dict) -> list[str]:
    details: dict = row.get("details") or {}
    asks: list[str] = [f"'{line['condition']}' 조건을 고르셨는데 \"{line['fact']}\"라고 알려 주셨어요. 어느 쪽이 맞는지 확인해 주세요."
                       for line in row.get("conflicts") or []]                                                              # 고른 조건은 어긋날 때만 물음
    asks += [f"품목번호: {row['reason']}"] if row["verdict"] == "불일치" and row["reason"] else []

    if len(row["code"]) < 10:
        asks.append("품목번호: 아직 10자리까지 고르지 않았어요. 신고에는 10자리 번호가 필요해요.")
    if row.get("asks"):                                                                                                    # 이 물품에 맞춘 질문이 있으면 공통 질문은 쓰지 않음
        return [*asks, *row["asks"]]
    asks += [f"{title}: {question}" for name, (title, question) in DETAIL_FIELDS.items()
             if not details.get(name) and name not in (row.get("covers") or [])]

    if details.get("material") and not any(RATIO.search(line) for line in details["material"]):
        asks.append(f"배합 비율: {RATIO_QUESTION}")
    return asks


REVIEW_TEXT = {"맞음": "알려 준 정보와 어긋나는 점을 찾지 못했음", "확인 필요": "알려 준 정보만으로는 견줄 수 없어 고르신 조건을 따랐음", "불일치": "알려 준 정보와 다른 점이 있음"}


# ==============================================================
# 외부 참고자료: WCO HS 해설서는 저작권 때문에 가져오지 않고 관세청 CLIP 의 원문 조회 화면만 엶
# ==============================================================
def render_outside(code: str) -> None:
    links: dict[str, str] = clip_links(code, date.today().year)

    if not links:
        return
    name, button = st.columns([3, 1], vertical_alignment="center")
    name.markdown(f"WCO HS 해설서 (제{code[:4]}호)  \n관세청 CLIP에서 직접 열람")
    button.link_button("원문 조회", links["note"], width="stretch")

    if "detail" in links:
        name, button = st.columns([3, 1], vertical_alignment="center")
        name.markdown(f"{masked_code(code)} 상세정보 (세율·품명)  \n관세청 CLIP")
        button.link_button("상세 조회", links["detail"], width="stretch")
    st.caption("새 창으로 열려요. 해설서는 이 서비스의 답변이나 설명에 쓰지 않았어요. 비어 보이면 상세정보 화면에서 호의 '해설서' 버튼을 "
               "누른 뒤 '호 해설' 탭을 골라 주세요.")


# ==============================================================
# 고른 번호의 단계별 근거. 화면의 분류 근거와 서식의 분류의견·별지가 같은 값을 씀
# ==============================================================
def row_basis(result: ScreenResult, row: dict, reference: dict | None) -> Basis:
    item, _ = selected_names(result, row)
    return build_basis(case_of(result)["tree"], row, item, reference)


# ==============================================================
# 설명에 쓴 사용자 말과 고른 번호의 분류 조건
# ==============================================================
def render_said(result: ScreenResult, row: dict) -> None:
    known, _ = known_details(result, row)
    item, _ = selected_names(result, row)
    filled: list[tuple[str, list[str]]] = [(name, facts) for name, facts in known if facts]
    chosen: list[str] = condition_lines(row, item)

    if filled:
        st.markdown("알려 주신 말\n" + "\n".join(f"- {name}: {markdown_text(' / '.join(facts))}" for name, facts in filled))
    if chosen:
        st.markdown("고르신 번호의 분류 조건\n" + "\n".join(f"- {markdown_text(line)}" for line in chosen) + "\n\n:gray[출처: 관세율표(HSK) 품명]")


# ==============================================================
# 추가 확인 사항. 물품 설명에는 넣지 않고 따로 보임
# ==============================================================
CHECKS_SHOWN = 3  # 카드에 바로 보이는 줄 수. 전체는 상세 정보에서 봄


def check_lines(row: dict, basis: Basis, standards: list[dict]) -> list[str]:
    return list(dict.fromkeys([*open_questions(row), *standard_questions(standards), *basis.questions]))


def render_checks(asks: list[str]) -> None:
    if not asks:
        return
    more: str = f"\n\n그 밖에 {len(asks) - CHECKS_SHOWN}개는 '추가 확인 사항'에 있어요." if len(asks) > CHECKS_SHOWN else ""
    st.warning("**추가 확인 사항**\n\n" + "\n".join(f"- {markdown_text(text)}" for text in asks[:CHECKS_SHOWN]) + more)


# ==============================================================
# 화면에 보이는 것과 같은 재료를 서식 모듈이 받는 값으로 묶음. text 는 사용자가 고친 최종 물품 설명
# ==============================================================
def form_source(result: ScreenResult, row: dict, basis: Basis, text: str, asks: list[str], standards: list[dict], checked: bool) -> GoodsSource:
    item, _ = selected_names(result, row)
    _, rest = known_details(result, row)
    standard: list[tuple[str, list[str]]] = [("관세청 표준품명과 규격 항목 (참고)", standard_lines(standards))] if standards else []
    return GoodsSource(item=item, code=row["code"], verdict=row["verdict"], details=row.get("details") or {},
                       description=sentence_fields(text, goods_description(row, item)) if checked else {}, others=rest, opinion=opinion(basis),
                       appendix=[*basis_sections(basis), *standard, *note_sections(basis)], english=basis.english, questions=asks,
                       requirement=requirement_summary(info) if (info := row_requirement(result, row)) else "")


# ==============================================================
# 고른 번호의 수입 요건. 10자리를 골랐으면 그 번호의 줄만. 조회하지 않았으면 None
# ==============================================================
def row_requirement(result: ScreenResult, row: dict) -> dict | None:
    info: dict | None = (result.get("requirements") or {}).get(row["code"][:6])

    if info and len(row["code"]) == 10:
        return info | {"items": [need for need in info.get("items") or [] if need.get("hs_cd") == row["code"]]}
    return info


# ==============================================================
# 분류 근거: 관세율표 품목명, 물품과 견준 조건, 단계별 대조표, 설명에 쓴 사실, 고른 기록
# ==============================================================
def render_grounds(result: ScreenResult, row: dict, item: str, names: list[str], basis: Basis) -> None:
    st.markdown("관세율표 품목명\n" + "\n".join(f"{'    ' * depth}- {markdown_text(name)}" for depth, name in enumerate(names))
                + f"\n\n:gray[출처: {markdown_text(basis.sources[0])}]")

    if row.get("quote") and row.get("fact"):
        st.markdown(f"물품과 견준 조건\n- 관세율표의 조건: {markdown_text(row['quote'])}\n- 알려 주신 내용: {markdown_text(row['fact'])}\n"
                    f"- 결과: {REVIEW_TEXT[row['verdict']]}")
    if row["verdict"] == "확인 필요" and row["reason"]:
        st.caption(f"번호를 살펴볼 때 참고한 점: {markdown_text(row['reason'])}")
    st.dataframe([{"단계": level.label, "대조": level.status, "조건(관세율표 품명)": level.name,
                   "견준 기록": " ".join([*level.conflicts, *level.confirmed]) or "-",
                   "같은 자리의 다른 갈래": ", ".join(level.others) or "-"} for level in basis.levels], hide_index=True, width="stretch")
    render_said(result, row)
    render_selection_record(case_of(result), item)


# ==============================================================
# 무엇 중에서 골랐는지 (고친 것은 '다시 고르기'로)
# ==============================================================
def render_selection_record(case: ClassificationCase, item: str) -> None:
    for record in selection_record(case):
        if record["name"] != item:
            continue
        lines: list[str] = []

        for depth, code, name, chosen in record["rows"]:
            text: str = f"{code} {markdown_text(name)}"
            lines.append(f"{'    ' * depth}- {'✔ **' + text + '**' if chosen else text}")
        st.markdown("무엇 중에서 골랐는지\n" + "\n".join(lines))

        if record["others"]:
            st.caption("다른 후보였던 호: " + " · ".join(f"{code} {markdown_text(name[:24])}{'…' if len(name) > 24 else ''}" for code, name in record["others"]))


# ==============================================================
# 관련 법령: 통칙과 부·류의 주 원문, 단계별로 확인한 규정
# ==============================================================
def render_laws(basis: Basis) -> None:
    units: str = "\n".join(f"- {note['unit']}{' (이 호를 직접 적은 규정이 있음)' if note['mentions'] else ''}" for note in basis.notes)
    st.markdown((units or "- 확인한 주 원문이 없어요.") + "\n\n:gray[출처: 관세법 별표 관세율표]")

    for title, found in basis_sections(basis)[2:]:                                                                          # 규정·결정·출처·없는 자료
        st.caption(f"**{title}**  \n" + "  \n".join(markdown_text(line.strip()) for line in found))

    for title, found in note_sections(basis) if basis.notes else []:
        with st.expander(title):
            st.caption("  \n".join(markdown_text(line) for line in found if line.strip()))


def render_cases(basis: Basis, code: str, failed: bool) -> None:
    if failed:
        st.markdown("결정 사례를 조회하지 못했어요. 창을 닫고 '다시 조회'를 눌러 주세요.")
        return
    st.markdown(("\n".join(f"- {markdown_text(line)}" for line in basis.cases) or f"- {masked_code(code[:6])}로 결정한 변경고시 사례를 찾지 못했어요.")
                + "\n\n:gray[출처: 관세청 수출입물품 등에 대한 품목분류 변경고시]")


def requirement_count(info: dict | None) -> str:
    if not info or not info.get("checked"):
        return "확인 필요"
    count: int = len(requirement_groups(info.get("items") or []))
    return f"{count}건" if count else "대상 아님" if info["checked"] >= int(info.get("total") or 0) else "확인 필요"


# ==============================================================
# 예상 적용 세율과 참고 세율. 조건을 모르면 정하지 않고, 서로 더하지 않는다고 알림 (적용 순서: trade_rate_guide_service)
# ==============================================================
def rate_text(guide: RateGuide) -> str:
    return f"{guide.expected.name} {guide.expected.value}" if guide.expected else "정하지 못했어요"


def render_figures(result: ScreenResult, row: dict, rates: list, failed: bool) -> None:
    guide: RateGuide = rate_guide(rates)
    expected, needs = st.columns([3, 1])

    with expected.container(border=True):
        if failed:
            st.markdown("**예상 적용 세율**\n\n관세율을 조회하지 못했어요. 아래에서 다시 조회해 주세요.")
        elif guide.expected:
            st.markdown(f"**예상 적용 세율**\n### :green[{guide.expected.value}] {guide.expected.name}")
            st.caption(guide.reason)
        else:
            st.markdown("**예상 적용 세율**\n### :orange[조건 확인 필요]")
            st.caption(guide.reason)
    needs.metric("수입 요건", requirement_count(row_requirement(result, row)), border=True)
    others: list[RateLine] = [line for line in guide.others() if not line.special or line.kind.startswith("FUS")]
    rest: int = len(guide.others()) - len(others)

    if others and len({line.code for line in others}) == 1:                                                                 # 번호가 여럿이면 어느 번호의 세율인지 헷갈려 팝업에서만 봄
        st.caption(f"**참고 세율** · {NO_SUM}  \n" + "  \n".join(f"{line.name} **{line.value}** · {line.condition}" for line in others)
                   + (f"  \n그 밖에 FTA가 아닌 특혜세율(최빈국 등) {rest}개는 '관세율·수입 요건'에서 볼 수 있어요." if rest else ""))


def render_duties(rates: list, failed: bool) -> None:
    if not rates:
        st.markdown("관세율을 조회하지 못했어요. 창을 닫고 '다시 조회'를 눌러 주세요." if failed else "확인 필요 (조회한 세율이 없어요)")
        return
    guide: RateGuide = rate_guide(rates)
    st.markdown(f"**예상 적용 세율: {rate_text(guide)}**  \n{guide.reason}")
    st.info(f"{NO_SUM} 실제 적용 세율은 원산지, 증명서, 추천, 수입 시기에 따라 세관이 정해요.")
    table([{"구분": "예상 적용" if line == guide.expected else "참고", "세율 종류": line.name, "세율": line.value, "적용 조건": line.condition,
            "HSK": full_code(line.code), "부호": line.kind} for line in ([guide.expected] if guide.expected else []) + guide.others()])
    st.markdown(PRIORITY)
    first: dict = rates[0]
    st.caption(f"한국 수입 기준이에요. FTA는 한미 FTA만 보여 드려요. 유효 기간 {date_text(first['valid_start'])} ~ {date_text(first['valid_end'])}, "
               f"자료 기준일 {date_text(first['source_as_of'])}  \n출처: 관세청 품목번호별 관세율표")


# ==============================================================
# 카드 아래의 상세 항목. 첫 화면을 먼저 보인 뒤 DB 조회를 하나씩 하고, 끝난 항목부터 열 수 있게 함
#   조회한 값과 실패를 상담 화면(session_state)에 두어 다시 그리거나 팝업을 열 때 DB 를 다시 부르지 않음. 모델은 부르지 않음
# ==============================================================
WAITING, LOADING, DONE, EMPTY, FAILED = "대기", "처리 중", "조회 완료", "조회 결과 없음", "조회 실패"
STATE_COLORS = {WAITING: "gray", LOADING: "blue", DONE: "green", EMPTY: "gray", FAILED: "red"}


class DetailItem(NamedTuple):
    name: str
    title: str
    doing: str                                                                                                              # 처리 중 문구
    needs: tuple[str, ...]                                                                                                  # 이 항목이 기다리는 조회
    empty: Callable[[], bool]                                                                                               # 조회했지만 보여 줄 것이 없는지
    show: Callable[[], None]                                                                                                # 팝업 안의 내용


def detail_loads() -> dict[tuple[str, str], tuple[str, object]]:
    return st.session_state.setdefault("detail_loads", {})                                                                  # {(조회 이름, 번호): (상태, 값)}


def load_detail(name: str, code: str, read: Callable[[], object]) -> None:
    if (name, code) in detail_loads():
        return
    try:
        found: object = read()
        detail_loads()[name, code] = (DONE if found else EMPTY, found)
    except Exception as error:                                                                                              # 연결 실패·시간 초과. 다시 조회를 누를 때까지 다시 부르지 않음
        logging.getLogger(__name__).warning("상세 조회 실패 (%s): %s", name, type(error).__name__)
        detail_loads()[name, code] = (FAILED, None)


def forget_failed(code: str) -> None:
    for kept in [kept for kept, (state, _) in detail_loads().items() if kept[1] == code and state == FAILED]:
        detail_loads().pop(kept)


def render_standards(standards: list[dict]) -> None:
    st.markdown("**관세청 표준품명과 규격 항목 (참고)**\n" + "\n".join(("- " if not line.startswith("    ") else "    - ") + markdown_text(line.strip(" ·"))
                                                            for line in standard_lines(standards)[:-1]))
    st.caption(f"신고할 때 적는 항목을 알려 주는 자료예요. 이 물품의 확인된 규격이 아니고, 번호를 정하는 근거로 쓰지 않아요.  \n출처: {STANDARD_SOURCE}")


class SelectedDetails:
    result: ScreenResult
    row: dict                                                                                                               # 고른 번호의 검토 결과
    key: str                                                                                                                # 카드마다 다른 위젯 키
    text: str = ""                                                                                                          # 사용자가 고친 최종 물품 설명
    checked: bool = True                                                                                                    # 설명을 서식에 넣어도 되는지

    def __init__(self, result: ScreenResult, row: dict, key: str) -> None:
        self.result, self.row, self.key, self.code = result, row, key, row["code"]
        self.item, self.names = selected_names(result, row)
        self.items: list[DetailItem] = [
            DetailItem("grounds", "분류 근거와 법령", "분류 근거 조회 중", ("reference",), lambda: False, self.show_grounds),
            DetailItem("duties", "관세율·수입 요건", "관세율 및 수입 요건 조회 중", ("rates",), lambda: not self.value("rates"), self.show_duties),
            DetailItem("cases", "결정 사례", "관련 결정 사례 조회 중", ("reference",), lambda: not self.basis().cases, self.show_cases),
            DetailItem("checks", "추가 확인 사항", "추가 확인 사항 조회 중", ("standards", "reference"), lambda: not self.asks(), self.show_checks),
            DetailItem("outside", "외부 참고자료", "외부 참고 링크 준비 중", (), lambda: False, lambda: render_outside(self.code)),
            DetailItem("form", "공식 서식 작성", "공식 서식 자료 준비 중", ("standards", "reference"), lambda: False, self.show_form)]

    # 이번 상담에서 이미 조회한 세율이 있으면 DB 를 부르지 않음
    def found(self, name: str) -> tuple[str, object] | None:
        if name == "rates" and (rates := korean_rates(self.result, self.code[:6])):
            return DONE, rates
        return detail_loads().get((name, self.code))

    def value(self, name: str) -> object:
        return (self.found(name) or (WAITING, None))[1]

    def failed(self, name: str) -> bool:
        return (self.found(name) or (WAITING, None))[0] == FAILED

    def basis(self) -> Basis:
        return row_basis(self.result, self.row, self.value("reference"))

    def asks(self) -> list[str]:
        return check_lines(self.row, self.basis(), self.value("standards") or [])

    # ==============================================================
    # 자리를 먼저 그림. 이미 조회한 항목은 처음부터 완료로 보임
    # ==============================================================
    def draw(self, figures, checks) -> None:
        self.figures, self.checks = figures, checks
        self.slots: dict[str, tuple] = {}
        self.opened: set[str] = set()

        for item in self.items:
            name, state = st.columns([3, 2], vertical_alignment="center")
            self.slots[item.name] = (name.empty(), state.empty())
        self.refresh("")

    def refresh(self, loading: str) -> None:
        if "figures" not in self.opened:
            if self.found("rates"):
                self.opened.add("figures")
                with self.figures.container():
                    render_figures(self.result, self.row, self.value("rates") or [], self.failed("rates"))
            else:
                self.figures.caption("예상 적용 세율: 관세율 조회 중...")
        if "asks" not in self.opened and self.found("standards") and self.found("reference"):
            self.opened.add("asks")
            with self.checks.container():
                render_checks(self.asks())
        for item in self.items:
            self.draw_item(item, loading)

    def draw_item(self, item: DetailItem, loading: str) -> None:
        name, state = self.slots[item.name]
        waiting: list[str] = [need for need in item.needs if not self.found(need)]

        if item.name in self.opened:
            return
        if waiting:
            if f"wait_{item.name}" not in self.opened:                                                                       # 같은 버튼을 한 번에 두 번 그리지 않음
                self.opened.add(f"wait_{item.name}")
                name.button(item.title, key=f"wait_{item.name}_{self.key}", disabled=True, type="tertiary")
            shown: str = LOADING if loading in item.needs else WAITING
            state.badge(f"{item.doing}..." if shown == LOADING else WAITING, icon="spinner" if shown == LOADING else None, color=STATE_COLORS[shown])
            return
        self.opened.add(item.name)
        clicked: bool = name.button(item.title, key=f"open_{item.name}_{self.key}", type="tertiary", icon=":material/open_in_new:")

        if any(self.failed(need) for need in item.needs):                                                                   # 실패해도 가진 자료는 열어 볼 수 있음
            state.button(f"{FAILED} · 다시 조회", key=f"retry_{item.name}_{self.key}", icon=":material/refresh:", on_click=forget_failed, args=(self.code,))
        else:
            shown = EMPTY if item.empty() else DONE
            state.badge("작성 가능" if item.name == "form" else "열기 가능" if item.name == "outside" else shown, color=STATE_COLORS[shown])
        if clicked:
            st.dialog(item.title, width="large")(item.show)()

    # ==============================================================
    # 아직 없는 값만 하나씩 조회하고, 끝날 때마다 그 값을 기다리던 항목을 바꿈
    # ==============================================================
    def fill(self) -> None:
        reads: dict[str, Callable[[], object]] = {
            "rates": lambda: read_korean_rates(self.code) if len(self.code) >= 6 else (),
            "standards": lambda: list(read_standard_items(self.code)) if len(self.code) == 10 else [],
            "reference": lambda: read_reference(note_units(self.code[:2]), self.code[:6])}

        for name, read in reads.items():
            if self.found(name):
                continue
            self.refresh(name)
            load_detail(name, self.code, read)
            self.refresh("")

    # ==============================================================
    # 팝업 내용. 이미 조회한 값만 보임
    # ==============================================================
    def heading(self) -> None:
        st.markdown(f"**{masked_code(self.code)} {markdown_text(self.names[-1])}**")

    def show_grounds(self) -> None:
        self.heading()
        grounds, laws = st.tabs(["분류 근거", "법령·주 규정"])

        with grounds:
            render_grounds(self.result, self.row, self.item, self.names, self.basis())
        with laws:
            render_laws(self.basis())

    def show_duties(self) -> None:
        self.heading()
        duties, needs = st.tabs(["관세율·FTA", "수입 요건"])

        with duties:
            render_duties(self.value("rates") or [], self.failed("rates"))
        with needs:
            info: dict | None = row_requirement(self.result, self.row)
            st.markdown(markdown_text(requirement_summary(info).removeprefix("수입 요건 ")) if info else "확인 필요 (조회한 요건이 없어요)")
            render_requirements({"requirements": {self.code[:6]: info}} if info else {})

    def show_cases(self) -> None:
        self.heading()
        render_cases(self.basis(), self.code, self.failed("reference"))

    def show_checks(self) -> None:
        self.heading()
        st.markdown("\n".join(f"- {markdown_text(text)}" for text in self.asks()) or "더 확인할 것이 없어요.")

        if standards := self.value("standards"):
            render_standards(standards)

    def show_form(self) -> None:
        render_form(form_source(self.result, self.row, self.basis(), self.text, self.asks(), self.value("standards") or [], self.checked), self.key)


# 결과마다 한 번 이 자리가 보이게 화면을 옮김. 아래 내용이 늦게 그려져 밀리므로 3초 동안 맞추고, 사용자가 움직이면 멈춤
scroll_here = components.component("trade_scroll_here", css="i { display: block; height: 1px; scroll-margin-top: 5rem; }", js="""
export default function ({ data, parentElement }) {
  const mark = parentElement.querySelector("i") || parentElement.appendChild(document.createElement("i"));
  if (mark.dataset.run === data.run) return;
  mark.dataset.run = data.run;
  let moved = false;
  const stop = () => { moved = true; };
  for (const name of ["wheel", "touchstart", "pointerdown", "keydown"]) window.addEventListener(name, stop, { once: true, capture: true });
  for (const wait of [300, 900, 1800, 3000]) setTimeout(() => { if (!moved && mark.dataset.run === data.run) mark.scrollIntoView({ block: "start" }); }, wait);
}
""")


# ==============================================================
# 고른 번호까지의 분류 경로와 다시 고르기. 트리는 누른 자리 바로 아래에 열리고, 카드의 나머지와 상담 내용은 그대로 둠
#   reopened: 트리를 그리는 함수 (candidate_tree_view 가 이 파일을 쓰므로 받아서 부름)
# ==============================================================
def render_path(result: ScreenResult, row: dict) -> None:
    steps: list[tuple[str, str]] = path_steps(case_of(result)["tree"], row["item_id"], row["code"])
    lines: list[str] = []

    for depth, (code, name) in enumerate(steps):
        text: str = " · ".join(part for part in (code, markdown_text(name)) if part)
        lines.append("\u2003" * (depth - 1) + ("└ " if depth else "") + (f":green[**{text}**]" if depth == len(steps) - 1 else text))
    st.caption("선택한 품목분류 경로")
    st.markdown("  \n".join(lines))


def render_reopen(result: ScreenResult, reopened: Callable[[ScreenResult], None] | None) -> None:
    run: str = tree_run(result)

    if not reopened or not (result.get("choices") or {}).get("case"):
        return
    if st.session_state.get("tree_reopen") == run:
        st.button("다시 고르기 취소", key=f"tree_cancel_{run}", on_click=st.session_state.pop, args=("tree_reopen", None))
        reopened(result)
    elif followups_used() < RULE_MAX_FOLLOWUPS:
        st.button("다시 고르기", key=f"tree_reopen_button_{run}", on_click=st.session_state.__setitem__, args=("tree_reopen", run))


# ==============================================================
# 고른 번호 카드: 번호와 품목명 → 분류 경로와 다시 고르기 → 예상 적용 세율과 참고 세율 → 물품 설명 → 추가 확인 사항 요약 → 상세 항목과 상태
#   긴 내용은 팝업으로 엶. 물품 설명은 사용자가 고친 글이 그대로 서식으로 넘어감
#   반환: 아직 조회하지 않은 항목을 채울 카드 목록. 화면의 나머지를 다 그린 뒤 fill 을 부름
# ==============================================================
def render_selected_card(result: ScreenResult, reopened: Callable[[ScreenResult], None] | None = None) -> list[SelectedDetails]:
    cards: list[SelectedDetails] = []

    for index, row in enumerate(reviewed_rows(result)):
        item, names = selected_names(result, row)
        key: str = f"{index}_{card_key(result, row)}"

        with st.container(border=True, key=f"selected_card_{key}"):
            st.markdown(f":green-badge[품목 선택 완료] **{markdown_text(item)} · 고르신 번호**")
            st.markdown(f"### {masked_code(row['code'])} {markdown_text(names[-1])}")
            render_path(result, row)

            if index == 0:                                                          # 트리 하나에 물품이 모두 들어 있어 한 번만 둠
                render_reopen(result, reopened)

            if row["verdict"] == "불일치":
                text: str = f"**알려 주신 정보와 다른 점이 있어요**  \n{markdown_text(row['reason'])}"

                if row["alternatives"]:
                    text += "  \n함께 비교할 번호: " + " · ".join(masked_code(code) for code in row["alternatives"])
                st.warning(text)
            elif row["reason"] and row["verdict"] == "맞음":
                st.caption(f"살펴본 내용: {markdown_text(row['reason'])}")
            st.caption("선택하신 항목이 맞는지 확인해 주세요. 관세청이 확정한 번호가 아니에요. 다르면 위의 '다시 고르기'를 눌러 주세요.")
            details: SelectedDetails = SelectedDetails(result, row, key)
            figures = st.empty()
            details.text = render_goods_description(row, item, key, fingerprint(f"{result.get('question', '')}\n{row['item_id']}\n{row['code']}"))

            if rest := known_details(result, row)[1]:
                st.caption(f"설명에 넣지 않은 말: {markdown_text(' / '.join(rest))} (필요하면 위 글에 직접 넣어 주세요)")
            details.checked = render_description_check(row, key)
            details.draw(figures, st.empty())
        cards.append(details)
    return cards


# ==============================================================
# 최종 제안 카드와 보류 카드. 어느 쪽인지는 상태가 정하고 화면은 그대로 그린다
# ==============================================================
def render_final_card(result: ScreenResult) -> None:
    for item in proposals(case_of(result)):
        with st.container(border=True, key=f"final_card_{item['item_id']}_{detail_key(result)}"):
            st.markdown("  \n".join(final_lines(result, item)))
    for item in main_items(result):
        if item["status"] == "HELD":
            with st.container(border=True, key=f"hold_card_{item['item_id']}_{detail_key(result)}"):
                st.markdown("\n\n".join(shown_text(result, line) for line in hold_lines(item)))


# ==============================================================
# Agent 배정 순서·경과 시간·모델 사용량을 화면에 표시
# 사용량은 Workflow의 LangChain 콜백 집계이며 Guardrails와 임베딩 호출은 제외한다.
# ==============================================================
def render_run(result: ScreenResult) -> None:
    if result.get("agent_log"):                                                                                             # 단계별 Supervisor 기록이 존재하는 경우에만 실행 경로 노출
        with st.expander("Agent 실행 경로"):                                                                                    # 기본 답변 화면을 간결하게 유지하면서 Agent 세부정보 제공
            table([{"Agent": item["agent"], "배정 사유": item["reason"], "시간(초)": item["seconds"]}                              # 노드별 기록을 사용자가 비교할 열 이름으로 변환
                   for item in result["agent_log"]])

    if usage := result.get("llm_usage"):                                                                                    # :=로 사용량을 저장하고 있는 경우에만 표시
        st.caption(f"LLM 호출 {usage['calls']}회 · 입력 {usage['input_tokens']:,} · 출력 {usage['output_tokens']:,} 토큰 "
                   "(Guardrails·임베딩 제외)")                                                                                   # LangChain Callback 집계 범위를 제외 대상과 함께 안내


# ==============================================================
# 최신 판정과 검증 시도 횟수 및 복구 방식을 표시
# 판정 자체가 없는 검색 전용 및 조기 종료 상태에서는 생략한다.
# ==============================================================
def render_verification(result: ScreenResult) -> None:
    verification = result.get("verification")                                                                               # 검색 전용·조기 종료일 수 있어 검증 키를 선택적으로 읽음

    if not verification:
        return
    st.subheader("Verification Agent 검증")                                                                                   # 실제 검증 결과가 있을 때 판정 영역 표시
    recovery = RECOVERY_LABELS.get(verification.get("recovery"))                                                            # 복구가 없거나 알 수 없는 경우 빈 값 유지
    st.write(f"판정: **{VERDICT_LABELS.get(verification['verdict'], verification['verdict'])}** · "
             f"검증 {verification['attempts']}회" + (f" · 복구: {recovery}" if recovery else ""))                                # 최신 판정·검증 횟수와 수행된 복구 종류를 한 줄로 표시


# ==============================================================
# 답변 검토에 사용한 HS 후보와 번호별 품명 표를 표시
# ==============================================================
def render_candidates(result: ScreenResult) -> None:
    if result.get("hs_candidates"):                                                                                         # 모델이 선택한 검토 후보가 있는 경우에만 후보 표 생성
        st.subheader("HS 후보 (확정 분류가 아닙니다)")                                                                                 # 모델 선택 후보가 있을 때 확정 법적 분류와 구분해 표시
        table([{"대상": item["component"], "HS": masked_code(item["hs6"]), "품목명": item["name"],                 # 코드·대상·품명·후보 출처·선택 이유를 표 행으로 가공
                "고른 근거": shown_text(result, item["basis"]), "이유": shown_text(result, item["reason"]),
                **({"근거 등급": GRADE_LABELS[item['grade']], "등급 이유": shown_text(result, item.get("grade_reason"))}
                   if item.get("grade") else {})} for item in result["hs_candidates"]])

    if result.get("code_names"):
        st.subheader("번호의 품목명")                                                                                             # 번호만 나온 답변을 읽을 수 있도록 이름 표 영역 생성
        table([{"HS": masked_code(code), "품목명": name} for code, name in result["code_names"].items()])               # 문자열 코드의 자릿수 구분을 복원해 행 목록 생성


# 그래프 탐색에서 따라간 경로. 재변경 후보는 확정 이력이 아니라고 표시한다

# ==============================================================
# 그래프 탐색 상태와 탐색별 경로를 화면에 표시
# 실패·정책 제한은 경고, 실행됐지만 경로가 없으면 별도 안내를 표시한다.
# 경로의 원천 연결 성격과 DB 근거 확보 여부를 열로 구분한다.
# ==============================================================
def render_graph(graph: GraphTrace | None) -> None:

    if not graph:
        return
    st.subheader("결정 사이의 관계 (그래프 탐색)")

    if graph["status"] != "DONE":                                                                                           # FAILED나 RESTRICTED는 탐색 결과가 없는 정상 DONE과 다르게 표시
        st.warning("그래프 탐색에 실패했습니다." if graph["status"] == "FAILED" else "정책에 따라 그래프를 탐색하지 않았습니다.")
        return

    for step in graph["traversals"]:

        if not step["paths"]:                                                                                               # 시작 정보 부족으로 건너뛴 탐색과 관계를 찾지 못한 탐색은 여기서 빈 경로로 표시
            st.caption(f"{step['label']}: 찾은 연결이 없습니다.")
            continue
        st.markdown(f"**{step['label']}**")
        table([{"결정 연번": path["entry_no"], "공표일": path["published_on"],
                "성격": "원천에서 확인되는 연결" if path["confirmed"] else "재변경 후보 (확정 아님)",
                "경로": path["text"], "근거로 읽음": "예" if path["evidence_id"] else "-"} for path in step["paths"]])


# ==============================================================
# 근거 문서의 출처·제공처·이용 안내·원문 링크를 표시
# 답변 완료 상태에서는 본문에 ID가 들어간 문서만 출처 표에 남긴다.
# ==============================================================
def render_sources(result: ScreenResult) -> None:
    documents: list[EvidenceDocument] = result.get("documents", [])                                                         # 오류·조기 종료에도 안전하도록 근거 키를 빈 목록 기본값으로 읽음

    if result["status"] == "ANSWERED":                                                                                      # 출처 표를 답변에서 ID를 확인할 수 있는 문서로 제한
        documents = [doc for doc in documents if doc["id"] in result["answer"]]                                             # 최종 답변 본문이 인용한 ID만 출처 표에 남김

    if not documents:
        return
    documents = merged_rules(documents)                                                                                     # 같은 주의 여러 청크는 한 줄로
    st.subheader("품목분류·관세 근거 출처")                                                                                           # 실제 근거가 있는 경우만 출처 요약 테이블 표시
    table([{"근거 ID": doc["id"], "자료": document_title(result, doc), "원천": doc["source"]["title"], "제공": doc["source"]["provider"],          # 출처 메타데이터를 화면 열 이름으로 구성
            "안내": doc["source"].get("notice"), "URL": doc["source"]["url"]} for doc in documents],
          column_config={"URL": st.column_config.LinkColumn()})


# ==============================================================
# DB 관세율 문서의 중첩 행을 기준일과 함께 한 표로 펼침
# 국가 세번·종류·원문·해석 값을 화면에 각각 전달한다.
# ==============================================================
def render_rates(result: ScreenResult) -> None:
    rows: list[dict[str, object]] = []                                                                                      # 문서별 세율 행을 한 행 단위 테이블 데이터로 펼쳐 모음
    for doc in result.get("documents", []):                                                                                 # 근거 문서를 순서대로 확인
        if doc["kind"] != "tariff":                                                                                         # 검색 사례가 아닌 정형 관세 문서만 표에 사용
            continue                                                                                                        # 다음 문서로 이동
        extra: list = [rate for rate in doc.get("hidden_rates") or []                                                      # 제한 밖이지만 고른 번호의 행
                       if rate["national_code"] == chosen_code(result, doc["hs6"])]
        for rate in [*doc["rates"], *extra]:                                                                                # 문서에 포함된 개별 세율 행을 표 행으로 변환
            rows.append({"수입국": doc["territory_name"], "HS": masked_code(doc["hs6"]), "국가 세번": full_code(rate["national_code"]),         # 한 세율 행이 표의 한 행이 됨
                        "세율 종류": rate["rate_kind"], "원문": rate["raw"], "해석": rate["value"],
                        "유효 시작": date_text(rate["valid_start"]), "유효 종료": date_text(rate["valid_end"]),
                        "자료 기준일": date_text(rate["source_as_of"])})

    if rows:                                                                                                                # 현재 실행에서 구조화된 관세율 행이 존재
        st.subheader("관세율 조회 결과")                                                                                           # 정형 관세 행이 실제 존재하는 경우에만 표 제목 표시
        table(rows)                                                                                                         # 동일한 열 순서로 정렬된 자료를 Streamlit DataFrame으로 표시


# ==============================================================
# 검색 근거 원문과 벡터·키워드·융합 순위를 접을 수 있는 영역에 표시
# ==============================================================
def render_evidence(result: ScreenResult) -> None:
    st.subheader("검색 결과와 근거")                                                                                               # 검색 청크와 답변 근거를 확인할 영역을 생성

    for doc in result.get("documents", []):
        with st.expander(f"{document_title(result, doc)} [{doc['id']}]"):
            st.text(doc["text"])                                                                                            # Markdown 실행 없이 DB·검색 본문을 그대로 표시

    if result.get("chunk_hits"):                                                                                            # 검색 결과가 있을 때만 순위 설명을 펼칠 수 있게 표시
        with st.expander("검색 순위"):                                                                                          # 상세 순위는 펼쳐 볼 수 있는 하위 영역에 배치
            table([{"구분": hit["group"], "위치": hit["unit_locator"], "최종": hit["final_rank"],                                 # 벡터·BM25·최종 결합 결과를 비교할 표 행 구성
                    "벡터": hit["vector_rank"], "키워드": hit["keyword_rank"], "근거 사용": hit["used"]}
                   for hit in result["chunk_hits"]])


# ==============================================================
# 규정 단계: 류 → 부·류의 주 → 호 경로와 근거 등급 (갈림 질문 폼은 render_result 가 답변 바로 아래에 그린다)
# ==============================================================
def render_rule_path(result: ScreenResult) -> None:
    path: RulePath | None = result.get("rule_path")                                                                         # 규정 단계를 쓰지 않은 실행이면 None

    if not path:                                                                                                            # 규정 단계 결과가 없으면 표시하지 않음
        return
    st.subheader("분류 경로 (관세율표 규정 단계)")                                                                                      # 결정사례가 없어도 규정으로 좁힌 경로
    badge: str = result.get("badge") or "보류"                                                                                # 답변 전체 근거 등급
    render_grade_line(badge, candidates=result.get("hs_candidates"))                                                        # 배지와 사전심사 안내 (후보마다 다르면 번호별)
    labels = {"kept": "후보", "excluded": "주로 제외", "moved_in": "주가 옮겨 준 류", "confirmed": "사용자가 맞다고 고름"}                       # 류 상태 이름
    table([{"류": masked_code(row["chapter"]), "류 이름": row["name"], "상태": labels[row["status"]], "이유": shown_text(result, row["reason"]),
            "판단에 쓴 주 조항": row["note_quote"]} for row in path["chapters"]])                                                  # ① 류 후보와 ② 주 판단

    if path["headings"]:                                                                                                    # ③ 고른 호
        table([{"호": masked_code(row["heading"]), "호 이름": row["name"], "구성품": row["component"], "이유": shown_text(result, row["reason"]),
                "인용 확인": "호 이름에 있음" if row["quote_found"] else "확인 안 됨"} for row in path["headings"]])

    for point in result.get("branch_points") or []:                                                                         # 분류가 갈리는 지점
        st.caption(f"갈림 지점: {shown_text(result, point)}")

    if path["fallback"]:                                                                                                    # 모델 실패로 대신 쓴 방법
        st.caption(f"대체 경로: {path['fallback']}")
    render_note_texts(result.get("documents") or [], path)                                                                  # 주 원문 전체는 접어 둠


# ==============================================================
# 규정 단계가 읽은 부·류의 주 원문 전체: 단위마다 접힌 칸 하나 (화면에는 판단에 쓴 조항만 먼저 보인다)
# 답변 근거에 들어간 규정 문서를 단위 이름으로 묶어 청크 순서대로 잇는다.
# ==============================================================
def render_note_texts(documents: list[EvidenceDocument], path: RulePath) -> None:
    units: set[str] = {f"관세율표 {unit}" for unit in path["notes_used"]}                                                       # 규정 단계가 읽은 주 단위 제목

    for title, group in grouped_rules(documents).items():                                                                   # 단위별 규정 문서 묶음
        if title not in units:                                                                                              # 규정 단계와 상관없는 규정은 상세 보기에만
            continue
        text: str = "\n".join(doc["text"].split("\n", 1)[-1] for doc in group)                                              # 청크 본문만 이어 붙임(위치 줄 제외)

        with st.expander(f"{title.removeprefix('관세율표 ')} 원문 전체 ({len(text):,}자, 펼쳐 보기)"):
            st.text(text)                                                                                                   # Markdown 해석 없이 원문 그대로


# ==============================================================
# 출처 목록용: 같은 주 단위의 청크 문서를 첫 문서 하나로 합치고 위치를 범위로 바꾼다 (다른 문서는 그대로)
# ==============================================================
def merged_rules(documents: list[EvidenceDocument]) -> list[EvidenceDocument]:
    groups = grouped_rules(documents)                                                                                       # 단위별 묶음
    merged: list[EvidenceDocument] = []                                                                                     # 화면에 보일 문서 목록
    seen: set[str] = set()                                                                                                  # 이미 넣은 단위 제목

    for doc in documents:                                                                                                   # 원래 순서 유지
        if doc["kind"] != "rule":
            merged.append(doc)
        elif doc["title"] not in seen:                                                                                      # 단위의 첫 청크 자리에 한 줄
            group = groups[doc["title"]]
            first, last = group[0]["locator"].split(" ~ ")[0], group[-1]["locator"].split(" ~ ")[-1]                        # 위치 범위
            locator = first if first == last else f"{first} ~ {last}"
            merged.append(doc | {"locator": locator + (f" (청크 {len(group)}개)" if len(group) > 1 else "")})
            seen.add(doc["title"])
    return merged


# ==============================================================
# 규정 문서를 단위 제목별로 묶는다 (같은 주의 여러 청크 → 한 묶음, 문서 순서 유지)
# ==============================================================
def grouped_rules(documents: list[EvidenceDocument]) -> dict[str, list[EvidenceDocument]]:
    groups: dict[str, list[EvidenceDocument]] = {}                                                                          # {단위 제목: [청크 문서]}

    for doc in documents:                                                                                                   # 규정 문서만
        if doc["kind"] == "rule":
            groups.setdefault(doc["title"], []).append(doc)
    return groups


DOCUMENT_HEADER = "### 확인할 자료"                                                                                              # 모름이 있을 때 답변이 결론 다음에 두는 제목
HARD_WORDS = re.compile(r"여부|해당|확인|통칙|자료:|근거|품목분류")                                                                         # 서류 이름에 섞이면 코드 문장으로 바꾸는 어려운 말
DOCUMENT_NAME = re.compile(r"표|서$|서류|도면|사진|라벨|설명서|카탈로그|명세|증명|성적서|사양")                                                       # 서류 이름다운 끝말
DEFAULT_DOCUMENTS = [(r"재질|성분|함량|원료|소재|섬유|%|무엇으로", ["성분표", "원재료표"]),                                                        # 무엇으로 만들었나
                     (r"가공|제조|공정|볶|굽|건조|압착|조리|열처리|만들", ["제조공정서"]),                                                          # 어떻게 만들었나
                     (r"기능|용도|작동|구조|회전|전달|부품|장치|기계|움직|쓰", ["제품 설명서", "도면"]),                                                # 무엇을 하나
                     (r"포장|판매|소매|라벨|세트|용량", ["포장 라벨"])]                                                                     # 어떻게 파나


# ==============================================================
# 더 알려 주면 좋은 물품 사실. 상태가 정한 질문을 글로만 보이고, 답은 맨 아래 입력창 하나로 받음
# ==============================================================
def render_more_facts(result: ScreenResult) -> None:
    if followups_used() >= RULE_MAX_FOLLOWUPS:
        st.info(f"이 상담에서 이어서 답하기를 {RULE_MAX_FOLLOWUPS}번 했어요. 더 확인이 필요하면 관세청 품목분류 사전심사를 권해요.")
        st.button("새 상담 시작", key=f"limit_new_{detail_key(result)}", on_click=new_consultation)
        return
    questions: list[SplitQuestion] = case_of(result)["questions"]

    if questions:
        lines: list[str] = [f"- {markdown_text(shown_text(result, row['question']))}" + (f" :gray[(예: {markdown_text(shown_text(result, facts))})]" if facts else "")
                            for row in questions for facts in [" / ".join(option["fact"] for option in question_options(row))]]
        st.markdown("**더 좁히려면 알려 주세요** (아는 것만)\n" + "\n".join(lines))
    st.caption("더 알려 줄 사실이나 궁금한 점은 맨 아래 입력창에 써 주세요.")


NOTICE_TAG = "[관세청 품목분류 고시]"                                                                                                # 보기 글 끝의 관세청 품목분류 고시 표시
SCHEDULE_TAG = "[관세율표]"                                                                                                     # 고시 없이 관세율표 규정으로 좁힌 후보 (2026-12-22 사용자 요청: 두 근거를 이름으로 구분)


# ==============================================================
# 후보의 근거 표시 글: 고시가 있으면 [관세청 품목분류 고시], 없으면 [관세율표]
# ==============================================================
def source_tag(backed: bool) -> str:
    return NOTICE_TAG if backed else SCHEDULE_TAG                                                                           # 후보 번호를 정한 고시가 검색됐는지로만 정함


# ==============================================================
# 근거 표시 글을 색 Markdown 으로 (고시 초록·관세율표 회색). 없으면 빈 문자열
# ==============================================================
def colored_tag(tag: str | None) -> str:
    if not tag:                                                                                                             # 표시가 없으면
        return ""                                                                                                           # 빈 문자열
    color: str = BASIS_COLORS["notice"] if NOTICE_TAG in tag else BASIS_COLORS["schedule"]                                  # 고시 초록·관세율표 회색
    return f" :{color}[**\\[{tag.strip()[1:-1]}\\]**]"                                                                      # 대괄호를 글자로 막은 굵은 색 표시


GENERIC_NAME = re.compile(r"^(?:기타|그 밖의|그밖의)")                                                                              # 소호 이름만으로는 무엇인지 알 수 없는 이름


def short_name(name: str) -> str:
    parts: list[str] = re.split(r"\s*>\s*", name)                                                                           # 6자리 품명은 "호 이름 > 소호 이름" 꼴
    text: str = parts[-1] if len(parts) == 1 or not GENERIC_NAME.match(parts[-1]) else parts[0]                             # 끝 이름이 "기타"처럼 뜻이 없으면 호 이름
    text = re.split(r"[\[(（,]", text)[0].strip(" ,ㆍ·").replace("ㆍ", "·")                                                    # 괄호 속 예시·설명과 쉼표 뒤 나열은 빼고 가운뎃점은 읽기 쉬운 점으로
    return text                                                                                                             # 이름은 줄이지 않음 (2026-12-22 사용자 요청)


# ==============================================================
# 문자열의 짧은 지문 (위젯 키에 쓰는 8자리)
# ==============================================================
def fingerprint(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]                                                               # 같은 문장이면 같은 값


# ==============================================================
# 결과 화면에서 제출한 답이 있으면 같은 질문으로 다시 실행할 요청을 만든다 (없으면 None)
# ==============================================================
def pending_request() -> QuestionRequest | None:
    choices: ChoiceAnswers | None = st.session_state.pop("pending_choices", None)
    note: str = st.session_state.pop("pending_note", "") or ""                                                              # 사용자 말풍선 글 (한 번 꺼내면 지움, 중복 실행 방지)
    answers: list[dict[str, str]] = st.session_state.pop("pending_answers", None) or []                                     # 말풍선에 보일 답 줄
    question: str = (st.session_state.get("result") or {}).get("question", "")                                              # 앞 결과의 질문 문장

    if choices is None or not question:                                                                                     # 꺼낼 답이 없거나 질문이 없으면 실행하지 않음 (빈 답 {} 은 처음부터 다시)
        return None
    return QuestionRequest(question=question, search_only=False, started=perf_counter(), choices=choices,
                           note=note or "고른 답으로 이어서 답변", answers=answers)


# ==============================================================
# 대화형 화면: 이번 상담의 질문·고른 답과 답변을 채팅처럼 위에서 아래로 쌓는다
# 화면에 쌓이는 대화는 보여 주기용이다. 모델에는 원래 질문과 확인된 사실 목록(choices)만 넘긴다.
# 질문하기(새 질문)는 대화와 사실을 비우고, 고른 답·직접 쓴 사실·답 빼기는 같은 상담에 이어 쌓는다.
# ==============================================================
CHAT_TURNS = 20                                                                                                             # 화면에 남기는 대화 말풍선 수 (오래된 것부터 지움, 모델 입력과 무관)
TYPED_FACT_CHARS = 200                                                                                                      # 입력창에 직접 쓴 사실 한 문장의 글자 수


# ==============================================================
# 이번 요청과 결과를 대화에 덧붙인다. 새 질문(choices 가 None)이면 앞 대화를 비우고 시작
# ==============================================================
def add_turns(request: QuestionRequest, result: ScreenResult) -> None:
    if request.choices is None:                                                                                             # 새 질문이면 앞 상담에서 고친 물품 설명을 잇지 않음
        st.session_state.pop("goods_kept", None)
    turns: list[dict[str, str]] = [] if request.choices is None else list(st.session_state.get("turns") or [])              # 새 질문이면 새 대화
    turns.append({"role": "user", "text": request.note or request.question}
                 | ({"answers": request.answers} if request.answers else {}))                                               # 사용자 말풍선: 질문, 고른 답(답 줄), 직접 쓴 사실
    number: int = sum(turn["role"] == "assistant" for turn in turns) + 1                                                    # 몇 번째 답변인지
    turns.append({"role": "assistant", "text": turn_summary(result), "line": turn_line(result, number)}                    # 이전 답변으로 접힐 때 보일 글
                 | ({"asked_only": True} if result.get("status") == "ANSWERED" and only_asks(result.get("choices")) else {}))         # 묻기만 한 차례는 이어서 답한 횟수에 넣지 않음
    st.session_state["turns"] = turns[-CHAT_TURNS:]


# ==============================================================
# 지난 답변 말풍선에 남길 글: 출처 이름으로 바꾼 답변 본문 (실패·검색 전용은 상태 문구)
# ==============================================================
NUMBER_FIRST = re.compile(r"(?<![\w.(])(\d{4}\.\d{2})\(([^()\d][^()]{0,40})\)")                                             # "8471.30(휴대용 자동자료처리기계)" 꼴(괄호 안에 괄호 없는 것만)


def name_first(text: str) -> str:
    return NUMBER_FIRST.sub(lambda found: f"{found.group(2)}({found.group(1)})", text)                                      # 번호(이름) → 이름(번호)


def turn_summary(result: ScreenResult) -> str:
    if "error" in result:                                                                                                   # 실행 실패
        return f"실행에 실패했습니다: {result['error']}"
    answer: str = result.get("answer") or ""                                                                                # 검색 전용은 답변이 없음
    return shown_answer(result) if answer else STATUS_LABELS[result["status"]]


# ==============================================================
# 지난 답변의 한 줄 요약: "1차: 식탁용품(3924.□□-□□□□) · 호 단계 · 관세율표 기준". 그때 저장한 상태를 그대로 쓴다
# 상태가 없으면 후보, 후보도 없으면 상태 문구나 답변 첫 문장 앞부분
# ==============================================================
def turn_line(result: ScreenResult, number: int) -> str:
    if "error" in result:
        return f"{number}차: 실행 실패"
    badge: str = f" · {GRADE_LABELS.get(result['badge'], result['badge'])}" if result.get("rule_path") and result.get("badge") else ""  # 규정 단계를 쓴 실행만
    items: list[ItemState] = main_items(result)

    if items:
        more: str = f" 외 {len(items) - 1}개" if len(items) > 1 else ""
        return f"{number}차: {item_label(items[0])}{more} · {STAGE_LABELS[items[0]['stage']]} 단계 · {status_text(items[0])}{badge}"
    candidates: list[HsCandidate] = result.get("hs_candidates") or []

    if candidates:
        more = f" 외 {len(candidates) - 1}개" if len(candidates) > 1 else ""
        return f"{number}차: {short_name(candidates[0]['name'])}({masked_code(candidates[0]['hs6'])}) 후보 {source_tag(bool(deciding_cases(result, candidates[0])))}{more}{badge}"
    first: str = turn_summary(result).split("\n", 1)[0]
    return f"{number}차: {first[:60]}{'…' if len(first) > 60 else ''}{badge}"


# ==============================================================
# 지난 답변: 한 줄 요약만 보이고 답변 전체는 접는다
# ==============================================================
def render_previous_answer(turn: dict[str, str]) -> None:
    markdown_hover(turn.get("line") or "이전 답변")                                                                             # □□□□ 에 마우스를 올리면 10자리 목록

    if turn.get("text", "").strip():                                                                                        # 답변 전체는 접힌 칸에
        with st.expander("이 답변 전체 보기"):
            st.markdown(turn["text"].replace("~", "\\~"))


# ==============================================================
# 사이드바: 지금까지 확인된 사실(고른 답·직접 쓴 사실·류 답)과 항목별 지우기, 새 상담
# 항목을 지우면 그 답을 뺀 사실로 같은 질문을 다시 답한다
# ==============================================================
def render_fact_sidebar(box=None) -> None:
    if not rule_navigation_enabled():                                                                                       # 규정 단계를 끄면 이어서 답하기가 없으므로 사이드바도 없음
        return
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과
    choices: ChoiceAnswers = tidy_choices(result.get("choices"))                                                            # 지금 반영된 답
    items: list[tuple[str, str, str]] = ([("fact", fact, fact) for fact in choices["facts"]]
                                         + [("confirmed", code, f"제{int(code)}류에 해당함") for code in choices["confirmed_chapters"]]
                                         + [("rejected", code, f"제{int(code)}류는 아님") for code in choices["rejected_chapters"]])

    limited: bool = followups_used() >= RULE_MAX_FOLLOWUPS                                                                  # 이어서 답하기 상한에 닿았는지

    with box or st.sidebar:                                                                                                 # 자동 답 버튼보다 위에 잡아 둔 자리(없으면 사이드바 끝)
        st.subheader("지금까지 확인된 사실")

        if not items:                                                                                                       # 아직 답이 없음
            st.caption("맨 아래 입력창에 사실을 쓰면 여기에 쌓입니다. 궁금한 점은 사실로 쌓지 않고 그 차례 답변에서 다룹니다.")

        for kind, value, label in items:                                                                                    # 항목마다 지우기 버튼
            left, right = st.columns([6, 1])
            left.markdown(shown_text(result, label))

            if right.button("✕", key=f"drop_{kind}_{fingerprint(value)}", help="이 답을 빼고 다시 답변", disabled=limited):
                dropped = without_choices(choices, {value} if kind == "fact" else set(), {value} if kind == "confirmed" else set(),
                                          {value} if kind == "rejected" else set())
                queue_choices(dropped | {"case": case_of(result)}, f"뺀 답: {label}")

        if len(choices["facts"]) >= RULE_MAX_FACTS:                                                                         # 상한에 닿으면 오래된 답부터 빠진다는 안내
            st.caption(f"사실은 최근 {RULE_MAX_FACTS}개까지만 질문에 붙입니다.")

        if items and st.button("답 모두 비우고 다시 답변", disabled=limited):                                                         # 같은 질문을 처음 상태로
            queue_choices({"facts": [], "case": case_of(result)}, "답을 모두 비우고 다시 답변")
        st.button("새 상담", type="primary", on_click=new_consultation, help="대화와 확인된 사실을 모두 비웁니다")


# ==============================================================
# 이번 상담에서 이어서 답한 횟수 (첫 답변 뒤의 답변 수)
# ==============================================================
def followups_used() -> int:
    answers: int = sum(turn["role"] == "assistant" and not turn.get("off_topic") and not turn.get("asked_only") for turn in st.session_state.get("turns") or [])  # 이번 상담의 답변 수
    return max(0, answers - 1)


# ==============================================================
# 같은 상담에 이어서 답할 사실 묶음을 맡기고 화면을 다시 실행 (pending_request 가 꺼낸다)
# ==============================================================
def queue_choices(choices: ChoiceAnswers, note: str, answers: list[dict[str, str]] | None = None) -> None:
    st.session_state["pending_choices"] = choices                                                                           # 다음 실행에서 꺼낼 답
    st.session_state["pending_answers"] = answers or []                                                                     # 말풍선에 보일 답 줄
    st.session_state["pending_note"] = note                                                                                 # 사용자 말풍선에 보일 글
    st.rerun()


# ==============================================================
# 새 상담: 대화·결과·맡긴 답·질문 칸을 비운다 (버튼 콜백이라 위젯 값도 바꿀 수 있다)
# ==============================================================
def new_consultation() -> None:
    for key in ("goods_kept", "turns", "result", "pending_choices", "pending_note", "pending_answers"):                   # 상담 상태와 고른 10자리를 비움
        st.session_state.pop(key, None)
    st.session_state["question_text"] = ""                                                                                  # 새 물품을 바로 쓸 수 있게 질문 칸을 비움


# ==============================================================
# 맨 아래 입력창의 제출 콜백: 쓴 말을 다음 실행에서 꺼내게 맡긴다 (콜백은 스크립트보다 먼저 실행됨)
# ==============================================================
def keep_typed() -> None:
    st.session_state["typed_said"] = st.session_state.get("followup_text") or ""                                            # 입력창이 비워지기 전에 따로 보관


# ==============================================================
# 트리를 고르는 중인지와 그 트리의 키. 고르는 중에 입력창에 쓴 말은 트리 상담이 받음 (candidate_tree_view)
# ==============================================================
def tree_run(result: ScreenResult) -> str:
    return fingerprint(f"{result.get('question', '')}\n{result['classification']['turn']}")


def tree_open() -> bool:
    result: ScreenResult = st.session_state.get("result") or {}

    if "error" in result or not result.get("classification"):
        return False
    return is_asking(result["classification"]) or st.session_state.get("tree_reopen") == tree_run(result)


# ==============================================================
# 맨 아래 입력창에 직접 쓴 문장("겉감은 폴리에스터예요")으로 같은 상담의 이어서 답하기 요청을 만든다
# 입력창은 render_followup_input 이 답변을 만든 뒤에 그리므로 여기서는 맡겨 둔 말만 꺼낸다. 반환: 요청 또는 None
# ==============================================================
def followup_request() -> QuestionRequest | None:
    text: str = st.session_state.pop("typed_said", "") or ""                                                                # 제출한 말 (한 번 꺼내면 지움, 중복 실행 방지)

    if text and tree_open():
        st.session_state["tree_typed"] = text
        return None
    return said_request(text) if text else None                                                                             # 입력창 말을 사실·질문·모름으로 나눌 이어서 답하기 요청으로


# ==============================================================
# 맨 아래 입력창을 지금 결과에 맞춰 그린다. 답변을 만들기 전에 그리면 앞 결과를 보고 숨기거나 보여서 한 차례 늦다
# 결과가 없거나 실패한 화면에서는 그리지 않는다
# ==============================================================
def render_followup_input(choosing: bool = False) -> None:
    if not rule_navigation_enabled():                                                                                       # 규정 단계를 끄면 입력창을 그리지 않음
        return
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과

    if not result.get("question") or "error" in result:                                                                     # 이어 갈 상담이 없음
        return
    place = st.container() if choosing or reviewed_rows(result) else st                                                                              # 트리에서는 화면 끝에 이어 붙임 (아래에 고정하면 고를 때 화면이 튐)
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                              # 상한에 닿으면 입력창만 막아 둠
        place.chat_input(f"이어서 답하기는 한 상담에 {RULE_MAX_FOLLOWUPS}번까지예요. 사이드바의 새 상담을 눌러 주세요.", disabled=True)
        return
    place.chat_input("물품 정보나 궁금한 점을 써 주세요 (예: 겉감은 폴리에스터예요, 두 번호는 뭐가 달라요?)" if choosing
                     else "더 알려 줄 물품 정보나 궁금한 점을 쓰면 이어서 답합니다 (예: 겉감은 폴리에스터예요, 한미 FTA 세율은 얼마예요?)",
                  key="followup_text", on_submit=keep_typed)                                                                # 제출하면 콜백이 말을 맡긴 뒤 스크립트가 다시 실행됨


# ==============================================================
# 말 한 줄로 같은 상담의 이어서 답하기 요청을 만든다 (맨 아래 입력창과 사이드바 자동 답이 함께 쓴다)
# 결과가 없거나 실패한 화면, 빈 말이면 None
# ==============================================================
def said_request(text: str) -> QuestionRequest | None:
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과
    fact: str = " ".join(text.split())[:TYPED_FACT_CHARS]                                                                   # 공백 정리·길이 제한

    if not fact or not result.get("question") or "error" in result:                                                         # 빈 말이거나 이어 갈 상담이 없음
        return None
    choices: ChoiceAnswers = answer_choices(case_of(result), result.get("choices"), said=fact)                              # 앞 상태와 답에 이번 말을 이음
    st.session_state.pop("pending_choices", None)                                                                           # 같은 실행에 맡긴 답이 있으면 이 말을 우선
    st.session_state.pop("pending_note", None)
    st.session_state.pop("pending_answers", None)
    return QuestionRequest(question=result["question"], search_only=False, started=perf_counter(), choices=choices, note=fact)


# ==============================================================
# 사이드바 자동 답: 지금 상담이 연속형·실사용 대화 예시이면 빠진 사실을 차례로 보내는 버튼 (누른 재실행에서만 요청 반환)
# ==============================================================
def auto_answer_request() -> QuestionRequest | None:
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과

    if not result.get("question") or "error" in result:                                                                     # 이어 갈 상담이 없음
        return None
    return render_auto_answers(result["question"], followups_used(), RULE_MAX_FOLLOWUPS, rule_navigation_enabled(), said_request)  # 같은 상한·같은 경로로 이어서 답함


# ==============================================================
# 질문을 처리하는 동안 상담 화면 전체를 덮는 로딩 막
#   st 스크립트가 도는 동안에만 보이는 CSS 라, 오류·중지·시간 초과로 끝나면 지우지 못했어도 저절로 풀림
#   남은 시간을 알 수 없어 퍼센트 없이 움직이는 막대만 둠. 누르기와 글쓰기를 막고, 앞 상담 내용은 뒤에 그대로 보임
# ==============================================================
COVER_CSS = """
.work-cover { display: none; position: fixed; inset: 0; z-index: 999980; align-items: center; justify-content: center;
  background: rgba(255, 255, 255, .62); cursor: progress; }
.stApp[data-test-script-state="running"] .work-cover { display: flex; }
.stApp[data-test-script-state="running"]:has(.work-cover) [data-testid="stSidebar"] { pointer-events: none; opacity: .55; }
.stApp[data-test-script-state="notRunning"] .st-key-work_progress:has(.work-cover) { display: none; }  /* 중지로 끝나면 돌던 진행 칸도 숨김 */
.work-cover-box { width: min(26rem, 86vw); padding: 1.4rem 1.6rem; border-radius: 12px; background: #fff; color: #1f2937;
  box-shadow: 0 10px 34px rgba(15, 23, 42, .2); }
.work-cover-box b { display: block; font-size: 1.05rem; }
.work-cover-box p { margin: .35rem 0 .9rem; font-size: .92rem; color: #4b5563; }
.work-cover-bar { height: 6px; border-radius: 3px; overflow: hidden; background: #e5e7eb; }
.work-cover-bar i { display: block; width: 35%; height: 100%; border-radius: 3px; background: #16a34a; animation: work-cover-move 1.4s ease-in-out infinite; }
@keyframes work-cover-move { from { transform: translateX(-100%); } to { transform: translateX(290%); } }
"""
cover_guard = components.component("trade_cover_guard", js="""
export default function () {
  const blocked = (event) => {
    const cover = document.querySelector(".work-cover");
    if (!cover) { window.removeEventListener("keydown", blocked, true); return; }
    if (getComputedStyle(cover).display === "none" || /^F\\d+$/.test(event.key)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
  };
  setTimeout(() => window.addEventListener("keydown", blocked, true), 0);
  return () => window.removeEventListener("keydown", blocked, true);
}
""")
# (단계 이름에 든 말, 화면 문구) 앞에서부터 맞는 것 하나. 단계 이름은 각 패키지의 Workflow·Controller 가 알려 줌
WORK_TEXTS = [("준비", "자료 조회를 준비하고 있어요"), ("입력 말 나누기", "하신 말씀을 읽고 있어요"), ("입력 가드레일", "안전성 검사와 질문 분석을 하고 있어요"),
              ("질문 분석", "질문을 분석하고 있어요"), ("관계", "결정 사례 사이의 관계를 찾고 있어요"), ("고시", "관세청 결정 사례와 규정을 DB에서 찾고 있어요"),
              ("규정", "분류 후보를 구성하고 있어요"), ("후보", "품목번호 후보를 확인하고 있어요"), ("관세율 확인", "관세율을 조회하고 있어요"), ("답변", "답변을 작성하고 있어요"),
              ("근거 검증", "답변이 근거와 맞는지 확인하고 있어요"), ("출력 가드레일", "답변의 안전성을 검사하고 있어요"), ("결과 정리", "수입 요건을 조회하고 결과를 정리하고 있어요")]
REVIEW_TEXT_SHOWN = "고르신 번호를 확인하고 물품 설명을 작성하고 있어요"


class WorkCover:
    place: object                                                 # 막을 그릴 자리
    text: object                                                  # 문구만 바꾸는 자리

    def __init__(self, place, key: str, first: str) -> None:
        self.place = place
        area = place.container()

        with area:
            cover_guard(key=f"cover_guard_{key}")
        self.text = area.empty()
        self.show(first)

    def show(self, text: str) -> None:
        self.text.html(f"<style>{COVER_CSS}</style><div class='work-cover' role='status' aria-live='polite'><div class='work-cover-box'>"
                       f"<b>처리하고 있어요</b><p>{html.escape(text)}...</p><div class='work-cover-bar'><i></i></div></div></div>")

    def close(self) -> None:
        self.place.empty()


def work_text(step: str, reviewing: bool) -> str:
    if reviewing and "규정" in step and "검색" not in step:                                                                    # 번호를 고른 뒤에는 이 단계가 검토와 물품 설명 작성
        return REVIEW_TEXT_SHOWN
    return next((text for word, text in WORK_TEXTS if word in step), re.sub(r"\s*\(.*?\)", "", step))


def reviewing_choice(choices: ChoiceAnswers | None) -> bool:
    return bool((((choices or {}).get("case") or {}).get("tree") or {}).get("selected"))


# ==============================================================
# 답변을 기다리는 동안 단계별 진행 칸 (st.status 안)
# Workflow·Controller 가 단계가 바뀔 때마다 이 객체를 단계 이름으로 부른다(같은 스레드).
#   끝난 단계: "✓ 질문 살펴보기 · 3.2초", 지금 단계: "▶ 근거를 확인하며 답 쓰기 …", 같은 단계를 다시 하면 "(다시)"
#   제목에는 지금까지 걸린 시간. 끝나면 제목을 "답변 준비 끝 · 25초"로 바꾸고 접는다(단계 기록은 펼치면 보임)
# Streamlit 은 처리 중간에 화면을 저절로 다시 그리지 않으므로 시간은 단계가 바뀔 때만 늘어난다.
# ==============================================================
class StepBoard:

    # ==============================================================
    # 인스턴스 멤버 변수
    # ==============================================================
    box: object                                                                                                             # st.status 칸
    slot: object                                                                                                            # 칸 안의 단계 목록 자리
    steps: list[list]                                                                                                       # [단계 이름, 시작 시각, 걸린 초 또는 None, 결과 (문구, 색) 또는 None]
    started: float                                                                                                          # 처음 만든 시각
    cover: WorkCover | None                                                                                                 # 화면 전체를 덮는 로딩 막
    reviewing: bool                                                                                                         # 고른 번호를 정리하는 요청인지

    # ==============================================================
    # 진행 칸 초기화: st.status 칸과 그 안의 목록 자리, 시작 시각
    # ==============================================================
    def __init__(self, box, cover: WorkCover | None = None, reviewing: bool = False) -> None:
        self.box, self.slot, self.steps, self.started = box, box.empty(), [], perf_counter()                                # 상태 칸·목록 자리·단계 목록·시작 시각
        self.cover, self.reviewing = cover, reviewing

    # ==============================================================
    # 새 단계 시작: 앞 단계를 닫고 이름을 더한 뒤 제목에 지금까지 걸린 시간
    # ==============================================================
    def __call__(self, step: str) -> None:
        now: float = perf_counter()                                                                                         # 지금 시각
        self.close(now)                                                                                                     # 앞 단계를 끝난 것으로
        name: str = f"{step} (다시)" if any(row[0].removesuffix(" (다시)") == step for row in self.steps) else step             # 같은 단계를 다시 하면 (다시)
        self.steps.append([name, now, None, None])                                                                          # [이름, 시작, 걸린 초, 결과]
        self.draw(f"{PROGRESS_TITLE} · {now - self.started:.0f}초 지남")                                                       # 지금까지 걸린 시간을 제목에

        if self.cover:
            self.cover.show(work_text(step, self.reviewing))

    # ==============================================================
    # 방금 끝난(또는 지금) 단계에 결과 한 줄(문구, 색)을 붙이고 다시 그림
    # ==============================================================
    def note(self, text: str, tone: str = "gray") -> None:                                                                  # 방금 끝난(또는 지금) 단계에 결과 한 줄
        if not self.steps:                                                                                                  # 단계가 아직 없으면
            return                                                                                                          # 붙일 곳 없음
        self.steps[-1][3] = (text, tone if tone in STEP_TONES else "gray")                                                  # 마지막 단계에 (문구, 색)
        self.draw(f"{PROGRESS_TITLE} · {perf_counter() - self.started:.0f}초 지남")                                            # 다시 그림

    # ==============================================================
    # 마지막 단계가 아직 열려 있으면 걸린 초를 적어 닫음
    # ==============================================================
    def close(self, now: float) -> None:
        if self.steps and self.steps[-1][2] is None:                                                                        # 앞 단계를 끝난 것으로
            self.steps[-1][2] = now - self.steps[-1][1]                                                                     # 걸린 초 = 지금 - 시작

    # ==============================================================
    # 단계마다 화면 줄: ✓ 이름 · 초 (결과는 다음 줄에 색으로), 지금 단계는 ▶ 굵게
    # ==============================================================
    def lines(self) -> list[str]:
        shown: list[str] = []                                                                                               # 화면 줄 (지역 변수)
        for name, _start, seconds, result in self.steps:                                                                    # 단계마다
            head: str = f"✓ {name} · {seconds:.1f}초" if seconds is not None else f"▶ **{name}** …"                          # 끝난 단계는 ✓와 초, 지금 단계는 ▶ 굵게
            tail: str = f"  \n\u3000↳ :{STEP_TONES[result[1]]}[{step_text(result[0])}]" if result else ""                   # 결과는 다음 줄에 색으로(들여쓰기는 전각 공백)
            shown.append(head + tail)                                                                                       # 단계 줄 + 결과 줄
        return shown                                                                                                        # 줄 목록

    # ==============================================================
    # 단계 목록과 상태 칸 제목·상태를 다시 그림
    # ==============================================================
    def draw(self, title: str, **state) -> None:
        self.slot.markdown("  \n".join(self.lines()) or "시작하는 중 …")                                                         # 단계 줄을 한 Markdown 으로
        self.box.update(label=title, **state)                                                                               # 상태 칸 제목·상태 갱신

    # ==============================================================
    # 끝: 마지막 단계를 닫고 제목을 '답변 준비 끝 · 초 · 단계 수'로 바꾼 뒤 접음 (실패면 오류 표시)
    # ==============================================================
    def finish(self, ok: bool = True) -> None:
        if self.cover:                                                                                                      # 성공·실패 모두 덮개부터 걷음
            self.cover.close()
        now: float = perf_counter()                                                                                         # 끝난 시각
        self.close(now)                                                                                                     # 마지막 단계 닫기
        count: str = f" · {len(self.steps)}단계" if self.steps else ""                                                        # 단계 수
        title: str = (f"답변 준비 끝 · {now - self.started:.0f}초{count} (눌러서 처리 과정 보기)" if ok                                    # 끝: 걸린 시간·단계 수, 실패: 문제 안내
                      else f"처리 중 문제가 생겼어요 · {now - self.started:.0f}초{count}")
        self.draw(title, state="complete" if ok else "error", expanded=False)                                               # 완료/오류 표시하고 접음


STEP_TONES = {"gray": "gray", "green": "green", "red": "red", "orange": "orange"}                                           # 결과 줄 색: 보통·통과·멈춤·다시


# ==============================================================
# 진행 칸 결과 글에서 색 칸을 깨는 글자(\\ [ ] * _)만 막음
# ==============================================================
def step_text(text: str) -> str:
    return re.sub(r"([\\\[\]*_])", r"\\\1", text)                                                                           # 색 칸을 깨는 글자만 막음
