"""실행 결과 한 건을 Streamlit 화면에 표시합니다.

제목 아래의 접힌 소개 영역(render_intro)은 고정된 설명이며 DB·API 를 부르지 않습니다.
화면 예시와 모범답변 가운데 지금 관세율을 지원하지 않는 나라의 것은 지우지 않고 "지원 범위 아님" 으로 구분합니다.
지원 범위는 데이터 사용 정책에서 읽습니다 (읽지 못하면 지원하지 않는 것으로 봅니다).
위에는 사용자가 바로 필요한 것을, 아래 "상세 보기"에는 확인용 정보를 둡니다.
  관세율 한눈에 보기(세율을 조회한 경우) → 답변 → 구성품별 분류 후보 → 나라별 관세율 비교 → 공식 출처 → 더 확인할 것
  상세 보기: 근거 원문, 유사 결정 사례(RAG), 관세율 SQL 조회 결과, 검색 점수
"""

from dataclasses import dataclass                                                                                        # 화면 질문 요청 값을 담는 데이터 클래스
import hashlib                                                                                                           # 위젯 키에 붙일 결과 지문
import json                                                                                                              # 검증 예시와 저장된 모범 답변을 로컬 JSON에서 읽음
import logging                                                                                                           # 화면과 지원 범위 조회 실패의 예외 타입을 터미널에 기록
import re                                                                                                                # 세율 표현 중 단일 숫자로 해석 가능한 패턴 식별
from decimal import Decimal                                                                                              # 세율을 부동소수점 근사 없이 비교하고 포맷
from pathlib import Path                                                                                                 # 모듈 파일을 기준으로 예시·모범답변 파일을 찾음
from time import perf_counter                                                                                            # 사용자가 버튼을 누른 뒤 결과를 받을 때까지 경과 시간 측정

import pandas as pd                                                                                                      # 행 dict를 Streamlit 표에 넣을 DataFrame으로 변환
import streamlit as st                                                                                                   # 위젯·콜백·세션 상태·결과 화면 렌더링

from ..service.trade_answer_service import AGREEMENT_NAMES, readable_answer, source_label                                # 협정 표시 이름과 답변·출처 인용 표기 변환
from ..model.agent_state_model import DataRestriction                                                                    # 데이터 사용 제한 자료형
from ..model.evidence_model import EvidenceDocument, TariffDocument, TariffRateLine                                      # 근거 문서·관세율 한 줄 자료형
from ..model.search_model import HsCandidate                                                                             # 구성품별 HS 후보 자료형
from ..model.graph_model import GraphTrace                                                                               # 그래프 탐색 결과 자료형
from ..model.trade_result_model import ScreenResult, TradeResult                                                         # Controller 결과와 화면 저장 결과 자료형
from ..model.rule_model import ChoiceAnswers, RulePath                                                                   # 규정 단계 결과와 사용자 답
from ..service.trade_evidence_grade_service import ADVANCE_RULING, GRADE_LABELS                                          # 근거 등급 이름과 사전심사 안내
from ..service.trade_rule_navigation_service import chapter_checks, merged_choices, rule_navigation_enabled, tidy_choices, without_choices  # 사용자 답 잇기·빼기·류 확인 고르기
from ..config import DATA_SOURCE_NOTICE, DATA_SOURCE_TITLE, RULE_MAX_FACTS, RULE_MAX_FOLLOWUPS                           # 화면에 표시할 데이터 출처·이용 조건

# 예시 질문. 고른 뒤 입력 칸에서 자유롭게 고쳐 쓸 수 있다.
EXAMPLE_GROUPS = {                                                                                                       # Streamlit 질문 유형 선택 위젯에 표시할 예시 질문을 유형별로 보관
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
MODEL_ANSWERS_PATH = Path(__file__).resolve().parents[2] / "docs" / "MODEL_ANSWERS.json"                                 # 현재 화면 모듈 기준으로 공개용 모범답변 JSON 경로 계산
# 예시 질문의 도착 관세 영역 (검증 기록의 countries)
SCREEN_EXAMPLES_PATH = MODEL_ANSWERS_PATH.with_name("SCREEN_EXAMPLES.json")                                              # 같은 docs 폴더에서 질문별 도착국가 검증 파일 지정
UNSUPPORTED_MARK = "[관세율 지원 범위 아님] "                                                                                     # 현재 지원하지 않는 관세 영역이 포함된 예시 표식
# 발표용 대표 질문: (화면 이름, 질문 유형, 질문). 질문과 유형은 EXAMPLE_GROUPS 에 있는 것만 쓴다.
PRESENTATION_QUESTIONS = [                                                                                               # 발표 흐름에서 설명할 대표 질문만 유형·라벨과 함께 별도 지정
    ("① 품목분류 확인 (1홉)", "일상적인 세트상품 분류",
     "TV에 연결하는 사운드바와 서브우퍼를 한 상자에 담아 팔면 각각 분류해야 하나요?"),
    ("② 품목분류 및 관세율 확인 (2홉)", "품목분류와 관세율 함께 확인",
     "팥앙금으로 만든 양갱을 중국에 수출하면 어떤 상품으로 분류되고 관세율은 얼마인가요?"),
    ("③ 관세율 비교 (2홉)", "상품끼리 관세율 비교",
     "소파에 까는 면 매트와 합성섬유 매트를 미국에 수출하면 관세율이 서로 다른가요?"),
]
# 소개 영역의 글. 출처·이용 조건·건수는 config.py 의 DATA_SOURCE_NOTICE 에서 관리한다.
INTRO_TITLE = "이 프로그램은 왜 필요한가요?"                                                                                         # 소개 영역을 접고 펼치는 Streamlit expander 제목
NOTICE_URL = "https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593"                                                   # 품목분류 변경고시 별표 (연번 전체가 담긴 파일)
INTRO_BACKGROUND = """
해외에 상품을 판매하려면 상품의 분류 번호(HS 코드)와 관세율을 알아야 합니다.
여러 상품을 한 상자에 담아도 어떤 것은 하나로, 어떤 것은 각각 따로 분류합니다.
분류 방법에 따라 관세도 달라질 수 있습니다.
"""  # 서비스가 해결하려는 품목분류·관세 질문의 배경 설명
INTRO_CASE_DETAILS = """
**사례의 세부 내용**

- 연번 57: CPU와 냉각팬 세트는 CPU의 역할을 기준으로 하나로 분류한 사례입니다. 사례의 품목번호는 8542.31입니다.
- 연번 475: 실내복 상의는 6109.10, 하의는 형태에 따라 6104.62 또는 6108.91로 각각 분류한 사례입니다. 서로 다른 번호에 해당하는 의류에 적용되는 규정을 따랐습니다.
"""  # 현재 화면에 고지하는 데이터 적재 시점·범위·공식 출처
INTRO_LIMITS = """**이 프로그램은 공식 품목분류나 통관 신고를 대신하지 않습니다.**

- 알려 주는 HS 코드는 후보이며, AI 의 설명은 틀릴 수 있습니다. 정확한 분류는 관세청이나 관세사에게 확인하세요.
- 결정 사례는 분류가 바뀐 것을 알린 고시만 담고 있어 없는 상품이 많고, 그 뒤에 다시 바뀌었을 수 있습니다.
- 관세율은 법적 효력이 없는 참고자료입니다. 자료의 기준일과 실제 적용 시점의 세율을 확인하세요.
- FTA 세율은 원산지 조건과 증빙을 갖춰야 적용됩니다. 수집한 국가·관세 영역과 사례의 범위에는 한계가 있습니다."""  # 모델 답변과 관세 자료를 법적 확정 정보로 오인하지 않도록 한계 안내를 저장
STATUS_LABELS = {"ANSWERED": "정상 응답", "SEARCH_ONLY": "검색만 실행", "WITHHELD": "응답 보류"}                                      # Workflow의 종료 상태를 사용자용 한글 제목으로 변환
KOREAN_COLUMN = "한국 관세율구분 부호별"                                                                                           # 한국 관세청 부호(A·C)의 세율 열
KOREAN_OTHER_COLUMN = "한국 그 밖의 세율 구분"                                                                                    # 협정·용도 등 A·C 이외 부호의 세율 열
KOREAN_BASIC_KINDS = ("A", "C")                                                                                          # 한국 공식 부호 중 기본 세율 요약으로 묶는 유형
GENERAL_KINDS = {"MFN": "", "BASE": "기본 "}                                                                               # 일반 세율로 보여 줄 수 있는 종류
SIMPLE_PERCENT = re.compile(r"종가 (\d+(?:\.\d+)?)%")                                                                      # 단일 종가세 값만 수치 비교에 쓰기 위한 형식 검사
US_FREE_LIST = re.compile(r"Free \(([^()]*)\)")                                                                          # 미국 특혜 칸: 괄호 안 나라만 무관세


# ==============================================================
# 화면용 행 dict 목록을 DataFrame으로 바꾸고 전달받은 표시 옵션으로 표를 그림
# ==============================================================
def table(rows: list[dict[str, object]], **options: object) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **options)                                        # **options로 표의 선택 표시 옵션을 이름 있는 인자로 넘김


# ==============================================================
# HS 코드 문자열을 앞 네 자리와 나머지로 슬라이스해 가독성 높은 표기로 반환
# ==============================================================
def dotted(hs6: str) -> str:
    return f"{hs6[:4]}.{hs6[4:]}"                                                                                        # 6자리 숫자 문자열에 네 자리 뒤 점을 넣어 화면 표기


# ==============================================================
# 소개 카드에 공식 원문 URL과 예시 질문을 선택하는 버튼을 제공
# ==============================================================
def render_case_links(number: int) -> None:
    """소개 사례 카드의 공식 결정 원문 링크와 사례 질문 링크."""
    group = "일상적인 세트상품 분류"                                                                                               # 선택한 질문 유형을 다음 예시 목록을 고르는 키로 사용
    question = EXAMPLE_GROUPS[group][(0, 2)[number]]                                                                     # 위젯 키에 연결된 문자열에서 공백을 제거해 실행 입력 준비
    st.markdown(f"[공식 결정 원문 보기]({NOTICE_URL})")                                                                          # 관세청 변경고시 별표 원문 링크를 소개 카드에 표시
    st.button(":blue[이 사례 질문하기]", key=f"case_question_{number}", type="tertiary",                                        # 클릭 시 콜백을 예약하고 Streamlit 재실행에서 선택 상태를 갱신
              on_click=choose_question, args=(group, question))                                                          # 클릭 시 입력만 채우도록 콜백과 값을 등록


# ==============================================================
# 자료 범위와 결정 사례·출처를 접을 수 있는 소개 영역에 표시
# ==============================================================
def render_intro() -> None:

    with st.expander(INTRO_TITLE, expanded=False):                                                                       # 소개 내용은 접힌 상태로 시작하며 사용자 선택 시 펼침
        st.markdown(INTRO_BACKGROUND)                                                                                    # 서비스 목적과 기본 사용 맥락 표시
        st.markdown("**실제 관세청 결정 사례** · 비슷한 상품이라도 구성과 용도에 따라 결과가 달라질 수 있습니다.")                                           # 두 화면 예시가 실제 공식 결정 사례라는 점을 소개
        left, right = st.columns(2)                                                                                      # 결정 사례 카드 두 개를 같은 폭의 열에 배치

        with left.container(border=True):                                                                                # CPU 세트 사례를 테두리 카드에 묶음
            st.markdown("🖥️ **CPU와 냉각팬 세트**  \n하나로 분류")                                                                  # 단일 분류 사례의 결론을 카드 제목으로 강조
            st.caption("공식 결정 사례 연번 57")                                                                                 # 출처를 연결할 관세청 고시 연번 표시
            render_case_links(0)                                                                                         # 해당 사례의 원문 링크와 실행용 질문 버튼 생성

        with right.container(border=True):                                                                               # 의류 세트 사례를 별도 카드로 구분
            st.markdown("👕 **상의와 하의 실내복 세트**  \n각각 따로 분류")                                                               # 품목별 분류 사례의 결론을 카드 제목으로 표시
            st.caption("공식 결정 사례 연번 475")                                                                                # 원문 확인을 위한 공식 결정 연번 표시
            render_case_links(1)                                                                                         # 사례 원문 링크와 해당 질문 입력 콜백 등록
        st.markdown("**이 프로그램이 알려주는 것**  \n"                                                                             # 소개 카드에서 제공 기능을 짧은 목록으로 표시
                    "📦 하나로 분류할지, 각각 나눌지  ·  🔎 품목분류 번호 후보  \n"
                    "🌐 한국 수입 관세율  ·  🤝 FTA로 관세를 줄일 가능성  ·  📄 판단에 사용한 공식 자료")
        st.info("HS 코드를 몰라도 됩니다. 상품 이름과 구성품을 알려주세요. 관세율은 한국으로 수입하는 경우를 지원합니다.")                                          # 필요한 질문 입력과 한국 수입 관세율 지원 범위를 알림
        st.caption("중소기업 수출입 담당자와 무역 초보자를 위한 프로그램입니다.")                                                                  # 주 사용자를 소개 영역에서 명시
        st.caption("상품 질문 → 분류 사례 찾기 → 관세율 확인 → 쉬운 답변")                                                                  # 화면의 대표적인 처리 순서를 간단히 표시
        st.caption("이 프로그램은 공식 품목분류나 통관 신고를 대신하지 않는 참고용 서비스입니다.")                                                        # AI 응답이 법적 결정을 대신하지 않음을 안내

    with st.expander(DATA_SOURCE_TITLE, expanded=False):                                                                  # 사용자가 필요할 때 출처와 데이터 한계를 확인하도록 별도 영역 제공
        st.markdown(DATA_SOURCE_NOTICE)                                                                                  # 실제 사용 자료·이용 조건·지원 범위를 표시
        st.markdown(INTRO_CASE_DETAILS)                                                                                  # 소개 카드의 결정 사례 설명
        st.warning(INTRO_LIMITS)                                                                                         # 자료 및 서비스의 이용 한계를 별도 경고로 표시


# ==============================================================
# 검증 예시 JSON에서 질문별 수입 관세 영역 목록을 읽어 화면 상태 표시용 dict 반환
# ==============================================================
def example_countries() -> dict[str, list[str]]:
    record = json.loads(SCREEN_EXAMPLES_PATH.read_text(encoding="utf-8"))                                                # 질문 예시의 관세 영역 목록을 담은 로컬 JSON 파싱
    return {item["question"]: item["countries"] for item in record["examples"]}                                          # 질문 문장으로 도착 영역 목록을 조회할 사전 반환


# ==============================================================
# 기록된 질문의 관세 영역이 현재 지원 집합에 모두 들어있는지 확인
# ==============================================================
def is_supported(question: str, countries: dict[str, list[str]], supported: set[str]) -> bool:
    """질문이 묻는 관세 영역을 모두 지원하는지. 기록에 없는 질문은 확인할 수 없어 지원하지 않는 것으로 본다."""
    return question in countries and set(countries[question]) <= supported                                               # 등록 질문이며 요청한 모든 영역이 지원 집합에 포함될 때만 True


# ==============================================================
# 버튼 콜백이 대표 질문을 타입·예시·입력 위젯에 반영하고 이전 결과를 비움
# ==============================================================
def choose_question(group: str, question: str) -> None:
    """대표 질문을 누르면 유형·예시·입력 칸을 맞추고 이전 결과를 지운다. 실행은 하지 않는다."""
    st.session_state.update(question_group=group, example_question=question,                                             # 위젯 키에 연결된 세션 값을 한 번에 갱신해 다음 화면 실행에 전달
                            previous_example=question, question_text=question)
    st.session_state.pop("result", None)                                                                                 # 질문이 바뀌면 이전 질문의 답변이 새 질문에 붙지 않도록 제거


# ==============================================================
# 대표 질문 선택과 저장된 모범답변을 별도 버튼으로 제공
# 모범답변 펼침 여부는 질문별 키로 저장하고 현재 지원 범위에 맞을 때만 내용을 표시한다.
# ==============================================================
def render_presentation_questions(countries: dict[str, list[str]], supported: set[str]) -> None:
    st.markdown("**발표용 대표 질문** · 누르면 아래 입력 칸에 채워집니다. '질문하기'를 눌러야 실행합니다.")                                                # 대표 질문 버튼이 실행을 직접 일으키지 않는다는 안내

    answers = json.loads(MODEL_ANSWERS_PATH.read_text(encoding="utf-8"))["answers"]                                      # 이미 작성해 둔 모범답변의 질문별 매핑

    for number, (label, group, question) in enumerate(PRESENTATION_QUESTIONS):                                           # 표시 번호와 함께 준비된 발표 질문을 차례로 화면에 배치
        left, right = st.columns([5, 1])                                                                                 # 질문 버튼과 모범답변 접기 버튼의 폭을 분리
        # on_click 은 다음 재실행 전에 불리므로, 아래 선택 칸을 그리기 전에 값을 바꿀 수 있다
        available = is_supported(question, countries, supported)                                                         # 현재 허용 영역만 해당 질문의 모범답변 표시 대상으로 판단
        mark = "" if available else UNSUPPORTED_MARK.replace("[", "(").replace("] ", ") ")                               # 미지원 표시는 남기되 버튼의 Markdown 대괄호 중첩을 방지
        left.button(f"{label} — {mark}:blue[{question}]", key=f"presentation_{number}", type="tertiary",                 # 선택 버튼에는 지원 범위 상태를 표시하고 콜백만 등록
                    on_click=choose_question, args=(group, question))                                                    # 클릭은 콜백에 질문을 전달해 위젯 상태만 채움
        opened = f"model_answer_open_{number}"                                                                           # 다른 대표 질문과 상태가 섞이지 않도록 번호로 키를 구분
        right.button(":blue[[모범답변 닫기]]" if st.session_state.get(opened) else ":blue[[모범답변 보기]]",                         # 현재 세션의 펼침 상태에 따라 버튼 문구를 바꾸고 토글 콜백 연결
                     key=f"model_answer_{number}", type="tertiary", on_click=toggle, args=(opened,))                     # 해당 질문 번호의 펼침 상태만 전환하는 콜백을 연결

        if st.session_state.get(opened):                                                                                 # 저장해 둔 글만 보여 준다 (API·DB 호출 없음)

            with st.container(border=True):                                                                              # 모범답변을 열었을 때만 별도 테두리 컨테이너에 표시

                if available:                                                                                            # 현재 지원 영역만 포함한 대표 질문의 모범답변 표시
                    st.info("공식 자료와 검증 결과를 바탕으로 사전에 작성한 모범답변입니다. 실시간 RAG 실행 결과와는 구분됩니다.")                                # 사전 작성 답변이며 실시간 검색 결과가 아님을 표시
                    st.markdown(answers[question].replace("~", "\\~"))                                                   # 물결표가 Markdown 취소선으로 해석되지 않게 이스케이프
                else:                                                                                                    # 저장한 글에도 사용하지 않는 세율이 있어 보이지 않는다
                    st.warning("이 모범답변에는 현재 지원하지 않는 나라의 관세율이 있어 표시하지 않습니다. "                                             # 예시 질문의 국가가 현행 지원 범위 밖이면 미리 작성한 답변을 감춤
                               "질문을 실행하면 지원 범위 안의 분류 정보만 답합니다.")                                                         # 저장 답변 자체는 숨기고 실행 시 제공 가능한 범위를 안내


# ==============================================================
# session_state의 질문별 답변 펼침 플래그를 반전
# ==============================================================
def toggle(key: str) -> None:
    st.session_state[key] = not st.session_state.get(key, False)                                                         # 해당 질문의 펼침 상태만 반전해 다른 카드 상태와 분리


# ==============================================================
# 화면에서 한 번 실행된 질문 요청 (입력창 질문·검색 전용 여부)
# render_question_form 이 만들고 streamlit_app.py 가 읽어 Controller 에 넘긴다.
# ==============================================================
@dataclass
class QuestionRequest:

    # ==============================================================
    # 멤버 변수 (질문 요청 값)
    # ==============================================================
    question: str                                                                                                        # 공백을 제거한 질문 문장
    search_only: bool                                                                                                    # True 면 검색만 실행, False 면 질문하기(답변 생성)
    started: float                                                                                                       # 버튼을 누른 시각(perf_counter). 결과의 실행 시간 계산에 사용
    choices: ChoiceAnswers | None = None                                                                                 # 결과 화면에서 고른 답으로 다시 질문할 때의 답. 첫 질문이면 None
    note: str = ""                                                                                                       # 대화에서 사용자 말풍선에 보일 글 (비면 질문 문장)


# ==============================================================
# 소개·예시·입력창·버튼을 그리고, 버튼이 눌린 재실행에서만 질문 요청을 반환
# Controller 는 이 함수에서 부르지 않는다. 반환된 요청을 받은 streamlit_app.py 가 직접 호출한다.
# 위젯을 조작할 때마다 스크립트가 다시 실행되므로 질문 문장과 이전 예시 선택은 session_state 에 둔다.
#   territories: 지금 관세율을 지원하는 관세 영역 코드 집합. 조회에 실패했으면 None
#   반환: 버튼이 눌린 재실행이면 QuestionRequest, 그 밖의 재실행이면 None
# ==============================================================
def render_question_form(title: str, territories: set[str] | None) -> QuestionRequest | None:
    st.set_page_config(page_title=title, layout="wide")                                                                  # 페이지 요소를 만들기 전에 제목과 넓은 레이아웃 설정
    st.title(title)                                                                                                      # 전달받은 프로젝트 이름을 화면 제목으로 표시
    st.caption("상품 이름과 구성을 평소 말로 물어보세요. HS 번호를 몰라도 됩니다. 관세율은 한국 수입 관세율만 지원합니다. "                                         # 입력 전 지원 지역과 응답의 비법적 성격을 안내
               "참고용 정보이며 법적 효력이 없고, 품목분류와 FTA 적용 여부를 확정하지 않습니다.")                                                        # 입력 전 지원 지역과 응답의 비법적 성격을 상시 알림
    render_intro()                                                                                                       # 정적 소개·출처 안내 영역을 위젯 입력보다 먼저 표시
    countries = example_countries()                                                                                      # 예시 질문별 요청 관세 영역을 로컬 JSON에서 읽음
    if territories is None:                                                                                              # 지원 범위 조회에 실패해 진입점이 None 을 넘긴 경우
        territories = set()                                                                                              # 실패 시 모든 예시를 미지원으로 표시할 기본값
        st.warning("지원 범위를 확인하지 못해 관세율 예시를 지원 범위 아님으로 표시합니다.")                                                           # 확인 실패를 지원으로 간주하지 않고 사용자에게 알림
    render_presentation_questions(countries, territories)                                                                # 저장된 모범답변도 현재 지원 범위에 맞춰 표시
    left, right = st.columns([1, 3])                                                                                     # 질문 유형과 예시 선택 위젯을 좌우로 나눔
    group = left.selectbox("질문 유형", list(EXAMPLE_GROUPS), key="question_group")                                          # 선택한 질문 유형을 다음 예시 목록을 고르는 키로 사용
    selected = right.selectbox(                                                                                          # 위젯 선택값을 읽어 유형에 맞는 질문 목록을 구성
        "예시 질문 (고른 뒤 고쳐 써도 됩니다)", ["직접 입력", *EXAMPLE_GROUPS[group]], key="example_question",
        format_func=lambda item: item if item == "직접 입력" or is_supported(item, countries, territories)
        else UNSUPPORTED_MARK + item)

    if selected != st.session_state.get("previous_example"):                                                             # 선택이 바뀐 경우에만 입력 칸을 덮어쓴다
        st.session_state["question_text"] = "" if selected == "직접 입력" else selected                                      # 직접 입력은 비우고 예시는 선택 문장을 채움
        st.session_state["previous_example"] = selected                                                                  # 다음 재실행에서 같은 선택을 다시 덮지 않게 기억
    st.text_area("질문", key="question_text", height=100,                                                                  # 입력 위젯 값을 session_state의 고정 키에 연결
                 placeholder="예: 상의와 하의가 든 실내복 세트를 한국으로 수입하면 관세율이 얼마인가요?")                                               # 위젯 값은 key를 통해 session_state에 저장되고 변경 시 스크립트가 재실행됨
    question = st.session_state.get("question_text", "").strip()                                                         # 위젯 키에 연결된 문자열에서 공백을 제거해 실행 입력 준비
    left, right = st.columns([1, 5])                                                                                     # 일반 답변과 검색 전용 버튼의 화면 폭 분리
    answer_clicked = left.button("질문하기", disabled=not question, type="primary")                                          # 공백 질문은 실행할 수 없도록 버튼 비활성화
    search_clicked = right.button("검색만 실행", disabled=not question)                                                       # 답변 생성 없이 검색 결과만 확인하는 별도 실행 버튼

    if search_clicked or answer_clicked:                                                                                 # 질문하기·검색만 실행은 언제나 새 질문: 앞 결과에서 쌓인 답을 이어 받지 않음
        st.session_state.pop("pending_choices", None)
        st.session_state.pop("pending_note", None)

    if not (search_clicked or answer_clicked):                                                                           # 버튼을 누른 재실행에서만 요청을 만든다 (중복 호출 방지)
        return None                                                                                                      # 버튼이 안 눌렸으면 Controller 호출 없이 저장된 결과만 표시하게 한다
    return QuestionRequest(question=question, search_only=search_clicked, started=perf_counter())                        # 검색 전용 여부는 눌린 버튼으로 결정


# ==============================================================
# Controller 가 돌려준 결과에 질문과 실행 시간을 덧붙여 session_state 에 저장
# ==============================================================
def save_result(request: QuestionRequest, result: TradeResult) -> None:
    seconds: float = perf_counter() - request.started                                                                    # 버튼 클릭부터 결과 수신까지의 경과 시간(초)
    saved: ScreenResult = result | {"question": request.question, "seconds": seconds}                                    # 화면에 필요한 값을 덧붙인 복사본
    add_turns(request, saved)                                                                                            # 대화에 질문·답변 말풍선을 덧붙임
    st.session_state["result"] = saved                                                                                   # 결과 dict 를 복사해 화면에 필요한 값을 덧붙임


# ==============================================================
# 실행 중 예외를 종류만 남겨 session_state 에 저장 (접속 정보가 섞일 수 있는 메시지는 담지 않는다)
# ==============================================================
def save_error(error: Exception, request: QuestionRequest | None = None) -> None:
    logging.getLogger(__name__).error("화면 실행 실패: %s", type(error).__name__)                                              # 예외 종류만 로그에 남겨 인증 정보 노출 방지
    st.session_state["result"] = {"error": type(error).__name__}

    if request is not None:                                                                                              # 실패도 대화에 남김
        add_turns(request, st.session_state["result"])                                                                   # 접속 정보가 섞일 수 있는 메시지는 담지 않는다


# ==============================================================
# 이번 상담의 대화를 말풍선으로 그린다. 마지막 답변만 전체 결과(갈림 질문·후보·근거)를, 지난 답변은 본문만 보인다
# ==============================================================
def show_saved_result() -> None:
    result: ScreenResult | None = st.session_state.get("result")                                                         # 최근 결과
    turns: list[dict[str, str]] = list(st.session_state.get("turns") or [])                                              # 이번 상담의 말풍선

    if result and not turns:                                                                                             # 대화 기록 없이 결과만 있는 경우(이전 방식으로 저장된 결과)
        turns = [{"role": "user", "text": result.get("question", "")}, {"role": "assistant", "text": ""}]

    for index, turn in enumerate(turns):                                                                                 # 위에서 아래로
        with st.chat_message(turn["role"]):
            if turn["role"] == "user":                                                                                   # 사용자 말은 Markdown 해석 없이
                st.text(turn["text"])
            elif index == len(turns) - 1 and result:                                                                     # 최신 답변은 전체 결과
                render_result(result)
            else:
                render_previous_answer(turn)


# ==============================================================
# 오류가 없으면 답변·정형 관세율·그래프 탐색·Oracle 근거를 결과 상태에 맞춰 표시
# ==============================================================
def render_result(result: ScreenResult) -> None:

    if "error" in result:                                                                                                # 실행 예외를 보관한 상태에는 정상 응답 필드가 없으므로 먼저 처리
        st.error(f"실행에 실패했습니다: {result['error']}. 터미널 로그를 확인하세요.")                                                       # 민감할 수 있는 원문 대신 예외 종류와 로그 위치만 안내
        return                                                                                                           # 오류 결과에는 정상 답변 렌더링을 이어가지 않음
    status = result["status"]                                                                                            # Controller가 결정한 답변·검색·보류 상태

    if status != "ANSWERED":                                                                                             # 정상 응답은 따로 알리지 않고, 검색 전용·보류만 알림
        {"SEARCH_ONLY": st.info, "WITHHELD": st.warning}[status](STATUS_LABELS[status])                                  # 상태 코드에 대응하는 Streamlit 알림 위젯으로 제목 표시
    answer = result.get("answer", "")                                                                                    # 검색 전용 State에는 답변이 없을 수 있어 빈 문자열 기본값 사용

    if status != "WITHHELD":                                                                                             # 보류한 답에는 비교 결론을 먼저 내세우지 않는다
        render_rate_summary(result["documents"], result["hs_candidates"])                                                # 보류가 아닌 경우 SQL 결과에서 계산한 요약만 먼저 표시

    remainder: str = ""                                                                                                  # 자세히 보기에 넣을 답변 나머지

    if status != "SEARCH_ONLY":                                                                                          # 검색 전용 결과에는 답변이 없음
        readable = readable_answer(answer, result["documents"]).replace("~", "\\~")                                      # 인용 ID를 출처명으로 바꾸고 Markdown 취소선 오해 방지
        conclusion, _, remainder = readable.partition("\n\n")                                                            # 첫 빈 줄에서 핵심 결론과 나머지 본문으로 분리

        if conclusion and not conclusion.lstrip().startswith(("#", "|", "-")):                                           # 일반 문장인 첫 단락만 강조 카드로
            st.info(conclusion, title="핵심 결론")
        else:
            st.markdown(conclusion)                                                                                      # 제목·표·목록으로 시작하면 첫 덩어리만 그대로
    render_candidate_summary(result)                                                                                     # 후보 번호·근거 등급 짧은 표

    if result.get("rule_path"):                                                                                          # 갈림 질문은 답변 바로 아래 (더 좁히려면 답해 주세요)
        render_choice_form(result, result["rule_path"])

    for problem in result["problems"]:                                                                                   # 코드 검증이 발견한 근거·번호 문제를 하나씩 노출
        st.error(f"보류 사유: {problem}")
    render_restrictions(result.get("restrictions", []))                                                                  # 데이터 사용 정책상 제외된 자료 안내는 늘 보임

    if st.toggle("자세히 보기 (답변 전문·후보 이유·관세율 비교·근거·주 원문)", key=f"details_{detail_key(result)}"):                            # 긴 내용은 펼칠 때만
        if remainder.strip():                                                                                            # 답변의 나머지 본문
            st.subheader("답변 전문")
            st.markdown(remainder)
        render_rule_path(result)                                                                                         # 규정 단계 경로·근거 등급·주 원문(접힘)
        render_candidates(result["hs_candidates"])                                                                       # 구성품별로 선택된 HS 후보와 이유 표시
        render_graph(result.get("graph"))
        render_rate_comparison(result["documents"], result["hs_candidates"])                                             # SQL 결과를 기준으로 만든 나라별 비교표 표시
        render_sources(result["documents"], answer)                                                                      # 답변 인용과 연결되는 공식 출처·원문 링크 표시
        render_checks(result["gaps"], result["notices"])                                                                 # 미확인 항목과 이용 조건 고지를 표시
        st.caption(f"실행 시간 {result['seconds']:.1f}초")                                                                    # 요청 처리 시간 표시
        render_details(result, answer)                                                                                   # 상세 검색·근거 정보


# ==============================================================
# 결과 한 건의 자세히 보기 토글 키 (질문·실행 시간이 같으면 같은 값)
# ==============================================================
def detail_key(result: ScreenResult) -> str:
    return fingerprint(f"{result.get('question', '')}\n{result.get('seconds', '')}\n{result.get('choices', '')}")


# ==============================================================
# 말풍선 안의 짧은 후보 표: 구성품·HS 번호·품목명·근거 등급, 규정 단계를 썼으면 근거 등급과 사전심사 안내 한 줄
# ==============================================================
def render_candidate_summary(result: ScreenResult) -> None:
    candidates: list[HsCandidate] = result.get("hs_candidates") or []                                                    # 선정된 후보

    if candidates:
        table([{"구성품": item["component"], "HS 번호": dotted(item["hs6"]), "품목명": item["name"],
                **({"근거 등급": f"{item['grade']} {GRADE_LABELS[item['grade']]}"} if item.get("grade") else {})}
               for item in candidates])

    if result.get("rule_path"):                                                                                          # 규정 단계를 쓴 실행
        badge: str = result.get("badge") or "보류"                                                                         # 답변 전체 근거 등급
        st.caption(f"근거 등급 {badge} ({GRADE_LABELS[badge]}) · {ADVANCE_RULING}")


# 그래프 탐색에서 따라간 경로. 재변경 후보는 확정 이력이 아니라고 표시한다

# ==============================================================
# Neo4j 탐색 상태와 경로를 화면용 표로 바꿔 설명
# FAILED 또는 RESTRICTED이면 사유를 먼저 알리고 경로 표를 그리지 않는다.
# DONE이면 종류별 경로와 Oracle 근거 확보 여부를 표시한다. 재변경 후보는 확정된 법적 이력으로 표시하지 않는다.
# ==============================================================
def render_graph(graph: GraphTrace | None) -> None:

    if not graph:                                                                                                        # 그래프 배정이 없었던 요청에서는 해당 영역을 생략
        return                                                                                                           # 빈 표·제목을 화면에 추가하지 않음
    st.subheader("결정 사이의 관계 (그래프 탐색)")                                                                                   # Graph Agent가 실제 실행된 경우에만 관계 탐색 섹션 제목 표시

    if graph["status"] != "DONE":                                                                                        # 실패와 정책 제한을 서로 다른 안내로 구분
        st.warning("그래프 탐색에 실패했습니다." if graph["status"] == "FAILED" else "정책에 따라 그래프를 탐색하지 않았습니다.")                      # 장애와 정책 제한을 화면에서 다른 사유로 구분
        return                                                                                                           # 비어 있는 제목이나 링크를 표시하지 않음

    for step in graph["traversals"]:                                                                                     # 계획된 고정 탐색 종류별로 결과를 묶음

        if not step["paths"]:                                                                                            # 실행 결과가 없거나 시작 조건을 충족하지 못해 생략된 종류
            st.caption(f"{step['label']}: 찾은 연결이 없습니다.")                                                                 # 시작 조건 미충족 또는 일치 경로 없음 상태를 종류별로 알림
            continue                                                                                                     # 다음 세율 행으로 이동
        st.markdown(f"**{step['label']}**")                                                                              # 각 고정 탐색 유형의 결과 표를 구분하는 소제목
        table([{"결정 연번": path["entry_no"], "공표일": path["published_on"],
                "성격": "원천에서 확인되는 연결" if path["confirmed"] else "재변경 후보 (확정 아님)",
                "경로": path["text"], "근거로 읽음": "예" if path["evidence_id"] else "-"} for path in step["paths"]])           # 간접 후보 여부와 Oracle 근거 확보 상태를 경로와 함께 표시


# ==============================================================
# 선정된 후보를 구성품·HS 번호·품명·선정 이유가 있는 표에 표시
# ==============================================================
def render_candidates(candidates: list[HsCandidate]) -> None:

    if candidates:                                                                                                       # 실제 후보가 있을 때만 빈 표 제목을 만들지 않음
        st.subheader("구성품별 분류 후보 (확정 아님)")                                                                               # 후보가 공식 확정 분류가 아님을 제목에 표시
        table([{"구성품": item["component"], "HS 번호": dotted(item["hs6"]), "품목명": item["name"],
                "이 번호를 고른 이유": item["reason"],
                **({"근거 등급": f"{item['grade']} {GRADE_LABELS[item['grade']]}", "등급 이유": item.get("grade_reason", "")}
                   if item.get("grade") else {})} for item in candidates])                                               # 후보 번호와 선택 사유를 공식 확정 값과 구분해 표로 표시


# ==============================================================
# 나라별 관세율 비교표
# 한 행 = 한 나라의 번호 하나. 일반 세율과 협정 세율을 옆으로 놓아 비교한다.
# 한국 세율은 관세청 세율 구분 부호와 공식 명칭 그대로 보여 주고 외국의 일반 세율과 합쳐 "일반 세율"이라고 부르지 않는다.
# ==============================================================
def short_rate(rate: TariffRateLine) -> str:
    """숫자로 해석된 단순 세율은 숫자만, 나머지는 조건을 보존한 원문."""
    value = rate["value"]                                                                                                # Repository가 원문에서 해석한 표시 문자열

    if rate["form"] == "AD_VALOREM" and value.startswith("종가 ") and value.endswith("%"):                                 # 검증된 단순 종가세 표현만 숫자 비교용 표시에서 접두어 제거
        return value.removeprefix("종가 ")                                                                                 # 이미 구조화된 퍼센트 수치만 반환
    return rate["raw"]                                                                                                   # 복합·조건부 표현은 원문 조건을 보존


# ==============================================================
# 한국 세율 부호와 공식 명칭을 짧은 세율 표시와 함께 구성
# ==============================================================
def korean_rate_text(rate: TariffRateLine) -> str:
    """부호와 공식 명칭을 그대로 붙인다. 어느 세율이 적용되는지는 판정하지 않는다."""
    return " ".join(f"{rate['rate_kind']} {rate.get('rate_kind_name') or ''} {short_rate(rate)}".split())                # 공식 부호·명칭과 단축 세율을 공백 하나로 연결


# ==============================================================
# 국가 세번에 따라 한국 기본 세율이 다르면 표의 원문 확인을 안내
# ==============================================================
def korean_summary(document: TariffDocument, label: str) -> str:
    by_code: dict[str, list[TariffRateLine]] = {}                                                                        # 같은 국가 세번에 속한 한국 세율 구분 행을 묶음

    for rate in document["rates"]:                                                                                       # SQL에서 읽은 세율 행을 국가 세번별로 순회
        by_code.setdefault(rate["national_code"], []).append(rate)                                                       # 동일 번호의 기본·협정·용도 세율을 한 목록에 보존
    basics = [sorted(korean_rate_text(rate) for rate in rates if rate["rate_kind"] in KOREAN_BASIC_KINDS)                # 한국 공식 기본 세율 구분의 출력 문자열을 세번별로 정렬
              for rates in by_code.values()]                                                                             # 각 한국 세번에서 공식 기본 부호(A·C)에 해당하는 세율만 정렬해 비교

    if document.get("national_count", 0) > document.get("shown_count", 0) or any(item != basics[0] for item in basics):  # 일부 번호가 생략됐거나 세번별 기본 부호가 다르면 한 값으로 요약하지 않음
        return f"{label}: 세부 번호에 따라 세율이 다릅니다. 아래 표에서 상품에 맞는 번호를 확인하세요."                                                  # 세번 간 값이 다르거나 일부 미표시라면 단일 요약 대신 표 확인 안내
    others = max(sum(rate["rate_kind"] not in KOREAN_BASIC_KINDS for rate in rates) for rates in by_code.values())       # 번호별 A·C 이외 세율 행 중 가장 많은 수 계산
    text = ", ".join(basics[0]) or "A·C 부호의 세율이 조회되지 않았습니다"                                                              # 공통 기본 세율 표시 또는 조회 없음 문구

    if others:                                                                                                           # 협정·용도 등 추가 세율이 있는 경우
        text += f". 그 밖의 협정·용도 세율 {others}건은 아래 표에 있으며 적용 조건을 확인해야 합니다"                                                  # 별도 표의 조건을 직접 확인하도록 덧붙임
    return f"{label}: {text}."                                                                                           # 국가·품목 라벨과 요약 문장을 하나로 반환


# ==============================================================
# Oracle 세율 근거를 국가 세번별 행과 세율 부호·협정별 열로 변환
# 같은 세번의 세율은 한 행으로 묶고 한국 부호와 외국 일반 세율을 별도 열에 둔다.
# 모든 행에 같은 열 순서를 적용하며 해당 자료가 없는 칸은 대시로 표시한다.
# ==============================================================
def rate_comparison(documents: list[EvidenceDocument], candidates: list[HsCandidate]) -> list[dict[str, object]]:
    components: dict[str, list[str]] = {}                                                                                # HS6별 구성품 이름을 모아 비교표의 품목 열에 사용

    for item in candidates:                                                                                              # 후보 번호와 구성품 연결 정보를 순회
        components.setdefault(item["hs6"], []).append(item["component"])                                                 # 같은 HS6을 가진 구성품을 한 목록에 누적
    rows: list[dict] = []                                                                                                # 표 본문 행
    agreement_columns: list[str] = []                                                                                    # 실제 등장한 협정 열 이름

    for document in (doc for doc in documents if doc["kind"] == "tariff"):                                               # 검색 사례가 아닌 정형 관세 결과만 비교표에 사용
        _, territory, hs6 = document["id"].split(":")                                                                    # TARIFF 문서 ID에서 영역 코드와 HS6 추출
        by_code: dict[str, list[dict]] = {}                                                                              # 해당 영역 안에서 국가별 세번 행을 묶음

        for rate in document["rates"]:                                                                                   # 문서에 포함된 개별 세율 행을 처리
            by_code.setdefault(rate["national_code"], []).append(rate)                                                   # 동일 국가 세번에 속한 세율들을 한 목록으로 모음

        for code, rates in by_code.items():                                                                              # 국가 세번마다 한 개의 비교표 행을 구성
            columns: dict[str, list[str]] = {}                                                                           # 열 이름별로 중복 가능한 세율 표시를 누적

            for rate in rates:                                                                                           # 해당 국가 세번의 각 세율 행을 비교표 열로 분류

                if rate["agreement"]:                                                                                    # 협정 세율은 각 협정의 고유 열로 나누어 표시
                    column = AGREEMENT_NAMES.get(rate["agreement"], rate["agreement"])                                   # 코드가 등록되어 있으면 한글 이름으로 열 제목 구성
                    columns.setdefault(column, []).append(short_rate(rate))                                              # 같은 세율 구분·협정에 여러 표현이 있어도 목록에 보존
                    agreement_columns.append(column)                                                                     # 실제 존재하는 협정 열을 출현 순서로 기억
                elif territory == "KOR":                                                                                 # 한국 행은 공식 부호 그룹별 열을 사용

                    column = KOREAN_COLUMN if rate["rate_kind"] in KOREAN_BASIC_KINDS else KOREAN_OTHER_COLUMN           # 한국은 공식 기본 부호와 그 밖의 세율을 별도 열로 구분
                    columns.setdefault(column, []).append(korean_rate_text(rate))                                        # 같은 세율 구분·협정에 여러 표현이 있어도 목록에 보존
                elif rate["rate_kind"] in GENERAL_KINDS:                                                                 # 등록된 일반 세율 종류만 외국 일반 세율 열에 추가
                    columns.setdefault("일반 세율", []).append(GENERAL_KINDS[rate["rate_kind"]] + short_rate(rate))          # MFN·BASE 접두어와 원문 보존 표시를 연결
            rows.append({"품목": ", ".join(components.get(hs6, [])) or dotted(hs6),                                        # 품목별로 묶은 기본 열과 자료에 존재하는 세율 구분 열을 한 행으로 구성
                         "나라": document.get("territory_name", territory), "그 나라 번호": code,
                         "번호의 품목명": rates[0].get("national_name", "")[:40],
                         **{name: " / ".join(dict.fromkeys(values)) for name, values in columns.items()}})
    names = ["품목", "나라", "그 나라 번호", "번호의 품목명"]                                                                           # 모든 표에서 고정할 기본 정보 열 순서
    names += [name for name in ("일반 세율", KOREAN_COLUMN, KOREAN_OTHER_COLUMN) if any(name in row for row in rows)]        # 실제 자료에 나타난 기본·한국 세율 열만 추가
    names += list(dict.fromkeys(agreement_columns))                                                                      # 출현 순서를 지키며 중복 협정 열 이름 제거
    return [{name: row.get(name, "-") for name in names} for row in rows]                                                # 각 행에 같은 열 이름과 순서를 적용하고 누락 셀을 대시로 표시


# ==============================================================
# 관세율 한눈에 보기
# 답변 문장(LLM)은 세율을 말하지 않으므로, "어느 쪽이 낮은가"는 SQL 조회값으로 코드가 계산한다.
# 숫자 하나로 확정할 수 없는 표기(조건부·복합, 번호마다 다른 값)는 비교하지 않고 표를 보라고 안내한다.
# ==============================================================
def percent_of(rate: TariffRateLine) -> Decimal | None:

    if rate["form"] == "AD_VALOREM" and (match := SIMPLE_PERCENT.fullmatch(rate["value"])):                              # 형식이 단순 종가세이고 전체 값이 숫자 퍼센트일 때만 변환
        return Decimal(match.group(1))                                                                                   # Decimal로 바꿔 부동소수점 오차 없이 비교

    # 괄호 하나로 끝나는 Free 목록에 KR 이 있을 때만 0. "Free (...) 25% (KR)" 는 여기에 걸리지 않는다.
    if rate["agreement"] == "KORUS" and (match := US_FREE_LIST.fullmatch(rate["raw"].strip())):                          # 미국 협정의 Free 목록 전체가 괄호 형식일 때만 국가 확인

        if "KR" in [name.strip() for name in match.group(1).split(",")]:                                                 # 원산지 목록 안에 한국 코드가 명시된 경우
            return Decimal(0)                                                                                            # 해당 조건의 Free 표기를 숫자 0으로만 제한해 비교
    return None                                                                                                          # 단일 숫자로 안전하게 해석할 수 없는 표기


# ==============================================================
# Decimal 세율을 불필요한 소수점 이하 0 없이 표기
# ==============================================================
def percent_text(value: Decimal) -> str:
    return f"{value.normalize():f}%"                                                                                     # Decimal의 불필요한 끝자리 0을 정리해 퍼센트 문자열로 표시


# ==============================================================
# 국가 세번 안에서 일반세율과 수치 비교할 협정 및 비교 불가능한 협정을 구분
# ==============================================================
def compared_rates(rates: list[TariffRateLine]) -> tuple[Decimal | None, dict[str, Decimal], list[str]]:
    """한 국가 번호의 (일반 세율, {협정 이름: 세율}, 숫자로 비교할 수 없는 협정 이름)."""
    general = next((rate for kind in ("MFN", "BASE") for rate in rates                                                   # 협정이 아닌 일반 세율 후보를 우선순위에 따라 조회
                    if not rate["agreement"] and rate["rate_kind"] == kind), None)                                       # 협정이 아닌 MFN 우선, 없으면 BASE 일반 세율을 찾음
    agreements: dict[str, Decimal] = {}                                                                                  # 숫자 비교 가능한 협정 이름과 세율
    unclear: list[str] = []                                                                                              # 해석 불가 협정 이름

    for rate in rates:                                                                                                   # 같은 국가 세번에 붙은 모든 세율을 종류별로 확인

        if not rate["agreement"]:                                                                                        # 협정이 아닌 일반·기본 세율은 이미 별도로 선택
            continue                                                                                                     # 선택된 일반 세율이므로 협정별 수치 비교 대상으로 다시 넣지 않음
        name = AGREEMENT_NAMES.get(rate["agreement"], rate["agreement"])                                                 # 표시용 협정 이름이 있으면 코드 대신 사용

        if (value := percent_of(rate)) is None:                                                                          # 숫자 0과 비교 불가능한 None을 구별하며 변환은 한 번만 수행
            unclear.append(name)                                                                                         # 비교에서 제외해야 하는 협정을 별도 안내 목록에 추가
        else:
            agreements[name] = value                                                                                     # 숫자로 비교 가능한 협정 이름과 Decimal 세율 연결
    return (percent_of(general) if general else None), agreements, unclear                                               # 일반 세율·협정별 수치·비교 불가 협정 세 가지 반환


# ==============================================================
# 일반 세율과 비교 가능한 협정 세율을 공급된 숫자로 비교해 안내 문장 구성
# ==============================================================
def rate_sentence(general: Decimal, agreements: dict[str, Decimal], unclear: list[str]) -> str:
    listed = " · ".join([f"일반 {percent_text(general)}",                                                                  # 안내문에 항상 기준이 되는 일반 세율을 먼저 추가
                         *(f"{name} {percent_text(value)}" for name, value in agreements.items())])                      # 일반 세율 뒤에 비교 가능한 협정별 수치를 펼쳐 연결
    skipped = f" {'·'.join(unclear)} 세율은 조건이 붙은 표기라 비교에서 뺐으니 아래 표를 확인하세요." if unclear else ""                            # 조건부·복합 협정이 있으면 자동 비교에서 제외했음을 추가

    if not agreements:                                                                                                   # 숫자 비교 가능한 협정이 하나도 없는 경우
        return f"{listed}." + (skipped or " 이 자료에는 비교할 협정 세율이 없습니다.")                                                    # 일반 세율과 비교 불가 안내만 반환
    lowest = min(agreements.values())                                                                                    # 수치 비교 가능한 협정 중 최저값 계산

    if lowest < general:                                                                                                 # 가장 낮은 협정 수치가 일반 세율보다 낮은지 비교
        names = "·".join(name for name, value in agreements.items() if value == lowest)                                  # 최저값이 같은 협정 이름을 함께 표시
        meaning = f"원산지 조건을 갖추면 {names}({percent_text(lowest)})가 가장 낮습니다."                                               # 원산지 요건 충족이 전제인 비교 설명
    else:
        meaning = f"협정을 이용해도 일반 세율({percent_text(general)})보다 낮아지지 않습니다."                                                # 숫자상 낮아지는 협정이 없음을 설명
    higher = [name for name, value in agreements.items() if value > general]                                             # 일반 세율보다 높은 협정 이름을 수집

    if higher:                                                                                                           # 일반보다 높은 협정 수치가 존재하는 경우
        meaning += f" {'·'.join(higher)} 세율은 일반 세율보다 높습니다."                                                              # 비교에서 더 높은 협정도 별도로 알림
    return f"{listed}. {meaning}{skipped}"                                                                               # 숫자 목록·최저 조건·제외 안내를 이어 반환


# ==============================================================
# 품목별 국가 세번·세율의 완전성을 확인해 비교 문장과 순서 표시를 만듦
# ==============================================================
def rate_summary(documents: list[EvidenceDocument], candidates: list[HsCandidate]) -> list[str]:
    components: dict[str, list[str]] = {}                                                                                # HS6 번호별 구성품 이름을 조회하기 위한 연결표

    for item in candidates:                                                                                              # 선정 후보를 번호 기준으로 묶음
        components.setdefault(item["hs6"], []).append(item["component"])                                                 # 같은 번호에 속한 구성품 이름을 모음
    lines: list[str] = []                                                                                                # 영역별 요약 및 국가 비교 순서를 누적
    generals: dict[str, list[tuple[str, Decimal | None]]] = {}                                                           # 품목 번호별 일반 세율과 국가 이름 목록
    bests: dict[str, list[tuple[str, Decimal | None]]] = {}                                                              # 협정까지 이용했을 때 가장 낮은 값

    for document in (doc for doc in documents if doc["kind"] == "tariff"):                                               # 답변에 연결된 정형 세율 문서만 비교 요약 대상
        _, territory, hs6 = document["id"].split(":")                                                                    # 관세 영역과 HS6을 문서 ID에서 복원

        if territory == "KOR":                                                                                           # 한국 부호는 외국 분류와 합치지 않고 그대로 보여 준다
            lines.append(korean_summary(document, f"{document.get('territory_name', territory)} · "                      # 한국은 외국 관세 코드 비교를 건너뛰고 공식 세율 요약을 추가
                                        f"{', '.join(components.get(hs6, [])) or '품목'}({dotted(hs6)})"))
            continue                                                                                                     # 한국 요약을 처리했으므로 외국 국가 세번 비교 로직은 건너뜀
        by_code: dict[str, list[dict]] = {}                                                                              # 국가 세번별로 협정 및 일반 세율을 묶음

        for rate in document["rates"]:                                                                                   # SQL 결과의 세율 행을 국가 세번별 목록에 누적
            by_code.setdefault(rate["national_code"], []).append(rate)                                                   # 같은 세번의 협정·기본 세율을 한 번에 비교
        country = document.get("territory_name", territory)                                                              # 코드만 있는 경우를 포함한 표시 국가명
        label = f"{country} · {', '.join(components.get(hs6, [])) or '품목'}({dotted(hs6)})"                               # 질문 구성품 또는 일반 품목명과 HS6을 요약 라벨로 구성
        results = [compared_rates(rates) for rates in by_code.values()]                                                  # 세번마다 일반·협정 세율 및 불가 항목을 따로 계산
        general: Decimal | None = None                                                                                   # 대표 일반 세율. 완전 비교가 안 되면 수치 없이 시작
        best: Decimal | None = None                                                                                      # 협정까지 포함한 최저 세율. 비교 불가면 수치 없음

        if document.get("national_count", 0) > document.get("shown_count", 0):                                           # 세번 일부만 조회되어 비교 대상 완전성이 보장되지 않음
            text = "해당하는 번호가 많아 일부만 조회했습니다. 상품에 맞는 번호를 먼저 확인해야 합니다."                                                     # 일부 세번만으로 전체 국가의 요율을 단정하지 않도록 안내
        elif any(result != results[0] for result in results):                                                            # 세번별 세율 조합이 다르면 하나의 값으로 비교할 수 없음
            text = "그 나라의 세부 번호에 따라 세율이 다릅니다. 아래 표에서 상품에 맞는 번호를 확인하세요."                                                  # 세번별 값이 다르면 국가 단일 요약 대신 표 확인 요청
        elif any(rate["rate_kind"] == "PROVISIONAL" for rate in document["rates"]):                                      # 잠정 세율이 포함된 국가 결과는 자동 수치 비교를 생략
            text = "잠정 세율이 함께 있어 자동으로 비교하지 않았습니다. 아래 표를 확인하세요."                                                          # 잠정 행은 일반 확정 수치와 같은 조건으로 순위화하지 않음
        elif results[0][0] is None:                                                                                      # 일반 세율이 단일 숫자로 계산되지 않으면 비교 기준이 없음
            text = "일반 세율에 조건이 붙어 있어 자동으로 비교하지 않았습니다. 아래 표의 원문을 확인하세요."                                                  # 비교 기준을 하나의 숫자로 해석할 수 없을 때 원문으로 안내
        else:
            general, agreements, unclear = results[0]                                                                    # 모든 세번이 같은 경우 대표 세율 묶음으로 계산
            best = None if unclear else min([general, *agreements.values()])                                             # 비교할 수 없는 협정이 있다면 그 나라의 최저 수치도 확정하지 않음
            text = rate_sentence(general, agreements, unclear)                                                           # 완전성이 확인된 경우에만 일반·협정 세율을 계산해 설명
        lines.append(f"{label}: {text}")                                                                                 # 번호별 비교 결론 또는 비교 불가 안내 누적
        generals.setdefault(hs6, []).append((country, general))                                                          # 품목 번호별 일반 세율 비교용 국가 자료 추가
        bests.setdefault(hs6, []).append((country, best))                                                                # 협정 적용 가능 최저값 비교용 국가 자료 추가
    return [*country_order(generals, "일반 세율이 낮은 순서"),                                                                    # 계산 가능한 일반·협정 기준 국가 순위 뒤에 상세 품목별 결과 연결
            *country_order(bests, "원산지 조건을 갖춰 가장 낮은 세율을 적용받는 경우의 순서"), *lines]                                           # 비교 가능한 국가 순위 두 종류 뒤에 품목별 판정 설명을 결합


# ==============================================================
# HS6별 모든 비교 대상의 숫자 세율이 확인된 경우에만 오름차순으로 표시
# ==============================================================
def country_order(by_code: dict[str, list[tuple[str, Decimal | None]]], title: str) -> list[str]:
    """모든 나라의 값이 확인된 번호만 나라끼리 순서를 말한다."""
    return [f"{dotted(hs6)} {title}: " + ", ".join(                                                                      # HS별 비교 제목과 세율을 낮은 값 순으로 문자열화
                f"{country} {percent_text(value)}" for country, value in sorted(values, key=lambda item: item[1]))
            for hs6, values in by_code.items() if len(values) > 1 and all(value is not None for _, value in values)]


# ==============================================================
# 조회 자료에서 계산한 비교 문장이 있을 때만 한눈에 보기 영역 표시
# ==============================================================
def render_rate_summary(documents: list[EvidenceDocument], candidates: list[HsCandidate]) -> None:

    if lines := rate_summary(documents, candidates):                                                                     # walrus로 계산 결과를 저장하며 빈 결과 여부를 함께 검사
        st.subheader("관세율 한눈에 보기")                                                                                       # 계산 가능한 요약 문장이 있을 때만 섹션 제목 표시
        st.markdown("\n".join(f"- {line}" for line in lines).replace("~", "\\~"))                                        # 여러 국가·품목의 비교 요약을 Markdown 목록으로 출력
        st.caption("조회한 관세율 자료를 프로그램이 비교한 것입니다. 품목번호가 후보이므로 세율도 확정값이 아닙니다.")                                             # SQL 비교 결과도 HS 후보에 기반한 참고값임을 명시


# ==============================================================
# 정형 세율 비교표와 원천 자료 또는 일부만 표시된 사유를 출력
# ==============================================================
def render_rate_comparison(documents: list[EvidenceDocument], candidates: list[HsCandidate]) -> None:
    rows = rate_comparison(documents, candidates)                                                                        # SQL 관세율 근거를 세번×세율종류 표 행으로 변환

    if not rows:                                                                                                         # 비교 가능한 관세율 문서가 없으면 표 섹션을 생략
        return                                                                                                           # 빈 상세 컨테이너를 만들지 않음
    st.subheader("조회된 나라별 관세율 비교")                                                                                       # 국가 세번과 세율 종류별 원천 행을 보여 주는 섹션
    st.caption("검색된 후보의 원천 자료를 보여 줍니다. 답변에서 실제 상품에 적용된다고 확정한 결과는 아닙니다.")                                                 # 후보 번호 검색 결과와 거래별 확정 세율을 구분
    table(rows)                                                                                                          # 동일한 열 순서로 정렬된 자료를 Streamlit DataFrame으로 표시

    for document in (doc for doc in documents if doc["kind"] == "tariff"):                                               # 번호 일부만 표시된 문서에 추가 확인 안내가 필요한지 검사

        if document.get("national_count", 0) > document.get("shown_count", 0):                                           # 전체 세번 수보다 표시한 세번 수가 적은 경우
            st.caption(f"{source_label(document)}: 그 나라의 번호 {document['national_count']}개 중 "                            # 일부 국가 세번만 표시된 제한을 원천명과 함께 알림
                       f"{document['shown_count']}개만 보여 줍니다. 상품의 세부 사양으로 번호를 확인해야 합니다.")
    bases = dict.fromkeys(f"{doc.get('territory_name', '')} {doc['basis']}".strip()
                          for doc in documents if doc["kind"] == "tariff" and doc.get("basis"))                          # 세율 원천 표기 중복을 제거해 한 줄 안내에 사용
    # 원천 자료 기준일과 유효기간 안내는 아래 "확인하지 못한 것·유의사항"에서 한 번만 알린다 (여기서 반복하지 않는다).
    st.caption((f"원천 표기: {', '.join(bases)}. " if bases else "")                                                         # 사용한 원천 표기와 FTA·세율 적용 조건을 상세 표 아래 안내
               + ("협정 세율은 한국산이라는 원산지 기준과 증빙을 갖춰야 적용될 수 있습니다. "
                  if any(doc["kind"] == "tariff" and doc["id"].split(":")[1] != "KOR" for doc in documents) else
                  "세율 구분마다 원산지·용도 같은 적용 조건이 다릅니다. ")
               + "'-'는 해당 자료가 없다는 뜻입니다.")


# ==============================================================
# 모델 답변에 인용되거나 세율 표에 쓰인 공식 출처와 원문 링크를 표시
# ==============================================================
def render_sources(documents: list[EvidenceDocument], answer: str) -> None:
    """답변에 인용되었거나 세율 비교표에 실제 표시된 자료를 보여 준다."""
    cited = [doc for doc in documents if f"{doc['id']}]" in answer or doc["kind"] == "tariff"]                           # 답변 인용 또는 관세 비교표에 실제 쓰이는 자료만 우선 선택
    shown = cited or documents                                                                                           # 인용이 없으면 검색한 원천을 보여 주어 검색 전용 경로에서도 출처를 확인 가능

    if not shown:                                                                                                        # 검색 결과도 인용 자료도 없으면 출처 섹션 생략
        return                                                                                                           # 빈 청크 표를 그리지 않음
    st.subheader("답변과 조회표의 공식 출처" if cited else "검색한 공식 자료")                                                             # 실제 인용 문서가 있으면 답변 사용 근거, 없으면 검색 후보로 제목 구분

    shown = merged_rules(shown)                                                                                          # 같은 주의 여러 청크는 한 줄로

    for doc in shown:                                                                                                    # 선택된 문서의 종류에 맞춰 공식 출처 표시 행 작성
        link = f" · [공식 원문 열기]({doc['source']['url']})" if doc["source"]["url"] else ""                                  # URL이 등록된 출처에만 링크를 추가
        name = source_label(doc)                                                                                         # 내부 ID를 고시 연번·규정명·관세율표 이름으로 변환

        if doc["kind"] == "case":                                                                                        # 결정 사례는 관세청 변경고시 위치와 품명 표시
            line = f"{name} — 관세청 품목분류 변경고시, {doc['locator']} · {' '.join(doc['decision']['item_name'].split())[:50]}"   # CASE 출처는 고시 위치와 정규화한 품명을 함께 표시
        elif doc["kind"] == "rule":                                                                                      # 해석 규정은 법령 별표와 문서 위치로 표시
            line = f"{name} — 관세법 별표 관세율표, {doc['locator']}"                                                             # RULE 출처는 법령 별표와 해당 위치를 표시
        else:
            line = f"{name} — {doc['source']['title']}, 원천 파일 {doc['locator']}"                                          # TARIFF 출처는 제공 기관·원천 제목·파일 위치를 표시
        st.markdown(f"- {line.replace('~', chr(92) + '~')}{link}")                                                       # Markdown 취소선으로 해석될 물결표를 escape해 출처 행 표시


# 정책으로 제한한 자료는 "조회 결과 없음"과 구분해 따로 알린다

# ==============================================================
# 조회 결과 없음과 구별하여 사용하지 않은 자료와 정책 사유를 표시
# ==============================================================
def render_restrictions(restrictions: list[DataRestriction]) -> None:

    if restrictions:                                                                                                     # 정책에서 제외된 원천이 있을 때만 경고 영역 생성
        st.subheader("지원하지 않는 자료")                                                                                       # 조회 실패가 아닌 이용 정책에 따른 제외임을 제목으로 구분
        st.warning("\n".join(f"- {item['message']}" for item in restrictions))                                           # 영역별 차단 사유를 줄 단위 경고로 표시


# ==============================================================
# 확인하지 못한 항목과 자료 이용 시 주의사항을 한 목록으로 표시
# ==============================================================
def render_checks(gaps: list[str], notices: list[str]) -> None:

    if gaps or notices:                                                                                                  # 확인 불가 항목이나 정책·이용 주의가 있을 때만 섹션 생성
        st.subheader("더 확인할 것")                                                                                          # 미확인 정보와 적용 조건을 함께 확인할 영역 표시
        st.markdown("\n".join([*(f"- 확인하지 못함: {gap}" for gap in gaps), *(f"- {notice}" for notice in notices)]))         # 두 목록을 언패킹해 한 마크다운 목록으로 합침


# ==============================================================
# 규정 단계: 류 → 부·류의 주 → 호 경로와 근거 등급 (갈림 질문 폼은 render_result 가 답변 바로 아래에 그린다)
# ==============================================================
def render_rule_path(result: ScreenResult) -> None:
    path: RulePath | None = result.get("rule_path")                                                                      # 규정 단계를 쓰지 않은 실행이면 None

    if not path:                                                                                                         # 규정 단계 결과가 없으면 표시하지 않음
        return
    st.subheader("분류 경로 (관세율표 규정 단계)")                                                                                   # 결정사례가 없어도 규정으로 좁힌 경로
    badge: str = result.get("badge") or "보류"                                                                             # 답변 전체 근거 등급
    st.markdown(f"**근거 등급: {badge} ({GRADE_LABELS[badge]})** · {ADVANCE_RULING}")                                        # 배지와 사전심사 안내
    labels = {"kept": "후보", "excluded": "주로 제외", "moved_in": "주가 옮겨 준 류", "confirmed": "사용자가 맞다고 고름"}                    # 류 상태 이름
    table([{"류": f"제{int(row['chapter'])}류", "류 이름": row["name"], "상태": labels[row["status"]], "이유": row["reason"],
            "판단에 쓴 주 조항": row["note_quote"]} for row in path["chapters"]])                                               # ① 류 후보와 ② 주 판단

    if path["headings"]:                                                                                                 # ③ 고른 호
        table([{"호": row["heading"], "호 이름": row["name"], "구성품": row["component"], "이유": row["reason"],
                "인용 확인": "호 이름에 있음" if row["quote_found"] else "확인 안 됨"} for row in path["headings"]])

    for point in result.get("branch_points") or []:                                                                      # 분류가 갈리는 지점
        st.caption(f"갈림 지점: {point}")

    if path["fallback"]:                                                                                                 # 모델 실패로 대신 쓴 방법
        st.caption(f"대체 경로: {path['fallback']}")
    render_note_texts(result.get("documents") or [], path)                                                               # 주 원문 전체는 접어 둠


# ==============================================================
# 규정 단계가 읽은 부·류의 주 원문 전체: 단위마다 접힌 칸 하나 (화면에는 판단에 쓴 조항만 먼저 보인다)
# 답변 근거에 들어간 규정 문서를 단위 이름으로 묶어 청크 순서대로 잇는다.
# ==============================================================
def render_note_texts(documents: list[EvidenceDocument], path: RulePath) -> None:
    units: set[str] = {f"관세율표 {unit}" for unit in path["notes_used"]}                                                    # 규정 단계가 읽은 주 단위 제목

    for title, group in grouped_rules(documents).items():                                                                # 단위별 규정 문서 묶음
        if title not in units:                                                                                           # 규정 단계와 상관없는 규정은 상세 보기에만
            continue
        text: str = "\n".join(doc["text"].split("\n", 1)[-1] for doc in group)                                           # 청크 본문만 이어 붙임(위치 줄 제외)

        with st.expander(f"{title.removeprefix('관세율표 ')} 원문 전체 ({len(text):,}자, 펼쳐 보기)"):
            st.text(text)                                                                                                # Markdown 해석 없이 원문 그대로


# ==============================================================
# 출처 목록용: 같은 주 단위의 청크 문서를 첫 문서 하나로 합치고 위치를 범위로 바꾼다 (다른 문서는 그대로)
# ==============================================================
def merged_rules(documents: list[EvidenceDocument]) -> list[EvidenceDocument]:
    groups = grouped_rules(documents)                                                                                    # 단위별 묶음
    merged: list[EvidenceDocument] = []                                                                                  # 화면에 보일 문서 목록
    seen: set[str] = set()                                                                                               # 이미 넣은 단위 제목

    for doc in documents:                                                                                                # 원래 순서 유지
        if doc["kind"] != "rule":
            merged.append(doc)
        elif doc["title"] not in seen:                                                                                   # 단위의 첫 청크 자리에 한 줄
            group = groups[doc["title"]]
            first, last = group[0]["locator"].split(" ~ ")[0], group[-1]["locator"].split(" ~ ")[-1]                     # 위치 범위
            locator = first if first == last else f"{first} ~ {last}"
            merged.append(doc | {"locator": locator + (f" (청크 {len(group)}개)" if len(group) > 1 else "")})
            seen.add(doc["title"])
    return merged


# ==============================================================
# 규정 문서를 단위 제목별로 묶는다 (같은 주의 여러 청크 → 한 묶음, 문서 순서 유지)
# ==============================================================
def grouped_rules(documents: list[EvidenceDocument]) -> dict[str, list[EvidenceDocument]]:
    groups: dict[str, list[EvidenceDocument]] = {}                                                                       # {단위 제목: [청크 문서]}

    for doc in documents:                                                                                                # 규정 문서만
        if doc["kind"] == "rule":
            groups.setdefault(doc["title"], []).append(doc)
    return groups


# ==============================================================
# 류 해당 여부와 갈림 질문 예·아니요를 고르는 폼. 제출하면 답을 모아 다시 실행을 요청
# 위젯 키에는 이번 결과(질문·류·갈림 질문·반영한 답)의 지문을 붙인다. 다시 실행해 질문 내용이 바뀌면
# 키도 바뀌어 앞 결과에서 고른 값이 새 질문에 옮겨 붙지 않는다. 고른 답이 없거나 앞과 같으면 다시 실행하지 않는다.
# ==============================================================
def render_choice_form(result: ScreenResult, path: RulePath) -> None:
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                           # 이어서 답하기 상한: 갈림 질문 대신 사전심사 안내와 새 상담
        st.info(f"이 상담에서 이어서 답하기를 {RULE_MAX_FOLLOWUPS}번 했어요. 여기까지 확인한 사실로도 후보가 갈리면 관세청 품목분류 사전심사를 권해요.")
        st.button("새 상담 시작", key=f"limit_new_{detail_key(result)}", on_click=new_consultation)
        return

    if not (chapter_checks(path) or path["questions"]):                                                                  # 물을 것이 없으면 칸을 숨기고 입력창 안내만
        st.caption("더 알려 줄 사실이나 궁금한 점은 맨 아래 입력창에 써 주세요.")
        return
    previous: ChoiceAnswers = result.get("choices") or {}                                                                # 앞에서 이미 넘긴 답(이어서 쌓는다)
    run: str = result_key(result, path)                                                                                  # 이번 결과의 지문(위젯 키 구분용)

    with st.form(f"rule_choices_{run}"):
        st.markdown("**더 좁히려면 답해 주세요.** 고른 답은 사실로 붙여 이어서 답합니다. 모르면 그대로 두세요.")                                            # 폼 안내
        picked: dict[str, str] = {}                                                                                      # {류: 예/아니요}

        for row in chapter_checks(path):                                                                                 # 사실 질문이 이미 가르는 류·제외된 류·맞다고 고른 류는 묻지 않음
            picked[row["chapter"]] = st.radio(f"이 물품이 제{int(row['chapter'])}류 「{row['name']}」에 해당하나요?", ["모름", "예", "아니요"],
                                              horizontal=True, key=f"chapter_{row['chapter']}_{run}")                    # 기본은 모름
        answers: dict[str, str] = {}                                                                                     # {질문 ID: 예/아니요/기타}
        others: dict[str, str] = {}                                                                                      # {질문 ID: 기타 입력}

        for row in path["questions"]:                                                                                    # 갈림 질문마다 한 줄
            answers[row["id"]] = st.radio(row["question"], ["모름", "예", "아니요", "기타"], horizontal=True,
                                          key=f"question_{fingerprint(row['question'])}_{run}")
            others[row["id"]] = st.text_input("기타 답", key=f"other_{fingerprint(row['question'])}_{run}", label_visibility="collapsed",
                                              placeholder="기타를 골랐다면 직접 써 주세요 (예: 겉감만 편물, 면 45%)")                        # 질문 문장마다 다른 키
        submitted = st.form_submit_button("고른 답으로 이어서 답변", type="primary")                                               # 제출 버튼

    if not submitted:                                                                                                    # 제출하지 않은 재실행
        return
    answers = {key: "기타" if others[key].strip() else value for key, value in answers.items()}                            # 입력칸에 쓰면 기타로 봄
    choices: ChoiceAnswers = merged_choices(previous, picked, path["questions"], answers, others)                        # 앞 답에 잇되 같은 질문·류는 이번 답으로 바꿈

    if not choices.get("said") and same_choices(choices, tidy_choices(previous)):                                        # 모두 모름이거나 앞과 같은 답이면 다시 실행할 이유가 없음
        st.info("새로 고른 답이 없어 다시 질문하지 않았습니다.")
        return
    said: list[str] = ([f"제{int(code)}류 {value}" for code, value in picked.items() if value != "모름"]
                       + [row["yes_fact"] if answers[row["id"]] == "예" else row["no_fact"] if answers[row["id"]] == "아니요"
                          else f"{row['question']} → {others[row['id']].strip()}"
                          for row in path["questions"] if answers[row["id"]] != "모름" and (answers[row["id"]] != "기타" or others[row["id"]].strip())])  # 이번에 고른 답
    queue_choices(choices, "고른 답: " + " · ".join(said))                                                                  # 사용자 말풍선에 고른 답을 남기고 다시 실행


# ==============================================================
# 문자열의 짧은 지문 (위젯 키에 쓰는 8자리)
# ==============================================================
def fingerprint(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]                                                            # 같은 문장이면 같은 값


# ==============================================================
# 결과 한 건의 지문: 질문, 류·상태, 갈림 질문 문장, 반영한 답이 같으면 같은 값
# ==============================================================
def result_key(result: ScreenResult, path: RulePath) -> str:
    parts = [result.get("question", ""), *(f"{row['chapter']}:{row['status']}" for row in path["chapters"]),
             *(row["question"] for row in path["questions"]), *path["answered_facts"]]                                   # 화면에 보이는 선택지를 정하는 값
    return fingerprint("\n".join(parts))


# ==============================================================
# 두 답 묶음이 같은지 (순서는 무시)
# ==============================================================
def same_choices(new: ChoiceAnswers, old: ChoiceAnswers) -> bool:
    keys = ("confirmed_chapters", "rejected_chapters", "facts")                                                          # 비교할 답 종류
    return all(set(new.get(key) or []) == set(old.get(key) or []) for key in keys)


# ==============================================================
# 결과 화면에서 제출한 답이 있으면 같은 질문으로 다시 실행할 요청을 만든다 (없으면 None)
# ==============================================================
def pending_request() -> QuestionRequest | None:
    choices: ChoiceAnswers | None = st.session_state.pop("pending_choices", None)
    note: str = st.session_state.pop("pending_note", "") or ""                                                           # 사용자 말풍선 글                                        # 한 번 꺼내면 지움(중복 실행 방지)
    question: str = (st.session_state.get("result") or {}).get("question", "")                                           # 앞 결과의 질문 문장

    if choices is None or not question:                                                                                  # 꺼낼 답이 없거나 질문이 없으면 실행하지 않음 (빈 답 {} 은 처음부터 다시)
        return None
    return QuestionRequest(question=question, search_only=False, started=perf_counter(), choices=choices,
                           note=note or "고른 답으로 이어서 답변")


# ==============================================================
# 대화형 화면: 이번 상담의 질문·고른 답과 답변을 채팅처럼 위에서 아래로 쌓는다
# 화면에 쌓이는 대화는 보여 주기용이다. 모델에는 원래 질문과 확인된 사실 목록(choices)만 넘긴다.
# 질문하기(새 질문)는 대화와 사실을 비우고, 고른 답·직접 쓴 사실·답 빼기는 같은 상담에 이어 쌓는다.
# ==============================================================
CHAT_TURNS = 20                                                                                                          # 화면에 남기는 대화 말풍선 수 (오래된 것부터 지움, 모델 입력과 무관)
TYPED_FACT_CHARS = 200                                                                                                   # 입력창에 직접 쓴 사실 한 문장의 글자 수


# ==============================================================
# 이번 요청과 결과를 대화에 덧붙인다. 새 질문(choices 가 None)이면 앞 대화를 비우고 시작
# ==============================================================
def add_turns(request: QuestionRequest, result: ScreenResult) -> None:
    turns: list[dict[str, str]] = [] if request.choices is None else list(st.session_state.get("turns") or [])           # 새 질문이면 새 대화
    turns.append({"role": "user", "text": request.note or request.question})                                             # 사용자 말풍선: 질문, 고른 답, 직접 쓴 사실
    number: int = sum(turn["role"] == "assistant" for turn in turns) + 1                                                 # 몇 번째 답변인지
    turns.append({"role": "assistant", "text": turn_summary(result), "line": turn_line(result, number)})                 # 이전 답변으로 접힐 때 보일 글
    st.session_state["turns"] = turns[-CHAT_TURNS:]


# ==============================================================
# 지난 답변 말풍선에 남길 글: 출처 이름으로 바꾼 답변 본문 (실패·검색 전용은 상태 문구)
# ==============================================================
def turn_summary(result: ScreenResult) -> str:
    if "error" in result:                                                                                                # 실행 실패
        return f"실행에 실패했습니다: {result['error']}"
    answer: str = result.get("answer") or ""                                                                             # 검색 전용은 답변이 없음
    return readable_answer(answer, result.get("documents") or []) if answer else STATUS_LABELS[result["status"]]


# ==============================================================
# 지난 답변의 한 줄 요약 (새 모델 호출 없이 후보·등급으로): "1차: 6109.10 후보 외 2개, 근거 등급 B"
# 후보가 없으면 상태 문구나 답변 첫 문장 앞부분
# ==============================================================
def turn_line(result: ScreenResult, number: int) -> str:
    if "error" in result:                                                                                                # 실행 실패
        return f"{number}차: 실행 실패"
    candidates: list[HsCandidate] = result.get("hs_candidates") or []                                                    # 선정된 후보
    badge: str = f", 근거 등급 {result['badge']}" if result.get("rule_path") and result.get("badge") else ""                 # 규정 단계를 쓴 실행만

    if candidates:
        more: str = f" 외 {len(candidates) - 1}개" if len(candidates) > 1 else ""
        return f"{number}차: {dotted(candidates[0]['hs6'])} 후보{more}{badge}"
    first: str = turn_summary(result).split("\n", 1)[0]                                                                  # 답변 첫 줄
    return f"{number}차: {first[:60]}{'…' if len(first) > 60 else ''}{badge}"


# ==============================================================
# 지난 답변: 한 줄 요약만 보이고 답변 전체는 접는다
# ==============================================================
def render_previous_answer(turn: dict[str, str]) -> None:
    st.markdown(turn.get("line") or "이전 답변")

    if turn.get("text", "").strip():                                                                                     # 답변 전체는 접힌 칸에
        with st.expander("이 답변 전체 보기"):
            st.markdown(turn["text"].replace("~", "\\~"))


# ==============================================================
# 사이드바: 지금까지 확인된 사실(고른 답·직접 쓴 사실·류 답)과 항목별 지우기, 새 상담
# 항목을 지우면 그 답을 뺀 사실로 같은 질문을 다시 답한다
# ==============================================================
def render_fact_sidebar() -> None:
    if not rule_navigation_enabled():                                                                                    # 규정 단계를 끄면 이어서 답하기가 없으므로 사이드바도 없음
        return
    result: ScreenResult = st.session_state.get("result") or {}                                                          # 최근 결과
    choices: ChoiceAnswers = tidy_choices(result.get("choices"))                                                         # 지금 반영된 답
    items: list[tuple[str, str, str]] = ([("fact", fact, fact) for fact in choices["facts"]]
                                         + [("confirmed", code, f"제{int(code)}류에 해당함") for code in choices["confirmed_chapters"]]
                                         + [("rejected", code, f"제{int(code)}류는 아님") for code in choices["rejected_chapters"]])

    limited: bool = followups_used() >= RULE_MAX_FOLLOWUPS                                                               # 이어서 답하기 상한에 닿았는지

    with st.sidebar:
        st.subheader("지금까지 확인된 사실")

        if not items:                                                                                                    # 아직 답이 없음
            st.caption("답변 아래 질문에 답하거나 맨 아래 입력창에 사실을 쓰면 여기에 쌓입니다. 궁금한 점은 사실로 쌓지 않고 그 차례 답변에서 다룹니다.")

        for kind, value, label in items:                                                                                 # 항목마다 지우기 버튼
            left, right = st.columns([6, 1])
            left.markdown(label)

            if right.button("✕", key=f"drop_{kind}_{fingerprint(value)}", help="이 답을 빼고 다시 답변", disabled=limited):
                dropped = without_choices(choices, {value} if kind == "fact" else set(), {value} if kind == "confirmed" else set(),
                                          {value} if kind == "rejected" else set())
                queue_choices(dropped, f"뺀 답: {label}")

        if len(choices["facts"]) >= RULE_MAX_FACTS:                                                                      # 상한에 닿으면 오래된 답부터 빠진다는 안내
            st.caption(f"사실은 최근 {RULE_MAX_FACTS}개까지만 질문에 붙입니다.")

        if items and st.button("답 모두 비우고 다시 답변", disabled=limited):                                                      # 같은 질문을 처음 상태로
            queue_choices({}, "답을 모두 비우고 다시 답변")
        st.button("새 상담", type="primary", on_click=new_consultation, help="대화와 확인된 사실을 모두 비웁니다")


# ==============================================================
# 이번 상담에서 이어서 답한 횟수 (첫 답변 뒤의 답변 수)
# ==============================================================
def followups_used() -> int:
    answers: int = sum(turn["role"] == "assistant" for turn in st.session_state.get("turns") or [])                      # 이번 상담의 답변 수
    return max(0, answers - 1)


# ==============================================================
# 같은 상담에 이어서 답할 사실 묶음을 맡기고 화면을 다시 실행 (pending_request 가 꺼낸다)
# ==============================================================
def queue_choices(choices: ChoiceAnswers, note: str) -> None:
    st.session_state["pending_choices"] = choices                                                                        # 다음 실행에서 꺼낼 답
    st.session_state["pending_note"] = note                                                                              # 사용자 말풍선에 보일 글
    st.rerun()


# ==============================================================
# 새 상담: 대화·결과·맡긴 답·질문 칸을 비운다 (버튼 콜백이라 위젯 값도 바꿀 수 있다)
# ==============================================================
def new_consultation() -> None:
    for key in ("turns", "result", "pending_choices", "pending_note"):
        st.session_state.pop(key, None)
    st.session_state["question_text"] = ""                                                                               # 새 물품을 바로 쓸 수 있게 질문 칸을 비움


# ==============================================================
# 맨 아래 입력창: 같은 상담에서 직접 쓴 문장("겉감은 폴리에스터예요")을 사실로 붙여 이어서 답한다
# 결과가 없거나 실패한 화면에서는 입력창을 그리지 않는다
# ==============================================================
def followup_request() -> QuestionRequest | None:
    if not rule_navigation_enabled():                                                                                    # 규정 단계를 끄면 입력창을 그리지 않음
        return None
    result: ScreenResult = st.session_state.get("result") or {}                                                          # 최근 결과

    if not result.get("question") or "error" in result:                                                                  # 이어 갈 상담이 없음
        return None
    if followups_used() >= RULE_MAX_FOLLOWUPS:                                                                           # 상한에 닿으면 입력창만 막아 둠
        st.chat_input(f"이어서 답하기는 한 상담에 {RULE_MAX_FOLLOWUPS}번까지예요. 사이드바의 새 상담을 눌러 주세요.", disabled=True)
        return None
    text: str | None = st.chat_input("더 알려 줄 사실이나 궁금한 점을 쓰면 이어서 답합니다 (예: 겉감은 폴리에스터예요, 저장 기능도 있나요?)")
    fact: str = " ".join((text or "").split())[:TYPED_FACT_CHARS]                                                        # 공백 정리·길이 제한

    if not fact:                                                                                                         # 입력하지 않은 재실행
        return None
    previous: ChoiceAnswers = tidy_choices(result.get("choices"))                                                        # 앞의 답
    choices: ChoiceAnswers = {key: previous[key] for key in ("confirmed_chapters", "rejected_chapters", "facts")} | {"said": fact}  # 사실로 붙일지는 Workflow 가 나눠 정함
    st.session_state.pop("pending_choices", None)                                                                        # 같은 실행에 맡긴 답이 있으면 입력을 우선
    st.session_state.pop("pending_note", None)
    return QuestionRequest(question=result["question"], search_only=False, started=perf_counter(), choices=choices, note=fact)


# ==============================================================
# 상세 보기: 근거 추적과 검색 과정 (내부 ID, SQL 결과, 점수)
# ==============================================================
def render_details(result: ScreenResult, answer: str) -> None:

    if not result["documents"] and not result["chunk_hits"]:                                                             # 상세 탭에 넣을 근거와 청크가 모두 없으면 생략
        return                                                                                                           # 상세 보기에서 표시할 근거·청크가 모두 없으면 이후 탭 렌더링을 생략
    st.divider()                                                                                                         # 요약 결과와 내부 검색 검토 영역 사이 구분선
    st.subheader("상세 보기")                                                                                                # 근거 원문·검색 결과를 확인하는 보조 영역 제목
    evidence, cases, rates, chunks = st.tabs(["근거 원문", "유사 결정 사례", "관세율 SQL 조회 결과", "검색 점수"])                            # 상세 영역을 데이터 종류별 탭으로 분리

    with evidence:                                                                                                       # 탭 컨텍스트 안에서만 근거 원문 위젯을 구성
        render_evidence(result["documents"])                                                                             # 답변에 전달된 근거 원문 및 링크 표시

    with cases:                                                                                                          # 사례 탭이 선택된 실행 문맥에서만 표 렌더링
        render_cases(result["documents"], answer)                                                                        # 검색된 사례와 실제 답변 인용 여부 비교

    with rates:                                                                                                          # 세율 상세 탭에 Oracle SQL 원문 행을 렌더링
        render_rates(result["documents"])                                                                                # SQL 세율 행과 원천 위치 확인

    with chunks:                                                                                                         # 검색 진단 탭에 Vector·BM25·RRF 순위 표시
        render_chunks(result)                                                                                            # Vector·BM25·RRF 순위와 근거 사용 여부 표시


# ==============================================================
# 세율의 원문·해석·원천 행 위치를 상세 표로 변환
# ==============================================================
def render_rates(documents: list[EvidenceDocument]) -> None:
    rows: list[dict[str, object]] = []                                                                                   # 원천 세율 행을 상세 표 열 구조로 모음
    for doc in documents:                                                                                                # 근거 문서를 순서대로 확인
        if doc["kind"] != "tariff":                                                                                      # 검색 사례가 아닌 정형 관세 문서만 표에 사용
            continue                                                                                                     # 다음 문서로 이동
        for rate in doc["rates"]:                                                                                        # 문서에 포함된 개별 세율 행을 표 행으로 변환
            rows.append({"관세 영역": rate["territory"], "HS": rate["hs6"], "세번": rate["national_code"],                     # 한 세율 행이 상세 표의 한 행이 됨
                         "세율 종류": rate["rate_kind"], "원문": rate["raw"], "해석": rate["value"], "원천 위치": rate["row"]})

    if rows:                                                                                                             # 현재 실행에서 구조화된 관세율 행이 존재
        table(rows)                                                                                                      # 원문·해석·원천 위치를 표로 표시
    else:
        st.caption("이번 실행에서 조회한 관세율이 없습니다.")                                                                             # 탭은 유지하되 조회 행이 없음을 명시


# ==============================================================
# 조회된 결정 중 답변이 인용한 사례를 표시해 검색과 사용 근거를 구분
# ==============================================================
def render_cases(documents: list[EvidenceDocument], answer: str) -> None:
    # 검색에 올라온 것과 답변이 실제로 근거로 든 것을 구분한다
    rows = [{"답변에 인용": "예" if f"{doc['id']}]" in answer else "", "연번": doc["decision"]["entry_no"],                      # 검색 결과 중 답변 본문에서 실제 인용된 결정 ID를 표시
             "품명": doc["decision"]["item_name"], "결정 번호(자동 추출)": ", ".join(doc["decision"]["decided_codes"]),
             "상태": doc["decision"]["status"], "공표일": doc["decision"]["published_on"], "원문 위치": doc["locator"]}
            for doc in documents if doc["kind"] == "case"]

    if rows:                                                                                                             # 결정 사례가 검색된 경우 목록 표를 렌더링
        table(rows)                                                                                                      # 인용 여부와 자동 추출 번호·상태·공표일 표시
    else:
        st.caption("이번 실행에서 검색한 결정 사례가 없습니다.")                                                                           # 사례 검색이 없거나 결과가 비어 있음을 탭 안에서 안내


# ==============================================================
# 근거마다 펼침 영역을 만들어 출처·링크·원문을 표시
# ==============================================================
def render_evidence(documents: list[EvidenceDocument]) -> None:

    for doc in documents:                                                                                                # 검색·조회 근거마다 접을 수 있는 원문 영역 생성

        with st.expander(f"{source_label(doc)} · {doc['title']} [{doc['id']}]"):                                         # 문서별 제목을 펼침 버튼과 추적 ID로 표시
            st.caption(f"출처: {doc['source']['title']} ({doc['source']['provider']}) · {doc['locator']}")                 # 자료 제공기관과 파일·원문 위치를 문서별로 표시

            if doc["source"]["url"]:                                                                                     # 등록된 원문 URL이 있는 자료에만 링크 제공
                st.markdown(f"[공식 원문 열기]({doc['source']['url']})")                                                       # 사용자가 기관 원문을 직접 열 수 있게 표시
            st.text(doc["text"])                                                                                         # Markdown 실행 없이 Oracle·검색 본문을 그대로 표시


# ==============================================================
# 청크의 벡터 유사도·검색별 순위·결합 순위와 근거 사용 여부를 표시
# ==============================================================
def render_chunks(result: ScreenResult) -> None:

    if not result["chunk_hits"]:                                                                                         # 검색 점수에 표시할 청크가 없으면 검색이 없었던 이유만 안내
        st.caption("이번 실행에서는 문서 검색을 하지 않았습니다.")                                                                          # 예를 들어 관세 SQL만 수행한 질문일 수 있음
        return                                                                                                           # 검색 점수 탭에 표시할 청크가 없으면 안내 후 표 생성을 종료

    table([{"구분": hit["group"], "최종 순위": hit["final_rank"], "근거로 사용": "예" if hit["used"] else "",                        # 검색별 점수·순위·최종 사용 여부와 청크 일부를 추적 표로 표시
            "위치": hit["unit_locator"],
            "벡터 유사도": None if hit["similarity"] is None else round(hit["similarity"], 4),
            "벡터 순위": hit["vector_rank"], "키워드 순위": hit["keyword_rank"],
            "본문 앞부분": " ".join(hit["chunk_body"].split())[:80]} for hit in result["chunk_hits"]])                        # 공백을 정리한 청크 앞부분과 검색별 순위·최종 사용 여부 표시
