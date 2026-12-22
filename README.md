# mle-02-p3-team2
중소 수출입 기업이 상품별 관세율, FTA 적용 조건 및 품목분류 사례를 자연어로 검색하고, 관련 규정과 판단 근거를 확인할 수 있는 GraphRAG 기반 무역 업무 지원 AI 서비스.

## 무역규제 프로젝트 빠르게 찾기

| 찾는 것 | 한 줄 설명 |
|---|---|
| [품목분류 답변 근거 등급](#품목분류-답변-근거-등급) | 답변에 신뢰도 점수(%) 대신 붙이는 근거 배지(고시 일치·고시 유사·관세율표 기준·확인 필요)의 요약과 판정 기준. 확정은 품목분류 사전심사로 안내. 네 패키지에 구현됨. 상세는 [설계 문서](src/trade_compliance_assistant/docs/02_아키텍처/품목분류_근거등급_설계.md) |
| [LangGraph 흐름도 종합](src/trade_compliance_assistant/docs/02_아키텍처/LangGraph_흐름도.md) | 네 패키지 LangGraph 비교 그림·차이 표와 패키지별 흐름도 문서 4개(요약 흐름도, 노드별 작업·LLM·DB·코드 판단 주체·분기·복구를 그린 상세 흐름도). 패키지별 링크는 [아래 표](#패키지별-설계-문서-바로가기) |
| [데이터 조회 상세설계](src/trade_compliance_assistant/docs/02_아키텍처/데이터_조회_상세설계.md) | 종합 안내: 네 패키지 비교, 쿼리 색인, 패키지별 상세설계 4개 문서(`simple`·`simple_graph`·`simple_project`·`simple_project_graph`) 링크. 각 문서는 실제 SQL·Cypher를 실행 순서대로 ①~⑨ 항목으로 설명 |
| [통합 쿼리 전후 비교](src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/통합쿼리_전후_비교.md) | 통합 전후 결과 동등성과 DB 호출 수·시간(질문당 DB 호출 중앙값 4 → 2), `matching_hits` 측정 |
| [최종 보고](src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/최종_보고.md) | 통합 쿼리 최적화와 키워드 DB 이관 시험의 결과·결정(Kiwi+BM25 유지)·미측정 항목 요약 |
| [실행 가이드](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md) | Oracle RAG 처리 흐름, 실행 명령, 데이터, 검증, 한계 |
| [발표 대표 질문](src/trade_compliance_assistant/docs/05_평가/발표_대표질문.md) | 발표용 대표 질문 11개와 기대 답변·원문 위치·관세율 |
| [발표 구성안](src/trade_compliance_assistant/docs/07_발표자료/발표_구성안.md) | 발표 목차와 항목별 연결 문서, 검증된 구현과 진행 예정 작업의 구분 |

## 품목분류 답변 근거 등급

품목분류를 잘못하면 추징·가산세로 큰 손실이 날 수 있어요. 그래서 답변에 "정확도 87%" 같은 점수를 붙이지 않고, **근거가 얼마나 탄탄한지를 배지로** 보여 줘요. 어떤 배지든 법적 품목분류를 확정하지 않으며, 모든 답변 끝에 "분류를 확정하려면 관세청 품목분류 사전심사(관세법 제86조)를 받으세요" 안내를 붙여요. **네 패키지(`simple`·`simple_graph`·`simple_project`·`simple_project_graph`)에 구현돼 있어요**(`trade_evidence_grade_service.py`). 화면에는 A·B·C 글자 대신 배지 이름과 한 줄 설명이 보여요. 전체 기준·화면 예시는 [품목분류 근거 등급 설계](src/trade_compliance_assistant/docs/02_아키텍처/품목분류_근거등급_설계.md)에 있어요.

### 업무 정의: 이 배지가 어디에 쓰이나

**품목분류란.** 수출입 물품마다 HS 코드(국제 공통 6자리, 한국은 10자리 HSK)를 정하는 일이에요. 번호에 따라 관세율, FTA 협정세율 적용 여부, 수입 요건이 모두 달라져요.

**누가 언제 정하나.** 대부분의 수입은 수입자(또는 맡긴 관세사)가 수입신고 때 번호를 스스로 정해 신고해요. 세관은 신고를 받은 뒤 심사하거나 관세조사를 해서, 번호가 틀렸으면 바로잡아요.

**틀리면 생기는 일.** 낮은 세율 번호로 신고했다가 바로잡히면 모자란 관세를 추징당하고 가산세(과소신고는 추징세액의 10%, 중가산세는 40%까지)가 붙어요. 통관 뒤 몇 년이 지나 드러나는 경우가 많아, 그동안 수입한 물량이 한꺼번에 문제가 돼요. 실제로 LCD 모듈 88억 원, 중국산 벽돌 수억 원 같은 추징 사례가 있어요([추징 사례 조사](src/trade_compliance_assistant/docs/07_발표자료/자료조사_품목분류_추징사례.md)).

**품목분류 사전심사.** 신고 전에 번호가 애매하면 관세평가분류원장에게 신청해 법적 효력이 있는 번호를 미리 받는 제도예요(관세법 제86조). 신청서와 물품설명서(성분·용도 등), 견본이나 사진을 내요. 결과를 받은 뒤 같은 물품을 신고하면 세관이 그 번호를 적용하고, 결과에 이견이 있으면 통지 30일 안에 한 번 재심사를 요청할 수 있어요. 모든 물품을 사전심사하지는 않고, 애매하거나 금액이 큰 몇 건에 써요.

**이 AI가 맡는 일과 배지의 쓰임.**

| 업무 단계 | 이 AI가 하는 일 | 배지가 쓰이는 곳 |
|---|---|---|
| 1. 평소 수입신고 준비 | 관세율표 규정(류 → 부·류의 주 → 호)으로 후보를 좁히고, 갈림 질문으로 더 좁히고, 비슷한 관세청 품목분류 고시·관세율·수입 요건을 근거와 함께 보여 줘요 | 후보마다 근거 출처 줄([관세청 품목분류 고시] 또는 [관세율표])과 배지를 보여 줘요 |
| 2. 사전심사할 물품 고르기 | 근거가 약하거나 후보가 갈리는 물품을 알려요 | "고시 일치"가 아니면 사전심사를 권해요. "고시 일치"여도 금액이 크거나 처음 수입하는 물품이면 사전심사를 고려하라고 안내해요 |
| 3. 사전심사 신청 준비 | 물품설명서에 적어야 할 사실(포장·결합 형태, 성분, 용도), 후보 번호와 갈림 지점, 비슷한 관세청 품목분류 고시를 정리해요 | 배지가 낮은 이유와 갈림 지점이 곧 신청서에 밝혀야 할 사실이 돼요 |

**이 AI가 맡지 않는 일.** 품목번호 확정, 수입신고서 제출, 사전심사 신청 대행. 번호 확정은 사전심사, 신고와 신청은 수입자나 관세사가 해요.

### 한눈에 보기 (화면 배지)

| 내부 값 | 화면 배지 (색) | 화면 한 줄 설명 | 권하는 다음 행동 |
|---|---|---|---|
| A | 고시 일치 (초록) | 관세청이 같은 물품을 이 번호로 정한 고시가 있어요. | 고시 원문을 열어 내 물품과 재질·기능·구성이 같은지 확인한 뒤 그 번호로 신고를 검토해요. 금액이 크거나 처음 수입하는 물품이면 사전심사도 고려해요 |
| B | 고시 유사 (파랑) | 비슷한 물품을 이 번호로 정한 고시가 있어요. | 갈림 지점의 사실(포장 형태, 성분 등)을 확인해요. 그래도 번호가 갈리면 사전심사를 받아요 |
| C | 관세율표 기준 (회색) | 관세율표 문구로 좁힌 번호예요. 같은 번호의 고시는 아직 없어요. | 이 결과만으로 신고하지 말고, 남은 질문에 답하거나 사전심사를 받아요 |
| 보류 | 확인 필요 (주황) | 검증이 막혀서 다시 봐야 해요. | 같은 답으로 다시 답변을 받거나, 확인 질문에 답해 다시 물어요 |

### 자세히

**왜 점수(%)가 아닌가.** 지금 코드에서 나오는 숫자는 벡터 유사도와 검색 순위뿐이에요. 둘 다 글이 비슷한 정도이지 분류가 맞을 확률이 아니에요. LLM에게 확신도를 물어도 실제 정답률과 맞춰 본 적이 없어요. 보는 사람은 %를 보증으로 읽으므로, 근거 없는 숫자는 오히려 책임 문제가 돼요.

**배지를 붙이는 단위.** 후보 번호 한 건마다 붙여요. 답변 결론 아래 배지는 구성품별로 가장 높은 후보 배지를 고른 뒤 그중 가장 낮은 것이에요. 개념 질문과 번호를 직접 입력한 관세율 조회에는 붙이지 않아요.

**"고시 일치"가 되려면 8가지를 모두 채워야 해요.**

1. 이 번호가 관세청 품목분류 고시에서 나왔어요 (후보 출처에 "연번 N 결정")
2. 그 고시가 이 구성품과 같은 물품으로 연결됐고, 실제로 검색된 고시예요
3. 고시가 지금도 유효하고 이후 다시 변경되지 않았어요
4. 고시 자료에 "검토 필요"·"제외" 표시가 없어요
5. 결정 번호가 지금 번호표(HSK)에도 있어요
6. 더 물을 사실이 없어요 (단품·따로 포장한 여러 품목·비교 질문)
7. 비슷한 고시끼리 서로 다른 번호로 엇갈리지 않아요
8. 답변이 근거와 맞다고 검증됐어요 (Verification Agent 판정 `supported`)

**고시 유사·관세율표 기준·확인 필요가 되는 경우.**

| 경우 | 배지 |
|---|---|
| 고시에서 나온 번호지만 같은 물품으로 연결되지 않음, 고시가 이후 다시 변경됨, 결정 번호가 지금 번호표에 없음, 고시끼리 엇갈림 | 고시 유사 |
| 소매용 세트 후보·결합된 복합 물품·미조립 물품 (공식 판단 기준 자료가 아직 없어 사실이 다 있어도) | 최대 고시 유사 |
| 관세청 품목분류 고시 없이 규정 단계(류·주·호 이름)나 품명 검색으로 좁힌 번호, 또는 참고한 고시가 삭제된 결정 | 관세율표 기준 |
| 검증을 통과하지 못함, 포장 형태처럼 번호를 가르는 사실이 질문에 없음, 후보가 없음 | 확인 필요 |

**화면에 함께 보여 주는 것.** 후보마다 근거 출처 줄(예: "근거: 관세청 품목분류 고시 연번 278 (고시 번호, 같은 물품: 품명)" 또는 "근거: 관세율표 제XXXX호 규정 (관세청 품목분류 고시 없음)"), 분류가 갈리는 지점의 질문(류·호·6자리·10자리), 잘 모르겠다고 한 질문에 볼 서류를 보여 줘요. 답변 문장도 배지보다 강하게 말하지 않아요. "고시 일치"여도 "○○로 분류됩니다"라고 확정하지 않아요.

**한계.** "같은 물품인가"는 아직 LLM 판단이고 코드는 그 고시가 실제로 검색됐는지만 확인해요. 관세청 품목분류 고시는 관세청 품목분류 변경고시 별표 685건뿐이라 대부분의 물품은 "관세율표 기준"이 돼요. 배지와 실제 정답률의 관계는 단계별 골든셋 v2(90문항)로 잴 계획이며, 재기 전까지는 배지를 정확도로 설명하지 않아요.

## 프로젝트명

Trade Compliance Assistant (패키지명: `trade_compliance_assistant`)

## Oracle 판 (품목분류·관세, RAG·GraphRAG)

HS 코드를 몰라도 상품과 나라를 평소 말로 물으면, 공식 품목분류 결정 사례를 찾아 HS 코드 후보와 관세율을 출처와 함께 답해요.
`.env` 의 `ORACLE_*`(Oracle 패키지), `NEO4J_*`(그래프 패키지), `OPENAI_API_KEY` 가 필요해요.

```bash
uv sync --locked
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run python -m trade_compliance_assistant.simple.main "유모차용 햇빛가리개와 커버 세트를 베트남에 수출하면 관세율은?"
```

네 패키지(`simple`, `simple_graph`, `simple_project`, `simple_project_graph`)는 서로 import 하지 않는 독립 구현이에요. `_graph` 두 패키지는 Neo4j `TCA_` 그래프를 함께 쓰며 `.env` 의 `NEO4J_*` 가 필요해요.
문서: [패키지 문서](src/trade_compliance_assistant/docs/README.md), [실행 가이드](src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md).

### 시스템 아키텍처 (2026-12-19, 개인 아카이브 `fb72c74` 기준 반영)

아래 독립 실행 구조는 소스에 반영되어 있어요. `simple_graph`·`simple_project_graph` 는 실행 중 Oracle 에 접속하지 않고 Neo4j 만 사용해요. 구현은 개인 아카이브(`darkping1980/my-project-archive`)에서 개발한 것을 옮겼고, 아래 평가·측정 결과는 그 저장소에서 측정한 것이며 이 저장소에서 다시 검증한 값이 아니에요.

상세 설계는 패키지 문서를 봐요: [프로젝트 개요](src/trade_compliance_assistant/docs/01_프로젝트/프로젝트_개요.md) · [아키텍처](src/trade_compliance_assistant/docs/02_아키텍처/시스템_아키텍처.md) · [Multi-Agent 설계](src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md) ([LangGraph 실행 그래프](src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md#a-실제-구현-그래프-langgraph에서-추출)) · [RAG 설계](src/trade_compliance_assistant/docs/02_아키텍처/Oracle_RAG_설계.md) · [GraphRAG 설계](src/trade_compliance_assistant/docs/02_아키텍처/Neo4j_GraphRAG_설계.md) · [Guardrails·Verification](src/trade_compliance_assistant/docs/02_아키텍처/Guardrails_Verification_설계.md) · [평가](src/trade_compliance_assistant/docs/05_평가/평가_검증결과.md) · [개발 이력](src/trade_compliance_assistant/docs/06_작업이력/개발_이력.md)

#### 패키지별 설계 문서 바로가기

| 패키지 (소스) | 실행 DB | 역할 | 데이터 조회 설계 | 데이터 조회 상세설계 | LangGraph | LangGraph 상세 | 설계 문서 폴더 |
|---|---|---|---|---|---|---|---|
| [`simple`](src/trade_compliance_assistant/simple/) | Oracle | 기본 RDB 기반 RAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple/simple_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple/) |
| [`simple_project`](src/trade_compliance_assistant/simple_project/) | Oracle | 실전 RDB 기반 RAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/simple_project_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple_project/) |
| [`simple_graph`](src/trade_compliance_assistant/simple_graph/) | Neo4j | 기본 독립 GraphRAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/simple_graph_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple_graph/) |
| [`simple_project_graph`](src/trade_compliance_assistant/simple_project_graph/) | Neo4j | 실전 독립 GraphRAG | [한눈에 보기](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_설계.md) | [쿼리 상세](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) | [요약 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) | [상세 흐름도](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md) | [폴더](src/trade_compliance_assistant/docs/02_아키텍처/simple_project_graph/) |

네 패키지 공통: [데이터 조회 종합 안내](src/trade_compliance_assistant/docs/02_아키텍처/데이터_조회_상세설계.md) · [LangGraph 흐름도 종합(네 패키지 비교)](src/trade_compliance_assistant/docs/02_아키텍처/LangGraph_흐름도.md) · [Multi-Agent 설계](src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md) · [시스템 아키텍처](src/trade_compliance_assistant/docs/02_아키텍처/시스템_아키텍처.md)

통합 쿼리 최적화(`simple_project`·`simple_project_graph`의 벡터·RRF·상위 후보·상세 조회 통합, 질문당 DB 호출 중앙값 4 → 2)와 키워드 DB 이관(Oracle Text·Neo4j `cjk`) 시험 결과는 [최종 보고](src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/최종_보고.md)에 있어요. 수치는 개인 아카이브 환경에서 측정한 값이며 이 저장소에서 다시 검증한 값이 아니에요.

실행 로그는 `logs/trade_compliance_assistant/<패키지>/<날짜>/` 의 `replay.sql`(Oracle 패키지)·`replay.cypher`(Neo4j 패키지)·`performance.log` 와 `trace.jsonl` 에 `REQUEST_ID` 로 남고(Git 제외), 터미널에는 요청 요약만 출력돼요(`LOG_LEVEL=DEBUG` 로 라이브러리 로그 표시).

데이터 구축은 두 시스템의 질의 실행과 별개예요. Oracle은 원본 업무 DB이며, Neo4j는 변환·적재로 구축해요.

```mermaid
flowchart TD
    A[(Oracle 원본 업무 DB)] --> B[업무 그래프 변환 및 관세율 JSON 생성]
    B --> C[(Neo4j 업무 그래프와 세율 JSON)]
```

아래 RAG와 GraphRAG는 기본 실행 경로에서 각각 독립적으로 실행해요. 두 패키지 사이의 분기·합류 또는 상호 호출은 없어요.

| 패키지 | 실행 DB | 역할 |
|---|---|---|
| `simple` | Oracle | 기본 RDB 기반 RAG |
| `simple_project` | Oracle | 실전 RDB 기반 RAG |
| `simple_graph` | Neo4j | 기본 독립 GraphRAG |
| `simple_project_graph` | Neo4j | 실전 독립 GraphRAG |

- Oracle RAG는 단순 벡터 검색에 그치지 않고 관계형 업무 모델, SQL JOIN, Oracle Vector Search, BM25·RRF 및 정형 데이터 조회를 활용해요.
- Neo4j GraphRAG는 Oracle 원본에서 변환·적재한 업무 그래프를 기반으로 검색, 관계 탐색, 근거 및 관세율 조회와 데이터 사용 정책 검증을 수행하도록 수행해요. 기본 실행 경로는 Neo4j만 사용해요.
- **관세율 저장 모델(M3):** 국가별 세부 품목 코드 노드에 관세율 상세 및 구성 요소를 JSON 속성으로 저장해요. HS 계층, 품목분류 결정, 규정, 문서·청크, 데이터 이용 정책 등 나머지 업무 데이터는 그래프 노드·관계 및 필요한 속성으로 구성해요. 관세율은 Cypher로 정확 조회하고 Python에서 기준일·유효기간·이용 정책 및 세율 조건을 검증해요.
- **Oracle 보조 조회(향후 확장, 미구현):** 세율 조건 기반 전체 품목 검색, 집계·통계 등 JSON 조회에 비효율적인 업무에 한해 선택적으로 SQL 조회 기능을 추가할 수 있어요. 기본 GraphRAG 실행 경로, Neo4j 장애 시 대체 경로 및 RAG·GraphRAG 비교 평가에는 사용하지 않아요.
- 네 패키지는 서로 직접 import하지 않아요. 정확한 정형 데이터 조회 및 정책 검증은 프로그램이 담당하고, LLM은 필요한 자연어 분석·해석·답변 생성에 활용해요.

실전판은 기존 LangGraph Multi-Agent, OpenAI LLM, NeMo Guardrails 및 Langfuse 구성을 유지해요.

### 처리 흐름 (실전판)

#### RDB 기반 RAG — Oracle 전용 (`simple_project`)

```mermaid
flowchart TD
    A[사용자 질문] --> B[입력 검사 및 질문 분석]
    B --> C[Oracle RAG]
    C --> D[문서 검색 및 SQL 관계 조회]
    D --> E[Oracle 근거·관세율 조회]
    E --> F[답변 생성]
    F --> G{답변 검증}
    G -->|통과| H[출력 검사 및 최종 답변]
    G -->|복구 가능·최대 1회| I[재검색 또는 재작성]
    I --> F
    G -->|복구 불가| J[답변 보류]
```

#### 독립 GraphRAG — Neo4j 기본, Oracle 보조 조회는 향후 선택 기능 (`simple_project_graph`)

```mermaid
flowchart TD
    A[사용자 질문] --> B[입력 검사 및 질문 분석]
    B --> C[Neo4j GraphRAG]
    C --> D[시작점 검색 및 Cypher 관계 탐색]
    D --> E[Neo4j 근거 및 세번별 세율 JSON 조회]
    E --> P[Python 기준일·세율 조건 검증]
    C -.->|향후 선택 기능| Q[복잡한 세율 검색 및 집계]
    Q -.-> O[(Oracle SQL 보조 조회)]
    O -.-> P
    P --> F[답변 생성]
    F --> G{답변 검증}
    G -->|통과| H[출력 검사 및 최종 답변]
    G -->|복구 가능·최대 1회| I[재검색 또는 재작성]
    I --> F
    G -->|복구 불가| J[답변 보류]
```

실선은 Neo4j만 사용하는 기본 실행 경로이며, 점선은 복잡한 정형 데이터 질의를 위한 향후 선택 기능(미구현)이에요. 점선 경로는 기본적으로 비활성화하며 Neo4j 장애 시 대체 경로나 비교 평가에 사용하지 않아요.

실전판의 대표 처리 흐름이에요. RAG와 GraphRAG는 별도 패키지로 실행되며, 질문에 따라 문서 검색·관계 탐색·관세율 조회를 생략할 수 있어요. 기존 안전성 검사와 검증 기준을 유지하며, 검증 실패 시 최대 한 번 복구를 시도하고 실패하면 답변을 보류해요. 관세율 표는 각 데이터베이스의 실제 조회 결과를 프로그램에서 구성하며 LLM이 세율을 임의로 생성하지 않아요.

## 프로젝트 목적

위 소개와 같이, 무역 업무 담당자가 관련 정보와 판단 근거를 자연어로 확인할 수 있도록 지원해요.

## 디렉터리 구조

현재 저장소의 주요 디렉터리와 파일은 다음과 같아요.

```text
mle-02-p3-team2/
├── src/
│   ├── common/                                  # 공통 기능
│   └── trade_compliance_assistant/              # Oracle RAG·GraphRAG
│       ├── simple/
│       ├── simple_graph/
│       ├── simple_project/
│       ├── simple_project_graph/
│       ├── evaluation/
│       └── tools/data_pipeline/
├── tests/
│   ├── trade_oracle/
│   ├── test_common_background_loop.py
│   └── test_common_replay_terminal_logs.py
├── database/oracle/                             # Oracle DDL·운영 도구
├── docs/
│   ├── database/
│   ├── guides/
│   ├── reports/
│   └── INDEX.md
├── research/trade_compliance_assistant/
├── notebooks/
├── data/
├── logs/
├── .env.example
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
└── README.md
```

## 문서

팀 문서 목록은 [docs/INDEX.md](docs/INDEX.md) 에 있어요. 데이터 출처와 이용 조건은 [DATA_LICENSE.md](research/trade_compliance_assistant/DATA_LICENSE.md) 를 봐요.

## 환경설정 관리 방법

- `.env.example` 을 복사해 `.env` 를 만들고 값을 채워요.
- `.env` 와 API Key, 접속 정보, 비밀번호는 Git에 커밋하지 않아요.
- 환경변수를 추가하면 `.env.example` 에 이름만 함께 추가해요.
- `data/`, `logs/` 의 파일은 기본적으로 Git에서 제외돼요.

## 현재 상태

무역 업무의 네 패키지를 구현했어요. 그래프 두 패키지는 Neo4j `TCA_` 그래프를 써요.

## 평가 모듈

`src/trade_compliance_assistant/evaluation/` 은 검색·답변 구현과 독립적인 평가 전용 패키지예요.
네 업무 패키지의 실행 결과는 `tools/evaluate.py` 가 평가 입력으로 연결해요. 사용 방법은
[평가 모듈 README](src/trade_compliance_assistant/evaluation/README.md) 를 따라요.
