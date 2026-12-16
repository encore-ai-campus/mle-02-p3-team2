# 팀 문서 목록

## 무역 Oracle 판 (품목분류·관세, TCA_ 모델)

| 문서 | 내용 |
|---|---|
| [문서 목록](../src/trade_compliance_assistant/docs/README.md) | 소개, 데이터 출처, DB·그래프 설계, 질문 세트, 검증 결과 |
| [실행 가이드](../src/trade_compliance_assistant/docs/ORACLE_GUIDE.md) | 처리 흐름, 실행 명령, 데이터, 검증, 한계 |
| [최종 발표 질문 검증](../src/trade_compliance_assistant/docs/FINAL_QUESTIONS_RUN.md) | 답변, 검색 근거, 관세율 SQL 결과 |
| [SQL 실행 안내](../database/oracle/trade_compliance_assistant/README.md) | 관리자용·일반 사용자용 SQL 구분 |

## 무역 업무 (본 프로젝트)

| 문서 | 내용 |
|---|---|
| [구조와 실행 가이드](guides/trade/TRADE_GUIDE.md) | 패키지·클래스, 검색 방식, 설치·실행·평가 명령, 제약 |
| [Oracle 판 가이드 (이전 TC_ 모델)](guides/trade/ORACLE_GUIDE.md) | 2026-12-10 구현 기록. 현재 구현은 위의 Oracle Simple RAG |
| [검증 보고서](reports/trade/VERIFICATION_REPORT.md) | 실제 검증 결과, 데이터 상태, 미검증 항목 |
| [01 원천데이터 분석](database/01_원천데이터_분석.md) | 파일 목록, 컬럼, 연결 키, 데이터 품질 |
| [02 논리 데이터 모델](database/02_논리_데이터_모델.md) | 엔티티, 관계, 정규화 |
| [03 물리 데이터 모델](database/03_물리_데이터_모델.md) | PostgreSQL 설계 규칙, 타입, PK·관계, 적재 매핑 |
| [04 테이블 정의서](database/04_테이블_정의서.md) | 테이블·컬럼 정의 |
| [05 ERD](database/05_ERD.md) | ERD |
| [06 GraphRAG 연계 설계](database/06_GraphRAG_연계_설계.md) | 노드·관계 대응, 탐색 시나리오 |
| [07 DB 설계 검토사항](database/07_DB_설계_검토사항.md) | 결정·검토 항목, 데이터 위험, DB 적용 절차 |
| [데이터 PoC](../research/trade_compliance_assistant/README.md) | 구현 가능성 검증 자료와 보고서 |
| [데이터 출처 및 이용 조건](../research/trade_compliance_assistant/DATA_LICENSE.md) | 공유 가능한 데이터와 출처 표시 |
| [평가 모듈](../src/trade_compliance_assistant_postgresql/evaluation/README.md) | 입력 형식, 지표, 사용 방법 |

## Steam 참고 구현

처음에는 실행·학습 가이드부터 읽는다.

| 문서 | 내용 |
|---|---|
| [실행·학습 가이드](guides/simple_project/SIMPLE_PROJECT_STUDY_GUIDE.md) | 설치·설정, 실행·평가·테스트 명령, 읽는 순서, 클래스별 역할 |
| [Simple Project 구조](guides/simple_project/SIMPLE_PROJECT_ARCHITECTURE.md) | 패키지, 계층, 실행 함수와 결과, 안전·추적 |
| [RAG 구조](guides/simple_project/SIMPLE_PROJECT_RAG_GUIDE.md) | `simple_project` 의 클래스와 실행 흐름 |
| [GraphRAG 구조](guides/simple_project/SIMPLE_PROJECT_GRAPH_GUIDE.md) | Supervisor, Multi-hop, 상속한 부분 |
| [고급 RAG](guides/simple_project/SIMPLE_PROJECT_ADVANCED_RAG_GUIDE.md) | Rewriting·Decomposition·HyDE·Corrective RAG |
| [검증 보고서](reports/simple_project/VERIFICATION_REPORT.md) | 실제 검증 결과와 한계 |
| [Steam 평가 모듈](../src/steam_game_recommender_postgresql/evaluation/README.md) | 평가 레코드와 사용 방법 |
