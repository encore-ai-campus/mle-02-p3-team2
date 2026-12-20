# `simple_graph` LangGraph 상세 흐름도 (Neo4j 기본판)

`simple_graph` 패키지의 LangGraph 노드마다 **하는 일, 판단 주체, Supervisor 조건 분기와 종료·복구**를 그린 상세 흐름도다. 대표 실행 순서만 보려면 [simple_graph LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md)를 본다. 기준은 2026-12-20 `main` 소스(`0a3c4e0` 이후 소스 변경 없음)다.

문서 목차: [요약 흐름도](simple_graph_LangGraph_요약흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_graph_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_graph_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_graph/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_graph/service/trade_supervisor_service.py) · [`trade_graph_search_service.py`](../../../simple_graph/service/trade_graph_search_service.py)

## 목차

- [1. 상세 흐름도](#1-상세-흐름도)
- [2. 노드별 판단 주체](#2-노드별-판단-주체)
- [3. 관련 문서](#3-관련-문서)

**읽는 법.**

- 실제 LangGraph는 노드 하나가 끝날 때마다 `supervisor`로 돌아오고, `supervisor`가 규칙(코드, `decide`)으로 다음 노드를 고르는 구조다. 그래서 그림의 마름모는 "아직 안 한 일이 있나?"를 순서대로 묻는 확인 질문이다. 이미 끝난 일은 '아니요'로 건너뛰고 다음 확인으로 간다.
- 예를 들어 "처음 들어온 질문인가? (질문 분석 전)"는 질문 분석을 할지 말지 고르는 것이 아니다. 질문 분석은 질문마다 한 번 꼭 한다. 이 확인은 분석이 끝난 뒤 `supervisor`가 다시 불렸을 때 분석을 또 하지 않게 하는 것이다.
- 단계 앞 꼬리표는 누가 판단하는지다: **[LLM]** 채팅 모델(`gpt-6-luna`, 안전 검사 NeMo Guardrails 포함), **[DB]** 읽기 전용 SQL·Cypher 조회, **[코드]** Python 규칙·계산, **[임베딩]** 검색문을 벡터로 바꾸기(판단 없음).
- 끝나는 상태: **답변 완료**(`ANSWERED`), **답변 보류**(`WITHHELD`, 근거 부족·업무 범위 밖·검사 실패 등), **차단**(`BLOCKED`, 위험한 요청·자료·답변), **근거만 반환**(`SEARCH_ONLY`).
- 색상은 프로젝트 공통 범례([README](../../README.md#핵심-구성도))를 따른다.

## 1. 상세 흐름도

```mermaid
flowchart TD
    N0["supervisor는 노드 하나가 끝날 때마다 다시 불려<br/>아래 마름모를 위에서부터 다시 확인한다.<br/>이미 끝난 일은 '아니요'로 건너뛴다."]
    S(["시작<br/>질문이 들어옴"]) --> D0{"supervisor<br/>처음 들어온 질문인가?<br/>(질문 분석 전)"}
    D0 -->|"예: 분석부터"| P1
    D0 -->|"아니요: 이미 분석함"| D1
    subgraph PLN["planner: 질문 분석·실행 계획"]
        P1["[코드] 'HS 코드 + 관세율' 형식의 간단한 질문인지 확인"]
        P2["[LLM] 질문 분석<br/>LLM 실패 시 [코드] 규칙으로 분석"]
        P3["[코드] 기준일 정하기"]
        P4["[DB] 수입국별 관세율 자료 사용 제한 확인<br/>관세 질문일 때만"]
        P5["[코드] 실행 계획 만들기<br/>질문 표현으로 관계 탐색 종류 고르기<br/>재변경 · 같은 번호 · 같은 통칙 · 하위 계층"]
        P1 -->|"아니요"| P2 --> P3
        P1 -->|"예 (분석 LLM 생략)"| P3
        P3 --> P4 --> P5
    end
    P5 --> D1{"무역·관세 질문인가?"}
    D1 -->|"아니요"| X1(["종료: 답변 보류<br/>업무 범위 밖"])
    D1 -->|"예"| D2{"사례·규정 검색이 필요한데<br/>아직 안 했나?"}
    D2 -->|"예"| R1
    subgraph RET["retrieval_agent: 결정 사례·해석 규정 검색"]
        R1["[임베딩] 검색문을 벡터로 바꾸기"]
        R2["[DB] Neo4j 벡터 검색 2번<br/>결정 사례 · 해석 규정"]
        R3["[코드] 키워드 검색 + 순위 합치기 (BM25, RRF)"]
        R4["[DB] 결정 원문 읽기"]
        R1 --> R2 --> R3 --> R4
    end
    D2 -->|"아니요"| DG
    R4 --> DG{"관계를 묻는 질문인데<br/>아직 탐색 안 했나?"}
    DG -->|"예"| G1
    subgraph GRA["graph_agent: 결정 사이 관계 탐색"]
        G1["[코드] 탐색을 시작할 결정 정하기<br/>질문의 연번 또는 검색된 사례 상위"]
        G2{"결정 자료를<br/>쓸 수 있나? (사용 정책)"}
        G3["[DB] 미리 만든 Cypher를 탐색 종류마다 실행<br/>재변경 후보 · 같은 HS 6자리<br/>같은 통칙·주 · HS 하위 계층"]
        G4["[코드] 쓸 수 있는 자료의 경로만 남기기"]
        G5["[DB] 경로로 새로 찾은 결정 원문 읽기"]
        G1 --> G2
        G2 -->|"예"| G3 --> G4 --> G5
    end
    G2 -->|"아니요"| GR["관계 탐색 안 함<br/>안내 문구만 남김"]
    G5 --> D3
    GR --> D3
    DG -->|"아니요"| D3{"관세율이 필요한데<br/>아직 조회 안 했나?"}
    D3 -->|"예"| T1
    subgraph DAT["data_agent: HS 후보·관세율"]
        T1{"HS 코드를 질문에서 못 얻어<br/>후보를 골라야 하나?"}
        T2["[LLM] HS 6자리 후보 고르기<br/>후보 목록 안에서만"]
        T3["[DB] 관세율 원천 확인 · 관세율 JSON 읽기"]
        T4["[코드] JSON에서 기준일 세율 고르기 · 표 만들기"]
        T1 -->|"예"| T2 --> T3
        T1 -->|"아니요"| T3
        T3 --> T4
    end
    D3 -->|"아니요"| D4
    T4 --> D4{"근거만 달라는<br/>검색 전용 요청인가?"}
    D4 -->|"예"| X2(["종료: 근거만 반환"])
    D4 -->|"아니요"| D5{"찾은 근거<br/>(사례·규정·관계 경로·관세율)가 있나?"}
    D5 -->|"아니요"| X3(["종료: 답변 보류<br/>근거 없음 또는 사용 제한"])
    D5 -->|"예"| A1["[LLM] answer_agent<br/>근거와 관계 경로로 답변 쓰기"]
    A1 --> A2{"LLM이 '근거 부족'이라고<br/>답을 보류했나?"}
    A2 -->|"예"| X4(["종료: 답변 보류<br/>LLM이 근거 부족 판단"])
    A2 -->|"아니요"| C1["[코드] code_check<br/>인용 번호·세율·HS 번호·단정 표현 검사"]
    C1 --> D6{"문제가 있나?"}
    D6 -->|"예"| X5(["종료: 답변 보류<br/>검사 실패"])
    D6 -->|"아니요"| X6(["종료: 답변 완료"])
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef note fill:#ffffff,stroke:#b8b8b8,stroke-dasharray:4 3,color:#333333
    class S,X1,X2,X3,X4,X5,X6 ctrl
    class D0,D1,D2,DG,D3,D4,D5,D6,P1,P2,P3,P4,P5 sup
    class R1,R2,R3,R4,T1,T2,T3,T4,A1,A2 agent
    class G1,G2,G3,G4,G5,GR search
    class C1 guard
    class N0 note
```

- 관계 탐색은 **LLM이 Cypher를 만들지 않는다.** planner가 질문 표현(예: "재변경", "같은 번호", "하위")으로 탐색 종류를 고르고(`GRAPH_WORDS` 정규식), 미리 만들어 둔 Cypher 4개 중 해당하는 것만 실행한다. 탐색 중 오류가 나면 "관계는 확인하지 못했다"는 안내만 남기고 다음 단계로 간다.
- 관계를 묻는 질문이면 사례 검색도 꼭 한다. 탐색을 시작할 결정을 검색 결과에서 얻기 때문이다(질문에 HS 코드가 있는 하위 계층 탐색만 예외).

## 2. 노드별 판단 주체

| 노드 | 하는 일 | LLM | DB (Cypher) | 코드 |
|---|---|---|---|---|
| `supervisor` | 다음에 할 일·끝낼지 고르기 | | | 다음 노드 고르기(`decide`), 근거 묶기(`assemble`) |
| `planner` | 질문 분석·기준일·자료 사용 제한·실행 계획 | 질문 분석 | 관세율 원천 확인 | 실행 계획(`make_plan`), 관계 탐색 종류 고르기(`graph_traversals`) |
| `retrieval_agent` | 사례·규정 검색 | | 벡터 검색 2번, 결정 원문 읽기 | 키워드 검색(BM25), 순위 합치기(RRF) |
| `graph_agent` | 결정 사이 관계 탐색 | | 미리 만든 Cypher 4개(탐색 종류마다 1번), 새로 찾은 결정 원문 | 시작 결정 정하기, 쓸 수 있는 자료만 남기기 |
| `data_agent` | HS 후보·관세율 | HS 6자리 후보 고르기 | 관세율 원천 확인, 관세율 JSON 읽기(`select_rate_codes`) | JSON에서 기준일 세율 고르기 |
| `answer_agent` | 답변 작성 | 답변 쓰기 | | LLM이 답을 보류했는지 확인 |
| `code_check` | 답변 검사 | | | 인용 번호·세율·HS 번호 검사, 단정 표현 검사 |

## 3. 관련 문서

[LangGraph 흐름도 종합](../LangGraph_흐름도.md)(네 패키지 비교, 확인 방법) · [Multi-Agent 설계](../Multi-Agent_설계.md)(State, `decide` 규칙, 복구 정책) · [Guardrails 설계](../Guardrails_Verification_설계.md) · [데이터 조회 상세설계 종합](../데이터_조회_상세설계.md) · [simple_graph LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md)
