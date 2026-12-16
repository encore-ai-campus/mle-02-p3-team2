"""품목분류·관세 Multi-Agent GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project_graph/streamlit_app.py
"""

import logging

from trade_compliance_assistant.simple_project_graph.result_view import run_app
from trade_compliance_assistant.simple_project_graph.trade_graph_controller import answer_trade_graph_question

logging.basicConfig(level=logging.INFO)
run_app("품목분류·관세 지원 (Multi-Agent GraphRAG)", answer_trade_graph_question)
