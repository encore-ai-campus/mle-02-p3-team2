"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

이 파일은 네 패키지에서 내용이 같다. 결과에 있는 항목만 보여 준다
(안전성 검사·검증·고급 RAG·Trace 는 Project 패키지, Supervisor·관계 경로는 그래프 패키지의 결과에만 있다).

보여 주지 않는 것: 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료, 검증을 통과하지 못한 답변의 문장.
"""

import logging
from time import perf_counter

import pandas as pd
import streamlit as st

EXAMPLE_QUESTIONS = [
    "베트남에 HS 330499 화장품을 수출할 때 관세율은 얼마인가요?",
    "리튬이온 배터리를 미국에 수출하면 한미 FTA 관세는 어떻게 되나요?",
    "호주에 HS 870323 승용차를 수출할 때 RCEP 세율은?",
    "HS 330499의 한-베트남 FTA와 RCEP 원산지결정기준을 비교해 줘",
    "HS 850760 리튬이온 전지는 전략물자에 해당하나요?",
    "인도가 한국산 제품에 부과하고 있는 반덤핑 조치를 알려줘",
    "태국에 라면을 수출할 때 관세율 알려줘",
]
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류 (WITHHELD)", "BLOCKED": "차단 (BLOCKED)"}
REASON_LABELS = {"insufficient_evidence": "근거 부족", "unsupported_claims": "근거에 없는 주장", "conflicting_evidence": "근거끼리 모순",
                 "verification_unavailable": "검증을 실행하지 못함", "out_of_scope": "무역 업무와 무관한 질문",
                 "unsafe_input": "위험한 질문", "unsafe_document": "검색 자료에 지시문", "unsafe_output": "위험한 답변"}
VERDICT_LABELS = {"supported": "근거와 일치", "unsupported": "근거에 없는 주장", "insufficient": "근거 부족",
                  "conflicting": "근거끼리 모순", "unavailable": "검증 실패"}


def table(rows: list[dict], **options) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)


# ==============================================================
# 질문 입력 → 실행 → 결과 표시. 네 패키지의 streamlit_app.py 가 제목과 실행 함수를 넘겨 부른다.
# options: 화면에서 고를 수 있는 추가 인자 {인자 이름: (표시 이름, {값: 설명})}
# ==============================================================
def run_app(title: str, run, options: dict | None = None) -> None:
    st.set_page_config(page_title=title, layout="wide")
    st.title(title)
    st.caption("참고용 정보이며 법적 효력이 없습니다. FTA 적용 여부와 품목분류를 확정하지 않습니다.")
    selected = st.selectbox("예시 질문", ["직접 입력", *EXAMPLE_QUESTIONS])

    if selected != st.session_state.get("previous_example"):          # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected
        st.session_state["previous_example"] = selected
    chosen = {name: st.selectbox(label, list(values), format_func=values.get)
              for name, (label, values) in (options or {}).items()}
    st.text_area("질문", key="question_text", height=100)
    question = st.session_state.get("question_text", "").strip()
    search_clicked = st.button("검색만 실행", disabled=not question)
    answer_clicked = st.button("질문하기", disabled=not question, type="primary")

    if search_clicked or answer_clicked:                              # 버튼을 누른 실행에서만 부른다 (중복 호출 방지)
        try:
            with st.spinner("실행 중입니다. 첫 실행은 자료를 읽느라 더 걸립니다."):
                started = perf_counter()
                result = run(question, search_only=search_clicked, **chosen)
                st.session_state["result"] = result | {"question": question, "seconds": perf_counter() - started}
        except Exception as error:
            logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)
            st.session_state["result"] = {"error": type(error).__name__,      # 접속 정보가 섞일 수 있는 메시지는 담지 않는다
                                          "guard_unavailable": str(error) == "guard_unavailable"}

    if st.session_state.get("result"):
        render_result(st.session_state["result"])


def render_result(result: dict) -> None:

    if "error" in result:
        st.error(f"시스템 오류 (ERROR): {result['error']}")
        st.write("안전성 검사를 실행하지 못해 답변하지 않았습니다." if result.get("guard_unavailable")
                 else "검색 또는 답변 실행에 실패했습니다. 터미널 로그를 확인하세요.")
        return
    status = result["status"]
    reason = result.get("blocked_reason") or result.get("withheld_reason")
    label = STATUS_LABELS[status] + (f" · 사유: {REASON_LABELS.get(reason, reason)}" if reason else "")
    {"ANSWERED": st.success, "SEARCH_ONLY": st.info, "WITHHELD": st.warning, "BLOCKED": st.error}[status](label)
    st.subheader("질문")
    st.text(result["question"])

    if status != "SEARCH_ONLY":
        st.subheader("답변")
        st.markdown(result["answer"].replace("~", "\\~"))              # 날짜 범위의 ~ 가 취소선이 되지 않게

    for notice in result.get("notices", []):
        st.warning(notice)
    st.caption(f"실행 시간 {result['seconds']:.1f}초 · 실행 순서: {' → '.join(result.get('steps', []))}")

    if result.get("trace_url"):
        st.markdown(f"[Langfuse Trace 열기]({result['trace_url']})")

    if status == "BLOCKED" or reason == "out_of_scope":
        return                                                         # 차단·범위 밖 요청은 검색 자료를 보여 주지 않는다

    if result.get("gaps"):
        st.subheader("확인하지 못한 것")
        for gap in result["gaps"]:
            st.write(f"- {gap}")

    if result.get("problems"):
        st.caption(f"코드 검사에서 문제 {len(result['problems'])}건이 발견돼 답변을 보류했습니다.")
    render_advanced(result.get("advanced"))
    render_supervisor(result)
    render_verification(result)
    render_sources(result)
    render_rates(result)

    if result.get("graph_paths"):
        st.subheader("관계 경로 (그래프)")
        table([{"경로": path["text"]} for path in result["graph_paths"]])
    render_evidence(result)


def render_advanced(report: dict | None) -> None:

    if not report:
        return
    st.subheader(f"고급 RAG: {report['name']}")

    if report.get("fallback"):
        st.info("이 기법을 적용하지 못해 기본 검색을 사용했습니다.")

    if report.get("rewritten_query"):
        st.text(f"바꾼 검색어: {report['rewritten_query']}")

    for number, question in enumerate(report.get("sub_questions", []), 1):
        st.text(f"하위 질문 {number}: {question}")

    if "relevant" in report:
        st.write(f"근거 {report['graded']}건 중 질문에 쓸모 있다고 채점한 것: **{report['relevant']}건**")

    if report.get("searched_again"):
        st.info("처음 검색에서 쓸모 있는 근거가 없어 검색어를 바꿔 다시 검색했습니다.")

    if report.get("hypothetical_chars"):
        st.caption(f"가상 문서 {report['hypothetical_chars']}자를 벡터 검색에만 사용했습니다. 근거로 쓰지 않습니다.")


def render_supervisor(result: dict) -> None:

    if not result.get("supervisor"):
        return
    st.subheader("Supervisor 판단")
    st.write(f"검색 전략: **{result.get('strategy')}**")
    table([{"단계": item["step"], "다음 작업": item["action"], "판단 방식": item["source"]} for item in result["supervisor"]])


def render_verification(result: dict) -> None:
    verification = result.get("verification")

    if not verification:
        return
    st.subheader("Verification Agent 검증")
    st.write(f"판정: **{VERDICT_LABELS.get(verification['verdict'], verification['verdict'])}** · 검증 {verification['attempts']}회"
             + (f" · 복구: {verification['recovery']}" if verification.get("recovery") else ""))


def render_sources(result: dict) -> None:
    documents = result.get("documents", [])

    if result["status"] == "ANSWERED":
        documents = [doc for doc in documents if doc["id"] in result["answer"]]   # 답변이 인용한 것
    if not documents:
        return
    st.subheader("출처")
    table([{"근거 ID": doc["id"], "자료": doc["title"], "원천": doc["source"]["title"], "제공": doc["source"]["provider"],
            "이용 조건": doc["source"]["license"], "URL": doc["source"]["url"]} for doc in documents],
          column_config={"URL": st.column_config.LinkColumn()})


def render_rates(result: dict) -> None:
    rows = [{"수입국": doc["country"], "HS": doc["hs_code"], "국가 세번": rate["national_code"],
             "세율 종류": rate["agreement"] or rate["rate_type"], "원문": rate["raw"],
             "숫자(%)": "숫자 없음" if rate["percent"] is None else f"{rate['percent']:g}"}
            for doc in result.get("documents", []) if doc["kind"] == "tariff" for rate in doc["rates"]]

    if rows:
        st.subheader("조회한 관세율")
        table(rows)


def render_evidence(result: dict) -> None:
    st.subheader("검색 결과와 근거")

    if result.get("reranking_skipped"):
        st.warning("재순위화를 수행하지 못해 RRF 순위를 사용했습니다.")

    for doc in result.get("documents", []):
        with st.expander(f"{doc['title']} [{doc['id']}]"):
            st.text(doc["text"])

    with st.expander("검색 방식별 순위"):
        table([{"검색 방식": name, "순위": rank, "근거 ID": doc_id}
               for name, ids in result.get("rankings", {}).items() for rank, doc_id in enumerate(ids, 1)])
