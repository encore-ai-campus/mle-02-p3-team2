# simple_project 데이터 조회 상세설계 (Oracle 통합 SQL 실전형)

`simple_project` 패키지가 질문 하나를 처리할 때 **어떤 SQL을, 어떤 순서로, 어떤 조건과 값으로 실행하는지**를 실제 소스 기준으로 설명한다. 이 패키지는 벡터 검색·RRF 결합·상위 후보 선정을 SQL 한 문장(`select_fused_chunks`)으로, 결정 원문과 번호 항목을 SQL 한 문장(`select_decisions`)으로 처리하는 **실전형**이다. 이 문서만 읽어도 `simple_project`의 데이터 조회 과정 전체를 이해할 수 있게 썼다. 네 패키지의 간략한 비교는 [데이터 조회 상세설계 종합 안내](데이터_조회_상세설계.md)에 있다.

문서 목차: [종합 안내](데이터_조회_상세설계.md) · [README](../README.md) · [Oracle RAG 설계](Oracle_RAG_설계.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [Oracle 테이블 정의서](../03_데이터베이스/Oracle_테이블_정의서.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)

## 목차

- [0. 문서 기준과 읽는 방법](#0-문서-기준과-읽는-방법)
- [1. 패키지 개요와 사용 테이블](#1-패키지-개요와-사용-테이블)
- [2. 실행 경로와 쿼리 호출 순서](#2-실행-경로와-쿼리-호출-순서)
- [3. 쿼리 상세 (실행 순서)](#3-쿼리-상세-실행-순서)
  - [3.1 `select_schema_check`](#31-select_schema_check-업무-테이블-접근-확인) · [3.2 `select_territories`](#32-select_territories-관세-영역-이름) · [3.3 `select_sources`](#33-select_sources-출처-표시-정보) · [3.4 `select_usage_policy`](#34-select_usage_policy-원천-파일별-사용-판정)
  - [3.5 `select_chunks`](#35-select_chunks-bm25-색인용-청크-전체-읽기) · [3.6 `select_hs_headings`](#36-select_hs_headings-hs6-품명과-상위-호-품명) · [3.7 `select_tariff_artifacts`](#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일) · [3.8 `select_fused_chunks`](#38-select_fused_chunks-벡터-검색rrf상위-후보-통합-sql)
  - [3.9 `select_decision_ids_by_entry`](#39-select_decision_ids_by_entry-질문-연번--결정-id) · [3.10 `select_decisions`](#310-select_decisions-결정-원문과-번호-항목-통합-sql) · [3.11 `select_rates`](#311-select_rates-관세율) · [3.12 실행 경로에 없는 비교용 문장](#312-실행-경로에-없는-비교용-문장)
- [4. Python 처리와 데이터 전달](#4-python-처리와-데이터-전달)
- [5. 실제 실행 기록과 성능](#5-실제-실행-기록과-성능)
- [6. 현재 구현의 한계](#6-현재-구현의-한계)
- [7. 검증과 미확인](#7-검증과-미확인)
- [8. 관련 문서](#8-관련-문서)

## 0. 문서 기준과 읽는 방법

### 0.1 작성 기준

| 항목 | 내용 |
|---|---|
| 작성일 | 2026-12-20 (기존 통합 문서 `데이터_조회_상세설계.md`의 `simple_project` 내용과 6.2절 통합 쿼리를 옮기고 실행 경로를 소스로 다시 확인) |
| 기준 소스 | 개인 아카이브 `main` `5060eb6`, 팀 저장소 `main` `34d76c2`. 두 저장소의 `simple_project` 소스는 import 경로(`my_project_archive.` 접두)만 다르고 SQL·호출 경로는 같다. 통합 쿼리는 아카이브 `c8d054b`(2026-12-19)에서 적용되었다 |
| SQL 파일 | [`simple_project/repository/trade_repository.sql`](../../simple_project/repository/trade_repository.sql) (조회 문장 13개, 모두 `SELECT`. 그중 11개가 질문 처리 경로에서 실행되고 2개는 비교용으로만 남아 있다, 3.12절) |
| 호출 경로 | [`trade_controller.py`](../../simple_project/controller/trade_controller.py) → [`trade_workflow_service.py`](../../simple_project/service/trade_workflow_service.py) → [`trade_supervisor_service.py`](../../simple_project/service/trade_supervisor_service.py)·[`trade_planner_service.py`](../../simple_project/service/trade_planner_service.py)·[`trade_search_service.py`](../../simple_project/service/trade_search_service.py) → [`trade_repository.py`](../../simple_project/repository/trade_repository.py) |
| DB 접속·API | 이 문서 작업에서는 DB에 접속하지 않았고 유료 API를 호출하지 않았다. 실행 결과는 기존 기록을 근거 표시와 함께 옮겼다 |

`simple_project`는 기준 모델 `simple`을 바탕으로 정확도·성능을 개선하는 **실전형**이다. 키워드 검색(Kiwi+BM25)과 HS 품명 BM25는 Python에 그대로 두고, 벡터 검색·RRF·상위 후보 선정과 결정 번호 항목 조회만 SQL로 합쳤다. 기본형 분리 SQL의 상세는 [simple 상세설계](simple_데이터_조회_상세설계.md)에 있으며, 이 문서는 `simple_project`가 실제로 실행하는 문장만 설명한다.

### 0.2 근거 표기

| 표기 | 뜻 |
|---|---|
| **[소스]** | 현재 `.sql`·`.py` 소스에서 확인 |
| **[소스·통합]** | 2026-12-19 통합 구현(`c8d054b`)의 소스. 통합 쿼리 원문은 주석까지 글자 그대로 옮겼다 |
| **[로그 12-17]** | 2026-12-17 Oracle 실제 실행 로그 `sql.log`. **통합 전** `simple_project`(분리 SQL)의 실행 기록이다. 바인드 값과 반환 행 수만 있고 행 내용은 없다. Git에서 제외된 내부 기록이다 |
| **[기록 12-11]** | 2026-12-11 Oracle 최종 질문 실행 검증. 당시 스키마·코드 기준이라 결과 값(검색 순위, 세율)만 인용한다 |
| **[실측 12-19]** | 2026-12-19에 읽기 전용(`SET TRANSACTION READ ONLY`)으로 직접 실행한 결과(통합 전 기준값). 시간은 한 번 실행한 왕복 시간이다 |
| **[실측 12-19 통합 후]** | 통합 구현 뒤 44문항 전후 비교 결과([통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)) |
| **[계산]** | 기록된 순위·값으로 이 문서가 산술한 결과 |
| **예시** | 실행 기록이 아닌 설명용 값 |
| **미확인** | 소스로는 정해지나 실행 기록이 없어 확인하지 않은 내용 |

### 0.3 쿼리별 설명 항목

3절의 모든 쿼리는 아래 ①~⑨ 순서로 설명한다.

| 번호 | 항목 | 내용 |
|---|---|---|
| ① | 실행 순서 | 2.2절 표의 순서 번호와 단계 |
| ② | 호출 클래스 및 메서드 | Controller부터 Repository `select()`까지 |
| ③ | 조회 목적 | 이 쿼리가 업무에서 푸는 문제 |
| ④ | 실행 조건 및 시점 | 초기화·요청별·조건부 구분, 캐시 사용 여부 |
| ⑤ | 입력 파라미터 | 바인드 이름, 한글 설명, 값을 만드는 코드 |
| ⑥ | 원본 SQL | 바인드가 남은 전체 문장(한글 주석 포함)과 처리 순서 |
| ⑦ | 복사 실행용 SQL | 바인드를 실제 값으로 바꾼 전체 문장 |
| ⑧ | 조회 결과와 반환 컬럼 | 반환 컬럼 설명과 기록된 실제 결과 |
| ⑨ | 다음 단계에 전달되는 데이터 | 결과를 받아 쓰는 코드와 Agent |

### 0.4 쿼리 표기 규칙

- **원본 SQL**은 소스 문장의 공백·개행·주석만 바꿨다(통합 SQL 두 개 `select_fused_chunks`·`select_decisions`는 주석까지 소스 원문 그대로 두었다). 스키마명, Alias, 함수, 바인드, 조건, 반환 컬럼(토큰)은 소스와 같다(7.1절에서 토큰 단위로 대조). 맨 위 머리글에 조회명·목적·입력·반환·구분을 적고, `SELECT`의 컬럼은 같은 줄 오른쪽 주석에 같은 순서로 한글 명칭을 적는다. 규칙의 정본은 [프로젝트 개발 가이드 6.3절](../01_프로젝트/프로젝트_개발_가이드.md#63-sqlcypher-문서-작성-표준)이다.
- **복사 실행용 SQL**은 원본 SQL의 바인드 변수 자리에 값을 넣은 것이다. 값마다 근거(실제 바인드 값인지 예시인지)를 머리글에 적었다. 질문 임베딩(1,536개 실수)은 문서에 실을 수 없어 [실측 12-19]과 같이 **저장된 청크 `20261211_000001:1`의 임베딩**을 스칼라 서브쿼리로 대신 넣었다. 이 문서 작업에서는 복사 실행용 SQL을 실행하지 않았다.
- SQL 주석은 `--`를 쓰고 한 쿼리 안에서 주석 시작 열을 맞춘다.

### 0.5 색상 범례

그림의 색상 의미는 프로젝트 문서 공통이다([README 범례](../README.md#핵심-구성도)): 보라 Controller·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스(테이블) / 회색 외부 서비스·도구. 점선은 조건부·선택이다.

## 1. 패키지 개요와 사용 테이블

| 항목 | 내용 |
|---|---|
| 조회 패턴 | Oracle **통합 SQL** 기반 RAG(실전형) |
| 진입점 | 화면 [`view/streamlit_app.py`](../../simple_project/view/streamlit_app.py), CLI [`main.py`](../../simple_project/main.py) → `answer_trade_question()` → `TradeController.answer` |
| Agent 순서 | `input_guard` → `supervisor` ⇄ `planner` → `retrieval_agent` → `data_agent` → `answer_agent` → `verification_agent` → `output_guard`. 질문에 따라 일부만 실행하며, 근거가 부족하면 `planner`부터 한 번 다시 찾는다(2.2절 R-9) |
| DB 세션 | `TradeRepository` 하나를 프로세스가 공유한다(`create_resources()`의 `lru_cache`). Common `OracleDbSession`, `read_only=True`, `ADMIN` 거부, 접속 계정 확인 |
| 키워드 검색(BM25) | **Python 메모리**(`Corpus`, Kiwi + `BM25Okapi`). 순위(청크 ID 목록)만 만들어 JSON 바인드로 통합 SQL에 넘긴다 |
| 벡터 검색·RRF·상위 후보 | **Oracle SQL 한 문장** `select_fused_chunks`(검색어마다 1회, 결정 사례·해석 규정을 함께 처리) |
| 결정 원문·품목 | **Oracle SQL 한 문장** `select_decisions`(번호 항목을 `JSON_ARRAYAGG`로 같은 행에 반환). 비교 질문의 후보 확인(`matching_hits`)도 이 문장을 대상당 1회 쓴다 |
| 관세율 | SQL `select_rates`(JOIN, 날짜·협정 조건은 `WHERE`) |
| 결정 사이 관계 탐색 | **없음** |
| 검증 | `verification_agent`와 입출력 Guardrails는 DB를 조회하지 않는다 |
| LLM 역할 | 질문 분석, 재검색 검색어 작성, HS 후보 선택(후보 풀 안에서만), 답변 작성·검증. **LLM은 SQL을 만들지 않고** 고정 문장에 값만 바인드한다 |
| 연결되지 않은 코드 | `advanced_search_service.py`는 질문 처리 경로에 연결되지 않았다(`technique` 인자를 주면 `NotImplementedError`) |

### 1.1 사용 테이블과 역할

실행 경로의 SQL 11개가 읽는 업무 테이블 17개와 데이터 사전 1개(`ALL_TABLES`)다. 업무 테이블은 모두 스키마 `TRADE_COMPLIANCE_ASSISTANT` 소유이며 앱은 읽기 전용으로 접근한다. PK는 현행 스키마 기준이다.

| 테이블 | 한글 역할 | PK | 이 조회에서 쓰는 주요 컬럼 |
|---|---|---|---|
| `TCA_DOC` | 문서(결정 고시 전문, 관세율표 해석 규정) | `DOC_ID` | `DOC_KIND`(`CLASSIFICATION_DECISION`·`CLASSIFICATION_RULE`), `DATA_SOURCE_ID`, `CANONICAL_URL`, `EXTRACTED_BODY`(CLOB) |
| `TCA_DOC_LOC` | 문서 안의 위치(연번·조문 단위) | `DOC_ID, LOC_NO` | `LOC_KIND`, `PARENT_LOC_NO`, `START_OFFSET`, `END_OFFSET`, `SOURCE_LOCATOR`, `SOURCE_ARTIFACT_ID` |
| `TCA_DOC_SEM_CHUNK` | **검색 단위 청크와 임베딩** | `DOC_ID, SEM_CHUNK_NO` | `FIRST_LOC_NO`, `LAST_LOC_NO`, `START_OFFSET`, `CHUNK_BODY`, `EMBEDDING`(VECTOR 1536, FLOAT32) |
| `TCA_CLSF_DCSN` | 품목분류 결정 사례 | `CLSF_DCSN_ID` | `NOTICE_ENTRY_NO`(고시 연번), `ITEM_NM`, `DCSN_REF_NO`, `PUBLISHED_ON`, `DCSN_STATUS_CD`, `SUCCESSOR_ENTRY_RAW`, `GOODS_DESC`, `DCSN_REASON`, `REVIEW_STATE` |
| `TCA_CLSF_DCSN_EVD` | 결정과 근거 위치의 연결 | `CLSF_DCSN_ID, EVD_NO` | `DOC_ID`, `LOC_NO`, `EVD_ROLE`(`DECISION_TEXT`) |
| `TCA_CLSF_DCSN_ITEM` | 결정 품목과 HS 번호 | `CLSF_DCSN_ID, ITEM_NO` | `CD_ROLE_CD`(`PREVIOUS`·`DECIDED`), `HS_CD_RAW`, `HS6_CD`, `CURRENT_MATCH_CD` |
| `TCA_DATA_SOURCE` | 데이터 제공 출처 | `DATA_SOURCE_ID` | `SOURCE_KEY`, `SOURCE_TITLE`, `PROVIDER_NM`, `SOURCE_URL` |
| `TCA_SOURCE_TERMS` | 출처의 이용 조건 이력 | `DATA_SOURCE_ID, TERMS_NO` | `SQL_ALLOWED`, `RAG_ALLOWED`, `EMBEDDING_ALLOWED`, `ATTRIBUTION_TEXT`, `DISPLAY_NOTICE` |
| `TCA_SOURCE_ARTIFACT` | 원천 파일 | `SOURCE_ARTIFACT_ID` | `DATA_SOURCE_ID`, `RELEASE_KEY`, `SOURCE_AS_OF`(원천 기준일), `FILE_NM` |
| `TCA_DATA_USAGE` | 원천 파일별 사용 판정 이력 | `SOURCE_ARTIFACT_ID, DATA_KIND_CD, USAGE_NO` | `LOAD_STATE_CD`, `DATA_USAGE_CD` |
| `TCA_TERRITORY` | 관세 영역(수입국) | `TERRITORY_KIND_CD, TERRITORY_ID` | `TERRITORY_CD`(예: `KOR`), `NM_KO`, `NM_EN` |
| `TCA_HS_EDITION` | HS 판본 | `TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID` | `SCHEME_CD`(`KOREAN_HSK`), `EDITION_LABEL`, `VALID_START_DATE`, `VALID_END_DATE` |
| `TCA_HS_CD` | HS·HSK 코드와 품명 | `TERRITORY_KIND_CD, TERRITORY_ID, HS_EDITION_ID, HS_CD` | `NM_KO`, `NM_EN` |
| `TCA_HS_CD_EVD` | 코드·품명의 원천 파일 위치 | 위 4개 + `SOURCE_ARTIFACT_ID, SHEET_NO, ROW_NO` | `SOURCE_ARTIFACT_ID`(정책 확인용) |
| `TCA_TARIFF_ENTRY` | **관세율 한 줄**(국가 세번·세율 구분·협정) | `TARIFF_ENTRY_ID` | `IMPORT_CUSTOMS_TERRITORY_KIND_CD/ID`, `HS6_CD`, `NATIONAL_CD_RAW`, `RATE_KIND_CD`, `AGREEMENT_LABEL`, `ORIGIN_COUNTRY_CD`, `RATE_EXPRESSION`, `VALID_START_DATE`, `VALID_END_DATE` |
| `TCA_TARIFF_COMPONENT` | 세율의 구성 요소(종가·종량 등) | `TARIFF_ENTRY_ID, COMPONENT_NO` | `COMPONENT_KIND`, `RATE_PERCENT`, `UNIT_AMT`, `CURRENCY_CD`, `QTY_UNIT` |
| `TCA_CMN_CD` | 공통코드 이름(세율 구분·용도 부호) | `CMN_CD_GRP_ID, CMN_CD` | 그룹 `TARIFF_RATE_KIND`, `KR_USAGE_RATE`의 `CMN_CD_NM` |

- `TCA_DATA_USAGE`는 [현행 스키마](../03_데이터베이스/Oracle_현행_스키마.md)의 업무 테이블 31개 표에 없다. DDL(`139_proposed_data_usage_ddl.sql`)로 만든 사용 정책 이력 테이블이며 [로그 12-17]에서 32행을 읽었다.
- 규모(2026-12-15 현행 스키마 기록): `TCA_DOC_SEM_CHUNK` 887행, `TCA_CLSF_DCSN` 685행, `TCA_TARIFF_ENTRY` 674,545행. 이후 외국 관세율 정리로 `TCA_TARIFF_ENTRY`는 [실측 12-19]에 425,049행이었다(5.2절).
- 물리 FK는 **0개**이며 아래 그림의 컬럼 일치로 잇는 논리 관계다([논리관계 정의서](../03_데이터베이스/Oracle_논리관계_정의서.md)).

### 1.2 테이블 연결 조건

**문서·결정 조회(`select_chunks`, `select_fused_chunks`, `select_decisions`)**

```mermaid
flowchart LR
    CH["TCA_DOC_SEM_CHUNK<br/>의미 청크·임베딩"]:::db
    DO["TCA_DOC<br/>문서"]:::db
    LO["TCA_DOC_LOC<br/>문서 위치"]:::db
    EV["TCA_CLSF_DCSN_EVD<br/>결정 근거 위치"]:::db
    DC["TCA_CLSF_DCSN<br/>품목분류 결정"]:::db
    IT["TCA_CLSF_DCSN_ITEM<br/>결정 품목·HS 번호"]:::db
    DS["TCA_DATA_SOURCE<br/>데이터 출처"]:::db
    CH -->|"DOC_ID"| DO
    CH -->|"DOC_ID + FIRST_LOC_NO / LAST_LOC_NO = LOC_NO"| LO
    CH -.->|"청크 START_OFFSET이 위치의 OFFSET 범위 안<br/>(최상위 연번·조문 위치)"| LO
    LO -.->|"DOC_ID + LOC_NO"| EV
    EV -->|"CLSF_DCSN_ID"| DC
    IT -->|"CLSF_DCSN_ID"| DC
    DC -->|"DATA_SOURCE_ID"| DS
    DO -->|"DATA_SOURCE_ID"| DS
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- `TCA_DOC_LOC`은 `select_chunks`에서 세 번 쓰인다. 청크의 **첫 위치**(`FIRST_LOC_NO`), **끝 위치**(`LAST_LOC_NO`), 청크가 속한 **최상위 단위**(`LOC_KIND`가 `SECTION`·`ARTICLE`이고 `PARENT_LOC_NO`가 없으며 청크 `START_OFFSET`을 포함하는 위치)다. 최상위 위치가 결정 연번 단위이면 `TCA_CLSF_DCSN_EVD`(`EVD_ROLE = 'DECISION_TEXT'`)로 결정 ID를 얻는다(점선).
- `select_fused_chunks`는 청크·문서·첫 위치만 잇는다(문서 종류와 허용 원천 확인용). `select_decisions`는 결정·근거 위치·문서를 잇고 `TCA_CLSF_DCSN_ITEM`을 스칼라 서브쿼리로 읽는다.
- 허용 원천 필터는 `TCA_DOC_LOC.SOURCE_ARTIFACT_ID IN (...)` 한 곳이다(4.1절).

**관세율 조회(`select_rates`)**

```mermaid
flowchart LR
    TE["TCA_TARIFF_ENTRY<br/>관세율 한 줄"]:::db
    TT["TCA_TERRITORY<br/>관세 영역"]:::db
    SA["TCA_SOURCE_ARTIFACT<br/>원천 파일"]:::db
    DS["TCA_DATA_SOURCE<br/>데이터 출처"]:::db
    TC["TCA_TARIFF_COMPONENT<br/>세율 구성 요소"]:::db
    HC["TCA_HS_CD<br/>HS 코드·품명"]:::db
    HE["TCA_HS_CD_EVD<br/>품명 원천 위치"]:::db
    CM["TCA_CMN_CD<br/>세율 구분·용도 이름"]:::db
    TE -->|"IMPORT_CUSTOMS_TERRITORY_KIND_CD + ID<br/>= TERRITORY_KIND_CD + ID"| TT
    TE -->|"SOURCE_ARTIFACT_ID"| SA
    SA -->|"DATA_SOURCE_ID"| DS
    TE -.->|"LEFT: TARIFF_ENTRY_ID"| TC
    TE -.->|"LEFT: TERRITORY_KIND_CD + TERRITORY_ID<br/>+ HS_EDITION_ID + HS_CD"| HC
    HC -.->|"EXISTS: 같은 4개 컬럼<br/>+ SOURCE_ARTIFACT_ID IN 허용 목록"| HE
    TE -.->|"LEFT: RATE_KIND_CD / USAGE_CD<br/>= CMN_CD (그룹 TARIFF_RATE_KIND / KR_USAGE_RATE)"| CM
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

- 실선은 필수 JOIN, 점선은 `LEFT JOIN` 또는 `EXISTS`(없어도 세율 행은 나온다)이다.
- 품명 조회(`select_hs_headings`)는 `TCA_HS_CD_EVD`(허용 원천) → `TCA_HS_EDITION`(`SCHEME_CD = 'KOREAN_HSK'`, 기준일을 포함하는 판본 하나, 없으면 가장 최근 판본) → `TCA_HS_CD`(6자리)로 이어지고, 같은 테이블의 앞 4자리 코드(`SUBSTR(C.HS_CD, 1, 4)`)를 **상위 호 품명**으로 `LEFT JOIN`한다.

## 2. 실행 경로와 쿼리 호출 순서

### 2.1 호출 구조

```mermaid
flowchart TD
    UI["streamlit_app.py · main.py<br/>answer_trade_question() · warm_up()"]:::ctrl
    CT["TradeController.answer<br/>shared_resources() · build_result 정책 재확인"]:::ctrl
    GI["input_guard · output_guard<br/>DB 조회 없음"]:::guard
    SV["supervisor.decide<br/>다음 Agent 선택 · 재검색 판단 (규칙)"]:::sup
    PL["planner<br/>TradePlannerService.plan · replan"]:::sup
    RA["retrieval_agent<br/>TradeSearchService.find_evidence"]:::agent
    DA["data_agent<br/>hs_candidates · tariffs"]:::agent
    AN["answer_agent · verification_agent<br/>DB 조회 없음"]:::agent
    RP["TradeRepository<br/>select(name, 바인드)"]:::search
    DB[("Oracle<br/>TRADE_COMPLIANCE_ASSISTANT")]:::db
    UI --> CT
    CT -->|"warm_up · 요청 끝 정책 재확인"| RP
    CT --> GI
    GI --> SV
    SV --> PL
    SV --> RA
    SV --> DA
    SV --> AN
    PL -->|"select_usage_policy · select_tariff_artifacts<br/>(조건) select_rates"| RP
    RA -->|"select_fused_chunks (검색어마다)<br/>(조건) select_decisions 일괄 · select_decision_ids_by_entry<br/>select_decisions"| RP
    DA -->|"select_tariff_artifacts · select_rates"| RP
    RP --> DB
    classDef ctrl fill:#e4d7f5,stroke:#7e57c2,color:#2a1052
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#f8d0d0,stroke:#d9534f,color:#4a1010
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

### 2.2 실행 순서 전체 표

[소스] 기준의 호출 순서다. **구분**은 초기화(프로세스에서 한 번 또는 캐시가 무효일 때), 요청별(질문마다 항상), 조건부(질문 내용에 따라)로 나눴다. `simple`과 달리 화면이 그려질 때마다 실행하는 조회는 없다.

| 순서 | 구분 | 쿼리 | 호출 경로 | 실행 조건 | 캐시 | 상세 |
|---|---|---|---|---|---|---|
| I-1 | 초기화 | `select_schema_check` | `TradeRepository.session` (첫 `select()` 직전) | 세션을 처음 열 때 | 세션이 열려 있는 동안 다시 하지 않음 | [3.1](#31-select_schema_check-업무-테이블-접근-확인) |
| I-2 | 초기화 | `select_territories` | 화면 `warm_up()` → `repository.territories`, CLI는 첫 질문의 `planner`(`QuestionAnalysisService`에 영역 전달) | 처음 접근할 때, 또는 R-10이 캐시를 지운 뒤 다시 접근할 때 | `@cached_property` | [3.2](#32-select_territories-관세-영역-이름) |
| I-3 | 초기화 | `select_sources` | 화면 `warm_up()` → `repository.sources`, CLI는 첫 근거 문서를 만들 때(`repository.source()`) | I-2와 같음 | `@cached_property` | [3.3](#33-select_sources-출처-표시-정보) |
| I-4 | 초기화 | `select_usage_policy` | 화면 `warm_up()` → `TradeSearchService.corpus` → `policy` | 화면 앱 시작 때 한 번 (CLI는 R-1이 대신함) | 없음 | [3.4](#34-select_usage_policy-원천-파일별-사용-판정) |
| I-5 | 초기화 | `select_chunks` | `TradeSearchService.corpus` → `load_chunks` (화면 `warm_up()` 또는 요청 중 첫 `corpus` 접근) | 코퍼스 캐시가 없거나 키가 다를 때 | `CORPUS["oracle"]`, 키 = (정책 서명, 조회 당일) | [3.5](#35-select_chunks-bm25-색인용-청크-전체-읽기) |
| I-6 | 초기화 | `select_hs_headings` | `TradeSearchService.corpus` → `load_hs_headings` | I-5와 같음 | I-5와 같은 코퍼스 캐시 | [3.6](#36-select_hs_headings-hs6-품명과-상위-호-품명) |
| R-1 | 요청별 | `select_usage_policy` | `planner` → `TradePlannerService.plan` → `search.policy` (R-2가 먼저 실행되면 그 안에서) | 질문마다 1회 | 요청의 `TradeSearchService._policy` | [3.4](#34-select_usage_policy-원천-파일별-사용-판정) |
| R-2 | 조건부 | `select_tariff_artifacts` → `select_rates` | `plan` → `direct_analysis` → `is_official_name` → `read_rates` → `rates_for` | 질문이 "HS 번호 + 품명" 직접 관세율 형식이고 품명이 적혀 있을 때 | 요청의 `_last_rates` | [3.7](#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일), [3.11](#311-select_rates-관세율) |
| R-3 | 조건부 | `select_tariff_artifacts` | `plan` → `restrictions(수입국, 기준일)` | 업무 범위 안이고 분석 주제에 관세가 있으며 수입국이 있을 때 | 없음 | [3.7](#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일) |
| R-4 | 조건부 | `select_fused_chunks` × 검색어 수 | `retrieval_agent` → `find_evidence` → 검색어마다 `embed` → `search_fused` → `fused_chunks` | `plan.search`가 참일 때. 검색어는 `plan.queries`(분석 검색 문장 + 비교 대상 + 비교 질문의 구성품) | 없음 | [3.8](#38-select_fused_chunks-벡터-검색rrf상위-후보-통합-sql) |
| R-5 | 조건부 | `select_decisions` (후보 일괄) | `find_evidence` → `matching_hits` → `decision_document_map` | 비교 대상(`plan.targets`)이 둘 이상인 질문. 대상마다 1회 | 없음 | [3.10](#310-select_decisions-결정-원문과-번호-항목-통합-sql) |
| R-6 | 조건부 | `select_decision_ids_by_entry` | `find_evidence` → `case_documents` → `decision_ids_by_entry` | 질문에 고시 연번이 있을 때 | 없음 | [3.9](#39-select_decision_ids_by_entry-질문-연번--결정-id) |
| R-7 | 조건부 | `select_decisions` | `case_documents` → `decision_documents` → `decision_document_map` | 결정 ID가 하나 이상일 때(연번 + 대상 확인 결정 + 검색 청크의 결정, 최대 `MAX_CASES = 5` + 대상 수) | 없음 | [3.10](#310-select_decisions-결정-원문과-번호-항목-통합-sql) |
| R-8 | 조건부 | `select_tariff_artifacts` → `select_rates` | `data_agent` → `tariffs` → `read_rates` → `rates_for` | `plan.tariff`이고 수입국·HS 대상이 있으며 제한되지 않은 영역이 있을 때 | `_last_rates` (R-2와 같은 인자면 다시 조회하지 않음) | [3.7](#37-select_tariff_artifacts-관세-영역별-관세율-원천-파일), [3.11](#311-select_rates-관세율) |
| R-9 | 조건부 | R-4~R-8 다시 실행 | `supervisor`가 근거 부족(`insufficient`)·근거 없음·비교 대상 근거 없음을 판단 → `planner.replan`(LLM 검색어 재작성, DB 조회 없음) → `retrieval_agent`(넓힌 검색) → `data_agent` | 복구 한 번(`MAX_RECOVERY`)만. 넓힌 검색은 후보 24개(`FUSED_TOP_K × 2`), 사례 `MAX_CASES + 3`, 규정 `MAX_RULES + 2` | 관세율은 `_last_rates`가 맞으면 다시 조회하지 않음 | 3.8~3.11 |
| R-10 | 요청별 | `select_usage_policy` | `TradeController.build_result` → `repository.load_policy()` | 질문마다 (처리 중 정책이 바뀌었는지 서명 비교). 서명·날짜가 바뀌었으면 I-2·I-3 캐시를 지운다 | 없음 | [3.4](#34-select_usage_policy-원천-파일별-사용-판정) |

- **요청당 `select_usage_policy`는 2회**(R-1, R-10)다 [소스]. [로그 12-17](통합 전)에서도 한 질문에 2회였다(2.5절).
- 질문 하나의 청크 검색+결정 조회는 보통 **2회**(`select_fused_chunks` 1회 + `select_decisions` 1회)다. [실측 12-19 통합 후] 44문항 warm 중앙값이 이전 4회에서 2회로 줄었다(5.2절).
- `input_guard`·`output_guard`·`answer_agent`·`verification_agent`는 DB를 조회하지 않는다. 출처 표시(`repository.source()`)와 영역 이름(`repository.territories`)은 I-2·I-3 캐시를 쓴다.
- 계획에 따라 거치는 Agent가 다르다. 관세율만 묻는 HS 번호 질문은 R-4~R-7이 없고, 분류만 묻는 질문은 R-3·R-8이 없다.

### 2.3 초기화와 캐시

| 캐시 | 위치 | 만드는 쿼리 | 수명·무효화 |
|---|---|---|---|
| Repository·OpenAI client | `create_resources()` `@lru_cache(maxsize=1)` | 없음 | 프로세스 수명 |
| Oracle 세션 | `TradeRepository._session` | `select_schema_check`(확인용) | `close()` 전까지 |
| 관세 영역 이름 | `TradeRepository.territories` `@cached_property` | `select_territories` | `load_policy()`가 읽은 (정책 서명, 조회 당일)이 이전과 다르면 지우고 다음 접근에서 다시 조회 |
| 출처 표시 정보 | `TradeRepository.sources` `@cached_property` | `select_sources` | 위와 같음 |
| 검색 코퍼스(청크·품명·BM25 색인 2개) | 모듈 변수 `CORPUS["oracle"]` | `select_chunks`, `select_hs_headings` | 키 (정책 서명, 조회 당일)가 바뀌면 다시 만든다. 요청의 서비스 객체는 `_corpus`에 잡아 두고 같은 요청 안에서 재사용 |
| 이용 정책 | `TradeSearchService._policy` | `select_usage_policy` | 요청 하나(서비스 객체 수명) |
| 관세율 조회 결과 | `TradeSearchService._last_rates` | `select_tariff_artifacts` + `select_rates` | 요청 하나. 정책 서명·영역·HS·기준일이 같을 때만 재사용 |

- 화면 앱은 `warm_up()`(`@lru_cache`, 프로세스에서 한 번)이 백그라운드 스레드에서 I-1~I-6을 미리 한다. CLI는 `shared_resources()`가 Repository와 Client만 만들고, 각 조회는 요청 중 처음 필요할 때 실행된다.
- `simple`과 달리 `shared_resources()`가 코퍼스 키를 확인하지 않는다. 키 확인은 요청 중 `corpus`에 처음 접근할 때 요청의 정책 서명으로 한다.

### 2.4 조회 흐름 그림

질문 하나에서 **청크 검색은 한 번의 SQL**이다. Python은 Kiwi+BM25로 사례·규정의 **순위(청크 ID 목록)만** 계산해 JSON 바인드로 넘기고, `select_fused_chunks`가 코사인 거리 계산, 두 순위의 RRF 결합, 종류별 상위 12건 선정을 한 번에 한다. 이어서 결정 ID(질문의 연번 + 검색된 청크의 결정)로 `select_decisions`를 **한 번** 호출해 결정 원문과 번호 항목을 함께 읽는다.

```mermaid
flowchart LR
    subgraph sgS["Oracle SQL: 읽기 전용 SELECT"]
        Q0["select_usage_policy<br/>이용 판정·약관"]:::search
        Q1["select_chunks<br/>검색 대상 청크 887행<br/>프로세스 시작 시 1회"]:::search
        Q2["select_hs_headings<br/>HS6 품명 5,613행"]:::search
        QF["select_fused_chunks<br/>벡터 검색 · RRF 결합 · 상위 12건<br/>사례·규정을 1회로 처리"]:::search
        Q4["select_decision_ids_by_entry<br/>질문 연번 → 결정 ID"]:::search
        QD["select_decisions<br/>결정 원문 + 번호 항목(JSON) 1회"]:::search
        Q5["select_rates<br/>관세율 JOIN"]:::search
    end
    subgraph sgP["Python 메모리: Oracle이 아님"]
        P0["DataUsagePolicy<br/>허용 원천 파일 ID 판정"]:::search
        P1["Corpus.search_chunks<br/>Kiwi + BM25Okapi<br/>순위(청크 ID 목록)만 계산"]:::search
        P2["Corpus.search_headings<br/>품명 BM25"]:::search
        P4["tariff_document<br/>세번 접두 필터·표 구성"]:::search
    end
    DB[("Oracle<br/>TCA_ 테이블")]:::db
    Q0 --> P0
    P0 -.->|"허용 원천 ID 바인드"| QF
    P0 -.->|"허용 원천 ID 바인드"| QD
    P0 -.->|"허용 원천 ID 바인드"| Q5
    Q1 --> P1
    Q2 --> P2
    P1 -->|"BM25 순위 (청크 ID JSON)"| QF
    QF -->|"결정 ID"| QD
    Q4 -->|"결정 ID"| QD
    Q5 --> P4
    Q0 --- DB
    QF --- DB
    QD --- DB
    Q5 --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
```

| 처리 | `simple`(기본형) | `simple_project`(통합 후) |
|---|---|---|
| 청크 검색(벡터·RRF·상위 후보) | `select_chunks_by_vector` 종류별 2회 + Python RRF | `select_fused_chunks` **1회** |
| 결정 원문·번호 항목 | `select_decisions` + `select_decision_items` 2회 | `select_decisions` **1회** |
| 비교 대상 품명 확인(`matching_hits`) | 해당 없음(통합 전 `simple_project`는 후보 결정마다 `select_decisions`, 대상당 평균 7.35회) | 후보 전체를 `select_decisions` **1회** |
| 질문당 DB 호출(청크 검색+결정 조회, 44문항 warm 중앙값) | 4 | **2** |

### 2.5 실제 실행 기록의 호출 순서

[로그 12-17] `simple_project`가 **통합 전**(분리 SQL) 한 질문에서 실제로 실행한 SQL 순서다(질문: "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 어떤 품목이고 관세율은 얼마인가요?", 첫 요청). 통합 후 같은 질문을 실행한 호출 기록은 없다(**미확인**). 현재 소스로 실행하면 7·8행이 `select_fused_chunks` 1회로, 9·10행이 `select_decisions` 1회로 바뀐다. 당시 Controller는 현재와 호출 위치가 일부 달랐다(`select_sources`가 결정 조회 뒤).

| 순서 | 호출 ID | 반환 행 | 비고 |
|---:|---|---:|---|
| 1 | `select_schema_check` | 1 | 필수 테이블 존재 확인 |
| 2 | `select_territories` | 12 | 수입국 후보 관세 영역(GLOBAL 제외) |
| 3 | `select_usage_policy` | 32 | 원천 파일별 사용 판정 |
| 4 | `select_tariff_artifacts` | 1 | 바인드 `["VNM"]`. 베트남 관세율 원천 1건 확인(값은 읽지 않음) |
| 5 | `select_chunks` | 887 | BM25 색인 입력(프로세스 시작·첫 요청에 한 번) |
| 6 | `select_hs_headings` | 5,613 | 품명 BM25 색인 입력 |
| 7 | `select_chunks_by_vector` | 20 | 결정 사례 청크, `LIMIT_COUNT` 20 **(현재는 `select_fused_chunks`)** |
| 8 | `select_chunks_by_vector` | 20 | 해석 규정 청크 **(현재는 7과 함께 `select_fused_chunks` 1회)** |
| 9 | `select_decisions` | 5 | 결정 ID 5개의 원문 **(현재는 번호 항목까지 1회)** |
| 10 | `select_decision_items` | 14 | 그 결정들의 품목·HS 번호 **(현재는 9에 포함)** |
| 11 | `select_sources` | 11 | 출처 표시 정보 |
| 12 | `select_usage_policy` | 32 | 답변 전 정책 재확인 |

- 이 요청에서 `select_rates`는 호출되지 않았다. 관세율은 한국 수입만 지원하므로 베트남 세율을 조회하지 않는다.
- 같은 질문의 두 번째 이후 요청에서는 `select_chunks`·`select_hs_headings`가 다시 나오지 않았다(색인을 프로세스에 보관). 그 요청의 `select_decision_items` 반환 행은 10행과 17행으로 달랐다(검색어가 실행마다 달라져 근거 결정이 바뀜).

## 3. 쿼리 상세 (실행 순서)

### 3.1 `select_schema_check`: 업무 테이블 접근 확인

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-1 (초기화, 모든 조회보다 먼저) |
| ② 호출 클래스·메서드 | `TradeRepository.select()` → `TradeRepository.session` (프로퍼티, 세션이 없을 때) → `OracleDbSession.select_one("trade_repository.select_schema_check")` |
| ③ 조회 목적 | 접속 계정이 업무 스키마의 필수 테이블(`TCA_DOC_SEM_CHUNK`, `TCA_TARIFF_ENTRY`)을 볼 수 있는지 확인한다. 권한이 없는 계정으로 이후 조회를 하지 않게 막는다 |
| ④ 실행 조건·시점 | 세션을 처음 만들 때 한 번. 결과가 2 미만이면 세션을 닫고 `PermissionError`를 낸다. 세션은 인스턴스에 보관되어 이후 조회는 이 확인을 다시 하지 않는다(캐시: 세션 객체) |

⑤ **입력 파라미터.** 없음.

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_schema_check -->
```sql
-- ============================================================================
-- 조회명 : select_schema_check (업무 테이블 접근 확인)
-- 목적   : 접속 계정이 TRADE_COMPLIANCE_ASSISTANT 스키마의 필수 테이블 2개를 볼 수 있는지 센다
-- 입력   : 없음
-- 반환   : TABLE_COUNT (보이는 필수 테이블 수. 2 미만이면 Repository 가 세션을 닫고 오류를 낸다)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_schema_check)
-- ============================================================================
SELECT COUNT(*) AS TABLE_COUNT                                                  -- 보이는 필수 테이블 수
FROM   ALL_TABLES                                                               -- 접속 계정이 볼 수 있는 테이블 목록 (Oracle 데이터 사전)
WHERE  OWNER = 'TRADE_COMPLIANCE_ASSISTANT'                                     -- 업무 스키마 소유
  AND  TABLE_NAME IN ('TCA_DOC_SEM_CHUNK', 'TCA_TARIFF_ENTRY')                  -- 의미 청크 테이블, 관세율 한 줄 테이블
```

처리 순서: 데이터 사전 `ALL_TABLES`에서 소유자와 테이블 이름이 일치하는 행 수를 센다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_schema_check none -->
```sql
-- ============================================================================
-- 조회명 : select_schema_check (복사 실행용)
-- 값     : 바인드 없음 (원본 문장 그대로 실행)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT COUNT(*) AS TABLE_COUNT                                                  -- 보이는 필수 테이블 수
FROM   ALL_TABLES                                                               -- 접속 계정이 볼 수 있는 테이블 목록 (Oracle 데이터 사전)
WHERE  OWNER = 'TRADE_COMPLIANCE_ASSISTANT'                                     -- 업무 스키마 소유
  AND  TABLE_NAME IN ('TCA_DOC_SEM_CHUNK', 'TCA_TARIFF_ENTRY')                  -- 의미 청크 테이블, 관세율 한 줄 테이블
```

⑧ **조회 결과와 반환 컬럼.**

| 컬럼 | 설명 |
|---|---|
| `TABLE_COUNT` | 보이는 필수 테이블 수. 정상이면 2 |

실제 결과: [로그 12-17] 1행 반환(값은 로그에 없음, 이후 조회가 진행되었으므로 2로 판단).

⑨ **다음 단계에 전달되는 데이터.** 값은 전달하지 않는다. 확인을 통과한 세션(`TradeRepository._session`)이 이후 모든 조회에 쓰인다.

### 3.2 `select_territories`: 관세 영역 이름

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-2 (초기화) |
| ② 호출 클래스·메서드 | 화면: `warm_up()` → `shared_resources()` → `TradeRepository.territories` (`@cached_property`) → `select("select_territories")`. CLI: `planner` → `TradePlannerService.plan` → `QuestionAnalysisService(client, repository.territories)` → 같은 프로퍼티 |
| ③ 조회 목적 | 수입국이 될 수 있는 관세 영역 코드와 이름을 읽는다. 질문 분석이 국가 이름을 영역 코드로 바꾸고, 관세율 근거 문서·안내 문구가 영역 이름을 표시한다 |
| ④ 실행 조건·시점 | 처음 접근할 때 한 번(화면은 `warm_up`, CLI는 첫 질문의 질문 분석). 이후는 캐시. R-10의 정책 서명·조회 당일이 이전과 다르면 캐시를 지워 다음 접근에서 다시 조회한다 |

⑤ **입력 파라미터.** 없음. 업무 데이터 값을 내지 않는 기준 정보라 이용 정책으로 거르지 않는다([소스] SQL 파일 머리 주석).

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_territories -->
```sql
-- ============================================================================
-- 조회명 : select_territories (수입국이 될 수 있는 관세 영역)
-- 목적   : 관세 영역 코드와 국문·영문 이름을 읽는다. 국제 공통 품목분류 영역(GLOBAL)은 수입국이 아니라 뺀다
-- 입력   : 없음
-- 반환   : TERRITORY_CODE (영역 코드), NAME_KO (국문 이름), NAME_EN (영문 이름)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_territories)
-- ============================================================================
SELECT TERRITORY_CD AS TERRITORY_CODE, NM_KO AS NAME_KO, NM_EN AS NAME_EN       -- 영역 코드, 국문 이름, 영문 이름
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY                                 -- 관세 영역
WHERE  TERRITORY_KIND_CD <> 'GLOBAL'                                            -- 국제 공통 영역 제외
ORDER BY TERRITORY_CD                                                           -- 영역 코드 순
```

처리 순서: `GLOBAL` 종류를 뺀 관세 영역을 영역 코드 순으로 읽는다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_territories none -->
```sql
-- ============================================================================
-- 조회명 : select_territories (복사 실행용)
-- 값     : 바인드 없음 (원본 문장 그대로 실행)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT TERRITORY_CD AS TERRITORY_CODE, NM_KO AS NAME_KO, NM_EN AS NAME_EN       -- 영역 코드, 국문 이름, 영문 이름
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY                                 -- 관세 영역
WHERE  TERRITORY_KIND_CD <> 'GLOBAL'                                            -- 국제 공통 영역 제외
ORDER BY TERRITORY_CD                                                           -- 영역 코드 순
```

⑧ **조회 결과와 반환 컬럼.**

| 컬럼 | 설명 |
|---|---|
| `TERRITORY_CODE` | 관세 영역 코드(예: `KOR`, `VNM`) |
| `NAME_KO` | 국문 이름 |
| `NAME_EN` | 영문 이름 |

실제 결과: [로그 12-17] **12행**.

⑨ **다음 단계에 전달되는 데이터.** `{영역 코드: 국문 이름(없으면 영문)}` 사전. `QuestionAnalysisService`(질문 속 국가 → 영역 코드), `restrictions()`(정책 제한 안내 문구), `tariff_document()`(근거 문서 제목)가 쓴다.

### 3.3 `select_sources`: 출처 표시 정보

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-3 (초기화) |
| ② 호출 클래스·메서드 | 화면: `warm_up()` → `TradeRepository.sources` (`@cached_property`) → `select("select_sources")`. CLI: 첫 근거 문서를 만들 때 `repository.source(key, url)` → 같은 프로퍼티 |
| ③ 조회 목적 | 근거 문서마다 붙일 출처 제목·제공 기관·URL·화면 안내 문구를 읽는다 |
| ④ 실행 조건·시점 | 처음 접근할 때 한 번. 이후는 캐시. R-10이 캐시를 지우면 다시 조회한다 |

⑤ **입력 파라미터.** 없음(기준 정보라 이용 정책으로 거르지 않는다).

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_sources -->
```sql
-- ============================================================================
-- 조회명 : select_sources (출처 표시 정보)
-- 목적   : RAG 또는 SQL 사용이 허용된 출처의 제목·제공 기관·URL·표시 문구를 최신 이용 조건 기준으로 읽는다
-- 입력   : 없음
-- 반환   : 출처 키, 제목, 제공 기관, URL, 출처 표기 문구, 화면 안내 문구
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_sources)
-- ============================================================================
SELECT S.SOURCE_KEY, S.SOURCE_TITLE, S.PROVIDER_NM AS PROVIDER_NAME,            -- 출처 키, 출처 제목, 제공 기관
       S.SOURCE_URL, T.ATTRIBUTION_TEXT, T.DISPLAY_NOTICE                       -- 출처 URL, 출처 표기 문구, 화면 안내 문구
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T                            -- 출처 이용 조건 이력
       ON T.DATA_SOURCE_ID = S.DATA_SOURCE_ID                                   -- 같은 출처
      AND T.TERMS_NO = (                                                        -- 가장 최신 이용 조건 한 건
              SELECT MAX(X.TERMS_NO)
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X              -- 출처 이용 조건 이력
              WHERE  X.DATA_SOURCE_ID = S.DATA_SOURCE_ID
          )
WHERE  T.RAG_ALLOWED = 1 OR T.SQL_ALLOWED = 1                                   -- RAG 또는 SQL 사용이 허용된 출처만
```

처리 순서: (1) 출처마다 최신 순번의 이용 조건을 `JOIN`한다. (2) RAG 또는 SQL 사용이 허용된 출처만 남긴다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_sources none -->
```sql
-- ============================================================================
-- 조회명 : select_sources (복사 실행용)
-- 값     : 바인드 없음 (원본 문장 그대로 실행)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT S.SOURCE_KEY, S.SOURCE_TITLE, S.PROVIDER_NM AS PROVIDER_NAME,            -- 출처 키, 출처 제목, 제공 기관
       S.SOURCE_URL, T.ATTRIBUTION_TEXT, T.DISPLAY_NOTICE                       -- 출처 URL, 출처 표기 문구, 화면 안내 문구
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T                            -- 출처 이용 조건 이력
       ON T.DATA_SOURCE_ID = S.DATA_SOURCE_ID                                   -- 같은 출처
      AND T.TERMS_NO = (                                                        -- 가장 최신 이용 조건 한 건
              SELECT MAX(X.TERMS_NO)
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X              -- 출처 이용 조건 이력
              WHERE  X.DATA_SOURCE_ID = S.DATA_SOURCE_ID
          )
WHERE  T.RAG_ALLOWED = 1 OR T.SQL_ALLOWED = 1                                   -- RAG 또는 SQL 사용이 허용된 출처만
```

⑧ **조회 결과와 반환 컬럼.**

| 컬럼 | 설명 |
|---|---|
| `SOURCE_KEY` | 출처 키(근거 행의 `SOURCE_KEY`와 잇는 값) |
| `SOURCE_TITLE` | 출처 제목 |
| `PROVIDER_NAME` | 제공 기관 |
| `SOURCE_URL` | 출처 URL |
| `ATTRIBUTION_TEXT` | 출처 표기 문구 |
| `DISPLAY_NOTICE` | 화면 안내 문구 |

실제 결과: [로그 12-17](통합 전) **11행**(결정 조회 뒤 첫 근거 문서를 만들 때 호출됨).

⑨ **다음 단계에 전달되는 데이터.** `{출처 키: {title, provider, url, notice}}` 사전. `repository.source(key, url)`이 결정 사례(`CASE:`)·해석 규정(`RULE:`)·관세율(`TARIFF:`) 근거 문서의 `source` 항목을 만든다.

### 3.4 `select_usage_policy`: 원천 파일별 사용 판정

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-4(초기화, 화면 앱), R-1·R-10(요청마다 2회) |
| ② 호출 클래스·메서드 | 공통: `TradeRepository.load_policy()` → `select("select_usage_policy")` → `DataUsagePolicy(rows)`. 호출자: I-4 `warm_up()` → `TradeSearchService.corpus` → `policy`, R-1 `TradePlannerService.plan` → `search.policy`, R-10 `TradeController.build_result` |
| ③ 조회 목적 | 원천 파일마다 사용 판정 이력과 출처의 **최신 이용 조건**을 읽어, Python `DataUsagePolicy`가 다른 모든 조회의 허용 원천 목록을 만들게 한다. 최신 판정 선택은 SQL이 아니라 Python이 한다 |
| ④ 실행 조건·시점 | 요청마다 항상. 결과는 요청의 서비스 객체(`_policy`)에만 보관하고 프로세스 캐시는 없다. R-1의 서명이 코퍼스 키와 다르면 요청 중 첫 `corpus` 접근에서 I-5·I-6을 다시 실행하고, R-10의 서명이 R-1과 다르면 결과를 모두 버린다(`POLICY_CHANGED`). `load_policy()`는 (서명, 조회 당일)이 바뀌면 I-2·I-3 캐시도 지운다 |

⑤ **입력 파라미터.** 없음(전체 이력을 읽는다).

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_usage_policy -->
```sql
-- ============================================================================
-- 조회명 : select_usage_policy (원천 파일별 사용 판정 + 최신 이용 조건)
-- 목적   : 사용 판정 이력 전체와 원천 파일, 그 출처의 최신 이용 조건을 읽는다
-- 입력   : 없음
-- 반환   : 원천 파일 ID, 데이터 종류, 판정 순번, 적재 상태, 사용 판정, 배포 키, 기준일, 허용 여부 3종 (32행)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_usage_policy)
-- ============================================================================
SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD, U.USAGE_NO,                        -- 원천 파일 ID, 데이터 종류, 판정 순번
       U.LOAD_STATE_CD, U.DATA_USAGE_CD, A.RELEASE_KEY,                         -- 적재 상태, 사용 판정, 배포 키
       A.SOURCE_AS_OF, T.SQL_ALLOWED, T.RAG_ALLOWED,                            -- 원천 기준일, SQL 허용, RAG 허용
       T.EMBEDDING_ALLOWED                                                      -- 임베딩 허용
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U                              -- 원천 파일별 사용 판정 이력
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                         -- 원천 파일
       ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID                           -- 같은 원천 파일
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T                         -- 출처 이용 조건 이력
       ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID                                   -- 같은 출처
      AND T.TERMS_NO = (                                                        -- 가장 최신 이용 조건 한 건
              SELECT MAX(X.TERMS_NO)
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X              -- 출처 이용 조건 이력
              WHERE  X.DATA_SOURCE_ID = A.DATA_SOURCE_ID
          )
```

처리 순서: (1) 사용 판정 이력에 원천 파일을 `JOIN`한다. (2) 출처별 최신 순번의 이용 조건을 `LEFT JOIN`한다. (3) 이력 전체를 돌려주면 Python이 데이터 종류별 최신 판정을 골라 기준일에 허용되는 원천 파일 ID 목록을 만든다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_usage_policy none -->
```sql
-- ============================================================================
-- 조회명 : select_usage_policy (복사 실행용)
-- 값     : 바인드 없음 (원본 문장 그대로 실행)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT U.SOURCE_ARTIFACT_ID, U.DATA_KIND_CD, U.USAGE_NO,                        -- 원천 파일 ID, 데이터 종류, 판정 순번
       U.LOAD_STATE_CD, U.DATA_USAGE_CD, A.RELEASE_KEY,                         -- 적재 상태, 사용 판정, 배포 키
       A.SOURCE_AS_OF, T.SQL_ALLOWED, T.RAG_ALLOWED,                            -- 원천 기준일, SQL 허용, RAG 허용
       T.EMBEDDING_ALLOWED                                                      -- 임베딩 허용
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_USAGE U                              -- 원천 파일별 사용 판정 이력
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                         -- 원천 파일
       ON A.SOURCE_ARTIFACT_ID = U.SOURCE_ARTIFACT_ID                           -- 같은 원천 파일
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS T                         -- 출처 이용 조건 이력
       ON T.DATA_SOURCE_ID = A.DATA_SOURCE_ID                                   -- 같은 출처
      AND T.TERMS_NO = (                                                        -- 가장 최신 이용 조건 한 건
              SELECT MAX(X.TERMS_NO)
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_TERMS X              -- 출처 이용 조건 이력
              WHERE  X.DATA_SOURCE_ID = A.DATA_SOURCE_ID
          )
```

⑧ **조회 결과와 반환 컬럼.** 판정 이력 한 건당 한 행.

| 컬럼 | 설명 |
|---|---|
| `SOURCE_ARTIFACT_ID` | 원천 파일 ID(예: `20261211_000017`) |
| `DATA_KIND_CD` | 데이터 종류(결정 사례, 해석 규정, HS 코드, 관세율 등) |
| `USAGE_NO` | 판정 순번(클수록 최신) |
| `LOAD_STATE_CD` | 적재 상태 |
| `DATA_USAGE_CD` | 사용 판정 |
| `RELEASE_KEY` | 배포 키 |
| `SOURCE_AS_OF` | 원천 기준일(법적 시행일이 아님) |
| `SQL_ALLOWED`, `RAG_ALLOWED`, `EMBEDDING_ALLOWED` | 출처 최신 이용 조건의 SQL·RAG·임베딩 허용 여부 |

실제 결과: [로그 12-17] 한 질문에서 **두 번**(요청 시작과 답변 전 재확인) 모두 **32행**.

⑨ **다음 단계에 전달되는 데이터.** `DataUsagePolicy` 객체. `policy.allowed(데이터 종류, 경로…)`가 3.5~3.11의 허용 원천 바인드(`CASE_IDS_JSON`, `CASE_ARTIFACT_IDS_JSON`, `ARTIFACT_IDS_JSON`, `NAME_IDS_JSON` 등)를, `policy.tariff_sources(원천, 기준일)`이 관세율 원천과 제한 사유를, `policy.signature`가 코퍼스 키와 정책 재확인 값을 만든다. 4.1절에 실제 바인드 값이 있다.

### 3.5 `select_chunks`: BM25 색인용 청크 전체 읽기

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-5 (초기화) |
| ② 호출 클래스·메서드 | 화면 `warm_up()` 또는 요청 중 첫 접근(`search_fused`, `hs_candidates` 등) → `TradeSearchService.corpus` → `TradeRepository.load_chunks(policy)` → `select("select_chunks")` |
| ③ 조회 목적 | 정책이 허용한 결정 사례·해석 규정 청크를 **전부** 읽어 Python이 BM25 색인을 만들게 한다. 순위를 매기지 않고 색인 재료만 준다. 청크가 속한 최상위 단위(연번·통칙·주)와 그 결정 ID를 함께 읽는다 |
| ④ 실행 조건·시점 | 코퍼스 캐시 `CORPUS["oracle"]`이 없거나 키(정책 서명, 조회 당일)가 다를 때만. 보통 프로세스 시작(화면 `warm_up`) 또는 첫 질문의 첫 검색에서 한 번이고, 날짜가 바뀌거나 정책이 바뀌면 다시 실행된다. 이후 요청은 캐시를 쓴다 |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:CASE_IDS_JSON` | 이용 정책이 허용한 **결정 사례** 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 배열 문자열(예: `["20261211_000017"]`) |
| `:RULE_IDS_JSON` | 이용 정책이 허용한 **해석 규정** 원천 파일 ID | `id_list(policy.allowed(RULE_DOC, RAG_PATH))` | JSON 배열 문자열(예: `["20261211_000018"]`) |

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_chunks -->
```sql
-- ============================================================================
-- 조회명 : select_chunks (BM25 색인용 청크 전체 읽기)
-- 목적   : 허용 원천의 결정 사례·해석 규정 청크와 청크가 속한 연번·통칙 단위를 읽는다
-- 입력   : :CASE_IDS_JSON (허용 결정 사례 원천 ID 배열), :RULE_IDS_JSON (허용 규정 원천 ID 배열)
-- 반환   : 청크 ID·번호·문서 종류·출처·URL·본문·첫/끝/단위 위치·결정 ID·원천 파일 ID (887행)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_chunks)
-- ============================================================================
SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,                           -- 청크 ID (문서 ID:청크 번호)
       C.SEM_CHUNK_NO AS CHUNK_NO, D.DOC_KIND AS DOCUMENT_KIND,                 -- 청크 번호, 문서 종류
       S.SOURCE_KEY, D.CANONICAL_URL, C.CHUNK_BODY,                             -- 출처 키, 원문 URL, 청크 본문
       F.SOURCE_LOCATOR AS FIRST_LOCATOR,                                       -- 청크 첫 위치
       L.SOURCE_LOCATOR AS LAST_LOCATOR,                                        -- 청크 끝 위치
       U.SOURCE_LOCATOR AS UNIT_LOCATOR,                                        -- 청크가 속한 최상위 단위(연번·통칙) 위치
       E.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID,                            -- 결정 ID (결정 청크만)
       F.SOURCE_ARTIFACT_ID                                                     -- 원천 파일 ID
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C                           -- 의미 청크·임베딩
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D                                     -- 문서
       ON D.DOC_ID = C.DOC_ID                                                   -- 청크가 속한 문서
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
       ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID                                   -- 문서의 출처
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F                                 -- 문서 위치 (청크의 첫 위치)
       ON F.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND F.LOC_NO = C.FIRST_LOC_NO                                             -- 청크의 첫 위치 번호
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L                                 -- 문서 위치 (청크의 끝 위치)
       ON L.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND L.LOC_NO = C.LAST_LOC_NO                                              -- 청크의 끝 위치 번호
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC U                              -- 문서 위치 (청크가 속한 최상위 단위)
       ON U.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND U.LOC_KIND IN ('SECTION', 'ARTICLE')                                  -- 절·조 단위 위치
      AND U.PARENT_LOC_NO IS NULL                                               -- 상위 위치가 없는 최상위 단위
      AND C.START_OFFSET >= U.START_OFFSET                                      -- 청크 시작이 단위 범위 안
      AND C.START_OFFSET < U.END_OFFSET                                         -- (끝 경계는 제외)
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E                        -- 결정과 근거 위치의 연결
       ON E.DOC_ID = U.DOC_ID                                                   -- 최상위 단위와 같은 문서
      AND E.LOC_NO = U.LOC_NO                                                   -- 같은 위치
      AND E.EVD_ROLE = 'DECISION_TEXT'                                          -- 결정 본문 근거만
WHERE  (D.DOC_KIND = 'CLASSIFICATION_DECISION'                                  -- 결정 사례 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 결정 사례 원천 파일일 때
              SELECT Z.ID
              FROM   JSON_TABLE(:CASE_IDS_JSON, '$[*]'
                                COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
   OR  (D.DOC_KIND = 'CLASSIFICATION_RULE'                                      -- 또는 해석 규정 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 해석 규정 원천 파일일 때
              SELECT Z.ID
              FROM   JSON_TABLE(:RULE_IDS_JSON, '$[*]'
                                COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
ORDER BY C.DOC_ID, C.SEM_CHUNK_NO                                               -- 문서 ID, 청크 번호 순
```

처리 순서: (1) 청크에 문서·출처·첫 위치·끝 위치를 `JOIN`한다. (2) 청크 시작 위치를 포함하는 최상위 단위(`U`)를 `LEFT JOIN`한다(없어도 청크는 나온다). (3) 그 단위가 결정 연번이면 `TCA_CLSF_DCSN_EVD`로 결정 ID를 얻는다. (4) 문서 종류별로 허용된 원천 파일의 청크만 남기고 문서·청크 번호 순으로 정렬한다. 순위·유사도 계산은 없다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_chunks chunks -->
```sql
-- ============================================================================
-- 조회명 : select_chunks (복사 실행용)
-- 값     : :CASE_IDS_JSON = '["20261211_000017"]', :RULE_IDS_JSON = '["20261211_000018"]'
--          근거: [로그 12-17] 의 허용 원천 값 체계 (select_chunks 자체 바인드는 기록 없음, 예시)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,                           -- 청크 ID (문서 ID:청크 번호)
       C.SEM_CHUNK_NO AS CHUNK_NO, D.DOC_KIND AS DOCUMENT_KIND,                 -- 청크 번호, 문서 종류
       S.SOURCE_KEY, D.CANONICAL_URL, C.CHUNK_BODY,                             -- 출처 키, 원문 URL, 청크 본문
       F.SOURCE_LOCATOR AS FIRST_LOCATOR,                                       -- 청크 첫 위치
       L.SOURCE_LOCATOR AS LAST_LOCATOR,                                        -- 청크 끝 위치
       U.SOURCE_LOCATOR AS UNIT_LOCATOR,                                        -- 청크가 속한 최상위 단위(연번·통칙) 위치
       E.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID,                            -- 결정 ID (결정 청크만)
       F.SOURCE_ARTIFACT_ID                                                     -- 원천 파일 ID
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C                           -- 의미 청크·임베딩
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D                                     -- 문서
       ON D.DOC_ID = C.DOC_ID                                                   -- 청크가 속한 문서
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
       ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID                                   -- 문서의 출처
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F                                 -- 문서 위치 (청크의 첫 위치)
       ON F.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND F.LOC_NO = C.FIRST_LOC_NO                                             -- 청크의 첫 위치 번호
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L                                 -- 문서 위치 (청크의 끝 위치)
       ON L.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND L.LOC_NO = C.LAST_LOC_NO                                              -- 청크의 끝 위치 번호
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC U                              -- 문서 위치 (청크가 속한 최상위 단위)
       ON U.DOC_ID = C.DOC_ID                                                   -- 같은 문서
      AND U.LOC_KIND IN ('SECTION', 'ARTICLE')                                  -- 절·조 단위 위치
      AND U.PARENT_LOC_NO IS NULL                                               -- 상위 위치가 없는 최상위 단위
      AND C.START_OFFSET >= U.START_OFFSET                                      -- 청크 시작이 단위 범위 안
      AND C.START_OFFSET < U.END_OFFSET                                         -- (끝 경계는 제외)
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E                        -- 결정과 근거 위치의 연결
       ON E.DOC_ID = U.DOC_ID                                                   -- 최상위 단위와 같은 문서
      AND E.LOC_NO = U.LOC_NO                                                   -- 같은 위치
      AND E.EVD_ROLE = 'DECISION_TEXT'                                          -- 결정 본문 근거만
WHERE  (D.DOC_KIND = 'CLASSIFICATION_DECISION'                                  -- 결정 사례 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 결정 사례 원천 파일일 때
              SELECT Z.ID
              FROM   JSON_TABLE('["20261211_000017"]', '$[*]'
                                COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
   OR  (D.DOC_KIND = 'CLASSIFICATION_RULE'                                      -- 또는 해석 규정 문서이면서
        AND F.SOURCE_ARTIFACT_ID IN (                                           -- 허용된 해석 규정 원천 파일일 때
              SELECT Z.ID
              FROM   JSON_TABLE('["20261211_000018"]', '$[*]'
                                COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
ORDER BY C.DOC_ID, C.SEM_CHUNK_NO                                               -- 문서 ID, 청크 번호 순
```

⑧ **조회 결과와 반환 컬럼.** 청크 한 건당 한 행.

| 컬럼 | 설명 |
|---|---|
| `CHUNK_ID` | 청크 ID(`DOC_ID:SEM_CHUNK_NO`). 이후 BM25·벡터·RRF가 공통으로 쓰는 키 |
| `CHUNK_NO` | 청크 번호(해석 규정 근거 ID `RULE:<번호>`에 쓰임) |
| `DOCUMENT_KIND` | 문서 종류(`CLASSIFICATION_DECISION` 결정 사례, `CLASSIFICATION_RULE` 해석 규정) |
| `SOURCE_KEY` | 출처 키 |
| `CANONICAL_URL` | 원문 URL |
| `CHUNK_BODY` | 청크 본문 |
| `FIRST_LOCATOR`, `LAST_LOCATOR` | 청크의 첫·끝 위치 표기 |
| `UNIT_LOCATOR` | 청크가 속한 최상위 단위(연번·통칙·주) 위치 표기 |
| `CLASSIFICATION_DECISION_ID` | 결정 ID(결정 청크에서만 값이 있음) |
| `SOURCE_ARTIFACT_ID` | 원천 파일 ID |

실제 결과: [로그 12-17](통합 전, 같은 문장) 첫 요청에서 **887행**. 같은 프로세스의 두 번째 이후 요청에서는 다시 호출되지 않았다. [실측 12-19] 약 0.9~1.2초(5.2절). 행 내용은 로그에 없다.

⑨ **다음 단계에 전달되는 데이터.** `Corpus(chunks, headings)`가 `unit_locator + chunk_body`를 Kiwi로 토큰화해 BM25 색인을 만들고 `by_id`(청크 ID → 행) 사전을 보관한다. R-4의 키워드 순위 계산(`search_chunks`, 결과를 `select_fused_chunks`의 `:CASE_KEYWORD_JSON`·`:RULE_KEYWORD_JSON`으로 전달), 통합 검색 결과의 청크 행 복원, 해석 규정 근거 찾기(`find_rule`), 결정 ID 수집(`case_documents`)이 이 데이터를 쓴다. `retrieval_agent`가 사용한다.

### 3.6 `select_hs_headings`: HS6 품명과 상위 호 품명

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | I-6 (초기화, I-5 바로 뒤) |
| ② 호출 클래스·메서드 | `TradeSearchService.corpus` → `TradeRepository.load_hs_headings(policy)` → `select("select_hs_headings")` |
| ③ 조회 목적 | 기준일에 유효한 한국 HSK 판본 **하나**를 골라, 허용 원천에 근거가 있는 6자리 소호의 품명과 4자리 상위 호 품명을 모두 읽는다. 품명 BM25의 색인 재료다 |
| ④ 실행 조건·시점 | I-5와 같은 코퍼스 캐시를 만들 때만. 기준일은 **조회 당일**이다(코퍼스를 만드는 시점의 `today_text()`, 질문의 기준일이 아님) |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ARTIFACT_IDS_JSON` | 허용된 HS 품명 원천 파일 ID | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:AS_OF_DATE` | 판본을 고를 기준일 | `as_of or today_text()` (코퍼스는 `as_of` 없이 호출) | `YYYYMMDD` 문자열(예: `'20261217'`) |

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_hs_headings -->
```sql
-- ============================================================================
-- 조회명 : select_hs_headings (HS 6자리 품명 + 4자리 상위 호 품명)
-- 목적   : 기준일에 유효한 한국 HSK 판본 하나의 6자리 소호 품명과 상위 호 품명을 읽는다
--          (신규·기존 판본을 섞지 않는다)
-- 입력   : :ARTIFACT_IDS_JSON (허용 원천 ID 배열), :AS_OF_DATE (판본 선택 기준일)
-- 반환   : HS 코드, 국문·영문 품명, 호 품명, 판본 표기, 판본 종료일 (5,613행)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_hs_headings)
-- ============================================================================
WITH USABLE AS (                                                                -- [1] 허용 원천 파일에 근거가 있는 HS 코드
    SELECT DISTINCT V.TERRITORY_KIND_CD, V.TERRITORY_ID, V.HS_EDITION_ID,       -- 관세 영역 종류, 영역 ID, 판본 ID
           V.HS_CD                                                              -- HS 코드
    FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V                           -- 코드·품명의 원천 파일 위치
    WHERE  V.SOURCE_ARTIFACT_ID IN (                                            -- 허용된 원천 파일만
               SELECT Z.ID
               FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                                 COLUMNS (ID VARCHAR2(20) PATH '$')) Z
           )
), EDITION AS (                                                                 -- [2] 기준일에 맞는 한국 HSK 판본 하나
    SELECT X.TERRITORY_KIND_CD, X.TERRITORY_ID, X.HS_EDITION_ID,                -- 관세 영역 종류, 영역 ID, 판본 ID
           X.EDITION_LABEL, X.VALID_END_DATE                                    -- 판본 표기, 판본 유효 종료일
    FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION X                          -- HS 판본
    WHERE  X.SCHEME_CD = 'KOREAN_HSK'                                           -- 한국 HSK 체계
      AND  EXISTS (                                                             -- 허용 원천에 근거가 있는 판본만
               SELECT 1
               FROM   USABLE U
               WHERE  U.TERRITORY_KIND_CD = X.TERRITORY_KIND_CD
                 AND  U.TERRITORY_ID = X.TERRITORY_ID
                 AND  U.HS_EDITION_ID = X.HS_EDITION_ID
           )
    ORDER BY CASE WHEN :AS_OF_DATE BETWEEN X.VALID_START_DATE AND X.VALID_END_DATE
                  THEN 0 ELSE 1 END,                                            -- 기준일을 포함하는 판본을 먼저
             X.VALID_START_DATE DESC                                            -- 없으면 가장 최근 판본
    FETCH FIRST 1 ROWS ONLY                                                     -- 판본은 하나만 사용
)
SELECT C.HS_CD AS HS_CODE, C.NM_KO AS NAME_KO, C.NM_EN AS NAME_EN,              -- HS 코드, 국문 품명, 영문 품명
       H.NM_KO AS HEADING_NAME_KO, E.EDITION_LABEL,                             -- 상위 호 품명, 판본 표기
       E.VALID_END_DATE AS EDITION_END_DATE                                     -- 판본 유효 종료일
FROM   EDITION E                                                                -- [2]에서 고른 판본
JOIN   USABLE U                                                                 -- [1]의 허용 코드
       ON U.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND U.TERRITORY_ID = E.TERRITORY_ID                                       -- 같은 관세 영역
      AND U.HS_EDITION_ID = E.HS_EDITION_ID                                     -- 같은 판본
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C                                   -- HS 코드와 품명 (6자리)
       ON C.TERRITORY_KIND_CD = U.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND C.TERRITORY_ID = U.TERRITORY_ID                                       -- 같은 관세 영역
      AND C.HS_EDITION_ID = U.HS_EDITION_ID                                     -- 같은 판본
      AND C.HS_CD = U.HS_CD                                                     -- 같은 코드
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H                                -- HS 코드와 품명 (상위 호 4자리)
       ON H.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND H.TERRITORY_ID = C.TERRITORY_ID                                       -- 같은 관세 영역
      AND H.HS_EDITION_ID = C.HS_EDITION_ID                                     -- 같은 판본
      AND H.HS_CD = SUBSTR(C.HS_CD, 1, 4)                                       -- 6자리 코드의 앞 4자리 = 호
      AND EXISTS (                                                              -- 상위 호도 허용 원천에 근거가 있어야 함
              SELECT 1
              FROM   USABLE P
              WHERE  P.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD
                AND  P.TERRITORY_ID = H.TERRITORY_ID
                AND  P.HS_EDITION_ID = H.HS_EDITION_ID
                AND  P.HS_CD = H.HS_CD
          )
WHERE  LENGTH(C.HS_CD) = 6                                                      -- 6자리 소호만
ORDER BY C.HS_CD                                                                -- 코드 순
```

처리 순서: (1) `USABLE`: 허용 원천 파일에 근거가 있는 코드 집합. (2) `EDITION`: `KOREAN_HSK` 판본 중 (1)에 걸리는 것을 기준일 포함 우선·최신 순으로 정렬해 **하나**만 고른다. (3) 그 판본의 6자리 코드(`C`)와 앞 4자리 상위 호(`H`)를 이어 반환한다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_hs_headings hs_headings -->
```sql
-- ============================================================================
-- 조회명 : select_hs_headings (복사 실행용)
-- 값     : :ARTIFACT_IDS_JSON = '["20261211_000001", "20261211_000002", "20261211_000008", "20261211_000011"]'
--          :AS_OF_DATE = '20261218'
--          근거: [실측 12-19] 의 품명 허용 원천 값과 기준일 (예시)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
WITH USABLE AS (                                                                -- [1] 허용 원천 파일에 근거가 있는 HS 코드
    SELECT DISTINCT V.TERRITORY_KIND_CD, V.TERRITORY_ID, V.HS_EDITION_ID,       -- 관세 영역 종류, 영역 ID, 판본 ID
           V.HS_CD                                                              -- HS 코드
    FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V                           -- 코드·품명의 원천 파일 위치
    WHERE  V.SOURCE_ARTIFACT_ID IN (                                            -- 허용된 원천 파일만
               SELECT Z.ID
               FROM   JSON_TABLE('["20261211_000001", "20261211_000002", "20261211_000008", "20261211_000011"]', '$[*]'
                                 COLUMNS (ID VARCHAR2(20) PATH '$')) Z
           )
), EDITION AS (                                                                 -- [2] 기준일에 맞는 한국 HSK 판본 하나
    SELECT X.TERRITORY_KIND_CD, X.TERRITORY_ID, X.HS_EDITION_ID,                -- 관세 영역 종류, 영역 ID, 판본 ID
           X.EDITION_LABEL, X.VALID_END_DATE                                    -- 판본 표기, 판본 유효 종료일
    FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_EDITION X                          -- HS 판본
    WHERE  X.SCHEME_CD = 'KOREAN_HSK'                                           -- 한국 HSK 체계
      AND  EXISTS (                                                             -- 허용 원천에 근거가 있는 판본만
               SELECT 1
               FROM   USABLE U
               WHERE  U.TERRITORY_KIND_CD = X.TERRITORY_KIND_CD
                 AND  U.TERRITORY_ID = X.TERRITORY_ID
                 AND  U.HS_EDITION_ID = X.HS_EDITION_ID
           )
    ORDER BY CASE WHEN '20261218' BETWEEN X.VALID_START_DATE AND X.VALID_END_DATE
                  THEN 0 ELSE 1 END,                                            -- 기준일을 포함하는 판본을 먼저
             X.VALID_START_DATE DESC                                            -- 없으면 가장 최근 판본
    FETCH FIRST 1 ROWS ONLY                                                     -- 판본은 하나만 사용
)
SELECT C.HS_CD AS HS_CODE, C.NM_KO AS NAME_KO, C.NM_EN AS NAME_EN,              -- HS 코드, 국문 품명, 영문 품명
       H.NM_KO AS HEADING_NAME_KO, E.EDITION_LABEL,                             -- 상위 호 품명, 판본 표기
       E.VALID_END_DATE AS EDITION_END_DATE                                     -- 판본 유효 종료일
FROM   EDITION E                                                                -- [2]에서 고른 판본
JOIN   USABLE U                                                                 -- [1]의 허용 코드
       ON U.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND U.TERRITORY_ID = E.TERRITORY_ID                                       -- 같은 관세 영역
      AND U.HS_EDITION_ID = E.HS_EDITION_ID                                     -- 같은 판본
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD C                                   -- HS 코드와 품명 (6자리)
       ON C.TERRITORY_KIND_CD = U.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND C.TERRITORY_ID = U.TERRITORY_ID                                       -- 같은 관세 영역
      AND C.HS_EDITION_ID = U.HS_EDITION_ID                                     -- 같은 판본
      AND C.HS_CD = U.HS_CD                                                     -- 같은 코드
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H                                -- HS 코드와 품명 (상위 호 4자리)
       ON H.TERRITORY_KIND_CD = C.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND H.TERRITORY_ID = C.TERRITORY_ID                                       -- 같은 관세 영역
      AND H.HS_EDITION_ID = C.HS_EDITION_ID                                     -- 같은 판본
      AND H.HS_CD = SUBSTR(C.HS_CD, 1, 4)                                       -- 6자리 코드의 앞 4자리 = 호
      AND EXISTS (                                                              -- 상위 호도 허용 원천에 근거가 있어야 함
              SELECT 1
              FROM   USABLE P
              WHERE  P.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD
                AND  P.TERRITORY_ID = H.TERRITORY_ID
                AND  P.HS_EDITION_ID = H.HS_EDITION_ID
                AND  P.HS_CD = H.HS_CD
          )
WHERE  LENGTH(C.HS_CD) = 6                                                      -- 6자리 소호만
ORDER BY C.HS_CD                                                                -- 코드 순
```

⑧ **조회 결과와 반환 컬럼.** 6자리 코드 한 건당 한 행.

| 컬럼 | 설명 |
|---|---|
| `HS_CODE` | HS 6자리 코드 |
| `NAME_KO`, `NAME_EN` | 소호 품명(국문·영문) |
| `HEADING_NAME_KO` | 상위 호(4자리) 품명 |
| `EDITION_LABEL` | 사용한 판본 표기 |
| `EDITION_END_DATE` | 판본 유효 종료일(요청 기준일이 이 날짜 뒤이면 판본 안내 문구를 붙임) |

실제 결과: [로그 12-17](통합 전, 같은 문장) **5,613행**. [실측 12-19] 약 2.2~2.7초(5.2절). 결정 품목 번호와 품명 번호를 이어 줄 때 **판본을 하나만 쓴다**(신규·기존 판본을 섞지 않는다).

⑨ **다음 단계에 전달되는 데이터.** `Corpus`가 `heading_name_ko + name_ko + name_en`으로 품명 BM25 색인과 `heading_by_code`(코드 → 행)를 만든다. `data_agent`의 `hs_candidates`(구성품 이름으로 BM25 상위 8개 품명 → HS 후보 풀), `retrieval_agent`의 `code_names`(결정 HS6의 품명 표시), `edition_notices`(판본 기간 안내)가 쓴다.

### 3.7 `select_tariff_artifacts`: 관세 영역별 관세율 원천 파일

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-2·R-3·R-8(조건부, 요청 중 여러 번 가능) |
| ② 호출 클래스·메서드 | 공통: `TradeRepository.tariff_artifacts(territories)` → `select("select_tariff_artifacts")`. 호출자: R-3 `TradeSearchService.restrictions`, R-2·R-8 `TradeRepository.rates_for`(세율 조회 직전) |
| ③ 조회 목적 | 요청한 관세 영역에 관세율 행이 적재된 원천 파일 ID를 찾는다. 세율 값은 읽지 않는다. 결과를 이용 정책과 맞춰 "자료 없음"과 "정책 제한"을 구분하고, 세율 조회에 쓸 허용 원천을 정한다 |
| ④ 실행 조건·시점 | R-3: 분석 주제에 관세가 있고 수입국이 있을 때(요청 수입국, 최대 3개). R-2·R-8: 세율 조회(`rates_for`)를 할 때마다 먼저. 캐시 없음(단 R-8은 `_last_rates`가 맞으면 `rates_for` 자체를 건너뜀) |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 원천을 찾을 관세 영역 코드 | `json.dumps(list(territories))` (R-3은 `analysis.importers[:3]`, R-2는 `["KOR"]`) | JSON 배열 문자열(예: `["VNM"]`) |

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_tariff_artifacts -->
```sql
-- ============================================================================
-- 조회명 : select_tariff_artifacts (관세 영역별 관세율 원천 파일)
-- 목적   : 요청한 관세 영역에 관세율 행이 적재된 원천 파일 ID 를 찾는다 (세율 값은 읽지 않는다)
--          "자료 없음"과 "이용 정책 제한"을 구분하는 재료다
-- 입력   : :TERRITORIES_JSON (관세 영역 코드 배열)
-- 반환   : TERRITORY_CODE (영역 코드), SOURCE_ARTIFACT_ID (관세율 원천 파일 ID)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_tariff_artifacts)
-- ============================================================================
SELECT T.TERRITORY_CD AS TERRITORY_CODE, A.SOURCE_ARTIFACT_ID                   -- 영역 코드, 원천 파일 ID
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T                               -- 관세 영역
CROSS JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                     -- 원천 파일 (모든 조합을 만든 뒤 EXISTS 로 거름)
WHERE  T.TERRITORY_CD IN (                                                      -- 요청한 관세 영역
           SELECT X.CODE
           FROM   JSON_TABLE(:TERRITORIES_JSON, '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  EXISTS (                                                                 -- 그 영역·원천 파일 조합의 관세율 행이 있어야 함
           SELECT 1
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E                 -- 관세율 한 줄
           WHERE  E.IMPORT_CUSTOMS_TERRITORY_KIND_CD = T.TERRITORY_KIND_CD      -- 같은 수입 관세 영역 종류
             AND  E.IMPORT_CUSTOMS_TERRITORY_ID = T.TERRITORY_ID                -- 같은 수입 관세 영역
             AND  E.SOURCE_ARTIFACT_ID = A.SOURCE_ARTIFACT_ID                   -- 같은 원천 파일
       )
```

처리 순서: (1) 요청한 영역과 모든 원천 파일을 `CROSS JOIN`으로 짝짓는다. (2) 그 영역·원천 파일 조합의 관세율 행이 실제로 있는 짝만 `EXISTS`로 남긴다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_tariff_artifacts tariff_artifacts -->
```sql
-- ============================================================================
-- 조회명 : select_tariff_artifacts (복사 실행용)
-- 값     : :TERRITORIES_JSON = '["VNM"]'
--          근거: [로그 12-17] 실제 바인드 값
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT T.TERRITORY_CD AS TERRITORY_CODE, A.SOURCE_ARTIFACT_ID                   -- 영역 코드, 원천 파일 ID
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T                               -- 관세 영역
CROSS JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                     -- 원천 파일 (모든 조합을 만든 뒤 EXISTS 로 거름)
WHERE  T.TERRITORY_CD IN (                                                      -- 요청한 관세 영역
           SELECT X.CODE
           FROM   JSON_TABLE('["VNM"]', '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  EXISTS (                                                                 -- 그 영역·원천 파일 조합의 관세율 행이 있어야 함
           SELECT 1
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E                 -- 관세율 한 줄
           WHERE  E.IMPORT_CUSTOMS_TERRITORY_KIND_CD = T.TERRITORY_KIND_CD      -- 같은 수입 관세 영역 종류
             AND  E.IMPORT_CUSTOMS_TERRITORY_ID = T.TERRITORY_ID                -- 같은 수입 관세 영역
             AND  E.SOURCE_ARTIFACT_ID = A.SOURCE_ARTIFACT_ID                   -- 같은 원천 파일
       )
```

⑧ **조회 결과와 반환 컬럼.**

| 컬럼 | 설명 |
|---|---|
| `TERRITORY_CODE` | 관세 영역 코드 |
| `SOURCE_ARTIFACT_ID` | 그 영역의 관세율이 적재된 원천 파일 ID |

실제 결과: [로그 12-17](통합 전, 같은 문장) 바인드 `["VNM"]`에 **1행**(베트남 관세율 원천 1건).

⑨ **다음 단계에 전달되는 데이터.** `{영역: [원천 파일 ID]}`(적재가 없는 영역은 빈 목록). `policy.tariff_sources(원천, 기준일)`이 (허용 원천, 제한 사유, 기간)을 돌려주며, R-3에서는 제한 사유가 있는 영역을 `restrictions`(제한 안내)로 State에 넣고, R-2·R-8에서는 허용 원천을 `select_rates`의 `:ARTIFACT_IDS_JSON`으로 넘긴다. 허용 원천이 없으면 세율 조회를 하지 않고 빈 결과를 돌려준다.

### 3.8 `select_fused_chunks`: 벡터 검색·RRF·상위 후보 통합 SQL

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-4 (조건부, 검색어마다 1회). R-9 넓힌 재검색에서 다시 실행 |
| ② 호출 클래스·메서드 | `retrieval_agent` → `TradeWorkflowService.retrieval_work` → `TradeSearchService.find_evidence` → `search_fused(query, vector, top)` → `TradeRepository.fused_chunks` → `select("select_fused_chunks")` |
| ③ 조회 목적 | 결정 사례와 해석 규정 두 종류의 **벡터 순위**와 Python이 전달한 **키워드(BM25) 순위**를 RRF로 합치고, 종류별 상위 후보를 **한 번의 호출**로 고른다. 순위·점수를 결과 열로 남겨 중간 검색 결과를 추적할 수 있다 |
| ④ 실행 조건·시점 | `plan.search`가 참일 때. 검색어(`plan.queries`)마다 임베딩(`text-embedding-3-small`, 1,536차원)을 한 번 만들고, 같은 검색어의 Kiwi+BM25 순위(사례·규정 각 최대 20)를 먼저 계산한 뒤 이 SQL을 1회 실행한다. 캐시 없음 |

| 단계 | 한글 제목 | `WITH` 이름 | 입력 | 출력 |
|---|---|---|---|---|
| 키워드 | 키워드 순위 부여 | `KEYWORD_SEARCH`: 바인드 JSON 배열을 `JSON_TABLE ... FOR ORDINALITY`로 펼쳐 순서를 순위(1부터)로 쓴다 | Python이 만든 청크 ID 순위 목록(사례·규정) | 종류, 청크 ID, 키워드 순위 |
| 벡터 | 벡터 검색 | `VECTOR_DISTANCES`(허용 원천 청크의 코사인 거리, 종류별 순위) → `VECTOR_SEARCH`(상위 `:SEARCH_COUNT`) | 질문 임베딩, 종류별 허용 원천 파일 ID | 종류, 청크 ID, 벡터 순위, 유사도 |
| 결합 | 검색 순위 결합 | `RRF_RANKING`: `FULL OUTER JOIN`으로 두 순위를 합치고 `BINARY_DOUBLE`로 점수 계산 | 두 순위 목록, `:RRF_C`(60) | 종류, 청크 ID, 두 순위, 유사도, RRF 점수 |
| 후보 | 상위 후보 선정 | `TOP_CANDIDATES`: `ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND …)` 후 `FINAL_RANK <= :FUSED_COUNT` | RRF 점수 목록, 개수 상수(12) | 종류별 상위 12건과 최종 순위 |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:QUERY_VECTOR` | 질문(검색어) 임베딩 | `array("f", embed(query))` | 1,536차원 실수 벡터 |
| `:CASE_KEYWORD_JSON` | 결정 사례 BM25 순위. **배열 순서가 순위**(1부터) | `json.dumps(corpus.search_chunks(query, CASE_KIND, SEARCH_TOP_K))` | 청크 ID(`문서ID:청크번호`) JSON 문자열 배열, 최대 20 |
| `:RULE_KEYWORD_JSON` | 해석 규정 BM25 순위 | `json.dumps(corpus.search_chunks(query, RULE_KIND, SEARCH_TOP_K))` | 위와 같음 |
| `:CASE_ARTIFACT_IDS_JSON` | 결정 사례 허용 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH, EMBEDDING_PATH))` | JSON 문자열 배열 |
| `:RULE_ARTIFACT_IDS_JSON` | 해석 규정 허용 원천 파일 ID | `id_list(policy.allowed(RULE_DOC, RAG_PATH, EMBEDDING_PATH))` | JSON 문자열 배열 |
| `:SEARCH_COUNT` | 종류별 벡터 상위 개수 | `SEARCH_TOP_K` | 20 |
| `:RRF_C` | RRF 상수 | `RRF_C` | 60 |
| `:FUSED_COUNT` | 종류별 최종 후보 개수 | `FUSED_TOP_K`, 넓힌 재검색은 `FUSED_TOP_K * 2` | 12 또는 24 |

⑥ **원본 SQL.** 소스 문장을 **주석까지 글자 그대로** 옮겼다(7.1절에서 문자열 대조).

<!-- query-verbatim: sql simple_project select_fused_chunks -->
```sql
-- name: select_fused_chunks
-- 통합 검색: 키워드(BM25 순위, Python 전달) + 벡터(코사인) 순위를 RRF 로 합쳐 종류별 상위 후보를 한 번에 낸다.
-- 단계: KEYWORD_SEARCH -> VECTOR_SEARCH -> RRF_RANKING -> TOP_CANDIDATES. 결정 사례와 해석 규정을 한 문장으로 처리한다.
-- RRF 점수 = 1 / (:RRF_C + 순위) 의 합 (BINARY_DOUBLE 로 Python 과 같은 배정밀도 계산). 동점은 청크 ID 순서다.
-- 허용 원천은 거리 계산 전에 거른다. 키워드 순위는 Python 이 이미 허용 코퍼스에서 만든 목록이다.
WITH KEYWORD_SEARCH AS (
    -- 사례·규정별 BM25 순위 (바인드 JSON 배열의 순서가 순위, 1부터)
    SELECT 'CLASSIFICATION_DECISION' AS DOCUMENT_KIND, K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE(:CASE_KEYWORD_JSON, '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
    UNION ALL
    SELECT 'CLASSIFICATION_RULE', K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE(:RULE_KEYWORD_JSON, '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
), VECTOR_DISTANCES AS (
    -- 허용된 원천의 청크만 질문 벡터와의 코사인 거리를 계산하고 종류별 순위를 매김
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE,
           ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY DISTANCE, CHUNK_ID) AS VECTOR_RANK
    FROM (
    SELECT D.DOC_KIND AS DOCUMENT_KIND, C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,
           VECTOR_DISTANCE(C.EMBEDDING, :QUERY_VECTOR, COSINE) AS DISTANCE
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D ON D.DOC_ID = C.DOC_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F ON F.DOC_ID = C.DOC_ID AND F.LOC_NO = C.FIRST_LOC_NO
    WHERE C.EMBEDDING IS NOT NULL
      AND ((D.DOC_KIND = 'CLASSIFICATION_DECISION'
            AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:CASE_ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
        OR (D.DOC_KIND = 'CLASSIFICATION_RULE'
            AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:RULE_ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)))
    )
), VECTOR_SEARCH AS (
    -- 종류별 거리 순위 상위 :SEARCH_COUNT 건
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE, VECTOR_RANK
    FROM VECTOR_DISTANCES
    WHERE VECTOR_RANK <= :SEARCH_COUNT
), RRF_RANKING AS (
    -- 두 순위의 합집합에 순위 역수를 더한 RRF 점수와 종류별 최종 순위
    SELECT NVL(V.DOCUMENT_KIND, K.DOCUMENT_KIND) AS DOCUMENT_KIND, NVL(V.CHUNK_ID, K.CHUNK_ID) AS CHUNK_ID,
           V.VECTOR_RANK, K.KEYWORD_RANK, 1 - V.DISTANCE AS SIMILARITY,
           NVL(1d / (:RRF_C + V.VECTOR_RANK), 0d) + NVL(1d / (:RRF_C + K.KEYWORD_RANK), 0d) AS RRF_SCORE
    FROM VECTOR_SEARCH V
    FULL OUTER JOIN KEYWORD_SEARCH K ON K.DOCUMENT_KIND = V.DOCUMENT_KIND AND K.CHUNK_ID = V.CHUNK_ID
), TOP_CANDIDATES AS (
    SELECT R.*, ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY RRF_SCORE DESC, CHUNK_ID) AS FINAL_RANK
    FROM RRF_RANKING R
)
SELECT DOCUMENT_KIND, CHUNK_ID, VECTOR_RANK, KEYWORD_RANK, SIMILARITY, RRF_SCORE, FINAL_RANK
FROM TOP_CANDIDATES
WHERE FINAL_RANK <= :FUSED_COUNT
ORDER BY DOCUMENT_KIND, FINAL_RANK
```

처리 순서: (1) `KEYWORD_SEARCH`: 두 JSON 배열을 `JSON_TABLE ... FOR ORDINALITY`로 펼쳐 순서를 키워드 순위로 쓴다. (2) `VECTOR_DISTANCES`: 종류별 허용 원천의 청크만 질문 벡터와 코사인 거리를 계산하고 종류별로 거리순(동점은 청크 ID순) 순위를 매긴다. (3) `VECTOR_SEARCH`: 종류별 순위 `:SEARCH_COUNT` 이하만 남긴다. (4) `RRF_RANKING`: 벡터 상위와 키워드 순위를 `FULL OUTER JOIN`(종류·청크 ID)으로 합쳐 한쪽에만 있는 청크도 포함하고, 점수 = `NVL(1d/(:RRF_C+벡터순위),0d) + NVL(1d/(:RRF_C+키워드순위),0d)`를 `BINARY_DOUBLE`로 구한다. 유사도는 `1 - 거리`다. (5) `TOP_CANDIDATES`: 종류별로 점수 내림차순(동점은 청크 ID순) `FINAL_RANK`를 매기고 `:FUSED_COUNT` 이하만 반환한다.

- 허용 원천 파일 필터는 **거리 계산 전에** 적용한다. 키워드 순위는 Python이 이미 허용 코퍼스에서 만든 목록이다.
- RRF 점수는 `Σ 1/(RRF_C + 순위)`, 동점은 청크 ID 순서다. `BINARY_DOUBLE`로 계산해 Python 배정밀도 계산과 같은 값이며, 44문항 비교에서 유사도(1e-12)·순위가 일치했다.

⑦ **복사 실행용 SQL.** 질문 임베딩은 저장 청크의 임베딩으로, BM25 순위는 예시 값으로 넣었다.

<!-- query-copy: sql simple_project select_fused_chunks fused -->
```sql
-- ============================================================================
-- 조회명 : select_fused_chunks (복사 실행용)
-- 값     : QUERY_VECTOR = 저장 청크 20261211_000001:1 의 임베딩 (질문 벡터 대신)
--          CASE_KEYWORD_JSON = '["20261211_000001:1", "20261211_000001:3"]', RULE_KEYWORD_JSON = '[]' (BM25 순위 예시)
--          CASE_ARTIFACT_IDS_JSON = '["20261211_000017"]', RULE_ARTIFACT_IDS_JSON = '["20261211_000018"]'
--          SEARCH_COUNT = 20, RRF_C = 60, FUSED_COUNT = 12 (설정 상수)
--          근거: 예시 (통합 쿼리의 질문별 바인드 값은 문서에 기록하지 않았다)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
-- name: select_fused_chunks
-- 통합 검색: 키워드(BM25 순위, Python 전달) + 벡터(코사인) 순위를 RRF 로 합쳐 종류별 상위 후보를 한 번에 낸다.
-- 단계: KEYWORD_SEARCH -> VECTOR_SEARCH -> RRF_RANKING -> TOP_CANDIDATES. 결정 사례와 해석 규정을 한 문장으로 처리한다.
-- RRF 점수 = 1 / (:RRF_C + 순위) 의 합 (BINARY_DOUBLE 로 Python 과 같은 배정밀도 계산). 동점은 청크 ID 순서다.
-- 허용 원천은 거리 계산 전에 거른다. 키워드 순위는 Python 이 이미 허용 코퍼스에서 만든 목록이다.
WITH KEYWORD_SEARCH AS (
    -- 사례·규정별 BM25 순위 (바인드 JSON 배열의 순서가 순위, 1부터)
    SELECT 'CLASSIFICATION_DECISION' AS DOCUMENT_KIND, K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE('["20261211_000001:1", "20261211_000001:3"]', '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
    UNION ALL
    SELECT 'CLASSIFICATION_RULE', K.KEYWORD_RANK, K.CHUNK_ID
    FROM JSON_TABLE('[]', '$[*]' COLUMNS (KEYWORD_RANK FOR ORDINALITY, CHUNK_ID VARCHAR2(100) PATH '$')) K
), VECTOR_DISTANCES AS (
    -- 허용된 원천의 청크만 질문 벡터와의 코사인 거리를 계산하고 종류별 순위를 매김
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE,
           ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY DISTANCE, CHUNK_ID) AS VECTOR_RANK
    FROM (
    SELECT D.DOC_KIND AS DOCUMENT_KIND, C.DOC_ID || ':' || C.SEM_CHUNK_NO AS CHUNK_ID,
           VECTOR_DISTANCE(C.EMBEDDING, (SELECT Q.EMBEDDING FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK Q WHERE Q.DOC_ID = '20261211_000001' AND Q.SEM_CHUNK_NO = 1), COSINE) AS DISTANCE
    FROM TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_SEM_CHUNK C
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC D ON D.DOC_ID = C.DOC_ID
    JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC F ON F.DOC_ID = C.DOC_ID AND F.LOC_NO = C.FIRST_LOC_NO
    WHERE C.EMBEDDING IS NOT NULL
      AND ((D.DOC_KIND = 'CLASSIFICATION_DECISION'
            AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000017"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z))
        OR (D.DOC_KIND = 'CLASSIFICATION_RULE'
            AND F.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000018"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)))
    )
), VECTOR_SEARCH AS (
    -- 종류별 거리 순위 상위 :SEARCH_COUNT 건
    SELECT DOCUMENT_KIND, CHUNK_ID, DISTANCE, VECTOR_RANK
    FROM VECTOR_DISTANCES
    WHERE VECTOR_RANK <= 20
), RRF_RANKING AS (
    -- 두 순위의 합집합에 순위 역수를 더한 RRF 점수와 종류별 최종 순위
    SELECT NVL(V.DOCUMENT_KIND, K.DOCUMENT_KIND) AS DOCUMENT_KIND, NVL(V.CHUNK_ID, K.CHUNK_ID) AS CHUNK_ID,
           V.VECTOR_RANK, K.KEYWORD_RANK, 1 - V.DISTANCE AS SIMILARITY,
           NVL(1d / (60 + V.VECTOR_RANK), 0d) + NVL(1d / (60 + K.KEYWORD_RANK), 0d) AS RRF_SCORE
    FROM VECTOR_SEARCH V
    FULL OUTER JOIN KEYWORD_SEARCH K ON K.DOCUMENT_KIND = V.DOCUMENT_KIND AND K.CHUNK_ID = V.CHUNK_ID
), TOP_CANDIDATES AS (
    SELECT R.*, ROW_NUMBER() OVER (PARTITION BY DOCUMENT_KIND ORDER BY RRF_SCORE DESC, CHUNK_ID) AS FINAL_RANK
    FROM RRF_RANKING R
)
SELECT DOCUMENT_KIND, CHUNK_ID, VECTOR_RANK, KEYWORD_RANK, SIMILARITY, RRF_SCORE, FINAL_RANK
FROM TOP_CANDIDATES
WHERE FINAL_RANK <= 12
ORDER BY DOCUMENT_KIND, FINAL_RANK
```

⑧ **조회 결과와 반환 컬럼.** 청크 한 건당 한 행, 종류별 최대 12행(두 종류 합 최대 24행. 넓힌 재검색은 종류별 최대 24행).

| 컬럼 | 설명 |
|---|---|
| `DOCUMENT_KIND` | 문서 종류(`CLASSIFICATION_DECISION`·`CLASSIFICATION_RULE`) |
| `CHUNK_ID` | 청크 ID(`문서ID:청크번호`) |
| `VECTOR_RANK` | 벡터 순위(벡터 상위 20에 없으면 `NULL`) |
| `KEYWORD_RANK` | 키워드 순위(없으면 `NULL`) |
| `SIMILARITY` | `1 - 코사인 거리`(벡터 상위가 아니면 `NULL`) |
| `RRF_SCORE` | RRF 점수 |
| `FINAL_RANK` | 종류별 최종 순위 |

실제 결과: [실측 12-19 통합 후] 44문항 × 종류 2, 고정 프록시 벡터로 기존 분리 방식(`search()`)과 비교해 **청크 순서·벡터 순위·키워드 순위·유사도(1e-12)·최종 순위 불일치 0**이다. 질문당 DB 호출(청크 검색+결정 조회) 중앙값은 4 → 2이고 문항 합계 시간 중앙값은 764 → 409 ms(임베딩 API·LLM 제외)다([전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) 2·3절). 행 단위 결과는 문서에 싣지 않았다.

⑨ **다음 단계에 전달되는 데이터.** Python `fused_chunks`가 `Decimal`·`NULL`을 정수·실수·`None`으로 바꿔 `{종류: [청크 순위 행]}`을 돌려주고, `search_fused`가 코퍼스의 청크 행(`by_id`)과 합쳐 `ChunkHit` 목록을 만든다. 검색어가 여럿이면 Python `merge_hits`가 검색어별 순위를 다시 RRF로 합친다(비교 대상 전용 검색어는 제외, 4.3절). 결정 사례 청크의 결정 ID는 R-5·R-7로, 해석 규정 청크는 `rule_documents`의 `RULE:` 근거로 간다.

### 3.9 `select_decision_ids_by_entry`: 질문 연번 → 결정 ID

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-6 (조건부, R-4·R-5 뒤) |
| ② 호출 클래스·메서드 | `find_evidence` → `TradeSearchService.case_documents` → `TradeRepository.decision_ids_by_entry(policy, analysis.entry_numbers)` → `select("select_decision_ids_by_entry")` |
| ③ 조회 목적 | 질문에 적힌 고시 연번을 결정 ID로 바꾼다. 허용 원천에 결정 본문이 있는 결정만 돌려준다 |
| ④ 실행 조건·시점 | 질문 분석 결과에 연번(`entry_numbers`)이 있을 때만. 없으면 쿼리 없이 빈 목록. 캐시 없음 |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:ENTRIES_JSON` | 질문이 지정한 고시 연번 | `json.dumps(entries)` | JSON 숫자 배열(예: `[563]`) |
| `:ARTIFACT_IDS_JSON` | 허용된 결정 사례 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 문자열 배열 |

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_decision_ids_by_entry -->
```sql
-- ============================================================================
-- 조회명 : select_decision_ids_by_entry (고시 연번 → 결정 ID)
-- 목적   : 질문이 지정한 연번의 결정 ID를 구한다 (허용 원천에 본문이 있는 결정만)
-- 입력   : :ENTRIES_JSON (고시 연번 배열), :ARTIFACT_IDS_JSON (허용 원천 ID 배열)
-- 반환   : CLASSIFICATION_DECISION_ID (결정 ID), NOTICE_ENTRY_NO (고시 연번)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_decision_ids_by_entry)
-- ============================================================================
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO          -- 결정 ID, 고시 연번
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 품목분류 결정 사례
WHERE  D.NOTICE_ENTRY_NO IN (                                                   -- 질문이 지정한 연번
           SELECT X.NO
           FROM   JSON_TABLE(:ENTRIES_JSON, '$[*]'
                             COLUMNS (NO NUMBER PATH '$')) X
       )
  AND  EXISTS (                                                                 -- 허용 원천에 결정 본문 근거가 있어야 함
           SELECT 1
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E                -- 결정과 근거 위치의 연결
           JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L                      -- 문서 위치
                  ON L.DOC_ID = E.DOC_ID                                        -- 근거가 있는 문서
                 AND L.LOC_NO = E.LOC_NO                                        -- 근거가 있는 위치
           WHERE  E.CLSF_DCSN_ID = D.CLSF_DCSN_ID                               -- 같은 결정
             AND  E.EVD_ROLE = 'DECISION_TEXT'                                  -- 결정 본문 근거
             AND  L.SOURCE_ARTIFACT_ID IN (                                     -- 허용된 원천 파일만
                      SELECT Z.ID
                      FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                                        COLUMNS (ID VARCHAR2(20) PATH '$')) Z
                  )
       )
ORDER BY D.NOTICE_ENTRY_NO                                                      -- 연번 순
```

처리 순서: (1) 연번이 일치하는 결정을 찾는다. (2) 결정 본문 근거 위치의 원천 파일이 허용 목록에 있는 결정만 남긴다(`EXISTS`). (3) 연번 순으로 정렬한다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_decision_ids_by_entry ids_by_entry -->
```sql
-- ============================================================================
-- 조회명 : select_decision_ids_by_entry (복사 실행용)
-- 값     : :ENTRIES_JSON = '[563]', :ARTIFACT_IDS_JSON = '["20261211_000017"]'
--          근거: 예시 (연번 563 은 [기록 12-18] 질문, 원천은 [로그 12-17] 값 체계)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO          -- 결정 ID, 고시 연번
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 품목분류 결정 사례
WHERE  D.NOTICE_ENTRY_NO IN (                                                   -- 질문이 지정한 연번
           SELECT X.NO
           FROM   JSON_TABLE('[563]', '$[*]'
                             COLUMNS (NO NUMBER PATH '$')) X
       )
  AND  EXISTS (                                                                 -- 허용 원천에 결정 본문 근거가 있어야 함
           SELECT 1
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E                -- 결정과 근거 위치의 연결
           JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L                      -- 문서 위치
                  ON L.DOC_ID = E.DOC_ID                                        -- 근거가 있는 문서
                 AND L.LOC_NO = E.LOC_NO                                        -- 근거가 있는 위치
           WHERE  E.CLSF_DCSN_ID = D.CLSF_DCSN_ID                               -- 같은 결정
             AND  E.EVD_ROLE = 'DECISION_TEXT'                                  -- 결정 본문 근거
             AND  L.SOURCE_ARTIFACT_ID IN (                                     -- 허용된 원천 파일만
                      SELECT Z.ID
                      FROM   JSON_TABLE('["20261211_000017"]', '$[*]'
                                        COLUMNS (ID VARCHAR2(20) PATH '$')) Z
                  )
       )
ORDER BY D.NOTICE_ENTRY_NO                                                      -- 연번 순
```

⑧ **조회 결과와 반환 컬럼.**

| 컬럼 | 설명 |
|---|---|
| `CLASSIFICATION_DECISION_ID` | 결정 ID |
| `NOTICE_ENTRY_NO` | 고시 연번 |

실제 결과: 기록 없음. [로그 12-17] 질문에는 연번이 없어 호출되지 않았다.

⑨ **다음 단계에 전달되는 데이터.** 결정 ID 목록. `case_documents`가 이 ID를 **검색 결과보다 앞에** 두고 대상 확인 결정(R-5)과 검색 청크의 결정 ID를 뒤에 붙여 중복을 지운 뒤 상한(`MAX_CASES = 5`, 넓힌 재검색 8, 비교 대상 수만큼 추가)까지 R-7로 넘긴다.

### 3.10 `select_decisions`: 결정 원문과 번호 항목 통합 SQL

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-5(비교 질문의 후보 일괄 확인, 대상마다), R-7(근거 결정 조회). R-9에서 다시 실행 |
| ② 호출 클래스·메서드 | R-7: `find_evidence` → `case_documents` → `TradeRepository.decision_documents` → `decision_document_map(policy, ids)` → `select("select_decisions")`. R-5: `find_evidence` → `matching_hits(analysis, target, hits)` → `decision_document_map` → 같은 조회 |
| ③ 조회 목적 | 결정 ID마다 결정 메타데이터(연번, 품명, 고시 번호, 공표일, 상태 등), **결정 원문**(문서 전문에서 위치 범위를 잘라 온 본문), **결정에 딸린 번호 항목(HS 번호)** 을 한 번에 읽는다 |
| ④ 실행 조건·시점 | R-7: 결정 ID가 하나 이상일 때(없으면 쿼리 없이 빈 목록). R-5: 비교 대상이 둘 이상인 질문에서 대상마다, 그 대상의 검색 순위가 가리키는 후보 결정 전체로 1회. 캐시 없음 |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:IDS_JSON` | 읽을 결정 ID | R-7: `case_documents`가 연번 결정 → 대상 확인 결정 → 검색 청크 결정 순으로 모아 중복 제거·상한 적용한 목록. R-5: 대상 검색 순위의 결정 ID(중복 제거) | JSON 문자열 배열(예: `["20261211_000376", …]`) |
| `:ARTIFACT_IDS_JSON` | 허용된 결정 사례 원천 파일 ID | `id_list(policy.allowed(CLSF_DECISION, RAG_PATH))` | JSON 문자열 배열 |

⑥ **원본 SQL.** 소스 문장을 **주석까지 글자 그대로** 옮겼다(7.1절에서 문자열 대조).

<!-- query-verbatim: sql simple_project select_decisions -->
```sql
-- name: select_decisions
-- 결정 원문(LOCATION_BODY)은 위치 테이블에 본문이 없어 문서 전문(EXTRACTED_BODY)의 위치 범위에서 잘라 온다 (START_OFFSET 은 0 기준).
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO, D.ITEM_NM AS ITEM_NAME,
       D.DCSN_REF_NO AS DECISION_REF_NO, D.PUBLISHED_ON, D.MEETING_LABEL, D.AGENCY_NM AS AGENCY_NAME,
       D.DCSN_STATUS_CD AS DECISION_STATUS_CODE, D.STATUS_CHANGED_ON, D.SUCCESSOR_ENTRY_RAW,
       D.HEADING_RESULT_CD AS HEADING_RESULT_CODE, D.REVIEW_STATE, D.GOODS_DESC AS GOODS_DESCRIPTION,
       D.DCSN_REASON AS DECISION_REASON, L.SOURCE_LOCATOR,
       DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1) AS LOCATION_BODY,
       S.SOURCE_KEY, X.CANONICAL_URL,
       -- 결정에 딸린 추출 번호 항목을 같은 행의 JSON 배열로 묶는다 (별도 항목 조회 없음, 항목 순서 유지)
       (SELECT JSON_ARRAYAGG(JSON_OBJECT('CODE_ROLE_CODE' VALUE I.CD_ROLE_CD, 'HS_CODE_RAW' VALUE I.HS_CD_RAW,
                                         'HS6_CODE' VALUE I.HS6_CD, 'CURRENT_MATCH_CODE' VALUE I.CURRENT_MATCH_CD
                                         NULL ON NULL) ORDER BY I.ITEM_NO RETURNING CLOB)
          FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I
         WHERE I.CLSF_DCSN_ID = D.CLSF_DCSN_ID) AS ITEMS_JSON
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
  ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC X ON X.DOC_ID = E.DOC_ID
WHERE D.CLSF_DCSN_ID IN
      (SELECT Y.ID FROM JSON_TABLE(:IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Y)
  AND L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
```

처리 순서: (1) 요청한 결정 ID로 결정·출처를 읽는다. (2) 결정 본문 근거 위치(`EVD_ROLE = 'DECISION_TEXT'`)와 문서를 이어 원문의 시작·끝 오프셋을 얻는다. (3) 허용 원천 파일의 위치만 남긴다. (4) `DBMS_LOB.SUBSTR`로 문서 전문에서 그 범위(최대 32,000자)를 잘라 `LOCATION_BODY`로 돌려준다. (5) 각 결정 행마다 스칼라 서브쿼리가 그 결정의 항목을 `ITEM_NO` 순서로 `JSON_ARRAYAGG`(`RETURNING CLOB`, `NULL ON NULL`)해 `ITEMS_JSON` 한 열로 돌려준다. 항목이 없으면 `NULL`이다. 정렬 지정은 없고 Python이 요청한 ID 순서로 다시 놓는다.

⑦ **복사 실행용 SQL.**

<!-- query-copy: sql simple_project select_decisions decisions -->
```sql
-- ============================================================================
-- 조회명 : select_decisions (복사 실행용)
-- 값     : :IDS_JSON = '["20261211_000376", "20261211_000024", "20261211_000178", "20261211_000187", "20261211_000409"]'
--          :ARTIFACT_IDS_JSON = '["20261211_000017"]'
--          근거: [로그 12-17] 실제 바인드 값
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
-- name: select_decisions
-- 결정 원문(LOCATION_BODY)은 위치 테이블에 본문이 없어 문서 전문(EXTRACTED_BODY)의 위치 범위에서 잘라 온다 (START_OFFSET 은 0 기준).
SELECT D.CLSF_DCSN_ID AS CLASSIFICATION_DECISION_ID, D.NOTICE_ENTRY_NO, D.ITEM_NM AS ITEM_NAME,
       D.DCSN_REF_NO AS DECISION_REF_NO, D.PUBLISHED_ON, D.MEETING_LABEL, D.AGENCY_NM AS AGENCY_NAME,
       D.DCSN_STATUS_CD AS DECISION_STATUS_CODE, D.STATUS_CHANGED_ON, D.SUCCESSOR_ENTRY_RAW,
       D.HEADING_RESULT_CD AS HEADING_RESULT_CODE, D.REVIEW_STATE, D.GOODS_DESC AS GOODS_DESCRIPTION,
       D.DCSN_REASON AS DECISION_REASON, L.SOURCE_LOCATOR,
       DBMS_LOB.SUBSTR(X.EXTRACTED_BODY, LEAST(L.END_OFFSET - L.START_OFFSET, 32000), L.START_OFFSET + 1) AS LOCATION_BODY,
       S.SOURCE_KEY, X.CANONICAL_URL,
       -- 결정에 딸린 추출 번호 항목을 같은 행의 JSON 배열로 묶는다 (별도 항목 조회 없음, 항목 순서 유지)
       (SELECT JSON_ARRAYAGG(JSON_OBJECT('CODE_ROLE_CODE' VALUE I.CD_ROLE_CD, 'HS_CODE_RAW' VALUE I.HS_CD_RAW,
                                         'HS6_CODE' VALUE I.HS6_CD, 'CURRENT_MATCH_CODE' VALUE I.CURRENT_MATCH_CD
                                         NULL ON NULL) ORDER BY I.ITEM_NO RETURNING CLOB)
          FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM I
         WHERE I.CLSF_DCSN_ID = D.CLSF_DCSN_ID) AS ITEMS_JSON
FROM TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S ON S.DATA_SOURCE_ID = D.DATA_SOURCE_ID
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_EVD E
  ON E.CLSF_DCSN_ID = D.CLSF_DCSN_ID AND E.EVD_ROLE = 'DECISION_TEXT'
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_LOC L ON L.DOC_ID = E.DOC_ID AND L.LOC_NO = E.LOC_NO
JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_DOC X ON X.DOC_ID = E.DOC_ID
WHERE D.CLSF_DCSN_ID IN
      (SELECT Y.ID FROM JSON_TABLE('["20261211_000376", "20261211_000024", "20261211_000178", "20261211_000187", "20261211_000409"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Y)
  AND L.SOURCE_ARTIFACT_ID IN (SELECT Z.ID FROM JSON_TABLE('["20261211_000017"]', '$[*]' COLUMNS (ID VARCHAR2(20) PATH '$')) Z)
```

⑧ **조회 결과와 반환 컬럼.** 결정 한 건당 한 행.

| 컬럼 | 설명 |
|---|---|
| `CLASSIFICATION_DECISION_ID` | 결정 ID |
| `NOTICE_ENTRY_NO` | 고시 연번 |
| `ITEM_NAME` | 품목명 |
| `DECISION_REF_NO` | 결정 고시 번호 |
| `PUBLISHED_ON` | 공표일 |
| `MEETING_LABEL` | 회의 표기 |
| `AGENCY_NAME` | 기관명 |
| `DECISION_STATUS_CODE` | 결정 상태 코드(`ACTIVE` 유효, `REPLACED` 삭제 후 재변경, `DELETED` 삭제) |
| `STATUS_CHANGED_ON` | 상태 변경일 |
| `SUCCESSOR_ENTRY_RAW` | 후속 연번 원문 |
| `HEADING_RESULT_CODE` | 호 결과 코드 |
| `REVIEW_STATE` | 검토 상태 |
| `GOODS_DESCRIPTION` | 물품 설명 |
| `DECISION_REASON` | 결정 이유 |
| `SOURCE_LOCATOR` | 원문 위치 표기 |
| `LOCATION_BODY` | 결정 원문(최대 32,000자) |
| `SOURCE_KEY` | 출처 키 |
| `CANONICAL_URL` | 원문 URL |
| `ITEMS_JSON` | 번호 항목 배열(CLOB JSON). 항목 키: `CODE_ROLE_CODE`(`PREVIOUS` 변경 전·`DECIDED` 결정), `HS_CODE_RAW`(HS 번호 원문), `HS6_CODE`(HS 6자리), `CURRENT_MATCH_CODE`(현행 HSK 대응 결과) |

실제 결과: [실측 12-19 통합 후] 44문항의 후보 결정으로 이전 방식(원문 조회 + 항목 조회)과 비교해 **결정 상세 불일치 0**이다. 비교 질문 10건(대상 물품 20개)의 `matching_hits`는 대상당 DB 호출 평균 7.35(최대 12) → **1**, 대상당 시간 중앙값 1,110 → 158 ms, **선택된 결정 20/20 일치**였다. 일괄 조회는 후보를 한꺼번에 읽어 읽은 행이 늘 수 있다(20대상 합계 147 → 236행, 약 1.6배, 전송량 약 408 → 663 KB). 호출 수 감소가 더 커서 시간은 줄었다([전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) 4절). 통합 전 [로그 12-17]에서는 결정 5건 원문 5행 + 항목 14행을 두 번에 나눠 읽었다.

⑨ **다음 단계에 전달되는 데이터.** `decision_document_map`이 `ITEMS_JSON`을 풀어 기존 소문자 항목 키로 되돌리고, 결정 ID → `CASE:<연번>` 근거 문서(고시 원문은 앞 `CASE_TEXT_LIMIT = 3000`자, 변경 전·후 번호 줄, 원문 품명 번호와 결정 번호의 짝)를 만든다. R-7 결과는 `evidence`가 되어 `answer_agent`의 답변 재료가 되고 `verification_agent`가 인용 ID를 대조한다. `decision.decided_hs6`(역할이 `DECIDED`인 HS6)은 `data_agent`의 HS 후보 풀과 관세율 조회 입력이 된다. R-5에서는 Python이 검색 순위가 높은 후보부터 원문에 대상 품명(대상 말의 마지막 핵심 명사)이 있는지 대조해 대상당 `TARGET_TOP_K = 2`건까지 고르며, 고른 결정은 R-7의 결정 ID 앞쪽에 놓인다.

### 3.11 `select_rates`: 관세율

| 항목 | 내용 |
|---|---|
| ① 실행 순서 | R-2(조건부, 직접 관세율 질문의 품명 확인), R-8(조건부, `data_agent`). R-9 재검색 뒤 `data_agent`가 다시 실행되면 같은 인자일 때 `_last_rates`를 재사용 |
| ② 호출 클래스·메서드 | R-8: `data_agent` → `TradeWorkflowService.data_work` → `TradeSearchService.tariffs` → `read_rates` → `TradeRepository.rates_for` → (`tariff_artifacts` 뒤) `select("select_rates")`. R-2: `TradePlannerService.direct_analysis` → `TradeSearchService.is_official_name` → `read_rates` → 같은 경로 |
| ③ 조회 목적 | 요청한 수입 관세 영역과 HS 6자리의 **세율 행 전체**를 한 번에 읽는다(관세 영역 목록 × HS6 목록). 세율 한 줄에 구성 요소(종가·종량 등)가 붙어 여러 행이 된다. 순위·추정 없이 `WHERE` 조건으로만 거른다 |
| ④ 실행 조건·시점 | `plan.tariff`이고 수입국과 HS 대상(질문의 HS 번호 또는 선택된 후보, 최대 4개)이 있으며 정책 제한이 없는 영역이 있을 때. 3.7의 허용 원천이 없으면 실행하지 않는다. 캐시: 요청 안의 `_last_rates`(같은 정책 서명·영역·HS·기준일이면 재사용) |

⑤ **입력 파라미터.**

| 바인드 | 한글 설명 | 값을 만드는 코드 | 값의 형태 |
|---|---|---|---|
| `:TERRITORIES_JSON` | 수입 관세 영역 코드 | `json.dumps(list(territories))` (제한되지 않은 요청 영역) | `["KOR"]` |
| `:HS6_JSON` | HS 6자리 | `json.dumps(list(dict.fromkeys(hs6_codes)))` | `["330499"]`(HSK 10자리도 앞 6자리만 바인드) |
| `:ARTIFACT_IDS_JSON` | 정책이 기준일에 허용한 관세율 원천 파일 | 3.7 결과 → `policy.tariff_sources(원천, 기준일)[0]` | `["20261211_000005"]` |
| `:NAME_IDS_JSON` | 허용된 HS 품명 원천 파일(세율 정책과 별개) | `id_list(policy.allowed(HS_CODE, SQL_PATH, RAG_PATH))` | JSON 문자열 배열 |
| `:AS_OF_DATE` | 평가 기준일 | `reference.evaluated_date` (질문의 날짜, 없으면 조회 당일) | `YYYYMMDD` |
| `:CONFIRMED_ONLY` | 시작일이 확인된 세율만 쓸지 | `int(date_value < today_text())` | `0` 또는 `1`(기준일이 과거이면 1) |

⑥ **원본 SQL.**

<!-- query-source: sql simple_project select_rates -->
```sql
-- ============================================================================
-- 조회명 : select_rates (관세율 + 구성 요소)
-- 목적   : 수입 관세 영역 × HS 6자리의 세율 행을 기준일·정책·협정 조건으로 걸러 읽는다
-- 입력   : :TERRITORIES_JSON, :HS6_JSON, :ARTIFACT_IDS_JSON, :NAME_IDS_JSON (모두 JSON 배열),
--          :AS_OF_DATE (기준일 YYYYMMDD), :CONFIRMED_ONLY (0/1)
-- 반환   : 세율 한 줄 × 구성 요소 단위의 행 (세번, 세율 구분, 협정, 세율 표현, 유효기간, 출처 등)
-- 구분   : 현재 구현 [소스] simple_project/repository/trade_repository.sql (name: select_rates)
-- ============================================================================
SELECT T.TERRITORY_CD AS TERRITORY_CODE, E.HS6_CD AS HS6_CODE,                  -- 관세 영역 코드, HS 6자리
       E.TARIFF_ENTRY_ID, E.NATIONAL_CD_RAW AS NATIONAL_CODE_RAW,               -- 세율 행 ID, 국가 세번 원문
       H.NM_KO AS NAME_KO, H.NM_EN AS NAME_EN,                                  -- 품명(국문), 품명(영문)
       E.RATE_KIND_CD AS RATE_KIND_CODE, K.CMN_CD_NM AS RATE_KIND_NAME,         -- 세율 구분 코드, 세율 구분 이름
       E.AGREEMENT_LABEL, E.ORIGIN_COUNTRY_CD AS ORIGIN_COUNTRY_CODE,           -- 협정 명칭, 원산지 국가
       E.ORIGIN_CONDITION, E.USAGE_CD AS USAGE_CODE,                            -- 원산지 조건, 용도 부호
       UR.CMN_CD_NM AS USAGE_NAME, E.RATE_FORM_CD AS RATE_FORM_CODE,            -- 용도 이름, 세율 형태 코드
       E.COMBINE_RULE_CD AS COMBINE_RULE_CODE, E.RATE_EXPRESSION,               -- 결합 규칙 코드, 세율 표현
       E.VALID_START_DATE, E.VALID_END_DATE, A.SOURCE_AS_OF,                    -- 유효 시작일, 유효 종료일, 원천 기준일
       CASE WHEN E.VALID_START_DATE IS NULL THEN 'START_UNKNOWN' ELSE 'CONFIRMED' END
           AS VALIDITY_STATUS,                                                  -- 유효 상태 (시작일 불명 또는 확인)
       E.BASIS_RAW, E.NOTE_TEXT, S.SOURCE_KEY,                                  -- 근거 원문, 비고, 출처 키
       E.SOURCE_ARTIFACT_ID, A.FILE_NM AS FILE_NAME, E.SHEET_NO,                -- 원천 파일 ID, 파일명, 시트 번호
       E.ROW_NO, C.COMPONENT_NO, C.COMPONENT_KIND,                              -- 행 번호, 구성 요소 번호, 구성 요소 종류
       C.RATE_PERCENT, C.UNIT_AMT AS UNIT_AMOUNT,                               -- 세율(%), 단위 금액
       C.CURRENCY_CD AS CURRENCY_CODE, C.QTY_UNIT AS QUANTITY_UNIT,             -- 통화 코드, 수량 단위
       C.CONDITION_TEXT                                                         -- 구성 요소 조건 문구
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E                            -- 관세율 한 줄
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T                               -- 관세 영역 (수입국)
       ON T.TERRITORY_KIND_CD = E.IMPORT_CUSTOMS_TERRITORY_KIND_CD              -- 수입 관세 영역 종류
      AND T.TERRITORY_ID = E.IMPORT_CUSTOMS_TERRITORY_ID                        -- 수입 관세 영역 ID
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                         -- 원천 파일
       ON A.SOURCE_ARTIFACT_ID = E.SOURCE_ARTIFACT_ID                           -- 세율의 원천 파일
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
       ON S.DATA_SOURCE_ID = A.DATA_SOURCE_ID                                   -- 원천 파일의 출처
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H                                -- HS 코드와 품명
       ON H.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND H.TERRITORY_ID = E.TERRITORY_ID                                       -- 같은 관세 영역
      AND H.HS_EDITION_ID = E.HS_EDITION_ID                                     -- 같은 HS 판본
      AND H.HS_CD = E.HS_CD                                                     -- 같은 HS 코드
      AND EXISTS (                                                              -- 품명은 세율과 별개의 HS_CODE 정책을 따른다
              SELECT 1
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V                 -- 코드·품명의 원천 파일 위치
              WHERE  V.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD
                AND  V.TERRITORY_ID = H.TERRITORY_ID
                AND  V.HS_EDITION_ID = H.HS_EDITION_ID
                AND  V.HS_CD = H.HS_CD
                AND  V.SOURCE_ARTIFACT_ID IN (                                  -- 허용된 품명 원천 파일만
                         SELECT Z.ID
                         FROM   JSON_TABLE(:NAME_IDS_JSON, '$[*]'
                                           COLUMNS (ID VARCHAR2(20) PATH '$')) Z
                     )
          )
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD K                               -- 공통코드 (세율 구분 이름)
       ON K.CMN_CD_GRP_ID = 'TARIFF_RATE_KIND'                                  -- 세율 구분 코드 그룹
      AND K.CMN_CD = E.RATE_KIND_CD                                             -- 세율 구분 코드
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD UR                              -- 공통코드 (용도 이름)
       ON UR.CMN_CD_GRP_ID = 'KR_USAGE_RATE'                                    -- 한국 용도별 세율 코드 그룹
      AND UR.CMN_CD = E.USAGE_CD                                                -- 용도 부호
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_COMPONENT C                     -- 세율 구성 요소 (종가·종량 등)
       ON C.TARIFF_ENTRY_ID = E.TARIFF_ENTRY_ID                                 -- 같은 세율 행
WHERE  T.TERRITORY_CD IN (                                                      -- 요청한 수입 관세 영역
           SELECT X.CODE
           FROM   JSON_TABLE(:TERRITORIES_JSON, '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  E.HS6_CD IN (                                                            -- 요청한 HS 6자리
           SELECT Y.CODE
           FROM   JSON_TABLE(:HS6_JSON, '$[*]'
                             COLUMNS (CODE VARCHAR2(6) PATH '$')) Y
       )
  AND  E.SOURCE_ARTIFACT_ID IN (                                                -- 정책이 기준일에 허용한 관세율 원천만
           SELECT Z.ID
           FROM   JSON_TABLE(:ARTIFACT_IDS_JSON, '$[*]'
                             COLUMNS (ID VARCHAR2(20) PATH '$')) Z
       )
  AND  (:CONFIRMED_ONLY = 0 OR E.VALID_START_DATE IS NOT NULL)                  -- 과거 기준일이면 시작일 확인된 세율만
  AND  (E.VALID_START_DATE IS NULL OR E.VALID_START_DATE <= :AS_OF_DATE)        -- 시작일 불명이거나 기준일 이전 시작
  AND  (E.VALID_END_DATE IS NULL OR E.VALID_END_DATE = '99991231'               -- 종료일 없음·미확정(99991231)
        OR E.VALID_END_DATE >= :AS_OF_DATE)                                     -- 또는 기준일 이후 종료
  AND  (E.AGREEMENT_LABEL IS NULL OR E.ORIGIN_COUNTRY_CD = 'KOR'                -- 협정 세율은 원산지가 한국이거나
        OR E.ORIGIN_COUNTRY_CD IS NULL)                                         -- 원산지 구분이 없는 행만
ORDER BY E.NATIONAL_CD_RAW, E.AGREEMENT_LABEL NULLS FIRST,                      -- 세번, 협정(없는 행 먼저),
         E.RATE_KIND_CD, E.TARIFF_ENTRY_ID, C.COMPONENT_NO                      -- 세율 구분, 세율 행, 구성 요소 순
```

처리 순서: (1) 세율 행(`E`)을 수입 관세 영역·원천 파일·출처와 `JOIN`한다. (2) 품명·세율 구분 이름·용도 이름·구성 요소를 `LEFT JOIN`한다(없어도 세율 행은 나온다). (3) `WHERE`로 영역·HS6·허용 원천·유효기간·협정 조건을 적용한다. (4) 세번·협정·세율 구분·세율 행·구성 요소 순으로 정렬한다.

| 조건 | 의미 |
|---|---|
| `T.TERRITORY_CD IN :TERRITORIES_JSON`, `E.HS6_CD IN :HS6_JSON` | 요청한 수입 관세 영역(`KOR`) × HS 6자리. HSK 10자리는 6자리로 읽고 Python이 접두로 좁힌다 |
| `E.SOURCE_ARTIFACT_ID IN :ARTIFACT_IDS_JSON` | 이용 정책이 기준일에 허용한 관세율 원천 파일만 |
| `VALID_START_DATE <= :AS_OF_DATE`, `VALID_END_DATE >= :AS_OF_DATE` | 유효기간(양쪽 경계 포함, 종료일 `99991231`은 종료일 미확정). 평가 기준일은 질문의 날짜, 없으면 조회 당일이다 |
| `E.VALID_START_DATE IS NULL` | 시작일을 알 수 없는 세율은 빼지 않고 `START_UNKNOWN`으로 구분해 가져온다. 현재 유효하다고 단정하지 않는다 |
| `:CONFIRMED_ONLY` | 평가 기준일이 오늘보다 과거이면 1이어서 시작일이 확인된 세율만 쓴다 |
| `AGREEMENT_LABEL ... ORIGIN_COUNTRY_CD = 'KOR'` | 협정 세율은 원산지가 한국이거나 원산지 구분이 없는 행만 |

⑦ **복사 실행용 SQL.** [실측 12-19]에 실제로 쓴 바인드 값을 넣은 전체 문장이다(기준일 20261218을 2026-12-19에 조회해 `CONFIRMED_ONLY = 1`. 같은 기준일을 12-18에 실행했다면 0이다).

<!-- query-copy: sql simple_project select_rates rates -->
```sql
-- ============================================================================
-- 조회명 : select_rates (복사 실행용)
-- 값     : :TERRITORIES_JSON = '["KOR"]', :HS6_JSON = '["330499"]', :ARTIFACT_IDS_JSON = '["20261211_000005"]'
--          :NAME_IDS_JSON = '["20261211_000001", "20261211_000002", "20261211_000008", "20261211_000011"]'
--          :AS_OF_DATE = '20261218', :CONFIRMED_ONLY = 1
--          근거: [실측 12-19] 실제 바인드 값 (결과 124행)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT T.TERRITORY_CD AS TERRITORY_CODE, E.HS6_CD AS HS6_CODE,                  -- 관세 영역 코드, HS 6자리
       E.TARIFF_ENTRY_ID, E.NATIONAL_CD_RAW AS NATIONAL_CODE_RAW,               -- 세율 행 ID, 국가 세번 원문
       H.NM_KO AS NAME_KO, H.NM_EN AS NAME_EN,                                  -- 품명(국문), 품명(영문)
       E.RATE_KIND_CD AS RATE_KIND_CODE, K.CMN_CD_NM AS RATE_KIND_NAME,         -- 세율 구분 코드, 세율 구분 이름
       E.AGREEMENT_LABEL, E.ORIGIN_COUNTRY_CD AS ORIGIN_COUNTRY_CODE,           -- 협정 명칭, 원산지 국가
       E.ORIGIN_CONDITION, E.USAGE_CD AS USAGE_CODE,                            -- 원산지 조건, 용도 부호
       UR.CMN_CD_NM AS USAGE_NAME, E.RATE_FORM_CD AS RATE_FORM_CODE,            -- 용도 이름, 세율 형태 코드
       E.COMBINE_RULE_CD AS COMBINE_RULE_CODE, E.RATE_EXPRESSION,               -- 결합 규칙 코드, 세율 표현
       E.VALID_START_DATE, E.VALID_END_DATE, A.SOURCE_AS_OF,                    -- 유효 시작일, 유효 종료일, 원천 기준일
       CASE WHEN E.VALID_START_DATE IS NULL THEN 'START_UNKNOWN' ELSE 'CONFIRMED' END
           AS VALIDITY_STATUS,                                                  -- 유효 상태 (시작일 불명 또는 확인)
       E.BASIS_RAW, E.NOTE_TEXT, S.SOURCE_KEY,                                  -- 근거 원문, 비고, 출처 키
       E.SOURCE_ARTIFACT_ID, A.FILE_NM AS FILE_NAME, E.SHEET_NO,                -- 원천 파일 ID, 파일명, 시트 번호
       E.ROW_NO, C.COMPONENT_NO, C.COMPONENT_KIND,                              -- 행 번호, 구성 요소 번호, 구성 요소 종류
       C.RATE_PERCENT, C.UNIT_AMT AS UNIT_AMOUNT,                               -- 세율(%), 단위 금액
       C.CURRENCY_CD AS CURRENCY_CODE, C.QTY_UNIT AS QUANTITY_UNIT,             -- 통화 코드, 수량 단위
       C.CONDITION_TEXT                                                         -- 구성 요소 조건 문구
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_ENTRY E                            -- 관세율 한 줄
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_TERRITORY T                               -- 관세 영역 (수입국)
       ON T.TERRITORY_KIND_CD = E.IMPORT_CUSTOMS_TERRITORY_KIND_CD              -- 수입 관세 영역 종류
      AND T.TERRITORY_ID = E.IMPORT_CUSTOMS_TERRITORY_ID                        -- 수입 관세 영역 ID
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_SOURCE_ARTIFACT A                         -- 원천 파일
       ON A.SOURCE_ARTIFACT_ID = E.SOURCE_ARTIFACT_ID                           -- 세율의 원천 파일
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_DATA_SOURCE S                             -- 데이터 출처
       ON S.DATA_SOURCE_ID = A.DATA_SOURCE_ID                                   -- 원천 파일의 출처
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD H                                -- HS 코드와 품명
       ON H.TERRITORY_KIND_CD = E.TERRITORY_KIND_CD                             -- 같은 관세 영역 종류
      AND H.TERRITORY_ID = E.TERRITORY_ID                                       -- 같은 관세 영역
      AND H.HS_EDITION_ID = E.HS_EDITION_ID                                     -- 같은 HS 판본
      AND H.HS_CD = E.HS_CD                                                     -- 같은 HS 코드
      AND EXISTS (                                                              -- 품명은 세율과 별개의 HS_CODE 정책을 따른다
              SELECT 1
              FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_HS_CD_EVD V                 -- 코드·품명의 원천 파일 위치
              WHERE  V.TERRITORY_KIND_CD = H.TERRITORY_KIND_CD
                AND  V.TERRITORY_ID = H.TERRITORY_ID
                AND  V.HS_EDITION_ID = H.HS_EDITION_ID
                AND  V.HS_CD = H.HS_CD
                AND  V.SOURCE_ARTIFACT_ID IN (                                  -- 허용된 품명 원천 파일만
                         SELECT Z.ID
                         FROM   JSON_TABLE('["20261211_000001", "20261211_000002", "20261211_000008", "20261211_000011"]', '$[*]'
                                           COLUMNS (ID VARCHAR2(20) PATH '$')) Z
                     )
          )
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD K                               -- 공통코드 (세율 구분 이름)
       ON K.CMN_CD_GRP_ID = 'TARIFF_RATE_KIND'                                  -- 세율 구분 코드 그룹
      AND K.CMN_CD = E.RATE_KIND_CD                                             -- 세율 구분 코드
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_CMN_CD UR                              -- 공통코드 (용도 이름)
       ON UR.CMN_CD_GRP_ID = 'KR_USAGE_RATE'                                    -- 한국 용도별 세율 코드 그룹
      AND UR.CMN_CD = E.USAGE_CD                                                -- 용도 부호
LEFT JOIN TRADE_COMPLIANCE_ASSISTANT.TCA_TARIFF_COMPONENT C                     -- 세율 구성 요소 (종가·종량 등)
       ON C.TARIFF_ENTRY_ID = E.TARIFF_ENTRY_ID                                 -- 같은 세율 행
WHERE  T.TERRITORY_CD IN (                                                      -- 요청한 수입 관세 영역
           SELECT X.CODE
           FROM   JSON_TABLE('["KOR"]', '$[*]'
                             COLUMNS (CODE VARCHAR2(10) PATH '$')) X
       )
  AND  E.HS6_CD IN (                                                            -- 요청한 HS 6자리
           SELECT Y.CODE
           FROM   JSON_TABLE('["330499"]', '$[*]'
                             COLUMNS (CODE VARCHAR2(6) PATH '$')) Y
       )
  AND  E.SOURCE_ARTIFACT_ID IN (                                                -- 정책이 기준일에 허용한 관세율 원천만
           SELECT Z.ID
           FROM   JSON_TABLE('["20261211_000005"]', '$[*]'
                             COLUMNS (ID VARCHAR2(20) PATH '$')) Z
       )
  AND  (1 = 0 OR E.VALID_START_DATE IS NOT NULL)                                -- 과거 기준일이면 시작일 확인된 세율만
  AND  (E.VALID_START_DATE IS NULL OR E.VALID_START_DATE <= '20261218')         -- 시작일 불명이거나 기준일 이전 시작
  AND  (E.VALID_END_DATE IS NULL OR E.VALID_END_DATE = '99991231'               -- 종료일 없음·미확정(99991231)
        OR E.VALID_END_DATE >= '20261218')                                      -- 또는 기준일 이후 종료
  AND  (E.AGREEMENT_LABEL IS NULL OR E.ORIGIN_COUNTRY_CD = 'KOR'                -- 협정 세율은 원산지가 한국이거나
        OR E.ORIGIN_COUNTRY_CD IS NULL)                                         -- 원산지 구분이 없는 행만
ORDER BY E.NATIONAL_CD_RAW, E.AGREEMENT_LABEL NULLS FIRST,                      -- 세번, 협정(없는 행 먼저),
         E.RATE_KIND_CD, E.TARIFF_ENTRY_ID, C.COMPONENT_NO                      -- 세율 구분, 세율 행, 구성 요소 순
```

아래는 기존 문서 5.1절에 있던 **발췌 예시**(`WHERE` 절만 값으로 바꾼 것)를 그대로 보존한 것이다.

<!-- query-example: sql simple_project select_rates_excerpt -->
```sql
-- ============================================================================
-- 조회명 : select_rates (발췌: WHERE 절에 바인드를 값으로 대입한 예시)
-- 목적   : 한국 수입, HS6 330499, 기준일 20261218의 세율 행을 거르는 조건을 보인다
-- 입력   : 관세 영역 ["KOR"], HS6 ["330499"], 원천 ["20261211_000005"], 기준일 20261218, CONFIRMED_ONLY = 1
-- 반환   : (발췌이므로 SELECT·FROM·JOIN은 3.7절 참조)
-- 구분   : 예시 [미실행 기록 아님] — 실행 결과는 아래 [실측 12-19]
-- ============================================================================
WHERE T.TERRITORY_CD IN (                                                       -- 수입 관세 영역: 한국
          SELECT X.CODE
          FROM   JSON_TABLE('["KOR"]', '$[*]'
                            COLUMNS (CODE VARCHAR2(10) PATH '$')) X
      )
  AND E.HS6_CD IN (                                                             -- HS 6자리: 330499
          SELECT Y.CODE
          FROM   JSON_TABLE('["330499"]', '$[*]'
                            COLUMNS (CODE VARCHAR2(6) PATH '$')) Y
      )
  AND E.SOURCE_ARTIFACT_ID IN (                                                 -- 허용된 한국 관세율 원천 파일
          SELECT Z.ID
          FROM   JSON_TABLE('["20261211_000005"]', '$[*]'
                            COLUMNS (ID VARCHAR2(20) PATH '$')) Z
      )
  AND (1 = 0 OR E.VALID_START_DATE IS NOT NULL)                                 -- CONFIRMED_ONLY = 1 (기준일 20261218 < 조회일 20261219)
  AND (E.VALID_START_DATE IS NULL OR E.VALID_START_DATE <= '20261218')          -- 시작일 불명이거나 기준일 이전 시작
  AND (E.VALID_END_DATE IS NULL OR E.VALID_END_DATE = '99991231'                -- 종료일 없음·미확정
       OR E.VALID_END_DATE >= '20261218')                                       -- 또는 기준일 이후 종료
  AND (E.AGREEMENT_LABEL IS NULL OR E.ORIGIN_COUNTRY_CD = 'KOR'                 -- 협정 세율은 원산지가 한국이거나
       OR E.ORIGIN_COUNTRY_CD IS NULL)                                          -- 원산지 구분이 없는 행만
```

⑧ **조회 결과와 반환 컬럼.** 세율 행 × 구성 요소 단위의 행.

| 컬럼 | 설명 |
|---|---|
| `TERRITORY_CODE`, `HS6_CODE` | 관세 영역 코드, HS 6자리 |
| `TARIFF_ENTRY_ID` | 세율 행 ID |
| `NATIONAL_CODE_RAW` | 국가 세번 원문(예: `3304991000`) |
| `NAME_KO`, `NAME_EN` | 품명(품명 원천이 허용될 때만) |
| `RATE_KIND_CODE`, `RATE_KIND_NAME` | 세율 구분 부호와 공식 명칭(예: `A` 기본세율, `C` WTO협정세율) |
| `AGREEMENT_LABEL` | 협정 명칭 |
| `ORIGIN_COUNTRY_CODE`, `ORIGIN_CONDITION` | 원산지 국가, 원산지 조건 |
| `USAGE_CODE`, `USAGE_NAME` | 용도 부호와 이름 |
| `RATE_FORM_CODE`, `COMBINE_RULE_CODE` | 세율 형태, 구성 요소 결합 규칙(`SUM`, `HIGHER_OF`, `LOWER_OF` 등) |
| `RATE_EXPRESSION` | 세율 표현 원문 |
| `VALID_START_DATE`, `VALID_END_DATE` | 세율 유효 시작일·종료일 |
| `SOURCE_AS_OF` | 원천 자료 기준일(법적 시행일이 아님) |
| `VALIDITY_STATUS` | `CONFIRMED` 또는 `START_UNKNOWN` |
| `BASIS_RAW`, `NOTE_TEXT` | 근거 원문, 비고 |
| `SOURCE_KEY`, `SOURCE_ARTIFACT_ID`, `FILE_NAME`, `SHEET_NO`, `ROW_NO` | 출처 키, 원천 파일 ID·파일명·시트·행 번호 |
| `COMPONENT_NO`, `COMPONENT_KIND` | 구성 요소 번호·종류(`AD_VALOREM` 종가 등) |
| `RATE_PERCENT`, `UNIT_AMOUNT`, `CURRENCY_CODE`, `QUANTITY_UNIT` | 종가 세율(%), 종량 단위 금액·통화·수량 단위 |
| `CONDITION_TEXT` | 구성 요소 조건 문구 |

실제 결과: [로그 12-17](통합 전, 같은 문장) 21:53 별도 실행에서 **193행과 124행**(바인드 `["KOR"]`, `["940180", "854231"]`, `["20261211_000005"]`, `'20261217'`, `0`). [실측 12-19] HS 330499, 한국, 기준일 20261218: **124행**(세번 3304991000 29행, 3304992000 31행, 3304993000 32행, 3304999000 32행), 약 1.3초(5.3절).

⑨ **다음 단계에 전달되는 데이터.** `rates_for`가 행을 `TARIFF_ENTRY_ID`별로 묶어 구성 요소를 `components`에 모으고 `{(영역, HS6): [세율 행]}`을 돌려준다(한국 행의 원천 기준일이 비면 정책에서 보충). `tariffs()`가 `tariff_document()`로 같은 세번끼리 묶어 `TARIFF:KOR:<HS6>` 근거 문서를 만들고(4.5절), `answer_agent`가 표로 보여 준다. R-2에서는 `is_official_name`이 품명 일치 여부만 판단한다. 답변 본문에는 세율 숫자를 쓰지 않고 `verification_agent`가 세율·번호 인용을 검사한다.

### 3.12 실행 경로에 없는 비교용 문장

SQL 파일에는 분리 방식 문장 두 개가 남아 있으나 **질문 처리 경로에서 실행되지 않는다** [소스].

| 문장 | 남아 있는 이유 | 호출하는 코드 |
|---|---|---|
| `select_chunks_by_vector` | 통합 전후 동등성 비교용. 종류별 코사인 거리 상위 N개 | `TradeSearchService.search()` → `search_chunks_by_vector` (질문 처리 경로의 `find_evidence`는 `search_fused`만 호출) |
| `select_decision_items` | 통합 전 번호 항목 조회 | 저장소의 조회 메서드가 이 문장을 호출하지 않는다(`decision_document_map`은 `ITEMS_JSON`을 쓴다) |

두 문장의 전체 SQL·바인드·반환 컬럼은 같은 문장을 실제로 실행하는 기본형 [simple 상세설계 3.8절](simple_데이터_조회_상세설계.md#38-select_chunks_by_vector-코사인-벡터-검색)·[3.11절](simple_데이터_조회_상세설계.md#311-select_decision_items-결정-품목hs-번호)에 있다.

## 4. Python 처리와 데이터 전달

### 4.1 이용 정책 필터와 실제 바인드 값

모든 검색·조회 SQL은 `DataUsagePolicy`가 허용한 **원천 파일 ID 목록**을 JSON 배열 문자열로 받아 `JSON_TABLE`로 펼쳐 `SOURCE_ARTIFACT_ID IN (...)`으로 거른다. 기준 정보(`select_territories`, `select_sources`, `select_tariff_artifacts`)는 업무 데이터 값을 내지 않아 거르지 않는다.

| 바인드 | 문장 | 값 |
|---|---|---|
| `QUERY_VECTOR` | `select_fused_chunks` | 검색어 임베딩 1,536개 실수. [로그 12-17](통합 전 `select_chunks_by_vector`)의 앞부분 예 `[0.00725555419921875, -0.00846099853515625, -0.05401611328125, ...]` |
| `CASE_ARTIFACT_IDS_JSON`, `RULE_ARTIFACT_IDS_JSON` | 〃 | 결정 사례 `["20261211_000017"]`, 해석 규정 `["20261211_000018"]` ([로그 12-17]의 종류별 `ARTIFACT_IDS_JSON` 값) |
| `CASE_KEYWORD_JSON`, `RULE_KEYWORD_JSON` | 〃 | Python BM25 순위(청크 ID 목록). 질문별 값은 기록하지 않았다(**미확인**) |
| `SEARCH_COUNT`, `RRF_C`, `FUSED_COUNT` | 〃 | `20`, `60`, `12`(넓힌 재검색 `24`) [소스] |
| `IDS_JSON` | `select_decisions` | [로그 12-17](통합 전) `["20261211_000376", "20261211_000024", "20261211_000178", "20261211_000187", "20261211_000409"]` |
| `ARTIFACT_IDS_JSON` | `select_decisions`, `select_decision_ids_by_entry` | `["20261211_000017"]` |
| `TERRITORIES_JSON` | `select_tariff_artifacts` | [로그 12-17] `["VNM"]` |
| `TERRITORIES_JSON`, `HS6_JSON`, `ARTIFACT_IDS_JSON` | `select_rates` | [로그 12-17] `["KOR"]`, `["940180", "854231"]`, `["20261211_000005"]`(한국 관세율 원천 파일) |
| `AS_OF_DATE`, `CONFIRMED_ONLY` | 〃 | `'20261217'`, `0` |
| `NAME_IDS_JSON` | 〃 | HS 품명 원천 ID 목록. [실측 12-19] `["20261211_000001","20261211_000002","20261211_000008","20261211_000011"]` |

`select_rates`의 [로그 12-17] 값은 같은 날 21:53의 별도 실행이며 질문 머리글이 로그에 없다. 반환 행은 193행과 124행이었다.

### 4.2 키워드 BM25 [소스]

| 항목 | 내용 |
|---|---|
| 실행 위치 | **Python 메모리**(`Corpus`, [소스](../../simple_project/service/trade_search_service.py)). Oracle은 색인 입력만 주고, Python이 만든 순위를 통합 SQL이 받는다 |
| 대상 1: 청크 | `select_chunks`가 읽은 청크 887행. 문서 한 건은 `unit_locator`(예: 연번·통칙 위치) + `chunk_body`를 이어 붙인 문자열이다. 결정 사례와 해석 규정을 `document_kind`로 나눠 검색한다 |
| 대상 2: 품명 | `select_hs_headings`가 읽은 HS6 5,613행. 한 건은 `heading_name_ko`(상위 호 품명) + `name_ko` + `name_en`이다 |
| 형태소 | Kiwi. 명사(`N*`)·동사(`V*`)와 외래어·숫자·한자·어근(`SL`,`SN`,`SH`,`XR`) 토큰의 표면형만 남기고, 질문에서는 일반어 불용어(관세, 세율, 수입, 품목, 번호 등)를 뺀다 |
| 점수 | `rank_bm25`의 `BM25Okapi`. 매개변수를 지정하지 않아 라이브러리 기본값(k1 1.5, b 0.75, epsilon 0.25)이다. 점수가 0 이하이면 결과에서 뺀다 |
| 결과 | 청크: 문서 종류별 상위 `SEARCH_TOP_K = 20`의 청크 ID 목록 → `select_fused_chunks`의 JSON 바인드. 품명: 구성품당 상위 `HS_NAME_TOP_K = 8`의 HS6 |

원리 요약: 질문 단어가 청크에 **자주 나오면서 전체 청크에서는 드문 단어**일수록 점수가 높다. 연번 번호나 "립스틱" 같은 정확한 단어를 놓치지 않는다. 뜻이 같아도 단어가 다르면 찾지 못한다(그래서 벡터 검색을 함께 쓴다).

### 4.3 RRF 결합 [소스·통합]

`simple_project`에서 RRF는 **두 곳**에서 계산한다.

| 위치 | 계산 | 대상 |
|---|---|---|
| **Oracle SQL** `select_fused_chunks`의 `RRF_RANKING` | 한 검색어의 벡터 순위와 BM25 순위를 `1/(RRF_C + 순위)`로 더한다(`RRF_C = 60`, `BINARY_DOUBLE`) | 검색어마다, 종류별 |
| **Python** `merge_hits` | 검색어가 둘 이상일 때 검색어별 최종 순위 목록을 다시 RRF로 합쳐 상위 `FUSED_TOP_K`(넓힌 재검색 24)를 고른다 | 결정 사례(비교 대상 전용 검색어 제외), 해석 규정(모든 검색어) |

- 비교 대상 전용 검색어는 짧아 벡터 순위가 흔들리므로 합친 순위에 섞지 않고, `matching_hits`가 원문에 대상 품명이 있는 결정만 따로 고른다(3.10절).
- 결정 사례는 최대 `MAX_CASES = 5`(넓힌 재검색 8) + 비교 대상 수, 해석 규정은 `MAX_RULES = 3`(규정 우선 질문이나 넓힌 재검색은 5)까지 근거로 쓴다. 해석 규정은 질문·결정 원문이 인용한 통칙·주를 코퍼스에서 먼저 찾고(`find_rule`, DB 조회 없음) 검색 결과를 뒤에 붙인다.

**[계산] RRF 산술 예.** [기록 12-11]의 블루투스 이어폰 질문에서 청크별 (벡터 순위, 키워드 순위)는 연번 592 (1, 1), 연번 480 (2, 14), 연번 406 (3, 4), 연번 405 (4, 11)이었다. `select_fused_chunks`의 `RRF_RANKING`은 같은 식으로 계산한다.

| 연번 | 벡터 순위 | 키워드 순위 | RRF 점수 = 1/(60+벡터) + 1/(60+키워드) |
|---:|---:|---:|---:|
| 592 | 1 | 1 | 0.016393 + 0.016393 = **0.032787** |
| 406 | 3 | 4 | 0.015873 + 0.015625 = 0.031498 |
| 405 | 4 | 11 | 0.015625 + 0.014085 = 0.029710 |
| 480 | 2 | 14 | 0.016129 + 0.013514 = 0.029643 |

순수 RRF 순서는 592 → 406 → 405 → 480이다. 당시 기록의 최종 순위(592, 480, 406, 405)와 다른 것은 12-11 실행이 LLM 재순위화를 쓰던 시기라서다. 재순위화는 같은 날 `e312b98`에서 제거되었고 현재 코드는 RRF 순서를 그대로 쓴다.

### 4.4 HS 후보 풀과 관세율 대상

질문에 HS·HSK 번호가 있으면 검색 없이 그 번호로 관세율을 바로 조회한다. 번호가 없으면 아래 후보 풀에서 HS6를 얻는다.

| 경우 | 데이터 | 실행 위치 |
|---|---|---|
| 질문에 적힌 6자리 이상 번호 | 앞 6자리를 `:HS6_JSON`에 바인드. 10자리(HSK)이면 **SQL은 6자리로 읽고**, Python `tariff_document`가 `NATIONAL_CD_RAW`가 입력 번호로 시작하는 세번만 남긴다. 일치하는 세번이 없으면 6자리 전체를 보인다 | SQL + Python |
| 번호가 없고 물품만 있는 질문 | 후보 풀 = ① 근거 결정 사례의 `DECIDED` HS6(`select_decision_items`) + ② 구성품 이름 BM25 상위 8개 품명(`select_hs_headings`의 6자리). 후보에 현행 HS 품명이 있어야 한다 | SQL 결과 + Python BM25 |
| 후보에서 최종 선택 | LLM이 **후보 풀 안에서만** 최대 8개를 고른다. 풀 밖 번호는 버린다(자유 생성 아님). 관세율 조회는 HS6 최대 4개(`MAX_HS_CODES`) | LLM(선택만) |

### 4.5 관세율 근거 문서 구성

세율 수치는 `select_rates`가 가져온 행에서만 나온다. Python `tariff_document`는 같은 세번(`NATIONAL_CD_RAW`)끼리 묶어 `TARIFF:KOR:330499` 형식의 근거 문서를 만들고, 세번 최대 6개(`MAX_TARIFF_LINES`), 세번당 세율 행 최대 14개(`MAX_RATE_ROWS`)를 표시한다. 기본·MFN 세율과 `A`·`C`를 앞에 둔다. 구성 요소(숫자)가 없는 행은 0%로 보지 않고 "숫자 해석 없음"으로 표시하며, 시작일이 없는 세율은 `START_UNKNOWN`으로 구분한다.

### 4.6 통합 조회의 단계와 데이터 전달 [소스·통합]

```mermaid
flowchart LR
    PY["Python Kiwi+BM25<br/>사례·규정 순위(청크 ID 목록) 계산"]:::search
    IN["입력 바인드<br/>질문 임베딩 · 허용 원천 파일 ID<br/>BM25 순위 · 개수 상수"]:::ext
    KW["KEYWORD_SEARCH<br/>키워드 순위 부여<br/>청크 ID + 키워드 순위"]:::search
    VS["VECTOR_SEARCH<br/>벡터 검색<br/>청크 ID + 벡터 순위"]:::search
    RR["RRF_RANKING<br/>검색 순위 결합<br/>청크 ID + RRF 점수"]:::search
    TC["TOP_CANDIDATES<br/>상위 후보 선정<br/>종류별 상위 12건 + 최종 순위"]:::search
    OUT["결과 행<br/>종류 · 청크 ID · 순위 · 점수"]:::agent
    DC["select_decisions<br/>결정 원문 + 번호 항목 1회"]:::search
    DB[("Oracle / Neo4j<br/>TCA_ 데이터")]:::db
    PY -->|"청크 ID 순서 = 순위"| IN
    IN --> KW
    IN --> VS
    KW -->|"순위 목록"| RR
    VS -->|"순위 목록 (최대 20)"| RR
    RR -->|"점수순 청크 목록"| TC
    TC --> OUT
    OUT -->|"결정 ID"| DC
    VS --- DB
    DC --- DB
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef agent fill:#cfe3f8,stroke:#4a90d9,color:#0e2a47
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```

- 순위·점수가 **결과 열에 남으므로** 중간 검색 결과를 추적할 수 있다([프로젝트 개발 가이드 6.2절](../01_프로젝트/프로젝트_개발_가이드.md)). 한쪽 검색에만 있는 청크도 그쪽 점수로 결과에 들어오며, 없는 순위는 `NULL`이다.
- 설계 단계에서 근거 상세 조회·관계 확장(`EVIDENCE`)도 같은 문장에 넣는 안이 있었으나, 구현에서는 결정 원문·번호 항목만 별도 `select_decisions` 한 문장으로 두었다.
- BM25(Python `rank_bm25`)는 DB의 Oracle Text 점수와 같은 값이 아니다. 키워드를 DB로 옮기지 않았으므로 기존 BM25 순위가 그대로 쓰인다.
- 설계 단계의 예시와 분석은 [통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md), 구현 결과와 수치는 [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)에 있다.

## 5. 실제 실행 기록과 성능

### 5.1 [기록 12-11] 검색 순위

"유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면…" 질문의 검색 순위다(당시 스키마, 벡터 유사도는 `1 − 코사인 거리`).

| 구분 | 연번 | 벡터 유사도 | 벡터 순위 | 키워드 순위 |
|---|---:|---:|---:|---:|
| 결정 사례 | 376 | 0.373 | 5 | 1 |
| 결정 사례 | 24 | 0.404 | 1 | - |
| 결정 사례 | 187 | 0.398 | 2 | - |
| 결정 사례 | 492 | - | - | 3 |
| 해석 규정 | 제63류 주 | 0.283 | 18 | 12 |
| 해석 규정 | 해석에 관한 통칙 제3호 | - | - | 2 |

- 연번 376 결정은 세트 전체를 8715.00으로 분류한 사례였다. 벡터 5위·키워드 1위처럼 **한쪽에서 낮아도 다른 쪽이 높으면** RRF로 상위에 오른다. 연번 492와 통칙 제3호는 키워드에서만 올라왔다.
- 같은 질문의 2026-12-17 실행([로그 12-17], 통합 전, 2.5절)에서는 결정 ID가 `376, 24, 178, 187, 409`로 달랐다. 검색어를 LLM이 만들기 때문에 실행마다 근거 후보가 조금씩 바뀐다.

### 5.2 [실측 12-19] Oracle 조회 시간과 DB 규모

2026-12-19에 읽기 전용(`SET TRANSACTION READ ONLY` 세션의 `SELECT`)으로 실행했다. 유료 API는 호출하지 않았고 질문 벡터는 DB에 저장된 청크 임베딩을 썼다. 시간은 클라이언트에서 잰 왕복 시간이며 한 번 실행한 값이다(반복 측정 아님). 이 값은 통합 최적화 전 기준값이다. 통합 후 질문 단위 수치는 표 아래에 있다.

| 조회 | Oracle |
|---|---|
| DB 버전 | Oracle AI Database 26ai Enterprise 23.26.4.1.0 |
| 관세율 HS 330499, 한국, 기준일 20261218 (`select_rates`) | 124행, 약 1.3초 (세번별 29/31/32/32) |
| 연번 563과 같은 HS6로 결정된 결정 (참고 SQL, 5.4절) | 5행, 약 0.1초 (577, 578, 579, 564, 418, HS6 700719) |
| 벡터 검색 (저장 청크 `20261211_000001:1`을 질의로, 결정 사례 상위 20) | 약 0.1초, 1위 거리 0.0, 2위 `…:3` 거리 0.2051 |
| 검색용 전체 청크 적재 `select_chunks` (887행) | 약 0.9~1.2초 |
| HS 품명 적재 `select_hs_headings` (5,613행) | 약 2.2~2.7초 |
| 최소 질의 왕복 (단순 `COUNT`·`SELECT`) | 약 0.09초 |

- 시험에 쓴 바인드: `ENTRY = 563`. 시간은 호출 한 번의 값이며 질문 처리 전체 시간이 아니다.
- **DB 규모 [실측 12-19].** `TCA_DOC_SEM_CHUNK` 887, `TCA_CLSF_DCSN` 685(`ACTIVE` 680, `REPLACED` 4, `DELETED` 1), `TCA_CLSF_DCSN_ITEM` 1,586, `TCA_TARIFF_ENTRY` 425,049, `TCA_HS_CD` 60,720. `TCA_TARIFF_ENTRY`·`TCA_HS_CD`는 2026-12-15 현행 스키마 문서의 값(674,545, 168,104)과 다르며 외국 관세율 정리 때문으로 추정할 뿐 확인하지 않았다.
- **[실측 12-19 통합 후]** 44문항 warm 기준 질문당 DB 호출(청크 검색+결정 조회) 중앙값 4 → **2**, 문항 합계 시간 중앙값 764 → **409 ms**(임베딩 API·LLM 제외), 청크·결정·품질 지표 차이 0이다. 비교 질문의 `matching_hits`는 대상당 호출 7.35 → 1, 시간 중앙값 1,110 → 158 ms다([통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)).
- 같은 조건의 Neo4j 값과 비교는 [종합 안내](데이터_조회_상세설계.md#5-읽기-전용-실측-비교-실측-12-19)에 있다.

### 5.3 대표 질문 1: 정형 관세율 (HS 330499, 한국 수입)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "2026년 12월 18일 기준으로 HS 330499 화장품을 한국으로 수입할 때 관세율은 얼마인가요?" (E1-K-T01) |
| 조회 목적 | 한국 수입, HS6 330499에 속한 국가 세번별 세율(기본·WTO·협정)을 **정확 조회**한다. 사례·규정 검색은 필요 없다(실행 Agent: planner, data_agent, answer_agent, verification_agent) |
| 실행 쿼리 | R-1 `select_usage_policy`, R-3 `select_tariff_artifacts`(`["KOR"]`), R-8 `select_tariff_artifacts` → `select_rates`, R-10 `select_usage_policy` [소스 기준 순서]. 질문이 "HS 번호 + 품명" 형식이면 R-2에서 먼저 같은 조회를 하고 R-8은 `_last_rates`를 재사용한다 |
| 조건·바인드 | 관세 영역 `["KOR"]`, HS6 `["330499"]`, 평가 기준일 `20261218`(질문의 날짜), 허용 원천은 정책 판정 결과(한국 관세율 원천 `["20261211_000005"]`) |

**Oracle 쪽 행 [실측 12-19]:** `select_rates`를 3.11절 ⑦의 값으로 실행해 **124행**(세번 3304991000 29행, 3304992000 31행, 3304993000 32행, 3304999000 32행), 약 1.3초였다. 첫 행은 `3304991000` 기본세율(A)·WTO협정세율(C)·한ㆍ아세안 FTA(FAS1)… 순이며 품명은 기초화장용 제품류(Skin care cosmetics)였다. 같은 시각 Neo4j도 124행으로 행 수·세번별 분포가 같았고, 행 값 단위의 대조는 이전 기록(HS6 5,613개 전수, 기준일 2개, 2026-12-18, [평가 3절](../05_평가/평가_검증결과.md#3-oracle과-neo4j-일치-대조-실측))에 의존한다.

**답변 근거로 쓰이는 방식:** 읽은 세율 행이 근거 문서 `TARIFF:KOR:330499`가 되어 답변이 이 ID를 인용하고, 화면은 표를 그대로 보여 준다. 답변 본문에는 세율 숫자를 쓰지 않으며 이를 `verification_agent`가 검사한다.

### 5.4 대표 질문 2: 관계 질문 (연번 563과 같은 번호로 결정된 다른 사례)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "연번 563 스마트폰 앞면 강화유리 결정과 같은 번호로 결정된 다른 결정 사례가 있나요?" (E1-G-02) |
| 조회 목적 | 연번 563이 결정된 HS6와 **같은 HS6로 결정된 다른 사례**를 찾는다(관계 탐색) |
| `simple_project`의 처리 | `select_decision_ids_by_entry`(`ENTRIES_JSON = [563]`)와 `select_decisions`로 **연번 563 자신**은 읽는다. 같은 HS6의 다른 결정은 벡터·BM25 검색에 우연히 올라온 청크일 때만 근거가 되며 보장이 없다. 관계를 따라가는 SQL이 없다 |

**자기 조인 SQL [실측 12-19]:** 아래 참고 SQL을 읽기 전용으로 1회 실행(바인드 `ENTRY=563`)한 결과 **5행**(연번 577, 578, 579 — 2024-05-29, 564 — 2024-04-11, 418 — 2020-12-30, 모두 HS6 700719)이었고 약 0.1초였다. Neo4j `same_hs6`의 결과(같은 5건, 같은 순서)와 **일치**한다. 즉 이 관계는 SQL JOIN으로도 풀리지만, 현재 구현에는 이 SQL이 없다.

**참고 SQL (현재 구현 아님, [실측 12-19]로 실행·검증).** `TCA_CLSF_DCSN_ITEM`의 인덱스(`HS6_CD, CD_ROLE_CD, CLSF_DCSN_ID`)를 쓴다.

- 조회 목적: 연번 563이 결정된 HS6와 같은 HS6로 결정된 다른 결정을 JOIN 한 번으로 찾는다.
- 사용 테이블: `TCA_CLSF_DCSN_ITEM`(결정 품목, 자기 조인 `A`·`B`), `TCA_CLSF_DCSN`(결정, 시작 결정 `C`와 도착 결정 `D`).
- 입력 바인드: `:ENTRY`(시작 고시 연번, 실측에서 563).

<!-- query-example: sql simple_project ref_same_hs6 -->
```sql
-- ============================================================================
-- 조회명 : (참고) 같은 HS6로 결정된 다른 결정 — 자기 조인 한 번
-- 목적   : 시작 연번의 DECIDED HS6와 같은 HS6로 결정된 다른 결정을 찾는다
-- 입력   : :ENTRY (시작 고시 연번)
-- 반환   : 도착 결정 ID, 고시 연번, 공표일
-- 구분   : 참고 SQL — 현재 구현에 없음 (읽기 전용으로 1회 실행·검증, 소스에 없음)
-- ============================================================================
SELECT B.CLSF_DCSN_ID, D.NOTICE_ENTRY_NO, D.PUBLISHED_ON                        -- 도착 결정 ID, 고시 연번, 공표일
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM A                          -- 결정 품목 (시작 결정의 품목)
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM B                          -- 결정 품목 (다른 결정의 품목)
       ON B.HS6_CD = A.HS6_CD                                                   -- 같은 HS 6자리
      AND B.CD_ROLE_CD = 'DECIDED'                                              -- 결정된 번호만
      AND B.CLSF_DCSN_ID <> A.CLSF_DCSN_ID                                      -- 시작 결정 자신은 제외
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 품목분류 결정 사례 (도착 결정)
       ON D.CLSF_DCSN_ID = B.CLSF_DCSN_ID                                       -- 도착 품목의 결정
WHERE  A.CLSF_DCSN_ID IN (                                                      -- 시작 연번의 결정
           SELECT C.CLSF_DCSN_ID
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN C                    -- 품목분류 결정 사례 (시작 결정)
           WHERE  C.NOTICE_ENTRY_NO = :ENTRY
       )
  AND  A.CD_ROLE_CD = 'DECIDED'                                                 -- 시작 결정도 결정된 번호만
ORDER BY D.PUBLISHED_ON DESC, D.NOTICE_ENTRY_NO                                 -- 최신 공표일, 연번 순
```

복사 실행용(실측과 같은 값):

<!-- query-copy: sql simple_project ref_same_hs6 ref_same_hs6 -->
```sql
-- ============================================================================
-- 조회명 : ref_same_hs6 (복사 실행용)
-- 값     : :ENTRY = 563
--          근거: [실측 12-19] 실제 바인드 값 (결과 5행)
-- 구분   : 실행 예시 — 이 문서 작업에서는 DB 에 접속하지 않아 실행하지 않았다. 값의 근거는 위 표시
-- ============================================================================
SELECT B.CLSF_DCSN_ID, D.NOTICE_ENTRY_NO, D.PUBLISHED_ON                        -- 도착 결정 ID, 고시 연번, 공표일
FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM A                          -- 결정 품목 (시작 결정의 품목)
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN_ITEM B                          -- 결정 품목 (다른 결정의 품목)
       ON B.HS6_CD = A.HS6_CD                                                   -- 같은 HS 6자리
      AND B.CD_ROLE_CD = 'DECIDED'                                              -- 결정된 번호만
      AND B.CLSF_DCSN_ID <> A.CLSF_DCSN_ID                                      -- 시작 결정 자신은 제외
JOIN   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN D                               -- 품목분류 결정 사례 (도착 결정)
       ON D.CLSF_DCSN_ID = B.CLSF_DCSN_ID                                       -- 도착 품목의 결정
WHERE  A.CLSF_DCSN_ID IN (                                                      -- 시작 연번의 결정
           SELECT C.CLSF_DCSN_ID
           FROM   TRADE_COMPLIANCE_ASSISTANT.TCA_CLSF_DCSN C                    -- 품목분류 결정 사례 (시작 결정)
           WHERE  C.NOTICE_ENTRY_NO = 563
       )
  AND  A.CD_ROLE_CD = 'DECIDED'                                                 -- 시작 결정도 결정된 번호만
ORDER BY D.PUBLISHED_ON DESC, D.NOTICE_ENTRY_NO                                 -- 최신 공표일, 연번 순
```

- 처리 순서: (1) 연번으로 시작 결정의 `DECIDED` 품목을 찾는다. (2) 같은 `HS6_CD`를 가진 다른 결정의 `DECIDED` 품목을 이어 붙인다. (3) 도착 결정의 연번·공표일을 읽어 최신순으로 정렬한다.
- 반환: 도착 결정 한 건당 한 행(결정 ID, 연번, 공표일). 현재 어떤 Agent도 쓰지 않는다.

### 5.5 대표 질문 3: 사례 검색과 분류 (마이크 달린 블루투스 이어폰)

| 항목 | 내용 |
|---|---|
| 사용자 질문 | "마이크 달린 블루투스 이어폰을 미국과 인도에 수출할 때 관세율을 비교해 주세요." [기록 12-11] |
| 조회 목적 | 같은 물품의 **분류 근거 사례**(결정 사례·해석 규정)를 검색한다 |
| 실행 쿼리 | 당시(12-11)는 분리 조회였다. 현재 `simple_project`는 3.8 `select_fused_chunks`(결정 사례·해석 규정, `SEARCH_COUNT = 20`, `FUSED_COUNT = 12`)와 3.9·3.10 결정 조회를 쓴다. BM25는 Python |
| 조회 대상 | `TCA_DOC_SEM_CHUNK`(+ `TCA_DOC`, `TCA_DOC_LOC`, `TCA_CLSF_DCSN_EVD`, `TCA_CLSF_DCSN`, `TCA_CLSF_DCSN_ITEM`) |

| 항목 | 결과 [기록 12-11] |
|---|---|
| 상위 결정 사례 | 연번 592(벡터 1·키워드 1), 480(2·14), 406(3·4), 405(4·11) |
| 해석 규정 | 제85류 주 두 청크 |
| 최종 분류 후보 | 8518.30 (헤드폰·이어폰) |
| 관세율 근거 | 미국·인도 SQL 조회 표(당시 국가 설정 기준. 현재는 한국 수입만 지원) |

**답변 근거로 쓰이는 방식:** 결정 사례의 `DECIDED` HS6(연번 592의 8518.30 계열)와 품명 BM25 결과가 HS 후보 풀이 되고, LLM이 풀 안에서만 고른다. 근거 ID(`CASE:592` 등)를 답변이 인용하며 인용 ID가 근거에 있는지는 `verification_agent`가 검사한다. 분류는 후보이며 확정 분류가 아니라는 안내가 함께 나온다.

## 6. 현재 구현의 한계

- **결정 사이의 관계를 따라가는 SQL이 없다.** "같은 번호로 결정된 다른 사례", "같은 종전공문을 인용한 결정" 같은 질문은 검색 순위에 우연히 들어온 사례로만 답한다(5.4절). 자기 조인 SQL은 가능하나(5.4절 실측) **구현하지 않았다.**
- 키워드 검색의 DB 이관(Oracle Text)은 시험했으나 품질이 기준에 못 미쳐(청크 상위 20 적중 24/37 대 Kiwi+BM25 34/37) **Kiwi+BM25(Python) 유지**로 결정했다([전문 검색 시험 결과](../05_평가/검색_성능_비교/전문검색_시험_결과.md)). HS 품명 BM25도 Python에 둔다.
- `matching_hits` 일괄 조회는 후보를 항상 한꺼번에 읽어 읽은 행이 늘 수 있다(3.10절).
- 한국 외 관세율은 지원하지 않는다. BM25는 형태소 분석 결과에 의존한다.
- 질문 하나에 `select_usage_policy`를 2회 읽는다(2.2절).
- 같은 쿼리를 다시 바꿀 때의 문서 갱신 절차는 [종합 안내 4절](데이터_조회_상세설계.md#4-실전형-두-패키지의-갱신-절차)에 있다.

## 7. 검증과 미확인

### 7.1 이 문서의 검증 (2026-12-20)

DB 접속과 API 호출 없이 문서와 소스만으로 확인했다.

| 확인 | 방법 | 결과 |
|---|---|---|
| 원본 SQL과 소스의 일치 | 3절의 원본 SQL 중 서식을 정리한 9개를 [`simple_project/repository/trade_repository.sql`](../../simple_project/repository/trade_repository.sql)의 같은 이름 문장과 **토큰 단위로 대조**(주석 제거, 공백·개행 무시) | 9개 일치, 불일치 0 |
| 통합 SQL 원문 | `select_fused_chunks`, `select_decisions`를 소스의 해당 문장(`-- name:` 줄부터 다음 문장 앞까지)과 **문자열 그대로** 비교(주석·공백·줄바꿈 포함) | 2개 일치 |
| 복사 실행용 SQL | 원본 SQL의 바인드 자리만 값으로 바꾼 것인지 다시 대조(값을 바인드로 되돌려 토큰 비교) | 일치 |
| 실행 순서 | Controller·Workflow·Supervisor·Planner·Search Service·Repository 소스를 읽어 2.2절 표를 작성 | 통합 후 질문 단위 호출 기록은 없음(**미확인**). 통합 전 순서는 [로그 12-17] |
| 링크·앵커, Mermaid | 링크 대상 파일·`#앵커` 존재, Mermaid 문법 | 결과는 [종합 안내 6절](데이터_조회_상세설계.md#6-문서-분리와-검증) |

### 7.2 근거 구분과 미확인

| 항목 | 상태 |
|---|---|
| SQL 문장과 바인드 이름 | 소스에서 확인했다 |
| 통합 전 바인드 값, 호출 순서, 반환 행 수 | [로그 12-17]에서 확인했다. 행 내용은 로그에 없다 |
| 통합 후 동등성·호출 수·시간 | [실측 12-19 통합 후] 44문항 전후 비교([전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md)) |
| 통합 후 질문 하나의 실제 호출 순서 | 소스 분석 결과이며 호출 로그로 확인하지 않았다(**미확인**) |
| Oracle 벡터 SQL 실행 계획 | 확인하지 않음. 이 계정은 `V$SESSION` 조회 권한이 없어 `DBMS_XPLAN.DISPLAY_CURSOR`가 거부되었다([통합 쿼리 최적화 사전 분석](통합_쿼리_최적화_사전분석.md) 참고) |
| 같은 질문·같은 날의 Oracle·Neo4j 질문 전체 비교(LLM 호출 포함) | **미실시** |

### 7.3 통합 쿼리 원문 대조 기록 [2026-12-19]

통합 구현 직후 기존 통합 문서에서 같은 확인을 했다. 기존 문서 6.2.2~6.2.5의 코드 블록 4개(두 패키지의 `select_fused_chunks`, `select_decisions`)를 소스와 문자열 그대로·토큰 단위로 비교해 **4개 모두 일치**했고, 링크 179개 중 깨진 링크 0개, Mermaid 블록 16개 모두 통과(`mermaid.parse`)였다. `matching_hits`는 새 쿼리 문장이 없어(`select_decisions` 재사용) 대조 대상이 아니다.

## 8. 관련 문서

[종합 안내](데이터_조회_상세설계.md) · [simple 상세설계](simple_데이터_조회_상세설계.md) · [simple_graph 상세설계](simple_graph_데이터_조회_상세설계.md) · [simple_project_graph 상세설계](simple_project_graph_데이터_조회_상세설계.md) · [README](../README.md) · [프로젝트 개발 가이드](../01_프로젝트/프로젝트_개발_가이드.md) · [Oracle RAG 설계](Oracle_RAG_설계.md) · [시스템 아키텍처](시스템_아키텍처.md) · [Multi-Agent 설계](Multi-Agent_설계.md) · [Guardrails·Verification 설계](Guardrails_Verification_설계.md) · [Oracle 테이블 정의서](../03_데이터베이스/Oracle_테이블_정의서.md) · [통합 쿼리 최적화 사전분석](통합_쿼리_최적화_사전분석.md) · [통합 쿼리 전후 비교](../05_평가/검색_성능_비교/통합쿼리_전후_비교.md) · [평가 검증결과](../05_평가/평가_검증결과.md)
