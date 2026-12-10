# 팀 문서 목록

## 무역 업무: DB 설계

| 문서 | 내용 |
|---|---|
| [01 원천데이터 분석](database/01_원천데이터_분석.md) | 원천데이터 |
| [02 논리 데이터 모델](database/02_논리_데이터_모델.md) | 논리 모델 |
| [03 물리 데이터 모델](database/03_물리_데이터_모델.md) | PostgreSQL 물리 모델 |
| [04 테이블 정의서](database/04_테이블_정의서.md) | 테이블 정의 |
| [05 ERD](database/05_ERD.md) | ERD |
| [06 GraphRAG 연계 설계](database/06_GraphRAG_연계_설계.md) | 그래프 연계 |
| [07 DB 설계 검토사항](database/07_DB_설계_검토사항.md) | 결정·검토 항목 |

## Steam 참고 구현: Simple Project (객체지향 RAG·GraphRAG)

처음에는 실행·학습 가이드부터 읽는다.

| 문서 | 내용 |
|---|---|
| [실행·학습 가이드](guides/simple_project/SIMPLE_PROJECT_STUDY_GUIDE.md) | 설정, 실행 명령, 읽는 순서, 객체 관계 |
| [공통 개발 가이드](guides/simple_project/SIMPLE_PROJECT_COMMON_GUIDE.md) | 계층, 객체지향 규칙, 실행 계약, 안전·추적 |
| [RAG 가이드](guides/simple_project/SIMPLE_PROJECT_RAG_GUIDE.md) | `simple_project` 구조와 실행 흐름 |
| [GraphRAG 가이드](guides/simple_project/SIMPLE_PROJECT_GRAPH_GUIDE.md) | Supervisor, Multi-hop, 상속한 부분 |
| [고급 RAG 가이드](guides/simple_project/SIMPLE_PROJECT_ADVANCED_RAG_GUIDE.md) | Rewriting·Decomposition·HyDE·Corrective RAG |
| [이관·검증 보고서](reports/simple_project/MIGRATION_REPORT.md) | 이관 범위, 원본과의 차이, 검증 결과, 남은 문제 |

## 평가 모듈

- [무역 평가 모듈 README](../src/trade_compliance_assistant/evaluation/README.md)
- [Steam 평가 README](../src/steam_game_recommender_postgresql/evaluation/README.md)
