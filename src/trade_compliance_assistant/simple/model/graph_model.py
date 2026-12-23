# 원본: simple_project_graph, sync_packages.py 로 복사
"""그래프 자료형: Neo4j 관계 경로와 탐색 기록."""

from typing import Literal, NotRequired, TypedDict   # TypedDict 선언·선택 키·고정 문자열

from .evidence_model import CaseDocument             # 근거 문서 자료형


# ==============================================================
# Neo4j 가 찾은 관계 경로 한 건
# evidence_id 가 있는 경로만 답변·검증에 전달된다.
# ==============================================================
class GraphPath(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    decision_id: str                                 # 경로 끝 결정 ID
    entry_no: int                                    # 경로 끝 결정 연번
    published_on: str | None                         # 경로 끝 결정 공표일
    start: str                                       # 경로 시작 노드 표시
    middle: list[str]                                # 시작과 끝 사이의 노드
    confirmed: bool                                  # 확정된 관계인가(재변경 후보는 False)
    text: str                                        # 경로를 읽기 쉽게 나타낸 문자열
    relation: str                                    # 경로의 업무 의미 설명
    evidence_id: NotRequired[str | None]             # Neo4j 원문을 확보한 경로의 CASE:연번. 확보하지 못하면 None


# ==============================================================
# 고정 Cypher 탐색 한 종류의 결과
# ==============================================================
class GraphTraversal(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    name: str                                        # 탐색 이름(reclassification 등)
    label: str                                       # 화면 표시 이름
    paths: list[GraphPath]                           # 찾은 경로
    skipped: NotRequired[str]                        # 시작점이 없어 탐색하지 않은 이유


# ==============================================================
# 그래프 탐색 전체 기록
# ==============================================================
class GraphTrace(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    status: Literal["DONE", "RESTRICTED", "FAILED"]  # 완료 / 정책으로 제한 / 실패
    start_entries: list[int]                         # 탐색을 시작한 결정 연번
    traversals: list[GraphTraversal]                 # 탐색 종류별 결과
    error: NotRequired[str]                          # 실패 시 예외 종류 이름


# ==============================================================
# Graph Agent 가 State 에 돌려주는 값
# ==============================================================
class GraphSearchResult(TypedDict):

    # ==============================================================
    # 멤버 변수 (딕셔너리 키)
    # ==============================================================
    graph: GraphTrace                                # 관계 탐색 기록
    graph_documents: list[CaseDocument]              # 경로로 찾아 Neo4j 에서 다시 읽은 결정 원문
