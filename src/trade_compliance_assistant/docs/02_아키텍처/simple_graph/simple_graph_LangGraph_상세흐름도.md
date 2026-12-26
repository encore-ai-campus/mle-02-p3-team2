# `simple_graph` LangGraph 상세 흐름도 (Neo4j 기본판)

> **최종 갱신 2026-12-26 (`3a8215ab`).** 본문과 그림을 현재 소스에 맞췄어요. 갈림 질문 방식의 옛 설명은 접어 둔 '이전 설계'에만 있어요.

`simple_graph` 패키지의 LangGraph 노드마다 **하는 일, 판단 주체, Supervisor 조건 분기와 종료·복구**를 그린 상세 흐름도예요. 대표 실행 순서만 보려면 [simple_graph LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md)를 봐요. 기준은 `3a8215ab`(2026-12-26) 소스예요.

문서 목차: [요약 흐름도](simple_graph_LangGraph_요약흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_graph_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_graph_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_graph/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_graph/service/trade_supervisor_service.py) · [`trade_graph_search_service.py`](../../../simple_graph/service/trade_graph_search_service.py)

## 목차

- [1. 상세 흐름도](#1-상세-흐름도)
- [2. 노드별 판단 주체](#2-노드별-판단-주체)
- [3. 관련 문서](#3-관련-문서)

**읽는 법.**

- 실제 LangGraph는 노드 하나가 끝날 때마다 `supervisor`로 돌아오고, `supervisor`가 규칙(코드, `decide`)으로 다음 노드를 고르는 구조예요. 그래서 그림의 마름모는 "아직 안 한 일이 있나?"를 순서대로 묻는 확인 질문이에요. 이미 끝난 일은 '아니요'로 건너뛰고 다음 확인으로 가요.
- 예를 들어 "처음 들어온 질문인가? (질문 분석 전)"는 질문 분석을 할지 말지 고르는 것이 아니에요. 질문 분석은 질문마다 한 번 꼭 해요. 이 확인은 분석이 끝난 뒤 `supervisor`가 다시 불렸을 때 분석을 또 하지 않게 하는 것이에요.
- 단계 앞 꼬리표는 누가 판단하는지예요: **[LLM]** 채팅 모델(`gpt-6-luna`, 안전 검사 NeMo Guardrails 포함), **[DB]** 읽기 전용 SQL·Cypher 조회, **[코드]** Python 규칙·계산, **[임베딩]** 검색문을 벡터로 바꾸기(판단 없음).
- 규정 단계(`rule_agent`)는 환경변수 `TRADE_RULE_NAVIGATION`이 `0`이 아니면 켜져 있어요(기본 켬). 끄면 `rule_agent`를 건너뛰고 예전 기준 경로와 같아요.
- 화면에서 번호를 고르거나 입력창에 사실·질문을 쓰면 **그래프를 처음부터 다시 돌려요.** 멈췄다가 이어 가지 않아요. 앞 차례의 검색 결과는 같은 물품이면 다시 써요.
- **주황 굵은 테두리는 2026-12-21에 더한 단계**다(그래프 전 단계, 규정 단계 `rule_agent`, 이어서 답하기).
- 끝나는 상태: **답변 완료**(`ANSWERED`), **답변 보류**(`WITHHELD`, 근거 부족·업무 범위 밖·검사 실패 등), **차단**(`BLOCKED`, 위험한 요청·자료·답변), **근거만 반환**(`SEARCH_ONLY`).
- 색상은 프로젝트 공통 범례([README](../../README.md#핵심-구성도))를 따라요.

## 1. 상세 흐름도

### 1.1 상담 고리

[요약 흐름도 1.1절](simple_graph_LangGraph_요약흐름도.md#11-상담-고리-후보-트리와-이어-묻기)에 있어요. 아래는 그 안의 '그래프 한 번 실행'이에요.

### 1.2 그래프 한 번 실행

```mermaid
flowchart TD
    S(["시작"])
    S --> D0
    D0{"질문 분석 전?"}
    D0 -->|"예"| PL["planner<br/>[LLM] 분석 · [DB] 사용 제한 · [코드] 계획"]
    PL --> D1
    D0 -->|"아니요"| D1
    D1{"불분명·절차 질문·<br/>업무 범위 밖?"}
    D1 -->|"예: 되묻기·안내·보류"| E
    D1 -->|"아니요"| D2
    D2{"후보 트리의<br/>답을 기다리나?"}
    D2 -->|"예: 트리를 보여 주고 끝"| E
    D2 -->|"아니요"| D3
    D3{"검색이 남았나?"}
    D3 -->|"예"| RA["retrieval_agent<br/>[임베딩]·[DB]·[코드] 사례·규정 검색<br/>같은 물품이면 앞 결과 재사용"]
    D3 -->|"아니요"| D4
    D4{"관계 탐색이 남았나?"}
    D4 -->|"예"| GA["graph_agent<br/>[DB] 고정 Cypher 4종"]
    D4 -->|"아니요"| D5
    D5{"규정 단계가 남았나?"}
    D5 -->|"예"| RU["rule_agent<br/>[LLM]·[DB] 후보 트리 또는 단계 판단"]
    D5 -->|"아니요"| D6
    D6{"관세율이 남았나?"}
    D6 -->|"예"| DA["data_agent<br/>[DB] 관세율 · [코드] 세율 판정"]
    D6 -->|"아니요"| D7
    D7{"검색 전용 요청?"}
    D7 -->|"예: 근거만"| E
    D7 -->|"아니요"| D8
    D8{"고른 번호의<br/>검토 결과가 있나?"}
    D8 -->|"예"| D9{"이어 물은 것이 있고<br/>아직 안 답했나?"}
    D9 -->|"예"| FU["answer_agent<br/>[LLM] 검토 결과·수입 요건 안에서 답함"]
    D9 -->|"아니요: 정해진 형식으로 표시"| E
    D8 -->|"아니요"| D10
    D10{"근거가 있나?"}
    D10 -->|"예"| D11{"답변이 있나?"}
    D11 -->|"아니요"| AN["answer_agent<br/>[LLM] 근거로 답변"]
    D11 -->|"예"| CK["code_check<br/>[코드] 인용·세율·번호 검사"]
    D10 -->|"아니요: 보류"| E
    CK --> E(["끝"])
    class D0,D1,D2,D3,D5,D6,D7,D8,D9,D10,D11,PL sup
    class RA,RU,DA,AN,FU,GA,D4 agent
    class S,E ctrl
    class CK guard
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
```

마름모는 `supervisor` 가 위에서부터 확인하는 순서예요. 상자의 노드는 일을 마치면 항상 `supervisor` 로 돌아와 처음 마름모부터 다시 확인해요(그림에서는 화살표를 생략했어요). `answer_agent` 뒤에는 검토 결과가 있으면 그대로 끝나고, 없으면 `code_check` 로 가요.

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
| `supervisor` | 다음 노드·종료 결정, 답변 전 근거 묶기 | | | `decide` |
| `planner` | 질문 분석, 기준일, 사용 제한, 실행 계획 | 질문 분석 | Neo4j (의도가 불분명하면 `select_item_names`) | 계획 |
| `retrieval_agent` | 고시·해석 규정 검색, 같은 물품이면 앞 결과 재사용 | | Neo4j 검색·결정 원문 | BM25·RRF |
| `graph_agent` | 관계 탐색 4종, 같은 물품이면 재사용 | | Neo4j 고정 Cypher | 시작 노드·경로 |
| `rule_agent` | 후보 트리 구성, 고른 번호 검토, (트리를 안 쓰는 물품) 단계 판단 | 류·호 좁히기, 번호 검토 | Neo4j `select_code_tree`(트리), `select_heading_sixes`·`select_national_codes`(세트·비교) | 목록 밖 값·근거 없는 판정 버리기 |
| `data_agent` | HS 후보와 관세율 (고른 10자리 반영) | 후보를 골라야 할 때만 | Neo4j 관세율 | 세율 표 |
| `answer_agent` | 답변 작성, 번호를 고른 뒤 이어 묻기 | 답변 | 이어 묻기 때 수입 요건 | 문서 검사 |
| `code_check` | 인용 번호·세율·HS 번호·단정 표현 검사. 이어 묻기·검토 결과 표시는 거치지 않음 | | | 끝나는 상태 |

## 이전 설계

<details>
<summary>갈림 질문 방식의 상세 흐름도와 판단 주체 표 (2026-12-21~24)</summary>

> **현행이 아니에요.** 갈림 질문에 답하던 2026-12-21~24 설계의 기록이에요. 후보 트리 방식이 들어오기 전 화면과 흐름을 설명해요.

### (이전) 이전 상세 흐름도

```mermaid
flowchart TD
    N0["supervisor는 노드 하나가 끝날 때마다 다시 불려<br/>아래 마름모를 위에서부터 다시 확인한다.<br/>이미 끝난 일은 '아니요'로 건너뛴다."]
    S(["시작<br/>질문이 들어옴<br/>(이어서 답하면 사용자 답도 함께)"]) --> W0
    subgraph PRE["그래프에 들어가기 전 (Workflow.run)"]
        W0["[코드] 화면에서 고른 답 모으기<br/>물품 사실 질문의 보기 → 사실 문장<br/>기타 답 → '(질문) 답' 으로 입력창 말에 넣음"]
        W1{"입력창에 쓴 말이나<br/>기타 답이 있나?"}
        W2["[LLM] 쓴 말을 사실·물은 것·모르는 것으로 나누기<br/>입력이 있을 때만 1번, 실패하면 [코드] 끝말로 나눔"]
        W3["[코드] 답 정리<br/>같은 답은 한 번, 반대 답은 최근 것만, 사실은 최근 10개"]
        W4["[코드] 원래 질문 뒤에 붙이기<br/>[사용자가 답한 사실] · [이번 차례]"]
        W0 --> W1
        W1 -->|"예"| W2 --> W3
        W1 -->|"아니요"| W3
        W3 --> W4
    end
    W4 --> D0{"supervisor<br/>처음 들어온 질문인가?<br/>(질문 분석 전)"}
    D0 -->|"예: 분석부터"| P1
    D0 -->|"아니요: 이미 분석함"| DP
    subgraph PLN["planner: 질문 분석·실행 계획"]
        P1["[코드] 'HS 코드 + 관세율' 형식의 간단한 질문인지 확인"]
        P2["[LLM] 질문 분석<br/>LLM 실패 시 [코드] 규칙으로 분석"]
        P3["[코드] 기준일 정하기"]
        P4["[DB] 수입국별 관세율 자료 사용 제한 확인<br/>관세 질문일 때만"]
        P5["[코드] 실행 계획 만들기<br/>질문 표현으로 관계 탐색 종류 고르기<br/>재변경 · 같은 번호 · 같은 통칙 · 하위 계층<br/>규정 단계 필요? (HS 번호 없는 분류·관세 질문)"]
        P1 -->|"아니요"| P2 --> P3
        P1 -->|"예 (분석 LLM 생략)"| P3
        P3 --> P4 --> P5
    end
    P5 --> DP{"물품 없이 FTA·관세<br/>절차나 다른 FTA를 묻나?"}
    DP -->|"예"| XP(["종료: 답변 완료<br/>고정 절차 안내 + 물품 묻기<br/>출처 · 확인 필요 배지"])
    DP -->|"아니요"| D1{"무역·관세 질문인가?"}
    D1 -->|"아니요"| X1(["종료: 답변 보류<br/>업무 범위 밖"])
    D1 -->|"예"| D2{"사례·규정 검색이 필요한데<br/>아직 안 했나?"}
    D2 -->|"예"| R1
    subgraph RET["retrieval_agent: 관세청 품목분류 고시·해석 규정 검색"]
        R1["[임베딩] 검색문을 벡터로 바꾸기"]
        R2["[DB] Neo4j 벡터 검색 2번<br/>관세청 품목분류 고시 · 해석 규정"]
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
    G5 --> DR
    GR --> DR
    DG -->|"아니요"| DR{"규정 단계가 필요한데<br/>아직 안 했나?"}
    DR -->|"예"| U1
    subgraph RUL["rule_agent: 규정 단계 (류 → 주 → 호)"]
        U1["[LLM] ① 류 고르기<br/>류 이름 97개에서 2~3개 (구성품이 여럿이면 합쳐 4개까지)<br/>사실로 빠진 류는 제외<br/>소호·세번 답만 받았으면 앞 판단을 이어받고 부르지 않음"]
        subgraph STEP["[LLM] ②~④는 모델 1번에 함께 묻는다 (고른 류의 부·류의 주 원문 + 호 이름 목록)"]
            direction TB
            U2["② 주로 빠지는 류 거르기<br/>주가 이 물품을 그 류에서 제외하나?"]
            U2b["③ 호 고르기<br/>남은 류의 4자리 호 이름에서 구성품마다 1~2개"]
            U2c["④ 갈림 질문 만들기<br/>호가 둘 이상이면 가르는 사실을 예/아니요로 (최대 3개)<br/>이미 답한 사실은 다시 묻지 않음"]
            U2 --> U2b --> U2c
        end
        U3{"주가 다른 류로<br/>옮기라고 하나?"}
        U4["[LLM] 옮긴 류를 넣어<br/>②~④를 한 번만 다시 묻기"]
        U5["[코드] 목록에 없는 류·호, 주 원문에 없는 제외 근거 버리기<br/>모델이 실패하면 품명 검색 상위 번호의 류로 대신"]
        U6["[LLM] HS 6자리 후보 고르기<br/>고른 호 아래 6자리 + 사례 결정 번호(관계 탐색 결정 포함) 안에서만<br/>호를 못 골랐을 때만 품명 검색 상위 8개"]
        U7["[코드] 후보마다 근거 등급<br/>사례 번호 B · 규정·품명만 C · 사실 부족·후보 없음 보류 (A 없음)"]
        U8["[코드] 갈림 지점 문장 · 읽은 부·류의 주 원문을 근거에 더하기<br/>류의 주 먼저, 4단위·9,000자까지"]
        U1 --> U2
        U2c --> U3
        U3 -->|"예"| U4 --> U5
        U3 -->|"아니요"| U5
        U5 --> U6 --> U7 --> U8
    end
    DR -->|"아니요"| D3
    U8 --> D3{"관세율이 필요한데<br/>아직 조회 안 했나?"}
    D3 -->|"예"| T1
    subgraph DAT["data_agent: HS 후보·관세율"]
        T1{"규정 단계가 후보를 안 만들었고<br/>HS 코드를 질문에서 못 얻어<br/>후보를 골라야 하나?"}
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
    D5 -->|"예"| A1["[LLM] answer_agent<br/>근거와 관계 경로로 답변 쓰기<br/>규정 단계를 썼으면 경로·근거 등급·갈림 지점도 넣음<br/>이어서 답하는 차례면 새 사실·물은 것을 첫 줄에서 다룸"]
    A1 --> A2{"LLM이 '근거 부족'이라고<br/>답을 보류했나?"}
    A2 -->|"예"| X4(["종료: 답변 보류<br/>LLM이 근거 부족 판단"])
    A2 -->|"아니요"| C1["[코드] code_check<br/>인용 번호·세율·HS 번호·단정 표현 검사"]
    C1 --> D6{"문제가 있나?"}
    D6 -->|"예"| X5(["종료: 답변 보류<br/>검사 실패"])
    D6 -->|"아니요"| X6(["종료: 답변 완료<br/>규정 단계를 썼으면 근거 등급·사전심사 안내"])
    X6 --> V1
    subgraph SCR["답변 화면 (대화형 Streamlit, 규정 단계를 썼을 때)"]
        V1["말풍선: 핵심 결론 첫 줄 → (잘 모르겠음이 있으면) 확인할 자료 칸<br/>→ 후보 표·근거 등급<br/>→ 근거 등급 색 배지 + 설명 한 줄(고시 일치·고시 유사·관세율표 기준·확인 필요) · 사전심사 안내<br/>(이어서 답한 차례면 결론 첫 줄이 새 사실·물은 것을 다룸)"]
        V2{"이 상담에서 이어서 답하기를<br/>5번 했나?"}
        V3["갈림 질문 대신<br/>사전심사 권고 · 새 상담 시작 버튼<br/>입력창·빼기 버튼 막힘"]
        V4{"상태에 물을<br/>물품 사실 질문이 남았나?"}
        V5["'더 좁히려면 물품에 대해 알려 주세요' 칸 (미리 선택 없음, 질문 번호)<br/>물품 사실 보기 + 이어지는 번호는 참고로 현재 단계 자릿수까지<br/>잘 모르겠음 · 직접 입력 · 맨 아래 자유 칸"]
        V6["최종 제안(DONE)이면 ✓ 카드, 보류면 이유·남은 조건·확인할 자료<br/>맨 아래 입력창 안내"]
        V7["사이드바: 지금까지 확인된 사실<br/>항목마다 ✕ 빼기 · 답 모두 비우기 · 새 상담"]
        V8{"새로 답한 것이 있나?<br/>(잘 모르겠음·자유 칸도 답으로 셈, 앞과 같은 답뿐이면 다시 실행 안 함)"}
        V9["같은 질문 + 쌓인 답(사실 최근 10개)으로<br/>그래프를 처음부터 다시 실행"]
        V1 --> V2
        V2 -->|"예"| V3
        V2 -->|"아니요"| V4
        V4 -->|"예"| V5
        V4 -->|"아니요"| V6
        V5 -->|"답 N개로 이어서 답변"| V8
        V8 -->|"예"| V9
        V6 -->|"입력창에 씀"| V9
        V7 -->|"빼기·비우기"| V9
    end
    V9 ==>|"↻ 이어서 답하기 고리: 처음부터 다시 실행 (최대 5번)"| S
    V3 --> XE(["끝: 이 상담 종료<br/>사전심사 권고"])
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef note fill:#ffffff,stroke:#b8b8b8,stroke-dasharray:4 3,color:#333333
    classDef newctrl fill:#e8dcff,stroke:#e8590c,stroke-width:3px,color:#231a3d
    classDef newsup fill:#fff1b8,stroke:#e8590c,stroke-width:3px,color:#3a2e00
    classDef newagent fill:#d2e6ff,stroke:#e8590c,stroke-width:3px,color:#0e2a47
    class S,XP,X1,X2,X3,X4,X5 ctrl
    class X6 newctrl
    class D0,DP,D1,D2,DG,D3,D4,D5,D6,P1,P2,P3,P4,P5 sup
    class W0,W1,W2,W3,W4 newctrl
    class V1,V2,V3,V4,V5,V6,V7,V8,V9,XE newctrl
    class DR newsup
    class U1,U2,U2b,U2c,U3,U4,U5,U6,U7,U8 newagent
    class R1,R2,R3,R4,T1,T2,T3,T4,A1,A2 agent
    class G1,G2,G3,G4,G5,GR search
    class C1 guard
    class N0 note
```

- 관계 탐색은 **LLM이 Cypher를 만들지 않아요.** planner가 질문 표현(예: "재변경", "같은 번호", "하위")으로 탐색 종류를 고르고(`GRAPH_WORDS` 정규식), 미리 만들어 둔 Cypher 4개 중 해당하는 것만 실행해요. 탐색 중 오류가 나면 "관계는 확인하지 못했다"는 안내만 남기고 다음 단계로 가요.
- 관계를 묻는 질문이면 사례 검색도 꼭 해요. 탐색을 시작할 결정을 검색 결과에서 얻기 때문이에요(질문에 HS 코드가 있는 하위 계층 탐색만 예외).

### (이전) 이전 노드별 판단 주체

| 노드 | 하는 일 | LLM | DB (Cypher) | 코드 |
|---|---|---|---|---|
| `supervisor` | 다음에 할 일·끝낼지 고르기 | | | 다음 노드 고르기(`decide`), 근거 묶기(`assemble`) |
| `planner` | 질문 분석·기준일·자료 사용 제한·실행 계획 | 질문 분석 | 관세율 원천 확인 | 실행 계획(`make_plan`), 관계 탐색 종류 고르기(`graph_traversals`) |
| `retrieval_agent` | 사례·규정 검색 | | 벡터 검색 2번, 결정 원문 읽기 | 키워드 검색(BM25), 순위 합치기(RRF) |
| `graph_agent` | 결정 사이 관계 탐색 | | 미리 만든 Cypher 4개(탐색 종류마다 1번), 새로 찾은 결정 원문 | 시작 결정 정하기, 쓸 수 있는 자료만 남기기 |
| (그래프 밖) `Workflow.run` | 이어서 답할 때 사용자 답을 정리해 질문 뒤에 붙이기 | 입력창에 쓴 말을 사실·질문·모름으로 나누기(입력이 있을 때만) | | 답 정리(`tidy_choices`), 질문에 붙이기(`question_with_facts`) |
| `rule_agent` | 규정 단계: 류 → 주 → 호, 갈림 질문, HS 후보와 근거 등급 (바뀐 답에 영향받는 단계만 다시 봄, 구성품마다 류·호·소호·세번 상태를 정함) | 류 고르기, 주·호·갈림 질문 한 번에(류를 옮기면 한 번 더), HS 6자리 후보 고르기 | 선정된 호 아래 소호(`select_heading_sixes`), 선정된 소호 아래 세번(`select_national_codes`). 류·주·호는 이미 읽어 둔 품명 행·규정 청크를 씀 | 목록 밖 류·호와 근거 없는 제외 버리기, 근거 등급(`grade_candidates`), 주 원문 더하기(`note_documents`) |
| `data_agent` | HS 후보·관세율 | HS 6자리 후보 고르기(규정 단계가 후보를 안 만들었을 때) | 관세율 원천 확인, 관세율 JSON 읽기(`select_rate_codes`) | JSON에서 기준일 세율 고르기 |
| `answer_agent` | 답변 작성 | 답변 쓰기(규정 단계 경로·이어서 답하는 차례 규칙 포함) | | LLM이 답을 보류했는지 확인 |
| `code_check` | 답변 검사 | | | 인용 번호·세율·HS 번호 검사, 단정 표현 검사 |
| (그래프 밖) 화면이 답을 잇는 곳 | 이번 답이 앞 답과 다른 류를 가리키면 이번 답을 따르고 화면에 알림 | | | 앞 답 지우기(`settle_conflicts`) |
| (그래프 밖) Controller 결과 정리 | 수입 요건과 표시할 10자리 세번 읽기 (규정 단계에서 읽은 세번은 다시 읽지 않음, 실패해도 답변은 그대로) | | Neo4j 조회(`customs_confirm`·`national_codes`) | `screen_lookups` |
| (그래프 밖) 화면 | 진행 칸(단계 이름), 상태에 담긴 물품 사실 질문, `✓ 최종 제안` 또는 보류 칸. 단계나 번호를 정하지 않음 | | | `classification` 상태를 읽어 표시(`final_lines`, `hold_lines`) |

2026-12-24부터 소호 아래 세번이 여러 개면 세번 고르기 1번이 더해지고, 소호·세번 질문에만 답한 차례는 앞 단계 호출을 건너뛰어요. 규정 단계 안의 모델 호출은 류 고르기와 한 번에 묻기 2번(류를 옮기면 3번)에 HS 후보 고르기 1번이에요. 관세율도 묻는 질문은 HS 후보 고르기를 예전에도 `data_agent`에서 했으므로 2~3번 늘고, 분류만 묻는 질문은 3~4번 늘어요. 입력창에 쓴 말이 있으면 1번 더 늘어요. Cypher는 있던 것을 그대로 써요.

2026-12-22 규정 단계 고침 뒤 확인: 위 그림의 노드·마름모·끝내는 조건은 그대로예요. 새 규칙은 `rule_agent` 안과 그래프 밖 줄에 들어갔어요([요약 흐름도 2절](simple_graph_LangGraph_요약흐름도.md)).

</details>

## 3. 관련 문서

[LangGraph 흐름도 종합](../LangGraph_흐름도.md)(네 패키지 비교, 확인 방법) · [Multi-Agent 설계](../Multi-Agent_설계.md)(State, `decide` 규칙, 복구 정책) · [Guardrails 설계](../Guardrails_Verification_설계.md) · [데이터 조회 상세설계 종합](../데이터_조회_상세설계.md) · [simple_graph LangGraph 요약 흐름도](simple_graph_LangGraph_요약흐름도.md)
