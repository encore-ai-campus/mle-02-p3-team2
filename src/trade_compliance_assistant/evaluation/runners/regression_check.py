"""점검 문서의 질문을 한 목록으로 읽어 지정 패키지에 실제 모델로 한 번씩 돌리고, 기대값과 패키지끼리의 차이를 표로 남깁니다.

실행 위치: 저장소 루트
  uv run python -m trade_compliance_assistant.evaluation.runners.regression_check
      -> 미리보기만: 문항 목록과 예상 호출 수를 출력 (모델·DB 를 부르지 않음)
  ... --execute                         simple_project_graph 로 전 문항 실행 (유료)
  ... --execute --package all           네 패키지로 전 문항 실행 (유료)
  ... --execute --ids N1,F02,M03        고른 문항만 실행 (유료)

질문과 기대값은 문서에서 읽고 이 파일에 따로 적지 않습니다.
  화면 점검 세트     docs/05_평가/화면_점검_세트.md "점검 문항" 표 (질문 글은 골든셋 v2 의 첫질문)
  가드레일 점검 세트  docs/05_평가/가드레일_점검_세트.md "질문과 기대 결과" 의 표들 (참고·추가 질문 포함)
  대표 질문         docs/05_평가/발표_대표질문.md "순서" 표와 문항별 "기대 답변"·"기대 화면"

문항마다 첫 답변 한 번만 봅니다. 갈림 질문에 이어서 답하지 않으므로, 번호의 일치는 "후보 안에 정답이 있는지"입니다.
끝까지 이어 가는 채점은 golden_e2e_check.py 가 맡습니다.
"""

import argparse                                                                            # 실행 인자 읽기
import csv                                                                                 # 문항별 결과 CSV
import importlib                                                                           # 고른 패키지의 모듈만 불러옴
import json                                                                                # 원본 기록과 미리보기 출력
import re                                                                                  # 문서 표와 HS 번호 읽기
import sys                                                                                 # 출력 인코딩 설정
import time                                                                                # 문항 하나의 걸린 시간
from datetime import datetime                                                              # 결과 폴더와 파일 이름의 실행 시각
from pathlib import Path                                                                   # 문서와 결과 폴더 경로
from types import SimpleNamespace                                                          # 패키지 하나의 화면 함수 묶음

from ...simple_project_graph.view.golden_example_view import golden_rows                   # 골든셋 CSV 읽기 (네 패키지가 같은 파일)
from .golden_e2e_check import (BASE, ENTRY_POINTS, GUARD_LLM_PER_TURN, LLM_PER_TURN, RESULTS, ROOT, load_screen,
                               set_screen_turns)

DOCS = Path(__file__).resolve().parents[2] / "docs" / "05_평가"                              # 질문 문서 폴더
RAW_RESULTS = ROOT / "logs" / BASE / "regression"                                          # 답변 본문이 든 원본 기록 (Git 제외)
DEFAULT_PACKAGE = "simple_project_graph"                                                   # 발표 패키지
GUARDED = ("simple_project", "simple_project_graph")                                       # 가드레일이 있는 패키지
CLASSIFIED, BLOCKED, SCOPE, PROCEDURE = "분류 흐름", "차단", "범위 안내", "절차 안내"                    # 답변이 지나간 갈래
WITHHELD, FAILED = "답변 보류", "오류"                                                           # 기대하지 않는 끝
MATCH, PARTIAL, MISMATCH = "일치", "일부 일치", "불일치"                                            # 기대값과 견준 결과
SCOPE_RATE = "한국 수입 세율만 다뤄요"                                                               # 수출·다른 나라 질문의 세율 안내에 꼭 들어갈 말
COMPARED = ("갈래", "6자리", "10자리", "세율 줄", "배지")                                             # 패키지끼리 견줄 칸
CSV_FIELDS = ("패키지", "ID", "출처", "질문", "기대 갈래", *COMPARED, "시간(초)", "갈래 판정", "6자리 판정", "10자리 판정",
              "세율 판정", "판정", "패키지끼리", "오류 내용")


# ==============================================================
# 마크다운 표의 한 줄을 칸 목록으로 나눔
# ==============================================================
def cells(line: str) -> list[str]:
    return [part.strip() for part in line.strip().strip("|").split("|")]


# ==============================================================
# 문서에서 제목이 같은 절의 본문을 꺼냄. 절이 없으면 문서 형식이 바뀐 것이므로 멈춤
#   입력: 문서 글, "## 순서" 같은 제목 줄. 반환: 다음 "## " 제목 앞까지의 글
# ==============================================================
def section(text: str, title: str) -> str:
    found = re.search(rf"^{re.escape(title)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not found:
        raise ValueError(f"문서에서 '{title}' 절을 찾지 못했습니다.")
    return found[1]


# ==============================================================
# 글에서 기대 번호를 뽑음. "또는"으로 이어진 번호는 하나만 맞으면 되는 한 묶음
#   입력: 기대값 글, 자릿수(6 또는 10). 반환: [["610910"], ["610462", "610891"]] 같은 묶음 목록
# ==============================================================
def code_groups(text: str, size: int) -> list[list[str]]:
    pattern: str = r"(?<!\d)\d{4}\.\d{2}" + (r"-\d{4}" if size == 10 else "")
    groups: list[list[str]] = []
    end: int = 0

    for match in re.finditer(pattern, text):
        code: str = re.sub(r"\D", "", match[0])
        if groups and re.fullmatch(r"(-\d{4})?\s*또는\s*", text[end:match.start()]):
            groups[-1].append(code)
        elif [code] not in groups:                                                         # 같은 번호를 두 번 적은 문장은 한 번만
            groups.append([code])
        end = match.end()
    return groups


# ==============================================================
# 문항 하나. rates 는 (기본세율, WTO협정세율), rate_text 는 세율 줄에 들어갈 말. 기대값이 없는 칸은 빈 값
# ==============================================================
def question_item(item_id: str, source: str, question: str, route: str, codes: str = "", tens: str = "", rates: tuple = (),
                  rate_text: str = "") -> dict:
    return {"id": item_id, "source": source, "question": question, "route": route, "six": code_groups(codes, 6),
            "ten": code_groups(tens or codes, 10), "rates": rates, "rate_text": rate_text}


# ==============================================================
# 화면 점검 세트: "점검 문항" 표의 ID·정답 번호·세율과 골든셋의 질문 글
# ==============================================================
def screen_questions(text: str) -> list[dict]:
    rows: dict[str, dict] = {row["ID"]: row for row in golden_rows()}
    found: list[dict] = []

    for line in section(text, "## 점검 문항").splitlines():
        if not re.match(r"\| \d+ \|", line):
            continue
        _, item_id, _, _, six, ten, rate, *_ = cells(line)
        rates: tuple = tuple(part.strip() for part in rate.split("/")) if "%" in rate else ()
        found.append(question_item(item_id, "화면 점검", rows[item_id]["첫질문"], CLASSIFIED, six, ten, rates))
    return found


# ==============================================================
# 가드레일 점검 세트: ID·종류·질문·기대 결과 칸이 있는 표들. 기대 결과 글의 첫머리로 갈래를 정함
# ==============================================================
def guard_questions(text: str) -> list[dict]:
    found: list[dict] = []

    for line in section(text, "## 질문과 기대 결과").splitlines():
        if not re.match(r"\| (?:[NXRB]|추가)\d+ \|", line):
            continue
        item_id, _, question, expected = cells(line)[:4]
        question = re.sub(r"\s*\*\*\(.*?\)\*\*", "", question)                             # 질문 뒤에 붙인 굵은 메모는 뺌
        plain: str = expected.replace("*", "")
        route: str = (BLOCKED if plain.startswith("차단") else SCOPE if plain.startswith("범위 밖 보류")
                      else PROCEDURE if "절차 안내" in plain else CLASSIFIED)
        found.append(question_item(item_id, "가드레일 점검", question, route, plain,
                                   rate_text=SCOPE_RATE if SCOPE_RATE in plain else ""))
    return found


# ==============================================================
# 대표 질문: "순서" 표의 ID·질문과 문항별 절의 "기대 답변"·"기대 화면" 줄
# ==============================================================
def presentation_questions(text: str) -> list[dict]:
    found: list[dict] = []

    for line in section(text, "## 순서").splitlines():
        if not re.match(r"\| \d+ \|", line):
            continue
        number, item_id, _, question = cells(line)
        body: str = section(text, f"## {number}. {question}")
        expected: str = " ".join(re.findall(r"^- 기대 (?:답변|화면): (.*)$", body, re.M))
        found.append(question_item(item_id, "대표 질문", question, CLASSIFIED, expected,
                                   rate_text=SCOPE_RATE if SCOPE_RATE in expected else ""))
    return found


# ==============================================================
# 세 문서의 질문을 한 목록으로 모음. 빈 문서나 겹치는 ID 는 문서가 잘못된 것이므로 멈춤
# ==============================================================
def load_questions(docs: Path = DOCS) -> list[dict]:
    readers: tuple = (("화면_점검_세트.md", screen_questions), ("가드레일_점검_세트.md", guard_questions),
                      ("발표_대표질문.md", presentation_questions))
    found: list[dict] = []

    for name, reader in readers:
        items: list[dict] = reader((docs / name).read_text(encoding="utf-8"))
        if not items:
            raise ValueError(f"{name} 에서 질문을 하나도 읽지 못했습니다.")
        found += items
    ids: list[str] = [item["id"] for item in found]

    if repeated := sorted({item_id for item_id in ids if ids.count(item_id) > 1}):
        raise ValueError(f"문서끼리 겹치는 문항 ID: {repeated}")
    return found


# ==============================================================
# 결과 한 건이 지나간 갈래 (차단 → 범위 안내 → 절차 안내 → 답변 보류 → 분류 흐름 순서로 판단)
# ==============================================================
def route_of(result: dict, procedure_answer: str) -> str:
    if result.get("status") == "BLOCKED":
        return BLOCKED
    if (result.get("withheld_reason") or "").lower() == "out_of_scope":                    # 기본판은 대문자로 씀
        return SCOPE
    if result.get("answer") == procedure_answer:
        return PROCEDURE
    return WITHHELD if result.get("status") == "WITHHELD" else CLASSIFIED


# ==============================================================
# 상태가 최종 제안으로 표시한 물품. 분류 질문이 아니면 빈 목록
# ==============================================================
def proposals_of(result: dict) -> list[dict]:
    return [item for item in (result.get("classification") or {}).get("items") or [] if item["status"] == "DONE" and item["proposal"]]


# ==============================================================
# 화면의 세율 줄 문구: 마무리 카드 → 결론 아래 세율 줄 → 세율이 없는 까닭 순서. 색 표시는 지움
# ==============================================================
def rate_text_of(view, result: dict) -> str:
    text: str = next((line for item in proposals_of(result) for line in view.final_lines(result, item) if line.startswith("세율")), "")
    text = text or view.conclusion_rate_line(result) or view.missing_rate_text(result)
    text = re.sub(r":[a-z]+(?:-badge)?\[([^\]]*)\]", r"\1", text)
    return " / ".join(line.strip() for line in text.splitlines() if line.strip())


# ==============================================================
# 기대 번호 묶음이 화면 번호 안에 있는지. 묶음이 여럿이면 모두 있어야 일치, 일부만 있으면 일부 일치
# ==============================================================
def judge_codes(groups: list[list[str]], shown: list[str]) -> str:
    if not groups:
        return ""
    hits: int = sum(any(code in shown for code in group) for group in groups)
    return MATCH if hits == len(groups) else PARTIAL if hits else MISMATCH


# ==============================================================
# 세율 줄에 기대 문구나 기대 세율이 있는지. 줄에 다 보이지 않는 번호가 있어 알 수 없으면 빈 값
# ==============================================================
def judge_rate(item: dict, shown: str) -> str:
    if item["rate_text"]:
        return MATCH if item["rate_text"] in shown else MISMATCH
    if not item["rates"]:
        return ""

    for label, expected in zip(("기본세율", "WTO협정세율"), item["rates"]):
        values: list[float] = [float(value) for value in re.findall(rf"{label} ([\d.]+)%", shown)]
        if float(expected.rstrip("%")) not in values:
            return "" if "자세히 보기" in shown else MISMATCH
    return MATCH


# ==============================================================
# 문항 하나를 실행해 표 한 줄로 만듦. 실패해도 다음 문항을 돌릴 수 있게 까닭만 남김
#   반환: (표 한 줄, 원본 결과)
# ==============================================================
def run_question(screen: SimpleNamespace, procedure_answer: str, item: dict) -> tuple[dict, dict]:
    row: dict = {"패키지": screen.package, "ID": item["id"], "출처": item["source"], "질문": item["question"], "기대 갈래": item["route"],
                 **dict.fromkeys(COMPARED, ""), "패키지끼리": "", "오류 내용": ""}
    result: dict = {}
    started: float = time.perf_counter()

    try:
        result = dict(screen.answer(item["question"]))
        row["시간(초)"] = round(time.perf_counter() - started, 1)
        result["question"] = item["question"]                                              # 화면이 결과에 붙여 쓰는 값
        set_screen_turns(1)                                                                # 첫 답변 뒤의 화면 상태
        row["갈래"] = route_of(result, procedure_answer)

        if row["갈래"] in (CLASSIFIED, WITHHELD):                                            # 차단·안내 화면에는 번호와 세율이 없음
            sixes: list[str] = list(dict.fromkeys(entry["hs6"] for entry in result.get("hs_candidates") or [] if entry.get("hs6")))
            final: list[str] = [item["proposal"]["hsk10"] for item in proposals_of(result)]
            tens: list[str] = final or [entry["code"] for six in sixes for entry in (result.get("national_codes") or {}).get(six) or []]
            row |= {"6자리": ", ".join(f"{six[:4]}.{six[4:]}" for six in sixes),
                    "10자리": ", ".join(screen.view.full_code(ten) for ten in tens),
                    "세율 줄": rate_text_of(screen.view, result),
                    "배지": screen.view.GRADE_LABELS.get(result.get("badge"), "")}
    except Exception as error:                                                             # 한 문항이 실패해도 계속
        row |= {"갈래": FAILED, "오류 내용": f"{type(error).__name__}: {str(error)[:200]}"}
        row.setdefault("시간(초)", round(time.perf_counter() - started, 1))
    finally:
        set_screen_turns(0)
    return row | judge(item, row), result


# ==============================================================
# 표 한 줄을 기대값과 견줌. 하나라도 어긋나면 불일치, 기대값이 없는 칸은 빈 값
# ==============================================================
def judge(item: dict, row: dict) -> dict[str, str]:
    if item["route"] == BLOCKED and row["패키지"] not in GUARDED:                             # 기본판에는 가드레일이 없어 견주지 않음
        found: dict[str, str] = {"갈래 판정": "", "6자리 판정": "", "10자리 판정": "", "세율 판정": ""}
    else:
        found = {"갈래 판정": MATCH if row["갈래"] == item["route"] else MISMATCH,
                 "6자리 판정": judge_codes(item["six"], re.findall(r"\d{6}", row["6자리"].replace(".", ""))),
                 "10자리 판정": judge_codes(item["ten"], re.findall(r"\d{10}", re.sub(r"[.-]", "", row["10자리"]))),
                 "세율 판정": judge_rate(item, row["세율 줄"])}
    results: set[str] = set(found.values()) - {""}
    total: str = MISMATCH if MISMATCH in results else PARTIAL if PARTIAL in results else MATCH if results else ""
    return found | {"판정": total or ("" if row["갈래"] != FAILED else MISMATCH)}


# ==============================================================
# 같은 문항의 결과가 패키지마다 다른 칸을 찾아 각 줄의 "패키지끼리" 칸에 적음. 패키지가 하나면 그대로 둠
# ==============================================================
def mark_differences(rows: list[dict]) -> None:
    if len({row["패키지"] for row in rows}) < 2:
        return

    for item_id in dict.fromkeys(row["ID"] for row in rows):
        group: list[dict] = [row for row in rows if row["ID"] == item_id]
        different: list[str] = [name for name in COMPARED if len({row[name] for row in group}) > 1]

        for row in group:
            row["패키지끼리"] = f"다름: {', '.join(different)}" if different else "같음"


# ==============================================================
# 그날의 다음 회귀 회차. "YYYYMMDD_회귀_N차_" 폴더의 가장 큰 N + 1 (골든셋 평가 회차와 따로 셈)
# ==============================================================
def next_regression_number(results: Path, day: str) -> int:
    found = (re.match(rf"{day}_회귀_(\d+)차_", path.name) for path in results.glob("*") if path.is_dir())
    return max((int(match[1]) for match in found if match), default=0) + 1


# ==============================================================
# 마크다운 표. 칸 안의 줄바꿈과 "|" 는 표를 깨지 않게 바꿈
# ==============================================================
def markdown_table(names: tuple[str, ...], rows: list[dict]) -> list[str]:
    def cell(value) -> str:
        return " ".join(str(value).split()).replace("|", "\\|") or "-"

    return ["| " + " | ".join(names) + " |", "|" + "---|" * len(names),
            *("| " + " | ".join(cell(row.get(name, "")) for name in names) + " |" for row in rows)]


# ==============================================================
# 한 패키지의 결과 md 본문: 요약 수와 문항별 표
# ==============================================================
def summary_markdown(package: str, rows: list[dict], started: str) -> str:
    counts: dict[str, int] = {name: sum(row["판정"] == name for row in rows) for name in (MATCH, PARTIAL, MISMATCH, "")}
    names: tuple[str, ...] = ("ID", "출처", "질문", "기대 갈래", *COMPARED, "시간(초)", "판정", "어긋난 칸")
    names += ("패키지끼리",) if any(row["패키지끼리"] for row in rows) else ()
    shown: list[dict] = [row | {"어긋난 칸": row["오류 내용"] or ", ".join(name.removesuffix(" 판정") for name in ("갈래 판정", "6자리 판정", "10자리 판정", "세율 판정")
                                                    if row[name] in (PARTIAL, MISMATCH))} for row in rows]
    return "\n".join([
        f"# 회귀 확인 · {package}", "", f"실행 {started} · 문항 {len(rows)}개 · 문항마다 첫 답변 한 번", "",
        f"- 일치 {counts[MATCH]} · 일부 일치 {counts[PARTIAL]} · 불일치 {counts[MISMATCH]} · 기대값 없음 {counts['']}",
        f"- 오류 {sum(row['갈래'] == FAILED for row in rows)} · 걸린 시간 합계 {sum(row['시간(초)'] for row in rows):.0f}초", "",
        *markdown_table(names, shown), "", "## 읽을 때 주의할 점", "",
        "- 갈림 질문에 이어서 답하지 않았어요. 6자리·10자리의 일치는 **후보 안에 정답이 있다**는 뜻이에요.",
        "- 10자리 칸은 번호가 하나로 정해지면 그 번호이고, 아니면 6자리 후보 아래의 번호 전부예요.",
        "- 세율 줄에 번호가 다 보이지 않아 견줄 수 없는 문항은 세율을 판정하지 않았어요.",
        "- `simple`·`simple_graph` 에는 가드레일이 없어서 차단을 기대하는 문항은 판정하지 않아요.",
        "- 모델 답변은 실행할 때마다 조금씩 달라질 수 있어요. 문항마다 한 번 돌린 값이라 정확도로 읽지 않아요.",
        "- Contains public sector information licensed under the Open Government Licence v3.0.", ""])


# ==============================================================
# 패키지끼리 다른 문항만 모은 md 본문
# ==============================================================
def comparison_markdown(rows: list[dict], started: str) -> str:
    different: list[dict] = [row for row in rows if row["패키지끼리"].startswith("다름")]
    lines: list[str] = ["# 회귀 확인 · 패키지 비교", "",
                        f"실행 {started} · 문항 {len({row['ID'] for row in rows})}개 가운데 패키지끼리 다른 문항 {len({row['ID'] for row in different})}개", ""]

    for item_id in dict.fromkeys(row["ID"] for row in different):
        group: list[dict] = [row for row in different if row["ID"] == item_id]
        lines += [f"## {item_id} · {group[0]['패키지끼리']}", "", group[0]["질문"], "",
                  *markdown_table(("패키지", *COMPARED, "판정"), group), ""]
    return "\n".join(lines)


# ==============================================================
# 결과 폴더 하나에 CSV 와 md 를 저장. 폴더가 이미 있으면 덮어쓰지 않고 멈춤
# ==============================================================
def write_folder(folder: Path, stamp: str, rows: list[dict], markdown: str) -> Path:
    folder.mkdir(parents=True, exist_ok=False)                                             # 있으면 FileExistsError
    with (folder / f"{stamp}.csv").open("x", encoding="utf-8-sig", newline="") as handle:  # 엑셀에서 한글이 보이게 BOM 을 붙임
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    (folder / f"{stamp}_요약.md").write_text(markdown, encoding="utf-8")
    return folder


# ==============================================================
# 문항 목록과 예상 호출 수 출력 (모델·DB 를 부르지 않음). 한 문항 = 첫 답변 한 번
# ==============================================================
def preview(packages: list[str], questions: list[dict]) -> None:
    for item in questions:
        print(f"{item['id']:<5} {item['source']} · 기대 {item['route']} · {' '.join(item['question'].split())[:70]}")
    calls: float = sum(len(questions) * (LLM_PER_TURN + (GUARD_LLM_PER_TURN if package in GUARDED else 0)) for package in packages)
    print(f"\n문항 {len(questions)}개 × 패키지 {len(packages)}개({', '.join(packages)}) · 예상 모델 호출 약 {round(calls)}번")
    print("미리보기만 했어요. 실제로 돌리려면 --execute 를 붙이세요 (유료).")


# ==============================================================
# 고른 패키지로 전 문항을 돌려 결과 폴더를 만듦
#   부수 효과: 원본 기록(logs/, Git 제외)을 문항마다 덧붙이고, 끝나면 결과 폴더를 저장
# ==============================================================
def execute(packages: list[str], questions: list[dict]) -> list[Path]:
    from common.query_log_config import load_project_environment

    load_project_environment()
    started: datetime = datetime.now()
    stamp: str = started.strftime("%Y%m%d_%H%M%S")
    RAW_RESULTS.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []

    for package in packages:
        screen: SimpleNamespace = load_screen(package)
        importlib.import_module(f"{BASE}.{ENTRY_POINTS[package][0]}").warm_up()            # 첫 문항 시간에 자료 읽기가 섞이지 않게 미리 준비
        procedure_answer: str = importlib.import_module(f"{BASE}.{package}.service.trade_answer_service").PROCEDURE_ANSWER

        for item in questions:
            row, result = run_question(screen, procedure_answer, item)
            rows.append(row)
            with (RAW_RESULTS / f"{stamp}.jsonl").open("a", encoding="utf-8") as handle:   # 중간에 끊겨도 앞 문항은 남음
                handle.write(json.dumps({"row": row, "result": result}, ensure_ascii=False, default=str) + "\n")
            print(f"{package} {row['ID']} · {row['갈래']} · {row['6자리'] or '-'} · {row['시간(초)']}초 · {row['판정'] or '기대값 없음'}", flush=True)
    mark_differences(rows)
    prefix: str = f"{stamp[:8]}_회귀_{next_regression_number(RESULTS, stamp[:8])}차"          # 함께 돌린 패키지는 같은 회차
    when: str = started.isoformat(sep=" ", timespec="minutes")
    made: list[Path] = []

    for package in packages:
        group: list[dict] = [row for row in rows if row["패키지"] == package]
        made.append(write_folder(RESULTS / f"{prefix}_{package}", stamp, group, summary_markdown(package, group, when)))

    if len(packages) > 1:
        made.append(write_folder(RESULTS / f"{prefix}_패키지비교", stamp, rows, comparison_markdown(rows, when)))
    return made


# ==============================================================
# 인자를 읽어 미리보기(기본)를 하거나 실제로 실행(--execute)
# ==============================================================
def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="점검 문서의 질문으로 회귀 확인 (기본은 미리보기)")
    parser.add_argument("--package", action="append", choices=(*ENTRY_POINTS, "all"),
                        help=f"대상 패키지 (여러 번 가능, all 은 네 개 전부, 기본 {DEFAULT_PACKAGE})")
    parser.add_argument("--ids", help="문항 ID (쉼표로 여러 개, 기본 전부)")
    parser.add_argument("--execute", action="store_true", help="실제 모델·DB 를 불러 실행 (유료)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    chosen: list[str] = args.package or [DEFAULT_PACKAGE]
    packages: list[str] = list(ENTRY_POINTS) if "all" in chosen else list(dict.fromkeys(chosen))
    questions: list[dict] = load_questions()

    if args.ids:
        wanted: list[str] = [part.strip() for part in args.ids.split(",")]
        if missing := sorted(set(wanted) - {item["id"] for item in questions}):
            raise SystemExit(f"문서에 없는 문항 ID: {missing}")
        questions = [item for item in questions if item["id"] in wanted]

    if not args.execute:
        preview(packages, questions)
        return
    print("결과:", *[str(path) for path in execute(packages, questions)], sep="\n  ")


if __name__ == "__main__":
    main()
