"""품목분류·관세 RAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
"""

# ==============================================================
# 실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
# 실행 명령: uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
# ==============================================================
import logging                                                                                                                               # 화면 진입점에서 기본 로그 수준 설정

from trade_compliance_assistant.simple.view.result_view import run_app                                                                       # 위젯 구성·상태 보존·결과 렌더링 진입점
from trade_compliance_assistant.simple.controller.trade_controller import (answer_trade_question, supported_territories,
                                                                          warm_up)                                                           # 질문 실행, 지원 영역 조회와 프로세스 자원 준비

logging.basicConfig(level=logging.INFO)                                                                                                      # 단계·조회 정보가 로거 기준에 따라 보이도록 기본 수준을 지정
warm_up()                                                                                                                                    # Streamlit 은 재실행마다 이 파일을 다시 읽지만 준비는 프로세스에서 한 번이다

# --------------------------------------------------------------
# Streamlit은 위젯 조작 때마다 이 스크립트를 다시 실행한다.
# View는 최신 지원 영역을 조회하고 사용자가 입력한 질문과 이전 결과를 session_state에 보존한다.
# 유료 호출이 가능한 질문 실행 함수는 질문하기 또는 검색만 실행 버튼이 눌린 회차에 View에서 호출한다.
# --------------------------------------------------------------
run_app("품목분류·관세 지원 (Oracle RAG)", answer_trade_question, supported_territories)                                                             # 질문 실행 함수와 지원 영역 조회 함수를 호출 가능한 객체로 전달
