# 트리 상담 골든셋과 평가

후보 트리에서 번호를 고르고 가지 질문을 하는 상담을 재는 문항이에요. **정답과 질문 말투는 AI 초안이며 사람 검토 전이에요.**

| 버전 | 내용 |
|---|---|
| v1 | 90문항. 이 가운데 20문항(조정용 10, 확인용 10)에 '다 몰라요', 사실을 알려 준 뒤 다시 찾기, 가지 질문이 있음 |
| v2 | 그럴듯하지만 틀린 번호와, 첫 질문만으로는 알 수 없는 문항 표시를 추가 |
| v3 | 20문항에 단계별 이어 묻기 4단계(호, 사실, 소호·세번, 되돌아가기)를 추가. 정답은 v2 와 같음 |

확인용 10문항은 고치면서 보지 않고 중간과 마지막에만 재요.

```bash
B=trade_compliance_assistant
uv run python -m $B.evaluation.runners.tree_eval                                  # 미리보기, --execute 면 실제 실행(안전 검사·임베딩은 유료)
uv run python -m $B.evaluation.scoring.tree_score <기록.jsonl> --save              # 규칙 지표와 RAGAS 요약
uv run python -m $B.evaluation.scoring.tree_answer_judge 1회차=<기록.jsonl>        # 확인 안내·비교 설명·단정 금지·없는 번호, --execute 면 채점
uv run python -m $B.evaluation.runners.guard_model_compare --documents <기록.jsonl> # 안전 검사 모델 비교 미리보기 (아직 실행 전)
```

결과는 `evaluation/results/<날짜>_트리_*` 에 회차마다 새로 쌓여요. 답변과 채점은 로컬 LLM 이라 서비스 기본 모델(OpenAI)의 점수가 아니에요.
같은 코드로 다시 재도 10문항 가운데 1문항쯤 달라져서, 1문항 차이는 나아졌다고 보지 않아요.
