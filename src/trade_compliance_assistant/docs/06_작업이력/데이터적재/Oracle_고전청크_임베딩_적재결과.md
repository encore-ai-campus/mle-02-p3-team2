# Oracle 고전 청크 및 임베딩 적재 결과

대상은 `TRADE_COMPLIANCE_ASSISTANT` 스키마의 업무 테이블 29개예요. `ACADEMY_USER`로 기존 페이지를 읽어 `TCA_DOC_CHUNK`에 고전 청크 853건과 임베딩 853개를 적재했어요. 업무 행 합계는 1,726,693 → 1,727,546이며 빈 업무 테이블은 0개예요.

## 청킹 기준과 원문 검증

- 페이지를 가진 문서는 `20261211_000001` 1건이에요. 페이지 779건을 전문의 오프셋 범위 및 저장 해시와 대조했어요. 776페이지에서 청크 853건을 만들었어요. NULL 본문은 0건이며 공백만 있는 3페이지는 별도 집계했어요.
- 기존 `unit-1200-100-v1`은 조문 및 물품분류 결정 단위의 의미 청킹 정책이에요. 고전 청크는 후보 기준인 1,000자와 200자 오버랩을 적용했어요. 전문 기준 0부터 시작하는 유니코드 문자 좌표로 시작 포함·종료 미포함을 유지했어요. 각 페이지의 마지막 문자까지 포함하며 페이지 경계를 넘지 않아요. `CHUNK_NO`는 페이지마다 1부터 부여해요.
- 직접 적재한 본문을 그대로 임베딩 입력으로 사용했어요. `CHUNK_BODY_HASH`와 `SEARCH_TEXT_HASH`는 서로 다른 목적의 컬럼이며 이번 신규 고전 청크에서는 입력이 같아 SHA-256 값이 같아요. 기존 의미 단위 청크의 임베딩 입력 정책은 유지했어요.
- 실제 `CHUNK_BODY`는 `VARCHAR2(32767 BYTE) NOT NULL`이고 `EMBEDDING`은 NULL을 허용해요. 기존 복합 PK 순서 `(DOC_ID, PAGE_NO, CHUNK_NO)`를 확인했어요. 문서 2건 중 실제 페이지가 없는 두 번째 문서에는 고전 청크를 생성하지 않았어요.

| 측정 항목 | 최소 | 최대 | 평균 |
|---|---:|---:|---:|
| 페이지 본문 문자 수 | 1 | 1,984 | 651.78 |
| 페이지 본문 UTF-8 바이트 | 1 | 2,690 | 1,254.96 |
| 고전 청크 문자 수 | 6 | 1,000 | 613.28 |
| 고전 청크 UTF-8 바이트 | 12 | 2,345 | 1,169.72 |
| 고전 청크 토큰 수 | 4 | 1,070 | 539.01 |

## 임베딩과 무결성

| VECTOR 컬럼 | 적재 전 벡터 | 적재 후 행 / 벡터 | 적재 후 NULL | 타입 |
|---|---:|---:|---:|---|
| TCA_DOC_CHUNK.EMBEDDING | 0 | 853 / 853 | 0 | VECTOR(1536, FLOAT32) |
| TCA_DOC_SEM_CHUNK.EMBEDDING | 887 | 887 / 887 | 0 | VECTOR(1536, FLOAT32) |

- 전체 29개 테이블 중 VECTOR 컬럼은 위 2개뿐이에요. 기존 의미 단위 벡터 887개의 FLOAT32 저장값 해시는 적재 전후 `853806bf60aa3a1e76dea55b51355a30d118b3438fc0ebb54afd1e7c2251accc`로 동일해요. 신규 벡터는 `64aec584211b9bbec8772a4b7e7e40262d3c7e51644070101ed0753d2a962504`다.
- 기존 HNSW 인덱스 `IDX_TCA_DOC_CHUNK_EMBEDDING_COSINE`, `IDX_TCA_DOC_SEM_CHUNK_EMBEDDING_VECTOR`는 적재 전후 `VALID`였어요. 양쪽에서 Oracle 정확 및 근사 COSINE 검색이 각각 5행을 반환했고 자기 벡터 최단 거리는 부동소수점 오차 범위 내 0이었어요.
- 신규 853개 청크의 PK·오프셋·본문·본문 해시·입력 해시·토큰 수를 원천에서 만든 값과 대조했어요. 청킹 대상 페이지의 본문 누락 0건, 중복 키 0건, 부모 페이지 고아 참조 0건이에요.
- 동일 명령을 다시 실행해 신규 청크 0건, 임베딩 0건, API 호출 0건을 확인했어요. 기존 28개 테이블 건수는 모두 일치했어요.

## API 사용량과 재실행

- 기존 `text-embedding-3-small` 모델과 1,536차원을 사용했어요. 성공 응답 14회, 입력 853개, 응답에 기록된 토큰 459,776개예요. 공개 단가 $0.02/100만 토큰으로 환산한 비용은 **$0.00919552**예요. 청구서 정산 금액은 별도로 조회하지 않았어요. [OpenAI 모델 단가](https://developers.openai.com/api/docs/models/text-embedding-3-small)
- [재사용 적재 스크립트](../../../../../../database/oracle/trade_compliance_assistant/load_classical_doc_chunks.py)는 페이지 전문과 오프셋을 먼저 검증해요. 복합 PK 기준 누락 행만 삽입하고 64개 단위로 임베딩을 요청해요. 벡터를 NULL인 행에만 저장하고 배치별로 커밋해요. 중간 실패 후에는 미완료 벡터부터 계속해요. 기존 의미 단위 임베딩 입력을 확인할 수 없는 누락이 향후 생기면 기존 입력을 확보한 후 처리해요.
- 프로젝트 루트에서 아래와 같이 실행해요. 인자가 없으면 읽기 전용으로 예상 대상과 비용을 출력해요. `--execute`만 지정하면 텍스트만 적재해요.

```powershell
.\.venv\Scripts\python.exe database/oracle/trade_compliance_assistant/load_classical_doc_chunks.py
.\.venv\Scripts\python.exe database/oracle/trade_compliance_assistant/load_classical_doc_chunks.py --execute --embed
```

읽기 전용 사전 조사 중 Oracle이 `COUNT(VECTOR)`를 `ORA-22849`로 거부해 `WHERE EMBEDDING IS NOT NULL`의 `COUNT(*)`로 바꿨어요. Oracle DDL, 문서 및 페이지 원문 변경, 의미 청크 변경, TEMP·ARCH 작업, 애플리케이션 소스 변경, Git commit·push는 수행하지 않았어요.

저장소 테스트는 1,542건과 하위 검사 200건이 통과했어요. 외부 통합 검증 설정 및 원천 파일 등 실행 조건에 따라 113건을 건너뛰었어요. `uv lock --check --offline`과 설치 의존성 검사도 통과했어요. 이번 적재의 Oracle 무결성과 검색은 위 실제 DB 실행으로 별도 확인했어요.

## 업무 테이블 전체 건수

| 테이블 | 적재 전 | 적재 후 |
|---|---:|---:|
| TCA_CLSF_DCSN | 685 | 685 |
| TCA_CLSF_DCSN_EVD | 685 | 685 |
| TCA_CLSF_DCSN_ITEM | 1,586 | 1,586 |
| TCA_COUNTRY | 229 | 229 |
| TCA_CUSTOMS_TERRITORY | 12 | 12 |
| TCA_DATA_SOURCE | 11 | 11 |
| TCA_DOC | 2 | 2 |
| TCA_DOC_ARTIFACT | 2 | 2 |
| TCA_DOC_CHUNK | 0 | 853 |
| TCA_DOC_LOC | 2,469 | 2,469 |
| TCA_DOC_PAGE | 779 | 779 |
| TCA_DOC_SEM_CHUNK | 887 | 887 |
| TCA_HS_CD | 168,104 | 168,104 |
| TCA_HS_CD_EVD | 168,104 | 168,104 |
| TCA_HS_EDITION | 13 | 13 |
| TCA_REL_CUSTOMS_TERRITORY_COUNTRY | 39 | 39 |
| TCA_REL_DOC_SEM_CHUNK_PAGE | 865 | 865 |
| TCA_SOURCE_ARTIFACT | 22 | 22 |
| TCA_SOURCE_TERMS | 11 | 11 |
| TCA_STANDARD_ITEM_NM | 3,750 | 3,750 |
| TCA_STANDARD_ITEM_SPEC | 26,873 | 26,873 |
| TCA_STRATEGIC_CONTROL | 1,336 | 1,336 |
| TCA_STRATEGIC_LINK | 9,530 | 9,530 |
| TCA_STRATEGIC_LINK_EVD | 9,530 | 9,530 |
| TCA_TARIFF_COMPONENT | 655,326 | 655,326 |
| TCA_TARIFF_ENTRY | 674,545 | 674,545 |
| TCA_TRADE_MEASURE | 395 | 395 |
| TCA_TRADE_MEASURE_EVD | 395 | 395 |
| TCA_TRADE_MEASURE_TARGET | 508 | 508 |
| **합계 (29개)** | **1,726,693** | **1,727,546** |
