# HS 품목분류·FTA 규정 탐색 GraphRAG PoC

> **지난 조사 기록이에요.** 여러 나라의 FTA를 조사한 내용이고, 지금 서비스의 지원 범위가 아니에요. 지금 서비스는 한국 수입과 한미 FTA만 지원해요.

강사 주제 승인을 위한 데이터 확보·구현 가능성 검증 (정식 서비스 아님). 판정: **CONDITIONAL GO**

- **[자료 검토 목차 (references)](references/00_자료_검토_목차.md)** — 출처 URL, 원본 구조, 제약
- **[강사 제출용 검증보고서](reports/06_강사_제출용_검증보고서.md)**
- **쉬운 질문·답변 샘플 20개 (처음 보는 사람용) (Git 미포함)**
- **1-hop·2-hop 탐색 샘플 20개 (Git 미포함)**
- **[품목분류 결정사례 수집 경로 조사 (2026-12-20)](reports/15_품목분류_결정사례_수집경로_조사.md)** — 국가 공개 분류 사례·HS품목분류의견서의 확보 경로, 이용 조건, DB 반영안
- [진행 기록](PROGRESS.md) · [재현 명령](references/02_데이터_다운로드_및_수집방법.md)

| 폴더 | 내용 |
|---|---|
| `data/raw/` | 원본 (Git 제외) |
| `data/processed/` | 검증용 CSV (CLIP·FTA 포털 파생분은 Git 제외) |
| `data/graph/` | nodes·edges CSV (Git 제외, `build_graph.py` 로 생성) |
| `scripts/`, `tests/`, `reports/`, `references/` | 코드, 질문·결과, 보고서, 검토 자료 |

**공유 범위와 출처:** [DATA_LICENSE.md](DATA_LICENSE.md). 이용허락이 확인되지 않은 자료는 Git 에 없고 `(Git 미포함)` 으로 표시한다.

실행 환경은 저장소의 uv 환경을 쓴다(`openpyxl`, `networkx` 를 `uv add` 로 추가). `requirements.txt` 는 단독 설치용 목록이다.
PoC 스크립트는 저장소 주석 가이드의 우측 주석 정렬 규칙까지는 적용하지 않았다.
