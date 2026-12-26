# 현행 DB 구조 (Oracle · Neo4j)

> **발표용 요약**이에요. 2026-12-26 에 실물과 대조했어요: Oracle 업무 테이블 36개, Neo4j 무역 노드 90,281개·관계 275,537개(관계 종류 27개). 전체 구조는 [테이블 정의서](Oracle_테이블_정의서.md) · [ERD](Oracle_ERD_물리구조.md) · [Neo4j 현행 그래프 모델(전체)](Neo4j_현행_그래프_모델.md).

두 DB 의 현재 구조를 한 장에 모은 안내예요. 컬럼과 제약의 정의는 각 상세 문서가 기준이에요.

- 최종 갱신: 2026-12-26. 관계는 `main` `3a8215ab` 의 SQL·Cypher·적재 도구와 대조했어요. 규모는 표에 적은 날짜의 **기록값**이고 이 문서를 쓰며 DB 에 접속하지 않았어요.
- 문서 목차: [README](../README.md) · [Oracle 테이블 정의서](Oracle_테이블_정의서.md) · [Oracle ERD](Oracle_ERD_물리구조.md) · [Neo4j GraphRAG 설계](../02_아키텍처/Neo4j_GraphRAG_설계.md)

## 1. 역할

| DB | 쓰는 패키지 | 역할 |
|---|---|---|
| Oracle 23ai | `simple`, `simple_project` | 관계형 조회(SQL JOIN)와 Vector Search. 그래프 적재의 원본 |
| Neo4j (AuraDB) | `simple_graph`, `simple_project_graph` | 노드·관계 탐색과 벡터 인덱스. 질의 실행 중 Oracle 에 접속하지 않아요 |

질문에 답하는 동안에는 두 DB 모두 읽기만 해요.

## 2. Oracle 주요 관계

업무 테이블 36개, 컬럼 547개, 물리 FK 0개예요. 논리 관계는 2026-12-15 목록 88개에 수입 요건·사용 정책의 8개가 더 있어요([ERD](Oracle_ERD_물리구조.md), [논리관계 정의서](Oracle_논리관계_정의서.md)). 아래는 질의에 쓰는 묶음만 그린 논리 관계예요.

```mermaid
erDiagram
    TCA_CLSF_DCSN ||--o{ TCA_CLSF_DCSN_ITEM : "결정 품목"
    TCA_CLSF_DCSN ||--o{ TCA_CLSF_DCSN_EVD : "근거 위치"
    TCA_HS_EDITION ||--o{ TCA_HS_CD : "판본"
    TCA_HS_CD ||--o{ TCA_CSTM_CFRM_LINK : "수입 요건 연결"
    TCA_CSTM_CFRM ||--o{ TCA_CSTM_CFRM_LINK : "확인 기준"
    TCA_HS_CD ||--o{ TCA_STANDARD_ITEM_NM : "표준품명"
    TCA_STANDARD_ITEM_NM ||--o{ TCA_STANDARD_ITEM_SPEC : "필수 규격"
    TCA_TARIFF_ENTRY ||--o{ TCA_TARIFF_COMPONENT : "세율 구성"
    TCA_DOC ||--o{ TCA_DOC_LOC : "조문 위치"
    TCA_DOC ||--o{ TCA_DOC_SEM_CHUNK : "검색 청크"
```

| 자료 | 규모 (기록일) |
|---|---|
| 품목분류 결정 / 결정 품목 | 685 / 1,586 (2026-12-18) |
| 한국 관세율 | 380,216건 (2026-12-18) |
| 표준품명 / 필수 규격 행 | 3,750 / 26,873 |
| 수입 요건 확인 기준 / 번호 연결 | 135 / 12,554 (2026-12-23) |

## 3. Neo4j 주요 관계

```mermaid
flowchart LR
    HS["TCA_HS_CODE<br/>HS 번호 계층"]
    H6["TCA_HS6"]
    TC["TCA_TARIFF_CODE<br/>세번·세율"]
    D["TCA_DECISION<br/>분류 결정"]
    I["TCA_DECISION_ITEM"]
    PR["TCA_PRIOR_REF<br/>종전 공문"]
    L["TCA_LOC<br/>조문 위치"]
    CH["TCA_CHUNK<br/>본문·임베딩"]
    DOC["TCA_DOC"]
    CF["TCA_CSTM_CFRM<br/>수입 요건"]
    SI["TCA_STANDARD_ITEM<br/>표준품명·규격"]

    HS -->|"TCA_PARENT_OF"| HS
    HS -->|"TCA_IN_HS6"| H6
    TC -->|"TCA_RATE_FOR"| HS
    TC -->|"TCA_IN_HS6"| H6
    D -->|"TCA_HAS_ITEM"| I
    I -->|"TCA_DECIDED_AS"| HS
    I -->|"TCA_PREVIOUSLY_AS"| HS
    D -->|"TCA_REPLACED_BY"| D
    D -->|"TCA_CITES_PRIOR"| PR
    D -->|"TCA_CITES_RULE"| L
    CH -->|"TCA_OF_DOC"| DOC
    CH -->|"TCA_CHUNK_STARTS_AT · ENDS_AT"| L
    HS -->|"TCA_REQUIRES_CONFIRM"| CF
    HS -->|"TCA_HAS_STANDARD_ITEM"| SI
```

출처·이용 정책 노드(`TCA_SOURCE`, `TCA_ARTIFACT`, `TCA_USAGE`)와 영역 노드(`TCA_TERRITORY`, `TCA_COUNTRY`, `TCA_TARIFF_SET`, `TCA_HS_EDITION`)는 그림에서 뺐어요.

| 규모 (2026-12-26 표준품명 적재 뒤 기록) | 값 |
|---|---|
| 노드 / 관계 (DB 전체, 다른 프로젝트 포함) | 96,787 / 283,818 |
| 노드 / 관계 (무역 `TCA_` 만) | 90,281 / 275,537 |
| AuraDB Free 한도 | 노드 200,000 / 관계 400,000 |
| `TCA_STANDARD_ITEM` / `TCA_HAS_STANDARD_ITEM` | 3,750 / 3,750 |

[GraphRAG 설계](../02_아키텍처/Neo4j_GraphRAG_설계.md)의 모델 판(`m3_20261218`) 수치는 수입 요건·표준품명·원문 정정 전의 값이에요. 그 뒤의 변경은 [수입 요건](Neo4j_수입요건_그래프_설계.md), [표준품명](Neo4j_표준품명_그래프_설계.md), [종전공문 식별](Neo4j_종전공문_식별_개선설계.md), [원문 정정·재적재](변경고시_원문_정정_재적재_계획.md) 문서에 있어요.

### 분류 계층 조회

후보 트리는 호 아래 계층을 부모·자식 관계로 한 번에 읽어요(`select_code_tree`). Oracle 은 `TCA_HS_CD.PARENT_HS_CD`, Neo4j 는 `TCA_PARENT_OF` 예요. 개발 시 대조에서 호 1,229개의 20,334행(4자리 1,228 · 5자리 1,024 · 6자리 5,613 · 7자리 52 · 8자리 918 · 9자리 172 · 10자리 11,327)이 네 패키지에서 같았어요. 242400 만 호 없이 류에 바로 달려 있어요. DB 구조·데이터·인덱스는 바꾸지 않았어요.

## 4. 검색

| 단계 | Oracle 패키지 | Neo4j 패키지 |
|---|---|---|
| 벡터 검색 | `VECTOR_DISTANCE` | 벡터 인덱스 `TCA_CHUNK_EMBEDDING` |
| 키워드 검색 | Kiwi + `rank_bm25` (애플리케이션 메모리) | 같음 |
| 결합 | RRF (상수 60, 방식별 상위 20 → 결합 12) | 같음 |
| 관계 탐색 (Multi-hop) | 없음 | 고정 Cypher 4종: 재변경, 같은 HS6, 같은 통칙, HS 계층 |

LLM 은 SQL·Cypher 를 만들지 않아요.

## 5. 적재·검증·복구

- 적재 도구는 `tools/data_pipeline/` 에 있고 질의 실행과 분리돼 있어요. 실제 적재는 승인 뒤에만 해요.
- 대조: `verify_tca_graph.py`, `verify_tca_tariff_graph.py` 가 Oracle 원본과 그래프를 견줘요. `snapshot_tca_graph.py` 는 변경 전 상태를 남겨요.
- 복구 절차는 변경별 설계 문서(3절 링크)에 적혀 있어요.
- 데이터는 지우고 다시 만들지 않고 추가·갱신해요.

## 6. 예전 구조와의 구분

- 2026-12-18 전의 "Neo4j 는 관계만, 본문·세율은 Oracle" 병행 구조는 쓰지 않아요.
- `06_작업이력/` 과 `Oracle_ERD_물리구조.md` 의 전환 전 그림은 이력이에요.
- DB 에 있어도 조회 기능이 없는 자료(미국·대만 관세율, 전략물자·무역규제)는 답변에 쓰지 않아요.
