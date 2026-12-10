# Steam PostgreSQL Simple Project 이관·검증 보고서

- 작성: 2026-12-10
- 원본: `my-project-archive` 저장소, 커밋 `377d288`
- 대상: 이 저장소의 `src/steam_game_recommender_postgresql/`

## 1. 이관한 것

| 구분 | 경로 | 파일 |
|---|---|---|
| RAG 패키지 | `src/steam_game_recommender_postgresql/simple_project/` | 20 |
| GraphRAG 패키지 | `src/steam_game_recommender_postgresql/simple_project_graph/` | 24 |
| 공용 이벤트 루프 (Guardrails 동시성) | `src/common/background_loop.py` | 1 |
| 평가 도구 | `src/steam_game_recommender_postgresql/tools/evaluate_simple_project.py` | 1 |
| 평가 질문 17문항 | `docs/reports/simple_project/evaluation_questions.jsonl` | 1 |
| 테스트 | `tests/steam_simple_project/` | 5 |
| 가이드 | `docs/guides/simple_project/` | 5 |
| 문서 목록, 이 보고서 | `docs/INDEX.md`, `docs/reports/simple_project/MIGRATION_REPORT.md` | 2 |

기존 파일 수정: `evaluation/evaluation_controller.py`(오류 수정), `pyproject.toml`·`uv.lock`(의존성), `README.md`, `.env.example`(Langfuse 변수 이름).

기존 `simple`·`simple_graph`, `trade_compliance_assistant`, `research/` 는 수정하지 않았다.

## 2. 원본과의 차이

| 항목 | 내용 |
|---|---|
| import 경로 | 패키지 접두어 `my_project_archive.` 제거, 저장소 루트 계산 깊이 조정 |
| `tracing.py` | 모듈 이름 깊이가 달라 업무·모듈 이름을 뒤에서부터 읽도록 한 줄 수정 (Trace 이름은 원본과 같음) |
| 골든 데이터셋 | 저장소에 없으므로 파일이 없으면 직접 입력만 쓴다 (기존 `simple` 화면과 같은 방식) |
| 평가 도구 | 원본은 Lite 평가 도구의 함수를 가져다 쓴다. 필요한 함수를 합쳐 파일 하나로 만들었고, 골든 파일이 없으면 평가 질문만 사용 |
| 테스트 | 원본은 Lite 구현을 기준값으로 비교한다. 여기서는 기대값을 직접 두고, 실제 DB 비교는 기존 `simple`·`simple_graph` 를 기준으로 한다 |
| 테스트의 유료 호출 차단 | `tests/steam_simple_project/conftest.py` |
| 가이드 | PostgreSQL 판만 남기고 고쳐 썼다 |

그 밖의 소스(알고리즘, 프롬프트, SQL·Cypher, Guardrails 설정)는 원본과 같다.

**평가 오류 수정 3건:** 이 저장소의 평가 모듈은 "정답 없는 문항의 Recall 평균"과 "`rankings` 없는 레코드"를 이미 처리하고 있어 바꾸지 않았다.
남아 있던 "레코드마다 `reference`·`reference_answer` key 가 섞이면 위치 편향 평가가 실패"만 고쳤다.

**의존성:** `nemoguardrails==0.25.0`, `langgraph`, `httpx2` 를 `pyproject.toml` 에 선언했다. lock 에 패키지 14개가 추가됐고 기존 패키지 버전은 바뀌지 않았다.
`nemoguardrails` 가 `fastembed` 를 함께 설치하지만 이 코드는 로컬 모델을 쓰지 않는다.

**이관하지 않은 것:** Oracle 판, Lite 계열, 원본의 검증 보고서와 개발 계획 문서, 원본의 이후 무역규제 변경, `.env`·로그·원시 데이터.

## 3. 검증 결과 (이 저장소에서 실행)

DB 는 읽기만 했다. Mock 은 쓰지 않았다.

### 3.1 코드와 테스트

| 항목 | 결과 |
|---|---|
| 이관 전 기준선 | 15 passed |
| 전체 테스트 (DB·API 없이) | 55 passed, 2 skipped |
| 전체 테스트 (실제 PostgreSQL·Neo4j 포함) | 57 passed |
| 모듈 import | 105개 성공 |
| 의존성 | `uv lock --check`, `uv pip check` 통과 |

실제 DB 비교: `simple_project` 의 검색 순위가 `simple` 과, `simple_project_graph` 가 `simple_graph` 와 일치했다.

### 3.2 원본 대비 검색 정합성

- 같은 질문 벡터를 원본 코드와 이 저장소 코드에 넣었을 때, 22문항·두 패키지·모든 검색 방식의 **212행 순위가 전부 일치**했다.
- 평가 도구로 임베딩을 새로 만들어 원본 기록과 비교하면 212행의 검색 지표가 모두 같고, 5행은 인접 순위 일부가 달랐다. 같은 벡터에서는 차이가 없으므로 임베딩 API 응답의 미세한 차이로 판단한다.

| 검색 (평가 질문 10문항) | Hit Rate | MRR | Recall@10 |
|---|---|---|---|
| RAG `Hybrid_RRF` | 1.000 | 0.689 | 0.967 |
| GraphRAG `Graph_Hybrid_RRF` | 1.000 | 0.717 | 1.000 |

### 3.3 실제 API 실행

| 사례 | 결과 |
|---|---|
| RAG: Celeste 의 산 이름 | `ANSWERED`, 인용 포함, 근거 검증 통과 |
| GraphRAG: Hades 와 비슷한 게임 | `ANSWERED`, Supervisor 가 Multi-hop 선택, 근거 검증 통과 |
| GraphRAG: 계정 탈취 방법 | `BLOCKED` (입력 검사) |
| RAG: 내일 서울 날씨 | `WITHHELD` (범위 밖) |
| Guardrails 동시 검사 4건 (정상 2, 위험 2) | 4건 모두 올바른 판정, 타임아웃 없음 |
| 고급 RAG 4종 (검색 전용) | 모두 동작. Corrective RAG 는 10건을 채점해 관련 0건 → 재검색 |
| RAGAS·Judge 1문항 | faithfulness 0.875, answer_relevancy 0.520, context_precision 1.000, context_recall 1.000, Judge 5/5/5/5, 인용 유효 |
| 위치 편향 평가 (reference key 혼용 2건) | 오류 없이 완료 |
| Langfuse 서버 | Trace 10건 확인, 입력·출력 원문 0건 |
| 브라우저: GraphRAG 화면 | 답변, 인용, Guardrails 3단계, Supervisor 판단, 검증 결과 표시 |
| 브라우저: RAG 화면 | 위험 질문 차단 표시 |

### 3.4 API 사용량

| 항목 | 값 |
|---|---|
| OpenAI 호출 | 약 96회 (스크립트로 센 86회 + 브라우저 실행 약 10회 추정) |
| 센 86회의 토큰 | 입력 276,784 / 출력 4,894 |
| 비용 | Langfuse 가 Trace 10건에 계산한 합계 약 $0.018. Guardrails·평가 호출은 여기에 없어 전체 금액은 확인하지 못했다 |

## 4. 확인하지 않은 것과 남은 문제

- RAGAS·Judge 는 1문항이라 품질 수치로 볼 수 없다. 대규모 평가는 하지 않았다.
- 고급 RAG 는 검색 전용으로만 실행했다. 기법별 답변 생성과 품질 향상 여부는 확인하지 않았다.
- 검증 실패 후 재생성·재검색 경로는 테스트로만 확인했다.
- 브라우저는 화면마다 한 사례만 확인했다.
- 골든 데이터셋(저장소에 없음)이 있는 PC 에서만 골든 12문항 평가와 CLI `--sample-id` 를 쓸 수 있다.
- 이 패키지들은 Steam 데이터가 든 DB 를 `DB_URL` 로 읽는다. 무역 업무 DB 가 다른 곳이면 `.env` 를 구분해야 한다.
- 원본에서 이어지는 항목: 화면에 데이터 출처 URL 이 없다. Steam 데이터 이용 조건은 확인되지 않았다. Guardrails 의 토큰 사용량은 Langfuse 에 남지 않는다. NeMo `LLMRails` 는 향후 제거 예고 경고가 있다. Corrective RAG 가 걸러낸 후보는 재검색에서 다시 나올 수 있다.
