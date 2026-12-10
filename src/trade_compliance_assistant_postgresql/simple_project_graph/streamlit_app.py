"""무역 업무 GraphRAG 실전판 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant_postgresql/simple_project_graph/streamlit_app.py
"""

import logging

from trade_compliance_assistant_postgresql.simple_project_graph.advanced_search_service import TECHNIQUES
from trade_compliance_assistant_postgresql.simple_project_graph.result_view import run_app
from trade_compliance_assistant_postgresql.simple_project_graph.trade_graph_controller import answer_trade_graph_question

logging.basicConfig(level=logging.INFO)
run_app("무역 업무 지원 (GraphRAG 실전판)", answer_trade_graph_question,
        {"technique": ("고급 RAG 기법", {None: "사용 안 함 (기본 검색)", **TECHNIQUES})})
