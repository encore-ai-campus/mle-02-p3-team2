"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

보여 주지 않는 것: 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료, 검증을 통과하지 못한 답변의 문장.
"""

import logging
from time import perf_counter

import pandas as pd
import streamlit as st

from .trade_answer_service import readable_answer
from .trade_repository import date_text

EXAMPLE_QUESTIONS = [
    "립스틱은 어떤 HS 코드로 분류하나요?",
    "HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?",
    "HS 330499 화장품을 베트남에 수출할 때 관세율과 품목분류를 알려 주세요.",
    "세트로 함께 파는 물품은 어떤 통칙으로 분류하나요?",
    "플라스틱 용기와 유리 용기는 품목분류가 어떻게 다른가요?",
]
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류 (WITHHELD)", "BLOCKED": "차단 (BLOCKED)"}
REASON_LABELS = {"insufficient_evidence": "근거 부족", "unsupported_claims": "근거에 없는 주장",
                 "conflicting_evidence": "근거끼리 모순", "verification_unavailable": "검증을 실행하지 못함",
                 "policy_restricted": "데이터 사용 정책상 제공하지 않음", "policy_violation": "데이터 사용 정책 위반",
                 "step_limit": "처리 단계 상한 초과", "invalid_data": "관세율 조회 결과 검사 실패", "POLICY_CHANGED": "처리 중 정책 변경",
                 "out_of_scope": "품목분류·관세와 무관한 질문", "unsafe_input": "위험한 질문",
                 "unsafe_document": "검색 자료에 지시문", "unsafe_output": "위험한 답변"}
VERDICT_LABELS = {"supported": "근거와 일치", "unsupported": "근거에 없는 주장", "insufficient": "근거 부족",
                  "conflicting": "근거끼리 모순", "unavailable": "검증 실패", "policy_violation": "정책 위반",
                  "invalid_data": "조회 결과 오류"}
RECOVERY_LABELS = {"research": "재검색", "regenerate": "재생성"}


def table(rows: list[dict], **options) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)


# ==============================================================
# 질문 입력 → 실행 → 결과 표시. 네 패키지의 streamlit_app.py 가 제목과 실행 함수를 넘겨 부른다.
# options: 화면에서 고를 수 있는 추가 인자 {인자 이름: (표시 이름, {값: 설명})}
# ==============================================================
def run_app(title: str, run, options: dict | None = None) -> None:
    st.set_page_config(page_title=title, layout="wide")
    st.title(title)
    st.caption("참고용 정보이며 법적 효력이 없습니다. 품목분류와 적용 세율을 확정하지 않습니다.")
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
        st.markdown(readable_answer(result["answer"], result.get("documents", [])).replace("~", "\\~"))              # 날짜 범위의 ~ 가 취소선이 되지 않게

    for notice in result.get("notices", []):
        st.warning(notice)
    st.caption(f"실행 시간 {result['seconds']:.1f}초 · 실행 순서: {' → '.join(result.get('steps', []))}")

    if result.get("trace_url"):
        st.markdown(f"[Langfuse Trace 열기]({result['trace_url']})")

    render_run(result)

    if status == "BLOCKED" or reason == "out_of_scope":
        return

    for item in result.get("restrictions", []):
        st.error(f"사용 제한: {item['message']}")

    if result.get("gaps"):
        st.subheader("확인하지 못한 것")

        for gap in result["gaps"]:
            st.write(f"- {gap}")
    render_verification(result)
    render_candidates(result)
    render_graph(result.get("graph"))
    render_rates(result)
    render_sources(result)
    render_evidence(result)


def render_run(result: dict) -> None:
    if result.get("agent_log"):
        with st.expander("Agent 실행 경로"):
            table([{"Agent": item["agent"], "배정 사유": item["reason"], "시간(초)": item["seconds"]}
                   for item in result["agent_log"]])

    if usage := result.get("llm_usage"):
        st.caption(f"LLM 호출 {usage['calls']}회 · 입력 {usage['input_tokens']:,} · 출력 {usage['output_tokens']:,} 토큰 "
                   "(Guardrails·임베딩 제외)")


def render_verification(result: dict) -> None:
    verification = result.get("verification")

    if not verification:
        return
    st.subheader("Verification Agent 검증")
    recovery = RECOVERY_LABELS.get(verification.get("recovery"))
    st.write(f"판정: **{VERDICT_LABELS.get(verification['verdict'], verification['verdict'])}** · "
             f"검증 {verification['attempts']}회" + (f" · 복구: {recovery}" if recovery else ""))


def render_candidates(result: dict) -> None:
    if result.get("hs_candidates"):
        st.subheader("HS 후보 (확정 분류가 아닙니다)")
        table([{"대상": item["component"], "HS": f"{item['hs6'][:4]}.{item['hs6'][4:]}", "품목명": item["name"],
                "고른 근거": item["basis"], "이유": item["reason"]} for item in result["hs_candidates"]])

    if result.get("code_names"):
        st.subheader("번호의 품목명")
        table([{"HS": f"{code[:4]}.{code[4:]}", "품목명": name} for code, name in result["code_names"].items()])


# 그래프 탐색에서 따라간 경로. 재변경 후보는 확정 이력이 아니라고 표시한다
def render_graph(graph: dict | None) -> None:

    if not graph:
        return
    st.subheader("결정 사이의 관계 (그래프 탐색)")

    if graph["status"] != "DONE":
        st.warning("그래프 탐색에 실패했습니다." if graph["status"] == "FAILED" else "정책에 따라 그래프를 탐색하지 않았습니다.")
        return

    for step in graph["traversals"]:

        if not step["paths"]:
            st.caption(f"{step['label']}: 찾은 연결이 없습니다.")
            continue
        st.markdown(f"**{step['label']}**")
        table([{"결정 연번": path["entry_no"], "공표일": path["published_on"],
                "성격": "원천에서 확인되는 연결" if path["confirmed"] else "재변경 후보 (확정 아님)",
                "경로": path["text"], "근거로 읽음": "예" if path["evidence_id"] else "-"} for path in step["paths"]])


def render_sources(result: dict) -> None:
    documents = result.get("documents", [])

    if result["status"] == "ANSWERED":
        documents = [doc for doc in documents if doc["id"] in result["answer"]]

    if not documents:
        return
    st.subheader("품목분류·관세 근거 출처")
    table([{"근거 ID": doc["id"], "자료": doc["title"], "원천": doc["source"]["title"], "제공": doc["source"]["provider"],
            "안내": doc["source"].get("notice"), "URL": doc["source"]["url"]} for doc in documents],
          column_config={"URL": st.column_config.LinkColumn()})


def render_rates(result: dict) -> None:
    rows = [{"수입국": doc["territory_name"], "HS": doc["hs6"], "국가 세번": rate["national_code"],
             "세율 종류": rate["rate_kind"], "원문": rate["raw"], "해석": rate["value"],
             "유효 시작": date_text(rate["valid_start"]), "유효 종료": date_text(rate["valid_end"]),
             "자료 기준일": date_text(rate["source_as_of"])}
            for doc in result.get("documents", []) if doc["kind"] == "tariff" for rate in doc["rates"]]

    if rows:
        st.subheader("관세율 조회 결과")
        table(rows)


def render_evidence(result: dict) -> None:
    st.subheader("검색 결과와 근거")

    for doc in result.get("documents", []):
        with st.expander(f"{doc['title']} [{doc['id']}]"):
            st.text(doc["text"])

    if result.get("chunk_hits"):
        with st.expander("검색 순위"):
            table([{"구분": hit["group"], "위치": hit["unit_locator"], "최종": hit["final_rank"],
                    "벡터": hit["vector_rank"], "키워드": hit["keyword_rank"], "근거 사용": hit["used"]}
                   for hit in result["chunk_hits"]])
