# Oracle 보존 테이블 정리 결과 (2026-12-14)

대상은 TRADE_COMPLIANCE_ASSISTANT이며 ACADEMY_USER로 확인했다. 사용자가 지정한 테이블만 검증하여 통과한 다섯 TEMP 테이블을 `PURGE` 없이 삭제했다. `ARCH_TCA_DOC_CHUNK_DUAL`은 이번 작업 전에 887행을 대조하고 삭제한 상태였다.

| 보존 테이블 | 삭제 전 행 | 결과 |
|---|---:|---|
| TEMP_TCA_CLASSIFICATION_DECISION_EVIDENCE | 685 | 삭제 |
| TEMP_TCA_DOCUMENT | 2 | 삭제 |
| TEMP_TCA_DOCUMENT_CHUNK | 887 | 삭제 |
| TEMP_TCA_DOCUMENT_LOCATION | 2,469 | 삭제 |
| TEMP_TCA_DOC_VERSION_ARTIFACT | 2 | 삭제 |
| TEMP_TCA_DOCUMENT_VERSION | 2 | **보류**: 판본 행의 등록·수정 이력이 현행 문서 행과 모두 다르다. |

삭제 전 현행 업무 키와 이관된 속성을 대조했다. 청크 887건의 본문·해시·좌표·임베딩은 전부 일치했다. 원문 위치 2,469건은 현행 위치와 일치하고 해당 위치 본문은 문서 전문의 좌표로 복원했다. 779개 페이지의 본문과 페이지 메타데이터도 확인했다. 판본 번호는 모두 1이며 청킹 정책은 `unit-1200-100-v1`로 기존 이관 기록에 보존돼 있다. 문서의 원천 문서 표기는 현행 원천 판본 표기와 일치한다. 확인 가능한 DB 의존 객체·FK·시노님·저장 소스·뷰·스케줄러와 현재 프로젝트 Python에서 TEMP 참조는 발견되지 않았다. 20261213 보존 DDL은 유지했다.

판본의 `VERSION_KEY` 값은 당시 영향 분석에 기록돼 있으나 판본 행의 별도 생성·수정 이력을 현행 문서에서 보존하지 않아 원본 판본 테이블을 유지한다. [이전 분석](DOCUMENT_VERSION_REMOVAL_IMPACT_ANALYSIS.md)

삭제 전후 업무 테이블 31개와 각 테이블의 행 수, 447개 컬럼과 합계 1,727,546행이 동일했다. 업무 청크의 임베딩은 853개와 887개이며 행별 벡터 값을 포함한 전후 해시가 일치하고 누락은 0건이다. 57개 논리 관계의 고아는 0건이고, 물리 FK와 업무 CHECK는 각각 0개, 업무 인덱스 76개는 모두 VALID다. 시스템 생성 벡터 보조 객체는 삭제 대상으로 삼지 않았다.

현재 시퀀스 11개 중 `SEQ_TCA_DOCUMENT`, `SEQ_TCA_CLASSIFICATION_DECISION`은 이전 보존 구조의 이름이다. 현행 업무 테이블 기본값은 각각 `SEQ_TCA_DOC`, `SEQ_TCA_CLSF_DCSN`을 사용한다. 구 시퀀스는 삭제하지 않았다. 외부 프로그램이나 동적 SQL의 사용 여부는 확인할 수 없다.

[20261214 DDL 스냅샷 보고서](database/BACKUP/20261214_TCA_ORACLE_DDL_SNAPSHOT_REPORT.md) · [20261214 카탈로그](database/BACKUP/20261214_TCA_ORACLE_CATALOG.json) · [기존 보존 DDL](database/BACKUP/20261213_TCA_ORACLE_PRESERVED_DDL.sql)
