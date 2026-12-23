# 수입 요건(세관장 확인 대상) 원천 파일

- 출처: 공공데이터포털 [관세청_세관장확인대상물품(GW)](https://www.data.go.kr/data/15101589/openapi.do) (데이터 번호 15101589), 이용허락범위 **제한 없음**. 출처를 밝혀 쓰면 돼요.
- 받은 방법: `src/trade_compliance_assistant/tools/data_pipeline/collect_customs_confirm.py` 로 HS 10자리 하나씩 수입(`imexTpcd=2`) 요건을 조회했어요(2026-12-22 에 9,987개, 2026-12-23 에 남은 1,339개를 받아 11,326개 번호를 모두 조회).
- 파일: `items.jsonl`(응답 한 줄씩, 항목 이름 그대로), `checks.csv`(번호마다 조회 결과), `failed_and_zero.csv`(실패·요건 0건 번호), `manifest.json`(실행 기록), `samples/`(응답 원문 XML 일부), `probe/`(받는 방식을 정할 때 부른 응답과 결정 기록 `decision.md`).
- 이 폴더의 파일에는 API 인증키가 들어 있지 않아요(2026-12-22 확인). 키는 각자 PC 의 `.env` 에 `KCS_CONFIRM_ITEM_API_KEY` 로만 둬요.
- DB 적재: `tools/data_pipeline/load_customs_confirm.py` 와 `database/oracle/trade_compliance_assistant/150~154` 를 봐 주세요.
