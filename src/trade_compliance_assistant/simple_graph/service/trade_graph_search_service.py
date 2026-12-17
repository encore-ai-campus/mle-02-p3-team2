"""그래프 탐색 Service: 고정 Cypher 4종을 실행하고, 찾은 결정의 원천 키로 Oracle 에서 근거를 다시 읽습니다.

그래프는 연결 관계만 알려 줍니다. 답변 근거의 원문은 항상 Oracle 에서 현재 데이터 사용 정책으로 조회합니다.
"""

import logging                                                                                                              # 탐색 실패 시 유출 가능성이 있는 메시지 대신 오류 타입을 기록

from ..config import GRAPH_PATH_LIMIT, MAX_GRAPH_CASES, MAX_GRAPH_START                                                     # 대체 시작 결정 수·질의당 경로 수·새로 읽을 결정 수 제한
from .data_usage_service import CLSF_DECISION, GRAPH_PATH, HS_CODE, RAG_PATH, RULE_DOC, DataUsagePolicy                     # 자료 종류와 RAG·그래프 경로별 정책 적용
from .question_analysis_service import QuestionAnalysis                                                                     # 질문의 명시 연번과 HS 코드를 읽는 구조화 모델
from .trade_search_service import cited_rules                                                                               # 질문 원문에서 통칙·주의 인용 위치를 추출
from ..model.evidence_model import CaseDocument                                                                             # 근거 문서 자료형
from ..model.graph_model import GraphPath, GraphSearchResult, GraphTrace                                                    # 그래프 경로·탐색 결과 자료형
from ..repository.trade_graph_repository import TradeGraphRepository                                                        # Neo4j 조회 Repository
from ..repository.trade_repository import TradeRepository                                                                   # Oracle 원문 조회 Repository

logger = logging.getLogger(__name__)                                                                                        # 그래프 검색 실패를 모듈 이름과 함께 기록

LABELS = {"reclassification": "재변경 후보", "same_hs6": "같은 HS 6자리 결정", "same_rule": "같은 통칙·주 인용",                              # 탐색 ID를 로그와 화면에서 읽을 수 있는 한글 유형명으로 대응
          "hs_hierarchy": "HS 계층"}
# 시작 결정(Oracle 근거 또는 질문의 연번)이 있어야 하는 탐색
NEEDS_START = ("reclassification", "same_hs6")                                                                              # 결정 연번을 시작점으로 요구하는 두 탐색 ID


# ==============================================================
# Neo4j의 연결 결과를 현재 정책에 맞는 Oracle 결정 원문 근거로 연결
# ==============================================================
class TradeGraphSearchService:

    # ==============================================================
    # Controller에서 Oracle Repository와 Neo4j Repository를 받아 관할 데이터 접근을 분리
    # ==============================================================
    def __init__(self, repository: TradeRepository, graph: TradeGraphRepository) -> None:
        self.repository = repository                                                                                        # Oracle에서 정책에 맞는 결정 원문을 읽는 의존 객체
        self.graph = graph                                                                                                  # Neo4j의 고정 Cypher Mapper를 실행하는 의존 객체

    # ==============================================================
    # 그래프에 쓸 수 있는 원천 파일: 검색 근거로 쓸 수 있고(RAG) 그래프 사용이 허용된(GRAPH_ALLOWED) 것
    # 결정·해석 규정·HS 코드 종류별 그래프 탐색에 쓸 허용 원천 ID를 반환
    # ==============================================================
    def allowed_sources(self, policy: DataUsagePolicy) -> dict[str, list[str]]:
        kinds = {"decision_sources": CLSF_DECISION, "rule_sources": RULE_DOC, "code_sources": HS_CODE}                      # Cypher 바인드 이름을 Oracle 정책의 자료 종류와 대응
        return {name: policy.allowed(kind, RAG_PATH, GRAPH_PATH) for name, kind in kinds.items()}                           # RAG와 그래프 이용 조건을 모두 만족한 파일만 각 종류의 바인드에 포함

    # ==============================================================
    # 반환: {graph: 추적 정보, graph_documents: Oracle 에서 다시 읽은 결정 근거}
    # cases 는 Retrieval Agent 가 찾은 결정 근거다.
    # 계획된 네 가지 고정 탐색 중 요청한 종류를 실행하고 추적·원문 근거를 반환
    # 질문에 명시된 연번을 우선하며 없으면 검색 결정 상위 일부의 연번을 사용한다.
    # 반환은 graph의 상태·경로 기록과 Oracle에서 다시 읽은 graph_documents다.
    # region 계획된 네 가지 고정 탐색 중 요청한 종류를 실행하고 추적·원문 근거를 반환
    # 탐색 시작점이 없으면 해당 문장을 실행하지 않고 skipped로 남긴다. 성공했지만 경로가 없는 경우 DONE과 빈 경로가 남는다.
    # 결정 원천 허용 목록이 비면 RESTRICTED다. Neo4j 질의 또는 경로 해석에 실패하면 FAILED와 빈 그래프 자료를 반환한다.
    # endregion
    # ==============================================================
    def explore(self, question: str, analysis: QuestionAnalysis, cases: list[CaseDocument], traversals: list[str],
                policy: DataUsagePolicy) -> GraphSearchResult:
        allowed = self.allowed_sources(policy)                                                                              # 자료 종류마다 RAG와 그래프 경로에서 허용된 원천 ID 수집
        allowed_ids = {value for values in allowed.values() for value in values}                                            # 세 허용 목록을 평탄화한 집합으로 경로 결과를 한 번 더 점검
        entries = analysis.entry_numbers or [case["decision"]["entry_no"] for case in cases[:MAX_GRAPH_START]]              # 연번이 없을 때만 Oracle 검색 결과의 상위 결정 사용
        trace: GraphTrace = {"status": "DONE", "start_entries": entries, "traversals": []}                                  # 실행 상태와 시작 연번, 탐색별 결과를 누적할 응답 틀

        if not allowed["decision_sources"]:                                                                                 # 결정 원문이 정책으로 막힌 경우 Neo4j 접속도 하지 않음
            return {"graph": trace | {"status": "RESTRICTED"}, "graph_documents": []}                                       # 결정 원천이 금지되면 그래프 후보와 답변용 원문을 모두 비움

        try:                                                                                                                # 한 탐색 실패가 Oracle 검색 근거까지 중단시키지 않도록 그래프 구간을 분리

            for name in traversals:                                                                                         # Planner가 선택한 탐색 ID 순서대로 고정 문장을 준비
                parameters = self.parameters(name, question, analysis, cases, entries, allowed)                             # 질문·검색 결과·정책에 맞는 바인드만 계산

                if parameters is None:                                                                                      # 시작점·필요 원천이 없는 탐색은 행을 읽지 않고 사유를 기록
                    trace["traversals"].append({"name": name, "label": LABELS[name], "paths": [],                           # 시작 정보 부족을 실행 결과에 남겨 생략 사유를 확인 가능하게 함
                                                "skipped": "시작할 결정·코드·규정이 없음"})
                    continue                                                                                                # 시작점 없는 이 문장은 건너뛰고 다음 탐색 유형으로 이동
                rows = self.graph.select(name, parameters)                                                                  # Planner가 선택한 고정 문장 이름과 값만 Repository에 전달
                # 조회 조건과 별개로 한 번 더 확인: 허용되지 않은 원천이 섞인 경로는 버린다
                paths: list[GraphPath] = [self.path(name, row) for row in rows if set(row["sources"]) <= allowed_ids]       # RETURN의 sources가 허용 집합의 부분집합인 경로만 구조화
                trace["traversals"].append({"name": name, "label": LABELS[name], "paths": paths})                           # 이름·표시명·허용 경로를 State에 전달할 추적 객체에 저장
        except Exception as error:                                                                                          # Neo4j 장애·설정 누락: Oracle 근거만 쓴다
            logger.warning("그래프 탐색 실패: %s", type(error).__name__)                                                           # 민감할 수 있는 오류 메시지 대신 예외 유형만 로그로 남김
            return {"graph": trace | {"status": "FAILED", "error": type(error).__name__, "traversals": []},                 # 실패한 경로를 지우고 실패 유형만 보존해 Oracle 근거 기반 처리를 계속하게 함
                    "graph_documents": []}
        return {"graph": trace, "graph_documents": self.documents(trace, cases, policy)}                                    # 경로 기록과 Oracle에서 재확보한 원문을 다음 Agent 입력으로 반환

    # ==============================================================
    # 탐색 종류별 시작점과 허용 원천을 Cypher 값으로 묶어 반환
    # 재변경 후보·같은 HS6은 질문 또는 검색 결정의 연번에서 시작한다.
    # 같은 통칙·주는 질문에 인용한 규정 위치를 우선하며 없으면 시작 결정이 인용한 규정을 찾는다.
    # region 탐색 종류별 시작점과 허용 원천을 Cypher 값으로 묶어 반환
    # HS 계층은 질문에 적힌 코드가 우선이다. 없으면 검색 결정의 HS6에서 앞 네 자리 호를 잘라 사용한다.
    # 필요한 시작점이나 규정·품명 원천이 없는 경우 None으로 반환해 그 탐색을 건너뛴다.
    # endregion
    # ==============================================================
    def parameters(self, name: str, question: str, analysis: QuestionAnalysis, cases: list[CaseDocument],
                   entries: list[int], allowed: dict[str, list[str]]) -> dict[str, object] | None:
        base = {"limit": GRAPH_PATH_LIMIT, "decision_sources": allowed["decision_sources"]}                                 # 모든 문장에서 공유하는 탐색 상한과 결정 원천 바인드

        if name in NEEDS_START:                                                                                             # 이 탐색들은 시작 결정의 연번 목록을 필수 조건으로 사용
            return base | {"entries": entries} if entries else None                                                         # dict 합집합으로 개별 시작 조건을 넣고 공통 조건은 유지

        if name == "same_rule":                                                                                             # 규정 연결 탐색은 질문 인용 또는 시작 결정에서 규정 위치를 찾음
            locators = [unit for unit, _ in cited_rules(question)]                                                          # 질문에 직접 적힌 통칙·주 식별자만 시작 규정 후보로 추출

            if not (allowed["rule_sources"] and (locators or entries)):                                                     # 규정 원천도 없고 시작 결정도 없으면 고정 Mapper를 실행할 수 없음
                return None                                                                                                 # 호출자에게 탐색 생략을 표시
            # 질문에 규정을 적었으면 그 규정만, 없으면 시작 결정이 인용한 규정
            return base | {"rule_sources": allowed["rule_sources"], "locators": locators,                                   # 질문 인용이 있으면 결정 연번 대신 해당 규정 위치만 시작 조건으로 전달
                           "entries": [] if locators else entries}                                                          # 질문에 명시한 규정이 있으면 결정 연번 조건은 빈 배열로 전달
        codes = [code for code in analysis.hs_codes]                                                                        # 질문 분석에서 검증된 HS 코드를 우선 탐색 시작 후보로 복사

        if not codes:                                                                                                       # 코드를 적지 않았으면 시작 결정의 호(4자리)
            codes = [code[:4] for case in cases[:MAX_GRAPH_START] for code in case["decision"]["decided_hs6"] if code]      # Oracle 결정의 HS6에서 앞 네 자리 호만 뽑아 계층 탐색 시작점으로 구성

        if not (codes and allowed["code_sources"]):                                                                         # HS 시작 코드와 허용 품명 원천이 모두 있어야 고정 Cypher 실행 가능
            return None                                                                                                     # 허용 HS 원천이나 유효 코드가 없으면 탐색을 생략
        return base | {"code_sources": allowed["code_sources"], "codes": list(dict.fromkeys(codes))}                        # 중복 코드를 첫 등장 순서대로 제거하고 허용 HS 원천도 함께 전달

    # ==============================================================
    # 조회 행 하나 -> 시작 노드, 중간 노드·관계, 끝 결정, 읽는 경로 문자열
    # Cypher 별칭으로 받은 행을 화면 추적 및 답변 보조 설명으로 변환
    # 시작과 끝의 결정 연번은 표시용이고 decision_id는 Oracle 원문을 다시 찾는 키다.
    # 노드는 결정·품목·HS 코드·규정 등을 나타내고 Label은 그 노드 종류를, Property는 연번·원천 ID 같은 값을 나타낸다.
    # region Cypher 별칭으로 받은 행을 화면 추적 및 답변 보조 설명으로 변환
    # Relationship은 인용·후속 결정·품목 소속·HS 계층 같은 연결 종류와 방향을 나타낸다.
    # 같은 종전공문 인용은 재변경 후보라 confirmed=False다. 후속 연결은 원천에 기록된 방향을 재현한다.
    # 다른 탐색의 confirmed=True는 같은 코드·규정 등 질의한 연결이 있다는 표시다. 현행 법적 품목분류 판정은 아니다.
    # endregion
    # ==============================================================
    def path(self, name: str, row: dict) -> GraphPath:
        end = f"(결정 {row['entry_no']})"                                                                                     # 현재 결과 결정의 연번을 경로 표시용 노드 표기로 구성
        found = {"decision_id": row["decision_id"], "entry_no": row["entry_no"], "published_on": row["published_on"]}       # 결정 내부 ID와 연번·공표일은 후속 조회와 사용자 표시에 각각 사용

        if name == "reclassification":                                                                                      # 같은 종전공문 후보와 원천에 기록된 후속 결정 관계를 구분
            start = f"(결정 {row['start_entry']})"                                                                            # 재변경 문장에 표시할 시작 결정
            via = row["via"]                                                                                                # 두 결정을 잇는 관계 종류

            if via == "TCA_CITES_PRIOR":                                                                                    # 두 결정이 같은 종전공문을 인용했다는 간접 증거
                shared = ", ".join(row["shared"])                                                                           # 양쪽 결정이 함께 인용한 종전공문 번호를 화면 문자열로 결합
                return found | {"start": start, "middle": row["shared"], "confirmed": False,                                # 간접 후보는 추적에 남기되 확정 관계로 표시하지 않음
                                "text": f"{start}-[TCA_CITES_PRIOR]->(종전공문 {shared})<-[TCA_CITES_PRIOR]-{end}",
                                "relation": f"연번 {row['start_entry']}({row['start_date']})와 연번 {row['entry_no']}"
                                            f"({row['published_on']})는 같은 종전공문 {shared} 을 인용한 재변경 후보다. "
                                            "확정된 법적 변경 이력이 아니다."}
            later, earlier = ((row["entry_no"], row["start_entry"]) if via == "TCA_REPLACED_BY"                             # 조회가 어느 쪽에서 시작됐어도 원천 관계의 앞뒤 방향을 계산
                              else (row["start_entry"], row["entry_no"]))
            return found | {"start": start, "middle": [], "confirmed": True,                                                # Neo4j의 방향성 관계를 읽기 편한 시작·종료 결정 순서로 표시
                            "text": f"(결정 {earlier})-[TCA_REPLACED_BY]->(결정 {later})",
                            "relation": f"원천 기록: 연번 {earlier} 의 후속 결정은 연번 {later} 이다."}

        if name == "same_hs6":                                                                                              # 같은 HS6 결정을 품목·코드 관계를 거쳐 표현
            start = f"(결정 {row['start_entry']})"                                                                            # 시작 결정 노드를 경로 표시 형식으로 표현
            return found | {"start": start, "middle": [row["start_item"], row["hs6"], row["item"]], "confirmed": True,      # 검색된 실제 관계를 확정 연결 표시로 구성하되 법적 판정으로 해석하지 않음
                            "text": f"{start}-[TCA_HAS_ITEM]->({row['start_item']})-[TCA_IN_HS6]->(HS6 {row['hs6']})"
                                    f"<-[TCA_IN_HS6]-({row['item']})<-[TCA_HAS_ITEM]-{end}",
                            "relation": f"연번 {row['entry_no']} 도 연번 {row['start_entry']} 와 같은 HS {row['hs6']} 로 결정됐다."}

        if name == "same_rule":                                                                                             # 같은 규정 인용을 결정 원문에 기록된 사실로 표현
            return found | {"start": f"(규정 {row['rule']})", "middle": [row["rule_key"]], "confirmed": True,                 # 규정 유형과 조·항 식별자를 표시용 경로에 포함
                            "text": f"(규정 {row['rule']} {row['rule_key']})<-[TCA_CITES_RULE]-{end}",
                            "relation": f"연번 {row['entry_no']} 의 결정 원문은 {row['rule']} 을(를) 인용한다."}
        chain = "-[TCA_PARENT_OF]->".join(f"(HS {code})" for code in row["codes"])                                          # 반환된 코드 순서를 부모→자식 관계 문자열로 연결
        return found | {"start": f"(HS {row['codes'][0]})", "middle": row["codes"][1:] + [row["item"]], "confirmed": True,  # 부모·자식 코드와 품목 경로를 변환해 시작점부터 반환
                        "text": f"{chain}<-[TCA_DECIDED_AS]-({row['item']})<-[TCA_HAS_ITEM]-{end}",
                        "relation": f"연번 {row['entry_no']} 는 HS {row['codes'][0]} 아래의 {row['codes'][-1]}"
                                    f"({row['name'] or '품명 미확인'})로 결정됐다."}

    # ==============================================================
    # 새로 찾은 결정을 탐색 종류를 번갈아 MAX_GRAPH_CASES 건까지 골라 Oracle 에서 읽는다.
    # 관계 설명(relations)은 근거로 실제 읽은 결정과 이미 있던 결정에 대한 것만 남긴다.
    # 새 결정 ID를 골라 Oracle에서 근거로 읽고 기존 근거와 연결 가능한 경로에 ID를 붙임
    # 시작 검색에 이미 포함된 연번은 다시 읽지 않고 네 종류의 후보 큐를 번갈아 본다.
    # 선택된 내부 decision_id를 Oracle에 넘기며 현재 정책에서 원문을 읽을 수 있는 경우만 새 근거가 된다.
    # region 새 결정 ID를 골라 Oracle에서 근거로 읽고 기존 근거와 연결 가능한 경로에 ID를 붙임
    # 기존 또는 새로 읽은 결정에 연결된 경로만 CASE:연번을 갖는다. Oracle에서 제외된 경로는 화면 추적에 남더라도 답변 관계에는 들어가지 않는다.
    # endregion
    # ==============================================================
    def documents(self, trace: GraphTrace, cases: list[CaseDocument], policy: DataUsagePolicy) -> list[CaseDocument]:
        have = {case["decision"]["entry_no"] for case in cases}                                                             # Oracle 검색에서 이미 원문을 확보한 결정 연번의 집합
        queues = [[path for path in step["paths"] if path["entry_no"] not in have] for step in trace["traversals"]]         # 탐색 종류별 후보 큐에서 원문을 이미 읽은 결정을 제외
        chosen: dict[str, int] = {}                                                                                         # 그래프 내부 ID별로 중복 없이 선택한 연번을 보관

        while len(chosen) < MAX_GRAPH_CASES and any(queues):                                                                # 후보 상한에 도달하거나 모든 탐색 큐가 빌 때까지 선택

            for queue in queues:                                                                                            # 한 탐색 유형이 독점하지 않도록 각 큐에서 번갈아 확인

                if queue and len(chosen) < MAX_GRAPH_CASES:                                                                 # 비어 있지 않은 큐에서만, 허용 상한 안에서 꺼냄
                    path = queue.pop(0)                                                                                     # 해당 유형의 다음 후보 경로를 선택
                    chosen[path["decision_id"]] = path["entry_no"]                                                          # 동일한 내부 결정 ID를 한 건으로 취급
        documents: list[CaseDocument] = self.repository.decision_documents(policy, list(chosen))                            # 정책을 다시 적용하는 Oracle 조회에 결정 ID 목록을 전달
        usable = have | {doc["decision"]["entry_no"] for doc in documents}                                                  # 기존 근거와 Oracle 재조회 성공 근거의 연번을 합집합으로 결합

        for step in trace["traversals"]:                                                                                    # Planner가 요청한 탐색 유형별 경로를 다시 방문

            for path in step["paths"]:                                                                                      # 각 경로에 원문 근거를 확보했는지 표시
                path["evidence_id"] = f"CASE:{path['entry_no']}" if path["entry_no"] in usable else None                    # 유효한 결정 근거를 확보한 경로에만 답변에서 인용할 ID 부여
        return documents                                                                                                    # 기존 검색 결과에 더할 수 있는 정책 통과 Oracle 문서만 반환


# 답변에 알릴 관계: 근거로 읽은 결정에 대한 것만 [(근거 ID, 설명)]

# ==============================================================
# Oracle 근거 ID가 연결된 경로만 골라 중복 없는 (근거 ID, 관계 설명) 목록을 반환
# ==============================================================
def relations_of(graph: GraphTrace | None) -> list[tuple[str, str]]:
    found = [(path["evidence_id"], path["relation"]) for step in (graph or {}).get("traversals", [])                        # 추적 값이 None이어도 빈 결과로 다루고 근거 연결 관계만 추출
             for path in step["paths"] if path.get("evidence_id")]
    return list(dict.fromkeys(found))                                                                                       # 근거 ID와 관계 설명이 모두 같은 항목은 첫 등장만 유지
