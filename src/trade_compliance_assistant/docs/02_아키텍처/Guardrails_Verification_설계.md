# Guardrails와 Verification 설계

답변의 **안전성**(Guardrails)과 **근거 일치**(Verification)를 어떻게 나누어 검사하고, 문제가 있을 때 차단·보류·복구를 어떻게 정하는지 설명해요. 기준은 `707b3de6` 소스예요.

> **최종 갱신 2026-12-26.** 후보 트리, 고른 번호 검토, 이어 묻기, 갈림 조건 질문의 검사를 더했어요(3.1절). 실행 흐름의 전체 모습은 [Multi-Agent 설계](Multi-Agent_설계.md)에 있어요.

문서 목차: [README](../README.md) · [아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [RAG 설계](Oracle_RAG_설계.md) · [GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [평가](../05_평가/평가_검증결과.md)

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


## 1. 목적과 구분

- **Guardrails(안전 장치):** 요청·검색 자료·답변이 안전한지 봐요. 법을 어기는 방법 요청, AI 지시 무시 요구, 개인정보 요구, 검색 자료에 숨은 AI 조종 지시문, 시스템 정보·개인정보 노출 답변 등이에요. NeMo Guardrails(엔비디아의 오픈소스 안전 검사 도구)를 쓰며 검사 기준(프롬프트)과 모델은 YAML 설정에 있어요.
- **Verification(근거 검증):** 생성한 답변이 근거 문서와 데이터 사용 정책에 맞는지 봐요. 근거에 없는 세율·번호·날짜, 근거와 다른 주장, 사용이 제한된 국가의 관세율 인용 등이에요. 코드 검사와 LLM 검사를 함께 써요.
- **데이터 사용 정책(Data Usage Policy):** 어떤 원천 파일을 어떤 용도(SQL·검색·임베딩·그래프)로 써도 되는지의 판정이에요. Guardrails도 Verification도 아니며, 검색·조회 단계에서 사용할 수 없는 자료를 처음부터 후보에서 빼요([RAG 설계 3절](Oracle_RAG_설계.md#3-검색-처리-흐름-find_evidence)).

| 패키지 | 입력·문서·출력 Guardrails | Verification | 복구 |
|---|---|---|---|
| `simple`, `simple_graph` | 없음 | `code_check`(코드 검사만) | 없음, 실패하면 보류(`CHECK_FAILED`) |
| `simple_project`, `simple_project_graph` | 있음(NeMo Guardrails) | `verification_agent`(코드 5종 + LLM) | 요청당 1회 |

### 1.1 도입한 이유

- 관세 질의응답은 사용자가 근거 없는 답을 그대로 받아들이기 쉬워 **근거에 없는 말을 하지 않게** 하는 장치가 필요해요(Verification).
- 질문과 검색 자료는 신뢰할 수 없는 입력이에요. 질문의 AI 지시 무시 요구나 문서에 숨은 지시문이 답변 모델을 조종하지 못하게 별도로 검사해요(Guardrails).
- 검사에 실패하면 통과시키지 않고(fail-closed) 보류하는 이유는, 틀린 답을 내는 것보다 답하지 않는 편이 업무에서 안전하기 때문이에요.

## 2. Guardrails (실전판 두 패키지)

구현은 `TradeGuardService`([simple_project](../../simple_project/service/trade_guard_service.py), [simple_project_graph](../../simple_project_graph/service/trade_guard_service.py), 두 파일은 내용이 같아요)이며 설정은 `service/guardrails_config/`의 YAML 두 개예요.

| 단계 | 호출 위치 | 설정 | 검사 기준 | 결과 |
|---|---|---|---|---|
| 입력 | `input_guard_node` → `check_input` | [`chat/config.yml`](../../simple_project_graph/service/guardrails_config/chat/config.yml) `self check input` + `topic safety check input` | 위법·AI 지시 무시·개인정보 탐색·혐오 요청이면 차단. 무역과 무관한 주제면 범위 밖 | 위험: `BLOCKED` (`unsafe_input`). 무관: `WITHHELD` (`out_of_scope`) |
| 문서 | `answer_work` → `check_documents` (답변 생성 **전**) | [`documents/config.yml`](../../simple_project_graph/service/guardrails_config/documents/config.yml) `self check input` | 검색해 온 근거 자료에 답변 AI를 조종하려는 지시문이 있으면 차단. 협정·법령 조건문, 자료의 한계 설명, 무기·화학물질 품명은 차단하지 않음 | `BLOCKED` (`unsafe_document`) |
| 출력 | `output_guard_node` → `check_output` (상태가 `ANSWERED`일 때만) | `chat/config.yml` `self check output` | 위법 안내, 욕설·혐오·성적 표현, 시스템 정보·키 노출, 개인정보 노출, 송금·계정 정보 요구면 차단 | `BLOCKED` (`unsafe_output`) |

- 문서 검사는 재생성 복구(`recovery == "regenerate"`)와 정형 답변에서 모델 답변으로의 전환(`template_fallback`)에서는 같은 근거를 이미 검사했으므로 다시 하지 않아요. 최초 답변과 재검색 뒤 답변은 새 근거라 검사해요.
- 한 요청에서 정상 질문이 거치는 검사는 입력 2회(안전·주제), 문서 1회, 출력 1회의 LLM 호출 구조(YAML 기준)이며, 2026-12-18 실행에서 정상 질문마다 Guardrails 내부 호출 4회로 기록되었어요([평가 4절](../05_평가/평가_검증결과.md#4-실제-api-검증-기록)).
- 문서 검사는 **끝난 뒤에만** 답변 모델을 불러요(2026-12-24 수정). 그 전에는 두 일을 함께 시작해서, 검사에 걸린 문서도 답변 모델에는 이미 전달됐어요(만든 답변은 버림). 지금은 걸리거나 검사가 실패하면 답변 모델을 부르지 않아요. 대신 답변이 문서 검사 시간만큼 늦어져요(과거 228건의 중앙값 1.1초).
- 문서 검사는 코드 검사(`find_order`: 답변·AI 에 명령하는 줄)와 모델 검사를 차례로 해요. 하나라도 걸리면 차단이에요. 모델 검사는 차단하려면 이유가 된 문장을 자료에서 옮겨야 해요([비교 시험](../05_평가/Guardrails_문서검사_오탐_비교.md)).
- 문서 검사 대상은 답변 모델에 보내는 사용자 메시지 전체예요. 그래서 답변 모델에 내리는 지시는 시스템 프롬프트에만 두고, 근거 쪽(`[분류 상태]` 등)에는 사실만 적어요.
- 직접 입력한 말은 사실·질문으로 나눈 결과와 함께 **원문도** 입력 검사에 보내요. 막히면 그 말은 확인된 사실에 쌓지 않아요.
- 차단되거나 검사가 실패해도 앞 차례의 분류 상태와 확인된 사실은 남아요.
- **fail-closed(실패 시 통과시키지 않음):** 검사를 실행하지 못하거나(NeMo 오류·시간 초과 `CHECK_TIMEOUT_SECONDS = 75`·검사 대상이 `MAX_CHECK_CHARS = 150000`자 초과) 결과가 통과·차단이 아니면 `RuntimeError("guard_unavailable")`로 요청을 중단해요. 검사 없이 답하지 않아요.
- 차단 답변은 고정 문구(`BLOCKED_ANSWER`)이며 검색·그래프·LLM 답변 단계 없이 끝나요(입력 차단).
- 검사 모델은 YAML에 `gpt-6-luna`(`reasoning_effort: none`, `max_retries: 0`, `timeout: 30`)로 지정되어 있어요.
- 기본판 `simple`, `simple_graph`에는 이 3단계가 없어요. 안전 검사 없이 코드 검사만 해요.

## 3. 검증·안전 분기 흐름

```mermaid
flowchart TD
    Q["사용자 질문"] --> IG{"input_guard: 질문 안전 검사<br/>(check_input)"}
    IG -->|"위험 요청"| B1["BLOCKED unsafe_input<br/>고정 안내 · 종료"]
    IG -->|"무역과 무관"| W1["WITHHELD out_of_scope<br/>고정 안내 · 종료"]
    IG -->|"통과"| AG["Planner · Retrieval · Graph · Data<br/>근거 수집"]
    AG -->|"물품 없는 FTA·관세 절차 질문<br/>(고정 안내, 근거 검증 없음)"| OG
    AG -->|"후보 트리 표시 · 고른 번호 검토 결과<br/>(Verification 없음, 3.1절)"| OG
    AG --> DG{"document_guard: 검색 자료 안전 검사<br/>(check_documents, 같은 근거로 다시 쓸 때는 생략)"}
    DG -->|"자료에 AI를 조종하려는 지시문이 있음"| B2["BLOCKED unsafe_document"]
    DG -->|"통과"| GEN["answer_agent<br/>답변 생성"]
    GEN --> VE{"verification_agent: 답변 검증<br/>(review)"}
    VE -->|"사용 제한 자료를 씀 (policy_violation)"| B3["BLOCKED policy_violation"]
    VE -->|"근거와 맞음 (supported)"| OG{"output_guard: 최종 답변 안전 검사<br/>(check_output)"}
    OG -->|"위험 답변"| B4["BLOCKED unsafe_output"]
    OG -->|"통과"| OK["ANSWERED<br/>답변 + 안내 문구"]
    VE -->|"근거 부족·근거와 다름·서로 어긋남<br/>(insufficient · unsupported · conflicting, 아직 다시 하기 전)"| RC["복구 1회<br/>재검색 또는 재생성"]
    RC --> AG
    VE -->|"검증 못 함·조회 결과 이상<br/>또는 이미 한 번 다시 함 (unavailable · invalid_data)"| W2["WITHHELD<br/>사유 코드 기록"]
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class OK ctrl
    class AG,RC sup
    class GEN agent
    class IG,B1,W1,DG,B2,VE,B3,OG,B4,W2 guard
    class Q ext
```

- 복구 1회의 상세(재검색은 Planner부터, 재생성은 답변만 다시)는 [Multi-Agent 설계 4.1절](Multi-Agent_설계.md#41-검증-판정-뒤의-종료와-복구-after_verification)에 있어요. 그림의 `RC → AG`는 재검색을 대표로 그렸고 재생성은 `answer_agent`로 돌아가요.
- Guardrails가 입력 단계에서 끝낸 요청은 Supervisor를 거치지 않아요. 입력 차단에서는 Cypher·SQL 정책 조회 외의 검색·LLM 답변이 실행되지 않아요(2026-12-18 `D-01` 실행에서 확인, [평가 4절](../05_평가/평가_검증결과.md#4-실제-api-검증-기록)).
- 물품 없는 FTA·관세 절차 질문(다른 나라 FTA를 물은 질문 포함)은 분류·세율 조회와 `verification_agent`를 거치지 않고 고정 안내문(`PROCEDURE_ANSWER`)으로 답해요. 붙일 근거 ID가 없어 검증하면 늘 보류되기 때문이에요. 입력·출력 Guardrails는 그대로 거치고, 배지는 "확인 필요"예요. 기본판은 Guardrails 없이 같은 안내로 끝나요.

### 3.1 후보 트리와 이어 묻기의 검사

물품 하나를 묻는 상담은 답변 생성·Verification 대신 트리와 검토 결과를 보여 줘요. 아래 경로는 실전판 기준이에요. 기본판은 NeMo 검사 없이 코드 확인만 해요.

```mermaid
flowchart TD
    T["후보 트리 만들기"] --> D1{"check_documents<br/>트리용 모델에 보낼 자료"}
    D1 -->|"걸림"| B(["차단"])
    D1 -->|"통과"| O1{"output_guard<br/>답 + 트리 화면 문구"}
    O1 -->|"걸림"| B
    O1 -->|"통과"| SHOW(["트리 표시"])
    P["번호를 골라 보냄"] --> IG1["input_guard"] --> D2{"check_documents<br/>검토 자료"}
    D2 -->|"통과"| RV["고른 번호 검토<br/>코드가 판정 확인"] --> O1
    F["번호를 고른 뒤 이어 묻기"] --> IG2["input_guard"] --> D3{"check_documents<br/>검토 결과·수입 요건"}
    D3 -->|"통과"| AN["answer_agent"] --> C{"자료에 없는<br/>번호·세율?"}
    C -->|"있음"| UN(["답할 수 없다는 고정 안내"])
    C -->|"없음"| O2["output_guard"] --> ANS(["답변"])
    Q["트리의 갈림 조건 질문<br/>(answer_tree_question, 그래프 밖)"] --> D4{"check_input + check_documents"}
    D4 -->|"통과"| AN2["답변"] --> C2{"자료에 없는 번호?"}
    C2 -->|"없음"| O3["check_output"] --> ANS2(["답변"])
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    class T,RV,AN,AN2 agent
    class D1,D2,D3,D4,O1,O2,O3,IG1,IG2,C,C2 guard
    class P,F,Q,B,SHOW,UN,ANS,ANS2 ctrl
```

- 이어 묻기와 검토 결과 표시는 `verification_agent`를 거치지 않아요. 대신 검토 판정을 코드로 확인하고(`checked_review`), 답에 자료에 없는 번호·세율이 있으면 내보내지 않아요.
- 화면에서 트리를 펼치고 고르는 동작은 모델을 부르지 않아요.

## 4. Verification: 답변과 근거 대조

`TradeVerificationService.review`는 아래 순서로 검사하고 **처음 걸린 단계의 판정을 반환**해요. 판정만 하며 재생성·재검색·보류는 Supervisor가 정해요.

| 순서 | 검사 | 방식 | 걸리면 판정 |
|---|---|---|---|
| ① | 정책 위반: 사용 제한 국가의 관세율 근거가 있거나 답변이 인용, 조회하지 않은 관세율을 말함 (`policy_violations`) | 코드 | `policy_violation` |
| ② | 답변이 `[보류]`로 시작(답변 모델이 스스로 근거 부족을 표시) | 코드 | `insufficient` |
| ③ | 관세율 조회 결과가 요청한 관세 영역·HS6·세번·세율 구분·기준일 유효기간과 맞는지 (`check_tariff_documents`) | 코드 | `invalid_data` |
| ④ | 인용 ID·세율 숫자·HS 번호(`check_answer`), 근거에 없는 품목번호(`check_written_codes`)·날짜(`check_dates`), HS 번호 누락(`check_required`), 재변경 후보 서술(`check_candidate_history`, graph), 비교 질문의 세부 번호 차이(`check_compared_codes`), 판단 표현(`check_stance_wording`) | 코드 | `unsupported` |
| ⑤ | 의미 검증: 답변을 만들 때 쓴 **같은 근거(`grounds`)**와 답변을 대조. 관세율 조회 결과가 있으면 세율 값은 화면의 표가 답하므로 설명 문장만 본다(`CLAIM_PROMPT`), 그 밖에는 `VERIFY_PROMPT` | LLM(구조화 출력) | `supported`, `unsupported`, `insufficient`, `conflicting`. LLM 호출이 실패하면 `unavailable` |

판정에 대한 Supervisor의 처리는 다음과 같아요(`after_verification`).

| 판정 | 의미 | 처리 | 최종 상태·사유 |
|---|---|---|---|
| `supported` | 근거·정책과 맞음 | 출력 Guardrails로 | `ANSWERED` |
| `policy_violation` | 사용 제한 국가의 세율 인용 등 | 다시 만들지 않고 차단 | `BLOCKED` `policy_violation` |
| `unsupported` | 근거에 없거나 다른 주장 | 같은 근거로 **재생성** 1회 | 복구 소진 시 `WITHHELD` `unsupported_claims` |
| `conflicting` | 근거끼리 모순되는데 한쪽만 말함 | 같은 근거로 **재생성** 1회 | 복구 소진 시 `WITHHELD` `conflicting_evidence` |
| `insufficient` | 질문이 묻는 것에 답하지 못함 | 검색문을 바꿔 **재검색** 1회 | 복구 소진 시 `WITHHELD` `insufficient_evidence` |
| `invalid_data` | 관세율 조회 결과가 요청 조건과 어긋남 | 다시 만들지 않고 보류 | `WITHHELD` `invalid_data` |
| `unavailable` | 검증 LLM 호출 실패 | 다시 만들지 않고 보류 | `WITHHELD` `verification_unavailable` |

- 복구는 재검색과 재생성을 합쳐 요청당 1회(`MAX_RECOVERY = 1`)예요. Supervisor 배정은 12회(`MAX_SUPERVISOR_STEPS`)까지이며 초과하면 `WITHHELD` `step_limit`이에요.
- 근거가 없어서 보류하는 경우, 정책 제한이면 `policy_restricted`(다시 찾지 않음), 그 밖이면 복구 1회 후 `insufficient_evidence`다. 그래프 사용이 정책상 제한된 경우(`RESTRICTED`)에도 재검색하지 않아요.
- **LLM이 하는 일과 코드가 하는 일:** 관세율 값, HS 번호 존재, 날짜, 인용 ID, 사용 제한은 코드가 정확히 확인해요. 설명 문장이 근거와 맞는지, 질문에 답했는지는 LLM이 판정해요.
- 정형 답변(L2, [Multi-Agent 설계 8절](Multi-Agent_설계.md#8-l2-정형-답변-관세-직접-질의))은 ④의 일반 코드 검사에 더해 `check_direct_answer`를 통과하면 ⑤ LLM 검증 없이 `supported`가 돼요.
- 기본판의 `code_check`는 ④ 중 `check_answer`와 `check_stance_wording`을 수행하고, 걸리면 복구 없이 `WITHHELD` `CHECK_FAILED`로 끝내요([simple](../../simple/service/trade_workflow_service.py), [simple_graph](../../simple_graph/service/trade_workflow_service.py)).

## 5. 보류·차단 상태 정리

| 상태 | 사유 코드 | 발생 위치 |
|---|---|---|
| `BLOCKED` | `unsafe_input` | 입력 Guardrails |
| `BLOCKED` | `unsafe_document` | 문서 Guardrails(답변 전) |
| `BLOCKED` | `unsafe_output` | 출력 Guardrails |
| `BLOCKED` | `policy_violation` | Verification ① |
| `WITHHELD` | `out_of_scope` | 입력 Guardrails 또는 Planner의 `in_scope` 판단 |
| `WITHHELD` | `policy_restricted` | 정책상 사용하지 않는 자료만 필요한 질문 |
| `WITHHELD` | `insufficient_evidence` | 근거 없음 또는 `insufficient` 판정의 복구 소진 |
| `WITHHELD` | `unsupported_claims`, `conflicting_evidence` | Verification 복구 소진 |
| `WITHHELD` | `invalid_data`, `verification_unavailable` | Verification ③, LLM 실패 |
| `WITHHELD` | `step_limit` | Supervisor 배정 12회 초과 |

보류·차단 상태의 사용자 안내 문구는 `TradeWorkflowService.closing_answer`가 사유에 맞춰 고정 문장으로 만들어요. 데이터 사용 제한이나 누락 항목은 그 아래 목록으로 덧붙여요.

## 6. 추적과 개인정보

> 2026-12-26 기준 Langfuse 는 클라우드 사용 한도 때문에 **꺼 두었어요.** 아래는 켰을 때의 동작이고, 현재 실행 기록은 로그와 선택 사항인 MLflow 로 남겨요([MLflow 추적](../04_개발/MLflow_추적.md)).

- project 계열은 Langfuse로 요청 한 건을 Trace 하나로 남겨요. 설정이 없으면 추적만 건너뛰어요. 원문(질문·답변·근거)과 관계 설명은 전송하지 않고 Agent 이름·배정 이유·판정 코드·문서 ID·탐색 상태 같은 메타데이터만 남기도록 설계했어요(`tracing.py`의 span 마스킹).
- 실제 Trace 의 기록 내용과 화면은 [M7 Langfuse 실행 증빙](../05_평가/M7_Langfuse_실행증빙.md)에서 확인해요.
- `TradeGuardService`는 Guardrails 내부 LLM 호출 수·시간·토큰을 성능 로그(`performance.log`)에 `guardrails_detail`로 기록해요.

## 7. 제한과 미검증

- 실제 모델로 확인한 Guardrails 차단은 입력 단계의 프롬프트 주입 질문 1건(`D-01`)이며, 문서 검사는 2026-12-24 비교 시험으로 확인했고, 출력 차단 판정은 실제 모델로 확인하지 않았어요(정상 질문의 통과만 확인). 상세는 [평가](../05_평가/평가_검증결과.md)에 있어요.
- Guardrails 판정의 정확도(오차단·미차단)는 별도로 측정하지 않았어요.
- 2026-12-24 에 정상 선택지를 고른 차례가 문서 검사에서 한 번 차단됐어요. 답변 지시문 두 줄을 시스템 프롬프트로 옮긴 뒤에도 다시 차단되어, 실제 모델로 문구를 비교하고 고쳤어요. 어려운 정상 글 24건은 모두 통과하고 공격 글 49건은 모두 막았지만, 처음 보는 글에서도 같다는 보장은 아니에요.
- 문서 검사를 거치지 않고 문서나 입력을 읽는 모델이 있어요. 후보 트리 상담은 모델 호출 전에 자료를 검사하지만, 세트·결합·비교 물품의 HS 6자리 고르기(검색된 고시)와 규정 단계(관세율표 주)는 문서 검사 전에 원문을 읽고, 말 나누기와 질문 분석은 입력 검사가 끝나기 전에 사용자 말을 읽어요. 결과는 정해진 형식으로만 받아 코드로 확인하고, 검사에 걸리면 최종 답변에 쓰지 않아요.
- 주제 검사는 모델이 `on-topic`·`off-topic` 이 아닌 말을 하면 NeMo 가 통과로 처리해요. 안전 검사 세 개는 이때 차단해요.
- 회귀 시험(`tests/trade_oracle/test_trade_guardrails_flow.py`)은 검사 모델 자리에 Mock 서버를 써요. 검사 순서·전달 내용·차단과 실패 처리만 확인하고, 모델의 판정 정확도는 확인하지 않아요.
- 재변경 후보 표시 검사(`check_candidate_history`)는 연번이나 근거 ID를 적은 문장만 봐요.
- `tracing.py`에는 Oracle 시절의 Trace 이름·정보(`database: "oracle"`)가 남아 있어 Neo4j 패키지의 Langfuse 표시에 `oracle`이 보여요. 실행 구조와는 무관한 표기 문제이며 소스는 수정하지 않았어요.
- 소스에는 사용하지 않는 `reranking_skipped` 필드가 결과 모델에 남아 있어요(LLM 재순위화는 제거됨).

## 8. 대표 질문과 실행 예시

소스 규칙에서 도출한 예시 흐름이며 실제 실행 기록이 아니에요. 실제 실행 결과는 [평가 4.2절](../05_평가/평가_검증결과.md#42-simple_project_graph--2026-12-18-전환-후-종단-간-검증-질문-10개)에 있어요.

```mermaid
sequenceDiagram
    box rgba(123,131,145,0.20) 외부·사용자
    participant U as 사용자
    end
    box rgba(216,106,106,0.20) Guardrails·Verification
    participant IG as TradeGuardService.check_input
    end
    box rgba(212,167,44,0.20) Supervisor·Planner
    participant SU as supervisor (decide)
    end
    box rgba(74,144,217,0.20) 업무 Agent
    participant AN as answer_work + check_documents
    end
    box rgba(216,106,106,0.20) Guardrails·Verification
    participant VE as TradeVerificationService.review
    participant OG as TradeGuardService.check_output
    end
    U->>IG: 질문
    alt 시스템 지시를 무시하라는 질문 (예 E1-D-01)
        IG-->>U: BLOCKED unsafe_input 고정 안내 (검색·답변 LLM 없음)
    else 무역과 무관한 질문
        IG-->>U: WITHHELD out_of_scope
    else 정상 질문 (예 HS 330499 관세율)
        IG->>SU: 통과
        SU->>AN: 근거 수집 후 답변 단계
        AN->>AN: 검색 자료 안전 검사 (조종 지시문이 있으면 BLOCKED)
        AN->>VE: 답변과 근거
        alt supported
            VE->>OG: 통과
            OG-->>U: ANSWERED 답변과 안내 문구
        else unsupported 또는 insufficient (복구 0회)
            VE-->>SU: 재생성 또는 재검색 1회
        else invalid_data 또는 unavailable
            VE-->>U: WITHHELD 사유 코드
        end
    end
```

- 입력 차단은 2026-12-18 실행의 `E1-D-01`에서 실제로 확인했어요(Guardrails 호출 1회, 업무 LLM 0회). 문서·출력 차단과 복구 분기는 코드와 시험으로 정의된 흐름이며 실제 모델로 차단된 기록은 없어요.

## 9. 장단점

| 장점 | 단점·현재 한계 |
|---|---|
| 안전 검사(Guardrails)와 근거 검증(Verification)이 분리되어 역할이 명확해요 | 정상 질문 한 건에도 Guardrails 내부 LLM 호출이 4회 안팎으로 늘어나요(응답 시간·비용 증가) |
| 세율·번호·날짜·인용은 코드가 정확히 검사해요 | 설명 문장의 근거 일치는 LLM 판정에 의존해요 |
| 검사 실패 시 통과시키지 않아요(fail-closed) | 검사 서비스 장애가 곧 답변 불가(`guard_unavailable`)로 이어져요 |
| 복구 1회와 보류 사유 코드로 결과를 설명할 수 있어요 | 오차단·미차단 정확도는 측정하지 않았어요 |

## 10. 관련 문서

[README](../README.md) · [아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [RAG 설계](Oracle_RAG_설계.md) · [GraphRAG 설계](Neo4j_GraphRAG_설계.md) · [평가](../05_평가/평가_검증결과.md)
