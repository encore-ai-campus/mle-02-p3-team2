"""품목분류·관세 Multi-Agent GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
"""


import os                                                                     # 로컬 LLM 설정 여부 확인
import sys                                                                    # 배포 환경의 import 경로
from importlib.util import find_spec                                          # RAGAS 설치 여부 확인
from pathlib import Path                                                      # src 폴더 위치
from uuid import uuid4                                                                                        # 상담 번호

import streamlit as st                                                                                                                       # 단계별 진행 칸(st.status)

SRC = str(Path(__file__).resolve().parents[3])                                # Streamlit Community Cloud 는 패키지를 설치하지 않으므로 src 를 직접 더함
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from common.query_log_config import configure_terminal_logging

from trade_compliance_assistant.simple_project_graph import mlflow_trace
from trade_compliance_assistant.simple_project_graph.view import result_view
from trade_compliance_assistant.simple_project_graph.controller.trade_graph_controller import answer_trade_graph_question, warm_up  # Controller: 질문 한 건 실행 (Ctrl+클릭으로 이동)
from trade_compliance_assistant.simple_project_graph.view.candidate_tree_view import render_candidate_tree, reopen_tree
from trade_compliance_assistant.simple_project_graph.view.evaluation_view import evaluation_open
from trade_compliance_assistant.simple_project_graph.view.result_view import (PROGRESS_TITLE, StepBoard, WorkCover, fill_details, render_question_form, reviewing_choice,
                                                                                save_error, save_result, show_saved_result, tree_open,
                                                                                auto_answer_request, followup_request, pending_request,
                                                                                render_fact_sidebar, render_followup_input, select_answer_llm)                  # 입력 폼·결과 저장·결과 표시 함수

APP_LOGGERS = ("trade_compliance_assistant",)
LOCAL_LLM_KEYS = ("HYEMI_API_KEY", "HYEMI_BASE_URL", "HYEMI_MODEL")

if find_spec("ragas") is None:                                                # 배포 의존성에는 RAGAS 가 없으므로 채점 버튼을 숨김
    result_view.render_ragas = lambda result: None

if evaluation_open():  # 왼쪽 메뉴에서 평가 결과를 고르면 상담 화면은 그리지 않음
    st.stop()
configure_terminal_logging(APP_LOGGERS)                                                                                                      # 단계·조회 정보가 로거 기준에 따라 보이도록 기본 수준을 지정
warm_up()                                                                                                                                    # Streamlit 은 재실행마다 이 줄을 지나지만 준비는 프로세스에서 한 번만 시작
if all(os.getenv(name) for name in LOCAL_LLM_KEYS):                          # 로컬 LLM 설정이 없는 배포 환경에서는 선택을 보이지 않음
    select_answer_llm()                                                                                                                          # 사이드바의 답변 LLM. 아래의 모든 LLM 호출이 이 선택을 따름

# ==============================================================
# 질문 입력 → Controller 호출 → 결과 저장·표시
# Streamlit 은 위젯을 조작할 때마다 이 파일을 처음부터 다시 실행한다.
# ==============================================================
request = render_question_form("한국 수입 품목분류·관세율 (Multi-Agent GraphRAG)")                                                                          # 화면을 그리고 버튼이 눌린 재실행에서만 질문 요청을 받음 (아니면 None)
facts_box = st.sidebar.container()                                                                                                           # 확인된 사실 자리만 먼저 잡음 (내용은 이번 답변을 만든 뒤에 그림)
progress_box = st.container(key="work_progress")                                # 진행 칸 자리를 늘 잡아 둠. 칸이 사라질 때 아래 화면의 자리가 밀려 트리가 겹쳐 보이지 않게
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
    board = StepBoard(progress_box.status(PROGRESS_TITLE, expanded=True), WorkCover(progress_box.empty(), "main", "질문을 살펴보고 있어요"),
                      reviewing_choice(request.choices))     # 단계별 진행 칸(끝나면 접혀서 남음)과 화면 전체 로딩 막

    try:                                                                                                                                     # Controller 실패를 화면 전체 중단이 아닌 오류 표시로 바꿈
        result = answer_trade_graph_question(request.question, search_only=request.search_only, choices=request.choices,
                                       reuse=reuse, progress=board)                                                                          # 단계가 바뀔 때마다 진행 칸을 고침
        board.finish()
        save_result(request, result)                                                                                                         # 결과에 질문·실행 시간을 덧붙여 session_state 에 저장
    except Exception as error:                                                                                                               # 그래프·DB·모델 실행 예외
        board.finish(ok=False)
        save_error(error, request)                                                                                                           # 예외 종류만 session_state 에 저장

render_fact_sidebar(facts_box)                                                                                                               # 지금까지 확인된 사실·지우기·새 상담 (이번 결과 기준)
details: list = []                                           # 상세 항목을 채울 카드
tree_screen: bool = render_candidate_tree()                                                                                                  # 트리 질문이 남으면 대화와 트리만 그림

if not tree_screen:
    show_saved_result(reopen_tree, details)                  # 이번 또는 이전 결과
    tree_screen = tree_open()                              # 결과 위쪽에서 다시 고르는 중
render_followup_input(choosing=tree_screen)  # 물품 정보와 질문을 받는 하나뿐인 입력창. 트리를 고를 때는 화면이 튀지 않게 글 끝에 이어 붙임
fill_details(details)  # 입력창까지 그린 뒤 분류 근거·관세율 등을 하나씩 조회
