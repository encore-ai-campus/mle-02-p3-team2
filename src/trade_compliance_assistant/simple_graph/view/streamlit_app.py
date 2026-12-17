"""품목분류·관세 GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
"""

# ==============================================================
# 실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
# 실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
# ==============================================================
import logging                                                                                              # 화면 진입점에서 기본 로그 수준 설정

from trade_compliance_assistant.simple_graph.view.result_view import run_app                                # 사용자 입력 위젯과 그래프·근거 결과를 렌더링
from trade_compliance_assistant.simple_graph.controller.trade_graph_controller import (
    answer_trade_graph_question, supported_territories, warm_up)                                            # 질문 실행·지원 범위 조회·초기 Oracle 검색 준비를 View에 전달

logging.basicConfig(level=logging.INFO)                                                                     # 단계·조회 정보가 로거 기준에 따라 보이도록 기본 수준을 지정
warm_up()                                                                                                   # Streamlit 은 재실행마다 이 파일을 다시 읽지만 준비는 프로세스에서 한 번이다

# --------------------------------------------------------------
# Streamlit은 위젯을 조작할 때 이 파일을 다시 실행하며 질문과 이전 결과는 session_state에 유지한다.
# 화면은 지원 관세 영역을 표시하는 콜백과, 버튼 클릭 때 질문을 실행하는 콜백을 별도로 사용한다.
# 버튼 종류에 따라 search_only가 달라지며 그래프 탐색 여부는 Planner와 Supervisor가 결정한다.
# --------------------------------------------------------------
run_app("품목분류·관세 지원 (GraphRAG)", answer_trade_graph_question, supported_territories)                        # 요청 함수와 지원 영역 조회 함수를 인자로 넘김. 질문 실행은 View 버튼에서 제어
