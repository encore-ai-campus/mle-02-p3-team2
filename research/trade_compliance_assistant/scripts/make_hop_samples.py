"""기존 그래프에서 1-hop·2-hop 경로를 탐색해 reports/07 문서를 만든다 (API·수집 없음).

PSR 원문과 사례 본문은 재배포 조건이 확인되지 않아 짧은 발췌와 식별자만 싣는다.
"""

from build_graph import load_graph
from poc_config import ROOT

GRAPH = load_graph()
OUT = ROOT / "reports" / "07_1hop_2hop_탐색_샘플.md"
URL_TARIFF = "https://www.data.go.kr/data/15051176/fileData.do"
URL_PSR = "https://www.customs.go.kr/ftaportalkor/ad/ftaTrtyPsr/psr.do"
URL_HS = "https://www.data.go.kr/data/15049722/fileData.do"
URL_CASE = "https://unipass.customs.go.kr/clip/prlstclsfsrch/retrieveDmstPrlstClsfCaseDtl.do?rrdcNo="
KIND = {"HSCode": "HS 코드", "OriginRule": "원산지결정기준", "FTAAgreement": "FTA 협정", "TariffRate": "관세율",
        "Country": "국가", "ClassificationCase": "품목분류사례", "LegalReference": "판단 근거"}


def props(node):
    return GRAPH.nodes[node]["props"]


def short(text, limit=36):
    text = " ".join(str(text).split())
    return text[:limit] + "…" if len(text) > limit else text


def label(node):
    p, kind = props(node), GRAPH.nodes[node]["node_type"]
    if kind == "HSCode":
        return f"HS {p['code']} {short(p['name_ko'], 24)}"
    if kind == "OriginRule":
        return f"{p['agreement_id']} 기준({p['rule_tags_derived'] or '태그 없음'}) “{short(p['rule_text_ko'])}”"
    if kind == "FTAAgreement":
        return f"{p['name_ko']} (발효 {short(p['effective_date_raw'], 20)})"
    if kind == "TariffRate":
        return f"{p['importer']} {p['national_code']} {p['agreement_id'] or p['rate_type']} {short(p['rate_raw'], 30)}"
    if kind == "Country":
        return p["name_ko"]
    if kind == "ClassificationCase":
        return f"{p['reference_no']} ({p['decision_date']}) {short(p['item_name'], 30)}"
    return p["label"]


def record(node):
    p, kind = props(node), GRAPH.nodes[node]["node_type"]
    return {"HSCode": lambda: f"hs_codes.csv `hs_code={p['code']}`",
            "OriginRule": lambda: f"origin_rules.csv `rule_id={p['rule_id']}`",
            "FTAAgreement": lambda: f"fta_agreements.csv `agreement_id={p['agreement_id']}`",
            "TariffRate": lambda: f"tariff_rates.csv `tariff_id={p['tariff_id']}`",
            "Country": lambda: f"countries.csv `country_code={p['code']}`",
            "ClassificationCase": lambda: f"classification_cases.csv `case_id={p['case_id']}`",
            "LegalReference": lambda: f"legal_references.csv `ref_id={p['ref_id']}`"}[kind]()


def walk(start, steps):
    """steps: (관계, 'out'|'in', 도착 노드 조건). 실제 간선을 따라간 (노드들, 간선들) 목록."""
    paths = [([start], [])]
    for relation, direction, condition in steps:
        grown = []
        for nodes, edges in paths:
            found = (GRAPH.out_edges if direction == "out" else GRAPH.in_edges)(nodes[-1], data=True)
            for source, target, data in found:
                nxt = target if direction == "out" else source
                if data["relation"] == relation and nxt not in nodes and (condition is None or condition(props(nxt))):
                    grown.append((nodes + [nxt], edges + [(source, target, data)]))
        paths = grown
    return sorted(paths, key=lambda path: path[0])


def urls(nodes):
    result = []
    for node in nodes:
        kind = GRAPH.nodes[node]["node_type"]
        url = {"OriginRule": ("FTA 포털 원산지결정기준", URL_PSR), "TariffRate": ("국가별 관세율표", URL_TARIFF),
               "HSCode": ("관세청 HS부호", URL_HS)}.get(kind)
        if kind == "ClassificationCase":
            url = (f"CLIP 사례 {props(node)['reference_no']}", URL_CASE + props(node)["case_id"])
        if url and url not in result:
            result.append(url)
    return ", ".join(f"[{name}]({link})" for name, link in result)


def eq(key, *values):
    return lambda p: p.get(key) in values


def tag(name):
    return lambda p: name in p.get("rule_tags_derived", "").split(";")


CAUTION_RULE = "태그(CC/CTH/CTSH/RVC)는 문장에서 파생한 값이다. 예외·결합 조건은 협정 원문으로 확인해야 하며 원산지 판정이 아니다."
CAUTION_RATE = "2025년 관세율표 게시값이며 협정 양허표와 대조하지 않았다. 국가 세번별로 다를 수 있고 추가관세는 반영 여부 미확인."
CAUTION_CASE = "개별 물품에 대한 결정이다. 같은 품명이라도 성분·용도에 따라 달라질 수 있다."
CAUTION_LAW = "결정사유에 명시된 근거를 정규식으로 추출했다(표본 검수 안 함). 법령 조문이 아니라 통칙·주·호·해설서다."


def case_of(hs6):
    return walk(f"HS:{hs6}", [("HAS_CLASSIFICATION_CASE", "out", None)])[0][0][1]


def note_case(hs6, ref):
    return next(p[0][1] for p in walk(f"HS:{hs6}", [("HAS_CLASSIFICATION_CASE", "out", None)])
                if GRAPH.has_edge(p[0][1], f"LAW:{ref}"))


# (제목, 질문, 업무 상황, 시작 노드, 단계, 대표 경로 수, GraphRAG 의미, SQL 난이도, 주의, 업무 가치)
def specs():
    return [
        ("완구 분류사례 찾기", "HS 950300(완구)으로 결정된 실제 사례는?", "신규 완구 수출 전 유사 물품의 분류 확인",
         "HS:950300", [("HAS_CLASSIFICATION_CASE", "out", None)], 3, "사례에서 근거로 이어지는 출발점", "쉬움: 조건 조회 1회", CAUTION_CASE, "중"),
        ("자동차 부품 분류사례", "HS 870899 자동차 부분품으로 분류된 사례는?", "부품업체의 품목번호 사전 검토",
         "HS:870899", [("HAS_CLASSIFICATION_CASE", "out", None)], 3, "단순 조회로 그래프 이점 없음", "쉬움: 조건 조회 1회", CAUTION_CASE, "중"),
        ("파스타 원산지기준", "HS 190230 파스타에 연결된 협정별 원산지결정기준은?", "식품 수출 시 협정 선택 검토",
         "HS:190230", [("HAS_ORIGIN_RULE", "out", None)], 4, "협정별 기준을 한 번에 수집", "쉬움: 조건 조회 1회", CAUTION_RULE, "상"),
        ("티셔츠 원산지기준", "HS 610910 면 티셔츠의 원산지결정기준은?", "의류 업체의 원재료(원사) 조달 검토",
         "HS:610910", [("HAS_ORIGIN_RULE", "out", None)], 4, "버전이 확인된 기준만 연결된다", "쉬움: 조건 조회 1회", CAUTION_RULE, "상"),
        ("리튬이온 축전지 중국 세율", "HS 850760을 중국에 수출할 때 확인되는 세율은?", "배터리 수출 견적",
         "HS:850760", [("HAS_TARIFF_RATE", "out", eq("importer", "CHN"))], 6, "단순 조회로 그래프 이점 없음", "쉬움: 조건 조회 1회", CAUTION_RATE, "상"),
        ("목재가구 미국 세율", "HS 940360 목재가구의 미국 세율은?", "가구 수출 견적",
         "HS:940360", [("HAS_TARIFF_RATE", "out", eq("importer", "USA"))], 4, "단순 조회로 그래프 이점 없음", "쉬움: 조건 조회 1회", CAUTION_RATE, "중"),
        ("화장품 사례의 판단 근거", "품목분류2과-29806 사례는 무엇을 근거로 분류했나?", "결정 사유 검토, 의견서 작성",
         "CASE:0072023002947", [("REFERENCES", "out", None)], 6, "근거 노드를 거쳐 다른 사례로 확장 가능", "쉬움: 조건 조회 1회", CAUTION_LAW, "상"),
        ("축전지 부분품 사례의 근거", "축전지 부분품(850790) 사례 중 제16부 주2를 든 사례의 전체 근거는?", "전기부품 분류 논리 확인",
         note_case("850790", "NOTE-SEC16-2"), [("REFERENCES", "out", None)], 6, "공통 근거 탐색의 출발점", "쉬움: 조건 조회 1회", CAUTION_LAW, "상"),
        ("한-미 티셔츠 기준의 소속 협정", "이 티셔츠 원산지기준은 어느 협정의 것인가?", "검색된 기준 문장의 출처 협정 확인",
         "OR:R_KORUS_610910_1", [("BELONGS_TO", "out", None)], 1, "그래프 이점 없음(속성 조회 수준)", "매우 쉬움: 외래키 1개", CAUTION_RULE, "하"),
        ("RCEP 축전지 기준의 소속 협정", "RCEP 850760 기준 노드는 어느 협정에 속하며 언제 발효됐나?", "적용 시점 확인",
         "OR:R_RCEP_850760_1", [("BELONGS_TO", "out", None)], 1, "그래프 이점 없음(속성 조회 수준)", "매우 쉬움: 외래키 1개", "발효일은 FTA 포털 현황표 값이며 국가별 발효일 차이는 확인하지 않았다.", "하"),
        ("화장품 협정별 기준 비교", "HS 330499를 수출할 때 협정마다 원산지기준이 어떻게 다른가?", "원산지 충족이 쉬운 협정 비교",
         "HS:330499", [("HAS_ORIGIN_RULE", "out", None), ("BELONGS_TO", "out", None)], 7, "한 번의 탐색으로 7개 협정과 조건을 근거와 함께 비교", "쉬움: JOIN 1회", CAUTION_RULE, "상"),
        ("파스타 분류의 근거 추적", "HS 190230 사례들은 어떤 근거로 분류됐나?", "식품 분류 논리 파악",
         "HS:190230", [("HAS_CLASSIFICATION_CASE", "out", None), ("REFERENCES", "out", None)], 5, "품목 → 사례 → 근거 경로를 설명 근거로 제시", "쉬움: JOIN 1회", CAUTION_LAW, "상"),
        ("축전지 수입국별 협정세율", "HS 850760 한국산의 협정세율이 확인되는 수입국은?", "수출 대상국 비교",
         "HS:850760", [("HAS_TARIFF_RATE", "out", lambda p: p["rate_type"] == "FTA"), ("APPLIES_TO_IMPORTER", "out", None)], 8, "국가 노드에서 협정·다른 품목으로 확장 가능", "쉬움: JOIN 1회", CAUTION_RATE, "상"),
        ("제17부 주2를 든 품목 역추적 (역방향)", "제17부 주 제2호를 근거로 든 사례는 어떤 HS 코드로 분류됐나?", "같은 해석 원칙이 적용된 품목 범위 파악",
         "LAW:NOTE-SEC17-2", [("REFERENCES", "in", None), ("HAS_CLASSIFICATION_CASE", "in", None)], 6, "근거에서 출발해 품목을 찾는 질의. 품목을 몰라도 시작 가능", "가능: JOIN 1회 + DISTINCT", CAUTION_LAW, "상"),
        ("제94류 주2를 든 품목 역추적 (역방향)", "제94류 주 제2호를 근거로 든 가구 품목은?", "가구 분류 시 공통 쟁점 확인",
         "LAW:NOTE-CH94-2", [("REFERENCES", "in", None), ("HAS_CLASSIFICATION_CASE", "in", None)], 6, "서로 다른 품목을 잇는 공통 근거 발견", "가능: JOIN 1회 + DISTINCT", CAUTION_LAW, "상"),
        ("한-미 FTA에서 류 변경 기준이 있는 품목 (역방향)", "한-미 FTA에서 2단위(류) 변경 기준 태그가 있는 품목은? (대상 28개 중)", "협정 관점의 품목 점검",
         "A:KORUS", [("BELONGS_TO", "in", tag("CC")), ("HAS_ORIGIN_RULE", "in", None)], 8, "협정에서 품목 방향으로 탐색", "쉬움: JOIN 1회 + 문자열 조건", CAUTION_RULE + " 버전 미연결 기준과 PoC 대상 밖 품목은 빠진다.", "중"),
        ("인도 협정세율이 0이 아닌 품목 (역방향)", "인도 CEPA 세율이 0이 아닌 품목은? (대상 28개 중)", "관세 부담이 남는 품목 파악",
         "C:IND", [("APPLIES_TO_IMPORTER", "in", lambda p: p["agreement_id"] == "KORIN" and p["rate_pct_derived"] not in ("", "0")), ("HAS_TARIFF_RATE", "in", None)], 6, "국가에서 품목 방향으로 탐색", "쉬움: 조건 조회 1회로 충분", CAUTION_RATE, "중"),
        ("베트남 세율의 적용 협정", "HS 330499 베트남 수출에 확인되는 세율은 각각 어느 협정의 것인가?", "베트남 3개 협정 중 선택",
         "HS:330499", [("HAS_TARIFF_RATE", "out", lambda p: p["importer"] == "VNM" and p["rate_type"] == "FTA"), ("UNDER_AGREEMENT", "out", None)], 6, "세율에서 협정으로 이어 원산지기준 조회까지 확장 가능", "쉬움: JOIN 1회", CAUTION_RATE + " 같은 협정도 국가 세번에 따라 세율이 다를 수 있다(예: 베트남 RCEP). 표는 협정당 한 경로만 보인다. 낮은 세율을 쓰려면 해당 협정의 원산지기준도 충족해야 한다.", "상"),
        ("같은 근거를 든 다른 사례 (정·역방향 혼합)", "이 축전지 부분품 사례와 같은 제16부 주2를 든 다른 사례는?", "유사 쟁점 선례 탐색",
         note_case("850790", "NOTE-SEC16-2"), [("REFERENCES", "out", eq("ref_id", "NOTE-SEC16-2")), ("REFERENCES", "in", None)], 6, "벡터 유사도가 아니라 '같은 근거'라는 명시적 관계로 선례를 찾는다", "가능: 근거 테이블 self-join", CAUTION_LAW + " 같은 근거가 같은 결론을 뜻하지 않는다.", "상"),
        ("HS 계층을 따라 하위 품목 찾기", "파스타 분류(1902) 아래 단계를 두 번 내려가면 어떤 코드가 있나?", "품목번호를 좁혀 가는 탐색",
         "HS:1902", [("PARENT_OF", "out", None), ("PARENT_OF", "out", None)], 8, "계층 탐색. 깊이가 코드마다 달라 그래프 표현이 자연스럽다", "가능: self-join 또는 재귀 CTE", "그래프에는 PoC 대상·결정 코드만 적재해 전체 하위 코드가 아니다.", "중"),
    ]


def answer(paths, hops):
    ends = list(dict.fromkeys(label(p[0][-1]) for p in paths))
    shown = "; ".join(ends[:5]) + (f" 외 {len(ends) - 5}건" if len(ends) > 5 else "")
    if hops == 2:
        shown = "; ".join(list(dict.fromkeys(f"{label(p[0][1])} → {label(p[0][2])}" for p in paths))[:4])
        if len(paths) > 4:
            shown += f" 등 (도착 노드 {len(ends)}종)"
    return f"확보 자료에서 확인되는 결과는 다음과 같습니다. {shown}. 참고용이며 확정 판정이 아닙니다."


def mermaid(path):
    nodes, edges = path
    alias = {node: f"n{i}" for i, node in enumerate(nodes)}
    lines = ["```mermaid", "graph LR"]
    lines += [f'  {alias[n]}["{short(label(n).split(" “")[0], 40).replace(chr(34), "")}"]' for n in nodes]
    lines += [f"  {alias[s]} -- {d['relation']} --> {alias[t]}" for s, t, d in edges]
    return lines + ["```"]


def main():
    body, summary, done = [], [], {1: 0, 2: 0}
    for number, spec in enumerate(specs(), start=1):
        title, question, situation, start, steps, show, meaning, sql, caution, value = spec
        paths, hops = walk(start, steps), len(steps)
        if not paths:
            raise ValueError(f"샘플 {number} 경로 없음")
        for nodes, edges in paths:                                   # 모든 경로의 간선 존재와 길이 확인
            assert len(set(nodes)) == hops + 1 and all(GRAPH.has_edge(s, t, d["edge_id"]) for s, t, d in edges)
        done[hops] += 1
        first = paths[0]
        directions = [("정방향" if d == "out" else "**역방향**(저장된 관계를 거꾸로 탐색)") for _, d, _ in steps]
        relation = " → ".join(f"{r} ({x})" for (r, _, _), x in zip(steps, directions))
        arrow = KIND[GRAPH.nodes[first[0][0]]["node_type"]]
        for (r, d, _), node in zip(steps, first[0][1:]):
            arrow += (f" -[{r}]→ " if d == "out" else f" ←[{r}]- ") + KIND[GRAPH.nodes[node]["node_type"]]
        summary.append(f"| [{number}](#sample-{number}) | {question} | {hops} | {arrow} | 성공 ({len(paths)}경로) | {value} |")
        picked, seen = [], set()
        for path in paths:                                           # 도착 노드가 겹치지 않는 표본 우선
            if path[0][-1] not in seen:
                picked.append(path)
                seen.add(path[0][-1])
        body += [f'<a id="sample-{number}"></a>', "", f"### 샘플 {number}. {title}", "",
                 f"- **질문:** {question}", f"- **업무 상황:** {situation}", f"- **탐색 유형:** {hops}-hop",
                 f"- **시작 노드:** `{first[0][0]}` — {label(first[0][0])}", f"- **관계와 방향:** {relation}"]
        if hops == 2:
            middles = list(dict.fromkeys(p[0][1] for p in paths))
            body.append(f"- **중간 노드:** {len(middles)}개. 대표 `{first[0][1]}` — {label(first[0][1])}")
        ends = list(dict.fromkeys(p[0][-1] for p in paths))
        body += [f"- **도착 노드:** {len(ends)}개. 대표 `{first[0][-1]}` — {label(first[0][-1])}",
                 f"- **탐색 경로:** {arrow}", "", *mermaid(first), "",
                 f"**실제 조회 결과** (전체 {len(paths)}경로 중 {len(picked[:show])}개, 도착 노드가 같은 경로는 하나만 표시)", "",
                 "| 경로(노드 ID) | 도착 값 | 간선 ID |", "|---|---|---|"]
        for nodes, edges in picked[:show]:
            body.append(f"| {' / '.join(f'`{n}`' for n in nodes)} | {label(nodes[-1]).replace('|', '/')} | "
                        f"{', '.join(d['edge_id'] for _, _, d in edges)} |")
        body += ["", f"- **답변 예시:** {answer(paths, hops)}",
                 f"- **출처:** {urls(first[0]) or urls([p for path in paths for p in path[0]][:3])}",
                 f"- **CSV 레코드(대표 경로):** {'; '.join(record(n) for n in first[0])}",
                 f"- **탐색 성공 여부:** 성공 — 간선 존재 확인, {len(paths)}경로",
                 f"- **GraphRAG 활용 의미:** {meaning}. **SQL:** {sql}", f"- **주의:** {caution}", ""]

    head = ["# 07. 1-hop · 2-hop 탐색 샘플 20개", "",
            "[검증보고서](06_강사_제출용_검증보고서.md) · [자료 검토 목차](../references/00_자료_검토_목차.md)", "",
            "- 기존 NetworkX 그래프(`data/graph/nodes.csv`, `edges.csv`)를 [make_hop_samples.py](../scripts/make_hop_samples.py)로 탐색해 생성했다. LLM·API 호출과 신규 수집은 없다.",
            "- 따라서 **답변 예시는 조회 결과를 문장 틀에 넣은 것**이며 LLM 이 생성한 답이 아니다. 질문 → 시작 노드 변환(자연어 이해)은 검증 대상이 아니다.",
            "- 그래프 CSV, `origin_rules.csv`, `classification_cases.csv`, `legal_references.csv` 는 재배포 조건이 확인되지 않아 Git 에 없다. 원산지기준은 짧은 발췌만, 사례는 식별 정보만 싣는다.",
            "- 같은 질의는 모두 SQL 로도 구현할 수 있다. 샘플마다 난이도를 적었다.", "",
            "## 요약표", "", "| 번호 | 사용자 질문 | Hop 수 | 그래프 탐색 경로 | 실제 검증 결과 | 업무 활용 가치 |",
            "|---|---|---|---|---|---|", *summary, "", "업무 활용 가치(상·중·하)는 작성자의 판단이며 측정값이 아니다.", "",
            "## 샘플", ""]
    tail = ["## 정리", "", f"- 1-hop 성공: **{done[1]}/10**", f"- 2-hop 성공: **{done[2]}/10**",
            "- 경로가 있는 질문을 골라 만든 표본이므로 이 성공 건수는 질의 성공률이 아니다.", "",
            "### GraphRAG 활용 가치가 높은 대표 3개",
            "1. [샘플 19](#sample-19) 같은 근거를 든 선례: 문장 유사도가 아닌 명시적 관계로 찾는다.",
            "2. [샘플 14](#sample-14) 근거 → 사례 → 품목 역추적: 품목을 모르는 상태에서 출발한다.",
            "3. [샘플 18](#sample-18) 세율 → 협정: 원산지기준 조회로 이어 붙일 수 있는 연결점이다.", "",
            "### 강사님께 설명하기 좋은 2-hop 3개",
            "1. [샘플 11](#sample-11) 화장품 협정별 원산지기준 비교 (업무 필요가 직관적)",
            "2. [샘플 13](#sample-13) 축전지 수입국별 협정세율",
            "3. [샘플 14](#sample-14) 판단 근거에서 품목 역추적 (그래프다운 질문)",
            "", "샘플 11·13 은 SQL JOIN 으로도 쉽게 된다는 점을 함께 설명해야 한다.", "",
            "## 현재 데이터·그래프 구조의 한계",
            "- 품목은 대상 HS6 28개, 수입국 6개, 협정 7개. HS 코드 노드는 대상과 상위·결정 코드만 있다.",
            "- HS 버전이 1:1 이 아닌 원산지기준 43건은 연결하지 않아 탐색 결과에서 빠진다.",
            "- 관세율·원산지기준은 협정 원문과 대조하지 않았다.",
            "- 판단 근거는 통칙·주·호·해설서이며 법령 조문 연결은 없다. 근거의 본문 노드가 없어 근거 내용 자체는 답할 수 없다.",
            "- 원산지기준의 AND/OR·예외 조건은 노드 구조가 아니라 문장과 파생 태그로만 있다. 조건 판정은 할 수 없다.",
            "- Neo4j·Cypher 와 자연어 질의 해석은 이 샘플에서 검증하지 않았다."]
    OUT.write_text("\n".join(head + body + tail) + "\n", encoding="utf-8")
    print(done, len("\n".join(head + body + tail)))


if __name__ == "__main__":
    main()
