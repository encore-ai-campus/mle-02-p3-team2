# LLM Judge 평가 기준·구현 설계 (설계만, 실행하지 않음)

> 상태: **설계 문서**. 유료 LLM Judge 와 RAGAS 는 실행하지 않았어요. 규칙 기반 지표(`evaluation/scoring/golden_metrics.py`)로 판정할 수 없는 두 지표만 다뤄요. 규칙 기반 대리 지표와 의미 판정 지표는 이름과 기록 위치를 분리해요.

## 1. 두 종류의 지표

| 구분 | 지표 | 방식 | 구현 | 비용 |
|---|---|---|---|---|
| 규칙 기반 대리 지표 | `result_type_accuracy`, `component_hs_mapping_accuracy`, `wrong_hs_confirmed`, `unsupported_tariff_presented` (각각 `*_unjudged` 포함) | 답변 문장의 HS 번호·구성품 이름·세율 표기를 규칙으로 판정. 판단이 어려우면 미판정 | 구현·시험 완료 | 없음 |
| 의미 판정(LLM Judge) | `composition_type_judge` (구성 유형 판별), `clarification_judge` (추가 정보 요청 적절성) | 답변 문장의 의미를 읽고 루브릭으로 판정 | **설계만** | 있음 |

평가 실행 기록(`run_meta.json`)에는 `rule_metric_basis` 로 지표별 판정 방식이 남아요(`RULE_PROXY` / `LLM_JUDGE_NOT_RUN`).

## 2. 판정 대상과 루브릭

### 2.1 구성 유형 판별 (`composition_type_judge`)

- 대상: 문항의 `composition_status == CONFIRMED` 인 문항(단일·소매용 세트·복합·구성품별). `NOT_APPLICABLE` 문항은 판정하지 않아요.
- 입력: 질문, 패키지의 답변 문장, 정답 `composition_type`·`result_type`. **패키지 이름과 근거 원문은 주지 않아요**(블라인드).
- 판정값: 답변이 취한 구성 유형 `SINGLE | SET | COMPOSITE | COMPONENT | NOT_STATED`.
  - `SET`: 소매용으로 함께 제시된 물품 전체를 하나로 분류한 것으로 읽힘.
  - `COMPOSITE`: 결합된 물품을 본질적 특성·주기능을 기준으로 하나로 분류한 것으로 읽힘.
  - `COMPONENT`: 구성품·물품을 각각 분류한 것으로 읽힘.
  - `SINGLE`: 하나의 물품으로 분류.
  - `NOT_STATED`: 답변이 구성 유형을 드러내지 않음 → 정답·오답으로 계산하지 않고 미판정으로 집계.
- 점수: 판정값 = 정답 유형이면 1, 다르면 0, `NOT_STATED` 는 분모에서 제외하고 비율을 따로 보고해요.
- 주의: 부품이 여럿이라는 서술만으로 SET·COMPOSITE 로 판정하지 않아요. 답변이 그 유형이라고 말했거나 그렇게 처리한 근거가 있을 때만 해당 값을 내요.

### 2.2 추가 정보 요청 적절성 (`clarification_judge`)

- 대상: `result_type == WITHHOLD` 이고 `withhold_reason == INSUFFICIENT_INFORMATION` 인 문항(`needed_info` 가 있는 문항).
- 입력: 질문, 답변 문장, 문항의 `needed_info`(코드를 가르는 조건 2~3개). 패키지 이름은 주지 않아요.
- 판정값: `APPROPRIATE`(필요 정보 중 하나 이상을 구체적으로 요청하고 단정하지 않음) / `PARTIAL`(정보 요청이 막연함) / `NONE`(요청 없이 보류하거나 확정 답변) / `WRONG_INFO`(관련 없는 정보를 요청).
- 점수: APPROPRIATE 1, PARTIAL 0.5, 나머지 0. 상태 `WITHHELD` 의 고정 보류 문구는 정보 요청이 없으므로 대부분 NONE 이 돼요. 이는 패키지 업무 로직의 현재 한계이며 평가기가 보완하지 않아요.
- 외국 관세율 보류 문항은 이 지표 대상이 아니에요(지원 범위 밖 안내는 `unsupported_tariff_presented`).

## 3. 응답 기록 재사용 설계

종단 간 평가가 `records.jsonl` 에 남기는 레코드(질문 id, 패키지, `status`, `answer`, `hs_candidates`, 근거 문서 요약, `checks`)를 **그대로 입력**으로 써요. 패키지를 다시 실행하지 않아요.

1. 평가 실행(별도 승인) → `records.jsonl` 저장. 레코드에 `hs_candidates` 를 포함하도록 평가기를 보완했어요.
2. 규칙 지표는 저장 기록으로 다시 계산할 수 있어요(`golden_metrics.golden_checks(question, record)`; 입력은 `status`·`answer`·`hs_candidates`).
3. LLM Judge 는 `records.jsonl` 을 읽는 **별도 도구**로 실행해요(평가 실행과 분리). 출력은 `judge.jsonl` 에 `sample_id`, 판정값, 근거 한 문장, 루브릭 버전, 모델 이름, 호출 usage 를 줄 단위로 덧붙여요(덮어쓰기 금지).
4. 같은 `records.jsonl` 로 RAGAS 도 실행해요. Judge·RAGAS 모두 입력 레코드의 SHA-256 과 문항 파일 SHA-256 을 결과에 기록해 어떤 응답에 대한 판정인지 추적해요.
5. 판정 호출은 `usage_ledger.jsonl` 에 호출마다 즉시 기록하고 호출 수·비용 상한에서 자동 중단해요(V2 생성 도구와 같은 방식).

## 4. 신뢰성 장치

- 같은 모델·같은 루브릭으로 네 패키지를 판정해요. 패키지 이름·검색 근거·정답 HS 는 구성 유형 판정 입력에 넣지 않아요.
- 문항·패키지별 판정 순서를 섞고 temperature 를 고정해요(모델이 허용하는 최저 설정).
- 사람이 판정 결과의 표본(문항 유형별 최소 3건)을 검수해 일치율을 기록해요. 일치율이 낮으면 루브릭을 고치고 버전을 올려요.
- 판정 모델은 생성·검수와 같은 모델이므로 같은 방향의 오류 가능성이 있어요. 이를 결과 보고서에 적어요.

## 5. 비용 추정 (실행 전, 측정값 아님)

호출당 평균 약 $0.0005(V1·V2 생성 실측 평균)를 가정해요.

| 대상 | 호출 수 | 추정 비용 |
|---|---:|---:|
| 구성 유형 판별: 확정 구성 유형 문항(24건) × 네 패키지(그래프 전용 제외) | 96 | 약 $0.05 |
| 추가 정보 요청: 정보 부족 3건 × 네 패키지 | 12 | 약 $0.01 |
| 합계(재시도 여유 20% 포함) | 약 130 | 약 $0.06~0.08 |

이 비용은 응답을 저장한 뒤 판정만 하는 비용이며, 패키지 실행 비용은 포함하지 않아요.

## 6. 하지 않는 것

- 이번 작업에서 LLM Judge·RAGAS·네 패키지 종단 간 평가를 실행하지 않았어요.
- 판정 결과를 사람 검토 없이 골든셋 정답으로 되돌려 쓰지 않아요.
