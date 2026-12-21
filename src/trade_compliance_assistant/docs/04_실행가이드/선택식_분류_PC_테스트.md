# 선택식 품목분류(simple · simple_graph) PC 테스트 방법

규정 중심 선택식 분류를 기준 모델 두 개(`simple`, `simple_graph`)에 넣은 변경을 PC에서 받아 확인하는 방법이다.

- 반영 위치: 개인 아카이브 `main`. 브랜치 `feature/rule-choice-classification`(규정 단계, `a676a75`)과 `feature/rule-choice-answers`(대화형 화면·입력창 말 나누기·확인 로그, `e900485`)를 PC 확인 뒤 차례로 병합했다(2026-12-21). 팀 저장소에는 넣지 않았다.
- 바꾼 패키지: 이 문서의 1~9절은 `simple`, `simple_graph` 기준이다. 같은 기능을 실전판 `simple_project`·`simple_project_graph`에도 옮겨 `main`에 병합했다(`e5edc07`). 실전판 확인 방법과 차이는 [10절](#10-실전판-simple_project--simple_project_graph). DB 스키마와 팀 저장소는 그대로다.
- 기준 모델을 바꾼 것은 사용자 요청(2026-12-21)에 따른 것이다. [프로젝트 개발 가이드 1절](../01_프로젝트/프로젝트_개발_가이드.md)의 "기준 모델 보존" 원칙과 다르므로, PC 시험과 다른 AI 도구 재점검을 거친 뒤 사용자 확인으로 병합했다. 규정 단계를 끄면(`TRADE_RULE_NAVIGATION=0`) 기존 기준 모델과 같은 경로로 돈다.
- 바뀐 LangGraph 흐름: [simple 요약](../02_아키텍처/simple/simple_LangGraph_요약흐름도.md) · [simple 상세](../02_아키텍처/simple/simple_LangGraph_상세흐름도.md) · [simple_graph 요약](../02_아키텍처/simple_graph/simple_graph_LangGraph_요약흐름도.md) · [simple_graph 상세](../02_아키텍처/simple_graph/simple_graph_LangGraph_상세흐름도.md)
- 설계 배경: [선택식 분류 흐름 수정 가이드](../01_프로젝트/선택식_분류흐름_수정가이드.md)의 **선택안 1**(한 번에 묻고, 답을 붙여 다시 실행), 등급 규칙은 [근거 등급 설계](../02_아키텍처/품목분류_근거등급_설계.md).

## 1. 무엇이 바뀌었나

```mermaid
flowchart LR
    q["질문"] --> p["planner"] --> r["retrieval_agent<br/>사례·규정 검색 (그대로)"]
    r --> g["graph_agent<br/>(simple_graph 만, 그대로)"]
    g --> ra["rule_agent (새로)<br/>① 류 고르기 ② 주로 거르기<br/>③ 호 고르기 ④ 갈림 질문<br/>→ 후보·근거 등급"]
    r --> ra
    ra --> d["data_agent<br/>관세율 (그대로)"] --> a["answer_agent"] --> c["code_check"]
    c --> res["결과: 분류 경로 · 등급 · 갈림 질문<br/>+ 확정은 사전심사로"]
    res -->|"사용자가 답을 고르면<br/>답을 사실로 붙여 다시 실행"| q
```

| 구분 | 내용 |
|---|---|
| 후보를 만드는 곳 | 지금까지: 사례 결정 번호 + 품명 검색 상위 8개. 바뀐 뒤: 사례 결정 번호 + **규정 단계가 고른 호(4자리) 아래의 6자리 전부**. 품명 검색은 규정 단계가 호를 못 고를 때만 쓴다 |
| 규정 단계 (`rule_agent`) | 모델 호출 2번(주가 다른 류로 옮기라고 하면 3번). ① 류 이름 97개에서 2~3개 ② 고른 류의 부·류의 주 원문을 보고 제외 여부 ③ 남은 류의 호 이름에서 호 고르기 ④ 호끼리 가르는 예/아니요 사실 질문. 목록 밖 류·호, **주 원문에 없는 제외 근거는 코드가 버린다** |
| 분류 질문만 하는 경우 | 예전에는 관세율을 묻지 않으면 후보 표 없이 사례로만 답했다. 이제 분류 질문에도 후보 표와 등급이 나온다 |
| 근거 등급 | 사례 결정 번호 = **B**, 규정 단계·품명 검색으로만 나온 번호 = **C**, 사실 부족·후보 없음 = **보류**. 이 두 패키지는 사례 연결(`entries`)과 검증 Agent 가 없어 **A 는 나오지 않는다** |
| 안내 | 규정 단계를 쓴 답변에는 "근거 등급"과 "확정은 관세청 품목분류 사전심사(관세법 제86조)" 안내가 코드로 붙는다 |
| 사용자 답 | 화면의 "고른 답으로 이어서 답변"·사이드바·맨 아래 입력창(CLI 는 `--fact`·`--confirm-chapter`·`--reject-chapter`). 예/아니요 답은 **질문 뒤에 `[사용자가 답한 사실]`로 붙어** 질문 분석·검색·답변이 질문에 적힌 사실로 읽는다. 아니라고 한 류는 류 목록에서 빠지고, 맞다고 한 류만 따라간다 |
| DB | 바꾸지 않았다. 새 SQL·Cypher 도 없다. 류 이름은 `model/hs_chapter_model.py` 고정표(저장소 `hs_codes.csv` 2자리 97행에서 옮김), 호 이름과 주 원문은 기존에 읽던 품명 행·규정 청크를 쓴다 |
| 끄기 | 환경변수 `TRADE_RULE_NAVIGATION=0` (요청마다 읽는다) |

새 파일: 두 패키지 각각 `model/hs_chapter_model.py`, `model/rule_model.py`, `service/trade_rule_navigation_service.py`, `service/trade_evidence_grade_service.py`. 시험: `tests/trade_oracle/test_trade_rule_navigation.py`.

## 2. 받기 (PowerShell, 저장소 루트)

```powershell
git switch main
git pull origin main
uv sync --locked
```

## 3. 시험 돌리기

DB·API 키 없이 도는 시험(가짜 데이터, 66개):

```powershell
uv run pytest tests/trade_oracle/test_trade_rule_navigation.py -q
```

Oracle 에 붙여 Controller 전체가 `rule_agent` 를 거치는지 보는 시험(모델은 고정 응답, 2개):

```powershell
$env:TRADE_TCA_INTEGRATION="1"; uv run pytest tests/trade_oracle/test_trade_rule_navigation.py -q -k oracle; Remove-Item Env:TRADE_TCA_INTEGRATION
```

기존 시험은 규정 단계를 끈 상태(기준 경로)로 돈다(`tests/trade_oracle/conftest.py` 의 `baseline_classification_path`). 이 환경에서 기존 시험 결과는 바꾸기 전과 같았다(실패 5건은 바꾸기 전에도 있던 것: 골든셋 V2 매니페스트 해시 1건, 성능 콜백 4건).

## 4. 명령행으로 한 번 보기 (유료 API)

```powershell
uv run python -m trade_compliance_assistant.simple.main "플라스틱으로 만든 반찬 밀폐용기는 어떻게 분류하나요?"
```

출력의 `[분류 경로 - 관세율표 규정 단계]` 에 류·주 판단·호·갈림 질문(Q1, Q2 …)과 다시 묻는 옵션이 나온다. 답을 붙여 다시 실행:

```powershell
uv run python -m trade_compliance_assistant.simple.main "플라스틱으로 만든 반찬 밀폐용기는 어떻게 분류하나요?" --fact "식탁에서 쓴다" --reject-chapter 73
```

`simple_graph` 는 패키지 이름만 바꾼다(`...simple_graph.main`). 비교하려면 앞에 `$env:TRADE_RULE_NAVIGATION="0";` 을 붙여 같은 질문을 돌린다.

## 5. 화면에서 볼 것

```powershell
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
```

화면은 대화형이다(2026-12-21). 질문과 답이 말풍선으로 위에서 아래로 쌓인다.

| 확인할 것 | 어디 |
|---|---|
| 최신 답변 말풍선: 핵심 결론 → 후보 짧은 표(구성품·HS 번호·품목명·근거 등급) → 근거 등급·사전심사 안내 한 줄 → "더 좁히려면 답해 주세요" 폼 | 최신 답변 말풍선 |
| 류 확인은 "이 물품이 제61류 「…」에 해당하나요?"(모름·예·아니요). 갈림 질문이 이미 두 류를 가르면(예: 편물인지) 그 두 류는 따로 묻지 않음 | 같은 폼 |
| "고른 답으로 이어서 답변" → 사용자 말풍선에 "고른 답: …", 아래에 새 답변 | 대화 |
| 지난 답변은 "1차: 6110.20 후보 외 1개, 근거 등급 C" 한 줄만, "이 답변 전체 보기"로 펼침 | 지난 답변 말풍선 |
| "자세히 보기" 스위치: 답변 전문, 분류 경로(류 표·판단에 쓴 주 조항·호 표·주 원문 접힌 칸), 후보 이유, 관세율 비교, 출처, 상세 보기 | 최신 답변 말풍선 |
| 사이드바 "지금까지 확인된 사실": 항목마다 ✕(그 답만 빼고 다시 답변), "답 모두 비우고 다시 답변", "새 상담" | 사이드바 |
| 갈림 질문마다 모름·예·아니요·기타. 아래 칸에 직접 쓰면 기타로 보고 "질문 → 답"으로 넘김(예: 겉감만 편물, 면 45%). 류 확인 질문에는 기타를 두지 않음(류 해당 여부는 사용자가 직접 판단할 말이 아니라서) | 같은 폼 |
| 맨 아래 입력창에 쓴 말은 사실·질문·모름으로 나눠, 확인된 사실만 사이드바에 쌓임. 물은 것("저장도 되나?")은 그 차례 답변이 다룸(200자까지, 입력할 때만 모델 1번 더 호출) | 화면 맨 아래, 사이드바 |
| 이어서 답한 차례의 핵심 결론 첫 줄이 새 사실·물은 것을 다루는지 | 최신 답변 말풍선 |
| 물을 갈림 질문이 없으면 질문 칸 없이 입력창 안내만. "정상 응답" 표시는 없음(검색 전용·보류만 표시) | 최신 답변 말풍선 |
| `TRADE_RULE_NAVIGATION=0` 이면 사이드바·입력창이 없음 | 화면 |
| "질문하기"는 같은 문구로 다시 눌러도 대화와 사실을 비우고 새로 시작 | 질문 칸 |
| 같은 갈림 질문·같은 류에 다시 답하면 앞 답이 바뀜(반대 답이 같이 남지 않음). 사실은 최근 10개까지 | 사이드바 |
| 이어서 답하기 5번 뒤에는 갈림 질문 대신 사전심사 권고와 "새 상담 시작", 입력창은 막힘 | 최신 답변 말풍선 |
| 답변에 결정사례가 없을 때 "규정으로 좁힌 후보" 라고 말하고 확정 어조가 없는지 | 답변 |
| 이어서 답한 차례마다 실행 로그에 `이어서 답하기: 쌓인 사실 n · 이번 차례 사실 n · 물은 것 n · 모르는 것 n · 류 맞다 n · 류 아니다 n` 한 줄이 남는지. 입력창에 질문을 섞어 썼다면 "물은 것"이 1 이상이어야 입력창 말 나누기가 돈 것이다 | 터미널 로그 |

모델에는 대화 기록이나 이전 답변을 넘기지 않는다. 원래 질문 뒤에 `[사용자가 답한 사실]`(최근 10개)과, 이어서 답하는 차례면 `[이번 차례]`(새 사실·물은 것·모르는 것)만 붙인다. 상한은 `config.py`의 `RULE_MAX_FACTS`(10), `RULE_MAX_FOLLOWUPS`(5)로 바꾼다.

## 6. 골든셋으로 비교하기 (유료 API)

같은 문항을 규정 단계 끔(기준)과 켬으로 한 번씩 돌린다. 결과는 `logs/trade_compliance_assistant/evaluation/` 아래 실행마다 새 폴더에 쌓이고, `run_meta.json` 의 `rule_navigation` 값으로 어느 쪽인지 구분된다.

```powershell
$Q="src/trade_compliance_assistant/docs/05_평가/골든셋/GOLDEN_QUESTION_SET_V2.json"
uv run python -m trade_compliance_assistant.tools.evaluate --question-file $Q --packages simple simple_graph     # 계획·예상 호출 수만 (API 없음)
$env:TRADE_RULE_NAVIGATION="0"; uv run python -m trade_compliance_assistant.tools.evaluate --question-file $Q --packages simple simple_graph --run
$env:TRADE_RULE_NAVIGATION="1"; uv run python -m trade_compliance_assistant.tools.evaluate --question-file $Q --packages simple simple_graph --run
Remove-Item Env:TRADE_RULE_NAVIGATION
```

계획 출력의 예상 호출 수는 문항 파일에 적힌 값이라 규정 단계 호출(문항당 2~3번)이 빠져 있다. 실제로는 그만큼 더 든다.

두 실행 폴더의 `checks.json` 에서 골든셋 지표(분류 결과 유형 정확도, 구성품 대응, 정답 밖 번호 확정)를 나란히 본다. 규정 단계는 문항마다 모델 호출이 2~3번 늘어 시간·비용도 같이 본다(`usage.json`).

주의할 점:

- 골든셋 V2 의 분류 문항은 **모두 결정사례에서 만든 문항**이라 사례가 검색되면 규정 단계가 없어도 맞힐 수 있다. 사례가 없는 물품에서의 효과는 이 비교로는 작게 보인다([사례 없는 경우 점검](../05_평가/골든셋/사례_없는_경우_분류정확도_점검.md) 5절처럼 사례를 숨긴 실행이나 새 문항이 따로 필요하다).
- 평가는 사람이 답할 수 없으므로 **자동 모드**(사용자 답 없이 첫 결과)로 돈다.

이 환경에서 저장소 파일로만 확인한 것(모델·DB 실행 없음): 골든셋 V2 에서 HS 번호 정답이 있는 46문항 모두, 정답 6자리가 "정답 호 아래 6자리 목록"(HS2022 `hs_codes.csv`)에 들어 있다. 즉 규정 단계가 **호만 맞게 고르면** 정답이 후보 풀에 들어간다. 그 목록의 크기는 정답 호 하나당 1~22개(중앙 7개)다. 지금 방식(품명 검색 상위 8개)에 정답 6자리가 들어간 문항은 37문항 중 2문항이었다(점검 문서 기준). 규정 단계가 호를 실제로 얼마나 맞히는지는 위 실행으로 재야 한다.

## 7. 확인하지 못한 것

- 실제 모델(류·호 고르기, 주 판단, 갈림 질문)의 품질. 시험은 모델 응답을 고정해 코드 규칙만 확인했다.
- DB 의 규정 청크 단위 이름(`제39류 주`, `제7부 주`, `제84류 주`)은 2026-12-21 PC 점검에서 읽기 전용 조회로 확인됐다.
- 한국 HSK 판본 품명 행에 모든 호가 있는지. 호 목록은 기존 `select_hs_headings` 결과(6자리 행의 상위 호 이름)로 만든다.
- 규정 단계 모델 입력의 주 원문 상한은 주 단위마다 12,000자다(`RULE_NOTE_LIMIT`). 2026-12-21 PC 점검에서 DB 의 긴 단위는 제11부 주 7,469자, 제85류 주 7,240자, 제84류 주 4,697자로 확인됐다. 상한을 넘는 단위가 생기면 자르고 "원문이 길어 여기까지만 넣었다"는 표시를 붙인다. 같은 부의 주는 한 번만 넣는다.
- 답변 근거에는 쓴 부·류의 주를 단위마다 **모든 청크**로 넣되, 류의 주를 먼저 넣고 부의 주는 남는 만큼 넣는다. 단위 4개(`RULE_NOTE_UNITS`), 원문 합계 9,000자(`RULE_NOTE_BUDGET`)까지이고, 넘치는 단위는 통째로 뺀다(첫 단위는 길어도 넣는다). 실제 답변 입력 토큰 수는 유료 실행으로 재야 한다.
- Streamlit 화면은 이 환경에서 시험용 결과로 폼 제출만 확인했다(Streamlit AppTest). 실제 질문으로는 PC 에서 확인해야 한다.

## 8. 점검 반영 기록

2026-12-21 PC(Codex) 점검·재점검과 사용자 의견을 브랜치에서 반영했다(두 패키지 모두, 시험 16개 추가).

| 지적 | 고친 내용 |
|---|---|
| 답변 근거에 류의 주 첫 청크만 들어가고 부의 주가 빠짐 | 쓴 류의 주·부의 주를 단위마다 모든 청크로 넣는다(`note_documents`, `RuleNavigator.note_chunks`). 모델 입력 상한도 6,000자로 올림 |
| 주가 가리킨 류로 옮길 때 사용자가 아니라고 한 류도 들어옴 | 옮길 류에도 사용자 제외 목록을 적용(`apply_notes`) |
| 화면 위젯 키가 `question_Q1` 처럼 고정돼 앞 답이 새 질문에 붙음, 모두 "모름"이어도 다시 실행 | 위젯 키에 질문 문장과 결과 지문을 붙임. 고른 답이 없거나 앞과 같으면 다시 실행하지 않고 안내만 보임 |
| (재점검) 제11부 주 7,469자·제85류 주 7,240자가 6,000자 상한에서 잘림 | 상한을 12,000자로 올리고, 넘으면 잘렸다고 표시. 같은 부의 주는 규정 단계 입력에 한 번만 |
| (재점검) 답변 근거에 주 4단위를 다 넣으면 최악 약 25,800자 | 원문 합계 예산 9,000자: 류의 주 먼저, 부의 주는 남는 만큼, 넘치는 단위는 통째로 뺌 |
| (사용자 의견) 주 원문이 길면 화면에서 보기 힘듦 | 화면은 바꾸기 전에도 주 전문을 펼쳐 보이지 않았다(류 표에 인용만, 원문은 "상세 보기 > 근거 원문"의 접힌 칸). 다만 근거가 청크마다 한 줄씩 늘어났다. 그래서 류 표에는 판단에 쓴 조항(제외하지 않은 류도, 원문에서 확인한 1~3문장)만 보이고, 읽은 주의 원문 전체는 단위마다 접힌 칸 하나로 모았다. 출처 목록·CLI 근거 목록은 같은 주의 청크를 한 줄로 묶고, 답변 속 같은 주 인용이 이어지면 한 번만 보인다. 모델에는 주 원문 전체를 그대로 넘긴다 |
| (사용자 화면 확인) 쌓인 답을 지울 수 없고 반대 답이 같이 남음, 류 확인과 갈림 질문이 같은 것을 세 번 물음, 갈림 질문이 주 원문 접힌 칸 아래 멀리 있어 이어서 묻기 어색함, 답변이 김 | 대화형 화면으로 바꿈(5절 표). 같은 질문·류에 다시 답하면 바꾸고(`merged_choices`), 사실은 최근 10개(`tidy_choices`), 항목별 빼기(`without_choices`), 갈림 질문이 가르는 류는 류 확인을 묻지 않음(`chapter_checks`), 이어서 답하기 5번 상한. 질문하기·새 상담은 대화와 사실을 비움 |
| (PC 시험) 입력창에 "음성 신호 재생은 되는데 저장은 모르겠어 저장도 되나?"를 쓰면 통째로 사실이 되고, 답변은 새 입력을 다루지 않고, 빈 질문 칸에 버튼만 보임 | 입력창의 말은 `split_said`(모델 1번, 실패하면 끝말 규칙)로 사실·질문·모름으로 나누고 사실만 쌓음. `[이번 차례]` 묶음과 답변 규칙(`FOLLOWUP_ANSWER_RULE`)으로 결론 첫 줄에서 다룸. 물을 것이 없으면 칸을 숨김. 갈림 질문에 기타(직접 입력) 추가 |
| (Codex 재점검) 규정 단계를 꺼도 입력창·빈 사이드바가 남음 | 꺼지면 둘 다 그리지 않음 |

## 9. 다른 AI 도구로 점검할 때 붙여 넣을 지시문

저장소 루트에서 `main`을 받은 뒤, 아래 글을 그대로 붙여 넣는다. 처음 점검 때 쓴 글이라 브랜치 기준으로 적혀 있다. `main`에서 점검하려면 첫 줄과 `git diff main...HEAD`를 `git diff f473d76..e900485`로 바꿔 읽는다.

```text
브랜치 feature/rule-choice-classification 의 변경을 코드 리뷰해 줘. 고치지 말고 문제만 파일:줄과 이유로 알려 줘.

[바뀐 범위] git diff main...HEAD 로 확인. src/trade_compliance_assistant 의 simple, simple_graph 두 패키지만 바뀌었다.
- 새 파일(두 패키지에 같은 내용): model/hs_chapter_model.py, model/rule_model.py,
  service/trade_rule_navigation_service.py, service/trade_evidence_grade_service.py
- 고친 파일: config.py, service/trade_planner_service.py(make_plan 의 rule_navigation), service/trade_supervisor_service.py(rule_agent 배정),
  service/trade_workflow_service.py(rule_work, note_documents, run 의 choices, rule_notices), service/trade_search_service.py(hs_candidates 의 rule_path),
  service/trade_answer_service.py(RULE_ANSWER_RULE, build_prompt), model/agent_state_model.py, model/search_model.py, model/trade_result_model.py,
  controller(choices 인자), main.py(--fact, --confirm-chapter, --reject-chapter), view/result_view.py·streamlit_app.py(분류 경로 영역과 다시 질문)
- 그 밖: tools/evaluate.py(run_meta 에 rule_navigation), tests/trade_oracle/conftest.py·simple_project_mocks.py, 새 시험 tests/trade_oracle/test_trade_rule_navigation.py
- simple_project, simple_project_graph, DB 스키마·SQL·Cypher 는 바뀌지 않아야 한다.

[확인할 동작]
1. TRADE_RULE_NAVIGATION=0 이면 Agent 경로·프롬프트·후보 선택이 main 과 똑같은가(기준 모델 보존).
2. 켜면 planner → retrieval_agent → (graph_agent) → rule_agent → (data_agent) → answer_agent → code_check 순서이고 rule_agent 는 한 번만 도는가.
3. 규정 단계가 목록 밖 류·호, 주 원문에 없는 제외 근거를 버리는가. 류 이동은 한 번뿐인가. 모델 실패 때 품명 검색으로 대체되는가.
4. hs_candidates 의 후보 풀이 규정 단계 호 아래 6자리 + 사례 결정 번호인가. 후보 밖 번호를 버리는 기존 검사가 유지되는가.
5. 사용자 답(choices.facts)이 질문 뒤 [사용자가 답한 사실]로 붙어 verify_presentation·judge 가 사실로 인정하는가. 맞다·아니다 류가 반영되는가.
6. 근거 등급: 사례 번호 B, 규정·품명만 C, NEED_INFO·후보 없음 보류, A 는 나오지 않는가. 답변 notices 에 등급과 사전심사 안내가 붙는가.
7. data_agent 가 rule_agent 의 후보를 다시 만들지 않고 그대로 쓰는가. 검색 전용·정책 변경·보류 경로에서 rule_path 가 남거나 깨지지 않는가.
8. Streamlit 폼 제출 → pending_choices → 같은 질문 재실행 흐름이 중복 실행 없이 동작하는가.
9. 패키지끼리 import 하지 않는 독립 구조, 주석 규칙(local_docs/guides/COMMENT_GUIDE.md)을 지키는가.

[시험]
uv run pytest tests/trade_oracle tests/trade -q
(바꾸기 전에도 실패하던 5건: test_trade_golden_dataset_v2 매니페스트 해시 1건, test_trade_performance_log 콜백 4건. 이 밖의 실패가 생기면 알려 줘)
uv run pytest tests/trade_oracle/test_trade_rule_navigation.py -q

[골든셋 비교] docs/04_실행가이드/선택식_분류_PC_테스트.md 6절 명령으로 TRADE_RULE_NAVIGATION=0 과 1 을 한 번씩 돌린 뒤,
두 실행 폴더의 checks.json 지표와 usage.json 호출 수를 표로 비교해 줘. 문항별로 정답 번호가 후보(hs_candidates)에 들어갔는지도 세어 줘.
```

## 10. 실전판 (simple_project · simple_project_graph)

같은 선택식 분류를 실전판 두 개에 옮겼다(브랜치 `feature/rule-choice-project`, Codex 점검·재점검 뒤 2026-12-21 아카이브 `main` 병합 `e5edc07`). 화면과 사용자 답 처리는 5절과 같고, 실행 명령만 다르다.

```powershell
git switch main
git pull origin main
uv run pytest tests/trade_oracle/test_trade_rule_navigation.py -q -k "simple_project"
uv run streamlit run src/trade_compliance_assistant/simple_project/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
```

| 구분 | 기본판과 다른 점 |
|---|---|
| 후보 | `rule_agent`가 HS 후보까지 만들고 `data_agent`는 그 후보를 그대로 쓴다(관세율을 물었으면 조회만) |
| 다시 검색 | 검증이 근거 부족이면 한 번 다시 검색한다. 이때 앞의 규정 경로를 다시 쓰고 후보·주 근거만 새로 만든다(규정 단계 모델 재호출 없음) |
| 근거 등급 | 후보가 지목한 결정 연번이 유효한 사례면 A까지 붙는다. A는 검증 판정이 "근거와 일치"이고 출력 검사를 통과할 때만 남고, 그렇지 않으면 B로 내린다. 보류·차단으로 끝나면 배지는 보류 |
| 검증 | 검증 모델은 질문 끝의 `[사용자가 답한 사실]`·`[이번 차례]`와 `[규정 단계]`를 근거로 본다 |
| 화면 | 실행 경로(Agent 순서·사용량), 검증 판정, Langfuse 링크는 "자세히 보기" 안에 있다 |
| 시험 | 기존 시험을 네 패키지로 넓히고, 실전판 Workflow(검증 통과·실패)와 출력 차단 때 등급 내림 시험을 더했다. Codex 재점검에서 `tests/trade_oracle` 622 통과, 실패 0 |

바뀐 흐름: [simple_project 요약](../02_아키텍처/simple_project/simple_project_LangGraph_요약흐름도.md) · [simple_project 상세](../02_아키텍처/simple_project/simple_project_LangGraph_상세흐름도.md) · [simple_project_graph 요약](../02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) · [simple_project_graph 상세](../02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md)
