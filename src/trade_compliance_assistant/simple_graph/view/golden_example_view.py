# 원본: simple_project_graph, sync_packages.py 로 복사
"""질문 칸의 예시 질문을 멀티홉 골든셋 V2(영국 ATaR 기반, 짧은 첫 질문 90건)에서 읽어 Streamlit 화면에 그립니다.

질문 목록은 docs/05_평가/골든셋/멀티홉_골든셋_V2/멀티홉_골든셋_V2_90건.csv 에서 읽습니다
(맨 위 # 줄은 출처·라이선스 주석이라 건너뜀). 화면과 나중 평가가 같은 파일을 읽게 하려는 것입니다.
이 모듈은 DB·API 를 부르지 않습니다. 네 패키지가 같은 파일을 쓰고 같은 CSV 를 읽습니다 (2026-12-22 사용자 요청).
"""

import csv                                                                                                                     # 골든셋 초안 CSV 읽기
import logging                                                                                                                 # 파일을 못 읽었을 때 경고 기록
from functools import lru_cache                                                                                                # 재실행마다 파일을 다시 읽지 않게 한 번만 읽음
from pathlib import Path                                                                                                       # 모듈 위치 기준으로 docs 폴더 찾기

import streamlit as st                                                                                                         # 종류 설명·접힌 기대 답 칸

from ..service.hs_code_util import mask_text                                                                                   # 번호 표기

GOLDEN_PATH = (Path(__file__).resolve().parents[2] / "docs" / "05_평가" / "골든셋" / "멀티홉_골든셋_V2"
               / "멀티홉_골든셋_V2_90건.csv")                                                                                    # 화면과 평가가 함께 읽는 골든셋 v2 파일 (20건 초안은 ATaR_단계별_초안 에 그대로 둠)
GOLDEN_KINDS = {"일반": "한 번에 6자리까지 좁힐 수 있는 질문",
                "Multi-hop": "질문에 답하며 류 → 호 → 6자리 → 10자리로 좁히는 질문",
                "근거부족": "물품 설명이 모자라 확인할 사실을 물어야 하는 질문"}                                                                 # CSV 유형 값 → 화면 설명 (이 순서로 묶음을 보임)
OGL_URL = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"                                         # 영국 열린 정부 라이선스 v3.0 원문
GOLDEN_SOURCE = ("예시 질문은 영국 HMRC 사전 품목분류 결정(Advance Tariff Rulings, ATaR)의 물품 설명을 한국어로 옮기고 짧게 줄인 것이에요. "
                 "정답은 우리 HSK 2026·관세율표 자료로 정했어요. "
                 f"Contains public sector information licensed under the [Open Government Licence v3.0]({OGL_URL}).")          # 예시 선택 칸 아래 출처 한 줄 (2026-12-22 사용자 요청)
GOLDEN_NOTICE = ("영국 HMRC Advance Tariff Rulings 의 물품 설명을 한국어로 옮긴 질문이에요. 기대 답은 우리 HSK 2026·관세율 자료로 채운 추정이고, AI 검토를 마쳤고 사람 검토 예정이에요. "
                 "Contains public sector information licensed under the Open Government Licence v3.0. HMRC 가 승인한 자료가 아니에요.")  # 출처 표시


# ==============================================================
# 골든셋 v2 CSV 를 한 번만 읽어 행 목록을 반환 (# 주석 줄은 건너뜀)
#   반환: [{ID, 유형, 첫질문, 기대_추가질문, 답할사실, 기대_6자리, 기대_10자리, 10자리_상태, …}]. 없거나 깨졌으면 빈 목록
# ==============================================================
@lru_cache(maxsize=1)
def golden_rows() -> tuple[dict, ...]:
    try:                                                                                                                       # 파일이 없어도 화면 전체가 멈추지 않게
        with GOLDEN_PATH.open(encoding="utf-8-sig") as file:                                                                   # BOM 이 있어도 첫 칸 이름이 깨지지 않게
            return tuple(csv.DictReader(line for line in file if not line.startswith("#")))                                    # 출처 주석 줄을 뺀 나머지를 CSV 로
    except (OSError, csv.Error) as error:                                                                                      # 파일 없음·CSV 오류
        logging.getLogger(__name__).warning("골든셋 초안을 읽지 못함: %s", type(error).__name__)
        return ()                                                                                                              # 빈 목록 (화면은 직접 입력만)


# ==============================================================
# 질문 종류 이름 → 첫 질문 목록. 종류 이름은 "일반 (8문항)" 꼴, GOLDEN_KINDS 순서
#   반환: {종류 이름: [첫 질문, …]}. 파일이 없으면 빈 dict
# ==============================================================
def golden_groups() -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}                                                                                          # 종류별 질문 (지역 변수)
    for kind in GOLDEN_KINDS:                                                                                                  # 정해 둔 종류 순서대로
        questions: list[str] = [row["첫질문"] for row in golden_rows() if row["유형"] == kind and row["첫질문"].strip()]       # 그 종류의 첫 질문
        if questions:                                                                                                          # 질문이 있는 종류만
            groups[f"{kind} ({len(questions)}문항)"] = questions                                                               # "일반 (8문항)": [...]
    return groups                                                                                                              # 질문 칸 선택 목록


# ==============================================================
# 예시 질문 선택 칸 아래 회색 출처 한 줄 (골든셋 파일을 읽었을 때만)
# ==============================================================
def render_golden_source() -> None:
    if golden_rows():                                                                                                          # 골든셋 예시가 화면에 나올 때만
        st.caption(GOLDEN_SOURCE)                                                                                              # 출처·라이선스 회색 글 (라이선스 원문 링크)


# ==============================================================
# 예시 질문 문장 → 그 골든셋 행 (없으면 None)
# ==============================================================
def golden_row(question: str) -> dict | None:
    return next((row for row in golden_rows() if row["첫질문"] == question), None)                                             # 첫 질문이 같은 행


# ==============================================================
# 예시 질문을 고르면 종류 설명 한 줄과, 접힌 칸에 평가용 기대 답(실행하지 않음)
#   기대 추가 질문·사용자가 답할 사실·기대 번호·10자리 상태·기대 세율(세율 문항)·검토 메모·AI 검토·영문 원문·출처 표시
# ==============================================================
def render_golden_hint(question: str) -> None:
    row: dict | None = golden_row(question)                                                                                    # 고른 예시의 골든셋 행
    if row is None:                                                                                                            # 직접 입력이거나 골든셋 질문이 아니면
        return                                                                                                                 # 아무것도 안 그림
    st.caption(f"{row['ID']} · {row['유형']} · {GOLDEN_KINDS.get(row['유형'], '')}")                                           # 종류 설명 한 줄
    with st.expander("평가용 기대 답 보기", expanded=False):                                                                         # 답을 미리 보지 않게 접어 둠
        st.markdown(f"- 기대 추가 질문: {row.get('기대_추가질문') or '없음'}\n"
                    f"- 답할 사실: {row.get('답할사실') or '없음'}\n"
                    f"- 기대 번호: 제{row.get('기대_류')}류 · 제{row.get('기대_호')}호 · {mask_text(str(row.get('기대_6자리')), 10)} · {row.get('기대_10자리')}"
                    f" ({row.get('10자리_상태')})\n"
                    f"- 핵심 근거: {row.get('핵심근거') or '없음'}\n"
                    + (f"- 기대 세율: 기본 {row.get('기대_기본세율(A)')} · WTO 협정 {row.get('기대_WTO협정세율(C)')} ({row.get('세율_출처')})\n" if row.get("세율질문") == "Y" else "")
                    + f"- 검토 메모: {row.get('검토메모') or '없음'}\n"
                    + (f"- AI 검토: {row.get('AI검토_결과')} · {row.get('AI검토_이유')}\n" if row.get("AI검토_결과") else "")
                    + f"- 원문(영문): {row.get('원문_영문') or '없음'}\n"
                    + f"- 출처: 영국 HMRC ATaR 결정 번호 {row.get('출처_ATaR') or '없음'}")                                                # 기대 답 목록 (끝에 원래 영국 결정 번호)
        st.caption(GOLDEN_NOTICE)                                                                                              # 출처 표시
