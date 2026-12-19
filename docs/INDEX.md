# 팀 문서 목록

## 무역 Oracle 판 (품목분류·관세, TCA_ 모델)

| 문서 | 내용 |
|---|---|
| [문서 목록](../src/trade_compliance_assistant/docs/README.md) | 소개, 데이터 출처, DB·그래프 설계, 질문 세트, 검증 결과 |
| [프로젝트 개요](../src/trade_compliance_assistant/docs/01_프로젝트/프로젝트_개요.md) | 목적, 기능, 네 패키지 비교 |
| [아키텍처](../src/trade_compliance_assistant/docs/02_아키텍처/시스템_아키텍처.md) | 계층·클래스·실행 흐름·로그(`replay.sql`/`replay.cypher`) |
| [Multi-Agent 설계](../src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md) | LangGraph, 규칙 기반 Supervisor, Agent |
| [RAG 설계](../src/trade_compliance_assistant/docs/02_아키텍처/Oracle_RAG_설계.md) · [GraphRAG 설계](../src/trade_compliance_assistant/docs/02_아키텍처/Neo4j_GraphRAG_설계.md) | 검색 기술(BM25·벡터·RRF), Neo4j M3 그래프 |
| [Guardrails·Verification](../src/trade_compliance_assistant/docs/02_아키텍처/Guardrails_Verification_설계.md) | 입력·문서·출력 검사, 답변 검증·복구 |
| [평가](../src/trade_compliance_assistant/docs/05_평가/평가_검증결과.md) · [개발 이력](../src/trade_compliance_assistant/docs/06_작업이력/개발_이력.md) | 개인 아카이브에서 측정한 평가 결과(출처·기준 커밋 명시), 개발 이력 |
| [통합 쿼리 최적화 최종 보고](../src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/최종_보고.md) | 통합 SQL·Cypher 전후 수치, 키워드 DB 이관 시험과 결정(개인 아카이브 환경 측정값) |
| [실행 가이드](../src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md) | 처리 흐름, 실행 명령, 데이터, 검증, 한계 |
| [최종 발표 질문 검증](../src/trade_compliance_assistant/docs/05_평가/발표_최종질문_실행검증.md) | 답변, 검색 근거, 관세율 SQL 결과 |
| [SQL 실행 안내](../database/oracle/trade_compliance_assistant/README.md) | 관리자용·일반 사용자용 SQL 구분 |

## 무역 업무 기록·자료

| 문서 | 내용 |
|---|---|
| [Oracle 판 가이드 (이전 TC_ 모델)](guides/trade/ORACLE_GUIDE.md) | 2026-12-10 구현 기록. 현재 구현은 위의 Oracle Simple RAG |
| [검증 보고서](reports/trade/VERIFICATION_REPORT.md) | 2026-12-10 검증 기록 (제거된 PostgreSQL 판 대상, 이력 보존) |
| [01 원천데이터 분석](database/01_원천데이터_분석.md) | 파일 목록, 컬럼, 연결 키, 데이터 품질 |
| [데이터 PoC](../research/trade_compliance_assistant/README.md) | 구현 가능성 검증 자료와 보고서 |
| [데이터 출처 및 이용 조건](../research/trade_compliance_assistant/DATA_LICENSE.md) | 공유 가능한 데이터와 출처 표시 |
| [평가 모듈](../src/trade_compliance_assistant/evaluation/README.md) | 입력 형식, 지표, 사용 방법 |
