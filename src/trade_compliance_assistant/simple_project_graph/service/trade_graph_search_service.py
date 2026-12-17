"""그래프 탐색 Service: 고정 Cypher 4종을 실행하고, 찾은 결정의 원천 키로 Oracle 에서 근거를 다시 읽습니다.

그래프는 연결 관계만 알려 줍니다. 답변 근거의 원문은 항상 Oracle 에서 현재 데이터 사용 정책으로 조회합니다.
"""

import logging                                                                                                                   # 그래프 탐색 실패의 예외 종류만 기록

from ..config import GRAPH_PATH_LIMIT, MAX_GRAPH_CASES, MAX_GRAPH_START                                                          # 탐색당 행·자동 시작 사례·추가 Oracle 근거의 개수 상한
from .data_usage_service import CLSF_DECISION, GRAPH_PATH, HS_CODE, RAG_PATH, RULE_DOC, DataUsagePolicy                          # 원천별 RAG·그래프 허용 플래그와 자료 종류
from .question_analysis_service import QuestionAnalysis                                                                          # 시작 연번과 HS 코드를 담은 분석 스키마
from .trade_search_service import cited_rules                                                                                    # 질문이 직접 인용한 규정의 위치 키 계산
from ..model.evidence_model import CaseDocument                                                                                  # 근거 문서 자료형
from ..model.graph_model import GraphPath, GraphSearchResult, GraphTrace                                                         # 그래프 경로·탐색 결과 자료형
from ..repository.trade_graph_repository import TradeGraphRepository                                                             # Neo4j 조회 Repository
from ..repository.trade_repository import TradeRepository                                                                        # Oracle 원문 조회 Repository

logger = logging.getLogger(__name__)                                                                                             # 그래프 조회 실패를 오류 내용 대신 예외 종류로 기록

LABELS = {"reclassification": "재변경 후보", "same_hs6": "같은 HS 6자리 결정", "same_rule": "같은 통칙·주 인용",
          "hs_hierarchy": "HS 계층"}                                                                                               # Planner와 Cypher 문장 이름을 화면·추적용 한글 라벨로 변환
# 시작 결정(Oracle 근거 또는 질문의 연번)이 있어야 하는 탐색
NEEDS_START = ("reclassification", "same_hs6")                                                                                   # 재변경·동일 HS6 탐색은 출발 결정 연번이 필요


# ==============================================================
# Neo4j 관계 후보와 Oracle 원문을 연결해 Graph Agent의 결과를 조립
# 관계를 담은 graph와 재조회한 원문을 담은 graph_documents를 구분한다.
# ==============================================================
class TradeGraphSearchService:

    # ==============================================================
    # Controller가 준비한 Oracle·Neo4j Repository를 주입받아 저장
    # Oracle이 원문을 읽고 Neo4j가 고정 관계를 찾는다. 연결 수명은 두 Repository와 Controller가 제어한다.
    # ==============================================================
    def __init__(self, repository: TradeRepository, graph: TradeGraphRepository) -> None:
        self.repository = repository                                                                                             # Oracle (근거 원문)
        self.graph = graph                                                                                                       # Neo4j (관계)

    # ==============================================================
    # 그래프에 쓸 수 있는 원천 파일: 검색 근거로 쓸 수 있고(RAG) 그래프 사용이 허용된(GRAPH_ALLOWED) 것
    # 결정·규정·HS 코드의 그래프용 원천 ID를 각각 계산
    # 같은 파일이 RAG와 그래프 이용 조건을 모두 통과해야 Cypher 바인드에 포함된다.
    # ==============================================================
    def allowed_sources(self, policy: DataUsagePolicy) -> dict[str, list[str]]:
        kinds = {"decision_sources": CLSF_DECISION, "rule_sources": RULE_DOC, "code_sources": HS_CODE}                           # 각 Cypher 바인드 필드와 원천 자료 종류를 연결
        return {name: policy.allowed(kind, RAG_PATH, GRAPH_PATH) for name, kind in kinds.items()}                                # 자료 종류별로 RAG와 그래프 이용이 모두 허용된 원천 파일 ID를 반환

    # ==============================================================
    # 반환: {graph: 추적 정보, graph_documents: Oracle 에서 다시 읽은 결정 근거}
    # cases 는 Retrieval Agent 가 찾은 결정 근거다.
    # 시작점과 허용 원천을 바인딩해 계획에 든 탐색을 순서대로 실행
    # region 반환: {graph: 추적 정보, graph_documents: Oracle 에서 다시 읽은 결정 근거}
    # 명시 연번이 먼저다. 없으면 Oracle 사례의 앞 MAX_GRAPH_START건을 선택한다.
    # 탐색마다 DONE 경로 목록 또는 시작값 부족 표시를 남기며, 탐색 금지와 실행 실패는 별도의 상태로 반환한다.
    # endregion
    # ==============================================================
    def explore(self, question: str, analysis: QuestionAnalysis, cases: list[CaseDocument], traversals: list[str],
                policy: DataUsagePolicy) -> GraphSearchResult:
        allowed = self.allowed_sources(policy)                                                                                   # 데이터 사용 정책을 통과한 결정·규정·코드 원천 목록 계산
        allowed_ids = {value for values in allowed.values() for value in values}                                                 # 세 종류의 허용 원천 ID를 한 집합으로 합쳐 반환 경로 검증에 사용
        entries = analysis.entry_numbers or [case["decision"]["entry_no"] for case in cases[:MAX_GRAPH_START]]                   # 질문 연번이 있으면 Oracle 사례에서 고른 시작점보다 우선
        trace: GraphTrace = {"status": "DONE", "start_entries": entries, "traversals": []}                                       # 완료 상태와 탐색별 원시 경로 목록을 모을 dict

        if not allowed["decision_sources"]:                                                                                      # 결정 원천이 전부 제한되면 Neo4j에 접근할 이유가 없음
            return {"graph": trace | {"status": "RESTRICTED"}, "graph_documents": []}                                            # dict | dict로 상태만 제한으로 바꾸고 그래프 근거는 비움

        try:                                                                                                                     # 한 탐색의 Neo4j 장애도 요청의 기존 Oracle 근거 처리로 돌려보냄
            for name in traversals:                                                                                              # Planner가 선택한 고정 문장만 나열된 순서대로 조회
                parameters = self.parameters(name, question, analysis, cases, entries, allowed)                                  # 문장별 시작점·원천 조건을 Cypher 바인드로 구성

                if parameters is None:                                                                                           # 다른 검색은 계속하면서 해당 문장만 실행하지 않은 사유를 기록
                    trace["traversals"].append({"name": name, "label": LABELS[name], "paths": [],
                                                "skipped": "시작할 결정·코드·규정이 없음"})                                                  # 조회하지 않은 이유도 실행 추적에 남김
                    continue                                                                                                     # 시작 정보가 없는 문장만 건너뛰고 다음 탐색은 계속
                rows = self.graph.select(name, parameters)                                                                       # Cypher에서 정렬·제한된 행을 Repository로부터 수신
                # 조회 조건과 별개로 한 번 더 확인: 허용되지 않은 원천이 섞인 경로는 버린다
                paths: list[GraphPath] = [self.path(name, row) for row in rows if set(row["sources"]) <= allowed_ids]            # 집합의 부분집합 검사로 모든 반환 원천이 허용됐는지 재확인
                trace["traversals"].append({"name": name, "label": LABELS[name], "paths": paths})                                # 문장 이름·표시명·허용 경로를 추적 결과에 추가
        except Exception as error:                                                                                               # Neo4j 장애·설정 누락: Oracle 근거만 쓴다
            logger.warning("그래프 탐색 실패: %s", type(error).__name__)                                                                # 응답에는 오류 내용을 노출하지 않고 예외 종류만 기록
            return {"graph": trace | {"status": "FAILED", "error": type(error).__name__, "traversals": []},
                    "graph_documents": []}                                                                                       # 부분 경로를 근거로 쓰지 않도록 실패 상태와 빈 문서 목록 반환
        return {"graph": trace, "graph_documents": self.documents(trace, cases, policy)}                                         # 그래프 조회 예외 처리 이후 별도로 Oracle 원문 조회를 실행

    # ==============================================================
    # 탐색 문장별 시작점과 정책 허용 목록을 Cypher 파라미터에 연결
    # 공통 한도는 각 문장별 반환 행 제한이다. 시작값이나 필요한 원천 목록이 없으면 None으로 호출을 생략한다.
    # ==============================================================
    def parameters(self, name: str, question: str, analysis: QuestionAnalysis, cases: list[CaseDocument],
                   entries: list[int], allowed: dict[str, list[str]]) -> dict[str, object] | None:
        base = {"limit": GRAPH_PATH_LIMIT, "decision_sources": allowed["decision_sources"]}                                      # 공통 반환 행 제한과 시작·끝 결정의 사용 가능 원천 바인드

        if name in NEEDS_START:                                                                                                  # 시작 연번이 필요한 고정 문장인지 확인
            return base | {"entries": entries} if entries else None                                                              # dict 합집합으로 시작 연번을 추가하고 값이 없으면 호출 생략

        if name == "same_rule":                                                                                                  # 규정 검색은 질문의 직접 인용을 우선 시작점으로 사용
            locators = [unit for unit, _ in cited_rules(question)]                                                               # 규정 인용 튜플에서 세부 항목은 버리고 위치 키만 사용

            if not (allowed["rule_sources"] and (locators or entries)):
                return None                                                                                                      # 허용 규정 원천과 질문·사례 중 하나의 시작 정보가 없으면 검색 불가
            # 질문에 규정을 적었으면 그 규정만, 없으면 시작 결정이 인용한 규정
            return base | {"rule_sources": allowed["rule_sources"], "locators": locators,
                           "entries": [] if locators else entries}                                                               # 직접 인용이 있으면 연번 검색을 비우고 해당 규정만 전달
        codes = [code for code in analysis.hs_codes]                                                                             # 질문에 실제 적힌 HS 번호를 계층 시작 코드로 사용

        if not codes:                                                                                                            # 코드를 적지 않았으면 시작 결정의 호(4자리)
            codes = [code[:4] for case in cases[:MAX_GRAPH_START] for code in case["decision"]["decided_hs6"] if code]           # 명시 코드가 없으면 앞선 Oracle 사례의 결정 HS6에서 상위 호를 산출

        if not (codes and allowed["code_sources"]):                                                                              # 시작 HS 코드나 이를 조회할 수 있는 원천이 없으면 탐색하지 않음
            return None                                                                                                          # 호출자가 해당 탐색을 생략할 수 있도록 미구성 상태를 반환
        return base | {"code_sources": allowed["code_sources"], "codes": list(dict.fromkeys(codes))}                             # 중복 코드를 첫 등장 순서대로 줄여 바인드에 추가

    # ==============================================================
    # 조회 행 하나 -> 시작 노드, 중간 노드·관계, 끝 결정, 읽는 경로 문자열
    # Cypher 반환 행을 시작·중간·끝과 확인 수준을 가진 표시용 dict로 변환
    # 경로를 뜻하는 text·relation은 Mapper가 반환한 관계를 설명한다. Oracle 원문의 근거 ID는 documents에서 별도로 연결한다.
    # ==============================================================
    def path(self, name: str, row: dict) -> GraphPath:
        end = f"(결정 {row['entry_no']})"                                                                                          # Cypher 결과의 도착 연번을 화면용 결정 노드로 표시
        found = {"decision_id": row["decision_id"], "entry_no": row["entry_no"], "published_on": row["published_on"]}            # 모든 탐색 유형에 공통인 결정 식별 정보

        # --------------------------------------------------------------
        # 고정 패턴별 경로 의미
        # 재변경은 공통 TCA_PRIOR_REF를 거치는 두 인용 또는 방향 있는 TCA_REPLACED_BY다. 같은 HS6는 양쪽 결정 품목을 TCA_HS6 노드로 연결하고, 규정 탐색은 TCA_RULE을 인용한 결정을 찾는다.
        # HS 계층만 TCA_PARENT_OF를 0~6홉으로 확장한다. 0홉이면 시작 코드 자체도 포함하고 이후 품목·결정으로 이어 붙인다.
        # region 고정 패턴별 경로 의미
        # Cypher가 시작 결정과 같은 끝을 일부 패턴에서 제외하고 공문 키를 DISTINCT로 모은다. 애플리케이션의 전역 방문 집합이나 임의 관계 순회는 없다.
        # endregion
        # --------------------------------------------------------------
        if name == "reclassification":                                                                                           # 재변경 문장은 출발 결정과 연결 방식에 따라 확인 수준을 다르게 구성
            start = f"(결정 {row['start_entry']})"                                                                                 # 재변경 문장에 표시할 시작 결정
            via = row["via"]                                                                                                     # 두 결정을 잇는 관계 종류

            if via == "TCA_CITES_PRIOR":                                                                                         # 두 결정의 공통 종전공문 인용은 재변경 후보로 표시
                shared = ", ".join(row["shared"])                                                                                # 공통으로 인용한 종전공문 목록을 읽기 쉬운 문자열로 결합
                return found | {"start": start, "middle": row["shared"], "confirmed": False,                                     # 공통 필드에 시작·중간 노드와 후보 상태를 병합
                                "text": f"{start}-[TCA_CITES_PRIOR]->(종전공문 {shared})<-[TCA_CITES_PRIOR]-{end}",
                                "relation": f"연번 {row['start_entry']}({row['start_date']})와 연번 {row['entry_no']}"
                                            f"({row['published_on']})는 같은 종전공문 {shared} 을 인용한 재변경 후보다. "
                                            "확정된 법적 변경 이력이 아니다."}
            later, earlier = ((row["entry_no"], row["start_entry"]) if via == "TCA_REPLACED_BY"                                  # 출발 결정 기준 역방향으로 찾았더라도 설명은 선행 결정에서 후속 결정 순서로 조정
                              else (row["start_entry"], row["entry_no"]))
            return found | {"start": start, "middle": [], "confirmed": True,                                                     # 방향을 확인한 재변경 관계는 확정 관계 표시로 병합
                            "text": f"(결정 {earlier})-[TCA_REPLACED_BY]->(결정 {later})",
                            "relation": f"원천 기록: 연번 {earlier} 의 후속 결정은 연번 {later} 이다."}

        if name == "same_hs6":                                                                                                   # 같은 HS6으로 연결된 두 결정과 품목 노드를 경로로 표현
            start = f"(결정 {row['start_entry']})"                                                                                 # 조회 결과의 시작 연번을 결정 노드로 변환
            return found | {"start": start, "middle": [row["start_item"], row["hs6"], row["item"]], "confirmed": True,           # 연결 노드를 순서대로 넣어 공통 HS6 경로를 구성
                            "text": f"{start}-[TCA_HAS_ITEM]->({row['start_item']})-[TCA_IN_HS6]->(HS6 {row['hs6']})"
                                    f"<-[TCA_IN_HS6]-({row['item']})<-[TCA_HAS_ITEM]-{end}",
                            "relation": f"연번 {row['entry_no']} 도 연번 {row['start_entry']} 와 같은 HS {row['hs6']} 로 결정됐다."}

        if name == "same_rule":                                                                                                  # 규정 노드에서 해당 규정을 인용한 결정으로 연결
            return found | {"start": f"(규정 {row['rule']})", "middle": [row["rule_key"]], "confirmed": True,                      # 공통 결정 식별 정보에 규정 시작점과 인용 경로를 병합
                            "text": f"(규정 {row['rule']} {row['rule_key']})<-[TCA_CITES_RULE]-{end}",
                            "relation": f"연번 {row['entry_no']} 의 결정 원문은 {row['rule']} 을(를) 인용한다."}
        chain = "-[TCA_PARENT_OF]->".join(f"(HS {code})" for code in row["codes"])                                               # Cypher가 반환한 코드 순서로 화면용 계층 문자열 구성
        return found | {"start": f"(HS {row['codes'][0]})", "middle": row["codes"][1:] + [row["item"]], "confirmed": True,       # codes[1:]는 시작 코드를 빼고 나머지 경로를 중간 노드로 연결
                        "text": f"{chain}<-[TCA_DECIDED_AS]-({row['item']})<-[TCA_HAS_ITEM]-{end}",
                        "relation": f"연번 {row['entry_no']} 는 HS {row['codes'][0]} 아래의 {row['codes'][-1]}"
                                    f"({row['name'] or '품명 미확인'})로 결정됐다."}

    # ==============================================================
    # 새로 찾은 결정을 탐색 종류를 번갈아 MAX_GRAPH_CASES 건까지 골라 Oracle 에서 읽는다.
    # 관계 설명(relations)은 근거로 실제 읽은 결정과 이미 있던 결정에 대한 것만 남긴다.
    # 탐색 종류마다 번갈아 도착 결정을 선택해 Oracle 원문을 다시 읽음
    # region 새로 찾은 결정을 탐색 종류를 번갈아 MAX_GRAPH_CASES 건까지 골라 Oracle 에서 읽는다.
    # 기존 근거 또는 재조회에 성공한 연번만 CASE ID로 연결한다.
    # 한도 때문에 선택되지 않거나 원문을 읽을 수 없는 경로는 그래프 화면에 남지만 답변의 관계 근거에서 빠진다.
    # endregion
    # ==============================================================
    def documents(self, trace: GraphTrace, cases: list[CaseDocument], policy: DataUsagePolicy) -> list[CaseDocument]:
        have = {case["decision"]["entry_no"] for case in cases}                                                                  # 이미 Retrieval Agent가 원문을 읽은 결정 연번
        queues = [[path for path in step["paths"] if path["entry_no"] not in have] for step in trace["traversals"]]              # 이미 원문이 있는 연번을 추가 조회 큐에서 제외
        chosen: dict[str, int] = {}                                                                                              # 도착 결정 ID를 키로 중복 원문 조회 방지

        # --------------------------------------------------------------
        # 탐색 결과와 원문 선정의 별도 한도
        # 각 Cypher는 공표일 내림차순과 연번 순으로 정렬해 최대 GRAPH_PATH_LIMIT행을 돌려준다.
        # 원문 재조회는 탐색 종류마다 한 경로씩 꺼내면서 도착 ID 기준으로 중복을 줄이고, 새 결정 최대 MAX_GRAPH_CASES건을 선택한다.
        # region 탐색 결과와 원문 선정의 별도 한도
        # 조회 결과에 원문이 없는 경로는 슬롯을 다시 채우지 않고 근거 ID 없이 남긴다.
        # endregion
        # --------------------------------------------------------------
        while len(chosen) < MAX_GRAPH_CASES and any(queues):

            for queue in queues:

                if queue and len(chosen) < MAX_GRAPH_CASES:
                    path = queue.pop(0)                                                                                          # 탐색 종류를 번갈아 순회하면서 다음 Oracle 재조회 후보를 꺼냄
                    chosen[path["decision_id"]] = path["entry_no"]                                                               # 중복 방지 키는 그래프의 결정 ID, 값은 Oracle 조회용 연번
        documents: list[CaseDocument] = self.repository.decision_documents(policy, list(chosen))                                 # 그래프의 ID로 Oracle Mapper를 호출하며 같은 데이터 사용 정책 적용
        usable = have | {doc["decision"]["entry_no"] for doc in documents}                                                       # 기존 원문과 재조회 성공 원문만 근거 연결 대상으로 합침

        for step in trace["traversals"]:

            for path in step["paths"]:
                path["evidence_id"] = f"CASE:{path['entry_no']}" if path["entry_no"] in usable else None                         # 실제 Oracle 원문을 확인한 도착 결정만 CASE:연번으로 연결
        return documents                                                                                                         # 그래프에서 새로 발견해 Oracle에서 확인한 원문만 추가 근거로 반환


# 답변·검증에 함께 전달할 관계: 근거로 읽은 결정에 대한 것만 [(근거 ID, 설명과 경로)]

# ==============================================================
# Oracle 근거 ID가 연결된 경로만 답변·검증 메시지에 전달
# 같은 ID와 관계 설명 쌍을 첫 등장 순서로 중복 제거한다.
# ==============================================================
def relations_of(graph: GraphTrace | None) -> list[tuple[str, str]]:
    found = [(path["evidence_id"], f"{path['relation']} (경로: {path['text']})") for step in (graph or {}).get("traversals", [])
             for path in step["paths"] if path.get("evidence_id")]                                                               # 근거 원문과 연결된 경로만 (ID, 관계 설명) 쌍으로 구성
    return list(dict.fromkeys(found))                                                                                            # dict 삽입 순서를 이용해 같은 근거·경로 쌍을 첫 등장 순서대로 중복 제거
