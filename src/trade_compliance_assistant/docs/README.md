# 한국 수입 품목분류·관세율 (`trade_compliance_assistant`)

물품의 **품목분류(HS 번호)와 관세율**을 공식 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건), 관세율표 해석 규정, HS 품명, 관세율표에서 찾아 출처가 붙은 답으로 알려 주는 질의응답 프로젝트예요. 같은 업무를 **Oracle 관계형 DB 기반 RAG**와 **Neo4j 그래프 DB 기반 GraphRAG**로, 각각 기본판과 실전판(Multi-Agent·Guardrails·Verification)으로 구현한 **독립 패키지 네 개**를 비교할 수 있어요. 최종 갱신은 2026-12-26(`main` `3a8215ab` 소스 기준)이에요.

**지원 범위(한국 수입):** 한국으로 수입하는 물품의 HS 번호와 기본·WTO 세율, 수입요건을 근거와 함께 보여 줘요. FTA는 **한미 FTA(한국·미국 자유무역협정)만** 지원해요. 미국산 물품의 협정세율과 적용 조건(원산지 기준 충족, 원산지증빙서류, 신청 시기)을 참고로 보여 주고, 물품의 원산지를 판정하지는 않아요. 한중 FTA, 한-EU FTA, RCEP 같은 다른 FTA는 지원하지 않아요. 적용 세율과 품목번호를 법적으로 확정하는 서비스가 아니에요. 수출 물품에는 HS 6자리까지만 참고할 수 있어요. 수출 대상국 관세율·수출 요건은 확장 방향으로 남겨 두었어요.

**신청서 초안:** 상담 결과로 품목분류 사전심사 신청서(PDF·HWPX 시험용)와 수입신고서(PDF) 초안을 자동으로 채워요. 초안 파일을 만들려면 공식 서식 원본이 있어야 하고, 정해진 판과 같아야 해요. 원본이 없어도 상담과 글 복사는 돼요([공식 서식 모음](08_공식서식/README.md)). 사용자가 확인·수정한 뒤 직접 제출하고, 관세청 전자 제출과 첨부자료 생성은 하지 않아요.

## 해결하려는 업무 문제

| 문제 | 이 프로젝트의 접근 |
|---|---|
| 물품 설명만으로는 번호를 가르는 사실(재질·용도·구조)이 빠져 있어요 | 후보를 트리로 펼쳐 보이고, 필요한 사실만 되물어요 |
| 관세율표·해석 규정·고시·세율·수입 요건이 흩어져 있어요 | 번호를 고르면 근거와 세율·요건을 한 카드에 모아요 |
| 생성형 답은 번호·세율을 지어낼 수 있어요 | 번호·세율·요건은 DB 조회로만 채우고, 근거 배지와 보류를 둬요 |
| 신청서에 옮겨 적는 일이 반복돼요 | 상담 내용으로 사전심사 신청서·수입신고서 초안을 만들어요 |

## 용어

- **RAG**(Retrieval-Augmented Generation, 검색 증강 생성): 질문에 답하기 전에 공식 자료에서 근거를 먼저 찾고 그 근거로만 답하게 하는 방식이에요.
- **GraphRAG**: 관세청 품목분류 고시·HS 번호·규정을 노드와 관계로 저장하고 연결을 따라가 관련 근거를 찾는 RAG다.
- **Multi-Agent**: 질문 분석, 검색, 정형 조회, 답변, 검증을 역할별 단계(Agent)로 나누고 규칙 기반 Supervisor가 질문에 맞게 배정하는 구조예요.

정확해야 하는 값(HS 번호, 관세율, 기준일·유효기간, 사용 정책)은 SQL·Cypher·Python이 조회·판정하고, LLM은 질문 분석, HS 후보 선택, 답변 작성, 설명 검증에만 써요. LLM이 Cypher나 세율 숫자를 만들지 않아요.

## 빠르게 찾기

| 찾는 것 | 한 줄 설명 |
|---|---|
| [사용자 기능 안내](04_실행가이드/기능_안내.md) | 화면에서 할 수 있는 일과 상태, 초안 작성과 공식 제출의 차이 |
| [네 패키지 비교](02_아키텍처/네_패키지_비교.md) | 공통 기능과 다른 점, 정확도·응답 시간, 장단점, 발표 패키지 선택 근거 |
| [현행 DB 구조](03_데이터베이스/현행_DB_구조.md) | Oracle 관계·Neo4j 그래프 관계도, 규모, 검색, 적재·복구 |
| [Neo4j 현행 그래프 모델](03_데이터베이스/Neo4j_현행_그래프_모델.md) | 전체 노드·관계와 Oracle 원천 (개발자용) |
| [평가 현황](05_평가/평가_현황.md) | 골든셋 버전, 지표, 결과 위치, 대표 수치와 한계 |
| [로컬 LLM 활용](04_개발/로컬_LLM_활용.md) | OpenAI 와의 역할 나누기, 서버 성능(MTP), 미완료 비교 |
| [진행 관리(PROGRESS)](../../../PROGRESS.md) | 3차 프로젝트 미션(M1~M8)별 할 일·완료일, 날짜별 일지, 팀 규칙, 산출물 경로. 팀 저장소 맨 위 `PROGRESS.md` 와 같은 내용(경로만 아카이브 기준) |
| [LangGraph 흐름도 종합](02_아키텍처/LangGraph_흐름도.md) | 네 패키지 LangGraph 비교 그림·차이 표와 패키지별 흐름도 문서 4개(요약 흐름도, 노드별 작업·LLM·DB·코드 판단 주체·Supervisor 분기·복구를 그린 상세 흐름도). 패키지별 바로가기는 [아래 표](#패키지별-설계-문서-바로가기) |
| [품목분류 단계·상태 설계](02_아키텍처/품목분류_단계_상태_설계.md) | 류 → 주 → 호 → 소호 → 세번 단계 기준, 상태 모델, 전환 조건, 번호 표기 (네 패키지 구현, 실제 모델 정확도 미검증, 2026-12-24) |
| [데이터 조회 상세설계](02_아키텍처/데이터_조회_상세설계.md) | 종합 안내: 네 패키지 비교, 쿼리 색인, 패키지별 상세설계 4개 문서(`simple`·`simple_graph`·`simple_project`·`simple_project_graph`) 링크. 각 문서는 한눈에 보기(실행 순서·호출 수) 다음에 쿼리마다 언제·목적·입력 값·원문을 실행 순서대로 설명 |
| [통합 쿼리 전후 비교](05_평가/검색_성능_비교/통합쿼리_전후_비교.md) | 1차 통합(2026-12-19, 질문당 청크 검색+결정 조회 중앙값 4 → 2)과 2차 묶음 쿼리(2026-12-20, 질문당 DB 호출 평균 3.59 → 2.11)의 결과 동등성과 DB 호출 수·시간. 두 단계 수치는 합산하지 않는다, `matching_hits` 측정 |
| [최종 보고](05_평가/검색_성능_비교/최종_보고.md) | 통합 쿼리 최적화와 키워드 DB 이관 시험의 결과·결정(Kiwi+BM25 유지)·미측정 항목 요약 |
| [공통 골든셋](05_평가/골든셋/README.md) | 네 패키지 공통 평가용 골든셋: 58문항 생성·독립 검토 완료, 사람 검토 대기, 종단 평가는 별도 진행 ([설계](05_평가/골든셋/골든셋_구축_설계.md), [검증 결과](05_평가/골든셋/골든셋_검증결과.md)) |
| [실행 가이드](04_실행가이드/Oracle_RAG_가이드.md) | Oracle RAG 처리 흐름, 실행 명령, 데이터, 검증, 한계 |
| [발표 대표 질문](05_평가/발표_대표질문.md) | 발표용 대표 질문 11개와 기대 답변·원문 위치·관세율 |
| [M3 경로 판단·Multi-hop 검증](05_평가/M3_경로판단_Multi-hop_검증.md) | 그래프 두 패키지 신규 조회의 Oracle 동등성, 호출 경로, GraphRAG 시연 질문 3개, 발견한 결함 2건 (2026-12-24) |
| [M3 후속 결함 개선](05_평가/M3_후속_결함개선.md) | 결정 원문 누락의 원인·수정·시험, 남은 일 |
| [통합 시험 실패 원인](05_평가/그래프_통합시험_실패_원인.md) | 기존 실패·오류 36건의 원인과 해결 계획 (2026-12-24) |
| [원천 품목명·본문 이상과 개선안](03_데이터베이스/변경고시_원천_품목명_불일치_개선안.md) | 연번 93·94·357 과 사유에 섞인 표 (2026-12-24) |
| [M7 Langfuse 실행 증빙](05_평가/M7_Langfuse_실행증빙.md) | Supervisor 경로·단계별 시간·Guardrails·Verification 추적 화면과 Trace ID, 한계 (2026-12-24) |
| [발표구상안](07_발표자료/발표구상안.md) | 22장 발표 원고(본판): 장별 화면 문구·발표 메모·근거 |

## 주요 기능과 기술 스택

| 기능 | 설명 |
|---|---|
| 품목분류 | 관세청 품목분류 고시·해석 규정(통칙·주)·HS 품명에서 후보와 근거를 찾아 출처와 함께 제시. 최종 분류를 단정하지 않음 |
| 관세율 조회 | 한국 수입 관세율을 HS 번호·기준일로 정확히 조회해 표로 표시(LLM이 세율을 만들지 않음) |
| 결정 사이의 관계(그래프 패키지) | 재변경 후보, 같은 HS 번호·같은 통칙 결정, HS 계층을 고정 Cypher로 탐색 |
| 안전·검증(실전판) | 입력·문서·출력 안전 검사, 답변과 근거 대조, 보류·복구 |

기술 스택: Python 3.12+, LangGraph/LangChain, OpenAI API(`gpt-6-luna`, `text-embedding-3-small`), Oracle(SQL·Vector Search), Neo4j(Cypher·벡터 인덱스), Kiwi + `rank_bm25`, NeMo Guardrails, MLflow(선택), Langfuse(지금은 끔), Streamlit, RAGAS. 자세한 내용은 [프로젝트 개요](01_프로젝트/프로젝트_개요.md)에 있어요.

## 네 패키지 비교

| 패키지 | 실행 DB | 구조 | Guardrails | 답변 검사·복구 | 관계 탐색 |
|---|---|---|---|---|---|
| [`simple`](../simple/) | Oracle | 경량 Multi-Agent | 없음 | 코드 검사, 복구 없음 | 없음 |
| [`simple_project`](../simple_project/) | Oracle | 실전 Multi-Agent | 있음 | Verification Agent, 복구 1회 | 없음 |
| [`simple_graph`](../simple_graph/) | Neo4j | 경량 Multi-Agent | 없음 | 코드 검사, 복구 없음 | 고정 Cypher 4종 |
| [`simple_project_graph`](../simple_project_graph/) | Neo4j | 실전 Multi-Agent | 있음 | Verification Agent, 복구 1회 | 고정 Cypher 4종 |

성능·장단점까지 견준 글은 [네 패키지 비교](02_아키텍처/네_패키지_비교.md)에 있어요. 네 패키지의 공통 파일은 `simple_project_graph` 가 원본이고 `scripts/sync_packages.py` 로 복사해요. 자세한 내용은 [패키지 공통 파일 목록](04_개발/패키지_공통파일_목록.md)(`docs/04_개발/패키지_공통파일_목록.md`)에 있어요.

네 패키지는 서로 import하지 않아요. 두 그래프 패키지는 실행 중 Oracle에 접속하지 않으며, Oracle 보조 조회는 **미구현인 향후 선택 기능**이에요.

### 패키지별 설계 문서 바로가기

패키지마다 네 칸이 모두 서로 다른 문서로 열려요.

- **데이터 조회 설계**: 호출 구조, 실행 순서 전체 표, 조회 흐름 그림, 사용 테이블 (`<패키지>_데이터_조회_설계.md`)
- **데이터 조회 상세설계**: 쿼리마다 언제·목적·입력 값·원문 (`<패키지>_데이터_조회_상세설계.md`)
- **LangGraph**: 질문 한 건이 지나는 노드를 대표 순서대로 한 화면에 그린 요약 흐름도 (`<패키지>_LangGraph_요약흐름도.md`)
- **LangGraph 상세**: 노드마다 하는 일, 판단 주체(LLM·DB·코드), Supervisor 조건 분기와 종료·복구를 그린 상세 흐름도 (`<패키지>_LangGraph_상세흐름도.md`)

| 패키지 | 데이터 조회 설계 | 데이터 조회 상세설계 | LangGraph | LangGraph 상세 |
|---|---|---|---|---|
| [`simple`](../simple/) | [한눈에 보기](02_아키텍처/simple/simple_데이터_조회_설계.md) | [쿼리 상세](02_아키텍처/simple/simple_데이터_조회_상세설계.md) | [요약 흐름도](02_아키텍처/simple/simple_LangGraph_요약흐름도.md) | [상세 흐름도](02_아키텍처/simple/simple_LangGraph_상세흐름도.md) |
| [`simple_project`](../simple_project/) | [한눈에 보기](02_아키텍처/simple_project/simple_project_데이터_조회_설계.md) | [쿼리 상세](02_아키텍처/simple_project/simple_project_데이터_조회_상세설계.md) | [요약 흐름도](02_아키텍처/simple_project/simple_project_LangGraph_요약흐름도.md) | [상세 흐름도](02_아키텍처/simple_project/simple_project_LangGraph_상세흐름도.md) |
| [`simple_graph`](../simple_graph/) | [한눈에 보기](02_아키텍처/simple_graph/simple_graph_데이터_조회_설계.md) | [쿼리 상세](02_아키텍처/simple_graph/simple_graph_데이터_조회_상세설계.md) | [요약 흐름도](02_아키텍처/simple_graph/simple_graph_LangGraph_요약흐름도.md) | [상세 흐름도](02_아키텍처/simple_graph/simple_graph_LangGraph_상세흐름도.md) |
| [`simple_project_graph`](../simple_project_graph/) | [한눈에 보기](02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_설계.md) | [쿼리 상세](02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) | [요약 흐름도](02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) | [상세 흐름도](02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md) |
| 네 패키지 공통 | [종합 안내](02_아키텍처/데이터_조회_상세설계.md) | [쿼리 색인](02_아키텍처/데이터_조회_상세설계.md#3-쿼리-색인) | [네 패키지 비교](02_아키텍처/LangGraph_흐름도.md#1-네-패키지-한눈에-비교) | [Supervisor 배정 규칙](02_아키텍처/Multi-Agent_설계.md#4-supervisor의-배정-규칙-decide) |

### LangGraph 흐름 한눈에 보기

네 패키지가 질문 하나를 처리할 때 지나는 LangGraph 노드를 대표 순서로 놓았어요. 실제 그래프는 노드가 일을 마칠 때마다 `supervisor`로 돌아오고, `supervisor`가 코드 규칙으로 다음에 할 일을 고르는 구조예요. 필요 없는 노드는 건너뛰어요. 패키지별 요약·상세 흐름도는 [위 표](#패키지별-설계-문서-바로가기)의 패키지 폴더 문서에, 비교 표와 소스에서 뽑은 노드·Edge 수는 [LangGraph 흐름도 종합](02_아키텍처/LangGraph_흐름도.md)에 있어요.

```mermaid
flowchart TB
    subgraph LA["simple · Oracle 기본판 (노드 9, Edge 14)"]
        direction LR
        a0(["시작"]) --> a1["planner"] --> a2["retrieval_agent"] --> a3["rule_agent"] --> a4["data_agent"] --> a5["answer_agent"] --> a6["code_check"] --> a9(["끝"])
    end
    subgraph LB["simple_graph · Neo4j 기본판 (노드 10, Edge 16)"]
        direction LR
        b0(["시작"]) --> b1["planner"] --> b2["retrieval_agent"] --> b3["graph_agent"] --> b7["rule_agent"] --> b4["data_agent"] --> b5["answer_agent"] --> b6["code_check"] --> b9(["끝"])
    end
    subgraph LC["simple_project · Oracle 실전판 (노드 11, Edge 17)"]
        direction LR
        c0(["시작"]) --> c7["input_guard"] --> c1["planner"] --> c2["retrieval_agent"] --> c3["rule_agent"] --> c4["data_agent"] --> c5["answer_agent"] --> c6["verification_agent"] --> c8["output_guard"] --> c9(["끝"])
        c6 -.->|"근거 부족: 한 번 다시 검색"| c1
        c6 -.->|"근거와 다름: 한 번 다시 쓰기"| c5
    end
    subgraph LD["simple_project_graph · Neo4j 실전판 (노드 12, Edge 19)"]
        direction LR
        d0(["시작"]) --> d7["input_guard"] --> d1["planner"] --> d2["retrieval_agent"] --> d3["graph_agent"] --> d10["rule_agent"] --> d4["data_agent"] --> d5["answer_agent"] --> d6["verification_agent"] --> d8["output_guard"] --> d9(["끝"])
        d6 -.->|"근거 부족: 한 번 다시 검색"| d1
        d6 -.->|"근거와 다름: 한 번 다시 쓰기"| d5
    end
    LA ~~~ LB ~~~ LC ~~~ LD
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    class a0,a9,b0,b9,c0,c9,d0,d9 ctrl
    class a1,b1,c1,d1 sup
    class a2,a3,a4,a5,b2,b7,b4,b5,c2,c3,c4,c5,d2,d10,d4,d5 agent
    class b3,d3 search
    class a6,b6,c6,c7,c8,d6,d7,d8 guard
```

## 핵심 구성도

간략한 전체 구성도예요. 세부 구성도는 [아키텍처](02_아키텍처/시스템_아키텍처.md), Multi-Agent 흐름은 [LangGraph 흐름도](02_아키텍처/LangGraph_흐름도.md)·[Multi-Agent 설계](02_아키텍처/Multi-Agent_설계.md), 검색 흐름은 [RAG 설계](02_아키텍처/Oracle_RAG_설계.md)·[GraphRAG 설계](02_아키텍처/Neo4j_GraphRAG_설계.md), 실제 조회 SQL·Cypher는 [데이터 조회 상세 설계](02_아키텍처/데이터_조회_상세설계.md)(패키지별 4개 문서로 안내)에 있어요.

**범례** (모든 문서의 색상 의미는 같아요): 보라 Controller·Workflow·화면 / 노랑 Supervisor·Planner / 파랑 업무 Agent / 초록 검색 기술·GraphRAG·Repository / 빨강 Guardrails·Verification / 남색 데이터베이스 / 회색 외부 서비스·관측·도구. 실선은 호출·데이터 흐름, 점선은 조건부·선택·미구현, 마름모는 분기, 원통은 DB, 둥근 양끝은 START/END예요.

```mermaid
flowchart LR
    L1["Controller·Workflow·화면"]:::ctrl ~~~ L2["Supervisor·Planner"]:::sup ~~~ L3["업무 Agent"]:::agent
    L4["검색 기술·GraphRAG·Repository"]:::search ~~~ L5["Guardrails·Verification"]:::guard
    L6[("데이터베이스")]:::db ~~~ L7["외부 서비스·관측·도구"]:::ext
    L1 ~~~ L4 ~~~ L6
    L2 ~~~ L5 ~~~ L7
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef sup fill:#fff1b8,stroke:#d4a72c,color:#3a2e00
    classDef agent fill:#d2e6ff,stroke:#4a90d9,color:#0e2a47
    classDef search fill:#d3f0da,stroke:#4aa56a,color:#0f3320
    classDef guard fill:#ffd6d6,stroke:#d86a6a,color:#4a1212
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
```


```mermaid
flowchart TD
    subgraph sg0["입력"]
        U["사용자 질문<br/>Streamlit 화면 · CLI"]
    end
    subgraph sg1["Oracle RAG 패키지"]
        P1["simple · simple_project<br/>Oracle RAG 패키지"]
    end
    subgraph sg2["Neo4j GraphRAG 패키지"]
        P2["simple_graph · simple_project_graph<br/>Neo4j GraphRAG 패키지"]
    end
    subgraph sg3["데이터베이스"]
        OR[("Oracle<br/>관계형 업무 DB")]
        NE[("Neo4j<br/>M3 그래프")]
    end
    subgraph sg4["외부 서비스·도구"]
        AI["OpenAI API<br/>분석 · 답변 · 검증 · 임베딩"]
        BU["tools/data_pipeline<br/>그래프 구축·대조 도구(질의 경로 아님)"]
    end

    U --> P1
    U --> P2
    P1 -->|"SQL 읽기 전용"| OR
    P2 -->|"Cypher 읽기 전용"| NE
    P1 --> AI
    P2 --> AI
    OR -->|"읽기 전용"| BU
    BU -.->|"적재·대조"| NE
    classDef ctrl fill:#e8dcff,stroke:#8b6fd0,color:#231a3d
    classDef db fill:#cbd5f3,stroke:#3f51a8,color:#121a45
    classDef ext fill:#e4e6ea,stroke:#7b8391,color:#1f2430
    class P1,P2 ctrl
    class OR,NE db
    class U,AI,BU ext
```

## 디렉터리 구조

네 패키지는 같은 계층 구조(MVC에 가까운 Controller·Service·Repository)를 갖고 서로 import하지 않아요. 아래는 현재 소스에서 확인한 구조예요.

```text
src/trade_compliance_assistant/
├─ simple/                  Oracle 기본 RAG        (client/ 외부 관세 조회 포함)
├─ simple_project/          Oracle 실전 RAG        (+ Guardrails, Verification, tracing.py)
├─ simple_graph/            Neo4j 기본 GraphRAG    (+ trade_graph_search_service.py)
├─ simple_project_graph/    Neo4j 실전 GraphRAG
│    ├─ main.py             CLI 진입점
│    ├─ config.py           상수·모델·접속 설정
│    ├─ controller/         trade_graph_controller.py   요청 처리·자원 관리
│    ├─ service/            trade_workflow_service.py   LangGraph 워크플로
│    │                      trade_supervisor_service.py 규칙 기반 Supervisor
│    │                      trade_planner / search / graph_search / answer / verification / guard
│    │                      guardrails_config/          NeMo Guardrails 설정(YAML)
│    ├─ repository/         trade_repository.py + trade_repository.cypher (Oracle 패키지는 .sql)
│    ├─ model/              State·근거·검색·세율 모델
│    └─ view/               streamlit_app.py, result_view.py
├─ evaluation/              검색·답변 평가 모듈 (구현과 독립)
├─ tools/                   evaluate.py, golden_dataset_*.py (공통 골든셋 구축·검증), kind_question_set.py (종류별 질문 세트), data_pipeline/ (적재·그래프 구축·대조)
└─ docs/                    01_프로젝트 ~ 06_작업이력 문서, 평가·화면 입력 JSON
```

패키지별 파일 목록의 차이는 [아키텍처 2절](02_아키텍처/시스템_아키텍처.md#2-네-패키지-비교)을 봐요. `simple`·`simple_graph`에는 `client/`(외부 관세 조회 클라이언트)가 있고 `simple_project*`에는 `tracing.py`와 `guardrails_config/`가 있어요.

## 문서 목차

문서는 분류별 폴더에 있어요. 01~05는 현재 시스템을 설명하고, 06은 과거 이력을 보관하며, 07은 발표 자료(본판은 발표구상안)이에요. 발표 바로가기: [07. 발표자료](07_발표자료/README.md) · [발표구상안](07_발표자료/발표구상안.md)

### 01. 프로젝트

현재 프로젝트의 목적·범위·데이터 출처.

| 문서 | 내용 |
|---|---|
| [프로젝트 개발 가이드](01_프로젝트/프로젝트_개발_가이드.md) | **개발 정본.** 패키지별 변경 원칙, DB 중심 개발, SQL·Cypher 작성 표준, 검색·AI 판단 분리, 성능 평가 기준, AI 도구 작업 수칙 |
| [품목분류·사전심사 핵심 정리](01_프로젝트/품목분류_사전심사_핵심정리.md) | 처음 보는 분용. 사전심사 신청서 칸 순서대로 관세율표·갈림 질문·관세청 품목분류 고시로 무엇을 찾는지, 사전심사 제도, 출처 |
| [데이터 출처 수집방법](01_프로젝트/데이터_출처_수집방법.md) | 원천 파일의 제공 기관·이용 조건·가공 |
| [품목분류 개발범위](01_프로젝트/품목분류_개발범위.md) | 개발 방향과 업무 범위의 기준 |
| [선택식 분류 흐름 수정 가이드](01_프로젝트/선택식_분류흐름_수정가이드.md) | 규정(류 → 주 → 호)을 따라가며 사용자에게 사실만 묻는 흐름으로 바꿀 때 그대로 둘 곳·바꿀 곳·새로 만들 곳, 작업량, 선택안, 작업 순서, 위험 (2026-12-20). 선택안 1은 네 패키지에 넣어 아카이브 `main`에 병합했고(2026-12-21), 테스트 방법은 [선택식 분류 PC 테스트](04_실행가이드/선택식_분류_PC_테스트.md) |
| [프로젝트 개요](01_프로젝트/프로젝트_개요.md) | 목적, 지원 범위, 구현 버전별 특징, 기술 스택, 한계 |

### 02. 아키텍처

현재 시스템의 구조와 처리 흐름. 여러 패키지에 걸친 공통 문서는 `02_아키텍처/` 바로 아래에, 패키지 하나에만 해당하는 문서는 [패키지별 폴더](#패키지별-폴더)에 있어요.

| 문서 | 내용 |
|---|---|
| [네 패키지 비교](02_아키텍처/네_패키지_비교.md) | 공통·차이 표, 분류 정확도와 응답 시간, 선택 근거 |
| [Guardrails Verification 설계](02_아키텍처/Guardrails_Verification_설계.md) | 입력·문서·출력 안전 검사, 답변 근거 검증, 보류·차단·복구 정책 |
| [품목분류 판별 설계](02_아키텍처/품목분류_판별_설계.md) | 단품·세트·복합 판별 규칙, LLM 사실 추출, HS 후보 선정, 통칙 검색, 조건부 답변, 한계 |
| [품목분류 근거 등급 설계](02_아키텍처/품목분류_근거등급_설계.md) | 답변에 점수(%) 대신 붙이는 근거 등급의 판정 기준, 갈림 지점 표시, 화면 배지(고시 일치·고시 유사·관세율표 기준·확인 필요, 내부 값 A·B·C·보류), 사전심사 안내. 네 패키지에 구현됨 |
| [품목분류 후보 트리 설계](02_아키텍처/품목분류_후보트리_설계.md) | 지금 기본 화면인 후보 트리의 흐름, 병목 측정, 개선 단계 |
| [품목분류 계층 잠금 설계](02_아키텍처/품목분류_계층_잠금_설계.md) | 앞에서 정한 번호를 유지하는 규칙 |
| [Multi-Agent 설계](02_아키텍처/Multi-Agent_설계.md) | LangGraph `StateGraph`·공유 State, 규칙 기반 Supervisor의 배정·종료·복구, 각 Agent의 실제 구현 |
| [LangGraph 흐름도 종합](02_아키텍처/LangGraph_흐름도.md) | 네 패키지 LangGraph 비교: 대표 실행 순서 비교 그림, Supervisor 허브 구조, 차이 표, 패키지별 흐름도 문서 목록, 소스에서 뽑은 노드·Edge 수 |
| [데이터 조회 상세 설계](02_아키텍처/데이터_조회_상세설계.md) | 종합 안내: 네 패키지의 조회 위치 비교, 쿼리 색인, 갱신 절차, 읽기 전용 실측 비교(1차 통합 전 기준값), 문서 분리·초안 통합 검증 |
| [통합 쿼리 최적화 사전 분석](02_아키텍처/통합_쿼리_최적화_사전분석.md) | `simple_project`·`simple_project_graph`의 키워드·벡터·RRF·상세 조회를 SQL·Cypher 한 문장으로 통합하는 설계 방향, 환경·권한 조사, 실측 결과, 시험 계획(설계·사전 조사 기록. 구현 결과는 [통합 쿼리 전후 비교](05_평가/검색_성능_비교/통합쿼리_전후_비교.md)) |
| [전문 검색 시험 실행 계획](02_아키텍처/전문검색_시험_실행계획.md) | 시험 인덱스 권한 확인 결과, 권한·DDL·삭제 SQL 위치, Neo4j `cjk` 설계, 비교 변형·지표·판정 기준, 평가 도구 변경 이력, 승인 요청 형식 (작성만, 미실행) |
| [전문 검색 인덱스 준비 계획](02_아키텍처/전문검색_인덱스_준비계획.md) | Oracle Text·Neo4j Full-text 인덱스의 최소 권한, DDL 초안, 한국어 분석 방식 비교, 예상 용량, 삭제·복구 (계획만, 미실행) |
| [Neo4j GraphRAG 설계](02_아키텍처/Neo4j_GraphRAG_설계.md) | 독립 Neo4j 검색, 고정 Cypher, 관계 탐색(Multi-hop), M3 `rates_json` 관세율 검증, Oracle 대조 경로 |
| [Oracle RAG 설계](02_아키텍처/Oracle_RAG_설계.md) | SQL JOIN·정형 조회, 벡터·키워드(BM25)·RRF, 검색 결과와 관세율 조회의 연결 |
| [시스템 아키텍처](02_아키텍처/시스템_아키텍처.md) | 네 패키지의 역할과 실행 DB, Controller·Service·Repository·DB·외부 서비스 연결, 현재 구현과 목표 설계 |

#### 패키지별 폴더

패키지 하나에만 해당하는 설계 문서와 실행 쿼리는 `02_아키텍처/<패키지>/` 폴더에 있어요. 문서는 패키지마다 4개예요: LangGraph 요약 흐름도(대표 실행 순서), LangGraph 상세 흐름도(노드별 작업·판단 주체·분기·복구), 데이터 조회 설계(호출 구조·실행 순서 표·조회 흐름 그림·테이블), 데이터 조회 상세설계(쿼리마다 언제·목적·입력 값·원문).

| 폴더 | 구분 | LangGraph 흐름도 (요약 · 상세) | 데이터 조회 (설계 · 상세설계) | 실제 값 쿼리·결과 |
|---|---|---|---|---|
| [`simple/`](02_아키텍처/simple/) | Oracle 기본판 | [요약 흐름도](02_아키텍처/simple/simple_LangGraph_요약흐름도.md) · [상세 흐름도](02_아키텍처/simple/simple_LangGraph_상세흐름도.md) | [설계 (한눈에 보기)](02_아키텍처/simple/simple_데이터_조회_설계.md) · [상세설계 (쿼리 상세)](02_아키텍처/simple/simple_데이터_조회_상세설계.md) | [실행쿼리](02_아키텍처/simple/실행쿼리/) |
| [`simple_graph/`](02_아키텍처/simple_graph/) | Neo4j 기본판 | [요약 흐름도](02_아키텍처/simple_graph/simple_graph_LangGraph_요약흐름도.md) · [상세 흐름도](02_아키텍처/simple_graph/simple_graph_LangGraph_상세흐름도.md) | [설계 (한눈에 보기)](02_아키텍처/simple_graph/simple_graph_데이터_조회_설계.md) · [상세설계 (쿼리 상세)](02_아키텍처/simple_graph/simple_graph_데이터_조회_상세설계.md) | [실행쿼리](02_아키텍처/simple_graph/실행쿼리/) |
| [`simple_project/`](02_아키텍처/simple_project/) | Oracle 실전판 | [요약 흐름도](02_아키텍처/simple_project/simple_project_LangGraph_요약흐름도.md) · [상세 흐름도](02_아키텍처/simple_project/simple_project_LangGraph_상세흐름도.md) | [설계 (한눈에 보기)](02_아키텍처/simple_project/simple_project_데이터_조회_설계.md) · [상세설계 (쿼리 상세)](02_아키텍처/simple_project/simple_project_데이터_조회_상세설계.md) | [실행쿼리](02_아키텍처/simple_project/실행쿼리/) · [실행결과](02_아키텍처/simple_project/실행결과/) |
| [`simple_project_graph/`](02_아키텍처/simple_project_graph/) | Neo4j 실전판 | [요약 흐름도](02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) · [상세 흐름도](02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md) | [설계 (한눈에 보기)](02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_설계.md) · [상세설계 (쿼리 상세)](02_아키텍처/simple_project_graph/simple_project_graph_데이터_조회_상세설계.md) | [실행쿼리](02_아키텍처/simple_project_graph/실행쿼리/) |

### 03. 데이터베이스

현행 Oracle 물리 구조. 전환 전 설명이 함께 있는 문서는 본문의 기준 시점 안내를 따라요.

| 문서 | 내용 |
|---|---|
| [현행 DB 구조](03_데이터베이스/현행_DB_구조.md) | **여기부터.** Oracle·Neo4j 현재 관계도, 규모, 검색, 적재·복구 |
| [Oracle ERD 물리구조](03_데이터베이스/Oracle_ERD_물리구조.md) | 업무 테이블 36개, 문서·공통코드·코드 참조·수입 요건 논리 ERD, 물리 FK 0개 |
| [Oracle 논리관계 정의서](03_데이터베이스/Oracle_논리관계_정의서.md) | 물리 FK 제거 이력과 현행 논리 관계 88개(테이블 간 57 + 공통코드 참조 31), 고아 검사 및 PK 승계 |
| [Oracle 제약조건 정의서](03_데이터베이스/Oracle_제약조건_정의서.md) | 현행 PK·UNIQUE·NOT NULL과 제거된 업무용 CHECK 58개의 기존 조건식 |
| [Oracle 테이블 정의서](03_데이터베이스/Oracle_테이블_정의서.md) | 컬럼·타입·PK·UNIQUE·CHECK·인덱스·시퀀스 |
| [Oracle 현행 스키마](03_데이터베이스/Oracle_현행_스키마.md) | A-2 전환 이후의 현행 컬럼·제약·인덱스·논리 관계 |
| [Neo4j 수입 요건 그래프 설계](03_데이터베이스/Neo4j_수입요건_그래프_설계.md) | 수입 요건을 HS 번호 노드에 붙이는 노드·관계·속성 설계와 적재·검증 결과 (2026-12-23) |
| [Neo4j 표준품명 그래프 설계](03_데이터베이스/Neo4j_표준품명_그래프_설계.md) | 관세청 표준품명·규격을 HS 번호 노드에 붙이는 설계와 적재·검증·복구 (2026-12-26) |
| [Neo4j 종전공문 식별 개선 설계](03_데이터베이스/Neo4j_종전공문_식별_개선설계.md) | 해가 다른 공문이 합쳐지는 문제의 영향 범위와 새 식별 키 (적용 완료) |
| [변경고시 원문 정정과 재적재 계획](03_데이터베이스/변경고시_원문_정정_재적재_계획.md) | 파서 수정, 685건 비교, 변경 대상, 백업·적용·복구 (적용 결과 포함) |

### 04. 개발

| 문서 | 내용 |
|---|---|
| [로컬 LLM 활용](04_개발/로컬_LLM_활용.md) | 로컬 LLM 을 쓴 범위, 서버 성능, MTP 비교 상태 |
| [상세 디버그 로그](04_개발/상세_디버그_로그.md) | 막힌 이유와 모델 입출력을 남기는 개발용 로그 |
| [패키지 공통 파일 목록](04_개발/패키지_공통파일_목록.md) | 네 패키지의 같은 파일·다른 파일 비교, 복사 목록과 `scripts/sync_packages.py` 사용법 |
| [공식 서식 문서 연동](04_개발/공식서식_문서연동.md) | 상담 내용으로 사전심사 신청서(PDF·HWPX 시험용)·수입신고서(PDF) 초안을 만드는 기능, 필요한 원본, 하지 않는 일 |
| [MLflow 추적](04_개발/MLflow_추적.md) | 개발·평가용 선택 기능. 켜는 방법, 보내는 정보, 확인한 것 |

### 04. 실행가이드

실행과 신규 환경 구축 방법.

| 문서 | 내용 |
|---|---|
| [사용자 기능 안내](04_실행가이드/기능_안내.md) | 기능별 설명과 구현 상태 |
| [Oracle RAG 가이드](04_실행가이드/Oracle_RAG_가이드.md) | 적재·실행·정책·한계 등 기존 상세 안내(일부는 아래 안내 참고) |
| [Oracle 신규환경 구축절차](04_실행가이드/Oracle_신규환경_구축절차.md) | 현행 SQL 로 실행할 수 있는 단계와 이전 SQL 의 대체 |
| [선택식 분류 PC 테스트](04_실행가이드/선택식_분류_PC_테스트.md) | 네 패키지의 규정 중심 선택식 분류(규정 단계 `rule_agent`, 대화형 화면, 2026-12-21 아카이브 `main` 병합. 기본판 `e900485`, 실전판 `e5edc07`)를 시험·명령행·화면·골든셋으로 확인하는 방법 |
| [수입 요건 수집·적재 PC 실행](04_실행가이드/수입요건_수집_PC_실행.md) | 관세청 세관장확인대상물품 API 로 수입 요건을 파일로 받고(`collect_customs_confirm.py`), DDL 150~154 로 만든 `TCA_CSTM_CFRM` 4개 테이블에 적재하는(`load_customs_confirm.py`) PC 절차 (2026-12-22) |
| [종류별 질문 화면 테스트](04_실행가이드/종류별_질문_화면_테스트.md) | 네 패키지 화면에서 질문 종류를 골라 예시를 묻고 사이드바 자동 답으로 이어 가는 기능의 시험·실행·시연 순서·CLI 재현 (2026-12-21 아카이브 `main` 병합, 팀 저장소 PR #27) |
| [화면 사용법](04_실행가이드/화면_사용법.md) | 처음 보는 사람용 화면 사용 순서: 질문 넣기, 진행 상자, 후보 트리에서 고르기, 이어 묻기, 배지, 신청서 초안 (2026-12-26 갱신, `simple_project_graph` 기준) |

### 05. 평가

평가 방법, 질문 세트, 실행 검증 결과(실행 시점의 기록).

| 문서 | 내용 |
|---|---|
| [평가 현황](05_평가/평가_현황.md) | **여기부터.** 골든셋·지표·결과 위치·한계 |
| [Simple 기준모델](05_평가/Simple_기준모델.md) | 기본판 `simple`의 기능·검색·검증·제한 |
| [개선전 실행결과](05_평가/개선전_실행결과.md) | 질문·답변 개선 전 코드의 실제 답변 |
| [발표 대표답변 검증](05_평가/발표_대표답변_검증.md) | 대표 11개의 답변 전문과 질문별 판정 |
| [발표 대표질문](05_평가/발표_대표질문.md) | 대표 질문 11개, 기대 답변·원문 위치·관세율 |
| [발표 최종질문 실행검증](05_평가/발표_최종질문_실행검증.md) | 답변, 검색 근거, 관세율 SQL 결과 |
| [검색 성능 비교](05_평가/검색_성능_비교/README.md) | 최적화 전 기준성능(BM25·프록시 벡터·RRF·DB 호출·시간), 통합 쿼리 전후 비교 |
| [공통 골든셋](05_평가/골든셋/README.md) | 네 패키지 공통 골든셋 구축 도구·설계·정답 검증 결과. 문항 8유형 60개 목표, 정답은 Oracle·Neo4j에서 계산 |
| [ATaR 단계별 골든셋 v2](05_평가/골든셋/ATaR_단계별_v2/ATaR_단계별_골든셋_v2_요약.md) | 영국 HMRC 사전 관세 결정(OGL v3.0)의 물품 설명을 한국어로 옮긴 단계별 질문 90건(일반 36·Multi-hop 36·근거부족 18, 세율 질문 30). 정답은 HSK 2026·관세율 자료·관세청 품목분류 고시. AI 검토 완료, 사람 검토 예정. 네 패키지 화면의 예시 질문이 이 파일을 읽어요 (2026-12-22) |
| [ATaR 단계별 골든셋 초안](05_평가/골든셋/ATaR_단계별_초안/ATaR_단계별_골든셋_초안_요약.md) | 처음 만든 20건 초안(2026-12-22). v2 에 같은 ID 로 다시 들어 있어요 |
| [종류별 질문 세트](05_평가/종류별_질문세트/README.md) | 2026-12-21 Oracle 스냅샷으로 정답을 계산한 7종 72문항(단답형·연속형 대화·사례 없는 호·류 갈림·개념·분류+관세율·실사용 대화), 결정 상태·데이터 사용 조건 처리 방침, 네 화면의 종류별 예시·자동 답 (사람 검토 전, 평가 미실행) |
| [평가 검증결과](05_평가/평가_검증결과.md) | 실측·계산값·추정·미검증 구분, Oracle 대조 결과, 실제 API 검증 기록 |
| [공식 서식 모음](08_공식서식/README.md) | 관세청 수입신고서·사전심사 신청서의 출처와 받는 주소, 항목 분석 (원본 파일은 저장소에 없음) |
| [평가 질문세트](05_평가/평가_질문세트.md) | 질문 40개와 예상 탐색 경로 |
| [화면예시 질문 검증](05_평가/화면예시_질문_검증.md) | 질문·답변 전문, 기대 답변, 근거, 제외 사유 |
| [화면 점검 세트](05_평가/화면_점검_세트.md) | 화면을 고칠 때마다 `simple_project_graph` 화면에서 끝까지 눌러 볼 골든셋 v2 11문항, 점검 방법·멈춤 기준·점검표, 알려진 문제·이력 (2026-12-23) |
| [평가 리포트](05_평가/발표용_평가_요약.md) | **학원 제출용.** 평가 범위, 검색 경로, 기준선, RAGAS, Guardrails, 디버깅, 한계를 한 장에 모음 |
| [M7 실행 증빙과 디버깅 보고서](05_평가/M7_Langfuse_실행증빙.md) | **학원 제출용.** Langfuse Trace 증빙과 디버깅 사례 8건 |
| [트리 상담 회차별 결과](05_평가/트리상담_회차별_결과.md) | 후보 트리 상담을 고치며 잰 1~10회차와 네 패키지 최종 비교 |
| [트리 상담 골든셋](05_평가/골든셋/트리상담_골든셋/README.md) | 짧은 첫 질문으로 시작하는 90문항, 조정용·확인용 구분 |
| [정답 노출 검증](05_평가/골든셋/골든셋_정답노출_검증.md) | 첫 평가기에 정답이 섞인 문제와 결과를 읽는 법 |
| [문서 검사 오탐 비교](05_평가/Guardrails_문서검사_오탐_비교.md) | 정상 자료와 공격 자료를 함께 비교한 결과 |
| [분류 단계 변경 시험기록](05_평가/분류단계_변경_시험기록.md) | 분류 단계·상태 구조를 바꾸기 전후의 시험 |
| [가드레일 점검 세트](05_평가/가드레일_점검_세트.md) | `simple_project_graph` NeMo Guardrails 비교용 정상 4·무관 3·위험 4 질문과 기대 레일·결과 칸, 발표 차단 시연 후보, PROGRESS M6 체크 기준 |

### 06. 작업이력

**과거 기록.** 당시 시점의 설계·작업·검증이며 현재 시스템 설명이 아니에요.

| 문서 | 내용 |
|---|---|
| [개발 이력](06_작업이력/개발_이력.md) | 주요 기술 변화와 이전·현재 구조의 차이 |

#### DB 백업 검증

| 문서 | 내용 |
|---|---|
| [20261213 Oracle DDL 스냅샷](06_작업이력/DB_백업_검증/20261213_Oracle_DDL_스냅샷.md) | Oracle DDL·카탈로그 스냅샷 (2026-12-13) |
| [20261214 Oracle A2 전환결과](06_작업이력/DB_백업_검증/20261214_Oracle_A2_전환결과.md) | A-2 영역 구조 전환 결과 |
| [20261214 Oracle DDL 스냅샷](06_작업이력/DB_백업_검증/20261214_Oracle_DDL_스냅샷.md) | Oracle DDL 스냅샷 (2026-12-14, 원문 한글이 깨진 상태로 보존) |
| [20261214 Oracle 컬럼순서 계획](06_작업이력/DB_백업_검증/20261214_Oracle_컬럼순서_계획.md) | 업무 테이블 컬럼 배치 변경 계획 |
| [20261214 Oracle 컬럼순서 표준화 결과](06_작업이력/DB_백업_검증/20261214_Oracle_컬럼순서_표준화_결과.md) | 컬럼 배치 표준화 결과와 검증 |

#### DB표준화

| 문서 | 내용 |
|---|---|
| [Oracle DB표준 적용결과](06_작업이력/DB표준화/Oracle_DB표준_적용결과.md) | 업무 테이블·컬럼·제약 이름과 문자열 타입 표준 적용 |
| [Oracle 공통코드 명명정비 결과](06_작업이력/DB표준화/Oracle_공통코드_명명정비_결과.md) | 그룹·상세 PK 승계, 코멘트 및 업무 테이블 31개 현황 |
| [Oracle 물리FK 제거 결과](06_작업이력/DB표준화/Oracle_물리FK_제거_결과.md) | 운영 DB 변경 범위와 전체 업무 테이블 검증 |
| [Oracle 업무일자 표준 적용결과](06_작업이력/DB표준화/Oracle_업무일자_표준_적용결과.md) | 업무 일자와 기간 변경 및 검증 |
| [Oracle 유효시간 컬럼표준 결과](06_작업이력/DB표준화/Oracle_유효시간_컬럼표준_결과.md) | 26개 컬럼 이름 변경, 공통코드 시작일, 검증·원복 |
| [Oracle 제약조건 단순화 결과](06_작업이력/DB표준화/Oracle_제약조건_단순화_결과.md) | 운영 변경, 데이터 보존 및 논리 관계 검증 |
| [Oracle 채번표준화 조사 실행](06_작업이력/DB표준화/Oracle_채번표준화_조사_실행.md) | PK·공통 채번 함수 표준화 조사, 실행 결과, DB 구조 동결 |

#### 검증

| 문서 | 내용 |
|---|---|
| [Simple 변경범위 회귀테스트](06_작업이력/검증/Simple_변경범위_회귀테스트.md) | `simple` 변경 범위, 회귀 테스트, 커밋 구분 |
| [Simple 유효기간 고지 개선결과](06_작업이력/검증/Simple_유효기간_고지_개선결과.md) | 관세율 기준일·유효기간 고지 개선 |
| [Simple 현행DB 복구결과](06_작업이력/검증/Simple_현행DB_복구결과.md) | 현행 Oracle 구조에 맞춘 `simple` 복구 |
| [재개발 대상 목록](06_작업이력/검증/재개발_대상_목록.md) | 현행 DB 와 이름이 다른 코드, 재사용 후보 |

#### 구조개선

| 문서 | 내용 |
|---|---|
| [Oracle RAW컬럼 정리결과](06_작업이력/구조개선/Oracle_RAW컬럼_정리결과.md) | `RATE_KIND_RAW` 제거 (컬럼 475→474), 검증과 생략 항목 |
| [Oracle 공통코드 정렬순번 유효기간 결과](06_작업이력/구조개선/Oracle_공통코드_정렬순번_유효기간_결과.md) | 그룹·상세 구조 변경, 검증 결과, 보존 테이블 |
| [Oracle 관세영역 이력키 기간분리 결과](06_작업이력/구조개선/Oracle_관세영역_이력키_기간분리_결과.md) | 관세 영역 관계의 기간과 이력 키 분리 |
| [Oracle 문서위치 단순화 검토](06_작업이력/구조개선/Oracle_문서위치_단순화_검토.md) | 문서 위치 테이블의 유지 근거와 중복 제거 후보 |
| [Oracle 문서위치 컬럼경량화 결과](06_작업이력/구조개선/Oracle_문서위치_컬럼경량화_결과.md) | 문서 위치 카탈로그의 적용 구조와 검증 |
| [Oracle 보존테이블 정리결과 20261214](06_작업이력/구조개선/Oracle_보존테이블_정리결과_20261214.md) | 지정한 TEMP 테이블 검증 후 정리 |
| [Oracle 청크PK 단순화 결과](06_작업이력/구조개선/Oracle_청크PK_단순화_결과.md) | 정책 키 제거, 기존 임베딩 생성 정책 및 데이터 보존 검증 |

#### 데이터적재

| 문서 | 내용 |
|---|---|
| [Oracle 고전청크 임베딩 적재결과](06_작업이력/데이터적재/Oracle_고전청크_임베딩_적재결과.md) | 고전 청크 853건·임베딩 적재와 원문 검증 |
| [Oracle 공통코드 등록결과](06_작업이력/데이터적재/Oracle_공통코드_등록결과.md) | 그룹 31·상세 312, 논리 관계 88개, 검증·원복 |
| [Oracle 국가 관세영역 관계 반영결과](06_작업이력/데이터적재/Oracle_국가_관세영역_관계_반영결과.md) | 관세 영역 구성 관계의 공식 근거와 적재 |
| [Oracle 전략물자 무역규제 적재결과](06_작업이력/데이터적재/Oracle_전략물자_무역규제_적재결과.md) | 전략물자 연계·무역규제 공식 자료 적재 |
| [Oracle 표준품명 적재결과](06_작업이력/데이터적재/Oracle_표준품명_적재결과.md) | 관세청 표준품명·규격 수집과 적재 |

#### 마이그레이션

| 문서 | 내용 |
|---|---|
| [Oracle 이중청킹 이관결과](06_작업이력/마이그레이션/Oracle_이중청킹_이관결과.md) | 이중 청킹 구조 이관과 기존 청크 보존 |
| [문서판본 제거 실행결과](06_작업이력/마이그레이션/문서판본_제거_실행결과.md) | Oracle 문서 버전 관리 제거 실행 결과 |
| [문서판본 제거 영향분석](06_작업이력/마이그레이션/문서판본_제거_영향분석.md) | Oracle 실측 데이터·기간 품질·기존 소스 영향 조사 |
| [문서판본 제거 이관계획](06_작업이력/마이그레이션/문서판본_제거_이관계획.md) | 실DB 구조 재확인, TO-BE 물리 모델, 승인 대기 SQL·백업·검증·복구 절차 |

#### 설계

| 문서 | 내용 |
|---|---|
| [Neo4j 초기 그래프 설계](06_작업이력/설계/Neo4j_초기_그래프_설계.md) | 노드·관계·키, Oracle 추출 SQL, 적재 Cypher, Multi-hop 예시, 검증 쿼리 (설계안, 적재 전) |
| [RAG GraphRAG 검색근거 설계](06_작업이력/설계/RAG_GraphRAG_검색근거_설계.md) | 원문 저장 구조, SQL·RAG·GraphRAG 처리 경로, 근거 추적 |
| [TC모델 구현기록](06_작업이력/설계/TC모델_구현기록.md) | 2026-12-10 구현 기록. 그 DB 모델은 제거돼 지금은 실행할 수 없음 |
| [업무개체 테이블 설계](06_작업이력/설계/업무개체_테이블_설계.md) | 27개 테이블 구성, 품목분류 결정·관세율 모델 |
| [원천데이터 분석](06_작업이력/설계/원천데이터_분석.md) | 보유 자료, 품목분류 결정 원천의 이용 조건·추출 가능성·세율 연결, 통칙·주 확보 |

Oracle 표준 적용 매핑과 실행 지시문은 내부 작업 계획 문서이며 이 폴더에 포함되지 않아요.

평가·화면이 직접 읽는 파일은 `docs/` 바로 아래에 둬요: [QUESTION_SET.json](QUESTION_SET.json), [QUESTION_SET_E1.json](QUESTION_SET_E1.json), [MODEL_ANSWERS.json](MODEL_ANSWERS.json), [SCREEN_EXAMPLES.json](SCREEN_EXAMPLES.json), [SCREEN_QUESTION_KINDS.json](SCREEN_QUESTION_KINDS.json)(종류별 예시 질문, `tools/kind_question_set.py` 가 작성). `QUESTION_SET.json` 의 `actual_answer` 에 적힌 `FINAL_QUESTIONS_RUN.md`·`PRESENTATION_ANSWERS.md` 는 각각 [발표 최종질문 실행검증](05_평가/발표_최종질문_실행검증.md)·[발표 대표답변 검증](05_평가/발표_대표답변_검증.md)이에요(평가 데이터는 바꾸지 않았어요).

### 07. 발표자료

발표구상안(본판)과 근거 자료. PPT는 구상안 확정 후 만들어요.

| 문서 | 내용 |
|---|---|
| [07. 발표자료 README](07_발표자료/README.md) | 폴더 안내와 작성 원칙 |
| [발표구상안](07_발표자료/발표구상안.md) | **본판.** 22장 PPT 제작용 원고: 장별 화면 문구·배치·발표 메모·근거 (2026-12-23) |
| [이전 발표 구성안](07_발표자료/발표_구성안_이전.md) | 이전 14장 검토용 구성안. 내용은 본판에 옮겼어요 |
| [분류 근거: 관세율표와 분류 고시](07_발표자료/분류근거_관세율표와_분류고시.md) | 화면의 [관세청 품목분류 고시]/[관세율표] 근거 표시가 무엇을 뜻하는지, 전문가도 갈리는 사례 (2026-12-22) |
| [골든셋 질문을 만든 방법](07_발표자료/골든셋_질문_만든_방법.md) | 한국 공개 질문 자료가 없어 영국 HMRC 결정을 한국어 질문으로 바꾼 과정과 출처 표기 (2026-12-22) |
| [자료조사: 품목분류 추징 사례](07_발표자료/자료조사_품목분류_추징사례.md) | 한국 추징·분쟁 사례 기사와 링크, 품목분류 사전심사, AI 주의점 |

## 권장 읽기와 소스 분석 순서

문서는 위에서 아래로 읽으면 전체에서 세부로 내려가도록 이어져 있어요.

1. [프로젝트 개요](01_프로젝트/프로젝트_개요.md) → [아키텍처](02_아키텍처/시스템_아키텍처.md): 무엇을 하는지, 어떤 계층으로 이어지는지.
2. [LangGraph 흐름도](02_아키텍처/LangGraph_흐름도.md) → [Multi-Agent 설계](02_아키텍처/Multi-Agent_설계.md): 질문 한 건이 Agent를 거쳐 가는 과정(그림 먼저, 규칙·State는 다음).
3. [RAG 설계](02_아키텍처/Oracle_RAG_설계.md) → [GraphRAG 설계](02_아키텍처/Neo4j_GraphRAG_설계.md): 검색 알고리즘과 데이터 조회의 차이.
4. [Guardrails 설계](02_아키텍처/Guardrails_Verification_설계.md) → [평가 현황](05_평가/평가_현황.md) → [개발 이력](06_작업이력/개발_이력.md): 안전·검증, 측정 결과와 한계, 변천.

소스는 기능이 가장 많은 `simple_project_graph`부터 같은 순서로 읽는 것을 권해요(대응하는 `simple_project`와 비교하면 Oracle 쪽 차이를 알 수 있어요).

| 순서 | 소스 | 볼 것 |
|---|---|---|
| 1 | [`main.py`](../simple_project_graph/main.py) → [`trade_graph_controller.py`](../simple_project_graph/controller/trade_graph_controller.py) | 진입점, 자원 생성, 질문 실행 |
| 2 | [`trade_workflow_service.py`](../simple_project_graph/service/trade_workflow_service.py) | `StateGraph` 구성과 Agent 노드 |
| 3 | [`trade_supervisor_service.py`](../simple_project_graph/service/trade_supervisor_service.py) | `decide`, `after_verification`의 규칙 |
| 4 | [`agent_state_model.py`](../simple_project_graph/model/agent_state_model.py) | 공유 State(`TradeState`) 키 |
| 5 | [`trade_planner_service.py`](../simple_project_graph/service/trade_planner_service.py), [`question_analysis_service.py`](../simple_project_graph/service/question_analysis_service.py) | 질문 분석과 실행 계획 |
| 6 | [`trade_search_service.py`](../simple_project_graph/service/trade_search_service.py), [`trade_graph_search_service.py`](../simple_project_graph/service/trade_graph_search_service.py) | 벡터·BM25·RRF, 그래프 탐색 |
| 7 | [`trade_repository.py`](../simple_project_graph/repository/trade_repository.py), [`trade_repository.cypher`](../simple_project_graph/repository/trade_repository.cypher) | 고정 Cypher, 관세율 `rates_for` |
| 8 | [`trade_answer_service.py`](../simple_project_graph/service/trade_answer_service.py), [`trade_verification_service.py`](../simple_project_graph/service/trade_verification_service.py), [`trade_guard_service.py`](../simple_project_graph/service/trade_guard_service.py) | 답변 생성, 근거 검증, 안전 검사 |

> **기존 문서와 현재 구조가 다른 곳.** [Oracle_RAG_가이드.md](04_실행가이드/Oracle_RAG_가이드.md) 1.2·1.3절 일부와 7.2·7.5절의 `trade_graph_repository.*` 경로, 그리고 [Neo4j_초기_그래프_설계.md](06_작업이력/설계/Neo4j_초기_그래프_설계.md)(세율·원문·벡터를 싣지 않던 2026-12-16 설계)는 그래프 패키지를 Neo4j 단독으로 전환하기 전(2026-12-18 이전)의 설명이에요. 현재 구조는 위 [GraphRAG 설계](02_아키텍처/Neo4j_GraphRAG_설계.md)와 소스(`repository/trade_repository.py`·`trade_repository.cypher`)를 따라요. 기존 문서는 바꾸지 않았어요.

## 설치와 실행

Python 3.12 이상과 `uv` 가 필요해요. 프로젝트 루트에서 `uv sync --locked`로 환경을 만들어요. `.env`와 Oracle Wallet은 Git에 넣지 않으며 프로젝트 안으로 복사하지 않아요. DB 에 데이터가 없는 새 환경에서는 화면이 답하지 못해요([Oracle 신규환경 구축절차](04_실행가이드/Oracle_신규환경_구축절차.md)).

### 환경변수 (`.env`)

| 변수 | 필요한 곳 | 뜻 |
|---|---|---|
| `OPENAI_API_KEY` | 네 패키지 | 답변·임베딩·안전 검사 |
| `ORACLE_USER`·`ORACLE_PASSWORD`·`ORACLE_DSN`·`ORACLE_WALLET_LOCATION`·`ORACLE_WALLET_PASSWORD` | `simple`, `simple_project` | 읽기 전용 Oracle 접속 |
| `NEO4J_*` 또는 `TRADE_NEO4J_*` (`URI`·`USERNAME`·`PASSWORD`·`DATABASE`) | `simple_graph`, `simple_project_graph` | Neo4j 접속 (Oracle 불필요) |
| `HYEMI_API_KEY`·`HYEMI_BASE_URL`·`HYEMI_MODEL` | 선택 | 로컬 LLM ([로컬 LLM 활용](04_개발/로컬_LLM_활용.md)) |
| `TRADE_MLFLOW_ENABLED`·`MLFLOW_TRACKING_URI`·`MLFLOW_TRACKING_TOKEN`·`MLFLOW_UI_URL`·`MLFLOW_EXPERIMENT_NAME` | 선택 | [MLflow 추적](04_개발/MLflow_추적.md) |
| `LANGFUSE_TRACING_ENABLED` | 선택 | Cloud 사용량 제한으로 지금은 `false` |
| `TRADE_DETAIL_LOG` | 선택 | `1` 이면 [상세 디버그 로그](04_개발/상세_디버그_로그.md) |
| `TRADE_RULE_NAVIGATION` | 선택 | `0` 이면 규정 단계를 꺼요 (기본 켬) |
| `TRADE_FORM_DIR` | 선택 | [공식 서식](08_공식서식/README.md) 원본 폴더 |

### 실행

```bash
# 질문 한 건 실행 (<패키지>: simple, simple_project, simple_graph, simple_project_graph)
uv run python -m trade_compliance_assistant.<패키지>.main "330499 를 한국으로 수입하면 관세율은?"
uv run python -m trade_compliance_assistant.<패키지>.main "질문" --search-only   # 답변 생성 없이 검색만

# 화면
uv run streamlit run src/trade_compliance_assistant/<패키지>/view/streamlit_app.py
```

### 화면 사용 순서

1. 물품을 설명하거나 관세율·절차를 물어요.
2. 후보 트리를 펼쳐 비교하고, 아래 입력창에 사실을 더 알려 주거나 차이를 물어요.
3. 번호를 고르고 `이 번호로 정리하기`를 눌러 검토 결과·세율·수입 요건을 확인해요.
4. 같은 입력창에서 이어 묻고, 필요하면 공식 서식 초안을 내려받아요.

상세는 [화면 사용법](04_실행가이드/화면_사용법.md)에 있어요.

- 질문 한 건마다 OpenAI API 호출 비용이 들어요(검색 전용에서도 질문 분석·안전 검사·임베딩은 호출해요). 평가·검증의 유료 호출 규모는 [평가](05_평가/평가_검증결과.md)를 봐요.
- `--verbose`(SQL 로그 출력)는 `simple`·`simple_graph`에 있어요. 요청 로그는 `logs/trade_compliance_assistant/<패키지>/<날짜>/`에 `REQUEST_ID`로 연결되어 쌓이며 Git에서 제외돼요.
- 위 실행 명령과 필요 설정은 각 패키지 `main.py`·`config.py`와 [Oracle_RAG_가이드 7.1절](04_실행가이드/Oracle_RAG_가이드.md)의 안내를 확인한 것이며, 이 문서를 쓰면서 실행하지는 않았어요.

## 평가와 모니터링

- 평가 방법·골든셋·결과: [평가 현황](05_평가/평가_현황.md). 유료 실행기는 `--execute`(또는 `--run`)를 줘야 실제로 호출해요.
- 실행 로그: `logs/trade_compliance_assistant/<패키지>/<날짜>/` 의 `performance.log`, `trace.jsonl`, 재현용 SQL·Cypher.
- 추적: [MLflow](04_개발/MLflow_추적.md)(선택). [Langfuse 증빙](05_평가/M7_Langfuse_실행증빙.md)은 당시 기록이에요.

## 데이터 출처와 이용 조건

출처 목록·이용 조건·가공 방법은 [데이터 출처 수집방법](01_프로젝트/데이터_출처_수집방법.md)에 있고, 화면의 "데이터 출처·이용 조건" 칸과 `main --sources` 에서도 볼 수 있어요.

## 한계와 다음 과제

- 한국 수입만 지원해요. 결과는 법적 효력이 없어요.
- 여러 물품·세트+복합 물품에서 정답 후보를 놓치는 일이 많고, 틀린 번호를 `맞음`이라고 하는 경우가 남아 있어요.
- 골든셋 정답의 사람 검토, OpenAI 답변 모델의 넓은 측정, MTP 전후 서비스 비교가 남아 있어요.
- 벡터 단독·하이브리드 [검색 비교](05_평가/검색_성능_비교/벡터_하이브리드_비교.md)와 최종 코드 [20회차 회귀](05_평가/트리상담_회차별_결과.md)는 2026-12-26 에 쟀어요. 정답 번호를 골랐을 때 `맞음` 판정이 낮은 것(1/9)은 남은 과제예요.
- 화면 설명은 소스와 대조했고, 문서를 쓰며 화면을 다시 실행하지는 않았어요.

문서 기준: 처음 쓴 기준은 `main` 커밋 `960ada7`(2026-12-18)이에요. 평가 문서, 후보 트리, 아래 상태 요약은 `a069978`(2026-12-25)까지, 이 갱신에서 `3a8215ab`(2026-12-26)까지 반영했어요.

## 현재 상태 요약

**지금 동작 (2026-12-26, `3a8215ab`)**

> 분류 계층 조회 개선은 `3a8215ab` 에 반영됐어요: 5·7~9자리 중간 분류가 트리·번호 검토·물품 설명에 나오고, 결과 카드 맨 위에 분류 경로와 `다시 고르기`가 있어요([후보 트리 설계 10차](02_아키텍처/품목분류_후보트리_설계.md), [측정](05_평가/평가_현황.md#41-계층-조회-개선-확인-2026-12-26-3a8215ab)). 90문항 정확도는 다시 재지 않았어요.

- 물품 하나의 번호는 후보 트리에서만 골라요. 번호를 고른 뒤에도 같은 입력창에서 이어 물어요. 세트·비교 물품은 트리 없이 답변과 글 안내로 이어져요.
- 뜻이 불분명한 말은 되묻고, 물품 없는 FTA·절차 질문에는 고정 안내를 내요. 다른 나라 FTA를 물으면 한미 FTA만 지원한다고 알려요.
- 물품 설명 자동 작성, 상세 정보·공식 서식 팝업, 수입 요건·표준품명 조회가 들어갔어요.
- 추적은 MLflow(선택)예요. 평가 결과는 왼쪽 메뉴의 `실험 및 평가 결과`에서 봐요.

**구현 이력** (아래 날짜의 설명 가운데 갈림 질문·화면 구성은 그 뒤에 바뀐 것이 있어요)

- 구현됨: 네 패키지의 Multi-Agent 실행, Oracle RAG, 독립 Neo4j GraphRAG(`simple_graph`, `simple_project_graph`), 한국 관세율 정형 조회, Guardrails·Verification(실전판).
- 기본판 `simple`·`simple_graph`의 규정 중심 선택식 분류(2026-12-21, `e900485`): 규정 단계 `rule_agent`(류 → 부·류의 주 → 호, 갈림 질문, 근거 등급 배지 고시 일치·고시 유사·관세율표 기준·확인 필요)와 대화형 화면(이어서 답하기, 확인된 사실 사이드바). 기본 켬이며 `TRADE_RULE_NAVIGATION=0`이면 예전 기준 경로로 돌아요. 확인 방법은 [선택식 분류 PC 테스트](04_실행가이드/선택식_분류_PC_테스트.md).
- 실전판 `simple_project`·`simple_project_graph`에도 같은 선택식 분류를 옮겼어요(2026-12-21, `e5edc07`). 차이: `rule_agent`가 HS 후보까지 만들고 `data_agent`는 그대로 쓴다, 다시 검색할 때 규정 경로를 다시 쓴다, 근거 등급 A(유효한 관세청 품목분류 고시)는 검증이 "근거와 일치"이고 출력 검사를 통과할 때만 남고 보류·차단이면 배지는 보류예요. 실행 경로·검증 판정은 화면의 "자세히 보기" 안에 있어요.
- 실제 확인: Oracle와 Neo4j의 읽기 전용 일치 대조, 그래프 두 패키지의 실제 API 실행 기록([평가](05_평가/평가_검증결과.md)).
- 미구현 또는 미검증: Oracle 보조 조회와 고급 RAG 기법(`advanced_search_service.py`)은 미구현·미연결, 외국 관세율 미지원, 같은 조건의 RAG 대 GraphRAG 비교 평가·응답 시간 반복 측정·Guardrails 정확도는 미검증이에요.
- 2026-12-22 화면 구성(아카이브 `9ab4ae0`, 팀 PR #27): 네 패키지가 같은 화면과 같은 규정 단계를 써요. 후보마다 근거 출처 줄([관세청 품목분류 고시] 초록, [관세율표] 회색), 6자리만 정해지면 `8482.10-□□□□ · 세번 N개` 와 10자리 고르기 질문, 6자리 질문, 다 정해지면 마무리 카드(검증 보류면 주의 칸), 단계별 진행 상자, 세율 칸 `번호: 세율`, 수입 요건 줄. 규정 단계는 정해진 류를 다시 묻지 않고, 앞 답과 다른 답은 이번 답을 따라요. 예시 질문은 골든셋 v2 90건. `simple`·`simple_graph` 화면에서 소개 카드·발표용 대표 질문 버튼·나라별 관세율 비교 표는 빠졌어요. LangGraph 노드·간선·종료 조건은 그대로예요([LangGraph 흐름도](02_아키텍처/LangGraph_흐름도.md)).
- 2026-12-24 분류 단계·상태 구조: 번호를 직접 고르는 질문을 없애고 물품 사실만 물어요. 류 → 주 → 호 → 소호 → 세번을 구성품마다 상태로 관리하고, 조건 확인과 검증을 모두 통과한 때만 `✓ 최종 제안`을 보여요([설계](02_아키텍처/품목분류_단계_상태_설계.md), [시험 기록](05_평가/분류단계_변경_시험기록.md)). 실제 모델로는 아직 확인하지 않았어요.
- 2026-12-25 후보 트리: 네 패키지에서 기본으로 켜졌어요. 후보를 펼쳐 보고 물어보며 하나를 골라 최종 검토를 받아요. 네 패키지를 확인용 10문항으로 비교했고(15~18회차), 90문항은 `simple_project_graph`만 쟀어요(19회차) ([설계](02_아키텍처/품목분류_후보트리_설계.md), [결과](05_평가/트리상담_회차별_결과.md)).
- 2026-12-25 신청서 초안: 네 패키지에서 고른 번호와 상담 내용을 공식 서식 초안에 채워요. `simple_project_graph` 화면에서 PDF·HWPX 내려받기까지 확인했고(2026-12-26), HWPX 를 한글에서 여는 것은 확인 전이에요([문서 연동](04_개발/공식서식_문서연동.md)).
- 관세 직접 질의 정형 답변(L2)은 `960ada7`에서 실전판 두 패키지에 반영되었어요. 이 커밋 기준의 실제 API 재검증은 하지 않았어요.

## 적용 이력 참고

Oracle 설계 문서의 내용은 2026-12-11 에 Oracle 에 적용했습니다 (`database/oracle/trade_compliance_assistant/10 → 11 → 09`).
설계 문서의 "설계안", "아직 실행하지 않았다"는 표현은 적용 전 시점의 것이에요. 적용 결과는 [가이드 4절](04_실행가이드/Oracle_RAG_가이드.md)에 있어요.
그래프 전용 Oracle 테이블 5개는 2026-12-11 에 삭제했어요. 그래프(GraphRAG)는 Neo4j 적재 때 Oracle 업무 테이블에서 만들며 아직 구현하지 않았어요. **(2026-12-18 갱신: 이후 Neo4j M3 그래프로 구현·적재했어요. 현재 구조는 [GraphRAG 설계](02_아키텍처/Neo4j_GraphRAG_설계.md)를 따라요.)**

이중 청킹 적용 결과는 [Oracle 이관 결과](06_작업이력/마이그레이션/Oracle_이중청킹_이관결과.md)를 참조해요.

문서 위치 테이블의 유지 근거와 중복 제거 후보는 [Oracle 문서 위치 단순화 검토](06_작업이력/구조개선/Oracle_문서위치_단순화_검토.md)에 기록했어요.

문서 위치 카탈로그의 적용 구조와 검증은 [Oracle 경량화 결과](06_작업이력/구조개선/Oracle_문서위치_컬럼경량화_결과.md)를 참조해요.

관세 영역 구성 관계의 공식 근거와 적재는 [Oracle 적용 결과](06_작업이력/데이터적재/Oracle_국가_관세영역_관계_반영결과.md)를 참조해요.

관세 영역 관계의 기간과 이력 키 분리는 [Oracle 적용 결과](06_작업이력/구조개선/Oracle_관세영역_이력키_기간분리_결과.md)를 참조해요.

## 미해결 과제 (2026-12-15)

- **신규 환경 시드 91·99·100번 (대체 SQL 작성, 미실행):** 현행 절차는 [구축 절차](04_실행가이드/Oracle_신규환경_구축절차.md) 에 정리했고 99번의 대체인 117번과 60번의 대체인 123번을 만들었어요. 데이터 적재 프로그램이 현행 스키마와 맞지 않는 문제는 남아 있어요.
- (원래 기록) `database/oracle/trade_compliance_assistant/` 의 91·99·100번 SQL 은 이전 테이블 이름(`TCA_CUSTOMS_TERRITORY_COUNTRY` 등)을 참조해 현행 스키마에서 실행되지 않아요(ORA-00942). 같은 폴더 README 는 신규 환경에서 99번을 쓰라고 안내하지만 지금은 맞지 않아요. 현행 이름의 시드와 안내 정정이 필요해요. 과제 Q5 (별도 보관 자료, 이 저장소에 없음)
- 그 밖의 유효기간 데이터 품질 과제 Q1~Q4 도 같은 문서에 있어요.

- [Oracle_채번표준화_조사_실행.md](06_작업이력/DB표준화/Oracle_채번표준화_조사_실행.md): PK·공통 채번 함수 표준화 조사, 실행 결과, DB 구조 동결 (2026-12-15)
