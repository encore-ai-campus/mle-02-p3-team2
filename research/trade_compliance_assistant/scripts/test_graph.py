"""2-hop 시나리오 A·B·C 를 NetworkX 로 실행하고, 같은 질의를 SQL JOIN 으로도 실행해 결과를 대조한다."""

import sqlite3
from collections import Counter

import pandas as pd

from build_graph import load_graph
from poc_config import PROCESSED, TESTS, read_csv, write_csv

PATTERNS = {"A": ("HAS_ORIGIN_RULE", "BELONGS_TO"), "B": ("HAS_CLASSIFICATION_CASE", "REFERENCES"),
            "C": ("HAS_TARIFF_RATE", "APPLIES_TO_IMPORTER")}
SQL = {
    "A": "SELECT 'HS:'||hs6, 'OR:'||rule_id, 'A:'||agreement_id FROM origin_rules WHERE version_link_status<>'changed_not_linked'",
    "B": "SELECT 'HS:'||c.hs6, 'CASE:'||c.case_id, 'LAW:'||l.ref_id FROM classification_cases c JOIN legal_references l USING(case_id)",
    "C": "SELECT 'HS:'||hs6, 'TR:'||tariff_id, 'C:'||importer FROM tariff_rates",
}


def two_hop(graph, first: str, second: str) -> list:
    paths = []
    for start, middle, e1 in graph.edges(data=True):
        if e1["relation"] == first:
            for _, end, e2 in graph.out_edges(middle, data=True):
                if e2["relation"] == second:
                    paths.append((start, middle, end, e1["edge_id"], e2["edge_id"]))
    return paths


def sql_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    for name in ("origin_rules", "classification_cases", "legal_references", "tariff_rates"):
        read_csv(PROCESSED / f"{name}.csv").to_sql(name, connection, index=False)
    return connection


def main() -> None:
    graph, connection = load_graph(), sql_connection()
    summary, samples = [], []
    found = {key: two_hop(graph, *pattern) for key, pattern in PATTERNS.items()}
    for key, paths in found.items():
        sql_rows = set(connection.execute(SQL[key]).fetchall())
        graph_rows = {p[:3] for p in paths}
        traceable = sum(bool(graph.get_edge_data(p[0], p[1], p[3])["source_id"]
                             and graph.get_edge_data(p[1], p[2], p[4])["source_id"]) for p in paths)
        summary.append({"scenario": key, "pattern": " -> ".join(PATTERNS[key]), "paths": len(paths),
                        "start_hs6": len({p[0] for p in paths}), "source_traceable": traceable,
                        "sql_rows": len(sql_rows), "sql_equals_graph": str(sql_rows == graph_rows)})

    # ---------- 세 시나리오가 모두 연결되는 HS6 에서 표본 경로 추출 ----------
    common = set.intersection(*({p[0] for p in paths} for paths in found.values()))
    cases_per_code = Counter(p[0] for p in {x[:2] for x in found["B"]})
    sample_codes = ["HS:330499"] if "HS:330499" in common else [cases_per_code.most_common(1)[0][0]]
    for key, paths in found.items():
        seen = set()
        for p in sorted(paths):
            if p[0] in sample_codes and p[2] not in seen and len(seen) < 7:
                seen.add(p[2])
                e1, e2 = graph.get_edge_data(p[0], p[1], p[3]), graph.get_edge_data(p[1], p[2], p[4])
                middle = graph.nodes[p[1]]["props"]
                value = middle.get("rule_text_ko") or middle.get("rate_raw") or middle.get("item_name", "")
                samples.append({"scenario": key, "start": p[0], "relation1": e1["relation"], "middle": p[1],
                                "relation2": e2["relation"], "end": p[2], "middle_value": " ".join(value.split())[:120],
                                "edge1": p[3], "edge2": p[4], "source_id": e1["source_id"],
                                "basis": " ".join(e1["basis"].split())[:80]})

    summary.append({"scenario": "ALL", "pattern": "A·B·C 모두 성립하는 HS6", "paths": "", "start_hs6": len(common),
                    "source_traceable": "", "sql_rows": "", "sql_equals_graph": ""})

    # ---------- 그래프형 질문: 서로 다른 HS6 의 사례가 공유하는 주(Note) 근거 ----------
    shared: dict = {}
    for hs_node, _, law, *_ in found["B"]:
        if law.startswith("LAW:NOTE-"):
            shared.setdefault(law, set()).add(hs_node[3:])
    multi = {law: sorted(codes) for law, codes in shared.items() if len(codes) > 1}

    write_csv(pd.DataFrame(summary), TESTS / "graph_2hop_summary.csv")
    write_csv(pd.DataFrame(samples), TESTS / "graph_2hop_samples.csv")
    write_csv(pd.DataFrame([{"legal_ref": k, "hs6_list": ";".join(v)} for k, v in sorted(multi.items())]),
              TESTS / "graph_shared_notes.csv")
    print(pd.DataFrame(summary).to_string(index=False))
    print(pd.DataFrame(samples)[["scenario", "start", "middle", "end", "middle_value"]].to_string(index=False))
    print("shared notes:", multi)


if __name__ == "__main__":
    main()
