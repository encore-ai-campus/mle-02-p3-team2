# Oracle Simple RAG 가이드 — 품목분류·관세 지원

복합·세트 물품의 **품목분류 후보**를 과거 결정 사례와 해석 규정으로 설명하고, 국가별 **관세율**을 DB 에서 조회해 함께 보여 주는 RAG 다.
패키지: `src/my_project_archive/trade_compliance_assistant/simple/`, 적재 도구: `.../data_pipeline/`, DB: Oracle `TRADE_COMPLIANCE_ASSISTANT` 스키마의 `TCA_` 테이블.

> 상태 (2026-12-11): DB 구조 적용, 데이터 적재, 임베딩, CLI·Streamlit, 실제 LLM 검증까지 마쳤다.
> 발표 질문은 [PRESENTATION_QUESTIONS.md](PRESENTATION_QUESTIONS.md), 평가용 질문 40개는 [QUESTION_SET.md](QUESTION_SET.md).
> 2026-12-11 에 질문·답변·화면을 쉬운 말 중심으로 고쳤다. 대표 질문의 실제 답변과 판정은 [PRESENTATION_ANSWERS.md](PRESENTATION_ANSWERS.md) (4.4절).
> 이전 `TC_` 모델 구현의 기록은 [ORACLE_TC_RECORD.md](ORACLE_TC_RECORD.md) (지금은 실행할 수 없다).
> `simple_graph`, `simple_project`, `simple_project_graph` 는 아직 새 모델로 다시 개발하지 않아 현재 DB 에서 동작하지 않는다.

## 1. 처리 흐름

```text
질문
 └ ① 질문 분석 (LLM)        물품, 구성품, 수입 관세 영역, HS 코드, 묻는 주제
 └ ② 청크 검색              결정 사례 / 해석 규정 각각
 │    Oracle VECTOR_DISTANCE(COSINE) + BM25 → RRF (LLM 재순위화 없음)
 │    사례가 인용한 통칙·부의 주·류의 주는 코드가 찾아 함께 가져온다
 └ ③ 구성품별 HS 후보 (LLM)  검색한 사례의 결정 번호 + 품명 검색 결과 안에서만 선택
 └ ④ 관세율 SQL 조회         HS 6자리 × 관세 영역
 └ ⑤ 답변 생성 (LLM)
 └ ⑥ 코드 검사              인용 ID, 세율 숫자, HS 번호가 근거에 있는지. 실패하면 답변 보류
```

- 세율은 LLM 이 추정하거나 계산하지 않는다. SQL 조회 값을 인용한다.
- 화면 제목 아래에 접힌 소개 영역 `이 프로그램은 왜 필요한가요?` 가 있다 (고정된 설명, API 호출 없음). 안의 건수와 나라는 데이터를 다시 적재하면 함께 고친다.
- 화면은 답변, 구성품별 분류 후보, 나라별 관세율 비교표, 공식 출처, 더 확인할 것을 먼저 보여 준다.
  **RAG 검색 결과**(사례·원문, 유사도·순위)와 **SQL 조회 결과**(세율, 원천 파일 행)는 아래 `상세 보기` 탭에 나눠 둔다.
- 데이터에 없는 관세 영역, 업무와 무관한 질문, 근거가 없는 질문은 보류한다.
- HS 번호는 입력이 아니라 결과다. 상품 설명으로 사례를 찾고, 그 번호로 세율을 조회한다. 번호를 직접 적으면 바로 조회한다.
- 질문 분석은 쉬운 말에 정식 용어·영문 품명을 덧붙여 검색한다.
- 답변은 결론 → 품목분류 → 이유 → 관세율 → 더 확인할 것 순서의 쉬운 말로 쓰게 한다.
- 화면과 CLI 는 `[CASE:376]` 같은 근거 ID 를 `고시 연번 376` 같은 출처명으로 바꿔 보여 준다. ID 는 상세 보기에 남는다.
- 분류와 FTA 적용 여부를 확정하지 않는다. LangGraph·Agent 는 쓰지 않는다.

| 파일 | 역할 |
|---|---|
| `trade_controller.py` | 실행 순서와 자원 관리 |
| `question_analysis_service.py` | 질문 분석 |
| `trade_search_service.py` | 검색(RRF), 인용 규정 추적, HS 후보, 관세율 조회 대상 결정 |
| `trade_answer_service.py` | 답변 생성, 코드 검사, 주의 문구 |
| `trade_repository.py` / `.sql` | Oracle 조회 (Common `OracleDbSession`, 읽기 전용, ADMIN 거부) |
| `main.py`, `streamlit_app.py`, `result_view.py` | CLI 와 화면 |

## 2. 실행

`.env` 에 `ORACLE_*`(Wallet)와 `OPENAI_API_KEY` 가 필요하다. PostgreSQL·Neo4j 는 쓰지 않는다.

```bash
uv run streamlit run src/my_project_archive/trade_compliance_assistant/simple/streamlit_app.py

uv run python -m my_project_archive.trade_compliance_assistant.simple.main "HS 330499 를 베트남에 수출할 때 관세율은?"
uv run python -m my_project_archive.trade_compliance_assistant.simple.main "질문" --search-only   # 답변 생성 없이 검색만
uv run python -m my_project_archive.trade_compliance_assistant.simple.main "질문" --verbose       # SQL 로그 출력
```

질문 한 건에 걸리는 시간은 분류 질문 약 15~18초, HS 코드를 적은 세율 질문 약 3~6초였다(첫 질문은 검색 자료를 읽느라 더 걸린다).

## 3. 데이터와 적재

### 3.1 원천

수집 방법과 파일 확인값은 [DATA_SOURCES.md](DATA_SOURCES.md).

| 자료 | 제공 | 이용 조건 | 파일 위치 |
|---|---|---|---|
| HS 부호, 단위별 품목명 (2026) | 관세청 | 공공누리 제1유형 | `research/trade_compliance_assistant/data/raw/` |
| 국가별 관세율표 (2025) | 관세청 | 공공누리 제1유형. 법적 효력 없는 참고자료 | 같은 곳 |
| 품목번호별 관세율표 (한국) | 관세청 | 공공누리 제1유형 | 같은 곳 |
| [국가·지역별 표준코드](https://www.data.go.kr/data/15076566/fileData.do) | 외교부 | 이용허락범위 제한 없음 | `data/trade_compliance_assistant/raw/country_codes/mofa_country_codes.csv` |
| [품목분류 변경고시 제2026-55호 별표](https://www.law.go.kr/LSW/flDownload.do?flSeq=169130593) (PDF) | 관세청 | 저작권법 제7조 (고시) | `data/trade_compliance_assistant/raw/notice/classification_change_notice_2026-55.pdf` |
| [관세법 별표 관세율표](http://www.law.go.kr/BYL/grtFile/law0015562022123119186KC_000000E.hwp) (HWP, 2022-12-31 개정) | 대한민국 | 저작권법 제7조 (법령) | `data/trade_compliance_assistant/raw/tariff_schedule/customs_act_tariff_schedule_20221231.hwp` |

`data/` 는 Git 에 넣지 않으므로 다른 PC 에서는 위 링크에서 받아 같은 경로에 둔다.
이용 조건이 확인되지 않은 CLIP 품목분류 사례, FTA 포털 자료, UN HS 연계표는 쓰지 않는다.

### 3.2 DB 구조

테이블 27개 ([설계](database/02_ENTITY_TABLE_DESIGN.md), [명세](database/05_TABLE_SPECIFICATION.md)). 빈 스키마에는
`database/oracle/trade_compliance_assistant/` 의 `06 → 07 → 08 → 09` 를 실행한다. `12_verify_final_model.sql` 이 검증 SQL 이다.

### 3.3 적재 순서

`--execute` 없이 실행하면 건수만 출력한다. 업무 키가 없는 행만 넣으므로 중간에 끊기면 다시 실행한다.

대량 적재 전에는 테이블스페이스 여유 공간을 확인하고, 전후로 `verify_schema_isolation capture` / `compare` 를 실행해
다른 스키마에 영향이 없는지 본다.

```bash
P=my_project_archive.trade_compliance_assistant.data_pipeline
uv run python -m $P.load_reference_data --execute        # 출처, 국가, 관세 영역, HS 코드
uv run python -m $P.load_tariff_data --execute           # 관세율 (약 67만 행, 수십 분)
uv run python -m $P.load_documents --execute             # 고시·관세율표 원문, 위치, 결정
uv run python -m $P.build_chunks --execute --embed       # 청크와 임베딩 (유료, 약 $0.012)
uv run python -m $P.verify_load                          # 원천 대조·관계·벡터 검사 (읽기)
```

### 3.4 청크와 임베딩

- 결정 사례는 연번 하나, 규정은 통칙 한 호 또는 부·류 하나의 주를 한 청크로 한다. 1,200토큰을 넘을 때만 나눈다
  (연번의 97% 가 그대로 한 청크). 규정은 주의 호 경계에서, 연번은 줄 경계에서 약 100토큰을 겹쳐 나눈다.
- 임베딩 입력은 "상위 문맥 머리말 + 본문". `text-embedding-3-small` 1536차원, `VECTOR(1536, FLOAT32)`.
- 벡터 인덱스 없이 정확 검색한다 (887건).
- 요금표와 품목표는 임베딩하지 않는다.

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

- 모든 행 수가 원천에서 다시 계산한 값과 같다. 논리 관계 64개의 고아 행 0.
- 적재기를 다시 실행하면 신규 0건, 임베딩 재호출 0건.
- 구조: 테이블 27, 컬럼 410, PK 27, 조회 인덱스 25, 시퀀스 9, 물리 FK 0, 한글 코멘트 누락 0.
  그래프 전용 테이블 5개·시퀀스 3개는 2026-12-11 에 삭제했다 (`15_proposed_drop_graph_tables.sql`, 복구 `15_restore_graph_tables.sql`). 업무 데이터 1,672,683행·임베딩 887건은 그대로다.

### 4.2 검색·답변

- 실제 LLM 으로 분류(단일 호·복수 세번·구성품별), 통칙, 한국·베트남 세율, 사례+세율 결합, 보류 질문을 실행했다
  ([결과](PRESENTATION_RESULTS_BEFORE.md), 질문·답변 개선 전 코드).
- 첫 지시문에서는 "하나로 확정할 수 없다"를 보류로 분류하는 일이 있어, 보류 조건을 "근거에 관련 내용이 전혀 없을 때"로 좁혔다.
- 브라우저에서 Streamlit 화면의 질문 실행을 확인했다.

### 4.3 테스트

```bash
uv run pytest tests/trade_oracle -q                                            # API·DB 없는 규칙 테스트
TRADE_TCA_INTEGRATION=1 uv run pytest tests/trade_oracle/test_trade_tca_database.py -q   # 실제 Oracle, 읽기 전용
```

`TRADE_ORACLE_INTEGRATION=1` 로 켜는 이전 통합 테스트는 제거된 `TC_` 모델용이라 현재 DB 에서는 실패한다.

### 4.4 질문·답변 개선 후의 확인 범위

| 확인한 것 | 방법 |
|---|---|
| 질문 40개의 예상 번호가 결정 원문에 있고, 2홉 13개의 세율이 조회됨 | DB 읽기 전용 대조 |
| 쉬운 말 질문의 사례 검색 (32개 중 기대 사례 1위 28개, 5위 안 31개) | 키워드 검색만 |
| 비교표·출처명·품목명 | 실제 DB 값으로 테스트 |
| 새 화면 | 이전에 저장한 실행 결과를 새 코드로 다시 표시해 브라우저에서 확인 |

대표 질문 11개와 재변경 사례(F04)를 OpenAI API 로 실행했다 (요청 80회, 약 $0.040). [결과와 남은 문제](PRESENTATION_ANSWERS.md).

**확인하지 않은 것:** 나머지 질문 28개의 LLM 답변. 보완한 최종 코드로 11개를 처음부터 끝까지 다시 실행하는 것.

최종 발표 질문 5개는 최종 코드로 처음부터 끝까지 다시 실행했다 (요청 31회, 약 $0.014, [기록](FINAL_QUESTIONS_RUN.md)).

## 5. 한계

### 답변과 화면 표시

답변 생성에는 질문의 결론을 먼저 짧게 제시하고, 품목의 의미와 분류 이유를 쉬운 말로 설명하도록 요청한다. 관세율은 국가·협정별로 구분하고 적용 조건과 추가 확인 사항을 안내한다. 구체적인 원산지 조건이나 서류는 근거 없이 단정하지 않으며 관세액을 계산하지 않는다. 질문에 필요한 항목만 사용한다.

화면은 답변 첫 단락을 강조하고, 검색된 구성품별 품목분류 후보와 SQL 결과의 국가·해당 국가의 번호·일반 및 협정별 관세율 비교표, 답변과 표에 쓰인 공식 출처와 확인 사항을 제공한다. 관세율 자료가 있으면 생성 답변의 퍼센트 숫자, 무관세 단정은 코드 검사에서 보류한다. 6자리를 넘는 품목번호는 근거(결정 원문·관세율 조회 결과)에 있고 어느 나라 번호인지 맞게 적힌 경우만 허용한다. 수치는 해당 국가·번호·협정이 연결된 조회 행으로만 제시하고, AI는 일반적인 의미와 확인 사항을 설명한다. 복합·조건부 세율은 원문을 그대로 보여 준다. CLI도 세율 조회 원문을 별도로 보여 준다.

후보와 조회 세율은 해당 상품의 확정 결과가 아니다. 같은 HS 6자리의 각국 번호는 후보 조회 결과이며 각국의 최종 분류는 별도 확인해야 한다. 코드 검사는 자연어의 모든 잘못된 세율 표현이나 원산지 적용 조건을 완전하게 판별하지 못한다. 관세율 원천과 최신 기준, 실제 적용 조건을 확인해야 한다. 원문과 검색 점수, SQL 조회 행은 상세 보기에서 확인한다. 인형과 인형 옷 질문은 알려진 오류 때문에 화면 예시에서 제외하고 평가 세트에는 유지한다.

화면 예시는 2026-12-11 현재 CPU·냉각팬, 상·하의 실내복, 유모차 세트의 베트남 수출, 실내복의 구성품별 베트남 세율, 이어폰의 미국·인도 세율 비교 다섯 질문이다. 각 질문은 해당 시점 코드로 실제 Oracle 조회와 OpenAI 답변을 한 번 실행해 확인했다. 모델 응답과 검색은 매번 달라지므로 반복 실행의 안정성이나 최종 품목분류를 보증하지 않는다. 근거가 부족하거나 검증에 실패한 직접 질문은 보류한다. 자료 부족·미검증·산업용 등 화면에서 제외한 질문은 평가 질문 세트에 보존한다.

- 결정 사례는 변경고시 685건뿐이다. 본문을 연번으로 나누지 못한 5건(538, 546, 567, 601, 658)은 목차 정보만 있다.
- 결정 번호는 자동 추출 값이다. 단일·복수 세번 판정은 사람이 검증하지 않아 모두 `UNVERIFIED` 다.
- 해석 규정은 2022-12-31 개정 별표 기준이다. 해설서는 없다.
- 국가별 관세율은 11개 관세 영역(미국, EU, 중국, 베트남, 일본, 인도, 대만, 멕시코, 싱가포르, 호주, 말레이시아)과 한국이다.
  원천 압축 파일의 다른 나라 자료는 가공하지 않았다.
- 국가별 세율 중 해석하지 못한 표기(약 2만 행)는 원문만 보여 준다.
- 한국 세율 구분 부호의 뜻, 일부 통화·단위는 원천에 없다.
- 원산지결정기준, 무역규제, 전략물자는 새 모델에 적재하지 않았다.
- 같은 물품이 뒤의 고시에서 다시 바뀌어도 앞 결정이 "유효"로 남은 경우가 있다 (연번 446 의 물품은 585 에서 다시 변경).
  답변 지시문은 번호가 다른 결정이 함께 검색되면 늦은 결정을 먼저 말하게 한다. 이전 결정만 검색되면 옛 결론을 답한다.
- HS 후보의 부·류 주를 따라가 근거에 넣지는 않는다. 부속품 규정처럼 후보 쪽 주에 답이 있으면 놓칠 수 있다.
- 국가 마스터에서 원천의 코드가 빈 나미비아는 제외했다.
