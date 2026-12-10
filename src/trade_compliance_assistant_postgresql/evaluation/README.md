# 무역 업무 평가 모듈 (`trade_compliance_assistant_postgresql.evaluation`)

검색·답변 구현과 독립적인 평가 전용 패키지다. DB 조회와 답변 생성을 하지 않고 전달받은 레코드만 평가한다.
네 업무 패키지의 실행 결과는 `../tools/evaluate.py` 가 아래 입력 형식으로 바꿔 전달한다 (2026-12-10, `simple_project` 로 실제 연동 확인).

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

문서 ID 는 `종류:식별자` 형식을 권장한다(`HS:`, `OR:`, `TG:`, `CASE:`, `LAW:`). 종류별 검색 여부(`hit_by_kind`)를 계산하고
답변의 `[OR:R_KORUS_330499_1]` 형식 인용을 검증한다.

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
from trade_compliance_assistant_postgresql.evaluation import EvaluationConfig, EvaluationController

controller = EvaluationController(EvaluationConfig())          # 1단계: API 호출 없음
asyncio.run(controller.run_evaluation(records, Path("notebooks/runs/<새 실행 폴더>")))
```

2~4단계는 `uv sync --extra evaluation` 후 평가기를 직접 만들어 주입하고 `include_ragas` / `include_judge` 를 켠다.
비용이 드는 실행이므로 사전에 승인한다.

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
**평가하지 않는다.** 필요한 것: 적재된 그래프와 문항별 정답 노드·경로.
레코드에 `graph` 키(`nodes`, `edges`, `paths`)를 담으면 `answers.jsonl` 에 그대로 보존되므로 이후 지표를 추가할 수 있다.
현재 비교는 두 방식이 공통으로 내는 문서 ID 순위와 답변 기준이다.

## 후속 과제

- 그래프 적재 후 그래프 패키지의 평가
- 무역 골든 데이터셋 확정. `research/` 의 PoC 질문 18개는 로컬 PoC 자료이며 정답 검토 후 사용
- 정답 노드·경로 정의, Judge 점수의 사람 검토와의 일치 확인
