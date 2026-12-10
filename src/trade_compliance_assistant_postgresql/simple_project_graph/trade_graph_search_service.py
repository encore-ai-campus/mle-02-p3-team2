"""그래프 검색 Service: 기본 검색 결과의 품목·국가·사례에서 출발해 Neo4j 의 관계를 따라갑니다.

    검색 결과 ─┬ 직접 관계 : 품목 계층(상위 분류·하위 세번),
              │              품목 → 원산지결정기준 → 협정 → 당사국,  나라 → 협정·무역규제
              └ Multi-hop : 사례 → 분류 근거 ← 다른 사례 → 다른 품목,  품목 → 통제번호 ← 다른 품목
    결과 = 관계 경로(graph_paths) + 경로에 나온 대상의 근거 문서

관계는 그래프에서 조회한 것만 씁니다. 근거 문서의 내용은 PostgreSQL 에서 읽습니다.
TradeSearchService 를 상속해 검색(retrieve)은 그대로이고 관계 확장(expand)이 더해집니다.

이 파일은 그래프 두 패키지에서 내용이 같다.
"""

import logging

from openai import OpenAI

from .trade_graph_repository import NOT_LOADED, TradeGraphRepository
from .trade_search_service import TradeSearchService

logger = logging.getLogger(__name__)

MAX_AGREEMENT_PATHS = 12
MAX_RELATED_CASES = 3
MAX_CONTROL_PATHS = 6
MAX_CHILDREN = 8                                                     # 계층 경로에 이름을 적는 하위 세번 수


def label(key: str) -> str:
    """HS:330499 -> HS 330499"""
    return key.replace(":", " ", 1)


class TradeGraphSearchService(TradeSearchService):

    def __init__(self, client: OpenAI, repository, graph: TradeGraphRepository, **options) -> None:
        super().__init__(client, repository, **options)
        self.graph = graph

    # ==============================================================
    # 검색 결과에 관계 경로와 관련 근거를 더한다
    # result: retrieve() 의 반환값 / multihop: 여러 단계 관계까지 따라갈지
    # 반환: {"documents": 원래 근거 + 관련 근거, "graph_paths": [{"kind", "text", "ids"}], "gaps": [...]}
    # ==============================================================
    def expand(self, result: dict, multihop: bool = True) -> dict:
        documents, gaps = list(result["documents"]), list(result["gaps"])

        if not self.graph.is_loaded():
            return {"documents": documents, "graph_paths": [], "gaps": [*gaps, NOT_LOADED]}
        analysis = result["analysis"]
        hs_keys = [f"HS:{code}" for code in result["hs_codes"]]
        country_keys = [f"COUNTRY:{code}" for code in analysis["importers"] if code != "KOR"]
        agreement_keys = [f"FTA:{code}" for code in analysis["agreements"]]
        paths = []

        if hs_keys and "classification" in analysis["topics"]:
            paths += self.hierarchy_paths(hs_keys)

        if hs_keys:
            paths += self.agreement_paths(hs_keys, country_keys, agreement_keys)

        if country_keys and set(analysis["topics"]) & {"agreement", "trade_measure", "origin_rule"}:
            paths += self.country_paths(country_keys)

        if multihop:
            case_keys = [doc["id"] for doc in documents if doc["kind"] == "case"][:3]

            if "classification" in analysis["topics"] and (hs_keys or case_keys):
                paths += self.related_case_paths(hs_keys, case_keys)

            if "strategic" in analysis["topics"] and hs_keys:
                paths += self.control_paths(hs_keys)

        # 경로에 나온 대상의 근거 문서를 더한다. 문서를 만들 수 없는 ID 는 경로에서 인용하지 않는다.
        have = {doc["id"] for doc in documents}

        for doc_id in dict.fromkeys(doc_id for path in paths for doc_id in path["ids"]):

            if doc_id not in have and (document := self.find_document(doc_id)):
                documents.append(document)
                have.add(doc_id)

        for path in paths:
            path["ids"] = [doc_id for doc_id in path["ids"] if doc_id in have]
            path["text"] += "".join(f" [{doc_id}]" for doc_id in path["ids"])
        logger.info("관계 탐색: 경로 %d개, 근거 %d건", len(paths), len(documents))
        return {"documents": documents, "graph_paths": paths, "gaps": gaps}

    def find_document(self, doc_id: str) -> dict | None:
        kind, _, code = doc_id.partition(":")

        if kind == "FTA":
            return self.repository.agreement_document(code)

        if kind == "CONTROL":
            found = self.repository.control_documents(code, limit=1)
            return found[0] if found else None
        return self.corpus.by_id.get(doc_id)

    # ---------------------------------------------------------------- 직접 관계
    def hierarchy_paths(self, hs_keys: list[str]) -> list[dict]:
        paths = []

        for row in self.graph.hierarchy_paths(hs_keys, MAX_CHILDREN):
            lineage = " → ".join(f"{label(node['key'])} {node['name'] or ''}".strip() for node in row["LINEAGE"])
            text = f"품목 계층: {lineage}"

            if row["CHILD_COUNT"]:
                children = ", ".join(f"{label(node['key'])} {node['name'] or ''}".strip() for node in row["CHILDREN"])
                text += f" / 하위 세번 {row['CHILD_COUNT']}개: {children}"
            else:
                text += " / 하위 세번 없음"
            paths.append({"kind": "hierarchy", "text": text, "ids": [row["HS_KEY"]]})
        return paths

    def agreement_paths(self, hs_keys: list[str], country_keys: list[str], agreement_keys: list[str]) -> list[dict]:
        rows = self.graph.agreement_paths(hs_keys, country_keys, agreement_keys, MAX_AGREEMENT_PATHS)
        paths = []

        for row in rows:
            text = f"{label(row['HS_KEY'])} → 원산지결정기준 → {row['AGREEMENT_NAME']}"

            if row["PARTIES"]:
                text += f" → 당사국 {', '.join(row['PARTIES'])}"
            paths.append({"kind": "agreement", "text": text, "ids": [row["RULE_KEY"], row["AGREEMENT_KEY"]]})
        return paths

    def country_paths(self, country_keys: list[str]) -> list[dict]:
        paths = []

        for row in self.graph.country_paths(country_keys):
            names = ", ".join(row["AGREEMENT_NAMES"]) or "이 데이터에 없음"
            text = (f"{row['COUNTRY_NAME']} → 참여 협정: {names} / "
                    f"이 나라가 부과한 무역규제 조치 {row['MEASURE_COUNT']}건 (데이터 범위 안)")
            paths.append({"kind": "country", "text": text, "ids": row["AGREEMENT_KEYS"]})
        return paths

    # ---------------------------------------------------------------- Multi-hop
    def related_case_paths(self, hs_keys: list[str], case_keys: list[str]) -> list[dict]:
        paths = []

        for row in self.graph.related_cases(hs_keys, case_keys, MAX_RELATED_CASES):
            seeds = ", ".join(label(key) for key in row["SEEDS"])
            text = (f"기준 사례({seeds}) → 같은 분류 근거({', '.join(row['REFERENCES'])}) → "
                    f"다른 사례 \"{row['CASE_NAME']}\" → {label(row['HS_KEY'])}")
            paths.append({"kind": "related_case", "text": text, "ids": [*row["SEEDS"], row["CASE_KEY"]]})
        return paths

    def control_paths(self, hs_keys: list[str]) -> list[dict]:
        paths = []

        for row in self.graph.control_paths(hs_keys, MAX_CONTROL_PATHS):
            line = row["LINE_KEY"].split(":", 1)[1]
            text = f"{label(row['HS_KEY'])} → 세번 {line} → 통제번호 {row['CONTROL_NUMBER']} (해당 가능성, 판정 아님)"

            if row["OTHER_COUNT"]:
                others = ", ".join(label(key) for key in row["OTHER_KEYS"])
                text += f" ← 같은 번호에 연계된 다른 품목 {row['OTHER_COUNT']}개 (예: {others})"
            paths.append({"kind": "control", "text": text, "ids": [f"CONTROL:{line}"]})
        return paths
