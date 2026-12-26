# `simple_project_graph` LangGraph 요약 흐름도 (Neo4j 실전판)

> **최종 갱신 2026-12-26 (`707b3de6`).** 본문과 그림을 현재 소스에 맞췄어요. 갈림 질문 방식의 옛 설명은 접어 둔 '이전 설계'에만 있어요.

`simple_project_graph` 패키지에서 질문 한 건이 지나는 LangGraph 노드를 **대표 실행 순서대로 한 화면에** 그린 요약 흐름도예요. 노드마다 하는 일, 판단 주체(LLM·DB·코드), Supervisor 조건 분기·종료·복구는 [simple_project_graph LangGraph 상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md)에 있어요. 기준은 `707b3de6`(2026-12-26) 소스예요.

문서 목차: [상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_project_graph_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_project_graph_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_project_graph/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_project_graph/service/trade_supervisor_service.py) · [`trade_graph_search_service.py`](../../../simple_project_graph/service/trade_graph_search_service.py)

**읽는 법.** 실제 그래프는 모든 노드가 `supervisor`로 돌아오고 `supervisor`가 규칙 함수 `decide`로 다음 노드를 고르는 별(허브) 구조예요. 아래 화살표 하나는 "노드 → `supervisor` → 다음 노드"를 줄인 것이고, 실선은 대표 순서, 점선은 건너뛰기·종료·복구예요. 색상은 프로젝트 공통 범례([README](../../README.md#핵심-구성도))를 따라요.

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

노드: `input_guard` → `planner` → `retrieval_agent` → `graph_agent` → `rule_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard` (모두 `supervisor` 를 거쳐요). 그림은 질문에 따라 지나는 길을 모은 것이에요.

```mermaid
flowchart TD
    IG["input_guard<br/>질문 안전 검사"] --> PL
    PL["planner<br/>질문 분석·계획"]
    RA["retrieval_agent<br/>사례·규정 검색"]
    GA["graph_agent<br/>관계 탐색"]
    RU["rule_agent<br/>후보 트리 구성 · 고른 번호 검토"]
    DA["data_agent<br/>관세율 조회"]
    AN["answer_agent<br/>답변 · 이어 묻기"]
    CK["verification_agent<br/>답변 검사"]
    E(["supervisor 종료 결정"])
    PL --> RA --> GA --> RU
    RU -->|"트리에서 고를 차례"| E
    RU -->|"관세율을 물음"| DA
    RU -->|"트리를 안 쓰는 물품"| AN
    DA -->|"트리를 안 쓰는 물품"| AN --> CK --> E
    DA -->|"고른 번호 검토 끝"| E
    RU -->|"고른 번호 검토 끝"| E
    RU -->|"검토 뒤 이어 물음"| AN
    AN -.->|"이어 묻기 답은 검증 노드 없이"| E
    E --> OG["output_guard<br/>최종 답변·트리 문구 검사"]
    CK -.->|"한 번만 복구"| PL
    class IG,CK,OG guard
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
| 세트·결합·비교 물품 | planner → 검색 → rule_agent → data_agent → answer_agent → verification_agent | 답변 또는 보류 |
| HS 번호를 적은 관세율 질문 | planner → (검색) → data_agent → answer_agent → 검사 | 답변 |

## 2. 이전 설계

<details>
<summary>갈림 질문 방식의 요약 흐름도 (2026-12-21~24)</summary>

> **현행이 아니에요.** 갈림 질문에 답하던 2026-12-21~24 설계의 기록이에요. 후보 트리 방식이 들어오기 전 화면과 흐름을 설명해요.

### (이전) 이전 요약 흐름도

#### (이전) 대화 고리: 이어서 답하기

한 상담은 **고리를 돌아요.** 질문 한 번에 그래프가 끝까지 돌고(①), 답변 화면이 갈림 질문을 보여 주고(②), 사용자가 답하면(③), 그 답을 사실로 원래 질문에 붙여(④) **같은 질문으로 그래프를 처음부터 다시 돌려요.** 굵은 주황 화살표가 그 고리이고, 한 상담에 이어서 답하기는 5번까지예요. 5번을 채우면 사전심사 권고와 새 상담으로 빠져나가요. 그래프는 멈췄다가 이어 가지 않아요. 그래프 안의 검증 실패 뒤 다시 하기(한 번)는 이 고리와 따로이며 1.2에 있어요.

```mermaid
flowchart LR
    Q(["사용자 질문"]) ==> G
    G["① 그래프 한 번 실행 (진행 칸에 단계 이름·결과)<br/>input_guard → planner → 사례·규정 검색 → (관계 탐색)<br/>→ rule_agent 규정 단계 → data_agent → 답변<br/>→ 검증 → 출력 검사<br/>(안의 순서는 1.2)"]
    G ==> SC["② 결과 정리(그래프 밖) → 답변 화면 · 새로<br/>수입 요건·표시할 세번 조회 (Neo4j)<br/>핵심 결론 · 후보 표(근거 줄 [관세청 품목분류 고시]·[관세율표])<br/>단계 이름과 현재 자릿수 · 물품 사실 질문<br/>검증까지 통과하면 ✓ 최종 제안, 아니면 보류 이유"]
    SC ==> LIM{"이 상담에서<br/>이어서 답하기<br/>5번 했나?"}
    LIM ==>|"아니요"| UA["③ 사용자 답 · 새로<br/>입력창에 쓴 말 · 사실 빼기<br/>(번호를 고르는 질문은 없음)"]
    UA ==> SP["④ 말 나누기·사실 붙이기 · 새로<br/>입력창 말 → 사실·물은 것·모르는 것<br/>원래 질문 + [사용자가 답한 사실] + [이번 차례]<br/>앞 답과 어긋나면 이번 답을 따르고 알림"]
    SP ==>|"↻ 같은 질문으로 처음부터 다시 실행 (최대 5번)"| G
    LIM -->|"예"| X1(["출구: 사전심사 권고<br/>새 상담 시작"])
    SC -.->|"더 답할 것 없음 · 새 상담"| X2(["출구: 상담 끝"])
    G -.->|"위험한 질문 · 무역 질문 아님 · 보류·차단"| X3(["답변 보류·차단<br/>근거 등급 배지는 보류"])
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

위 ① 상자 안이에요. 실선은 대표 순서, 점선은 건너뛰기·검증 뒤 다시 하기·종료예요. 주황 테두리 `rule_agent`가 새로 생긴 노드예요.

```mermaid
flowchart LR
    IG["input_guard<br/>질문 안전 검사"]
    PL["planner<br/>질문 분석·계획"]
    RA["retrieval_agent<br/>사례·규정 검색 (묶음 조회)"]
    RU["rule_agent · 새로<br/>규정 단계: 류 → 주 → 호<br/>HS 후보 · 근거 등급 · 갈림 질문"]
    DA["data_agent<br/>후보는 그대로 · 관세율 조회"]
    AN["answer_agent<br/>답변 쓰기"]
    VE["verification_agent<br/>답변 검증"]
    OG["output_guard<br/>최종 답변 안전 검사<br/>근거 등급 확정"]
    IG --> PL
    PL -->|"사례 검색이 필요하면"| RA
    RA -->|"HS 번호 없이 분류·관세를 물으면"| RU
    RA -->|"관계를 물었으면"| GA["graph_agent<br/>결정 사이 관계 탐색 (묶음 조회)"]
    GA -->|"HS 번호 없이 분류·관세를 물으면"| RU
    GA -.->|"번호를 적었거나 규정 단계를 끄면"| DA
    RU --> DA
    RA -.->|"번호를 적었거나 규정 단계를 끄면"| DA
    PL -.->|"관세율만 물으면 검색 생략"| DA
    DA --> AN --> VE
    VE -->|"통과하면"| OG
    VE -.->|"근거 부족: 한 번 다시 검색<br/>(규정 경로는 다시 씀)"| PL
    VE -.->|"근거와 다름: 한 번 다시 쓰기"| AN
    IG -.->|"위험하거나 무역 질문이 아니면 끝"| OG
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
    class IG,VE,OG guard
    class RU newagent
    class GA search
```

### (이전) 이번에 더한 것 (규정 단계와 이어서 답하기)

- **`rule_agent` (규정 단계).** HS 번호를 모르는 분류·관세 질문이면 사례 검색(관계를 물었으면 관계 탐색) 뒤에 한 번 돌아요. 관세율표의 류 이름에서 후보 류를 고르고, 부·류의 주로 빠지는 류를 거르고, 남은 류의 호 이름에서 호를 고른 뒤, 호끼리 갈리는 점을 예/아니요 사실 질문(갈림 질문)으로 만들어요. 고른 호 아래 6자리와 사례 결정 번호 안에서 HS 후보를 고르고 근거 등급을 붙여요. 이 패키지에서는 `rule_agent`가 후보까지 만들고 `data_agent`는 그 후보를 그대로 써요(관세율을 물었으면 조회만 해요). 환경변수 `TRADE_RULE_NAVIGATION=0`이면 끄고 예전 경로와 같아요. 화면과 시험 방법은 [선택식 분류 PC 테스트 10절](../../04_실행가이드/선택식_분류_PC_테스트.md#10-실전판-simple_project--simple_project_graph)에 있어요.
- **근거 등급과 검증.** 이 패키지는 후보가 지목한 결정 연번과 검증 Agent가 있어 A(유효한 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건))까지 붙을 수 있어요. 다만 A는 `verification_agent`가 "근거와 일치"로 판정해야 남고, 그렇지 않으면 B로 내려요. 보류·차단으로 끝나면 답변 전체 근거 등급(배지)은 보류예요. 검증 모델은 질문 끝의 사용자가 답한 사실과 규정 단계 경로를 근거로 봐요.
- **다시 검색할 때.** 근거 부족으로 한 번 다시 검색하면 후보·근거가 지워지므로 Supervisor가 `rule_agent`를 다시 불러요. 이때는 앞의 규정 경로를 그대로 쓰고 후보와 주 근거만 새로 만들어요(규정 단계 모델을 다시 부르지 않아요).
- **이어서 답하기.** 사용자가 갈림 질문에 답하거나 입력창에 사실을 쓰면 그래프를 처음부터 다시 돌려요(멈췄다 이어 가는 방식이 아님). 답은 원래 질문 뒤에 `[사용자가 답한 사실]`로, 이번에 새로 말한 것은 `[이번 차례]`로 붙어요. 입력창에 쓴 말은 그래프에 들어가기 전에 사실·질문·모름으로 나눠요(입력이 있을 때만 모델 1번). 화면은 말풍선 대화형이고, 사이드바에 확인된 사실(최근 10개)과 빼기·새 상담이 있으며, 한 상담에서 이어서 답하기는 5번까지예요.

#### (이전) 2026-12-22 화면 구성 변경과 LangGraph

화면을 다시 구성하면서 바뀐 로직을 하나씩 확인했어요. **LangGraph의 노드·간선·끝내는 조건은 바뀌지 않았어요.** 새 로직은 모두 이미 있는 노드 안이나 그래프 밖(Workflow 앞, Controller 결과 정리, 화면)에 들어갔어요.

| 바뀐 것 | 들어간 곳 | 그래프를 바꾸지 않은 이유 |
|---|---|---|
| 앞 답과 다른 말이면 이번 말을 따르고 알림 | 그래프 밖, 입력창의 말을 나누는 곳 (`with_said`) | 다음 실행에 넘길 사실 묶음을 고치는 일이라 그래프에 들어가기 전에 끝나요 |
| 호 안의 6자리를 묻고 고른 6자리를 후보에 반영 | 질문은 화면, 반영은 `rule_agent` 안 (`pick_sixes`) | 답하면 지금처럼 그래프를 처음부터 다시 돌려요(이어서 답하기와 같은 고리) |
| 10자리 질문과 마무리 카드 | 화면만 (모델·DB 다시 안 부름) | 이미 받은 10자리 목록에서 고르기만 해요 |
| 수입 요건·10자리 세번·호 아래 6자리 조회 | 그래프 밖, Controller 결과 정리 (`build_result`) | 답변을 쓰는 데 쓰지 않는 화면용 조회라 실패해도 답변을 막지 않게 뺐어요 |
| 진행 칸의 단계 이름과 단계별 결과 | Workflow 실행 고리 (`graph.stream` 의 노드별 갱신 → `step_result`) | 노드가 끝날 때 State 를 읽어 한 줄을 만들 뿐 다음 노드를 고르지 않아요 |
| 검증이 막히면 ✓ 마무리 카드 대신 주의 칸 | 화면만 (근거 등급 `보류` 를 읽음) | 끝내는 조건은 그대로이고, 화면이 결과를 어떻게 보이는지만 바뀌었어요 |

#### (이전) 2026-12-24 분류 단계·상태 구조와 LangGraph

위 2026-12-22 내용 가운데 번호를 직접 고르는 질문(류·호·6자리·10자리)과 화면이 완료를 판단하던 부분은 없어졌어요. **LangGraph의 노드·간선·끝내는 조건은 바뀌지 않았어요.**

| 바뀐 것 | 들어간 곳 |
|---|---|
| 류 → 주 → 호 → 소호 → 세번을 구성품마다 상태로 관리 | `rule_agent` 안 (`ClassificationStageService`) |
| 호 아래 소호, 소호 아래 세번 조회 | `rule_agent` 안. 전에는 그래프가 끝난 뒤 화면용으로 읽었어요 |
| 남은 물품 사실만 질문, 보류 이유 기록 | 같은 Service |
| 최종 제안 | `output_guard` 안. 검증이 통과하고 출력 안전 검사도 통과한 때만 (`finish_case`) |
| 화면 | 상태를 읽어 보여 주기만 해요 |

단계 기준과 상태 전이는 [품목분류 단계·상태 설계](../품목분류_단계_상태_설계.md)에 있어요.

</details>

---

다음 문서: [simple_project_graph LangGraph 상세 흐름도](simple_project_graph_LangGraph_상세흐름도.md) · [LangGraph 흐름도 종합(네 패키지 비교)](../LangGraph_흐름도.md)
