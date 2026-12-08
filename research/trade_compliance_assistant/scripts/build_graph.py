"""processed CSV -> data/graph/nodes.csv, edges.csv (NetworkX 로 읽는 그래프)."""

import json

import networkx as nx
import pandas as pd

from poc_config import GRAPH, PROCESSED, read_csv, write_csv

PARTIES = {"KORUS": ["KOR", "USA"], "KOREU": ["KOR", "EU"], "KORCN": ["KOR", "CHN"], "KORVN": ["KOR", "VNM"],
           "KORAS": ["KOR", "VNM"], "KORIN": ["KOR", "IND"], "RCEP": ["KOR", "CHN", "JPN", "VNM"]}   # PoC 대상국만


def table(name: str) -> list:
    return read_csv(PROCESSED / f"{name}.csv").to_dict("records")


def build() -> tuple[list, list]:
    nodes, edges = {}, []

    def node(node_id, node_type, **props):
        nodes[node_id] = {"node_id": node_id, "node_type": node_type, "properties": json.dumps(props, ensure_ascii=False)}

    def edge(source, relation, target, source_id, basis, hs_version="", period=""):
        edges.append({"edge_id": f"E{len(edges) + 1:06d}", "source": source, "relation": relation, "target": target,
                      "source_id": source_id, "basis": basis, "hs_version": hs_version, "period": period})

    hs = {r["hs_code"]: r for r in table("hs_codes")}
    cases = table("classification_cases")
    targets = [r["hs6"] for r in table("target_hs6")]

    # ---------- HS 계층: 대상 HS6 의 상위 코드와 사례의 결정 10단위만 적재 ----------
    wanted = set(targets) | {c["hs_code"] for c in cases}
    for code in list(wanted):
        while code in hs and hs[code]["parent_code"]:
            code = hs[code]["parent_code"]
            wanted.add(code)
    for code in sorted(wanted & set(hs)):
        r = hs[code]
        node(f"HS:{code}", "HSCode", code=code, digits=r["digits"], name_ko=r["name_ko"], name_en=r["name_en"],
             hs_version=r["hs_version"], source_id=r["source_id"])
        if r["parent_code"] in wanted:
            edge(f"HS:{r['parent_code']}", "PARENT_OF", f"HS:{code}", r["source_id"], "코드 접두 계층", "HS2022")

    for r in table("countries"):
        node(f"C:{r['country_code']}", "Country", code=r["country_code"], name_ko=r["name_ko"])
    for r in table("fta_agreements"):
        node(f"A:{r['agreement_id']}", "FTAAgreement", **r)
        for country in PARTIES[r["agreement_id"]]:
            edge(f"A:{r['agreement_id']}", "HAS_PARTY", f"C:{country}", "SRC_FTA_STATUS", "협정 당사국",
                 period=r["effective_date_raw"])
    for r in table("source_registry"):
        node(f"S:{r['source_id']}", "SourceDocument", **r)

    for r in table("tariff_rates"):
        key = f"TR:{r['tariff_id']}"
        node(key, "TariffRate", **r)
        edge(f"HS:{r['hs6']}", "HAS_TARIFF_RATE", key, "SRC_TARIFF", f"국가 세번 {r['national_code']} 의 앞 6자리",
             "HS2022", r["tariff_year"])
        edge(key, "APPLIES_TO_IMPORTER", f"C:{r['importer']}", "SRC_TARIFF", r["source_file"], period=r["tariff_year"])
        if r["agreement_id"]:
            edge(key, "UNDER_AGREEMENT", f"A:{r['agreement_id']}", "SRC_TARIFF", r["source_column"],
                 period=r["tariff_year"])

    for r in table("origin_rules"):
        key = f"OR:{r['rule_id']}"
        node(key, "OriginRule", **r)
        edge(key, "BELONGS_TO", f"A:{r['agreement_id']}", "SRC_PSR", r["partner_label"], r["psr_hs_version"])
        if r["version_link_status"] != "changed_not_linked":            # 공식 연계표로 확인된 것만 연결
            edge(f"HS:{r['hs6']}", "HAS_ORIGIN_RULE", key, "SRC_PSR",
                 f"{r['version_link_status']}: {r['correlation_detail']}", r["psr_hs_version"])

    for r in cases:
        key = f"CASE:{r['case_id']}"
        node(key, "ClassificationCase", **r)
        edge(f"HS:{r['hs6']}", "HAS_CLASSIFICATION_CASE", key, "SRC_CLIP", f"결정세번 {r['hs_code']}", "HS2022",
             r["decision_date"])
    for r in table("legal_references"):
        key = f"LAW:{r['ref_id']}"
        node(key, "LegalReference", ref_id=r["ref_id"], ref_type=r["ref_type"], label=r["label"])
        edge(f"CASE:{r['case_id']}", "REFERENCES", key, "SRC_CLIP", r["evidence_excerpt"], "HS2022")
    return list(nodes.values()), edges


def load_graph() -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    for r in read_csv(GRAPH / "nodes.csv").to_dict("records"):
        graph.add_node(r["node_id"], node_type=r["node_type"], **{"props": json.loads(r["properties"])})
    for r in read_csv(GRAPH / "edges.csv").to_dict("records"):
        graph.add_edge(r["source"], r["target"], key=r["edge_id"], **r)
    return graph


def main() -> None:
    nodes, edges = build()
    write_csv(pd.DataFrame(nodes), GRAPH / "nodes.csv")
    write_csv(pd.DataFrame(edges), GRAPH / "edges.csv")
    graph = load_graph()
    missing = [n for n, d in graph.nodes(data=True) if "node_type" not in d]
    isolated = list(nx.isolates(graph))
    types = pd.Series([d.get("node_type", "MISSING") for _, d in graph.nodes(data=True)]).value_counts()
    print(f"nodes={graph.number_of_nodes()} edges={graph.number_of_edges()} dangling={len(missing)} {missing[:5]}")
    print(types.to_string())
    print(pd.Series([e["relation"] for e in edges]).value_counts().to_string())
    print(f"isolated={len(isolated)} " + str(pd.Series([graph.nodes[n]['node_type'] for n in isolated]).value_counts().to_dict()))


if __name__ == "__main__":
    main()
