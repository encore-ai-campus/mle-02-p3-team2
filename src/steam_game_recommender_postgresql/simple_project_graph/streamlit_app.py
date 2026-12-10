"""PostgreSQL Simple Project GraphRAG 화면 (검색 범위: 서비스 전체 게임)."""

# ==============================================================
# 실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
# 실행 명령: uv run streamlit run src/steam_game_recommender_postgresql/simple_project_graph/streamlit_app.py
# ==============================================================

import logging                                                                                                                           # 실행 오류 기록

import streamlit as st                                                                                                                   # 사용자 입력과 결과 화면

from steam_game_recommender_postgresql.simple_project_graph.advanced_search_service import TECHNIQUES                 # 고급 RAG 기법
from steam_game_recommender_postgresql.simple_project_graph.game_graph_controller import recommend_graph_games        # 질문 한 건 실행
from steam_game_recommender_postgresql.simple_project_graph.golden_dataset_repository import load_golden_questions    # 골든 질문
from steam_game_recommender_postgresql.simple_project_graph.result_view import render_result, run_and_measure         # 결과 표시


# ==============================================================
# 질문과 실행 버튼을 받아 검색 결과·답변·오류를 표시
# 위젯을 조작할 때마다 스크립트가 다시 실행되므로, 버튼을 누른 실행에서만 업무 함수를 부르고
# 결과는 session_state 에 보관한다 (API 중복 호출 방지).
# ==============================================================
def main() -> None:
    logging.basicConfig(level=logging.INFO)
    st.set_page_config(page_title="Steam PostgreSQL Simple Project Graph", layout="wide")
    st.title("Steam PostgreSQL Simple Project Graph 검색·답변")
    questions = load_golden_questions()                                                                                                  # 골든 문항 ID -> 질문
    if not questions:                                                                                                              # 골든 데이터셋은 저장소에 포함하지 않음
        st.caption("골든 데이터셋 파일이 없어 직접 입력만 사용할 수 있습니다.")
    selected = st.selectbox("질문 선택", ["직접 입력", *questions])

    if selected != st.session_state.get("previous_golden"):                                                                              # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = questions.get(selected, "")
        st.session_state["previous_golden"] = selected
    technique = st.selectbox("고급 RAG 기법", [None, *TECHNIQUES],
                             format_func=lambda name: TECHNIQUES.get(name, "사용 안 함 (기본 검색)"))                                            # 고르면 검색 방식만 바뀐다
    search_clicked = st.button("검색 실행")                                                                                                  # 답변 생성 없이 검색만
    st.text_area("질문", key="question_text", height=100)
    question = st.session_state.get("question_text", "").strip()
    answer_clicked = st.button("질문하기", disabled=not question)

    if (search_clicked and question) or answer_clicked:

        try:

            with st.spinner("실행 중입니다. 20~30초 걸릴 수 있습니다."):
                st.session_state["simple_project_graph_result"] = run_and_measure(
                    recommend_graph_games, question, search_only=search_clicked, search_scope="service", technique=technique)
        except Exception as error:
            logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)
            st.session_state["simple_project_graph_result"] = {"error": type(error).__name__,                                            # 접속 정보가 섞일 수 있는 메시지는 담지 않는다
                                                         "guard_unavailable": str(error) == "guard_unavailable"}

    if st.session_state.get("simple_project_graph_result"):
        render_result(st.session_state["simple_project_graph_result"])


if __name__ == "__main__":
    main()
