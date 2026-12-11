# 무역 업무 지원 (Oracle) 문서

| 문서 | 내용 |
|---|---|
| [Oracle Simple RAG 가이드](ORACLE_GUIDE.md) | **현재 구현**: 처리 흐름, 실행, 원천 자료, 적재 방법, 검증 결과, 한계 |
| [데이터 출처와 수집 방법](DATA_SOURCES.md) | 원천 7개 파일의 제공 기관·이용 조건·받은 방법·가공 |
| [발표용 대표 질문](PRESENTATION_QUESTIONS.md) | 대표 질문 11개, 기대 답변·원문 위치·관세율 |
| [최종 발표 질문 5개의 실행 검증](FINAL_QUESTIONS_RUN.md) | 답변, 검색 근거, 관세율 SQL 결과 |
| [화면 예시 19문항의 실행 검증](SCREEN_EXAMPLES_RUN.md) ([JSON](SCREEN_EXAMPLES.json)) | 질문·답변 전문, 기대 답변, 근거, 제외 사유 |
| [대표 질문의 실제 답변](PRESENTATION_ANSWERS.md) | 대표 11개의 답변 전문과 질문별 판정 |
| [평가용 질문 세트](QUESTION_SET.md) ([JSON](QUESTION_SET.json)) | 질문 40개, 예상 탐색 경로, 검증 상태 |
| [복합상품·세트상품 품목분류 및 관세율 판단 지원 — 개발 범위](trade_classification_development_scope.md) | 개발 방향과 업무 범위의 기준 |
| [원천 데이터 분석](database/01_SOURCE_DATA_ANALYSIS.md) | 보유 자료, 품목분류 결정 원천의 이용 조건·추출 가능성·세율 연결, 통칙·주 확보 |
| [업무 개체 및 테이블 설계](database/02_ENTITY_TABLE_DESIGN.md) | 32개 테이블 구성, 품목분류 결정·관세율 모델 |
| [논리 ERD 및 DBeaver 논리 관계](database/03_ERD_PHYSICAL_DESIGN.md) | 테이블 구분, ERD, Virtual FK 64건 |
| [RAG·GraphRAG 검색 및 근거 설계](database/04_RAG_GRAPHRAG_DESIGN.md) | 원문 저장 구조, SQL·RAG·GraphRAG 처리 경로, 근거 추적 |
| [전체 테이블 명세](database/05_TABLE_SPECIFICATION.md) | 컬럼·타입·PK·UNIQUE·CHECK·인덱스·시퀀스 |

`database/` 의 설계는 2026-12-11 에 Oracle 에 적용했습니다 (SQL: [`database/oracle/trade_compliance_assistant/`](../../database/oracle/trade_compliance_assistant/README.md)).
설계 문서의 "설계안", "아직 실행하지 않았다"는 표현은 적용 전 시점의 것입니다. 적용 결과는 [가이드 4절](ORACLE_GUIDE.md)에 있습니다.
그래프(GraphRAG)는 새 모델로 구현하지 않았습니다.
