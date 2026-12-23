# Multi-Agent 설계

질문 한 건을 여러 역할(Agent)이 나누어 처리하는 방식을 설명해요. 기준은 `main` 커밋 `960ada7`의 소스예요([아키텍처 7절](시스템_아키텍처.md#7-제한과-미구현)).

문서 목차: [README](../README.md) · [아키텍처](시스템_아키텍처.md) · [RAG 설계](Oracle_RAG_설계.md) · [GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [평가](../05_평가/평가_검증결과.md)

**범례** (모든 문서의 색상 의미는 같아요): 보라 Controller·Workflow·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·GraphRAG·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스 / 회색 외부 서비스·관측·도구. 실선은 호출·데이터 흐름, 점선은 조건부·선택·미구현, 마름모는 분기, 원통은 DB, 둥근 양끝은 START/END예요. 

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


## 1. 목적과 용어

- **Multi-Agent(여러 역할 분담 구조):** 하나의 긴 처리를 질문 분석, 근거 검색, 정형 조회, 답변, 검증처럼 역할별 단계(Agent)로 나누고, 질문에 따라 필요한 단계만 실행해요. 여기서 Agent는 독립 프로세스가 아니라 Workflow가 호출하는 업무 함수이며, 각각 LLM을 쓸 수도 있고 쓰지 않을 수도 있어요.
- **LangGraph `StateGraph`(상태 기반 흐름도):** 노드(Agent)와 연결(Edge)을 등록하고, 각 노드가 공유 State(상태)를 읽고 바꾼 값을 다음 노드가 받아 이어서 실행하게 하는 라이브러리 기능이에요.
- **State(공유 상태):** 모든 Agent가 읽고 쓰는 하나의 딕셔너리예요. 실제 선언은 `TradeState`([simple_project](../../simple_project/model/agent_state_model.py), [simple_project_graph](../../simple_project_graph/model/agent_state_model.py))예요.
- **Supervisor(배정 담당):** State를 보고 다음에 실행할 Agent 또는 종료를 정하는 역할이에요. **이 프로젝트의 Supervisor는 LLM을 쓰지 않는 규칙 기반 함수**이며, `SupervisorAgent` 같은 클래스는 없어요. 실제 구현은 `trade_supervisor_service.decide`다.
- **Guardrails(안전 장치)와 Verification(근거 검증):** Guardrails는 "안전한 요청·자료·답변인가"를, Verification은 "답변이 근거와 맞는가"를 봐요. 자세한 기준은 [Guardrails 설계](Guardrails_Verification_설계.md)에 있고, 여기서는 흐름 위치만 설명해요.

설명의 기준 패키지는 실전판 `simple_project`(Oracle)와 `simple_project_graph`(Neo4j)예요. 두 패키지는 `graph_agent` 유무와 그에 딸린 몇 줄을 빼고 같은 구조이며, 다른 부분은 해당 위치에 `(graph)`로 표시해요. 기본판 `simple`·`simple_graph`는 [6절](#6-기본판-simple-simple_graph과의-차이)에 따로 정리했어요.

### 1.1 도입한 이유

- 질문마다 필요한 일이 달라요. 코드만 있는 관세율 질문은 검색이 필요 없고, 관계를 묻는 질문은 그래프 탐색이 필요해요. 한 함수에 모두 넣으면 불필요한 호출이 늘어 Agent로 나누고 필요한 것만 실행해요.
- Supervisor를 LLM이 아니라 **규칙 함수**로 둔 이유는 배정이 예측 가능해야 하고 시험·재현이 쉬워야 하며 배정 호출 비용이 없어야 하기 때문이에요. 실행 계획(`make_plan`)도 코드가 정해요.
- 검증 실패를 한 번 복구하는 구조(재검색 또는 재생성)를 Supervisor 규칙으로 두어 무한 반복을 막고 보류 사유를 남겨요.

## 2. Workflow 그래프 (`TradeWorkflowService.build`)

`TradeWorkflowService`는 요청마다 `StateGraph`를 새로 조립해 컴파일하고 `invoke`해요(컴파일 시간은 성능 기록의 `compile` 단계로 따로 남아요). 이 절은 같은 구조를 **두 가지 그림**으로 보여 줘요. A는 LangGraph가 컴파일된 그래프에서 직접 뽑은 실제 구조이고, B는 같은 구조에 Agent의 역할과 판단 규칙을 붙인 설명용 그림이에요. 둘의 노드와 Edge는 같아요.

### A. 실제 구현 그래프 (LangGraph에서 추출)

- **추출 방법:** 커밋 `960ada7`의 소스를 별도 폴더에 풀어, 서비스 객체를 빈 대역(`unittest.mock.MagicMock`)으로 채워 `TradeWorkflowService.build().get_graph().draw_mermaid()`만 호출했어요. `build()`는 노드와 Edge를 등록하고 `compile()`만 하며 질문을 실행하지 않으므로 **유료 API·Oracle·Neo4j 접속 없이** 생성돼요(LangGraph 1.2.24, `langchain-core` 1.6.7).
- **원본과 다른 점:** 출력 텍스트는 그대로이고 색상을 위한 `classDef`·`class` 줄만 뒤에 덧붙였어요. 점선은 조건부 Edge(`add_conditional_edges`), 실선은 일반 Edge(`add_edge`)예요. 조건부 Edge는 **가능한 도착지**를 모두 그리며, 어느 Edge를 타는지는 `after_input`과 `after_supervisor`가 State를 보고 정해요.
- **Supervisor가 State를 보고 정하는 규칙**은 이 그림에 나오지 않아요. 규칙은 아래 B 그림과 4절에 있어요.

**`simple_project_graph` (Neo4j 실전판, `graph_agent` 포함)**

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	input_guard(input_guard)
	supervisor(supervisor)
	planner(planner)
	retrieval_agent(retrieval_agent)
	graph_agent(graph_agent)
	data_agent(data_agent)
	answer_agent(answer_agent)
	verification_agent(verification_agent)
	output_guard(output_guard)
	__end__([<p>__end__</p>]):::last
	__start__ --> input_guard;
	answer_agent --> supervisor;
	data_agent --> supervisor;
	graph_agent --> supervisor;
	input_guard -.-> __end__;
	input_guard -.-> supervisor;
	planner --> supervisor;
	retrieval_agent --> supervisor;
	supervisor -.-> answer_agent;
	supervisor -.-> data_agent;
	supervisor -.-> graph_agent;
	supervisor -.-> output_guard;
	supervisor -.-> planner;
	supervisor -.-> retrieval_agent;
	supervisor -.-> verification_agent;
	verification_agent --> supervisor;
	output_guard --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
	classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
	classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
	classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
	class supervisor,planner sup
	class retrieval_agent,graph_agent,data_agent,answer_agent agent
	class input_guard,verification_agent,output_guard guard
```

<details>
<summary><code>simple_project</code> (Oracle 실전판)의 추출 그래프: <code>graph_agent</code> 노드만 없다</summary>

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	input_guard(input_guard)
	supervisor(supervisor)
	planner(planner)
	retrieval_agent(retrieval_agent)
	data_agent(data_agent)
	answer_agent(answer_agent)
	verification_agent(verification_agent)
	output_guard(output_guard)
	__end__([<p>__end__</p>]):::last
	__start__ --> input_guard;
	answer_agent --> supervisor;
	data_agent --> supervisor;
	input_guard -.-> __end__;
	input_guard -.-> supervisor;
	planner --> supervisor;
	retrieval_agent --> supervisor;
	supervisor -.-> answer_agent;
	supervisor -.-> data_agent;
	supervisor -.-> output_guard;
	supervisor -.-> planner;
	supervisor -.-> retrieval_agent;
	supervisor -.-> verification_agent;
	verification_agent --> supervisor;
	output_guard --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
	classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
	classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
	classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
	class supervisor,planner sup
	class retrieval_agent,data_agent,answer_agent agent
	class input_guard,verification_agent,output_guard guard
```

</details>

추출 결과의 읽는 법: `__start__ → input_guard`, `input_guard`는 통과하면 `supervisor`로 차단·보류면 `__end__`로 가요. 모든 업무 Agent는 일반 Edge로 `supervisor`에 돌아와요. `supervisor`는 `planner`·`retrieval_agent`·`graph_agent`·`data_agent`·`answer_agent`·`verification_agent` 또는 `output_guard`(소스의 `finish`)를 고르고, `output_guard → __end__`로 끝나요. 노드는 `simple_project_graph` 11개(START·END 포함), `simple_project` 10개이며 Edge는 각각 17개, 15개예요.

### B. 이해하기 쉬운 설명 그래프

위 A와 같은 구조에 클래스·함수 이름과 한글 역할, 분기 조건을 덧붙였어요. 두 그림은 서로 대응해요(`next_agent = finish`는 A의 `supervisor → output_guard`다). 이 그림도 `simple_project_graph` 기준이며 Oracle 패키지는 `graph_agent`가 없어요.

```mermaid
flowchart TD
    S(["START"])
    subgraph sg0["안전 검사"]
        IG["input_guard_node<br/>질문 안전·업무 범위 검사"]
        OG["output_guard_node<br/>최종 답변 안전 검사"]
    end
    subgraph sg1["중앙 제어"]
        SU["supervisor_node → decide<br/>규칙으로 다음 Agent 배정"]
    end
    subgraph sg2["업무 Agent"]
        PL["planner<br/>plan_work: 질문 분석·검색 계획"]
        RE["retrieval_agent<br/>retrieval_work: 사례·규정 검색"]
        GR["graph_agent (graph)<br/>graph_work: 고정 Cypher 관계 탐색"]
        DA["data_agent<br/>data_work: HS 후보·관세율 조회"]
        AN["answer_agent<br/>answer_work: 근거로 답변 생성"]
    end
    subgraph sg3["검증"]
        VE["verification_agent<br/>verification_work: 답변 검증"]
    end
    E(["END"])

    S --> IG
    IG -->|"차단·보류로 끝남 (after_input)"| E
    IG -->|"통과 (after_input)"| SU
    SU -->|"질문 분석"| PL
    SU -->|"사례·규정 검색"| RE
    SU -->|"관계 탐색"| GR
    SU -->|"HS 후보·관세율"| DA
    SU -->|"답변 쓰기"| AN
    SU -->|"답변 검증"| VE
    SU -->|"끝내기로 결정 (finish)"| OG
    PL --> SU
    RE --> SU
    GR --> SU
    DA --> SU
    AN --> SU
    VE --> SU
    OG --> E
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class S,E ctrl
    class SU,PL sup
    class RE,GR,DA,AN agent
    class IG,OG,VE guard
```

- 모든 Agent 노드는 실행 뒤 **항상 Supervisor로 돌아와요**(`builder.add_edge(name, "supervisor")`). 순서는 그래프에 고정되어 있지 않고 `decide`의 규칙이 정해요. 모든 Agent를 동시에 실행하거나 항상 같은 순서로 실행하지 않아요.
- `input_guard`가 차단(`BLOCKED`) 또는 보류(`WITHHELD`) 상태를 만들면 Supervisor·`output_guard`를 거치지 않고 바로 종료해요(`after_input`).
- Supervisor가 `finish`를 고르면 `output_guard_node`로 가며, 상태가 `ANSWERED`일 때만 출력 검사를 해요. 보류·차단 상태는 출력 검사 없이 종료 사유만 기록해요.
- 안전 상한은 두 겹이에요. Supervisor 배정 횟수 `MAX_SUPERVISOR_STEPS = 12`를 넘으면 보류(`step_limit`)하고, LangGraph의 `recursion_limit`은 `RECURSION_LIMIT = 50`으로 두었어요.

### 2.1 Agent 공통 래퍼와 State 계약

`agent_node(name, work)`가 모든 Agent 업무 함수를 같은 방식으로 감싸요. 업무 함수는 바꿀 State 항목만 담은 딕셔너리를 반환하고, 래퍼는 다음을 해요.

1. `AGENT_STATE`에 선언된 **쓰기 가능 키 집합**에 없는 키를 쓰면 `RuntimeError`로 중단해요(State 계약 위반을 숨기지 않아요).
2. 배정 이유(`route_reason`), 쓴 키, 소요 시간을 `agent_log`에 덧붙이고, `steps`에 실행 순서를 쌓아요. 두 항목과 `verification_history`는 `operator.add` reducer로 **누적**되고 나머지 항목은 새 값으로 교체돼요.
3. 근거 문서가 생겼으면 문서 ID를, 검증이면 판정 코드를, graph 패키지의 그래프 탐색이면 탐색 상태와 경로 수를 Langfuse span 메타데이터에 남겨요(원문은 남기지 않아요).

## 3. 공유 State (`TradeState`)

State는 `total=False`라서 처음부터 모든 키가 있지 않아요. Supervisor는 **`None`(아직 실행 전 또는 복구로 초기화)과 빈 목록(실행했으나 결과 없음)을 다르게 해석**해요.

| 구분 | 주요 키 | 쓰는 쪽 |
|---|---|---|
| 입력 | `question`, `search_only` | `Workflow.run` |
| Supervisor 제어 | `next_agent`, `route_reason`, `supervisor_steps`, `status`, `withheld_reason`, `blocked_reason`, `recovery`, `recovery_count`, `previous_problems`, `replan` | Supervisor·입력 Guardrails·Answer·출력 검사 |
| Planner 산출 | `analysis`, `reference`(기준일), `plan`(`SearchPlan`), `restrictions`(데이터 사용 제한) | Planner |
| Retrieval 산출 | `evidence`, `chunk_hits`, `target_candidates`, `code_names` | Retrieval Agent |
| Graph 산출 (graph) | `graph`(탐색 상태·경로), `graph_documents`(경로로 찾은 결정 문서) | Graph Agent |
| Data 산출 | `hs_candidates`, `tariffs`, `gaps`, `target_evidence` | Data Agent |
| 답변·검증 | `documents`, `answer`, `grounds`, `verification`, `verification_history` | Supervisor(조립)·Answer·Verification |
| 기록 | `steps`, `agent_log`, `notices`, `usage_notices`, `llm_usage` | 공통 래퍼·출력 검사·`Workflow.run` |

`SearchPlan`의 항목은 `search`, `graph`(graph만), `data`, `tariff`, `hs_selection`, `rule_first`, `queries`, `wider`, `guidance_only`, `concept`, `targets`이며 Planner가 코드로 만들어요.

## 4. Supervisor의 배정 규칙 (`decide`)

`decide(state)`는 위에서 아래로 처음 해당하는 규칙 하나를 적용해요. 호출 때마다 `supervisor_steps`가 1 늘어나요.

```mermaid
flowchart TD
    A["decide(state)"] --> B{"앞 단계에서 끝내기로<br/>이미 정했나? (status)"}
    B -->|"예"| FIN1["끝냄: 앞 단계에서 이미 정함"]
    B -->|"아니오"| C{"배정을 12번 넘게 했나?<br/>(무한 반복 방지)"}
    C -->|"예"| FIN2["끝냄: 보류<br/>반복 한도 초과 (step_limit)"]
    C -->|"아니오"| D{"처음 들어온 질문인가?<br/>(질문 분석 전, analysis 없음)"}
    D -->|"예"| PLN["planner"]
    D -->|"아니오"| P{"물품 없이 FTA·관세<br/>절차만 묻나? (procedure)"}
    P -->|"예"| FIN0["끝냄: 답변 완료<br/>고정 절차 안내 + 물품 묻기"]
    P -->|"아니오"| E{"무역·관세 질문이 아닌가?<br/>(in_scope 거짓)"}
    E -->|"예"| FIN3["끝냄: 보류<br/>업무 범위 밖 (out_of_scope)"]
    E -->|"아니오"| F{"다시 검색하라는<br/>표시가 있나? (replan)"}
    F -->|"예"| PLN
    F -->|"아니오"| G{"사례·규정 검색이 필요한데<br/>아직 안 했나? (plan.search, evidence)"}
    G -->|"예"| RET["retrieval_agent"]
    G -->|"아니오"| H{"(graph) 관계를 묻는데<br/>아직 탐색 안 했나? (plan.graph)"}
    H -->|"예"| GRA["graph_agent"]
    H -->|"아니오"| I{"HS 후보·관세율이 필요한데<br/>아직 조회 안 했나? (plan.data, tariffs)"}
    I -->|"예"| DAT["data_agent"]
    I -->|"아니오"| J{"근거만 달라는<br/>검색 전용 요청인가?"}
    J -->|"예"| FIN4["끝냄: 근거만 반환"]
    J -->|"아니오"| K{"비교 대상 중 근거 못 찾은 것이 있고<br/>아직 다시 검색하기 전인가?"}
    K -->|"예"| PLN2["planner: 다시 검색<br/>(다시 하기 한 번 사용)"]
    K -->|"아니오"| L{"찾은 근거가 하나도 없나?<br/>(documents)"}
    L -->|"예 · 사용 제한 때문은 아님 · 다시 검색하기 전"| PLN2
    L -->|"예 · 그 밖"| FIN5["끝냄: 보류<br/>사용 제한 또는 근거 부족"]
    L -->|"아니오"| M{"아직 답변을 안 썼나?"}
    M -->|"예"| ANS["answer_agent<br/>(근거를 묶고 답변 쓰기)"]
    M -->|"아니오"| N{"아직 답변 검증을 안 했나?"}
    N -->|"예"| VER["verification_agent<br/>답변 검증"]
    N -->|"아니오"| O["검증 판정에 따라 끝내거나 다시 하기<br/>(after_verification, 4.1)"]
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class FIN0,FIN1,FIN4 ctrl
    class A,B,C,D,PLN,E,F,G,H,I,J,K,PLN2,L,M,N,O sup
    class RET,GRA,DAT,ANS agent
    class FIN2,FIN3,FIN5,VER guard
```

- `pending_work`가 위의 `replan`, 검색, (graph) 그래프 탐색, 데이터 조회 네 규칙을 묶은 함수예요. 그래프 탐색은 검색 뒤, 관세율 조회 앞에서 배정돼요.
- 질문 하나에서 각 Agent는 보통 한 번 실행해요. 복구가 일어나면 필요한 State 항목을 `None`으로 되돌려(`RESEARCH_KEYS`, `ANSWER_KEYS`) 같은 규칙이 해당 Agent를 다시 배정해요.
- `search_only`(검색 전용)는 근거를 모은 뒤 답변 Agent로 보내지 않고 종료해요. 입력 Guardrails는 검색 전용에서도 실행돼요.

### 4.1 검증 판정 뒤의 종료와 복구 (`after_verification`)

```mermaid
flowchart TD
    V["답변 검증 판정 (verdict)"] --> P{"사용 제한 자료를 썼나?<br/>(policy_violation)"}
    P -->|"예"| BL["끝냄: 차단<br/>다시 만들지 않음"]
    P -->|"아니오"| SP{"답변이 근거와 맞나?<br/>(supported)"}
    SP -->|"예"| OK["끝냄: 답변 완료<br/>→ output_guard"]
    SP -->|"아니오"| UN{"검증을 못 했거나 조회 결과가 이상하거나<br/>이미 한 번 다시 했나?<br/>(unavailable · invalid_data · 복구 1회 사용)"}
    UN -->|"예"| WH["끝냄: 보류<br/>사유 기록"]
    UN -->|"아니오"| GP{"(graph) 근거 부족인데<br/>관계 탐색 자료가 사용 제한인가?"}
    GP -->|"예"| WH2["끝냄: 보류<br/>사용 제한"]
    GP -->|"아니오"| IN{"근거가 부족한가?<br/>(insufficient)"}
    IN -->|"예"| RS["planner: 다시 검색<br/>찾은 근거·답변을 지움"]
    IN -->|"아니오: 근거와 다르거나 서로 어긋남 (unsupported · conflicting)"| RG["answer_agent: 다시 쓰기<br/>답변·판정만 지우고 근거는 유지"]
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class OK ctrl
    class P,SP,UN,GP,IN,RS sup
    class RG agent
    class V,BL,WH,WH2 guard
```

- 복구(재검색 또는 재생성)는 **요청당 총 1회**(`MAX_RECOVERY = 1`)예요. 재검색과 재생성이 같은 카운터를 써요.
- 재검색은 Planner가 `replan`(LLM 한 번으로 검색문을 다시 쓰고 `wider=True`로 검색 범위를 넓힘)을 하고, 재생성은 같은 근거로 이전 문제 목록을 답변 Agent에 알려 다시 쓰게 해요.
- 판정이 `unavailable`(검증 LLM 호출 실패) 또는 `invalid_data`(관세율 조회 결과가 요청 조건과 맞지 않음)이면 다시 만들지 않고 보류해요. 판정 종류별 의미는 [Guardrails 설계 4절](Guardrails_Verification_설계.md#4-verification-답변과-근거-대조)에 있어요.

## 5. Agent별 실제 구현

| 기술명 / 실제 구현 | 한글 역할 | 주요 입력·출력 (State 키) | 소스 경로 |
|---|---|---|---|
| `TradeWorkflowService.input_guard_node` → `TradeGuardService.check_input` | 입력 Guardrails: 위험 질문은 차단, 무역과 무관하면 범위 밖 보류 | `question` → `status`, `blocked_reason`/`withheld_reason`, `answer` | [project](../../simple_project/service/trade_workflow_service.py) |
| `trade_supervisor_service.decide` (+ `supervisor_node`) | 규칙 기반 다음 Agent·종료 판단. 종료 시 보류 답변 문구 확정 | 전체 State → `next_agent`, `route_reason`, 복구 키 | [project](../../simple_project/service/trade_supervisor_service.py), [project_graph](../../simple_project_graph/service/trade_supervisor_service.py) |
| `plan_work` → `TradePlannerService.plan` / `replan` | Planner: 질문 분석, 기준일·사용 제한 확인, 검색 계획. 근거 부족 때는 검색문 재작성 | `question`(`previous_problems`) → `analysis`, `reference`, `plan`, `restrictions` | [project](../../simple_project/service/trade_planner_service.py), [project_graph](../../simple_project_graph/service/trade_planner_service.py) |
| `retrieval_work` → `TradeSearchService.find_evidence` | Retrieval Agent: 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)·해석 규정 검색(벡터+BM25+RRF) | `analysis`, `plan` → `evidence`, `chunk_hits`, `code_names`, `target_candidates` | [project](../../simple_project/service/trade_search_service.py), [project_graph](../../simple_project_graph/service/trade_search_service.py) |
| `graph_work` → `TradeGraphSearchService.explore` (graph만) | Graph Agent: 결정 사이의 관계를 고정 Cypher 4종으로 탐색 | `analysis`, `plan.graph`, `evidence` → `graph`, `graph_documents`, `gaps` | [project_graph](../../simple_project_graph/service/trade_workflow_service.py), [search](../../simple_project_graph/service/trade_graph_search_service.py) |
| `data_work` → `TradeSearchService.hs_candidates`, `tariffs` | Data Agent: HS 6자리 후보 선택(LLM, 후보 안에서만), 관세율 정확 조회 | `analysis`, `plan`, `reference`, `restrictions` → `hs_candidates`, `tariffs`, `gaps`, `target_evidence` | [project](../../simple_project/service/trade_workflow_service.py), [project_graph](../../simple_project_graph/service/trade_workflow_service.py) |
| `answer_work` → `TradeAnswerService.build_prompt`, `generate` | Answer Agent: 근거로 답변 작성. 답변 전 검색 자료 안전 검사(`check_documents`) | `documents`, `hs_candidates`, `gaps` 등 → `answer`, `grounds` | [project](../../simple_project/service/trade_answer_service.py), [project_graph](../../simple_project_graph/service/trade_answer_service.py) |
| `verification_work` → `TradeVerificationService.review` | Verification Agent: 답변이 근거·정책과 맞는지 판정 | `answer`, `grounds`, `documents` → `verification`, `verification_history` | [project](../../simple_project/service/trade_verification_service.py), [project_graph](../../simple_project_graph/service/trade_verification_service.py) |
| `output_guard_node` → `TradeGuardService.check_output` | 출력 Guardrails: `ANSWERED` 답변만 최종 안전 검사 후 안내 문구(`build_notices`) 추가 | `answer`, `status` → `status`/`blocked_reason`, `notices` | [project](../../simple_project/service/trade_workflow_service.py) |

Planner가 하는 일을 조금 더 나누면 다음과 같아요.

- 질문이 "한국으로 수입할 때 HS(또는 HSK) 코드 한 개의 관세율"처럼 규칙으로 인식되는 형태면 분석 LLM을 쓰지 않고 규칙 경로(`direct_tariff_query`)로 분석해요. 그 밖의 질문은 LLM 구조화 출력으로 분석하며, 호출이 실패하면 코드 규칙(`analyze_by_rules`)으로 대신해요.
- **계획(`make_plan`)은 LLM이 아니라 코드**가 정해요. 예를 들어 질문에 "재변경", "같은 번호", "같은 통칙", "하위"처럼 관계를 묻는 표현이 있을 때만 `plan.graph`에 해당 탐색 이름을 넣어요(graph).
- 관세 영역별 데이터 사용 제한(`restrictions`)과 기준일(`reference`)도 Planner 단계에서 정해 State에 둬요.

## 6. 기본판 (`simple`, `simple_graph`)과의 차이

두 기본판도 LangGraph + 규칙 기반 Supervisor를 쓰는 경량 Multi-Agent이지만 다음이 없어요.

| 항목 | 기본판 (`simple`, `simple_graph`) | 실전판 (`simple_project`, `simple_project_graph`) |
|---|---|---|
| 노드 | `supervisor`, `planner`, `retrieval_agent`, (`graph_agent`), `rule_agent`, `data_agent`, `answer_agent`, `code_check` | `input_guard`, `supervisor`, `planner`, `retrieval_agent`, (`graph_agent`), `rule_agent`, `data_agent`, `answer_agent`, `verification_agent`, `output_guard` |
| 종료 | `code_check`가 `ANSWERED` 또는 보류(`CHECK_FAILED`)로 종료 후 `END` | Verification 판정 → 출력 검사 → `END` |
| 검사 | `check_answer`(인용·세율·번호), `check_stance_wording`을 코드로만 수행 | 코드 검사 + LLM 검증 + NeMo Guardrails 3단계 |
| 복구 | 없음. 실패하면 보류하고 다시 만들지 않음 | 요청당 1회 |
| 단계 상한 | 없음(각 Agent가 State 값이 없을 때만 한 번 실행) | Supervisor 12회, `recursion_limit` 50 |
| 보류 사유 표기 | 대문자(`OUT_OF_SCOPE`, `NO_EVIDENCE`, `CHECK_FAILED`) | 소문자(`out_of_scope`, `insufficient_evidence` 등) |
| 규정 단계 (2026-12-21, 기본판 `e900485`·실전판 `e5edc07`) | `rule_agent`: HS 번호 없는 분류·관세 질문에서 검색(·관계 탐색) 뒤, 관세율 조회 전에 한 번. 류 → 부·류의 주 → 호로 후보를 좁히고 갈림 질문·근거 등급을 만들어요. `decide`에 `plan.rule_navigation`이고 `rule_path`가 없으면 배정하는 규칙 한 줄, State에 `choices`·`rule_path`·`badge`·`branch_points`가 더해졌어요. 기본 켬, `TRADE_RULE_NAVIGATION=0`이면 끔 | 있음(같은 위치). `rule_agent`가 HS 후보까지 만들고 `data_agent`는 그 후보를 그대로 써요. `decide`는 `rule_path`나 `hs_candidates`가 없으면 배정하므로, 다시 검색해 후보가 지워지면 앞의 경로로 후보만 다시 만들어요(규정 단계 모델 재호출 없음). `AGENT_STATE`에 `rule_agent`의 읽기·쓰기 키가 선언돼 있어요. 근거 등급 A는 `output_guard`가 검증 판정 "근거와 일치"와 출력 검사 통과를 확인한 뒤에만 남겨요 |
| 이어서 답하기 | 사용자 답(`choices`)을 원래 질문 뒤에 붙여 그래프를 처음부터 다시 돌려요(멈춤·재개 없음). 입력창에 쓴 말은 `Workflow.run`이 그래프 전에 사실·질문·모름으로 나눠요 | 같음. 검증 모델은 질문 끝의 `[사용자가 답한 사실]`·`[이번 차례]`와 `[규정 단계]`를 근거로 봐요 |

기본판 소스: [simple](../../simple/service/trade_workflow_service.py), [simple_graph](../../simple_graph/service/trade_workflow_service.py), 각 [supervisor](../../simple/service/trade_supervisor_service.py).

## 7. 대표 질문 처리 예시 (소스 규칙에서 도출한 흐름)

아래 두 그림은 **실제 실행 기록이 아니라 `make_plan`과 `decide`의 규칙을 따라 도출한 예시 흐름**이에요. 실제 실행 결과와 호출 수는 [평가](../05_평가/평가_검증결과.md)에 따로 있어요.

### 7.1 "한국으로 수입할 때 HS 330499 관세율은?" (관세 직접 질의, `simple_project_graph`)

규칙 경로로 분석하므로 `topics = tariff`, `hs_codes` 있음이에요. 따라서 `plan.search`와 `plan.graph`는 비고 `plan.data`만 참이라 검색·그래프 Agent는 생략돼요. 이 질문은 `plan.direct_tariff`도 참이 되어 `answer_agent`가 **모델 호출 없이 정형 문장**으로 답해요([8절](#8-l2-정형-답변-관세-직접-질의)). 아래 그림의 `answer_agent`와 `verification_agent`는 그 경로의 단계예요.

```mermaid
sequenceDiagram
    box rgba(123,131,145,0.20) 외부·사용자
    participant U as 사용자
    end
    box rgba(216,106,106,0.20) Guardrails·Verification
    participant IG as input_guard
    end
    box rgba(212,167,44,0.20) Supervisor·Planner
    participant SU as supervisor (decide)
    participant PL as planner
    end
    box rgba(74,144,217,0.20) 업무 Agent
    participant DA as data_agent
    participant AN as answer_agent
    end
    box rgba(216,106,106,0.20) Guardrails·Verification
    participant VE as verification_agent
    participant OG as output_guard
    end
    U->>IG: 질문
    IG->>SU: 통과
    SU->>PL: 분석·계획 필요
    PL->>SU: analysis, plan(data만 참)
    SU->>DA: 관세율 조회 필요
    DA->>SU: tariffs (Repository가 HS6·기준일로 정확 조회)
    SU->>AN: 모은 근거로 답변 생성
    AN->>SU: answer, grounds
    SU->>VE: 답변 검증 필요
    VE->>SU: supported 판정
    SU->>OG: finish (ANSWERED)
    OG->>U: 답변 + 안내 문구
```

### 7.2 "연번 473 결정이 나중에 재변경됐나요?" (관계 질문, 첫 답이 검증에서 걸리는 가정, `simple_project_graph`)

`plan.search`와 `plan.graph = [reclassification]`이 참이에요. 마지막 두 줄은 "첫 답변이 후보를 확정처럼 썼다"는 **가정**으로 복구 분기를 보여 줘요.

```mermaid
sequenceDiagram
    box rgba(212,167,44,0.20) Supervisor·Planner
    participant SU as supervisor (decide)
    participant PL as planner
    end
    box rgba(74,144,217,0.20) 업무 Agent
    participant RE as retrieval_agent
    participant GR as graph_agent
    participant AN as answer_agent
    end
    box rgba(216,106,106,0.20) Guardrails·Verification
    participant VE as verification_agent
    end
    SU->>PL: 분석·계획 필요
    SU->>RE: 사례·규정 근거 필요
    SU->>GR: 관계 탐색 필요 (reclassification)
    SU->>AN: 모은 근거로 답변 생성
    SU->>VE: 답변 검증 필요
    VE-->>SU: unsupported (가정: 후보를 확정 이력처럼 서술)
    SU->>AN: 같은 근거로 재생성 (복구 1회 사용)
    SU->>VE: 재검증 → supported면 종료, 아니면 WITHHELD
```

## 8. L2 정형 답변 (관세 직접 질의)

`960ada7`에서 `simple_project`와 `simple_project_graph`에 추가된 경로예요. 코드(HS·HSK 번호)와 한국 수입 관세율만 묻는 단순 질문에는 답변 LLM을 부르지 않고 코드가 정해진 문장을 만들어요. 세율 숫자는 문장에 쓰지 않고 화면의 관세율 표가 보여 줘요.

| 단계 | 구현 | 내용 |
|---|---|---|
| 대상 판단 | `TradePlannerService.plan` | 분석이 규칙 경로(`direct_tariff_query`)이고 관세 조회만 필요하며 검색·후보 선택·관계 탐색·사용 제한·미지원 국가가 없으면 `plan["direct_tariff"] = True` |
| 문장 생성 | `answer_work` → `trade_answer_service.direct_answer` | 한국 수입, 코드 1개, 관세율 문서 1개, 조회 누락·제한 없음일 때만 문장을 반환하고 그 밖에는 `None`이라 기존 모델 답변으로 가요. 고정 안내 `DIRECT_NOTICE`를 붙여요. `answer_mode = "template"` |
| 검증 | `TradeVerificationService.review` → `check_direct_answer` | 요청 코드·한국 HS6 문서·세부 번호·인용 ID·고정 안내 문구를 코드로 확인하고, 일반 코드 검사까지 통과하면 LLM 검증 없이 `supported` |
| 실패 시 | `after_verification` | `answer_mode == "template"`이고 판정이 `unsupported`이면 `recovery = "template_fallback"`, `answer_mode = "llm"`으로 **모델 답변으로 한 번 전환**해요. 이 분기는 `recovery_count`를 올리지 않으므로(소스 주석과 코드 모두 확인) 복구 1회 한도와 별개로 그 뒤 일반 복구를 1회 쓸 수 있어요 |

- 정형 답변에도 입력 Guardrails, 문서 Guardrails(첫 시도), 출력 Guardrails는 그대로 적용돼요. 문서 검사는 `regenerate`와 `template_fallback` 복구에서는 생략해요.
- State에는 `direct_tariff`(계획)와 `answer_mode`(`template`/`llm`) 키가 추가되었어요.
- 정형 답변을 실제 API로 실행해 확인한 기록은 [평가](../05_평가/평가_검증결과.md#42-simple_project_graph--2026-12-18-전환-후-종단-간-검증-질문-10개)의 `E1-K-T03` 한 건뿐이며, 그 실행은 `960ada7` 커밋 전의 작업본이었어요.

## 9. 제한

- Supervisor는 규칙이라 새 질문 유형을 넣으려면 `make_plan`과 `decide`를 고쳐야 해요.
- Agent 사이 병렬 실행은 없어요. 한 번에 한 노드만 실행해요.
- 소스 일부 주석에는 Oracle 시절 표현이 남아 있어요([아키텍처 7절](시스템_아키텍처.md#7-제한과-미구현)).

## 10. 장단점

| 장점 | 단점·현재 한계 |
|---|---|
| 배정 규칙이 코드라 재현·시험이 쉽고 LLM 호출이 늘지 않아요 | 새 질문 유형을 처리하려면 `make_plan`·`decide` 규칙을 직접 고쳐야 해요 |
| 필요한 Agent만 실행해 호출을 줄여요(L1·L2 경로) | Agent 수가 늘수록 State 키 관리(`RESEARCH_KEYS`, `ANSWER_KEYS`)가 복잡해요 |
| 복구 1회·배정 12회 상한으로 종료가 보장돼요 | 복구가 1회뿐이라 한 번 더 시도하면 맞을 질문도 보류될 수 있어요 |
| 기본판과 실전판을 같은 구조로 비교할 수 있어요 | 네 패키지가 코드를 공유하지 않아 같은 수정을 각각 해야 해요 |

## 11. 관련 문서

[README](../README.md) · [LangGraph 흐름도 종합](LangGraph_흐름도.md)(네 패키지 비교, 패키지별 요약·상세 흐름도 문서 목록) · [아키텍처](시스템_아키텍처.md) · [RAG 설계](Oracle_RAG_설계.md) · [GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [Guardrails 설계](Guardrails_Verification_설계.md) · [평가](../05_평가/평가_검증결과.md) · [개발 이력](../06_작업이력/개발_이력.md) · [데이터 조회 상세설계](데이터_조회_상세설계.md)(Agent별 실제 SQL·Cypher 호출 순서)
