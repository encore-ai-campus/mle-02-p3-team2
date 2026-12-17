"""품목분류·관세 Multi-Agent GraphRAG 화면.

실행 위치: 프로젝트 루트
실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
"""

# ==============================================================
# 실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
# 실행 명령: uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
# ==============================================================

import logging                                                                                                                                 # Streamlit 실행 진입점의 터미널 로그 수준 설정

from trade_compliance_assistant.simple_project_graph.view.result_view import run_app                                                           # 입력 위젯과 결과 화면을 그리는 View
from trade_compliance_assistant.simple_project_graph.controller.trade_graph_controller import answer_trade_graph_question                      # GraphRAG 질문 실행 Controller

logging.basicConfig(level=logging.INFO)                                                                                                        # 모듈 실행 중 INFO 이상 로그를 터미널에 표시
# --------------------------------------------------------------
# View는 위젯 조작마다 다시 호출되며 지역 변수를 새로 만든다.
# 제목과 Controller 함수 자체를 넘긴다. 질문 실행은 View의 버튼 분기에서 시작한다.
# 검색 버튼은 검색 전용 결과를, 질문 버튼은 검증을 포함한 답변을 요청한다.
# region 재실행과 화면 상태
# 예시 selectbox는 선택 문자열을 반환한다. previous_example과 달라질 때만 question_text를 갱신한다.
# question_text는 text_area의 key이기도 하므로 직접 입력한 값이 재실행 뒤에도 유지된다.
# 버튼은 공백을 제거한 질문이 비어 있으면 비활성화하고 클릭한 재실행에서만 True를 반환한다.
# 그때 View가 질문과 search_only를 Controller에 전달한다. 이 진입점에는 추가 선택 옵션이 없다.
# session_state["result"]에 성공 결과와 질문·시간 또는 오류 이름과 안전 검사 실패 표시를 저장한다.
# 재실행에서 보관한 결과를 다시 표시한다. 검색 전용 결과에는 답변 영역을 표시하지 않는다.
# endregion
# --------------------------------------------------------------
run_app("품목분류·관세 지원 (Multi-Agent GraphRAG)", answer_trade_graph_question)                                                                      # 화면 제목과 요청 Controller를 View에 전달
