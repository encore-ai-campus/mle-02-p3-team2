# 원본: simple_project_graph, sync_packages.py 로 복사
"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

대화형 화면: 이번 상담의 질문·고른 답과 답변을 말풍선으로 쌓고, 최신 답변만 전체 결과를 그린다.
말풍선에는 핵심 결론·후보 요약·갈림 질문만 두고 나머지(검증·실행 경로·근거)는 "자세히 보기" 안에 둔다.
사이드바는 확인된 사실과 빼기·새 상담, 맨 아래 입력창은 이어서 답하기다 (TRADE_RULE_NAVIGATION=0 이면 둘 다 숨김).

보여 주지 않는 것: 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료, 검증을 통과하지 못한 답변의 문장.
"""

from dataclasses import dataclass, field                                                                                    # 화면 질문 요청 값을 담는 데이터 클래스
import hashlib                                                                                                              # 위젯 키에 붙일 결과 지문
import html                                                                                                                 # 마우스 풍선(title) 글 이스케이프
import logging                                                                                                              # 화면 실행 예외를 종류만 남겨 진단
import re                                                                                                                   # 확인할 자료 줄의 류 번호·서류 이름 고르기
from time import perf_counter                                                                                               # 실행 버튼부터 결과가 돌아올 때까지 시간을 측정

import pandas as pd                                                                                                         # 행 dict 목록을 Streamlit이 표시할 DataFrame으로 변환
import streamlit as st                                                                                                      # 위젯·세션 상태·결과 표시 API

from ..service.trade_answer_service import readable_answer                                                                  # 근거 ID를 읽을 수 있는 표시용 인용으로 변환
from ..service.data_usage_service import KOREA_ONLY_NOTICE, foreign_rate_notice
from ..repository.trade_repository import date_text                                                                         # DB 기준일 문자열을 날짜 표시 형식으로 변환
from ..llm_provider import LLM_LABELS                                                                                       # RAGAS 채점 LLM 선택지
from ..service.ragas_score_service import score_answer                                                                      # 답변 하나의 RAGAS 채점
from ..model.evidence_model import EvidenceDocument                                                                         # 근거 문서 자료형
from ..model.graph_model import GraphTrace                                                                                  # 그래프 탐색 결과 자료형
from ..model.search_model import HsCandidate                                                                                # 구성품별 HS 후보 자료형
from ..model.rule_model import either_or, ChoiceAnswers, RulePath                                                                      # 규정 단계 결과와 사용자 답
from ..service.trade_evidence_grade_service import ADVANCE_RULING, GRADE_COLORS, GRADE_LABELS, GRADE_NOTES                  # 근거 등급 이름과 사전심사 안내
from ..service.trade_rule_navigation_service import chapter_checks, merged_choices, rule_navigation_enabled, tidy_choices, without_choices, remember_unknowns  # 사용자 답 잇기·빼기·류 확인 고르기
from ..model.trade_result_model import ScreenResult, TradeResult                                                            # Controller 결과와 화면 저장 결과 자료형
from ..config import DATA_SOURCE_NOTICE, DATA_SOURCE_TITLE, RULE_MAX_FACTS, RULE_MAX_FOLLOWUPS                              # 화면에 표시할 데이터 출처·이용 조건
from .golden_example_view import golden_groups, render_golden_hint, render_golden_source                                    # 예시 질문: 단계별 골든셋 초안 20건 (docs/05_평가/골든셋/ATaR_단계별_초안)
from .question_kind_view import render_auto_answers                                                                         # 연속형 대화 자동 답 (docs/SCREEN_QUESTION_KINDS.json)

PROGRESS_TITLE = "답변을 준비하는 중이에요"                                                                                            # 진행 단계 칸 제목 (경과 시간이 뒤에 붙음)
RULING_REQUEST = "확정하려면 관세청 품목분류 사전심사를 신청해 관세청 판단을 받으세요."                                                                   # 보류 화면 결론 끝 안내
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
    st.caption("참고용 정보이며 법적 효력이 없습니다. 품목분류와 적용 세율을 확정하지 않습니다. 한국으로 수입하는 물품만 다루며 원산지는 따지지 않습니다. FTA 협정세율은 한미 FTA만 참고로 보여 줍니다(원산지 증명 필요). 수출 물품은 HS 6자리까지만 참고해 주세요.")                                                             # 결과의 참고 성격과 법적 판단 한계를 입력 단계에서 안내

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
    for key in [key for key in st.session_state if str(key).startswith("free_")]:
        st.session_state[key] = ""                                                                                          # 질문 칸의 자유 칸에 남은 무관한 말은 비움 (다음에 또 보내지 않게)
    return True


# ==============================================================
# Controller 가 돌려준 결과에 질문과 실행 시간을 덧붙여 session_state 에 저장
# ==============================================================
def save_result(request: QuestionRequest, result: TradeResult) -> None:
    seconds: float = perf_counter() - request.started                                                                       # 버튼 클릭부터 결과 수신까지의 경과 시간(초)
    saved: ScreenResult = result | {"question": request.question, "seconds": seconds}                                       # 화면에 필요한 값을 덧붙인 복사본
    if keep_previous(request, saved):                                                                                       # 무관한 말이면 앞 후보·카드 유지
        return
    add_turns(request, saved)                                                                                               # 대화에 질문·답변 말풍선을 덧붙임
    st.session_state["result"] = saved                                                                                      # 결과 dict 를 복사해 화면에 필요한 값을 덧붙임


# ==============================================================
# 실행 중 예외를 종류만 남겨 session_state 에 저장 (접속 정보가 섞일 수 있는 메시지는 담지 않는다)
# ==============================================================
def save_error(error: Exception, request: QuestionRequest | None = None) -> None:
    logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)                                                 # 예외 종류만 로그에 남겨 인증 정보 노출 방지
    st.session_state["result"] = {"error": type(error).__name__,                                                            # 접속 정보가 섞일 수 있는 메시지는 담지 않는다
                                  "guard_unavailable": str(error) == "guard_unavailable"}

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
    if row.get("options"):                                                                                                  # 갈림 질문 답은 질문 칸과 같은 가지 모양으로
        return tree_answer(row)
    question: str = row.get("question") or ""                                                                               # 무엇에 답했는지 헷갈리지 않게 질문 전체
    badge: str = row["answer"].replace("[", "\\[").replace("]", "\\]")
    answer: str = f":{row.get('color', 'gray')}-badge[{badge}]" + (f" **{markdown_text(row['text'])}**" if row.get("text") else "")
    return f":gray[{markdown_text(question)}]  \n{answer}" if question else answer


# ==============================================================
# 말풍선의 가지: 질문(회색) 아래 보기를 ├ └ 로 모두 보이고, 고른 줄은 선택 표시(●)·굵게(직접 쓴 말은 그 뒤),
# 나머지는 빈 표시(○)로 흐리게. 색으로 고른 줄을 가리지 않는다(2026-12-22 사용자 요청)
# ==============================================================
def tree_answer(row: dict) -> str:
    options: list[str] = row["options"]
    lines: list[str] = [f":gray[{markdown_text(row['question'])}]"] if row.get("question") else []

    for index, label in enumerate(options):
        mark: str = "└" if index == len(options) - 1 else "├"                                                               # 마지막 보기는 끝 가지
        if label == row.get("picked"):
            typed: str = f" **{markdown_text(row['text'])}**" if row.get("text") else ""
            lines.append(f"{mark} ● **{markdown_text(label)}**{typed}")                                                     # 고른 보기: 선택 표시 ●와 굵게, 직접 쓴 말은 뒤에
        else:
            lines.append(f":gray[{mark} ○ {markdown_text(label)}]")                                                         # 고르지 않은 보기: 빈 표시 ○, 회색
    return "  \n".join(lines)


def markdown_text(text: str) -> str:
    return "".join("\\" + char if char in "\\`*_{}[]()#+!|~<>:$" else char for char in " ".join(text.split()))              # 사용자가 쓴 글이 Markdown·배지 문법으로 읽히지 않게


# ==============================================================
# 최신 답변 아래의 RAGAS 채점 LLM 선택과 버튼. 누를 때만 고른 LLM 으로 채점하고, 점수와 채점 모델을 답변·LLM 별로 보관
# ==============================================================
def render_ragas(result: ScreenResult) -> None:
    answer: str = result.get("answer") or ""
    contexts: list[str] = [str(doc["text"]) for doc in result.get("documents") or [] if doc.get("text")]

    if result.get("status") != "ANSWERED" or not answer or not contexts:                                                    # 채점할 답변·근거가 없으면 버튼을 두지 않음
        return
    llm: str = st.radio("RAGAS 채점 LLM", list(LLM_LABELS), format_func=LLM_LABELS.get, key="ragas_llm", horizontal=True,
                        help="채점에만 쓰고 답변에는 영향이 없어요. 임베딩은 항상 OpenAI API 예요.")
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
def show_saved_result() -> None:
    result: ScreenResult | None = st.session_state.get("result")                                                            # 최근 결과
    turns: list[dict[str, str]] = list(st.session_state.get("turns") or [])                                                 # 이번 상담의 말풍선

    if result and not turns:                                                                                                # 대화 기록 없이 결과만 있는 경우(이전 방식으로 저장된 결과)
        turns = [{"role": "user", "text": result.get("question", "")}, {"role": "assistant", "text": ""}]

    for index, turn in enumerate(turns):                                                                                    # 위에서 아래로
        with st.chat_message(turn["role"]):
            if turn["role"] == "user":                                                                                      # 사용자 말: 고른 답이면 "내 답 N개" 줄, 아니면 그대로
                render_user_turn(turn)
            elif index == len(turns) - 1 and result:                                                                        # 최신 답변은 전체 결과
                render_result(result)
                render_ragas(result)
            else:
                render_previous_answer(turn)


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
        shown: str = " · ".join(f"{dotted(code)} :{GRADE_COLORS[grade]}-badge[{GRADE_LABELS[grade]}]" for code, grade in grades.items())  # 번호마다 점 표기와 등급 배지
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
    st.caption(f"실행 시간 {result['seconds']:.1f}초")


# ==============================================================
# 저장된 실행 dict를 대화 말풍선 안에 표시: 핵심 결론 → 후보 요약 → 갈림 질문 → (자세히 보기) 나머지
# 정상 응답은 따로 알리지 않는다. 차단 또는 범위 밖이면 후보·근거를 그리기 전에 반환한다.
# ==============================================================
def render_result(result: ScreenResult) -> None:
    remember_national(result)                                                                                               # 말풍선 □□□□ 풍선에 쓸 10자리 목록

    if "error" in result:                                                                                                   # 예외 결과에는 정상 상태·근거 키가 없어 오류 안내만
        st.error(f"시스템 오류 (ERROR): {result['error']}")                                                                      # 화면에 저장된 예외 종류 코드만 표시
        st.write("안전성 검사를 실행하지 못해 답변하지 않았습니다." if result.get("guard_unavailable")
                 else "검색 또는 답변 실행에 실패했습니다. 터미널 로그를 확인하세요.")
        return                                                                                                              # 오류 결과에는 정상 답변 렌더링을 이어가지 않음
    if result.get("off_topic"):                                                                                             # 이번 말은 답하지 않고 앞 결과를 다시 보임
        st.warning(OFF_TOPIC_NOTE)
    status = result["status"]                                                                                               # Controller가 결정한 답변·검색·보류 상태

    if status == "ANSWERED" and (result.get("analysis") or {}).get("procedure"):                                            # 물품 없는 FTA·관세 절차 질문
        render_procedure(result)
        return                                                                                                              # 후보·세율·근거가 없으므로 안내만 보임
    reason = result.get("blocked_reason") or result.get("withheld_reason")                                                  # 차단 사유가 없으면 보류 사유를 화면 설명에 사용
    label = STATUS_LABELS[status] + (f" · 사유: {REASON_LABELS.get(reason, reason)}" if reason else "")                       # 등록된 사유는 한글화하고 새 사유 코드는 그대로

    withheld_rule: bool = status == "WITHHELD" and bool(result.get("rule_path"))                                            # 규정 단계 보류는 노란 띠 대신 결론 카드와 주의사항 칸
    if status != "ANSWERED" and not withheld_rule:                                                                          # 정상 응답은 따로 알리지 않고 검색 전용·보류·차단만 알림
        {"SEARCH_ONLY": st.info, "WITHHELD": st.warning, "BLOCKED": st.error}[status](label)
    for line in (result.get("choices") or {}).get("turn_changes") or []:                                                    # 이번 답이 앞 답과 달라 앞 답을 지웠으면 그 사실을 먼저 알림
        st.warning(line)                                                                                                    # 앞 답을 말없이 무시하지 않게 (2026-12-22 사용자 시험)
    remainder: str = ""                                                                                                     # 자세히 보기에 넣을 답변 나머지
    unknowns: list[str] = (result.get("choices") or {}).get("turn_unknowns") or []                                          # 이번 차례에 잘 모르겠다고 한 것
    documents: list[str] = document_lines("", unknowns)[0]                                                                  # 답변이 없어도(검색 전용) 모름이 있으면 자료 안내

    if status != "SEARCH_ONLY":                                                                                             # 검색 전용 결과에는 답변이 없음
        readable = name_first(readable_answer(result["answer"], result.get("documents", []))).replace("~", "\\~")           # 번호 뒤 이름을 이름(번호)로, 날짜 범위의 ~ 가 취소선이 되지 않게
        documents, readable = document_lines(readable, unknowns)                                                            # 모름에 대한 확인할 자료는 따로 꺼내 결론 아래에
        conclusion, _, remainder = readable.partition("\n\n")                                                               # 첫 빈 줄에서 핵심 결론과 나머지 본문으로 분리

        if withheld_rule:                                                                                                   # 보류면 결론 자리에 좁혀진 후보·사전심사, 걸린 점은 주의사항 칸
            render_withheld_help(result)
        elif conclusion and not conclusion.lstrip().startswith(("#", "|", "-")):                                            # 일반 문장인 첫 단락만 강조 카드로
            st.info(conclusion + (f"\n\n{line}" if (line := conclusion_rate_line(result)) else ""), title="핵심 결론")          # 관세율 조회 결과가 있으면 후보 세율 한 줄(DB 값)
        else:
            st.markdown(conclusion)                                                                                         # 제목·표·목록으로 시작하면 첫 덩어리만 그대로

    if status == "BLOCKED" or reason == "out_of_scope":                                                                     # 사용 제한 상태는 후보·근거·갈림 질문을 그리지 않음
        st.caption(f"실행 시간 {result['seconds']:.1f}초")
        return
    if documents:                                                                                                           # 모름이 있으면 결론 바로 아래에 확인할 자료 (모델이 빠뜨려도 코드가 채움)
        render_documents(documents)
    render_candidate_summary(result)                                                                                        # 후보 번호·근거 등급 짧은 표
    render_national_question(result)                                                                                        # 6자리 하나로 좁혀졌으면 10자리 보기 질문


    if result.get("rule_path"):                                                                                             # 갈림 질문은 답변 바로 아래 (더 좁히려면 답해 주세요)
        render_choice_form(result, result["rule_path"])

    for item in result.get("restrictions", []):                                                                             # 정책상 사용하지 않은 관세 자료 사유는 늘 보임
        st.error(f"사용 제한: {item['message']}")

    if st.toggle("자세히 보기 (답변 전문·검증·후보 이유·관세율·근거·주 원문)", key=f"details_{detail_key(result)}"):                               # 긴 내용은 펼칠 때만
        if remainder.strip():                                                                                               # 답변의 나머지 본문
            st.subheader("답변 전문")
            st.markdown(remainder)
        render_rule_path(result)                                                                                            # 규정 단계 경로·근거 등급·주 원문(접힘)

        for notice in result.get("notices", []):                                                                            # 데이터 기준일·이용 조건·근거 등급 안내
            st.warning(notice)
        st.caption(f"실행 시간 {result['seconds']:.1f}초 · 실행 순서: {' → '.join(result.get('steps', []))}")                        # 처리 시간과 기록된 Agent 순서

        if result.get("trace_url"):                                                                                         # 추적 설정에서 URL을 제공한 요청에만 링크 표시
            st.markdown(f"[Langfuse Trace 열기]({result['trace_url']})")
        render_run(result)                                                                                                  # Agent 배정·사용량 정보

        if result.get("gaps"):
            st.subheader("확인하지 못한 것")                                                                                       # 검색·SQL에서 결과가 없거나 제한된 항목

            for gap in result["gaps"]:
                st.write(f"- {gap}")
        render_verification(result)                                                                                         # 코드·LLM 검증 판정과 복구 이력 표시
        render_candidates(result)                                                                                           # 확정 판정이 아닌 HS 후보와 품명 표시
        render_rates(result)                                                                                                # DB에서 정형 조회한 관세율 행 표시
        render_requirements(result)                                                                                         # 수입 요건 상세(10자리별 법령·기관)
        render_graph(result.get("graph"))                                                                                   # 그래프 관계 표시와 DB에서 실제 읽은 증거를 함께 확인 (그래프가 없는 결과는 그리지 않음)
        render_sources(result)                                                                                              # 실제 답변에 인용된 자료의 출처 및 URL 표시
        render_evidence(result)                                                                                             # 검색 원문과 검색 순위 추적 영역 표시


# ==============================================================
# 결과 한 건의 자세히 보기 토글 키 (질문·실행 시간이 같으면 같은 값)
# ==============================================================
def detail_key(result: ScreenResult) -> str:
    return fingerprint(f"{result.get('question', '')}\n{result.get('seconds', '')}\n{result.get('choices', '')}")


# ==============================================================
# 말풍선 안의 짧은 후보 표: 구성품·HS 번호·품목명·근거 등급, 규정 단계를 썼으면 근거 등급과 사전심사 안내 한 줄
# ==============================================================
def render_candidate_summary(result: ScreenResult) -> None:
    candidates: list[HsCandidate] = result.get("hs_candidates") or []                                                       # 선정된 후보

    if candidates:
        rated: bool = has_korean_rates(result)                                                                              # 한국 관세율 조회 결과가 있는 실행만 세율 칸
        table([{"구성품": item["component"], "HS 번호": six_label(result, item["hs6"]), "품목명": item["name"],                     # 후보마다 한 행 (HS 번호는 10자리가 남았으면 □□□□ 표기)
                **({"기본세율": plain_rate(korean_rates(result, item["hs6"]), "A"),
                    "WTO협정세율": plain_rate(korean_rates(result, item["hs6"]), "C")} if rated else {}),
                **({"근거 등급": GRADE_LABELS[item['grade']]} if item.get("grade") else {})}
               for item in candidates])
        for item in list({row["hs6"]: row for row in candidates}.values()):                                                 # 후보마다 근거 출처 한 줄 (고시 초록·관세율표 회색)
            st.caption(basis_line(result, item))                                                                            # 이 후보의 근거 출처 한 줄
        for item in list({row["hs6"]: row for row in candidates}.values()):                                                 # 10자리 세번이 여럿이면 번호마다 무엇인지
            if names := ten_digit_names(result, item["hs6"]) or (national_names(korean_rates(result, item["hs6"])) if rated else ""):  # 10자리 세번 목록(없으면 세율 조회 결과의 세번 이름)
                st.caption(f"{dotted(item['hs6'])} 세번: {names}")                                                            # "8482.10 세번: …" 한 줄
        if rated:                                                                                                           # 조건이 붙는 다른 세율은 종류만 한 줄(숫자·협정별 조건은 자세히 보기)
            for item in list({row["hs6"]: row for row in candidates}.values()):
                if kinds := other_rate_kinds(korean_rates(result, item["hs6"])):
                    st.caption(f"{dotted(item['hs6'])} 다른 세율: {' / '.join(kinds)}")
            higher: bool = any(wto_higher(korean_rates(result, item["hs6"])) for item in candidates)                        # WTO협정세율이 기본세율보다 높은 번호가 있는지
            st.caption("세율 숫자와 협정별 조건은 '자세히 보기'의 관세율 조회 결과에 있어요. 위 칸은 조건 없이 적용되는 세율이에요."                                    # 세율 안내 한 줄 (해당하면 기본세율 적용 안내를 덧붙임)
                       + (f" {WTO_HIGHER_NOTE}" if higher else ""))
        for line in requirement_lines(result):                                                                              # 후보마다 수입 요건 한 줄(DB 값, 없으면 확인 필요)
            st.caption(line)

    if result.get("rule_path") and (missed := missed_leads(result)):                                                        # 고른 답이 가리킨 호가 후보에 없으면 한 줄
        st.caption(f"고르신 답이 가리킨 {missed} 쪽은 이번 후보 번호에 들지 않았어요. 왜 아닌지는 답변 본문을 봐 주세요.")

    if result.get("rule_path"):                                                                                             # 규정 단계를 쓴 실행
        badge: str = result.get("badge") or "보류"                                                                            # 답변 전체 근거 등급
        conclusion: str = (result.get("answer") or "").split("\n\n", 1)[0]                                                  # 핵심 결론 단락
        render_grade_line(badge, "사전심사" not in conclusion and result.get("status") != "WITHHELD" and not final_code(result),
                          candidates)                                                                                       # 보류 결론 카드에 이미 사전심사 안내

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
        return f":{BASIS_COLORS['schedule']}[{dotted(item['hs6'])} 근거: 관세율표 제{item['hs6'][:4]}호 규정 \\(관세청 품목분류 고시 없음\\)]"   # 회색 관세율표 근거 줄
    first: dict = cases[0]["decision"]                                                                                      # 첫 고시의 구조화 값
    same: str = "같은 물품" if item.get("grade") == "A" else "비슷한 물품"                                                           # 고시 일치(A)만 같은 물품
    parts: list[str] = [f"고시 {case_ref_no(cases[0])}"] if case_ref_no(cases[0]) else []                                     # 고시 번호가 있으면 괄호 안 첫 항목
    parts.append(f"{same}: {' '.join(str(first.get('item_name') or '').split())}")                                          # 같은/비슷한 물품과 고시 품명
    more: str = f" 외 {len(cases) - 1}건" if len(cases) > 1 else ""                                                           # 고시가 더 있으면 "외 N건"
    text: str = f"{dotted(item['hs6'])} 근거: 관세청 품목분류 고시 연번 {first['entry_no']}{more} ({', '.join(parts)})"                  # "8482.10 근거: 관세청 품목분류 고시 연번 N (…)"
    return f":{BASIS_COLORS['notice']}[{markdown_text(text)}]"                                                              # 초록 근거 줄 (Markdown 문법 글자는 막음)


# ==============================================================
# 질문 칸 보기에 [관세청 품목분류 고시] 표시를 붙일 호(나머지는 [관세율표]): 그 호의 후보(보기에 보이는 6자리, 없으면 호 전체)를 결정한 고시가 검색됐는지
# ==============================================================
def backed_headings(result: ScreenResult, path: RulePath) -> set[str]:
    decided: set[str] = {code for doc in result.get("documents") or [] if doc.get("kind") == "case"                         # 검색된 유효 고시가 결정한 6자리 모음
                         and doc["decision"].get("status") != "삭제" for code in doc["decision"].get("decided_hs6", [])}
    six: set[str] = {code for code in (result.get("code_names") or {}) if len(code) == 6} | \
        {item["hs6"] for item in result.get("hs_candidates") or []}                                                         # 질문 칸 이름에 쓰이는 6자리(답변에 나온 번호와 후보)
    backed: set[str] = set()                                                                                                # 고시가 있는 호 (지역 변수)
    for row in path["headings"]:                                                                                            # 규정 단계가 고른 호마다
        codes: list[str] = [code for code in six if code.startswith(row["heading"])]                                        # target_names 와 같은 6자리
        shown: list[str] = codes if len(codes) == 1 else [code for code in decided if code.startswith(row["heading"])]      # 보기에 6자리가 보이면 그 번호, 아니면 그 호를 정한 고시 번호
        if any(code in decided for code in shown):                                                                          # 그 번호를 정한 고시가 있으면
            backed.add(row["heading"])                                                                                      # [관세청 품목분류 고시] 표시를 붙일 호
    return backed                                                                                                           # 고시가 있는 호 4자리 집합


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
    return [f"{dotted(hs6)} 수입 요건: {requirement_summary(found.get(hs6)).removeprefix('수입 요건 ')}"
            for hs6 in dict.fromkeys(item["hs6"] for item in result.get("hs_candidates") or [])]


def render_requirements(result: ScreenResult) -> None:
    rows: list[dict] = []                                                                                                   # 10자리 × 요건마다 한 줄
    for info in (result.get("requirements") or {}).values():
        for hs_cd in dict.fromkeys(item["hs_cd"] for item in info.get("items") or []):
            for group in requirement_groups([item for item in info["items"] if item["hs_cd"] == hs_cd]):
                count: int = len(group["agencies"])                                                                         # 승인 기관 수
                agencies: str = (f"{count}곳 중 1곳: " if count > 1 else "") + ", ".join(group["agencies"])
                rows.append({"HS": f"{hs_cd[:4]}.{hs_cd[4:6]}-{hs_cd[6:]}", "확인 법령": group["law"], "확인 서류": group["doc"],
                             "요건 승인 기관": agencies,
                             "적용 시작": date_text(max((row.get("start_date") or "" for row in group["rows"]), default=""))})
    if rows:
        st.subheader("수입 요건 (세관장 확인 대상)")
        table(rows)
        st.caption("출처: 관세청_세관장확인대상물품(GW), 공공데이터포털. 수입신고 때 세관장에게 요건 확인을 받아야 하는 법령과 기관이에요. "
                   "10자리 번호마다 다를 수 있으니 실제 신고 번호로 확인해 주세요.")


def missed_leads(result: ScreenResult) -> str:
    path: RulePath = result["rule_path"]
    names: dict[str, str] = {row["heading"]: row["name"] for row in path.get("headings") or []}
    codes: set[str] = {item["hs6"][:4] for item in result.get("hs_candidates") or []}
    missed: list[str] = [f"{short_name(names.get(code, ''))}(제{code}호)" for code in path.get("lead_headings") or [] if code not in codes]
    return " · ".join(missed)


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
# 세율을 보여 줄 10자리: 고른 번호, 고르지 않았고 세번이 하나뿐이면 그 번호, 아니면 빈 문자열
# ==============================================================
def chosen_code(result: ScreenResult, hs6: str) -> str:
    codes: list[dict] = national_list(result, hs6)
    return picked_code(result, hs6) or (codes[0]["code"] if len(codes) == 1 else "")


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


# ==============================================================
# 10자리 세번 숫자를 8483.10-1000 표기로 (10자리가 아니면 그대로)
# ==============================================================
def full_code(national: str) -> str:
    return f"{national[:4]}.{national[4:6]}-{national[6:]}" if len(national) == 10 else national                            # 8483101000 → 8483.10-1000 (끝 4자리만 쓰면 -1000 이 세율처럼 읽힘)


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


def national_names(rates: list) -> str:
    names: dict[str, str] = {}
    for rate in rates:
        names.setdefault(rate["national_code"], rate.get("national_name") or "")
    return " · ".join(f"{full_code(code)} {short_name(name) or '이름 없음'}" for code, name in list(names.items())[:6]) if len(names) > 1 else ""  # 세번이 둘 이상이면 "8482.10-1000 이름 · …" (6개까지)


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
    for item in list({row["hs6"]: row for row in result.get("hs_candidates") or []}.values())[:2]:                          # 후보 두 개까지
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
    return f"관세율(한국 수입 기준{when})\n" + "\n".join(lines) + note if lines else ""                                                 # 제목 줄 + 후보 줄 + (안내)


# ==============================================================
# 답변이 보류됐을 때(규정 단계를 쓴 실행): 막다른 길이 되지 않게
#   ① 고른 답까지 반영해 좁혀진 후보 "이름(번호) 쪽 후보까지는 좁혀졌어요" ② 답변 검사에서 걸린 점(앞 2개)
#   ③ 다음에 할 일: 같은 답으로 다시 답변 받기 버튼, 답 빼기·덧붙이기 안내
# ==============================================================
def render_withheld_help(result: ScreenResult) -> None:
    path: RulePath = result["rule_path"]
    candidates: list[HsCandidate] = result.get("hs_candidates") or []
    targets: dict[str, str] = target_names(result, path)                                                                    # 호마다 이름(번호)
    names: list[str] = list(dict.fromkeys(
        [f"{short_name(item['name'])}({six_label(result, item['hs6'])})" for item in candidates]                            # 후보마다 이름(번호)
        or [targets[row["heading"]] for row in path["headings"]]))[:3]                                                      # 후보가 없으면 규정 단계가 고른 호
    problems: list[str] = ((result.get("verification") or {}).get("problems") or [])[:2]                                    # 마지막 검사에서 걸린 점

    lines: list[str] = []
    if names:
        lines.append(f"관세율표 기준으로 좁힌 후보는 {' · '.join(names)}예요. {RULING_REQUEST}")
    if line := conclusion_rate_line(result):                                                                                # 세율은 DB 값이라 보류와 무관하게 보임
        lines.append(line)
    if lines:
        st.info("\n\n".join(lines), title="핵심 결론")
    with st.expander("주의사항"):                                                                                               # 검사에서 걸린 점은 결론과 섞지 않고 접어 둠
        st.markdown("이번에는 후보를 설명하는 답변 문장이 근거 자료와 맞는지 자동 검사를 통과하지 못해, 설명은 빼고 후보와 세율만 보여 드려요.")
        for item in problems:
            st.markdown(f"- 검사에서 걸린 문장: {item}")
        if followups_used() < RULE_MAX_FOLLOWUPS:                                                                           # 이어서 답하기 상한 안에서만 다시 받기
            if st.button("같은 답으로 설명 다시 받기", key=f"withheld_retry_{detail_key(result)}"):
                queue_choices(tidy_choices(result.get("choices") or {}), "같은 답으로 다시 답변 받기")
        st.caption("고른 답을 바꾸려면 왼쪽 '확인된 사실'에서 그 답을 빼고 다시 답해 주세요.")


# ==============================================================
# HS 코드 문자열을 앞 네 자리와 나머지로 나눠 읽기 쉬운 표기로 반환
# ==============================================================
def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:]}"                                                                                           # 6자리 숫자 문자열에 네 자리 뒤 점


# ==============================================================
# 6자리까지만 좁혀진 후보의 번호 표기 (2026-12-22 사용자 선택 1번): 아래 10자리 세번이 여럿이면 "8482.10-□□□□ · 세번 3개",
# 하나뿐이면 그 10자리 "8482.10-2000", 세번 조회 결과가 없으면 "8482.10"
# ==============================================================
def national_list(result: ScreenResult, hs6: str) -> list[dict]:
    return (result.get("national_codes") or {}).get(hs6) or []                                                              # 이 6자리 아래 10자리 [{code, name}] (모르면 빈 목록)


# ==============================================================
# 후보 번호 표기: 고른 10자리가 있으면 그 번호, 세번이 하나면 그 10자리,
# 여럿이면 8482.10-□□□□ · 세번 N개, 목록이 없으면 8482.10
# ==============================================================
def six_label(result: ScreenResult, hs6: str) -> str:
    codes: list[dict] = national_list(result, hs6)                                                                          # 아래 10자리 목록
    if (picked := picked_code(result, hs6)) and any(row["code"] == picked for row in codes):                                # 10자리 질문에서 고른 번호
        return full_code(picked)                                                                                            # 고른 번호를 10자리 그대로
    if len(codes) == 1:                                                                                                     # 세번이 하나뿐이면
        return full_code(codes[0]["code"])                                                                                  # 그 10자리 그대로
    return f"{dotted(hs6)}-□□□□ · 세번 {len(codes)}개" if codes else dotted(hs6)                                               # 여럿이면 빈칸 표기, 목록이 없으면 6자리


# ==============================================================
# 후보 표 아래 "세번:" 줄 글: 10자리 번호와 짧은 품명 (세번이 하나거나 이미 골랐으면 빈 문자열)
# ==============================================================
def ten_digit_names(result: ScreenResult, hs6: str, limit: int = 6) -> str:
    codes: list[dict] = national_list(result, hs6)                                                                          # 아래 10자리 목록
    if len(codes) < 2 or picked_code(result, hs6):                                                                          # 세번이 하나거나 이미 골랐으면
        return ""                                                                                                           # 따로 보일 목록 없음
    shown: str = " · ".join(f"{full_code(row['code'])} {short_name(row['name']) or '이름 없음'}" for row in codes[:limit])      # 번호와 짧은 품명 (limit 개까지)
    return shown + (f" 외 {len(codes) - limit}개" if len(codes) > limit else "")                                              # 더 있으면 "외 N개"


# ==============================================================
# 10자리(HSK) 질문 (2026-12-22 사용자 요청): 후보가 6자리 하나로 좁혀졌는데 그 아래 10자리가 여럿이면
# 10자리마다 품명·번호를 보기로 모두 내놓는다(+ 잘 모르겠음). 고르면 모델을 다시 부르지 않고 화면에서 바로
# □□□□ 를 채우고 세율을 그 번호 한 줄로 보인다. 고른 번호는 상담이 끝날 때까지(같은 6자리면) 유지한다.
# 같은 6자리를 정한 관세청 품목분류 고시가 10자리까지 적었으면 그 보기를 맨 앞에 [관세청 품목분류 고시]로 표시한다(자동으로 고르지는 않음)
# ==============================================================
NATIONAL_UNKNOWN = "잘 모르겠음"                                                                                                 # 10자리 질문의 모름 보기 (고른 값으로도 저장)
NATIONAL_PICKS = "national_picks"                                                                                           # session_state 키 {6자리: 고른 10자리 또는 NATIONAL_UNKNOWN}


# ==============================================================
# 이번 상담에서 10자리 질문으로 고른 값 {6자리: 10자리 또는 잘 모르겠음}
# ==============================================================
def session_picks() -> dict[str, str]:
    try:
        return dict(st.session_state.get(NATIONAL_PICKS) or {})                                                             # 이번 상담에서 고른 10자리 복사본
    except Exception:                                                                                                       # 화면 밖(시험)에서는 고른 값 없음
        return {}                                                                                                           # 고른 값 없음


# ==============================================================
# 후보 6자리에서 고른 10자리 (모름이거나 고르지 않았으면 빈 문자열)
# ==============================================================
def picked_code(result: ScreenResult, hs6: str) -> str:
    picked: str = (result.get(NATIONAL_PICKS) or {}).get(hs6) or session_picks().get(hs6) or ""                             # 결과에 담긴 값(시험) 또는 화면에서 고른 값
    return "" if picked == NATIONAL_UNKNOWN else picked                                                                     # 모름은 고르지 않은 것으로


# ==============================================================
# 후보가 6자리 하나이고 그 아래 10자리가 둘 이상이면 그 6자리, 아니면 빈 문자열
# ==============================================================
def single_six(result: ScreenResult) -> str:
    sixes: list[str] = list(dict.fromkeys(item["hs6"] for item in result.get("hs_candidates") or [] if item.get("hs6")))    # 후보 6자리 목록 (중복 제거)
    return sixes[0] if len(sixes) == 1 and len(national_list(result, sixes[0])) > 1 else ""                                 # 6자리 하나이고 10자리가 둘 이상이면 그 번호


# ==============================================================
# 후보 6자리를 정한 고시가 10자리까지 적었으면 (그 10자리, 고시 문서), 없으면 None
# ==============================================================
def notice_national(result: ScreenResult, hs6: str) -> tuple[str, dict] | None:
    codes: set[str] = {row["code"] for row in national_list(result, hs6)}                                                   # 이 6자리 아래 10자리 집합
    for case in deciding_cases(result, {"hs6": hs6}):                                                                       # 이 6자리를 정한 고시가 10자리를 적었는지
        for raw in case["decision"].get("decided_codes") or []:                                                             # 고시가 적은 결정 번호 원문마다
            code: str = re.sub(r"\D", "", raw)                                                                              # 숫자만 남겨 10자리로
            if code in codes:                                                                                               # 그 10자리가 현재 판본에 있으면
                return code, case                                                                                           # (10자리, 고시 문서)
    return None                                                                                                             # 10자리까지 정한 고시 없음


# ==============================================================
# 10자리 질문 보기 {10자리: 보기 글}: 품명 → 번호 쪽 · 기본세율 [근거], 고시가 정한 번호를 맨 앞에,
# 맨 끝에 잘 모르겠음
# ==============================================================
def national_options(result: ScreenResult, hs6: str) -> dict[str, str]:
    rates: dict[str, dict[str, str]] = rates_by_code([rate for doc in result.get("documents") or []                         # 고른 번호로 거르기 전의 10자리별 세율
                                                      if doc.get("kind") == "tariff" and doc["id"] == f"TARIFF:KOR:{hs6}"
                                                      for rate in all_tariff_rates(doc)])                                            # 고른 번호로 거르기 전의 세율 전체
    noticed: tuple[str, dict] | None = notice_national(result, hs6)                                                         # 고시가 정한 10자리 (없으면 None)
    rows: list[dict] = sorted(national_list(result, hs6),                                                  # 고시가 정한 번호는 "기타"여도 맨 앞
                              key=lambda row: (noticed is None or row["code"] != noticed[0],
                                               bool(GENERIC_NAME.match(row["name"] or ""))))               # 고시 번호가 없으면 "기타"는 맨 뒤
    options: dict[str, str] = {}                                                                                            # {10자리: 보기 글} (지역 변수)
    for row in rows:                                                                                                        # 10자리마다
        name: str = row["name"] or "이름 없음"                                                                                  # 현재 판본 품명
        if GENERIC_NAME.match(name) and len(rows) > 1:                                                                      # "기타"는 위 번호들에 해당하지 않는 것
            name = f"{name} (다른 번호의 조건에 해당하지 않는 것)"                                                                         # 기타는 뜻을 풀어 씀
        rate: str = f" · 기본세율 {rates[row['code']]['A']}" if rates.get(row["code"], {}).get("A") else ""                     # 기본세율이 있으면 덧붙임
        tag: str = f" {source_tag(bool(noticed) and noticed[0] == row['code'])}"                                            # 고시가 정한 번호면 [관세청 품목분류 고시], 아니면 [관세율표]
        options[row["code"]] = f"{name} → {full_code(row['code'])} 쪽{rate}{tag}"                                            # "품명 → 8482.10-1000 쪽 · 기본세율 [근거]"
    return options | {NATIONAL_UNKNOWN: f"{NATIONAL_UNKNOWN} → 번호마다 품명 조건이 달라요"}                                            # 맨 끝에 잘 모르겠음


# ==============================================================
# 10자리 보기 글을 그릴 때: 번호만 파랑·굵게, 근거 표시는 초록/회색 (보기 값은 그대로)
# ==============================================================
def national_label(text: str) -> str:
    found = re.match(rf"^(.*?) → (\d{{4}}\.\d{{2}}-\d{{4}}) 쪽(.*?){TAG_PATTERN}$", text)                                    # 품명 → 번호 쪽 (세율) [근거]
    if not found:                                                                                                           # 모름 보기는
        return text                                                                                                         # 그대로
    tag: str = colored_tag(found.group(4))                                                                                  # 근거 표시 색
    return f"{step_text(found.group(1))} → :{LEAD_COLOR}[**{found.group(2)}**] 쪽{found.group(3)}{tag}"                      # 번호만 파랑·굵게


# ==============================================================
# 10자리 보기를 바꿀 때 부르는 함수: 고른 값을 session_state 에 6자리별로 저장 (지우면 뺌)
# ==============================================================
def pick_national(hs6: str, key: str) -> None:
    picks: dict[str, str] = session_picks()                                                                                 # 지금까지 고른 값
    if st.session_state.get(key):                                                                                           # 보기를 골랐으면
        picks[hs6] = st.session_state[key]                                                                                  # 6자리별로 저장
    else:
        picks.pop(hs6, None)                                                                                                # 고른 것을 지웠으면 빼기
    st.session_state[NATIONAL_PICKS] = picks                                                                                # 상담 동안 유지


# ==============================================================
# 후보 표 아래 10자리 자리: 질문이 남았으면 안내 한 줄, 없으면 10자리 상자와 마무리 카드
# ==============================================================
def render_national_question(result: ScreenResult) -> None:
    hs6: str = single_six(result)                                                                                           # 6자리 하나이고 10자리가 여럿인 후보
    if hs6 and choice_form_open(result):                                                                                    # 아래 질문 답에 따라 다른 호로 갈 수 있으면 10자리는 나중에
        st.caption(f"아래 질문에 먼저 답하면 10자리를 고를 수 있어요. 지금은 {dotted(hs6)}-□□□□ · 세번 {len(national_list(result, hs6))}개예요.")      # 질문이 남았으면 안내 한 줄만
        return                                                                                                              # 10자리 상자는 그리지 않음
    national_part(result, hs6)                                                                                              # 10자리 상자와 마무리 카드 (이 칸만 다시 실행)


# ==============================================================
# 10자리 상자와 마무리 카드를 한 조각(st.fragment)으로: 보기를 고르면 이 칸만 다시 실행돼
# 화면 전체가 다시 그려지며 위로 튀는 스크롤을 막는다(2026-12-22 사용자 요청).
# 위 결론 세율·후보 표의 □□□□ 는 다음에 화면 전체를 다시 그릴 때 고른 번호로 바뀐다
#   입력: 결과, 10자리 질문을 할 6자리(없으면 빈 문자열 → 마무리 카드만)
# ==============================================================
@st.fragment
def national_part(result: ScreenResult, hs6: str) -> None:
    if hs6:                                                                                                                 # 10자리가 여럿이면
        national_box(result, hs6)                                                                                           # 10자리 상자
    render_final_card(result)                                                                                               # 남은 질문 없이 10자리까지 정해지면 마무리 카드


# ==============================================================
# 10자리 상자: 보기 라디오, 고시가 정한 번호 안내, 고른 뒤 안내 한 줄
# ==============================================================
def national_box(result: ScreenResult, hs6: str) -> None:
    options: dict[str, str] = national_options(result, hs6)                                                                 # 보기 {10자리: 글}
    rates: dict[str, dict[str, str]] = rates_by_code([rate for doc in result.get("documents") or []                         # 10자리별 기본·WTO 세율
                                                      if doc.get("kind") == "tariff" and doc["id"] == f"TARIFF:KOR:{hs6}"
                                                      for rate in all_tariff_rates(doc)])
    differ: bool = len({row.get("A") for row in rates.values()}) > 1                                                        # 10자리마다 기본세율이 다른지
    name: str = short_name(next(item["name"] for item in result["hs_candidates"] if item["hs6"] == hs6))                    # 후보 짧은 이름
    key: str = f"national_{hs6}_{detail_key(result)}"                                                                       # 이번 결과의 위젯 키
    current: str = session_picks().get(hs6) or ""                                                                           # 이 6자리에서 이미 고른 값

    with st.container(border=True, key=f"national_box_{hs6}_{detail_key(result)}"):                                         # 10자리 상자
        st.markdown("**10자리 번호도 골라 주세요.** " + ("번호마다 세율이 달라요." if differ else "번호마다 품명 조건이 달라요."))                          # 세율이 다르면 그 말을 앞에
        st.radio(f"{name}({dotted(hs6)}) 아래 10자리 {len(options) - 1}개 중 어느 쪽인가요?", list(options),                            # 10자리마다 보기 + 잘 모르겠음
                 format_func=lambda code, shown=options: national_label(shown[code]),
                 index=list(options).index(current) if current in options else None, key=key,
                 on_change=pick_national, args=(hs6, key),
                 help=ten_digit_tip(result, [hs6]) or None)                                                                 # 고르면 바로 위 결론·표가 그 번호로 바뀜
        if noticed := notice_national(result, hs6):                                                                         # 고시가 10자리까지 정했으면
            case: dict = noticed[1]                                                                                         # 그 고시 문서
            st.caption(f":{BASIS_COLORS['notice']}[관세청 품목분류 고시 연번 {case['decision']['entry_no']}은 "                         # 초록 안내 (자동으로 고르지 않음)
                       f"비슷한 물품을 {full_code(noticed[0])}으로 정했어요. 내 물건이 같은지는 따로 확인하세요.]")
        if current == NATIONAL_UNKNOWN:                                                                                     # 잘 모르겠음을 골랐으면
            st.caption("보기의 품명 조건(크기·성분·용도 등)을 제품 사양서나 원재료표로 확인하고, 확정이 필요하면 품목분류 사전심사를 받으세요.")                              # 확인할 방법 안내
        elif current:                                                                                                       # 번호를 골랐으면
            st.caption(f"{full_code(current)}으로 골랐어요. 아래 카드가 그 번호의 세율·수입 요건이에요. 모델을 다시 부르지 않은 화면 표시예요.")                    # 화면에서만 바꿨다는 안내


# ==============================================================
# 말풍선 줄의 "8482.10-□□□□ · 세번 3개"에 마우스를 올리면 10자리 번호·품명 목록이 보이게 (HTML title 풍선)
# 지난 답변 줄·내 답 말풍선처럼 st.markdown 으로 그리는 곳에만 쓴다. 결론 카드(st.info)·보기 글(st.radio)·표 칸은
# HTML 을 못 써서 ? 풍선·표 아래 세번 줄로 대신한다. 목록은 이번 상담에서 받은 결과의 national_codes 를 모아 둔 것
# ==============================================================
NATIONAL_HOVER = "national_hover"                                                                                           # session_state 키 {6자리: [{code, name}]}
BLANK_PATTERN = re.compile(r"(\d{4})\.(\d{2})-□□□□ · 세번 (\d+)개")                                                            # "8482.10-□□□□ · 세번 3개" 찾기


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
# 마무리 카드 (2026-12-22 사용자 요청): 남은 질문이 없고 후보가 6자리 하나, 10자리도 하나로 정해졌을 때(고른 번호 또는
# 세번이 하나뿐) 좁힌 번호·근거·세율·수입 요건·사전심사 안내를 한 칸에. 값은 모두 조회 결과에서 가져온다.
# 카드가 뜨면 위 근거 등급 줄의 사전심사 회색 줄은 숨긴다(두 번 보이지 않게)
# ==============================================================
FINAL_NEXT = "이 번호로 신고하기 전에 품목분류 사전심사를 신청하세요."                                                                              # 마무리 카드의 다음 단계 문구
RATE_NOT_ASKED = "이번 질문에서는 세율을 조회하지 않았어요. 세율도 물어보면 알려 드려요."                     # 세율을 묻지 않은 질문
NO_CODE_RATE = "이 번호의 세율 자료 없음"                                                              # 조회했지만 고른 번호의 행이 없음
RATE_FAILED = "세율을 조회하지 못했어요."                                                                    # 물었는데 조회를 건너뛴 안내의 첫 문장
RATE_NO_COUNTRY = f"{RATE_FAILED} 수입국이 적혀 있지 않아요. '한국으로 수입해요'라고 알려 주면 조회해요."
HELD_NOTE = ("번호는 좁혀졌지만 답변 검증이 끝나지 않아(근거 등급 확인 필요) 정해진 번호로 보이지 않았어요. "
             "위 후보는 참고만 하고, 다시 질문하거나 품목분류 사전심사로 확인해 주세요.")                                                                  # 검증이 막힌 결과의 마무리 칸 대신


# ==============================================================
# 검증이 막힌 결과인지: 답변 보류이거나 근거 등급이 "보류"(검증이 막혀서 다시 봐야 해요)
# ==============================================================
def held_back(result: ScreenResult) -> bool:
    return result.get("status") == "WITHHELD" or result.get("badge") == "보류"                                                # 보류 상태 또는 보류 배지


# ==============================================================
# 사용자가 모른다고만 답해 확인된 답이 하나도 없는지. 같은 물품의 고시(등급 A)가 있으면 고시가 정하므로 아니라고 봅니다
# ==============================================================
def nothing_confirmed(result: ScreenResult) -> bool:
    choices: dict = result.get("choices") or {}
    if not (choices.get("unknown_facts") or choices.get("turn_unknowns")):                                                  # 모른다고 한 적이 없음
        return False
    if choices.get("facts") or choices.get("confirmed_chapters") or choices.get("rejected_chapters") or any(
            (choices.get("six_picks") or {}).values()):                                                                     # 예·아니요·직접 쓴 사실·고른 번호가 있으면 확인된 답이 있음
        return False
    return not any(item.get("grade") == "A" for item in result.get("hs_candidates") or [])


# ==============================================================
# 마무리 카드를 띄울 수 있으면 (후보, 10자리): 질문이 없고 6자리 하나, 10자리도 하나로 정해졌을 때
# ==============================================================
def final_code(result: ScreenResult, ignore_hold: bool = False) -> tuple[HsCandidate, str] | None:
    if result.get("status") == "BLOCKED" or choice_form_open(result):                                                       # 차단이거나 아직 질문이 남았으면
        return None                                                                                                         # 카드 없음
    if held_back(result) and not ignore_hold:                                                                               # 검증이 막혔으면 ✓ 카드 대신 주의 칸 (2026-12-22 사용자 시험)
        return None                                                                                                         # 카드 없음
    items: list[HsCandidate] = list({item["hs6"]: item for item in result.get("hs_candidates") or [] if item.get("hs6")}.values())  # 후보 6자리 (중복 제거)
    if len(items) != 1:                                                                                                     # 6자리 하나로 좁혀지지 않았으면
        return None                                                                                                         # 카드 없음
    codes: list[str] = [row["code"] for row in national_list(result, items[0]["hs6"])]                                      # 그 6자리 아래 10자리
    picked: str = picked_code(result, items[0]["hs6"])                                                                      # 10자리 질문에서 고른 번호
    if not picked and nothing_confirmed(result):                                                                            # 확인된 답 없이 번호를 정한 것처럼 보이지 않게
        return None                                                                                                         # 카드 없음 (10자리를 직접 골랐으면 카드)
    code: str = codes[0] if len(codes) == 1 else picked if picked in codes else ""                                          # 세번이 하나면 그 번호, 아니면 고른 번호
    return (items[0], code) if code else None                                                                               # (후보, 10자리) 또는 None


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
# 마무리 카드의 세율 칸에 넣을 한국 세율이 없을 때의 글.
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
# 마무리 카드 줄: 좁힌 번호·근거·세율·수입 요건·다음 단계 (정해지지 않았으면 빈 목록)
# ==============================================================
def final_lines(result: ScreenResult) -> list[str]:
    found: tuple[HsCandidate, str] | None = final_code(result)                                                              # 카드에 쓸 후보와 10자리
    if not found:                                                                                                           # 아직 정해지지 않았으면
        return []                                                                                                           # 카드 없음
    item, code = found                                                                                                      # 후보와 10자리
    hs6: str = item["hs6"]                                                                                                  # 후보 6자리
    name: str = next((row["name"] for row in national_list(result, hs6) if row["code"] == code), "") or short_name(item["name"])  # 10자리 품명 (없으면 후보 이름)
    cases: list = deciding_cases(result, item)                                                                              # 이 후보를 결정한 고시
    basis: str = (f"{colored_tag(NOTICE_TAG).strip()} 연번 {cases[0]['decision']['entry_no']} · "                             # 고시가 있으면 초록 표시·연번·같은/비슷한 물품, 없으면 회색 관세율표 호 규정
                  f"{'같은 물품' if item.get('grade') == 'A' else '비슷한 물품'}" if cases
                  else f"{colored_tag(SCHEDULE_TAG).strip()} 제{hs6[:4]}호 규정")
    rates: list = korean_rates(result, hs6)                                                                                 # 고른 번호의 세율만
    rate: str = (f"기본세율 {plain_rate(rates, 'A')} · WTO협정세율 {plain_rate(rates, 'C')}"                                        # 고른 번호의 기본·WTO 세율 (WTO 가 더 높으면 안내)
                 + (f" :gray[({WTO_HIGHER_NOTE})]" if wto_higher(rates) else "")) if rates else (
        NO_CODE_RATE if has_korean_rates(result) else missing_rate_text(result))                                            # 조회했는데 이 번호 자료가 없음, 아니면 안 물었는지 못 했는지 구분
    info: dict | None = (result.get("requirements") or {}).get(hs6)                                                         # 이 6자리의 수입 요건 조회 결과
    if info:                                                                                                                # 이 10자리의 요건 줄만
        info = info | {"items": [row for row in info.get("items") or [] if row.get("hs_cd") == code]}                       # 이 10자리의 요건 줄만 남김
    need: str = requirement_summary(info).removeprefix("수입 요건 ")                                                            # 있음·없음·확인 필요 문장
    return [f"✓ **좁힌 번호: {full_code(code)} {step_text(name)}**", f"근거: {basis}", f"세율{'(한국 수입 기준)' if rates else ''}: {rate}",  # 좁힌 번호·근거·세율·수입 요건·다음 단계
            f"수입 요건: {step_text(need)}",
            *([f"모른다고 답한 사실: {' / '.join(unknown_facts(result))}"] if unknown_facts(result) else []), f"다음 단계: {FINAL_NEXT}"]


# ==============================================================
# 이 대화에서 모른다고 답한 질문 문장 (마크다운 취소선이 되지 않게 ~ 는 막음)
# ==============================================================
def unknown_facts(result: ScreenResult) -> list[str]:
    return [row["question"].replace("~", "\\~") for row in (result.get("choices") or {}).get("unknown_facts") or []]


# ==============================================================
# 번호를 하나로 못 정하고 더 물을 것도 없을 때의 마무리 줄: 모른다고 답한 사실과 사전심사 안내
# ==============================================================
def unknown_closing_lines(result: ScreenResult) -> list[str]:
    asked: list[str] = unknown_facts(result)
    if not (asked or nothing_confirmed(result)) or result.get("status") == "BLOCKED" or choice_form_open(result) or final_lines(result):
        return []
    lines: list[str] = []
    if nothing_confirmed(result):
        items: dict = {item["hs6"]: item for item in result.get("hs_candidates") or [] if item.get("hs6")}
        if items:
            shown: str = " · ".join(f"{dotted(code)} {step_text(short_name(item['name']))}" for code, item in list(items.items())[:3])
            lines.append(f"**후보** {shown} · 확정한 번호가 아니에요.")                                                                 # ✓ 카드 대신 후보
    if asked:
        lines += ["**모른다고 답한 사실** · 아래 사실은 확인하지 못했어요.", "\n".join(f"- {item}" for item in asked)]
    return [*lines, "다음 단계: 서류로 확인해 알려 주시거나, 품목분류 사전심사를 신청하세요."]


# ==============================================================
# 마무리 카드를 테두리 칸에 그림 (정해지지 않았으면 그리지 않음)
# ==============================================================
def render_final_card(result: ScreenResult) -> None:
    lines: list[str] = final_lines(result)                                                                                  # 카드 줄 (정해지지 않았으면 빈 목록)
    if not lines and held_back(result) and final_code(result, ignore_hold=True):                                            # 번호는 좁혀졌지만 검증이 막혔으면
        st.warning(HELD_NOTE)                                                                                               # ✓ 카드 대신 주의 한 칸
    if closing := unknown_closing_lines(result):                                                                            # 못 정한 채 끝나면 모른 사실을 보임
        with st.container(border=True, key=f"unknown_card_{detail_key(result)}"):
            st.markdown("\n\n".join(closing))
    if lines:                                                                                                               # 정해졌으면
        with st.container(border=True, key=f"final_card_{detail_key(result)}"):                                             # 테두리 칸
            st.markdown("  \n".join(lines))                                                                                 # 줄바꿈으로 이어 그림


# ==============================================================
# ? 풍선 글: 6자리마다 아래 10자리 번호·품명 목록 (limit 개까지, 기본 10)
# ==============================================================
def ten_digit_tip(result: ScreenResult, sixes: list[str], limit: int = 10) -> str:
    lines: list[str] = []                                                                                                   # 풍선 줄 (지역 변수)
    for hs6 in dict.fromkeys(sixes):                                                                                        # ? 표시 풍선: 6자리마다 아래 10자리 목록
        codes: list[dict] = national_list(result, hs6)                                                                      # 이 6자리 아래 10자리
        if len(codes) > 1:                                                                                                  # 둘 이상일 때만
            lines.append(f"{dotted(hs6)} 아래 10자리 {len(codes)}개")                                                            # 제목 줄
            lines += [f"- {full_code(row['code'])} {row['name']}" for row in codes[:limit]]                                 # limit 개까지 번호와 품명
            lines += [f"- 외 {len(codes) - limit}개"] if len(codes) > limit else []                                           # 더 있으면 개수
    return "  \n".join(lines)                                                                                               # ? 풍선 글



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
        table([{"대상": item["component"], "HS": f"{item['hs6'][:4]}.{item['hs6'][4:]}", "품목명": item["name"],                 # 코드·대상·품명·후보 출처·선택 이유를 표 행으로 가공
                "고른 근거": item["basis"], "이유": item["reason"],
                **({"근거 등급": GRADE_LABELS[item['grade']], "등급 이유": item.get("grade_reason", "")}
                   if item.get("grade") else {})} for item in result["hs_candidates"]])

    if result.get("code_names"):
        st.subheader("번호의 품목명")                                                                                             # 번호만 나온 답변을 읽을 수 있도록 이름 표 영역 생성
        table([{"HS": f"{code[:4]}.{code[4:]}", "품목명": name} for code, name in result["code_names"].items()])               # 문자열 코드의 자릿수 구분을 복원해 행 목록 생성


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
    table([{"근거 ID": doc["id"], "자료": doc["title"], "원천": doc["source"]["title"], "제공": doc["source"]["provider"],          # 출처 메타데이터를 화면 열 이름으로 구성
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
            rows.append({"수입국": doc["territory_name"], "HS": doc["hs6"], "국가 세번": full_code(rate["national_code"]),         # 한 세율 행이 표의 한 행이 됨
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
        with st.expander(f"{doc['title']} [{doc['id']}]"):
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
    table([{"류": f"제{int(row['chapter'])}류", "류 이름": row["name"], "상태": labels[row["status"]], "이유": row["reason"],
            "판단에 쓴 주 조항": row["note_quote"]} for row in path["chapters"]])                                                  # ① 류 후보와 ② 주 판단

    if path["headings"]:                                                                                                    # ③ 고른 호
        table([{"호": row["heading"], "호 이름": row["name"], "구성품": row["component"], "이유": row["reason"],
                "인용 확인": "호 이름에 있음" if row["quote_found"] else "확인 안 됨"} for row in path["headings"]])

    for point in result.get("branch_points") or []:                                                                         # 분류가 갈리는 지점
        st.caption(f"갈림 지점: {point}")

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


# ==============================================================
# "더 좁히려면 답해 주세요" 칸: 처음엔 아무것도 고르지 않은 상태로 두고, 아는 것만 답하게 한다
#   질문 1(류가 둘 이상이면): "어느 류에 더 가까운가요?" 하나에 후보 류 · 둘 다 해당될 것 같음 · 잘 모르겠음 중 하나
#   (류가 하나면 그 류에 해당하나요? 예 · 아니요 · 잘 모르겠음)
#   질문 2 / N …(사실 질문): 예 · 아니요 · 직접 입력 · 잘 모르겠음. 질문마다 바로 밑에 직접 입력 칸이 처음부터 보이고, 쓰면 직접 입력으로 골라진다
#   칸 맨 아래 자유 칸(그 밖에 알려 줄 사실이나 궁금한 점)은 입력창 말처럼 사실·질문·모름으로 나눈다. 칸이 떠 있는 동안 맨 아래 입력창은 숨긴다
# "잘 모르겠음"도 답으로 센다. 사실로는 붙이지 않고 [이번 차례]의 "모르는 것"으로 넘겨, 답변이 확인할 자료를 알려 준다.
# 폼이 아니라 위젯마다 다시 실행되므로(칸만 다시 그리는 st.fragment), 고른 개수가 버튼에 바로 보이고 하나도 안 고르면 버튼이 꺼진다.
# 위젯 키에는 이번 결과의 지문을 붙여, 다시 실행해 질문이 바뀌면 앞 결과에서 고른 값이 옮겨 붙지 않는다.
# ==============================================================
CHAPTER_BOTH = "둘 다 해당될 것 같음"                                                                                               # 류 질문의 "둘 다" 보기(후보가 셋 이상이면 "여러 류")
UNKNOWN = "잘 모르겠음"                                                                                                          # 사실로 붙이지 않고 "모르는 것"으로 넘기는 보기
DOCUMENT_HEADER = "### 확인할 자료"                                                                                              # 모름이 있을 때 답변이 결론 다음에 두는 제목
HARD_WORDS = re.compile(r"여부|해당|확인|통칙|자료:|근거|품목분류")                                                                         # 서류 이름에 섞이면 코드 문장으로 바꾸는 어려운 말
DOCUMENT_NAME = re.compile(r"표|서$|서류|도면|사진|라벨|설명서|카탈로그|명세|증명|성적서|사양")                                                       # 서류 이름다운 끝말
DEFAULT_DOCUMENTS = [(r"재질|성분|함량|원료|소재|섬유|%|무엇으로", ["성분표", "원재료표"]),                                                        # 무엇으로 만들었나
                     (r"가공|제조|공정|볶|굽|건조|압착|조리|열처리|만들", ["제조공정서"]),                                                          # 어떻게 만들었나
                     (r"기능|용도|작동|구조|회전|전달|부품|장치|기계|움직|쓰", ["제품 설명서", "도면"]),                                                # 무엇을 하나
                     (r"포장|판매|소매|라벨|세트|용량", ["포장 라벨"])]                                                                     # 어떻게 파나
DIRECT_INPUT = "직접 입력"                                                                                                      # 사실 질문의 직접 입력 보기
FREE_ANSWER = "덧붙인 말"                                                                                                       # 자유 칸 말의 말풍선 배지
ANSWER_COLORS = {"예": "green", "아니요": "red", UNKNOWN: "gray", DIRECT_INPUT: "blue", FREE_ANSWER: "blue"}                    # 말풍선 답 배지 색
FREE_LABEL = "그 밖에 알려 줄 사실이나 궁금한 점 (선택)"                                                                                    # 칸 맨 아래 자유 칸(맨 아래 입력창 대신)
BOTH_FACT_TAIL = "설명에 모두 맞아 보인다"                                                                                            # "둘 다" 답이 붙이는 사실의 끝말(바뀐 답이면 지운다)


def render_choice_form(result: ScreenResult, path: RulePath) -> None:
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                              # 이어서 답하기 상한: 갈림 질문 대신 사전심사 안내와 새 상담
        st.info(f"이 상담에서 이어서 답하기를 {RULE_MAX_FOLLOWUPS}번 했어요. 여기까지 확인한 사실로도 후보가 갈리면 관세청 품목분류 사전심사를 권해요.")
        st.button("새 상담 시작", key=f"limit_new_{detail_key(result)}", on_click=new_consultation)
        return
    chapters: list = chapter_checks(path)                                                                                   # 따로 물을 류(사실 질문이 이미 가르는 류는 빠짐)

    if not (chapters or path["questions"]):                                                                                 # 류·사실 질문이 없으면
        if names := split_headings(result):                                                                             # 후보 호가 갈렸는데 다른 질문이 없으면 호 질문
            split_box(result, names)
            return
        if heading := six_heading(result):                                                                                  # 호 안의 6자리를 아직 안 물었으면 6자리 질문
            six_box(result, heading)                                                                                        # 6자리 질문 칸 (이 칸만 다시 실행)
            return                                                                                                          # 입력창 안내는 6자리를 고른 뒤
        st.caption("더 알려 줄 사실이나 궁금한 점은 맨 아래 입력창에 써 주세요.")                                                                   # 물을 것이 없으면 칸을 숨기고 입력창 안내만
        return
    choice_box(result, path, chapters)                                                                                      # 칸만 다시 그리는 조각(보기를 고를 때 화면 전체가 다시 그려지며 튀지 않게)


# ==============================================================
# 갈림 질문 칸 본체. st.fragment 라 보기를 고르면 이 칸만 다시 실행되고(답 개수 버튼도 함께 바뀜),
# 버튼을 눌러 답을 맡기면 queue_choices 의 st.rerun() 이 화면 전체를 다시 실행해 이어서 답변한다.
# ==============================================================
@st.fragment
def choice_box(result: ScreenResult, path: RulePath, chapters: list) -> None:
    previous: ChoiceAnswers = result.get("choices") or {}                                                                   # 앞에서 이미 넘긴 답(이어서 쌓는다)
    run: str = result_key(result, path)                                                                                     # 이번 결과의 지문(위젯 키 구분용)
    total: int = (1 if chapters else 0) + len(path["questions"])                                                            # 화면에 보일 질문 수

    targets: dict[str, str] = target_names(result, path)                                                                    # 후보 호마다 "이름(번호)"
    backed: set[str] = backed_headings(result, path)                                                                        # 관세청 품목분류 고시가 있는 호 ([관세청 품목분류 고시] 표시)

    with st.container(border=True, key=f"choice_tree_{run}"):                                                               # 이 칸 안의 보기에만 가지 선
        st.markdown(TREE_STYLE, unsafe_allow_html=True)
        st.markdown("**더 좁히려면 답해 주세요.** 아는 것만 답하세요. 하나만 답해도 이어서 답변해요.")
        render_combinations(path, 2 if chapters else 1, targets)                                                            # 질문이 둘 이상 갈릴 때 답 조합 요약
        picked, chapter_note, both_fact, unknowns, chapter_row = chapter_question(chapters, run, total, path, targets, backed, result)  # 질문 1: 류
        skipped: list = list(unknowns)                                                                                      # 다시 묻지 않을 모름(류 문장·사실 질문 행)
        rows: list[dict[str, str]] = [chapter_row] if chapter_row else []                                                   # 말풍선에 보일 답 줄
        answers: dict[str, str] = {}                                                                                        # {질문 ID: 예/아니요/기타}
        others: dict[str, str] = {}                                                                                         # {질문 ID: 직접 입력}

        for number, row in enumerate(path["questions"], start=2 if chapters else 1):                                        # 사실 질문마다 번호
            key: str = f"{fingerprint(row['question'])}_{run}"
            labels: dict[str, str] = fact_labels(row, targets, backed)                                                      # 보기마다 이어지는 후보
            choice: str | None = st.radio(f"질문 {number} / {total} · {row['question']}", list(labels), format_func=lambda key, shown=labels: lead_label(shown[key]),  # 보기 글은 이어지는 후보 이름만 색칠해 그림
                                          index=None, key=f"question_{key}",
                                          help=question_tip(result, path, [row.get("yes_heading") or "", row.get("no_heading") or ""]) or None)  # 처음엔 아무것도 안 고름
            options: list[str] = list(labels.values())                                                                      # 말풍선에 남길 가지
            typed: str = st.text_input("직접 입력", key=f"other_{key}", label_visibility="collapsed",
                                       on_change=pick_direct_input, args=(f"question_{key}", f"other_{key}"),
                                       placeholder="직접 입력 (선택): 예·아니요로 답하기 어려우면 여기에 써 주세요 (예: 겉감만 편물, 면 45%)")

            if choice in (DIRECT_INPUT, None) and typed.strip():                                                            # 칸에 쓰면 직접 입력으로 봄(보기를 안 골랐어도)
                others[row["id"]] = typed
                answers[row["id"]] = "기타"
                rows.append(answer_row(DIRECT_INPUT, row["question"], typed, options, labels[DIRECT_INPUT]))
            elif choice == UNKNOWN:                                                                                         # 모름은 사실이 아니라 이번 차례의 모르는 것
                unknowns.append(row["question"])
                skipped.append(row)
                rows.append(answer_row(UNKNOWN, row["question"], "", options, labels[UNKNOWN]))
            elif choice in ("예", "아니요"):
                answers[row["id"]] = choice
                shown_answer: str = row["yes_fact" if choice == "예" else "no_fact"] if either_or(row["question"]) else choice
                rows.append(answer_row(shown_answer, row["question"], "", options, labels[choice], ANSWER_COLORS[choice]))
        free: str = " ".join(st.text_area(FREE_LABEL, key=f"free_{run}", height=68,
                                          placeholder="예: 너트에 볼이 미리 끼워져 납품돼요. 사전심사는 얼마나 걸리나요?").split())[:TYPED_FACT_CHARS]
        count: int = (1 if picked or both_fact else 0) + sum(1 for value in answers.values() if value) + len(unknowns)      # 답한 질문 수(모름 포함)
        clicked: bool = st.button(send_label(count, len(unknowns), bool(free)), type="primary", disabled=not (count or free),
                                  key=f"rule_choices_send_{run}")

    if not clicked:                                                                                                         # 누르지 않은 재실행
        return
    choices: ChoiceAnswers = merged_choices(previous, picked, path["questions"], answers, others)                           # 앞 답에 잇되 같은 질문·류는 이번 답으로 바꿈
    choices = with_chapter_fact(choices, both_fact, chapters)                                                               # 류 답이 있으면 앞의 "둘 다" 사실을 정리

    if free:                                                                                                                # 맨 아래 자유 칸의 말은 입력창 말처럼 사실·질문·모름으로 나눔
        choices = choices | {"said": "\n".join(filter(None, [choices.get("said"), free]))}

    if unknowns:                                                                                                            # 모른다고 고른 질문은 이번 차례의 모르는 것으로
        choices = tidy_choices(choices | {"turn_unknowns": unknowns}) | ({"said": choices["said"]} if choices.get("said") else {})

    choices = remember_unknowns(choices, skipped)                                                                           # 모른 사실은 이 대화에서 다시 묻지 않음

    if not choices.get("said") and not unknowns and same_choices(choices, tidy_choices(previous)):                          # 앞과 같은 답이면 다시 실행할 이유가 없음
        st.info("새로 고른 답이 없어 다시 질문하지 않았습니다.")
        return
    said: list[str] = ([chapter_note] if chapter_note else []) + [
        row["yes_fact"] if answers.get(row["id"]) == "예" else row["no_fact"] if answers.get(row["id"]) == "아니요"
        else f"{row['question']} → {others[row['id']].strip()}"
        for row in path["questions"] if answers.get(row["id"])] + [f"모름: {item}" for item in unknowns] + (
        [f"덧붙인 말: {free}"] if free else [])                                                                                 # 이번에 고른 답
    queue_choices(choices, "고른 답: " + " · ".join(said), rows + ([answer_row(FREE_ANSWER, "", free)] if free else []))       # 사용자 말풍선에 고른 답을 남기고 다시 실행


# ==============================================================
# 6자리 질문 (2026-12-22 사용자 시험: 호 안에 6자리가 여럿인데 묻지 않고 하나로 정하던 문제)
#   류·사실 질문이 다 끝나 후보가 호 하나로 모였는데 그 호 아래 6자리가 둘 이상이고 아직 묻지 않았으면,
#   6자리마다 이름(번호)을 보기로 내놓는다(+ 잘 모르겠음). 고르면 사실로 붙여 이어서 답한다(모델 다시 부름).
#   같은 물품 관세청 품목분류 고시(근거 등급 A)가 6자리를 정한 후보면 묻지 않는다. 한 번 답하면(모름 포함) 다시 묻지 않는다.
# ==============================================================
SIX_UNKNOWN = "잘 모르겠음"                                                                                                      # 6자리 질문의 모름 보기


# ==============================================================
# 6자리 질문을 띄울 호 4자리 (띄우지 않으면 빈 문자열)
# ==============================================================
def six_heading(result: ScreenResult) -> str:
    path: RulePath | None = result.get("rule_path")                                                                         # 규정 단계 결과
    if not path or result.get("status") == "BLOCKED" or chapter_checks(path) or path["questions"]:                          # 규정 단계가 없거나 차단이거나 류·사실 질문이 남았으면
        return ""                                                                                                           # 6자리 질문 없음
    items: list[HsCandidate] = [item for item in result.get("hs_candidates") or [] if item.get("hs6")]                      # 후보
    headings: set[str] = {item["hs6"][:4] for item in items}                                                                # 후보의 호
    if len(headings) != 1 or any(item.get("grade") == "A" for item in items):                                               # 호가 하나가 아니거나 같은 물품 고시가 정했으면
        return ""                                                                                                           # 6자리 질문 없음
    heading: str = next(iter(headings))                                                                                     # 후보가 모인 호
    if heading in (tidy_choices(result.get("choices")).get("six_picks") or {}):                                             # 이미 6자리 질문에 답했으면 (모름 포함)
        return ""                                                                                                           # 다시 묻지 않음
    return heading if len((result.get("heading_sixes") or {}).get(heading) or []) > 1 else ""                               # 그 호 아래 6자리가 둘 이상일 때만


# ==============================================================
# 6자리 보기 이름: "기타"처럼 이름만으로 모르면 5자리 묶음 이름을 앞에 ("차체의 그 밖의 부분품과 부속품 중 기타")
# ==============================================================
def six_text(row: dict) -> str:
    name: str = " ".join((row.get("name") or "").split()).replace("ㆍ", "·")                                                 # 6자리 품명 (공백 정리)
    group: str = " ".join((row.get("group") or "").split()).replace("ㆍ", "·")                                               # 5자리 묶음 이름
    return f"{group} 중 {name}" if group and GENERIC_NAME.match(name) else name                                              # 뜻 없는 이름이면 묶음 이름과 함께


# ==============================================================
# 6자리 질문 보기 {6자리: 보기 글}: 이름(번호) · 고시가 있으면 [관세청 품목분류 고시], 맨 끝에 잘 모르겠음
# ==============================================================
def six_options(result: ScreenResult, heading: str) -> dict[str, str]:
    options: dict[str, str] = {}                                                                                            # 보기 (지역 변수)
    for row in (result.get("heading_sixes") or {}).get(heading) or []:                                                      # 호 아래 6자리마다
        backed: bool = bool(deciding_cases(result, {"hs6": row["code"]}))                                                   # 이 6자리를 정한 고시가 검색됐는지
        options[row["code"]] = f"{six_text(row)}({dotted(row['code'])}) {source_tag(backed)}"                               # 이름(번호) [근거]
    return options | {SIX_UNKNOWN: UNKNOWN_LEAD}                                                                            # 맨 끝에 모름


# ==============================================================
# 6자리 보기 글을 화면 글로: 이름(번호)은 파랑·굵게, 근거 표시는 색 (모름 보기는 그대로)
# ==============================================================
def six_option_label(text: str) -> str:
    found = re.match(rf"^(.*?){TAG_PATTERN}$", text)                                                                        # "이름(번호) [근거]"
    if text == UNKNOWN_LEAD or not found:                                                                                   # 모름 보기는 그대로
        return text                                                                                                         # 그대로
    name: str = re.sub(r"([\\\[\]*_])", r"\\\1", found.group(1))                                                            # 색 칸을 깨는 글자만 막음
    return f":{LEAD_COLOR}[**{name}**]{colored_tag(found.group(2))}"                                                        # 이름(번호) 파랑·굵게 + 근거 색


# ==============================================================
# 6자리 질문 답을 앞의 답에 잇는다: 고른 6자리는 사실 한 줄과 six_picks 로, 모름은 이번 차례의 모르는 것으로
#   입력: 앞의 답, 호, 고른 6자리(또는 잘 모르겠음), 보기 글. 반환: 다음 차례에 넘길 답
# ==============================================================
def six_choices(previous: ChoiceAnswers | None, heading: str, code: str, label: str) -> ChoiceAnswers:
    base: ChoiceAnswers = {key: value for key, value in tidy_choices(previous).items() if not key.startswith("turn_")}      # 앞 차례 묶음은 빼고 쌓인 답만
    picks: dict[str, str] = dict(base.get("six_picks") or {}) | {heading: "" if code == SIX_UNKNOWN else code}              # 이 호는 답했음 (모름은 빈 문자열)
    if code == SIX_UNKNOWN:                                                                                                 # 모름이면 사실 없이 모르는 것으로
        return tidy_choices(base | {"six_picks": picks, "turn_unknowns": [f"제{heading}호 안의 6자리 가운데 어느 것인지"]})
    name: str = re.sub(rf"\({re.escape(dotted(code))}\).*$", "", label).strip()                                             # 보기 글에서 번호·근거 표시를 뗀 이름
    fact: str = f"이 물품은 제{heading}호 안에서 「{name}」({dotted(code)})에 해당한다"                                                     # 답변·후보 고르기에 붙일 사실
    return tidy_choices(base | {"six_picks": picks, "facts": [*base["facts"], fact], "turn_facts": [fact]})


# ==============================================================
# 6자리 질문 칸. st.fragment 라 보기를 고르면 이 칸만 다시 실행되고, 버튼을 누르면 queue_choices 가 이어서 답변한다
# ==============================================================
@st.fragment
def six_box(result: ScreenResult, heading: str) -> None:
    options: dict[str, str] = six_options(result, heading)                                                                  # 보기 {6자리: 글}
    run: str = detail_key(result)                                                                                           # 이번 결과의 위젯 키
    now: list[str] = [dotted(item["hs6"]) for item in result.get("hs_candidates") or [] if item["hs6"][:4] == heading]      # 지금 답변이 본 6자리
    heading_name: str = next((row["name"] for row in (result.get("rule_path") or {}).get("headings") or []
                              if row["heading"] == heading), "")                                                            # 호 이름 (규정 단계 결과)
    asked: str = f"제{heading}호 안에서 어느 것에 더 가까운가요?"                                                                          # 말풍선에 그대로 보일 질문

    with st.container(border=True, key=f"choice_tree_six_{heading}_{run}"):                                                 # 가지 선 모양은 질문 칸과 같게
        st.markdown(TREE_STYLE, unsafe_allow_html=True)
        st.markdown(f"**6자리도 골라 주세요.** {short_name(heading_name) or '이 호'}(제{heading}호) 안에 6자리가 "
                    f"{len(options) - 1}개 있는데, 어느 것인지 아직 묻지 않았어요.")                                                         # 왜 묻는지 한 줄
        if now:                                                                                                             # 지금 답변이 고른 6자리가 있으면
            st.caption(f"지금 답변은 {' · '.join(now)} 쪽으로 봤어요. 맞는지 골라 주세요.")                                                    # 모델이 고른 번호를 알림
        choice: str | None = st.radio(asked, list(options), format_func=lambda key, shown=options: six_option_label(shown[key]),
                                      index=None, key=f"six_{heading}_{run}")                                               # 처음엔 아무것도 안 고름
        clicked: bool = st.button("이 6자리로 이어서 답하기", type="primary", disabled=choice is None,
                                  key=f"six_send_{heading}_{run}")                                                          # 고르면 켜짐

    if not (clicked and choice):                                                                                            # 누르지 않은 재실행
        return                                                                                                              # 아무것도 안 함
    picked: str = options[choice]                                                                                           # 고른 보기 글
    queue_choices(six_choices(result.get("choices"), heading, choice, picked),
                  f"고른 답: {picked if choice != SIX_UNKNOWN else '모름: 6자리'}",
                  [answer_row(choice if choice == SIX_UNKNOWN else "예", asked, "", list(options.values()), picked)])        # 말풍선에 가지 모양으로 남기고 이어서 답변


# ==============================================================
# 호 질문 대상: 같은 구성품의 후보가 서로 다른 호(4자리)로 갈렸는데 류·사실 질문이 없을 때의 {호: 보기 이름}
# 물을 수단이 없어 사전심사 안내로 끝나던 문제를 막음 (2026-12-22 실DB 점검: 곰인형 손난로 9503 / 6307).
# 구성품이 다른 후보(세트·결합 물품)는 갈린 것이 아니므로 묻지 않고, 같은 물품 고시(A)가 정했거나 이미 물은 호면 묻지 않음
# ==============================================================
def split_headings(result: ScreenResult) -> dict[str, str]:
    path: RulePath | None = result.get("rule_path")                                                                     # 규정 단계 결과
    if not path or result.get("status") == "BLOCKED" or chapter_checks(path) or path["questions"]:                      # 다른 질문이 남았으면 그것부터
        return {}                                                                                                       # 호 질문 없음
    asked: set[str] = set(tidy_choices(result.get("choices")).get("split_asked") or [])                                 # 이미 물은 호
    groups: dict[str, list[HsCandidate]] = {}                                                                           # {구성품: 후보}
    for item in result.get("hs_candidates") or []:                                                                      # 구성품별로 묶음
        if item.get("hs6"):
            groups.setdefault(item.get("component") or "", []).append(item)
    for items in groups.values():                                                                                       # 갈린 구성품을 앞에서부터
        names: dict[str, str] = {}
        for item in items:
            names.setdefault(item["hs6"][:4], short_name((item.get("name") or "").split(" > ")[0]))                     # 호마다 이름 하나
        if len(names) > 1 and not set(names) <= asked and not any(item.get("grade") == "A" for item in items):
            return names                                                                                                # 물을 호들
    return {}                                                                                                           # 갈린 구성품 없음


# ==============================================================
# 호 질문 답을 앞의 답에 잇는다: 고른 호는 사실 한 줄과 그 호(fact_headings)로, 모름은 이번 차례의 모르는 것으로
#   입력: 앞의 답, {호: 이름}, 고른 호(또는 잘 모르겠음). 반환: 다음 차례에 넘길 답
# ==============================================================
def split_choices(previous: ChoiceAnswers | None, names: dict[str, str], code: str) -> ChoiceAnswers:
    base: ChoiceAnswers = {key: value for key, value in tidy_choices(previous).items() if not key.startswith("turn_")}  # 쌓인 답만
    base["split_asked"] = sorted(set(base.get("split_asked") or []) | set(names))                                       # 같은 호들을 다시 묻지 않음
    if code not in names:                                                                                               # 모름이면 사실 없이 모르는 것으로
        listed: str = "·".join(f"제{heading}호" for heading in names)
        return tidy_choices(base | {"turn_unknowns": [f"{listed} 가운데 어느 것인지"]})
    fact: str = f"이 물품은 제{code}호 「{names[code]}」에 해당한다"                                                                 # 답변·후보 고르기에 붙일 사실
    leads: dict[str, str] = dict(base.get("fact_headings") or {}) | {fact: code}                                        # 고른 호는 다음 후보에서 빼지 않음
    return tidy_choices(base | {"facts": [*base["facts"], fact], "turn_facts": [fact], "fact_headings": leads})


# ==============================================================
# 호 질문 칸: 보기 하나를 고르고 버튼을 누르면 그 호로 이어서 답변
# ==============================================================
@st.fragment
def split_box(result: ScreenResult, names: dict[str, str]) -> None:
    options: dict[str, str] = {code: f"{name}(제{code}호)" for code, name in names.items()} | {SIX_UNKNOWN: UNKNOWN_LEAD}  # 보기 {호: 글}
    run: str = detail_key(result)                                                                                       # 이번 결과의 위젯 키
    asked: str = "어느 호에 더 가까운가요?"                                                                                       # 말풍선에 그대로 보일 질문
    with st.container(border=True, key=f"choice_tree_split_{run}"):                                                     # 가지 선 모양은 질문 칸과 같게
        st.markdown(TREE_STYLE, unsafe_allow_html=True)
        st.markdown(f"**어느 쪽인지 골라 주세요.** 후보가 {len(names)}개 호로 갈렸어요.")
        choice: str | None = st.radio(asked, list(options), format_func=options.get, index=None, key=f"split_{run}")
        clicked: bool = st.button("이 호로 이어서 답하기", type="primary", disabled=choice is None, key=f"split_send_{run}")
    if not (clicked and choice):                                                                                        # 누르지 않은 재실행
        return
    queue_choices(split_choices(result.get("choices"), names, choice),
                  f"고른 답: {options[choice] if choice != SIX_UNKNOWN else '모름: 호'}",
                  [answer_row(choice if choice == SIX_UNKNOWN else "예", asked, "", list(options.values()), options[choice])])


# ==============================================================
# 글자 트리: 질문 칸의 보기를 가지(├ └) 모양으로 보이고, 보기마다 "→ 이름(번호) 쪽 후보"를 붙인다.
# 답한 뒤 "내 답" 말풍선에도 같은 가지가 남고 고른 줄만 색·굵게, 나머지는 흐리게 보인다.
# 가지 선은 CSS 로 라디오 보기 앞에 붙인다(CSS 가 안 먹어도 보기 글은 그대로 읽힌다)
# ==============================================================
TREE_STYLE = """<style>
[class*="st-key-choice_tree"] [role="radiogroup"] label { position: relative; padding-left: 1.2rem; }
[class*="st-key-choice_tree"] [role="radiogroup"] label::before { content: "├"; position: absolute; left: 0.1rem; color: rgba(134, 142, 150, 0.9); }
[class*="st-key-choice_tree"] [role="radiogroup"] > div:last-child label::before { content: "└"; }
</style>"""                                                                                                                 # 질문 칸 안의 라디오 보기에만 가지 선
UNKNOWN_LEAD = f"{UNKNOWN} → 확인할 자료를 알려 드려요"                                                                                # 모름 보기 글(모르면 결론 아래 확인할 자료 칸이 뜸)
NOTICE_TAG = "[관세청 품목분류 고시]"                                                                                                # 보기 글 끝의 관세청 품목분류 고시 표시
SCHEDULE_TAG = "[관세율표]"                                                                                                     # 고시 없이 관세율표 규정으로 좁힌 후보 (2026-12-22 사용자 요청: 두 근거를 이름으로 구분)
TAG_PATTERN = r"( \[(?:관세청 품목분류 고시|관세율표)\])?"                                                                               # 보기 글 끝의 근거 표시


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


LEAD_COLOR = "blue"                                                                                                         # 보기 글에서 이어지는 후보(이름(번호))의 색


GENERIC_NAME = re.compile(r"^(?:기타|그 밖의|그밖의)")                                                                              # 소호 이름만으로는 무엇인지 알 수 없는 이름


def short_name(name: str) -> str:
    parts: list[str] = re.split(r"\s*>\s*", name)                                                                           # 6자리 품명은 "호 이름 > 소호 이름" 꼴
    text: str = parts[-1] if len(parts) == 1 or not GENERIC_NAME.match(parts[-1]) else parts[0]                             # 끝 이름이 "기타"처럼 뜻이 없으면 호 이름
    text = re.split(r"[\[(（,]", text)[0].strip(" ,ㆍ·").replace("ㆍ", "·")                                                    # 괄호 속 예시·설명과 쉼표 뒤 나열은 빼고 가운뎃점은 읽기 쉬운 점으로
    return text                                                                                                             # 이름은 줄이지 않음 (2026-12-22 사용자 요청)


# ==============================================================
# 후보 호마다 "이름(번호)": 답변의 HS 후보에 그 호의 6자리가 하나 있으면 "휴대용 자동자료처리기계(8471.30)",
# 아니면 호 이름으로 "영상기록용이나 재생용 기기(제8521호)"
# ==============================================================
def target_names(result: ScreenResult, path: RulePath) -> dict[str, str]:
    six: dict[str, str] = {code: name for code, name in (result.get("code_names") or {}).items() if len(code) == 6}         # 답변에 나온 6자리 번호의 품명
    six |= {item["hs6"]: item["name"] for item in result.get("hs_candidates") or []}                                        # 선정 후보가 있으면 그 품명을 먼저
    names: dict[str, str] = {}

    for row in path["headings"]:
        codes: list[str] = [code for code in six if code.startswith(row["heading"])]                                        # 이 호에 속한 6자리
        names[row["heading"]] = (f"{short_name(six[codes[0]])}({six_label(result, codes[0])})" if len(codes) == 1           # 6자리 하나면 이름(번호 또는 □□□□), 아니면 호
                                 else f"{short_name(row['name'])}(제{row['heading']}호)")
    return names


# ==============================================================
# 호마다 보기 이름에 쓰인 6자리 {호: 6자리} (그 호의 6자리가 하나일 때만)
# ==============================================================
def target_sixes(result: ScreenResult, path: RulePath) -> dict[str, str]:
    six: list[str] = [code for code in (result.get("code_names") or {}) if len(code) == 6]                                  # 답변에 이름이 나온 6자리
    six += [item["hs6"] for item in result.get("hs_candidates") or []]                                                      # 후보 6자리
    found: dict[str, str] = {}                                                                                              # {호: 6자리}
    for row in path["headings"]:                                                                                            # 규정 단계가 고른 호마다
        codes: list[str] = list(dict.fromkeys(code for code in six if code.startswith(row["heading"])))                     # 그 호에 속한 6자리 (중복 제거)
        if len(codes) == 1:                                                                                                 # target_names 가 6자리로 이름 붙인 호만
            found[row["heading"]] = codes[0]                                                                                # 그 6자리
    return found                                                                                                            # 6자리로 이름 붙인 호


# ==============================================================
# 사실 질문의 ? 풍선 글: 답이 가리키는 호의 이름 전체 + 그 6자리 아래 10자리 목록
# ==============================================================
def question_tip(result: ScreenResult, path: RulePath, headings: list[str]) -> str:
    return heading_tip(result, path, headings)                                                                              # 답이 가리키는 호마다 이름 → 후보 번호, 10자리 목록


# ==============================================================
# ? 풍선 공통 글 (2026-12-22 사용자 요청: 풍선에도 후보 번호가 보이게)
#   호마다 "제1904호 호 이름 → 후보 이름(번호)" 한 줄, 그 6자리 아래 10자리가 여럿이면 번호·품명 목록(limit 개까지)
#   입력: 결과, 규정 경로, 호 4자리 목록, 10자리 목록 상한. 반환: 줄바꿈으로 이은 풍선 글
# ==============================================================
def heading_tip(result: ScreenResult, path: RulePath, headings: list[str], limit: int = 10) -> str:
    names: dict[str, str] = {row["heading"]: row["name"] for row in path["headings"]}                                       # 호 4자리 → 호 이름 전체
    targets: dict[str, str] = target_names(result, path)                                                                    # 호 4자리 → 후보 이름(번호)
    sixes: dict[str, str] = target_sixes(result, path)                                                                      # 호 4자리 → 보기에 보인 6자리
    blocks: list[str] = []                                                                                                  # 호마다 한 덩어리 (지역 변수)
    for code in dict.fromkeys(headings):                                                                                    # 답이 가리키는 호마다 (중복 제거)
        if code not in names:                                                                                               # 규정 경로에 없는 호는
            continue                                                                                                        # 건너뜀
        line: str = f"제{code}호 {names[code]}" + (f" → {targets[code]}" if code in targets else "")                          # 호 이름 → 후보 이름(번호)
        detail: str = ten_digit_tip(result, [sixes[code]], limit) if code in sixes else ""                                  # 그 6자리 아래 10자리 목록
        blocks.append("  \n".join(filter(None, [line, detail])))                                                            # 호 줄 + 10자리 목록
    return "  \n\n".join(blocks)                                                                                            # 호 사이는 빈 줄


# ==============================================================
# 류 질문의 ? 풍선 글: 류마다 류 이름 전체 줄과, 그 류에서 고른 호의 후보 번호·10자리 목록(8개까지, 더 있으면 외 N개)
#   입력: 결과, 규정 경로, {류 2자리: "제19류 「…」"}. 반환: 류 사이를 빈 줄로 나눈 풍선 글
# ==============================================================
def chapter_tip(result: ScreenResult, path: RulePath, names: dict[str, str]) -> str:
    blocks: list[str] = []                                                                                                  # 류마다 한 덩어리 (지역 변수)
    for chapter, title in names.items():                                                                                    # 보기에 나온 류마다
        headings: list[str] = [row["heading"] for row in path["headings"] if row["chapter"] == chapter][:2]                 # 그 류에서 고른 호 (보기 글과 같은 두 개까지)
        blocks.append("  \n".join(filter(None, [title, heading_tip(result, path, headings, 8)])))                           # 류 이름 + 호·후보 번호·10자리
    return "  \n\n".join(blocks)                                                                                            # 류 사이는 빈 줄


# ==============================================================
# 류 질문 보기 뒤에 붙일 " → 이름(번호) 쪽 후보 [근거]" (그 류에서 고른 호 두 개까지)
# ==============================================================
def chapter_targets(chapter: str, path: RulePath, targets: dict[str, str], backed: set[str] | frozenset = frozenset()) -> str:
    rows: list[dict] = [row for row in path["headings"] if row["chapter"] == chapter][:2]                                   # 그 류에서 고른 호(두 개까지)
    tag: str = f" {source_tag(any(row['heading'] in backed for row in rows))}"                                              # 사실 질문 보기와 같은 기준(후보 번호에 고시가 있는지)
    return f" → {' · '.join(targets[row['heading']] for row in rows)} 쪽 후보{tag}" if rows else ""                            # " → 이름(번호) · 이름(번호) 쪽 후보 [근거]"


# ==============================================================
# 보기 글을 화면에 그릴 때: "→ 이름(번호) 쪽 후보"의 이름(번호)만 색·굵게 해 답(예·아니요)과 구별한다.
# 보기 값(답 처리·말풍선용 글)은 그대로 두고 그리는 글만 바꾼다
# ==============================================================
def lead_label(text: str) -> str:
    found = re.match(rf"^(.*?) → (.+?) 쪽 후보{TAG_PATTERN}$", text)                                                           # "… → 이름(번호) 쪽 후보 [근거]"
    if not found:                                                                                                           # 직접 입력·모름 보기는 그대로
        return text                                                                                                         # 그대로
    name: str = re.sub(r"([\\\[\]*_])", r"\\\1", found.group(2))                                                            # 색 칸을 깨는 글자만 막음
    tag: str = colored_tag(found.group(3))                                                                                  # 고시 초록·관세율표 회색
    return f"{found.group(1)} → :{LEAD_COLOR}[**{name}**] 쪽 후보{tag}"                                                        # 이름(번호)만 파랑·굵게, 근거 표시는 색


# ==============================================================
# 사실 질문의 보기 글: {보기 값: 화면 글}. 예·아니요는 그 답이 가리키는 호를 "→ 이름(번호) 쪽 후보"로
# ==============================================================
def fact_labels(row: dict, targets: dict[str, str], backed: set[str] | frozenset = frozenset()) -> dict[str, str]:
    labels: dict[str, str] = {}

    for answer, key in (("예", "yes_heading"), ("아니요", "no_heading")):
        code: str = row.get(key) or ""
        tag: str = f" {source_tag(code in backed)}"                                                                         # 고시가 있으면 [관세청 품목분류 고시], 없으면 [관세율표]
        word: str = row.get("yes_fact" if answer == "예" else "no_fact") if either_or(row.get("question", "")) else ""
        word = word or answer                                                                                   # 둘 중 하나를 묻는 질문은 사실 문장을 보기로
        labels[answer] = f"{word} → {targets[code]} 쪽 후보{tag}" if code in targets else word                  # 답이 가리키는 호 이름(번호)과 근거 표시
    return labels | {DIRECT_INPUT: f"{DIRECT_INPUT} (아래 칸에 써 주세요)", UNKNOWN: UNKNOWN_LEAD}


# ==============================================================
# 답 조합 요약: 질문이 둘 이상 갈릴 때만(하나면 보기 글이 같은 말을 하므로 뺀다). 후보마다 그쪽으로 가는 답을 한 줄씩
# ==============================================================
def combination_lines(path: RulePath, first: int, targets: dict[str, str] | None = None) -> list[str]:
    targets = targets or {}
    leads: dict[str, list[str]] = {}                                                                                        # {호: [이 호로 가는 답]}
    splits: int = 0                                                                                                         # 답에 따라 갈리는 질문 수

    for number, row in enumerate(path["questions"], start=first):                                                           # 화면의 질문 번호와 같게
        yes, no = row.get("yes_heading") or "", row.get("no_heading") or ""
        if yes == no:                                                                                                       # 답에 따라 갈리지 않는 질문
            continue
        splits += 1
        for label, code in (("예", yes), ("아니요", no)):
            if code:
                said: str = row["yes_fact" if label == "예" else "no_fact"] if either_or(row.get("question", "")) else label
                leads.setdefault(code, []).append(f"질문 {number} {said}")
    if splits < 2 or len(leads) < 2:                                                                                        # 갈리는 질문이 하나면 보기 글로 충분
        return []
    return [f"- {targets.get(code, f'제{code}호')} 쪽 후보: {' · '.join(answers)}" for code, answers in leads.items()]


def render_combinations(path: RulePath, first: int, targets: dict[str, str]) -> None:
    lines: list[str] = combination_lines(path, first, targets)

    if lines:
        st.caption("여러 질문의 답을 합치면 이렇게 좁혀져요 (호까지의 후보이며 확정이 아니에요)")
        st.markdown("\n".join(lines))
        st.caption("서로 다른 후보 쪽 답이 섞이면, 다음 차례에 주된 기능을 물어 가려요.")


# ==============================================================
# 이어서 답변 버튼 글: 답한 질문 수(모름 포함)와 자유 칸에 쓴 말이 있는지
# ==============================================================
def send_label(count: int, unknowns: int, free: bool) -> str:
    if not (count or free):
        return "답한 질문이 없어요"
    parts: list[str] = ([f"답 {count}개" + (f"(모름 {unknowns}개 포함)" if unknowns else "")] if count else []) + (["덧붙인 말"] if free else [])
    return " + ".join(parts) + "로 이어서 답변"


# ==============================================================
# 직접 입력 칸에 쓰면 그 질문의 보기를 "직접 입력"으로 바꾼다 (입력 칸 on_change 콜백이라 위젯 값을 바꿀 수 있다)
# ==============================================================
def pick_direct_input(radio_key: str, text_key: str) -> None:
    if (st.session_state.get(text_key) or "").strip():
        st.session_state[radio_key] = DIRECT_INPUT


# ==============================================================
# 말풍선 답 줄 하나: {answer: 배지 글, color: 배지 색, text: 직접 쓴 말, question: 작게 붙일 질문}
# ==============================================================
def answer_row(answer: str, question: str, text: str = "", options: list[str] | None = None, picked: str = "",
               color: str = "") -> dict:
    return {"answer": answer, "color": color or ANSWER_COLORS.get(answer, "gray"), "question": question} | (
        {"text": " ".join(text.split())} if text.strip() else {}) | ({"options": options, "picked": picked} if options else {})


# ==============================================================
# 질문 칸이 화면에 뜨는 결과인지 (render_result 가 render_choice_form 을 부르는 조건과 같음). 뜨면 맨 아래 입력창을 숨긴다
# ==============================================================
def choice_form_open(result: ScreenResult) -> bool:
    path: RulePath | None = result.get("rule_path")
    reason: str | None = result.get("blocked_reason") or result.get("withheld_reason")

    if not path or result.get("status") == "BLOCKED" or reason == "out_of_scope" or followups_used() >= RULE_MAX_FOLLOWUPS:
        return False
    return bool(chapter_checks(path) or path["questions"] or split_headings(result) or six_heading(result))                                           # 류·사실 질문이나 6자리 질문이 남았으면 칸이 뜸


# ==============================================================
# 질문 1: 류 확인. 후보 류가 둘 이상이면 한 질문에 하나만 고르고, 하나면 예·아니요·잘 모르겠음
#   반환: ({류: 예/아니요}, 말풍선에 보일 고른 답, "둘 다" 사실 또는 "", 모르는 것 목록)
# ==============================================================
def chapter_question(chapters: list, run: str, total: int, path: RulePath | None = None,
                     targets: dict[str, str] | None = None,
                     backed: set[str] | frozenset = frozenset(),
                     result: ScreenResult | None = None) -> tuple[dict[str, str], str, str, list[str], dict | None]:
    if not chapters:
        return {}, "", "", [], None
    targets = targets or {}
    names: dict[str, str] = {row["chapter"]: f"제{int(row['chapter'])}류 「{row['name']}」" for row in chapters}                # 보기 값(답 처리용, 바꾸지 않음)
    shown: dict[str, str] = {row["chapter"]: f"{short_name(row['name'])}(제{int(row['chapter'])}류)" for row in chapters}     # 화면 글: 이름(번호)
    leads: dict[str, str] = {code: chapter_targets(code, path, targets, backed) if path else "" for code in names}          # 그 류에서 이어지는 후보
    tip: str = chapter_tip(result, path, names) if result and path else "  \n".join(names.values())                         # ? 풍선: 류 이름 전체와 류마다 이어지는 후보 번호·10자리

    if len(chapters) == 1:                                                                                                  # 류 후보가 하나면 해당 여부만
        code: str = chapters[0]["chapter"]
        labels: dict[str, str] = {"예": f"예{leads[code]}", "아니요": "아니요 → 다른 류를 다시 찾아요", UNKNOWN: UNKNOWN_LEAD}
        asked: str = f"이 물품이 {shown[code]}에 해당하나요?"                                                                         # 말풍선에 그대로 보일 질문
        answer: str | None = st.radio(f"질문 1 / {total} · {asked}", list(labels), format_func=lambda key, shown=labels: lead_label(shown[key]),  # 보기 글은 이어지는 후보 이름만 색칠
                                      index=None, key=f"chapter_{code}_{run}", help=tip)
        if answer == UNKNOWN:
            return {}, "", "", [f"이 물품이 {names[code]}에 해당하는지"], answer_row(UNKNOWN, asked, "", list(labels.values()), labels[UNKNOWN])
        return ({code: answer}, f"제{int(code)}류 {answer}", "", [], answer_row(answer, asked, "", list(labels.values()), labels[answer])) \
            if answer else ({}, "", "", [], None)
    both: str = CHAPTER_BOTH if len(chapters) == 2 else "여러 류에 해당될 것 같음"                                                    # 후보 수에 맞춘 "둘 다" 보기
    labels = {name: f"{shown[code]}{leads[code]}" for code, name in names.items()} | {both: f"{both} → 어느 쪽이 주된지 따져 봐요",
                                                                                     UNKNOWN: UNKNOWN_LEAD}
    asked = "이 물품은 어느 류에 더 가까운가요?"                                                                                          # 말풍선에 그대로 보일 질문
    answer = st.radio(f"질문 1 / {total} · {asked} (하나만 고르세요)", list(labels), format_func=lambda key, shown=labels: lead_label(shown[key]),  # 류가 여럿이면 하나 고르기
                      index=None, key=f"chapter_pick_{run}", help=tip)
    options: list[str] = list(labels.values())                                                                              # 말풍선에 남길 가지

    if answer in names.values():                                                                                            # 한 류를 고르면 그 류를 맞다로
        code = next(key for key, name in names.items() if name == answer)
        return {code: "예"}, f"제{int(code)}류에 더 가까움", "", [], answer_row(answer, asked, "", options, labels[answer], "violet")
    if answer == both:                                                                                                      # 둘 다면 류를 정하지 않고 사실로 넘겨 답변이 통칙 3으로 따지게
        listed: str = "·".join(f"제{int(code)}류" for code in names)
        return {}, f"{listed} 둘 다 해당될 것 같음", f"이 물품은 {listed} {BOTH_FACT_TAIL}", [], answer_row(both, asked, "", options, labels[both], "orange")
    if answer == UNKNOWN:                                                                                                   # 모름: 사실 없이 모르는 것으로
        return {}, "", "", [f"이 물품이 {'·'.join(names.values())} 중 어느 류에 더 가까운지"], answer_row(UNKNOWN, asked, "", options, labels[UNKNOWN])
    return {}, "", "", [], None                                                                                             # 안 고름


# ==============================================================
# 류 답을 사실 묶음에 반영: "둘 다"면 그 사실을 붙이고, 이번에 류를 하나 골랐으면 앞의 "둘 다" 사실을 지운다
# ==============================================================
def with_chapter_fact(choices: ChoiceAnswers, both_fact: str, chapters: list) -> ChoiceAnswers:
    picked_one: bool = any(row["chapter"] in choices["confirmed_chapters"] for row in chapters)                             # 이번 결과의 류 가운데 맞다로 고른 것이 있는지

    if not (both_fact or picked_one):
        return choices
    facts: list[str] = [fact for fact in choices["facts"] if not fact.endswith(BOTH_FACT_TAIL)]                             # 앞의 "둘 다" 사실은 이번 류 답으로 바뀜
    turn: list[str] = [fact for fact in choices.get("turn_facts") or [] if not fact.endswith(BOTH_FACT_TAIL)]

    if both_fact:
        facts.append(both_fact)
        turn.append(both_fact)
    said: dict[str, str] = {"said": choices["said"]} if choices.get("said") else {}                                         # 직접 입력 답은 그대로 넘김
    return tidy_choices(choices | {"facts": facts, "turn_facts": turn}) | said


# ==============================================================
# 문자열의 짧은 지문 (위젯 키에 쓰는 8자리)
# ==============================================================
def fingerprint(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]                                                               # 같은 문장이면 같은 값


# ==============================================================
# 결과 한 건의 지문: 질문, 류·상태, 갈림 질문 문장, 반영한 답이 같으면 같은 값
# ==============================================================
def result_key(result: ScreenResult, path: RulePath) -> str:
    parts = [result.get("question", ""), *(f"{row['chapter']}:{row['status']}" for row in path["chapters"]),
             *(row["question"] for row in path["questions"]), *path["answered_facts"]]                                      # 화면에 보이는 선택지를 정하는 값
    return fingerprint("\n".join(parts))


# ==============================================================
# 두 답 묶음이 같은지 (순서는 무시)
# ==============================================================
def same_choices(new: ChoiceAnswers, old: ChoiceAnswers) -> bool:
    keys = ("confirmed_chapters", "rejected_chapters", "facts")                                                             # 비교할 답 종류
    return all(set(new.get(key) or []) == set(old.get(key) or []) for key in keys)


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
    turns: list[dict[str, str]] = [] if request.choices is None else list(st.session_state.get("turns") or [])              # 새 질문이면 새 대화
    turns.append({"role": "user", "text": request.note or request.question}
                 | ({"answers": request.answers} if request.answers else {}))                                               # 사용자 말풍선: 질문, 고른 답(답 줄), 직접 쓴 사실
    number: int = sum(turn["role"] == "assistant" for turn in turns) + 1                                                    # 몇 번째 답변인지
    turns.append({"role": "assistant", "text": turn_summary(result), "line": turn_line(result, number)})                    # 이전 답변으로 접힐 때 보일 글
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
    return name_first(readable_answer(answer, result.get("documents") or [])) if answer else STATUS_LABELS[result["status"]]


# ==============================================================
# 지난 답변의 한 줄 요약 (새 모델 호출 없이 후보·등급으로): "1차: 6109.10 후보 외 2개, 근거 등급 B"
# 후보가 없으면 상태 문구나 답변 첫 문장 앞부분
# ==============================================================
def turn_line(result: ScreenResult, number: int) -> str:
    if "error" in result:                                                                                                   # 실행 실패
        return f"{number}차: 실행 실패"
    candidates: list[HsCandidate] = result.get("hs_candidates") or []                                                       # 선정된 후보
    badge: str = f" · {GRADE_LABELS.get(result['badge'], result['badge'])}" if result.get("rule_path") and result.get("badge") else ""  # 규정 단계를 쓴 실행만

    if candidates:
        more: str = f" 외 {len(candidates) - 1}개" if len(candidates) > 1 else ""
        tag: str = source_tag(bool(deciding_cases(result, candidates[0])))                                                  # 첫 후보 번호를 정한 고시가 있는지
        return f"{number}차: {short_name(candidates[0]['name'])}({six_label(result, candidates[0]['hs6'])}) 후보 {tag}{more}{badge}"  # "N차: 이름(번호) 후보 [근거] 외 N개 · 등급"
    first: str = turn_summary(result).split("\n", 1)[0]                                                                     # 답변 첫 줄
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
            st.caption("답변 아래 질문에 답하거나 맨 아래 입력창에 사실을 쓰면 여기에 쌓입니다. 궁금한 점은 사실로 쌓지 않고 그 차례 답변에서 다룹니다.")

        for kind, value, label in items:                                                                                    # 항목마다 지우기 버튼
            left, right = st.columns([6, 1])
            left.markdown(label)

            if right.button("✕", key=f"drop_{kind}_{fingerprint(value)}", help="이 답을 빼고 다시 답변", disabled=limited):
                dropped = without_choices(choices, {value} if kind == "fact" else set(), {value} if kind == "confirmed" else set(),
                                          {value} if kind == "rejected" else set())
                queue_choices(dropped, f"뺀 답: {label}")

        if len(choices["facts"]) >= RULE_MAX_FACTS:                                                                         # 상한에 닿으면 오래된 답부터 빠진다는 안내
            st.caption(f"사실은 최근 {RULE_MAX_FACTS}개까지만 질문에 붙입니다.")

        if items and st.button("답 모두 비우고 다시 답변", disabled=limited):                                                         # 같은 질문을 처음 상태로
            queue_choices({}, "답을 모두 비우고 다시 답변")
        st.button("새 상담", type="primary", on_click=new_consultation, help="대화와 확인된 사실을 모두 비웁니다")


# ==============================================================
# 이번 상담에서 이어서 답한 횟수 (첫 답변 뒤의 답변 수)
# ==============================================================
def followups_used() -> int:
    answers: int = sum(turn["role"] == "assistant" and not turn.get("off_topic") for turn in st.session_state.get("turns") or [])  # 이번 상담의 답변 수
    return max(0, answers - 1)


# ==============================================================
# 같은 상담에 이어서 답할 사실 묶음을 맡기고 화면을 다시 실행 (pending_request 가 꺼낸다)
# ==============================================================
def queue_choices(choices: ChoiceAnswers, note: str, answers: list[dict[str, str]] | None = None) -> None:
    if choices and (picks := session_picks()):                                                              # 고른 10자리를 다음 답변에 넘김
        choices = choices | {"national_picks": picks}
    st.session_state["pending_choices"] = choices                                                                           # 다음 실행에서 꺼낼 답
    st.session_state["pending_answers"] = answers or []                                                                     # 말풍선에 보일 답 줄
    st.session_state["pending_note"] = note                                                                                 # 사용자 말풍선에 보일 글
    st.rerun()


# ==============================================================
# 새 상담: 대화·결과·맡긴 답·질문 칸을 비운다 (버튼 콜백이라 위젯 값도 바꿀 수 있다)
# ==============================================================
def new_consultation() -> None:
    for key in ("turns", "result", "pending_choices", "pending_note", "pending_answers", NATIONAL_PICKS):                   # 상담 상태와 고른 10자리를 비움
        st.session_state.pop(key, None)
    st.session_state["question_text"] = ""                                                                                  # 새 물품을 바로 쓸 수 있게 질문 칸을 비움


# ==============================================================
# 맨 아래 입력창의 제출 콜백: 쓴 말을 다음 실행에서 꺼내게 맡긴다 (콜백은 스크립트보다 먼저 실행됨)
# ==============================================================
def keep_typed() -> None:
    st.session_state["typed_said"] = st.session_state.get("followup_text") or ""                                            # 입력창이 비워지기 전에 따로 보관


# ==============================================================
# 맨 아래 입력창에 직접 쓴 문장("겉감은 폴리에스터예요")으로 같은 상담의 이어서 답하기 요청을 만든다
# 입력창은 render_followup_input 이 답변을 만든 뒤에 그리므로 여기서는 맡겨 둔 말만 꺼낸다. 반환: 요청 또는 None
# ==============================================================
def followup_request() -> QuestionRequest | None:
    text: str = st.session_state.pop("typed_said", "") or ""                                                                # 제출한 말 (한 번 꺼내면 지움, 중복 실행 방지)
    return said_request(text) if text else None                                                                             # 입력창 말을 사실·질문·모름으로 나눌 이어서 답하기 요청으로


# ==============================================================
# 맨 아래 입력창을 지금 결과에 맞춰 그린다. 답변을 만들기 전에 그리면 앞 결과를 보고 숨기거나 보여서 한 차례 늦다
# 결과가 없거나 실패한 화면, 질문 칸이 떠 있는 화면에서는 그리지 않는다
# ==============================================================
def render_followup_input() -> None:
    if not rule_navigation_enabled():                                                                                       # 규정 단계를 끄면 입력창을 그리지 않음
        return
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과

    if not result.get("question") or "error" in result:                                                                     # 이어 갈 상담이 없음
        return
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                              # 상한에 닿으면 입력창만 막아 둠
        st.chat_input(f"이어서 답하기는 한 상담에 {RULE_MAX_FOLLOWUPS}번까지예요. 사이드바의 새 상담을 눌러 주세요.", disabled=True)
        return
    if choice_form_open(result):                                                                                            # 질문 칸이 떠 있으면 쓰는 곳은 칸 맨 아래 자유 칸 하나로
        return
    st.chat_input("더 알려 줄 사실이나 궁금한 점을 쓰면 이어서 답합니다 (예: 겉감은 폴리에스터예요, 저장 기능도 있나요?)",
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
    previous: ChoiceAnswers = tidy_choices(result.get("choices"))                                                           # 앞의 답
    choices: ChoiceAnswers = {key: previous[key] for key in ("confirmed_chapters", "rejected_chapters", "facts", "fact_headings",
                                                             "fact_against", "six_picks",
                                                             "split_asked", "unknown_facts")
                              if key in previous} | ({"national_picks": session_picks()} if session_picks() else {}) | {"said": fact}                                                          # 사실로 붙일지는 Workflow 가 나눠 정함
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

    # ==============================================================
    # 진행 칸 초기화: st.status 칸과 그 안의 목록 자리, 시작 시각
    # ==============================================================
    def __init__(self, box) -> None:
        self.box, self.slot, self.steps, self.started = box, box.empty(), [], perf_counter()                                # 상태 칸·목록 자리·단계 목록·시작 시각

    # ==============================================================
    # 새 단계 시작: 앞 단계를 닫고 이름을 더한 뒤 제목에 지금까지 걸린 시간
    # ==============================================================
    def __call__(self, step: str) -> None:
        now: float = perf_counter()                                                                                         # 지금 시각
        self.close(now)                                                                                                     # 앞 단계를 끝난 것으로
        name: str = f"{step} (다시)" if any(row[0].removesuffix(" (다시)") == step for row in self.steps) else step             # 같은 단계를 다시 하면 (다시)
        self.steps.append([name, now, None, None])                                                                          # [이름, 시작, 걸린 초, 결과]
        self.draw(f"{PROGRESS_TITLE} · {now - self.started:.0f}초 지남")                                                       # 지금까지 걸린 시간을 제목에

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

