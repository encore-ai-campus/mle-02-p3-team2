"""여러 단계 골든셋 평가의 채점과 결과 파일(문항별 CSV·패키지별 요약 md·RAGAS 실행 기록)을 맡습니다. DB·API 를 부르지 않습니다.

채점 대상 레코드는 golden_e2e_check.run_dialogue 가 만듭니다. 골든셋 값은 CSV 행(dict) 그대로 씁니다.
"""

import csv                                                                                                      # 문항별 결과 CSV
import re                                                                                                       # 번호·세율 문자열에서 숫자만 뽑기
from pathlib import Path                                                                                        # 결과 파일 경로

RAGAS_NAMES = ("answer_relevancy", "faithfulness", "answer_correctness", "context_recall", "context_precision") # RagasEvaluator 5지표
RUN_LOG = "RAGAS_실행기록.md"                                                                                       # 회차 표가 있는 기록 파일 (결과 폴더의 상위)
RUN_LOG_TITLE = "## 회차 표"                                                                                       # 이 제목 아래 표에 한 줄씩 더함
EVIDENCE_LACKING = "근거부족"                                                                                       # 골든셋 유형 값
CSV_FIELDS = ("package", "id", "유형", "expected_10", "final_code", "final_level", "ok4", "ok6", "ok10", "needs_check",
              "grade", "evidence", "turns", "unknowns", "repeated", "stopped", "rate_expected", "rate_shown", "rate_ok",
              "seconds", "llm_calls", "embedding_calls", "input_tokens", "output_tokens", "cost_usd", *RAGAS_NAMES,
              "judge_model", "ragas_truncated", "ragas_error", "error", "dialogue")


# ==============================================================
# 골든셋 번호 칸의 정답 목록. "8513.10-9010 또는 8513.10-9090" 처럼 둘이면 둘 다 정답
#   반환: 숫자만 남긴 번호 목록
# ==============================================================
def expected_codes(text: str) -> list[str]:
    return [code for code in (re.sub(r"\D", "", part) for part in (text or "").split("또는")) if code]


# ==============================================================
# 마지막 번호가 정답과 4·6·10자리에서 맞는지. 번호가 그 자리까지 정해지지 않았으면 틀림
# ==============================================================
def code_scores(final_code: str, row: dict) -> dict[str, bool]:
    answers: list[str] = expected_codes(row["기대_10자리"]) or expected_codes(row["기대_6자리"])
    return {f"ok{size}": len(final_code) >= size and any(final_code[:size] == code[:size] for code in answers if len(code) >= size)
            for size in (4, 6, 10)}


# ==============================================================
# 화면 세율 칸(글)에서 기본세율·WTO협정세율 값을 뽑아 골든셋 값과 비교. 세율 문항이 아니면 None
# ==============================================================
def rate_ok(shown: str, row: dict) -> bool | None:
    if row.get("세율질문") != "Y":
        return None
    for label, column in (("기본세율", "기대_기본세율(A)"), ("WTO협정세율", "기대_WTO협정세율(C)")):
        found: set[float] = {float(value) for value in re.findall(rf"{label} ([\d.]+)%", shown or "")}
        if found != {float(row[column].rstrip("%"))}:                                                           # 값이 없거나 여러 값이면 틀림
            return False
    return True


# ==============================================================
# 평균과 분모. 값이 None 인 문항은 분모에서 뺌
#   반환: "3/4 (75.0%)" 같은 글. 대상이 없으면 "-"
# ==============================================================
def ratio(values: list) -> str:
    found: list = [value for value in values if value is not None]
    return f"{sum(bool(value) for value in found)}/{len(found)} ({100 * sum(bool(v) for v in found) / len(found):.1f}%)" if found else "-"


def mean(values: list) -> str:
    found: list = [value for value in values if value is not None]
    return f"{sum(found) / len(found):.3f} ({len(found)}문항)" if found else "-"


# ==============================================================
# 한 패키지의 요약 md 본문
# ==============================================================
def summary_markdown(package: str, records: list[dict], options: dict) -> str:
    lacking: list[dict] = [record for record in records if record["유형"] == EVIDENCE_LACKING]
    rates: list[dict] = [record for record in records if record["rate_expected"]]
    lines: list[str] = [
        f"# 여러 단계 평가 요약 · {package}", "",
        f"실행 {options.get('started', '')} · 문항 {len(records)}개 · 근거부족 문항의 답 방식 `{options.get('evidence_lacking', 'unknown')}`", "",
        f"RAGAS 채점 모델: {options.get('judge_model') or '-'}", "",
        "## 정확도", "", "근거부족 문항을 모름으로 답한 실행에서는 그 문항을 번호 채점에서 빼고 아래 '확인 필요' 줄로 채점해요.", "", "| 대상 | 문항 | 4자리 | 6자리 | 10자리 |", "|---|---|---|---|---|"]
    for name, group in (("전체", records), *((kind, [r for r in records if r["유형"] == kind]) for kind in ("일반", "Multi-hop", EVIDENCE_LACKING))):
        if group:
            lines.append(f"| {name} | {len(group)} | " + " | ".join(ratio([r[f"ok{size}"] for r in group]) for size in (4, 6, 10)) + " |")
    lines += ["", f"- 근거부족 문항이 '확인 필요'(마무리 카드 없음)로 끝남: {ratio([r['needs_check'] and not r['error'] for r in lacking])}",
              f"- 세율 문항에서 세율 칸이 정답과 같음: {ratio([r['rate_ok'] for r in rates])}", "",
              "## 대화", "",
              f"- 평균 차례 수: {mean([r['turns'] for r in records])}",
              f"- '잘 모르겠음'으로 답한 수: {sum(r['unknowns'] for r in records)}",
              f"- 같은 질문이 다시 나온 문항: {sum(bool(r['repeated']) for r in records)}",
              f"- 중간에 멈춘 문항: {sum(bool(r['stopped']) for r in records)}",
              f"- 오류 문항: {sum(bool(r['error']) for r in records)}",
              f"- 평균 걸린 시간(초): {mean([r['seconds'] for r in records])}",
              f"- 호출 수: LLM {sum(r['llm_calls'] for r in records)}, 임베딩 {sum(r['embedding_calls'] for r in records)}"
              f" · 추정 비용 ${sum(r['cost_usd'] for r in records):.4f} (RAGAS 채점 호출 제외)", "",
              "## RAGAS", "", "| 지표 | 평균 |", "|---|---|",
              *(f"| {name} | {mean([r.get(name) for r in records])} |" for name in RAGAS_NAMES), "",
              f"- 채점 실패 문항: {sum(bool(r.get('ragas_error')) for r in records)}",
              f"- 출력이 잘린 문항(로컬 채점): {sum(bool(r.get('ragas_truncated')) for r in records)}", ""]
    stopped: list[str] = [f"- {r['id']}: {r['stopped'] or r['error']}" for r in records if r["stopped"] or r["error"]]
    if stopped:
        lines += ["## 멈추거나 오류가 난 문항", "", *stopped, ""]
    lines += ["## 읽을 때 주의할 점", "",
              "- 답은 실행기가 골든셋의 정답(류·호·6자리·10자리)에서 고른 것이에요. 사실 질문은 '예'와 '아니요' 가운데 한쪽만 정답 호(류)로",
              "  이어질 때 그쪽을 고르고, 아니면 '잘 모르겠음'이에요. 실제 사용자보다 정확하게 답하므로 정확도는 높게 나올 수 있어요.",
              "- 골든셋 정답은 AI 검토를 마쳤고 사람 검토는 아직이에요.",
              "- Contains public sector information licensed under the Open Government Licence v3.0.", ""]
    return "\n".join(lines)


# ==============================================================
# 그날의 다음 회차 번호. "YYYYMMDD_N차_" 폴더의 가장 큰 N + 1 이고, 없으면 1
#   패키지·채점 모델과 상관없이 하루의 회차를 하나로 셈. 차수 없는 옛 폴더 이름은 세지 않음
# ==============================================================
def next_run_number(results: Path, day: str) -> int:
    found = (re.match(rf"{day}_(\d+)차_", path.name) for path in results.glob("*") if path.is_dir())             # 그날의 차수 폴더만 일치
    return max((int(match[1]) for match in found if match), default=0) + 1                                      # 일치가 없으면 0 + 1


# ==============================================================
# RAGAS 실행 기록의 회차 표 맨 아래에 패키지 한 줄을 더함. 파일이 없으면 표 머리부터 만듦
#   '바뀐 것' 칸은 사람이 채우도록 비워 둠
# ==============================================================
def append_run_log(log: Path, run: int, started: str, judge: str, folder: str, records: list[dict]) -> None:
    exact: str = ", ".join(f"{label} {ratio([r[key] for r in records])}"                                        # 번호·세율 정답 수
                           for label, key in (("6자리", "ok6"), ("10자리", "ok10"), ("세율", "rate_ok")))
    ragas: str = ", ".join(f"{name} {mean([r.get(name) for r in records])}" for name in RAGAS_NAMES)            # 지표별 평균과 문항 수
    package: str = records[0]["package"]                                                                        # records 는 한 패키지의 문항들
    row: str = f"| {run}차 | {started} | `{package}` · 채점 {judge} |  | {exact} · RAGAS {ragas} | [폴더]({folder}/) |"
    head: list[str] = [RUN_LOG_TITLE, "", "| 회차 | 날짜 | 패키지 · 채점 | 바뀐 것 | 주요 점수 | 결과 |", "|---|---|---|---|---|---|"]
    lines: list[str] = log.read_text(encoding="utf-8").splitlines() if log.exists() else head                   # 기존 기록 전체
    end: int = lines.index(RUN_LOG_TITLE) + 1                                                                   # 제목이 없으면 ValueError

    # 제목 뒤의 빈 줄·설명을 지나 표를 찾고, 표의 마지막 줄 바로 뒤에 넣음 (뒤의 다른 절은 그대로)
    while not lines[end].startswith("|"):
        end += 1

    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    lines.insert(end, row)
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ==============================================================
# 패키지별 CSV·md 저장. 결과 폴더가 이미 있으면 덮어쓰지 않고 멈춤
#   반환: 만든 파일 목록
# ==============================================================
def write_reports(folder: Path, stamp: str, records: list[dict], options: dict) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=False)                                                                  # 있으면 FileExistsError
    made: list[Path] = []
    for package in dict.fromkeys(record["package"] for record in records):
        group: list[dict] = [record for record in records if record["package"] == package]
        table: Path = folder / f"{stamp}_{package}.csv"
        with table.open("x", encoding="utf-8-sig", newline="") as handle:                                       # x: 있으면 실패
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(group)
        summary: Path = folder / f"{stamp}_{package}_요약.md"
        with summary.open("x", encoding="utf-8") as handle:
            handle.write(summary_markdown(package, group, options))
        made += [table, summary]
    return made
