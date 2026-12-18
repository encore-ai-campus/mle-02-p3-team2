# 개발 이력

무역규제 프로젝트의 주요 기술 변화를 Git 이력과 당시 기록 기준으로 정리한다. 현재 구조는 [아키텍처](architecture.md)에 있으며, 여기서는 변화의 순서와 이전 구조와 현재 구조의 차이만 다룬다. 확인되지 않은 동기는 쓰지 않았다. 커밋 해시는 개인 아카이브 `main`의 값이다.

문서 목차: [README](README.md) · [프로젝트 개요](project_overview.md) · [아키텍처](architecture.md) · [평가](evaluation.md)

## 1. 초기 배경

- 2026-12-10(`e699fb5`): DB 재설계에 앞서 당시의 RAG·GraphRAG 기준 구현을 보존했다. 이 이전의 개발 경위는 이 저장소의 무역규제 폴더 이력에서는 확인되지 않는다.
- 이후의 개발은 Oracle 관계형 DB에 업무 모델을 새로 구축하는 것에서 시작했다. 옛 `TC_` 모델 구현은 [ORACLE_TC_RECORD.md](ORACLE_TC_RECORD.md)에 과거 기록으로 남아 있고 해당 DB 모델은 제거되어 지금은 실행할 수 없다.

## 2. 주요 기술 변화

| 일자 | 변화 | 대표 커밋 | 비고 |
|---|---|---|---|
| 2026-12-11 | Oracle `TCA_` 모델로 DB를 구축하고 Simple RAG를 재개발. 공식 품목분류 결정 사례 원천을 확인·검증해 핵심 모델을 수정 | `543c168`, `999de18` | [ORACLE_GUIDE.md](ORACLE_GUIDE.md), [database/](database/) |
| 2026-12-11 | 질문·답변을 비전문가가 읽기 쉽게 개선, 대표 질문의 실제 API 검증. **LLM 재순위화를 제거**하고 연결 재사용·관세율 일괄 조회 | `9bab955`, `e312b98` | 이후 재순위화 없이 RRF 순위만 쓴다 |
| 2026-12-11 | 그래프 전용 Oracle 테이블 5개 삭제. 그래프는 향후 Neo4j 적재 때 업무 테이블에서 만들기로 함 | `1e0c1e5` | [database/09_NEO4J_GRAPH_DESIGN.md](database/09_NEO4J_GRAPH_DESIGN.md)(당시 설계) |
| 2026-12-12~15 | Oracle 이름·업무 일자 표준 적용, 청크 PK 단순화, 이중 청킹, 영역 복합 키, DB 최종 설계 확정·채번 표준화, 관세율 기준일·유효기간 고지 개선 | `4ac990b`, `308899e`, `7f975d0`, `29510f9`, `32a2f1b`, `66776cd` | `ORACLE_*_RESULT.md` 문서들 |
| 2026-12-16 | **데이터 사용 정책**을 `simple`에 적용. 공식 파일 기반 관세율 지원 범위 결정 | `deb748e`, `243e99e` | 외국 관세율 제한의 근거 |
| 2026-12-16 | `simple`을 기준 모델로 확정(기준 코드 `78abe51`) | `72d449d` | [SIMPLE_BASELINE.md](SIMPLE_BASELINE.md) |
| 2026-12-16 | `simple_project`를 **Supervisor 기반 Multi-Agent**(Planner·Retrieval·Data·Answer·Verification, 복구 1회)로 구현. `simple`도 경량 Multi-Agent로 전환 | `1907a62`, `2aa3ad0` | LangGraph, 규칙 기반 Supervisor |
| 2026-12-16 | Oracle 결정 데이터를 Neo4j `TCA_` 그래프로 적재하고 `simple_graph`·`simple_project_graph`를 **Oracle + Neo4j 병행 구조**로 재구성 | `a28e138`, `1683105`, `a5d3afe` | 이 구조는 이후 대체됨(3절) |
| 2026-12-17 | 코드 가독성·주석 정비, 과도한 추상화 제거, 로그·성능 측정 체계(`REQUEST_ID`, `performance.log`), Guardrails 성능 계측, 공유 자원 구조(C-2), 품목분류 판단 조건(사실 추출·유형·확정 상태) | `fdf965e`, `c1fa585`, `3c44b72`, `fc394fa` | 소스 로직 변경 없이 한 정비와 구분 |
| 2026-12-18 | 평가 질문 세트(E-1), 호출별 LLM 계측, **L1 경량 경로**(HS·HSK 코드 한국 수입 관세율 질문에서 분석 LLM 생략) | `fbb51c5`, `5026b7f`, `fa6a577` | |
| 2026-12-18 | Oracle 4개국 데이터 정비, **관세율 세번별 JSON(M3)** 모델 설계·변환·독립 정합성 검증 도구(X1~X12) | `4e66b5a`, `7c26508`, `d164823` | 적재 후 Oracle 대조 포함 |
| 2026-12-18 | **`simple_graph` Neo4j 단독 통합**(Oracle 접속 0건), Oracle 전수 대조 시험, 실제 API 질문 검증 | `92e0b6b` | [평가 3·4.1절](evaluation.md#3-oracle과-neo4j-일치-대조-실측) |
| 2026-12-18 | **`simple_project_graph` Neo4j 단독 전환**, Oracle 전수 대조 시험 | `a5a668c` | |
| 2026-12-18 | `simple_project_graph` 실제 유료 API 종단 간 검증 보고 | `587b5f9` | [평가 4.2절](evaluation.md#42-simple_project_graph--2026-12-18-전환-후-종단-간-검증-질문-10개) |

## 3. 이전 구조와 현재 구조

| 항목 | 이전 (2026-12-16~17) | 현재 (`960ada7`) |
|---|---|---|
| GraphRAG 실행 | Neo4j는 관계 탐색만 맡고, 결정 원문·세율·벡터 검색은 Oracle을 다시 조회 | Neo4j만 읽는다. 청크·벡터·결정 원문·세율·관계·정책이 모두 Neo4j에 있다 |
| 실행 중 Oracle 접속 | 있음 | 없음(시험이 감시). Neo4j 장애 때 Oracle로 전환하지 않음 |
| 관세율 저장 | Oracle 관계형 테이블 | Neo4j 세번 노드의 `rates_json` 속성(M3), Python이 기준일·유효기간·정책 검증 |
| Oracle의 역할(그래프 패키지) | 질의 실행 데이터 원천 | 그래프 구축 원본, 읽기 전용 정합성 대조의 기준값 |
| RAG 패키지 | Oracle | Oracle(변경 없음) |
| 문서 | `ORACLE_GUIDE.md` 1.2·1.3절 일부, `database/09_NEO4J_GRAPH_DESIGN.md`가 이전 구조를 설명 | [GraphRAG 설계](graphrag_design.md)가 현재 구조를 설명 |

Oracle 병행 구조에서 독립 구조로 바꾼 이유는 이 문서에서 확인할 수 있는 근거가 없어 쓰지 않았다. 설계 방향(RAG와 GraphRAG를 별도 패키지로 독립 실행하고 정확한 값은 프로그램이 조회·검증)은 [README](README.md)와 [아키텍처](architecture.md)에 적었다.

## 4. 보존·정리 원칙

- 데이터는 삭제하지 않고 쌓는다(`DROP`·`TRUNCATE`·전체 `DELETE` 금지). 그래프 정비 전에는 Neo4j 이전 그래프와 Oracle 정비 대상의 백업을 만들고 복구 절차를 확인했다.
- 과거 구현 문서와 결과(`ORACLE_*_RESULT.md`, `database/BACKUP/`)는 삭제하지 않고 남긴다. 현재 구조와 다른 문서에는 그 문서의 기준 시점이 적혀 있다.
- 2026-12-18 `960ada7`("변경내역 반영"): 관세 직접 질의 정형 답변(L2)과 그 시험 파일을 `simple_project`·`simple_project_graph`에 반영했다. 이 문서 작업 중에 `main`에 올라왔으며, 반영 이후의 유료 API 검증 기록은 없다([평가 5절](evaluation.md#5-미검증-항목과-측정하지-않은-것)).
