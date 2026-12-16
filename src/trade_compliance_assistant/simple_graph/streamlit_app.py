"""품목분류·관세 GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_graph/streamlit_app.py
"""

import logging

from trade_compliance_assistant.simple_graph.result_view import run_app
from trade_compliance_assistant.simple_graph.trade_graph_controller import (
    answer_trade_graph_question, supported_territories, warm_up)

logging.basicConfig(level=logging.INFO)
warm_up()                                        # Streamlit 은 재실행마다 이 파일을 다시 읽지만 준비는 프로세스에서 한 번이다
run_app("품목분류·관세 지원 (GraphRAG)", answer_trade_graph_question, supported_territories)
