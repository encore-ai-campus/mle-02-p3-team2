# Steam 평가 모듈 (`steam_game_recommender_postgresql.evaluation`)

my-project-archive 의 PostgreSQL `evaluation/`(커밋 `f1b118f`)을 가져온 참고 구현이다. DB 조회·답변 생성 없이 레코드만 평가한다.

```python
import asyncio
from pathlib import Path
from steam_game_recommender_postgresql.evaluation import EvaluationConfig, EvaluationController
from steam_game_recommender_postgresql.evaluation.record_adapter import to_record

# result 는 recommend_games() / recommend_graph_games() 반환값, case 는 골든 JSONL 한 줄이다.
records = [to_record(result, case, "simple_graph")]
asyncio.run(EvaluationController(EvaluationConfig()).run_evaluation(records, Path("notebooks/runs/<새 폴더>")))
```

- 레코드를 만드는 Controller 실행은 OpenAI 임베딩·재순위화(와 답변 생성) 비용이 든다. 평가 모듈은 호출하지 않는다.
- 두 방식을 비교할 때는 같은 골든 문항을 쓰고, `simple_graph` 는 `search_scope="evaluation"`(200게임)으로 실행한다.
- 1단계(검색 지표·인용)는 API 가 없다. RAGAS·Judge·`compare_pipelines()` 는 `uv sync --extra evaluation` 후 평가기를 주입한 경우만 실행한다.
- 아카이브와 다른 점: 정답 없는 문항은 NaN·0점이 아닌 `None`(평균 제외, 문항 수 기록), `rankings` 누락 기록,
  답변 없는 레코드 허용(검색 평가만), 필요한 입력이 빈 RAGAS 지표 생략, 문항 상한은 유료 평가에만 적용,
  파이프라인 비교 추가, `deepeval` 미설치 허용.
- Improvement Loop: `tools/improvement_loop` 의 검색 채점기와 통합 분석이 `simple_evaluation_service` 를 쓴다.
  RAGAS·Judge 점수를 루프에 반영하는 연동은 없다.
