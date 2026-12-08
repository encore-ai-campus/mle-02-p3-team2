"""Simple Graph 단일 질문 게임 추천 RAG(Neo4j Cypher) 학습 화면입니다."""

# ==============================================================
# 실행 위치: 프로젝트 루트 (pyproject.toml이 있는 폴더)
# 실행 명령: uv run streamlit run src/steam_game_recommender_postgresql/simple_graph/streamlit_app.py
# ==============================================================

import logging                                                                                                                 # 업무 로그 터미널 출력

import pandas as pd                                                                                                            # 검색 순위 표 (rows 목록 -> DataFrame 변환)
import streamlit as st                                                                                                         # 화면 구성 (st.* 호출 순서대로 위에서 아래로 화면에 그려짐)

from common.query_log_config import QUERY_LOG_FORMAT, load_project_environment                              # 로그 형식과 .env 로딩
from steam_game_recommender_postgresql.simple_graph.game_graph_controller import recommend_graph_games      # 질문 한 건 GraphRAG 실행
from steam_game_recommender_postgresql.simple_graph.golden_dataset_repository import load_golden_questions  # 실습용 골든 질문 {문항 ID: 질문} 읽기


# ==============================================================
# 질문을 입력받아 버튼을 누를 때만 RAG를 실행하고 결과를 표시
# 입력: 사용자 질문 / 반환: 없음
# 화면 흐름: 골든 질문 선택 -> 질문 입력 -> 버튼 실행 -> 답변·근거 표시
# region Streamlit 재실행 방식과 상태 보관
# Streamlit은 입력 변경·버튼 클릭 같은 화면 조작이 있을 때마다 이 함수를 처음부터 끝까지 다시 실행한다.
# 지역 변수는 재실행마다 새로 만들어지므로 유지해야 하는 값은 st.session_state(브라우저 세션별 dict)에 저장한다.
# st.button 은 클릭된 바로 그 재실행에서만 True 를 돌려주고, 다음 재실행에서는 다시 False 가 된다.
# 이 화면은 DB·Cypher·검색 로직을 직접 다루지 않고 recommend_graph_games() 한 번만 호출한다.
# endregion
# ==============================================================
def main() -> None:
    """질문과 실행 버튼에서만 Simple Graph RAG를 호출합니다."""
    load_project_environment()                                                                                                 # 저장소 .env (이미 있는 환경변수는 유지)
    logging.basicConfig(level=logging.INFO, format=QUERY_LOG_FORMAT)                                                           # 재실행 시 handler가 있으면 다시 붙지 않음
    st.set_page_config(page_title="Simple Graph RAG 실습", layout="wide")                                                        # 탭 제목과 넓은 레이아웃 (다른 st.* 보다 먼저 호출해야 함)
    st.title("Simple Graph RAG 검색·답변 실습")                                                                                      # 화면 제목

    questions = load_golden_questions()                                                                                        # {"SG001": "질문", ...} 문항 ID -> 질문 문장 (지역, 매 재실행마다 파일에서 읽음)
    with st.expander("골든 문항 및 검색 실습", expanded=False):                                                                         # 접힌 영역 (with 안의 위젯이 이 영역 안에 표시됨)

        # --------------------------------------------------------------
        # 골든 질문 선택과 이전 선택 상태 관리
        # 선택 목록: ["직접 입력", *questions] -> ["직접 입력", "SG001", "SG002", ...]
        # 선택 값이 직전 재실행의 선택과 다를 때만 질문 입력 칸을 덮어쓴다 (같으면 사용자가 고친 내용 유지)
        # region 상세 동작
        # previous_golden: 직전 재실행에서 선택했던 값. 첫 실행에는 키가 없어 .get() 이 None 을 돌려주므로 반드시 "다름"이 된다.
        # question_text: 아래 text_area(key="question_text")와 연결된 값. 위젯이 그려지기 전에 넣어야 입력 칸에 반영된다.
        # "직접 입력"은 questions 에 없는 키이므로 questions.get(selected, "") 가 빈 문자열을 돌려줘 입력 칸이 비워진다.
        # 사용자가 칸의 내용을 직접 고쳐도 선택 값은 그대로이므로 재실행 때 칸이 다시 덮어써지지 않는다.
        # endregion
        # --------------------------------------------------------------
        if not questions:                                                                  # 골든 데이터셋은 저장소에 포함하지 않음
            st.caption("골든 데이터셋 파일이 없어 직접 입력만 사용할 수 있습니다.")
        selected = st.selectbox("질문 선택", ["직접 입력", *questions])                                                                # 선택된 항목 문자열 (*questions: dict 키를 하나씩 펼쳐 리스트에 추가)
        if selected != st.session_state.get("previous_golden"):                                                                # 선택이 바뀐 경우에만 질문 칸을 채움
            st.session_state["question_text"] = questions.get(selected, "")                                                    # 선택한 질문 문장을 입력 칸 값으로 저장 (없으면 "")
            st.session_state["previous_golden"] = selected                                                                     # 이번 선택을 기억해 다음 재실행에서 비교
        search_clicked = st.button("검색 실행")                                                                                    # 검색 전용 실행 버튼 (클릭된 재실행에서만 True, 지역)

    # 질문 입력 칸. key 로 session_state 와 연결되어, 사용자가 고친 내용이 다음 재실행에도 유지된다.
    st.text_area("질문", key="question_text", height=100)
    question = st.session_state.get("question_text", "").strip()                                                               # 현재 질문 (앞뒤 공백 제거, 빈 문자열이면 질문 없음, 지역)

    # --------------------------------------------------------------
    # 실행 버튼의 활성화·비활성화 조건과 실행 조건
    # 질문하기(전체 RAG: 검색 + AI 답변): 질문이 있어야 활성화
    # 검색 실행(검색 전용: 답변 API 미호출): 질문이 있으면 실행
    # region 상세 동작
    # disabled 가 True 이면 버튼이 비활성화(회색)되어 클릭할 수 없다. "not question" 은 질문이 빈 문자열이라는 뜻이다.
    # 두 버튼이 같은 재실행에서 동시에 True 가 될 수는 없으며, 클릭된 쪽만 실행 함수를 호출한다.
    # 입력 변경만 있었던 재실행에서는 두 버튼이 모두 False 이므로 API 가 호출되지 않는다.
    # endregion
    # --------------------------------------------------------------
    answer_clicked = st.button("질문하기", disabled=not question)                                                                  # 전체 RAG 실행 버튼 (클릭 시 True)
    if (search_clicked and question) or answer_clicked:                                                                        # 버튼을 누른 실행에서만 호출
        try:                                                                                                                   # 실행 중 오류가 나도 화면이 멈추지 않게 처리
            # --------------------------------------------------------------
            # recommend_graph_games() 호출의 입력과 반환 (game_graph_controller.py)
            # 입력: question(질문 문자열), search_only(검색 전용 여부)
            # 반환: dict {"rankings": 방식별 게임 ID 순위, "ranked_games": 답변 근거, "reranking_skipped": 재순위화 미수행 여부, "answer": 답변}
            # region 반환 구조 상세
            # rankings: 검색 방식별 게임 ID 순위 {"BM25": ["G1", "G7"], ..., "Hybrid_RRF": [...], "Hybrid_Rerank": [...]}
            # ranked_games: 재순위화된 답변 근거 [{"id": "G1", "text": "게임 본문"}, ...]
            # evidence: 개념 근거 {게임 ID: [{"concept_name", "evidence_source", "evidence_text"}, ...]}
            # answer: AI 추천 답변 문자열 (search_only=True 이면 키 자체가 없다)
            # reranking_skipped: True 이면 재순위화 API 가 실패해 RRF 순위를 그대로 사용했다는 뜻
            # search_only=search_clicked: 검색 실행 버튼이면 True(답변 API 미호출), 질문하기 버튼이면 False(전체 RAG)
            # Neo4j 세션과 OpenAI client 는 실행 함수 안에서 만들고 finally 에서 닫는다 (이 화면은 DB 에 직접 접속하지 않음)
            # 실행이 실패하면 ValueError·API 오류 등 예외가 발생해 아래 except 로 이동한다.
            # endregion
            # --------------------------------------------------------------
            st.session_state["simple_graph_result"] = recommend_graph_games(                                                   # 반환 dict 를 session_state 에 저장 (재실행 후에도 표시)
                question, search_only=search_clicked, search_scope="service",                                                  # 일반 서비스 화면은 신규 등록 게임도 검색하는 service 범위
            )
        except Exception as error:                                                                                             # DB·API 오류 등 모든 예외 (error: 예외 객체)
            logging.getLogger(__name__).error("Simple Graph 실행 실패: %s", type(error).__name__)                                  # 예외 클래스 이름만 기록 (메시지의 비밀값 노출 방지)
            st.session_state["simple_graph_result"] = {"error": type(error).__name__}                                          # 화면에 표시할 오류 정보로 교체 (이전 결과는 덮어씀)

    # 결과 표시 단계: 버튼을 누르지 않은 재실행에서도 session_state 의 마지막 결과를 다시 그린다.
    result = st.session_state.get("simple_graph_result")                                                                       # 마지막 실행 결과 dict (한 번도 실행하지 않았으면 None, 지역), 화면이 다시 실행돼도 마지막 결과를 유지
    if not result:                                                                                                             # 아직 실행한 적이 없는 경우
        return                                                                                                                 # 입력 화면만 보여주고 main() 종료
    if "error" in result:                                                                                                      # 오류 dict {"error": "예외 클래스명"} 인 경우 (dict 의 키 존재 검사)
        st.error(f"실행 중 {result['error']} 오류가 발생했습니다.")                                                                        # 오류 유형만 사용자에게 표시
        return                                                                                                                 # 오류 표시 후 종료 (답변·근거 표시 생략)
    if result.get("reranking_skipped"):                                                                                        # 실패한 재순위화와 RRF 대체를 사용자에게 알림
        st.warning("재순위화를 수행하지 못해 RRF 순위를 사용했습니다.")
    if result.get("answer"):                                                                                                   # 답변이 있는 경우만 (검색 전용 실행은 answer 키가 없어 None)
        st.subheader("AI 답변")                                                                                                  # 답변 제목
        st.write(result["answer"])                                                                                             # LLM 이 만든 추천 답변 본문
    with st.expander("답변 근거 및 검색 과정", expanded=False):                                                                         # 접힌 영역 (검색 순위 표와 근거 본문)

        # --------------------------------------------------------------
        # 중첩 리스트 컴프리헨션: 방식별 순위 dict 를 표의 행 목록으로 펼침
        # 변환 전: {"BM25": ["G1", "G7"], "Hybrid_Rerank": ["G7", "G1"]}
        # 변환 후: [{"검색 방식": "BM25", "순위": 1, "게임 ID": "G1"}, {"검색 방식": "BM25", "순위": 2, "게임 ID": "G7"}, ...]
        # region 읽는 순서
        # 바깥 for: result["rankings"].items() 에서 (방식 이름, 게임 ID 목록) 한 쌍씩 꺼낸다.
        # 안쪽 for: enumerate(game_ids, 1) 이 목록을 (순위, 게임 ID) 쌍으로 만든다. 1 은 순위 시작 번호다 (기본값은 0).
        # 컴프리헨션은 for 가 왼쪽부터 바깥 -> 안쪽 순서이고, 맨 앞의 {...} 가 안쪽 반복마다 만들어지는 행 하나다.
        # endregion
        # --------------------------------------------------------------
        rows = [{"검색 방식": name, "순위": rank, "게임 ID": game_id}
                for name, game_ids in result["rankings"].items() for rank, game_id in enumerate(game_ids, 1)]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", alt="검색 방식별 게임 순위")                                 # 행 목록 -> DataFrame -> 표 (행 번호 숨김, 화면 너비에 맞춤)

        for rank, game in enumerate(result["ranked_games"], 1):                                                                # 재순위화된 답변 근거를 1순위부터 반복 (game: {"id", "text"})
            st.markdown(f"**{rank}순위 · 게임 ID {game['id']}**")                                                                  # 순위와 게임 ID 를 굵은 제목으로 표시
            st.write(game["text"])                                                                                             # 답변 근거로 쓰인 게임 본문

            # --------------------------------------------------------------
            # GraphRAG 근거 표시: 게임 한 건의 개념 근거를 캡션으로 출력
            # 구조: evidence[게임 ID] = [{"concept_name", "evidence_source", "evidence_text"}]
            # 근거가 없으면 빈 목록으로 반복을 건너뛴다.
            # --------------------------------------------------------------
            evidence = result.get("evidence", {})                                                                              # 게임 ID별 개념 근거
            for item in evidence.get(game["id"], []):                                                                          # 이 게임의 개념 근거 항목들
                st.caption(f"개념 근거 · {item['concept_name']} ({item['evidence_source']}): {item['evidence_text']}")


if __name__ == "__main__":                                                                                                     # streamlit run 으로 실행되면 이 파일이 스크립트로 실행됨 (Java 의 main 진입점과 유사)
    main()                                                                                                                     # 화면 구성 함수 호출 (재실행마다 처음부터 다시 실행됨)
