"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

네 패키지(Oracle·PostgreSQL × RAG·GraphRAG)에서 내용이 같다.
GraphRAG 결과에만 strategy 가 있으므로 Supervisor 판단과 관계 경로는 그 결과에서만 보여 준다.

보여 주지 않는 것:
- 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료
- 검증을 통과하지 못한 답변. 검증 결과의 problems 는 그 답변의 문장을 옮겨 적으므로 건수만 보여 준다.
"""

from time import perf_counter                                               # 실행 시간 측정

import pandas as pd                                                         # 표 데이터
import streamlit as st                                                      # 화면 표시
from langchain_core.callbacks import get_usage_metadata_callback            # LangChain 모델 호출의 토큰 집계 (공식 API)
from langfuse import get_client                                             # Trace 화면 주소

from .advanced_search_service import TECHNIQUES                                                   # 고급 RAG 기법 이름
from .game_verification_service import GAME_ID                                                    # 답변의 인용 ID 형식

INPUT_PRICE, OUTPUT_PRICE = 0.10, 0.50                                      # 답변 모델의 100만 토큰당 달러 (참고 추정용)

STATUS_LABELS = {"ANSWERED": "정상 응답 (근거 검증 통과)", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류 (WITHHELD)",
                 "BLOCKED": "차단 (BLOCKED)"}
REASON_LABELS = {"insufficient_evidence": "근거 부족", "unsupported_claims": "근거에 없는 주장", "conflicting_evidence": "근거끼리 모순",
                 "verification_unavailable": "검증을 실행하지 못함", "out_of_scope": "게임과 무관한 질문",
                 "unsafe_input": "위험한 질문", "unsafe_document": "검색 자료에 지시문", "unsafe_output": "위험한 답변"}
VERDICT_LABELS = {"supported": "근거와 일치", "unsupported": "근거에 없는 주장", "insufficient": "근거 부족",
                  "conflicting": "근거끼리 모순", "unavailable": "검증 실패"}


# ==============================================================
# 공개 실행 함수를 부르고 실행 시간과 토큰을 결과에 덧붙임
# 입력: recommend_games 또는 recommend_graph_games 와 그 인자 / 반환: 원래 결과 + "run"
# 토큰은 LangChain 으로 부른 모델(전략 선택·답변·검증)만 센다.
# ==============================================================
def run_and_measure(function, question: str, **options) -> dict:
    started = perf_counter()

    with get_usage_metadata_callback() as usage:
        result = function(question, **options)
    totals = {key: sum(item.get(key, 0) for item in usage.usage_metadata.values())
              for key in ("input_tokens", "output_tokens")}
    run = {"seconds": perf_counter() - started, "models": sorted(usage.usage_metadata), **totals}
    return {**result, "question": question, "run": run}


# ==============================================================
# 결과의 상태에서 안전성 검사 세 단계의 결과를 계산
# 입력: 실행 결과 / 반환: [{"검사": 이름, "결과": 통과·차단·범위 밖·실행 안 함}]
# ==============================================================
def guard_rows(result: dict) -> list[dict]:
    status, blocked = result["status"], result.get("blocked_reason")
    skip = "실행 안 함"

    if blocked == "unsafe_input":
        outcomes = ("차단", skip, skip)
    elif result.get("withheld_reason") == "out_of_scope":
        outcomes = ("범위 밖", skip, skip)
    elif status == "SEARCH_ONLY":
        outcomes = ("통과", skip, skip)                                     # 답변을 만들지 않아 자료·답변 검사가 없다
    elif blocked == "unsafe_document":
        outcomes = ("통과", "차단", skip)
    elif blocked == "unsafe_output":
        outcomes = ("통과", "통과", "차단")
    elif status == "WITHHELD":
        outcomes = ("통과", "통과" if result.get("verification", True) else skip, skip)  # 보류한 답변은 검사하지 않는다. 검증이 없으면 답변 생성 전에 보류한 것 (Corrective RAG)
    else:
        outcomes = ("통과", "통과", "통과")
    names = ("질문 검사 (input_guard)", "검색 자료 검사 (document_guard)", "답변 검사 (output_guard)")
    return [{"검사": name, "결과": outcome} for name, outcome in zip(names, outcomes)]


# ==============================================================
# 실행한 노드 순서에서 복구(재검색·재생성) 여부를 판단
# 입력: 실행 결과 / 반환: 설명 문장
# ==============================================================
def recovery_label(result: dict) -> str:
    actions = result.get("steps", [])                                                        # 같은 작업이 두 번이면 복구한 것

    if actions.count("search_worker") > 1:
        return "재검색 후 답변 재생성"
    if actions.count("answer_generation") > 1:
        return "답변 재생성"
    return "없음"


def game_title(game: dict) -> str:
    first = game["text"].strip().splitlines()[0]                            # 본문 첫 줄은 게임 이름으로 시작한다
    return first if len(first) <= 60 else first[:60] + "…"


# ==============================================================
# 실행 결과 전체 표시
# 입력: run_and_measure 의 결과, 또는 실패 정보 {"error": 오류 유형, "guard_unavailable": bool}
# ==============================================================
def render_result(result: dict) -> None:

    if "error" in result:
        st.error(f"시스템 오류 (ERROR): {result['error']}")                  # 접속 정보가 섞일 수 있는 오류 메시지는 표시하지 않는다

        if result.get("guard_unavailable"):
            st.write("안전성 검사를 실행하지 못해 답변하지 않았습니다. OpenAI 연결 설정을 확인하세요.")
        else:
            st.write("검색 또는 답변 실행에 실패했습니다. 터미널 로그의 stage 를 확인하세요.")
        return

    render_status(result)
    st.subheader("안전성 검사 (Guardrails)")
    st.table(pd.DataFrame(guard_rows(result)).set_index("검사"))
    render_run(result)
    st.caption("실행 순서: " + " → ".join(result.get("steps", [])))

    if result["status"] == "BLOCKED" or result.get("withheld_reason") == "out_of_scope":
        return                                                              # 차단·범위 밖 요청은 검색 자료를 표시하지 않는다

    if result.get("advanced"):
        render_advanced(result["advanced"])

    if "strategy" in result:
        render_supervisor(result)
    render_verification(result)
    render_sources(result)

    if "strategy" in result:
        render_paths(result)
    render_search(result)


def render_status(result: dict) -> None:
    status = result["status"]
    reason = result.get("blocked_reason") or result.get("withheld_reason")
    label = STATUS_LABELS[status] + (f" · 사유: {REASON_LABELS.get(reason, reason)}" if reason else "")
    {"ANSWERED": st.success, "SEARCH_ONLY": st.info, "WITHHELD": st.warning, "BLOCKED": st.error}[status](label)
    st.subheader("질문")
    st.text(result["question"])

    if status == "SEARCH_ONLY":
        return
    st.subheader("최종 답변")
    st.write(result["answer"])                                              # ANSWERED 는 검증을 통과한 답변, 그 밖에는 안내 문구


def render_run(result: dict) -> None:
    run = result["run"]
    cost = (run["input_tokens"] * INPUT_PRICE + run["output_tokens"] * OUTPUT_PRICE) / 1_000_000
    st.subheader("실행 정보")
    columns = st.columns(4)
    columns[0].metric("실행 시간", f"{run['seconds']:.1f}초")
    columns[1].metric("입력 토큰", f"{run['input_tokens']:,}")
    columns[2].metric("출력 토큰", f"{run['output_tokens']:,}")
    columns[3].metric("추정 비용", f"${cost:.4f}")
    st.caption("토큰·비용은 LangChain 으로 부른 모델(전략 선택·답변·검증)만의 참고값입니다. "
               "임베딩·재순위화까지 포함한 값은 Langfuse Trace 에서 확인합니다. Guardrails 검사의 모델 호출은 어느 쪽에도 포함되지 않습니다.")

    if result.get("trace_id"):
        url = get_client().get_trace_url(trace_id=result["trace_id"])

        if url:
            st.markdown(f"[Langfuse Trace 열기]({url})")
        st.caption(f"Trace ID: {result['trace_id']} · 요청 ID: {result['request_id']}")
    else:
        st.caption(f"Langfuse 추적이 꺼져 있습니다 (.env 설정 없음). 요청 ID: {result['request_id']}")


def render_advanced(report: dict) -> None:
    technique = report["technique"]
    st.subheader(f"고급 RAG: {TECHNIQUES[technique]}")

    if technique == "crag":
        if report.get("grading_failed"):
            st.warning("검색 결과를 채점하지 못해 거르지 않고 사용했습니다.")
        else:
            st.write(f"검색한 게임 {report['graded']}개 중 질문에 쓸모 있다고 채점한 게임: **{report['relevant']}개**")

        if report["searched_again"]:
            st.info("처음 검색에서 쓸모 있는 게임이 없어 검색어를 바꿔 다시 검색했습니다.")
    elif report["fallback"]:
        st.info("질문을 나눌 필요가 없어 기본 검색을 사용했습니다." if technique == "decompose"
                else "LLM 호출에 실패해 기본 검색을 사용했습니다.")

    if report.get("rewritten_query"):
        st.text(f"바꾼 검색어: {report['rewritten_query']}")

    for number, question in enumerate(report.get("sub_questions", []), 1):
        st.text(f"하위 질문 {number}: {question}")

    if report.get("hypothetical_chars"):
        st.caption(f"가상 문서 {report['hypothetical_chars']}자를 만들어 벡터 검색에만 사용했습니다. 사실이 아닐 수 있어 근거·출처로 쓰지 않고 표시하지 않습니다.")
    st.caption("바뀌는 것은 검색뿐이며 안전성 검사와 근거 검증은 기본 검색과 같습니다.")


def render_supervisor(result: dict) -> None:
    decisions = result.get("supervisor", [])

    if not decisions:
        return
    st.subheader("Supervisor 판단")
    chosen = next((item for item in decisions if item.get("strategy")), None)  # 전략을 고른 단계

    if chosen:
        how = {"llm": "LLM 이 선택", "fallback": f"LLM 판단 실패로 대체 ({chosen['reason']})"}.get(chosen["source"], chosen["source"])
        st.write(f"선택한 검색 전략: **{chosen['strategy']}** ({how}) · 실제 실행한 전략: **{result['strategy']}**")

        if chosen["strategy"] != result["strategy"]:
            st.info("기준 게임이나 연결된 게임이 없어 Multi-hop 대신 hybrid 로 검색했습니다.")
    rows = [{"단계": item["step"], "다음 작업": item["action"], "판단 방식": item["source"]} for item in decisions]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def render_verification(result: dict) -> None:
    verification = result.get("verification")

    if not verification:
        return
    st.subheader("Verification Agent 검증")
    verdict = verification["verdict"]
    st.write(f"판정: **{VERDICT_LABELS.get(verdict, verdict)}** · 검증 {verification['attempts']}회 · "
             f"재검색·재생성: **{recovery_label(result)}**")
    count = len(verification.get("first_problems", verification["problems"]))

    if count:
        st.caption(f"검증에서 문제 {count}건을 발견했습니다. 탈락한 답변의 내용이 들어 있어 표시하지 않습니다.")


def render_sources(result: dict) -> None:

    if result["status"] != "ANSWERED":
        return
    cited = set(GAME_ID.findall(result["answer"]))                          # 답변이 인용한 게임 ID
    rows = [{"게임 ID": game["id"], "게임": game_title(game), "최종 순위": rank}
            for rank, game in enumerate(result["ranked_games"], 1) if game["id"] in cited]
    st.subheader("답변이 인용한 출처")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def render_paths(result: dict) -> None:
    rows = [{"기준 게임": ", ".join(path["seeds"]), "공유 개념": path["concept"], "연결된 게임": game_title(game), "근거": path["evidence"]}
            for game in result["ranked_games"] for path in game.get("paths", [])]

    if rows:
        st.subheader("Multi-hop 관계 경로 (기준 게임 → 공유 개념 → 연결된 게임)")
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def render_search(result: dict) -> None:
    st.subheader("검색 결과와 근거")

    if result["reranking_skipped"]:
        st.warning("재순위화를 수행하지 못해 RRF 순위를 사용했습니다.")

    with st.expander("검색 방식별 순위"):
        rows = [{"검색 방식": name, "순위": rank, "게임 ID": game_id}
                for name, ids in result["rankings"].items() for rank, game_id in enumerate(ids, 1)]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    for rank, game in enumerate(result["ranked_games"], 1):

        with st.expander(f"{rank}순위 · {game_title(game)} [{game['id']}]"):
            st.text(game["text"])

            for item in result.get("evidence", {}).get(game["id"], []):
                st.caption(f"개념 근거 · {item['concept_name']} ({item['evidence_source']}): {item['evidence_text']}")
