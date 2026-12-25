"""품목분류·관세 Multi-Agent GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
"""


from uuid import uuid4                                                                                        # 상담 번호

import streamlit as st                                                                                                                       # 단계별 진행 칸(st.status)
from common.query_log_config import configure_terminal_logging

from trade_compliance_assistant.simple_project_graph import mlflow_trace
from trade_compliance_assistant.simple_project_graph.controller.trade_graph_controller import answer_trade_graph_question, warm_up  # Controller: 질문 한 건 실행 (Ctrl+클릭으로 이동)
from trade_compliance_assistant.simple_project_graph.view.candidate_tree_view import render_candidate_tree, render_tree_review
from trade_compliance_assistant.simple_project_graph.view.result_view import (PROGRESS_TITLE, StepBoard, render_question_form,
                                                                                save_error, save_result, show_saved_result,
                                                                                auto_answer_request, followup_request, pending_request,
                                                                                render_fact_sidebar, render_followup_input, select_answer_llm)                  # 입력 폼·결과 저장·결과 표시 함수

APP_LOGGERS = ("trade_compliance_assistant",)
configure_terminal_logging(APP_LOGGERS)                                                                                                      # 단계·조회 정보가 로거 기준에 따라 보이도록 기본 수준을 지정
warm_up()                                                                                                                                    # Streamlit 은 재실행마다 이 줄을 지나지만 준비는 프로세스에서 한 번만 시작
select_answer_llm()                                                                                                                          # 사이드바의 답변 LLM. 아래의 모든 LLM 호출이 이 선택을 따름

# ==============================================================
# 질문 입력 → Controller 호출 → 결과 저장·표시
# Streamlit 은 위젯을 조작할 때마다 이 파일을 처음부터 다시 실행한다.
# ==============================================================
request = render_question_form("한국 수입 품목분류·관세율 (Multi-Agent GraphRAG)")                                                                          # 화면을 그리고 버튼이 눌린 재실행에서만 질문 요청을 받음 (아니면 None)
facts_box = st.sidebar.container()                                                                                                           # 확인된 사실 자리만 먼저 잡음 (내용은 이번 답변을 만든 뒤에 그림)
typed = followup_request()                                                                                                                   # 맨 아래 입력창에 방금 제출한 사실이나 궁금한 점
auto = auto_answer_request()                                                                                                                 # 사이드바 자동 답 버튼을 누른 재실행에서만 이어서 답하기 요청 (연속형·실사용 대화 예시)
request = request or typed or auto or pending_request()                                                                                      # 결과 화면에서 고른 답·뺀 답으로 다시 질문한 경우

if "trade_session" not in st.session_state or (request is not None and request.choices is None):               # 새 질문이면 새 상담 번호
    st.session_state["trade_session"] = uuid4().hex
mlflow_trace.session_id.set(st.session_state["trade_session"])                                                 # 이어 묻기·가지 질문을 한 상담으로 묶음 (MLflow 를 켰을 때만 쓰임)

if request is not None:                                                                                                                      # 버튼이 눌린 재실행에서만 Controller 호출 (중복 호출 방지)

    previous: dict = st.session_state.get("result") or {}                                                                                    # 앞 결과 (같은 상담에서 이어서 답할 때만 그 검색 결과를 넘김)
    reuse = (previous.get("search_reuse") if request.choices is not None and previous.get("question") == request.question                    # 같은 물품인지는 Workflow 가 다시 확인하고, 바뀌었으면 처음부터 찾는다
             else None)
    board = StepBoard(st.status(PROGRESS_TITLE, expanded=True))                                                                              # 단계별 진행 칸 (끝나면 접혀서 남음)

    try:                                                                                                                                     # Controller 실패를 화면 전체 중단이 아닌 오류 표시로 바꿈
        result = answer_trade_graph_question(request.question, search_only=request.search_only, choices=request.choices,
                                       reuse=reuse, progress=board)                                                                          # 단계가 바뀔 때마다 진행 칸을 고침
        board.finish()
        save_result(request, result)                                                                                                         # 결과에 질문·실행 시간을 덧붙여 session_state 에 저장
    except Exception as error:                                                                                                               # 그래프·DB·모델 실행 예외
        board.finish(ok=False)
        save_error(error, request)                                                                                                           # 예외 종류만 session_state 에 저장

render_fact_sidebar(facts_box)                                                                                                               # 지금까지 확인된 사실·지우기·새 상담 (이번 결과 기준)
tree_screen: bool = render_candidate_tree()                                                                                                  # 트리 질문이 남으면 대화와 트리만 그림

if not tree_screen:
    show_saved_result()                                                                                                                      # 이번 또는 이전 결과
    tree_screen = render_tree_review()                                                                                                                             # 고른 번호를 검토한 결과
if not tree_screen:                                                                                                                          # 채팅 입력창이 있으면 화면이 아래에 붙어 트리 선택 때 튐
    render_followup_input()                                                                                                                      # 이번 결과에 질문 칸이 없으면 맨 아래 입력창
