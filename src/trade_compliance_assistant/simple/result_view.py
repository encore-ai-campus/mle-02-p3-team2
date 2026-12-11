"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

제목 아래의 접힌 소개 영역(render_intro)은 고정된 설명이며 DB·API 를 부르지 않습니다.
위에는 사용자가 바로 필요한 것을, 아래 "상세 보기"에는 확인용 정보를 둡니다.
  답변 → 구성품별 분류 후보 → 나라별 관세율 비교 → 공식 출처 → 더 확인할 것
  상세 보기: 근거 원문, 유사 결정 사례(RAG), 관세율 SQL 조회 결과, 검색 점수
"""

import logging
from time import perf_counter

import pandas as pd
import streamlit as st

from .trade_answer_service import AGREEMENT_NAMES, readable_answer, source_label

# 예시 질문. 고른 뒤 입력 칸에서 자유롭게 고쳐 쓸 수 있다.
EXAMPLE_GROUPS = {
    "일상적인 세트상품 분류": [
        "컴퓨터 CPU와 냉각팬을 한 상자에 담아 팔면 따로 분류하나요?",
        "유모차에 씌우는 햇빛가리개와 뒤쪽 커버를 세트로 팔면 각각 분류해야 하나요?",
        "LED 시계와 무선충전기가 한 제품으로 포장돼 있으면 시계인가요, 충전기인가요?",
        "아기가 놀 수도 있고 바닥에 깔 수도 있는 접이식 매트는 어떤 상품으로 분류하나요?",
    ],
    "구성품별 개별 분류": [
        "상의와 하의가 한 벌로 포장된 실내복은 하나의 상품으로 분류하나요?",
        "픽업트럭 위에 캠핑용 캠퍼를 얹어 고정한 차는 차와 캠핑 장비를 따로 분류하나요?",
        "캐러멜을 입힌 팝콘과 초콜릿을 입힌 팝콘은 같은 품목인가요?",
    ],
    "품목분류 판단 기준": [
        "여러 물건을 한 상자에 포장하면 무조건 하나의 품목으로 신고하나요?",
        "세트상품에서 '본질적인 특성'은 어떻게 판단하나요?",
        "조립하지 않은 부품 상태로 수입해도 완성품으로 분류하나요?",
    ],
    "품목분류와 관세율 함께 확인": [
        "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 어떤 품목이고 관세율은 얼마인가요?",
        "상의와 하의가 든 실내복 세트를 베트남에 수출하면 각각 관세율이 얼마인가요?",
        "마이크 달린 블루투스 이어폰을 인도에 수출하면 관세율이 얼마인가요?",
    ],
    "국가별 관세율 비교": [
        "마이크 달린 블루투스 이어폰을 미국과 인도에 수출할 때 관세율을 비교해 주세요.",
        "유모차용 커버 세트를 베트남에 수출할 때 일반 관세율과 한국 FTA 세율은 얼마나 차이 나나요?",
        "유모차용 커버 세트를 중국과 유럽연합에 수출하면 관세율이 어떻게 다른가요?",
    ],
    "판단이 어려운 질문": [
        "유모차용 커버 세트를 태국에 수출하면 관세율이 얼마인가요?",
        "가방을 수출하려는데 관세가 얼마인가요?",
        "휴대폰 모양 장난감에 게임 기능이 있으면 완구인가요, 게임기인가요?",
    ],
    "HS 코드 직접 조회": [
        "HS 330499 화장품을 베트남에 수출할 때 관세율은?",
        "HS 330499 화장품을 한국으로 수입할 때 관세율은?",
    ],
    "전문 산업용 상품": [
        "스퍼터링 타겟과 백킹 플레이트가 일체로 결합된 물품은 어떻게 분류하나요?",
    ],
}
# 소개 영역의 글. 건수와 나라는 DB 적재 결과(docs/DATA_SOURCES.md)이므로 데이터를 다시 적재하면 함께 고친다.
INTRO_TITLE = "이 프로그램은 왜 필요한가요?"
INTRO_BACKGROUND = """
#### 수출입의 첫 관문, 상품 번호 찾기

물건을 수출하거나 수입하려면 상품마다 **HS 코드**(나라끼리 함께 쓰는 상품 분류 번호)를 정해야 하고, 이 번호에 따라 관세가 달라집니다.
그런데 번호의 설명은 어려운 용어로 되어 있고, 공식 결정 사례·분류 규칙·나라별 세율표는 서로 다른 곳에 흩어져 있습니다.

#### 한 상자에 담으면 번호도 하나일까요?

아닙니다. 하나로 분류하기도 하고, 구성품마다 나누기도 합니다. 둘 다 **실제 관세청 결정**입니다.

| | CPU + 냉각팬 세트 | 상의 + 하의 실내복 세트 |
|---|---|---|
| 파는 모습 | 한 상자에 담아 판매 | 한 벌로 포장해 판매 |
| 결정 | **하나의 번호**로 분류 | 상의와 하의를 **따로** 분류 |
| HS 코드 | 8542.31 (CPU 의 번호) | 상의 6109.10<br>하의 6104.62 또는 6108.91 |
| 이유 | 세트의 핵심이 CPU 이기 때문 | 서로 다른 번호의 옷은 세트라도 나누는 규칙이 있기 때문 |
| 근거 | 품목분류 변경고시 연번 57 | 품목분류 변경고시 연번 475 |

#### 그래서 만들었습니다

**HS 코드를 몰라도 됩니다.** 상품 이름, 구성품, 보낼 나라를 평소 말로 물으면 다음을 알려 줍니다.

- 비슷한 상품의 공식 결정 사례
- HS 코드 후보와 그 이유 (하나로 분류하는지, 구성품마다 나누는지)
- 나라별 일반 관세율과 한국 FTA 협정 세율
- 근거가 된 공식 원문. 자료가 없으면 지어내지 않고 답을 보류합니다.

주로 **중소기업의 수출입 담당자**와 **무역을 처음 시작하는 분**을 위한 프로그램입니다.

#### 이렇게 처리합니다
"""
INTRO_STEPS = [
    ("① 질문", "평소 말로 상품과 나라를 묻습니다"),
    ("② 사례 검색", "공식 품목분류 결정과 분류 규칙을 찾습니다"),
    ("③ HS 코드 후보", "찾은 사례를 바탕으로 번호 후보를 고릅니다"),
    ("④ 관세율 조회", "나라를 물었으면 그 번호의 세율을 데이터베이스에서 찾습니다"),
    ("⑤ 답변과 출처", "AI 가 쉬운 말로 답하고 원문 출처를 보여 줍니다"),
]
INTRO_DATA = """
#### 어떤 자료를 쓰나요

| 공식 자료 | 담긴 것 | 쓰는 곳 |
|---|---|---|
| [관세청 품목분류 변경고시](https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593) (제2026-55호 별표) | 실제 품목분류 결정 685건 | 비슷한 사례 찾기 |
| 관세법 별표 [관세율표](http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp) (2022년 말 개정) | 해석에 관한 통칙, 부·류의 주 (분류 규칙) | 판단 이유 설명 |
| 관세청 [HS 부호](https://www.data.go.kr/data/15049722/fileData.do) (2026년) | 번호와 품목 이름 | 번호 후보의 이름 |
| 관세청 [국가별 관세율표](https://www.data.go.kr/data/15051176/fileData.do) (2025년 말) · [한국 관세율표](https://www.data.go.kr/data/15051179/fileData.do) (2026년) | 12곳의 HS 코드와 세율: 한국, 미국, 중국, 일본, 유럽연합, 베트남, 인도, 호주, 싱가포르, 말레이시아, 대만, 멕시코 | 관세율 조회 |
"""
INTRO_LIMITS = """**이 프로그램은 공식 품목분류나 통관 신고를 대신하지 않습니다.**

- 알려 주는 HS 코드는 후보이며, AI 의 설명은 틀릴 수 있습니다. 정확한 분류는 관세청이나 관세사에게 확인하세요.
- 결정 사례는 분류가 바뀐 것을 알린 고시만 담고 있어 없는 상품이 많고, 그 뒤에 다시 바뀌었을 수 있습니다.
- 관세율은 법적 효력이 없는 참고자료입니다. FTA 세율은 원산지 조건과 증빙을 갖춰야 적용됩니다."""
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류"}
GENERAL_KINDS = {"MFN": "", "BASE": "기본 "}                                # 일반 세율로 보여 줄 수 있는 종류
RATE_TEXT_LIMIT = 60


def table(rows: list[dict], **options) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)


def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:]}"


def render_intro() -> None:

    with st.expander(INTRO_TITLE, expanded=False):
        st.markdown(INTRO_BACKGROUND, unsafe_allow_html=True)               # 표 칸의 줄바꿈(<br>)에 필요. 고정 문구만 넣는다

        for column, (name, text) in zip(st.columns(len(INTRO_STEPS)), INTRO_STEPS):

            with column.container(border=True, height="stretch"):
                st.markdown(f"**{name}**")
                st.caption(text)
        st.markdown(INTRO_DATA)
        st.warning(INTRO_LIMITS)


def run_app(title: str, run) -> None:
    st.set_page_config(page_title=title, layout="wide")
    st.title(title)
    st.caption("상품 이름과 구성, 보낼 나라를 평소 말로 물어보세요. HS 번호를 몰라도 됩니다. "
               "참고용 정보이며 법적 효력이 없고, 품목분류와 FTA 적용 여부를 확정하지 않습니다.")
    render_intro()
    left, right = st.columns([1, 3])
    group = left.selectbox("질문 유형", list(EXAMPLE_GROUPS))
    selected = right.selectbox("예시 질문 (고른 뒤 고쳐 써도 됩니다)", ["직접 입력", *EXAMPLE_GROUPS[group]])

    if selected != st.session_state.get("previous_example"):          # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected
        st.session_state["previous_example"] = selected
    st.text_area("질문", key="question_text", height=100,
                 placeholder="예: 상의와 하의가 든 실내복 세트를 베트남에 수출하면 관세가 얼마인가요?")
    question = st.session_state.get("question_text", "").strip()
    left, right = st.columns([1, 5])
    answer_clicked = left.button("질문하기", disabled=not question, type="primary")
    search_clicked = right.button("검색만 실행", disabled=not question)

    if search_clicked or answer_clicked:                              # 버튼을 누른 실행에서만 부른다 (중복 호출 방지)
        try:
            with st.spinner("실행 중입니다. 첫 실행은 자료를 읽느라 더 걸립니다."):
                started = perf_counter()
                result = run(question, search_only=search_clicked)
                st.session_state["result"] = result | {"question": question, "seconds": perf_counter() - started}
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

    if status != "SEARCH_ONLY":
        st.subheader("답변")
        # 날짜 범위의 ~ 가 취소선이 되지 않게 한다
        st.markdown(readable_answer(answer, result["documents"]).replace("~", "\\~"))

    for problem in result["problems"]:
        st.error(f"보류 사유: {problem}")
    render_candidates(result["hs_candidates"])
    render_rate_comparison(result["documents"], result["hs_candidates"])
    render_sources(result["documents"], answer)
    render_checks(result["gaps"], result["notices"])
    st.caption(f"실행 시간 {result['seconds']:.1f}초")
    render_details(result, answer)


def render_candidates(candidates: list[dict]) -> None:

    if candidates:
        st.subheader("구성품별 분류 후보 (확정 아님)")
        table([{"구성품": item["component"], "HS 번호": dotted(item["hs6"]), "품목명": item["name"],
                "이 번호를 고른 이유": item["reason"]} for item in candidates])


# ==============================================================
# 나라별 관세율 비교표
# 한 행 = 한 나라의 번호 하나. 일반 세율과 협정 세율을 옆으로 놓아 비교한다.
# 한국 세율은 구분 부호의 뜻을 모르므로 "일반 세율"이라고 부르지 않고 부호 그대로 보여 준다.
# ==============================================================
def short_rate(rate: dict) -> str:
    """숫자로 해석된 단순 세율은 숫자만, 나머지는 원문 앞부분."""
    value = rate["value"]

    if rate["form"] == "AD_VALOREM" and value.startswith("종가 ") and value.endswith("%"):
        return value.removeprefix("종가 ")
    raw = rate["raw"]
    return raw if len(raw) <= RATE_TEXT_LIMIT else raw[:RATE_TEXT_LIMIT] + "…"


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

                    if rate["rate_kind"] in ("A", "C"):
                        columns.setdefault("한국 부호별 (뜻 미확인)", []).append(f"{rate['rate_kind']} {short_rate(rate)}")
                elif rate["rate_kind"] in GENERAL_KINDS:
                    columns.setdefault("일반 세율", []).append(GENERAL_KINDS[rate["rate_kind"]] + short_rate(rate))
            rows.append({"품목": ", ".join(components.get(hs6, [])) or dotted(hs6),
                         "나라": document.get("territory_name", territory), "그 나라 번호": code,
                         "번호의 품목명": rates[0].get("national_name", "")[:40],
                         **{name: " / ".join(dict.fromkeys(values)) for name, values in columns.items()}})
    names = ["품목", "나라", "그 나라 번호", "번호의 품목명"]
    names += [name for name in ("일반 세율", "한국 부호별 (뜻 미확인)") if any(name in row for row in rows)]
    names += list(dict.fromkeys(agreement_columns))
    return [{name: row.get(name, "-") for name in names} for row in rows]


def render_rate_comparison(documents: list[dict], candidates: list[dict]) -> None:
    rows = rate_comparison(documents, candidates)

    if not rows:
        return
    st.subheader("나라별 관세율 비교")
    table(rows)

    for document in (doc for doc in documents if doc["kind"] == "tariff"):

        if document.get("national_count", 0) > document.get("shown_count", 0):
            st.caption(f"{source_label(document)}: 그 나라의 번호 {document['national_count']}개 중 "
                       f"{document['shown_count']}개만 보여 줍니다. 상품의 세부 사양으로 번호를 확인해야 합니다.")
    bases = dict.fromkeys(f"{doc.get('territory_name', '')} {doc['basis']}".strip()
                          for doc in documents if doc["kind"] == "tariff" and doc.get("basis"))
    st.caption((f"기준 표기: {', '.join(bases)}. " if bases else "세율의 기준 시점은 원천에서 확인되지 않습니다. ")
               + "협정 세율은 한국산이라는 원산지 기준과 증빙을 갖춰야 적용될 수 있습니다. '-'는 해당 자료가 없다는 뜻입니다.")


def render_sources(documents: list[dict], answer: str) -> None:
    """답변이 실제로 근거로 든 것을 먼저 보여 준다. 답변이 없으면(검색만 실행) 전부 보여 준다."""
    cited = [doc for doc in documents if f"{doc['id']}]" in answer]
    shown = cited or documents

    if not shown:
        return
    st.subheader("공식 출처" if cited else "검색한 공식 자료")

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

    if result["reranking_skipped"]:
        st.warning("재순위화를 수행하지 못해 RRF 순위를 사용했습니다.")
    table([{"구분": hit["group"], "최종 순위": hit["final_rank"], "근거로 사용": "예" if hit["used"] else "",
            "위치": hit["unit_locator"],
            "벡터 유사도": None if hit["similarity"] is None else round(hit["similarity"], 4),
            "벡터 순위": hit["vector_rank"], "키워드 순위": hit["keyword_rank"],
            "본문 앞부분": " ".join(hit["chunk_body"].split())[:80]} for hit in result["chunk_hits"]])
