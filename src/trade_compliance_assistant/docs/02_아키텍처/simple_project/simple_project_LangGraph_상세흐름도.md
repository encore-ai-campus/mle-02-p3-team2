# `simple_project` LangGraph 상세 흐름도 (Oracle 실전판)

`simple_project` 패키지의 LangGraph 노드마다 **하는 일, 판단 주체, Supervisor 조건 분기와 종료·복구**를 그린 상세 흐름도다. 대표 실행 순서만 보려면 [simple_project LangGraph 요약 흐름도](simple_project_LangGraph_요약흐름도.md)를 본다. 기준은 2026-12-20 `main` 소스(`0a3c4e0` 이후 소스 변경 없음)다.

문서 목차: [요약 흐름도](simple_project_LangGraph_요약흐름도.md) · [README](../../README.md) · [LangGraph 흐름도 종합](../LangGraph_흐름도.md) · [Multi-Agent 설계](../Multi-Agent_설계.md)

같은 패키지 문서: [데이터 조회 설계 (한눈에 보기)](simple_project_데이터_조회_설계.md) · [데이터 조회 상세설계 (쿼리 상세)](simple_project_데이터_조회_상세설계.md) · [소스 `trade_workflow_service.py`](../../../simple_project/service/trade_workflow_service.py) · [`trade_supervisor_service.py`](../../../simple_project/service/trade_supervisor_service.py) · [Multi-Agent 설계 4절](../Multi-Agent_설계.md#4-supervisor의-배정-규칙-decide)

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
    S(["시작<br/>질문이 들어옴"]) --> I1["[LLM] input_guard: 질문 안전 검사<br/>위험한 요청인지 · 무역과 관련 있는지"]
    I1 --> I2{"검사 결과"}
    I2 -->|"위험한 질문"| XI1(["종료: 차단"])
    I2 -->|"무역과 무관"| XI2(["종료: 답변 보류<br/>업무 범위 밖"])
    I2 -->|"검사를 못 함"| XI3(["오류로 멈춤<br/>답변하지 않음"])
    I2 -->|"통과"| D0{"supervisor<br/>배정을 12번 넘게 했나?<br/>(무한 반복 방지)"}
    D0 -->|"예"| W0["끝내기로 결정: 보류<br/>반복 한도 초과"]
    D0 -->|"아니요"| D1{"처음 들어온 질문인가?<br/>(질문 분석 전)"}
    D1 -->|"예: 분석부터"| P1
    D1 -->|"아니요: 이미 분석함"| D2
    subgraph PLN["planner: 질문 분석·실행 계획"]
        P1["[코드] 'HS 코드 + 관세율' 형식의 간단한 질문인지 확인"]
        P2["[LLM] 질문 분석<br/>LLM 실패 시 [코드] 규칙으로 분석"]
        P3["[DB] 묶음 A 조회<br/>자료 사용 정책 + 수입국별 관세율 원천"]
        P4["[코드] 실행 계획 만들기<br/>검색·관세율·HS 후보 필요 여부, 검색문<br/>비교 대상, 정형 답변으로 충분한지"]
        P1 -->|"아니요"| P2 --> P3
        P1 -->|"예 (분석 LLM 생략)"| P3
        P3 --> P4
    end
    P4 --> D2{"무역·관세 질문인가?"}
    D2 -->|"아니요"| W1["끝내기로 결정: 보류<br/>업무 범위 밖"]
    D2 -->|"예"| D3{"사례·규정 검색이 필요한데<br/>아직 안 했나?"}
    D3 -->|"예"| R1
    subgraph RET["retrieval_agent: 결정 사례·해석 규정 검색"]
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
    D3 -->|"아니요"| D4
    R6 --> D4{"HS 후보·관세율 조회가 필요한데<br/>아직 안 했나?"}
    D4 -->|"예"| T1
    subgraph DAT["data_agent: HS 후보·관세율"]
        T1["[LLM] HS 6자리 후보 고르기<br/>HS 코드를 질문에서 못 얻었을 때만, 후보 안에서만"]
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
        A4["[LLM] 근거로 답변 쓰기<br/>다시 쓰는 경우 지난번 문제점을 알려 줌"]
        A1 -->|"통과"| A2
        A2 -->|"예"| A3
        A2 -->|"아니요"| A4
    end
    A1 -->|"위험한 자료"| W4["끝내기로 결정: 차단"]
    A3 --> V1
    A4 --> V1
    subgraph VER["verification_agent: 답변 검증"]
        V1["[코드] ① 사용 제한 자료를 썼나 ② LLM이 보류했나<br/>③ 관세율 조회 결과가 질문과 맞나<br/>④ 인용 번호·세율·HS 번호·날짜가 근거와 맞나"]
        V2["[LLM] ⑤ 설명이 근거와 맞는지 의미 검증<br/>정형 답변은 생략"]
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
    O1 -->|"통과"| XE3(["종료: 답변 완료<br/>이용 조건·안내 문구 추가"])
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef note fill:#ffffff,stroke:#b8b8b8,stroke-dasharray:4 3,color:#333333
    class S,XI1,XI2,XI3,XE1,XE2,XE3 ctrl
    class D0,D1,D2,D3,D4,D5,D6,P1,P2,P3,P4,RP,A0,W0,W1,W2,W3,W4,W5,W6,W7,VR sup
    class R1,R2,R3,R4,R5,R6,T1,T2,T3,A2,A3,A4 agent
    class I1,I2,A1,V1,V2,O0,O1 guard
    class N0 note
```

- 그림의 "끝내기로 결정"은 코드의 `finish`이고, 실제 그래프에서는 `supervisor → output_guard`로 간다. 보류·차단이면 `output_guard`는 검사 없이 넘기고, `supervisor`가 미리 만든 안내 문구가 최종 답이 된다.
- 검증에 실패했을 때 다시 하는 것은 질문당 한 번뿐이다(`MAX_RECOVERY = 1`). "다시 검색"과 "다시 쓰기"가 이 한 번을 함께 쓴다. 다시 검색은 찾은 근거·관세율·답변을 지우고 planner부터, 다시 쓰기는 답변과 판정만 지우고 answer_agent부터 한다.
- 정해진 문장으로 만든 답(정형 답변)이 검증에서 틀렸다고 나오면 LLM 답변으로 한 번 바꾼다(`template_fallback`). 이 전환은 위의 한 번에 세지 않는다([Multi-Agent 설계 8절](../Multi-Agent_설계.md#8-l2-정형-답변-관세-직접-질의)).

## 2. 노드별 판단 주체

| 노드 | 하는 일 | LLM | DB (SQL) | 코드 |
|---|---|---|---|---|
| `input_guard` | 질문이 안전한지·무역 질문인지 검사 | 입력 안전 검사(NeMo) | | 검사 결과 해석 |
| `supervisor` | 다음에 할 일·끝낼지·다시 할지 고르기 | | | 다음 노드 고르기(`decide`), 검증 뒤 처리(`after_verification`), 근거 묶기(`assemble`) |
| `planner` | 질문 분석·실행 계획, 다시 검색할 때 계획 | 질문 분석, 다시 검색할 검색문 쓰기(`replan`) | 묶음 A(`select_plan_bundle`) | 간단한 질문의 규칙 분석, 실행 계획(`make_plan`) |
| `retrieval_agent` | 사례·규정 검색 | | 묶음 B(`select_search_bundle`), 비교·재검색은 `select_fused_chunks`·`select_decisions` | 키워드 후보(BM25), 규정 고르기 |
| `data_agent` | HS 후보·관세율 | HS 6자리 후보 고르기 | 기준일 관세율 조회(`select_rates`) | 세율 표, 비교 대상 확인 |
| `answer_agent` | 답변 작성 | 검색 자료 안전 검사, 답변 쓰기 | | 간단한 관세율 질문의 정해진 문장 답변(정형 답변) |
| `verification_agent` | 답변이 근거와 맞는지 판정 | 의미 검증(⑤) | | 사용 제한·보류·조회 결과·인용·번호·날짜 검사(①~④) |
| `output_guard` | 최종 답변이 안전한지 검사 | 출력 안전 검사(NeMo) | | 안내 문구 추가 |

## 3. 관련 문서

[LangGraph 흐름도 종합](../LangGraph_흐름도.md)(네 패키지 비교, 확인 방법) · [Multi-Agent 설계](../Multi-Agent_설계.md)(State, `decide` 규칙, 복구 정책) · [Guardrails 설계](../Guardrails_Verification_설계.md) · [데이터 조회 상세설계 종합](../데이터_조회_상세설계.md) · [simple_project LangGraph 요약 흐름도](simple_project_LangGraph_요약흐름도.md)
