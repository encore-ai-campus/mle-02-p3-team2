# 선택식 품목분류(simple · simple_graph) PC 테스트 방법

> **이력 문서 (2026-12-21).** 후보 트리 도입 전 화면의 시험 방법이에요. 지금 화면은 [화면 사용법](화면_사용법.md)을 봐요.

> **2026-12-24:** 류·호·6자리·10자리를 직접 고르는 질문은 없어졌어요. 지금은 물품 사실만 묻고, 단계와 완료는 [단계·상태 구조](../02_아키텍처/품목분류_단계_상태_설계.md)가 정해요. 지금 화면은 [화면 사용법](화면_사용법.md)을 보세요. 아래의 류 질문·6자리 질문·마무리 카드 설명은 그 전 화면의 시험 기록이에요.

규정 중심 선택식 분류를 기준 모델 두 개(`simple`, `simple_graph`)에 넣은 변경을 PC에서 받아 확인하는 방법이에요.

- 반영 위치: 개인 아카이브 `main`. 브랜치 `feature/rule-choice-classification`(규정 단계, `a676a75`)과 `feature/rule-choice-answers`(대화형 화면·입력창 말 나누기·확인 로그, `e900485`)를 PC 확인 뒤 차례로 병합했어요(2026-12-21). 팀 저장소에는 2026-12-21 PR #24 로 넣었어요.
- 바꾼 패키지: 이 문서의 1~9절은 `simple`, `simple_graph` 기준이에요. 같은 기능을 실전판 `simple_project`·`simple_project_graph`에도 옮겨 `main`에 병합했어요(`e5edc07`). 실전판 확인 방법과 차이는 [10절](#10-실전판-simple_project--simple_project_graph). DB 스키마는 그대로예요. 2026-12-22 네 패키지가 같은 화면을 쓰게 된 뒤 확인할 것은 [12절](#12-네-패키지-같은-화면-2026-12-22).
- 기준 모델을 바꾼 것은 사용자 요청(2026-12-21)에 따른 것이에요. [프로젝트 개발 가이드 1절](../01_프로젝트/프로젝트_개발_가이드.md)의 "기준 모델 보존" 원칙과 다르므로, PC 시험과 다른 AI 도구 재점검을 거친 뒤 사용자 확인으로 병합했어요. 규정 단계를 끄면(`TRADE_RULE_NAVIGATION=0`) 기존 기준 모델과 같은 경로로 돌아요.
- 바뀐 LangGraph 흐름: [simple 요약](../02_아키텍처/simple/simple_LangGraph_요약흐름도.md) · [simple 상세](../02_아키텍처/simple/simple_LangGraph_상세흐름도.md) · [simple_graph 요약](../02_아키텍처/simple_graph/simple_graph_LangGraph_요약흐름도.md) · [simple_graph 상세](../02_아키텍처/simple_graph/simple_graph_LangGraph_상세흐름도.md)
- 화면 검사 의견 반영(2026-12-21, 브랜치 `feature/choice-form-clarity` → 아카이브 `main`, 네 패키지 모두): "더 좁히려면 답해 주세요" 칸을 알기 쉽게(미리 선택 없음, 질문 번호, 류 한 질문, 직접 입력 칸 상시, 자유 칸, 답 수 버튼), 잘 모르겠음이면 결론 아래 확인할 자료 칸, "내 답 N개" 말풍선, 질문 칸이 떠 있을 때 입력창 숨김. 화면 용어 "관세청 품목분류 고시"는 "관세청 품목분류 고시"로 바꿈. 확인할 것은 [5절](#5-화면에서-볼-것).
- 종류별 예시 질문 고르기·사이드바 자동 답(브랜치 `feature/kind-question-set`, 2026-12-21 아카이브 `main` 병합): [종류별 질문 화면 테스트](종류별_질문_화면_테스트.md)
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
| 후보를 만드는 곳 | 지금까지: 사례 결정 번호 + 품명 검색 상위 8개. 바뀐 뒤: 사례 결정 번호 + **규정 단계가 고른 호(4자리) 아래의 6자리 전부**. 품명 검색은 규정 단계가 호를 못 고를 때만 써요 |
| 규정 단계 (`rule_agent`) | 모델 호출 2번(주가 다른 류로 옮기라고 하면 3번). ① 류 이름 97개에서 2~3개 ② 고른 류의 부·류의 주 원문을 보고 제외 여부 ③ 남은 류의 호 이름에서 호 고르기 ④ 호끼리 가르는 예/아니요 사실 질문. 목록 밖 류·호, **주 원문에 없는 제외 근거는 코드가 버려요** |
| 분류 질문만 하는 경우 | 예전에는 관세율을 묻지 않으면 후보 표 없이 사례로만 답했어요. 이제 분류 질문에도 후보 표와 등급이 나와요 |
| 근거 등급 | 사례 결정 번호 = **B**, 규정 단계·품명 검색으로만 나온 번호 = **C**, 사실 부족·후보 없음 = **보류**. 이 두 패키지는 사례 연결(`entries`)과 검증 Agent 가 없어 **A 는 나오지 않아요** |
| 안내 | 규정 단계를 쓴 답변에는 "근거 등급"과 "확정은 관세청 품목분류 사전심사(관세법 제86조)" 안내가 코드로 붙어요 |
| 사용자 답 | 화면의 "고른 답으로 이어서 답변"·사이드바·맨 아래 입력창(CLI 는 `--fact`·`--confirm-chapter`·`--reject-chapter`). 예/아니요 답은 **질문 뒤에 `[사용자가 답한 사실]`로 붙어** 질문 분석·검색·답변이 질문에 적힌 사실로 읽어요. 아니라고 한 류는 류 목록에서 빠지고, 맞다고 한 류만 따라가요 |
| DB | 바꾸지 않았어요. 새 SQL·Cypher 도 없어요. 류 이름은 `model/hs_chapter_model.py` 고정표(저장소 `hs_codes.csv` 2자리 97행에서 옮김), 호 이름과 주 원문은 기존에 읽던 품명 행·규정 청크를 써요 |
| 끄기 | 환경변수 `TRADE_RULE_NAVIGATION=0` (요청마다 읽어요) |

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

기존 시험은 규정 단계를 끈 상태(기준 경로)로 돌아요(`tests/trade_oracle/conftest.py` 의 `baseline_classification_path`). 이 환경에서 기존 시험 결과는 바꾸기 전과 같았어요(실패 5건은 바꾸기 전에도 있던 것: 골든셋 V2 매니페스트 해시 1건, 성능 콜백 4건).

## 4. 명령행으로 한 번 보기 (유료 API)

```powershell
uv run python -m trade_compliance_assistant.simple.main "플라스틱으로 만든 반찬 밀폐용기는 어떻게 분류하나요?"
```

출력의 `[분류 경로 - 관세율표 규정 단계]` 에 류·주 판단·호·갈림 질문(Q1, Q2 …)과 다시 묻는 옵션이 나와요. 답을 붙여 다시 실행:

```powershell
uv run python -m trade_compliance_assistant.simple.main "플라스틱으로 만든 반찬 밀폐용기는 어떻게 분류하나요?" --fact "식탁에서 쓴다" --reject-chapter 73
```

`simple_graph` 는 패키지 이름만 바꿔요(`...simple_graph.main`). 비교하려면 앞에 `$env:TRADE_RULE_NAVIGATION="0";` 을 붙여 같은 질문을 돌려요.

## 5. 화면에서 볼 것

```powershell
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_graph/view/streamlit_app.py
```

화면은 대화형이에요(2026-12-21). 질문과 답이 말풍선으로 위에서 아래로 쌓여요.

| 확인할 것 | 어디 |
|---|---|
| 최신 답변 말풍선: 핵심 결론 → (잘 모르겠음이 있으면) 확인할 자료 칸 → 후보 짧은 표(구성품·HS 번호·품목명·근거 등급) → 근거 등급·사전심사 안내 한 줄 → "더 좁히려면 답해 주세요" 칸 | 최신 답변 말풍선 |
| 칸의 보기는 처음에 아무것도 골라져 있지 않음. 질문마다 "질문 N / 전체" 번호. 하나만 답해도 됨 | 같은 칸 |
| 류 질문: 후보 류가 둘 이상이면 "이 물품은 어느 류에 더 가까운가요? (하나만 고르세요)" 한 질문에 후보 류·둘 다 해당될 것 같음·잘 모르겠음. 하나면 "이 물품이 제61류 「…」에 해당하나요?"(예·아니요·잘 모르겠음). 갈림 질문이 이미 두 류를 가르면 따로 묻지 않음 | 같은 칸 |
| 버튼 글이 답 수를 보여 줌: "답 2개(모름 1개 포함) + 덧붙인 말로 이어서 답변". 아무것도 안 고르면 "답한 질문이 없어요"(꺼짐). 보기를 골라도 화면이 위아래로 튀지 않음(칸만 다시 그림) | 같은 칸 |
| 갈림 질문 아래 "예라면 제8517호(전화기) 쪽 후보 · 아니요라면 제8521호(…) 쪽 후보" 한 줄, 칸 위에는 후보 호마다 그쪽으로 가는 답 조합("질문 2 예 · 질문 3 아니요"). 호까지만 가르며 확정이 아님. 이미 답한 사실을 말만 바꿔 다시 묻지 않고, 답이 서로 다른 호를 가리키면 다음 차례에 주된 기능을 물음 | 같은 칸 |
| (simple_project·simple_project_graph) 질문 칸의 보기가 가지(├ └) 모양이고 보기마다 "→ 이름(번호) 쪽 후보"가 붙음(예: 예 → 휴대용 자동자료처리기계(8471.30) 쪽 후보). 긴 이름 전체는 질문 옆 ? 표시에 마우스를 올리면 보임. 답한 뒤 "내 답" 말풍선에 같은 가지가 남고 고른 줄만 색·굵게. 질문이 둘 이상 갈릴 때만 칸 위에 답 조합 요약. 결론·지난 답변 줄의 번호도 이름(번호) 순서. 이미 답한 사실로 정해진 류는 다시 묻지 않음 | 같은 칸, 내 답 말풍선 |
| (simple_project·simple_project_graph) 관세율을 물으면 후보 표에 기본세율·WTO협정세율 칸(DB 조회값, 없으면 '확인 필요'), 표 아래 '다른 세율' 종류 한 줄(FTA 협정세율 N종·할당관세 등, 숫자·조건은 자세히 보기), 결론 카드에 후보 세율 한 줄. 수입 요건은 12절. 결론은 근거·후보 → 더 좁힐 사실 → 사전심사 신청 순서 | 결론 카드, 후보 표 |
| (simple_project·simple_project_graph) 답변이 보류되면 결론 자리에 좁혀진 후보·후보 세율·검사에서 걸린 점·'같은 답으로 다시 답변 받기' 버튼 | 보류 화면 |
| (simple_project·simple_project_graph) 갈림 질문에서 고른 답이 가리킨 호는 다음 차례 후보에 남음(예: 아니요 → 2106 쪽이면 21류·2106호 유지). 후보에 못 들면 표 아래 한 줄로 알림. 고른 답만 더한 차례는 앞 검색을 다시 씀 | 이어서 답하기 |
| (simple_project·simple_project_graph) 한 HS6 안 10자리 세번마다 세율이 다르면 칸에 '-1000 45% · -9000 5.4%', 표 아래 '세번: -1000 이름 · -9000 이름' | 후보 표 |
| (simple_project·simple_project_graph) 후보마다 '수입 요건 있음 · 법령(기관)' / '없음(DB 기준)' / '확인 필요' 한 줄, 자세히 보기에 10자리별 상세. 자료 수집은 수입요건_수집_PC_실행.md | 후보 표, 자세히 보기 |
| 근거 등급은 A·B·C 글자 없이 보임: 표 칸은 "고시 일치·고시 유사·관세율표 기준·확인 필요", 결론 아래 줄은 색 배지(초록·파랑·회색·주황)와 작은 회색 설명 한 줄, 그 아래 사전심사 안내 | 최신 답변 말풍선 |
| 사용자 말풍선: 맨 위 "내 답 N개", 답마다 질문 전체(회색, 줄이지 않음) 아래에 답 배지(예 초록·아니요 빨강·잘 모르겠음 회색·직접 입력과 덧붙인 말 파랑·고른 류 보라). 직접 쓴 말은 굵게 | 대화 |
| 지난 답변은 "1차: 6110.20 후보 외 1개 · 관세율표 기준" 한 줄만, "이 답변 전체 보기"로 펼침 | 지난 답변 말풍선 |
| "자세히 보기" 스위치: 답변 전문, 분류 경로(류 표·판단에 쓴 주 조항·호 표·주 원문 접힌 칸), 후보 이유, 관세율 비교, 출처, 상세 보기 | 최신 답변 말풍선 |
| 사이드바 "지금까지 확인된 사실": 항목마다 ✕(그 답만 빼고 다시 답변), "답 모두 비우고 다시 답변", "새 상담" | 사이드바 |
| 갈림 질문마다 예·아니요·직접 입력·잘 모르겠음, 그 아래 직접 입력 칸이 처음부터 보임. 칸에 쓰면 직접 입력이 저절로 골라지고 "질문 → 답"으로 넘김(예: 겉감만 편물, 면 45%). 류 질문에는 직접 입력 칸이 없음(아래 자유 칸에 씀) | 같은 칸 |
| 잘 모르겠음은 사실로 쌓이지 않고 그 차례의 "모르는 것"으로 넘어감. 답변 결론 아래 "확인할 자료" 칸이 모른 질문마다 볼 제품 서류를 쉬운 문장으로 알려 주고 사전심사 안내를 붙임(예: "귀리를 볶았나요? → 제조공정서에서 찾아볼 수 있어요.") | 최신 답변 말풍선 |
| 칸 맨 아래 "그 밖에 알려 줄 사실이나 궁금한 점 (선택)"에 쓴 말은 사실·질문·모름으로 나눠, 확인된 사실만 사이드바에 쌓임. 물은 것("저장도 되나?")은 그 차례 답변이 다룸(200자까지, 쓸 때만 모델 1번 더 호출). 자유 칸만 써도 보낼 수 있음 | 같은 칸, 사이드바 |
| 질문 칸이 떠 있는 동안에는 맨 아래 입력창이 숨고, 물을 질문이 없을 때만 입력창이 보임(같은 방식으로 나눔) | 화면 맨 아래 |
| 이어서 답한 차례의 핵심 결론 첫 줄이 새 사실·물은 것을 다루는지 | 최신 답변 말풍선 |
| 물을 갈림 질문이 없으면 질문 칸 없이 입력창 안내만(이때는 입력창이 보임). "정상 응답" 표시는 없음(검색 전용·보류만 표시) | 최신 답변 말풍선 |
| `TRADE_RULE_NAVIGATION=0` 이면 사이드바·입력창이 없음 | 화면 |
| "질문하기"는 같은 문구로 다시 눌러도 대화와 사실을 비우고 새로 시작 | 질문 칸 |
| 같은 갈림 질문·같은 류에 다시 답하면 앞 답이 바뀜(반대 답이 같이 남지 않음). 사실은 최근 10개까지 | 사이드바 |
| 이어서 답하기 5번 뒤에는 갈림 질문 대신 사전심사 권고와 "새 상담 시작", 입력창은 막힘 | 최신 답변 말풍선 |
| 답변에 관세청 품목분류 고시(「수출입물품 등에 대한 품목분류 변경고시」, 관세청고시 제2026-55호 별표 685건)가 없을 때 "규정으로 좁힌 후보" 라고 말하고 확정 어조가 없는지 | 답변 |
| 이어서 답한 차례마다 실행 로그에 `이어서 답하기: 쌓인 사실 n · 이번 차례 사실 n · 물은 것 n · 모르는 것 n · 류 맞다 n · 류 아니다 n` 한 줄이 남는지. 입력창에 질문을 섞어 썼다면 "물은 것"이 1 이상이어야 입력창 말 나누기가 돈 것이에요 | 터미널 로그 |

모델에는 대화 기록이나 이전 답변을 넘기지 않아요. 원래 질문 뒤에 `[사용자가 답한 사실]`(최근 10개)과, 이어서 답하는 차례면 `[이번 차례]`(새 사실·물은 것·모르는 것)만 붙여요. 상한은 `config.py`의 `RULE_MAX_FACTS`(10), `RULE_MAX_FOLLOWUPS`(5)로 바꿔요.

## 6. 골든셋으로 비교하기 (유료 API)

같은 문항을 규정 단계 끔(기준)과 켬으로 한 번씩 돌려요. 결과는 `logs/trade_compliance_assistant/evaluation/` 아래 실행마다 새 폴더에 쌓이고, `run_meta.json` 의 `rule_navigation` 값으로 어느 쪽인지 구분돼요.

```powershell
$Q="src/trade_compliance_assistant/docs/05_평가/골든셋/GOLDEN_QUESTION_SET_V2.json"
uv run python -m trade_compliance_assistant.evaluation.runners.evaluate --question-file $Q --packages simple simple_graph     # 계획·예상 호출 수만 (API 없음)
$env:TRADE_RULE_NAVIGATION="0"; uv run python -m trade_compliance_assistant.evaluation.runners.evaluate --question-file $Q --packages simple simple_graph --run
$env:TRADE_RULE_NAVIGATION="1"; uv run python -m trade_compliance_assistant.evaluation.runners.evaluate --question-file $Q --packages simple simple_graph --run
Remove-Item Env:TRADE_RULE_NAVIGATION
```

계획 출력의 예상 호출 수는 문항 파일에 적힌 값이라 규정 단계 호출(문항당 2~3번)이 빠져 있어요. 실제로는 그만큼 더 들어요.

두 실행 폴더의 `checks.json` 에서 골든셋 지표(분류 결과 유형 정확도, 구성품 대응, 정답 밖 번호 확정)를 나란히 봐요. 규정 단계는 문항마다 모델 호출이 2~3번 늘어 시간·비용도 같이 봐요(`usage.json`).

주의할 점:

- 골든셋 V2 의 분류 문항은 **모두 관세청 품목분류 고시에서 만든 문항**이라 사례가 검색되면 규정 단계가 없어도 맞힐 수 있어요. 사례가 없는 물품에서의 효과는 이 비교로는 작게 보여요([사례 없는 경우 점검](../05_평가/골든셋/사례_없는_경우_분류정확도_점검.md) 5절처럼 사례를 숨긴 실행이나 새 문항이 따로 필요해요).
- 평가는 사람이 답할 수 없으므로 **자동 모드**(사용자 답 없이 첫 결과)로 돌아요.

이 환경에서 저장소 파일로만 확인한 것(모델·DB 실행 없음): 골든셋 V2 에서 HS 번호 정답이 있는 46문항 모두, 정답 6자리가 "정답 호 아래 6자리 목록"(HS2022 `hs_codes.csv`)에 들어 있어요. 즉 규정 단계가 **호만 맞게 고르면** 정답이 후보 풀에 들어가요. 그 목록의 크기는 정답 호 하나당 1~22개(중앙 7개)예요. 지금 방식(품명 검색 상위 8개)에 정답 6자리가 들어간 문항은 37문항 중 2문항이었어요(점검 문서 기준). 규정 단계가 호를 실제로 얼마나 맞히는지는 위 실행으로 재야 해요.

## 7. 확인하지 못한 것

- 실제 모델(류·호 고르기, 주 판단, 갈림 질문)의 품질. 시험은 모델 응답을 고정해 코드 규칙만 확인했어요.
- DB 의 규정 청크 단위 이름(`제39류 주`, `제7부 주`, `제84류 주`)은 2026-12-21 PC 점검에서 읽기 전용 조회로 확인됐어요.
- 한국 HSK 판본 품명 행에 모든 호가 있는지. 호 목록은 기존 `select_hs_headings` 결과(6자리 행의 상위 호 이름)로 만들어요.
- 규정 단계 모델 입력의 주 원문 상한은 주 단위마다 12,000자예요(`RULE_NOTE_LIMIT`). 2026-12-21 PC 점검에서 DB 의 긴 단위는 제11부 주 7,469자, 제85류 주 7,240자, 제84류 주 4,697자로 확인됐어요. 상한을 넘는 단위가 생기면 자르고 "원문이 길어 여기까지만 넣었다"는 표시를 붙여요. 같은 부의 주는 한 번만 넣어요.
- 답변 근거에는 쓴 부·류의 주를 단위마다 **모든 청크**로 넣되, 류의 주를 먼저 넣고 부의 주는 남는 만큼 넣어요. 단위 4개(`RULE_NOTE_UNITS`), 원문 합계 9,000자(`RULE_NOTE_BUDGET`)까지이고, 넘치는 단위는 통째로 빼요(첫 단위는 길어도 넣어요). 실제 답변 입력 토큰 수는 유료 실행으로 재야 해요.
- Streamlit 화면은 이 환경에서 시험용 결과로 폼 제출만 확인했어요(Streamlit AppTest). 실제 질문으로는 PC 에서 확인해야 해요.

## 8. 점검 반영 기록

2026-12-21 PC(Codex) 점검·재점검과 사용자 의견을 브랜치에서 반영했어요(두 패키지 모두, 시험 16개 추가).

| 지적 | 고친 내용 |
|---|---|
| 답변 근거에 류의 주 첫 청크만 들어가고 부의 주가 빠짐 | 쓴 류의 주·부의 주를 단위마다 모든 청크로 넣어요(`note_documents`, `RuleNavigator.note_chunks`). 모델 입력 상한도 6,000자로 올림 |
| 주가 가리킨 류로 옮길 때 사용자가 아니라고 한 류도 들어옴 | 옮길 류에도 사용자 제외 목록을 적용(`apply_notes`) |
| 화면 위젯 키가 `question_Q1` 처럼 고정돼 앞 답이 새 질문에 붙음, 모두 "모름"이어도 다시 실행 | 위젯 키에 질문 문장과 결과 지문을 붙임. 고른 답이 없거나 앞과 같으면 다시 실행하지 않고 안내만 보임 |
| (재점검) 제11부 주 7,469자·제85류 주 7,240자가 6,000자 상한에서 잘림 | 상한을 12,000자로 올리고, 넘으면 잘렸다고 표시. 같은 부의 주는 규정 단계 입력에 한 번만 |
| (재점검) 답변 근거에 주 4단위를 다 넣으면 최악 약 25,800자 | 원문 합계 예산 9,000자: 류의 주 먼저, 부의 주는 남는 만큼, 넘치는 단위는 통째로 뺌 |
| (사용자 의견) 주 원문이 길면 화면에서 보기 힘듦 | 화면은 바꾸기 전에도 주 전문을 펼쳐 보이지 않았어요(류 표에 인용만, 원문은 "상세 보기 > 근거 원문"의 접힌 칸). 다만 근거가 청크마다 한 줄씩 늘어났어요. 그래서 류 표에는 판단에 쓴 조항(제외하지 않은 류도, 원문에서 확인한 1~3문장)만 보이고, 읽은 주의 원문 전체는 단위마다 접힌 칸 하나로 모았어요. 출처 목록·CLI 근거 목록은 같은 주의 청크를 한 줄로 묶고, 답변 속 같은 주 인용이 이어지면 한 번만 보여요. 모델에는 주 원문 전체를 그대로 넘겨요 |
| (사용자 화면 확인) 쌓인 답을 지울 수 없고 반대 답이 같이 남음, 류 확인과 갈림 질문이 같은 것을 세 번 물음, 갈림 질문이 주 원문 접힌 칸 아래 멀리 있어 이어서 묻기 어색함, 답변이 김 | 대화형 화면으로 바꿈(5절 표). 같은 질문·류에 다시 답하면 바꾸고(`merged_choices`), 사실은 최근 10개(`tidy_choices`), 항목별 빼기(`without_choices`), 갈림 질문이 가르는 류는 류 확인을 묻지 않음(`chapter_checks`), 이어서 답하기 5번 상한. 질문하기·새 상담은 대화와 사실을 비움 |
| (PC 시험) 입력창에 "음성 신호 재생은 되는데 저장은 모르겠어 저장도 되나?"를 쓰면 통째로 사실이 되고, 답변은 새 입력을 다루지 않고, 빈 질문 칸에 버튼만 보임 | 입력창의 말은 `split_said`(모델 1번, 실패하면 끝말 규칙)로 사실·질문·모름으로 나누고 사실만 쌓음. `[이번 차례]` 묶음과 답변 규칙(`FOLLOWUP_ANSWER_RULE`)으로 결론 첫 줄에서 다룸. 물을 것이 없으면 칸을 숨김. 갈림 질문에 기타(직접 입력) 추가 |
| (Codex 재점검) 규정 단계를 꺼도 입력창·빈 사이드바가 남음 | 꺼지면 둘 다 그리지 않음 |

## 9. 다른 AI 도구로 점검할 때 붙여 넣을 지시문

저장소 루트에서 `main`을 받은 뒤, 아래 글을 그대로 붙여 넣어요. 처음 점검 때 쓴 글이라 브랜치 기준으로 적혀 있어요. `main`에서 점검하려면 첫 줄과 `git diff main...HEAD`를 `git diff f473d76..e900485`로 바꿔 읽어요.

```text
브랜치 feature/rule-choice-classification 의 변경을 코드 리뷰해 줘. 고치지 말고 문제만 파일:줄과 이유로 알려 줘.

[바뀐 범위] git diff main...HEAD 로 확인. src/trade_compliance_assistant 의 simple, simple_graph 두 패키지만 바뀌었다.
- 새 파일(두 패키지에 같은 내용): model/hs_chapter_model.py, model/rule_model.py,
  service/trade_rule_navigation_service.py, service/trade_evidence_grade_service.py
- 고친 파일: config.py, service/trade_planner_service.py(make_plan 의 rule_navigation), service/trade_supervisor_service.py(rule_agent 배정),
  service/trade_workflow_service.py(rule_work, note_documents, run 의 choices, rule_notices), service/trade_search_service.py(hs_candidates 의 rule_path),
  service/trade_answer_service.py(RULE_ANSWER_RULE, build_prompt), model/agent_state_model.py, model/search_model.py, model/trade_result_model.py,
  controller(choices 인자), main.py(--fact, --confirm-chapter, --reject-chapter), view/result_view.py·streamlit_app.py(분류 경로 영역과 다시 질문)
- 그 밖: evaluation/runners/evaluate.py(run_meta 에 rule_navigation), tests/trade_oracle/conftest.py·simple_project_mocks.py, 새 시험 tests/trade_oracle/test_trade_rule_navigation.py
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

같은 선택식 분류를 실전판 두 개에 옮겼어요(브랜치 `feature/rule-choice-project`, Codex 점검·재점검 뒤 2026-12-21 아카이브 `main` 병합 `e5edc07`). 화면과 사용자 답 처리는 5절과 같고, 실행 명령만 달라요.

```powershell
git switch main
git pull origin main
uv run pytest tests/trade_oracle/test_trade_rule_navigation.py -q -k "simple_project"
uv run streamlit run src/trade_compliance_assistant/simple_project/view/streamlit_app.py
uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
```

| 구분 | 기본판과 다른 점 |
|---|---|
| 후보 | `rule_agent`가 HS 후보까지 만들고 `data_agent`는 그 후보를 그대로 써요(관세율을 물었으면 조회만) |
| 다시 검색 | 검증이 근거 부족이면 한 번 다시 검색해요. 이때 앞의 규정 경로를 다시 쓰고 후보·주 근거만 새로 만들어요(규정 단계 모델 재호출 없음) |
| 근거 등급 | 후보가 지목한 결정 연번이 유효한 사례면 A까지 붙어요. A는 검증 판정이 "근거와 일치"이고 출력 검사를 통과할 때만 남고, 그렇지 않으면 B로 내려요. 보류·차단으로 끝나면 배지는 보류 |
| 검증 | 검증 모델은 질문 끝의 `[사용자가 답한 사실]`·`[이번 차례]`와 `[규정 단계]`를 근거로 봐요 |
| 화면 | 실행 경로(Agent 순서·사용량), 검증 판정, Langfuse 링크는 "자세히 보기" 안에 있어요 |
| 시험 | 기존 시험을 네 패키지로 넓히고, 실전판 Workflow(검증 통과·실패)와 출력 차단 때 등급 내림 시험을 더했어요. Codex 재점검에서 `tests/trade_oracle` 622 통과, 실패 0 |

바뀐 흐름: [simple_project 요약](../02_아키텍처/simple_project/simple_project_LangGraph_요약흐름도.md) · [simple_project 상세](../02_아키텍처/simple_project/simple_project_LangGraph_상세흐름도.md) · [simple_project_graph 요약](../02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_요약흐름도.md) · [simple_project_graph 상세](../02_아키텍처/simple_project_graph/simple_project_graph_LangGraph_상세흐름도.md)

## 11. 답변 속도 개선 (simple_project·simple_project_graph)

2026-12-21 `simple_project_graph`에 넣었고(`main` 976a0ae), 2026-12-22 `simple_project`에도 옮겼어요(그래프 탐색 몫은 빼고 근거 검색 결과만 다시 씀). 노드 순서와 안전 검사 순서는 그대로 두고, 서로 기다릴 필요가 없는 일을 미리 시작해 겹쳐 돌려요. 모델 호출 수는 같고(검사에 걸리거나 답을 다시 쓸 때 버리는 호출이 생길 수 있음), 프롬프트·모델·검색 쿼리는 바꾸지 않았어요.

| 바뀐 것 | 내용 | 줄어드는 곳 |
|---|---|---|
| 입력 검사 ∥ 질문 분석 | 입력 검사를 도는 동안 질문 분석·계획을 함께 시작해요. 검사에 걸리면 분석 결과는 버려요 | 질문 분석 시간만큼 |
| 규정 단계 ∥ 근거 검색·그래프 | 질문 분석이 끝나면 규정 단계(류 고르기 → 주 판단·호·갈림 질문)를 바로 시작해요. 규정 단계는 검색 결과를 읽지 않으므로 결과는 같아요 | 근거 검색 + 그래프 시간만큼 |
| ~~문서 검사 ∥ 답변 생성~~ (2026-12-24 되돌림) | 함께 돌리면 검사에 걸린 문서도 답변 모델에 전달돼서, 지금은 문서 검사를 통과한 뒤에 답변을 만들어요 | 줄어들지 않음 |
| 검증 ∥ 출력 검사 | 검증과 출력 안전 검사를 함께 돌리고, 검증을 통과하면 그 검사 결과를 써요. 답을 다시 쓰면 그 검사는 버리고 새 답을 다시 검사 | 출력 검사 시간만큼 |
| 이어서 답할 때 앞 검색 다시 쓰기 | 같은 상담에서 이어서 답할 때 물품이 같으면 앞 차례의 근거 검색·그래프 결과를 다시 써요. 정책·검색 계획이 바뀌었거나, 물품 이름의 끝 명사가 바뀌면("휴대폰" → "휴대폰 케이스") 처음부터 다시 찾아요. 질문에 HS 코드·고시 연번이 새로 적혀도 다시 찾아요. 이번 요청 안의 재검색(근거 부족)은 언제나 새로 찾아요 | 근거 검색 + 그래프 시간(이어서 답하는 차례) |
| 진행 단계 표시 | 대기 표시 위에 지금 도는 단계를 한 줄로 보여요("류·호 규정으로 후보를 좁히는 중" 등) | 전체 시간은 같음 |

NeMo 입력 검사 두 개(위험 질문·주제)를 NeMo 설정(`parallel`)으로 동시에 돌리는 것은 넣지 않았어요. NeMo 0.25 가 병렬 실행 때 어느 검사에서 막혔는지를 기록하는 방식이 차례 실행을 전제로 하고 있어, 유료 호출 없이 차단 판정이 그대로인지 확인할 수 없었어요. 입력 검사는 위의 질문 분석과 겹치므로 대부분의 시간은 이미 가려져요.

### PC 에서 확인하기

```powershell
git switch feature/split-question-targets
git pull origin feature/split-question-targets
uv run pytest tests/trade_oracle/test_trade_faster_answers.py tests/trade_oracle/test_trade_rule_navigation.py -q
uv run streamlit run src/trade_compliance_assistant/simple_project/view/streamlit_app.py      # Oracle 판
uv run streamlit run src/trade_compliance_assistant/simple_project_graph/view/streamlit_app.py
```

1. 앞에서 써 본 질문을 같은 방식으로 다시 물어요(첫 질문 → 갈림 질문에 답해 이어서 답하기 → 입력창에 사실 한 줄).
2. 답을 기다리는 동안 대기 표시 위의 한 줄이 단계마다 바뀌는지 봐요.
3. 터미널에서 이어서 답한 차례에 `앞 차례 retrieval 결과를 다시 씀 (같은 물품)`이 찍히는지, 물품을 바꾸는 말을 썼을 때 `... 다시 찾음: 물품이 바뀜`이 찍히는지 봐요.
4. 고치기 전과 후의 시간을 `performance.log`로 비교해요. 오늘 날짜 파일에는 고치기 전에 돌린 요청도 남아 있어요.

```powershell
Get-Content logs\trade_compliance_assistant\simple_project_graph\2026-12-21\performance.log |
  ForEach-Object { $_ | ConvertFrom-Json } | Where-Object kind -eq "request" |
  ForEach-Object { "{0}  {1,6}초  모델 {2}번  {3}" -f $_.started_at, $_.total_seconds, $_.llm.calls,
    (($_.agents | ForEach-Object { $_.agent + $(if ($_.early) {"(미리)"} elseif ($_.reused) {"(다시씀)"} else {""}) }) -join " > ") }
```

- 비교는 `total_seconds`(요청 전체 시간)로 해요. 같은 질문이라도 모델 응답 시간이 달라 한두 번으로는 차이가 흔들리므로, 같은 질문을 두세 번씩 봐요.
- 고친 뒤에는 Agent 목록에 `planner(미리)`·`rule_agent(미리)`가 보이고, 이어서 답한 차례에는 `retrieval_agent(다시씀)`·`graph_agent(다시씀)`이 보여요. 이 Agent 들의 시간은 거의 0초로 찍혀요(일을 앞에서 겹쳐 했기 때문).
- `workflow_breakdown.unexplained`는 겹쳐 돈 시간이 두 번 세어져 음수가 될 수 있어요. 오류가 아니에요.
- `guardrails.by_check.output.calls`가 2가 되는 요청은 검증에 떨어져 답을 다시 쓴 요청이에요(앞 답의 출력 검사는 버림).

### 확인하지 못한 것

- 이 환경에는 Neo4j·OpenAI 가 없어 실제 질문으로 줄어든 시간을 재지 못했어요. 위 `performance.log` 비교가 첫 실측이에요.
- 미리 시작한 일의 모델 호출이 Langfuse 에서는 그 일을 시작한 노드(입력 검사·Planner·검증) 아래에 보일 수 있어요.

## 12. 네 패키지 같은 화면 (2026-12-22)

`simple`·`simple_graph` 화면을 `simple_project` 화면으로 바꿔 네 패키지가 같은 화면과 같은 규정 단계를 써요(아카이브 `9ab4ae0`, 팀 PR #27). 5절 표에서 "(simple_project·simple_project_graph)"라고 적은 줄도 이제 네 패키지에 다 해당해요. LangGraph 노드·간선·종료 조건은 그대로이고, 새 로직이 어디 있는지는 [LangGraph 흐름도](../02_아키텍처/LangGraph_흐름도.md)에 있어요.

```powershell
git switch main
git pull origin main
uv run streamlit run src/trade_compliance_assistant/simple/view/streamlit_app.py
```

| 확인할 것 | 어디 |
|---|---|
| 제목이 "품목분류·관세 지원 (Oracle RAG)" / "(GraphRAG)"이고, 예시 질문 칸이 골든셋 v2 90건(일반 36·Multi-hop 36·근거부족 18)이며 아래에 출처 한 줄(영국 HMRC, OGL v3.0) | 질문 칸 |
| 질문을 보내면 단계별 진행 상자에 실제 처리 단계 이름과 단계마다 걸린 시간·결과가 쌓임 | 진행 상자 |
| 후보마다 근거 출처 줄: [관세청 품목분류 고시] (초록) "근거: 관세청 품목분류 고시 연번 N (고시 번호, 같은/비슷한 물품: 품명)" 또는 [관세율표] (회색) "근거: 관세율표 제XXXX호 규정 (관세청 품목분류 고시 없음)". 질문 칸의 보기 후보 뒤에 초록 [고시] | 후보 표, 질문 칸 |
| 6자리까지만 정해진 후보는 `8482.10-□□□□ · 세번 N개`, □□□□ 에 마우스를 올리면 10자리 목록 | 결론, 후보 표 |
| 후보 호 안에서 6자리가 갈리면 6자리 질문(5자리 묶음 이름이 함께 보임), 6자리가 하나면 10자리 고르기(고르면 화면만 바뀜, 화면이 튀지 않음) | 질문 칸 |
| 남은 질문이 있으면 10자리 상자는 닫혀 있고, 다 정해지면 마무리 카드. 검증에 걸려 보류되면 마무리 카드 대신 주의 칸 | 최신 답변 |
| 앞 답과 다른 답을 하면 이번 답을 따르고 노란 안내 한 줄. 답으로 정해진 류는 다시 묻지 않음 | 최신 답변, 질문 칸 |
| 세율 칸은 `번호: 세율`(10자리 전체 번호). WTO 협정세율이 기본세율보다 높으면 기본세율이 적용된다는 안내. 세율을 묻지 않았으면 "조회하지 않았어요" | 후보 표 |
| 수입 요건 줄: "있음 · 법령(기관)" / "없음(DB 기준)" / 일부만 수집된 6자리는 "확인 필요(10자리 N개 중 M개)". 수입 요건 테이블이 없으면 "확인 필요" | 후보 표, 자세히 보기 |
| `simple`·`simple_graph` 에서 빠진 것: 소개 카드, 발표용 대표 질문 버튼과 모범답변, 나라별 관세율 비교 표와 한눈에 보기 문장. 나라별 세율 줄은 자세히 보기에 남음 | 화면 |

화면 보조 조회(10자리 세번, 호 아래 6자리, 수입 요건)의 SQL·Cypher 는 패키지별 [데이터 조회 상세설계](../02_아키텍처/데이터_조회_상세설계.md#3-쿼리-색인)에 있어요.

### 알려진 문제와 확인하지 못한 것

- 손난로처럼 후보가 두 호로 갈렸는데 갈림 질문이 나오지 않던 문제와, 후보마다 근거 등급이 다를 때 등급 줄이 등급 하나로만 보이던 문제는 2026-12-22 고쳤어요(`542b5f7`·`5e6e64d`·`4e5979a`). 지금은 호 질문이 나오고, 등급 줄은 번호마다 배지를 따로 보여 줘요. 기록: [실DB 점검 결과](../05_평가/골든셋/실DB_점검_결과.md)
- 그래프 두 패키지의 새 Neo4j 조회(`select_national_codes`, `select_heading_sixes`)는 실제 그래프에서 실행해 Oracle 조회와 같은 결과임을 확인했어요(2026-12-24, [M3 검증](../05_평가/M3_경로판단_Multi-hop_검증.md)). 수입 요건도 Neo4j 에 적재해 그래프 패키지가 조회해요(2026-12-23, [수입 요건 그래프 설계](../03_데이터베이스/Neo4j_수입요건_그래프_설계.md)).
- 수입 요건은 11,326개 번호를 모두 조회해 Oracle 에 넣었어요(2026-12-23). 절차는 [수입 요건 수집·적재](수입요건_수집_PC_실행.md)를 봐 주세요.

