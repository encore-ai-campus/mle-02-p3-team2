# 프로젝트 개요

무역규제 업무 지원 프로젝트(`trade_compliance_assistant`)의 목적, 지원 범위, 기술 스택, 한계를 소개한다. 구조의 상세는 [아키텍처](architecture.md)로, 이력은 [개발 이력](development_history.md)으로 연결한다. 기준은 `main` 커밋 `960ada7`(2026-12-18)이다.

문서 목차: [README](README.md) · [아키텍처](architecture.md) · [Multi-Agent 설계](multi_agent_design.md) · [RAG 설계](rag_design.md) · [GraphRAG 설계](graphrag_design.md) · [Guardrails 설계](guardrails_design.md) · [평가](evaluation.md)

## 1. 소개와 목적

수입 업무에서는 "이 물품은 HS 몇 번으로 분류되고 관세율은 얼마인가"를 공식 자료로 확인해야 한다. 이 프로젝트는 질문을 자연어로 입력하면 **공식 품목분류 결정 사례, 관세율표 해석 규정(통칙·주), HS 품명, 관세율**에서 근거를 찾아 출처가 붙은 답을 만들고, 근거가 부족하거나 사용할 수 없는 자료이면 답을 보류한다.

- 품목분류: 세트상품·구성품·재질별 비교 등 물품을 HS 번호로 분류하는 근거와 후보를 제시한다. 최종 분류를 단정하지 않고 판단 조건과 근거를 함께 보여 준다.
- 해석 규정: 통칙·부·류의 주를 근거 청크로 찾아 인용한다.
- 관세율: 관세 영역, HS 번호, 평가 기준일로 SQL 또는 Cypher가 **정확히 조회**한 표를 보여 준다. LLM이 세율 숫자를 만들지 않는다.
- 결정 사이의 관계(그래프 패키지): 재변경 후보, 같은 HS 번호로 결정된 사례, 같은 통칙을 인용한 사례, HS 계층을 관계 탐색으로 찾는다.

한 가지 업무를 네 개의 독립 패키지로 구현해, 저장 방식(Oracle 관계형 DB 대 Neo4j 그래프 DB)과 실행 수준(기본 대 실전)을 같은 질문으로 비교할 수 있게 한 것이 이 프로젝트의 특징이다. 구성과 차이는 [아키텍처 2절](architecture.md#2-네-패키지-비교)을 본다.

## 2. 지원 범위

| 항목 | 현재 지원 | 지원하지 않음 / 한계 |
|---|---|---|
| 질문 유형 | 품목분류, 해석 규정, 관세율, 결정 사이의 관계(그래프 패키지) | 무역과 무관한 질문은 범위 밖으로 보류 |
| 관세율 국가 | **한국 수입**(2026-12-18 기준일) | 목표 국가는 한국·미국·영국·대만이지만 미국·대만은 정책상 사용하지 않고(`NOT_USE`), 영국은 관세율 자료를 확보하지 못했다 |
| 기간 | 2026년 | 2027 관세율은 범위 밖. 연중 개정은 반영되지 않았을 수 있다 |
| 근거 자료 | 품목분류 결정 사례, 해석 규정, HS 품명, 한국 관세율표 | 전략물자·무역규제·외국 관세율은 조회 기능이 없다 |
| 기준일 | 질문의 날짜를 기준일로 쓰고 없으면 조회 당일 | 법적 시행일을 단정하지 않으며 원천 자료 기준일과 구분해 표시한다 |

- 데이터 사용 정책: 원천 파일마다 사용 가능 여부와 용도(SQL·검색·임베딩·그래프)가 판정되어 있고, 정책이 허용하지 않는 자료는 검색 후보에도 오르지 않는다. 출처와 이용 조건은 [DATA_SOURCES.md](DATA_SOURCES.md), 정책 상세는 [ORACLE_GUIDE.md 1.1절](ORACLE_GUIDE.md)에 있다.
- 데이터 구축은 별도 도구(`tools/data_pipeline/`)가 하며, 질문에 답하는 동안 데이터를 쓰거나 바꾸지 않는다(읽기 전용).

## 3. 구현 버전별 특징

| 패키지 | 한 줄 설명 | 특징 |
|---|---|---|
| `simple` | Oracle 기본 RAG | 경량 Multi-Agent, 벡터+BM25+RRF, SQL 정형 조회, 코드 검사 |
| `simple_project` | Oracle 실전 RAG | 위에 Guardrails, Verification Agent, 복구 1회, Langfuse 추적 |
| `simple_graph` | Neo4j 기본 GraphRAG | 실행 중 Oracle 접속 없음, 고정 Cypher 관계 탐색, `rates_json` 세율 |
| `simple_project_graph` | Neo4j 실전 GraphRAG | 위에 Guardrails, Verification Agent, 복구 1회, Langfuse 추적 |

## 4. 기술 스택

| 영역 | 사용 기술 |
|---|---|
| 언어·실행 | Python 3.12 이상, `uv` 패키지 관리, Streamlit 화면, CLI(`main.py`) |
| 흐름 제어 | LangGraph(`StateGraph`), LangChain, 규칙 기반 Supervisor |
| LLM·임베딩 | OpenAI API: 분석·HS 후보 선택·답변·검증에 `gpt-6-luna`, 임베딩에 `text-embedding-3-small`(1536차원). 로컬 모델은 쓰지 않는다 |
| 관계형 DB | Oracle(python-oracledb Thin + Wallet, `VECTOR_DISTANCE` 벡터 검색, SQL JOIN) |
| 그래프 DB | Neo4j(Aura Free, 벡터 인덱스, 고정 Cypher, 읽기 전용 세션) |
| 키워드 검색 | Kiwi 형태소 분석(`kiwipiepy`) + `rank_bm25` |
| 안전·관측 | NeMo Guardrails, Langfuse(실전판) |
| 평가 | 자체 평가 모듈(Hit Rate·MRR·Recall), RAGAS, LLM Judge ([평가](evaluation.md)) |

## 5. 저장소와 작업 범위

- 개발 정본은 개인 아카이브 저장소이고, 팀 저장소에는 소스 폴더만 별도로 반영한다. 이 문서의 폴더(`docs/`)는 프로젝트 문서이며 개인 작업 기록과 분리되어 있다.
- 팀 안의 역할 분담과 개인 담당은 이 프로젝트 문서에서 확인할 수 있는 근거가 없어 적지 않았다.

## 6. 현재 한계

- 관세율은 한국만 지원한다.
- 질문 분석의 영국 인식은 LLM 분류와 표기 목록에 의존한다([평가 4.2절](evaluation.md#42-simple_project_graph--2026-12-18-전환-후-종단-간-검증-질문-10개)).
- 규정과 결정 사례를 잇는 관계가 제한적이고 품명 검색의 형태소 분석 개선은 보류 상태다.
- Neo4j Aura 원격 왕복 지연이 응답 시간의 큰 부분이며 개선하지 않았다.
- Oracle RAG 대 Neo4j GraphRAG의 동일 조건 비교 평가와 응답 시간 반복 측정은 하지 않았다([평가 5절](evaluation.md#5-미검증-항목과-측정하지-않은-것)).
- Oracle 보조 조회와 고급 RAG 기법(`advanced_search_service.py`)은 미구현·미연결이다([아키텍처 6절](architecture.md#6-현재-구현과-목표-설계)).
