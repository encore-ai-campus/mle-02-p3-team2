# `simple_project` LangGraph 상세 흐름도 (Oracle 실전판)

> **최종 갱신 2026-12-26 (`3a8215ab`).** 본문과 그림을 현재 소스에 맞췄어요. 갈림 질문 방식의 옛 설명은 접어 둔 '이전 설계'에만 있어요.

`simple_project` 패키지의 LangGraph 노드마다 **하는 일, 판단 주체, Supervisor 조건 분기와 종료·복구**를 그린 상세 흐름도예요. 대표 실행 순서만 보려면 [simple_project LangGraph 요약 흐름도](simple_project_LangGraph_요약흐름도.md)를 봐요. 기준은 `3a8215ab`(2026-12-26) 소스예요.

문서 목차: [요약 흐름도](simple_project_LangGraph_요약흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_project_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_project_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_project/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_project/service/trade_supervisor_service.py) · [Multi-Agent 설계 4절](../Multi-Agent_설계.md#4-supervisor의-배정-규칙-decide)

## 목차

- [1. 상세 흐름도](#1-상세-흐름도)
- [2. 노드별 판단 주체](#2-노드별-판단-주체)
- [3. 관련 문서](#3-관련-문서)

**읽는 법.**

- 실제 LangGraph는 노드 하나가 끝날 때마다 `supervisor`로 돌아오고, `supervisor`가 규칙(코드, `decide`)으로 다음 노드를 고르는 구조예요. 그래서 그림의 마름모는 "아직 안 한 일이 있나?"를 순서대로 묻는 확인 질문이에요. 이미 끝난 일은 '아니요'로 건너뛰고 다음 확인으로 가요.
- 예를 들어 "처음 들어온 질문인가? (질문 분석 전)"는 질문 분석을 할지 말지 고르는 것이 아니에요. 질문 분석은 질문마다 한 번 꼭 해요. 이 확인은 분석이 끝난 뒤 `supervisor`가 다시 불렸을 때 분석을 또 하지 않게 하는 것이에요.
- 단계 앞 꼬리표는 누가 판단하는지예요: **[LLM]** 채팅 모델(`gpt-6-luna`, 안전 검사 NeMo Guardrails 포함), **[DB]** 읽기 전용 SQL·Cypher 조회, **[코드]** Python 규칙·계산, **[임베딩]** 검색문을 벡터로 바꾸기(판단 없음).
- 끝나는 상태: **답변 완료**(`ANSWERED`), **답변 보류**(`WITHHELD`, 근거 부족·업무 범위 밖·검사 실패 등), **차단**(`BLOCKED`, 위험한 요청·자료·답변), **근거만 반환**(`SEARCH_ONLY`).
- 규정 단계(`rule_agent`)는 환경변수 `TRADE_RULE_NAVIGATION`이 `0`이 아니면 켜져 있어요(기본 켬). 끄면 `rule_agent`를 건너뛰고 예전 경로와 같아요.
- 화면에서 번호를 고르거나 입력창에 사실·질문을 쓰면 **그래프를 처음부터 다시 돌려요.** 멈췄다가 이어 가지 않아요. 앞 차례의 검색 결과는 같은 물품이면 다시 써요.
- 색상은 프로젝트 공통 범례([README](../../README.md#핵심-구성도))를 따라요.

## 1. 상세 흐름도

### 1.1 상담 고리

[요약 흐름도 1.1절](simple_project_LangGraph_요약흐름도.md#11-상담-고리-후보-트리와-이어-묻기)에 있어요. 아래는 그 안의 '그래프 한 번 실행'이에요.

### 1.2 그래프 한 번 실행

```mermaid
flowchart TD
    S(["시작"])
    S --> IG["input_guard<br/>[LLM] 질문 검사 · planner 를 미리 시작"]
    IG -->|"차단"| OG
    IG -->|"통과"| D0
    D0{"질문 분석 전?"}
    D0 -->|"예"| PL["planner<br/>[LLM] 분석 · [DB] 사용 제한 · [코드] 계획"]
    PL --> D1
    D0 -->|"아니요"| D1
    D1{"불분명·절차 질문·<br/>업무 범위 밖?"}
    D1 -->|"예: 되묻기·안내·보류"| OG
    D1 -->|"아니요"| D2
    D2{"후보 트리의<br/>답을 기다리나?"}
    D2 -->|"예: 트리를 보여 주고 끝"| OG
    D2 -->|"아니요"| D3
    D3{"검색이 남았나?"}
    D3 -->|"예"| RA["retrieval_agent<br/>[임베딩]·[DB]·[코드] 사례·규정 검색<br/>같은 물품이면 앞 결과 재사용"]
    D3 -->|"아니요"| D5
    D5{"규정 단계가 남았나?"}
    D5 -->|"예"| RU["rule_agent<br/>[LLM]·[DB] 후보 트리 또는 단계 판단"]
    D5 -->|"아니요"| D6
    D6{"관세율이 남았나?"}
    D6 -->|"예"| DA["data_agent<br/>[DB] 관세율 · [코드] 세율 판정"]
    D6 -->|"아니요"| D7
    D7{"검색 전용 요청?"}
    D7 -->|"예: 근거만"| OG
    D7 -->|"아니요"| D8
    D8{"고른 번호의<br/>검토 결과가 있나?"}
    D8 -->|"예"| D9{"이어 물은 것이 있고<br/>아직 안 답했나?"}
    D9 -->|"예"| FU["answer_agent<br/>[LLM] 검토 결과·수입 요건 안에서 답함"]
    D9 -->|"아니요: 정해진 형식으로 표시"| OG
    D8 -->|"아니요"| D10
    D10{"근거가 있나?"}
    D10 -->|"예"| D11{"답변이 있나?"}
    D11 -->|"아니요"| AN["answer_agent<br/>[LLM] 근거로 답변"]
    D11 -->|"예"| CK["verification_agent<br/>[코드]·[LLM] 검증"]
    D10 -->|"아니요: 한 번 다시 검색, 그래도 없으면 보류"| PL
    CK -->|"통과 또는 보류"| OG
    CK -.->|"근거 부족: 다시 검색"| PL
    CK -.->|"근거와 다름: 다시 쓰기"| AN
    OG["output_guard<br/>[LLM] 최종 답변·트리 문구 검사"] --> E(["끝"])
    class D0,D1,D2,D3,D5,D6,D7,D8,D9,D10,D11,PL sup
    class RA,RU,DA,AN,FU agent
    class S,E ctrl
    class CK,IG,OG guard
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
```

마름모는 `supervisor` 가 위에서부터 확인하는 순서예요. 상자의 노드는 일을 마치면 항상 `supervisor` 로 돌아와 처음 마름모부터 다시 확인해요(그림에서는 화살표를 생략했어요). `answer_agent` 뒤에는 검토 결과가 있으면 그대로 끝나고, 없으면 `verification_agent` 로 가요.

### 1.3 rule_agent 안의 순서

```mermaid
flowchart TD
    IN(["rule_agent 시작"]) --> U{"트리를 쓰는 물품?<br/>세트·결합·비교·검색 전용·정보 부족이 아님"}
    U -->|"아니요"| ST["단계 판단<br/>류 → 주 → 호 → 소호 → 세번"]
    U -->|"예"| S{"번호를 골라 보냈나?"}
    S -->|"아니요"| NAV["[LLM] 류·주·호 좁히기<br/>TreeRuleNavigator"]
    S -->|"예"| Q{"묻기만 했나?"}
    Q -->|"예"| SAME["앞 검토 결과 유지"]
    Q -->|"아니요"| RV["[LLM] 고른 번호 검토<br/>[코드] 판정 확인"]
    RV --> C{"새 사실이 고른 번호와<br/>안 맞고 횟수가 남았나?"}
    C -->|"아니요"| OUT(["후보·분류 상태를 State 에"])
    C -->|"예"| NAV
    NAV --> DB["[DB] 호 아래 계층 전체<br/>select_code_tree 한 번"]
    DB --> TR["트리 구성 · [코드] 검사"]
    TR --> OUT
    SAME --> OUT
    ST --> OUT
    class IN,OUT ctrl
    class U,S,Q,C sup
    class ST,NAV,SAME,RV,DB,TR agent
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
```

## 2. 노드별 판단 주체

| 노드 | 하는 일 | LLM | DB | 코드 |
|---|---|---|---|---|
| `input_guard` | 질문·직접 입력 원문 검사. 주제 검사가 업무 밖이라 해도 질문 분석이 업무 질문이면 계속 | 검사 | | 차단 안내 |
| `supervisor` | 다음 노드·종료 결정, 답변 전 근거 묶기, 복구 판단, 배정 12회 한도 | | | `decide` |
| `planner` | 질문 분석, 기준일, 사용 제한, 실행 계획 | 질문 분석 | Oracle (의도가 불분명하면 `select_item_names`) | 계획 |
| `retrieval_agent` | 고시·해석 규정 검색, 같은 물품이면 앞 결과 재사용 | | Oracle 검색·결정 원문 | BM25·RRF |
| `rule_agent` | 후보 트리 구성, 고른 번호 검토, (트리를 안 쓰는 물품) 단계 판단 | 류·호 좁히기, 번호 검토 | Oracle `select_code_tree`(트리), `select_heading_sixes`·`select_national_codes`(세트·비교) | 목록 밖 값·근거 없는 판정 버리기 |
| `data_agent` | HS 후보와 관세율 (고른 10자리 반영) | 후보를 골라야 할 때만 | Oracle 관세율 | 세율 표 |
| `answer_agent` | 답변 작성, 번호를 고른 뒤 이어 묻기 | 답변 | 이어 묻기 때 수입 요건 | 문서 검사 (Guardrails) |
| `verification_agent` | 코드 검사와 의미 검증, 복구 종류 결정. 이어 묻기·검토 결과 표시는 거치지 않음 | 의미 검증 | | 인용·세율·번호 검사 |
| `output_guard` | 최종 답변과 트리 화면 문구 검사, 근거 등급 확정 | 검사 | | 배지 |

## 이전 설계

<details>
<summary>갈림 질문 방식의 상세 흐름도와 판단 주체 표 (2026-12-21~24)</summary>

> **현행이 아니에요.** 갈림 질문에 답하던 2026-12-21~24 설계의 기록이에요. 후보 트리 방식이 들어오기 전 화면과 흐름을 설명해요.

### (이전) 이전 상세 흐름도

```mermaid
flowchart TD
    N0["supervisor는 노드 하나가 끝날 때마다 다시 불려<br/>아래 마름모를 위에서부터 다시 확인한다.<br/>이미 끝난 일은 '아니요'로 건너뛴다."]
    S(["시작<br/>질문이 들어옴<br/>(이어서 답하면 사용자 답도 함께)"]) --> Q1
    subgraph PRE["그래프에 들어가기 전 (Workflow.run)"]
        Q1{"입력창에 직접 쓴 말이 있나?"}
        Q2["[LLM] 쓴 말을 사실·질문·모름으로 나누기<br/>입력이 있을 때만 1번, 실패하면 [코드] 끝말로 나눔"]
        Q3["[코드] 답 정리<br/>같은 답은 한 번, 반대 답은 최근 것만, 사실은 최근 10개"]
        Q4["[코드] 원래 질문 뒤에 붙이기<br/>[사용자가 답한 사실] · [이번 차례]"]
        Q1 -->|"예"| Q2 --> Q3
        Q1 -->|"아니요"| Q3
        Q3 --> Q4
    end
    Q4 --> I1["[LLM] input_guard: 질문 안전 검사<br/>위험한 요청인지 · 무역과 관련 있는지"]
    I1 --> I2{"검사 결과"}
    I2 -->|"위험한 질문"| XI1(["종료: 차단"])
    I2 -->|"무역과 무관"| XI2(["종료: 답변 보류<br/>업무 범위 밖"])
    I2 -->|"검사를 못 함"| XI3(["오류로 멈춤<br/>답변하지 않음"])
    I2 -->|"통과"| D0{"supervisor<br/>배정을 12번 넘게 했나?<br/>(무한 반복 방지)"}
    D0 -->|"예"| W0["끝내기로 결정: 보류<br/>반복 한도 초과"]
    D0 -->|"아니요"| D1{"처음 들어온 질문인가?<br/>(질문 분석 전)"}
    D1 -->|"예: 분석부터"| P1
    D1 -->|"아니요: 이미 분석함"| DP
    subgraph PLN["planner: 질문 분석·실행 계획"]
        P1["[코드] 'HS 코드 + 관세율' 형식의 간단한 질문인지 확인"]
        P2["[LLM] 질문 분석<br/>LLM 실패 시 [코드] 규칙으로 분석"]
        P3["[DB] 묶음 A 조회<br/>자료 사용 정책 + 수입국별 관세율 원천"]
        P4["[코드] 실행 계획 만들기<br/>검색·관세율·HS 후보 필요 여부, 검색문<br/>비교 대상, 정형 답변으로 충분한지"]
        P1 -->|"아니요"| P2 --> P3
        P1 -->|"예 (분석 LLM 생략)"| P3
        P3 --> P4
    end
    P4 --> DP{"물품 없이 FTA·관세<br/>절차나 다른 FTA를 묻나?"}
    DP -->|"예: 근거 검증 없이"| WP["끝내기로 결정: 답변 완료<br/>고정 절차 안내 + 물품 묻기<br/>확인 필요 배지"]
    DP -->|"아니요"| D2{"무역·관세 질문인가?"}
    D2 -->|"아니요"| W1["끝내기로 결정: 보류<br/>업무 범위 밖"]
    D2 -->|"예"| D3{"사례·규정 검색이 필요한데<br/>아직 안 했나?"}
    D3 -->|"예"| R1
    subgraph RET["retrieval_agent: 관세청 품목분류 고시·해석 규정 검색"]
        R1["[임베딩] 검색문을 벡터로 바꾸기"]
        R2["[코드] 키워드 후보 뽑기 (Kiwi + BM25)"]
        R3{"검색문이 하나뿐인<br/>보통 질문인가?"}
        R4["[DB] 묶음 B 조회 한 번<br/>벡터·키워드 순위 합치기 + 결정 고르기 + 원문"]
        R5["[DB] 검색문마다 순위 합친 검색<br/>→ 결정 원문 읽기"]
        R6["[코드] 규정 고르기 · 비교 대상별 근거 나누기"]
        R1 --> R2 --> R3
        R3 -->|"예"| R4 --> R6
        R3 -->|"아니요: 비교 질문·재검색"| R5 --> R6
    end
    D3 -->|"아니요"| DR
    R6 --> DR
    DR{"규정 단계가 필요한데<br/>아직 안 했나?<br/>(경로나 후보가 없음)"}
    DR -->|"예"| U0
    subgraph RUL["rule_agent: 규정 단계 (류 → 주 → 호)"]
        U0{"다시 검색 뒤라<br/>앞의 경로가 있나?"}
        U1["[LLM] 류 고르기<br/>류 이름 97개에서 2~3개<br/>사실로 빠진 류는 제외<br/>소호·세번 답만 받았으면 앞 판단을 이어받고 부르지 않음"]
        U2["[LLM] 한 번에 묻기<br/>부·류의 주로 빠지는 류 거르기 · 호 고르기 · 갈림 질문<br/>주가 다른 류로 옮기면 한 번만 다시 묻기"]
        U5["[코드] 목록에 없는 류·호, 주 원문에 없는 제외 근거 버리기<br/>모델이 실패하면 품명 검색 상위 번호의 류로 대신"]
        U6["[LLM] HS 6자리 후보 고르기<br/>고른 호 아래 6자리 + 사례 결정 번호 안에서만"]
        U7["[코드] 근거 등급 붙이기 (유효 관세청 품목분류 고시 A · 사례 번호 B · 규정만 C · 사실 부족 보류)<br/>갈림 지점 · 읽은 주 원문을 근거에 더하기"]
        U0 -->|"아니요"| U1 --> U2 --> U5 --> U6
        U0 -->|"예: 경로 재사용, 모델 호출 없음"| U6
        U6 --> U7
    end
    DR -->|"아니요"| D4
    U7 --> D4{"HS 후보·관세율 조회가 필요한데<br/>아직 안 했나?"}
    D4 -->|"예"| T1
    subgraph DAT["data_agent: HS 후보·관세율"]
        T1["[LLM] HS 6자리 후보 고르기<br/>HS 코드를 질문에서 못 얻었을 때만, 후보 안에서만<br/>규정 단계가 후보를 만들었으면 다시 고르지 않음"]
        T2["[DB] 기준일 관세율 조회<br/>관세율을 물었을 때만"]
        T3["[코드] 세율 표 · 빠진 자료 안내 · 비교 대상 확인"]
        T1 --> T2 --> T3
    end
    D4 -->|"아니요"| D5
    T3 --> D5{"근거만 달라는<br/>검색 전용 요청인가?"}
    D5 -->|"예"| W2["끝내기로 결정: 근거만 반환"]
    D5 -->|"아니요"| D6{"찾은 근거가 있나?<br/>(비교 질문이면 대상마다)"}
    D6 -->|"없음 · 사용 제한 때문은 아님 · 다시 찾기 전"| RP["planner: 다시 검색<br/>[LLM] 검색문을 새로 쓰고 범위를 넓힘"]
    RP --> R1
    D6 -->|"없음 · 그 밖"| W3["끝내기로 결정: 보류<br/>근거 부족 또는 사용 제한"]
    D6 -->|"있음"| A0["[코드] 근거·이용 조건 한데 묶기"]
    A0 --> A1
    subgraph ANS["answer_agent: 답변 작성"]
        A1["[LLM] 검색 자료 안전 검사<br/>같은 근거로 다시 쓸 때는 생략"]
        A2{"관세율만 묻는 간단한 질문이라<br/>정해진 문장으로 답할 수 있나?"}
        A3["[코드] 정해진 문장으로 답변 (정형 답변)"]
        A4["[LLM] 근거로 답변 쓰기<br/>다시 쓰는 경우 지난번 문제점을 알려 줌<br/>규정 단계를 썼으면 경로·근거 등급·갈림 지점도 넣음<br/>이어서 답하는 차례면 새 사실·물은 것을 첫 줄에서 다룸"]
        A1 -->|"통과"| A2
        A2 -->|"예"| A3
        A2 -->|"아니요"| A4
    end
    A1 -->|"위험한 자료"| W4["끝내기로 결정: 차단"]
    A3 --> V1
    A4 --> V1
    subgraph VER["verification_agent: 답변 검증"]
        V1["[코드] ① 사용 제한 자료를 썼나 ② LLM이 보류했나<br/>③ 관세율 조회 결과가 질문과 맞나<br/>④ 인용 번호·세율·HS 번호·날짜가 근거와 맞나"]
        V2["[LLM] ⑤ 설명이 근거와 맞는지 의미 검증<br/>정형 답변은 생략<br/>사용자가 답한 사실·규정 단계도 근거로 봄"]
        V1 -->|"문제 없음"| V2
    end
    V1 -->|"문제 있음"| VR
    V2 --> VR{"검증 판정에 따라"}
    VR -->|"맞음"| W5["끝내기로 결정: 답변 완료"]
    VR -->|"사용 정책 위반"| W6["끝내기로 결정: 차단"]
    VR -->|"정형 답변이 틀림"| A4
    VR -->|"근거 부족 · 처음 실패"| RP
    VR -->|"근거와 다름 · 처음 실패"| A4
    VR -->|"검증 불가 · 조회 오류 · 두 번째 실패"| W7["끝내기로 결정: 보류"]
    W0 --> O0
    W1 --> O0
    WP --> O0
    W2 --> O0
    W3 --> O0
    W4 --> O0
    W5 --> O0
    W6 --> O0
    W7 --> O0
    O0{"output_guard<br/>답변 완료인가?"}
    O0 -->|"아니요"| XE1(["종료: 보류·차단 안내문"])
    O0 -->|"예"| O1["[LLM] 최종 답변 안전 검사"]
    O1 -->|"위험"| XE2(["종료: 차단"])
    O1 -->|"통과"| XE3(["종료: 답변 완료<br/>이용 조건·안내 문구 추가<br/>규정 단계를 썼으면 근거 등급(검증 반영)·사전심사 안내"])
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef note fill:#ffffff,stroke:#b8b8b8,stroke-dasharray:4 3,color:#333333
    class S,XI1,XI2,XI3,XE1,XE2,XE3,Q1,Q2,Q3,Q4 ctrl
    class D0,DP,WP,D1,D2,D3,DR,D4,D5,D6,P1,P2,P3,P4,RP,A0,W0,W1,W2,W3,W4,W5,W6,W7,VR sup
    class R1,R2,R3,R4,R5,R6,U0,U1,U2,U5,U6,U7,T1,T2,T3,A2,A3,A4 agent
    class I1,I2,A1,V1,V2,O0,O1 guard
    class N0 note
```

- 그림의 "끝내기로 결정"은 코드의 `finish`이고, 실제 그래프에서는 `supervisor → output_guard`로 가요. 보류·차단이면 `output_guard`는 검사 없이 넘기고, `supervisor`가 미리 만든 안내 문구가 최종 답이 돼요.
- 검증에 실패했을 때 다시 하는 것은 질문당 한 번뿐이에요(`MAX_RECOVERY = 1`). "다시 검색"과 "다시 쓰기"가 이 한 번을 함께 써요. 다시 검색은 찾은 근거·관세율·답변을 지우고 planner부터, 다시 쓰기는 답변과 판정만 지우고 answer_agent부터 해요.
- 정해진 문장으로 만든 답(정형 답변)이 검증에서 틀렸다고 나오면 LLM 답변으로 한 번 바꿔요(`template_fallback`). 이 전환은 위의 한 번에 세지 않아요([Multi-Agent 설계 8절](../Multi-Agent_설계.md#8-l2-정형-답변-관세-직접-질의)).

### (이전) 이전 노드별 판단 주체

| 노드 | 하는 일 | LLM | DB (SQL) | 코드 |
|---|---|---|---|---|
| `input_guard` | 질문이 안전한지·무역 질문인지 검사 | 입력 안전 검사(NeMo) | | 검사 결과 해석 |
| `supervisor` | 다음에 할 일·끝낼지·다시 할지 고르기 | | | 다음 노드 고르기(`decide`), 검증 뒤 처리(`after_verification`), 근거 묶기(`assemble`) |
| `planner` | 질문 분석·실행 계획, 다시 검색할 때 계획 | 질문 분석, 다시 검색할 검색문 쓰기(`replan`) | 묶음 A(`select_plan_bundle`) | 간단한 질문의 규칙 분석, 실행 계획(`make_plan`) |
| `retrieval_agent` | 사례·규정 검색 | | 묶음 B(`select_search_bundle`), 비교·재검색은 `select_fused_chunks`·`select_decisions` | 키워드 후보(BM25), 규정 고르기 |
| (그래프 밖) `Workflow.run` | 이어서 답할 때 사용자 답을 정리해 질문 뒤에 붙이기 | 입력창에 쓴 말을 사실·질문·모름으로 나누기(입력이 있을 때만) | | 답 정리(`tidy_choices`), 질문에 붙이기(`question_with_facts`) |
| `rule_agent` | 규정 단계: 류 → 주 → 호, 갈림 질문, HS 후보와 근거 등급 (바뀐 답에 영향받는 단계만 다시 봄, 구성품마다 류·호·소호·세번 상태를 정함) | 류 고르기, 주·호·갈림 질문 한 번에(류를 옮기면 한 번 더), HS 6자리 후보 고르기. 다시 검색 뒤에는 후보 고르기만 | 선정된 호 아래 소호(`select_heading_sixes`), 선정된 소호 아래 세번(`select_national_codes`). 류·주·호는 이미 읽어 둔 품명 행·규정 청크를 씀 | 목록 밖 류·호와 근거 없는 제외 버리기, 근거 등급(A~C·보류), 갈림 지점, 주 원문을 근거에 더하기 |
| `data_agent` | HS 후보·관세율 | HS 6자리 후보 고르기(규정 단계가 후보를 안 만들었을 때) | 기준일 관세율 조회(`select_rates`) | 세율 표, 비교 대상 확인 |
| `answer_agent` | 답변 작성 | 검색 자료 안전 검사, 답변 쓰기 | | 간단한 관세율 질문의 정해진 문장 답변(정형 답변) |
| `verification_agent` | 답변이 근거와 맞는지 판정 | 의미 검증(⑤) | | 사용 제한·보류·조회 결과·인용·번호·날짜 검사(①~④) |
| `output_guard` | 최종 답변이 안전한지 검사 | 출력 안전 검사(NeMo) | | 안내 문구 추가 |
| (그래프 밖) 화면이 답을 잇는 곳 | 이번 답이 앞 답과 다른 류를 가리키면 이번 답을 따르고 화면에 알림 | | | 앞 답 지우기(`settle_conflicts`) |
| (그래프 밖) Controller 결과 정리 | 수입 요건과 표시할 10자리 세번 읽기 (규정 단계에서 읽은 세번은 다시 읽지 않음, 실패해도 답변은 그대로) | | Oracle 조회(`customs_confirm`·`national_codes`) | 수입 요건 개수 한 줄(`result_note`) |
| (그래프 밖) 화면 | 진행 칸(단계 이름), 상태에 담긴 물품 사실 질문, `✓ 최종 제안` 또는 보류 칸. 단계나 번호를 정하지 않음 | | | `classification` 상태를 읽어 표시(`final_lines`, `hold_lines`) |

2026-12-24부터 소호 아래 세번이 여러 개면 세번 고르기 1번이 더해지고, 소호·세번 질문에만 답한 차례는 앞 단계 호출을 건너뛰어요. 규정 단계 안의 모델 호출은 류 고르기와 한 번에 묻기 2번(류를 옮기면 3번)에 HS 후보 고르기 1번이에요. 이 패키지는 예전에도 `data_agent`에서 HS 후보를 골랐으므로 2~3번 늘어요. 다시 검색 뒤에는 앞의 경로를 쓰므로 후보 고르기 1번만 다시 해요. 입력창에 쓴 말이 있으면 그래프 밖에서 1번 더 불러요. 검증 모델은 질문 끝의 `[사용자가 답한 사실]`·`[이번 차례]`와 `[규정 단계]`를 근거로 봐요. 근거 등급 A는 검증이 "근거와 일치"일 때만 남고, 보류·차단이면 답변 전체 근거 등급은 보류예요.

2026-12-22 화면 구성 변경 뒤 확인: 위 그림의 노드·마름모·끝내는 조건은 그대로예요. 새 로직은 위 표의 `rule_agent` 안과 그래프 밖 줄에 들어갔어요([요약 흐름도 2절](simple_project_LangGraph_요약흐름도.md)).

</details>

## 3. 관련 문서

[LangGraph 흐름도 종합](../LangGraph_흐름도.md)(네 패키지 비교, 확인 방법) · [Multi-Agent 설계](../Multi-Agent_설계.md)(State, `decide` 규칙, 복구 정책) · [Guardrails 설계](../Guardrails_Verification_설계.md) · [데이터 조회 상세설계 종합](../데이터_조회_상세설계.md) · [simple_project LangGraph 요약 흐름도](simple_project_LangGraph_요약흐름도.md)
