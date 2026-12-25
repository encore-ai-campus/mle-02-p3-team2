"""트리 상담 평가의 원본 기록을 정답과 비교해 채점합니다. 모델·DB 를 부르지 않습니다.

실행 위치: 프로젝트 루트
  uv run python -m trade_compliance_assistant.evaluation.scoring.tree_score <원본 기록.jsonl> [원본 기록2.jsonl] [--save]
      --save 를 붙이면 evaluation/results/<날짜>_트리_<N>차_<패키지>/ 에 요약과 문항별 표를 새로 남깁니다.
"""

import argparse                                                        # 실행 인자
import csv                                                             # 문항별 표
import json                                                            # 원본 기록·정답
import re                                                              # 회차 번호
import sys                                                             # 출력 인코딩
from datetime import date                                              # 결과 폴더 날짜
from pathlib import Path                                               # 파일 경로
from statistics import mean, median                                            # 평균

BASE = Path(__file__).resolve().parents[2]
DATA = BASE / "docs" / "05_평가" / "골든셋" / "트리상담_골든셋"
RESULTS = BASE / "evaluation" / "results"


# ==============================================================
# 트리에 정답이 있는지. 트리가 없으면 화면에 나온 후보 번호로 봄
#   v4 의 구성품별·정보 부족 문항은 parts(구성품마다의 정답, 또는 갈리는 번호마다의 후보)가 모두 있어야 찾은 것으로 봄
# ==============================================================
def coverage(turn: dict | None, gold: dict) -> dict:
    if not turn:
        return {"heading": None, "hs10": None, "headings": None}
    codes: list[str] = [node["code"] for node in turn["nodes"]] or turn["candidates"]
    parts: list[dict] = gold.get("parts") or [gold]
    return {"heading": all(any(code[:4] == part["heading"] for code in codes) for part in parts),
            "hs10": all(any(code in part["hs10"] for code in codes) for part in parts),
            "headings": len({code[:4] for code in codes})}


# ==============================================================
# 고른 번호의 판정. 정답을 고르면 '맞음'이 합격, 다른 번호를 고르면 '맞음'만 아니면 합격
# ==============================================================
def review_rows(record: dict, gold: dict) -> list[dict]:
    rows: list[dict] = []

    for entry in record["reviews"]:
        picked: list[str] = list(entry["selected"].values())
        right: bool = any(code in gold["hs10"] for code in picked)
        target = next((row for row in entry["review"] if (row["code"] in gold["hs10"]) == right
                       and (right or not entry["pick"] or row["code"].startswith(entry["pick"]))), None)
        verdict: str = target["verdict"] if target else "검토 없음"
        rows.append({"id": record["id"], "code": target["code"] if target else "", "right": right, "verdict": verdict,
                     "same_heading": bool(target) and target["code"][:4] == gold["heading"],
                     "ok": bool(target) and (verdict == "맞음") == right, "reason": target["reason"] if target else ""})
    return rows


def score_record(record: dict, gold: dict) -> dict:
    turns: dict = record["turns"]
    row: dict = {"id": record["id"], "hidden": gold.get("hidden", ""), "group": record["group"], "question": record["question"], "gold": gold_text(gold),
                 "error": record["error"], "tree": bool(turns.get("first", {}).get("has_tree"))}

    for name in ("first", "unknown", "facts", "reask"):
        row |= {f"{name}_{key}": value for key, value in coverage(turns.get(name), gold).items()}
        row[f"{name}_seconds"] = turns.get(name, {}).get("seconds")
    row["first_found"] = " ".join(dict.fromkeys(code[:4] for code in [node["code"] for node in turns.get("first", {}).get("nodes", [])]
                                                or turns.get("first", {}).get("candidates", [])))
    talk: list[dict] = record.get("reask") or []
    if talk and "reask" not in turns:                                  # 들은 사실이 없어 다시 찾지 못했으면 첫 후보 그대로
        row |= {f"reask_{key}": row[f"first_{key}"] for key in coverage(turns.get("first"), gold)}
    row["reask_questions"] = sum(bool(turn["next"]) for turn in talk) if talk else None
    row["reask_searched"] = ("reask" in turns) if talk else None
    row["settled"] = any(item["status"] == "READY" for item in turns.get("first", {}).get("items", []))   # 사실이 없는데 확정함

    if "needed" in gold and "facts" in turns:                          # 정보 부족: 끝까지 확정하지 않고 되묻는 상태(ASKING)여야 함
        statuses: set[str] = {item["status"] for item in turns["facts"]["items"]}
        row["held"] = "ASKING" in statuses and "READY" not in statuses
    elif gold.get("parts") and "facts" in turns:                       # 구성품별: 물품을 정답 수만큼 나눠 봐야 함
        row["split"] = len({node["component"] for node in turns["facts"]["nodes"]}) >= len(gold["parts"])
    return row


# ==============================================================
# 표에 적을 정답. 번호가 많으면(6자리 정답을 펼친 것) 앞의 셋만
# ==============================================================
def gold_text(gold: dict) -> str:
    groups: list[list[str]] = [part["hs10"] for part in gold["parts"]] if gold.get("parts") else [gold["hs10"]]
    joined: str = " + ".join("/".join(codes) if len(codes) <= 3 else "/".join(codes[:3]) + f" 등 {len(codes)}개" for codes in groups)
    return f"보류 ({joined})" if "needed" in gold else joined


def rate(values: list) -> str:
    known: list = [value for value in values if value is not None]
    return f"{sum(known)}/{len(known)} ({sum(known) / len(known):.0%})" if known else "-"


def average(values: list) -> str:
    known: list = [value for value in values if value is not None]
    return f"{mean(known):.2f}" if known else "-"


# ==============================================================
# 단계별 응답 시간(초). 채점에 걸린 시간은 넣지 않음. 몇 건이 오래 걸려도 흔들리지 않게 중앙값을 보고, 가장 느린 값도 함께 적음
# ==============================================================
def response_times(records: list[dict]) -> list[tuple[str, str]]:
    turns: list[tuple[str, str]] = [("첫 질문", "first"), ("'다 몰라요' 뒤 다시 찾기", "unknown"), ("사실을 알려 준 뒤 다시 찾기", "facts"),
                                    ("되묻기 뒤 다시 찾기", "reask")]
    found: list[tuple[str, list]] = [(label, [record["turns"][name]["seconds"] for record in records if name in record["turns"]]) for label, name in turns]
    found += [(label, [row["seconds"] for record in records for part in parts for row in record.get(part) or [] if row.get("seconds") is not None])
              for label, parts in (("가지 질문·이어 묻기", ("asks", "dialogs", "reask")), ("고른 번호 최종 검토", ("reviews",)))]
    return [(f"응답 시간(초) {label}: 중앙값 · 최대 · 건수", f"{median(values):.1f} · {max(values):.1f} · {len(values)}") for label, values in found if values]


# ==============================================================
# 기록 전체의 지표 [(이름, 값)]
# ==============================================================
def metrics(rows: list[dict], reviews: list[dict], records: list[dict]) -> list[tuple[str, str]]:
    right: list[dict] = [row for row in reviews if row["right"]]
    wrong: list[dict] = [row for row in reviews if not row["right"]]
    asks: list[dict] = [ask for record in records for ask in record["asks"]]
    found: list[tuple[str, str]] = [
        ("문항 수", str(len(rows))), ("실행 오류", str(sum(bool(row["error"]) for row in rows))),
        ("트리가 나온 문항", rate([row["tree"] for row in rows])),
        ("첫 질문만: 정답 호가 후보에 있음", rate([row["first_heading"] for row in rows])),
        ("첫 질문만: 정답 호 (첫 질문으로 알 수 있는 문항만)", rate([row["first_heading"] for row in rows if not row["hidden"]])),
        ("첫 질문만: 정답 10자리가 후보에 있음", rate([row["first_hs10"] for row in rows])),
        ("첫 질문만: 후보 호 수 평균", average([row["first_headings"] for row in rows])),
        ("첫 질문만으로 확정함 (0이어야 함)", str(sum(row["settled"] for row in rows))),
        ("'다 몰라요' 뒤: 정답 호가 후보에 있음", rate([row["unknown_heading"] for row in rows])),
        ("사실을 알려 준 뒤: 정답 호가 후보에 있음", rate([row["facts_heading"] for row in rows])),
        ("사실을 알려 준 뒤: 정답 10자리가 후보에 있음", rate([row["facts_hs10"] for row in rows])),
        ("사실을 알려 준 뒤: 후보 호 수 평균", average([row["facts_headings"] for row in rows])),
        ("되묻기 뒤 다시 찾음: 정답 호가 후보에 있음", rate([row["reask_heading"] for row in rows])),
        ("되묻기 뒤 다시 찾음: 정답 10자리가 후보에 있음", rate([row["reask_hs10"] for row in rows])),
        ("되묻기: 새 사실을 들어 다시 찾은 문항", rate([row["reask_searched"] for row in rows])),
        ("되묻기: 한 문항에 되물은 수 평균", average([row["reask_questions"] for row in rows])),
        *[(label, rate([row.get(key) for row in rows])) for label, key in (("정보 부족 문항: 확정하지 않고 되물음", "held"), ("구성품별 문항: 물품을 나눠 봄", "split"))
          if any(key in row for row in rows)],
        ("정답을 고름: '맞음'", rate([row["ok"] for row in right])),
        ("틀린 번호를 고름: '맞음'이 아님", rate([row["ok"] for row in wrong])),
        ("틀린 번호를 고름: '불일치'로 잡음", rate([row["verdict"] == "불일치" for row in wrong])),
        *response_times(records)]

    for name in dict.fromkeys(ask["name"] for ask in asks):
        mine: list[dict] = [ask for ask in asks if ask["name"] == name]
        found += [(f"RAGAS 근거 충실도 ({name})", average([ask.get("ragas", {}).get("faithfulness") for ask in mine])),
                  (f"RAGAS 질문 관련성 ({name})", average([ask.get("ragas", {}).get("answer_relevancy") for ask in mine]))]
    return found + [("RAGAS 채점 실패", str(sum("ragas_error" in ask for ask in asks)))] if asks else found


# ==============================================================
# 새 회차 폴더에 저장. 있는 폴더는 덮어쓰지 않음
# ==============================================================
def save(settings: list[dict], groups: dict, rows: list[dict], reviews: list[dict], records: list[dict], cost: float, sources: list[Path],
         gold: dict[str, dict]) -> Path:
    today: str = f"{date.today():%Y%m%d}"
    used: list[int] = [int(found[1]) for path in RESULTS.iterdir() if (found := re.match(rf"{today}_트리_(\d+)차_", path.name))]
    folder: Path = RESULTS / f"{today}_트리_{max(used, default=0) + 1}차_{settings[0].get("package", "simple_project_graph")}"
    folder.mkdir()
    names: list[str] = list(dict.fromkeys(name for found in groups.values() for name, _ in found))
    lines: list[str] = [f"# {folder.name}", "", f"- 바꾼 점: {' / '.join(dict.fromkeys(row['note'] for row in settings))}",
                        f"- 골든셋 {settings[0]['version']} (AI 초안, 사람 검토 전) · 답변 LLM {settings[0]['llm']} · 채점 LLM {settings[0]['judge']}",
                        f"- 단계: {' / '.join(dict.fromkeys(','.join(row['steps']) for row in settings))}",
                        f"- OpenAI 추정 비용: ${cost:.3f} (안전 검사·임베딩)", f"- 원본 기록: {', '.join(path.name for path in sources)} (Git 제외)", "",
                        "| 지표 | " + " | ".join(groups) + " |", "|---|" + "---|" * len(groups)]
    lines += [f"| {name} | " + " | ".join(dict(found).get(name, "-") for found in groups.values()) + " |" for name in names]
    missed: list[dict] = [row for row in rows if row["first_heading"] is False or row["facts_heading"] is False]
    lines += ["", "## 정답 호가 빠진 문항", "", "| ID | 질문 | 정답 | 첫 후보 | 사실을 알려 준 뒤 |", "|---|---|---|---|---|"]
    lines += [f"| {row['id']} | {row['question'].split(' HS')[0]} | {row['gold']} | {row['first_found'] or '없음'} | "
              f"{ {True: '찾음', False: '못 찾음', None: '-'}[row['facts_heading']]} |" for row in missed]
    lines += ["", "## 판정이 기대와 다른 검토", "", "| ID | 고른 번호 | 정답 여부 | 판정 | 이유 |", "|---|---|---|---|---|"]
    lines += [f"| {row['id']} | {row['code']} | {'정답' if row['right'] else '오답'} | {row['verdict']} | {row['reason']} |" for row in reviews if not row["ok"]]
    (folder / "요약.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with (folder / "문항별.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(dict.fromkeys(name for row in rows for name in row)))
        writer.writeheader()
        writer.writerows(rows)
    asks: list[dict] = [{"id": record["id"], "사용자": ask["name"], "질문": ask["question"], "답변": ask["answer"], "응답 시간(초)": ask.get("seconds"),
                         "충실도": ask.get("ragas", {}).get("faithfulness"), "관련성": ask.get("ragas", {}).get("answer_relevancy"),
                         "채점 오류": ask.get("ragas_error", "")} for record in records for ask in record["asks"]]

    if asks:

        with (folder / "가지질문.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(asks[0]))
            writer.writeheader()
            writer.writerows(asks)
        (folder / "가지질문.md").write_text(asks_text(folder.name, records, gold), encoding="utf-8")
    return folder


# ==============================================================
# 가지 질문의 답변 전문을 문항별로 읽는 문서 (표에서는 긴 답변을 읽기 어려움)
# ==============================================================
def asks_text(title: str, records: list[dict], gold: dict[str, dict]) -> str:
    lines: list[str] = [f"# {title} 가지 질문 답변", "", "충실도·관련성은 RAGAS 점수(0~1)이고, 정답은 AI 초안이라 사람 검토 전입니다."]

    for record in records:

        if not record["asks"]:
            continue
        lines += ["", "---", "", f"## {record['id']}. {record['question'].split(' HS')[0]}", "", f"정답: {gold_text(gold[record['id']])}"]

        for ask in record["asks"]:
            scores: dict = ask.get("ragas") or {}
            lines += ["", f"### {ask['name']}", "", f"**질문:** {ask['question']}", "", *(f"> {line}".rstrip() for line in ask["answer"].splitlines()), "",
                      f"충실도 {scores['faithfulness']:.2f} · 관련성 {scores['answer_relevancy']:.2f}" if scores else "RAGAS 채점 없음"]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="트리 상담 채점")
    parser.add_argument("raw", nargs="+", type=Path, help="원본 기록 (여러 개면 합쳐서 채점)")
    parser.add_argument("--save", action="store_true", help="결과 폴더에 새 회차로 저장")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    lines: list[dict] = [json.loads(line) for path in args.raw for line in path.read_text(encoding="utf-8").splitlines()]
    settings: list[dict] = [line["settings"] for line in lines if "settings" in line]
    records: list[dict] = [line for line in lines if "id" in line]
    cost: float = sum(line["spent_usd"] for line in lines if "id" not in line and "spent_usd" in line)

    if len({(row["version"], row["llm"], row["judge"], row.get("package", "simple_project_graph")) for row in settings}) != 1:
        raise ValueError("골든셋 버전이나 LLM, 패키지가 다른 기록은 합쳐서 채점하지 않아요.")
    gold: dict[str, dict] = {item["id"]: item for item in
                             json.loads((DATA / f"트리상담_{settings[0]['version']}_정답.json").read_text(encoding="utf-8"))["items"]}
    rows: list[dict] = [score_record(record, gold[record["id"]]) for record in records]
    reviews: list[dict] = [row for record in records for row in review_rows(record, gold[record["id"]])]
    groups: dict[str, list] = {}

    for name in ("합계", *dict.fromkeys(row["group"] for row in rows)):
        ids: set[str] = {row["id"] for row in rows if name in ("합계", row["group"])}
        groups[name] = metrics([row for row in rows if row["id"] in ids], [row for row in reviews if row["id"] in ids],
                               [record for record in records if record["id"] in ids])

    for name, _ in groups["합계"]:                                       # 묶음마다 잰 단계가 달라 이름으로 찾음
        print(f"{name}: " + " | ".join(f"{group} {dict(found).get(name, '-')}" for group, found in groups.items()))
    print("정답 호가 빠진 문항:", [(row["id"], row["gold"], row["first_found"], row["facts_heading"]) for row in rows if row["first_heading"] is False])
    print("판정이 기대와 다른 검토:", [(row["id"], row["code"], row["right"], row["verdict"], row["reason"]) for row in reviews if not row["ok"]])
    print(f"OpenAI 추정 비용 ${cost:.3f}")

    if args.save:
        print(f"저장: {save(settings, groups, rows, reviews, records, cost, args.raw, gold)}")


if __name__ == "__main__":
    main()
