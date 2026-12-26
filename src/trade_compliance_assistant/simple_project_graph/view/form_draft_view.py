# 원본: simple_project_graph, sync_packages.py 로 복사
"""공식 서식 초안의 미리보기·복사·내려받기 화면.

PDF 는 토글을 켰을 때만 만듭니다. 입력값을 저장하거나 밖으로 보내지 않습니다.
"""

import hashlib                                                                 # 같은 내용인지 견줌
import logging                                                                 # PDF 생성 실패는 종류만 남김

import streamlit as st                                                         # 위젯과 결과 표시

from ..service.trade_form_draft_service import DECLARATION, LIMITS, RULING, TITLES, FormDraft, GoodsSource, build_draft, draft_text
from ..service.trade_form_hwpx_service import render_hwpx
from ..service.trade_form_pdf_service import HWPX_FILES, FormMissing, form_file, preview_images, render_pdf

FILE_NAMES = {RULING: "사전심사_신청서_초안.pdf", DECLARATION: "수입신고서_초안.pdf"}


# ==============================================================
# PDF·미리보기 그림·채운 HWPX. 내용이 같으면 앞에 만든 것을 다시 씀 (마지막 하나만 화면 상태에 둠)
# ==============================================================
def form_files(draft: FormDraft) -> tuple[bytes, list[bytes], bytes]:
    mark: str = hashlib.sha256(repr(draft).encode("utf-8")).hexdigest()
    kept: tuple[str, tuple] | None = st.session_state.get("form_files")

    if kept and kept[0] == mark:
        return kept[1]
    with st.spinner("공식 서식 생성 중..."):
        pdf: bytes = render_pdf(draft)
        made: tuple = (pdf, list(preview_images(pdf)), render_hwpx(draft) if draft.kind in HWPX_FILES else b"")
    st.session_state["form_files"] = (mark, made)
    return made


# ==============================================================
# 고른 번호 하나의 서식 초안 팝업. key 는 결과·물품마다 다른 위젯 키. 팝업 안을 조작하면 팝업만 다시 그림
# ==============================================================
def render_form(source: GoodsSource, key: str) -> None:
    kind: str = st.radio("서식", [RULING, DECLARATION], format_func=TITLES.get, horizontal=True, key=f"form_kind_{key}")
    draft = build_draft(kind, source)
    rows: list[dict] = [{"칸": row.label, "상태": row.state, "내용": row.value or "-"} for row in draft.entries]

    if kind == DECLARATION:                                                 # 전산 입력 제한과 지금 분량을 함께 보임
        for shown, row in zip(rows, draft.entries):
            limit: int | None = LIMITS.get(row.key)
            longest: int = max((len(line) for line in row.value.split("\n")), default=0)
            shown["글자 수/제한"] = f"{longest}/{limit}" + (" 초과" if longest > limit else "") if limit else "-"
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("수입신고의 글자 수 제한은 영문·숫자 기준이에요. 영문으로 옮기면 길이가 달라져요." if kind == DECLARATION
               else "사전심사 물품설명서는 확인한 자료에 글자 수 제한이 없어요. 칸에는 요약을 넣고 상세한 근거는 별지로 붙여요.")
    st.caption("상태가 '확인 필요'인 칸과 신청인·선적·가격 정보는 직접 채워 주세요. 관세청이 확정한 내용이 아니에요.")

    # 토글이 켜진 재실행에서만 PDF 를 만듦
    if st.toggle("PDF 미리보기와 내려받기", key=f"form_pdf_{key}"):
        try:
            pdf, images, filled = form_files(draft)

            for image in images:
                st.image(image, width="stretch")
            st.download_button("PDF 내려받기", pdf, file_name=FILE_NAMES[kind], mime="application/pdf",
                               on_click="ignore", key=f"form_download_{key}_{kind}")

            if kind in HWPX_FILES:
                st.download_button("채운 HWPX 내려받기 (시험용)", filled, file_name="사전심사_신청서_초안.hwpx",
                                   mime="application/hwp+zip", on_click="ignore", key=f"form_hwpx_filled_{key}")
                st.caption("채운 HWPX 는 한글 프로그램에서 열리는지 아직 확인하지 못했어요. 열리지 않으면 PDF 를 사용해 주세요.")
                st.download_button("빈 HWPX 서식 내려받기 (내용 미입력)", form_file(HWPX_FILES[kind]).read_bytes(), file_name=HWPX_FILES[kind].name,
                                   mime="application/hwp+zip", on_click="ignore", key=f"form_hwpx_{key}")
        except FormMissing as error:                                        # 원본이 없거나 다른 판
            st.info(f"{error}\n\n서식 없이도 아래 글은 복사해 쓸 수 있어요.")
        except (OSError, RuntimeError, ValueError, LookupError, StopIteration) as error:                # 원본이 없거나 PDF 생성 실패
            logging.getLogger(__name__).warning("서식 PDF 를 만들지 못함: %s", type(error).__name__)
            st.error("PDF 를 만들지 못했어요. 아래 글을 복사해 사용해 주세요.")
    st.code(draft_text(draft), language=None, wrap_lines=True)
