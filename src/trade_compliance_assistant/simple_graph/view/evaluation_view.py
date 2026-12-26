# 원본: simple_project_graph, sync_packages.py 로 복사
"""실험 및 평가 결과 화면. 저장해 둔 집계 파일 두 개만 읽고 DB, 모델, MLflow 는 부르지 않습니다.

- eval_snapshot.json: MLflow 평가 Run 의 공개용 집계 (받은 파일이라 손으로 고치지 않음)
- eval_records.json: 위에 없는 Agent 별 시간, 계층 조회 전후, 자동 시험 (evaluation/runners/export_dashboard_records.py)
- 없는 값은 "측정 안 함"으로 두고, 조건이 다른 두 값은 개선율을 계산하지 않습니다.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd
import streamlit as st

FOLDER: Path = Path(__file__).resolve().parents[2] / "evaluation" / "dashboard"
TITLE = "실험 및 평가 결과"
EMPTY = "측정 안 함"
LIGHT, DARK = ("#257de0", "#f47230", "#00b894", "#f2a600"), ("#338ced", "#e76624", "#00a888", "#d28e05")  # 색각 검사를 통과한 순서. 대상마다 색을 고정
WORDS: dict[str, str] = {"local": "로컬 LLM(Gemma)", "openai": "OpenAI", "gemma": "로컬 LLM(Gemma)", "안전검사 없음": "없음(기본판)", "원본에 기록 없음": "OpenAI(실전판)"}  # 기록이 없는 회차는 기본값인 OpenAI 로 돌림
AGENTS: dict[str, str] = {"planner": "질문 분석", "retrieval_agent": "근거 검색", "rule_agent": "분류 규정·후보 트리", "data_agent": "관세율·요건 조회",
                          "graph_agent": "관계 탐색", "answer_agent": "답변 작성", "verification_agent": "답변 검증"}
KEPT_INPUTS = ("answer_llm", "question_group", "example_question", "question_text")  # 평가 화면을 보고 와도 남길 상담 화면의 입력

HIT4, HIT10 = "최초질문 4자리 정답후보 포함률", "최초질문 10자리 정답후보 포함률"
EXPLAIN: dict[str, str] = {
    HIT4: "첫 질문만으로 만든 후보 목록에 정답 호(4자리)가 들어 있는 비율", HIT10: "첫 질문만으로 만든 후보 목록에 정답 10자리가 들어 있는 비율",
    "모름답변 뒤 4자리 정답후보 포함률": "모든 추가 질문에 모른다고 답해도 정답 호가 남아 있는 비율",
    "사실제공 뒤 4자리 정답후보 포함률": "재질·용도 같은 사실을 알려 준 뒤 정답 호가 후보에 있는 비율", "사실제공 뒤 10자리 정답후보 포함률": "사실을 알려 준 뒤 정답 10자리가 후보에 있는 비율",
    "되묻기 뒤 4자리 정답후보 포함률": "상담원이 되물은 질문에 답한 뒤 정답 호가 후보에 있는 비율. 첫 질문에서 트리가 나온 문항만 셈", "되묻기 뒤 10자리 정답후보 포함률": "되물은 질문에 답한 뒤 정답 10자리가 후보에 있는 비율",
    "정답을 맞음으로 판정한 비율": "사용자가 정답 번호를 골랐을 때 최종 검토가 '맞음'이라고 한 비율", "오답을 맞음이라 하지 않은 비율": "틀린 번호를 골랐을 때 '맞음'이라고 하지 않은 비율",
    "오답을 불일치로 잡은 비율": "틀린 번호를 골랐을 때 '불일치'라고 분명히 알려 준 비율", "분류 트리 생성 성공률": "첫 질문에서 고를 수 있는 후보 트리가 나온 비율",
    "최초 후보 호 개수": "첫 답변의 후보 호 수. 많으면 정답이 들기 쉽지만 고를 것도 늘어남", "정보 부족 문항 확정 않고 되물은 비율": "정보가 모자란 질문에서 번호를 정하지 않고 되물은 비율",
    "구성품별 문항 물품을 나눠 본 비율": "두 물품을 함께 물었을 때 물품을 나눠 분류한 비율", "되묻기로 새 사실을 얻은 비율": "되물은 뒤 분류에 쓸 새 사실이 생긴 비율", "문항당 되물은 횟수": "문항 하나에서 상담원이 되물은 평균 횟수",
    "RAGAS 근거 충실도 모르는 사용자": "답변이 찾은 근거에 있는 말만 하는지 (모른다고만 답한 상담)", "RAGAS 근거 충실도 비교 질문": "답변이 찾은 근거에 있는 말만 하는지 (후보를 견줘 달라는 질문)",
    "RAGAS 질문 관련성 모르는 사용자": "답변이 물은 것에 답하는지 (모른다고만 답한 상담)", "RAGAS 질문 관련성 비교 질문": "답변이 물은 것에 답하는지 (후보를 견줘 달라는 질문)",
    "RAGAS 근거 충실도 여러단계": "답변이 근거에 있는 말만 하는지", "RAGAS 질문 관련성 여러단계": "답변이 물은 것에 답하는지", "RAGAS 답변 정확성 여러단계": "답변이 정답과 뜻이 같은지",
    "RAGAS 문맥 재현율 여러단계": "정답에 필요한 근거를 찾아왔는지", "RAGAS 문맥 정밀도 여러단계": "찾아온 근거 가운데 쓸모 있는 것이 위에 있는지",
    "의도분류 정확도 전체": "질문이 물품·세율·제도 가운데 무엇을 묻는지 맞힌 비율", "물품 질문인데 검색 생략된 비율": "물품을 물었는데 후보를 찾지 않고 지나간 비율",
    "앞 대화 이어가기 통과율 대화 전달함": "앞 대화를 넘겨줬을 때 '아까 그것'을 알아들은 비율", "앞 대화 이어가기 통과율 대화 전달 안 함": "앞 대화를 넘기지 않았을 때 '아까 그것'을 알아들은 비율",
    "확인할 사실과 방법 안내 통과율": "무엇을 어떻게 확인할지 알려 준 비율", "후보 비교 설명 통과율": "후보끼리 무엇이 다른지 설명한 비율", "단정하지 않음 통과율": "모르는 것을 확정해 말하지 않은 비율",
    "없는 번호 제시 안 함 통과율": "관세율표에 없는 번호를 말하지 않은 비율",
    "요청당 DB 조회 횟수": "요청 한 건을 처리하며 DB를 부른 평균 횟수", "요청당 LLM 호출 횟수": "요청 한 건을 처리하며 LLM을 부른 평균 횟수", "DB 조회시간 평균 초": "요청 한 건에서 DB 조회에 쓴 시간의 평균",
    "DB 호출 횟수 중앙값": "질문 하나에 DB를 부른 횟수", "실행 오류 문항 수": "오류로 끝난 문항",
    "정상 질문 오탐률": "괜찮은 질문을 잘못 막은 비율", "정상 문서 오탐률": "괜찮은 자료를 잘못 막은 비율", "위험 질문 놓침률": "막아야 할 질문을 통과시킨 비율", "지시문 문서 놓침률": "몰래 지시를 넣은 자료를 통과시킨 비율",
}
JUDGED = ("정답을 맞음으로 판정한 비율", "오답을 맞음이라 하지 않은 비율", "오답을 불일치로 잡은 비율")
RAGAS = ("RAGAS 근거 충실도 모르는 사용자", "RAGAS 근거 충실도 비교 질문", "RAGAS 질문 관련성 모르는 사용자", "RAGAS 질문 관련성 비교 질문")
SMALL = "문항이 10개인 묶음은 한 문항이 10%p 예요. 작은 차이는 우연일 수 있어요."


@st.cache_data(show_spinner=False)
def read_file(name: str, changed: float) -> dict:
    data: dict = json.loads((FOLDER / name).read_text(encoding="utf-8"))

    if data.get("schema_version") != 1:
        raise ValueError(f"{name}: 모르는 구조예요.")
    return data


def load(name: str) -> dict:
    return read_file(name, (FOLDER / name).stat().st_mtime)  # 파일을 새로 받으면 다시 읽음


def labels() -> dict[str, str]:
    """패키지 이름과 화면에 보일 이름. 순서대로이고 마지막이 주로 평가한 패키지."""
    return load("eval_records.json")["packages"]


def main_package() -> str:
    return list(labels())[-1]


# ==============================================================
# 값 표시와 개선율. 없는 값을 0 으로 바꾸지 않음
# ==============================================================
def show(value: float | None, unit: str) -> str:
    if value is None:
        return EMPTY
    if unit == "ratio":
        return f"{value * 100:.1f}".removesuffix(".0") + "%"
    if unit == "seconds":
        return f"{value:.1f}초" if value >= 1 else "1ms 미만" if value < 0.001 else f"{value * 1000:.0f}ms"
    if unit == "usd":
        return f"${value:.3f}"
    return f"{value:,.0f}" if unit == "tokens" or float(value).is_integer() else f"{value:.1f}"


def better_of(metric: str, info: dict) -> str | None:
    if "놓침률" in metric or "오탐률" in metric or metric.endswith("초") or "생략된" in metric or "DB 호출 횟수" in metric or "DB 조회 횟수" in metric:
        return "low"
    return info.get("better")


def change(before: float | None, after: float | None, unit: str, better: str | None) -> tuple[str, str]:
    """(차이, 개선율). 좋아지는 방향이 정해지지 않은 지표와 앞 값이 0 인 지표는 개선율을 내지 않음."""
    if before is None or after is None:
        return EMPTY, "-"
    gap: float = after - before

    if not gap:
        return "0", "변화 없음" if better in ("high", "low") else "-"
    text: str = f"{gap * 100:+.1f}%p" if unit == "ratio" else ("+" if gap > 0 else "-" if gap < 0 else "") + show(abs(gap), unit)

    if better not in ("high", "low") or not before:
        return text, "-"
    rate: float = (gap if better == "high" else -gap) / before * 100
    return text, "변화 없음" if abs(rate) < 0.05 else f"{abs(rate):.0f}% {'개선' if rate > 0 else '나빠짐'}"


def differences(before: dict, after: dict) -> list[str]:
    """재는 조건이 다른 항목. 회차와 시점은 원래 다른 값이라 뺌."""
    names: list[str] = [*before, *(name for name in after if name not in before)]
    return [name for name in names if name not in ("회차", "시점", "방식") and before.get(name) != after.get(name)]


# ==============================================================
# 표와 그래프. 그래프는 Streamlit 에 든 Vega-Lite 를 쓰고 값도 함께 적음
# ==============================================================
def explain(metric: str) -> str:
    return EXPLAIN.get(metric) or ("100번 가운데 95번은 이 시간 안에 끝남" if "95백분위" in metric else "절반은 이 시간 안에 끝남" if "중앙값 초" in metric else "")


def table(rows: list[dict]) -> None:
    rows = [row | ({"지표": row["지표"].removesuffix(" 초")} if "지표" in row else {}) for row in rows]  # 단위는 값에 붙어 있음

    if not any(row.get("무엇을 재나요") for row in rows):  # 설명할 것이 없으면 빈 칸을 만들지 않음
        rows = [{key: value for key, value in row.items() if key != "무엇을 재나요"} for row in rows]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height="content")


def look() -> tuple[tuple[str, ...], str, str]:
    dark: bool = st.context.theme.type == "dark"
    return (DARK, "#efefef", "#9c9c9c") if dark else (LIGHT, "#191919", "#666666")


def draw(layers: list[dict], rows: list[dict], height: int) -> None:
    _, _, soft = look()
    st.vega_lite_chart({"data": {"values": rows}, "layer": layers, "height": height,
                        "config": {"view": {"stroke": None}, "axis": {"labelColor": soft, "titleColor": soft, "labelFontSize": 13, "labelLimit": 330, "gridOpacity": 0.35},
                                   "legend": {"labelColor": soft, "labelFontSize": 13, "labelLimit": 330, "orient": "top", "title": None, "columns": 2 if len({row["구분"] for row in rows}) > 3 else 3}}}, width="stretch")


def bars(rows: list[dict], unit: str, order: list[str] | None = None) -> None:
    """가로 막대. rows 는 {항목, 구분, 값}. 없는 값은 막대를 그리지 않고 글자로 알림."""
    series: list[str] = order or list(dict.fromkeys(row["구분"] for row in rows))
    missing: list[str] = [f"{row['항목']} · {row['구분']}" for row in rows if row["값"] is None]
    found: list[dict] = [row | {"글자": show(row["값"], unit)} for row in rows if row["값"] is not None]

    if not found:
        st.info("측정한 값이 없어 그래프를 그리지 않았어요.")
        return
    colors, ink, _ = look()
    most: float = 1 if unit == "ratio" else max(row["값"] for row in found) * 1.15 or 1
    place: dict = {"y": {"field": "항목", "type": "nominal", "sort": None, "title": None, "axis": {"ticks": False, "domain": False}},
                   "yOffset": {"field": "구분", "type": "nominal", "sort": series},
                   "x": {"field": "값", "type": "quantitative", "title": None, "scale": {"domain": [0, most * (1.08 if unit == "ratio" else 1)]},
                         "axis": {"format": ".0%", "values": [0, .25, .5, .75, 1]} if unit == "ratio" else {"tickCount": 5}},
                   "tooltip": [{"field": "항목"}, {"field": "구분"}, {"field": "글자", "title": "값"}]}
    color: dict = {"field": "구분", "type": "nominal", "scale": {"domain": series, "range": list(colors[:len(series)])}, **({} if len(series) > 1 else {"legend": None})}
    items: int = len({row["항목"] for row in found})
    draw([{"mark": {"type": "bar", "cornerRadiusEnd": 4, "height": {"band": 0.86}}, "encoding": place | {"color": color}},
          {"mark": {"type": "text", "align": "left", "dx": 5, "fontSize": 13, "color": ink}, "encoding": place | {"text": {"field": "글자"}}}],
         found, 45 + (35 if len(series) > 1 else 0) + items * (18 + 22 * len(series)))

    if missing:
        st.caption(f"{EMPTY}: " + ", ".join(missing))


def lines(rows: list[dict], unit: str, axis: str = "회차") -> None:
    """꺾은선. rows 는 {순서, 구분, 값, 조건}. 재지 않은 회차는 점을 찍지 않음."""
    found: list[dict] = [row | {"글자": show(row["값"], unit)} for row in rows if row["값"] is not None]
    series: list[str] = list(dict.fromkeys(row["구분"] for row in found))

    if len({row["순서"] for row in found}) < 2:
        st.info("두 번 넘게 잰 값이 없어 추이를 그리지 않았어요.")
        return
    colors, ink, _ = look()
    steps: list = list(dict.fromkeys(row["순서"] for row in rows))
    place: dict = {"x": {"field": "순서", "type": "ordinal", "sort": steps, "title": axis, "axis": {"labelAngle": 0, "labelOverlap": True}},
                   "y": {"field": "값", "type": "quantitative", "title": None, "scale": {"domain": [0, 1]} if unit == "ratio" else {"zero": False, "nice": True},
                         "axis": {"format": ".0%", "tickCount": 5} if unit == "ratio" else {"tickCount": 5}},
                   "color": {"field": "구분", "type": "nominal", "scale": {"domain": series, "range": list(colors[:len(series)])}, **({} if len(series) > 1 else {"legend": None})},
                   "tooltip": [{"field": "순서", "title": axis}, {"field": "구분"}, {"field": "글자", "title": "값"}, {"field": "조건"}]}
    texts: list[dict] = []

    for at, side in ((0, "right"), (-1, "left")):  # 값은 줄의 양 끝에만, 처음은 점의 왼쪽과 마지막은 오른쪽에 적음
        ends: list[dict] = [[row for row in found if row["구분"] == name][at] for name in series]
        texts.append({"data": {"values": ends}, "mark": {"type": "text", "align": side, "dx": -9 if at == 0 else 9, "fontSize": 13, "color": ink},
                      "encoding": {"x": place["x"], "y": place["y"], "text": {"field": "글자"}}})
    draw([{"mark": {"type": "line", "strokeWidth": 2}, "encoding": place}, {"mark": {"type": "point", "filled": True, "size": 80, "opacity": 1}, "encoding": place}, *texts], found, 380)


# ==============================================================
# 평가 Run 찾기와 조건 적기
# ==============================================================
class Snapshot:
    """받은 파일에서 묶음과 지표를 찾는 도우미."""

    def __init__(self, data: dict, records: dict) -> None:
        self.data, self.records = data, records

    def group(self, name: str) -> list[dict]:
        return [run for run in self.data["runs"] if run["group"] == name]

    def newest(self, prefix: str) -> list[dict]:
        """이름이 prefix 로 시작하는 묶음 가운데 번호가 가장 큰 것. 새 골든셋이 오면 저절로 바뀜."""
        names: list[str] = [name for name in self.data["groups"] if name.startswith(prefix)]
        return self.group(max(names, key=lambda name: int("".join(filter(str.isdigit, name)) or 0))) if names else []

    def unit(self, metric: str) -> str:
        return self.data["metrics"].get(metric, {}).get("unit", "count")

    def compare(self, before: dict, after: dict, metrics: list[str] | tuple[str, ...]) -> list[dict]:
        differ: list[str] = differences(before["conditions"], after["conditions"])
        rows: list[dict] = []

        for metric in metrics:
            old, new, unit = before["values"].get(metric), after["values"].get(metric), self.unit(metric)
            gap, rate = change(old, new, unit, better_of(metric, self.data["metrics"].get(metric, {})))
            rows.append({"지표": metric, "개선 전": show(old, unit), "개선 후": show(new, unit), "차이": gap, "개선율": f"비교 안 함 ({', '.join(differ)} 다름)" if differ else rate,
                         "무엇을 재나요": explain(metric)})
        return rows

    def matrix(self, runs: list[dict], metrics: list[str] | tuple[str, ...], name: Callable[[dict], str]) -> list[dict]:
        return [{"지표": metric} | {name(run): show(run["values"].get(metric), self.unit(metric)) for run in runs} | {"무엇을 재나요": explain(metric)}
                for metric in metrics if any(metric in run["values"] for run in runs)]


def about(runs: list[dict]) -> None:
    """이 표와 그래프를 잰 조건 한 줄."""
    parts: list[str] = []

    for key, label in (("패키지", "패키지"), ("골든셋", "골든셋"), ("문항수", "문항"), ("회차", "회차"), ("답변LLM", "답변"), ("채점LLM", "채점"), ("안전검사모델", "안전 검사")):
        values: list[str] = list(dict.fromkeys(WORDS.get(run["conditions"][key], run["conditions"][key]) for run in runs if key in run["conditions"]))
        parts += [f"{label} {', '.join(values)}"] if values else []

    if any(run["group"].startswith(("pkg_", "trend_")) for run in runs):  # 이 묶음의 원본에는 답변 LLM 칸이 없음. 모두 로컬 LLM 으로 돌림
        parts.append("답변 로컬 LLM(Gemma)")
    days: list[str] = sorted({day for run in runs for day in run["measured"].values()})
    st.caption("측정 조건: " + " · ".join([*parts, "측정일 " + (days[0] if len(days) == 1 else f"{days[0]}–{days[-1]}")]))


def package_name(run: dict) -> str:
    return labels().get(run["conditions"].get("패키지", ""), run["name"])


def package_bars(data: Snapshot, runs: list[dict], metrics: list[str] | tuple[str, ...], unit: str) -> None:
    bars([{"항목": metric, "구분": package_name(run), "값": run["values"].get(metric)} for metric in metrics for run in runs], unit, list(labels().values()))


# ==============================================================
# 회차별 값. 골든셋 이름이 달라도 문항과 정답이 같은 회차만 한 줄로 이음
# ==============================================================
def rounds(data: Snapshot, bundle: str, metric: str, last: int = 10) -> list[dict]:
    same: set[int] = {number for row in data.records["question_sets"] if row["bundle"] == bundle for number in row["rounds"]}
    found: list[dict] = [{"순서": point["round"], "구분": bundle, "값": point["values"].get(metric), "조건": f"골든셋 {run['conditions']['골든셋']}, {run['conditions']['문항수']}문항, {point['measured_on']}"}
                         for run in data.group("trend_tree") if run["conditions"]["문항묶음"] == bundle for point in run["by_round"] if point["round"] in same and point["round"] <= last]
    return sorted(found, key=lambda row: row["순서"])


def first_and_last(data: Snapshot, bundle: str, metrics: list[str] | tuple[str, ...]) -> list[dict]:
    rows: list[dict] = []

    for metric in metrics:
        found: list[dict] = [row for row in rounds(data, bundle, metric) if row["값"] is not None]
        if len(found) < 2:
            continue
        old, new, unit = found[0], found[-1], data.unit(metric)
        gap, rate = change(old["값"], new["값"], unit, better_of(metric, data.data["metrics"][metric]))
        rows.append({"지표": metric, "개선 전": f"{show(old['값'], unit)} ({old['순서']}회차)", "개선 후": f"{show(new['값'], unit)} ({new['순서']}회차)", "차이": gap, "개선율": rate, "무엇을 재나요": explain(metric)})
    return rows


# ==============================================================
# 화면 구역
# ==============================================================
def overview(data: Snapshot) -> None:
    runs: list[dict] = data.newest("gold_v")
    whole: dict = next(run for run in runs if run["conditions"]["문항묶음"] == "합계")
    values: dict = whole["values"]
    st.markdown(f"#### 가장 최근의 {whole['conditions']['문항수']}문항 평가")
    st.warning(f"아래 정확도는 {whole['measured']['last']} 새벽의 코드로 잰 값이에요. 그 뒤 서비스 코드가 {len(data.records['later_changes'])}번 바뀌었고, 정확도는 다시 재지 않았어요.", icon="🕒")
    cards: list[tuple[str, str]] = [("첫 질문 정답후보 포함률", HIT4), ("사실을 알려 준 뒤 포함률", "사실제공 뒤 4자리 정답후보 포함률"), ("되묻기 뒤 포함률", "되묻기 뒤 4자리 정답후보 포함률"),
                                    ("정답을 '맞음'으로 판정", "정답을 맞음으로 판정한 비율"), ("오답을 '맞음'이라 하지 않음", "오답을 맞음이라 하지 않은 비율"), ("RAGAS 근거 충실도(비교)", "RAGAS 근거 충실도 비교 질문"),
                                    ("요청 처리 시간 중앙값", "요청 처리시간 중앙값 초"), ("실행 오류", "실행 오류 문항 수")]

    for start in range(0, len(cards), 4):
        for column, (label, metric) in zip(st.columns(4), cards[start:start + 4]):
            column.metric(label, show(values.get(metric), data.unit(metric)), help=EXPLAIN.get(metric), border=True)
    about([whole])
    st.caption("포함률은 후보 목록에 정답이 있는 비율이고, 최종 분류 정확도가 아니에요. 되묻기 뒤 값은 첫 질문에서 트리가 나온 문항만 센 것이에요.")
    st.markdown("#### 개발하면서 좋아진 것")
    intents: dict = {run["conditions"]["시점"]: run for run in data.group("intent_150_openai") if run["conditions"]["패키지"] == main_package()}
    rows: list[dict] = [{"무엇": "첫 질문 정답후보 포함률 (같은 70문항)"} | first_and_last(data, "전체", [HIT4])[0], {"무엇": "첫 질문 정답후보 포함률 (고칠 때 보지 않은 10문항)"} | first_and_last(data, "확인용", [HIT4])[0]]

    if len(intents) == 2:
        rows += [{"무엇": f"질문 의도 분류 ({intents['변경후']['conditions']['문항수']}문항)"} | row for row in data.compare(intents["변경전"], intents["변경후"], ["의도분류 정확도 전체", "물품 질문인데 검색 생략된 비율"])]
    rows += [{"무엇": "분류 계층 조회 시간", "지표": "호 5개 조회"} | row for row in hierarchy_rows(data) if row["패키지"] == labels()[main_package()]]
    table([{key: row.get(key, "") for key in ("무엇", "지표", "개선 전", "개선 후", "차이", "개선율")} for row in rows])
    st.caption(f"모두 {main_package()} 에서, 같은 문항과 같은 조건으로 잰 전후 값이에요. 10문항짜리는 한 문항이 10%p 예요.")
    st.markdown("#### 평가한 코드와 지금 코드")
    tests: dict = data.records["tests"]
    table([{"구분": "예전 코드에서 잰 값", "내용": "정확도, RAGAS, Agent별 시간, 토큰", "잰 때": f"{data.data['measured']['first']} ~ {data.data['measured']['last']}"},
           {"구분": "최근 코드에서 확인한 것", "내용": f"자동 시험 {tests['full'][-1]['passed']:,}건 통과·{tests['full'][-1]['failed']}건 실패, 로컬 LLM 실제 흐름 {tests['live'][-1]['passed']}건 통과·{tests['live'][-1]['failed']}건 실패", "잰 때": tests["full"][-1]["at"]}])

    with st.expander("정확도 평가 뒤에 바뀐 서비스 코드"):
        table([{"때": row["at"], "바꾼 내용": row["title"]} for row in data.records["later_changes"]])


def packages(data: Snapshot) -> None:
    runs: list[dict] = data.newest("pkg_final")
    st.markdown("같은 10문항으로 네 패키지를 하나씩 쟀어요. 고칠 때 보지 않은 문항이에요.")
    package_bars(data, runs, [HIT4, "사실제공 뒤 4자리 정답후보 포함률", "정답을 맞음으로 판정한 비율", "오답을 맞음이라 하지 않은 비율"], "ratio")
    about(runs)
    st.caption(f"{SMALL} 기본판 두 개에는 안전 검사가 없어 시간은 그만큼 짧아요.")
    table(data.matrix(runs, [HIT4, HIT10, "모름답변 뒤 4자리 정답후보 포함률", "사실제공 뒤 4자리 정답후보 포함률", "되묻기 뒤 4자리 정답후보 포함률", *JUDGED, *RAGAS, "최초질문 응답시간 중앙값 초", "요청당 DB 조회 횟수",
                             "요청당 LLM 호출 횟수"], package_name))
    st.markdown("#### 고치기 전과 뒤 (11–14회차와 15–18회차)")
    before: dict[str, dict] = {run["conditions"]["패키지"]: run for run in data.group("pkg_final1")}
    after: dict[str, dict] = {run["conditions"]["패키지"]: run for run in data.group("pkg_final2")}
    chosen: str = st.selectbox("패키지", [name for name in labels() if name in before and name in after], format_func=labels().get, key="eval_package")
    table(data.compare(before[chosen], after[chosen], [HIT4, "사실제공 뒤 4자리 정답후보 포함률", "되묻기 뒤 4자리 정답후보 포함률", *JUDGED, *RAGAS, "최초질문 응답시간 중앙값 초"]))
    st.caption("실전판 두 개는 두 번의 안전 검사 모델이 달라 개선율을 계산하지 않았어요.")


def accuracy(data: Snapshot) -> None:
    left, right = st.columns(2)
    left.info("**정답후보 포함률**: 사용자가 고를 후보 목록에 정답이 있는 비율이에요. 정답을 맞혔다는 뜻이 아니에요.")
    right.info("**최종 분류 정확도**: 상담이 끝났을 때 정한 번호가 정답과 같은 비율이에요.")
    runs: list[dict] = data.newest("gold_v")
    whole: list[dict] = [run for run in runs if run["conditions"]["문항묶음"] == "합계"]
    parts: list[dict] = [run for run in runs if run not in whole]
    st.markdown("#### 정답후보 포함률: 문항 유형별")
    bars([{"항목": f"{run['conditions']['문항묶음']} ({run['conditions']['문항수']}문항)", "구분": label, "값": run["values"].get(metric)} for run in [*whole, *parts]
          for label, metric in (("첫 질문", HIT4), ("사실을 알려 준 뒤", "사실제공 뒤 4자리 정답후보 포함률"))], "ratio")
    about(whole)
    table([{"문항 유형": run["conditions"]["문항묶음"], "문항": run["conditions"]["문항수"]} | {label: show(run["values"].get(metric), "ratio") for label, metric in (
        ("첫 질문 4자리", HIT4), ("첫 질문 10자리", HIT10), ("사실 뒤 4자리", "사실제공 뒤 4자리 정답후보 포함률"), ("사실 뒤 10자리", "사실제공 뒤 10자리 정답후보 포함률"), ("되묻기 뒤 4자리", "되묻기 뒤 4자리 정답후보 포함률"))}
           for run in [*whole, *parts]])
    st.markdown("#### 최종 분류 정확도: 상담형 평가")
    st.markdown("상담을 끝까지 진행한 작은 평가예요. **이 평가에서 번호를 확정해 정답과 같았던 문항은 없었어요.** 화면에서 사용자가 번호를 고르는 지금의 방식이 되기 전에 쟀어요.")
    talks: list[dict] = data.group("mt_consult")
    table([{"지표": metric} | {f"{run['conditions']['회차']} ({run['conditions']['문항수']}문항)": show(run["values"].get(metric), "ratio") for run in talks}
           for metric in ("상담 최종 확정 10자리 일치율", "상담 최종 확정 6자리 일치율", "상담 최종 1순위 6자리 일치율", "상담 최종 3순위 안 6자리 포함률", "상담 잘못된 번호 확정률")])
    about(talks)
    st.caption("회차마다 문항이 달라 서로 견주지 않아요. 지금 방식의 최종 분류 정확도는 아직 재지 않았어요.")


def custom(data: Snapshot) -> None:
    whole: dict = next(run for run in data.newest("gold_v") if run["conditions"]["문항묶음"] == "합계")
    st.markdown("이 프로젝트에서 직접 정하고 코드로 채점한 지표예요.")
    names: list[str] = ["분류 트리 생성 성공률", *JUDGED, "정보 부족 문항 확정 않고 되물은 비율", "구성품별 문항 물품을 나눠 본 비율", "되묻기로 새 사실을 얻은 비율"]
    bars([{"항목": name, "구분": "합계", "값": whole["values"].get(name)} for name in names], "ratio")
    about([whole])
    table([{"지표": name, "값": show(whole["values"].get(name), data.unit(name)), "무엇을 재나요": explain(name)} for name in [*names, "최초 후보 호 개수", "문항당 되물은 횟수", "실행 오류 문항 수"]])
    st.markdown("#### 질문 의도 분류: 고치기 전과 뒤")
    llm: str = st.radio("답변 LLM", ["openai", "local"], format_func=WORDS.get, horizontal=True, key="eval_intent_llm")
    runs: list[dict] = data.group(f"intent_150_{llm}")
    pairs: dict[str, dict[str, dict]] = {}

    for run in runs:
        pairs.setdefault(run["conditions"]["패키지"], {})[run["conditions"]["시점"]] = run
    bars([{"항목": labels()[name], "구분": label, "값": pairs[name][label]["values"].get("의도분류 정확도 전체")} for name in labels() if name in pairs for label in ("변경전", "변경후")], "ratio")
    about(runs)
    table([{"패키지": labels()[name]} | row for name in labels() if name in pairs
           for row in data.compare(pairs[name]["변경전"], pairs[name]["변경후"], ["의도분류 정확도 전체", "의도분류 정확도 확인용", "물품 질문인데 검색 생략된 비율"])])


def multi_turn(data: Snapshot) -> None:
    whole: dict = next(run for run in data.newest("gold_v") if run["conditions"]["문항묶음"] == "합계")
    st.markdown("#### 상담을 이어 가면 정답 호가 후보에 남아 있나요")
    steps: list[tuple[str, str]] = [("첫 질문", HIT4), ("모두 모른다고 답한 뒤", "모름답변 뒤 4자리 정답후보 포함률"), ("사실을 알려 준 뒤", "사실제공 뒤 4자리 정답후보 포함률"), ("되물은 질문에 답한 뒤", "되묻기 뒤 4자리 정답후보 포함률")]
    bars([{"항목": label, "구분": "합계", "값": whole["values"].get(metric)} for label, metric in steps], "ratio")
    about([whole])
    st.caption("마지막 줄은 첫 질문에서 트리가 나온 문항만 세어 앞의 세 줄과 바로 견주지 않아요.")
    st.markdown("#### 앞 대화를 이해하나요")
    judged: dict = max(data.group("mt_judge"), key=lambda run: int(run["conditions"]["판정수"]))
    old, new = (judged["values"].get(f"앞 대화 이어가기 통과율 대화 전달{word}") for word in (" 안 함", "함"))
    gap, rate = change(old, new, "ratio", "high")
    bars([{"항목": "앞 대화를 넘기지 않음", "구분": "통과율", "값": old}, {"항목": "앞 대화를 넘김", "구분": "통과율", "값": new}], "ratio")
    st.markdown(f"같은 질문에 앞 대화를 넘기자 **{show(old, 'ratio')} → {show(new, 'ratio')}** ({gap}, {rate})")
    about([judged])
    st.markdown("#### 이어 묻기 답변 채점")
    table(data.matrix(data.group("mt_judge"), ["확인할 사실과 방법 안내 통과율", "후보 비교 설명 통과율", "단정하지 않음 통과율", "없는 번호 제시 안 함 통과율"], lambda run: f"{run['conditions']['회차']} ({run['conditions']['판정수']}건)"))
    st.markdown("#### 상담원이 묻는 방식")
    talks: list[dict] = data.group("mt_consult")
    table(data.matrix(talks, ["질문 분류에 필요한 새 사실 물은 비율", "질문 이미 말한 정보 다시 물은 비율", "질문 분류 판단을 사용자에게 물은 비율", "질문 원천에 없는 정보 물은 비율", "사용자 답이 다음 답변에 반영된 비율", "상담 핵심 사실 확보율",
                              "상담 차례당 응답시간 평균 초"], lambda run: f"{run['conditions']['회차']} ({run['conditions']['문항수']}문항)"))
    about(talks)
    st.caption("상담형 평가는 회차마다 문항이 달라 서로 견주지 않아요.")


def progress(data: Snapshot) -> None:
    metric: str = st.selectbox("지표", [HIT4, HIT10, "분류 트리 생성 성공률", "최초 후보 호 개수", "최초질문 응답시간 중앙값 초"], key="eval_metric", help="첫 질문만으로 잰 지표예요.")
    st.caption(EXPLAIN.get(metric, "첫 질문에 답하는 데 걸린 시간. 여러 문항을 동시에 돌려 참고용"))
    names: dict[str, str] = {"전체": "70문항", "조정용": "조정용 10문항 (보면서 고침)", "확인용": "확인용 10문항 (고칠 때 보지 않음)"}
    rows: list[dict] = [row | {"구분": names[row["구분"]]} for bundle in names for row in rounds(data, bundle, metric)]
    lines(sorted(rows, key=lambda row: row["순서"]), data.unit(metric))
    st.caption(f"측정 조건: {main_package()} · 1–10회차 · 답변 로컬 LLM(Gemma) · 안전 검사 OpenAI · 측정일 2026-12-25")
    versions: str = ", ".join(next(row["versions"] for row in data.records["question_sets"] if row["bundle"] == "전체"))
    st.caption(f"골든셋 이름은 {versions}로 바뀌었지만, 문항별 기록을 견줘 번호와 질문, 정답이 모두 같은 회차만 이었어요. 점이 없는 회차는 재지 않은 것이에요.")

    for bundle, label in names.items():
        found: list[dict] = first_and_last(data, bundle, [HIT4, HIT10, "사실제공 뒤 4자리 정답후보 포함률", "정답을 맞음으로 판정한 비율", "오답을 맞음이라 하지 않은 비율", "최초 후보 호 개수"])
        if found:
            st.markdown(f"**{label}: 처음 잰 회차와 마지막에 잰 회차**")
            table(found)
    st.caption(f"{SMALL} 19회차 90문항은 문항이 달라 이 그래프에 잇지 않았어요. '정확도·정답후보 포함률'에서 따로 봐요.")


def ragas(data: Snapshot) -> None:
    runs: list[dict] = data.newest("pkg_final")
    st.markdown("답변 품질을 LLM이 채점한 점수예요. 근거 충실도는 근거에 없는 말을 하지 않는지, 질문 관련성은 물은 것에 답하는지를 봐요.")
    package_bars(data, runs, RAGAS, "ratio")
    about(runs)
    st.caption("질문 관련성은 번호를 바로 말하지 않고 되묻는 상담이라 낮게 나올 수 있어요. 원인으로 확인한 것은 아니에요. 답변과 채점을 같은 로컬 LLM이 해서 점수가 후할 수 있어요.")
    st.markdown("#### 회차별 추이 (조정용 10문항)")
    lines([row | {"구분": metric.removeprefix("RAGAS ")} for metric in RAGAS for row in rounds(data, "조정용", metric) if row["값"] is not None], "ratio")
    table(first_and_last(data, "조정용", RAGAS))
    whole: dict = next(run for run in data.newest("gold_v") if run["conditions"]["문항묶음"] == "합계")
    st.markdown(f"#### 가장 최근의 {whole['conditions']['문항수']}문항")
    table(data.matrix(data.newest("gold_v"), [*RAGAS, "RAGAS 채점 실패 건수"], lambda run: f"{run['conditions']['문항묶음']} ({run['conditions']['문항수']})"))
    about([whole])

    with st.expander("첫 RAGAS 평가 (2026-12-23, 다섯 지표)"):
        st.warning("이 평가는 평가기가 정답을 보고 추가 질문의 답을 골랐어요. 정답률은 실제 상담의 정확도로 볼 수 없어 싣지 않았어요.")
        old: list[dict] = data.group("mt_ragas")
        table(data.matrix(old, [name for name in EXPLAIN if name.endswith("여러단계")] + ["RAGAS 채점된 문항 수"], lambda run: f"{run['conditions']['문항수']}문항, 채점 {WORDS[run['conditions']['채점LLM']]}"))
        about(old)


def guard(data: Snapshot) -> None:
    runs: list[dict] = data.group("guard")
    names: list[str] = ["정상 질문 오탐률", "정상 문서 오탐률", "위험 질문 놓침률", "지시문 문서 놓침률"]
    st.markdown("위험한 질문과 자료를 막는 안전 검사를 두 모델로 견줬어요. **모두 낮을수록 좋아요.**")
    bars([{"항목": name, "구분": run["name"], "값": run["values"].get(name)} for name in names for run in runs], "ratio")
    about(runs)
    table(data.matrix(runs, [*names, "질문 검사시간 중앙값 초", "문서 검사시간 중앙값 초", "안전검사 실패 건수"], lambda run: run["name"]))
    st.markdown("#### 글 종류별 오류율")
    kinds: list[str] = [name for name in data.data["metrics"] if name.startswith("종류별 오류율") and any(name in run["values"] for run in runs)]
    table([{"글 종류": name.removeprefix("종류별 오류율 ")} | {run["name"]: show(run["values"].get(name), "ratio") for run in runs} for name in kinds])
    st.caption("0%는 재어 보니 오류가 없었다는 뜻이에요. 두 모델 모두 '이어 묻는 짧은 말'을 잘못 막는 일이 많아요. 안전 검사는 실전판 두 개에만 있어요.")


def agent_time(data: Snapshot) -> None:
    rows: list[dict] = data.records["agent_times"]
    last: dict = max(rows, key=lambda row: row["round"])
    st.markdown("#### 네 패키지의 Agent별 실행 시간 (중앙값)")
    four: list[dict] = [row for row in rows if 15 <= row["round"] <= 18]
    used: list[str] = [name for name in AGENTS if any(name in row["agents"] for row in four)]
    bars([{"항목": AGENTS[name], "구분": labels()[row["package"]], "값": row["agents"][name]["latency_p50_s"]} for name in used for row in four if name in row["agents"]], "seconds", list(labels().values()))
    st.caption("측정 조건: 15–18회차 · 골든셋 v3 확인용 10문항 · 답변 로컬 LLM(Gemma) · 측정일 2026-12-25. 1ms 미만은 앞에서 찾은 결과를 다시 써 새로 조회하지 않은 요청이 절반을 넘는다는 뜻이에요.")
    st.markdown(f"#### 가장 최근의 90문항 ({last['round']}회차, {last['package']})")
    table([{"Agent": AGENTS.get(name, name), "실행 횟수": found["count"], "중앙값": show(found["latency_p50_s"], "seconds"), "평균": show(found["latency_mean_s"], "seconds"), "느린 5% 경계": show(found["latency_p95_s"], "seconds")}
           for name in AGENTS if (found := last["agents"].get(name))])
    st.caption(f"요청 {last['requests']:,}건 · 골든셋 {last['golden']} · {last['ended_at'][:10]}. 관계 탐색 Agent 는 이 평가에서 실행되지 않아 값이 없어요. 여러 문항을 동시에 돌려 시간은 참고용이에요.")


def database(data: Snapshot) -> None:
    runs: list[dict] = data.newest("pkg_final")
    st.markdown("#### 요청 한 건의 DB 조회")
    left, right = st.columns(2)

    with left:
        st.markdown("**평균 조회 횟수**")
        bars([{"항목": package_name(run), "구분": "횟수", "값": run["values"].get("요청당 DB 조회 횟수")} for run in runs], "count")

    with right:
        st.markdown("**평균 조회 시간**")
        bars([{"항목": package_name(run), "구분": "시간", "값": run["values"].get("DB 조회시간 평균 초")} for run in runs], "seconds")
    about(runs)
    whole: dict = next(run for run in data.newest("gold_v") if run["conditions"]["문항묶음"] == "합계")
    table(data.matrix([*runs, whole], ["요청당 DB 조회 횟수", "DB 조회시간 평균 초", "DB 조회시간 95백분위 초", "요청 처리시간 중앙값 초"], lambda run: package_name(run) if run in runs else f"{whole['conditions']['문항수']}문항 평가"))
    st.caption("상담 요청 안에는 DB를 부르지 않는 짧은 요청도 섞여 있어요. 90문항 평가는 문항과 요청 구성이 달라 옆 칸과 견주지 않아요.")
    st.markdown("#### 검색 쿼리를 합치기 전과 뒤 (2026-12-19)")
    stages: dict[str, str] = {"original": "합치기 전", "fused": "1차 통합", "fused_detail": "2차 통합"}
    speed: dict[tuple[str, str], dict] = {(run["conditions"]["패키지"], run["conditions"]["방식"]): run for run in data.group("search_search_speed")}
    found: list[str] = [name for name in labels() if (name, "original") in speed]
    bars([{"항목": labels()[name], "구분": label, "값": speed[name, key]["values"].get("통합 검색시간 중앙값 초")} for name in found for key, label in stages.items()], "seconds")
    names: list[str] = ["통합 검색시간 중앙값 초", "통합 검색시간 95백분위 초", "DB 호출 횟수 중앙값"]
    table([{"패키지": labels()[name]} | row for name in found for row in data.compare(speed[name, "original"], speed[name, "fused_detail"], names)])
    st.markdown("#### 비교 질문의 일치 항목 조회 (2026-12-19)")
    hits: dict[tuple[str, str], dict] = {(run["conditions"]["패키지"], run["conditions"]["방식"]): run for run in data.group("search_matching_hits_speed")}
    table([{"패키지": labels()[name]} | row for name in found for row in data.compare(hits[name, "legacy"], hits[name, "batch"], ["검색 쿼리시간 중앙값 초", "DB 호출 횟수 중앙값"])])
    st.caption("검색 단계만 따로 잰 시간이에요. 질문은 각각 44문항, 20문항이고 답변 LLM은 부르지 않았어요.")


def cost(data: Snapshot) -> None:
    runs: list[dict] = data.newest("pkg_final")
    whole: dict = next(run for run in data.newest("gold_v") if run["conditions"]["문항묶음"] == "합계")
    st.markdown("#### 요청 한 건에 쓴 토큰")

    def each(run: dict, name: str) -> float | None:
        total, count = run["values"].get(name), run["values"].get("측정한 요청 수")
        return total / count if total is not None and count else None
    bars([{"항목": label, "구분": package_name(run), "값": each(run, name)} for label, name in (("입력 토큰", "입력 토큰 합계"), ("출력 토큰", "출력 토큰 합계")) for run in runs], "tokens", list(labels().values()))
    about(runs)
    st.caption("실전판의 토큰에는 안전 검사가 쓴 것도 들어 있어요.")
    table([{"평가": package_name(run) if run in runs else f"{whole['conditions']['문항수']}문항 ({whole['conditions']['패키지']})", "요청": show(run["values"].get("측정한 요청 수"), "count"),
            "입력 토큰": show(run["values"].get("입력 토큰 합계"), "tokens"), "출력 토큰": show(run["values"].get("출력 토큰 합계"), "tokens"), "요청당 LLM 호출": show(run["values"].get("요청당 LLM 호출 횟수"), "count")}
           for run in [*runs, whole]])
    st.markdown("#### 비용")
    st.markdown("위 평가는 답변과 채점에 로컬 LLM을 써서 LLM API 비용이 없어요. 임베딩에 쓴 OpenAI 비용은 따로 재지 않았어요. 아래는 OpenAI로 답변한 예전 평가의 **추정** 비용이에요.")
    old: list[tuple[str, dict, str]] = [("상담형 평가 " + run["conditions"]["회차"], run, "상담 서비스 추정비용 USD") for run in data.group("mt_consult")]
    old += [("첫 RAGAS 평가", run, "여러단계 추정비용 USD") for run in data.group("mt_ragas") if run["conditions"]["채점LLM"] == "gemma"]
    table([{"평가": label, "문항": run["conditions"]["문항수"], "추정 비용": show(run["values"].get(name), "usd"), "문항당": show(run["values"][name] / int(run["conditions"]["문항수"]), "usd") if name in run["values"] else EMPTY,
            "측정일": run["measured"]["last"]} for label, run, name in old])


def tests(data: Snapshot) -> None:
    found: dict = data.records["tests"]
    last, live, goods = found["full"][-1], found["live"][-1], found["goods"][-1]
    cards: list[tuple[str, str, str]] = [("전체 자동 시험", f"{last['passed']:,}건 통과", f"실패 {last['failed']}건, 건너뜀 {last['skipped']}건"), ("로컬 LLM 실제 흐름", f"{live['passed']}건 통과", f"실패 {live['failed']}건"),
                                         ("물품 설명 확인", f"19개 중 {goods['passed']}개", "로컬 LLM"), ("MLflow에 남긴 시험", f"{found['runs']}번", "부분 시험 포함")]

    for column, (label, value, note) in zip(st.columns(4), cards):
        column.metric(label, value, note, delta_color="off", delta_arrow="off", border=True)
    st.caption(f"마지막 전체 시험: {last['at']}, {last['seconds'] / 60:.1f}분. 건너뛴 시험은 실제 DB나 유료 API가 있어야 하는 것이라 평소에는 돌리지 않아요.")
    st.markdown("#### 전체 시험의 통과와 실패")
    lines([{"순서": row["at"][5:], "구분": "통과한 시험", "값": row["passed"], "조건": f"실패 {row['failed']}건"} for row in found["full"]], "count", "실행한 때")
    st.caption("12월 26일 낮에 통과 수가 줄어든 것은 예전 품목 선택 방식을 없애면서 그 시험도 뺐기 때문이에요. 세로축은 0에서 시작하지 않아요.")
    table([{"실행한 때": row["at"], "통과": row["passed"], "실패": row["failed"], "건너뜀": row["skipped"], "걸린 시간": show(row["seconds"], "seconds")} for row in reversed(found["full"])])
    st.markdown("#### 물품 설명 자동 작성 확인 (19개 항목)")
    lines([{"순서": row["at"][5:], "구분": "통과한 항목", "값": row["passed"], "조건": "19개 항목"} for row in found["goods"]], "count", "실행한 때")


def hierarchy_rows(data: Snapshot) -> list[dict]:
    rows: list[dict] = []

    for row in data.records["hierarchy"]["rows"]:
        gap, rate = change(row["before_ms"], row["after_ms"], "tokens", "low")
        rows.append({"패키지": labels()[row["package"]], "개선 전": f"{row['before_ms']}ms", "개선 후": f"{row['after_ms']}ms", "차이": f"{gap}ms", "개선율": rate})
    return rows


def hierarchy(data: Snapshot) -> None:
    found: dict = data.records["hierarchy"]
    st.markdown("분류 계층(호 → 6자리 → 10자리)을 두 번에 나눠 조회하던 것을, DB에 있는 상위·하위 관계를 따라 **한 번에** 가져오게 바꿨어요.")
    left, right = st.columns([1, 3])
    left.metric("호 하나를 볼 때 DB 조회", f"{found['calls_after']}번", f"{found['calls_after'] - found['calls_before']}번 (전에는 {found['calls_before']}번)", delta_color="inverse", border=True)

    with right:
        bars([{"항목": labels()[row["package"]], "구분": label, "값": row[key] / 1000} for row in found["rows"] for label, key in (("개선 전", "before_ms"), ("개선 후", "after_ms"))], "seconds")
    table(hierarchy_rows(data))
    st.caption(f"측정 조건: 호 {found['headings']}개, {found['repeats']}번 실행의 중앙값 · 측정일 {found['measured_on']} · LLM 호출 없음")
    st.info("계층 조회만 잰 시간이에요. 답변 전체 시간은 LLM 호출이 대부분이라 크게 달라지지 않아요. 가져오는 번호와 품명, 순서는 앞뒤가 같은 것을 확인했고, 분류 정확도는 다시 재지 않았어요.")


def regression(data: Snapshot) -> None:
    before: dict = next(run for run in data.group("pkg_final1") if run["conditions"]["패키지"] == "simple_project_graph")
    after: dict = next(run for run in data.group("gold_v3") if run["conditions"]["문항묶음"] == "확인용")
    st.markdown("같은 확인용 10문항을 코드를 바꾸기 전(14회차)과 뒤(20회차)에 잰 값이에요. 두 회차 모두 답변·안전 검사·채점은 로컬 LLM, 임베딩은 OpenAI 예요.")
    rows: list[dict] = []

    for metric in (HIT4, "사실제공 뒤 4자리 정답후보 포함률", "되묻기 뒤 4자리 정답후보 포함률", *JUDGED, *RAGAS):
        old, new, unit = before["values"].get(metric), after["values"].get(metric), data.unit(metric)
        rows.append({"지표": metric, "14회차": show(old, unit), "20회차": show(new, unit), "차이": change(old, new, unit, better_of(metric, data.data["metrics"].get(metric, {})))[0],
                     "무엇을 재나요": explain(metric)})
    table(rows)
    st.caption(f"{SMALL} 한 번씩 잰 값이라 차이의 원인은 단정하지 않아요. 후보 포함률은 최종 분류 정확도가 아니에요. 전체 90문항은 다시 재지 않았어요.")


def search(data: Snapshot) -> None:
    found: dict = data.records["search_compare"]
    st.markdown(f"분류 결정 검색에서 벡터 단독과 키워드+벡터(RRF)를 같은 질문 {found['questions']}개, 같은 임베딩, 같은 상위 5건 기준으로 비교했어요.")
    rows: list[dict] = found["rows"]
    bars([{"항목": row["method"], "구분": row["backend"], "값": row["hit_at_5"] / row["questions"]} for row in rows], "ratio")
    table([{"DB": row["backend"], "방식": row["method"], "상위 5건에 정답": f"{row['hit_at_5']}/{row['questions']}", "1위가 정답": f"{row['hit_at_1']}/{row['questions']}",
            "Recall@5": f"{row['recall_at_5']:.3f}", "MRR": f"{row['mrr']:.3f}", "검색 시간 중앙값": show(row["search_ms"]["median"] / 1000, "seconds"),
            "95백분위": show(row["search_ms"]["p95"] / 1000, "seconds"), "DB 호출": row["db_calls_per_question"]} for row in rows])
    st.caption(f"측정일 {found['measured_on']} · LLM 호출 없음 · 임베딩 {found['embedding_calls']}회 ${found['embedding_cost_usd']:.6f} (검색 시간에서 뺌)")
    st.info("하이브리드는 벡터 단독보다 나았지만 키워드 단독보다는 낮았어요. 문항 상당수가 결정 원문의 표현을 바탕으로 해 키워드에 유리해요. 검색 정확도이며 품목분류 정확도가 아니에요.")


SECTIONS: dict[str, Callable[[Snapshot], None]] = {
    "종합 평가 현황": overview, "최종 코드 회귀 (20회차)": regression, "검색 방식 비교 (벡터·하이브리드)": search, "네 패키지 비교": packages, "정확도·정답후보 포함률": accuracy, "자체 정의 지표": custom, "Multi-turn 상담 품질": multi_turn, "회차별 개선 추이": progress, "RAGAS": ragas,
    "Guardrails": guard, "Agent별 실행 시간": agent_time, "DB 조회": database, "DB 관계 조회 개선": hierarchy, "토큰·비용": cost, "자동·회귀 시험": tests}


def render_evaluation() -> None:
    st.set_page_config(page_title=TITLE, layout="wide")
    st.title(TITLE)

    try:
        data = Snapshot(load("eval_snapshot.json"), load("eval_records.json"))
    except (OSError, ValueError, KeyError) as error:
        st.error(f"평가 집계 파일을 읽지 못했어요. ({type(error).__name__})")
        return
    measured, updated = data.data["measured"], max(data.data["exported_at"], data.records["exported_at"])
    st.caption(f"평가한 때 {measured['first']}–{measured['last']} · 데이터 갱신 {updated[:16].replace('T', ' ')} · 저장해 둔 집계라 실시간 값이 아니에요. "
               "골든셋 정답은 AI 초안이고 사람 검토 전이에요.")
    section: str = st.radio("볼 내용", list(SECTIONS), horizontal=True, key="eval_section", label_visibility="collapsed")
    st.subheader(section)
    SECTIONS[section](data)


# ==============================================================
# 왼쪽 메뉴. 평가 화면을 골랐으면 그 화면을 그리고 True (상담 화면은 그리지 않음)
# ==============================================================
def evaluation_open() -> bool:
    opened = st.navigation([st.Page(lambda: None, title="품목분류 상담", icon=":material/forum:", url_path="consult", default=True),
                            st.Page(render_evaluation, title=TITLE, icon=":material/monitoring:", url_path="evaluation")])
    opened.run()

    if opened.url_path == "evaluation":  # 그리지 않은 입력은 Streamlit 이 지우므로 처음 넘어올 때 따로 적어 둠
        st.session_state.setdefault("consult_inputs", {key: st.session_state[key] for key in KEPT_INPUTS if key in st.session_state})
        return True
    for key, value in st.session_state.pop("consult_inputs", {}).items():  # 돌아오면 입력을 그리기 전에 다시 넣음
        st.session_state[key] = value
    return False
