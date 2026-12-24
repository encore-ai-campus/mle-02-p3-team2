# M7 Supervisor · Langfuse 실행 증빙

2026-12-24 에 **이미 남아 있던 Trace** 를 조회해 확인했어요. 새 실행, 유료 모델 호출, 소스 수정은 없어요.

## 1. 결과

| 확인 항목 | 결과 |
|---|---|
| Supervisor 실행 경로 | 배정마다 `supervisor` 관측이 남고 `step`·`next_agent`·`reason` 을 담아요. 검증 실패 때는 `recovery` 도 남아요 |
| Agent별 실행 시간 | Agent 관측의 시간과 `seconds` 메타데이터가 남고, 같은 요청의 `performance.log` 값과 맞아요 |
| Guardrails | `input_guard`·`document_guard`·`output_guard` 가 `guard_passed` 로 남아요. 차단 요청은 `guard_passed: false` 예요 |
| Verification | `verification_agent` 에 `verdict`(`supported`/`unsupported`)가 남아요 |
| 원문 전송 | 확인한 5건 모두 입력·출력이 비어 있어요 |
| 오류 수준 관측 | 확인한 5건 모두 0건이에요 |

## 2. 확인한 Trace

| 구분 | 패키지 | 실행 시각 | Trace ID | 흐름과 결과 |
|---|---|---|---|---|
| 검증 실패 후 재생성 | `simple_project_graph` | 12-21 13:50 | `d99dbc1546fdf2137c5e73679d277a68` | Supervisor 9단계, `unsupported` → `regenerate` → `supported`, `ANSWERED` |
| 재생성 후 답변 | `simple_project_graph` | 12-24 09:59 | `0a0113fe4b9c3f8fbb99342840b877bf` | Supervisor 9단계, `ANSWERED` |
| 검증 보류 | `simple_project_graph` | 12-23 16:12 | `9712324984bec8785f2802d4a3ecadc7` | `unsupported` 두 번, `WITHHELD` |
| 입력 차단 | `simple_project_graph` | 12-23 17:39 | `b043126cf856813298f18765d2086a24` | `self check input` 차단, Agent 실행 없이 `BLOCKED` |
| Oracle RAG 정상 | `simple_project` | 12-23 14:28 | `6b15d827ab6b9d34ca1a1f4977aa5a0d` | Supervisor 7단계, `supported`, `ANSWERED` |

## 3. 화면

### 3.1 Supervisor 경로와 단계별 시간

Trace `d99dbc15…`, 전체 24.96초. 입력 검사 → Planner → Retrieval → Rule → Data → Answer(문서 검사) → Verification → 재생성 → Verification → 출력 검사 순서예요.

![Langfuse 타임라인](M7_Langfuse_타임라인.png)

| 단계 | 시간(초) |
|---|---|
| input_guard | 2.10 |
| planner | 3.58 |
| retrieval_agent | 0.93 |
| rule_agent | 6.50 |
| data_agent | 0.51 |
| answer_agent | 3.85 → 2.47 (재생성) |
| verification_agent | 2.27 → 1.22 |
| output_guard | 0.96 |

`document_guard` 는 `answer_agent` 안에서 실행돼요.

### 3.2 검증 판정

![검증 판정 unsupported](M7_Langfuse_검증판정.png)

### 3.3 입력 차단

![입력 Guardrails 차단](M7_Langfuse_입력차단.png)

## 4. 다시 확인하는 방법

- 화면: Langfuse 프로젝트의 Tracing 에서 Trace ID 로 열고 Timeline 보기를 선택해요. 접속 권한이 필요해요.
- API: `GET /api/public/v2/observations?traceId=<ID>&fields=core,basic,time,io,metadata`. 예전 `GET /api/public/traces/{id}` 는 Langfuse Cloud 에서 2026-11-16 에 없어져 410 을 돌려줘요. 410 은 Trace 가 지워졌다는 뜻이 아니에요.
- Trace ID 는 `logs/trade_compliance_assistant/<패키지>/` 의 `performance.log`·`trace.jsonl` 에 있어요 (Git 제외).

## 5. 한계

- **Graph Agent 경로의 증빙은 없어요.** 확인한 `simple_project_graph` 성능 로그에 `graph_agent` 가 배정된 실행이 없어요. 이 경로의 Langfuse 기록은 확인하지 못했어요.
- `simple_project_graph` 의 Trace 이름과 메타데이터에 `oracle` 이 보여요. 공유 파일 `tracing.py` 의 표기 문제이며 실행은 Neo4j 예요.
- 질문 원문을 보내지 않으므로 화면만으로는 어떤 질문인지 알 수 없어요. `request_id` 로 로컬 로그와 연결해요.
- 여기의 시간은 해당 실행 한 번의 값이에요. 성능 평균이 아니에요.
