"""품목분류·관세 GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
"""

# ==============================================================
# 실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
# 실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
# ==============================================================
import logging                                                                                                                               # 화면 진입점에서 기본 로그 수준 설정

import streamlit as st                                                                                                                       # 질문 실행 중 단계 표시(status)
from common.query_log_config import configure_terminal_logging

from trade_compliance_assistant.simple_graph.controller.trade_graph_controller import (                                   # Controller: 질문 실행·지원 영역 조회·자원 준비 (Ctrl+클릭으로 이동)
    answer_trade_graph_question,
    supported_territories,
    warm_up,
)
from trade_compliance_assistant.simple_graph.view.result_view import (                                                    # 입력 폼·결과 저장·결과 표시 함수
    followup_request,
    pending_request,
    render_fact_sidebar,
    render_question_form,
    save_error,
    save_result,
    show_saved_result,
)

APP_LOGGERS = ("trade_compliance_assistant",)
configure_terminal_logging(APP_LOGGERS)                                                                                                      # 단계·조회 정보가 로거 기준에 따라 보이도록 기본 수준을 지정
warm_up()                                                                                                                                    # Streamlit 은 재실행마다 이 파일을 다시 읽지만 준비는 프로세스에서 한 번이다

# ==============================================================
# 지원 영역 조회 → 질문 입력 → Controller 호출 → 결과 저장·표시
# Streamlit 은 위젯을 조작할 때마다 이 파일을 처음부터 다시 실행한다.
# ==============================================================
try:                                                                                                                                         # 지원 범위 조회 실패가 화면 전체를 중단하지 않도록 처리
    territories = supported_territories()                                                                                                    # Controller 호출: 지금 관세율을 지원하는 관세 영역 코드 집합
except Exception as error:                                                                                                                   # Oracle 접속·정책 조회 실패
    logging.getLogger(__name__).warning("지원 범위 확인 실패: %s", type(error).__name__)                                                             # 환경·접속 정보가 섞일 수 있는 예외 메시지는 남기지 않음
    territories = None                                                                                                                       # None 이면 화면이 경고를 표시하고 모든 예시를 미지원으로 표시

request = render_question_form("품목분류·관세 지원 (GraphRAG)", territories)                                                                         # 화면을 그리고 버튼이 눌린 재실행에서만 질문 요청을 받음 (아니면 None)
render_fact_sidebar()                                                                                                                        # 지금까지 확인된 사실·지우기·새 상담
typed = followup_request()                                                                                                                   # 맨 아래 입력창에 직접 쓴 사실
request = request or typed or pending_request()                                                                                              # 결과 화면에서 고른 답으로 다시 질문한 경우

if request is not None:                                                                                                                      # 버튼이 눌린 재실행에서만 Controller 호출 (중복 호출 방지)

    try:                                                                                                                                     # Controller 실패를 화면 전체 중단이 아닌 오류 결과로 변환

        with st.status("실행 중입니다") as status:                                                                                                 # 실행 단계를 화면 상태 표시로 감싸 완료 시 닫음
            result = answer_trade_graph_question(request.question, search_only=request.search_only, choices=request.choices,                 # Controller 호출: 질문·검색 전용 여부 -> 결과 dict
                         progress=lambda step: status.update(label=step))                                                                    # 콜백: Controller 가 단계를 시작할 때 부르며 status 제목을 단계 이름으로 바꿈
            save_result(request, result)                                                                                                     # 결과에 질문·실행 시간을 덧붙여 session_state 에 저장
            status.update(label="실행 완료", state="complete")                                                                                   # 상태 컨테이너에 완료 결과 표시
    except Exception as error:                                                                                                               # 그래프·DB·모델 실행 예외
        save_error(error, request)                                                                                                           # 예외 종류만 session_state 에 저장

show_saved_result()                                                                                                                          # 이번 또는 이전 재실행의 결과를 화면에 표시
