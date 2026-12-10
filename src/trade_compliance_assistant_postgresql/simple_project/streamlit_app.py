"""무역 업무 RAG 실전판 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant_postgresql/simple_project/streamlit_app.py
"""

import logging

from trade_compliance_assistant_postgresql.simple_project.advanced_search_service import TECHNIQUES
from trade_compliance_assistant_postgresql.simple_project.result_view import run_app
from trade_compliance_assistant_postgresql.simple_project.trade_controller import answer_trade_question

logging.basicConfig(level=logging.INFO)
run_app("무역 업무 지원 (RAG 실전판)", answer_trade_question,
        {"technique": ("고급 RAG 기법", {None: "사용 안 함 (기본 검색)", **TECHNIQUES})})
