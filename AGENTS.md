# AGENTS.md

이 저장소에서 AI 코딩 에이전트(Codex 등)가 작업할 때 지키는 규칙이에요.

## 네 패키지 공통 파일 규칙

`src/trade_compliance_assistant/` 의 네 패키지에 적용해요. 아래 경로는 이 폴더 기준이고, 명령은 저장소 루트에서 실행해요.

1. 네 패키지(`simple` / `simple_graph` / `simple_project` / `simple_project_graph`)는 실행할 때 서로 독립이에요. 서로 import 하지 않아요.
2. 공통 파일(`scripts/sync_packages_list.txt` 목록)은 `simple_project_graph` 에서만 고치고, `scripts/sync_packages.py` 로 나머지 패키지에 복사해요(파일마다 복사할 패키지는 목록에 적혀 있어요). 다른 패키지의 공통 파일을 직접 고치지 않아요.
3. 목록에 없는 파일(RDB/그래프, simple/project 차이, `simple`·`simple_graph` 답변 규칙 등)은 패키지마다 일부러 달라요. 맞추지 않아요.
4. 커밋 전에 복사 확인(`--check`)과 고정 문구 비교 시험을 꼭 돌려요.
5. 실제 모델 회귀 실행기는 `evaluation/runners/regression_check.py` 예요. 실제 모델 실행(`--execute`)은 유료라 사용자가 말할 때만 돌려요. `--execute` 가 없으면 미리보기만 해요.
6. 자세한 목록과 이유는 `docs/04_개발/패키지_공통파일_목록.md` 를 봐요.

```bash
uv run python src/trade_compliance_assistant/scripts/sync_packages.py          # 복사
uv run python src/trade_compliance_assistant/scripts/sync_packages.py --check  # 다른 파일만 알림
PYTHONPATH=src uv run pytest tests/trade_oracle/test_trade_sync_packages.py -q  # 복사 확인 + 고정 문구 비교
uv run python -m trade_compliance_assistant.evaluation.runners.regression_check --execute  # 유료, 네 패키지는 --package all
```

## API 키 문자열 금지

- 소스·시험·문서에 실제 키는 물론 **가짜 API 키도 쓰지 않아요.** `sk-` 로 시작하는 값처럼 실제 키와 비슷한 문자열은 보안 검사에 걸려요.
- 문자열을 나누거나 합치거나 인코딩해서 검사를 피하지 않아요.
- 키 자리에 값이 필요하면 `"unused"` 처럼 키 형식이 아닌 값을 써요. 키 모양 문자열이 있어야만 되는 시험은 만들지 않아요.
