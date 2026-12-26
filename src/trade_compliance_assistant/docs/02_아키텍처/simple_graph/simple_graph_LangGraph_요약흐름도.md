# `simple_graph` LangGraph 요약 흐름도 (Neo4j 기본판)

> **최종 갱신 2026-12-26 (`707b3de6`).** 본문과 그림을 현재 소스에 맞췄어요. 갈림 질문 방식의 옛 설명은 접어 둔 '이전 설계'에만 있어요.

`simple_graph` 패키지에서 질문 한 건이 지나는 LangGraph 노드를 **대표 실행 순서대로 한 화면에** 그린 요약 흐름도예요. 노드마다 하는 일, 판단 주체(LLM·DB·코드), Supervisor 조건 분기·종료·복구는 [simple_graph LangGraph 상세 흐름도](simple_graph_LangGraph_상세흐름도.md)에 있어요. 기준은 `707b3de6`(2026-12-26) 소스예요.

문서 목차: [상세 흐름도](simple_graph_LangGraph_상세흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_graph_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_graph_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_graph/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_graph/service/trade_supervisor_service.py) · [`trade_graph_search_service.py`](../../../simple_graph/service/trade_graph_search_service.py)

**읽는 법.** 실제 그래프는 모든 노드가 `supervisor`로 돌아오고 `supervisor`가 규칙 함수 `decide`로 다음 노드를 고르는 별(허브) 구조예요. 아래 화살표 하나는 "노드 → `supervisor` → 다음 노드"를 줄인 것이고, 실선은 대표 순서, 점선은 건너뛰기·종료예요. 색상은 프로젝트 공통 범례([README](../../README.md#핵심-구성도))를 따라요.

## 1. 요약 흐름도

### 1.1 상담 고리: 후보 트리와 이어 묻기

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

### 1.2 그래프 한 번 실행 안의 순서

노드: `planner` → `retrieval_agent` → `graph_agent` → `rule_agent` → `data_agent` → `answer_agent` → `code_check` (모두 `supervisor` 를 거쳐요). 그림은 질문에 따라 지나는 길을 모은 것이에요.

```mermaid
flowchart TD
    PL["planner<br/>질문 분석·계획"]
    RA["retrieval_agent<br/>사례·규정 검색"]
    GA["graph_agent<br/>관계 탐색"]
    RU["rule_agent<br/>후보 트리 구성 · 고른 번호 검토"]
    DA["data_agent<br/>관세율 조회"]
    AN["answer_agent<br/>답변 · 이어 묻기"]
    CK["code_check<br/>답변 검사"]
    E(["끝"])
    PL --> RA --> GA --> RU
    RU -->|"트리에서 고를 차례"| E
    RU -->|"관세율을 물음"| DA
    RU -->|"트리를 안 쓰는 물품"| AN
    DA -->|"트리를 안 쓰는 물품"| AN --> CK --> E
    DA -->|"고른 번호 검토 끝"| E
    RU -->|"고른 번호 검토 끝"| E
    RU -->|"검토 뒤 이어 물음"| AN
    AN -.->|"이어 묻기 답은 검증 노드 없이"| E
    class CK guard
    class PL sup
    class RA,RU,DA,AN,GA agent
    class E ctrl
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
```

### 1.3 상황별 경로

| 상황 | 지나는 업무 노드 | 끝 |
|---|---|---|
| 물품 하나, 첫 질문 | planner → 검색 → 관계 탐색 → rule_agent | 후보 트리 표시 |
| 번호를 골라 보냄 | planner → (재사용) → rule_agent → (관세율을 물었으면) data_agent | 검토 결과 |
| 검토 뒤 이어 묻기 | 위와 같고 answer_agent | 답변 |
| 세트·결합·비교 물품 | planner → 검색 → rule_agent → data_agent → answer_agent → code_check | 답변 또는 보류 |
| HS 번호를 적은 관세율 질문 | planner → (검색) → data_agent → answer_agent → 검사 | 답변 |

## 2. 이전 설계

<details>
<summary>갈림 질문 방식의 요약 흐름도 (2026-12-21~24)</summary>

> **현행이 아니에요.** 갈림 질문에 답하던 2026-12-21~24 설계의 기록이에요. 후보 트리 방식이 들어오기 전 화면과 흐름을 설명해요.

### (이전) 이전 요약 흐름도

#### (이전) 대화 고리: 이어서 답하기

한 상담은 **고리를 돌아요.** 질문 한 번에 그래프가 끝까지 돌고(①), 답변 화면이 갈림 질문을 보여 주고(②), 사용자가 답하면(③), 그 답을 사실로 원래 질문에 붙여(④) **같은 질문으로 그래프를 처음부터 다시 돌려요.** 굵은 주황 화살표가 그 고리이고, 한 상담에 이어서 답하기는 5번까지예요. 5번을 채우면 사전심사 권고와 새 상담으로 빠져나가요. 그래프는 멈췄다가 이어 가지 않아요.

```mermaid
flowchart LR
    Q(["사용자 질문"]) ==> G
    G["① 그래프 한 번 실행<br/>planner → 사례·규정 검색 → (관계 탐색)<br/>→ rule_agent 규정 단계 → (관세율) → 답변 → 검사<br/>(안의 순서는 1.2)"]
    G ==> SC["② 답변 화면 · 새로<br/>핵심 결론 · 확인할 자료 · 후보 표<br/>근거 등급 배지(고시 일치·고시 유사·관세율표 기준·확인 필요)<br/>사전심사 안내 · 갈림 질문"]
    SC ==> LIM{"이 상담에서<br/>이어서 답하기<br/>5번 했나?"}
    LIM ==>|"아니요"| UA["③ 사용자 답 · 새로<br/>물품 사실 질문의 보기·직접 입력·잘 모르겠음<br/>자유 칸·입력창 · 사실 빼기"]
    UA ==> SP["④ 말 나누기·사실 붙이기 · 새로<br/>입력창 말 → 사실·물은 것·모르는 것<br/>원래 질문 + [사용자가 답한 사실] + [이번 차례]<br/>앞 답과 다른 류를 고르면 이번 답을 따르고 알림<br/>류를 가른 답의 반대쪽 류는 다시 묻지 않음"]
    SP ==>|"↻ 같은 질문으로 처음부터 다시 실행 (최대 5번)"| G
    LIM -->|"예"| X1(["출구: 사전심사 권고<br/>새 상담 시작"])
    SC -.->|"더 답할 것 없음 · 새 상담"| X2(["출구: 상담 끝"])
    G -.->|"무역 질문 아님 · 검사 실패"| X3(["답변 보류"])
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef newagent fill:#d2e6ff,stroke:#e8590c,stroke-width:3px,color:#0e2a47
    classDef newctrl fill:#e8dcff,stroke:#e8590c,stroke-width:3px,color:#231a3d
    classDef newsup fill:#fff1b8,stroke:#e8590c,stroke-width:3px,color:#3a2e00
    class Q,X1,X2,X3 ctrl
    class G agent
    class SC,UA,SP newctrl
    class LIM newsup
    linkStyle 1,2,3,4,5 stroke:#e8590c,stroke-width:4px
```

#### (이전) 그래프 한 번 실행 안의 순서

위 ① 상자 안이에요. 실선은 대표 순서, 점선은 건너뛰기예요. 주황 테두리 `rule_agent`가 새로 생긴 노드예요.

```mermaid
flowchart LR
    PL["planner<br/>질문 분석·계획"]
    RA["retrieval_agent<br/>사례·규정 검색"]
    GA["graph_agent<br/>결정 사이 관계 탐색"]
    RU["rule_agent · 새로<br/>규정 단계: 류 → 주 → 호<br/>HS 후보 · 근거 등급 · 갈림 질문"]
    DA["data_agent<br/>관세율 조회"]
    AN["answer_agent<br/>답변 쓰기"]
    CC["code_check<br/>인용·세율·HS 번호 검사"]
    PL -->|"사례 검색이 필요하면"| RA
    RA -->|"관계를 물으면"| GA
    GA --> RU
    GA -.->|"번호를 적었거나 규정 단계를 끄면"| DA
    RA -->|"HS 번호 없이 분류·관세를 물으면"| RU
    RU -->|"관세율도 물으면"| DA
    RU -.->|"관세율을 안 물으면"| AN
    RA -.->|"번호를 적었거나 규정 단계를 끄면"| DA
    PL -.->|"관세율만 물으면 검색 생략"| DA
    DA --> AN --> CC
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef newagent fill:#d2e6ff,stroke:#e8590c,stroke-width:3px,color:#0e2a47
    classDef newctrl fill:#e8dcff,stroke:#e8590c,stroke-width:3px,color:#231a3d
    classDef newsup fill:#fff1b8,stroke:#e8590c,stroke-width:3px,color:#3a2e00
    class PL sup
    class RA,DA,AN agent
    class GA search
    class CC guard
    class RU newagent
```

### (이전) 이번에 더한 것 (규정 단계와 이어서 답하기)

- **`rule_agent` (규정 단계).** HS 번호를 모르는 분류·관세 질문이면 사례 검색과 관계 탐색 뒤에 한 번 돌아요. 관세율표의 류 이름에서 후보 류를 고르고, 부·류의 주로 빠지는 류를 거르고, 남은 류의 호 이름에서 호를 고른 뒤, 호끼리 갈리는 점을 예/아니요 사실 질문(갈림 질문)으로 만들어요. 고른 호 아래 6자리와 사례 결정 번호(관계 탐색으로 새로 찾은 결정 포함)에서 HS 후보를 고르고 근거 등급(사례 번호 B, 규정·품명으로만 고른 번호 C, 사실 부족 보류)을 붙여요. 그래서 `data_agent`는 후보를 다시 고르지 않고 관세율만 조회해요. 끄려면 환경변수 `TRADE_RULE_NAVIGATION=0`이며, 끄면 예전 기준 경로와 같아요.
- **이어서 답하기.** 사용자가 갈림 질문에 답하거나 입력창에 사실을 쓰면 그래프를 처음부터 다시 돌려요(멈췄다 이어 가는 방식이 아님). 답은 원래 질문 뒤에 `[사용자가 답한 사실]`로, 이번에 새로 말한 것은 `[이번 차례]`로 붙어요. 입력창에 쓴 말은 그래프에 들어가기 전에 사실·질문·모름으로 나눠요(입력이 있을 때만 모델 1번). 자세한 단계는 [상세 흐름도](simple_graph_LangGraph_상세흐름도.md), 화면과 시험 방법은 [선택식 분류 PC 테스트](../../04_실행가이드/선택식_분류_PC_테스트.md)에 있어요.

#### (이전) 2026-12-22 규정 단계 고침과 LangGraph

류를 가른 답의 반대쪽 류를 기억해 다시 묻지 않는 규칙은 `rule_agent` 안에, 앞 답과 다른 답을 처리하는 규칙은 그래프에 들어가기 전 답을 잇는 곳(`merged_choices`)에 들어갔어요. **LangGraph의 노드·간선·끝내는 조건은 바뀌지 않았어요.** 같은 날 화면은 `simple_project` 와 같은 화면으로 바뀌었어요(진행 칸, 6자리 질문, 10자리 질문·마무리 카드). 6자리 질문에서 고른 번호는 `rule_agent` 안(`pick_sixes`)에서 후보에 반영하고, 수입 요건·10자리 세번·호 아래 6자리는 그래프가 끝난 뒤 Controller 가 Neo4j 에서 읽어요(`screen_lookups`). 이것도 노드·간선은 바꾸지 않아요. 소개 카드·발표용 모범답변·나라별 관세율 비교 표는 화면에서 빠졌어요.

#### (이전) 2026-12-24 분류 단계·상태 구조와 LangGraph

위 2026-12-22 내용 가운데 번호를 직접 고르는 질문(류·호·6자리·10자리)과 화면이 완료를 판단하던 부분은 없어졌어요. **LangGraph의 노드·간선·끝내는 조건은 바뀌지 않았어요.**

| 바뀐 것 | 들어간 곳 |
|---|---|
| 류 → 주 → 호 → 소호 → 세번을 구성품마다 상태로 관리 | `rule_agent` 안 (`ClassificationStageService`) |
| 호 아래 소호, 소호 아래 세번 조회 | `rule_agent` 안. 전에는 그래프가 끝난 뒤 화면용으로 읽었어요 |
| 남은 물품 사실만 질문, 보류 이유 기록 | 같은 Service |
| 최종 제안 | 그래프가 끝난 직후 `run`. 코드 검사를 통과해 답변이 나간 때만 (`finish_case`) |
| 화면 | 상태를 읽어 보여 주기만 해요 |

단계 기준과 상태 전이는 [품목분류 단계·상태 설계](../품목분류_단계_상태_설계.md)에 있어요.

</details>

---

다음 문서: [simple_graph LangGraph 상세 흐름도](simple_graph_LangGraph_상세흐름도.md) · [LangGraph 흐름도 종합(네 패키지 비교)](../LangGraph_흐름도.md)
