"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

제목 아래의 접힌 소개 영역(render_intro)은 고정된 설명이며 DB·API 를 부르지 않습니다.
화면 예시와 모범답변 가운데 지금 관세율을 지원하지 않는 나라의 것은 지우지 않고 "지원 범위 아님" 으로 구분합니다.
지원 범위는 데이터 사용 정책에서 읽습니다 (읽지 못하면 지원하지 않는 것으로 봅니다).
위에는 사용자가 바로 필요한 것을, 아래 "상세 보기"에는 확인용 정보를 둡니다.
  관세율 한눈에 보기(세율을 조회한 경우) → 답변 → 구성품별 분류 후보 → 나라별 관세율 비교 → 공식 출처 → 더 확인할 것
  상세 보기: 근거 원문, 유사 결정 사례(RAG), 관세율 SQL 조회 결과, 검색 점수
"""

import json
import logging
import re
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import pandas as pd
import streamlit as st

from .trade_answer_service import AGREEMENT_NAMES, readable_answer, source_label

# 예시 질문. 고른 뒤 입력 칸에서 자유롭게 고쳐 쓸 수 있다.
EXAMPLE_GROUPS = {
    "일상적인 세트상품 분류": [
        "컴퓨터 CPU와 냉각팬을 한 상자에 담아 팔면 따로 분류하나요?",
        "TV에 연결하는 사운드바와 서브우퍼를 한 상자에 담아 팔면 각각 분류해야 하나요?",
        "상의와 하의가 한 벌로 포장된 실내복은 하나의 상품으로 분류하나요?",
        "중고 픽업트럭에 캠핑용 캠퍼를 얹어 고정한 차량은 캠핑카 한 대로 분류하나요?",
    ],
    "무엇으로 분류할지 헷갈리는 상품": [
        "게임할 때 진동하는 조끼는 옷으로 분류하나요, 게임용품으로 분류하나요?",
        "카메라가 달린 선글라스는 선글라스로 분류하나요, 카메라로 분류하나요?",
        "근육을 풀어주는 딱딱한 마사지볼은 운동용품으로 분류하나요?",
        "전도성 잉크 인쇄가 없는 스마트폰 앞면 강화유리는 전화기 부품으로 분류하나요, 유리로 분류하나요?",
    ],
    "품목분류와 관세율 함께 확인": [
        "팥앙금으로 만든 양갱을 중국에 수출하면 어떤 상품으로 분류되고 관세율은 얼마인가요?",
        "플레이스테이션에 연결하는 VR 헤드셋 세트를 베트남에 수출하면 어떤 상품으로 분류되고 관세율은 얼마인가요?",
        "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 어떤 품목이고 관세율은 얼마인가요?",
        "상의와 하의가 든 실내복 세트를 베트남에 수출하면 각각 관세율이 얼마인가요?",
        "플라스틱 옷걸이를 일본에 수출하면 관세율이 얼마인가요?",
    ],
    "상품끼리 관세율 비교": [
        "캐러멜 팝콘과 초콜릿 팝콘은 중국에 수출할 때 관세율이 다른가요?",
        "소파에 까는 면 매트와 합성섬유 매트를 미국에 수출하면 관세율이 서로 다른가요?",
    ],
    "나라·협정별 관세율 비교": [
        "얼려 먹는 과일주스 아이스바를 중국, 인도, 베트남에 수출하려는데 어느 나라의 관세율이 낮은가요?",
        "체지방도 재는 체중계를 중국, 대만, 멕시코에 수출하면 관세율이 어떻게 다른가요?",
        "마이크 달린 블루투스 이어폰을 미국과 인도에 수출할 때 관세율을 비교해 주세요.",
        "바디클렌저를 베트남에 수출할 때 FTA를 이용하면 관세가 얼마나 달라지나요?",
    ],
}
# 대표 질문의 모범답변 (미리 작성한 화면 표시용 글)
MODEL_ANSWERS_PATH = Path(__file__).resolve().parents[1] / "docs" / "MODEL_ANSWERS.json"
# 예시 질문의 도착 관세 영역 (검증 기록의 countries)
SCREEN_EXAMPLES_PATH = MODEL_ANSWERS_PATH.with_name("SCREEN_EXAMPLES.json")
UNSUPPORTED_MARK = "[관세율 지원 범위 아님] "
# 발표용 대표 질문: (화면 이름, 질문 유형, 질문). 질문과 유형은 EXAMPLE_GROUPS 에 있는 것만 쓴다.
PRESENTATION_QUESTIONS = [
    ("① 품목분류 확인 (1홉)", "일상적인 세트상품 분류",
     "TV에 연결하는 사운드바와 서브우퍼를 한 상자에 담아 팔면 각각 분류해야 하나요?"),
    ("② 품목분류 및 관세율 확인 (2홉)", "품목분류와 관세율 함께 확인",
     "팥앙금으로 만든 양갱을 중국에 수출하면 어떤 상품으로 분류되고 관세율은 얼마인가요?"),
    ("③ 관세율 비교 (2홉)", "상품끼리 관세율 비교",
     "소파에 까는 면 매트와 합성섬유 매트를 미국에 수출하면 관세율이 서로 다른가요?"),
]
# 소개 영역의 글. 건수와 나라는 DB 적재 결과(docs/DATA_SOURCES.md)이므로 데이터를 다시 적재하면 함께 고친다.
INTRO_TITLE = "이 프로그램은 왜 필요한가요?"
NOTICE_URL = "https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593"   # 품목분류 변경고시 별표 (연번 전체가 담긴 파일)
INTRO_BACKGROUND = """
해외에 상품을 판매하려면 상품의 분류 번호(HS 코드)와 관세율을 알아야 합니다.
여러 상품을 한 상자에 담아도 어떤 것은 하나로, 어떤 것은 각각 따로 분류합니다.
분류 방법에 따라 관세도 달라질 수 있습니다.
"""
INTRO_DATA = """
**2026-12-11 수집·적재 기준** · 실시간 조회 건수가 아닙니다.

- 공식 품목분류 결정 연번 **685개** · 적재한 국내외 관세율 **674,545건** (국가 및 관세 영역 **12곳**)
- 지금 관세율 조회에 쓰는 것은 **한국 2026년 적용분 380,216건**입니다 (2026-12-16 데이터 사용 정책). 나머지 11곳의 관세율은 보존만 하고 조회·답변에 쓰지 않습니다.
- 상품을 분류할 때 적용하는 공식 규칙을 함께 사용합니다.

| 공식 자료 | 담긴 것 | 쓰는 곳 |
|---|---|---|
| [관세청 품목분류 변경고시](https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593) (제2026-55호 별표) | 실제 품목분류 결정 685건 | 비슷한 사례 찾기 |
| 관세법 별표 [관세율표](http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp) (2022년 말 개정) | 해석에 관한 통칙, 부·류의 주 (분류 규칙) | 판단 이유 설명 |
| 관세청 [HS 부호](https://www.data.go.kr/data/15049722/fileData.do) (2026년) | 번호와 품목 이름 | 번호 후보의 이름 |
| 관세청 [국가별 관세율표](https://www.data.go.kr/data/15051176/fileData.do) (2025년 말) · [한국 관세율표](https://www.data.go.kr/data/15051179/fileData.do) (2026년) | 12곳의 HS 코드와 세율 적재 (세율 조회는 한국만. 외국 국가 세번·품명은 참고 자료로 보존) | 관세율 조회 |

공공데이터는 출처 표시가 필요하며, 관세율표는 법적 효력이 없는 참고자료입니다. 고시와 법령의 이용 근거, 자료별 상세 기준일·수집 범위와 한계는 프로젝트의 `docs/DATA_SOURCES.md`를 확인하세요.

**사례의 세부 내용**

- 연번 57: CPU와 냉각팬 세트는 CPU의 역할을 기준으로 하나로 분류한 사례입니다. 사례의 품목번호는 8542.31입니다.
- 연번 475: 실내복 상의는 6109.10, 하의는 형태에 따라 6104.62 또는 6108.91로 각각 분류한 사례입니다. 서로 다른 번호에 해당하는 의류에 적용되는 규정을 따랐습니다.
"""
INTRO_LIMITS = """**이 프로그램은 공식 품목분류나 통관 신고를 대신하지 않습니다.**

- 알려 주는 HS 코드는 후보이며, AI 의 설명은 틀릴 수 있습니다. 정확한 분류는 관세청이나 관세사에게 확인하세요.
- 결정 사례는 분류가 바뀐 것을 알린 고시만 담고 있어 없는 상품이 많고, 그 뒤에 다시 바뀌었을 수 있습니다.
- 관세율은 법적 효력이 없는 참고자료입니다. 자료의 기준일과 실제 적용 시점의 세율을 확인하세요.
- FTA 세율은 원산지 조건과 증빙을 갖춰야 적용됩니다. 수집한 국가·관세 영역과 사례의 범위에는 한계가 있습니다."""
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류"}
KOREAN_COLUMN = "한국 관세율구분 부호별"                                      # 한국 관세청 부호(A·C)의 세율 열
KOREAN_OTHER_COLUMN = "한국 그 밖의 세율 구분"                                 # 협정·용도 등 A·C 이외 부호의 세율 열
KOREAN_BASIC_KINDS = ("A", "C")
GENERAL_KINDS = {"MFN": "", "BASE": "기본 "}                                # 일반 세율로 보여 줄 수 있는 종류
SIMPLE_PERCENT = re.compile(r"종가 (\d+(?:\.\d+)?)%")
US_FREE_LIST = re.compile(r"Free \(([^()]*)\)")                           # 미국 특혜 칸: 괄호 안 나라만 무관세


def table(rows: list[dict], **options) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)


def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:]}"


def render_case_links(number: int) -> None:
    """소개 사례 카드의 공식 결정 원문 링크와 사례 질문 링크."""
    group = "일상적인 세트상품 분류"
    question = EXAMPLE_GROUPS[group][(0, 2)[number]]
    st.markdown(f"[공식 결정 원문 보기]({NOTICE_URL})")
    st.button(":blue[이 사례 질문하기]", key=f"case_question_{number}", type="tertiary",
              on_click=choose_question, args=(group, question))


def render_intro() -> None:

    with st.expander(INTRO_TITLE, expanded=False):
        st.markdown(INTRO_BACKGROUND)
        st.markdown("**실제 관세청 결정 사례** · 비슷한 상품이라도 구성과 용도에 따라 결과가 달라질 수 있습니다.")
        left, right = st.columns(2)

        with left.container(border=True):
            st.markdown("🖥️ **CPU와 냉각팬 세트**  \n하나로 분류")
            st.caption("공식 결정 사례 연번 57")
            render_case_links(0)

        with right.container(border=True):
            st.markdown("👕 **상의와 하의 실내복 세트**  \n각각 따로 분류")
            st.caption("공식 결정 사례 연번 475")
            render_case_links(1)
        st.markdown("**이 프로그램이 알려주는 것**  \n"
                    "📦 하나로 분류할지, 각각 나눌지  ·  🔎 품목분류 번호 후보  \n"
                    "🌐 한국 수입 관세율  ·  🤝 FTA로 관세를 줄일 가능성  ·  📄 판단에 사용한 공식 자료")
        st.info("HS 코드를 몰라도 됩니다. 상품 이름과 구성품을 알려주세요. 관세율은 한국으로 수입하는 경우를 지원합니다.")
        st.caption("중소기업 수출입 담당자와 무역 초보자를 위한 프로그램입니다.")
        st.caption("상품 질문 → 분류 사례 찾기 → 관세율 확인 → 쉬운 답변")
        st.caption("이 프로그램은 공식 품목분류나 통관 신고를 대신하지 않는 참고용 서비스입니다.")

    with st.expander("사용 데이터 및 공식 출처", expanded=False):
        st.markdown(INTRO_DATA)
        st.warning(INTRO_LIMITS)


def example_countries() -> dict[str, list[str]]:
    record = json.loads(SCREEN_EXAMPLES_PATH.read_text(encoding="utf-8"))
    return {item["question"]: item["countries"] for item in record["examples"]}


def is_supported(question: str, countries: dict[str, list[str]], supported: set[str]) -> bool:
    """질문이 묻는 관세 영역을 모두 지원하는지. 기록에 없는 질문은 확인할 수 없어 지원하지 않는 것으로 본다."""
    return question in countries and set(countries[question]) <= supported


def choose_question(group: str, question: str) -> None:
    """대표 질문을 누르면 유형·예시·입력 칸을 맞추고 이전 결과를 지운다. 실행은 하지 않는다."""
    st.session_state.update(question_group=group, example_question=question,
                            previous_example=question, question_text=question)
    st.session_state.pop("result", None)


def render_presentation_questions(countries: dict[str, list[str]], supported: set[str]) -> None:
    st.markdown("**발표용 대표 질문** · 누르면 아래 입력 칸에 채워집니다. '질문하기'를 눌러야 실행합니다.")

    answers = json.loads(MODEL_ANSWERS_PATH.read_text(encoding="utf-8"))["answers"]

    for number, (label, group, question) in enumerate(PRESENTATION_QUESTIONS):
        left, right = st.columns([5, 1])
        # on_click 은 다음 재실행 전에 불리므로, 아래 선택 칸을 그리기 전에 값을 바꿀 수 있다
        available = is_supported(question, countries, supported)
        mark = "" if available else UNSUPPORTED_MARK.replace("[", "(").replace("] ", ") ")
        left.button(f"{label} — {mark}:blue[{question}]", key=f"presentation_{number}", type="tertiary",
                    on_click=choose_question, args=(group, question))
        opened = f"model_answer_open_{number}"
        right.button(":blue[[모범답변 닫기]]" if st.session_state.get(opened) else ":blue[[모범답변 보기]]",
                     key=f"model_answer_{number}", type="tertiary", on_click=toggle, args=(opened,))

        if st.session_state.get(opened):                              # 저장해 둔 글만 보여 준다 (API·DB 호출 없음)
            with st.container(border=True):
                if available:
                    st.info("공식 자료와 검증 결과를 바탕으로 사전에 작성한 모범답변입니다. 실시간 RAG 실행 결과와는 구분됩니다.")
                    st.markdown(answers[question].replace("~", "\\~"))
                else:                                                 # 저장한 글에도 사용하지 않는 세율이 있어 보이지 않는다
                    st.warning("이 모범답변에는 현재 지원하지 않는 나라의 관세율이 있어 표시하지 않습니다. "
                               "질문을 실행하면 지원 범위 안의 분류 정보만 답합니다.")


def toggle(key: str) -> None:
    st.session_state[key] = not st.session_state.get(key, False)


# supported: 지금 관세율을 지원하는 관세 영역 코드를 돌려주는 함수. 없으면 지원 영역이 없는 것으로 표시한다.
def run_app(title: str, run, supported=None) -> None:
    st.set_page_config(page_title=title, layout="wide")
    st.title(title)
    st.caption("상품 이름과 구성을 평소 말로 물어보세요. HS 번호를 몰라도 됩니다. 관세율은 한국 수입 관세율만 지원합니다. "
               "참고용 정보이며 법적 효력이 없고, 품목분류와 FTA 적용 여부를 확정하지 않습니다.")
    render_intro()
    countries = example_countries()
    territories: set[str] = set()

    if supported:
        try:
            territories = supported()
        except Exception as error:
            logging.getLogger(__name__).warning("지원 범위 확인 실패: %s", type(error).__name__)
            st.warning("지원 범위를 확인하지 못해 관세율 예시를 지원 범위 아님으로 표시합니다.")
    render_presentation_questions(countries, territories)
    left, right = st.columns([1, 3])
    group = left.selectbox("질문 유형", list(EXAMPLE_GROUPS), key="question_group")
    selected = right.selectbox(
        "예시 질문 (고른 뒤 고쳐 써도 됩니다)", ["직접 입력", *EXAMPLE_GROUPS[group]], key="example_question",
        format_func=lambda item: item if item == "직접 입력" or is_supported(item, countries, territories)
        else UNSUPPORTED_MARK + item)

    if selected != st.session_state.get("previous_example"):          # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected
        st.session_state["previous_example"] = selected
    st.text_area("질문", key="question_text", height=100,
                 placeholder="예: 상의와 하의가 든 실내복 세트를 한국으로 수입하면 관세율이 얼마인가요?")
    question = st.session_state.get("question_text", "").strip()
    left, right = st.columns([1, 5])
    answer_clicked = left.button("질문하기", disabled=not question, type="primary")
    search_clicked = right.button("검색만 실행", disabled=not question)

    if search_clicked or answer_clicked:                              # 버튼을 누른 실행에서만 부른다 (중복 호출 방지)
        try:
            with st.status("실행 중입니다") as status:
                started = perf_counter()
                # 단계 이름은 Controller 가 그 단계를 시작할 때 알려 준다
                result = run(question, search_only=search_clicked,
                             progress=lambda step: status.update(label=step))
                st.session_state["result"] = result | {"question": question, "seconds": perf_counter() - started}
                status.update(label="실행 완료", state="complete")
        except Exception as error:
            logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)
            st.session_state["result"] = {"error": type(error).__name__}   # 접속 정보가 섞일 수 있는 메시지는 담지 않는다

    if st.session_state.get("result"):
        render_result(st.session_state["result"])


def render_result(result: dict) -> None:

    if "error" in result:
        st.error(f"실행에 실패했습니다: {result['error']}. 터미널 로그를 확인하세요.")
        return
    status = result["status"]
    {"ANSWERED": st.success, "SEARCH_ONLY": st.info, "WITHHELD": st.warning}[status](STATUS_LABELS[status])
    st.subheader("질문")
    st.text(result["question"])
    answer = result.get("answer", "")

    if status != "WITHHELD":                                         # 보류한 답에는 비교 결론을 먼저 내세우지 않는다
        render_rate_summary(result["documents"], result["hs_candidates"])

    if status != "SEARCH_ONLY":
        st.subheader("답변")
        readable = readable_answer(answer, result["documents"]).replace("~", "\\~")
        conclusion, separator, remainder = readable.partition("\n\n")

        if conclusion and not conclusion.lstrip().startswith(("#", "|", "-")):
            st.info(conclusion, title="핵심 결론")

            if separator and remainder.strip():
                st.markdown(remainder)
        else:
            st.markdown(readable)

    for problem in result["problems"]:
        st.error(f"보류 사유: {problem}")
    render_candidates(result["hs_candidates"])
    render_rate_comparison(result["documents"], result["hs_candidates"])
    render_sources(result["documents"], answer)
    render_graph(result.get("graph"))
    render_restrictions(result.get("restrictions", []))
    render_checks(result["gaps"], result["notices"])
    st.caption(f"실행 시간 {result['seconds']:.1f}초")
    render_details(result, answer)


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


def render_candidates(candidates: list[dict]) -> None:

    if candidates:
        st.subheader("구성품별 분류 후보 (확정 아님)")
        table([{"구성품": item["component"], "HS 번호": dotted(item["hs6"]), "품목명": item["name"],
                "이 번호를 고른 이유": item["reason"]} for item in candidates])


# ==============================================================
# 나라별 관세율 비교표
# 한 행 = 한 나라의 번호 하나. 일반 세율과 협정 세율을 옆으로 놓아 비교한다.
# 한국 세율은 관세청 세율 구분 부호와 공식 명칭 그대로 보여 주고 외국의 일반 세율과 합쳐 "일반 세율"이라고 부르지 않는다.
# ==============================================================
def short_rate(rate: dict) -> str:
    """숫자로 해석된 단순 세율은 숫자만, 나머지는 조건을 보존한 원문."""
    value = rate["value"]

    if rate["form"] == "AD_VALOREM" and value.startswith("종가 ") and value.endswith("%"):
        return value.removeprefix("종가 ")
    return rate["raw"]


def korean_rate_text(rate: dict) -> str:
    """부호와 공식 명칭을 그대로 붙인다. 어느 세율이 적용되는지는 판정하지 않는다."""
    return " ".join(f"{rate['rate_kind']} {rate.get('rate_kind_name') or ''} {short_rate(rate)}".split())


def korean_summary(document: dict, label: str) -> str:
    by_code: dict[str, list[dict]] = {}

    for rate in document["rates"]:
        by_code.setdefault(rate["national_code"], []).append(rate)
    basics = [sorted(korean_rate_text(rate) for rate in rates if rate["rate_kind"] in KOREAN_BASIC_KINDS)
              for rates in by_code.values()]

    if document.get("national_count", 0) > document.get("shown_count", 0) or any(item != basics[0] for item in basics):
        return f"{label}: 세부 번호에 따라 세율이 다릅니다. 아래 표에서 상품에 맞는 번호를 확인하세요."
    others = max(sum(rate["rate_kind"] not in KOREAN_BASIC_KINDS for rate in rates) for rates in by_code.values())
    text = ", ".join(basics[0]) or "A·C 부호의 세율이 조회되지 않았습니다"

    if others:
        text += f". 그 밖의 협정·용도 세율 {others}건은 아래 표에 있으며 적용 조건을 확인해야 합니다"
    return f"{label}: {text}."


def rate_comparison(documents: list[dict], candidates: list[dict]) -> list[dict]:
    components: dict[str, list[str]] = {}

    for item in candidates:
        components.setdefault(item["hs6"], []).append(item["component"])
    rows, agreement_columns = [], []

    for document in (doc for doc in documents if doc["kind"] == "tariff"):
        _, territory, hs6 = document["id"].split(":")
        by_code: dict[str, list[dict]] = {}

        for rate in document["rates"]:
            by_code.setdefault(rate["national_code"], []).append(rate)

        for code, rates in by_code.items():
            columns: dict[str, list[str]] = {}

            for rate in rates:

                if rate["agreement"]:
                    column = AGREEMENT_NAMES.get(rate["agreement"], rate["agreement"])
                    columns.setdefault(column, []).append(short_rate(rate))
                    agreement_columns.append(column)
                elif territory == "KOR":

                    column = KOREAN_COLUMN if rate["rate_kind"] in KOREAN_BASIC_KINDS else KOREAN_OTHER_COLUMN
                    columns.setdefault(column, []).append(korean_rate_text(rate))
                elif rate["rate_kind"] in GENERAL_KINDS:
                    columns.setdefault("일반 세율", []).append(GENERAL_KINDS[rate["rate_kind"]] + short_rate(rate))
            rows.append({"품목": ", ".join(components.get(hs6, [])) or dotted(hs6),
                         "나라": document.get("territory_name", territory), "그 나라 번호": code,
                         "번호의 품목명": rates[0].get("national_name", "")[:40],
                         **{name: " / ".join(dict.fromkeys(values)) for name, values in columns.items()}})
    names = ["품목", "나라", "그 나라 번호", "번호의 품목명"]
    names += [name for name in ("일반 세율", KOREAN_COLUMN, KOREAN_OTHER_COLUMN) if any(name in row for row in rows)]
    names += list(dict.fromkeys(agreement_columns))
    return [{name: row.get(name, "-") for name in names} for row in rows]


# ==============================================================
# 관세율 한눈에 보기
# 답변 문장(LLM)은 세율을 말하지 않으므로, "어느 쪽이 낮은가"는 SQL 조회값으로 코드가 계산한다.
# 숫자 하나로 확정할 수 없는 표기(조건부·복합, 번호마다 다른 값)는 비교하지 않고 표를 보라고 안내한다.
# ==============================================================
def percent_of(rate: dict) -> Decimal | None:

    if rate["form"] == "AD_VALOREM" and (match := SIMPLE_PERCENT.fullmatch(rate["value"])):
        return Decimal(match.group(1))

    # 괄호 하나로 끝나는 Free 목록에 KR 이 있을 때만 0. "Free (...) 25% (KR)" 는 여기에 걸리지 않는다.
    if rate["agreement"] == "KORUS" and (match := US_FREE_LIST.fullmatch(rate["raw"].strip())):

        if "KR" in [name.strip() for name in match.group(1).split(",")]:
            return Decimal(0)
    return None


def percent_text(value: Decimal) -> str:
    return f"{value.normalize():f}%"


def compared_rates(rates: list[dict]) -> tuple[Decimal | None, dict[str, Decimal], list[str]]:
    """한 국가 번호의 (일반 세율, {협정 이름: 세율}, 숫자로 비교할 수 없는 협정 이름)."""
    general = next((rate for kind in ("MFN", "BASE") for rate in rates
                    if not rate["agreement"] and rate["rate_kind"] == kind), None)
    agreements, unclear = {}, []

    for rate in rates:

        if not rate["agreement"]:
            continue
        name = AGREEMENT_NAMES.get(rate["agreement"], rate["agreement"])

        if (value := percent_of(rate)) is None:
            unclear.append(name)
        else:
            agreements[name] = value
    return (percent_of(general) if general else None), agreements, unclear


def rate_sentence(general: Decimal, agreements: dict[str, Decimal], unclear: list[str]) -> str:
    listed = " · ".join([f"일반 {percent_text(general)}",
                         *(f"{name} {percent_text(value)}" for name, value in agreements.items())])
    skipped = f" {'·'.join(unclear)} 세율은 조건이 붙은 표기라 비교에서 뺐으니 아래 표를 확인하세요." if unclear else ""

    if not agreements:
        return f"{listed}." + (skipped or " 이 자료에는 비교할 협정 세율이 없습니다.")
    lowest = min(agreements.values())

    if lowest < general:
        names = "·".join(name for name, value in agreements.items() if value == lowest)
        meaning = f"원산지 조건을 갖추면 {names}({percent_text(lowest)})가 가장 낮습니다."
    else:
        meaning = f"협정을 이용해도 일반 세율({percent_text(general)})보다 낮아지지 않습니다."
    higher = [name for name, value in agreements.items() if value > general]

    if higher:
        meaning += f" {'·'.join(higher)} 세율은 일반 세율보다 높습니다."
    return f"{listed}. {meaning}{skipped}"


def rate_summary(documents: list[dict], candidates: list[dict]) -> list[str]:
    components: dict[str, list[str]] = {}

    for item in candidates:
        components.setdefault(item["hs6"], []).append(item["component"])
    lines: list[str] = []
    generals: dict[str, list[tuple[str, Decimal | None]]] = {}
    bests: dict[str, list[tuple[str, Decimal | None]]] = {}                # 협정까지 이용했을 때 가장 낮은 값

    for document in (doc for doc in documents if doc["kind"] == "tariff"):
        _, territory, hs6 = document["id"].split(":")

        if territory == "KOR":                                       # 한국 부호는 외국 분류와 합치지 않고 그대로 보여 준다
            lines.append(korean_summary(document, f"{document.get('territory_name', territory)} · "
                                        f"{', '.join(components.get(hs6, [])) or '품목'}({dotted(hs6)})"))
            continue
        by_code: dict[str, list[dict]] = {}

        for rate in document["rates"]:
            by_code.setdefault(rate["national_code"], []).append(rate)
        country = document.get("territory_name", territory)
        label = f"{country} · {', '.join(components.get(hs6, [])) or '품목'}({dotted(hs6)})"
        results = [compared_rates(rates) for rates in by_code.values()]
        general = best = None

        if document.get("national_count", 0) > document.get("shown_count", 0):
            text = "해당하는 번호가 많아 일부만 조회했습니다. 상품에 맞는 번호를 먼저 확인해야 합니다."
        elif any(result != results[0] for result in results):
            text = "그 나라의 세부 번호에 따라 세율이 다릅니다. 아래 표에서 상품에 맞는 번호를 확인하세요."
        elif any(rate["rate_kind"] == "PROVISIONAL" for rate in document["rates"]):
            text = "잠정 세율이 함께 있어 자동으로 비교하지 않았습니다. 아래 표를 확인하세요."
        elif results[0][0] is None:
            text = "일반 세율에 조건이 붙어 있어 자동으로 비교하지 않았습니다. 아래 표의 원문을 확인하세요."
        else:
            general, agreements, unclear = results[0]
            best = None if unclear else min([general, *agreements.values()])
            text = rate_sentence(general, agreements, unclear)
        lines.append(f"{label}: {text}")
        generals.setdefault(hs6, []).append((country, general))
        bests.setdefault(hs6, []).append((country, best))
    return [*country_order(generals, "일반 세율이 낮은 순서"),
            *country_order(bests, "원산지 조건을 갖춰 가장 낮은 세율을 적용받는 경우의 순서"), *lines]


def country_order(by_code: dict[str, list[tuple[str, Decimal | None]]], title: str) -> list[str]:
    """모든 나라의 값이 확인된 번호만 나라끼리 순서를 말한다."""
    return [f"{dotted(hs6)} {title}: " + ", ".join(
                f"{country} {percent_text(value)}" for country, value in sorted(values, key=lambda item: item[1]))
            for hs6, values in by_code.items() if len(values) > 1 and all(value is not None for _, value in values)]


def render_rate_summary(documents: list[dict], candidates: list[dict]) -> None:

    if lines := rate_summary(documents, candidates):
        st.subheader("관세율 한눈에 보기")
        st.markdown("\n".join(f"- {line}" for line in lines).replace("~", "\\~"))
        st.caption("조회한 관세율 자료를 프로그램이 비교한 것입니다. 품목번호가 후보이므로 세율도 확정값이 아닙니다.")


def render_rate_comparison(documents: list[dict], candidates: list[dict]) -> None:
    rows = rate_comparison(documents, candidates)

    if not rows:
        return
    st.subheader("조회된 나라별 관세율 비교")
    st.caption("검색된 후보의 원천 자료를 보여 줍니다. 답변에서 실제 상품에 적용된다고 확정한 결과는 아닙니다.")
    table(rows)

    for document in (doc for doc in documents if doc["kind"] == "tariff"):

        if document.get("national_count", 0) > document.get("shown_count", 0):
            st.caption(f"{source_label(document)}: 그 나라의 번호 {document['national_count']}개 중 "
                       f"{document['shown_count']}개만 보여 줍니다. 상품의 세부 사양으로 번호를 확인해야 합니다.")
    bases = dict.fromkeys(f"{doc.get('territory_name', '')} {doc['basis']}".strip()
                          for doc in documents if doc["kind"] == "tariff" and doc.get("basis"))
    # 원천 자료 기준일과 유효기간 안내는 아래 "확인하지 못한 것·유의사항"에서 한 번만 알린다 (여기서 반복하지 않는다).
    st.caption((f"원천 표기: {', '.join(bases)}. " if bases else "")
               + ("협정 세율은 한국산이라는 원산지 기준과 증빙을 갖춰야 적용될 수 있습니다. "
                  if any(doc["kind"] == "tariff" and doc["id"].split(":")[1] != "KOR" for doc in documents) else
                  "세율 구분마다 원산지·용도 같은 적용 조건이 다릅니다. ")
               + "'-'는 해당 자료가 없다는 뜻입니다.")


def render_sources(documents: list[dict], answer: str) -> None:
    """답변에 인용되었거나 세율 비교표에 실제 표시된 자료를 보여 준다."""
    cited = [doc for doc in documents if f"{doc['id']}]" in answer or doc["kind"] == "tariff"]
    shown = cited or documents

    if not shown:
        return
    st.subheader("답변과 조회표의 공식 출처" if cited else "검색한 공식 자료")

    for doc in shown:
        link = f" · [공식 원문 열기]({doc['source']['url']})" if doc["source"]["url"] else ""
        name = source_label(doc)

        if doc["kind"] == "case":
            line = f"{name} — 관세청 품목분류 변경고시, {doc['locator']} · {' '.join(doc['decision']['item_name'].split())[:50]}"
        elif doc["kind"] == "rule":
            line = f"{name} — 관세법 별표 관세율표, {doc['locator']}"
        else:
            line = f"{name} — {doc['source']['title']}, 원천 파일 {doc['locator']}"
        st.markdown(f"- {line.replace('~', chr(92) + '~')}{link}")


# 정책으로 제한한 자료는 "조회 결과 없음"과 구분해 따로 알린다
def render_restrictions(restrictions: list[dict]) -> None:

    if restrictions:
        st.subheader("지원하지 않는 자료")
        st.warning("\n".join(f"- {item['message']}" for item in restrictions))


def render_checks(gaps: list[str], notices: list[str]) -> None:

    if gaps or notices:
        st.subheader("더 확인할 것")
        st.markdown("\n".join([*(f"- 확인하지 못함: {gap}" for gap in gaps), *(f"- {notice}" for notice in notices)]))


# ==============================================================
# 상세 보기: 근거 추적과 검색 과정 (내부 ID, SQL 결과, 점수)
# ==============================================================
def render_details(result: dict, answer: str) -> None:

    if not result["documents"] and not result["chunk_hits"]:
        return
    st.divider()
    st.subheader("상세 보기")
    evidence, cases, rates, chunks = st.tabs(["근거 원문", "유사 결정 사례", "관세율 SQL 조회 결과", "검색 점수"])

    with evidence:
        render_evidence(result["documents"])

    with cases:
        render_cases(result["documents"], answer)

    with rates:
        render_rates(result["documents"])

    with chunks:
        render_chunks(result)


def render_rates(documents: list[dict]) -> None:
    rows = [{"관세 영역": rate["territory"], "HS": rate["hs6"], "세번": rate["national_code"],
             "세율 종류": rate["rate_kind"], "원문": rate["raw"], "해석": rate["value"], "원천 위치": rate["row"]}
            for doc in documents if doc["kind"] == "tariff" for rate in doc["rates"]]

    if rows:
        table(rows)
    else:
        st.caption("이번 실행에서 조회한 관세율이 없습니다.")


def render_cases(documents: list[dict], answer: str) -> None:
    # 검색에 올라온 것과 답변이 실제로 근거로 든 것을 구분한다
    rows = [{"답변에 인용": "예" if f"{doc['id']}]" in answer else "", "연번": doc["decision"]["entry_no"],
             "품명": doc["decision"]["item_name"], "결정 번호(자동 추출)": ", ".join(doc["decision"]["decided_codes"]),
             "상태": doc["decision"]["status"], "공표일": doc["decision"]["published_on"], "원문 위치": doc["locator"]}
            for doc in documents if doc["kind"] == "case"]

    if rows:
        table(rows)
    else:
        st.caption("이번 실행에서 검색한 결정 사례가 없습니다.")


def render_evidence(documents: list[dict]) -> None:

    for doc in documents:
        with st.expander(f"{source_label(doc)} · {doc['title']} [{doc['id']}]"):
            st.caption(f"출처: {doc['source']['title']} ({doc['source']['provider']}) · {doc['locator']}")

            if doc["source"]["url"]:
                st.markdown(f"[공식 원문 열기]({doc['source']['url']})")
            st.text(doc["text"])


def render_chunks(result: dict) -> None:

    if not result["chunk_hits"]:
        st.caption("이번 실행에서는 문서 검색을 하지 않았습니다.")
        return

    table([{"구분": hit["group"], "최종 순위": hit["final_rank"], "근거로 사용": "예" if hit["used"] else "",
            "위치": hit["unit_locator"],
            "벡터 유사도": None if hit["similarity"] is None else round(hit["similarity"], 4),
            "벡터 순위": hit["vector_rank"], "키워드 순위": hit["keyword_rank"],
            "본문 앞부분": " ".join(hit["chunk_body"].split())[:80]} for hit in result["chunk_hits"]])
