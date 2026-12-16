"""품목분류·관세 Multi-Agent RAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project/streamlit_app.py
"""

import logging

from trade_compliance_assistant.simple_project.result_view import run_app
from trade_compliance_assistant.simple_project.trade_controller import answer_trade_question

logging.basicConfig(level=logging.INFO)
run_app("품목분류·관세 지원 (Multi-Agent RAG)", answer_trade_question)
