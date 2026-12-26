# MLflow 추적 (선택 기능)

개발과 평가의 기본 기록 도구예요(Langfuse Cloud 사용량 제한, 2026-12-25). 코드에서는 선택 기능이라 `.env` 에 설정한 PC 에서만 켜져요. 그동안의 [Langfuse 실행 증빙](../05_평가/M7_Langfuse_실행증빙.md)은 그대로 보존해요.

## 켜고 끄기

| 모드 | `LANGFUSE_TRACING_ENABLED` | `TRADE_MLFLOW_ENABLED` |
|---|---|---|
| MLflow 만 (개발·평가) | false | true |
| Langfuse 만 (발표에서 필요할 때) | true | false |
| 둘 다 | true | true |
| 모두 끔 | false | false |

- 접속 정보는 `.env` 에만 넣어요: 서버 주소 `MLFLOW_TRACKING_URI`, 필요하면 접속 키 `MLFLOW_TRACKING_TOKEN`. 코드와 문서에는 기본 주소가 없고, 주소가 비면 기록하지 않아요.
- SSH 터널로 접속하면 터널을 먼저 열고 주소에 `http://localhost:<터널 포트>` 를 적어요.
- 화면의 Trace 링크는 `MLFLOW_UI_URL` 이 있을 때만 보여요.
- 기록할 곳은 `MLFLOW_EXPERIMENT_NAME`(기본 `무역 - Agent 실행 및 오류 분석`)이에요.
- 모든 기록은 `safe_mlflow.py` 가 마스킹한 뒤 보내요. MLflow 3.18.1 에서만 확인해서, 다른 버전이면 기록을 켜지 않아요.
- `performance.log`, `trace.jsonl`, 상세 로그, SQL·Cypher 재현 로그는 네 모드 모두에서 그대로 남아요.
- 서버에 연결하지 못하면 MLflow 만 끄고 상담은 계속해요.

## 기록을 나눠 두는 곳

| Experiment | 담는 것 |
|---|---|
| `무역 - Agent 실행 및 오류 분석` | 화면 상담과 평가 실행의 단계별 기록(Trace) |
| `무역 - 정확도 및 RAGAS 평가` | 평가 회차의 점수와 문항별 표(Run) |
| `무역 - 자동화 및 회귀 시험` | 자동 시험을 돌릴 때마다 통과·실패 수, 시간, 파일별 결과(Run). 실제 모델을 부르는 시험은 단계별 기록(Trace)도 남겨요 |

2026-12-26 에 영문 이름(`trade-graphrag-dev`·`-eval`·`-test`)을 한글로 바꿨어요. Experiment 번호와 링크는 그대로예요. `.env` 에 옛 이름이 남아 있으면 영문 Experiment 가 새로 생기니 함께 바꿔 주세요. 이름에 띄어쓰기가 있어 큰따옴표로 감싸요.

## 적용 범위

네 패키지 모두 요청, Supervisor, Agent, DB 조회(Oracle 또는 Neo4j), 임베딩, LLM 호출, 가지 질문을 기록해요. Guardrails 는 `simple_project`·`simple_project_graph` 에만 있어요. 이어 묻는 상담은 한 Session 으로 묶여요.

자동 추적은 쓰지 않아요. 지금 쓰는 LangGraph 1.2.24 와 OpenAI 3.3.0 이 MLflow 3.18.1 의 지원 범위 밖이라, 기존 추적 표시와 시간 기록에 직접 붙였어요.

## 보내는 것과 보내지 않는 것

- 보냄: 단계 이름, 시간, 토큰, 개수, 판정, 의도, 후보 번호, 모델 이름, 근거 ID, Git 커밋과 브랜치.
- 보내지 않음: 질문, 답변, 프롬프트, SQL·Cypher, 예외 메시지, PC 사용자 이름, 파일 경로, 저장소 주소.

## 확인한 것 (2026-12-25)

- 네 모드에서 기록 수가 맞고 겹치지 않았어요. Langfuse 는 실제 서버로 보내지 않고 SDK 가 만든 기록만 셌어요.
- 기록 도중 서버 연결을 끊어도 요청은 끝났어요. 25구간 요청의 시간은 중앙값 0.7ms 에서 3.9ms 로 늘었어요. 끝날 때 밀린 기록을 보내려고 25초쯤 기다릴 수 있어요.
- 실제 상담 3건(요청 5개)에서 구간의 위아래 관계, 토큰, Session 이 맞았어요.
- MLflow 화면에서 Run 9개 비교, 문항별 표, 상담 Trace 의 구간을 확인했어요.
- 확인하지 않은 것: 실제 Langfuse 서버와 동시 전송, 로컬 LLM 의 토큰 기록.

## 끝난 평가 결과 등록 (`무역 - 정확도 및 RAGAS 평가`)

모델과 DB 를 부르지 않고, 저장된 결과의 지표와 문항별 표만 올려요. `--execute` 가 없으면 목록만 보여 줘요.

```bash
uv run python -m trade_compliance_assistant.evaluation.runners.mlflow_import --execute
```

| 종류 (`eval_type`) | Run | 내용 |
|---|---|---|
| `tree_consult` | 15 | 트리 상담 1~9회차. 조정용·전체·확인용을 따로 (10~14회차는 추가로 등록) |
| `tree_performance` | 9 | 회차별 응답 시간, LLM·DB 호출, 토큰 |
| `intent` | 16 | 의도 분석 (74문항, 150문항 전·후) |
| `ragas_multi_turn`, `tree_answer_judge` | 3, 4 | RAGAS 0·1차, 트리 답변 채점 |
| `guard_model`, `consult_dialogue` | 4, 3 | Guardrails 모델 비교, 상담형 1~3차 |
| `search_speed`, `matching_hits_speed`, `fulltext_variant` | 6, 4, 6 | 검색 속도와 전문 검색 비교 |

- **비교는 `compare_group` 태그가 같은 Run 끼리만 해요.** 문항, 정답, 모델, 실행 횟수가 같으면 같은 값이에요. 회차마다 실행한 단계가 달라 빈 지표가 있어요.
- `kept=git` 은 원본이 저장소에 있는 것, `kept=local` 은 집계값과 해시만 올린 PC 로그예요.
- `valid=false` 는 쓰지 않는 기록이에요. `caution` 에 읽을 때 조심할 점을 적었어요.
- 원본 해시가 같으면 다시 실행해도 등록하지 않아요. 원본이 바뀌면 새 Run 으로 쌓여요.
- 평가할 때의 코드 커밋과 프롬프트 버전은 남아 있지 않아 "기록 없음"으로 적었어요. `result_commit` 은 결과 파일을 저장한 커밋이에요.
- 과거 기록의 Trace 는 만들지 않았어요.

## 남은 일

- 앞으로 실행할 RAGAS 결과의 등록 (지금 도구는 위 표의 과거 결과만 읽어요)
- MLflow 서버 자동 백업 (별도 작업)

시험: `uv run pytest tests/trade_oracle/test_trade_mlflow_import.py -q`. 추적 시험은 `uv run pytest tests/trade_oracle/test_trade_mlflow_trace.py -q`. 실제 서버 기록까지 보려면 `TRADE_MLFLOW_SMOKE=1` 을 붙여요 (`trade-graphrag-smoke` 에 남음).
