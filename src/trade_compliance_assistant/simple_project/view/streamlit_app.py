"""품목분류·관세 Multi-Agent RAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project/view/streamlit_app.py
"""

import logging                                                                                                               # Streamlit 프로세스의 Agent·검색 진단 로그 활성화

from trade_compliance_assistant.simple_project.view.result_view import run_app                                               # 위젯 및 세션 상태를 구성하는 화면 함수
from trade_compliance_assistant.simple_project.controller.trade_controller import answer_trade_question                      # 버튼 실행 시 넘길 단일 질문 처리 함수

logging.basicConfig(level=logging.INFO)                                                                                      # 단계·조회 정보가 로거 기준에 따라 보이도록 기본 수준을 지정
run_app("품목분류·관세 지원 (Multi-Agent RAG)", answer_trade_question)                                                               # Streamlit 재실행마다 화면을 구성하고 버튼 이벤트의 실행 여부는 run_app에서 판단
