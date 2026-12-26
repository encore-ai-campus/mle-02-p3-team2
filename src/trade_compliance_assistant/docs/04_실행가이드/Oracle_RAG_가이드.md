# Oracle Simple RAG 가이드 — 품목분류·관세 지원

> 2026-12-22: `simple` 화면은 `simple_project` 와 같은 화면으로 바뀌었어요(글자 트리 질문 칸·진행 칸·6자리와 10자리 질문·마무리 카드·골든셋 예시 질문). 소개 카드, 발표용 대표 질문·모범답변, 나라별 관세율 비교 표는 화면에서 빠졌어요. 나라별 세율은 "자세히 보기"의 관세율 조회 결과에 그대로 있어요.

복합·세트 물품의 **품목분류 후보**를 과거 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)와 해석 규정으로 설명하고, 국가별 **관세율**을 DB 에서 조회해 함께 보여 주는 RAG 다.
패키지: `src/trade_compliance_assistant/simple/`, 적재 도구: `.../tools/data_pipeline/`, DB: Oracle `TRADE_COMPLIANCE_ASSISTANT` 스키마의 `TCA_` 테이블.

> 상태 (2026-12-11): DB 구조 적용, 데이터 적재, 임베딩, CLI·Streamlit, 실제 LLM 검증까지 마쳤어요.
> 발표 질문은 [발표_대표질문.md](../05_평가/발표_대표질문.md), 평가용 질문 40개는 [평가_질문세트.md](../05_평가/평가_질문세트.md).
> 2026-12-11 에 질문·답변·화면을 쉬운 말 중심으로 고쳤어요. 대표 질문의 실제 답변과 판정은 [발표_대표답변_검증.md](../05_평가/발표_대표답변_검증.md) (4.4절).
> **2026-12-16 부터 데이터 사용 정책(`TCA_DATA_USAGE`)을 적용한다 (1.1절).** 관세율은 한국만 답하며, 적재된 외국 관세율은 보존만 하고 조회·답변에 쓰지 않아요. 아래 2026-12-11 검증 기록과 외국 관세율 예시는 정책 적용 전의 것이에요.
> 이전 `TC_` 모델 구현의 기록은 [TC모델_구현기록.md](../06_작업이력/설계/TC모델_구현기록.md) (지금은 실행할 수 없어요).
> `simple_graph` 는 2026-12-16 에 새 모델과 Neo4j `TCA_` 그래프로 다시 구현했다 (1.2절). `simple_project_graph` 도 같은 날 새 구조로 다시 구현했다 (1.3절).

## 1. 처리 흐름

```text
질문
 └ ① 질문 분석 (LLM)        물품, 구성품, 수입 관세 영역, HS 코드, 묻는 주제
 └ ② 청크 검색              관세청 품목분류 고시 / 해석 규정 각각
 │    Oracle VECTOR_DISTANCE(COSINE) + BM25 → RRF (LLM 재순위화 없음)
 │    사례가 인용한 통칙·부의 주·류의 주는 코드가 찾아 함께 가져온다
 └ ③ 구성품별 HS 후보 (LLM)  검색한 사례의 결정 번호 + 품명 검색 결과 안에서만 선택
 └ ④ 관세율 SQL 조회         HS 6자리 × 관세 영역
 └ ⑤ 답변 생성 (LLM)
 └ ⑥ 코드 검사              인용 ID, 세율 숫자, HS 번호가 근거에 있는지. 실패하면 답변 보류
```

- 세율은 LLM 이 추정하거나 계산하지 않아요. SQL 조회 값을 인용해요.
- 화면 제목 아래에 접힌 소개 영역 `이 프로그램은 왜 필요한가요?` 가 있다 (고정된 설명, API 호출 없음). 안의 건수와 나라는 데이터를 다시 적재하면 함께 고쳐요.
- 화면은 답변, 구성품별 분류 후보, 나라별 관세율 비교표, 공식 출처, 더 확인할 것을 먼저 보여 줘요.
  **RAG 검색 결과**(사례·원문, 유사도·순위)와 **SQL 조회 결과**(세율, 원천 파일 행)는 아래 `상세 보기` 탭에 나눠 둬요.
- 데이터에 없는 관세 영역, 업무와 무관한 질문, 근거가 없는 질문은 보류해요.
- HS 번호는 입력이 아니라 결과예요. 상품 설명으로 사례를 찾고, 그 번호로 세율을 조회해요. 번호를 직접 적으면 바로 조회해요.
- 질문 분석은 쉬운 말에 정식 용어·영문 품명을 덧붙여 검색해요.
- 답변은 결론 → 품목분류 → 이유 → 관세율 → 더 확인할 것 순서의 쉬운 말로 쓰게 해요.
- 화면과 CLI 는 `[CASE:376]` 같은 근거 ID 를 `고시 연번 376` 같은 출처명으로 바꿔 보여 줘요. ID 는 상세 보기에 남아요.
- 분류와 FTA 적용 여부를 확정하지 않아요.

### 1.0 경량 Multi-Agent 실행 (2026-12-16)

위 단계를 LangGraph 의 규칙 기반 Supervisor 가 필요한 Agent 에게만 맡겨요. 검색·SQL·답변·검사 로직은 순차 실행판(커밋 `a7dfe53`)과 같아요.

| Agent | 하는 일 | 소스 |
|---|---|---|
| Supervisor | State 를 보고 다음 Agent 를 규칙으로 선택 (LLM 없음) | `service/trade_supervisor_service.py` |
| Planner | 질문 분석(LLM 1회), 평가 기준일, 제한 영역 확인, 실행 계획 | `service/trade_planner_service.py` |
| Retrieval | 임베딩 1회, 관세청 품목분류 고시·해석 규정 검색 (①②) | `service/trade_search_service.py` `find_evidence` |
| Data | HS 후보 선택(③), 관세율 SQL 조회(④) | `service/trade_search_service.py` `hs_candidates`, `tariffs` |
| Answer | 답변 생성(⑤) | `service/trade_answer_service.py` |
| code_check | 코드 검사(⑥) | `service/trade_answer_service.py` `check_answer` |

| 질문 | 거치는 Agent |
|---|---|
| HS 코드를 적고 세율만 물음 | Planner → Data → Answer → code_check |
| 분류·규정 | Planner → Retrieval → Answer → code_check |
| 물품의 번호와 세율 | Planner → Retrieval → Data → Answer → code_check |
| 범위 밖 / 근거 없음 | Planner (→ Data) 에서 보류. 답변 생성 안 함 |

각 Agent 는 한 요청에 많아야 한 번 실행해요. 검증 LLM, 재검색·재생성, Guardrails, Langfuse 는 `simple` 에 없어요(`simple_project` 의 기능).

**실행 추적:** 결과의 `agent_log` 에 Agent, 배정 사유, 검색 조건(검색어, top-k, 수입 영역, HS 코드, 기준일), 근거 ID, 시간이 남아요(CLI 는 처리 경로를 출력).
실제 실행한 SQL 과 바인드는 `logs/trade_compliance_assistant/simple/<날짜>/replay.sql` 에 요청별 `REQUEST_ID` 로 남아요. SQL 원문은 `repository/trade_repository.sql`:
벡터 검색 `select_chunks_by_vector`, 검색 대상 청크 `select_chunks`, 결정 `select_decisions`·`select_decision_items`, 관세율 `select_rates`.
BM25 와 RRF 는 메모리에서 `service/trade_search_service.py` 가 계산해요.

**확인 범위 (2026-12-16):** 평가 문항 40개를 검색 전용·답변 두 모드로 `a7dfe53` 과 나란히 실행해 80건의 결과, SQL ID·바인드, 벡터 검색 조건, LLM 입력이 같음을 확인했어요.
Oracle 은 실제(읽기 전용)이고 LLM·임베딩 응답은 양쪽에 같은 모의값을 썼어요(질문 분석은 코드 규칙).

**실제 LLM 실행 (2026-12-16, 유형별 1회, 합계 약 $0.0037):**

| 질문 | 경로 | 결과 | 시간 |
|---|---|---|---|
| HS 330499 화장품 한국 수입 관세율 | P→D→A→검사 | 보류 (`CHECK_FAILED`, 검사 오탐) | 16.0초 |
| 조립하지 않은 부품을 완성품으로 분류하는가 | P→R→A→검사 | 답변. 통칙 제2호를 근거로 가져오지 못해 결론이 약함 | 6.5초 |
| CPU·냉각팬 세트의 번호와 한국 관세율 | P→R→D→A→검사 | 답변 (8542.31, 사례 연번 57) | 9.0초 |

관세율 조회는 한국만 사용했고 요청마다 SQL 로그가 하나의 `REQUEST_ID` 로 남았어요.

**확인한 결함 (수정하지 않음, 순차 실행판에도 있던 로직):**

- 코드 검사의 FTA 단정 판정이 부정문 "자동으로 적용된다고 볼 수 없습니다" 를 단정으로 잡는다 (`UNCONDITIONAL_FTA`·`NEGATED_FTA`).
- 미조립 물품 질문에서 해석 통칙 제2호가 검색 근거에 들어오지 않았어요.

### 1.1 데이터 사용 정책

원천 파일과 데이터 종류마다 `TCA_DATA_USAGE` 의 최신 판정(`USAGE_NO` 최대)을 고른 뒤, 적재 검증·사용 상태·최신 이용 조건(`TCA_SOURCE_TERMS`)을 모두 만족하는 파일만 조회·검색해요. 정책이 없으면 쓰지 않아요. 거르는 곳은 SQL 이며(거리 계산 전 포함) LLM 은 허용된 근거만 받아요.

| 데이터 | `simple` 에서 |
|---|---|
| 한국 관세율 | 평가 기준일이 유효기간 안인 행. 기준일 연도가 보유 적용 연도(2026) 뒤면 "자료 미확보". 과거 기준일은 시작일이 확인된 행만 |
| 외국 관세율 11개 영역 | 조회·답변에서 제외하고 "지원하지 않는 자료"로 안내 (자료 없음과 구분) |
| 관세청 품목분류 고시, 해석 규정, 의미 청크·임베딩 | 원천 파일의 정책과 이용 조건 적용 |
| 고정 길이 청크 | 비사용 |
| 외국 국가 세번·품명 | 참고용 조건부 사용. `simple` 에는 단독 조회 기능이 없어요 |
| 표준품명 | 고른 번호의 물품 설명 참고와 추가 확인 사항에만 써요. 답변 근거로는 쓰지 않아요 |
| 전략물자, 덤핑방지관세, 한국에 대한 수입규제 | 정책은 등록됨. `simple` 에 조회 기능이 없어 답하지 않아요 |

- 정책은 요청마다 읽으며 바뀌면 검색 색인을 다시 만들어요. 읽지 못하면 요청이 실패해요. 처리하는 동안 바뀌면 결과를 버리고 다시 질문하도록 안내해요.
- 판정 변경은 순번을 올린 새 행을 추가하는 DB 작업이며 별도 승인이 필요해요. 외국 영역을 사용으로 바꾸면 코드 수정 없이 반영되지만, 적용 연도가 없는 파일은 `CONDITIONAL` 로는 열리지 않아요.
- 보류 결과에는 사유 코드 `withheld_reason` (POLICY_RESTRICTED, OUT_OF_SCOPE, NO_EVIDENCE, LLM_WITHHELD, CHECK_FAILED, POLICY_CHANGED)이 붙어요.

| 파일 | 역할 |
|---|---|
| `service/data_usage_service.py` | 데이터 사용 정책 판정 (한 곳) |
| `controller/trade_controller.py` | 진입점, 자원 관리, 정책 재확인 |
| `service/trade_workflow_service.py`, `service/trade_supervisor_service.py`, `service/trade_planner_service.py` | Agent 그래프, 배정 규칙, 실행 계획 |
| `service/question_analysis_service.py` | 질문 분석 |
| `service/trade_search_service.py` | 검색(RRF), 인용 규정 추적, HS 후보, 관세율 조회 대상 결정 |
| `service/trade_answer_service.py` | 답변 생성, 코드 검사, 주의 문구 |
| `repository/trade_repository.py` / `.sql` | Oracle 조회 (Common `OracleDbSession`, 읽기 전용, ADMIN 거부) |
| `main.py`, `view/streamlit_app.py`, `view/result_view.py` | CLI 와 화면 |

### 1.2 GraphRAG (`simple_graph`, 2026-12-16)

> **현재 구현 설명이에요.** `simple_graph` 은 Oracle Hybrid 검색에 Neo4j 관계 탐색을 더한 구조로, 실행 중 Oracle 에도 접속해요. 목표 아키텍처(2026-12-18 확정, 미구현)는 Neo4j 에 적재한 데이터만으로 답하는 독립 GraphRAG 이며 실행 중 Oracle 에 접속하지 않아요. 재설계 후 이 절을 갱신해요.

1.0절의 흐름에 **Graph Agent** 를 더한 독립 구현이에요. 관계를 묻는 표현이 있을 때만 Supervisor 가 실행해요.

```text
planner → retrieval_agent → graph_agent → data_agent → answer_agent → code_check
```

| 탐색 (고정 Cypher) | 실행 조건의 예 | 시작점 |
|---|---|---|
| 재변경 후보 `reclassification` | 재변경, 바뀌, 변경 이력, 종전 | 질문의 연번, 없으면 검색한 결정 |
| 같은 HS 6자리 `same_hs6` | 같은 번호, 비슷한·다른 사례 | 위와 같음 |
| 같은 통칙·주 `same_rule` | 같은 통칙, 통칙을 인용한 결정 | 질문의 규정, 없으면 시작 결정 |
| HS 계층 `hs_hierarchy` | 하위, 계층, 세분 | 질문의 HS 코드, 없으면 결정의 호 |

- 그래프에서 얻은 결정 ID 로 원문을 Oracle 에서 다시 읽어요. LLM 은 Cypher 를 만들지 않아요.
- 사용 정책이 허용하고 `GRAPH_ALLOWED=1` 인 원천의 노드로만 이어진 경로를 써요. 정책을 읽지 못하면 요청이 실패해요.
- **재변경 후보는 확정된 법적 이력이 아니에요.** 답변 규칙에 적고 프로그램 안내를 덧붙여요. LLM 문장 자체를 코드로 검사하지는 않아요.
- Neo4j 에 접속하지 못하면 Oracle 근거만으로 답하고 관계를 확인하지 못했다고 알려요.
- 추적: `logs/trade_compliance_assistant/simple_graph/` 의 `<날짜>/replay.cypher`(Oracle 에 연결하지 않아 SQL 로그 없음), `<날짜>/performance.log`, `trace.jsonl`(Agent 경로·선택 사유, 그래프 경로, 근거·인용 ID)을 `REQUEST_ID` 로 이어요.

```bash
uv run python -m trade_compliance_assistant.simple_graph.main "연번 473 결정이 나중에 재변경 됐는지 알려줘"
uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
```

검증 (2026-12-16): LLM·임베딩은 모의, Oracle·Neo4j 는 실제 읽기 전용. 탐색 4종, 정책 차단, Neo4j 접속 실패, 관계를 묻지 않는 질문 3종이 `simple` 과 같은 결과인지 확인했다 (`tests/trade_oracle/test_trade_tca_simple_graph.py`). **실제 LLM 으로는 실행하지 않았어요.**

### 1.3 고급 Multi-Agent GraphRAG (`simple_project_graph`, 2026-12-16)

> **현재 구현 설명이다 (2026-12-18 전환 완료).** `simple_project_graph` 은 Neo4j(M3 그래프)에 적재한 데이터만으로 검색·관계 탐색·결정 원문·세율 조회를 하는 독립 GraphRAG 이며 실행 중 Oracle 에 접속하지 않아요. Neo4j 에 접속할 수 없으면 Oracle 로 전환하지 않고 오류로 끝나요. Oracle 은 정합성 대조 시험의 기준값으로만 써요. 아래 설명의 "Oracle" 표기는 전환 전 구조이며 현재는 Neo4j 로 읽어요.

`simple_project` 의 구조(Planner·Retrieval·Data·Answer·Verification Agent, NeMo Guardrails, Langfuse, 검증 실패 복구 1회)에 1.2절의 Graph Agent·고정 Cypher·정책 확인을 복사해 더한 독립 구현이에요.

```text
input_guard → supervisor ⇄ planner / retrieval_agent / graph_agent / data_agent / answer_agent / verification_agent → output_guard
```

- 답변 Agent 와 Verification Agent 는 같은 근거 문장(원천 근거 + 결정 사이의 관계와 경로)을 받아요.
- 재변경 후보를 말한 답에 "후보"라는 표시가 없거나 변경을 단정하면 코드 검사에서 걸려 답변을 다시 만들어요. LLM 검증 기준에도 넣었어요.
- 근거 부족 판정이면 그래프를 포함해 한 번만 다시 찾아요. 정책상 그래프를 쓸 수 없는 경우와 정책 위반은 다시 시도하지 않아요.
- Langfuse 에는 탐색 종류·상태·건수·근거 ID 만 남기고 원문과 관계 설명은 보내지 않아요.
- 추적: `logs/trade_compliance_assistant/simple_project_graph/` 의 `<날짜>/replay.cypher`, `<날짜>/performance.log`, `trace.jsonl`(Agent 경로, 그래프 경로, 근거 ID, 검증·복구, Langfuse `trace_id`).

```bash
uv run python -m trade_compliance_assistant.simple_project_graph.main "연번 473 결정이 나중에 재변경 됐는지 알려줘"
uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
```

검증 (2026-12-18): LLM·임베딩·Guardrails 판정은 모의, Neo4j 는 실제 읽기 전용이고 Oracle 세션 생성은 시험이 감시해 0건임을 확인했다 (`tests/trade_oracle/test_trade_tca_simple_project_graph.py` 21건). Oracle 원본(simple_project 의 Oracle Repository)과의 대조는 `tests/trade_oracle/test_trade_tca_project_graph_retrieval.py` 9건(HS6 5,613개 전수 세율, 청크 887, 결정 680 등)이에요.
**실제 LLM·Guardrails 판정과 Langfuse 서버 전송은 확인하지 않았어요.** 후보 표시 검사는 연번·근거 ID 를 적은 문장만 봐요.

## 2. 실행

`.env` 에 `ORACLE_*`(Wallet)와 `OPENAI_API_KEY` 가 필요해요. PostgreSQL·Neo4j 는 쓰지 않아요.

```bash
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py

uv run python -m trade_compliance_assistant.simple.main "330499 를 한국으로 수입하면 관세율은?"
uv run python -m trade_compliance_assistant.simple.main "질문" --search-only   # 답변 생성 없이 검색만
uv run python -m trade_compliance_assistant.simple.main "질문" --verbose       # SQL 로그 출력
```

질문 한 건에 걸리는 시간은 분류 질문 약 15~18초, HS 코드를 적은 세율 질문 약 3~6초였어요(첫 질문은 검색 자료를 읽느라 더 걸려요).

## 3. 데이터와 적재

### 3.1 원천

수집 방법과 파일 확인값은 [데이터_출처_수집방법.md](../01_프로젝트/데이터_출처_수집방법.md).

| 자료 | 제공 | 이용 조건 | 파일 위치 |
|---|---|---|---|
| HS 부호, 단위별 품목명 (2026) | 관세청 | 공공누리 제1유형 | `research/trade_compliance_assistant/data/raw/` |
| 국가별 관세율표 (2025) | 관세청 | 공공누리 제1유형. 법적 효력 없는 참고자료 | 같은 곳 |
| 품목번호별 관세율표 (한국) | 관세청 | 공공누리 제1유형 | 같은 곳 |
| [국가·지역별 표준코드](https://www.data.go.kr/data/15076566/fileData.do) | 외교부 | 이용허락범위 제한 없음 | `data/trade_compliance_assistant/raw/country_codes/mofa_country_codes.csv` |
| [품목분류 변경고시 제2026-55호 별표](https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593) (PDF) | 관세청 | 저작권법 제7조 (고시) | `data/trade_compliance_assistant/raw/notice/classification_change_notice_2026-55.pdf` |
| [관세법 별표 관세율표](http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp) (HWP, 2022-12-31 개정) | 대한민국 | 저작권법 제7조 (법령) | `data/trade_compliance_assistant/raw/tariff_schedule/customs_act_tariff_schedule_20221231.hwp` |

`data/` 는 Git 에 넣지 않으므로 다른 PC 에서는 위 링크에서 받아 같은 경로에 둬요.
이용 조건이 확인되지 않은 CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표는 쓰지 않아요.

### 3.2 DB 구조

테이블 27개 ([설계](../06_작업이력/설계/업무개체_테이블_설계.md), [명세](../03_데이터베이스/Oracle_테이블_정의서.md)). 빈 스키마에는
`database/oracle/trade_compliance_assistant/` 의 `06 → 07 → 08 → 09` 를 실행해요. `12_verify_final_model.sql` 이 검증 SQL 이에요.

### 3.3 적재 순서

`--execute` 없이 실행하면 건수만 출력해요. 업무 키가 없는 행만 넣으므로 중간에 끊기면 다시 실행해요.

대량 적재 전에는 테이블스페이스 여유 공간을 확인하고, 전후로 `verify_schema_isolation capture` / `compare` 를 실행해
다른 스키마에 영향이 없는지 봐요.

```bash
# 주의(2026-12-16): load_tariff_data 만 현행 컬럼 이름에 맞췄다. 나머지 적재·검증 도구는 고치기 전에는 실행할 수 없다.
# load_tariff_data 는 --execute 없이 실행하면 원천으로 만든 행을 DB 와 읽기 전용으로 비교한다 (현재 적재분 674,545행 일치).
# 새로 적재한 원천 파일은 검증 후 TCA_DATA_USAGE 에 정책을 등록하기 전까지 조회되지 않는다.
P=trade_compliance_assistant.tools.data_pipeline
uv run python -m $P.load_reference_data --execute        # 출처, 국가, 관세 영역, HS 코드
uv run python -m $P.load_tariff_data --execute           # 관세율 (약 67만 행, 수십 분)
uv run python -m $P.load_documents --execute             # 고시·관세율표 원문, 위치, 결정
uv run python -m $P.build_chunks --execute --embed       # 청크와 임베딩 (유료, 약 $0.012)
uv run python -m $P.verify_load                          # 원천 대조·관계·벡터 검사 (읽기)
```

### 3.4 청크와 임베딩

- 관세청 품목분류 고시는 연번 하나, 규정은 통칙 한 호 또는 부·류 하나의 주를 한 청크로 해요. 1,200토큰을 넘을 때만 나눠요
  (연번의 97% 가 그대로 한 청크). 규정은 주의 호 경계에서, 연번은 줄 경계에서 약 100토큰을 겹쳐 나눠요.
- 임베딩 입력은 "상위 문맥 머리말 + 본문". `text-embedding-3-small` 1536차원, `VECTOR(1536, FLOAT32)`.
- 벡터 인덱스 없이 정확 검색한다 (887건).
- 요금표와 품목표는 임베딩하지 않아요.

## 4. 검증 결과 (2026-12-11)

### 4.1 적재

| 테이블 | 행 |
|---|---:|
| `TCA_COUNTRY` / `TCA_CUSTOMS_TERRITORY` | 229 / 12 |
| `TCA_HS_CODE` / `TCA_HS_CODE_EVIDENCE` | 168,104 / 168,104 |
| `TCA_TARIFF_ENTRY` / `TCA_TARIFF_COMPONENT` | 674,545 / 655,326 |
| `TCA_DOCUMENT` / `TCA_DOCUMENT_LOCATION` | 2 / 2,469 |
| `TCA_CLASSIFICATION_DECISION` / `_ITEM` / `_EVIDENCE` | 685 / 1,586 / 685 |
| `TCA_DOCUMENT_CHUNK` (모두 벡터 있음) | 887 |

- 모든 행 수가 원천에서 다시 계산한 값과 같아요. 논리 관계 64개의 고아 행 0.
- 적재기를 다시 실행하면 신규 0건, 임베딩 재호출 0건.
- 구조: 테이블 27, 컬럼 410, PK 27, 조회 인덱스 25, 시퀀스 9, 물리 FK 0, 한글 코멘트 누락 0.
  그래프 전용 테이블 5개·시퀀스 3개는 2026-12-11 에 삭제했다 (`15_proposed_drop_graph_tables.sql`, 복구 `15_restore_graph_tables.sql`). 업무 데이터 1,672,683행·임베딩 887건은 그대로예요.

### 4.2 검색·답변

- 실제 LLM 으로 분류(단일 호·복수 세번·구성품별), 통칙, 한국·베트남 세율, 사례+세율 결합, 보류 질문을 실행했어요
  ([결과](../05_평가/개선전_실행결과.md), 질문·답변 개선 전 코드).
- 첫 지시문에서는 "하나로 확정할 수 없다"를 보류로 분류하는 일이 있어, 보류 조건을 "근거에 관련 내용이 전혀 없을 때"로 좁혔어요.
- 브라우저에서 Streamlit 화면의 질문 실행을 확인했어요.

### 4.3 테스트

```bash
uv run pytest tests/trade_oracle -q                                            # API·DB 없는 규칙 테스트
TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle -q -k tca                        # 실제 Oracle, 읽기 전용
```

`TRADE_ORACLE_INTEGRATION=1` 로 켜는 이전 통합 테스트는 제거된 `TC_` 모델용이라 현재 DB 에서는 실패해요.

### 4.4 질문·답변 개선 후의 확인 범위

| 확인한 것 | 방법 |
|---|---|
| 질문 40개의 예상 번호가 결정 원문에 있고, 2홉 13개의 세율이 조회됨 | DB 읽기 전용 대조 |
| 쉬운 말 질문의 사례 검색 (32개 중 기대 사례 1위 28개, 5위 안 31개) | 키워드 검색만 |
| 비교표·출처명·품목명 | 실제 DB 값으로 테스트 |
| 새 화면 | 이전에 저장한 실행 결과를 새 코드로 다시 표시해 브라우저에서 확인 |

대표 질문 11개와 재변경 사례(F04)를 OpenAI API 로 실행했다 (요청 80회, 약 $0.040). [결과와 남은 문제](../05_평가/발표_대표답변_검증.md).

**확인하지 않은 것:** 나머지 질문 28개의 LLM 답변. 보완한 최종 코드로 11개를 처음부터 끝까지 다시 실행하는 것.

최종 발표 질문 5개는 최종 코드로 처음부터 끝까지 다시 실행했다 (요청 31회, 약 $0.014, [기록](../05_평가/발표_최종질문_실행검증.md)).

### 4.5 데이터 사용 정책 적용 확인 (2026-12-16)

- `TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle -q -k tca`: 118건 통과 (동시 요청의 색인 분리, 처리 중 정책 변경 폐기 포함). 정책 변경 시험은 DB 를 바꾸지 않고 읽어 온 판정의 사본을 고쳐 확인했어요.
- 실제 API 대표 질문 3건(한국 세율 조회, 중국 수출 분류+세율, 한국 수입 세트 분류+세율)이 정상 응답했고 중국 관세율은 제한 안내로 분리됐어요.
- 현재 업무·관리 테이블 32개·컬럼 488개. 4.1절 행 수는 같고 `TCA_DATA_USAGE` 32, `TCA_CMN_CD_GRP` 34, `TCA_CMN_CD` 328, `TCA_STANDARD_ITEM_NM` 3,750, `_SPEC` 26,873, `TCA_STRATEGIC_CONTROL` 1,336, `_LINK` 9,530, `TCA_TRADE_MEASURE` 395 다.

## 5. 한계

### 답변과 화면 표시

답변 생성에는 질문의 결론을 먼저 짧게 제시하고, 품목의 의미와 분류 이유를 쉬운 말로 설명하도록 요청해요. 관세율은 세율 종류별로 구분하고(FTA는 한미 FTA만) 적용 조건과 추가 확인 사항을 안내해요. 구체적인 원산지 조건이나 서류는 근거 없이 단정하지 않으며 관세액을 계산하지 않아요. 질문에 필요한 항목만 사용해요.

화면은 답변 첫 단락을 강조하고, 검색된 구성품별 품목분류 후보와 SQL 결과의 국가·해당 국가의 번호·일반 및 협정별 관세율 비교표, 답변과 표에 쓰인 공식 출처와 확인 사항을 제공해요. 관세율 자료가 있으면 생성 답변의 퍼센트 숫자, 무관세 단정은 코드 검사에서 보류해요. 6자리를 넘는 품목번호는 근거(결정 원문·관세율 조회 결과)에 있고 어느 나라 번호인지 맞게 적힌 경우만 허용해요. 수치는 해당 국가·번호·협정이 연결된 조회 행으로만 제시하고, AI는 일반적인 의미와 확인 사항을 설명해요. 복합·조건부 세율은 원문을 그대로 보여 줘요. CLI도 세율 조회 원문을 별도로 보여 줘요.

후보와 조회 세율은 해당 상품의 확정 결과가 아니에요. 같은 HS 6자리의 각국 번호는 후보 조회 결과이며 각국의 최종 분류는 별도 확인해야 해요. 코드 검사는 자연어의 모든 잘못된 세율 표현이나 원산지 적용 조건을 완전하게 판별하지 못하아요. 관세율 원천과 최신 기준, 실제 적용 조건을 확인해야 해요. 원문과 검색 점수, SQL 조회 행은 상세 보기에서 확인해요. 인형과 인형 옷 질문은 알려진 오류 때문에 화면 예시에서 제외하고 평가 세트에는 유지해요.

관세율은 한국만 답해요. 화면의 외국 관세율 예시와 모범답변은 지우지 않고 "지원 범위 아님"으로 표시하며, 모범답변의 외국 세율은 보여 주지 않아요. 한국 관세율 화면 예시는 아직 없어요.

아래는 정책 적용 전 기록이에요. 화면 예시는 2026-12-11 현재 CPU·냉각팬, 상·하의 실내복, 유모차 세트의 베트남 수출, 실내복의 구성품별 베트남 세율, 이어폰의 미국·인도 세율 비교 다섯 질문이에요. 각 질문은 해당 시점 코드로 실제 Oracle 조회와 OpenAI 답변을 한 번 실행해 확인했어요. 모델 응답과 검색은 매번 달라지므로 반복 실행의 안정성이나 최종 품목분류를 보증하지 않아요. 근거가 부족하거나 검증에 실패한 직접 질문은 보류해요. 자료 부족·미검증·산업용 등 화면에서 제외한 질문은 평가 질문 세트에 보존해요.

- 관세청 품목분류 고시는 변경고시 685건뿐이에요. 본문을 연번으로 나누지 못한 5건(538, 546, 567, 601, 658)은 목차 정보만 있어요.
- 결정 번호는 자동 추출 값이에요. 단일·복수 세번 판정은 사람이 검증하지 않아 모두 `UNVERIFIED` 다.
- 해석 규정은 2022-12-31 개정 별표 기준이에요. 해설서는 없어요.
- 2026-12-18 이후 Oracle 에 남은 관세율은 한국 380,216건, 미국 32,251건, 대만 12,582건이에요(영국 없음). 아래 11개 영역 표기는 정비 전 기록이며, 호주·중국·EU·인도·일본·멕시코·말레이시아·싱가포르·베트남의 관세율·HS 코드는 사용자 승인으로 삭제했어요(백업 보존, 영역 마스터는 유지).
- 보유한 관세율은 11개 관세 영역(미국, EU, 중국, 베트남, 일본, 인도, 대만, 멕시코, 싱가포르, 호주, 말레이시아)과 한국이에요.
  원천 압축 파일의 다른 나라 자료는 가공하지 않았어요. 지금 답하는 것은 한국뿐이다 (1.1절).
- 국가별 세율 중 해석하지 못한 표기(약 2만 행)는 원문만 보여 줘요.
- 한국 세율 구분 부호의 뜻, 일부 통화·단위는 원천에 없어요.
- 원산지결정기준은 적재하지 않았어요. 무역규제·전략물자는 적재돼 있으나 `simple` 에 조회 기능이 없어요.
- 같은 물품이 뒤의 고시에서 다시 바뀌어도 앞 결정이 "유효"로 남은 경우가 있다 (연번 446 의 물품은 585 에서 다시 변경).
  답변 지시문은 번호가 다른 결정이 함께 검색되면 늦은 결정을 먼저 말하게 해요. 이전 결정만 검색되면 옛 결론을 답해요.
- HS 후보의 부·류 주를 따라가 근거에 넣지는 않아요. 부속품 규정처럼 후보 쪽 주에 답이 있으면 놓칠 수 있어요.
- 국가 마스터에서 원천의 코드가 빈 나미비아는 제외했어요.

## 6. 외국 관세율 데이터 확보·관리 원칙 (2026-12-15 확정)

외국 관세율은 **공식 파일 다운로드 + 기존 Oracle 적재 체계**로 확보해요. 실시간 API Tool·자동 수집 플랫폼은 후속 과제예요.
근거 연구: `research/trade_compliance_assistant/` 의 `US_HTS_FILE_UPDATE_RESEARCH.md`, `FOREIGN_TARIFF_DATA_ACCESS_RESEARCH.md`, `FOREIGN_TARIFF_LATEST_DATA_RESEARCH.md`, `FOREIGN_TARIFF_VALID_PERIOD_RESEARCH.md`.

1. 공식 원천 파일 다운로드 방식을 우선해요.
2. 데이터 수집 전 이용 권한, 라이선스 및 재사용 조건을 확인해요.
3. CSV, XLSX, JSON, XML 등 공식 제공 파일을 활용해요.
4. API가 전체 데이터 다운로드를 지원하면 파일로 저장한 후 적재해요.
5. 원천 파일, 출처, 자료 기준일, 판본 및 변경 이력을 보존해요.
6. 기존 Oracle DB 구조와 데이터 적재 체계를 재사용해요.
7. 실제 법적 시행일 및 종료일이 확인되는 경우에만 유효기간에 반영해요.
8. 자료 기준일, 발행일, 수집일을 법적 시행일로 대체하지 않아요.
9. 신규 판본 적재 시 기존 데이터의 이력을 보존해요.
10. 데이터 갱신은 당분간 수동으로 진행해요.
11. 실시간 API Tool 및 자동 수집 플랫폼 개발은 후속 과제로 분리해요.
12. 공식 파일 확보가 어려운 국가의 기존 데이터는 보존하되, 데이터 사용 정책이 허용하기 전에는 조회·답변에 쓰지 않는다 (2026-12-16 변경, 1.1절).
13. 무단 크롤링 및 이용 권한이 확인되지 않은 데이터 수집을 금지해요.
14. Oracle DB 구조 동결 원칙을 유지한다 (승인된 예외: 관리 테이블 `TCA_DATA_USAGE`, 2026-12-16).
15. 데이터 공급 플랫폼 구축보다 무역 업무 기능 및 RAG 시스템 완성을 우선해요.

보류 중인 EU 유효기간 UPDATE(SQL 134~138)와 미국 HTS API Tool 설계는 삭제하지 않고 후속 참고 자료로 보존해요.

### 6.1 정식 관세율 지원 영역 선정 (2026-12-16 결정)

전 세계 관세율의 자체 관리가 아니라 **공식 기계 판독 파일을 지속적으로 확보할 수 있는 관세 영역의 정확한 비교·조회**를 목표로 해요. 국가는 관세율의 수입 관세 영역을 뜻하며, 원산지·교역 상대국 마스터의 범위를 제한하는 것은 아니에요.

| 구분 | 관세 영역 | 적용 방침 |
|---|---|---|
| 1차 목표 | 한국, 미국, 영국, 대만 | 한국의 기존 자료 유지, 미국 최신 판본 우선 검증. 영국·대만은 공식 파일/이용 조건 확인 후 적재 가능성 검증 |
| 조건부 확대 | EU, 캐나다, 뉴질랜드, 브라질 | 파일 접근·재사용 권한과 관세율 범위, 적재 호환성이 모두 확인된 경우에만 별도 승인 후 추가 |
| 참고 자료 | 기존 적재된 그 외 영역 및 아직 검증되지 않은 판본 | 원본·판본·데이터 보존, 자료 기준일 표시. 최신 관세율 또는 정식 비교 지원으로 간주하지 않음 |

- 1차 목표는 개발 범위 결정이며, 현재 프로그램에서 4개 영역의 최신 데이터가 모두 적재·검증됐다는 뜻이 아니에요. 영국 등 기존 관세 영역에 없는 대상의 마스터 등록 및 적재도 별도 승인 대상으로 해요.
- 정식 비교 지원의 승인 조건: 공식 전체 파일(또는 법적으로 충분한 공식 파일 세트), 저장·가공·사용 권한, 판본·갱신 정보, 필요한 HS 코드/세율 유형/원산지 조건/근거의 확인, 실제 파일 파싱·Oracle 매핑·대표 세율 검증. 법적 시행일은 원천 근거가 있을 때만 등록해요.
- 후보 영역과 검증 완료 영역을 구분해요. 기존 참고 자료는 정식 지원 목록에 혼합하지 않고, 사용자가 해당 영역을 명시해도 관세율을 답에 쓰지 않으며 지원 범위가 아님을 안내해요. 실제 적용세율 확정은 유효기간과 업무 규칙·예외 조건까지 검증한 범위로 제한해요.
- 기존 6절 12항은 참고 자료 보존·조회에 적용해요. 국가 범위 축소를 이유로 기존 데이터·국가 마스터·품목 코드·원천 자료를 삭제하거나 DB 구조를 변경하지 않아요.
- 공식 파일 수동 확보 및 기존 적재기 재사용을 우선해요. 다운로드 차단 우회, 무단 크롤링, 실시간 API Tool, 자동 수집 플랫폼은 개발 범위에서 제외해요. 데이터 적재·갱신은 별도 승인 후 실시해요.
- 공식 파일 확보처, 판본, 라이선스 및 검증 상태는 [데이터_출처_수집방법.md 5절](../01_프로젝트/데이터_출처_수집방법.md#5-공식-파일-기반-관세율-지원-후보-2026-12-16)을 정본으로 관리해요. 국가 추가를 MVP 완료 조건으로 삼지 않아요.

지원 영역 필터는 데이터 사용 정책으로 구현했어요(1.1절). 현재 사용 판정은 한국뿐이며 미국·영국·대만은 목표일 뿐 지원하지 않아요. 신규 적재기와 새 판본 적재는 수행하지 않았어요.

### 6.1.1 목표 영역과 현재 지원 영역 구분 (2026-12-18 확인, 6.1절 결정은 변경하지 않음)

6.1절이 설계 정본이에요. 아래는 2026-12-18 에 Oracle 을 읽기 전용으로 조회하고 문서·소스를 대조해 확인한 현황이며, 정책을 바꾸지 않아요.

**선정 근거로 확인된 것과 확인되지 않은 것**
- 확인됨: 6.1절 본문의 기준("공식 기계 판독 파일을 지속적으로 확보할 수 있는 관세 영역") 과 2026-12-16 사용자 결정(커밋 `243e99e`, `TRADE_HANDOFF.md`). 국가별 공식 제공처·형식·이용 조건 조사는 [데이터_출처_수집방법.md 5절](../01_프로젝트/데이터_출처_수집방법.md#5-공식-파일-기반-관세율-지원-후보-2026-12-16).
- 확인되지 않음: 한국·미국·영국·대만을 이 4곳으로 정한 개별 선정 이유(예: 교역 규모, 사용자 요구)는 저장소 문서에 기록돼 있지 않아요. 추정으로 적지 않으며 사용자 확인 사항으로 남겨요.

| 관세 영역 | 6.1절 구분 | 현재 Oracle 상태 (2026-12-18 읽기 전용 조회) | 현재 서비스 지원 | 공식 확보·이용 권한 (DATA_SOURCES 5절 조사, 2026-12-16, 파일 미다운로드) |
|---|---|---|---|---|
| 한국(KOR) | 1차 목표 | 관세율 380,216행(파일 `kr_tariff_by_item.xlsx`, 적용 연도 2026), 정책 CONDITIONAL·적재 VERIFIED, SQL·RAG·임베딩·그래프 허용 | **지원 (유일)** | 관세청 품목번호별 관세율표, 공공누리 제1유형(출처 표시). 제공 파일명 기준일 2026-02-11 |
| 미국(USA) | 1차 목표 | 관세율 32,251행(`2025년_미국_관세율표_rev32.xlsx`, 관세청 국가별 관세율표 기준일 2025-12-31), 정책 NOT_USE | 미지원 | USITC HTS Archive(CSV/XLSX/JSON), 파일별 Public Domain 표기. 최신 판본 수동 확보·검증 전. DATA_SOURCES 5절에 2026 Revision 24(2026-12-07) 기재, 적재본은 rev32 로 다름 |
| 영국(GBR) | 1차 목표 | **관세 영역 마스터에 없음**, 관세율 0행 | 미지원 | data.gov.uk 공식 UK Global Tariff, OGL v3. 실제 파일·적재·용량 검증 전, 마스터 등록·적재는 별도 승인 |
| 대만(TWN) | 1차 목표 | 관세율 12,582행(`2025년_대만_관세율표.xlsx`, 2025-12-31), 정책 NOT_USE | 미지원 | 재정부 관무서 공공데이터 80871, Open Government Data License v1.0. 파일 의미·최신성 검증 전 |

- 현재 서비스가 관세율을 답하는 영역은 한국 한 곳이에요. 한국 수입 관세율 행의 유효종료일은 `20261231` 이 357,438행(94%)이며 2027-01-01 부터는 "자료 미확보"로 답해요(위 목표 범위 조정 결정).
- 적재돼 있으나 `NOT_USE` 인 외국 영역은 미국·대만 외 EU·일본·멕시코·말레이시아·싱가포르·베트남·중국·인도·호주 9곳이에요(모두 관세청 「국가별 관세율표_20251231」 원천, 판정 사유 "공식 파일 확보·검증 전이라 서비스 지원 범위에서 제외", EU 는 "공식 파일·이용 조건 확인 전까지 보류"). 따라서 영역 마스터에 있는 외국 영역 중 관세율이 적재된 곳은 11곳이고(한국 제외), 영국은 없어요. 베트남·중국·인도·호주는 참고 자료로 보존되며 지원 목록이 아니에요.
- `TCA_SOURCE_TERMS` 에는 위 원천 모두 최신 이용 조건 판정이 `ALLOWED` 이고 SQL·RAG·임베딩·그래프 허용 플래그가 1 이에요. 이용 조건과 별개로 사용 판정(`TCA_DATA_USAGE`)이 `NOT_USE` 이므로 서비스에서 쓰지 않아요. 이 허용 판정이 위 외국 공식 파일(USITC·UK·대만)의 이용 권한을 뜻하지는 않아요.
- **협정관세 지원 범위:** 서비스는 한미 FTA만 지원하고, 아래 다른 부호의 FTA 세율은 DB에 보관만 해요. 한국 자료는 관세율 구분 224종(부호)으로 협정·특혜를 표현하며 `AGREEMENT_LABEL` 은 0종이에요(원산지 열 0종). 미국 자료의 협정 표기는 1종, 구분 2종이에요. 거래별 원산지·용도 조건은 판정하지 않으며 한국 관세율 답변에 같은 안내를 붙여요(`data_usage_service.usage_notices`). 미국·영국·대만의 협정관세 지원 범위는 새 판본 확보·적재 전이므로 정의되지 않았어요.
- 한계: 이 표는 1차 목표 영역의 "지원 완료"를 뜻하지 않아요. 사용 판정을 바꾸거나 새 판본을 적재하는 일은 별도 승인 대상이에요.

**프로젝트 범위·평가 기준 (2026-12-18 사용자 결정)**
- 데이터와 평가 기준은 2026년 12월로 한정해요. 2027년 관세율 확보·갱신·자동화는 이번 프로젝트 범위에서 제외해요.
- 평가 질문의 적용 기준일은 2026-12-18 로 통일하고, 그날 유효한 데이터만 써요.
- 6.1절의 목표 지원 영역 정책은 유지해요. 성능·답변 품질 검증은 현재 지원되는 한국 수입 업무를 중심으로 해요. 외국 영역 질문은 지원 범위 아님 안내 확인용으로만 둬요.
- 한국 관세율은 2026-12-18 시점에 유효종료일이 2026-12-31 이상인 행이 대부분이에요(위 조회: 357,438행이 2026-12-31 종료). 기준일 2026-12-18 평가에는 영향이 없어요. 평가 질문의 실제 유효 행 수는 질문 구성 시 읽기 전용으로 확인해요.

**과거 문서의 베트남·중국·인도·호주 표기 (확인 결과)**
- "베트남, 중국, 인도, 호주" 4개국은 지원 정책이 아니에요. 이 조합은 `local_docs/reports/trade/HOP_QUESTION_CANDIDATES.md` 의 2홉 후보 질문 2H-G06("얼려 먹는 과일 아이스바를 베트남, 중국, 인도, 호주에 수출하면 관세가 얼마씩인가요?")에만 한 묶음으로 나타나며, 선택 사유는 "4개국이 모두 번호 1개라 비교표가 깔끔함"이에요(2026-12-11, 데이터 사용 정책 적용 전). 이 질문은 화면 예시 목록(`SCREEN_EXAMPLES.json`)에도 들어 있어요.
- 평가 질문 세트(`QUESTION_SET.json`)에는 호주가 없고 베트남·인도 질문이 있으며, 외국 관세율을 묻는 15개는 모두 `FOREIGN_TARIFF_NOT_SUPPORTED`(관세율 부분은 "지원 범위 아님" 안내가 기대 결과)예요. `SUPPORTED` 로 한국 관세율을 묻는 문항은 G02 한 개예요.
- Baseline D01(베트남 수출)이 관세율 문서 없는 경로였던 이유는 정책이 베트남 관세율을 막기 때문이에요. Baseline 결과는 삭제하지 않고 한계로 기록해요.
- 화면 예시 중 외국 관세율을 답하던 예시는 2026-12-16 정책 적용 전 기록이므로 현재 동작과 같다고 보지 않아요(현재 동작은 재검증하지 않았어요).

## 7. 네 패키지 직접 검증 안내 (2026-12-16)

`simple`, `simple_project`, `simple_graph`, `simple_project_graph` 는 서로 import 하지 않는 독립 프로젝트예요. 아래에서 `<패키지>` 는 이 이름 가운데 하나이고, 소스는 `src/trade_compliance_assistant/<패키지>/` 에 있어요.

### 7.1 구조와 실행

| 항목 | simple | simple_project | simple_graph | simple_project_graph |
|---|---|---|---|---|
| 그래프 탐색 | 없음 | 없음 | 있음 | 있음 |
| 검사 | 코드 검사 | Verification Agent, 복구 1회 | 코드 검사 | Verification Agent, 복구 1회 |
| Guardrails·Langfuse | 없음 | 있음 | 없음 | 있음 |
| Controller 파일 | `controller/trade_controller.py` | `controller/trade_controller.py` | `controller/trade_graph_controller.py` | `controller/trade_graph_controller.py` |

```bash
uv run python -m trade_compliance_assistant.<패키지>.main "질문"
uv run streamlit run src/trade_compliance_assistant/<패키지>/view/streamlit_app.py
```

`--search-only`(답변 생성 없이 검색)는 네 패키지 모두, `--verbose`(SQL 로그 출력)는 `simple`·`simple_graph` 에 있어요. 실행하면 OpenAI API 비용이 들어요.

### 7.2 Agent 별 소스

| Agent | 파일 |
|---|---|
| Supervisor (규칙) | `service/trade_supervisor_service.py` |
| Agent 실행·State | `service/trade_workflow_service.py` (`plan_work`, `retrieval_work`, `graph_work`, `data_work`, `answer_work`, `verification_work`) |
| Planner | `service/trade_planner_service.py`, `service/question_analysis_service.py` |
| Retrieval, Data | `service/trade_search_service.py`, `repository/trade_repository.py` |
| Graph (`*_graph`) | `service/trade_graph_search_service.py`, `repository/trade_graph_repository.py` |
| Answer | `service/trade_answer_service.py` |
| Verification (project) | `service/trade_verification_service.py` |
| Guardrails (project) | `service/trade_guard_service.py`, `service/guardrails_config/` |
| 데이터 사용 정책 | `service/data_usage_service.py` |

### 7.3 SQL, 바인드 변수, Oracle 원천 테이블

SQL 은 모두 `<패키지>/repository/trade_repository.sql` 에 있고 네 패키지의 문장별 테이블·바인드 이름은 같아요. 테이블은 `TRADE_COMPLIANCE_ASSISTANT` 스키마예요. 업무 설명은 [Oracle_테이블_정의서.md](../03_데이터베이스/Oracle_테이블_정의서.md).

| 문장 | 테이블 | 바인드 |
|---|---|---|
| `select_usage_policy` | TCA_DATA_USAGE, TCA_SOURCE_ARTIFACT, TCA_SOURCE_TERMS | - |
| `select_territories` / `select_sources` | TCA_TERRITORY / TCA_DATA_SOURCE, TCA_SOURCE_TERMS | - |
| `select_chunks` (BM25 대상) | TCA_DOC_SEM_CHUNK, TCA_DOC, TCA_DOC_LOC, TCA_CLSF_DCSN_EVD, TCA_DATA_SOURCE | `CASE_IDS_JSON`, `RULE_IDS_JSON` |
| `select_chunks_by_vector` | TCA_DOC_SEM_CHUNK, TCA_DOC, TCA_DOC_LOC | `QUERY_VECTOR`, `DOCUMENT_KIND`, `ARTIFACT_IDS_JSON`, `LIMIT_COUNT` |
| `select_decisions` | TCA_CLSF_DCSN, TCA_CLSF_DCSN_EVD, TCA_DOC, TCA_DOC_LOC, TCA_DATA_SOURCE | `IDS_JSON`, `ARTIFACT_IDS_JSON` |
| `select_decision_items` | TCA_CLSF_DCSN_ITEM | `IDS_JSON` |
| `select_decision_ids_by_entry` | TCA_CLSF_DCSN, TCA_CLSF_DCSN_EVD, TCA_DOC_LOC | `ENTRIES_JSON`, `ARTIFACT_IDS_JSON` |
| `select_hs_headings` | TCA_HS_CD, TCA_HS_CD_EVD, TCA_HS_EDITION | `ARTIFACT_IDS_JSON`, `AS_OF_DATE` |
| `select_tariff_artifacts` | TCA_TARIFF_ENTRY, TCA_SOURCE_ARTIFACT, TCA_TERRITORY | `TERRITORIES_JSON` |
| `select_rates` | TCA_TARIFF_ENTRY, TCA_TARIFF_COMPONENT, TCA_TERRITORY, TCA_HS_CD 등 | `TERRITORIES_JSON`, `HS6_JSON`, `ARTIFACT_IDS_JSON`, `NAME_IDS_JSON`, `CONFIRMED_ONLY`, `AS_OF_DATE` |

**실제 실행한 SQL** 은 `logs/trade_compliance_assistant/<패키지>/<날짜>/replay.sql` 에 바인드 값을 채운 형태로 남아요. 벡터 검색은 1536개 값이 문자열로 들어가 SQL 도구에 그대로 붙이면 길이 제한에 걸릴 수 있어요(확인하지 않았어요). 그때는 벡터 문자열 자리를 저장된 청크의 벡터로 바꿔 실행할 수 있어요.

```sql
(SELECT EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK WHERE DOC_ID = :DOC_ID AND SEM_CHUNK_NO = :SEM_CHUNK_NO)
```

### 7.4 Vector Search, BM25, RRF

모두 `service/trade_search_service.py` 에 있어요. 벡터 검색은 `search` → `select_chunks_by_vector`(코사인 거리), BM25 는 `Corpus` 클래스(`select_chunks` 로 읽은 청크를 Kiwi 형태소로 나눠 메모리에서 계산), 결합은 `rrf_fusion`(상수는 `config.py`)이에요. project 계열은 여러 검색어의 결과를 `merge_hits` 로 합쳐요.

BM25 는 SQL 로그에 남지 않아요. 청크별 벡터·키워드·최종 순위는 Streamlit 화면의 검색 순위 표(결과의 `chunk_hits`)에서 봐요. `select_chunks` 는 프로세스에서 처음 읽을 때만 기록될 수 있어요.

### 7.5 Cypher 와 Neo4j 구조

`*_graph/repository/trade_graph_repository.cypher` 의 `reclassification`, `same_hs6`, `same_rule`, `hs_hierarchy` 4종이에요. 파라미터는 `entries`(시작 연번), `codes`, `locators`, `limit`, 허용 원천 `decision_sources`·`rule_sources`·`code_sources` 이며, 실행 문장과 값은 `replay.cypher` 에 남아요(문장 설명 주석은 `// name:` 줄 아래에 있어 그 문장 안에 기록돼요).

노드는 `TCA_DECISION`, `TCA_DECISION_ITEM`, `TCA_HS_CODE`, `TCA_HS6`, `TCA_RULE`, `TCA_PRIOR_REF` 이에요. 속성·관계·원천 SQL·직접 검증 쿼리는 [Neo4j_초기_그래프_설계.md](../06_작업이력/설계/Neo4j_초기_그래프_설계.md) 에 있어요. 같은 DB 의 `SG_` 그래프는 다른 프로젝트 것이므로 건드리지 않아요.

### 7.6 REQUEST_ID 추적

| 패키지 | REQUEST_ID 확인 | 함께 볼 것 |
|---|---|---|
| `simple` | `replay.sql` 의 `REQUEST START` 블록(질문 문장으로 찾음) | CLI·화면의 처리 경로 |
| `simple_project` | `replay.sql` 의 `REQUEST START` 블록 | Langfuse Trace(설정된 경우) |
| `simple_graph` | CLI 출력 | `replay.cypher`, `performance.log`, `trace.jsonl` |
| `simple_project_graph` | CLI 출력 | `replay.cypher`, `performance.log`, `trace.jsonl`(`trace_id`), Langfuse |

한 프로세스에서 여러 패키지를 함께 실행하면 로그 파일 처리기가 처음 실행한 패키지의 것 하나만 붙어 뒤 패키지의 기록도 그 파일에 쌓여요. 직접 검증은 패키지마다 따로 실행해요(위의 CLI·Streamlit 명령은 그렇게 동작해요).

### 7.7 무료 기본 동작 비교 (2026-12-16)

LLM·임베딩·Guardrails 판정은 모의, Oracle·Neo4j 는 실제 읽기 전용이에요. 질문 임베딩은 저장된 청크 벡터 하나를 모든 질문에 썼으므로 **벡터 검색 순위와 답변 문장의 품질은 평가 대상이 아니에요.**

| 질문 | simple | simple_project | simple_graph | simple_project_graph |
|---|---|---|---|---|
| 품목분류 | 응답 | 응답 (Data Agent 가 HS 후보 선택) | simple 과 같음 | simple_project 와 같음 |
| 관세율 (한국) | 응답, 근거 1 | 응답, 근거 1 | 같음 | 같음 |
| 개념·통칙 | 응답, 근거 8 | 응답, 근거 10 (규정 우선) | simple 과 같음 | simple_project 와 같음 |
| 관계 (연번 473 재변경) | 응답, 근거 8, 그래프 없음 | 응답, 근거 8, 그래프 없음 | Graph Agent, 근거 9 (후보 660 추가) | Graph Agent, 근거 9 |
| 정책 제한 (베트남 관세율) | 보류 `POLICY_RESTRICTED` | 분류만 안내, 관세율 제외 | simple 과 같음 | simple_project 와 같음 |
| 범위 밖 | 보류 | 보류 | 보류 | 보류 |

- 정책: 네 패키지 모두 베트남 관세율이 근거와 답변 입력에 들어가지 않았어요.
- 검색: 분류 질문의 결정 근거와 순위는 네 패키지가 같았어요(벡터·키워드 순위가 있는 청크 각 13개).
- 검사·복구: `simple`·`simple_graph` 는 없는 세율을 쓴 답을 `CHECK_FAILED` 로 보류하고 다시 만들지 않아요. project 계열은 근거 부족이면 재검색, 근거 불일치면 재생성을 1회 해요.
- 실행: 네 패키지의 CLI 와 Streamlit(질문 입력 후 실행)이 예외 없이 끝났고, 한 패키지를 import 할 때 다른 패키지는 로드되지 않았어요.
- 시험: 무역 시험과 의존성 검사 311개 통과, 2개 실패, 3개 건너뜀. 실패 2건은 `research/` 의 조사 스크립트가 쓰는 `runsql` 의 의존성 선언·import 검사(기존 문제)이고, 건너뜀 3건은 이전 `TC_` 모델 시험 파일(`test_trade_oracle_database.py`, `test_trade_oracle_rules.py`, `test_trade_oracle_graph_database.py`)이에요.
- 확인하지 않은 것: 실제 LLM·임베딩·Guardrails 판정, Langfuse 서버 전송, 브라우저에서 띄운 화면.

후속 과제(이번에 고치지 않음): 그래프가 없는 패키지는 관계를 묻는 질문에 "관계는 확인하지 않는다"는 안내를 코드로 붙이지 않아요. 개념 질문의 규정 선택이 두 계열에서 달라요. 위의 로그 파일 처리기 동작.

### 7.8 실제 모델 확인 (2026-12-16, 그래프 두 패키지)

`simple_graph`·`simple_project_graph` 를 화면에서 질문 3건씩 한 번 실행했어요. OpenAI 호출 41회, 추정 $0.018(기록한 정가 기준, 청구액 아님).

| 질문 | simple_graph | simple_project_graph |
|---|---|---|
| 립스틱 품목번호와 한국 관세율 | 응답. 후보 3304.91 을 립스틱에 적용할 수 없다고 답함 | 같은 결론. 첫 답이 근거 부족이라 재검색 1회 |
| 연번 473 재변경, 같은 번호 사례 | 응답. 후보 660, 같은 HS6 536·85 | 같은 경로. 첫 답이 후보를 확정처럼 써 검증에서 걸려 재생성 1회 |
| 330499 베트남 수출 관세율 | 보류 `POLICY_RESTRICTED` | 관세율 제외를 알리고 분류 사례 안내 |

- Guardrails(질문·근거·답변)는 모두 통과 판정이었어요. 차단 판정은 실제 모델로 확인하지 않았어요.
- Langfuse 서버에 3건이 도착했고, 조회한 관측 항목에 입력·출력 원문과 질문 문장은 없었어요.
- 기록: `logs/trade_compliance_assistant/verification/real_20261216/<패키지>/` 의 `sql.log`, `cypher.log`, `trace.jsonl`, `results.jsonl`(Git 제외, 당시 파일 이름). 모의 시험 기록과 섞이지 않아요.

품질 후속 과제: 립스틱 후보에 3304.10(입술 화장품)이 오르지 않아요. `simple_graph` 의 관계 답변에 후보 결정의 번호를 "변경했습니다"라고 적은 문장이 있었어요(답 전체는 후보라고 밝혔어요). `simple_project_graph` 답변에 `[확인하지 못한 것]` 이라는 항목 이름이 근거 표시처럼 남았어요.
