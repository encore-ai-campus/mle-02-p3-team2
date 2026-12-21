"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

대화형 화면: 이번 상담의 질문·고른 답과 답변을 말풍선으로 쌓고, 최신 답변만 전체 결과를 그린다.
말풍선에는 핵심 결론·후보 요약·갈림 질문만 두고 나머지(검증·실행 경로·근거)는 "자세히 보기" 안에 둔다.
사이드바는 확인된 사실과 빼기·새 상담, 맨 아래 입력창은 이어서 답하기다 (TRADE_RULE_NAVIGATION=0 이면 둘 다 숨김).

보여 주지 않는 것: 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료, 검증을 통과하지 못한 답변의 문장.
"""

from dataclasses import dataclass                                                                                           # 화면 질문 요청 값을 담는 데이터 클래스
import hashlib                                                                                                              # 위젯 키에 붙일 결과 지문
import logging                                                                                                              # 화면 실행 예외를 종류만 남겨 진단
from time import perf_counter                                                                                               # 실행 버튼부터 결과가 돌아올 때까지 시간을 측정

import pandas as pd                                                                                                         # 행 dict 목록을 Streamlit이 표시할 DataFrame으로 변환
import streamlit as st                                                                                                      # 위젯·세션 상태·결과 표시 API

from ..service.trade_answer_service import readable_answer                                                                  # 근거 ID를 읽을 수 있는 표시용 인용으로 변환
from ..repository.trade_repository import date_text                                                                         # Oracle 기준일 문자열을 날짜 표시 형식으로 변환
from ..model.evidence_model import EvidenceDocument                                                                         # 근거 문서 자료형
from ..model.graph_model import GraphTrace                                                                                  # 그래프 탐색 결과 자료형
from ..model.search_model import HsCandidate                                                                                # 구성품별 HS 후보 자료형
from ..model.rule_model import ChoiceAnswers, RulePath                                                                      # 규정 단계 결과와 사용자 답
from ..service.trade_evidence_grade_service import ADVANCE_RULING, GRADE_LABELS                                             # 근거 등급 이름과 사전심사 안내
from ..service.trade_rule_navigation_service import chapter_checks, merged_choices, rule_navigation_enabled, tidy_choices, without_choices  # 사용자 답 잇기·빼기·류 확인 고르기
from ..model.trade_result_model import ScreenResult, TradeResult                                                            # Controller 결과와 화면 저장 결과 자료형
from ..config import DATA_SOURCE_NOTICE, DATA_SOURCE_TITLE, RULE_MAX_FACTS, RULE_MAX_FOLLOWUPS                              # 화면에 표시할 데이터 출처·이용 조건

EXAMPLE_QUESTIONS = [
    "립스틱은 어떤 HS 코드로 분류하나요?",
    "HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?",
    "HS 330499 화장품을 베트남에 수출할 때 관세율과 품목분류를 알려 주세요.",
    "세트로 함께 파는 물품은 어떤 통칙으로 분류하나요?",
    "플라스틱 용기와 유리 용기는 품목분류가 어떻게 다른가요?",
]                                                                                                                           # 업무 주제·검색·비교 화면을 확인할 수 있도록 입력 예시를 선택 목록에 제공
RUNNING_MESSAGE = "실행 중입니다. 첫 실행은 자료를 읽느라 더 걸립니다."
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류 (WITHHELD)", "BLOCKED": "차단 (BLOCKED)"}   # Controller의 종료 상태 코드를 사용자 문구로 변환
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


# ==============================================================
# 질문 입력창과 버튼을 그리고, 버튼이 눌린 재실행에서만 질문 요청을 반환
# Controller 는 이 함수에서 부르지 않는다. 반환된 요청을 받은 streamlit_app.py 가 직접 호출한다.
# 위젯을 조작할 때마다 스크립트가 다시 실행되므로 질문 문장과 이전 예시 선택은 session_state 에 둔다.
#   반환: 버튼이 눌린 재실행이면 QuestionRequest, 그 밖의 재실행이면 None
# ==============================================================
def render_question_form(title: str) -> QuestionRequest | None:
    st.set_page_config(page_title=title, layout="wide")                                                                     # 페이지 요소를 만들기 전에 제목과 넓은 레이아웃 설정
    st.title(title)                                                                                                         # 전달받은 프로젝트 이름을 화면 제목으로 표시
    st.caption("참고용 정보이며 법적 효력이 없습니다. 품목분류와 적용 세율을 확정하지 않습니다. 관세율은 한국 수입 관세율만 지원합니다.")                                                             # 결과의 참고 성격과 법적 판단 한계를 입력 단계에서 안내

    with st.expander(DATA_SOURCE_TITLE, expanded=False):                                                                    # 접힌 상태의 출처 안내 영역
        st.markdown(DATA_SOURCE_NOTICE)                                                                                     # 실제 사용 자료·이용 조건·지원 범위를 표시

    selected = st.selectbox("예시 질문", ["직접 입력", *EXAMPLE_QUESTIONS])                                                         # 직접 입력과 예시 목록을 구성할 때 *로 예시 리스트의 요소를 펼침

    if selected != st.session_state.get("previous_example"):                                                                # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected                                         # 직접 입력은 비우고 예시는 선택 문장을 채움
        st.session_state["previous_example"] = selected                                                                     # 다음 재실행에서 같은 선택을 다시 덮지 않게 기억
    st.text_area("질문", key="question_text", height=100)                                                                     # key와 같은 session_state 항목을 질문 입력과 공유
    question = st.session_state.get("question_text", "").strip()                                                            # 재실행에서 유지된 입력의 양끝 공백 제거
    search_clicked = st.button("검색만 실행", disabled=not question)                                                             # 빈 질문에서는 검색 요청을 보낼 수 없게 비활성화
    answer_clicked = st.button("질문하기", disabled=not question, type="primary")                                               # 질문하기 버튼은 검색과 답변 처리 전체를 요청

    if search_clicked or answer_clicked:                                                                                    # 질문하기·검색만 실행은 언제나 새 질문: 앞 결과에서 쌓인 답을 버림
        st.session_state.pop("pending_choices", None)
        st.session_state.pop("pending_note", None)

    if not (search_clicked or answer_clicked):                                                                              # 버튼을 누른 재실행에서만 요청을 만든다 (중복 호출 방지)
        return None                                                                                                         # 버튼이 안 눌렸으면 Controller 호출 없이 저장된 결과만 표시하게 한다
    return QuestionRequest(question=question, search_only=search_clicked, started=perf_counter())                           # 검색 전용 여부는 눌린 버튼으로 결정


# ==============================================================
# Controller 가 돌려준 결과에 질문과 실행 시간을 덧붙여 session_state 에 저장
# ==============================================================
def save_result(request: QuestionRequest, result: TradeResult) -> None:
    seconds: float = perf_counter() - request.started                                                                       # 버튼 클릭부터 결과 수신까지의 경과 시간(초)
    saved: ScreenResult = result | {"question": request.question, "seconds": seconds}                                       # 화면에 필요한 값을 덧붙인 복사본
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
# 이번 상담의 대화를 말풍선으로 그린다. 마지막 답변만 전체 결과(갈림 질문·후보·근거)를, 지난 답변은 본문만 보인다
# ==============================================================
def show_saved_result() -> None:
    result: ScreenResult | None = st.session_state.get("result")                                                            # 최근 결과
    turns: list[dict[str, str]] = list(st.session_state.get("turns") or [])                                                 # 이번 상담의 말풍선

    if result and not turns:                                                                                                # 대화 기록 없이 결과만 있는 경우(이전 방식으로 저장된 결과)
        turns = [{"role": "user", "text": result.get("question", "")}, {"role": "assistant", "text": ""}]

    for index, turn in enumerate(turns):                                                                                    # 위에서 아래로
        with st.chat_message(turn["role"]):
            if turn["role"] == "user":                                                                                      # 사용자 말은 Markdown 해석 없이
                st.text(turn["text"])
            elif index == len(turns) - 1 and result:                                                                        # 최신 답변은 전체 결과
                render_result(result)
            else:
                render_previous_answer(turn)


# ==============================================================
# 저장된 실행 dict를 대화 말풍선 안에 표시: 핵심 결론 → 후보 요약 → 갈림 질문 → (자세히 보기) 나머지
# 정상 응답은 따로 알리지 않는다. 차단 또는 범위 밖이면 후보·근거를 그리기 전에 반환한다.
# ==============================================================
def render_result(result: ScreenResult) -> None:

    if "error" in result:                                                                                                   # 예외 결과에는 정상 상태·근거 키가 없어 오류 안내만
        st.error(f"시스템 오류 (ERROR): {result['error']}")                                                                      # 화면에 저장된 예외 종류 코드만 표시
        st.write("안전성 검사를 실행하지 못해 답변하지 않았습니다." if result.get("guard_unavailable")
                 else "검색 또는 답변 실행에 실패했습니다. 터미널 로그를 확인하세요.")
        return                                                                                                              # 오류 결과에는 정상 답변 렌더링을 이어가지 않음
    status = result["status"]                                                                                               # Controller가 결정한 답변·검색·보류 상태
    reason = result.get("blocked_reason") or result.get("withheld_reason")                                                  # 차단 사유가 없으면 보류 사유를 화면 설명에 사용
    label = STATUS_LABELS[status] + (f" · 사유: {REASON_LABELS.get(reason, reason)}" if reason else "")                       # 등록된 사유는 한글화하고 새 사유 코드는 그대로

    if status != "ANSWERED":                                                                                                # 정상 응답은 따로 알리지 않고 검색 전용·보류·차단만 알림
        {"SEARCH_ONLY": st.info, "WITHHELD": st.warning, "BLOCKED": st.error}[status](label)
    remainder: str = ""                                                                                                     # 자세히 보기에 넣을 답변 나머지

    if status != "SEARCH_ONLY":                                                                                             # 검색 전용 결과에는 답변이 없음
        readable = readable_answer(result["answer"], result.get("documents", [])).replace("~", "\\~")                       # 날짜 범위의 ~ 가 취소선이 되지 않게
        conclusion, _, remainder = readable.partition("\n\n")                                                               # 첫 빈 줄에서 핵심 결론과 나머지 본문으로 분리

        if conclusion and not conclusion.lstrip().startswith(("#", "|", "-")):                                              # 일반 문장인 첫 단락만 강조 카드로
            st.info(conclusion, title="핵심 결론")
        else:
            st.markdown(conclusion)                                                                                         # 제목·표·목록으로 시작하면 첫 덩어리만 그대로

    if status == "BLOCKED" or reason == "out_of_scope":                                                                     # 사용 제한 상태는 후보·근거·갈림 질문을 그리지 않음
        st.caption(f"실행 시간 {result['seconds']:.1f}초")
        return
    render_candidate_summary(result)                                                                                        # 후보 번호·근거 등급 짧은 표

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
        render_rates(result)                                                                                                # Oracle에서 정형 조회한 관세율 행 표시
        render_graph(result.get("graph"))                                                                                   # Neo4j 관계 표시와 Oracle에서 실제 읽은 증거를 함께 확인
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
        table([{"구성품": item["component"], "HS 번호": dotted(item["hs6"]), "품목명": item["name"],
                **({"근거 등급": f"{item['grade']} {GRADE_LABELS[item['grade']]}"} if item.get("grade") else {})}
               for item in candidates])

    if result.get("rule_path"):                                                                                             # 규정 단계를 쓴 실행
        badge: str = result.get("badge") or "보류"                                                                            # 답변 전체 근거 등급
        st.caption(f"근거 등급 {badge} ({GRADE_LABELS[badge]}) · {ADVANCE_RULING}")

# ==============================================================
# HS 코드 문자열을 앞 네 자리와 나머지로 나눠 읽기 쉬운 표기로 반환
# ==============================================================
def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:]}"                                                                                           # 6자리 숫자 문자열에 네 자리 뒤 점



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
                **({"근거 등급": f"{item['grade']} {GRADE_LABELS[item['grade']]}", "등급 이유": item.get("grade_reason", "")}
                   if item.get("grade") else {})} for item in result["hs_candidates"]])

    if result.get("code_names"):
        st.subheader("번호의 품목명")                                                                                             # 번호만 나온 답변을 읽을 수 있도록 이름 표 영역 생성
        table([{"HS": f"{code[:4]}.{code[4:]}", "품목명": name} for code, name in result["code_names"].items()])               # 문자열 코드의 자릿수 구분을 복원해 행 목록 생성


# 그래프 탐색에서 따라간 경로. 재변경 후보는 확정 이력이 아니라고 표시한다

# ==============================================================
# 그래프 탐색 상태와 탐색별 경로를 화면에 표시
# 실패·정책 제한은 경고, 실행됐지만 경로가 없으면 별도 안내를 표시한다.
# 경로의 원천 연결 성격과 Oracle 근거 확보 여부를 열로 구분한다.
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
# Oracle 관세율 문서의 중첩 행을 기준일과 함께 한 표로 펼침
# 국가 세번·종류·원문·해석 값을 화면에 각각 전달한다.
# ==============================================================
def render_rates(result: ScreenResult) -> None:
    rows: list[dict[str, object]] = []                                                                                      # 문서별 세율 행을 한 행 단위 테이블 데이터로 펼쳐 모음
    for doc in result.get("documents", []):                                                                                 # 근거 문서를 순서대로 확인
        if doc["kind"] != "tariff":                                                                                         # 검색 사례가 아닌 정형 관세 문서만 표에 사용
            continue                                                                                                        # 다음 문서로 이동
        for rate in doc["rates"]:                                                                                           # 문서에 포함된 개별 세율 행을 표 행으로 변환
            rows.append({"수입국": doc["territory_name"], "HS": doc["hs6"], "국가 세번": rate["national_code"],                    # 한 세율 행이 표의 한 행이 됨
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
            st.text(doc["text"])                                                                                            # Markdown 실행 없이 Oracle·검색 본문을 그대로 표시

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
    st.markdown(f"**근거 등급: {badge} ({GRADE_LABELS[badge]})** · {ADVANCE_RULING}")                                           # 배지와 사전심사 안내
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
# 류 해당 여부와 갈림 질문 예·아니요를 고르는 폼. 제출하면 답을 모아 다시 실행을 요청
# 위젯 키에는 이번 결과(질문·류·갈림 질문·반영한 답)의 지문을 붙인다. 다시 실행해 질문 내용이 바뀌면
# 키도 바뀌어 앞 결과에서 고른 값이 새 질문에 옮겨 붙지 않는다. 고른 답이 없거나 앞과 같으면 다시 실행하지 않는다.
# ==============================================================
def render_choice_form(result: ScreenResult, path: RulePath) -> None:
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                              # 이어서 답하기 상한: 갈림 질문 대신 사전심사 안내와 새 상담
        st.info(f"이 상담에서 이어서 답하기를 {RULE_MAX_FOLLOWUPS}번 했어요. 여기까지 확인한 사실로도 후보가 갈리면 관세청 품목분류 사전심사를 권해요.")
        st.button("새 상담 시작", key=f"limit_new_{detail_key(result)}", on_click=new_consultation)
        return

    if not (chapter_checks(path) or path["questions"]):                                                                     # 물을 것이 없으면 칸을 숨기고 입력창 안내만
        st.caption("더 알려 줄 사실이나 궁금한 점은 맨 아래 입력창에 써 주세요.")
        return
    previous: ChoiceAnswers = result.get("choices") or {}                                                                   # 앞에서 이미 넘긴 답(이어서 쌓는다)
    run: str = result_key(result, path)                                                                                     # 이번 결과의 지문(위젯 키 구분용)

    with st.form(f"rule_choices_{run}"):
        st.markdown("**더 좁히려면 답해 주세요.** 고른 답은 사실로 붙여 이어서 답합니다. 모르면 그대로 두세요.")                                               # 폼 안내
        picked: dict[str, str] = {}                                                                                         # {류: 예/아니요}

        for row in chapter_checks(path):                                                                                    # 사실 질문이 이미 가르는 류·제외된 류·맞다고 고른 류는 묻지 않음
            picked[row["chapter"]] = st.radio(f"이 물품이 제{int(row['chapter'])}류 「{row['name']}」에 해당하나요?", ["모름", "예", "아니요"],
                                              horizontal=True, key=f"chapter_{row['chapter']}_{run}")                       # 기본은 모름
        answers: dict[str, str] = {}                                                                                        # {질문 ID: 예/아니요/기타}
        others: dict[str, str] = {}                                                                                         # {질문 ID: 기타 입력}

        for row in path["questions"]:                                                                                       # 갈림 질문마다 한 줄
            answers[row["id"]] = st.radio(row["question"], ["모름", "예", "아니요", "기타"], horizontal=True,
                                          key=f"question_{fingerprint(row['question'])}_{run}")
            others[row["id"]] = st.text_input("기타 답", key=f"other_{fingerprint(row['question'])}_{run}", label_visibility="collapsed",
                                              placeholder="기타를 골랐다면 직접 써 주세요 (예: 겉감만 편물, 면 45%)")                           # 질문 문장마다 다른 키
        submitted = st.form_submit_button("고른 답으로 이어서 답변", type="primary")                                                  # 제출 버튼

    if not submitted:                                                                                                       # 제출하지 않은 재실행
        return
    answers = {key: "기타" if others[key].strip() else value for key, value in answers.items()}                               # 입력칸에 쓰면 기타로 봄
    choices: ChoiceAnswers = merged_choices(previous, picked, path["questions"], answers, others)                           # 앞 답에 잇되 같은 질문·류는 이번 답으로 바꿈

    if not choices.get("said") and same_choices(choices, tidy_choices(previous)):                                           # 모두 모름이거나 앞과 같은 답이면 다시 실행할 이유가 없음
        st.info("새로 고른 답이 없어 다시 질문하지 않았습니다.")
        return
    said: list[str] = ([f"제{int(code)}류 {value}" for code, value in picked.items() if value != "모름"]
                       + [row["yes_fact"] if answers[row["id"]] == "예" else row["no_fact"] if answers[row["id"]] == "아니요"
                          else f"{row['question']} → {others[row['id']].strip()}"
                          for row in path["questions"] if answers[row["id"]] != "모름" and (answers[row["id"]] != "기타" or others[row["id"]].strip())])  # 이번에 고른 답
    queue_choices(choices, "고른 답: " + " · ".join(said))                                                                     # 사용자 말풍선에 고른 답을 남기고 다시 실행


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
    note: str = st.session_state.pop("pending_note", "") or ""                                                              # 사용자 말풍선 글                                        # 한 번 꺼내면 지움(중복 실행 방지)
    question: str = (st.session_state.get("result") or {}).get("question", "")                                              # 앞 결과의 질문 문장

    if choices is None or not question:                                                                                     # 꺼낼 답이 없거나 질문이 없으면 실행하지 않음 (빈 답 {} 은 처음부터 다시)
        return None
    return QuestionRequest(question=question, search_only=False, started=perf_counter(), choices=choices,
                           note=note or "고른 답으로 이어서 답변")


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
    turns.append({"role": "user", "text": request.note or request.question})                                                # 사용자 말풍선: 질문, 고른 답, 직접 쓴 사실
    number: int = sum(turn["role"] == "assistant" for turn in turns) + 1                                                    # 몇 번째 답변인지
    turns.append({"role": "assistant", "text": turn_summary(result), "line": turn_line(result, number)})                    # 이전 답변으로 접힐 때 보일 글
    st.session_state["turns"] = turns[-CHAT_TURNS:]


# ==============================================================
# 지난 답변 말풍선에 남길 글: 출처 이름으로 바꾼 답변 본문 (실패·검색 전용은 상태 문구)
# ==============================================================
def turn_summary(result: ScreenResult) -> str:
    if "error" in result:                                                                                                   # 실행 실패
        return f"실행에 실패했습니다: {result['error']}"
    answer: str = result.get("answer") or ""                                                                                # 검색 전용은 답변이 없음
    return readable_answer(answer, result.get("documents") or []) if answer else STATUS_LABELS[result["status"]]


# ==============================================================
# 지난 답변의 한 줄 요약 (새 모델 호출 없이 후보·등급으로): "1차: 6109.10 후보 외 2개, 근거 등급 B"
# 후보가 없으면 상태 문구나 답변 첫 문장 앞부분
# ==============================================================
def turn_line(result: ScreenResult, number: int) -> str:
    if "error" in result:                                                                                                   # 실행 실패
        return f"{number}차: 실행 실패"
    candidates: list[HsCandidate] = result.get("hs_candidates") or []                                                       # 선정된 후보
    badge: str = f", 근거 등급 {result['badge']}" if result.get("rule_path") and result.get("badge") else ""                    # 규정 단계를 쓴 실행만

    if candidates:
        more: str = f" 외 {len(candidates) - 1}개" if len(candidates) > 1 else ""
        return f"{number}차: {dotted(candidates[0]['hs6'])} 후보{more}{badge}"
    first: str = turn_summary(result).split("\n", 1)[0]                                                                     # 답변 첫 줄
    return f"{number}차: {first[:60]}{'…' if len(first) > 60 else ''}{badge}"


# ==============================================================
# 지난 답변: 한 줄 요약만 보이고 답변 전체는 접는다
# ==============================================================
def render_previous_answer(turn: dict[str, str]) -> None:
    st.markdown(turn.get("line") or "이전 답변")

    if turn.get("text", "").strip():                                                                                        # 답변 전체는 접힌 칸에
        with st.expander("이 답변 전체 보기"):
            st.markdown(turn["text"].replace("~", "\\~"))


# ==============================================================
# 사이드바: 지금까지 확인된 사실(고른 답·직접 쓴 사실·류 답)과 항목별 지우기, 새 상담
# 항목을 지우면 그 답을 뺀 사실로 같은 질문을 다시 답한다
# ==============================================================
def render_fact_sidebar() -> None:
    if not rule_navigation_enabled():                                                                                       # 규정 단계를 끄면 이어서 답하기가 없으므로 사이드바도 없음
        return
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과
    choices: ChoiceAnswers = tidy_choices(result.get("choices"))                                                            # 지금 반영된 답
    items: list[tuple[str, str, str]] = ([("fact", fact, fact) for fact in choices["facts"]]
                                         + [("confirmed", code, f"제{int(code)}류에 해당함") for code in choices["confirmed_chapters"]]
                                         + [("rejected", code, f"제{int(code)}류는 아님") for code in choices["rejected_chapters"]])

    limited: bool = followups_used() >= RULE_MAX_FOLLOWUPS                                                                  # 이어서 답하기 상한에 닿았는지

    with st.sidebar:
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
    answers: int = sum(turn["role"] == "assistant" for turn in st.session_state.get("turns") or [])                         # 이번 상담의 답변 수
    return max(0, answers - 1)


# ==============================================================
# 같은 상담에 이어서 답할 사실 묶음을 맡기고 화면을 다시 실행 (pending_request 가 꺼낸다)
# ==============================================================
def queue_choices(choices: ChoiceAnswers, note: str) -> None:
    st.session_state["pending_choices"] = choices                                                                           # 다음 실행에서 꺼낼 답
    st.session_state["pending_note"] = note                                                                                 # 사용자 말풍선에 보일 글
    st.rerun()


# ==============================================================
# 새 상담: 대화·결과·맡긴 답·질문 칸을 비운다 (버튼 콜백이라 위젯 값도 바꿀 수 있다)
# ==============================================================
def new_consultation() -> None:
    for key in ("turns", "result", "pending_choices", "pending_note"):
        st.session_state.pop(key, None)
    st.session_state["question_text"] = ""                                                                                  # 새 물품을 바로 쓸 수 있게 질문 칸을 비움


# ==============================================================
# 맨 아래 입력창: 같은 상담에서 직접 쓴 문장("겉감은 폴리에스터예요")을 사실로 붙여 이어서 답한다
# 결과가 없거나 실패한 화면에서는 입력창을 그리지 않는다
# ==============================================================
def followup_request() -> QuestionRequest | None:
    if not rule_navigation_enabled():                                                                                       # 규정 단계를 끄면 입력창을 그리지 않음
        return None
    result: ScreenResult = st.session_state.get("result") or {}                                                             # 최근 결과

    if not result.get("question") or "error" in result:                                                                     # 이어 갈 상담이 없음
        return None
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                              # 상한에 닿으면 입력창만 막아 둠
        st.chat_input(f"이어서 답하기는 한 상담에 {RULE_MAX_FOLLOWUPS}번까지예요. 사이드바의 새 상담을 눌러 주세요.", disabled=True)
        return None
    text: str | None = st.chat_input("더 알려 줄 사실이나 궁금한 점을 쓰면 이어서 답합니다 (예: 겉감은 폴리에스터예요, 저장 기능도 있나요?)")
    fact: str = " ".join((text or "").split())[:TYPED_FACT_CHARS]                                                           # 공백 정리·길이 제한

    if not fact:                                                                                                            # 입력하지 않은 재실행
        return None
    previous: ChoiceAnswers = tidy_choices(result.get("choices"))                                                           # 앞의 답
    choices: ChoiceAnswers = {key: previous[key] for key in ("confirmed_chapters", "rejected_chapters", "facts")} | {"said": fact}  # 사실로 붙일지는 Workflow 가 나눠 정함
    st.session_state.pop("pending_choices", None)                                                                           # 같은 실행에 맡긴 답이 있으면 입력을 우선
    st.session_state.pop("pending_note", None)
    return QuestionRequest(question=result["question"], search_only=False, started=perf_counter(), choices=choices, note=fact)
