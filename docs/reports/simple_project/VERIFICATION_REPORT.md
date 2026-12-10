# Steam Simple Project 검증 보고서

- 대상: `simple_project`(PostgreSQL RAG), `simple_project_graph`(Neo4j GraphRAG)
- 검증일: 2026-12-10. DB 는 읽기만 했고, 가짜 객체나 모의 응답 없이 실제 DB·API 로 확인했다.

## 1. 검증 결과

### 1.1 코드와 테스트

| 항목 | 결과 |
|---|---|
| 전체 테스트 (DB·API 없이) | 55 passed, 2 skipped |
| 전체 테스트 (실제 PostgreSQL·Neo4j 포함) | 57 passed |
| 모듈 import | 105개 성공 |
| 의존성 | `uv lock --check`, `uv pip check` 통과 |

실제 DB 비교: `simple_project` 의 검색 순위가 `simple` 과, `simple_project_graph` 가 `simple_graph` 와 일치했다.

### 1.2 검색 정합성 (원본 저장소 대비)

- 같은 질문 벡터를 원본 저장소 코드와 이 저장소 코드에 넣었을 때, 22문항·두 패키지·모든 검색 방식의 **212행 순위가 전부 일치**했다.
- 평가 도구로 임베딩을 새로 만들어 원본 기록과 비교하면 212행의 검색 지표가 모두 같고, 5행은 인접 순위 일부가 달랐다. 같은 벡터에서는 차이가 없으므로 임베딩 API 응답의 미세한 차이로 판단한다.

| 검색 (평가 질문 10문항) | Hit Rate | MRR | Recall@10 |
|---|---|---|---|
| RAG `Hybrid_RRF` | 1.000 | 0.689 | 0.967 |
| GraphRAG `Graph_Hybrid_RRF` | 1.000 | 0.717 | 1.000 |

### 1.3 실제 API 실행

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

## 2. 확인하지 않은 것과 한계

- RAGAS·Judge 는 1문항이라 품질 수치로 볼 수 없다. 대규모 평가는 하지 않았다.
- 고급 RAG 는 검색 전용으로만 실행했다. 기법별 답변 생성과 품질 향상 여부는 확인하지 않았다.
- 검증 실패 후 재생성·재검색 경로는 테스트로만 확인했다.
- 브라우저는 화면마다 한 사례만 확인했다.
- 골든 데이터셋(저장소에 없음)이 있는 PC 에서만 골든 12문항 평가와 CLI `--sample-id` 를 쓸 수 있다.
- 이 패키지들은 Steam 데이터가 든 DB 를 `DB_URL` 로 읽는다. 무역 업무 DB 가 다른 곳이면 `.env` 를 구분해야 한다.
- 화면에 데이터 출처 URL 이 없다. Steam 데이터 이용 조건은 확인되지 않았다. Guardrails 의 토큰 사용량은 Langfuse 에 남지 않는다. NeMo `LLMRails` 는 향후 제거 예고 경고가 있다. Corrective RAG 가 걸러낸 후보는 재검색에서 다시 나올 수 있다.
