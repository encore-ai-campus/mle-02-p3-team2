# LangGraph 흐름도 종합 (네 패키지)

> **최종 갱신 2026-12-26 (`707b3de6`).** 본문과 그림을 현재 소스에 맞췄어요. 갈림 질문 방식의 옛 설명은 패키지별 문서의 접어 둔 '이전 설계'에만 있어요.

질문 한 건이 LangGraph 워크플로에서 어떤 노드를 어떤 순서로 지나는지 네 패키지(`simple`, `simple_graph`, `simple_project`, `simple_project_graph`)를 비교하는 종합 문서예요. 패키지마다 **요약 흐름도**(한 화면에 보이는 대표 순서)와 **상세 흐름도**(노드마다 하는 일, 누가 판단하는지, 조건 분기)는 패키지 폴더의 별도 문서에 있어요([2절](#2-패키지별-langgraph-흐름도)). 기준은 `707b3de6`(2026-12-26) 소스예요.

문서 목차: [README](../README.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [데이터 조회 상세설계](데이터_조회_상세설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [아키텍처](시스템_아키텍처.md)

## 목차

- [0. 읽는 법](#0-읽는-법)
- [1. 네 패키지 한눈에 비교](#1-네-패키지-한눈에-비교)
- [2. 패키지별 LangGraph 흐름도](#2-패키지별-langgraph-흐름도)
- [3. 확인 방법과 기존 문서와의 차이](#3-확인-방법과-기존-문서와의-차이)
- [4. 관련 문서](#4-관련-문서)

## 0. 읽는 법

- **실제 그래프 모양은 별(허브) 구조예요.** 노드 하나가 일을 마치면 항상 `supervisor`로 돌아오고(`add_edge(name, "supervisor")`), `supervisor`가 다음에 할 일이나 끝낼지를 골라요(`add_conditional_edges`). 패키지별 요약·상세 흐름도는 이 허브를 펼쳐서 **실제로 실행되는 순서**대로 그렸어요. 흐름도의 화살표 하나는 "노드 → `supervisor` → 다음 노드"를 줄인 것이에요.
- **`supervisor`는 LLM이 아니라 코드 규칙(`decide`)으로 골라요.** 상세 흐름도의 마름모는 "아직 안 한 일이 있나?"를 위에서부터 순서대로 묻는 확인 질문이에요. `supervisor`는 노드가 끝날 때마다 다시 불려 처음부터 다시 확인하고, 이미 끝난 일은 '아니요'로 건너뛰어요. 예를 들어 "처음 들어온 질문인가? (질문 분석 전)"는 분석을 할지 말지 고르는 것이 아니라, 분석을 두 번 하지 않게 막는 확인이에요.
- **판단 주체 표시**: 패키지별 상세 흐름도의 각 단계 앞에 붙인 꼬리표예요.

| 꼬리표 | 뜻 |
|---|---|
| `[LLM]` | OpenAI 채팅 모델(`gpt-6-luna`)이 판단·작성해요. NeMo Guardrails 검사도 같은 모델을 써요 |
| `[DB]` | Oracle SQL 또는 Neo4j Cypher로 조회해요(읽기 전용). 쿼리 이름은 [데이터 조회 상세설계](데이터_조회_상세설계.md)와 같아요 |
| `[코드]` | Python 규칙·계산(정규식, BM25, RRF, 세율 판정, 답변 검사 등)이 판단해요 |
| `[임베딩]` | OpenAI 임베딩(`text-embedding-3-small`)으로 검색문을 벡터로 바꿔요. 판단은 하지 않아요 |

**범례** (모든 문서의 색상 의미는 같아요): 보라 Controller·Workflow·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·GraphRAG·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스 / 회색 외부 서비스·관측·도구. 실선은 호출·데이터 흐름, 점선은 조건부·선택·미구현, 마름모는 분기, 원통은 DB, 둥근 양끝은 시작·끝이에요.

```mermaid
flowchart LR
    L1["Controller·Workflow·화면"]:::ctrl ~~~ L2["Supervisor·Planner"]:::sup ~~~ L3["업무 Agent"]:::agent
    L4["검색 기술·GraphRAG·Repository"]:::search ~~~ L5["Guardrails·Verification"]:::guard
    L6[("데이터베이스")]:::db ~~~ L7["외부 서비스·관측·도구"]:::ext
    L1 ~~~ L4 ~~~ L6
    L2 ~~~ L5 ~~~ L7
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

## 1. 네 패키지 한눈에 비교

### 1.1 대표 실행 순서 비교

네 패키지가 질문 하나를 처리할 때 지나는 노드를 한 줄씩 놓았어요. 실선은 대표 순서, 점선은 검증 뒤 복구(실전판만)이에요. 검색이 필요 없는 질문은 `retrieval_agent`를, 관세율이 필요 없는 질문은 `data_agent`를, 관계를 묻지 않는 질문은 `graph_agent`를, HS 번호를 적었거나 규정 단계를 끈(`TRADE_RULE_NAVIGATION=0`) 질문은 `rule_agent`를 건너뛰어요([2절](#2-패키지별-langgraph-흐름도)의 패키지별 요약 흐름도 참고).

```mermaid
flowchart TB
    subgraph LA["simple · Oracle 기본판 (노드 9, Edge 14)"]
        direction LR
        a0(["시작"]) --> a1["planner"] --> a2["retrieval_agent"] --> a3["rule_agent"] --> a4["data_agent"] --> a5["answer_agent"] --> a6["code_check"] --> a9(["끝"])
    end
    subgraph LB["simple_graph · Neo4j 기본판 (노드 10, Edge 16)"]
        direction LR
        b0(["시작"]) --> b1["planner"] --> b2["retrieval_agent"] --> b3["graph_agent"] --> b7["rule_agent"] --> b4["data_agent"] --> b5["answer_agent"] --> b6["code_check"] --> b9(["끝"])
    end
    subgraph LC["simple_project · Oracle 실전판 (노드 11, Edge 17)"]
        direction LR
        c0(["시작"]) --> c7["input_guard"] --> c1["planner"] --> c2["retrieval_agent"] --> c3["rule_agent"] --> c4["data_agent"] --> c5["answer_agent"] --> c6["verification_agent"] --> c8["output_guard"] --> c9(["끝"])
        c6 -.->|"근거 부족: 한 번 다시 검색"| c1
        c6 -.->|"근거와 다름: 한 번 다시 쓰기"| c5
    end
    subgraph LD["simple_project_graph · Neo4j 실전판 (노드 12, Edge 19)"]
        direction LR
        d0(["시작"]) --> d7["input_guard"] --> d1["planner"] --> d2["retrieval_agent"] --> d3["graph_agent"] --> d10["rule_agent"] --> d4["data_agent"] --> d5["answer_agent"] --> d6["verification_agent"] --> d8["output_guard"] --> d9(["끝"])
        d6 -.->|"근거 부족: 한 번 다시 검색"| d1
        d6 -.->|"근거와 다름: 한 번 다시 쓰기"| d5
    end
    LA ~~~ LB ~~~ LC ~~~ LD
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class a0,a9,b0,b9,c0,c9,d0,d9 ctrl
    class a1,b1,c1,d1 sup
    class a2,a3,a4,a5,b2,b7,b4,b5,c2,c3,c4,c5,d2,d10,d4,d5 agent
    class b3,d3 search
    class a6,b6,c6,c7,c8,d6,d7,d8 guard
```

`graph_agent`는 업무 Agent이지만 그래프 패키지에만 있는 노드라 이 그림에서만 초록(GraphRAG)으로 칠했어요. `rule_agent`는 관세율표의 류 → 부·류의 주 → 호 순서로 후보를 좁혀 후보 트리를 만들거나 고른 번호를 검토하는 규정 단계이며, 네 패키지 모두에 있어요([1.4절](#14-상담-고리-후보-트리와-이어-묻기)). 실전판은 다시 검색할 때 앞의 규정 경로를 다시 쓰고 후보만 새로 만들어요.

### 1.2 공통 뼈대: Supervisor 허브

네 패키지 모두 아래 모양을 공유해요. 기본판은 `input_guard`·`output_guard`가 없어 `START → supervisor`, `supervisor → END`로 바로 이어져요.

```mermaid
flowchart LR
    S(["시작"]) --> IG["input_guard<br/>(실전판만)"]
    IG -->|"통과"| SU{"supervisor<br/>규칙(코드)으로 다음에 할 일 고르기"}
    IG -.->|"위험하거나 무역 질문이 아니면"| E(["끝"])
    SU -->|"아직 안 한 일"| AG["업무 노드<br/>planner · retrieval_agent · (graph_agent)<br/>rule_agent · data_agent · answer_agent<br/>code_check 또는 verification_agent"]
    AG -->|"일을 마치면 항상 돌아옴"| SU
    SU -->|"끝내기로 결정"| OG["output_guard<br/>(실전판만)"]
    OG --> E
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class S,E ctrl
    class SU sup
    class AG agent
    class IG,OG guard
```

### 1.3 차이 표

| 항목 | `simple` | `simple_graph` | `simple_project` | `simple_project_graph` |
|---|---|---|---|---|
| 실행 DB | Oracle | Neo4j | Oracle | Neo4j |
| 노드 수 (시작·끝 제외) | 7 | 8 | 9 | 10 |
| 규정 단계 `rule_agent` (류 → 주 → 호, 후보 트리, 근거 등급) | 있음(기본 켬, `TRADE_RULE_NAVIGATION=0`이면 끔). 근거 등급은 B·C·보류 | 같음 | 있음. 다시 검색할 때 규정 경로 재사용, 근거 등급 A는 검증이 "근거와 일치"이고 출력 검사를 통과할 때만 남음 | 같음 |
| 안전 검사 (Guardrails) | 없음 | 없음 | 질문 검사(`input_guard`)·최종 답변 검사(`output_guard`) + 답변 전 검색 자료 검사, 모두 NeMo | 같음 |
| 관계 탐색 `graph_agent` | 없음 | 미리 만든 Cypher 4개를 탐색 종류마다 따로 실행 | 없음 | 미리 만든 Cypher 4개를 묶음 조회 한 번(`select_graph_bundle`)으로 실행 |
| 검색 | 벡터 SQL 2번 + 키워드 검색(BM25)·순위 합치기(RRF)는 Python | 벡터 Cypher 2번 + 키워드 검색·순위 합치기는 Python | 키워드 후보만 Python, 벡터 검색·순위 합치기·결정 원문은 묶음 SQL 한 번(`select_search_bundle`) | 키워드 후보만 Python, 나머지는 묶음 Cypher 한 번(`select_search_bundle`) |
| 답변 검사 | `code_check`: 코드로만 검사 | 같음 | `verification_agent`: 코드 검사 + LLM 의미 검증 | 같음 |
| 검증 실패 뒤 다시 하기 | 없음(보류로 끝) | 없음 | 질문당 한 번(다시 검색 또는 다시 쓰기) | 같음 |
| 정해진 문장 답변 (정형 답변) | 없음 | 없음 | 관세율만 묻는 간단한 질문은 LLM 없이 코드가 문장 작성 | 같음 |
| 반복 한도 | 없음(각 노드는 결과가 없을 때만 한 번 실행) | 같음 | `supervisor` 배정 12번, LangGraph 단계 50번(`recursion_limit`) | 같음 |
| LLM 호출 위치 | 질문 분석, 규정 단계(류 고르기, 주·호 좁히기, 고른 번호 검토), HS 후보 선택, 답변, 이어서 답할 때 입력창 말 나누기 | 같음 | 기본판의 다섯 곳 + 다시 검색할 검색문 쓰기, 안전 검사 3곳(질문·검색 자료·최종 답변), 의미 검증(사용자가 답한 사실·규정 단계도 근거로 봄) | 같음 |
| 그래프 밖 화면용 조회 (결과 정리) | 수입 요건과 표시할 10자리 세번을 Oracle 에서 읽음 | 같은 내용을 Neo4j 에서 읽음 | Oracle | Neo4j |
| 규정 단계 안의 번호 조회 (2026-12-24) | 선정된 호 아래 소호, 선정된 소호 아래 세번을 Oracle 에서 읽음 | 같은 내용을 Neo4j 에서 읽음 | Oracle | Neo4j |
| 화면의 상담 (네 패키지 같은 화면) | 후보 트리에서 번호를 고르고, 고른 뒤 같은 입력창에서 이어 물어요 | 같음 | 같음 | 같음 |
| 최종 제안 | 코드 검사를 통과했을 때 | 같음 | 의미 검증과 출력 안전 검사를 통과했을 때 | 같음 |

### 1.4 상담 고리: 후보 트리와 이어 묻기

```mermaid
flowchart TD
    Q(["사용자 질문<br/>하단 입력창"]) --> G1["그래프 1차 실행<br/>분석 → 검색 → rule_agent"]
    G1 -->|"물품 하나"| T["화면: 후보 트리<br/>펼치기·고르기 · 갈림 조건"]
    G1 -->|"세트·결합·비교 · HS 번호를 적은 질문"| A(["답변까지 한 번에"])
    T -->|"'이 번호로 정리하기'"| G2["그래프 다시 실행<br/>앞 검색 결과 재사용 → 고른 번호 검토"]
    T -->|"원하는 번호가 없음:<br/>입력창에 사실을 씀"| G3["그래프 다시 실행<br/>트리를 새로 만듦"]
    G3 --> T
    G2 --> R["화면: 검토 결과 · 요약 카드<br/>상세 정보 · 공식 서식"]
    R -->|"입력창에 이어 묻기"| F["answer_agent<br/>검토 결과 안에서 답함"]
    F --> R
    R -->|"새 사실이 고른 번호와 안 맞음"| G3
    R -->|"다시 고르기"| T
    R --> N(["새 상담"])
    class Q,T,R,A,N ctrl
    class G1,G2,G3,F agent
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
```

이어서 답하기(사실 입력·다시 정리)는 한 상담에 5번까지예요(`RULE_MAX_FOLLOWUPS`). 그래프는 중간에 멈췄다 이어 가지 않고, 매번 처음 노드부터 다시 실행해요.

## 2. 패키지별 LangGraph 흐름도

패키지마다 요약 흐름도 문서(`<패키지>_LangGraph_요약흐름도.md`)와 상세 흐름도 문서(`<패키지>_LangGraph_상세흐름도.md`, 노드별 판단 주체 표 포함)를 따로 두었어요. 같은 폴더에 그 패키지의 데이터 조회 설계·상세설계와 실행 쿼리가 있어요.

| 패키지 | 구분 | 요약 | 상세 | 판단 주체 | 같은 폴더의 조회 문서 |
|---|---|---|---|---|---|
| [`simple`](simple/simple_LangGraph_요약흐름도.md) | Oracle 기본판 | [요약 흐름도](simple/simple_LangGraph_요약흐름도.md) | [상세 흐름도](simple/simple_LangGraph_상세흐름도.md) | [판단 주체 표](simple/simple_LangGraph_상세흐름도.md#2-노드별-판단-주체) | [설계](simple/simple_데이터_조회_설계.md) · [상세설계](simple/simple_데이터_조회_상세설계.md) |
| [`simple_graph`](simple_graph/simple_graph_LangGraph_요약흐름도.md) | Neo4j 기본판 | [요약 흐름도](simple_graph/simple_graph_LangGraph_요약흐름도.md) | [상세 흐름도](simple_graph/simple_graph_LangGraph_상세흐름도.md) | [판단 주체 표](simple_graph/simple_graph_LangGraph_상세흐름도.md#2-노드별-판단-주체) | [설계](simple_graph/simple_graph_데이터_조회_설계.md) · [상세설계](simple_graph/simple_graph_데이터_조회_상세설계.md) |
| [`simple_project`](simple_project/simple_project_LangGraph_요약흐름도.md) | Oracle 실전판 | [요약 흐름도](simple_project/simple_project_LangGraph_요약흐름도.md) | [상세 흐름도](simple_project/simple_project_LangGraph_상세흐름도.md) | [판단 주체 표](simple_project/simple_project_LangGraph_상세흐름도.md#2-노드별-판단-주체) | [설계](simple_project/simple_project_데이터_조회_설계.md) · [상세설계](simple_project/simple_project_데이터_조회_상세설계.md) |
| [`simple_project_graph`](simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) | Neo4j 실전판 | [요약 흐름도](simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) | [상세 흐름도](simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md) | [판단 주체 표](simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md#2-노드별-판단-주체) | [설계](simple_project_graph/simple_project_graph_데이터_조회_설계.md) · [상세설계](simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) |

## 3. 확인 방법과 기존 문서와의 차이

### 3.1 확인 방법 (2026-12-20 기록, 2026-12-26 재확인)

- **노드·Edge**: `main` `0a3c4e0`의 네 `TradeWorkflowService.build()`를 서비스 객체를 빈 대역(`unittest.mock.MagicMock`)으로 채워 컴파일하고 `get_graph()`로 노드·Edge를 뽑았어요. 질문을 실행하지 않으므로 API·Oracle·Neo4j에 접속하지 않아요. 결과는 아래와 같고, 1.1 그림의 노드 수·Edge 수와 같아요. 2026-12-21에 기본판 두 개는 `e900485`, 실전판 두 개는 `e5edc07`에서 같은 방법으로 다시 뽑았어요(패키지마다 `rule_agent` 노드 1개와 `rule_agent ⇄ supervisor` Edge 2개가 늘었어요).

| 패키지 | 노드 (START·END 포함) | Edge | 조건부 Edge |
|---|---|---|---|
| `simple` | 9 (2026-12-20 `0a3c4e0`은 8) | 14 (같은 날 12) | `supervisor →` 7개 |
| `simple_graph` | 10 (같은 날 9) | 16 (같은 날 14) | `supervisor →` 8개 |
| `simple_project` | 11 (같은 날 10) | 17 (같은 날 15) | `input_guard →` 2개, `supervisor →` 7개 |
| `simple_project_graph` | 12 (같은 날 11) | 19 (같은 날 17) | `input_guard →` 2개, `supervisor →` 8개 |

- **2026-12-26 재확인**: `707b3de6`에서 DB·API 접속 없이 네 그래프를 다시 컴파일해 노드·Edge 수가 위 표의 현재 값과 같은 것을 확인했어요.
- **분기 조건과 노드 안의 단계**: 각 패키지의 `trade_supervisor_service.decide`·`after_verification`, `trade_workflow_service`의 노드 함수, `trade_planner_service`, `trade_search_service`, `trade_graph_search_service`, `trade_verification_service`, `trade_guard_service`를 읽어 그렸어요.
- **문법**: 이 문서와 패키지별 흐름도 문서의 Mermaid 블록을 `mermaid` 파서로 모두 검사했어요.

### 3.2 기존 문서와의 관계·차이

- [Multi-Agent 설계 2절](Multi-Agent_설계.md#2-workflow-그래프-tradeworkflowservicebuild)의 실전판 추출 그래프(노드 12·11, Edge 19·17)는 2026-12-26에 다시 뽑은 것으로 지금 소스와 같아요.
- 기본판(`simple`, `simple_graph`)의 LangGraph 그림은 기존 문서에 없었어요(Multi-Agent 설계 6절 표로만 설명). [`simple`](simple/simple_LangGraph_요약흐름도.md)·[`simple_graph`](simple_graph/simple_graph_LangGraph_요약흐름도.md) 흐름도 문서가 처음이에요.
- [Multi-Agent 설계 4.1절](Multi-Agent_설계.md#41-검증-판정-뒤의-종료와-복구-after_verification) 그림에는 정형 답변 실패 때 모델 답변으로 바꾸는 분기(`template_fallback`)가 빠져 있어요. 내용은 같은 문서 8절에 글로 있고, 소스(`after_verification`)에도 있어요. [`simple_project` 상세 흐름도](simple_project/simple_project_LangGraph_상세흐름도.md)에는 넣었어요.
- [데이터 조회 상세설계](데이터_조회_상세설계.md)의 그림은 쿼리 호출 구조와 조회 흐름이고, LangGraph 흐름도 문서는 노드 흐름이에요. 노드 안 `[DB]` 단계의 쿼리 이름은 그 문서와 같아요.

## 4. 관련 문서

[README](../README.md) · [Multi-Agent 설계](Multi-Agent_설계.md)(State, `decide` 규칙 그림, 복구 정책, 대표 질문 예시) · [Guardrails 설계](Guardrails_Verification_설계.md)(검사 기준과 판정 종류) · [데이터 조회 상세설계](데이터_조회_상세설계.md)(패키지별 SQL·Cypher) · [시스템 아키텍처](시스템_아키텍처.md)
