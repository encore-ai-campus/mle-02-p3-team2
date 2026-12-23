# Simple 기준 모델 (RAG 비교 평가의 Baseline)

확정일 2026-12-16. 기준 코드는 커밋 `78abe51` 이에요. 추가 기능 개발은 보류하고, 비교 평가의 기준으로 둬요.

> 2026-12-21 갱신: 사용자 요청으로 `simple`·`simple_graph`에 규정 중심 선택식 분류(규정 단계 `rule_agent`, 대화형 화면)가 들어갔어요(아카이브 `main` `e900485`). 기본으로 켜져 있으므로, 이 문서의 기준 경로로 돌리려면 환경변수 `TRADE_RULE_NAVIGATION=0`을 둬요. 바뀐 흐름은 [simple LangGraph 요약 흐름도](../02_아키텍처/simple/simple_LangGraph_요약흐름도.md), 비교 방법은 [선택식 분류 PC 테스트 6절](../04_실행가이드/선택식_분류_PC_테스트.md#6-골든셋으로-비교하기-유료-api)에 있어요. 아래 내용은 확정일 기준 그대로 둬요.

## 1. 기능

단일 질문의 품목분류·관세 질의에 답해요. 진입점은 `simple/main.py`(CLI), `simple/view/streamlit_app.py`(화면)이며 둘 다 `controller.trade_controller.answer_trade_question()` 을 불러요.

```text
질문
 └ 질문 분석 (LLM, 구조화 출력)
    └ 데이터 사용 정책 읽기 → 지원하지 않는 자료는 제한 사유 기록
       └ 질문 임베딩
          └ 결정 사례·해석 규정 검색: Oracle VECTOR + 메모리 BM25 → RRF
             └ 구성품별 HS 후보 (검색한 사례·품명 안에서 LLM 선택)
                └ 관세율 SQL 조회
                   └ 답변 생성 (LLM) → 코드 검사(인용·수치) → 안내 문구 → 정책 재확인
```

## 2. 검색 방식

| 방식 | 사용 |
|---|---|
| SQL 정확 조회 | 관세율, 결정 사례·규정 문서, 품명 |
| Vector | Oracle `VECTOR_DISTANCE`, `text-embedding-3-small` 1536차원 |
| 키워드 | Kiwi 형태소 + BM25 (메모리) |
| 결합 | RRF. LLM 재순위화 없음 |
| Graph | 없음 |

## 3. 지원 데이터와 사용 정책

- 정책 정본은 `TCA_DATA_USAGE` (32건), 판정 코드는 `simple/data_usage_service.py` 한 곳이에요. 상세: [Oracle_RAG_가이드 1.1절](../04_실행가이드/Oracle_RAG_가이드.md).
- 지원: 한국 2026 관세율(조건부), 품목분류 결정 사례(685건), 해석 규정(2022-12-31 개정), 한국 HSK 품명.
- 미지원: 외국 관세율, 표준품명, 전략물자, 무역규제 (적재되어 있으나 조회 기능 없음).

## 4. 검증 결과

| 항목 | 결과 |
|---|---|
| `TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle -q -k tca` | 119건 통과 (실제 Oracle 읽기) |
| 유료 API 대표 질문 3건 | 정상. 정책 재확인·품명 정책·기준일 안내 반영 전 실행 |
| 품질 평가 (RAGAS, 검색 지표) | **정책 적용 후 측정하지 않았어요** |

## 5. 제한 사항

- `evaluation/runners/evaluate.py` 는 `simple` 결과에 없는 `rankings` 를 읽으므로 지금은 `simple` 을 평가하지 못하아요 (코드 확인, 실행하지 않음).
- 평가 문항 `QUESTION_SET.json` 40건 중 15건은 외국 관세율이 필요해 지원 범위 밖이에요. 평가 도구와 연결되어 있지 않아요.
- 실행 추적(Langfuse), 안전 필터, 에이전트 흐름이 없어요.
- 2027-01-01 부터 한국 관세율은 "자료 미확보"가 돼요. 연중 개정은 반영되지 않았을 수 있어요.
