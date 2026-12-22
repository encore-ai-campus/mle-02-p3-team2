# Oracle 청크 PK 단순화 결과

TRADE_COMPLIANCE_ASSISTANT.TCA_DOC_CHUNK의 PK를 (DOC_ID, CHUNK_POLICY_KEY, CHUNK_NO)에서 (DOC_ID, CHUNK_NO)로 변경했어요. PK 제약 및 인덱스 이름은 PK_TCA_DOC_CHUNK예요.

## 기존 임베딩 생성 기록

기존 887건의 청킹 및 임베딩 입력 정책 값은 모두 `unit-1200-100-v1`이었어요. 문서 20261211_000001의 청크 704건과 20261211_000002의 청크 183건에 적용되었어요. 이 기록은 기존 값의 이관 기록이며, 기존 임베딩 생성·수정 시각은 DB에서 그대로 보존했어요.

## 검증

| 항목 | 결과 |
|---|---|
| 청크 행 수 | 전후 887 |
| 신규 PK 중복 | 0 |
| 정책 키 컬럼 | 제거 |
| 신규 PK | ENABLED, VALIDATED |
| 청크 본문·본문 해시·검색 입력 해시·오프셋·관리 컬럼 | 정책 키 제외 전체 행 지문 전후 일치 |
| 벡터 | 1,536차원 887개 전후 일치. SHA-256 `853806bf60aa3a1e76dea55b51355a30d118b3438fc0ebb54afd1e7c2251accc` |
| 시작·끝 위치 및 전체 논리 관계 | 고아 0건, 기존 감사 SQL 50개 통과 |
| 일반·벡터 인덱스 | 기존 청크 보조 인덱스 3개 객체 ID 유지. 업무 인덱스 67개 VALID |
| 벡터 검색 | Oracle 코사인 근사 검색이 동일 벡터를 거리 0으로 반환 |
| 업무 테이블과 제약 | 26개, PK 26개, UNIQUE 14개, NOT NULL 261개, 물리 FK 및 업무용 CHECK 0개 |

전환 SQL은 저장소의 `database/oracle/trade_compliance_assistant/92_oracle_doc_chunk_pk_simplification.sql`에 기록했어요. 신규 환경에서는 90번 DDL을 사용해요.
