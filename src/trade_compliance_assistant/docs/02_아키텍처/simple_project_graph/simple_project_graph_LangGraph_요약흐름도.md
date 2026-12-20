# `simple_project_graph` LangGraph 요약 흐름도 (Neo4j 실전판)

`simple_project_graph` 패키지에서 질문 한 건이 지나는 LangGraph 노드를 **대표 실행 순서대로 한 화면에** 그린 요약 흐름도다. 노드마다 하는 일, 판단 주체(LLM·DB·코드), Supervisor 조건 분기·종료·복구는 [simple_project_graph LangGraph 상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md)에 있다. 기준은 2026-12-20 `main` 소스(`0a3c4e0` 이후 소스 변경 없음)다.

문서 목차: [상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_project_graph_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_project_graph_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_project_graph/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_project_graph/service/trade_supervisor_service.py) · [`trade_graph_search_service.py`](../../../simple_project_graph/service/trade_graph_search_service.py)

**읽는 법.** 실제 그래프는 모든 노드가 `supervisor`로 돌아오고 `supervisor`가 규칙 함수 `decide`로 다음 노드를 고르는 별(허브) 구조다. 아래 화살표 하나는 "노드 → `supervisor` → 다음 노드"를 줄인 것이고, 실선은 대표 순서, 점선은 건너뛰기·종료·복구다. 색상은 프로젝트 공통 범례([README](../../README.md#핵심-구성도))를 따른다.

## 1. 요약 흐름도

```mermaid
flowchart LR
    S(["시작"]) --> IG["input_guard<br/>질문 안전 검사"]
    IG --> PL["planner<br/>질문 분석·계획"]
    PL -->|"사례 검색이 필요하면"| RA["retrieval_agent<br/>사례·규정 검색 (묶음 조회)"]
    PL -.->|"관세율만 물으면 검색 생략"| DA
    RA -->|"관계를 물었으면"| GA["graph_agent<br/>결정 사이 관계 탐색 (묶음 조회)"]
    RA -.->|"관계를 안 물었으면"| DA
    GA --> DA["data_agent<br/>HS 후보·관세율"]
    DA --> AN["answer_agent<br/>답변 생성"]
    RA -.->|"관세율을 안 물었으면"| AN
    GA -.->|"관세율을 안 물었으면"| AN
    AN --> VE["verification_agent<br/>답변 검증"]
    VE -->|"통과하면"| OG["output_guard<br/>최종 답변 안전 검사"]
    OG --> E(["끝"])
    VE -.->|"근거 부족: 한 번 다시 검색"| PL
    VE -.->|"근거와 다름: 한 번 다시 쓰기"| AN
    IG -.->|"위험하거나 무역 질문이 아니면"| E
    VE -.->|"보류·차단으로 끝냄"| OG
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class S,E ctrl
    class PL sup
    class RA,DA,AN agent
    class GA search
    class IG,VE,OG guard
```

---

다음 문서: [simple_project_graph LangGraph 상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md) · [LangGraph 흐름도 종합(네 패키지 비교)](../LangGraph_흐름도.md)
