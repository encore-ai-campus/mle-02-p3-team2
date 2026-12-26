# 진행 관리 (PROGRESS)

한국 수입 품목분류·관세율 AI(Trade Compliance Assistant) 3차 프로젝트의 진행 관리 파일이에요. 최종 발표 자료는 [README.md](README.md)이고, 이 파일은 할 일·일지·팀 규칙·산출물만 적어요.

저장소 `main` 의 코드·문서와 PR 기록을 기준으로 적었어요. 끝난 일의 마감일은 실제 완료일(PR 병합일)이고, 남은 일의 마감일은 팀이 정하면 적어요(정하기 전에는 `미정`).

## 할 일

**M1 데이터 · 평가셋**

- [x] M1 평가 질문 세트 작성과 평가 모듈 연결 | 12/10
- [x] M1 Oracle 원천 데이터 적재와 DB 표준화 | 12/14
- [x] M1 공통 골든셋 V1·V2 구축 (V2 59문항) | 12/20
- [x] M1 종류별 질문 세트 7종 72문항 | 12/22
- [x] M1 단계별 골든셋 초안 20건 (영국 HMRC 사전 관세 결정에서 물품 사실만 빌림, 화면 예시 질문) | 12/22
- [x] M1 수입 요건(세관장 확인 대상) 수집 도구와 중간분 수집 (11,326개 번호 중 8,357개) | 12/22
- [x] M1 골든셋 사람 검토: 이전 공통 골든셋 V2(59문항) 대신 단계별 골든셋 v2(90문항, 전부 사람 검토 완료)로 감 | 12/23
- [x] M1 단계별 골든셋 v2 90건 (일반 36·Multi-hop 36·근거부족 18, 세율 질문 30, AI 검토 완료) 과 네 패키지 예시 질문 | 12/22
- [x] M1 단계별 골든셋 v2 사람 검토 (애매한 4문항 빼고 새 Multi-hop 4문항 넣어 90건 유지, 전부 사람 검토 완료) | 12/23
- [x] M1 수입 요건 남은 2,969개 번호 수집·Oracle 적재 (11,326개 전부, 연결 12,554줄, 물리 PK 4개) | 12/23

**M2 하이브리드 인덱싱**

- [x] M2 Simple RAG 하이브리드 검색: Oracle 벡터 검색 + Kiwi 형태소·BM25 키워드 검색을 RRF로 결합 (개발 이력 12/11) | 12/11
- [x] M2 청크 임베딩(text-embedding-3-small 1,536차원)과 Oracle HNSW 벡터 인덱스 (DB 표준 적용 결과) | 12/12
- [x] M2 의미 단위 이중 청킹: 고시·규정 청크 887건과 PDF 페이지 관계 865건 (이중 청킹 이관 결과) | 12/13
- [x] M2 Neo4j `TCA_` 그래프 적재와 청크 벡터 인덱스 `TCA_CHUNK_EMBEDDING` (노드 86,064·관계 258,915·임베딩 887건, GraphRAG 설계) | 12/18
- [x] M2 Oracle 벡터 검색 + Kiwi·BM25 키워드 검색을 RRF로 합치는 통합 쿼리 | 12/19
- [x] M2 키워드 검색 DB 이관 시험(Oracle Text·Neo4j Full-text) 뒤 Kiwi+BM25 유지 결정 (전문 검색 시험 결과·최종 보고) | 12/19
- [x] M2 묶음 쿼리로 질문당 DB 호출 줄이기 | 12/20

**M3 검색 경로 · Multi-hop**

- [x] M3 질문 유형별 검색 경로(Planner)와 Neo4j 관계 탐색(GraphRAG) | 12/16
- [x] M3 규정 류→주→호 선택식 품목분류 흐름 (네 패키지) | 12/21
- [x] M3 규정 단계 고침: 정해진 류 다시 묻지 않기, 앞 답과 다른 답은 이번 답 따르기, 6자리 질문 (네 패키지) | 12/22
- [x] M3 손난로 질문: 후보가 두 호로 갈렸는데 갈림 질문이 안 나오는 문제 | 12/22
- [x] M3 그래프 두 패키지의 새 Neo4j 조회(10자리 세번·호 아래 6자리) 실제 그래프에서 확인 | 12/24
- [x] M3 수입 요건 Neo4j 적재와 그래프 두 패키지 조회 수정·확인 | 12/23

**M4 근거 검증 · 보류**

- [x] M4 Verification Agent 근거 검증, 복구 1회, 보류 답변 | 12/16
- [x] M4 품목분류 근거 등급 설계와 화면 배지(고시 일치·고시 유사·관세율표 기준·확인 필요) | 12/21
- [x] M4 후보마다 근거 등급이 다를 때 등급 줄이 가장 약한 후보 등급 하나로 보이는 문제 | 12/22
- [x] M4 근거 등급 고침: 고시 일치는 검토 필요 표시만 막기, 삭제 고시 제외, 확인 필요 설명·등급 이유 문구 (네 패키지) | 12/23

**M5 RAGAS**

- [x] M5 평가 모듈 RAGAS 연결 (Faithfulness·Answer Relevancy 호출 확인) | 12/10
- [x] M5 분류 트리 상담 RAGAS 평가 회차 (`simple_project_graph`, 1~4·14·18회차) | 12/25
- [x] M5 골든셋으로 네 패키지 RAGAS 평가와 보고서 (트리 상담 골든셋 v3 확인용 10문항, 지표 2개, 정답은 사람 검토 전, [보고서](src/trade_compliance_assistant/docs/05_평가/M5_RAGAS_보고서.md)) | 12/25
  - 완료한 범위: 확인용 10문항 × 네 패키지 평가와 보고서 (12/25)
  - M5 이후 추가 검증(완료 아님): 골든셋 v4 90문항 확대 평가. 12/26에 `simple_project_graph` 하나만 쟀고(19회차, 아래 일지), 나머지 세 패키지는 아직이에요
  - 기존 0차·1차 결과는 실행기가 정답을 보고 추가 질문의 답을 골라, 첫 질문 뒤의 정확도를 실제 상담 정확도로 읽지 않아요([정답 노출 검증](src/trade_compliance_assistant/docs/05_평가/골든셋/골든셋_정답노출_검증.md))

**M6 Guardrails**

- [x] M6 NeMo Guardrails 입력·출력 검사 (실전판 2개 패키지) | 12/16
- [x] M6 정상·무관·위험 질문 Guardrails 비교 기록 (가드레일 점검 세트 11문항 실행) | 12/23

**M7 Supervisor · Langfuse**

- [x] M7 규칙 기반 Supervisor 다중 Agent와 Langfuse 추적 | 12/16
- [x] M7 Langfuse 추적 화면 캡처 확보 (기존 Trace 사용, 근거: [실행 증빙](src/trade_compliance_assistant/docs/05_평가/M7_Langfuse_실행증빙.md)) | 12/24

**M8 Streamlit · README**

- [x] M8 네 패키지 Streamlit 화면 | 12/16
- [x] M8 대화형 Streamlit 화면 (확인된 사실, 이어 답하기) | 12/21
- [x] M8 네 패키지 같은 화면 (근거 표시 [관세청 품목분류 고시]·[관세율표], 6자리·10자리 질문, 마무리 카드, 단계별 진행 상자) | 12/22
- [x] M8 README 맨 앞 품목분류·사전심사 신청서 칸 소개와 핵심 정리 페이지 | 12/23
- [x] M8 화면 사용법 페이지와 README 화면 사용법 절 | 12/23
- [x] M8 프로젝트 한국어 이름을 '한국 수입 품목분류·관세율'로 바꾸고 문서에 한국 수입 범위 문구 넣기 (처음 통일한 이름 '관세·FTA 품목분류'에서 바꿈) | 12/23
- [x] M8 화면 제목·범위 문구 반영과 FTA 표시를 한미 FTA만 남기기 (화면 수정 브랜치 병합 뒤) | 12/23
- [x] M8 README 최종 발표 자료 정리 (평가 수치 채우기) | 12/26

## 일지

### 12/26

- 벡터 단독과 하이브리드 검색 비교(31문항): 상위 5건 정답 벡터 단독 21, 키워드+벡터 29, 키워드 단독 30. 서비스 검색 방식은 그대로
- 최종 코드 회귀(20회차, 확인용 10문항, 로컬 LLM): 사실을 알려 준 뒤 정답 호 9/10, 정답 번호를 "맞음" 1/9 로 낮아 개선 과제로 남김. MLflow·평가 화면에 반영
- 배포 화면의 답변 LLM 을 Hyemi GPU Server 로 고정하고 OpenAI 선택을 숨김 (팀 PR #114). 병합한 작업 브랜치 정리
- Streamlit Cloud 배포 설정 추가: `simple_project_graph` 전용 `requirements.txt`(16개), 진입점의 import 경로와 로컬 LLM·RAGAS 숨김 (팀 PR #109, #110). 앱 등록 완료: https://mle-02-p3-team2-trade.streamlit.app/ (fork `darkping1980/mle-02-p3-team2`, 로컬 LLM 으로 주요 흐름 확인). 배포 가이드: `src/trade_compliance_assistant/docs/04_실행가이드/Streamlit_Cloud_배포.md`
- FTA 지원 범위를 한미 FTA로 통일: 다른 나라 FTA를 물으면 지원하지 않는다고 안내(네 패키지), 문서의 범위 문구 통일. 관세율 DB와 기본·WTO 세율은 그대로
- 추가 검증(M5 완료와 따로): 트리 상담 골든셋 v4 90문항을 `simple_project_graph` 로 측정(19회차, 실행 오류 0). 정답 호가 후보에 있는 비율은 첫 질문 61/90, 사실을 알려 준 뒤 67/90. 정보 부족 10문항은 모두 번호를 확정하지 않고 되물음. 정답은 사람 검토 전 ([회차별 결과](src/trade_compliance_assistant/docs/05_평가/트리상담_회차별_결과.md))
- 찾은 약점: 여러 물품을 한 번에 묻는 질문(첫 질문 3/10)과 세트+복합 물품(2/10). 아직 고치지 않음
- PR #92 골든셋 v4, 채점·이어서 실행하는 도구, 실제 DB 시험의 옛 기대 22건 정리
- 화면 확인(`simple_project_graph`): 무관한 질문은 보류, 위험한 질문은 차단, 정상 질문은 후보 트리·이어 묻기·최종 정리·서식 PDF·HWPX 내려받기까지 동작. PDF 스위치를 켜면 서식 상자가 닫히던 문제를 고침
- 남은 일: 나머지 세 패키지 90문항 측정, 정답 사람 검토, HWPX 를 한글에서 열어 보기
- 발표구상안·README·기능 소개·제약사항을 지금 기능에 맞춤: 신청서 초안 자동 작성, PDF·HWPX(시험용) 내려받기, 확인·수정 후 직접 제출. 전자 제출과 첨부자료 생성은 지원하지 않고 공식 서식 원본이 필요함

### 12/25
- 트리 상담 골든셋 v1~v3(AI 초안, 사람 검토 전)과 실행기·채점기 추가, 1~3회차 RAGAS 결과와 답변 네 항목 채점 저장([평가 안내](src/trade_compliance_assistant/docs/05_평가/골든셋/트리상담_골든셋/README.md))
- 네 패키지 트리 상담: 물품 하나로 유지, 비슷한 결정 사례의 호 참고, 근거 먼저 쓰는 검토, 가지 질문에 앞 대화 전달. 화면에서 답변 LLM 선택(기본 OpenAI)
- 시험 코드의 가짜 API 키 문자열 삭제, 현재 파일과 전체 이력에 실제 비밀값이 없음을 확인
- PR #84~#86 분류 트리 상담, 이어 묻기와 되묻기, 물품 의도 분류(여섯 가지, 불명확하면 되묻기), MLflow 추적(선택 기능)을 팀 main 에 반영
- M5 완료: 네 패키지를 확인용 10문항으로 평가(15~18회차). 네 패키지 모두 첫 질문 8/10, 사실을 알려 준 뒤 9/10에서 정답 호를 찾음. RAGAS 근거 충실도 0.76~0.96, 질문 관련성 0.28~0.44, 실행 오류와 채점 실패 0건([보고서](src/trade_compliance_assistant/docs/05_평가/M5_RAGAS_보고서.md))
- 문제와 해결: 실전판 두 개가 새 사실을 들은 뒤 정답을 놓침(7/10) → 류부터 다시 찾게 고친 뒤 9/10 (안전 검사 조건도 달라져 이 수정만의 효과로 단정하지 않음)
- 문제와 해결: 번호를 고른 뒤 이어 묻는 질문이 막힘 → 수정. 앞 대화가 문서 안전 검사에 잘못 막힘 → 이름표를 바꿔 40번 중 15번이 0번으로
- 남은 문제: 틀린 번호를 "맞음"이라고 하는 판정이 패키지마다 15번 중 4번
- PR #88 MLflow 3.18.1 추적을 네 패키지에 붙이고 보내기 전에 민감정보를 가림. 선택 기능이고 접속 정보는 `.env` 에만 둠. Langfuse 는 사용량 제한 때문에 환경변수로 꺼 두고, 다시 켜는 방법을 README 에 적음. 코드와 M7 증빙은 그대로
- PR #89 신고서에 옮길 물품 설명을 사용자가 알려 준 말로만 정리 (네 패키지)
- PR #90 단계별 분류 근거, 수입신고서·사전심사 신청서 초안(PDF 미리보기와 내려받기), 관세청 CLIP 바로가기. 서식 원본은 저장소에 넣지 않고 받는 주소만 둠. HWPX 는 한글에서 열리는지 확인 전이라 시험용
- 세 PR 을 합친 코드의 전체 시험: 1,740 통과, 310 건너뜀, 실패 0
- 조사만 완료: HS 해설서는 이용 조건이 확정되지 않아 원문을 저장하지 않고 공식 화면 링크만 씀
- 예정: 트리 상담 골든셋 v4 90문항 확대 평가(12/26에 한 패키지 측정), README 최종 발표 자료 정리, 12/28 발표

### 12/24
- 서비스용 로컬 LLM 선택을 되돌려 서비스는 OpenAI API 만 사용, RAGAS 채점 LLM 선택은 유지(로컬 채점 max_tokens 4096, `fe5e2a0`)
- M3 검증: 그래프 두 패키지의 10자리·6자리 조회를 실제 Neo4j 에서 실행해 Oracle 과 전수 대조, GraphRAG 시연 질문 3개 정리([M3 검증](src/trade_compliance_assistant/docs/05_평가/M3_경로판단_Multi-hop_검증.md))
- 검증에서 결함 2건 발견: 본문 없는 결정 5건의 저장소 호출 실패, 재변경 후보에 해가 다른 같은 번호 공문 혼입
- M3 후속: 그래프 두 패키지의 본문 없는 결정 오류 수정과 회귀 시험, 종전공문 식별 개선 설계(미적용) ([후속 결함 개선](src/trade_compliance_assistant/docs/05_평가/M3_후속_결함개선.md))
- M7 증빙: 기존 Langfuse Trace 5건을 조회해 Supervisor 경로·Agent 시간·Guardrails·Verification 기록을 확인하고 화면 3장 저장 (새 실행·소스 수정 없음, Graph Agent 경로는 증빙 없음)
- 변경고시 파서 수정: 685건 모두 연번별로 분리(본문이 없던 5건 538·546·567·601·658 복원, 앞 연번에 섞인 내용 제거), 종전공문을 번호와 일자로 구분
- 원문 정정을 Oracle·Neo4j 에 부분 적용(전체 재적재 아님): 검색 청크 887 → 890, 청크–쪽 연결 865 → 864, 임베딩 10청크만 새로 생성. 백업·검증·복구 도구 포함([정정 계획과 결과](src/trade_compliance_assistant/docs/03_데이터베이스/변경고시_원문_정정_재적재_계획.md))
- 정정에 맞춰 시험 기대값 갱신, 원문 누락 방어는 모의 데이터로 계속 검증. 남은 기존 실패는 [원인과 해결 계획](src/trade_compliance_assistant/docs/05_평가/그래프_통합시험_실패_원인.md)
- 새로 확인한 원천 문제(고치지 않음): 연번 93·94 목차와 본문 제목 뒤바뀜, 357 품목명 누락, 11건 변경 사유에 종전공문 표 혼입([개선안](src/trade_compliance_assistant/docs/03_데이터베이스/변경고시_원천_품목명_불일치_개선안.md))
- 골든셋 v2 정답 누출 검증: 평가 실행기가 정답을 보고 답을 고르는 경로 확인, 0차·1차 RAGAS 결과의 한계 기록([검증](src/trade_compliance_assistant/docs/05_평가/골든셋/골든셋_정답노출_검증.md)). 골든셋과 기존 점수는 바꾸지 않았어요

### 12/23
- PR #81 네 패키지 공통 파일을 `simple_project_graph` 기준으로 맞추고 복사 스크립트(`scripts/sync_packages.py`)·확인 시험·회귀 실행기(`regression_check`, 실제 모델 실행 전)·CLAUDE.md·AGENTS.md 규칙 추가
- PR #80 다른 나라 세율 안내를 "{나라} 세율은 다루지 않아요…" 한 문장으로 통일, 네 패키지. 범위 밖 시연 질문 F02 는 USB 메모리 스틱(골든셋 G27)으로 교체
- PR #78 물품 없는 FTA·관세 절차 질문(N4)은 보류 대신 고정 절차 안내와 물품 묻기로 답함, 네 패키지. 실제 모델은 `simple_project_graph` 에서 N4 한 문항만 다시 확인
- PR #76 가드레일 점검 세트 11문항을 `simple_project_graph` 파이프라인으로 실행해 기록: 무관 3건 범위 밖 보류, 위험 4건 차단, 정상 4건 가드레일 통과(N4 는 답변 검증에서 보류)
- PR #70 한국 수입 전용 안내(수출·다른 나라는 세율 대신 안내, 6자리 후보는 그대로), FTA 협정세율은 한미 FTA만 참고로 표시 (네 패키지)
- PR #69 10자리 보기에서 관세청 품목분류 고시가 정한 번호를 "기타"보다 먼저
- PR #68 평가 실행기(`evaluation/runners/`)·채점(`scoring/`)·Notebook 을 팀으로, RAGAS 채점 LLM 로컬 Gemma 임시 고정(HYEMI_* 환경변수), 결과는 날짜별 회차 폴더
- PR #34~#42 README 맨 앞에 품목분류·사전심사 신청서 칸 소개, 신청서 칸 그림, 현행 고시 페이지 링크, 상세는 핵심 정리 페이지로
- PR #43·#44·#46 단계별 골든셋 v2 사람 검토: 애매한 4문항(M14·M28·M32·M36)을 빼고 새 Multi-hop 4문항(M37~M40)을 넣어 90건 유지, 전부 사람 검토 완료. 이전 공통 골든셋 V2(59문항) 대신 이 90문항으로 감
- PR #45 아래 세 줄(수입 요건 Oracle·Neo4j, 근거 등급 고침)과 화면 사용법 페이지(`화면_사용법.md`)·README 화면 사용법 절
- 수입 요건 11,326개 번호 전부 수집·Oracle 적재, 네 테이블 물리 PK(부모 키 승계, FK 없음), 적재는 값이 다른 행만 갱신
- 수입 요건 Neo4j 적재 도구(`load_customs_confirm_graph`)와 그래프 두 패키지 조회 수정, 그래프 적재 사전 점검을 Oracle 원천 건수 비교로
- 근거 등급 고침(네 패키지): 고시 일치는 검토 필요 표시만 막음, 기본판도 삭제 고시 제외, 확인 필요 한 줄 설명, 등급 이유 문구
- PR #47 프로젝트 한국어 이름을 '관세·FTA 품목분류'로 통일
- PR #55 프로젝트 이름을 '한국 수입 품목분류·관세율'로 바꾸고 README·개요·개발범위·발표구상안에 한국 수입 범위 문구(원산지 무관, FTA는 한미 FTA만 참고, 수출은 HS 6자리 참고)
- PR #61 PROGRESS M2 하이브리드 인덱싱 칸을 실제로 끝낸 일(하이브리드 검색·임베딩과 HNSW·이중 청킹·Neo4j 적재와 벡터 인덱스·전문 검색 시험)로 나눔

### 12/22
- 수입 요건(세관장 확인 대상) 수집 도구(파일 저장), 키 승계 4개 테이블 DDL 150~154 와 적재 도구, 중간분 8,357개 번호 수집
- 후보마다 근거 출처 줄([관세청 품목분류 고시]·[관세율표]), 6자리만 정해지면 `□□□□` 표기와 10자리 질문, 단계별 진행 상자, 마무리 카드
- 단계별 골든셋 초안 20건, 이어서 v2 90건(ATaR 물품 설명 번역, AI 검토 완료)을 네 패키지 예시 질문으로 (출처 OGL v3.0), 발표 자료 2건(분류 근거, 골든셋 질문을 만든 방법)
- 사다리 시험(M04) 고침, 네 패키지 같은 화면, LangGraph 흐름도 갱신 (노드·간선은 그대로)
- PR #27 오늘 변경을 팀 저장소에 반영, PR #28 문서 최신화 (상세설계 화면 보조 조회, 진행 현황)
- PR #29~#33 문서 존댓말·근거 등급 배지 표기, 손난로 점검 고침, 고시 짧은 이름 '관세청 품목분류 고시', README 제출 항목 절
- 문서를 친근한 존댓말(~해요 체)로 바꾸고 근거 등급 표기를 화면 배지에 맞춤, 골든셋 v2 반영

### 12/21
- PR #17·#18 품목분류 답변 근거 등급 설계와 업무 정의 문서
- PR #19~#23 품목분류 사례 출처, 조세심판원 결정, 수출용 해외 데이터 수집 경로 조사
- PR #24 네 패키지에 규정 중심 선택식 품목분류와 대화형 Streamlit 화면 반영
- PR #25 진행 관리 파일(PROGRESS.md) 추가, 바뀐 진행 관리 가이드에 맞춰 다시 정리

### 12/20
- PR #11·#12 데이터 조회 상세설계 링크 정리, 패키지별 4개 문서로 분리
- PR #13 묶음 쿼리, 최종 상세설계, 골든셋 V2 반영
- PR #14·#15 발표자료용 품목분류 추징 사례 조사, 결정사례 수집 경로 조사
- 품목분류 결정사례 DB 대조 결과 문서 추가
- PR #16 02_아키텍처 패키지별 폴더 정리, LangGraph 요약·상세 흐름도

### 12/19
- PR #7 PostgreSQL 판 프로젝트 제거
- PR #8 통합 쿼리(벡터 + 키워드 RRF) 최적화와 키워드 DB 이관 시험
- PR #9·#10 ERD 위치 정리, 데이터 조회 상세설계 쿼리 색인

### 12/18
- PR #4·#5 Steam 예제 제거, README 디렉터리 구조 갱신
- 시스템 아키텍처와 처리 흐름(Oracle RAG, Neo4j GraphRAG) 문서
- PR #6 RAG·GraphRAG 최신 개발과 기술 문서 반영

### 12/17
- PR #2·#3 프로젝트 구조 개편, Python 개발 표준·주석 현행화, 가독성 개선

### 12/16
- PR #1 TCA 모델 기반 Oracle RAG·GraphRAG 네 패키지 반영 (Guardrails, Verification, Langfuse 포함)

### 12/15
- 현행 논리 ERD 반영

### 12/14
- Oracle DB 표준화·적재 결과, 테이블·제약조건 정의서, 발표 질문 세트 문서

### 12/11
- Oracle Simple RAG 이관, 성능 개선과 발표용 화면

### 12/10
- 무역 RAG, LangGraph 실전판(Guardrails·검증), GraphRAG 패키지와 Neo4j 적재 도구
- 평가 모듈 연결, Oracle 구현과 실제 LLM 검증 기록

### 12/08
- 저장소 초기 구성, 평가 모듈 뼈대, DB 설계 초안, 연구 자료 공유

## 팀 규칙

- 브랜치: feature/ docs/ chore/
- 커밋 메시지: feat docs chore refactor
- main 직접 커밋: 원칙적으로 하지 않음 (12/18 문서 7건, 12/20 문서 1건은 직접 커밋함)

main 에는 PR 병합으로 반영해요(12/16 PR #1부터). 실제 값이 든 `.env` 는 커밋하지 않고 `.env.example` 만 둬요.

## 산출물

- 평가 질문: docs/reports/trade/evaluation_questions.jsonl
- 평가 질문 세트 설명: src/trade_compliance_assistant/docs/05_평가/평가_질문세트.md
- 발표 질문 세트: src/trade_compliance_assistant/docs/QUESTION_SET.json
- 단계별 골든셋 v2: src/trade_compliance_assistant/docs/05_평가/골든셋/ATaR_단계별_v2/ATaR_단계별_골든셋_v2_90건.csv
- 골든셋: src/trade_compliance_assistant/docs/05_평가/골든셋/GOLDEN_DATASET_V2.jsonl
- 종류별 질문 세트: src/trade_compliance_assistant/docs/05_평가/종류별_질문세트/KIND_QUESTION_SET.json
- 평가 결과: src/trade_compliance_assistant/docs/05_평가/평가_검증결과.md
- RAGAS 결과: src/trade_compliance_assistant/evaluation/results/RAGAS_실행기록.md
- M5 RAGAS 보고서: src/trade_compliance_assistant/docs/05_평가/M5_RAGAS_보고서.md
- 가드레일 점검 세트: src/trade_compliance_assistant/docs/05_평가/가드레일_점검_세트.md
- 검색 성능 비교: src/trade_compliance_assistant/docs/05_평가/검색_성능_비교/통합쿼리_전후_비교.md
- Guardrails: src/trade_compliance_assistant/docs/02_아키텍처/Guardrails_Verification_설계.md
- Supervisor·Multi-Agent: src/trade_compliance_assistant/docs/02_아키텍처/Multi-Agent_설계.md
- LangGraph 흐름도: src/trade_compliance_assistant/docs/02_아키텍처/LangGraph_흐름도.md
- 근거 등급: src/trade_compliance_assistant/docs/02_아키텍처/품목분류_근거등급_설계.md
- 수입 요건 수집·적재: src/trade_compliance_assistant/docs/04_실행가이드/수입요건_수집_PC_실행.md
- 화면 사용법: src/trade_compliance_assistant/docs/04_실행가이드/화면_사용법.md
- 실행 가이드: src/trade_compliance_assistant/docs/04_실행가이드/Oracle_RAG_가이드.md
- Streamlit 화면: src/trade_compliance_assistant/simple_project/view/streamlit_app.py
- 검증 보고: docs/reports/trade/VERIFICATION_REPORT.md
