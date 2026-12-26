# 한국 수입 품목분류·관세율 평가 모듈 (`trade_compliance_assistant.evaluation`)

한국 수입 품목분류·관세율 프로젝트의 RAGAS·골든셋 평가 코드와 결과를 모은 폴더예요.

## 구조

| 위치 | 담는 것 |
|---|---|
| `judge_llm.py` | 채점 모델을 만드는 한 곳 |
| `scoring/` | 검색·인용·RAGAS 지표(`evaluation_service.py`), LLM Judge, 골든셋 규칙 지표, 채점 문맥(`golden_evidence.py`) |
| `runners/` | 골든셋 평가(`evaluate.py`), 여러 단계 대화 평가(`golden_e2e_check.py`), 결과 파일 작성(`golden_dialogue_report.py`), 점검 문서 질문으로 회귀 확인(`regression_check.py`) |
| `notebooks/` | 채점 LLM 연결·채점 시험 Notebook 01~04, Hyemi API 구조화 출력(05)·Thinking(06) 검증, MTP 적용 전후 `simple_project_graph` 성능 시험(07, 기본은 미실행) |
| `results/` | 실행 결과 `<날짜>_<N>차_<패키지>_<채점모델>/` 와 [RAGAS 실행 기록](results/RAGAS_실행기록.md) |
| `dashboard/` | 화면의 "실험 및 평가 결과"가 읽는 집계 파일과 [갱신 방법](dashboard/README.md) |
| `evaluation_controller.py`, `config.py` | 평가 순서와 설정 |

`scoring/` 과 Controller 는 DB 조회와 답변 생성을 하지 않고 전달받은 레코드만 평가해요. 업무 패키지를 실행하는 것은 `runners/` 뿐이에요.
서비스 코드는 이 폴더를 import 하지 않아요.

골든셋 원본은 [docs/05_평가/골든셋](../docs/05_평가/골든셋/README.md), 평가 설명은 [여러 단계 평가 실행](../docs/05_평가/여러_단계_평가_실행.md),
발표용 요약은 [발표용 평가 요약](../docs/05_평가/발표용_평가_요약.md)에 있어요. 골든셋을 만드는 도구는 `../tools/golden_dataset_*` 예요.

## 실행 명령

저장소 루트에서 실행해요. 모두 기본은 계획·미리보기만 해서 비용이 없어요.

```bash
# 골든셋 평가 (실행하려면 --run, RAGAS 추가는 --ragas. 유료)
uv run python -m trade_compliance_assistant.evaluation.runners.evaluate

# 여러 단계 대화 평가 (실행하려면 --execute. 유료)
uv run python -m trade_compliance_assistant.evaluation.runners.golden_e2e_check --package simple_graph --ids G01,M01,U01

# 회귀 확인: 화면·가드레일 점검 세트와 대표 질문 (실행하려면 --execute, 네 패키지는 --package all. 유료)
uv run python -m trade_compliance_assistant.evaluation.runners.regression_check
```

## 회귀 확인 (`regression_check.py`)

코드를 고친 뒤 [화면 점검 세트](../docs/05_평가/화면_점검_세트.md)·[가드레일 점검 세트](../docs/05_평가/가드레일_점검_세트.md)·[대표 질문](../docs/05_평가/발표_대표질문.md)을 한 번에 다시 돌려 보는 실행기예요. 질문과 기대값은 세 문서에서 읽으므로 문서만 고치면 돼요.

- 문항마다 첫 답변 한 번만 봐요. 번호의 "일치"는 후보 안에 정답이 있다는 뜻이에요.
- 갈래(분류 흐름·차단·범위 안내·절차 안내), 6자리·10자리 후보, 세율 줄 문구, 배지, 시간을 md·csv 로 남기고 기대값과 견줘요. 답변이 보류되거나 오류가 나면 갈래에 "답변 보류"·"오류"로 적어요.
- 수출·다른 나라 질문은 품목을 분류하면서 세율만 안내하므로 갈래는 "분류 흐름"이고, 세율 줄 문구로 안내를 확인해요.
- 결과는 `results/<YYYYMMDD>_회귀_<N>차_<패키지>/` 에 쌓여요. 여러 패키지를 돌리면 다른 줄만 모은 `..._패키지비교/` 도 생겨요. 회차는 골든셋 평가와 따로 세요.
- 아직 실제 모델로 돌린 적은 없어요. 가짜 응답으로 동작만 확인했어요(2026-12-23).

## 로컬 LLM 평가와 검색 비교

```bash
# 트리 상담 평가를 로컬 LLM 으로만 실행. 임베딩이 아닌 OpenAI 호출은 막고 모델 서버 오류가 나면 멈춤. 인자는 tree_eval 과 같음
uv run python -m trade_compliance_assistant.evaluation.runners.tree_eval_local --version v3 --group 확인용 --execute
# 벡터 단독과 키워드+벡터(RRF) 검색 비교. LLM 호출 없음, 유료는 질문 임베딩뿐
uv run python -m trade_compliance_assistant.evaluation.runners.search_compare --execute
```

두 결과는 `mlflow_import --execute` 로 등록해요. 모델별 호출 수·토큰은 원본 기록 옆 `*.usage.json` 에 남아요.

## 채점 모델 선택

이 절은 RAGAS 채점 LLM 이에요. 서비스 답변은 기본이 OpenAI API 이고 화면 사이드바에서만 로컬 LLM 으로 바꿀 수 있어요. 임베딩은 항상 OpenAI API 예요.

| 채점하는 곳 | 고르는 방법 | 기본값 |
|---|---|---|
| 화면의 답변 아래 **RAGAS 채점** | 버튼 위 **RAGAS 채점 LLM** (`OpenAI API`·`LOCAL LLM`) | OpenAI API |
| `evaluate.py`·`golden_e2e_check.py` | 환경변수 `TRADE_JUDGE_LLM=local` 또는 `openai` (그 밖의 값은 오류) | local |

- LOCAL LLM 은 `.env` 의 `HYEMI_API_KEY`·`HYEMI_BASE_URL`·`HYEMI_MODEL` 을 써요. 접속 값은 Git·로그에 남기지 않고 모델 이름만 결과에 남겨요.
- LOCAL LLM 조건: JSON_SCHEMA, 추론(Thinking) 끔, `temperature=0`, 동시 요청 최대 2건(프로세스 하나 기준), 요청 제한 시간 180초, 재질문 없음.
- 출력 한도(`max_tokens`)는 `.env` 의 `TRADE_LOCAL_JUDGE_MAX_TOKENS` 로 정해요. 비우면 4096이에요. 화면과 일괄 평가가 같은 값을 읽어요. 지금 서버는 1~4096만 받고 넘으면 400 을 돌려줘요(2026-12-24 확인). 서버 상한을 올린 뒤에 8192 로 바꾸세요. OpenAI 채점 설정(4096)은 따로예요.
- 채점 실패와 출력 잘림(`finish_reason=length`, 로컬 채점만)은 점수와 따로 세요. `ragas_run_counts.json`(`evaluate.py`), 결과 CSV 의 `ragas_error`·`ragas_truncated` 와 요약 md(`golden_e2e_check.py`), 화면 채점은 터미널 로그에 남아요.
- 다시 보내기: 일괄 평가는 429·503·연결 끊김에서 2번까지, 화면 채점은 OpenAI SDK 의 `max_retries=2` 를 써요.
- 채점 모델은 화면 점수 아래와 터미널 로그, `ragas*.jsonl`, `metadata.json`, 결과 CSV·요약 md·실행 기록에 남아요. 모델이 다른 점수끼리는 바로 비교하지 않아요.

## 결과 폴더

여러 단계 평가의 결과는 `results/<YYYYMMDD>_<N>차_<패키지>_<채점모델>/` 에 실행 시각이 붙은 파일로 쌓여요. 예: `20261224_1차_simple_graph_gemma`.

- `N` 은 그날의 회차예요. 같은 날짜의 차수 폴더 가운데 가장 큰 숫자에 1을 더하고, 없으면 1이에요. 패키지와 채점 모델이 달라도 하루의 회차는 하나로 세요.
- 한 번에 여러 패키지를 돌리면 모두 같은 회차 번호를 써요.
- 같은 이름의 폴더가 이미 있으면 덮어쓰지 않고 멈춰요.
- 실행이 끝나면 [RAGAS 실행 기록](results/RAGAS_실행기록.md)의 회차 표 맨 아래에 패키지마다 한 줄이 자동으로 더해져요. `바뀐 것` 칸은 비어 있으니 직접 채워요.

`evaluate.py` 의 실행별 산출물과 근거 본문이 든 원본 기록은 지금처럼 `logs/`(Git 제외)에 남아요.

## 입력 레코드

| 키 | 필수 | 설명 |
|---|---|---|
| `sample_id`, `question` | 필수 | 골든 문항 ID와 질문 |
| `pipeline` | 비교 시 | 패키지 이름 (`simple`, `simple_project` 등) |
| `rankings` | 검색 평가 | `{검색 방식: [문서 ID 순위]}`. 없으면 `missing_rankings` 로 기록, 빈 목록이면 0점 |
| `gold` | 검색 평가 | 정답 문서 ID. 비어 있으면 0점이 아니라 **평가 불가** |
| `retrieved` | 답변 평가 | 답변에 사용한 `[{"id", "text"}]`. GraphRAG 는 프롬프트에 넣은 관계 근거까지 `text` 에 포함 |
| `answer` | 답변 평가 | 검색 전용이면 생략 |
| `reference` | RAGAS 일부 | 기준 정답. 없으면 해당 지표는 `None` |
| `question_types` | Judge | `classification`, `tariff`, `origin`, `general` 중 해당하는 목록 |
| `answerable` | Judge | 자료로 답할 수 없는 문항이면 `False` |

문서 ID 는 `종류:식별자` 형식을 권장해요(`HS:`, `OR:`, `TG:`, `CASE:`, `LAW:`). 종류별 검색 여부(`hit_by_kind`)를 계산하고
답변의 `[OR:R_KORUS_330499_1]` 형식 인용을 검증해요.

## 단계별 사용

| 단계 | 내용 | 상태 |
|---|---|---|
| 1 | Hit Rate, MRR, Recall@1/3/5/10, 종류별 검색 여부, 입력·인용 검증 (API 없음) | 구현, 테스트 통과 |
| 2 | RAGAS: Answer Relevancy, Faithfulness, Answer Correctness, Context Recall (Context Precision 선택) | Faithfulness·Answer Relevancy 실제 호출 확인, 나머지는 Mock 검증만 |
| 3 | 무역 LLM Judge (아래 표) | 코드 구현, Mock 검증만 |
| 4 | `compare_pipelines()` 의 Simple RAG ↔ GraphRAG 비교, 위치·길이 편향 | 코드 구현, Mock 검증만 |
| 5 | 결과 분석과 Improvement Loop 연동 | 미구현 |

```python
import asyncio
from pathlib import Path
from trade_compliance_assistant.evaluation import EvaluationConfig, EvaluationController

controller = EvaluationController(EvaluationConfig())          # 1단계: API 호출 없음
asyncio.run(controller.run_evaluation(records, Path("notebooks/runs/<새 실행 폴더>")))
```

2~4단계는 `uv sync --extra evaluation` 후 평가기를 직접 만들어 주입하고 `include_ragas` / `include_judge` 를 켜요.
비용이 드는 실행이므로 사전에 승인해요.

## Judge 채점 항목 (1~5점, 항목별 근거 반환)

| 항목 | 적용 조건 |
|---|---|
| `hs_classification` | `question_types` 에 `classification` |
| `tariff_fta` | `tariff` |
| `origin_rule` | `origin` |
| `groundedness`, `relevance`, `completeness` | 항상 |
| `uncertainty` | `answerable=False` 이거나 검색 근거가 없음 |

## GraphRAG 평가 (미구현)

노드·관계 적절성, 경로 정확성, 1-hop·2-hop 결과, 품목·HS·협정·원산지 규정 관계, 탐색 결과의 답변 반영 여부는
**평가하지 않아요.** 필요한 것: 적재된 그래프와 문항별 정답 노드·경로.
레코드에 `graph` 키(`nodes`, `edges`, `paths`)를 담으면 `answers.jsonl` 에 그대로 보존되므로 이후 지표를 추가할 수 있어요.
현재 비교는 두 방식이 공통으로 내는 문서 ID 순위와 답변 기준이에요.

## 후속 과제

- 그래프 적재 후 그래프 패키지의 평가
- 무역 골든 데이터셋 확정. `research/` 의 PoC 질문 18개는 로컬 PoC 자료이며 정답 검토 후 사용
- 정답 노드·경로 정의, Judge 점수의 사람 검토와의 일치 확인
