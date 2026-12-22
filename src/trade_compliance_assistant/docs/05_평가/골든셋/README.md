# 공통 골든셋

네 패키지(`simple`, `simple_graph`, `simple_project`, `simple_project_graph`)를 같은 문항·같은 정답으로 비교하기 위한 골든셋과 그 구축 도구의 안내다.

- 작성일: 2026-12-20
- 상태: **V1 58문항(보존) · V2 59문항(구성 유형·결과 유형 분리, 사람 검토 대기). 네 패키지 종단 간 평가·RAGAS는 골든셋 검토 뒤 별도 진행**
- 문서 목차: [프로젝트 README](../../README.md)

## 문서와 파일

| 파일 | 내용 |
|---|---|
| [골든셋 구축 설계](골든셋_구축_설계.md) | 구성·정답 검증 원칙·생성 흐름·필드·평가기 연동·예상 비용·한계 |
| [골든셋 검증 결과](골든셋_검증결과.md) | 유형별 후보 수, 검증 항목별 통과 건수, 기존 세트와의 불일치, 미검증 항목 (`report` 명령이 작성) |
| `GOLDEN_FACTS.jsonl` | 질문 문장 없는 정답 사실(HS 번호·세율·연번·관계)과 검증 결과. 검증 통과분만 저장 |
| `GOLDEN_MANIFEST.json` | 구성, 파일 해시, 실행 이력(누적) |
| `GOLDEN_DATASET.jsonl` | 질문·참고 답변·정답·검증 상태·독립 검토 내용이 있는 골든셋 58문항 |
| `GOLDEN_QUESTION_SET.json` | `evaluate.py --question-file`로 읽는 평가기 호환 문항 파일 |
| `GOLDEN_DATASET_V2.jsonl`, `GOLDEN_QUESTION_SET_V2.json`, `GOLDEN_MANIFEST_V2.json` | **V2 골든셋 59문항(사람 검토 전 초안)**: 평가 유형·구성 유형(`composition_type`)·결과 유형(`result_type`)을 독립 필드로 둠. `GOLDEN_V2_NEW_ITEMS.jsonl`(신규 생성분), `GOLDEN_V2_EXCLUDED.jsonl`(제외·보류·예비) |
| [V2 검증 결과](골든셋_V2_검증결과.md), [V2 질문·정답 검토표](골든셋_V2_질문_정답_검토표.md) | 사실 검증·자동 검수·원문 대조·사람 검토를 따로 기록한 결과, 사람이 원문과 대조하는 표 |
| [사례 없는 경우 분류 정확도 점검](사례_없는_경우_분류정확도_점검.md) | V2 분류 37문항은 모두 결정사례에서 만들어 사례 없는 문항이 0개임, 품명 검색만으로 정답이 후보 상위 8개에 드는 비율(근사 6자리 2/37·4자리 6/37), 결정 근거 종류별 분류, 제대로 재는 방법 (시스템 미실행, 데이터 대조) |
| [종류별 질문 세트](../종류별_질문세트/README.md) | 이 골든셋과 별도로 2026-12-21 Oracle 스냅샷에서 정답을 계산한 7종 72문항(연속형 대화·사례 없는 호 포함). 골든셋 V1·V2 파일은 바꾸지 않고 V2 관세율 값만 참조 |
| [LLM Judge 평가 기준·설계](LLM_Judge_평가기준_설계.md) | 구성 유형 판별·추가 정보 요청 판정 설계(실행하지 않음), 응답 기록 재사용 방법 |
| [골든셋 품질 재검토](골든셋_품질_재검토.md) | 58문항 초안의 유지·수정·제외·보류 의견, 추가 후보, 권장 구성, 평가기 지표 설계, 추가 비용 추정 (수정 승인 대기) |
| [골든셋 질문·정답 검토표](골든셋_질문_정답_검토표.md) | 사람이 원문과 대조하는 표: 질문·기대 판별·HS·기준 답변·근거 출처·적용 패키지·검증 상태, 판별 근거(통칙·본질적 특성·포장·판매)와 `주의` 표시, `사람 확인` 칸 |

## 빠른 사용

```text
# 프로젝트 루트에서 실행
uv run python -m trade_compliance_assistant.tools.golden_dataset_builder plan       # 후보·예상 호출·비용 (무료)
uv run python -m trade_compliance_assistant.tools.golden_dataset_builder facts      # 정답 계산·검증 (무료, 읽기 전용)
uv run python -m trade_compliance_assistant.tools.golden_dataset_builder verify     # 저장 결과를 원천과 재대조 (무료)
```

유료 단계(`generate --execute`)와 네 패키지 종단 간 평가(`evaluate.py --question-file ... --run`)는 호출 수·비용 한도를 정하고 승인을 받은 뒤 실행한다.

## 이 골든셋이 하지 않는 것

- Guardrails 공격·안전 문항은 다루지 않는다.
- 네 패키지의 업무 로직·검색 데이터·프롬프트를 바꾸지 않는다. 골든셋은 검색·질문 분석·답변 프롬프트에 넣지 않는다.
- Oracle·Neo4j의 데이터와 스키마를 바꾸지 않는다(읽기 전용).
