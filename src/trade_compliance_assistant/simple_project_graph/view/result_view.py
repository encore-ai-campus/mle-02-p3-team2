"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

보여 주지 않는 것: 차단(BLOCKED)되거나 범위 밖인 요청의 검색 자료, 검증을 통과하지 못한 답변의 문장.
"""

from dataclasses import dataclass                                                                                           # 화면 질문 요청 값을 담는 데이터 클래스
import logging                                                                                                              # 화면 실행 예외를 종류만 남겨 진단
from time import perf_counter                                                                                               # 실행 버튼부터 결과가 돌아올 때까지 시간을 측정

import pandas as pd                                                                                                         # 행 dict 목록을 Streamlit이 표시할 DataFrame으로 변환
import streamlit as st                                                                                                      # 위젯·세션 상태·결과 표시 API

from ..service.trade_answer_service import readable_answer                                                                  # 근거 ID를 읽을 수 있는 표시용 인용으로 변환
from ..repository.trade_repository import date_text                                                                         # Oracle 기준일 문자열을 날짜 표시 형식으로 변환
from ..model.evidence_model import EvidenceDocument                                                                         # 근거 문서 자료형
from ..model.graph_model import GraphTrace                                                                                  # 그래프 탐색 결과 자료형
from ..model.trade_result_model import ScreenResult, TradeResult                                                            # Controller 결과와 화면 저장 결과 자료형
from ..config import DATA_SOURCE_NOTICE, DATA_SOURCE_TITLE                                                                  # 화면에 표시할 데이터 출처·이용 조건

EXAMPLE_QUESTIONS = [
    "립스틱은 어떤 HS 코드로 분류하나요?",
    "HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?",
    "HS 330499 화장품을 베트남에 수출할 때 관세율과 품목분류를 알려 주세요.",
    "세트로 함께 파는 물품은 어떤 통칙으로 분류하나요?",
    "플라스틱 용기와 유리 용기는 품목분류가 어떻게 다른가요?",
]                                                                                                                           # 업무 주제·검색·비교 화면을 확인할 수 있도록 입력 예시를 선택 목록에 제공
RUNNING_MESSAGE = "실행 중입니다. 첫 실행은 자료를 읽느라 더 걸립니다."
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류 (WITHHELD)", "BLOCKED": "차단 (BLOCKED)"}   # Controller의 종료 상태 코드를 사용자 문구로 변환
REASON_LABELS = {"insufficient_evidence": "근거 부족", "unsupported_claims": "근거에 없는 주장",
                 "conflicting_evidence": "근거끼리 모순", "verification_unavailable": "검증을 실행하지 못함",
                 "policy_restricted": "데이터 사용 정책상 제공하지 않음", "policy_violation": "데이터 사용 정책 위반",
                 "step_limit": "처리 단계 상한 초과", "invalid_data": "관세율 조회 결과 검사 실패", "POLICY_CHANGED": "처리 중 정책 변경",
                 "out_of_scope": "품목분류·관세와 무관한 질문", "unsafe_input": "위험한 질문",
                 "unsafe_document": "검색 자료에 지시문", "unsafe_output": "위험한 답변"}                                                # 상태별 상세 이유를 화면에 간결한 한글로 표시
VERDICT_LABELS = {"supported": "근거와 일치", "unsupported": "근거에 없는 주장", "insufficient": "근거 부족",
                  "conflicting": "근거끼리 모순", "unavailable": "검증 실패", "policy_violation": "정책 위반",
                  "invalid_data": "조회 결과 오류"}                                                                               # 코드·LLM 검증 상태를 화면 판정명으로 바꿈
RECOVERY_LABELS = {"research": "재검색", "regenerate": "재생성", "template_fallback": "정형 답변 검사 실패 후 모델 답변"}                      # Supervisor가 선택한 복구 코드 표시명


# ==============================================================
# 화면용 행 dict 목록을 DataFrame으로 바꾸고 전달받은 표시 옵션으로 표를 그림
# ==============================================================
def table(rows: list[dict[str, object]], **options: object) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)                                           # **options로 표의 선택 표시 옵션을 이름 있는 인자로 넘김


# ==============================================================
# 화면에서 한 번 실행된 질문 요청 (입력창 질문·검색 전용 여부)
# render_question_form 이 만들고 streamlit_app.py 가 읽어 Controller 에 넘긴다.
# ==============================================================
@dataclass
class QuestionRequest:

    # ==============================================================
    # 멤버 변수 (질문 요청 값)
    # ==============================================================
    question: str                                                                                                           # 공백을 제거한 질문 문장
    search_only: bool                                                                                                       # True 면 검색만 실행, False 면 질문하기(답변 생성)
    started: float                                                                                                          # 버튼을 누른 시각(perf_counter). 결과의 실행 시간 계산에 사용


# ==============================================================
# 질문 입력창과 버튼을 그리고, 버튼이 눌린 재실행에서만 질문 요청을 반환
# Controller 는 이 함수에서 부르지 않는다. 반환된 요청을 받은 streamlit_app.py 가 직접 호출한다.
# 위젯을 조작할 때마다 스크립트가 다시 실행되므로 질문 문장과 이전 예시 선택은 session_state 에 둔다.
#   반환: 버튼이 눌린 재실행이면 QuestionRequest, 그 밖의 재실행이면 None
# ==============================================================
def render_question_form(title: str) -> QuestionRequest | None:
    st.set_page_config(page_title=title, layout="wide")                                                                     # 페이지 요소를 만들기 전에 제목과 넓은 레이아웃 설정
    st.title(title)                                                                                                         # 전달받은 프로젝트 이름을 화면 제목으로 표시
    st.caption("참고용 정보이며 법적 효력이 없습니다. 품목분류와 적용 세율을 확정하지 않습니다. 관세율은 한국 수입 관세율만 지원합니다.")                                                             # 결과의 참고 성격과 법적 판단 한계를 입력 단계에서 안내

    with st.expander(DATA_SOURCE_TITLE, expanded=False):                                                                    # 접힌 상태의 출처 안내 영역
        st.markdown(DATA_SOURCE_NOTICE)                                                                                     # 실제 사용 자료·이용 조건·지원 범위를 표시

    selected = st.selectbox("예시 질문", ["직접 입력", *EXAMPLE_QUESTIONS])                                                         # 직접 입력과 예시 목록을 구성할 때 *로 예시 리스트의 요소를 펼침

    if selected != st.session_state.get("previous_example"):                                                                # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected                                         # 직접 입력은 비우고 예시는 선택 문장을 채움
        st.session_state["previous_example"] = selected                                                                     # 다음 재실행에서 같은 선택을 다시 덮지 않게 기억
    st.text_area("질문", key="question_text", height=100)                                                                     # key와 같은 session_state 항목을 질문 입력과 공유
    question = st.session_state.get("question_text", "").strip()                                                            # 재실행에서 유지된 입력의 양끝 공백 제거
    search_clicked = st.button("검색만 실행", disabled=not question)                                                             # 빈 질문에서는 검색 요청을 보낼 수 없게 비활성화
    answer_clicked = st.button("질문하기", disabled=not question, type="primary")                                               # 질문하기 버튼은 검색과 답변 처리 전체를 요청

    if not (search_clicked or answer_clicked):                                                                              # 버튼을 누른 재실행에서만 요청을 만든다 (중복 호출 방지)
        return None                                                                                                         # 버튼이 안 눌렸으면 Controller 호출 없이 저장된 결과만 표시하게 한다
    return QuestionRequest(question=question, search_only=search_clicked, started=perf_counter())                           # 검색 전용 여부는 눌린 버튼으로 결정


# ==============================================================
# Controller 가 돌려준 결과에 질문과 실행 시간을 덧붙여 session_state 에 저장
# ==============================================================
def save_result(request: QuestionRequest, result: TradeResult) -> None:
    seconds: float = perf_counter() - request.started                                                                       # 버튼 클릭부터 결과 수신까지의 경과 시간(초)
    st.session_state["result"] = result | {"question": request.question, "seconds": seconds}                                # 결과 dict 를 복사해 화면에 필요한 값을 덧붙임


# ==============================================================
# 실행 중 예외를 종류만 남겨 session_state 에 저장 (접속 정보가 섞일 수 있는 메시지는 담지 않는다)
# ==============================================================
def save_error(error: Exception) -> None:
    logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)                                         # 예외 종류만 로그에 남겨 인증 정보 노출 방지
    st.session_state["result"] = {"error": type(error).__name__,                                                            # 접속 정보가 섞일 수 있는 메시지는 담지 않는다
                                  "guard_unavailable": str(error) == "guard_unavailable"}


# ==============================================================
# 가장 최근 실행 결과가 session_state 에 있으면 화면에 다시 그림
# ==============================================================
def show_saved_result() -> None:
    if st.session_state.get("result"):                                                                                      # 버튼 실행이나 이전 재실행에서 저장된 결과가 있는지 확인
        render_result(st.session_state["result"])                                                                           # session_state 값으로 결과 영역만 다시 렌더링


# ==============================================================
# 한 요청의 상태·응답·실행 기록과 상세 근거를 표시
# 차단 또는 업무 범위 밖이면 화면에 그래프 경로와 검색 근거를 표시하기 전에 종료한다.
# ==============================================================
def render_result(result: ScreenResult) -> None:

    if "error" in result:                                                                                                   # 예외 결과에는 정상 상태·근거 키가 없어 오류 메시지 표시 후 반환
        st.error(f"시스템 오류 (ERROR): {result['error']}")                                                                      # 화면에 저장된 예외 종류 코드만 표시
        st.write("안전성 검사를 실행하지 못해 답변하지 않았습니다." if result.get("guard_unavailable")
                 else "검색 또는 답변 실행에 실패했습니다. 터미널 로그를 확인하세요.")                                                                # 오류 분류에 따라 Guardrails 장애와 기타 실패 안내 분리
        return
    status = result["status"]                                                                                               # Controller가 반환한 답변·검색 전용·보류·차단 상태
    reason = result.get("blocked_reason") or result.get("withheld_reason")                                                  # 차단 사유가 없으면 보류 사유를 화면 설명에 사용
    label = STATUS_LABELS[status] + (f" · 사유: {REASON_LABELS.get(reason, reason)}" if reason else "")                       # 등록된 사유는 한글화하고 새 사유 코드는 원문 보존
    {"ANSWERED": st.success, "SEARCH_ONLY": st.info, "WITHHELD": st.warning, "BLOCKED": st.error}[status](label)            # 상태별 Streamlit 알림 색상과 메시지 표시 함수 선택
    st.subheader("질문")                                                                                                      # 실행 결과가 답한 원 질문을 먼저 표시
    st.text(result["question"])                                                                                             # Markdown 해석 없이 사용자 입력 그대로 출력

    if status != "SEARCH_ONLY":                                                                                             # 검색 전용 결과는 답변 섹션 없이 검색·근거 정보만 표시
        st.subheader("답변")                                                                                                  # 검색 전용 상태가 아닐 때만 자연어 응답 영역을 생성
        st.markdown(readable_answer(result["answer"], result.get("documents", [])).replace("~", "\\~"))                     # 날짜 범위의 ~ 가 취소선이 되지 않게

    for notice in result.get("notices", []):                                                                                # 데이터 기준일·이용 조건처럼 답변에 덧붙일 안내를 순회
        st.warning(notice)                                                                                                  # 중요한 제약 문구를 경고 색상으로 분리 표시
    st.caption(f"실행 시간 {result['seconds']:.1f}초 · 실행 순서: {' → '.join(result.get('steps', []))}")                            # 처리 시간과 기록된 Agent 순서를 보조 정보로 표시

    if result.get("trace_url"):                                                                                             # 추적 설정에서 ID와 URL을 제공한 요청에만 링크 추가
        st.markdown(f"[Langfuse Trace 열기]({result['trace_url']})")                                                          # Trace URL이 생성된 경우에만 외부 실행 기록 링크 제공

    render_run(result)                                                                                                      # Agent 배정·사용량 정보가 있을 때 세부 실행 기록 표시

    if status == "BLOCKED" or reason == "out_of_scope":                                                                     # 근거·검증·그래프 상세 표시 전에 사용 제한 상태를 확인
        return

    for item in result.get("restrictions", []):
        st.error(f"사용 제한: {item['message']}")                                                                               # 정책상 사용하지 않은 관세 자료 사유를 영역별 표시

    if result.get("gaps"):
        st.subheader("확인하지 못한 것")                                                                                           # 검색·SQL에서 결과가 없거나 제한된 항목이 있을 때만 영역 생성

        for gap in result["gaps"]:
            st.write(f"- {gap}")                                                                                            # 누락 목록 각 항목을 별도 줄로 표시
    render_verification(result)                                                                                             # 코드·LLM 검증 판정과 복구 이력 표시
    render_candidates(result)                                                                                               # 확정 판정이 아닌 HS 후보와 품명 표시
    render_graph(result.get("graph"))                                                                                       # Neo4j 관계 표시와 Oracle에서 실제 읽은 증거를 함께 확인
    render_rates(result)                                                                                                    # Oracle에서 정형 조회한 관세율 행 표시
    render_sources(result)                                                                                                  # 실제 답변에 인용된 자료의 출처 및 URL 표시
    render_evidence(result)                                                                                                 # 검색 원문과 검색 순위 추적 영역 표시


# ==============================================================
# Agent 배정 순서·경과 시간·모델 사용량을 화면에 표시
# 사용량은 Workflow의 LangChain 콜백 집계이며 Guardrails와 임베딩 호출은 제외한다.
# ==============================================================
def render_run(result: ScreenResult) -> None:
    if result.get("agent_log"):                                                                                             # 단계별 Supervisor 기록이 존재하는 경우에만 실행 경로 노출
        with st.expander("Agent 실행 경로"):                                                                                    # 기본 답변 화면을 간결하게 유지하면서 Agent 세부정보 제공
            table([{"Agent": item["agent"], "배정 사유": item["reason"], "시간(초)": item["seconds"]}                              # 노드별 기록을 사용자가 비교할 열 이름으로 변환
                   for item in result["agent_log"]])

    if usage := result.get("llm_usage"):                                                                                    # :=로 사용량을 저장하고 있는 경우에만 표시
        st.caption(f"LLM 호출 {usage['calls']}회 · 입력 {usage['input_tokens']:,} · 출력 {usage['output_tokens']:,} 토큰 "
                   "(Guardrails·임베딩 제외)")                                                                                   # LangChain Callback 집계 범위를 제외 대상과 함께 안내


# ==============================================================
# 최신 판정과 검증 시도 횟수 및 복구 방식을 표시
# 판정 자체가 없는 검색 전용 및 조기 종료 상태에서는 생략한다.
# ==============================================================
def render_verification(result: ScreenResult) -> None:
    verification = result.get("verification")                                                                               # 검색 전용·조기 종료일 수 있어 검증 키를 선택적으로 읽음

    if not verification:
        return
    st.subheader("Verification Agent 검증")                                                                                   # 실제 검증 결과가 있을 때 판정 영역 표시
    recovery = RECOVERY_LABELS.get(verification.get("recovery"))                                                            # 복구가 없거나 알 수 없는 경우 빈 값 유지
    st.write(f"판정: **{VERDICT_LABELS.get(verification['verdict'], verification['verdict'])}** · "
             f"검증 {verification['attempts']}회" + (f" · 복구: {recovery}" if recovery else ""))                                # 최신 판정·검증 횟수와 수행된 복구 종류를 한 줄로 표시


# ==============================================================
# 답변 검토에 사용한 HS 후보와 번호별 품명 표를 표시
# ==============================================================
def render_candidates(result: ScreenResult) -> None:
    if result.get("hs_candidates"):                                                                                         # 모델이 선택한 검토 후보가 있는 경우에만 후보 표 생성
        st.subheader("HS 후보 (확정 분류가 아닙니다)")                                                                                 # 모델 선택 후보가 있을 때 확정 법적 분류와 구분해 표시
        table([{"대상": item["component"], "HS": f"{item['hs6'][:4]}.{item['hs6'][4:]}", "품목명": item["name"],                 # 코드·대상·품명·후보 출처·선택 이유를 표 행으로 가공
                "고른 근거": item["basis"], "이유": item["reason"]} for item in result["hs_candidates"]])

    if result.get("code_names"):
        st.subheader("번호의 품목명")                                                                                             # 번호만 나온 답변을 읽을 수 있도록 이름 표 영역 생성
        table([{"HS": f"{code[:4]}.{code[4:]}", "품목명": name} for code, name in result["code_names"].items()])               # 문자열 코드의 자릿수 구분을 복원해 행 목록 생성


# 그래프 탐색에서 따라간 경로. 재변경 후보는 확정 이력이 아니라고 표시한다

# ==============================================================
# 그래프 탐색 상태와 탐색별 경로를 화면에 표시
# 실패·정책 제한은 경고, 실행됐지만 경로가 없으면 별도 안내를 표시한다.
# 경로의 원천 연결 성격과 Oracle 근거 확보 여부를 열로 구분한다.
# ==============================================================
def render_graph(graph: GraphTrace | None) -> None:

    if not graph:
        return
    st.subheader("결정 사이의 관계 (그래프 탐색)")

    if graph["status"] != "DONE":                                                                                           # FAILED나 RESTRICTED는 탐색 결과가 없는 정상 DONE과 다르게 표시
        st.warning("그래프 탐색에 실패했습니다." if graph["status"] == "FAILED" else "정책에 따라 그래프를 탐색하지 않았습니다.")
        return

    for step in graph["traversals"]:

        if not step["paths"]:                                                                                               # 시작 정보 부족으로 건너뛴 탐색과 관계를 찾지 못한 탐색은 여기서 빈 경로로 표시
            st.caption(f"{step['label']}: 찾은 연결이 없습니다.")
            continue
        st.markdown(f"**{step['label']}**")
        table([{"결정 연번": path["entry_no"], "공표일": path["published_on"],
                "성격": "원천에서 확인되는 연결" if path["confirmed"] else "재변경 후보 (확정 아님)",
                "경로": path["text"], "근거로 읽음": "예" if path["evidence_id"] else "-"} for path in step["paths"]])


# ==============================================================
# 근거 문서의 출처·제공처·이용 안내·원문 링크를 표시
# 답변 완료 상태에서는 본문에 ID가 들어간 문서만 출처 표에 남긴다.
# ==============================================================
def render_sources(result: ScreenResult) -> None:
    documents: list[EvidenceDocument] = result.get("documents", [])                                                         # 오류·조기 종료에도 안전하도록 근거 키를 빈 목록 기본값으로 읽음

    if result["status"] == "ANSWERED":                                                                                      # 출처 표를 답변에서 ID를 확인할 수 있는 문서로 제한
        documents = [doc for doc in documents if doc["id"] in result["answer"]]                                             # 최종 답변 본문이 인용한 ID만 출처 표에 남김

    if not documents:
        return
    st.subheader("품목분류·관세 근거 출처")                                                                                           # 실제 근거가 있는 경우만 출처 요약 테이블 표시
    table([{"근거 ID": doc["id"], "자료": doc["title"], "원천": doc["source"]["title"], "제공": doc["source"]["provider"],          # 출처 메타데이터를 화면 열 이름으로 구성
            "안내": doc["source"].get("notice"), "URL": doc["source"]["url"]} for doc in documents],
          column_config={"URL": st.column_config.LinkColumn()})


# ==============================================================
# Oracle 관세율 문서의 중첩 행을 기준일과 함께 한 표로 펼침
# 국가 세번·종류·원문·해석 값을 화면에 각각 전달한다.
# ==============================================================
def render_rates(result: ScreenResult) -> None:
    rows: list[dict[str, object]] = []                                                                                      # 문서별 세율 행을 한 행 단위 테이블 데이터로 펼쳐 모음
    for doc in result.get("documents", []):                                                                                 # 근거 문서를 순서대로 확인
        if doc["kind"] != "tariff":                                                                                         # 검색 사례가 아닌 정형 관세 문서만 표에 사용
            continue                                                                                                        # 다음 문서로 이동
        for rate in doc["rates"]:                                                                                           # 문서에 포함된 개별 세율 행을 표 행으로 변환
            rows.append({"수입국": doc["territory_name"], "HS": doc["hs6"], "국가 세번": rate["national_code"],                    # 한 세율 행이 표의 한 행이 됨
                        "세율 종류": rate["rate_kind"], "원문": rate["raw"], "해석": rate["value"],
                        "유효 시작": date_text(rate["valid_start"]), "유효 종료": date_text(rate["valid_end"]),
                        "자료 기준일": date_text(rate["source_as_of"])})

    if rows:                                                                                                                # 현재 실행에서 구조화된 관세율 행이 존재
        st.subheader("관세율 조회 결과")                                                                                           # 정형 관세 행이 실제 존재하는 경우에만 표 제목 표시
        table(rows)                                                                                                         # 동일한 열 순서로 정렬된 자료를 Streamlit DataFrame으로 표시


# ==============================================================
# 검색 근거 원문과 벡터·키워드·융합 순위를 접을 수 있는 영역에 표시
# ==============================================================
def render_evidence(result: ScreenResult) -> None:
    st.subheader("검색 결과와 근거")                                                                                               # 검색 청크와 답변 근거를 확인할 영역을 생성

    for doc in result.get("documents", []):
        with st.expander(f"{doc['title']} [{doc['id']}]"):
            st.text(doc["text"])                                                                                            # Markdown 실행 없이 Oracle·검색 본문을 그대로 표시

    if result.get("chunk_hits"):                                                                                            # 검색 결과가 있을 때만 순위 설명을 펼칠 수 있게 표시
        with st.expander("검색 순위"):                                                                                          # 상세 순위는 펼쳐 볼 수 있는 하위 영역에 배치
            table([{"구분": hit["group"], "위치": hit["unit_locator"], "최종": hit["final_rank"],                                 # 벡터·BM25·최종 결합 결과를 비교할 표 행 구성
                    "벡터": hit["vector_rank"], "키워드": hit["keyword_rank"], "근거 사용": hit["used"]}
                   for hit in result["chunk_hits"]])
