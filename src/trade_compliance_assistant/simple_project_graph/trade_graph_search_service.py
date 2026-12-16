"""그래프 탐색 Service: 고정 Cypher 4종을 실행하고, 찾은 결정의 원천 키로 Oracle 에서 근거를 다시 읽습니다.

그래프는 연결 관계만 알려 줍니다. 답변 근거의 원문은 항상 Oracle 에서 현재 데이터 사용 정책으로 조회합니다.
"""

import logging

from .config import GRAPH_PATH_LIMIT, MAX_GRAPH_CASES, MAX_GRAPH_START
from .data_usage_service import CLSF_DECISION, GRAPH_PATH, HS_CODE, RAG_PATH, RULE_DOC, DataUsagePolicy
from .question_analysis_service import QuestionAnalysis
from .trade_search_service import cited_rules

logger = logging.getLogger(__name__)

LABELS = {"reclassification": "재변경 후보", "same_hs6": "같은 HS 6자리 결정", "same_rule": "같은 통칙·주 인용",
          "hs_hierarchy": "HS 계층"}
# 시작 결정(Oracle 근거 또는 질문의 연번)이 있어야 하는 탐색
NEEDS_START = ("reclassification", "same_hs6")


class TradeGraphSearchService:

    def __init__(self, repository, graph) -> None:
        self.repository = repository                                     # Oracle (근거 원문)
        self.graph = graph                                               # Neo4j (관계)

    # ==============================================================
    # 그래프에 쓸 수 있는 원천 파일: 검색 근거로 쓸 수 있고(RAG) 그래프 사용이 허용된(GRAPH_ALLOWED) 것
    # ==============================================================
    def allowed_sources(self, policy: DataUsagePolicy) -> dict[str, list[str]]:
        kinds = {"decision_sources": CLSF_DECISION, "rule_sources": RULE_DOC, "code_sources": HS_CODE}
        return {name: policy.allowed(kind, RAG_PATH, GRAPH_PATH) for name, kind in kinds.items()}

    # ==============================================================
    # 반환: {graph: 추적 정보, graph_documents: Oracle 에서 다시 읽은 결정 근거}
    # cases 는 Retrieval Agent 가 찾은 결정 근거다.
    # ==============================================================
    def explore(self, question: str, analysis: QuestionAnalysis, cases: list[dict], traversals: list[str],
                policy: DataUsagePolicy) -> dict:
        allowed = self.allowed_sources(policy)
        allowed_ids = {value for values in allowed.values() for value in values}
        entries = analysis.entry_numbers or [case["decision"]["entry_no"] for case in cases[:MAX_GRAPH_START]]
        trace = {"status": "DONE", "start_entries": entries, "traversals": []}

        if not allowed["decision_sources"]:
            return {"graph": trace | {"status": "RESTRICTED"}, "graph_documents": []}

        try:
            for name in traversals:
                parameters = self.parameters(name, question, analysis, cases, entries, allowed)

                if parameters is None:
                    trace["traversals"].append({"name": name, "label": LABELS[name], "paths": [],
                                                "skipped": "시작할 결정·코드·규정이 없음"})
                    continue
                rows = self.graph.select(name, parameters)
                # 조회 조건과 별개로 한 번 더 확인: 허용되지 않은 원천이 섞인 경로는 버린다
                paths = [self.path(name, row) for row in rows if set(row["sources"]) <= allowed_ids]
                trace["traversals"].append({"name": name, "label": LABELS[name], "paths": paths})
        except Exception as error:                                       # Neo4j 장애·설정 누락: Oracle 근거만 쓴다
            logger.warning("그래프 탐색 실패: %s", type(error).__name__)
            return {"graph": trace | {"status": "FAILED", "error": type(error).__name__, "traversals": []},
                    "graph_documents": []}
        return {"graph": trace, "graph_documents": self.documents(trace, cases, policy)}

    def parameters(self, name: str, question: str, analysis: QuestionAnalysis, cases: list[dict],
                   entries: list[int], allowed: dict) -> dict | None:
        base = {"limit": GRAPH_PATH_LIMIT, "decision_sources": allowed["decision_sources"]}

        if name in NEEDS_START:
            return base | {"entries": entries} if entries else None

        if name == "same_rule":
            locators = [unit for unit, _ in cited_rules(question)]

            if not (allowed["rule_sources"] and (locators or entries)):
                return None
            # 질문에 규정을 적었으면 그 규정만, 없으면 시작 결정이 인용한 규정
            return base | {"rule_sources": allowed["rule_sources"], "locators": locators,
                           "entries": [] if locators else entries}
        codes = [code for code in analysis.hs_codes]

        if not codes:                                                    # 코드를 적지 않았으면 시작 결정의 호(4자리)
            codes = [code[:4] for case in cases[:MAX_GRAPH_START] for code in case["decision"]["decided_hs6"] if code]

        if not (codes and allowed["code_sources"]):
            return None
        return base | {"code_sources": allowed["code_sources"], "codes": list(dict.fromkeys(codes))}

    # ==============================================================
    # 조회 행 하나 -> 시작 노드, 중간 노드·관계, 끝 결정, 읽는 경로 문자열
    # ==============================================================
    def path(self, name: str, row: dict) -> dict:
        end = f"(결정 {row['entry_no']})"
        found = {"decision_id": row["decision_id"], "entry_no": row["entry_no"], "published_on": row["published_on"]}

        if name == "reclassification":
            start, via = f"(결정 {row['start_entry']})", row["via"]

            if via == "TCA_CITES_PRIOR":
                shared = ", ".join(row["shared"])
                return found | {"start": start, "middle": row["shared"], "confirmed": False,
                                "text": f"{start}-[TCA_CITES_PRIOR]->(종전공문 {shared})<-[TCA_CITES_PRIOR]-{end}",
                                "relation": f"연번 {row['start_entry']}({row['start_date']})와 연번 {row['entry_no']}"
                                            f"({row['published_on']})는 같은 종전공문 {shared} 을 인용한 재변경 후보다. "
                                            "확정된 법적 변경 이력이 아니다."}
            later, earlier = ((row["entry_no"], row["start_entry"]) if via == "TCA_REPLACED_BY"
                              else (row["start_entry"], row["entry_no"]))
            return found | {"start": start, "middle": [], "confirmed": True,
                            "text": f"(결정 {earlier})-[TCA_REPLACED_BY]->(결정 {later})",
                            "relation": f"원천 기록: 연번 {earlier} 의 후속 결정은 연번 {later} 이다."}

        if name == "same_hs6":
            start = f"(결정 {row['start_entry']})"
            return found | {"start": start, "middle": [row["start_item"], row["hs6"], row["item"]], "confirmed": True,
                            "text": f"{start}-[TCA_HAS_ITEM]->({row['start_item']})-[TCA_IN_HS6]->(HS6 {row['hs6']})"
                                    f"<-[TCA_IN_HS6]-({row['item']})<-[TCA_HAS_ITEM]-{end}",
                            "relation": f"연번 {row['entry_no']} 도 연번 {row['start_entry']} 와 같은 HS {row['hs6']} 로 결정됐다."}

        if name == "same_rule":
            return found | {"start": f"(규정 {row['rule']})", "middle": [row["rule_key"]], "confirmed": True,
                            "text": f"(규정 {row['rule']} {row['rule_key']})<-[TCA_CITES_RULE]-{end}",
                            "relation": f"연번 {row['entry_no']} 의 결정 원문은 {row['rule']} 을(를) 인용한다."}
        chain = "-[TCA_PARENT_OF]->".join(f"(HS {code})" for code in row["codes"])
        return found | {"start": f"(HS {row['codes'][0]})", "middle": row["codes"][1:] + [row["item"]], "confirmed": True,
                        "text": f"{chain}<-[TCA_DECIDED_AS]-({row['item']})<-[TCA_HAS_ITEM]-{end}",
                        "relation": f"연번 {row['entry_no']} 는 HS {row['codes'][0]} 아래의 {row['codes'][-1]}"
                                    f"({row['name'] or '품명 미확인'})로 결정됐다."}

    # ==============================================================
    # 새로 찾은 결정을 탐색 종류를 번갈아 MAX_GRAPH_CASES 건까지 골라 Oracle 에서 읽는다.
    # 관계 설명(relations)은 근거로 실제 읽은 결정과 이미 있던 결정에 대한 것만 남긴다.
    # ==============================================================
    def documents(self, trace: dict, cases: list[dict], policy: DataUsagePolicy) -> list[dict]:
        have = {case["decision"]["entry_no"] for case in cases}
        queues = [[path for path in step["paths"] if path["entry_no"] not in have] for step in trace["traversals"]]
        chosen: dict[str, int] = {}

        while len(chosen) < MAX_GRAPH_CASES and any(queues):

            for queue in queues:

                if queue and len(chosen) < MAX_GRAPH_CASES:
                    path = queue.pop(0)
                    chosen[path["decision_id"]] = path["entry_no"]
        documents = self.repository.decision_documents(policy, list(chosen))
        usable = have | {doc["decision"]["entry_no"] for doc in documents}

        for step in trace["traversals"]:

            for path in step["paths"]:
                path["evidence_id"] = f"CASE:{path['entry_no']}" if path["entry_no"] in usable else None
        return documents


# 답변·검증에 함께 전달할 관계: 근거로 읽은 결정에 대한 것만 [(근거 ID, 설명과 경로)]
def relations_of(graph: dict | None) -> list[tuple[str, str]]:
    found = [(path["evidence_id"], f"{path['relation']} (경로: {path['text']})") for step in (graph or {}).get("traversals", [])
             for path in step["paths"] if path.get("evidence_id")]
    return list(dict.fromkeys(found))
