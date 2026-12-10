"""무역 업무 RAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant_postgresql/simple/streamlit_app.py
"""

import logging

from trade_compliance_assistant_postgresql.simple.result_view import run_app
from trade_compliance_assistant_postgresql.simple.trade_controller import answer_trade_question

logging.basicConfig(level=logging.INFO)
run_app("무역 업무 지원 (RAG)", answer_trade_question)
