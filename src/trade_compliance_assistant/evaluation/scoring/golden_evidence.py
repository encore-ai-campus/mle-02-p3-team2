"""서비스가 결과에 남긴 근거 가운데 화면에 보여 준 DB·원문 값을 RAGAS 채점 문맥으로 모읍니다. DB·API 를 부르지 않습니다.

검색 문서(관세율표 주·통칙, 품목분류 고시, 세율 문서)는 실행기가 따로 넘기므로 여기서는 그 밖의 값을 모읍니다.
모델이 쓴 선택 이유와 시스템이 내린 결론 줄(좁힌 번호)은 넣지 않습니다. 넣으면 답이 자기 자신을 근거로 채점됩니다.
"""

from types import ModuleType                                                                                                      # 패키지별 화면 계산 모듈 형식


# ==============================================================
# 결과 한 건과 대화 기록을 받아 묶음별 문맥 문장 목록을 반환 (값이 없는 묶음은 빠짐)
#   입력: 서비스 결과 dict, run_dialogue 의 dialogue 목록, 그 패키지의 result_view 모듈
# ==============================================================
def evidence_contexts(result: dict, dialogue: list[dict], view: ModuleType) -> list[str]:
    path: dict = result.get("rule_path") or {}                                                                                    # 규정 단계 경로. 안 쓴 실행이면 빈 dict
    candidates: list[dict] = list({item["hs6"]: item for item in result.get("hs_candidates") or []}.values())                     # 6자리별 후보 하나
    national: dict = result.get("national_codes") or {}                                                                           # {6자리: [{code, name}]}
    requirements: dict = result.get("requirements") or {}                                                                         # {6자리: {checked, total, items}}
    asked: list[dict] = [item for turn in dialogue for item in turn["asked"]]                                                     # 모든 차례의 질문과 고른 답

    groups: dict[str, list[str]] = {
        "관세율표 류": [f"제{int(row['chapter'])}류 {row['name']}" + (f" (주: {row['note_quote']})" if row.get("note_quote") else "")
                   for row in path.get("chapters") or []],
        "관세율표 호": [f"제{row['heading']}호 {row['name']}" for row in path.get("headings") or []],
        "HS 6자리 품명": [f"{view.masked_code(item['hs6'])} {item.get('name', '')}" for item in candidates]
                     + [f"{view.masked_code(code)} {name}" for code, name in (result.get("code_names") or {}).items()
                        if len(code) == 6 and code not in {item["hs6"] for item in candidates}],
        "한국 10자리 세번": [f"{view.full_code(row['code'])} {row['name']}"
                       for item in candidates for row in national.get(item["hs6"]) or []],
        "수입 요건": (view.requirement_lines(result)
                  + [f"{row['hs_cd']} {row.get('law_nm') or row.get('law_cd')} · {row.get('agency_nm') or row.get('agency_cd')}"
                     f" · {row.get('doc_nm') or ''}" for info in requirements.values() for row in info.get("items") or []]),
        "관세율": [line for line in [view.conclusion_rate_line(result)] if line],
        "확인 질문과 사용자가 고른 답": [f"{item['text']} → {item['picked']}" for item in asked],
    }
    return [f"[{title}]\n" + "\n".join(dict.fromkeys(lines)) for title, lines in groups.items() if lines]                         # 묶음 안 중복 제거
