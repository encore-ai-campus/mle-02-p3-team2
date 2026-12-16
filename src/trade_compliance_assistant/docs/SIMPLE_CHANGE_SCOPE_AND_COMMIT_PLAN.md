# simple 변경 범위·회귀 테스트·커밋 구분

작성일 2026-12-15 · 커밋·푸시는 하지 않았다. 관련 결과 문서: [SIMPLE_RECOVERY_RESULT.md](SIMPLE_RECOVERY_RESULT.md), [SIMPLE_PERIOD_NOTICE_RESULT.md](SIMPLE_PERIOD_NOTICE_RESULT.md).

## 1. 변경 범위 (복구 단계 vs 유효기간 고지 개선)

복구 직후 상태를 별도 보관해 두고 비교했다(변경 줄 수 = 삭제+추가 합).

| 파일 | 복구(HEAD→복구) | 개선(복구→현재) | 비고 |
|---|---|---|---|
| `simple/trade_repository.sql` | 전면 재작성 (10개 쿼리, 현행 A-2 스키마) | `select_rates` 16줄 (기준일 필터, `SOURCE_AS_OF`) | 한 파일에 둘이 섞여 있음 |
| `simple/trade_repository.py` | 37줄 | 45줄 | 둘이 섞여 있음 |
| `simple/trade_answer_service.py` | 5줄 | 48줄 (`period_notices`) | |
| `simple/result_view.py` | 15줄 | 8줄 | |
| `simple/config.py` | 1줄 (`CHUNK_POLICY_KEY` 제거) | 0 | 복구만 |
| `simple/question_analysis_service.py` | 0 | 29줄 | 개선만 |
| `simple/trade_search_service.py` | 0 | 16줄 | 개선만 |
| `simple/trade_controller.py` | 0 | 2줄 | 개선만 |
| `tests/trade_oracle/test_trade_tca_simple.py` | 컬럼명 기대값 1줄 | 0 | 복구만 |
| `tests/trade_oracle/test_trade_tca_database.py` | 0 | 공식 명칭 문구 1줄 | 복구 이후 정정 |
| `tests/trade_oracle/test_trade_tca_simple_period.py` | — | 신규(단위 9 + 통합 3) | 개선만 |

DB 구조·데이터 변경은 없다. 한 파일 안에서 복구와 개선이 섞인 4개 파일은 hunk 단위 분리 커밋이 가능하지만 위험 대비 이득이 작아 **simple 코드 변경을 한 커밋으로 묶는 안**을 권장한다.

## 2. 회귀 테스트 결과

| 범위 | 결과 |
|---|---|
| `test_trade_tca_simple.py` (기존 61 + 복구 조정) + `test_trade_tca_simple_period.py` | 77 passed, 3 skipped |
| `TRADE_TCA_INTEGRATION=1`: `test_trade_tca_simple_period.py` + `test_trade_tca_database.py` | 28 passed (읽기 전용 Oracle) |
| 기존 61건 회귀 | 모두 통과 |
| 실제 CLI(OpenAI·Oracle)·Streamlit(AppTest) 질문 | 복구: D01·E01·A01. 개선: 4문항(CLI), 2문항(Streamlit). 예외 0 |

### 건너뛴 테스트 3건

`tests/trade_oracle/test_trade_tca_simple_period.py` 의 Oracle 통합 테스트 3건이다.
- `test_..._source_as_of_and_keep_unknown_start` (베트남: `SOURCE_AS_OF=20251231`, 시작일 미확인 행 유지)
- `test_..._requested_date_for_korea` (한국: 요청 기준일로 걸러짐)
- `test_..._end_date_boundary_is_inclusive` (종료일 경계 포함)

사유: 환경변수 `TRADE_TCA_INTEGRATION=1` 일 때만 실제 Oracle 을 조회하도록 한 사용자 환경 가드(Mock 금지 정책에 따라 가짜 대체 없음). 가드 켠 실행에서는 3건 모두 통과했다(위 28건에 포함).

## 3. WITHHELD 원인 추적 개선 검토

현재: 보류는 세 경로에서 생긴다 (`trade_controller.py`).
1. 근거 없음 (`gaps` 목록으로 답변 구성)
2. LLM 이 보류 표식을 낸 경우
3. 코드 점검 실패 (`problems`)

세 번째 경로만 `logger.warning("응답 보류: %s\n보류한 답변:\n%s")` 로 사유와 답변 원문을 남긴다. CLI 기본 로그 수준에서는 이 경고가 화면에 나오지 않아 이번 CLI 실행의 보류 사유가 남지 않았다.

제안 (구현은 승인 후):
- 세 경로 모두 `result["withheld_reason"] = {"path": NO_EVIDENCE|LLM_WITHHOLD|CHECK_FAILED, "problems": [...]}` 를 담고 동일한 로그 한 줄을 남긴다.
- 보류 시 `logs/` 의 실행 기록에 질문 해시·경로·점검 항목·소요 시간을 누적한다 (덮어쓰기 금지, 질문 원문은 사용자 로그 정책에 따름).
- 화면(Streamlit)은 보류 사유 경로를 짧게 보여 준다 ("답변 점검에서 걸러짐: …").
- 비결정성 확인용으로 같은 질문의 보류/정상 비율을 기록하는 반복 실행 검증 스크립트를 둔다 (소수 대표 질문, 실제 API).

## 4. 커밋 대상·제외 대상 (승인 시)

권장 커밋 분할:

1. **simple 코드·테스트 (복구+기준일 고지)** — `src/.../simple/` 수정 8개, `tests/trade_oracle/` 수정 2개와 신규 1개
2. **simple 결과 문서** — `src/.../trade_compliance_assistant/docs/SIMPLE_RECOVERY_RESULT.md`, `SIMPLE_PERIOD_NOTICE_RESULT.md`, `SIMPLE_CHANGE_SCOPE_AND_COMMIT_PLAN.md`
3. **외국 관세율 연구** — `research/trade_compliance_assistant/` 의 `FOREIGN_TARIFF_*` 4개 문서 + CSV 3개, `US_HTS_TOOL_PILOT_DESIGN.md`, `scripts/eu_valid_period/`, `sql/eu_valid_period/` (SQL 은 보존, 실행하지 않음)

**제외(커밋하지 않음)**: Codex 의 한국 관세율 연구 파일 `KR_TARIFF_APPLICATION_RULE_MATRIX.csv`, `KR_TARIFF_APPLICATION_RULE_RESEARCH.md` (수정하지 않았고 이 작업의 산출물이 아님), 작업 임시 파일 전부 (scratchpad), `.pytest_tmp_codex/` (접근 권한 없음 경고가 나는 Codex 임시 폴더).
